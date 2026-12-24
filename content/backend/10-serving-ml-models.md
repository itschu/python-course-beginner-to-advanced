---
title: Serving machine learning models
summary: Train and save a model offline, load it once at startup (and only from a file you trust), expose single and batch prediction endpoints with validated inputs, report the model version, log predictions, keep inference from blocking the server, and release new model versions safely with shadow and canary deployments.
minutes: 75
kind: lesson
---

This is where the two halves of the course meet: a model from the ML phases, served by an API from this phase. The pattern is the same whether the model is a scikit-learn pipeline, a PyTorch network or a gradient-boosted forest:

1. **Train offline** in a script or notebook, evaluate it, and save it with its metadata.
2. **Load it once** when the server starts, not on every request.
3. **Validate inputs** with Pydantic, run the model, and return predictions with the model version.
4. **Log predictions** so you can monitor the model later ([Experiment tracking, saving models and monitoring](/learn/applied-ml/experiments-and-monitoring), Phase 6).

## Step 1: train and save

Our model is Phase 6's Poisson goal model: attack and defence strengths for every team, fitted on all three seasons with recent matches weighted more. The bundle saved with `joblib` holds everything needed to make predictions later.

```python
import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import PoissonRegressor

matches = pd.read_csv("data/matches.csv", parse_dates=["Date"])
teams = sorted(matches["HomeTeam"].unique())
index = {t: i for i, t in enumerate(teams)}

def design(home_ids, away_ids, n_teams):
    """Rows for home goals (home attack vs away defence, plus home advantage) and away goals."""
    n = len(home_ids)
    X_home, X_away = np.zeros((n, 2 * n_teams + 1)), np.zeros((n, 2 * n_teams + 1))
    rows = np.arange(n)
    X_home[rows, home_ids] = 1; X_home[rows, n_teams + away_ids] = 1; X_home[:, -1] = 1
    X_away[rows, away_ids] = 1; X_away[rows, n_teams + home_ids] = 1
    return X_home, X_away

h, a = matches["HomeTeam"].map(index).to_numpy(), matches["AwayTeam"].map(index).to_numpy()
X_home, X_away = design(h, a, len(teams))
weights = np.exp(-0.004 * (matches["Date"].max() - matches["Date"]).dt.days.to_numpy())
model = PoissonRegressor(alpha=1e-3, max_iter=1000).fit(
    np.vstack([X_home, X_away]), np.concatenate([matches["FTHG"], matches["FTAG"]]),
    sample_weight=np.concatenate([weights, weights]))

bundle = {"model": model, "teams": teams, "version": "poisson-2025.1",
          "trained_through": str(matches["Date"].max().date()), "max_goals": 10}
joblib.dump(bundle, "match_model.joblib")
print(f"saved model for {len(teams)} teams, trained through {bundle['trained_through']}")
```

## Step 2: serve it

The app below loads the bundle in a **lifespan** handler: code before `yield` runs once at startup, code after it at shutdown. The model is stored on `app.state`, and endpoints reach it through the request. (The training cell above is repeated in compact form, so this cell runs on its own.)

```python
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
import joblib
import numpy as np
import pandas as pd
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from scipy import stats
from sklearn.linear_model import PoissonRegressor

# --- offline training (normally a separate script) ---
matches = pd.read_csv("data/matches.csv", parse_dates=["Date"])
teams = sorted(matches["HomeTeam"].unique())
idx = {t: i for i, t in enumerate(teams)}

def design(home_ids, away_ids, n_teams):
    n = len(home_ids)
    X_home, X_away = np.zeros((n, 2 * n_teams + 1)), np.zeros((n, 2 * n_teams + 1))
    rows = np.arange(n)
    X_home[rows, home_ids] = 1; X_home[rows, n_teams + away_ids] = 1; X_home[:, -1] = 1
    X_away[rows, away_ids] = 1; X_away[rows, n_teams + home_ids] = 1
    return X_home, X_away

X_home, X_away = design(matches["HomeTeam"].map(idx).to_numpy(), matches["AwayTeam"].map(idx).to_numpy(), len(teams))
w = np.exp(-0.004 * (matches["Date"].max() - matches["Date"]).dt.days.to_numpy())
fitted = PoissonRegressor(alpha=1e-3, max_iter=1000).fit(np.vstack([X_home, X_away]),
                                                          np.concatenate([matches["FTHG"], matches["FTAG"]]),
                                                          sample_weight=np.concatenate([w, w]))
joblib.dump({"model": fitted, "teams": teams, "version": "poisson-2025.1"}, "match_model.joblib")

# --- the service ---
PREDICTION_LOG = []

@asynccontextmanager
async def lifespan(app: FastAPI):
    bundle = joblib.load("match_model.joblib")       # once, at startup
    app.state.bundle = bundle
    app.state.team_index = {t: i for i, t in enumerate(bundle["teams"])}
    print(f"loaded model {bundle['version']}")
    yield
    print("shutting down")

app = FastAPI(title="Match predictions", lifespan=lifespan)

class Fixture(BaseModel):
    home: str
    away: str

class Prediction(BaseModel):
    home: str
    away: str
    expected_goals: dict[str, float]
    probabilities: dict[str, float]
    fair_odds: dict[str, float]
    model_version: str

def predict_fixture(app, fixture: Fixture) -> Prediction:
    team_index = app.state.team_index
    for team in (fixture.home, fixture.away):
        if team not in team_index:
            raise HTTPException(status_code=404, detail=f"Unknown team: {team}")
    if fixture.home == fixture.away:
        raise HTTPException(status_code=422, detail="A team can't play itself")
    n = len(team_index)
    X_h, X_a = design(np.array([team_index[fixture.home]]), np.array([team_index[fixture.away]]), n)
    model = app.state.bundle["model"]
    lam_h, lam_a = model.predict(X_h)[0], model.predict(X_a)[0]
    goals = np.arange(11)
    grid = np.outer(stats.poisson(lam_h).pmf(goals), stats.poisson(lam_a).pmf(goals))
    grid /= grid.sum()
    probs = {"H": float(np.tril(grid, -1).sum()), "D": float(np.trace(grid)), "A": float(np.triu(grid, 1).sum())}
    return Prediction(home=fixture.home, away=fixture.away,
                      expected_goals={"home": round(lam_h, 3), "away": round(lam_a, 3)},
                      probabilities={k: round(p, 4) for k, p in probs.items()},
                      fair_odds={k: round(1 / p, 2) for k, p in probs.items()},
                      model_version=app.state.bundle["version"])

async def log_prediction(prediction: Prediction):
    PREDICTION_LOG.append({"at": datetime.now(timezone.utc).isoformat(), **prediction.model_dump()})

@app.get("/health")
async def health(request: Request):
    return {"status": "ok", "model_version": request.app.state.bundle["version"]}

@app.get("/teams")
async def list_teams(request: Request):
    return request.app.state.bundle["teams"]

@app.post("/predict", response_model=Prediction)
async def predict(fixture: Fixture, request: Request, background: BackgroundTasks):
    prediction = predict_fixture(request.app, fixture)
    background.add_task(log_prediction, prediction)          # runs after the response is sent
    return prediction

class BatchIn(BaseModel):
    fixtures: list[Fixture] = Field(min_length=1, max_length=100)

@app.post("/predict/batch", response_model=list[Prediction])
async def predict_batch(body: BatchIn, request: Request):
    return [predict_fixture(request.app, f) for f in body.fixtures]

# httpx doesn't run lifespan events, so enter the lifespan ourselves (a real server does this for you)
async with app.router.lifespan_context(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        print((await client.get("/health")).json())
        print((await client.post("/predict", json={"home": "Fairhaven FC", "away": "Lakeside Rangers"})).json())
        print((await client.post("/predict", json={"home": "Fairhaven FC", "away": "Real Madrid"})).json())
        print("GET:", (await client.get("/predict", params={"home": "Fairhaven FC", "away": "Lakeside Rangers"})).status_code)
        batch = await client.post("/predict/batch", json={"fixtures": [
            {"home": "Ashford City", "away": "Bramley Rovers"}, {"home": "Oakvale Rovers", "away": "Kingsport United"}]})
        for p in batch.json():
            print(p["home"], "v", p["away"], p["probabilities"])
print("logged predictions:", len(PREDICTION_LOG))
```

Things to notice:

- **One load, many requests.** Loading a model can take seconds; doing it per request would make every prediction slow.
- **The version travels with every prediction.** When you deploy a retrained model, you can tell which version produced which prediction, which is essential for monitoring and debugging.
- **Domain errors are HTTP errors**: an unknown team is a 404 with a clear message, not a crash.
- **Predicting is a `POST`**, with the fixture in a JSON body, because every prediction writes to the log. A `GET` must be safe to repeat: browsers prefetch links, caches replay them and crawlers follow them, and each would add rows to a log you'll later use to evaluate the model. The `GET` above gets 405 Method Not Allowed.
- **The batch endpoint caps its size** (`max_length=100`), so one request can't tie up the server.
- **Logging happens after the response**: `BackgroundTasks` runs once the response is sent, so the client doesn't wait. It's fine for a list in a demo, but it's lost if the process stops first. The companion project writes the log row in the same transaction as the request instead, and anything that must survive a restart belongs in a job queue ([Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks)). Then compare predictions with results later.

## Keeping the server responsive

FastAPI runs `async def` endpoints on a single **event loop**. While one runs CPU-heavy code (a big model, a large batch), nothing else on that worker can proceed. Options, from simplest:

- Keep inference fast: small models, vectorised batch predictions.
- On a real server, declare CPU-bound endpoints with plain **`def`**: FastAPI runs those in a thread pool, so the event loop stays free. (The browser runner has no threads, which is why this course writes `async def` throughout.)
- Run several worker processes (`uvicorn main:app --workers 4`, or several containers), so one slow request doesn't block everyone.
- For long jobs (retraining, large backtests), don't make the client wait: accept the job, return **202 Accepted** with a job id, process it with a task queue, and let the client poll for the result, as [Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks) builds.

## Other model types

The serving pattern doesn't change; only the loading and predicting lines do:

```python static
# scikit-learn pipeline (preprocessing included)
pipeline = joblib.load("model.joblib")
probs = pipeline.predict_proba(pd.DataFrame([features.model_dump()]))[0]

# PyTorch (Phase 7): rebuild the architecture, load the weights, switch to eval mode
model = FashionNet()
model.load_state_dict(torch.load("fashion_net.pt", map_location="cpu"))
model.eval()
with torch.no_grad():
    probs = torch.softmax(model(batch), dim=1)
```

For very high traffic or large neural networks, dedicated model servers can help: NVIDIA Triton Inference Server, BentoML or LitServe for general models, vLLM for large language models (Phase 9), or exporting to ONNX and serving with ONNX Runtime, which is fast on CPUs and keeps PyTorch out of the image. You'll still see TorchServe in older tutorials; its repository was archived in August 2025 and it gets no security fixes, so don't start new projects on it. For most projects, though, a FastAPI service like this one handles far more traffic than they ever see.

## Only load model files you trust

`joblib.load`, like `pickle.load` underneath it, doesn't just read data: a pickle file can tell Python to call any function while it's being loaded. Phases 5 and 6 warned about this when saving models; it matters even more in a server, which loads whatever file its configuration points at. This harmless file shows the mechanism:

```python
import joblib

class NotAModel:
    def __reduce__(self):                    # pickle asks objects how to rebuild themselves...
        return (print, ("this ran while the file was loading: it could have been any command",))

joblib.dump({"model": NotAModel(), "version": "totally-safe-1.0"}, "suspicious.joblib")
bundle = joblib.load("suspicious.joblib")    # ...and calls whatever they answer
print("loaded:", bundle)
```

So a model file is code, and must be treated like code:

- **Only load files your own pipeline produced**, from storage only your pipeline can write to. Never load a model a user uploaded, or one downloaded from a forum, with `joblib` or `pickle`.
- **Record the file's SHA-256 hash** when training produces it (in the model registry, or the deploy configuration), and check it before loading, so a swapped or corrupted file is refused:

```python
import hashlib

import joblib

def sha256_of(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def load_verified(path, expected_sha256):
    actual = sha256_of(path)
    if actual != expected_sha256:
        raise RuntimeError(f"{path} has hash {actual[:12]}..., expected {expected_sha256[:12]}...: refusing to load it")
    return joblib.load(path)

joblib.dump({"weights": [0.12, -0.4], "version": "poisson-2025.1"}, "model.joblib")
EXPECTED = sha256_of("model.joblib")                   # recorded by the training pipeline
print(load_verified("model.joblib", EXPECTED)["version"])

joblib.dump({"weights": [9.9, 9.9], "version": "poisson-2025.1"}, "model.joblib")   # someone replaces the file
try:
    load_verified("model.joblib", EXPECTED)
except RuntimeError as e:
    print(e)
```

- **Prefer formats that can't run code** where they exist: ONNX for many model types, `safetensors` for neural network weights, and `skops.io` for scikit-learn models (it refuses types you haven't approved). PyTorch's `torch.load` only loads plain weights by default since version 2.6 (`weights_only=True`); don't turn that off for files you didn't make.

## Releasing a new model safely: shadow and canary

You've retrained the model. It scored better offline, but offline evaluation used old data and your own pipeline; live traffic can differ, and a bug in feature code shows up only there. Replacing the old model for everyone at once bets every user on the new one. Two standard techniques reduce the bet:

- **Shadow deployment**: the new model runs on real requests alongside the old one, but its answers are only logged, never returned. You compare the two on live traffic (and, once results are known, on accuracy) with no risk to users. The cost is running both models.
- **Canary release**: a small share of traffic (1%, then 10%, then 50%) gets the new model's answers, while you watch errors, latency and prediction quality. If anything looks wrong, you send that share back to the old model. Route by a **stable key**, such as a hash of the client id, so each client consistently sees one version rather than flipping between them on every request.

The cell trains the current model on matches up to the start of the last two months, and a candidate with a stronger weighting towards recent matches. The last two months play the part of live traffic: both models predict every match (the candidate in shadow), and when the results come in, the shadow log says which was better. Then a canary sends about 10% of clients to the candidate:

```python
import hashlib

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import PoissonRegressor

matches = pd.read_csv("data/matches.csv", parse_dates=["Date"]).sort_values("Date")
cutoff = matches["Date"].max() - pd.Timedelta(days=60)
history, live = matches[matches["Date"] < cutoff], matches[matches["Date"] >= cutoff]
teams = sorted(matches["HomeTeam"].unique())
idx = {t: i for i, t in enumerate(teams)}

def design(home, away):
    n, T = len(home), len(teams)
    h, a, rows = home.map(idx).to_numpy(), away.map(idx).to_numpy(), np.arange(len(home))
    X_home, X_away = np.zeros((n, 2 * T + 1)), np.zeros((n, 2 * T + 1))
    X_home[rows, h] = 1; X_home[rows, T + a] = 1; X_home[:, -1] = 1
    X_away[rows, a] = 1; X_away[rows, T + h] = 1
    return X_home, X_away

def train(decay):
    X_home, X_away = design(history["HomeTeam"], history["AwayTeam"])
    w = np.exp(-decay * (history["Date"].max() - history["Date"]).dt.days.to_numpy())
    return PoissonRegressor(alpha=1e-3, max_iter=1000).fit(
        np.vstack([X_home, X_away]), np.concatenate([history["FTHG"], history["FTAG"]]), sample_weight=np.concatenate([w, w]))

def outcome_probs(model, frame):
    X_home, X_away = design(frame["HomeTeam"], frame["AwayTeam"])
    goals = np.arange(11)
    probs = []
    for lh, la in zip(model.predict(X_home), model.predict(X_away)):
        grid = np.outer(stats.poisson(lh).pmf(goals), stats.poisson(la).pmf(goals))
        grid /= grid.sum()
        probs.append([np.tril(grid, -1).sum(), np.trace(grid), np.triu(grid, 1).sum()])
    return np.array(probs)

current, candidate = train(decay=0.004), train(decay=0.012)

# Shadow: every live request is answered by the current model; the candidate's answer is only logged
served, shadow = outcome_probs(current, live), outcome_probs(candidate, live)
actual = live["FTR"].map({"H": 0, "D": 1, "A": 2}).to_numpy()
log_loss = lambda p: -np.mean(np.log(p[np.arange(len(p)), actual]))
print(f"{len(live)} live matches. Shadow log, once the results are in:")
print(f"  current   log loss {log_loss(served):.4f}")
print(f"  candidate log loss {log_loss(shadow):.4f}")
print(f"  biggest disagreement on a home win: {np.abs(served[:, 0] - shadow[:, 0]).max():.3f}")

# Canary: a stable share of clients gets the candidate
def version_for(client_id, canary_percent, salt="poisson-2025.2"):
    bucket = int(hashlib.sha256(f"{salt}:{client_id}".encode()).hexdigest(), 16) % 100
    return "candidate" if bucket < canary_percent else "current"

clients = [f"key:{i:04x}" for i in range(2000)]
share = np.mean([version_for(c, 10) == "candidate" for c in clients])
print(f"\ncanary at 10%: {share:.1%} of 2,000 clients get the candidate")
print("the same client always gets the same version:", {version_for("key:0042", 10) for _ in range(5)})
```

How to read the result matters as much as the mechanism. On these 90 matches the candidate did slightly *worse* than the current model (1.042 against 1.034), so it shouldn't be promoted on this evidence; but a difference that small over 90 matches could easily be noise either way, and [Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests) covers how much data a real decision needs. That's normal: shadow and canary stages mostly exist to catch the *big* problems quickly (a broken feature, a crash on a team the training data never saw, doubled latency), while the slower question "is it better?" is answered as results accumulate. The salt in the routing hash is the new version's name, so each release picks a different 10% of clients rather than putting the same unlucky clients first every time.

The deployment side, routing traffic between two running versions and rolling back, is in [Configuration, logging and deployment](/learn/backend/deployment), and the dashboards to watch during a canary are in [Observability](/learn/backend/observability).

## Common mistakes

- **Loading the model per request**, which makes every prediction slow.
- **Loading model files from anywhere**: a pickle is code.
- **Predicting with `GET`** when the prediction is logged, so prefetchers and caches corrupt the log.
- **Features computed differently in training and serving.** Share the code, as the companion project's `design_rows` does.
- **No version on predictions**, so after a retrain nobody can tell which model said what.
- **Replacing the model for everyone at once**, with no shadow or canary stage and no quick way back.
- **Heavy inference inside `async def`** on a real server, blocking every other request on that worker.

## How it's done at work

Training pipelines write a model file, its hash, its metrics and the data it was trained on to a **model registry** (MLflow's is common; cloud platforms have their own). The serving service loads a specific registered version at startup, refuses files whose hash doesn't match, returns the version with every prediction, and logs inputs and outputs for monitoring. New versions go through shadow, then a canary, with automatic rollback if error rates or latency cross a threshold, before taking all traffic. Simple models are served from the application itself, as here; large neural networks go to a dedicated model server on GPUs, with the API calling it. Reviewers check where model files come from, that training and serving share feature code, that inputs are validated and batches capped, and that there is a way back.

## Practice

:::exercise serve-predict A prediction endpoint
A fitted logistic regression is provided as `MODEL`; it predicts the probability of a home win from two features: `elo_diff` (home Elo minus away Elo) and `form_diff` (home form minus away form). Create `app` with `POST /predict` that accepts a JSON body with `elo_diff` (a float between -800 and 800) and `form_diff` (a float between -3 and 3), and returns `{"p_home_win": <probability rounded to 4 places>, "model_version": MODEL_VERSION}`.

@@starter
import numpy as np
from fastapi import FastAPI
from pydantic import BaseModel, Field
from sklearn.linear_model import LogisticRegression

rng = np.random.default_rng(0)
X = np.column_stack([rng.normal(0, 200, 500), rng.normal(0, 1, 500)])
y = (rng.random(500) < 1 / (1 + np.exp(-(0.004 * X[:, 0] + 0.3 * X[:, 1] + 0.3)))).astype(int)
MODEL = LogisticRegression().fit(X, y)
MODEL_VERSION = "logreg-1.0"

app = FastAPI()

@@solution
import numpy as np
from fastapi import FastAPI
from pydantic import BaseModel, Field
from sklearn.linear_model import LogisticRegression

rng = np.random.default_rng(0)
X = np.column_stack([rng.normal(0, 200, 500), rng.normal(0, 1, 500)])
y = (rng.random(500) < 1 / (1 + np.exp(-(0.004 * X[:, 0] + 0.3 * X[:, 1] + 0.3)))).astype(int)
MODEL = LogisticRegression().fit(X, y)
MODEL_VERSION = "logreg-1.0"

app = FastAPI()

class Features(BaseModel):
    elo_diff: float = Field(ge=-800, le=800)
    form_diff: float = Field(ge=-3, le=3)

@app.post("/predict")
async def predict(features: Features):
    p = MODEL.predict_proba([[features.elo_diff, features.form_diff]])[0, 1]
    return {"p_home_win": round(float(p), 4), "model_version": MODEL_VERSION}

@@tests
import httpx

async def post(body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        return await client.post("/predict", json=body)

async def test_prediction():
    """Matches the model's own probability"""
    r = await post({"elo_diff": 120, "form_diff": 0.5})
    assert r.status_code == 200
    expected = round(float(MODEL.predict_proba([[120, 0.5]])[0, 1]), 4)
    assert r.json() == {"p_home_win": expected, "model_version": "logreg-1.0"}

async def test_validation():
    """Out-of-range or missing features are rejected"""
    assert (await post({"elo_diff": 5000, "form_diff": 0})).status_code == 422
    assert (await post({"elo_diff": 0, "form_diff": 9})).status_code == 422
    assert (await post({"elo_diff": 0})).status_code == 422
:::

:::exercise serve-lifespan Load the model at startup
The starter saves a model bundle to `"bundle.joblib"`. Write a `lifespan` function (decorated with `@asynccontextmanager`) that loads the bundle with `joblib.load` and stores it as `app.state.bundle` before yielding. Create `app = FastAPI(lifespan=lifespan)` with `GET /health` returning `{"status": "ok", "model_version": <the bundle's "version">}`. Each time you load the bundle, add 1 to `LOADS["count"]`, so the tests can check it's loaded only once.

@@starter
from contextlib import asynccontextmanager

import joblib
from fastapi import FastAPI, Request

joblib.dump({"version": "poisson-2025.1", "weights": [0.1, 0.2]}, "bundle.joblib")
LOADS = {"count": 0}

@@solution
from contextlib import asynccontextmanager

import joblib
from fastapi import FastAPI, Request

joblib.dump({"version": "poisson-2025.1", "weights": [0.1, 0.2]}, "bundle.joblib")
LOADS = {"count": 0}

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.bundle = joblib.load("bundle.joblib")
    LOADS["count"] += 1
    yield

app = FastAPI(lifespan=lifespan)

@app.get("/health")
async def health(request: Request):
    return {"status": "ok", "model_version": request.app.state.bundle["version"]}

@@tests
import httpx

async def test_loaded_once():
    """Loaded at startup, once, however many requests arrive"""
    before = LOADS["count"]
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            for _ in range(3):
                r = await client.get("/health")
                assert r.status_code == 200
                assert r.json() == {"status": "ok", "model_version": "poisson-2025.1"}
    assert LOADS["count"] == before + 1
:::

:::exercise canary-routing Route a canary by client
An insurer is releasing a new pricing model to a share of its broker partners. Write `version_for(client_id, canary_percent, release)` that returns `"candidate"` or `"current"`:

- Hash `f"{release}:{client_id}"` with SHA-256, turn the hex digest into an integer, and take it modulo 100 to get a bucket from 0 to 99.
- The client gets `"candidate"` if its bucket is **below** `canary_percent`, otherwise `"current"`.

So the same client always gets the same answer for a release, 0% sends nobody to the candidate, 100% sends everybody, and raising the percentage only ever *adds* clients to the canary.

@@starter
import random

def version_for(client_id, canary_percent, release):
    return "candidate" if random.random() * 100 < canary_percent else "current"

@@solution
import hashlib

def version_for(client_id, canary_percent, release):
    bucket = int(hashlib.sha256(f"{release}:{client_id}".encode()).hexdigest(), 16) % 100
    return "candidate" if bucket < canary_percent else "current"

@@tests
import hashlib

CLIENTS = [f"broker-{i}" for i in range(3000)]

def test_sticky():
    """The same client gets the same version every time"""
    for c in CLIENTS[:50]:
        assert len({version_for(c, 25, "pricing-7") for _ in range(5)}) == 1

def test_share():
    """About the requested share of clients get the candidate"""
    share = sum(version_for(c, 10, "pricing-7") == "candidate" for c in CLIENTS) / len(CLIENTS)
    assert 0.08 < share < 0.12, share

def test_extremes():
    """0% sends nobody, 100% sends everybody"""
    assert all(version_for(c, 0, "pricing-7") == "current" for c in CLIENTS[:200])
    assert all(version_for(c, 100, "pricing-7") == "candidate" for c in CLIENTS[:200])

def test_raising_the_percentage_only_adds_clients():
    """Everyone in the 5% canary is still in it at 20%"""
    at5 = {c for c in CLIENTS if version_for(c, 5, "pricing-7") == "candidate"}
    at20 = {c for c in CLIENTS if version_for(c, 20, "pricing-7") == "candidate"}
    assert at5 and at5 <= at20 and len(at20) > len(at5)

def test_exact_bucket():
    """The bucket is the SHA-256 of 'release:client' modulo 100"""
    bucket = int(hashlib.sha256(b"pricing-7:broker-42").hexdigest(), 16) % 100
    assert version_for("broker-42", bucket + 1, "pricing-7") == "candidate"
    assert version_for("broker-42", bucket, "pricing-7") == "current"

def test_release_reshuffles():
    """A different release name picks a different set of clients"""
    a = {c for c in CLIENTS if version_for(c, 10, "pricing-7") == "candidate"}
    b = {c for c in CLIENTS if version_for(c, 10, "pricing-8") == "candidate"}
    assert a != b

@@hint
`hashlib.sha256(text.encode()).hexdigest()` is a hex string; `int(that, 16)` turns it into a (very large) integer.
:::

:::exercise verified-load Refuse a model file that's been changed
Write `load_model(path, expected_sha256)` that computes the SHA-256 of the file's **bytes** and raises `ValueError` if it doesn't equal `expected_sha256` (compare in lower case, so an upper-case hash from a config file still works), **without unpickling the file first**. If it matches, return `joblib.load(path)`.

@@starter
import hashlib

import joblib

def load_model(path, expected_sha256):
    model = joblib.load(path)
    return model

@@solution
import hashlib

import joblib

def load_model(path, expected_sha256):
    with open(path, "rb") as f:
        actual = hashlib.sha256(f.read()).hexdigest()
    if actual != expected_sha256.lower():
        raise ValueError(f"hash mismatch for {path}")
    return joblib.load(path)

@@tests
import hashlib

import joblib

def _digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

def test_good_file_loads():
    """A file with the expected hash loads, including an upper-case hash"""
    joblib.dump({"version": "risk-3"}, "risk.joblib")
    assert load_model("risk.joblib", _digest("risk.joblib"))["version"] == "risk-3"
    assert load_model("risk.joblib", _digest("risk.joblib").upper())["version"] == "risk-3"

def test_changed_file_refused():
    """A replaced file raises ValueError"""
    joblib.dump({"version": "risk-3"}, "risk.joblib")
    expected = _digest("risk.joblib")
    joblib.dump({"version": "risk-3", "tampered": True}, "risk.joblib")
    try:
        load_model("risk.joblib", expected)
    except ValueError:
        return
    raise AssertionError("a changed file should raise ValueError")

LOADED = []

class Trap:
    def __reduce__(self):
        return (LOADED.append, ("unpickled",))

def test_checks_before_unpickling():
    """A file with the wrong hash is never unpickled"""
    LOADED.clear()
    joblib.dump({"model": Trap()}, "trap.joblib")
    try:
        load_model("trap.joblib", "0" * 64)
    except ValueError:
        pass
    assert LOADED == [], "the file was unpickled before its hash was checked: its code already ran"

@@hint
Read the bytes with `open(path, "rb")` and hash them with `hashlib.sha256(...).hexdigest()`. Only call `joblib.load` after the comparison passes.
:::

:::quiz serve-quiz Check your judgement
? Why load the model in a lifespan handler instead of inside the endpoint?
- [x] Loading is slow, so do it once at startup rather than on every request
- [ ] Endpoints can't open files
- [ ] It makes the model more accurate
> Every request then reuses the model already in memory.

? Why include the model version in every prediction response?
- [x] So you can trace any prediction back to the model that made it after retraining
- [ ] Clients need it to compute the probabilities
- [ ] HTTP requires it
> Essential for monitoring, debugging and comparing model versions.

? A client sends 50,000 fixtures in one batch request. What's the best protection?
- [x] Cap the batch size in the input model (e.g. `max_length=100`)
- [ ] Process them all and hope
- [ ] Restart the server when it slows down
> Validation limits keep one request from monopolising the server.

? A retraining job takes 20 minutes. How should the API handle a request to start it?
- [x] Return 202 Accepted with a job id, run the job in a task queue, and let clients poll for the result
- [ ] Keep the HTTP request open for 20 minutes
- [ ] Run it inside the endpoint with `async def`
> Long work belongs outside the request–response cycle.
? A partner offers you their fine-tuned model as a `.joblib` file to save you training time. What's the concern?
- [x] Loading a joblib or pickle file can run arbitrary code, so it's as risky as running their script
- [ ] It might be slower than your own model
- [ ] joblib files can't be shared between machines
> Prefer a format that can't run code (ONNX, safetensors, skops), or retrain from their data in your own pipeline.

? You want to know whether a retrained model behaves well on real traffic, without any user seeing its answers. Which technique fits?
- [ ] A canary release at 10%
- [x] A shadow deployment: run it on live requests and log its answers alongside the current model's
- [ ] Replace the model and roll back if there are complaints
- [ ] An offline evaluation on last season's data
> A shadow sees real inputs with no risk. A canary shows the new answers to some users, so it comes after.

? A canary sends each request to the new model with probability 10%. What's the problem?
- [ ] 10% is too small to learn anything
- [x] The same client flips between versions from one request to the next; route by a hash of a stable id so each client sees one version
- [ ] Random numbers are too slow
- [ ] Nothing
> Consistent routing gives each client a coherent experience and makes problems traceable to one version.
:::

## What's next

The model is served. [Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks) moves slow work, such as retraining, out of the request, and makes work triggered by other systems happen exactly once in effect.
