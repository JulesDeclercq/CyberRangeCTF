"""CTFx — F5 admin panel: dashboard, user management, emergency stop.

Routes (all operator-only):

    GET  /admin                      dashboard: live counts + danger zone
    GET  /admin/users                user list with role + remove actions
    POST /admin/users/{id}/role      promote to operator / demote to player
    POST /admin/users/{id}/delete    remove a user (and their memberships)
    POST /admin/emergency-stop       stop and remove EVERY running container

The top navigation for operators lives in `base.html` (role-conditional);
admin pages no longer render their own tab bar.

Emergency stop is the panic button: it force-removes every container whose
name starts with `cyberrange-`, marks all `running` instance rows stopped,
writes an audit entry attributed to the acting operator and pushes an SSE
notification to every open browser.
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ctfx.audit import log_audit
from ctfx.auth import require_role
from ctfx.config import PROJECT_ROOT
from ctfx.database import get_db
from ctfx.models import (
    Challenge,
    Instance,
    InstanceStatus,
    Membership,
    Role,
    Team,
    User,
)
from ctfx.notifications import notify
from ctfx.orchestrator import CONTAINER_PREFIX, _now
from ctfx import orchestrator

router = APIRouter()
templates = Jinja2Templates(directory=PROJECT_ROOT / "ctfx" / "templates")


@router.get("/admin")
@require_role("operator")
async def admin_dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    """Operator landing page: live counts for every admin section."""
    user_count = (await db.execute(select(func.count(User.id)))).scalar_one()
    team_count = (await db.execute(select(func.count(Team.id)))).scalar_one()
    challenge_count = (
        await db.execute(select(func.count(Challenge.id)))
    ).scalar_one()
    running_count = (
        await db.execute(
            select(func.count(Instance.id)).where(
                Instance.status == InstanceStatus.running
            )
        )
    ).scalar_one()

    return templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        {
            "user": request.state.user,
            "active": "dashboard",
            "user_count": user_count,
            "team_count": team_count,
            "challenge_count": challenge_count,
            "running_count": running_count,
        },
    )


@router.get("/admin/users")
@require_role("operator")
async def admin_users(request: Request, db: AsyncSession = Depends(get_db)):
    """Every user with their team and role, plus promote/demote/remove actions.

    Operators come first (`root` operator, then the rest by username),
    followed by the players.
    """
    def operator_rank(u: User) -> int:
        if u.role != Role.operator:
            return (2, u.username)
        if u.username == "operator":
            return (0, "")
        return (1, u.username)

    rows = (
        await db.execute(
            select(User, Team)
            .outerjoin(Membership, Membership.user_id == User.id)
            .outerjoin(Team, Team.id == Membership.team_id)
        )
    ).all()
    rows.sort(key=lambda row: operator_rank(row[0]))
    return templates.TemplateResponse(
        request,
        "admin/users.html",
        {
            "user": request.state.user,
            "active": "users",
            "rows": rows,
            "message": request.query_params.get("msg"),
            "error": request.query_params.get("err"),
        },
    )


@router.post("/admin/users/{user_id}/role")
@require_role("operator")
async def admin_user_role(
    request: Request, user_id: int, db: AsyncSession = Depends(get_db)
):
    """Toggle a user between player and operator (F5 spec: promote button)."""
    target = await db.get(User, user_id)
    if target is None:
        return RedirectResponse("/admin/users?err=User+not+found", status_code=303)
    if target.id == request.state.user.id:
        # Demoting yourself would lock the first operator out of the panel.
        return RedirectResponse(
            "/admin/users?err=You+cannot+change+your+own+role", status_code=303
        )

    new_role = Role.player if target.role == Role.operator else Role.operator
    target.role = new_role
    await db.commit()
    await log_audit(
        request.state.user.id,
        "user.role",
        f"user:{target.id}",
        f"role={new_role.value}",
    )
    verb = "promoted" if new_role == Role.operator else "demoted"
    return RedirectResponse(
        f"/admin/users?msg={target.username}+{verb}", status_code=303
    )


@router.post("/admin/users/{user_id}/delete")
@require_role("operator")
async def admin_user_delete(
    request: Request, user_id: int, db: AsyncSession = Depends(get_db)
):
    """Remove a user completely: memberships first, then the user row.

    Self-deletion and deletion of the root `operator` account are refused,
    so the panel can never lock itself out.
    """
    target = await db.get(User, user_id)
    if target is None:
        return RedirectResponse("/admin/users?err=User+not+found", status_code=303)
    if target.id == request.state.user.id:
        return RedirectResponse(
            "/admin/users?err=You+cannot+remove+yourself", status_code=303
        )
    if target.username == "operator":
        return RedirectResponse(
            "/admin/users?err=The+root+operator+account+cannot+be+removed",
            status_code=303,
        )

    await db.execute(Membership.__table__.delete().where(Membership.user_id == target.id))
    await db.delete(target)
    await db.commit()
    await log_audit(
        request.state.user.id,
        "user.delete",
        f"user:{target.id}",
        f"username={target.username}",
    )
    return RedirectResponse(
        f"/admin/users?msg=Removed+{target.username}", status_code=303
    )


@router.post("/admin/emergency-stop")
@require_role("operator")
async def admin_emergency_stop(
    request: Request, db: AsyncSession = Depends(get_db)
):
    """Panic button: remove every running challenge container, everywhere.
    
    Only removes challenge containers (pattern: `cyberrange-<code>-team<NN>`).
    Infrastructure containers like MariaDB are never touched.
    """
    import re
    
    # 1. Docker: list running containers and force-remove the challenge ones.
    code, out, err = await orchestrator.run_docker("ps", "--format", "{{.Names}}")
    stopped_names: list[str] = []
    docker_error: str | None = None
    
    # Challenge containers follow pattern: cyberrange-<code>-team<NN>
    challenge_pattern = re.compile(rf"^{re.escape(CONTAINER_PREFIX)}-.+-team\d+$")
    
    if code == 0:
        for name in (line.strip() for line in out.splitlines()):
            if not challenge_pattern.match(name):
                continue  # skip infrastructure (MariaDB) and other containers
            code, _out, rerr = await orchestrator.run_docker("rm", "-f", name)
            if code != 0 and "no such" not in rerr.lower():
                docker_error = rerr.strip()
            else:
                stopped_names.append(name)
    else:
        docker_error = err.strip() or "docker ps failed"

    # 2. Database: no instance row may claim "running" anymore.
    running = (
        await db.execute(
            select(Instance).where(Instance.status == InstanceStatus.running)
        )
    ).scalars().all()
    for instance in running:
        instance.status = InstanceStatus.stopped
        instance.stopped_at = _now()
        instance.terminal_available = False
    await db.commit()

    # 3. Trail + broadcast.
    actor = request.state.user
    await log_audit(
        actor.id,
        "EMERGENCY STOP by operator",
        "containers:all",
        f"stopped={len(stopped_names)}",
    )
    await notify("All instances stopped by operator")

    summary = f"{len(stopped_names)} container(s) stopped."
    if docker_error:
        return RedirectResponse(
            f"/admin?err={summary}+Docker+error:+{docker_error}", status_code=303
        )
    return RedirectResponse(f"/admin?msg={summary}", status_code=303)