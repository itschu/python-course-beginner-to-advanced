---
title: "Unsupervised learning: clustering and PCA"
summary: Group similar items with k-means, choose the number of clusters and profile them, and compress, visualise and interpret data with principal component analysis.
minutes: 45
kind: lesson
---

Unsupervised learning finds structure in data **without** a target. Two tools cover most practical needs: **clustering** to group similar examples, and **dimensionality reduction** to compress many features into a few.

## k-means clustering

k-means places `k` cluster centres and repeats two steps: assign each point to its nearest centre, then move each centre to the mean of its points. Let's group the online shop's 92 products by how they sell: price, margin, how many sell per week, and how much of each product's sales fall at Christmas (November-December) and in spring (March-May). A buyer planning stock would care about exactly these.

```python
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
items = pd.read_csv("data/order_items.csv").merge(orders.loc[orders["status"] == "completed", ["order_id", "order_ts"]])
items = items[items["quantity"] > 0]
catalogue = pd.read_csv("data/products.csv").set_index("product_id")
month = items["order_ts"].dt.month
weeks = (items["order_ts"].max() - items["order_ts"].min()).days / 7
units = items.groupby("product_id")["quantity"].sum()
products = pd.DataFrame({
    "log_price": np.log(catalogue["unit_price_pence"] / 100),
    "margin": 1 - catalogue["unit_cost_pence"] / catalogue["unit_price_pence"],
    "log_units_per_week": np.log(units / weeks),
    "christmas_share": items[month.isin([11, 12])].groupby("product_id")["quantity"].sum().reindex(units.index, fill_value=0) / units,
    "spring_share": items[month.isin([3, 4, 5])].groupby("product_id")["quantity"].sum().reindex(units.index, fill_value=0) / units,
}).dropna()

X = StandardScaler().fit_transform(products)          # k-means uses distances: scale first!
kmeans = KMeans(n_clusters=4, n_init=10, random_state=0).fit(X)
products["cluster"] = kmeans.labels_
products["category"] = catalogue["category"]
print(products.groupby("cluster").mean(numeric_only=True).round(2))
print(products.groupby("cluster")["category"].agg(lambda c: c.value_counts().head(2).to_dict()))

fig, ax = plt.subplots(figsize=(6, 4))
ax.scatter(products["spring_share"], products["log_units_per_week"], c=products["cluster"], cmap="viridis", s=40)
for pid, row in products.iterrows():
    if row["spring_share"] > 0.5 or row["log_units_per_week"] > 1.4:
        ax.annotate(catalogue.loc[pid, "product_name"], (row["spring_share"], row["log_units_per_week"]),
                    fontsize=7, xytext=(3, 3), textcoords="offset points")
ax.set_xlabel("share of units sold in March-May")
ax.set_ylabel("log units sold per week")
ax.set_title("Products clustered by how they sell")
fig.tight_layout()
plt.show()
```

Read the profile table to give each cluster a name. One is clearly the spring garden range: all Garden products, selling half their units in March to May. Another is the fast sellers, with by far the most units a week (stationery and tableware staples). The other two split the remaining products by price and margin: pricier, higher-margin kitchen and tableware, and cheaper, lower-margin, slower lines. Notice what *didn't* appear: no Christmas cluster, because in this shop most products get a similar Christmas lift. Clusters are only useful once you can describe them like this; the **profile** (each cluster's average of every feature, plus what's in it) is the deliverable, not the labels.

Always **scale** features before k-means. Otherwise the feature with the biggest numbers dominates the distances. That's why price and sales go in as logs: a £60 product isn't "twice as different" from a £30 one as a £30 one is from a £5 one.

## Choosing k

There's no single right answer; two common guides:

- **Elbow method:** plot the within-cluster spread (`inertia_`) against k and look for the bend where adding clusters stops helping much.
- **Silhouette score:** how well each point fits its own cluster compared with the nearest other cluster, from −1 to 1. Higher is better.

```python
import matplotlib.pyplot as plt
import numpy as np
from sklearn.cluster import KMeans
from sklearn.datasets import make_blobs
from sklearn.metrics import silhouette_score

X, _ = make_blobs(n_samples=400, centers=4, cluster_std=1.1, random_state=7)
ks = range(2, 9)
inertias, silhouettes = [], []
for k in ks:
    km = KMeans(n_clusters=k, n_init=10, random_state=0).fit(X)
    inertias.append(km.inertia_)
    silhouettes.append(silhouette_score(X, km.labels_))

fig, axes = plt.subplots(1, 2, figsize=(10, 3.2))
axes[0].plot(ks, inertias, "o-")
axes[0].set_title("Elbow: inertia")
axes[1].plot(ks, silhouettes, "o-")
axes[1].set_title("Silhouette score")
for ax in axes:
    ax.set_xlabel("k")
fig.tight_layout()
plt.show()
print("best silhouette at k =", list(ks)[int(np.argmax(silhouettes))])
```

Clusters are a **description**, not a truth. Judge them by whether they're useful: do customer segments respond differently to offers? Would the buyer plan stock differently for each product group? And check they're **stable**: if you rerun on a resampled dataset, do the same products end up together? [Clustering in practice](/learn/machine-learning/clustering-in-practice) shows how, on customer data, along with methods that don't assume round clusters.

## Principal component analysis (PCA)

PCA finds new axes (**principal components**) that capture as much of the data's variation as possible, ordered from most to least. Under the hood they're the eigenvectors of the features' covariance matrix, computed with the singular value decomposition; [Eigenvectors, SVD and PCA](/learn/math-for-ml/eigenvectors-svd-and-pca) derives them. Keeping the first few compresses the data while losing little information. The digits dataset has 64 features per image (8×8 pixels):

```python
import matplotlib.pyplot as plt
import numpy as np
from sklearn.datasets import load_digits
from sklearn.decomposition import PCA

digits = load_digits()
pca = PCA().fit(digits.data)
cumulative = np.cumsum(pca.explained_variance_ratio_)
print(f"components needed for 90% of the variance: {np.argmax(cumulative >= 0.9) + 1} of 64")

coords = PCA(n_components=2).fit_transform(digits.data)
fig, ax = plt.subplots(figsize=(6, 5))
points = ax.scatter(coords[:, 0], coords[:, 1], c=digits.target, cmap="tab10", s=8)
fig.colorbar(points, ax=ax, label="digit")
ax.set_title("64 pixel features squeezed into 2 dimensions")
ax.set_xlabel("component 1")
ax.set_ylabel("component 2")
fig.tight_layout()
plt.show()
```

Even in just two dimensions, the digits form visible groups. PCA is used to:

- **visualise** high-dimensional data,
- **compress** features before modelling (fewer features, less noise),
- remove **correlated** features, since components are uncorrelated by construction.

Like k-means, PCA is sensitive to scale, so standardise features measured in different units first.

### Scree plots and loadings

How many components should you keep? A **scree plot** shows the share of variance each component explains; look for where it levels off, or keep enough to reach a target like 90%. And what *is* each component? Its **loadings** (`pca.components_`) are the weights it puts on each original feature, which is how you interpret it. Back to the products:

```python
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
items = pd.read_csv("data/order_items.csv").merge(orders.loc[orders["status"] == "completed", ["order_id", "order_ts"]])
items = items[items["quantity"] > 0]
catalogue = pd.read_csv("data/products.csv").set_index("product_id")
month = items["order_ts"].dt.month
weeks = (items["order_ts"].max() - items["order_ts"].min()).days / 7
units = items.groupby("product_id")["quantity"].sum()
products = pd.DataFrame({
    "log_price": np.log(catalogue["unit_price_pence"] / 100),
    "margin": 1 - catalogue["unit_cost_pence"] / catalogue["unit_price_pence"],
    "log_units_per_week": np.log(units / weeks),
    "christmas_share": items[month.isin([11, 12])].groupby("product_id")["quantity"].sum().reindex(units.index, fill_value=0) / units,
    "spring_share": items[month.isin([3, 4, 5])].groupby("product_id")["quantity"].sum().reindex(units.index, fill_value=0) / units,
}).dropna()

pca = PCA().fit(StandardScaler().fit_transform(products))
loadings = pd.DataFrame(pca.components_[:2].T, index=products.columns, columns=["PC1", "PC2"])
print("variance explained:", pca.explained_variance_ratio_.round(3))
print(loadings.round(2))

fig, ax = plt.subplots(figsize=(5, 3))
ax.bar(range(1, len(pca.explained_variance_ratio_) + 1), pca.explained_variance_ratio_)
ax.set_xlabel("component")
ax.set_ylabel("share of variance")
ax.set_title("Scree plot")
fig.tight_layout()
plt.show()
```

Read a component by its largest loadings, positive and negative. A component that loads positively on spring share and negatively on Christmas share is a "season" axis: products high on it sell in spring, products low on it at Christmas. The sign of a whole component is arbitrary (flip every loading and it means the same), so read the contrasts, not the signs. With only five features and no dominant component, the scree plot falls gently: this data doesn't compress much, which is itself worth knowing.

## Unsupervised features for supervised models

Cluster labels and principal components can become **features** for a supervised model. For example, a product's cluster might help forecast its demand, or a customer's segment might help predict churn. When you do this, fit the clustering or PCA **inside** your training data only (or inside a pipeline, as in [Pipelines and feature engineering](/learn/machine-learning/pipelines-and-feature-engineering)), or you leak information from the test set.

## Practice

:::exercise unsup-kmeans Segment customers
Write `segment(df, columns, k, seed)` that standardises the given columns with `StandardScaler`, fits `KMeans(n_clusters=k, n_init=10, random_state=seed)`, and returns a copy of `df` with a new `"segment"` column of cluster labels.

@@starter
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

def segment(df, columns, k, seed):
    return df.copy()

@@solution
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

def segment(df, columns, k, seed):
    out = df.copy()
    X = StandardScaler().fit_transform(out[columns])
    out["segment"] = KMeans(n_clusters=k, n_init=10, random_state=seed).fit_predict(X)
    return out

@@tests
import numpy as np
import pandas as pd
from sklearn.datasets import make_blobs

def test_segments():
    """Finds well-separated groups"""
    X, true = make_blobs(n_samples=300, centers=3, cluster_std=0.5, random_state=1)
    df = pd.DataFrame(X * [1, 1000], columns=["a", "b"])     # very different scales
    out = segment(df, ["a", "b"], 3, 0)
    assert "segment" in out.columns and out["segment"].nunique() == 3
    agreement = pd.crosstab(out["segment"], true).max(axis=1).sum() / len(out)
    assert agreement > 0.95, agreement

def test_does_not_modify():
    """Returns a copy"""
    df = pd.DataFrame({"a": [1.0, 2.0, 10.0, 11.0], "b": [1.0, 1.0, 5.0, 5.0]})
    segment(df, ["a", "b"], 2, 0)
    assert "segment" not in df.columns
:::

:::exercise unsup-pca Components for 95%
Write `components_for(X, threshold)` that standardises `X`, fits a full `PCA()`, and returns the smallest number of components whose cumulative explained variance ratio is at least `threshold`.

@@starter
import numpy as np
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

def components_for(X, threshold):
    return 0

@@solution
import numpy as np
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

def components_for(X, threshold):
    pca = PCA().fit(StandardScaler().fit_transform(X))
    cumulative = np.cumsum(pca.explained_variance_ratio_)
    return int(np.argmax(cumulative >= threshold) + 1)

@@tests
import numpy as np
from sklearn.datasets import load_wine
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

def test_wine():
    """Matches the expected count"""
    X, _ = load_wine(return_X_y=True)
    c = np.cumsum(PCA().fit(StandardScaler().fit_transform(X)).explained_variance_ratio_)
    assert components_for(X, 0.95) == int(np.argmax(c >= 0.95) + 1)
    assert components_for(X, 0.5) < components_for(X, 0.95) < 13

def test_redundant_features():
    """Perfectly correlated features need only one component"""
    x = np.random.default_rng(0).normal(size=200)
    X = np.column_stack([x, 2 * x, -3 * x])
    assert components_for(X, 0.99) == 1
:::

:::quiz unsup-quiz Quick check
? Why scale features before k-means?
- [x] It uses distances, so features with large numbers would dominate
- [ ] k-means requires values between 0 and 1
- [ ] It makes clustering faster
> Standardise first, as with PCA.

? What does a silhouette score near 1 mean?
- [x] Points sit firmly in their own cluster, far from others
- [ ] The clusters overlap heavily
- [ ] There's only one cluster
> Values near 0 suggest overlapping clusters.

? The first principal component is:
- [x] The direction that captures the most variance in the data
- [ ] The most important original feature
- [ ] The target variable
> Components are combinations of the original features.

? Why fit PCA only on training data when using it before a model?
- [x] Fitting on all data leaks information from the test set
- [ ] PCA can't handle large datasets
> Pipelines make this automatic.
:::
