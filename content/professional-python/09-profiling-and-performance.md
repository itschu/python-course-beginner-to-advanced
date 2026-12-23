---
title: Profiling and performance
summary: Measure before you optimise. Time code properly with timeit, find hot spots with cProfile, track memory with tracemalloc, then speed things up in the order that pays off.
minutes: 65
kind: lesson
---

An online shop builds a traffic report every night from its web server's access logs: bytes served per hour and region, ignoring bots. It used to take a minute. Now the site is busier and it takes 40, and the report is late for the morning meeting.

A developer looks at the code, decides the regular expression "must be slow", spends a day rewriting it with string splitting, and saves 2%. The time was going somewhere else entirely.

Programmers are notoriously bad at guessing where time goes. The professional habit is the opposite of guessing: **measure, find the hot spot, fix that, measure again.** This lesson covers the tools for each step. Profiling is how you find a slow line; [Algorithms and complexity](/learn/professional-python/algorithms-and-complexity) is often how you fix it.

## Timing small pieces of code

`time.perf_counter()` is a high-resolution clock for measuring elapsed time. It's fine for timing a whole job, but single measurements of short snippets are noisy: other programs, the garbage collector and CPU frequency changes all add jitter.

The `timeit` module runs a snippet many times and lets you repeat the whole measurement. Take the **minimum** of the repeats: noise only ever makes things slower, so the fastest run is the best estimate of the code's real cost.

```python
import timeit
from datetime import datetime

stamp = "12/Mar/2026:09:15:02 +0000"

def hour_strptime():
    return datetime.strptime(stamp, "%d/%b/%Y:%H:%M:%S %z").hour

def hour_slice():
    return int(stamp[12:14])

assert hour_strptime() == hour_slice() == 9

for fn in (hour_strptime, hour_slice):
    best = min(timeit.repeat(fn, number=2_000, repeat=5)) / 2_000
    print(f"{fn.__name__:>14}: {best * 1e6:6.2f} µs per call")
```

Both give the hour, but parsing a full date is far more work than slicing two characters. (Slicing relies on the log format never changing, which is a real trade-off: `strptime` also *validates* the timestamp.) On the command line, `python -m timeit "int('12/Mar/2026:09:15:02'[12:14])"` does the same job.

Two clocks are worth knowing: `time.perf_counter()` measures wall-clock time (what the user waits for, including waiting for disks and networks), and `time.process_time()` measures CPU time used by your process. A program that's slow but uses little CPU is waiting on something, and profiling its Python code won't help; [Asyncio](/learn/professional-python/asyncio) and [Threads, processes and the GIL](/learn/professional-python/threads-processes-and-the-gil) cover that kind of slowness.

## Profiling with cProfile

`timeit` answers "how fast is this snippet?". A **profiler** answers "where does my whole program spend its time?". Python ships with one, `cProfile`, which records every function call.

Here is a version of the shop's report, with 10,000 synthetic log lines:

```python
import cProfile, pstats, random, re
from datetime import datetime

rng = random.Random(42)
IPS = [f"198.51.100.{i}" for i in range(1, 60)]
PATHS = ["/", "/products", "/products/42", "/basket", "/checkout", "/api/orders", "/login"]
AGENTS = ["Mozilla/5.0", "curl/8.4", "Googlebot/2.1", "Mozilla/5.0 (iPhone)", "python-httpx/0.27"]
lines = []
for i in range(10_000):
    minute = i // 40
    ts = f"12/Mar/2026:{9 + minute // 60:02}:{minute % 60:02}:{i % 60:02} +0000"
    lines.append(f'{rng.choice(IPS)} - - [{ts}] "GET {rng.choice(PATHS)} HTTP/1.1" '
                 f'{rng.choice([200, 200, 200, 304, 404, 500])} {rng.randint(200, 9000)} "-" "{rng.choice(AGENTS)}"')
print(lines[0])

KNOWN_BOTS = [f"Bot-{i}/1.0" for i in range(500)] + ["Googlebot/2.1", "curl/8.4"]
LINE_RE = r'(\S+) \S+ \S+ \[([^\]]+)\] "(\S+) (\S+) [^"]*" (\d{3}) (\d+) "[^"]*" "([^"]*)"'

def lookup_region(ip):
    """Stands in for a slow lookup, such as a geo-IP database."""
    h = 0
    for ch in ip * 8:
        h = (h * 31 + ord(ch)) % 1_000_003
    return ["north", "south", "east", "west"][h % 4]

def parse(line):
    ip, ts, method, path, status, size, agent = re.match(LINE_RE, line).groups()
    return ip, datetime.strptime(ts, "%d/%b/%Y:%H:%M:%S %z"), path, int(status), int(size), agent

def report(lines):
    totals = {}
    for line in lines:
        ip, when, path, status, size, agent = parse(line)
        if agent in KNOWN_BOTS:
            continue
        key = (when.hour, lookup_region(ip))
        totals[key] = totals.get(key, 0) + size
    return totals

profiler = cProfile.Profile()
result = profiler.runcall(report, lines)
stats = pstats.Stats(profiler).strip_dirs()
stats.sort_stats("tottime").print_stats(8)
```

The columns:

| Column | Meaning |
| --- | --- |
| `ncalls` | How many times the function was called. `317/1` means 317 calls in total, of which 1 was not recursive |
| `tottime` | Time spent **inside** the function itself, excluding functions it called |
| `percall` | `tottime / ncalls` |
| `cumtime` | Time spent in the function **including** everything it called |
| `percall` | `cumtime / ncalls` |

Read a profile like this:

1. **Sort by `cumtime`** to see which high-level step is expensive (`report` will be at the top, since it does everything).
2. **Sort by `tottime`** to find where the work actually happens. That's where you optimise.
3. Look at **`ncalls`**. A function called once per line of input is expected; one called 600,000 times (like `ord` here) shows a hot inner loop. `lookup_region` is called about 6,000 times for only 59 different IP addresses: the same answers computed again and again.
4. Notice what's **missing**. `agent in KNOWN_BOTS` scans a 502-item list for every line, but it isn't a function call, so its time is charged to `report`'s own `tottime`. A large `tottime` on a function that "does nothing itself" usually hides an expensive operator like this.

On the machine used to write this lesson, `lookup_region` and the `strptime` machinery (`_strptime` and friends) took most of the time, and `report`'s own `tottime` was the next largest. Your numbers will differ, especially in the browser, but the ranking is what you act on.

`cProfile` adds overhead to every function call, so a profiled program runs slower than normal, and code with many tiny calls looks relatively worse than it is. Use it to find *where*, then `timeit` or a plain clock to measure *how much* you gained.

On your own machine you can profile a whole script without changing it:

```bash
python -m cProfile -s cumtime report.py          # print the profile, sorted by cumulative time
python -m cProfile -o report.prof report.py      # save it for later analysis
```

A saved profile loads with `pstats.Stats("report.prof")`, and tools such as SnakeViz draw it as an interactive chart.

## Fixing the hot spots

Now fix what the profile showed, in order of size, and check that the answer is unchanged:

```python
import cProfile, functools, pstats, random, re, time
from datetime import datetime

rng = random.Random(42)
IPS = [f"198.51.100.{i}" for i in range(1, 60)]
PATHS = ["/", "/products", "/products/42", "/basket", "/checkout", "/api/orders", "/login"]
AGENTS = ["Mozilla/5.0", "curl/8.4", "Googlebot/2.1", "Mozilla/5.0 (iPhone)", "python-httpx/0.27"]
lines = []
for i in range(10_000):
    minute = i // 40
    ts = f"12/Mar/2026:{9 + minute // 60:02}:{minute % 60:02}:{i % 60:02} +0000"
    lines.append(f'{rng.choice(IPS)} - - [{ts}] "GET {rng.choice(PATHS)} HTTP/1.1" '
                 f'{rng.choice([200, 200, 200, 304, 404, 500])} {rng.randint(200, 9000)} "-" "{rng.choice(AGENTS)}"')

LINE_RE = r'(\S+) \S+ \S+ \[([^\]]+)\] "(\S+) (\S+) [^"]*" (\d{3}) (\d+) "[^"]*" "([^"]*)"'

def lookup_region(ip):
    h = 0
    for ch in ip * 8:
        h = (h * 31 + ord(ch)) % 1_000_003
    return ["north", "south", "east", "west"][h % 4]

# Before
KNOWN_BOTS = [f"Bot-{i}/1.0" for i in range(500)] + ["Googlebot/2.1", "curl/8.4"]

def report_before(lines):
    totals = {}
    for line in lines:
        ip, ts, method, path, status, size, agent = re.match(LINE_RE, line).groups()
        when = datetime.strptime(ts, "%d/%b/%Y:%H:%M:%S %z")
        if agent in KNOWN_BOTS:
            continue
        key = (when.hour, lookup_region(ip))
        totals[key] = totals.get(key, 0) + int(size)
    return totals

# After
BOT_SET = frozenset(KNOWN_BOTS)                    # 1. set membership instead of a list scan
LINE_PATTERN = re.compile(LINE_RE)                 # 2. compile once (a small win: re caches patterns anyway)
cached_region = functools.cache(lookup_region)     # 3. 59 IPs, so 59 lookups instead of thousands

def report_after(lines):
    totals = {}
    for line in lines:
        ip, ts, method, path, status, size, agent = LINE_PATTERN.match(line).groups()
        if agent in BOT_SET:                       # 4. skip bots before doing any more work
            continue
        hour = int(ts[12:14])                      # 5. we only need the hour
        key = (hour, cached_region(ip))
        totals[key] = totals.get(key, 0) + int(size)
    return totals

for fn in (report_before, report_after):
    start = time.perf_counter()
    result = fn(lines)
    print(f"{fn.__name__}: {time.perf_counter() - start:.3f} s")

assert report_before(lines) == report_after(lines), "the optimised version must give the same answer"
print("same result:", len(report_after(lines)), "hour/region totals")
print(cached_region.cache_info())
```

Each change came from the profile, and the final `assert` proves the report is unchanged. Optimisation without a correctness check is how fast, wrong code gets shipped.

Notice the order of the fixes. Caching and the set are algorithmic: they remove repeated work entirely. Slicing the hour is a micro-optimisation that trades validation for speed, so it deserves a comment and a test that fails if the log format ever changes.

## Sampling profilers and line profilers

`cProfile` instruments every call, which is precise but slows the program and can't attach to a running server. Two other kinds of tool are worth knowing; they run on your machine, not in the browser:

- **Sampling profilers** look at the program's stack many times a second and count where it is, which adds very little overhead and works on live processes. [py-spy](https://github.com/benfred/py-spy) is the usual choice:

```bash
py-spy top --pid 12345                       # a live "top" view of a running program
py-spy record -o profile.svg --pid 12345     # record a flame graph
py-spy record -o profile.svg -- python report.py
```

  On macOS it needs `sudo`. A **flame graph** shows call stacks as stacked bars, with width proportional to time: look for the widest bars near the top.

- **Line profilers** time each line of chosen functions. With [line_profiler](https://github.com/pyutils/line_profiler), decorate the function with `@profile` and run `kernprof -l -v report.py`, which prints hits, time and percentage for every line.

[Scalene](https://github.com/plasma-umass/scalene) combines CPU, memory and line-level profiling (`scalene run report.py`, then `scalene view`).

## Memory: tracemalloc

Slow programs are sometimes slow because they run out of memory and the machine starts swapping, or they're killed outright. `tracemalloc` tracks memory allocated by Python code:

```python
import tracemalloc

def log_lines(n):
    for i in range(n):
        yield f"198.51.100.{i % 250} - - [12/Mar/2026:09:00:00 +0000] \"GET /p/{i} HTTP/1.1\" 200 {i % 5000}"

def total_bytes_list(lines):
    rows = [line.split() for line in lines]          # holds every parsed line at once
    return sum(int(r[-1]) for r in rows)

def total_bytes_stream(lines):
    return sum(int(line.rsplit(" ", 1)[1]) for line in lines)   # one line at a time

for fn in (total_bytes_list, total_bytes_stream):
    tracemalloc.start()
    total = fn(log_lines(50_000))
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"{fn.__name__:>18}: total {total:,}, peak {peak / 1e3:,.0f} KB")
```

Same answer; the list version's peak memory grows with the file, while the streaming version's stays flat however long the log is. That's the payoff of [Iterators, generators and itertools](/learn/professional-python/iterators-and-generators), measured.

To find *where* memory goes, compare snapshots: `snapshot = tracemalloc.take_snapshot()` then `snapshot.statistics("lineno")[:10]` lists the lines that allocated the most.

## Making code faster, in order

When the profile shows a hot spot, try fixes roughly in this order. Each step is usually worth more than all the later ones combined.

1. **Do less work.** Better algorithms and data structures: a set instead of a list scan, a dict index instead of a nested loop, sorting once instead of every time.
2. **Don't repeat work.** Cache results (`functools.cache`), hoist work out of loops, filter early (skip bots *before* parsing their timestamps).
3. **Push loops into C.** Built-ins (`sum`, `min`, `sorted`, `str.join`, `collections.Counter`) and libraries like NumPy and pandas run their loops in compiled code:

```python
import timeit
import numpy as np

amounts = list(range(1, 200_001))
array = np.array(amounts, dtype=np.int64)

def python_loop():
    total = 0
    for a in amounts:
        total += a * a
    return total

def builtin_sum():
    return sum(a * a for a in amounts)

def numpy_vectorised():
    return int((array * array).sum())

assert python_loop() == builtin_sum() == numpy_vectorised()
for fn in (python_loop, builtin_sum, numpy_vectorised):
    best = min(timeit.repeat(fn, number=3, repeat=3)) / 3
    print(f"{fn.__name__:>17}: {best * 1000:7.2f} ms")
```

   On the machine used to write this lesson, NumPy was well over ten times faster than either Python version. Phase 3 is built on this idea.

4. **Do it in parallel or asynchronously**, if the work can be split: [Threads, processes and the GIL](/learn/professional-python/threads-processes-and-the-gil).
5. **Rewrite the hot spot in a compiled language.** A small Rust extension can be dramatically faster, and [Python and Rust with PyO3](/learn/rust-for-ml/python-and-rust-with-pyo3) in Phase 12 shows how. It's the most expensive option to build and maintain, so it comes last.

### Amdahl's law: what's the most you can gain?

If a part of the program takes a fraction **p** of the total time and you make it **s** times faster, the whole program speeds up by

$$
\text{speed-up} = \frac{1}{(1 - p) + p / s}
$$

```python
def overall_speedup(p, s):
    return 1 / ((1 - p) + p / s)

print(f"{overall_speedup(0.30, 10):.2f}x  (a 30% part made 10x faster)")
print(f"{overall_speedup(0.30, 1e9):.2f}x  (that part made instant)")
print(f"{overall_speedup(0.90, 2):.2f}x  (a 90% part made only 2x faster)")
```

Making a function that takes 30% of the time ten times faster gives only 1.37x overall; even deleting it entirely gives 1.43x. Halving the time of a 90% hot spot beats both. This is why you profile first: effort goes where `p` is large.

## Keeping it fast

Once code is fast, keep it that way.

- **Benchmarks in the repository.** `pytest-benchmark` (a pytest plugin) runs timing tests and compares them with saved results. Timing tests are noisy on shared CI machines, so compare against a generous threshold, or run them on dedicated hardware.
- **Count instead of time.** A test that asserts "the report makes at most 100 region lookups for 10,000 lines" never flakes and catches the regression that matters. The exercises below, and those in [Algorithms and complexity](/learn/professional-python/algorithms-and-complexity), test this way.
- **Profile in production.** Sampling profilers and application performance monitoring (APM) tools show where real users' time goes, which may not be what your test data suggests. [Observability](/learn/backend/observability) in Phase 8 covers this.

## Common mistakes

- **Optimising without profiling.** The day spent on the regex.
- **Profiling with toy data.** A quadratic step is invisible with 100 rows. Use realistic sizes.
- **Trusting one timing.** Repeat, take the minimum, and compare like with like (same machine, same data, warmed caches).
- **Optimising code that's waiting**, not computing. If wall time is far above CPU time, the program is waiting on a network or disk.
- **Breaking correctness.** Always compare results before and after.
- **Caching everything.** `functools.cache` never forgets: caching a function called with millions of distinct arguments is a memory leak. Use `lru_cache(maxsize=...)` when inputs are unbounded.
- **Micro-optimising unreadable code** for a 2% gain in a function that takes 1% of the runtime.

## Practice

:::exercise perf-amdahl Where should the effort go?
A profile shows what fraction of a job's runtime each step takes, and the team has estimated how many times faster each step could be made. Write:

- `overall_speedup(p, s)`: Amdahl's law for one step taking fraction `p`, made `s` times faster.
- `best_candidate(shares, speedups)`: `shares` maps step names to fractions of the runtime; `speedups` maps some of those steps to the factor by which they could be made faster. Return the name of the single step whose improvement gives the biggest overall speed-up. If two tie, return the alphabetically first.

@@starter
def overall_speedup(p, s):
    pass

def best_candidate(shares, speedups):
    pass

@@solution
def overall_speedup(p, s):
    return 1 / ((1 - p) + p / s)

def best_candidate(shares, speedups):
    return min(speedups, key=lambda name: (-overall_speedup(shares[name], speedups[name]), name))

@@tests
import math

def test_formula():
    """Amdahl's law"""
    assert math.isclose(overall_speedup(0.3, 10), 1 / (0.7 + 0.03))
    assert math.isclose(overall_speedup(0.5, 2), 4 / 3)
    assert math.isclose(overall_speedup(1.0, 4), 4)
    assert math.isclose(overall_speedup(0.25, 1), 1)

def test_big_share_beats_big_factor():
    """A modest gain on a big step beats a huge gain on a small one"""
    shares = {"parse": 0.7, "lookup": 0.2, "write": 0.1}
    assert best_candidate(shares, {"parse": 2, "lookup": 100}) == "parse"

def test_big_factor_can_win():
    """...but not always"""
    shares = {"parse": 0.4, "lookup": 0.6}
    assert best_candidate(shares, {"parse": 1.5, "lookup": 50}) == "lookup"

def test_only_listed_steps():
    """Only steps with an estimated speed-up are candidates"""
    shares = {"parse": 0.9, "write": 0.1}
    assert best_candidate(shares, {"write": 1000}) == "write"

def test_tie():
    """Ties go to the alphabetically first step"""
    shares = {"b": 0.5, "a": 0.5}
    assert best_candidate(shares, {"b": 3, "a": 3}) == "a"

@@hint
Compute `overall_speedup(shares[name], speedups[name])` for each name in `speedups` and pick the largest.

@@hint
`min(speedups, key=lambda n: (-speedup_of(n), n))` picks the largest speed-up, breaking ties alphabetically.
:::

:::exercise perf-read-profile Read a profile in code
Write two functions that work on a real `pstats.Stats` object. Use its `get_stats_profile()` method, which returns an object whose `func_profiles` attribute maps each function's name to a record with attributes `ncalls` (a string such as `"20"`, or `"317/1"` for recursive functions: total calls, then non-recursive calls), `tottime` and `cumtime`.

- `top_functions(stats, n)`: a list of the `n` function names with the largest `tottime`, largest first. Break ties by name, alphabetically.
- `call_count(stats, name)`: the **total** number of calls to the function `name`, as an int (the first number in `ncalls`). Return `0` if it wasn't called.

@@starter
def top_functions(stats, n):
    return []

def call_count(stats, name):
    return 0

@@solution
def top_functions(stats, n):
    profiles = stats.get_stats_profile().func_profiles
    ranked = sorted(profiles.items(), key=lambda item: (-item[1].tottime, item[0]))
    return [name for name, _ in ranked[:n]]

def call_count(stats, name):
    profile = stats.get_stats_profile().func_profiles.get(name)
    if profile is None:
        return 0
    return int(profile.ncalls.split("/")[0])

@@tests
import cProfile, pstats

def slow_part(n):
    total = 0
    for i in range(n):
        total += i * i % 7
    return total

def fast_part(n):
    return n * 2

def countdown(n):
    return 0 if n == 0 else countdown(n - 1)

def program():
    for _ in range(20):
        slow_part(20_000)
        fast_part(5)
    countdown(30)

def make_stats():
    p = cProfile.Profile()
    p.runcall(program)
    return pstats.Stats(p)

def test_top_function():
    """The heavy function is at the top"""
    assert top_functions(make_stats(), 1) == ["slow_part"]

def test_order_matches_profile():
    """Names are ordered by tottime, largest first"""
    stats = make_stats()
    profiles = stats.get_stats_profile().func_profiles
    expected = [name for name, _ in sorted(profiles.items(), key=lambda kv: (-kv[1].tottime, kv[0]))][:4]
    assert top_functions(stats, 4) == expected

def test_n_larger_than_profile():
    """Asking for more names than exist returns all of them"""
    stats = make_stats()
    assert len(top_functions(stats, 1000)) == len(stats.get_stats_profile().func_profiles)

def test_call_counts():
    """Call counts, including a recursive function"""
    stats = make_stats()
    assert call_count(stats, "slow_part") == 20
    assert call_count(stats, "fast_part") == 20
    assert call_count(stats, "countdown") == 31, "countdown(30) calls itself 30 times: 31 calls in total"
    assert call_count(stats, "never_called") == 0

@@hint
`stats.get_stats_profile().func_profiles` is a dict. Sort its items with `key=lambda item: (-item[1].tottime, item[0])`.

@@hint
For `"31/1"`, the total is the part before the slash: `int(ncalls.split("/")[0])` also works when there's no slash.
:::

:::exercise perf-cache-lookups Cut the lookups
`region_totals(lines, lookup_region)` sums bytes per region from access-log lines of the form `"<ip> <bytes>"`. `lookup_region` is passed in; in production it queries a slow geo-IP service.

The starter calls `lookup_region` once per line. Rewrite it so that it calls `lookup_region` **at most once per distinct IP address** in a single call to `region_totals`. Return a dict of region to total bytes. Lines that are blank or don't have exactly two fields are skipped.

Don't cache across separate calls to `region_totals`: the service's answers can change, so each report must ask afresh.

@@starter
def region_totals(lines, lookup_region):
    totals = {}
    for line in lines:
        parts = line.split()
        if len(parts) != 2:
            continue
        ip, size = parts
        region = lookup_region(ip)
        totals[region] = totals.get(region, 0) + int(size)
    return totals

@@solution
def region_totals(lines, lookup_region):
    regions = {}
    totals = {}
    for line in lines:
        parts = line.split()
        if len(parts) != 2:
            continue
        ip, size = parts
        if ip not in regions:
            regions[ip] = lookup_region(ip)
        region = regions[ip]
        totals[region] = totals.get(region, 0) + int(size)
    return totals

@@tests
import random

def make_lookup(table):
    calls = []
    def lookup(ip):
        calls.append(ip)
        return table[ip]
    return lookup, calls

TABLE = {f"10.0.0.{i}": ["north", "south", "east"][i % 3] for i in range(50)}

def lines_for(n, seed=1):
    rng = random.Random(seed)
    return [f"10.0.0.{rng.randrange(50)} {rng.randint(100, 5000)}" for _ in range(n)]

def expected(lines):
    out = {}
    for line in lines:
        parts = line.split()
        if len(parts) == 2:
            out[TABLE[parts[0]]] = out.get(TABLE[parts[0]], 0) + int(parts[1])
    return out

def test_totals():
    """Totals per region are correct"""
    lines = lines_for(2000)
    lookup, _ = make_lookup(TABLE)
    assert region_totals(lines, lookup) == expected(lines)

def test_one_lookup_per_ip():
    """5,000 lines from 50 IPs make at most 50 lookups"""
    lines = lines_for(5000, seed=2)
    lookup, calls = make_lookup(TABLE)
    region_totals(lines, lookup)
    assert len(calls) <= 50, f"{len(calls):,} lookups for 50 distinct IPs"
    assert len(calls) == len(set(calls)), "an IP was looked up twice"

def test_skips_bad_lines():
    """Blank and malformed lines are skipped without a lookup"""
    lookup, calls = make_lookup(TABLE)
    result = region_totals(["", "10.0.0.1 100", "garbage", "10.0.0.1 50 extra", "10.0.0.2 7"], lookup)
    assert result == {"south": 100, "east": 7}
    assert sorted(calls) == ["10.0.0.1", "10.0.0.2"]

def test_no_cache_between_reports():
    """A second report asks the service again (answers may have changed)"""
    lines = ["10.0.0.3 10", "10.0.0.3 20"]
    lookup, calls = make_lookup(TABLE)
    region_totals(lines, lookup)
    changed = dict(TABLE, **{"10.0.0.3": "west"})
    lookup2, calls2 = make_lookup(changed)
    assert region_totals(lines, lookup2) == {"west": 30}
    assert calls2 == ["10.0.0.3"]

@@hint
Keep a dict from IP to region *inside* the function. Only call `lookup_region` when the IP isn't in it yet.

@@hint
A `functools.cache` on a function defined at module level would remember answers between reports, which the last test forbids. A plain dict created at the start of `region_totals` doesn't.
:::

:::exercise perf-stream-memory Stream a large log
A data team's job sums bytes per HTTP status code from a huge access log. The starter reads every line into a list and parses them all before summing, so its memory grows with the file.

Rewrite `status_bytes(lines)` so it processes one line at a time. `lines` is any iterable of strings in the format `'<ip> "<method> <path>" <status> <bytes>'`, for example `'203.0.113.9 "GET /basket" 200 5120'`. Return a dict from status (int) to total bytes (int). Skip lines that don't end with two whole numbers.

The tests feed 200,000 lines from a generator and measure peak memory with `tracemalloc`; yours must stay under 1 MB.

@@starter
def status_bytes(lines):
    rows = []
    for line in list(lines):
        parts = line.rsplit(" ", 2)
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
            rows.append((int(parts[1]), int(parts[2])))
    totals = {}
    for status, size in rows:
        totals[status] = totals.get(status, 0) + size
    return totals

@@solution
def status_bytes(lines):
    totals = {}
    for line in lines:
        parts = line.rsplit(" ", 2)
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
            status, size = int(parts[1]), int(parts[2])
            totals[status] = totals.get(status, 0) + size
    return totals

@@tests
import tracemalloc

def generate(n):
    statuses = [200, 200, 200, 304, 404, 500]
    for i in range(n):
        yield f'203.0.113.{i % 200} "GET /products/{i}" {statuses[i % 6]} {(i * 37) % 9000}'

def expected(n):
    out = {}
    for line in generate(n):
        s, b = line.rsplit(" ", 2)[1:]
        out[int(s)] = out.get(int(s), 0) + int(b)
    return out

def test_small():
    """Sums bytes per status and skips malformed lines"""
    lines = ['1.2.3.4 "GET /" 200 100', '1.2.3.4 "GET /x" 404 7', 'broken line', '1.2.3.4 "GET /" 200 50',
             '1.2.3.4 "GET /" 200 -', '']
    assert status_bytes(lines) == {200: 150, 404: 7}

def test_large_correct():
    """Correct totals for 20,000 lines"""
    assert status_bytes(generate(20_000)) == expected(20_000)

def test_memory():
    """200,000 lines with a peak under 1 MB"""
    tracemalloc.start()
    try:
        result = status_bytes(generate(200_000))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert set(result) == {200, 304, 404, 500}
    assert peak < 1_000_000, f"peak memory was {peak / 1e6:.1f} MB; process one line at a time"

@@hint
Loop over `lines` directly instead of turning it into a list, and add each line's bytes to the totals straight away instead of collecting rows first.
:::

:::quiz perf-quiz Quick check
? A profile shows `report` with a large `tottime` but it only calls cheap functions. What's the likely cause?
- [ ] The profiler is broken
- [x] Expensive operations inside `report` that aren't function calls, such as `in` on a long list
- [ ] `report` is called too many times
> `tottime` counts work done in the function's own code. Operators like `in`, `+` on big strings and slicing run inside it.

? A nightly job takes 50 minutes, but `process_time()` shows only 3 minutes of CPU. What should you investigate first?
- [ ] Rewriting the hot loop in NumPy
- [x] What it's waiting for: network calls, database queries or disk
- [ ] Adding `functools.cache` everywhere
> Wall time far above CPU time means the program is mostly waiting. Concurrency or fewer round trips will help; faster Python won't.

? A step takes 20% of the runtime. What's the best possible overall speed-up from optimising only that step?
- [ ] 5x
- [x] 1.25x
- [ ] 2x
> Even if it became instant, the other 80% remains: 1 / 0.8 = 1.25.

? Your optimised function is 3x faster. What must you do before merging it?
- [x] Show it returns the same results as the old version on realistic data
- [ ] Nothing: faster is better
- [ ] Remove its tests, since they slow CI down
> Speed without correctness is a bug. Keep the old version as a reference in a test if you can.

? Why is `functools.cache` risky on a function called with user ids from web requests?
- [ ] It's slow
- [x] It keeps every distinct result forever, so memory grows without limit
- [ ] It only works on recursive functions
> Use `lru_cache(maxsize=...)` or a cache with expiry when the inputs are unbounded.
:::

## What's next

[Decorators and context managers](/learn/professional-python/decorators-and-context-managers) shows how tools like `functools.cache` and timing wrappers are built, and how to write your own.
