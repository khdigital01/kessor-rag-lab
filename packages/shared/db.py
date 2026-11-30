"""Database engine, sessions and the row-level-security tenant context.

Every transaction opened through `tenant_session` (or a session carrying a TenantContext in
`session.info["tenant"]`) first runs `set_config('app.*', ..., true)`. The settings are
transaction-local, so they never leak between pooled connections. PostgreSQL row-level
security policies read them through app_org_id(), app_user_id(), app_role_ids() and
app_clearance().
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings


@dataclass(frozen=True)
class TenantContext:
    org_id: uuid.UUID
    user_id: uuid.UUID | None = None
    role_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)
    clearance: int = -1  # -1 = no clearance (sees nothing classified)

    def as_settings(self) -> dict[str, str]:
        return {
            "org": str(self.org_id),
            "uid": str(self.user_id) if self.user_id else "",
            "roles": ",".join(str(r) for r in self.role_ids),
            "cl": str(self.clearance),
        }


_SET_CONTEXT = text(
    "SELECT set_config('app.org_id', :org, true), set_config('app.user_id', :uid, true), "
    "set_config('app.role_ids', :roles, true), set_config('app.clearance', :cl, true)"
)


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    return create_engine(
        s.database_url,
        pool_pre_ping=True,
        pool_size=s.db_pool_size,
        max_overflow=s.db_pool_size,
        pool_recycle=1800,
        connect_args={
            "options": f"-c statement_timeout={s.db_statement_timeout_ms} -c timezone=UTC",
            "application_name": s.service_name,
        },
    )


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    factory = sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=True)

    @event.listens_for(factory, "after_begin")
    def _apply_tenant(session: Session, transaction, connection) -> None:  # noqa: ANN001
        ctx: TenantContext | None = session.info.get("tenant")
        if ctx is not None:
            connection.execute(_SET_CONTEXT, ctx.as_settings())

    @event.listens_for(factory, "after_commit")
    def _run_post_commit(session: Session) -> None:
        hooks = session.info.pop("post_commit", [])
        for hook in hooks:
            hook()

    @event.listens_for(factory, "after_rollback")
    def _drop_post_commit(session: Session) -> None:
        session.info.pop("post_commit", None)

    return factory


def new_session(ctx: TenantContext | None = None) -> Session:
    session = get_sessionmaker()()
    if ctx is not None:
        session.info["tenant"] = ctx
    return session


@contextmanager
def tenant_session(ctx: TenantContext) -> Iterator[Session]:
    """Session bound to a tenant; commits on success, rolls back on error."""
    session = new_session(ctx)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def plain_session() -> Iterator[Session]:
    """Session without tenant context (identity bootstrap, health checks)."""
    session = new_session(None)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def set_local(session: Session, name: str, value: str) -> None:
    """Transaction-local planner/extension setting (e.g. hnsw.ef_search)."""
    session.execute(text("SELECT set_config(:n, :v, true)"), {"n": name, "v": value})


def after_commit(session: Session, fn) -> None:  # noqa: ANN001
    """Run `fn` only after the current transaction commits (e.g. enqueue a task for a new job)."""
    session.info.setdefault("post_commit", []).append(fn)
