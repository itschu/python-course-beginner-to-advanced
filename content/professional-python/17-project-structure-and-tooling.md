---
title: Project structure, logging and configuration
summary: Organise code into packages, log properly instead of printing, build command-line tools with entry points, read configuration safely, version releases, and automate checks with pre-commit and CI.
minutes: 55
kind: lesson
---

A notebook full of cells is fine for exploring. A model that runs every morning in production needs structure. This lesson covers the scaffolding of a real Python project.

## A standard layout

```text
booking-tools/
├── pyproject.toml          # project metadata and dependencies
├── uv.lock                 # exact versions (commit this)
├── README.md
├── .gitignore
├── .pre-commit-config.yaml
├── src/
│   └── booking_tools/      # your package
│       ├── __init__.py     # marks the folder as a package
│       ├── slots.py        # one module per topic
│       ├── fees.py
│       └── cli.py
└── tests/
    ├── test_slots.py
    └── test_fees.py
```

- A **module** is one `.py` file. A **package** is a folder of modules with an `__init__.py`.
- Putting the package inside `src/` (the "src layout") ensures your tests run against the installed package, not stray files, which catches packaging mistakes early. `uv init` sets this up for you in recent versions of uv; older versions need `uv init --package`.
- Inside the package, modules import each other with `from booking_tools.fees import booking_fee`, or relatively with `from .fees import booking_fee`.

## Logging instead of print

`print` is for output your user asked for. For messages about what the program is doing (progress, warnings, errors) use the `logging` module. Logs have **levels**, can be switched on and off without editing code, and can go to files or monitoring systems:

```python
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", force=True)
logger = logging.getLogger("booking_tools.loader")

def load_durations(rows):
    valid = []
    for i, row in enumerate(rows):
        try:
            minutes = int(row)
        except ValueError:
            logger.warning("row %d: could not parse %r, skipping", i, row)
            continue
        valid.append(minutes)
    logger.info("loaded %d of %d rows", len(valid), len(rows))
    logger.debug("this won't show: the level is INFO")
    return valid

load_durations(["30", "half an hour", "45"])
```

| Level | Use for |
| --- | --- |
| `DEBUG` | Detailed diagnostics while developing |
| `INFO` | Normal milestones: "loaded 1,140 matches", "model trained" |
| `WARNING` | Something unexpected, but the program carries on |
| `ERROR` | Something failed |
| `CRITICAL` | The program can't continue |

Conventions: create one logger per module with `logging.getLogger(__name__)`, configure logging **once** at the program's entry point, and pass values as arguments (`logger.info("loaded %d", n)`) rather than f-strings, so the message is only built if it's actually logged.

### Structured logs for production

`basicConfig` is fine for scripts. Services usually configure logging with `logging.config.dictConfig`, from a dictionary that could come from a file, and write **JSON lines**, one object per message, so log platforms can search and filter by field instead of parsing text:

```python
import json
import logging
import logging.config

class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        entry.update(getattr(record, "fields", {}))     # extra structured fields, if any
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry)

logging.config.dictConfig({
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": JsonFormatter}},
    "handlers": {"stdout": {"class": "logging.StreamHandler", "formatter": "json",
                            "stream": "ext://sys.stdout"}},
    "root": {"level": "INFO", "handlers": ["stdout"]},
})

log = logging.getLogger("booking_tools.api")
log.info("booking created", extra={"fields": {"booking_id": "B-1042", "clinic": "LDS-2", "minutes": 30}})
try:
    1 / 0
except ZeroDivisionError:
    log.exception("fee calculation failed")
```

`log.exception` logs at ERROR level and includes the traceback. [Observability](/learn/backend/observability) in Phase 8 builds on this with request ids and metrics.

## Configuration and secrets

Don't hard-code settings like file paths, API keys or model parameters. Read them from **environment variables** (or a config file), with sensible defaults:

```python
import os

def load_settings(env=None):
    env = os.environ if env is None else env
    return {
        "data_dir": env.get("DATA_DIR", "data"),
        "max_stake": float(env.get("MAX_STAKE", "10")),
        "debug": env.get("DEBUG", "false").lower() in ("1", "true", "yes"),
    }

print(load_settings({}))
print(load_settings({"MAX_STAKE": "25", "DEBUG": "true"}))
```

:::warning Never commit secrets
API keys and passwords go in environment variables or a `.env` file that's listed in `.gitignore`, never in your code or repo. Bots scan GitHub for leaked keys within minutes of a push. If you leak one, revoke it immediately; deleting the commit isn't enough.
:::

## Command-line interfaces with argparse

Turn a script into a proper tool that accepts options:

```python
import argparse

def build_parser():
    parser = argparse.ArgumentParser(prog="booking-tools", description="Quote a clinic booking")
    parser.add_argument("minutes", type=int, help="appointment length in minutes")
    parser.add_argument("--rate", type=int, default=6000, help="price per hour in pence")
    parser.add_argument("--weekend", action="store_true", help="add the 20%% weekend surcharge")
    parser.add_argument("--verbose", "-v", action="store_true")
    return parser

args = build_parser().parse_args(["45", "--rate", "9000", "--weekend"])   # normally parse_args() reads sys.argv
print(args)
price = args.minutes * args.rate // 60
if args.weekend:
    price = price * 120 // 100
print(f"Quote: £{price / 100:.2f}")
```

`--help` is generated automatically. (`%%` in help text prints a single `%`, because argparse formats help strings with `%`.)

### Entry points: making it a command

You don't want users to type `python src/booking_tools/cli.py`. An **entry point** in `pyproject.toml` maps a command name to a function:

```toml
[project.scripts]
booking-tools = "booking_tools.cli:main"
```

```python static
# src/booking_tools/cli.py
import sys

def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)     # None means "read sys.argv"
    ...
    return 0                                   # the exit code: 0 means success

if __name__ == "__main__":
    sys.exit(main())
```

Now `uv run booking-tools 45 --weekend` works inside the project, and anyone who installs the package (with `pip install` or `uv tool install`) gets a `booking-tools` command on their path. Taking `argv` as a parameter makes `main` easy to test: `main(["45", "--weekend"])`.

## Paths with pathlib

`pathlib.Path` handles file paths across Windows, macOS and Linux:

```python
from pathlib import Path

data = Path("data")
print(data / "matches.csv")                    # join paths with /
print((data / "matches.csv").exists())
print((data / "matches.csv").suffix, (data / "matches.csv").stem)
print(sorted(p.name for p in data.glob("*.csv")))
```

## Versions and releases

Libraries and services are released with version numbers, and almost everyone uses **semantic versioning** (semver): `MAJOR.MINOR.PATCH`, such as `2.4.1`.

| Change | Bump | Example |
| --- | --- | --- |
| Backwards-incompatible: something that worked now breaks (removed function, changed argument, different output format) | MAJOR, reset the others | `2.4.1` → `3.0.0` |
| New feature, nothing breaks | MINOR, reset PATCH | `2.4.1` → `2.5.0` |
| Bug fix only | PATCH | `2.4.1` → `2.4.2` |

The number is a promise to the people who depend on you: "upgrading within 2.x won't break your code". That's why a dependency is written `pandas>=3.0,<4` or just `pandas>=3.0` with a lock file. Versions below 1.0.0 make no stability promise: anything may change in `0.x`.

```bash
uv version                  # show the project's version
uv version --bump minor     # 0.1.0 => 0.2.0, written to pyproject.toml
git tag v0.2.0              # mark the commit
git push origin v0.2.0
```

Keep a `CHANGELOG.md` listing what changed in each version, in words a user understands. If your team uses Conventional Commits ([Git and working in a team](/learn/professional-python/git-and-teamwork)), the next version can be worked out from the commit messages, as the last exercise does.

## Automate the checks: pre-commit and CI

Checks only help if they run every time. Two layers make sure they do.

**pre-commit** runs checks on the files you're committing, before the commit is made. Install it as a development tool, describe the hooks in `.pre-commit-config.yaml`, and install the git hook once per clone:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v6.0.0
    hooks:
      - id: trailing-whitespace
      - id: end-of-file-fixer
      - id: check-merge-conflict      # refuses files with leftover <<<<<<< markers
      - id: check-added-large-files
      - id: detect-private-key
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.17.8
    hooks:
      - id: ruff-check
        args: [--fix]
      - id: ruff-format
```

```bash
uv add --dev pre-commit
uv run pre-commit install             # adds the git hook
uv run pre-commit run --all-files     # check everything once
uv run pre-commit autoupdate          # move each rev to its latest release
```

Hooks that fix files (formatters) make the commit fail so you can review and stage the fixes. Hooks run on each developer's machine and can be skipped with `git commit --no-verify`, so they're a convenience, not a guarantee.

**Continuous integration** is the guarantee. It runs your tests, linters and type checker on every push and pull request, so broken code never reaches `main`. With GitHub Actions, a workflow file is all it takes:

```yaml
# .github/workflows/ci.yml
name: CI
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: astral-sh/setup-uv@v10.4.2
      - run: uv sync --locked              # fail if uv.lock is out of date
      - run: uv run ruff check .
      - run: uv run ruff format --check .
      - run: uv run mypy src/
      - run: uv run pytest
```

The versions after `@` were the latest when this was written (checkout 7.0.1 and setup-uv 10.4.2). `actions/checkout@v7` follows the latest 7.x release. `setup-uv` doesn't publish a moving `v10` tag, so it's pinned to an exact release. A tag can be moved by whoever controls the action's repository, so security-conscious teams pin every action to a full commit id, `uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951  # v10.4.2`, and let a bot such as Dependabot propose updates.

Make the CI check required in the repository's branch protection settings, and a pull request can't be merged until everything passes.

## Practice

:::exercise cli-parser A command-line parser
Write `build_parser()` returning an `argparse.ArgumentParser` for a tool used like:

```bash
backtest matches.csv --stake 5 --min-edge 0.03 --seasons 2023-24 2024-25
```

- a required positional argument `path` (string)
- `--stake`: float, default `10.0`
- `--min-edge`: float, default `0.02` (it becomes `args.min_edge`)
- `--seasons`: one or more strings (`nargs="+"`), default an empty list
- `--dry-run`: a flag that's `False` unless given

@@starter
import argparse

def build_parser():
    parser = argparse.ArgumentParser(description="Backtest a betting strategy")
    return parser

@@solution
import argparse

def build_parser():
    parser = argparse.ArgumentParser(description="Backtest a betting strategy")
    parser.add_argument("path")
    parser.add_argument("--stake", type=float, default=10.0)
    parser.add_argument("--min-edge", type=float, default=0.02)
    parser.add_argument("--seasons", nargs="+", default=[])
    parser.add_argument("--dry-run", action="store_true")
    return parser

@@tests
def test_defaults():
    """Defaults are applied"""
    args = build_parser().parse_args(["matches.csv"])
    assert args.path == "matches.csv"
    assert args.stake == 10.0 and args.min_edge == 0.02
    assert args.seasons == [] and args.dry_run is False

def test_all_options():
    """All options are parsed with the right types"""
    args = build_parser().parse_args(["m.csv", "--stake", "5", "--min-edge", "0.03", "--seasons", "2023-24", "2024-25", "--dry-run"])
    assert args.stake == 5.0 and isinstance(args.stake, float)
    assert args.min_edge == 0.03
    assert args.seasons == ["2023-24", "2024-25"]
    assert args.dry_run is True

def test_path_required():
    """path is required"""
    try:
        build_parser().parse_args([])
    except SystemExit:
        return
    raise AssertionError("parsing with no path should fail")

@@hint
`--min-edge` is stored as `args.min_edge`: argparse turns dashes into underscores. Flags use `action="store_true"`.
:::

:::exercise logging-warnings Log bad rows
Write `clean_stakes(values)` that converts a list of strings to floats and returns the valid ones. For each value that can't be converted, or is not positive, log a **warning** with the logger named `"betting.clean"` and skip it. At the end, log an **info** message with how many values were kept.

@@starter
import logging

logger = logging.getLogger("betting.clean")

def clean_stakes(values):
    return [float(v) for v in values]

@@solution
import logging

logger = logging.getLogger("betting.clean")

def clean_stakes(values):
    kept = []
    for v in values:
        try:
            stake = float(v)
        except ValueError:
            logger.warning("not a number: %r", v)
            continue
        if stake <= 0:
            logger.warning("stake must be positive: %r", v)
            continue
        kept.append(stake)
    logger.info("kept %d of %d stakes", len(kept), len(values))
    return kept

@@tests
import logging

class Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records = []
    def emit(self, record):
        self.records.append(record)

def run(values):
    log = logging.getLogger("betting.clean")
    handler = Capture()
    log.addHandler(handler)
    old = log.level
    log.setLevel(logging.DEBUG)
    try:
        result = clean_stakes(values)
    finally:
        log.removeHandler(handler)
        log.setLevel(old)
    return result, handler.records

def test_values():
    """Returns only valid positive stakes"""
    result, _ = run(["10", "abc", "-5", "2.5", "0"])
    assert result == [10.0, 2.5]

def test_warnings():
    """Logs one warning per bad value"""
    _, records = run(["10", "abc", "-5", "2.5", "0"])
    warnings = [r for r in records if r.levelno == logging.WARNING]
    assert len(warnings) == 3, f"expected 3 warnings, got {len(warnings)}"

def test_info_summary():
    """Logs an info summary"""
    _, records = run(["1", "2"])
    assert any(r.levelno == logging.INFO for r in records), "log an info message at the end"

def test_logger_name():
    """Uses the 'betting.clean' logger"""
    _, records = run(["x"])
    assert records and all(r.name == "betting.clean" for r in records)
:::

:::exercise settings-env Typed settings
Write `load_settings(env)` that reads configuration from the dictionary `env` and returns a **frozen dataclass** `Settings` with:

- `bankroll`: float from `BANKROLL`, default `1000.0`
- `kelly_fraction`: float from `KELLY_FRACTION`, default `0.25`; raise `ValueError` if it isn't between 0 (exclusive) and 1 (inclusive)
- `leagues`: tuple of strings from `LEAGUES`, a comma-separated list like `"E0, E1"`; default empty tuple, with whitespace stripped and empty entries dropped

@@starter
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    bankroll: float
    kelly_fraction: float
    leagues: tuple[str, ...]

def load_settings(env):
    pass

@@solution
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    bankroll: float
    kelly_fraction: float
    leagues: tuple[str, ...]

def load_settings(env):
    kelly = float(env.get("KELLY_FRACTION", "0.25"))
    if not 0 < kelly <= 1:
        raise ValueError(f"KELLY_FRACTION must be in (0, 1], got {kelly}")
    leagues = tuple(x.strip() for x in env.get("LEAGUES", "").split(",") if x.strip())
    return Settings(bankroll=float(env.get("BANKROLL", "1000")), kelly_fraction=kelly, leagues=leagues)

@@tests
def test_defaults():
    """Defaults when nothing is set"""
    assert load_settings({}) == Settings(1000.0, 0.25, ())

def test_values():
    """Reads and converts values"""
    s = load_settings({"BANKROLL": "250", "KELLY_FRACTION": "0.5", "LEAGUES": " E0, E1 ,,SP1 "})
    assert s == Settings(250.0, 0.5, ("E0", "E1", "SP1")), s

def test_invalid_kelly():
    """Rejects out-of-range Kelly fractions"""
    for bad in ["0", "1.5", "-0.2"]:
        try:
            load_settings({"KELLY_FRACTION": bad})
        except ValueError:
            continue
        raise AssertionError(f"KELLY_FRACTION={bad} should raise ValueError")
:::

:::exercise semver-bump The next version
A release tool works out the next version from the commit messages since the last release, which follow Conventional Commits. Write `next_version(current, messages)`:

- `current` is a version string `"MAJOR.MINOR.PATCH"` of non-negative integers. Raise `ValueError` for anything else (`"1.2"`, `"v1.2.3"`, `"1.2.x"`).
- A message whose subject starts with a type followed by `!` before the colon (`"feat!: ..."`, `"fix(api)!: ..."`), or whose text contains a line starting `BREAKING CHANGE:`, is **breaking**.
- Otherwise a subject starting `feat:` or `feat(scope):` is a **feature**, and `fix:` or `fix(scope):` is a **fix**. Anything else (`docs:`, `chore:`, plain text) doesn't affect the version.
- Apply only the biggest change: breaking bumps MAJOR, feature bumps MINOR, fix bumps PATCH, resetting the parts to its right to 0. With no relevant messages, return `current` unchanged.

@@starter
import re

def next_version(current, messages):
    return current

@@solution
import re

VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
SUBJECT = re.compile(r"(\w+)(?:\([^)]*\))?(!)?:")

def next_version(current, messages):
    m = VERSION.fullmatch(current)
    if not m:
        raise ValueError(f"not a MAJOR.MINOR.PATCH version: {current!r}")
    major, minor, patch = (int(x) for x in m.groups())
    level = 0
    for message in messages:
        subject = message.split("\n", 1)[0]
        s = SUBJECT.match(subject)
        if (s and s.group(2)) or any(line.startswith("BREAKING CHANGE:") for line in message.splitlines()):
            level = 3
        elif s and s.group(1) == "feat":
            level = max(level, 2)
        elif s and s.group(1) == "fix":
            level = max(level, 1)
    if level == 3:
        return f"{major + 1}.0.0"
    if level == 2:
        return f"{major}.{minor + 1}.0"
    if level == 1:
        return f"{major}.{minor}.{patch + 1}"
    return current

@@tests
def raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False

def test_fix_feature():
    """Fixes bump PATCH; features bump MINOR and reset PATCH"""
    assert next_version("1.4.2", ["fix: handle empty basket"]) == "1.4.3"
    assert next_version("1.4.2", ["fix: a", "feat: add gift cards", "fix: b"]) == "1.5.0"

def test_breaking():
    """Breaking changes bump MAJOR and reset the rest"""
    assert next_version("1.4.2", ["feat!: remove the v1 API"]) == "2.0.0"
    assert next_version("1.4.2", ["fix(api)!: change error format"]) == "2.0.0"
    assert next_version("0.9.9", ["fix: tidy", "chore: deps\n\nBREAKING CHANGE: drops Python 3.12"]) == "1.0.0"

def test_scopes():
    """Scopes in brackets are allowed"""
    assert next_version("2.0.0", ["feat(booking): add reminders"]) == "2.1.0"
    assert next_version("2.0.0", ["fix(fees): round half up"]) == "2.0.1"

def test_irrelevant():
    """Other types and plain messages don't change the version"""
    assert next_version("3.1.4", ["docs: update README", "chore: bump deps", "Fix typo", "feature: not a type we know"]) == "3.1.4"
    assert next_version("3.1.4", []) == "3.1.4"

def test_not_fooled():
    """'feat' must be the type, and BREAKING CHANGE must start a line"""
    assert next_version("1.0.0", ["refactor: rename feat: flag"]) == "1.0.0"
    assert next_version("1.0.0", ["fix: mention that BREAKING CHANGE: is not here"]) == "1.0.1"

def test_multi_digit_and_invalid():
    """Multi-digit parts work; malformed versions raise ValueError"""
    assert next_version("1.9.19", ["fix: x"]) == "1.9.20"
    assert next_version("1.19.0", ["feat: x"]) == "1.20.0"
    for bad in ("1.2", "v1.2.3", "1.2.x", "1.2.3.4", ""):
        assert raises(lambda: next_version(bad, [])), f"{bad!r} should raise ValueError"

@@hint
Check the version with a regular expression such as `(\d+)\.(\d+)\.(\d+)` and `fullmatch`. Then go through the messages keeping the biggest change seen: 0 none, 1 fix, 2 feature, 3 breaking.

@@hint
`re.match(r"(\w+)(?:\([^)]*\))?(!)?:", subject)` captures the type and an optional `!`. For `BREAKING CHANGE:`, check every line of the whole message with `line.startswith(...)`.
:::

:::quiz structure-quiz Quick check
? Why use `logging` instead of `print` for diagnostics?
- [x] Levels let you turn detail on and off without editing code
- [x] Logs can be sent to files or monitoring tools
- [ ] It's faster to type
> And messages carry timestamps, module names and levels.

? Where should an API key live?
- [ ] In the source code, as a constant
- [x] In an environment variable or an ignored .env file
- [ ] In the README
> Anything committed to git should be treated as public.

? What does `--min-edge` become on the parsed args object?
- [ ] `args.min-edge`
- [x] `args.min_edge`
- [ ] `args.minEdge`
> argparse converts dashes to underscores.

? What does CI do?
- [x] Runs tests and checks automatically on every push or pull request
- [ ] Deploys code to production
- [ ] Writes tests for you
> Continuous deployment (CD) is the deploying part; CI is the checking part.

? You have pre-commit hooks running Ruff and mypy. Why run the same checks in CI too?
- [x] Hooks run on developers' machines and can be skipped or not installed; CI runs on every pull request regardless
- [ ] CI is faster
- [ ] pre-commit can't run mypy
> Hooks give fast feedback; CI is the gate.

? Your library renames a public function's argument. What kind of release is it under semantic versioning?
- [x] A major release: callers using the old name will break
- [ ] A minor release: it's only a rename
- [ ] A patch release
> Anything that can break existing callers is a breaking change.
:::

## What's next

You've now got every piece of a professional project. [Project: a tested bankroll tracker](/learn/professional-python/project-bankroll-tracker) puts them together.
