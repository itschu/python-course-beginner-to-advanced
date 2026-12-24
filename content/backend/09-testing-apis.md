---
title: Testing APIs
summary: Write tests that call your API like a real client, check status codes, bodies, validation and permissions, swap the database and the logged-in user with dependency overrides, prove one client can't see another's data, catch races with concurrent requests, guard the contract with schema checks, build test data with factories, and run it all in CI.
minutes: 70
kind: lesson
---

An API is a promise to its clients: send this, get that. Tests are how you keep the promise while you change the code. FastAPI makes API tests unusually pleasant: you call the app in memory, with no server, exactly as a client would.

You met pytest in [Testing with pytest](/learn/professional-python/testing-with-pytest), and fakes, mocks and injected clocks in [Testing in depth](/learn/professional-python/testing-in-depth). This lesson applies them to web services, then adds the tests that matter most once an API has real users: permissions between clients, concurrent requests, and the contract itself.

## Testing an endpoint

Here's a small bets API and a set of tests for it. Money is an integer number of pence, as everywhere in this course. In the browser we call the test functions ourselves; in a project, pytest finds and runs them (shown later).

```python
import itertools

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

class BetIn(BaseModel):
    match: str = Field(min_length=3)
    pick: str = Field(pattern="^[HDA]$")
    stake_pence: int = Field(gt=0, le=100_000)

def create_app():
    app = FastAPI()
    bets = {}
    next_id = itertools.count(1)          # ids are never reused, even after a delete

    @app.post("/bets", status_code=201)
    async def create_bet(bet: BetIn):
        bet_id = next(next_id)
        bets[bet_id] = {"id": bet_id, **bet.model_dump()}
        return bets[bet_id]

    @app.get("/bets/{bet_id}")
    async def get_bet(bet_id: int):
        if bet_id not in bets:
            raise HTTPException(status_code=404, detail="Bet not found")
        return bets[bet_id]

    return app

def client_for(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

async def test_create_and_fetch():
    async with client_for(create_app()) as client:
        created = await client.post("/bets", json={"match": "Ashford v Bramley", "pick": "H", "stake_pence": 1000})
        assert created.status_code == 201
        bet = created.json()
        assert bet == {"id": 1, "match": "Ashford v Bramley", "pick": "H", "stake_pence": 1000}
        fetched = await client.get(f"/bets/{bet['id']}")
        assert fetched.status_code == 200 and fetched.json() == bet

async def test_validation_errors():
    async with client_for(create_app()) as client:
        for payload, field in [({"match": "Ashford v Bramley", "pick": "X", "stake_pence": 1000}, "pick"),
                               ({"match": "Ashford v Bramley", "pick": "H", "stake_pence": 0}, "stake_pence"),
                               ({"match": "Ashford v Bramley", "pick": "H", "stake_pence": 10.5}, "stake_pence"),
                               ({"match": "A", "pick": "H", "stake_pence": 1000}, "match")]:
            r = await client.post("/bets", json=payload)
            assert r.status_code == 422, payload
            assert r.json()["detail"][0]["loc"] == ["body", field]

async def test_unknown_bet():
    async with client_for(create_app()) as client:
        r = await client.get("/bets/999")
        assert r.status_code == 404 and r.json() == {"detail": "Bet not found"}

for test in [test_create_and_fetch, test_validation_errors, test_unknown_bet]:
    await test()
    print("passed:", test.__name__)
```

Good habits on display:

- **A fresh app per test** (`create_app()`), so tests can't affect each other through shared state.
- Check the **status code and the body**: a 200 with the wrong data is still a bug.
- Test the **unhappy paths** (invalid input, missing resources). That's where most bugs live.
- One behaviour per test, with a name that says what it checks.

## Swapping dependencies

Real endpoints depend on a database, the current user, the clock, external services. FastAPI lets tests replace any dependency with `app.dependency_overrides`:

```python
import httpx
from fastapi import Depends, FastAPI, HTTPException

async def get_current_user():
    raise HTTPException(status_code=401, detail="Not authenticated")    # the real one checks a token

async def get_odds_feed():
    raise RuntimeError("the real feed calls an external service")

app = FastAPI()

@app.get("/me")
async def me(user: dict = Depends(get_current_user)):
    return user

@app.get("/value-bets")
async def value_bets(feed: dict = Depends(get_odds_feed), user: dict = Depends(get_current_user)):
    model = {"H": 0.50, "D": 0.27, "A": 0.23}
    return [{"pick": k, "edge": round(model[k] * feed[k] - 1, 3)} for k in "HDA" if model[k] * feed[k] > 1]

async def fake_user():
    return {"id": 7, "role": "user"}

async def fake_feed():
    return {"H": 2.20, "D": 3.40, "A": 4.00}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    print("no overrides:", (await client.get("/me")).status_code)

    app.dependency_overrides[get_current_user] = fake_user
    app.dependency_overrides[get_odds_feed] = fake_feed
    print("as a fake user:", (await client.get("/me")).json())
    print("value bets with a fake feed:", (await client.get("/value-bets")).json())

    app.dependency_overrides.clear()                     # always clean up after a test
    print("after clearing:", (await client.get("/me")).status_code)
```

This is why it pays to get resources through dependencies rather than creating them inside endpoints: anything provided by a dependency can be replaced in a test. Overriding the user is right for testing *what an endpoint does for a user*; keep a few tests that go through the real authentication too, or a broken login check will pass every test.

## A test database

For database code, give each test a fresh, empty database by overriding the session dependency:

```python
import httpx
from fastapi import Depends, FastAPI
from sqlalchemy import String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool

class Base(DeclarativeBase):
    pass

class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)

production_engine = None          # in the real app: create_engine(os.environ["DATABASE_URL"])

async def get_session():
    with Session(production_engine) as session:
        yield session

app = FastAPI()

@app.post("/teams", status_code=201)
async def add_team(name: str, session: Session = Depends(get_session)):
    session.add(Team(name=name))
    session.commit()
    return {"teams": session.scalars(select(Team.name).order_by(Team.name)).all()}

def use_test_database(app):
    """Point the app at a brand-new in-memory database."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)

    async def test_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = test_session
    return engine

for run in [1, 2]:
    use_test_database(app)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        await client.post("/teams", params={"name": "Lakeside Rangers"})
        r = await client.post("/teams", params={"name": "Fairhaven FC"})
        print(f"test run {run}:", r.status_code, r.json())     # same result each time: no leftovers
    app.dependency_overrides.clear()
```

Each run starts empty, so tests are independent and can run in any order. SQLite in memory is fast, but it isn't PostgreSQL: it ignores some constraints unless told otherwise, has different types and locking, and never reports a serialization failure. Run the same suite against a disposable PostgreSQL database too (in Docker locally, or a service container in CI, as the workflow below does), at least before merging.

## Factories: test data without the noise

Tests need data: a customer, three bookings, an overdue invoice. Writing every field in every test buries the one detail the test is about, and when a new required field is added, a hundred tests break. A **factory** builds a valid object with sensible defaults, and the test overrides only what it cares about:

```python
import itertools
from datetime import date, timedelta

_ids = itertools.count(1)

def make_invoice(**overrides):
    """A valid invoice. Override only the fields your test is about."""
    n = next(_ids)
    invoice = {
        "id": f"INV-{1000 + n}",
        "customer": f"Customer {n}",
        "amount_pence": 12_000,
        "issued": date(2026, 10, 1),
        "due": date(2026, 10, 31),
        "status": "open",
    }
    invoice.update(overrides)
    return invoice

def overdue(invoices, today):
    return [i["id"] for i in invoices if i["status"] == "open" and i["due"] < today]

today = date(2026, 11, 15)
invoices = [
    make_invoice(),                                            # due 31 October, still open: overdue
    make_invoice(status="paid"),                               # paid: never overdue
    make_invoice(due=today),                                   # due today: not yet overdue
    make_invoice(due=today + timedelta(days=10)),
]
print(overdue(invoices, today))
print(invoices[1])
```

Each test now reads as its own specification: "a paid invoice", "an invoice due today". Unique values (ids, names, emails) come from a counter, so two factory objects never clash on a `UNIQUE` constraint. The libraries **factory_boy** (for ORM models) and **polyfactory** (which builds Pydantic models and dataclasses from their type hints) do the same with less typing; for database tests, a factory usually also inserts the row and returns it.

## Permissions: one client can't see another's data

The most damaging API bug isn't a crash; it's showing one customer another customer's data. [Authentication and security](/learn/backend/authentication-and-security) calls this broken object-level authorisation, and it's top of the OWASP API Security list. It's also easy to miss in tests, because a test with one user can't notice. Every endpoint that returns data owned by someone needs a test with **two** users, A and B, that checks B gets nothing of A's: not in lists, not by id, not by guessing.

```python
import itertools

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException

KEYS = {"key-gym": "quayside-gym", "key-cafe": "harbour-lane-cafe"}

async def current_client(x_api_key: str = Header()):
    if x_api_key not in KEYS:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return KEYS[x_api_key]

def create_app(scoped=True):
    app = FastAPI()
    invoices, ids = {}, itertools.count(1)

    @app.post("/invoices", status_code=201)
    async def create(amount_pence: int, owner: str = Depends(current_client)):
        invoice_id = next(ids)
        invoices[invoice_id] = {"id": invoice_id, "owner": owner, "amount_pence": amount_pence}
        return invoices[invoice_id]

    @app.get("/invoices")
    async def list_invoices(owner: str = Depends(current_client)):
        return [i for i in invoices.values() if i["owner"] == owner or not scoped]

    @app.get("/invoices/{invoice_id}")
    async def get_invoice(invoice_id: int, owner: str = Depends(current_client)):
        invoice = invoices.get(invoice_id)
        if invoice is None or (scoped and invoice["owner"] != owner):
            raise HTTPException(status_code=404, detail="Invoice not found")    # 404, so ids don't leak
        return invoice

    return app

async def check_isolation(app):
    gym, cafe = {"X-API-Key": "key-gym"}, {"X-API-Key": "key-cafe"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        mine = (await c.post("/invoices", params={"amount_pence": 240345}, headers=gym)).json()
        await c.post("/invoices", params={"amount_pence": 77365}, headers=cafe)
        assert [i["amount_pence"] for i in (await c.get("/invoices", headers=gym)).json()] == [240345]
        assert (await c.get(f"/invoices/{mine['id']}", headers=cafe)).status_code == 404

await check_isolation(create_app(scoped=True))
print("scoped app: passed")
try:
    await check_isolation(create_app(scoped=False))
except AssertionError:
    print("unscoped app: the isolation test caught the leak")
```

The test passes for the correct app and fails for the leaky one; a test that only ever used one key would pass for both. Returning 404 rather than 403 for someone else's invoice is deliberate: it doesn't confirm that the id exists.

## Concurrency: two requests at once

Tests usually send one request at a time, which is exactly why they miss races. The classic is check-then-insert: the endpoint looks for a duplicate, finds none, and inserts. Two identical requests arriving together both pass the check. In an async app the gap is any `await` between the check and the insert, such as a database call. A **concurrency test** fires the same request many times at once with `asyncio.gather` and checks the invariant afterwards:

```python
import asyncio
import sqlite3

import httpx
from fastapi import FastAPI, HTTPException

def create_app(safe):
    app = FastAPI()
    conn = sqlite3.connect(":memory:")
    conn.execute(f"CREATE TABLE signups (email TEXT {'UNIQUE' if safe else ''}, event TEXT)")

    @app.post("/events/{event}/signups", status_code=201)
    async def sign_up(event: str, email: str):
        if not safe:
            taken = conn.execute("SELECT 1 FROM signups WHERE email = ? AND event = ?", (email, event)).fetchone()
            await asyncio.sleep(0.01)                       # an awaited database call: other requests run here
            if taken:
                raise HTTPException(status_code=409, detail="Already signed up")
            conn.execute("INSERT INTO signups VALUES (?, ?)", (email, event))
            return {"email": email}
        await asyncio.sleep(0.01)
        try:
            with conn:
                conn.execute("INSERT INTO signups VALUES (?, ?)", (email, event))   # the constraint decides
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Already signed up")
        return {"email": email}

    app.state.conn = conn
    return app

async def concurrent_signups(app, n=10):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        responses = await asyncio.gather(*(c.post("/events/charity-10k/signups", params={"email": "sam@example.com"})
                                           for _ in range(n)))
    codes = sorted(r.status_code for r in responses)
    rows = app.state.conn.execute("SELECT COUNT(*) FROM signups").fetchone()[0]
    return codes.count(201), codes.count(409), rows

for safe in [False, True]:
    created, conflicts, rows = await concurrent_signups(create_app(safe))
    print(f"{'unique constraint' if safe else 'check, then insert':18}: {created} created, {conflicts} conflicts, {rows} rows stored")
```

The check-then-insert version accepted every one of the ten requests. With a `UNIQUE` constraint the database decides, and exactly one succeeds. The test's assertion is simply "exactly one 201 and one row", and it fails reliably against the racy version because every request reaches the `await` before any of them inserts. On a real server with several workers and PostgreSQL the interleavings are less predictable, so concurrency tests there run the operation many times, and the fix is always the one from [Schema design and transactions](/learn/backend/schema-design-and-transactions): let a constraint, an atomic statement or a lock make the decision.

## Contract tests: don't break your clients

Your clients' code depends on the shape of your responses: field names, types, which fields are required, status codes. A refactor that renames `stake_pence` to `stake` passes every test you update along with it, and breaks every client you didn't. **Contract tests** protect the shape itself. The simplest kind compares the app's OpenAPI schema (`app.openapi()`, the same document `/docs` is drawn from) with a copy committed to the repository, and fails on breaking changes:

```python
from fastapi import FastAPI
from pydantic import BaseModel, Field

def build(version):
    class BetOut(BaseModel):
        id: int
        match: str
        pick: str
        if version == 1:
            stake_pence: int
        else:
            stake: int                                   # renamed in a "tidy-up"
            currency: str = Field(default="GBP")

    app = FastAPI()

    @app.get("/bets/{bet_id}", response_model=BetOut)
    async def get_bet(bet_id: int):
        ...

    return app

def response_fields(schema, name):
    model = schema["components"]["schemas"][name]
    return {field: spec.get("type") for field, spec in model["properties"].items()}

committed = build(1).openapi()                            # in a project: json.load(open("tests/openapi.json"))
current = build(2).openapi()

old, new = response_fields(committed, "BetOut"), response_fields(current, "BetOut")
removed = sorted(old.keys() - new.keys())
changed = sorted(f for f in old.keys() & new.keys() if old[f] != new[f])
print("fields clients rely on that have gone:", removed)
print("fields whose type changed:", changed)
print("new fields (safe to add):", sorted(new.keys() - old.keys()))
```

Adding a field to a response is safe; removing or renaming one, changing its type, or making a request field required is a breaking change that needs a new API version or a migration period, as [FastAPI fundamentals](/learn/backend/fastapi-fundamentals) discusses. Teams commit the schema, regenerate it in CI, and let a reviewer see the diff; tools such as **oasdiff** classify the differences automatically. Two related tools are worth knowing: **Schemathesis** generates many requests from the OpenAPI schema and checks that responses match it (property-based testing for APIs), and **Pact** runs *consumer-driven* contracts, where each client publishes the requests and responses it relies on and the API's CI checks them all.

## The companion project's test suite

On your machine, tests live in a `tests/` folder and **fixtures** in `conftest.py` provide what each test needs. Here's the heart of the companion project's `backend/tests/conftest.py`. One detail matters before anything else: `app/main.py` builds the app when it's imported, and the app refuses to start without `API_KEY_HASHES` (there's deliberately no default key). So the test configuration sets that variable **before** importing anything from `app`:

```python static
# backend/tests/conftest.py (abridged)
import hashlib
import os

# app.main builds the app when it's imported, and the app refuses to start without API_KEY_HASHES.
# Set it before importing anything from app, and overwrite any value from your shell.
TEST_KEY = "test-key-123"
OTHER_KEY = "other-key-456"
os.environ["API_KEY_HASHES"] = hashlib.sha256(TEST_KEY.encode()).hexdigest()

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.config import Settings, get_settings  # noqa: E402
from app.db import Base, get_session  # noqa: E402
from app.main import create_app  # noqa: E402
from app.security import hash_key  # noqa: E402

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
```

And some of the tests that use those fixtures. Predicting is a `POST`, because it writes a row to the prediction log; a `GET` is refused with 405, so a browser prefetch or a cache can never add rows. Each key sees only its own log:

```python static
# backend/tests/test_api.py (abridged)
import pytest

pytestmark = pytest.mark.anyio
FIXTURE = {"home": "Fairhaven FC", "away": "Lakeside Rangers"}

@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": "dev-key"}])
async def test_predictions_need_a_valid_key(client, headers):
    """No key, a wrong key, and the published development key (not configured here) are all refused."""
    r = await client.post("/predictions", json=FIXTURE, headers=headers)
    assert r.status_code == 401
    assert (await client.get("/predictions/log", headers=headers)).status_code == 401

async def test_get_does_not_predict_or_write(client, auth):
    """Predicting writes to the log, so it's a POST; a GET (which caches and prefetchers repeat) is refused."""
    r = await client.get("/predictions", params=FIXTURE, headers=auth)
    assert r.status_code == 405
    assert (await client.get("/predictions/log", headers=auth)).json() == []

async def test_log_shows_only_the_callers_predictions(client, auth, other_auth):
    await client.post("/predictions", json={"home": "Ashford City", "away": "Bramley Rovers"}, headers=auth)
    await client.post("/predictions", json={"home": "Oakvale Rovers", "away": "Kingsport United"}, headers=other_auth)
    await client.post("/predictions", json=FIXTURE, headers=auth)

    mine = (await client.get("/predictions/log", headers=auth)).json()
    theirs = (await client.get("/predictions/log", headers=other_auth)).json()
    assert [e["home"] for e in mine] == ["Fairhaven FC", "Ashford City"]
    assert [e["home"] for e in theirs] == ["Oakvale Rovers"]
```

`tests/test_config.py` checks the configuration rules themselves: startup fails without `API_KEY_HASHES`, a key pasted where its hash belongs is refused, only the configured CORS origins are allowed, and configuring the published development key logs a warning. Those tests change environment variables with pytest's `monkeypatch` and clear the cached settings around each test, so one test's environment can't leak into the next. Run the suite with:

```bash
cd backend
pip install -r requirements.txt
pytest -q                                          # no .env needed: conftest.py sets API_KEY_HASHES
pytest --cov=app --cov-report=term-missing         # with pytest-cov installed: which lines aren't tested?
```

The project's `pyproject.toml` sets `filterwarnings = ["error"]`, so a deprecation warning fails the build instead of scrolling past. On a real server, FastAPI's synchronous `TestClient` (`from fastapi.testclient import TestClient`) is also popular: `client.get("/health")` with no `await`. It runs the app in a background thread, which is why the browser runner uses `httpx.AsyncClient` instead.

## Continuous integration

Run the tests automatically on every push and pull request. This GitHub Actions workflow tests the companion project twice over: with SQLite as usual, and against a real PostgreSQL in a **service container**, which turns on the test that starts eight workers creating the tables at once:

```yaml
# .github/workflows/backend.yml
name: backend
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: backend
    services:
      postgres:
        image: postgres:17
        env:
          POSTGRES_USER: test
          POSTGRES_PASSWORD: test
          POSTGRES_DB: scratch
        ports: ["5432:5432"]
        options: >-
          --health-cmd "pg_isready -U test"
          --health-interval 5s
          --health-timeout 5s
          --health-retries 10
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: "3.13"
      - run: pip install -r requirements.txt
      - run: pytest -q
        env:
          TEST_POSTGRES_URL: postgresql://test:test@localhost:5432/scratch
```

The `@v7` tags follow the latest 7.x release of each action (checkout 7.0.1 and setup-python 7.1.0 when this was written). A project managed with uv would use `astral-sh/setup-uv@v10.4.2` and `uv sync --locked` instead, as [Project structure and tooling](/learn/professional-python/project-structure-and-tooling) shows; that action has no moving `v10` tag, so it's pinned to an exact release. Make the check required in the repository's branch protection, and nothing merges until it passes.

## Common mistakes

- **Testing with one user only**, so data leaking between clients is invisible.
- **Shared state between tests** (a module-level dict, one database for the whole run), so results depend on order.
- **Overriding authentication everywhere**, so no test ever exercises the real check.
- **Only checking status codes**, not bodies.
- **Never sending two requests at once**, so races reach production first.
- **Updating the tests alongside a breaking change**, so the suite stays green while every client breaks. Guard the schema.
- **Testing only on SQLite** when production runs PostgreSQL.
- **Test data written out in full in every test**, so one new required field breaks a hundred tests. Use factories.

## How it's done at work

A typical FastAPI service has fast tests that call the app in memory with dependency overrides, a slower set that runs against a real PostgreSQL (in CI service containers, or with Testcontainers locally), and a handful of end-to-end checks against a deployed staging environment. Fixtures in `conftest.py` build the app, a fresh database per test (or a transaction rolled back after each one), and authenticated clients for at least two users. Factories (factory_boy, polyfactory) make test data. Coverage is watched but not worshipped; mutation testing ([Testing in depth](/learn/professional-python/testing-in-depth)) shows whether the tests would notice a bug. The OpenAPI schema is committed and diffed, and some teams add Schemathesis runs or Pact contracts with their main consumers. Reviewers look for tests of the unhappy paths, two-user permission tests on every endpoint that returns owned data, concurrency tests for anything with a uniqueness or balance rule, and tests that would actually fail if the feature were broken.

## Practice

:::exercise test-catch Write a test that catches bugs
Write `async def check_bets_api(client)` that uses the given `httpx` client to check a bets API like the one in this lesson. It should `assert` that:

1. `POST /bets` with `{"match": "Ashford v Bramley", "pick": "H", "stake_pence": 1000}` returns **201** and a body with an `"id"`.
2. `GET /bets/<that id>` returns **200** and the same body.
3. `POST /bets` with a `stake_pence` of `-5` returns **422**.
4. `GET /bets/999` returns **404**.

The checks run your function against a correct API (it must pass) and three buggy versions (it must fail on each).

@@starter
async def check_bets_api(client):
    r = await client.post("/bets", json={"match": "Ashford v Bramley", "pick": "H", "stake_pence": 1000})

@@solution
async def check_bets_api(client):
    created = await client.post("/bets", json={"match": "Ashford v Bramley", "pick": "H", "stake_pence": 1000})
    assert created.status_code == 201
    bet = created.json()
    assert "id" in bet
    fetched = await client.get(f"/bets/{bet['id']}")
    assert fetched.status_code == 200 and fetched.json() == bet
    bad = await client.post("/bets", json={"match": "Ashford v Bramley", "pick": "H", "stake_pence": -5})
    assert bad.status_code == 422
    missing = await client.get("/bets/999")
    assert missing.status_code == 404

@@tests
import itertools

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

def build(bug=None):
    class BetIn(BaseModel):
        match: str
        pick: str
        stake_pence: int = Field(gt=0) if bug != "no_validation" else 0

    app = FastAPI()
    bets = {}
    ids = itertools.count(1)

    @app.post("/bets", status_code=200 if bug == "wrong_status" else 201)
    async def create(bet: BetIn):
        bet_id = next(ids)
        bets[bet_id] = {"id": bet_id, **bet.model_dump()}
        return bets[bet_id]

    @app.get("/bets/{bet_id}")
    async def get(bet_id: int):
        if bet_id not in bets:
            if bug == "crash_on_missing":
                raise HTTPException(status_code=500, detail="oops")
            raise HTTPException(status_code=404, detail="Bet not found")
        return bets[bet_id]

    return app

async def run_against(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        await check_bets_api(client)

async def test_passes_on_correct_api():
    """Your test passes against a correct API"""
    await run_against(build())

async def test_catches_bugs():
    """Your test fails against each buggy API"""
    for bug in ["wrong_status", "no_validation", "crash_on_missing"]:
        try:
            await run_against(build(bug))
        except AssertionError:
            continue
        raise AssertionError(f"your test didn't catch the '{bug}' bug")
:::

:::exercise test-override Override the current user
The starter app protects `DELETE /bets/{bet_id}` with `require_admin`, which (like a real one) rejects every request without a valid token. Write `use_fake_admin(app)`, which makes the app treat every request as coming from the admin `{"sub": "1", "role": "admin"}` by setting `app.dependency_overrides`, and `stop_faking(app)`, which removes all overrides.

@@starter
from fastapi import Depends, FastAPI, HTTPException

async def require_admin():
    raise HTTPException(status_code=401, detail="Not authenticated")

app = FastAPI()
BETS = {1: {"id": 1}, 2: {"id": 2}}

@app.delete("/bets/{bet_id}", status_code=204)
async def delete_bet(bet_id: int, admin: dict = Depends(require_admin)):
    BETS.pop(bet_id, None)

def use_fake_admin(app):
    pass

def stop_faking(app):
    pass

@@solution
from fastapi import Depends, FastAPI, HTTPException

async def require_admin():
    raise HTTPException(status_code=401, detail="Not authenticated")

app = FastAPI()
BETS = {1: {"id": 1}, 2: {"id": 2}}

@app.delete("/bets/{bet_id}", status_code=204)
async def delete_bet(bet_id: int, admin: dict = Depends(require_admin)):
    BETS.pop(bet_id, None)

def use_fake_admin(app):
    async def fake_admin():
        return {"sub": "1", "role": "admin"}
    app.dependency_overrides[require_admin] = fake_admin

def stop_faking(app):
    app.dependency_overrides.clear()

@@tests
import httpx

async def delete(bet_id):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        return await client.delete(f"/bets/{bet_id}")

async def test_override_and_reset():
    """Deletes work while faking, and are rejected again afterwards"""
    stop_faking(app)
    assert (await delete(1)).status_code == 401
    use_fake_admin(app)
    assert (await delete(1)).status_code == 204 and 1 not in BETS
    stop_faking(app)
    assert (await delete(2)).status_code == 401 and 2 in BETS
:::

:::exercise test-isolation Prove that clients can't see each other's data
A veterinary clinic's API lets each practice store appointments. Clients authenticate with the `X-API-Key` header; the keys `"key-north"` and `"key-south"` belong to two different practices. Write `async def check_practices_are_isolated(client)` that **asserts** all of these:

1. Each practice can create an appointment with `POST /appointments` and the JSON body `{"pet": ..., "time": ...}` (status **201**, body with an `"id"`).
2. `GET /appointments` for each practice lists **only its own** appointments.
3. `GET /appointments/<id>` with the **other** practice's key returns **404**.
4. `GET /appointments` with no key returns **401**.

Your function runs against a correct API (it must pass) and three leaky versions (it must fail on each).

@@starter
async def check_practices_are_isolated(client):
    north = {"X-API-Key": "key-north"}
    r = await client.post("/appointments", json={"pet": "Biscuit", "time": "09:30"}, headers=north)
    assert r.status_code == 201

@@solution
async def check_practices_are_isolated(client):
    north, south = {"X-API-Key": "key-north"}, {"X-API-Key": "key-south"}
    a = await client.post("/appointments", json={"pet": "Biscuit", "time": "09:30"}, headers=north)
    b = await client.post("/appointments", json={"pet": "Pepper", "time": "10:00"}, headers=south)
    assert a.status_code == 201 and b.status_code == 201
    a_id, b_id = a.json()["id"], b.json()["id"]
    north_list = (await client.get("/appointments", headers=north)).json()
    south_list = (await client.get("/appointments", headers=south)).json()
    assert [x["id"] for x in north_list] == [a_id]
    assert [x["id"] for x in south_list] == [b_id]
    assert (await client.get(f"/appointments/{a_id}", headers=south)).status_code == 404
    assert (await client.get(f"/appointments/{b_id}", headers=north)).status_code == 404
    assert (await client.get("/appointments")).status_code == 401

@@tests
import itertools

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

def build(bug=None):
    keys = {"key-north": "north", "key-south": "south"}
    app = FastAPI()
    store, ids = {}, itertools.count(1)

    class AppointmentIn(BaseModel):
        pet: str
        time: str

    async def practice(x_api_key: str | None = Header(default=None)):
        if x_api_key not in keys:
            if bug == "anonymous_allowed":
                return "north"
            raise HTTPException(status_code=401, detail="Invalid key")
        return keys[x_api_key]

    @app.post("/appointments", status_code=201)
    async def create(body: AppointmentIn, owner: str = Depends(practice)):
        i = next(ids)
        store[i] = {"id": i, "owner": owner, **body.model_dump()}
        return store[i]

    @app.get("/appointments")
    async def list_all(owner: str = Depends(practice)):
        return [a for a in store.values() if a["owner"] == owner or bug == "list_leaks"]

    @app.get("/appointments/{appointment_id}")
    async def get_one(appointment_id: int, owner: str = Depends(practice)):
        a = store.get(appointment_id)
        if a is None or (a["owner"] != owner and bug != "get_by_id_leaks"):
            raise HTTPException(status_code=404, detail="Not found")
        return a

    return app

async def run_against(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        await check_practices_are_isolated(client)

async def test_passes_on_correct_api():
    """Your checks pass against a correct API"""
    await run_against(build())

async def test_catches_leaks():
    """Your checks fail against each leaky API"""
    for bug in ["list_leaks", "get_by_id_leaks", "anonymous_allowed"]:
        try:
            await run_against(build(bug))
        except AssertionError:
            continue
        raise AssertionError(f"your checks didn't catch the '{bug}' bug")

@@hint
You need data from **both** practices before any check can notice a leak. Create one appointment with each key first.

@@hint
Compare the lists of ids exactly (`== [a_id]`), not just "contains my appointment": a leaky list contains yours *and* theirs.
:::

:::exercise breaking-changes Spot breaking changes in a schema
A booking API's response model is described by Pydantic's `Model.model_json_schema()`: a dict with `"properties"` (each field name maps to a dict that may have a `"type"`) and an optional `"required"` list. Write `breaking_changes(old, new)` for a **response** model, returning a sorted list of strings:

- `"removed: <field>"` for each field in `old` that isn't in `new`;
- `"type: <field>"` for each field in both whose `"type"` differs;
- `"optional: <field>"` for each field that was required in `old` but isn't required in `new` (clients that relied on it always being there may now get nothing).

Adding a field, required or not, isn't breaking for a response.

@@starter
def breaking_changes(old, new):
    return sorted(f"removed: {f}" for f in old["properties"] if f not in new["properties"])

@@solution
def breaking_changes(old, new):
    old_props, new_props = old["properties"], new["properties"]
    old_req, new_req = set(old.get("required", [])), set(new.get("required", []))
    problems = [f"removed: {f}" for f in old_props if f not in new_props]
    problems += [f"type: {f}" for f in old_props if f in new_props and old_props[f].get("type") != new_props[f].get("type")]
    problems += [f"optional: {f}" for f in old_req if f in new_props and f not in new_req]
    return sorted(problems)

@@tests
from pydantic import BaseModel

class V1(BaseModel):
    id: int
    customer: str
    total_pence: int
    note: str | None = None

def test_no_changes():
    """The same model has no breaking changes"""
    assert breaking_changes(V1.model_json_schema(), V1.model_json_schema()) == []

def test_additions_are_safe():
    """New fields, required or optional, are not breaking in a response"""
    class V2(V1):
        currency: str
        discount_pence: int = 0
    assert breaking_changes(V1.model_json_schema(), V2.model_json_schema()) == []

def test_rename_and_type_change():
    """A renamed field is a removal; int to str is a type change"""
    class V2(BaseModel):
        id: str
        client: str
        total_pence: int
        note: str | None = None
    assert breaking_changes(V1.model_json_schema(), V2.model_json_schema()) == ["removed: customer", "type: id"]

def test_required_becomes_optional():
    """A field clients always received may now be missing"""
    class V2(BaseModel):
        id: int
        customer: str
        total_pence: int | None = None
        note: str | None = None
    result = breaking_changes(V1.model_json_schema(), V2.model_json_schema())
    assert "optional: total_pence" in result, result

def test_sorted_output():
    """Results are sorted"""
    class V2(BaseModel):
        note: int
    assert breaking_changes(V1.model_json_schema(), V2.model_json_schema()) == [
        "removed: customer", "removed: id", "removed: total_pence", "type: note"]

@@hint
`old.get("required", [])` handles models with no required fields. Collect the three kinds of problem in one list, then sort it.

@@hint
`int | None` appears in the schema without a `"type"` key (it uses `"anyOf"`), so compare `spec.get("type")` rather than `spec["type"]`.
:::

:::quiz test-quiz Check your judgement
? Why create a fresh app (and database) for each test?
- [x] So tests can't affect each other and can run in any order
- [ ] It makes tests run faster
- [ ] FastAPI apps can only handle one request
> Shared state between tests causes failures that depend on test order.

? Every endpoint test overrides `get_current_user` with a fake admin. What can still go wrong in production?
- [ ] Nothing: the endpoints are fully tested
- [x] The real authentication and role checks are never exercised, so a broken check passes every test; keep some tests that go through it, with users of different roles
- [ ] The tests will be too slow
- [ ] Overrides leak into production
> Overrides are for testing what an endpoint does for a user, not whether the right users get in.

? A list endpoint returns the caller's orders. Your only test creates two orders as user A and checks that A sees two. What does it miss?
- [x] Whether user B can see A's orders: the test needs a second user, and should compare exact lists
- [ ] Whether the orders are sorted
- [ ] Nothing important
> With one user, an endpoint that returns *everyone's* orders passes. Broken object-level authorisation is the top API risk.

? "Email already registered" checks pass every test, yet production has duplicate accounts. Which test would have caught it?
- [ ] A test with a longer email address
- [x] Many identical sign-up requests sent at once with `asyncio.gather`, asserting exactly one succeeds and one row exists
- [ ] A test that signs up, then signs up again
> Sequential tests can't see a check-then-insert race. Concurrent requests can, and the fix is a unique constraint.

? A teammate renames a response field from `stake_pence` to `stake` and updates the tests. All green. What should have stopped it?
- [ ] Code coverage
- [x] A contract test comparing the generated OpenAPI schema with the committed one, failing on removed or renamed fields
- [ ] A linter
> The tests changed with the code. Only a check on the published shape notices that clients will break.

? Why does the companion project's `conftest.py` set `API_KEY_HASHES` before importing `app.main`?
- [ ] To make the tests faster
- [x] Importing `app.main` builds the app, which refuses to start without that setting; there's no default key to fall back on
- [ ] pytest requires environment variables to be set first
- [ ] So the tests can use the development key `dev-key`
> Requiring the setting means a deployment can never fall back to a published key. Tests must supply their own.
:::

## What's next

The API is tested. [Serving machine learning models](/learn/backend/serving-ml-models) puts a trained model behind it, and releases new versions of the model safely.
