---
title: Prediction intervals
summary: Attach honest ranges to predictions. Pinball loss and quantile regression (including scikit-learn's quantile loss for gradient boosting), split conformal prediction and its coverage guarantee, conformalised quantiles, checking coverage by group, conformal prediction on time series and its caveats, and turning intervals into stock and staffing decisions.
minutes: 70
kind: lesson
---

A hospital's emergency department has a bed manager. When a patient has been seen by a clinician, she wants to know how long they'll occupy a cubicle, because the next ambulance needs one. A point prediction of "two and a half hours" isn't enough: if the patient is still there in six hours, the plan falls apart. What she needs is a range, "between 1 and 6 hours, nine times out of ten", and she needs that "nine times out of ten" to be true.

The grocery buyer from [Demand forecasting](/learn/applied-ml/demand-forecasting) has the same problem in another form. A forecast of 41 loaves doesn't tell her how many to order. That depends on how wrong 41 might be, and on what an empty shelf costs compared with a wasted loaf.

This lesson is about **prediction intervals**: ranges that contain the true value with a stated probability. You'll build them with quantile regression and with conformal prediction, check whether they deliver what they promise, and use them to make decisions.

A prediction interval is not a confidence interval. A **confidence interval** describes uncertainty about a parameter (the average treatment time, a model coefficient) and shrinks towards zero width as data grows. A **prediction interval** describes where a *single new observation* will fall, and it never shrinks below the natural variation between patients.

## Quantiles and the pinball loss

A 90% interval is usually built from two **quantiles**: the 5th and 95th percentiles of the outcome. Squared error is minimised by the mean and absolute error by the median. A quantile has its own loss, the **pinball loss** (or quantile loss), for a quantile level $\tau$:

$$
L_\tau(y, \hat q) = \begin{cases} \tau\,(y - \hat q) & \text{if } y \ge \hat q \\ (1 - \tau)\,(\hat q - y) & \text{if } y < \hat q \end{cases}
$$

For $\tau = 0.9$, predicting too low costs 0.9 per unit and too high costs 0.1, so the best guess sits high enough that only 10% of outcomes are above it. That makes it exactly the 90th percentile. Check it on patients' treatment times, using the hospital's records in `data/ed_visits.csv` (synthetic, from the Phase 3 lessons):

```python
import numpy as np
import pandas as pd

visits = pd.read_csv("data/ed_visits.csv")
minutes = visits["treatment_minutes"].dropna().to_numpy()

def pinball(y, q, tau):
    diff = y - q
    return np.mean(np.maximum(tau * diff, (tau - 1) * diff))

candidates = np.arange(0, 600, 1)
for tau in [0.5, 0.9]:
    losses = [pinball(minutes, c, tau) for c in candidates]
    best = candidates[int(np.argmin(losses))]
    print(f"tau={tau}: constant with the lowest pinball loss {best} min, the data's {tau:.0%} quantile {np.quantile(minutes, tau):.0f} min")
```

Any model that can minimise a custom loss can therefore predict a quantile. That's **quantile regression**.

## Quantile regression with gradient boosting

scikit-learn offers it in three places: `QuantileRegressor` (linear, with an L1 penalty), `GradientBoostingRegressor(loss="quantile", alpha=0.9)` and `HistGradientBoostingRegressor(loss="quantile", quantile=0.9)`, the fast one. (Note the different parameter names.) Fit one model for the 5th percentile and one for the 95th.

The features are what's known when the patient is seen: age, triage category (1 is most urgent, 5 least), whether they came by ambulance, and the hour and day. The outcome (admitted or discharged) would be a powerful feature and a leak: it's decided at the end of the stay.

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

visits = pd.read_csv("data/ed_visits.csv").dropna(subset=["treatment_minutes", "triage_category"])
arrival = pd.to_datetime(visits["arrival_time"], utc=True).dt.tz_convert("Europe/London")
visits = visits.assign(hour=arrival.dt.hour, weekday=arrival.dt.dayofweek, month=arrival.dt.month,
                       ambulance=(visits["arrival_mode"] == "ambulance").astype(int))
features = ["age", "triage_category", "ambulance", "hour", "weekday", "month"]

part = np.random.default_rng(0).choice(["train", "calibrate", "test"], size=len(visits), p=[0.5, 0.25, 0.25])
train, test = visits[part == "train"], visits[part == "test"]

def quantile_model(q):
    return HistGradientBoostingRegressor(loss="quantile", quantile=q, max_iter=200, learning_rate=0.05,
                                         random_state=0).fit(train[features], train["treatment_minutes"])

low, high = quantile_model(0.05), quantile_model(0.95)
lo, hi = low.predict(test[features]), high.predict(test[features])
y = test["treatment_minutes"].to_numpy()
print(f"aiming for 90%: covered {np.mean((y >= lo) & (y <= hi)):.1%} of test patients")
print(f"below the interval {np.mean(y < lo):.1%}, above it {np.mean(y > hi):.1%}")
table = pd.DataFrame({"triage": test["triage_category"], "low": lo, "high": hi}).groupby("triage")[["low", "high"]].median()
print(table.round(0).to_string())
```

The intervals adapt: a triage-5 patient (a sprained finger) gets a narrow range, a triage-1 patient a wide one. But they cover only about 83% of test patients, not 90%. That's normal. Quantile models are fitted to the training data and inherit its overconfidence, and nothing in the method guarantees coverage on new data. **Always measure coverage on data the model hasn't seen.** The next method makes coverage a guarantee instead of a hope.

## Split conformal prediction

**Conformal prediction** wraps any model, however it was built, and calibrates its intervals on held-out data. The simplest version, **split conformal**, needs three disjoint sets:

1. Fit any point model on the **training** set.
2. On a **calibration** set, compute a **nonconformity score** for each case: how badly the model did. For regression, the absolute residual $s_i = |y_i - \hat y_i|$.
3. Take $\hat q$, the $\lceil (n+1)(1-\alpha) \rceil$-th smallest of the $n$ calibration scores.
4. For a new case, the interval is $\hat y \pm \hat q$.

The guarantee: if the calibration cases and the new case are **exchangeable** (roughly, drawn from the same distribution in an order that doesn't matter), the new case falls inside with probability at least $1 - \alpha$, and at most $1 - \alpha + 1/(n+1)$. No assumption about the model, the noise or the distribution is needed. The $n + 1$ in step 3 is the small correction that makes it exact for finite samples: the new case is the $(n+1)$-th score, and it's equally likely to rank anywhere among them.

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

visits = pd.read_csv("data/ed_visits.csv").dropna(subset=["treatment_minutes", "triage_category"])
arrival = pd.to_datetime(visits["arrival_time"], utc=True).dt.tz_convert("Europe/London")
visits = visits.assign(hour=arrival.dt.hour, weekday=arrival.dt.dayofweek, month=arrival.dt.month,
                       ambulance=(visits["arrival_mode"] == "ambulance").astype(int))
features = ["age", "triage_category", "ambulance", "hour", "weekday", "month"]
part = np.random.default_rng(0).choice(["train", "calibrate", "test"], size=len(visits), p=[0.5, 0.25, 0.25])
train, calib, test = (visits[part == p] for p in ["train", "calibrate", "test"])

model = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, random_state=0)
model.fit(train[features], train["treatment_minutes"])

alpha = 0.10
scores = np.abs(calib["treatment_minutes"] - model.predict(calib[features])).to_numpy()
n = len(scores)
q_hat = np.sort(scores)[int(np.ceil((n + 1) * (1 - alpha))) - 1]     # the ceil((n+1)(1-alpha))-th smallest
print(f"{n} calibration patients; interval = prediction ± {q_hat:.0f} minutes")

pred = model.predict(test[features])
covered = np.abs(test["treatment_minutes"].to_numpy() - pred) <= q_hat
print(f"coverage on {len(test)} test patients: {covered.mean():.1%}")
print(test.assign(covered=covered).groupby("triage_category")["covered"].mean().round(3).to_string())
```

Overall coverage is 90%, as promised. Now look at the groups: about 80% for triage 2 and 99% for triage 5. The interval is the same width for everyone (about ±160 minutes), far too wide for a minor injury and too narrow for the sickest patients. The guarantee is **marginal**: 90% on average over all patients, not 90% within every group. For the bed manager, who cares most about the long stays, that's a real failure hidden behind a correct headline number.

### Conformalised quantile regression

The fix combines both ideas. **Conformalised quantile regression** (CQR) starts from the quantile models' interval $[\hat q_{lo}(x), \hat q_{hi}(x)]$, which adapts to each patient, and uses conformal calibration to correct its coverage. The score measures how far outside the interval a calibration case fell (negative if inside):

$$
s_i = \max\big(\hat q_{lo}(x_i) - y_i,\; y_i - \hat q_{hi}(x_i)\big)
$$

and the final interval is $[\hat q_{lo}(x) - \hat q,\; \hat q_{hi}(x) + \hat q]$.

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

visits = pd.read_csv("data/ed_visits.csv").dropna(subset=["treatment_minutes", "triage_category"])
arrival = pd.to_datetime(visits["arrival_time"], utc=True).dt.tz_convert("Europe/London")
visits = visits.assign(hour=arrival.dt.hour, weekday=arrival.dt.dayofweek, month=arrival.dt.month,
                       ambulance=(visits["arrival_mode"] == "ambulance").astype(int))
features = ["age", "triage_category", "ambulance", "hour", "weekday", "month"]
part = np.random.default_rng(0).choice(["train", "calibrate", "test"], size=len(visits), p=[0.5, 0.25, 0.25])
train, calib, test = (visits[part == p] for p in ["train", "calibrate", "test"])

def quantile_model(q):
    return HistGradientBoostingRegressor(loss="quantile", quantile=q, max_iter=200, learning_rate=0.05,
                                         random_state=0).fit(train[features], train["treatment_minutes"])

low, high = quantile_model(0.05), quantile_model(0.95)
y_cal = calib["treatment_minutes"].to_numpy()
scores = np.maximum(low.predict(calib[features]) - y_cal, y_cal - high.predict(calib[features]))
n = len(scores)
q_hat = np.sort(scores)[int(np.ceil((n + 1) * 0.9)) - 1]
print(f"correction: widen each side by {q_hat:.0f} minutes")

lo, hi = low.predict(test[features]) - q_hat, high.predict(test[features]) + q_hat
y = test["treatment_minutes"].to_numpy()
report = pd.DataFrame({"triage": test["triage_category"], "covered": (y >= lo) & (y <= hi), "width": hi - lo})
print(f"coverage {report['covered'].mean():.1%}, mean width {report['width'].mean():.0f} minutes")
print(report.groupby("triage")[["covered", "width"]].mean().round(2).to_string())
```

Coverage is back to about 90% overall (91% here), and much more even across triage groups. The intervals are also narrower on average than the fixed ±160 minutes, because they're tight where the model is sure. Triage 2 is still a little under, which is a reminder that even CQR only guarantees marginal coverage. When coverage within particular groups matters, as it often does for fairness or safety, you can calibrate **per group** (Mondrian conformal prediction): compute a separate $\hat q$ from each group's calibration cases, provided each group has enough of them.

## Checking intervals

An interval method is judged on two things, in this order:

1. **Coverage**: the share of new cases inside, which should match the nominal level overall and in every group you care about (triage category, shop, product, time of day, the most recent month).
2. **Width**: among methods with the right coverage, narrower is more useful. A 100% interval of "0 to 24 hours" is always right and never helpful.

Report both together, on held-out data, with the number of cases behind each figure. A coverage of 85% from 40 cases is consistent with 90%: its standard error is about $\sqrt{0.9 \times 0.1 / 40} \approx 5$ points.

## Conformal prediction over time

Patients arrive in time order, and winters are different. The exchangeability that the guarantee needs is exactly what time series break: trends, seasons and drift mean the calibration period doesn't look like the future. Here the model is trained on January to June, calibrated on July to September, and used from October:

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

visits = pd.read_csv("data/ed_visits.csv").dropna(subset=["treatment_minutes", "triage_category"])
arrival = pd.to_datetime(visits["arrival_time"], utc=True).dt.tz_convert("Europe/London")
visits = visits.assign(arrival=arrival, hour=arrival.dt.hour, weekday=arrival.dt.dayofweek, month=arrival.dt.month,
                       ambulance=(visits["arrival_mode"] == "ambulance").astype(int)).sort_values("arrival")
features = ["age", "triage_category", "ambulance", "hour", "weekday"]
train = visits[visits["month"] <= 6]
calib = visits[visits["month"].between(7, 9)]
test = visits[visits["month"] >= 10]

model = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, random_state=0)
model.fit(train[features], train["treatment_minutes"])
cal_scores = np.abs(calib["treatment_minutes"] - model.predict(calib[features])).to_numpy()
errors = np.abs(test["treatment_minutes"] - model.predict(test[features])).to_numpy()

def conformal_q(scores, alpha):
    n = len(scores)
    k = int(np.ceil((n + 1) * (1 - alpha)))
    return np.inf if k > n else np.sort(scores)[k - 1]

# 1. Calibrate once, then keep using it
static = errors <= conformal_q(cal_scores, 0.1)

# 2. Adaptive conformal inference: recalibrate on the latest 500 scores, and nudge the level after each case
target, alpha_t, gamma = 0.1, 0.1, 0.005
history, adaptive = list(cal_scores), []
for err in errors:
    inside = err <= conformal_q(np.array(history[-500:]), min(max(alpha_t, 0.0), 1.0))
    adaptive.append(inside)
    alpha_t += gamma * (target - (0 if inside else 1))     # missed: widen next time; covered: tighten a little
    history.append(err)                                    # this patient's stay is now known

result = pd.DataFrame({"month": test["month"].to_numpy(), "static": static, "adaptive": adaptive})
print(result.groupby("month")[["static", "adaptive"]].mean().round(3).to_string())
```

The static interval covers about 89% in October, but only 84% in December, when winter pressure makes stays longer than anything in the calibration months. **Adaptive conformal inference** (ACI, Gibbs and Candès, 2021) keeps coverage near 90% in every month by doing two things: it recalibrates on a rolling window of recent cases, and it adjusts its own miscoverage level $\alpha_t$ after each case, widening the interval after a miss and narrowing it slowly after a hit. Its guarantee is weaker and different: the *long-run average* coverage converges to the target even when the data shifts, but any particular week can still be off.

Caveats that apply to every conformal method on time series:

- **Labels arrive late.** The update above assumes each patient's stay is known before the next prediction. Stays end within hours, so that's nearly true here; for a 30-day outcome, the interval can only react a month late.
- **Errors within a horizon are correlated.** A seven-day demand forecast tends to be wrong the same way all week, so seven misses can arrive together.
- **Coverage is an average.** Check it per period, as above, not just overall.

## Intervals that drive decisions

An interval is useful when it changes a decision. Two classic ones:

### How much stock: the newsvendor

The buyer orders bread each week. Each loaf costs 55p and sells for £1.55; unsold loaves go to a food bank and earn nothing. An extra loaf ordered costs 55p if it isn't sold (the **overage** cost, $c_o$); a loaf short loses £1 of margin (the **underage** cost, $c_u$). The order that maximises expected profit is the quantile of demand at the **critical ratio**:

$$
\tau^* = \frac{c_u}{c_u + c_o} = \frac{100}{155} \approx 0.65
$$

So order enough to meet demand on 65% of days, not on 50% (the median) and not on 99%. This is the **newsvendor** problem, and it's the same as minimising the pinball loss at $\tau^*$. The buyer can get the quantile from a quantile model, or from the forecast plus the $\tau^*$ quantile of residuals on a recent calibration period:

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

sales = pd.read_csv("data/retail_demand.csv", parse_dates=["date"])
keys = ["store", "product", "date"]
for k in (7, 14, 21, 28, 364):                       # the horizon-safe lags from Demand forecasting
    past = sales[keys + ["units_sold"]].assign(date=sales["date"] + pd.Timedelta(days=k))
    sales = sales.merge(past.rename(columns={"units_sold": f"lag{k}"}), on=keys, how="left")
sales["mean4w"] = sales[["lag7", "lag14", "lag21", "lag28"]].mean(axis=1)
sales["weekday"], sales["dayofyear"] = sales["date"].dt.dayofweek, sales["date"].dt.dayofyear
for col in ["store", "product"]:
    sales[col] = sales[col].astype("category")
features = ["store", "product", "weekday", "dayofyear", "promo", "holiday", "price_pence",
            "lag7", "lag14", "lag21", "lag28", "mean4w", "lag364"]

fit_end, cal_end, test_end = pd.Timestamp("2025-06-29"), pd.Timestamp("2025-09-07"), pd.Timestamp("2025-11-30")
model = HistGradientBoostingRegressor(loss="poisson", max_iter=300, learning_rate=0.05,
                                      categorical_features="from_dtype", random_state=0)
model.fit(sales.loc[sales["date"] <= fit_end, features], sales.loc[sales["date"] <= fit_end, "units_sold"])
sales["forecast"] = model.predict(sales[features])

bread = sales[(sales["product"] == "bread") & (sales["stockout"] == 0)]     # days when sales = demand
calib = bread[(bread["date"] > fit_end) & (bread["date"] <= cal_end)]
test = bread[(bread["date"] > cal_end) & (bread["date"] <= test_end)]
residuals = (calib["units_sold"] - calib["forecast"]).to_numpy()

price, cost = 155, 55
ratio = (price - cost) / price
plans = {
    "order the forecast": np.round(test["forecast"]),
    f"newsvendor ({ratio:.2f} quantile)": np.ceil(test["forecast"] + np.quantile(residuals, ratio)),
    "forecast + 30% to be safe": np.ceil(test["forecast"] * 1.3),
}
demand = test["units_sold"].to_numpy()
for name, order in plans.items():
    order = order.to_numpy()
    sold = np.minimum(order, demand)
    profit = (price * sold - cost * order).sum() / 100
    print(f"{name:>27}: short on {np.mean(demand > order):.0%} of days, "
          f"{(order - sold).sum() / order.sum():.1%} wasted, profit £{profit:,.0f}")
```

The newsvendor order runs short on about a third of days, as designed, and makes the most money. "Forecast plus 30%" rarely runs out (11% of days) and makes the least: the waste costs more than the sales it saves. The difference is modest for bread, whose margin is high and whose forecast is good, and grows with forecast uncertainty and with the gap between the two costs. (The evaluation uses only days without a stockout, where sales equal demand. That excludes the busiest days, so it flatters every plan a little.)

Retail planning systems often express the same idea as **safety stock**: order the forecast plus $z \cdot \sigma \cdot \sqrt{L}$, where $\sigma$ is the daily forecast error's standard deviation, $L$ the lead time in days, and $z$ the normal quantile for the target service level. That formula assumes normal, independent errors; the empirical quantile above assumes neither.

### How many staff

Staffing is the same decision with different costs. An emergency department can't turn patients away, so the cost of being short is high, and rotas are set from a high quantile of arrivals for each hour of the week, not from the average. This department averages about one arrival an hour. Between 11:00 and noon on a Monday the average is about 2.2, but one Monday in ten brings 4 or more; across the week, the 90th percentile of an hour's arrivals is typically about twice its mean. You'll build a rota like this in the last exercise.

## In a library: MAPIE

**MAPIE** (scikit-learn-contrib) implements split, cross and jackknife+ conformal regression, conformalised quantile regression, conformal classification (prediction *sets*), and time-series methods including ACI. It isn't available in the browser. With MAPIE 1.x (the API below was checked against version 1.6.0's source), a split conformal regressor looks like this:

```python static
from mapie.regression import SplitConformalRegressor
from sklearn.ensemble import HistGradientBoostingRegressor

regressor = SplitConformalRegressor(
    estimator=HistGradientBoostingRegressor(),
    confidence_level=0.9,          # 1 - alpha
    prefit=False,                  # let MAPIE fit the estimator
)
regressor.fit(X_train, y_train)
regressor.conformalize(X_calib, y_calib)
points, intervals = regressor.predict_interval(X_test)   # intervals has shape (n_samples, 2, n_levels)
lower, upper = intervals[:, 0, 0], intervals[:, 1, 0]
```

MAPIE's API changed substantially in version 1.0 (the older `MapieRegressor` with `alpha=` is gone), so check the version and documentation before copying older examples. `ConformalizedQuantileRegressor` does CQR, and `TimeSeriesRegressor` covers EnbPI and ACI.

## Common mistakes

- **Reporting a confidence interval when you need a prediction interval.** A model's average treatment time may be known to ±3 minutes while individual patients vary by hours.
- **Calibrating on training data.** In-sample residuals are too small, so the interval is too narrow. Calibrate on data the model never saw.
- **Checking coverage only overall.** Marginal coverage can hide a group that's covered 80% of the time.
- **Assuming exchangeability on time series.** A static calibration set goes stale. Recalibrate on recent data, use an adaptive method, and monitor coverage by period.
- **Crossing quantiles.** Separately trained quantile models can predict a 5th percentile above the 95th for some inputs. Sort the predictions, or use a model that fits all quantiles together.
- **Choosing the interval level by habit.** For a decision, the right quantile comes from the costs (the critical ratio), not from the tradition of 95%.

## How it's done at work

Intervals turn up wherever a forecast feeds a decision with asymmetric costs: stock levels, staffing rotas, delivery promises ("arrives Tuesday to Thursday"), energy trading, capacity planning and risk limits. In production, teams log the interval with every prediction and monitor coverage over time, just like accuracy, with an alert when recent coverage falls below target. A reviewer will ask: what level and why; what the coverage and width are on held-out data, overall and by the groups that matter; how calibration data relates in time to the live data; and what happens when coverage drifts.

## Practice

:::exercise int-pinball The pinball loss
Write `pinball_loss(y, q, tau)` returning the mean pinball loss of predictions `q` for outcomes `y` at quantile level `tau`: for each case, `tau * (y - q)` if `y >= q`, otherwise `(1 - tau) * (q - y)`. Both arguments may be lists or arrays (or `q` a single number). Return a float.

@@starter
import numpy as np

def pinball_loss(y, q, tau):
    y, q = np.asarray(y, dtype=float), np.asarray(q, dtype=float)
    return float(np.mean(np.abs(y - q)))

@@solution
import numpy as np

def pinball_loss(y, q, tau):
    y, q = np.asarray(y, dtype=float), np.asarray(q, dtype=float)
    diff = y - q
    return float(np.mean(np.where(diff >= 0, tau * diff, (tau - 1) * diff)))

@@tests
import math
import numpy as np

def test_hand_example():
    """Under- and over-predictions are weighted differently"""
    # y=10, q=8: under by 2 -> 0.9*2 = 1.8;  y=10, q=13: over by 3 -> 0.1*3 = 0.3
    assert math.isclose(pinball_loss([10, 10], [8, 13], 0.9), (1.8 + 0.3) / 2)

def test_median_is_half_mae():
    """At tau = 0.5 the pinball loss is half the absolute error"""
    y, q = np.array([3.0, 7.0, 1.0]), np.array([4.0, 5.0, 1.0])
    assert math.isclose(pinball_loss(y, q, 0.5), 0.5 * np.mean(np.abs(y - q)))

def test_minimised_at_quantile():
    """The best constant prediction is the tau quantile"""
    rng = np.random.default_rng(0)
    y = rng.exponential(10, 4001)
    grid = np.linspace(0, 60, 1201)
    best = grid[np.argmin([pinball_loss(y, c, 0.8) for c in grid])]
    assert abs(best - np.quantile(y, 0.8)) < 0.3

@@hint
With `diff = y - q`, the loss is `tau * diff` when `diff >= 0` and `(tau - 1) * diff` otherwise.
:::

:::exercise int-conformal Split conformal interval
Write `split_conformal(cal_true, cal_pred, new_pred, alpha)`. Compute the absolute residuals on the calibration set, take the `ceil((n + 1) * (1 - alpha))`-th smallest (counting from 1) as `q_hat`, and return `(lower, upper)` NumPy arrays: `new_pred - q_hat` and `new_pred + q_hat`. If that rank is larger than `n` (too few calibration cases for the level asked), use `q_hat = np.inf`.

@@starter
import numpy as np

def split_conformal(cal_true, cal_pred, new_pred, alpha):
    scores = np.abs(np.asarray(cal_true) - np.asarray(cal_pred))
    q_hat = np.quantile(scores, 1 - alpha)
    new_pred = np.asarray(new_pred, dtype=float)
    return new_pred - q_hat, new_pred + q_hat

@@solution
import numpy as np

def split_conformal(cal_true, cal_pred, new_pred, alpha):
    scores = np.sort(np.abs(np.asarray(cal_true, dtype=float) - np.asarray(cal_pred, dtype=float)))
    n = len(scores)
    k = int(np.ceil((n + 1) * (1 - alpha)))
    q_hat = np.inf if k > n else scores[k - 1]
    new_pred = np.asarray(new_pred, dtype=float)
    return new_pred - q_hat, new_pred + q_hat

@@tests
import numpy as np

def test_rank():
    """Uses the ceil((n+1)(1-alpha))-th smallest score"""
    cal_true = np.arange(10, dtype=float)
    cal_pred = np.zeros(10)                       # scores 0..9
    lo, hi = split_conformal(cal_true, cal_pred, [100.0], 0.2)
    # ceil(11 * 0.8) = 9 -> the 9th smallest score is 8
    assert lo.tolist() == [92.0] and hi.tolist() == [108.0]

def test_too_few_cases():
    """With too little calibration data the interval is infinite"""
    lo, hi = split_conformal([1.0, 2.0, 3.0], [0.0, 0.0, 0.0], [5.0], 0.1)
    assert np.isinf(lo[0]) and np.isinf(hi[0])

def test_coverage():
    """Covers at least 1 - alpha on exchangeable data"""
    rng = np.random.default_rng(1)
    x = rng.uniform(0, 10, 6000)
    y = 2 * x + rng.standard_t(3, 6000)
    pred = 2 * x
    lo, hi = split_conformal(y[:1000], pred[:1000], pred[1000:], 0.1)
    covered = np.mean((y[1000:] >= lo) & (y[1000:] <= hi))
    assert 0.885 <= covered <= 0.93, covered

@@hint
Sort the scores, compute `k = ceil((n + 1) * (1 - alpha))`, and take `scores[k - 1]`.
:::

:::exercise int-coverage Coverage by group
Write `coverage_report(df, group)`. `df` has columns `y`, `lower` and `upper`, plus the column named by `group`. Return a DataFrame indexed by group (sorted), with columns `coverage` (share of rows with `lower <= y <= upper`), `mean_width` (mean of `upper - lower`) and `n` (row count), plus a final row labelled `"all"` with the same figures for every row.

@@starter
import pandas as pd

def coverage_report(df, group):
    inside = (df["y"] >= df["lower"]) & (df["y"] <= df["upper"])
    return pd.DataFrame({"coverage": [inside.mean()], "mean_width": [(df["upper"] - df["lower"]).mean()], "n": [len(df)]}, index=["all"])

@@solution
import pandas as pd

def coverage_report(df, group):
    work = df.assign(covered=(df["y"] >= df["lower"]) & (df["y"] <= df["upper"]), width=df["upper"] - df["lower"])
    by_group = work.groupby(group).agg(coverage=("covered", "mean"), mean_width=("width", "mean"), n=("y", "size")).sort_index()
    overall = pd.DataFrame({"coverage": [work["covered"].mean()], "mean_width": [work["width"].mean()], "n": [len(work)]}, index=["all"])
    return pd.concat([by_group, overall])

@@tests
import math
import pandas as pd

def frame():
    return pd.DataFrame({
        "shop":  ["York", "York", "York", "Hull", "Hull"],
        "y":     [10, 12, 30, 5, 8],
        "lower": [8, 8, 10, 4, 9],
        "upper": [14, 11, 20, 6, 12],
    })

def test_groups():
    """Coverage, width and count per group"""
    r = coverage_report(frame(), "shop")
    assert list(r.index) == ["Hull", "York", "all"]
    assert math.isclose(r.loc["York", "coverage"], 1 / 3) and math.isclose(r.loc["Hull", "coverage"], 0.5)
    assert math.isclose(r.loc["York", "mean_width"], (6 + 3 + 10) / 3) and r.loc["Hull", "n"] == 2

def test_overall_row():
    """The 'all' row pools every case"""
    r = coverage_report(frame(), "shop")
    assert math.isclose(r.loc["all", "coverage"], 2 / 5) and r.loc["all", "n"] == 5

def test_edges_count_as_inside():
    """A value exactly on a bound is covered"""
    df = pd.DataFrame({"g": ["a"], "y": [5.0], "lower": [5.0], "upper": [7.0]})
    assert coverage_report(df, "g").loc["a", "coverage"] == 1.0
:::

:::exercise int-rota An emergency department rota
The department sets its nurse rota from arrivals. Write `staff_plan(arrivals, quantile, patients_per_nurse)`. `arrivals` is a pandas Series of arrival counts per hour, indexed by an hourly `DatetimeIndex`. For each hour of the week (Monday 00:00 is block 0, Sunday 23:00 is block 167), take the `quantile` of that block's counts across all weeks (`Series.quantile`, default interpolation), divide by `patients_per_nurse`, and round **up**, with at least 1 nurse on duty every hour. Return a Series of 168 integers indexed 0 to 167.

@@starter
import numpy as np
import pandas as pd

def staff_plan(arrivals, quantile, patients_per_nurse):
    block = arrivals.index.dayofweek * 24 + arrivals.index.hour
    mean = arrivals.groupby(block).mean()
    return np.ceil(mean / patients_per_nurse).astype(int)

@@solution
import numpy as np
import pandas as pd

def staff_plan(arrivals, quantile, patients_per_nurse):
    block = arrivals.index.dayofweek * 24 + arrivals.index.hour
    q = arrivals.groupby(block).quantile(quantile)
    nurses = np.ceil(q / patients_per_nurse).clip(lower=1).astype(int)
    return nurses.reindex(range(168), fill_value=1)

@@tests
import numpy as np
import pandas as pd

def hourly_ed():
    visits = pd.read_csv("data/ed_visits.csv")
    t = pd.to_datetime(visits["arrival_time"], utc=True).dt.tz_convert("Europe/London").dt.tz_localize(None)
    return t.dt.floor("h").value_counts().reindex(pd.date_range("2024-01-01", "2024-12-30 23:00", freq="h"), fill_value=0)

def test_small_example():
    """Quantile per hour of the week, divided and rounded up"""
    idx = pd.date_range("2024-01-01", periods=168 * 3, freq="h")      # three Mondays-to-Sundays
    counts = pd.Series(1, index=idx)
    counts[idx.dayofweek * 24 + idx.hour == 9] = [2, 6, 10]          # Monday 09:00 in each week
    plan = staff_plan(counts, 0.5, 4)
    assert len(plan) == 168 and list(plan.index) == list(range(168))
    assert plan[9] == 2                                               # median 6 / 4 -> 1.5 -> 2
    assert plan[10] == 1                                              # 1 / 4 rounds up to 1

def test_minimum_one():
    """Never fewer than one nurse"""
    idx = pd.date_range("2024-01-01", periods=168 * 2, freq="h")
    assert (staff_plan(pd.Series(0, index=idx), 0.9, 3) == 1).all()

def test_real_data():
    """A high quantile needs more staff than the mean would suggest"""
    arrivals = hourly_ed()
    plan = staff_plan(arrivals, 0.9, 1)
    block = arrivals.index.dayofweek * 24 + arrivals.index.hour
    by_mean = np.ceil(arrivals.groupby(block).mean()).clip(lower=1)
    assert plan.sum() >= by_mean.sum()
    assert plan.dtype.kind == "i"

@@hint
`block = index.dayofweek * 24 + index.hour`, then `groupby(block).quantile(q)`, divide, `np.ceil`, and `clip(lower=1)`.
:::

:::quiz int-quiz Quick check
? A model's 90% prediction intervals cover 90% of test patients overall, but 78% of the most urgent ones. What's going on?
- [x] Conformal methods guarantee coverage on average over everyone (marginal coverage), not within each group
- [ ] The intervals are broken and must be rebuilt
- [ ] 78% is within rounding of 90%
> Check coverage by group. Adaptive intervals (CQR) or per-group calibration help.

? Why must conformal calibration use data the model wasn't trained on?
- [x] Residuals on training data are too small, so intervals built from them are too narrow
- [ ] The guarantee needs a different model
- [ ] Training data has no residuals
> The guarantee relies on calibration scores behaving like the score of a new case.

? Unsold flowers cost the shop £2 each and a missed sale loses £3 of margin. Which quantile of demand should it stock?
- [ ] The median
- [x] The 60th percentile
- [ ] The 95th percentile
> The critical ratio is c_u / (c_u + c_o) = 3 / 5 = 0.6.

? You calibrate a conformal interval on summer data and use it all winter. What's the risk?
- [x] Exchangeability fails: winter errors are larger, so coverage falls below the target
- [ ] None: conformal prediction makes no assumptions
- [ ] The intervals become too wide
> Recalibrate on a rolling window or use an adaptive method, and monitor coverage by period.

? Two methods both cover 90% of held-out cases. One has a mean width of 120 minutes, the other 260. Which do you prefer?
- [x] The narrower one, after checking that its coverage also holds in the groups that matter
- [ ] The wider one, because it's safer
- [ ] Neither: coverage should be 100%
> With equal coverage, a narrower interval is more informative.
:::

## What's next

Intervals tell you how uncertain a prediction is. The next lessons return to the course's running thread of football and betting: [Ratings and time-aware features](/learn/applied-ml/ratings-and-features) builds stronger features for match models, and the goal models after it produce full probability distributions over scores, which are a kind of prediction interval for every market at once.
