# Python + backend depth audit

Scope: `content/python-foundations` (14 files), `professional-python` (10), `data-analysis` (10), `math-for-ml` (9), `backend` (10), read in full, plus every tracked source file in `backend/`. Nothing in the repo was changed.

**Evidence labels.** `[ran]` = reproduced with the repo's `.venv` (numpy 2.4.6, pandas 3.0.2, FastAPI 0.136.3, bcrypt 5.0.0, SQLAlchemy 2.0.59) or a scratch copy of `backend/`. `[docs]` = checked in primary documentation. `[read]` = follows directly from the quoted text or code. `[unverified]` = my knowledge, not tested.

**Overall.** The basics are clear, the code mostly works and the attitude to evidence (leakage, multiple testing, "you probably didn't beat the market") is excellent. The five phases produce a solid junior, not a practising expert. The weak layer is everything that appears when software meets scale, concurrency, other people and production databases. The companion project's 13 tests pass `[ran]`.

---

## A. Errors and bad practice

### A1. High: teaches something wrong, unsafe or broken

| # | Where | Quote | Problem | Correction |
|---|---|---|---|---|
| 1 | `backend/05-authentication-and-security.md:239` (code `:217`) | "The login returns the same error for an unknown email and a wrong password, so attackers can't use it to discover which emails have accounts." | False for this code. `user is None or not verify_password(...)` skips bcrypt for unknown emails. `[ran]` 63.5 ms for a known email, 0.0 ms for an unknown one. | Always verify against a constant dummy hash. Add the timing test as a teaching cell. |
| 2 | `backend/08-deployment.md:14,23` vs `backend/app/config.py:15-18` | "In the companion project... `api_key_hashes: str  # required: startup fails if it's missing`" | The real project has a default that accepts the published key `dev-key`. `[ran]` with no configuration `dev-key` gets 200. `vercel.json` deploys this service with the site, and the root README's Vercel steps (`README.md:223-231`) never mention `API_KEY_HASHES`. | Make the setting required, and put the dev hash in `.env.example` only (it is already there). Update `09:573` (`docker run` without a key), which relies on the default. |
| 3 | `backend/08-deployment.md:170` | `USER appuser                                   # don't run as root` | Dockerfiles have no trailing comments: "A `#` marker anywhere else in a line is treated as an argument" `[docs]`. The text becomes part of the user name. It is presented as "the companion project's `Dockerfile`", but the real file has comments on their own lines. I did not build it. | Copy the real file. (The trailing comment on `RUN` at `:167` is harmless because the shell strips it.) |
| 4 | `backend/04-databases-sql-sqlalchemy.md:10`, code `:58`, `:63`, solution `:248` | "The same SQL works on PostgreSQL" | It doesn't. `SUM(FTR = 'H')` needs `sum(boolean)`, which PostgreSQL lacks, and `HAVING won >= 10` uses an output alias, which PostgreSQL forbids in HAVING `[docs]`. | Teach `COUNT(*) FILTER (WHERE ...)` or `SUM(CASE WHEN ... THEN 1 ELSE 0 END)` and `HAVING COUNT(...) >= 10`. Say which parts are dialect-specific, including `?` vs `%s` placeholders. |
| 5 | `backend/02-fastapi-fundamentals.md:164` (with DELETE at `:168`) | `note_id = len(notes) + 1` | Overwrites data. `[ran]` create, create, delete 1, create: the third note gets id 2 and replaces note 2. | Use a counter (`itertools.count(1)`), as `10-checkpoint.md:113` does. |
| 6 | `professional-python/05-decorators-and-context-managers.md:206,215` | `return True  # True swallows the exception` / "Database libraries use exactly this pattern" | They roll back and **re-raise**. `[ran]` the lesson's class silently swallows a `NameError`; `sqlite3`'s connection context manager re-raises. It also contradicts Phase 1's rule about hiding bugs. | Return `False`/`None`, wrap the demo in `try/except`, and explain when swallowing is right. |
| 7 | `professional-python/02-classes-and-objects.md:127-128` | `a.update(b, 1)` then `b.update(a, 0)` | The second call uses A's already-updated rating. `[ran]` prints 1510.0 and 1490.3; the total is no longer 3000. The exercise at `:297` says to use ratings "from **before** the match". | Compute both expected scores first, or use one `play(a, b, score)` function. |
| 8 | `data-analysis/07-time-series.md:104`, exercise `:201`, `:219`, test `:249` | `(fx["Return"].shift(-1) > 0).astype(int)` | The last row has no next day. `NaN > 0` is False, so it is labelled 0 ("down") `[ran]`. That invents a label in the lesson about honest targets, and the test enforces it. | Keep it missing (`.where(next_ret.notna())`) and drop that row before training. |
| 9 | `math-for-ml/08-project-first-match-model.md:364` vs `:457` | "you're **not allowed to use that**" / `st = 1 + 0.5 * (...)` | Validation chose shrinkage 0. The betting cell then uses 0.5, the setting the lesson says only the test season favours. `[ran]` ROI -1.1%, p 0.31 at 0.5; -6.4%, p 0.55 at 0. | Use the validated setting, or label the cell as a deliberate what-if. |
| 10 | `data-analysis/10-checkpoint.md:173-174`, solution `:191-192` | Vol is shifted "so each day only uses past data", then compared with "its overall median" | The full-sample median uses the future. `[ran]` about 5% of labels change with a past-only median. | Use `expanding().median()`, or state that the regimes are descriptive only. |

### A2. Medium

| # | Where | Problem and correction |
|---|---|---|
| 11 | `python-foundations/01-welcome.md:8` "nine phases" | `curriculum.ts` has 14 phases `[read]`. |
| 12 | `backend/03-pydantic-validation.md:198` "Lesson 6 covers hashing passwords properly" | It is lesson 5; lesson 6 is testing `[read]`. |
| 13 | `backend/05-...md:39` vs `:193-195` | Says to cap password length because recent bcrypt raises on more than 72 bytes, then `Login` has no cap. `[ran]` bcrypt 5 raises `ValueError`, so a long password becomes a 500. Add `Field(max_length=72)` plus a byte-length check (72 characters can exceed 72 bytes). |
| 14 | `backend/01-...md:59` and `10-checkpoint.md:17-21` (GET "must not change anything") vs `07-...md:146-149`, `09-...md:18,312-316`, `backend/app/routers/predictions.py:47-57` | `GET /predictions` inserts a database row. Logging can be defended as incidental, but here the log is a product feature with its own endpoint, and any cache or prefetch corrupts it. Use `POST /predictions`, or explain "safe" methods properly. |
| 15 | `backend/04-...md:35` constraints "the database enforces for you" | SQLite ignores foreign keys unless `PRAGMA foreign_keys=ON`. `[ran]` it accepted a row pointing at id 999. The lesson never says so although its ORM example relies on `ForeignKey`. |
| 16 | `backend/04-...md:213-217` | Check-then-insert race: two concurrent requests both pass the check, and the loser gets an uncaught `IntegrityError` (500). Catch it, roll back and return 409. `IntegrityError` appears nowhere in the course. |
| 17 | `backend/04-...md:107` parameters "prevent it completely" | Only for values. Column names and sort direction can't be parameters; allow-list them. |
| 18 | `backend/04-...md:172-230` | A synchronous SQLAlchemy `Session` inside `async def` blocks the event loop. Lesson 07:185 warns only about CPU-bound work; the real reason surfaces at 09:578. Say it here and show plain `def` or `AsyncSession`. |
| 19 | `backend/08-...md:215` "AWS App Runner... scale to zero" | App Runner closed to new customers on 30 April 2026 and bills provisioned memory while idle `[docs]`. Replace with ECS Express Mode (AWS's suggestion) or drop it. |
| 20 | `backend/07-...md:206` TorchServe | Archived on 7 August 2025, "Limited Maintenance", no security patches (found through search results for the PyTorch docs and repo). Suggest vLLM, Triton, BentoML, LitServe or ONNX Runtime. |
| 21 | `backend/08-...md:193` `depends_on: [db]` | Waits for the container to start, not for Postgres to accept connections, and the app creates tables at startup. Add a `pg_isready` healthcheck and `condition: service_healthy`. `[unverified here]` |
| 22 | `data-analysis/06-groupby-merge-reshape.md:118`, quiz `:349-353` "The key appears more than once in both tables" | Duplicates in the right table alone are enough. `[ran]` a 2-row left merge returned 3 rows. The Phase 3 checkpoint (`10:35-39`) gives the correct cause, so the two quizzes disagree. |
| 23 | `math-for-ml/04-sampling-and-simulation.md:136` "a 3% edge" | p = 0.53 at odds 2.0 is a **6%** edge (EV +0.06) `[ran]`. Lesson 05:76 correctly calls 51% a 2% edge. Say too that the 5% stake is close to full Kelly (6%). |
| 24 | `math-for-ml/02-distributions.md:125`, `04-...md:45` | The CLT is stated as holding "whatever the shape". It needs finite variance: `[ran]` averages of Cauchy samples do not tighten from n = 10 to 1,000. It matters because the next box is about fat tails. |
| 25 | `math-for-ml/05-hypothesis-testing.md:182,204` | The permutation p-value can be exactly 0 `[ran]`. Use `(count + 1) / (n_perm + 1)`. |
| 26 | `math-for-ml/04-...md:145-160` | The Wald interval is taught with no limits. `[ran]` for 10 out of 10 it is [1, 1]; Wilson gives [0.72, 1]. Teach Wilson. |
| 27 | `math-for-ml/06-linear-algebra.md:129-156,200-215` | Solving the normal equation is given as the method, and "In Phase 5, scikit-learn does this". Forming XᵀX squares the condition number. `[ran]` coefficient error 0.8 against 6e-9 for `lstsq`; duplicate columns raise `LinAlgError`. Recommend `np.linalg.lstsq`; scikit-learn uses a least-squares solver, not this formula `[unverified in source]`. |
| 28 | `professional-python/06-type-hints-and-clean-code.md:233,247` | The annotated solution fails mypy: `max(quotes, key=quotes.get)` gives `[arg-type]` `[ran]`. Use `key=lambda k: quotes[k]`. Phase 1 uses the same idiom (13:329), but this is the type-checking lesson. |
| 29 | `professional-python/03-dataclasses-and-inheritance.md:192-224` | `Money.amount: float` contradicts Phase 1 lesson 3 (`:106`). `[ran]` three 0.1s do not equal 0.3. Use `Decimal` or integer pence. Stakes are floats/`REAL` across the backend too. |
| 30 | `professional-python/05-...md:94-124` | The retry decorator is "the kind you'd put around a flaky web request" but has no delay, backoff or jitter, no idempotency warning, and drops the original error (`__cause__` and `__context__` are None `[ran]`). |
| 31 | `professional-python/01-your-python-setup.md:65,77-80` | pytest is added as a runtime dependency; lesson 07:45 correctly uses `--dev`. |
| 32 | `rust-for-ml/07-python-and-rust-with-pyo3.md:145` "Phase 2's `cProfile`" | Phase 2 never mentions cProfile. Fixed by new lesson P5. |
| 33 | `backend/app/main.py:38` | The CORS origin is hard-coded to localhost, against the lesson's own configuration rule, so any deployed front end on another origin is blocked. Make it a setting. |
| 34 | `backend/app/db.py:52-56` | Handles two workers racing on `create_all` by catching `OperationalError`. That suits SQLite; PostgreSQL raises a different error class for this race `[unverified]`. Migrations remove the problem. |
| 35 | Root `README.md:225-226` with `backend/requirements.txt` | If Vercel's `DATABASE_URL` reaches the backend service, startup fails: no Postgres driver is installed and SQLAlchemy rejects `postgres://` URLs `[ran]`. Whether the variable is shared between services is `[unverified]`; worth checking on the live deployment. |

### A3. Low

- `python-foundations/04-strings.md:166`: the test calls `"Fairhaven Fc"` "a clean name", but the dataset has `Fairhaven FC` and `Queensbury FC`. `.title()` breaks both, and also gives `O'Neil'S` `[ran]`. Phase 3 lesson 5 repeats the approach on people's names. Mention the limits.
- `python-foundations/12-files-and-modules.md:99`: `print(open("table.csv").read())` breaks the "Always use `with`" rule at `:27`. The lesson never passes `encoding="utf-8"` and reads CSVs without `newline=""`.
- `python-foundations/03-numbers-and-math.md:99` "never compare floats with `==`", and `professional-python/07:102`, while the same lessons' tests do so (`07:28,31,71`). Say "never after arithmetic that should only be approximately equal".
- `python-foundations/03:84`: `math.log(1000, 10)` gives 2.9999999999999996 `[ran]`; show `math.log10`.
- `backend/02:46`: "becomes a 500 error". In the runner, `ASGITransport` re-raises, so the learner sees an `IndexError` traceback `[ran]`. Also `/teams/-1` returns the last team.
- `backend/05:411` (exercise): `compare_digest` raises `TypeError`, not `ValueError`, for a non-ASCII token `[ran]`; compare bytes.
- `math-for-ml/02:39` "a genuine 55% edge" should be "a 55% win rate" (a 10% edge).
- `math-for-ml/07:3` "trains almost every ML model": not trees, forests or closed-form models. The sigmoid at `:155` overflows for large negative inputs `[ran]`.
- `backend/app/db.py:24`: SQLite drops the time zone, so `created_at` is returned without an offset `[ran]`.
- `backend/requirements.txt`: test packages go into the production image, and wildcard pins are not a lock file, although Phase 2 teaches `uv.lock`.
- `curriculum.ts:701` "You already know Docker": not taught to a from-zero learner.
- CI examples (`professional-python/08:141-142`, `backend/06:241-242`) pin older action majors. checkout v6 exists; I did not confirm the current majors for the others.

Checked and **correct**: the calibration figures (45.7% vs 43.5%, z = 1.5), the 28% of gamblers ahead, the shrinkage story, the 580/1000 p-value, the bootstrap example, the 15,000-bet sample size. Fly.io's "generous free allowance" is fair (currently $5 of usage a month with a card on file).

---

## B. The text probe, confirmed or corrected

| Topic | Result in scope | Matters? |
|---|---|---|
| heapq, bisect | Confirmed absent from the whole course | Must |
| Big-O | Absent by name. The idea appears informally (set vs list, `foundations/09:163,308`; nested loops, `08:160`) | Must |
| threading, multiprocessing, GIL | Absent as a topic. A thread pool is mentioned at `backend/07:185`; the GIL only in the Rust phases | Must |
| asyncio | **Corrected**: `async`/`await` is used in every backend lesson but never explained; no `gather`, tasks, timeouts or cancellation | Must |
| Metaclasses, descriptors, `__slots__` | Confirmed absent | Should (descriptors), nice (metaclasses) |
| `abstractmethod` | Confirmed absent; bases use `raise NotImplementedError`, though `Protocol` is taught (`professional/06:89`) | Should |
| Profiling | Confirmed absent; only `perf_counter` timing | Must |
| Property-based testing | Named as an idea ("Properties", `professional/07:146`), no tool | Should |
| Mocking, monkeypatch | Also missing. Only FastAPI `dependency_overrides` | Must |
| SQL window functions, CTEs, LEFT JOIN | Absent. The careers lesson tells learners to know window functions (`capstone/08:35,68`) | Must |
| EXPLAIN, indexes | Absent from lessons; `index=True` appears unexplained in `backend/app/db.py` | Must |
| Isolation, locks, deadlocks | Absent; "transaction" gets two sentences (`backend/04:37,170`) | Must |
| N+1 | Absent, and the lazy loop at `backend/04:153-154` is an N+1 the lesson doesn't point out | Must |
| Redis, caching | Absent apart from `lru_cache` | Must |
| Rate limiting | One checklist bullet (`backend/05:248`) | Must |
| Alembic | Two mentions, no teaching | Must |
| WebSockets, SSE, streaming | Absent | Should |
| OpenTelemetry, Prometheus | Absent; Sentry gets one line (`08:224`) | Must |
| Web scraping | Absent, and so is **calling any external HTTP API** | Must (API clients), should (scraping) |
| Parquet, DuckDB | Absent; Polars appears only in the Rust phase | Must |
| Eigenvectors, SVD | Absent, though PCA is taught as a black box (`machine-learning/08:81`) | Must |
| Bayesian inference, MCMC | **Corrected**: Bayes' theorem is taught well (`math/01:72`); inference (priors, posteriors, intervals) is absent | Must (inference), nice (MCMC) |
| Maximum likelihood | One sentence in `applied-ml/04:149` | Must |
| Recursion | Used but never taught (`fib`, `professional/05:133`) | Must |
| Git | **Corrected**: only `init`, `add`, `commit` have commands; no branch, merge, conflict or pull request | Must |

Also missing: A/B testing and power for business metrics, webhooks and idempotency keys, object-level authorisation, `Decimal`, time zones, the debugger (`breakpoint()`), generics and `TypedDict`, `raise ... from`, NumPy vs pandas `ddof`.

---

## C. Phase by phase

### Phase 1: Python Foundations

**Verdict: good enough as a beginner phase; keep its shape.** A finisher can write 50-100 line scripts, use the core collections, handle errors and process CSV/JSON. They can't write a recursive function, reason about cost, handle real dates or encodings, use a debugger or automate files.

**Extend**
- 04 strings: repetition (`"ab" * 3`), `removeprefix`, limits of `.title()`, Unicode in one paragraph.
- 08 loops: `while True` with `break`, input-validation loop, `for/else` briefly.
- 09 dicts: hashable (not just "immutable"), `setdefault`/`defaultdict` side by side.
- 11 errors: custom exceptions, `raise ... from err`, a `breakpoint()` walkthrough (static) and reading a real multi-file traceback.
- 12 files: `encoding="utf-8"`, `newline=""`, `pathlib` (move the intro from Phase 2), `datetime` parsing, writing safely through a temporary file.

**Prerequisites**: the checkpoint's first question needs string repetition, never taught (`14:13-22`). Loops in 04 and dicts in 08 are used early but flagged, which is fine.

**Examples**: most exercises are football or odds, and the only project is betting. Offer a second project, *invoice reconciler*: match a bank export to invoices, flag unpaid, duplicate and mismatched. Data: `invoices.csv` (id, customer, issued, due, amount_pence), `bank.csv` (date, reference, amount_pence), about 200 rows with deliberate errors.

### Phase 2: Professional Python

**Verdict: the best-written phase and the biggest depth gap.** Finishers can build a small, typed, tested package. They can't choose an algorithm, speed up slow code, do two things at once, test code that touches a network, consume an API or work on a shared repository. "You now write Python the way professionals do" (`10:317`) is not yet true.

**Extend**
- 03: `ABC`/`abstractmethod`, `__hash__` with `__eq__`, returning `NotImplemented`, `functools.total_ordering`, `slots=True`, `Decimal` money.
- 04: `yield from`, `itertools.batched` (exists since 3.12; the exercise reimplements it), `send` not needed.
- 05: `functools.cache`, `lru_cache` memory risks on methods, `nonlocal`, backoff with jitter.
- 06: generics (`def first[T](...)`), `TypedDict`, `Self`, narrowing, running mypy in CI. Pyodide ships mypy 1.19.1, so graded type-check exercises look possible (not tried).
- 07: `monkeypatch`, fakes, coverage, fixture scope (or put in lesson P7).
- 08: entry points (`[project.scripts]`), semantic versioning, pre-commit, mypy in the CI file, dictConfig/JSON logging.

**Prerequisites**: recursion used in 05; `@classmethod` promised "later" (`05:139`), then requested as a stretch goal (`09:596`) without being taught; "push to GitHub" (`09:593`) without teaching push.

**Examples**: replace one betting example per lesson. `Shipment` state machine (created, picked, shipped, delivered) for classes; payment-gateway adapters for Protocols; server access logs for generators (`access.log`, 50k lines); appointment booking for testing edge cases.

### Phase 3: Data Analysis

**Verdict: strong pandas core, very good on leakage and date parsing.** Finishers can clean, group, join and chart a small CSV. They can't write analytical SQL, handle data larger than memory, use Parquet or work with time zones, and SQL first appears five phases later.

**Extend**
- 01: fancy indexing copies while slicing views; NaN and integer dtypes.
- 02: `ddof` (NumPy 1.118 vs pandas 1.291 for `[1,2,3,4]` `[ran]`); memory layout is unnecessary.
- 03: `memory_usage`, `category`, nullable dtypes, `read_csv(usecols, dtype)`.
- 05: missing-data mechanisms, imputing from training data only, schema checks after cleaning.
- 06: `merge_asof`, `indicator=True`, groupby + rolling, percent of total.
- 07: time zones and DST, irregular series, season boundaries in `Form5` (it currently carries over the summer).
- 08: small multiples, uncertainty bands, a real "before and after" critique, seaborn.

**Examples**: `sales.csv` and `customers_messy.csv` are good and underused; `matches.csv` appears in 7 of the 10 files. Add: `orders.csv` + `order_items.csv` + `customers.csv` (cohort retention, basket analysis), `deliveries.csv` (promised vs actual times, depot, carrier), `ed_visits.csv` (synthetic hospital arrivals, triage, waits). All synthetic, 5-50k rows.

### Phase 4: Math & Statistics

**Verdict: excellent on uncertainty and honest testing, thin elsewhere.** Finishers can reason about EV, simulate, bootstrap and test proportions. They can't derive where a loss function comes from, run a proper product experiment, update a belief with data or explain PCA.

**Extend**
- 01: general addition rule, dependence, independence checks.
- 02: exponential, log-normal, beta, negative binomial (overdispersion); pdf vs pmf.
- 03: rank vs linear done; add Simpson's paradox with data.
- 04: Wilson interval, finite-variance caveat.
- 05: two-sided tests, effect sizes, chi-square, Benjamini-Hochberg, tests vs intervals.
- 06: rank, projection, conditioning, `lstsq`/QR.
- 07: partial derivatives worked by hand, SGD/mini-batches, momentum in a paragraph, convexity, `log1p`/stable log loss.

**Examples**: the most betting-heavy phase. Swap in medical screening (sensitivity, specificity, prevalence), call-centre arrivals for Poisson, payment-fraud base rates, manufacturing defects for the binomial, conversion tests for hypothesis testing.

### Phase 8: Backend

**Verdict: a very good first FastAPI course, not production backend engineering.** Finishers can build, validate, authenticate, test and containerise a small service. They can't design a schema, evolve it safely, explain a slow query, handle concurrent writes, process jobs reliably or find out why production is slow.

**Extend**
- 02: PATCH semantics (`exclude_unset`), cursor pagination, consistent error format, versioning.
- 03: `Decimal`, `extra="forbid"`, discriminated unions.
- 04: `LEFT JOIN`, `UPDATE`/`DELETE`, foreign keys, `IntegrityError`; then the new lessons take over.
- 05: **object-level authorisation** (can user A read user B's bet? `03:273` returns any id), refresh and revocation, the cost of stateless tokens, OAuth/OIDC login, SSRF, dependency scanning. Mention the OWASP API Top 10.
- 06: concurrency tests, contract tests, factories.
- 07: warn that joblib files execute code (said in Phases 5 and 6, not here), shadow/canary releases.
- 08: graceful shutdown, liveness vs readiness, connection pools with several workers, multi-stage builds, rollback.

**Prerequisites**: `async`/`await`, `@classmethod` and Docker are all used without being taught.

**Companion project**: clean layout and good tests. Fix items 2, 14, 33-35. Then add Alembic, Postgres in Compose, a CI workflow and `uv`. One more design flaw: `/predictions/log` (`routers/predictions.py:74-79`) returns every client's rows to any key holder.

---

## D. New lessons

The browser runs Pyodide 314.0.7 (Python 3.14.2). Its lock file ships DuckDB 1.5.1, Polars 1.33.1, PyArrow 22, BeautifulSoup 4.14, NetworkX, SymPy and mypy. It does **not** ship Hypothesis, Alembic, Redis, seaborn, Pandera or PyJWT; pure-Python ones may install through `micropip` `[unverified]`. The validator's `.venv` lacks DuckDB, Polars, PyArrow, BeautifulSoup and mypy, so install those before writing lessons that use them. Slugs below omit numbers; positions refer to current numbering.

### Must-have

**P1. `recursion-and-data-structures`** (Phase 2, after 04). Call stack and base cases; recursion vs iteration; stacks, queues, `deque`; trees as nested dicts; graphs, BFS/DFS; `heapq`; `bisect`; choosing a structure. *Exercises*: flatten a nested category tree; dependency order with cycle detection; top-k orders with a heap; tariff lookup with `bisect`. **Runs.**

**P2. `algorithms-and-complexity`** (after P1). Big-O by counting operations; costs of list/dict/set operations; sorting and stability; binary search; two pointers and sliding window; memoisation and dynamic programming; amortised cost; spotting accidental O(n²). *Exercises*: counting-instrumented inputs that fail a quadratic solution (more robust than timing); rewrite a duplicate finder; delivery-slot scheduling. **Runs.**

**P3. `asyncio`** (after 05). Event loop; coroutines vs tasks; `gather` and `TaskGroup`; `timeout`, cancellation; semaphores; queues; async context managers; blocking the loop; when async doesn't help. *Exercises*: fetch 20 fake endpoints with at most 5 in flight (test records peak concurrency); timeout with fallback; producer/consumer. **Runs** (single-threaded loop, `asyncio.sleep` fakes).

**P4. `threads-processes-and-the-gil`** (after P3). I/O-bound vs CPU-bound; the GIL and free-threaded builds; `ThreadPoolExecutor`, `ProcessPoolExecutor`; race conditions and locks; pickling limits; deadlock; decision table. *Exercises*: replay an interleaving simulated with generators and fix the lost update; classify workloads. **Mostly static.**

**P5. `profiling-and-performance`** (after P2). Measure first; `timeit`; `cProfile`/`pstats`; line and sampling profilers; `tracemalloc`; caching; vectorising; Amdahl's law; regression benchmarks. *Exercises*: parse a `pstats` result to name the hot function; cut call counts below a limit. **Runs** for cProfile and tracemalloc; py-spy static.

**P6. `calling-apis-and-web-scraping`** (after P3). `httpx` clients; timeouts always; status handling; pagination; retries with backoff, jitter and `Retry-After`; auth headers; caching; BeautifulSoup; robots.txt, terms and personal data; saving raw responses. *Exercises*: page through an API behind `httpx.MockTransport`; retry only idempotent calls; parse a product table from an HTML string. **Runs** with mock transports.

**P7. `testing-in-depth`** (after 07). Test doubles (fake, stub, mock); `monkeypatch`; `patch` where used; injecting clocks and randomness; property-based testing; coverage and mutation testing; flaky tests; what not to mock. *Exercises*: test a payment client with a fake gateway; hand-rolled property checks; kill mutants as lesson 07 already does. **Runs**, Hypothesis static unless `micropip` works.

**P8. `git-and-teamwork`** (after 01). Commits as snapshots; branch, switch, merge; resolving a conflict; push, pull, remotes; pull requests and review; rebase vs merge; undoing safely (`restore`, `revert`, `reflog`); `.gitignore`; bisect; leaked secrets. *Exercises*: resolve a conflict held in a string; order commands for a scenario; validate commit messages. **Static commands, graded text.**

**D1. `sql-for-analysis`** (Phase 3, after 06). SELECT to HAVING; join types and fan-out; NULL logic; CASE; CTEs; window functions (ranking, LAG, running totals, moving averages); percent of total; date truncation; SQL vs pandas. *Exercises*: month-on-month revenue; top three products per region; cohort retention; gaps and islands for customer inactivity. **Runs** in SQLite (window functions tested locally, not in the browser) or DuckDB. Backend 04 can then start further on.

**D2. `larger-than-memory-data`** (after 07). dtypes and `category`; chunked reads; Parquet, column pruning, partitions; DuckDB over files; Polars lazy queries; when pandas is enough. *Exercises*: get a frame under a memory limit; aggregate by chunk; a DuckDB query over Parquet. **Runs** with a generated file of about 1 million rows; larger sizes static.

**M1. `maximum-likelihood`** (Phase 4, after 04). Likelihood vs probability; log-likelihood; Bernoulli and Poisson by hand; numerical optimisation; squared error and log loss as likelihoods; standard errors from curvature; AIC; regularisation as a prior. *Exercises*: fit call-arrival rates; fit exponential repair times with censoring; show the log-loss equivalence. **Runs.**

**M2. `eigenvectors-svd-and-pca`** (after 06). Matrices as transformations; eigenvectors; covariance; SVD; low-rank approximation; PCA from scratch; conditioning; choosing components. *Exercises*: PCA matching scikit-learn up to sign; compress an image; latent factors in a ratings table. **Runs.**

**M3. `experiments-and-ab-tests`** (after 05). Randomisation; choosing one metric and guardrails; sample size for conversion; peeking and sequential testing; sample-ratio mismatch; variance reduction (CUPED); effect size and intervals; when you can't randomise (difference-in-differences). *Exercises*: detect a ratio mismatch; simulate the false-positive rate of peeking; write a decision function. **Runs.** Data: `ab_checkout.csv` (user, variant, converted, revenue, pre-period spend).

**B1. `schema-design-and-transactions`** (Phase 8, after 04). Normalisation; keys and constraints; money and time types; many-to-many; ACID; isolation levels and their anomalies; `SELECT ... FOR UPDATE`; optimistic locking; deadlocks and retries; upserts. *Exercises*: transfer money atomically with rollback; version-column update that rejects stale writes; idempotent insert. **Runs** in SQLite; Postgres isolation demos static.

**B2. `query-performance-and-migrations`** (after B1). Reading EXPLAIN; B-tree and composite indexes; when indexes hurt; N+1 with `selectinload`; pooling; keyset pagination; Alembic autogenerate and review; expand-and-contract changes; backfills. *Exercises*: count queries with a SQLAlchemy event and get below a limit; make `EXPLAIN QUERY PLAN` use an index; order the steps of a zero-downtime rename. **Runs** except Alembic and Postgres output.

**B3. `caching-and-rate-limiting`** (after 05). Cache-aside; TTLs and invalidation; HTTP caching and ETags; Redis basics; stampedes; fixed window, sliding window, token bucket; limits per user and per IP; `Retry-After`. *Exercises*: TTL cache and token bucket with an injected clock; a 429 dependency; ETag returning 304. **Runs** with an in-memory store behind an interface; Redis static.

**B4. `background-jobs-and-webhooks`** (after 07). Why `BackgroundTasks` isn't a queue; Celery/RQ/Arq; at-least-once delivery; idempotency keys; retries and dead letters; transactional outbox; webhook signatures and replay protection; job status endpoints; schedules. *Exercises*: signed payment webhook processed once despite duplicates; retry policy; 202 plus polling. **Runs** with a database-backed toy queue; real brokers static.

**B5. `observability`** (after 08). Structured logs with request ids through `contextvars`; the RED metrics; histograms and percentiles; Prometheus; OpenTelemetry traces; SLOs and error budgets; alerts worth waking for; an incident walkthrough. *Exercises*: JSON formatter; percentiles from buckets; find the slow span in a trace. **Runs** for logs and arithmetic; exporters static.

### Should-have

- **P9. `the-python-object-model`** (after 03): attribute lookup, MRO, ABCs, descriptors (how `property` works), `__slots__`, `__init_subclass__`, metaclasses in one section. *Exercise*: a validated-field descriptor; a plugin registry. **Runs.**
- **F1. `dates-text-and-automation`** (Phase 1, after 12): `datetime`, `zoneinfo`, DST, `re`, encodings, batch file renaming. *Exercises*: working-day SLA deadlines; parse log lines. **Runs.**
- **M4. `bayesian-inference`** (after M1): priors, beta-binomial, credible intervals, decisions under a posterior, partial pooling, Metropolis in 15 lines. *Exercises*: posterior for supplier defect rates; probability that B beats A. **Runs.** Links neatly to the shrinkage in the project.
- **B6. `websockets-and-streaming`** (after B4): SSE vs WebSockets, connection managers, back-pressure, auth, scaling with pub/sub, streaming LLM output. *Exercise*: a connection manager with fake sockets. **Partly runs.**
- **D3. `project-commerce-and-operations`** (Phase 3, alternative to 09): revenue, retention, late deliveries and a one-page brief from the new orders and deliveries data, using SQL and pandas. **Runs.**

### Nice-to-have (sections, not lessons)

Django overview, GraphQL and gRPC, metaclass depth, MCMC libraries, geospatial data, Kubernetes, `for/else`, structural pattern matching.

### Not worth adding

More pandas basics, more REST theory, a separate statistics-of-betting lesson, or another from-scratch crypto section. Phase 1 needs no expansion beyond the items above.

---

## E. Suggested order of work

1. Fix A1 (ten items) and the wrong cross-references (11, 12, 32). Small edits, mostly independent.
2. Security and configuration in `backend/` (2, 33-35) before anyone deploys it.
3. Phase 2: P8, P1, P2, P3, P5, P6, P7, P4. Other phases depend on these.
4. Phase 3: D1 before the new backend database lessons, then D2.
5. Backend: B1, B2, B3, B4, B5.
6. Phase 4: M1, M2, M3.
7. Example variety: about seven small synthetic datasets replace roughly half of the football examples. Keep football where it carries through to Phase 6.
8. Then the should-haves.

Must-haves total 18 lessons. At the course's usual 45-60 minutes each that is roughly 15-18 learner hours, so the "Weeks" labels need updating.
