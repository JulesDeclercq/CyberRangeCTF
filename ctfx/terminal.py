"""CTFx — F5 webterminal: WebSocket bridge to `docker exec` with a PTY.

Flow per connection (`/ws/terminal/<instance_id>`):

  1. Authenticate via the session cookie (the HTTP middleware does not run
     for WebSocket routes, so the cookie is verified here directly).
  2. Validate: instance exists, status is `running`, user is a member of
     the instance's team, and the team is below the per-team terminal cap.
  3. Spawn `docker exec -i -t -u <username> <container> /bin/bash` with a
     host PTY: `pty.openpty()` creates a master/slave pair, the slave fd is
     handed to the subprocess as stdin/stdout/stderr and the docker CLI
     (stdin is a tty) attaches the container process to a real bash tty.
  4. Bridge the two directions:
       * master fd readable  -> {"type":"output","data":<base64>} frames
       * client {"type":"input","data":<base64>} -> write to the master fd
       * client {"type":"resize","cols":N,"rows":M} -> TIOCSWINSZ on the
         master plus SIGWINCH for the docker CLI so the container tty is
         resized through the Docker API.
  5. Idle protection: no client activity for `terminal_idle_timeout_seconds`
     closes the socket.

Platform note: the PTY plumbing uses `pty`/`fcntl`/`termios`, which only
exist on Unix. On Windows the route answers with close code 4010 and a
message — run CTFx on Linux or WSL2 for the webterminal.

Testability: the PTY-specific operations live in module-level functions
(`spawn_terminal`, `process_output`, `process_input`, `handle_resize`) so
tests can monkeypatch them and exercise the protocol without Docker or a
real PTY.
"""
import asyncio
import base64
import json
import os
import signal

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ctfx.audit import log_audit
from ctfx.auth import read_session_cookie, require_login
from ctfx.config import PROJECT_ROOT, get_settings
from ctfx.database import SessionLocal, get_db
from ctfx.models import Challenge, Instance, InstanceStatus, Membership, Team, User

# `pty` and friends are Unix-only; on Windows the module still imports and
# every PTY path degrades to a clean "platform unsupported" close.
try:
    import fcntl
    import pty
    import struct
    import termios

    PTY_AVAILABLE = True
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
    pty = None  # type: ignore[assignment]
    struct = None  # type: ignore[assignment]
    termios = None  # type: ignore[assignment]
    PTY_AVAILABLE = False

_settings = get_settings()
templates = Jinja2Templates(directory=PROJECT_ROOT / "ctfx" / "templates")

# Bash env file the webshell starts with (see spawn_terminal). Sourced by
# bash when the shell starts; it loads the normal /etc/bash.bashrc (aliases,
# PATH) and then lands the player in /opt/challenge with a short orientation
# banner. Shipped in the base image; when absent bash just starts in the
# home directory, so this never breaks a launch.
_ENV_FILE = "/etc/bash.bashrc.challenge"

router = APIRouter()

# Close codes used on this endpoint (application range 4000-4999).
CLOSE_UNAUTHORIZED = 4001
CLOSE_NOT_MEMBER = 4003
CLOSE_NOT_RUNNING = 4004
CLOSE_MAX_TERMINALS = 4008
CLOSE_IDLE = 4009
CLOSE_NO_PTYS = 4010

# Team id -> number of live WebSocket terminals, enforced with a lock so
# two concurrent connects cannot both slip under the cap.
_live_terminals: dict[int, int] = {}
_team_lock = asyncio.Lock()


# --------------------------------------------------------------------------
# PTY session (Unix). Tests replace these functions module-wide.
# --------------------------------------------------------------------------


class _PTYSession:
    """One `docker exec` subprocess attached to a host PTY."""

    def __init__(self, master_fd: int, process: asyncio.subprocess.Process) -> None:
        self.master_fd = master_fd
        self.process = process

    async def close(self) -> None:
        """Kill the container process and release the master fd."""
        if self.process.returncode is None:
            try:
                self.process.kill()
            except ProcessLookupError:  # pragma: no cover - already gone
                pass
            try:
                await asyncio.wait_for(self.process.wait(), timeout=5)
            except (asyncio.TimeoutError, ProcessLookupError):  # pragma: no cover
                pass
        try:
            os.close(self.master_fd)
        except OSError:  # pragma: no cover - already closed
            pass


async def spawn_terminal(container: str, username: str) -> _PTYSession:
    """Create the PTY pair and start `docker exec -i -u <user> ... bash`.

    The shell runs through a bash that sources ``/etc/bash.bashrc`` plus the
    CTFx env snippet (``ctfx.terminal._ENV_FILE``, shipped in the base image).
    That snippet ``cd``s into ``/opt/challenge`` when it exists and prints a
    one-line "where am I" banner, so a player lands *in the challenge
    workspace* instead of an empty home directory. When the snippet is absent
    (a bare container) the shell simply starts in the home directory — this
    never breaks a launch.
    """
    if not PTY_AVAILABLE:  # pragma: no cover - Windows only
        raise RuntimeError("webterminal requires Linux/WSL (no PTY support here)")

    master_fd, slave_fd = pty.openpty()
    try:
        process = await asyncio.create_subprocess_exec(
            _settings.docker_bin,
            "exec", "-i",
            "-u", username,
            container,
            "/bin/bash", "--rcfile", _ENV_FILE, "-i",
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            start_new_session=True,
        )
    finally:
        # The child inherited a duplicate of the slave fd; the parent no
        # longer needs its own copy.
        os.close(slave_fd)
    return _PTYSession(master_fd, process)


async def process_output(session: _PTYSession) -> bytes:
    """Return the next chunk of terminal output; b"" means the shell exited.

    The master fd is read via the event loop's reader (no busy polling, no
    dedicated thread). When the child exits the fd becomes readable and
    `os.read` raises OSError (EIO on Linux) — that is the EOF signal.
    """
    loop = asyncio.get_event_loop()
    future: asyncio.Future = loop.create_future()

    def _ready() -> None:
        if future.done():
            return
        try:
            data = os.read(session.master_fd, 65536)
        except OSError:
            data = b""  # EIO/EBADF: the shell is gone
        if not future.done():
            future.set_result(data)

    loop.add_reader(session.master_fd, _ready)
    try:
        return await future
    finally:
        try:
            loop.remove_reader(session.master_fd)
        except (KeyError, ValueError):  # pragma: no cover - fd already gone
            pass


def process_input(session: _PTYSession, data: bytes) -> None:
    """Send client keystrokes to the shell; ignore writes after it exited."""
    try:
        os.write(session.master_fd, data)
    except OSError:  # EIO once the child is gone — nothing left to do
        pass


def handle_resize(session: _PTYSession, cols: int, rows: int) -> None:
    """Resize the PTY and nudge the docker CLI to propagate the new size."""
    if not PTY_AVAILABLE:  # pragma: no cover
        return
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    try:
        fcntl.ioctl(session.master_fd, termios.TIOCSWINSZ, winsize)
    except OSError:  # pragma: no cover - fd closed while resizing
        return
    try:
        # The docker CLI watches SIGWINCH and sends the new size to the
        # daemon (its stdin is a tty, so it owns the resize channel).
        os.kill(session.process.pid, signal.SIGWINCH)
    except (ProcessLookupError, PermissionError):  # pragma: no cover
        pass


async def _close_session(session) -> None:
    """Close either a real PTY session or a test double without raising."""
    closer = getattr(session, "close", None)
    if closer is None:
        return
    result = closer()
    if asyncio.iscoroutine(result):
        await result


# --------------------------------------------------------------------------
# WebSocket endpoint
# --------------------------------------------------------------------------


async def _send_error(websocket: WebSocket, code: int, message: str) -> None:
    """Accept, tell the client why, and close with the given code."""
    await websocket.accept()
    await websocket.send_json({"type": "error", "message": message})
    await websocket.close(code=code)


@router.websocket("/ws/terminal/{instance_id}")
async def ws_terminal(websocket: WebSocket, instance_id: int):
    """Bridge one browser WebSocket to one `docker exec` bash session."""
    settings = get_settings()

    # --- authentication (HTTP middleware does not run on WS routes) --------
    user_id = read_session_cookie(
        websocket.cookies.get(settings.session_cookie_name)
    )
    if user_id is None:
        await _send_error(websocket, CLOSE_UNAUTHORIZED, "Not logged in.")
        return

    async with SessionLocal() as db:
        user = await db.get(User, user_id)
        instance = (
            await db.execute(
                select(Instance)
                .join(Team, Team.id == Instance.team_id)
                .where(Instance.id == instance_id)
            )
        ).scalar_one_or_none()
        if user is None or instance is None:
            await _send_error(websocket, CLOSE_UNAUTHORIZED, "Unknown user or instance.")
            return
        if instance.status != InstanceStatus.running:
            await _send_error(
                websocket, CLOSE_NOT_RUNNING, "This instance is not running."
            )
            return
        is_member = (
            await db.execute(
                select(Membership.id).where(
                    Membership.user_id == user.id,
                    Membership.team_id == instance.team_id,
                )
            )
        ).first()
        if is_member is None:
            await _send_error(
                websocket, CLOSE_NOT_MEMBER, "You are not a member of this team."
            )
            return
        team_id = instance.team_id
        container = instance.container_name

    # --- per-team concurrency cap ------------------------------------------
    async with _team_lock:
        if _live_terminals.get(team_id, 0) >= settings.terminal_max_per_team:
            await _send_error(
                websocket,
                CLOSE_MAX_TERMINALS,
                "Too many open terminals for this team.",
            )
            return
        _live_terminals[team_id] = _live_terminals.get(team_id, 0) + 1

    if not PTY_AVAILABLE:  # exercised cross-platform by the F5 test suite
        async with _team_lock:
            count = _live_terminals.get(team_id, 0) - 1
            if count > 0:
                _live_terminals[team_id] = count
            else:
                _live_terminals.pop(team_id, None)
        await _send_error(
            websocket,
            CLOSE_NO_PTYS,
            "The web terminal needs Linux/WSL (no PTY on this platform).",
        )
        return

    session = None
    connected = False
    try:
        # --- spawn + handshake ----------------------------------------------
        try:
            session = await spawn_terminal(container, user.username)
        except Exception as exc:
            await _send_error(
                websocket, CLOSE_NOT_RUNNING, f"Terminal could not start: {exc}"
            )
            return

        await websocket.accept()
        await websocket.send_json(
            {"type": "ready", "container": container, "user": user.username}
        )
        connected = True
        await log_audit(user.id, "terminal.connect", f"instance:{instance_id}")

        # --- bridge loop ------------------------------------------------------
        loop = asyncio.get_event_loop()
        last_activity = loop.time()
        idle_timeout = settings.terminal_idle_timeout_seconds
        while True:
            if idle_timeout > 0:
                remaining = idle_timeout - (loop.time() - last_activity)
                if remaining <= 0:
                    await websocket.send_json(
                        {"type": "error", "message": "Idle — terminal closed."}
                    )
                    await websocket.close(code=CLOSE_IDLE)
                    return
                wait_timeout = remaining
            else:
                wait_timeout = None

            recv_task = asyncio.ensure_future(websocket.receive())
            out_task = asyncio.ensure_future(process_output(session))
            done, pending = await asyncio.wait(
                {recv_task, out_task}, timeout=wait_timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()

            if not done:
                # Nothing happened within the idle budget: close the socket.
                await websocket.send_json(
                    {"type": "error", "message": "Idle — terminal closed."}
                )
                await websocket.close(code=CLOSE_IDLE)
                return

            if recv_task in done:
                try:
                    message = recv_task.result()
                except WebSocketDisconnect:
                    return  # client went away — finally block cleans up
                except Exception:  # pragma: no cover - protocol errors
                    return

                if message["type"] == "websocket.disconnect":
                    return
                last_activity = loop.time()

                try:
                    payload = json.loads(message.get("text") or "{}")
                except (json.JSONDecodeError, TypeError):
                    continue
                kind = payload.get("type")
                if kind == "input":
                    try:
                        data = base64.b64decode(payload.get("data", ""))
                    except (ValueError, TypeError):
                        continue
                    process_input(session, data)
                elif kind == "resize":
                    try:
                        handle_resize(
                            session,
                            int(payload.get("cols", 80)),
                            int(payload.get("rows", 24)),
                        )
                    except (ValueError, TypeError):
                        continue

            if out_task in done:
                try:
                    chunk = out_task.result()
                except Exception:  # pragma: no cover - reader errors
                    chunk = b""
                if chunk == b"":
                    # Shell exited (user typed `exit`, or the container died).
                    await websocket.send_json({"type": "exit"})
                    await websocket.close(code=1000)
                    return
                await websocket.send_json(
                    {
                        "type": "output",
                        "data": base64.b64encode(chunk).decode("ascii"),
                    }
                )
    finally:
        if session is not None:
            await _close_session(session)
        async with _team_lock:
            count = _live_terminals.get(team_id, 1) - 1
            if count > 0:
                _live_terminals[team_id] = count
            else:
                _live_terminals.pop(team_id, None)
        if connected:
            await log_audit(user.id, "terminal.disconnect", f"instance:{instance_id}")


# --------------------------------------------------------------------------
# Player page
# --------------------------------------------------------------------------


@router.get("/terminal/{instance_id}")
@require_login
async def terminal_page(request: Request, instance_id: int,
                        db: AsyncSession = Depends(get_db)):
    """Full-screen xterm.js page for one instance (team members only)."""
    user = request.state.user
    instance = (
        await db.execute(
            select(Instance).where(Instance.id == instance_id)
        )
    ).scalar_one_or_none()
    if instance is None:
        return templates.TemplateResponse(
            request, "message.html",
            {"message": "Instance not found.", "active": ""}, status_code=404,
        )
    membership = (
        await db.execute(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.team_id == instance.team_id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        return templates.TemplateResponse(
            request, "message.html",
            {"message": "You are not a member of the team for this instance.",
             "active": ""},
            status_code=403,
        )

    team = await db.get(Team, instance.team_id)
    challenge = await db.get(Challenge, instance.challenge_id)
    return templates.TemplateResponse(
        request,
        "terminal.html",
        {
            "user": user,
            "instance": instance,
            "team": team,
            "challenge": challenge,
            "max_terminals": _settings.terminal_max_per_team,
            "active": "terminal",
        },
    )