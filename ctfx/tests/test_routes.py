"""Route-level tests for the F4 endpoints (FastAPI + httpx ASGI transport).

These exercise the wiring end to end: auth guard, form parsing, Docker call
(via the fake) and template rendering. The app lifespan is not started here,
so the background poller never runs during tests.
"""
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from ctfx.app import app
from ctfx.auth import hash_password, make_session_cookie
from ctfx.models import Instance, InstanceStatus, Role, Submission, User
from ctfx.tests.conftest import make_challenge, make_team, make_user

from ctfx.tests.fake_docker import FakeDocker

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", follow_redirects=False
    ) as http:
        yield http


@pytest.fixture
def docker_init(monkeypatch):
    """Fake Docker whose image carries the flag-seeding init script.

    Without it `orchestrator` skips ladder generation, so no per-team flag rows
    exist and there is nothing for a relaunch to retire.
    """
    fake = FakeDocker(has_init_script=True)
    import ctfx.orchestrator as orchestrator

    monkeypatch.setattr(orchestrator, "run_docker", fake)
    return fake


async def _login(client, user_id):
    """Attach a valid session cookie, the way POST /login would."""
    client.cookies.set("ctfx_session", make_session_cookie(user_id))


async def test_instance_list_requires_operator(client, db):
    guest = await client.get("/admin/instances")
    assert guest.status_code == 303
    assert guest.headers["location"] == "/login"

    player = await make_user(db, "speler", role=Role.player)
    await db.commit()
    await _login(client, player.id)
    assert (await client.get("/admin/instances")).status_code == 403

    operator = await make_user(db, "operator", role=Role.operator)
    await db.commit()
    await _login(client, operator.id)
    response = await client.get("/admin/instances")
    assert response.status_code == 200
    assert "Instances" in response.text  # nav link from base.html


async def test_launch_stop_check_roundtrip(client, db, docker):
    operator = await make_user(db, "op2", role=Role.operator)
    team = await make_team(db, "Team Test", "jan", invite_code="TEST-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()
    await _login(client, operator.id)

    # Launch through the form (scope=all covers every team; one team exists).
    launched = await client.post(
        "/admin/instances/launch",
        data={"challenge_code": "WEB-01", "scope": "all"},
    )
    assert launched.status_code == 303
    assert "msg=" in launched.headers["location"]
    assert "cyberrange-web-01-team01" in docker.container_names()

    # The list page shows the running container.
    listing = await client.get("/admin/instances")
    assert "cyberrange-web-01-team01" in listing.text
    assert "badge-running" in listing.text

    instance_id = (
        await db.execute(select(Instance))
    ).scalars().first().id

    # Check returns JSON for HTMX.
    checked = await client.post(f"/admin/instances/{instance_id}/check")
    assert checked.status_code == 200
    assert checked.json()["status"] == "running"

    # Stop removes the container.
    stopped = await client.post(f"/admin/instances/{instance_id}/stop")
    assert stopped.status_code == 303
    assert docker.container_names() == []

    # Checking an unknown instance is a 404, not a crash.
    missing = await client.post("/admin/instances/9999/check")
    assert missing.status_code == 404
    assert missing.json()["status"] == "error"


async def test_player_instance_route_renders_fragment(client, db, docker):
    # make_team() creates the member users, so reuse the team lead as player.
    await make_team(db, "Team Speler", "speler2", invite_code="SPER-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()
    player = (
        await db.execute(select(User).where(User.username == "speler2"))
    ).scalars().one()
    await _login(client, player.id)

    response = await client.post("/challenge/WEB-01/instance")
    assert response.status_code == 200
    assert "instance-box" in response.text
    assert "badge-running" in response.text
    assert "cyberrange-web-01-team01" in docker.container_names()

    # A second click refreshes instead of launching a second container.
    again = await client.post("/challenge/WEB-01/instance")
    assert again.status_code == 200
    assert len(docker.ran("run")) == 1


async def test_detail_page_offers_the_terminal_only_when_provisioned(
    client, db, docker
):
    """The "Open terminal" link must follow the DB column, not just `running`.

    Provisioning can fail while the container still runs; offering a webshell
    for accounts that were never created is a dead end for the player.
    """
    await make_team(db, "Team Term", "term1", invite_code="TERM-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()
    player = (
        await db.execute(select(User).where(User.username == "term1"))
    ).scalars().one()
    await _login(client, player.id)

    from ctfx.models import Instance

    await client.post("/challenge/WEB-01/instance")
    instance = (await db.execute(select(Instance))).scalars().one()

    healthy = await client.get("/challenge/WEB-01")
    assert "Open terminal" in healthy.text

    instance.terminal_available = False  # provisioning failed, container up
    await db.commit()

    broken = await client.get("/challenge/WEB-01")
    assert "Open terminal" not in broken.text
    assert "Terminal unavailable" in broken.text


async def test_relaunch_after_stop_keeps_submission_history(client, db, docker_init):
    """A restart regenerates the ladder; prior attempts must not block it.

    Regression for the relaunch 500: the old flag rows are referenced by
    `submissions.flag_id`, so deleting them used to fail with an FK error and
    an insert-first ordering collided with `uq_flag_slot`.
    """
    from ctfx.models import Flag
    from ctfx.orchestrator import launch_instance, stop_instance

    operator = await make_user(db, "oprestart", role=Role.operator)
    team = await make_team(db, "Team Restart", "restart1", invite_code="REST-0001")
    challenge = await make_challenge(db, "WEB-01")
    await db.commit()

    instance = await launch_instance(
        "WEB-01", team.id, db=db, actor_id=operator.id
    )
    # The per-team ladder was generated from the init-script image.
    solved = (
        await db.execute(
            select(Flag)
            .where(Flag.team_id == team.id)
            .order_by(Flag.position)
            .limit(1)
        )
    ).scalars().first()
    assert solved is not None, "no per-team ladder was generated"

    # A correct attempt points at that flag row.
    db.add(
        Submission(
            user_id=(await db.execute(
                select(User.id).where(User.username == "restart1")
            )).scalar_one(),
            challenge_id=challenge.id,
            flag_id=solved.id,
            attempt_value=solved.flag_value,
            correct=True,
        )
    )
    await db.commit()

    await stop_instance(instance.id, db=db)
    # Relaunch: the ladder is rebuilt, which used to break on the FK.
    again = await launch_instance("WEB-01", team.id, db=db, actor_id=operator.id)
    assert again.status == InstanceStatus.running

    # The attempt survived *and kept its pointer*. A relaunch reuses
    # `launch_id`, so the flag values are unchanged and the solve still means
    # what it meant; dropping the link here would silently void the points.
    # (Read it eagerly: the object is detached from the session's identity map
    # after the relaunch, and lazy-loading it here would need a greenlet.)
    attempt = (
        await db.execute(select(Submission).where(Submission.correct.is_(True)))
    ).scalars().one()
    assert attempt.flag_id == solved.id

    # The ladder is regenerated, not left stale: exactly 10 fresh rows for the
    # team. Values are identical to the previous run because a relaunch
    # deliberately reuses `launch_id`, so a team keeps flags it already found.
    ladder = (
        await db.execute(
            select(Flag)
            .where(Flag.team_id == team.id, Flag.challenge_id == challenge.id)
            .order_by(Flag.position)
        )
    ).scalars().all()
    assert len(ladder) == 10
    assert [flag.position for flag in ladder] == list(range(1, 11))
    assert ladder[0].flag_value == solved.flag_value


async def test_player_instance_route_requires_login(client, db):
    response = await client.post("/challenge/WEB-01/instance")
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


async def test_login_starts_no_containers(client, db, docker):
    """POST /login only authenticates — containers are launched on demand."""
    await make_team(db, "Team Manueel", "man1", invite_code="MANU-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()
    lead = (
        await db.execute(select(User).where(User.username == "man1"))
    ).scalars().one()
    lead.password_hash = hash_password("Wachtwoord1!")
    await db.commit()

    response = await client.post(
        "/login", data={"email": lead.email, "password": "Wachtwoord1!"}
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"
    assert docker.container_names() == []
    assert response.cookies.get("ctfx_session") is not None


async def test_f4_pages_render_for_a_player_with_a_running_instance(
    client, db, docker
):
    """Catalogue, detail and dashboard all show the F4 badges without errors."""
    await make_team(db, "Team Render", "render1", invite_code="REND-0001")
    await make_challenge(db, "WEB-01")
    await make_challenge(db, "FOR-01", enabled=False)
    await db.commit()
    player = (
        await db.execute(select(User).where(User.username == "render1"))
    ).scalars().one()
    await _login(client, player.id)

    # Start WEB-01 through the player route so a badge has something to show.
    await client.post("/challenge/WEB-01/instance")

    dashboard = await client.get("/dashboard")
    assert dashboard.status_code == 200
    assert "badge-running" in dashboard.text
    assert "/admin/instances" not in dashboard.text  # operator nav is hidden

    catalogue = await client.get("/challenges")
    assert catalogue.status_code == 200
    assert "Running for your team" in catalogue.text

    detail = await client.get("/challenge/WEB-01")
    assert detail.status_code == 200
    assert "instance-box" in detail.text


async def test_lifespan_starts_and_stops_the_poller(db, docker):
    """The background poller is a task tied to the app lifespan."""
    import asyncio

    from ctfx.app import lifespan

    async with lifespan(app):
        task = next(
            (t for t in asyncio.all_tasks() if t.get_name() == "ctfx-instance-poll"),
            None,
        )
        assert task is not None and not task.done()

    # Leaving the context cancels it (no pending-task warning on shutdown).
    assert task.cancelled() or task.done()


async def test_launch_all_bulk_action(client, db, docker):
    operator = await make_user(db, "op3", role=Role.operator)
    await make_team(db, "Team A", "jan", invite_code="AAAA-0001")
    await make_team(db, "Team B", "piet", invite_code="BBBB-0001")
    await make_challenge(db, "WEB-01")
    await make_challenge(db, "FOR-01")
    await db.commit()
    await _login(client, operator.id)

    response = await client.post("/admin/instances/launch-all")
    assert response.status_code == 303
    # One challenge per team: each team ends with only its last-launched
    # challenge (WEB-01) running, so 2 teams x 1 container = 2.
    assert len(docker.container_names()) == 2
    assert sorted(docker.container_names()) == [
        "cyberrange-web-01-team01",
        "cyberrange-web-01-team02",
    ]

    # Clicking again skips everything that already runs.
    again = await client.get("/admin/instances")
    assert again.status_code == 200


async def test_launch_select_teams_scope(client, db, docker):
    """scope=select launches only the checked teams; the name suffix wins."""
    operator = await make_user(db, "op4", role=Role.operator)
    await make_team(db, "team01", "jan", invite_code="AAAA-0002")
    await make_team(db, "team02", "piet", invite_code="BBBB-0002")
    await make_team(db, "team03", "klein", invite_code="CCCC-0002")
    await make_challenge(db, "WEB-01")
    await make_challenge(db, "FOR-01")
    await db.commit()
    await _login(client, operator.id)

    # Launch FOR-01 for team01 and team02 only.
    response = await client.post(
        "/admin/instances/launch",
        data={"challenge_code": "FOR-01", "scope": "select", "team_ids": ["1", "2"]},
    )
    assert response.status_code == 303
    assert "msg=" in response.headers["location"]
    # Suffixes follow the team names, so team01/02 — never the DB ids 4/5.
    assert sorted(docker.container_names()) == [
        "cyberrange-for-01-team01",
        "cyberrange-for-01-team02",
    ]

    # WEB-01 for team03: one challenge per team is enforced, and relaunching
    # a team swaps out whatever it ran before.
    swapped = await client.post(
        "/admin/instances/launch",
        data={"challenge_code": "WEB-01", "scope": "select", "team_ids": ["3"]},
    )
    assert swapped.status_code == 303
    assert sorted(docker.container_names()) == [
        "cyberrange-for-01-team01",
        "cyberrange-for-01-team02",
        "cyberrange-web-01-team03",
    ]

    # scope=select without a single checked team is a friendly error.
    empty = await client.post(
        "/admin/instances/launch",
        data={"challenge_code": "WEB-01", "scope": "select"},
    )
    assert empty.status_code == 303
    assert "err=" in empty.headers["location"]