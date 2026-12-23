---
title: Derivatives and gradient descent
summary: Derivatives as slopes, partial derivatives worked by hand, gradients, the chain rule, convexity, and gradient descent in its full-batch, mini-batch and momentum forms. You'll fit linear and logistic regression with it from scratch, with a numerically stable log loss.
minutes: 60
kind: lesson
---

Training a model means finding the parameters that make its **loss** (its error) as small as possible. For most models there's no formula like least squares, so we search: start somewhere, work out which direction is downhill, take a small step, repeat. That's **gradient descent**, and with its variants it trains logistic regression, every neural network from a two-layer classifier to GPT, and the boosted trees of Phase 5 (which take gradient steps in a cleverer space). Not every model uses it: decision trees and random forests are grown by searching over splits, and least squares has its direct solution.

## Derivatives are slopes

The derivative $f'(x)$ is the slope of $f$ at $x$: how fast $f$ changes when $x$ changes a tiny bit. You can estimate it numerically by nudging $x$:

$$
f'(x) \approx \frac{f(x + h) - f(x - h)}{2h}
$$

```python
def f(x):
    return (x - 3) ** 2 + 1

def derivative(func, x, h=1e-5):
    return (func(x + h) - func(x - h)) / (2 * h)

for x in [0, 2, 3, 5]:
    print(f"x = {x}: slope {derivative(f, x):+.3f}")
```

At $x = 3$ the slope is zero: that's the minimum. To the left the slope is negative (going right goes downhill); to the right it's positive.

A few derivative rules you'll see in ML papers:

| Function | Derivative |
| --- | --- |
| $x^n$ | $n x^{n-1}$ |
| $e^x$ | $e^x$ |
| $\ln x$ | $1/x$ |
| $\sigma(x) = 1/(1+e^{-x})$ | $\sigma(x)(1 - \sigma(x))$ |
| $f(g(x))$ (chain rule) | $f'(g(x)) \cdot g'(x)$ |

### Partial derivatives, worked by hand

A loss usually depends on several parameters. A **partial derivative** is the slope with respect to one of them while the others are held fixed. Take a straight line $\hat y = a + bx$ and its mean squared error over $n$ points:

$$
L(a, b) = \frac{1}{n}\sum_i (a + b x_i - y_i)^2
$$

Treat $b$ as a constant and differentiate with respect to $a$, using the chain rule on each squared term (the inside, $a + bx_i - y_i$, has derivative 1 with respect to $a$):

$$
\frac{\partial L}{\partial a} = \frac{1}{n}\sum_i 2(a + b x_i - y_i) \cdot 1 = 2\,\overline{e}
$$

where $e_i = a + bx_i - y_i$ is the error. With respect to $b$, the inside has derivative $x_i$:

$$
\frac{\partial L}{\partial b} = \frac{1}{n}\sum_i 2(a + b x_i - y_i)\,x_i = 2\,\overline{e\,x}
$$

Always check a hand-derived gradient numerically before trusting it. It's how every deep learning library's authors test their gradients:

```python
import numpy as np

rng = np.random.default_rng(0)
x = rng.uniform(0, 10, 50)
y = 3 + 2 * x + rng.normal(0, 1, 50)

def loss(a, b):
    return np.mean((a + b * x - y) ** 2)

a, b, h = 1.0, 0.5, 1e-6
err = a + b * x - y
print(f"by hand:   dL/da = {2 * err.mean():.5f}, dL/db = {2 * (err * x).mean():.5f}")
print(f"numerical: dL/da = {(loss(a + h, b) - loss(a - h, b)) / (2 * h):.5f}, "
      f"dL/db = {(loss(a, b + h) - loss(a, b - h)) / (2 * h):.5f}")
```

## Gradient descent in one dimension

Move **against** the slope, by a step proportional to it:

$$
x \leftarrow x - \eta \, f'(x)
$$

$\eta$ (eta) is the **learning rate**.

```python
import matplotlib.pyplot as plt
import numpy as np

def f(x):
    return (x - 3) ** 2 + 1

def f_prime(x):
    return 2 * (x - 3)

def descend(lr, x=-4.0, steps=25):
    path = [x]
    for _ in range(steps):
        x = x - lr * f_prime(x)
        path.append(x)
    return np.array(path)

xs = np.linspace(-5, 10, 200)
fig, axes = plt.subplots(1, 3, figsize=(12, 3.2), sharey=True)
for ax, lr in zip(axes, [0.05, 0.4, 1.02]):
    path = descend(lr)
    ax.plot(xs, f(xs), color="grey")
    ax.plot(path, f(path), "o-", markersize=3)
    ax.set_title(f"learning rate {lr}: ends at x = {path[-1]:.2f}")
    ax.set_ylim(0, 60)
fig.tight_layout()
plt.show()
```

- Too small, and it crawls.
- Well chosen, and it converges quickly.
- Too large, and it overshoots and **diverges**.

Choosing the learning rate is one of the most important practical decisions when training models, especially neural networks.

## Gradients: many parameters at once

With many parameters, the **gradient** $\nabla L$ is the vector of partial derivatives, one per parameter, each saying how the loss changes if you nudge just that parameter. It points uphill; gradient descent steps the opposite way:

$$
\mathbf{w} \leftarrow \mathbf{w} - \eta \, \nabla L(\mathbf{w})
$$

## Linear regression by gradient descent

For linear regression with mean squared error $L = \frac{1}{n}\lVert \mathbf{y} - X\mathbf{w} \rVert^2$, the gradient is:

$$
\nabla L = -\frac{2}{n} X^\top (\mathbf{y} - X\mathbf{w})
$$

```python
import numpy as np
import pandas as pd

houses = pd.read_csv("data/houses.csv")
features = ["size_sqm", "age_years", "distance_km"]
X_raw = houses[features].to_numpy(float)
X = (X_raw - X_raw.mean(axis=0)) / X_raw.std(axis=0)       # standardise: crucial for gradient descent
X = np.column_stack([np.ones(len(X)), X])
y = houses["price"].to_numpy(float) / 1000                  # in £ thousands

w = np.zeros(X.shape[1])
lr = 0.1
for epoch in range(300):
    residuals = y - X @ w
    gradient = -2 / len(y) * X.T @ residuals
    w -= lr * gradient
    if epoch % 75 == 0:
        print(f"epoch {epoch:>3}: MSE {np.mean(residuals ** 2):,.1f}")

exact = np.linalg.lstsq(X, y, rcond=None)[0]
print("gradient descent:", w.round(2))
print("least squares:   ", exact.round(2))
```

Same answer, found by walking downhill. Without standardising, features on very different scales make the loss surface a long, thin valley, and gradient descent zig-zags painfully (try removing that line).

### Convexity: when downhill always leads to the bottom

The squared error of a linear model is **convex**: shaped like a bowl, with a single minimum and no false bottoms. Gradient descent with a sensible learning rate is guaranteed to reach it from anywhere. Log loss for logistic regression is convex too. Neural networks' losses are not: they have many valleys, and where you end up depends on where you start:

```python
import numpy as np

def f(x):
    return x ** 4 - 3 * x ** 2 + x          # two valleys: a deep one and a shallow one

def f_prime(x):
    return 4 * x ** 3 - 6 * x + 1

for start in [-2.0, 2.0]:
    x = start
    for _ in range(200):
        x -= 0.01 * f_prime(x)
    print(f"start {start:+.0f}: ends at x = {x:+.3f}, f(x) = {f(x):+.3f}")
```

Starting on the right, gradient descent settles in the shallow valley and never finds the deeper one. That's why neural network training uses random restarts, careful initialisation and noisy gradients. In practice, for large networks, most valleys turn out to be nearly as good as each other, which is part of why deep learning works at all.

## Logistic regression from scratch

For classification we predict a **probability** with the sigmoid function, which squashes any number into (0, 1):

$$
p = \sigma(\mathbf{w}^\top \mathbf{x}) = \frac{1}{1 + e^{-\mathbf{w}^\top \mathbf{x}}}
$$

The loss is **log loss** (cross-entropy), which punishes confident wrong predictions heavily:

$$
L = -\frac{1}{n}\sum_i \big[ y_i \ln p_i + (1 - y_i) \ln(1 - p_i) \big]
$$

Its gradient is wonderfully simple: $\nabla L = \frac{1}{n} X^\top (\mathbf{p} - \mathbf{y})$.

```python
import numpy as np
import pandas as pd

houses = pd.read_csv("data/houses.csv")
y = (houses["price"] > houses["price"].median()).to_numpy(int)       # 1 = above-median price
X_raw = houses[["size_sqm", "distance_km", "age_years"]].to_numpy(float)
X = np.column_stack([np.ones(len(y)), (X_raw - X_raw.mean(axis=0)) / X_raw.std(axis=0)])

def sigmoid(z):
    return np.exp(-np.logaddexp(0, -z))          # 1 / (1 + e^-z), without overflow for large |z|

w = np.zeros(X.shape[1])
for step in range(2000):
    p = sigmoid(X @ w)
    w -= 0.5 * X.T @ (p - y) / len(y)

z = X @ w
p = sigmoid(z)
log_loss = np.mean(np.logaddexp(0, z) - y * z)    # log loss computed from z: never log(0)
accuracy = ((p > 0.5) == y).mean()
print("weights (intercept, size, distance, age):", w.round(2))
print(f"log loss {log_loss:.3f} (a coin-flip model scores {np.log(2):.3f}), accuracy {accuracy:.1%}")
```

That's a complete logistic regression, the most important baseline model in this course, in about ten lines. In Phase 5 you'll use scikit-learn's version, which adds regularisation and better optimisers. [Maximum likelihood](/learn/math-for-ml/maximum-likelihood) explains where log loss comes from.

### Computing it without overflow

The textbook formulas break on a computer at the extremes. `np.exp(-z)` overflows to infinity once $z$ is below about −709, with a `RuntimeWarning`; and once a probability rounds to exactly 0 or 1, $\ln p$ or $\ln(1 - p)$ is $-\infty$, so one confident mistake makes the whole loss infinite. Both happen in practice with large weights or unscaled features. The fix is to work with $z$ (the **logit**) instead of $p$ wherever you can:

$$
-\big[y \ln p + (1 - y)\ln(1 - p)\big] = \ln(1 + e^{z}) - y z
$$

and `np.logaddexp(0, z)` computes $\ln(1 + e^z)$ without ever forming a huge number. For the same reason, NumPy has `np.log1p(x)` for $\ln(1 + x)$ when $x$ is tiny (where `np.log(1 + x)` would lose most of its digits) and `np.expm1`; SciPy has `scipy.special.expit` (a stable sigmoid) and `scipy.special.log_expit`.

```python
import numpy as np
from scipy import special

for z in [-800.0, -30.0, 0.0, 30.0]:
    p = special.expit(z)                                     # a stable sigmoid
    with np.errstate(divide="ignore"):                       # silence the log(0) warning to show the result
        from_p = -np.log(p)                                  # log loss when y = 1, from the probability
    from_z = np.logaddexp(0, z) - z                          # the same loss, from z
    print(f"z = {z:>6}: p = {p:.3g}, loss from p = {from_p:.4g}, loss from z = {from_z:.4g}")

x = 1e-12
print(f"log(1 + x) = {np.log(1 + x):.6e}, log1p(x) = {np.log1p(x):.6e}  (true value: 1e-12 minus a tiny bit)")
```

The probability-based loss says "infinitely wrong" for $z = -800$; the logit-based one says 800, which is the honest answer and still has a usable gradient. Every serious library computes losses from logits for this reason, which is why PyTorch's `BCEWithLogitsLoss` exists alongside `BCELoss`.

## Mini-batches, stochastic gradient descent and momentum

Each step above used every row to compute the gradient: **full-batch** gradient descent. With millions of rows that's expensive, and it isn't necessary. A gradient computed on a random **mini-batch** of, say, 32 rows is a noisy but unbiased estimate of the full one, and it's thousands of times cheaper. **Stochastic gradient descent** (SGD) takes many cheap, noisy steps instead of a few expensive, exact ones. One pass through the shuffled data is an **epoch**.

```python
import numpy as np
import pandas as pd

houses = pd.read_csv("data/houses.csv")
X_raw = houses[["size_sqm", "age_years", "distance_km"]].to_numpy(float)
X = np.column_stack([np.ones(len(X_raw)), (X_raw - X_raw.mean(axis=0)) / X_raw.std(axis=0)])
y = houses["price"].to_numpy(float) / 1000
exact = np.linalg.lstsq(X, y, rcond=None)[0]

rng = np.random.default_rng(0)
w = np.zeros(X.shape[1])
batch, lr = 32, 0.05
for epoch in range(20):
    order = rng.permutation(len(y))                       # shuffle every epoch
    for start in range(0, len(y), batch):
        rows = order[start:start + batch]
        err = X[rows] @ w - y[rows]
        w -= lr * 2 * X[rows].T @ err / len(rows)
    if epoch in (0, 4, 19):
        print(f"epoch {epoch + 1:>2}: MSE {np.mean((X @ w - y) ** 2):,.1f}")
print(f"best possible MSE {np.mean((X @ exact - y) ** 2):,.1f}; weights {w.round(1)} v exact {exact.round(1)}")

w_full = np.zeros(X.shape[1])
for step in range(5):                                         # the same compute as five epochs of mini-batches
    w_full -= lr * 2 * X.T @ (X @ w_full - y) / len(y)
print(f"full-batch, 5 steps: MSE {np.mean((X @ w_full - y) ** 2):,.1f}")
```

Five epochs of mini-batches get SGD within a fraction of a percent of the best possible MSE. Five full-batch steps cost the same compute and are still far from it, because each one is a single small step. The noise means SGD never settles exactly: it jitters around the minimum, which is why training schedules **reduce the learning rate** over time. The noise also helps on non-convex losses, shaking the weights out of shallow valleys.

**Momentum** adds a running average of recent gradients to each step, like a ball rolling downhill that keeps its speed: $\mathbf{v} \leftarrow \beta\mathbf{v} + \nabla L$, then $\mathbf{w} \leftarrow \mathbf{w} - \eta\mathbf{v}$, with $\beta$ typically 0.9. In a long, thin valley the gradient's zig-zag across the valley cancels out in the average while its steady component along the valley floor builds up, so momentum moves much faster towards the minimum. **Adam**, the default optimiser for neural networks, combines momentum with a separate, automatically adapted step size for each parameter. You'll use both in Phase 7.

## The chain rule and backpropagation

Neural networks are functions inside functions: $L(\sigma(W_2\,\sigma(W_1 x)))$. The **chain rule** says the derivative of a composition is the product of the derivatives of its parts. **Backpropagation** applies the chain rule layer by layer from the loss backwards, computing every gradient in one efficient pass. Libraries like PyTorch do it automatically ("autograd"), and you'll implement it by hand in NumPy at the start of Phase 7.

## Practice

:::exercise calc-derivative Numerical derivative
Write `derivative(f, x, h=1e-5)` using the central difference formula, and `gradient(f, point, h=1e-5)` that returns a NumPy array of partial derivatives of a function of a vector, by nudging one coordinate at a time.

@@starter
import numpy as np

def derivative(f, x, h=1e-5):
    return 0.0

def gradient(f, point, h=1e-5):
    point = np.asarray(point, dtype=float)
    return np.zeros_like(point)

@@solution
import numpy as np

def derivative(f, x, h=1e-5):
    return (f(x + h) - f(x - h)) / (2 * h)

def gradient(f, point, h=1e-5):
    point = np.asarray(point, dtype=float)
    grad = np.zeros_like(point)
    for i in range(len(point)):
        step = np.zeros_like(point)
        step[i] = h
        grad[i] = (f(point + step) - f(point - step)) / (2 * h)
    return grad

@@tests
import math
import numpy as np

def test_derivative():
    """Matches known derivatives"""
    assert math.isclose(derivative(lambda x: x ** 3, 2.0), 12.0, rel_tol=1e-6)
    assert math.isclose(derivative(math.exp, 1.0), math.e, rel_tol=1e-6)
    assert math.isclose(derivative(math.sin, 0.0), 1.0, rel_tol=1e-6)

def test_gradient():
    """Gradient of x² + 3y² at (1, 2) is (2, 12)"""
    g = gradient(lambda v: v[0] ** 2 + 3 * v[1] ** 2, [1.0, 2.0])
    assert np.allclose(g, [2.0, 12.0], atol=1e-4)
:::

:::exercise calc-gd Gradient descent
Write `gradient_descent(grad, start, lr, steps)` that starts at the NumPy array `start`, applies `x = x - lr * grad(x)` for `steps` iterations, and returns a tuple `(final_x, history)` where `history` is a list of the **positions** visited, including the start (so it has `steps + 1` entries). Store copies, so later updates don't change earlier entries.

@@starter
import numpy as np

def gradient_descent(grad, start, lr, steps):
    x = np.asarray(start, dtype=float)
    history = [x.copy()]
    return x, history

@@solution
import numpy as np

def gradient_descent(grad, start, lr, steps):
    x = np.asarray(start, dtype=float)
    history = [x.copy()]
    for _ in range(steps):
        x = x - lr * grad(x)
        history.append(x.copy())
    return x, history

@@tests
import numpy as np

def bowl_grad(v):
    # gradient of (x - 1)² + 2(y + 3)²
    return np.array([2 * (v[0] - 1), 4 * (v[1] + 3)])

def test_converges():
    """Finds the minimum of a bowl at (1, -3)"""
    x, history = gradient_descent(bowl_grad, [5.0, 5.0], 0.1, 200)
    assert np.allclose(x, [1, -3], atol=1e-4)
    assert len(history) == 201

def test_history_starts_at_start():
    """History begins at the start point and isn't aliased"""
    _, history = gradient_descent(bowl_grad, [5.0, 5.0], 0.1, 3)
    assert np.allclose(history[0], [5, 5]) and not np.allclose(history[0], history[1])

def test_diverges():
    """Too large a learning rate diverges"""
    x, _ = gradient_descent(bowl_grad, [5.0, 5.0], 0.6, 50)
    assert np.abs(x).max() > 1e3
:::

:::exercise calc-logreg Log loss and its gradient
Write two functions for logistic regression:

- `log_loss(y, p, eps=1e-15)`: mean log loss, clipping `p` to `[eps, 1 - eps]` first so `log(0)` can't happen. Return a float.
- `fit_logistic(X, y, lr, steps)`: `X` already includes a column of ones. Start with zero weights and run `steps` gradient descent updates with gradient $X^\top(\sigma(X\mathbf{w}) - \mathbf{y}) / n$. Return the weights.

@@starter
import numpy as np

def log_loss(y, p, eps=1e-15):
    return 0.0

def fit_logistic(X, y, lr, steps):
    return np.zeros(X.shape[1])

@@solution
import numpy as np

def log_loss(y, p, eps=1e-15):
    y = np.asarray(y, dtype=float)
    p = np.clip(np.asarray(p, dtype=float), eps, 1 - eps)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))

def fit_logistic(X, y, lr, steps):
    w = np.zeros(X.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-(X @ w)))
        w -= lr * X.T @ (p - y) / len(y)
    return w

@@tests
import math
import numpy as np

def test_log_loss_values():
    """Log loss for simple cases"""
    assert math.isclose(log_loss([1, 0], [0.5, 0.5]), math.log(2))
    assert log_loss([1], [0.99]) < 0.02
    assert math.isfinite(log_loss([1, 0], [0.0, 1.0])), "clip p so log(0) doesn't happen"

def test_fit():
    """Learns a separable relationship"""
    rng = np.random.default_rng(0)
    x = rng.normal(0, 1, 400)
    y = (x + rng.normal(0, 0.5, 400) > 0).astype(float)
    X = np.column_stack([np.ones(400), x])
    w = fit_logistic(X, y, 0.5, 2000)
    p = 1 / (1 + np.exp(-(X @ w)))
    assert w[1] > 1.5, w
    assert log_loss(y, p) < 0.35
:::

:::exercise calc-minibatch Mini-batch gradient descent
Write `minibatch_sgd(X, y, lr, batch_size, epochs, seed)` for linear regression with mean squared error. `X` already includes a column of ones. Start from zero weights and `rng = np.random.default_rng(seed)`. For each epoch, shuffle the row order with `rng.permutation(len(y))`, then walk through it in consecutive slices of `batch_size` rows (the last slice may be smaller). For each slice, update `w -= lr * 2 * Xb.T @ (Xb @ w - yb) / len(yb)`. Return the final weights.

@@starter
import numpy as np

def minibatch_sgd(X, y, lr, batch_size, epochs, seed):
    return np.zeros(X.shape[1])

@@solution
import numpy as np

def minibatch_sgd(X, y, lr, batch_size, epochs, seed):
    rng = np.random.default_rng(seed)
    w = np.zeros(X.shape[1])
    for _ in range(epochs):
        order = rng.permutation(len(y))
        for start in range(0, len(y), batch_size):
            rows = order[start:start + batch_size]
            Xb, yb = X[rows], y[rows]
            w -= lr * 2 * Xb.T @ (Xb @ w - yb) / len(yb)
    return w

@@tests
import numpy as np

def data():
    rng = np.random.default_rng(0)
    x = rng.normal(0, 1, (500, 2))
    X = np.column_stack([np.ones(500), x])
    return X, X @ np.array([1.0, 2.0, -3.0]) + rng.normal(0, 0.5, 500)

def test_close_to_least_squares():
    """A few epochs get close to the least-squares answer"""
    X, y = data()
    w = minibatch_sgd(X, y, 0.02, 16, 10, 1)
    assert np.allclose(w, np.linalg.lstsq(X, y, rcond=None)[0], atol=0.1), w

def test_full_batch_is_gradient_descent():
    """A batch as big as the data is ordinary gradient descent"""
    X, y = data()
    w = minibatch_sgd(X, y, 0.1, len(y), 3, 2)
    ref = np.zeros(3)
    for _ in range(3):
        ref -= 0.1 * 2 * X.T @ (X @ ref - y) / len(y)
    assert np.allclose(w, ref)

def test_reproducible_and_uneven_batches():
    """Same seed, same answer; a last batch smaller than the rest is used, not dropped"""
    X, y = data()
    a = minibatch_sgd(X[:50], y[:50], 0.05, 16, 2, 3)
    assert np.allclose(a, minibatch_sgd(X[:50], y[:50], 0.05, 16, 2, 3))
    rng, ref = np.random.default_rng(3), np.zeros(3)
    for _ in range(2):
        order = rng.permutation(50)
        for start in range(0, 50, 16):
            r = order[start:start + 16]
            ref -= 0.05 * 2 * X[r].T @ (X[r] @ ref - y[r]) / len(r)
    assert np.allclose(a, ref)

@@hint
`range(0, len(y), batch_size)` gives each slice's start; `order[start:start + batch_size]` is safe at the end.
:::

:::quiz calc-quiz Quick check
? At a minimum of a smooth function, the derivative is:
- [x] Zero
- [ ] Positive
- [ ] Negative
> The slope is flat at the bottom.

? In gradient descent, why do we subtract the gradient?
- [x] The gradient points uphill, so its negative points downhill
- [ ] To make the numbers smaller
- [ ] It's a convention with no reason
> We want to decrease the loss.

? Gradient descent's loss is increasing and exploding. The most likely fix?
- [x] Lower the learning rate
- [ ] Raise the learning rate
- [ ] Train for more steps
> Too-large steps overshoot the minimum.

? Gradient descent on a neural network's loss ends in a different place from each random start. Why can't that happen for linear regression's squared error?
- [x] The squared error of a linear model is convex: one bowl, one minimum
- [ ] Linear regression uses a smaller learning rate
- [ ] Neural networks use mini-batches
> Non-convex losses have many valleys; convex ones have a single bottom that every downhill path reaches.

? Why compute log loss from the logit z with `np.logaddexp(0, z) - y * z` rather than from p?
- [x] Once p rounds to exactly 0 or 1, log(p) is infinite; the logit form stays finite and accurate
- [ ] It's faster but gives a different answer
- [ ] Logits are always between 0 and 1
> It's the same quantity, computed without the rounding that breaks the textbook formula at the extremes.

? Why standardise features before gradient descent?
- [x] Features on similar scales make the loss surface rounder, so gradient descent converges much faster
- [ ] It changes what the model can learn
- [ ] It's only needed for neural networks
> It's standard practice for any gradient-based model.
:::
