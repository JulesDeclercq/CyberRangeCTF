"""Database engine and sessions (SQLAlchemy 2, async + aiomysql/MariaDB).

The app opens a fresh session per request via `get_db()` (a FastAPI
dependency). Alembic owns schema changes — see migrations/.
"""
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from ctfx.config import get_settings


class Base(DeclarativeBase):
    """Declarative base class for all models in models.py."""


_settings = get_settings()

# One engine for the whole app (connection pooling is built in).
engine = create_async_engine(_settings.database_url, echo=False)

# Session factory: every DB access creates a session from this factory.
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency that yields one database session per request."""
    async with SessionLocal() as session:
        yield session
