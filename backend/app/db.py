"""Database engine, ORM models and the per-request session dependency."""

from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, String, create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import ArgumentError, DatabaseError, NoSuchModuleError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.config import get_settings

# Any constant works: it names the PostgreSQL advisory lock that init_db holds while creating tables.
SCHEMA_LOCK_ID = 8_150_001


class Base(DeclarativeBase):
    pass


class PredictionLog(Base):
    """Every prediction served, so the model can be evaluated against results later."""

    __tablename__ = "prediction_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    home: Mapped[str] = mapped_column(String(60), index=True)
    away: Mapped[str] = mapped_column(String(60), index=True)
    p_home: Mapped[float] = mapped_column(Float)
    p_draw: Mapped[float] = mapped_column(Float)
    p_away: Mapped[float] = mapped_column(Float)
    model_version: Mapped[str] = mapped_column(String(40))
    # Which API key made the prediction (see security.require_api_key); GET /predictions/log filters on it.
    client: Mapped[str] = mapped_column(String(60), index=True)
    extra: Mapped[dict] = mapped_column(JSON, default=dict)


def normalise_database_url(url: str) -> str:
    """Point PostgreSQL URLs at the driver this project installs (psycopg, version 3).

    Hosting platforms hand out URLs that start postgres:// (which SQLAlchemy rejects) or postgresql://
    (which SQLAlchemy reads as "use psycopg2", a different package).
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def make_engine(url: str) -> Engine:
    """An engine for DATABASE_URL, or a RuntimeError that says what's wrong (without printing the password)."""
    try:
        parsed = make_url(normalise_database_url(url))
    except ArgumentError:
        raise RuntimeError(
            "DATABASE_URL isn't a database URL. Expected something like sqlite:///./predictions.db "
            "or postgresql://user:password@host/dbname."
        ) from None
    connect_args = {"check_same_thread": False} if parsed.get_backend_name() == "sqlite" else {}
    try:
        # pre_ping checks a pooled connection before using it: hosted databases close idle ones.
        return create_engine(parsed, connect_args=connect_args, pool_pre_ping=True)
    except (NoSuchModuleError, ImportError):
        raise RuntimeError(
            f"DATABASE_URL asks for '{parsed.drivername}', but that database driver isn't installed. "
            "This project includes drivers for SQLite and PostgreSQL (postgresql://...); for another "
            "database, add its driver to requirements.txt and pyproject.toml."
        ) from None


_engine: Engine | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = make_engine(get_settings().database_url)
    return _engine


def init_db(engine: Engine) -> None:
    """Create any missing tables.

    Every worker process runs this at startup, often at the same moment. create_all checks whether a table
    exists and then creates it, so two workers can both see "missing" and the slower one fails: PostgreSQL
    raises IntegrityError or ProgrammingError, SQLite OperationalError. On PostgreSQL the workers take turns
    behind an advisory lock, and the next one finds the tables already there. On SQLite, the loser tries once
    more. Bigger projects run Alembic migrations once per deploy instead (see the "Query performance and
    migrations" lesson), and create_all disappears.
    """
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": SCHEMA_LOCK_ID})   # released at commit
            Base.metadata.create_all(conn)
        return
    try:
        Base.metadata.create_all(engine)
    except DatabaseError:
        Base.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    """One session per request, always closed afterwards."""
    with Session(get_engine()) as session:
        yield session
