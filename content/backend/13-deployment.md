---
title: Configuration, logging and deployment
summary: Configure apps from environment variables with no unsafe defaults, add request IDs and timing logs, set CORS from configuration, connect to PostgreSQL with the right driver, run with uvicorn and Docker (including a multi-stage build), use Compose with health checks, shut down gracefully, separate liveness from readiness, size connection pools across workers, run migrations as a release step, deploy, and roll back.
minutes: 75
kind: lesson
---

Code that works on your laptop isn't a service yet. To run it for real you need configuration that changes between environments, logs you can search when something breaks, the right security headers, a repeatable way to package and ship it, and a way back when a release goes wrong. The companion project in `backend/` puts all of this together; this lesson explains each piece.

## Configuration from the environment

The same code runs in development, testing and production with different databases, keys and limits. The standard approach (the "twelve-factor app"): read configuration from **environment variables**, validate it at startup, and never hard-code secrets.

In the companion project, `pydantic-settings` does this in `app/config.py`. The important line is the one with **no default**: `api_key_hashes` is required, so a deployment that forgets to set it refuses to start, instead of quietly accepting a key that's printed in the documentation.

```python static
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./predictions.db"     # from DATABASE_URL
    model_file: str = "models/match_model.joblib"
    api_key_hashes: str                                   # required: startup fails if it's missing
    max_batch_size: int = 100                             # "250" in the environment becomes 250
    cors_origins: str = "http://localhost:3000"           # comma-separated
    root_path: str = ""
```

Locally, `cp .env.example .env` gives you a `.env` file with the hash of the development key `dev-key`, which is fine on your own machine and nowhere else (the app logs a warning when that hash is configured, and the published key is never accepted unless you configure it). Start the app without any configuration and it stops with a message that says exactly what's missing:

```text
RuntimeError: The API's configuration is incomplete or invalid:
  API_KEY_HASHES: Field required
Set these as environment variables, or in a .env file next to the app (copy .env.example for local development). API_KEY_HASHES is required: there is no default key.
```

The same idea in plain Pydantic, which runs here (the browser has no environment variables, so we pass a dict):

```python
from pydantic import BaseModel, Field, ValidationError, field_validator

class Settings(BaseModel):
    database_url: str
    api_key_hashes: str                                   # required: no default
    debug: bool = False
    max_batch_size: int = Field(100, ge=1, le=1000)
    cors_origins: list[str] = []

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_commas(cls, value):
        return [v.strip() for v in value.split(",") if v.strip()] if isinstance(value, str) else value

def load_settings(env: dict[str, str]) -> Settings:
    return Settings(**{key.lower(): value for key, value in env.items()})

production = {"DATABASE_URL": "postgresql://app@db/matches", "API_KEY_HASHES": "7e9f8fd1...",
              "MAX_BATCH_SIZE": "250", "CORS_ORIGINS": "https://pypath.app, https://admin.pypath.app"}
print(load_settings(production))

try:
    load_settings({"DATABASE_URL": "postgresql://app@db/matches", "MAX_BATCH_SIZE": "lots"})
except ValidationError as e:
    print("refusing to start:", [(err["loc"][0], err["msg"]) for err in e.errors()])
```

Failing at startup with a clear message is far better than failing on the first request, and far better than starting with an unsafe default. Keep a `.env.example` in git listing every variable, and the real `.env` out of git (`.gitignore`) and out of images (`.dockerignore`).

### The database URL and its driver

Hosting platforms hand out PostgreSQL URLs that start `postgres://` or `postgresql://`. SQLAlchemy rejects the first, and reads the second as "use the psycopg2 driver", a different package from the one the companion project installs (`psycopg[binary]`, version 3). So the project rewrites both to `postgresql+psycopg://`, which names the driver explicitly, and gives a clear error, without the password in it, if a URL asks for a database whose driver isn't installed:

```python
def normalise_database_url(url: str) -> str:
    """Point PostgreSQL URLs at the driver this project installs (psycopg, version 3)."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url

for url in ["postgres://u:p@db.example.com:5432/app", "postgresql://u:p@ep-cool-name.neon.tech/app?sslmode=require",
            "postgresql+psycopg://u:p@db/app", "sqlite:///./predictions.db"]:
    print(f"{url:58} -> {normalise_database_url(url)}")
```

## Logging, request IDs and timing

When a user reports "it failed at 14:03", logs are how you find out why. Two habits make logs useful:

- **Log every request** with its method, path, status and duration.
- Give each request a **request ID**, return it in a response header, and include it in every log line, so you can follow one request through the logs (and across services).

**Middleware** wraps every request, which makes it the right place for this:

```python
import logging
import time
import uuid

import httpx
from fastapi import FastAPI, Request

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s", force=True)
logging.getLogger("httpx").setLevel(logging.WARNING)     # keep the client library quiet
log = logging.getLogger("api")

app = FastAPI()

@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)                    # run the endpoint
    elapsed_ms = 1000 * (time.perf_counter() - start)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Response-Time-ms"] = f"{elapsed_ms:.1f}"
    log.info("%s %s -> %s in %.1fms [%s]", request.method, request.url.path, response.status_code, elapsed_ms, request_id)
    return response

@app.get("/teams/{team_id}")
async def team(team_id: int):
    return {"id": team_id}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    r = await client.get("/teams/3")
    print("headers:", r.headers["x-request-id"], r.headers["x-response-time-ms"])
    r = await client.get("/teams/3", headers={"X-Request-ID": "from-the-front-end"})
    print("passed through:", r.headers["x-request-id"])
    await client.get("/teams/abc")
```

In production, log in **JSON** (one object per line) so log platforms can search by field, send logs to standard output (the platform collects them), and never log secrets: passwords, tokens, full API keys. [Observability](/learn/backend/observability) builds a JSON formatter that carries the request id into every line through a `ContextVar`, then adds metrics and traces.

## CORS: letting your front end call your API

Browsers stop a web page from reading responses from a *different* origin (domain, protocol or port) unless the API says it's allowed. That's **CORS** (cross-origin resource sharing). If your front end at `https://pypath.app` calls an API at `https://api.pypath.app`, the API must allow that origin. Like everything else that changes between environments, the list of origins is configuration: the companion project reads it from `CORS_ORIGINS` (comma-separated), so a deployed front end doesn't need a code change.

```python
import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

CORS_ORIGINS = "https://pypath.app"                    # from the environment in a real app

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in CORS_ORIGINS.split(",") if o.strip()],   # exact origins; never "*" with credentials
    allow_methods=["GET", "POST"],
    allow_headers=["X-API-Key", "Content-Type"],
)

@app.get("/teams")
async def teams():
    return ["Ashford City", "Bramley Rovers"]

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    for origin in ["https://pypath.app", "https://evil.example"]:
        # Browsers send this "preflight" request before cross-origin calls with custom headers
        pre = await client.options("/teams", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
        get = await client.get("/teams", headers={"Origin": origin})
        print(f"{origin}: preflight {pre.status_code}, GET {get.status_code}, "
              f"allow-origin header: {get.headers.get('access-control-allow-origin')}")
```

Notice that the GET from the disallowed origin still returns 200: the server answers, but without the `access-control-allow-origin` header the **browser** refuses to let the page read it. CORS protects users' browsers from malicious pages; it is **not** access control. Scripts, curl and other servers ignore it entirely, so protected endpoints still need authentication. When the page and the API share an origin (as the course site and the companion API do on Vercel, under `/match-api`), CORS isn't involved at all.

## Running in production

`uvicorn app.main:app --reload` is for development. In production:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2 --timeout-graceful-shutdown 20
```

- `--host 0.0.0.0` listens on all network interfaces (needed inside a container).
- `--workers` runs several processes, so CPU-heavy requests don't block each other. A common starting point is one or two per CPU core. On container platforms, many people run one worker per container and scale the number of containers instead.
- Put the app behind HTTPS. Hosting platforms terminate TLS for you; on your own server, use a reverse proxy such as Caddy or nginx. Behind a proxy, tell Uvicorn which proxy addresses to trust for `X-Forwarded-For` (`--forwarded-allow-ips`), as [Caching and rate limiting](/learn/backend/caching-and-rate-limiting) explains.

### Graceful shutdown

Every deploy stops old processes. The platform sends **SIGTERM**, waits a grace period (10 seconds for `docker stop`, 30 by default on Kubernetes), then sends SIGKILL. On SIGTERM, Uvicorn stops accepting new connections, lets requests in progress finish, then runs the lifespan handler's code after `yield` (close database pools, flush logs and metrics). `--timeout-graceful-shutdown` caps how long it waits for slow requests, and it should be shorter than the platform's grace period, or the process is killed mid-request anyway. Two things break this: a `CMD` written in shell form (`CMD uvicorn app.main:app`), which runs Uvicorn under `/bin/sh`, which doesn't pass SIGTERM on; and long work done inside requests, which is why it belongs in a job queue ([Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks)), whose workers finish or release their current job on SIGTERM.

### Liveness and readiness

Platforms ask your service two different questions, and mixing them up causes outages:

- **Liveness**: "is this process stuck?" If not, leave it alone; if it is, restart it. A liveness check must be cheap and must **not** depend on the database: if the database is down, restarting every API process doesn't fix it and makes recovery harder.
- **Readiness**: "should this instance get traffic right now?" Not ready while starting up (the model is still loading), while shutting down (draining), or when a dependency it can't work without is unreachable. An instance that isn't ready is taken out of the load balancer, not restarted.

```python
import httpx
from contextlib import asynccontextmanager
from fastapi import FastAPI, Response

class FakeDatabase:
    def __init__(self): self.up = True
    async def ping(self):
        if not self.up:
            raise ConnectionError("database unreachable")

db = FakeDatabase()

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.draining = False
    yield
    app.state.draining = True                   # shutting down: stop taking new traffic

app = FastAPI(lifespan=lifespan)

@app.get("/health/live")
async def live():
    return {"status": "alive"}                   # no dependencies: only "is the process answering?"

@app.get("/health/ready")
async def ready(response: Response):
    problems = []
    if app.state.draining:
        problems.append("draining")
    try:
        await db.ping()
    except ConnectionError as e:
        problems.append(str(e))
    if problems:
        response.status_code = 503
    return {"ready": not problems, "problems": problems}

async with app.router.lifespan_context(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for label in ["normal", "database down"]:
            db.up = label == "normal"
            live_r, ready_r = await client.get("/health/live"), await client.get("/health/ready")
            print(f"{label:14} live {live_r.status_code}   ready {ready_r.status_code} {ready_r.json()['problems']}")
        db.up = True
        app.state.draining = True                # what the lifespan does on SIGTERM
        print(f"{'draining':14} live {(await client.get('/health/live')).status_code}   ready {(await client.get('/health/ready')).status_code}")
```

The companion project has a single `/health` that returns the model version without touching the database: a liveness check, which is the right one to give a platform that offers only one.

### Connection pools across workers

Each worker process has its own SQLAlchemy connection pool. [Query performance and migrations](/learn/backend/query-performance-and-migrations) did the arithmetic: containers × workers × (`pool_size` + `max_overflow`) is the most connections you can open, and it must stay well under the database's limit (PostgreSQL's default `max_connections` is 100), with room for migrations and admin sessions. Scaling out from 2 containers to 8 during a busy period multiplies connections by four, and that's how a traffic spike turns into "too many connections" errors on a database that was otherwise idle. Size pools per process deliberately, and on serverless platforms use the provider's pooled connection string.

## Docker

A container image packages the code, the Python version and every dependency, so it runs the same everywhere. This is the companion project's `Dockerfile`, exactly as it is in the repository:

```dockerfile
# Match Predictions API
#   docker build -t match-api .
#   docker run -p 8000:8000 -e API_KEY_HASHES=<hash of your key> match-api
# API_KEY_HASHES is required: without it the app refuses to start. Make a hash with
#   python -m app.security <your-key>
# The image holds no key hashes: .dockerignore keeps .env out of it.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install dependencies first: this layer is cached until requirements.txt changes
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY training ./training
COPY data ./data

# Train the model at build time, so the image is self-contained
RUN python -m training.train_model

# Run as an unprivileged user
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
```

Comments in a Dockerfile go on their own lines: Docker treats a `#` anywhere else as part of the instruction, so `USER appuser  # don't run as root` would try to switch to a user with that whole text as its name. The `CMD` is in the JSON ("exec") form, so Uvicorn receives SIGTERM directly.

```bash
docker build -t match-api .
python -m app.security pp_your-real-key                      # prints the hash
docker run -p 8000:8000 -e API_KEY_HASHES=<that hash> match-api
```

`-e API_KEY_HASHES=...` is required: the image holds no key hashes, and without one the app refuses to start with the message above. How that looks depends on the number of workers. With one worker the container exits. With `--workers 2`, as in this `Dockerfile`, Uvicorn's supervising process stays up and keeps restarting workers that die at once, so the container keeps running, its log fills with the same error, and its health check reports it unhealthy: check the logs, not just whether the container is up. For anything beyond a demo, also pass `-e DATABASE_URL=...` pointing at a managed PostgreSQL database: a SQLite file inside a container disappears when the container is replaced.

### Multi-stage builds

The companion image installs its test tools too, and keeps the training code and data it only needed during the build. Anything needed only to *build* packages (compilers, headers) would end up in the final image as well. A **multi-stage build** installs in one stage and copies only the result into a clean final stage, so the image contains less to patch and less for an attacker to use. This version uses a `requirements-runtime.txt` holding the runtime half of `requirements.txt`:

```dockerfile
FROM python:3.13-slim AS build
WORKDIR /app
RUN python -m venv /venv
ENV PATH="/venv/bin:$PATH"
COPY requirements-runtime.txt .
RUN pip install --no-cache-dir -r requirements-runtime.txt
COPY app ./app
COPY training ./training
COPY data ./data
RUN python -m training.train_model

FROM python:3.13-slim
ENV PATH="/venv/bin:$PATH" PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=build /venv /venv
COPY --from=build /app/app ./app
COPY --from=build /app/models ./models
RUN useradd --create-home appuser && chown -R appuser /app      # the SQLite fallback writes predictions.db here
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

The final stage has no `training` code, no training data, no pip cache and no test tools. It isn't much smaller here: when we built both versions of the companion project, the image went from 801 MB to 796 MB, because nearly all of it is NumPy, SciPy, pandas and scikit-learn. Multi-stage builds save most when packages are compiled during the build, or when the build needs tools (Node.js for a front end, a compiler) that the running service doesn't. With uv, the same pattern uses `uv sync --locked --no-dev` in the build stage.

### Compose with PostgreSQL

To run the API together with PostgreSQL locally, **Docker Compose** describes both services. `depends_on` on its own only waits for the database *container* to start, not for PostgreSQL to accept connections, and the API creates its tables at startup, so it would fail on a cold start. A health check on the database, and `condition: service_healthy`, make Compose wait until `pg_isready` succeeds:

```yaml
# compose.yaml, next to the Dockerfile
services:
  api:
    build: .
    ports: ["8000:8000"]
    environment:
      DATABASE_URL: postgresql://app:secret@db:5432/matches     # rewritten to postgresql+psycopg:// by the app
      API_KEY_HASHES: ${API_KEY_HASHES:?set API_KEY_HASHES}      # Compose stops with this message if it's unset
      CORS_ORIGINS: http://localhost:3000
    depends_on:
      db:
        condition: service_healthy
  db:
    image: postgres:17
    environment:
      POSTGRES_USER: app
      POSTGRES_PASSWORD: secret
      POSTGRES_DB: matches
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U app -d matches"]
      interval: 2s
      timeout: 3s
      retries: 15
    volumes: [pgdata:/var/lib/postgresql/data]
volumes:
  pgdata:
```

`API_KEY_HASHES=<hash> docker compose up --build` starts both; the API reaches the database at the hostname `db`. The project already includes the `psycopg[binary]` driver, and with two Uvicorn workers both creating tables at once, `init_db` takes a PostgreSQL advisory lock so they take turns.

## Migrations as a release step

The companion project creates missing tables at startup, which is fine for one table that never changes. A real schema changes, and those changes are Alembic migrations ([Query performance and migrations](/learn/backend/query-performance-and-migrations)). Run them **once per release, before the new code starts**, as a separate step, not from every worker's startup: a migration racing itself in eight processes, or a deploy whose containers can't start because a migration failed halfway, are both avoidable. Platforms call this a release command or pre-deploy job; in Compose it's a one-off service the API waits for:

```yaml
  migrate:
    build: .
    command: ["alembic", "upgrade", "head"]
    environment:
      DATABASE_URL: postgresql://app:secret@db:5432/matches
    depends_on:
      db:
        condition: service_healthy
  api:
    depends_on:
      migrate:
        condition: service_completed_successfully
```

Because old code keeps running while the new code rolls out, each migration must work with **both** versions: add columns before the code that uses them, remove them only after no running code reads them. That's the expand-and-contract pattern, and it's also what makes rolling back possible.

## Deploying

Most platforms deploy straight from a GitHub repository or a container image:

| Platform | Good for |
| --- | --- |
| Render, Railway | Simplest: connect the repo, set environment variables, get an HTTPS URL. Managed PostgreSQL available. |
| Fly.io | Containers close to users, with a free allowance for small apps. |
| Google Cloud Run, Azure Container Apps | Serverless containers that scale to zero; pay for what you use. |
| AWS: ECS (Express Mode for the simplest setup), or Lambda | AWS App Runner closed to new customers on 30 April 2026; AWS points new container services to ECS Express Mode. |
| Vercel | Python functions alongside a front end; the course site deploys the companion API this way (see `vercel.json`). |
| A virtual server (Hetzner, DigitalOcean) | Full control and lowest cost; you manage updates, TLS and backups. |

Whichever you choose:

1. **Use a managed database** (Neon, Supabase, or the platform's own). A SQLite file inside a container disappears when the container is replaced.
2. **Set secrets as environment variables** in the platform's dashboard, never in the repository. For the companion API that's `API_KEY_HASHES` (required, never the development key's hash), `DATABASE_URL`, and `CORS_ORIGINS` if a front end on another origin calls it. On Vercel, environment variables belong to the project, so the API sees the site's `DATABASE_URL`; that's why the app accepts `postgres://` URLs.
3. **Point the platform's health check at `/health`**, so broken deployments are caught and restarted, and a readiness check, if the platform has one, at something that knows about draining and dependencies.
4. **Run tests in CI** before every deploy ([Testing APIs](/learn/backend/testing-apis)), run migrations as a release step, and deploy automatically only when they pass.
5. **Roll out gradually** if the platform allows: a rolling update replaces instances a few at a time; **blue-green** starts the whole new version beside the old one and switches traffic over at once; a **canary** sends a small share of traffic first ([Serving machine learning models](/learn/backend/serving-ml-models)).
6. **Know how to roll back** before you need to. Tag every image with the git commit (`match-api:3f9c2e1`), never only `latest`, so "roll back" means "deploy the previous tag", a one-line, rehearsed operation. Rolling back code is safe only if the database still suits the old code, which is the expand-and-contract rule again; never ship a destructive migration in the same release as the code that stops using the column.
7. **Watch it**: logs, metrics and traces ([Observability](/learn/backend/observability)), error tracking (Sentry has a free tier and a FastAPI integration), and the model monitoring from Phase 6.

## Common mistakes

- **Unsafe defaults** for secrets ("dev-key works if nothing is set"). Make security settings required.
- **Trailing comments in a Dockerfile**, which become part of the instruction.
- **`depends_on` without a health condition**, so the API starts before the database accepts connections.
- **Shell-form `CMD`**, so SIGTERM never reaches the server and every deploy cuts requests off.
- **A liveness check that pings the database**, so a database blip restarts every instance at once.
- **Migrations run by every worker at startup**, or destructive migrations in the same release as the code change.
- **Images tagged only `latest`**, so nobody knows what's running or how to go back.
- **Connection pools sized per process without multiplying by the number of processes.**

## How it's done at work

Configuration lives in environment variables, with secrets in the platform's secret store (or Vault, or a cloud secret manager), validated at startup with no unsafe defaults. CI builds one image per commit, tags it with the commit id, scans it for vulnerable packages, runs the tests, and deploys it to staging and then production, running migrations as a release step. Rollouts are rolling or canary, with health checks and automatic rollback on failing readiness or rising error rates. Services shut down gracefully, expose separate liveness and readiness checks, and have their pool sizes worked out against the database's limits. Reviewers of deployment changes ask: what happens if this setting is missing, how does this roll back, does the migration work with the old code, and what does the service do on SIGTERM?

## Practice

:::exercise dep-settings Validated settings
Write a Pydantic model `Settings` with `database_url` (str, required), `api_key_hashes` (str, required, no default), `debug` (bool, default `False`), `max_batch_size` (int, default 100, between 1 and 1000) and `cors_origins` (list of str, default empty), where a comma-separated string like `"a, b"` becomes `["a", "b"]`. Then write `load_settings(env)` that builds it from a dict of environment variables with upper-case names (`DATABASE_URL`, `API_KEY_HASHES`, …).

@@starter
from pydantic import BaseModel, Field, field_validator

class Settings(BaseModel):
    pass

def load_settings(env):
    return Settings()

@@solution
from pydantic import BaseModel, Field, field_validator

class Settings(BaseModel):
    database_url: str
    api_key_hashes: str
    debug: bool = False
    max_batch_size: int = Field(100, ge=1, le=1000)
    cors_origins: list[str] = []

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_commas(cls, value):
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

def load_settings(env):
    return Settings(**{key.lower(): value for key, value in env.items()})

@@tests
from pydantic import ValidationError

BASE = {"DATABASE_URL": "sqlite://", "API_KEY_HASHES": "ab12"}

def test_parses_strings():
    """Environment values are strings; they're converted"""
    s = load_settings({**BASE, "DEBUG": "true", "MAX_BATCH_SIZE": "250", "CORS_ORIGINS": "https://a.example, http://localhost:3000,,"})
    assert s.database_url == "sqlite://" and s.debug is True and s.max_batch_size == 250
    assert s.cors_origins == ["https://a.example", "http://localhost:3000"]

def test_defaults():
    """Only DATABASE_URL and API_KEY_HASHES are required"""
    s = load_settings(BASE)
    assert s.debug is False and s.max_batch_size == 100 and s.cors_origins == []

def test_key_hashes_required():
    """There is no default key: a missing API_KEY_HASHES fails"""
    try:
        load_settings({"DATABASE_URL": "sqlite://"})
    except ValidationError:
        return
    raise AssertionError("API_KEY_HASHES must be required")

def test_rejects_bad_config():
    """Missing or invalid values fail at startup"""
    for env in [{}, {**BASE, "MAX_BATCH_SIZE": "0"}, {**BASE, "DEBUG": "maybe"}]:
        try:
            load_settings(env)
        except ValidationError:
            continue
        raise AssertionError(f"{env} should be rejected")
:::

:::exercise dep-middleware Request IDs
Add an HTTP middleware to the starter `app` that sets an `X-Request-ID` response header on **every** response: the value of the incoming `X-Request-ID` header if there is one, otherwise a new random hex string of at least 8 characters (`uuid.uuid4().hex` works).

@@starter
import uuid

from fastapi import FastAPI, Request

app = FastAPI()

@app.get("/ping")
async def ping():
    return {"pong": True}

@@solution
import uuid

from fastapi import FastAPI, Request

app = FastAPI()

@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response

@app.get("/ping")
async def ping():
    return {"pong": True}

@@tests
import httpx

async def get(path, headers=None):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path, headers=headers or {})

async def test_generated():
    """A new ID when none is sent, different each time"""
    a, b = await get("/ping"), await get("/ping")
    assert len(a.headers["x-request-id"]) >= 8 and a.headers["x-request-id"] != b.headers["x-request-id"]

async def test_passed_through_and_on_errors():
    """Incoming IDs are kept, and 404s get one too"""
    assert (await get("/ping", {"X-Request-ID": "abc123"})).headers["x-request-id"] == "abc123"
    missing = await get("/nope")
    assert missing.status_code == 404 and "x-request-id" in missing.headers
:::

:::exercise dep-health Liveness and readiness
A courier's tracking API must tell its platform when it's alive and when it's ready. The starter has a `deps` dict of dependency checks: each value is an `async` function that raises an exception if that dependency is unreachable. `"database"` is **critical** (the API can't work without it); `"geocoder"` is **optional** (the API degrades without it). Write `create_app(deps)` returning an app with:

- `GET /health/live` → always **200** `{"status": "alive"}`, without calling any dependency check.
- `GET /health/ready` → **200** when not draining and every critical check passes, otherwise **503**. The body is `{"ready": <bool>, "failing": <sorted list of the names of all checks that failed, critical or not>}`, plus `"draining"` in that list while shutting down.
- A lifespan handler that sets `app.state.draining = False` at startup and `True` after `yield`.

@@starter
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response

CRITICAL = {"database"}

def create_app(deps):
    app = FastAPI()

    @app.get("/health/live")
    async def live():
        for check in deps.values():
            await check()
        return {"status": "alive"}

    return app

@@solution
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response

CRITICAL = {"database"}

def create_app(deps):
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.draining = False
        yield
        app.state.draining = True

    app = FastAPI(lifespan=lifespan)

    @app.get("/health/live")
    async def live():
        return {"status": "alive"}

    @app.get("/health/ready")
    async def ready(response: Response):
        failing = []
        for name, check in deps.items():
            try:
                await check()
            except Exception:
                failing.append(name)
        if app.state.draining:
            failing.append("draining")
        is_ready = not app.state.draining and not any(name in CRITICAL for name in failing)
        if not is_ready:
            response.status_code = 503
        return {"ready": is_ready, "failing": sorted(failing)}

    return app

@@tests
import httpx

class Dep:
    def __init__(self):
        self.up, self.calls = True, 0
    async def __call__(self):
        self.calls += 1
        if not self.up:
            raise ConnectionError("down")

async def _run(db, geo, steps):
    app = create_app({"database": db, "geocoder": geo})
    results = []
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            for step in steps:
                step(app)
                live, ready = await c.get("/health/live"), await c.get("/health/ready")
                results.append((live.status_code, live.json(), ready.status_code, ready.json()))
    return results

async def test_all_well():
    """Alive and ready when everything works"""
    [(ls, lb, rs, rb)] = await _run(Dep(), Dep(), [lambda app: None])
    assert (ls, lb) == (200, {"status": "alive"})
    assert (rs, rb) == (200, {"ready": True, "failing": []})

async def test_liveness_never_checks_dependencies():
    """The database being down doesn't fail liveness, and liveness doesn't call the checks"""
    db, geo = Dep(), Dep()
    db.up = False
    app = create_app({"database": db, "geocoder": geo})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            r = await c.get("/health/live")
    assert r.status_code == 200 and db.calls == 0 and geo.calls == 0

async def test_critical_and_optional():
    """A failed database makes it not ready; a failed geocoder is reported but still ready"""
    db, geo = Dep(), Dep()
    def geo_down(app): geo.up = False
    def db_down(app): db.up = False
    results = await _run(db, geo, [geo_down, db_down])
    assert results[0][2:] == (200, {"ready": True, "failing": ["geocoder"]})
    assert results[1][2:] == (503, {"ready": False, "failing": ["database", "geocoder"]})
    assert results[1][0] == 200

async def test_draining():
    """While shutting down, it's alive but not ready"""
    def drain(app): app.state.draining = True
    [(ls, _, rs, rb)] = await _run(Dep(), Dep(), [drain])
    assert ls == 200 and rs == 503 and rb == {"ready": False, "failing": ["draining"]}

async def test_lifespan_sets_draining():
    """The lifespan sets draining to False at startup and True at shutdown"""
    app = create_app({"database": Dep(), "geocoder": Dep()})
    async with app.router.lifespan_context(app):
        assert app.state.draining is False
    assert app.state.draining is True

@@hint
Liveness returns at once. Readiness calls every check inside `try`/`except`, collects the names that fail, then decides: not ready if draining or if any failing name is in `CRITICAL`.

@@hint
Set `response.status_code = 503` on the injected `Response` when not ready, and sort the list before returning it.
:::

:::quiz dep-quiz Check your judgement
? Where should an API's database password live?
- [x] In an environment variable (or the platform's secret store), read at startup
- [ ] In `config.py`, committed to git
- [ ] In the README so the team can find it
> Secrets in a repository leak: through forks, history and accidental pushes.

? A settings class gives `api_key_hashes` a default of the development key's hash, "so the app starts out of the box". What's wrong?
- [x] A deployment that forgets the setting silently accepts a key printed in the docs; required settings should fail at startup instead
- [ ] Nothing, as long as the README says to change it
- [ ] Defaults make the app slower
> An unsafe default turns a forgotten setting into a security hole. A startup error turns it into a five-minute fix.

? Your API allows only `https://pypath.app` in its CORS settings. A script on someone's laptop calls it with curl. What happens?
- [x] The request works as normal: CORS is enforced by browsers, not servers
- [ ] The server rejects it with a CORS error
- [ ] The script needs to send an Origin header to get in
> CORS protects users' browsers; protected endpoints still need authentication.

? With `depends_on: [db]`, the API sometimes crashes on `docker compose up` with "connection refused", then works on a restart. Why?
- [ ] The database image is too new
- [x] `depends_on` waits for the database container to start, not for PostgreSQL to accept connections; add a health check and `condition: service_healthy`
- [ ] The API needs more workers
- [ ] Compose doesn't support PostgreSQL
> A started container isn't a ready database. The health check makes Compose wait for `pg_isready`.

? The liveness check runs `SELECT 1` against the database. The database has a 30-second failover. What happens?
- [ ] Nothing: the check is correct
- [x] Every API instance fails liveness and is restarted at once, so the API is down for longer than the database was
- [ ] Only one instance restarts
- [ ] The database restarts
> Liveness should only ask "is this process stuck?". Dependencies belong in readiness, which takes instances out of rotation without restarting them.

? A release renames a column and changes the code in one deploy. Twenty minutes later you need to roll back. What goes wrong?
- [ ] Nothing: redeploy the previous image
- [x] The old code expects the old column name, which no longer exists; use expand-and-contract so every migration works with both versions
- [ ] The image tag is lost
- [ ] The rollback reruns the migration
> Rolling back code is only safe if the schema still suits the old code.
:::

## What's next

The service is deployed. [Observability](/learn/backend/observability) shows how to see what it's doing in production, and how to find out quickly why it's slow or failing.
