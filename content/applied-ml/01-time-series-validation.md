---
title: Validating models on time-ordered data
summary: Why shuffled cross-validation lies on time series, TimeSeriesSplit with gaps, purging and embargoes, walk-forward evaluation that mimics how a model is really used, and splits for panel data where time and groups both matter.
minutes: 50
kind: lesson
---

Everything in Phase 5 assumed rows were independent, so shuffling them was harmless. For time-ordered data (prices, sales, hospital arrivals, sensor readings, matches) shuffling is a disaster: the model trains on the future and is tested on the past. This is the single most common reason that forecasts, trading backtests and betting models look brilliant in development and then disappoint live.

## A demonstration

Let's predict whether a currency will rise over the **next 20 days**, using momentum and volatility features. Each label overlaps with its neighbours' labels: today's "next 20 days" shares 19 days with tomorrow's.

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import KFold, TimeSeriesSplit, cross_val_score

fx = pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"], index_col="Date")
r = np.log(fx["Close"]).diff()
data = pd.DataFrame({
    "mom5": r.rolling(5).sum(),
    "mom20": r.rolling(20).sum(),
    "mom60": r.rolling(60).sum(),
    "vol20": r.rolling(20).std(),
})
data["target"] = (r.rolling(20).sum().shift(-20) > 0).astype(int)     # up over the next 20 days?
data = data.dropna().iloc[:-20]
X, y = data.drop(columns="target"), data["target"]

model = RandomForestClassifier(n_estimators=200, min_samples_leaf=20, random_state=0)
shuffled = cross_val_score(model, X, y, cv=KFold(5, shuffle=True, random_state=0)).mean()
ordered = cross_val_score(model, X, y, cv=TimeSeriesSplit(5, gap=20)).mean()
print(f"always guess the majority: {max(y.mean(), 1 - y.mean()):.1%}")
print(f"shuffled 5-fold CV:        {shuffled:.1%}")
print(f"time-ordered CV:           {ordered:.1%}")
```

Shuffled cross-validation reports an impressive accuracy. Time-ordered validation shows the model is useless, worse even than always guessing the majority. The prices here are simulated as a random walk, so there's genuinely nothing to predict: the "skill" in the shuffled score is pure leakage. Neighbouring days have nearly identical features *and* nearly identical labels, so a shuffled test row almost always has a near-twin in the training set.

## TimeSeriesSplit

`TimeSeriesSplit` always trains on earlier rows and tests on the rows that follow, expanding the training window each time:

```python
import numpy as np
from sklearn.model_selection import TimeSeriesSplit

X = np.arange(20)
for fold, (train_idx, test_idx) in enumerate(TimeSeriesSplit(n_splits=4, gap=2).split(X)):
    print(f"fold {fold}: train {train_idx.min()}-{train_idx.max()}, test {test_idx.min()}-{test_idx.max()}")
```

```python
import matplotlib.pyplot as plt
import numpy as np
from sklearn.model_selection import TimeSeriesSplit

n = 100
fig, ax = plt.subplots(figsize=(8, 2.6))
for fold, (tr, te) in enumerate(TimeSeriesSplit(n_splits=5, gap=5).split(np.arange(n))):
    ax.scatter(tr, [fold] * len(tr), marker="s", s=12, color="#2563eb")
    ax.scatter(te, [fold] * len(te), marker="s", s=12, color="#f59e0b")
ax.set_yticks(range(5), [f"fold {i}" for i in range(5)])
ax.set_xlabel("time →  (blue: train, orange: test, gap between them)")
ax.set_title("TimeSeriesSplit")
fig.tight_layout()
plt.show()
```

The **gap** (sometimes called an embargo) drops rows between training and test. Use it when labels look into the future (like our 20-day label) or when features are computed over windows: a gap at least as long as the label horizon stops overlap leaking information.

## Purging and embargoes

`TimeSeriesSplit` always tests on the most recent block, so it never trains on anything after the test period. That wastes data: the early folds train on very little. In finance especially, people use all the data in k-fold style, with test blocks in the middle of the history and training data on both sides. That's legitimate only with two safeguards, named by Marcos López de Prado:

- **Purging**: remove training rows whose **label window** overlaps the test block. A row from five days before the test block, with a 20-day label, has a label that's partly made of test-period prices.
- **Embargo**: also remove a stretch of training rows just **after** the test block, because features computed over windows (a 60-day momentum) still contain test-period data for a while.

```python
import numpy as np

def purged_kfold(n, n_folds, horizon, embargo):
    """Contiguous test blocks; train on everything else except purged and embargoed rows."""
    idx = np.arange(n)
    for test in np.array_split(idx, n_folds):
        start, end = test[0], test[-1]
        keep = (idx + horizon < start) | (idx > end + embargo)     # label ends before the test, or well after it
        yield idx[keep], test

for fold, (train, test) in enumerate(purged_kfold(100, 4, horizon=5, embargo=3)):
    before, after = train[train < test[0]], train[train > test[-1]]
    print(f"fold {fold}: test {test[0]}-{test[-1]}, train before up to {before.max() if len(before) else '-'}, "
          f"train after from {after.min() if len(after) else '-'}")
```

In the second fold the test block is rows 25 to 49: training stops at row 19 (row 20's 5-day label would reach row 25) and restarts at 53, after a 3-row embargo. How much this matters depends on how much of the data sits near a boundary. With five folds of daily data and a 20-day label, only a few percent of rows are affected; with weekly data and a 13-week label, a large share are. Either way, it costs little and removes a source of doubt.

Purged k-fold is for model selection and tuning. The final check should still be a walk-forward test on a period after everything you used.

## Walk-forward evaluation

The most realistic evaluation simulates exactly how you'd use the model: at each point in time, train on everything available, predict the next period, then move forward and repeat. That's **walk-forward** (or rolling-origin) evaluation.

A hospital's emergency department wants to predict, as each patient arrives, whether they'll be admitted to a ward, so bed managers can start planning hours earlier. The model is retrained at the start of each month on everything before it. Evaluating it the same way, July to December 2024, using the department's records from `data/ed_visits.csv`:

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.model_selection import KFold, cross_val_predict

visits = pd.read_csv("data/ed_visits.csv").dropna(subset=["triage_category"])
visits["arrival"] = pd.to_datetime(visits["arrival_time"], utc=True).dt.tz_convert("Europe/London")
visits = visits.sort_values("arrival").reset_index(drop=True)
visits["admitted"] = (visits["outcome"] == "admitted").astype(int)
X = pd.get_dummies(visits["triage_category"].astype(int), prefix="triage", dtype=int)
X["age_decades"] = visits["age"] / 10
X["ambulance"] = (visits["arrival_mode"] == "ambulance").astype(int)
month = visits["arrival"].dt.month

predictions = []
for m in range(7, 13):
    history, current = month < m, month == m                     # only what was known before this month
    model = LogisticRegression(max_iter=1000).fit(X[history], visits.loc[history, "admitted"])
    p = model.predict_proba(X[current])[:, 1]
    predictions.append(pd.Series(p, index=visits.index[current]))
    print(f"month {m:>2}: trained on {history.sum():>4} visits, log loss {log_loss(visits.loc[current, 'admitted'], p):.4f}, "
          f"admitted {visits.loc[current, 'admitted'].mean():.1%}, predicted {p.mean():.1%}")

p = pd.concat(predictions)
shuffled = cross_val_predict(LogisticRegression(max_iter=1000), X, visits["admitted"],
                             cv=KFold(5, shuffle=True, random_state=0), method="predict_proba")[:, 1]
print(f"\nJuly-December: walk-forward log loss {log_loss(visits.loc[p.index, 'admitted'], p):.4f}, "
      f"shuffled CV {log_loss(visits.loc[p.index, 'admitted'], shuffled[p.index]):.4f}")
```

Here walk-forward and shuffled cross-validation agree, because the link between triage, age and admission is stable through the year and there are no overlapping labels. That's worth knowing, not a reason to skip walk-forward: you only find out that the two agree by running both. When they disagree, believe walk-forward. The monthly rows are useful in themselves: they show how much the score moves from month to month (from about 0.47 to 0.50), which is the noise any future comparison has to beat.

Retraining monthly is a choice: retrain more often and the model adapts faster but costs more compute; less often and it goes stale. Pick the schedule you'd actually run in production, and evaluate with that same schedule.

### Expanding or rolling windows?

- **Expanding window:** train on all history. More data, but old data may no longer be relevant.
- **Rolling window:** train on only the last N periods. Adapts to change, but uses less data.
- **Time-weighted:** use all history but give recent rows more weight (`sample_weight`). Often the best of both, and you'll use it for the goal model later in this phase.

## Panel data: time and groups together

Much real data is a **panel**: many series observed over time (shops, patients, machines, customers). Then there are two questions, and each needs its own split:

- "How well will the model forecast **next month** for the shops we have?" Split by time only.
- "How well will it work for a **new shop** we open next year?" Split by time *and* hold out whole shops, so the test shop's history never appears in training.

The second is harder, and a model that looks good on the first can be poor on the second. Using the grocery chain's daily sales from `data/retail_demand.csv` (which you'll meet properly in [Demand forecasting](/learn/applied-ml/demand-forecasting)), here is one model evaluated on Hull's sales from July 2025 both ways:

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

sales = pd.read_csv("data/retail_demand.csv", parse_dates=["date"])
keys = ["store", "product", "date"]
for k in (7, 14, 364):                                           # sales k days earlier in the same shop
    past = sales[keys + ["units_sold"]].assign(date=sales["date"] + pd.Timedelta(days=k))
    sales = sales.merge(past.rename(columns={"units_sold": f"lag{k}"}), on=keys, how="left")
sales["weekday"], sales["dayofyear"] = sales["date"].dt.dayofweek, sales["date"].dt.dayofyear
sales["product"] = sales["product"].astype("category")
features = ["product", "weekday", "dayofyear", "promo", "holiday", "price_pence", "lag7", "lag14", "lag364"]

cutoff = pd.Timestamp("2025-07-01")
test = sales[(sales["store"] == "Hull") & (sales["date"] >= cutoff)]
for name, train in [("time split only", sales[sales["date"] < cutoff]),
                    ("time split, Hull held out", sales[(sales["date"] < cutoff) & (sales["store"] != "Hull")])]:
    model = HistGradientBoostingRegressor(loss="poisson", max_iter=100, learning_rate=0.1,
                                          categorical_features="from_dtype", random_state=0)
    model.fit(train[features], train["units_sold"])
    error = np.abs(test["units_sold"] - model.predict(test[features])).sum() / test["units_sold"].sum()
    print(f"{name:>26}: error {error:.1%} of units sold")
```

The model does noticeably worse on a shop it has never seen, even though it has the shop's own recent sales as features. Report the number that matches the question you're answering. For a new shop, the honest estimate is the second, and it's still optimistic, because Hull isn't really new: it has years of lags. scikit-learn has no single class for "split by time and group"; build the masks yourself as above, or combine `GroupKFold` with a date cut-off.

## Rules for honest time-series evaluation

1. **Never shuffle** time-ordered data across your train/test boundary.
2. **Features may only use information available at prediction time.** Check every feature's timestamp.
3. **Use a gap** when labels or features span windows.
4. **Evaluate the way you'll deploy:** same retraining schedule, same data delays.
5. **Purge and embargo** if you train on data from both sides of a test block.
6. **Split by group too** when the model must work for new customers, shops or patients.
7. **Hold out the most recent period** as a final test, untouched until the end, and only use it once.
8. **Expect worse results live** than in even the most careful backtest. The world changes, and you made many choices along the way.

## Practice

:::exercise tsv-compare Shuffled versus ordered
Write `cv_comparison(X, y, model, n_splits, gap)` returning a dictionary with the mean accuracy from `"shuffled"` (`KFold(n_splits, shuffle=True, random_state=0)`) and `"ordered"` (`TimeSeriesSplit(n_splits, gap=gap)`) cross-validation, each rounded to 3 decimals.

@@starter
from sklearn.model_selection import KFold, TimeSeriesSplit, cross_val_score

def cv_comparison(X, y, model, n_splits, gap):
    return {"shuffled": 0.0, "ordered": 0.0}

@@solution
from sklearn.model_selection import KFold, TimeSeriesSplit, cross_val_score

def cv_comparison(X, y, model, n_splits, gap):
    shuffled = cross_val_score(model, X, y, cv=KFold(n_splits, shuffle=True, random_state=0)).mean()
    ordered = cross_val_score(model, X, y, cv=TimeSeriesSplit(n_splits, gap=gap)).mean()
    return {"shuffled": round(float(shuffled), 3), "ordered": round(float(ordered), 3)}

@@tests
import numpy as np
import pandas as pd
from sklearn.tree import DecisionTreeClassifier

def test_overlapping_labels():
    """Shuffling inflates accuracy when labels overlap in time"""
    fx = pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"], index_col="Date")
    r = np.log(fx["Close"]).diff()
    d = pd.DataFrame({"mom5": r.rolling(5).sum(), "mom20": r.rolling(20).sum(),
                      "mom60": r.rolling(60).sum(), "vol20": r.rolling(20).std()})
    d["y"] = (r.rolling(20).sum().shift(-20) > 0).astype(int)
    d = d.dropna().iloc[:-20]
    out = cv_comparison(d.drop(columns="y"), d["y"], DecisionTreeClassifier(max_depth=8, random_state=0), 5, 20)
    assert out["shuffled"] > out["ordered"] + 0.08, out
:::

:::exercise tsv-walk A walk-forward loop
Write `walk_forward(df, feature, target, test_mask, freq="M")`. `df` is sorted by its `Date` column. For each period (use `df.loc[test_mask, "Date"].dt.to_period(freq)` to group the test rows), fit `LogisticRegression()` on all rows **dated before** that period's first date, then predict the probability of class 1 for the period's rows. Return a Series of probabilities indexed like the test rows.

@@starter
import pandas as pd
from sklearn.linear_model import LogisticRegression

def walk_forward(df, feature, target, test_mask, freq="M"):
    return pd.Series(dtype=float)

@@solution
import pandas as pd
from sklearn.linear_model import LogisticRegression

def walk_forward(df, feature, target, test_mask, freq="M"):
    test = df[test_mask]
    parts = []
    for _, chunk in test.groupby(test["Date"].dt.to_period(freq)):
        history = df[df["Date"] < chunk["Date"].min()]
        model = LogisticRegression().fit(history[[feature]], history[target])
        parts.append(pd.Series(model.predict_proba(chunk[[feature]])[:, 1], index=chunk.index))
    return pd.concat(parts)

@@tests
import numpy as np
import pandas as pd

def data():
    v = pd.read_csv("data/ed_visits.csv").dropna(subset=["triage_category"])
    v["Date"] = pd.to_datetime(v["arrival_time"], utc=True).dt.tz_convert("Europe/London").dt.tz_localize(None)
    v = v.sort_values("Date").reset_index(drop=True)
    v["Urgency"] = 6 - v["triage_category"]
    v["Admitted"] = (v["outcome"] == "admitted").astype(int)
    return v

def test_shape_and_index():
    """One prediction per test row"""
    df = data()
    mask = df["Date"] >= "2024-10-01"
    p = walk_forward(df, "Urgency", "Admitted", mask)
    assert len(p) == mask.sum() and set(p.index) == set(df.index[mask])
    assert p.between(0, 1).all()

def test_no_future_data():
    """Each period's model uses only earlier rows"""
    df = data()
    mask = df["Date"] >= "2024-10-01"
    p1 = walk_forward(df, "Urgency", "Admitted", mask)
    tampered = df.copy()
    late = tampered.index[tampered["Date"] >= "2024-11-01"]
    tampered.loc[late, "Admitted"] = 1 - tampered.loc[late, "Admitted"]
    p2 = walk_forward(tampered, "Urgency", "Admitted", mask)
    october = df.index[mask & (df["Date"] < "2024-11-01")]
    assert np.allclose(p1[october], p2[october]), "changing later outcomes must not change October's predictions"
    assert not np.allclose(p1.drop(october), p2.drop(october)), "later months should use the rows before them"
:::

:::exercise tsv-purge Purged and embargoed folds
Write `purged_kfold(n, n_folds, horizon, embargo)` returning a list of `(train, test)` pairs of NumPy index arrays for rows `0 … n-1`. Split the rows into `n_folds` contiguous test blocks with `np.array_split(np.arange(n), n_folds)`. For each block running from `start` to `end`, the training rows are every row `i` whose label window ends before the block (`i + horizon < start`) or that comes more than `embargo` rows after it (`i > end + embargo`).

@@starter
import numpy as np

def purged_kfold(n, n_folds, horizon, embargo):
    idx = np.arange(n)
    return [(np.setdiff1d(idx, test), test) for test in np.array_split(idx, n_folds)]

@@solution
import numpy as np

def purged_kfold(n, n_folds, horizon, embargo):
    idx = np.arange(n)
    folds = []
    for test in np.array_split(idx, n_folds):
        start, end = test[0], test[-1]
        keep = (idx + horizon < start) | (idx > end + embargo)
        folds.append((idx[keep], test))
    return folds

@@tests
import numpy as np

def test_middle_fold():
    """Purges before the block and embargoes after it"""
    folds = purged_kfold(100, 4, horizon=5, embargo=3)
    train, test = folds[1]
    assert test[0] == 25 and test[-1] == 49
    assert train[train < 25].max() == 19          # row 20's label reaches row 25
    assert train[train > 49].min() == 53          # rows 50-52 are embargoed

def test_edges():
    """The first fold has no rows before it; the last has none after"""
    folds = purged_kfold(60, 3, horizon=2, embargo=4)
    first_train, first_test = folds[0]
    last_train, last_test = folds[-1]
    assert first_train.min() == first_test[-1] + 5
    assert last_train.max() == last_test[0] - 3
    assert len(folds) == 3

def test_never_overlaps():
    """No training label window touches its test block"""
    for train, test in purged_kfold(250, 5, horizon=10, embargo=10):
        assert not np.intersect1d(train, test).size
        assert not np.any((train + 10 >= test[0]) & (train <= test[-1] + 10))

@@hint
Build a boolean mask over `np.arange(n)`: `(idx + horizon < start) | (idx > end + embargo)`.
:::

:::quiz tsv-quiz Quick check
? Why does shuffled k-fold CV overestimate performance on time series?
- [x] Test rows have near-identical neighbours (in time) in the training set, so future information leaks in
- [ ] It uses too little data
- [ ] It can't handle dates
> Especially with overlapping labels or windowed features.

? What does the `gap` in TimeSeriesSplit do?
- [x] Leaves out rows between training and test to stop overlapping windows leaking
- [ ] Skips every other row
- [ ] Adds missing dates
> Set it at least as long as your label horizon.

? In walk-forward evaluation, when predicting March, the model is trained on:
- [x] Data available before March
- [ ] All data including March
- [ ] Only data from March
> That's exactly how it would be used live.

? You train on data both before and after a test block, with labels that look 20 days ahead. Which rows must you remove from training?
- [x] Rows within 20 days before the block (their labels overlap it) and a stretch just after it (purging and an embargo)
- [ ] None, as long as the test block is contiguous
- [ ] Every row after the test block
> Purging removes overlapping labels; the embargo covers windowed features that still contain test-period data.

? A demand model will be used for a shop the chain hasn't opened yet. How should you evaluate it?
- [x] Split by time and hold out whole shops, so the test shop never appears in training
- [ ] A time split across all shops
- [ ] Shuffled cross-validation
> Match the split to the question: new groups need group-held-out evaluation.

? A rolling training window (last N months only) is most useful when:
- [x] The underlying patterns change over time
- [ ] You have very little data
- [ ] The data never changes
> Old data may describe a world that no longer exists.
:::
