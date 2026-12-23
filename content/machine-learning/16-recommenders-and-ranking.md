---
title: Recommenders and ranking
summary: Recommend products from purchase data. Popularity baselines, item-item similarity, matrix factorisation with SVD and implicit-feedback ALS, ranking metrics (precision and recall at k, NDCG, MAP), splitting by time, cold start, and the feedback loops recommenders create.
minutes: 70
kind: lesson
---

The online homeware shop wants two things on its website: a "you might also like" row on each product page, and a "picked for you" row on the home page for signed-in customers. Both are **recommenders**: given what we know about a customer or a basket, order the 92 products so the ones they're most likely to want come first.

That's a different job from the classifiers so far. The output is a **ranked list**, only the top few positions are ever seen, and the data is just what people bought, with no record of what they looked at and didn't want. In [Project: commerce and operations](/learn/data-analysis/project-commerce-and-operations) you found pairs of products bought together far more often than chance. This lesson turns that idea into recommenders, and measures them honestly.

## Implicit feedback

Streaming services and shops rarely have ratings. They have **implicit feedback**: purchases, plays, clicks, time spent. It's plentiful but one-sided. A purchase is evidence of interest; *not* buying something means very little, because the customer may never have seen it. Treat "not bought" as "unknown, probably not interested", not as a dislike.

Build the customer-by-product matrix from orders placed before 2025; 2025 is held back to test on:

```python
import numpy as np
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
items = pd.read_csv("data/order_items.csv")
lines = items[items["quantity"] > 0].merge(orders.loc[orders["status"] != "cancelled", ["order_id", "customer_id", "order_ts"]])
train = lines[lines["order_ts"] < "2025-01-01"]

matrix = pd.crosstab(train["customer_id"], train["product_id"]).clip(upper=1)    # 1 = bought at least once
print(f"{matrix.shape[0]:,} customers x {matrix.shape[1]} products, {matrix.to_numpy().mean():.1%} of cells are 1")
per_customer = matrix.sum(axis=1)
print("products bought per customer:", per_customer.describe()[["50%", "mean", "max"]].to_dict())
popularity = matrix.sum().sort_values(ascending=False)
print(f"top 10 products account for {popularity.head(10).sum() / popularity.sum():.0%} of purchases")
```

About 4% of the matrix is filled, and the median customer has bought two different products. That's typical (big shops are far sparser) and it's the main thing that makes recommendation hard: for most customers there's very little to go on.

## Ranking metrics

A recommender is judged on the top of its list. For one customer, let the **relevant** items be the ones they actually went on to buy:

- **Precision at k**: the share of the top k that are relevant.
- **Recall at k**: the share of the relevant items that made the top k.
- **Hit rate at k**: 1 if any relevant item is in the top k (handy when there's one right answer).
- **NDCG at k** (normalised discounted cumulative gain): position matters. A hit at rank $i$ is worth $1/\log_2(i + 1)$, so rank 1 counts 1, rank 2 counts 0.63, rank 10 counts 0.29. Sum them (the DCG) and divide by the best possible DCG for that customer, so 1 is a perfect ordering.
- **Average precision** (and its mean over customers, **MAP**): the average of precision at each rank where a relevant item appears.

Average each over customers. A worked example:

```python
import numpy as np

recommended = ["mug", "teapot", "candle", "tea caddy", "apron"]
relevant = {"tea caddy", "teapot"}
k = 5

hits = np.array([item in relevant for item in recommended[:k]])
precision = hits.mean()
recall = hits.sum() / len(relevant)
dcg = np.sum(hits / np.log2(np.arange(2, k + 2)))
ideal = np.sum(1 / np.log2(np.arange(2, min(len(relevant), k) + 2)))
average_precision = np.mean([hits[: i + 1].mean() for i in np.flatnonzero(hits)])
print(f"precision@5 {precision:.2f}, recall@5 {recall:.2f}, NDCG@5 {dcg / ideal:.3f}, AP {average_precision:.3f}")
```

Both relevant items are in the top five, so recall is perfect, but they're at ranks 2 and 4, so NDCG and AP are well below 1. Swap them up to ranks 1 and 2 and both would be 1.

## Split by time

Recommenders predict what people will do *next*, so evaluate them that way: train on everything before a date, and test on what each customer bought after it. A random split of purchases lets the model see a customer's March order while "predicting" their February one, and hides the effect of seasons and new products. One more rule: don't count it as success to recommend something the customer already owns (unless repeat purchases are the point, as in groceries), so remove their past purchases from every list.

## Popularity is a strong baseline

The simplest recommender shows everyone the best-sellers. Which best-sellers depends on the window, and the calendar matters:

```python
import numpy as np
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
items = pd.read_csv("data/order_items.csv")
lines = items[items["quantity"] > 0].merge(orders.loc[orders["status"] != "cancelled", ["order_id", "customer_id", "order_ts"]])
train, test = lines[lines["order_ts"] < "2025-01-01"], lines[lines["order_ts"] >= "2025-01-01"]
bought = pd.crosstab(train["customer_id"], train["product_id"]).clip(upper=1)
products = bought.columns.to_numpy()

# who to test on: customers we know, and the products they bought in 2025 that were new to them
truth = {}
for customer, group in test.groupby("customer_id"):
    if customer in bought.index:
        new = set(group["product_id"]) - set(products[bought.loc[customer].to_numpy() > 0])
        if new:
            truth[customer] = new
print(f"{len(truth)} customers to test on, buying {np.mean([len(v) for v in truth.values()]):.1f} new products each on average")

def evaluate(score_for, k=10):
    precision, recall, ndcg = [], [], []
    for customer, relevant in truth.items():
        scores = np.array(score_for(customer), dtype=float)
        scores[bought.loc[customer].to_numpy() > 0] = -np.inf            # don't recommend what they own
        top = products[np.argsort(-scores, kind="stable")[:k]]
        hits = np.array([p in relevant for p in top])
        precision.append(hits.mean())
        recall.append(hits.sum() / len(relevant))
        ideal = np.sum(1 / np.log2(np.arange(2, min(len(relevant), k) + 2)))
        ndcg.append(np.sum(hits / np.log2(np.arange(2, k + 2))) / ideal)
    return f"precision@{k} {np.mean(precision):.3f}, recall@{k} {np.mean(recall):.3f}, NDCG@{k} {np.mean(ndcg):.3f}"

def counts(rows):
    return rows["product_id"].value_counts().reindex(products, fill_value=0).to_numpy()

all_time = counts(train)
last_90_days = counts(train[train["order_ts"] >= "2024-10-03"])
same_season_last_year = counts(train[(train["order_ts"] >= "2024-01-01") & (train["order_ts"] < "2024-07-01")])
print("random order:              ", evaluate(lambda c: np.random.default_rng(c).random(len(products))))
print("popular, all time:         ", evaluate(lambda c: all_time))
print("popular, last 90 days:     ", evaluate(lambda c: last_90_days))
print("popular, Jan-Jun last year:", evaluate(lambda c: same_season_last_year))
```

Popularity is between two and three times better than a random order, and the window matters: the last 90 days before January are the Christmas peak, full of toys and gifts, which is a poor guide to what people buy from January to June. Last year's first half (with its spring garden sales) does a little better on NDCG. Any personalised model has to beat these numbers to earn its complexity.

## Item-item similarity

For the product page, the question is "people who bought this also bought...". Measure how similar two products are by the customers (or baskets) they share. With each product as a column of 0s and 1s, **cosine similarity** is

$$
\text{sim}(i, j) = \frac{\text{baskets with both}}{\sqrt{\text{baskets with } i} \times \sqrt{\text{baskets with } j}}
$$

which, unlike a raw count, doesn't simply favour the best-sellers. To recommend for a basket, add up each candidate's similarity to the items already in it.

Test it on **basket completion**: for every 2025 order with at least two products, hide one, give the rest to the recommender, and see whether the hidden product appears in the top five.

```python
import numpy as np
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
items = pd.read_csv("data/order_items.csv")
names = pd.read_csv("data/products.csv").set_index("product_id")["product_name"]
lines = items[items["quantity"] > 0].merge(orders.loc[orders["status"] != "cancelled", ["order_id", "order_ts"]])
train, test = lines[lines["order_ts"] < "2025-01-01"], lines[lines["order_ts"] >= "2025-01-01"]

baskets = pd.crosstab(train["order_id"], train["product_id"]).clip(upper=1)
products = baskets.columns.to_numpy()
B = baskets.to_numpy(dtype=float)
norms = np.sqrt(B.sum(axis=0))
similarity = (B.T @ B) / np.outer(norms, norms)
np.fill_diagonal(similarity, 0)
position = {p: i for i, p in enumerate(products)}

cafetiere = position[names[names == "Cafetiere"].index[0]]
top = np.argsort(-similarity[cafetiere])[:4]
print("similar to Cafetiere:", [(names[products[j]], round(float(similarity[cafetiere, j]), 2)) for j in top])

popularity = B.sum(axis=0)
test_baskets = [sorted(set(g)) for _, g in test.groupby("order_id")["product_id"] if g.nunique() >= 2]
for name, score in [("popularity", lambda q: popularity), ("item-item cosine", lambda q: similarity[q].sum(axis=0))]:
    hits, ndcg = [], []
    for basket in test_baskets:
        hidden, query = basket[0], [position[p] for p in basket[1:]]
        scores = np.array(score(query), dtype=float)
        scores[query] = -np.inf
        top5 = list(np.argsort(-scores, kind="stable")[:5])
        hit = position[hidden] in top5
        hits.append(hit)
        ndcg.append(1 / np.log2(top5.index(position[hidden]) + 2) if hit else 0.0)
    print(f"{name:>16}: hit rate@5 {np.mean(hits):.3f}, NDCG@5 {np.mean(ndcg):.3f} over {len(test_baskets):,} baskets")
```

Here item-item similarity wins by a mile: the hidden product is in the top five about half the time, against about one in nine for best-sellers. Baskets have strong structure (grinders go with cafetieres, puzzle mats with jigsaws), and similarity captures it directly. It's also explainable ("because you're buying a cafetiere") and cheap: the similarity matrix is computed once, offline. Item-item similarity powered Amazon's early recommendations for exactly these reasons.

## Matrix factorisation

For the home page, the input is a customer's whole history. **Matrix factorisation** compresses the customer-by-product matrix $R$ into two thin matrices: a vector of $f$ numbers for each customer, and one for each product, such that their dot product approximates the customer's interest:

$$
R \approx X Y^\top, \qquad \text{interest}(u, i) \approx x_u \cdot y_i
$$

The $f$ dimensions are **latent factors**: learned directions such as "kitchen versus garden" or "gift buyer", which nobody labelled. The simplest version is the truncated SVD you met in [Eigenvectors, SVD and PCA](/learn/math-for-ml/eigenvectors-svd-and-pca): keep the top $f$ singular values and vectors, and the reconstructed matrix gives every customer a score for every product, including ones they haven't bought.

SVD treats every 0 as a confident "no", which is wrong for implicit data. **Implicit ALS** (alternating least squares, Hu, Koren and Volinsky 2008) fixes that: every cell has a *preference* $p_{ui}$ (1 if bought, else 0) and a *confidence* $c_{ui} = 1 + \alpha \times \text{(times bought)}$, so purchases count a lot and non-purchases a little. It minimises

$$
\sum_{u,i} c_{ui}\,(p_{ui} - x_u \cdot y_i)^2 + \lambda \left( \sum_u \lVert x_u \rVert^2 + \sum_i \lVert y_i \rVert^2 \right)
$$

by alternating: fix the product vectors and each customer's best vector is a small weighted least-squares problem, $x_u = (Y^\top C_u Y + \lambda I)^{-1} Y^\top C_u p_u$; then fix the customers and solve for each product the same way.

```python
import numpy as np
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
items = pd.read_csv("data/order_items.csv")
lines = items[items["quantity"] > 0].merge(orders.loc[orders["status"] != "cancelled", ["order_id", "customer_id", "order_ts"]])
train, test = lines[lines["order_ts"] < "2025-01-01"], lines[lines["order_ts"] >= "2025-01-01"]
counts = pd.crosstab(train["customer_id"], train["product_id"])
customers, products = counts.index, counts.columns.to_numpy()
C = counts.to_numpy(dtype=float)
P = (C > 0).astype(float)

def implicit_als(P, C, factors=16, lam=0.1, alpha=20, iterations=8, seed=0):
    rng = np.random.default_rng(seed)
    X = rng.normal(0, 0.1, (P.shape[0], factors))
    Y = rng.normal(0, 0.1, (P.shape[1], factors))
    confidence = 1 + alpha * C
    eye = lam * np.eye(factors)
    for _ in range(iterations):
        YtY = Y.T @ Y
        for u in range(P.shape[0]):                     # YtY + Y'(C_u - I)Y is Y'C_uY, computed cheaply
            c = confidence[u]
            X[u] = np.linalg.solve(YtY + (Y.T * (c - 1)) @ Y + eye, (Y.T * c) @ P[u])
        XtX = X.T @ X
        for i in range(P.shape[1]):
            c = confidence[:, i]
            Y[i] = np.linalg.solve(XtX + (X.T * (c - 1)) @ X + eye, (X.T * c) @ P[:, i])
    return X, Y

X, Y = implicit_als(P, C)
U, s, Vt = np.linalg.svd(P, full_matrices=False)
svd_scores = (U[:, :5] * s[:5]) @ Vt[:5]

truth = {}
for customer, group in test.groupby("customer_id"):
    if customer in customers:
        row = customers.get_loc(customer)
        new = set(group["product_id"]) - set(products[P[row] > 0])
        if new:
            truth[row] = new

def recall_and_ndcg(scores_for, k=10):
    recall, ndcg = [], []
    for row, relevant in truth.items():
        scores = np.array(scores_for(row), dtype=float)
        scores[P[row] > 0] = -np.inf
        hits = np.array([p in relevant for p in products[np.argsort(-scores, kind="stable")[:k]]])
        recall.append(hits.sum() / len(relevant))
        ndcg.append(np.sum(hits / np.log2(np.arange(2, k + 2))) / np.sum(1 / np.log2(np.arange(2, min(len(relevant), k) + 2))))
    return f"recall@{k} {np.mean(recall):.3f}, NDCG@{k} {np.mean(ndcg):.3f}"

popular = P.sum(axis=0)
print("popularity, all time:", recall_and_ndcg(lambda r: popular))
print("SVD, 5 factors:      ", recall_and_ndcg(lambda r: svd_scores[r]))
print("implicit ALS, 16:    ", recall_and_ndcg(lambda r: X[r] @ Y.T))
```

An honest, and very common, result: on this data neither factorisation beats plain popularity at predicting next season's purchases. Most customers have one or two orders, so there's little personal signal to learn, and what people buy next from a homeware shop depends more on the season than on what they bought before. Factorisation shines with dense histories: music and video streaming, news, groceries, where each person has hundreds of interactions. The fix here isn't a cleverer algorithm; it's to blend in what works (popularity in the current season, item similarity to the last basket) and to personalise only where there's enough history.

:::tip Libraries
For real catalogues, use a library: `implicit` (fast ALS and related methods, on CPU or GPU), `LightFM` (factorisation that can also use product and customer features), or the recommender tooling in your platform. Run them locally; they aren't available in the browser. Large systems are usually **two-stage**: a cheap **retrieval** step (similarity, factorisation, or embeddings with an approximate nearest-neighbour index) picks a few hundred candidates from millions, and a **ranking** model (often gradient boosting with many features: price, recency, stock, the customer's segment) orders them.
:::

## Cold start

New customers have no history, and new products have no buyers, so neither similarity nor factorisation can say anything about them. The **cold start** problem has standard answers:

- **New customers**: start with popularity in the current season, or by acquisition channel and region; use the first basket as soon as it exists (item-item works from one product); ask a question or two at sign-up if it's worth the friction.
- **New products**: use **content features** (category, price, description) to place them next to similar products, or give them guaranteed exposure for a while to collect data.
- **Returning after a long gap**: old history may describe a different person; weight recent behaviour more.

## Recommenders change the data they learn from

A recommender isn't a passive forecast. Customers mostly buy what they're shown, so the products you recommend get more purchases, which makes them look more popular, which gets them recommended more. Here's that loop in a toy simulation:

```python
import numpy as np

def simulate(seed, recommend):
    """A year of weekly sales for 30 products with similar appeal. Five are shown on the home page each week."""
    rng = np.random.default_rng(seed)
    appeal = rng.uniform(0.5, 1.5, 30)
    sales = np.zeros(30)
    for week in range(52):
        if recommend:
            shown = np.argsort(-(sales + rng.random(30)))[:5]     # the five best-sellers so far (random tie-break)
        else:
            shown = rng.choice(30, 5, replace=False)             # five at random: pure exploration
        chance = 0.02 * appeal
        chance[shown] *= 6                                       # being shown makes a purchase far more likely
        sales += rng.poisson(chance * 100)
    best_sellers, most_appealing = set(np.argsort(-sales)[:5]), set(np.argsort(-appeal)[:5])
    return len(best_sellers & most_appealing), np.sort(sales)[-5:].sum() / sales.sum()

for recommend, name in [(True, "show the best-sellers"), (False, "show five at random")]:
    results = np.array([simulate(seed, recommend) for seed in range(200)])
    print(f"{name:>21}: of the 5 best-sellers, {results[:, 0].mean():.1f} are among the 5 most appealing; "
          f"they take {results[:, 1].mean():.0%} of sales")
```

Averaged over 200 simulated years: when the home page shows the best-sellers, the top five sellers take over half of all sales, yet on average only about one of them is among the five products customers would actually like most. Whichever products happened to lead early kept the spotlight. Showing products at random is a terrible shop window, but it finds about three of the five. Real systems sit between the two. Effects like this include popularity bias, **position bias** (people click the first slot because it's first), filter bubbles, and offline evaluations that reward copying the old recommender, because the logged data only shows what it chose to display.

Practical defences: keep some **exploration** (a few slots for less-shown items, or randomised order for a small share of traffic); log what was *shown*, not just what was bought, so you can correct for exposure; cap how often one item appears; and judge changes with online A/B tests ([Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests)) on the metric that matters (revenue, retention, satisfaction), because offline ranking metrics only approximate it.

## Common mistakes

- **Random splits.** Split by time, and remove items the customer already has (unless repeats are the goal).
- **No baseline.** Popularity, ideally seasonal, is the bar. Report it next to every model.
- **Treating "not bought" as "disliked".** Implicit zeros are mostly "never saw it".
- **Judging on all positions.** Only the top few are seen; use metrics at k.
- **Forgetting cold start.** Check what new customers and new products get.
- **Trusting offline gains blindly.** Feedback loops and position bias make logged data favour the old system; confirm with an experiment.

## How it's done at work

E-commerce, streaming, news, job sites and app stores all run recommenders, usually as several components: similarity-based "related items", a personalised retrieval stage, a ranking model, and business rules (stock, margin, diversity, no repeats). Teams iterate offline on time-split data with metrics at k, then A/B test anything promising. Reviewers ask: what's the popularity baseline on the same split? How were already-owned items handled? What do new customers and new products see? How much of the catalogue gets recommended at all (coverage)? Is there exploration, and is the logging good enough to evaluate the next model fairly?

## Practice

:::exercise rec-ndcg NDCG at k
Write `ndcg_at_k(recommended, relevant, k)`:

- `recommended` is a list of item ids in ranked order; `relevant` is a set of the items the user actually wanted
- DCG is the sum over the top `k` positions of `1 / log2(rank + 1)` for each relevant item, with ranks starting at 1
- the ideal DCG is the DCG of a list with all the relevant items first (as many as fit in `k`)
- return DCG divided by ideal DCG as a float, or `0.0` if `relevant` is empty

@@starter
import numpy as np

def ndcg_at_k(recommended, relevant, k):
    return 0.0

@@solution
import numpy as np

def ndcg_at_k(recommended, relevant, k):
    if not relevant:
        return 0.0
    dcg = sum(1 / np.log2(rank + 1) for rank, item in enumerate(recommended[:k], start=1) if item in relevant)
    ideal = sum(1 / np.log2(rank + 1) for rank in range(1, min(len(relevant), k) + 1))
    return float(dcg / ideal)

@@tests
import numpy as np

def test_perfect():
    """Relevant items first gives 1"""
    assert np.isclose(ndcg_at_k(["a", "b", "c"], {"a", "b"}, 3), 1.0)

def test_position_matters():
    """A hit at rank 2 is worth 1/log2(3)"""
    assert np.isclose(ndcg_at_k(["x", "a", "y"], {"a"}, 3), 1 / np.log2(3))

def test_cut_at_k():
    """Hits after position k don't count, and the ideal is capped at k"""
    assert ndcg_at_k(["x", "y", "a"], {"a"}, 2) == 0.0
    expected = (1 + 1 / np.log2(3)) / (1 + 1 / np.log2(3))
    assert np.isclose(ndcg_at_k(["a", "b", "c"], {"a", "b", "c", "d"}, 2), expected)

def test_empty():
    """No relevant items gives 0"""
    assert ndcg_at_k(["a"], set(), 5) == 0.0
:::

:::exercise rec-item-item Similar items
`B` is a 2D NumPy array of 0s and 1s: one row per basket, one column per product.

Write `cosine_item_similarity(B)` returning the product-by-product cosine similarity matrix (shared baskets divided by the product of the square roots of each product's basket count), with the **diagonal set to 0**. Products that appear in no basket should have similarity 0 to everything (avoid dividing by zero).

Then write `top_similar(B, item, k)` returning the column indices of the `k` most similar products to column `item`, most similar first, never including `item` itself (break ties by lower index: use `np.argsort(-row, kind="stable")`).

@@starter
import numpy as np

def cosine_item_similarity(B):
    return np.zeros((B.shape[1], B.shape[1]))

def top_similar(B, item, k):
    return []

@@solution
import numpy as np

def cosine_item_similarity(B):
    B = np.asarray(B, dtype=float)
    norms = np.sqrt(B.sum(axis=0))
    norms[norms == 0] = 1.0
    sim = (B.T @ B) / np.outer(norms, norms)
    np.fill_diagonal(sim, 0.0)
    return sim

def top_similar(B, item, k):
    row = cosine_item_similarity(B)[item].copy()
    row[item] = -np.inf
    return [int(j) for j in np.argsort(-row, kind="stable")[:k]]

@@tests
import numpy as np

B = np.array([
    [1, 1, 0, 0],
    [1, 1, 0, 0],
    [1, 0, 1, 0],
    [0, 0, 1, 0],
])

def test_values():
    """Cosine of products 0 and 1: 2 shared baskets / sqrt(3 * 2)"""
    sim = cosine_item_similarity(B)
    assert np.isclose(sim[0, 1], 2 / np.sqrt(6))
    assert np.isclose(sim[0, 2], 1 / np.sqrt(6))
    assert np.allclose(np.diag(sim), 0) and np.allclose(sim, sim.T)

def test_unused_product():
    """A product in no basket has similarity 0, not NaN"""
    sim = cosine_item_similarity(B)
    assert np.allclose(sim[:, 3], 0) and not np.isnan(sim).any()

def test_top_similar():
    """Product 0's closest neighbour is product 1, then product 2"""
    assert top_similar(B, 0, 2) == [1, 2]
    assert top_similar(B, 0, 3) == [1, 2, 3]
:::

:::exercise rec-als One ALS step
In implicit ALS, with the product vectors `Y` fixed (one row per product, `f` columns), the best vector for one customer is

$$
x_u = (Y^\top C_u Y + \lambda I)^{-1}\, Y^\top C_u\, p_u
$$

where `p_u` is the customer's 0/1 preference for each product and `C_u` is a diagonal matrix of their confidences `c_u` (one per product).

Write `als_user_step(Y, c_u, p_u, lam)` that returns `x_u` as a 1D NumPy array. Use `np.linalg.solve` rather than inverting the matrix.

@@starter
import numpy as np

def als_user_step(Y, c_u, p_u, lam):
    return np.zeros(Y.shape[1])

@@solution
import numpy as np

def als_user_step(Y, c_u, p_u, lam):
    Y, c_u, p_u = np.asarray(Y, float), np.asarray(c_u, float), np.asarray(p_u, float)
    A = Y.T @ (c_u[:, None] * Y) + lam * np.eye(Y.shape[1])
    b = Y.T @ (c_u * p_u)
    return np.linalg.solve(A, b)

@@tests
import numpy as np

def setup():
    rng = np.random.default_rng(0)
    Y = rng.normal(size=(12, 3))
    p = (rng.random(12) < 0.3).astype(float)
    c = 1 + 20 * p
    return Y, c, p

def test_matches_formula():
    """Matches the closed-form solution"""
    Y, c, p = setup()
    expected = np.linalg.inv(Y.T @ np.diag(c) @ Y + 0.1 * np.eye(3)) @ Y.T @ np.diag(c) @ p
    assert np.allclose(als_user_step(Y, c, p, 0.1), expected)

def test_minimises_loss():
    """The gradient of the weighted, regularised loss is zero at the answer"""
    Y, c, p = setup()
    x = als_user_step(Y, c, p, 0.5)
    gradient = -2 * Y.T @ (c * (p - Y @ x)) + 2 * 0.5 * x
    assert np.allclose(gradient, 0, atol=1e-8)

def test_bought_items_score_higher():
    """With high confidence on purchases, bought items score above the rest on average"""
    Y, c, p = setup()
    scores = Y @ als_user_step(Y, c, p, 0.1)
    assert scores[p == 1].mean() > scores[p == 0].mean()
:::

:::quiz rec-quiz Check your judgement
? Your matrix-factorisation model scores NDCG@10 of 0.12 on a random split of purchases, and popularity scores 0.15 on a time split. What can you conclude?
- [x] Nothing yet: evaluate both on the same time split before comparing
- [ ] Factorisation is worse
- [ ] Factorisation is better because random splits are harder
> Comparisons only mean something on the same split, and recommenders should be judged on future behaviour.

? Why treat a 0 in a purchase matrix as "unknown" rather than "disliked"?
- [x] Most zeros are products the customer never saw, not products they rejected
- [ ] Zeros are always missing data errors
- [ ] Customers dislike most products
> That's the reason implicit ALS gives zeros low confidence.

? On the product page, item-item similarity hits the hidden basket item half the time, but on the home page it loses to popularity. Is that a contradiction?
- [x] No: baskets have strong pairwise structure, while next season's purchases depend more on season than on past items
- [ ] Yes: one of the evaluations must be wrong
- [ ] Yes: item-item should win everywhere
> Different tasks, different signals.

? A new product launched yesterday never appears in recommendations. Why, and what helps?
- [x] Cold start: no one has bought it, so similarity and factorisation can't score it; use content features or give it some guaranteed exposure
- [ ] It's a bug in the ranking metric
- [ ] Retrain the model daily and it will fix itself
> Collaborative methods need interactions; new items have none.

? Offline, a new recommender matches the old one's recommendations closely and scores well on logged data. Why might it still not help?
- [x] Logged data only shows what the old system chose to display, so copying it scores well offline; an A/B test is needed
- [ ] Offline metrics are always identical to online results
- [ ] Recommenders can't be tested
> Feedback loops bias logged data towards the existing system.
:::

## What's next

You've now got most of the modern ML toolkit for tables, text and lists. [Project: predict match outcomes](/learn/machine-learning/project-predict-matches) puts the core of it together on one problem, from leak-free features to an honest comparison against the market.
