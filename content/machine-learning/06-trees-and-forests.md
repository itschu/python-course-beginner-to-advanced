---
title: Decision trees and random forests
summary: How trees split data, why a single tree overfits, how averaging many trees fixes it, and how to measure which features matter.
minutes: 50
kind: lesson
---

Linear models assume straight-line relationships. **Decision trees** don't: they learn a flowchart of yes/no questions, capturing non-linear patterns and interactions automatically. Combined into **forests**, they're among the most effective models for tabular data.

## A decision tree

A tree repeatedly picks the feature and threshold that best separates the training data, then repeats within each branch. Here's one on the loan applications from [Classification with logistic regression](/learn/machine-learning/classification), predicting who defaults:

```python
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeClassifier, export_text

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "annual_income_gbp", "loan_amount_gbp",
            "term_months", "open_credit_lines", "age", "monthly_debt_gbp"]
X_train, X_test, y_train, y_test = train_test_split(loans[FEATURES], loans["defaulted"], test_size=0.3,
                                                    random_state=3, stratify=loans["defaulted"])

tree = DecisionTreeClassifier(max_depth=2, random_state=0).fit(X_train, y_train)
print(export_text(tree, feature_names=FEATURES, show_weights=True))
```

Read it top to bottom like a flowchart. The first question is about missed payments, the second about the debt-to-income ratio. Each leaf predicts the majority class of the training examples that reach it (the weights show how many repaid and defaulted), and `predict_proba` gives the class proportions in that leaf: the leaf for "three or more missed payments and DTI above 0.43" is the only one where defaulters are the majority. Trees need no feature scaling and handle interactions ("missed payments *and* high debt") naturally.

```python
import matplotlib.pyplot as plt
import pandas as pd
from sklearn.tree import DecisionTreeClassifier, plot_tree

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "annual_income_gbp", "loan_amount_gbp",
            "term_months", "open_credit_lines", "age", "monthly_debt_gbp"]
tree = DecisionTreeClassifier(max_depth=2, random_state=0).fit(loans[FEATURES], loans["defaulted"])
fig, ax = plt.subplots(figsize=(10, 5))
plot_tree(tree, feature_names=FEATURES, class_names=["repaid", "defaulted"], filled=True, ax=ax, fontsize=8)
plt.show()
```

## How a tree chooses a split

At each node the tree tries every feature and every threshold, and keeps the split that makes the two children purest. The usual measure is **Gini impurity**: for a node where a share $p$ of the examples are positive, $G = 2p(1 - p)$, which is 0 for a pure node and 0.5 for a 50/50 mix. A split's score is the children's impurity, weighted by their sizes; the tree picks the lowest. Here's the search for the best threshold on DTI alone, by hand:

```python
import numpy as np
import pandas as pd

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
dti = ((loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)).to_numpy()
y = loans["defaulted"].to_numpy()

def gini(labels):
    if len(labels) == 0:
        return 0.0
    p = labels.mean()
    return 2 * p * (1 - p)

def split_score(threshold):
    left, right = y[dti <= threshold], y[dti > threshold]
    return (len(left) * gini(left) + len(right) * gini(right)) / len(y)

candidates = np.quantile(dti, np.linspace(0.01, 0.99, 99))      # trying every distinct value works too, just slower
scores = [split_score(t) for t in candidates]
best = candidates[int(np.argmin(scores))]
print(f"impurity before splitting: {gini(y):.4f}")
print(f"best DTI threshold {best:.3f}: impurity after {min(scores):.4f}")
print(f"default rate: DTI <= {best:.2f}: {y[dti <= best].mean():.1%}, DTI > {best:.2f}: {y[dti > best].mean():.1%}")
```

The impurity only falls a little, because no single question separates defaulters well. That's normal; a tree gets its power from asking many questions in sequence. Regression trees do the same with variance (or squared error) in place of Gini.

## Trees overfit

Left unconstrained, a tree keeps splitting until every leaf is pure: it memorises the training set. With rare defaults, accuracy hides this, so watch the ranking quality (ROC AUC) on training and test data:

```python
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeClassifier

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "annual_income_gbp", "loan_amount_gbp",
            "term_months", "open_credit_lines", "age", "monthly_debt_gbp"]
X_train, X_test, y_train, y_test = train_test_split(loans[FEATURES], loans["defaulted"], test_size=0.3,
                                                    random_state=3, stratify=loans["defaulted"])

for depth in [1, 2, 3, 5, 8, None]:
    tree = DecisionTreeClassifier(max_depth=depth, random_state=0).fit(X_train, y_train)
    train_auc = roc_auc_score(y_train, tree.predict_proba(X_train)[:, 1])
    test_auc = roc_auc_score(y_test, tree.predict_proba(X_test)[:, 1])
    print(f"max_depth={str(depth):>4}: train AUC {train_auc:.3f}, test AUC {test_auc:.3f}, leaves {tree.get_n_leaves()}")
```

Test AUC peaks around depth 5, then falls as the tree memorises; the unlimited tree is perfect on training data and barely better than guessing on test data. Control complexity with `max_depth`, `min_samples_leaf` (each leaf needs at least this many examples) or `max_leaf_nodes`. Trees are also **unstable**: small changes in the data can produce a completely different tree.

## Random forests: the wisdom of crowds

A **random forest** trains many trees, each on a random bootstrap sample of the rows and considering a random subset of features at each split, then averages their predictions. Individual trees overfit in different ways; averaging cancels much of the noise. **Extra Trees** (extremely randomised trees) go further: they also pick each split's threshold at random rather than searching for the best, which makes the trees more different from each other and faster to grow.

```python
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.model_selection import cross_val_score
from sklearn.tree import DecisionTreeClassifier

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "annual_income_gbp", "loan_amount_gbp",
            "term_months", "open_credit_lines", "age", "monthly_debt_gbp"]
X, y = loans[FEATURES], loans["defaulted"]
for name, model in [("single tree", DecisionTreeClassifier(min_samples_leaf=50, random_state=0)),
                    ("random forest", RandomForestClassifier(n_estimators=100, min_samples_leaf=20, random_state=0)),
                    ("extra trees", ExtraTreesClassifier(n_estimators=100, min_samples_leaf=20, random_state=0))]:
    scores = cross_val_score(model, X, y, cv=3, scoring="roc_auc")
    print(f"{name:>14}: CV ROC AUC {scores.mean():.3f} ± {scores.std():.3f}")
```

Both ensembles beat the best single tree comfortably. On this data Extra Trees does a little better than the random forest; on other data it's the other way round, so try both.

### Out-of-bag scores: validation for free

Each tree's bootstrap sample leaves out about a third of the rows (the chance a row is never drawn in $n$ draws is $(1 - 1/n)^n pprox e^{-1} pprox 0.37$). Predicting each row using only the trees that didn't see it gives an **out-of-bag** (OOB) estimate of test performance without a separate validation set:

```python
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "annual_income_gbp", "loan_amount_gbp",
            "term_months", "open_credit_lines", "age", "monthly_debt_gbp"]
X_train, X_test, y_train, y_test = train_test_split(loans[FEATURES], loans["defaulted"], test_size=0.3,
                                                    random_state=3, stratify=loans["defaulted"])
forest = RandomForestClassifier(n_estimators=150, min_samples_leaf=20, oob_score=True, random_state=0).fit(X_train, y_train)
print(f"OOB accuracy {forest.oob_score_:.3f}")
print(f"OOB ROC AUC  {roc_auc_score(y_train, forest.oob_decision_function_[:, 1]):.3f}")
print(f"test ROC AUC {roc_auc_score(y_test, forest.predict_proba(X_test)[:, 1]):.3f}")
```

`oob_score_` is accuracy by default (you can pass a function, but it receives predicted labels, not probabilities), so compute AUC from `oob_decision_function_`, the out-of-bag probabilities. The OOB estimate lands in the same region as the test score. It's handy for quick tuning on large data; for anything with a time order, use a proper time-based split instead.

Random forests work well with little tuning, which makes them a superb second model after a linear baseline. The main settings:

| Hyperparameter | Effect |
| --- | --- |
| `n_estimators` | number of trees; more is better but slower, with diminishing returns |
| `max_features` | features considered per split; smaller means more diverse trees |
| `min_samples_leaf` | larger values give smoother predictions and better probabilities |
| `max_depth` | caps tree depth |

Forests also work for regression (`RandomForestRegressor`), averaging the trees' numeric predictions:

```python
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import KFold, cross_val_score

houses = pd.read_csv("data/houses.csv")
X = pd.concat([houses.drop(columns=["price", "neighbourhood"]), pd.get_dummies(houses["neighbourhood"], dtype=int)], axis=1)
y = houses["price"]
cv = KFold(5, shuffle=True, random_state=0)
for name, model in [("linear regression", LinearRegression()),
                    ("random forest", RandomForestRegressor(n_estimators=300, min_samples_leaf=2, random_state=0))]:
    mae = -cross_val_score(model, X, y, cv=cv, scoring="neg_mean_absolute_error").mean()
    print(f"{name:>18}: CV MAE £{mae:,.0f}")
```

Don't assume the fancier model wins. Linear models are hard to beat when the true relationships are close to linear, and they extrapolate sensibly where trees can't (a tree can never predict a price higher than any it saw in training).

## Feature importance

Forests report `feature_importances_`, based on how much each feature reduced impurity across all splits. It's quick but biased towards features with many distinct values. **Permutation importance** is more reliable: shuffle one feature's values on validation data and measure how much the score drops:

```python
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.model_selection import train_test_split

loans = pd.read_csv("data/loans.csv").dropna(subset=["annual_income_gbp"])
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "annual_income_gbp", "loan_amount_gbp",
            "term_months", "open_credit_lines", "age", "monthly_debt_gbp"]
X_train, X_test, y_train, y_test = train_test_split(loans[FEATURES], loans["defaulted"], test_size=0.3,
                                                    random_state=0, stratify=loans["defaulted"])
forest = RandomForestClassifier(n_estimators=150, min_samples_leaf=20, random_state=0).fit(X_train, y_train)

impurity = pd.Series(forest.feature_importances_, index=FEATURES).sort_values(ascending=False)
perm = permutation_importance(forest, X_test, y_test, scoring="roc_auc", n_repeats=5, random_state=0)
permutation = pd.Series(perm.importances_mean, index=FEATURES).sort_values(ascending=False)
print("impurity-based (top 5):\n", impurity.head().round(3))
print("\npermutation on test data, drop in ROC AUC (top 5):\n", permutation.head().round(3))
```

Remember: importance says what the **model** relies on, not what causes the outcome. Correlated features split their importance, so a genuinely important feature can look weak if a near-copy exists (age and length of credit history, here). [Explaining models](/learn/machine-learning/explaining-models) deals with that trap, and with explaining individual predictions.

## Practice

:::exercise tree-depth Find the best depth
Write `best_depth(X, y, depths, seed)` that evaluates `DecisionTreeClassifier(max_depth=d, random_state=seed)` for each depth with 5-fold cross-validation (`cross_val_score(..., cv=5)`, accuracy) and returns a tuple `(best_depth, best_score)` with the score rounded to 3 decimals.

@@starter
from sklearn.model_selection import cross_val_score
from sklearn.tree import DecisionTreeClassifier

def best_depth(X, y, depths, seed):
    return (depths[0], 0.0)

@@solution
from sklearn.model_selection import cross_val_score
from sklearn.tree import DecisionTreeClassifier

def best_depth(X, y, depths, seed):
    scores = {d: cross_val_score(DecisionTreeClassifier(max_depth=d, random_state=seed), X, y, cv=5).mean() for d in depths}
    best = max(scores, key=scores.get)
    return (best, round(float(scores[best]), 3))

@@tests
from sklearn.datasets import load_wine
from sklearn.model_selection import cross_val_score
from sklearn.tree import DecisionTreeClassifier

def test_reference():
    """Picks the best depth by CV accuracy"""
    X, y = load_wine(return_X_y=True)
    depths = [1, 2, 3, 4, 6, 10]
    s = {d: cross_val_score(DecisionTreeClassifier(max_depth=d, random_state=0), X, y, cv=5).mean() for d in depths}
    b = max(s, key=s.get)
    assert best_depth(X, y, depths, 0) == (b, round(float(s[b]), 3))
:::

:::exercise tree-gini Choose a split by hand
Write `gini(labels)` returning the Gini impurity $2p(1 - p)$ of an array of 0/1 labels, where $p$ is the share of 1s (0.0 for an empty array).

Then write `best_split(x, y)` that tries every **distinct value** of `x` as a threshold (left: `x <= threshold`, right: `x > threshold`), scores each by the size-weighted Gini of the two sides, and returns `(threshold, score)` for the lowest score. If several thresholds tie, return the smallest. Skip thresholds that leave one side empty.

@@starter
import numpy as np

def gini(labels):
    return 0.0

def best_split(x, y):
    return (0.0, 0.0)

@@solution
import numpy as np

def gini(labels):
    labels = np.asarray(labels)
    if len(labels) == 0:
        return 0.0
    p = labels.mean()
    return float(2 * p * (1 - p))

def best_split(x, y):
    x, y = np.asarray(x, float), np.asarray(y)
    best = None
    for t in np.unique(x):
        left, right = y[x <= t], y[x > t]
        if len(left) == 0 or len(right) == 0:
            continue
        score = (len(left) * gini(left) + len(right) * gini(right)) / len(y)
        if best is None or score < best[1]:
            best = (float(t), float(score))
    return best

@@tests
import numpy as np
from sklearn.tree import DecisionTreeClassifier

def test_gini():
    """Pure nodes score 0; a 50/50 node scores 0.5"""
    assert gini([1, 1, 1]) == 0.0 and gini([0, 1, 0, 1]) == 0.5 and gini([]) == 0.0

def test_perfect_split():
    """A clean separation scores 0"""
    assert best_split([1, 2, 3, 10, 11, 12], [0, 0, 0, 1, 1, 1]) == (3.0, 0.0)

def test_matches_sklearn_root():
    """Finds the same split as a depth-1 scikit-learn tree"""
    rng = np.random.default_rng(0)
    x = rng.normal(size=300)
    y = (x + rng.normal(0, 0.8, 300) > 0.4).astype(int)
    t, _ = best_split(x, y)
    stump = DecisionTreeClassifier(max_depth=1).fit(x.reshape(-1, 1), y)
    sk = stump.tree_.threshold[0]                       # scikit-learn splits halfway between neighbouring values
    left_of = np.sort(np.unique(x))
    assert t == left_of[left_of <= sk].max()
:::

:::exercise tree-importance Permutation importance
Write `top_features(model, X_val, y_val, feature_names, n, seed)`: compute `permutation_importance(model, X_val, y_val, n_repeats=10, random_state=seed)` and return a list of the `n` feature names with the highest mean importance, most important first.

@@starter
from sklearn.inspection import permutation_importance

def top_features(model, X_val, y_val, feature_names, n, seed):
    return []

@@solution
import numpy as np
from sklearn.inspection import permutation_importance

def top_features(model, X_val, y_val, feature_names, n, seed):
    result = permutation_importance(model, X_val, y_val, n_repeats=10, random_state=seed)
    order = np.argsort(result.importances_mean)[::-1][:n]
    return [feature_names[i] for i in order]

@@tests
import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.inspection import permutation_importance

def test_synthetic():
    """Finds the features that actually drive the target"""
    rng = np.random.default_rng(0)
    X = rng.normal(size=(600, 5))
    y = 5 * X[:, 2] + 2 * X[:, 0] + rng.normal(0, 0.5, 600)
    model = RandomForestRegressor(n_estimators=100, random_state=0).fit(X[:400], y[:400])
    names = ["a", "b", "c", "d", "e"]
    assert top_features(model, X[400:], y[400:], names, 2, 0) == ["c", "a"]
:::

:::quiz tree-quiz Quick check
? A decision tree with no depth limit usually:
- [x] Overfits the training data
- [ ] Underfits
- [ ] Needs feature scaling
> It keeps splitting until it memorises the training set.

? How does a random forest reduce overfitting?
- [x] It averages many different trees trained on random samples of rows and features
- [ ] It uses one very deep tree
- [ ] It removes features
> Averaging cancels the individual trees' errors.

? Which is more reliable for measuring what a model relies on?
- [x] Permutation importance on validation data
- [ ] Impurity-based importance on training data
> Impurity importance is biased towards features with many distinct values.

? A random forest can't predict a house price higher than the highest it saw in training. Why?
- [x] Its predictions are averages of training targets in the leaves
- [ ] Forests always underestimate
- [ ] It's a bug
> Trees can't extrapolate beyond the range of the training targets.
? A forest's out-of-bag ROC AUC is 0.74 and its test AUC is 0.77. Should you worry?
- [x] Not much: both estimate performance on unseen rows and differ by sampling noise; the OOB estimate is a cheap check, not a replacement for a time-based test
- [ ] Yes: the forest is overfitting
- [ ] Yes: OOB scores must equal test scores
> OOB rows are unseen by the trees that predict them, so it's an honest but noisy estimate.
:::
