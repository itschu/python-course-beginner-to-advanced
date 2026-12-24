# Match Predictions API

The companion project for **Phase 8** of the PyPath course. It's a small but production-shaped
FastAPI service that serves the Poisson goal model from Phase 6:

- `GET /health` and `GET /teams` (public)
- `POST /predictions`, `POST /predictions/batch` and `GET /predictions/log`
  (need an API key in the `X-API-Key` header)
- every prediction is logged to a database, with the model version and the key that asked for it, for
  later evaluation. Predicting is a `POST` because it writes that row; `GET /predictions/log` shows each
  key only its own predictions
- configuration from environment variables, request IDs and timing logs, CORS, tests, and a Dockerfile

The lessons build each piece in the browser; this folder puts them together the way you'd lay out
a real project.

## Run it locally

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                 # local settings, including the development key's hash
python -m training.train_model       # trains on data/matches.csv, writes models/match_model.joblib
uvicorn app.main:app --reload        # http://localhost:8000
```

The app refuses to start without `API_KEY_HASHES`, so there's never a key that works by default.
`.env.example` sets it to the hash of the development key `dev-key`, which is fine on your own machine
and nowhere else (the app logs a warning when it's configured).

Open <http://localhost:8000/docs> for interactive documentation. Click **Authorize** and enter
`dev-key` to try the protected endpoints, or use curl:

```bash
curl http://localhost:8000/health
curl -H "X-API-Key: dev-key" -H "Content-Type: application/json" \
     -d '{"home": "Fairhaven FC", "away": "Lakeside Rangers"}' \
     http://localhost:8000/predictions
curl -H "X-API-Key: dev-key" -H "Content-Type: application/json" \
     -d '{"fixtures": [{"home": "Ashford City", "away": "Bramley Rovers"}]}' \
     http://localhost:8000/predictions/batch
curl -H "X-API-Key: dev-key" "http://localhost:8000/predictions/log?limit=5"
```

## Tests

```bash
pip install -r requirements.txt      # includes the test tools
pytest -q
TEST_POSTGRES_URL=postgresql://user:pass@localhost/scratch pytest -q   # also run the PostgreSQL test
```

The tests train the model once, give every test a fresh in-memory database and two test API keys
through `app.dependency_overrides`, and call the app in memory with `httpx.AsyncClient`. They don't need
a `.env` file: `tests/conftest.py` sets `API_KEY_HASHES` itself. Warnings are treated as errors (see
`pyproject.toml`), so deprecated calls fail the build. One test starts eight "workers" creating the
tables at once on PostgreSQL; it runs only when `TEST_POSTGRES_URL` points at a database you don't mind
it using (it works in a schema of its own and drops it afterwards).

## Configuration

Settings are read from environment variables, or from a `.env` file (copy `.env.example`):

| Variable | Default | Meaning |
| --- | --- | --- |
| `API_KEY_HASHES` | **required** | Comma-separated SHA-256 hashes of valid keys. The app won't start without it |
| `DATABASE_URL` | `sqlite:///./predictions.db` | SQLite, or PostgreSQL: `postgres://…` and `postgresql://…` URLs from hosting platforms are used with the bundled `psycopg` driver. Other databases need their driver added, and the app says so at startup |
| `MODEL_FILE` | `models/match_model.joblib` | The trained model bundle |
| `MAX_BATCH_SIZE` | `100` | Largest batch accepted by `/predictions/batch` |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated origins of web pages allowed to call the API from a browser. Not needed when the page and the API share an origin |
| `ROOT_PATH` | empty | Path prefix the API is served under, e.g. `/match-api` when deployed alongside the course site on Vercel |

Create a real key and its hash:

```bash
python -c "import secrets; print('pp_' + secrets.token_urlsafe(24))"     # give this to the client
python -m app.security pp_the-key-you-just-made                          # put this in API_KEY_HASHES
```

Never deploy with the development key's hash: `dev-key` is printed in this README.

## Docker

```bash
docker build -t match-api .
docker run -p 8000:8000 -e API_KEY_HASHES=<your hash> match-api
```

`-e API_KEY_HASHES=…` is required: the image holds no key hashes (`.dockerignore` keeps `.env` out), and
the app refuses to start without one. With a single worker the container exits; with several (`--workers 2`),
Uvicorn keeps restarting the failing workers, so the container stays up, logs the error repeatedly and is
reported unhealthy. Either way, no request is served without a key. The image installs the dependencies, trains the model at
build time, runs as a non-root user, and has a health check. For anything beyond a demo, point `DATABASE_URL` at a managed PostgreSQL database
(Neon, Supabase, or your cloud provider's): a SQLite file inside a container disappears when the
container is replaced.

## Layout

```text
app/
  main.py            create_app(): lifespan (loads the model), middleware, routers
  config.py          Settings from environment variables (pydantic-settings)
  db.py              SQLAlchemy engine, PredictionLog table, get_session dependency
  ml.py              GoalModel: load the bundle, vectorised predictions; design_rows shared with training
  schemas.py         Pydantic request and response models
  security.py        API-key dependency (and a helper to hash new keys)
  routers/meta.py    /health, /teams
  routers/predictions.py   /predictions, /predictions/batch, /predictions/log
training/train_model.py    fits the model and saves the bundle
tests/               pytest suite with fixtures in conftest.py
data/matches.csv     the course's synthetic league (a copy of public/data/matches.csv)
```

The prediction endpoints are plain `def` functions, so FastAPI runs them in a thread pool and the
event loop stays free while they do CPU and database work. The browser runner used in the lessons
has no threads, which is why the lessons write `async def` everywhere.

## On Vercel

`vercel.json` at the repository root deploys this folder as a second service of the course site, under
`/match-api`. In the Vercel project's environment variables, set `API_KEY_HASHES` to the hash of a key you
generated (never `dev-key`'s); until you do, the service refuses to start and `/match-api` returns errors
while the rest of the site works. Environment variables belong to the Vercel project rather than to one
service, so expect this API to see the site's Neon `DATABASE_URL` and keep its `prediction_log` table in
the same database (the site's own tables have other names). Without any `DATABASE_URL` it would use a
SQLite file, which a serverless function can't keep, so give it a database before relying on the log.

Tables are created at startup with `create_all`. Several workers starting at once used to race to create
them; `init_db` now serialises them on PostgreSQL with an advisory lock and retries once on SQLite. A
bigger project would run Alembic migrations once per deploy instead.

## Ideas to extend it

1. Add `POST /results` to record final scores, and `GET /metrics` that computes the log loss of
   logged predictions against results (the "Experiment tracking, saving models and monitoring" lesson in Phase 6).
2. Add a value-bet endpoint that takes bookmaker odds and returns bets with positive expected value.
3. Move to PostgreSQL with Docker Compose, and manage the schema with Alembic migrations.
4. Retrain on a schedule and serve the new version alongside the old one, comparing them on live data.
