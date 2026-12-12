from collections.abc import Iterator

import logging

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_settings = get_settings()
_url = _settings.sqlalchemy_url
_kwargs: dict = {"pool_pre_ping": True}
if _url.startswith("sqlite"):
    _kwargs["connect_args"] = {"check_same_thread": False}
else:
    _kwargs["pool_recycle"] = 3600

engine = create_engine(_url, **_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


# Columns added after the first release. create_all() creates missing tables but never
# changes an existing one, so these are added by hand: (table, column, SQL type + default).
_ADDED_COLUMNS = [
    ("parking_layouts", "settings", "JSON NULL"),
    ("parking_sessions", "subscribed", "BOOLEAN NOT NULL DEFAULT 0"),
    ("parking_sessions", "released_manually", "BOOLEAN NOT NULL DEFAULT 0"),
    ("parking_sessions", "missing_scans", "INTEGER NOT NULL DEFAULT 0"),
]


def ensure_schema() -> None:
    Base.metadata.create_all(bind=engine)
    insp = inspect(engine)
    for table, column, ddl in _ADDED_COLUMNS:
        if column not in {c["name"] for c in insp.get_columns(table)}:
            logging.getLogger(__name__).info("Adding column %s.%s", table, column)
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
