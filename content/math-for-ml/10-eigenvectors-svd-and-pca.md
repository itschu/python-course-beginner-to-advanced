---
title: Eigenvectors, SVD and PCA
summary: See matrices as transformations, find the directions they only stretch, and use the singular value decomposition to compress images, find hidden structure in a ratings table, build PCA from scratch, choose how many components to keep, and spot ill-conditioned problems.
minutes: 70
kind: lesson
---

A water company fits each of its pumping stations with eight sensors: motor current, motor temperature, bearing temperature, vibration, flow, pressure, power and ambient temperature. A reading every hour from every station adds up to a lot of numbers, but an engineer will tell you there aren't really eight independent things going on. Mostly the pump is working hard or not (current, power, flow, pressure and the temperatures rise together), and the weather is hot or cold. Two causes, eight symptoms.

**Principal component analysis** (PCA) finds those few underlying directions from the data alone, and the **singular value decomposition** (SVD) is the tool that computes them. You'll use PCA in Phase 5 for visualising data, compressing features and detecting anomalies; this lesson shows what it actually does, using the matrices from [Linear algebra for machine learning](/learn/math-for-ml/linear-algebra).

## Matrices are transformations

Multiplying a vector by a matrix moves it. A 2×2 matrix moves every point in the plane, so you can see what it does by transforming a circle of points:

```python
import matplotlib.pyplot as plt
import numpy as np

angles = np.linspace(0, 2 * np.pi, 200)
circle = np.vstack([np.cos(angles), np.sin(angles)])          # 2 x 200: one point per column

matrices = {
    "stretch [[3, 0], [0, 1]]": np.array([[3.0, 0.0], [0.0, 1.0]]),
    "rotate 30°": np.array([[np.cos(np.pi / 6), -np.sin(np.pi / 6)], [np.sin(np.pi / 6), np.cos(np.pi / 6)]]),
    "symmetric [[2, 1], [1, 2]]": np.array([[2.0, 1.0], [1.0, 2.0]]),
}
fig, axes = plt.subplots(1, 3, figsize=(11, 3.6))
for ax, (name, M) in zip(axes, matrices.items()):
    moved = M @ circle
    ax.plot(*circle, color="grey", linewidth=1)
    ax.plot(*moved)
    ax.set_title(name)
    ax.set_aspect("equal")
    ax.set_xlim(-3.5, 3.5)
    ax.set_ylim(-3.5, 3.5)
fig.tight_layout()
plt.show()
```

The first stretches along the x-axis. The second rotates without changing lengths. The third turns the circle into an ellipse tilted at 45°: it stretches by 3 along the diagonal $y = x$ and leaves the direction $y = -x$ at its original length. Those two special directions are its **eigenvectors**.

## Eigenvectors: directions a matrix only stretches

An **eigenvector** $\mathbf{v}$ of a square matrix $A$ is a direction that $A$ doesn't turn, only stretches by a factor $\lambda$, its **eigenvalue**:

$$
A\mathbf{v} = \lambda \mathbf{v}
$$

```python
import numpy as np

A = np.array([[2.0, 1.0], [1.0, 2.0]])
values, vectors = np.linalg.eigh(A)               # eigh: for symmetric matrices; eigenvalues in ascending order
print("eigenvalues:", values)
print("eigenvectors (columns):\n", vectors.round(3))
for lam, v in zip(values, vectors.T):
    print(f"A @ v = {A @ v}, lambda * v = {lam * v}")

R = np.array([[0.0, -1.0], [1.0, 0.0]])           # a 90° rotation turns every direction
print("\nrotation's eigenvalues:", np.linalg.eigvals(R))
```

The diagonal direction is stretched by 3 and the anti-diagonal by 1, as the picture showed. A rotation has no real eigenvectors: it turns every direction, so its eigenvalues are complex numbers.

Use `np.linalg.eigh` for **symmetric** matrices (equal to their own transpose), which is the case that matters most in data work. Symmetric matrices always have real eigenvalues and **perpendicular** eigenvectors, so the eigenvectors form a new set of axes. `np.linalg.eig` handles any square matrix but is slower and may return complex numbers.

## The covariance matrix and its eigenvectors

For a data matrix $X$ with $n$ rows and $d$ columns, centred so each column has mean zero, the **covariance matrix** is the $d \times d$ symmetric matrix

$$
C = \frac{1}{n - 1} X^\top X
$$

Its diagonal holds each column's variance; the off-diagonal entries are the covariances from [Describing data and relationships](/learn/math-for-ml/descriptive-statistics). Its eigenvectors are the directions in which the data spreads, and each eigenvalue is the **variance of the data along its eigenvector**. The eigenvector with the largest eigenvalue is the direction of greatest spread: the **first principal component**.

```python
import matplotlib.pyplot as plt
import numpy as np

rng = np.random.default_rng(0)
load = rng.normal(0, 1, 500)                                   # how hard the pump works (unobserved)
current = 40 + 6 * load + rng.normal(0, 2, 500)                # amps
temperature = 55 + 4 * load + rng.normal(0, 2, 500)            # °C
X = np.column_stack([current, temperature])
Xc = X - X.mean(axis=0)

C = Xc.T @ Xc / (len(X) - 1)
print("covariance matrix:\n", C.round(2), "\n(np.cov agrees:", np.allclose(C, np.cov(X.T)), ")")
values, vectors = np.linalg.eigh(C)
order = values.argsort()[::-1]                                 # largest first
values, vectors = values[order], vectors[:, order]
print("variance along each eigenvector:", values.round(2))
print(f"share of the total variance along the first: {values[0] / values.sum():.1%}")

projected = Xc @ vectors                                       # coordinates on the new axes
print("variance of the projected data:", projected.var(axis=0, ddof=1).round(2))

fig, ax = plt.subplots(figsize=(5, 4))
ax.scatter(*Xc.T, s=5, alpha=0.4)
for lam, v in zip(values, vectors.T):
    ax.arrow(0, 0, *(2 * np.sqrt(lam) * v), width=0.15, color="black")
ax.set_xlabel("current (centred)")
ax.set_ylabel("temperature (centred)")
ax.set_aspect("equal")
fig.tight_layout()
plt.show()
```

Most of the variation lies along one tilted direction, where current and temperature rise together: that's the pump's load, recovered without ever being told about it. The second direction is mostly sensor noise. On the new axes the coordinates are uncorrelated, and their variances are exactly the eigenvalues.

## The singular value decomposition

Every matrix, square or not, can be written as

$$
X = U \Sigma V^\top
$$

where $U$ ($n \times r$) and $V$ ($d \times r$) have perpendicular unit-length columns and $\Sigma$ is diagonal with the **singular values** $s_1 \ge s_2 \ge \dots \ge 0$. Read right to left, any matrix is a rotation ($V^\top$), a stretch along the axes ($\Sigma$), and another rotation ($U$).

For centred data, the columns of $V$ are the eigenvectors of the covariance matrix, and $s_i^2/(n-1)$ are its eigenvalues. So the SVD gives you PCA without ever forming $X^\top X$, which matters because forming it squares the condition number and loses precision (more on that at the end).

```python
import numpy as np

rng = np.random.default_rng(0)
load = rng.normal(0, 1, 500)
X = np.column_stack([40 + 6 * load + rng.normal(0, 2, 500), 55 + 4 * load + rng.normal(0, 2, 500)])
Xc = X - X.mean(axis=0)

U, s, Vt = np.linalg.svd(Xc, full_matrices=False)
print("shapes:", U.shape, s.shape, Vt.shape)
print("s² / (n - 1):", (s ** 2 / (len(X) - 1)).round(2))
print("eigenvalues: ", np.sort(np.linalg.eigvalsh(np.cov(X.T)))[::-1].round(2))
print("rows of Vt (the directions):\n", Vt.round(3))
print("U Σ Vᵀ rebuilds X:", np.allclose(U @ np.diag(s) @ Vt, Xc))
```

One subtlety: an eigenvector's **sign** is arbitrary. If $\mathbf v$ is an eigenvector, so is $-\mathbf v$, and different libraries (or versions) may return either. Never compare components or interpret "positive" and "negative" without fixing a sign convention first.

## Low-rank approximation

Keeping only the first $k$ singular values and vectors gives the matrix $X_k = U_k \Sigma_k V_k^\top$. The **Eckart-Young theorem** says it's the best possible approximation of rank $k$: no other rank-$k$ matrix is closer in squared error, and the error is exactly the discarded singular values: $\lVert X - X_k \rVert^2 = \sum_{i > k} s_i^2$.

### Compressing an image

A greyscale image is a matrix of brightness values. Here's a synthetic 240×360 one, with smooth shading, some shapes and a little noise:

```python
import matplotlib.pyplot as plt
import numpy as np

rng = np.random.default_rng(1)
rows, cols = np.mgrid[0:240, 0:360]
img = 0.4 + 0.3 * np.sin(cols / 40) * np.cos(rows / 55)                    # smooth shading
img += 0.35 * ((rows - 120) ** 2 + (cols - 120) ** 2 < 60 ** 2)            # a disc
img += 0.25 * ((abs(rows - 90) < 40) & (abs(cols - 260) < 70))             # a rectangle
img += 0.2 * ((rows + cols) % 60 < 6)                                       # diagonal stripes
img += rng.normal(0, 0.03, img.shape)

U, s, Vt = np.linalg.svd(img, full_matrices=False)
fig, axes = plt.subplots(1, 4, figsize=(12, 2.6))
for ax, k in zip(axes, [2, 10, 40, len(s)]):
    approx = U[:, :k] @ np.diag(s[:k]) @ Vt[:k]
    error = np.linalg.norm(img - approx) / np.linalg.norm(img)
    stored = k * (img.shape[0] + img.shape[1] + 1) / img.size
    ax.imshow(approx, cmap="grey", vmin=0, vmax=1.3)
    ax.set_title(f"rank {k}: {stored:.0%} of storage\nerror {error:.1%}", fontsize=9)
    ax.axis("off")
fig.tight_layout()
plt.show()

k = 40
print(f"Eckart-Young check: error² {np.linalg.norm(img - U[:, :k] @ np.diag(s[:k]) @ Vt[:k]) ** 2:.4f}, "
      f"sum of discarded s² {np.sum(s[k:] ** 2):.4f}")
```

Rank 40 stores about a quarter of the numbers and looks nearly identical; most of its remaining 6% error is the random noise, which no low-rank matrix can describe (and you wouldn't want it to). The rectangle needs a single component and the disc a handful, but the diagonal stripes need dozens: patterns that aren't aligned with the rows and columns are hard for a low-rank matrix to describe. Real image formats such as JPEG use a different transform, but the principle (keep the few components that carry most of the signal) is the same.

### Hidden structure in a ratings table

A homeware shop asks 300 customers to rate 12 product types from 1 to 5. Here the table is simulated from three hidden tastes (cooking, gardening and decorating) plus noise, so you can check what the SVD finds:

```python
import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
products = ["Saucepans", "Knives", "Bakeware", "Spice racks", "Planters", "Seeds", "Hoses", "Gloves",
            "Cushions", "Lamps", "Rugs", "Candles"]
taste_of = np.repeat([0, 1, 2], 4)                                     # which taste drives each product
people = rng.normal(0, 1, (300, 3))                                    # each customer's three tastes
loadings = np.zeros((3, 12))
loadings[taste_of, np.arange(12)] = rng.uniform(0.8, 1.2, 12)
signal = 3 + people @ loadings
ratings = np.clip(np.round(signal + rng.normal(0, 0.6, signal.shape)), 1, 5)

R = ratings - ratings.mean(axis=0)
U, s, Vt = np.linalg.svd(R, full_matrices=False)
print("singular values:", s.round(1))
print(f"share of variance in the first three: {np.sum(s[:3] ** 2) / np.sum(s ** 2):.0%}")
factors = pd.DataFrame(Vt[:3].T, index=products, columns=["factor 1", "factor 2", "factor 3"])
print(factors.round(2))

R3 = U[:, :3] @ np.diag(s[:3]) @ Vt[:3]
truth = signal - signal.mean(axis=0)
print(f"\ndistance from the true tastes: raw ratings {np.sqrt(np.mean((R - truth) ** 2)):.2f}, "
      f"rank-3 version {np.sqrt(np.mean((R3 - truth) ** 2)):.2f}")
```

Three singular values stand out and the rest are noise. Each factor puts large weights on one group of products, so the SVD has rediscovered the three tastes from ratings alone, without labels. (A factor may also mix two tastes slightly, or come out with its signs flipped: the factors are only defined up to sign and, when singular values are close, up to rotation among themselves.) The rank-3 version is closer to the true tastes than the raw ratings are, because dropping the small components drops mostly noise.

This is the idea behind **latent factor** recommenders. Real rating tables are mostly *missing*, since nobody rates everything, and plain SVD needs a complete matrix, so recommenders fit the factors only to the ratings that exist. [Recommenders and ranking](/learn/machine-learning/recommenders-and-ranking) in Phase 5 picks this up.

## PCA from scratch

PCA is the SVD of the centred (and usually **standardised**) data:

1. Subtract each column's mean. Divide by its standard deviation if the columns are in different units, or the column with the biggest numbers dominates.
2. Take the SVD. The rows of $V^\top$ are the **components** (directions), $s_i^2/(n-1)$ is the variance each explains, and $U\Sigma$ (equivalently $X V$) gives each row's **scores**: its coordinates on the new axes.

Back to the pumping stations, with all eight sensors:

```python
import numpy as np
import pandas as pd
from sklearn.decomposition import PCA

def station_readings(n, seed):
    rng = np.random.default_rng(seed)
    load, weather = rng.normal(0, 1, n), rng.normal(0, 1, n)
    noise = lambda sd: rng.normal(0, sd, n)
    return pd.DataFrame({
        "current_a": 40 + 6 * load + noise(1.5),
        "motor_temp_c": 55 + 4 * load + 3 * weather + noise(1.5),
        "bearing_temp_c": 48 + 3 * load + 2.5 * weather + noise(1.5),
        "vibration_mm_s": 2.5 + 0.4 * load + noise(0.25),
        "flow_l_s": 120 + 15 * load + noise(4),
        "pressure_bar": 4 + 0.5 * load + noise(0.15),
        "power_kw": 22 + 3.5 * load + noise(0.8),
        "ambient_c": 14 + 6 * weather + noise(1),
    })

df = station_readings(2_000, 0)
X = df.to_numpy()
Z = (X - X.mean(axis=0)) / X.std(axis=0)                     # standardise: the units differ wildly

U, s, Vt = np.linalg.svd(Z, full_matrices=False)
explained = s ** 2 / np.sum(s ** 2)
scores = Z @ Vt.T                                            # the same as U * s
print("explained variance ratio:", explained.round(3))

sk = PCA().fit(Z)
print("scikit-learn agrees on the variances:", np.allclose(sk.explained_variance_ratio_, explained))
signs = np.sign(np.sum(sk.components_ * Vt, axis=1))
print("components match up to sign:", np.allclose(sk.components_, signs[:, None] * Vt), "signs:", signs)
print(pd.DataFrame(Vt[:2].T, index=df.columns, columns=["PC1", "PC2"]).round(2))
```

Two components explain over 90% of the variance of eight sensors. PC1 loads on everything that rises with load; PC2 is driven by ambient, motor and bearing temperature: the weather. The components agree with scikit-learn's except possibly in sign, which scikit-learn fixes with its own convention.

## How many components?

There's no single right answer; it depends on what the components are for. Common approaches:

- **Cumulative explained variance**: keep enough components for, say, 90% or 95% of the variance. Simple, but the threshold is arbitrary.
- **The scree plot**: plot the variances in order and look for the "elbow" where they level off into noise.
- **Parallel analysis**: shuffle each column independently, which destroys the correlations but keeps each column's spread, and see how much variance components of pure noise explain. Keep the components that beat it.
- **Downstream validation**: if PCA feeds a model, choose $k$ by cross-validating the model (Phase 5).

```python
import matplotlib.pyplot as plt
import numpy as np

rng = np.random.default_rng(0)
n = 2_000
load, weather = rng.normal(0, 1, n), rng.normal(0, 1, n)
X = np.column_stack([6 * load, 4 * load + 3 * weather, 3 * load + 2.5 * weather, 0.4 * load, 15 * load,
                     0.5 * load, 3.5 * load, 6 * weather])
X = X + rng.normal(0, 1, X.shape) * np.array([1.5, 1.5, 1.5, 0.25, 4, 0.15, 0.8, 1])
Z = (X - X.mean(axis=0)) / X.std(axis=0)

def variance_ratios(Z):
    s = np.linalg.svd(Z, compute_uv=False)
    return s ** 2 / np.sum(s ** 2)

real = variance_ratios(Z)
shuffled = np.mean([variance_ratios(np.column_stack([rng.permutation(col) for col in Z.T])) for _ in range(20)], axis=0)
print("real:    ", real.round(3))
print("shuffled:", shuffled.round(3))
print("cumulative:", np.cumsum(real).round(3))
print(f"parallel analysis keeps {np.sum(real > shuffled)} components; 90% of variance needs {np.searchsorted(np.cumsum(real), 0.9) + 1}")

fig, ax = plt.subplots(figsize=(6, 3))
ax.plot(range(1, 9), real, "o-", label="data")
ax.plot(range(1, 9), shuffled, "s--", label="shuffled (noise)")
ax.set_xlabel("component")
ax.set_ylabel("share of variance")
ax.legend()
fig.tight_layout()
plt.show()
```

Here both rules agree on two components, the two real factors. They don't always: with noisier sensors the 90% rule asks for more components, because each sensor's own noise adds variance that no shared factor explains, while parallel analysis keeps only components that beat noise. Neither is wrong; they answer different questions.

## Worked case: spotting a faulty station

PCA's most practical use at the water company is **condition monitoring**. Fit PCA on a period when the stations were known to be healthy. A healthy reading is well described by its two components, so rebuilding it from them loses little. A reading where the sensors disagree with each other in a new way (a bearing heating up while the load doesn't change) can't be rebuilt, and its **reconstruction error** jumps.

```python
import numpy as np

def readings(n, seed, bearing_fault=0.0):
    rng = np.random.default_rng(seed)
    load, weather = rng.normal(0, 1, n), rng.normal(0, 1, n)
    X = np.column_stack([40 + 6 * load, 55 + 4 * load + 3 * weather, 48 + 3 * load + 2.5 * weather + bearing_fault,
                         2.5 + 0.4 * load, 120 + 15 * load, 4 + 0.5 * load, 22 + 3.5 * load, 14 + 6 * weather])
    return X + rng.normal(0, 1, X.shape) * np.array([1.5, 1.5, 1.5, 0.25, 4, 0.15, 0.8, 1])

train = readings(2_000, 0)                                   # a month known to be healthy
mean, std = train.mean(axis=0), train.std(axis=0)            # learned from training data only
_, _, Vt = np.linalg.svd((train - mean) / std, full_matrices=False)
V2 = Vt[:2].T                                                # keep two components

def recon_error(X):
    Z = (X - mean) / std
    return np.sum((Z - Z @ V2 @ V2.T) ** 2, axis=1)          # project onto the components and back

threshold = np.quantile(recon_error(train), 0.99)            # alarm on the top 1% of healthy errors
hot = readings(168, 2, bearing_fault=8.0)
for name, X in [("healthy week", readings(168, 1)), ("bearing running 8 °C hot", hot)]:
    err = recon_error(X)
    print(f"{name:>24}: median error {np.median(err):5.2f}, alarms {np.mean(err > threshold):.0%} of hours")
low, high = train[:, 2].min(), train[:, 2].max()
print(f"\nhot-bearing hours whose bearing temperature is inside the healthy month's range: "
      f"{np.mean((hot[:, 2] > low) & (hot[:, 2] < high)):.0%}")
```

Nearly every reading from the hot bearing is inside the range that sensor showed in the healthy month, because hot days and heavy loads also raise it, so a simple high-temperature limit would miss it. What gives it away is that it no longer agrees with the other sensors, and PCA captures exactly what "agree" means. [Anomaly detection](/learn/machine-learning/anomaly-detection) in Phase 5 builds on this, with alert budgets and other detectors.

## Conditioning: when small changes cause big ones

The ratio of the largest to the smallest singular value is a matrix's **condition number**. It measures how much an error in the inputs can be amplified in the solution of $X\mathbf w = \mathbf y$. A condition number of $10^k$ can cost you about $k$ digits of precision, and for statistics it means the coefficients are poorly determined by the data.

Two nearly identical columns, such as floor area in square metres and the same area from a different survey, make $X$ ill-conditioned:

```python
import numpy as np

rng = np.random.default_rng(3)
n = 200
area = rng.uniform(50, 200, n)
area_survey = area + rng.normal(0, 0.05, n)                    # the same area, measured again
X = np.column_stack([np.ones(n), area, area_survey])
price = 20 + 2.5 * area + rng.normal(0, 15, n)                 # £ thousands

print(f"condition number of X: {np.linalg.cond(X):,.0f}")
print(f"condition number of X^T X: {np.linalg.cond(X.T @ X):,.0f}   (squared: one reason to avoid the normal equation)")
for trial in range(3):
    y = price + rng.normal(0, 1, n)                            # a tiny change in the target
    w = np.linalg.lstsq(X, y, rcond=None)[0]
    print(f"refit {trial}: area {w[1]:+7.2f}, area_survey {w[2]:+7.2f}, sum {w[1] + w[2]:.3f}")
s = np.linalg.svd(X[:, 1:] - X[:, 1:].mean(axis=0), compute_uv=False)
print("singular values of the two centred area columns:", s.round(2))
```

Changing the target by about £1,000 per house (tiny, next to prices of £150,000 to £500,000) swings the two coefficients by more than a whole unit in opposite directions, while their sum, the effect of area, stays steady. The data can't say how to split the effect between two copies of the same measurement. The tiny last singular value shows it: one direction in feature space (area minus area_survey) carries almost no information. The fixes are to drop or combine near-duplicate features, to regularise (ridge regression adds a little to every singular value), or to regress on the top principal components. `np.linalg.lstsq` uses the SVD internally, which is why [Linear algebra for machine learning](/learn/math-for-ml/linear-algebra) recommends it over forming $X^\top X$.

## Common mistakes

- **Forgetting to centre.** Without centring, the first "component" mostly points at the mean.
- **Not standardising mixed units.** Flow in litres per second would dominate pressure in bar purely because its numbers are bigger.
- **Fitting PCA on all the data before a train/test split.** The test rows leak into the components. Fit on the training data, then apply to the rest, as the monitoring example does.
- **Reading meaning into signs or into each component separately.** Signs are arbitrary, and components with similar variances can rotate among themselves.
- **Treating components as causes.** PC1 here matched "load" because the data was built that way. In real data a component is a pattern of correlation, which may or may not be one physical cause.
- **PCA on category codes or very skewed data.** It measures linear structure; encode categories properly and consider log-transforming heavy-tailed columns first.

## How it's done at work

scikit-learn's `PCA` does the centring, the SVD and the sign convention, and its `explained_variance_ratio_`, `components_`, `transform` and `inverse_transform` cover most needs; put it inside a `Pipeline` after a `StandardScaler` so the split is respected (Phase 5). For large or sparse matrices, `TruncatedSVD` and randomised SVD compute only the top components. A reviewer asks: was the data scaled, and was the scaling fitted on training data only? Why this number of components? Are the components stable if you refit on a different month? Is PCA needed at all, or would a simpler feature selection be easier to explain?

## Practice

:::exercise svd-power Power iteration
The **power method** finds a matrix's dominant eigenvector: start with a random vector and repeatedly multiply by the matrix, normalising each time. Directions with smaller eigenvalues shrink relative to the dominant one.

Write `power_iteration(A, n_iter=200, seed=0)` for a symmetric matrix `A`. Start from `rng = np.random.default_rng(seed)` and `v = rng.normal(size=A.shape[0])`, then repeat `v = A @ v; v = v / np.linalg.norm(v)`. Return a tuple `(eigenvalue, v)`, where the eigenvalue is `v @ A @ v` and `v` is flipped if necessary so that its largest-magnitude entry is positive.

@@starter
import numpy as np

def power_iteration(A, n_iter=200, seed=0):
    return 0.0, np.zeros(A.shape[0])

@@solution
import numpy as np

def power_iteration(A, n_iter=200, seed=0):
    rng = np.random.default_rng(seed)
    v = rng.normal(size=A.shape[0])
    for _ in range(n_iter):
        v = A @ v
        v = v / np.linalg.norm(v)
    if v[np.argmax(np.abs(v))] < 0:
        v = -v
    return float(v @ A @ v), v

@@tests
import numpy as np

def test_two_by_two():
    """[[2, 1], [1, 2]] stretches the diagonal by 3"""
    lam, v = power_iteration(np.array([[2.0, 1.0], [1.0, 2.0]]))
    assert np.isclose(lam, 3.0) and np.allclose(v, [2 ** -0.5, 2 ** -0.5])

def test_matches_eigh():
    """Matches NumPy's largest eigenpair on a covariance matrix"""
    rng = np.random.default_rng(1)
    C = np.cov(rng.normal(size=(500, 5)) @ rng.normal(size=(5, 5)), rowvar=False)
    lam, v = power_iteration(C, n_iter=500)
    values, vectors = np.linalg.eigh(C)
    ref = vectors[:, -1] * np.sign(vectors[np.argmax(np.abs(vectors[:, -1])), -1])
    assert np.isclose(lam, values[-1]) and np.allclose(v, ref, atol=1e-6)

def test_unit_length_and_sign():
    """Returns a unit vector whose biggest entry is positive"""
    _, v = power_iteration(np.diag([1.0, -5.0, 2.0]))
    assert np.isclose(np.linalg.norm(v), 1) and v[np.argmax(np.abs(v))] > 0
:::

:::exercise svd-pca PCA with the SVD
Write `pca(X, k)` that centres the columns of `X` (don't standardise), takes the SVD with `np.linalg.svd(..., full_matrices=False)`, and returns a tuple `(components, ratio, scores)`:

- `components`: the first `k` rows of $V^\top$, shape `(k, d)`
- `ratio`: the share of the total variance explained by each of the first `k` components, shape `(k,)`
- `scores`: the centred data projected onto the components, shape `(n, k)`

@@starter
import numpy as np

def pca(X, k):
    X = np.asarray(X, dtype=float)
    return np.zeros((k, X.shape[1])), np.zeros(k), np.zeros((len(X), k))

@@solution
import numpy as np

def pca(X, k):
    X = np.asarray(X, dtype=float)
    Xc = X - X.mean(axis=0)
    U, s, Vt = np.linalg.svd(Xc, full_matrices=False)
    ratio = s ** 2 / np.sum(s ** 2)
    return Vt[:k], ratio[:k], Xc @ Vt[:k].T

@@tests
import numpy as np
from sklearn.decomposition import PCA

def data():
    rng = np.random.default_rng(0)
    return rng.normal(size=(300, 3)) @ np.array([[3.0, 1.0, 0.5, 0.0], [0.0, 2.0, 1.0, 0.5], [0.0, 0.0, 0.5, 2.0]]) + 10

def test_matches_sklearn():
    """Matches scikit-learn up to the sign of each component"""
    X = data()
    comps, ratio, scores = pca(X, 2)
    sk = PCA(n_components=2).fit(X)
    signs = np.sign(np.sum(comps * sk.components_, axis=1))
    assert np.allclose(signs[:, None] * comps, sk.components_)
    assert np.allclose(ratio, sk.explained_variance_ratio_)
    assert np.allclose(signs * scores, sk.transform(X))

def test_centres():
    """Shifting the data doesn't change the components"""
    X = data()
    c1, _, _ = pca(X, 2)
    c2, _, _ = pca(X + 1000, 2)
    assert np.allclose(np.abs(c1), np.abs(c2))

def test_shapes_and_order():
    """Shapes are right and the variances come largest first"""
    comps, ratio, scores = pca(data(), 3)
    assert comps.shape == (3, 4) and ratio.shape == (3,) and scores.shape == (300, 3)
    assert np.all(np.diff(ratio) <= 0)
:::

:::exercise svd-lowrank Low-rank approximation
Write `low_rank(M, k)` returning the best rank-`k` approximation of matrix `M` from its SVD.

Then write `compression_report(M, k)` returning a dictionary with:

- `"relative_error"`: $\lVert M - M_k\rVert / \lVert M\rVert$ (Frobenius norms, `np.linalg.norm`), rounded to 4 decimals
- `"storage_ratio"`: the numbers needed to store $U_k$, the $k$ singular values and $V_k$, divided by the number of entries in `M`, rounded to 4 decimals
- `"energy_kept"`: the share of $\sum s_i^2$ in the first `k` singular values, rounded to 4 decimals

@@starter
import numpy as np

def low_rank(M, k):
    return np.asarray(M, dtype=float)

def compression_report(M, k):
    return {}

@@solution
import numpy as np

def low_rank(M, k):
    U, s, Vt = np.linalg.svd(np.asarray(M, dtype=float), full_matrices=False)
    return U[:, :k] @ np.diag(s[:k]) @ Vt[:k]

def compression_report(M, k):
    M = np.asarray(M, dtype=float)
    s = np.linalg.svd(M, compute_uv=False)
    m, n = M.shape
    return {
        "relative_error": round(float(np.linalg.norm(M - low_rank(M, k)) / np.linalg.norm(M)), 4),
        "storage_ratio": round(k * (m + n + 1) / (m * n), 4),
        "energy_kept": round(float(np.sum(s[:k] ** 2) / np.sum(s ** 2)), 4),
    }

@@tests
import numpy as np

def test_rank():
    """The approximation has rank k"""
    M = np.random.default_rng(0).normal(size=(40, 30))
    assert np.linalg.matrix_rank(low_rank(M, 5)) == 5

def test_exact_for_low_rank_input():
    """A rank-3 matrix is rebuilt exactly from 3 components"""
    rng = np.random.default_rng(1)
    M = rng.normal(size=(50, 3)) @ rng.normal(size=(3, 20))
    assert np.allclose(low_rank(M, 3), M)
    assert compression_report(M, 3)["relative_error"] == 0.0

def test_eckart_young():
    """The error is exactly the discarded energy"""
    M = np.random.default_rng(2).normal(size=(60, 40))
    r = compression_report(M, 10)
    assert np.isclose(r["relative_error"] ** 2, 1 - r["energy_kept"], atol=2e-4)

def test_storage():
    """Rank 10 of a 100 x 200 matrix stores about 15% of the numbers"""
    M = np.random.default_rng(3).normal(size=(100, 200))
    assert compression_report(M, 10)["storage_ratio"] == round(10 * 301 / 20000, 4)
:::

:::exercise svd-monitor Condition monitoring
Write `fit_monitor(train, k, quantile=0.99)` for a 2D array of healthy sensor readings. Standardise with the training mean and standard deviation (`std` with the default `ddof=0`), take the SVD of the standardised data, keep the first `k` rows of $V^\top$, and set an alarm threshold at the given quantile of the training rows' reconstruction errors. Return a dictionary with keys `"mean"`, `"std"`, `"components"` (shape `(k, d)`) and `"threshold"`.

Then write `alarms(monitor, X)` returning a boolean array: `True` where a row's reconstruction error is above the threshold. A row's error is the sum of squared differences between its standardised values `z` and their projection `z @ C.T @ C`, where `C` is the components matrix.

@@starter
import numpy as np

def fit_monitor(train, k, quantile=0.99):
    return {}

def alarms(monitor, X):
    return np.zeros(len(X), dtype=bool)

@@solution
import numpy as np

def _errors(Z, C):
    return np.sum((Z - Z @ C.T @ C) ** 2, axis=1)

def fit_monitor(train, k, quantile=0.99):
    train = np.asarray(train, dtype=float)
    mean, std = train.mean(axis=0), train.std(axis=0)
    Z = (train - mean) / std
    C = np.linalg.svd(Z, full_matrices=False)[2][:k]
    return {"mean": mean, "std": std, "components": C, "threshold": float(np.quantile(_errors(Z, C), quantile))}

def alarms(monitor, X):
    Z = (np.asarray(X, dtype=float) - monitor["mean"]) / monitor["std"]
    return _errors(Z, monitor["components"]) > monitor["threshold"]

@@tests
import numpy as np

def readings(n, seed, fault=0.0):
    rng = np.random.default_rng(seed)
    load, weather = rng.normal(0, 1, n), rng.normal(0, 1, n)
    X = np.column_stack([40 + 6 * load, 55 + 4 * load + 3 * weather, 48 + 3 * load + 2.5 * weather + fault,
                         2.5 + 0.4 * load, 120 + 15 * load, 4 + 0.5 * load, 22 + 3.5 * load, 14 + 6 * weather])
    return X + rng.normal(0, 1, X.shape) * np.array([1.5, 1.5, 1.5, 0.25, 4, 0.15, 0.8, 1])

def test_healthy_rarely_alarms():
    """About 1% of healthy hours raise an alarm"""
    m = fit_monitor(readings(3000, 0), 2)
    assert m["components"].shape == (2, 8)
    assert alarms(m, readings(3000, 0)).mean() <= 0.011
    assert alarms(m, readings(2000, 5)).mean() < 0.03

def test_fault_alarms():
    """A bearing running 8 °C hot raises alarms most of the time"""
    m = fit_monitor(readings(3000, 0), 2)
    assert alarms(m, readings(500, 6, fault=8.0)).mean() > 0.7

def test_uses_training_scaling():
    """Scaling comes from the training data, not the data being checked"""
    m = fit_monitor(readings(3000, 0), 2)
    shifted = readings(500, 7) + np.array([0, 0, 0, 0, 0, 1.0, 0, 0])      # pressure sensor reads 1 bar high
    assert alarms(m, shifted).mean() > 0.5, "standardise new data with the training mean and std"
:::

:::quiz svd-quiz Quick check
? A covariance matrix has eigenvalues 9, 0.5 and 0.5. What does that tell you about the data?
- [x] Almost all the variance lies along one direction
- [ ] The data has three equally important directions
- [ ] The data has nine dimensions
> Each eigenvalue is the variance along its eigenvector: here 9 of 10 units of variance lie along the first.

? You run PCA on flow (litres per second, values around 120) and pressure (bar, around 4) without standardising. What happens?
- [x] The first component is mostly flow, because its numbers are bigger
- [ ] Nothing: PCA doesn't depend on units
- [ ] PCA fails with an error
> PCA maximises variance, and variance depends on units. Standardise columns in different units.

? Two runs of PCA give the same first component with opposite signs. What's wrong?
- [ ] One run has a bug
- [x] Nothing: an eigenvector's sign is arbitrary
- [ ] The data changed
> v and −v are equally valid. Fix a sign convention before comparing or interpreting.

? A regression's two coefficients swing wildly between refits, but their sum is stable. The most likely cause?
- [x] Two nearly identical features make the problem ill-conditioned
- [ ] The learning rate is too high
- [ ] The data isn't centred
> The data can't tell the two features apart, so it can't split the effect between them. Drop one, combine them, or regularise.

? Why fit the monitoring PCA on a healthy period only?
- [x] So the components describe normal behaviour, and faults show up as readings they can't rebuild
- [ ] Because faulty data is smaller
- [ ] PCA can't handle faults
> If faults are in the training data, PCA learns them as normal and stops flagging them.
:::

## What's next

PCA finds structure with linear algebra alone. Most models instead learn by minimising a loss, step by step: [Derivatives and gradient descent](/learn/math-for-ml/calculus-and-gradient-descent) shows how.
