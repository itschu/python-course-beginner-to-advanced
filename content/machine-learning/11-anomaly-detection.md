---
title: Anomaly detection
summary: Find the unusual with few or no labels. Point, contextual and collective anomalies; robust z-scores and rolling baselines; CUSUM for slow-building problems; Isolation Forest, Local Outlier Factor and PCA reconstruction error; thresholds from an alert budget; and how to evaluate when almost nothing is labelled.
minutes: 70
kind: lesson
---

The online homeware shop's operations manager wants to know, every morning, whether yesterday's deliveries went unusually badly, before customers start phoning. Nobody has ever labelled days as "normal" or "bad", so there's nothing to train a classifier on. Meanwhile the card issuer from [Imbalanced data and the cost of mistakes](/learn/machine-learning/imbalanced-data-and-costs) has a newer worry: fraud labels arrive weeks late, and new fraud patterns have no labels at all.

Both are **anomaly detection** problems: find the observations that don't look like the rest, with few or no examples of what "wrong" looks like. The same tools watch machines, networks, payments, hospital admissions, data pipelines and server logs.

## Three kinds of anomaly

| Kind | What's unusual | Example |
| --- | --- | --- |
| **Point** | one observation, on its own | a £4,000 payment on a card that usually spends £30 |
| **Contextual** | a normal value at the wrong time or place | 40% of deliveries late: normal in the Christmas peak, alarming in March |
| **Collective** | a run of observations, each unremarkable | five days in a row slightly worse than usual: a slow-building problem |

They need different methods. A single threshold on raw values catches only the first kind.

## Robust z-scores

The classic score is the z-score, $(x - \bar{x}) / s$. It has a flaw for this job: the anomalies inflate the mean and the standard deviation they're measured against, so big outliers hide each other (**masking**). The **robust z-score** uses the median and the **median absolute deviation** (MAD) instead, which a few extreme values can't move:

$$
z_{\text{robust}} = \frac{x - \text{median}}{1.4826 \times \text{MAD}}
$$

The 1.4826 makes it comparable with an ordinary z-score when the data is normal.

```python
import numpy as np

rng = np.random.default_rng(0)
normal_days = rng.normal(100, 10, 60)
data = np.concatenate([normal_days, [400, 420, 450]])        # three huge anomalies

z = (data - data.mean()) / data.std()
med = np.median(data)
mad = np.median(np.abs(data - med))
z_robust = (data - med) / (1.4826 * mad)
print("ordinary z of the anomalies:", z[-3:].round(1))
print("robust z of the anomalies:  ", z_robust[-3:].round(1))
print("ordinary z of a value of 135:", round((135 - data.mean()) / data.std(), 1),
      " robust:", round((135 - med) / (1.4826 * mad), 1))
```

The anomalies still stand out under both, but their ordinary scores are squashed, and a value of 135 (3.5 standard deviations above the normal days) scores only 0.3, because three outliers have made the standard deviation about seven times bigger. The robust version still gives it 3.4.

## Worked case: unusual delivery days

The shop's `deliveries.csv` records every dispatched order, with the promised and actual delivery times. A delivery is late if it arrives after the promise or fails. Count each dispatch day's deliveries and late ones:

```python
import matplotlib.pyplot as plt
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d["late"] = (d["delivered_at"] > d["promised_by"]) | (d["status"] == "failed")
daily = d.groupby(d["dispatched_at"].dt.normalize()).agg(sent=("late", "size"), late=("late", "sum"))
daily = daily.loc["2024-01-01":]
daily["rate"] = daily["late"] / daily["sent"]
print(daily.describe().round(2))

fig, ax = plt.subplots(figsize=(9, 3))
ax.plot(daily.index, daily["rate"], linewidth=0.8)
ax.set_ylabel("share late")
ax.set_title("Late or failed deliveries by dispatch day")
fig.tight_layout()
plt.show()
```

Two things make this harder than the toy example. Volumes are small (the median day dispatches 14 orders), so one late parcel moves the rate a lot. And the normal level changes: the Christmas peak is worse every year, and the chart shows a shift in autumn 2024. Both call for a **rolling baseline**: compare each day with the recent past, not with all of history.

For small counts, compare the late *count* with what the baseline rate predicts for that day's volume. If the usual rate is $p_0$ and the day sent $n$ parcels, the count of late ones has mean $n p_0$ and standard deviation about $\sqrt{n p_0 (1 - p_0)}$ (the binomial distribution from Phase 4). A day with 3 late out of 4 is then judged less harshly than 30 out of 40.

```python
import numpy as np
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d["late"] = (d["delivered_at"] > d["promised_by"]) | (d["status"] == "failed")
daily = d.groupby(d["dispatched_at"].dt.normalize()).agg(sent=("late", "size"), late=("late", "sum"))
daily["rate"] = daily["late"] / daily["sent"]

# the baseline uses only the previous 20 dispatch days: shift(1) keeps today out of its own baseline
daily["baseline"] = daily["rate"].rolling(20, min_periods=10).median().shift(1)
expected = daily["sent"] * daily["baseline"]
spread = np.sqrt(daily["sent"] * daily["baseline"] * (1 - daily["baseline"]))
daily["z"] = (daily["late"] - expected) / spread.clip(lower=1)

alerts = daily[daily["z"] > 3].loc["2024-01-01":]
print(f"{len(alerts)} alert days since January 2024")
print(alerts[["sent", "late", "baseline", "z"]].round(2))
```

The data was generated with severe weather on 21-25 January 2024 and 23-26 January 2025, and with the shop moving volume at its two busiest depots to its least reliable carrier from 1 September 2024. Both spells of weather show up (parcels sent on the 27th and 28th were still caught by the 2025 storm), as does a fortnight of the Black Friday rush. The carrier change barely registers: one alert on 5 September, then nothing, because a permanent shift soon becomes part of the rolling baseline. A rolling baseline is good at spikes and blind to steps; the CUSUM section below catches the step.

### Contextual anomalies

Is a bad Black Friday an anomaly? Against the previous 20 days, yes. Against last year's Black Friday, no: the peak is always worse. Which comparison is right depends on the question. "Is something broken?" wants the seasonal comparison (same week last year, or a model of the expected rate given day of week, season and volume); "should we warn customer service today?" wants the recent one. Put the context into the baseline deliberately: a rolling median handles slow drift, a seasonal baseline handles the calendar, and a model's prediction handles both. The residual (actual minus expected) is what you score.

### Collective anomalies and CUSUM

To catch a run of moderately bad days, accumulate evidence. **CUSUM** (cumulative sum) adds up each day's excess over a small allowance $k$, and never goes below zero:

$$
S_t = \max(0,\ S_{t-1} + z_t - k)
$$

and alarms when $S_t$ passes a limit $h$. One day at $z = 2$ adds little; four days in a row add up.

The carrier change of 1 September 2024 is a **level shift**: the late rate stepped up from about 12% to about 15% and stayed there. No single day is dramatic, and a rolling baseline soaks up a permanent change within weeks, so this is the case CUSUM is built for. Score each day against a fixed reference (June to August) and compare it with the single-day rule:

```python
import numpy as np
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d["late"] = (d["delivered_at"] > d["promised_by"]) | (d["status"] == "failed")
daily = d.groupby(d["dispatched_at"].dt.normalize()).agg(sent=("late", "size"), late=("late", "sum"))

reference = daily.loc["2024-06-01":"2024-08-31"]
p0 = reference["late"].sum() / reference["sent"].sum()          # the summer's late rate
autumn = daily.loc["2024-09-01":"2024-11-15"]
print(f"late rate: summer {p0:.1%}, 1 Sep to 15 Nov {autumn['late'].sum() / autumn['sent'].sum():.1%}")

window = daily.loc["2024-08-15":"2024-11-15"].copy()
window["z"] = (window["late"] - window["sent"] * p0) / np.sqrt(window["sent"] * p0 * (1 - p0)).clip(lower=1)
k, h, s, cusum = 0.5, 4.0, 0.0, []
for z in window["z"]:
    s = max(0.0, s + z - k)
    cusum.append(s)
window["cusum"] = cusum

first_single = window.index[window["z"] > 3][0].date()
first_cusum = window.index[window["cusum"] > h][0].date()
print(f"first single-day alarm (z > 3): {first_single}")
print(f"first CUSUM alarm (S > {h}):     {first_cusum}")
print(window.loc["2024-08-28":"2024-09-10", ["sent", "late", "z", "cusum"]].round(2))
```

CUSUM alarms on 5 September, the fourth working day after the switch; the single-day rule waits until the 18th. Neither knows *why* the rate rose, but CUSUM points the manager at the right week, and the carrier change is the obvious suspect.

The trade-off is set by $k$ and $h$: a smaller allowance and a lower limit catch slow problems sooner but alarm more often on normal noise. In quality control, these are tuned by simulating normal data and measuring the average time between false alarms.

### Data-quality anomalies: try a rule first

One check needs no statistics at all: a parcel can't be delivered before it was dispatched.

```python
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "delivered_at"])
impossible = d[d["delivered_at"] < d["dispatched_at"]]
print(impossible[["order_id", "depot", "dispatched_at", "delivered_at"]])
```

These are the Leeds depot's scanner on 11 June 2024, whose clock was wrong. Many "anomalies" in business data are broken pipelines, double loads, unit changes and bad clocks. Hard rules (ranges, impossible orderings, row counts, nulls) catch them cheaply and explainably; use statistical detectors for what rules can't express.

## Point anomalies in many dimensions

A single payment can look normal on every feature separately and still be an odd *combination*: a modest amount, but at 3am, on a new device, abroad, minutes after another payment. Three standard ways to score that, all in scikit-learn:

- **Isolation Forest** builds random trees that split on random features at random values. Unusual points get isolated in few splits, so a short average path means anomalous. Fast, needs no scaling, copes with many features.
- **Local Outlier Factor (LOF)** compares the density around a point with the density around its neighbours. It finds points in sparse spots *relative to their surroundings*, which suits data whose clusters have different densities.
- **PCA reconstruction error** compresses each point onto the main directions of the data and measures what's lost. Points that don't follow the usual correlations between features reconstruct badly. (PCA itself is in [Eigenvectors, SVD and PCA](/learn/math-for-ml/eigenvectors-svd-and-pca).)

None of them sees the fraud labels. Score every payment, then use the labels only to judge the scores:

```python
import numpy as np
import pandas as pd
from sklearn.decomposition import PCA
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score
from sklearn.neighbors import LocalOutlierFactor
from sklearn.preprocessing import StandardScaler

tx = pd.read_csv("data/transactions.csv", parse_dates=["txn_ts"])
X = StandardScaler().fit_transform(pd.DataFrame({
    "log_amount": np.log(tx["amount_pence"] / 100),
    "vs_usual": np.log(tx["amount_pence"] / tx["avg_amount_90d_pence"]).fillna(0),
    "new_device": tx["new_device"], "country_mismatch": tx["country_mismatch"],
    "txns_last_24h": tx["txns_last_24h"].clip(upper=5),
    "log_hours_since_last": np.log1p(tx["minutes_since_last"].fillna(60 * 24 * 30) / 60),
    "hour": tx["txn_ts"].dt.hour,
}))

scores = {}
scores["Isolation Forest"] = -IsolationForest(n_estimators=200, random_state=0).fit(X).score_samples(X)
lof = LocalOutlierFactor(n_neighbors=50).fit(X)
scores["Local Outlier Factor"] = -lof.negative_outlier_factor_
pca = PCA(n_components=3).fit(X)
scores["PCA reconstruction"] = ((X - pca.inverse_transform(pca.transform(X))) ** 2).sum(axis=1)
scores["amount alone"] = X[:, 0]

y = tx["is_fraud"].to_numpy()
print(f"fraud rate {y.mean():.3f}")
for name, s in scores.items():
    top = np.argsort(-s)[:300]
    print(f"{name:>22}: average precision {average_precision_score(y, s):.3f}, fraud among top 300: {y[top].mean():.0%}")
```

Isolation Forest does remarkably well here, close to the supervised model in the imbalanced-data lesson, because these frauds really are rare combinations of features. LOF and PCA find something else: payments that are unusual but legitimate (big purchases, people abroad). That's the central limitation of anomaly detection: **unusual is not the same as bad**. A detector finds what's rare; whether rare means fraud, a fault or just an unusual customer is a fact about the domain. Where labels exist, even a few hundred, a supervised model usually wins; detectors earn their keep on new patterns, on problems with no labels, and as extra features for a supervised model.

## Choosing a threshold without labels

With no labels you can't optimise precision or cost. What you can control is **how many alerts people receive**. If the operations team will look at two alerts a week, or the fraud team at 20 a day, set the threshold so that's what a normal period produces: take scores on recent normal data and use the quantile that gives the budget.

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

tx = pd.read_csv("data/transactions.csv", parse_dates=["txn_ts"])
features = pd.DataFrame({
    "log_amount": np.log(tx["amount_pence"] / 100),
    "vs_usual": np.log(tx["amount_pence"] / tx["avg_amount_90d_pence"]).fillna(0),
    "new_device": tx["new_device"], "country_mismatch": tx["country_mismatch"],
    "txns_last_24h": tx["txns_last_24h"].clip(upper=5),
    "log_hours_since_last": np.log1p(tx["minutes_since_last"].fillna(60 * 24 * 30) / 60),
    "hour": tx["txn_ts"].dt.hour,
})
reference = tx["txn_ts"] < "2025-04-01"                    # fit and calibrate on Jan-Mar
scaler = StandardScaler().fit(features[reference])
forest = IsolationForest(n_estimators=200, random_state=0).fit(scaler.transform(features[reference]))
score = -forest.score_samples(scaler.transform(features))

per_day = reference.sum() / tx.loc[reference, "txn_ts"].dt.normalize().nunique()
for budget in [5, 10, 20]:
    threshold = np.quantile(score[reference], 1 - budget / per_day)
    later = ~reference
    alerts = later & (score > threshold)
    days = tx.loc[later, "txn_ts"].dt.normalize().nunique()
    print(f"budget {budget:>2}/day: threshold {threshold:.3f}, April-June alerts {alerts.sum() / days:.1f}/day, "
          f"of which fraud {tx.loc[alerts, 'is_fraud'].mean():.0%}")
```

The realised alert rate on the later months is close to the budget, which is the check that matters: if it drifts well above, the data has changed (or something is under attack); well below, the detector may be blind to a shift. scikit-learn's `contamination` parameter does the same job inside the model (it sets the threshold so that share of the *training* data is flagged), but thinking in alerts per day keeps the conversation with the people who handle them.

## Evaluating with few labels

Most anomaly systems have a handful of confirmed incidents and no list of everything that went wrong. Honest ways to evaluate with that:

- **Review the top alerts.** Have experts label the top 50 or 100 scores. That measures **precision at k** directly, which is what the reviewers experience.
- **Count known incidents caught.** For the incidents you do know about, did the detector flag them, and how quickly? **Time to detection** is often the metric operations care about most.
- **Inject anomalies.** Add realistic synthetic problems (a run of late days, a burst of payments) to real data and measure detection rate and delay. It tests the detector on the kind of problem you injected, so vary the injections.
- **Say how uncertain you are.** With 12 incidents, "caught 10" is a recall somewhere between roughly 50% and 98% (a 95% interval). Report the interval.

```python
from scipy.stats import beta

caught, incidents = 10, 12
low, high = beta.ppf(0.025, caught, incidents - caught + 1), beta.ppf(0.975, caught + 1, incidents - caught)
print(f"recall {caught / incidents:.0%}, 95% interval {low:.0%} to {high:.0%}")
```

That's the exact (Clopper-Pearson) interval for a proportion: wide, because twelve is a small number. Comparing two detectors on twelve incidents rarely gives a clear winner, and a report that says so is more useful than one that pretends otherwise.

## Common mistakes

- **Mean and standard deviation on data full of outliers.** Use medians and MADs, or a model fitted on clean reference data.
- **A baseline that includes today.** Shift the rolling window so the day being judged isn't in its own baseline, and freeze the baseline during an alarm.
- **Ignoring context.** Christmas, Mondays and promotions are predictable; score the residual from what's expected.
- **Rates from tiny counts.** 2 late out of 3 is not an emergency. Use counts and their expected spread, or a minimum volume.
- **Treating "unusual" as "bad".** Check with people who know the domain before wiring a detector to an automatic action.
- **A threshold nobody can staff.** Start from the alert budget, then check what the alerts contain.

## How it's done at work

In operations, finance, security and manufacturing, anomaly detection usually runs as a scheduled job that scores the latest data against a baseline, sends a small number of alerts to a named team, and records what the team concluded. Those conclusions become labels, and over time many systems move from pure detection to a supervised model trained on confirmed cases, keeping a detector alongside for patterns nobody has seen. Reviewers ask: what's the alert volume, and who reads it? What's the precision of the last month's alerts, and the time to detection for known incidents? How is the baseline protected from the anomalies themselves? What happens on public holidays? Phase 8's observability lesson applies the same ideas to watching software.

## Practice

:::exercise anom-robust-z Rolling robust z-scores
Write `rolling_robust_z(values, window)` that returns a NumPy array the same length as `values`. For position `i`, use only the `window` values **before** it (`values[i - window:i]`): compute their median and MAD (the median of absolute differences from that median), and return `(values[i] - median) / (1.4826 * MAD)`.

Return `np.nan` for the first `window` positions, and also where the MAD is 0.

@@starter
import numpy as np

def rolling_robust_z(values, window):
    return np.zeros(len(values))

@@solution
import numpy as np

def rolling_robust_z(values, window):
    values = np.asarray(values, dtype=float)
    out = np.full(len(values), np.nan)
    for i in range(window, len(values)):
        past = values[i - window:i]
        med = np.median(past)
        mad = np.median(np.abs(past - med))
        if mad > 0:
            out[i] = (values[i] - med) / (1.4826 * mad)
    return out

@@tests
import numpy as np

def test_known_value():
    """Median 3 and MAD 1 for 1..5, so 10 scores (10 - 3) / 1.4826"""
    z = rolling_robust_z([1, 2, 3, 4, 5, 10], 5)
    assert np.isnan(z[:5]).all()
    assert np.isclose(z[5], 7 / 1.4826)

def test_uses_only_the_past():
    """A spike doesn't count towards its own baseline"""
    values = [10, 11, 9, 10, 11, 9, 10, 100]
    z = rolling_robust_z(values, 4)
    assert z[-1] > 50

def test_zero_mad():
    """A flat window gives NaN instead of dividing by zero"""
    z = rolling_robust_z([5, 5, 5, 5, 9], 4)
    assert np.isnan(z[4])

def test_masking():
    """Unlike an ordinary z-score, earlier spikes don't hide later ones"""
    rng = np.random.default_rng(0)
    values = rng.normal(100, 5, 60)
    values[40:43] = 300
    values[45] = 125
    assert rolling_robust_z(values, 20)[45] > 3
:::

:::exercise anom-budget A threshold for an alert budget
The team can handle `alerts_per_day` alerts. `reference_scores` are anomaly scores (higher means more unusual) from a normal period of `reference_days` days.

Write `budget_threshold(reference_scores, reference_days, alerts_per_day)` returning the score threshold that would have flagged that many alerts per day in the reference period: the `1 - alert_share` quantile of the scores (`np.quantile`), where `alert_share` is the alerts per day divided by the scores per day. If the budget is at least the number of scores per day, return negative infinity (flag everything).

Then write `alerts_per_day(scores, days, threshold)` returning how many scores are **above** the threshold, divided by `days`.

@@starter
import numpy as np

def budget_threshold(reference_scores, reference_days, alerts_per_day):
    return 0.0

def alerts_per_day(scores, days, threshold):
    return 0.0

@@solution
import numpy as np

def budget_threshold(reference_scores, reference_days, alerts_per_day):
    scores = np.asarray(reference_scores, dtype=float)
    per_day = len(scores) / reference_days
    if alerts_per_day >= per_day:
        return -np.inf
    return float(np.quantile(scores, 1 - alerts_per_day / per_day))

def alerts_per_day(scores, days, threshold):
    return float(np.sum(np.asarray(scores) > threshold) / days)

@@tests
import numpy as np

def test_budget_is_met():
    """On the reference data itself, the alert rate matches the budget"""
    rng = np.random.default_rng(0)
    scores = rng.normal(size=100 * 30)               # 100 scores a day for 30 days
    t = budget_threshold(scores, 30, 5)
    assert abs(alerts_per_day(scores, 30, t) - 5) < 0.2

def test_tighter_budget_higher_threshold():
    """Fewer alerts need a higher threshold"""
    scores = np.arange(1000.0)
    assert budget_threshold(scores, 10, 2) > budget_threshold(scores, 10, 20)

def test_flag_everything():
    """A budget above the daily volume flags everything"""
    scores = np.arange(50.0)
    t = budget_threshold(scores, 10, 7)
    assert t == -np.inf and alerts_per_day(scores, 10, t) == 5.0
:::

:::exercise anom-cusum CUSUM and time to detection
Write `cusum_alarms(z, k, h)`: run CUSUM over the scores `z` with $S_t = \max(0, S_{t-1} + z_t - k)$, starting from $S = 0$, and return a list of booleans, `True` where $S_t > h$.

Then write `time_to_detection(alarms, start)`: the number of steps from index `start` to the first alarm **at or after** `start` (0 if it alarms on the first day), or `None` if there's no alarm from `start` onwards.

@@starter
def cusum_alarms(z, k, h):
    return [False] * len(z)

def time_to_detection(alarms, start):
    return None

@@solution
def cusum_alarms(z, k, h):
    s, out = 0.0, []
    for value in z:
        s = max(0.0, s + value - k)
        out.append(s > h)
    return out

def time_to_detection(alarms, start):
    for i in range(start, len(alarms)):
        if alarms[i]:
            return i - start
    return None

@@tests
import numpy as np

def test_slow_problem():
    """Four days at z=2 trigger CUSUM, though no single day passes 3"""
    z = [0, 0.2, -0.5, 2, 2, 2, 2, 0]
    alarms = cusum_alarms(z, 0.5, 4)
    assert alarms == [False, False, False, False, False, True, True, True]
    assert time_to_detection(alarms, 3) == 2

def test_resets_at_zero():
    """S never goes below zero, so a quiet spell doesn't bank credit"""
    z = [-10, -10, 3, 3]
    assert cusum_alarms(z, 0.5, 4) == [False, False, False, True]

def test_no_alarm():
    """No alarm after the start gives None"""
    assert time_to_detection([True, False, False], 1) is None
    assert time_to_detection([False, True], 0) == 1

def test_faster_than_single_day_rule():
    """On a simulated drift, CUSUM detects sooner than z > 3 on single days"""
    rng = np.random.default_rng(4)
    z = np.concatenate([rng.normal(0, 1, 50), rng.normal(1.5, 1, 30)])
    cusum = time_to_detection(cusum_alarms(z, 0.5, 5), 50)
    single = time_to_detection(list(z > 3), 50)
    assert cusum is not None and (single is None or cusum < single)
:::

:::quiz anom-quiz Check your judgement
? Daily late-delivery rates are scored against the mean and standard deviation of the last 90 days. Last month had a five-day carrier strike. What goes wrong?
- [x] The strike inflates the mean and standard deviation, so the next bad day looks less unusual than it is
- [ ] Nothing: the mean adapts to the strike, which is what you want
- [ ] The scores become negative
> Use medians and MADs, or exclude known incidents from the baseline.

? Your Isolation Forest flags many large, legitimate purchases by long-standing customers. What's the most useful next step?
- [x] Show the alerts to the fraud team, collect their verdicts, and use those labels to improve features or move to a supervised model
- [ ] Lower the threshold until the legitimate purchases disappear
- [ ] Switch to LOF, which will find fraud instead
> Unusual isn't the same as bad; domain verdicts turn a detector into something better.

? The operations team can read two alerts a week. How should you set the threshold of a new, unlabelled detector?
- [x] Choose the quantile of scores on a normal reference period that would have produced about two alerts a week, then monitor the realised rate
- [ ] Use a z-score of 3, because that's standard
- [ ] Wait until there are enough labels to optimise precision
> Without labels, the alert budget is the constraint you can control.

? A detector caught 7 of 9 known incidents; a rival caught 8 of 9. What do you conclude?
- [x] Not much: with nine incidents the difference is well within chance, so compare on more evidence (injected anomalies, time to detection, alert precision)
- [ ] The rival is clearly better
- [ ] Both are useless below 100% recall
> Small counts give wide intervals; one incident is noise.

? Which is a collective anomaly?
- [x] Five consecutive days each slightly worse than usual
- [ ] One payment of £5,000 on a card that usually spends £30
- [ ] A normal Christmas peak
> Each point is unremarkable; together they're not. CUSUM is built for this.
:::

## What's next

You've now seen models that predict, group and flag. Before any of them goes in front of a customer or regulator, someone will ask *why* a particular decision was made. [Pipelines and feature engineering](/learn/machine-learning/pipelines-and-feature-engineering) and [Hyperparameter tuning and saving models](/learn/machine-learning/hyperparameter-tuning) make models production-ready, and [Explaining models](/learn/machine-learning/explaining-models) answers the "why".
