---
title: "Maximum likelihood: where loss functions come from"
summary: Fit any probability model to data by asking which parameters make the data most probable. Log-likelihoods, fitting by hand and with scipy.optimize, why squared error and log loss are likelihoods, standard errors from curvature, censored data, AIC, and regularisation as a prior.
minutes: 70
kind: lesson
---

An energy supplier's customer-service centre needs to know how many calls arrive in each quarter of an hour, so it can roster enough people. Its engineering team needs the average life of the pumps it installs, but many of the pumps in its study are still running and have no failure time yet. Its fraud team wants a model that turns a payment's features into a probability.

These look like three different problems. They're one: choose a probability model, then choose the parameters that make the data you actually saw **as probable as possible**. That's **maximum likelihood estimation** (MLE), and it's where the loss functions you'll minimise for the rest of the course come from. You've used distributions with known parameters in [Probability distributions](/learn/math-for-ml/distributions); this lesson works backwards from data to parameters.

## Likelihood is probability, read the other way

A supplier sends a batch of 400 parts and your inspectors find 9 defective. If each part is defective with probability $p$, independently, the probability of exactly this sequence of results is

$$
L(p) = p^{9} (1 - p)^{391}
$$

Read as a function of the data with $p$ fixed, that's a probability. Read as a function of $p$ with the data fixed, it's the **likelihood** of $p$. It is not a probability distribution over $p$ (it doesn't sum to 1 across values of $p$); it's a score for how well each value of $p$ explains what happened.

```python
import matplotlib.pyplot as plt
import numpy as np

k, n = 9, 400
p = np.linspace(0.001, 0.08, 400)
likelihood = p ** k * (1 - p) ** (n - k)

for value in [0.01, 0.0225, 0.04]:
    print(f"p = {value:.4f}: likelihood {value ** k * (1 - value) ** (n - k):.3e}")
print(f"the maximum is at p = {p[likelihood.argmax()]:.4f}; k / n = {k / n:.4f}")

fig, ax = plt.subplots(figsize=(7, 3))
ax.plot(p, likelihood)
ax.axvline(k / n, color="grey", linestyle="--")
ax.set_xlabel("defect rate p")
ax.set_ylabel("likelihood")
ax.set_title("9 defects in 400 parts: which p explains it best?")
fig.tight_layout()
plt.show()
```

The peak is at 9/400 = 2.25%, the observed rate. That's reassuring: maximum likelihood agrees with common sense when common sense has an answer. Its value is that it keeps working when common sense runs out.

## Work with the log-likelihood

The likelihoods above are tiny numbers. With tens of thousands of observations, the product of their probabilities is smaller than the smallest number a float can hold:

```python
import numpy as np

rng = np.random.default_rng(0)
outcomes = rng.random(50_000) < 0.0225              # a year's inspections: 50,000 parts
p = 0.0225
probs = np.where(outcomes, p, 1 - p)                # the probability of each observed result

print("product of probabilities:", np.prod(probs))
print("sum of log probabilities:", np.log(probs).sum())
```

The product **underflows** to exactly 0, so every value of $p$ would look equally bad. Taking logs turns the product into a sum, which is numerically safe, and because log is increasing, the $p$ that maximises the log-likelihood also maximises the likelihood. For the defect example:

$$
\ell(p) = \log L(p) = k \log p + (n - k)\log(1 - p)
$$

Setting the derivative to zero, $\frac{k}{p} - \frac{n-k}{1-p} = 0$, gives $\hat p = k/n$. The hat means "estimate".

The same recipe for **Poisson** counts $x_1, \dots, x_n$ with rate $\lambda$, where $P(x) = \lambda^x e^{-\lambda}/x!$:

$$
\ell(\lambda) = \sum_i \big(x_i \log\lambda - \lambda - \log x_i!\big), \qquad
\frac{d\ell}{d\lambda} = \frac{\sum_i x_i}{\lambda} - n = 0 \;\Rightarrow\; \hat\lambda = \bar x
$$

The maximum likelihood estimate of a Poisson rate is the sample mean. Again, common sense, now with a reason.

## Fitting numerically with scipy.optimize

Most models don't have a tidy formula, so in practice you hand the **negative** log-likelihood to an optimiser (optimisers minimise by convention). Here are 20 weeks of Monday-morning call counts for the 09:00 to 09:15 slot:

```python
import numpy as np
from scipy import optimize, stats

calls = np.array([14, 9, 12, 11, 17, 10, 13, 12, 8, 15, 11, 13, 16, 12, 10, 14, 12, 9, 13, 15])

def poisson_nll(lam):
    if lam <= 0:
        return np.inf                                   # rates must be positive
    return -stats.poisson.logpmf(calls, lam).sum()

result = optimize.minimize_scalar(poisson_nll, bounds=(0.01, 50), method="bounded")
print(f"numerical MLE {result.x:.4f}, sample mean {calls.mean():.4f}")

# For several parameters, use minimize. Optimising log(rate) keeps the rate positive without bounds.
result = optimize.minimize(lambda v: poisson_nll(np.exp(v[0])), x0=[0.0])
print(f"via log-rate: {np.exp(result.x[0]):.4f}, converged: {result.success}")
```

Two habits worth copying: return `np.inf` (or reparameterise) when a parameter leaves its valid range, and always check `result.success`. An optimiser that stopped early returns a number that looks just as confident as a correct one.

## How sure are you? Standard errors from curvature

A sharp peak in the log-likelihood means the data rules out other values quickly; a flat one means many values explain the data almost equally well. The **curvature** at the peak (minus the second derivative of $\ell$, called the **observed information**) measures sharpness, and for large samples

$$
\text{SE}(\hat\theta) \approx \frac{1}{\sqrt{-\ell''(\hat\theta)}}
$$

```python
import numpy as np
from scipy import stats

calls = np.array([14, 9, 12, 11, 17, 10, 13, 12, 8, 15, 11, 13, 16, 12, 10, 14, 12, 9, 13, 15])
lam_hat = calls.mean()

def loglik(lam):
    return stats.poisson.logpmf(calls, lam).sum()

h = 1e-3
curvature = -(loglik(lam_hat + h) - 2 * loglik(lam_hat) + loglik(lam_hat - h)) / h ** 2
se = 1 / np.sqrt(curvature)
print(f"rate {lam_hat:.2f} calls per slot, SE from curvature {se:.3f}, formula sqrt(rate / n) {np.sqrt(lam_hat / len(calls)):.3f}")
print(f"approximate 95% interval: {lam_hat - 1.96 * se:.2f} to {lam_hat + 1.96 * se:.2f}")
```

The numerical curvature matches the textbook formula. This is how statistical packages produce the standard errors next to every fitted coefficient, and why those standard errors are only approximations: they assume the log-likelihood is close to a parabola near its peak, which fails with small samples or when the estimate sits on a boundary (like a defect rate of 0).

## The loss functions you already know are likelihoods

### Squared error is a normal likelihood

Suppose $y_i = \mathbf{w}^\top\mathbf{x}_i + \varepsilon_i$ with normal noise $\varepsilon_i \sim N(0, \sigma^2)$. The log-likelihood is

$$
\ell(\mathbf{w}, \sigma) = -n \log\sigma - \frac{1}{2\sigma^2}\sum_i (y_i - \mathbf{w}^\top\mathbf{x}_i)^2 + \text{const}
$$

Whatever $\sigma$ is, the $\mathbf{w}$ that maximises this is the one that minimises the **sum of squared errors**. Least squares *is* maximum likelihood under normal noise. The cell checks it against `np.linalg.lstsq`, NumPy's least-squares solver, which [Linear algebra for machine learning](/learn/math-for-ml/linear-algebra) explains:

```python
import numpy as np
import pandas as pd
from scipy import optimize

houses = pd.read_csv("data/houses.csv")
X = np.column_stack([np.ones(len(houses)), houses[["size_sqm", "age_years", "distance_km"]]])
y = houses["price"].to_numpy(float) / 1000                       # £ thousands

def normal_nll(params):
    w, log_sigma = params[:-1], params[-1]
    resid = y - X @ w
    return len(y) * log_sigma + 0.5 * np.sum(resid ** 2) / np.exp(2 * log_sigma)

fit = optimize.minimize(normal_nll, x0=np.r_[np.zeros(X.shape[1]), 3.0], method="BFGS")
w_lstsq = np.linalg.lstsq(X, y, rcond=None)[0]
print("by maximum likelihood:", fit.x[:-1].round(3))
print("by least squares:     ", w_lstsq.round(3))
print(f"sigma: {np.exp(fit.x[-1]):.2f}, which is the RMSE {np.sqrt(np.mean((y - X @ w_lstsq) ** 2)):.2f}")
```

The same reasoning tells you when squared error is the *wrong* loss: when the noise has fat tails (one huge error dominates the sum), or when its size grows with the prediction (house prices, order values). Then a different likelihood, such as a log-normal or a Laplace one, gives a better-suited loss.

### Log loss is a Bernoulli likelihood

For a yes/no outcome $y_i$ predicted with probability $p_i$, the probability of what happened is $p_i$ if $y_i = 1$ and $1 - p_i$ if $y_i = 0$, which is $p_i^{y_i}(1-p_i)^{1-y_i}$. Its negative log, averaged, is exactly the **log loss** you'll minimise with gradient descent in [Derivatives and gradient descent](/learn/math-for-ml/calculus-and-gradient-descent):

$$
-\frac{1}{n}\sum_i \big[y_i \log p_i + (1 - y_i)\log(1 - p_i)\big]
$$

So logistic regression is maximum likelihood with $p_i = \sigma(\mathbf{w}^\top \mathbf{x}_i)$. A water company tests pumps at different temperatures and ages; here's a fit by hand, checked against statsmodels, which fits the same model by maximum likelihood and reports standard errors from the curvature:

```python
import numpy as np
import statsmodels.api as sm
from scipy import optimize

rng = np.random.default_rng(4)
n = 600
temp = rng.uniform(5, 35, n)                            # water temperature, °C
age = rng.uniform(0, 10, n)                             # pump age, years
X = np.column_stack([np.ones(n), temp, age])
true_w = np.array([-4.0, 0.08, 0.25])
failed = (rng.random(n) < 1 / (1 + np.exp(-X @ true_w))).astype(float)

def bernoulli_nll(w):
    z = X @ w
    return np.sum(np.logaddexp(0, z) - failed * z)      # -log-likelihood, written to avoid overflow

ours = optimize.minimize(bernoulli_nll, x0=np.zeros(3), method="BFGS")
ref = sm.Logit(failed, X).fit(disp=0)
print("our MLE:    ", ours.x.round(4))
print("statsmodels:", ref.params.round(4))
print("std errors: ", ref.bse.round(4))
print("true values:", true_w)
```

The line `np.logaddexp(0, z) - y * z` is the Bernoulli negative log-likelihood rearranged so that large $|z|$ can't overflow; it's what libraries do internally. The estimates are within a standard error or two of the true values, which is what standard errors promise.

## Censored data: the pumps that haven't failed yet

The engineering team installed 60 pumps and watched them for 24 months. 36 failed during the study; 24 were still running at the end. A pump still running at 24 months is **censored**: you know its life is *longer* than 24 months, not what it is.

Both obvious shortcuts are wrong. Averaging only the failures ignores the longest-lived pumps; treating the censored pumps as if they failed at 24 months cuts their lives short. Maximum likelihood handles it cleanly: a failure at time $t$ contributes its density $f(t)$, and a pump still running at time $c$ contributes the probability of surviving that long, $S(c) = P(T > c)$.

For an exponential life with rate $\lambda$ (mean life $1/\lambda$), $\log f(t) = \log\lambda - \lambda t$ and $\log S(c) = -\lambda c$, so

$$
\ell(\lambda) = d\log\lambda - \lambda \sum_i t_i \quad\Rightarrow\quad \hat\lambda = \frac{d}{\sum_i t_i}
$$

where $d$ is the number of failures and $\sum_i t_i$ is the total time **every** pump was observed, failed or not.

```python
import numpy as np
from scipy import stats

rng = np.random.default_rng(11)
true_mean_life = 30                                      # months
life = rng.exponential(true_mean_life, 60)
study_end = 24
failed = life <= study_end
observed = np.minimum(life, study_end)                   # what you actually record

print(f"{failed.sum()} failed, {(~failed).sum()} still running at {study_end} months")
print(f"mean of the failures only:          {observed[failed].mean():5.1f} months")
print(f"censored pumps treated as failures: {observed.mean():5.1f} months")
mle = observed.sum() / failed.sum()
print(f"maximum likelihood (time / failures): {mle:5.1f} months   (true value {true_mean_life})")
rate, d = 1 / mle, failed.sum()
print(f"approximate 95% interval: {1 / (rate * (1 + 1.96 / d ** 0.5)):.1f} to {1 / (rate * (1 - 1.96 / d ** 0.5)):.1f} months")

data = stats.CensoredData(uncensored=observed[failed], right=observed[~failed])
loc, scale = stats.expon.fit(data, floc=0)
print(f"scipy.stats with CensoredData:        {scale:5.1f} months")
```

The naive answers are badly biased downwards, to a third and a half of the true mean life. The likelihood that respects censoring gives 25 months: not exactly 30, because 36 failures is not much data, but its interval comfortably includes the truth. scipy's `CensoredData` gives the same estimate. Censoring is everywhere: customers who haven't churned yet, loans not yet repaid or defaulted, patients still alive at the end of a trial. Survival analysis is the branch of statistics built on this idea.

## Choosing between models: AIC

Back at the call centre, the daily total of calls varies more than a Poisson model allows: storms, outages and price-change letters make some days much busier. You can compare models by their maximised log-likelihood, but a model with more parameters always fits at least as well, so you need a penalty. The **Akaike information criterion** is

$$
\text{AIC} = 2k - 2\ell(\hat\theta)
$$

where $k$ is the number of parameters. Lower is better. The **negative binomial** distribution is the standard model for overdispersed counts: it has a mean $\mu$ and a size $r$, with variance $\mu + \mu^2/r$, so it becomes Poisson as $r$ grows.

```python
import numpy as np
from scipy import optimize, stats

rng = np.random.default_rng(21)
busy = rng.gamma(shape=8, scale=1 / 8, size=120)          # how busy each of 120 days is
daily_calls = rng.poisson(900 * busy)
print(f"mean {daily_calls.mean():.0f}, variance {daily_calls.var(ddof=1):,.0f} (Poisson says they're equal)")

lam = daily_calls.mean()
ll_pois = stats.poisson.logpmf(daily_calls, lam).sum()

def nb_nll(v):
    mu, r = np.exp(v)
    return -stats.nbinom.logpmf(daily_calls, r, r / (r + mu)).sum()     # scipy's nbinom uses (size, prob)

fit = optimize.minimize(nb_nll, x0=[np.log(lam), np.log(10.0)], method="Nelder-Mead")
mu, r = np.exp(fit.x)
ll_nb = -fit.fun
print(f"Poisson:           log-likelihood {ll_pois:9.1f}, AIC {2 * 1 - 2 * ll_pois:8.1f}")
print(f"negative binomial: log-likelihood {ll_nb:9.1f}, AIC {2 * 2 - 2 * ll_nb:8.1f} (mu {mu:.0f}, r {r:.1f})")

print(f"days busier than the Poisson model's 95th percentile: {(daily_calls > stats.poisson.ppf(0.95, lam)).mean():.0%}")
print("\n95th percentile of daily calls, used to plan staffing:")
print(f"  Poisson {stats.poisson.ppf(0.95, lam):.0f}, negative binomial {stats.nbinom.ppf(0.95, r, r / (r + mu)):.0f}, "
      f"observed {np.percentile(daily_calls, 95):.0f}")
```

AIC prefers the negative binomial by a huge margin, and the consequence is practical: a rota built on the Poisson model's 95th percentile would leave the centre short-staffed on 40% of days, not one in twenty. The mean was right; the **shape** was wrong. AIC only compares models fitted to the **same data**: you can't compare the AIC of a model of calls with one of log-calls.

## Regularisation is a prior

A new supplier's first batch of 40 parts has no defects. The MLE of its defect rate is $0/40 = 0$, which nobody believes: you know suppliers like this one usually run at 1% to 4%. Maximum likelihood uses only the data in front of it.

Adding a **prior** belief about the parameter and maximising $\log L(\theta) + \log \text{prior}(\theta)$ gives the **maximum a posteriori** (MAP) estimate. With a beta prior on a rate, which behaves like $a$ imaginary defects and $b$ imaginary good parts, the MAP estimate is

$$
\hat p_{\text{MAP}} = \frac{k + a - 1}{n + a + b - 2}
$$

```python
k, n = 0, 40
a, b = 2, 60                       # a prior that peaks near 2%, worth about 60 parts of evidence

print(f"MLE: {k / n:.2%}")
print(f"MAP: {(k + a - 1) / (n + a + b - 2):.2%}")
for n_big, k_big in [(400, 0), (4_000, 30)]:
    print(f"after {n_big:,} parts with {k_big} defects: MLE {k_big / n_big:.2%}, MAP {(k_big + a - 1) / (n_big + a + b - 2):.2%}")
```

With little data the prior dominates; with lots, the data does. The same idea is hiding in the regularised models of Phase 5. **Ridge** regression adds $\alpha\sum_j w_j^2$ to the squared error: that's exactly the MAP estimate with a normal prior centred on zero on every weight. **Lasso**'s $\alpha\sum_j |w_j|$ is a Laplace prior. And the "shrink towards average" step in [Project: a first football model, tested honestly](/learn/math-for-ml/project-first-match-model), at the end of this phase, is the same move. [Bayesian inference](/learn/math-for-ml/bayesian-inference) keeps the whole distribution instead of only its peak.

## Common mistakes

- **Multiplying probabilities** instead of adding log-probabilities. The product underflows to 0 and every parameter looks equally good.
- **Letting the optimiser wander out of range.** A negative rate or a probability above 1 gives `nan`, and some optimisers carry on regardless. Reparameterise (log for positive values, logit for probabilities) or return `np.inf`.
- **Trusting a fit without checking `success`**, or starting far from sensible values. Start from simple estimates such as the sample mean.
- **Dropping censored observations**, or treating them as events. Both bias the answer, as the pumps showed.
- **Getting the mean right and the shape wrong.** A model can match the average and badly miss the tails, which is where staffing, stock and risk decisions live.
- **Over-trusting curvature standard errors** with small samples or estimates on a boundary.

## How it's done at work

You rarely write the likelihood yourself. statsmodels fits generalised linear models (`sm.GLM` with Poisson, negative binomial, binomial or gamma families) by maximum likelihood and reports standard errors and AIC; scikit-learn's `LogisticRegression` and `PoissonRegressor` minimise the same negative log-likelihoods, plus a penalty. `scipy.stats` distributions have a `fit` method, and accept `CensoredData`. Survival analysis has dedicated libraries such as `lifelines` (not available in the browser).

Writing the likelihood yourself is still worth knowing for the cases libraries don't cover, and because it tells you what a library's loss is *assuming*. A reviewer asks: what is the noise model, and does the data look like it? Are any observations censored or truncated? Did the optimiser converge? Are the standard errors believable at this sample size? Was the model compared with a simpler one on the same data?

## Practice

:::exercise mle-poisson Fit an arrival rate
Write `poisson_nll(lam, counts)` returning the negative Poisson log-likelihood of the counts at rate `lam` as a float (use `scipy.stats.poisson.logpmf`), or `math.inf` if `lam <= 0`.

Then write `fit_rate(counts)` that finds the rate numerically with `scipy.optimize.minimize_scalar(..., bounds=(1e-6, max(counts) + 1), method="bounded")` and returns a tuple `(rate, se)`: the rate and its standard error `sqrt(rate / n)`, both rounded to 3 decimals.

@@starter
import math
import numpy as np
from scipy import optimize, stats

def poisson_nll(lam, counts):
    return 0.0

def fit_rate(counts):
    return (0.0, 0.0)

@@solution
import math
import numpy as np
from scipy import optimize, stats

def poisson_nll(lam, counts):
    if lam <= 0:
        return math.inf
    return float(-stats.poisson.logpmf(np.asarray(counts), lam).sum())

def fit_rate(counts):
    counts = np.asarray(counts)
    result = optimize.minimize_scalar(lambda lam: poisson_nll(lam, counts),
                                      bounds=(1e-6, counts.max() + 1), method="bounded")
    rate = result.x
    return (round(float(rate), 3), round(float(math.sqrt(rate / len(counts))), 3))

@@tests
import math
import numpy as np
from scipy import stats

def test_nll_value():
    """Matches the sum of log-probabilities"""
    counts = [3, 5, 4, 6]
    assert math.isclose(poisson_nll(4.5, counts), -sum(stats.poisson.logpmf(c, 4.5) for c in counts))

def test_invalid_rate():
    """Rates of zero or below are impossible"""
    assert poisson_nll(0, [1, 2]) == math.inf and poisson_nll(-1, [1, 2]) == math.inf

def test_fit_is_mean():
    """The fitted rate is the sample mean"""
    calls = [14, 9, 12, 11, 17, 10, 13, 12, 8, 15, 11, 13, 16, 12, 10, 14, 12, 9, 13, 15]
    rate, se = fit_rate(calls)
    assert abs(rate - 12.3) < 0.002, rate
    assert abs(se - math.sqrt(12.3 / 20)) < 0.002, se

def test_quiet_slot():
    """Works for a quiet overnight slot with many zeros"""
    rate, _ = fit_rate([0, 1, 0, 0, 2, 0, 1, 0])
    assert abs(rate - 0.5) < 0.002, rate
:::

:::exercise mle-logloss Log loss is a likelihood
A payment-fraud team scores transactions with a logistic model. Write:

- `bernoulli_nll(w, X, y)`: the negative log-likelihood of labels `y` (0 or 1) under $p = \sigma(X\mathbf{w})$, as a float. Use the stable form `np.sum(np.logaddexp(0, z) - y * z)` with `z = X @ w`.
- `fit_logistic(X, y)`: minimise it with `scipy.optimize.minimize(..., x0=np.zeros(X.shape[1]), method="BFGS")` and return the weights.
- `mean_log_loss(w, X, y)`: the mean log loss, which should equal `bernoulli_nll(w, X, y) / len(y)`.

`X` already includes a column of ones.

@@starter
import numpy as np
from scipy import optimize

def bernoulli_nll(w, X, y):
    return 0.0

def fit_logistic(X, y):
    return np.zeros(X.shape[1])

def mean_log_loss(w, X, y):
    return 0.0

@@solution
import numpy as np
from scipy import optimize

def bernoulli_nll(w, X, y):
    z = X @ w
    return float(np.sum(np.logaddexp(0, z) - y * z))

def fit_logistic(X, y):
    return optimize.minimize(bernoulli_nll, x0=np.zeros(X.shape[1]), args=(X, y), method="BFGS").x

def mean_log_loss(w, X, y):
    p = 1 / (1 + np.exp(-(X @ w)))
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))

@@tests
import math
import numpy as np
import statsmodels.api as sm

def data():
    rng = np.random.default_rng(3)
    amount = rng.lognormal(3.5, 1.0, 2000)
    foreign = (rng.random(2000) < 0.2).astype(float)
    X = np.column_stack([np.ones(2000), np.log(amount), foreign])
    y = (rng.random(2000) < 1 / (1 + np.exp(-(X @ [-6.0, 0.6, 1.5])))).astype(float)
    return X, y

def test_nll_at_zero():
    """With all weights 0, every p is 0.5, so the NLL is n log 2"""
    X, y = data()
    assert math.isclose(bernoulli_nll(np.zeros(3), X, y), len(y) * math.log(2))

def test_same_thing():
    """Mean log loss is the NLL divided by n"""
    X, y = data()
    w = np.array([-5.0, 0.5, 1.0])
    assert math.isclose(mean_log_loss(w, X, y), bernoulli_nll(w, X, y) / len(y), rel_tol=1e-9)

def test_matches_statsmodels():
    """The fitted weights match statsmodels' maximum likelihood fit"""
    X, y = data()
    w = fit_logistic(X, y)
    assert np.allclose(w, sm.Logit(y, X).fit(disp=0).params, atol=1e-3), w

def test_stable():
    """No overflow for extreme scores"""
    X = np.array([[1.0, 800.0], [1.0, -800.0]])
    assert math.isfinite(bernoulli_nll(np.array([0.0, 1.0]), X, np.array([0.0, 1.0])))
:::

:::exercise mle-censored Mean life with censoring
Write `mean_life(times, failed)` for an exponential life model: `times` are the observed times (failure time, or time still running at the end of the study), and `failed` is a boolean array, `True` for a failure. Return a tuple `(mean_life, low, high)`: the maximum likelihood mean life (total observed time divided by the number of failures), and an approximate 95% interval.

For the interval, use the standard error of the **rate** from the curvature, $\text{SE}(\hat\lambda) = \hat\lambda / \sqrt{d}$ where $d$ is the number of failures, form `rate ± 1.96 * SE`, then convert the rate interval to mean lives (`1 / rate`; note the ends swap). Round all three to 2 decimals. If there are no failures, return `(math.inf, math.inf, math.inf)`.

@@starter
import math
import numpy as np

def mean_life(times, failed):
    return (0.0, 0.0, 0.0)

@@solution
import math
import numpy as np

def mean_life(times, failed):
    times, failed = np.asarray(times, dtype=float), np.asarray(failed, dtype=bool)
    d = int(failed.sum())
    if d == 0:
        return (math.inf, math.inf, math.inf)
    rate = d / times.sum()
    se = rate / math.sqrt(d)
    low_rate, high_rate = rate - 1.96 * se, rate + 1.96 * se
    high = math.inf if low_rate <= 0 else 1 / low_rate
    return (round(1 / rate, 2), round(1 / high_rate, 2), round(high, 2))

@@tests
import math
import numpy as np

def test_no_censoring():
    """With every pump failed, the estimate is the plain mean"""
    m, lo, hi = mean_life([10, 20, 30, 40], [True] * 4)
    assert m == 25.0 and lo < 25 < hi

def test_censoring_counts_time():
    """Running pumps add time but not failures"""
    m, _, _ = mean_life([10, 20, 24, 24], [True, True, False, False])
    assert m == 39.0, f"expected (10 + 20 + 24 + 24) / 2 = 39, got {m}"

def test_not_the_naive_answers():
    """Neither the mean of failures nor treating running pumps as failures"""
    rng = np.random.default_rng(11)
    life = rng.exponential(30, 60)
    t, f = np.minimum(life, 24), life <= 24
    m, lo, hi = mean_life(t, f)
    assert m == round(t.sum() / f.sum(), 2)
    assert m > t[f].mean() + 10 and m > t.mean() + 5
    assert lo < 30 < hi

def test_interval_ends():
    """The interval comes from the rate's interval, with the ends swapped"""
    m, lo, hi = mean_life([100.0] * 25, [True] * 25)
    rate = 0.01
    assert (lo, hi) == (round(1 / (rate * 1.392), 2), round(1 / (rate * 0.608), 2))

def test_no_failures():
    """No failures yet: the mean life can't be estimated"""
    assert mean_life([5, 6], [False, False]) == (math.inf, math.inf, math.inf)
:::

:::exercise mle-staffing Poisson or negative binomial?
A hospital's emergency department wants to plan for busy evenings. Write `compare_models(counts)` for an array of hourly arrival counts. Fit:

- a Poisson model (rate = the sample mean), and
- a negative binomial with mean `mu` and size `r`, by minimising its negative log-likelihood over `(log mu, log r)` with `scipy.optimize.minimize(..., x0=[np.log(mean), np.log(10.0)], method="Nelder-Mead")`. In scipy, `stats.nbinom.logpmf(k, r, r / (r + mu))`.

Return a dictionary with `"aic_poisson"` and `"aic_nb"` (AIC = 2k − 2 × log-likelihood, with k = 1 and 2; round to 1 decimal), `"best"` (`"poisson"` or `"nb"`, the lower AIC), and `"p95"`: the 95th percentile of arrivals per hour under the best model (`ppf(0.95)`, as an int).

@@starter
import numpy as np
from scipy import optimize, stats

def compare_models(counts):
    return {}

@@solution
import numpy as np
from scipy import optimize, stats

def compare_models(counts):
    counts = np.asarray(counts)
    lam = counts.mean()
    ll_pois = stats.poisson.logpmf(counts, lam).sum()

    def nll(v):
        mu, r = np.exp(v)
        return -stats.nbinom.logpmf(counts, r, r / (r + mu)).sum()

    fit = optimize.minimize(nll, x0=[np.log(lam), np.log(10.0)], method="Nelder-Mead")
    mu, r = np.exp(fit.x)
    aic_p, aic_nb = 2 - 2 * ll_pois, 4 + 2 * fit.fun
    if aic_nb < aic_p:
        best, p95 = "nb", stats.nbinom.ppf(0.95, r, r / (r + mu))
    else:
        best, p95 = "poisson", stats.poisson.ppf(0.95, lam)
    return {"aic_poisson": round(float(aic_p), 1), "aic_nb": round(float(aic_nb), 1), "best": best, "p95": int(p95)}

@@tests
import numpy as np
from scipy import stats

def test_overdispersed():
    """Evenings that vary a lot: the negative binomial wins, and plans for more arrivals"""
    rng = np.random.default_rng(5)
    counts = rng.poisson(12 * rng.gamma(4, 1 / 4, 300))
    got = compare_models(counts)
    assert got["best"] == "nb" and got["aic_nb"] < got["aic_poisson"] - 50, got
    assert got["p95"] > stats.poisson.ppf(0.95, counts.mean()), got

def test_plain_poisson():
    """Genuinely Poisson arrivals: the extra parameter isn't worth it"""
    counts = np.random.default_rng(6).poisson(12, 300)
    got = compare_models(counts)
    assert got["best"] == "poisson", got
    assert got["p95"] == int(stats.poisson.ppf(0.95, counts.mean())), got

def test_aic_poisson_value():
    """The Poisson AIC is 2 - 2 x log-likelihood"""
    counts = np.array([3, 5, 4, 6, 2, 9, 1, 4])
    ll = stats.poisson.logpmf(counts, counts.mean()).sum()
    assert compare_models(counts)["aic_poisson"] == round(2 - 2 * ll, 1)

@@hint
`fit.fun` is the minimised *negative* log-likelihood, so the negative binomial's AIC is `2 * 2 + 2 * fit.fun`.
:::

:::quiz mle-quiz Quick check
? What's the difference between a likelihood and a probability?
- [ ] There is none
- [x] The formula is the same, but the likelihood treats the data as fixed and varies the parameter
- [ ] A likelihood is always larger
> As a function of the parameter, a likelihood needn't sum to 1, so it isn't a probability distribution over the parameter.

? Why do you minimise the *mean squared error* for linear regression, from a likelihood point of view?
- [x] It's the maximum likelihood fit if the noise is normal with constant variance
- [ ] It's the only loss that can be minimised
- [ ] Squared errors are always the right choice
> So when errors have fat tails or grow with the prediction, a different likelihood (and loss) may suit better.

? 22 of 60 machines are still running at the end of a study. How should they enter the likelihood?
- [ ] Leave them out
- [ ] As failures at the end of the study
- [x] As the probability of surviving at least as long as they were watched
> They carry real information: these machines lasted at least that long.

? A Poisson and a negative binomial model have the same mean, but the negative binomial has a much lower AIC. What practical difference does it make?
- [ ] None, as the means agree
- [x] The negative binomial predicts busy days better, so plans for the tails (staffing, stock) change
- [ ] The Poisson is better because it's simpler
> AIC already charges for the extra parameter; the improvement is in the shape, which is what tail decisions depend on.

? Ridge regression's penalty on squared weights corresponds to:
- [ ] Censoring
- [x] A normal prior on the weights, centred on zero
- [ ] A larger learning rate
> Penalised fitting is MAP estimation: the penalty is minus the log of a prior.
:::

## What's next

Maximum likelihood gives one best value. [Bayesian inference](/learn/math-for-ml/bayesian-inference) keeps the whole range of plausible values and their probabilities, which is what you need to make decisions with small samples, and to pool information across many related groups.
