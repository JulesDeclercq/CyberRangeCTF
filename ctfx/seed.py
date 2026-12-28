"""Seed the challenge catalogue with the six standard challenges (F3).

Run from the project root (after `alembic upgrade head`):

    python -m ctfx.seed

Inserts WEB-01, WEB-02, FOR-01, FOR-02, CRY-01, CRY-02 (descriptions from
docs/deliverables/challengecatalogus.md) plus one flag each. Existing codes
are skipped, so the script is safe to run twice.

The flag values below are demo values — replace them with real flags (or
let operators add them via /admin/challenges/<id>/edit) before using this
for a live event.
"""
import asyncio

from sqlalchemy import select

from ctfx.database import SessionLocal
from ctfx.models import Challenge, Flag, TeamScope

# (code, title, category, description, docker_image, flag)
SEED_CHALLENGES = [
    (
        "WEB-01",
        "Misconfigured Portal",
        "web",
        "A legacy IT portal was due to be migrated in September. The migration "
        "was postponed, the host was decommissioned, and nobody cleaned up "
        "behind it.\n\n"
        "You have the server's working directory as it was the day it was "
        "pulled: application source, configuration, deployment helpers, logs, "
        "a database dump and the repository metadata. Nothing is running and "
        "there is no network.\n\n"
        "Ten credentials, tokens and notes are still in here. Read the "
        "machine the way an incident responder would.",
        "cyberrangectf/web01:1.0",
        "flag{web01_demo_placeholder}",
    ),
    (
        "WEB-02",
        "Broken Access Workflow",
        "web",
        "ApprovalFlow is the internal system teams use to request and approve "
        "access to sensitive data. It has been running for two years and "
        "nobody has audited it.\n\n"
        "You have the full deployment: source, the seeder that builds the "
        "database, workflow documentation, a ticket export, last October's "
        "security review and the November access logs.\n\n"
        "Ten pieces of evidence show the approval process can be subverted. "
        "Some are in the code, some in the data, some only in the gap between "
        "the documentation and what the code actually does.",
        "cyberrangectf/web02:1.0",
        "flag{web02_demo_placeholder}",
    ),
    (
        "FOR-01",
        "Suspicious Timeline",
        "forensics",
        "Security received an alert on a finance workstation and pulled a "
        "snapshot before anybody touched it. This is that snapshot.\n\n"
        "System logs, the authentication log, a user's shell history, the "
        "package manager log, the cron table and a directory of first-responder "
        "evidence. There is a draft incident report and a timeline somebody "
        "started but did not finish.\n\n"
        "Reconstruct what happened and find the ten things here that do not "
        "add up.",
        "cyberrangectf/for01:1.0",
        "flag{for01_demo_placeholder}",
    ),
    (
        "FOR-02",
        "Layered Evidence",
        "forensics",
        "An incident pack: seven items recovered from a workstation during an "
        "investigation, plus the notes the recovering analyst left behind.\n\n"
        "The items are layered. Some contain other things, some carry their "
        "interesting content as metadata rather than payload, and one is an "
        "executable — that is evidence, not a target.\n\n"
        "Ten pieces of information are hidden across the layers, and several "
        "only become reachable once you have something from an earlier one.",
        "cyberrangectf/for02:1.0",
        "flag{for02_demo_placeholder}",
    ),
    (
        "CRY-01",
        "Weak Key Exchange",
        "crypto",
        "A vault service uses a key-exchange protocol that was superseded "
        "three drafts ago. The upgrade was scheduled, coordinated with two "
        "other teams, and never happened.\n\n"
        "You have the protocol documentation, the key-schedule notes, the "
        "material the service generates on start-up and five captures from a "
        "single session.\n\n"
        "The construction has four known weaknesses. They were all raised in "
        "writing. None were fixed.",
        "cyberrangectf/cry01:1.0",
        "flag{cry01_demo_placeholder}",
    ),
    (
        "CRY-02",
        "Protocol Misuse",
        "crypto",
        "An approval-signing helper encrypts the records it stores. An "
        "October security review found five problems with it, four of which "
        "are construction mistakes rather than implementation bugs — so "
        "replacing the cipher would fix none of them.\n\n"
        "You have the helper's source, the artifacts the review produced, the "
        "review itself, a threat model and a September incident write-up.\n\n"
        "Prove the weaknesses from the evidence and recover the payload from "
        "the chain they leave behind.",
        "cyberrangectf/cry02:1.0",
        "flag{cry02_demo_placeholder}",
    ),
]


async def seed() -> None:
    """Insert the seeded challenges; skip codes that already exist."""
    async with SessionLocal() as db:
        existing = {
            code
            for (code,) in (await db.execute(select(Challenge.code))).all()
        }
        added = 0
        for code, title, category, description, image, flag_value in SEED_CHALLENGES:
            if code in existing:
                print(f"skip  {code} (already exists)")
                continue
            challenge = Challenge(
                code=code,
                title=title,
                description=description,
                category=category,
                team_scope=TeamScope.per_team,
                docker_image=image,
                enabled=True,
            )
            db.add(challenge)
            await db.flush()  # assigns challenge.id
            # Template flag (team_id NULL): the operator-authored value the
            # challenge detail page shows and submissions fall back to before
            # a team has launched. Points stay 0 — real credit comes from the
            # per-team ladder the controller generates at launch.
            db.add(
                Flag(
                    challenge_id=challenge.id,
                    team_id=None,
                    flag_value=flag_value,
                    case_sensitive=True,
                    position=1,
                    points=0,
                )
            )
            added += 1
            print(f"added {code} — {title}")
        await db.commit()
        print(f"\n{added} challenge(s) added, {len(existing)} skipped.")


if __name__ == "__main__":
    asyncio.run(seed())
