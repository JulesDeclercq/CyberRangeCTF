"""Shared pytest fixtures for the CTFx test suite.

The database URL is forced to a throwaway SQLite file *before* `ctfx.database`
is imported: that module builds its engine at import time from the settings,
and tests must never talk to a real MariaDB.
"""
import os
from pathlib import Path

_TEST_DB = Path(__file__).resolve().with_name("ctfx_test.db")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB.as_posix()}"

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy import select  # noqa: E402

from ctfx.database import Base, engine  # noqa: E402
from ctfx.database import SessionLocal  # noqa: E402
from ctfx.models import (  # noqa: E402
    Challenge,
    Flag,
    Membership,
    MembershipRole,
    Role,
    Team,
    User,
)
from ctfx.tests.fake_docker import FakeDocker  # noqa: E402


@pytest.fixture(autouse=True)
def _stub_crypt(monkeypatch):
    """Let the suite run on hosts without glibc ``crypt`` (the Windows dev box).

    Production runs on the Linux VM, where the real ``crypt`` is present and is
    exercised by ``test_container_password_uses_glibc_crypt``. Tests that assert
    on the container hash see a deterministic value instead of a real digest, so
    they check the wiring rather than the crypto.
    """
    from ctfx.auth import crypt_available

    if crypt_available():
        return
    monkeypatch.setattr(
        "ctfx.auth.crypt_sha512",
        lambda password, salt=None: f"$6$stub${password}",
    )


@pytest_asyncio.fixture
async def db():
    """A fresh schema plus one session, torn down after the test.

    The session is closed *before* the schema is dropped: SQLite keeps a
    pooled connection open afterwards, and an open connection suppresses the
    DROP, so the next test would inherit the previous test's rows.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
def docker(monkeypatch):
    """Replace `run_docker` with an in-memory fake and record every call.

    The fake starts out as an image *without* an init script, so the majority
    of tests keep exercising the "no flag ladder" path. Tests that care about
    flag seeding set `has_init_script` on the returned fake.
    """
    fake = FakeDocker()
    import ctfx.orchestrator as orchestrator

    monkeypatch.setattr(orchestrator, "run_docker", fake)
    return fake


# --------------------------------------------------------------------------
# Seed helpers
# --------------------------------------------------------------------------


async def make_user(db, username, email=None, role=Role.player,
                    container_password_hash=""):
    """Insert a user with a dummy password hash."""
    user = User(
        email=email or f"{username}@vives.be",
        username=username,
        password_hash="not-a-real-hash",
        container_password_hash=container_password_hash,
        role=role,
    )
    db.add(user)
    await db.flush()
    return user


async def make_team(db, name, *members, invite_code=None, container_password_hash=""):
    """Insert a team with the given member usernames (lead = first member)."""
    team = Team(
        name=name,
        invite_code=invite_code or f"{name[:4].upper()}-TEAM",
    )
    db.add(team)
    await db.flush()
    for index, username in enumerate(members):
        user = await make_user(
            db, username, container_password_hash=container_password_hash
        )
        db.add(
            Membership(
                user_id=user.id,
                team_id=team.id,
                role=MembershipRole.lead if index == 0 else MembershipRole.member,
            )
        )
    await db.flush()
    return team


async def make_challenge(
    db,
    code,
    docker_image="ctfx/web:latest",
    enabled=True,
):
    """Insert one catalogue entry."""
    challenge = Challenge(
        code=code,
        title=code.replace("-", " ").title(),
        description=f"{code} description",
        category="web",
        docker_image=docker_image,
        enabled=enabled,
    )
    db.add(challenge)
    await db.flush()
    return challenge


async def make_flags(db, challenge, code, count=10):
    """Insert template flags (``team_id IS NULL``) for a challenge.

    These are the operator-authored fallback rows: worth 0 points, no team.
    A launch does not need them — it generates its own per-team ladder from
    ``flags.generate_ladder`` — but tests that check a submission or the
    admin flag list still need rows that exist before anything is launched.
    """
    flags = [
        Flag(
            challenge_id=challenge.id,
            team_id=None,
            flag_value=f"flag{{{code.lower()}_flag_{n}}}",
            position=n + 1,
            points=0,
        )
        for n in range(count)
    ]
    db.add_all(flags)
    await db.flush()
    return flags


async def member_usernames(db, team_id):
    """Usernames of a team, sorted — what the orchestrator provisions."""
    rows = await db.execute(
        select(User.username)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.team_id == team_id)
        .order_by(User.username)
    )
    return list(rows.scalars().all())