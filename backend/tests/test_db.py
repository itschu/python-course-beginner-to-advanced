import os
import threading
import uuid

import pytest
from sqlalchemy import create_engine, inspect, text

from app.db import init_db, make_engine, normalise_database_url


@pytest.mark.parametrize("url, expected", [
    ("postgres://u:p@db.example.com:5432/app", "postgresql+psycopg://u:p@db.example.com:5432/app"),
    ("postgresql://u:p@db.example.com/app?sslmode=require", "postgresql+psycopg://u:p@db.example.com/app?sslmode=require"),
    ("postgresql+psycopg://u:p@h/app", "postgresql+psycopg://u:p@h/app"),
    ("sqlite:///./predictions.db", "sqlite:///./predictions.db"),
])
def test_postgres_urls_use_the_installed_driver(url, expected):
    assert normalise_database_url(url) == expected


def test_postgres_engine_can_be_built():
    """Building an engine imports the driver but doesn't connect, so no server is needed."""
    engine = make_engine("postgres://u:p@localhost:5432/app")
    assert engine.dialect.name == "postgresql" and engine.dialect.driver == "psycopg"


def test_missing_driver_gives_a_clear_error_without_the_password():
    with pytest.raises(RuntimeError, match="driver isn't installed") as caught:
        make_engine("mysql://user:s3cret-pw@db.example.com/app")
    assert "s3cret-pw" not in str(caught.value)


def test_not_a_url():
    with pytest.raises(RuntimeError, match="isn't a database URL"):
        make_engine("predictions.db")


def test_init_db_is_safe_to_repeat(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'p.db'}")
    try:
        init_db(engine)
        init_db(engine)
        assert "prediction_log" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


@pytest.mark.skipif("TEST_POSTGRES_URL" not in os.environ, reason="set TEST_POSTGRES_URL to a disposable PostgreSQL database")
def test_workers_starting_together_on_postgres():
    """Eight 'workers' create the tables at the same moment; none fails.

    Runs in a schema of its own, which it drops afterwards. When init_db only retried after OperationalError,
    this failed with IntegrityError or ProgrammingError in every one of several runs.
    """
    url = normalise_database_url(os.environ["TEST_POSTGRES_URL"])
    schema = f"init_race_{uuid.uuid4().hex[:8]}"
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    errors = []
    barrier = threading.Barrier(8)

    def worker():
        engine = create_engine(url, connect_args={"options": f"-c search_path={schema}"})
        barrier.wait()
        try:
            init_db(engine)
        except Exception as exc:  # collected and reported below
            errors.append(repr(exc))
        finally:
            engine.dispose()

    try:
        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        assert "prediction_log" in inspect(admin).get_table_names(schema=schema)
    finally:
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()
