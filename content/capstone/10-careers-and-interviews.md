---
title: ML careers and interviews
summary: The main ML roles and what each needs, the skills to add after this course, how ML interviews are structured, the questions to expect, coding from scratch, and a 90-day plan for what comes next.
minutes: 60
kind: lesson
---

You now have the skills of a working ML practitioner: Python and its tooling, data analysis and SQL, the maths and statistics (including experiments and causal questions), classical and applied ML, deep learning, backends with observability, LLM engineering, and the release discipline of this phase. You also have a second path: Rust, embedded systems and models on devices. This lesson is about turning that into a job, or into serious independent work.

## The roles

"Machine learning" covers several different jobs. Job titles vary between companies, so read the description, not the title.

| Role | What you'd do | Emphasis | Beyond this course |
| --- | --- | --- | --- |
| **Data analyst** | Answer business questions with data, dashboards and reports | SQL, pandas, statistics, communication | A BI tool such as Power BI, Looker or Tableau; a cloud warehouse (BigQuery, Snowflake) |
| **Data scientist** | Models and experiments that inform decisions | Statistics, ML, A/B tests, causal inference, communication | Domain depth; experimentation platforms; Bayesian modelling at scale |
| **ML engineer** | Build, ship and run models in products | Software engineering, ML, serving, CI/CD, monitoring | A cloud provider's ML services; running Kubernetes, not just reading it |
| **LLM / AI engineer** | Build products on language models: retrieval, tools, agents, evaluation | Python, APIs, structured output, evaluation sets, cost and latency | Agent frameworks and vector databases in production; fine-tuning at scale on GPUs |
| **MLOps / platform engineer** | Infrastructure for training, deployment and monitoring | DevOps, Docker, Kubernetes, cloud, infrastructure as code | Operating Kubernetes and Terraform yourself; a cloud certification |
| **Research engineer / scientist** | New methods, large models, publications | Deep learning, maths, reading and writing papers | Usually a master's or PhD, or strong published work |
| **Quant researcher / trader** | Models for pricing and trading | Statistics, time series, probability, speed | Finance knowledge, often C++, strong maths |
| **Embedded software engineer** | Firmware for products: sensors, motors, radios, power management | C or Rust, microcontrollers, protocols, RTOS, debugging with a probe | Professional C; Zephyr or FreeRTOS on a real product; PCB basics |
| **Edge AI / TinyML engineer** | Fit models into phones, wearables and microcontrollers | Signal processing, quantization, firmware, field evaluation | TensorFlow Lite Micro or ExecuTorch; vendor NPUs and toolchains |
| **Rust / systems engineer** | Fast, reliable infrastructure: databases, inference servers, tooling | Rust, concurrency, async, performance, Linux | Open-source contributions; production on-call experience |

If you came to this course for sports betting or trading: firms in that industry hire people who can build **calibrated probability models and evaluate them honestly**, which Phase 6 and this capstone taught. Be realistic about doing it alone. Your own capstone found no edge on its test season; markets are efficient, edges are small and noisy, and bookmakers limit winning accounts. Working inside the industry is a far more reliable route than living off your own bets.

## Skills to add next

The course covered the core of each role. Job adverts will also mention things that need real infrastructure, real users or years of practice:

| Skill | What the course gave you | Where to go next |
| --- | --- | --- |
| **SQL at scale** | Joins, CTEs, window functions ([SQL for analysis](/learn/data-analysis/sql-for-analysis)); query plans and indexes ([Query performance and migrations](/learn/backend/query-performance-and-migrations)) | A cloud warehouse's free tier (BigQuery has a sandbox); timed practice on LeetCode's or HackerRank's SQL problems |
| **Cloud** | Containers, deployment, Kubernetes and Terraform at reading level ([Shipping models safely](/learn/capstone/shipping-models-safely)) | Deploy your capstone API on one provider; write its infrastructure in Terraform |
| **Experiment tracking and orchestration** | MLflow, registries and aliases, gates, a Prefect example | Run MLflow and an orchestrator for your capstone, end to end |
| **LLM engineering** | Structured output, tools, evaluation, serving, LoRA (Phases 7 and 9) | Hugging Face's LLM course; ship one LLM feature to real users and measure it |
| **Statistics in practice** | A/B tests, causal inference, forecasting, intervals (Phases 4 and 6) | *Trustworthy Online Controlled Experiments* (Kohavi, Tang and Xu); *Forecasting: Principles and Practice* (Hyndman and Athanasopoulos, free online) |
| **System design** | The design framework, latency and cost budgets ([Designing an ML system](/learn/capstone/ml-system-design)) | Chip Huyen's *Designing Machine Learning Systems*; practise designs out loud, timed |

For the embedded and Rust paths:

| Skill | What the course gave you | Where to go next |
| --- | --- | --- |
| **C** | Reading vendor C ([Reading C firmware](/learn/embedded-systems/reading-c-firmware)) | *Modern C* (Jens Gustedt); write a small driver in C as well as Rust |
| **An RTOS** | RTOS concepts and Embassy | Zephyr's getting-started guide on a supported board |
| **Hardware debugging** | Meters, logic analysers, fault-finding (Phase 13) | A cheap logic analyser and probe-rs on every project |
| **Open-source Rust** | Professional Rust, Embassy, serving models in Rust | Fix a small issue in an embedded-hal driver, Embassy, Burn or Polars |

Don't try to learn all of it before applying. Pick what the jobs you want ask for.

## Your CV

- **One page**, with links to GitHub, your portfolio and any write-ups.
- **Projects with numbers and judgment**: "Built a card-fraud review queue on six months of synthetic payments; trained on labels as known on the day; cut missed fraud plus review cost by more than half against a red-flag baseline at 5 reviews a day; served with FastAPI, gated in CI, monitored with sample-size-aware drift checks." That's far stronger than a list of libraries. A negative result counts too: "Replayed a betting model week by week on a held-back season; no edge (ROI −7.8% over 138 bets, luck-test p = 0.61)."
- **Skills grouped and honest**: list only what you could discuss in an interview.
- Tailor the top third to each job: the first few lines are all that some readers see.

## The interview loop

Most ML interviews combine several of these stages:

| Stage | What happens | How to prepare | In this course |
| --- | --- | --- | --- |
| Recruiter screen | Background, motivation, logistics | A two-minute story of who you are and what you've built | This phase |
| Coding | Python problems: data structures, algorithms | LeetCode-style practice in Python, easy to medium | Phases 1–2 |
| Data manipulation | SQL or pandas on a realistic table | Practise joins, CTEs and window functions under time pressure | Phase 3 |
| Statistics and experiments | A/B test design, p-values, power, confounding | Explain a sample-size calculation and a confounder out loud | Phases 4 and 6 |
| ML fundamentals | Concepts, trade-offs, debugging | The question table below | Phases 5–7 |
| ML coding | Implement a metric or algorithm from scratch | The exercises below; k-means, logistic regression, a decision stump | Phases 4–5, 7 |
| ML system design | Design a system end to end, out loud | The framework from [Designing an ML system](/learn/capstone/ml-system-design), with budgets | This phase |
| LLM system design | Design a retrieval or tool-using assistant, with evaluation | Evaluation sets, injection defences, cost and latency | Phase 9 |
| Embedded or Rust (for those roles) | Ownership and concurrency; interrupts, buses, debugging a board | Explain a race in an interrupt handler; read a datasheet page | Phases 10–14 |
| Take-home | A small project in a few days | Treat it like the business capstone: README, tests, honest evaluation | [Capstone, business track: fraud, demand or support](/learn/capstone/capstone-business-track) |
| Behavioural | Teamwork, failures, conflicts | Prepare stories using STAR: situation, task, action, result | |

### ML fundamentals: questions to expect

Practise answering each out loud in about two minutes:

| Question | A good answer covers | Taught in |
| --- | --- | --- |
| Explain the bias–variance trade-off | Underfitting vs overfitting; how complexity and data size move each; learning curves | Phase 5 |
| What is data leakage? Give examples | Features unavailable at prediction time, preprocessing fitted on test data, random splits on time series | Phases 5–6 |
| Why use log loss instead of accuracy? | Proper scoring rules reward honest probabilities; accuracy ignores confidence | Phases 5–6 |
| How do you handle class imbalance? | PR curves and average precision, class weights and what they do to probabilities, thresholds from costs or capacity, why resampling before a split leaks | [Imbalanced data and the cost of mistakes](/learn/machine-learning/imbalanced-data-and-costs) |
| How does gradient boosting work? | Sequential trees fitted to the gradient of the loss; learning rate; early stopping | Phase 5 |
| How would you explain one prediction to a customer or regulator? | Local explanations (SHAP), reason codes, and that explanations aren't causes | [Explaining models](/learn/machine-learning/explaining-models) |
| What is calibration and how do you fix it? | Reliability plots; Platt scaling, isotonic regression, temperature scaling | Phases 6–7 |
| How do you evaluate a model on time series? | Walk-forward validation, rolling origins, point-in-time features | Phase 6 |
| How would you design an A/B test for a new model? | Primary metric and guardrails, sample size from the effect worth detecting, randomisation unit, no peeking | [Experiments and A/B tests](/learn/math-for-ml/experiments-and-ab-tests) |
| A feature correlates with the outcome. Does it cause it? | Confounding, adjustment, difference-in-differences, when to refuse to answer | [Causal inference for decisions](/learn/applied-ml/causal-inference-for-decisions) |
| How would you put an interval on a forecast? | Quantile models and the pinball loss; conformal prediction; checking coverage | [Prediction intervals](/learn/applied-ml/prediction-intervals) |
| Your model works offline but not in production. Why? | Leakage, training/serving skew, drift, immature labels; how a skew test and monitoring catch each | [Shipping models safely](/learn/capstone/shipping-models-safely) |
| How do you know a service is healthy? | RED metrics, percentiles not averages, SLOs and burn-rate alerts | [Observability](/learn/backend/observability) |
| How would you evaluate a RAG system or an agent? | A labelled evaluation set, retrieval and answer metrics, LLM judges checked against people, release gates | [Evaluating LLM systems](/learn/llm-engineering/evaluating-llm-systems) |

### ML system design

You'll be asked something like "Design fraud detection for payments", "Design a support assistant" or "Design demand forecasting for a supermarket". Use the structure from [Designing an ML system](/learn/capstone/ml-system-design), and talk through it:

1. **Clarify** the decision, the users and the constraints (latency, scale, cost of errors).
2. **Metrics**: business and model, offline and online.
3. **Data**: sources, labels (and when they arrive), what's known at prediction time.
4. **Features and model**: start simple, with a baseline; say what you'd try next.
5. **Evaluation**: how you'd split the data, and how you'd test online (shadow, canary, A/B test).
6. **Serving**: batch or online, the latency budget and its fallback, cost per prediction.
7. **Release and monitoring**: gates, rollback, drift and performance checks, and what happens when they fire.

Interviewers care more about your reasoning and trade-offs than about naming specific tools.

### Spot the bug

Debugging questions are common: "This pipeline scores 85% on random data. What's wrong?"

```python
import numpy as np
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score

rng = np.random.default_rng(0)
X = rng.normal(size=(100, 1000))        # 1,000 features of pure noise
y = rng.integers(0, 2, 100)             # random labels

X_best = SelectKBest(f_classif, k=20).fit_transform(X, y)
scores = cross_val_score(LogisticRegression(max_iter=1000), X_best, y, cv=StratifiedKFold(5, shuffle=True, random_state=0))
print(f"cross-validated accuracy on pure noise: {scores.mean():.2f}")
```

The features were selected using **all** the labels, including those of the validation folds. Out of 1,000 noise features, some match the labels by chance, and the selection picks exactly those. Every step that learns from data, including feature selection, scaling and imputation, must happen **inside** cross-validation. You'll fix it below.

## After the course: a 90-day plan

| Weeks | Focus |
| --- | --- |
| 1–4 | Finish and polish two portfolio projects ([Presenting your work: portfolio, README and model card](/learn/capstone/presenting-your-work)): ideally a business capstone and one project for the role you want (the support assistant for LLM roles, the device for embedded ones). READMEs, tests, CI, a deployed demo, and one blog post. |
| 5–8 | Go one level deeper on your target role, using the "where to go next" column above: deploy on a real cloud with Terraform, run an LLM feature with real users, or bring a device up on Zephyr. Enter one Kaggle Playground competition and do it properly ([Kaggle, research papers and learning in public](/learn/capstone/kaggle-papers-and-learning-in-public)). |
| 9–12 | Build one original project on data you collect yourself. Apply for jobs, practise interviews out loud (system design and statistics as well as coding), and keep writing. |

Keep the habit going afterwards: one project, one paper and one write-up a month adds up to a lot within a year.

## Practice

:::exercise int-auc ROC AUC from scratch
A classic ML coding question. Write `roc_auc(y_true, scores)` without using scikit-learn. ROC AUC is the probability that a randomly chosen positive has a higher score than a randomly chosen negative, with ties counting as half. Raise `ValueError` if `y_true` doesn't contain both classes. (Hint: rank all the scores, giving tied values their average rank. Then AUC = (sum of the positives' ranks − n_pos(n_pos + 1)/2) / (n_pos × n_neg).)

@@starter
import numpy as np

def roc_auc(y_true, scores):
    y, s = np.asarray(y_true), np.asarray(scores)
    return float(np.mean((s > 0.5) == y))

@@solution
import numpy as np
from scipy.stats import rankdata

def roc_auc(y_true, scores):
    y = np.asarray(y_true).astype(bool)
    n_pos, n_neg = y.sum(), (~y).sum()
    if n_pos == 0 or n_neg == 0:
        raise ValueError("y_true must contain both classes")
    ranks = rankdata(scores)
    return float((ranks[y].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))

@@tests
import math
import numpy as np
import pytest
from sklearn.metrics import roc_auc_score

def test_matches_sklearn():
    """Random data, with and without ties"""
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 2000)
    s = rng.normal(y * 0.8, 1)
    assert math.isclose(roc_auc(y, s), roc_auc_score(y, s), rel_tol=1e-9)
    rounded = np.round(s, 1)
    assert math.isclose(roc_auc(y, rounded), roc_auc_score(y, rounded), rel_tol=1e-9)

def test_small_cases():
    """Perfect, reversed and tied"""
    assert roc_auc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]) == 1.0
    assert roc_auc([0, 0, 1, 1], [0.9, 0.8, 0.2, 0.1]) == 0.0
    assert roc_auc([0, 1], [0.5, 0.5]) == 0.5

def test_one_class():
    """AUC is undefined with one class"""
    with pytest.raises(ValueError):
        roc_auc([1, 1, 1], [0.2, 0.4, 0.6])
:::

:::exercise int-prf Precision, recall and F1
Write `prf(y_true, y_pred, labels)` without using scikit-learn's metrics. Return a dict mapping each label to a tuple `(precision, recall, f1)` of floats, treating that label as the positive class. When a value would divide by zero (no predictions of that label, no true examples of it, or precision and recall both zero), use `0.0`.

@@starter
def prf(y_true, y_pred, labels):
    accuracy = sum(t == p for t, p in zip(y_true, y_pred)) / len(y_true)
    return {label: (accuracy, accuracy, accuracy) for label in labels}

@@solution
def prf(y_true, y_pred, labels):
    out = {}
    for label in labels:
        tp = sum(t == label and p == label for t, p in zip(y_true, y_pred))
        predicted = sum(p == label for p in y_pred)
        actual = sum(t == label for t in y_true)
        precision = tp / predicted if predicted else 0.0
        recall = tp / actual if actual else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        out[label] = (float(precision), float(recall), float(f1))
    return out

@@tests
import numpy as np
from sklearn.metrics import precision_recall_fscore_support

def check(y_true, y_pred, labels):
    p, r, f, _ = precision_recall_fscore_support(y_true, y_pred, labels=labels, zero_division=0)
    out = prf(y_true, y_pred, labels)
    assert list(out) == labels
    for i, label in enumerate(labels):
        assert np.allclose(out[label], (p[i], r[i], f[i]))

def test_match_outcomes():
    """Three classes, compared with scikit-learn"""
    rng = np.random.default_rng(1)
    y_true = list(rng.choice(["H", "D", "A"], 300, p=[0.45, 0.27, 0.28]))
    y_pred = [t if rng.random() < 0.5 else rng.choice(["H", "A"]) for t in y_true]
    check(y_true, y_pred, ["A", "D", "H"])

def test_zero_division():
    """A label never predicted, and one never seen"""
    check(["H", "H", "A"], ["H", "A", "A"], ["A", "D", "H"])
    assert prf(["H", "A"], ["H", "H"], ["A"]) == {"A": (0.0, 0.0, 0.0)}
:::

:::exercise int-leak Fix the leak
The starter is the pipeline from "Spot the bug": it reports high accuracy on pure noise. Fix `cv_accuracy(X, y)` so that feature selection happens **inside** cross-validation: build a pipeline of `SelectKBest(f_classif, k=20)` followed by `LogisticRegression(max_iter=1000)`, and return the mean of `cross_val_score` with `cv=StratifiedKFold(5, shuffle=True, random_state=0)`.

@@starter
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score

def cv_accuracy(X, y):
    X_best = SelectKBest(f_classif, k=20).fit_transform(X, y)
    scores = cross_val_score(LogisticRegression(max_iter=1000), X_best, y, cv=StratifiedKFold(5, shuffle=True, random_state=0))
    return float(scores.mean())

@@solution
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import make_pipeline

def cv_accuracy(X, y):
    model = make_pipeline(SelectKBest(f_classif, k=20), LogisticRegression(max_iter=1000))
    scores = cross_val_score(model, X, y, cv=StratifiedKFold(5, shuffle=True, random_state=0))
    return float(scores.mean())

@@tests
import math
import numpy as np
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import make_pipeline

rng = np.random.default_rng(0)
X = rng.normal(size=(100, 1000))
y = rng.integers(0, 2, 100)

def test_noise_is_not_learnable():
    """Pure noise should score near chance, not 85%"""
    assert cv_accuracy(X, y) < 0.7

def test_matches_reference():
    """Selection and model refitted inside every fold"""
    ref = cross_val_score(make_pipeline(SelectKBest(f_classif, k=20), LogisticRegression(max_iter=1000)),
                          X, y, cv=StratifiedKFold(5, shuffle=True, random_state=0)).mean()
    assert math.isclose(cv_accuracy(X, y), ref)

def test_real_signal_still_found():
    """Five informative features are still picked up"""
    X2 = X.copy()
    X2[:, :5] += 1.5 * y[:, None]
    assert cv_accuracy(X2, y) > 0.8
:::

:::exercise int-kmeans k-means from scratch
Another classic coding question. Write `kmeans(X, centres, n_iter=100)` without scikit-learn. `X` is an `(n, d)` array and `centres` an initial `(k, d)` array. Repeat: assign each point to its nearest centre (squared Euclidean distance; on a tie, the lower-numbered centre), then move each centre to the mean of its points (a centre with no points stays where it is). Stop when no assignment changes, or after `n_iter` rounds. Return `(centres, labels)`: the final centres as a float array and each point's cluster as an int array.

@@starter
import numpy as np

def kmeans(X, centres, n_iter=100):
    X = np.asarray(X, dtype=float)
    labels = np.zeros(len(X), dtype=int)
    return np.asarray(centres, dtype=float), labels

@@solution
import numpy as np

def kmeans(X, centres, n_iter=100):
    X = np.asarray(X, dtype=float)
    centres = np.array(centres, dtype=float)
    labels = None
    for _ in range(n_iter):
        distances = ((X[:, None, :] - centres[None, :, :]) ** 2).sum(axis=2)
        new_labels = distances.argmin(axis=1)
        if labels is not None and np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for j in range(len(centres)):
            if (labels == j).any():
                centres[j] = X[labels == j].mean(axis=0)
    return centres, labels.astype(int)

@@tests
import numpy as np
from sklearn.cluster import KMeans

def test_matches_sklearn_from_the_same_start():
    """Same answer as scikit-learn's Lloyd algorithm started from the same centres"""
    rng = np.random.default_rng(0)
    X = np.vstack([rng.normal(c, 0.6, (60, 2)) for c in [(0, 0), (4, 1), (1, 5)]])
    init = X[[0, 70, 150]]
    centres, labels = kmeans(X, init)
    ref = KMeans(3, init=init, n_init=1, algorithm="lloyd", tol=0).fit(X)
    assert np.allclose(centres, ref.cluster_centers_)
    assert np.array_equal(labels, ref.labels_)

def test_small_case():
    """Two obvious groups on a line"""
    centres, labels = kmeans([[0.0], [1.0], [10.0], [11.0]], [[0.0], [1.0]])
    assert labels.tolist() == [0, 0, 1, 1]
    assert np.allclose(centres, [[0.5], [10.5]])

def test_empty_cluster_stays_put():
    """A centre that wins no points doesn't move (and doesn't become NaN)"""
    centres, labels = kmeans([[0.0], [1.0]], [[0.5], [100.0]])
    assert labels.tolist() == [0, 0]
    assert np.allclose(centres, [[0.5], [100.0]])

def test_input_not_modified():
    """The initial centres array is left alone"""
    init = np.array([[0.0], [1.0]])
    kmeans([[0.0], [1.0], [10.0], [11.0]], init)
    assert init.tolist() == [[0.0], [1.0]]

@@hint
Distances for every point to every centre at once: `((X[:, None, :] - centres[None, :, :]) ** 2).sum(axis=2)`, then `argmin(axis=1)`. `argmin` picks the first (lowest-numbered) centre on a tie.
:::

:::quiz int-quiz Quick check
? An advert asks for "evaluation sets, retrieval, tool calling, prompt-injection defences and cost tracking". Which role is it?
- [x] LLM / AI engineer
- [ ] Embedded software engineer
- [ ] Data analyst
> Phase 9's skills, applied to products built on language models.

? A job advert asks for "deploying models, CI/CD, Docker and monitoring". Which role is it?
- [x] ML engineer
- [ ] Data analyst
- [ ] Research scientist
> ML engineers build and run models in products.

? In a system design interview, what should you do first?
- [x] Clarify the goal, users, constraints and how success is measured
- [ ] Name the most advanced model you know
- [ ] Start writing code
> Interviewers want to see that you understand the problem before solving it.

? Feature scaling was fitted on the whole dataset before cross-validation. Why is that a problem?
- [x] Information from the validation folds leaks into training, so scores are optimistic
- [ ] Scaling makes models slower
- [ ] It isn't a problem for any model
> Every step that learns from data belongs inside the cross-validation loop: use a pipeline.

? What makes a project description on a CV strong?
- [x] What you built, how you evaluated it, and the honest result, with a link
- [ ] A long list of libraries
- [ ] Claims of 99% accuracy
> Show judgment and evidence, not keywords.
:::
