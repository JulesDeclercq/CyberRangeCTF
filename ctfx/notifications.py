"""CTFx — F5 notifications: SSE feed + a `notify()` helper.

Design:
  * `notify(message, level)` inserts a row into the `notifications` table
    using its own DB session, so it can be called from request handlers,
    the orchestrator or any background task without threading a session.
  * `GET /events` is a hand-rolled Server-Sent Events stream (no extra
    dependency): on connect the client is handed the current high-water
    mark of notification ids, then the generator polls for new rows every
    second and emits `data: {...}` frames. A `: keep-alive` comment is
    sent every 15 seconds so proxies do not drop idle connections.
  * The stream ends when the browser disconnects (detected via
    `request.is_disconnected()`); cleanup happens in a `finally` block.

Notifications are deliberately *not* marked inactive when delivered: the
row stays the operator's announcement board. The per-connection id cursor
is what makes each client see only the messages posted while it was open.
"""
import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from ctfx.database import SessionLocal
from ctfx.models import Notification, NotificationLevel

router = APIRouter()

# SSE stream parameters. The interval between database polls is short so
# banners appear quickly; the heartbeat keeps proxies from killing the
# connection while nothing happens.
_POLL_INTERVAL_SECONDS = 1.0
_HEARTBEAT_SECONDS = 15.0

_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",  # nginx: do not buffer the event stream
}


async def notify(message: str, level: NotificationLevel | str = NotificationLevel.info) -> None:
    """Post a notification for all connected browsers.

    Uses its own DB session so callers never have to manage one. Errors are
    swallowed on purpose: a lost banner must not break the action that
    triggered it (instance launch, challenge toggle, ...).
    """
    try:
        async with SessionLocal() as session:
            session.add(
                Notification(
                    message=message[:500],
                    level=NotificationLevel(level),
                    active=True,
                )
            )
            await session.commit()
    except Exception:  # pragma: no cover - never fail the caller
        return


async def _event_stream(request: Request):
    """Yield SSE frames for every notification created after connect."""
    # High-water mark: only notifications posted *after* this connection
    # opened are pushed (existing rows are the announcement board).
    async with SessionLocal() as session:
        last_id = (
            await session.execute(
                select(Notification.id).order_by(Notification.id.desc()).limit(1)
            )
        ).scalar_one_or_none() or 0

    last_heartbeat = asyncio.get_event_loop().time()
    try:
        while True:
            if await request.is_disconnected():
                break

            async with SessionLocal() as session:
                rows = (
                    await session.execute(
                        select(Notification)
                        .where(Notification.id > last_id)
                        .order_by(Notification.id)
                    )
                ).scalars().all()

            for row in rows:
                last_id = row.id
                payload = {
                    "id": row.id,
                    "message": row.message,
                    "level": row.level.value,
                }
                yield f"data: {json.dumps(payload)}\n\n"

            now = asyncio.get_event_loop().time()
            if now - last_heartbeat >= _HEARTBEAT_SECONDS:
                last_heartbeat = now
                yield ": keep-alive\n\n"

            await asyncio.sleep(_POLL_INTERVAL_SECONDS)
    except asyncio.CancelledError:  # client gone or server shutting down
        raise
    finally:
        # Nothing stateful to release, but keep the structure explicit.
        pass


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    """SSE endpoint that every open browser tab listens on (base.html)."""
    return StreamingResponse(
        _event_stream(request), media_type="text/event-stream", headers=_HEADERS
    )