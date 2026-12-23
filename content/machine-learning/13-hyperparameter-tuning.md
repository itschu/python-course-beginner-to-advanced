---
title: Hyperparameter tuning and saving models
summary: Search for good settings with grid, random and successive-halving search (and Optuna), avoid overfitting the search itself, then save and reload trained models with joblib and the safer skops format.
minutes: 45
kind: lesson
---

**Hyperparameters** are the settings you choose before training (tree depth, regularisation strength, learning rate), as opposed to the **parameters** a model learns. Choosing them well can matter a lot, and choosing them by peeking at the test set is one of the most common mistakes in ML.

## GridSearchCV

`GridSearchCV` tries every combination in a grid, scoring each with cross-validation on the training data, then refits the best one on all of the training data:

This lesson tunes churn models for the streaming service from earlier lessons.

```python
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GridSearchCV, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

subs = pd.read_csv("data/subscriptions.csv").sample(4000, random_state=0)      # a sample keeps searches quick
FEATURES = ["tenure_months", "logins_30d", "hours_30d", "support_contacts_90d", "payment_failures_90d", "monthly_fee_pence", "profiles"]
X, y = subs[FEATURES], subs["churned_90d"]
X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.25, random_state=0, stratify=y)

pipe = make_pipeline(StandardScaler(), LogisticRegression(max_iter=5000))
grid = {
    "logisticregression__C": [0.01, 0.1, 1, 10],
    "logisticregression__l1_ratio": [0, 1],
    "logisticregression__solver": ["saga"],
}
search = GridSearchCV(pipe, grid, cv=5, scoring="neg_log_loss")
search.fit(X_train, y_train)

print("best settings:", search.best_params_)
print(f"best CV log loss: {-search.best_score_:.4f}")
print(f"test log loss of the refitted best model: {-search.score(X_test, y_test):.4f}")
```

Parameters inside a pipeline are addressed as `stepname__parameter`. After fitting, `search` behaves like the best model (`search.predict(...)`, `search.best_estimator_`).

The full results are in `cv_results_`, which is worth inspecting: if several settings score about the same, prefer the simplest.

```python
import pandas as pd
from sklearn.model_selection import GridSearchCV
from sklearn.tree import DecisionTreeClassifier

subs = pd.read_csv("data/subscriptions.csv").sample(4000, random_state=0)      # a sample keeps searches quick
FEATURES = ["tenure_months", "logins_30d", "hours_30d", "support_contacts_90d", "payment_failures_90d", "monthly_fee_pence", "profiles"]
X, y = subs[FEATURES], subs["churned_90d"]
search = GridSearchCV(DecisionTreeClassifier(random_state=0),
                      {"max_depth": [2, 3, 4, 6, None], "min_samples_leaf": [1, 20, 100]}, cv=5, scoring="roc_auc").fit(X, y)
results = pd.DataFrame(search.cv_results_)[["param_max_depth", "param_min_samples_leaf", "mean_test_score", "std_test_score"]]
print(results.sort_values("mean_test_score", ascending=False).head(6).round(3).to_string(index=False))
```

## RandomizedSearchCV

Grids explode combinatorially: 5 values each of 4 hyperparameters is 625 combinations times 5 folds. **Random search** samples a fixed number of combinations from distributions instead, and usually finds settings as good as a grid in a fraction of the time:

```python
import pandas as pd
from scipy.stats import loguniform, randint
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import RandomizedSearchCV

subs = pd.read_csv("data/subscriptions.csv").sample(4000, random_state=0)      # a sample keeps searches quick
FEATURES = ["tenure_months", "logins_30d", "hours_30d", "support_contacts_90d", "payment_failures_90d", "monthly_fee_pence", "profiles"]
X, y = subs[FEATURES], subs["churned_90d"]
distributions = {
    "learning_rate": loguniform(0.01, 0.3),
    "max_leaf_nodes": randint(8, 64),
    "min_samples_leaf": randint(5, 100),
    "l2_regularization": loguniform(1e-3, 10),
}
search = RandomizedSearchCV(HistGradientBoostingClassifier(max_iter=50, random_state=0), distributions,
                            n_iter=8, cv=3, scoring="neg_log_loss", random_state=0)
search.fit(X, y)
print({k: round(float(v), 3) if isinstance(v, float) else v for k, v in search.best_params_.items()})
print(f"best CV log loss: {-search.best_score_:.4f}")
```

Use log-uniform distributions for parameters that vary over orders of magnitude, like learning rates and regularisation strengths.

## Spend less on bad settings: successive halving

Most random settings are clearly worse than the best, and you can tell early. **Successive halving** evaluates many candidates on a small budget (a fraction of the rows, or a few trees), keeps the best third, gives them three times the budget, and repeats until a few survivors get the full data. scikit-learn's version is still marked experimental, so it needs an extra import:

```python
import time
import pandas as pd
from scipy.stats import loguniform, randint
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.experimental import enable_halving_search_cv  # noqa: F401  (switches the feature on)
from sklearn.model_selection import HalvingRandomSearchCV, RandomizedSearchCV

subs = pd.read_csv("data/subscriptions.csv").sample(6000, random_state=0)
FEATURES = ["tenure_months", "logins_30d", "hours_30d", "support_contacts_90d", "payment_failures_90d", "monthly_fee_pence", "profiles"]
X, y = subs[FEATURES], subs["churned_90d"]
distributions = {"learning_rate": loguniform(0.01, 0.3), "max_leaf_nodes": randint(8, 64),
                 "min_samples_leaf": randint(5, 100), "l2_regularization": loguniform(1e-3, 10)}
model = HistGradientBoostingClassifier(max_iter=30, random_state=0)

start = time.perf_counter()
full = RandomizedSearchCV(model, distributions, n_iter=9, cv=3, scoring="neg_log_loss", random_state=0).fit(X, y)
full_time = time.perf_counter() - start
start = time.perf_counter()
halving = HalvingRandomSearchCV(model, distributions, n_candidates=9, factor=3, resource="n_samples", min_resources=600,
                                cv=3, scoring="neg_log_loss", random_state=0).fit(X, y)
halving_time = time.perf_counter() - start

print(f"random search:   best CV log loss {-full.best_score_:.4f}, {full_time:.1f} s")
print(f"halving search:  best CV log loss {-halving.best_score_:.4f}, {halving_time:.1f} s")
print("halving rounds: candidates", halving.n_candidates_, "rows used", halving.n_resources_)
```

Halving tries the same candidates, spends much less time on the bad ones, and finds a setting nearly as good. Your timings will differ from anyone else's, so compare the two lines, not the seconds; the saving grows with the number of candidates and the size of the data. The risk: a setting that only shines with lots of data can be dropped early. It works best when small-budget rankings resemble full-budget ones, which is usual for learning rates and regularisation.

### Smarter search: Optuna

Random search ignores what it has learned so far. **Bayesian optimisation** uses the results of earlier trials to choose promising settings next. **Optuna** is the popular library for it in Python: you write an objective function that builds a model from a `trial`'s suggestions and returns a score, and Optuna's default sampler (TPE) decides what to try. It also stops unpromising trials early (**pruning**) and can resume a study from a database. It isn't in the browser; run it locally after `uv add optuna`:

```python static
import optuna
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import cross_val_score

def objective(trial):
    model = HistGradientBoostingClassifier(
        learning_rate=trial.suggest_float("learning_rate", 0.01, 0.3, log=True),
        max_leaf_nodes=trial.suggest_int("max_leaf_nodes", 8, 64),
        min_samples_leaf=trial.suggest_int("min_samples_leaf", 5, 100),
        l2_regularization=trial.suggest_float("l2_regularization", 1e-3, 10, log=True),
        max_iter=200, random_state=0,
    )
    return cross_val_score(model, X, y, cv=3, scoring="neg_log_loss").mean()

study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=0))
study.optimize(objective, n_trials=50)
print(study.best_params, -study.best_value)
```

Bayesian search typically finds good settings in fewer trials than random search when each trial is expensive. With cheap models and a handful of hyperparameters, random search is nearly as good and simpler.

## Don't overfit the search

Tuning is itself a form of learning, so it can overfit too: try enough settings and one will look good on your validation folds by luck. Practical rules:

- Keep a **test set** that the search never sees, and evaluate the final model on it once.
- Prefer **simpler** settings when scores are within noise of each other (look at `std_test_score`).
- Don't tune endlessly. The gains from tuning are usually much smaller than the gains from better features or more data.
- For a fully honest estimate of a tuned model's performance, use **nested cross-validation**: an inner CV loop for tuning inside an outer CV loop for evaluation.

```python
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GridSearchCV, cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

subs = pd.read_csv("data/subscriptions.csv").sample(4000, random_state=0)      # a sample keeps searches quick
FEATURES = ["tenure_months", "logins_30d", "hours_30d", "support_contacts_90d", "payment_failures_90d", "monthly_fee_pence", "profiles"]
X, y = subs[FEATURES], subs["churned_90d"]
inner = GridSearchCV(make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)),
                     {"logisticregression__C": [0.01, 0.1, 1, 10]}, cv=4, scoring="roc_auc")
outer_scores = cross_val_score(inner, X, y, cv=5, scoring="roc_auc")      # tuning happens inside each outer fold
print(f"nested CV ROC AUC: {outer_scores.mean():.3f} ± {outer_scores.std():.3f}")
```

## Saving and loading models

Training can take minutes or hours; predictions should be instant. Save the fitted model (the whole pipeline, preprocessing included) with **joblib**:

```python
import joblib
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

subs = pd.read_csv("data/subscriptions.csv").sample(4000, random_state=0)      # a sample keeps searches quick
FEATURES = ["tenure_months", "logins_30d", "hours_30d", "support_contacts_90d", "payment_failures_90d", "monthly_fee_pence", "profiles"]
X, y = subs[FEATURES], subs["churned_90d"]
model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(X, y)

joblib.dump(model, "churn_model.joblib")
loaded = joblib.load("churn_model.joblib")
print("same predictions:", (loaded.predict_proba(X[:10]) == model.predict_proba(X[:10])).all())
```

Things to know:

- Save the **pipeline**, not just the final estimator, so new data gets exactly the same preprocessing.
- Load models only from sources you trust: joblib/pickle files can run arbitrary code when loaded. When models cross a trust boundary (downloaded from a hub, uploaded by a user, shared between teams), use **skops**, a format built for scikit-learn models that loads without executing code and lists any types it doesn't recognise for you to approve. It isn't in the browser; locally, `uv add skops`:

```python static
import skops.io as sio

sio.dump(model, "churn_model.skops")
unknown = sio.get_untrusted_types(file="churn_model.skops")     # check this list before trusting the file
print(unknown)                                                   # [] for a plain scikit-learn pipeline
loaded = sio.load("churn_model.skops", trusted=unknown)
```
- Record the library versions alongside the model. A model saved with one scikit-learn version may not load in another. Phase 6 covers versioning and experiment tracking, and Phase 8 serves a saved model behind an API.

## Practice

:::exercise tune-grid Tune a random forest
Write `tune_forest(X, y, seed)` that runs `GridSearchCV` on `RandomForestClassifier(n_estimators=50, random_state=seed)` over `max_depth` in `[3, 6, None]` and `min_samples_leaf` in `[1, 10]`, with `cv=4` and `scoring="neg_log_loss"`. Return a tuple `(best_params, best_log_loss)` where the log loss is positive and rounded to 4 decimals.

@@starter
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GridSearchCV

def tune_forest(X, y, seed):
    return ({}, 0.0)

@@solution
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GridSearchCV

def tune_forest(X, y, seed):
    search = GridSearchCV(
        RandomForestClassifier(n_estimators=50, random_state=seed),
        {"max_depth": [3, 6, None], "min_samples_leaf": [1, 10]},
        cv=4, scoring="neg_log_loss",
    )
    search.fit(X, y)
    return (search.best_params_, round(-search.best_score_, 4))

@@tests
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GridSearchCV

def test_reference():
    """Matches a reference search"""
    subs = pd.read_csv("data/subscriptions.csv").head(1500)
    X = subs[["tenure_months", "logins_30d", "hours_30d", "support_contacts_90d", "payment_failures_90d"]]
    y = subs["churned_90d"]
    ref = GridSearchCV(RandomForestClassifier(n_estimators=50, random_state=1), {"max_depth": [3, 6, None], "min_samples_leaf": [1, 10]}, cv=4, scoring="neg_log_loss").fit(X, y)
    params, ll = tune_forest(X, y, 1)
    assert params == ref.best_params_ and ll == round(-ref.best_score_, 4)
    assert 0 < ll < 0.45
:::

:::exercise tune-save Save, load and predict
Write `save_and_reload(model, path)` that saves a fitted model with `joblib.dump`, loads it back, and returns the loaded model. Then write `predict_from_file(path, X)` that loads the model at `path` and returns `predict_proba(X)[:, 1]`.

@@starter
import joblib

def save_and_reload(model, path):
    return model

def predict_from_file(path, X):
    return None

@@solution
import joblib

def save_and_reload(model, path):
    joblib.dump(model, path)
    return joblib.load(path)

def predict_from_file(path, X):
    return joblib.load(path).predict_proba(X)[:, 1]

@@tests
import os
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

def test_round_trip():
    """The reloaded model predicts identically"""
    subs = pd.read_csv("data/subscriptions.csv")
    X = subs[["tenure_months", "logins_30d", "hours_30d", "support_contacts_90d"]].to_numpy()
    y = subs["churned_90d"].to_numpy()
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(X, y)
    loaded = save_and_reload(model, "m.joblib")
    assert loaded is not model and os.path.exists("m.joblib")
    assert np.allclose(loaded.predict_proba(X), model.predict_proba(X))
    assert np.allclose(predict_from_file("m.joblib", X[:5]), model.predict_proba(X[:5])[:, 1])
:::

:::quiz tune-quiz Quick check
? What's the difference between a parameter and a hyperparameter?
- [x] Parameters are learned from data (weights); hyperparameters are set before training (depth, C)
- [ ] There's no difference
- [ ] Hyperparameters are learned by the model
> GridSearchCV searches over hyperparameters.

? How do you refer to `C` of a step called `logisticregression` in a pipeline grid?
- [x] `logisticregression__C`
- [ ] `C`
- [ ] `logisticregression.C`
> Two underscores separate the step name from the parameter.

? Why is random search often preferred over grid search?
- [x] It explores many hyperparameters efficiently with a fixed budget
- [ ] It always finds the exact best setting
- [ ] It doesn't use cross-validation
> Most hyperparameters matter little; random search spends its budget more wisely.

? What should you save to deploy a model?
- [x] The whole fitted pipeline, including preprocessing
- [ ] Only the final estimator
- [ ] Only the training data
> New data must go through exactly the same preprocessing.
? A colleague sends you a `.joblib` model file from an unknown source. What's the risk?
- [x] Loading it can run arbitrary code, so only load pickles you trust; formats like skops avoid this
- [ ] None: joblib files only contain numbers
- [ ] It might use a different random seed
> Pickle-based formats execute code on load.

? Successive halving drops a setting after a round on 600 rows. When might that be a mistake?
- [x] When the setting only does well with more data, such as a very flexible model with weak regularisation
- [ ] Never: small-sample results always match full-data results
- [ ] When the learning rate is small
> Halving assumes cheap rankings resemble expensive ones.
:::
