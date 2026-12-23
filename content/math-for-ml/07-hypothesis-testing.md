---
title: "Hypothesis testing: skill or luck?"
summary: Null hypotheses and p-values by simulation and with scipy, one- and two-sided tests, power, the multiple testing trap and the Benjamini-Hochberg fix, effect sizes and intervals, and chi-square tests for tables of counts.
minutes: 55
kind: lesson
---

A tipster won 58 of their last 100 even-money tips. Are they skilled, or lucky? A filling machine's average weight has drifted since its service. Real, or noise? Night shift seems to produce more defects. Is it the shift, or chance? **Hypothesis testing** gives a disciplined way to answer.

## The logic

1. State a **null hypothesis** $H_0$: the boring explanation. "The tipster has no skill: each tip wins with probability 0.5."
2. Pick a **test statistic**: the number of wins.
3. Ask: **if $H_0$ were true, how likely is a result at least this extreme?** That probability is the **p-value**.
4. If it's very small (conventionally below 0.05), the data is hard to explain by luck alone, so you **reject** $H_0$.

## A p-value by simulation

Simulation makes the idea concrete. Pretend the tipster is a coin, flip it 100 times, many thousands of times over, and see how often a coin does at least as well:

```python
import numpy as np

rng = np.random.default_rng(0)
observed_wins = 58
simulated = rng.binomial(n=100, p=0.5, size=100_000)       # 100,000 luck-only tipsters
p_value = (simulated >= observed_wins).mean()
print(f"P(a no-skill tipster wins >= {observed_wins}/100) = {p_value:.3f}")
```

About 7%. A coin does this well fairly often, so 58/100 isn't convincing evidence of skill.

The exact answer comes from the binomial distribution, and scipy has the test built in:

```python
from scipy import stats

result = stats.binomtest(58, n=100, p=0.5, alternative="greater")
print(f"exact one-sided p-value: {result.pvalue:.4f}")
print(f"580/1000 instead: {stats.binomtest(580, 1000, 0.5, alternative='greater').pvalue:.2e}")
```

The same 58% win rate over 1,000 tips has a p-value of about 0.0000002: roughly a 1 in 4 million chance for a lucky coin. **Sample size is everything.**

:::warning What a p-value is not
A p-value is **not** the probability that the tipster is unskilled. It's the probability of data this extreme *if* they were unskilled. To get "probability of skill", you need Bayes' theorem and a prior, as in [Probability and expected value](/learn/math-for-ml/probability-and-expected-value).
:::

### One-sided or two-sided?

The tests above are **one-sided**: they only count results *better* than the tipster's as "at least as extreme", because the question was whether they're skilled. Most questions at work are **two-sided**: "did the change make any difference, good or bad?" A two-sided test counts extreme results in both directions, so its p-value is roughly double:

```python
from scipy import stats

print(f"one-sided: {stats.binomtest(58, 100, 0.5, alternative='greater').pvalue:.3f}")
print(f"two-sided: {stats.binomtest(58, 100, 0.5, alternative='two-sided').pvalue:.3f}")
```

Choose the direction **before** you see the data. Picking one-sided after noticing which way the result went is a quiet way to halve your p-value, and reviewers know it. When in doubt, use two-sided: a new checkout, drug or process can make things worse as well as better, and you want to know.

## Testing a betting strategy

For bets at varying odds, test the **profit** rather than the win count. Under the null hypothesis that the odds are fair (your edge is zero), simulate many seasons of the same bets with each bet winning at its *implied* probability:

```python
import numpy as np

rng = np.random.default_rng(5)
# a season of 300 bets at a range of odds, and their actual results
odds = rng.uniform(1.6, 4.0, 300)
won = rng.random(300) < (1 / odds) * 1.04          # this strategy has a small real edge
actual_profit = np.where(won, odds - 1, -1).sum()

null_profits = np.where(rng.random((20_000, 300)) < 1 / odds, odds - 1, -1).sum(axis=1)
p_value = (null_profits >= actual_profit).mean()
print(f"actual profit {actual_profit:+.1f} units over 300 bets, p-value {p_value:.3f}")
```

Note this tests against **fair** odds. Real odds include the bookmaker's margin, so a no-skill bettor's expected profit is negative, and the true null distribution sits lower still.

## Errors and power

| | $H_0$ true (no skill) | $H_0$ false (real skill) |
| --- | --- | --- |
| Reject $H_0$ | **Type I error** (false positive), rate α | Correct |
| Don't reject | Correct | **Type II error** (false negative) |

The **power** of a test is the probability it detects a real effect. Small edges need large samples to detect. How many bets do you need to detect a 2% edge at even money (a 51% win rate) with 80% power?

```python
import numpy as np
from scipy import stats

def power(n, p_true, p_null=0.5, alpha=0.05, sims=4_000, seed=0):
    rng = np.random.default_rng(seed)
    critical = stats.binom(n, p_null).ppf(1 - alpha) + 1       # wins needed to reject H0
    wins = rng.binomial(n, p_true, size=sims)
    return (wins >= critical).mean()

for n in [100, 1_000, 5_000, 15_000]:
    print(f"{n:>6,} bets: power {power(n, 0.51):.0%}")
```

Roughly 15,000 bets. This is the most sobering number in this course: **a small but real edge takes thousands of bets to prove**, and anyone who judges a strategy on a few dozen results is mostly looking at noise.

## The multiple testing trap

Test 20 things that have no effect at the 5% level and, on average, one will look "significant" by pure chance. An analyst checks whether a marketing email lifted sales in each of 200 customer segments (by region, age band, device and so on). The email did nothing anywhere:

```python
import numpy as np
from scipy import stats

rng = np.random.default_rng(11)
n_segments, n_per_group = 200, 400
base_rate = 0.08
control = rng.binomial(n_per_group, base_rate, n_segments)        # sales without the email
emailed = rng.binomial(n_per_group, base_rate, n_segments)        # sales with it: same rate, no effect

p_values = np.array([
    stats.fisher_exact([[e, n_per_group - e], [c, n_per_group - c]]).pvalue
    for e, c in zip(emailed, control)
])
print(f"'significant' at 5%: {(p_values < 0.05).sum()} of {n_segments} segments")
best = p_values.argmin()
print(f"most impressive segment: {emailed[best]} sales with the email v {control[best]} without, p = {p_values[best]:.4f}")
print(f"after a Bonferroni correction (p < {0.05 / n_segments:.5f}): {(p_values < 0.05 / n_segments).sum()}")
```

Report the best segment alone (38 sales against 19, p = 0.013) and it looks like a discovery. This is how **p-hacking** and **backtest overfitting** happen: test 1,000 feature combinations, segments or strategies and you're guaranteed to find impressive-looking winners.

### Correcting for many tests

The **Bonferroni** correction divides α by the number of tests. It controls the chance of even one false positive, which makes it very strict: with many tests, it misses real effects too. When you're screening many candidates and can tolerate a few false leads (which genes to study further, which segments to follow up), the **Benjamini-Hochberg** (BH) procedure controls the **false discovery rate** instead: among the results you call discoveries, it keeps the expected share of false ones below a level such as 10%.

BH sorts the $m$ p-values, finds the largest rank $i$ with $p_{(i)} \le \frac{i}{m} q$, and declares the $i$ smallest p-values discoveries. Here are 200 segments again, but now the email genuinely works in 15 of them:

```python
import numpy as np
from scipy import stats

rng = np.random.default_rng(2)
m, n = 200, 1_000
real = np.zeros(m, dtype=bool)
real[:15] = True
control = rng.binomial(n, 0.08, m)
emailed = rng.binomial(n, np.where(real, 0.13, 0.08), m)
p_values = np.array([stats.fisher_exact([[e, n - e], [c, n - c]]).pvalue for e, c in zip(emailed, control)])

for name, found in [
    ("no correction (p < 0.05)", p_values < 0.05),
    ("Bonferroni", p_values < 0.05 / m),
    ("Benjamini-Hochberg, q = 0.10", stats.false_discovery_control(p_values, method="bh") < 0.10),
]:
    print(f"{name:>29}: {found.sum():>3} found, {(found & real).sum():>2} real, {(found & ~real).sum():>2} false")
```

No correction finds every real effect and 10 false ones; Bonferroni is clean but misses more than half of the real effects; BH finds 12 of the 15 with only 2 false leads. Choose by the cost of each kind of mistake. And whichever you use, the strongest defences remain:

- Decide what you'll test **before** looking at the data.
- Keep untouched **out-of-sample** data and test the final candidate on it only once. In ML, that's the test set (Phase 5).

## Comparing two groups: effects, not just p-values

A food factory fills 500 g bags on two machines. After a service, machine B seems to be putting in more. **Welch's t-test** compares two means without assuming equal spreads:

```python
import numpy as np
from scipy import stats

rng = np.random.default_rng(4)
machine_a = rng.normal(503.0, 2.5, 60)              # grams
machine_b = rng.normal(504.5, 3.5, 60)

res = stats.ttest_ind(machine_b, machine_a, equal_var=False)
ci = res.confidence_interval()
diff = machine_b.mean() - machine_a.mean()
pooled_sd = np.sqrt((machine_a.var(ddof=1) + machine_b.var(ddof=1)) / 2)
print(f"means: A {machine_a.mean():.2f} g, B {machine_b.mean():.2f} g")
print(f"difference {diff:+.2f} g, 95% CI [{ci.low:+.2f}, {ci.high:+.2f}], p = {res.pvalue:.4f}")
print(f"effect size (Cohen's d): {diff / pooled_sd:.2f}")
```

Three numbers tell the story. The **p-value** says the difference is unlikely to be chance. The **confidence interval** says how big it plausibly is, in grams, which is what the production manager cares about: each extra gram is product given away. The **effect size** (Cohen's $d$, the difference in units of standard deviation) lets you compare effects measured on different scales; 0.2 is conventionally "small", 0.5 "medium" and 0.8 "large", though what matters in practice is the difference in real units.

### Significant isn't the same as important

With enough data, *any* difference is significant. Here are a year of bags from two machines whose true means differ by 0.05 g, a hundredth of a typical spread:

```python
import numpy as np
from scipy import stats

rng = np.random.default_rng(5)
a = rng.normal(503.00, 3.0, 500_000)
b = rng.normal(503.05, 3.0, 500_000)
res = stats.ttest_ind(b, a, equal_var=False)
ci = res.confidence_interval()
print(f"p = {res.pvalue:.1e}; difference 95% CI [{ci.low:+.3f}, {ci.high:+.3f}] g")
```

The p-value is tiny, and the effect is worthless: a twentieth of a gram. A p-value answers "is there *any* difference?"; an interval answers "how big is it?", which is nearly always the question that matters. Report the interval. If it lies entirely inside a range you've agreed is too small to matter, you've shown the difference is negligible, which is the idea behind the guardrails in [Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests).

## Counts in a table: the chi-square test

Is the defect rate the same on every shift? The data is a table of counts, and the **chi-square test of independence** asks whether the rows and columns are related, by comparing each cell with what you'd expect if they weren't:

```python
import pandas as pd
from scipy import stats

table = pd.DataFrame({"defective": [38, 41, 66], "good": [4_962, 4_759, 4_334]},
                     index=["morning", "afternoon", "night"])
res = stats.chi2_contingency(table)
print(table.assign(rate=(table["defective"] / table.sum(axis=1)).round(4)))
print(f"\nchi-square {res.statistic:.1f}, p = {res.pvalue:.4f}")
print("expected defective counts if the shift made no difference:", res.expected_freq[:, 0].round(1))
```

Night shift's defect rate is nearly double the others', and the test says a difference this large is very unlikely by chance. It doesn't say *why*: night shift might use different staff, a different supplier's material, or run the older machine. Finding out is engineering, not statistics. The chi-square test needs expected counts of about 5 or more in every cell; for small tables use `stats.fisher_exact`.

## Practice

:::exercise ht-binom Test a tipster
Write `tipster_p_value(wins, tips, p_null=0.5)` returning the one-sided exact binomial p-value (`alternative="greater"`) from `scipy.stats.binomtest`, rounded to 4 decimals.

Then set `convincing` to a list of the records below (as `(wins, tips)` tuples) whose p-value is **below 0.01**:

`(58, 100)`, `(70, 120)`, `(540, 1000)`, `(12, 15)`, `(530, 1000)`

@@starter
from scipy import stats

def tipster_p_value(wins, tips, p_null=0.5):
    return 1.0

records = [(58, 100), (70, 120), (540, 1000), (12, 15), (530, 1000)]
convincing = []

@@solution
from scipy import stats

def tipster_p_value(wins, tips, p_null=0.5):
    return round(stats.binomtest(wins, tips, p_null, alternative="greater").pvalue, 4)

records = [(58, 100), (70, 120), (540, 1000), (12, 15), (530, 1000)]
convincing = [r for r in records if tipster_p_value(*r) < 0.01]

@@tests
from scipy import stats

def test_p_value():
    """Matches scipy's exact test"""
    assert tipster_p_value(58, 100) == round(stats.binomtest(58, 100, 0.5, alternative="greater").pvalue, 4)

def test_convincing():
    """Selects the records with p < 0.01"""
    exp = [r for r in [(58, 100), (70, 120), (540, 1000), (12, 15), (530, 1000)]
           if stats.binomtest(r[0], r[1], 0.5, alternative="greater").pvalue < 0.01]
    assert convincing == exp, f"got {convincing}, expected {exp}"
:::

:::exercise ht-permutation A permutation test
A **permutation test** checks whether two groups really differ by shuffling the group labels. If the labels don't matter, shuffled data should often show a difference as big as the real one.

Write `permutation_p_value(a, b, n_perm, seed)`:

1. `observed` = `mean(a) - mean(b)`
2. combine the values; for each of `n_perm` permutations (using `rng = np.random.default_rng(seed)` and `rng.permutation(combined)`), split into the first `len(a)` values and the rest, and compute the difference in means
3. count the permutations where the absolute difference is **at least** the absolute observed difference, and return `(count + 1) / (n_perm + 1)`, rounded to 3 decimals

The `+ 1`s count the observed arrangement itself as one of the possible shuffles. Without them, a strong result gives a p-value of exactly 0, which claims more certainty than a finite number of shuffles can: with 1,000 shuffles, the smallest p-value you can honestly report is about 1/1,001.

@@starter
import numpy as np

def permutation_p_value(a, b, n_perm, seed):
    rng = np.random.default_rng(seed)
    return 1.0

@@solution
import numpy as np

def permutation_p_value(a, b, n_perm, seed):
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    observed = abs(a.mean() - b.mean())
    combined = np.concatenate([a, b])
    count = 0
    for _ in range(n_perm):
        shuffled = rng.permutation(combined)
        diff = abs(shuffled[: len(a)].mean() - shuffled[len(a):].mean())
        count += diff >= observed
    return round((count + 1) / (n_perm + 1), 3)

@@tests
import numpy as np

def reference(a, b, n_perm, seed):
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, float), np.asarray(b, float)
    obs = abs(a.mean() - b.mean())
    c = np.concatenate([a, b])
    k = sum(abs(s[:len(a)].mean() - s[len(a):].mean()) >= obs for s in (rng.permutation(c) for _ in range(n_perm)))
    return round((k + 1) / (n_perm + 1), 3)

def test_reference():
    """Matches the expected procedure"""
    a = [2, 3, 1, 4, 2, 3, 5, 2]
    b = [1, 0, 2, 1, 1, 2, 0, 1]
    assert permutation_p_value(a, b, 2000, 0) == reference(a, b, 2000, 0)

def test_no_difference():
    """Identical distributions give a large p-value"""
    rng = np.random.default_rng(1)
    a, b = rng.normal(0, 1, 50), rng.normal(0, 1, 50)
    assert permutation_p_value(a, b, 1000, 2) > 0.05

def test_clear_difference():
    """Very different groups give a tiny p-value, but never exactly 0"""
    p = permutation_p_value([10, 11, 12, 13, 14] * 4, [1, 2, 3, 4, 5] * 4, 1000, 3)
    assert p == round(1 / 1001, 3), f"expected the smallest possible value, 1/1001, got {p}"
:::

:::exercise ht-sample-size How many bets?
Using the normal approximation, the number of bets needed to detect a win rate of `p_true` against `p_null` (one-sided, significance `alpha`, power `power`) is approximately:

$$
n = \left( \frac{z_{1-\alpha}\sqrt{p_0(1-p_0)} + z_{\text{power}}\sqrt{p_1(1-p_1)}}{p_1 - p_0} \right)^2
$$

where $z_q$ is `stats.norm.ppf(q)`. Write `bets_needed(p_true, p_null=0.5, alpha=0.05, power=0.8)` returning $n$ rounded **up** to a whole number (`math.ceil`).

@@starter
import math
from scipy import stats

def bets_needed(p_true, p_null=0.5, alpha=0.05, power=0.8):
    return 0

@@solution
import math
from scipy import stats

def bets_needed(p_true, p_null=0.5, alpha=0.05, power=0.8):
    z_a = stats.norm.ppf(1 - alpha)
    z_b = stats.norm.ppf(power)
    num = z_a * math.sqrt(p_null * (1 - p_null)) + z_b * math.sqrt(p_true * (1 - p_true))
    return math.ceil((num / (p_true - p_null)) ** 2)

@@tests
def test_two_percent():
    """A 51% bettor needs about 15,000 bets"""
    assert 15_400 <= bets_needed(0.51) <= 15_500, bets_needed(0.51)

def test_bigger_edge():
    """A 55% bettor needs far fewer"""
    assert 600 <= bets_needed(0.55) <= 625, bets_needed(0.55)

def test_more_power_needs_more():
    """Higher power needs more bets"""
    assert bets_needed(0.53, power=0.95) > bets_needed(0.53, power=0.8)
:::

:::exercise ht-bh Benjamini-Hochberg
Write `benjamini_hochberg(p_values, q=0.1)` returning a boolean NumPy array (in the original order) marking which hypotheses are discoveries:

1. sort the $m$ p-values from smallest to largest;
2. find the largest rank $i$ (counting from 1) with $p_{(i)} \le \frac{i}{m} q$;
3. the $i$ smallest p-values are discoveries. If no rank qualifies, there are none.

Note step 3: a p-value can be a discovery even if it fails its own threshold, as long as a larger one passes.

@@starter
import numpy as np

def benjamini_hochberg(p_values, q=0.1):
    p = np.asarray(p_values, dtype=float)
    return p < q

@@solution
import numpy as np

def benjamini_hochberg(p_values, q=0.1):
    p = np.asarray(p_values, dtype=float)
    m = len(p)
    order = np.argsort(p)
    passed = p[order] <= np.arange(1, m + 1) / m * q
    found = np.zeros(m, dtype=bool)
    if passed.any():
        last = np.nonzero(passed)[0].max()
        found[order[: last + 1]] = True
    return found

@@tests
import numpy as np
from scipy import stats

def test_small_example():
    """Worked by hand: thresholds 0.02, 0.04, 0.06, 0.08, 0.10"""
    # sorted: 0.01 <= 0.02 and 0.03 <= 0.04 pass; 0.07 > 0.06, 0.2 > 0.08 and 0.5 > 0.10 fail
    got = benjamini_hochberg([0.03, 0.5, 0.01, 0.07, 0.2], q=0.1)
    assert got.tolist() == [True, False, True, False, False], got.tolist()

def test_step_up():
    """A p-value that fails its own threshold is still found if a larger one passes"""
    # sorted: 0.011 > 0.01 (fails rank 1), but 0.019 <= 0.02 (passes rank 2)
    assert benjamini_hochberg([0.019, 0.011, 0.9, 0.8, 0.7], q=0.05).tolist() == [True, True, False, False, False]

def test_none():
    """No discoveries when nothing is small"""
    assert not benjamini_hochberg([0.3, 0.5, 0.9]).any()

def test_matches_scipy():
    """Agrees with scipy's adjusted p-values"""
    p = np.random.default_rng(0).uniform(0, 1, 300) ** 3
    assert np.array_equal(benjamini_hochberg(p, 0.1), stats.false_discovery_control(p) <= 0.1)
:::

:::quiz ht-quiz Quick check
? A p-value of 0.03 means:
- [ ] There's a 3% chance the null hypothesis is true
- [x] If the null hypothesis were true, results this extreme would happen about 3% of the time
- [ ] The effect is large
> It's about the data under H0, not the probability of H0.

? You test 100 strategies with no edge at the 5% level. About how many look significant?
- [ ] 0
- [x] 5
- [ ] 50
> That's the multiple testing trap.

? Why does the same 58% win rate become convincing over 1,000 tips but not 100?
- [x] Luck averages out with more data, so big deviations become very unlikely without skill
- [ ] Tipsters get better over time
- [ ] The p-value formula changes
> Standard errors shrink like √n.

? A trial of 2 million users finds a new page layout raises time on site by 0.2 seconds, p = 0.0001. What should you conclude?
- [ ] It's an important improvement: p is tiny
- [x] The difference is almost certainly real, but probably too small to matter
- [ ] It's a false positive
> With enough data, trivial differences become significant. Judge importance from the interval, in real units.

? You screen 500 genes and want a list for follow-up, accepting that about 1 in 10 entries might be a false lead. Which correction fits?
- [ ] None
- [ ] Bonferroni
- [x] Benjamini-Hochberg at q = 0.1
> BH controls the share of false discoveries; Bonferroni controls the chance of any false discovery, which is far stricter than needed here.

? What's the best protection against backtest overfitting?
- [x] Test the final strategy once on data you never used while developing it
- [ ] Try more strategies
- [ ] Use a bigger significance level
> Out-of-sample testing is the gold standard.
:::
