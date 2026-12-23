---
title: Decorators and context managers
summary: Functions as values, closures, decorators for timing, caching and retries, and context managers for safe setup and clean-up.
minutes: 50
kind: lesson
---

These two features are everywhere in professional Python code. FastAPI routes are decorators (`@app.get("/")`), and every file you open safely uses a context manager (`with open(...)`). By the end of this lesson you'll know how both work under the hood.

## Functions are values

In Python, functions are objects like any other. You can store them in variables, put them in lists and pass them to other functions:

```python
def double(x):
    return x * 2

def square(x):
    return x * x

operations = [double, square, abs]
for op in operations:
    print(op.__name__, op(-3))

def apply_twice(func, value):
    return func(func(value))

print(apply_twice(double, 5))
```

You've already done this: `sorted(teams, key=len)` passes the `len` function to `sorted`.

## Functions that return functions (closures)

A function defined inside another can use the outer function's variables, even after the outer function has finished. This is a **closure**:

```python
def make_delivery_fee(base_pence, per_kg_pence):
    def fee(weight_kg):
        return base_pence + round(per_kg_pence * weight_kg)
    return fee

standard = make_delivery_fee(399, 50)
express = make_delivery_fee(899, 120)
print(standard(2.5), express(2.5))
```

Each returned `fee` function remembers its own `base_pence` and `per_kg_pence`.

### Changing a captured variable: nonlocal

A closure can *read* the outer function's variables freely. Assigning to one is different: assignment makes a name local to the inner function, so this fails:

```python expect-error
def make_ticket_numbers():
    last = 0
    def next_ticket():
        last += 1          # assignment makes `last` local to next_ticket...
        return last        # ...so it has no value yet
    return next_ticket

next_ticket = make_ticket_numbers()
print(next_ticket())
```

`nonlocal` says "this name belongs to the enclosing function":

```python
def make_ticket_numbers(prefix):
    last = 0
    def next_ticket():
        nonlocal last
        last += 1
        return f"{prefix}-{last:04}"
    return next_ticket

support = make_ticket_numbers("SUP")
billing = make_ticket_numbers("BIL")
print(support(), support(), billing(), support())
```

Each closure has its own `last`. (`global` does the same for module-level names, and is almost always a sign the state should live in an object or be passed in instead.)

## Decorators

A **decorator** is a function that takes a function and returns a new function, usually one that adds behaviour around the original:

```python
import time

def timed(func):
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        result = func(*args, **kwargs)
        elapsed = (time.perf_counter() - start) * 1000
        print(f"{func.__name__} took {elapsed:.2f} ms")
        return result
    return wrapper

@timed
def slow_sum(n):
    return sum(i * i for i in range(n))

print(slow_sum(200_000))
```

`@timed` above the definition is just shorthand for `slow_sum = timed(slow_sum)`. The `*args, **kwargs` in the wrapper accept any arguments and pass them through unchanged, so the decorator works on any function.

One improvement: use `functools.wraps` so the decorated function keeps its name and docstring:

```python
import functools

def logged(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        print(f"calling {func.__name__}{args}")
        return func(*args, **kwargs)
    return wrapper

@logged
def convert(amount_pence, rate):
    """Convert an amount to another currency at the given rate."""
    return round(amount_pence * rate)

print(convert(2_500, 1.17))
print(convert.__name__, "-", convert.__doc__)
```

### Decorators with arguments

To configure a decorator, add one more layer: a function that takes the settings and returns the decorator. A first attempt at a retry decorator, for calls that sometimes fail, such as fetching exchange rates from a supplier's API:

```python
import functools

def retry(times):
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(1, times + 1):
                try:
                    return func(*args, **kwargs)
                except ConnectionError as error:
                    print(f"attempt {attempt} failed: {error}")
            raise ConnectionError(f"gave up after {times} attempts")
        return wrapper
    return decorator

calls = {"n": 0}

@retry(times=3)
def fetch_rates():
    calls["n"] += 1
    if calls["n"] < 3:
        raise ConnectionError("timeout")
    return {"EUR": 1.17}

print(fetch_rates())
```

It works, and code like it is everywhere. It also has four problems that hurt in production:

1. **No waiting.** It retries instantly. If the supplier is overloaded, three instant retries add to the overload.
2. **Everyone retries together.** If a thousand clients fail at the same moment and all wait the same time, they all come back at the same moment too.
3. **It throws away the real error.** The final `ConnectionError("gave up...")` is new, so the original message and traceback, which say *what* went wrong, are lost:

```python
import functools

def retry(times):
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(1, times + 1):
                try:
                    return func(*args, **kwargs)
                except ConnectionError:
                    pass
            raise ConnectionError(f"gave up after {times} attempts")
        return wrapper
    return decorator

@retry(times=2)
def fetch_rates():
    raise ConnectionError("TLS handshake failed with rates.example.com")

try:
    fetch_rates()
except ConnectionError as e:
    print("caught:", e)
    print("original error kept?", e.__cause__, e.__context__)
```

4. **It retries anything.** Retrying a request that *reads* exchange rates is harmless. Retrying one that *charges a card* might charge the customer twice: the first attempt may have succeeded on the server, with only the response lost on the way back. Only retry operations that are **idempotent**, meaning that doing them twice has the same effect as doing them once (reads, or writes protected by an idempotency key, which [Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks) covers).

A production-quality version waits longer after each failure (**exponential backoff**), randomises the wait (**jitter**) so clients spread out, retries only errors that are worth retrying, and re-raises the **original** exception when it gives up. The `sleep` and `rand` functions are parameters so tests (and this page) don't actually have to wait:

```python
import functools
import random
import time

def retry(attempts=3, base_delay=0.5, max_delay=8.0, retry_on=(ConnectionError, TimeoutError),
          sleep=time.sleep, rand=random.random):
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except retry_on as error:
                    if attempt == attempts:
                        raise                                   # the original error, traceback and all
                    cap = min(max_delay, base_delay * 2 ** (attempt - 1))
                    delay = rand() * cap                        # "full jitter": anywhere from 0 to cap
                    print(f"{func.__name__}: {error!r}; retry {attempt} in {delay:.2f}s")
                    sleep(delay)
        return wrapper
    return decorator

waits = []
calls = {"n": 0}

@retry(attempts=4, sleep=waits.append, rand=random.Random(1).random)
def fetch_rates():
    calls["n"] += 1
    if calls["n"] < 4:
        raise TimeoutError("rates.example.com did not answer in 5s")
    return {"EUR": 1.17}

print(fetch_rates())
print("waited:", [round(w, 2) for w in waits])

@retry(attempts=2, sleep=lambda s: None)
def fetch_broken():
    raise ConnectionError("TLS handshake failed")

try:
    fetch_broken()
except ConnectionError as e:
    print("gave up with the real error:", e)

@retry(attempts=5, sleep=lambda s: None)
def parse_rates():
    raise ValueError("bad JSON")          # not in retry_on: fails immediately, no retries

try:
    parse_rates()
except ValueError as e:
    print("not retried:", e)
```

The caps on the waits double (0.5, 1, 2 seconds...) up to `max_delay`, and jitter picks a random point below each cap. A bare `raise` inside `except` re-raises the exception being handled, unchanged. If you'd rather raise your own error type, chain it with `raise RetriesExhausted(...) from error`, which keeps the original as `__cause__`.

At work, don't write this yourself unless you must: libraries such as [tenacity](https://tenacity.readthedocs.io/) and the retry options in HTTP clients do it, including honouring a server's `Retry-After` header. [Calling APIs and web scraping](/learn/professional-python/calling-apis-and-web-scraping) shows them. But you now know what to look for when you configure one.

## Built-in decorators worth knowing

`functools.cache` remembers the result for each set of arguments, a technique called **memoisation**:

```python
import functools

@functools.cache                        # remember results of previous calls
def fib(n):
    return n if n < 2 else fib(n - 1) + fib(n - 2)

print(fib(80))                          # instant; without the cache this would take years
print(fib.cache_info())
```

[Algorithms and complexity](/learn/professional-python/algorithms-and-complexity) counts the calls this saves. Two cautions:

- **`functools.cache` never forgets.** Every distinct argument stays in memory for the life of the program. For inputs that keep changing (user ids, timestamps), use `functools.lru_cache(maxsize=1024)`, which evicts the least recently used results. Arguments must be hashable, and the function should be **pure**: same arguments, same answer, no side effects. Caching a function that reads a database or the clock returns stale answers.
- **Caching methods keeps objects alive.** On a method, `self` is one of the arguments, so the cache holds a reference to every instance it has seen and they're never freed:

```python
import functools, gc, weakref

alive = weakref.WeakSet()                 # tracks objects without keeping them alive

class Quote:
    def __init__(self, base_pence):
        self.base_pence = base_pence
        alive.add(self)

    @functools.lru_cache(maxsize=None)
    def price(self, quantity):
        return self.base_pence * quantity

for i in range(1_000):
    Quote(i).price(2)                     # each Quote is thrown away immediately...
gc.collect()
print(len(alive), "Quote objects still in memory")   # ...but the cache holds on to them
```

For per-object caching, use `functools.cached_property` (stored on the instance, freed with it) or a cache inside the object. [The Python object model](/learn/professional-python/the-python-object-model) explains how `cached_property` works.

You've also met `@property` and `@dataclass`. `@classmethod` and `@staticmethod` change how a method receives its first argument ([Classes and objects](/learn/professional-python/classes-and-objects)), and you'll meet `@pytest.fixture` and `@app.get(...)` (FastAPI) later. They're all decorators.

## Context managers

A **context manager** sets something up when a `with` block starts and guarantees clean-up when it ends, even if an error happens:

```python static
with open("data.csv") as f:   # file opened
    data = f.read()
# file closed here, guaranteed
```

The easiest way to write your own is with `contextlib.contextmanager` and a generator. Everything before `yield` is setup; everything after is clean-up:

```python
from contextlib import contextmanager
import time

@contextmanager
def timer(label):
    start = time.perf_counter()
    try:
        yield
    finally:
        print(f"{label}: {(time.perf_counter() - start) * 1000:.1f} ms")

with timer("building a list"):
    squares = [n * n for n in range(300_000)]
```

The `try`/`finally` ensures the clean-up runs even if the block raises an error.

Context managers can also hand a value to the block with `yield value`, received with `as`:

```python
from contextlib import contextmanager

@contextmanager
def temporary_setting(settings, key, value):
    old = settings[key]
    settings[key] = value
    try:
        yield settings
    finally:
        settings[key] = old

config = {"stake": 10}
with temporary_setting(config, "stake", 50) as c:
    print("inside:", c)
print("after:", config)
```

The class-based version defines `__enter__` and `__exit__`. If the block raises, `__exit__` receives the exception's type, value and traceback (otherwise all three are `None`). Its **return value** decides what happens next: a true value **swallows** the exception, as if it never happened; `False` or `None` lets it carry on to the caller.

```python
class Transaction:
    """Undo changes to a ledger if the block fails."""

    def __init__(self, ledger):
        self.ledger = ledger

    def __enter__(self):
        self.snapshot = list(self.ledger)
        return self.ledger

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:          # an error happened: roll back
            self.ledger[:] = self.snapshot
            print("rolled back:", exc)
        return False                      # never swallow: the caller must know it failed

ledger = [100]
try:
    with Transaction(ledger) as entries:
        entries.append(-20)
        raise ValueError("payment failed")
except ValueError as e:
    print("caller still sees:", e)
print(ledger)
```

The rollback runs, *and* the caller hears about the failure. That's what database libraries do: Python's own `sqlite3` connection, used as `with conn:`, commits if the block succeeds and rolls back and **re-raises** if it fails.

Returning `True` here would be a serious bug. It would swallow *every* exception, including a `NameError` from a typo inside the block, and the program would carry on as though the payment had gone through. Phase 1's rule applies: never hide errors you didn't expect.

Swallowing is right only for a specific, expected exception that genuinely means "nothing to do". The standard library has a context manager for exactly that, and it names the exception it ignores:

```python
import contextlib
import os

with contextlib.suppress(FileNotFoundError):      # deleting a file that isn't there is fine
    os.remove("old-export.csv")
print("carried on")
```

## Practice

:::exercise count-calls Count calls
Write a decorator `count_calls` that counts how many times the decorated function is called. Store the count on the wrapper as an attribute called `calls` (starting at 0). Use `functools.wraps`.

@@starter
import functools

def count_calls(func):
    return func

@@solution
import functools

def count_calls(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        wrapper.calls += 1
        return func(*args, **kwargs)
    wrapper.calls = 0
    return wrapper

@@tests
def test_counts():
    """Counts each call and returns the result"""
    @count_calls
    def add(a, b):
        return a + b
    assert add.calls == 0
    assert add(2, 3) == 5
    add(1, 1)
    assert add.calls == 2

def test_keeps_name():
    """Keeps the original name"""
    @count_calls
    def my_function():
        pass
    assert my_function.__name__ == "my_function"

def test_kwargs():
    """Passes keyword arguments through"""
    @count_calls
    def greet(name, greeting="Hello"):
        return f"{greeting}, {name}"
    assert greet("Ada", greeting="Hi") == "Hi, Ada"

@@hint
Functions are objects, so you can set attributes on them: `wrapper.calls = 0` after defining `wrapper`, and `wrapper.calls += 1` inside it.
:::

:::exercise validate-decorator Validate probabilities
Write a decorator `check_probability` for functions whose **first** argument is a probability. If that argument isn't between 0 and 1 (inclusive), raise `ValueError` without calling the function. Otherwise call it normally.

@@starter
import functools

def check_probability(func):
    return func

@@solution
import functools

def check_probability(func):
    @functools.wraps(func)
    def wrapper(probability, *args, **kwargs):
        if not 0 <= probability <= 1:
            raise ValueError(f"probability must be between 0 and 1, got {probability}")
        return func(probability, *args, **kwargs)
    return wrapper

@@tests
def test_valid():
    """Valid probabilities pass through"""
    @check_probability
    def fair_odds(p):
        return 1 / p
    assert fair_odds(0.5) == 2

def test_invalid():
    """Invalid probabilities raise ValueError before the function runs"""
    called = []
    @check_probability
    def f(p):
        called.append(p)
    for bad in [-0.1, 1.5]:
        try:
            f(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad} should raise ValueError")
    assert called == [], "the function shouldn't run for invalid input"

def test_extra_args():
    """Other arguments are passed through"""
    @check_probability
    def ev(p, odds, stake=1):
        return p * stake * (odds - 1) - (1 - p) * stake
    assert ev(0.5, 3.0, stake=2) == 1.0
:::

:::exercise suppress-cm A context manager that catches errors
Using `contextlib.contextmanager`, write `ignore_errors(*error_types)`. Errors of the given types raised inside the `with` block are swallowed and recorded in a list that the context manager yields. Other errors propagate normally.

```python static
with ignore_errors(ValueError, KeyError) as caught:
    int("oops")
print(caught)   # [ValueError("invalid literal for int() ...")]
```

@@starter
from contextlib import contextmanager

@contextmanager
def ignore_errors(*error_types):
    caught = []
    yield caught

@@solution
from contextlib import contextmanager

@contextmanager
def ignore_errors(*error_types):
    caught = []
    try:
        yield caught
    except error_types as error:
        caught.append(error)

@@tests
def test_swallows_listed_errors():
    """Listed errors are caught and recorded"""
    with ignore_errors(ValueError) as caught:
        int("oops")
    assert len(caught) == 1 and isinstance(caught[0], ValueError)

def test_no_error():
    """No error, nothing recorded"""
    with ignore_errors(ValueError) as caught:
        x = 1 + 1
    assert caught == []

def test_other_errors_propagate():
    """Other errors are not swallowed"""
    try:
        with ignore_errors(ValueError):
            {}["missing"]
    except KeyError:
        return
    raise AssertionError("KeyError should not be swallowed")

@@hint
Wrap the `yield` in `try`/`except`. `except error_types as error:` works when `error_types` is a tuple of exception classes.
:::

:::exercise retry-backoff A retry decorator for production
Write `retry(attempts, base_delay, retry_on, sleep, rand)`, a decorator factory for calling an unreliable but **idempotent** service, such as fetching a parcel's tracking status.

- Call the function. If it returns, return its result.
- If it raises an exception that is an instance of one of the classes in the tuple `retry_on`, and this wasn't the last attempt, wait and try again. `attempts` is the total number of calls allowed.
- The wait before retry number *n* (1 for the first retry) is `rand() * base_delay * 2 ** (n - 1)`: exponential backoff with full jitter. Call `sleep(seconds)` to wait.
- After the last attempt fails, re-raise **the original exception object** (not a new one).
- Any other exception propagates immediately, with no retries and no waiting.
- Use `functools.wraps`.

`sleep` and `rand` are passed in so the tests can record the waits instead of waiting.

@@starter
import functools

def retry(attempts, base_delay, retry_on, sleep, rand):
    def decorator(func):
        return func
    return decorator

@@solution
import functools

def retry(attempts, base_delay, retry_on, sleep, rand):
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except retry_on:
                    if attempt == attempts:
                        raise
                    sleep(rand() * base_delay * 2 ** (attempt - 1))
        return wrapper
    return decorator

@@tests
def flaky(failures, error=ConnectionError("tracking service timed out")):
    state = {"calls": 0}
    def get_status(parcel_id, verbose=False):
        """Fetch a parcel's tracking status."""
        state["calls"] += 1
        if state["calls"] <= failures:
            raise error
        return f"{parcel_id}: out for delivery" + (" (verbose)" if verbose else "")
    return get_status, state

def test_succeeds_after_failures():
    """Retries until the call succeeds, and passes arguments through"""
    waits = []
    func, state = flaky(2)
    wrapped = retry(4, 1.0, (ConnectionError,), waits.append, lambda: 1.0)(func)
    assert wrapped("P-17", verbose=True) == "P-17: out for delivery (verbose)"
    assert state["calls"] == 3

def test_exponential_backoff():
    """With rand() = 1, the waits double: 0.5, 1, 2"""
    waits = []
    func, _ = flaky(3)
    retry(5, 0.5, (ConnectionError,), waits.append, lambda: 1.0)(func)("P-1")
    assert waits == [0.5, 1.0, 2.0], waits

def test_jitter():
    """The wait is rand() times the backoff cap"""
    waits = []
    func, _ = flaky(2)
    values = iter([0.25, 0.5])
    retry(3, 2.0, (ConnectionError,), waits.append, lambda: next(values))(func)("P-1")
    assert waits == [0.5, 2.0], waits

def test_reraises_original():
    """After the last attempt, the original exception object is raised"""
    original = TimeoutError("no answer from tracking service")
    func, state = flaky(10, original)
    waits = []
    wrapped = retry(3, 1.0, (ConnectionError, TimeoutError), waits.append, lambda: 1.0)(func)
    try:
        wrapped("P-9")
    except TimeoutError as e:
        assert e is original, "re-raise the original exception, don't create a new one"
        assert state["calls"] == 3 and len(waits) == 2, "no wait after the final attempt"
        return
    raise AssertionError("expected the TimeoutError to be raised")

def test_other_errors_not_retried():
    """Exceptions not in retry_on propagate at once"""
    func, state = flaky(5, ValueError("malformed response"))
    waits = []
    wrapped = retry(5, 1.0, (ConnectionError,), waits.append, lambda: 1.0)(func)
    try:
        wrapped("P-2")
    except ValueError:
        assert state["calls"] == 1 and waits == []
        return
    raise AssertionError("expected ValueError")

def test_subclasses_and_wraps():
    """Subclasses of retry_on count, and the name and docstring are kept"""
    func, state = flaky(1, ConnectionResetError("reset"))
    wrapped = retry(2, 1.0, (ConnectionError,), lambda s: None, lambda: 0.0)(func)
    assert wrapped("P-3") == "P-3: out for delivery" and state["calls"] == 2
    assert wrapped.__name__ == "get_status" and "tracking" in wrapped.__doc__

@@hint
Loop `for attempt in range(1, attempts + 1)`, with `try: return func(*args, **kwargs)` inside. In `except retry_on:`, re-raise with a bare `raise` if `attempt == attempts`; otherwise sleep.

@@hint
The wait before retry `attempt` is `rand() * base_delay * 2 ** (attempt - 1)`, where `attempt` is the number of the call that just failed.
:::

:::quiz decorators-quiz Quick check
? What is `@timed` above `def f(): ...` shorthand for?
- [x] `f = timed(f)`
- [ ] `timed = f(timed)`
- [ ] Calling `timed()` every time `f` runs
> The decorator receives the function and returns a replacement.

? Why use `*args, **kwargs` in a decorator's wrapper?
- [x] So it can wrap functions with any parameters
- [ ] It's required syntax
- [ ] To make the function faster
> The wrapper accepts whatever it's given and passes it on.

? What does `functools.wraps` do?
- [x] Copies the original function's name and docstring onto the wrapper
- [ ] Caches results
- [ ] Wraps output in a box
> Without it, every decorated function would appear to be called "wrapper".

? In a `@contextmanager` generator, when does code after `yield` run?
- [x] When the `with` block ends
- [ ] Before the `with` block starts
- [ ] Never
> Put it in `finally` to make sure it runs even if the block raises.

? A context manager's `__exit__` rolls back a transaction and returns `True`. What's wrong?
- [x] It swallows every exception, so callers think the failed operation succeeded
- [ ] Nothing: returning `True` means the rollback worked
- [ ] `__exit__` must return `None`
> Roll back, then return `False` (or `None`) so the error reaches the caller.

? Which call is safe to wrap in an automatic retry?
- [x] Fetching a parcel's tracking status
- [ ] Charging a customer's card, with no idempotency key
- [ ] Sending a text message to a customer
> Only idempotent operations are safe to repeat: the first attempt may have succeeded even though you saw an error.
:::

## What's next

Decorators and context managers both wrap code that runs *later*. [Asyncio](/learn/professional-python/asyncio) takes that idea further, with code that pauses while it waits for the network and lets other work run in the meantime.
