"""CTFx challenge catalogue, flag submission and scoreboard (F3).

This module owns three groups of routes:

Admin routes (guard: @require_role("operator"))
    GET    /admin/challenges                     list all challenges
    GET    /admin/challenges/create               create-form
    POST   /admin/challenges/create               validate + insert
    GET    /admin/challenges/{id}/edit            edit-form
    POST   /admin/challenges/{id}/edit            update
    POST   /admin/challenges/{id}/toggle-enabled  enable/disable
    POST   /admin/challenges/{id}/add-flag        add a flag

Player routes (guard: @require_login)
    GET    /challenges                            catalogue, grouped by category
    GET    /challenges/fragment                   same list as an HTML fragment (HTMX filter)
    GET    /challenge/{code}                      detail + submit form + own history
    POST   /challenge/{code}/submit               check flag, log submission (HTMX)

Scoreboard (guard: @require_login)
    GET    /scoreboard                            team rankings (auto-refresh 30s)
    GET    /scoreboard/rows                       ranking rows as fragment (HTMX refresh)

Scoring note: flags carry the points from ``challengecatalogus.md`` — a flag
is worth its position in the ladder (flag 1 = 1 point ... flag 10 = 10
points), so teams earn partial credit and a full clear of one challenge is
worth 55 per team. Each rung scores once per team regardless of how many
members submit it.

Rate limiting: at most 10 flag submissions per minute per user, counted
with a simple DB query over the last 60 seconds (no extra storage).
"""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ctfx.audit import log_audit
from ctfx.auth import require_login, require_role
from ctfx.config import PROJECT_ROOT
from ctfx.database import get_db
from ctfx.models import (
    Challenge,
    Flag,
    Instance,
    InstanceStatus,
    Membership,
    Role,
    Submission,
    Team,
    TeamScope,
    User,
)
from ctfx.notifications import notify
from ctfx.orchestrator import running_codes_for_team

router = APIRouter()
templates = Jinja2Templates(directory=PROJECT_ROOT / "ctfx" / "templates")

# --- rate limit for flag submissions ---------------------------------------
RATE_LIMIT_MAX = 10  # submissions ...
RATE_LIMIT_WINDOW = timedelta(minutes=1)  # ... per user per this window

# Categories in display order; anything else is appended alphabetically.
CATEGORY_ORDER = ["web", "forensics", "crypto", "pwn", "misc"]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


async def _get_challenge_by_code(db: AsyncSession, code: str) -> Challenge | None:
    return (
        await db.execute(select(Challenge).where(Challenge.code == code))
    ).scalar_one_or_none()


async def _user_team_id(db: AsyncSession, user_id: int) -> int | None:
    """The user's first team (users normally sit on exactly one team)."""
    membership = (
        await db.execute(
            select(Membership).where(Membership.user_id == user_id).limit(1)
        )
    ).scalar_one_or_none()
    return membership.team_id if membership is not None else None


async def _solved_codes(db: AsyncSession, user_id: int) -> set[str]:
    """Codes of challenges this user solved (at least one correct flag)."""
    rows = await db.execute(
        select(Challenge.code)
        .join(Submission, Submission.challenge_id == Challenge.id)
        .where(Submission.user_id == user_id, Submission.correct == True)  # noqa: E712
        .distinct()
    )
    return {code for (code,) in rows.all()}


async def _user_history(
    db: AsyncSession, user_id: int, challenge_id: int
) -> list[Submission]:
    """This user's submissions for one challenge, newest first.

    Stored flag values are never exposed — the history shows only the
    timestamp and correct/incorrect.
    """
    rows = await db.execute(
        select(Submission).where(
            Submission.user_id == user_id,
            Submission.challenge_id == challenge_id,
        )
        .order_by(Submission.submitted_at.desc(), Submission.id.desc())
    )
    return list(rows.scalars().all())


def _group_by_category(challenges: list[Challenge]) -> list[tuple[str, list[Challenge]]]:
    """Group challenges by category, known categories first, then A-Z."""
    groups: dict[str, list[Challenge]] = {}
    for c in challenges:
        groups.setdefault(c.category, []).append(c)

    def sort_key(name: str) -> tuple[int, str]:
        # Known categories keep their curated order, unknown ones go last.
        idx = CATEGORY_ORDER.index(name) if name in CATEGORY_ORDER else len(CATEGORY_ORDER)
        return (idx, name)

    return [(name, sorted(groups[name], key=lambda c: c.code))
            for name in sorted(groups, key=sort_key)]


async def _scoreboard_rows(db: AsyncSession):
    """[(team, member_count, solve_count, points), ...] best first, then name.

    Scoring follows ``challengecatalogus.md``: a flag is worth its position in
    the ladder (flag 1 = 1 point ... flag 10 = 10 points), so a team earns
    *partial* credit and a full clear of one challenge is worth 55.

    Each rung of a ladder scores once per team no matter who submits it, and
    only the team's own rows count — another team's flags are not visible to
    this team, so there is nothing to double-count, but filtering keeps that
    true if a template row is ever submitted against.
    """
    teams = (await db.execute(select(Team).order_by(Team.name))).scalars().all()
    if not teams:
        return []

    member_counts = dict(
        (
            await db.execute(
                select(Membership.team_id, func.count(Membership.id)).group_by(
                    Membership.team_id
                )
            )
        ).all()
    )

    # Every correctly-submitted (team, flag) pair, with its position. A pair
    # is deduplicated in Python: several teammates may submit the same flag.
    scored = (
        await db.execute(
            select(Membership.team_id, Flag.id, Flag.position, Flag.points)
            .join(User, User.id == Membership.user_id)
            .join(Submission, Submission.user_id == User.id)
            .join(Flag, Flag.id == Submission.flag_id)
            .where(
                Submission.correct == True,  # noqa: E712
                # A team only scores on its own flags; template rows carry no
                # points (0) and would otherwise credit the whole field.
                Flag.team_id == Membership.team_id,
            )
        )
    ).all()

    seen: set[tuple[int, int]] = set()
    solve_counts: dict[int, int] = {}
    point_totals: dict[int, int] = {}
    per_challenge: dict[tuple[int, int], int] = {}
    for team_id, flag_id, position, points in scored:
        seen.add((team_id, flag_id))
        value = points or (position or 0)
        point_totals[team_id] = point_totals.get(team_id, 0) + value
        key = (team_id, position or 0)
        per_challenge[key] = per_challenge.get(key, 0) + 1
        if per_challenge[key] == 1:
            solve_counts[team_id] = solve_counts.get(team_id, 0) + 1

    rows = [
        (
            team,
            member_counts.get(team.id, 0),
            solve_counts.get(team.id, 0),
            point_totals.get(team.id, 0),
        )
        for team in teams
    ]
    rows.sort(key=lambda row: (-row[3], -row[2], row[0].name))
    return rows


# --------------------------------------------------------------------------
# Admin: challenge list
# --------------------------------------------------------------------------


async def _flag_counts_map(db: AsyncSession) -> dict[int, int]:
    """Flag counts per challenge, limited to the operator's own flags.

    Launching a challenge writes 10 generated rows per team, so counting every
    flag row would report 40 flags for a challenge running for four teams. The
    number an operator cares about is how many flags they authored, i.e. the
    template rows (``team_id IS NULL``).
    """
    rows = await db.execute(
        select(Flag.challenge_id, func.count(Flag.id))
        .where(Flag.team_id.is_(None))
        .group_by(Flag.challenge_id)
    )
    return {challenge_id: count for challenge_id, count in rows.all()}


async def _instance_counts_map(db: AsyncSession) -> dict[int, int]:
    """Container counts per challenge, counted on their own table.

    Joining flags and instances in one query multiplies the rows, so both
    counts are grouped separately and recombined in Python.
    """
    rows = await db.execute(
        select(Instance.challenge_id, func.count(Instance.id)).group_by(
            Instance.challenge_id
        )
    )
    return {challenge_id: count for challenge_id, count in rows.all()}


async def _template_flags(db: AsyncSession, challenge: Challenge):
    """The flags an operator authored for this challenge, oldest first."""
    rows = await db.execute(
        select(Flag)
        .where(Flag.challenge_id == challenge.id, Flag.team_id.is_(None))
        .order_by(Flag.id)
    )
    return rows.scalars().all()


@router.get("/admin/challenges")
@require_role("operator")
async def admin_challenge_list(request: Request, db: AsyncSession = Depends(get_db)):
    """All challenges with flag count and instance count."""
    flag_counts = await _flag_counts_map(db)
    inst_counts = await _instance_counts_map(db)
    rows = (
        await db.execute(select(Challenge).order_by(Challenge.code))
    ).scalars().all()
    return templates.TemplateResponse(
        request,
        "admin/challenge_list.html",
        {
            "user": request.state.user,
            "active": "challenges",
            "rows": [
                (c, flag_counts.get(c.id, 0), inst_counts.get(c.id, 0))
                for c in rows
            ],
            "message": request.query_params.get("msg"),
        },
    )


# --------------------------------------------------------------------------
# Admin: create / edit
# --------------------------------------------------------------------------


def _parse_challenge_form(form) -> tuple[dict, list[str]]:
    """Turn the shared create/edit form into field values + validation errors.

    Checkboxes are only present in the form when checked, so `x is not None`
    is the test for "checked".
    """
    errors: list[str] = []
    code = (form.get("code") or "").strip().upper()
    title = (form.get("title") or "").strip()
    description = (form.get("description") or "").strip()
    category = (form.get("category") or "").strip().lower()
    team_scope = (form.get("team_scope") or "per_team").strip()
    docker_image = (form.get("docker_image") or "").strip()

    if not code or len(code) > 32:
        errors.append("Code: required, max 32 characters (e.g. WEB-01).")
    if not title or len(title) > 200:
        errors.append("Title: required, max 200 characters.")
    if not category or len(category) > 64:
        errors.append("Category: required, max 64 characters.")
    if team_scope not in ("global", "per_team"):
        errors.append("Invalid team scope.")

    values = {
        "code": code,
        "title": title,
        "description": description,
        "category": category,
        "team_scope": TeamScope(team_scope) if team_scope in ("global", "per_team") else TeamScope.per_team,
        "docker_image": docker_image,
        "enabled": form.get("enabled") is not None,
    }
    return values, errors


@router.get("/admin/challenges/create")
@require_role("operator")
async def admin_challenge_create_page(request: Request):
    """Show the empty create-form."""
    return templates.TemplateResponse(
        request,
        "admin/challenge_form.html",
        {
            "user": request.state.user,
            "active": "challenges",
            "challenge": None,  # signals "create" mode in the template
            "form": {},
            "errors": [],
        },
    )


@router.post("/admin/challenges/create")
@require_role("operator")
async def admin_challenge_create(request: Request, db: AsyncSession = Depends(get_db)):
    """Validate and insert a new challenge."""
    form = await request.form()
    values, errors = _parse_challenge_form(form)

    if not errors:
        existing = (
            await db.execute(select(Challenge).where(Challenge.code == values["code"]))
        ).scalar_one_or_none()
        if existing is not None:
            errors.append(f"Code {values['code']} already exists.")

    if errors:
        # Re-show the form with what was typed so nothing gets retyped.
        return templates.TemplateResponse(
            request,
            "admin/challenge_form.html",
            {
                "user": request.state.user,
                "active": "challenges",
                "challenge": None,
                "form": form,
                "errors": errors,
            },
            status_code=400,
        )

    challenge = Challenge(**values)
    db.add(challenge)
    await db.commit()
    return RedirectResponse(
        f"/admin/challenges?msg={challenge.code}+created", status_code=303
    )


@router.get("/admin/challenges/{challenge_id}/edit")
@require_role("operator")
async def admin_challenge_edit_page(request: Request, challenge_id: int, db: AsyncSession = Depends(get_db)):
    """Edit-form prefilled with the challenge + its current flags."""
    challenge = await db.get(Challenge, challenge_id)
    if challenge is None:
        return RedirectResponse("/admin/challenges", status_code=303)
    flags = await _template_flags(db, challenge)
    return templates.TemplateResponse(
        request,
        "admin/challenge_form.html",
        {
            "user": request.state.user,
            "active": "challenges",
            "challenge": challenge,
            "flags": flags,
            "form": {},   # keep template context complete (edit mode)
            "errors": [],
            "message": request.query_params.get("msg"),
        },
    )


@router.post("/admin/challenges/{challenge_id}/edit")
@require_role("operator")
async def admin_challenge_edit(request: Request, challenge_id: int, db: AsyncSession = Depends(get_db)):
    """Update an existing challenge."""
    challenge = await db.get(Challenge, challenge_id)
    if challenge is None:
        return RedirectResponse("/admin/challenges", status_code=303)

    form = await request.form()
    values, errors = _parse_challenge_form(form)

    if not errors and values["code"] != challenge.code:
        existing = (
            await db.execute(select(Challenge).where(Challenge.code == values["code"]))
        ).scalar_one_or_none()
        if existing is not None:
            errors.append(f"Code {values['code']} already exists.")

    if errors:
        flags = await _template_flags(db, challenge)
        return templates.TemplateResponse(
            request,
            "admin/challenge_form.html",
            {
                "user": request.state.user,
                "active": "challenges",
                "challenge": challenge,
                "flags": flags,
                "form": form,
                "errors": errors,
            },
            status_code=400,
        )

    for field, value in values.items():
        setattr(challenge, field, value)
    await db.commit()
    return RedirectResponse(
        f"/admin/challenges/{challenge.id}/edit?msg={challenge.code}+saved",
        status_code=303,
    )


@router.post("/admin/challenges/{challenge_id}/toggle-enabled")
@require_role("operator")
async def admin_challenge_toggle(request: Request, challenge_id: int, db: AsyncSession = Depends(get_db)):
    """Flip the enabled flag — disabled challenges vanish from the catalogue."""
    challenge = await db.get(Challenge, challenge_id)
    if challenge is None:
        return RedirectResponse("/admin/challenges", status_code=303)
    challenge.enabled = not challenge.enabled
    await db.commit()
    # F5: announce the state change to every open browser.
    state = "available" if challenge.enabled else "unavailable"
    await notify(f"{challenge.code} is now {state}")
    return RedirectResponse("/admin/challenges", status_code=303)


@router.post("/admin/challenges/{challenge_id}/add-flag")
@require_role("operator")
async def admin_challenge_add_flag(
    request: Request, challenge_id: int, db: AsyncSession = Depends(get_db)
):
    """Add one flag string to a challenge (case sensitivity is per flag)."""
    challenge = await db.get(Challenge, challenge_id)
    if challenge is None:
        return RedirectResponse("/admin/challenges", status_code=303)

    form = await request.form()
    flag_value = (form.get("flag_value") or "").strip()
    case_sensitive = form.get("case_sensitive") is not None

    if not flag_value or len(flag_value) > 255:
        return RedirectResponse(
            f"/admin/challenges/{challenge.id}/edit?msg=Flag+invalid+(1-255+chars)",
            status_code=303,
        )

    # Template flags are worth 0 points and carry no team, but they still live
    # in the (challenge_id, team_id, position) ladder slot. MariaDB/SQLite treat
    # NULLs in a unique index as distinct, so without an explicit position every
    # flag an operator adds would collide on position 1 — and silently succeed.
    # Give each new flag the next free slot instead.
    existing = (
        await db.execute(
            select(func.coalesce(Flag.position, 0))
            .where(Flag.challenge_id == challenge.id, Flag.team_id.is_(None))
        )
    ).scalars().all()
    next_position = (max(existing) if existing else 0) + 1

    db.add(
        Flag(
            challenge_id=challenge.id,
            team_id=None,
            flag_value=flag_value,
            case_sensitive=case_sensitive,
            position=next_position,
            points=0,  # operator flags are fallbacks, not ladder rungs
        )
    )
    await db.commit()
    return RedirectResponse(
        f"/admin/challenges/{challenge.id}/edit?msg=Flag+added",
        status_code=303,
    )


# --------------------------------------------------------------------------
# Player: challenge catalogue
# --------------------------------------------------------------------------


@router.get("/challenges")
@require_login
async def challenge_catalog(request: Request, db: AsyncSession = Depends(get_db)):
    """All enabled challenges, grouped by category, with the user's solve status."""
    user = request.state.user
    challenges = (
        await db.execute(
            select(Challenge).where(Challenge.enabled == True).order_by(Challenge.code)  # noqa: E712
        )
    ).scalars().all()
    solved = await _solved_codes(db, user.id)
    categories = sorted({c.category for c in challenges})
    team_id = await _user_team_id(db, user.id)

    return templates.TemplateResponse(
        request,
        "challenge_list.html",
        {
            "user": user,
            "active": "challenges",
            "groups": _group_by_category(list(challenges)),
            "solved": solved,
            "categories": categories,
            "selected_category": None,
            # F4: which challenges already run for this user's team, and
            # whether the visitor may launch instances from a card.
            "running": await running_codes_for_team(db, team_id),
            "is_operator": user.role == Role.operator,
        },
    )


@router.get("/challenges/fragment")
@require_login
async def challenge_catalog_fragment(
    request: Request,
    db: AsyncSession = Depends(get_db),
    category: str | None = None,
):
    """Same list as a bare fragment — the HTMX category dropdown swaps this in."""
    user = request.state.user
    stmt = select(Challenge).where(Challenge.enabled == True)  # noqa: E712
    if category:
        stmt = stmt.where(Challenge.category == category.strip().lower())
    challenges = (await db.execute(stmt.order_by(Challenge.code))).scalars().all()
    solved = await _solved_codes(db, user.id)
    categories = sorted({c.category for c in challenges})
    team_id = await _user_team_id(db, user.id)
    return templates.TemplateResponse(
        request,
        "_challenge_groups.html",
        {
            "groups": _group_by_category(list(challenges)),
            "solved": solved,
            "categories": categories,
            "selected_category": category,
            "running": await running_codes_for_team(db, team_id),
            "is_operator": user.role == Role.operator,
        },
    )


# --------------------------------------------------------------------------
# Player: challenge detail + flag submission
# --------------------------------------------------------------------------


@router.get("/challenge/{code}")
@require_login
async def challenge_detail(request: Request, code: str, db: AsyncSession = Depends(get_db)):
    """Full description, flag-submit form and this user's submission history."""
    user = request.state.user
    challenge = await _get_challenge_by_code(db, code)
    if challenge is None or not challenge.enabled:
        return RedirectResponse("/challenges", status_code=303)

    # This user's submissions for this challenge (newest first). Never expose
    # the stored flag values — only correct/incorrect and the timestamp.
    history = await _user_history(db, user.id, challenge.id)

    # F4: this team's instance for this challenge, if any.
    team_id = await _user_team_id(db, user.id)
    instance = None
    if team_id is not None:
        instance = (
            await db.execute(
                select(Instance).where(
                    Instance.challenge_id == challenge.id,
                    Instance.team_id == team_id,
                )
            )
        ).scalar_one_or_none()

    # Keep the badge and the "Open terminal" button driven by the *same* value:
    # the DB column, which `_provision_users` sets. Deriving it here from
    # `status == running` alone would advertise a terminal for an instance whose
    # provisioning failed.
    terminal_available = bool(
        instance is not None
        and instance.status == InstanceStatus.running
        and instance.terminal_available
    )

    return templates.TemplateResponse(
        request,
        "challenge_detail.html",
        {
            "user": user,
            "active": "challenges",
            "challenge": challenge,
            "history": history,
            "instance": instance,
            "terminal_available": terminal_available,
            "is_operator": user.role == Role.operator,
            "solved": code in await _solved_codes(db, user.id),
        },
    )


@router.post("/challenge/{code}/submit")
@require_login
async def challenge_submit(request: Request, code: str, db: AsyncSession = Depends(get_db)):
    """Check a submitted flag and store the attempt.

    Answers with an HTML fragment (feedback + refreshed history) so HTMX can
    swap it inline next to the form.
    """
    user = request.state.user
    challenge = await _get_challenge_by_code(db, code)

    async def fail(message: str):
        """Inline error fragment (HTMX swaps it in place of the form area).

        When the challenge itself is gone there is no form to re-render, so
        a bare message replaces the whole submit area instead.
        """
        if challenge is None:
            safe = message.replace("<", "&lt;").replace(">", "&gt;")
            return HTMLResponse(
                f'<div id="submit-area"><div class="submit-feedback '
                f'feedback-err" role="status">{safe}</div></div>'
            )
        return templates.TemplateResponse(
            request,
            "_submit_result.html",
            {"challenge": challenge, "result": {"ok": False, "message": message},
             "history": await _user_history(db, user.id, challenge.id)},
        )

    if challenge is None or not challenge.enabled:
        return await fail("This challenge does not exist (anymore).")

    form = await request.form()
    flag_value = (form.get("flag_value") or "").strip()
    if not flag_value:
        return await fail("Enter a flag.")

    # --- rate limit: max RATE_LIMIT_MAX submissions per user per minute ----
    # (Simple DB counter over the last window; no extra storage needed.)
    cutoff = datetime.utcnow() - RATE_LIMIT_WINDOW
    recent = (
        await db.execute(
            select(func.count(Submission.id)).where(
                Submission.user_id == user.id,
                Submission.submitted_at >= cutoff,
            )
        )
    ).scalar_one()
    if recent >= RATE_LIMIT_MAX:
        return await fail("Take it easy — max 10 submissions per minute.")

    # --- check against this team's flags, falling back to the template ----
    # Team rows are generated per launch; the template rows (team_id NULL) are
    # the operator's fallback for challenges nobody has launched yet.
    team_id = await _user_team_id(db, user.id)
    flags = (
        await db.execute(
            select(Flag)
            .where(Flag.challenge_id == challenge.id)
            .order_by(Flag.position, Flag.id)
        )
    ).scalars().all()
    if team_id is not None:
        ordered = sorted(
            flags, key=lambda f: 0 if f.team_id == team_id else 1
        )
    else:
        ordered = [f for f in flags if f.team_id is None]

    matched: Flag | None = None
    for flag in ordered:
        if flag.case_sensitive:
            if flag_value == flag.flag_value:
                matched = flag
                break
        elif flag_value.lower() == flag.flag_value.lower():
            matched = flag
            break

    correct = matched is not None
    if not correct and not ordered:
        return await fail("This challenge has no flags yet — contact an operator.")

    db.add(
        Submission(
            user_id=user.id,
            challenge_id=challenge.id,
            flag_id=matched.id if matched is not None else None,
            attempt_value=flag_value[:255],
            correct=correct,
        )
    )
    await db.commit()
    # F5: audit trail — who submitted what, and whether it was right.
    await log_audit(
        user.id,
        "challenge.submit",
        f"challenge:{challenge.id}",
        "correct" if correct else "wrong",
    )

    # Refresh the history table in the same fragment.
    history = await _user_history(db, user.id, challenge.id)

    if correct:
        message = f"✓ Correct! {challenge.code} is solved."
    else:
        message = "✗ Incorrect — try again."

    return templates.TemplateResponse(
        request,
        "_submit_result.html",
        {
            "challenge": challenge,
            "result": {"ok": correct, "message": message},
            "history": history,
        },
    )


# --------------------------------------------------------------------------
# Scoreboard
# --------------------------------------------------------------------------


@router.get("/scoreboard")
@require_login
async def scoreboard(request: Request, db: AsyncSession = Depends(get_db)):
    """Team rankings: rank, team, members, solved challenges.

    The table refreshes itself every 30 seconds via HTMX
    (hx-trigger="every 30s" on the tbody, pointing at /scoreboard/rows).
    """
    rows = await _scoreboard_rows(db)
    return templates.TemplateResponse(
        request,
        "scoreboard.html",
        {"user": request.state.user, "active": "scoreboard", "rows": rows},
    )


@router.get("/scoreboard/rows")
@require_login
async def scoreboard_rows(request: Request, db: AsyncSession = Depends(get_db)):
    """Fresh ranking rows — the auto-refresh target."""
    rows = await _scoreboard_rows(db)
    return templates.TemplateResponse(
        request, "_scoreboard_rows.html", {"rows": rows}
    )
