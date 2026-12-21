# PyPath depth audit: machine-learning, applied-ml, deep-learning, capstone, meme-coin-trading, notebooks/src

Scope read in full: 58 lessons and 6 notebook sources. Paths are relative to `/Users/mac/Documents/Projects/sites/python-course-depth-audit/content/` unless they start with `notebooks/`.

How things were checked: about 45 lesson cells re-run in the repo's venv (scikit-learn 1.8, pandas 3.0.2), 9 cells of prose claims re-run for DL and Rust (`rustc`), four extra experiments, and primary docs where possible. PyTorch isn't installed, so **no notebook was executed**; notebook accuracy figures (89.4%, 91.5%, 93.2%, LSTM RMSE 2.24) are unverified. Nearly every numeric claim in the prose that I re-ran matched its cell.

Overall: the evaluation discipline (leakage, walk-forward, calibration, luck tests, honest reporting) is well above most courses. Breadth is the problem. A finisher is strong on small tabular and sports problems and would be exposed on fraud, demand forecasting, LLM products and production MLOps.

---

## 1. Errors, by severity

### High: teaches a wrong conclusion

**E1. PSI drift check fires on noise.** `capstone/04-capstone-operating-the-system.md:114` (`if psi_value > 0.25`), `:118` (`reference = log.loc[:99, "pH"]`), `:122` (`[-100:]`), interpreted at `:131` "What moved is the reference".
With 100 reference rows, 100 current rows and 10 bins, *identical* distributions give a mean PSI of 0.19; 85% of runs exceed 0.1 and 21% exceed 0.25 (1,500 simulations). At 380 vs 380 the mean is 0.05 and none exceeded 0.25. The March alert (0.35) is therefore weak evidence, and "choose a reference deliberately" misses the main cause. `applied-ml/08-experiments-and-monitoring.md:185` gives the 0.1/0.25 rule with no sample-size caveat, as does the quiz at `applied-ml/11-checkpoint.md:75`.
Fix: teach expected PSI under no drift, roughly (bins − 1)(1/n_ref + 1/n_cur); use fewer bins, bigger windows, or a threshold from resampling the reference.

**E2. The "untouched" test season has been used many times.** `applied-ml/10-project-value-betting-backtester.md:277` "**2024-25 is the test**, run once" and `:358` "the untouched 2024-25". Lesson 6 already backtested nearly the same strategy on 2024-25 and reported 11% ROI (`applied-ml/06-value-betting-and-backtesting.md:85-100`), and showed its >10% edge bets lost 21%. The season is also scored in `machine-learning/12`, `applied-ml/03`, `04`, `05`, `deep-learning/12`, and `capstone/03`, `04`, `06`. `capstone/03:183` ("rules fixed in advance") and the README template at `capstone/06:42` inherit the claim.
This is the exact mistake the course warns against. Fix: generate a new synthetic season (2025-26) used only in the applied-ml project and the capstone, or say plainly that 2024-25 is no longer a clean test. (For the record, xi = 0.004 also wins on 2023-24: 1.0748 vs 1.0812 for xi = 0, so that choice holds.)

**E3. Feature selection on the test season.** `applied-ml/03-ratings-and-features.md:133` says compare "walk-forward (or validation) log loss", then the cell at `:158-162` compares feature sets on 2024-25 and prints "test log loss". The spread is 1.0511 to 1.0524, far inside noise, yet `:165` concludes "Goal difference usually carries more information". The cell also builds an unused `Market` column (`:155`). Fix: score on 2023-24, add a paired-bootstrap interval, and soften the conclusion.

**E4. The time-shift test is stated as proof of leakage.** `applied-ml/02-data-leakage.md:85` "If performance collapses when it's moved to strictly-past data, it was leaking", repeated in the quiz at `:160-164`. A legitimate, fast-decaying signal behaves the same: a feature known before the outcome scored 0.747, and 0.494 lagged one period, with no leak. Fix: "treat a collapse as a prompt to check the timestamp".

### Medium: factually wrong, outdated, or contradicted by the code

**E5.** `machine-learning/05-overfitting-and-cross-validation.md:41` "it threads through every training point". Degree 15 has 16 coefficients for 20 points: training RMSE 0.127, largest miss 0.355. Say "it chases nearly every point", or use 16 points or fewer.

**E6. Stale cross-references** (lessons were inserted later):
| Where | Says | Should be |
|---|---|---|
| `machine-learning/01:29` | deploy and monitor "(Phases 8 and 9)" | Phases 6, 8 and 14 (Phase 9 is Rust) |
| `capstone/03:291` | report template "from lesson 5" | lesson 6 |
| `capstone/06:92` | paired bootstrap "from the last lesson" | lesson 4 (part 2) |
| `capstone/08:72`, `:131` | portfolio "Lesson 5" | lesson 6 |
| `capstone/08:132` | Kaggle "(lesson 6)" | lesson 7 |
| `notebooks/src/07-09-sequences-and-transformers.py:4` | lesson 9 | lesson 10 |
| `notebooks/src/07-10-tabular-deep-learning.py:4` | lesson 10 | lesson 12 |
| `notebooks/src/07-11-project-image-classifier.py:4` | lesson 11 | lesson 13 |

New lessons will break more of these. Refer to lessons by linked title, and add a check to the validator. The `.ipynb` files must be rebuilt.

**E7. RAG chunks get silently truncated.** `deep-learning/11-embeddings-search-and-rag.md:92` uses `all-MiniLM-L6-v2` and `:115` recommends chunks "of a few hundred words". The model card says input over 256 word pieces is truncated, so the tail of such a chunk is never embedded. Fix: size chunks in tokens against `model.max_seq_length`, and show the check.

**E8. Weight decay is described but never used.** `deep-learning/04-training-deep-networks.md:115` "(with dropout and weight decay, used later)". Every call leaves `l2=0.0`. Also `:225` says the gradient term is 2λw while `backward` adds `l2 * W`; and L2 added to Adam's gradient isn't decoupled weight decay, which the course only mentions at `deep-learning/13:67`. Fix: run an L2 comparison, align the formula, and introduce AdamW here.

**E9. Tabular deep-learning advice is dated.** `deep-learning/12-deep-learning-vs-boosting.md:13-16` rests on a 2022 benchmark, and `:118` says only try a neural network with "lots of data". Tabular foundation models reversed the small-data case: the TabPFN-2.5 paper (arXiv 2511.08667) reports a 100% win rate for its defaults against default XGBoost on small and medium classification datasets, and "substantially outperforming tuned tree-based models" on TabArena. Those are the authors' own numbers. Boosting is still the right first model for cost, latency and simplicity. Add a section and a Colab comparison; check licence terms before recommending commercial use.

**E10. Exchange costs are incomplete.** `applied-ml/06-value-betting-and-backtesting.md:262` says exchanges like Betfair only "charge commission on winnings". Betfair also charges its most profitable customers an extra fee: the Expert Fee replaced the Premium Charge on 6 January 2025 (Racing Post). Reported tiers of 20% and 40% come from a secondary source and are unverified. This matters because it hits exactly the reader who succeeds.

**E11. GitHub Actions versions.** `capstone/02-data-pipelines.md:167-168` and `capstone/06-presenting-your-work.md:192` pin `actions/checkout@v4` and `setup-python@v5`, which are Node 20 actions. GitHub's changelog of 24 September 2026 says Node 20 is no longer available on runners and tells workflow authors to move to Node 24 versions. Whether v4 now fails or only warns is unverified. Bump all actions to current majors and add a note on when scheduled workflows get disabled.

**E12. Same-day bets are compounded as if sequential.** `applied-ml/06:45` "decide using only what you knew then, settle the bet, update the bankroll"; same loop in `applied-ml/10:305-312`. Up to 8 bets fall on one date, so later stakes use results not yet known. Settling per day moves full Kelly on 2024-25 from 84.0 to 80.8 and on 2023-24 from 109.7 to 103.9; quarter Kelly barely moves. Full Kelly also stakes up to 43% of the bankroll in one day. Fix: size all of a day's bets from the morning bankroll and cap daily exposure.

**E13. A leaking feature offered as good practice.** `machine-learning/09-pipelines-and-feature-engineering.md:85` lists "price per m²" as a ratio feature in a lesson that predicts price. Use rooms per m², or make it a "spot the leak" example.

**E14. "Frozen" ResNet isn't fully frozen.** `deep-learning/08-convolutional-networks.md:141,151-153` and `notebooks/src/07-08-cnns.py:96,197-199`. `requires_grad = False` stops weight updates, but `fit` calls `model.train()`, and BatchNorm keeps updating its running statistics in training mode (PyTorch docs). Not executed here. Put the frozen body's BatchNorm layers in `eval()`, or explain the effect.

**E15. Meme coin risk checklist misses Token-2022 powers.** `meme-coin-trading/04-on-chain-risk-signals.md:13-20`, the `RedFlag` enum at `:97-104`, and the checkpoint filter at `10-checkpoint.md:180`. Solana's docs say a *permanent delegate* "can transfer or burn tokens from every token account for the mint", so a token can pass both the mint and freeze checks and still be taken from holders. Transfer fees, transfer hooks and default-frozen accounts matter too. Add flags for these.

**E16. Retiring API.** `meme-coin-trading/08-going-live-safely.md:44` calls `lite-api.jup.ag`. Jupiter's migration page says it is being phased out in favour of `api.jup.ag`, which needs an `x-api-key`; dates have moved, and a v2 swap API exists. The lesson's "check the docs" caveat helps, but the sample should be updated.

**E17. One-sided comparison.** `meme-coin-trading/05-rug-pull-classifier.md:372` says the model beats the checklist on precision "by a wide margin" (0.84 vs 0.55). It omits that recall is *lower* (0.63 vs 0.69), though missing a rug is the costly error. Compare at equal recall.

### Low
- `capstone/08:68` maps "groupby, joins, window functions" to Phase 3; SQL window functions aren't taught in Phases 2, 3 or 8.
- `deep-learning/13:71` puts the one-cycle peak "around epoch 2"; with `pct_start=0.3` and 12 epochs it is 3.6 epochs in (the rate is already 94% of peak by the end of epoch 2).
- `deep-learning/07:45` `HousesDataset` returns unscaled features, against `deep-learning/02:118` "Always scale inputs".
- `capstone/01:63` "gives the August fixtures a rating computed in September": true of only one of the two.
- `machine-learning/13:20` has a nonsense distractor ("Too little regularisation is impossible").
- `machine-learning/07:119` marks XGBoost and LightGBM `static`. The Pyodide 314.0.7 lock file includes xgboost 2.1.4 and lightgbm 4.6.0, so this could probably be a live cell (not tested in the site's worker).

---

## 2. Topic probe: confirmed or corrected

| Topic | Finding | Priority |
|---|---|---|
| Imbalanced data | Only a one-line interview answer (`capstone/08:84`) and a remark in the elective. Class weights, resampling and PR curves are never taught | Must |
| SHAP | Absent. Permutation importance **is** taught; PDP/ICE aren't | Must |
| Anomaly detection | One word in a table, yet `capstone/05:17` proposes it as a project | Must |
| ARIMA, exponential smoothing | Absent as forecasting. EWMA is taught only as a feature | Must |
| LLM agents, tool use, MCP | Absent | Must |
| LLM evaluation | One paragraph in RAG (recall@k is well done) | Must |
| LoRA/QLoRA | Absent. Full fine-tuning of DistilBERT is taught | Must |
| KV cache, serving | Absent | Must |
| CI/CD, registry, canary, skew | Champion/challenger, shadow mode, MLflow and point-in-time joins **are** taught; automated release isn't | Must |
| Conformal, quantile regression | Absent ("quantile" is only binning) | Should, high |
| Mixed precision, distributed training | Absent ("distributed" is the statistical sense) | Should |
| Causal inference | Two warnings and a careers row | Should |
| A/B testing | Name only; covered by the other auditor's lesson | Should: build on it |
| Recommenders | Absent | Should |
| Clustering beyond k-means | Absent | Should |
| Optuna | Absent; random search taught | Should (a section) |
| Naive Bayes | Used once in a calibration plot, never explained. kNN and SVM get one sentence each | Should (a section) |
| Bayesian methods | Bayes' theorem in Phase 4 only; other auditor's lesson | Should: build on it |
| Kubernetes, Terraform, feature stores | Careers row or nothing | Should: awareness level |
| Prometheus/OpenTelemetry | Absent; other auditor's observability lesson | Should: build on it |
| Autoencoders, diffusion, RL | Absent apart from an RL table row | Nice |

Also missing and not on the list: **target encoding** (warned about, never shown), **multi-label problems**, **label quality**, **training/serving skew** beyond a careers row, **gradient clipping**, **text generation**.

---

## 3. Phase by phase

### Phase 5: machine-learning
**Verdict: good foundations, not job-ready alone.** Can build a leak-free scikit-learn pipeline, choose a metric, tune and compare honestly. Cannot handle a 1% positive rate, explain one prediction to a customer or regulator, segment messy data, or detect anomalies. Lessons are the shortest in scope (1,100 to 1,750 words including code and tests).

Already good enough: 01, 05, 10, and the project's conclusions.

Deepen:
- **02**: confidence intervals for coefficients (statsmodels is in Pyodide), multicollinearity and VIF, Poisson/Gamma GLMs for claims and counts, quantile loss. Mention that `exp` of a log model predicts the median, not the mean (bias is only +£128 here, but matters on skewed data).
- **04**: PR curve and average precision, threshold chosen from a cost matrix with `TunedThresholdClassifierCV`, macro vs micro averaging, confidence interval for a metric.
- **06**: a split chosen by hand with Gini, out-of-bag score, Extra Trees.
- **07**: log-loss boosting from scratch, live XGBoost/LightGBM with early stopping, monotonic constraints, quantile objective.
- **08**: cluster stability, profiling segments, scree plot, PCA loadings; build PCA on the other auditor's SVD lesson. HDBSCAN is in scikit-learn.
- **09**: `TargetEncoder`, missing indicators, high-cardinality categories, cyclical dates, custom transformers.
- **10**: Optuna (static locally), successive halving, `skops` as the safer save format.
- **11**: character n-grams, multi-label tickets, explain kNN, SVM and naive Bayes properly. Test accuracy is 1.000 on templated reviews, so replace the data.

### Phase 6: applied-ml
**Verdict: excellent on time-ordered validation and calibration; narrow in application.** Seven of eleven lessons are betting or trading. Can run an honest backtest. Cannot forecast demand for 500 products, attach an interval to a forecast, or estimate the effect of an intervention.

Already good enough: 05 (calibration), 07 (an honest null result), 09 (responsible ML).

Deepen:
- **01**: purging vs embargo, panel splits (time and group together).
- **02**: a full leakage hunt in a churn table; a duplicates check.
- **06**: E10 and E12.
- **08**: E1; schema checks; delayed labels; MLflow registry with aliases; training/serving skew test.
- **09**: reject inference (only approved loans get labels), threshold adjustment trade-offs, adverse-action reasons.

### Phase 7: deep-learning
**Verdict: strong mechanics, thin on what employers now ask for.** From-scratch backprop, Adam and attention are excellent. Can fine-tune a CNN or DistilBERT and build a basic RAG prompt. Cannot generate text, explain a tokenizer, fine-tune an LLM on one GPU, build or evaluate an agent, or estimate serving cost.

Already good enough: 01, 02, 03, 05, 08 (apart from E14), 13.

Deepen:
- **04**: E8, gradient clipping, layer norm, GELU.
- **07**: `num_workers`, `pin_memory`, overfit-one-batch test, resuming from a checkpoint.
- **09**: mAP and non-maximum suppression, one-to-one matching (the `match_rate` exercise lets one box match several truths and ignores false positives), a detection or segmentation notebook.
- **10**: currently carries RNNs, attention, transformers and Hugging Face in one lesson. Split it (see DL-1). Note that many modern LLMs use rotary position embeddings rather than added encodings.
- **11**: E7, reranking, reciprocal rank fusion, MRR and nDCG, metadata filters, a labelled evaluation set, embedding model choice. It uses hand-made vectors only: add a Colab notebook with a real model.
- Lessons 09 and 11 have no notebook although their key code can't run in the browser.

### Phase 14: capstone
**Verdict: a good operating story, but one system, one domain, one table.** The replay, champion/challenger and interview lessons are strong. The learner assembles notebook cells rather than shipping a service: nothing gates a deployed system, and there's no non-sports option.

Deepen:
- **01**: worked designs for fraud (latency, delayed labels), support search and demand forecasting; capacity and cost estimates.
- **02**: data contracts, late data, backfills, a small Prefect or Dagster example; build on the DuckDB/Parquet lesson.
- **04**: E1; canary and rollback; retraining triggers with delayed labels.
- **08**: LLM interview questions; coding from scratch (k-means, decision stump) as exercises, since the text names them but doesn't set them.
- **09**: the exam has no imbalance, forecasting, explanation or LLM question; add after those lessons exist.

### Elective: meme-coin-trading
**Verdict: good enough; do not expand.** It is unusually honest, its risk warnings are appropriate, and I found no profit promise. Fix E15 to E17. One modelling limit worth stating: the pool is fixed at 30 SOL even after a 99% crash, so exit costs are understated. If effort is limited, spend it elsewhere.

### notebooks/src
Good quality with self-checks. Fix E6 and E14. No notebook covers embeddings, generation, LoRA, detection or training speed.

---

## 4. New lessons

"Pyodide" = runs live; "Colab" = needs a notebook; "static" = shown only. Renumbering files keeps slugs, and so progress keys, but see E6.

### Must-have

**ML-1 `imbalanced-data-and-costs`**, Phase 5 after 07. *Pyodide.* Why resampling before a split leaks; PR curve and average precision; class weights; how weights and undersampling distort probabilities, and correcting them; cost matrix to threshold; capacity-limited review ("top 200 a day"); precision at k; delayed fraud labels; SMOTE and its limits.
Exercises: expected-cost threshold; precision at k; prior correction; fix a pipeline that oversamples before CV.

**ML-2 `explaining-models`**, Phase 5 after 10. *Pyodide* (SHAP library static; it isn't in the lock file). Global vs local; PDP and ICE; Shapley values computed exactly for 4 features; TreeSHAP usage; correlated features; reason codes for a declined loan; explanations aren't causes; finding a leak with explanations.
Exercises: exact Shapley values that sum to prediction minus baseline; partial dependence by hand; top three reason codes.

**ML-3 `anomaly-detection`**, Phase 5 after 08. *Pyodide.* Robust z-scores; Isolation Forest; Local Outlier Factor; PCA reconstruction error; choosing a threshold without labels; alert budgets; point vs contextual vs collective anomalies; evaluating with few labels.
Exercises: rolling median/MAD detector; threshold for a false-alarm budget; time-to-detection.

**AP-1 `demand-forecasting`**, Phase 6 after 02. *Pyodide* (statsmodels). Trend, seasonality, decomposition; seasonal-naive baseline; Holt-Winters; stationarity and ARIMA/SARIMAX; boosting with lags; many series in one model; MASE, WAPE, bias; rolling-origin evaluation; holidays, promotions, stockouts; intermittent demand.
Exercises: seasonal-naive; MASE; rolling-origin splitter; lag features that respect the horizon.

**LLM-1 `transformers-from-scratch`**, Phase 7, split from lesson 10. *Pyodide* for BPE, sampling and KV cache in NumPy (tiktoken is in the lock file); *Colab* for training a small GPT. BPE tokenizer; pre-norm block; next-token loss and perplexity; temperature, top-k, top-p; positional encodings and RoPE; KV cache and why generation is fast; context length and cost.
Exercises: one BPE merge step; top-p filter; cached attention equals full attention; memory for a KV cache.

**LLM-2 `llm-apps-structured-output-and-tools`**, after Phase 8 (needs Pydantic, HTTP and async). *Pyodide* with a scripted fake model; live API static or Colab. Prompt structure; JSON schema output and validation; tool definitions; the agent loop; retries, timeouts, step and cost limits; human approval; MCP as a standard for tools; prompt injection and least privilege; when a workflow beats an agent.
Exercises: validate and repair output; run an agent loop with a step cap; block an unapproved refund; detect a repeated tool call.

**LLM-3 `evaluating-llm-systems`**, after LLM-2. *Pyodide.* Golden sets; exact, rubric and pairwise grading; LLM-as-judge and its biases; agreement with humans (Cohen's kappa); paired bootstrap on prompt versions; faithfulness; regression tests in CI; cost and latency percentiles; online feedback.
Exercises: kappa; position-bias check; release gate; groundedness of cited ids.

**LLM-4 `fine-tuning-with-lora`**, Phase 7 after 11. *Colab*, with a NumPy LoRA layer in *Pyodide*. When to prompt, retrieve or tune; dataset and chat templates; LoRA maths; QLoRA; loss masking; evaluation against the base model; merging adapters; licences.
Exercises: LoRA forward pass; trainable-parameter count; label mask; memory estimate.

**OPS-1 `shipping-models-safely`**, Phase 14 after 02. *Static* for YAML and cloud, *Pyodide* for the logic. CI for data, code and model; quality gates; registry and aliases; container build; shadow, canary, rollback; training/serving skew test; feature stores as a concept and when not to use one; Kubernetes and Terraform at reading level; cost. Build on the other auditor's observability and background-jobs lessons.
Exercises: promotion gate; canary decision; skew detector; rollback state machine.

**CAP-1 `capstone-business-track`**, Phase 14, an alternative to part 1. *Pyodide* for components, repo on the learner's machine. Choose fraud, demand or support automation; same bar as the football capstone: baseline, honest split, cost metric, API, monitoring, model card. A repo rubric with checks the learner can run.

### Should-have

- **AP-2 `prediction-intervals`**, Phase 6 after AP-1. *Pyodide.* Pinball loss, quantile boosting, split conformal and conformalised quantiles, coverage by group, what breaks under drift, newsvendor stock decisions. Exercises: pinball loss, conformal quantile, coverage check. Highest-value item in this tier.
- **AP-3 `causal-inference-for-decisions`**, Phase 6, after the other auditor's A/B lesson. *Pyodide.* Confounding and DAGs, adjustment, propensity weighting, difference-in-differences, uplift, when to refuse. Exercises: IPW estimate, DiD, spot the bad control.
- **ML-4 `recommenders-and-ranking`**, Phase 5 after 10. *Pyodide.* Popularity baseline, item similarity, matrix factorisation, implicit feedback, cold start, nDCG and recall@k, time split, two-stage retrieval, feedback loops. Exercises: nDCG, item-item top-k, one ALS step.
- **ML-5 `clustering-in-practice`**, Phase 5 after 08. *Pyodide.* DBSCAN/HDBSCAN, Gaussian mixtures and BIC, hierarchical, t-SNE/UMAP cautions, stability. Exercises: BIC choice, noise share, stability score.
- **DL-1 `training-faster-and-bigger`**, Phase 7 after 08. *Colab*, estimates in *Pyodide*. Mixed precision, gradient accumulation and clipping, `torch.compile`, profiling, DDP concepts, checkpoints. Exercises: memory estimate, accumulation equals a big batch.
- **DL-2 `serving-llms-and-models`**, after LLM-2. *Static* plus *Pyodide* simulation. Quantization, continuous batching, vLLM, time to first token vs throughput, caching, self-host vs API cost. Exercises: batching simulator, cost per 1,000 requests.

### Nice-to-have
- `bandits-and-reinforcement-learning` (Thompson sampling, a grid-world; *Pyodide*). Bandits are the useful half.
- `autoencoders-and-diffusion` (*Colab*).
- `survival-analysis` for churn and maintenance (*Pyodide*, from scratch).

**Suggested structure:** put LLM-2, LLM-3 and DL-2 in a new phase `llm-engineering` after the backend phase, because Pydantic and APIs come first. That shifts phase numbers 9 to 14, so apply it with the E6 fix. If that is too disruptive, append them to Phase 8.

**Build order:** E1 to E4 fixes → ML-1, AP-1, ML-2 → LLM-1, LLM-2, LLM-3 → OPS-1, CAP-1 → ML-3, LLM-4 → should-haves.

**Build on the other auditor's lessons:** maximum likelihood → `applied-ml/04` and logistic loss; SVD/PCA → ML-3, ML-4 and `machine-learning/08`; Bayesian inference → shrinkage for new teams, products and stores; A/B testing → AP-3 and canaries; DuckDB/Parquet → `capstone/02`; observability → OPS-1.

---

## 5. Real-world examples

The match dataset is used in 2 of 13 Phase 5 lessons (including the only project), 9 of 11 Phase 6 lessons and most of the capstone. All league data has the same 20 teams each season, so promotion and cold start never arise. Datasets are small and clean: 800 houses, 400 templated reviews (388 unique), scikit-learn's breast cancer data reused in 9 of the 13 Phase 5 lessons.

Keep football as one thread. Replace or add:

| Lesson | Now | Replace with | Data needed (synthetic, with a generator script and a note saying so) |
|---|---|---|---|
| ML 03, 04, ML-1 | breast cancer | Card fraud | `transactions.csv`: 40k rows, ~1% fraud, time, amount, merchant type, customer id, label date |
| ML 06, 07, ML-2 | breast cancer | Loan default with reason codes | `loans.csv`: 15k rows, missing values, categories, group column for audit |
| ML 08, ML-5 | 20 teams | Customer segments | `customers.csv`: 5k rows, recency, frequency, spend, skew, outliers |
| ML 11 | templated reviews | Support ticket routing | `tickets.csv`: 5k messy tickets, 8 topics, typos, multi-label, urgency |
| ML 12 | match prediction only | Second project: churn | `subscriptions.csv`: 10k customers, monthly snapshots, planted leaks |
| ML-3 | none | Pump predictive maintenance | `pump_sensors.csv`: 30 machines, vibration, temperature, failure dates |
| ML 02, AP-2 | house prices | Insurance claims or delivery time | `deliveries.csv`: distance, courier, weather, minutes, skewed |
| AP-1 | match form | Shop demand | `sales.csv` **already exists**, but covers only 2024, so extend to 3 years with promotions, holidays, stockouts |
| AP 02 | match leakage | Hospital readmission | `admissions.csv`: repeat patients, codes entered after discharge |
| AP 08 | PSI on odds | Fraud drift with labels 30 days late | fraud file plus a drifted period |
| DL 09 | 8×8 digits | Surface-defect images | small public defect dataset, licence checked, Colab |
| DL 11, LLM-2, LLM-3 | 8 help articles | 60-page policy manual, invoice extraction | `policies/` with near-duplicates and outdated pages, 150 labelled questions, `invoices.jsonl` |
| Capstone | value bets | Fraud, demand or support track | from the files above |

---

## 6. Prerequisite problems

1. `machine-learning/08` uses PCA with no eigenvectors or SVD anywhere before it. Resolved if the other auditor's lesson lands in Phase 4.
2. `machine-learning/04:116` uses `GaussianNB` unexplained; `:67` and `:113` use trees and forests before lesson 6.
3. `applied-ml/04:149` relies on maximum likelihood, not taught before.
4. `capstone/05:17` proposes anomaly detection, never taught.
5. `capstone/08:84` expects class weights, resampling and PR AUC; `:68` expects window functions; `:100` expects A/B tests. None are taught.
6. `deep-learning/11:159` calls an API with a key from the environment before HTTP, secrets and environment variables (Phase 8).
7. `deep-learning/07:120` names learning-rate warm-up and `deep-learning/10:187` names prompting without showing either.
8. `machine-learning/03:69` explains regularisation and overfitting two lessons early; acceptable, but the forward link should say so.

---

## 7. Not verified
Notebook results; whether `checkout@v4` fails today; Betfair's exact tiers; the current Jupiter cut-off date; TabPFN figures beyond the authors' paper; XGBoost and LightGBM inside the site's own worker.
