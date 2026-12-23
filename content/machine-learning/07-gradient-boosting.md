---
title: Gradient boosting
summary: Build boosting from scratch to see how it works, then use scikit-learn's fast HistGradientBoosting with early stopping, and meet XGBoost and LightGBM.
minutes: 50
kind: lesson
---

On tabular data (the rows-and-columns data of most businesses) **gradient-boosted trees** win more Kaggle competitions and power more production systems than any other model family. Where a random forest averages many *independent* deep trees, boosting builds many *small* trees **in sequence**, each one correcting the mistakes of the ones before.

## Boosting from scratch

For regression, each new tree is fitted to the **residuals** (the remaining errors) of the current ensemble, and added with a small weight called the **learning rate**:

```python
import matplotlib.pyplot as plt
import numpy as np
from sklearn.tree import DecisionTreeRegressor

rng = np.random.default_rng(0)
x = np.sort(rng.uniform(0, 6, 200)).reshape(-1, 1)
y = np.sin(x[:, 0]) + 0.3 * x[:, 0] + rng.normal(0, 0.2, 200)

learning_rate = 0.3
prediction = np.full_like(y, y.mean())          # start from the mean
trees = []
fig, ax = plt.subplots(figsize=(7, 3.5))
ax.scatter(x, y, s=8, color="grey")
for step in range(1, 51):
    residuals = y - prediction
    tree = DecisionTreeRegressor(max_depth=2).fit(x, residuals)    # a small "weak learner"
    prediction += learning_rate * tree.predict(x)
    trees.append(tree)
    if step in (1, 5, 50):
        ax.plot(x, prediction, label=f"after {step} trees")
        print(f"{step:>2} trees: training RMSE {np.sqrt(np.mean((y - prediction) ** 2)):.3f}")
ax.legend()
ax.set_title("Each tree fixes some of the remaining error")
fig.tight_layout()
plt.show()
```

That's gradient boosting for squared error. ("Gradient" because the residuals are the negative gradient of the squared-error loss, so each tree takes a gradient descent step in "function space". Other losses, like log loss for classification, use their own gradients.) A smaller learning rate needs more trees but usually generalises better.

## Boosting for classification

For classification the model works in **log-odds**, just like logistic regression: it starts from the log-odds of the base rate, each tree adds a correction, and the sigmoid turns the total into a probability. With log loss, the negative gradient for each row is simply $y - p$: the outcome minus the current predicted probability. So each new tree is fitted to those "probability residuals". Here it is on the loan applications from the classification lesson:

```python
import numpy as np
import pandas as pd
from sklearn.metrics import log_loss
from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeRegressor

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "annual_income_gbp", "loan_amount_gbp",
            "term_months", "open_credit_lines", "age", "monthly_debt_gbp"]
X_train, X_test, y_train, y_test = train_test_split(loans[FEATURES], loans["defaulted"], test_size=0.3,
                                                    random_state=0, stratify=loans["defaulted"])
X, y, X_new = X_train.to_numpy(), y_train.to_numpy(), X_test.to_numpy()

def sigmoid(z):
    return 1 / (1 + np.exp(-z))

learning_rate = 0.1
score = np.full(len(y), np.log(y.mean() / (1 - y.mean())))       # start at the base rate, in log-odds
score_new = np.full(len(X_new), score[0])
print(f"base rate only: test log loss {log_loss(y_test, sigmoid(score_new)):.4f}")
for step in range(1, 101):
    tree = DecisionTreeRegressor(max_depth=3, random_state=0).fit(X, y - sigmoid(score))     # fit the gradient
    score += learning_rate * tree.predict(X)
    score_new += learning_rate * tree.predict(X_new)
    if step in (1, 10, 50, 100):
        print(f"{step:>3} trees: train log loss {log_loss(y, sigmoid(score)):.4f}, test log loss {log_loss(y_test, sigmoid(score_new)):.4f}")
```

Test log loss falls steadily from the base rate's. Real libraries improve on this sketch in one important way: instead of using each tree's raw leaf values, they set every leaf to the best step for the loss (a Newton step, using the second derivative too), which converges in far fewer trees. That's what "gradient boosting" means in XGBoost, LightGBM and scikit-learn.

## HistGradientBoosting in scikit-learn

scikit-learn's `HistGradientBoostingClassifier` and `HistGradientBoostingRegressor` are fast, handle missing values natively, and support **early stopping**: they hold out part of the training data and stop adding trees when the validation score stops improving.

```python
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import KFold, cross_val_score

houses = pd.read_csv("data/houses.csv")
X = pd.concat([houses.drop(columns=["price", "neighbourhood"]), pd.get_dummies(houses["neighbourhood"], dtype=int)], axis=1)
y = houses["price"]
cv = KFold(5, shuffle=True, random_state=0)

models = {
    "linear regression": LinearRegression(),
    "random forest": RandomForestRegressor(n_estimators=300, min_samples_leaf=2, random_state=0),
    "gradient boosting": HistGradientBoostingRegressor(learning_rate=0.05, max_iter=500, early_stopping=True, random_state=0),
}
for name, model in models.items():
    mae = -cross_val_score(model, X, y, cv=cv, scoring="neg_mean_absolute_error").mean()
    print(f"{name:>18}: CV MAE £{mae:,.0f}")
```

On this small, nearly linear dataset the linear model holds its own, which is a useful reminder: always compare against simple baselines. Boosting shines with larger datasets, many features, interactions and messy non-linear relationships.

## The key hyperparameters

| Hyperparameter | What it does | Typical values |
| --- | --- | --- |
| `learning_rate` | weight of each tree | 0.02 to 0.2 |
| `max_iter` | maximum number of trees | 100 to 2000 (with early stopping) |
| `max_leaf_nodes` / `max_depth` | size of each tree | 15 to 63 leaves |
| `min_samples_leaf` | minimum examples per leaf | 20 or more for noisy data |
| `l2_regularization` | penalty on leaf values | 0 to 10 |

Lower learning rate with more trees and early stopping is the reliable recipe. Here's early stopping in action on a classification problem:

```python
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import log_loss, roc_auc_score
from sklearn.model_selection import train_test_split

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "annual_income_gbp", "loan_amount_gbp",
            "term_months", "open_credit_lines", "age", "monthly_debt_gbp"]
X_train, X_test, y_train, y_test = train_test_split(loans[FEATURES], loans["defaulted"], test_size=0.3,
                                                    random_state=0, stratify=loans["defaulted"])

model = HistGradientBoostingClassifier(learning_rate=0.05, max_iter=1000, early_stopping=True,
                                       validation_fraction=0.2, n_iter_no_change=20, random_state=0)
model.fit(X_train, y_train)
p = model.predict_proba(X_test)[:, 1]
print(f"stopped after {model.n_iter_} trees (of a maximum of 1000)")
print(f"test log loss {log_loss(y_test, p):.4f}, ROC AUC {roc_auc_score(y_test, p):.3f}")
```

## Monotonic constraints

Domain knowledge often says which way a feature should push. More missed payments should never make a borrower look *safer*; a longer credit history should never make them look riskier. A flexible model fitted to noisy data can learn small wiggles that break these rules, and a regulator, or a customer comparing two decisions, will notice. **Monotonic constraints** forbid it: `1` means the prediction may only rise with the feature, `-1` only fall.

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import log_loss, roc_auc_score
from sklearn.model_selection import train_test_split

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "annual_income_gbp", "loan_amount_gbp",
            "term_months", "open_credit_lines", "age", "monthly_debt_gbp"]
X_train, X_test, y_train, y_test = train_test_split(loans[FEATURES], loans["defaulted"], test_size=0.3,
                                                    random_state=0, stratify=loans["defaulted"])
settings = dict(learning_rate=0.05, max_iter=1000, early_stopping=True, validation_fraction=0.2, n_iter_no_change=20, random_state=0)
free = HistGradientBoostingClassifier(**settings).fit(X_train, y_train)
constrained = HistGradientBoostingClassifier(**settings, monotonic_cst={"dti": 1, "missed_payments_2y": 1, "credit_history_years": -1})
constrained.fit(X_train, y_train)

grid = np.round(np.linspace(0, 0.8, 9), 2)
sample = X_test.sample(300, random_state=0)
for name, model in [("free", free), ("constrained", constrained)]:
    curve = []
    for value in grid:                                  # average P(default) as DTI varies, everything else as it was
        curve.append(model.predict_proba(sample.assign(dti=value))[:, 1].mean())
    p = model.predict_proba(X_test)[:, 1]
    print(f"{name:>11}: test log loss {log_loss(y_test, p):.4f}, AUC {roc_auc_score(y_test, p):.3f}")
    print(f"             P(default) as DTI goes {grid[0]} to {grid[-1]}: {np.round(curve, 3).tolist()}")
```

The free model's curve has dips where noise made a higher DTI look slightly safer; the constrained one only rises. Here the constraints even improve the test scores a little, by stopping the model chasing noise; they usually cost little at worst. That's the averaged partial dependence you'll meet properly in [Explaining models](/learn/machine-learning/explaining-models).

## Predicting a quantile

Boosting can optimise other losses too. With `loss="quantile"` it learns a percentile instead of the mean, using the pinball loss from [Linear regression in practice](/learn/machine-learning/linear-regression). Here it predicts the delivery time the shop will meet nine times out of ten, which can depend on the carrier, service and distance in non-linear ways:

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_pinball_loss
from sklearn.model_selection import train_test_split

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "delivered_at"]).dropna(subset=["delivered_at", "distance_km"])
d["hours"] = (d["delivered_at"] - d["dispatched_at"]).dt.total_seconds() / 3600
d = d[d["hours"] > 0]
d["dispatch_hour"] = d["dispatched_at"].dt.hour
d["dispatch_weekday"] = d["dispatched_at"].dt.dayofweek
X = d[["distance_km", "dispatch_hour", "dispatch_weekday", "service", "carrier", "depot"]].astype(
    {"service": "category", "carrier": "category", "depot": "category"})
X_train, X_test, y_train, y_test = train_test_split(X, d["hours"], test_size=0.25, random_state=0)

p90 = HistGradientBoostingRegressor(loss="quantile", quantile=0.9, categorical_features="from_dtype",
                                    max_iter=300, learning_rate=0.05, random_state=0).fit(X_train, y_train)
pred = p90.predict(X_test)
print(f"delivered within the predicted time: {np.mean(y_test <= pred):.1%} (target 90%)")
print(f"pinball loss (q=0.9): {mean_pinball_loss(y_test, pred, alpha=0.9):.2f} hours")
```

Coverage on the test data is 87%, a little short of the 90% target. That's typical: a quantile model fitted to training data tends to be slightly too narrow on new data, which is why Phase 6 calibrates intervals with conformal prediction. Unlike the linear quantile model, this one scales to large data and picks up interactions (a late-afternoon dispatch on a Friday).

## Categorical features

HistGradientBoosting can use categorical columns directly, without one-hot encoding. Give the column pandas' `category` dtype:

```python
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import KFold, cross_val_score

houses = pd.read_csv("data/houses.csv")
X = houses.drop(columns=["price"]).astype({"neighbourhood": "category"})
model = HistGradientBoostingRegressor(categorical_features="from_dtype", learning_rate=0.05, max_iter=400, random_state=0)
mae = -cross_val_score(model, X, houses["price"], cv=KFold(5, shuffle=True, random_state=0), scoring="neg_mean_absolute_error").mean()
print(f"native categorical support: CV MAE £{mae:,.0f}")
```

## XGBoost and LightGBM

Two specialised libraries popularised gradient boosting and are still industry standards. Their scikit-learn wrappers work like any other estimator, so everything you've learned carries over, including early stopping on a validation set and monotonic constraints:

```python static
import lightgbm as lgb
from xgboost import XGBClassifier

# X_train, X_valid, y_train, y_valid: a training set and a separate validation set (later in time, if time matters)
xgb = XGBClassifier(n_estimators=2000, learning_rate=0.05, max_depth=4, subsample=0.8, colsample_bytree=0.8,
                    eval_metric="logloss", early_stopping_rounds=50,
                    monotone_constraints={"dti": 1, "missed_payments_2y": 1, "credit_history_years": -1})
xgb.fit(X_train, y_train, eval_set=[(X_valid, y_valid)], verbose=False)
print("XGBoost stopped at tree", xgb.best_iteration)

lgbm = lgb.LGBMClassifier(n_estimators=2000, learning_rate=0.05, num_leaves=31, subsample=0.8, subsample_freq=1,
                          colsample_bytree=0.8, verbose=-1)
lgbm.fit(X_train, y_train, eval_set=[(X_valid, y_valid)], eval_metric="binary_logloss",
         callbacks=[lgb.early_stopping(50, verbose=False)])
print("LightGBM stopped at tree", lgbm.best_iteration_)
proba = lgbm.predict_proba(X_test)[:, 1]
```

Install them locally with `uv add xgboost lightgbm` (on a Mac they also need the OpenMP runtime: `brew install libomp`). Both ship in the browser's Python too, but they're shown here as static code: run them on your own machine. Note the differences from scikit-learn: early stopping watches an `eval_set` you supply, rather than carving one out of the training data, and the number of trees found is in `best_iteration` (XGBoost) or `best_iteration_` (LightGBM). They add GPU training, distributed training and many more options. For most projects, scikit-learn's HistGradientBoosting is just as good and one fewer dependency.

## Practice

:::exercise gb-scratch Boosting by hand
Write `boost(X, y, n_trees, learning_rate, max_depth)` implementing gradient boosting for regression:

- start with every prediction equal to the mean of `y`
- for each tree: fit `DecisionTreeRegressor(max_depth=max_depth, random_state=0)` to the residuals, then add `learning_rate` times its predictions
- return a tuple `(initial_value, trees)` where `trees` is the list of fitted trees

Also write `boost_predict(initial_value, trees, learning_rate, X)` that recreates the prediction for new data.

@@starter
import numpy as np
from sklearn.tree import DecisionTreeRegressor

def boost(X, y, n_trees, learning_rate, max_depth):
    return float(np.mean(y)), []

def boost_predict(initial_value, trees, learning_rate, X):
    return np.full(len(X), initial_value)

@@solution
import numpy as np
from sklearn.tree import DecisionTreeRegressor

def boost(X, y, n_trees, learning_rate, max_depth):
    initial = float(np.mean(y))
    prediction = np.full(len(y), initial)
    trees = []
    for _ in range(n_trees):
        tree = DecisionTreeRegressor(max_depth=max_depth, random_state=0).fit(X, y - prediction)
        prediction += learning_rate * tree.predict(X)
        trees.append(tree)
    return initial, trees

def boost_predict(initial_value, trees, learning_rate, X):
    prediction = np.full(len(X), initial_value)
    for tree in trees:
        prediction += learning_rate * tree.predict(X)
    return prediction

@@tests
import numpy as np

def data():
    rng = np.random.default_rng(0)
    X = rng.uniform(0, 6, (300, 1))
    return X, np.sin(X[:, 0]) + 0.3 * X[:, 0] + rng.normal(0, 0.2, 300)

def test_improves():
    """More trees reduce training error"""
    X, y = data()
    init, few = boost(X, y, 3, 0.3, 2)
    _, many = boost(X, y, 60, 0.3, 2)
    err = lambda trees: np.sqrt(np.mean((y - boost_predict(init, trees, 0.3, X)) ** 2))
    assert len(many) == 60 and err(many) < err(few) < np.std(y)

def test_generalises():
    """Predicts well on new data"""
    X, y = data()
    init, trees = boost(X[:200], y[:200], 100, 0.1, 2)
    test_rmse = np.sqrt(np.mean((y[200:] - boost_predict(init, trees, 0.1, X[200:])) ** 2))
    assert test_rmse < 0.3, test_rmse
:::

:::exercise gb-early Early stopping
Write `fit_with_early_stopping(X_train, y_train, learning_rate, seed)` that fits `HistGradientBoostingClassifier(learning_rate=learning_rate, max_iter=2000, early_stopping=True, validation_fraction=0.2, n_iter_no_change=20, random_state=seed)` and returns a tuple `(model, n_trees_used)`.

Then set `slower_uses_more_trees` to `True` if the model with `learning_rate=0.02` uses more trees than the one with `learning_rate=0.3` on the loan training data below, else `False`.

@@starter
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import train_test_split

def fit_with_early_stopping(X_train, y_train, learning_rate, seed):
    return None, 0

loans = pd.read_csv("data/loans.csv")
FEATURES = ["annual_income_gbp", "monthly_debt_gbp", "loan_amount_gbp", "term_months", "missed_payments_2y", "credit_history_years", "age"]
X_train, X_test, y_train, y_test = train_test_split(loans[FEATURES], loans["defaulted"], test_size=0.3,
                                                    random_state=0, stratify=loans["defaulted"])
slower_uses_more_trees = None

@@solution
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import train_test_split

def fit_with_early_stopping(X_train, y_train, learning_rate, seed):
    model = HistGradientBoostingClassifier(learning_rate=learning_rate, max_iter=2000, early_stopping=True,
                                           validation_fraction=0.2, n_iter_no_change=20, random_state=seed)
    model.fit(X_train, y_train)
    return model, model.n_iter_

loans = pd.read_csv("data/loans.csv")
FEATURES = ["annual_income_gbp", "monthly_debt_gbp", "loan_amount_gbp", "term_months", "missed_payments_2y", "credit_history_years", "age"]
X_train, X_test, y_train, y_test = train_test_split(loans[FEATURES], loans["defaulted"], test_size=0.3,
                                                    random_state=0, stratify=loans["defaulted"])
slower_uses_more_trees = fit_with_early_stopping(X_train, y_train, 0.02, 0)[1] > fit_with_early_stopping(X_train, y_train, 0.3, 0)[1]

@@tests
from sklearn.metrics import roc_auc_score

def test_returns():
    """Returns a fitted model and its tree count"""
    model, n = fit_with_early_stopping(X_train, y_train, 0.1, 0)
    assert n == model.n_iter_ and 1 <= n < 2000
    assert roc_auc_score(y_test, model.predict_proba(X_test)[:, 1]) > 0.68

def test_answer():
    """A smaller learning rate needs more trees"""
    assert slower_uses_more_trees is True
:::

:::exercise gb-logloss-boost Boosting with log loss
Write `boost_classifier(X, y, n_trees, learning_rate)` for 0/1 labels:

- start every row's score at the log-odds of the base rate, `np.log(p / (1 - p))` where `p = y.mean()`
- for each tree: compute probabilities with the sigmoid of the current scores, fit `DecisionTreeRegressor(max_depth=2, random_state=0)` to `y - probabilities`, and add `learning_rate` times its predictions to the scores
- return `(initial_score, trees)`

Also write `predict_proba_boosted(initial_score, trees, learning_rate, X)` returning the probability of class 1 for new rows.

@@starter
import numpy as np
from sklearn.tree import DecisionTreeRegressor

def boost_classifier(X, y, n_trees, learning_rate):
    return 0.0, []

def predict_proba_boosted(initial_score, trees, learning_rate, X):
    return np.full(len(X), 0.5)

@@solution
import numpy as np
from sklearn.tree import DecisionTreeRegressor

def sigmoid(z):
    return 1 / (1 + np.exp(-z))

def boost_classifier(X, y, n_trees, learning_rate):
    y = np.asarray(y, dtype=float)
    p = y.mean()
    initial = float(np.log(p / (1 - p)))
    score = np.full(len(y), initial)
    trees = []
    for _ in range(n_trees):
        tree = DecisionTreeRegressor(max_depth=2, random_state=0).fit(X, y - sigmoid(score))
        score += learning_rate * tree.predict(X)
        trees.append(tree)
    return initial, trees

def predict_proba_boosted(initial_score, trees, learning_rate, X):
    score = np.full(len(X), initial_score)
    for tree in trees:
        score += learning_rate * tree.predict(X)
    return sigmoid(score)

@@tests
import numpy as np
from sklearn.metrics import log_loss

def data():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(1500, 3))
    y = (rng.random(1500) < 1 / (1 + np.exp(-(1.5 * X[:, 0] - X[:, 1] ** 2 + 0.5)))).astype(int)
    return X, y

def test_starts_at_base_rate():
    """With no trees, every probability is the base rate"""
    X, y = data()
    init, trees = boost_classifier(X, y, 0, 0.1)
    assert trees == [] and np.allclose(predict_proba_boosted(init, trees, 0.1, X), y.mean())

def test_improves_out_of_sample():
    """More trees lower log loss on new data, and probabilities stay in (0, 1)"""
    X, y = data()
    init, trees = boost_classifier(X[:1000], y[:1000], 80, 0.2)
    p_few = predict_proba_boosted(init, trees[:5], 0.2, X[1000:])
    p_many = predict_proba_boosted(init, trees, 0.2, X[1000:])
    assert ((p_many > 0) & (p_many < 1)).all()
    assert log_loss(y[1000:], p_many) < log_loss(y[1000:], p_few) < log_loss(y[1000:], np.full(500, y[:1000].mean()))
:::

:::quiz gb-quiz Quick check
? How does boosting differ from a random forest?
- [x] Boosting builds small trees in sequence, each correcting the previous ones; a forest averages independent trees
- [ ] Boosting uses one big tree
- [ ] They're the same algorithm
> Forests reduce variance by averaging; boosting reduces bias step by step.

? In regression boosting with squared error, each new tree is fitted to:
- [x] The residuals of the current ensemble
- [ ] The original target
- [ ] Random noise
> Residuals are the negative gradient of squared error.

? What does early stopping do?
- [x] Stops adding trees when a held-out validation score stops improving
- [ ] Stops training after a fixed time
- [ ] Removes early trees
> It picks the number of trees automatically and prevents overfitting.

? Halving the learning rate usually means you need:
- [x] More trees
- [ ] Fewer trees
- [ ] Deeper trees
> Smaller steps take more of them.
? A credit model predicts slightly lower risk for 3 missed payments than for 2. What's the cleanest fix?
- [x] Add a monotonic constraint so predicted risk can only rise with missed payments
- [ ] Remove the missed payments feature
- [ ] Use more trees
> Constraints encode domain knowledge and stop the model learning noise that breaks it.
:::
