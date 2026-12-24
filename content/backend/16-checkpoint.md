---
title: "Checkpoint: Python for the Backend"
summary: HTTP, FastAPI, validation, databases and transactions, query performance, security, caching, testing, serving models, background jobs and webhooks, streaming, deployment and observability, in one test.
minutes: 120
kind: checkpoint
---

**Passing standard:** all five exercises pass, and you score at least 9/12 on the first quiz and 9/12 on the second.

:::quiz phase8-final Phase 8 quiz
? A client creates a new bet successfully. Which status code fits best?
- [ ] 200 OK
- [x] 201 Created
- [ ] 204 No Content
> 201 for a newly created resource; 204 for success with no body (such as a delete).

? A prediction endpoint stores every prediction it makes in a log used to evaluate the model. Which method should it use?
- [ ] GET, because it only returns data
- [x] POST, because it changes server state (a new log row)
- [ ] PUT, because it's idempotent
> GETs must be safe: browsers prefetch them, caches replay them and crawlers follow them, and each would add rows to the log.

? An endpoint is declared `async def get_match(match_id: int)`. What does a request to `/matches/seven` get?
- [x] A 422 response, without the function running
- [ ] A 404 response
- [ ] The function runs with `match_id="seven"`
> Path and query parameters are validated against their type hints.

? Why define separate input and output Pydantic models for users?
- [x] So fields like password hashes can never appear in responses
- [ ] Pydantic requires two models per resource
- [ ] It makes requests faster
> The response model controls exactly what leaves the server.

? Which line is safe from SQL injection?
- [ ] `conn.execute(f"SELECT * FROM bets WHERE user = '{name}'")`
- [x] `conn.execute("SELECT * FROM bets WHERE user = ?", (name,))`
- [ ] `conn.execute("SELECT * FROM bets WHERE user = '" + name + "'")`
> Parameters are sent as values, never as SQL.

? What's the right way to store user passwords?
- [x] A slow, salted hash such as bcrypt or Argon2
- [ ] Encrypted with a key kept in the code
- [ ] SHA-256 of the password
> Slow and salted makes stolen hashes very expensive to crack.

? A logged-in user who isn't an admin calls an admin endpoint. The response should be:
- [ ] 401 Unauthorized
- [x] 403 Forbidden
- [ ] 500 Internal Server Error
> 401 means "who are you?"; 403 means "I know who you are, and no".

? Why is it useful to provide the database session through a dependency (`Depends(get_session)`)?
- [x] Each request gets its own session, closed afterwards, and tests can override it with a test database
- [ ] It makes queries run in parallel
- [ ] FastAPI can't open databases any other way
> Dependencies give clean resource management and easy testing.

? Where should an ML model be loaded in a FastAPI service?
- [x] Once, in the lifespan handler at startup
- [ ] Inside each prediction endpoint
- [ ] In the client
> Loading per request would make every prediction slow.

? What does CORS protect against?
- [x] Malicious web pages making a user's browser read your API's responses
- [ ] All unauthorised access to your API
- [ ] SQL injection
> It's enforced by browsers only; protected endpoints still need authentication.

? Why should every prediction response include the model version?
- [x] So predictions can be traced back to the exact model when monitoring or after retraining
- [ ] Clients need it to compute probabilities
- [ ] It's required by OpenAPI
> Essential for comparing versions and debugging.

? Your API runs in a container on a hosting platform with a SQLite file for storage. What's the main risk?
- [x] Data is lost whenever the container is replaced, such as on each deploy
- [ ] SQLite can't handle more than ten rows
- [ ] Containers can't use SQLite
> Use a managed database (or at least a persistent volume) in production.
:::

:::quiz phase8-production Phase 8 quiz: production systems
? Two requests each read a wallet balance of £100 and each pay an £80 invoice from it. Both succeed. Which change fixes it most simply?
- [x] `UPDATE wallets SET balance_pence = balance_pence - 8000 WHERE id = ? AND balance_pence >= 8000`, and check the row count
- [ ] Run the server with one worker
- [ ] Add an index on the wallet id
- [ ] Check the balance twice
> One atomic statement checks and changes the row. Async requests interleave even in one process.

? Money is stored as `REAL` and totals are occasionally a penny out. What's the fix?
- [ ] Round to two places before saving
- [x] Integer pence (or `NUMERIC`), with a currency column
- [ ] Store it as text
> Floats can't represent most decimal amounts exactly.

? A page sends 1 query for 50 orders, then 1 query per order for its lines. What is this, and what fixes it in SQLAlchemy?
- [ ] A slow index; add more indexes
- [x] An N+1; load the lines with `selectinload`, and count queries in a test
- [ ] A deadlock; retry the request
> Fifty round trips are slow on any database; one extra query for all lines is not.

? Page 3,000 of a list using `OFFSET` takes seconds. What's the better design?
- [x] Keyset pagination: a cursor holding the last row's sort key, with an index on it
- [ ] A bigger `LIMIT`
- [ ] Cache every page
> `OFFSET` makes the database walk past every skipped row; a keyset query starts where the last page ended.

? Four workers each run an in-memory rate limiter of 100 requests per minute per key. What does a client get?
- [ ] 100 a minute
- [x] Up to 400 a minute; shared limits need a shared store such as Redis
- [ ] 25 a minute
> Each process counts separately.

? A cached "best-sellers" entry expires and the database spikes to 100% CPU for a few seconds every hour. What helps?
- [ ] A longer TTL alone
- [x] Stopping the stampede: single-flight loading, jittered TTLs, or serving stale while refreshing
- [ ] Removing the cache
> Every request misses at once and goes to the database together.

? A payment provider's webhook sometimes arrives twice, and invoices are credited twice. What's the robust fix?
- [ ] Ask the provider to stop retrying
- [x] Store each event id under a unique constraint, enqueue the work in the same transaction, and make the handler's change conditional
- [ ] Process webhooks only during business hours
> Providers deliver at least once. Deduplicate by event id, and make the effect idempotent too.

? A queue redelivers a job if the worker dies. The job sends an email. What stops a second email after a crash?
- [ ] Acknowledging the job before sending
- [x] An idempotency key derived from the job, passed to the email provider (or a "sent" record checked before sending)
- [ ] A longer lease
> Acknowledging first turns a crash into a lost email. A stable key lets the retry be recognised.

? A customer-facing page shows parcel status updates pushed by the server; the page never sends anything back. What fits best?
- [x] Server-sent events
- [ ] WebSockets
- [ ] Polling every second
> One-way updates over plain HTTP, with reconnection and `Last-Event-ID` built into browsers.

? Chat messages reach only some users in a room when the API runs four workers. Why?
- [ ] WebSockets don't support several workers
- [x] Each worker only knows its own connections; publish through a shared broker such as Redis pub/sub
- [ ] Messages are too long
> Fan-out across processes needs a shared channel.

? Average latency is flat at 120 ms, but users complain. What do you look at?
- [ ] CPU usage
- [x] p95 and p99 per route, from histogram buckets merged across servers
- [ ] The average over a longer window
> Averages hide the slow minority, and percentiles can't be averaged across servers.

? Which alert should wake someone at night?
- [ ] CPU above 80%
- [x] The SLO's error budget burning at more than 14 times the sustainable rate over both the last hour and the last 5 minutes
- [ ] One container restarted
> Page on user-facing symptoms that threaten the SLO, with a long and a short window.
:::

:::exercise cp8-crud A small CRUD API
Create `app` with an in-memory store for **watchlist** items (teams a user wants to follow), using a Pydantic model `WatchIn` with `team` (string, 1–60 characters) and `note` (string, default `""`, at most 200 characters):

- `POST /watchlist` → store the item with an `id` (1, 2, 3, …) and return it with status **201**; respond **409** if that team is already on the list.
- `GET /watchlist` → all items, in the order they were added.
- `DELETE /watchlist/{item_id}` → **204** on success, **404** if there's no such item.

@@starter
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()

@@solution
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

app = FastAPI()
ITEMS: dict[int, dict] = {}
NEXT_ID = {"value": 1}

class WatchIn(BaseModel):
    team: str = Field(min_length=1, max_length=60)
    note: str = Field("", max_length=200)

@app.post("/watchlist", status_code=status.HTTP_201_CREATED)
async def add(item: WatchIn):
    if any(existing["team"] == item.team for existing in ITEMS.values()):
        raise HTTPException(status_code=409, detail="Team already on the watchlist")
    item_id = NEXT_ID["value"]
    NEXT_ID["value"] += 1
    ITEMS[item_id] = {"id": item_id, **item.model_dump()}
    return ITEMS[item_id]

@app.get("/watchlist")
async def list_items():
    return list(ITEMS.values())

@app.delete("/watchlist/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(item_id: int):
    if item_id not in ITEMS:
        raise HTTPException(status_code=404, detail="Not found")
    del ITEMS[item_id]

@@tests
import httpx

def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

async def test_full_flow():
    """Create, list, conflict, delete"""
    async with client() as c:
        r1 = await c.post("/watchlist", json={"team": "Fairhaven FC", "note": "strong at home"})
        r2 = await c.post("/watchlist", json={"team": "Lakeside Rangers"})
        assert r1.status_code == 201 and r1.json() == {"id": 1, "team": "Fairhaven FC", "note": "strong at home"}
        assert r2.json() == {"id": 2, "team": "Lakeside Rangers", "note": ""}
        assert (await c.post("/watchlist", json={"team": "Fairhaven FC"})).status_code == 409
        assert [i["team"] for i in (await c.get("/watchlist")).json()] == ["Fairhaven FC", "Lakeside Rangers"]
        assert (await c.delete("/watchlist/1")).status_code == 204
        assert (await c.delete("/watchlist/1")).status_code == 404
        assert [i["id"] for i in (await c.get("/watchlist")).json()] == [2]

async def test_validation():
    """Empty team names and long notes are rejected"""
    async with client() as c:
        assert (await c.post("/watchlist", json={"team": ""})).status_code == 422
        assert (await c.post("/watchlist", json={"team": "Ashford City", "note": "x" * 201})).status_code == 422
:::

:::exercise cp8-auth Roles with dependencies
The starter has a `current_user` dependency that reads a fake token from the `Authorization: Bearer <token>` header using the `TOKENS` dict, raising **401** for missing or unknown tokens. Write a dependency `require_role(role)` that returns an `async def` dependency which uses `current_user` and raises **403** unless the user's `"role"` equals `role`. Then add `GET /reports` (any logged-in user, returns `{"user": <name>}`) and `POST /models/retrain` (admins only, returns `{"started_by": <name>}`).

@@starter
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

TOKENS = {"t-ada": {"name": "ada", "role": "admin"}, "t-bob": {"name": "bob", "role": "analyst"}}
bearer = HTTPBearer(auto_error=False)
app = FastAPI()

async def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if credentials is None or credentials.credentials not in TOKENS:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return TOKENS[credentials.credentials]

@@solution
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

TOKENS = {"t-ada": {"name": "ada", "role": "admin"}, "t-bob": {"name": "bob", "role": "analyst"}}
bearer = HTTPBearer(auto_error=False)
app = FastAPI()

async def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if credentials is None or credentials.credentials not in TOKENS:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return TOKENS[credentials.credentials]

def require_role(role):
    async def check(user: dict = Depends(current_user)) -> dict:
        if user["role"] != role:
            raise HTTPException(status_code=403, detail=f"Requires role {role}")
        return user
    return check

@app.get("/reports")
async def reports(user: dict = Depends(current_user)):
    return {"user": user["name"]}

@app.post("/models/retrain")
async def retrain(user: dict = Depends(require_role("admin"))):
    return {"started_by": user["name"]}

@@tests
import httpx

async def call(method, path, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        return await c.request(method, path, headers=headers)

async def test_reports():
    """Any logged-in user"""
    assert (await call("GET", "/reports")).status_code == 401
    assert (await call("GET", "/reports", "t-bob")).json() == {"user": "bob"}

async def test_retrain():
    """Admins only: 401 anonymous, 403 analyst, 200 admin"""
    assert (await call("POST", "/models/retrain")).status_code == 401
    assert (await call("POST", "/models/retrain", "t-bob")).status_code == 403
    r = await call("POST", "/models/retrain", "t-ada")
    assert r.status_code == 200 and r.json() == {"started_by": "ada"}
:::

:::exercise cp8-serve A model endpoint with a test database
A tiny "model" is provided: `MODEL.predict(elo_diff)` returns a home-win probability. Write `create_app(engine)` returning an app with `POST /predict`, which accepts `{"elo_diff": <float between -800 and 800>}`, stores a row in the provided `Prediction` table (`elo_diff`, `p_home`), and returns `{"id": <row id>, "p_home": <probability rounded to 4 places>}`. Use an `async def` dependency that yields a `Session(engine)`.

@@starter
import math

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

class Base(DeclarativeBase):
    pass

class Prediction(Base):
    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    elo_diff: Mapped[float]
    p_home: Mapped[float]

class TinyModel:
    def predict(self, elo_diff):
        return 1 / (1 + math.exp(-(0.2 + elo_diff / 400)))

MODEL = TinyModel()

def create_app(engine):
    return FastAPI()

@@solution
import math

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

class Base(DeclarativeBase):
    pass

class Prediction(Base):
    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    elo_diff: Mapped[float]
    p_home: Mapped[float]

class TinyModel:
    def predict(self, elo_diff):
        return 1 / (1 + math.exp(-(0.2 + elo_diff / 400)))

MODEL = TinyModel()

class PredictIn(BaseModel):
    elo_diff: float = Field(ge=-800, le=800)

def create_app(engine):
    app = FastAPI()

    async def get_session():
        with Session(engine) as session:
            yield session

    @app.post("/predict")
    async def predict(body: PredictIn, session: Session = Depends(get_session)):
        p = round(MODEL.predict(body.elo_diff), 4)
        row = Prediction(elo_diff=body.elo_diff, p_home=p)
        session.add(row)
        session.commit()
        session.refresh(row)
        return {"id": row.id, "p_home": p}

    return app

@@tests
import math

import httpx
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

def new_engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine

async def test_predicts_and_stores():
    """Responses and stored rows agree"""
    engine = new_engine()
    app = create_app(engine)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        r1 = await c.post("/predict", json={"elo_diff": 100})
        r2 = await c.post("/predict", json={"elo_diff": -250})
    assert r1.status_code == 200 and r1.json() == {"id": 1, "p_home": round(1 / (1 + math.exp(-0.45)), 4)}
    assert r2.json()["id"] == 2
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(Prediction)) == 2
        assert s.get(Prediction, 2).elo_diff == -250

async def test_validation_and_isolation():
    """Out-of-range input is rejected; each engine is a separate database"""
    app = create_app(new_engine())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.post("/predict", json={"elo_diff": 900})).status_code == 422
        assert (await c.post("/predict", json={"elo_diff": 0})).json()["id"] == 1
:::

:::exercise cp8-webhook A webhook processed once
A gym-membership platform receives `payment.succeeded` webhooks from its card provider. Each request has a raw body (bytes) and a `Webhook-Signature` header of the form `t=<unix seconds>,v1=<hex>`, where the hex is the HMAC-SHA256 of `f"{t}."` plus the body, keyed with `SECRET`. The starter creates the tables `events(event_id TEXT PRIMARY KEY)` and `memberships(member_id TEXT PRIMARY KEY, paid_until TEXT, payments INTEGER)`.

Write `handle(conn, header, body, now)` that returns an HTTP status code:

- **400** if the header is malformed, the signature doesn't match (compare in constant time), or `t` is more than 300 seconds from `now`;
- otherwise parse the JSON body (`{"id": ..., "member": ..., "paid_until": ...}`), and in **one transaction** record the event id and, only if it's new, set the member's `paid_until` and add 1 to `payments`. Return **200** for both new and duplicate events.

@@starter
import hashlib
import hmac
import json
import sqlite3

SECRET = b"whsec_gym_9f2"

def setup():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""CREATE TABLE events (event_id TEXT PRIMARY KEY);
        CREATE TABLE memberships (member_id TEXT PRIMARY KEY, paid_until TEXT, payments INTEGER NOT NULL DEFAULT 0);
        INSERT INTO memberships VALUES ('M-1001', '2026-11-30', 4), ('M-1002', '2026-12-15', 9);""")
    return conn

def handle(conn, header, body, now):
    event = json.loads(body)
    with conn:
        conn.execute("UPDATE memberships SET paid_until = ?, payments = payments + 1 WHERE member_id = ?",
                     (event["paid_until"], event["member"]))
    return 200

@@solution
import hashlib
import hmac
import json
import sqlite3

SECRET = b"whsec_gym_9f2"

def setup():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""CREATE TABLE events (event_id TEXT PRIMARY KEY);
        CREATE TABLE memberships (member_id TEXT PRIMARY KEY, paid_until TEXT, payments INTEGER NOT NULL DEFAULT 0);
        INSERT INTO memberships VALUES ('M-1001', '2026-11-30', 4), ('M-1002', '2026-12-15', 9);""")
    return conn

def handle(conn, header, body, now):
    parts = dict(p.strip().partition("=")[::2] for p in header.split(",") if "=" in p)
    t, sig = parts.get("t", ""), parts.get("v1", "")
    if not t.isdigit() or not sig:
        return 400
    expected = hmac.new(SECRET, f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig) or abs(now - int(t)) > 300:
        return 400
    event = json.loads(body)
    with conn:
        new = conn.execute("INSERT INTO events VALUES (?) ON CONFLICT DO NOTHING RETURNING event_id", (event["id"],)).fetchone()
        if new:
            conn.execute("UPDATE memberships SET paid_until = ?, payments = payments + 1 WHERE member_id = ?",
                         (event["paid_until"], event["member"]))
    return 200

@@tests
import hashlib
import hmac
import json

NOW = 1_798_000_000

def _signed(event, t=NOW):
    body = json.dumps(event).encode()
    return f"t={t},v1=" + hmac.new(SECRET, f"{t}.".encode() + body, hashlib.sha256).hexdigest(), body

def _member(conn, member):
    return conn.execute("SELECT paid_until, payments FROM memberships WHERE member_id = ?", (member,)).fetchone()

def test_applied_once():
    """A delivery and two retries extend the membership once"""
    conn = setup()
    header, body = _signed({"id": "evt_1", "member": "M-1001", "paid_until": "2026-12-31"})
    assert [handle(conn, header, body, NOW + s) for s in (1, 20, 90)] == [200, 200, 200]
    assert _member(conn, "M-1001") == ("2026-12-31", 5)

def test_bad_signatures():
    """Tampered, unsigned, malformed and stale requests are 400 and change nothing"""
    conn = setup()
    header, body = _signed({"id": "evt_2", "member": "M-1002", "paid_until": "2027-01-15"})
    assert handle(conn, header, body.replace(b"2027-01-15", b"2030-01-15"), NOW) == 400
    assert handle(conn, "", body, NOW) == 400
    assert handle(conn, "t=abc,v1=00", body, NOW) == 400
    assert handle(conn, header, body, NOW + 301) == 400
    assert _member(conn, "M-1002") == ("2026-12-15", 9)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0

def test_two_events():
    """Two different events are two payments"""
    conn = setup()
    for i, until in enumerate(["2026-12-31", "2027-01-31"]):
        header, body = _signed({"id": f"evt_{i}", "member": "M-1001", "paid_until": until})
        assert handle(conn, header, body, NOW) == 200
    assert _member(conn, "M-1001") == ("2027-01-31", 6)

def test_constant_time():
    """Uses hmac.compare_digest"""
    assert "compare_digest" in source

@@hint
Verify first and return 400 early. Then, inside `with conn:`, insert the event id with `ON CONFLICT DO NOTHING RETURNING event_id`, and update the membership only if a row came back.
:::

:::exercise cp8-red RED metrics per route
A ticket-booking service writes one record per request: a dict with `"route"` (the route template), `"status"` and `"ms"`. Write `red_report(records, seconds)` returning a dict keyed by route, each value a dict with:

- `"rate"`: requests per second over the period (`count / seconds`), rounded to 2 places;
- `"error_rate"`: the fraction of requests with status 500 or above, rounded to 4 places (4xx are the client's mistakes, not errors of the service);
- `"p95_ms"`: the 95th percentile of `ms`, using the nearest-rank method: sort the durations and take the value at position `ceil(0.95 * n)` (counting from 1).

@@starter
def red_report(records, seconds):
    report = {}
    for r in records:
        report.setdefault(r["route"], {"rate": 0, "error_rate": 0, "p95_ms": 0})
    return report

@@solution
import math

def red_report(records, seconds):
    by_route = {}
    for r in records:
        by_route.setdefault(r["route"], []).append(r)
    report = {}
    for route, rows in by_route.items():
        durations = sorted(r["ms"] for r in rows)
        n = len(rows)
        report[route] = {
            "rate": round(n / seconds, 2),
            "error_rate": round(sum(r["status"] >= 500 for r in rows) / n, 4),
            "p95_ms": durations[math.ceil(0.95 * n) - 1],
        }
    return report

@@tests
def _records():
    rows = [{"route": "/shows/{show_id}", "status": 200, "ms": ms} for ms in range(1, 101)]
    rows += [{"route": "/bookings", "status": s, "ms": 40} for s in [201] * 15 + [409] * 3 + [503] * 2]
    return rows

def test_rates_and_errors():
    """Rate per second, and only 5xx count as errors"""
    report = red_report(_records(), seconds=60)
    assert report["/shows/{show_id}"]["rate"] == 1.67
    assert report["/bookings"]["rate"] == 0.33
    assert report["/bookings"]["error_rate"] == 0.1, "409 is the client's problem; only the two 503s are errors"
    assert report["/shows/{show_id}"]["error_rate"] == 0.0

def test_p95_nearest_rank():
    """The 95th of 100 sorted durations"""
    report = red_report(_records(), seconds=60)
    assert report["/shows/{show_id}"]["p95_ms"] == 95
    assert report["/bookings"]["p95_ms"] == 40

def test_unsorted_input_and_small_samples():
    """Order doesn't matter; with 3 values the p95 is the largest"""
    rows = [{"route": "/x", "status": 200, "ms": ms} for ms in [30, 10, 900]]
    assert red_report(rows, seconds=1)["/x"] == {"rate": 3.0, "error_rate": 0.0, "p95_ms": 900}

def test_not_the_mean():
    """A slow tail shows in the p95, not hidden by an average"""
    rows = [{"route": "/y", "status": 200, "ms": 20}] * 90 + [{"route": "/y", "status": 200, "ms": 2000}] * 10
    assert red_report(rows, seconds=10)["/y"]["p95_ms"] == 2000

@@hint
Group the records by route first. For the percentile, sort the durations and index `math.ceil(0.95 * n) - 1`.
:::

## Phase 8 complete

You can now build, secure, test and ship web services in Python, and keep them correct and fast in production: schemas that refuse bad data, transactions that survive concurrent requests, queries that stay quick as tables grow, caches and rate limits, background jobs and webhooks that take effect exactly once, live updates over SSE and WebSockets, and the logs, metrics and traces that tell you what's happening. With your own model behind the API, you have the whole pipeline: data, models, honest evaluation, and a service that puts predictions in other people's hands.

Next, **Phase 9, LLM Engineering**, applies all of this to applications built on large language models. You'll get structured, validated output from a model with Pydantic, let it call your own functions as tools with limits on steps, cost and permissions, defend against prompt injection, and build evaluation sets so you can tell whether a prompt or model change really helped. The streaming endpoints, background jobs, rate limits and observability from this phase are exactly what an LLM service needs, and the phase ends with a customer-support assistant that answers from a knowledge base and is tested before it ships. After that comes a second language: Phase 10 starts Rust from zero, which leads to running models in Rust (Phase 12), programming microcontrollers (Phase 13) and putting your models on them (Phase 14). Phase 15 brings everything together in a capstone project, and looks at how to turn these skills into a career.
