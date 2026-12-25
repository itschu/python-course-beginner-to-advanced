---
title: Designing an ML system
summary: Turn a question into a system - the decision it supports, the metric that matters, what's known at prediction time, baselines, batch versus online serving, monitoring and failure modes - and write it down in a design doc before writing code.
minutes: 45
kind: lesson
---

You can now build every part of a machine learning product. This final phase is about putting the parts together **deliberately**. Most ML projects that fail don't fail because of the model: they fail because they solved the wrong problem, used data that wouldn't exist at prediction time, or broke quietly in production. A few hours of design up front prevents that.

We'll use the system you've been building all course as the running example: **a service that predicts football matches and flags value bets**.

## 1. Start from the decision

A model is only useful if it changes a decision. Write down:

- **Who uses the output, and for what?** A bettor deciding which bets to place and how much to stake.
- **When is the decision made?** The evening before matchday, when odds are available.
- **What's a good outcome?** Profit over many bets, but that's very noisy (Phase 6), so also closing line value.
- **What does a mistake cost?** Overconfident probabilities lead to overbetting, which loses money fast.

Then choose metrics at two levels:

| Level | Metric | Why |
| --- | --- | --- |
| Business | ROI, closing line value, drawdown | What the user actually cares about |
| Model | Log loss, calibration, compared with the market | Sensitive, less noisy, available sooner |

Optimise the model metric, but check that improvements show up in the business metric before you celebrate.

## 2. Ask what is known at prediction time

Every feature must be computable **at the moment the prediction is made**, from data that existed then. This sounds obvious and is violated constantly: closing odds used for a prediction made the night before, a team's season average that includes later matches, a "last updated" table that's been overwritten since.

The defence is **point-in-time correctness**: store data with timestamps, and when building training rows, join each one to the latest data available *before* its prediction time. pandas does this with `merge_asof`:

```python
import pandas as pd

# Team rating snapshots, each with the time it was computed
ratings = pd.DataFrame({
    "team": ["Ashford City", "Ashford City", "Ashford City", "Bramley Rovers", "Bramley Rovers"],
    "as_of": pd.to_datetime(["2024-08-01", "2024-08-20", "2024-09-01", "2024-08-10", "2024-08-25"]),
    "rating": [1500, 1520, 1510, 1480, 1490],
})
fixtures = pd.DataFrame({
    "home": ["Ashford City", "Bramley Rovers", "Ashford City"],
    "kickoff": pd.to_datetime(["2024-08-20", "2024-08-26", "2024-09-15"]),
})

# Naive: the latest rating overall (leaks future information into early fixtures)
latest = ratings.sort_values("as_of").groupby("team")["rating"].last()
print("naive:\n", fixtures.assign(rating=fixtures["home"].map(latest)), "\n")

# Point-in-time: the latest rating strictly before each kickoff
correct = pd.merge_asof(
    fixtures.sort_values("kickoff"), ratings.sort_values("as_of"),
    left_on="kickoff", right_on="as_of", left_by="home", right_by="team",
    allow_exact_matches=False, direction="backward",
)
print("point-in-time:\n", correct[["home", "kickoff", "as_of", "rating"]])
```

The naive join gives Ashford City's August fixture a rating computed in September. A model trained like that looks better in testing than it can ever be live. `allow_exact_matches=False` also excludes a snapshot taken at the same moment as the kickoff, which in practice usually includes the match itself.

## 3. Baselines and a target to beat

Before any model, compute what you'd get without one: base rates, a simple rule, and the best available outside forecast (here, the market). Phase 6 showed the market is very hard to beat; knowing that up front sets realistic expectations and stops you from mistaking a bug for a breakthrough.

## 4. Batch or online predictions?

| | Batch | Online (real time) |
| --- | --- | --- |
| How | A scheduled job predicts everything at once and stores the results | An API computes each prediction on request |
| When it fits | Inputs are known in advance (fixtures are published days ahead) | Inputs arrive at request time (live odds, user input) |
| Pros | Simple, cheap, easy to check before anyone sees it | Always uses the latest data |
| Cons | Predictions can go stale | Must be fast and always available |

Many real systems mix the two: precompute what you can, compute the rest on request. The match service could run a nightly batch job for the weekend's fixtures and offer an API (Phase 8) for ad-hoc requests.

## 5. Budgets: latency and cost

An online prediction usually sits inside something else that has a deadline: a card payment, a checkout page, a search. The design has to say how much of that deadline the model may use, and what happens when it's late. Work it out as a **latency budget**: list every step of the request, give each a share, and check the total at the percentile you care about (usually p99, as [Observability](/learn/backend/observability) explained).

Here is a fraud check inside a card payment: a network hop to the scoring service, a lookup of the card's recent activity, and a gradient-boosted model. The distributions are illustrative, but their shapes are typical: most steps are quick and steady, and the feature lookup occasionally misses its cache and goes to the database.

```python
import numpy as np

rng = np.random.default_rng(0)
n = 200_000
network = rng.lognormal(np.log(4), 0.3, n)                   # milliseconds, there and back
features = rng.lognormal(np.log(6), 0.5, n)                  # the card's recent activity, from a cache
slow = rng.random(n) < 0.005
features[slow] += rng.uniform(40, 120, slow.sum())           # 0.5% of lookups miss the cache
model = rng.lognormal(np.log(3), 0.2, n)
total = network + features + model
for name, x in [("network", network), ("features", features), ("model", model), ("total", total)]:
    print(f"{name:>9}: p50 {np.percentile(x, 50):5.1f} ms, p99 {np.percentile(x, 99):5.1f} ms")
print(f"sum of the p99s: {sum(np.percentile(x, 99) for x in [network, features, model]):.1f} ms")
print(f"share of payments over a 50 ms budget: {np.mean(total > 50):.2%}")

# Now look up eight feature groups in parallel and wait for the slowest
fan_out = network + rng.lognormal(np.log(6), 0.5, (8, n)).max(axis=0) + model
print(f"eight lookups in parallel: p50 {np.percentile(fan_out, 50):.1f} ms, p99 {np.percentile(fan_out, 99):.1f} ms")
```

Three things to take from it:

- **Percentiles don't add.** The p99 of the total (about 29 ms) is less than the sum of the steps' p99s (about 34 ms), because the slow tails rarely coincide. Budget with the total's percentile, measured or simulated, not with arithmetic on percentiles.
- **Rare slow steps set the tail.** The cache misses are 0.5% of lookups, and they're exactly the payments that blow a 50 ms budget. Decide in advance what happens then: score without the missing features, use a simpler fallback model, or let the payment through and review it later. "Wait" is rarely acceptable.
- **Fan-out makes the median slower.** Waiting for the slowest of eight parallel calls moves the typical request from about 13 ms to about 19 ms. If each call is slow 1% of the time, the chance that at least one of eight is slow is $1 - 0.99^8 \approx 8\%$. Fewer, bigger calls are usually faster than many small ones.

**Cost** belongs in the design for the same reason: it decides between options that are equally accurate. Estimate it per prediction and per month, before building. An always-on online service is paid for whether or not anyone calls it; a nightly batch costs a few minutes of compute; an LLM call is priced per token, so its cost grows with every word of context you send. [Shipping models safely](/learn/capstone/shipping-models-safely) works through the arithmetic. Then compare it with what the decision is worth: a fraud model that stops £500 of fraud a day can afford far more than a model that saves a support agent ten seconds a ticket.

## 6. Components built on language models

Many systems now include an LLM somewhere: extracting fields from a document, routing a message, drafting a reply, answering from a knowledge base. Phase 9 showed how to build and evaluate one; in a design, an LLM component needs the same answers as any model, plus a few of its own:

| Question | Why it matters for an LLM |
| --- | --- |
| What exactly does it output, and who checks it? | Structured output validated with Pydantic, citations checked against what was retrieved ([LLM apps: structured output and tools](/learn/llm-engineering/llm-apps-structured-output-and-tools)) |
| What may it do? | Tools with permissions and limits; anything irreversible needs a person to approve it |
| How do we know a change helped? | An evaluation set and a release gate, as for any model ([Evaluating LLM systems](/learn/llm-engineering/evaluating-llm-systems)) |
| Latency and cost? | Time to first token and per-token prices; long contexts are slow and expensive ([Serving LLMs and models](/learn/llm-engineering/serving-llms-and-models)) |
| What if it's down, slow or wrong? | A fallback: a simpler model, a template, or a person |
| What data leaves the building? | A hosted model sees every prompt; personal data may need a self-hosted model or redaction |

A common pattern is a **cascade**: a cheap, fast model (a TF-IDF classifier, a rule) handles the cases it's confident about, and only the rest go to the LLM, or to a person. In the support track of the capstone, a classifier routes over 90% of tickets correctly on its own; sending only the uncertain ones to an LLM keeps most of the benefit for a fraction of the cost and latency.

## 7. Plan for failure

List what can go wrong, how you'd notice, and what happens then:

| Failure | How you'd notice | Response |
| --- | --- | --- |
| Data feed late or broken | Pipeline data-quality checks ([Data pipelines and data quality](/learn/capstone/data-pipelines)) | Don't publish predictions; alert |
| Team renamed or promoted | Unknown-team errors, missing features | Mapping table; cold-start rating for new teams |
| Model quietly worse | Rolling log loss vs the market (Phase 6) | Roll back to the previous model version |
| A bug in a new release | Tests and a shadow run against the old version | Deploy only when both agree |
| Distribution shift (new season) | PSI on key features | Retrain; widen uncertainty |

## 8. Write a design doc

Put it on one or two pages before writing code. It forces clarity, and it's what experienced engineers ask to see first.

```text
# Design: Value-bet finder

Problem       Flag bets with positive expected value for next weekend's matches.
Users         One bettor (me), via a web page and an API.
Decision      Which bets to place, at what stake, the evening before matchday.
Metrics       Model: walk-forward log loss vs market. Business: CLV, ROI, max drawdown.
Data          Results and odds (CSV, weekly). Fixtures (weekly). Timestamps on everything.
Features      Pre-match only: ratings as of 24h before kickoff, market probabilities.
Baselines     Base rates; the market's margin-free probabilities.
Model         Time-weighted Poisson goal model, blended with the market; refit weekly.
Evaluation    Walk-forward over two seasons; bootstrap CIs; no tuning on the test season.
Serving       Nightly batch job writes predictions; FastAPI serves them; models versioned.
Monitoring    Rolling log loss vs market, PSI on features, data checks; alerts by email.
Risks         Market sharper than expected; small samples; account limits.
Out of scope  In-play betting, other sports.
```

### Three more designs, in brief

The same headings work for any system. Here are the three business problems from [Capstone, business track: fraud, demand or support](/learn/capstone/capstone-business-track), compressed to the decisions that matter:

| | Card fraud | Grocery demand | Support routing |
| --- | --- | --- | --- |
| **Decision** | Decline, review or allow a payment; which payments analysts review | How much of each product each shop orders | Which team handles a ticket; whether a person triages it first |
| **Serving** | Online, inside the payment, with a tight latency budget and a fallback | Batch, nightly, for every shop and product | Online but not urgent: seconds are fine |
| **Labels** | Arrive weeks late (disputes); train on matured labels only | Sales, which understate demand on stockout days | Agents' corrections; some labels wrong |
| **Metric** | Fraud value caught at a review capacity; false declines | Cost of short and over stock; bias by product | Saved triage time minus the cost of misroutes |
| **Baseline** | Red-flag rules | Same day last week | Keyword rules |
| **Biggest risk** | Fraud patterns shift; delayed labels hide it | Holidays, promotions and new shops | Confident wrong routes; urgent tickets waiting |
| **Monitoring** | Alert rate and score drift daily; precision on matured weeks | Weekly bias; stockout rate | Auto-route rate, confidence drift, topic mix |

Notice how different the serving and label columns are. Those two rows decide most of the architecture, which is why the design starts from the decision and the data, not the model.

## Practice

:::exercise sys-asof Point-in-time features
Write `ratings_at_kickoff(fixtures, ratings)`. `fixtures` has columns `match_id`, `team` and `kickoff` (datetimes); `ratings` has `team`, `as_of` (datetimes) and `rating`. Return a copy of `fixtures` with a `rating` column holding each team's latest rating from **strictly before** its kickoff (`NaN` if there isn't one), in the original row order of `fixtures`.

@@starter
import pandas as pd

def ratings_at_kickoff(fixtures, ratings):
    latest = ratings.groupby("team")["rating"].last()
    return fixtures.assign(rating=fixtures["team"].map(latest))

@@solution
import pandas as pd

def ratings_at_kickoff(fixtures, ratings):
    merged = pd.merge_asof(
        fixtures.reset_index().sort_values("kickoff"),
        ratings.sort_values("as_of")[["team", "as_of", "rating"]],
        left_on="kickoff", right_on="as_of", by="team",
        allow_exact_matches=False, direction="backward",
    )
    merged = merged.set_index("index").sort_index()
    out = fixtures.copy()
    out["rating"] = merged["rating"]
    return out

@@tests
import numpy as np
import pandas as pd

ratings = pd.DataFrame({
    "team": ["A", "A", "A", "B", "B"],
    "as_of": pd.to_datetime(["2024-08-01", "2024-08-20", "2024-09-01", "2024-08-10", "2024-08-25"]),
    "rating": [1500, 1520, 1510, 1480, 1490],
})
fixtures = pd.DataFrame({
    "match_id": [10, 11, 12, 13, 14],
    "team": ["A", "B", "A", "B", "A"],
    "kickoff": pd.to_datetime(["2024-09-15", "2024-08-26", "2024-08-20", "2024-08-05", "2024-08-21"]),
})

def test_values_and_order():
    """Latest rating strictly before kickoff, original order kept"""
    out = ratings_at_kickoff(fixtures, ratings)
    assert out["match_id"].tolist() == [10, 11, 12, 13, 14]
    assert out["rating"].iloc[[0, 1, 2, 4]].tolist() == [1510, 1490, 1500, 1520]
    assert np.isnan(out["rating"].iloc[3])          # no B rating before 5 August

def test_does_not_modify_input():
    """Returns a copy"""
    before = fixtures.copy()
    ratings_at_kickoff(fixtures, ratings)
    assert fixtures.equals(before)
:::

:::exercise sys-baseline Know your baselines
Write `baselines(train_results, test_results, test_market_probs)`. `train_results` and `test_results` are lists of outcomes (`"H"`, `"D"` or `"A"`); `test_market_probs` is an array of shape `(n_test, 3)` with columns A, D, H. Return a dict with the test log loss (`sklearn.metrics.log_loss`, `labels=["A", "D", "H"]`) of two baselines: `"base_rates"` (predict the training frequencies of A, D and H for every test match) and `"market"`.

@@starter
import numpy as np
from sklearn.metrics import log_loss

def baselines(train_results, test_results, test_market_probs):
    return {}

@@solution
import numpy as np
from sklearn.metrics import log_loss

def baselines(train_results, test_results, test_market_probs):
    train = np.asarray(train_results)
    rates = np.array([(train == label).mean() for label in ["A", "D", "H"]])
    base = np.tile(rates, (len(test_results), 1))
    return {
        "base_rates": float(log_loss(test_results, base, labels=["A", "D", "H"])),
        "market": float(log_loss(test_results, test_market_probs, labels=["A", "D", "H"])),
    }

@@tests
import math
import numpy as np
import pandas as pd

def test_on_course_data():
    """Base rates from 2022-24, tested on 2024-25"""
    m = pd.read_csv("data/matches.csv")
    train, test = m[m["Season"] < "2024-25"], m[m["Season"] == "2024-25"]
    implied = 1 / test[["AvgA", "AvgD", "AvgH"]].to_numpy()
    out = baselines(train["FTR"].tolist(), test["FTR"].tolist(), implied / implied.sum(axis=1, keepdims=True))
    assert set(out) == {"base_rates", "market"}
    assert math.isclose(out["market"], 1.0394, abs_tol=1e-4)
    assert math.isclose(out["base_rates"], 1.0547, abs_tol=1e-4)
:::

:::exercise sys-fanout Tail latency when you fan out
A travel site's search page calls several pricing services in parallel and waits for all of them. Each call, independently, is "slow" (over its own p99) with probability `p_slow`.

Write `p_any_slow(n_calls, p_slow)`, the probability that at least one of `n_calls` calls is slow, as a float. Then write `max_calls(p_slow, budget)`, the largest number of parallel calls (at least 1) for which `p_any_slow` stays at or below `budget`; return 0 if even one call exceeds it.

@@starter
def p_any_slow(n_calls, p_slow):
    return n_calls * p_slow

def max_calls(p_slow, budget):
    return int(budget / p_slow)

@@solution
def p_any_slow(n_calls, p_slow):
    return 1 - (1 - p_slow) ** n_calls

def max_calls(p_slow, budget):
    n = 0
    while p_any_slow(n + 1, p_slow) <= budget:
        n += 1
        if n > 1_000_000:
            break
    return n

@@tests
import math

def test_formula():
    """1 - (1 - p)^n, not n x p"""
    assert math.isclose(p_any_slow(8, 0.01), 1 - 0.99 ** 8)
    assert math.isclose(p_any_slow(1, 0.01), 0.01)
    assert math.isclose(p_any_slow(200, 0.01), 1 - 0.99 ** 200)
    assert p_any_slow(200, 0.01) < 1

def test_max_calls():
    """How many parallel calls keep the page's slow-request rate within budget"""
    assert max_calls(0.01, 0.05) == 5            # 5 calls: 4.9%; 6 calls: 5.85%
    assert max_calls(0.001, 0.01) == 10
    assert max_calls(0.02, 0.01) == 0

@@hint
The chance that none of the calls is slow is `(1 - p_slow) ** n_calls`.
:::

:::exercise sys-cascade The cost of a cascade
A support system sends each ticket to a cheap classifier first. If the classifier's confidence is at least `threshold`, its answer is used; otherwise the ticket goes to an LLM. Write `cascade(confidence, threshold, classifier_pence, llm_pence)` returning a dict with `"llm_share"` (the share of tickets sent to the LLM, a float) and `"pence_per_1000"` (the cost of 1,000 tickets like these, rounded to the nearest whole penny, as an int). Every ticket pays for the classifier; only the uncertain ones also pay for the LLM.

@@starter
def cascade(confidence, threshold, classifier_pence, llm_pence):
    return {"llm_share": 1.0, "pence_per_1000": 1000 * llm_pence}

@@solution
def cascade(confidence, threshold, classifier_pence, llm_pence):
    to_llm = sum(c < threshold for c in confidence) / len(confidence)
    return {"llm_share": to_llm, "pence_per_1000": round(1000 * (classifier_pence + to_llm * llm_pence))}

@@tests
import math

CONF = [0.99, 0.97, 0.91, 0.88, 0.72, 0.65, 0.51, 0.95, 0.93, 0.40]

def test_share_and_cost():
    """Five of ten tickets are below 0.9, so half also pay for the LLM"""
    out = cascade(CONF, 0.9, classifier_pence=0.01, llm_pence=0.8)
    assert math.isclose(out["llm_share"], 0.5)
    assert out["pence_per_1000"] == 410
    assert math.isclose(cascade(CONF, 0.6, 0.01, 0.8)["llm_share"], 0.2)

def test_extremes():
    """Threshold 0 never calls the LLM; threshold above 1 always does"""
    assert cascade(CONF, 0.0, 0.01, 0.8) == {"llm_share": 0.0, "pence_per_1000": 10}
    assert cascade(CONF, 1.01, 0.01, 0.8)["pence_per_1000"] == 810

def test_int():
    """Whole pence"""
    assert type(cascade(CONF, 0.9, 0.013, 0.777)["pence_per_1000"]) is int
:::

:::quiz sys-quiz Quick check
? A payment fraud check must answer within 50 ms. Its three steps have p99 latencies of 8, 22 and 5 ms. What can you conclude?
- [x] The total's p99 is probably under 35 ms, but you must measure or simulate the total to know, and decide what happens to the payments that still run over
- [ ] The total's p99 is exactly 35 ms
- [ ] It will never exceed 50 ms
> Percentiles don't add, and a budget needs a plan for the requests that miss it.

? A design proposes a hosted LLM to classify every support ticket. A TF-IDF classifier already gets 91% right, and is confident on most tickets. What would you suggest?
- [x] A cascade: the classifier handles confident tickets, and only uncertain ones go to the LLM or a person, with both evaluated on the same test set
- [ ] Replace the classifier with the LLM: LLMs are always more accurate
- [ ] Never use an LLM for support
> Cost and latency are design inputs. Use the expensive component where it adds most.

? Why define a business metric as well as a model metric?
- [x] Model metrics are sensitive and quick, but only business metrics show whether the system helps its users
- [ ] Business metrics are easier to compute
- [ ] Model metrics can't be used for football
> Optimise log loss; confirm it moves ROI or CLV.

? A training row for a match on 20 August uses a team rating computed on 1 September. What's wrong?
- [x] It leaks future information, so offline results will be better than live ones
- [ ] Nothing, as long as the rating is accurate
- [ ] It makes training slower
> Join features point-in-time: the latest value from strictly before prediction time.

? Fixtures are published days in advance and odds the evening before. Which serving pattern fits best?
- [x] A scheduled batch job the evening before, with an API for ad-hoc requests
- [ ] Only real-time predictions, recomputed for every page view
- [ ] Predictions made by hand
> Precompute what you can; batch is simpler and easier to check.

? What's the main reason to write a design doc before coding?
- [x] It forces decisions about the problem, data, metrics and risks while changing them is still cheap
- [ ] Companies require paperwork
- [ ] It replaces testing
> Most ML failures are design failures, not modelling failures.
:::
