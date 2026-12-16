"""SQLAlchemy engine, session factory, and SQLite pragma setup."""

from __future__ import annotations

from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy ORM models."""


def _configure_sqlite_pragmas(engine: Engine) -> None:
    if not engine.url.drivername.startswith("sqlite"):
        return

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, _connection_record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.close()


def create_sqlite_engine(database_url: str) -> Engine:
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    engine = create_engine(database_url, connect_args=connect_args, future=True)
    _configure_sqlite_pragmas(engine)
    return engine


settings = get_settings()
engine = create_sqlite_engine(settings.resolved_database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(target_engine: Engine | None = None) -> None:
    """Create all database tables defined on Base.metadata and apply lightweight SQLite column upgrades."""
    import app.models  # noqa: F401

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    if eng.url.drivername.startswith("sqlite"):
        with eng.begin() as conn:
            sess_cols = {
                row[1] for row in conn.execute(text("PRAGMA table_info(conversation_sessions)")).fetchall()
            }
            if "pending_clarification" not in sess_cols:
                conn.execute(text("ALTER TABLE conversation_sessions ADD COLUMN pending_clarification JSON"))

            inter_cols = {
                row[1] for row in conn.execute(text("PRAGMA table_info(interactions)")).fetchall()
            }
            if "idempotency_key" not in inter_cols:
                conn.execute(text("ALTER TABLE interactions ADD COLUMN idempotency_key VARCHAR(128)"))
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS ix_interactions_idempotency_key "
                        "ON interactions (idempotency_key)"
                    )
                )

    from app.services.report_consolidation import consolidate_duplicate_reports

    with sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)() as db:
        consolidate_duplicate_reports(db)
        db.commit()


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a SQLAlchemy Session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
