# PyPath: Python, Rust, Machine Learning, Embedded Systems and Mobile Apps

A Next.js site with two courses. The main course teaches Python and Rust from zero to advanced, machine learning from first principles to
deployed models, and embedded systems, ending with your own models running inside microcontroller firmware. Every
lesson has runnable code, exercises checked by automatic tests, and quizzes. Each phase ends with a project and a
checkpoint test. The second course, [Mobile Apps with React Native](#the-mobile-course), teaches iOS and Android
development with React Native, Expo and TypeScript.

Nothing needs installing to follow along:

- **Python** runs **in the browser** with [Pyodide](https://pyodide.org/) (NumPy, pandas, scikit-learn, Matplotlib,
  SciPy, statsmodels, Pydantic, FastAPI and more).
- A **simulated Raspberry Pi Pico** runs MicroPython-style code in the browser too: the standard `machine` module
  (pins, PWM, ADC, I2C sensors, UART, timers, watchdog) plus a `pico_sim` module to press buttons, set sensor
  readings and inspect pin history.
- **Rust** compiles and runs on the official [Rust Playground](https://play.rust-lang.org/); Rust exercises are
  graded with `cargo test`.

## The course

| Phase | Topic | Lessons | Exercises |
| --- | --- | --- | --- |
| 1 | Python Foundations (including dates, text and automation) | 15 | 59 |
| 2 | Professional Python (OOP, git, algorithms, asyncio, APIs, testing, tooling) | 19 | 69 |
| 3 | Data Analysis with NumPy, pandas, SQL & Matplotlib | 13 | 52 |
| 4 | Math & Statistics for ML (likelihood, Bayesian inference, A/B tests, SVD) | 13 | 54 |
| 5 | Machine Learning with scikit-learn (imbalance, anomalies, explanations, recommenders) | 18 | 56 |
| 6 | Applied ML: forecasting, intervals, causal inference, betting and trading, responsible ML | 14 | 47 |
| 7 | Deep Learning with PyTorch (Colab): CNNs, transformers, RAG, LoRA, training at scale | 17 | 51 |
| 8 | Python for the Backend (FastAPI, databases, caching, jobs, streaming, observability) | 16 | 61 |
| 9 | LLM Engineering (structured output, tools and agents, evaluation, serving) | 5 | 19 |
| 10 | Rust Foundations | 13 | 39 |
| 11 | Professional Rust (errors, serde, concurrency, Tokio, axum, performance, shipping) | 22 | 73 |
| 12 | Rust for Machine Learning (models from scratch, PyO3, ONNX, serving) | 11 | 22 |
| 13 | Embedded Systems (electronics, MicroPython, buses, PID, embedded Rust, RTOS, updates) | 20 | 68 |
| 14 | Edge AI & TinyML (signals, predictive maintenance, int8 models, keyword spotting) | 13 | 36 |
| 15 | Capstone & Career (server, device or business capstone, two-part final exam) | 12 | 47 |

221 lessons and 753 auto-graded exercises in total, plus an optional elective:

| Elective | Topic | Lessons | Exercises |
| --- | --- | --- | --- |
| E1 | Meme Coin Trading Bots in Rust (after Phase 12, Rust only) | 10 | 21 |

Electives sit outside the main path and don't count towards course progress. Signed-out visitors see a locked
preview (the lesson list and summaries); signed-in learners choose to take an elective, and can leave it again
(their progress is kept). Choices are stored in the `elective_enrollment` table. When accounts aren't configured
(no database), there's nobody to sign in, so electives are open to everyone.

- **Phases 1-8** take you from your first line of Python to professional software: git, algorithms, asyncio,
  testing, SQL, statistics and experiments, machine learning and deep learning, and production backends with
  databases, caching, background jobs and observability. Examples come from retail, payments and fraud, lending,
  logistics, healthcare and support, with a football prediction and value-betting system as the running thread in
  the applied phases, tested honestly on a season no lesson had seen.
- **Phase 9** builds applications on language models: validated structured output, tools and agents with limits
  and human approval, prompt-injection defences, evaluation sets and release gates, and serving costs.
- **Phases 10-12** teach Rust from zero, always compared with the Python you already know, up to the Rust used at
  work (error design, serde, Tokio, axum and sqlx, profiling, shipping), then put it to work on ML: models from
  scratch, PyO3 extensions, ONNX and serving.
- **Phase 13** covers embedded systems: electronics, MicroPython on a (simulated) Pico, finding hardware faults,
  CAN and Modbus, motors and PID control, embedded Rust, interrupt-safe data and DMA, Embassy, RTOS concepts,
  secure updates and connected devices.
- **Phase 14** joins the two halves: signals and filters, predictive maintenance, int8 quantization, bit-exact
  integer inference in Rust, keyword spotting, and field evaluation.
- **Phase 15** is the capstone (a live-season ML system, a model shipped on a device, or a business system for
  fraud, demand or support), shipping models safely, careers, and a two-part final exam.
- **Elective E1** builds a meme coin trading bot in Rust, honestly: constant-product pool maths in integers, a
  seeded launch simulator with rug pulls and survivorship bias, fees, slippage and sandwich attacks, on-chain risk
  signals, a rug-pull classifier evaluated walk-forward, an event-driven bot with a risk manager, a realistic
  backtester, and how to go live safely (key handling, paper trading). Every runnable example uses simulated data.

Resources for every phase (courses, books, videos, docs, tools) are listed on the site's
**Resources** page and in [`content/curriculum.ts`](content/curriculum.ts).

## The mobile course

A second, separate course at `/mobile`: **Mobile Apps with React Native**, building iOS and Android apps with
React Native, Expo and TypeScript. It has its own roadmap, lessons and resources, and doesn't count towards the main
course (the progress page shows each course separately). Learners need some programming experience in any language;
lesson 2 teaches the TypeScript they need.

| Phase | Topic | Lessons | Exercises |
| --- | --- | --- | --- |
| 1 | React Native Foundations (TypeScript, components, props, Flexbox, state, input, lists) | 10 | 36 |
| 2 | Screens and Navigation (Expo on your phone, Expo Router, stacks, tabs, params) | coming soon | |
| 3 | Effects, Data and Networking (useEffect, fetch, custom hooks, TanStack Query) | coming soon | |
| 4 | State Management and Storage (reducers, context, Zustand, SQLite, offline-first) | coming soon | |
| 5 | Device Features and Native APIs (camera, location, notifications, permissions) | coming soon | |
| 6 | Polished UI (theming, Reanimated, gestures, accessibility) | coming soon | |
| 7 | Testing, Performance and Debugging (Jest, Maestro, profiling, crash reporting) | coming soon | |
| 8 | Backends, Auth and Shipping (sign-in, EAS Build, the stores, OTA updates, capstone) | coming soon | |

Phase 1 ends with a habit tracker project and a checkpoint test. Its code runs in a **React Native simulator** in the
browser ([`lib/mobile/rn-runtime.mjs`](lib/mobile/rn-runtime.mjs)): a compact React-compatible renderer (function
components and hooks) with React Native's core components (`View`, `Text`, `Pressable`, `TextInput`, `FlatList`,
`ScrollView`, `Switch`, `Image`, `StyleSheet`, `Alert`, …). TypeScript is compiled with
[Sucrase](https://github.com/alangpierce/sucrase) (types are stripped, not checked), the app runs in a Web Worker, and
the page draws it as a phone with React Native's layout defaults. Taps, typing and switches on the phone go back to the
app. Exercises are graded with a subset of **Jest** and **React Native Testing Library** (`render`, `screen`,
`fireEvent`, `waitFor`, `jest.fn`, fake timers and the common matchers), so tests read exactly like a real Expo
project's. Every example with an `export default` also has a **Snack** button that opens it in
[Expo Snack](https://snack.expo.dev/), to run on a real phone with Expo Go.

The simulator doesn't type-check, doesn't support class components or native modules (camera, location…), and renders
every list item instead of virtualising. Lessons that need more mark their code `tsx static` and point to Snack or a
local Expo project. The Playground has a React Native mode too.

## Run it locally

Requires Node.js 20.9+.

```bash
npm install
npm run dev
```

Open http://localhost:3000. Progress is saved in your browser; see below to add accounts.

## Checking the content

`npm run validate` checks both courses. Every code example and exercise is executed by a validator that uses the same grading harness as the
browser. For each exercise, the solution must pass all tests and the starter code must fail at least
one. Code that prints a warning (including deprecation warnings) also fails, because learners would see it.

Rust cells and exercises are compiled locally with `rustc` (edition 2024, debug mode, like the Rust Playground),
so you need [Rust](https://rustup.rs/) installed. Plain `rust` cells may only use the standard library. Cells marked
`rust crates` (and lessons with `crates: true`) may also use the crates the Playground offers that the course pins in
`scripts/rust-crates/` (tokio, serde, clap, thiserror, anyhow, tracing and others); the first run builds them once.
Anything needing other crates or hardware is marked `rust static`. Runnable Rust must compile without warnings.

```bash
python3 -m venv .venv
.venv/bin/pip install -r scripts/requirements.txt
.venv/bin/python scripts/validate_content.py           # everything
.venv/bin/python scripts/validate_content.py --phase python-foundations
```

It checks phases in parallel worker processes (`--jobs N`; a full run takes about a minute). It also fails on
references like "lesson 7" (lessons are renumbered as the course grows, so link by title) and on links to lessons
that don't exist; `--allow-missing-links` relaxes that while new lessons are being written.

The validator runs in CPython with browser-like restrictions (no threads, no network, no OpenSSL
functions). To check the content in real Pyodide too, including how long each cell takes in
WebAssembly, download the full Pyodide release matching `public/pyodide-worker.js` from
[GitHub](https://github.com/pyodide/pyodide/releases), extract it, and run:

```bash
.venv/bin/python scripts/validate_content.py --export-jobs jobs.json
PYODIDE_DIR=/path/to/pyodide node scripts/check_pyodide.mjs jobs.json
```

The mobile course is checked by `scripts/validate_mobile.mjs` (`npm run validate:mobile`), which runs every `tsx`
cell and exercise in the same simulator the browser uses: cells must run without errors or warnings, and each
exercise's solution must pass while its starter fails. It imports `lib/lesson-parser.ts` directly, so it needs
Node.js 22.18 or newer (for built-in TypeScript type stripping). `npm run test:rn` runs the simulator's own tests.

```bash
npm run validate:mobile
npm run validate:mobile -- --phase rn-foundations -k lists
npm run test:rn
```

The datasets in `public/data/` are synthetic and reproducible: `npm run data` runs the seeded generators in
`scripts/generate_*.py`, and each rerun produces byte-identical files. Their columns and built-in ground truth are
documented in [`lib/datasets.ts`](lib/datasets.ts).

## Project structure

```text
app/                    Next.js routes (home, /learn and /mobile courses, lessons, electives, playground, resources, progress)
components/course/      Course roadmap, phase and lesson pages shared by both courses
components/mobile/      Phone preview for the React Native simulator
components/python/      Code editor, runnable cells, exercises, output panel
components/lesson/      Lesson renderer, quizzes, completion
components/progress/    Progress store (browser storage, synced to the database when signed in)
content/                Lessons (Markdown) and curriculum.ts (phases and resources); courses.ts lists the courses
content/mobile/         The mobile course: curriculum.ts and its lessons
lib/mobile/             React Native simulator (rn-runtime.mjs), its Web Worker and client, Expo Snack links
lib/db/                 Database queries, for Postgres and for MySQL
lib/                    Lesson parser, Markdown rendering, Python runner client, progress model
public/pyodide-worker.js   Web worker that runs Python
public/pyodide-harness.py  Grading harness (runs code, captures output and charts, runs tests)
public/micropython-sim.py  Simulated Raspberry Pi Pico: machine, micropython and pico_sim modules
public/sw.js               Service worker that caches Pyodide's files, so Python downloads once per version
lib/rust-runner.ts      Runs Rust on the Rust Playground and grades exercises with cargo test
public/data/            Datasets lessons can open as "data/<file>"
notebooks/              Colab notebooks for the PyTorch lessons (built from notebooks/src/)
backend/                Companion FastAPI project for Phase 8 (its own README, tests and Dockerfile)
scripts/                Content validators (Python/Rust and mobile), simulator tests, dataset generators, notebook builder
```

Lesson format: see [`content/README.md`](content/README.md).

## Companion backend project

Phase 8 teaches FastAPI in the browser; [`backend/`](backend/README.md) is the same match-prediction
service laid out as a real project, with settings from environment variables, a database, API keys,
a pytest suite and a Dockerfile:

```bash
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && python -m training.train_model
pytest -q && uvicorn app.main:app --reload
```

## Colab notebooks

PyTorch doesn't run in the browser, so the deep learning lessons from PyTorch fundamentals onwards come
with Google Colab notebooks. Each lesson's **Open in Colab** button opens
`notebooks/<name>.ipynb` from GitHub (the `main` branch by default; set `NEXT_PUBLIC_REPO_BRANCH` to
change it). The notebooks load the course datasets from the `main` branch on GitHub (`DATA_URL` at the
top of each notebook).

Notebooks are generated from plain Python sources in `notebooks/src/` ("percent" format: `# %%`
starts a code cell, `# %% [markdown]` a Markdown cell). Edit the source, then rebuild:

```bash
npm run notebooks                       # rebuilds notebooks/*.ipynb
python notebooks/src/07-06-pytorch-basics.py   # run a source directly (needs PyTorch)
```

## Accounts and cloud progress (optional)

Without a database the site works fully and saves progress in the browser (with export/import on the
**My progress** page). Add a Postgres or MySQL/MariaDB database to let learners create accounts and sync
progress and saved code across devices. Accounts use [Better Auth](https://www.better-auth.com/) with
email/password, plus optional "Continue with GitHub".

The same code runs on either database. The start of `DATABASE_URL` decides which one is used:

| Database | `DATABASE_URL` | For example |
| --- | --- | --- |
| Postgres | `postgresql://user:password@host/database` | Vercel with Neon |
| MariaDB or MySQL 9+ | `mysql://user:password@host:3306/database` | Hostinger |

Percent-encode special characters in the password (`@` is `%40`, `#` is `%23`, `/` is `%2F`, `$` is `%24`, `%` is
`%25`). Changing `DATABASE_URL` to another database doesn't copy anything across: accounts and progress stay in the
old one. (On MySQL 8, Better Auth's tables get no foreign keys, so deleting an account would leave its sessions behind.)

### Deploy to Vercel (Neon Postgres)

1. Import this repository in Vercel. `vercel.json` declares two Vercel Services: the Next.js site and the
   FastAPI backend (served under `/match-api`), so set the project's Framework Preset to "Services". The site works
   straight away with browser-only progress. The backend won't start until you set `API_KEY_HASHES` (step 3): it has no
   default key, so it can't be left open by accident.
2. In the Vercel project, open **Storage** and add a **Neon** Postgres database (free tier). This sets
   `DATABASE_URL` for you.
3. In **Settings → Environment Variables**, add:
   - `BETTER_AUTH_SECRET`: a long random string (`openssl rand -base64 32`)
   - `BETTER_AUTH_URL`: your site's URL, e.g. `https://your-app.vercel.app`
   - `API_KEY_HASHES`: for the `/match-api` backend. Make a private key with
     `python3 -c "import secrets; print('pp_' + secrets.token_urlsafe(24))"`, keep it secret, then put its hash here:
     from `backend/`, run `python -m app.security <your key>`. Never use the hash of `dev-key`, which is published in
     `backend/.env.example` for local development. Until this is set, `/match-api` returns errors and the rest of the
     site works normally.
4. Redeploy. The build runs `scripts/migrate.mjs`, which creates the tables automatically, and a
   **Sign in** button appears in the header.
5. Optional, GitHub sign-in: create an OAuth app at https://github.com/settings/developers with the
   callback URL `https://your-app.vercel.app/api/auth/callback/github`, then set `GITHUB_CLIENT_ID`
   and `GITHUB_CLIENT_SECRET` and redeploy.

### Deploy to Hostinger (MySQL)

Needs a Hostinger plan with Node.js websites. The FastAPI project in `backend/` isn't deployed there; the site
doesn't need it.

1. In hPanel, create a MySQL database for the site, with a user and password. Use it only for this site.
2. Add a Node.js website and connect it to this GitHub repository, so every push to the branch you choose is
   deployed. Use the Next.js preset (build command `npm run build`) and Node.js 22: on
   Node.js 24 the build fails there (see `turbopackPluginRuntimeStrategy` in `next.config.ts`).
3. In the website's environment variables, add:
   - `DATABASE_URL`: `mysql://user:password@127.0.0.1:3306/database`. Use `127.0.0.1` rather than `localhost`, and
     the full user and database names as hPanel shows them (they start with your account's prefix).
   - `BETTER_AUTH_SECRET`: a long random string (`openssl rand -base64 32`)
   - `BETTER_AUTH_URL`: your site's URL, e.g. `https://your-domain.com`
4. Deploy (or redeploy). The build runs `scripts/migrate.mjs`, which creates the tables automatically, and a
   **Sign in** button appears in the header.
5. GitHub sign-in is optional and set up as in step 5 above, with your own domain in the callback URL.

### Locally

Copy `.env.example` to `.env.local`, fill in `DATABASE_URL` and `BETTER_AUTH_SECRET` (any Postgres, MySQL or
MariaDB works, e.g. `vercel env pull` to reuse the Neon database, or one of the local databases below), then:

```bash
npm run db:migrate   # create the tables
npm run dev
```

To run a database locally with Docker, pick one:

```bash
# DATABASE_URL=postgresql://postgres:dev@127.0.0.1:5432/postgres
docker run -d -p 127.0.0.1:5432:5432 -e POSTGRES_PASSWORD=dev postgres:17-alpine
# DATABASE_URL=mysql://root:dev@127.0.0.1:3306/pypath
docker run -d -p 127.0.0.1:3306:3306 -e MARIADB_ROOT_PASSWORD=dev -e MARIADB_DATABASE=pypath mariadb:12.3
```

The site's queries are in [`lib/db/`](lib/db/): `postgres.ts` and `mysql.ts` implement the same interface
(`types.ts`), so a change to one needs the same change in the other.

### How sync works

- Progress is always saved in the browser first, so the site keeps working offline.
- Signing in merges the browser's guest progress into the account. Changes are sent to
  `/api/progress` a moment later.
- Merging never loses work: a passed exercise stays passed, the best quiz score wins, and saved code
  comes from the most recent edit. The server merges too, so two devices can't overwrite each other.
- Signing out removes the account's progress from that browser, and progress from one account is
  never merged into another.

Tables: Better Auth's `user`, `session`, `account` and `verification`, plus `lesson_progress` and
`elective_enrollment` ([`db/schema.sql`](db/schema.sql) for Postgres,
[`db/schema.mysql.sql`](db/schema.mysql.sql) for MySQL).

### Admin dashboard

`/admin` shows sign-ups, active learners, completions per phase and elective, and the most started
lessons. **Users** lists every account with its progress (searchable, with a CSV export); each
learner's page shows their progress by phase, lets you enrol them in or remove them from electives,
and can delete the account (for deletion requests).

To get access:

1. Sign up on the site with the email you want to use as an admin (or sign in, if you already have).
2. Set `ADMIN_EMAILS` to that address (comma-separate several) in your host's environment variables or
   `.env.local`, and redeploy or restart.
3. Open **Admin** from the account menu, or go to `/admin`.

Do step 1 first: sign-ups don't verify email addresses, so whoever registers an address owns it.
Signed-out visitors are sent to the sign-in page, and signed-in people who aren't admins get a 404.

## Configuration

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` (or `POSTGRES_URL`) | Postgres or MySQL/MariaDB connection string. Enables accounts and sync. |
| `BETTER_AUTH_SECRET` | Secret for signing sessions. Required for accounts. |
| `BETTER_AUTH_URL` | Public URL of the site. |
| `ADMIN_EMAILS` | Optional. Comma-separated emails of the accounts that can open the `/admin` dashboard. |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | Optional. Enables "Continue with GitHub". |
| `NEXT_PUBLIC_PYODIDE_INDEX_URL` | Optional. Where to load Pyodide from (defaults to the jsDelivr CDN, v314.0.7). The service worker only caches files from jsDelivr. |
| `NEXT_PUBLIC_RUST_PLAYGROUND_URL` | Optional. Where Rust code is compiled (defaults to `https://play.rust-lang.org`). Any server with the Playground's `/execute` API works. |
| `NEXT_PUBLIC_REPO`, `NEXT_PUBLIC_REPO_BRANCH` | Optional. Used for "Open in Colab" and GitHub links (defaults: `itschu/python-course-beginner-to-advanced`, `main`). |

See [`.env.example`](.env.example).
