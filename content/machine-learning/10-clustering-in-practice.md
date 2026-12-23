---
title: Clustering in practice
summary: Customer segmentation done properly. Features and scaling for skewed data, where k-means fails, DBSCAN and HDBSCAN, Gaussian mixtures and BIC, hierarchical clustering, choosing and validating clusters, checking they're stable, and turning them into segments a business can use.
minutes: 70
kind: lesson
---

The online homeware shop from Phase 3 wants to stop sending every customer the same email. The marketing lead asks for "five customer segments" by Friday. You can run `KMeans(n_clusters=5)` in one line, and it will always return five groups, whatever the data looks like. That's the danger. The work is in choosing features that mean something, checking whether the groups are real and stable, and turning them into something a marketing team can act on.

[Unsupervised learning: clustering and PCA](/learn/machine-learning/unsupervised-learning) introduced k-means, the elbow and silhouette scores, and PCA. This lesson is what happens next, on real customer behaviour.

## Building the customer table

Segments should describe behaviour, so build one row per customer from their orders. We'll describe each customer as of 1 January 2025 using only earlier orders, and keep the first half of 2025 aside to check later whether the segments predict anything.

The classic starting point is **RFM**: **recency** (days since the last order), **frequency** (number of orders) and **monetary** value (here, the average order in pounds). Add two more behaviours the shop cares about: how often they use a promotion code, and how much of their spending is on garden products (a seasonal business line).

```python
import numpy as np
import pandas as pd

def customer_table(cutoff="2025-01-01"):
    """One row per customer, using only orders placed before `cutoff`."""
    orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
    items = pd.read_csv("data/order_items.csv").merge(pd.read_csv("data/products.csv")[["product_id", "category"]])
    items["pounds"] = (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]) / 100
    items["garden"] = items["pounds"].where(items["category"] == "Garden", 0)
    baskets = items.groupby("order_id")[["pounds", "garden"]].sum()
    o = orders[(orders["status"] != "cancelled") & (orders["order_ts"] < cutoff)].join(baskets, on="order_id")
    c = o.groupby("customer_id").agg(last=("order_ts", "max"), orders=("order_id", "size"), spend=("pounds", "sum"),
                                      garden=("garden", "sum"), promo_share=("promo_code", lambda s: s.notna().mean()))
    c["recency_days"] = (pd.Timestamp(cutoff) - c["last"]).dt.days
    c["avg_order"] = c["spend"] / c["orders"]
    c["garden_share"] = c["garden"] / c["spend"]
    return c[c["spend"] > 0][["recency_days", "orders", "avg_order", "promo_share", "garden_share"]]

customers = customer_table()
print(f"{len(customers):,} customers")
print(customers.describe(percentiles=[0.5, 0.9, 0.99]).round(2).T)
```

Two things stand out. Frequency and order value are **skewed**: the median customer has one or two orders, the top 1% have far more. And the columns are on wildly different scales: recency runs to hundreds of days, the shares are between 0 and 1.

## Scaling decides what "similar" means

k-means, DBSCAN, hierarchical clustering and Gaussian mixtures all measure distance. Whatever you do to the columns changes what counts as close. Compare three choices:

```python
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

def customer_table(cutoff="2025-01-01"):
    orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
    items = pd.read_csv("data/order_items.csv").merge(pd.read_csv("data/products.csv")[["product_id", "category"]])
    items["pounds"] = (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]) / 100
    items["garden"] = items["pounds"].where(items["category"] == "Garden", 0)
    baskets = items.groupby("order_id")[["pounds", "garden"]].sum()
    o = orders[(orders["status"] != "cancelled") & (orders["order_ts"] < cutoff)].join(baskets, on="order_id")
    c = o.groupby("customer_id").agg(last=("order_ts", "max"), orders=("order_id", "size"), spend=("pounds", "sum"),
                                      garden=("garden", "sum"), promo_share=("promo_code", lambda s: s.notna().mean()))
    c["recency_days"] = (pd.Timestamp(cutoff) - c["last"]).dt.days
    c["avg_order"] = c["spend"] / c["orders"]
    c["garden_share"] = c["garden"] / c["spend"]
    return c[c["spend"] > 0][["recency_days", "orders", "avg_order", "promo_share", "garden_share"]]

customers = customer_table()
logged = customers.assign(orders=np.log(customers["orders"]), avg_order=np.log(customers["avg_order"]))

versions = {
    "raw columns": customers.to_numpy(),
    "standardised": StandardScaler().fit_transform(customers),
    "logged, then standardised": StandardScaler().fit_transform(logged),
}
for name, X in versions.items():
    labels = KMeans(n_clusters=5, n_init=10, random_state=0).fit_predict(X)
    sizes = sorted(np.bincount(labels).tolist(), reverse=True)
    recency = sorted(customers.groupby(labels)["recency_days"].mean().round().astype(int).tolist())
    orders = sorted(customers.groupby(labels)["orders"].mean().round(1).tolist())
    print(f"{name}:\n  sizes {sizes}\n  mean recency by cluster {recency}\n  mean orders by cluster {orders}")
```

On raw columns, recency (measured in hundreds of days) is almost the only thing k-means sees: the clusters are bands of recency, from 35 to 607 days on average, with similar numbers of orders. Standardising gives every column a say, and the long tail of frequent buyers gets a small cluster of its own, averaging over seven orders. Taking logs of the skewed columns first changes what "far apart" means: one order versus two now counts as much as ten versus twenty, so the frequent-buyer cluster takes in more moderate repeat customers. That's usually the right call for behaviour, where the first repeat order is the big step.

There's no neutral choice. Each column's scale is a statement about how much it should matter. If marketing cares most about recency, it's legitimate to weight it up (multiply the scaled column by 2) and say so.

## Where k-means fails

k-means assumes clusters are round blobs of similar size, because each point goes to the nearest centre. When groups are long, curved, or very different in density, it cuts them in the wrong places:

```python
import matplotlib.pyplot as plt
import numpy as np
from sklearn.cluster import HDBSCAN, KMeans
from sklearn.datasets import make_blobs, make_moons

moons, _ = make_moons(n_samples=400, noise=0.06, random_state=0)
dense, _ = make_blobs(n_samples=[300, 60], centers=[[0, 0], [3, 3]], cluster_std=[0.3, 1.2], random_state=0)

fig, axes = plt.subplots(2, 2, figsize=(8, 6.5))
for row, (name, X) in enumerate([("two moons", moons), ("dense and sparse", dense)]):
    for col, (algo, model) in enumerate([("k-means", KMeans(2, n_init=10, random_state=0)),
                                         ("HDBSCAN", HDBSCAN(min_cluster_size=15, copy=True))]):
        labels = model.fit_predict(X)
        axes[row, col].scatter(X[:, 0], X[:, 1], c=labels, cmap="viridis", s=8)
        axes[row, col].set_title(f"{algo} on {name} (noise points: {np.sum(labels == -1)})", fontsize=9)
fig.tight_layout()
plt.show()
```

k-means splits each moon in half, and lets the big sparse blob steal points from the tight one. **HDBSCAN**, a density-based method, follows the shapes and labels isolated points as **noise** (label −1) instead of forcing them into a group.

## DBSCAN and HDBSCAN: clusters as dense regions

**DBSCAN** grows clusters from points that have at least `min_samples` neighbours within a distance `eps`. Points that are reachable from a dense core join its cluster; the rest are noise. It finds any shape and any number of clusters, but one `eps` has to suit every cluster, which fails when densities differ, and `eps` is hard to choose (a common guide: plot each point's distance to its `min_samples`-th neighbour, sorted, and look for the bend).

**HDBSCAN** (in scikit-learn as `sklearn.cluster.HDBSCAN`) tries every density level and keeps the clusters that persist longest, so the main setting is just `min_cluster_size`: the smallest group you'd care about. On customers:

```python
import numpy as np
import pandas as pd
from sklearn.cluster import HDBSCAN
from sklearn.preprocessing import StandardScaler

def customer_table(cutoff="2025-01-01"):
    orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
    items = pd.read_csv("data/order_items.csv").merge(pd.read_csv("data/products.csv")[["product_id", "category"]])
    items["pounds"] = (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]) / 100
    items["garden"] = items["pounds"].where(items["category"] == "Garden", 0)
    baskets = items.groupby("order_id")[["pounds", "garden"]].sum()
    o = orders[(orders["status"] != "cancelled") & (orders["order_ts"] < cutoff)].join(baskets, on="order_id")
    c = o.groupby("customer_id").agg(last=("order_ts", "max"), orders=("order_id", "size"), spend=("pounds", "sum"),
                                      garden=("garden", "sum"), promo_share=("promo_code", lambda s: s.notna().mean()))
    c["recency_days"] = (pd.Timestamp(cutoff) - c["last"]).dt.days
    c["avg_order"] = c["spend"] / c["orders"]
    c["garden_share"] = c["garden"] / c["spend"]
    return c[c["spend"] > 0][["recency_days", "orders", "avg_order", "promo_share", "garden_share"]]

customers = customer_table()
X = StandardScaler().fit_transform(customers.assign(orders=np.log(customers["orders"]), avg_order=np.log(customers["avg_order"])))

for size in [30, 100, 300]:
    labels = HDBSCAN(min_cluster_size=size, copy=True).fit_predict(X)
    groups = pd.Series(labels[labels >= 0]).value_counts()
    print(f"min_cluster_size={size:>3}: {len(groups)} clusters, sizes {groups.tolist()}, noise {np.mean(labels == -1):.0%}")

labels = HDBSCAN(min_cluster_size=100, copy=True).fit_predict(X)
print(customers.groupby(labels).agg(customers=("orders", "size"), orders=("orders", "mean"),
                                    promo_share=("promo_share", "mean"), garden_share=("garden_share", "mean")).round(2))
```

With `min_cluster_size=100`, a third of customers come out as noise, and two of the three clusters are "exactly one order, no promotion code, no garden products" and "exactly one order, bought with a code". They're dense because those customers share identical values in several columns, not because they're a natural group. Ask for bigger clusters and everything becomes noise. That's a lesson about the data, not a failure of the method. Customer behaviour is mostly a continuum, not separate islands. Density methods are excellent for finding genuinely separate groups (devices on a network, locations, duplicate records) and for flagging oddballs; for carving a continuum into marketing segments, k-means or a mixture model is usually the practical choice.

## Gaussian mixtures: soft clusters and BIC

A **Gaussian mixture model** (GMM) assumes the data comes from k overlapping normal distributions, each with its own centre and shape (covariance), and estimates them by maximum likelihood. Two advantages over k-means: clusters can be elongated or tilted, and each customer gets a **probability** of belonging to each cluster rather than a hard label. Someone with a 50/50 split is a borderline case worth knowing about.

Because it's a likelihood model, you can choose k with the **Bayesian information criterion**: $\text{BIC} = -2 \log L + p \log n$, where $p$ is the number of parameters. Lower is better; the penalty stops it adding components forever.

```python
import numpy as np
import pandas as pd
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import StandardScaler

def customer_table(cutoff="2025-01-01"):
    orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
    items = pd.read_csv("data/order_items.csv").merge(pd.read_csv("data/products.csv")[["product_id", "category"]])
    items["pounds"] = (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]) / 100
    items["garden"] = items["pounds"].where(items["category"] == "Garden", 0)
    baskets = items.groupby("order_id")[["pounds", "garden"]].sum()
    o = orders[(orders["status"] != "cancelled") & (orders["order_ts"] < cutoff)].join(baskets, on="order_id")
    c = o.groupby("customer_id").agg(last=("order_ts", "max"), orders=("order_id", "size"), spend=("pounds", "sum"),
                                      garden=("garden", "sum"), promo_share=("promo_code", lambda s: s.notna().mean()))
    c["recency_days"] = (pd.Timestamp(cutoff) - c["last"]).dt.days
    c["avg_order"] = c["spend"] / c["orders"]
    c["garden_share"] = c["garden"] / c["spend"]
    return c[c["spend"] > 0][["recency_days", "orders", "avg_order", "promo_share", "garden_share"]]

customers = customer_table()
smooth = StandardScaler().fit_transform(np.column_stack([customers["recency_days"], np.log(customers["avg_order"])]))
spiky = StandardScaler().fit_transform(np.column_stack([customers["recency_days"], np.log(customers["avg_order"]),
                                                        np.log(customers["orders"])]))
for name, X in [("recency, log order value", smooth), ("... plus log number of orders", spiky)]:
    bics = [GaussianMixture(n_components=k, n_init=3, random_state=0).fit(X).bic(X) for k in range(1, 8)]
    print(f"{name:>30}: BIC for k=1..7 {[round(b) for b in bics]}, best k={int(np.argmin(bics)) + 1}")

gmm = GaussianMixture(n_components=3, n_init=3, random_state=0).fit(smooth)
probs = gmm.predict_proba(smooth)
print(f"customers with no component above 0.6: {np.mean(probs.max(axis=1) < 0.6):.0%}")
```

On two smooth columns, BIC bottoms out at three components and then rises slowly: the extra parameters stop paying for themselves. Add the log of the number of orders and BIC keeps falling to seven. Half the customers have exactly one order, so that column has a spike of identical values; a component can shrink to almost zero width around it, its likelihood shoots up, and BIC rewards every extra component. The same happens with `promo_share` and `garden_share`, which are mostly exactly 0 or 1. Mixture models want continuous features.

Even in the good case, look at how flat the BIC values are between three and seven: the honest reading is "around three", not proof of exactly three. And 5% of customers have no component above 60%: they sit between segments, which is information a hard k-means label hides.

## Hierarchical clustering

**Agglomerative** clustering starts with every point alone and repeatedly merges the two closest clusters. Ward's method merges the pair that increases the within-cluster variance least, giving k-means-like clusters. The result is a tree (a **dendrogram**) you can cut at any height, so you see the 3-cluster and 8-cluster answers at once, and how they nest:

```python
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import dendrogram, linkage
from sklearn.preprocessing import StandardScaler

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
items = pd.read_csv("data/order_items.csv")
items["pounds"] = (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]) / 100
o = orders[(orders["status"] != "cancelled") & (orders["order_ts"] < "2025-01-01")]
o = o.join(items.groupby("order_id")["pounds"].sum(), on="order_id")
c = o.groupby("customer_id").agg(last=("order_ts", "max"), orders=("order_id", "size"), spend=("pounds", "sum"))
c = c[c["spend"] > 0]
X = StandardScaler().fit_transform(np.column_stack([(pd.Timestamp("2025-01-01") - c["last"]).dt.days,
                                                     np.log(c["orders"]), np.log(c["spend"] / c["orders"])]))

sample = np.random.default_rng(0).choice(len(X), 400, replace=False)      # dendrograms of thousands are unreadable
tree = linkage(X[sample], method="ward")
fig, ax = plt.subplots(figsize=(8, 3.5))
dendrogram(tree, truncate_mode="lastp", p=20, ax=ax, no_labels=True)
ax.set_ylabel("merge distance")
ax.set_title("Ward clustering of 400 customers (last 20 merges)")
fig.tight_layout()
plt.show()
```

Long vertical stretches mean clusters that stay separate for a long time before merging: natural places to cut. Hierarchical clustering needs the distance between every pair of points, so it gets slow beyond tens of thousands of rows; `AgglomerativeClustering` in scikit-learn does the same with a `n_clusters` setting.

## Is it real? Stability and usefulness

Two checks matter more than any internal score.

**Stability.** If you resample the customers and cluster again, do people land in the same groups? The **adjusted Rand index** (ARI) compares two labellings: 1 means identical groupings (whatever the cluster numbers are), 0 means no better than chance. Clusters that reshuffle under resampling are an artefact of the algorithm, not a property of your customers.

**Usefulness.** Do the segments behave differently in ways that matter, on data the clustering never saw? Here: do they place different numbers of orders in the first half of 2025?

```python
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score
from sklearn.preprocessing import StandardScaler

def customer_table(cutoff="2025-01-01"):
    orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
    items = pd.read_csv("data/order_items.csv").merge(pd.read_csv("data/products.csv")[["product_id", "category"]])
    items["pounds"] = (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]) / 100
    items["garden"] = items["pounds"].where(items["category"] == "Garden", 0)
    baskets = items.groupby("order_id")[["pounds", "garden"]].sum()
    o = orders[(orders["status"] != "cancelled") & (orders["order_ts"] < cutoff)].join(baskets, on="order_id")
    c = o.groupby("customer_id").agg(last=("order_ts", "max"), orders=("order_id", "size"), spend=("pounds", "sum"),
                                      garden=("garden", "sum"), promo_share=("promo_code", lambda s: s.notna().mean()))
    c["recency_days"] = (pd.Timestamp(cutoff) - c["last"]).dt.days
    c["avg_order"] = c["spend"] / c["orders"]
    c["garden_share"] = c["garden"] / c["spend"]
    return c[c["spend"] > 0][["recency_days", "orders", "avg_order", "promo_share", "garden_share"]]

customers = customer_table()
X = StandardScaler().fit_transform(customers.assign(orders=np.log(customers["orders"]), avg_order=np.log(customers["avg_order"])))

rng = np.random.default_rng(0)
for k in [3, 5, 8]:
    reference = KMeans(k, n_init=10, random_state=0).fit(X)
    scores = []
    for b in range(8):
        rows = rng.choice(len(X), len(X), replace=True)                 # a bootstrap sample of customers
        refit = KMeans(k, n_init=10, random_state=b).fit(X[rows])
        scores.append(adjusted_rand_score(reference.labels_, refit.predict(X)))
    print(f"k={k}: stability (mean ARI over 8 resamples) {np.mean(scores):.2f}, worst {np.min(scores):.2f}")

# usefulness: orders in the next six months, which the clustering never saw
orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
later = orders[(orders["order_ts"] >= "2025-01-01") & (orders["status"] != "cancelled")]
customers["orders_h1_2025"] = later.groupby("customer_id").size().reindex(customers.index, fill_value=0)
customers["segment"] = KMeans(5, n_init=10, random_state=0).fit_predict(X)
profile = customers.groupby("segment").agg(customers=("orders", "size"), recency_days=("recency_days", "median"),
                                           orders=("orders", "mean"), avg_order=("avg_order", "median"),
                                           promo_share=("promo_share", "mean"), garden_share=("garden_share", "mean"),
                                           orders_h1_2025=("orders_h1_2025", "mean"))
print(profile.round(2).to_string())
```

Stability isn't simply "fewer clusters are safer". Three clusters are unstable here: on a continuum there are several equally good ways to cut it into three, and resamples flip between them. Five clusters are mostly stable (one resample in eight found a noticeably different split), and eight more so.

The five segments really do differ in what happens next: the recent, frequent segment places more than ten times as many orders per customer in the first half of 2025 as the lapsed one. That's the evidence to show marketing, not the silhouette score.

## From clusters to segments

The profile table is where clusters become a business tool. Read each row and give it a name a marketer would use. The five above read naturally as "loyal regulars" (recent, nearly five orders each), "recent newcomers" (ordered in the last couple of months, once or twice), "lapsed" (last order well over a year ago), "deal hunters" (every order used a code) and "gardeners" (almost all their spending is on garden products). Then decide:

- **Is every segment big enough to act on?** A segment of 40 customers doesn't justify its own campaign.
- **Can you assign new customers?** With k-means, `predict` puts a new customer in the nearest segment; but a customer with one order last week will move as they buy more. Refresh segments on a schedule, and track how many customers change segment each month.
- **Would rules do?** Often a hand-written RFM grid ("ordered in the last 90 days and 3+ orders") matches the clusters closely and is easier to explain and keep stable. Clustering is a good way to *discover* the rules.
- **What will you do differently for each?** A segmentation that doesn't change any decision is a slide, not a model. The best test is an experiment: send each segment its tailored email and a random holdout the generic one ([Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests)).

:::warning Pictures of clusters
t-SNE and UMAP make beautiful 2D maps of high-dimensional data, and every segmentation deck has one. Read them with care: they preserve which points are neighbours, not distances or sizes, so the gaps between islands and the size of each island mean little, and different settings draw different pictures of the same data. Use them to explore, not as evidence that clusters exist.
:::

## Common mistakes

- **Clustering raw columns.** The column with the biggest numbers decides everything. Transform skewed columns, scale, and weight on purpose.
- **Trusting k from one score.** Elbow, silhouette and BIC give ranges. Use them with stability and business usefulness.
- **Mistaking a continuum for islands.** Most customer data is a smear; segments are a convenient cut through it, so say so.
- **Using leaked or future data.** Segments built with next quarter's behaviour can't be assigned today.
- **Adding categorical or 0/1 columns to distance-based methods without thought.** One-hot columns dominate distances; spikes break mixture models.
- **Never refreshing.** Customers move between segments; a segmentation from last year describes last year.

## How it's done at work

Segmentation projects in retail, banking, telecoms and media usually run like this: agree with the business what decisions the segments will drive; build a behavioural feature table (often in SQL, refreshed monthly); try k-means and a mixture model on transformed, scaled features; pick k from a range using stability and interpretability; profile and name the segments with the people who'll use them; write the assignment rules into the data warehouse; and check months later that the segments still separate behaviour. Reviewers ask how the features were scaled and why, how stable the segments are, how many customers move each month, and what evidence shows the segments matter (ideally an experiment).

## Practice

:::exercise clus-bic Choose k with BIC
Write `best_k_by_bic(X, ks, seed)` that fits `GaussianMixture(n_components=k, covariance_type="full", n_init=2, random_state=seed)` for each `k` in `ks` and returns the `k` with the lowest BIC (`model.bic(X)`).

@@starter
from sklearn.mixture import GaussianMixture

def best_k_by_bic(X, ks, seed):
    return ks[0]

@@solution
from sklearn.mixture import GaussianMixture

def best_k_by_bic(X, ks, seed):
    bics = {k: GaussianMixture(n_components=k, covariance_type="full", n_init=2, random_state=seed).fit(X).bic(X)
            for k in ks}
    return min(bics, key=bics.get)

@@tests
import numpy as np
from sklearn.datasets import make_blobs

def test_three_blobs():
    """Finds three well-separated groups"""
    X, _ = make_blobs(n_samples=600, centers=[[0, 0], [6, 0], [0, 6]], cluster_std=1.0, random_state=0)
    assert best_k_by_bic(X, [1, 2, 3, 4, 5, 6], 0) == 3

def test_one_blob():
    """A single blob needs one component"""
    X = np.random.default_rng(0).normal(size=(500, 2))
    assert best_k_by_bic(X, [1, 2, 3, 4], 0) == 1

def test_respects_ks():
    """Only considers the ks it was given"""
    X, _ = make_blobs(n_samples=600, centers=[[0, 0], [6, 0], [0, 6]], cluster_std=1.0, random_state=0)
    assert best_k_by_bic(X, [4, 5], 0) in (4, 5)
:::

:::exercise clus-noise Noise share
Write `noise_share(X, eps, min_samples)` that runs `DBSCAN(eps=eps, min_samples=min_samples)` and returns the share of points labelled as noise (label `-1`), as a float between 0 and 1.

Then write `cluster_count(X, eps, min_samples)` returning the number of clusters found, **not counting noise**.

@@starter
from sklearn.cluster import DBSCAN

def noise_share(X, eps, min_samples):
    return 0.0

def cluster_count(X, eps, min_samples):
    return 0

@@solution
import numpy as np
from sklearn.cluster import DBSCAN

def noise_share(X, eps, min_samples):
    labels = DBSCAN(eps=eps, min_samples=min_samples).fit_predict(X)
    return float(np.mean(labels == -1))

def cluster_count(X, eps, min_samples):
    labels = DBSCAN(eps=eps, min_samples=min_samples).fit_predict(X)
    return int(len(set(labels) - {-1}))

@@tests
import numpy as np
from sklearn.datasets import make_moons

def data():
    X, _ = make_moons(n_samples=300, noise=0.05, random_state=0)
    outliers = np.array([[3.0, 3.0], [-2.5, 2.5], [3.0, -2.0]])
    return np.vstack([X, outliers])

def test_moons():
    """Finds the two moons and leaves the far points as noise"""
    X = data()
    assert cluster_count(X, 0.2, 5) == 2
    assert 0 < noise_share(X, 0.2, 5) < 0.05

def test_tiny_eps():
    """With a tiny radius, everything is noise and there are no clusters"""
    X = data()
    assert noise_share(X, 0.001, 5) == 1.0
    assert cluster_count(X, 0.001, 5) == 0
:::

:::exercise clus-stability A stability score
Write `stability(X, k, n_boot, seed)`:

1. fit a reference `KMeans(n_clusters=k, n_init=10, random_state=seed)` on all of `X`
2. with `rng = np.random.default_rng(seed)`, repeat `n_boot` times: draw `len(X)` row indices **with replacement** (`rng.choice(len(X), len(X), replace=True)`), fit `KMeans(n_clusters=k, n_init=10, random_state=b)` on those rows (`b` is the repeat number, 0, 1, 2...), predict labels for **all** of `X`, and compute `adjusted_rand_score(reference.labels_, those_labels)`
3. return the mean ARI as a float

@@starter
import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score

def stability(X, k, n_boot, seed):
    return 1.0

@@solution
import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score

def stability(X, k, n_boot, seed):
    reference = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(X)
    rng = np.random.default_rng(seed)
    scores = []
    for b in range(n_boot):
        rows = rng.choice(len(X), len(X), replace=True)
        model = KMeans(n_clusters=k, n_init=10, random_state=b).fit(X[rows])
        scores.append(adjusted_rand_score(reference.labels_, model.predict(X)))
    return float(np.mean(scores))

@@tests
import numpy as np
from sklearn.datasets import make_blobs

def test_real_clusters_are_stable():
    """Three clear blobs with k=3 are very stable"""
    X, _ = make_blobs(n_samples=300, centers=3, cluster_std=0.6, random_state=2)
    assert stability(X, 3, 5, 0) > 0.95

def test_noise_is_less_stable():
    """Cutting a featureless cloud into 6 is less stable than real clusters"""
    X = np.random.default_rng(0).uniform(size=(300, 2))
    blobs, _ = make_blobs(n_samples=300, centers=3, cluster_std=0.6, random_state=2)
    assert stability(X, 6, 5, 0) < stability(blobs, 3, 5, 0) - 0.1

def test_reference_value():
    """Follows the recipe exactly"""
    from sklearn.cluster import KMeans
    from sklearn.metrics import adjusted_rand_score
    X, _ = make_blobs(n_samples=200, centers=4, cluster_std=1.5, random_state=5)
    ref = KMeans(4, n_init=10, random_state=1).fit(X)
    rng = np.random.default_rng(1)
    s = []
    for b in range(3):
        rows = rng.choice(len(X), len(X), replace=True)
        s.append(adjusted_rand_score(ref.labels_, KMeans(4, n_init=10, random_state=b).fit(X[rows]).predict(X)))
    assert np.isclose(stability(X, 4, 3, 1), np.mean(s))
:::

:::exercise clus-profile Segment profiles
Marketing needs a table, not cluster numbers. Write `profile_segments(df, labels, min_size)`:

- `df` is a customer DataFrame with columns `recency_days`, `orders` and `avg_order`; `labels` is a sequence of segment labels, one per row
- return a DataFrame indexed by segment with columns `customers` (count), `share` (count divided by the total number of rows, rounded to 3 decimals), and the **median** of `recency_days`, `orders` and `avg_order`
- sort it by `customers`, largest first, and drop segments with fewer than `min_size` customers

@@starter
import pandas as pd

def profile_segments(df, labels, min_size):
    return pd.DataFrame()

@@solution
import pandas as pd

def profile_segments(df, labels, min_size):
    data = df.assign(segment=list(labels))
    out = data.groupby("segment").agg(customers=("orders", "size"), recency_days=("recency_days", "median"),
                                      orders=("orders", "median"), avg_order=("avg_order", "median"))
    out.insert(1, "share", (out["customers"] / len(data)).round(3))
    out = out[out["customers"] >= min_size]
    return out.sort_values("customers", ascending=False)

@@tests
import pandas as pd

def data():
    df = pd.DataFrame({"recency_days": [10, 20, 30, 300, 310, 320, 330, 5],
                       "orders": [5, 6, 7, 1, 1, 2, 1, 9],
                       "avg_order": [40.0, 50.0, 60.0, 20.0, 22.0, 24.0, 26.0, 100.0]})
    return df, ["loyal", "loyal", "loyal", "lapsed", "lapsed", "lapsed", "lapsed", "vip"]

def test_profile():
    """Counts, shares and medians per segment, largest first"""
    df, labels = data()
    out = profile_segments(df, labels, 1)
    assert list(out.index) == ["lapsed", "loyal", "vip"]
    assert out.loc["lapsed", "customers"] == 4 and out.loc["lapsed", "share"] == 0.5
    assert out.loc["loyal", "recency_days"] == 20 and out.loc["lapsed", "avg_order"] == 23.0

def test_min_size():
    """Small segments are dropped, but shares still use every row"""
    df, labels = data()
    out = profile_segments(df, labels, 2)
    assert "vip" not in out.index
    assert out.loc["loyal", "share"] == round(3 / 8, 3)

def test_does_not_modify():
    """Leaves the input unchanged"""
    df, labels = data()
    profile_segments(df, labels, 1)
    assert "segment" not in df.columns
:::

:::quiz clus-quiz Check your judgement
? Marketing wants exactly five segments. k-means with k=5 has a slightly worse silhouette than k=4, but all five segments are stable and each responds differently to campaigns. What do you do?
- [x] Use five: stability and usefulness matter more than a small difference in an internal score
- [ ] Use four, because the silhouette is higher
- [ ] Refuse: silhouette proves there are four segments
> Internal scores give a range; the business test is whether segments are stable and behave differently.

? You cluster customers on recency (days), number of orders and average order (£) without scaling. What happens?
- [x] Recency dominates the distances, so the clusters are mostly bands of recency
- [ ] Nothing: k-means scales features itself
- [ ] Average order dominates because it's in pounds
> The column with the biggest spread in its own units decides the distances.

? HDBSCAN labels 40% of your customers as noise. What's the most sensible reading?
- [x] Much of the data doesn't form dense separate groups; behaviour is a continuum, so a partitioning method may suit segmentation better
- [ ] HDBSCAN is broken
- [ ] Those customers should be deleted
> Noise means "not in a dense region", which is common in customer data.

? A Gaussian mixture's BIC keeps improving up to 20 components on features that include several 0/1 shares. What's the likely cause?
- [x] Components collapsing onto spikes of identical values, which makes the likelihood blow up
- [ ] There really are 20 segments
- [ ] BIC always decreases with more components
> Mixtures need continuous features; spikes produce near-zero variances.

? A colleague shows a UMAP plot with five well-separated islands as proof of five segments. Your response?
- [x] UMAP preserves neighbours, not distances or sizes; check stability and behaviour on the original features before believing it
- [ ] Agreed: separate islands prove separate segments
- [ ] Ask for a t-SNE plot instead, which is exact
> Use these maps to explore, not as evidence.
:::

## What's next

Clusters describe the bulk of the data. [Anomaly detection](/learn/machine-learning/anomaly-detection) looks the other way, at the few points that don't fit anywhere, and uses several of the same tools: distances, densities and PCA.
