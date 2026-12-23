---
title: Causal inference for decisions
summary: Estimate what an action actually changes. Correlation versus effect, confounders and causal diagrams, why randomised experiments are the gold standard, regression adjustment, propensity scores and weighting, difference-in-differences, regression discontinuity, uplift modelling, and the checks a sceptical reviewer will ask for.
minutes: 75
kind: lesson
---

An online homeware shop moved most of the parcels from its two busiest depots to a cheaper carrier, Parcelway, in September 2024. Customer complaints about late deliveries went up. The operations director wants to know: how many extra late deliveries did the switch cause, and was the saving worth it? Meanwhile the marketing team reports that members of its loyalty scheme spend twice as much as everyone else, and wants a bigger budget for it.

Both are **causal** questions: what would have happened *if we had acted differently*? A predictive model can't answer them on its own. A model that predicts late deliveries well may lean on features that merely accompany lateness; a model that finds loyalty members spend more says nothing about whether the scheme made them spend it. This lesson is about estimating effects of actions from data, and about knowing when the data can't tell you.

It builds on [Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests) from Phase 4, which covered the case where you *can* randomise, and briefly introduced difference-in-differences.

## Correlation versus effect

Write $Y(1)$ for the outcome a unit would have with the action (the **treatment**) and $Y(0)$ without it. These are **potential outcomes**. The effect for one unit is $Y(1) - Y(0)$, and you never see both: a customer either joined the scheme or didn't. What you can estimate are averages:

- the **average treatment effect** (ATE), $E[Y(1) - Y(0)]$, over everyone;
- the **average treatment effect on the treated** (ATT), over those who actually received it. "What did the scheme do for its members?" is an ATT question.

A simple comparison of treated and untreated units estimates the effect only if the two groups would have had the same outcomes without the treatment. When something affects both who gets treated and the outcome, it doesn't: that something is a **confounder**.

Here's the loyalty scheme, simulated so you can see the truth. Customers who already spend more and visit more often are far more likely to join, and joining raises monthly spend by £4:

```python
import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
n = 6000
past_spend = rng.gamma(2.0, 15.0, n)                       # £ a month in the year before the scheme
visits = rng.poisson(1 + past_spend / 12)                  # site visits a month
join_logit = -2.2 + 0.035 * past_spend + 0.1 * visits
member = rng.random(n) < 1 / (1 + np.exp(-join_logit))
true_effect = 4.0
spend = 0.9 * past_spend + 1.5 * visits + true_effect * member + rng.normal(0, 8, n)
customers = pd.DataFrame({"past_spend": past_spend, "visits": visits, "member": member.astype(int), "spend": spend})

print(f"{member.mean():.0%} joined")
print(customers.groupby("member")[["past_spend", "visits", "spend"]].mean().round(1))
naive = customers.loc[customers["member"] == 1, "spend"].mean() - customers.loc[customers["member"] == 0, "spend"].mean()
print(f"\nnaive difference in spend: £{naive:.2f} a month (true effect £{true_effect:.2f})")
```

The naive comparison credits the scheme with about £23 a month, nearly six times its real effect, because members were already bigger spenders. Every method in this lesson is a way of building a fairer comparison.

## Confounders, mediators and colliders: draw the diagram

A **causal diagram** (a directed acyclic graph, or DAG) writes down your assumptions about what causes what. For the loyalty scheme:

```text
past_spend ──► member ──► spend
     │            ▲          ▲
     └──► visits ─┘          │
     │                       │
     └───────────────────────┘ (and visits ──► spend)
```

Reading it tells you what to adjust for:

- A **confounder** causes both the treatment and the outcome (`past_spend`, `visits`). Adjust for it, or the comparison is biased.
- A **mediator** lies on the path from treatment to outcome: membership → more emails opened → more spend. Adjusting for it removes part of the effect you want. Anything measured *after* the treatment is suspect.
- A **collider** is caused by two variables. Adjusting for it *creates* a spurious link between them. If you analysed only customers who left a review, and both big spenders and unhappy customers are more likely to review, spend and unhappiness become linked within that group even if they're unrelated overall.

The diagram is an assumption, not a result. Its value is that it's explicit: a colleague can disagree with an arrow, and you can test some of its implications. Libraries such as DoWhy take a diagram and tell you which variables to adjust for.

## The gold standard: randomise

If the shop had **randomly** chosen which customers to invite, membership couldn't depend on past spend, and the simple difference would be unbiased. That's why randomised experiments are the gold standard, and why the first question for any causal claim should be "could we have run, or can we still run, an experiment?" [Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests) covers how. The carrier change could have been tested too: send a random half of each depot's parcels with Parcelway for a month.

Everything below is for when you can't: the decision was made already, randomising is unethical or illegal, or the treatment applies to everyone at once. These methods all rest on assumptions that can't be fully checked, so they're weaker evidence, and honest reporting says so.

## Regression adjustment

If you've measured every confounder, compare like with like: estimate the outcome as a function of treatment *and* confounders, and read off the treatment's coefficient. A safer version that doesn't assume the effect is the same for everyone fits a model per group and averages the predicted difference over the population (the **g-formula**):

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

rng = np.random.default_rng(7)
n = 6000
past_spend = rng.gamma(2.0, 15.0, n)
visits = rng.poisson(1 + past_spend / 12)
member = rng.random(n) < 1 / (1 + np.exp(-(-2.2 + 0.035 * past_spend + 0.1 * visits)))
spend = 0.9 * past_spend + 1.5 * visits + 4.0 * member + rng.normal(0, 8, n)
X = pd.DataFrame({"past_spend": past_spend, "visits": visits})

one_model = LinearRegression().fit(X.assign(member=member.astype(int)), spend)
print(f"coefficient on membership: £{one_model.coef_[-1]:.2f}")

treated = LinearRegression().fit(X[member], spend[member])
control = LinearRegression().fit(X[~member], spend[~member])
ate = np.mean(treated.predict(X) - control.predict(X))
att = np.mean(treated.predict(X[member]) - control.predict(X[member]))
print(f"g-formula: ATE £{ate:.2f}, ATT £{att:.2f}")

# A bad control: emails opened after joining is a mediator (members get more emails)
emails = rng.poisson(2 + 6 * member)
spend_m = spend + 0.5 * emails - 0.5 * (2 + 6 * member)          # the effect now flows partly through emails
with_emails = LinearRegression().fit(X.assign(member=member.astype(int), emails=emails), spend_m)
without = LinearRegression().fit(X.assign(member=member.astype(int)), spend_m)
print(f"\nadjusting for confounders only: £{without.coef_[-1]:.2f}; adding the mediator: £{with_emails.coef_[-2]:.2f}")
```

Adjustment recovers the true £4 (within sampling noise). Adding the emails mediator shrinks the estimate to about £1: it answers "what does membership do *other than* through emails?", which isn't the question. And regression only adjusts for what you measured and modelled. If a confounder is missing, or the model's shape is wrong, the estimate is wrong with no warning.

## Propensity scores and weighting

The **propensity score** $e(x) = P(\text{treated} \mid x)$ is the probability that a unit with features $x$ is treated. If you've measured the confounders, units with the same propensity are comparable whatever their individual features, which turns many confounders into one number. Three ways to use it:

- **Matching**: pair each treated unit with an untreated one of similar propensity and compare the pairs.
- **Stratification**: compare within bands of propensity, then average.
- **Inverse probability weighting** (IPW): weight treated units by $1/e(x)$ and untreated by $1/(1 - e(x))$. Members who were unlikely to join count for more, because they stand in for the many similar people who didn't; non-members who were likely to join count for more on the other side. The weighted groups look like the whole population.

Before trusting any of them, check two things. **Overlap**: every kind of customer must have some chance of being in both groups. If the biggest spenders all joined, no data says what they'd have done without the scheme, and weights explode. **Balance**: after weighting, the confounders should have similar means in both groups. The usual measure is the **standardised mean difference**, the difference in means divided by the pooled standard deviation; below 0.1 is the conventional target.

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

rng = np.random.default_rng(7)
n = 6000
past_spend = rng.gamma(2.0, 15.0, n)
visits = rng.poisson(1 + past_spend / 12)
member = rng.random(n) < 1 / (1 + np.exp(-(-2.2 + 0.035 * past_spend + 0.1 * visits)))
spend = 0.9 * past_spend + 1.5 * visits + 4.0 * member + rng.normal(0, 8, n)
X = pd.DataFrame({"past_spend": past_spend, "visits": visits})
t = member.astype(int)

e = LogisticRegression(max_iter=1000).fit(X, t).predict_proba(X)[:, 1]
print(f"propensity: members {np.percentile(e[t == 1], [1, 50, 99]).round(2)}, non-members {np.percentile(e[t == 0], [1, 50, 99]).round(2)} (1st, 50th, 99th percentiles)")

def smd(x, t, w):
    m1, m0 = np.average(x[t == 1], weights=w[t == 1]), np.average(x[t == 0], weights=w[t == 0])
    v1, v0 = np.average((x[t == 1] - m1) ** 2, weights=w[t == 1]), np.average((x[t == 0] - m0) ** 2, weights=w[t == 0])
    return (m1 - m0) / np.sqrt((v1 + v0) / 2)

w = np.where(t == 1, 1 / e, 1 / (1 - e))
for col in X:
    print(f"{col:>10}: standardised difference {smd(X[col].to_numpy(), t, np.ones(n)):+.2f} before weighting, {smd(X[col].to_numpy(), t, w):+.2f} after")

ate = np.sum(w * t * spend) / np.sum(w * t) - np.sum(w * (1 - t) * spend) / np.sum(w * (1 - t))
w_att = np.where(t == 1, 1.0, e / (1 - e))                       # reweight non-members to look like members
att = spend[t == 1].mean() - np.average(spend[t == 0], weights=w_att[t == 0])
print(f"IPW: ATE £{ate:.2f}, ATT £{att:.2f}; largest weight {w.max():.0f}")
```

Before weighting, members' past spend is almost a full standard deviation higher; after it, the difference is gone, and the ATE estimate is close to the true £4. The ATT estimate is further off (about £5), and that's the price of thin overlap at the top: the most likely members have propensities near 1, so the few non-members who look like them carry large weights, and the estimate leans heavily on a handful of people. In real work you'd look at the distribution of weights, and consider trimming units with extreme propensities (which changes the population you're estimating for, so say so).

Matching and weighting are not magic. They balance the **measured** confounders only. Their advantage over regression is transparency: you can show the balance table and the overlap, and a reader can see whether the comparison is fair.

## Worked case: did Parcelway make deliveries late?

Back to the shop's real data, `data/deliveries.csv` (synthetic, from Phase 3). A delivery is late if it arrived after the promised time or failed. There are two questions, and it pays to keep them apart:

1. **The carrier effect**: for a given parcel, how much more likely is it to be late with Parcelway than with Swiftpost?
2. **The policy effect**: how much did moving volume at Dartford and Coventry in September 2024 raise those depots' late rate?

### The carrier effect, adjusted

Each depot uses its own mix of carriers, and depots differ in distance and in how badly peak season hits them, so depot and time are confounders. Express and standard services have different promises. After the September switch the mix changed at two depots, so the period matters too.

```python
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d["late"] = ((d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])).astype(int)
d = d[d["carrier"].isin(["Parcelway", "Swiftpost"])].copy()
d["parcelway"] = (d["carrier"] == "Parcelway").astype(int)
d["month"] = d["dispatched_at"].dt.to_period("M").astype(str)

print("share sent with Parcelway, by depot:")
print(d.groupby("depot")["parcelway"].mean().round(2).to_string())
d = d[d["depot"] != "Glasgow"]                                 # no Parcelway at all: no overlap

rates = d.groupby("parcelway")["late"].mean()
print(f"\nnaive: Parcelway {rates[1]:.1%} late, Swiftpost {rates[0]:.1%}, difference {rates[1] - rates[0]:+.1%}")

# Stratify: compare carriers within each depot, month and service, then average over Parcelway's parcels (an ATT)
cells = d.groupby(["depot", "month", "service", "parcelway"])["late"].agg(["mean", "size"]).unstack("parcelway").dropna()
diff = cells[("mean", 1)] - cells[("mean", 0)]
print(f"within depot, month and service: {np.average(diff, weights=cells[('size', 1)]):+.1%} ({len(cells)} cells)")

# A bad control: delivery attempts happen after the carrier is chosen, and failed attempts are part of the effect
cells_bad = d.groupby(["depot", "month", "service", "attempts", "parcelway"])["late"].agg(["mean", "size"]).unstack("parcelway").dropna()
diff_bad = cells_bad[("mean", 1)] - cells_bad[("mean", 0)]
print(f"also within number of attempts (wrong): {np.average(diff_bad, weights=cells_bad[('size', 1)]):+.1%}")

# Inverse probability weighting with a propensity model
X = pd.get_dummies(d[["depot", "service", "month"]], dtype=int)
e = LogisticRegression(max_iter=3000).fit(X, d["parcelway"]).predict_proba(X)[:, 1]
t, y = d["parcelway"].to_numpy(), d["late"].to_numpy()
w = np.where(t == 1, 1 / e, 1 / (1 - e))
ate = np.average(y[t == 1], weights=w[t == 1]) - np.average(y[t == 0], weights=w[t == 0])
print(f"IPW: {ate:+.1%}; propensities from {e.min():.2f} to {e.max():.2f}")
```

Glasgow has no Parcelway parcels, so it's dropped: no data can say what Parcelway would do there. Elsewhere, the naive gap, the stratified estimate and IPW all agree on about **+19 points**. They agree because, within a depot and month, which carrier took a parcel was close to random: the shop split volume by fixed shares. That's the best case for observational data, and it's worth recognising: when assignment is driven by a rule you know, adjusting for the rule's inputs is enough. Adding attempts as a control shrinks the estimate a little (to about 18 points), because extra delivery attempts are one of the ways Parcelway makes parcels late. Here that path is small; in other problems a mediator can carry most of the effect.

### The policy effect: difference-in-differences

The policy question compares depots, not parcels. Dartford and Coventry were **treated** in September 2024; the other four depots weren't. A before-and-after comparison at Dartford alone would mix the switch with everything else that changed (a bad January storm, more orders, a different peak). **Difference-in-differences** subtracts the change at the untreated depots, which estimates what would have happened anyway. To compare like seasons with like, it uses September to June before (2023-24) and after (2024-25):

```python
import numpy as np
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d["late"] = ((d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])).astype(int)
d["treated"] = d["depot"].isin(["Dartford", "Coventry"])

def did(data, before, after):
    """Difference-in-differences of the late rate between two date ranges."""
    b = data[data["dispatched_at"].between(*before)]
    a = data[data["dispatched_at"].between(*after)]
    change = lambda g: a.loc[a["treated"] == g, "late"].mean() - b.loc[b["treated"] == g, "late"].mean()
    return change(True) - change(False)

before, after = ("2023-09-01", "2024-06-30 23:59"), ("2024-09-01", "2025-06-30 23:59")
estimate = did(d, before, after)

# Uncertainty: resample whole weeks, since parcels in the same week share weather, staffing and peak
d["week"] = d["dispatched_at"].dt.to_period("W")
weeks = d["week"].unique()
by_week = {w: g for w, g in d.groupby("week")}
rng = np.random.default_rng(0)
boot = [did(pd.concat([by_week[w] for w in rng.choice(weeks, len(weeks))]), before, after) for _ in range(300)]
low, high = np.percentile(boot, [2.5, 97.5])
print(f"difference-in-differences: {estimate:+.1%} (95% interval {low:+.1%} to {high:+.1%})")

# Checks a reviewer will ask for
placebo = did(d, ("2023-01-01", "2023-06-30 23:59"), ("2024-01-01", "2024-06-30 23:59"))
print(f"placebo (same comparison a year before the switch): {placebo:+.1%}")
pre = d[d["dispatched_at"] < "2024-09-01"]
gap = pre.groupby([pre["dispatched_at"].dt.to_period("Q"), "treated"])["late"].mean().unstack()
print("treated minus untreated late rate, by quarter before the switch:")
print((gap[True] - gap[False]).round(3).to_string())
```

The switch raised the two depots' late rate by about 5 points. That fits the carrier effect: the switch moved about a quarter of those depots' parcels from Swiftpost to Parcelway, and a quarter of 19 points is about 5. The interval is wide, though, and the checks show why:

- The **placebo** applies the same comparison to a year when nothing changed, and finds about −1.4 points: the size of the noise you'd see with no effect at all.
- **Parallel trends**, the assumption that the treated depots would have moved like the others without the switch, can't be tested after the switch, but the gap before it should be stable. Here it wanders between about −4 and +1 points from quarter to quarter: roughly stable, but noisy.

A careful write-up reports "about 5 points, plausibly 1 to 9", shows both checks, and multiplies by the parcel volume and the cost of a late delivery (refunds, complaints, lost repeat custom) to set against the carrier's saving. Two refinements a reviewer might suggest: a regression with depot and month **fixed effects**, which handles more depots and periods at once, and an **event-study plot** of the gap month by month either side of the switch.

## Regression discontinuity

Sometimes treatment is decided by a cut-off on a score: a loyalty tier at 1,000 points, a free-delivery threshold, a credit score cut-off, a school's catchment boundary. Units just above and just below the cut-off are nearly identical except for the treatment, so comparing them estimates its effect **at the cut-off**. That's **regression discontinuity** (RD): fit a line on each side, close to the threshold, and measure the jump.

```python
import numpy as np
from sklearn.linear_model import LinearRegression

rng = np.random.default_rng(3)
points = rng.uniform(400, 1600, 8000)                    # last year's loyalty points
gold = points >= 1000                                    # gold status from 1,000 points
spend = 20 + 0.03 * points + 6.0 * gold + rng.normal(0, 10, 8000)    # true jump: £6 a month

for bandwidth in [100, 200, 400]:
    near = np.abs(points - 1000) <= bandwidth
    x = (points - 1000)[near].reshape(-1, 1)
    above = LinearRegression().fit(x[gold[near]], spend[near][gold[near]])
    below = LinearRegression().fit(x[~gold[near]], spend[near][~gold[near]])
    jump = above.predict([[0]])[0] - below.predict([[0]])[0]
    print(f"bandwidth ±{bandwidth} points: estimated effect £{jump:.2f} ({near.sum()} customers)")
```

All three land near the true £6. A narrow bandwidth is more credible but noisier; a wide one leans on the straight lines being right. The method fails if units can **manipulate** their score to cross the threshold: if customers time a purchase to reach 1,000 points, those just above aren't like those just below. Check for bunching just above the cut-off. And remember the effect is local: the effect on a customer with 1,000 points says little about one with 400.

## Uplift modelling: whom to target

The loyalty question was "what's the average effect?" A marketing team usually wants something sharper: "*whom* should we send a voucher to?" The answer isn't the customers most likely to buy. Many of them would have bought anyway (sure things), and a voucher just gives them a discount. Others won't buy whatever you do (lost causes). The ones worth a voucher are those it **changes** (persuadables). **Uplift modelling** predicts the effect for each customer, the **conditional average treatment effect** (CATE), instead of the outcome.

It needs data where treatment varies independently of the customers' features, ideally a randomised campaign. The simplest method, the **T-learner**, fits one model on treated customers and one on controls, and predicts uplift as the difference. Here the shop randomly sent a 15% voucher to half of 20,000 customers:

```python
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

rng = np.random.default_rng(11)
n = 20000
days_since = rng.integers(1, 365, n)                     # days since last order
orders_12m = rng.poisson(3, n)
voucher = rng.random(n) < 0.5                            # randomised
base = 1 / (1 + np.exp(-(-0.5 + 0.35 * orders_12m - 0.008 * days_since)))
lift = 0.12 * np.exp(-((days_since - 150) / 70) ** 2)    # persuadable: lapsing, not lost
buy = rng.random(n) < np.clip(base + voucher * lift, 0, 1)
df = pd.DataFrame({"days_since": days_since, "orders_12m": orders_12m, "voucher": voucher, "buy": buy})
features = ["days_since", "orders_12m"]

train = df.sample(frac=0.5, random_state=0)
test = df.drop(train.index)
model_t = HistGradientBoostingClassifier(max_iter=150, random_state=0).fit(train.loc[train["voucher"], features], train.loc[train["voucher"], "buy"])
model_c = HistGradientBoostingClassifier(max_iter=150, random_state=0).fit(train.loc[~train["voucher"], features], train.loc[~train["voucher"], "buy"])
test = test.assign(p_buy=model_c.predict_proba(test[features])[:, 1],
                   uplift=model_t.predict_proba(test[features])[:, 1] - model_c.predict_proba(test[features])[:, 1])

def observed_uplift(group):
    return group.loc[group["voucher"], "buy"].mean() - group.loc[~group["voucher"], "buy"].mean()

for score in ["p_buy", "uplift"]:
    top = test[test[score] >= test[score].quantile(0.8)]
    print(f"target the top 20% by {score:>6}: voucher raises purchases by {observed_uplift(top):+.1%} in that group")
print(f"everyone: {observed_uplift(test):+.1%}")
test["decile"] = pd.qcut(test["uplift"].rank(method="first"), 10, labels=False)
print("observed uplift by predicted-uplift decile (9 = highest):")
print(test.groupby("decile")[["voucher", "buy"]].apply(observed_uplift).round(3).to_string())
```

Targeting the customers most likely to buy wastes the budget: the voucher barely changes what they do. Targeting by predicted uplift finds the group where it works. Because the campaign was randomised, the **observed** uplift in each decile is an unbiased check of the model, the uplift equivalent of a test set. Expect noise: each decile's estimate rests on a few hundred customers per arm. Uplift models need far more data than outcome models, because they estimate a difference between two noisy rates.

## What a sceptical reviewer will ask

Causal claims from observational data deserve suspicion, including your own. Before you present one, answer these:

1. **Could this have been an experiment?** If yes, why wasn't it, and can one be run now?
2. **What's the diagram?** Which confounders did you adjust for, and which did you deliberately *not* adjust for (mediators, colliders, anything measured after the treatment)?
3. **Is there overlap?** Show the propensity distributions. Which units were dropped, and does that change the question?
4. **Is there balance?** Show standardised differences before and after adjustment.
5. **What about unmeasured confounding?** Name the most plausible missing confounder and say how strong it would need to be to explain the effect away. (The E-value formalises this.)
6. **Do placebo tests pass?** A fake treatment date, an outcome the treatment can't affect, or a group that wasn't treated should all show no effect.
7. **Is the estimate robust?** Does it survive other reasonable specifications, bandwidths and time windows?
8. **What's the uncertainty**, computed in a way that respects how the data is clustered (by week, depot, customer)?

And be ready to **refuse**. If there's no overlap, no credible comparison group, or a plausible confounder you can't measure, the honest answer is "this data can't tell us; here's the experiment that would."

## Common mistakes

- **Reading a predictive model's coefficients or feature importances as effects.** A model built to predict can use any correlate. Explanations of a model (see [Explaining models](/learn/machine-learning/explaining-models)) describe the model, not the world.
- **Adjusting for everything available.** Controls measured after the treatment can remove the effect or create bias.
- **Ignoring overlap**, and extrapolating to units that were never (or always) treated.
- **Treating p < 0.05 on observational data as proof.** Bias doesn't shrink with sample size; a large biased study gives a precise wrong answer.
- **Forgetting which effect you estimated.** ATE, ATT, and an RD's local effect at the cut-off answer different questions.
- **Before-and-after comparisons with no control group**, which attribute everything that changed to the treatment.

## How it's done at work

Product and marketing teams run randomised tests wherever they can and use these methods for everything else: pricing changes, policy rollouts, operational changes, and evaluating campaigns that weren't randomised. Economists and epidemiologists have used them for decades, and their standards (pre-registered analyses, placebo tests, sensitivity analysis) are a good model. Python libraries:

- **DoWhy** (PyWhy) for stating a causal graph, choosing an identification strategy, estimating, and running refutation tests.
- **EconML** (PyWhy) and **CausalML** (from Uber) for heterogeneous effects and uplift: meta-learners (S, T, X, DR), causal forests and double machine learning.
- **statsmodels** or **linearmodels** for regressions with fixed effects and clustered standard errors.

None of these run in the browser. A typical DoWhy workflow looks like this, with the graph written out explicitly:

```python static
import dowhy

model = dowhy.CausalModel(
    data=df,
    treatment="member",
    outcome="spend",
    graph="digraph { past_spend -> member; past_spend -> spend; visits -> member; visits -> spend; "
          "past_spend -> visits; member -> spend; }",
)
estimand = model.identify_effect()
estimate = model.estimate_effect(estimand, method_name="backdoor.propensity_score_weighting")
refutation = model.refute_estimate(estimand, estimate, method_name="placebo_treatment_refuter")
```

## Practice

:::exercise causal-ipw Inverse probability weighting
Write `ipw_ate(y, t, e)` for outcomes `y`, a 0/1 treatment indicator `t` and propensity scores `e` (all arrays of the same length). Return the weighted difference in means: the average of `y` among treated units weighted by `1 / e`, minus the average among untreated units weighted by `1 / (1 - e)` (normalise each by the sum of its own weights). Raise `ValueError` if any propensity is not strictly between 0 and 1, since those units have no overlap.

@@starter
import numpy as np

def ipw_ate(y, t, e):
    y, t = np.asarray(y, dtype=float), np.asarray(t)
    return float(y[t == 1].mean() - y[t == 0].mean())

@@solution
import numpy as np

def ipw_ate(y, t, e):
    y, t, e = np.asarray(y, dtype=float), np.asarray(t), np.asarray(e, dtype=float)
    if np.any((e <= 0) | (e >= 1)):
        raise ValueError("propensity scores must be strictly between 0 and 1")
    treated, control = t == 1, t == 0
    return float(np.average(y[treated], weights=1 / e[treated]) - np.average(y[control], weights=1 / (1 - e[control])))

@@tests
import math
import numpy as np
import pytest

def test_hand_example():
    """Small example worked by hand"""
    y = [10, 20, 5, 15]
    t = [1, 1, 0, 0]
    e = [0.5, 0.25, 0.5, 0.75]
    # treated: weights 2 and 4 -> (20 + 80) / 6 ; control: weights 2 and 4 -> (10 + 60) / 6
    assert math.isclose(ipw_ate(y, t, e), 100 / 6 - 70 / 6)

def test_recovers_effect():
    """Removes confounding when the propensity is right"""
    rng = np.random.default_rng(0)
    x = rng.normal(0, 1, 40000)
    e = 1 / (1 + np.exp(-1.5 * x))
    t = (rng.random(40000) < e).astype(int)
    y = 3 * x + 2 * t + rng.normal(0, 1, 40000)
    assert abs(ipw_ate(y, t, e) - 2) < 0.15
    assert ipw_ate(y, t, e) < y[t == 1].mean() - y[t == 0].mean() - 1

def test_no_overlap():
    """A propensity of 0 or 1 is an error"""
    with pytest.raises(ValueError):
        ipw_ate([1, 2], [1, 0], [1.0, 0.5])

@@hint
`np.average(values, weights=...)` normalises by the sum of the weights for you.
:::

:::exercise causal-did Difference-in-differences
Write `diff_in_diff(df)`. `df` has a numeric `outcome` column and boolean columns `treated` and `after`. Return the difference-in-differences estimate: (treated after − treated before) − (untreated after − untreated before), using the mean outcome in each of the four groups. Raise `ValueError` if any of the four groups is empty.

@@starter
import pandas as pd

def diff_in_diff(df):
    treated = df[df["treated"]]
    return treated.loc[treated["after"], "outcome"].mean() - treated.loc[~treated["after"], "outcome"].mean()

@@solution
import pandas as pd

def diff_in_diff(df):
    means = df.groupby(["treated", "after"])["outcome"].mean()
    needed = [(True, True), (True, False), (False, True), (False, False)]
    if any(key not in means.index for key in needed):
        raise ValueError("need data for treated and untreated units, before and after")
    return float((means[(True, True)] - means[(True, False)]) - (means[(False, True)] - means[(False, False)]))

@@tests
import math
import pandas as pd
import pytest

def test_hand_example():
    """Removes the change that happened everywhere"""
    df = pd.DataFrame({
        "treated": [True, True, True, True, False, False, False, False],
        "after":   [False, False, True, True, False, False, True, True],
        "outcome": [0.10, 0.12, 0.20, 0.22, 0.15, 0.15, 0.18, 0.18],
    })
    # treated: 0.11 -> 0.21 (+0.10); untreated: 0.15 -> 0.18 (+0.03)
    assert math.isclose(diff_in_diff(df), 0.07)

def test_no_effect_when_parallel():
    """Parallel changes give zero"""
    df = pd.DataFrame({"treated": [True, True, False, False], "after": [False, True, False, True],
                       "outcome": [5.0, 8.0, 1.0, 4.0]})
    assert math.isclose(diff_in_diff(df), 0.0, abs_tol=1e-12)

def test_missing_group():
    """All four groups are needed"""
    df = pd.DataFrame({"treated": [True, True, False], "after": [False, True, False], "outcome": [1.0, 2.0, 3.0]})
    with pytest.raises(ValueError):
        diff_in_diff(df)
:::

:::exercise causal-controls Which variables to adjust for?
A delivery company wants the effect of **switching a route to electric vans** (`electric`) on **late deliveries** (`late`). Routes were chosen for electric vans by managers. Set `adjust` to a **sorted list** of the variables you should adjust for, from this list:

| Variable | What it is |
| --- | --- |
| `route_length_km` | measured before the switch; managers chose short routes for electric vans, and long routes are later |
| `urban` | whether the route is in a city; managers preferred urban routes, and city traffic makes deliveries late |
| `charging_stops` | stops to recharge during the day, which only electric vans make, and which delay deliveries |
| `complaints` | customer complaints, caused by late deliveries and (separately) by rude drivers |
| `depot_manager` | which manager made the decision; some managers also run tighter schedules, which affects lateness |
| `van_colour` | electric vans are green, the rest white |

@@starter
adjust = []

@@solution
adjust = sorted(["depot_manager", "route_length_km", "urban"])

@@tests
def test_adjust():
    """Confounders in; mediators, colliders and irrelevant variables out"""
    assert sorted(adjust) == ["depot_manager", "route_length_km", "urban"], sorted(adjust)

def test_no_post_treatment():
    """Charging stops are a mediator: part of how electric vans affect lateness"""
    assert "charging_stops" not in adjust

def test_no_collider():
    """Complaints are caused by lateness, so adjusting for them biases the estimate"""
    assert "complaints" not in adjust

@@hint
Adjust for anything measured before the decision that affects both the choice of route and lateness. Leave out what the treatment causes, and what the outcome causes.
:::

:::exercise causal-uplift Targeting by uplift
A charity ran a **randomised** test of a reminder letter on lapsed donors. Write `uplift_by_group(df, group, k)`. `df` has columns `treated` (bool), `donated` (bool) and the column named by `group`. For each group, compute the observed uplift: the donation rate among treated donors minus the rate among untreated ones. Return the `k` group labels with the largest uplift, largest first, as a list. Skip groups with no treated or no untreated donors.

@@starter
import pandas as pd

def uplift_by_group(df, group, k):
    rates = df[df["treated"]].groupby(group)["donated"].mean()
    return rates.sort_values(ascending=False).index[:k].tolist()

@@solution
import pandas as pd

def uplift_by_group(df, group, k):
    rates = df.groupby([group, "treated"])["donated"].mean().unstack("treated")
    rates = rates.dropna(subset=[True, False]) if {True, False} <= set(rates.columns) else rates.iloc[0:0]
    uplift = rates[True] - rates[False]
    return uplift.sort_values(ascending=False, kind="stable").index[:k].tolist()

@@tests
import pandas as pd

def frame():
    rows = []
    # group "regular": donates a lot either way (sure things)
    rows += [("regular", True, d) for d in [1] * 9 + [0]] + [("regular", False, d) for d in [1] * 9 + [0]]
    # group "lapsing": the letter works
    rows += [("lapsing", True, d) for d in [1] * 5 + [0] * 5] + [("lapsing", False, d) for d in [1] * 1 + [0] * 9]
    # group "lost": nothing works
    rows += [("lost", True, d) for d in [0] * 10] + [("lost", False, d) for d in [0] * 10]
    # group "new": only treated donors, so no comparison
    rows += [("new", True, 1)] * 5
    return pd.DataFrame(rows, columns=["segment", "treated", "donated"]).astype({"donated": bool})

def test_ranking():
    """Ranks by the difference, not by the treated donation rate"""
    assert uplift_by_group(frame(), "segment", 1) == ["lapsing"]
    top = uplift_by_group(frame(), "segment", 3)
    assert top[0] == "lapsing" and set(top) == {"lapsing", "regular", "lost"}

def test_skips_groups_without_controls():
    """A group with no untreated donors can't be scored"""
    assert "new" not in uplift_by_group(frame(), "segment", 10)

@@hint
`df.groupby([group, "treated"])["donated"].mean().unstack("treated")` gives one column per arm; subtract and sort.
:::

:::quiz causal-quiz Quick check
? Customers who use the shop's app spend 40% more than those who don't. Can the shop conclude the app makes people spend more?
- [ ] Yes, the difference is large
- [x] No: keen customers are more likely both to install the app and to spend more, so the comparison is confounded
- [ ] Yes, if the difference is statistically significant
> Self-selection is the classic confounder. Randomise app promotions, or at least adjust for past behaviour.

? To estimate a training course's effect on sales staff's performance, which variable should you *not* adjust for?
- [ ] Sales in the year before the course
- [x] Number of customer meetings held after the course, which the course was designed to increase
- [ ] Years of experience
> It's a mediator: adjusting for it removes the part of the effect that works through more meetings.

? A propensity model gives several treated units a propensity of 0.999. What's the problem?
- [x] There are almost no comparable untreated units, so their weights explode and the effect for them isn't identified
- [ ] Nothing: high propensities mean the model is accurate
- [ ] The treatment effect must be large
> Check overlap. Trim, restrict the population (and say so), or accept that the data can't answer the question for those units.

? A difference-in-differences analysis finds a 5-point effect. A placebo test on a year with no change finds a 4-point "effect". What should you conclude?
- [x] The design can't separate an effect of this size from noise or diverging trends; the 5-point estimate isn't convincing
- [ ] The true effect is 1 point
- [ ] Placebo tests don't apply to difference-in-differences
> A placebo of similar size to the estimate means the assumptions or the noise can produce such results without any treatment.

? Which customers should a voucher campaign target?
- [ ] Those most likely to buy
- [x] Those whose probability of buying increases most because of the voucher
- [ ] Those least likely to buy
> Sure things buy anyway and lost causes never will. Target predicted uplift, checked on a randomised holdout.
:::

## What's next

You've now estimated effects of decisions with and without experiments. [Experiment tracking, saving models and monitoring](/learn/applied-ml/experiments-and-monitoring) turns to keeping models trustworthy once they're live: reproducible results, saved models with their metadata, safe roll-outs and monitoring for drift.
