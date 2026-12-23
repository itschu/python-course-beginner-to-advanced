---
title: "Bayesian inference: updating beliefs with data"
summary: Treat unknown quantities as probability distributions. Priors and posteriors, the beta-binomial model, credible intervals, decisions that weigh costs, the probability that B beats A, partial pooling across many groups, and a Metropolis sampler written from scratch.
minutes: 70
kind: lesson
---

A manufacturer buys the same seal from a dozen suppliers and tracks how many arrive defective. A new supplier's first batch of 40 seals has no defects at all. What is its defect rate?

Maximum likelihood says 0%, and nobody believes it. Experience says suppliers of this part run at 1% to 5%, and 40 seals is too few to tell 0% from 3%. You want an answer that combines that experience with the new data, tells you how uncertain it is, and lets you make a decision: approve the supplier, or keep inspecting every seal?

**Bayesian inference** does exactly this. It treats the unknown defect rate as a quantity with a probability distribution: a **prior** before the data, updated by the data's likelihood into a **posterior**. You met Bayes' theorem for single events in [Probability and expected value](/learn/math-for-ml/probability-and-expected-value) and likelihoods in [Maximum likelihood](/learn/math-for-ml/maximum-likelihood). This lesson combines them:

$$
\underbrace{p(\theta \mid \text{data})}_{\text{posterior}} \;\propto\; \underbrace{p(\text{data} \mid \theta)}_{\text{likelihood}} \times \underbrace{p(\theta)}_{\text{prior}}
$$

## Updating on a grid

The most transparent way to do it: list possible values of the defect rate, give each a prior weight, multiply by the likelihood of the data at that value, and rescale so the weights add up to 1.

```python
import matplotlib.pyplot as plt
import numpy as np
from scipy import stats

rate = np.linspace(0, 0.15, 1_501)                     # candidate defect rates
prior = stats.beta(2, 60).pdf(rate)                    # experience: most suppliers run at 1-5%
prior /= prior.sum()

k, n = 0, 40                                           # the new supplier's first batch
likelihood = stats.binom.pmf(k, n, rate)
posterior = prior * likelihood
posterior /= posterior.sum()

for name, dist in [("prior", prior), ("posterior", posterior)]:
    mean = (rate * dist).sum()
    p_over_3 = dist[rate > 0.03].sum()
    print(f"{name:>9}: mean defect rate {mean:.2%}, P(rate > 3%) = {p_over_3:.2f}")

fig, ax = plt.subplots(figsize=(7, 3))
ax.plot(rate, prior / prior.max(), label="prior")
ax.plot(rate, likelihood / likelihood.max(), label="likelihood: 0 defects in 40")
ax.plot(rate, posterior / posterior.max(), label="posterior")
ax.set_xlabel("defect rate")
ax.set_yticks([])
ax.legend()
fig.tight_layout()
plt.show()
```

The likelihood alone peaks at 0, but it's broad: 0 defects in 40 is quite likely even at a 3% rate. The posterior sits between the prior and the likelihood: its mean is 2.0%, down from the prior's 3.2%. It's a full distribution, so you can ask it any question, such as the chance that the rate exceeds 3%.

The grid works for one or two parameters. Beyond that the number of grid points explodes, which is why the rest of the lesson uses a shortcut (conjugate priors) and a general method (sampling).

## The beta-binomial model

For a rate with a binomial likelihood, the **beta** distribution is a convenient prior, because the posterior is a beta too. A $\text{Beta}(a, b)$ prior behaves like having already seen $a$ successes and $b$ failures. After $k$ successes in $n$ trials:

$$
\text{Beta}(a, b) \;\to\; \text{Beta}(a + k,\; b + n - k)
$$

That's the whole update. Where should $a$ and $b$ come from? Ideally from data: here, the established suppliers' records. Matching the beta's mean and variance to the spread of their defect rates (the **method of moments**) gives a prior that says "a new supplier is probably like the others":

```python
import numpy as np
from scipy import stats

defects = np.array([31, 12, 48, 22, 9, 40, 17, 26, 55, 14, 35, 20])
inspected = np.array([1_200, 900, 1_500, 1_100, 800, 1_300, 950, 1_000, 1_400, 700, 1_250, 1_050])
rates = defects / inspected
m, v = rates.mean(), rates.var(ddof=1)
strength = m * (1 - m) / v - 1                      # a + b
a, b = m * strength, (1 - m) * strength
print(f"supplier rates from {rates.min():.1%} to {rates.max():.1%}; prior Beta({a:.1f}, {b:.1f}), mean {a / (a + b):.2%}")

for k, n in [(0, 40), (1, 160), (3, 400)]:                       # the new supplier's running totals
    post = stats.beta(a + k, b + n - k)
    low, high = post.ppf([0.05, 0.95])
    print(f"after {k} defects in {n:>3}: mean {post.mean():.2%}, 90% interval {low:.2%} to {high:.2%}, "
          f"P(rate > 3%) = {post.sf(0.03):.2f}")
```

The rates vary more between suppliers than inspection noise alone would make them (about 0.5 points of spread from noise, against about 0.8 observed), which is the point: suppliers genuinely differ. The prior is worth about 340 parts of evidence: strong enough that one batch of 40 can't move it far, weak enough that a few hundred parts will. (Strictly, the observed spread includes some binomial noise too, which makes this prior a little wider than it should be. The partial pooling section fits it properly.) As data accumulates, the posterior narrows and the prior matters less. Updating batch by batch or all at once gives the same answer.

### Credible intervals

The 90% interval above is a **credible interval**: given the prior and the data, there's a 90% probability the rate lies inside it. That's the statement people usually *want* from a confidence interval, which instead promises that 90% of intervals built this way would cover the true value. With a weak prior and plenty of data the two are numerically close; with a little data and a real prior they differ, and the credible interval is the one you can read literally. The price is that it depends on the prior, so the prior has to be defensible and written down.

## Decisions under a posterior

A posterior is most useful when you have to act. Suppose every defective seal that reaches the assembly line costs £15 to rework, the factory fits 8,000 seals a month, and inspecting every incoming seal costs £0.25 each and catches all the defects. Is inspection worth it for the new supplier?

```python
from scipy import stats

a, b = 8.1, 335.9                                    # the prior fitted above
k, n = 3, 400                                        # the new supplier's record so far
post = stats.beta(a + k, b + n - k)

seals, rework, inspect = 8_000, 15.0, 0.25
cost_inspect = seals * inspect
cost_no_inspect = seals * rework * post.mean()      # expected cost: linear in the rate, so the mean is enough
print(f"expected monthly cost: inspect £{cost_inspect:,.0f}, don't inspect £{cost_no_inspect:,.0f}")
print(f"inspection pays only if the rate is above {inspect / rework:.2%}; P(that) = {post.sf(inspect / rework):.2f}")

draws = post.rvs(size=100_000, random_state=1)
bad_month = (seals * rework * draws > 1.5 * cost_inspect).mean()
print(f"P(not inspecting costs more than 1.5 times the inspection bill) = {bad_month:.2f}")
```

Skipping inspection is cheaper on average (about £1,790 against £2,000 a month), but not by much: there's a 32% chance the rate is above the break-even point, though only a 2% chance that skipping costs 50% more than inspecting. The posterior lets you put all of that in front of the person who decides, in pounds, rather than "the defect rate is not significantly different from 2%". A risk-averse factory might keep inspecting until the posterior narrows; a cash-strapped one might stop now. The probabilities are the same; the preferences differ.

## The probability that B beats A

An A/B test can be read the same way. Give each variant's conversion rate a flat $\text{Beta}(1, 1)$ prior, update each with its own data, and draw from both posteriors to compare:

```python
import numpy as np
from scipy import stats

conv_a, n_a = 118, 400                                # three days into a checkout test
conv_b, n_b = 137, 410

rng = np.random.default_rng(0)
draws_a = stats.beta(1 + conv_a, 1 + n_a - conv_a).rvs(200_000, random_state=rng)
draws_b = stats.beta(1 + conv_b, 1 + n_b - conv_b).rvs(200_000, random_state=rng)
lift = draws_b - draws_a

print(f"observed: A {conv_a / n_a:.1%}, B {conv_b / n_b:.1%}")
print(f"P(B beats A) = {(lift > 0).mean():.2f}")
print(f"P(B is better by at least 1.5 points) = {(lift > 0.015).mean():.2f}")
print(f"90% credible interval for the lift: {np.percentile(lift, 5) * 100:+.1f} to {np.percentile(lift, 95) * 100:+.1f} points")
print(f"expected loss from shipping B: {np.maximum(-lift, 0).mean() * 100:.2f} points")
```

"There's an 88% chance B is better" is easier to explain than a p-value, and the **expected loss** (how much you'd lose on average by choosing B, counting only the cases where it's worse) is a sensible stopping rule: stop when it falls below a level you don't care about. But the posterior is no protection against bad practice. Checking it every day and stopping when it first crosses 95% inflates false wins just as peeking at p-values does, and with a few hundred users the prior still matters. [Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests) covers the design side, which no analysis can fix afterwards.

## Partial pooling: borrowing strength across groups

A retail chain asks customers at the till to join its loyalty scheme, and wants each store's sign-up rate to target coaching. Big stores have thousands of customers a month; a kiosk at a station has a few dozen. The raw rates for small stores are all over the place, so the "best" and "worst" stores are mostly the smallest ones, which is just noise.

There are three ways to estimate each store's rate:

- **No pooling**: each store's own rate. Unbiased, but very noisy for small stores.
- **Complete pooling**: the chain-wide rate for everyone. Stable, but ignores real differences.
- **Partial pooling**: assume the stores' true rates come from a common $\text{Beta}(a, b)$ distribution, estimate $a$ and $b$ from all the stores together, then give each store its posterior. This is called **empirical Bayes**, or a simple **hierarchical model**.

Each store's posterior mean is then a weighted average of its own rate and the chain's:

$$
\frac{a + k}{a + b + n} = w \cdot \frac{k}{n} + (1 - w)\cdot\frac{a}{a + b}, \qquad w = \frac{n}{n + a + b}
$$

A store with $n$ much bigger than $a + b$ keeps its own rate; a small one is pulled towards the chain's average. The data decides how hard to pull, through $a + b$: if stores genuinely differ a lot, $a + b$ is small and the pull is gentle.

```python
import numpy as np
from scipy import optimize, stats

rng = np.random.default_rng(42)
n_stores = 60
true_rate = rng.beta(12, 48, n_stores)                          # stores really do differ: about 20% on average
customers = rng.choice([30, 60, 150, 400, 1_500], n_stores)     # kiosks to flagships
this_month = rng.binomial(customers, true_rate)
next_month = rng.binomial(customers, true_rate)                 # used only to check the estimates

def nll(v):                                                     # fit a and b by maximum likelihood
    a, b = np.exp(v)
    return -stats.betabinom.logpmf(this_month, customers, a, b).sum()

a, b = np.exp(optimize.minimize(nll, x0=[0.0, 0.0], method="Nelder-Mead").x)
raw = this_month / customers
pooled = (a + this_month) / (a + b + customers)
print(f"fitted prior Beta({a:.1f}, {b:.1f}): mean {a / (a + b):.1%}, worth {a + b:.0f} customers")

target = next_month / customers
for name, est in [("no pooling", raw), ("complete pooling", np.full(n_stores, this_month.sum() / customers.sum())),
                  ("partial pooling", pooled)]:
    err_next = np.sqrt(np.mean((est - target) ** 2))
    err_true = np.sqrt(np.mean((est - true_rate) ** 2))      # only possible in a simulation
    print(f"{name:>16}: error against next month {err_next:.3f}, against the true rates {err_true:.3f}")

small = customers <= 60
print(f"\nsmall stores: raw rates range {raw[small].min():.0%} to {raw[small].max():.0%}, "
      f"pooled {pooled[small].min():.0%} to {pooled[small].max():.0%}")
```

Partial pooling predicts next month best, and it gets about 30% closer to the true rates than the raw ones do. (Next month's rates are noisy themselves, which is why every method's error against them is larger.) The gain comes from the small stores, whose extreme raw rates were mostly luck. This is the principled version of the **shrinkage** you'll use in [Project: a first football model, tested honestly](/learn/math-for-ml/project-first-match-model) at the end of this phase. There you'll shrink every team strength towards average by the same factor $k$ and choose $k$ by validation. Partial pooling estimates the right amount of shrinkage from the data, and gives each group its own: $w = n/(n + a + b)$ is that $k$, larger for groups with more data. The same idea appears wherever there are many small groups: hospital wards' infection rates, sellers' return rates, new products' sales, school results.

## Sampling when there's no formula: Metropolis

Conjugate priors only exist for simple models. For most models, such as a logistic regression, the posterior has no tidy formula and a grid is too big. **Markov chain Monte Carlo** (MCMC) methods draw samples from the posterior anyway, using only the ability to compute prior × likelihood up to a constant.

The simplest is the **Metropolis** algorithm: from the current point, propose a random nearby point; always move if the posterior is higher there, and move with probability equal to the ratio of posteriors if it's lower. Over many steps, the chain visits each region in proportion to its posterior probability.

The data: a valve maker ran 24 pressure tests at different temperatures, and wants the probability that a valve fails at 2 °C, colder than any test.

```python
import numpy as np

temp = np.array([2.5, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 26, 28.0])
failed = np.array([1, 1, 1, 0, 1, 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0])
x = (temp - 15) / 5                                       # centre and scale: helps the sampler

def log_post(theta):
    a, b = theta
    z = a + b * x
    loglik = np.sum(failed * z - np.logaddexp(0, z))
    logprior = -0.5 * (a / 2.5) ** 2 - 0.5 * (b / 2.5) ** 2    # normal(0, 2.5) priors
    return loglik + logprior

def metropolis(log_post, start, step, n_steps, rng):
    current = np.array(start, dtype=float)
    current_lp = log_post(current)
    samples, accepted = np.empty((n_steps, len(current))), 0
    for i in range(n_steps):
        proposal = current + rng.normal(0, step, len(current))
        proposal_lp = log_post(proposal)
        if np.log(rng.random()) < proposal_lp - current_lp:      # accept with probability min(1, ratio)
            current, current_lp = proposal, proposal_lp
            accepted += 1
        samples[i] = current
    return samples, accepted / n_steps

rng = np.random.default_rng(0)
chains = [metropolis(log_post, start, 0.6, 6_000, rng) for start in [(-3, -3), (3, 3), (-3, 3), (3, -3)]]
for i, (s, rate) in enumerate(chains):
    print(f"chain {i}: acceptance {rate:.0%}, posterior means (after burn-in) a {s[1000:, 0].mean():+.2f}, b {s[1000:, 1].mean():+.2f}")
```

Four chains started far apart agree, which is the first sign they've found the posterior. The first 1,000 draws of each are thrown away as **burn-in**, the walk from the starting point into the region where the posterior lives.

### Did it converge?

Never trust one chain. The standard check, $\hat R$ ("R-hat"), compares the spread *between* chains with the spread *within* them. If the chains have all found the same distribution, $\hat R$ is close to 1; values above about 1.01 mean run longer or fix the sampler.

```python
import numpy as np

temp = np.array([2.5, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 26, 28.0])
failed = np.array([1, 1, 1, 0, 1, 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0])
x = (temp - 15) / 5

def log_post(theta):
    z = theta[0] + theta[1] * x
    return np.sum(failed * z - np.logaddexp(0, z)) - 0.5 * (theta[0] / 2.5) ** 2 - 0.5 * (theta[1] / 2.5) ** 2

def metropolis(log_post, start, step, n_steps, rng):
    current, current_lp = np.array(start, dtype=float), log_post(np.array(start, dtype=float))
    samples = np.empty((n_steps, len(current)))
    for i in range(n_steps):
        proposal = current + rng.normal(0, step, len(current))
        proposal_lp = log_post(proposal)
        if np.log(rng.random()) < proposal_lp - current_lp:
            current, current_lp = proposal, proposal_lp
        samples[i] = current
    return samples

def r_hat(chains):                                        # chains: (n_chains, n_draws) for one parameter
    n = chains.shape[1]
    within = chains.var(axis=1, ddof=1).mean()
    between = n * chains.mean(axis=1).var(ddof=1)
    return np.sqrt(((n - 1) / n * within + between / n) / within)

rng = np.random.default_rng(0)
starts = [(-3, -3), (3, 3), (-3, 3), (3, -3)]
draws = np.array([metropolis(log_post, s, 0.6, 6_000, rng)[1000:] for s in starts])     # (4, 5000, 2)
print(f"R-hat: a {r_hat(draws[:, :, 0]):.3f}, b {r_hat(draws[:, :, 1]):.3f}")

a, b = draws[:, :, 0].ravel(), draws[:, :, 1].ravel()
p_cold = 1 / (1 + np.exp(-(a + b * (2 - 15) / 5)))
print(f"P(failure at 2 °C): posterior mean {p_cold.mean():.2f}, 90% interval {np.percentile(p_cold, 5):.2f} to {np.percentile(p_cold, 95):.2f}")
print(f"P(failure at 20 °C): posterior mean {np.mean(1 / (1 + np.exp(-(a + b)))):.2f}")
```

The answer is not a single number but a distribution: failure at 2 °C is likely, but with only 24 tests the interval is wide, and it's honest about that. Extrapolating below the coldest test depends heavily on the model being right; the posterior can't warn you about that, only about noise.

Metropolis is the idea; it's not what you'd use at work. Its random-walk proposals get very slow as the number of parameters grows. Modern samplers such as the **No-U-Turn Sampler** (NUTS) use the gradient of the log-posterior to make long, well-aimed moves, and report diagnostics such as $\hat R$, effective sample size and "divergences" automatically.

## Doing it at work: PyMC

**PyMC** is a widely used Python library for this. You describe the model, and it samples with NUTS. It isn't available in the browser (it depends on PyTensor, which Pyodide doesn't ship), so this cell is static; install it locally with `pip install pymc` to run it:

```python static
import arviz as az
import numpy as np
import pymc as pm

temp = np.array([2.5, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 26, 28.0])
failed = np.array([1, 1, 1, 0, 1, 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0])
x = (temp - 15) / 5

with pm.Model():
    a = pm.Normal("a", mu=0, sigma=2.5)
    b = pm.Normal("b", mu=0, sigma=2.5)
    pm.Bernoulli("failed", logit_p=a + b * x, observed=failed)
    idata = pm.sample(draws=2_000, chains=4, random_seed=0)

print(az.summary(idata))      # means, intervals, R-hat and effective sample sizes
```

Other tools worth knowing: **Stan** (through `cmdstanpy`), the longest-established probabilistic programming language; **NumPyro**, built on JAX and fast on large models; and **bambi**, which fits regression models with a formula interface on top of PyMC.

## Common mistakes

- **Using a prior nobody can defend.** Write down where it came from (historical data, physical limits, expert judgement) and check how much the answer changes with a reasonable alternative. If the conclusion flips, say so.
- **A prior that rules things out.** A prior of zero on any value means no amount of data can make it possible. Keep priors broad enough to be surprised.
- **Reading a credible interval as if the prior didn't matter.** With little data it matters a lot.
- **Trusting one MCMC chain.** Run several from different starts and check $\hat R$ and the effective sample size.
- **Peeking at P(B beats A)** and stopping when it looks good. Bayesian analysis doesn't make an unplanned stopping rule safe.
- **Pooling groups that aren't comparable.** Partial pooling assumes the groups are exchangeable before you see their data. Pooling flagship stores with online sales, or two very different hospital types, pulls everyone towards a meaningless average. Pool within sensible groups, or model the differences.

## How it's done at work

Bayesian methods are standard where data is scarce or decisions are costly: reliability engineering, clinical trials, insurance pricing, marketing-mix models, sports and gaming ratings, and many companies' A/B testing tools. A reviewer of a Bayesian analysis looks for the prior and its justification, a sensitivity check with another prior, convergence diagnostics, a posterior predictive check (does data simulated from the fitted model look like the real data?), and a conclusion stated in the decision's own units.

## Practice

:::exercise bayes-update A supplier's posterior
Write `beta_update(a, b, k, n)` returning the posterior parameters `(a + k, b + n - k)` for a $\text{Beta}(a, b)$ prior after `k` defects in `n` parts.

Then write `supplier_report(a, b, k, n, limit, level=0.9)` returning a dictionary with:

- `"mean"`: the posterior mean defect rate
- `"interval"`: the equal-tailed credible interval at `level` as a tuple, from the posterior's `ppf`
- `"p_over_limit"`: the posterior probability that the rate exceeds `limit`

Round every number to 4 decimals.

@@starter
from scipy import stats

def beta_update(a, b, k, n):
    return (a, b)

def supplier_report(a, b, k, n, limit, level=0.9):
    return {}

@@solution
from scipy import stats

def beta_update(a, b, k, n):
    return (a + k, b + n - k)

def supplier_report(a, b, k, n, limit, level=0.9):
    post = stats.beta(*beta_update(a, b, k, n))
    tail = (1 - level) / 2
    low, high = post.ppf([tail, 1 - tail])
    return {
        "mean": round(float(post.mean()), 4),
        "interval": (round(float(low), 4), round(float(high), 4)),
        "p_over_limit": round(float(post.sf(limit)), 4),
    }

@@tests
from scipy import stats

def test_update():
    """Adds defects to a and good parts to b"""
    assert beta_update(2, 60, 0, 40) == (2, 100)
    assert beta_update(1, 1, 7, 10) == (8, 4)

def test_report():
    """Posterior summaries for the lesson's supplier"""
    got = supplier_report(3.0, 108.0, 3, 400, 0.03)
    post = stats.beta(6.0, 505.0)
    assert got["mean"] == round(post.mean(), 4)
    assert got["interval"] == (round(post.ppf(0.05), 4), round(post.ppf(0.95), 4))
    assert got["p_over_limit"] == round(post.sf(0.03), 4)

def test_more_data_narrows():
    """Ten times the data gives a much narrower interval"""
    lo1, hi1 = supplier_report(1, 1, 5, 200, 0.05)["interval"]
    lo2, hi2 = supplier_report(1, 1, 50, 2000, 0.05)["interval"]
    assert (hi2 - lo2) < (hi1 - lo1) / 2.5

def test_level():
    """A 99% interval is wider than a 90% one"""
    lo90, hi90 = supplier_report(1, 1, 5, 200, 0.05)["interval"]
    lo99, hi99 = supplier_report(1, 1, 5, 200, 0.05, level=0.99)["interval"]
    assert lo99 < lo90 and hi99 > hi90
:::

:::exercise bayes-ab Probability that B beats A
Write `b_beats_a(conv_a, n_a, conv_b, n_b, draws, seed)` using flat $\text{Beta}(1, 1)$ priors. With `rng = np.random.default_rng(seed)`, draw `draws` samples from A's posterior with `rng.beta(1 + conv_a, 1 + n_a - conv_a, draws)`, **then** the same for B. Return a dictionary with:

- `"p_b_better"`: the share of draws where B's rate is higher
- `"expected_loss_b"`: the mean of `max(rate_a - rate_b, 0)`: what you lose on average by choosing B
- `"expected_loss_a"`: the mean of `max(rate_b - rate_a, 0)`

Round each to 4 decimals.

@@starter
import numpy as np

def b_beats_a(conv_a, n_a, conv_b, n_b, draws, seed):
    return {}

@@solution
import numpy as np

def b_beats_a(conv_a, n_a, conv_b, n_b, draws, seed):
    rng = np.random.default_rng(seed)
    a = rng.beta(1 + conv_a, 1 + n_a - conv_a, draws)
    b = rng.beta(1 + conv_b, 1 + n_b - conv_b, draws)
    return {
        "p_b_better": round(float((b > a).mean()), 4),
        "expected_loss_b": round(float(np.maximum(a - b, 0).mean()), 4),
        "expected_loss_a": round(float(np.maximum(b - a, 0).mean()), 4),
    }

@@tests
import numpy as np
from scipy import integrate, stats

def test_reference():
    """Matches the expected draws"""
    rng = np.random.default_rng(3)
    a, b = rng.beta(119, 283, 50_000), rng.beta(138, 274, 50_000)
    got = b_beats_a(118, 400, 137, 410, 50_000, 3)
    assert got["p_b_better"] == round(float((b > a).mean()), 4)
    assert got["expected_loss_b"] == round(float(np.maximum(a - b, 0).mean()), 4)

def test_close_to_exact():
    """Close to the exact probability from numerical integration"""
    pa, pb = stats.beta(31, 71), stats.beta(41, 61)
    exact = integrate.quad(lambda x: pb.pdf(x) * pa.cdf(x), 0, 1)[0]
    got = b_beats_a(30, 100, 40, 100, 200_000, 0)
    assert abs(got["p_b_better"] - exact) < 0.005, (got, exact)

def test_identical_data():
    """Identical data: a coin flip, with equal expected losses"""
    got = b_beats_a(50, 500, 50, 500, 200_000, 1)
    assert abs(got["p_b_better"] - 0.5) < 0.01
    assert abs(got["expected_loss_a"] - got["expected_loss_b"]) < 0.001

def test_losses_trade_off():
    """The better variant has the smaller expected loss"""
    got = b_beats_a(100, 1000, 140, 1000, 50_000, 2)
    assert got["expected_loss_b"] < got["expected_loss_a"]
:::

:::exercise bayes-pool Pool the stores
Write `pool_rates(successes, trials)` for arrays of per-store sign-ups and customers. Fit a $\text{Beta}(a, b)$ prior by maximum likelihood on the beta-binomial distribution: minimise `-stats.betabinom.logpmf(successes, trials, a, b).sum()` over `(log a, log b)` with `scipy.optimize.minimize(..., x0=[0.0, 0.0], method="Nelder-Mead")`. Return a tuple `(a, b, pooled)` where `pooled` is the array of posterior means `(a + successes) / (a + b + trials)`.

Then write `shrinkage_weight(n, a, b)`: how much a store with `n` customers trusts its own rate, $n / (n + a + b)$.

@@starter
import numpy as np
from scipy import optimize, stats

def pool_rates(successes, trials):
    successes, trials = np.asarray(successes), np.asarray(trials)
    return 1.0, 1.0, successes / trials

def shrinkage_weight(n, a, b):
    return 1.0

@@solution
import numpy as np
from scipy import optimize, stats

def pool_rates(successes, trials):
    successes, trials = np.asarray(successes), np.asarray(trials)

    def nll(v):
        a, b = np.exp(v)
        return -stats.betabinom.logpmf(successes, trials, a, b).sum()

    a, b = np.exp(optimize.minimize(nll, x0=[0.0, 0.0], method="Nelder-Mead").x)
    return a, b, (a + successes) / (a + b + trials)

def shrinkage_weight(n, a, b):
    return n / (n + a + b)

@@tests
import numpy as np

def stores(seed):
    rng = np.random.default_rng(seed)
    true = rng.beta(12, 48, 80)
    n = rng.choice([30, 60, 150, 400, 1500], 80)
    return true, n, rng.binomial(n, true), rng.binomial(n, true)

def test_prior_is_sensible():
    """The fitted prior's mean is near the stores' average rate"""
    true, n, k, _ = stores(0)
    a, b, _ = pool_rates(k, n)
    assert abs(a / (a + b) - 0.2) < 0.03 and 20 < a + b < 200, (a, b)

def test_pooled_between():
    """Each pooled rate lies between the store's own rate and the prior mean"""
    _, n, k, _ = stores(1)
    a, b, pooled = pool_rates(k, n)
    raw, m = k / n, a / (a + b)
    assert np.all((pooled - raw) * (pooled - m) <= 1e-12)

def test_predicts_better():
    """Pooled rates predict next month better than raw rates"""
    _, n, k, nxt = stores(2)
    _, _, pooled = pool_rates(k, n)
    raw_err = np.mean((k / n - nxt / n) ** 2)
    pooled_err = np.mean((pooled - nxt / n) ** 2)
    assert pooled_err < raw_err * 0.8, (pooled_err, raw_err)

def test_weight():
    """Big stores trust their own data; small ones lean on the chain"""
    assert shrinkage_weight(1500, 12, 48) > 0.95
    assert shrinkage_weight(30, 12, 48) < 0.35
:::

:::exercise bayes-mcmc Write a Metropolis sampler
Write `metropolis(log_post, start, step, n_steps, seed)` returning a tuple `(samples, acceptance_rate)`, where `samples` is an array of shape `(n_steps, len(start))`.

Use `rng = np.random.default_rng(seed)`. At each step, draw the proposal with `current + rng.normal(0, step, len(current))`, **then** draw `u = rng.random()`, and accept if `np.log(u) < log_post(proposal) - log_post(current)`. Record the current point (moved or not) at every step.

@@starter
import numpy as np

def metropolis(log_post, start, step, n_steps, seed):
    rng = np.random.default_rng(seed)
    return np.zeros((n_steps, len(start))), 0.0

@@solution
import numpy as np

def metropolis(log_post, start, step, n_steps, seed):
    rng = np.random.default_rng(seed)
    current = np.array(start, dtype=float)
    current_lp = log_post(current)
    samples, accepted = np.empty((n_steps, len(current))), 0
    for i in range(n_steps):
        proposal = current + rng.normal(0, step, len(current))
        proposal_lp = log_post(proposal)
        if np.log(rng.random()) < proposal_lp - current_lp:
            current, current_lp = proposal, proposal_lp
            accepted += 1
        samples[i] = current
    return samples, accepted / n_steps

@@tests
import numpy as np

def normal_target(theta):
    return -0.5 * ((theta[0] - 3) / 2) ** 2                 # normal, mean 3, sd 2

def test_shape_and_rate():
    """Returns one row per step and an acceptance rate between 0 and 1"""
    s, rate = metropolis(normal_target, [0.0], 1.0, 500, 0)
    assert s.shape == (500, 1) and 0 < rate < 1

def test_recovers_normal():
    """Samples a normal distribution's mean and spread"""
    s, _ = metropolis(normal_target, [0.0], 2.5, 40_000, 1)
    kept = s[2000:, 0]
    assert abs(kept.mean() - 3) < 0.15 and abs(kept.std() - 2) < 0.15, (kept.mean(), kept.std())

def test_step_size_matters():
    """Tiny steps are almost always accepted; huge ones almost never"""
    _, small = metropolis(normal_target, [3.0], 0.01, 2000, 2)
    _, huge = metropolis(normal_target, [3.0], 200.0, 2000, 2)
    assert small > 0.95 and huge < 0.05, (small, huge)

def test_two_dimensions():
    """Works in two dimensions, recording rejected steps as repeats"""
    s, rate = metropolis(lambda t: -0.5 * (t[0] ** 2 + t[1] ** 2), [0.0, 0.0], 1.0, 3000, 3)
    assert s.shape == (3000, 2)
    repeats = np.mean(np.all(s[1:] == s[:-1], axis=1))
    assert abs(repeats - (1 - rate)) < 0.01
:::

:::quiz bayes-quiz Quick check
? A new supplier delivers 0 defects in 40 parts. Why is a Bayesian estimate more useful than the MLE of 0%?
- [x] It combines the data with what's known about similar suppliers, and says how uncertain the rate still is
- [ ] It's always smaller
- [ ] It ignores the data
> 40 parts can't tell 0% from 3%. The posterior says so; the MLE doesn't.

? A 90% credible interval for a defect rate is 0.4% to 2.1%. Which reading is correct?
- [x] Given the prior and the data, there's a 90% probability the rate is in that range
- [ ] 90% of parts have defect rates in that range
- [ ] The prior doesn't affect it
> That literal reading is what a credible interval offers, at the price of depending on the prior.

? In partial pooling, which store's estimate moves furthest towards the chain average?
- [ ] The largest store
- [x] The smallest store
- [ ] They all move equally
> The weight on a store's own rate is n / (n + a + b): small n, small weight.

? An analyst checks P(B beats A) daily and stops the test as soon as it exceeds 95%. What's the problem?
- [ ] None: Bayesian analysis allows any stopping rule
- [x] Stopping at the first good-looking moment inflates false wins, just as peeking at p-values does
- [ ] They should wait until it reaches 99%
> The posterior is computed correctly each day, but the decision rule picks the luckiest moment.

? Four MCMC chains from different starting points give R-hat values of 1.35. What should you do?
- [ ] Report the posterior means
- [x] Run the chains longer or improve the sampler: they haven't converged to the same distribution
- [ ] Use only the chain with the best-looking result
> R-hat well above 1 means the chains disagree, so none of them can be trusted yet.
:::

## What's next

Bayesian and frequentist tools answer slightly different questions, and you'll meet both at work. [Hypothesis testing](/learn/math-for-ml/hypothesis-testing) is the frequentist toolkit for "could this be luck?", and it's what most published results and most experiment platforms report.
