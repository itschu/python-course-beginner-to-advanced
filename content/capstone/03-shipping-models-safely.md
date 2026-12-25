---
title: "Shipping models safely: CI, gates, canaries and rollback"
summary: Release model changes the way good teams release code - continuous integration for code, data and models, promotion gates, a registry with aliases, container builds, training/serving skew tests, shadow and canary stages with automatic rollback, feature stores, Kubernetes and Terraform at reading level, and what it all costs.
minutes: 90
kind: lesson
---

A card issuer retrains its fraud model every month. The new version scores better offline, so on a Friday afternoon someone copies the file to the server and restarts the service. By Monday the fraud team has noticed two things: card-not-present fraud is getting through that the old model used to stop, and the call centre is busier than usual with customers whose late-night grocery shopping was declined. Nothing crashed. Nobody can say exactly which model was running on Saturday, what data it was trained on, or how to put the old one back without retraining it.

That's a composite of ordinary failures, not one company's story, and every piece of it is preventable. You've already met the pieces separately: tests ([Testing with pytest](/learn/professional-python/testing-with-pytest)), a registry with aliases and a skew test ([Experiment tracking, saving models and monitoring](/learn/applied-ml/experiments-and-monitoring)), shadow and canary routing ([Serving machine learning models](/learn/backend/serving-ml-models)), containers and rollbacks ([Configuration, logging and deployment](/learn/backend/deployment)), metrics and SLOs ([Observability](/learn/backend/observability)) and scheduled jobs ([Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks)). This lesson joins them into one release process, and adds the parts that are specific to models: **quality gates** that decide whether a model may ship, **skew tests** that check the live service computes what training computed, and **canary decisions** that roll back automatically.

The rule behind all of it: **a model release is a code release**. It should be reviewed, tested, reproducible, gradual and reversible.

## What can change, and what checks each

An ordinary service changes when its code changes. A model service changes when any of three things change, and each needs its own checks:

| What changed | Example | Checked by | When |
| --- | --- | --- | --- |
| **Code** | A new feature function; a library upgrade | Unit tests, type checks, behaviour tests, skew tests | Every pull request |
| **Data** | A new month of transactions; an upstream column renamed | Data contracts (schema, ranges, volumes), label maturity checks | Every training run, and every batch scored |
| **Model** | A retrain on fresh data; new hyperparameters | Quality gates against the champion, slice checks, behaviour tests | Before a version may be promoted |

Classic CI only handles the first row. The second and third are why ML teams talk about CI for **data, code and models**, and why the release of a model is usually triggered by a schedule (monthly retrain) or by new data, not only by a commit.

A useful checklist for what "tested" means in ML is Google's *ML Test Score* rubric (Breck et al., 2017), which scores a system on tests for features and data, model development, infrastructure and monitoring. You don't need all 28 of its tests to start; you need the handful below, automated, so that nobody has to remember them on a Friday afternoon.

## Behaviour tests: what the model must and mustn't do

Accuracy on a test set tells you a model is good on average. It doesn't tell you that a model still behaves sensibly in the cases people care about. **Behaviour tests**, popularised for NLP by the CheckList paper (Ribeiro et al., 2020), check that directly. Three kinds work for almost any model:

- **Minimum functionality**: obvious cases get obvious answers. A textbook fraud pattern scores high; a £12 contactless grocery payment at lunchtime doesn't.
- **Invariance**: changing something irrelevant doesn't change the score. An identifier, the order of rows in a batch.
- **Directional expectations**: changing one input in a known direction moves the score that way. A payment from a new device shouldn't look *safer* than the same payment from a known one.

They run in seconds, so they belong in CI. This cell trains the issuer's current model (the **champion**, trained on January and February 2025) and a retrained **candidate** (January to March, with one extra feature: whether the payment was made between midnight and 6 a.m.), using the course's synthetic card data, then runs the same behaviour tests on both:

```python
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

tx = pd.read_csv("data/transactions.csv", parse_dates=["txn_ts", "chargeback_date"])

def add_features(df):
    """The feature code shared by training and (later) the skew test. txn_ts is UK local time."""
    df = df.copy()
    df["log_amount"] = np.log1p(df["amount_pence"])
    df["amount_vs_usual"] = df["log_amount"] - np.log1p(df["avg_amount_90d_pence"].fillna(df["amount_pence"]))
    df["log_minutes_since"] = np.log1p(df["minutes_since_last"].fillna(60 * 24 * 90))
    df["night"] = (df["txn_ts"].dt.hour < 6).astype(int)
    return df

BASE = ["log_amount", "amount_vs_usual", "log_minutes_since", "txns_last_24h", "new_device", "country_mismatch"]
CATEGORICAL = ["merchant_category", "channel"]

def fit(train, numeric):
    prep = ColumnTransformer([("num", StandardScaler(), numeric), ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL)])
    model = make_pipeline(prep, LogisticRegression(max_iter=2000)).fit(train[numeric + CATEGORICAL], train["is_fraud"])
    model.features = numeric + CATEGORICAL
    return model

tx = add_features(tx)
champion = fit(tx[tx["txn_ts"] < "2025-03-01"], BASE)
candidate = fit(tx[tx["txn_ts"] < "2025-04-01"], BASE + ["night"])

def payment(**changes):
    """A typical daytime contactless grocery payment by a regular customer, with some fields changed."""
    row = {"txn_ts": pd.Timestamp("2025-04-10 12:30"), "amount_pence": 1200, "avg_amount_90d_pence": 1500.0,
           "minutes_since_last": 600.0, "txns_last_24h": 2, "new_device": 0, "country_mismatch": 0,
           "merchant_category": "grocery", "channel": "contactless"}
    return add_features(pd.DataFrame([row | changes]))

def score(model, frame):
    return model.predict_proba(frame[model.features])[:, 1]

def behaviour_tests(model, alert_threshold):
    textbook_fraud = payment(txn_ts=pd.Timestamp("2025-04-10 03:10"), amount_pence=45000, merchant_category="gift_cards",
                             channel="online", new_device=1, country_mismatch=1, txns_last_24h=4, minutes_since_last=6.0)
    online = payment(channel="online", merchant_category="electronics", amount_pence=30000)
    return {
        "textbook fraud is flagged": score(model, textbook_fraud)[0] > alert_threshold,
        "everyday grocery payment is not flagged": score(model, payment())[0] < alert_threshold,
        "a new device never lowers the score": score(model, online.assign(new_device=1))[0] >= score(model, online)[0],
        "a country mismatch never lowers the score": score(model, online.assign(country_mismatch=1))[0] >= score(model, online)[0],
        "row order doesn't matter": np.allclose(score(model, pd.concat([online, textbook_fraud]))[::-1],
                                                score(model, pd.concat([textbook_fraud, online]))),
    }

april = tx[(tx["txn_ts"] >= "2025-04-01") & (tx["txn_ts"] < "2025-05-01")]
for name, model in [("champion", champion), ("candidate", candidate)]:
    threshold = np.quantile(score(model, april), 0.99)        # the fraud team reviews the top 1% of payments
    results = behaviour_tests(model, threshold)
    print(f"{name}: {sum(results.values())}/{len(results)} behaviour tests pass")
    for test, passed in results.items():
        if not passed:
            print(f"   FAILED: {test}")
```

Both models pass. That's what you want to see most of the time; the value of these tests is the day one fails, and they cost almost nothing to keep. Notice the threshold is the score that puts a payment in the top 1%, because that's the decision the fraud team actually makes: "review it or not". A test written against a raw probability like 0.5 would be meaningless for a model whose scores are mostly below 0.01.

Behaviour tests encode what the **domain** says must be true. Write them with the people who use the model (fraud analysts, underwriters, nurses), not just from the data, and add one every time a bug is found in production, the same way you'd add a regression test for code.

## Quality gates: may this version ship?

A **quality gate** is an automated rule that decides whether a candidate model can be promoted. It runs in CI after training, compares the candidate with the champion **on the same held-out data**, and either passes or fails with reasons. A gate turns "it looks better" into a written, repeatable decision.

A good gate checks several kinds of thing:

| Check | Why | Example rule |
| --- | --- | --- |
| **Contract** | Every feature the model uses must exist at prediction time, in the serving schema | `set(model.features) <= SERVING_FEATURES` |
| **Absolute floor** | Never ship something useless, even if the champion was worse | Average precision at least 0.5 |
| **No regression** | Don't ship a model that's worse than what's running | Paired-bootstrap interval for (candidate − champion) not entirely below −0.01 |
| **Slices** | Averages hide groups that got worse | No slice with enough positives drops by more than 0.05 |
| **Too good to be true** | A sudden huge jump is more often a leak than a breakthrough | An improvement over 0.2 needs a person to sign it off |
| **Behaviour** | The tests above | All pass |
| **Operational** | It must fit the service | p95 latency within budget; model file under a size limit |

Two details make the comparison honest. First, both models are scored on a **holdout neither was trained on**: here, April. Second, fraud **labels arrive late**: a fraud is only known when the cardholder disputes it, a median of about two weeks later in this data. So the gate uses the labels as they were known on the day it runs (31 May), not the final truth. Anything else would be using information the real gate couldn't have had. (The delay is why [Experiment tracking, saving models and monitoring](/learn/applied-ml/experiments-and-monitoring) evaluates only weeks whose labels have matured.)

This cell gates two candidates: the retrained model from above, and a "too good" one that someone built with an extra column, `reported`, which says whether a chargeback was ever filed. That column is the label in disguise: it doesn't exist when a payment is being scored.

```python
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

tx = pd.read_csv("data/transactions.csv", parse_dates=["txn_ts", "chargeback_date"])
tx["log_amount"] = np.log1p(tx["amount_pence"])
tx["amount_vs_usual"] = tx["log_amount"] - np.log1p(tx["avg_amount_90d_pence"].fillna(tx["amount_pence"]))
tx["log_minutes_since"] = np.log1p(tx["minutes_since_last"].fillna(60 * 24 * 90))
tx["night"] = (tx["txn_ts"].dt.hour < 6).astype(int)
tx["reported"] = tx["chargeback_date"].notna().astype(int)              # the leak: known only after the event

GATE_DAY = pd.Timestamp("2025-05-31")
tx["label"] = ((tx["is_fraud"] == 1) & (tx["chargeback_date"] <= GATE_DAY)).astype(int)   # labels known on gate day

BASE = ["log_amount", "amount_vs_usual", "log_minutes_since", "txns_last_24h", "new_device", "country_mismatch"]
CATEGORICAL = ["merchant_category", "channel"]
SERVING_FEATURES = set(BASE + ["night"] + CATEGORICAL)       # what the live service can compute at payment time

def fit(train, numeric):
    prep = ColumnTransformer([("num", StandardScaler(), numeric), ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL)])
    model = make_pipeline(prep, LogisticRegression(max_iter=2000)).fit(train[numeric + CATEGORICAL], train["label"])
    model.features = numeric + CATEGORICAL
    return model

before = lambda day: tx[tx["txn_ts"] < day]
champion = fit(before("2025-03-01"), BASE)
candidates = {"retrained + night": fit(before("2025-04-01"), BASE + ["night"]),
              "with 'reported'": fit(before("2025-04-01"), BASE + ["night", "reported"])}
holdout = tx[(tx["txn_ts"] >= "2025-04-01") & (tx["txn_ts"] < "2025-05-01")].reset_index(drop=True)
y = holdout["label"].to_numpy()
print(f"holdout: {len(holdout):,} payments, {y.sum()} frauds known by {GATE_DAY.date()} "
      f"(of {holdout['is_fraud'].sum()} eventually reported)")

def scores(model):
    return model.predict_proba(holdout[model.features])[:, 1]

def gate(candidate, champion, n_boot=400, seed=0):
    reasons, notes = [], []
    unknown = set(candidate.features) - SERVING_FEATURES
    if unknown:
        reasons.append(f"contract: {sorted(unknown)} not available at prediction time")
    new, old = scores(candidate), scores(champion)
    ap_new, ap_old = average_precision_score(y, new), average_precision_score(y, old)
    if ap_new < 0.5:
        reasons.append(f"floor: average precision {ap_new:.3f} < 0.5")
    rng = np.random.default_rng(seed)
    diffs = []
    for _ in range(n_boot):                                         # paired bootstrap: same rows for both models
        i = rng.integers(0, len(y), len(y))
        diffs.append(average_precision_score(y[i], new[i]) - average_precision_score(y[i], old[i]))
    low, high = np.percentile(diffs, [2.5, 97.5])
    if high < -0.01:
        reasons.append(f"regression: AP difference {ap_new - ap_old:+.3f} ({low:+.3f} to {high:+.3f})")
    if ap_new - ap_old > 0.2:
        reasons.append(f"too good to be true: AP up {ap_new - ap_old:+.3f}; needs a person to sign off")
    for name, mask in [("online", holdout["channel"] == "online"), ("in person", holdout["channel"] != "online"),
                       ("under £100", holdout["amount_pence"] < 10_000), ("£100 or more", holdout["amount_pence"] >= 10_000)]:
        m = mask.to_numpy()
        if y[m].sum() < 20:
            notes.append(f"slice {name}: only {y[m].sum()} frauds, too few to judge")
            continue
        drop = average_precision_score(y[m], old[m]) - average_precision_score(y[m], new[m])
        if drop > 0.05:
            reasons.append(f"slice {name}: AP down {drop:.3f}")
    summary = f"AP {ap_old:.3f} -> {ap_new:.3f}, difference 95% CI {low:+.3f} to {high:+.3f}"
    return (not reasons), summary, reasons, notes

for name, model in candidates.items():
    passed, summary, reasons, notes = gate(model, champion)
    print(f"{name}: {'PASS' if passed else 'FAIL'}  ({summary})")
    for reason in reasons:
        print(f"   - {reason}")
    for note in notes:
        print(f"   note: {note}")
```

The retrained candidate passes: its average precision on April is clearly higher than the champion's (0.738 against 0.653), and the paired-bootstrap interval for the difference is entirely above zero. Notice the note, though: in-person payments had no fraud reported in April at all, so the gate can't say anything about them. The gate reports that rather than hiding it, because it's a gap a reviewer should see: if stolen physical cards start being used in shops, this holdout has no way to show how either model copes.

The leaky candidate fails twice over, and either reason alone would stop it. The **contract** check is the important one: it fails before any metric is computed, because `reported` isn't something the service can know when a card is being used. The "too good to be true" rule is the backstop for leaks the contract doesn't know about. A jump of that size on a mature problem is almost never real.

Keep the rules in a file in the repository, reviewed like code, and change them deliberately. A gate that the team relaxes whenever a model fails it is just a delay.

## The pipeline: CI for code, data and models

Here is how those checks fit into continuous integration, as a GitHub Actions workflow. It's static: Actions runs on GitHub's servers, not in your browser. The structure is what matters; adapt the commands to your project.

```yaml
# .github/workflows/model-ci.yml
name: model CI
on:
  pull_request:
  push:
    branches: [main]
  schedule:
    - cron: "0 5 1 * *"             # 05:00 UTC on the 1st of each month: the monthly retrain
  workflow_dispatch: {}              # plus a manual "Run workflow" button

permissions:
  contents: read
  packages: write                    # to push the container image to GitHub's registry

concurrency:                         # a newer run on the same branch cancels an older one
  group: model-ci-${{ github.ref }}
  cancel-in-progress: true

jobs:
  test:                              # code: fast, on every pull request
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: astral-sh/setup-uv@v10.4.2
      - run: uv sync --locked        # fail if uv.lock is out of date
      - run: uv run ruff check .
      - run: uv run pytest tests/unit tests/behaviour tests/skew

  gate:                              # data and model: train, then gate against the champion
    needs: test
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: astral-sh/setup-uv@v10.4.2
      - run: uv sync --locked
      - run: uv run python -m fraud.check_data --snapshot latest          # contract, volumes, label maturity
      - run: uv run python -m fraud.train --snapshot latest --out artifacts/
      - run: uv run python -m fraud.gate --candidate artifacts/ --against champion --report gate.md
        env:
          MLFLOW_TRACKING_URI: ${{ secrets.MLFLOW_TRACKING_URI }}
      - run: cat gate.md >> "$GITHUB_STEP_SUMMARY"                         # the gate report on the run's page
      - if: github.ref == 'refs/heads/main'
        run: uv run python -m fraud.register --from artifacts/ --alias challenger
        env:
          MLFLOW_TRACKING_URI: ${{ secrets.MLFLOW_TRACKING_URI }}

  image:                             # the service: one image per commit, tagged with the commit
    needs: gate
    if: github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - run: echo "${{ secrets.GITHUB_TOKEN }}" | docker login ghcr.io -u "${{ github.actor }}" --password-stdin
      - run: docker build -t ghcr.io/acme-bank/fraud-api:${{ github.sha }} .
      - run: docker push ghcr.io/acme-bank/fraud-api:${{ github.sha }}
```

A few things to notice:

- **Three triggers.** Pull requests run the code checks. Pushes to `main` also train, gate and build. The monthly schedule retrains on new data even when nobody has changed the code: that's the "CI for data" part. GitHub disables scheduled workflows in a public repository after 60 days without activity, and scheduled runs can start late when GitHub is busy, so don't rely on the exact minute, and check that the schedule is still enabled.
- **The gate passing doesn't deploy anything.** It registers the candidate with the alias `challenger`. Promotion to `champion` happens later, after shadow and canary stages, by moving an alias.
- **The image doesn't contain the model.** The service loads whichever version the `champion` alias points at when it starts, checking the file's hash ([Serving machine learning models](/learn/backend/serving-ml-models)). So a model rollback is an alias change, and a code rollback is a previous image tag. The alternative, baking the model file into the image, is simpler and fully reproducible (the image *is* the release), but then every model change is a new image. Both are common; pick one deliberately and write it down.
- **Small models train in CI; big ones don't.** A logistic regression or a gradient-boosted model on a few million rows trains in minutes on a CI runner. A model that needs GPUs is trained by a separate job (on a training cluster or a cloud ML service) that CI starts and waits for. The gate is the same either way.
- **Actions are pinned to versions.** The versions here were current in December 2026. A major version can change behaviour, so update them deliberately, not by accident; teams that want stronger guarantees pin to a full commit SHA.

## A registry with aliases

[Experiment tracking, saving models and monitoring](/learn/applied-ml/experiments-and-monitoring) showed MLflow's registry: every registered model version gets a number, and **aliases** such as `champion` and `challenger` point at versions. What makes a registry useful in a release process is a few rules, which you can see in a tiny in-memory version:

```python
from dataclasses import dataclass, field

@dataclass(frozen=True)
class ModelVersion:
    version: int
    git_sha: str
    data_snapshot: str
    file_sha256: str
    metrics: dict

@dataclass
class Registry:
    versions: dict = field(default_factory=dict)
    aliases: dict = field(default_factory=dict)
    history: list = field(default_factory=list)

    def register(self, **info):
        version = max(self.versions, default=0) + 1
        self.versions[version] = ModelVersion(version, **info)      # versions are never edited or reused
        return version

    def set_alias(self, alias, version, who):
        if version not in self.versions:
            raise KeyError(f"no version {version}")
        self.history.append((alias, self.aliases.get(alias), version, who))
        self.aliases[alias] = version

    def rollback(self, alias, who):
        """Point the alias back at the version it held before its last move."""
        previous = next(old for name, old, new, _ in reversed(self.history) if name == alias)
        self.set_alias(alias, previous, who)

registry = Registry()
v1 = registry.register(git_sha="3f9c2e1", data_snapshot="2025-02-28", file_sha256="9a1e...", metrics={"ap": 0.65})
registry.set_alias("champion", v1, who="release 2025.03")
v2 = registry.register(git_sha="b77d014", data_snapshot="2025-03-31", file_sha256="51cc...", metrics={"ap": 0.74})
registry.set_alias("challenger", v2, who="CI gate")
registry.set_alias("champion", v2, who="canary passed")           # promotion is an alias move
registry.rollback("champion", who="on-call: alert rate doubled")   # and so is rollback
print("champion is now version", registry.aliases["champion"])
for alias, old, new, who in registry.history:
    print(f"  {alias:>10}: {old} -> {new}   ({who})")
```

The rules that matter: **versions are immutable** (a fix is a new version, never an edit), each version records **what made it** (code commit, data snapshot, file hash, metrics), **aliases are the only thing that moves**, and every move is **logged with who and why**. With those, "which model was running on Saturday?" has an answer, and rollback is one call that someone has rehearsed.

## Container builds for model services

[Configuration, logging and deployment](/learn/backend/deployment) built the image for the course's API. For a model service, a few choices are specific:

```dockerfile
# Dockerfile for the fraud scoring service (static: build it with Docker on your machine or in CI)
FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --locked --no-dev --no-install-project
COPY fraud/ fraud/
# The model is NOT copied in: the service loads the version the "champion" alias points at, and checks its hash.
ENV MODEL_ALIAS=champion
USER nobody
CMD ["uv", "run", "--no-sync", "uvicorn", "fraud.api:app", "--host", "0.0.0.0", "--port", "8000"]
```

- **Pin everything** the model's numbers depend on: the lock file, and ideally the base image by digest. A new scikit-learn or NumPy version can change predictions slightly, and a model trained with one version may refuse to load, or load with a warning, under another.
- **Training and serving share one package** (`fraud/` here) for feature code. Two copies of a feature function drift apart; that's the next section.
- **Tag images with the commit**, never only `latest`, and record the image tag next to the model version in every prediction log line.
- **Keep the image small and the user unprivileged.** Model services often pull in large libraries; a slim base image and no build tools in the final stage keep start-up fast, which matters when a canary needs new instances quickly.

## Training/serving skew: the bug that metrics can't see

Training computes features in batch, over history, usually in pandas or SQL. The live service computes them one request at a time, often in different code, sometimes a different language (the Rust services in Phase 12 are an example). When the two disagree, the model sees inputs it was never trained on, and nothing errors. That's **training/serving skew**.

The test is a **golden-request replay**: take a sample of logged live requests, compute their features with the training code and with the serving code, and compare. Run it in CI on a fixed file of logged requests, and daily on fresh ones.

Here the card issuer's serving code receives payments from the card network, whose timestamps are in UTC. Training used the issuer's own records, which are in UK local time. In winter they're the same. From 30 March 2025, the UK is on British Summer Time, an hour ahead of UTC:

```python
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import tzdata  # the time zone database (the browser loads it on demand)

UK = ZoneInfo("Europe/London")
tx = pd.read_csv("data/transactions.csv", parse_dates=["txn_ts"])
logged = tx[(tx["txn_ts"] >= "2025-03-24") & (tx["txn_ts"] < "2025-04-07")].copy()   # two weeks across the clock change

# Training code (batch, pandas): txn_ts is UK local time
offline = pd.DataFrame({"night": (logged["txn_ts"].dt.hour < 6).astype(int),
                        "log_amount": np.log1p(logged["amount_pence"])}, index=logged.index)

# What the live service received: the card network's UTC timestamp
logged["ts_utc"] = logged["txn_ts"].dt.tz_localize(UK, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
logged = logged.dropna(subset=["ts_utc"])            # drop the few local times that don't exist on the clock-change night
offline = offline.loc[logged.index]

def serving_features(request, fixed=False):
    """The live service's feature code, run once per payment."""
    ts = datetime.fromisoformat(request["ts_utc"])
    if fixed:
        ts = ts.astimezone(UK)                         # the fix: use the same clock as training
    return {"night": int(ts.hour < 6), "log_amount": math.log1p(request["amount_pence"])}

def skew_report(offline, online, tolerance=1e-9):
    return {col: round(float(np.mean(np.abs(offline[col].to_numpy() - online[col].to_numpy()) > tolerance)), 4) for col in offline}

requests = [{"ts_utc": ts.isoformat(), "amount_pence": int(a)} for ts, a in zip(logged["ts_utc"], logged["amount_pence"])]
for fixed in [False, True]:
    online = pd.DataFrame([serving_features(r, fixed) for r in requests], index=logged.index)
    report = skew_report(offline, online)
    print(f"{'fixed' if fixed else 'as deployed'}: mismatch rate {report}")
    if not fixed:
        bad = logged[offline["night"] != online["night"]]
        print(f"   {len(bad)} payments disagree, all after the clock change: {bool((bad['txn_ts'] >= '2025-03-30').all())}; "
              f"UK hours affected: {sorted(bad['txn_ts'].dt.hour.unique().tolist())}")
```

Only payments made in the hours starting at midnight and 6 a.m. UK time, and only after the clocks changed, disagree: 12 payments in the fortnight, about half a per cent. An aggregate metric would never show it. But for those payments the model is answering a different question from the one it was trained on, and they're exactly the late-night payments fraud models care about. Fixed, the mismatch rate is zero.

Three habits make skew tests work:

- **Compare per feature, with a tolerance.** Floating-point code in two places won't agree to the last bit; agree a tolerance per feature (exact for integers and categories, something like 1e-9 for floats) and report the mismatch rate for each feature separately, so the failure points at the code to fix.
- **Pick golden requests that cover the awkward cases**: both sides of a clock change, first-ever payments (no history), missing values, the largest and smallest amounts, every category. A random sample of a quiet Tuesday misses most of them.
- **Fail the build on any mismatch above tolerance.** A skew bug is a bug, not a drift to monitor.

### Feature stores: one definition for both sides

Skew is the main reason **feature stores** exist. A feature store keeps each feature's definition in one place and serves it two ways: an **offline store** with the full history, for building training sets with point-in-time joins (as in [Designing an ML system](/learn/capstone/ml-system-design)), and an **online store** with the latest value per key (per card, per customer), for low-latency lookups at prediction time. Feast is the common open-source one; the big cloud ML platforms and Databricks have their own.

They earn their keep when many models share many features that are expensive to compute and needed in milliseconds: a bank's "card's spend in the last hour", used by fraud, credit-limit and marketing models. You probably don't need one when:

- predictions are made in **batch**, so training and scoring can run the same pandas or SQL code over the same tables (the football system, a nightly demand forecast);
- most features come **in the request itself** (an uploaded image, a support ticket's text);
- there's **one model and a small team**, so the cost of running another stateful system is bigger than the cost of a shared feature module and a skew test.

Start with a shared feature package and a golden-request test. Move to a feature store when you're maintaining the same feature in several places.

## Shadow, canary and automatic rollback

[Serving machine learning models](/learn/backend/serving-ml-models) showed the mechanics: **shadow** (the candidate scores live traffic but its answers are only logged) and **canary** (a stable share of clients gets the candidate). The hard part is the **decision**: when is the canary healthy enough to grow, and when should it be rolled back without waiting for a person?

A canary is compared with the **baseline** (the champion, serving the rest of the traffic) over the same minutes, on **guardrails**: things that must not get worse. For a model service those are usually the error rate, latency (p95 or p99) and a prediction metric you can see immediately, such as the share of requests the model flags. Outcome metrics (fraud caught, forecasts' error) arrive too late for a canary; they're for the shadow comparison and the A/B test.

Three rules keep the decision honest:

- **Wait for enough data.** With 50 requests, one timeout is a 2% error rate. Require a minimum number of canary requests before deciding anything.
- **Demand a clear difference before rolling back on error rate**, because you'll check every few minutes, and checking repeatedly with a loose rule finds a "difference" by chance ([Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests) calls this peeking). A one-sided two-proportion z statistic above 3, plus a minimum size of increase that matters, is a reasonable, simple rule; sequential tests designed for repeated looks are the rigorous version.
- **Compare like with like.** The canary and the baseline over the same window, so a traffic spike that slows everything doesn't look like the canary's fault.

This simulation is an online homeware shop releasing a new delivery-date estimate for its checkout page, a model the page calls on every basket view. The canary gets 5% of shoppers. Candidate A is healthy. Candidate B has a bug that only shows on live traffic: for a few postcodes the new feature lookup times out:

```python
import numpy as np

def canary_decision(base_errors, base_n, canary_errors, canary_n, base_p95, canary_p95,
                    min_requests=500, max_error_increase=0.005, z_crit=3.0, max_latency_ratio=1.2):
    if canary_n < min_requests:
        return "wait", f"only {canary_n} canary requests"
    p_base, p_canary = base_errors / base_n, canary_errors / canary_n
    pooled = (base_errors + canary_errors) / (base_n + canary_n)
    se = np.sqrt(pooled * (1 - pooled) * (1 / base_n + 1 / canary_n))
    z = (p_canary - p_base) / se if se > 0 else 0.0
    if p_canary - p_base > max_error_increase and z > z_crit:
        return "rollback", f"errors {p_canary:.2%} vs {p_base:.2%} (z = {z:.1f})"
    if canary_p95 > max_latency_ratio * base_p95:
        return "rollback", f"p95 {canary_p95:.0f} ms vs {base_p95:.0f} ms"
    return "proceed", f"errors {p_canary:.2%} vs {p_base:.2%}, p95 {canary_p95:.0f} vs {base_p95:.0f} ms"

def simulate_minutes(minutes, rate_per_min, error_rate, slow_share, rng):
    n = rng.poisson(rate_per_min * minutes)
    latency = rng.lognormal(np.log(40), 0.35, n)                      # milliseconds
    slow = rng.random(n) < slow_share
    latency[slow] = rng.uniform(800, 2000, slow.sum())                # the postcode lookup timing out
    errors = (rng.random(n) < error_rate) | (latency > 1500)          # the page gives up after 1.5 s
    return errors.sum(), n, np.percentile(latency, 95)

rng = np.random.default_rng(7)
shoppers_per_min = 900
for name, slow_share in [("candidate A (healthy)", 0.0), ("candidate B (postcode bug)", 0.04)]:
    print(name)
    for checked_at in [5, 15, 30]:                                    # minutes since the canary started
        b_err, b_n, b_p95 = simulate_minutes(checked_at, 0.95 * shoppers_per_min, 0.002, 0.0, rng)
        c_err, c_n, c_p95 = simulate_minutes(checked_at, 0.05 * shoppers_per_min, 0.002, slow_share, rng)
        decision, why = canary_decision(b_err, b_n, c_err, c_n, b_p95, c_p95)
        print(f"  after {checked_at:>2} min: {decision:<8} {why}")
        if decision == "rollback":
            break
```

Candidate A waits for enough traffic, then proceeds. Candidate B is rolled back at the first check with enough requests: 4% of its requests stall for up to two seconds, the checkout page gives up on the slowest of them, and its error rate is about eight times the baseline's, far too big a gap to be chance (z = 7.6). Nobody had to be awake. Had the stalls been a little shorter, so that none of them failed, the p95 latency rule would have caught them instead: 4% of requests is enough to move the 95th percentile, though it barely moves the median. This is also why the canary decision looks at p95 rather than the average, as [Observability](/learn/backend/observability) argued.

A full rollout runs through **stages** (for example 1%, 5%, 25%, 50%, 100%), each with a minimum time and number of requests, a decision at each step, and an automatic route back to 0% on any rollback. You'll build that state machine in the exercises. Tools that run it for you on Kubernetes include Argo Rollouts and Flagger; many serving platforms have the same idea built in, often called "traffic splitting".

Shadow mode and canaries answer different questions, so you usually need both. **Shadow** asks "does the candidate behave as we expect on real inputs?" with no user affected, and is where the skew test and the comparison of predictions happen. **Canary** asks "does it work in production?" with a few users affected, and is where errors and latency show. Whether it's *better* for the business, when the model changes what customers see, is a question for an **A/B test** with a planned sample size, and that takes days or weeks, not minutes.

## Kubernetes and Terraform, at reading level

You don't need to run Kubernetes to be an ML engineer, but you'll read its files in almost every company that does. A model service is usually a **Deployment** (keep N copies of this container running) behind a **Service** (one stable address for them):

```yaml
# deployment.yaml (static: applied with `kubectl apply -f deployment.yaml`)
apiVersion: apps/v1
kind: Deployment
metadata:
  name: fraud-api
spec:
  replicas: 4                              # four copies, spread across machines
  selector:
    matchLabels: {app: fraud-api}
  strategy:
    type: RollingUpdate
    rollingUpdate: {maxUnavailable: 0, maxSurge: 1}   # replace one copy at a time, never dropping below four
  template:
    metadata:
      labels: {app: fraud-api}
    spec:
      containers:
        - name: api
          image: ghcr.io/acme-bank/fraud-api:b77d014  # the commit, never "latest"
          env:
            - {name: MODEL_ALIAS, value: champion}
          ports:
            - containerPort: 8000
          readinessProbe:                  # send traffic only once the model has loaded
            httpGet: {path: /ready, port: 8000}
          livenessProbe:                   # restart the container if the process hangs
            httpGet: {path: /health, port: 8000}
          resources:
            requests: {cpu: "500m", memory: "512Mi"}   # what the scheduler reserves: half a CPU
            limits: {memory: "1Gi"}                    # killed and restarted if it uses more
---
apiVersion: v1
kind: Service
metadata:
  name: fraud-api
spec:
  selector: {app: fraud-api}
  ports:
    - {port: 80, targetPort: 8000}
```

Read it as answers to questions you already know from the Backend phase: which image (by commit), how many copies, when a copy is ready (after the model loads, which is why readiness and liveness are separate), how a new version replaces the old one (rolling, one at a time), and what resources it's allowed. Rolling back a bad image is `kubectl rollout undo deployment/fraud-api`. A **HorizontalPodAutoscaler** (not shown) adds or removes replicas as CPU use changes.

**Terraform** describes the infrastructure itself (buckets, databases, clusters, permissions) as code, so it's reviewed and versioned like everything else. Here is a storage bucket for model files, with versioning switched on so an overwritten or deleted model can be recovered (AWS provider syntax):

```hcl
# models.tf (static: run with `terraform plan`, then `terraform apply`)
resource "aws_s3_bucket" "models" {
  bucket = "acme-bank-fraud-models"
}

resource "aws_s3_bucket_versioning" "models" {
  bucket = aws_s3_bucket.models.id
  versioning_configuration {
    status = "Enabled"
  }
}
```

The workflow is the point: `terraform plan` shows exactly what would be created, changed or **destroyed**, the plan is reviewed in a pull request, and only then is it applied. The thing to look for in a plan is the word *destroy* next to anything holding data. Terraform keeps a **state** file recording what it created; it's stored remotely and locked, and losing it is painful.

## What it costs

Every release step has a price, and a good engineer can estimate it on the back of an envelope. Two numbers do most of the work: how many requests arrive per second, and how long each one takes. **Little's law** says the average number of requests in progress is their product, which tells you how many workers you need:

```python
import math

def online_service(peak_per_s, latency_s, utilisation=0.6, cpus_per_replica=0.5, min_replicas=3):
    busy_cpus = peak_per_s * latency_s                 # Little's law, for CPU-bound requests
    replicas = max(min_replicas, math.ceil(busy_cpus / utilisation / cpus_per_replica))
    return replicas, replicas * cpus_per_replica

PRICE_PER_CPU_HOUR = 0.04                              # pounds: an illustrative figure, not a quote
HOURS_PER_MONTH = 730

# 1. Card fraud scoring: online, every payment, 15 ms of CPU each, 400 payments a second at peak
replicas, cpus = online_service(peak_per_s=400, latency_s=0.015)
fraud = cpus * HOURS_PER_MONTH * PRICE_PER_CPU_HOUR
print(f"fraud API: {replicas} replicas, {cpus:.1f} CPUs always on, about £{fraud:,.0f} a month")
print(f"   with a shadow model scoring every payment too: about £{2 * fraud:,.0f} a month while it runs")

# 2. Grocery demand forecasts: a nightly batch, 800 shops x 20,000 products, 0.2 ms each
cpu_hours = 800 * 20_000 * 0.0002 / 3600
print(f"nightly forecasts: {cpu_hours:.1f} CPU-hours a night, about £{cpu_hours * 30 * PRICE_PER_CPU_HOUR:,.2f} a month")

# 3. A support assistant calling a hosted LLM (Phase 9): priced per token, not per CPU
tickets_per_month, tokens_in, tokens_out = 60_000, 3_000, 300
price_in, price_out = 2.0, 8.0                         # pounds per million tokens: illustrative
llm = tickets_per_month * (tokens_in * price_in + tokens_out * price_out) / 1e6
print(f"support assistant: about £{llm:,.0f} a month, {llm / tickets_per_month * 100:.2f}p per ticket")
```

The prices are made up for the arithmetic; look up your provider's current ones. The shape of the answer is what transfers:

- **Always-on online services cost the most per prediction**, mostly for being ready, not for computing. Minimum replicas (for availability across machines or zones) often dominate a small service's bill.
- **Batch is astonishingly cheap.** Sixteen million forecasts a night cost about a pound of compute a month; the expensive parts are the people and the data pipeline.
- **LLM components are priced per token**, so cost grows with traffic and prompt length, and a longer retrieved context is a direct cost ([Serving LLMs and models](/learn/llm-engineering/serving-llms-and-models)).
- **Release safety has a cost too.** A shadow model doubles inference while it runs; that's usually worth it for a week, and not worth leaving on forever.

Then compare with what the model is worth. If the fraud model stops a few hundred pounds of fraud a day, a few hundred pounds a month of compute is noise, and an hour of an engineer's time debugging a bad release costs more than a week of shadow traffic. If a model's value is marginal, the cheapest release process that's still safe is the right one.

## Common mistakes

- **Deploying by copying a file**, with no record of which version is live or how it was made.
- **A gate that compares the candidate's score with the champion's score from last month**, on different data. Compare both on the same held-out rows.
- **Gating on final labels the gate couldn't have had**, or on immature labels without saying so. Fraud, credit and churn labels arrive late.
- **Only aggregate metrics in the gate**, so a group that got much worse is averaged away.
- **Two copies of the feature code**, one for training and one for serving, with no test that they agree.
- **A canary judged on averages, or judged after 50 requests**, or checked every minute with a loose rule.
- **Rolling back the code but not the model** (or the reverse), because nobody wrote down which one changed.
- **Shadow mode left running for months**, doubling the bill after it stopped teaching anyone anything.
- **Infrastructure changed by hand in a console**, so the next `terraform apply` quietly undoes it, or nobody can rebuild it.

## How it's done at work

A typical mature setup: every change to code or configuration goes through a pull request with unit, behaviour and skew tests. A scheduled or data-triggered pipeline (GitHub Actions, GitLab CI, an orchestrator such as Airflow, Dagster or Prefect, or a cloud ML pipeline) checks the new data against its contract, trains, evaluates against the champion on a matured holdout, writes a gate report, and registers the candidate in a model registry (MLflow, or the cloud platform's) with its lineage: code commit, data snapshot, file hash, metrics. A person reviews the gate report for anything the rules can't judge. The candidate then runs in shadow for a set period, goes through a staged canary with automatic rollback on guardrails, and, if it changes what customers experience, an A/B test. Promotion and rollback are alias moves, logged with who and why. Infrastructure is in Terraform (or Pulumi, or the cloud's own templates), reviewed as plans. Reviewers of a model release ask: what data was it trained and gated on, and were those labels mature? Which slices got worse? Can the live service compute every feature, the same way? What's the rollback, and has anyone tried it?

## Practice

:::exercise ship-gate A promotion gate
A health insurer is replacing the model that routes claims to its fraud investigators. Write `promotion_gate(candidate, champion, serving_features, min_metric=0.5, max_regression=0.01, max_slice_drop=0.05, min_slice_positives=20, suspicious_gain=0.2)`.

`candidate` and `champion` are dicts with:

- `"features"`: a list of feature names (only the candidate's is checked)
- `"metric"`: the model's score on the shared holdout (higher is better)
- `"diff_ci"`: only in `candidate`, a tuple `(low, high)`, the paired-bootstrap 95% interval for candidate minus champion
- `"slices"`: a dict of slice name to `(metric, positives)`, where `positives` is how many positive cases that slice has

Return `(passed, reasons)`, where `reasons` is a list of strings, in this order:

1. `"contract"` if any candidate feature isn't in `serving_features`.
2. `"floor"` if the candidate's metric is below `min_metric`.
3. `"regression"` if the interval's upper end is below `-max_regression` (the candidate is convincingly worse).
4. `"suspicious"` if the candidate's metric is more than `suspicious_gain` above the champion's.
5. `"slice: <name>"` for each slice, in sorted name order, that exists in both dicts, has at least `min_slice_positives` positives in the candidate's holdout, and whose metric dropped by more than `max_slice_drop` from the champion's.

`passed` is `True` only when `reasons` is empty.

@@starter
def promotion_gate(candidate, champion, serving_features, min_metric=0.5, max_regression=0.01,
                   max_slice_drop=0.05, min_slice_positives=20, suspicious_gain=0.2):
    if candidate["metric"] > champion["metric"]:
        return True, []
    return False, ["regression"]

@@solution
def promotion_gate(candidate, champion, serving_features, min_metric=0.5, max_regression=0.01,
                   max_slice_drop=0.05, min_slice_positives=20, suspicious_gain=0.2):
    reasons = []
    if set(candidate["features"]) - set(serving_features):
        reasons.append("contract")
    if candidate["metric"] < min_metric:
        reasons.append("floor")
    if candidate["diff_ci"][1] < -max_regression:
        reasons.append("regression")
    if candidate["metric"] - champion["metric"] > suspicious_gain:
        reasons.append("suspicious")
    for name in sorted(set(candidate["slices"]) & set(champion["slices"])):
        new, positives = candidate["slices"][name]
        old, _ = champion["slices"][name]
        if positives >= min_slice_positives and old - new > max_slice_drop:
            reasons.append(f"slice: {name}")
    return (not reasons), reasons

@@tests
SERVING = ["claim_amount", "days_since_policy_start", "provider_id", "prior_claims"]

def models(**changes):
    champion = {"features": SERVING[:3], "metric": 0.62,
                "slices": {"dental": (0.55, 40), "hospital": (0.70, 120), "optical": (0.50, 8)}}
    candidate = {"features": SERVING, "metric": 0.66, "diff_ci": (0.01, 0.07),
                 "slices": {"dental": (0.57, 40), "hospital": (0.72, 120), "optical": (0.30, 8)}}
    candidate.update(changes)
    return candidate, champion

def test_good_candidate_passes():
    """Better overall, no slice with enough positives got worse; the tiny optical slice is ignored"""
    assert promotion_gate(*models(), SERVING) == (True, [])

def test_contract():
    """A feature the live service can't compute fails the gate, whatever the metrics"""
    cand, champ = models(features=SERVING + ["investigation_outcome"])
    assert promotion_gate(cand, champ, SERVING) == (False, ["contract"])

def test_floor_and_regression():
    """Below the floor, and convincingly worse than the champion"""
    cand, champ = models(metric=0.45, diff_ci=(-0.2, -0.05))
    assert promotion_gate(cand, champ, SERVING) == (False, ["floor", "regression"])

def test_slightly_worse_is_not_a_regression():
    """An interval that reaches above -max_regression doesn't fail"""
    cand, champ = models(metric=0.61, diff_ci=(-0.04, -0.005))
    assert promotion_gate(cand, champ, SERVING) == (True, [])

def test_too_good_to_be_true():
    """A huge jump needs a person to look"""
    cand, champ = models(metric=0.95, diff_ci=(0.30, 0.36))
    assert promotion_gate(cand, champ, SERVING) == (False, ["suspicious"])

def test_slices_sorted_and_thresholds_respected():
    """Slices with enough positives that dropped too far, in name order; max_slice_drop is respected"""
    slices = {"dental": (0.49, 40), "hospital": (0.60, 120), "optical": (0.10, 8)}
    cand, champ = models(slices=slices)
    assert promotion_gate(cand, champ, SERVING) == (False, ["slice: dental", "slice: hospital"])
    cand, champ = models(slices={"dental": (0.51, 40), "hospital": (0.72, 120)})
    assert promotion_gate(cand, champ, SERVING)[1] == []
    assert promotion_gate(cand, champ, SERVING, max_slice_drop=0.03)[1] == ["slice: dental"]

def test_new_slice_ignored():
    """A slice the champion was never measured on can't regress"""
    cand, champ = models(slices={"physio": (0.1, 50)})
    assert promotion_gate(cand, champ, SERVING) == (True, [])

@@hint
Build `reasons` step by step in the order given. For the slices, loop over `sorted(set(candidate["slices"]) & set(champion["slices"]))`.
:::

:::exercise ship-skew A skew detector
An energy supplier's smart-meter service computes features for a bill-shock model both in a nightly batch (training) and live in its app (serving). Write `skew_report(offline, online, tolerances, max_rate=0.0)`.

`offline` and `online` are lists of dicts, one per logged request, in the same order and with the same keys. `tolerances` maps each feature name to the largest absolute difference that still counts as agreement (use `0` for exact). Features missing from `tolerances` are compared exactly.

Return a dict with:

- `"rates"`: feature name to the share of requests (a float) where the two values differ by more than the tolerance. Two `None` values agree; `None` against a number disagrees.
- `"failing"`: the features whose rate is above `max_rate`, sorted by name.

Raise `ValueError` if the two lists have different lengths.

@@starter
def skew_report(offline, online, tolerances, max_rate=0.0):
    rates = {}
    for name in offline[0]:
        rates[name] = sum(a[name] != b[name] for a, b in zip(offline, online)) / len(offline)
    return {"rates": rates, "failing": []}

@@solution
def skew_report(offline, online, tolerances, max_rate=0.0):
    if len(offline) != len(online):
        raise ValueError("offline and online must have the same number of requests")
    rates = {}
    for name in offline[0]:
        tol = tolerances.get(name, 0)
        bad = 0
        for a, b in zip(offline, online):
            x, y = a[name], b[name]
            if x is None or y is None:
                bad += (x is None) != (y is None)
            elif isinstance(x, str) or isinstance(y, str):
                bad += x != y
            else:
                bad += abs(x - y) > tol
        rates[name] = bad / len(offline)
    return {"rates": rates, "failing": sorted(name for name, rate in rates.items() if rate > max_rate)}

@@tests
import pytest

OFF = [{"kwh_7d": 81.25, "tariff": "fixed", "night_share": 0.31, "days_on_supply": 400},
       {"kwh_7d": 40.0, "tariff": "variable", "night_share": None, "days_on_supply": 12},
       {"kwh_7d": 0.0, "tariff": "fixed", "night_share": 0.5, "days_on_supply": 3},
       {"kwh_7d": 120.5, "tariff": "ev", "night_share": 0.72, "days_on_supply": 900}]

def online(changes=None):
    rows = [dict(r) for r in OFF]
    for (i, name), value in (changes or {}).items():
        rows[i][name] = value
    return rows

def test_identical():
    """No skew at all"""
    out = skew_report(OFF, online(), {"kwh_7d": 1e-9})
    assert out == {"rates": {"kwh_7d": 0.0, "tariff": 0.0, "night_share": 0.0, "days_on_supply": 0.0}, "failing": []}

def test_tolerance():
    """Float noise within tolerance agrees; a real difference doesn't"""
    rows = online({(0, "kwh_7d"): 81.25 + 1e-12, (3, "kwh_7d"): 120.5 * 1.1})
    out = skew_report(OFF, rows, {"kwh_7d": 1e-9})
    assert out["rates"]["kwh_7d"] == 0.25 and out["failing"] == ["kwh_7d"]

def test_exact_by_default():
    """Features without a tolerance must match exactly, including strings"""
    rows = online({(1, "days_on_supply"): 13, (2, "tariff"): "Fixed"})
    out = skew_report(OFF, rows, {})
    assert out["rates"]["days_on_supply"] == 0.25 and out["rates"]["tariff"] == 0.25
    assert out["failing"] == ["days_on_supply", "tariff"]

def test_none_handling():
    """None agrees with None, and disagrees with a number"""
    rows = online({(1, "night_share"): 0.0})
    assert skew_report(OFF, rows, {"night_share": 1e-6})["rates"]["night_share"] == 0.25

def test_max_rate():
    """Rates at or below max_rate don't fail"""
    rows = online({(0, "tariff"): "variable"})
    assert skew_report(OFF, rows, {}, max_rate=0.25)["failing"] == []
    assert skew_report(OFF, rows, {}, max_rate=0.2)["failing"] == ["tariff"]

def test_length_mismatch():
    """Different numbers of requests can't be compared"""
    with pytest.raises(ValueError):
        skew_report(OFF, online()[:3], {})

@@hint
For each feature, count the requests that disagree. Handle `None` first: they disagree when exactly one side is `None`, which `(x is None) != (y is None)` tests. Compare strings with `!=` and numbers with `abs(x - y) > tol`.
:::

:::exercise ship-canary A canary decision
Write `canary_decision(baseline, canary, min_requests=500, max_error_increase=0.005, z_crit=3.0, max_latency_ratio=1.2)` for a ride-hailing company's new pickup-time model. `baseline` and `canary` are dicts with `"requests"`, `"errors"` and `"p95_ms"` for the same time window. Return one of `"wait"`, `"rollback"` or `"proceed"`:

1. `"wait"` if the canary has fewer than `min_requests` requests.
2. `"rollback"` if the canary's error rate is more than `max_error_increase` above the baseline's **and** the one-sided two-proportion z statistic is above `z_crit`. Use the pooled rate $\hat p$ of both groups together: $z = (p_c - p_b) / \sqrt{\hat p (1 - \hat p)(1/n_b + 1/n_c)}$, and treat $z$ as 0 when the denominator is 0.
3. `"rollback"` if the canary's p95 latency is more than `max_latency_ratio` times the baseline's.
4. Otherwise `"proceed"`.

@@starter
def canary_decision(baseline, canary, min_requests=500, max_error_increase=0.005, z_crit=3.0, max_latency_ratio=1.2):
    if canary["errors"] / canary["requests"] > baseline["errors"] / baseline["requests"]:
        return "rollback"
    return "proceed"

@@solution
import math

def canary_decision(baseline, canary, min_requests=500, max_error_increase=0.005, z_crit=3.0, max_latency_ratio=1.2):
    n_b, n_c = baseline["requests"], canary["requests"]
    if n_c < min_requests:
        return "wait"
    p_b, p_c = baseline["errors"] / n_b, canary["errors"] / n_c
    pooled = (baseline["errors"] + canary["errors"]) / (n_b + n_c)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n_b + 1 / n_c))
    z = (p_c - p_b) / se if se > 0 else 0.0
    if p_c - p_b > max_error_increase and z > z_crit:
        return "rollback"
    if canary["p95_ms"] > max_latency_ratio * baseline["p95_ms"]:
        return "rollback"
    return "proceed"

@@tests
def arm(requests, errors, p95):
    return {"requests": requests, "errors": errors, "p95_ms": p95}

BASE = arm(40_000, 80, 120.0)                 # 0.2% errors

def test_wait_for_data():
    """Even a terrible-looking canary waits until it has enough requests"""
    assert canary_decision(BASE, arm(300, 30, 900.0)) == "wait"

def test_healthy():
    """Same error rate and latency: proceed"""
    assert canary_decision(BASE, arm(2_000, 4, 125.0)) == "proceed"

def test_clear_error_increase():
    """2% errors against 0.2% on 2,000 requests is clear"""
    assert canary_decision(BASE, arm(2_000, 40, 120.0)) == "rollback"

def test_small_increase_is_not_enough():
    """An increase below max_error_increase doesn't roll back, however significant"""
    assert canary_decision(BASE, arm(200_000, 1_200, 120.0)) == "proceed"

def test_big_but_noisy_increase():
    """0.8% against 0.2% on 500 requests isn't yet convincing: z is just under z_crit"""
    assert canary_decision(BASE, arm(500, 4, 120.0)) == "proceed"
    assert canary_decision(BASE, arm(500, 4, 120.0), z_crit=2.5) == "rollback"

def test_latency():
    """p95 more than 20% above the baseline rolls back; exactly 20% doesn't"""
    assert canary_decision(BASE, arm(2_000, 4, 150.0)) == "rollback"
    assert canary_decision(BASE, arm(2_000, 4, 144.0)) == "proceed"

def test_no_errors_anywhere():
    """No errors at all: z is 0, not a division error"""
    assert canary_decision(arm(10_000, 0, 100.0), arm(1_000, 0, 100.0)) == "proceed"

@@hint
Check the request count first. Then compute both error rates, the pooled rate and the standard error; guard the division when the standard error is 0. Both error conditions must hold for an error rollback.
:::

:::exercise ship-rollout A staged rollout with automatic rollback
A streaming service ships a new recommendation model in stages. Write a class `Rollout` with:

- `Rollout(stages=(1, 5, 25, 50, 100))`: the traffic percentages, in order. It starts at `share == 0` with `state == "pending"`.
- `step(decision)`, where `decision` is `"proceed"`, `"wait"` or `"rollback"`, returning the new `share`:
  - In `"pending"`, `"proceed"` moves to the first stage and sets `state` to `"running"`; `"wait"` changes nothing; `"rollback"` sets `state` to `"rolled_back"`.
  - In `"running"`, `"proceed"` moves to the next stage, or, at the last stage, sets `state` to `"complete"` (the share stays at the last stage); `"wait"` stays; `"rollback"` sets `share` to 0 and `state` to `"rolled_back"`.
  - In `"complete"` or `"rolled_back"`, nothing changes any more: every decision is ignored.
- `history`: a list of `(decision, share_after)` tuples, one per call to `step`, including ignored ones.

@@starter
class Rollout:
    def __init__(self, stages=(1, 5, 25, 50, 100)):
        self.stages = list(stages)
        self.share = 0
        self.state = "pending"
        self.history = []

    def step(self, decision):
        if decision == "proceed":
            self.share = self.stages[0]
        return self.share

@@solution
class Rollout:
    def __init__(self, stages=(1, 5, 25, 50, 100)):
        self.stages = list(stages)
        self.index = -1
        self.share = 0
        self.state = "pending"
        self.history = []

    def step(self, decision):
        if self.state in ("pending", "running"):
            if decision == "rollback":
                self.share, self.state = 0, "rolled_back"
            elif decision == "proceed":
                if self.index + 1 < len(self.stages):
                    self.index += 1
                    self.share, self.state = self.stages[self.index], "running"
                else:
                    self.state = "complete"
        self.history.append((decision, self.share))
        return self.share

@@tests
def run(decisions, stages=(1, 5, 25, 50, 100)):
    r = Rollout(stages)
    shares = [r.step(d) for d in decisions]
    return r, shares

def test_happy_path():
    """Each proceed moves one stage; one more proceed at 100% completes"""
    r, shares = run(["proceed"] * 6)
    assert shares == [1, 5, 25, 50, 100, 100]
    assert r.state == "complete"

def test_wait_holds():
    """Waiting keeps the current share"""
    r, shares = run(["wait", "proceed", "wait", "wait", "proceed"])
    assert shares == [0, 1, 1, 1, 5] and r.state == "running"

def test_rollback_is_final():
    """A rollback sends everyone back to the champion, and later decisions are ignored"""
    r, shares = run(["proceed", "proceed", "rollback", "proceed", "proceed"])
    assert shares == [1, 5, 0, 0, 0]
    assert r.state == "rolled_back"
    assert r.history == [("proceed", 1), ("proceed", 5), ("rollback", 0), ("proceed", 0), ("proceed", 0)]

def test_last_stage_and_complete():
    """At 100% but not yet complete, a rollback still works; once complete, it's ignored"""
    r, shares = run(["proceed", "proceed", "rollback"], stages=(50, 100))
    assert shares == [50, 100, 0] and r.state == "rolled_back"
    r, shares = run(["proceed", "proceed", "proceed", "rollback"], stages=(50, 100))
    assert shares == [50, 100, 100, 100] and r.state == "complete"

def test_rollback_before_start():
    """Rolling back a release that never started"""
    r, shares = run(["rollback", "proceed"])
    assert shares == [0, 0] and r.state == "rolled_back"

@@hint
Keep an index into `stages`, starting at -1. Only act when the state is `"pending"` or `"running"`; always append to `history`.

@@hint
On `"proceed"`: if there's a next stage, move to it and set the state to `"running"`; otherwise set the state to `"complete"`.
:::

:::exercise ship-capacity How many replicas?
A pharmacy chain's prescription-checking API must handle its peak load. Write `replicas_needed(peak_per_s, latency_ms, cpus_per_replica, utilisation=0.6, min_replicas=2)`. By Little's law, the number of CPUs busy at peak is `peak_per_s × latency in seconds`. Divide by the target `utilisation` (so each CPU is only 60% busy, leaving headroom), convert to replicas of `cpus_per_replica` CPUs each, round **up**, and never return fewer than `min_replicas`. Return an int.

Then write `monthly_cost(replicas, cpus_per_replica, price_per_cpu_hour, hours=730)` returning the cost of keeping them running for a month, rounded to 2 decimal places.

@@starter
def replicas_needed(peak_per_s, latency_ms, cpus_per_replica, utilisation=0.6, min_replicas=2):
    return int(peak_per_s * latency_ms / cpus_per_replica)

def monthly_cost(replicas, cpus_per_replica, price_per_cpu_hour, hours=730):
    return replicas * price_per_cpu_hour

@@solution
import math

def replicas_needed(peak_per_s, latency_ms, cpus_per_replica, utilisation=0.6, min_replicas=2):
    busy_cpus = peak_per_s * latency_ms / 1000
    return max(min_replicas, math.ceil(busy_cpus / utilisation / cpus_per_replica))

def monthly_cost(replicas, cpus_per_replica, price_per_cpu_hour, hours=730):
    return round(replicas * cpus_per_replica * price_per_cpu_hour * hours, 2)

@@tests
def test_little():
    """300 requests/s at 20 ms keeps 6 CPUs busy; at 60% that's 10 CPUs, so 20 half-CPU replicas"""
    assert replicas_needed(300, 20, 0.5) == 20

def test_rounds_up():
    """Partial replicas round up"""
    assert replicas_needed(100, 25, 1.0) == 5            # 2.5 / 0.6 = 4.17 -> 5
    assert replicas_needed(100, 25, 1.0, utilisation=0.5) == 5

def test_minimum():
    """A quiet service still runs min_replicas copies"""
    assert replicas_needed(1, 5, 1.0) == 2
    assert replicas_needed(1, 5, 1.0, min_replicas=3) == 3

def test_returns_int():
    """An int, not a float"""
    assert isinstance(replicas_needed(300, 20, 0.5), int)

def test_cost():
    """Replicas x CPUs x price x hours"""
    assert monthly_cost(20, 0.5, 0.04) == 292.0
    assert monthly_cost(3, 2, 0.05, hours=24) == 7.2
:::

:::quiz ship-quiz Quick check
? A retrained churn model passes every unit test, and its average precision on last month's holdout is 0.04 higher than the champion's. Which check is still most worth adding before promoting it?
- [x] Slice checks and behaviour tests, comparing both models on the same holdout, because a better average can hide a group that got much worse
- [ ] None: a higher average precision means it's better everywhere
- [ ] Retraining it twice to make sure
> Averages hide slices. Gate on the same rows for both models, and check the groups you care about.

? A candidate's AUC jumps from 0.78 to 0.97 after someone adds a feature called `account_closed_reason`. What should the gate do?
- [x] Fail it: check the feature against the serving contract, and treat a jump that size as a probable leak until a person proves otherwise
- [ ] Promote it immediately: it's much better
- [ ] Promote it at a 1% canary to be safe
> A canary measures errors and latency, not leakage. A leaking model can look perfect in every metric until real outcomes arrive.

? A canary has served 120 requests, 3 of which failed (2.5%), while the baseline's error rate is 0.3%. What should an automatic rollout do?
- [x] Wait until a minimum number of canary requests has arrived, unless the failures are of a kind (such as crashes on load) that a hard rule rolls back on immediately
- [ ] Roll back: 2.5% is eight times the baseline
- [ ] Proceed to the next stage
> Three errors in 120 is too little evidence for a statistical rule. Hard failures (the model won't load, every request errors) deserve their own immediate rule.

? The training pipeline computes "transactions in the last hour" in SQL; the live service computes it in Rust from a stream. Offline AUC is excellent, but live fraud capture is disappointing. What's the first thing to check?
- [x] Training/serving skew: replay logged requests through both implementations and compare the feature values
- [ ] Data drift: compute PSI on every feature
- [ ] Overfitting: add regularisation
> Two implementations of one feature disagree more often than you'd think, and nothing errors when they do.

? A nightly batch job forecasts demand for every product in every shop. A colleague proposes adding a feature store. When is that likely to be worth it?
- [x] When many models share many features that must also be served online with low latency; for one batch job, shared feature code and a skew test are usually enough
- [ ] Always: every ML system needs one
- [ ] Never: feature stores are only for deep learning
> Feature stores remove skew between online and offline computation. A batch-only system runs the same code on both sides already.

? Your team wants to save money by switching off shadow mode for a fraud model after a week of matching predictions and no skew. Is that reasonable?
- [x] Yes: shadow mode has answered its question, and running two models doubles inference cost; the canary and monitoring take over from here
- [ ] No: shadow mode should run forever
- [ ] No: you must skip the canary instead
> Every release step has a cost and a purpose. Stop paying for one once it's done its job.
:::

## What's next

You can now change a running model without betting the business on it. Next, [Capstone, part 1: run a season as if it were live](/learn/capstone/capstone-season-simulation) operates the football system for a whole season, week by week, and asks the question every release process exists to protect: is there really an edge?
