---
title: Probability distributions
summary: Bernoulli, binomial, Poisson, normal, exponential, log-normal, beta and negative binomial distributions with scipy.stats, applied to defects, call centres and order values, and how two Poisson distributions predict a football match.
minutes: 55
kind: lesson
---

A **probability distribution** describes all the possible values of a random quantity and how likely each is. A handful of distributions model a surprising amount of the world. We'll use `scipy.stats`, which gives every distribution the same interface:

| Method | Meaning |
| --- | --- |
| `pmf(k)` / `pdf(x)` | probability of exactly k (discrete) / density at x (continuous) |
| `cdf(x)` | probability of a value ≤ x |
| `sf(x)` | probability of a value > x (that's 1 − cdf) |
| `ppf(q)` | the value below which a fraction q of outcomes fall (inverse cdf) |
| `rvs(size)` | random samples |
| `mean()`, `std()` | summary numbers |

## Discrete and continuous: pmf versus pdf

A **discrete** quantity takes separate values you can list: the number of defective parts, calls or goals. Its **probability mass function** (pmf) gives the probability of each value, and those probabilities add up to 1.

A **continuous** quantity can take any value in a range: a time, a weight, a temperature. The probability of any *exact* value, such as a call lasting precisely 180.000… seconds, is zero. Instead a **probability density function** (pdf) describes how densely probability is packed around each value, and the probability of a *range* is the area under the pdf over that range. A density can be bigger than 1; only areas are probabilities.

```python
from scipy import stats

handling = stats.norm(0.5, 0.1)          # a task taking 0.5 hours on average, give or take 0.1
print(f"density at 0.5 hours: {handling.pdf(0.5):.2f}   (more than 1, and that's fine: it's not a probability)")
print(f"P(between 0.4 and 0.6 hours) = {handling.cdf(0.6) - handling.cdf(0.4):.3f}   (an area: a probability)")
```

## Bernoulli and binomial: defects in a batch

A **Bernoulli** variable is a single yes/no trial with probability $p$: one part is defective or not, one payment is fraud or not, one bet wins or not. The **binomial** distribution counts the successes in $n$ independent trials:

$$
P(K = k) = \binom{n}{k} p^k (1-p)^{n-k}
$$

A factory receives seals in batches of 200 from a supplier whose defect rate is 2%:

```python
from scipy import stats

n, p = 200, 0.02
defects = stats.binom(n, p)
print(f"expected defects per batch: {defects.mean():.0f} ± {defects.std():.1f}")
print(f"P(no defects at all) = {defects.pmf(0):.3f}")
print(f"P(exactly 4) = {defects.pmf(4):.3f}")
print(f"P(4 or fewer) = {defects.cdf(4):.3f}")
print(f"P(more than 6) = {defects.sf(6):.3f}")
print(f"90% of batches have between {defects.ppf(0.05):.0f} and {defects.ppf(0.95):.0f} defects")
```

Even at a steady 2%, batches vary a lot: anything from 1 to 7 defects is routine. A quality engineer who rejected every batch with more than 6 defects would reject about one good batch in nine. Choosing such limits is called **acceptance sampling**, and it's binomial arithmetic.

The same arithmetic answers "skill or luck?". A bettor who genuinely wins 55% of even-money bets (a 10% edge) still often has a losing record over 100 bets:

```python
import matplotlib.pyplot as plt
import numpy as np
from scipy import stats

print(f"P(50 or fewer wins out of 100 with a real 55% win rate) = {stats.binom(100, 0.55).cdf(50):.3f}")

k = np.arange(30, 81)
fig, ax = plt.subplots(figsize=(7, 3.2))
ax.bar(k, stats.binom(100, 0.50).pmf(k), alpha=0.6, label="No edge (p = 0.50)")
ax.bar(k, stats.binom(100, 0.55).pmf(k), alpha=0.6, label="Edge (p = 0.55)")
ax.set_xlabel("Wins out of 100 bets")
ax.set_ylabel("Probability")
ax.set_title("Skill and luck overlap a lot over 100 bets")
ax.legend()
fig.tight_layout()
plt.show()
```

The two distributions overlap heavily. After 100 bets you often can't tell a 55% bettor from a 50% one, just as one batch can't tell a 2% supplier from a 3% one.

## Poisson: counting arrivals

The **Poisson** distribution counts events that occur independently at an average rate $\lambda$: calls to a contact centre per hour, patients arriving at an emergency department, website errors per day, goals in a match:

$$
P(K = k) = \frac{\lambda^k e^{-\lambda}}{k!}
$$

Its mean and variance are both $\lambda$. A contact centre gets an average of 18 calls in the 10:00 to 10:15 slot, and each agent can handle 4 calls in that time:

```python
from scipy import stats

calls = stats.poisson(18)
print(f"P(exactly 18 calls) = {calls.pmf(18):.3f}")
print(f"P(more than 18 calls, the average) = {calls.sf(18):.3f}")
print(f"P(more than 24 calls) = {calls.sf(24):.3f}")
for agents in [5, 6, 7]:
    capacity = agents * 4
    print(f"{agents} agents handle up to {capacity} calls: P(overloaded) = {calls.sf(capacity):.3f}")
```

Staffing for the *average* (18 calls, so 4.5 agents) would leave the slot overloaded nearly half the time. Planning for the tail is the point of having a distribution rather than an average. You saw in Phase 3 that goals fit a Poisson distribution well too:

```python
import pandas as pd
from scipy import stats

df = pd.read_csv("data/matches.csv")
lam = df["FTHG"].mean()
goals = stats.poisson(lam)

for k in range(6):
    print(f"{k} goals: observed {(df['FTHG'] == k).mean():.3f}, Poisson {goals.pmf(k):.3f}")
print(f"mean {df['FTHG'].mean():.2f} vs variance {df['FTHG'].var():.2f} (Poisson says they're equal)")
```

## From goals to match results

Here's a beautiful idea. If home goals are Poisson with rate $\lambda_H$ and away goals Poisson with rate $\lambda_A$ (and they're independent), the probability of each **scoreline** is the product of the two probabilities. Add up the scorelines to get the probability of each result:

```python
import numpy as np
from scipy import stats

lam_home, lam_away = 1.7, 1.1
goals = np.arange(11)
p_home = stats.poisson(lam_home).pmf(goals)
p_away = stats.poisson(lam_away).pmf(goals)
scores = np.outer(p_home, p_away)          # scores[i, j] = P(home scores i, away scores j)

print("P(2-1) =", round(scores[2, 1], 4))
print("most likely score:", np.unravel_index(scores.argmax(), scores.shape))
home_win = np.tril(scores, -1).sum()       # below the diagonal: home goals > away goals
draw = np.trace(scores)                    # the diagonal
away_win = np.triu(scores, 1).sum()
print(f"H {home_win:.3f}  D {draw:.3f}  A {away_win:.3f}")
print(f"fair odds: H {1 / home_win:.2f}, D {1 / draw:.2f}, A {1 / away_win:.2f}")
print(f"over 2.5 goals: {1 - sum(scores[i, j] for i in range(3) for j in range(3) if i + j <= 2):.3f}")
```

This **Poisson match model** is the foundation of many football models (Maher, 1982; Dixon and Coles, 1997). If you can estimate each team's expected goals well, you get probabilities for every market at once. In Phase 6 you'll estimate the $\lambda$s from data.

## The normal distribution

The **normal** (Gaussian) distribution is the bell curve, described by its mean $\mu$ and standard deviation $\sigma$. About 68% of values fall within $1\sigma$ of the mean, 95% within $2\sigma$, and 99.7% within $3\sigma$:

```python
from scipy import stats

z = stats.norm(0, 1)                   # the "standard normal"
print(f"within 1 sd: {z.cdf(1) - z.cdf(-1):.3f}")
print(f"within 2 sd: {z.cdf(2) - z.cdf(-2):.3f}")
print(f"95% interval: ±{z.ppf(0.975):.2f} sd")

heights = stats.norm(175, 7)           # adult heights in cm (illustrative)
print(f"P(height > 190cm) = {heights.sf(190):.4f}")
```

Why is it everywhere? The **central limit theorem**, which [Sampling, the central limit theorem and simulation](/learn/math-for-ml/sampling-and-simulation) explores: sums and averages of many independent random things are approximately normal, whatever the individual things look like, **as long as their variance is finite**. A factory's total output over a month, or your total profit after hundreds of bets, is approximately normal even though each part or bet is just good-or-bad, win-or-lose. Some quantities have tails so heavy that their variance is infinite, and then averaging doesn't settle down at all; that lesson shows one.

:::warning Fat tails
Financial returns are *not* quite normal: extreme days happen far more often than the bell curve predicts. Models that assume normality underestimate crash risk. Always check the tails of your data.
:::

## More distributions you'll meet

A handful of others cover most of the rest of applied work.

**Exponential**: the time between independent arrivals. If calls arrive as a Poisson process at rate $\lambda$ per minute, the gaps between them are exponential with mean $1/\lambda$. It's **memoryless**: having already waited 5 minutes doesn't make a call any more likely in the next minute.

**Log-normal**: a quantity whose logarithm is normal. It's the natural model for positive, right-skewed things made by multiplying many small effects: order values, repair times, incomes, house prices. The mean sits well above the median.

**Beta**: a distribution on the range 0 to 1, so it describes uncertainty about a *rate*, such as a conversion rate or a defect rate. [Bayesian inference](/learn/math-for-ml/bayesian-inference) uses it constantly.

**Negative binomial**: counts that vary *more* than a Poisson allows (**overdispersion**), because the rate itself changes from day to day. Hospital admissions, insurance claims and support tickets are usually overdispersed: storms, outbreaks and outages make some days far busier.

```python
import numpy as np
from scipy import stats

rng = np.random.default_rng(0)
gaps = stats.expon(scale=1 / 1.2).rvs(10_000, random_state=rng)          # 1.2 calls per minute
print(f"exponential gaps: mean {gaps.mean():.2f} min; P(gap > 2 min) = {stats.expon(scale=1 / 1.2).sf(2):.3f}")
longer = gaps[gaps > 1]
print(f"  memoryless: P(gap > 2 | already waited 1) = {(longer > 2).mean():.3f}, P(gap > 1) = {(gaps > 1).mean():.3f}")

orders = stats.lognorm(s=0.8, scale=35)                                     # order values in £: median £35
print(f"log-normal orders: median £{orders.median():.0f}, mean £{orders.mean():.0f}, 99th percentile £{orders.ppf(0.99):.0f}")

rate = stats.beta(31, 271)                                                  # a conversion rate, after 30 of 300 converted
print(f"beta: mean {rate.mean():.3f}, 95% of belief between {rate.ppf(0.025):.3f} and {rate.ppf(0.975):.3f}")

r, mu = 5, 40                                                               # daily support tickets: mean 40
tickets = stats.nbinom(r, r / (r + mu))
print(f"negative binomial: mean {tickets.mean():.0f}, variance {tickets.var():.0f} (a Poisson would have {mu}); "
      f"P(over 70) = {tickets.sf(70):.3f} vs Poisson {stats.poisson(mu).sf(70):.6f}")
```

The overdispersed model says a day with more than 70 tickets happens about one day in fourteen; the Poisson model says almost never. If your counts' variance is well above their mean, a Poisson model will be confidently wrong about busy days. [Maximum likelihood](/learn/math-for-ml/maximum-likelihood) shows how to fit these and choose between them.

| Quantity | First distribution to try |
| --- | --- |
| Yes/no outcome | Bernoulli |
| Successes out of n trials | Binomial |
| Count of events in a period | Poisson; negative binomial if the variance is well above the mean |
| Time until an event, constant rate | Exponential |
| Positive and right-skewed (money, durations) | Log-normal |
| A rate or proportion you're uncertain about | Beta |
| Sums and averages of many things | Normal |

## Practice

:::exercise dist-binom Accepting a batch
A factory checks incoming batches by inspecting a **sample** of `n` parts and accepting the batch if it finds at most `c` defective ones. Write `acceptance_plan(n, c, good_rate, bad_rate)` returning a dictionary with:

- `"accept_good"`: the probability of accepting a batch whose true defect rate is `good_rate`
- `"reject_bad"`: the probability of rejecting a batch whose true defect rate is `bad_rate`
- `"expected_defects_good"`: the expected number of defects in the sample from a good batch

Use `scipy.stats.binom` and round each to 4 decimals. "At most `c`" includes `c`.

@@starter
from scipy import stats

def acceptance_plan(n, c, good_rate, bad_rate):
    return {}

@@solution
from scipy import stats

def acceptance_plan(n, c, good_rate, bad_rate):
    return {
        "accept_good": round(float(stats.binom(n, good_rate).cdf(c)), 4),
        "reject_bad": round(float(stats.binom(n, bad_rate).sf(c)), 4),
        "expected_defects_good": round(n * good_rate, 4),
    }

@@tests
from scipy import stats

def test_values():
    """Sample 80 parts, accept with up to 2 defects: 1% good, 6% bad"""
    got = acceptance_plan(80, 2, 0.01, 0.06)
    assert got["accept_good"] == round(float(stats.binom(80, 0.01).cdf(2)), 4)
    assert got["reject_bad"] == round(float(stats.binom(80, 0.06).sf(2)), 4)
    assert got["expected_defects_good"] == 0.8

def test_includes_c():
    """'At most c' includes c itself"""
    got = acceptance_plan(10, 1, 0.1, 0.5)
    assert got["accept_good"] == round(0.9 ** 10 + 10 * 0.1 * 0.9 ** 9, 4)

def test_trade_off():
    """A stricter limit rejects more bad batches but also accepts fewer good ones"""
    loose, strict = acceptance_plan(80, 4, 0.01, 0.06), acceptance_plan(80, 1, 0.01, 0.06)
    assert strict["reject_bad"] > loose["reject_bad"] and strict["accept_good"] < loose["accept_good"]

@@hint
Accepting means at most `c` defects: `cdf(c)`. Rejecting means more than `c`: `sf(c)`.
:::

:::exercise dist-staffing Staff a contact centre
Calls in a 15-minute slot are Poisson with mean `rate`, and each agent handles `calls_per_agent` calls in the slot. Write `agents_needed(rate, calls_per_agent, max_overload=0.05)` returning the **smallest** number of agents for which the probability that calls exceed the team's capacity (`agents * calls_per_agent`) is at most `max_overload`.

Then write `rota(rates, calls_per_agent, max_overload=0.05)` that takes a dictionary of slot names to rates and returns a dictionary of slot names to agents needed.

@@starter
from scipy import stats

def agents_needed(rate, calls_per_agent, max_overload=0.05):
    return 0

def rota(rates, calls_per_agent, max_overload=0.05):
    return {}

@@solution
from scipy import stats

def agents_needed(rate, calls_per_agent, max_overload=0.05):
    agents = 0
    while stats.poisson(rate).sf(agents * calls_per_agent) > max_overload:
        agents += 1
    return agents

def rota(rates, calls_per_agent, max_overload=0.05):
    return {slot: agents_needed(r, calls_per_agent, max_overload) for slot, r in rates.items()}

@@tests
from scipy import stats

def test_lesson_slot():
    """18 calls on average, 4 per agent: 7 agents keep overload at or below 5%"""
    assert agents_needed(18, 4) == 7

def test_more_than_the_average():
    """Staffing for the tail needs more than rate / calls_per_agent"""
    assert agents_needed(40, 5) > 40 / 5

def test_stricter_target():
    """A 1% overload target needs at least as many agents as 5%"""
    assert agents_needed(30, 4, 0.01) >= agents_needed(30, 4, 0.05)

def test_smallest():
    """One agent fewer would breach the target"""
    n = agents_needed(25, 3)
    assert stats.poisson(25).sf(n * 3) <= 0.05 < stats.poisson(25).sf((n - 1) * 3)

def test_rota():
    """A rota for a quiet and a busy slot; a slot with no calls needs no agents"""
    assert rota({"08:00": 6, "10:00": 18, "03:00": 0}, 4) == {"08:00": agents_needed(6, 4), "10:00": 7, "03:00": 0}

@@hint
Start at 0 agents and add one at a time while `stats.poisson(rate).sf(capacity)` is above the target.
:::

:::exercise dist-poisson-match A Poisson match model
Write `match_probabilities(lam_home, lam_away, max_goals=10)` returning a dictionary with the probabilities of `"H"`, `"D"` and `"A"`, and `"over_2_5"` (more than 2.5 total goals), each rounded to 4 decimals. Build the score matrix with `np.outer` as in the lesson.

@@starter
import numpy as np
from scipy import stats

def match_probabilities(lam_home, lam_away, max_goals=10):
    return {}

@@solution
import numpy as np
from scipy import stats

def match_probabilities(lam_home, lam_away, max_goals=10):
    g = np.arange(max_goals + 1)
    scores = np.outer(stats.poisson(lam_home).pmf(g), stats.poisson(lam_away).pmf(g))
    total = g[:, None] + g[None, :]
    return {
        "H": round(float(np.tril(scores, -1).sum()), 4),
        "D": round(float(np.trace(scores)), 4),
        "A": round(float(np.triu(scores, 1).sum()), 4),
        "over_2_5": round(float(scores[total > 2.5].sum()), 4),
    }

@@tests
import math

def test_even_teams():
    """Equal teams are equally likely to win"""
    got = match_probabilities(1.3, 1.3)
    assert got["H"] == got["A"]
    assert math.isclose(got["H"] + got["D"] + got["A"], 1, abs_tol=1e-3)

def test_values():
    """Known values for 1.7 v 1.1"""
    got = match_probabilities(1.7, 1.1)
    assert abs(got["H"] - 0.514) < 1e-3, got
    assert abs(got["D"] - 0.2402) < 1e-3, got
    assert abs(got["over_2_5"] - 0.5305) < 1e-3, got

@@hint
`np.tril(scores, -1)` keeps the cells below the diagonal (home wins). For over 2.5, build a matrix of total goals with broadcasting: `g[:, None] + g[None, :]`.
:::

:::exercise dist-normal Normal approximation
Your total profit over many bets is approximately normal. Write `prob_profitable(n, p, odds)`: for `n` one-unit bets each with win probability `p` at decimal `odds`, compute the mean and standard deviation of the **total** profit (per-bet mean times n; per-bet standard deviation times √n), then return P(total profit > 0) from the normal distribution, rounded to 3 decimals.

@@starter
import math
from scipy import stats

def prob_profitable(n, p, odds):
    return 0.0

@@solution
import math
from scipy import stats

def prob_profitable(n, p, odds):
    win, lose = odds - 1, -1.0
    mean = p * win + (1 - p) * lose
    std = math.sqrt(p * (win - mean) ** 2 + (1 - p) * (lose - mean) ** 2)
    return round(float(stats.norm(mean * n, std * math.sqrt(n)).sf(0)), 3)

@@tests
def test_no_edge():
    """No edge: a coin flip"""
    assert prob_profitable(100, 0.5, 2.0) == 0.5

def test_edge_grows_with_n():
    """With an edge, more bets means a better chance of profit"""
    a = prob_profitable(100, 0.53, 2.0)
    b = prob_profitable(2000, 0.53, 2.0)
    assert 0.6 < a < 0.8 and b > 0.99, (a, b)

def test_value():
    """500 bets at 1.95 on a coin flip: about 28% end in profit (matches the Phase 3 simulation)"""
    assert prob_profitable(500, 0.5, 1.95) == 0.283
:::

:::quiz dist-quiz Quick check
? A helpdesk's daily ticket counts have a mean of 40 and a variance of 400. Which model should you try first?
- [ ] Poisson, because they're counts
- [x] Negative binomial, because the variance is far above the mean
- [ ] Normal, because 40 is a large number
> A Poisson's variance equals its mean. Ten times the mean is overdispersion, and a Poisson model would badly underestimate busy days.

? A continuous distribution's pdf is 2.4 at x = 0.5. What does that mean?
- [ ] P(X = 0.5) = 2.4, which is impossible, so there's a bug
- [x] Probability is densely packed around 0.5; probabilities come from areas under the pdf
- [ ] P(X ≤ 0.5) = 2.4
> A density can exceed 1. For a continuous quantity, P(X = any exact value) is 0.

? Which distribution would you try first for the time a technician takes to repair a machine?
- [ ] Normal
- [x] Log-normal
- [ ] Binomial
> Repair times are positive and right-skewed: most are quick, a few take very long.

? For a Poisson distribution with λ = 1.5, what are the mean and variance?
- [x] Both 1.5
- [ ] Mean 1.5, variance 2.25
- [ ] Mean 1.5, variance 0.75
> Equal mean and variance is a Poisson signature.

? `stats.binom(100, 0.5).sf(60)` gives:
- [ ] P(exactly 60 successes)
- [x] P(more than 60 successes)
- [ ] P(60 or fewer successes)
> `sf` is the survival function: 1 − cdf.

? In the Poisson match model, how do you get P(draw) from the score matrix?
- [x] Sum the diagonal
- [ ] Sum below the diagonal
- [ ] Take the largest cell
> Draws are scorelines where home goals equal away goals.
:::
