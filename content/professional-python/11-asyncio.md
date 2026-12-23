---
title: Asyncio
summary: Do many slow things at once on one thread with async and await. Coroutines, tasks, TaskGroup, timeouts, cancellation, semaphores and queues, and how to tell when async helps and when it can't.
minutes: 70
kind: lesson
---

A parcel company's tracking page shows where each of a customer's parcels is. Behind the page, a service asks the carrier's API about each parcel in turn. Each call takes about 150 ms, almost all of it spent waiting for the carrier's server to answer. A business customer with 40 parcels waits 6 seconds for the page, and the server's CPU is idle for nearly all of that time.

The work isn't slow; the **waiting** is. While one request is in flight, the program could be sending the other 39. That's what `asyncio` is for: one thread that juggles many tasks, switching to another task whenever the current one is waiting on the network, a database or a timer.

Every endpoint in the backend phase is `async def`, so this lesson is also where `async` and `await` get explained properly. By the end you'll know how the event loop runs your code, how to run things concurrently without losing errors, how to put limits and deadlines on them, and when async is the wrong tool.

:::note Async in this course's runner
Cells here run inside an event loop that's already going, so you can write `await` at the top level of a cell. A normal script can't: it starts the loop with `asyncio.run(main())`, as shown later. The browser runs Python on one thread, which is exactly how asyncio works anyway, so everything in this lesson runs for real.
:::

## Waiting one at a time versus all at once

Here's the tracking problem in miniature. `asyncio.sleep(0.1)` stands in for a network call that takes 100 ms:

```python
import asyncio
import time

async def get_status(parcel):
    await asyncio.sleep(0.1)          # stands in for a 100 ms network call
    return f"{parcel}: in transit"

parcels = ["P1", "P2", "P3", "P4", "P5"]

start = time.perf_counter()
for parcel in parcels:
    print(await get_status(parcel))
print(f"one after another: {time.perf_counter() - start:.1f} s")

start = time.perf_counter()
results = await asyncio.gather(*(get_status(p) for p in parcels))
print(results)
print(f"all at once: {time.perf_counter() - start:.1f} s")
```

One after another took 0.5 seconds; all at once took 0.1. Nothing ran in parallel: there's one thread, and it did the same work. It just didn't sit idle during the waits. This is **concurrency** (making progress on several things by interleaving them), not **parallelism** (running several things at the same instant on several CPU cores). The difference matters a lot in [Threads, processes and the GIL](/learn/professional-python/threads-processes-and-the-gil).

## Coroutines: functions that can pause

`async def` defines a **coroutine function**. Calling it doesn't run the body. It returns a **coroutine object**, a paused computation, and the body only runs when something awaits it:

```python
async def greet(name):
    print("running greet for", name)
    return f"Hello, {name}"

coro = greet("Ada")
print(type(coro).__name__)   # nothing has been printed by greet yet
print(await coro)            # now it runs
```

`await` means "run this until it finishes, and while it's waiting, let the event loop do other things". You can only use `await` inside an `async def` (or at the top level of a cell here).

The most common async bug is forgetting `await`. `result = greet("Ada")` gives you a coroutine object instead of a string, the body never runs, and Python prints `RuntimeWarning: coroutine 'greet' was never awaited` when the object is thrown away. If you see that warning, look for a missing `await`.

## The event loop: one thread taking turns

The **event loop** is a scheduler. It keeps a list of tasks that are ready to run, runs one until it reaches an `await` on something that isn't ready (a network reply, a timer), then switches to the next ready task. When a reply arrives, the waiting task becomes ready again.

Switching only happens at `await`. Between two `await`s, a task has the thread to itself:

```python
import asyncio

async def worker(name, steps):
    for i in range(steps):
        print(f"{name} step {i}")
        await asyncio.sleep(0)       # "I'm happy to let someone else run now"
    return name

print(await asyncio.gather(worker("A", 3), worker("B", 3)))
```

The two workers alternate because each one hands control back at every `await`. That's **cooperative** multitasking: tasks choose when to yield. It has a big advantage over threads (no task is ever interrupted halfway through updating a variable, so most race conditions can't happen) and one big danger: a task that never awaits, because it's crunching numbers or calling a blocking function, freezes every other task. More on that below.

## Tasks: starting work in the background

A coroutine only runs when awaited. A **task** wraps a coroutine and schedules it on the loop straight away, so it runs while you do other things:

```python
import asyncio

async def job(name, seconds):
    print(f"{name} started")
    await asyncio.sleep(seconds)
    print(f"{name} finished")
    return name

task = asyncio.create_task(job("report", 0.05))
print("task created")
await asyncio.sleep(0)          # give the loop a turn: the task starts
print("done yet?", task.done())
result = await task             # wait for it and collect its result
print("result:", result, "| done:", task.done())
```

The task didn't start at `create_task`; it started at the next `await`, when the loop got control back. `await task` waits for it and returns its result (or raises its exception).

| | Coroutine | Task |
| --- | --- | --- |
| Created by | calling an `async def` function | `asyncio.create_task(coro)` or `tg.create_task(coro)` |
| Starts running | when awaited | at the next `await`, on its own |
| Run several at once | no, one await at a time | yes |
| Can be cancelled | no | `task.cancel()` |

Always keep hold of the tasks you create and await them. The event loop keeps only a weak reference to a task, so a task you create and forget can be garbage-collected before it finishes, and if it fails, nobody sees the error. In this course's runner, a task still running when the cell ends keeps running and prints into your next run. The next section shows the tool that makes forgetting impossible.

## Running things together: gather and TaskGroup

`asyncio.gather(*aws)` runs several awaitables concurrently and returns their results **in the order you passed them**, whatever order they finish in. `asyncio.TaskGroup` (Python 3.11 and later) does the same job with stricter rules, and it's what new code should use. The difference shows when something fails:

```python
import asyncio

async def fetch(name, seconds, fail=False):
    try:
        await asyncio.sleep(seconds)
        if fail:
            raise ConnectionError(f"{name} refused the connection")
        return name
    except asyncio.CancelledError:
        print(f"{name} was cancelled")
        raise

# gather with return_exceptions=True: failures come back as values
results = await asyncio.gather(
    fetch("stock", 0.01), fetch("prices", 0.02, fail=True), fetch("reviews", 0.03),
    return_exceptions=True,
)
print(results)

# TaskGroup: the first failure cancels the others, then everything is raised together
try:
    async with asyncio.TaskGroup() as tg:
        stock = tg.create_task(fetch("stock", 0.01))
        prices = tg.create_task(fetch("prices", 0.02, fail=True))
        reviews = tg.create_task(fetch("reviews", 0.05))
except* ConnectionError as group:
    for error in group.exceptions:
        print("failed:", error)
print("stock finished first, so its result survives:", stock.result())
```

When the `async with` block ends, a TaskGroup waits for every task it started. If any task fails, it cancels the rest, waits for them to finish cancelling, and raises an `ExceptionGroup` holding every error. `except*` (Python 3.11) catches the matching exceptions out of a group.

`gather` without `return_exceptions=True` is the trap: it raises the first error to you, but the **other tasks keep running**, unsupervised. Use:

- **TaskGroup** when the tasks are one job: if any fails, the job has failed (build a page from three services; load all the files of one import).
- **`gather(..., return_exceptions=True)`** when each task stands alone and you want every result, success or failure (check 200 suppliers' feeds and report the broken ones). Then check each result with `isinstance(result, Exception)`.

## Deadlines: timeouts and cancellation

A network call without a deadline can wait forever. `asyncio.timeout(seconds)` puts a deadline on a block of code. When the deadline passes, the task inside is **cancelled**, and the block raises `TimeoutError`:

```python
import asyncio

async def slow_quote():
    try:
        await asyncio.sleep(1)       # a supplier that's having a bad day
        return 42.0
    finally:
        print("slow_quote cleaned up")

try:
    async with asyncio.timeout(0.05):
        price = await slow_quote()
except TimeoutError:
    price = None
print("price:", price)
```

`await asyncio.wait_for(coro, timeout)` does the same for a single awaitable. Prefer `asyncio.timeout` when the deadline covers several steps (connect, send, read the reply, parse it).

**Cancellation** is how asyncio stops a task: `task.cancel()` makes the task's current `await` raise `asyncio.CancelledError` inside it. The exception unwinds the task, running its `finally` blocks and `async with` exits, so it can close connections and release locks on the way out:

```python
import asyncio

async def poll_meter(log):
    try:
        while True:
            log.append("reading")
            await asyncio.sleep(0.01)
    except asyncio.CancelledError:
        log.append("stopped cleanly")
        raise                        # always let cancellation continue

log = []
task = asyncio.create_task(poll_meter(log))
await asyncio.sleep(0.035)
task.cancel()
try:
    await task
except asyncio.CancelledError:
    print("cancelled:", task.cancelled())
print(log[-1])
```

`CancelledError` inherits from `BaseException`, not `Exception`, precisely so that `except Exception:` doesn't swallow it by accident. A bare `except:` or `except BaseException:` *does* swallow it, and then timeouts silently stop working, because the task carries on after being told to stop. If you catch `CancelledError` to clean up, re-raise it.

## Limits: semaphores

`gather` with 20,000 coroutines starts 20,000 requests at once. The other side will rate-limit you, your machine runs out of sockets, and everything times out together. Real code limits how many operations are **in flight**. An `asyncio.Semaphore(n)` is a counter of permits: `async with sem:` takes one (waiting if none are left) and gives it back at the end of the block.

The cell below counts how many calls are running at once, which is how this lesson's exercises check your code, rather than timing it:

```python
import asyncio

class InFlight:
    """Counts the operations running at the same moment, and the most there ever were."""
    def __init__(self):
        self.now = 0
        self.peak = 0

async def call_api(n, sem, meter):
    async with sem:
        meter.now += 1
        meter.peak = max(meter.peak, meter.now)
        await asyncio.sleep(0.01)
        meter.now -= 1
        return n * n

for limit in (5, 20):
    meter = InFlight()
    sem = asyncio.Semaphore(limit)
    results = await asyncio.gather(*(call_api(n, sem, meter) for n in range(20)))
    print(f"limit {limit:>2}: peak in flight {meter.peak}, first results {results[:4]}")
```

Notice that `meter.now += 1` is safe here without a lock: there's no `await` between reading and writing `meter.now`, so no other task can run in between. Put an `await` between a check and the action that depends on it, though, and two tasks can interleave there. That's the async version of a race condition:

```python static
if seat not in booked:          # task A checks: free
    await save_booking(seat)    # A pauses here; task B checks the same seat: still free
    booked.add(seat)            # both book it
```

Fix it by doing the check and the update with no `await` in between, or with an `asyncio.Lock` around both.

## Pipelines: queues

A semaphore suits "do these N things, at most k at a time". When work arrives over time, or one stage feeds another, use an `asyncio.Queue` with a fixed pool of **worker** tasks: producers `put` items, workers `get` them. A queue with `maxsize` gives you **back-pressure**: when it's full, `await queue.put(...)` waits, so a fast producer can't pile up unlimited work in memory.

```python
import asyncio

async def worker(name, queue, packed):
    while True:
        order = await queue.get()
        try:
            await asyncio.sleep(0.01)          # pack the order
            packed.append((name, order))
        finally:
            queue.task_done()                  # tell the queue this item is finished

queue = asyncio.Queue(maxsize=3)
packed = []
async with asyncio.TaskGroup() as tg:
    workers = [tg.create_task(worker(f"packer-{i}", queue, packed)) for i in range(3)]
    for n in range(10):
        await queue.put(f"ORD-{n}")            # waits while 3 orders are already queued
    await queue.join()                         # waits until task_done was called for every item
    for w in workers:
        w.cancel()                             # the workers loop forever, so stop them

print(len(packed), "orders packed by", sorted({name for name, _ in packed}))
```

The workers loop forever, so the code cancels them once `queue.join()` says all the work is done. Cancelling a task inside a TaskGroup doesn't count as a failure. (Python 3.13 also added `queue.shutdown()`, which makes waiting `get()` calls raise `asyncio.QueueShutDown` so workers can exit their loop.)

## Async context managers and iterators

Things that need asynchronous set-up or clean-up, like opening a connection pool or a database transaction, are **async context managers**, used with `async with`. Things that produce values over time, like pages of an API or messages from a queue, are **async iterators**, used with `async for`. You write them the same way as their ordinary versions, with `async` added:

```python
import asyncio
from contextlib import asynccontextmanager

@asynccontextmanager
async def meter_api(name):
    print(f"connect to {name}")
    await asyncio.sleep(0)               # pretend to open a connection
    try:
        yield name
    finally:
        print(f"disconnect from {name}")

async def reading_pages(total_pages):
    """An async generator: yields one page of readings at a time, fetching each when asked."""
    for page in range(1, total_pages + 1):
        await asyncio.sleep(0.01)        # fetch the page
        yield [f"meter-{page}{i}" for i in range(3)]

async with meter_api("grid-readings") as api:
    async for page in reading_pages(3):
        print(api, page)
    every_meter = [m async for page in reading_pages(2) for m in page]
    print(len(every_meter), "meters on the first two pages")
```

You'll use these constantly: `async with httpx.AsyncClient() as client:` in [Calling APIs and web scraping](/learn/professional-python/calling-apis-and-web-scraping), and `async with` database sessions in the backend phase. The class-based form defines `__aenter__` and `__aexit__` (and `__aiter__` and `__anext__` for iterators).

## Blocking the loop

Everything above relies on tasks reaching an `await` often. Any code that holds the thread without awaiting **blocks the loop**: every other task, every request your server is handling, freezes until it returns. The cell below runs a heartbeat task that should tick every 10 ms, next to two versions of a 0.2-second report:

```python
import asyncio
import time

async def heartbeat(ticks, stop):
    while not stop.is_set():
        ticks.append(time.perf_counter())
        await asyncio.sleep(0.01)

def crunch(seconds):
    """CPU-bound work: never awaits, never lets go of the thread."""
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass

async def blocking_report():
    crunch(0.2)

async def polite_report():
    await asyncio.sleep(0.2)

for report in (blocking_report, polite_report):
    ticks, stop = [], asyncio.Event()
    async with asyncio.TaskGroup() as tg:
        tg.create_task(heartbeat(ticks, stop))
        await asyncio.sleep(0)               # let the heartbeat start
        await report()
        stop.set()
    print(f"{report.__name__}: heartbeat ticked {len(ticks)} time(s) in 0.2 s")
```

The blocking report starved the heartbeat: it ticked once before the report started and never again. The polite one let it tick about 20 times. The usual culprits:

- **Blocking I/O libraries** inside `async def`: `requests.get`, `time.sleep`, a synchronous database driver or SQLAlchemy `Session`, `open().read()` on a big file. Use the async equivalent (`httpx.AsyncClient`, `asyncio.sleep`, an async driver) or move the call off the loop.
- **CPU-heavy work**: parsing a 200 MB JSON file, training a model, resizing images, password hashing.

On your own computer, `await asyncio.to_thread(func, *args)` runs a blocking function on a separate thread so the loop stays free; that's the standard fix for a blocking library you can't replace. For CPU-heavy work, a thread doesn't help much because of the GIL; use a process pool, as the next lesson explains.

```python static
# Runs on your computer. In the browser there are no threads, so to_thread runs the function
# immediately and blocks, exactly like calling it directly.
data = await asyncio.to_thread(legacy_sdk.download_report, report_id)
```

FastAPI has its own rule for this, covered in the backend phase: it runs plain `def` endpoints in a thread pool, and `async def` endpoints on the event loop. So an `async def` endpoint that calls `requests.get` is *worse* than a plain `def` one.

## When async doesn't help

Async is a tool for **waiting** concurrently. It doesn't make anything compute faster. Don't reach for it when:

- **The work is CPU-bound.** Number crunching, image processing, compression: one thread, one core, whatever you do with `await`. Use vectorised libraries (NumPy, pandas) or processes.
- **There's only one thing to wait for.** A script that makes one request and processes the reply gains nothing but complexity.
- **Your libraries are synchronous.** Async code needs async libraries all the way down. One blocking call in the chain undoes the benefit.
- **The other side is the bottleneck.** If the API allows 5 requests a second, 500 concurrent tasks just collect 429 errors faster.

There's a real cost, too: `async` spreads. An `async def` function can only be awaited from another `async def`, so adding async at the bottom of a call chain changes every function above it. Many teams keep the core logic synchronous and pure (easy to test), with async only at the edges where the I/O happens.

## Worked case: tracking 30 parcels across three carriers

Back to the parcel company. The tracking service must check 30 parcels split between three carriers. Each carrier's API has different speeds, one is having an outage, and the business rules are:

- at most **5 requests in flight per carrier** (their rate limits),
- **200 ms** deadline per request: the page shows "unknown" rather than making the customer wait,
- one carrier error must not break the whole page.

The carriers' APIs are simulated with `httpx.MockTransport`, which hands each request to a Python function instead of the network. `httpx.AsyncClient` is the asynchronous HTTP client you'll study in [Calling APIs and web scraping](/learn/professional-python/calling-apis-and-web-scraping).

```python
import asyncio
from collections import Counter
import httpx

LATENCY = {"swiftpost": 0.02, "parcelnet": 0.03, "slowfreight": 0.5}   # seconds per request
peak = Counter()      # most requests in flight at once, per carrier
now = Counter()

async def carriers(request):
    carrier = request.url.host.split(".")[0]
    parcel = request.url.path.rsplit("/", 1)[-1]
    now[carrier] += 1
    peak[carrier] = max(peak[carrier], now[carrier])
    try:
        await asyncio.sleep(LATENCY[carrier])
    finally:
        now[carrier] -= 1
    if parcel.endswith("7"):
        return httpx.Response(503, json={"error": "service unavailable"})
    return httpx.Response(200, json={"parcel": parcel, "status": "out for delivery"})

async def track(client, limits, carrier, parcel):
    async with limits[carrier]:
        try:
            async with asyncio.timeout(0.2):
                response = await client.get(f"https://{carrier}.example/track/{parcel}")
            response.raise_for_status()
            return parcel, response.json()["status"]
        except TimeoutError:
            return parcel, "unknown (carrier too slow)"
        except httpx.HTTPStatusError as error:
            return parcel, f"unknown (carrier error {error.response.status_code})"

parcels = [(carrier, f"{carrier[:2].upper()}{n:03}")
           for carrier in LATENCY for n in range(10)]
limits = {carrier: asyncio.Semaphore(5) for carrier in LATENCY}

async with httpx.AsyncClient(transport=httpx.MockTransport(carriers)) as client:
    results = await asyncio.gather(*(track(client, limits, c, p) for c, p in parcels))

print(Counter(status for _, status in results))
print("peak in flight per carrier:", dict(peak))
print(results[0], results[7], results[25], sep="\n")
```

Thirty parcels, a broken carrier and an overloaded one, and the page is ready in well under a second: the slow carrier's ten requests run in two batches of five, each cut off at 200 ms. Things worth copying:

- **One client for all requests.** `httpx.AsyncClient` keeps connections open and reuses them; creating a client per request throws that away.
- **A limit per resource**, not one global limit, because each carrier has its own rate limit.
- **The timeout sits inside the semaphore.** Time spent queueing for a permit doesn't count against the request's deadline. Put the timeout outside and the last parcels would time out while still waiting their turn.
- **Errors become values at the edge.** Each `track` call turns failures into a status the page can show, so `gather` never sees an exception. Unexpected errors (a bug in the parsing, say) still propagate, as they should.

## How it's done at work

A real program has one entry point that starts the loop. Everything else is `async def` functions awaited from there:

```python static
import asyncio

async def main() -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        statuses = await track_everything(client)
    print(statuses)

if __name__ == "__main__":
    asyncio.run(main())        # creates the loop, runs main(), cancels leftovers, closes the loop
```

- **Frameworks own the loop.** In FastAPI (the backend phase) you never call `asyncio.run`: the server runs the loop and awaits your endpoint functions. In Jupyter, as in this course's runner, a loop is already running and you `await` at the top level.
- **Structured concurrency.** Teams increasingly ban bare `create_task` in favour of TaskGroups, so every task has an owner that waits for it. The [Trio](https://trio.readthedocs.io/) library pioneered this, and AnyIO brings the same style to asyncio.
- **Debug mode.** Running with `asyncio.run(main(), debug=True)` or the environment variable `PYTHONASYNCIODEBUG=1` logs coroutines that were never awaited and any callback that blocks the loop for more than 100 ms.
- **Reviewers look for** missing `await`s, unbounded `gather` over user-sized input, network calls with no timeout, blocking calls inside `async def`, `except BaseException` or bare `except:` around awaits, and tasks created without anything awaiting them.

## Common mistakes

- **Forgetting `await`.** You get a coroutine object instead of a result and a "never awaited" warning.
- **Calling a blocking function in `async def`**: `requests`, `time.sleep`, a synchronous database driver. The program still works, one request at a time, and nobody notices until there's load.
- **`gather` over thousands of items with no limit.** Add a semaphore or a worker queue.
- **Timeouts nowhere, or around the queueing as well as the request.**
- **Swallowing `CancelledError`** with a bare `except:`, which breaks timeouts and shutdown.
- **Fire-and-forget tasks** that fail silently or get garbage-collected. Keep a reference and await it, or use a TaskGroup.
- **Expecting async to speed up CPU work.** It can't.
- **Check-then-act across an `await`**, which lets two tasks both pass the check.

## Practice

The tests in these exercises use fake services that count how many calls are running at once. They never time your code, so a slow computer can't fail you, and a fast one can't hide a bug.

:::exercise async-bounded-fetch Fetch with a concurrency limit
A pricing service has to look up a list of product ids by calling `await fetch(product_id)`. Write `fetch_all(ids, fetch, limit)` that:

- returns the results **in the same order as `ids`**,
- runs the fetches concurrently, but never more than `limit` at once,
- lets an exception from any fetch propagate (don't hide it).

The starter fetches one at a time, so it works but never runs two calls together. The tests check the peak number of calls in flight: with 20 ids and a limit of 5 it must be exactly 5.

@@starter
import asyncio

async def fetch_all(ids, fetch, limit):
    results = []
    for product_id in ids:
        results.append(await fetch(product_id))
    return results

@@solution
import asyncio

async def fetch_all(ids, fetch, limit):
    sem = asyncio.Semaphore(limit)

    async def one(product_id):
        async with sem:
            return await fetch(product_id)

    return await asyncio.gather(*(one(product_id) for product_id in ids))

@@tests
import asyncio

class FakePricing:
    def __init__(self, fail_on=None):
        self.now = 0
        self.peak = 0
        self.fail_on = fail_on

    async def fetch(self, product_id):
        self.now += 1
        self.peak = max(self.peak, self.now)
        try:
            # later ids answer faster, so the finishing order differs from the input order
            await asyncio.sleep(0.002 * (25 - int(product_id[1:])))
            if product_id == self.fail_on:
                raise LookupError(f"unknown product {product_id}")
            return f"price-of-{product_id}"
        finally:
            self.now -= 1

async def test_order_kept():
    """Results come back in the order of the ids, not the order the calls finish"""
    api = FakePricing()
    ids = [f"P{n}" for n in range(8)]
    got = await fetch_all(ids, api.fetch, 8)
    assert list(got) == [f"price-of-{i}" for i in ids], f"got {got}"

async def test_runs_concurrently_up_to_limit():
    """20 ids with limit 5: exactly 5 calls are ever in flight at once"""
    api = FakePricing()
    await fetch_all([f"P{n}" for n in range(20)], api.fetch, 5)
    assert api.peak <= 5, f"{api.peak} calls ran at once; the limit is 5"
    assert api.peak == 5, f"only {api.peak} call(s) ever ran at once: run them concurrently, up to the limit"

async def test_small_limit_and_large_limit():
    """A limit of 2 is respected, and a limit above the number of ids runs them all at once"""
    api = FakePricing()
    await fetch_all([f"P{n}" for n in range(6)], api.fetch, 2)
    assert api.peak == 2, f"peak was {api.peak} with limit 2"
    api = FakePricing()
    await fetch_all([f"P{n}" for n in range(4)], api.fetch, 10)
    assert api.peak == 4, f"peak was {api.peak}; all 4 should run at once when the limit is 10"

async def test_empty():
    """No ids: an empty result"""
    assert list(await fetch_all([], FakePricing().fetch, 3)) == []

async def test_errors_propagate():
    """An error from a fetch reaches the caller"""
    api = FakePricing(fail_on="P3")
    raised = False
    try:
        await fetch_all([f"P{n}" for n in range(6)], api.fetch, 3)
    except* LookupError:          # catches a plain LookupError or one inside an ExceptionGroup
        raised = True
    assert raised, "the LookupError from P3 should propagate to the caller"

@@hint
Create one `asyncio.Semaphore(limit)`, and wrap each call in a small `async def` that does `async with sem: return await fetch(product_id)`.

@@hint
`asyncio.gather(*coroutines)` runs them concurrently and returns results in the order you passed them in.
:::

:::exercise async-timeout-fallback A quote with a deadline
A checkout page asks a shipping partner for a delivery quote, but mustn't keep the customer waiting. Write `quote_or_fallback(get_quote, timeout, fallback)`:

- `get_quote` is an async function with no arguments; await `get_quote()` with a deadline of `timeout` seconds,
- if it finishes in time, return its result,
- if the deadline passes, return `fallback` (the slow call must be cancelled, not left running),
- any **other** error, such as `ConnectionError`, must propagate: a broken partner is a different problem from a slow one, and hiding it hides outages.

@@starter
import asyncio

async def quote_or_fallback(get_quote, timeout, fallback):
    return await get_quote()

@@solution
import asyncio

async def quote_or_fallback(get_quote, timeout, fallback):
    try:
        async with asyncio.timeout(timeout):
            return await get_quote()
    except TimeoutError:
        return fallback

@@tests
import asyncio

def make_partner(delay, result=4.99, error=None):
    state = {"finished": False, "cancelled": False}

    async def get_quote():
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise
        if error:
            raise error
        state["finished"] = True
        return result

    return get_quote, state

async def test_fast_quote():
    """A quote that arrives in time is returned"""
    get_quote, _ = make_partner(0.001, result=3.25)
    assert await quote_or_fallback(get_quote, 0.5, fallback=5.0) == 3.25

async def test_slow_quote_falls_back():
    """A quote slower than the deadline gives the fallback"""
    get_quote, state = make_partner(0.3)
    got = await quote_or_fallback(get_quote, 0.02, fallback=5.0)
    assert got == 5.0, f"got {got!r}, expected the fallback 5.0"
    assert not state["finished"], "the slow quote was allowed to finish"

async def test_slow_quote_is_cancelled():
    """The slow call is cancelled, not left running in the background"""
    get_quote, state = make_partner(0.3)
    await quote_or_fallback(get_quote, 0.02, fallback=5.0)
    assert state["cancelled"], "the slow get_quote() should be cancelled when the deadline passes"

async def test_other_errors_propagate():
    """A ConnectionError is not turned into the fallback"""
    get_quote, _ = make_partner(0.001, error=ConnectionError("partner down"))
    try:
        await quote_or_fallback(get_quote, 0.5, fallback=5.0)
    except ConnectionError:
        return
    raise AssertionError("ConnectionError should propagate: only a timeout means 'use the fallback'")

@@hint
`async with asyncio.timeout(timeout):` around the `await`. It cancels the call and raises `TimeoutError` when the deadline passes.

@@hint
Catch only `TimeoutError`. `except Exception` would also catch the `ConnectionError`.
:::

:::exercise async-order-workers A pool of packing workers
A warehouse system packs orders with `await pack(order_id)`, which returns a parcel label, or raises `ValueError` for an order it can't pack (an item out of stock, say). Write `pack_orders(order_ids, pack, workers)` using an `asyncio.Queue` and `workers` worker tasks. Return a tuple `(labels, problems)`:

- `labels`: a dict mapping each packed order id to its label,
- `problems`: a dict mapping each failed order id to its error message (`str(error)`).

A failed order must not stop a worker: it records the problem and moves on to the next order. Exactly `workers` orders should be packed at once while there's enough work, and every worker task must be finished or cancelled when the function returns.

@@starter
import asyncio

async def pack_orders(order_ids, pack, workers):
    labels = {}
    problems = {}
    for order_id in order_ids:
        labels[order_id] = await pack(order_id)
    return labels, problems

@@solution
import asyncio

async def pack_orders(order_ids, pack, workers):
    labels = {}
    problems = {}
    queue = asyncio.Queue()
    for order_id in order_ids:
        queue.put_nowait(order_id)

    async def worker():
        while True:
            order_id = await queue.get()
            try:
                labels[order_id] = await pack(order_id)
            except ValueError as error:
                problems[order_id] = str(error)
            finally:
                queue.task_done()

    async with asyncio.TaskGroup() as tg:
        tasks = [tg.create_task(worker()) for _ in range(workers)]
        await queue.join()
        for task in tasks:
            task.cancel()
    return labels, problems

@@tests
import asyncio

class FakePacker:
    def __init__(self, broken=()):
        self.now = 0
        self.peak = 0
        self.broken = set(broken)
        self.calls = []

    async def pack(self, order_id):
        self.calls.append(order_id)
        self.now += 1
        self.peak = max(self.peak, self.now)
        try:
            await asyncio.sleep(0.003)
            if order_id in self.broken:
                raise ValueError(f"{order_id}: item out of stock")
            return f"LABEL-{order_id}"
        finally:
            self.now -= 1

async def test_packs_everything():
    """Every order gets its label"""
    packer = FakePacker()
    ids = [f"ORD-{n}" for n in range(12)]
    labels, problems = await pack_orders(ids, packer.pack, 4)
    assert labels == {i: f"LABEL-{i}" for i in ids}, f"got {labels}"
    assert problems == {}

async def test_failures_recorded_and_work_continues():
    """A failed order is recorded and the other orders are still packed"""
    packer = FakePacker(broken={"ORD-1", "ORD-5"})
    ids = [f"ORD-{n}" for n in range(10)]
    try:
        labels, problems = await pack_orders(ids, packer.pack, 2)
    except* ValueError:
        raise AssertionError("a failed order crashed the run: catch ValueError for each order")
    assert problems == {"ORD-1": "ORD-1: item out of stock", "ORD-5": "ORD-5: item out of stock"}, f"problems: {problems}"
    assert set(labels) == set(ids) - {"ORD-1", "ORD-5"}, f"packed: {sorted(labels)}"

async def test_worker_count():
    """With 20 orders and 4 workers, exactly 4 orders are packed at once"""
    packer = FakePacker()
    await pack_orders([f"ORD-{n}" for n in range(20)], packer.pack, 4)
    assert packer.peak == 4, f"peak in flight was {packer.peak}; expected 4 workers busy at once"
    assert len(packer.calls) == 20, f"pack was called {len(packer.calls)} times for 20 orders"

async def test_no_tasks_left_running():
    """No worker tasks are still running when the function returns"""
    before = asyncio.all_tasks()
    await pack_orders([f"ORD-{n}" for n in range(5)], FakePacker().pack, 3)
    leftover = asyncio.all_tasks() - before
    for task in leftover:
        task.cancel()
    assert not leftover, f"{len(leftover)} task(s) still running: cancel the workers once the queue is done"

async def test_no_orders():
    """No orders: two empty dicts, and nothing left running"""
    before = asyncio.all_tasks()
    assert await pack_orders([], FakePacker().pack, 3) == ({}, {})
    leftover = asyncio.all_tasks() - before
    for task in leftover:
        task.cancel()
    assert not leftover, "worker tasks were left running"

@@hint
Put every order id on an `asyncio.Queue`. Each worker loops: `order_id = await queue.get()`, pack it inside `try`/`except ValueError`, and call `queue.task_done()` in a `finally`.

@@hint
Start the workers inside `async with asyncio.TaskGroup() as tg:`, then `await queue.join()` and `cancel()` each worker task before the block ends.
:::

:::exercise async-carrier-tracking Track parcels across carriers
Build the tracking function from the worked case. Write `track_all(client, parcel_ids, limit, timeout)`:

- for each id, `GET /track/<id>` with the `httpx.AsyncClient` you're given (its `base_url` is already set),
- at most `limit` requests in flight at once,
- each request has a deadline of `timeout` seconds, measured from when it actually starts (not while it waits for a permit),
- return a dict mapping each parcel id to the `"status"` field of the JSON reply, or `"unknown"` if the request timed out, returned an error status (4xx or 5xx), or failed with an `httpx.TransportError` (such as a refused connection).

@@starter
import asyncio
import httpx

async def track_all(client, parcel_ids, limit, timeout):
    statuses = {}
    for parcel_id in parcel_ids:
        response = await client.get(f"/track/{parcel_id}")
        statuses[parcel_id] = response.json()["status"]
    return statuses

@@solution
import asyncio
import httpx

async def track_all(client, parcel_ids, limit, timeout):
    sem = asyncio.Semaphore(limit)

    async def track(parcel_id):
        async with sem:
            try:
                async with asyncio.timeout(timeout):
                    response = await client.get(f"/track/{parcel_id}")
                response.raise_for_status()
                return parcel_id, response.json()["status"]
            except (TimeoutError, httpx.HTTPStatusError, httpx.TransportError):
                return parcel_id, "unknown"

    return dict(await asyncio.gather(*(track(p) for p in parcel_ids)))

@@tests
import asyncio
import httpx

class FakeCarrier:
    """Parcel ids say how the carrier behaves: SLOW-* takes 0.3 s, GONE-* is a 404,
    DOWN-* is a 503, DROP-* refuses the connection, anything else answers in 5 ms."""
    def __init__(self):
        self.now = 0
        self.peak = 0

    async def handler(self, request):
        parcel = request.url.path.rsplit("/", 1)[-1]
        if parcel.startswith("DROP"):
            raise httpx.ConnectError("connection refused", request=request)
        self.now += 1
        self.peak = max(self.peak, self.now)
        try:
            await asyncio.sleep(0.3 if parcel.startswith("SLOW") else 0.005)
        finally:
            self.now -= 1
        if parcel.startswith("GONE"):
            return httpx.Response(404, json={"error": "no such parcel"})
        if parcel.startswith("DOWN"):
            return httpx.Response(503, json={"error": "try later"})
        return httpx.Response(200, json={"parcel": parcel, "status": f"depot {parcel[-1]}"})

def client_for(carrier):
    return httpx.AsyncClient(base_url="https://carrier.example", transport=httpx.MockTransport(carrier.handler))

async def test_statuses():
    """Returns each parcel's status"""
    carrier = FakeCarrier()
    async with client_for(carrier) as client:
        got = await track_all(client, ["P1", "P2", "P3"], 3, 1.0)
    assert got == {"P1": "depot 1", "P2": "depot 2", "P3": "depot 3"}, f"got {got}"

async def test_failures_are_unknown():
    """Timeouts, 404s, 503s and refused connections all become 'unknown'"""
    carrier = FakeCarrier()
    async with client_for(carrier) as client:
        try:
            got = await track_all(client, ["P1", "SLOW-2", "GONE-3", "DOWN-4", "DROP-5"], 5, 0.05)
        except* Exception as group:
            raise AssertionError(f"a failed parcel crashed the whole call: {group.exceptions[0]!r}")
    assert got.get("P1") == "depot 1", f"P1: {got.get('P1')!r}"
    for parcel in ["SLOW-2", "GONE-3", "DOWN-4", "DROP-5"]:
        assert got.get(parcel) == "unknown", f"{parcel} should be 'unknown', got {got.get(parcel)!r}"

async def test_limit():
    """24 parcels with limit 6: exactly 6 requests in flight at once"""
    carrier = FakeCarrier()
    async with client_for(carrier) as client:
        await track_all(client, [f"P{n}" for n in range(24)], 6, 1.0)
    assert carrier.peak == 6, f"peak in flight was {carrier.peak}, expected 6"

async def test_waiting_does_not_count_against_the_deadline():
    """Parcels queued behind slow ones still get their full deadline once they start"""
    carrier = FakeCarrier()
    ids = ["SLOW-1", "SLOW-2"] + [f"P{n}" for n in range(6)]
    async with client_for(carrier) as client:
        got = await track_all(client, ids, 2, 0.1)
    fast = {p: got.get(p) for p in ids[2:]}
    assert all(v == f"depot {p[-1]}" for p, v in fast.items()), \
        f"fast parcels came back as {fast}: start each timeout inside the semaphore, not around the waiting"

@@hint
Reuse the pattern from the first exercise: a semaphore and one small `async def` per parcel, all run with `asyncio.gather`.

@@hint
Inside `async with sem:`, put `async with asyncio.timeout(timeout):` around the `client.get`. Then call `response.raise_for_status()` and catch `(TimeoutError, httpx.HTTPStatusError, httpx.TransportError)`.
:::

:::quiz asyncio-quiz Quick check
? A FastAPI endpoint is written as `async def` and calls `requests.get()`, which takes 2 seconds. Fifty users call it at once. What happens?
- [ ] All 50 finish in about 2 seconds, because the endpoint is async
- [x] The call blocks the event loop, so the requests are handled one after another and the last user waits about 100 seconds
- [ ] Python raises an error because `requests` isn't async
> `async def` only helps if the code inside awaits. A blocking call holds the only thread. Use `httpx.AsyncClient` (awaited), or make the endpoint a plain `def` so the framework runs it in a thread pool.

? You need to compress 5,000 large log files on a 16-core server. Will rewriting the loop with asyncio make it faster?
- [ ] Yes, `gather` runs them in parallel
- [x] No: compression is CPU work, and asyncio runs on one thread
- [ ] Only if you add a semaphore
> Asyncio overlaps *waiting*. CPU-bound work needs processes (or a library that releases the GIL), covered in the next lesson.

? Your code does `await asyncio.gather(*(fetch(url) for url in urls))` and `urls` comes from a user's upload. What's the risk?
- [x] A 50,000-line upload starts 50,000 requests at once
- [ ] The results come back in a random order
- [ ] gather can only take 100 coroutines
> Bound the concurrency with a semaphore or a fixed pool of queue workers. Results from `gather` are in input order.

? Which of these handlers inside a task would stop `asyncio.timeout()` from working? (Choose all that apply.)
- [ ] `except Exception:`
- [x] a bare `except:`
- [x] `except BaseException:`
- [ ] `except TimeoutError:`
> Timeouts work by cancelling the task, which raises `CancelledError`, a `BaseException`. `except Exception` lets it through; the other two swallow it unless you re-raise.

? Three tasks in a TaskGroup fetch a product's price, stock and reviews. The stock call raises an error. What happens to the other two?
- [ ] They finish normally and the error is ignored
- [x] They're cancelled, and the group raises an ExceptionGroup containing the stock error
- [ ] They keep running in the background after the error is raised
> That's the TaskGroup rule: one failure fails the job, and nothing is left running. `gather` without `return_exceptions=True` would raise the error but leave the other two running.

? Where should the per-request timeout go when you also use a semaphore?
- [x] Inside `async with sem:`, so it only covers the request itself
- [ ] Outside the semaphore, so it also covers the time spent waiting for a permit
> Otherwise requests at the back of the queue run out of time before they even start, and you report a healthy service as slow.
:::

## What's next

Asyncio overlaps waiting on one thread. [Threads, processes and the GIL](/learn/professional-python/threads-processes-and-the-gil) covers the other two ways to do several things at once: threads, for blocking libraries, and processes, for using every CPU core. It also covers the race conditions and deadlocks that come with them.
