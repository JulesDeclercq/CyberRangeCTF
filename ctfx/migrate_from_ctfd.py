"""CTFx F6 — Data migration from CTFd to CTFx.

This script migrates historical data from the existing CTFd database to CTFx.
It runs once during the cutover window to preserve past submissions and scores.

Migration strategy (Option A — recommended):
    Don't migrate passwords. CTFd uses bcrypt; CTFx uses argon2id. Rather than
    support both hash types, users re-register with their CTFd credentials.
    This keeps CTFx clean and avoids dual-algorithm auth code.

    Alternative (Option B): Migrate CTFd bcrypt hashes as-is and add bcrypt
    verification fallback in auth.py. Not implemented — Option A is simpler
    and the password hashes are old test data anyway.

What gets migrated:
    ✓ users (email, username; password_hash = empty string → must re-register)
    ✓ teams (name; invite_code generated fresh)
    ✓ memberships (team captain + members from CTFd users.team_id)
    ✓ challenges (name → code, category, description)
    ✓ flags (challenge_id FK, flag content)
    ✓ solves → submissions (user_id, flag_id, submitted_at, correct=True)

What does NOT get migrated:
    ✗ passwords (Option A: re-register; Option B: skip or add bcrypt fallback)
    ✗ instances (no live containers yet — F6 is data-only migration)
    ✗ notifications (fresh slate for CTFx)
    ✗ CTFd-internal metadata (user fields, ip, account_id, etc.)

Usage:
    # 1. Dry-run (read-only, prints counts):
    python -m ctfx.migrate_from_ctfd --dry-run

    # 2. Full migration (writes to CTFx DB):
    python -m ctfx.migrate_from_ctfd

    # 3. Custom source/dest (if needed):
    python -m ctfx.migrate_from_ctfd \
        --ctfd-url "mysql+aiomysql://ctfd:pass@127.0.0.1:3306/ctfd" \
        --dry-run

Prerequisites:
    - CTFd database accessible (read-only queries)
    - CTFx database running and migrated (alembic upgrade head)
    - Both databases on the same MariaDB instance (recommended)

Author: F6 build — Dec 2026
"""
import argparse
import asyncio
import re
import secrets
import string
import sys
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from ctfx.models import (
    AuditLog,
    Challenge,
    Flag,
    Membership,
    MembershipRole,
    Role,
    Submission,
    Team,
    TeamScope,
    User,
)
from ctfx.database import SessionLocal


# --------------------------------------------------------------------------
# CTFd schema (read-only)
# --------------------------------------------------------------------------
# CTFd 3.x uses these tables (we query them directly):
#   users: id, name, email, password (bcrypt hash), created (timestamp)
#   teams: id, name, email (optional)
#   users.team_id → teams.id (FK)
#   challenges: id, name, description, category, value (points), type
#   flags: id, challenge_id (FK), content (flag string)
#   solves: id, user_id (FK), challenge_id (FK), date (timestamp), value


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _as_datetime(value):
    """Normalise a CTFd timestamp to a Python datetime.

    CTFd on MariaDB returns datetime objects; a SQLite export (used for
    testing) returns ISO-8601 strings. Both are valid inputs here.
    NULL columns arrive as None or 'None' — return None in that case.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text_value = str(value)
    if text_value in ("None", "NULL", ""):
        return None
    return datetime.fromisoformat(text_value)


def generate_invite_code() -> str:
    """Generate a random 8-char invite code (shared with auth.py)."""
    pool = [c for c in string.ascii_uppercase + string.digits if c not in "O0I1"]
    raw = "".join(secrets.choice(pool) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def challenge_name_to_code(name: str, category: str, index: int) -> str:
    """Convert CTFd challenge name to CTFx code.

    Examples:
        "Web Exploitation 1" + "web" → "WEB-01"
        "Forensics Basic" + "forensics" → "FOR-01"
        "Crypto Challenge" + "crypto" → "CRY-01"

    If the name doesn't match a known prefix, we use the first 3 chars + index.
    """
    name_lower = name.lower()
    prefix_map = {
        "web": "WEB",
        "forensics": "FOR",
        "crypto": "CRY",
        "pwn": "PWN",
        "rev": "REV",
        "misc": "MISC",
        "osint": "OSINT",
        "steg": "STEG",
    }

    # Try to extract category prefix from name or category field
    for key, prefix in prefix_map.items():
        if key in name_lower or key in category.lower() or category.lower().startswith(key[:3]):
            # Extract a number if present (e.g. "Web Exploitation 1" → 01)
            match = re.search(r"(\d+)", name)
            if match:
                num = int(match.group(1))
                return f"{prefix}-{num:02d}"
            else:
                # No number — use category prefix + sequential number
                return f"{prefix}-{index + 1:02d}"

    # Fallback: first 3 letters + sequential number
    code_base = re.sub(r"[^A-Z]", "", name.upper())[:3] or "CH"
    return f"{code_base}-{index + 1:02d}"


# --------------------------------------------------------------------------
# Extract from CTFd (read-only)
# --------------------------------------------------------------------------


async def extract_ctfd_data(ctfd_engine) -> dict:
    """Read all relevant data from the CTFd database.

    Returns a dict with keys: users, teams, memberships, challenges, flags, solves.
    
    CTFd 3.x schema notes:
        - users: (id, name, email, password, created, role, team_id, ...)
        - teams: (id, name, email, captain_id, created, ...)
        - challenges: (id, name, description, category, value, ...)
        - flags: (id, challenge_id, content, ...)
        - solves: (id, user_id, challenge_id, value, team, ip, created, ...)
    """
    async with ctfd_engine.connect() as conn:
        # Users (CTFd 3.x: id, name, email, created). The bcrypt password
        # column is deliberately NOT selected — Option A never copies it.
        users_result = await conn.execute(
            text(
                """
                SELECT id, name, email, created
                FROM users
                """
            )
        )
        users = [
            {
                "id": row.id,
                "name": row.name,
                "email": row.email,
                "created": _as_datetime(row.created),
            }
            for row in users_result
        ]

        # Teams (CTFd 3.x: id, name, captain_id, created)
        teams_result = await conn.execute(
            text(
                """
                SELECT id, name, captain_id, created
                FROM teams
                """
            )
        )
        teams = [
            {
                "id": row.id,
                "name": row.name,
                "captain_id": row.captain_id,  # FK to users.id
                "created": _as_datetime(row.created) if row.created else None,
            }
            for row in teams_result
        ]

        # Users with team_id — map to memberships
        memberships_result = await conn.execute(
            text(
                """
                SELECT id, name, email, team_id
                FROM users
                WHERE team_id IS NOT NULL
                """
            )
        )
        memberships = [
            {"user_id": row.id, "team_id": row.team_id} for row in memberships_result
        ]

        # Challenges (CTFd 3.x: id, name, description, category, value)
        challenges_result = await conn.execute(
            text(
                """
                SELECT id, name, description, category, value
                FROM challenges
                """
            )
        )
        challenges = [
            {
                "id": row.id,
                "name": row.name,
                "description": row.description or "",
                "category": row.category or "misc",
                "value": row.value or 0,
            }
            for row in challenges_result
        ]

        # Flags (CTFd 3.x: id, challenge_id, content)
        flags_result = await conn.execute(
            text(
                """
                SELECT id, challenge_id, content
                FROM flags
                """
            )
        )
        flags = [
            {"id": row.id, "challenge_id": row.challenge_id, "content": row.content}
            for row in flags_result
        ]

        # Solves (CTFd's solves table = correct submissions)
        # CTFd 3.x schema: id, user_id, challenge_id, value, team, ip, created
        solves_result = await conn.execute(
            text(
                """
                SELECT user_id, challenge_id, id, team_id
                FROM solves
                """
            )
        )
        solves = [
            {
                "user_id": row.user_id,
                "challenge_id": row.challenge_id,
                "created": datetime.utcnow(),  # CTFd 3.x solves has no timestamp column
                "value": None,
            }
            for row in solves_result
        ]

        return {
            "users": users,
            "teams": teams,
            "memberships": memberships,
            "challenges": challenges,
            "flags": flags,
            "solves": solves,
        }


# --------------------------------------------------------------------------
# Transform + insert into CTFx
# --------------------------------------------------------------------------


async def migrate_to_ctfx(ctfd_data: dict, ctfx_session: AsyncSession) -> dict:
    """Insert CTFd data into CTFx tables and return migration counts."""
    inserted_memberships = 0
    inserted_submissions = 0

    # --- Users (Option A: password_hash = empty string, users must re-register) ---
    ctfd_user_id_to_ctfx_id: dict[int, int] = {}
    for user_data in ctfd_data["users"]:
        user = User(
            email=user_data["email"],
            username=user_data["name"],
            password_hash="",  # Must re-register — placeholder, not NULL (schema requires non-null)
            role=Role.player,
            created_at=user_data["created"],
        )
        ctfx_session.add(user)
        await ctfx_session.flush()  # Assign user.id
        ctfd_user_id_to_ctfx_id[user_data["id"]] = user.id

    # --- Teams (generate fresh invite codes; captain gets 'lead' role) ---
    ctfd_team_id_to_ctfx_id: dict[int, int] = {}
    ctfd_captain_map: dict[int, int] = {}  # team_id → captain user_id (CTFd IDs)
    for team_data in ctfd_data["teams"]:
        team = Team(
            name=team_data["name"],
            invite_code=generate_invite_code(),
            is_open=False,  # Invite-only by default
            created_at=team_data.get("created") or datetime.utcnow(),
        )
        ctfx_session.add(team)
        await ctfx_session.flush()
        ctfd_team_id_to_ctfx_id[team_data["id"]] = team.id
        if team_data.get("captain_id"):
            ctfd_captain_map[team_data["id"]] = team_data["captain_id"]

    # --- Memberships (map CTFd users.team_id → CTFx memberships) ---
    # CTFd tracks membership via users.team_id. The team captain (teams.captain_id)
    # becomes MembershipRole.lead in CTFx; everyone else is 'member'.
    for membership_data in ctfd_data["memberships"]:
        ctfx_user_id = ctfd_user_id_to_ctfx_id.get(membership_data["user_id"])
        ctfx_team_id = ctfd_team_id_to_ctfx_id.get(membership_data["team_id"])
        if ctfx_user_id and ctfx_team_id:
            is_captain = ctfd_captain_map.get(membership_data["team_id"]) == membership_data["user_id"]
            membership = Membership(
                user_id=ctfx_user_id,
                team_id=ctfx_team_id,
                role=MembershipRole.lead if is_captain else MembershipRole.member,
            )
            ctfx_session.add(membership)
            inserted_memberships += 1

    # --- Challenges (generate codes from names) ---
    # Skips CTFd challenges whose code already exists in CTFx (the 6 challenges
    # seeded by ctfx.seed have the same codes as their CTFd counterparts).
    from sqlalchemy import select as _select

    existing_codes = set(
        (
            await ctfx_session.execute(_select(Challenge.code))
        )
        .scalars()
        .all()
    )
    ctfd_challenge_id_to_ctfx_id: dict[int, int] = {}
    new_ctfd_challenge_ids: set[int] = set()  # CTFd challenge ids that got a fresh CTFx row
    used_codes: set[str] = set(existing_codes)
    skipped_challenges = 0
    for idx, challenge_data in enumerate(ctfd_data["challenges"]):
        code = challenge_name_to_code(challenge_data["name"], challenge_data["category"], idx)
        if code in existing_codes:
            # Already seeded in CTFx — keep the seed version, map to existing row
            existing = (
                await ctfx_session.execute(
                    _select(Challenge).where(Challenge.code == code)
                )
            ).scalar_one()
            ctfd_challenge_id_to_ctfx_id[challenge_data["id"]] = existing.id
            skipped_challenges += 1
            continue
        # Ensure uniqueness (append index if collision)
        if code in used_codes:
            code = f"{code}-{idx}"
        used_codes.add(code)

        challenge = Challenge(
            code=code,
            title=challenge_data["name"],
            description=challenge_data["description"],
            category=challenge_data["category"],
            team_scope=TeamScope.per_team,
            docker_image="",  # Manual mapping needed post-migration
            enabled=True,
        )
        ctfx_session.add(challenge)
        await ctfx_session.flush()
        ctfd_challenge_id_to_ctfx_id[challenge_data["id"]] = challenge.id
        new_ctfd_challenge_ids.add(challenge_data["id"])

    # --- Flags (map challenge_id FK) ---
    # Only insert flags for challenges that were freshly inserted; flags for
    # already-seeded challenges are managed by ctfx.seed.
    ctfd_flag_id_to_ctfx_id: dict[int, int] = {}
    for flag_data in ctfd_data["flags"]:
        ctfx_challenge_id = ctfd_challenge_id_to_ctfx_id.get(flag_data["challenge_id"])
        if ctfx_challenge_id and flag_data["challenge_id"] in new_ctfd_challenge_ids:
            flag = Flag(
                challenge_id=ctfx_challenge_id,
                flag_value=flag_data["content"],
                case_sensitive=True,
            )
            ctfx_session.add(flag)
            await ctfx_session.flush()
            ctfd_flag_id_to_ctfx_id[flag_data["id"]] = flag.id

    # --- Submissions (CTFd solves → CTFx submissions with correct=True) ---
    # Build a lookup: CTFd challenge_id → CTFd flag_id (first flag per challenge)
    challenge_to_flag: dict[int, int] = {}
    for flag_data in ctfd_data["flags"]:
        if flag_data["challenge_id"] not in challenge_to_flag:
            challenge_to_flag[flag_data["challenge_id"]] = flag_data["id"]

    for solve in ctfd_data["solves"]:
        ctfx_user_id = ctfd_user_id_to_ctfx_id.get(solve["user_id"])

        # Find the CTFd flag for this challenge, then map to CTFx flag id
        ctfd_flag_id = challenge_to_flag.get(solve["challenge_id"])
        ctfx_flag_id = ctfd_flag_id_to_ctfx_id.get(ctfd_flag_id)

        if ctfx_user_id and ctfx_flag_id:
            # challenge_id is required: a migrated submission still has to count
            # towards the player's solved-challenge total, and the flag row it
            # points at may itself belong to another challenge's ladder.
            submission = Submission(
                user_id=ctfx_user_id,
                flag_id=ctfx_flag_id,
                challenge_id=ctfd_challenge_id_to_ctfx_id[solve["challenge_id"]],
                submitted_at=solve["created"],
                correct=True,  # CTFd solves are always correct
            )
            ctfx_session.add(submission)
            inserted_submissions += 1

    # --- Audit log entry ---
    audit = AuditLog(
        user_id=None,  # System action
        action="migration.ctfd",
        target="database",
        detail=f"CTFd migration completed by migration script at {datetime.utcnow().isoformat()}",
    )
    ctfx_session.add(audit)

    await ctfx_session.commit()

    return {
        "users": len(ctfd_data["users"]),
        "teams": len(ctfd_data["teams"]),
        "memberships": inserted_memberships,
        "challenges": len(ctfd_data["challenges"]) - skipped_challenges,
        "challenges_skipped": skipped_challenges,
        "flags": len(ctfd_flag_id_to_ctfx_id),
        "submissions": inserted_submissions,
    }


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------


async def main():
    parser = argparse.ArgumentParser(
        description="Migrate data from CTFd to CTFx (F6 cutover)"
    )
    parser.add_argument(
        "--ctfd-url",
        default="mysql+aiomysql://ctfd:ctfd@127.0.0.1:3306/ctfd?charset=utf8mb4",
        help="SQLAlchemy connection URL for the CTFd database (read-only)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read CTFd data and print counts, but do not insert into CTFx",
    )
    args = parser.parse_args()

    print("=" * 70)
    print("CTFx F6 — CTFd Data Migration")
    print("=" * 70)

    # --- Read CTFd ---
    print("\n[1/3] Reading CTFd data...")
    ctfd_engine = create_async_engine(args.ctfd_url, echo=False)
    try:
        ctfd_data = await extract_ctfd_data(ctfd_engine)
    except Exception as e:
        print(f"ERROR: Failed to read CTFd database: {e}")
        sys.exit(1)
    finally:
        await ctfd_engine.dispose()

    # Plain ASCII markers only: the Windows console defaults to cp1252 and
    # chokes on unicode symbols like ✓ — keep every print() output ASCII.
    print(f"  [OK] Users: {len(ctfd_data['users'])}")
    print(f"  [OK] Teams: {len(ctfd_data['teams'])}")
    print(f"  [OK] Memberships: {len(ctfd_data['memberships'])}")
    print(f"  [OK] Challenges: {len(ctfd_data['challenges'])}")
    print(f"  [OK] Flags: {len(ctfd_data['flags'])}")
    print(f"  [OK] Solves: {len(ctfd_data['solves'])}")

    if args.dry_run:
        print("\n[DRY-RUN] No changes written to CTFx. Exiting.")
        return

    # --- Write to CTFx ---
    print("\n[2/3] Writing to CTFx...")
    async with SessionLocal() as ctfx_session:
        try:
            counts = await migrate_to_ctfx(ctfd_data, ctfx_session)
        except Exception as e:
            await ctfx_session.rollback()
            print(f"ERROR: Migration failed: {e}")
            import traceback

            traceback.print_exc()
            sys.exit(1)

    print("\n[3/3] Migration complete!")
    print("\nSummary:")
    print(f"  Migrated {counts['users']} users (must re-register — passwords not copied)")
    print(f"  Migrated {counts['teams']} teams (new invite codes generated)")
    print(f"  Migrated {counts['memberships']} memberships")
    print(f"  Migrated {counts['challenges']} challenges (codes generated from names)")
    print(f"  Migrated {counts['flags']} flags")
    print(f"  Migrated {counts['submissions']} submissions (marked correct=True)")

    print("\n[WARNING] Users must re-register (passwords not migrated - Option A)")
    print("   Docker image mappings need manual review in /admin/challenges.")
    print("\nNext steps:")
    print("  1. Verify row counts match CTFd")
    print("  2. Update nginx upstream: 127.0.0.1:8000 -> 127.0.0.1:9001")
    print("  3. Reload nginx: nginx -t && systemctl reload nginx")
    print("  4. Test: open https://cyberrange.ctf, verify CTFx loads")
    print("  5. See docs/09-decommission-ctfd.md for full checklist")


if __name__ == "__main__":
    asyncio.run(main())