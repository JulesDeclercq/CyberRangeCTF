"""CTFx F6 — tests for the CTFd → CTFx migration script.

Two layers:
  * unit tests for the pure helpers (invite codes, challenge codes)
  * end-to-end tests: a throwaway SQLite database is seeded with CTFd-shaped
    data (users/teams/challenges/flags/solves), extracted via
    `extract_ctfd_data` and loaded into the CTFx test schema via
    `migrate_to_ctfx` — the same code path the real script runs on MariaDB.
    Plus a CLI dry-run test that proves --dry-run reads but never writes.
"""
import sys
from datetime import datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from ctfx.migrate_from_ctfd import (
    challenge_name_to_code,
    extract_ctfd_data,
    generate_invite_code,
    migrate_to_ctfx,
)
from ctfx.models import (
    AuditLog,
    Challenge,
    Flag,
    Membership,
    MembershipRole,
    Role,
    Submission,
    Team,
    User,
)

pytestmark = pytest.mark.asyncio


# --------------------------------------------------------------------------
# Fake CTFd source — SQLite stands in for the CTFd 3.x MariaDB schema.
# Only the columns the migration script reads are created.
# --------------------------------------------------------------------------

_CTFD_DDL = [
    """CREATE TABLE users (
           id INTEGER PRIMARY KEY,
           name TEXT NOT NULL,
           email TEXT NOT NULL,
           team_id INTEGER,
           created TEXT
       )""",
    """CREATE TABLE teams (
           id INTEGER PRIMARY KEY,
           name TEXT NOT NULL,
           captain_id INTEGER,
           created TEXT
       )""",
    """CREATE TABLE challenges (
           id INTEGER PRIMARY KEY,
           name TEXT NOT NULL,
           description TEXT,
           category TEXT,
           value INTEGER
       )""",
    """CREATE TABLE flags (
           id INTEGER PRIMARY KEY,
           challenge_id INTEGER NOT NULL,
           content TEXT NOT NULL
       )""",
    """CREATE TABLE solves (
           id INTEGER PRIMARY KEY,
           user_id INTEGER NOT NULL,
           challenge_id INTEGER NOT NULL,
           team_id INTEGER
       )""",
]

# Sample CTFd installation: 3 users (alice + bob on team 1, carol solo),
# 1 team captained by alice, 2 challenges, 2 flags, 3 solves.
_CTFD_SEED = [
    "INSERT INTO users (id, name, email, team_id, created) VALUES "
    "(1, 'alice', 'alice@vives.be', 1, '2026-11-01 10:00:00'), "
    "(2, 'bob', 'bob@vives.be', 1, '2026-11-02 10:00:00'), "
    "(3, 'carol', 'carol@vives.be', NULL, '2026-11-03 10:00:00')",
    "INSERT INTO teams (id, name, captain_id, created) VALUES "
    "(1, 'Alpha Team', 1, '2026-11-01 09:00:00')",
    "INSERT INTO challenges (id, name, description, category, value) VALUES "
    "(1, 'Web Exploitation 1', 'SQL injection fun', 'web', 50), "
    "(2, 'Forensics Basics', 'find the bytes', 'forensics', 100)",
    "INSERT INTO flags (id, challenge_id, content) VALUES "
    "(1, 1, 'flag{web1}'), (2, 2, 'flag{for1}')",
    "INSERT INTO solves (id, user_id, challenge_id, team_id) VALUES "
    "(1, 1, 1, 1), "
    "(2, 2, 1, 1), "
    "(3, 1, 2, 1)",
]


@pytest_asyncio.fixture
async def ctfd_engine():
    """A throwaway SQLite file that looks like a CTFd 3.x database."""
    db_path = Path(__file__).with_name("ctfd_fake.db")
    db_path.unlink(missing_ok=True)
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")
    async with engine.begin() as conn:
        for ddl in _CTFD_DDL:
            await conn.execute(text(ddl))
        for statement in _CTFD_SEED:
            await conn.execute(text(statement))
    yield engine
    await engine.dispose()
    db_path.unlink(missing_ok=True)


# --------------------------------------------------------------------------
# Helper unit tests
# --------------------------------------------------------------------------


async def test_generate_invite_code_format():
    """8 random chars, XXXX-XXXX layout, no ambiguous characters (O0I1)."""
    for _ in range(20):
        code = generate_invite_code()
        assert len(code) == 9
        assert code[4] == "-"
        assert not set(code.replace("-", "")) & set("O0I1")


async def test_challenge_name_to_code():
    """Known categories map to their prefix; numbers come from the name."""
    assert challenge_name_to_code("Web Exploitation 1", "web", 0) == "WEB-01"
    # No number in the name → sequential number from the challenge index.
    assert challenge_name_to_code("Forensics Basic", "forensics", 1) == "FOR-02"
    assert challenge_name_to_code("Crypto Challenge", "crypto", 0) == "CRY-01"
    # Unknown name AND unknown category → first letters of the name.
    assert challenge_name_to_code("Quantum Riddle", "blockchain", 5) == "QUA-06"


# --------------------------------------------------------------------------
# End-to-end: extract from CTFd, load into CTFx
# --------------------------------------------------------------------------


async def test_extract_reads_all_ctfd_tables(ctfd_engine):
    data = await extract_ctfd_data(ctfd_engine)
    assert len(data["users"]) == 3
    assert len(data["teams"]) == 1
    assert len(data["memberships"]) == 2  # alice + bob have team_id = 1
    assert len(data["challenges"]) == 2
    assert len(data["flags"]) == 2
    assert len(data["solves"]) == 3
    # SQLite returns strings; the extract step must normalise them.
    assert data["users"][0]["created"] == datetime(2026, 11, 1, 10, 0, 0)


async def test_full_migration_populates_ctfx(db, ctfd_engine):
    data = await extract_ctfd_data(ctfd_engine)
    counts = await migrate_to_ctfx(data, db)

    assert counts == {
        "users": 3,
        "teams": 1,
        "memberships": 2,
        "challenges": 2,
        "challenges_skipped": 0,
        "flags": 2,
        "submissions": 3,
    }

    # Users: imported as players, empty password hash (Option A → re-register).
    users = (await db.execute(select(User).order_by(User.username))).scalars().all()
    assert [u.username for u in users] == ["alice", "bob", "carol"]
    assert all(u.password_hash == "" for u in users)
    assert all(u.role == Role.player for u in users)

    # Team: fresh invite code, invite-only by default.
    team = (await db.execute(select(Team))).scalar_one()
    assert team.name == "Alpha Team"
    assert len(team.invite_code) == 9 and team.invite_code[4] == "-"
    assert team.is_open is False

    # Memberships: captain (alice) is lead, bob is member, carol has none.
    membership_rows = (
        await db.execute(
            select(User.username, Membership.role)
            .join(Membership, Membership.user_id == User.id)
            .order_by(User.username)
        )
    ).all()
    assert [(row.username, row.role) for row in membership_rows] == [
        ("alice", MembershipRole.lead),
        ("bob", MembershipRole.member),
    ]

    # Challenges: codes generated from names, docker image left for manual mapping.
    challenges = (
        await db.execute(select(Challenge).order_by(Challenge.id))
    ).scalars().all()
    assert [c.code for c in challenges] == ["WEB-01", "FOR-02"]
    assert [c.title for c in challenges] == ["Web Exploitation 1", "Forensics Basics"]
    assert all(c.docker_image == "" for c in challenges)

    # Flags kept their content, linked to the migrated challenges.
    flags = (await db.execute(select(Flag).order_by(Flag.id))).scalars().all()
    assert sorted(f.flag_value for f in flags) == ["flag{for1}", "flag{web1}"]
    assert {f.challenge_id for f in flags} == {c.id for c in challenges}

    # Submissions: every CTFd solve becomes a correct submission with its date.
    submissions = (
        await db.execute(select(Submission).order_by(Submission.submitted_at))
    ).scalars().all()
    assert len(submissions) == 3
    assert all(s.correct is True for s in submissions)
    # CTFd 3.x solves has no timestamp column, so migrated submissions get
    # the migration time — just assert it is a real datetime, not null.
    assert all(s.submitted_at is not None for s in submissions)
    alice = users[0]
    assert sum(1 for s in submissions if s.user_id == alice.id) == 2

    # Audit trail: exactly one migration entry, no user attached (system action).
    audit = (
        await db.execute(select(AuditLog).where(AuditLog.action == "migration.ctfd"))
    ).scalars().all()
    assert len(audit) == 1
    assert audit[0].user_id is None
    assert "CTFd migration completed" in audit[0].detail


async def test_duplicate_challenge_names_get_unique_codes(db, ctfd_engine):
    """Two challenges that map to the same code must not collide."""
    async with ctfd_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO challenges (id, name, description, category, value) "
                "VALUES (3, 'Web Exploitation 1', 'again', 'web', 50)"
            )
        )
        await conn.execute(
            text("INSERT INTO flags (id, challenge_id, content) VALUES (3, 3, 'flag{x}')")
        )

    data = await extract_ctfd_data(ctfd_engine)
    await migrate_to_ctfx(data, db)

    codes = list((await db.execute(select(Challenge.code))).scalars().all())
    assert len(codes) == len(set(codes))  # unique constraint would fail otherwise
    assert "WEB-01" in codes
    assert "WEB-01-2" in codes  # collision fallback: code + source index


# --------------------------------------------------------------------------
# CLI dry-run: reads CTFd, writes nothing to CTFx
# --------------------------------------------------------------------------


async def test_dry_run_reads_but_never_writes(db, ctfd_engine, monkeypatch):
    """--dry-run prints counts and exits before touching the CTFx DB.

    No SessionLocal patching needed: conftest already forces the CTFx DB to
    the same test SQLite file, so a dry-run regression that starts writing
    would show up in the count assertions below.
    """
    from ctfx import migrate_from_ctfd as migration

    ctfd_path = Path(__file__).with_name("ctfd_fake.db")
    argv = [
        "migrate_from_ctfd",
        "--ctfd-url",
        f"sqlite+aiosqlite:///{ctfd_path.as_posix()}",
        "--dry-run",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    await migration.main()  # must return without raising

    # Nothing was written: the CTFx schema is still empty.
    assert (await db.execute(select(func.count()).select_from(User))).scalar() == 0
    assert (await db.execute(select(func.count()).select_from(Challenge))).scalar() == 0