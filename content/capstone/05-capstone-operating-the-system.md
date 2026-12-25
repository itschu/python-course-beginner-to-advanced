---
title: "Capstone, part 2: operating the system"
summary: Keep a deployed model healthy - compare a challenger with the champion using a paired bootstrap, decide when to promote, run health checks on data and predictions, and wire the weekly job, the API and monitoring together.
minutes: 120
kind: project
---

Part 1 showed the system runs end to end on a replayed season, and that on the test season it found no edge. That doesn't make the operating work pointless: a model that is roughly as good as the market still has to be kept healthy, and the same tools apply to any model you deploy. Real operation adds the questions that never stop: *Is the model still healthy? Is this new version actually better? When should we retrain, and when should we roll back?* This lesson builds the tools that answer them, and puts the whole system together.

## The weekly cycle

```text
Monday 06:00   pipeline: ingest last week's results, validate, load     (data pipelines lesson)
               retrain: fit the challenger on everything known                   (part 1)
               evaluate: challenger vs champion on recent matches               (this lesson)
               promote the challenger only if it's convincingly better
               batch-predict this week's fixtures with the champion; store them
Any time       API serves stored predictions and on-demand ones; logs every call (Phase 8)
Daily          health checks: data freshness, drift, performance vs the market  (this lesson)
```

Every model version gets an ID; every prediction records the version that made it. Rolling back means switching the "champion" pointer to the previous version, which takes seconds. [Shipping models safely](/learn/capstone/shipping-models-safely) builds the gates and release steps around that pointer; this lesson is about the decisions it serves.

## Champion versus challenger

Suppose someone proposes a change: halve the time decay (ξ = 0.002 instead of 0.004), so older matches count more. Is the new version (the **challenger**) better than the deployed one (the **champion**)?

Compare them on the **same matches**, and look at the per-match difference in log loss. Because both models face the same matches, the difference is much less noisy than either score alone: that's a **paired** comparison. A **paired bootstrap** (resample matches, recompute the mean difference) gives a confidence interval. This cell replays the 2025-26 season week by week for both versions, so it takes a few seconds:

```python
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import PoissonRegressor

matches = pd.concat([pd.read_csv("data/matches.csv", parse_dates=["Date"]),
                     pd.read_csv("data/matches_2025_26.csv", parse_dates=["Date"])], ignore_index=True)
TEAMS = sorted(matches["HomeTeam"].unique())
INDEX = {t: i for i, t in enumerate(TEAMS)}

def design(df):
    n, T = len(df), len(TEAMS)
    h, a, r = df["HomeTeam"].map(INDEX).to_numpy(), df["AwayTeam"].map(INDEX).to_numpy(), np.arange(len(df))
    X_home, X_away = np.zeros((n, 2 * T + 1)), np.zeros((n, 2 * T + 1))
    X_home[r, h] = 1; X_home[r, T + a] = 1; X_home[:, -1] = 1
    X_away[r, a] = 1; X_away[r, T + h] = 1
    return X_home, X_away

def outcome_probs(lam_home, lam_away):
    g = np.arange(11)
    grid = stats.poisson.pmf(g[None, :], lam_home[:, None])[:, :, None] * stats.poisson.pmf(g[None, :], lam_away[:, None])[:, None, :]
    grid /= grid.sum(axis=(1, 2), keepdims=True)
    return np.column_stack([(grid * np.triu(np.ones((11, 11)), 1)).sum(axis=(1, 2)), np.trace(grid, axis1=1, axis2=2),
                            (grid * np.tril(np.ones((11, 11)), -1)).sum(axis=(1, 2))])

def replay(decay):
    """Weekly walk-forward over 2025-26; returns each match's log loss."""
    season = matches[matches["Season"] == "2025-26"]
    losses = []
    for _, fixtures in season.groupby(season["Date"].dt.to_period("W-SUN"), sort=True):
        history = matches[matches["Date"] < fixtures["Date"].min()]
        X_home, X_away = design(history)
        w = np.exp(-decay * (fixtures["Date"].min() - history["Date"]).dt.days.to_numpy())
        model = PoissonRegressor(alpha=1e-3, max_iter=1000).fit(
            np.vstack([X_home, X_away]), np.concatenate([history["FTHG"], history["FTAG"]]), sample_weight=np.concatenate([w, w]))
        f_home, f_away = design(fixtures)
        probs = outcome_probs(model.predict(f_home), model.predict(f_away))
        outcome = fixtures["FTR"].map({"A": 0, "D": 1, "H": 2}).to_numpy()
        losses.append(-np.log(probs[np.arange(len(fixtures)), outcome]))
    return np.concatenate(losses)

champion, challenger = replay(0.004), replay(0.002)
diff = challenger - champion                      # negative = challenger better on that match
rng = np.random.default_rng(0)
boot = np.array([diff[rng.integers(0, len(diff), len(diff))].mean() for _ in range(5000)])
low, high = np.percentile(boot, [2.5, 97.5])
print(f"champion log loss {champion.mean():.4f}, challenger {challenger.mean():.4f}")
print(f"mean difference {diff.mean():+.4f}, 95% interval {low:+.4f} to {high:+.4f}")
print(f"share of resamples where the challenger is better: {np.mean(boot < 0):.2f}")
```

The challenger looks better (1.0648 against 1.0701), and 90% of resamples favour it. That's tempting, but the 95% interval for the difference runs from −0.0133 to +0.0029, so it still includes zero: a season this noisy can produce a gap like that by luck. The right call is **don't promote yet**. Keep collecting evidence, for example by running the challenger in **shadow mode** (making and logging predictions that nobody acts on) and comparing again as results arrive, or by checking it on more seasons or leagues. Decide in advance how much evidence you need (the `should_promote` rule below), so the decision isn't made by whoever is most excited.

This is the discipline that keeps production models from drifting through a series of changes that were each "slightly better" by luck.

## Health checks

A model can't tell you it's broken. Automated checks run daily and raise alerts: is the data fresh, is performance holding up against the market, and have the model's inputs or outputs drifted? The drift check is the one that's easy to get wrong. [Experiment tracking, saving models and monitoring](/learn/applied-ml/experiments-and-monitoring) showed that the population stability index (PSI) is noisy on small samples: with $B$ bins, $n_{\text{ref}}$ reference rows and $n_{\text{cur}}$ current rows, it averages about $(B - 1)(1/n_{\text{ref}} + 1/n_{\text{cur}})$ even when **nothing has changed**. With a reference of 100 predictions, 100 recent ones and 10 bins, that noise floor is 0.18, uncomfortably close to the popular "0.25 means major shift" rule.

This cell runs the daily checks on the deployed model's 2025-26 predictions three ways: the naive design (the season's first 100 predictions as the reference, 10 bins, a fixed 0.25 threshold), the same reference with a threshold from resampling, and a better design that uses the whole previous season as the reference, 5 bins, and a resampled threshold.

```python
import numpy as np
import pandas as pd

preds = pd.concat([pd.read_csv("data/poisson_predictions.csv", parse_dates=["Date"]),
                   pd.read_csv("data/poisson_predictions_2025_26.csv", parse_dates=["Date"])], ignore_index=True)
log = preds[preds["Season"] == "2025-26"].reset_index(drop=True)       # the deployed model's predictions
odds = log[["AvgA", "AvgD", "AvgH"]].to_numpy()
market = (1 / odds) / (1 / odds).sum(axis=1, keepdims=True)
outcome = log["FTR"].map({"A": 0, "D": 1, "H": 2}).to_numpy()
rows = np.arange(len(log))
model_loss = -np.log(log[["pA", "pD", "pH"]].to_numpy()[rows, outcome])
market_loss = -np.log(market[rows, outcome])

def psi(expected, actual, n_bins=10):
    expected, actual = np.asarray(expected, dtype=float), np.asarray(actual, dtype=float)
    edges = np.quantile(expected, np.linspace(0, 1, n_bins + 1)[1:-1])
    e = np.clip(np.bincount(np.searchsorted(edges, expected, side="right"), minlength=n_bins) / len(expected), 1e-6, None)
    a = np.clip(np.bincount(np.searchsorted(edges, actual, side="right"), minlength=n_bins) / len(actual), 1e-6, None)
    return float(np.sum((a - e) * np.log(a / e)))

def psi_threshold(reference, n_current, n_bins=10, n_sims=500, quantile=0.99, seed=0):
    """The PSI that two samples drawn from the reference itself exceed only 1% of the time (Applied ML)."""
    rng = np.random.default_rng(seed)
    reference = np.asarray(reference, dtype=float)
    sims = [psi(rng.choice(reference, len(reference)), rng.choice(reference, n_current), n_bins) for _ in range(n_sims)]
    return float(np.quantile(sims, quantile))

def health(as_of, latest_result, gap_50, psi_value, psi_limit):
    alerts = []
    if (as_of - latest_result).days > 9:
        alerts.append("STALE DATA")
    if gap_50 > 0.08:
        alerts.append(f"PERFORMANCE {gap_50:+.3f}")
    if psi_value > psi_limit:
        alerts.append("DRIFT")
    return alerts or "OK"

designs = {
    "A: first 100 predictions, 10 bins, fixed 0.25": (log.loc[:99, "pH"].to_numpy(), 10, None),
    "B: same reference, threshold from resampling": (log.loc[:99, "pH"].to_numpy(), 10, "resample"),
    "C: last season (380), 5 bins, from resampling": (preds.loc[preds["Season"] == "2024-25", "pH"].to_numpy(), 5, "resample"),
}
for name, (reference, n_bins, rule) in designs.items():
    print(name)
    for check_date in pd.to_datetime(["2025-12-01", "2026-01-05", "2026-04-27", "2026-05-25"]):
        seen = log[log["Date"] < check_date]
        gap = (model_loss[seen.index] - market_loss[seen.index])[-50:].mean()
        recent = seen["pH"].to_numpy()[-100:]
        limit = 0.25 if rule is None else psi_threshold(reference, len(recent), n_bins)
        value = psi(reference, recent, n_bins)
        print(f"  {check_date.date()}: gap {gap:+.3f}, PSI {value:.2f} (limit {limit:.2f}) "
              f"-> {health(check_date, seen['Date'].max(), gap, value, limit)}")

# Does design C still catch a real fault? From match 250, a pipeline bug swaps the home and away columns.
reference, n_bins, _ = designs["C: last season (380), 5 bins, from resampling"]
broken = log["pH"].to_numpy().copy()
broken[250:] = log["pA"].to_numpy()[250:]
recent = broken[180:280]                                    # the last 100 predictions at match 280
print(f"\nbug at match 250, checked at match 280: PSI {psi(reference, recent, n_bins):.2f}, "
      f"limit {psi_threshold(reference, len(recent), n_bins):.2f}")
```

Read the three designs in turn:

- **A fires a drift alert in April** (PSI 0.29). With 100 rows a side and 10 bins, noise alone averages 0.18, so 0.29 is not surprising. Meanwhile the performance check is quiet: over the last 50 matches the model is only 0.011 worse than the market. Someone would be paged to investigate nothing.
- **B keeps the same data but asks the right question**: how big does PSI get when both samples come from the reference itself? The answer for these sample sizes is a limit of about 0.5, so 0.29 is well within noise and nothing fires.
- **C** is the design to deploy. A reference of 380 predictions (last season) instead of 100 and 5 bins instead of 10 cut the noise, so the resampled limit drops to about 0.18 and the PSI values sit far below it all season. It also exists on day one: design A's reference isn't complete until the 100th prediction, on 19 October, so it can't check the start of the season at all.
- **All three report stale data in late May.** The season ended on 3 May. In the real system, the freshness check would be paused during the summer break.

And the last line is the check that matters: a quiet alert is only useful if it still fires on a real fault. When a pipeline bug swaps the home and away columns from match 250, design C's PSI reaches 0.29 against a limit of 0.18 by match 280, three rounds later, before a single affected result is known.

Three lessons from this:

- **Know the noise floor before you set a threshold.** Use the formula as a quick check, and a threshold from resampling the reference for the real alert. It accounts for the sample sizes and bins automatically.
- **Prefer bigger windows and fewer bins** when samples are small, and a reference that represents normal operation (a full season), not one moment of it.
- **A drift alert is a reason to look, not proof of a problem.** Check performance against the benchmark before acting, and design checks to be **quiet when things are fine**: an alert that fires every week gets ignored, and then it misses the real one.

## When to retrain

| Strategy | When | Trade-off |
| --- | --- | --- |
| **Scheduled** | Every week, after the pipeline | Simple and predictable; the default here |
| **Triggered** | When drift or performance alerts fire | Reacts to problems; needs good alerts |
| **Continuous** | Online learning, every new example | Rarely worth the complexity for weekly data |

Retraining refits the **same** model design on new data; it can be automatic. Changing the **design** (new features, new hyperparameters, a new model type) creates a challenger that must earn promotion, as above.

## Putting it together

The pieces you've built across the course map straight onto the running system:

| Piece | Built in | In production |
| --- | --- | --- |
| Data pipeline with validation and upserts | [Data pipelines and data quality](/learn/capstone/data-pipelines) | Scheduled job (GitHub Actions or an orchestrator) |
| Goal model, weekly walk-forward | Phase 6, capstone part 1 | Retrain step of the job; versioned with `joblib` and metadata |
| Blend and value-bet rules | Phase 6 | Batch prediction step; stored in the database |
| Prediction API with logging | Phase 8, `backend/` | FastAPI service in Docker, on a hosting platform |
| Champion/challenger and health checks | This lesson | Evaluation step and a daily monitoring job with alerts |
| Quality gates, registry aliases, canary and rollback | [Shipping models safely](/learn/capstone/shipping-models-safely) | CI checks on every change; a release that can be undone in seconds |
| Logs, metrics, traces and SLOs | [Observability](/learn/backend/observability) | Dashboards and alerts for the API itself |

## Practice

:::exercise ops-bootstrap A paired bootstrap
Write `paired_bootstrap(loss_new, loss_old, n_resamples=2000, seed=0)`. Compute the per-item differences `d = loss_new - loss_old`. Using `rng = np.random.default_rng(seed)`, for each resample draw `len(d)` indices with `rng.integers(0, len(d), len(d))` and record the mean of `d` at those indices. Return a dict with `"mean_diff"` (the mean of `d`), `"low"` and `"high"` (the 2.5th and 97.5th percentiles of the resampled means) and `"p_better"` (the share of resampled means below zero, meaning the new model is better).

@@starter
import numpy as np

def paired_bootstrap(loss_new, loss_old, n_resamples=2000, seed=0):
    return {}

@@solution
import numpy as np

def paired_bootstrap(loss_new, loss_old, n_resamples=2000, seed=0):
    d = np.asarray(loss_new, dtype=float) - np.asarray(loss_old, dtype=float)
    rng = np.random.default_rng(seed)
    means = np.array([d[rng.integers(0, len(d), len(d))].mean() for _ in range(n_resamples)])
    low, high = np.percentile(means, [2.5, 97.5])
    return {"mean_diff": float(d.mean()), "low": float(low), "high": float(high), "p_better": float(np.mean(means < 0))}

@@tests
import numpy as np

def test_reference():
    """Matches a reference implementation"""
    rng = np.random.default_rng(5)
    old = rng.gamma(2, 0.5, 300)
    new = old + rng.normal(-0.02, 0.1, 300)
    out = paired_bootstrap(new, old)
    d = new - old
    r = np.random.default_rng(0)
    means = np.array([d[r.integers(0, 300, 300)].mean() for _ in range(2000)])
    assert np.isclose(out["mean_diff"], d.mean())
    assert np.isclose(out["low"], np.percentile(means, 2.5)) and np.isclose(out["high"], np.percentile(means, 97.5))
    assert np.isclose(out["p_better"], np.mean(means < 0))

def test_clear_winner():
    """A consistently better model has an interval entirely below zero"""
    rng = np.random.default_rng(1)
    old = rng.gamma(2, 0.5, 500)
    out = paired_bootstrap(old - 0.05 + rng.normal(0, 0.02, 500), old)
    assert out["high"] < 0 and out["p_better"] == 1.0
:::

:::exercise ops-promote A promotion rule
Write `should_promote(result, n_matches, min_matches=200, margin=0.0)`, where `result` is a dict from `paired_bootstrap`. Return the tuple `(decision, reason)`: `(False, "not enough data")` if `n_matches < min_matches`; `(True, "better")` if `result["high"] < -margin` (the whole interval shows the new model better by more than the margin); otherwise `(False, "not convincingly better")`.

@@starter
def should_promote(result, n_matches, min_matches=200, margin=0.0):
    return (result["mean_diff"] < 0, "")

@@solution
def should_promote(result, n_matches, min_matches=200, margin=0.0):
    if n_matches < min_matches:
        return (False, "not enough data")
    if result["high"] < -margin:
        return (True, "better")
    return (False, "not convincingly better")

@@tests
def test_rules():
    """Data first, then the interval"""
    clear = {"mean_diff": -0.03, "low": -0.05, "high": -0.01, "p_better": 1.0}
    unclear = {"mean_diff": -0.002, "low": -0.010, "high": 0.007, "p_better": 0.67}
    assert should_promote(clear, 150) == (False, "not enough data")
    assert should_promote(clear, 380) == (True, "better")
    assert should_promote(unclear, 380) == (False, "not convincingly better")
    assert should_promote(clear, 380, margin=0.02) == (False, "not convincingly better")
:::

:::exercise ops-health Health checks
Write `health_checks(status, max_days_stale=9, max_gap=0.08, min_rows=50)`. `status` is a dict with:

- `"today"` and `"latest_result"`: `datetime.date` objects
- `"gap_50"`: the 50-match log-loss gap versus the market
- `"psi"`: a dict of feature name to PSI
- `"psi_limit"`: a dict of feature name to that feature's alert limit, worked out by resampling the reference as in the lesson
- `"n_current"`: how many rows the current drift window holds

Return a list of alert strings, in this order: `"stale data"` if more than `max_days_stale` days separate the two dates; `"performance"` if `gap_50 > max_gap`; then, **only if** `n_current` is at least `min_rows`, `"drift: <name>"` for each feature whose PSI is above its own limit, sorted by name. (Below `min_rows`, PSI is mostly noise, so the check says nothing rather than something wrong.) Return an empty list when everything is healthy.

@@starter
def health_checks(status, max_days_stale=9, max_gap=0.08, min_rows=50):
    alerts = []
    for name, value in status["psi"].items():
        if value > 0.25:
            alerts.append(f"drift: {name}")
    return alerts

@@solution
def health_checks(status, max_days_stale=9, max_gap=0.08, min_rows=50):
    alerts = []
    if (status["today"] - status["latest_result"]).days > max_days_stale:
        alerts.append("stale data")
    if status["gap_50"] > max_gap:
        alerts.append("performance")
    if status["n_current"] >= min_rows:
        for name in sorted(status["psi"]):
            if status["psi"][name] > status["psi_limit"][name]:
                alerts.append(f"drift: {name}")
    return alerts

@@tests
from datetime import date

def status(**changes):
    s = {"today": date(2026, 1, 10), "latest_result": date(2026, 1, 5), "gap_50": 0.01,
         "psi": {"pH": 0.05, "LamH": 0.12}, "psi_limit": {"pH": 0.18, "LamH": 0.18}, "n_current": 100}
    return {**s, **changes}

def test_healthy():
    """Quiet when everything is fine"""
    assert health_checks(status()) == []

def test_noise_is_not_drift():
    """A PSI of 0.29 is not an alert when noise alone reaches 0.52 at these sample sizes"""
    s = status(psi={"pH": 0.29}, psi_limit={"pH": 0.52})
    assert health_checks(s) == []

def test_each_feature_has_its_own_limit():
    """The same PSI can be an alert for one feature and noise for another"""
    s = status(psi={"pH": 0.3, "LamA": 0.3}, psi_limit={"pH": 0.18, "LamA": 0.45})
    assert health_checks(s) == ["drift: pH"]

def test_all_alerts():
    """Each problem is reported, in order, features sorted by name"""
    s = status(today=date(2026, 2, 1), gap_50=0.12, psi={"pH": 0.4, "LamA": 0.31, "LamH": 0.05},
               psi_limit={"pH": 0.18, "LamA": 0.18, "LamH": 0.18})
    assert health_checks(s) == ["stale data", "performance", "drift: LamA", "drift: pH"]

def test_too_few_rows():
    """Below min_rows the drift check stays silent, but the other checks still run"""
    s = status(gap_50=0.12, psi={"pH": 0.9}, psi_limit={"pH": 0.18}, n_current=30)
    assert health_checks(s) == ["performance"]
    assert health_checks(s, min_rows=20) == ["performance", "drift: pH"]

def test_thresholds_are_exclusive():
    """Exactly at a threshold is still healthy"""
    s = status(today=date(2026, 1, 14), gap_50=0.08, psi={"pH": 0.18}, psi_limit={"pH": 0.18}, n_current=50)
    assert health_checks(s) == []

@@hint
Check the dates and the gap first. Then wrap the drift loop in `if status["n_current"] >= min_rows:` and compare each feature's PSI with `status["psi_limit"][name]`.
:::

:::quiz ops-quiz Quick check
? Why compare a challenger and a champion on the same matches, with a paired bootstrap?
- [x] Per-match differences cancel out shared luck, so the comparison is far less noisy
- [ ] Because unpaired comparisons are not allowed
- [ ] It makes both models more accurate
> Both models face the same upsets, so their difference isolates the change.

? A challenger's log loss is 0.005 lower, 90% of bootstrap resamples favour it, and the 95% interval for the difference is −0.0133 to +0.0029. What should you do?
- [x] Keep the champion and gather more evidence, for example in shadow mode
- [ ] Promote it: 90% is a strong majority
- [ ] Delete the challenger
> The interval includes zero; "probably slightly better" over one season is often luck. Decide the bar in advance and wait until the evidence clears it.

? A drift check compares the last 100 predictions with a 100-prediction reference using 10 bins, and reports PSI 0.29 against a fixed limit of 0.25. Performance against the market is normal. What's the best response?
- [x] Treat it as probably noise: with samples this small, PSI averages about 0.18 with no drift at all, so set the limit by resampling the reference and use bigger windows or fewer bins
- [ ] Retrain the model immediately
- [ ] Roll back to the previous model
> Know the noise floor, roughly (bins − 1)(1/n_ref + 1/n_cur), before you read a drift statistic.

? Your daily checks send five alerts every week, and most are false alarms. What's the risk?
- [x] People learn to ignore alerts, and miss the real one
- [ ] None, more alerts are safer
- [ ] The model gets slower
> Tune checks to be quiet when things are fine.

? What's the difference between retraining and changing the model design?
- [x] Retraining refits the same design on new data and can be automatic; design changes need a challenger evaluation
- [ ] There is no difference
- [ ] Retraining always needs a person to approve it
> New data, same recipe: routine. New recipe: evaluate before promoting.
:::
