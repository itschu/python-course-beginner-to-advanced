---
title: "Capstone, business track: fraud, demand or support"
summary: The alternative to the football capstone. Choose card fraud, grocery demand forecasting or support-ticket automation, and hold it to the same bar - a baseline, an honest split, a metric measured in money, an API, monitoring and a model card - with starter components, graded checkpoints and a repository rubric you can run yourself.
minutes: 240
kind: project
---

The football capstone is one way to finish the course. This is the other: a project shaped like the work most ML engineers are actually hired to do. You'll pick one of three business problems, build the system end to end on the course's data, and ship it as a repository someone could review in a job interview.

The bar is the same as the football system's. Whatever you choose, you must deliver:

1. **A baseline** that a sensible person would use without ML, measured the same way as your model.
2. **An honest split**: by time, using only what was known at each decision, with the test period used once.
3. **A metric in money** (or minutes, or units of stock): what the decision costs or saves, not only an ML score.
4. **An API** that validates its inputs, requires a key, reports the model version and logs every prediction.
5. **Monitoring** that works before the labels arrive, and a plan for when they do.
6. **A model card** and a README that lead with results, baselines and uncertainty.

This lesson gives you a running start for each track (a starter cell that loads the data, builds a baseline and a first model, and measures them in money), then graded checkpoints for the pieces every track shares, and finally a rubric for the repository with checks you can run on your own machine.

## Choose a track

| | Fraud | Demand | Support |
| --- | --- | --- | --- |
| **The business** | A UK card issuer | A small Yorkshire grocery chain | The online homeware shop |
| **Data** | `transactions.csv` | `retail_demand.csv` | `tickets.csv`, `help_articles.csv` |
| **The decision** | Which payments the fraud team reviews each day | How much of each product each shop orders | Which tickets go straight to a team, and which a person triages first |
| **Cost of a mistake** | A missed fraud costs its amount; a review costs an analyst's time | Short: lost margin. Over: waste for perishables | A misrouted ticket is handled twice and the customer waits |
| **What makes it hard** | 1% positives; labels arrive weeks late; the fraud pattern shifts in May | Sales understate demand on stockout days; slow sellers; holidays move | Messy text; some labels are wrong; vague messages |
| **Built on** | [Imbalanced data and the cost of mistakes](/learn/machine-learning/imbalanced-data-and-costs) | [Demand forecasting](/learn/applied-ml/demand-forecasting), [Prediction intervals](/learn/applied-ml/prediction-intervals) | [Text and images with classic ML](/learn/machine-learning/text-and-images), [Project: a customer-support assistant](/learn/llm-engineering/project-support-assistant) |

All three datasets are synthetic, made by the course's generator scripts, with realistic problems built in. That's worth saying in your README: your results describe this data, not a real bank or shop. Choose the track whose decision you find most interesting; the engineering is the same.

The money figures below (an analyst's review, a lost sale, a misrouted ticket) are illustrative assumptions, not industry rates. In your project, state them in one place, explain where they came from, and show how the conclusion changes if they're wrong. All amounts are in whole pence, as in the rest of the course.

## Track A: card fraud

The fraud team can review a fixed number of payments a day. Your system ranks each day's payments, and the team reviews the top k. The starter trains on what was known on 1 May 2025 and tests on May and June.

Two details make the split honest. Fraud is only known when the customer disputes a payment, so training uses the labels **as known on the training day**, and leaves out the last 60 days of payments, whose labels haven't settled (96% of disputes in this data arrive within 60 days). And the test covers May and June, when the fraud pattern shifts, so the result includes the cost of that shift instead of hiding it.

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

tx = pd.read_csv("data/transactions.csv", parse_dates=["txn_ts", "chargeback_date"])

def features(df):
    """Everything here is known at the moment of payment (see Imbalanced data and the cost of mistakes)."""
    return pd.DataFrame({
        "log_amount": np.log(df["amount_pence"] / 100),
        "vs_usual": np.log(df["amount_pence"] / df["avg_amount_90d_pence"]).fillna(0),
        "new_device": df["new_device"], "country_mismatch": df["country_mismatch"],
        "txns_last_24h": df["txns_last_24h"].clip(upper=5),
        "within_hour": (df["minutes_since_last"] < 60).astype(int),
        "night": df["txn_ts"].dt.hour.between(0, 5).astype(int),
        "online": (df["channel"] == "online").astype(int),
        "risky_merchant": df["merchant_category"].isin(["electronics", "gift_cards", "digital_goods"]).astype(int),
    }, index=df.index)

TRAIN_DAY, MATURE_DAYS = pd.Timestamp("2025-05-01"), 60
train = tx[tx["txn_ts"] < TRAIN_DAY - pd.Timedelta(days=MATURE_DAYS)]
known_fraud = (train["is_fraud"] == 1) & (train["chargeback_date"] < TRAIN_DAY)       # labels known on the training day
test = tx[tx["txn_ts"] >= TRAIN_DAY].copy()
print(f"train: {len(train):,} payments, {known_fraud.sum()} known frauds; test: {len(test):,} payments, {test['is_fraud'].sum()} frauds")

model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(features(train), known_fraud)
test["model"] = model.predict_proba(features(test))[:, 1]
f = features(test)                                                      # the baseline: count the red flags
test["rules"] = f["new_device"] + f["country_mismatch"] + f["night"] + f["risky_merchant"] + (f["txns_last_24h"] >= 3)
test["day"] = test["txn_ts"].dt.date

REVIEW_PENCE = 400                                                      # an analyst's review: an assumption
fraud_total = int(test.loc[test["is_fraud"] == 1, "amount_pence"].sum())
print(f"fraud in the test period: £{fraud_total / 100:,.0f} over {test['day'].nunique()} days\n")
print(" ranking  k/day   AP    fraud caught   missed    reviews    total cost")
for name in ["rules", "model"]:
    ap = average_precision_score(test["is_fraud"], test[name])
    for k in [5, 10, 20]:
        reviewed = test.sort_values([name, "amount_pence"], ascending=False).groupby("day").head(k)
        caught = int(reviewed.loc[reviewed["is_fraud"] == 1, "amount_pence"].sum())
        reviews = len(reviewed) * REVIEW_PENCE
        print(f"{name:>8} {k:>5} {ap:>6.3f}   £{caught / 100:>9,.0f}  £{(fraud_total - caught) / 100:>7,.0f}"
              f"  £{reviews / 100:>7,.0f}   £{(fraud_total - caught + reviews) / 100:>8,.0f}")
```

The red-flag baseline isn't foolish: with 10 reviews a day it catches about 70% of the fraud by value. The model, trained only on what was known on 1 May, catches over 80% with just 5 reviews a day, and its total cost (fraud missed plus reviews) is lower than the baseline's at every capacity, and less than half of it at 5 a day. With these assumed costs, 5 reviews a day is the cheapest of the three, because each extra review mostly finds legitimate payments.

Where to take it:

- **Choose k from costs, then check it at other capacities.** Your README should show the trade-off, not one number.
- **Look at May and June separately**, and at in-person payments: the pattern shifts during the test, and a model trained on earlier months may miss the new kind. That's a finding, not a failure.
- **Try a gradient-boosted model** and gate it against the logistic one on the same days, as in [Shipping models safely](/learn/capstone/shipping-models-safely).
- **Monitoring**: the daily alert rate, the score distribution (PSI with a resampled threshold, as in [Capstone, part 2: operating the system](/learn/capstone/capstone-operating-the-system)), and precision on weeks old enough for their labels to have matured.

## Track B: grocery demand

Each shop orders stock for each product. Order too little and you lose the sale's margin; order too much and perishables go in the bin. The starter fits one gradient-boosted model across every shop and product, with lags that are all at least seven days old, so a forecast made on Sunday for the coming week only uses what was known on Sunday ([Demand forecasting](/learn/applied-ml/demand-forecasting) explains why). It's trained on January 2024 to September 2025 (2023 still feeds the year-ago lag) and tested on eight weeks of October and November.

`units_sold` is **sales**, not demand: on a stockout day the shelf ran out, so true demand was higher by an unknown amount. The starter trains and scores only on days without a stockout, and your write-up should say so.

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

sales = pd.read_csv("data/retail_demand.csv", parse_dates=["date"])
keys = ["store", "product", "date"]
for k in (7, 14, 21, 28, 364):                                       # every lag known a week ahead
    past = sales[keys + ["units_sold"]].assign(date=sales["date"] + pd.Timedelta(days=k))
    sales = sales.merge(past.rename(columns={"units_sold": f"lag{k}"}), on=keys, how="left")
sales["mean4w"] = sales[["lag7", "lag14", "lag21", "lag28"]].mean(axis=1)
sales["weekday"], sales["dayofyear"] = sales["date"].dt.dayofweek, sales["date"].dt.dayofyear
for col in ["store", "product"]:
    sales[col] = sales[col].astype("category")
FEATURES = ["store", "product", "weekday", "dayofyear", "promo", "holiday", "price_pence", "temp_c",
            "lag7", "lag14", "lag21", "lag28", "mean4w", "lag364"]

train = sales[(sales["date"] >= "2024-01-01") & (sales["date"] <= "2025-09-30") & (sales["stockout"] == 0)]
model = HistGradientBoostingRegressor(loss="poisson", max_iter=100, learning_rate=0.15,
                                      categorical_features="from_dtype", random_state=0)
model.fit(train[FEATURES], train["units_sold"])

test = sales[(sales["date"] > "2025-10-05") & (sales["date"] <= "2025-11-30")].copy()     # eight weeks, Monday to Sunday
test["model"] = model.predict(test[FEATURES])
test["seasonal naive"] = test["lag7"]                                  # the baseline: same day last week
scored = test[(test["stockout"] == 0) & test["seasonal naive"].notna()].copy()
print(f"{len(test):,} shop-product-days in the test, {len(scored):,} without a stockout\n")

# Costs per unit, in pence: an assumption. Short = lost margin (30% of price); over = waste (70%) for perishables,
# a small holding cost (5%) for everything else.
PERISHABLE = {"bread", "milk", "bananas", "flowers", "mince_pies", "party_cake"}
scored["short_pence"] = (0.30 * scored["price_pence"]).round()
scored["over_pence"] = (np.where(scored["product"].astype(str).isin(PERISHABLE), 0.70, 0.05) * scored["price_pence"]).round()

y = scored["units_sold"]
for name in ["seasonal naive", "model"]:
    forecast = scored[name]
    order = forecast.round()                                           # order the forecast: improve on this
    cost = scored["short_pence"] * (y - order).clip(lower=0) + scored["over_pence"] * (order - y).clip(lower=0)
    print(f"{name:>15}: WAPE {(forecast - y).abs().sum() / y.sum():.3f}, bias {(forecast - y).sum() / y.sum():+.3f}, "
          f"cost of short and over £{cost.sum() / 100:,.0f}")
```

The model cuts WAPE from about 0.35 to 0.26, and the cost of being short or over by about a quarter. That's a real improvement, but notice what the starter does badly on purpose: it orders the forecast, which is roughly the *average* demand. For bread, a loaf short costs less than a loaf wasted, so the best order is below the average; for phone chargers, which keep, it's above. The newsvendor rule from [Prediction intervals](/learn/applied-ml/prediction-intervals) says to order the quantile of demand at $c_u / (c_u + c_o)$, which needs a forecast distribution, not one number. That's the first thing to build.

Where to take it:

- **Order quantities from quantiles** (quantile boosting, or the forecast plus conformal residual quantiles), and show the cost falls.
- **Rolling-origin evaluation**: refit at several origins, not once, and report the spread.
- **The awkward series**: Selby (a new shop), party cakes and phone chargers (intermittent), mince pies (seasonal). Report them separately; averages hide them.
- **Monitoring**: weekly bias by product (a forecast that runs 10% low empties shelves), the stockout rate, and the milk-supply-failure kind of event that no model should learn from.

## Track C: support automation

The shop's support team triages every ticket by hand before it reaches the right team. Your system routes a ticket automatically when it's confident, and sends the rest to a person. The starter trains on September and October 2024 and tests on November.

```python
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline, make_union

tickets = pd.read_csv("data/tickets.csv", parse_dates=["created_at"])
train, test = tickets[tickets["created_at"] < "2024-11-01"], tickets[tickets["created_at"] >= "2024-11-01"].copy()
print(f"train {len(train):,} tickets, test {len(test):,}")

KEYWORDS = {"where_is_my_order": ["where", "arrived", "tracking", "delivery", "late"],    # the baseline: first match wins
            "damaged_or_faulty": ["broken", "damaged", "cracked", "faulty"], "wrong_item": ["wrong", "instead"],
            "refund_status": ["refund"], "change_or_cancel": ["cancel", "change"],
            "account_and_login": ["password", "login", "log in", "account"], "payment_problem": ["charged", "payment", "card"]}

def rules(text):
    text = text.lower()
    return next((topic for topic, words in KEYWORDS.items() if any(w in text for w in words)), "product_question")

model = make_pipeline(make_union(TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True),
                                 TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, sublinear_tf=True)),
                      LogisticRegression(max_iter=2000, C=5))
model.fit(train["text"], train["category"])
proba = model.predict_proba(test["text"])
test["predicted"], test["confidence"] = model.classes_[proba.argmax(axis=1)], proba.max(axis=1)
print(f"accuracy: keyword rules {(test['text'].map(rules) == test['category']).mean():.3f}, "
      f"model {(test['predicted'] == test['category']).mean():.3f}\n")

TRIAGE_PENCE, MISROUTE_PENCE = 50, 300          # a person's triage, and the cost of a wrong team: assumptions
correct = (test["predicted"] == test["category"]).to_numpy()
print("threshold  auto-routed  accuracy when auto   net saving")
for threshold in [0.0, 0.5, 0.7, 0.8, 0.9]:
    auto = test["confidence"].to_numpy() >= threshold
    saving = TRIAGE_PENCE * auto.sum() - MISROUTE_PENCE * (auto & ~correct).sum()
    print(f"{threshold:>9} {auto.mean():>12.0%} {correct[auto].mean():>18.3f}   £{saving / 100:>8,.0f}")
```

Keyword rules get under half the tickets right, which is why the team triages by hand. The model gets over 90% right, and routing only the tickets it's confident about pushes accuracy higher still. With these assumed costs, the best threshold sits in the middle: route about nine tickets in ten automatically, and send the least certain tenth to a person. Change the misroute cost and the answer moves, which is why the cost belongs in the README.

Where to take it:

- **Urgent tickets** (`urgent`) should probably never wait in an automated queue. Measure recall on them separately, and decide the rule with the team.
- **Second topics** (`second_category`): 12% of tickets raise two. Route on the first and flag the second, or go multi-label ([Text and images with classic ML](/learn/machine-learning/text-and-images)).
- **Label noise**: about 4% of categories are wrong. Look at the confident mistakes; some will be the label's fault, and your test accuracy has a ceiling because of them.
- **Draft the reply**: for auto-routed tickets, add the assistant from [Project: a customer-support assistant](/learn/llm-engineering/project-support-assistant), released only through its evaluation gate, and measure the time it saves.
- **Monitoring**: the auto-route rate, the confidence distribution, the topic mix by week, and agents' corrections as delayed labels.

## Graded checkpoints

Each checkpoint is a piece every track needs, set in one of the three businesses. Do all six whichever track you chose: they're the parts reviewers check first.

:::exercise biz-mature-labels Labels as they were known
A card issuer retrains its fraud model on the morning of `as_of`. Write `training_set(tx, as_of, mature_days=60)` that returns `(rows, labels)`:

- `rows`: the payments in `tx` made **before** `as_of - mature_days` (strictly before), with the original index and columns. Newer payments are left out: their disputes may not have arrived yet, so they would wrongly count as legitimate.
- `labels`: a Series on the same index, `1` for payments that were fraud **and** whose `chargeback_date` is strictly before `as_of` (what the bank knew that morning), else `0`, as ints.

`tx` has the columns of `transactions.csv`, with `txn_ts`, `chargeback_date` and `as_of` as pandas timestamps (`chargeback_date` is `NaT` for legitimate payments).

@@starter
import pandas as pd

def training_set(tx, as_of, mature_days=60):
    rows = tx[tx["txn_ts"] < as_of]
    return rows, rows["is_fraud"].astype(int)

@@solution
import pandas as pd

def training_set(tx, as_of, mature_days=60):
    rows = tx[tx["txn_ts"] < as_of - pd.Timedelta(days=mature_days)]
    labels = ((rows["is_fraud"] == 1) & (rows["chargeback_date"] < as_of)).astype(int)
    return rows, labels

@@tests
import pandas as pd

TX = pd.read_csv("data/transactions.csv", parse_dates=["txn_ts", "chargeback_date"])

def test_maturity_window():
    """Payments from the last mature_days are left out"""
    rows, labels = training_set(TX, pd.Timestamp("2025-05-01"))
    assert rows["txn_ts"].max() < pd.Timestamp("2025-03-02")
    assert len(rows) == (TX["txn_ts"] < pd.Timestamp("2025-03-02")).sum()
    assert labels.index.equals(rows.index)

def test_labels_known_that_morning():
    """A fraud disputed after as_of isn't known yet"""
    as_of = pd.Timestamp("2025-03-01")
    rows, labels = training_set(TX, as_of, mature_days=0)
    late = (rows["is_fraud"] == 1) & (rows["chargeback_date"] >= as_of)
    assert late.sum() > 0, "the test needs some late disputes"
    assert (labels[late] == 0).all()
    assert labels.sum() == ((rows["is_fraud"] == 1) & (rows["chargeback_date"] < as_of)).sum()

def test_ints():
    """Labels are 0/1 ints"""
    _, labels = training_set(TX, pd.Timestamp("2025-05-01"))
    assert labels.dtype.kind == "i" and set(labels.unique()) <= {0, 1}

@@hint
`as_of - pd.Timedelta(days=mature_days)` is the cut-off for rows. For the labels, combine two boolean Series with `&`; comparisons with `NaT` are `False`, which is what you want.
:::

:::exercise biz-review-cost The cost of a review queue
Write `review_cost(day, score, amount_pence, is_fraud, k, review_pence)` for a fraud team that reviews the `k` highest-scoring payments each day (all payments if a day has fewer than `k`). The arguments are equal-length lists or arrays; break ties in `score` by the larger amount first, then by original position. Return a dict of ints, all in pence:

- `"caught"`: the total amount of the fraudulent payments that were reviewed
- `"missed"`: the total amount of the fraudulent payments that weren't
- `"reviews"`: the number of reviews multiplied by `review_pence`
- `"total"`: `missed + reviews`

@@starter
def review_cost(day, score, amount_pence, is_fraud, k, review_pence):
    top = sorted(range(len(score)), key=lambda i: -score[i])[:k]
    caught = sum(amount_pence[i] for i in top if is_fraud[i])
    return {"caught": caught, "missed": 0, "reviews": k * review_pence, "total": k * review_pence}

@@solution
from collections import defaultdict

def review_cost(day, score, amount_pence, is_fraud, k, review_pence):
    by_day = defaultdict(list)
    for i, d in enumerate(day):
        by_day[d].append(i)
    reviewed = set()
    for rows in by_day.values():
        rows.sort(key=lambda i: (-score[i], -amount_pence[i], i))
        reviewed.update(rows[:k])
    fraud = [i for i in range(len(day)) if is_fraud[i]]
    caught = sum(int(amount_pence[i]) for i in fraud if i in reviewed)
    missed = sum(int(amount_pence[i]) for i in fraud if i not in reviewed)
    reviews = len(reviewed) * review_pence
    return {"caught": caught, "missed": missed, "reviews": reviews, "total": missed + reviews}

@@tests
DAY = ["mon", "mon", "mon", "tue", "tue", "wed"]
SCORE = [0.9, 0.2, 0.5, 0.3, 0.3, 0.1]
AMOUNT = [5000, 2500, 900, 12000, 400, 7000]
FRAUD = [1, 1, 0, 0, 1, 1]

def test_two_a_day():
    """Top two per day; Tuesday's tie goes to the bigger amount; Wednesday has only one payment"""
    out = review_cost(DAY, SCORE, AMOUNT, FRAUD, k=2, review_pence=400)
    assert out == {"caught": 12400, "missed": 2500, "reviews": 2000, "total": 4500}

def test_one_a_day():
    """Capacity is per day, not over the whole period"""
    out = review_cost(DAY, SCORE, AMOUNT, FRAUD, k=1, review_pence=400)
    assert out == {"caught": 12000, "missed": 2900, "reviews": 1200, "total": 4100}

def test_ints_from_arrays():
    """Works with NumPy arrays and returns plain ints"""
    import numpy as np
    out = review_cost(np.array(DAY), np.array(SCORE), np.array(AMOUNT), np.array(FRAUD), k=3, review_pence=250)
    assert out == {"caught": 14900, "missed": 0, "reviews": 1500, "total": 1500}
    assert all(type(v) is int for v in out.values())

@@hint
Group positions by day, sort each day's positions by `(-score, -amount, position)`, and take the first `k` of each into a set of reviewed positions.
:::

:::exercise biz-stock-cost The cost of an order
A grocery buyer orders stock each day. Write `stock_cost(order, sales, stockout, short_pence, over_pence)` returning a dict:

- On days **without** a stockout, units short (`sales - order` if positive) cost `short_pence` each, and units over (`order - sales` if positive) cost `over_pence` each.
- On stockout days, sales only show a lower bound on demand, so the day can't be scored fairly: skip it, and count it.

Return `{"cost": <total in pence, an int>, "scored_days": <int>, "skipped_days": <int>}`. The first three arguments are equal-length lists; `short_pence` and `over_pence` are ints.

Then write `best_quantile(short_pence, over_pence)`: the newsvendor's critical ratio $c_u / (c_u + c_o)$, as a float.

@@starter
def stock_cost(order, sales, stockout, short_pence, over_pence):
    cost = sum(abs(o - s) for o, s in zip(order, sales)) * short_pence
    return {"cost": cost, "scored_days": len(order), "skipped_days": 0}

def best_quantile(short_pence, over_pence):
    return 0.5

@@solution
def stock_cost(order, sales, stockout, short_pence, over_pence):
    cost = scored = skipped = 0
    for o, s, out in zip(order, sales, stockout):
        if out:
            skipped += 1
            continue
        scored += 1
        cost += short_pence * max(s - o, 0) + over_pence * max(o - s, 0)
    return {"cost": int(cost), "scored_days": scored, "skipped_days": skipped}

def best_quantile(short_pence, over_pence):
    return short_pence / (short_pence + over_pence)

@@tests
import math

def test_short_and_over_priced_differently():
    """Bread: a loaf short loses 44p of margin, a loaf over wastes 102p"""
    out = stock_cost([40, 40, 40], [36, 45, 40], [0, 0, 0], short_pence=44, over_pence=102)
    assert out == {"cost": 4 * 102 + 5 * 44, "scored_days": 3, "skipped_days": 0}

def test_stockout_days_skipped():
    """A day the shelf emptied isn't scored, even though sales equal the order"""
    out = stock_cost([30, 30, 30], [30, 25, 34], [1, 0, 0], short_pence=10, over_pence=20)
    assert out == {"cost": 5 * 20 + 4 * 10, "scored_days": 2, "skipped_days": 1}

def test_int_cost():
    """Whole pence"""
    assert type(stock_cost([1], [3], [0], 7, 9)["cost"]) is int

def test_critical_ratio():
    """Cheap waste means order high; expensive waste means order low"""
    assert math.isclose(best_quantile(100, 55), 100 / 155)
    assert best_quantile(300, 16) > 0.9 and best_quantile(44, 102) < 0.5
:::

:::exercise biz-route-threshold When to route automatically
A support team auto-routes a ticket when the model's confidence is at least a threshold; otherwise a person triages it. Each auto-routed ticket saves `save_pence`; each **wrong** auto-route costs `misroute_pence`. Write `best_threshold(confidence, correct, thresholds, save_pence, misroute_pence, never_auto=None)` returning `(threshold, net_pence)`:

- `confidence` and `correct` are equal-length lists (`correct[i]` is `True` when the model's topic was right).
- `never_auto` is an optional list of booleans (for example, urgent tickets): those tickets always go to a person, whatever their confidence.
- For each candidate in `thresholds`, net saving = `save_pence × auto-routed − misroute_pence × wrong auto-routed`, as an int.
- Return the threshold with the highest net saving. On a tie, return the **highest** of the tied thresholds (route less when it makes no difference).

@@starter
def best_threshold(confidence, correct, thresholds, save_pence, misroute_pence, never_auto=None):
    return max(thresholds), 0

@@solution
def best_threshold(confidence, correct, thresholds, save_pence, misroute_pence, never_auto=None):
    blocked = never_auto or [False] * len(confidence)
    best = None
    for t in thresholds:
        auto = [c >= t and not b for c, b in zip(confidence, blocked)]
        n_auto = sum(auto)
        wrong = sum(a and not ok for a, ok in zip(auto, correct))
        net = int(save_pence * n_auto - misroute_pence * wrong)
        if best is None or net > best[1] or (net == best[1] and t > best[0]):
            best = (t, net)
    return best

@@tests
CONF = [0.95, 0.92, 0.85, 0.75, 0.62, 0.55, 0.40]
CORRECT = [True, True, True, False, True, False, False]

def test_best_threshold():
    """0.8 routes three right ones; going lower adds a costly mistake"""
    assert best_threshold(CONF, CORRECT, [0.5, 0.6, 0.7, 0.8, 0.9], 50, 300) == (0.8, 150)

def test_cheap_mistakes():
    """If mistakes are cheap, route more"""
    assert best_threshold(CONF, CORRECT, [0.5, 0.6, 0.7, 0.8, 0.9], 50, 40) == (0.5, 220)

def test_tie_goes_high():
    """Equal savings: prefer the higher threshold"""
    assert best_threshold([0.9, 0.7], [True, False], [0.6, 0.8], 100, 100) == (0.8, 100)

def test_never_auto():
    """Urgent tickets always go to a person"""
    urgent = [True, False, False, False, False, False, False]
    assert best_threshold(CONF, CORRECT, [0.5, 0.6, 0.7, 0.8, 0.9], 50, 300, never_auto=urgent) == (0.8, 100)

@@hint
Loop over the thresholds; for each, work out which tickets are auto-routed (confident enough and not blocked), count them and the wrong ones, and keep the best `(threshold, net)` seen so far.
:::

:::exercise biz-api A scoring API that a reviewer would accept
Build the fraud track's API with FastAPI. The provided code has a model (`score_payment`), the model version, the alert threshold, an in-memory log and the `require_key` helper from [Project: a match-prediction API](/learn/backend/project-prediction-api). Write `create_app(key_hashes)` returning an app with:

- `POST /v1/score`, requiring a valid `X-API-Key` (401 otherwise). The body is a `Payment`: `txn_id` (a non-empty string), `amount_pence` (an int, at least 1), `channel` (`"contactless"`, `"chip_and_pin"` or `"online"`), `new_device` and `country_mismatch` (bools), and `txns_last_24h` (an int from 0 to 1000). Anything else gets a **422**. Respond with `{"txn_id", "score", "review", "model_version"}`, where `score` is `score_payment(payment)` rounded to 4 decimal places and `review` is whether it's at least `ALERT_THRESHOLD`. Append `{"client": <the label require_key returns>, "txn_id", "score", "model_version"}` to `LOG`.
- `GET /v1/log`, requiring a key, returning the **caller's own** log entries only, oldest first.

Use `async def` endpoints.

@@starter
import hashlib
import math
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

MODEL_VERSION = "fraud-logreg-2025.05.1"
ALERT_THRESHOLD = 0.5
LOG = []

def score_payment(p):
    z = -6.0 + 0.0002 * p.amount_pence + 2.5 * p.new_device + 1.5 * p.country_mismatch + 0.4 * p.txns_last_24h
    z += 1.0 if p.channel == "online" else 0.0
    return 1 / (1 + math.exp(-z))

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

def require_key(key_hashes):
    async def check(key: str | None = Security(api_key_header)) -> str:
        digest = hashlib.sha256(key.encode()).hexdigest() if key else None
        if digest not in key_hashes:
            raise HTTPException(status_code=401, detail="Invalid or missing API key")
        return "key:" + digest[:8]
    return check

def create_app(key_hashes):
    app = FastAPI()
    return app

@@solution
import hashlib
import math
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

MODEL_VERSION = "fraud-logreg-2025.05.1"
ALERT_THRESHOLD = 0.5
LOG = []

def score_payment(p):
    z = -6.0 + 0.0002 * p.amount_pence + 2.5 * p.new_device + 1.5 * p.country_mismatch + 0.4 * p.txns_last_24h
    z += 1.0 if p.channel == "online" else 0.0
    return 1 / (1 + math.exp(-z))

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

def require_key(key_hashes):
    async def check(key: str | None = Security(api_key_header)) -> str:
        digest = hashlib.sha256(key.encode()).hexdigest() if key else None
        if digest not in key_hashes:
            raise HTTPException(status_code=401, detail="Invalid or missing API key")
        return "key:" + digest[:8]
    return check

class Payment(BaseModel):
    txn_id: str = Field(min_length=1)
    amount_pence: int = Field(ge=1)
    channel: Literal["contactless", "chip_and_pin", "online"]
    new_device: bool
    country_mismatch: bool
    txns_last_24h: int = Field(ge=0, le=1000)

def create_app(key_hashes):
    app = FastAPI()
    auth = require_key(key_hashes)

    @app.post("/v1/score")
    async def score(payment: Payment, client: str = Depends(auth)):
        value = round(score_payment(payment), 4)
        LOG.append({"client": client, "txn_id": payment.txn_id, "score": value, "model_version": MODEL_VERSION})
        return {"txn_id": payment.txn_id, "score": value, "review": value >= ALERT_THRESHOLD, "model_version": MODEL_VERSION}

    @app.get("/v1/log")
    async def log(client: str = Depends(auth)):
        return [entry for entry in LOG if entry["client"] == client]

    return app

@@tests
import hashlib
import httpx

KEY, OTHER = "analyst-key", "other-team-key"
HASHES = {hashlib.sha256(k.encode()).hexdigest() for k in (KEY, OTHER)}
GOOD = {"txn_id": "t1", "amount_pence": 45000, "channel": "online", "new_device": True,
        "country_mismatch": True, "txns_last_24h": 4}

async def call(method, path, key=KEY, body=None):
    app = create_app(HASHES)
    headers = {"X-API-Key": key} if key else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        return await c.request(method, path, headers=headers, json=body)

async def test_scores_and_versions():
    """A valid payment gets a score, a review decision and the model version"""
    LOG.clear()
    r = await call("POST", "/v1/score", body=GOOD)
    assert r.status_code == 200
    body = r.json()
    assert body["txn_id"] == "t1" and body["model_version"] == MODEL_VERSION
    assert 0.0 <= body["score"] <= 1.0 and body["review"] is True
    calm = {**GOOD, "txn_id": "t2", "amount_pence": 1200, "channel": "contactless", "new_device": False,
            "country_mismatch": False, "txns_last_24h": 1}
    r = await call("POST", "/v1/score", body=calm)
    assert r.json()["review"] is False

async def test_needs_a_key():
    """No key or a wrong key gets 401, and nothing is logged"""
    LOG.clear()
    assert (await call("POST", "/v1/score", key=None, body=GOOD)).status_code == 401
    assert (await call("POST", "/v1/score", key="guess", body=GOOD)).status_code == 401
    assert (await call("GET", "/v1/log", key=None)).status_code == 401
    assert LOG == []

async def test_validation():
    """Bad inputs get 422"""
    for bad in [{**GOOD, "amount_pence": 0}, {**GOOD, "channel": "cheque"}, {**GOOD, "txn_id": ""},
                {**GOOD, "txns_last_24h": -1}, {k: v for k, v in GOOD.items() if k != "new_device"},
                {**GOOD, "amount_pence": "lots"}]:
        assert (await call("POST", "/v1/score", body=bad)).status_code == 422, bad

async def test_each_key_sees_its_own_log():
    """The log records every prediction, and each caller sees only theirs"""
    LOG.clear()
    await call("POST", "/v1/score", body=GOOD)
    await call("POST", "/v1/score", key=OTHER, body={**GOOD, "txn_id": "x9"})
    await call("POST", "/v1/score", body={**GOOD, "txn_id": "t3"})
    mine = (await call("GET", "/v1/log")).json()
    assert [e["txn_id"] for e in mine] == ["t1", "t3"]
    assert all(e["model_version"] == MODEL_VERSION and "score" in e for e in mine)
    theirs = (await call("GET", "/v1/log", key=OTHER)).json()
    assert [e["txn_id"] for e in theirs] == ["x9"]

@@hint
Define a `Payment` model with `Field(min_length=1)`, `Field(ge=1)`, `Literal[...]` and `Field(ge=0, le=1000)`. Inside `create_app`, make `auth = require_key(key_hashes)` and add `client: str = Depends(auth)` to both endpoints.
:::

:::exercise biz-rubric Check a repository against the rubric
Write `check_repo(files)`, where `files` maps each file's path (with `/` separators, relative to the repository root) to its text. Return the list of failed checks, in this order (an empty list means the repository passes):

1. `"readme"`: `README.md` is missing, or has no line that is exactly `## Results`.
2. `"baseline"`: the README's Results section (from `## Results` to the next line starting `## `, or the end) doesn't mention the word "baseline", in any case. Skip this check if `"readme"` failed.
3. `"limitations"`: the README has no line that is exactly `## Limitations`. Skip if `README.md` is missing.
4. `"model card"`: `MODEL_CARD.md` is missing, or lacks any of the lines `## Intended use`, `## Evaluation`, `## Limitations`.
5. `"tests"`: no file whose path starts with `tests/` and whose file name starts with `test_` and ends with `.py`.
6. `"lockfile"`: there's no `uv.lock`, and no `requirements.txt` in which every non-blank line that isn't a comment (`#`) contains `==`.
7. `"secrets"`: any file is named exactly `.env` (in any folder). `.env.example` is fine.
8. `"ci"`: no file under `.github/workflows/` ending in `.yml` or `.yaml`.

@@starter
def check_repo(files):
    failures = []
    if "README.md" not in files:
        failures.append("readme")
    return failures

@@solution
def check_repo(files):
    failures = []
    readme = files.get("README.md")
    lines = readme.splitlines() if readme is not None else []
    if readme is None or "## Results" not in lines:
        failures.append("readme")
    else:
        start = lines.index("## Results") + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
        if "baseline" not in "\n".join(lines[start:end]).lower():
            failures.append("baseline")
    if readme is not None and "## Limitations" not in lines:
        failures.append("limitations")
    card = files.get("MODEL_CARD.md")
    card_lines = card.splitlines() if card is not None else []
    if card is None or not all(h in card_lines for h in ["## Intended use", "## Evaluation", "## Limitations"]):
        failures.append("model card")
    if not any(p.startswith("tests/") and p.rsplit("/", 1)[-1].startswith("test_") and p.endswith(".py") for p in files):
        failures.append("tests")
    requirements = files.get("requirements.txt")
    pinned = requirements is not None and all(
        "==" in line for line in (l.strip() for l in requirements.splitlines()) if line and not line.startswith("#"))
    if "uv.lock" not in files and not pinned:
        failures.append("lockfile")
    if any(p.rsplit("/", 1)[-1] == ".env" for p in files):
        failures.append("secrets")
    if not any(p.startswith(".github/workflows/") and p.endswith((".yml", ".yaml")) for p in files):
        failures.append("ci")
    return failures

@@tests
GOOD = {
    "README.md": "# Fraud review queue\n\n## Results\n| Ranking | Cost |\n| Red-flag Baseline | £5,846 |\n\n## Limitations\nSynthetic data.\n",
    "MODEL_CARD.md": "# Model card\n## Intended use\nRanking.\n## Evaluation\nMay-June.\n## Limitations\nShift in May.\n",
    "tests/test_features.py": "def test_x(): pass\n",
    "uv.lock": "version = 1\n",
    ".env.example": "API_KEY_HASHES=\n",
    ".github/workflows/ci.yml": "name: ci\n",
    "src/fraud/api.py": "",
}

def without(*paths, **changes):
    files = {p: t for p, t in GOOD.items() if p not in paths}
    files.update({k.replace("__", "/").replace("_DOT_", "."): v for k, v in changes.items()})
    return files

def test_good_repo():
    """A complete repository passes"""
    assert check_repo(GOOD) == []

def test_missing_readme():
    """No README: readme fails, and the checks that need it are skipped"""
    assert check_repo(without("README.md")) == ["readme"]

def test_baseline_must_be_in_results():
    """Mentioning a baseline elsewhere doesn't count"""
    readme = "# X\nWe beat the baseline.\n## Results\nCost £3,629.\n## Limitations\nSome.\n"
    assert check_repo({**GOOD, "README.md": readme}) == ["baseline"]

def test_limitations_and_card():
    """Missing sections in the README and the model card"""
    readme = "# X\n## Results\nbaseline 1.0\n"
    card = "# Model card\n## Intended use\nRanking.\n## Limitations\nSome.\n"
    assert check_repo({**GOOD, "README.md": readme, "MODEL_CARD.md": card}) == ["limitations", "model card"]

def test_tests_lockfile_secrets_ci():
    """The engineering checks"""
    files = without("tests/test_features.py", "uv.lock", ".github/workflows/ci.yml")
    files["tests/helpers.py"] = ""
    files["requirements.txt"] = "# pinned\nscikit-learn==1.8.0\nfastapi>=0.115\n"
    files["config/.env"] = "API_KEY=abc\n"
    assert check_repo(files) == ["tests", "lockfile", "secrets", "ci"]

def test_pinned_requirements_count():
    """A fully pinned requirements.txt is an acceptable lock, and .yaml workflows count"""
    files = without("uv.lock", ".github/workflows/ci.yml")
    files["requirements.txt"] = "scikit-learn==1.8.0\n\n# comment\nfastapi==0.128.0\n"
    files[".github/workflows/tests.yaml"] = "name: tests\n"
    assert check_repo(files) == []

@@hint
Work with `readme.splitlines()`. For the Results section, find the index of `"## Results"`, then the next line that starts with `"## "`, and search the lines between them.
:::

## The repository rubric

Reviewers in interviews look for the same things whichever track you chose. This is the rubric; the last exercise automated the parts a script can check.

| Area | What a strong repository has |
| --- | --- |
| **README** | The decision and the result in the first screen; a results table with the baseline, the model and an interval; the cost assumptions; how to run it in three commands; limitations |
| **Evaluation** | A time-based split, labels as known at the time, the test period used once, intervals (bootstrap over days or weeks, not rows, when days are correlated), slices that matter |
| **Code** | A package (`src/` or a named folder), feature code shared by training and serving, tests for features, costs and the API, a lock file, no secrets |
| **API** | Validated inputs, a key, the model version in every response, a prediction log each caller can read only their own part of |
| **Release** | CI that runs the tests and a gate ([Shipping models safely](/learn/capstone/shipping-models-safely)); a registered model version with its data snapshot and metrics; a rollback that's one command |
| **Monitoring** | Label-free checks (score or confidence distribution with a resampled PSI threshold, alert or auto-route rate, bias) and delayed-label performance on matured periods |
| **Model card** | Intended use and out-of-scope uses, training data and its period, evaluation with baselines, known failure cases, who checked it |

To run the automated checks on your own repository, save the `check_repo` function from the exercise in a file `check_repo.py` at the repository's root, add this at the bottom, and run `uv run python check_repo.py` (or `python check_repo.py`). It's static here because it reads your disk:

```python static
import sys
from pathlib import Path

if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    files = {}
    for path in root.rglob("*"):
        if path.is_file() and ".git" not in path.parts and ".venv" not in path.parts and path.stat().st_size < 1_000_000:
            files[path.relative_to(root).as_posix()] = path.read_text(errors="ignore")
    failures = check_repo(files)
    print("rubric: all automated checks pass" if not failures else "rubric failures: " + ", ".join(failures))
    sys.exit(1 if failures else 0)
```

Because it exits with status 1 on any failure, you can add it to your CI workflow as one more step, and the badge on your README will say whether the repository still meets the bar. The checks a script can't make (are the intervals honest, is the cost assumption sensible, would you trust the model card) are what a reviewer reads for. Ask someone to review it as if they were hiring.

## Suggested plan

| Week | Milestone |
| --- | --- |
| 1 | Design doc ([Designing an ML system](/learn/capstone/ml-system-design)): the decision, the costs, the split, the baseline. The starter cell running locally in your own package. |
| 2 | A model that beats the baseline on validation; cost curves; slices; the test period run once, and written up. |
| 3 | The API with tests, a Dockerfile, CI with a gate; a registered model version. |
| 4 | Monitoring checks, the model card, the README, the rubric passing; a review from someone else, and fixes. |

## What's next

Whichever capstone you built, the next step is showing it well. [Presenting your work: portfolio, README and model card](/learn/capstone/presenting-your-work) covers the README, the model card and the report.
