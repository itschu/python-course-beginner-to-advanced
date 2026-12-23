---
title: "Checkpoint: Math & Statistics for ML"
summary: Expected value, distributions, uncertainty, maximum likelihood, Bayesian inference, hypothesis tests, A/B tests, linear algebra, PCA and gradient descent in one test.
minutes: 60
kind: checkpoint
---

**Passing standard:** all seven exercises pass and you score at least 15/18 on the quiz.

:::quiz phase4-final Phase 4 quiz
? A bet at decimal odds 2.5 wins with probability 0.45. What is its expected profit per unit staked?
- [x] +0.125
- [ ] −0.10
- [ ] +0.45
> 0.45 × 1.5 − 0.55 × 1 = 0.125.

? Which distribution would you use for the number of wins in 200 independent bets?
- [x] Binomial
- [ ] Poisson
- [ ] Uniform
> A fixed number of independent yes/no trials.

? Your estimate of a win rate has a standard error of 0.04 from 100 bets. Roughly what will it be from 400 bets?
- [ ] 0.01
- [x] 0.02
- [ ] 0.04
> SE shrinks with √n: four times the data halves it.

? A strategy's p-value against "no edge" is 0.20. What should you conclude?
- [x] The results are quite consistent with luck; there's no good evidence of an edge
- [ ] There's a 20% chance the strategy has an edge
- [ ] The strategy loses money
> Absence of evidence isn't evidence of absence, but you certainly can't claim an edge.

? You tried 50 feature combinations and kept the best backtest. Why might its performance be overstated?
- [x] Picking the best of many tries selects for luck (multiple testing / overfitting)
- [ ] Backtests are always pessimistic
- [ ] 50 is too few combinations
> Test the chosen one on untouched data.

? What does the bootstrap do?
- [x] Estimates uncertainty by recomputing a statistic on many resamples of the data
- [ ] Collects new data
- [ ] Removes outliers
> It works for statistics without simple formulas.

? `X` is (500, 4) and `w` is (4,). What is `(X @ w).shape`?
- [x] (500,)
- [ ] (4,)
- [ ] (500, 4)
> One prediction per row.

? In the Poisson match model, the probability of an away win is the sum of:
- [ ] The diagonal of the score matrix
- [ ] Cells below the diagonal
- [x] Cells above the diagonal
> Rows are home goals and columns away goals; above the diagonal, away goals exceed home goals.

? Gradient descent overshoots and the loss grows each step. What do you change?
- [x] Reduce the learning rate
- [ ] Increase the learning rate
- [ ] Remove standardisation
> Smaller steps stop the overshooting.

? Why does shrinking team strengths towards average often improve predictions?
- [x] It reduces the influence of noise in small samples (regularisation)
- [ ] It makes the model more complex
- [ ] It uses future data
> Extreme estimates from small samples tend to be partly luck.

? A screening test has 95% sensitivity and 95% specificity, for a condition 1 in 200 people have. Someone tests positive. Roughly how likely are they to have it?
- [ ] 95%
- [ ] 50%
- [x] About 9%
> Per 10,000 people: about 48 true positives against about 498 false positives. The base rate dominates.

? You fit a model's parameters by maximum likelihood. What are you choosing?
- [x] The parameter values that make the observed data most probable under the model
- [ ] The parameter values that are most probable given the data
- [ ] The values with the smallest standard errors
> The second option is the Bayesian posterior's peak, which also needs a prior.

? A warranty study ends with 40% of machines still working. How should their unknown lifetimes enter the analysis?
- [ ] Drop them, since their lifetimes are unknown
- [ ] Record them as failing on the last day of the study
- [x] As censored observations: each contributes the probability of lasting at least as long as it was observed
> Both shortcuts bias the average life downwards.

? A chain has 80 stores of very different sizes. Partial pooling of their conversion rates will:
- [x] Pull small stores' rates strongly towards the chain average, and leave big stores' rates nearly unchanged
- [ ] Give every store the chain average
- [ ] Leave every store's rate unchanged
> The weight on a store's own rate is n / (n + a + b), so it depends on how much data the store has.

? An A/B test was planned for four weeks. The team checks daily and stops on day 6, the first day p < 0.05. What's the main problem?
- [ ] The sample is too large
- [x] Stopping at the first significant look inflates the false-positive rate well above 5%
- [ ] Six days is a whole number of weeks
> Each look is another chance for noise to cross the line. Plan looks in advance with stricter thresholds, or don't stop early.

? An A/B test's split is 51.5% / 48.5% on 100,000 users, when it was designed as 50/50. What do you do?
- [x] Treat it as a sample ratio mismatch and find the cause before trusting any result
- [ ] Nothing: 1.5 points is small
- [ ] Weight the groups back to 50/50
> At that size, a 1.5-point imbalance is far beyond chance. Something is losing or adding users unevenly.

? Before running PCA on sensor readings in amps, °C, bar and litres per second, you should:
- [x] Standardise each column, fitting the means and standard deviations on the training data
- [ ] Sort each column
- [ ] Nothing: PCA is unit-free
> Otherwise the column with the biggest numbers dominates, and the test data leaks into the scaling.

? Why does `np.linalg.lstsq` beat solving the normal equation for linear regression?
- [x] Forming XᵀX squares the condition number, losing accuracy, and fails outright when columns are dependent
- [ ] It gives a different, better answer in exact arithmetic
- [ ] It's the only way to fit an intercept
> Same target, but a numerically stable route to it, through the SVD.
:::

:::exercise cp4-ev-var Edge, risk and time
Write `bet_profile(p, odds, n)` returning a dictionary for `n` independent one-unit bets, each winning with probability `p` at decimal `odds`:

- `"ev_per_bet"`: expected profit per bet
- `"sd_per_bet"`: standard deviation of profit per bet
- `"ev_total"`, `"sd_total"`: expected total profit and its standard deviation over `n` bets
- `"p_profit"`: probability the total profit is above 0, using the normal approximation

Round everything to 4 decimals.

@@starter
import math
from scipy import stats

def bet_profile(p, odds, n):
    return {}

@@solution
import math
from scipy import stats

def bet_profile(p, odds, n):
    win, lose = odds - 1, -1.0
    ev = p * win + (1 - p) * lose
    sd = math.sqrt(p * (win - ev) ** 2 + (1 - p) * (lose - ev) ** 2)
    ev_total, sd_total = ev * n, sd * math.sqrt(n)
    p_profit = float(stats.norm(ev_total, sd_total).sf(0))
    return {k: round(v, 4) for k, v in {
        "ev_per_bet": ev, "sd_per_bet": sd, "ev_total": ev_total, "sd_total": sd_total, "p_profit": p_profit,
    }.items()}

@@tests
import math

def test_even_money():
    """A 52% even-money bettor over 1,000 bets"""
    got = bet_profile(0.52, 2.0, 1000)
    assert got["ev_per_bet"] == 0.04
    assert math.isclose(got["sd_per_bet"], round(math.sqrt(1 - 0.04 ** 2), 4))
    assert got["ev_total"] == 40.0
    assert 0.89 < got["p_profit"] < 0.91, got["p_profit"]

def test_no_edge():
    """No edge gives a 50% chance of profit"""
    assert bet_profile(0.5, 2.0, 100)["p_profit"] == 0.5
:::

:::exercise cp4-test Test a model's accuracy
A model predicted the winner of 230 out of 400 matches correctly. Always picking the home team would be right 46% of the time.

Write `beats_baseline(correct, total, baseline_rate, alpha=0.01)` returning a tuple `(p_value, significant)`: the one-sided exact binomial p-value that the model's accuracy is **greater** than `baseline_rate` (rounded to 5 decimals), and whether it's below `alpha`.

Then write `accuracy_ci(correct, total, n_boot, seed)`: a 95% bootstrap confidence interval for the accuracy. Build the array of outcomes (`correct` ones and `total - correct` zeros), resample it `n_boot` times with `rng = np.random.default_rng(seed)` and `rng.choice(..., replace=True)`, and return the 2.5th and 97.5th percentiles of the means, rounded to 3 decimals.

@@starter
import numpy as np
from scipy import stats

def beats_baseline(correct, total, baseline_rate, alpha=0.01):
    return (1.0, False)

def accuracy_ci(correct, total, n_boot, seed):
    return (0.0, 0.0)

@@solution
import numpy as np
from scipy import stats

def beats_baseline(correct, total, baseline_rate, alpha=0.01):
    p = stats.binomtest(correct, total, baseline_rate, alternative="greater").pvalue
    return (round(p, 5), bool(p < alpha))

def accuracy_ci(correct, total, n_boot, seed):
    rng = np.random.default_rng(seed)
    outcomes = np.array([1] * correct + [0] * (total - correct))
    means = [rng.choice(outcomes, size=total, replace=True).mean() for _ in range(n_boot)]
    low, high = np.percentile(means, [2.5, 97.5])
    return (round(float(low), 3), round(float(high), 3))

@@tests
import numpy as np
from scipy import stats

def test_p_value():
    """230/400 against a 46% baseline"""
    p, sig = beats_baseline(230, 400, 0.46)
    assert p == round(stats.binomtest(230, 400, 0.46, alternative="greater").pvalue, 5)
    assert sig is True

def test_not_significant():
    """A small improvement isn't significant"""
    assert beats_baseline(190, 400, 0.46)[1] is False

def test_ci():
    """Bootstrap interval contains the accuracy"""
    lo, hi = accuracy_ci(230, 400, 2000, 0)
    assert lo < 0.575 < hi and 0.05 < hi - lo < 0.15
:::

:::exercise cp4-gd Fit by gradient descent
Fit a line $y = a + bx$ by gradient descent on mean squared error. Write `fit_line(x, y, lr, epochs)` returning `(a, b)`:

- start from `a = 0`, `b = 0`
- each epoch, compute predictions `a + b * x`, the errors `pred - y`, and the gradients $\partial L/\partial a = 2\,\text{mean}(\text{err})$ and $\partial L/\partial b = 2\,\text{mean}(\text{err} \cdot x)$
- update both with the learning rate

@@starter
import numpy as np

def fit_line(x, y, lr, epochs):
    a, b = 0.0, 0.0
    return a, b

@@solution
import numpy as np

def fit_line(x, y, lr, epochs):
    x, y = np.asarray(x, float), np.asarray(y, float)
    a, b = 0.0, 0.0
    for _ in range(epochs):
        err = a + b * x - y
        a -= lr * 2 * err.mean()
        b -= lr * 2 * (err * x).mean()
    return a, b

@@tests
import numpy as np

def test_recovers_line():
    """Recovers y = 1.5 + 0.8x from noisy data"""
    rng = np.random.default_rng(0)
    x = rng.uniform(-2, 2, 300)
    y = 1.5 + 0.8 * x + rng.normal(0, 0.1, 300)
    a, b = fit_line(x, y, 0.1, 500)
    assert abs(a - 1.5) < 0.05 and abs(b - 0.8) < 0.05, (a, b)

def test_matches_least_squares():
    """Converges to the least-squares solution"""
    x = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    y = np.array([1.0, 2.9, 5.2, 7.1, 8.8])
    a, b = fit_line(x, y, 0.05, 5000)
    ref_b, ref_a = np.polyfit(x, y, 1)
    assert np.isclose(a, ref_a, atol=1e-3) and np.isclose(b, ref_b, atol=1e-3)
:::

:::exercise cp4-rate Rates with different exposure
An operations team logs incidents for several services, each watched for a different number of hours. Model each service's incidents as Poisson with a common rate $\lambda$ per hour, so a service watched for $t_i$ hours has mean $\lambda t_i$.

Write `incident_rate(counts, hours)` returning a tuple `(rate, se)`: the maximum likelihood rate per hour, $\hat\lambda = \sum c_i / \sum t_i$, and its standard error $\sqrt{\hat\lambda / \sum t_i}$, both rounded to 5 decimals.

(Averaging each service's own rate $c_i / t_i$ is a common mistake: it gives a service watched for 2 hours as much say as one watched for 2,000.)

@@starter
import numpy as np

def incident_rate(counts, hours):
    counts, hours = np.asarray(counts, float), np.asarray(hours, float)
    rate = np.mean(counts / hours)
    return (round(float(rate), 5), 0.0)

@@solution
import numpy as np

def incident_rate(counts, hours):
    counts, hours = np.asarray(counts, float), np.asarray(hours, float)
    exposure = hours.sum()
    rate = counts.sum() / exposure
    return (round(float(rate), 5), round(float(np.sqrt(rate / exposure)), 5))

@@tests
import numpy as np
from scipy import optimize, stats

def test_value():
    """Total incidents over total hours"""
    rate, se = incident_rate([3, 0, 12], [100, 2, 400])
    assert rate == round(15 / 502, 5) and se == round((15 / 502 / 502) ** 0.5, 5)

def test_is_the_mle():
    """Matches a numerical maximum of the Poisson likelihood"""
    c, t = np.array([4, 7, 1, 9]), np.array([50.0, 120.0, 10.0, 200.0])
    res = optimize.minimize_scalar(lambda lam: -stats.poisson.logpmf(c, lam * t).sum(), bounds=(1e-6, 1), method="bounded")
    assert abs(incident_rate(c, t)[0] - res.x) < 1e-4

def test_not_the_average_of_rates():
    """A briefly watched service doesn't dominate"""
    rate, _ = incident_rate([1, 10], [1, 1000])
    assert rate < 0.02, "don't average the per-service rates"
:::

:::exercise cp4-supplier Inspect or not?
A factory's prior for a supplier's defect rate is $\text{Beta}(a, b)$. The supplier has delivered `n` parts with `k` defects. Each month the factory uses `parts` parts; a defect that reaches the line costs `rework` pounds; inspecting every part costs `inspect` pounds per part and catches every defect.

Write `inspection_plan(a, b, k, n, parts, rework, inspect)` returning a dictionary with `"posterior_mean"` (rounded to 5 decimals), `"cost_inspect"` and `"cost_skip"` (the expected monthly costs, rounded to 2 decimals) and `"decision"`: `"inspect"` if inspecting is cheaper in expectation, otherwise `"skip"`.

@@starter
def inspection_plan(a, b, k, n, parts, rework, inspect):
    return {}

@@solution
def inspection_plan(a, b, k, n, parts, rework, inspect):
    mean = (a + k) / (a + b + n)
    cost_inspect = parts * inspect
    cost_skip = parts * rework * mean
    return {
        "posterior_mean": round(mean, 5),
        "cost_inspect": round(cost_inspect, 2),
        "cost_skip": round(cost_skip, 2),
        "decision": "inspect" if cost_inspect < cost_skip else "skip",
    }

@@tests
def test_lesson_case():
    """The Bayesian inference lesson's supplier: skipping is slightly cheaper"""
    got = inspection_plan(8.1, 335.9, 3, 400, 8000, 15.0, 0.25)
    assert got["posterior_mean"] == round(11.1 / 744, 5)
    assert got["cost_inspect"] == 2000.0 and got["decision"] == "skip", got

def test_expensive_rework():
    """When rework is expensive, inspect"""
    assert inspection_plan(8.1, 335.9, 3, 400, 8000, 45.0, 0.25)["decision"] == "inspect"

def test_uses_the_prior():
    """Zero defects so far doesn't mean a zero rate"""
    got = inspection_plan(2, 60, 0, 40, 1000, 20.0, 0.1)
    assert got["posterior_mean"] == round(2 / 102, 5) and got["decision"] == "inspect", got
:::

:::exercise cp4-ab Read an A/B test
Write `read_test(conv_a, n_a, conv_b, n_b)` returning a dictionary with:

- `"srm_p"`: the chi-square p-value for a 50/50 split of `n_a` and `n_b` (`scipy.stats.chisquare`), rounded to 4 decimals
- `"lift"`: B's conversion rate minus A's, rounded to 4 decimals
- `"ci"`: a 95% interval for the lift, `lift ± 1.96 × SE` with $\text{SE} = \sqrt{p_A(1-p_A)/n_A + p_B(1-p_B)/n_B}$, as a tuple rounded to 4 decimals
- `"p_value"`: the two-sided p-value of the pooled z-test, $z = \text{lift} / \sqrt{\bar p(1 - \bar p)(1/n_A + 1/n_B)}$ with $\bar p$ the overall conversion rate, rounded to 4 decimals

@@starter
from scipy import stats

def read_test(conv_a, n_a, conv_b, n_b):
    return {}

@@solution
import math
from scipy import stats

def read_test(conv_a, n_a, conv_b, n_b):
    pa, pb = conv_a / n_a, conv_b / n_b
    lift = pb - pa
    se = math.sqrt(pa * (1 - pa) / n_a + pb * (1 - pb) / n_b)
    pooled = (conv_a + conv_b) / (n_a + n_b)
    z = lift / math.sqrt(pooled * (1 - pooled) * (1 / n_a + 1 / n_b))
    return {
        "srm_p": round(float(stats.chisquare([n_a, n_b]).pvalue), 4),
        "lift": round(lift, 4),
        "ci": (round(lift - 1.96 * se, 4), round(lift + 1.96 * se, 4)),
        "p_value": round(float(2 * stats.norm.sf(abs(z))), 4),
    }

@@tests
from statsmodels.stats.proportion import proportions_ztest

def test_checkout():
    """The checkout test from Experiments and A/B tests"""
    got = read_test(4092, 14062, 4351, 14152)
    assert got["lift"] == 0.0165 and got["srm_p"] > 0.5
    assert got["ci"][0] > 0.005 and got["ci"][1] < 0.028, got["ci"]
    assert got["p_value"] == round(proportions_ztest([4351, 4092], [14152, 14062])[1], 4)

def test_two_sided():
    """A worse B gives the same p-value as an equally better B"""
    assert read_test(500, 2000, 450, 2000)["p_value"] == read_test(450, 2000, 500, 2000)["p_value"]

def test_srm():
    """A badly unbalanced split has a tiny SRM p-value"""
    assert read_test(300, 10000, 300, 9400)["srm_p"] < 0.001
:::

:::exercise cp4-pca How many components?
Write `components_needed(X, target=0.9)`: standardise the columns of `X` (subtract the mean, divide by the standard deviation), take the singular values of the result, and return the smallest number of components whose explained variance ratios add up to at least `target`.

@@starter
import numpy as np

def components_needed(X, target=0.9):
    return 1

@@solution
import numpy as np

def components_needed(X, target=0.9):
    X = np.asarray(X, dtype=float)
    Z = (X - X.mean(axis=0)) / X.std(axis=0)
    s = np.linalg.svd(Z, compute_uv=False)
    cumulative = np.cumsum(s ** 2) / np.sum(s ** 2)
    return int(np.searchsorted(cumulative, target - 1e-12) + 1)

@@tests
import numpy as np
from sklearn.decomposition import PCA

def data(seed=0):
    rng = np.random.default_rng(seed)
    factors = rng.normal(size=(1000, 3))
    X = factors @ rng.normal(size=(3, 10)) + rng.normal(0, 0.3, (1000, 10))
    return X * rng.uniform(1, 500, 10)                    # wildly different units

def test_matches_sklearn():
    """Agrees with scikit-learn on standardised data"""
    X = data()
    Z = (X - X.mean(axis=0)) / X.std(axis=0)
    cum = np.cumsum(PCA().fit(Z).explained_variance_ratio_)
    for t in [0.5, 0.8, 0.9, 0.99]:
        assert components_needed(X, t) == int(np.argmax(cum >= t) + 1), t

def test_standardises():
    """Units don't matter after standardising: three factors need about three components"""
    assert components_needed(data(1), 0.9) == 3

def test_exact_target():
    """A target of 1.0 needs every component"""
    assert components_needed(data(2)[:, :4], 1.0) == 4
:::

## Phase 4 complete

You now have the mathematical toolkit that underpins machine learning: probability and expected value for decisions, distributions for modelling, sampling theory for honesty about uncertainty, maximum likelihood and Bayesian inference for fitting models and updating beliefs, hypothesis tests and experiments for telling real effects from noise, linear algebra, the SVD and PCA for data, and gradient descent for learning. Phase 5 builds on all of it with scikit-learn.
