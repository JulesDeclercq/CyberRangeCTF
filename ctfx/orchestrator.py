"""CTFx orchestrator (F4): Docker container lifecycle management.

This module owns everything that touches Docker. It shells out to the
``docker`` CLI through :mod:`asyncio.subprocess` — no Docker SDK, so the only
dependency is a working ``docker`` binary on the host (rootless Docker as the
``docker-runner`` user, no sudo needed).

Naming follows the architecture doc (§3.4):

    container   ``cyberrange-<challenge-code-lower>-team<NN>``
    network     ``crange-team<NN>``               one bridge network per team
    launch      ``docker run -d --name <c> <hardening> --network <n> <image> sleep infinity``
    provision   ``docker exec <c> useradd -m <username>``  + ``chpasswd -e`` (sha512-crypt from CTFx password)
    init        ``docker exec -i <c> init_flags.sh`` < flags   (challenge flags)
    stop        ``docker stop <c>`` + ``docker rm <c>``
    inspect     ``docker inspect <c>`` -> ``State.Status`` / ``State.Running``

Routes exposed here (all operator-only except the player-facing ones):

    GET   /admin/instances              instance list + launch form
    POST  /admin/instances/launch       launch one challenge for all teams or a selected set
    POST  /admin/instances/launch-all   launch every enabled challenge for every team
    POST  /admin/instances/{id}/stop    stop and remove one instance
    POST  /admin/instances/{id}/check   re-inspect one container (JSON for HTMX)
    POST  /challenge/{code}/instance    player: launch/refresh own team's instance

Every docker interaction goes through :func:`run_docker`, which is the single
seam tests replace with a fake (see ``ctfx/tests/test_orchestrator.py``).
"""
import asyncio
import re
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ctfx.auth import require_role
from ctfx.config import PROJECT_ROOT, get_settings
from ctfx.database import SessionLocal, get_db
from ctfx.flags import fresh_salt, ladder_for
from ctfx.models import (
    AuditLog,
    Challenge,
    Flag,
    Instance,
    InstanceStatus,
    Membership,
    Team,
    User,
)
from ctfx.notifications import notify

router = APIRouter()
templates = Jinja2Templates(directory=PROJECT_ROOT / "ctfx" / "templates")

_settings = get_settings()

# Container/network name prefixes (arch doc §3.4).
CONTAINER_PREFIX = "cyberrange"
NETWORK_PREFIX = "crange"

# Docker container names allow [a-zA-Z0-9_.-]; everything else becomes a "-".
_UNSAFE_NAME = re.compile(r"[^a-zA-Z0-9_.-]+")


class OrchestratorError(Exception):
    """A launch/stop failed for a known, explainable reason.

    The message is written for operators: routes show it straight to them.
    """


class AlreadyRunningError(OrchestratorError):
    """This challenge already has a running instance for this team.

    A distinct class so `launch_all` can tell "nothing to do" apart from a
    real failure without parsing message strings.
    """


def _now() -> datetime:
    """Naive UTC timestamp, matching the naive DateTime columns in models.py."""
    return datetime.utcnow()


# --------------------------------------------------------------------------
# Naming
# --------------------------------------------------------------------------


def container_name(challenge_code: str, team_id: int, team_name: str | None = None) -> str:
    """`cyberrange-<code lower>-team<NN>`, e.g. `cyberrange-web-01-team01`.

    When the team's display name already carries a number (`team01`) that
    number is reused, so containers never carry a raw database id that
    disagrees with what the UI shows. Otherwise the id is used.
    """
    code = _UNSAFE_NAME.sub("-", challenge_code.strip().lower()).strip("-")
    suffix = f"team{team_id:02d}"
    if team_name:
        digits = re.search(r"\d+", team_name)
        if digits:
            suffix = f"team{int(digits.group()):02d}"
    return f"{CONTAINER_PREFIX}-{code}-{suffix}"


def team_network(team_id: int) -> str:
    """`crange-team<NN>` — the bridge network isolating one team's containers."""
    return f"{NETWORK_PREFIX}-team{team_id:02d}"


# --------------------------------------------------------------------------
# Docker plumbing
# --------------------------------------------------------------------------


async def run_docker(
    *args: str, timeout: float | None = None, stdin: str | None = None
) -> tuple[int, str, str]:
    """Run `docker <args>` and return ``(returncode, stdout, stderr)``.

    Never raises for a non-zero exit code — callers inspect the return code.
    A timeout (or a missing docker binary) does raise :class:`OrchestratorError`.

    `stdin` is fed to the child's standard input and closed immediately, which
    is what ``docker exec -i`` needs to pipe data into a container.
    """
    cmd = [_settings.docker_bin, *args]
    effective = timeout if timeout is not None else _settings.docker_command_timeout
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE if stdin is not None else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except (FileNotFoundError, PermissionError) as exc:
        raise OrchestratorError(
            f"Docker CLI not available ({_settings.docker_bin!r}): {exc}"
        ) from exc

    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(stdin.encode() if stdin is not None else None),
            timeout=effective,
        )
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise OrchestratorError(
            f"docker {args[0] if args else ''} timed out after {effective}s"
        ) from None

    return (
        proc.returncode if proc.returncode is not None else -1,
        stdout.decode(errors="replace"),
        stderr.decode(errors="replace"),
    )


async def ensure_team_network(team_id: int) -> str:
    """Create `crange-team<NN>` when it does not exist yet; return its name.

    Called before every launch, so a freshly created team needs no manual
    network setup. `docker network create` is idempotent-ish: a concurrent
    launch that wins the race produces "already exists", which we ignore.
    """
    name = team_network(team_id)
    code, out, err = await run_docker(
        "network", "ls", "--filter", f"name=^{name}$", "--format", "{{.Name}}"
    )
    if code != 0:
        raise OrchestratorError(f"docker network ls failed: {err.strip()}")
    if name in {line.strip() for line in out.splitlines() if line.strip()}:
        return name

    code, _out, err = await run_docker("network", "create", name)
    if code != 0 and "already exists" not in err.lower():
        raise OrchestratorError(f"Failed to create network {name}: {err.strip()}")
    return name


async def _container_exists(name: str) -> bool:
    """True when a container with this exact name exists (running or not)."""
    code, out, _err = await run_docker(
        "ps", "-a", "--filter", f"name=^{name}$", "--format", "{{.Names}}"
    )
    if code != 0:
        return False
    return name in {line.strip() for line in out.splitlines() if line.strip()}


async def _remove_container(name: str) -> None:
    """Force-remove a container, ignoring "no such container"."""
    code, _out, err = await run_docker("rm", "-f", name)
    if code != 0 and "no such" not in err.lower():
        raise OrchestratorError(f"Failed to remove container {name}: {err.strip()}")


def harden_flags() -> list[str]:
    """The `docker run` flags that stop one student's container from taking
    the host down.

    Rootless Docker confines the daemon, but a player gets a shell inside every
    challenge container, so a stray `:(){ :|:& };:` or a runaway process must
    not be able to exhaust the host. Each flag is individually switchable via
    the settings; the two privilege flags default on because nothing in the
    current six challenges needs a Linux capability or a setuid binary
    (FOR-02 is static analysis with binutils, WEB-02 is Flask on a high port).

    `--cap-drop ALL` is paired with `--cap-add CHOWN --cap-add FOWNER`
    (Settings.container_keep_caps) because `_provision_users` runs `useradd`
    inside the container and shadow-utils must chown both the new /etc/shadow
    line and the new home directory. Under a rootless user namespace those two
    operations need CAP_CHOWN and CAP_FOWNER; with a bare `--cap-drop ALL`
    every launch fails with "useradd: failure while writing changes to
    /etc/shadow". The add-backs are harmless: both are namespace-local, cannot
    be used to touch the host or the daemon, and do not let a container write
    to another user's files or gain privileges.
    """
    flags: list[str] = []
    if _settings.container_drop_caps:
        flags += ["--cap-drop", "ALL"]
        # Account provisioning needs these two; see Settings.container_keep_caps.
        for cap in _settings.container_keep_caps:
            flags += ["--cap-add", cap]
    if _settings.container_no_new_privileges:
        flags += ["--security-opt", "no-new-privileges"]
    if _settings.container_pids_limit > 0:
        flags += ["--pids-limit", str(_settings.container_pids_limit)]
    if _settings.container_memory_limit:
        flags += ["--memory", _settings.container_memory_limit]
    return flags


async def _provision_users(
    container: str, members: list[tuple[str, str]]
) -> list[str]:
    """Create one Linux account per team member inside `container`.

    `members` is a list of ``(username, container_password_hash)`` pairs, sorted by
    username for a stable order. A hash of ``""`` creates the account with no
    password, which is still usable: the F5 webterminal execs into the container *as*
    the user, so no login prompt ever appears.

    Passwords are applied with ``chpasswd -e`` reading ``user:$6$...`` from **stdin**.
    Two properties matter here:

    * the pre-hashed value never appears in ``argv``, so it is not readable through
      ``docker inspect`` or ``/proc/<pid>/cmdline``;
    * ``chpasswd`` edits the single line in place, leaving the rest of
      ``/etc/shadow`` untouched. This VM previously lost SSH access for every user
      when a script overwrote that file wholesale, so no code path here is allowed
      to write the file directly.

    Accounts that already exist are skipped silently, and their password is still
    refreshed — a relaunch must not leave a stale password behind. Returns the
    usernames that were created.
    """
    created: list[str] = []
    for username, password_hash in members:
        code, _out, err = await run_docker(
            "exec", container, "useradd", "-m", username
        )
        if code != 0 and "already exists" not in err.lower():
            raise OrchestratorError(
                f"Failed to create user {username} in {container}: {err.strip()}"
            )
        if code == 0:
            created.append(username)

        if not password_hash:
            continue
        code, _out, err = await run_docker(
            "exec", "-i", container, "chpasswd", "-e",
            stdin=f"{username}:{password_hash}\n",
        )
        if code != 0:
            # A password that could not be set must not pass as a clean launch.
            raise OrchestratorError(
                f"Failed to set the password for {username} in {container}: "
                f"{err.strip()}"
            )
    return created


# Where a challenge's flags are written into the container, and how many the
# init script expects on stdin. `init_flags.sh` refuses to write anything when
# the count does not match, so a short flag list is reported, not half-applied.
INIT_SCRIPT = "/opt/challenge/scripts/init_flags.sh"
INIT_FLAG_COUNT = 10


async def _seed_flags(
    session: AsyncSession,
    challenge: Challenge,
    instance: Instance,
    team_id: int,
) -> str | None:
    """Write this team's flags into a freshly started container.

    Runs ``init_flags.sh`` with the team's 10 flag values on stdin, one per
    line — that script replaces the ``__PLACEHOLDER__`` tokens baked into the
    image, which is what makes the puzzle solvable at all.

    Returns a human-readable problem description, or ``None`` when the flags
    were placed correctly (or when this image has no flag ladder at all).
    A problem never fails the launch: the container is up and reachable
    either way, and the operator decides what to do with the message.
    """
    flags = (
        await session.execute(
            select(Flag.flag_value)
            .where(Flag.challenge_id == challenge.id, Flag.team_id == team_id)
            .order_by(Flag.position, Flag.id)
        )
    ).scalars().all()
    if not flags:
        return (
            f"{challenge.code} has no flags for this team — the challenge "
            "started but nobody can solve it."
        )

    if len(flags) != INIT_FLAG_COUNT:
        # Not fatal, but the init script would reject the input anyway, so
        # say so instead of running a command that is guaranteed to complain.
        return (
            f"{challenge.code} has {len(flags)} flag(s) for this team but the "
            f"challenge image expects {INIT_FLAG_COUNT}."
        )

    stdin = "\n".join(flags) + "\n"
    code, _out, err = await run_docker(
        "exec",
        "-i",
        instance.container_name,
        INIT_SCRIPT,
        str(instance.id),
        str(team_id),
        stdin=stdin,
        timeout=_settings.docker_command_timeout,
    )
    if code == 0:
        return None

    detail = err.strip() or f"init script exited with code {code}"
    if code == 127 or "no such file" in detail.lower():
        # Exit 127 is what a shell gives for a command it cannot find: this
        # image has no placeholder ladder, so there is nothing to seed.
        return None
    return f"{challenge.code}: flags not initialised in {instance.container_name} — {detail}"


# --------------------------------------------------------------------------
# Session helper
# --------------------------------------------------------------------------


class _SessionScope:
    """Async context manager: borrow a session, or open (and close) our own.

    Routes pass their request-scoped session so the transaction stays part of
    the request; standalone callers (background poller, login hook) get a
    fresh one. `db` is never committed here — the caller decides when.
    """

    def __init__(self, db: AsyncSession | None):
        self._db = db
        self._owned: AsyncSession | None = None

    async def __aenter__(self) -> AsyncSession:
        if self._db is not None:
            return self._db
        self._owned = SessionLocal()
        return self._owned

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._owned is not None:
            await self._owned.close()


def _scope(db: AsyncSession | None) -> _SessionScope:
    return _SessionScope(db)


# --------------------------------------------------------------------------
# Launch
# --------------------------------------------------------------------------


async def _member_credentials(db: AsyncSession, team_id: int) -> list[tuple[str, str]]:
    """``(username, container_password_hash)`` for every member of a team.

    Sorted by username so provisioning order is stable across launches.
    """
    rows = await db.execute(
        select(User.username, User.container_password_hash)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.team_id == team_id)
        .order_by(User.username)
    )
    return [(name, digest or "") for name, digest in rows.all()]


async def _member_usernames(db: AsyncSession, team_id: int) -> list[str]:
    """Usernames of every member of a team (sorted, for a stable order)."""
    rows = await db.execute(
        select(User.username)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.team_id == team_id)
        .order_by(User.username)
    )
    return list(rows.scalars().all())


async def launch_instance(
    challenge_code: str,
    team_id: int,
    db: AsyncSession | None = None,
    actor_id: int | None = None,
) -> Instance:
    """Start one challenge container for one team and return its Instance.

    Steps: validate challenge/team, make sure the team network exists,
    `docker run` the container, then create a Linux account per team member.

    Raises :class:`OrchestratorError` with a Dutch message when a
    precondition fails or a docker command fails. `db` is optional: routes
    pass their request session, background callers get their own.
    """
    async with _scope(db) as session:
        return await _launch(session, challenge_code, team_id, actor_id=actor_id)


async def _launch(
    session: AsyncSession,
    challenge_code: str,
    team_id: int,
    actor_id: int | None = None,
) -> Instance:
    """The body of :func:`launch_instance` running on an existing session."""
    # --- validate the challenge -------------------------------------------
    challenge = (
        await session.execute(
            select(Challenge).where(Challenge.code == challenge_code.strip())
        )
    ).scalar_one_or_none()
    if challenge is None:
        raise OrchestratorError(f"Challenge {challenge_code} does not exist.")
    if not challenge.enabled:
        raise OrchestratorError(f"Challenge {challenge.code} is disabled.")
    if not challenge.docker_image:
        raise OrchestratorError(
            f"Challenge {challenge.code} has no docker image configured."
        )

    # --- validate the team ------------------------------------------------
    team = await session.get(Team, team_id)
    if team is None:
        raise OrchestratorError(f"Team {team_id} does not exist.")

    # One instance per (challenge, team) — the DB enforces this too, but a
    # friendly message beats an IntegrityError.
    existing = (
        await session.execute(
            select(Instance).where(
                Instance.challenge_id == challenge.id,
                Instance.team_id == team_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.status == InstanceStatus.running:
        raise AlreadyRunningError(
            f"An instance for {challenge.code} is already running for "
            f"{team.name}."
        )

    # One challenge per team at a time: launching a new challenge stops
    # whatever else the team had running. This keeps the range predictable —
    # each team always works on exactly one challenge.
    active = (
        await session.execute(
            select(Instance)
            .where(
                Instance.team_id == team_id,
                Instance.status == InstanceStatus.running,
                Instance.challenge_id != challenge.id,
            )
            .order_by(Instance.started_at.desc())
        )
    ).scalars().all()
    for other in active:
        await _stop(session, other.id, actor_id=actor_id)

    members = await _member_credentials(session, team_id)
    if not members:
        raise OrchestratorError(
            f"Team {team.name} has no members — nobody can log in to the "
            "instance."
        )

    # --- docker: network, container, users --------------------------------
    name = container_name(challenge.code, team_id, team.name)
    network = await ensure_team_network(team_id)

    # A leftover container from a previous run would block the name; clear it.
    if await _container_exists(name):
        await _remove_container(name)

    code, _out, err = await run_docker(
        "run",
        "-d",
        "--name",
        name,
        *harden_flags(),
        "--network",
        network,
        challenge.docker_image,
        "sleep",
        "infinity",
        timeout=_settings.docker_launch_timeout,
    )
    if code != 0:
        # "no such image": pull once and retry, so a cold host still works.
        if "unable to find image" in err.lower() or "not found" in err.lower():
            pull_code, _pout, perr = await run_docker(
                "pull", challenge.docker_image, timeout=_settings.docker_launch_timeout
            )
            if pull_code != 0:
                raise OrchestratorError(
                    f"Image {challenge.docker_image} not found: {perr.strip()}"
                )
            code, _out, err = await run_docker(
                "run",
                "-d",
                "--name",
                name,
                *harden_flags(),
                "--network",
                network,
                challenge.docker_image,
                "sleep",
                "infinity",
                timeout=_settings.docker_launch_timeout,
            )
        if code != 0:
            raise OrchestratorError(
                f"Failed to start container {name}: {err.strip()}"
            )

    # --- record + provision ----------------------------------------------
    instance = existing if existing is not None else Instance(
        challenge_id=challenge.id, team_id=team_id
    )
    instance.container_name = name
    instance.status = InstanceStatus.running
    instance.started_at = _now()
    instance.stopped_at = None
    instance.terminal_available = False

    if existing is None:
        session.add(instance)
        await session.flush()  # assigns instance.id

    # A first launch of this instance gets a fresh salt; a relaunch reuses the
    # stored one so a team does not lose flags it already found.
    #
    # 7 hex digits = 28 bits. The column is a signed INT (max 2147483647), so
    # more digits overflow it and the launch dies with a DataError. 28 bits of
    # per-launch entropy is ample: the ladder also mixes in team and challenge.
    if instance.launch_id is None:
        instance.launch_id = int(fresh_salt()[:7], 16)

    # Users are provisioned *after* the DB row exists: if useradd fails we
    # want the failure recorded against a real instance, not silently lost.
    try:
        await _provision_users(name, members)
        instance.terminal_available = True
    except OrchestratorError:
        instance.terminal_available = False
        raise

    # This team's own ladder is generated and persisted before seeding, so
    # the container and the scoreboard always agree on the answer key.
    await ladder_for(session, team_id, challenge.id, str(instance.launch_id))

    # Flags are seeded last and never abort the launch: a container that is up
    # but unsolved is a better outcome than one that never came up, and the
    # operator sees the message either way.
    init_warning = await _seed_flags(session, challenge, instance, team_id)

    await session.commit()
    await _audit(
        session,
        "instance.launch",
        f"instance:{instance.id}",
        name,
        user_id=actor_id,
    )
    if init_warning:
        await _audit(
            session,
            "instance.init_warning",
            f"instance:{instance.id}",
            init_warning[:255],
            user_id=actor_id,
        )
        await notify(init_warning)
    # F5: tell every open browser that the container is up.
    await notify(f"{challenge.code} started for {team.name}")
    return instance


async def launch_all(
    db: AsyncSession | None = None, actor_id: int | None = None
) -> dict:
    """Launch every enabled challenge for every team (operator bulk action).

    Returns a summary dict `{"launched": n, "skipped": n, "failed": [(target, msg)]}`.
    Individual failures never abort the loop — one broken image must not stop
    the other teams from getting their containers.
    """
    launched = skipped = 0
    failed: list[tuple[str, str]] = []

    async with _scope(db) as session:
        challenges = (
            await session.execute(
                select(Challenge)
                .where(Challenge.enabled == True)  # noqa: E712
                .order_by(Challenge.code)
            )
        ).scalars().all()
        teams = (await session.execute(select(Team).order_by(Team.id))).scalars().all()

        for team in teams:
            for challenge in challenges:
                target = f"{challenge.code}/{team.name}"
                try:
                    await _launch(session, challenge.code, team.id, actor_id=actor_id)
                    launched += 1
                except OrchestratorError as exc:
                    # "already running" is the normal outcome of a second click.
                    if isinstance(exc, AlreadyRunningError):
                        skipped += 1
                    else:
                        failed.append((target, str(exc)))
                except Exception as exc:  # pragma: no cover - unexpected
                    failed.append((target, f"unexpected error: {exc}"))

        if actor_id is not None:
            await _audit(
                session,
                "instance.launch_all",
                "bulk",
                f"launched={launched} skipped={skipped} failed={len(failed)}",
            )
            await session.commit()

    return {"launched": launched, "skipped": skipped, "failed": failed}


# --------------------------------------------------------------------------
# Stop
# --------------------------------------------------------------------------


async def stop_instance(
    instance_id: int,
    db: AsyncSession | None = None,
    actor_id: int | None = None,
) -> None:
    """Stop and remove one instance; mark it stopped in the database.

    Raises :class:`OrchestratorError` when the instance is unknown or not
    running (stopping twice is a mistake the operator should see).
    """
    async with _scope(db) as session:
        await _stop(session, instance_id, actor_id=actor_id)


async def _stop(
    session: AsyncSession, instance_id: int, actor_id: int | None = None
) -> None:
    instance = await session.get(Instance, instance_id)
    if instance is None:
        raise OrchestratorError(f"Instance {instance_id} does not exist.")
    if instance.status != InstanceStatus.running:
        raise OrchestratorError(
            f"Instance {instance_id} is not running (status: {instance.status.value})."
        )

    name = instance.container_name
    # `docker stop` on an already-exited container still succeeds; only a
    # missing container is an error, and that simply means "already gone".
    code, _out, err = await run_docker("stop", name)
    if code != 0 and "no such" not in err.lower():
        raise OrchestratorError(f"Failed to stop container {name}: {err.strip()}")

    code, _out, err = await run_docker("rm", name)
    if code != 0 and "no such" not in err.lower():
        raise OrchestratorError(f"Failed to remove container {name}: {err.strip()}")

    instance.status = InstanceStatus.stopped
    instance.stopped_at = _now()
    instance.terminal_available = False
    await session.commit()
    await _audit(
        session, "instance.stop", f"instance:{instance_id}", name, user_id=actor_id
    )
    # F5: tell every open browser that the container is gone.
    challenge = await session.get(Challenge, instance.challenge_id)
    team = await session.get(Team, instance.team_id)
    code_str = challenge.code if challenge else "?"
    team_name = team.name if team else "?"
    await notify(f"{code_str} stopped for {team_name}")


# --------------------------------------------------------------------------
# Check / poll
# --------------------------------------------------------------------------


# Docker words a container that no longer exists with one of these on stderr.
# Case-insensitive on purpose: the real CLI says "error: no such object: <name>"
# while older versions and the test fake say "Error: No such object: <name>".
_MISSING_OBJECT = "no such object", "no such container"


def _is_missing(err: str) -> bool:
    """True when docker refused because the container *does not exist*.

    This is the one docker failure that is safe to act on: the container is
    gone for good, so there is nothing left to reconcile against. Every other
    non-zero exit (daemon down, socket permission, timeout) says nothing about
    the container's real state and must be treated as "unknown".
    """
    lowered = err.lower()
    return any(marker in lowered for marker in _MISSING_OBJECT)


async def inspect_container(name: str) -> dict:
    """`docker inspect` parsed into `{status, health}`.

    `status` is one of `running`, `stopped` or `error`. `stopped` is returned
    both for a container that exited and for one that has been removed — both
    are authoritative. `error` means docker itself failed and the container's
    state is genuinely unknown; callers must not draw conclusions from it.
    """
    code, out, err = await run_docker(
        "inspect",
        "--format",
        "{{.State.Status}}|{{.State.Running}}|{{.State.ExitCode}}|{{.State.Error}}",
        name,
    )
    if code != 0:
        if _is_missing(err):
            # Removed container: definitely not running, not a docker hiccup.
            return {
                "status": "stopped",
                "health": {"state": "removed", "missing": True},
            }
        return {
            "status": "error",
            "health": {"error": err.strip() or f"docker inspect {name} failed"},
        }

    parts = out.strip().split("|")
    state = parts[0] if parts else ""
    running = len(parts) > 1 and parts[1].lower() == "true"
    return {
        "status": "running" if (running and state == "running") else "stopped",
        "health": {
            "state": state,
            "running": running,
            "exit_code": parts[2] if len(parts) > 2 else "",
            "error": parts[3] if len(parts) > 3 else "",
        },
    }


async def check_instance(instance_id: int, db: AsyncSession | None = None) -> dict:
    """Re-inspect one instance and return `{status, health}`.

    Also reconciles the database: a container that died on its own is marked
    stopped here, so the UI never shows a stale "running" badge.
    """
    async with _scope(db) as session:
        instance = await session.get(Instance, instance_id)
        if instance is None:
            raise OrchestratorError(f"Instance {instance_id} does not exist.")

        info = await inspect_container(instance.container_name)
        if info["status"] != "running" and instance.status == InstanceStatus.running:
            instance.status = InstanceStatus.stopped
            instance.stopped_at = _now()
            instance.terminal_available = False
            await session.commit()
        return info


async def poll_once(db: AsyncSession | None = None) -> int:
    """One pass of the status poller; returns how many rows changed.

    Split out from :func:`poll_instance_status` so tests can drive a single
    deterministic pass instead of fighting an infinite loop.
    """
    changed = 0
    async with _scope(db) as session:
        rows = (
            await session.execute(
                select(Instance).where(Instance.status == InstanceStatus.running)
            )
        ).scalars().all()

        for instance in rows:
            info = await inspect_container(instance.container_name)
            # "error" means docker itself failed, which says nothing about the
            # container: a healthy container must survive a daemon hiccup.
            # "stopped" covers both an exited container and a removed one.
            if info["status"] == "stopped":
                instance.status = InstanceStatus.stopped
                instance.stopped_at = _now()
                instance.terminal_available = False
                changed += 1

        if changed:
            await session.commit()
    return changed


async def poll_instance_status() -> None:
    """Background task: reconcile the database with docker every N seconds.

    Started from the app lifespan (app.py) and cancelled on shutdown. Any
    unexpected error is logged and the loop keeps going — one bad container
    must not kill the poller for everybody else.
    """
    while True:
        try:
            await poll_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[ctfx] instance poll failed: {exc}")
        await asyncio.sleep(_settings.orchestrator_poll_seconds)


# --------------------------------------------------------------------------
# Audit trail
# --------------------------------------------------------------------------


async def _audit(
    session: AsyncSession,
    action: str,
    target: str,
    detail: str = "",
    user_id: int | None = None,
) -> None:
    """Append one row to the audit trail.

    `user_id` names the operator who triggered the action when known;
    NULL means a system action (background poller, auto-launch).
    """
    session.add(
        AuditLog(action=action, target=target, detail=detail, user_id=user_id)
    )
    await session.commit()


async def running_codes_for_team(db: AsyncSession, team_id: int | None) -> set[str]:
    """Codes of challenges with a running instance for `team_id` (or empty)."""
    if team_id is None:
        return set()
    rows = await db.execute(
        select(Challenge.code)
        .join(Instance, Instance.challenge_id == Challenge.id)
        .where(Instance.team_id == team_id, Instance.status == InstanceStatus.running)
    )
    return set(rows.scalars().all())


# --------------------------------------------------------------------------
# Operator routes: instance management
# --------------------------------------------------------------------------


def _redirect(message: str, error: bool = False) -> RedirectResponse:
    """Back to the instance list with a one-shot banner message."""
    key = "err" if error else "msg"
    return RedirectResponse(f"/admin/instances?{key}={quote(message)}", status_code=303)


@router.get("/admin/instances")
@require_role("operator")
async def instance_list(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """All instances plus the launch form.

    Running instances come first, then the stopped ones — each group in
    alphabetical order by team name.
    """
    rows = (
        await db.execute(
            select(Instance, Challenge, Team)
            .join(Challenge, Challenge.id == Instance.challenge_id)
            .join(Team, Team.id == Instance.team_id)
        )
    ).all()

    # Running first, then everything else; alphabetical by team within groups.
    running_value = InstanceStatus.running.value
    rows.sort(
        key=lambda r: (
            0 if r[0].status.value == running_value else 1,
            r[2].name,
            r[1].code,
        )
    )

    # Dropdown data for the launch form.
    all_challenges = (
        await db.execute(select(Challenge).order_by(Challenge.code))
    ).scalars().all()
    all_teams = (await db.execute(select(Team).order_by(Team.name))).scalars().all()

    return templates.TemplateResponse(
        request,
        "admin/instance_list.html",
        {
            "user": request.state.user,
            "active": "instances",
            "rows": rows,
            "challenges": all_challenges,
            "teams": all_teams,
            "message": request.query_params.get("msg"),
            "error": request.query_params.get("err"),
        },
    )


@router.post("/admin/instances/launch")
@require_role("operator")
async def instance_launch(
    request: Request,
    db: AsyncSession = Depends(get_db),
    challenge_code: str = Form(...),
    scope: str = Form("all"),
    team_ids: list[int] = Form(default=[]),
):
    """Launch one challenge for one team, all teams, or a picked set.

    `scope=all` launches for every team; `scope=select` uses the checked
    `team_ids`. One challenge per team is enforced, so relaunching a team
    replaces whatever it was running.
    """
    if scope == "select":
        targets = team_ids
        if not targets:
            return _redirect("Pick at least one team.", error=True)
    else:
        all_team_ids = (await db.execute(select(Team.id))).scalars().all()
        targets = list(all_team_ids)

    started: list[str] = []
    errors: list[str] = []
    for team_id in targets:
        try:
            instance = await launch_instance(
                challenge_code, team_id, db=db, actor_id=request.state.user.id
            )
            started.append(instance.container_name)
        except OrchestratorError as exc:
            errors.append(f"team {team_id}: {exc}")

    if started and not errors:
        return _redirect(f"{challenge_code} started ({len(started)} team(s)).")
    if started:
        return _redirect(
            f"{challenge_code} started for {len(started)} team(s); "
            f"{len(errors)} failed: {'; '.join(errors)}",
            error=True,
        )
    return _redirect(
        f"Could not start {challenge_code}: {'; '.join(errors)}", error=True
    )


@router.post("/admin/instances/launch-all")
@require_role("operator")
async def instance_launch_all(
    request: Request, db: AsyncSession = Depends(get_db)
):
    """Bulk action: every enabled challenge for every team."""
    summary = await launch_all(db=db, actor_id=request.state.user.id)
    message = (
        f"{summary['launched']} started, {summary['skipped']} already running, "
        f"{len(summary['failed'])} failed."
    )
    if summary["failed"]:
        # Show the first failure inline; the full list stays in the audit log.
        target, detail = summary["failed"][0]
        message += f" First error: {target}: {detail}"
        return _redirect(message, error=True)
    return _redirect(message)


@router.post("/admin/instances/{instance_id}/stop")
@require_role("operator")
async def instance_stop(
    request: Request, instance_id: int, db: AsyncSession = Depends(get_db)
):
    """Stop and remove one container."""
    try:
        await stop_instance(instance_id, db=db, actor_id=request.state.user.id)
    except OrchestratorError as exc:
        return _redirect(str(exc), error=True)
    return _redirect(f"Instance {instance_id} stopped.")


@router.post("/admin/instances/{instance_id}/check")
@require_role("operator")
async def instance_check(
    request: Request, instance_id: int, db: AsyncSession = Depends(get_db)
):
    """JSON status of one container — the HTMX "Check" button posts here."""
    try:
        info = await check_instance(instance_id, db=db)
    except OrchestratorError as exc:
        return JSONResponse({"status": "error", "health": {"error": str(exc)}}, status_code=404)
    return JSONResponse({"id": instance_id, **info})


# --------------------------------------------------------------------------
# Player route: own team's instance for one challenge
# --------------------------------------------------------------------------


async def _instance_for(db: AsyncSession, code: str, team_id: int):
    """The instance row for one challenge + team, or None."""
    return (
        await db.execute(
            select(Instance)
            .join(Challenge, Challenge.id == Instance.challenge_id)
            .where(Challenge.code == code, Instance.team_id == team_id)
        )
    ).scalar_one_or_none()


@router.post("/challenge/{code}/instance")
async def challenge_instance(request: Request, code: str, db: AsyncSession = Depends(get_db)):
    """Start (or refresh) this user's team instance for `code`.

    Returns the `_instance_status.html` fragment so HTMX can swap it in place
    on the challenge detail page. Player-facing on purpose: it always acts on
    the *caller's own* team, never on an arbitrary team id.
    """
    user = getattr(request.state, "user", None)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    membership = (
        await db.execute(
            select(Membership).where(Membership.user_id == user.id).limit(1)
        )
    ).scalar_one_or_none()
    team_id = membership.team_id if membership is not None else None

    instance = None
    error = None
    if team_id is None:
        error = "You are not in a team — ask for an invite code."
    else:
        instance = await _instance_for(db, code, team_id)

        if instance is not None and instance.status == InstanceStatus.running:
            # Already running: just re-inspect so the badge is truthful.
            info = await check_instance(instance.id, db=db)
            error = None if info["status"] == "running" else "Instance is stopped."
        else:
            try:
                await launch_instance(code, team_id, db=db, actor_id=user.id)
                instance = await _instance_for(db, code, team_id)
            except OrchestratorError as exc:
                error = str(exc)

    return templates.TemplateResponse(
        request,
        "_instance_status.html",
        {
            "user": user,
            "code": code,
            "team_id": team_id,
            "instance": instance if team_id is not None else None,
            "error": error,
        },
    )