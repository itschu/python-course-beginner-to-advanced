---
title: "Checkpoint: Machine Learning"
summary: Pipelines, evaluation, imbalance and costs, clustering, anomalies, explanations, recommenders and honest validation, in one test.
minutes: 120
kind: checkpoint
---

**Passing standard:** all five exercises pass and you score at least 14/19 on the quiz.

:::quiz phase5-final Phase 5 quiz
? You're predicting whether a customer will cancel next month. That's:
- [x] Binary classification
- [ ] Regression
- [ ] Clustering
> Two possible labels.

? Training accuracy 99%, test accuracy 71%. The most likely problem?
- [x] Overfitting
- [ ] Underfitting
- [ ] The test set is too large
> Reduce complexity, regularise, or get more data.

? Which split is right for predicting next season's matches?
- [ ] A random 80/20 split of all matches
- [x] Train on earlier seasons, test on the later season
> Random splits let the model learn from the future.

? Which metric should you use to compare two betting models' probabilities?
- [ ] Accuracy
- [x] Log loss (or Brier score)
- [ ] R²
> Proper scoring rules judge probabilities.

? What's wrong with scaling the full dataset before cross-validation?
- [x] The scaler learns from the validation folds, leaking information
- [ ] Nothing
- [ ] Scaling must come after the model
> Put preprocessing in a pipeline.

? In `GridSearchCV`, how is the "best" model chosen?
- [x] By the mean cross-validated score on the training data
- [ ] By the test score
- [ ] At random
> The test set should never be used for choices.

? A random forest beats logistic regression on training data but loses on test data. Which do you deploy?
- [x] Logistic regression
- [ ] The random forest
> Test performance is what matters.

? Which models need feature scaling?
- [x] Logistic regression with regularisation
- [x] k-nearest neighbours
- [ ] Decision trees
- [ ] Random forests
> Trees split on thresholds, so scale doesn't matter to them.

? What does `OneHotEncoder` do?
- [x] Turns each category into its own 0/1 column
- [ ] Converts numbers into categories
- [ ] Removes rare categories
> It avoids inventing an order between categories.

? Why might gradient boosting lose to logistic regression on 700 rows?
- [x] Flexible models need more data and overfit small, noisy datasets
- [ ] Boosting can't do classification
- [ ] Logistic regression is always better
> Simple models often win on small data.

? Permutation importance measures:
- [x] How much a validation score drops when one feature's values are shuffled
- [ ] How often a feature is used in splits
- [ ] The correlation of a feature with the target
> It reflects what the model actually relies on.

? A model's 70% predictions come true 55% of the time. It is:
- [x] Overconfident (poorly calibrated)
- [ ] Underconfident
- [ ] Perfectly calibrated
> Its probabilities are too extreme.
? 0.8% of insurance claims are fraudulent. Which pair of numbers best describes a fraud model?
- [x] Average precision (against a baseline of 0.008) and precision at the number of claims investigators can review
- [ ] Accuracy and ROC AUC
- [ ] R² and RMSE
> With rare positives, precision-based measures show what the investigators will experience.

? A model trained with undersampled negatives (10% kept) predicts P(fraud) = 0.3 for a claim. Roughly what's the real probability?
- [x] About 0.04
- [ ] 0.3
- [ ] 0.03 exactly, by dividing by 10
> Correct the odds: 0.1 × 0.3 / (0.1 × 0.3 − 0.3 + 1) ≈ 0.041.

? Clustering customers gives five tidy segments, but rerunning on bootstrap samples gives an adjusted Rand index of 0.35. What do you report?
- [x] The segments are unstable: the data probably doesn't separate into these five groups, so don't build campaigns on them yet
- [ ] Five segments, since k-means always finds the true clusters
- [ ] Nothing: ARI only matters for supervised models
> Stability is the first test of whether clusters are real.

? An anomaly detector on daily order volumes alerts every Black Friday. What's the best fix?
- [x] Score against an expected value that includes the calendar (same period last year, or a seasonal model), not just the last few weeks
- [ ] Raise the threshold until it stops alerting
- [ ] Delete November from the data
> Predictable peaks are contextual; put the context in the baseline.

? A permutation importance table ranks `income` near zero, although income clearly matters to default. The likeliest reason?
- [x] A correlated feature (such as a debt-to-income ratio) carries the same information, so shuffling income alone barely hurts
- [ ] Income really doesn't matter
- [ ] Permutation importance can't handle money
> Correlated features hide each other; test them together.

? A home-page recommender is evaluated on a random split of purchases and beats popularity. What's the problem?
- [x] Random splits let it learn from later purchases; evaluate on a time split, with popularity on the same split as the baseline
- [ ] Nothing, as long as NDCG is high
- [ ] Popularity should never be a baseline
> Recommenders predict what happens next.

? Your Shapley-based reason code says "the amount requested is large" for a £1,000 loan. What went wrong?
- [x] The feature pushed risk up, but the message describes the wrong direction for this applicant's value; check the value, not just the sign
- [ ] Shapley values are always wrong for small loans
- [ ] Nothing: the model knows best
> Reason codes must be true statements about the applicant.
:::

:::exercise cp5-pipeline A complete pipeline
The house data has a numeric column with missing values. Write `house_pipeline()` returning an **unfitted** pipeline that:

1. imputes and standardises the numeric columns `size_sqm`, `bedrooms`, `bathrooms`, `age_years`, `distance_km`, `has_garden` (median imputation),
2. one-hot encodes `neighbourhood` (unknown categories ignored),
3. fits `Ridge(alpha=1.0)` to the **log** of the price.

For step 3, wrap the Ridge in `TransformedTargetRegressor(regressor=Ridge(alpha=1.0), func=np.log, inverse_func=np.exp)` so `predict` returns prices in pounds.

@@starter
import numpy as np
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

NUMERIC = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]

def house_pipeline():
    return Pipeline([("model", Ridge())])

@@solution
import numpy as np
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

NUMERIC = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]

def house_pipeline():
    prep = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), NUMERIC),
        ("cat", OneHotEncoder(handle_unknown="ignore"), ["neighbourhood"]),
    ])
    model = TransformedTargetRegressor(regressor=Ridge(alpha=1.0), func=np.log, inverse_func=np.exp)
    return Pipeline([("prep", prep), ("model", model)])

@@tests
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split

def test_fits_with_missing():
    """Handles missing values and predicts prices in pounds"""
    h = pd.read_csv("data/houses.csv")
    h.loc[h.sample(frac=0.1, random_state=0).index, "age_years"] = np.nan
    X, y = h.drop(columns=["price"]), h["price"]
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.25, random_state=0)
    model = house_pipeline().fit(Xtr, ytr)
    pred = model.predict(Xte)
    assert pred.min() > 10_000, "predictions should be in pounds (use inverse_func=np.exp)"
    assert mean_absolute_error(yte, pred) < 30_000

def test_unseen_category():
    """Copes with a new neighbourhood"""
    h = pd.read_csv("data/houses.csv")
    model = house_pipeline().fit(h.drop(columns=["price"]), h["price"])
    row = h.drop(columns=["price"]).iloc[[0]].copy()
    row["neighbourhood"] = "Brand New Estate"
    assert model.predict(row).shape == (1,)
:::

:::exercise cp5-select Model selection, honestly
Write `select_and_test(X, y, seed)`:

1. split into 75% train and 25% test (`random_state=seed`, `stratify=y`)
2. using 5-fold CV on the **training data only** (`cross_val_score`, scoring `"neg_log_loss"`), compare: `make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))` and `RandomForestClassifier(n_estimators=200, min_samples_leaf=5, random_state=seed)`
3. refit the better one on all the training data and compute its test log loss

The tests use loan applications, where defaults are rare, so log loss (not accuracy) is the right yardstick.

Return `(best_name, test_log_loss)` with `best_name` being `"logistic"` or `"forest"` and the loss rounded to 4 decimals.

@@starter
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.model_selection import cross_val_score, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

def select_and_test(X, y, seed):
    return ("logistic", 0.0)

@@solution
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.model_selection import cross_val_score, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

def select_and_test(X, y, seed):
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.25, random_state=seed, stratify=y)
    candidates = {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000)),
        "forest": RandomForestClassifier(n_estimators=200, min_samples_leaf=5, random_state=seed),
    }
    cv_loss = {name: -cross_val_score(m, X_train, y_train, cv=5, scoring="neg_log_loss").mean() for name, m in candidates.items()}
    best = min(cv_loss, key=cv_loss.get)
    model = candidates[best].fit(X_train, y_train)
    return (best, round(log_loss(y_test, model.predict_proba(X_test)), 4))

@@tests
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.model_selection import cross_val_score, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

def reference(X, y, seed):
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.25, random_state=seed, stratify=y)
    c = {"logistic": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000)),
         "forest": RandomForestClassifier(n_estimators=200, min_samples_leaf=5, random_state=seed)}
    s = {k: -cross_val_score(m, Xtr, ytr, cv=5, scoring="neg_log_loss").mean() for k, m in c.items()}
    b = min(s, key=s.get)
    return (b, round(log_loss(yte, c[b].fit(Xtr, ytr).predict_proba(Xte)), 4))

def test_reference():
    """Chooses by CV on training data and reports the test loss"""
    loans = pd.read_csv("data/loans.csv").head(3000)
    X = loans[["missed_payments_2y", "credit_history_years", "monthly_debt_gbp", "loan_amount_gbp", "term_months", "age"]]
    y = loans["defaulted"]
    assert select_and_test(X, y, 0) == reference(X, y, 0)
:::

:::exercise cp5-text Classify text with a baseline
Write `text_vs_baseline(texts, labels, seed)`: split 75/25 (`random_state=seed`, `stratify=labels`), then return a dictionary of test accuracies, rounded to 3 decimals:

- `"baseline"`: `DummyClassifier(strategy="most_frequent")`
- `"tfidf_logistic"`: `TfidfVectorizer(ngram_range=(1, 2))` followed by `LogisticRegression(max_iter=1000)`

@@starter
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline

def text_vs_baseline(texts, labels, seed):
    return {}

@@solution
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline

def text_vs_baseline(texts, labels, seed):
    X_train, X_test, y_train, y_test = train_test_split(texts, labels, test_size=0.25, random_state=seed, stratify=labels)
    baseline = DummyClassifier(strategy="most_frequent").fit(X_train, y_train)
    model = make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), LogisticRegression(max_iter=1000)).fit(X_train, y_train)
    return {"baseline": round(baseline.score(X_test, y_test), 3), "tfidf_logistic": round(model.score(X_test, y_test), 3)}

@@tests
import pandas as pd

def test_tickets():
    """Beats the baseline by a wide margin on support tickets"""
    t = pd.read_csv("data/tickets.csv")
    out = text_vs_baseline(t["text"], t["category"], 2)
    assert 0.2 <= out["baseline"] <= 0.3, out
    assert out["tfidf_logistic"] > 0.85, out
:::

:::exercise cp5-capacity Fraud checks within capacity
A fraud team can check `k` payments a day. `df` has columns `day`, `p` (a calibrated probability of fraud), `amount` (pounds) and `is_fraud`.

Write `daily_queue(df, k, by_value)` that picks, for each day, the `k` payments with the highest `p` (or, if `by_value` is true, the highest `p * amount`), and returns a dict with:

- `"precision"`: the share of picked payments that are fraud
- `"recall"`: the share of all frauds that were picked
- `"value_caught"`: the total `amount` of picked frauds divided by the total `amount` of all frauds

Round each to 3 decimals.

@@starter
import pandas as pd

def daily_queue(df, k, by_value):
    return {"precision": 0.0, "recall": 0.0, "value_caught": 0.0}

@@solution
import pandas as pd

def daily_queue(df, k, by_value):
    data = df.assign(priority=df["p"] * df["amount"] if by_value else df["p"])
    picked = data.sort_values("priority", ascending=False, kind="stable").groupby("day").head(k)
    frauds = data[data["is_fraud"] == 1]
    caught = picked[picked["is_fraud"] == 1]
    return {
        "precision": round(float(picked["is_fraud"].mean()), 3),
        "recall": round(len(caught) / len(frauds), 3),
        "value_caught": round(float(caught["amount"].sum() / frauds["amount"].sum()), 3),
    }

@@tests
import pandas as pd

def data():
    return pd.DataFrame({
        "day": [1, 1, 1, 2, 2, 2],
        "p": [0.9, 0.5, 0.1, 0.6, 0.4, 0.2],
        "amount": [10.0, 500.0, 20.0, 30.0, 900.0, 5.0],
        "is_fraud": [1, 0, 0, 0, 1, 1],
    })

def test_by_probability():
    """Top 1 a day by probability: picks 0.9 (fraud) and 0.6 (not)"""
    assert daily_queue(data(), 1, False) == {"precision": 0.5, "recall": round(1 / 3, 3), "value_caught": round(10 / 915, 3)}

def test_by_value():
    """By p x amount the £900 fraud on day 2 is picked instead"""
    out = daily_queue(data(), 1, True)
    assert out["precision"] == 0.5 and out["value_caught"] == round(900 / 915, 3)

def test_capacity_per_day():
    """k applies to each day separately"""
    assert daily_queue(data(), 3, False)["recall"] == 1.0
:::

:::exercise cp5-recall-at-k Recall at k for recommendations
Write `mean_recall_at_k(recommendations, purchases, k)`:

- `recommendations` maps each customer id to a ranked list of product ids
- `purchases` maps customer ids to the **set** of products they actually bought later
- for every customer in `purchases` with at least one purchase, recall at k is the share of their purchases found in the first `k` recommendations (a customer missing from `recommendations` scores 0)
- return the mean over those customers, as a float (0.0 if there are none)

@@starter
def mean_recall_at_k(recommendations, purchases, k):
    return 0.0

@@solution
def mean_recall_at_k(recommendations, purchases, k):
    scores = []
    for customer, bought in purchases.items():
        if not bought:
            continue
        top = set(recommendations.get(customer, [])[:k])
        scores.append(len(top & bought) / len(bought))
    return float(sum(scores) / len(scores)) if scores else 0.0

@@tests
def test_basic():
    """Averages each customer's recall"""
    recs = {"a": [1, 2, 3], "b": [4, 5, 6]}
    bought = {"a": {2, 9}, "b": {6}}
    assert abs(mean_recall_at_k(recs, bought, 2) - (0.5 + 0.0) / 2) < 1e-12
    assert abs(mean_recall_at_k(recs, bought, 3) - (0.5 + 1.0) / 2) < 1e-12

def test_missing_customer():
    """A customer with no recommendations scores 0; empty purchase sets are skipped"""
    assert mean_recall_at_k({}, {"a": {1}, "b": set()}, 5) == 0.0
    assert mean_recall_at_k({"a": [1]}, {"a": {1}, "b": set()}, 5) == 1.0
:::

## Phase 5 complete

You can now build, evaluate, tune and explain machine learning models like a professional, handle rare events and costs, find structure and anomalies without labels, and rank items for people. Just as important, you know how models fool their builders. Phase 6 applies all of it to time-ordered data: forecasting demand, prediction intervals, calibration, causal questions, experiments and monitoring, with honest backtests throughout.
