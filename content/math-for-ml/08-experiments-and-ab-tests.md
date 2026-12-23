---
title: Experiments and A/B tests
summary: Design and analyse a product experiment properly. Randomise users, choose one metric and its guardrails, size the test, check the split, report effects with intervals, cut noise with CUPED, avoid the peeking trap, and know what to do when you can't randomise.
minutes: 75
kind: lesson
---

An online homeware shop has rebuilt its checkout as a single page. The week it went live, orders rose 4% on the week before, and the product manager wants to call it a success. But that week also had a spring promotion, a sunny weekend and an email campaign. Any of them could have moved orders, and so could chance. A before-and-after comparison can't separate them.

An **A/B test** can. Show the old checkout (A, the **control**) to a random half of users and the new one (B, the **treatment**) to the other half, at the same time. Promotions, weather and emails then hit both groups alike, so a difference between them that's too big to be chance was caused by the checkout. This lesson takes the shop's real test from design to decision. It builds on [Hypothesis testing](/learn/math-for-ml/hypothesis-testing) and [Sampling, the central limit theorem and simulation](/learn/math-for-ml/sampling-and-simulation).

## Why randomise?

Suppose instead you let users opt in to the new checkout with a "try our new checkout" button. The users who click it are more engaged and would have bought more anyway. Here is what that does when the new checkout has **no effect at all**:

```python
import numpy as np

rng = np.random.default_rng(1)
n = 20_000
engagement = rng.normal(0, 1, n)                        # unobserved: how keen each user is
p_buy = 1 / (1 + np.exp(-(-1 + 0.8 * engagement)))      # keener users buy more; the checkout changes nothing
bought = rng.random(n) < p_buy

opted_in = rng.random(n) < 1 / (1 + np.exp(-(engagement - 1)))      # keen users click "try it"
randomised = rng.random(n) < 0.5                                     # a coin decides

for name, group in [("opt-in", opted_in), ("randomised", randomised)]:
    diff = bought[group].mean() - bought[~group].mean()
    print(f"{name:>10}: new {bought[group].mean():.1%} vs old {bought[~group].mean():.1%}, difference {diff:+.1%}")
```

The opt-in comparison shows a large "effect" that is entirely selection. The coin-flip groups differ only by chance. Randomisation balances everything you didn't measure as well as everything you did, which no amount of clever adjustment after the fact can promise.

## Deciding who sees what

Assign the **unit** you care about. Here that's the user, not the page view: if one person sees both checkouts on different visits, the groups contaminate each other. A common way is to hash the user id with a salt for the experiment, so the same user always gets the same variant on any server, with no lookup table:

```python
import hashlib
import pandas as pd

def variant_for(user_id, experiment="checkout-v2", percent_b=50):
    digest = hashlib.md5(f"{experiment}:{user_id}".encode()).hexdigest()
    return "A" if int(digest[:8], 16) % 100 < 100 - percent_b else "B"

df = pd.read_csv("data/ab_checkout.csv")
print(df.head(3).to_string())
recomputed = df["user_id"].map(variant_for)
print(f"\n{len(df):,} users; the hash reproduces every assignment: {(recomputed == df['variant']).all()}")
```

The dataset is the shop's four-week test: one row per user who reached the basket page, with their variant, device, whether they were a new customer, what they spent in the 90 days before the test (`pre_spend_pence`), whether they ordered within 7 days (`converted`), how much (`revenue_pence`, 0 if they didn't) and whether they saw a payment error.

A different salt for each experiment matters: with the same salt, the same users would land in B in every test, and the experiments would be confounded with each other.

## Write the plan before the data arrives

Before launching, the team wrote down:

- **Primary metric**: conversion, the share of users reaching the basket who order within 7 days. One metric, chosen in advance, so there's only one chance to be fooled by noise.
- **Secondary metric**: revenue per user (pence, including the zeros).
- **Guardrail**: payment error rate. B must not make it more than 0.5 percentage points worse. Guardrails are things you won't trade away for a win on the primary metric.
- **Minimum detectable effect (MDE)**: 1.5 percentage points. Smaller lifts wouldn't pay for maintaining the new code, so the test doesn't need to detect them.
- **Sample size and duration**, worked out next, and a promise not to stop early.

### How many users?

Last month's conversion was 28%. To detect a rise to 29.5% with a two-sided test at α = 0.05 and 80% power, the standard formula for two proportions is:

$$
n \text{ per group} = \frac{\left(z_{1-\alpha/2}\sqrt{2\bar p(1-\bar p)} + z_{1-\beta}\sqrt{p_A(1-p_A) + p_B(1-p_B)}\right)^2}{(p_B - p_A)^2}
$$

where $\bar p$ is the average of the two rates and $1-\beta$ is the power. statsmodels gives the same answer through an effect size called Cohen's $h$:

```python
import math
from scipy import stats
from statsmodels.stats.power import NormalIndPower
from statsmodels.stats.proportion import proportion_effectsize

def n_per_group(p_a, mde, alpha=0.05, power=0.8):
    p_b = p_a + mde
    p_bar = (p_a + p_b) / 2
    z_a, z_b = stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)
    top = z_a * math.sqrt(2 * p_bar * (1 - p_bar)) + z_b * math.sqrt(p_a * (1 - p_a) + p_b * (1 - p_b))
    return math.ceil((top / mde) ** 2)

h = proportion_effectsize(0.295, 0.28)
print("formula:    ", n_per_group(0.28, 0.015))
print("statsmodels:", math.ceil(NormalIndPower().solve_power(effect_size=h, alpha=0.05, power=0.8)))
for mde in [0.03, 0.015, 0.0075]:
    n = n_per_group(0.28, mde)
    print(f"MDE {mde:.2%}: {n:>6,} per group, about {2 * n / 1_000:.0f} days at 1,000 users a day")
```

About 14,300 users per group, so about four weeks of traffic. Notice the square: halving the MDE quadruples the test. Running whole weeks also matters, because weekend shoppers behave differently from weekday ones.

## Step one of the analysis: check the split

Before looking at any outcome, check that the groups have the sizes the design promised. A **sample ratio mismatch** (SRM) means something broke: a redirect that loses some B users, a bot filter that treats variants differently, a crash on one page. When the split is off, the groups are no longer comparable and the results can't be trusted, however good they look.

```python
import pandas as pd
from scipy import stats

df = pd.read_csv("data/ab_checkout.csv")
counts = df["variant"].value_counts().sort_index()
result = stats.chisquare(counts, f_exp=[len(df) / 2] * 2)
print(counts.to_dict(), f"share in B {counts['B'] / len(df):.2%}, SRM p-value {result.pvalue:.2f}")

# What a broken split looks like: a redirect bug loses 5% of B's users
print(f"broken split p-value: {stats.chisquare([14_062, 13_444]).pvalue:.1e}")
```

A 50.2% share is well within chance here. Many teams alarm on an SRM p-value below 0.001, because they run this check on every experiment and don't want false alarms. The flip side is that the check only catches fairly large losses at this size: losing 5% of one group is caught easily, losing 2% would not be.

## The primary metric: an effect with an interval

Report the size of the effect and its uncertainty, not just a p-value. The difference in conversion rates, with a 95% confidence interval and a two-sided z-test:

```python
import pandas as pd
from statsmodels.stats.proportion import confint_proportions_2indep, proportions_ztest

df = pd.read_csv("data/ab_checkout.csv")
g = df.groupby("variant")["converted"].agg(["sum", "count", "mean"])
print(g)

(conv_b, n_b), (conv_a, n_a) = g.loc["B", ["sum", "count"]], g.loc["A", ["sum", "count"]]
diff = g.loc["B", "mean"] - g.loc["A", "mean"]
low, high = confint_proportions_2indep(conv_b, n_b, conv_a, n_a, compare="diff")
z, p = proportions_ztest([conv_b, conv_a], [n_b, n_a])
print(f"\nlift {diff * 100:+.2f} points, 95% CI [{low * 100:+.2f}, {high * 100:+.2f}], p = {p:.4f}")
print(f"relative lift {diff / g.loc['A', 'mean']:+.1%}")
```

B converted 30.7% against A's 29.1%: a lift of 1.6 percentage points, between about 0.6 and 2.7 points with 95% confidence. Two habits make this report useful:

- **Say which kind of lift you mean.** "+1.6 points" and "+5.7%" are the same result; mixing them up makes a result look several times bigger or smaller than it is.
- **Compare the interval with the MDE and with zero.** Here the whole interval is above zero, and the MDE of 1.5 points sits inside it. B is better, but whether it's better by as much as the team hoped is not settled.

## Revenue per user: noisy, so cut the noise

Revenue per user is mostly zeros with a long right tail of big orders. The central limit theorem still makes its mean approximately normal at this sample size, so Welch's t-test is fine, but the noise is large:

```python
import pandas as pd
from scipy import stats

df = pd.read_csv("data/ab_checkout.csv")
a = df.loc[df["variant"] == "A", "revenue_pence"]
b = df.loc[df["variant"] == "B", "revenue_pence"]
res = stats.ttest_ind(b, a, equal_var=False)
ci = res.confidence_interval()
print(f"revenue per user: A £{a.mean() / 100:.2f}, B £{b.mean() / 100:.2f}")
print(f"difference £{(b.mean() - a.mean()) / 100:+.2f}, 95% CI [£{ci.low / 100:+.2f}, £{ci.high / 100:+.2f}], p = {res.pvalue:.3f}")
```

The estimate is up about 72p per user, but the interval includes zero. Much of the noise is predictable, though: people who spent a lot before the test tend to spend a lot during it, whichever checkout they see.

### CUPED: subtract what you could already predict

**CUPED** (Controlled-experiment Using Pre-Experiment Data, published by Microsoft's experimentation team in 2013) adjusts each user's outcome $Y$ using a covariate $X$ measured *before* the test:

$$
Y_{\text{adj}} = Y - \theta\,(X - \bar X), \qquad \theta = \frac{\operatorname{cov}(X, Y)}{\operatorname{var}(X)}
$$

Because $X$ was fixed before randomisation, it can't be affected by the variant, so the adjustment doesn't bias the difference between groups. It only removes noise, cutting the variance by a factor of $1 - \rho^2$, where $\rho$ is the correlation between $X$ and $Y$.

```python
import numpy as np
import pandas as pd
from scipy import stats

df = pd.read_csv("data/ab_checkout.csv")
x, y = df["pre_spend_pence"], df["revenue_pence"]
theta = np.cov(x, y)[0, 1] / x.var()
df["revenue_adj"] = y - theta * (x - x.mean())

print(f"theta = {theta:.3f}, correlation {x.corr(y):.2f}, variance cut by {1 - df['revenue_adj'].var() / y.var():.0%}")
for col in ["revenue_pence", "revenue_adj"]:
    a, b = df.loc[df["variant"] == "A", col], df.loc[df["variant"] == "B", col]
    res = stats.ttest_ind(b, a, equal_var=False)
    ci = res.confidence_interval()
    print(f"{col:>14}: difference £{(b.mean() - a.mean()) / 100:+.2f}, "
          f"95% CI [£{ci.low / 100:+.2f}, £{ci.high / 100:+.2f}], p = {res.pvalue:.4f}")
```

A 20% cut in variance is worth the same as 25% more users ($1/0.8 = 1.25$), for free. The adjusted interval no longer includes zero. The estimate moved too, from 72p to £1.04, because B happened to get slightly fewer big spenders from before the test (an average of £37.71 against A's £38.88). CUPED corrects that chance imbalance as well as removing noise. Two rules keep CUPED honest: the covariate must be measured before assignment (never during the test), and you decide to use it before you see the results, as part of the plan.

## Guardrails: show there's no harm

For a guardrail you don't need B to be *better*; you need evidence it isn't *worse by more than the margin*. That's a **non-inferiority** check: B passes if the upper end of a one-sided 95% interval for the increase in errors (the upper end of a two-sided 90% interval) is below the margin of 0.5 points.

```python
import pandas as pd
from statsmodels.stats.proportion import confint_proportions_2indep

df = pd.read_csv("data/ab_checkout.csv")
g = df.groupby("variant")["payment_error"].agg(["sum", "count", "mean"])
low, high = confint_proportions_2indep(g.loc["B", "sum"], g.loc["B", "count"],
                                       g.loc["A", "sum"], g.loc["A", "count"], alpha=0.10)
diff = g.loc["B", "mean"] - g.loc["A", "mean"]
print(f"payment errors: A {g.loc['A', 'mean']:.2%}, B {g.loc['B', 'mean']:.2%}, difference {diff:+.2%}")
print(f"one-sided 95% upper bound {high:+.2%} against a margin of +0.50%: {'pass' if high < 0.005 else 'fail'}")
```

A p-value above 0.05 would **not** have been enough: "no significant difference" from a small test is weak evidence of no harm. Bounding the harm is the right question.

## The peeking trap

The test was planned for 28 days, but the dashboard updates every morning. It is very tempting to stop the moment p dips below 0.05. Here's what that does in **A/A tests**, where both groups get the same checkout, so every "win" is a false positive:

```python
import numpy as np
from scipy import stats

rng = np.random.default_rng(7)
n_tests, days, per_day, p = 4_000, 28, 500, 0.29

conv_a = rng.binomial(per_day, p, size=(n_tests, days)).cumsum(axis=1)     # running totals, A
conv_b = rng.binomial(per_day, p, size=(n_tests, days)).cumsum(axis=1)     # same rate in B
n = per_day * np.arange(1, days + 1)
pooled = (conv_a + conv_b) / (2 * n)
z = (conv_b - conv_a) / n / np.sqrt(pooled * (1 - pooled) * 2 / n)
p_values = 2 * stats.norm.sf(np.abs(z))

print(f"look once, on day 28:            {(p_values[:, -1] < 0.05).mean():.1%} false positives")
print(f"look every day, stop at p < 0.05: {(p_values < 0.05).any(axis=1).mean():.1%} false positives")
weekly = p_values[:, [6, 13, 20, 27]]
print(f"look weekly, stop at p < 0.05:    {(weekly < 0.05).any(axis=1).mean():.1%} false positives")
```

Checking daily and stopping at the first significant result turns a 5% false-positive rate into about 26%; even weekly looks more than double it. Each look is another chance for noise to cross the line, and the running p-value wanders a lot early on, when there's little data.

If you genuinely need to stop early (a harmful change, or a huge win you want to ship), plan the looks in advance and make each one stricter. A **Pocock**-style design uses one stricter threshold at every look; you can find it by simulation:

```python
import numpy as np
from scipy import stats

rng = np.random.default_rng(8)
n_tests, looks, per_look, p = 20_000, 4, 3_500, 0.29
conv_a = rng.binomial(per_look, p, size=(n_tests, looks)).cumsum(axis=1)
conv_b = rng.binomial(per_look, p, size=(n_tests, looks)).cumsum(axis=1)
n = per_look * np.arange(1, looks + 1)
pooled = (conv_a + conv_b) / (2 * n)
p_values = 2 * stats.norm.sf(np.abs((conv_b - conv_a) / n / np.sqrt(pooled * (1 - pooled) * 2 / n)))

smallest = p_values.min(axis=1)                       # a test "wins" if any look beats the threshold
threshold = np.quantile(smallest, 0.05)
print(f"per-look threshold for 4 weekly looks with a 5% overall false-positive rate: p < {threshold:.4f}")
```

A threshold of roughly 0.018 at each of four weekly looks keeps the overall rate at 5%. **O'Brien-Fleming** designs instead spend very little of the 5% at early looks and nearly all of it at the end, so the final analysis is almost unchanged; they're a common default in group-sequential designs. Some experimentation platforms offer "always valid" sequential tests that allow continuous monitoring. Whichever you use, the rule is the same: the stopping rule is part of the plan, not something you improvise while watching the dashboard.

## Novelty effects and segments

A new design can get a burst of attention simply for being new (a **novelty effect**), or a dip while regular users relearn it (a **primacy effect**). Look at the lift over time:

```python
import pandas as pd

df = pd.read_csv("data/ab_checkout.csv")
df["week"] = (pd.to_datetime(df["first_seen"]) - pd.Timestamp("2026-03-02")).dt.days // 7 + 1
weekly = df.pivot_table(index="week", columns="variant", values="converted", aggfunc="mean")
weekly["lift (points)"] = (weekly["B"] - weekly["A"]) * 100
print(weekly.round(4))

later = df[df["week"] >= 2]
rates = later.groupby("variant")["converted"].mean()
print(f"\nweeks 2-4 only: lift {(rates['B'] - rates['A']) * 100:+.2f} points")
by_device = df.pivot_table(index="device", columns="variant", values="converted", aggfunc="mean")
print(((by_device["B"] - by_device["A"]) * 100).round(2).rename("lift by device (points)"))
```

The first week's lift was more than double the later weeks'. Each weekly estimate has a standard error of about one point, so this is suggestive rather than proven, but it's the classic novelty pattern, and the long-run effect is what will pay for the change. A cautious reading is that the lasting lift is nearer 1.2 points than 1.6.

Splitting by device shows almost the same lift on mobile and desktop. Had one looked much bigger, the same caution would apply. Be careful with segments: slice the data ten ways and one slice will look remarkable by chance, as [Hypothesis testing](/learn/math-for-ml/hypothesis-testing) showed. Treat a segment result you didn't plan as a hypothesis for the next test, not a finding.

## The decision

Put the evidence together the way the team's write-up would:

| Question | Result |
| --- | --- |
| Was the split healthy? | Yes: 50.2% in B, SRM p = 0.59 |
| Primary: conversion | +1.6 points (95% CI +0.6 to +2.7), p = 0.003 |
| Lasting effect | Weeks 2 to 4 show about +1.2 points; the first week looks inflated by novelty |
| Secondary: revenue per user | +£1.04 per user with CUPED (95% CI +33p to +£1.74), p = 0.004 |
| Guardrail: payment errors | +0.19 points; one-sided upper bound +0.46 points, inside the 0.5-point margin |

**Ship B**, and expect a lasting lift of about 1.2 points rather than the headline 1.6. Keep a small **holdout** of users on the old checkout for a few weeks after launch to confirm the effect persists, and keep watching payment errors, because that guardrail passed by a narrow margin.

## When you can't randomise

Sometimes a randomised test is impossible or unacceptable: a delivery charge that must be the same for everyone in a region, a change to a warehouse, a policy that applies on a date. **Difference-in-differences** (DiD) compares the change in a treated group with the change in a similar untreated group over the same period. The untreated group's change estimates what would have happened anyway.

Say the shop lowered its free-delivery threshold in Scotland only, from week 9:

```python
import numpy as np
import pandas as pd

rng = np.random.default_rng(3)
weeks = np.arange(1, 17)
season = 0.02 * np.sin(weeks / 3)                                   # both regions follow the same seasonal pattern
rest = 0.29 + season + rng.normal(0, 0.003, 16)
scotland = 0.26 + season + np.where(weeks >= 9, 0.012, 0) + rng.normal(0, 0.004, 16)
df = pd.DataFrame({"week": weeks, "rest_of_uk": rest, "scotland": scotland})

before, after = df[df["week"] < 9], df[df["week"] >= 9]
change_scot = after["scotland"].mean() - before["scotland"].mean()
change_rest = after["rest_of_uk"].mean() - before["rest_of_uk"].mean()
print(f"Scotland changed {change_scot:+.2%}, the rest of the UK {change_rest:+.2%}")
print(f"before-and-after estimate: {change_scot:+.2%}; difference-in-differences: {change_scot - change_rest:+.2%}")
print(f"gap before the change, by week: {(before['scotland'] - before['rest_of_uk']).round(3).tolist()}")
```

Seasonality moved both regions, so a plain before-and-after comparison in Scotland gets the effect wrong. DiD removes the shared movement and recovers something close to the true 1.2 points. It rests on the **parallel trends** assumption: without the change, the two regions would have moved together. You can't test that for the period after the change, but you can check that the gap was stable before it, as the last line does. [Causal inference for decisions](/learn/applied-ml/causal-inference-for-decisions) in Phase 6 goes further, with confounders, propensity weighting and when to refuse to give an answer at all.

## Common mistakes

- **No plan.** Choosing the metric, the segments or the end date after seeing results turns a test into a search for good news.
- **Peeking and stopping on significance.** As simulated above, it multiplies false positives.
- **Ignoring a sample ratio mismatch.** If the split is wrong, the comparison is broken, however good the lift looks.
- **Randomising one unit and analysing another.** Randomise users but analyse page views, and one heavy user's 200 views count as 200 independent observations. Your standard errors will be far too small.
- **Calling "not significant" "no effect".** An underpowered test that finds nothing has learned little. Report the interval.
- **Testing too many variants or metrics** without correcting for it.
- **Interference.** In a marketplace or social product, treating some users can change what happens to others (a discount for half the buyers drains stock for the rest). Randomise by region or by time instead.

## How it's done at work

Most companies with enough traffic use an experimentation platform, either built in-house or bought, that handles assignment, logging, SRM alarms, CUPED-style adjustment and dashboards. The statistics are the part in this lesson; most of the work is in the plan, the instrumentation and the judgement. A reviewer of an experiment write-up looks for:

- the plan, written before launch: metric, guardrails, MDE, sample size, duration and stopping rule;
- the SRM check and any data exclusions, decided blind to the outcome;
- effects in absolute and relative terms, with intervals;
- guardrails framed as non-inferiority, not as "not significant";
- segment findings labelled as exploratory;
- a recommendation that accounts for cost, novelty and risk, not just the p-value.

## Practice

:::exercise ab-srm Check the split
Write `srm_check(n_a, n_b, expected_share_b=0.5, threshold=0.001)` returning a tuple `(p_value, mismatch)`: the chi-square goodness-of-fit p-value comparing the observed counts with the expected split (use `scipy.stats.chisquare` with `f_exp`), rounded to 6 decimals, and whether it is below `threshold`.

Note that the expected split need not be 50/50: a cautious rollout might send only 10% of users to B.

@@starter
from scipy import stats

def srm_check(n_a, n_b, expected_share_b=0.5, threshold=0.001):
    return (1.0, False)

@@solution
from scipy import stats

def srm_check(n_a, n_b, expected_share_b=0.5, threshold=0.001):
    total = n_a + n_b
    expected = [total * (1 - expected_share_b), total * expected_share_b]
    p = float(stats.chisquare([n_a, n_b], f_exp=expected).pvalue)
    return (round(p, 6), p < threshold)

@@tests
from scipy import stats

def test_healthy_split():
    """The shop's test: 14,062 v 14,152 is fine"""
    p, bad = srm_check(14_062, 14_152)
    assert bad is False and 0.5 < p < 0.7, p

def test_broken_split():
    """B losing 5% of its users is a mismatch"""
    p, bad = srm_check(14_062, 13_400)
    assert bad is True, p

def test_uneven_design():
    """A 90/10 design compares against 90/10, not 50/50"""
    p, bad = srm_check(9_000, 1_000, expected_share_b=0.1)
    assert bad is False and p == 1.0, p
    p, bad = srm_check(10_300, 1_000, expected_share_b=0.1)
    assert bad is True, "10,300 v 1,000 is too far from 90/10"

@@hint
For `n_a + n_b = N`, the expected counts are `[N * (1 - share), N * share]`.
:::

:::exercise ab-size Size a conversion test
Write `users_needed(p_base, mde, alpha=0.05, power=0.8)` returning the number of users needed **per group** (rounded up) for a two-sided test of two proportions, using the formula in the lesson, where `mde` is the absolute lift (0.01 means one percentage point).

Then write `days_needed(p_base, mde, users_per_day, alpha=0.05, power=0.8)`: the number of days to reach that many users in **both** groups, rounded up to **whole weeks** (in days), because behaviour differs between weekdays and weekends.

@@starter
import math
from scipy import stats

def users_needed(p_base, mde, alpha=0.05, power=0.8):
    return 0

def days_needed(p_base, mde, users_per_day, alpha=0.05, power=0.8):
    return 0

@@solution
import math
from scipy import stats

def users_needed(p_base, mde, alpha=0.05, power=0.8):
    p_b = p_base + mde
    p_bar = (p_base + p_b) / 2
    z_a, z_b = stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)
    top = z_a * math.sqrt(2 * p_bar * (1 - p_bar)) + z_b * math.sqrt(p_base * (1 - p_base) + p_b * (1 - p_b))
    return math.ceil((top / mde) ** 2)

def days_needed(p_base, mde, users_per_day, alpha=0.05, power=0.8):
    days = 2 * users_needed(p_base, mde, alpha, power) / users_per_day
    return math.ceil(days / 7) * 7

@@tests
from statsmodels.stats.power import NormalIndPower
from statsmodels.stats.proportion import proportion_effectsize

def test_lesson_value():
    """28% baseline, 1.5-point MDE: about 14,290 per group"""
    assert 14_280 <= users_needed(0.28, 0.015) <= 14_300, users_needed(0.28, 0.015)

def test_matches_statsmodels():
    """Agrees with statsmodels to within 1%"""
    for p, mde in [(0.05, 0.01), (0.5, 0.02), (0.02, 0.004)]:
        ref = NormalIndPower().solve_power(proportion_effectsize(p + mde, p), alpha=0.05, power=0.8)
        assert abs(users_needed(p, mde) - ref) / ref < 0.01, (p, mde, users_needed(p, mde), ref)

def test_two_sided():
    """Uses the two-sided critical value (1.96 at alpha 0.05), not 1.645"""
    assert users_needed(0.10, 0.01) > 14_000, "did you use a one-sided z?"

def test_whole_weeks():
    """Rounds the duration up to whole weeks"""
    assert days_needed(0.28, 0.015, 1_000) == 35
    assert days_needed(0.28, 0.03, 1_000) == 14
    assert days_needed(0.28, 0.015, 100_000) == 7

@@hint
`days = 2 * users_needed(...) / users_per_day`, then `math.ceil(days / 7) * 7`.
:::

:::exercise ab-peeking Simulate the cost of peeking
Write `peeking_false_positive_rate(looks, users_per_look, p, n_tests, seed, alpha=0.05)`. Simulate `n_tests` A/A tests in which both groups convert at rate `p`. At each of `looks` evenly spaced looks, each group has gained `users_per_look` more users. At every look, compute the two-sided pooled z-test p-value on the running totals, exactly as in the lesson. Return the share of tests that are "significant" (p below `alpha`) at **any** look, rounded to 3 decimals.

Use `rng = np.random.default_rng(seed)` and draw group A's conversions with `rng.binomial(users_per_look, p, size=(n_tests, looks))`, then group B's with the same call.

@@starter
import numpy as np
from scipy import stats

def peeking_false_positive_rate(looks, users_per_look, p, n_tests, seed, alpha=0.05):
    rng = np.random.default_rng(seed)
    return 0.0

@@solution
import numpy as np
from scipy import stats

def peeking_false_positive_rate(looks, users_per_look, p, n_tests, seed, alpha=0.05):
    rng = np.random.default_rng(seed)
    conv_a = rng.binomial(users_per_look, p, size=(n_tests, looks)).cumsum(axis=1)
    conv_b = rng.binomial(users_per_look, p, size=(n_tests, looks)).cumsum(axis=1)
    n = users_per_look * np.arange(1, looks + 1)
    pooled = (conv_a + conv_b) / (2 * n)
    z = (conv_b - conv_a) / n / np.sqrt(pooled * (1 - pooled) * 2 / n)
    p_values = 2 * stats.norm.sf(np.abs(z))
    return round(float((p_values < alpha).any(axis=1).mean()), 3)

@@tests
import numpy as np
from scipy import stats

def reference(looks, users_per_look, p, n_tests, seed, alpha=0.05):
    rng = np.random.default_rng(seed)
    a = rng.binomial(users_per_look, p, size=(n_tests, looks)).cumsum(axis=1)
    b = rng.binomial(users_per_look, p, size=(n_tests, looks)).cumsum(axis=1)
    n = users_per_look * np.arange(1, looks + 1)
    q = (a + b) / (2 * n)
    pv = 2 * stats.norm.sf(np.abs((b - a) / n / np.sqrt(q * (1 - q) * 2 / n)))
    return round(float((pv < alpha).any(axis=1).mean()), 3)

def test_matches_reference():
    """Matches the lesson's simulation"""
    assert peeking_false_positive_rate(10, 300, 0.3, 3000, 1) == reference(10, 300, 0.3, 3000, 1)

def test_one_look_is_honest():
    """With a single look, the rate is close to 5%"""
    assert 0.035 < peeking_false_positive_rate(1, 2000, 0.3, 4000, 2) < 0.065

def test_more_looks_more_false_positives():
    """Twenty looks give far more false positives than one"""
    assert peeking_false_positive_rate(20, 200, 0.3, 3000, 3) > 0.15

def test_two_sided():
    """Counts significant results in either direction"""
    assert peeking_false_positive_rate(1, 2000, 0.3, 4000, 2) > 0.035, "use abs(z) for a two-sided test"

@@hint
`cumsum(axis=1)` turns each look's new conversions into running totals. `n` at each look is `users_per_look * np.arange(1, looks + 1)`.
:::

:::exercise ab-cuped CUPED from scratch
Write `cuped(y, x)` returning the adjusted outcome $y - \theta(x - \bar x)$ as a NumPy array, with $\theta = \operatorname{cov}(x, y) / \operatorname{var}(x)$, both computed with the same `ddof` (for example `np.cov(x, y)[0, 1] / np.var(x, ddof=1)`).

Then write `variance_reduction(y, x)`: the fraction by which the adjustment reduces the variance of `y`, rounded to 3 decimals.

@@starter
import numpy as np

def cuped(y, x):
    return np.asarray(y, dtype=float)

def variance_reduction(y, x):
    return 0.0

@@solution
import numpy as np

def cuped(y, x):
    y, x = np.asarray(y, dtype=float), np.asarray(x, dtype=float)
    theta = np.cov(x, y)[0, 1] / np.var(x, ddof=1)
    return y - theta * (x - x.mean())

def variance_reduction(y, x):
    y = np.asarray(y, dtype=float)
    return round(float(1 - cuped(y, x).var() / y.var()), 3)

@@tests
import numpy as np
import pandas as pd

def test_keeps_the_mean():
    """The adjustment leaves the overall mean unchanged"""
    rng = np.random.default_rng(0)
    x = rng.normal(50, 10, 1000)
    y = 2 * x + rng.normal(0, 5, 1000)
    assert np.isclose(cuped(y, x).mean(), y.mean())

def test_reduction_is_rho_squared():
    """The variance falls by the squared correlation"""
    rng = np.random.default_rng(1)
    x = rng.normal(0, 1, 5000)
    y = x + rng.normal(0, 1, 5000)
    rho = np.corrcoef(x, y)[0, 1]
    assert abs(variance_reduction(y, x) - rho ** 2) < 0.002

def test_useless_covariate():
    """An unrelated covariate removes almost nothing"""
    rng = np.random.default_rng(2)
    assert variance_reduction(rng.normal(0, 1, 5000), rng.normal(0, 1, 5000)) < 0.005

def test_shop_data():
    """On the checkout test, pre-test spend cuts revenue variance by about a fifth"""
    df = pd.read_csv("data/ab_checkout.csv")
    assert 0.18 < variance_reduction(df["revenue_pence"], df["pre_spend_pence"]) < 0.23
:::

:::exercise ab-decide The decision function
Write `analyse(df, guardrail_margin=0.005)` for a DataFrame shaped like `ab_checkout.csv`. Return a dictionary with:

- `"srm_ok"`: whether the 50/50 split passes (chi-square p-value at least 0.001)
- `"lift"`: B's conversion minus A's, rounded to 4 decimals
- `"ci"`: the 95% interval for that lift as a tuple rounded to 4 decimals, from `confint_proportions_2indep(conv_b, n_b, conv_a, n_a)`
- `"guardrail_ok"`: whether the upper end of the **90%** interval for the increase in `payment_error` (B minus A) is below `guardrail_margin`
- `"decision"`, checked in this order:
  - `"investigate"` if the split fails;
  - `"stop"` if the lift's interval is entirely below zero, or the 90% interval for the payment-error increase is entirely above zero (clear harm);
  - `"ship"` if the lift's interval is entirely above zero and `guardrail_ok`;
  - otherwise `"inconclusive"`.

@@starter
import pandas as pd
from scipy import stats
from statsmodels.stats.proportion import confint_proportions_2indep

def analyse(df, guardrail_margin=0.005):
    return {}

@@solution
import pandas as pd
from scipy import stats
from statsmodels.stats.proportion import confint_proportions_2indep

def analyse(df, guardrail_margin=0.005):
    a, b = df[df["variant"] == "A"], df[df["variant"] == "B"]
    srm_ok = bool(stats.chisquare([len(a), len(b)]).pvalue >= 0.001)
    low, high = confint_proportions_2indep(b["converted"].sum(), len(b), a["converted"].sum(), len(a))
    err_low, err_high = confint_proportions_2indep(b["payment_error"].sum(), len(b),
                                                   a["payment_error"].sum(), len(a), alpha=0.10)
    guardrail_ok = bool(err_high < guardrail_margin)
    if not srm_ok:
        decision = "investigate"
    elif high < 0 or err_low > 0:
        decision = "stop"
    elif low > 0 and guardrail_ok:
        decision = "ship"
    else:
        decision = "inconclusive"
    return {
        "srm_ok": srm_ok,
        "lift": round(float(b["converted"].mean() - a["converted"].mean()), 4),
        "ci": (round(float(low), 4), round(float(high), 4)),
        "guardrail_ok": guardrail_ok,
        "decision": decision,
    }

@@tests
import pandas as pd

def shop():
    return pd.read_csv("data/ab_checkout.csv")

def test_shop_ships():
    """The checkout test: B ships"""
    r = analyse(shop())
    assert r["srm_ok"] and r["guardrail_ok"], r
    assert r["lift"] == 0.0165 and r["ci"][0] > 0, r
    assert r["decision"] == "ship"

def test_tight_guardrail():
    """With a 0.3-point margin the guardrail can't be passed, so don't ship yet"""
    r = analyse(shop(), guardrail_margin=0.003)
    assert r["guardrail_ok"] is False and r["decision"] == "inconclusive", r

def test_clear_harm_stops():
    """Clearly more payment errors in B means stop, even with a conversion win"""
    df = shop()
    extra = df[(df["variant"] == "B") & (df["payment_error"] == 0)].index[:200]
    df.loc[extra, "payment_error"] = 1
    assert analyse(df)["decision"] == "stop"

def test_conversion_loss_stops():
    """B clearly converting worse means stop"""
    df = shop()
    df["variant"] = df["variant"].map({"A": "B", "B": "A"})
    r = analyse(df)
    assert r["lift"] == -0.0165 and r["decision"] == "stop", r

def test_srm_first():
    """A broken split means investigate, whatever the lift"""
    df = shop()
    broken = df.drop(df[df["variant"] == "B"].index[:900])
    r = analyse(broken)
    assert r["srm_ok"] is False and r["decision"] == "investigate"

def test_inconclusive():
    """One week of data is not enough to decide"""
    df = shop()
    r = analyse(df[df["first_seen"] >= "2026-03-23"])
    assert r["ci"][0] < 0 < r["ci"][1], r
    assert r["decision"] == "inconclusive", r
:::

:::quiz ab-quiz Quick check
? A test's conversion lift is +0.4 points with a 95% interval of −0.6 to +1.4 points. The MDE was 1.5 points. What's the most accurate summary?
- [ ] B has no effect
- [x] The test can't distinguish a small gain from a small loss, but it makes a lift as large as the MDE unlikely
- [ ] B is better, because the estimate is positive
> "Not significant" isn't "no effect". The interval tells you what's ruled out: here, anything below −0.6 or above +1.4 points.

? You planned 28 days. On day 9 the p-value is 0.01. What should you do?
- [ ] Stop and ship: p is well below 0.05
- [x] Keep going unless the plan included an early look with a stricter threshold
- [ ] Restart the test
> Unplanned stopping on significance inflates false positives. A planned interim analysis uses a stricter threshold.

? The split is 50.9% / 49.1% on 60,000 users (an SRM p-value around 0.00001). The treatment wins clearly. What now?
- [ ] Ship it: the lift is clear
- [ ] Reweight the groups to 50/50 and re-analyse
- [x] Find out why the split is wrong before trusting any result
> A mismatch means users were lost or added unevenly, so the groups may no longer be comparable. Reweighting doesn't fix that.

? Why can CUPED use pre-test spend, but not spend during the test, as its covariate?
- [x] Pre-test spend can't be affected by the variant, so adjusting for it removes noise without biasing the difference
- [ ] Spend during the test is too noisy
- [ ] CUPED only works with old data
> A covariate the treatment can change would absorb part of the treatment's effect.

? A guardrail metric shows no significant change (p = 0.4) in a small test. Is the guardrail satisfied?
- [ ] Yes, there was no significant harm
- [x] Not necessarily: check that the interval's upper end is within the agreed margin
> Absence of evidence of harm isn't evidence of no harm. Non-inferiority asks you to bound the harm.
:::

## What's next

Experiments estimate an effect and its uncertainty. [Linear algebra for machine learning](/learn/math-for-ml/linear-algebra) turns to the language models are written in, and later in Phase 6 [Experiments and monitoring](/learn/applied-ml/experiments-and-monitoring) uses these ideas to roll out models safely.
