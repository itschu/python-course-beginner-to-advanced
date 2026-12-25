---
title: Probability and expected value
summary: The rules of probability, independence, conditional probability, Bayes' theorem for screening tests and base rates, and expected value and variance, the two numbers that decide whether any bet, trade or decision is worth making.
minutes: 55
kind: lesson
---

Machine learning models output probabilities. Diagnosing a patient, blocking a payment, accepting a batch of parts, placing a bet: these are decisions made under uncertainty. All of them rest on a handful of ideas from probability. We'll learn them by computing and simulating, not by proving theorems.

:::info Before you start: the maths this phase assumes
This phase teaches probability, statistics, linear algebra and the calculus that machine learning needs, but it assumes you're comfortable with secondary-school maths. If any of these feel rusty, spend an evening or two on them first. They aren't taught on this site.

- **Fractions, percentages and ratios**, and the order of operations: [percentages (Maths Is Fun)](https://www.mathsisfun.com/percentage.html), [Khan Academy: pre-algebra](https://www.khanacademy.org/math/pre-algebra)
- **Rearranging and solving simple equations**: [solving equations (Maths Is Fun)](https://www.mathsisfun.com/algebra/equations-solving.html), [Khan Academy: algebra 1](https://www.khanacademy.org/math/algebra)
- **Powers, roots and scientific notation** (such as $10^{-6}$): [exponents](https://www.mathsisfun.com/exponent.html), [scientific notation](https://www.mathsisfun.com/numbers/scientific-notation.html)
- **Exponential growth and decay**: [exponential growth (Maths Is Fun)](https://www.mathsisfun.com/algebra/exponential-growth.html)
- **Logarithms**: what $\log$ and $\ln$ mean and the basic rules, such as $\log(ab) = \log a + \log b$. Machine learning uses them everywhere (log loss, log scales, log-likelihood). See [logarithms (Maths Is Fun)](https://www.mathsisfun.com/algebra/logarithms.html), [using logs in the real world (BetterExplained)](https://betterexplained.com/articles/using-logs-in-the-real-world/) and [Khan Academy: algebra 2](https://www.khanacademy.org/math/algebra2)
- **Functions, graphs and the slope of a line**: [functions](https://www.mathsisfun.com/sets/function.html), [slope](https://www.mathsisfun.com/geometry/slope.html)
- **Summation notation**: reading $\sum_{i=1}^{n} x_i$ as "add up $x_1$ to $x_n$": [sigma notation (Maths Is Fun)](https://www.mathsisfun.com/algebra/sigma-notation.html)
- **Greek letters as names**: formulas use $\mu$ (mean), $\sigma$ (standard deviation), $\lambda$ (a rate) and $\theta$ (parameters). They're just variable names; each lesson says what they stand for.

The phase's resource list (on the Resources page) adds free courses and videos for the statistics, linear algebra and calculus taught here.
:::

## Probability basics

A **probability** is a number from 0 (impossible) to 1 (certain). Three rules cover most of what you need:

- **Complement:** $P(\text{not } A) = 1 - P(A)$
- **Addition:** $P(A \text{ or } B) = P(A) + P(B) - P(A \text{ and } B)$. Subtract the overlap, or you count it twice. When $A$ and $B$ can't happen together (they're **mutually exclusive**), the overlap is 0 and the probabilities simply add.
- **Multiplication:** $P(A \text{ and } B) = P(A) \times P(B \mid A)$, where $P(B \mid A)$ is the probability of $B$ once you know $A$ happened (more on that below). When $A$ and $B$ are **independent**, knowing one tells you nothing about the other, so $P(B \mid A) = P(B)$ and $P(A \text{ and } B) = P(A) \times P(B)$.

A parcel carrier's records show that 8% of parcels arrive late, 3% arrive damaged, and 1.2% are both:

```python
p_late, p_damaged, p_both = 0.08, 0.03, 0.012

p_on_time = 1 - p_late                                   # complement
p_problem = p_late + p_damaged - p_both                  # addition: late OR damaged, counting the overlap once
print(f"on time {p_on_time:.0%}; late or damaged {p_problem:.1%} (not {p_late + p_damaged:.0%})")

# Are they independent? If so, P(both) would equal P(late) x P(damaged).
print(f"if independent, both would happen {p_late * p_damaged:.2%} of the time; actually {p_both:.1%}")
print(f"P(damaged | late) = {p_both / p_late:.0%}, against P(damaged) = {p_damaged:.0%} overall")
```

Late parcels are five times as likely to be damaged as parcels in general: they're the ones that went through an extra depot, or sat in a wet van. Multiplying probabilities as if events were independent, when they share a cause, badly underestimates how often they happen together. That mistake has a long history: in risk models that treated mortgage defaults as independent, in safety cases that treated two backup pumps on the same power supply as independent, and in accumulator bets ("parlays"), where five selections at 60% each have only a $0.6^5 \approx 8\%$ chance of all winning, and the bookmaker's margin is multiplied five times too.

### Checking independence in data

With data you can check independence directly: compare the conditional rate with the overall rate. Are houses with gardens spread evenly across neighbourhoods?

```python
import pandas as pd

houses = pd.read_csv("data/houses.csv")
overall = houses["has_garden"].mean()
by_area = houses.groupby("neighbourhood")["has_garden"].mean()
print(f"P(garden) = {overall:.2f}")
print(by_area.round(2).rename("P(garden | neighbourhood)"))
```

If having a garden were independent of the neighbourhood, every row would be close to the overall rate. Big gaps mean the two are related, which is exactly what makes one useful for predicting the other. Here most neighbourhoods are close to 53%, and Industrial stands out at 64%. (How big a gap is too big to be chance is a question for [Hypothesis testing](/learn/math-for-ml/hypothesis-testing).)

## Probability as long-run frequency

A probability says how often something happens over many repetitions. Simulation makes this concrete. This is the **law of large numbers**: the observed frequency settles towards the true probability as the number of trials grows. A production line makes parts with a true defect rate of 2%:

```python
import numpy as np

rng = np.random.default_rng(0)
p = 0.02
for n in [10, 100, 1_000, 10_000, 1_000_000]:
    defective = rng.random(n) < p
    print(f"{n:>9,} parts inspected: defect rate {defective.mean():.4f}")
print(f"chance of finding no defects at all in 10 parts: {(1 - p) ** 10:.0%}")
```

With 10 parts, the observed rate can be wildly off: five times the truth here, and most of the time it would be exactly zero. That's the first warning about judging anything (a supplier, a strategy, a tipster) on a small sample.

## Conditional probability

$P(A \mid B)$, read "the probability of A given B", is the probability of A once you know B happened:

$$
P(A \mid B) = \frac{P(A \text{ and } B)}{P(B)}
$$

With data, it's just filtering then counting:

```python
import pandas as pd

df = pd.read_csv("data/matches.csv")
p_home = (df["FTR"] == "H").mean()
leading_shots = df[df["HS"] > df["AS"]]
p_home_given_more_shots = (leading_shots["FTR"] == "H").mean()

print(f"P(home win) = {p_home:.3f}")
print(f"P(home win | home had more shots) = {p_home_given_more_shots:.3f}")
```

Knowing B changes the probability of A, which is exactly what a predictive feature does. A machine learning classifier is, in the end, a machine for estimating $P(\text{outcome} \mid \text{features})$.

## Bayes' theorem

Bayes' theorem flips a conditional probability around:

$$
P(A \mid B) = \frac{P(B \mid A)\, P(A)}{P(B)}
$$

The classic case is **medical screening**. A screening test for a disease has:

- **sensitivity** 90%: it's positive for 90% of people who have the disease, $P(+ \mid \text{disease})$;
- **specificity** 95%: it's negative for 95% of people who don't, so it gives a **false positive** for the other 5%;
- and the disease's **prevalence**, the share of people screened who have it, is 1%.

You test positive. How likely is it that you have the disease?

```python
prevalence, sensitivity, specificity = 0.01, 0.90, 0.95

p_positive = sensitivity * prevalence + (1 - specificity) * (1 - prevalence)
ppv = sensitivity * prevalence / p_positive                 # P(disease | positive)
npv = specificity * (1 - prevalence) / (1 - p_positive)     # P(no disease | negative)
print(f"P(positive) = {p_positive:.4f}")
print(f"P(disease | positive) = {ppv:.1%}   (the positive predictive value)")
print(f"P(no disease | negative) = {npv:.2%}   (the negative predictive value)")

# The same thing as counts, which is how to explain it to anyone
people = 10_000
sick = people * prevalence
true_pos, false_pos = sick * sensitivity, (people - sick) * (1 - specificity)
print(f"\nOf {people:,} people: {true_pos:.0f} true positives and {false_pos:.0f} false positives")
```

Only about 15%. The test is good, but the disease is rare: of 10,000 people, the 100 who are ill produce 90 true positives, while the 9,900 who aren't produce 495 false alarms. That's why screening programmes follow a positive result with a second, more specific test, and why the same test is far more useful in a clinic, where many patients already have symptoms and the prevalence is higher:

```python
def ppv(prevalence, sensitivity=0.90, specificity=0.95):
    return sensitivity * prevalence / (sensitivity * prevalence + (1 - specificity) * (1 - prevalence))

for prev in [0.001, 0.01, 0.10, 0.30]:
    print(f"prevalence {prev:>5.1%}: P(disease | positive) = {ppv(prev):.0%}")

first = ppv(0.01)
print(f"\nafter one positive: {first:.0%}; after a second, independent positive: {ppv(first):.0%}")
```

This **base rate** effect fools people constantly. Fraud models flag mostly legitimate payments when fraud is rare; most "profitable" tipsters are lucky when skilled ones are rare; a security alarm that's "99% accurate" still rings mostly for nothing. Whenever you hear an accuracy figure, ask: how common is the thing being detected?

## Expected value

The **expected value** (EV) of a random quantity is its probability-weighted average: what you'd get on average if you repeated the situation forever.

$$
E[X] = \sum_i x_i \, P(x_i)
$$

For a bet of stake $s$ at decimal odds $o$ with win probability $p$:

$$
E[\text{profit}] = p \cdot s\,(o - 1) + (1 - p)(-s)
$$

```python
def ev(p, odds, stake=1.0):
    return p * stake * (odds - 1) - (1 - p) * stake

print(f"{ev(0.50, 2.10):+.3f} per unit: positive EV")
print(f"{ev(0.50, 1.90):+.3f} per unit: negative EV")
print(f"{ev(1 / 2.10, 2.10):+.3f} per unit: your probability equals the implied one, so EV is exactly 0")
```

A bet has positive EV exactly when $p > 1/o$: your probability beats the implied probability. Every serious betting or trading strategy comes down to this.

Expected value decides far more than bets. A card payments team has a model that gives each transaction a probability of fraud. Blocking a fraudulent payment saves its amount; blocking a genuine one costs a lost sale and an annoyed customer, which the team values at £15. Block when the expected saving beats the expected cost:

```python
def ev_of_blocking(p_fraud, amount, cost_of_false_block=15.0):
    return p_fraud * amount - (1 - p_fraud) * cost_of_false_block

for p_fraud, amount in [(0.02, 40), (0.02, 2_000), (0.30, 40), (0.10, 120)]:
    ev = ev_of_blocking(p_fraud, amount)
    print(f"P(fraud) {p_fraud:.0%}, £{amount:>5,}: EV of blocking £{ev:+8.2f} -> {'block' if ev > 0 else 'allow'}")
```

The same 2% fraud probability means "allow" for a £40 payment and "block" for a £2,000 one. A single probability threshold for every payment would be wrong for both. Turning probabilities into decisions through costs is something you'll do again and again in this course.


## Variance: how bumpy is the ride?

EV tells you the average; **variance** tells you how far results spread around it. Its square root, the **standard deviation**, is in the same units as the outcome:

$$
\text{Var}(X) = E\big[(X - E[X])^2\big]
$$

```python
import math

def ev(p, odds, stake=1.0):
    return p * stake * (odds - 1) - (1 - p) * stake

def bet_std(p, odds, stake=1.0):
    win, lose = stake * (odds - 1), -stake
    mean = p * win + (1 - p) * lose
    variance = p * (win - mean) ** 2 + (1 - p) * (lose - mean) ** 2
    return math.sqrt(variance)

for p, odds in [(0.52, 2.0), (0.11, 10.0)]:
    print(f"p={p}, odds={odds}: EV {ev(p, odds):+.3f}, std {bet_std(p, odds):.2f} per unit")
```

Both bets have a similar edge (+4% and +10%), but the long shot's results swing about three times as much. Over $n$ independent bets, the EV grows like $n$ but the standard deviation only like $\sqrt{n}$, which is why a real edge eventually shows through the noise, and why it can take thousands of bets to be sure it's there.

## Practice

:::exercise prob-accumulator Accumulator maths
Write `accumulator(probabilities, odds)` for a multi-bet where **every** selection must win. Return a tuple `(win_probability, combined_odds, ev_per_unit)`:

- the win probability is the product of the probabilities (assume independence),
- the combined odds are the product of the odds,
- the EV per unit staked is `p * (combined_odds - 1) - (1 - p)`.

Round all three to 4 decimals.

@@starter
def accumulator(probabilities, odds):
    return (0.0, 0.0, 0.0)

@@solution
import math

def accumulator(probabilities, odds):
    p = math.prod(probabilities)
    combined = math.prod(odds)
    ev = p * (combined - 1) - (1 - p)
    return (round(p, 4), round(combined, 4), round(ev, 4))

@@tests
def test_two_legs():
    """Two independent selections"""
    assert accumulator([0.5, 0.5], [2.1, 2.1]) == (0.25, 4.41, 0.1025)

def test_three_legs():
    """Margins compound: a slightly negative leg becomes clearly negative"""
    p, o, ev = accumulator([0.6, 0.6, 0.6], [1.6, 1.6, 1.6])
    assert (p, o) == (0.216, 4.096)
    assert ev == round(0.216 * 3.096 - 0.784, 4)

def test_single():
    """One leg is just a single bet"""
    assert accumulator([0.4], [2.5]) == (0.4, 2.5, 0.0)
:::

:::exercise prob-conditional Conditional probability from data
Using `data/matches.csv`, write `p_home_win_given(df, condition)` where `condition` is a boolean Series aligned with `df`. Return $P(\text{home win} \mid \text{condition})$ rounded to 3 decimals.

Then write `shot_lift(df)`: the conditional home win probability given that the home side had **at least 5 more shots on target** than the away side (`HST - AST >= 5`), divided by the overall home win probability, rounded to 2 decimals. (A "lift" above 1 means the condition makes a home win more likely.)

@@starter
import pandas as pd

def p_home_win_given(df, condition):
    return 0.0

def shot_lift(df):
    return 0.0

@@solution
import pandas as pd

def p_home_win_given(df, condition):
    return round((df.loc[condition, "FTR"] == "H").mean(), 3)

def shot_lift(df):
    conditional = (df.loc[df["HST"] - df["AST"] >= 5, "FTR"] == "H").mean()
    overall = (df["FTR"] == "H").mean()
    return round(conditional / overall, 2)

@@tests
import pandas as pd

def test_conditional():
    """Conditional probability by filtering"""
    df = pd.read_csv("data/matches.csv")
    cond = df["AvgH"] < 2.0
    assert p_home_win_given(df, cond) == round((df[cond]["FTR"] == "H").mean(), 3)

def test_lift():
    """Lift for a big shots-on-target advantage"""
    df = pd.read_csv("data/matches.csv")
    exp = round((df[df["HST"] - df["AST"] >= 5]["FTR"] == "H").mean() / (df["FTR"] == "H").mean(), 2)
    assert shot_lift(df) == exp
    assert shot_lift(df) > 1
:::

:::exercise prob-bayes Bayes for spam filters
An email filter flags emails containing the word "winner". 2% of emails are spam. 40% of spam emails contain "winner", and 0.5% of genuine emails do.

Write `bayes(prior, p_evidence_given_true, p_evidence_given_false)` returning the posterior probability $P(\text{true} \mid \text{evidence})$, and set `p_spam_given_winner` to the answer for this example, rounded to 3 decimals.

@@starter
def bayes(prior, p_evidence_given_true, p_evidence_given_false):
    return 0.0

p_spam_given_winner = 0.0

@@solution
def bayes(prior, p_evidence_given_true, p_evidence_given_false):
    evidence = p_evidence_given_true * prior + p_evidence_given_false * (1 - prior)
    return p_evidence_given_true * prior / evidence

p_spam_given_winner = round(bayes(0.02, 0.40, 0.005), 3)

@@tests
import math

def test_bayes_function():
    """The screening example: P(disease | positive) is about 15.4%"""
    assert math.isclose(bayes(0.01, 0.90, 0.05), 0.009 / 0.0585)

def test_spam():
    """P(spam | 'winner') is 0.62"""
    assert p_spam_given_winner == 0.62, p_spam_given_winner

def test_no_information():
    """Evidence that's equally likely either way doesn't change the prior"""
    assert math.isclose(bayes(0.3, 0.5, 0.5), 0.3)
:::

:::exercise prob-fraud Block or allow?
A payments team has to decide, for each transaction, whether to block it. Write `block_decisions(p_fraud, amounts, cost_false_block, review_cost=None)`:

- `p_fraud` and `amounts` are lists of the same length: each payment's probability of being fraud, and its amount in pounds.
- Blocking saves the amount if the payment is fraud, and costs `cost_false_block` if it's genuine.
- Return a list of `"block"` or `"allow"`, choosing `"block"` when the expected value of blocking, $p \times \text{amount} - (1 - p) \times \text{cost}$, is **positive**.
- If `review_cost` is given, there's a third option, `"review"`: a person checks the payment for `review_cost` pounds and always gets it right, so its expected value is $p \times \text{amount} - \text{review cost}$. Choose whichever of the three options has the highest expected value (allowing has expected value 0). On ties, prefer `"allow"`, then `"review"`.

@@starter
def block_decisions(p_fraud, amounts, cost_false_block, review_cost=None):
    return ["allow"] * len(amounts)

@@solution
def block_decisions(p_fraud, amounts, cost_false_block, review_cost=None):
    decisions = []
    for p, amount in zip(p_fraud, amounts):
        options = {"allow": 0.0}
        if review_cost is not None:
            options["review"] = p * amount - review_cost
        options["block"] = p * amount - (1 - p) * cost_false_block
        decisions.append(max(options, key=lambda k: options[k]))
    return decisions

@@tests
def test_amount_matters():
    """The same probability can mean allow for a small payment and block for a big one"""
    assert block_decisions([0.02, 0.02], [40, 2000], 15) == ["allow", "block"]

def test_break_even():
    """Exactly break-even is allowed, not blocked"""
    # 0.5 * 15 - 0.5 * 15 = 0
    assert block_decisions([0.5], [15], 15) == ["allow"]

def test_review_option():
    """A cheap review beats blocking when a wrong block is expensive"""
    got = block_decisions([0.05, 0.05, 0.9, 0.001], [400, 400, 400, 400], 30, review_cost=5)
    assert got == ["review", "review", "block", "allow"], got

def test_review_not_given():
    """Without a review option, only block or allow"""
    assert block_decisions([0.05, 0.1], [400, 400], 30) == ["allow", "block"]

@@hint
Build a dictionary of options and their expected values, inserting `"allow"` first and `"review"` second. `max` returns the first key with the highest value, so insertion order breaks ties.
:::

:::quiz prob-quiz Quick check
? A bet at decimal odds 3.0 has positive expected value when your probability is:
- [ ] Above 0.25
- [x] Above 0.333
- [ ] Above 0.5
> Positive EV requires p > 1/odds = 0.333.

? Two bets have the same EV. Bet A is at odds 1.5, bet B at odds 12. Which has the larger variance?
- [ ] A
- [x] B
> Long odds mean rare, large wins: much bigger swings.

? Over n independent bets, how does the standard deviation of total profit grow?
- [ ] Like n
- [x] Like √n
- [ ] It stays constant
> EV grows like n, so the signal eventually beats the noise.

? A fraud model catches 95% of fraud and wrongly flags 2% of genuine payments. Fraud is 1 payment in 1,000. Roughly what share of flagged payments are fraud?
- [ ] 95%
- [ ] 50%
- [x] About 5%
> Per 100,000 payments: 95 frauds caught against about 2,000 genuine payments flagged. The base rate dominates.

? Faults in two backup pumps are each 1% likely in a year. Why might "both fail" be much more likely than 0.01%?
- [x] They may share a cause, such as the same power supply, so they aren't independent
- [ ] Probabilities can't be multiplied
- [ ] Because 1% is a rough estimate
> Multiplying assumes independence. Shared causes make joint failures far more common.
:::
