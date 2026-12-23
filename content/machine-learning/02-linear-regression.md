---
title: Linear regression in practice
summary: Fit and interpret linear models, encode categories, check residuals, add non-linear features, and measure errors with MAE, RMSE and R².
minutes: 55
kind: lesson
---

Linear regression is the workhorse of statistics and the first model to try for any numeric target. It's fast, it's interpretable, and it makes a strong baseline that fancier models must beat.

The model predicts a weighted sum of the features:

$$
\hat{y} = w_0 + w_1 x_1 + w_2 x_2 + \dots + w_d x_d
$$

and chooses the weights that minimise the squared errors on the training data. You derived the solution in Phase 4.

## Fitting and interpreting

```python
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import train_test_split

houses = pd.read_csv("data/houses.csv")
features = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
X_train, X_test, y_train, y_test = train_test_split(houses[features], houses["price"], test_size=0.25, random_state=0)

model = LinearRegression().fit(X_train, y_train)
coefficients = pd.Series(model.coef_, index=features).round(0)
print(coefficients)
print("intercept:", round(model.intercept_))
```

Read each coefficient as: *the change in predicted price for a one-unit increase in that feature, holding the other features fixed*. So each extra m² adds about £2,100, each extra bathroom about £17,000, and each km from the centre costs nearly £4,000.

Be careful with interpretation:

- **Correlated features share credit.** `bedrooms` and `size_sqm` move together, so their individual coefficients can be unstable or even have surprising signs. The *predictions* are still fine.
- **Coefficients aren't causal.** Adding a bedroom by dividing a room wouldn't necessarily raise the value by that amount.
- **Scale matters for comparing coefficients.** To compare importance, standardise the features first, or use the permutation importance you'll meet later.

## Regression metrics

| Metric | Formula | Meaning |
| --- | --- | --- |
| MAE | mean of $\lvert y - \hat{y}\rvert$ | typical error, in the target's units; robust to outliers |
| RMSE | $\sqrt{\text{mean of } (y - \hat{y})^2}$ | like MAE but punishes big errors more |
| R² | $1 - \frac{\text{SSE}}{\text{total variance}}$ | share of variation explained; 1 is perfect, 0 is no better than predicting the mean |

```python
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import train_test_split

houses = pd.read_csv("data/houses.csv")
features = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
X_train, X_test, y_train, y_test = train_test_split(houses[features], houses["price"], test_size=0.25, random_state=0)
pred = LinearRegression().fit(X_train, y_train).predict(X_test)

print(f"MAE  £{mean_absolute_error(y_test, pred):,.0f}")
print(f"RMSE £{root_mean_squared_error(y_test, pred):,.0f}")
print(f"R²   {r2_score(y_test, pred):.3f}")
```

Report errors in the target's units (pounds, goals) whenever you can. "The model is typically off by £36,000" means something to everyone; an R² on its own doesn't.

## Categorical features: one-hot encoding

Models need numbers, but `neighbourhood` is text. You can't just number the categories (1 = Central, 2 = Riverside...), because that invents a fake order. Instead, **one-hot encode**: one 0/1 column per category:

```python
import pandas as pd

houses = pd.read_csv("data/houses.csv")
encoded = pd.get_dummies(houses[["neighbourhood"]], drop_first=True, dtype=int)
print(encoded.head())
print(encoded.columns.tolist())
```

`drop_first=True` drops one category (it becomes the reference level), since its column would be redundant for a linear model. In a pipeline you'll use scikit-learn's `OneHotEncoder` instead, which remembers the categories it saw during training.

```python
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split

houses = pd.read_csv("data/houses.csv")
numeric = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
X = pd.concat([houses[numeric], pd.get_dummies(houses["neighbourhood"], drop_first=True, dtype=int)], axis=1)
X_train, X_test, y_train, y_test = train_test_split(X, houses["price"], test_size=0.25, random_state=0)

model = LinearRegression().fit(X_train, y_train)
print(f"MAE with neighbourhood: £{mean_absolute_error(y_test, model.predict(X_test)):,.0f}")
print(pd.Series(model.coef_, index=X.columns).round(0).tail(4))
```

Adding the neighbourhood cuts the error noticeably. The neighbourhood coefficients are relative to the dropped reference category (Central).

## Residuals: what the model gets wrong

A **residual** is actual minus predicted. Plotting residuals against predictions reveals problems that a single score hides:

```python
import matplotlib.pyplot as plt
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import train_test_split

houses = pd.read_csv("data/houses.csv")
numeric = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
X = pd.concat([houses[numeric], pd.get_dummies(houses["neighbourhood"], drop_first=True, dtype=int)], axis=1)
X_train, X_test, y_train, y_test = train_test_split(X, houses["price"], test_size=0.25, random_state=0)
pred = LinearRegression().fit(X_train, y_train).predict(X_test)
residuals = y_test - pred

fig, ax = plt.subplots(figsize=(6, 3.5))
ax.scatter(pred / 1000, residuals / 1000, s=10, alpha=0.6)
ax.axhline(0, color="black", linewidth=1)
ax.set_xlabel("Predicted price (£k)")
ax.set_ylabel("Residual (£k)")
ax.set_title("Errors grow with price")
fig.tight_layout()
plt.show()
```

The spread fans out as prices rise: errors tend to be larger for expensive homes. A common remedy is to **model the log of the target**, so the model predicts percentage differences rather than pound differences. Whether it helps depends on what you measure:

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split

houses = pd.read_csv("data/houses.csv")
numeric = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
X = pd.concat([houses[numeric], pd.get_dummies(houses["neighbourhood"], drop_first=True, dtype=int)], axis=1)
X_train, X_test, y_train, y_test = train_test_split(X, houses["price"], test_size=0.25, random_state=0)

plain = LinearRegression().fit(X_train, y_train).predict(X_test)
logged = np.exp(LinearRegression().fit(X_train, np.log(y_train)).predict(X_test))
for name, pred in [("plain target", plain), ("log target", logged)]:
    mae = mean_absolute_error(y_test, pred)
    pct = np.mean(np.abs(y_test - pred) / y_test)
    print(f"{name}: MAE £{mae:,.0f}, mean percentage error {pct:.1%}")
```

On this data the two are close: the log model tends to do a little better on percentage error and a little worse in pounds, and which wins changes with the random split. There's no free lunch. Choose the transformation by the metric that matters for your decision, and compare options with cross-validation ([Overfitting, cross-validation and regularisation](/learn/machine-learning/overfitting-and-cross-validation)) rather than a single split.

### Back from logs: a median, not a mean

There's a subtlety in `np.exp(model.predict(...))`. A model of log price predicts the *average log price*, and the exponential of an average log is the **median** price, not the mean. Prices are skewed upwards, so the median is below the mean, and the converted predictions run slightly low on average. If you need the mean (to forecast total revenue, say), multiply by a correction factor: the average of the exponentiated training residuals, called Duan's **smearing** estimate.

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import train_test_split

houses = pd.read_csv("data/houses.csv")
numeric = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
X = pd.concat([houses[numeric], pd.get_dummies(houses["neighbourhood"], drop_first=True, dtype=int)], axis=1)
X_train, X_test, y_train, y_test = train_test_split(X, houses["price"], test_size=0.25, random_state=0)

model = LinearRegression().fit(X_train, np.log(y_train))
median_pred = np.exp(model.predict(X_test))
smear = np.mean(np.exp(np.log(y_train) - model.predict(X_train)))
print(f"actual mean price:            £{y_test.mean():,.0f}")
print(f"mean of exp(predictions):     £{median_pred.mean():,.0f}")
print(f"after smearing (x{smear:.4f}): £{(median_pred * smear).mean():,.0f}")
```

Here the gap is under 1%, because the log model's errors are small. On very skewed targets (insurance claims, customer spend) it can be 10% or more, which matters the moment someone adds the predictions up.

## Non-linear relationships

Linear regression is linear in its **weights**, not necessarily in the original features. Add transformed features, such as squares, logs or interactions, and it can fit curves:

```python
import matplotlib.pyplot as plt
import numpy as np
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import PolynomialFeatures

rng = np.random.default_rng(0)
x = np.sort(rng.uniform(0, 6, 80))
y = np.sin(x) + rng.normal(0, 0.2, 80)
X = x.reshape(-1, 1)

fig, ax = plt.subplots(figsize=(6, 3.5))
ax.scatter(x, y, s=12, color="grey")
for degree in [1, 3]:
    model = make_pipeline(PolynomialFeatures(degree), LinearRegression()).fit(X, y)
    ax.plot(x, model.predict(X), label=f"degree {degree}")
ax.legend()
ax.set_title("Polynomial features let a linear model bend")
fig.tight_layout()
plt.show()
```

More flexibility isn't free: with too many features, the model starts fitting noise. That's overfitting, the subject of [Overfitting, cross-validation and regularisation](/learn/machine-learning/overfitting-and-cross-validation).

## How sure are the coefficients?

A coefficient is an estimate from a sample, so it has uncertainty. scikit-learn doesn't report it; **statsmodels**, the standard Python library for classical statistics, does. Its `OLS` fits the same least-squares model and gives a standard error and a 95% confidence interval for each coefficient:

```python
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.outliers_influence import variance_inflation_factor

houses = pd.read_csv("data/houses.csv")
numeric = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
X = sm.add_constant(houses[numeric].astype(float))          # statsmodels doesn't add an intercept itself
ols = sm.OLS(houses["price"], X).fit()
table = pd.DataFrame({"coef": ols.params, "std err": ols.bse, "95% low": ols.conf_int()[0], "95% high": ols.conf_int()[1]})
print(table.round(0))

vif = {col: variance_inflation_factor(X.to_numpy(), i) for i, col in enumerate(X.columns) if col != "const"}
print("\nvariance inflation factors:", {k: round(float(v), 1) for k, v in vif.items()})
```

Size is pinned down tightly (about £1,900 to £2,200 per m²). The bedrooms interval runs from minus £4,500 to plus £7,500: the data can't even tell you the sign. That's **multicollinearity**: bedrooms are strongly correlated with size (0.81) and bathrooms, so once size is in the model there's little independent information left about bedrooms. The **variance inflation factor** (VIF) measures it: how much a coefficient's variance is inflated by its correlation with the other features. 1 means none; values above 5 or 10 are the usual warning signs, and bedrooms at about 4 is getting there.

Multicollinearity doesn't hurt predictions, only the interpretation of individual coefficients. If you need to interpret them, combine or drop overlapping features; if you only need predictions, regularisation ([Overfitting, cross-validation and regularisation](/learn/machine-learning/overfitting-and-cross-validation)) keeps the weights stable. And remember the intervals assume the model's form is right and the rows are independent; they say nothing about causation.

## Counts: Poisson regression

Some targets are **counts**: support calls per customer, claims per policy, goals per match. They can't be negative and their spread grows with their mean, so a straight-line model fits them badly. **Poisson regression** is the standard fix: it models the *log* of the expected count as a linear function of the features, so predictions are always positive and effects are multiplicative. It's one of a family called **generalised linear models** (GLMs); `GammaRegressor` is its sibling for positive, skewed amounts like insurance claim sizes. Here it predicts how many times a streaming subscriber contacts support:

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression, PoissonRegressor
from sklearn.metrics import mean_poisson_deviance
from sklearn.model_selection import train_test_split

subs = pd.read_csv("data/subscriptions.csv")
features = ["tenure_months", "hours_30d", "logins_30d", "payment_failures_90d"]
X_train, X_test, y_train, y_test = train_test_split(subs[features], subs["support_contacts_90d"], test_size=0.25, random_state=0)

linear = LinearRegression().fit(X_train, y_train)
poisson = PoissonRegressor(alpha=0, max_iter=1000).fit(X_train, y_train)
linear_pred = linear.predict(X_test)
print(f"mean contacts {y_test.mean():.2f}; linear model predicts a negative count for {np.mean(linear_pred < 0):.1%} of subscribers")
print(f"Poisson deviance (lower is better): linear {mean_poisson_deviance(y_test, np.clip(linear_pred, 1e-6, None)):.3f}, "
      f"Poisson {mean_poisson_deviance(y_test, poisson.predict(X_test)):.3f}")
print("multiplier per unit of each feature:", dict(zip(features, np.exp(poisson.coef_).round(3).tolist())))
```

The linear model predicts impossible negative counts for some subscribers and fits worse on the Poisson deviance (the counts version of squared error). The Poisson coefficients read as multipliers: `exp(coef)` above 1 raises the expected count, below 1 lowers it. Each extra login in the last 30 days multiplies the expected number of contacts by about 0.96: engaged subscribers need less help.

## Predicting a quantile instead of the mean

Least squares predicts the **mean**. Often you need something else. The shop wants to promise customers a delivery time it will meet nine times out of ten: that's the **90th percentile** of delivery time, not the average. Train for it directly with the **pinball** (quantile) loss: for quantile $q$, an under-prediction costs $q$ times the error and an over-prediction $(1 - q)$ times it. With $q = 0.9$, being too low is nine times worse than being too high, so the model learns to aim high:

$$
L_q(y, \hat{y}) = \begin{cases} q\,(y - \hat{y}) & y \ge \hat{y} \\ (1 - q)\,(\hat{y} - y) & y < \hat{y} \end{cases}
$$

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression, QuantileRegressor
from sklearn.metrics import mean_pinball_loss
from sklearn.model_selection import train_test_split

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "delivered_at"]).dropna(subset=["delivered_at", "distance_km"])
d["hours"] = (d["delivered_at"] - d["dispatched_at"]).dt.total_seconds() / 3600
d = d[d["hours"] > 0]                                     # drop the rows with a broken scanner clock
X = pd.get_dummies(d[["distance_km", "service", "carrier"]], drop_first=True, dtype=float)
X_train, X_test, y_train, y_test = train_test_split(X, d["hours"], test_size=0.25, random_state=0)

mean_model = LinearRegression().fit(X_train, y_train)
p90_model = QuantileRegressor(quantile=0.9, alpha=0, solver="highs").fit(X_train.iloc[:3000], y_train.iloc[:3000])
for name, pred in [("least squares (mean)", mean_model.predict(X_test)), ("quantile 0.9", p90_model.predict(X_test))]:
    print(f"{name:>21}: delivered within the prediction {np.mean(y_test <= pred):.0%} of the time, "
          f"pinball loss (q=0.9) {mean_pinball_loss(y_test, pred, alpha=0.9):.2f} hours")
```

The quantile model's predictions are met 90% of the time, as intended; the mean model's only about two times in three. (It's fitted on 3,000 rows because `QuantileRegressor` solves a linear programme, which gets slow on large data; gradient boosting with `loss="quantile"` scales better, as the boosting lesson shows.) Phase 6 builds on this for prediction intervals.

## Practice

:::exercise lr-metrics Regression report
Write `regression_report(y_true, y_pred)` returning a dictionary with `"mae"`, `"rmse"` and `"r2"`, using scikit-learn's metric functions, each rounded to 3 decimals.

@@starter
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error

def regression_report(y_true, y_pred):
    return {}

@@solution
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error

def regression_report(y_true, y_pred):
    return {
        "mae": round(mean_absolute_error(y_true, y_pred), 3),
        "rmse": round(root_mean_squared_error(y_true, y_pred), 3),
        "r2": round(r2_score(y_true, y_pred), 3),
    }

@@tests
def test_values():
    """Known values"""
    got = regression_report([3, 5, 7, 9], [2, 5, 8, 11])
    assert got == {"mae": 1.0, "rmse": round((6 / 4) ** 0.5, 3), "r2": round(1 - 6 / 20, 3)}, got

def test_perfect():
    """Perfect predictions"""
    assert regression_report([1, 2, 3], [1, 2, 3]) == {"mae": 0.0, "rmse": 0.0, "r2": 1.0}
:::

:::exercise lr-encode Encode and fit
Write `fit_house_model(houses, seed)`:

1. Build `X` from the numeric columns `size_sqm`, `bedrooms`, `bathrooms`, `age_years`, `distance_km`, `has_garden`, plus one-hot columns for `neighbourhood` (`pd.get_dummies(..., drop_first=True, dtype=int)`).
2. Split 75/25 with `random_state=seed`.
3. Fit `LinearRegression` on the **log** of the price.
4. Return the test MAE in pounds (convert predictions back with `np.exp`), rounded to the nearest pound as an int.

@@starter
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split

def fit_house_model(houses, seed):
    return 0

@@solution
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split

def fit_house_model(houses, seed):
    numeric = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
    X = pd.concat([houses[numeric], pd.get_dummies(houses["neighbourhood"], drop_first=True, dtype=int)], axis=1)
    X_train, X_test, y_train, y_test = train_test_split(X, houses["price"], test_size=0.25, random_state=seed)
    model = LinearRegression().fit(X_train, np.log(y_train))
    return int(round(mean_absolute_error(y_test, np.exp(model.predict(X_test)))))

@@tests
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split

def reference(houses, seed):
    num = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
    X = pd.concat([houses[num], pd.get_dummies(houses["neighbourhood"], drop_first=True, dtype=int)], axis=1)
    a, b, c, d = train_test_split(X, houses["price"], test_size=0.25, random_state=seed)
    m = LinearRegression().fit(a, np.log(c))
    return int(round(mean_absolute_error(d, np.exp(m.predict(b)))))

def test_reference():
    """Matches the expected MAE"""
    houses = pd.read_csv("data/houses.csv")
    assert fit_house_model(houses, 3) == reference(houses, 3)

def test_better_than_plain():
    """Beats a plain model without neighbourhood"""
    houses = pd.read_csv("data/houses.csv")
    Xtr, Xte, ytr, yte = train_test_split(houses[["size_sqm", "age_years"]], houses["price"], test_size=0.25, random_state=3)
    plain = mean_absolute_error(yte, LinearRegression().fit(Xtr, ytr).predict(Xte))
    assert fit_house_model(houses, 3) < plain
:::

:::exercise lr-pinball The pinball loss
Write `pinball_loss(y_true, y_pred, q)` returning the mean pinball loss for quantile `q` as a float: for each row, `q * (y - pred)` if the actual value is at or above the prediction, otherwise `(1 - q) * (pred - y)`.

Then set `best_constant` to the value, from the candidates `[40, 50, 60, 70, 80, 90, 100]`, with the lowest pinball loss at `q = 0.9` when used as the prediction for every row of `hours` below. It should land near the 90th percentile.

@@starter
import numpy as np

def pinball_loss(y_true, y_pred, q):
    return 0.0

hours = np.random.default_rng(0).gamma(4, 15, 2000)
best_constant = None

@@solution
import numpy as np

def pinball_loss(y_true, y_pred, q):
    y_true, y_pred = np.asarray(y_true, float), np.asarray(y_pred, float)
    diff = y_true - y_pred
    return float(np.mean(np.where(diff >= 0, q * diff, (q - 1) * diff)))

hours = np.random.default_rng(0).gamma(4, 15, 2000)
candidates = [40, 50, 60, 70, 80, 90, 100]
best_constant = min(candidates, key=lambda c: pinball_loss(hours, np.full(len(hours), c), 0.9))

@@tests
import numpy as np
from sklearn.metrics import mean_pinball_loss

def test_matches_sklearn():
    """Matches scikit-learn's mean_pinball_loss"""
    y = np.array([10.0, 20.0, 30.0, 40.0])
    pred = np.array([12.0, 18.0, 35.0, 40.0])
    for q in [0.1, 0.5, 0.9]:
        assert np.isclose(pinball_loss(y, pred, q), mean_pinball_loss(y, pred, alpha=q))

def test_asymmetric():
    """At q=0.9, predicting too low costs nine times more than too high"""
    assert np.isclose(pinball_loss([10.0], [9.0], 0.9), 0.9)
    assert np.isclose(pinball_loss([10.0], [11.0], 0.9), 0.1)

def test_best_constant():
    """The best constant is the candidate nearest the 90th percentile"""
    hours = np.random.default_rng(0).gamma(4, 15, 2000)
    candidates = [40, 50, 60, 70, 80, 90, 100]
    assert best_constant == min(candidates, key=lambda c: mean_pinball_loss(hours, np.full(len(hours), c), alpha=0.9))
    assert abs(best_constant - np.quantile(hours, 0.9)) <= 10
:::

:::quiz lr-quiz Quick check
? A coefficient of 2,600 on `size_sqm` means:
- [x] Each extra m² adds about £2,600 to the predicted price, holding other features fixed
- [ ] Size causes price to rise by £2,600
- [ ] Size is the most important feature
> Interpretation is "holding other features fixed", and not causal.

? Why not encode neighbourhoods as 1, 2, 3, 4, 5?
- [x] It invents an order and equal spacing that don't exist
- [ ] Models can't handle integers
> One-hot encoding avoids fake ordering.

? Residuals fan out as predictions grow. What's a common thing to try?
- [x] Model the log of the target, then check whether it improves the metric you care about
- [ ] Remove the largest houses
- [ ] Use fewer features
> Logs turn multiplicative effects into additive ones, but always validate the change.

? Which metric is in the same units as the target and treats all errors equally?
- [x] MAE
- [ ] R²
- [ ] RMSE
> RMSE is also in the target's units, but it weights large errors more.
? Bedrooms has a coefficient of £1,500 with a 95% interval from −£4,500 to £7,500, and a VIF of 4. What's the sensible reading?
- [x] Bedrooms overlaps heavily with size and bathrooms, so the data can't pin down its separate effect; predictions are still fine
- [ ] Bedrooms don't affect house prices
- [ ] The model is broken and should be discarded
> Multicollinearity makes individual coefficients uncertain without hurting predictions.

? The shop wants a delivery time it will meet 95% of the time. What should the model predict?
- [x] The 95th percentile, trained with the pinball loss at q = 0.95
- [ ] The mean delivery time
- [ ] The mean plus one standard deviation
> Train for the quantile you need; the mean is met only about half the time on skewed data.
:::
