"""Database engine, session factory and cross-cutting query rules.

Schema creation is owned by Alembic (see backend/alembic). The application must
never issue DDL at start-up: `create_all` cannot alter existing tables, so a
model change would silently not apply to a deployed database.
"""
from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, declarative_base, with_loader_criteria

from app.core.config import settings

engine = create_async_engine(
    settings.sqlalchemy_database_uri,
    echo=settings.DB_ECHO,
    future=True,
    pool_pre_ping=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=1800,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

Base = declarative_base()


@event.listens_for(Session, "do_orm_execute")
def _apply_soft_delete_filter(execute_state) -> None:
    """Exclude soft-deleted assets from every ORM select by default.

    Opt out with `db.execute(stmt, execution_options={"include_deleted": True})`
    when an endpoint deliberately needs deleted rows (audit, restore).
    """
    if not execute_state.is_select:
        return
    if execute_state.execution_options.get("include_deleted", False):
        return
    from app.models.models import Asset  # local import avoids a circular import

    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(Asset, Asset.deleted_at.is_(None), include_aliases=True)
    )


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield a session; roll back on error so a failed request cannot leak state."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
