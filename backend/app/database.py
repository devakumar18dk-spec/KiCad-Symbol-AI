"""SQLAlchemy engine, session factory, and the FastAPI dependency used by
routers to get a request-scoped DB session."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

settings = get_settings()

# check_same_thread=False is required for SQLite when FastAPI serves a
# single request across the threadpool; SQLAlchemy's session-per-request
# pattern below keeps usage safe despite that.
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from app.models import db_models  # noqa: F401  (ensure models are registered)

    Base.metadata.create_all(bind=engine)
    _add_missing_columns()


# Columns added after the first release. create_all() never alters an existing table, so a
# database made by an older version would crash on the new column; add it in place instead.
_ADDED_COLUMNS = {"projects": {"tags_json": "JSON", "package_json": "JSON", "ai_original_json": "JSON",
                                "owner_id": "VARCHAR(32)", "team_id": "VARCHAR(32)", "review_state": "VARCHAR(16) DEFAULT 'draft'",
                                "approved_hash": "VARCHAR(64)", "review_note": "TEXT", "submitted_by": "VARCHAR(32)"}}


def _add_missing_columns() -> None:
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, columns in _ADDED_COLUMNS.items():
            if not inspector.has_table(table):
                continue
            have = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in have:
                    conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {ddl}'))


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
