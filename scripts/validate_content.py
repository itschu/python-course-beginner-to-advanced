"""Validate every lesson in content/ (the main course and its electives; content/mobile has its own validator).

For each lesson file this script:
  * checks the frontmatter and block syntax (mirrors lib/lesson-parser.ts),
  * checks references between lessons: never "lesson 7" (link to it by title instead), and every
    /learn/<phase>/<lesson> or /electives/<elective>/<lesson> link must point to a lesson that exists
    (--allow-missing-links only lists links to lessons that aren't written yet),
  * runs every runnable ```python and ```rust block (it must not fail, unless marked expect-error),
  * runs each exercise's solution against its tests (all must pass),
  * runs each exercise's starter code against its tests (at least one must fail,
    otherwise the tests don't check anything).

Python runs through public/pyodide-harness.py (plus the MicroPython simulator in
public/micropython-sim.py), the same code the browser uses, in a temporary working
directory where "data/" points at public/data. Threads, subprocesses, network access and
listening sockets are disabled to mimic the browser (Pyodide has none of them), and, as in
Pyodide, loop.run_in_executor() and asyncio.to_thread() run the function inline.

Rust is compiled with the local rustc (edition 2024, debug mode, like the Rust
Playground the browser uses). Rust exercises are graded exactly as in
lib/rust-runner.ts: the code, then the tests inside `mod tests`, run as a test
binary. Rust code may only use the standard library, unless the cell is marked
```rust crates or the lesson sets `crates: true` in its frontmatter (needed for exercises):
then it may also use the crates in scripts/rust-crates/Cargo.toml, pinned to the Playground's
versions. Cargo builds them once into scripts/rust-crates/target/, and each cell is compiled
against them with rustc --extern. Mark anything else needing crates or hardware as ```rust static.
Runnable Rust must compile without warnings.

Lessons are checked in parallel worker processes (--jobs, default: a third of the CPU cores, at most 4),
longest first, with big phases split between workers. Each lesson's duration is remembered in
scripts/.validate-timings.json to plan the next run. If a worker crashes, the lesson it was running is
reported and the lessons after it are checked by a new worker. --jobs 1 checks everything in this process.

Usage:  python scripts/validate_content.py [--phase SLUG] [-k TEXT] [--jobs N] [--verbose]
                                           [--no-run] [--allow-missing-links] [--export-jobs PATH]
Needs:  the packages in scripts/requirements.txt; rustc and cargo for Rust
"""

from __future__ import annotations

import argparse
import asyncio
import asyncio.base_events
import concurrent.futures
import importlib.util
import io
import json
import os
import re
import runpy
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import warnings
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"  # --content replaces it (for testing the validator)
PUBLIC = ROOT / "public"
RUST_CRATES = ROOT / "scripts" / "rust-crates"
TIMINGS = ROOT / "scripts" / ".validate-timings.json"
FILE_RE = re.compile(r"^(\d+)-([a-z0-9-]+)\.md$")
FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})\s*([\w+-]*)\s*(.*)$")
DIRECTIVE_RE = re.compile(r"^:::(\w+)\s*(.*)$")
LESSON_NUMBER_RE = re.compile(r"\blessons? \d+", re.I)
# Site links such as (/learn/backend/caching) or (/electives/meme-coin-trading), not other sites' /learn/ pages.
LINK_RE = re.compile(r"(?<![\w/.-])/(learn|electives)/([a-z0-9-]+)(?:/([a-z0-9-]+))?")
CALLOUTS = {"note", "tip", "warning", "colab", "info"}
KINDS = {"lesson", "project", "checkpoint"}
TIMEOUT_SECONDS = 180
STARTER_SECONDS = 5
RUST_EDITION = "2024"
RUST_RUN_SECONDS = 20
LANGUAGES = {"python", "rust"}
OTHER_COURSES = "mobile"


@dataclass
class Exercise:
    id: str
    title: str
    starter: str
    solution: str
    tests: str
    line: int


@dataclass
class Lesson:
    path: Path
    meta: dict
    text: str = ""
    code_blocks: list[tuple[int, str, list[str]]] = field(default_factory=list)
    rust_blocks: list[tuple[int, str, list[str]]] = field(default_factory=list)
    exercises: list[Exercise] = field(default_factory=list)
    quiz_ids: list[str] = field(default_factory=list)


class ParseError(Exception):
    pass


def phase_slugs() -> list[str]:
    """Phases and electives, in curriculum order."""
    text = (CONTENT / "curriculum.ts").read_text()
    return re.findall(r'^\s{4}slug: "([a-z0-9-]+)"', text, flags=re.M)


def elective_languages() -> dict[str, str]:
    """Each elective's slug and the one language its lessons may use."""
    text = (CONTENT / "curriculum.ts").read_text()
    electives = text[text.index("export const electives"):] if "export const electives" in text else ""
    return dict(re.findall(r'^\s{4}slug: "([a-z0-9-]+)",.*?^\s{4}language: "(\w+)"', electives, flags=re.M | re.S))


def elective_slugs() -> set[str]:
    text = (CONTENT / "curriculum.ts").read_text()
    electives = text[text.index("export const electives"):] if "export const electives" in text else ""
    return set(re.findall(r'^\s{4}slug: "([a-z0-9-]+)"', electives, flags=re.M))


def rel(path: Path) -> Path:
    """A path as shown in messages: relative to the repository when it's inside it."""
    try:
        return path.relative_to(ROOT)
    except ValueError:
        return path


def existing_lessons() -> dict[str, set[str]]:
    """The lesson slugs on disk for every phase and elective, whatever --phase and -k select."""
    return {
        slug: {m.group(2) for p in (CONTENT / slug).glob("*.md") if (m := FILE_RE.match(p.name))}
        for slug in phase_slugs()
    }


def check_references(lesson: "Lesson", lessons: dict[str, set[str]], electives: set[str]) -> tuple[list[str], list[str]]:
    """Errors for "lesson 7"-style references, and links to lessons or phases that don't exist."""
    errors, missing = [], []
    where = rel(lesson.path)
    for number, line in enumerate(lesson.text.split("\n"), 1):
        for m in LESSON_NUMBER_RE.finditer(line):
            errors.append(f"{where}:{number}: '{m.group(0)}': lessons are renumbered as the course grows, so link to it "
                          "by title, e.g. [Hypothesis testing](/learn/math-for-ml/hypothesis-testing), or name it in code comments")
        for m in LINK_RE.finditer(line):
            kind, section, slug = m.groups()
            if (kind == "electives") != (section in electives) or section not in lessons:
                missing.append(f"{where}:{number}: {m.group(0)}: there's no {'elective' if kind == 'electives' else 'phase'} called {section!r}")
            elif slug and slug not in lessons[section]:
                missing.append(f"{where}:{number}: {m.group(0)}: there's no lesson {slug!r} in {section}")
    return errors, missing


def parse_frontmatter(text: str, path: Path) -> tuple[dict, str, int]:
    if not text.startswith("---\n"):
        raise ParseError(f"{path}: missing frontmatter")
    end = text.index("\n---\n", 4)
    meta = {}
    for line in text[4:end].splitlines():
        if not line.strip():
            continue
        key, _, value = line.partition(":")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif ": " in value or " #" in value:
            # The site parses frontmatter as YAML, where these break an unquoted value.
            raise ParseError(f"{path}: put the {key.strip()} in double quotes (it contains ': ' or ' #')")
        meta[key.strip()] = value
    body_start_line = text[: end + 5].count("\n") + 1
    return meta, text[end + 5 :], body_start_line


def is_fence_close(line: str, fence: str) -> bool:
    t = line.strip()
    return len(t) >= len(fence) and t[0] == fence[0] and re.fullmatch(r"`+|~+", t) is not None


def strip_blank(text: str) -> str:
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def parse_lesson(path: Path) -> Lesson:
    text = path.read_text()
    meta, body, offset = parse_frontmatter(text, path)
    for key in ("title", "summary", "minutes"):
        if not meta.get(key):
            raise ParseError(f"{path}: frontmatter is missing '{key}'")
    if meta.get("kind", "lesson") not in KINDS:
        raise ParseError(f"{path}: unknown kind {meta['kind']!r}")
    if meta.get("language", "python") not in LANGUAGES:
        raise ParseError(f"{path}: language must be python or rust")
    if meta.get("crates", "false") not in ("true", "false"):
        raise ParseError(f"{path}: crates must be true or false")
    lesson = Lesson(path=path, meta=meta, text=text)
    lines = body.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = FENCE_RE.match(line)
        if fence and fence.group(1) == "":
            marker, lang, info = fence.group(2), fence.group(3), fence.group(4)
            j = i + 1
            while j < len(lines) and not is_fence_close(lines[j], marker):
                j += 1
            if j >= len(lines):
                raise ParseError(f"{path}:{i + offset}: unclosed code fence")
            if lang in ("python", "py"):
                lesson.code_blocks.append((i + offset, "\n".join(lines[i + 1 : j]), info.split()))
            elif lang in ("rust", "rs"):
                lesson.rust_blocks.append((i + offset, "\n".join(lines[i + 1 : j]), info.split()))
            i = j + 1
            continue
        directive = DIRECTIVE_RE.match(line)
        if directive:
            kind, rest = directive.group(1), directive.group(2).strip()
            j = i + 1
            in_fence = None
            code_section = False
            body_lines = []
            while j < len(lines):
                l = lines[j]
                if not in_fence and l.strip() == ":::":
                    break
                if kind == "exercise" and not in_fence and re.fullmatch(r"@@\w+\s*", l):
                    code_section = l.strip()[2:] in ("starter", "solution", "tests")
                elif not code_section:
                    f = FENCE_RE.match(l)
                    if f:
                        if in_fence and is_fence_close(l, in_fence):
                            in_fence = None
                        elif not in_fence:
                            in_fence = f.group(2)
                body_lines.append(l)
                j += 1
            if j >= len(lines):
                raise ParseError(f"{path}:{i + offset}: unclosed :::{kind}")
            if kind == "exercise":
                lesson.exercises.append(parse_exercise(rest, body_lines, path, i + offset))
            elif kind == "quiz":
                lesson.quiz_ids.append(parse_quiz(rest, body_lines, path, i + offset))
            elif kind not in CALLOUTS:
                raise ParseError(f"{path}:{i + offset}: unknown block :::{kind}")
            i = j + 1
            continue
        i += 1
    ids = [e.id for e in lesson.exercises] + lesson.quiz_ids
    dupes = {x for x in ids if ids.count(x) > 1}
    if dupes:
        raise ParseError(f"{path}: duplicate ids {sorted(dupes)}")
    for x in ids:
        if not re.fullmatch(r"[a-z0-9-]{1,80}", x):
            raise ParseError(f"{path}: id {x!r} must be lowercase letters, digits and dashes")
    return lesson


def parse_exercise(rest: str, body: list[str], path: Path, line: int) -> Exercise:
    parts = rest.split()
    if not parts:
        raise ParseError(f"{path}:{line}: exercise needs an id")
    sections: dict[str, list[str]] = {"prompt": []}
    current = sections["prompt"]
    for l in body:
        m = re.fullmatch(r"@@(\w+)\s*", l)
        if m:
            name = m.group(1)
            if name == "hint":
                current = []
                continue
            if name not in ("starter", "solution", "tests"):
                raise ParseError(f"{path}:{line}: unknown section @@{name}")
            if name in sections:
                raise ParseError(f"{path}:{line}: duplicate @@{name}")
            current = sections[name] = []
            continue
        current.append(l)
    for name in ("starter", "solution", "tests"):
        if name not in sections:
            raise ParseError(f"{path}:{line}: exercise {parts[0]} is missing @@{name}")
    if not "\n".join(sections["prompt"]).strip():
        raise ParseError(f"{path}:{line}: exercise {parts[0]} has no prompt")
    return Exercise(
        id=parts[0],
        title=" ".join(parts[1:]) or "Exercise",
        starter=strip_blank("\n".join(sections["starter"])),
        solution=strip_blank("\n".join(sections["solution"])),
        tests=strip_blank("\n".join(sections["tests"])),
        line=line,
    )


def parse_quiz(rest: str, body: list[str], path: Path, line: int) -> str:
    parts = rest.split()
    if not parts:
        raise ParseError(f"{path}:{line}: quiz needs an id")
    questions = []
    for l in body:
        if l.startswith("? "):
            questions.append({"q": l[2:], "options": []})
        elif questions and re.match(r"^- \[( |x|X)\] ", l):
            questions[-1]["options"].append(l[3].lower() == "x")
    if not questions:
        raise ParseError(f"{path}:{line}: quiz {parts[0]} has no questions")
    for q in questions:
        if len(q["options"]) < 2 or not any(q["options"]):
            raise ParseError(f"{path}:{line}: quiz question {q['q']!r} needs 2+ options and a correct answer")
    return parts[0]


# ---------------------------------------------------------------- rust


def build_test_crate(code: str, tests: str) -> str:
    """Mirror of buildTestCrate in lib/rust-runner.ts."""
    indented = "\n".join("    " + l if l.strip() else l for l in tests.split("\n"))
    return f"{code}\n\n#[cfg(test)]\nmod tests {{\n    #![allow(unused_imports)]\n    use super::*;\n\n{indented}\n}}\n"


TEST_LINE_RE = re.compile(r"^test tests::(\w+)(?: - should panic)? \.\.\. (ok|FAILED|ignored)", re.M)


class RustSetupError(Exception):
    pass


def crate_names() -> set[str]:
    """The crates in scripts/rust-crates/Cargo.toml, as Rust code names them (tracing_subscriber)."""
    manifest = tomllib.loads((RUST_CRATES / "Cargo.toml").read_text())
    return {name.replace("-", "_") for name in manifest["dependencies"]}


_crate_flags: list[str] | None = None


def crate_flags() -> list[str]:
    """rustc arguments that make the crates in scripts/rust-crates available. Builds them on first use."""
    global _crate_flags
    if _crate_flags is None:
        if shutil.which("cargo") is None:
            raise RustSetupError("Rust code marked `crates` needs cargo: install Rust from https://rustup.rs")
        # Cargo only rebuilds what changed, and reports where every library is even when nothing did.
        proc = subprocess.run(
            ["cargo", "build", "--locked", "--message-format=json", "--manifest-path", str(RUST_CRATES / "Cargo.toml")],
            capture_output=True, text=True, timeout=1800,
        )
        if proc.returncode != 0:
            raise RustSetupError(f"couldn't build the crates in scripts/rust-crates:\n{proc.stderr[-3000:]}")
        names = crate_names()
        libraries = {}
        for line in proc.stdout.splitlines():
            message = json.loads(line)
            target = message.get("target", {})
            if message.get("reason") == "compiler-artifact" and target.get("name") in names and "lib" in target["kind"]:
                libraries[target["name"]] = next(f for f in message["filenames"] if f.endswith(".rlib"))
        deps = Path(next(iter(libraries.values()))).parent
        _crate_flags = ["-L", f"dependency={deps}"]
        for name, path in sorted(libraries.items()):
            _crate_flags += ["--extern", f"{name}={path}"]
    return _crate_flags


CRATE_ERROR_RE = re.compile(r"(?:unlinked crate|module or crate|crate for) `(\w+)`")


def crate_hint(stderr: str, crates: bool) -> str:
    """Explain a compile error caused by a crate the code can't use."""
    used = sorted(set(CRATE_ERROR_RE.findall(stderr)))
    known = crate_names()
    hints = []
    if not crates and any(name in known for name in used):
        hints.append(f"This code uses the crate(s) {', '.join(n for n in used if n in known)}, but unmarked Rust may only "
                     "use the standard library. Mark the cell ```rust crates (for exercises, set `crates: true` in the "
                     "frontmatter), or mark it ```rust static.")
    unknown = [name for name in used if name not in known]
    if unknown:
        hints.append(f"{', '.join(unknown)} isn't one of the crates in scripts/rust-crates/Cargo.toml. If the Rust "
                     "Playground offers it (https://play.rust-lang.org/meta/crates), add it there with the Playground's "
                     "version; if not (axum, sqlx, criterion and proptest aren't), mark the code ```rust static.")
    return "".join(f"\n{h}" for h in hints)


def rust_compile(source: str, workdir: Path, test: bool, crates: bool = False) -> tuple[bool, str, Path]:
    workdir.mkdir(parents=True, exist_ok=True)
    # Same file names as the Rust Playground: src/lib.rs for tests, src/main.rs for programs.
    src = workdir / ("lib.rs" if test else "main.rs")
    src.write_text(source)
    out = workdir / "prog"
    cmd = ["rustc", "--edition", RUST_EDITION, "-C", "debuginfo=0", "-o", str(out), str(src)]
    if test:
        cmd.insert(1, "--test")
    if crates:
        cmd += crate_flags()
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=workdir, timeout=300)
    return proc.returncode == 0, proc.stderr, out


def rust_run(binary: Path, args: list[str] | None = None) -> tuple[int | None, str, str, float]:
    t0 = time.perf_counter()
    try:
        proc = subprocess.run([str(binary), *(args or [])], capture_output=True, text=True, timeout=RUST_RUN_SECONDS)
        return proc.returncode, proc.stdout, proc.stderr, time.perf_counter() - t0
    except subprocess.TimeoutExpired:
        return None, "", f"timed out after {RUST_RUN_SECONDS}s", time.perf_counter() - t0


def has_warnings(stderr: str) -> bool:
    return re.search(r"^warning", stderr, flags=re.M) is not None


def check_rust_cell(rel: Path, line: int, code: str, info: list[str], workdir: Path, crates: bool) -> list[str]:
    errors = []
    expect_error = "expect-error" in info
    ok, stderr, binary = rust_compile(code, workdir, test=False, crates=crates)
    if not ok:
        if not expect_error:
            errors.append(f"{rel}:{line}: rust cell doesn't compile:\n{stderr[-2500:]}{crate_hint(stderr, crates)}")
        return errors
    if has_warnings(stderr) and "expect-warning" not in info:
        errors.append(f"{rel}:{line}: rust cell compiles with warnings learners would see:\n{stderr[-2000:]}")
    code_, out, err, _ = rust_run(binary)
    if (code_ == 0) == expect_error:
        what = "should fail but ran fine" if expect_error else f"failed (exit {code_}):\n{err[-1500:]}"
        errors.append(f"{rel}:{line}: rust cell {what}")
    return errors


def run_rust_tests(code: str, tests: str, workdir: Path, crates: bool) -> tuple[bool, str, dict[str, bool], float]:
    ok, stderr, binary = rust_compile(build_test_crate(code, tests), workdir, test=True, crates=crates)
    if not ok:
        return False, stderr, {}, 0.0
    _, out, err, seconds = rust_run(binary, ["--test-threads=1"])
    results = {m.group(1): m.group(2) == "ok" for m in TEST_LINE_RE.finditer(out) if m.group(2) != "ignored"}
    return True, stderr + err, results, seconds


def check_rust_exercise(rel: Path, ex: "Exercise", workdir: Path, crates: bool) -> list[str]:
    errors = []
    compiled, stderr, results, _ = run_rust_tests(ex.solution, ex.tests, workdir / "solution", crates)
    if not compiled:
        errors.append(f"{rel}:{ex.line}: exercise {ex.id}: solution + tests don't compile:\n{stderr[-2500:]}{crate_hint(stderr, crates)}")
    else:
        if re.search(r"^warning", stderr, flags=re.M):
            errors.append(f"{rel}:{ex.line}: exercise {ex.id}: solution compiles with warnings:\n{stderr[-2000:]}")
        if not results:
            errors.append(f"{rel}:{ex.line}: exercise {ex.id}: no tests ran")
        elif not all(results.values()):
            failed = [n for n, passed in results.items() if not passed]
            errors.append(f"{rel}:{ex.line}: exercise {ex.id}: solution fails tests {failed}")
    # A starter that doesn't compile counts as failing. Most starters use todo!() so learners
    # see test results, but some exercises are about fixing a compile error.
    compiled, stderr, results, seconds = run_rust_tests(ex.starter, ex.tests, workdir / "starter", crates)
    if compiled and results and all(results.values()):
        errors.append(f"{rel}:{ex.line}: exercise {ex.id}: starter code already passes every test")
    elif compiled and seconds > STARTER_SECONDS:
        errors.append(f"{rel}:{ex.line}: exercise {ex.id}: the starter takes over {STARTER_SECONDS}s to fail")
    return errors


def rust_jobs(lesson: "Lesson") -> list[tuple]:
    """The lesson's runnable Rust: (kind, line, cell code or exercise, info, may use crates)."""
    jobs = []
    lesson_crates = lesson.meta.get("crates") == "true"
    for line, code, info in lesson.rust_blocks:
        if "static" not in info:
            jobs.append(("cell", line, code, info, lesson_crates or "crates" in info))
    if lesson.meta.get("language", "python") == "rust":
        for ex in lesson.exercises:
            jobs.append(("exercise", ex.line, ex, None, lesson_crates))
    return jobs


def validate_rust(lessons: list["Lesson"], verbose: bool, threads: int) -> tuple[list[str], int, int]:
    """Compile and run every Rust cell and exercise in parallel (before threads are disabled)."""
    jobs = [(rel(lesson.path), *job) for lesson in lessons for job in rust_jobs(lesson)]
    if not jobs:
        return [], 0, 0
    if shutil.which("rustc") is None:
        return [f"{len(jobs)} Rust cells/exercises need rustc: install Rust from https://rustup.rs"], 0, 0
    if any(job[5] for job in jobs):
        try:
            crate_flags()  # build the crates once, before the threads below need them
        except RustSetupError as exc:
            return [str(exc)], 0, 0
    base = Path(tempfile.mkdtemp(prefix="pypath-rust-"))

    def work(index_job):
        index, (where, kind, line, payload, info, crates) = index_job
        workdir = base / str(index)
        if kind == "cell":
            return check_rust_cell(where, line, payload, info, workdir, crates)
        return check_rust_exercise(where, payload, workdir, crates)

    errors: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
        for result in pool.map(work, enumerate(jobs)):
            errors.extend(result)
    shutil.rmtree(base, ignore_errors=True)
    cells = sum(1 for j in jobs if j[1] == "cell")
    if verbose:
        print(f"  rust: {cells} cells, {len(jobs) - cells} exercises", file=sys.stderr)
    return errors, cells, len(jobs) - cells


# ---------------------------------------------------------------- execution


def warm_matplotlib_font_cache() -> None:
    """Build Matplotlib's font cache before the sandbox, if it's missing.

    Matplotlib builds the cache on its first import and starts a timer thread while it does, which the
    sandbox would refuse: on a fresh machine every plotting cell would fail with "can't start new thread".
    """
    spec = importlib.util.find_spec("matplotlib")
    if spec is None or spec.origin is None:
        return
    os.environ.setdefault("MPLBACKEND", "AGG")  # as public/pyodide-harness.py does
    import matplotlib

    version = re.search(r"__version__ = (\d+)", Path(spec.origin).with_name("font_manager.py").read_text())
    if version and (Path(matplotlib.get_cachedir()) / f"fontlist-v{version.group(1)}.json").exists():
        return
    import matplotlib.font_manager  # noqa: F401  (builds and saves the cache)


def sandbox_like_browser() -> None:
    # Pyodide has no OpenMP threads, so libraries like scikit-learn use one thread
    # (and joblib then runs sequentially instead of starting a thread pool).
    os.environ["OMP_NUM_THREADS"] = "1"
    # One core, as in Pyodide. Otherwise joblib (used by lightgbm and scikit-learn) runs a subprocess to count
    # the physical cores, which the sandbox refuses, and warns.
    os.environ["LOKY_MAX_CPU_COUNT"] = "1"

    def no_threads(self, *args, **kwargs):
        raise RuntimeError("can't start new thread (threads are not available in the browser runner)")

    def no_network(self, *args, **kwargs):
        raise OSError("network access is not available in this validator")

    def no_servers(self, *args, **kwargs):
        raise OSError("the browser runner has no sockets, so code can't listen for connections")

    def no_processes(*args, **kwargs):
        raise OSError("the browser runner can't start processes (emscripten does not support processes)")

    def run_inline(self, executor, func, *args):
        # What Pyodide's event loop does: with no threads, the function runs straight away.
        future = self.create_future()
        try:
            future.set_result(func(*args))
        except BaseException as exc:
            future.set_exception(exc)
        return future

    threading.Thread.start = no_threads  # type: ignore[method-assign]
    socket.socket.connect = no_network  # type: ignore[method-assign]
    socket.socket.bind = no_servers  # type: ignore[method-assign]
    socket.socket.listen = no_servers  # type: ignore[method-assign]
    subprocess.Popen._execute_child = no_processes  # type: ignore[attr-defined]
    for name in ("system", "fork", "forkpty", "posix_spawn", "posix_spawnp", "execv", "execve"):
        if hasattr(os, name):
            setattr(os, name, no_processes)
    asyncio.base_events.BaseEventLoop.run_in_executor = run_inline  # type: ignore[method-assign]

    # Pyodide is built without OpenSSL, so hashlib lacks the functions that need it.
    import hashlib

    for name in ("pbkdf2_hmac", "scrypt"):
        if hasattr(hashlib, name):
            delattr(hashlib, name)


class Timeout(Exception):
    pass


def run(harness: dict, code: str, tests: str | None = None) -> tuple[dict, str]:
    def on_alarm(signum, frame):
        raise Timeout()

    signal.signal(signal.SIGALRM, on_alarm)
    signal.alarm(TIMEOUT_SECONDS)
    buffer = io.StringIO()
    real_stdout, real_stderr = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = buffer
    with warnings.catch_warnings(record=True) as caught:
        for category in (FutureWarning, DeprecationWarning, PendingDeprecationWarning):
            warnings.simplefilter("always", category)
        try:
            result = json.loads(asyncio.run(harness["_pp_run"](code, tests)))
        except Timeout:
            result = {"ok": False, "error": f"timed out after {TIMEOUT_SECONDS}s", "tests": None}
        finally:
            sys.stdout, sys.stderr = real_stdout, real_stderr
            signal.alarm(0)
    deprecations = sorted({
        f"{w.category.__name__}: {str(w.message).splitlines()[0][:200]}"
        for w in caught
        if issubclass(w.category, (FutureWarning, DeprecationWarning, PendingDeprecationWarning))
        and "asyncio" not in (w.filename or "")
    })
    result["deprecations"] = deprecations
    # Learners see every other warning in the output panel too, so flag those as well.
    result["warnings"] = sorted({
        f"{w.category.__name__}: {str(w.message).splitlines()[0][:200]}"
        for w in caught
        if not issubclass(w.category, (FutureWarning, DeprecationWarning, PendingDeprecationWarning))
        and "asyncio" not in (w.filename or "")
        and "non-interactive" not in str(w.message)
    })
    return result, buffer.getvalue()


def summarize_tests(tests: list[dict] | None) -> str:
    if not tests:
        return "no tests ran"
    return "; ".join(f"{t['name']}: {'ok' if t['passed'] else t['error']}" for t in tests)


def export_jobs(lessons: list[Lesson], path: Path, errors: list[str]) -> int:
    """Jobs for checking the content in real Pyodide (see scripts/check_pyodide.mjs)."""
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    jobs = []
    for lesson in lessons:
        where = str(rel(lesson.path))
        for line, code, info in lesson.code_blocks:
            if "static" not in info:
                jobs.append({"where": f"{where}:{line}", "code": code, "tests": None,
                             "expect": "error" if "expect-error" in info else "ok"})
        for ex in lesson.exercises if lesson.meta.get("language", "python") == "python" else []:
            jobs.append({"where": f"{where}:{ex.line} {ex.id} (solution)", "code": ex.solution, "tests": ex.tests, "expect": "pass"})
            jobs.append({"where": f"{where}:{ex.line} {ex.id} (starter)", "code": ex.starter, "tests": ex.tests, "expect": "fail"})
    path.write_text(json.dumps(jobs))
    print(f"wrote {len(jobs)} jobs to {path}", file=sys.stderr)
    return 0


def runs_python(lesson: Lesson) -> bool:
    return any("static" not in info for _, _, info in lesson.code_blocks) or (
        lesson.meta.get("language", "python") == "python" and bool(lesson.exercises))


def start_python() -> dict:
    """Load the harness in a browser-like sandbox. This can't be undone, so the Rust checks run first."""
    workdir = Path(tempfile.mkdtemp(prefix="pypath-validate-"))
    (workdir / "data").symlink_to(PUBLIC / "data", target_is_directory=True)
    os.chdir(workdir)
    warm_matplotlib_font_cache()
    sandbox_like_browser()
    harness = runpy.run_path(str(PUBLIC / "pyodide-harness.py"))
    runpy.run_path(str(PUBLIC / "micropython-sim.py"), run_name="micropython_sim")
    return harness


def check_python_lesson(harness: dict, lesson: Lesson) -> tuple[list[str], int, int]:
    errors: list[str] = []
    where = rel(lesson.path)
    cells = exercises = 0
    for line, code, info in lesson.code_blocks:
        if "static" in info:
            continue
        cells += 1
        result, out = run(harness, code)
        expect_error = "expect-error" in info
        if result["ok"] == expect_error:
            what = "should raise an error but ran fine" if expect_error else f"raised:\n{result['error']}"
            errors.append(f"{where}:{line}: code cell {what}\n--- output ---\n{out[-1500:]}")
        for d in result["deprecations"]:
            errors.append(f"{where}:{line}: code cell uses a deprecated API: {d}")
        if "expect-warning" not in info:
            for w in result["warnings"]:
                errors.append(f"{where}:{line}: code cell shows learners a warning: {w}")
    for ex in lesson.exercises if lesson.meta.get("language", "python") == "python" else []:
        exercises += 1
        result, out = run(harness, ex.solution, ex.tests)
        for d in result["deprecations"]:
            errors.append(f"{where}:{ex.line}: exercise {ex.id} uses a deprecated API: {d}")
        for w in result["warnings"]:
            errors.append(f"{where}:{ex.line}: exercise {ex.id}: solution shows learners a warning: {w}")
        if not result["ok"]:
            errors.append(f"{where}:{ex.line}: exercise {ex.id}: solution raised:\n{result['error']}")
        elif not result["tests"] or not all(t["passed"] for t in result["tests"]):
            errors.append(f"{where}:{ex.line}: exercise {ex.id}: solution fails tests: {summarize_tests(result['tests'])}")
        t0 = time.perf_counter()
        result, _ = run(harness, ex.starter, ex.tests)
        if result["ok"] and result["tests"] and all(t["passed"] for t in result["tests"]):
            errors.append(f"{where}:{ex.line}: exercise {ex.id}: starter code already passes every test")
        if time.perf_counter() - t0 > STARTER_SECONDS:
            # In the browser the learner would wait for the 60-second timeout.
            errors.append(f"{where}:{ex.line}: exercise {ex.id}: the starter takes over {STARTER_SECONDS}s to fail; "
                          "make the tests fail fast (e.g. count calls and stop early)")
    return errors, cells, exercises


def check_lessons(lessons: list[Lesson], verbose: bool, rust_threads: int, skip_rust: bool, record) -> None:
    """Run the lessons' Rust, then their Python, in this process. record() receives each result:
    {"rust": True, ...} once, then {"lesson": path, ...} per lesson, each with errors, cells and exercises."""
    if not skip_rust:
        errors, cells, exercises = validate_rust(lessons, verbose, rust_threads)
        record({"rust": True, "errors": errors, "cells": cells, "exercises": exercises})
    harness = start_python() if any(runs_python(lesson) for lesson in lessons) else None
    for lesson in lessons:
        started = time.perf_counter()
        errors, cells, exercises = check_python_lesson(harness, lesson) if harness else ([], 0, 0)
        seconds = time.perf_counter() - started
        record({"lesson": str(lesson.path), "errors": errors, "cells": cells, "exercises": exercises, "seconds": seconds})
        if verbose:
            print(f"  {rel(lesson.path)} ({seconds:.1f}s)", file=sys.stderr)


# ---------------------------------------------------------------- parallel workers


def default_jobs() -> int:
    """A third of the cores, at most 4: fast, and leaves room for whatever else the machine is doing."""
    return max(1, min(4, (os.cpu_count() or 1) // 3))


@dataclass
class Unit:
    """Lessons checked by one worker process, in course order."""
    lessons: list[Lesson]
    cost: float
    skip_rust: bool = False

    def label(self) -> str:
        parts: dict[str, list[str]] = {}
        for lesson in self.lessons:
            parts.setdefault(lesson.path.parent.name, []).append(lesson.path.name.split("-")[0])
        return ", ".join(f"{phase} {nums[0]}" + (f"-{nums[-1]}" if len(nums) > 1 else "") for phase, nums in parts.items())


def plan_units(lessons: list[Lesson], jobs: int, rust_threads: int) -> list[Unit]:
    """Split the lessons into runs of similar length, longest first. Lessons keep their order within a unit,
    so a big phase is split into consecutive parts and small neighbouring phases share a worker."""
    try:
        timings = json.loads(TIMINGS.read_text())
    except (OSError, ValueError):
        timings = {}

    def cost(lesson: Lesson) -> float:
        python = timings.get(str(rel(lesson.path)))
        if python is None:  # never timed: guess from the amount of Python
            python = 0.15 * sum("static" not in info for _, _, info in lesson.code_blocks) + 0.4 * len(lesson.exercises)
        return 0.05 + python + 0.6 * len(rust_jobs(lesson)) / rust_threads

    costs = [cost(lesson) for lesson in lessons]
    # About two units per worker, so the longest-first order can even out the finishing times.
    limit = max(sum(costs) / (2 * jobs), 3.0)
    units: list[Unit] = []
    for lesson, c in zip(lessons, costs):
        if not units or units[-1].cost + c > limit:
            units.append(Unit([], 0.0))
        units[-1].lessons.append(lesson)
        units[-1].cost += c
    return sorted(units, key=lambda u: u.cost, reverse=True)


def run_in_workers(lessons: list[Lesson], jobs: int, verbose: bool) -> tuple[list[str], int, int]:
    rust_threads = max(2, (os.cpu_count() or 2) // jobs)
    queue = plan_units(lessons, jobs, rust_threads)
    if any(runs_python(lesson) for lesson in lessons):
        warm_matplotlib_font_cache()  # once here, rather than in every worker at the same time
    print(f"Checking {len(lessons)} lessons in {len(queue)} parts, {jobs} at a time.", file=sys.stderr)
    tmp = Path(tempfile.mkdtemp(prefix="pypath-workers-"))
    errors: list[str] = []
    cells = exercises = 0
    timings: dict[str, float] = {}
    running: dict[int, tuple[Unit, subprocess.Popen, Path, Path, float]] = {}
    started_units = 0

    def start(unit: Unit) -> None:
        nonlocal started_units
        started_units += 1
        result, log = tmp / f"{started_units}.jsonl", tmp / f"{started_units}.log"
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", str(result), "--content", str(CONTENT),
               "--rust-threads", str(rust_threads),
               "--files", ",".join(f"{l.path.parent.name}/{l.path.name}" for l in unit.lessons)]
        if unit.skip_rust:
            cmd.append("--skip-rust")
        if verbose:
            cmd.append("--verbose")
        with open(log, "w") as out:
            proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        running[started_units] = (unit, proc, result, log, time.perf_counter())

    def finish(unit: Unit, proc: subprocess.Popen, result: Path, log: Path, began: float) -> None:
        nonlocal cells, exercises
        records = []
        for line in (result.read_text().splitlines() if result.exists() else []):
            try:
                records.append(json.loads(line))
            except ValueError:
                pass  # a line cut short by a crash
        before = len(errors)
        for r in records:
            errors.extend(r["errors"])
            cells += r["cells"]
            exercises += r["exercises"]
            if "lesson" in r:
                timings[str(rel(Path(r["lesson"])))] = round(r["seconds"], 2)
        done = {r["lesson"] for r in records if "lesson" in r}
        missing = [l for l in unit.lessons if str(l.path) not in done]
        output = log.read_text(errors="replace")
        if proc.returncode != 0 or missing:
            code = proc.returncode
            how = f"killed by {signal.Signals(-code).name}" if code < 0 else f"exit code {code}"
            tail = "\n".join(output.rstrip().splitlines()[-25:])
            rust_done = unit.skip_rust or any("rust" in r for r in records)
            if not missing:
                errors.append(f"the worker checking {unit.label()} failed at the end ({how}):\n{tail}")
            elif not rust_done:
                errors.append(f"the worker checking {unit.label()} crashed ({how}) before it finished the Rust code, so "
                              f"these lessons weren't checked: {', '.join(str(rel(l.path)) for l in missing)}. (Renaming a lesson "
                              f"while the validator runs also does this: run it again.)\n"
                              f"--- its last output ---\n{tail}")
            else:
                errors.append(f"{rel(missing[0].path)}: the validator crashed ({how}) while running this lesson, so it "
                              f"wasn't fully checked. Look for code that kills Python (os._exit, a segfault in a C "
                              f"extension, running out of memory).\n--- last output ---\n{tail}")
                if missing[1:]:  # check the rest in a new worker
                    queue.append(Unit(missing[1:], 0.0, skip_rust=True))
        problems = len(errors) - before
        status = f"{problems} problem(s)" if problems else "ok"
        print(f"  {unit.label()}: {len(unit.lessons)} lessons, {time.perf_counter() - began:.1f}s, {status}", file=sys.stderr)
        if verbose and output.strip():
            print("    " + output.rstrip().replace("\n", "\n    "), file=sys.stderr)

    try:
        while queue or running:
            while queue and len(running) < jobs:
                start(queue.pop(0))
            time.sleep(0.05)
            for key, (unit, proc, result, log, began) in list(running.items()):
                if proc.poll() is not None:
                    del running[key]
                    finish(unit, proc, result, log, began)
    finally:
        for unit, proc, *_ in running.values():
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)

    if CONTENT == ROOT / "content":
        try:
            saved = json.loads(TIMINGS.read_text())
        except (OSError, ValueError):
            saved = {}
        TIMINGS.write_text(json.dumps({**saved, **timings}, indent=0, sort_keys=True) + "\n")
    # Report problems in course order, whichever worker found them first.
    order = {str(rel(lesson.path)): i for i, lesson in enumerate(lessons)}
    errors.sort(key=lambda e: order.get(e.split(":")[0], -1))
    return errors, cells, exercises


def worker_main(args) -> int:
    """Check the lessons in --files, appending one JSON line per result to the --worker file."""
    lessons = [parse_lesson(CONTENT / name) for name in args.files.split(",")]
    with open(args.worker, "a") as out:
        def record(result: dict) -> None:
            out.write(json.dumps(result) + "\n")
            out.flush()

        check_lessons(lessons, args.verbose, args.rust_threads, args.skip_rust, record)
    return 0


def main() -> int:
    global CONTENT
    parser = argparse.ArgumentParser(description="Check every lesson of the main course and its electives.")
    parser.add_argument("--phase")
    parser.add_argument("-k", dest="keyword")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--no-run", action="store_true", help="only check syntax and links")
    parser.add_argument("--jobs", type=int, default=default_jobs(),
                        help=f"worker processes checking lessons at once (default here: {default_jobs()}); 1 runs everything in this process")
    parser.add_argument("--allow-missing-links", action="store_true",
                        help="list links to lessons that don't exist yet instead of failing (while a phase is being written)")
    parser.add_argument("--export-jobs", metavar="PATH",
                        help="write every runnable cell and exercise to a JSON file for scripts/check_pyodide.mjs, then exit")
    parser.add_argument("--content", type=Path, help="check this content folder instead of content/ (for testing the validator)")
    # Used by the worker processes that --jobs starts.
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--files", help=argparse.SUPPRESS)
    parser.add_argument("--rust-threads", type=int, default=os.cpu_count() or 4, help=argparse.SUPPRESS)
    parser.add_argument("--skip-rust", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.content:
        CONTENT = args.content.resolve()
    if args.worker:
        return worker_main(args)

    slugs = phase_slugs()
    # content/mobile/ is the mobile course, checked by scripts/validate_mobile.mjs.
    unknown_dirs = {p.name for p in CONTENT.iterdir() if p.is_dir()} - set(slugs) - {OTHER_COURSES}
    errors: list[str] = []
    if unknown_dirs:
        errors.append(f"content folders not listed in curriculum.ts: {sorted(unknown_dirs)}")

    only_language = elective_languages()
    known, electives = existing_lessons(), elective_slugs()
    missing_links: list[str] = []
    lessons: list[Lesson] = []
    for slug in slugs:
        if args.phase and slug != args.phase:
            continue
        folder = CONTENT / slug
        if not folder.exists():
            continue
        orders = set()
        for path in sorted(folder.iterdir()):
            if path.suffix != ".md":
                continue
            m = FILE_RE.match(path.name)
            if not m:
                errors.append(f"{path}: file name must look like 01-lesson-slug.md")
                continue
            if m.group(1) in orders:
                errors.append(f"{path}: duplicate lesson number {m.group(1)}")
            orders.add(m.group(1))
            if args.keyword and args.keyword not in str(path):
                continue
            try:
                lesson = parse_lesson(path)
            except ParseError as exc:
                errors.append(str(exc))
                continue
            lessons.append(lesson)
            reference_errors, missing = check_references(lesson, known, electives)
            errors.extend(reference_errors)
            missing_links.extend(missing)
            language = only_language.get(slug)
            if language:
                where = rel(path)
                if lesson.meta.get("language", "python") != language:
                    errors.append(f"{where}: lessons in this elective need 'language: {language}' in the frontmatter")
                others = lesson.code_blocks if language == "rust" else lesson.rust_blocks
                for line, _, _ in others:
                    errors.append(f"{where}:{line}: this elective only allows {language} code")
    if not args.allow_missing_links:
        errors.extend(f"{m} (use --allow-missing-links while the target is being written)" for m in missing_links)

    if args.export_jobs:
        return export_jobs(lessons, Path(args.export_jobs), errors)

    counts = {"lessons": len(lessons), "cells": 0, "exercises": 0}
    if not args.no_run:
        jobs = max(1, args.jobs)
        if jobs > 1 and len(plan_units(lessons, jobs, 1)) > 1:
            run_errors, cells, exercises = run_in_workers(lessons, jobs, args.verbose)
            errors.extend(run_errors)
            counts["cells"] += cells
            counts["exercises"] += exercises
        else:
            def record(result: dict) -> None:
                errors.extend(result["errors"])
                counts["cells"] += result["cells"]
                counts["exercises"] += result["exercises"]

            check_lessons(lessons, args.verbose, args.rust_threads, False, record)

    print(
        f"Checked {counts['lessons']} lessons, {counts['cells']} code cells, {counts['exercises']} exercises.",
        file=sys.stderr,
    )
    if missing_links and args.allow_missing_links:
        print(f"\n{len(missing_links)} link(s) to lessons that don't exist yet (allowed by --allow-missing-links):",
              file=sys.stderr)
        for m in missing_links:
            print(f"  {m}", file=sys.stderr)
    if errors:
        print(f"\n{len(errors)} problem(s):\n", file=sys.stderr)
        for e in errors:
            print(f"✗ {e}\n", file=sys.stderr)
        return 1
    print("All content is valid.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
