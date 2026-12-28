"""Tests for the per-team player cap (settings.team_max_members).

The cap keeps a class in teams of a manageable size. It applies where a
player chooses their own team — registering with an invite code, and the
drag & drop self-join — but never locks an operator out, because a class
that grew mid-event still has to be reshuffled.
"""
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from ctfx.app import app
from ctfx.auth import make_session_cookie
from ctfx.config import get_settings
from ctfx.models import Membership, MembershipRole, Role, User
from ctfx.tests.conftest import make_team, make_user

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", follow_redirects=False
    ) as http:
        yield http


async def _login(client, user_id):
    client.cookies.set("ctfx_session", make_session_cookie(user_id))


async def _members(db, team_id):
    return (
        await db.execute(
            select(Membership).where(Membership.team_id == team_id)
        )
    ).scalars().all()


async def _fill_to_cap(db, team, is_open=False):
    """Top a team up to exactly the cap and commit.

    `make_team` already inserted its first member as lead, so cap-1 further
    memberships brings the team to the limit.
    """
    existing = len(await _members(db, team.id))
    for n in range(get_settings().team_max_members - existing):
        user = await make_user(db, f"{team.name[:4]}x{n}")
        db.add(
            Membership(user_id=user.id, team_id=team.id, role=MembershipRole.member)
        )
    team.is_open = is_open
    await db.commit()
    return team


async def _register(client, email, username, invite_code):
    return await client.post(
        "/register",
        data={
            "email": email,
            "username": username,
            "password": "Wachtwoord1!",
            "invite_code": invite_code,
        },
    )


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------


async def test_registration_refuses_a_full_team_by_invite_code(client, db):
    cap = get_settings().team_max_members
    team = await make_team(db, "Team Vol", "jan", invite_code="VOL-0001")
    await _fill_to_cap(db, team)

    response = await _register(client, "late@vives.be", "late", team.invite_code)

    assert response.status_code == 200  # the form is re-shown with an error
    assert "is full" in response.text
    # Nothing was written: no account, and the team is still at the cap.
    assert (await db.execute(
        select(User).where(User.username == "late")
    )).scalars().all() == []
    assert len(await _members(db, team.id)) == cap


async def test_registration_skips_a_full_open_team_for_one_with_space(client, db):
    full = await make_team(db, "Team Volledig", "jan", invite_code="VULL-0001")
    await _fill_to_cap(db, full, is_open=True)
    room = await make_team(db, "Team Ruimte", "piet", invite_code="RUIM-0001")
    room.is_open = True
    await db.commit()

    response = await _register(client, "niewat@vives.be", "niewat", "")

    assert response.status_code == 303  # registered and logged in straight away
    new_user = (
        await db.execute(select(User).where(User.username == "niewat"))
    ).scalar_one()
    memberships = (
        await db.execute(
            select(Membership).where(Membership.user_id == new_user.id)
        )
    ).scalars().all()
    assert [m.team_id for m in memberships] == [room.id]


async def test_registration_reports_when_every_open_team_is_full(client, db):
    """Failing loudly beats quietly creating a class full of solo teams."""
    only = await make_team(db, "Team Enig", "jan", invite_code="ENIG-0001")
    await _fill_to_cap(db, only, is_open=True)

    response = await _register(client, "helemaalvol@vives.be", "vol", "")

    assert response.status_code == 200
    assert "Every open team is full" in response.text
    assert (await db.execute(
        select(User).where(User.username == "vol")
    )).scalars().all() == []


async def test_registration_still_makes_a_personal_team_without_open_teams(client, db):
    """No open team at all is a different situation from all-open-teams-full."""
    response = await _register(client, "alleen@vives.be", "alleen", "")

    assert response.status_code == 303
    new_user = (
        await db.execute(select(User).where(User.username == "alleen"))
    ).scalar_one()
    memberships = (
        await db.execute(
            select(Membership).where(Membership.user_id == new_user.id)
        )
    ).scalars().all()
    assert len(memberships) == 1
    assert memberships[0].role == MembershipRole.lead


# --------------------------------------------------------------------------
# Drag & drop self-join
# --------------------------------------------------------------------------


async def test_self_join_refuses_a_full_team(client, db):
    team = await make_team(db, "Team Drag", "jan", invite_code="DRAG-0001")
    await _fill_to_cap(db, team, is_open=True)
    player = await make_user(db, "sleeproud")
    await db.commit()
    await _login(client, player.id)

    response = await client.post(
        "/admin/memberships/move", data={"user_id": player.id, "team_id": team.id}
    )

    assert response.status_code == 409
    assert "is full" in response.json()["error"]


async def test_an_operator_can_still_overfill_a_team(client, db):
    """The cap never locks out the reshuffling a live class needs."""
    cap = get_settings().team_max_members
    operator = await make_user(db, "opcap", role=Role.operator)
    team = await make_team(db, "Team Over", "jan", invite_code="OVER-0001")
    await _fill_to_cap(db, team)  # already at the cap
    outsider = await make_user(db, "buitenman")
    await db.commit()
    await _login(client, operator.id)

    response = await client.post(
        "/admin/memberships/move", data={"user_id": outsider.id, "team_id": team.id}
    )

    assert response.status_code == 200
    assert len(await _members(db, team.id)) == cap + 1