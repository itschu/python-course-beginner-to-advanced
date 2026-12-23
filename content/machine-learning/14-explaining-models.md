---
title: Explaining models
summary: Why did the model say no? Global and local explanations, permutation importance and its traps with correlated features, partial dependence and ICE curves, Shapley values computed exactly and with the SHAP library, reason codes for a declined loan, why explanations aren't causes, and finding a leak with them.
minutes: 75
kind: lesson
---

A lender's model has just declined Ms Okafor's application for a £9,000 car loan. She asks why. Her MP's office asks why. The bank's model risk team asks whether the model treats applicants fairly, and the regulator asks how the bank knows. "The gradient-boosted model output 0.31" answers none of them.

In many countries a lender must give the main reasons for turning someone down (in the US, the Equal Credit Opportunity Act requires the specific principal reasons). Even where the law doesn't, explanations are how you debug a model, convince colleagues to trust it, and catch it cheating. This lesson builds the tools on a realistic credit dataset.

## The data and the model

`loans.csv` holds 12,000 personal-loan applications from 2023 to mid-2024, with whether each borrower **defaulted** within 12 months. It's synthetic (see `scripts/generate_ml_datasets.py`), built so that the true drivers are known: debt relative to income, missed payments, length of credit history, employment, loan purpose and home ownership. It also has a `sex` column for fairness work (not used as a feature, and with no direct effect on default) and one column that shouldn't be there, which you'll find later.

The **debt-to-income ratio** (DTI) is the classic credit feature: monthly debt payments, including the new loan, divided by monthly income. Train on 2023, test on 2024:

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import roc_auc_score

loans = pd.read_csv("data/loans.csv")
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
for col in ["employment_status", "purpose", "home_ownership"]:
    loans[col] = loans[col].astype("category")

FEATURES = ["age", "employment_status", "years_in_job", "annual_income_gbp", "monthly_debt_gbp", "loan_amount_gbp",
            "term_months", "purpose", "home_ownership", "credit_history_years", "missed_payments_2y",
            "open_credit_lines", "dti"]
train, test = loans[loans["application_date"] < "2024-01-01"], loans[loans["application_date"] >= "2024-01-01"]

model = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                       categorical_features="from_dtype", random_state=0)
model.fit(train[FEATURES], train["defaulted"])
print(f"{len(train):,} train, {len(test):,} test, default rate {train['defaulted'].mean():.1%}")
print(f"test ROC AUC {roc_auc_score(test['defaulted'], model.predict_proba(test[FEATURES])[:, 1]):.3f}")

result = permutation_importance(model, test[FEATURES], test["defaulted"], scoring="roc_auc", n_repeats=5, random_state=0)
print(pd.Series(result.importances_mean, index=FEATURES).sort_values(ascending=False).round(4))
```

An AUC around 0.73 is typical of real application scoring with limited data. (The bookmaker-beating dreams of the project lesson have a credit equivalent: if your first model gets 0.99, look for a leak.)

## Global and local

Two different questions:

- **Global**: what does the model rely on, across everyone? Permutation importance, partial dependence. For model risk reviews, debugging and feature selection.
- **Local**: why did it give *this* applicant *this* score? Shapley values, reason codes. For customers, complaints and case reviews.

Permutation importance, which you met in [Decision trees and random forests](/learn/machine-learning/trees-and-forests), is global: shuffle one column on test data and measure how much the score drops. Missed payments and DTI dominate, which matches how the data was built. But look at the bottom of the table.

## The correlated-features trap

`credit_history_years` scores almost nothing, though the data was generated with longer histories meaning *lower* risk. The reason: credit history and age move together (a correlation of 0.94 here). When you shuffle one, the model still has the other, so the score barely drops, and each looks unimportant. Shuffle them **together** and the truth appears:

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

loans = pd.read_csv("data/loans.csv")
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
for col in ["employment_status", "purpose", "home_ownership"]:
    loans[col] = loans[col].astype("category")
FEATURES = ["age", "employment_status", "years_in_job", "annual_income_gbp", "monthly_debt_gbp", "loan_amount_gbp",
            "term_months", "purpose", "home_ownership", "credit_history_years", "missed_payments_2y",
            "open_credit_lines", "dti"]
train, test = loans[loans["application_date"] < "2024-01-01"], loans[loans["application_date"] >= "2024-01-01"]
model = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                       categorical_features="from_dtype", random_state=0).fit(train[FEATURES], train["defaulted"])
print(f"correlation of age and credit history: {loans['age'].corr(loans['credit_history_years']):.2f}")

def auc_drop(columns, repeats=5, seed=0):
    """Shuffle `columns` together (the same row order for all of them) and measure the fall in AUC."""
    rng = np.random.default_rng(seed)
    base = roc_auc_score(test["defaulted"], model.predict_proba(test[FEATURES])[:, 1])
    drops = []
    for _ in range(repeats):
        shuffled = test[FEATURES].copy()
        order = rng.permutation(len(shuffled))
        shuffled[columns] = shuffled[columns].iloc[order].to_numpy()
        drops.append(base - roc_auc_score(test["defaulted"], model.predict_proba(shuffled)[:, 1]))
    return np.mean(drops)

for cols in [["age"], ["credit_history_years"], ["age", "credit_history_years"]]:
    print(f"shuffle {' + '.join(cols):>30}: AUC falls by {auc_drop(cols):.4f}")
```

Shuffled together, the pair matters more than anything except missed payments and DTI. Three lessons from this:

- **Low importance doesn't mean useless.** Check correlated groups together, or drop a feature and retrain (slower, but it asks the right question: "could the model do as well without it?").
- **Shuffling one of a correlated pair creates impossible rows**: a 24-year-old with 40 years of credit history. The model is being scored on data it will never see.
- **Which of the two gets the credit is close to arbitrary.** Here the model leans on age. That matters, as you'll see when we write reasons for customers.

## Partial dependence and ICE

**Partial dependence** (PDP) shows how the prediction changes, on average, as one feature varies: set DTI to 0.1 for *every* applicant, average the predictions, then 0.2, and so on. **Individual conditional expectation** (ICE) curves draw the same thing for each applicant separately, so you can see whether everyone responds the same way. From here on we use a smaller model with four features (DTI, missed payments, credit history and loan amount), which keeps exact explanations cheap:

```python
import matplotlib.pyplot as plt
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import PartialDependenceDisplay

loans = pd.read_csv("data/loans.csv")
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "loan_amount_gbp"]
train = loans[loans["application_date"] < "2024-01-01"]
X_train = train[FEATURES].astype(float)                 # PDPs want float columns
model = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, random_state=0)
model.fit(X_train, train["defaulted"])

fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
PartialDependenceDisplay.from_estimator(model, X_train.dropna().sample(300, random_state=0), ["dti", "missed_payments_2y"],
                                        kind="both", subsample=60, random_state=0, ax=axes,
                                        ice_lines_kw={"alpha": 0.25}, pd_line_kw={"color": "black"})
fig.suptitle("Probability of default as DTI and missed payments vary (black: average, grey: individual applicants)")
fig.tight_layout()
plt.show()
```

Risk climbs steeply with DTI and with missed payments, and the ICE lines fan out: the same change in DTI matters more for some applicants than others, which is the model's interactions at work (missed payments and short histories make DTI matter more).

Two cautions. The flat ends of a PDP often just mean "no training data here", not "no effect". And PDPs share the correlated-features problem: setting DTI to 0.9 for an applicant with a £90,000 income and no debts creates a person who doesn't exist. Read them over the range where data actually lies (the tick marks along the x-axis show it).

## Shapley values: sharing out one prediction

For a local explanation, we want to split *this* applicant's score into contributions from each feature, so that they add up to "why is this applicant different from the average applicant?"

**Shapley values**, from cooperative game theory, are the fair way to share a payout among players who contribute together. Here the players are features and the payout is the model's output for this applicant minus its average output. A feature's Shapley value is its average extra contribution over every order in which features could be "switched on":

$$
\phi_j = \sum_{S \subseteq F \setminus \{j\}} \frac{|S|!\,(M - |S| - 1)!}{M!} \big( v(S \cup \{j\}) - v(S) \big)
$$

where $M$ is the number of features and $v(S)$ is the model's average output when the features in $S$ take this applicant's values and the others take values from a **background** sample of real applicants. They have the property that makes reason codes possible: they **add up** exactly to the prediction minus the background average.

With four features there are only $2^4 = 16$ subsets, so you can compute them exactly. Explain the model's **log-odds** (`decision_function`), where contributions add naturally:

```python
import itertools
import math
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

loans = pd.read_csv("data/loans.csv")
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "loan_amount_gbp"]
train, test = loans[loans["application_date"] < "2024-01-01"], loans[loans["application_date"] >= "2024-01-01"]
model = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, random_state=0)
model.fit(train[FEATURES], train["defaulted"])
background = train[FEATURES].dropna().sample(100, random_state=0)

def value(subset, x):
    """Average log-odds when the features in `subset` take x's values and the rest come from the background."""
    data = background.copy()
    for j in subset:
        data[FEATURES[j]] = x[j]
    return model.decision_function(data).mean()

def shapley(x):
    M = len(FEATURES)
    v = {S: value(S, x) for r in range(M + 1) for S in itertools.combinations(range(M), r)}   # all 16 subsets
    phi = np.zeros(M)
    for j in range(M):
        for S in v:
            if j not in S:
                weight = math.factorial(len(S)) * math.factorial(M - len(S) - 1) / math.factorial(M)
                phi[j] += weight * (v[tuple(sorted(S + (j,)))] - v[S])
    return phi, v[()]

applicant = test[FEATURES].dropna().iloc[0].to_numpy()
phi, base = shapley(applicant)
print(pd.Series(applicant, index=FEATURES).round(3).to_dict())
print(pd.Series(phi, index=FEATURES).round(4))
print(f"background average log-odds {base:.4f} + contributions {phi.sum():.4f} = {base + phi.sum():.4f}")
print(f"the model's log-odds for this applicant:              {model.decision_function(pd.DataFrame([applicant], columns=FEATURES))[0]:.4f}")
```

The contributions add up exactly. Positive values push towards default, negative ones away; you can read off which features made this applicant riskier than the typical one, and by how much on the log-odds scale.

### The SHAP library

In practice you use the **SHAP** library, which computes the same quantity efficiently. It isn't available in the browser; install it locally with `uv add shap`. With the same model, the same 100 background rows and an `Independent` masker (features are swapped in from the background independently, exactly as `value` does above), its exact explainer returns the same numbers:

```python static
import shap

masker = shap.maskers.Independent(background, max_samples=100)
explainer = shap.explainers.Exact(model.decision_function, masker)
explanation = explainer(test[FEATURES].dropna().iloc[[0]])
print(explanation.values)          # the same four contributions as the cell above
print(explanation.base_values)     # the background average log-odds
shap.plots.waterfall(explanation[0])

# For tree models, TreeExplainer is much faster and scales to many features
tree_explainer = shap.TreeExplainer(model, data=background, feature_perturbation="interventional")
print(tree_explainer.shap_values(test[FEATURES].dropna().iloc[[0]]))
```

We checked this with shap 0.54.1 on the model above: `Exact` matched the hand computation to every printed decimal place. `TreeExplainer` agreed to about three decimal places; it works in 32-bit floats, so a value sitting right on a split threshold can occasionally go the other way. Exact enumeration costs $2^M$ model calls per row, so it's only practical for a handful of features; TreeSHAP computes the same values for trees in polynomial time, and KernelSHAP and sampling estimate them for any model.

One choice hides in "the background": SHAP's default for trees without background data ("tree path dependent") averages over the training data *conditionally* on the tree's splits, and gives somewhat different values. Neither is wrong, but they answer slightly different questions, and you should know which one your reason codes use.

## Reason codes for a declined loan

Turn Shapley values into the sentence a customer receives. The usual recipe: take the features that pushed the score towards "decline" most, map each to a plain message, and give the top two to four. Two rules matter as much as the maths: only use features the applicant can understand (and ideally act on), and never give a reason based on a protected characteristic.

```python
import itertools
import math
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

loans = pd.read_csv("data/loans.csv")
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "loan_amount_gbp"]
# each message is only true on one side of the typical applicant: +1 means "above", -1 "below"
MESSAGES = {
    "dti": (+1, "Your debt repayments are high compared with your income"),
    "missed_payments_2y": (+1, "Missed payments on credit agreements in the last two years"),
    "credit_history_years": (-1, "Your credit history is short"),
    "loan_amount_gbp": (+1, "The amount requested is large"),
}
train, test = loans[loans["application_date"] < "2024-01-01"], loans[loans["application_date"] >= "2024-01-01"]
model = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, random_state=0)
model.fit(train[FEATURES], train["defaulted"])
background = train[FEATURES].dropna().sample(100, random_state=0)
typical = background.median()
M = len(FEATURES)

def shapley(x):
    v = {}
    for r in range(M + 1):
        for S in itertools.combinations(range(M), r):
            data = background.copy()
            for j in S:
                data[FEATURES[j]] = x[j]
            v[S] = model.decision_function(data).mean()
    phi = np.zeros(M)
    for j in range(M):
        for S in v:
            if j not in S:
                weight = math.factorial(len(S)) * math.factorial(M - len(S) - 1) / math.factorial(M)
                phi[j] += weight * (v[tuple(sorted(S + (j,)))] - v[S])
    return phi

candidates = test[FEATURES].dropna()
risk = model.predict_proba(candidates)[:, 1]
declined = candidates[risk > 0.2].head(3)          # the policy: decline above a 20% chance of default
for application_id, row in declined.iterrows():
    phi = shapley(row.to_numpy())
    print(f"application {loans.loc[application_id, 'application_id']}: P(default) {model.predict_proba(row.to_frame().T)[0, 1]:.2f}")
    print("    values:       ", row.round(2).to_dict())
    print("    contributions:", dict(zip(FEATURES, phi.round(2).tolist())))
    for j in np.argsort(-phi)[:3]:
        name = FEATURES[j]
        direction, text = MESSAGES[name]
        if phi[j] <= 0:
            continue
        if np.sign(row[name] - typical[name]) != direction:
            print(f"    (skipped: {name} pushed risk up, but {row[name]:g} isn't on the risky side of typical {typical[name]:g})")
            continue
        print("    -", text)
```

Look at the second applicant. The loan amount pushed their risk *up*, yet they asked for only £1,000: the model has learned that very small loans tend to come from riskier applicants. Telling them "the amount requested is large" would be false, so the direction check drops it. Real systems need that check and more:

- **Direction matters.** A message is only true if the applicant's value is on the side it describes. Check the value, not just the sign of the contribution, and consider whether the model's direction makes sense at all (the boosting lesson shows how to force it with monotonic constraints).
- **The background defines "average".** Contributions measure the difference from the background applicant. Choose it deliberately (often approved applicants, or everyone from a recent period) and keep it fixed so reasons are consistent over time.
- **Stability.** Two near-identical applicants should get the same reasons. Test that.
- **Sign-off.** Compliance and legal teams agree the list of messages; the model team maps features to them.

## Explanations describe the model, not the world

A Shapley value says how the *model's output* depends on a feature. It does not say what would happen to the applicant if the feature changed. Remember the full model leaned on age rather than credit history. Its explanations would tell a 23-year-old that being young added to their risk, when the data was built so that what matters is the length of their credit history; and age is a protected characteristic in UK equality law, so quoting it as a reason, or relying on it, needs justification. Retrain without age and the credit goes where it belongs:

```python
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import roc_auc_score

loans = pd.read_csv("data/loans.csv")
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
for col in ["employment_status", "purpose", "home_ownership"]:
    loans[col] = loans[col].astype("category")
FEATURES = ["employment_status", "years_in_job", "annual_income_gbp", "monthly_debt_gbp", "loan_amount_gbp",
            "term_months", "purpose", "home_ownership", "credit_history_years", "missed_payments_2y",
            "open_credit_lines", "dti"]                                    # no age this time
train, test = loans[loans["application_date"] < "2024-01-01"], loans[loans["application_date"] >= "2024-01-01"]
model = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                       categorical_features="from_dtype", random_state=0).fit(train[FEATURES], train["defaulted"])
print(f"test ROC AUC without age: {roc_auc_score(test['defaulted'], model.predict_proba(test[FEATURES])[:, 1]):.3f}")
result = permutation_importance(model, test[FEATURES], test["defaulted"], scoring="roc_auc", n_repeats=5, random_state=0)
print(pd.Series(result.importances_mean, index=FEATURES).sort_values(ascending=False).round(4).head(5))
```

The AUC is essentially unchanged, and credit history now carries the weight age was carrying. The general lessons:

- Explanations can't tell a **cause** from a **proxy**. To know what would happen if something changed, you need an experiment or the causal methods of Phase 6.
- "Reduce your DTI" is reasonable advice because, in this data, DTI really does drive default. "Open fewer credit lines" might not be, even if the model says so.
- Dropping a protected attribute doesn't make a model fair: income, age and postcode can carry the same information. [Responsible ML](/learn/applied-ml/responsible-ml) measures outcomes by group instead.

## Finding a leak with explanations

One more column in the file: `arrears_letters`, the number of letters the lender sent about late payments. Add it to the model:

```python
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import roc_auc_score

loans = pd.read_csv("data/loans.csv")
loans["dti"] = (loans["monthly_debt_gbp"] + loans["loan_amount_gbp"] / loans["term_months"]) / (loans["annual_income_gbp"] / 12)
FEATURES = ["dti", "missed_payments_2y", "credit_history_years", "loan_amount_gbp", "arrears_letters"]
train, test = loans[loans["application_date"] < "2024-01-01"], loans[loans["application_date"] >= "2024-01-01"]
model = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, random_state=0)
model.fit(train[FEATURES], train["defaulted"])
print(f"test ROC AUC: {roc_auc_score(test['defaulted'], model.predict_proba(test[FEATURES])[:, 1]):.3f}")
result = permutation_importance(model, test[FEATURES], test["defaulted"], scoring="roc_auc", n_repeats=5, random_state=0)
print(pd.Series(result.importances_mean, index=FEATURES).sort_values(ascending=False).round(4))
print(pd.crosstab(loans["arrears_letters"].clip(upper=4), loans["defaulted"]))
```

The AUC jumps to nearly 1 and one feature dwarfs all the others. That pattern, a single feature carrying almost everything with a near-perfect score, is the signature of a **leak**. The crosstab confirms it: letters are sent *while a loan is going wrong*, so they're recorded after the decision you're trying to make. At application time the value is always zero.

Explanations make this easy to spot, which is one of their best uses. Make it routine: before trusting any model, look at the top few features and ask of each, "when is this value known, and could it contain the answer?"

## Common mistakes

- **Reading a low permutation importance as "unimportant"** when a correlated feature is standing in for it.
- **Trusting PDPs where there's no data**, or where varying one feature creates impossible combinations.
- **Explaining probabilities and expecting them to add up.** Shapley values add on the scale you explain; log-odds is usually the natural one for classifiers.
- **Changing the background between runs**, so the same applicant gets different reasons.
- **Presenting explanations as causes**, or as advice that will change the outcome.
- **Explaining a leaky model beautifully.** Check the top features for leaks first.

## How it's done at work

In banking and insurance, model explanations are part of model risk management: a model can't go live without documented global behaviour (importance, partial dependence, monotonicity checks), a reason-code method agreed with compliance, and fairness analysis. Teams typically use TreeSHAP on gradient-boosted models, store the reason codes with each decision for audit and complaints, and sometimes constrain the model to be monotonic in features where the direction is known (more missed payments should never lower risk; the boosting lesson shows how). In other industries the same tools explain churn scores to account managers, or show doctors why a patient was flagged. Reviewers ask: which background was used? Do reasons make sense on a sample of real cases? Are any protected attributes or obvious proxies among the top reasons? Did anyone check the top features for leaks?

## Practice

:::exercise expl-shapley Exact Shapley values
Write `exact_shapley(f, x, background)`:

- `f` takes a 2D NumPy array (rows of features) and returns a 1D array of outputs
- `x` is one row (a 1D array of M features); `background` is a 2D array of reference rows
- $v(S)$ is the mean of `f` over the background rows with the features in `S` replaced by `x`'s values
- return a NumPy array of the M Shapley values, using the formula in the lesson

Loop over subsets with `itertools.combinations`. The values must add up to `f(x)` minus the mean of `f(background)`.

@@starter
import itertools
import math
import numpy as np

def exact_shapley(f, x, background):
    return np.zeros(len(x))

@@solution
import itertools
import math
import numpy as np

def exact_shapley(f, x, background):
    x = np.asarray(x, dtype=float)
    background = np.asarray(background, dtype=float)
    M = len(x)

    def value(S):
        data = background.copy()
        data[:, list(S)] = x[list(S)]
        return f(data).mean()

    v = {S: value(S) for r in range(M + 1) for S in itertools.combinations(range(M), r)}
    phi = np.zeros(M)
    for j in range(M):
        for S, vs in v.items():
            if j not in S:
                weight = math.factorial(len(S)) * math.factorial(M - len(S) - 1) / math.factorial(M)
                phi[j] += weight * (v[tuple(sorted(S + (j,)))] - vs)
    return phi

@@tests
import numpy as np

def test_linear_model():
    """For a linear model, each value is weight times (x minus the background mean)"""
    w = np.array([2.0, -1.0, 0.5])
    f = lambda X: X @ w + 3
    background = np.random.default_rng(0).normal(size=(50, 3))
    x = np.array([1.0, 2.0, -1.0])
    assert np.allclose(exact_shapley(f, x, background), w * (x - background.mean(axis=0)))

def test_additivity_with_interaction():
    """Values add up to f(x) minus the average, even with an interaction"""
    f = lambda X: X[:, 0] * X[:, 1] + np.maximum(X[:, 2], 0)
    background = np.random.default_rng(1).normal(size=(40, 3))
    x = np.array([1.5, -2.0, 0.7])
    phi = exact_shapley(f, x, background)
    assert np.isclose(phi.sum(), f(x.reshape(1, -1))[0] - f(background).mean())

def test_symmetry_and_dummy():
    """Symmetric features share equally; an unused feature gets zero"""
    f = lambda X: X[:, 0] * X[:, 1]
    background = np.zeros((1, 3))
    phi = exact_shapley(f, np.array([2.0, 2.0, 5.0]), background)
    assert np.isclose(phi[0], phi[1]) and np.isclose(phi[0], 2.0) and np.isclose(phi[2], 0.0)
:::

:::exercise expl-pdp Partial dependence by hand
Write `partial_dependence(predict, X, column, grid)`: for each value in `grid`, set `column` to that value for **every** row of the DataFrame `X` (on a copy), call `predict` on the result, and record the mean prediction. Return a NumPy array with one mean per grid value.

Then write `ice_curves(predict, X, column, grid)` returning a 2D array with one row per row of `X` and one column per grid value: the individual predictions before averaging.

@@starter
import numpy as np
import pandas as pd

def partial_dependence(predict, X, column, grid):
    return np.zeros(len(grid))

def ice_curves(predict, X, column, grid):
    return np.zeros((len(X), len(grid)))

@@solution
import numpy as np
import pandas as pd

def ice_curves(predict, X, column, grid):
    out = np.zeros((len(X), len(grid)))
    for i, value in enumerate(grid):
        changed = X.copy()
        changed[column] = value
        out[:, i] = predict(changed)
    return out

def partial_dependence(predict, X, column, grid):
    return ice_curves(predict, X, column, grid).mean(axis=0)

@@tests
import numpy as np
import pandas as pd

def data():
    rng = np.random.default_rng(0)
    return pd.DataFrame({"a": rng.normal(size=30), "b": rng.normal(size=30)})

def test_linear():
    """For a linear model, the PDP is a straight line with the feature's slope"""
    X = data()
    predict = lambda d: 3 * d["a"].to_numpy() + d["b"].to_numpy()
    pd_values = partial_dependence(predict, X, "a", [0.0, 1.0, 2.0])
    assert np.allclose(np.diff(pd_values), 3.0)
    assert np.isclose(pd_values[0], X["b"].mean())

def test_ice_shows_interaction():
    """With an interaction, ICE curves have different slopes but average to the PDP"""
    X = data()
    predict = lambda d: d["a"].to_numpy() * d["b"].to_numpy()
    ice = ice_curves(predict, X, "a", [0.0, 1.0])
    assert ice.shape == (30, 2)
    assert np.allclose(ice[:, 1] - ice[:, 0], X["b"])
    assert np.allclose(ice.mean(axis=0), partial_dependence(predict, X, "a", [0.0, 1.0]))

def test_does_not_modify():
    """X is unchanged afterwards"""
    X = data()
    before = X.copy()
    partial_dependence(lambda d: d["a"].to_numpy(), X, "a", [5.0])
    assert X.equals(before)
:::

:::exercise expl-reasons Reason codes
Write `reason_codes(contributions, messages, n)`:

- `contributions` is a dict of feature name to Shapley value (positive pushes towards decline)
- `messages` maps feature names to customer-facing text; features **not** in `messages` must never be given as reasons (for example protected attributes)
- return a list of at most `n` messages for the features with the **largest positive** contributions, biggest first. Ignore zero and negative contributions. If two contributions are equal, keep the order they appear in `contributions`.

@@starter
def reason_codes(contributions, messages, n):
    return []

@@solution
def reason_codes(contributions, messages, n):
    allowed = [(name, value) for name, value in contributions.items() if name in messages and value > 0]
    allowed.sort(key=lambda item: -item[1])
    return [messages[name] for name, _ in allowed[:n]]

@@tests
MESSAGES = {"dti": "High debt compared with income", "missed": "Recent missed payments",
            "history": "Short credit history", "amount": "Large amount requested"}

def test_top_two():
    """Picks the largest positive contributions in order"""
    c = {"dti": 0.4, "missed": 0.9, "history": -0.2, "amount": 0.1}
    assert reason_codes(c, MESSAGES, 2) == ["Recent missed payments", "High debt compared with income"]

def test_never_protected():
    """Features without a message are never used, however big"""
    c = {"age": 2.0, "dti": 0.3, "sex": 1.0}
    assert reason_codes(c, MESSAGES, 3) == ["High debt compared with income"]

def test_only_positive():
    """Negative and zero contributions aren't reasons to decline"""
    assert reason_codes({"dti": -0.5, "missed": 0.0}, MESSAGES, 2) == []

def test_ties_keep_order():
    """Equal contributions keep their original order"""
    c = {"amount": 0.5, "history": 0.5, "dti": 0.1}
    assert reason_codes(c, MESSAGES, 2) == ["Large amount requested", "Short credit history"]
:::

:::quiz expl-quiz Check your judgement
? Permutation importance says `credit_history_years` barely matters, but the risk team insists it does. What do you check first?
- [x] Whether a correlated feature (like age) is standing in for it, by shuffling them together or retraining without one
- [ ] Nothing: permutation importance is objective
- [ ] Whether the feature has missing values
> Correlated features share, and hide, each other's importance.

? Why explain a classifier's log-odds rather than its probability when building reason codes?
- [x] Contributions add up naturally on the log-odds scale, which is how many models (and logistic regression) combine evidence
- [ ] Probabilities can't be explained
- [ ] Log-odds are always smaller numbers
> Both are possible, but additive contributions on log-odds are easier to interpret and combine.

? A Shapley value says an applicant's `open_credit_lines` raised their risk. A colleague suggests telling them to close some accounts. What's wrong?
- [x] The explanation describes the model's use of the feature, not what would happen if the applicant changed it; that needs causal evidence
- [ ] Nothing: Shapley values are causal by construction
- [ ] Shapley values can't be negative
> Explanations show association inside the model.

? A new feature gives a churn model an AUC of 0.99 and dominates every explanation. What's your first thought?
- [x] Probably a leak: check when the value is recorded and whether it could contain the outcome
- [ ] A breakthrough: ship it
- [ ] The other features must be broken
> One dominant feature with a near-perfect score is the classic signature of a leak.

? You remove `sex` from a credit model. Can you now say the model is fair?
- [x] No: other features can act as proxies, so measure outcomes and errors by group
- [ ] Yes: it can't discriminate on a feature it doesn't see
- [ ] Only if accuracy is unchanged
> Fairness is checked on outcomes, not on the feature list.
:::

## What's next

The models so far work on tables. [Text and images with classic ML](/learn/machine-learning/text-and-images) turns support tickets and pictures into features, and [Recommenders and ranking](/learn/machine-learning/recommenders-and-ranking) moves from predicting one outcome to ordering a list.
