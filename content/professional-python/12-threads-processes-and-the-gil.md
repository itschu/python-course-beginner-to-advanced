---
title: Threads, processes and the GIL
summary: Use threads for blocking I/O and processes for CPU-heavy work, understand the GIL and free-threaded Python, and prevent race conditions and deadlocks with locks and lock ordering.
minutes: 65
kind: lesson
---

An insurance company processes scanned claim forms overnight. Each form is downloaded from a document store (about 0.1 seconds of waiting) and then run through field extraction (about 0.06 seconds of pure-Python number crunching). On a test batch of 48 claims the job takes 7.6 seconds. A developer wraps the extraction step in a pool of eight threads to use the server's cores, and the job still takes 7.7 seconds. A colleague puts the *downloads* in threads instead, and it drops to under 3 seconds.

Both changes were "add threads". One did nothing and one transformed the job, and the reason is the difference between **waiting** and **computing**, plus a piece of CPython called the GIL. This lesson explains both, shows when to use threads, processes or [asyncio](/learn/professional-python/asyncio), and covers the bugs that appear the moment two threads share data: race conditions and deadlocks.

:::warning Threads and processes don't run in the browser
The browser runs Python on a single thread and can't start processes, so the code in this lesson that uses `threading`, `ThreadPoolExecutor` or `ProcessPoolExecutor` is shown, not run. Run it on your own computer: save it as a `.py` file and run `uv run python file.py` (see [Set up Python on your computer](/learn/professional-python/your-python-setup)). The timings quoted come from running it on a 10-core laptop (Apple M1 Pro) with Python 3.14. The concepts are then practised with simulations that do run here.
:::

## Waiting versus computing

Every slow program is slow for one of two reasons:

- **I/O-bound**: it's waiting for something outside the CPU. Network requests, database queries, disk reads, a slow API. The CPU sits idle. Doing more at once helps, because waits can overlap.
- **CPU-bound**: it's computing. Parsing, maths in pure Python, compression, image processing. The CPU is busy the whole time. The only way to go faster is more cores working at the same time (or less work).

Measure before you guess: if a job takes 10 seconds of wall-clock time but only 1 second of CPU time (`time.process_time()` measures CPU time), it's mostly waiting. [Profiling and performance](/learn/professional-python/profiling-and-performance) shows the tools.

## Threads and the GIL

A **thread** is a separate flow of execution inside the same process. All threads share the process's memory: the same variables, objects and open files. The operating system decides when each one runs, and can switch between them at almost any moment.

Standard CPython has a **global interpreter lock (GIL)**: only one thread can execute Python bytecode at a time. A thread holding the GIL lets go of it when it **blocks** on I/O (a socket read, `time.sleep`, a file read) and, for CPU-bound threads, every few milliseconds so the others get a turn:

```python
import sys

print("GIL enabled:", sys._is_gil_enabled())
print("a busy thread is asked to hand over the GIL every", sys.getswitchinterval(), "seconds")
```

So threads give you:

- **Real speed-ups for I/O-bound work.** While one thread waits on the network, it isn't holding the GIL, and another thread runs.
- **No speed-up for pure-Python CPU work.** The threads take turns on one core.
- **Speed-ups for CPU work done inside C extensions that release the GIL.** NumPy's large array operations, `hashlib` on big inputs, `zlib` compression and many image libraries drop the GIL while they compute.

Here's the measurement, with four CPU-bound jobs (counting primes in pure Python) and eight I/O-bound ones (`time.sleep(0.2)` standing in for a download):

```python static
import time
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor

def count_primes(limit):
    """CPU-bound: pure Python, holds the GIL the whole time."""
    count = 0
    for n in range(2, limit):
        if all(n % d for d in range(2, int(n ** 0.5) + 1)):
            count += 1
    return count

def fake_download(n):
    time.sleep(0.2)          # I/O-bound: a blocked thread releases the GIL
    return n

def timed(label, fn):
    start = time.perf_counter()
    fn()
    print(f"{label:<26} {time.perf_counter() - start:5.2f} s")

if __name__ == "__main__":
    jobs = [250_000] * 4
    timed("CPU, one after another", lambda: [count_primes(j) for j in jobs])
    with ThreadPoolExecutor(max_workers=4) as pool:
        timed("CPU, 4 threads", lambda: list(pool.map(count_primes, jobs)))
    with ProcessPoolExecutor(max_workers=4) as pool:
        timed("CPU, 4 processes", lambda: list(pool.map(count_primes, jobs)))
    timed("I/O, one after another", lambda: [fake_download(n) for n in range(8)])
    with ThreadPoolExecutor(max_workers=8) as pool:
        timed("I/O, 8 threads", lambda: list(pool.map(fake_download, range(8))))
```

```text
CPU, one after another      1.52 s
CPU, 4 threads              1.54 s
CPU, 4 processes            0.46 s
I/O, one after another      1.63 s
I/O, 8 threads              0.21 s
```

Four threads did the CPU work no faster than one. Four **processes** did it 3.3 times faster: each process is a separate Python interpreter with its own GIL, so they genuinely run in parallel. (Not 4 times faster: starting processes and sending work to them costs time.) For the I/O work, eight threads overlapped the waits and finished in the time of one.

### Free-threaded Python

The GIL is going away, gradually. Python 3.13 added an optional **free-threaded** build of CPython with no GIL, as an experiment ([PEP 703](https://peps.python.org/pep-0703/)). Python 3.14 made it officially supported ([PEP 779](https://peps.python.org/pep-0779/)), and the [free-threading guide](https://docs.python.org/3/howto/free-threading-python.html) explains how to use it. As of Python 3.15 (released October 2026):

- It's a **separate build**, installed alongside the normal one (the executable usually has a `t` suffix, such as `python3.14t`). The default `python` still has a GIL.
- On it, pure-Python threads really do run in parallel on several cores.
- Single-threaded code runs a little slower: the Python 3.14 release notes put the penalty at roughly 5-10%, depending on the platform.
- C extensions must be rebuilt for it. Importing one that isn't marked as safe turns the GIL back on, with a warning. Check with `sys._is_gil_enabled()`.

For your work today: assume the GIL, but **write thread-safe code anyway**. The GIL never protected your own data structures from race conditions (next section), and code that relies on it by accident will break on free-threaded builds.

## Thread pools and process pools

You rarely create threads or processes by hand. `concurrent.futures` gives both the same interface: an **executor** that runs function calls on a pool of workers.

```python static
from concurrent.futures import ThreadPoolExecutor, as_completed
import httpx

def fetch_rate(client, currency):
    response = client.get(f"https://rates.example/v1/{currency}", timeout=10)
    response.raise_for_status()
    return currency, response.json()["rate"]

currencies = ["EUR", "USD", "JPY", "CHF", "NGN", "INR"]
with httpx.Client() as client, ThreadPoolExecutor(max_workers=6) as pool:
    # map: results in input order; an exception is raised when you reach its result
    rates = dict(pool.map(lambda c: fetch_rate(client, c), currencies))

    # submit + as_completed: handle each result as soon as it's ready, failures one by one
    futures = {pool.submit(fetch_rate, client, c): c for c in currencies}
    for future in as_completed(futures):
        try:
            currency, rate = future.result()
        except httpx.HTTPError as error:
            print(f"{futures[future]} failed: {error}")
```

- `pool.map(fn, items)` is the simple case. `pool.submit(fn, *args)` returns a **future**, a placeholder for a result that will exist later; `future.result()` waits for it and re-raises any exception from the worker.
- The `with` block waits for all submitted work to finish before it ends.
- `ThreadPoolExecutor`'s default `max_workers` is `min(32, cpu_count + 4)`, tuned for I/O. For CPU work in processes, the default (one per CPU) is usually right.
- `httpx.Client` can be shared between threads; many objects (database connections, some SDK clients) can't. Check the library's documentation.

`ProcessPoolExecutor` has the same interface, with rules that come from running in separate processes:

```python static
from concurrent.futures import ProcessPoolExecutor

def extract_fields(path):              # must be defined at the top level of a module
    with open(path, "rb") as f:        # pass the path, not 50 MB of bytes
        return parse_claim_form(f.read())

if __name__ == "__main__":             # required: the workers import this file
    with ProcessPoolExecutor() as pool:
        results = list(pool.map(extract_fields, paths, chunksize=16))
```

- **The `if __name__ == "__main__":` guard.** Worker processes start a fresh interpreter and import your module (on macOS and Windows always; on Linux, Python 3.14 changed the default start method from `fork` to `forkserver`, which does the same). Without the guard, each worker would start its own pool, again and again.
- **Arguments and results are pickled.** Everything sent to a worker is serialised with `pickle`, copied to the other process and rebuilt there, then the result comes back the same way. Sending big objects is slow; send file paths or ids and let the worker load the data.
- **`chunksize`** sends items in batches, which cuts the overhead when each item is quick.
- **No shared state.** A global variable changed in a worker changes that worker's copy only. Return results instead of mutating shared objects.

Python 3.14 also added `InterpreterPoolExecutor`, which runs each worker in a separate interpreter inside the same process, each with its own GIL. It has the same pickling rules; it's new, so check that your libraries support it before relying on it.

### What can be pickled

`pickle` stores functions and classes **by name**: "the function `sqrt` in the module `math`". The receiving process imports the module and looks the name up. So top-level functions work, and anything without an importable name doesn't:

```python
import math
import pickle

print(pickle.dumps(math.sqrt))     # just the module and the name
```

```python expect-error
import pickle

pickle.dumps(lambda claim: claim.upper())   # a lambda has no name to look up
```

```python expect-error
import pickle
import threading

pickle.dumps(threading.Lock())    # a lock belongs to one process; copying it makes no sense
```

Lambdas, functions defined inside other functions, open files, locks, database connections, sockets and generators can't be sent to a process. The fix is a top-level function, with any settings passed as arguments (or bound with `functools.partial`, which pickles fine when the function inside it does). One more trap: a function defined in a notebook or this course's runner lives in `__main__`, which worker processes can't import, so process pools need code saved in a `.py` file.

## Race conditions

Threads share memory, and the operating system can switch threads **between any two bytecode instructions**. Any sequence of "read a value, decide, write a value back" can be interrupted in the middle. Here's a bank's withdrawal function, run by two threads at once for the same account:

```python static
import threading
import time

class Account:
    def __init__(self, balance):
        self.balance = balance

def withdraw(account, amount, paid):
    balance = account.balance              # read
    time.sleep(0.001)                      # e.g. a fraud check over the network
    if balance >= amount:
        account.balance = balance - amount     # write
        paid.append(amount)

account, paid = Account(100), []
threads = [threading.Thread(target=withdraw, args=(account, 80, paid)) for _ in range(2)]
for t in threads:
    t.start()
for t in threads:
    t.join()                               # wait for both to finish
print(account.balance, sum(paid))          # prints: 20 160
```

Both threads read a balance of £100, both decided £80 was affordable, and the bank paid out £160 from an account that had £100. The final balance is wrong too: the second write overwrote the first. This is a **lost update**, the most common race condition, and the GIL doesn't prevent it. The GIL makes single bytecode instructions atomic, not your three-step operation.

Races are hard to find because they depend on timing. Without the `sleep`, the window between read and write is tiny, and the same code can pass a thousand test runs and fail in production on a busy Tuesday. So you can't test races away by running the code a few times. You prevent them by design, and you can test them with **simulated threads**, where *you* choose where each switch happens.

### Simulating threads with generators

A generator pauses at every `yield`, so it can play the part of a thread, with each `yield` marking a point where the operating system *could* switch away. A tiny scheduler then runs the "threads" in whatever order you choose:

```python
def withdraw(account, amount, paid):
    balance = account["balance"]            # read
    yield                                   # a real thread could be switched out here
    if balance >= amount:
        account["balance"] = balance - amount
        paid.append(amount)

def run(threads, schedule):
    """Each number in schedule runs that thread up to its next yield. Then everything finishes in turn."""
    threads = list(threads)
    for i in schedule:
        next(threads[i], None)
    for thread in threads:
        for _ in thread:
            pass

for schedule in ([0, 0, 1, 1], [0, 1]):
    account, paid = {"balance": 100}, []
    run([withdraw(account, 80, paid), withdraw(account, 80, paid)], schedule)
    print(f"schedule {schedule}: balance £{account['balance']}, paid out £{sum(paid)}")
```

Schedule `[0, 0, 1, 1]` runs the first withdrawal to completion before the second starts, and everything's correct. Schedule `[0, 1]` switches between the read and the write, and pays out £160. Because the schedule is explicit, the bug is reproducible every time, and a test can try *every* schedule.

### Locks

A **lock** (also called a mutex) lets only one thread at a time into a **critical section**. Other threads that try to take it wait until it's released:

```python static
import threading

lock = threading.Lock()

def withdraw(account, amount, paid):
    with lock:                                   # acquire; released at the end, even on error
        balance = account.balance
        time.sleep(0.001)
        if balance >= amount:
            account.balance = balance - amount
            paid.append(amount)
# Same two threads: balance 20, paid out 80. The second thread waited, then saw £20 and refused.
```

Rules that keep locks manageable:

- **Protect the whole read-decide-write sequence**, not each line separately.
- **Always use `with lock:`** so an exception can't leave it locked.
- **Keep critical sections short**: no network calls inside a lock if you can avoid it (the example's sleep is there to widen the race window, not as advice). Everyone else waits while you hold it.
- **Prefer not sharing.** A `queue.Queue` (thread-safe) to pass work between threads, or results returned from pool workers, avoids most locking. Immutable data needs no lock at all.

`threading` also has `RLock` (a lock the same thread can take twice), `Semaphore` (at most *n* threads in a section), `Event` (one thread signals others) and `Condition`. Databases have their own locks and transactions, which the backend phase covers; a lock in your Python process does nothing for two servers writing to the same row.

## Deadlocks

A **deadlock** is two or more threads each waiting for a lock the other holds, forever. Transfers between accounts need two locks, one per account:

```python static
def transfer(src, dst, amount):
    with src.lock:
        with dst.lock:
            src.balance -= amount
            dst.balance += amount

# Thread 1: transfer(alice, bob, 10)   takes alice.lock, then waits for bob.lock
# Thread 2: transfer(bob, alice, 5)    takes bob.lock, then waits for alice.lock
# Both wait forever. No error, no CPU use: the program just stops.
```

A deadlock needs a **cycle** of waiting. The standard cure is to break the cycle with a **global lock order**: every thread takes locks in the same order (for example, sorted by account id), so no thread can hold a later lock while waiting for an earlier one. Others:

- **Take one lock instead of two**, if the contention is acceptable.
- **Time out**: `lock.acquire(timeout=2)` returns `False` instead of waiting forever, so you can log, back off and retry.
- **Never call unknown code** (callbacks, other modules) while holding a lock: it might take locks of its own.

Databases detect deadlocks between transactions themselves and abort one of them with an error your code must retry; you'll meet that in the backend phase.

## Choosing: asyncio, threads or processes

| The work | Use | Why |
| --- | --- | --- |
| Many network calls, and your libraries have async versions | asyncio | Thousands of waits on one thread, cheap and explicit |
| Network or disk calls through a blocking library (an SDK, a sync driver) | threads (`ThreadPoolExecutor`, or `asyncio.to_thread`) | Blocked threads release the GIL |
| Pure-Python CPU work: parsing, simulations, feature computation | processes (`ProcessPoolExecutor`) | One GIL per process, so cores run in parallel |
| Number crunching on arrays | NumPy, pandas, Polars first | Vectorised code is often 10-100 times faster than any parallel Python loop, and often uses several cores itself |
| A few seconds of work, run once | nothing | Concurrency adds bugs and complexity |
| Work spread over many machines | a job queue (Celery, RQ) or Spark, Dask, Ray | Beyond one machine; see the backend and data phases |

On a free-threaded build, threads become an option for CPU work too, as long as every library you use supports it.

## Worked case: the overnight claims job

Back to the insurer. Each claim needs a download (I/O: 0.1 s of waiting) and field extraction (CPU: about 0.06 s of pure Python). The fix uses **both** kinds of pool: threads for the downloads, processes for the extraction, chained so extraction starts as documents arrive:

```python static
import time
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor

def download(claim_id):
    """I/O-bound: waits 0.1 s for the document store, like a network call."""
    time.sleep(0.1)
    return claim_id, bytes(range(256)) * 400          # about 100 KB of "scanned form"

def extract_fields(document):
    """CPU-bound: a pure-Python stand-in for OCR and field extraction."""
    claim_id, data = document
    checksum = 0
    for _ in range(12):
        for byte in data:
            checksum = (checksum * 31 + byte) % 1_000_003
    return claim_id, checksum

def sequential(claim_ids):
    return [extract_fields(download(c)) for c in claim_ids]

def pipelined(claim_ids):
    with ThreadPoolExecutor(max_workers=16) as io_pool, ProcessPoolExecutor(max_workers=8) as cpu_pool:
        documents = io_pool.map(download, claim_ids)
        return list(cpu_pool.map(extract_fields, documents))

if __name__ == "__main__":
    claims = [f"CLM-{n:04}" for n in range(48)]
    for fn in (sequential, pipelined):
        start = time.perf_counter()
        results = fn(claims)
        print(f"{fn.__name__:<10} {len(results)} claims in {time.perf_counter() - start:.1f} s")
```

```text
sequential 48 claims in 7.6 s
pipelined  48 claims in 0.7 s
```

About ten times faster, from two decisions: overlap the waits with threads, and spread the computing over cores with processes. Notice what's *not* there: no shared variables and no locks. Each worker receives its input and returns its output. That's the design to aim for. Points a reviewer would raise:

- 100 KB documents are pickled to the processes. For 50 MB scans, pass file paths and let the process read the file.
- 16 download threads is a guess. The right number depends on the document store's limits; measure, and respect its rate limits.
- One failed download raises when its result is reached and stops the whole run. In production, catch failures per claim and report them, as the asyncio lesson's worked case did.

## How it's done at work

- **Reach for pools, not raw threads.** `ThreadPoolExecutor` and `ProcessPoolExecutor` handle starting, reusing and stopping workers and pass exceptions back to you.
- **Share nothing if you can.** Workers take inputs and return outputs; the main thread combines them. When state must be shared, one lock with an obvious scope beats many clever ones.
- **Know which of your libraries release the GIL** and which objects are thread-safe. The documentation usually says.
- **Web servers already do this for you.** Gunicorn and Uvicorn run several worker processes; FastAPI runs plain `def` endpoints in a thread pool. Your request handlers still need to be thread-safe if they touch shared state.
- **Reviewers look for** module-level mutable state touched by several threads, read-modify-write sequences without a lock, locks taken in different orders, network calls inside locks, process pools sending huge arguments, and lambdas or nested functions submitted to process pools.

## Common mistakes

- **Threads for pure-Python CPU work**, on a standard build. No speed-up.
- **Processes for tiny tasks.** Starting workers and pickling data can cost more than the work.
- **"The GIL makes my code thread-safe."** It makes single bytecode instructions atomic, not your operations.
- **Testing a race by running the code a few times** and seeing it pass.
- **Forgetting `if __name__ == "__main__":`** with process pools.
- **Mutating a global in a process worker** and expecting the main process to see it.
- **Taking locks in different orders** in different places.

## Practice

These exercises use generator-based simulated threads, so you can test races and deadlocks deterministically. The tests try every possible interleaving up to a fixed length.

:::exercise thr-classify Pick the right tool
For each workload below, set its answer in `ANSWERS` to one of `"asyncio"`, `"threads"`, `"processes"` or `"neither"`. Assume a standard Python build with a GIL, on an 8-core server.

| Key | Workload |
| --- | --- |
| `"supplier-feeds"` | An app already built on asyncio must download 500 small JSON price feeds from suppliers' HTTP APIs, using `httpx.AsyncClient` |
| `"photo-resize"` | Resize 20,000 product photos with a resizing routine written in pure Python |
| `"blocking-sdk-uploads"` | Upload 300 files to cloud storage with a vendor SDK that has no async version |
| `"numpy-mean"` | Compute the mean of one 50-million-element NumPy array, once |
| `"model-search"` | Fit 8 independent models with different settings, each taking minutes of pure-Python computation |
| `"config-file"` | Read a 2 KB configuration file when a script starts |
| `"idle-connections"` | Keep 10,000 mostly idle WebSocket connections open and push the occasional message |

@@starter
ANSWERS = {
    "supplier-feeds": "",
    "photo-resize": "",
    "blocking-sdk-uploads": "",
    "numpy-mean": "",
    "model-search": "",
    "config-file": "",
    "idle-connections": "",
}

@@solution
ANSWERS = {
    "supplier-feeds": "asyncio",
    "photo-resize": "processes",
    "blocking-sdk-uploads": "threads",
    "numpy-mean": "neither",
    "model-search": "processes",
    "config-file": "neither",
    "idle-connections": "asyncio",
}

@@tests
VALID = {"asyncio", "threads", "processes", "neither"}

def check(key, expected, why):
    got = ANSWERS.get(key)
    assert got in VALID, f"{key}: {got!r} isn't one of {sorted(VALID)}"
    assert got == expected, f"{key}: not {got!r}. {why}"

def test_valid_choices():
    """Every answer is asyncio, threads, processes or neither"""
    bad = {k: v for k, v in ANSWERS.items() if v not in VALID}
    assert not bad, f"fill these in: {sorted(bad)}"

def test_io_bound():
    """Waiting on the network: asyncio or threads, depending on the libraries"""
    check("supplier-feeds", "asyncio", "It's waiting on the network, and the app and its HTTP client are already async.")
    check("blocking-sdk-uploads", "threads", "It's waiting on the network, but the SDK blocks, so it needs threads (blocked threads release the GIL).")
    check("idle-connections", "asyncio", "Thousands of mostly idle connections are cheap as tasks on one event loop, and expensive as 10,000 threads.")

def test_cpu_bound():
    """Pure-Python computing: processes"""
    check("photo-resize", "processes", "It's CPU-bound pure Python: threads take turns on one GIL, processes use every core.")
    check("model-search", "processes", "Eight independent CPU-heavy jobs: one process each runs them in parallel.")

def test_not_worth_it():
    """Small or already-vectorised work needs no concurrency"""
    check("numpy-mean", "neither", "One vectorised NumPy call runs in C already; there's nothing to overlap or split usefully.")
    check("config-file", "neither", "One tiny read: concurrency would only add complexity.")

@@hint
First ask: is it waiting (I/O-bound) or computing (CPU-bound)? Then: are the libraries async, blocking, or already in C?
:::

:::exercise thr-lost-update Find the interleaving that pays twice
Here's the simulated withdrawal from the lesson. Two threads each try to withdraw £80 from an account holding £100:

```python static
def withdraw(account, amount, paid):
    balance = account["balance"]            # read
    yield                                   # a switch can happen here
    if balance >= amount:
        account["balance"] = balance - amount
        paid.append(amount)
```

Write `losing_schedule()` returning a schedule (a list of thread numbers, 0 or 1, at most 4 long) that makes the bank pay out £160. Each number runs that thread up to its next `yield`; when the schedule ends, thread 0 and then thread 1 run to the end.

@@starter
def losing_schedule():
    return [0, 0, 1, 1]

@@solution
def losing_schedule():
    return [0, 1]

@@tests
def withdraw(account, amount, paid):
    balance = account["balance"]
    yield
    if balance >= amount:
        account["balance"] = balance - amount
        paid.append(amount)

def run(schedule):
    account, paid = {"balance": 100}, []
    threads = [withdraw(account, 80, paid), withdraw(account, 80, paid)]
    for i in schedule:
        next(threads[i], None)
    for thread in threads:
        for _ in thread:
            pass
    return account["balance"], sum(paid)

def test_valid_schedule():
    """The schedule is a list of 0s and 1s, at most 4 long"""
    schedule = losing_schedule()
    assert isinstance(schedule, list) and len(schedule) <= 4, f"got {schedule!r}"
    assert all(i in (0, 1) for i in schedule), f"only 0 and 1 are threads: {schedule!r}"

def test_pays_twice():
    """Your schedule makes the bank pay out £160"""
    balance, paid_out = run(losing_schedule())
    assert paid_out == 160, f"your schedule paid out £{paid_out} and left £{balance}: switch threads between the read and the write"

@@hint
Thread 0 must read the balance, then thread 1 must read it too, before either writes.
:::

:::exercise thr-safe-withdraw Fix the race with a lock
Make the withdrawal safe for any interleaving. Your generator receives a simulated lock with two methods:

```python static
class SimLock:
    def acquire(self, name):    # True if `name` now holds the lock, False if someone else does
        ...
    def release(self, name):    # gives the lock back
        ...
```

A simulated thread can't block, so to wait for the lock it loops: `while not lock.acquire(name): yield "waiting"`. Write `safe_withdraw(account, amount, paid, lock, name)` that:

- takes the lock before reading the balance and releases it after the write (use `try`/`finally`, so it's released even if something fails),
- keeps the `yield` between the read and the write: that's where a real thread could be switched out, and the lock must make it harmless.

The tests run three withdrawals (£80, £30 and £50 from £100) under every possible interleaving of their first 7 steps, and check that the account is never overdrawn and that no money appears or disappears.

@@starter
def safe_withdraw(account, amount, paid, lock, name):
    balance = account["balance"]            # read
    yield                                   # a switch can happen here
    if balance >= amount:
        account["balance"] = balance - amount
        paid.append(amount)

@@solution
def safe_withdraw(account, amount, paid, lock, name):
    while not lock.acquire(name):
        yield "waiting"
    try:
        balance = account["balance"]
        yield
        if balance >= amount:
            account["balance"] = balance - amount
            paid.append(amount)
    finally:
        lock.release(name)

@@tests
import itertools

class SimLock:
    def __init__(self):
        self.owner = None
    def acquire(self, name):
        if self.owner is None:
            self.owner = name
            return True
        return False
    def release(self, name):
        assert self.owner == name, f"{name} released a lock it doesn't hold (owner: {self.owner})"
        self.owner = None

class Deadlock(Exception):
    pass

def run(threads, schedule):
    live = dict(enumerate(threads))
    def step(i):
        try:
            return next(live[i])
        except StopIteration:
            del live[i]
            return "finished"
    for i in schedule:
        if i in live:
            step(i)
    for _ in range(1000):
        if not live:
            return
        if all(step(i) == "waiting" for i in list(live)):
            raise Deadlock(f"threads {sorted(live)} are all waiting")
    raise AssertionError("a thread never finished")

def scenario(schedule):
    account, paid, lock = {"balance": 100}, [], SimLock()
    threads = [safe_withdraw(account, amount, paid, lock, f"t{i}") for i, amount in enumerate([80, 30, 50])]
    run(threads, schedule)
    return account, paid, lock

class Ledger(dict):
    """A dict that logs every read and write, so the tests can see where the switch points are."""
    def __init__(self, data, log):
        super().__init__(data)
        self.log = log
    def __getitem__(self, key):
        self.log.append("read")
        return super().__getitem__(key)
    def __setitem__(self, key, value):
        self.log.append("write")
        super().__setitem__(key, value)

def switch_between_read_and_write(log):
    if "read" not in log or "write" not in log:
        return False
    return "switch" in log[log.index("read"):log.index("write")]

def test_keeps_the_switch_point():
    """The yield between the read and the write is still there"""
    log = []
    account, paid, lock = Ledger({"balance": 100}, log), [], SimLock()
    for _ in safe_withdraw(account, 30, paid, lock, "solo"):
        log.append("switch")
    assert dict(account) == {"balance": 70} and paid == [30], "a single withdrawal of £30 from £100 should leave £70"
    assert switch_between_read_and_write(log), "keep the yield between reading the balance and writing it"

def test_every_interleaving_is_safe():
    """Under every interleaving: never overdrawn, and the money adds up"""
    for schedule in itertools.product(range(3), repeat=7):
        account, paid, lock = scenario(list(schedule))
        assert account["balance"] >= 0, f"schedule {list(schedule)} overdrew the account: {account['balance']}"
        assert account["balance"] + sum(paid) == 100, \
            f"schedule {list(schedule)}: balance £{account['balance']} but paid out £{sum(paid)} from £100"

def test_lock_released():
    """The lock is free once every withdrawal has finished"""
    for schedule in ([0, 1, 2] * 3, [2, 2, 1, 0]):
        _, _, lock = scenario(schedule)
        assert lock.owner is None, f"{lock.owner} still holds the lock"

@@hint
Start with `while not lock.acquire(name): yield "waiting"`. Then put the read, the `yield` and the write inside `try:`, with `lock.release(name)` in `finally:`.
:::

:::exercise thr-transfer-order Transfers without deadlock
A payments service moves money between accounts. Each account has its own simulated lock (as in the previous exercise), and a transfer needs both accounts' locks. The starter takes the source account's lock first, then the destination's, so a transfer from A to B and one from B to A at the same time can deadlock: each holds one lock and waits for the other.

Rewrite `transfer(balances, locks, src, dst, amount, name)` so it can never deadlock, by always taking the two locks **in sorted order of account name**. Keep both `yield`s that mark switch points, and release both locks at the end. `src` and `dst` are always different accounts.

The tests run several transfers at once under every interleaving of their first steps and fail if the threads ever all wait for each other.

@@starter
def transfer(balances, locks, src, dst, amount, name):
    while not locks[src].acquire(name):
        yield "waiting"
    yield                                        # a switch can happen here
    while not locks[dst].acquire(name):
        yield "waiting"
    src_balance, dst_balance = balances[src], balances[dst]
    yield                                        # and here
    balances[src] = src_balance - amount
    balances[dst] = dst_balance + amount
    locks[dst].release(name)
    locks[src].release(name)

@@solution
def transfer(balances, locks, src, dst, amount, name):
    first, second = sorted([src, dst])
    while not locks[first].acquire(name):
        yield "waiting"
    yield
    while not locks[second].acquire(name):
        yield "waiting"
    try:
        src_balance, dst_balance = balances[src], balances[dst]
        yield
        balances[src] = src_balance - amount
        balances[dst] = dst_balance + amount
    finally:
        locks[second].release(name)
        locks[first].release(name)

@@tests
import itertools

class SimLock:
    def __init__(self):
        self.owner = None
    def acquire(self, name):
        if self.owner is None:
            self.owner = name
            return True
        return False
    def release(self, name):
        assert self.owner == name, f"{name} released a lock it doesn't hold (owner: {self.owner})"
        self.owner = None

class Deadlock(Exception):
    pass

def run(threads, schedule):
    live = dict(enumerate(threads))
    def step(i):
        try:
            return next(live[i])
        except StopIteration:
            del live[i]
            return "finished"
    for i in schedule:
        if i in live:
            step(i)
    for _ in range(1000):
        if not live:
            return
        if all(step(i) == "waiting" for i in list(live)):
            raise Deadlock(f"threads {sorted(live)} are all waiting for each other")
    raise AssertionError("a thread never finished")

class Ledger(dict):
    """A dict that logs every read and write, so the tests can see where the switch points are."""
    def __init__(self, data, log):
        super().__init__(data)
        self.log = log
    def __getitem__(self, key):
        self.log.append("read")
        return super().__getitem__(key)
    def __setitem__(self, key, value):
        self.log.append("write")
        super().__setitem__(key, value)

def switch_between_read_and_write(log):
    if "read" not in log or "write" not in log:
        return False
    return "switch" in log[log.index("read"):log.index("write")]

def scenario(moves, schedule):
    balances = {"alice": 100, "bob": 100, "carol": 100}
    locks = {name: SimLock() for name in balances}
    threads = [transfer(balances, locks, src, dst, amount, f"t{i}") for i, (src, dst, amount) in enumerate(moves)]
    try:
        run(threads, schedule)
    except Deadlock as error:
        raise AssertionError(f"deadlock with schedule {schedule}: {error}")
    return balances, locks

def expected(moves):
    balances = {"alice": 100, "bob": 100, "carol": 100}
    for src, dst, amount in moves:
        balances[src] -= amount
        balances[dst] += amount
    return balances

def check_all(moves, length):
    for schedule in itertools.product(range(len(moves)), repeat=length):
        balances, locks = scenario(moves, list(schedule))
        assert balances == expected(moves), f"schedule {list(schedule)} gave {balances}, expected {expected(moves)}"
        held = {n: l.owner for n, l in locks.items() if l.owner is not None}
        assert not held, f"locks still held after schedule {list(schedule)}: {held}"

def test_single_transfer():
    """One transfer moves the money and keeps its switch points"""
    moves = [("alice", "bob", 30)]
    balances, _ = scenario(moves, [])
    assert balances == expected(moves), f"got {balances}"
    log = []
    balances = Ledger({"alice": 100, "bob": 100}, log)
    locks = {"alice": SimLock(), "bob": SimLock()}
    for _ in transfer(balances, locks, "bob", "alice", 5, "solo"):
        log.append("switch")
    assert switch_between_read_and_write(log), "keep the yield between reading the balances and writing them"

def test_opposite_transfers():
    """Alice-to-Bob and Bob-to-Alice at once never deadlock, under any interleaving"""
    check_all([("alice", "bob", 10), ("bob", "alice", 5)], 8)

def test_three_way_cycle():
    """Alice to Bob, Bob to Carol and Carol to Alice at once never deadlock"""
    check_all([("alice", "bob", 10), ("bob", "carol", 20), ("carol", "alice", 30)], 7)

@@hint
`first, second = sorted([src, dst])`, then take `locks[first]` and `locks[second]` in that order, whichever way the money is moving.

@@hint
Release both locks in a `finally:` once the balances are written.
:::

:::quiz threads-quiz Quick check
? A data pipeline parses 2,000 large JSON files in pure Python. A colleague runs it in a `ThreadPoolExecutor` with 8 workers on an 8-core machine. What should they expect on a standard build?
- [x] Little or no speed-up: the threads take turns holding the GIL
- [ ] About 8 times faster
- [ ] A crash, because json isn't thread-safe
> Parsing in pure Python is CPU-bound. Use a `ProcessPoolExecutor`, sending file paths rather than file contents.

? Which statement about the GIL is correct?
- [ ] It makes `balance = balance - amount` across two lines of your code atomic
- [x] It lets only one thread run Python bytecode at a time, but threads can still be switched between any two instructions
- [ ] Free-threaded Python means you no longer need locks
> The GIL protects the interpreter's internals, not your multi-step operations. Without the GIL, races only get more likely.

? Your code submits `lambda row: score(row, model)` to a `ProcessPoolExecutor` and fails with a PicklingError. What's the best fix?
- [x] Define a top-level function `score_row(row, model)` and submit that (or a `functools.partial` of it)
- [ ] Switch to a `ThreadPoolExecutor`, since that's the same thing
- [ ] Wrap the lambda in a try/except
> Process pools send functions by name, so they must be importable top-level functions. Threads would avoid pickling but lose the parallelism for CPU work.

? A race condition passed 1,000 test runs on a developer's laptop. What does that tell you?
- [ ] The race can't happen in practice
- [x] Very little: races depend on timing, which differs on a busy production server
- [ ] The GIL is preventing it
> Prevent races by design (locks, no shared state), and test them with controlled interleavings, as in the exercises.

? Two services each update rows A and B in a shared table, one in the order A then B, the other B then A, both holding row locks. What's the classic fix?
- [ ] Add more database connections
- [x] Make both take the locks in the same order
- [ ] Retry faster
> A deadlock needs a cycle of waiting. A consistent order makes a cycle impossible. (Databases also detect deadlocks and abort one transaction, which your code should retry.)
:::

## What's next

You can now make programs do several things at once, safely. [Calling APIs and web scraping](/learn/professional-python/calling-apis-and-web-scraping) puts that to work on the most common I/O-bound job of all: talking to other people's servers, politely and reliably.
