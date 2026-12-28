"""CTFx — F5 audit logging + the read-only admin audit page.

`log_audit()` mirrors `notifications.notify()`: it opens its own DB session
so any module can record an action without threading a session through.
`user_id=None` marks a system action (background poller, startup job).

The admin page at `/admin/audit` is operator-only and paginated 50 rows per
page, newest first.
"""
from fastapi import APIRouter, Depends, Query, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ctfx.auth import require_role
from ctfx.config import PROJECT_ROOT
from ctfx.database import SessionLocal, get_db
from ctfx.models import AuditLog, User

router = APIRouter()
templates = Jinja2Templates(directory=PROJECT_ROOT / "ctfx" / "templates")

PAGE_SIZE = 50


async def log_audit(
    user_id: int | None,
    action: str,
    target: str = "",
    detail: str = "",
) -> None:
    """Record one audit entry in its own DB session.

    Failures are swallowed: the audit trail is best-effort and must never
    break the user action that triggered it.
    """
    try:
        async with SessionLocal() as session:
            session.add(
                AuditLog(
                    user_id=user_id,
                    action=action[:64],
                    target=target[:255],
                    detail=detail,
                )
            )
            await session.commit()
    except Exception:  # pragma: no cover - never fail the caller
        return


@router.get("/admin/audit")
@require_role("operator")
async def audit_page(
    request: Request,
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
):
    """Paginated audit log, newest first (F5 spec: 50 rows per page)."""
    total = (
        await db.execute(select(func.count(AuditLog.id)))
    ).scalar_one()

    rows = (
        await db.execute(
            select(AuditLog, User)
            .outerjoin(User, User.id == AuditLog.user_id)
            .order_by(AuditLog.id.desc())
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        )
    ).all()

    return templates.TemplateResponse(
        request,
        "admin/audit.html",
        {
            "user": request.state.user,
            "active": "audit",
            "rows": rows,
            "page": page,
            "total": total,
            "page_count": max(1, -(-total // PAGE_SIZE)),  # ceil division
        },
    )