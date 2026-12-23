import hashlib
import os

# app.main builds the app when it's imported, and the app refuses to start without API_KEY_HASHES.
# Set it before importing anything from app, and overwrite any value from your shell.
TEST_KEY = "test-key-123"
OTHER_KEY = "other-key-456"
os.environ["API_KEY_HASHES"] = hashlib.sha256(TEST_KEY.encode()).hexdigest()

import httpx  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.config import Settings, get_settings  # noqa: E402
from app.db import Base, get_session  # noqa: E402
from app.main import create_app  # noqa: E402
from app.ml import GoalModel  # noqa: E402
from app.security import hash_key  # noqa: E402
from training.train_model import train  # noqa: E402


@pytest.fixture(scope="session")
def goal_model() -> GoalModel:
    """Train once per test run, on the bundled data."""
    matches = pd.read_csv("data/matches.csv", parse_dates=["Date"])
    return GoalModel(train(matches))


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def fresh_settings():
    """For tests that change environment variables: re-read the settings before and after."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def engine():
    """A fresh in-memory database for every test."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
async def client(goal_model, engine):
    app = create_app(model=goal_model, create_tables=False)

    def test_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = test_session
    # Two valid keys, so tests can check that one client can't see another's data
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key_hashes=f"{hash_key(TEST_KEY)},{hash_key(OTHER_KEY)}", max_batch_size=5
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


@pytest.fixture
def auth() -> dict:
    return {"X-API-Key": TEST_KEY}


@pytest.fixture
def other_auth() -> dict:
    return {"X-API-Key": OTHER_KEY}
