---
title: Pipelines and feature engineering
summary: Combine preprocessing and models into one leak-proof object with Pipeline and ColumnTransformer; handle missing values, rare and high-cardinality categories (with target encoding done safely), dates and cycles; write your own transformers; and catch a leaking feature in a churn model.
minutes: 70
kind: lesson
---

Real datasets mix numbers, categories and missing values, and need several preprocessing steps before a model can use them. Doing those steps by hand is error-prone, and it's the most common source of **data leakage** in ML projects. scikit-learn's pipelines solve both problems.

## The leakage trap

Suppose you standardise all your data, *then* split it into train and test. The scaler's mean and standard deviation were computed using the test rows too, so a little information about the test set has leaked into training. With scaling the effect is small; with steps like imputation, feature selection or target encoding, it can make a useless model look excellent.

The rule: **every step that learns from data must learn only from the training data**, and then be applied unchanged to validation and test data. Pipelines enforce this automatically, including inside cross-validation.

## Pipeline

A `Pipeline` chains steps; the last one is the model. Calling `fit` fits each step in order on the training data; `predict` pushes new data through the same fitted steps:

```python
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

subs = pd.read_csv("data/subscriptions.csv")
X = subs[["tenure_months", "logins_30d", "hours_30d", "support_contacts_90d", "payment_failures_90d"]]
y = subs["churned_90d"]
pipe = Pipeline([
    ("scale", StandardScaler()),
    ("model", LogisticRegression(max_iter=1000)),
])
scores = cross_val_score(pipe, X, y, cv=5, scoring="roc_auc")      # the scaler is refitted inside every fold: no leakage
print(f"CV ROC AUC {scores.mean():.3f}")
pipe.fit(X, y)
print(pipe.named_steps["model"].coef_.round(2))
```

`make_pipeline(StandardScaler(), LogisticRegression())` is a shortcut that names the steps automatically (`standardscaler`, `logisticregression`).

## ColumnTransformer: different steps for different columns

Numeric columns need scaling and imputation; categorical columns need encoding. `ColumnTransformer` applies the right steps to each group of columns and glues the results together:

```python
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import KFold, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

houses = pd.read_csv("data/houses.csv")
rng = np.random.default_rng(0)
houses.loc[rng.random(len(houses)) < 0.1, "age_years"] = np.nan      # simulate some missing ages

numeric = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]
categorical = ["neighbourhood"]

preprocess = ColumnTransformer([
    ("num", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), numeric),
    ("cat", OneHotEncoder(handle_unknown="ignore"), categorical),
])
model = Pipeline([("prep", preprocess), ("reg", LinearRegression())])

X, y = houses[numeric + categorical], houses["price"]
mae = -cross_val_score(model, X, y, cv=KFold(5, shuffle=True, random_state=0), scoring="neg_mean_absolute_error").mean()
print(f"CV MAE £{mae:,.0f}")

model.fit(X, y)
print(model.named_steps["prep"].get_feature_names_out())
```

- `SimpleImputer` fills missing values with a statistic learned from the training data (`mean`, `median`, `most_frequent` or a constant).
- `OneHotEncoder(handle_unknown="ignore")` learns the categories seen in training and encodes an unseen category as all zeros instead of crashing, which matters in production.
- The whole thing is **one object**: fit it, cross-validate it, tune it, save it, deploy it.

## Feature engineering

Better features usually beat fancier models. Feature engineering means using domain knowledge to create inputs that make the pattern easier to learn:

| Idea | Example |
| --- | --- |
| Ratios and differences | rooms per m², debt-to-income ratio, goal difference, home rating minus away rating |
| Transformations | log of skewed values (prices, incomes), square roots of counts |
| Date parts | day of week, month, days since last match (rest days) |
| Aggregates over history | rolling form, season-to-date averages (always shifted!) |
| Interactions | size × neighbourhood quality |
| Binning | age groups, odds bands |

`FunctionTransformer` puts your own feature code inside a pipeline:

```python
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import KFold, cross_val_score
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

def add_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["log_size"] = np.log(df["size_sqm"])
    df["rooms"] = df["bedrooms"] + df["bathrooms"]
    df["near_centre"] = (df["distance_km"] < 3).astype(int)
    return df

houses = pd.read_csv("data/houses.csv")
X, y = houses.drop(columns=["price"]), houses["price"]

numeric = ["size_sqm", "log_size", "rooms", "age_years", "distance_km", "near_centre", "has_garden"]
model = Pipeline([
    ("features", FunctionTransformer(add_features)),
    ("prep", ColumnTransformer([
        ("num", StandardScaler(), numeric),
        ("cat", OneHotEncoder(handle_unknown="ignore"), ["neighbourhood"]),
    ])),
    ("reg", LinearRegression()),
])
mae = -cross_val_score(model, X, y, cv=KFold(5, shuffle=True, random_state=0), scoring="neg_mean_absolute_error").mean()
print(f"with engineered features: CV MAE £{mae:,.0f}")
```

Because `add_features` only looks at each row's own values, it can't leak through the split. It can still leak through *meaning*: a feature like "price per m²" is a ratio of each house's own columns, but one of them is the price you're trying to predict, so it smuggles the answer in. Before adding any feature, ask whether you'd know its value at the moment you make the prediction. Features that look across rows (rolling averages, group means, target encoding) need more care: compute them from the past only, or inside the training fold.

:::tip The most valuable features come from understanding the problem
For football, domain knowledge suggests team strength (ratings), recent form, rest days, travel and injuries. For fraud, transaction velocity and deviations from a customer's usual behaviour. Talking to people who know the domain is often the fastest way to a better model.
:::

## Missing values that mean something

`SimpleImputer` fills gaps, but a gap is often information. In `subscriptions.csv`, `discount_ends_in_days` is blank for the 93% of subscribers with no introductory discount, and `hours_change_pct` is blank when there was nothing to compare with. Filling them with the median erases that. `add_indicator=True` keeps it, by adding a 0/1 column per feature that had missing values in training:

```python
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

subs = pd.read_csv("data/subscriptions.csv")
train, test = subs[subs["snapshot_date"] < "2024-12-31"], subs[subs["snapshot_date"] == "2024-12-31"]   # split by time
NUMERIC = ["tenure_months", "profiles", "logins_30d", "hours_30d", "hours_change_pct", "support_contacts_90d",
           "payment_failures_90d", "discount_ends_in_days", "monthly_fee_pence"]
print(subs[NUMERIC].isna().mean().loc[lambda m: m > 0].round(3))

for indicator in [False, True]:
    prep = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=indicator)), ("scale", StandardScaler())]), NUMERIC),
        ("cat", OneHotEncoder(handle_unknown="ignore"), ["plan", "contract"]),
    ])
    model = Pipeline([("prep", prep), ("model", LogisticRegression(max_iter=2000))]).fit(train, train["churned_90d"])
    print(f"add_indicator={indicator}: test ROC AUC {roc_auc_score(test['churned_90d'], model.predict_proba(test)[:, 1]):.3f}")
```

The indicators help: "has an introductory discount that's about to end" is a strong churn signal in this data, and filling every blank with the median of the few who have a discount hid it. Note the split: train on the first three quarterly snapshots, test on the last, because churn is predicted forwards in time.

## High-cardinality categories and target encoding

`signup_partner` records which of about 70 marketing partners brought each subscriber in (blank for those who came directly). One-hot encoding gives one column per partner, and partners with a dozen subscribers get noisy weights. Two standard remedies:

- **Group rare categories**: `OneHotEncoder(min_frequency=20)` folds every category seen fewer than 20 times in training into one "infrequent" column.
- **Target encoding**: replace each category with the average target for that category (here, its churn rate), shrunk towards the overall average when the category is small. One column, however many categories.

Target encoding uses the target, so done naively it leaks: a row's own label is part of its category's average, and a small category's average is mostly its own rows' labels. `TargetEncoder` avoids this with **cross-fitting**: during `fit_transform` it encodes each training row using averages computed on the *other* folds. Here's the leak in its purest form, a column of 2,000 random "categories" with no relation to churn at all:

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import TargetEncoder

subs = pd.read_csv("data/subscriptions.csv")
rng = np.random.default_rng(0)
subs["noise_code"] = rng.integers(0, 2000, len(subs)).astype(str)      # pure noise, about 7 rows per code
train, test = subs[subs["snapshot_date"] < "2024-12-31"], subs[subs["snapshot_date"] == "2024-12-31"]
y_train, y_test = train["churned_90d"], test["churned_90d"]

naive_means = y_train.groupby(train["noise_code"]).mean()                 # WRONG: every row sees its own label
naive_train = train["noise_code"].map(naive_means).to_frame("code_rate")
naive_test = test["noise_code"].map(naive_means).fillna(y_train.mean()).to_frame("code_rate")

encoder = TargetEncoder(random_state=0)                                   # RIGHT: cross-fitted
fitted_train = pd.DataFrame(encoder.fit_transform(train[["noise_code"]], y_train), columns=["code_rate"])
fitted_test = pd.DataFrame(encoder.transform(test[["noise_code"]]), columns=["code_rate"])

for name, a, b in [("naive mean encoding", naive_train, naive_test), ("TargetEncoder", fitted_train, fitted_test)]:
    model = HistGradientBoostingClassifier(max_iter=100, random_state=0).fit(a, y_train)
    print(f"{name:>20}: train AUC {roc_auc_score(y_train, model.predict_proba(a)[:, 1]):.3f}, "
          f"test AUC {roc_auc_score(y_test, model.predict_proba(b)[:, 1]):.3f}")
```

The naive encoding makes pure noise look like a strong feature in training; it's worthless on new data. Cross-fitting shows the truth on both. Use `TargetEncoder` inside a pipeline, never a hand-rolled group mean, and always call `fit_transform` (not `fit` then `transform`) on training data, which is what a pipeline does.

## Dates and cycles

Dates hide several features: day of week, month, hour, days since an event, whether it's a holiday. Cyclical ones need care: as numbers, hour 23 and hour 0 are far apart, though they're an hour apart in reality. Encode a cycle as a point on a circle, with a sine and a cosine:

```python
import numpy as np
import pandas as pd

hours = pd.Series([0, 6, 12, 18, 23])
encoded = pd.DataFrame({"hour": hours,
                        "hour_sin": np.sin(2 * np.pi * hours / 24).round(3) + 0.0,     # + 0.0 tidies -0.0
                        "hour_cos": np.cos(2 * np.pi * hours / 24).round(3) + 0.0})
print(encoded)
gap = lambda a, b: np.hypot(*(encoded.loc[a, ["hour_sin", "hour_cos"]] - encoded.loc[b, ["hour_sin", "hour_cos"]]))
print(f"distance from 23:00 to midnight {gap(4, 0):.2f}; from midnight to noon {gap(0, 2):.2f}")
```

Tree models can cope with raw hour numbers (they can split anywhere), but linear models, distance-based models and neural networks do much better with the circular version. Day of year and month work the same way, with 365 and 12 in place of 24.

## Your own transformers

`FunctionTransformer` is for steps that learn nothing. When a step must **learn** from training data (a cap at the 99th percentile, a list of allowed categories), write a small class with `fit` and `transform`, so the pipeline fits it on training folds only:

```python
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

class QuantileCapper(BaseEstimator, TransformerMixin):
    """Cap each column at quantiles learned from the training data."""

    def __init__(self, low=0.01, high=0.99):
        self.low = low
        self.high = high

    def fit(self, X, y=None):
        X = np.asarray(X, dtype=float)
        self.lower_ = np.nanquantile(X, self.low, axis=0)
        self.upper_ = np.nanquantile(X, self.high, axis=0)
        return self

    def transform(self, X):
        return np.clip(np.asarray(X, dtype=float), self.lower_, self.upper_)

subs = pd.read_csv("data/subscriptions.csv")
capper = QuantileCapper(high=0.99).fit(subs[["hours_30d", "logins_30d"]])
print("learned caps:", capper.upper_.round(1))
print("before:", subs[["hours_30d", "logins_30d"]].max().to_dict(), " after:", capper.transform(subs[["hours_30d", "logins_30d"]]).max(axis=0).round(1))
```

The conventions matter: settings go in `__init__` and are stored unchanged (so `GridSearchCV` can set them), anything learned ends in an underscore, and `fit` returns `self`. `TransformerMixin` adds `fit_transform` for free.

## Worked case: a churn model that's ready for production

Put it together for the streaming service: missing indicators, grouped rare partners, plan and contract one-hot encoded, a time-based split. And one more column to check: `retention_offer`, whether the retention team made the subscriber an offer.

```python
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

subs = pd.read_csv("data/subscriptions.csv")
subs["signup_partner"] = subs["signup_partner"].fillna("direct")
train, test = subs[subs["snapshot_date"] < "2024-12-31"], subs[subs["snapshot_date"] == "2024-12-31"]
NUMERIC = ["tenure_months", "profiles", "logins_30d", "hours_30d", "hours_change_pct", "support_contacts_90d",
           "payment_failures_90d", "discount_ends_in_days", "monthly_fee_pence"]

def churn_model(numeric):
    prep = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True)), ("scale", StandardScaler())]), numeric),
        ("cat", OneHotEncoder(handle_unknown="ignore"), ["plan", "contract"]),
        ("partner", OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=20), ["signup_partner"]),
    ])
    return Pipeline([("prep", prep), ("model", LogisticRegression(max_iter=2000))])

for name, numeric in [("honest features", NUMERIC), ("plus retention_offer", NUMERIC + ["retention_offer"])]:
    model = churn_model(numeric).fit(train, train["churned_90d"])
    print(f"{name:>21}: test ROC AUC {roc_auc_score(test['churned_90d'], model.predict_proba(test)[:, 1]):.3f}")
print(pd.crosstab(subs["retention_offer"], subs["churned_90d"], normalize="index").round(2))
```

Adding `retention_offer` makes the model look far better. But offers are made when a subscriber *asks to cancel*, inside the 90 days you're predicting: the column is a consequence of the outcome. In production, at the snapshot date, it's almost always 0, and the model would quietly lose all that apparent skill. That's the same pattern as the arrears letters in [Explaining models](/learn/machine-learning/explaining-models): one feature that's too good to be true, recorded after the moment of prediction. The honest model, around 0.76, is the one to ship.

## Practice

:::exercise pipe-build Build a preprocessing pipeline
Write `build_model(numeric, categorical)` returning a `Pipeline` with:

1. a step named `"prep"`: a `ColumnTransformer` that imputes numeric columns with the **median** then standardises them, and one-hot encodes categorical columns with `handle_unknown="ignore"`
2. a step named `"model"`: `LogisticRegression(max_iter=1000)`

@@starter
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

def build_model(numeric, categorical):
    return Pipeline([("model", LogisticRegression(max_iter=1000))])

@@solution
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

def build_model(numeric, categorical):
    prep = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), numeric),
        ("cat", OneHotEncoder(handle_unknown="ignore"), categorical),
    ])
    return Pipeline([("prep", prep), ("model", LogisticRegression(max_iter=1000))])

@@tests
import numpy as np
import pandas as pd

def data():
    rng = np.random.default_rng(0)
    n = 400
    df = pd.DataFrame({
        "x1": rng.normal(size=n),
        "x2": rng.normal(10, 5, size=n),
        "colour": rng.choice(["red", "green", "blue"], size=n),
    })
    y = ((df["x1"] + (df["colour"] == "red") * 1.5 + rng.normal(0, 0.5, n)) > 0.5).astype(int)
    df.loc[rng.random(n) < 0.1, "x2"] = np.nan
    return df, y

def test_steps():
    """Has prep and model steps"""
    model = build_model(["x1", "x2"], ["colour"])
    assert list(model.named_steps) == ["prep", "model"]

def test_handles_missing_and_categories():
    """Fits with missing values and predicts unseen categories"""
    df, y = data()
    model = build_model(["x1", "x2"], ["colour"]).fit(df.iloc[:300], y.iloc[:300])
    assert model.score(df.iloc[300:], y.iloc[300:]) > 0.75
    new = pd.DataFrame({"x1": [0.0], "x2": [np.nan], "colour": ["purple"]})
    assert model.predict_proba(new).shape == (1, 2)
:::

:::exercise pipe-leak Spot the leak
The function `leaky_score` standardises and selects the 5 features most correlated with the target **before** cross-validating, a classic leak. On pure noise it reports impressive accuracy.

Write `honest_score(X, y)` that does the same steps **inside** a pipeline (`StandardScaler()`, `SelectKBest(f_classif, k=5)`, `LogisticRegression(max_iter=1000)`) and returns the mean 5-fold CV accuracy, rounded to 3 decimals.

@@starter
import numpy as np
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

def leaky_score(X, y):
    X_scaled = StandardScaler().fit_transform(X)
    X_selected = SelectKBest(f_classif, k=5).fit_transform(X_scaled, y)
    return round(cross_val_score(LogisticRegression(max_iter=1000), X_selected, y, cv=5).mean(), 3)

def honest_score(X, y):
    return leaky_score(X, y)

rng = np.random.default_rng(0)
X_noise = rng.normal(size=(50, 5000))
y_noise = rng.integers(0, 2, size=50)
print("leaky:", leaky_score(X_noise, y_noise))
print("honest:", honest_score(X_noise, y_noise))

@@solution
import numpy as np
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

def leaky_score(X, y):
    X_scaled = StandardScaler().fit_transform(X)
    X_selected = SelectKBest(f_classif, k=5).fit_transform(X_scaled, y)
    return round(cross_val_score(LogisticRegression(max_iter=1000), X_selected, y, cv=5).mean(), 3)

def honest_score(X, y):
    pipe = make_pipeline(StandardScaler(), SelectKBest(f_classif, k=5), LogisticRegression(max_iter=1000))
    return round(cross_val_score(pipe, X, y, cv=5).mean(), 3)

rng = np.random.default_rng(0)
X_noise = rng.normal(size=(50, 5000))
y_noise = rng.integers(0, 2, size=50)
print("leaky:", leaky_score(X_noise, y_noise))
print("honest:", honest_score(X_noise, y_noise))

@@tests
import numpy as np

def test_noise_is_honest():
    """On pure noise, the honest score is near chance and well below the leaky one"""
    rng = np.random.default_rng(0)
    X = rng.normal(size=(50, 5000))
    y = rng.integers(0, 2, size=50)
    honest = honest_score(X, y)
    assert honest < 0.7, honest
    assert leaky_score(X, y) - honest > 0.2

def test_uses_pipeline():
    """Puts the steps in a pipeline"""
    assert "make_pipeline" in source.split("def honest_score")[1] or "Pipeline(" in source.split("def honest_score")[1]
:::

:::exercise pipe-cyclical Encode a cycle
Write `cyclical(values, period)` that returns a DataFrame with two columns, `sin` and `cos`: $\sin(2\pi v / \text{period})$ and $\cos(2\pi v / \text{period})$ for each value.

Then write `circular_distance(a, b, period)`: the straight-line distance between the encoded points for `a` and `b` (use `np.hypot` on the differences).

@@starter
import numpy as np
import pandas as pd

def cyclical(values, period):
    return pd.DataFrame()

def circular_distance(a, b, period):
    return 0.0

@@solution
import numpy as np
import pandas as pd

def cyclical(values, period):
    v = np.asarray(values, dtype=float)
    return pd.DataFrame({"sin": np.sin(2 * np.pi * v / period), "cos": np.cos(2 * np.pi * v / period)})

def circular_distance(a, b, period):
    pa, pb = cyclical([a], period).iloc[0], cyclical([b], period).iloc[0]
    return float(np.hypot(pa["sin"] - pb["sin"], pa["cos"] - pb["cos"]))

@@tests
import numpy as np

def test_columns():
    """Returns sin and cos columns"""
    out = cyclical([0, 6, 12], 24)
    assert list(out.columns) == ["sin", "cos"] and len(out) == 3
    assert np.allclose(out["sin"], [0, 1, 0], atol=1e-9) and np.allclose(out["cos"], [1, 0, -1], atol=1e-9)

def test_wraps_around():
    """23:00 is as close to midnight as 01:00 is"""
    assert np.isclose(circular_distance(23, 0, 24), circular_distance(1, 0, 24))
    assert circular_distance(23, 0, 24) < circular_distance(12, 0, 24)

def test_months():
    """December and January are neighbours"""
    assert np.isclose(circular_distance(12, 1, 12), circular_distance(1, 2, 12))
:::

:::exercise pipe-transformer A transformer that learns
Write a scikit-learn transformer `RareCategoryGrouper(min_count=10)`:

- `fit(X, y=None)`: `X` is a pandas Series of category labels. Store the set of categories seen **at least** `min_count` times in an attribute `keep_`, and return `self`.
- `transform(X)`: return a Series where every value not in `keep_` (including categories never seen in training) is replaced by `"other"`.

Inherit from `BaseEstimator` and `TransformerMixin`, and store `min_count` unchanged in `__init__`.

@@starter
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

class RareCategoryGrouper(BaseEstimator, TransformerMixin):
    def __init__(self, min_count=10):
        self.min_count = min_count

    def fit(self, X, y=None):
        return self

    def transform(self, X):
        return X

@@solution
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

class RareCategoryGrouper(BaseEstimator, TransformerMixin):
    def __init__(self, min_count=10):
        self.min_count = min_count

    def fit(self, X, y=None):
        counts = pd.Series(X).value_counts()
        self.keep_ = set(counts[counts >= self.min_count].index)
        return self

    def transform(self, X):
        X = pd.Series(X)
        return X.where(X.isin(self.keep_), "other")

@@tests
import pandas as pd
from sklearn.base import clone

def test_groups_rare():
    """Rare and unseen categories become 'other'"""
    train = pd.Series(["a"] * 5 + ["b"] * 2 + ["c"] * 5)
    g = RareCategoryGrouper(min_count=3).fit(train)
    assert g.keep_ == {"a", "c"}
    assert g.transform(pd.Series(["a", "b", "c", "zzz"])).tolist() == ["a", "other", "c", "other"]

def test_learns_only_from_fit():
    """What's kept depends on the training data, not the data being transformed"""
    g = RareCategoryGrouper(min_count=2).fit(pd.Series(["x", "x", "y"]))
    assert g.transform(pd.Series(["y", "y", "y"])).tolist() == ["other"] * 3

def test_sklearn_conventions():
    """Works with clone and get_params, and fit returns self"""
    g = RareCategoryGrouper(min_count=7)
    assert g.get_params() == {"min_count": 7} and clone(g).min_count == 7
    assert g.fit(pd.Series(["a"])) is g
:::

:::quiz pipe-quiz Quick check
? Why fit preprocessing steps inside a pipeline during cross-validation?
- [x] So each fold's preprocessing learns only from that fold's training data, preventing leakage
- [ ] It's faster
- [ ] Pipelines give higher scores
> Honest scores, not higher ones.

? What does `OneHotEncoder(handle_unknown="ignore")` do with a category it never saw in training?
- [x] Encodes it as all zeros instead of raising an error
- [ ] Raises an error
- [ ] Adds a new column
> Important when new categories appear in production.

? Which feature can't leak, even if computed before splitting?
- [x] The log of each house's own size
- [ ] Each neighbourhood's average price
- [ ] Each team's average goals over the whole season
> Row-wise transformations don't use other rows; group statistics do.

? Selecting the "best" features using all the data, then cross-validating, tends to:
- [x] Overestimate performance, sometimes dramatically
- [ ] Underestimate performance
- [ ] Make no difference
> The exercise above shows it on pure noise.
? A feature `retention_offer` lifts a churn model's AUC from 0.76 to 0.87. What do you check first?
- [x] When it's recorded: offers made after a customer asks to cancel are a consequence of the outcome, so the feature leaks
- [ ] Nothing: higher AUC is better
- [ ] Whether it needs scaling
> Ask of every feature whether you'd know it at the moment of prediction.

? Why does `TargetEncoder` use cross-fitting on the training data?
- [x] So each row's encoding doesn't include its own label, which would make even random categories look predictive
- [ ] To make it faster
- [ ] Because target encoding only works on test data
> Naive group means leak the label, especially for small categories.
:::
