---
title: Data leakage, the silent killer
summary: The types of leakage (target, temporal, preprocessing, group and selection leakage), how each one fakes a great model, and a checklist for catching them.
minutes: 50
kind: lesson
---

**Data leakage** is when information that wouldn't be available at prediction time sneaks into training. It doesn't crash anything. It just makes a worthless model look excellent, until it meets reality. In betting and trading, that moment costs money.

The first sign is usually a result that's **too good to be true**. Treat any model that beats a liquid market by a wide margin as leaking until proven otherwise.

## 1. Target leakage: features that contain the answer

A feature that's recorded *after* (or because of) the outcome. In football, shots on target are only known after the match and strongly predict the result. Real cases are subtler:

- a customer's "account closed reason" column when predicting churn;
- **closing odds** when your bets would actually be placed days earlier at the opening odds;
- in a hospital, the number of diagnosis codes on a patient's record **when the data was extracted**, months later, which includes codes added during any readmission you're trying to predict;
- in lending, the number of arrears letters sent, which only happens once a loan is going wrong.

None of these look like the answer. They're ordinary columns in the extract you were given, and the only defence is to ask, for every feature: **at exactly what moment is this value known?** Drop anything recorded after the prediction time. You'll hunt one down in a worked example below.

## 2. Temporal leakage: using the future

Features computed with data from after the prediction time. You've seen it: a season-average feature that includes future matches, a centred rolling window, a random train/test split on time-ordered data.

```python
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss

df = pd.read_csv("data/matches.csv", parse_dates=["Date"]).sort_values("Date")
df["HomeWin"] = (df["FTR"] == "H").astype(int)

# Leaky: each team's home win rate over the WHOLE dataset, including the match itself and the future
df["LeakyRate"] = df.groupby("HomeTeam")["HomeWin"].transform("mean")
# Honest: each team's home win rate over its PREVIOUS home matches only
df["HonestRate"] = df.groupby("HomeTeam")["HomeWin"].transform(lambda s: s.shift(1).expanding().mean())

train, test = df[df["Season"] < "2024-25"].dropna(), df[df["Season"] == "2024-25"].dropna()
for feature in ["LeakyRate", "HonestRate"]:
    model = LogisticRegression().fit(train[[feature]], train["HomeWin"])
    print(f"{feature:>10}: test log loss {log_loss(test['HomeWin'], model.predict_proba(test[[feature]])[:, 1]):.4f}")
```

The leaky version looks clearly better, because its "rate" partly *is* the test-season results.

## 3. Preprocessing leakage

Fitting scalers, imputers, feature selectors or encoders on all the data before splitting. Phase 5 showed how feature selection on pure noise can report 80%+ accuracy. **Fix:** put every learned preprocessing step inside a `Pipeline`, so it's refitted within each training fold.

## 4. Group leakage: the same entity on both sides

If the same customer, patient, team-season or match appears in both training and test sets, the model can memorise the entity rather than learn the pattern. A patient admitted five times contributes five rows; split them randomly and the model is tested partly on people it has already seen. **Fix:** split by group with `GroupKFold`, so each patient's rows are all on one side:

```python
import numpy as np
from sklearn.model_selection import GroupKFold

patient_ids = np.array([101, 101, 101, 102, 103, 103, 104, 105, 105, 105, 106, 107])   # one row per admission
for train_idx, test_idx in GroupKFold(n_splits=3).split(patient_ids, groups=patient_ids):
    test_patients = sorted(int(p) for p in set(patient_ids[test_idx]))
    print("test patients:", test_patients, "| also in training:", set(patient_ids[test_idx]) & set(patient_ids[train_idx]))
```

When the data is also time-ordered, you may need both at once: split by time *and* keep each group on one side. [Validating models on time-ordered data](/learn/applied-ml/time-series-validation) shows how.

## 5. Duplicates

Exports get loaded twice, systems retry and write a record again, and the same event arrives from two sources. An exact duplicate that lands on both sides of a split is a test row the model has literally seen. Count duplicates before splitting (`df.duplicated().sum()`), find out why they exist, and remove them, or split so that copies stay together.

## 6. Selection leakage and survivorship bias

Your choices can leak too. Testing 200 strategies and reporting the best one (Phase 4's multiple-testing trap). Building a stock model only from companies that still exist today (survivorship bias: the ones that went bust are missing, so history looks rosier than it was). Removing "outliers" after seeing that they hurt your score. **Fix:** decide on your procedure before looking at the results, keep a final test set untouched, and count every experiment you ran.

## A leakage hunt: hospital readmissions

A hospital wants to predict, at discharge, which patients will be readmitted within 30 days, so a nurse can phone the riskiest ones. An analyst has been given an extract with one row per admission and reports an AUC of 0.90 in cross-validation. Readmission is notoriously hard to predict from discharge data, so a score that high should set off alarms. Time to hunt. (The data is simulated in the cell so you can see what was built in; the columns are typical of a real extract.)

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold, KFold, cross_val_score

rng = np.random.default_rng(5)
rows = []
for patient in range(2500):
    first_age, chronic, frailty = int(rng.integers(30, 90)), int(rng.poisson(1.5)), rng.normal(0, 1)
    gp, meds = int(rng.integers(0, 120)), int(rng.poisson(3 + 1.5 * chronic))
    for k in range(int(rng.integers(1, 6))):                     # 1 to 5 admissions per patient
        stay = int(rng.gamma(2, 2 + min(max(frailty, -1), 2))) + 1
        risk = -2.2 + 0.02 * (first_age - 60) + 0.3 * chronic + 0.25 * k + 0.08 * stay + 0.9 * frailty
        readmitted = rng.random() < 1 / (1 + np.exp(-risk))
        rows.append({"patient_id": patient, "gp_practice": gp, "age": first_age + k, "chronic_conditions": chronic,
                     "medications": meds, "prior_admissions": k, "length_of_stay": stay,
                     "codes_on_record": int(rng.poisson(4 + 2 * chronic + 5 * readmitted)),   # counted at extraction
                     "readmitted_30d": int(readmitted)})
df = pd.DataFrame(rows)
df = pd.concat([df, df.sample(frac=0.06, random_state=1)]).sample(frac=1, random_state=2).reset_index(drop=True)  # a double load
y, groups = df["readmitted_30d"], df["patient_id"]
honest = ["gp_practice", "age", "chronic_conditions", "medications", "prior_admissions", "length_of_stay"]

# Step 1: the reported result
model = LogisticRegression(max_iter=2000)
auc = cross_val_score(model, df[honest + ["codes_on_record"]], y, cv=GroupKFold(5), groups=groups, scoring="roc_auc").mean()
print(f"all features: AUC {auc:.3f}")

# Step 2: which single column is suspiciously strong?
print("AUC of each column on its own:", {c: round(roc_auc_score(y, df[c]), 2) for c in honest + ["codes_on_record"]})

# Step 3: after checking timestamps, drop the column recorded after discharge
auc = cross_val_score(model, df[honest], y, cv=GroupKFold(5), groups=groups, scoring="roc_auc").mean()
print(f"without codes_on_record: AUC {auc:.3f}")

# Step 4: duplicates and repeat patients, with a flexible model that can memorise
print(f"\nexact duplicate rows: {df.duplicated().sum()}; patients with more than one admission: {(groups.value_counts() > 1).sum()}")
forest = RandomForestClassifier(n_estimators=100, random_state=0)
deduped = df.drop_duplicates()
for name, data, by_patient in [("random split, duplicates kept", df, False),
                               ("random split, duplicates removed", deduped, False),
                               ("split by patient, duplicates removed", deduped, True)]:
    cv = GroupKFold(5) if by_patient else KFold(5, shuffle=True, random_state=0)
    score = cross_val_score(forest, data[honest], data["readmitted_30d"], cv=cv,
                            groups=data["patient_id"] if by_patient else None, scoring="roc_auc").mean()
    print(f"forest, {name:>36}: AUC {score:.3f}")
```

The hunt goes in the order you'd follow at work:

1. **The headline is too good.** About 0.90, on a problem known to be hard.
2. **One column is far too strong on its own.** `codes_on_record` alone scores about 0.85, much more than anything a clinician would expect. A check with the hospital's data team shows it was counted at extraction, so it includes codes from the readmission itself. Dropped, the model scores about 0.71: believable, and still useful.
3. **The split is too kind.** About 450 rows are exact copies from a double load, and most patients appear several times. A random forest scored on a random split looks better than it is; removing the duplicates takes most of that away (0.72 down to about 0.67), and splitting by patient takes a little more. The honest figure is the last one, and it's lower than the logistic regression's 0.71: once the flattering splits are gone, the simpler model wins.

Note that steps 2 and 3 found different problems, and fixing one wouldn't have revealed the other. A leakage hunt is a checklist, not a single test.

## Detecting leakage

- **Too good to be true?** Compare against the market or a strong baseline. A huge improvement usually means leakage.
- **Inspect feature importance.** If one feature dominates suspiciously, check when it's recorded.
- **Audit timestamps.** For every feature, write down when it becomes available, and confirm it's before the prediction time.
- **Time-shift test.** Replace a feature with its value from one period earlier. If performance collapses, check that feature's timestamp: it may have been leaking same-day or future information. A collapse isn't proof, though. A legitimate signal that's only useful while fresh (yesterday's footfall for today's sales, the last hour's transactions for fraud) also weakens when lagged. The test tells you where to look, and the timestamp audit gives the answer.
- **Check for duplicates and repeated entities** before splitting.
- **Re-run the pipeline as of a past date**, using only data that existed then, and check you get the same features.

## Practice

:::exercise leak-spot Spot the leaky features
A churn dataset has these columns. Set `leaky` to a **sorted list** of the columns that would leak if you're predicting, at the start of each month, whether a customer cancels during that month.

| Column | Meaning |
| --- | --- |
| `tenure_months` | months since the customer joined (as of the start of the month) |
| `logins_last_30d` | logins in the 30 days before the start of the month |
| `cancellation_reason` | the reason given when they cancelled (empty if they didn't) |
| `refund_issued_this_month` | whether a refund was paid during the month |
| `plan` | current subscription plan at the start of the month |
| `support_tickets_last_90d` | support tickets in the 90 days before the start of the month |
| `final_invoice_amount` | amount on the customer's final invoice |

@@starter
leaky = []

@@solution
leaky = sorted(["cancellation_reason", "refund_issued_this_month", "final_invoice_amount"])

@@tests
def test_leaky():
    """Identifies columns that are only known after the prediction time"""
    assert sorted(leaky) == ["cancellation_reason", "final_invoice_amount", "refund_issued_this_month"], sorted(leaky)
:::

:::exercise leak-fix Make a feature honest
Write `previous_home_win_rate(df)`. `df` is sorted by date. Return a Series aligned with `df` giving, for each match, the home team's win rate in its **previous home matches** (not counting the current one). It should be `NaN` for a team's first home match.

@@starter
import pandas as pd

def previous_home_win_rate(df):
    wins = (df["FTR"] == "H").astype(int)
    return wins.groupby(df["HomeTeam"]).transform("mean")

@@solution
import pandas as pd

def previous_home_win_rate(df):
    wins = (df["FTR"] == "H").astype(int)
    return wins.groupby(df["HomeTeam"]).transform(lambda s: s.shift(1).expanding().mean())

@@tests
import numpy as np
import pandas as pd

def test_small_example():
    """Uses only previous home matches"""
    df = pd.DataFrame({"HomeTeam": ["A", "B", "A", "A", "B"], "FTR": ["H", "A", "D", "H", "H"]})
    got = previous_home_win_rate(df)
    assert np.isnan(got[0]) and np.isnan(got[1])
    assert got[2] == 1.0 and got[3] == 0.5 and got[4] == 0.0

def test_future_does_not_matter():
    """Changing later results doesn't change earlier values"""
    df = pd.read_csv("data/matches.csv", parse_dates=["Date"]).sort_values("Date").reset_index(drop=True)
    a = previous_home_win_rate(df)
    df2 = df.copy()
    df2.loc[df2.index[-100:], "FTR"] = "H"
    b = previous_home_win_rate(df2)
    assert np.allclose(a.iloc[:900].fillna(-1), b.iloc[:900].fillna(-1))
:::

:::quiz leak-quiz Quick check
? You predict match results using the average of the closing odds. Your bets would be placed the day before at earlier prices. What's the problem?
- [x] Closing odds aren't known when you'd place the bet, so they leak late information
- [ ] Nothing
- [ ] Closing odds are always worse
> Use the prices available at your decision time.

? A model's accuracy collapses when you replace a feature with its previous-day value. What should you do?
- [x] Check when that feature is recorded: it may be leaking, or it may be a genuine signal that's only useful while fresh
- [ ] Conclude it was leaking and drop it
- [ ] Conclude it's irrelevant
> The time-shift test points you at a feature; the timestamp audit decides whether it leaks.

? Which split prevents the same patient appearing in both train and test?
- [x] GroupKFold with the patient ID as the group
- [ ] Shuffled KFold
- [ ] TimeSeriesSplit without groups
> Group-aware splitting prevents memorising entities.

? Your new betting model beats the closing market by 10% ROI in a backtest. Your first reaction should be:
- [x] Hunt for leakage and overfitting before believing it
- [ ] Bet heavily
- [ ] Publish the results
> Too good to be true usually is.
:::
