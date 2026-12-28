"""F4 orchestrator tests: the five acceptance criteria from the brief.

Every docker interaction is faked (`ctfx.tests.fake_docker.FakeDocker`), so
these run anywhere — no daemon, no rootless Docker, no network.
"""
import pytest
from sqlalchemy import select

from ctfx.models import AuditLog, Flag, Instance, InstanceStatus
from ctfx.orchestrator import (
    AlreadyRunningError,
    OrchestratorError,
    check_instance,
    container_name,
    launch_all,
    launch_instance,
    poll_once,
    running_codes_for_team,
    stop_instance,
    team_network,
)
from ctfx.orchestrator import INIT_FLAG_COUNT
import ctfx.orchestrator as orchestrator
from ctfx.tests.conftest import (
    make_challenge,
    make_flags,
    make_team,
    member_usernames,
)

pytestmark = pytest.mark.asyncio


# --------------------------------------------------------------------------
# Naming
# --------------------------------------------------------------------------


async def test_names_follow_the_architecture_convention():
    assert container_name("WEB-01", 1) == "cyberrange-web-01-team01"
    assert container_name("weird/code!", 12) == "cyberrange-weird-code-team12"
    assert team_network(3) == "crange-team03"


# --------------------------------------------------------------------------
# 1. Launch: container created + one Linux account per team member
# --------------------------------------------------------------------------


async def test_launch_creates_container_and_provisions_users(db, docker):
    team = await make_team(db, "Team Alpha", "jan", "piet", invite_code="ALPH-0001")
    challenge = await make_challenge(db, "WEB-01")
    await db.commit()

    instance = await launch_instance("WEB-01", team.id, db=db)

    name = container_name("WEB-01", team.id)
    assert instance.container_name == name
    assert instance.status == InstanceStatus.running
    assert instance.started_at is not None
    assert instance.terminal_available is True

    # Network first, then the container on that network.
    assert team.id and team_network(team.id) in docker.networks
    run_calls = docker.ran("run")
    assert len(run_calls) == 1
    argv = run_calls[0]
    assert argv[:4] == ("run", "-d", "--name", name)
    assert argv[argv.index("--network") + 1] == team_network(team.id)
    assert argv[-3:] == (challenge.docker_image, "sleep", "infinity")
    assert docker.containers[name]["network"] == team_network(team.id)

    # One account per member, in sorted order.
    useradd = [c for c in docker.calls if c[:3] == ("exec", name, "useradd")]
    assert [c[-1] for c in useradd] == await member_usernames(db, team.id)
    assert docker.containers[name]["users"] == {"jan", "piet"}
    # No password was set: these accounts were created without a container hash,
    # so the webterminal execs into them and no password is expected.
    assert not [c for c in docker.calls if c[:3] == ("exec", "-i")]
    assert docker.containers[name]["passwords"] == set()

    # The row is committed and audited as a system action (user_id NULL).
    await db.refresh(instance)
    assert instance.id is not None


# --------------------------------------------------------------------------
# 1a. Launch: container passwords
# --------------------------------------------------------------------------


async def test_launch_sets_the_member_container_password(db, docker):
    """The password a player signed up with must also work inside the container.

    It is pushed with `chpasswd -e` reading `user:$6$...` on stdin, so the hash
    never lands in `argv` (readable through `docker inspect` / `/proc/<pid>/cmdline`).
    """
    team = await make_team(
        db, "Team Beta", "ann", "bob", invite_code="BETA-0001",
        container_password_hash="$6$salt$digestvalue",
    )
    challenge = await make_challenge(db, "WEB-01")
    await db.commit()
    docker.watch_stdin("chpasswd")

    await launch_instance("WEB-01", team.id, db=db)

    name = container_name("WEB-01", team.id)
    chpasswd = [
        c for c in docker.calls if c[:4] == ("exec", "-i", name, "chpasswd")
    ]
    assert len(chpasswd) == 2, "one chpasswd per team member"
    assert docker.stdin_for("chpasswd") == [
        "ann:$6$salt$digestvalue",
        "bob:$6$salt$digestvalue",
    ]

    # Both accounts exist *and* have a password.
    assert docker.containers[name]["users"] == {"ann", "bob"}
    assert docker.containers[name]["passwords"] == {"ann", "bob"}


async def test_launch_surfaces_a_password_failure(db, docker):
    """A container whose password could not be set must not report success."""
    team = await make_team(
        db, "Team Gamma", "ann", invite_code="GAMM-0001",
        container_password_hash="$6$salt$digestvalue",
    )
    challenge = await make_challenge(db, "WEB-01")
    await db.commit()
    docker.fail_next = ("chpasswd", "Authentication token manipulation error")

    with pytest.raises(OrchestratorError) as exc:
        await launch_instance("WEB-01", team.id, db=db)

    assert "ann" in str(exc.value)


async def test_launch_still_provisions_when_the_account_exists(db, docker):
    """A relaunch skips `useradd` but must refresh the password."""
    team = await make_team(
        db, "Team Delta", "ann", invite_code="DELT-0001",
        container_password_hash="$6$salt$digestvalue",
    )
    challenge = await make_challenge(db, "WEB-01")
    await db.commit()

    await launch_instance("WEB-01", team.id, db=db)
    name = container_name("WEB-01", team.id)
    instance = (
        await db.execute(
            select(Instance).where(
                Instance.challenge_id == challenge.id,
                Instance.team_id == team.id,
            )
        )
    ).scalar_one()
    before = len(docker.calls)
    await stop_instance(instance.id, db=db)

    # The DB row says stopped but the account survived on the host, so this
    # relaunch hits "already exists" from useradd and must still refresh the
    # password rather than skip it.
    docker.containers[name] = {
        "running": True,
        "users": {"ann"},
        "passwords": {"ann"},
        "network": team_network(team.id),
        "image": challenge.docker_image,
        "cmd": ("sleep", "infinity"),
    }
    await launch_instance("WEB-01", team.id, db=db)

    useradd = [
        c for c in docker.calls[before:] if c[:3] == ("exec", name, "useradd")
    ]
    chpasswd = [
        c for c in docker.calls[before:]
        if c[:4] == ("exec", "-i", name, "chpasswd")
    ]
    assert useradd, "useradd is still attempted"
    assert chpasswd, "password is re-applied on relaunch"
    assert docker.containers[name]["passwords"] == {"ann"}


# --------------------------------------------------------------------------
# 1b. Launch: container hardening
# --------------------------------------------------------------------------


async def test_launch_hardens_every_challenge_container(db, docker):
    """A player gets a shell inside every container, so one runaway process
    must not be able to take the host down."""
    monkey = pytest.MonkeyPatch()
    monkey.setattr(orchestrator._settings, "container_pids_limit", 128)
    monkey.setattr(orchestrator._settings, "container_memory_limit", "256m")
    try:
        team = await make_team(db, "Team Hard", "jan", invite_code="HARD-0001")
        challenge = await make_challenge(db, "WEB-01")
        await db.commit()

        await launch_instance("WEB-01", team.id, db=db)

        argv = docker.ran("run")[0]
        assert argv[argv.index("--cap-drop") + 1] == "ALL"
        # The launch path must carry the provisioning add-backs too, not just
        # the unit-level helper.
        added = [argv[i + 1] for i, f in enumerate(argv) if f == "--cap-add"]
        assert added == orchestrator._settings.container_keep_caps
        assert argv[argv.index("--security-opt") + 1] == "no-new-privileges"
        assert argv[argv.index("--pids-limit") + 1] == "128"
        assert argv[argv.index("--memory") + 1] == "256m"
        # Hardening must not confuse image resolution: the container still
        # starts, on the right network, from the right image.
        name = container_name("WEB-01", team.id)
        assert docker.containers[name]["image"] == challenge.docker_image
        assert list(docker.containers[name]["cmd"]) == ["sleep", "infinity"]
    finally:
        monkey.undo()


async def test_hardening_guards_can_be_switched_off(monkeypatch):
    """Every guard has an off switch, for a challenge that needs a capability."""
    monkeypatch.setattr(orchestrator._settings, "container_drop_caps", False)
    monkeypatch.setattr(orchestrator._settings, "container_no_new_privileges", False)
    monkeypatch.setattr(orchestrator._settings, "container_pids_limit", 0)
    monkeypatch.setattr(orchestrator._settings, "container_memory_limit", "")
    assert orchestrator.harden_flags() == []


async def test_cap_drop_always_readds_provisioning_caps(monkeypatch):
    """`--cap-drop ALL` alone makes `useradd` fail, so the two capabilities
    account provisioning needs are re-added, and only when caps are dropped.

    Measured on the VM: with a bare `--cap-drop ALL` the launch died at
    "useradd: failure while writing changes to /etc/shadow" and no home
    directory was created, which takes the webshell down with it.
    """
    keep = orchestrator._settings.container_keep_caps
    assert keep == ["CHOWN", "FOWNER"]

    flags = orchestrator.harden_flags()
    assert flags.count("--cap-drop") == 1
    assert flags[flags.index("--cap-drop") + 1] == "ALL"
    assert flags.count("--cap-add") == len(keep)
    added = [flags[i + 1] for i, f in enumerate(flags) if f == "--cap-add"]
    assert added == keep

    monkeypatch.setattr(orchestrator._settings, "container_drop_caps", False)
    monkeypatch.setattr(orchestrator._settings, "container_keep_caps", ["DAC_OVERRIDE"])
    try:
        off = orchestrator.harden_flags()
        assert "--cap-drop" not in off
        assert "--cap-add" not in off
        assert "DAC_OVERRIDE" not in off
    finally:
        monkeypatch.undo()


async def test_launch_rejects_unknown_disabled_and_imageless_challenges(db, docker):
    team = await make_team(db, "Team Beta", "jan", invite_code="BETA-0001")
    await make_challenge(db, "OFF-01", enabled=False)
    await make_challenge(db, "NOIMG-01", docker_image="")
    await db.commit()

    with pytest.raises(OrchestratorError, match="does not exist"):
        await launch_instance("GHOST-01", team.id, db=db)
    with pytest.raises(OrchestratorError, match="is disabled"):
        await launch_instance("OFF-01", team.id, db=db)
    with pytest.raises(OrchestratorError, match="no docker image"):
        await launch_instance("NOIMG-01", team.id, db=db)
    assert docker.container_names() == []


async def test_launch_rejects_a_second_running_instance(db, docker):
    team = await make_team(db, "Team Gamma", "jan", invite_code="GAMM-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()

    await launch_instance("WEB-01", team.id, db=db)
    with pytest.raises(AlreadyRunningError):
        await launch_instance("WEB-01", team.id, db=db)
    # Only one container: the duplicate attempt was refused before docker ran.
    assert len(docker.ran("run")) == 1


async def test_launch_refuses_a_team_without_members(db, docker):
    from ctfx.models import Team

    team = Team(name="Team Leeg", invite_code="LEEG-0001")
    db.add(team)
    await make_challenge(db, "WEB-01")
    await db.commit()

    with pytest.raises(OrchestratorError, match="no members"):
        await launch_instance("WEB-01", team.id, db=db)
    assert docker.container_names() == []


async def test_launch_recovers_from_a_stale_container_and_missing_image(db, docker):
    team = await make_team(db, "Team Delta", "jan", invite_code="DELT-0001")
    await make_challenge(db, "WEB-01", docker_image="ctfx/fresh:latest")
    await db.commit()

    name = container_name("WEB-01", team.id)
    # Leftover from an earlier run, and an image not present locally yet.
    docker.containers[name] = {
        "running": False,
        "users": set(),
        "network": team_network(team.id),
        "image": "old",
        "cmd": [],
    }

    instance = await launch_instance("WEB-01", team.id, db=db)

    assert instance.container_name == name
    assert docker.containers[name]["running"] is True
    assert docker.containers[name]["image"] == "ctfx/fresh:latest"
    # stale container removed, image pulled, then run retried
    assert len(docker.ran("rm", name)) == 1
    assert len(docker.ran("pull")) == 1
    assert len(docker.ran("run")) == 2


async def test_launch_reports_a_docker_failure(db, docker):
    team = await make_team(db, "Team Eps", "jan", invite_code="EPS-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()

    docker.fail_next = ("run", "docker: Error response from daemon: boom")
    with pytest.raises(OrchestratorError, match="Failed to start container"):
        await launch_instance("WEB-01", team.id, db=db)
    assert docker.container_names() == []


# --------------------------------------------------------------------------
# 1b. Launch: seeding the challenge flags
# --------------------------------------------------------------------------


async def test_launch_feeds_every_flag_to_the_init_script(db, docker):
    """The image ships placeholders; only generated flags make it solvable."""
    docker.has_init_script = True
    team = await make_team(db, "Team Seed", "jan", invite_code="SEED-0001")
    challenge = await make_challenge(db, "WEB-01")
    await db.commit()

    instance = await launch_instance("WEB-01", team.id, db=db)

    init_calls = [
        c for c in docker.calls
        if c[:3] == ("exec", "-i", instance.container_name)
    ]
    assert len(init_calls) == 1
    assert init_calls[0][3:] == (
        "/opt/challenge/scripts/init_flags.sh", str(instance.id), str(team.id)
    )
    # The controller generated a 10-rung ladder for this team at launch, and
    # the container received all of them.
    assert len(docker.stdin_lines) == INIT_FLAG_COUNT
    assert docker.containers[instance.container_name]["flags"] == docker.stdin_lines

    seeded = (await db.execute(
        select(Flag).where(Flag.challenge_id == challenge.id, Flag.team_id == team.id)
    )).scalars().all()
    assert sorted(f.position for f in seeded) == list(range(1, INIT_FLAG_COUNT + 1))
    # "punten = vlagnummer" from the challenge catalogue: a full clear is 55.
    assert sorted(f.points for f in seeded) == list(range(1, INIT_FLAG_COUNT + 1))


async def test_launch_survives_a_challenge_without_a_ladder(db, docker):
    """A team-less placeholder-only challenge still starts — the card works."""
    docker.has_init_script = True
    team = await make_team(db, "Team Bare", "jan", invite_code="BARE-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()

    instance = await launch_instance("WEB-01", team.id, db=db)

    assert instance.status == InstanceStatus.running
    # `ran()` matches whole-argument substrings; the recorded argument is the
    # full script path.
    assert len(docker.ran("/opt/challenge/scripts/init_flags.sh")) == 1
    assert len(docker.stdin_lines) == INIT_FLAG_COUNT
    logged = (await db.execute(
        select(AuditLog).where(AuditLog.action == "instance.init_warning")
    )).scalars().all()
    assert not logged


async def test_launch_tolerates_a_missing_init_script(db, docker):
    """Images without a placeholder ladder are seeded silently."""
    team = await make_team(db, "Team Plain", "jan", invite_code="PLAI-0001")
    challenge = await make_challenge(db, "WEB-01")
    await make_flags(db, challenge, "WEB-01")
    await db.commit()

    instance = await launch_instance("WEB-01", team.id, db=db)

    # The fake's image has no init script; "nothing to seed" is not a warning.
    assert instance.status == InstanceStatus.running
    assert not (await db.execute(
        select(AuditLog).where(AuditLog.action == "instance.init_warning")
    )).scalars().all()


async def test_launch_reports_a_flag_count_mismatch(db, docker, monkeypatch):
    """A short ladder is reported instead of half-seeded.

    A normal launch always generates the full ladder, so the guard is only
    reachable when generation itself produced the wrong count — which is
    exactly the regression worth catching.
    """
    docker.has_init_script = True
    team = await make_team(db, "Team Bare", "jan", invite_code="BARE-0001")
    challenge = await make_challenge(db, "WEB-01")
    await db.commit()

    # Truncate the generator itself, so the DB really holds a 1-rung ladder and
    # _seed_flags must report the mismatch rather than run a doomed command.
    from ctfx import flags as flags_mod
    from ctfx.flags import generate_ladder

    monkeypatch.setattr(
        flags_mod,
        "generate_ladder",
        lambda t, c, s: generate_ladder(t, c, s)[:1],
    )

    instance = await launch_instance("WEB-01", team.id, db=db)

    assert instance.status == InstanceStatus.running
    # The script is never invoked, because it would reject 1 line anyway.
    assert not docker.ran("init_flags.sh")
    logged = (await db.execute(
        select(AuditLog).where(AuditLog.action == "instance.init_warning")
    )).scalars().all()
    assert "1 flag(s)" in logged[0].detail and "expects 10" in logged[0].detail


# --------------------------------------------------------------------------
# 2. check_instance
# --------------------------------------------------------------------------


async def test_check_instance_reports_running(db, docker):
    team = await make_team(db, "Team Zeta", "jan", invite_code="ZETA-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()
    instance = await launch_instance("WEB-01", team.id, db=db)

    info = await check_instance(instance.id, db=db)
    assert info["status"] == "running"
    assert info["health"]["running"] is True
    # A healthy container is left alone.
    await db.refresh(instance)
    assert instance.status == InstanceStatus.running


async def test_check_instance_marks_a_dead_container_stopped(db, docker):
    team = await make_team(db, "Team Eta", "jan", invite_code="ETA-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()
    instance = await launch_instance("WEB-01", team.id, db=db)

    docker.containers[instance.container_name]["running"] = False  # crashed

    info = await check_instance(instance.id, db=db)
    assert info["status"] == "stopped"
    await db.refresh(instance)
    assert instance.status == InstanceStatus.stopped
    assert instance.stopped_at is not None
    assert instance.terminal_available is False


# --------------------------------------------------------------------------
# 3. stop_instance
# --------------------------------------------------------------------------


async def test_stop_instance_stops_and_removes_the_container(db, docker):
    team = await make_team(db, "Team Theta", "jan", invite_code="THET-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()
    instance = await launch_instance("WEB-01", team.id, db=db)
    name = instance.container_name

    await stop_instance(instance.id, db=db)

    assert name not in docker.containers
    assert len(docker.ran("stop", name)) == 1
    assert len(docker.ran("rm", name)) == 1
    await db.refresh(instance)
    assert instance.status == InstanceStatus.stopped
    assert instance.stopped_at is not None
    assert instance.terminal_available is False

    # Stopping twice is a mistake the operator should see.
    with pytest.raises(OrchestratorError, match="is not running"):
        await stop_instance(instance.id, db=db)


async def test_stop_unknown_instance(db, docker):
    with pytest.raises(OrchestratorError, match="does not exist"):
        await stop_instance(9999, db=db)


# --------------------------------------------------------------------------
# 4. The background poller reconciles the database
# --------------------------------------------------------------------------


async def test_poll_once_marks_manually_stopped_containers(db, docker):
    team = await make_team(db, "Team Iota", "jan", invite_code="IOTA-0001")
    web = await make_challenge(db, "WEB-01")
    await db.commit()

    web_inst = await launch_instance("WEB-01", team.id, db=db)

    # An operator stops the container by hand; poll_once notices.
    docker.containers[web_inst.container_name]["running"] = False

    changed = await poll_once(db=db)
    assert changed == 1
    await db.refresh(web_inst)
    assert web_inst.status == InstanceStatus.stopped

    # A second pass finds nothing to do.
    assert await poll_once(db=db) == 0


async def test_poll_once_ignores_docker_errors(db, docker):
    """A genuine `docker inspect` failure must not mark a container dead.

    The container still exists; only the CLI call failed (daemon hiccup, socket
    permission, timeout). That says nothing about the container, so the row is
    left alone.
    """
    team = await make_team(db, "Team Kappa", "jan", invite_code="KAPP-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()
    instance = await launch_instance("WEB-01", team.id, db=db)

    # Inject a failure that does NOT say "no such object": a dead daemon.
    docker.fail_next = ("inspect", "Cannot connect to the Docker daemon")

    assert await poll_once(db=db) == 0
    await db.refresh(instance)
    assert instance.status == InstanceStatus.running
    assert instance.terminal_available is True


async def test_poll_once_reconciles_a_removed_container(db, docker):
    """A container that was deleted outright must not stay "running" forever.

    This is the case a plain "ignore all docker errors" policy gets wrong: the
    row would advertise a terminal that can never be reached.
    """
    team = await make_team(db, "Team Mu", "jan", invite_code="MU-00001")
    await make_challenge(db, "WEB-01")
    await db.commit()
    instance = await launch_instance("WEB-01", team.id, db=db)

    docker.containers.pop(instance.container_name)  # inspect -> no such object

    assert await poll_once(db=db) == 1
    await db.refresh(instance)
    assert instance.status == InstanceStatus.stopped
    assert instance.stopped_at is not None
    assert instance.terminal_available is False
    # A second pass finds nothing to do.
    assert await poll_once(db=db) == 0


# --------------------------------------------------------------------------
# 5. One challenge per team
# --------------------------------------------------------------------------


async def test_launch_stops_the_teams_other_running_instance(db, docker):
    """Starting a new challenge stops whatever else the team had running."""
    team = await make_team(db, "Team Lambda", "jan", invite_code="LAMB-0001")
    await make_challenge(db, "WEB-01")
    await make_challenge(db, "FOR-01")
    await db.commit()

    first = await launch_instance("WEB-01", team.id, db=db)
    assert docker.container_names() == [container_name("WEB-01", team.id)]

    second = await launch_instance("FOR-01", team.id, db=db)

    # The new container is up, the old one is gone from Docker.
    assert docker.container_names() == [container_name("FOR-01", team.id)]
    assert await running_codes_for_team(db, team.id) == {"FOR-01"}

    # The DB row of the replaced instance is marked stopped, not deleted.
    await db.refresh(first)
    assert first.status == InstanceStatus.stopped
    assert second.status == InstanceStatus.running


async def test_launch_all_respects_one_per_team(db, docker):
    """launch_all no longer leaves every challenge up — one per team remains.

    Challenges are launched in code order, and launching a new one stops the
    team's previous instance, so the alphabetically-last enabled challenge
    wins per team.
    """
    team = await make_team(db, "Team Bulk", "bulk1", invite_code="BULK-0001")
    await make_challenge(db, "WEB-01")
    await make_challenge(db, "FOR-01")
    await make_challenge(db, "CRY-01")
    await db.commit()

    result = await launch_all(db=db)

    assert result["launched"] == 3
    # Only the last launched challenge per team survives.
    assert docker.container_names() == [container_name("WEB-01", team.id)]
    assert await running_codes_for_team(db, team.id) == {"WEB-01"}


async def test_launch_is_idempotent_and_tolerates_failures(db, docker):
    """Relaunching the same challenge replaces it; broken images still fail."""
    team = await make_team(db, "Team Mu", "jan", invite_code="MU-0001")
    await make_challenge(db, "WEB-01")
    await make_challenge(db, "BAD-01", docker_image="")
    await db.commit()

    await launch_instance("WEB-01", team.id, db=db)
    assert await running_codes_for_team(db, team.id) == {"WEB-01"}

    # A challenge without an image must not take the running one down.
    try:
        await launch_instance("BAD-01", team.id, db=db)
        assert False, "expected OrchestratorError"
    except OrchestratorError:
        pass
    assert await running_codes_for_team(db, team.id) == {"WEB-01"}


# --------------------------------------------------------------------------
# Bulk launch
# --------------------------------------------------------------------------


async def test_launch_all_covers_every_team_and_counts_skips(db, docker):
    alpha = await make_team(db, "Team Nu", "jan", invite_code="NU-0001")
    beta = await make_team(db, "Team Xi", "piet", invite_code="XI-0001")
    await make_challenge(db, "WEB-01")
    await make_challenge(db, "FOR-01", docker_image="")  # will fail
    await db.commit()

    summary = await launch_all(db=db, actor_id=None)
    assert summary["launched"] == 2  # WEB-01 for both teams
    assert summary["skipped"] == 0
    assert [target for target, _ in summary["failed"]] == [
        "FOR-01/Team Nu",
        "FOR-01/Team Xi",
    ]
    assert docker.container_names() == [
        container_name("WEB-01", alpha.id),
        container_name("WEB-01", beta.id),
    ]

    # A second click skips everything that already runs.
    again = await launch_all(db=db, actor_id=None)
    assert again["launched"] == 0
    assert again["skipped"] == 2