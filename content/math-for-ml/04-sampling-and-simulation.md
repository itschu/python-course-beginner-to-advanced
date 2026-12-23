---
title: Sampling, the central limit theorem and simulation
summary: Why averages of noisy data are predictable (and when they aren't), standard errors, Wilson intervals for proportions, bootstrapping, and Monte Carlo simulation of bankrolls, staking and risk of ruin.
minutes: 55
kind: lesson
---

Every number you compute from data, such as a conversion rate, a defect rate, a model's accuracy or a strategy's ROI, is an **estimate** from a sample. A different sample would give a different number. This lesson is about how much they vary, which tells you how much to trust them.

## Sampling variation

Imagine an online shop's checkout converts exactly 29% of the visitors who reach it, every day, with nothing changing. Each day about 400 visitors arrive. Here are ten days:

```python
import numpy as np

rng = np.random.default_rng(3)
days = rng.binomial(400, 0.29, size=10) / 400
print(np.round(days, 3))
print(f"range across 10 days: {days.min():.3f} to {days.max():.3f}")
```

Nothing changed about the checkout between those days. That spread is pure sampling noise, and a dashboard that colours each day green or red by whether it beat yesterday is mostly colouring noise.

## The standard error

The standard deviation of an estimate across hypothetical repeated samples is its **standard error** (SE). For a proportion $\hat{p}$ from $n$ observations:

$$
SE(\hat{p}) = \sqrt{\frac{p(1-p)}{n}}
$$

For a mean of $n$ values with standard deviation $\sigma$: $SE = \sigma / \sqrt{n}$. Halving the uncertainty takes **four times** as much data.

```python
import math

for n in [100, 400, 1_600, 10_000]:
    se = math.sqrt(0.29 * 0.71 / n)
    print(f"n={n:>6,}: SE = {se:.4f}, so the estimate is typically within about ±{2 * se:.1%}")
```

## The central limit theorem

The **central limit theorem** (CLT) says that the average of many independent random values is approximately normally distributed, whatever the shape of the original distribution, **provided that distribution has a finite variance**. Order values are a good test: most orders are small and a few are huge, a long way from a bell curve. Yet the average of 200 orders is a neat bell:

```python
import matplotlib.pyplot as plt
import numpy as np

rng = np.random.default_rng(0)
orders = rng.lognormal(np.log(35), 0.8, 10_000)                         # single orders, £: very skewed
averages = rng.lognormal(np.log(35), 0.8, (10_000, 200)).mean(axis=1)   # the average of 200 orders

fig, axes = plt.subplots(1, 2, figsize=(10, 3.2))
axes[0].hist(orders, bins=60)
axes[0].set_title("Single order values (£)")
axes[1].hist(averages, bins=40)
axes[1].set_title("Average of 200 orders (£)")
fig.tight_layout()
plt.show()
print(f"theory: SE {orders.std() / np.sqrt(200):.2f}; simulated spread of the averages: {averages.std():.2f}")
```

That's why the normal distribution shows up everywhere, and why confidence intervals and many statistical tests work. Each bet's profit, each part's defect, each visitor's yes-or-no: average enough of them and the average is approximately normal.

### When it fails: infinite variance

Some distributions have tails so heavy that their variance is infinite, and then the CLT doesn't apply. The **Cauchy** distribution is the classic example. Its averages never settle down: the average of 1,000 values is as spread out as a single value.

```python
import numpy as np

rng = np.random.default_rng(1)
for n in [10, 100, 1_000]:
    normal_means = rng.normal(0, 1, (5_000, n)).mean(axis=1)
    cauchy_means = rng.standard_cauchy((5_000, n)).mean(axis=1)
    q = lambda x: np.subtract(*np.percentile(x, [75, 25]))        # interquartile range: robust to wild values
    print(f"n={n:>5}: spread of averages, normal {q(normal_means):.3f}, Cauchy {q(cauchy_means):.3f}")
```

The normal averages tighten by about $\sqrt{10}$ each time; the Cauchy averages don't tighten at all. Real data rarely follows a Cauchy exactly, but insurance losses, operational losses and some market returns have tails heavy enough that averages converge very slowly, and a few extreme values dominate. That's why the fat tails warning in [Probability distributions](/learn/math-for-ml/distributions) matters: an average over a "large" sample can still be dominated by the one or two events that haven't happened yet.

## Confidence intervals for a proportion

A 95% **confidence interval** is a range built so that, if you repeated the sampling many times, 95% of such intervals would contain the true value. The textbook recipe for a proportion is the **Wald** interval, estimate ± 1.96 × SE. It's fine for large samples with proportions well away from 0 and 1, and bad otherwise. A supplier's first batch of 20 parts has 0 defects:

```python
import math
from scipy import stats

def wald(k, n, z=1.96):
    p = k / n
    se = math.sqrt(p * (1 - p) / n)
    return p - z * se, p + z * se

def wilson(k, n, z=1.96):
    p = k / n
    centre = (p + z ** 2 / (2 * n)) / (1 + z ** 2 / n)
    half = z / (1 + z ** 2 / n) * math.sqrt(p * (1 - p) / n + z ** 2 / (4 * n ** 2))
    return max(0.0, centre - half), min(1.0, centre + half)

for k, n in [(0, 20), (2, 20), (20, 20), (29, 100), (2_900, 10_000)]:
    w, wi = wald(k, n), wilson(k, n)
    print(f"{k:>5}/{n:<6}: Wald [{w[0]:.3f}, {w[1]:.3f}]   Wilson [{wi[0]:.3f}, {wi[1]:.3f}]")

print("scipy agrees:", stats.binomtest(2, 20).proportion_ci(method="wilson"))
```

For 0 defects in 20, the Wald interval is $[0, 0]$: it claims certainty that the defect rate is exactly zero. The **Wilson** interval says the rate could plausibly be as high as about 16%. For 2 in 20 the Wald interval goes below zero, which is impossible. With lots of data and a middling proportion the two agree. Use Wilson (`stats.binomtest(k, n).proportion_ci(method="wilson")`, or statsmodels' `proportion_confint(..., method="wilson")`) as your default.

"95% of intervals contain the truth" is a claim you can test by simulation. Here's how often each interval actually covers a true defect rate of 2%:

```python
import numpy as np

def coverage(n, p, sims=20_000, z=1.96, seed=0):
    k = np.random.default_rng(seed).binomial(n, p, sims)
    phat = k / n
    wald_half = z * np.sqrt(phat * (1 - phat) / n)
    centre = (phat + z ** 2 / (2 * n)) / (1 + z ** 2 / n)
    wilson_half = z / (1 + z ** 2 / n) * np.sqrt(phat * (1 - phat) / n + z ** 2 / (4 * n ** 2))
    wald_ok = (phat - wald_half <= p) & (p <= phat + wald_half)
    wilson_ok = (centre - wilson_half <= p) & (p <= centre + wilson_half)
    return wald_ok.mean(), wilson_ok.mean()

for n in [50, 200, 1_000, 10_000]:
    w, wi = coverage(n, 0.02)
    print(f"n = {n:>6,}: Wald covers {w:.1%}, Wilson covers {wi:.1%} (both promise 95%)")
```

The Wald interval badly breaks its promise for small samples of a rare event, exactly the situation of defect rates, fraud rates and new products: at 50 parts it covers the truth only about two times in three. Wilson stays much closer to 95%.

## The bootstrap

What's the SE of a *median*, or of a strategy's ROI, or a model's accuracy? Formulas get hard. The **bootstrap** avoids them: resample your data **with replacement** many times, recompute the statistic each time, and look at the spread.

An appliance repair company promises "most repairs done within a week". Here are 120 recent repair times, which are skewed: most are quick, a few wait weeks for parts:

```python
import numpy as np

rng = np.random.default_rng(1)
repair_days = np.round(rng.lognormal(np.log(4.5), 0.7, 120), 1)
median = np.median(repair_days)

boot = np.array([np.median(rng.choice(repair_days, size=len(repair_days), replace=True)) for _ in range(5_000)])
low, high = np.percentile(boot, [2.5, 97.5])
print(f"median repair {median:.1f} days, 95% bootstrap CI [{low:.1f}, {high:.1f}]")
print(f"mean {repair_days.mean():.1f} days; share done within 7 days {np.mean(repair_days <= 7):.0%}")
```

The bootstrap works for almost any statistic. In ML it's how you put error bars on model performance. Applied to a betting strategy's results, it often shows that an encouraging ROI over 150 bets is consistent with anything from a large loss to a large gain.

:::warning The bootstrap and time series
Resampling individual observations assumes they're independent. For time series with streaks or regimes, resample **blocks** of consecutive observations instead (a "block bootstrap").
:::

## Monte Carlo simulation

**Monte Carlo** methods answer questions by simulating many random scenarios. "What's my chance of losing half my bankroll?" is hard to work out analytically and easy to simulate:

```python
import matplotlib.pyplot as plt
import numpy as np

def simulate_bankrolls(n_paths, n_bets, p, odds, stake_fraction, start=100.0, seed=0):
    rng = np.random.default_rng(seed)
    bank = np.full(n_paths, start)
    history = [bank.copy()]
    for _ in range(n_bets):
        stake = bank * stake_fraction                   # bet a fixed fraction of the current bankroll
        won = rng.random(n_paths) < p
        bank = bank + np.where(won, stake * (odds - 1), -stake)
        history.append(bank.copy())
    return np.array(history)

paths = simulate_bankrolls(n_paths=2_000, n_bets=500, p=0.53, odds=2.0, stake_fraction=0.05)
final = paths[-1]
print(f"edge per bet: EV = {0.53 * (2.0 - 1) - 0.47:+.2f} per unit staked")
print(f"median final bankroll {np.median(final):.0f}, chance of profit {(final > 100).mean():.0%}")
print(f"chance of dipping below 50 at some point: {(paths.min(axis=0) < 50).mean():.0%}")

fig, ax = plt.subplots(figsize=(8, 3.5))
ax.plot(paths[:, :40], linewidth=0.7, alpha=0.6)
ax.axhline(100, color="black", linewidth=1)
ax.set_yscale("log")
ax.set_xlabel("Bet number")
ax.set_ylabel("Bankroll (log scale)")
ax.set_title("40 possible futures with a 6% edge, staking 5% of the bankroll")
fig.tight_layout()
plt.show()
```

Even with a genuine edge, the paths diverge wildly, and many go through deep drawdowns. A 53% chance at even money is a 6% edge (EV +0.06 per unit staked), which is large by any real standard. Staking 5% of the bankroll on it is also aggressive: the **Kelly criterion**, the stake that maximises long-run growth, is $p - (1 - p)/(o - 1)$, which here is $0.53 - 0.47 = 6\%$. So 5% is close to full Kelly, and full Kelly is famously bumpy. Many professionals stake half Kelly or less, giving up a little growth for much smaller drawdowns:

```python
import numpy as np

def simulate_final(stake_fraction, p=0.53, odds=2.0, n_paths=4_000, n_bets=500, seed=1):
    rng = np.random.default_rng(seed)
    wins = rng.random((n_paths, n_bets)) < p
    growth = np.where(wins, 1 + stake_fraction * (odds - 1), 1 - stake_fraction)
    paths = 100 * np.cumprod(growth, axis=1)
    return np.median(paths[:, -1]), (paths.min(axis=1) < 50).mean()

for f in [0.015, 0.03, 0.06, 0.12]:
    median, dip = simulate_final(f)
    print(f"stake {f:.1%} of bankroll: median final {median:6.0f}, chance of halving at some point {dip:.0%}")
```

Doubling the stake past Kelly doesn't increase growth: it reduces it and makes ruin-like drawdowns common. Simulations like this decide staking plans in betting, position sizes in trading, and how much capital a business keeps in reserve.

## Practice

:::exercise sim-se The Wilson interval
Write `proportion_ci(successes, n, z=1.96)` returning a tuple `(estimate, low, high)`: the observed proportion and the **Wilson** confidence interval, each rounded to 4 decimals:

$$
\text{centre} = \frac{\hat p + \frac{z^2}{2n}}{1 + \frac{z^2}{n}}, \qquad
\text{half-width} = \frac{z}{1 + \frac{z^2}{n}}\sqrt{\frac{\hat p(1-\hat p)}{n} + \frac{z^2}{4n^2}}
$$

Clip the interval to `[0, 1]` (rounding errors can push an end a hair outside).

@@starter
import math

def proportion_ci(successes, n, z=1.96):
    p = successes / n
    se = math.sqrt(p * (1 - p) / n)
    return (round(p, 4), round(p - z * se, 4), round(p + z * se, 4))

@@solution
import math

def proportion_ci(successes, n, z=1.96):
    p = successes / n
    centre = (p + z ** 2 / (2 * n)) / (1 + z ** 2 / n)
    half = z / (1 + z ** 2 / n) * math.sqrt(p * (1 - p) / n + z ** 2 / (4 * n ** 2))
    return (round(p, 4), round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))

@@tests
from scipy import stats

def test_matches_scipy():
    """Matches scipy's Wilson interval"""
    for k, n in [(55, 100), (3, 40), (290, 1000)]:
        ci = stats.binomtest(k, n).proportion_ci(method="wilson")
        assert proportion_ci(k, n) == (round(k / n, 4), round(ci.low, 4), round(ci.high, 4)), (k, n)

def test_zero_successes():
    """0 out of 20 is not certainty: the interval has width"""
    p, low, high = proportion_ci(0, 20)
    assert p == 0 and low == 0 and 0.15 < high < 0.17, (low, high)

def test_all_successes():
    """20 out of 20 gives an upper end of 1 and a lower end well below it"""
    _, low, high = proportion_ci(20, 20)
    assert high == 1 and 0.83 < low < 0.85, (low, high)

def test_never_negative():
    """2 out of 20: the lower end stays above zero"""
    assert proportion_ci(2, 20)[1] > 0

@@hint
The starter is the Wald interval. Replace its centre and half-width with the Wilson formulas, then clip with `max(0.0, ...)` and `min(1.0, ...)`.
:::

:::exercise sim-bootstrap Bootstrap a median
Write `bootstrap_ci(values, statistic, n_boot, seed, level=0.95)`. Using `rng = np.random.default_rng(seed)`, draw `n_boot` resamples of `values` (with replacement, same size, using `rng.choice`), compute `statistic(resample)` for each, and return the `(low, high)` percentile interval for the given level, rounded to 2 decimals.

@@starter
import numpy as np

def bootstrap_ci(values, statistic, n_boot, seed, level=0.95):
    return (0.0, 0.0)

@@solution
import numpy as np

def bootstrap_ci(values, statistic, n_boot, seed, level=0.95):
    rng = np.random.default_rng(seed)
    values = np.asarray(values)
    stats = [statistic(rng.choice(values, size=len(values), replace=True)) for _ in range(n_boot)]
    alpha = (1 - level) / 2 * 100
    low, high = np.percentile(stats, [alpha, 100 - alpha])
    return (round(float(low), 2), round(float(high), 2))

@@tests
import numpy as np
import pandas as pd

def reference(values, statistic, n_boot, seed, level=0.95):
    rng = np.random.default_rng(seed)
    values = np.asarray(values)
    s = [statistic(rng.choice(values, size=len(values), replace=True)) for _ in range(n_boot)]
    a = (1 - level) / 2 * 100
    lo, hi = np.percentile(s, [a, 100 - a])
    return (round(float(lo), 2), round(float(hi), 2))

def test_matches_reference():
    """Matches the expected bootstrap"""
    prices = pd.read_csv("data/houses.csv")["price"].to_numpy() / 1000
    assert bootstrap_ci(prices, np.median, 500, 42) == reference(prices, np.median, 500, 42)

def test_contains_estimate():
    """The interval contains the sample statistic"""
    data = np.random.default_rng(0).normal(10, 2, 300)
    lo, hi = bootstrap_ci(data, np.mean, 1000, 1)
    assert lo < data.mean() < hi

def test_level():
    """A 99% interval is wider than a 90% one"""
    data = np.random.default_rng(0).normal(10, 2, 300)
    lo90, hi90 = bootstrap_ci(data, np.mean, 1000, 1, level=0.90)
    lo99, hi99 = bootstrap_ci(data, np.mean, 1000, 1, level=0.99)
    assert hi99 - lo99 > hi90 - lo90
:::

:::exercise sim-ruin Risk of ruin
Write `risk_of_ruin(p, odds, stake, bankroll, n_bets, n_paths, seed)`. Simulate `n_paths` bettors who each bet a **fixed** `stake` per bet for up to `n_bets` bets (each wins with probability `p` at decimal `odds`). A bettor is **ruined** if their bankroll ever falls below `stake` (they can't place the next bet). Return the fraction of paths that are ruined, rounded to 3 decimals.

Generate all the outcomes at once with `rng = np.random.default_rng(seed)` and `rng.random((n_paths, n_bets)) < p`, then use a cumulative sum to get each path's bankroll after every bet.

@@starter
import numpy as np

def risk_of_ruin(p, odds, stake, bankroll, n_bets, n_paths, seed):
    rng = np.random.default_rng(seed)
    return 0.0

@@solution
import numpy as np

def risk_of_ruin(p, odds, stake, bankroll, n_bets, n_paths, seed):
    rng = np.random.default_rng(seed)
    wins = rng.random((n_paths, n_bets)) < p
    profits = np.where(wins, stake * (odds - 1), -stake)
    balances = bankroll + np.cumsum(profits, axis=1)
    ruined = (balances < stake).any(axis=1)
    return round(float(ruined.mean()), 3)

@@tests
import numpy as np

def reference(p, odds, stake, bankroll, n_bets, n_paths, seed):
    rng = np.random.default_rng(seed)
    w = rng.random((n_paths, n_bets)) < p
    b = bankroll + np.cumsum(np.where(w, stake * (odds - 1), -stake), axis=1)
    return round(float((b < stake).any(axis=1).mean()), 3)

def test_matches_reference():
    """Matches the expected simulation"""
    assert risk_of_ruin(0.5, 1.95, 10, 100, 500, 2000, 0) == reference(0.5, 1.95, 10, 100, 500, 2000, 0)

def test_edge_reduces_ruin():
    """A positive edge and a big bankroll reduce ruin"""
    bad = risk_of_ruin(0.48, 2.0, 10, 100, 500, 2000, 1)
    good = risk_of_ruin(0.55, 2.0, 10, 300, 500, 2000, 1)
    assert good < bad
:::

:::quiz sampling-quiz Quick check
? To halve the standard error of an estimate, you need:
- [ ] Twice as much data
- [x] Four times as much data
- [ ] Half as much data
> SE shrinks with √n.

? What does the central limit theorem say?
- [x] Averages of many independent values are approximately normal, provided their distribution has a finite variance
- [ ] All data is normally distributed
- [ ] Large samples have no uncertainty
> It's why the normal distribution appears so often, and the finite-variance condition is why very heavy tails break it.

? A new supplier's first 30 parts have no defects. What's wrong with reporting the Wald interval?
- [ ] Nothing
- [x] It's [0, 0], claiming certainty that the defect rate is zero
- [ ] It's too wide
> With zero (or all) successes the Wald standard error is 0. Wilson gives a sensible interval.

? How does the bootstrap estimate uncertainty?
- [x] By resampling the data with replacement and recomputing the statistic many times
- [ ] By collecting more data
- [ ] By assuming a normal distribution
> It works for almost any statistic.

? A strategy shows +6% ROI over 150 bets, with a 95% CI of [−12%, +24%]. What can you conclude?
- [x] The data is consistent with no edge at all; more evidence is needed
- [ ] The strategy definitely has an edge
- [ ] The strategy definitely loses money
> An interval that includes zero means you can't rule out luck.
:::
