---
title: Serving models in production
summary: Put a model behind a fast, safe Rust service - validated requests, versioned models with checks and rollback, CPU work off the async threads, micro-batching, latency budgets with fallbacks and load shedding, shadow models, and parity tests against Python.
minutes: 85
kind: lesson
language: rust
crates: true
---

[Deploying models in Rust](/learn/rust-for-ml/deploying-models-in-rust) got a Python-trained model into a Rust program. Getting it to serve real traffic, every second of every day, is a different job, and most of what goes wrong in production has nothing to do with the model's accuracy.

The running example: a card issuer scores every card payment for fraud while the shop's terminal waits. The payment network gives the issuer a few hundred milliseconds to approve or decline; fraud scoring gets **20 ms** of that, at the 99th percentile. If the model is slow, broken or being redeployed, payments must still be decided: a fraud service that blocks payments costs more than the fraud it stops. And when a new model version ships, the team must be able to prove it behaves exactly like the one data scientists validated in Python, and to roll it back in seconds.

Each section below handles one of those requirements. [Serving machine learning models](/learn/backend/serving-ml-models) covered the same ground in Python with FastAPI; this lesson shows what Rust changes, and the exercises build the core pieces with Tokio.

## The model, from Python

The model is a logistic regression on seven features of a payment, trained on January to April 2025 of the course's synthetic card transactions and tested on May and June. The cell prints the model file (with a version) and six **golden rows**: raw payments with the probability Python gives them, which the Rust service will be tested against.

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

txns = pd.read_csv("data/transactions.csv", parse_dates=["txn_ts"])
RISKY = {"electronics", "gift_cards", "digital_goods"}

def features(df):
    """The feature code the Rust service must reproduce exactly."""
    return pd.DataFrame({
        "log_amount": np.log1p(df["amount_pence"] / 100),          # log(1 + pounds)
        "online": (df["channel"] == "online").astype(float),
        "new_device": df["new_device"].astype(float),
        "country_mismatch": df["country_mismatch"].astype(float),
        "txns_last_24h": df["txns_last_24h"].astype(float),
        "risky_category": df["merchant_category"].isin(RISKY).astype(float),
        "night": (df["txn_ts"].dt.hour < 6).astype(float),            # midnight to 05:59
    })

train = txns[txns["txn_ts"] < "2025-05-01"]
test = txns[txns["txn_ts"] >= "2025-05-01"]
model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
model.fit(features(train).to_numpy(), train["is_fraud"])
p_test = model.predict_proba(features(test).to_numpy())[:, 1]
print(f"test AUC, May-June 2025: {roc_auc_score(test['is_fraud'], p_test):.3f}\n")

# 1. The model file: parameters with full precision, and a version.
scaler, clf = model.named_steps["standardscaler"], model.named_steps["logisticregression"]
print("version fraud-lr-2025-04")
print("mean " + " ".join(f"{v:.9f}" for v in scaler.mean_))
print("scale " + " ".join(f"{v:.9f}" for v in scaler.scale_))
print("weights " + " ".join(f"{v:.9f}" for v in clf.coef_[0]))
print(f"bias {clf.intercept_[0]:.9f}\n")

# 2. Golden rows for the parity test: RAW inputs (not features) and Python's probability.
golden = pd.concat([test[test["is_fraud"] == 1].sample(3, random_state=1), test[test["is_fraud"] == 0].sample(3, random_state=1)])
for (_, row), p in zip(golden.iterrows(), model.predict_proba(features(golden).to_numpy())[:, 1]):
    print(f"{row.amount_pence},{row.channel},{row.new_device},{row.country_mismatch},{row.txns_last_24h},"
          f"{row.merchant_category},{row.txn_ts.hour},{p:.9f}")
```

The golden rows hold **raw inputs**, not features. That's deliberate: the feature code (`log1p` of pounds, the night-time cut-off, which categories count as risky) is where Python and Rust most often disagree, so the parity test has to cover it.

## Architecture

```text
POST /v1/score ──> validate ──> shed load? ──> registry.current() ──> predict (budget: 20 ms) ──> response
                     │422          │503                │ Arc<Model>         │ too slow or failed
                     ▼             ▼                   ▼                    ▼
                  error body    Retry-After      version in response   rules fallback, logged
```

Everything a request needs is decided in microseconds except the prediction, and the prediction has a deadline.

## Validated requests

As in [Web services with axum and sqlx](/learn/professional-rust/web-services-with-axum-and-sqlx), the request type validates itself during deserialisation, so the model never sees a wrong number of features, a `NaN`, or a body of several megabytes (axum's body limit, set here to 4 KiB):

```rust static
#[derive(Deserialize)]
struct RawScoreRequest {
    transaction_id: String,
    features: Vec<f64>,
}

#[derive(Deserialize)]
#[serde(try_from = "RawScoreRequest")]
struct ScoreRequest {
    transaction_id: String,
    features: [f64; 7],                       // exactly seven, checked once, here
}

impl TryFrom<RawScoreRequest> for ScoreRequest {
    type Error = String;
    fn try_from(raw: RawScoreRequest) -> Result<Self, String> {
        let features: [f64; 7] = raw.features.try_into().map_err(|f: Vec<f64>| format!("expected 7 features, got {}", f.len()))?;
        if features.iter().any(|f| !f.is_finite()) {
            return Err("features must be finite numbers".into());
        }
        Ok(ScoreRequest { transaction_id: raw.transaction_id, features })
    }
}
```

In a real fraud service the request would carry the raw payment (amount, channel, merchant) and the service would compute the features itself, with the same code the parity test checks. Either way, the rule is the one from Phase 8: validate at the edge, and give the client a 422 that says what's wrong.

## Versioned models, checked before they serve

A model file is a deployable artefact, like a binary. Treat it like one:

- **Every model has a version**, and every response and log line carries it. When a complaint arrives about a declined payment, you must be able to say which model scored it.
- **A model is checked before it serves.** On load, recompute the check values (the golden rows) and refuse the file if they don't match. The service reports **ready** (`/readyz`) only after a model has passed, so the load balancer doesn't send traffic to an instance with a broken model.
- **Swapping is atomic, and rollback is instant.** Requests in flight finish on the model they started with; new requests get the new one; the previous model stays in memory so rolling back doesn't need a file.
- **Only load model files you trust.** A pickle can run arbitrary code; a text or safetensors file can't, but a tampered one can still make bad decisions. Load from a location only your deployment pipeline can write, and check a hash.

The usual Rust shape is an `Arc<Model>` behind a lock that's held only long enough to clone the `Arc`:

```rust static
/// The model currently serving, swapped atomically when a new version is loaded.
pub struct Registry {
    active: RwLock<Arc<Model>>,
}

impl Registry {
    pub fn current(&self) -> Arc<Model> {
        Arc::clone(&self.active.read().unwrap())          // the read lock is held for nanoseconds
    }
    pub fn swap(&self, next: Model) -> Arc<Model> {
        std::mem::replace(&mut *self.active.write().unwrap(), Arc::new(next))
    }
}
```

`current()` hands each request its own `Arc`, so a swap never pulls a model out from under a running prediction: the old model is freed when the last request using it finishes. The `arc-swap` crate does the same without any lock, for services where even a brief read lock shows up in profiles. You'll build the full registry, with checks and rollback, in the exercises.

## Keep CPU work off the async threads

How long does a prediction take? Measure it before designing around it. This model is seven multiplications and an `exp`: well under a microsecond, so calling it directly inside the handler is right. A gradient-boosted model with 500 trees, or an ONNX network, can take milliseconds, and [Tokio in practice](/learn/professional-rust/tokio-in-practice) explained why that must not run on Tokio's worker threads: every other request on that thread would wait. The options:

- **`spawn_blocking`** for occasional heavy calls, as in the handler below.
- **A dedicated thread pool** (rayon, or a fixed set of threads fed by a channel) when scoring is the main work, so the number of threads doing CPU work matches the number of cores.
- **Sessions that need `&mut`.** ort's `Session::run` takes `&mut self` in 2.0, so one session can't serve concurrent requests through a shared reference. Keep a small pool of sessions (one per worker thread), or put each behind a `Mutex` and accept the queueing.

## Micro-batching

Models on GPUs, and vectorised CPU models, are far more efficient on a batch of 64 rows than on 64 single rows. **Dynamic micro-batching** collects requests that arrive close together: the first request opens a batch, and the batch is scored when it reaches a maximum size or a maximum wait (say 2 ms), whichever comes first. Each caller waits on a `oneshot` channel for its own answer.

It's a trade: every request may wait up to the maximum wait, in exchange for higher throughput. For a CPU logistic regression it's pure loss; for a neural network on a GPU, it can multiply throughput. Measure both ways. Triton Inference Server, TorchServe and text-embeddings-inference all batch like this; you'll build one in the exercises, tested on Tokio's paused clock so the waits are exact.

## Latency budgets, fallbacks and load shedding

The handler, compiled locally against axum 0.8.9 and Tokio 1.54. `AppState` holds the `Arc<Registry>` and an `Arc<Semaphore>`; `ScoreResponse` is a `Serialize` struct of the fields shown; `ApiError` turns into a 422 or a 503 with `Retry-After`; and `rules_fallback` is a few `if`s:

```rust static
async fn score(
    State(state): State<AppState>,
    payload: Result<Json<ScoreRequest>, JsonRejection>,
) -> Result<Json<ScoreResponse>, ApiError> {
    let Json(request) = payload?;
    // Shed load early: an honest 503 now is better than a timeout for everyone later.
    let Ok(_permit) = Arc::clone(&state.in_flight).try_acquire_owned() else {
        return Err(ApiError::Overloaded);
    };
    let model = state.registry.current();
    let version = model.version.clone();
    let features = request.features;
    let started = Instant::now();
    // A heavy model runs on the blocking pool; the budget bounds how long the caller waits.
    let scored = tokio::time::timeout(
        Duration::from_millis(20),
        tokio::task::spawn_blocking(move || model.predict(&features)),
    )
    .await;
    let (probability, source) = match scored {
        Ok(Ok(p)) => (p, "model"),
        Ok(Err(_)) | Err(_) => (rules_fallback(&features), "fallback"),   // never block a payment on the model
    };
    tracing::info!(txn = %request.transaction_id, %version, source, elapsed_us = started.elapsed().as_micros() as u64, "scored");
    Ok(Json(ScoreResponse { transaction_id: request.transaction_id, probability, model_version: version, source }))
}
```

Three defences are visible:

- **A deadline on the model call.** `timeout` bounds how long the caller waits. Note that it doesn't stop the blocking work, which runs to completion on its thread: another reason to keep the pool small and the model fast.
- **A fallback when the model can't answer**: simple rules (new device *and* abroad means review), clearly labelled `"source": "fallback"` in the response and the logs, and counted in a metric that alerts when it's more than a trickle.
- **Load shedding.** A `Semaphore` caps requests being scored at once. When it's full, `try_acquire_owned` fails at once and the service answers 503 with `Retry-After`. Under overload, refusing some requests quickly keeps the rest fast; accepting everything makes *every* request slow, and then everything times out.

Budgets are about **percentiles**. A mean of 3 ms with a p99 of 80 ms means one payment in a hundred misses its deadline. Record latencies in a histogram (fixed buckets, cheap to update, as Prometheus does), alert on p99 against the budget, and load-test before release with a tool such as `oha` or `k6`, watching p99 as the request rate rises. [Observability](/learn/backend/observability) covers the metrics side.

## Shadow mode and canaries

A new model version is validated offline, then trusted gradually:

1. **Shadow**: the candidate scores every request too, but its answer is only logged. After the response has been sent, the handler `tokio::spawn`s the shadow prediction, so it can never slow down or change a decision. Compare the two models' scores and decisions offline, on real traffic.
2. **Canary**: the candidate makes real decisions for a small share of traffic (say 5%, chosen by a stable hash of the card number so a card doesn't flip between models), with automatic rollback if its error rate or fallback rate rises.
3. **Full rollout**, keeping the previous version loaded for instant rollback.

The same discipline is described for Python services in [Serving machine learning models](/learn/backend/serving-ml-models); Rust's contribution is that a shadow model costs little enough to run on every request.

## Parity tests: prove Rust and Python agree

The Python model is the one the data scientists validated. The Rust service is only correct if it gives the same answers, and "the same" needs a number:

- Generate golden rows in Python (as above) from raw inputs, **including edge cases**: the night-time boundary, zero and huge amounts, every category.
- In Rust, compute features from the raw inputs, predict, and assert the largest absolute difference is below a tolerance. With parameters exported to 9 decimal places and `f64` arithmetic on both sides, `1e-6` is generous. Models evaluated in `f32` (most ONNX models) need about `1e-5`.
- Run it in CI on every change to the feature code, the model file or the runtime version, and as the model-load check in production.

When a parity test fails, the cause is almost always the features: a unit (pence or pounds), a boundary (`<` or `<=`), a missing category, or `log` instead of `log1p`. That's what the first exercise is about.

Production adds **drift monitoring**: the distribution of each input feature and of the scores, compared week by week with the training data, as in [Experiment tracking, saving models and monitoring](/learn/applied-ml/experiments-and-monitoring). The fraud data has drift built in: from May, stolen physical cards make up more of the fraud, which a model trained on January to April under-scores.

## Common mistakes

- **No deadline on the model call**, so a slow model makes payments time out instead of falling back.
- **A failed model load that still serves**: no check values, or readiness reported before the model passed them.
- **Responses without a model version**, so no one can tell which model made a decision.
- **Heavy inference on Tokio's worker threads.**
- **Parity tests on features instead of raw inputs**, so feature bugs go unnoticed.
- **Accepting all load**: no concurrency limit, so overload makes every request slow.
- **Micro-batching a model that doesn't benefit**, adding latency for nothing.
- **Logging full requests** with card numbers or personal data. Log the transaction id and the decision.

## How it's done at work

Teams serving models in Rust usually have: a model artefact store with versions and hashes; a CI pipeline that runs parity tests and a load test against each new model; a service like the one above with `/readyz` tied to model checks; metrics for latency percentiles, fallback rate, score distribution and the share of each decision; and dashboards comparing shadow and live models. Larger platforms use Triton or a vendor's serving platform for GPU models and keep Rust for the request path around them: validation, features, business rules, and fallbacks.

What reviewers look for: Is there a latency budget, and is it enforced? What happens when the model is slow, wrong or missing? Can a decision be traced to a model version? Is the parity test on raw inputs, in CI? Is load shed before it hurts?

## Practice

:::exercise rml-serve-parity A parity test against Python
Write the Rust side of the fraud model's feature code and the parity check:

- `features(t: &Txn) -> [f64; 7]`, matching the Python `features` function exactly: `ln(1 + pounds)` of the amount (`f64::ln_1p`), 1.0 if the channel is `"online"`, the two flags, the 24-hour count, 1.0 for the risky categories (`electronics`, `gift_cards`, `digital_goods`), and 1.0 if the hour is before 6;
- `parse_golden(line: &str) -> Result<(Txn, f64), String>` for lines like `6542,online,0,0,4,gift_cards,1,0.998754792` (amount in pence, channel, new device, country mismatch, transactions in 24 hours, category, hour, Python's probability);
- `max_parity_error(model: &Model, golden: &str) -> Result<f64, String>`: the largest absolute difference between `model.predict(&features(...))` and Python's probability over all non-blank lines. A line that doesn't parse is an error naming its 1-based line number.

The model's parameters, exported by the Python cell, are provided.

@@starter
struct Model {
    mean: [f64; 7],
    scale: [f64; 7],
    weights: [f64; 7],
    bias: f64,
}

impl Model {
    fn predict(&self, x: &[f64; 7]) -> f64 {
        let z: f64 = self.bias + (0..7).map(|i| self.weights[i] * (x[i] - self.mean[i]) / self.scale[i]).sum::<f64>();
        1.0 / (1.0 + (-z).exp())
    }
}

const FRAUD_LR_2025_04: Model = Model {
    mean: [3.230557719, 0.351885362, 0.024355651, 0.023279699, 0.169853768, 0.181053455, 0.021616863],
    scale: [0.946416927, 0.477558430, 0.154150749, 0.150790432, 0.459920927, 0.385062465, 0.145428932],
    weights: [0.724637916, 0.686236513, 0.448666337, 0.282011070, 0.876200236, 0.902240244, 0.507394699],
    bias: -7.498149867,
};

#[derive(Debug, PartialEq)]
struct Txn {
    amount_pence: u64,
    channel: String,
    new_device: bool,
    country_mismatch: bool,
    txns_last_24h: u32,
    merchant_category: String,
    hour: u8,
}

fn features(t: &Txn) -> [f64; 7] {
    todo!()
}

fn parse_golden(line: &str) -> Result<(Txn, f64), String> {
    todo!()
}

fn max_parity_error(model: &Model, golden: &str) -> Result<f64, String> {
    todo!()
}

@@solution
struct Model {
    mean: [f64; 7],
    scale: [f64; 7],
    weights: [f64; 7],
    bias: f64,
}

impl Model {
    fn predict(&self, x: &[f64; 7]) -> f64 {
        let z: f64 = self.bias + (0..7).map(|i| self.weights[i] * (x[i] - self.mean[i]) / self.scale[i]).sum::<f64>();
        1.0 / (1.0 + (-z).exp())
    }
}

const FRAUD_LR_2025_04: Model = Model {
    mean: [3.230557719, 0.351885362, 0.024355651, 0.023279699, 0.169853768, 0.181053455, 0.021616863],
    scale: [0.946416927, 0.477558430, 0.154150749, 0.150790432, 0.459920927, 0.385062465, 0.145428932],
    weights: [0.724637916, 0.686236513, 0.448666337, 0.282011070, 0.876200236, 0.902240244, 0.507394699],
    bias: -7.498149867,
};

#[derive(Debug, PartialEq)]
struct Txn {
    amount_pence: u64,
    channel: String,
    new_device: bool,
    country_mismatch: bool,
    txns_last_24h: u32,
    merchant_category: String,
    hour: u8,
}

fn flag(b: bool) -> f64 {
    if b { 1.0 } else { 0.0 }
}

fn features(t: &Txn) -> [f64; 7] {
    let risky = matches!(t.merchant_category.as_str(), "electronics" | "gift_cards" | "digital_goods");
    [
        (t.amount_pence as f64 / 100.0).ln_1p(),
        flag(t.channel == "online"),
        flag(t.new_device),
        flag(t.country_mismatch),
        t.txns_last_24h as f64,
        flag(risky),
        flag(t.hour < 6),
    ]
}

fn parse_flag(s: &str) -> Result<bool, String> {
    match s {
        "0" => Ok(false),
        "1" => Ok(true),
        _ => Err(format!("{s:?} isn't 0 or 1")),
    }
}

fn parse_golden(line: &str) -> Result<(Txn, f64), String> {
    let f: Vec<&str> = line.trim().split(',').collect();
    let [amount, channel, new_device, mismatch, count, category, hour, p] = f[..] else {
        return Err(format!("expected 8 fields, got {}", f.len()));
    };
    let txn = Txn {
        amount_pence: amount.parse().map_err(|_| format!("bad amount {amount:?}"))?,
        channel: channel.to_string(),
        new_device: parse_flag(new_device)?,
        country_mismatch: parse_flag(mismatch)?,
        txns_last_24h: count.parse().map_err(|_| format!("bad count {count:?}"))?,
        merchant_category: category.to_string(),
        hour: hour.parse().ok().filter(|h| *h < 24).ok_or_else(|| format!("bad hour {hour:?}"))?,
    };
    let p: f64 = p.parse().map_err(|_| format!("bad probability {p:?}"))?;
    Ok((txn, p))
}

fn max_parity_error(model: &Model, golden: &str) -> Result<f64, String> {
    let mut worst: f64 = 0.0;
    for (i, line) in golden.lines().enumerate() {
        if line.trim().is_empty() {
            continue;
        }
        let (txn, expected) = parse_golden(line).map_err(|e| format!("line {}: {e}", i + 1))?;
        worst = worst.max((model.predict(&features(&txn)) - expected).abs());
    }
    Ok(worst)
}

@@tests
const GOLDEN: &str = "6542,online,0,0,4,gift_cards,1,0.998754792
8748,online,0,0,2,electronics,23,0.403141727
9519,contactless,0,0,1,gift_cards,2,0.454737383
1297,online,0,0,1,grocery,15,0.002343143
329,online,0,0,0,transport,9,0.000141511
1734,online,0,0,0,grocery,17,0.000430284
";

fn txn(amount_pence: u64, channel: &str, category: &str, hour: u8) -> Txn {
    Txn { amount_pence, channel: channel.into(), new_device: false, country_mismatch: false, txns_last_24h: 0, merchant_category: category.into(), hour }
}

/// Rust agrees with Python on every golden row, to within 1e-6
#[test]
fn parity() {
    let error = max_parity_error(&FRAUD_LR_2025_04, GOLDEN).unwrap();
    assert!(error < 1e-6, "largest difference from Python: {error:e}");
}

/// Each feature, including the boundaries
#[test]
fn feature_values() {
    let f = features(&txn(10_000, "online", "digital_goods", 5));
    assert!((f[0] - 101f64.ln()).abs() < 1e-12, "log(1 + pounds), not pence: {}", f[0]);
    assert_eq!(&f[1..], &[1.0, 0.0, 0.0, 0.0, 1.0, 1.0]);
    assert_eq!(features(&txn(0, "contactless", "fuel", 6)), [0.0; 7], "06:00 is not night; 0 pence gives ln(1) = 0");
}

/// Parses golden lines and reports bad ones with their line number
#[test]
fn parsing() {
    let (t, p) = parse_golden("6542,online,0,1,4,gift_cards,1,0.998754792").unwrap();
    assert_eq!(t, Txn { amount_pence: 6542, channel: "online".into(), new_device: false, country_mismatch: true, txns_last_24h: 4, merchant_category: "gift_cards".into(), hour: 1 });
    assert_eq!(p, 0.998754792);
    assert!(parse_golden("6542,online,0,0,4,gift_cards,1").is_err());
    assert!(parse_golden("6542,online,2,0,4,gift_cards,1,0.5").is_err(), "flags are 0 or 1");
    assert!(parse_golden("6542,online,0,0,4,gift_cards,24,0.5").is_err(), "hours are 0-23");
    let err = max_parity_error(&FRAUD_LR_2025_04, "6542,online,0,0,4,gift_cards,1,0.998754792

bad").unwrap_err();
    assert!(err.contains("line 3"), "{err}");
}

/// A feature bug shows up as a parity failure
#[test]
fn catches_bugs() {
    let shifted = GOLDEN.replace(",1,0.998754792", ",7,0.998754792");   // the same payment at 07:00
    assert!(max_parity_error(&FRAUD_LR_2025_04, &shifted).unwrap() > 0.01);
}

@@hint
`features` returns an array literal of seven `f64`s. `(t.amount_pence as f64 / 100.0).ln_1p()` is `log1p` of pounds; `matches!(t.merchant_category.as_str(), "electronics" | "gift_cards" | "digital_goods")` tests the category.

@@hint
In `parse_golden`, split on commas into a `Vec<&str>` and destructure with a slice pattern: `let [amount, channel, ..., p] = f[..] else { return Err(...) };`. In `max_parity_error`, track the largest `(predicted - expected).abs()` with `f64::max`.
:::

:::exercise rml-serve-registry A model registry with checks and rollback
Build the registry the service uses. A `Model` (provided) has a version, weights and a bias. Write:

- `Registry::new(model: Model, check: &[(Vec<f64>, f64)]) -> Result<Registry, String>`: refuse to start with a model that fails its checks;
- `current(&self) -> Arc<Model>`;
- `load(&self, model: Model, check: &[(Vec<f64>, f64)]) -> Result<(), String>`: every check input must predict within `1e-6` of its expected output, and the version must differ from the current one. On success, swap it in and keep the old model as `previous`; on failure, change nothing;
- `rollback(&self) -> Result<(), String>`: swap `previous` back in (and the rolled-back model becomes `previous`), or an error if there's none.

Requests that already hold an `Arc<Model>` keep using it after a swap.

@@starter
use std::sync::{Arc, Mutex, RwLock};

#[derive(Debug)]
struct Model {
    version: String,
    weights: Vec<f64>,
    bias: f64,
}

impl Model {
    fn predict(&self, x: &[f64]) -> f64 {
        let z = self.bias + self.weights.iter().zip(x).map(|(w, x)| w * x).sum::<f64>();
        1.0 / (1.0 + (-z).exp())
    }
}

struct Registry {
    active: RwLock<Arc<Model>>,
    previous: Mutex<Option<Arc<Model>>>,
}

impl Registry {
    fn new(model: Model, check: &[(Vec<f64>, f64)]) -> Result<Registry, String> {
        todo!()
    }

    fn current(&self) -> Arc<Model> {
        todo!()
    }

    fn load(&self, model: Model, check: &[(Vec<f64>, f64)]) -> Result<(), String> {
        todo!()
    }

    fn rollback(&self) -> Result<(), String> {
        todo!()
    }
}

@@solution
use std::sync::{Arc, Mutex, RwLock};

#[derive(Debug)]
struct Model {
    version: String,
    weights: Vec<f64>,
    bias: f64,
}

impl Model {
    fn predict(&self, x: &[f64]) -> f64 {
        let z = self.bias + self.weights.iter().zip(x).map(|(w, x)| w * x).sum::<f64>();
        1.0 / (1.0 + (-z).exp())
    }
}

struct Registry {
    active: RwLock<Arc<Model>>,
    previous: Mutex<Option<Arc<Model>>>,
}

fn verify(model: &Model, check: &[(Vec<f64>, f64)]) -> Result<(), String> {
    for (i, (input, expected)) in check.iter().enumerate() {
        if input.len() != model.weights.len() {
            return Err(format!("check {i}: expected {} features, got {}", model.weights.len(), input.len()));
        }
        let got = model.predict(input);
        if (got - expected).abs() > 1e-6 {
            return Err(format!("model {} failed check {i}: expected {expected}, got {got}", model.version));
        }
    }
    Ok(())
}

impl Registry {
    fn new(model: Model, check: &[(Vec<f64>, f64)]) -> Result<Registry, String> {
        verify(&model, check)?;
        Ok(Registry { active: RwLock::new(Arc::new(model)), previous: Mutex::new(None) })
    }

    fn current(&self) -> Arc<Model> {
        Arc::clone(&self.active.read().unwrap())
    }

    fn load(&self, model: Model, check: &[(Vec<f64>, f64)]) -> Result<(), String> {
        verify(&model, check)?;
        let mut previous = self.previous.lock().unwrap();     // lock order: previous, then active
        let mut active = self.active.write().unwrap();
        if active.version == model.version {
            return Err(format!("version {} is already serving", model.version));
        }
        let old = std::mem::replace(&mut *active, Arc::new(model));
        *previous = Some(old);
        Ok(())
    }

    fn rollback(&self) -> Result<(), String> {
        let mut previous = self.previous.lock().unwrap();
        let mut active = self.active.write().unwrap();
        let back = previous.take().ok_or("there's no previous model to roll back to")?;
        let rolled_back = std::mem::replace(&mut *active, back);
        *previous = Some(rolled_back);
        Ok(())
    }
}

@@tests
use std::thread;

fn model(version: &str, w: f64) -> Model {
    Model { version: version.into(), weights: vec![w, 0.0], bias: 0.0 }
}

fn checks(w: f64) -> Vec<(Vec<f64>, f64)> {
    vec![(vec![1.0, 5.0], 1.0 / (1.0 + (-w).exp())), (vec![0.0, 0.0], 0.5)]
}

/// Starts only with a model that passes its checks
#[test]
fn starts_checked() {
    assert!(Registry::new(model("v1", 2.0), &checks(2.0)).is_ok());
    assert!(Registry::new(model("v1", 2.0), &checks(3.0)).is_err());
    assert!(Registry::new(model("v1", 2.0), &[(vec![1.0], 0.5)]).is_err(), "wrong number of features");
}

/// Loading swaps the model; a failed check or a repeated version changes nothing
#[test]
fn loads() {
    let r = Registry::new(model("v1", 2.0), &checks(2.0)).unwrap();
    assert!(r.load(model("v2", 1.0), &checks(2.0)).is_err(), "v2 fails v2's checks");
    assert_eq!(r.current().version, "v1");
    assert!(r.load(model("v1", 2.0), &checks(2.0)).is_err(), "already serving v1");
    r.load(model("v2", 1.0), &checks(1.0)).unwrap();
    assert_eq!(r.current().version, "v2");
}

/// In-flight requests keep their model; rollback goes back and forth
#[test]
fn swap_and_rollback() {
    let r = Registry::new(model("v1", 2.0), &checks(2.0)).unwrap();
    assert!(r.rollback().is_err(), "nothing to roll back to yet");
    let in_flight = r.current();
    r.load(model("v2", 1.0), &checks(1.0)).unwrap();
    assert_eq!(in_flight.version, "v1", "a request that started on v1 finishes on v1");
    r.rollback().unwrap();
    assert_eq!(r.current().version, "v1");
    r.rollback().unwrap();
    assert_eq!(r.current().version, "v2", "rolling back a rollback returns to v2");
}

/// Readers on other threads always see a whole model
#[test]
fn concurrent_readers() {
    let r = Registry::new(model("v1", 2.0), &checks(2.0)).unwrap();
    thread::scope(|s| {
        for _ in 0..4 {
            s.spawn(|| {
                for _ in 0..2_000 {
                    let m = r.current();
                    let expected = if m.version == "v1" { 2.0 } else { 1.0 };
                    assert_eq!(m.weights[0], expected);
                }
            });
        }
        for i in 0..50 {
            if i % 2 == 0 {
                r.load(model("v2", 1.0), &checks(1.0)).unwrap();
            } else {
                r.rollback().unwrap();
            }
        }
    });
}

@@hint
Write a `verify(model, check)` helper first and use it in `new` and `load`. `current` is `Arc::clone(&self.active.read().unwrap())`.

@@hint
In `load` and `rollback`, take both locks in the same order every time (say `previous`, then `active`) and use `std::mem::replace(&mut *active, new_arc)` to swap, keeping what it returns.
:::

:::exercise rml-serve-batcher A micro-batcher
Build the batcher. `Batcher::start(max_batch, max_wait, score_batch)` spawns a task that owns the receiving end of an `mpsc` channel of `(features, oneshot::Sender<f64>)`:

- it waits for a first request, then keeps collecting until it has `max_batch` requests **or** `max_wait` has passed since the first one arrived, whichever comes first;
- it calls `score_batch` once with the whole batch and sends each result to its own request's `oneshot`;
- it stops when every `Batcher` handle has been dropped.

`score(&self, features) -> Option<f64>` sends one request and awaits its answer (`None` if the batcher has stopped). The tests use a paused clock and record the size of every batch.

@@starter
use std::time::Duration;
use tokio::sync::{mpsc, oneshot};
use tokio::time::{timeout_at, Instant};

type Request = (Vec<f64>, oneshot::Sender<f64>);

#[derive(Clone)]
struct Batcher {
    tx: mpsc::Sender<Request>,
}

impl Batcher {
    fn start<F>(max_batch: usize, max_wait: Duration, score_batch: F) -> Batcher
    where
        F: Fn(&[Vec<f64>]) -> Vec<f64> + Send + 'static,
    {
        todo!()
    }

    async fn score(&self, features: Vec<f64>) -> Option<f64> {
        todo!()
    }
}

@@solution
use std::time::Duration;
use tokio::sync::{mpsc, oneshot};
use tokio::time::{timeout_at, Instant};

type Request = (Vec<f64>, oneshot::Sender<f64>);

#[derive(Clone)]
struct Batcher {
    tx: mpsc::Sender<Request>,
}

async fn run<F>(mut rx: mpsc::Receiver<Request>, max_batch: usize, max_wait: Duration, score_batch: F)
where
    F: Fn(&[Vec<f64>]) -> Vec<f64>,
{
    while let Some(first) = rx.recv().await {
        let deadline = Instant::now() + max_wait;
        let mut batch = vec![first];
        while batch.len() < max_batch {
            match timeout_at(deadline, rx.recv()).await {
                Ok(Some(request)) => batch.push(request),
                Ok(None) | Err(_) => break,     // all senders gone, or the wait is over
            }
        }
        let (inputs, replies): (Vec<Vec<f64>>, Vec<oneshot::Sender<f64>>) = batch.into_iter().unzip();
        for (reply, score) in replies.into_iter().zip(score_batch(&inputs)) {
            let _ = reply.send(score);         // the caller may have given up
        }
    }
}

impl Batcher {
    fn start<F>(max_batch: usize, max_wait: Duration, score_batch: F) -> Batcher
    where
        F: Fn(&[Vec<f64>]) -> Vec<f64> + Send + 'static,
    {
        let (tx, rx) = mpsc::channel(1024);
        tokio::spawn(run(rx, max_batch.max(1), max_wait, score_batch));
        Batcher { tx }
    }

    async fn score(&self, features: Vec<f64>) -> Option<f64> {
        let (reply, answer) = oneshot::channel();
        self.tx.send((features, reply)).await.ok()?;
        answer.await.ok()
    }
}

@@tests
use std::sync::{Arc, Mutex};
use tokio::task::JoinSet;

/// A batcher whose model sums the features, recording each batch's size.
fn summing(max_batch: usize, max_wait_ms: u64) -> (Batcher, Arc<Mutex<Vec<usize>>>) {
    let sizes = Arc::new(Mutex::new(Vec::new()));
    let seen = Arc::clone(&sizes);
    let b = Batcher::start(max_batch, Duration::from_millis(max_wait_ms), move |rows: &[Vec<f64>]| {
        seen.lock().unwrap().push(rows.len());
        rows.iter().map(|r| r.iter().sum()).collect()
    });
    (b, sizes)
}

/// Requests arriving together share one batch, and each gets its own answer
#[tokio::test(start_paused = true)]
async fn one_batch() {
    let (b, sizes) = summing(8, 2);
    let mut calls = JoinSet::new();
    for i in 0..3 {
        let b = b.clone();
        calls.spawn(async move { (i, b.score(vec![i as f64, 10.0]).await) });
    }
    let mut results = calls.join_all().await;
    results.sort_by_key(|r| r.0);
    assert_eq!(results, vec![(0, Some(10.0)), (1, Some(11.0)), (2, Some(12.0))]);
    assert_eq!(*sizes.lock().unwrap(), vec![3]);
}

/// Full batches go at once; the remainder waits for max_wait
#[tokio::test(start_paused = true)]
async fn splits_by_size() {
    let (b, sizes) = summing(4, 2);
    let mut calls = JoinSet::new();
    for i in 0..10 {
        let b = b.clone();
        calls.spawn(async move { b.score(vec![i as f64]).await });
    }
    let results = calls.join_all().await;
    assert_eq!(results.iter().flatten().sum::<f64>(), 45.0);
    assert_eq!(*sizes.lock().unwrap(), vec![4, 4, 2]);
}

/// A lone request waits exactly max_wait, then is scored alone
#[tokio::test(start_paused = true)]
async fn waits_for_max_wait() {
    let (b, sizes) = summing(8, 5);
    let start = Instant::now();
    assert_eq!(b.score(vec![1.5]).await, Some(1.5));
    assert_eq!(start.elapsed(), Duration::from_millis(5));
    assert_eq!(*sizes.lock().unwrap(), vec![1]);
}

/// Requests far apart get separate batches
#[tokio::test(start_paused = true)]
async fn separate_batches() {
    let (b, sizes) = summing(8, 2);
    b.score(vec![1.0]).await;
    tokio::time::sleep(Duration::from_millis(50)).await;
    b.score(vec![2.0]).await;
    assert_eq!(*sizes.lock().unwrap(), vec![1, 1]);
}

@@hint
Spawn an `async fn run(rx, max_batch, max_wait, score_batch)` that loops `while let Some(first) = rx.recv().await`, sets `let deadline = Instant::now() + max_wait;`, and collects more with `timeout_at(deadline, rx.recv())` until the batch is full or the timeout fires.

@@hint
Split the batch into inputs and reply senders with `unzip()`, call `score_batch(&inputs)` once, then `zip` the replies with the scores and `send` each one.
:::

:::exercise rml-serve-histogram A latency histogram
Prometheus-style histograms count observations into fixed buckets, so recording is cheap and percentiles can be estimated from the counts. Write `Histogram`:

- `new(bounds_us: Vec<u64>)`: bucket upper bounds in microseconds, ascending; there's one more bucket for anything above the last bound;
- `record(&mut self, us: u64)`: add one observation to the first bucket whose bound is `>=` it;
- `quantile(&self, q: f64) -> Option<u64>`: the upper bound of the bucket holding the observation at rank `ceil(q × count)` (at least rank 1); `None` if there are no observations, and `u64::MAX` if it falls in the overflow bucket;
- `share_over(&self, budget_us: u64) -> f64`: the fraction of observations in buckets whose bound is above `budget_us` (so `budget_us` should be one of the bounds); 0.0 when empty.

@@starter
struct Histogram {
    bounds_us: Vec<u64>,
    counts: Vec<u64>,
    total: u64,
}

impl Histogram {
    fn new(bounds_us: Vec<u64>) -> Histogram {
        let counts = vec![0; bounds_us.len() + 1];
        Histogram { bounds_us, counts, total: 0 }
    }

    fn record(&mut self, us: u64) {
        todo!()
    }

    fn quantile(&self, q: f64) -> Option<u64> {
        todo!()
    }

    fn share_over(&self, budget_us: u64) -> f64 {
        todo!()
    }
}

@@solution
struct Histogram {
    bounds_us: Vec<u64>,
    counts: Vec<u64>,
    total: u64,
}

impl Histogram {
    fn new(bounds_us: Vec<u64>) -> Histogram {
        let counts = vec![0; bounds_us.len() + 1];
        Histogram { bounds_us, counts, total: 0 }
    }

    fn bound(&self, bucket: usize) -> u64 {
        self.bounds_us.get(bucket).copied().unwrap_or(u64::MAX)
    }

    fn record(&mut self, us: u64) {
        let bucket = self.bounds_us.partition_point(|&b| b < us);
        self.counts[bucket] += 1;
        self.total += 1;
    }

    fn quantile(&self, q: f64) -> Option<u64> {
        if self.total == 0 {
            return None;
        }
        let rank = ((q * self.total as f64).ceil() as u64).clamp(1, self.total);
        let mut seen = 0;
        for (bucket, &count) in self.counts.iter().enumerate() {
            seen += count;
            if seen >= rank {
                return Some(self.bound(bucket));
            }
        }
        None
    }

    fn share_over(&self, budget_us: u64) -> f64 {
        if self.total == 0 {
            return 0.0;
        }
        let over: u64 = (0..self.counts.len()).filter(|&b| self.bound(b) > budget_us).map(|b| self.counts[b]).sum();
        over as f64 / self.total as f64
    }
}

@@tests
fn latency_histogram() -> Histogram {
    Histogram::new(vec![500, 1_000, 2_000, 5_000, 10_000, 20_000, 50_000])
}

/// Observations land in the first bucket whose bound is at least the value
#[test]
fn buckets() {
    let mut h = latency_histogram();
    for us in [0, 500, 501, 1_000, 60_000] {
        h.record(us);
    }
    assert_eq!(h.counts, vec![2, 2, 0, 0, 0, 0, 0, 1]);
    assert_eq!(h.total, 5);
}

/// Percentiles come from the bucket bounds
#[test]
fn quantiles() {
    let mut h = latency_histogram();
    assert_eq!(h.quantile(0.5), None);
    for _ in 0..90 {
        h.record(800);       // fast: the 1,000 µs bucket
    }
    for _ in 0..9 {
        h.record(4_000);     // slower: the 5,000 µs bucket
    }
    h.record(35_000);        // one very slow request: the 50,000 µs bucket
    assert_eq!(h.quantile(0.5), Some(1_000));
    assert_eq!(h.quantile(0.9), Some(1_000), "rank 90 is the last fast request");
    assert_eq!(h.quantile(0.95), Some(5_000));
    assert_eq!(h.quantile(0.99), Some(5_000));
    assert_eq!(h.quantile(1.0), Some(50_000));
    assert_eq!(h.quantile(0.0), Some(1_000), "rank is at least 1");
}

/// The overflow bucket and the share over budget
#[test]
fn overflow_and_budget() {
    let mut h = latency_histogram();
    assert_eq!(h.share_over(20_000), 0.0);
    for us in [300, 900, 15_000, 25_000, 90_000] {
        h.record(us);
    }
    assert_eq!(h.quantile(1.0), Some(u64::MAX));
    assert!((h.share_over(20_000) - 0.4).abs() < 1e-12, "{}", h.share_over(20_000));
    assert!((h.share_over(1_000) - 0.6).abs() < 1e-12);
}

@@hint
`self.bounds_us.partition_point(|&b| b < us)` returns the index of the first bound that is `>= us` (or the length, which is the overflow bucket). That's `record` in two lines.

@@hint
For `quantile`, compute the rank, then walk the counts adding them up until the running total reaches the rank; return that bucket's bound (`u64::MAX` past the last bound).
:::

:::quiz rml-serve-check Quick check
? The fraud model times out on 0.5% of requests during a traffic peak. What should the service do with those payments?
- [ ] Wait for the model, however long it takes
- [ ] Decline them, to be safe
- [x] Decide with the labelled rules fallback, and alert if the fallback rate keeps rising
> Blocking or declining payments costs more than the fraud a few unscored payments might let through.

? A new model version loads, but its check values don't match the golden rows. What should happen?
- [x] It's refused; the current version keeps serving and the deployment fails loudly
- [ ] It serves anyway, with a warning in the logs
- [ ] The service restarts until it passes
> A model that fails its checks has a feature, export or version mismatch; it must never take traffic.

? Your parity test passes on precomputed features but production scores differ from Python. Where's the bug likely to be?
- [ ] In the logistic regression maths
- [x] In the feature code, which the test didn't cover: the parity test should start from raw inputs
- [ ] In serde
> Units, boundaries and missing categories in feature code are the usual culprits.

? Should you add micro-batching with a 2 ms wait to a CPU logistic regression that takes 1 microsecond per row?
- [ ] Yes, batching always increases throughput
- [x] No: it adds up to 2 ms of latency and saves almost nothing
- [ ] Yes, because Tokio requires it
> Batching pays off when per-call overhead dominates, as on GPUs or with large vectorised models.

? Under a traffic spike, the service accepts every request and p99 latency climbs past the budget for everyone. What helps most?
- [ ] A longer client timeout
- [x] A concurrency limit that answers 503 with Retry-After when it's full
- [ ] Logging every request
> Shedding some load quickly keeps the rest within budget.
:::

## What's next

[Project: port your match model to Rust](/learn/rust-for-ml/project-port-match-model) applies the same port-and-prove workflow to a three-outcome model, end to end.
