"""CTFx — FastAPI application entry point (F5).

Run locally (from the CyberRangeCTF directory, after .env is configured):

    uvicorn ctfx.app:app --reload

Routes in this scaffold:
    /            redirect: dashboard when logged in, /login otherwise
    /register    registration + team assignment (invite code / open team / new team)
    /login       login form (verifies credentials, sets the session cookie)
    /logout      clears the session cookie
    /dashboard   overview: your team, your solve progress, latest challenges
    /scoreboard  team rankings                    (challenges.py, F3)
    /challenges  challenge catalogue              (challenges.py, F3)
    /challenge/<code>  detail + flag submission  (challenges.py, F3)
    /challenge/<code>/instance  start/refresh your team's instance (orchestrator.py, F4)
    /terminal/<instance_id>  webterminal page (xterm.js)          (terminal.py, F5)
    /ws/terminal/<instance_id>  terminal WebSocket bridge         (terminal.py, F5)
    /events      SSE notification stream                           (notifications.py, F5)
    /admin       operator dashboard: stats + emergency stop       (admin.py, F5)
    /admin/users  user list + promote/demote                      (admin.py, F5)
    /admin/audit  audit log, paginated                             (audit.py, F5)
    /admin/teams team management: list, create, detail, drag & drop  (F2)
    /admin/challenges  challenge CRUD + flags    (challenges.py, F3)
    /admin/instances  container lifecycle: launch/stop/check  (orchestrator.py, F4)
    /healthz     liveness probe for Docker (F4)
"""
import asyncio
from contextlib import asynccontextmanager

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ctfx.admin import router as admin_router
from ctfx.audit import router as audit_router
from ctfx.auth import router as auth_router, session_middleware
from ctfx.challenges import router as challenges_router
from ctfx.config import PROJECT_ROOT, get_settings
from ctfx.database import get_db
from ctfx.models import (
    Challenge,
    Flag,
    Membership,
    Submission,
    Team,
    User,
)
from ctfx.notifications import router as notifications_router
from ctfx.orchestrator import (
    poll_instance_status,
    router as orchestrator_router,
    running_codes_for_team,
)
from ctfx.teams import router as teams_router
from ctfx.terminal import router as terminal_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start/stop the background instance poller with the app.

    The poller reconciles the `instances` table with what Docker actually
    reports, so a container that crashed or was stopped by hand no longer
    shows a green "running" badge. One task for the whole process; cancelled
    cleanly on shutdown so uvicorn does not warn about a pending task.
    """
    task = asyncio.create_task(poll_instance_status(), name="ctfx-instance-poll")
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="CTFx", docs_url="/docs", lifespan=lifespan)

templates = Jinja2Templates(directory=PROJECT_ROOT / "ctfx" / "templates")
app.mount(
    "/static",
    StaticFiles(directory=PROJECT_ROOT / "ctfx" / "static"),
    name="static",
)

# Every request gets request.state.user (User or None) via this middleware.
app.middleware("http")(session_middleware)

# Auth routes: /register, /login, /logout (+ their GET pages).
app.include_router(auth_router)

# Team routes (F2): leave-team + the operator team-management pages.
app.include_router(teams_router)

# Challenge catalogue, flag submission and scoreboard (F3).
app.include_router(challenges_router)

# Container lifecycle: launch/stop/check instances (F4).
app.include_router(orchestrator_router)

# F5: admin dashboard + user management + emergency stop.
app.include_router(admin_router)

# F5: paginated audit log.
app.include_router(audit_router)

# F5: SSE notification stream consumed by every open browser tab.
app.include_router(notifications_router)

# F5: webterminal page + WebSocket bridge.
app.include_router(terminal_router)

_settings = get_settings()


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------


@app.get("/")
async def index(request: Request):
    """Entry point: send players to the dashboard, guests to login."""
    if getattr(request.state, "user", None) is None:
        return RedirectResponse("/login", status_code=303)
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/dashboard")
async def dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    """Overview: your team, your solve progress, and the challenge catalogue."""
    user = getattr(request.state, "user", None)
    if user is None:
        return RedirectResponse("/login", status_code=303)

    # --- the user's team (if any) with its member count --------------------
    # Grouped count query instead of a loop — no N+1 roundtrips.
    team = None
    member_count = 0
    membership = (
        await db.execute(
            select(Membership).where(Membership.user_id == user.id).limit(1)
        )
    ).scalar_one_or_none()
    if membership is not None:
        team = await db.get(Team, membership.team_id)
        member_count = (
            await db.execute(
                select(func.count(Membership.id)).where(
                    Membership.team_id == membership.team_id
                )
            )
        ).scalar_one()

    # --- challenge counts (real rows, not mock data) ------------------------
    enabled_count = (
        await db.execute(
            select(func.count(Challenge.id)).where(Challenge.enabled == True)  # noqa: E712
        )
    ).scalar_one()

    # Challenges this user solved (own progress). Counted on the submission's
    # own challenge_id so a solved flag belonging to a stale ladder still
    # registers.
    own_solved = (
        await db.execute(
            select(func.count(func.distinct(Submission.challenge_id)))
            .where(Submission.user_id == user.id, Submission.correct == True)  # noqa: E712
        )
    ).scalar_one()

    # Team progress: distinct challenges solved by any member of the team.
    team_solved = 0
    if membership is not None:
        team_solved = (
            await db.execute(
                select(func.count(func.distinct(Submission.challenge_id)))
                .select_from(Submission)
                .join(User, User.id == Submission.user_id)
                .join(Membership, Membership.user_id == User.id)
                .where(
                    Membership.team_id == membership.team_id,
                    Submission.correct == True,  # noqa: E712
                )
            )
        ).scalar_one()

    # A handful of enabled challenges for the "browse" grid (full list on
    # /challenges).
    challenges = (
        await db.execute(
            select(Challenge)
            .where(Challenge.enabled == True)  # noqa: E712
            .order_by(Challenge.code)
            .limit(6)
        )
    ).scalars().all()

    # Which of those already run for this user's team (F4 badge on the cards).
    running = await running_codes_for_team(
        db, membership.team_id if membership is not None else None
    )

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "user": user,
            "challenges": challenges,
            "enabled_count": enabled_count,
            "own_solved": own_solved,
            "team_solved": team_solved,
            "team": team,
            "membership": membership,
            "member_count": member_count,
            "running": running,
            "message": request.query_params.get("msg"),
            "active": "dashboard",
        },
    )


# F5: /admin moved to ctfx/admin.py (dashboard with stats, tabs, emergency
# stop). The old read-only user/team listing is replaced by that page.


@app.get("/healthz")
async def healthz():
    """Simple liveness probe (used by Docker later)."""
    return {"status": "ok"}


# --------------------------------------------------------------------------
# Dev startup (production deploy is F6; use uvicorn behind a reverse proxy)
# --------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(
        "ctfx.app:app",
        host=_settings.host,
        port=_settings.port,
        reload=True,
    )