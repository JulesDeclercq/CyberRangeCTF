"""CTFx team management (F2).

Everything that decides *who is on which team*, except the registration
form itself (that lives in auth.py next to login/logout):

Player routes (any logged-in user)
    POST /teams/{team_id}/leave                leave your own team

Operator routes (guard: @require_role("operator"))
    GET    /admin/teams                                 list teams + counts
    POST   /admin/teams/create                          create a team by hand
    GET    /admin/teams/{team_id}                       team detail page
    POST   /admin/teams/{team_id}/invite-code/regenerate  new invite code
    POST   /admin/memberships/{membership_id}/delete     remove a member
    GET    /admin/teams/{team_id}/assignment            drag & drop board
    POST   /admin/memberships/move                      move a user (AJAX)

Team-assignment rules (shared by registration and the admin board):
  * a user joins by invite code, OR
  * joins an "open" team (no code needed), OR
  * starts their own team and becomes its captain (MembershipRole.lead).

HTMX/AJAX note: POST routes answer with JSON when the request carries the
`HX-Request: true` header (sent automatically by HTMX) and with a normal
redirect for plain form posts. The drag & drop board relies on the JSON
answers so its JavaScript can update the UI optimistically.
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ctfx.audit import log_audit
from ctfx.auth import generate_invite_code, member_count, require_role, team_is_full
from ctfx.config import PROJECT_ROOT, get_settings
from ctfx.database import get_db
from ctfx.models import Membership, MembershipRole, Role, Team, User

router = APIRouter()
templates = Jinja2Templates(directory=PROJECT_ROOT / "ctfx" / "templates")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _wants_json(request: Request) -> bool:
    """True when the request came from HTMX/fetch (AJAX), not a plain form."""
    return request.headers.get("hx-request") == "true"


async def _team_members(db: AsyncSession, team_id: int):
    """(team, [(membership, user), ...]) for one team; team is None if missing.

    Leads are listed first, then everyone else by join order. (Sorted in
    Python so the result is the same on MariaDB and SQLite.)
    """
    team = await db.get(Team, team_id)
    if team is None:
        return None, []
    rows = list(
        (
            await db.execute(
                select(Membership, User)
                .join(User, User.id == Membership.user_id)
                .where(Membership.team_id == team_id)
                .order_by(Membership.id)
            )
        ).all()
    )
    rows.sort(key=lambda row: 0 if row[0].role == MembershipRole.lead else 1)
    return team, rows


# --------------------------------------------------------------------------
# Player route: leave your own team
# --------------------------------------------------------------------------


@router.post("/teams/{team_id}/leave")
async def leave_team(
    request: Request,
    team_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Remove the logged-in user from one of their teams.

    Captaincy handling: when the lead leaves and other members remain, the
    longest-serving member is promoted. The very last member may NOT leave —
    a team must always keep an owner.
    """
    user = getattr(request.state, "user", None)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    membership = (
        await db.execute(
            select(Membership).where(
                Membership.user_id == user.id, Membership.team_id == team_id
            )
        )
    ).scalar_one_or_none()

    def refuse(message: str, back: str = "/dashboard"):
        """Friendly error for both AJAX and plain form callers."""
        if _wants_json(request):
            return JSONResponse({"ok": False, "error": message}, status_code=400)
        return RedirectResponse(back, status_code=303)

    if membership is None:
        return refuse("You are not a member of this team.")

    remaining = (
        await db.execute(
            select(func.count(Membership.id)).where(
                Membership.team_id == team_id
            )
        )
    ).scalar_one()

    if membership.role == MembershipRole.lead and remaining <= 1:
        return refuse("You are the last member — do not leave as the only one.")

    await db.delete(membership)
    if membership.role == MembershipRole.lead:
        # Promote the longest-serving remaining member to captain.
        new_lead = (
            await db.execute(
                select(Membership)
                .where(
                    Membership.team_id == team_id,
                    Membership.id != membership.id,
                )
                .order_by(Membership.id)
                .limit(1)
            )
        ).scalar_one()
        new_lead.role = MembershipRole.lead
    await db.commit()
    # F5: audit trail for leaving a team.
    await log_audit(user.id, "team.leave", f"team:{team_id}")

    if _wants_json(request):
        return JSONResponse({"ok": True})
    return RedirectResponse("/dashboard", status_code=303)


# --------------------------------------------------------------------------
# Operator: team list
# --------------------------------------------------------------------------


@router.get("/admin/teams")
@require_role("operator")
async def team_list(
    request: Request,
    db: AsyncSession = Depends(get_db),
    error: str | None = None,  # query-string error, set by the create-form redirect
):
    """All teams with their member counts (the F2 admin landing page)."""
    rows = (
        await db.execute(
            select(Team, func.count(Membership.id))
            .outerjoin(Membership, Membership.team_id == Team.id)
            .group_by(Team.id)
            .order_by(Team.name)
        )
    ).all()
    return templates.TemplateResponse(
        request,
        "team_list.html",
        {
            "user": request.state.user,
            "active": "teams",
            "teams": [(t, count) for t, count in rows],
            "error": error,
        },
    )


# --------------------------------------------------------------------------
# Operator: create a team
# --------------------------------------------------------------------------


@router.post("/admin/teams/create")
@require_role("operator")
async def team_create(
    request: Request,
    db: AsyncSession = Depends(get_db),
    name: str = Form(...),
    is_open: str | None = Form(None),
):
    """Create a team manually.

    * normal team  -> gets a fresh invite code (students join with it)
    * open team    -> no invite code needed (is_open); anyone can join
    """
    name = name.strip()
    errors: list[str] = []
    if not name or len(name) > 128:
        errors.append("Team name: 1-128 characters.")
    elif (
        await db.execute(select(Team).where(Team.name == name))
    ).scalar_one_or_none() is not None:
        errors.append("That team name already exists.")

    if errors:
        # Form posts come back to the list page with a query-string error.
        return RedirectResponse(
            f"/admin/teams?error={quote(errors[0])}", status_code=303
        )

    team = Team(
        name=name,
        # Even open teams get an invite code (the column is unique);
        # joining an open team simply does not require one.
        invite_code=generate_invite_code(),
        is_open=is_open is not None,
    )
    db.add(team)
    await db.commit()
    # F5: audit trail for manually created teams.
    await log_audit(
        request.state.user.id, "team.create", f"team:{team.id}", team.name
    )
    return RedirectResponse(f"/admin/teams/{team.id}", status_code=303)


# --------------------------------------------------------------------------
# Operator: team detail
# --------------------------------------------------------------------------


@router.get("/admin/teams/{team_id}")
@require_role("operator")
async def team_detail(request: Request, team_id: int, db: AsyncSession = Depends(get_db)):
    """One team: members list, invite code (with copy button), actions."""
    team, members = await _team_members(db, team_id)
    if team is None:
        return RedirectResponse("/admin/teams", status_code=303)
    return templates.TemplateResponse(
        request,
        "team_detail.html",
        {
            "user": request.state.user,
            "active": "teams",
            "team": team,
            "members": members,
        },
    )


# --------------------------------------------------------------------------
# Operator: invite code actions
# --------------------------------------------------------------------------


@router.post("/admin/teams/{team_id}/invite-code/regenerate")
@require_role("operator")
async def team_regenerate_code(
    request: Request, team_id: int, db: AsyncSession = Depends(get_db)
):
    """Issue a brand-new invite code for one team (old code stops working)."""
    team = await db.get(Team, team_id)
    if team is None:
        return RedirectResponse("/admin/teams", status_code=303)
    team.invite_code = generate_invite_code()
    await db.commit()
    return RedirectResponse(f"/admin/teams/{team.id}", status_code=303)


# --------------------------------------------------------------------------
# Operator: membership actions
# --------------------------------------------------------------------------


@router.post("/admin/memberships/{membership_id}/delete")
@require_role("operator")
async def membership_delete(
    request: Request, membership_id: int, db: AsyncSession = Depends(get_db)
):
    """Remove one user from one team (operator action)."""
    membership = await db.get(Membership, membership_id)
    if membership is None:
        return RedirectResponse("/admin/teams", status_code=303)
    team_id = membership.team_id
    user_id = membership.user_id
    await db.delete(membership)
    await db.commit()
    # F5: audit trail — an operator removed a member from a team.
    await log_audit(
        request.state.user.id, "team.remove", f"team:{team_id}", f"user:{user_id}"
    )
    if _wants_json(request):
        return JSONResponse({"ok": True})
    return RedirectResponse(f"/admin/teams/{team_id}", status_code=303)


@router.post("/admin/memberships/move")
async def membership_move(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user_id: int = Form(...),
    team_id: str = Form(""),  # "" or "0" = move back to "available" (no team)
):
    """Move a user to another team — the drag & drop endpoint (AJAX).

    Always answers JSON so team_assignment.html can update optimistically
    and roll back when something goes wrong.

    Access: an operator may move anyone; a normal user may only move
    themselves (self-join later in F3).

    Rules:
      * the user must exist; a numeric team_id must exist too
      * team_id "" / "0" moves the user back to the "available" column
        (all memberships removed)
      * moving to a team removes any membership elsewhere first
        (one team per user keeps F3 scoring sane)
    """

    def fail(message: str, status: int = 400):
        return JSONResponse({"ok": False, "error": message}, status_code=status)

    # --- who may do this? ---------------------------------------------------
    caller = getattr(request.state, "user", None)
    if caller is None:
        return fail("Not logged in.", 403)
    if caller.role != Role.operator and caller.id != user_id:
        return fail("Only an operator can move other users.", 403)

    if await db.get(User, user_id) is None:
        return fail("User not found.", 404)

    target = (team_id or "").strip()

    # Drop-to-"available": remove the user from every team.
    if target in ("", "0"):
        old = (
            await db.execute(
                select(Membership).where(Membership.user_id == user_id)
            )
        ).scalars().all()
        for m in old:
            await db.delete(m)
        await db.commit()
        # F5: audit trail for moving a user back to "no team".
        await log_audit(caller.id, "team.leave", f"user:{user_id}", "to available")
        return JSONResponse({"ok": True, "user_id": user_id, "team_id": None})

    if not target.isdigit():
        return fail("Invalid team id.")
    team = await db.get(Team, int(target))
    if team is None:
        return fail("Team not found.", 404)

    # Self-join rules for non-operators: open teams only.
    if caller.role != Role.operator and not team.is_open:
        return fail("This team is not open — use an invite code.", 403)

    existing = (
        await db.execute(
            select(Membership).where(
                Membership.user_id == user_id, Membership.team_id == team.id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        # Already a member — idempotent success so the UI does not revert.
        return JSONResponse({"ok": True, "user_id": user_id, "team_id": team.id})

    # The cap applies to a player choosing a team, not to an operator
    # reshuffling a class that grew past the limit mid-event.
    if caller.role != Role.operator and team_is_full(
        await member_count(db, team.id)
    ):
        return fail(
            f"{team.name} is full ({get_settings().team_max_members} players max).",
            409,
        )

    # Remove any membership the user has elsewhere, then join the new team.
    old = (
        await db.execute(
            select(Membership).where(Membership.user_id == user_id)
        )
    ).scalars().all()
    for m in old:
        await db.delete(m)

    db.add(Membership(user_id=user_id, team_id=team.id, role=MembershipRole.member))
    await db.commit()
    # F5: audit trail for joins/moves (drag & drop board or self-join).
    await log_audit(caller.id, "team.join", f"team:{team.id}", f"user:{user_id}")
    return JSONResponse({"ok": True, "user_id": user_id, "team_id": team.id})


# --------------------------------------------------------------------------
# Operator: drag & drop assignment board
# --------------------------------------------------------------------------


@router.get("/admin/teams/{team_id}/assignment")
@require_role("operator")
async def team_assignment(
    request: Request, team_id: int, db: AsyncSession = Depends(get_db)
):
    """Two columns: users WITHOUT a team (left) and the selected team's
    members (right). SortingJS drag & drop posts moves to /admin/memberships/move.
    """
    team = await db.get(Team, team_id)
    if team is None:
        return RedirectResponse("/admin/teams", status_code=303)

    # Users that already sit on ANY team are not "available".
    taken = select(Membership.user_id).distinct()
    available = (
        await db.execute(
            select(User).where(User.id.notin_(taken)).order_by(User.username)
        )
    ).scalars().all()
    _, members = await _team_members(db, team_id)
    other_teams = (
        await db.execute(select(Team).order_by(Team.name))
    ).scalars().all()

    return templates.TemplateResponse(
        request,
        "team_assignment.html",
        {
            "user": request.state.user,
            "active": "teams",
            "team": team,
            "available": available,
            "members": members,  # [(membership, user), ...] — lead first
            "other_teams": other_teams,
        },
    )