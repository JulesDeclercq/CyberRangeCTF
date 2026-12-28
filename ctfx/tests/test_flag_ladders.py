"""Tests for the per-team flag ladder, points and wrong-attempt recording.

These cover behaviour added on top of the original single-flag model:
``docs/deliverables/challengecatalogus.md`` requires a unique ladder per team,
points equal to the flag number, and enough information to review a wrong guess.
The pure generator itself is covered by `test_flag_generator.py`.
"""
import pytest
from sqlalchemy import select

from ctfx.challenges import _scoreboard_rows, _solved_codes, _user_history
from ctfx.models import (
    Flag,
    Membership,
    Submission,
    User,
)
from ctfx.tests.conftest import make_challenge, make_team

pytestmark = pytest.mark.asyncio


async def _member(db, team):
    """The single player that ``make_team`` registered for ``team``."""
    return (await db.execute(
        select(User).join(Membership, Membership.user_id == User.id)
        .where(Membership.team_id == team.id)
    )).scalars().first()


async def test_launch_gives_each_team_its_own_ladder(db, docker):
    docker.has_init_script = True
    team_a = await make_team(db, "Team A", "anna", invite_code="AAAA-0001")
    team_b = await make_team(db, "Team B", "bert", invite_code="BBBB-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()

    inst_a = await _launch_pair(db, "WEB-01", team_a)
    inst_b = await _launch_pair(db, "WEB-01", team_b)

    seen = (await db.execute(
        select(Flag.team_id, Flag.flag_value).where(Flag.team_id.isnot(None))
    )).all()
    by_team = {}
    for team_id, value in seen:
        by_team.setdefault(team_id, set()).add(value)
    assert len(by_team) == 2
    assert not by_team[team_a.id] & by_team[team_b.id]

    # The container for each team holds exactly its own 10 flags.
    assert set(docker.containers[inst_a.container_name]["flags"]) == by_team[team_a.id]
    assert set(docker.containers[inst_b.container_name]["flags"]) == by_team[team_b.id]


async def test_relaunch_reproduces_the_same_flags(db, docker):
    """A restart must not invalidate flags a team already found."""
    docker.has_init_script = True
    team = await make_team(db, "Team Rel", "rick", invite_code="RELA-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()

    first = await _launch_pair(db, "WEB-01", team)
    before = sorted(
        v for (v,) in (await db.execute(
            select(Flag.flag_value).where(Flag.team_id == team.id)
        )).all()
    )
    salt = first.launch_id

    # Stop, then relaunch the same challenge for the same team.
    from ctfx.orchestrator import stop_instance

    await stop_instance(first.id, db=db)
    second = await _launch_pair(db, "WEB-01", team)

    assert second.launch_id == salt  # reused, not re-rolled
    after = sorted(
        v for (v,) in (await db.execute(
            select(Flag.flag_value).where(Flag.team_id == team.id)
        )).all()
    )
    assert before == after


async def test_relaunch_keeps_earned_points(db, docker):
    """A relaunch must not silently void solves the team already earned.

    The ladder is rebuilt on every launch, but rebuilding it by deleting rows
    trips ``submissions.flag_id``'s ``ON DELETE SET NULL`` — so a correct solve
    stops scoring even though the flag values in the container never changed.
    """
    docker.has_init_script = True
    team = await make_team(db, "Team Keep", "kate", invite_code="KEEP-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()

    first = await _launch_pair(db, "WEB-01", team)
    ladder = (await db.execute(
        select(Flag).where(Flag.team_id == team.id).order_by(Flag.position)
    )).scalars().all()

    user = await _member(db, team)
    db.add(Submission(
        user_id=user.id, flag_id=ladder[2].id, challenge_id=first.challenge_id,
        attempt_value=ladder[2].flag_value, correct=True,
    ))
    await db.commit()

    from ctfx.orchestrator import stop_instance

    await stop_instance(first.id, db=db)
    await _launch_pair(db, "WEB-01", team)

    # The solve still points at a real flag of this team, and still scores.
    solved = await _solved_codes(db, user.id)
    assert solved == {"WEB-01"}
    rows = await _scoreboard_rows(db)
    row = next(r for r in rows if r[0].id == team.id)
    assert row[3] == 3  # rung 3


async def test_changed_salt_replaces_only_the_stale_rungs(db, docker):
    """When the answer key really does change, the stale rows go and are replaced.

    Guards the other half of the reuse logic: matching by value must not leave
    an old rung behind when its value no longer matches what the container
    holds, and must keep ``uq_flag_slot`` satisfiable.
    """
    docker.has_init_script = True
    team = await make_team(db, "Team Resalt", "sandra", invite_code="RESA-0001")
    await make_challenge(db, "WEB-01")
    await db.commit()

    first = await _launch_pair(db, "WEB-01", team)
    old_ladder = (await db.execute(
        select(Flag).where(Flag.team_id == team.id).order_by(Flag.position)
    )).scalars().all()
    old_values = {f.flag_value for f in old_ladder}

    from ctfx.flags import ladder_for

    # Same challenge/team, brand-new salt: every value changes.
    await ladder_for(db, team.id, first.challenge_id, "a-different-salt")
    await db.commit()

    new_ladder = (await db.execute(
        select(Flag).where(Flag.team_id == team.id).order_by(Flag.position)
    )).scalars().all()

    # Still exactly one row per rung, holding the *new* values: no old rung is
    # left behind and no rung is duplicated.
    assert sorted(f.position for f in new_ladder) == list(range(1, 11))
    assert len(new_ladder) == 10
    assert len({f.flag_value for f in new_ladder}) == 10
    assert not {f.flag_value for f in new_ladder} & set(old_values)


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------


async def test_points_equal_the_flag_number_and_sum_to_55(db):
    challenge = await make_challenge(db, "WEB-01")
    team = await make_team(db, "Team_pts", "paul", invite_code="PTMS-0001")
    await db.commit()

    from ctfx.flags import ladder_for

    values = await ladder_for(db, team.id, challenge.id, "salt")
    points = (await db.execute(
        select(Flag.points).where(Flag.challenge_id == challenge.id, Flag.team_id == team.id)
    )).scalars().all()
    assert sorted(points) == list(range(1, 11))
    # The catalogue's maximum per team per challenge: 1+2+...+10.
    assert sum(points) == 55
    assert values == [f.flag_value for f in sorted(
        (await db.execute(
            select(Flag).where(Flag.team_id == team.id)
        )).scalars().all(), key=lambda f: f.position)]


async def test_partial_credit_is_summed_per_team(db):
    challenge = await make_challenge(db, "WEB-01")
    team = await make_team(db, "Team_ptc", "petra", invite_code="PTCC-0001")
    user = await _member(db, team)
    await db.commit()

    from ctfx.flags import ladder_for

    values = await ladder_for(db, team.id, challenge.id, "salt")
    ladder = (await db.execute(
        select(Flag).where(Flag.team_id == team.id).order_by(Flag.position)
    )).scalars().all()

    # Solve rungs 1, 2 and 5 only.
    for flag in (ladder[0], ladder[1], ladder[4]):
        db.add(Submission(
            user_id=user.id, flag_id=flag.id, challenge_id=challenge.id,
            attempt_value=flag.flag_value, correct=True,
        ))
    await db.commit()

    solved = await _solved_codes(db, user.id)
    assert solved == {challenge.code}
    rows = await _scoreboard_rows(db)
    row = next(r for r in rows if r[0].id == team.id)
    # 1 + 2 + 5
    assert row[3] == 8


async def test_template_flags_credit_nothing(db):
    """Operator-authored placeholder rows are not a scoring source."""
    challenge = await make_challenge(db, "WEB-01")
    team = await make_team(db, "Team_tpl", "tess", invite_code="TPLS-0001")
    user = await _member(db, team)
    db.add(Flag(challenge_id=challenge.id, flag_value="flag{tpl}", points=0))
    await db.commit()

    flag = (await db.execute(select(Flag))).scalars().one()
    db.add(Submission(
        user_id=user.id, flag_id=flag.id, challenge_id=challenge.id,
        attempt_value="flag{tpl}", correct=True,
    ))
    await db.commit()

    rows = await _scoreboard_rows(db)
    row = next(r for r in rows if r[0].id == team.id)
    assert row[3] == 0


# --------------------------------------------------------------------------
# Wrong attempts
# --------------------------------------------------------------------------


async def test_wrong_attempts_do_not_count_as_solves(db):
    challenge = await make_challenge(db, "WEB-01")
    team = await make_team(db, "Team_wns", "wim", invite_code="WNS-0001")
    user = await _member(db, team)
    db.add(Flag(challenge_id=challenge.id, flag_value="flag{real}"))
    await db.commit()

    db.add(Submission(
        user_id=user.id, flag_id=None, challenge_id=challenge.id,
        attempt_value="flag{guess}", correct=False,
    ))
    await db.commit()

    # Not a solve...
    assert await _solved_codes(db, user.id) == set()
    # ...but the attempt is still reviewable in the player's history.
    history = await _user_history(db, user.id, challenge.id)
    assert len(history) == 1
    assert history[0].correct is False
    assert history[0].flag_id is None


async def _launch_pair(db, code, team):
    from ctfx.orchestrator import launch_instance

    return await launch_instance(code, team.id, db=db)
