"""F5 tests: notifications (SSE), audit trail, admin panel, webterminal.

The WebSocket bridge is exercised by calling `ws_terminal()` directly with a
fake WebSocket and monkeypatched PTY functions — the protocol, access checks,
idle timeout and cleanup are covered without a real PTY or Docker daemon.
(The real PTY path needs Linux/WSL; on Windows the route answers 4010.)
"""
import asyncio
import base64
import json
import re
from datetime import datetime

import httpx
import pytest
import pytest_asyncio
from fastapi import WebSocketDisconnect
from sqlalchemy import select

from ctfx import terminal as terminal_module
from ctfx.app import app
from ctfx.audit import log_audit
from ctfx.auth import hash_password, make_session_cookie
from ctfx.config import get_settings
from ctfx.models import (
    AuditLog,
    Flag,
    Instance,
    InstanceStatus,
    Notification,
    Role,
    User,
)
from ctfx.notifications import _event_stream, events, notify
from ctfx.orchestrator import container_name, launch_instance, stop_instance
from ctfx.terminal import ws_terminal
from ctfx.tests.conftest import (
    make_challenge,
    make_flags,
    make_team,
    make_user,
)

pytestmark = pytest.mark.asyncio


# --------------------------------------------------------------------------
# Shared helpers / fakes
# --------------------------------------------------------------------------


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", follow_redirects=False
    ) as http:
        yield http


async def _login(client, user_id):
    """Attach a valid session cookie, the way POST /login would."""
    client.cookies.set("ctfx_session", make_session_cookie(user_id))


@pytest.fixture(autouse=True)
def _clean_live_terminals():
    """The per-team terminal counter is module state — reset around each test."""
    terminal_module._live_terminals.clear()
    yield
    terminal_module._live_terminals.clear()


async def _member_id(db, username):
    return (
        await db.execute(select(User.id).where(User.username == username))
    ).scalar_one()


async def _make_running_instance(db, team, code="WEB-01"):
    """One running Instance row for `team` (no Docker involved)."""
    challenge = await make_challenge(db, code)
    instance = Instance(
        challenge_id=challenge.id,
        team_id=team.id,
        container_name=container_name(code, team.id),
        status=InstanceStatus.running,
        started_at=datetime.utcnow(),
        terminal_available=True,
    )
    db.add(instance)
    await db.commit()
    return instance


class FakePTYSession:
    """Stand-in for `_PTYSession`: only `close()` is ever called by the bridge."""

    def __init__(self):
        self.closed = False
        self.pid = 4242
        self.master_fd = 99

    async def close(self):
        self.closed = True


class FakeWebSocket:
    """Minimal stand-in for `starlette.websockets.WebSocket`.

    `receive()` pops preloaded messages; when the list runs dry it raises
    `WebSocketDisconnect` (like a closed client) — unless `block_when_empty`,
    in which case it hangs forever (used for the idle-timeout test).
    """

    def __init__(self, cookies=None, messages=None, block_when_empty=False):
        self.cookies = cookies or {}
        self._messages = list(messages or [])
        self._block = block_when_empty
        self.accepted = False
        self.sent: list[dict] = []
        self.close_code = None

    async def accept(self):
        self.accepted = True

    async def send_json(self, payload):
        self.sent.append(payload)

    async def close(self, code=1000):
        self.close_code = code

    async def receive(self):
        if self._messages:
            return self._messages.pop(0)
        if self._block:
            await asyncio.Event().wait()  # nothing ever arrives
        raise WebSocketDisconnect(code=1000)


def _client_message(payload):
    """Wrap a JSON payload the way Starlette delivers WS text frames."""
    return {"type": "websocket.receive", "text": json.dumps(payload)}


def _stub_pty(monkeypatch, output_chunks=None, output_blocks=False):
    """Replace every PTY primitive in `ctfx.terminal` with a recorder.

    Returns `(session, inputs, resizes)` — the fake session plus the lists
    that captured keystrokes and resize events.
    """
    monkeypatch.setattr(terminal_module, "PTY_AVAILABLE", True)

    session = FakePTYSession()
    inputs: list[bytes] = []
    resizes: list[tuple[int, int]] = []

    async def fake_spawn(container, username):
        return session

    if output_blocks:
        async def fake_output(sess):
            await asyncio.Event().wait()  # idle test: the shell never speaks
    else:
        chunks = list(output_chunks or [])

        async def fake_output(sess):
            return chunks.pop(0) if chunks else b""  # b"" = shell exited

    def fake_input(sess, data):
        inputs.append(data)

    def fake_resize(sess, cols, rows):
        resizes.append((cols, rows))

    monkeypatch.setattr(terminal_module, "spawn_terminal", fake_spawn)
    monkeypatch.setattr(terminal_module, "process_output", fake_output)
    monkeypatch.setattr(terminal_module, "process_input", fake_input)
    monkeypatch.setattr(terminal_module, "handle_resize", fake_resize)
    return session, inputs, resizes


class _FakeStreamRequest:
    """Enough of `starlette.requests.Request` for `_event_stream`."""

    def __init__(self):
        self._gone = False

    async def is_disconnected(self):
        return self._gone

    def disconnect(self):
        self._gone = True


# --------------------------------------------------------------------------
# 1. Notifications (SSE)
# --------------------------------------------------------------------------


async def test_notify_inserts_active_row_and_truncates(db):
    await notify("Korte melding")
    await notify("x" * 600, "warning")

    rows = (await db.execute(select(Notification))).scalars().all()
    assert len(rows) == 2
    short, long = sorted(rows, key=lambda r: r.id)
    assert short.message == "Korte melding"
    assert short.level.value == "info"
    assert short.active is True
    # Message column is String(500): notify() must truncate, not explode.
    assert long.message == "x" * 500
    assert long.level.value == "warning"


async def test_events_endpoint_is_a_stream_response():
    response = await events(_FakeStreamRequest())
    assert response.media_type == "text/event-stream"
    assert response.headers["cache-control"] == "no-cache"


async def test_event_stream_pushes_only_notifications_after_connect(db):
    """The cursor is the id high-water mark at connect time."""
    await notify("Oude melding")  # posted before the client connected

    request = _FakeStreamRequest()
    stream = _event_stream(request)

    async def _post_later():
        await asyncio.sleep(0.1)
        await notify("Nieuwe melding")

    producer = asyncio.create_task(_post_later())
    try:
        frame = await asyncio.wait_for(stream.__anext__(), timeout=10)
    finally:
        await producer
        await stream.aclose()

    assert frame.startswith("data: ")
    payload = json.loads(frame[len("data: "):])
    assert payload["message"] == "Nieuwe melding"
    assert payload["level"] == "info"
    assert payload["id"] >= 1


# --------------------------------------------------------------------------
# 2. Audit trail
# --------------------------------------------------------------------------


async def test_log_audit_writes_user_and_system_rows(db):
    user = await make_user(db, "auditor")
    await db.commit()

    await log_audit(user.id, "test.action", "target:1", "detail xyz")
    await log_audit(None, "system.action")

    rows = (
        await db.execute(select(AuditLog).order_by(AuditLog.id))
    ).scalars().all()
    assert [(r.action, r.target, r.detail, r.user_id) for r in rows] == [
        ("test.action", "target:1", "detail xyz", user.id),
        ("system.action", "", "", None),
    ]


async def test_login_is_audited(client, db):
    user = await make_user(db, "loginner")
    user.password_hash = hash_password("Wachtwoord1!")
    await db.commit()

    response = await client.post(
        "/login", data={"email": user.email, "password": "Wachtwoord1!"}
    )
    assert response.status_code == 303

    entry = (
        await db.execute(select(AuditLog).where(AuditLog.action == "auth.login"))
    ).scalar_one()
    assert entry.user_id == user.id
    assert entry.target == f"user:{user.id}"


# --------------------------------------------------------------------------
# 3. Admin panel
# --------------------------------------------------------------------------


async def test_admin_dashboard_requires_operator(client, db):
    guest = await client.get("/admin")
    assert guest.status_code == 303
    assert guest.headers["location"] == "/login"

    player = await make_user(db, "speler9", role=Role.player)
    await db.commit()
    await _login(client, player.id)
    assert (await client.get("/admin")).status_code == 403

    operator = await make_user(db, "op9", role=Role.operator)
    await db.commit()
    await _login(client, operator.id)
    page = await client.get("/admin")
    assert page.status_code == 200
    assert "users" in page.text  # stats grid
    assert "Emergency stop" in page.text  # danger zone


async def test_admin_role_toggle_and_self_guard(client, db):
    operator = await make_user(db, "opboss", role=Role.operator)
    player = await make_user(db, "kandidaat", role=Role.player)
    await db.commit()
    await _login(client, operator.id)

    promoted = await client.post(f"/admin/users/{player.id}/role")
    assert promoted.status_code == 303
    assert "msg=" in promoted.headers["location"]
    await db.refresh(player)
    assert player.role == Role.operator

    demoted = await client.post(f"/admin/users/{player.id}/role")
    assert "msg=" in demoted.headers["location"]
    await db.refresh(player)
    assert player.role == Role.player

    # Demoting yourself would lock the panel — refused with an error message.
    self_change = await client.post(f"/admin/users/{operator.id}/role")
    assert self_change.status_code == 303
    assert "err=" in self_change.headers["location"]
    await db.refresh(operator)
    assert operator.role == Role.operator

    actions = (
        await db.execute(select(AuditLog.action).where(AuditLog.action == "user.role"))
    ).scalars().all()
    assert len(actions) == 2


async def test_audit_page_lists_entries_and_paginates(client, db):
    operator = await make_user(db, "opaudit", role=Role.operator)
    await db.commit()

    await log_audit(operator.id, "admin.check", "target:7", "detail")
    await log_audit(None, "system.ping")

    await _login(client, operator.id)
    page = await client.get("/admin/audit")
    assert page.status_code == 200
    assert "admin.check" in page.text
    assert "system.ping" in page.text
    assert "system" in page.text  # NULL user renders as "system"
    assert "page 1 / 1" in page.text

    # Access control: players stay out.
    player = await make_user(db, "lezer", role=Role.player)
    await db.commit()
    await _login(client, player.id)
    assert (await client.get("/admin/audit")).status_code == 403


# --------------------------------------------------------------------------
# 4. Notifications fired by real flows
# --------------------------------------------------------------------------


async def test_challenge_toggle_notifies(client, db):
    operator = await make_user(db, "optog", role=Role.operator)
    challenge = await make_challenge(db, "WEB-01")
    await db.commit()
    await _login(client, operator.id)

    response = await client.post(f"/admin/challenges/{challenge.id}/toggle-enabled")
    assert response.status_code == 303
    row = (
        await db.execute(select(Notification).order_by(Notification.id.desc()).limit(1))
    ).scalar_one()
    assert row.message == "WEB-01 is now unavailable"

    await client.post(f"/admin/challenges/{challenge.id}/toggle-enabled")
    rows = (
        await db.execute(select(Notification).order_by(Notification.id))
    ).scalars().all()
    assert [r.message for r in rows] == [
        "WEB-01 is now unavailable",
        "WEB-01 is now available",
    ]


async def test_launch_and_stop_notify(client, db, docker):
    operator = await make_user(db, "opnot", role=Role.operator)
    team = await make_team(db, "Team Not", "jan", invite_code="NOT-0001")
    challenge = await make_challenge(db, "WEB-01")
    await make_flags(db, challenge, "WEB-01")
    await db.commit()
    await _login(client, operator.id)

    instance = await launch_instance("WEB-01", team.id, db=db, actor_id=operator.id)
    assert "WEB-01 started for Team Not" in [
        r.message
        for r in (await db.execute(select(Notification))).scalars().all()
    ]

    await stop_instance(instance.id, db=db, actor_id=operator.id)
    messages = [
        r.message
        for r in (
            await db.execute(select(Notification).order_by(Notification.id))
        ).scalars().all()
    ]
    assert messages == ["WEB-01 started for Team Not", "WEB-01 stopped for Team Not"]

    # Launch/stop also land in the audit trail, attributed to the operator.
    actions = (
        await db.execute(select(AuditLog).order_by(AuditLog.id))
    ).scalars().all()
    assert [(a.action, a.user_id) for a in actions] == [
        ("instance.launch", operator.id),
        ("instance.stop", operator.id),
    ]


async def test_flag_submission_is_audited(client, db):
    await make_team(db, "Team Sub", "sub1", invite_code="SUB-0001")
    challenge = await make_challenge(db, "WEB-01")
    db.add(Flag(challenge_id=challenge.id, flag_value="flag{Test123}", position=1, points=0))
    await db.commit()
    await _login(client, await _member_id(db, "sub1"))

    ok = await client.post(
        "/challenge/WEB-01/submit", data={"flag_value": "flag{Test123}"}
    )
    assert ok.status_code == 200
    assert "Correct" in ok.text

    wrong = await client.post(
        "/challenge/WEB-01/submit", data={"flag_value": "flag{nope}"}
    )
    assert wrong.status_code == 200

    entries = (
        await db.execute(
            select(AuditLog).where(AuditLog.action == "challenge.submit").order_by(AuditLog.id)
        )
    ).scalars().all()
    assert [e.detail for e in entries] == ["correct", "wrong"]


# --------------------------------------------------------------------------
# 4b. Admin flag list: template rows only
# --------------------------------------------------------------------------


async def test_admin_flag_views_ignore_generated_team_ladders(client, db, docker):
    """A launched challenge writes 10 flags per team; the operator views must
    not show them. Launching for two teams must leave the edit page and the
    list count at exactly the template flags the operator authored.
    """
    operator = await make_user(db, "opflags", role=Role.operator)
    team_a = await make_team(db, "Team One", "one1", invite_code="ONE-0001")
    team_b = await make_team(db, "Team Two", "two1", invite_code="TWO-0001")
    challenge = await make_challenge(db, "WEB-01")
    await make_flags(db, challenge, "WEB-01", count=3)
    await db.commit()

    await _login(client, operator.id)
    await launch_instance("WEB-01", team_a.id, db=db, actor_id=operator.id)
    await launch_instance("WEB-01", team_b.id, db=db, actor_id=operator.id)

    # The ladder really was written (2 teams x 10 rungs) — the point of the test
    # is that the admin views filter these out, not that they were skipped.
    all_flags = (
        await db.execute(select(Flag).where(Flag.challenge_id == challenge.id))
    ).scalars().all()
    assert len(all_flags) == 3 + 20

    page = await client.get(f"/admin/challenges/{challenge.id}/edit")
    assert page.status_code == 200
    assert "Template flags (3)" in page.text
    assert "flag{web-01_flag_1}" in page.text

    listing = await client.get("/admin/challenges")
    assert listing.status_code == 200
    # The WEB-01 row must report 3 template flags and 2 instances, not 23/2.
    assert _list_row_counts(listing.text, "WEB-01") == ("3", "2")


def _list_row_counts(html, code):
    """Pull the (flag, instance) cell pair out of the rendered admin list row."""
    row = re.search(
        rf"<tr>.*?{re.escape(code)}.*?</tr>", html, flags=re.DOTALL
    ).group(0)
    cells = re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.DOTALL)
    # Columns: code, title, category, scope, image, flags, instances, status, action
    return (cells[5].strip(), cells[6].strip())


async def test_add_flag_assigns_the_next_free_slot(client, db):
    """Every operator flag gets its own position, so uq_flag_slot cannot
    silently swallow a second flag (MariaDB treats NULL team_ids as distinct,
    so a duplicate position would otherwise slip through on MySQL).
    """
    operator = await make_user(db, "opadd", role=Role.operator)
    challenge = await make_challenge(db, "WEB-01")
    await make_flags(db, challenge, "WEB-01", count=2)
    await db.commit()
    await _login(client, operator.id)

    first = await client.post(
        f"/admin/challenges/{challenge.id}/add-flag",
        data={"flag_value": "flag{extra1}", "case_sensitive": "1"},
    )
    assert first.status_code == 303
    second = await client.post(
        f"/admin/challenges/{challenge.id}/add-flag",
        data={"flag_value": "flag{extra2}"},
    )
    assert second.status_code == 303

    positions = (
        await db.execute(
            select(Flag.position)
            .where(Flag.challenge_id == challenge.id, Flag.team_id.is_(None))
            .order_by(Flag.id)
        )
    ).scalars().all()
    assert positions == [1, 2, 3, 4]
    points = (
        await db.execute(
            select(Flag.points)
            .where(Flag.challenge_id == challenge.id, Flag.team_id.is_(None))
        )
    ).scalars().all()
    assert set(points) == {0}


# --------------------------------------------------------------------------
# 5. Emergency stop
# --------------------------------------------------------------------------


async def test_emergency_stop_kills_everything(client, db, docker):
    operator = await make_user(db, "opstop", role=Role.operator)
    team_a = await make_team(db, "Team Alfa", "jan", invite_code="ALFA-0001")
    team_b = await make_team(db, "Team Beta", "piet", invite_code="BETA-0001")
    await make_challenge(db, "WEB-01")
    await make_challenge(db, "FOR-01")
    await db.commit()

    inst_a = await launch_instance("WEB-01", team_a.id, db=db, actor_id=operator.id)
    await launch_instance("FOR-01", team_b.id, db=db, actor_id=operator.id)
    # Infrastructure containers (MariaDB) must survive the panic button.
    docker.containers["cyberrange-mariadb"] = {
        "running": True, "users": set(), "network": "", "image": "x", "cmd": [],
    }
    # A container that is not ours must survive the panic button.
    docker.containers["someone-elses-app"] = {
        "running": True, "users": set(), "network": "", "image": "x", "cmd": [],
    }
    assert sorted(docker.container_names()) == [
        "cyberrange-for-01-team02",
        "cyberrange-mariadb",
        "cyberrange-web-01-team01",
        "someone-elses-app",
    ]

    await _login(client, operator.id)
    response = await client.post("/admin/emergency-stop")
    assert response.status_code == 303
    assert response.headers["location"].startswith("/admin?msg=")

    # Docker: only the challenge containers were removed, infrastructure survives.
    assert docker.container_names() == ["cyberrange-mariadb", "someone-elses-app"]
    assert len(docker.ran("rm", "-f")) == 2

    # Database: no instance may still claim to be running.
    await db.refresh(inst_a)
    assert inst_a.status == InstanceStatus.stopped
    assert inst_a.stopped_at is not None
    assert inst_a.terminal_available is False
    still_running = (
        await db.execute(
            select(Instance).where(Instance.status == InstanceStatus.running)
        )
    ).scalars().all()
    assert still_running == []

    # Trail + broadcast.
    entry = (
        await db.execute(
            select(AuditLog).where(AuditLog.action == "EMERGENCY STOP by operator")
        )
    ).scalar_one()
    assert entry.user_id == operator.id
    assert entry.detail == "stopped=2"
    assert "All instances stopped by operator" in [
        r.message
        for r in (await db.execute(select(Notification))).scalars().all()
    ]


# --------------------------------------------------------------------------
# 6. Terminal page (HTTP)
# --------------------------------------------------------------------------


async def test_terminal_page_access_control(client, db):
    team = await make_team(db, "Team Term", "term1", invite_code="TERM-0001")
    outsider = await make_user(db, "buiten")
    instance = await _make_running_instance(db, team)
    await db.commit()

    # Guests are sent to the login page.
    assert (await client.get(f"/terminal/{instance.id}")).status_code == 303

    # Team members get the xterm.js page.
    await _login(client, await _member_id(db, "term1"))
    page = await client.get(f"/terminal/{instance.id}")
    assert page.status_code == 200
    assert "xterm" in page.text
    assert instance.container_name in page.text

    # Users outside the team are refused; unknown instances 404.
    await _login(client, outsider.id)
    forbidden = await client.get(f"/terminal/{instance.id}")
    assert forbidden.status_code == 403
    assert "not a member" in forbidden.text

    missing = await client.get("/terminal/9999")
    assert missing.status_code == 404
    assert "Instance not found" in missing.text


# --------------------------------------------------------------------------
# 7. WebSocket bridge — access control
# --------------------------------------------------------------------------


async def test_ws_without_session_is_unauthorized(db):
    team = await make_team(db, "Team Auth", "auth1", invite_code="AUTH-0001")
    instance = await _make_running_instance(db, team)

    ws = FakeWebSocket()  # no cookies at all
    await ws_terminal(ws, instance.id)

    assert ws.close_code == terminal_module.CLOSE_UNAUTHORIZED
    assert ws.sent[0]["type"] == "error"


async def test_ws_with_unknown_instance_is_unauthorized(db):
    user = await make_user(db, "web1")
    await db.commit()
    ws = FakeWebSocket(cookies={"ctfx_session": make_session_cookie(user.id)})
    await ws_terminal(ws, 9999)
    assert ws.close_code == terminal_module.CLOSE_UNAUTHORIZED


async def test_ws_rejects_users_outside_the_team(db):
    team = await make_team(db, "Team Lid1", "lid1", invite_code="LID1-0001")
    await make_team(db, "Team Lid2", "lid3", invite_code="LID2-0001")
    instance = await _make_running_instance(db, team)
    await db.commit()

    ws = FakeWebSocket(cookies={"ctfx_session": make_session_cookie(
        await _member_id(db, "lid3"))})
    await ws_terminal(ws, instance.id)
    assert ws.close_code == terminal_module.CLOSE_NOT_MEMBER


async def test_ws_rejects_instances_that_are_not_running(db):
    team = await make_team(db, "Team Dead", "dead1", invite_code="DEAD-0001")
    challenge = await make_challenge(db, "WEB-01")
    instance = Instance(
        challenge_id=challenge.id,
        team_id=team.id,
        container_name=container_name("WEB-01", team.id),
        status=InstanceStatus.stopped,
    )
    db.add(instance)
    await db.commit()

    ws = FakeWebSocket(cookies={"ctfx_session": make_session_cookie(
        await _member_id(db, "dead1"))})
    await ws_terminal(ws, instance.id)
    assert ws.close_code == terminal_module.CLOSE_NOT_RUNNING


async def test_ws_enforces_the_per_team_cap(db):
    team = await make_team(db, "Team Cap", "cap1", invite_code="CAP0-0001")
    instance = await _make_running_instance(db, team)
    await db.commit()

    settings = get_settings()
    terminal_module._live_terminals[team.id] = settings.terminal_max_per_team

    ws = FakeWebSocket(cookies={"ctfx_session": make_session_cookie(
        await _member_id(db, "cap1"))})
    await ws_terminal(ws, instance.id)
    assert ws.close_code == terminal_module.CLOSE_MAX_TERMINALS
    # The counter was left untouched — the refused connect never incremented.
    assert terminal_module._live_terminals[team.id] == settings.terminal_max_per_team


async def test_ws_without_pty_support_closes_cleanly(db, monkeypatch):
    """The documented Windows behaviour: close 4010 with an explanation."""
    team = await make_team(db, "Team Win", "win1", invite_code="WIN0-0001")
    instance = await _make_running_instance(db, team)
    await db.commit()
    monkeypatch.setattr(terminal_module, "PTY_AVAILABLE", False)

    ws = FakeWebSocket(cookies={"ctfx_session": make_session_cookie(
        await _member_id(db, "win1"))})
    await ws_terminal(ws, instance.id)

    assert ws.close_code == terminal_module.CLOSE_NO_PTYS
    assert "Linux/WSL" in ws.sent[0]["message"]
    assert terminal_module._live_terminals == {}


# --------------------------------------------------------------------------
# 8. WebSocket bridge — protocol, idle timeout and cleanup
# --------------------------------------------------------------------------


async def test_ws_spawn_failure_reports_and_cleans_up(db, monkeypatch):
    """A broken `docker exec` answers 4004 with a reason — no phantom audit."""
    team = await make_team(db, "Team Boom", "boom1", invite_code="BOOM-0001")
    instance = await _make_running_instance(db, team)
    await db.commit()

    monkeypatch.setattr(terminal_module, "PTY_AVAILABLE", True)

    async def broken_spawn(container, username):
        raise RuntimeError("docker: command not found")

    monkeypatch.setattr(terminal_module, "spawn_terminal", broken_spawn)

    ws = FakeWebSocket(cookies={"ctfx_session": make_session_cookie(
        await _member_id(db, "boom1"))})
    await ws_terminal(ws, instance.id)

    assert ws.close_code == terminal_module.CLOSE_NOT_RUNNING
    assert "docker: command not found" in ws.sent[0]["message"]
    assert terminal_module._live_terminals == {}
    audited = (
        await db.execute(
            select(AuditLog).where(
                AuditLog.target == f"instance:{instance.id}"
            )
        )
    ).scalars().all()
    assert audited == []  # connect never happened; no disconnect either


async def test_ws_full_roundtrip_input_output_resize_and_exit(db, monkeypatch):
    team = await make_team(db, "Team Proto", "proto1", invite_code="PROT-0001")
    instance = await _make_running_instance(db, team)
    await db.commit()

    session, inputs, resizes = _stub_pty(
        monkeypatch, output_chunks=[b"bash-5.1$ ", b""]
    )
    member = await _member_id(db, "proto1")
    keystrokes = base64.b64encode(b"ls -la\n").decode("ascii")
    ws = FakeWebSocket(
        cookies={"ctfx_session": make_session_cookie(member)},
        messages=[
            _client_message({"type": "input", "data": keystrokes}),
            _client_message({"type": "resize", "cols": 120, "rows": 40}),
        ],
    )

    await ws_terminal(ws, instance.id)

    # Handshake, echoed output, then a clean exit when the shell dies.
    assert ws.accepted is True
    assert ws.sent[0] == {
        "type": "ready",
        "container": instance.container_name,
        "user": "proto1",
    }
    outputs = [f for f in ws.sent if f["type"] == "output"]
    assert [base64.b64decode(f["data"]) for f in outputs] == [b"bash-5.1$ "]
    assert ws.sent[-1] == {"type": "exit"}
    assert ws.close_code == 1000

    # Keystrokes and resize events reached the (fake) PTY.
    assert inputs == [b"ls -la\n"]
    assert resizes == [(120, 40)]

    # Cleanup: subprocess gone, counter released, both ends audited.
    assert session.closed is True
    assert terminal_module._live_terminals == {}
    actions = (
        await db.execute(
            select(AuditLog.action).where(
                AuditLog.target == f"instance:{instance.id}"
            ).order_by(AuditLog.id)
        )
    ).scalars().all()
    assert actions == ["terminal.connect", "terminal.disconnect"]


async def test_ws_client_disconnect_cleans_up(db, monkeypatch):
    team = await make_team(db, "Team Away", "away1", invite_code="AWAY-0001")
    instance = await _make_running_instance(db, team)
    await db.commit()

    session, _, _ = _stub_pty(monkeypatch)
    ws = FakeWebSocket(
        cookies={"ctfx_session": make_session_cookie(await _member_id(db, "away1"))},
        messages=[{"type": "websocket.disconnect"}],
    )
    await ws_terminal(ws, instance.id)

    assert session.closed is True
    assert terminal_module._live_terminals == {}
    assert ws.close_code is None  # the client left; we just tidy up


async def test_ws_idle_timeout_closes_the_socket(db, monkeypatch):
    team = await make_team(db, "Team Idle", "idle1", invite_code="IDLE-0001")
    instance = await _make_running_instance(db, team)
    await db.commit()

    settings = get_settings()
    monkeypatch.setattr(settings, "terminal_idle_timeout_seconds", 0.2)
    _stub_pty(monkeypatch, output_blocks=True)  # shell silent, client silent

    ws = FakeWebSocket(
        cookies={"ctfx_session": make_session_cookie(await _member_id(db, "idle1"))},
        block_when_empty=True,
    )
    await asyncio.wait_for(ws_terminal(ws, instance.id), timeout=10)

    assert ws.close_code == terminal_module.CLOSE_IDLE
    assert any(f["type"] == "error" for f in ws.sent)
    assert terminal_module._live_terminals == {}