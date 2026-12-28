"""Per-team flag ladders.

``challengecatalogus.md`` requires a *unique* set of 10 flags per team per
run, generated with a cryptographically secure RNG. Two properties matter
here:

*Uniqueness across teams* — a flag one team finds is worthless to another,
so a shared answer key cannot leak through a solved challenge.

*Stability within a run* — a restart of the same container must not invalidate
flags the team already found. That is what ``Instance.launch_id`` is for: the
ladder is derived from ``(team_id, challenge_id, launch_id)``, so re-seeding
the same instance reproduces the same strings.

The values are deliberately boring-safe: lowercase alphanumerics only, wrapped
in a ``flag{...}`` shape. The init scripts splice them into config files with
``sed`` and into binaries by raw byte replacement, so anything containing a
delimiter or a newline would corrupt the puzzle. FOR-01 also base64-encodes
flag 10, and CRY-02 embeds flag 1 in Python source, so the alphabet is kept to
characters that survive all of that untouched.
"""

from __future__ import annotations

import hashlib
import secrets

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ctfx.models import Flag, Submission

INIT_FLAG_COUNT = 10

# Prefix shared by every flag. Kept short and fixed so players can grep for it.
FLAG_PREFIX = "flag{"
FLAG_SUFFIX = "}"

# Entropy characters. Excluded: characters with shell/sed/quote meaning and
# anything non-ASCII, because the values travel through `sed -i` and `printf`.
_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"

# Payload length in characters. 20 chars over a 36-symbol alphabet is ~103
# bits, which is comfortably unguessable and still fits String(255).
_PAYLOAD_LEN = 20


def _token(seed_material: str, position: int) -> str:
    """One deterministic flag, derived with SHA-256 (not `random`).

    The random part comes from ``secrets`` mixed into the seed material, so
    the output depends on both the unpredictable per-launch salt and the
    position in the ladder. Replaying the same inputs yields the same flag.
    """
    digest = hashlib.sha256(f"{seed_material}|{position}".encode()).digest()
    # Expand the 32-byte digest far enough for the payload length by hashing
    # the digest itself; over a 36-symbol alphabet there is no bias concern
    # at this length.
    out: list[str] = []
    block = digest
    while len(out) < _PAYLOAD_LEN:
        for byte in block:
            out.append(_ALPHABET[byte % len(_ALPHABET)])
            if len(out) == _PAYLOAD_LEN:
                break
        block = hashlib.sha256(block).digest()
    return FLAG_PREFIX + "".join(out[:_PAYLOAD_LEN]) + FLAG_SUFFIX


def generate_ladder(
    team_id: int, challenge_id: int, salt: str
) -> list[str]:
    """The 10 flags for one team's copy of one challenge, easiest first.

    ``salt`` is the unpredictable part: pass ``str(instance.id)`` so the
    ladder is unique per launch but stable for that launch.
    """
    seed_material = f"ctfx:{team_id}:{challenge_id}:{salt}"
    return [_token(seed_material, position) for position in range(1, INIT_FLAG_COUNT + 1)]


async def ladder_for(
    session: AsyncSession, team_id: int, challenge_id: int, salt: str
) -> list[str]:
    """This team's flags for this challenge, persisted.

    Rows are matched by value and reused wherever possible, so launching twice
    for the same team does not churn flag ids. That matters because
    ``submissions.flag_id`` is ``ON DELETE SET NULL``: deleting a rung that the
    team already solved would silently void the solve, and since a relaunch
    reuses ``Instance.launch_id`` the values are identical — the deletion would
    destroy earned points without the puzzle changing at all.

    Only rungs whose value actually changed are replaced, which is what happens
    when the salt is re-rolled and the team genuinely gets a new answer key.
    Template rows (``team_id IS NULL``) are left alone: they are what the
    operator authored and what players see in the admin flag list.
    """
    values = generate_ladder(team_id, challenge_id, salt)
    wanted = {position: value for position, value in enumerate(values, start=1)}

    existing = (
        await session.execute(
            select(Flag).where(Flag.team_id == team_id, Flag.challenge_id == challenge_id)
        )
    ).scalars().all()

    # A stale row is one that no longer matches the rung it occupies (value
    # changed) or duplicates a position another row already claims.
    claimed: dict[int, int] = {}
    retired: list[Flag] = []
    for flag in sorted(existing, key=lambda f: (f.position or 0, f.id)):
        position = flag.position
        if position in wanted and flag.flag_value == wanted[position]:
            claimed[position] = flag.id
            continue
        retired.append(flag)

    for flag in retired:
        # Retire the old rungs *and* release the attempts that point at them.
        # `ON DELETE SET NULL` covers this at the database level, but SQLite
        # does not enforce foreign keys by default, so doing it here keeps both
        # backends honest and keeps in-session objects consistent.
        await session.execute(
            update(Submission)
            .where(Submission.flag_id == flag.id)
            .values(flag_id=None)
        )
        await session.delete(flag)
    await session.flush()

    created = [
        Flag(
            challenge_id=challenge_id,
            team_id=team_id,
            flag_value=value,
            case_sensitive=True,
            position=position,
            points=position,  # punten = vlagnummer (catalogue)
        )
        for position, value in wanted.items()
        if position not in claimed
    ]
    session.add_all(created)
    await session.flush()
    return values


def fresh_salt() -> str:
    """A new unpredictable salt for a launch (240 bits from the OS RNG)."""
    return secrets.token_hex(30)