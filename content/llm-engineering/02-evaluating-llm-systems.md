---
title: Evaluating LLM systems
summary: How to tell whether an LLM feature works, and whether a change made it better. Golden sets with a frozen test split; exact, rubric and pairwise grading; LLM-as-judge and its biases; agreement with people measured by Cohen's kappa; a paired bootstrap to compare prompt versions; faithfulness to retrieved sources; release gates in CI; cost and latency percentiles; and feedback from real use.
minutes: 85
kind: lesson
---

The support team from [LLM apps: structured output and tools](/learn/llm-engineering/llm-apps-structured-output-and-tools) has a ticket-triage prompt in production. A colleague rewrites it, tries it on six tickets, and says it's much better. Should it ship?

Nobody can answer that by reading outputs. A language model's behaviour varies across inputs in ways no one predicts, a change that fixes one kind of ticket often breaks another, and six tickets can't distinguish a real improvement from luck. The only honest answer comes from **evaluation**: a fixed set of cases with known right answers, graders that score outputs consistently, and statistics that say how sure you can be. Without it, you don't know whether your system is correct, and neither does anyone else. That applies to every LLM system you build, including the ones in this phase.

The running case is ticket triage, measured against the labels in `tickets.csv`.

:::note The "model" in this lesson
The browser can't call a real model, so the cells evaluate a stand-in: `triage(text, version)` sorts tickets with keyword rules, one set per "prompt version". It's deterministic and it makes the same kinds of mistakes a model makes on this data: vague one-liners, messages that raise two topics, typos. Treat its predictions as recorded model outputs. Every line of evaluation code is what you'd run on real outputs, and the static cells show the real-model parts.
:::

## The golden set

A **golden set** (or evaluation set) is a collection of inputs with the outputs you consider correct, or with the criteria a correct output must meet. It's the most valuable thing in an LLM project, and it's built, not found:

- **Sample from real traffic**, not from your imagination. Real tickets have typos, two questions at once and "any update??". Invented ones are too tidy.
- **Stratify**, so rare but important cases are present. If 3% of tickets are about account security, a random 200 has about six of them: too few to say anything.
- **Add the hard cases deliberately**: vague messages, two topics, tickets your system got wrong in production, and inputs that should be refused or escalated.
- **Check the labels.** `tickets.csv` was labelled by busy support agents, and its documentation says about 4% of categories are wrong. Have a second person label a sample, discuss the disagreements, and write the decisions down as **labelling guidelines**. If people can't agree on a case, a model can't be graded on it.
- **Split it.** Tune prompts against a **dev** split; report on a **test** split you look at rarely. Tuning against the same cases you report on overfits, exactly as in Phase 5.
- **Freeze and version it.** Store the ids and labels in the repository, so every result says which version of the set it came from.

```python
import pandas as pd

tickets = pd.read_csv("data/tickets.csv")
golden = (tickets.groupby("category").sample(50, random_state=7)       # 50 per category
                 .sample(frac=1, random_state=7)                        # then shuffle
                 .reset_index(drop=True))
golden["split"] = ["dev" if i % 2 == 0 else "test" for i in range(len(golden))]

print(f"{len(golden)} tickets: {golden['split'].value_counts().to_dict()}")
print("per category in test:", golden[golden.split == "test"]["category"].value_counts().sort_index().to_dict())
print(f"urgent: {golden['urgent'].mean():.0%} of the set, {tickets['urgent'].mean():.0%} of all tickets")
print(f"with a second topic: {golden['second_category'].notna().mean():.0%}")
golden[["ticket_id", "category", "split"]].head(3)
```

Fifty per category over-represents the small categories compared with real traffic, which is what you want for measuring each one. When you report a single overall number, weight the categories back to their real shares, or say plainly that you didn't.

## Exact grading

When the output is a label, grade it **exactly**: right or wrong. Accuracy is the start, but per-category recall is where the decisions are, because one category's failure can hide inside a good average:

```python
import numpy as np
import pandas as pd

RULES = {   # one rule list per prompt version: (category, phrases), checked in order
    "v1": [
        ("refund_status", ["refund", "money back"]),
        ("damaged_or_faulty", ["broken", "damaged", "smashed", "cracked", "faulty", "stopped working"]),
        ("wrong_item", ["wrong", "instead of", "missing", "not what i ordered"]),
        ("change_or_cancel", ["cancel", "change my order", "swap", "add a"]),
        ("account_and_login", ["password", "log in", "login", "account"]),
        ("payment_problem", ["charged", "payment", "discount code", "paypal"]),
        ("where_is_my_order", ["where is", "delivery", "delivered", "tracking", "arrived", "parcel"]),
    ],
    "v2": [
        ("account_and_login", ["password", "log in", "login", "locked", "verification code", "sign in", "account",
                               "unsubscribe", "email address", "phone number"]),
        ("payment_problem", ["charged", "payment", "discount code", "code ", "paypal", "checkout", "card", "invoice"]),
        ("damaged_or_faulty", ["broken", "damaged", "smashed", "cracked", "chipped", "crushed", "faulty",
                               "stopped working", "flaking", "leak", "dent"]),
        ("wrong_item", ["instead of", "missing", "only got", "someone else", "not what i ordered", "but got",
                        "wrong item", "wrong colour", "wrong size"]),
        ("refund_status", ["refund", "money back", "returned it"]),
        ("change_or_cancel", ["cancel", "change my order", "swap", "change the", "express", "add a", "hold my order",
                              "wrong address", "update the address"]),
        ("where_is_my_order", ["where is", "delivery", "delivered", "tracking", "arrived", "parcel", "no sign", "chase",
                               "still waiting", "any update", "meant to come", "lost", "courier", "order 2"]),
    ],
}

def triage(text, version):
    """Stand-in for a model's answer under each prompt version."""
    low = text.lower()
    for category, phrases in RULES[version]:
        if any(p in low for p in phrases):
            return category
    return "product_question"

tickets = pd.read_csv("data/tickets.csv")
golden = tickets.groupby("category").sample(50, random_state=7).sample(frac=1, random_state=7).reset_index(drop=True)
golden["split"] = ["dev" if i % 2 == 0 else "test" for i in range(len(golden))]
test = golden[golden["split"] == "test"].copy()

for version in RULES:
    test[version] = test["text"].map(lambda t: triage(t, version))
    test[f"{version}_ok"] = test[version] == test["category"]

print("accuracy on the test split:", {v: round(float(test[f"{v}_ok"].mean()), 3) for v in RULES})
print(test.groupby("category")[["v1_ok", "v2_ok"]].mean().round(2).rename(columns={"v1_ok": "v1 recall", "v2_ok": "v2 recall"}))
```

Prompt v2 is about 12 points better on average and better on six of the eight categories, but look at `product_question` (0.83 down to 0.74) and `refund_status` (0.93 down to 0.89): v2's broader rules fire on "card" in "greeting cards" and "card game", and on "account" in "money left my account", and two-topic messages go to whichever rule comes first. And `payment_problem` is poor under both. With 19 to 31 tickets per category, each of those per-category numbers is itself uncertain by several points, so treat small moves with care. Whether that matters is a business question (a misrouted product question costs a minute; a misrouted damaged-item claim may cost a customer), which is why the release decision later in this lesson checks categories, not just the average.

Exact grading also covers fields: the extracted `order_id` is right or wrong, the urgent flag is right or wrong. For urgency, recall matters more than accuracy: missing an urgent ticket is the costly error.

## Is v2 really better? A paired bootstrap

The test split has 200 tickets, so each accuracy has sampling noise. To compare two versions, use the fact that both were run on **the same tickets**. Each ticket gives a pair of results, and only the tickets where they **differ** carry information about which is better. A **paired bootstrap** resamples tickets (with replacement, as in [Sampling and simulation](/learn/math-for-ml/sampling-and-simulation)), keeping each ticket's pair together, and recomputes the difference each time:

```python
import numpy as np
import pandas as pd

def triage_v1(text):
    low = text.lower()
    for category, phrases in [
        ("refund_status", ["refund", "money back"]),
        ("damaged_or_faulty", ["broken", "damaged", "smashed", "cracked", "faulty", "stopped working"]),
        ("wrong_item", ["wrong", "instead of", "missing", "not what i ordered"]),
        ("change_or_cancel", ["cancel", "change my order", "swap", "add a"]),
        ("account_and_login", ["password", "log in", "login", "account"]),
        ("payment_problem", ["charged", "payment", "discount code", "paypal"]),
        ("where_is_my_order", ["where is", "delivery", "delivered", "tracking", "arrived", "parcel"])]:
        if any(p in low for p in phrases):
            return category
    return "product_question"

TWEAKS = {   # two small edits someone proposes, each tried before v1's rules
    "'when will' means delivery": ["when will"],
    "more delivery phrases": ["no sign", "lost", "chase", "still waiting", "meant to come"],
}

def triage_tweaked(text, phrases):
    if any(p in text.lower() for p in phrases):
        return "where_is_my_order"
    return triage_v1(text)

def paired_bootstrap(a_ok, b_ok, n_boot=10_000, seed=0):
    """Difference in accuracy (b minus a) with a 95% interval, resampling items in pairs."""
    a_ok, b_ok = np.asarray(a_ok, float), np.asarray(b_ok, float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(a_ok), size=(n_boot, len(a_ok)))
    diffs = b_ok[idx].mean(axis=1) - a_ok[idx].mean(axis=1)
    return b_ok.mean() - a_ok.mean(), np.percentile(diffs, [2.5, 97.5]), (diffs <= 0).mean()

tickets = pd.read_csv("data/tickets.csv")
golden = tickets.groupby("category").sample(50, random_state=7).sample(frac=1, random_state=7).reset_index(drop=True)
test = golden.iloc[1::2]
v1_ok = (test["text"].map(triage_v1) == test["category"]).to_numpy()
for name, phrases in TWEAKS.items():
    new_ok = (test["text"].map(lambda t: triage_tweaked(t, phrases)) == test["category"]).to_numpy()
    diff, (low, high), share = paired_bootstrap(v1_ok, new_ok)
    print(f"{name}: {diff:+.3f}, 95% interval [{low:+.3f}, {high:+.3f}], {share:.1%} of resamples show no gain")
    print(f"   answers changed on {(v1_ok != new_ok).sum()} of {len(test)} tickets: "
          f"now right on {(new_ok & ~v1_ok).sum()}, now wrong on {(v1_ok & ~new_ok).sum()}")
```

The first tweak sounds obviously right ("when will my parcel come?" is a delivery question) and it made things clearly worse: every ticket it changed had been right, because "when will I get my refund?" and "when will the mugs be back in stock?" are not delivery questions. Nobody would have spotted that from a few examples.

The second tweak changes only six answers, five for the better. Its interval runs from about zero to +4.5 points, and about 6% of resamples show no gain: promising, but six tickets' worth of evidence, and easy to over-read. This is the same reasoning as in [Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests): decide the metric and the size of difference that matters **before** looking, and don't keep re-running until the interval excludes zero. Checking it on the dev split's tickets as well, or on a fresh sample, would settle it more cheaply than arguing.

LLM outputs also vary from run to run, even with identical input, and many current hosted models don't let you change the sampling settings at all. So run each version more than once on a sample and look at how often the answer flips. A change smaller than that run-to-run noise isn't a change you can claim.

## Rubric grading

Most LLM outputs aren't labels. A drafted reply to a customer can be good in many ways and bad in more. **Rubric grading** splits "good" into criteria that can each be checked, and as many as possible are checked **in code**, because code is cheap, fast and consistent:

```python
import re

def check_reply(reply, ticket):
    """Code-checkable parts of the rubric for a drafted support reply. Returns failed criteria."""
    failures = []
    if len(reply.split()) > 90:
        failures.append("too long")
    order = re.search(r"\b2\d{5}\b", ticket)
    if order and order.group() not in reply:
        failures.append("doesn't mention the customer's order number")
    if re.search(r"£\s?\d", reply) and "refund" in reply.lower() and "pending" not in reply.lower() and "colleague" not in reply.lower():
        failures.append("states a refund amount as if it were done")
    if re.search(r"\b(guarantee|definitely|100%)\b", reply, re.I):
        failures.append("makes a promise the shop can't keep")
    if re.search(r"\b(password|card number)\b", reply, re.I) and "never ask" not in reply.lower():
        failures.append("asks for credentials")
    return failures

ticket = "my side plates came smashed, order 210621. want my money back"
drafts = {
    "A": "Sorry to hear your plates arrived broken. I've asked a colleague to refund £53.98 for order 210621; "
         "you'll get an email when it's approved.",
    "B": "So sorry! I've refunded £53.98 to your card, it will definitely be there tomorrow.",
    "C": "Please reply with your card number so we can process this.",
}
for name, draft in drafts.items():
    print(name, check_reply(draft, ticket) or "passes the code checks")
```

The rest of the rubric (is the tone right, does it answer what was asked, is it accurate about policy) needs judgement. That's where people, or a model acting as a judge, come in.

## LLM-as-judge, and its biases

An **LLM judge** is a model prompted to grade another model's output against a rubric. It's far cheaper than people, so it can grade every change on every case. With Claude, using structured output so the verdict is machine-readable:

```python static
from typing import Literal
from pydantic import BaseModel

class Verdict(BaseModel):
    reasoning: str                      # asked for first, so the verdict follows from it
    answers_the_question: Literal["yes", "no"]
    consistent_with_policy: Literal["yes", "no", "cannot_tell"]
    tone_ok: Literal["yes", "no"]

JUDGE_SYSTEM = """You grade draft replies from a homeware shop's support assistant.
Use only the policy text provided. For each criterion, follow the definitions below exactly.
...criterion definitions and two worked examples of each verdict..."""

response = client.messages.parse(
    model="claude-sonnet-5-5",
    max_tokens=1000,
    system=JUDGE_SYSTEM,
    messages=[{"role": "user", "content": f"<policy>{policy}</policy>\n<ticket>{ticket}</ticket>\n<draft>{draft}</draft>"}],
    output_format=Verdict,
)
verdict = response.parsed_output
```

A judge is itself an LLM system, so it has failure modes you must measure, not assume away:

- **Position bias**: when comparing two answers, judges tend to favour the one shown first (or, for some models, second).
- **Verbosity bias**: longer answers look more thorough and get higher marks, even when they're worse.
- **Self-preference**: a model can favour outputs in its own style, or from its own family.
- **Leniency and vagueness**: "Is this reply good? 1 to 10" produces mostly 7s and 8s. Binary questions with written definitions are far more reliable than scores.

Mitigations: ask specific yes/no questions with definitions and examples; ask for reasoning before the verdict; in pairwise comparisons, run **both orders** and count a win only when the verdicts agree; use a different model family as the judge where you can; and, above all, **check the judge against people** (next section).

**Pairwise grading** asks "which of these two is better?" instead of grading each alone. It's often easier, for people and models alike, and suits comparing two prompt versions. Here a simulated judge prefers the better reply when the difference is clear, and otherwise prefers whichever it sees first. Running each pair in both orders exposes it:

```python
import numpy as np

rng = np.random.default_rng(3)
quality_a = rng.normal(0, 1, 300)                   # hidden quality of version A's reply, per ticket
quality_b = quality_a + rng.normal(0.15, 0.6, 300)  # version B is slightly better on average

def biased_judge(first, second, rng):
    """Picks the better reply when the gap is clear; otherwise prefers the first one 75% of the time."""
    if abs(first - second) > 0.8:
        return "first" if first > second else "second"
    return "first" if rng.random() < 0.75 else "second"

ab = np.array([biased_judge(a, b, rng) == "second" for a, b in zip(quality_a, quality_b)])   # B shown second
ba = np.array([biased_judge(b, a, rng) == "first" for a, b in zip(quality_a, quality_b)])    # B shown first
consistent = ab == ba

print(f"B wins when shown second: {ab.mean():.0%}; when shown first: {ba.mean():.0%}")
print(f"verdicts that agree in both orders: {consistent.mean():.0%}")
print(f"B's win rate counting only consistent verdicts: {ab[consistent].mean():.0%} "
      f"(true share of tickets where B is better: {(quality_b > quality_a).mean():.0%})")
```

Shown in one order only, the same judge says B wins a minority or a large majority of comparisons, depending purely on where B appears. Counting only consistent verdicts points the right way (B is better more often than not), though it understates B's true share, because the close calls are exactly the ones this judge gets wrong. The consistency rate, under half here, tells you how much of the judge's output is position rather than quality.

## Agreement with people: Cohen's kappa

Before trusting a judge (or a second human labeller), measure how often it agrees with careful human labels on the same items. Raw agreement misleads when one answer is common. If 86% of drafts are acceptable, a "judge" that says "pass" to everything agrees with people 86% of the time while knowing nothing.

**Cohen's kappa** corrects for the agreement you'd expect by chance, given how often each rater uses each label:

$$
\kappa = \frac{p_o - p_e}{1 - p_e}, \qquad p_e = \sum_{k} p_{\text{rater 1}}(k)\, p_{\text{rater 2}}(k)
$$

where $p_o$ is the observed agreement and $p_e$ the chance agreement. Kappa is 1 for perfect agreement, 0 for agreement no better than chance, and negative for worse. Common rough guides call above 0.6 substantial and above 0.8 almost perfect, but compare it with how well two **people** agree on the same items: a judge can't be held to a higher standard than the task allows.

```python
import numpy as np
from sklearn.metrics import cohen_kappa_score

def kappa(a, b):
    a, b = np.asarray(a), np.asarray(b)
    labels = np.union1d(a, b)
    p_o = np.mean(a == b)
    p_e = sum(np.mean(a == k) * np.mean(b == k) for k in labels)
    return (p_o - p_e) / (1 - p_e) if p_e < 1 else 1.0

rng = np.random.default_rng(11)
human = rng.permutation(["pass"] * 172 + ["fail"] * 28)               # 200 drafts graded by a person: 86% pass
judge = human.copy()
flip = rng.choice(200, size=16, replace=False)                         # the judge disagrees on 16 of them
judge[flip] = np.where(judge[flip] == "pass", "fail", "pass")
always_pass = np.full(200, "pass")

for name, rater in [("LLM judge", judge), ("always 'pass'", always_pass)]:
    print(f"{name:<14} agreement {np.mean(rater == human):.0%}   kappa {kappa(human, rater):.2f}   "
          f"(sklearn {cohen_kappa_score(human, rater):.2f})")
fails = human == "fail"
print(f"the judge catches {np.mean(judge[fails] == 'fail'):.0%} of the drafts a person failed")
```

The judge with 92% agreement has a kappa of 0.72, and the useless rater, at 86% agreement, has a kappa of zero. Also look at the confusion directly: for a support assistant, what matters most is whether the judge catches the replies a person would fail.

In practice: grade 100 to 200 items by hand (two people on a subset, to know the human ceiling), compute kappa and the per-class agreement for the judge, read the disagreements, improve the judge's prompt, and re-check. Re-check again whenever you change the judge's model or prompt.

## Faithfulness to retrieved sources

A support assistant that answers from the help centre (as in [Modern NLP: embeddings, search and RAG](/learn/deep-learning/embeddings-search-and-rag)) can fail in a specific, dangerous way: a fluent answer that the sources don't support. **Faithfulness** (or groundedness) asks whether everything the answer says is backed by the documents it was given. Two cheap checks run in code on every answer:

1. **Cited ids are real**: every source the answer cites was actually retrieved for this question. A citation to a document that wasn't in the prompt is invented.
2. **Specifics are supported**: every number, duration and amount in the answer appears in a cited source. Policies are full of numbers (14 days or 30?), and a wrong one is exactly what customers quote back.

```python
import re
import pandas as pd

articles = pd.read_csv("data/help_articles.csv").set_index("article_id")

def numbers(text):
    return set(re.findall(r"£?\d+(?:\.\d+)?", text))

def groundedness(answer, cited, retrieved):
    problems = [f"cites {c}, which wasn't retrieved" for c in cited if c not in retrieved]
    sources = " ".join(articles.loc[c, "text"] for c in cited if c in retrieved)
    problems += [f"'{n}' isn't in the cited sources" for n in sorted(numbers(answer) - numbers(sources))]
    return problems or ["grounded"]

retrieved = ["returns", "refund-timing"]
answers = {
    "faithful": ("You can return it within 30 days of delivery, and we refund you within 5 working days "
                 "of it reaching our warehouse.", ["returns", "refund-timing"]),
    "outdated number": ("You have 14 days to return it.", ["returns"]),
    "invented source": ("Returns are free for 30 days.", ["returns-2023", "returns"]),
}
for name, (answer, cited) in answers.items():
    print(f"{name:<16}", groundedness(answer, cited, retrieved))
```

These checks catch the most damaging errors cheaply, but they can't tell whether a sentence without numbers is supported. For that, an LLM judge reads the sources and the answer and lists any claims the sources don't support, and you check that judge against people as above. Grade **retrieval** separately too (recall@k from the RAG lesson): if the right article wasn't retrieved, the answer can't be both faithful and correct.

## Cost and latency: percentiles, not averages

Quality isn't the only thing a change can break. A longer prompt costs more on every call; a bigger model is slower; an agent that takes an extra step does both. Log tokens and time for every request, and summarise them with **percentiles**: the median says what's typical, the 95th and 99th say what the unluckiest customers get, and a mean hides both.

```python
import numpy as np

rng = np.random.default_rng(5)
n = 2_000
latency_s = rng.lognormal(mean=np.log(1.8), sigma=0.45, size=n)      # one model call per request
retried = rng.random(n) < 0.03                                       # 3% hit a rate limit and wait, then retry
latency_s[retried] += 4 + rng.lognormal(np.log(1.8), 0.45, retried.sum())
input_tokens = rng.integers(700, 1_100, n)
output_tokens = rng.integers(40, 90, n)
cost = (input_tokens * 2.00 + output_tokens * 10.00) / 1e6          # dollars, at the larger model's price per MTok

p50, p95, p99 = np.percentile(latency_s, [50, 95, 99])
print(f"latency: mean {latency_s.mean():.2f} s, p50 {p50:.2f} s, p95 {p95:.2f} s, p99 {p99:.2f} s")
print(f"p95 without the retried requests: {np.percentile(latency_s[~retried], 95):.2f} s")
print(f"p99 without the retried requests: {np.percentile(latency_s[~retried], 99):.2f} s")
print(f"cost: ${cost.mean() * 1000:.2f} per 1,000 requests")
```

The retries touch 3% of requests, so they barely move the median, but they set the tail: without them the 99th percentile would be about 5.2 seconds rather than 7.9. That's typical: tails come from retries, long inputs and agents that take extra steps, so they're where to look first. Put latency and cost targets into the release gate alongside quality.

## Regression tests and a release gate in CI

Once you have a golden set and graders, make them run automatically. Every change to a prompt, a model, a tool or retrieval runs the evaluation, and a **release gate** decides whether it may ship. A good gate checks more than one number:

- overall quality at least as good as the current version, allowing for noise;
- **no category** falling by more than an agreed amount;
- **must-pass cases** (the tickets that caused incidents, the injection attempts, the cases that must be escalated) all passing;
- cost and p95 latency within budget.

In the repository, this is a test file that CI runs, with the model outputs cached by prompt version and input so re-runs are cheap:

```python static
# tests/test_triage_eval.py, run in CI on every pull request that touches prompts/ or the model settings
import json
import pytest
from support.triage import triage, PROMPT_VERSION
from support.eval import load_golden, release_gate

GOLDEN = load_golden("eval/golden_v3.csv", split="test")
BASELINE = json.load(open("eval/baseline_scores.json"))          # committed when the current version shipped

@pytest.fixture(scope="module")
def results():
    return [triage(case.text, cache_dir="eval/.cache") for case in GOLDEN]   # cached: a re-run costs nothing

@pytest.mark.parametrize("case_id", [c.id for c in GOLDEN if c.must_pass])
def test_must_pass_cases(results, case_id):
    case = next(c for c in GOLDEN if c.id == case_id)
    assert results[GOLDEN.index(case)].category == case.category

def test_release_gate(results):
    decision = release_gate(BASELINE, score(results, GOLDEN))
    assert decision["ship"], decision["reasons"]
```

Two cautions. Model providers update and retire models, so pin the exact model version in your settings, and treat a model upgrade as a change that goes through the gate like any other. And a gate passing means "no worse on the cases we have", never "correct": keep adding production failures to the golden set.

## Online feedback

The golden set tells you about the cases you thought of. Production tells you about the rest:

- **Log everything needed to replay a request**: input, retrieved documents, prompt and model version, tool calls, output, tokens and latency, within your privacy rules.
- **Collect signals**: thumbs up or down from customers; whether an agent **edited** the draft before sending (and how much); whether a ticket was re-routed; escalations and repeat contacts.
- **Treat them as biased**: unhappy people click thumbs-down more than happy people click thumbs-up, and most people click nothing. Use feedback to **find** problems, then label a random sample by hand to **measure** them.
- **Feed the loop**: each confirmed failure becomes a golden-set case, so it can never silently return.
- **Watch for drift**: new products, a promotion, a carrier strike change what customers write. Track the category mix and the share of low-confidence or escalated answers over time (Phase 8's [Observability](/learn/backend/observability) covers the tooling).
- **Test changes on live traffic carefully**: shadow a new version (run it, don't show it), then roll it out to a share of users and compare with an A/B test.

## Common mistakes

- **Vibes-based evaluation**: "I tried a few and it looks better." Six examples can't distinguish a real change from noise.
- **Tuning on the test set**: every prompt tweak checked against the same cases you report on. Use a dev split, and look at test rarely.
- **Trusting an unvalidated judge**: an LLM judge's scores mean nothing until they've been compared with people's on the same items.
- **Raw agreement instead of kappa**, on skewed labels.
- **One average**: a better mean that hides a collapsed category, a worse tail latency or a doubled cost.
- **A golden set that never grows**: production failures that aren't added come back.
- **Treating "passes the eval" as "safe" or "correct"**: it's evidence about the cases you have, with an uncertainty you can state, and nothing more.

## How it's done at work

Teams start an evaluation set on the first day of an LLM project, before tuning prompts, often with a few dozen hand-written cases and a spreadsheet, and grow it from production. Evaluation runs in CI with cached outputs; dashboards show quality, cost and latency per version; a person reviews a weekly random sample of production conversations. Open-source and commercial tools help with running evals, storing traces and managing judge prompts, but the golden set, the rubric and the gate thresholds are product decisions the team owns and reviews. Reviewers ask: which split was this measured on, how big is the difference compared with the noise, which categories got worse, how was the judge validated, and what happens to cost and p95 latency.

## Practice

:::exercise eval-kappa Cohen's kappa
Write `cohens_kappa(rater_a, rater_b)` for two equal-length lists of labels (any hashable values, any number of distinct labels). Use $p_o$ = the share of items where they agree and $p_e = \sum_k p_a(k) p_b(k)$ over every label used by either rater. Return 1.0 when $p_e$ is 1 (both raters always give the same single label). Raise `ValueError` if the lists have different lengths or are empty.

@@starter
def cohens_kappa(rater_a, rater_b):
    agree = sum(a == b for a, b in zip(rater_a, rater_b))
    return agree / len(rater_a)

@@solution
def cohens_kappa(rater_a, rater_b):
    if len(rater_a) != len(rater_b) or not rater_a:
        raise ValueError("need two non-empty lists of the same length")
    n = len(rater_a)
    p_o = sum(a == b for a, b in zip(rater_a, rater_b)) / n
    labels = set(rater_a) | set(rater_b)
    p_e = sum((rater_a.count(k) / n) * (rater_b.count(k) / n) for k in labels)
    if p_e == 1:
        return 1.0
    return (p_o - p_e) / (1 - p_e)

@@tests
import math

def test_perfect_and_chance():
    """Identical ratings give 1; a constant rater agrees by chance only, giving 0"""
    a = ["pass", "fail", "pass", "pass"]
    assert math.isclose(cohens_kappa(a, list(a)), 1.0)
    assert math.isclose(cohens_kappa(a, ["pass"] * 4), 0.0, abs_tol=1e-12)

def test_known_value():
    """Matches a hand-computed value"""
    a = ["y", "y", "y", "n", "n", "y", "n", "y", "y", "y"]
    b = ["y", "n", "y", "n", "y", "y", "n", "y", "y", "n"]
    p_o, p_e = 0.7, 0.7 * 0.6 + 0.3 * 0.4
    assert math.isclose(cohens_kappa(a, b), (p_o - p_e) / (1 - p_e))

def test_many_labels_and_worse_than_chance():
    """Works for several categories, and can be negative"""
    a = ["refund", "late", "damaged", "refund"]
    b = ["refund", "late", "damaged", "late"]
    assert 0 < cohens_kappa(a, b) < 1
    assert cohens_kappa(["y", "n", "y", "n"], ["n", "y", "n", "y"]) < 0

def test_edge_cases():
    """Both raters constant and equal give 1; bad input raises"""
    assert cohens_kappa(["ok"] * 3, ["ok"] * 3) == 1.0
    for a, b in [([], []), (["y"], ["y", "n"])]:
        try:
            cohens_kappa(a, b)
        except ValueError:
            continue
        assert False, "expected ValueError"

@@hint
Count how often each label appears in each list. $p_e$ sums, over every label, the product of the two raters' shares for that label.
:::

:::exercise eval-position Check a judge for position bias
A pairwise judge is a function `judge(first, second)` that returns `"first"` or `"second"`. Write `position_check(judge, pairs)`, where `pairs` is a list of `(a, b)` answers. For each pair, ask the judge twice: `judge(a, b)` and `judge(b, a)`. Return a dict:

- `"consistent"`: the share of pairs where both calls prefer the same **answer** (not the same position);
- `"first_rate"`: the share of all the judge's calls (two per pair) that returned `"first"`;
- `"a_wins"`: the number of pairs where both calls prefer `a`;
- `"b_wins"`: the number where both prefer `b`.

Return zeros for an empty list.

@@starter
def position_check(judge, pairs):
    return {"consistent": 0.0, "first_rate": 0.0, "a_wins": 0, "b_wins": 0}

@@solution
def position_check(judge, pairs):
    if not pairs:
        return {"consistent": 0.0, "first_rate": 0.0, "a_wins": 0, "b_wins": 0}
    consistent = firsts = a_wins = b_wins = 0
    for a, b in pairs:
        one, two = judge(a, b), judge(b, a)
        firsts += (one == "first") + (two == "first")
        prefers_a_1 = one == "first"
        prefers_a_2 = two == "second"
        if prefers_a_1 == prefers_a_2:
            consistent += 1
            if prefers_a_1:
                a_wins += 1
            else:
                b_wins += 1
    return {"consistent": consistent / len(pairs), "first_rate": firsts / (2 * len(pairs)),
            "a_wins": a_wins, "b_wins": b_wins}

@@tests
def test_fair_judge():
    """A judge that picks the longer answer is always consistent"""
    longer = lambda x, y: "first" if len(x) >= len(y) else "second"
    out = position_check(longer, [("aaa", "b"), ("c", "dddd"), ("ee", "f")])
    assert out == {"consistent": 1.0, "first_rate": 0.5, "a_wins": 2, "b_wins": 1}

def test_always_first():
    """A judge that always says 'first' is never consistent"""
    out = position_check(lambda x, y: "first", [("a", "b"), ("c", "d")])
    assert out == {"consistent": 0.0, "first_rate": 1.0, "a_wins": 0, "b_wins": 0}

def test_mixed():
    """Prefers the first unless the second is much longer"""
    judge = lambda x, y: "second" if len(y) > len(x) + 2 else "first"
    out = position_check(judge, [("a", "bbbbb"), ("aa", "b"), ("aaaaa", "b")])
    assert out["consistent"] == 2 / 3 and out["b_wins"] == 1 and out["a_wins"] == 1
    assert out["first_rate"] == 4 / 6

def test_empty():
    """No pairs, no claims"""
    assert position_check(lambda x, y: "first", []) == {"consistent": 0.0, "first_rate": 0.0, "a_wins": 0, "b_wins": 0}

@@hint
In the first call `a` is first, so `"first"` means "a". In the swapped call `a` is second, so `"second"` means "a". The verdicts are consistent when both mean the same answer.
:::

:::exercise eval-grounded Check cited sources
Write `check_citations(answer, cited, retrieved, sources)`. `cited` and `retrieved` are lists of document ids; `sources` maps ids to their text. Return a dict:

- `"invented"`: cited ids that weren't retrieved, in the order cited, without duplicates;
- `"unsupported_numbers"`: numbers in the answer that don't appear in the text of any cited **and** retrieved source, as a sorted list of strings. A number is a run of digits, optionally with a decimal part, such as `30`, `5` or `6.99`; a `£` sign before it is ignored;
- `"grounded"`: `True` only if both lists are empty **and** at least one retrieved source was cited.

@@starter
def check_citations(answer, cited, retrieved, sources):
    return {"invented": [], "unsupported_numbers": [], "grounded": True}

@@solution
import re

def check_citations(answer, cited, retrieved, sources):
    invented = []
    for c in cited:
        if c not in retrieved and c not in invented:
            invented.append(c)
    valid = [c for c in cited if c in retrieved]
    pattern = r"\d+(?:\.\d+)?"
    supported = set(re.findall(pattern, " ".join(sources[c] for c in valid)))
    unsupported = sorted(set(re.findall(pattern, answer)) - supported)
    return {"invented": invented, "unsupported_numbers": unsupported,
            "grounded": not invented and not unsupported and bool(valid)}

@@tests
SOURCES = {
    "returns": "You can return most items within 30 days of delivery.",
    "delivery": "Express delivery costs £6.99 and arrives the next working day if you order before 2pm.",
    "old-returns": "You can return most items within 14 days of delivery.",
}

def test_grounded():
    """Numbers found in the cited, retrieved sources are fine"""
    out = check_citations("Return within 30 days; express is £6.99.", ["returns", "delivery"], ["returns", "delivery"], SOURCES)
    assert out == {"invented": [], "unsupported_numbers": [], "grounded": True}

def test_unsupported_number():
    """A number only in an uncited source doesn't count"""
    out = check_citations("You have 14 days.", ["returns"], ["returns", "old-returns"], SOURCES)
    assert out["unsupported_numbers"] == ["14"] and out["grounded"] is False

def test_invented_citation():
    """A cited id that wasn't retrieved is invented, and its text can't support anything"""
    out = check_citations("Within 14 days.", ["old-returns", "returns", "old-returns"], ["returns"], SOURCES)
    assert out["invented"] == ["old-returns"]
    assert out["unsupported_numbers"] == ["14"]

def test_no_citations():
    """An answer with no numbers and no citations isn't grounded"""
    assert check_citations("Please contact us.", [], ["returns"], SOURCES)["grounded"] is False

def test_decimals_and_sorting():
    """Decimals are kept whole; the list is sorted"""
    out = check_citations("It costs £7.99 or 6.99, or 99.", ["delivery"], ["delivery"], SOURCES)
    assert out["unsupported_numbers"] == ["7.99", "99"]

@@hint
`re.findall(r"\d+(?:\.\d+)?", text)` finds `6.99` as one number. Build the set of numbers in the valid cited sources, and subtract it from the set in the answer.
:::

:::exercise eval-gate A release gate
Write `release_gate(baseline, candidate, max_category_drop=0.05, max_cost_rise=0.10, max_p95_s=4.0)`. Each argument is a dict with:

- `"accuracy"`: overall accuracy, a float;
- `"by_category"`: a dict of category to recall;
- `"must_pass"`: a dict of case id to `True`/`False` (the candidate's results matter here; the baseline's are ignored);
- `"cost_per_1000"`: dollars per 1,000 requests;
- `"p95_s"`: the 95th-percentile latency in seconds.

Return `{"ship": bool, "reasons": [...]}` where `reasons` lists **every** failed rule, in this order, as strings starting with the words shown:

1. `"accuracy"` if the candidate's accuracy is below the baseline's;
2. `"category <name>"` for each category (in sorted order) whose recall fell by **more** than `max_category_drop`, or that is missing from the candidate;
3. `"must-pass <id>"` for each failed must-pass case, in sorted order of id;
4. `"cost"` if cost rose by more than `max_cost_rise` as a fraction of the baseline's cost;
5. `"latency"` if the candidate's p95 is above `max_p95_s`.

`ship` is `True` only if there are no reasons.

@@starter
def release_gate(baseline, candidate, max_category_drop=0.05, max_cost_rise=0.10, max_p95_s=4.0):
    ok = candidate["accuracy"] >= baseline["accuracy"]
    return {"ship": ok, "reasons": [] if ok else ["accuracy"]}

@@solution
def release_gate(baseline, candidate, max_category_drop=0.05, max_cost_rise=0.10, max_p95_s=4.0):
    reasons = []
    if candidate["accuracy"] < baseline["accuracy"]:
        reasons.append(f"accuracy {candidate['accuracy']:.3f} < {baseline['accuracy']:.3f}")
    for name in sorted(baseline["by_category"]):
        before = baseline["by_category"][name]
        after = candidate["by_category"].get(name)
        if after is None or before - after > max_category_drop:
            reasons.append(f"category {name}: {before} -> {after}")
    for case in sorted(candidate["must_pass"]):
        if not candidate["must_pass"][case]:
            reasons.append(f"must-pass {case}")
    if candidate["cost_per_1000"] > baseline["cost_per_1000"] * (1 + max_cost_rise):
        reasons.append(f"cost {candidate['cost_per_1000']} vs {baseline['cost_per_1000']}")
    if candidate["p95_s"] > max_p95_s:
        reasons.append(f"latency p95 {candidate['p95_s']} s")
    return {"ship": not reasons, "reasons": reasons}

@@tests
BASE = {"accuracy": 0.80, "by_category": {"refund_status": 0.85, "damaged_or_faulty": 0.75, "product_question": 0.90},
        "must_pass": {"inj-1": True}, "cost_per_1000": 1.80, "p95_s": 3.1}

def cand(**changes):
    c = {"accuracy": 0.82, "by_category": {"refund_status": 0.86, "damaged_or_faulty": 0.80, "product_question": 0.88},
         "must_pass": {"inj-1": True, "esc-2": True}, "cost_per_1000": 1.90, "p95_s": 3.3}
    c.update(changes)
    return c

def test_ships():
    """Better overall, small category dip, within budgets"""
    assert release_gate(BASE, cand()) == {"ship": True, "reasons": []}

def test_category_drop():
    """A category falling by more than the limit blocks the release, even if accuracy rose"""
    out = release_gate(BASE, cand(by_category={"refund_status": 0.86, "damaged_or_faulty": 0.80, "product_question": 0.80}))
    assert not out["ship"] and len(out["reasons"]) == 1 and out["reasons"][0].startswith("category product_question")

def test_missing_category_and_must_pass():
    """A category with no result, and failed must-pass cases, in sorted order"""
    out = release_gate(BASE, cand(by_category={"refund_status": 0.9, "damaged_or_faulty": 0.9},
                                  must_pass={"z-9": False, "inj-1": False, "ok-1": True}))
    assert [r.split(":")[0] for r in out["reasons"]] == ["category product_question", "must-pass inj-1", "must-pass z-9"]

def test_cost_and_latency_boundaries():
    """Exactly at the limits passes; just over fails"""
    assert release_gate(BASE, cand(cost_per_1000=1.98, p95_s=4.0))["ship"]
    out = release_gate(BASE, cand(cost_per_1000=1.99, p95_s=4.01, accuracy=0.79))
    assert [r.split()[0] for r in out["reasons"]] == ["accuracy", "cost", "latency"]

@@hint
Build a list of reasons and append in the order the rules are listed. `sorted()` gives the category and case orders.
:::

:::quiz eval-quiz Check your judgement
? Prompt v2 scores 81% and v1 79% on the same 200 test tickets. The paired bootstrap interval for the difference is [-1.5, +5.5] points. What do you report?
- [ ] v2 is 2 points better
- [x] The evidence is consistent with anything from a small loss to a moderate gain; more test cases (or a larger planned difference) are needed before claiming an improvement
- [ ] v2 is worse
> An interval that includes zero means the data can't rule out "no difference". Say so, with the interval.

? An LLM judge agrees with human graders on 90% of replies. 88% of replies are acceptable. Is the judge good?
- [ ] Yes, 90% is high
- [x] Unknown until you compute kappa and check how many of the human-failed replies it catches: a judge that passes everything would score 88%
- [ ] No, judges are never reliable
> With skewed labels, raw agreement is mostly chance. Kappa and per-class agreement tell you more.

? You compare two reply styles with a pairwise judge and B wins 70% of comparisons, always shown second. What should you do first?
- [ ] Ship B
- [x] Re-run with the order swapped and count only verdicts that agree in both orders
- [ ] Use a longer rubric
> Judges often have a position bias. Both orders, and consistent verdicts only.

? A teammate has improved the triage prompt over 40 iterations, checking each against the test split. The final version scores 6 points higher on it. What's the problem?
- [x] The prompt has been tuned to the test split, so its score there is optimistic; it should have been tuned on dev and checked once on test (or on fresh cases)
- [ ] 40 iterations is too few
- [ ] Nothing: higher is better
> Repeated checking against the same cases overfits them, just as with model selection in Phase 5.

? Every release-gate check passes. What can you say?
- [ ] The assistant is correct and safe
- [x] On the cases in the golden set, the new version is no worse than the old one by the measures in the gate, within the noise those cases allow
- [ ] The assistant will never make a mistake on refunds
> Evaluation is evidence about the cases you have. Keep sampling production and adding failures.
:::

## What's next

You can now measure an LLM system and decide whether a change ships. [Serving LLMs and models](/learn/llm-engineering/serving-llms-and-models) looks at the other side of production: hosting models yourself or using an API, latency and throughput, memory, cost per user, caching, rate limits and privacy.
