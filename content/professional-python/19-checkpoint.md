---
title: "Checkpoint: Professional Python"
summary: Test your command of the whole phase, from git, the object model and algorithms to async code, concurrency, API clients and testing, before moving on to data analysis.
minutes: 60
kind: checkpoint
---

**Passing standard:** all six exercises pass and you score at least 18/22 on the quiz. Try it without hints first. If something feels shaky, the quiz explanations say which idea it tests, so you know which lesson to revisit.

:::quiz phase2-final Phase 2 quiz
? What's printed?
```python
class Counter:
    total = 0
    def __init__(self):
        Counter.total += 1

a, b, c = Counter(), Counter(), Counter()
print(Counter.total)
```
- [ ] 0
- [ ] 1
- [x] 3
> `total` is a class attribute shared by all instances, and each `__init__` adds 1.

? What does `@dataclass(frozen=True)` prevent?
- [x] Changing fields after the object is created
- [ ] Creating new instances
- [ ] Inheriting from the class
> Frozen dataclasses are immutable (and hashable).

? Which is a generator expression?
- [ ] `[x * 2 for x in data]`
- [x] `(x * 2 for x in data)`
- [ ] `{x * 2 for x in data}`
> Parentheses make a lazy generator; square brackets a list; braces a set.

? What happens the second time you loop over the same generator object?
- [ ] It starts again from the beginning
- [x] Nothing: it's already exhausted
- [ ] It raises a SyntaxError
> Create a new generator to iterate again.

? Which statements about decorators are true?
- [x] A decorator takes a function and returns a function
- [x] `@app.get("/")` in FastAPI is a decorator with an argument
- [ ] Decorators run every time the program imports any module
> They're applied once, when the decorated function is defined.

? What does `str | None` as a return type tell callers?
- [x] They must handle the case where nothing is returned
- [ ] The function returns both a string and None
- [ ] The function raises an error
> A type checker will insist the `None` case is handled.

? Your test suite passes on code that has a known bug. What does that tell you?
- [x] The tests are missing a case that checks that behaviour
- [ ] The bug doesn't matter
- [ ] pytest is broken
> Good tests fail on broken code.

? What should you use to compare `0.1 + 0.2` with `0.3` in a pytest test?
- [ ] `==`
- [x] `pytest.approx(0.3)`
- [ ] `is`
> Floats need a tolerance.

? Why put settings like API keys in environment variables?
- [x] To keep secrets out of the code and the git history
- [x] So settings can change between environments without code changes
- [ ] Environment variables are faster
> Configuration belongs outside the code.

? Which logging level fits "loaded 1,140 matches from matches.csv"?
- [ ] DEBUG
- [x] INFO
- [ ] ERROR
> It's a normal milestone, not a problem.
? You pushed a commit to `main` an hour ago, teammates have pulled it, and it broke production. What's the safe way to undo it?
- [x] `git revert <commit>`, which adds a new commit that undoes it
- [ ] `git reset --hard HEAD~1`, then `git push --force`
- [ ] Delete the branch and push it again
> Rewriting shared history breaks everyone who pulled it. `revert` undoes the change with a new commit.

? A `Shipment` class has `events = []` at class level, and `log()` does `self.events.append(event)`. What happens with two shipments?
- [ ] Each has its own list
- [x] They share one list, so each shipment sees the other's events
- [ ] `append` raises an error because `events` is a class attribute
> `self.events` finds the class's list and mutates it. Mutable state belongs in `__init__` or `field(default_factory=list)`.

? `PaymentGateway` is an ABC with an abstract method `charge`. A subclass forgets to implement `charge`. When do you find out?
- [x] When you try to create an instance of the subclass: it raises TypeError
- [ ] Only when `charge` is called
- [ ] Never: Python ignores the decorator
> That's the point of `abstractmethod`: incomplete classes fail loudly at construction, not halfway through a payment.

? A report loops over 1,000,000 orders and checks `if order.customer_id in vip_ids`, where `vip_ids` is a list of 50,000 ids. What's the fix?
- [x] Build `set(vip_ids)` once, before the loop
- [ ] Sort `vip_ids` first
- [ ] Use a while loop instead of for
> `in` on a list scans it: up to 50,000 comparisons per order. A set lookup costs about the same however big it is.

? In a cProfile report, `build_report` has a large `cumtime` but a tiny `tottime`. What does that tell you?
- [ ] `build_report` itself is slow and needs optimising
- [x] The time is spent in functions that `build_report` calls, so look further down
- [ ] The profiler is wrong
> `tottime` excludes callees; `cumtime` includes them. Follow the cumulative time down to where the work is really done.

? Why does the bankroll project store money as `stake_pence: int` instead of a float in pounds?
- [x] Integer pence add up exactly; floats like 0.1 + 0.2 don't
- [ ] Integers use less memory
- [ ] Floats can't be negative
> Money must add up to the penny. Convert to pounds only for display (or use `Decimal`).

? Why write `return cls(sku, quantity, pence)` rather than `return InvoiceLine(sku, quantity, pence)` in a `@classmethod` constructor?
- [x] So a subclass calling it gets an instance of the subclass
- [ ] Because `InvoiceLine` isn't defined yet inside the class
- [ ] It's faster
> `cls` is whichever class the method was called on.

? An `async def` endpoint calls `time.sleep(2)` to wait for a partner. What happens under load?
- [ ] Nothing bad: `async def` makes it concurrent
- [x] The whole event loop stops for 2 seconds on every call, so requests queue up behind each other
- [ ] Python raises a warning and switches to `asyncio.sleep`
> Blocking calls inside `async def` freeze every task. Use `await asyncio.sleep(2)`, an async client, or move the call to a thread.

? A nightly job converts 20,000 images with a pure-Python routine on an 8-core server. Which tool gives the biggest speed-up on a standard (GIL) build?
- [ ] `asyncio.gather`
- [ ] `ThreadPoolExecutor(8)`
- [x] `ProcessPoolExecutor(8)`
> CPU-bound pure Python needs separate processes, each with its own GIL. Threads and asyncio take turns on one core.

? `POST /refunds` timed out. When is it safe for your client to retry it automatically?
- [x] When the request carries an idempotency key that the API honours
- [ ] Always, because a timeout means nothing happened
- [ ] Never, for any request
> A timeout doesn't say whether the server acted. An idempotency key makes a repeat return the original result instead of refunding twice.

? `orders.py` does `from emails import send_receipt`. Which patch stops a test of `orders.checkout()` sending real email?
- [ ] `patch("emails.send_receipt")`
- [x] `patch("orders.send_receipt")`
> Patch the name where the code under test looks it up.

? A test of a booking system fails only on Saturdays. What's the most likely cause, and fix?
- [x] The code reads the real clock; inject the time and test weekend dates on purpose
- [ ] The CI server is busier at weekends; re-run it
- [ ] Python's `datetime` has a weekend bug
> Hidden dependencies on the clock make tests depend on the calendar.
:::

:::exercise cp2-portfolio A Portfolio of positions
Write a dataclass `Position` with `name: str`, `units: float` and `price: float`, and a property `value` (units × price).

Then write a class `Portfolio`:

- `add(position)`: add a position. If one with the same name exists, raise `ValueError`.
- `__len__` and `__iter__` (iterate over positions in the order added)
- `total_value()`: the sum of all positions' values
- `largest(n=1)`: a list of the `n` positions with the highest value, highest first

@@starter
from dataclasses import dataclass

@dataclass
class Position:
    name: str
    units: float
    price: float

class Portfolio:
    pass

@@solution
from dataclasses import dataclass

@dataclass
class Position:
    name: str
    units: float
    price: float

    @property
    def value(self) -> float:
        return self.units * self.price

class Portfolio:
    def __init__(self):
        self._positions: dict[str, Position] = {}

    def add(self, position: Position) -> None:
        if position.name in self._positions:
            raise ValueError(f"duplicate position {position.name!r}")
        self._positions[position.name] = position

    def __len__(self) -> int:
        return len(self._positions)

    def __iter__(self):
        return iter(self._positions.values())

    def total_value(self) -> float:
        return sum(p.value for p in self)

    def largest(self, n: int = 1) -> list[Position]:
        return sorted(self, key=lambda p: p.value, reverse=True)[:n]

@@tests
import math

def build():
    p = Portfolio()
    p.add(Position("EURUSD", 1000, 1.08))
    p.add(Position("GBPUSD", 500, 1.27))
    p.add(Position("Gold", 2, 2300))
    return p

def test_value_property():
    """Position.value is units × price"""
    assert math.isclose(Position("X", 10, 2.5).value, 25)

def test_len_iter():
    """Supports len and iteration in insertion order"""
    p = build()
    assert len(p) == 3
    assert [pos.name for pos in p] == ["EURUSD", "GBPUSD", "Gold"]

def test_total():
    """total_value sums the positions"""
    assert math.isclose(build().total_value(), 1080 + 635 + 4600)

def test_largest():
    """largest returns the biggest positions first"""
    assert [p.name for p in build().largest(2)] == ["Gold", "EURUSD"]

def test_duplicate():
    """Duplicate names raise ValueError"""
    p = build()
    try:
        p.add(Position("Gold", 1, 1))
    except ValueError:
        return
    raise AssertionError("expected ValueError")
:::

:::exercise cp2-pipeline A generator pipeline
Write two generators and a function:

- `parse(lines)`: for each line like `"2024-08-17,Ashford City,2.10"` yield a tuple `(date, team, odds)` with odds as a float. Skip lines that don't split into exactly 3 parts, or whose odds aren't a valid number.
- `value_only(rows, max_odds)`: yield only rows whose odds are less than or equal to `max_odds`.
- `summary(lines, max_odds)`: run the pipeline and return `(count, average_odds)`, with the average rounded to 2 decimals, or `(0, 0.0)` if nothing is left.

@@starter
def parse(lines):
    pass

def value_only(rows, max_odds):
    pass

def summary(lines, max_odds):
    pass

@@solution
def parse(lines):
    for line in lines:
        parts = line.strip().split(",")
        if len(parts) != 3:
            continue
        try:
            odds = float(parts[2])
        except ValueError:
            continue
        yield parts[0], parts[1], odds

def value_only(rows, max_odds):
    for row in rows:
        if row[2] <= max_odds:
            yield row

def summary(lines, max_odds):
    odds = [row[2] for row in value_only(parse(lines), max_odds)]
    if not odds:
        return (0, 0.0)
    return (len(odds), round(sum(odds) / len(odds), 2))

@@tests
import inspect

LINES = ["2024-08-17,Ashford City,2.10", "bad line", "2024-08-18,Bramley Rovers,abc",
         "2024-08-18,Castleton United,3.50", "2024-08-19,Dunmore Athletic,1.90\n"]

def test_generators():
    """parse and value_only are generators"""
    assert inspect.isgeneratorfunction(parse) and inspect.isgeneratorfunction(value_only)

def test_parse():
    """parse skips bad lines"""
    assert list(parse(LINES)) == [("2024-08-17", "Ashford City", 2.1), ("2024-08-18", "Castleton United", 3.5), ("2024-08-19", "Dunmore Athletic", 1.9)]

def test_filter():
    """value_only filters by max_odds"""
    assert [r[1] for r in value_only(parse(LINES), 2.5)] == ["Ashford City", "Dunmore Athletic"]

def test_summary():
    """summary counts and averages"""
    assert summary(LINES, 2.5) == (2, 2.0)
    assert summary(LINES, 1.5) == (0, 0.0)
:::

:::exercise cp2-memo A cache decorator
Write a decorator `memoize` that caches a function's results by its positional arguments (you can assume they're hashable). The wrapper must expose:

- `cache`: the dictionary of cached results
- `clear()`: a function that empties the cache

Use `functools.wraps`. Don't use `functools.lru_cache` or `functools.cache`.

@@starter
import functools

def memoize(func):
    return func

@@solution
import functools

def memoize(func):
    cache = {}

    @functools.wraps(func)
    def wrapper(*args):
        if args not in cache:
            cache[args] = func(*args)
        return cache[args]

    wrapper.cache = cache
    wrapper.clear = cache.clear
    return wrapper

@@tests
def test_caches():
    """Calls the function once per distinct argument"""
    calls = []
    @memoize
    def square(x):
        calls.append(x)
        return x * x
    assert square(4) == 16 and square(4) == 16 and square(5) == 25
    assert calls == [4, 5]
    assert square.cache == {(4,): 16, (5,): 25}

def test_clear():
    """clear empties the cache"""
    calls = []
    @memoize
    def f(x):
        calls.append(x)
        return x
    f(1)
    f.clear()
    f(1)
    assert calls == [1, 1]

def test_recursive_speed():
    """Makes recursive Fibonacci fast"""
    calls = 0
    @memoize
    def fib(n):
        nonlocal calls
        calls += 1
        if calls > 10_000:
            raise AssertionError("far too many calls: results aren't being cached")
        return n if n < 2 else fib(n - 1) + fib(n - 2)
    assert fib(90) == 2880067194370816120
    assert calls == 91

def test_name_and_no_lru():
    """Keeps the name and doesn't use lru_cache"""
    @memoize
    def named():
        return 1
    assert named.__name__ == "named"
    assert "lru_cache" not in source and "functools.cache" not in source
:::

:::exercise cp2-invoice-line Invoice lines in whole pence
Write a frozen dataclass `InvoiceLine` with `sku: str`, `quantity: int` and `unit_pence: int`, plus:

- a property `total_pence`: `quantity * unit_pence`,
- a **class method** `from_csv(line)`: build a line from text like `"KT-100,3,24.99"` (SKU, quantity, unit price in pounds). Convert the price to whole pence **exactly**, without going through a float: `"24.99"` is 2499, `"0.29"` is 29, `"10"` is 1000, `"3.5"` is 350. Raise `ValueError` if the line doesn't have three parts, the quantity isn't a positive whole number, or the price has more than two decimal places. It must return an instance of whichever class it was called on (`cls`), so subclasses work.

Also write `invoice_total(lines)` returning the sum of the lines' `total_pence`.

@@starter
from dataclasses import dataclass

@dataclass(frozen=True)
class InvoiceLine:
    sku: str
    quantity: int
    unit_pence: int

def invoice_total(lines):
    pass

@@solution
from dataclasses import dataclass

@dataclass(frozen=True)
class InvoiceLine:
    sku: str
    quantity: int
    unit_pence: int

    @property
    def total_pence(self) -> int:
        return self.quantity * self.unit_pence

    @classmethod
    def from_csv(cls, line: str) -> "InvoiceLine":
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 3:
            raise ValueError(f"expected sku,quantity,price: {line!r}")
        sku, quantity_text, price_text = parts
        if not quantity_text.isdigit() or int(quantity_text) == 0:
            raise ValueError(f"quantity must be a positive whole number: {line!r}")
        pounds, _, pence = price_text.partition(".")
        if not pounds.isdigit() or len(pence) > 2 or (pence and not pence.isdigit()):
            raise ValueError(f"bad price: {line!r}")
        return cls(sku, int(quantity_text), int(pounds) * 100 + int(pence.ljust(2, "0")))

def invoice_total(lines) -> int:
    return sum(line.total_pence for line in lines)

@@tests
def raises_value_error(text):
    try:
        InvoiceLine.from_csv(text)
    except ValueError:
        return True
    return False

def test_from_csv():
    """Parses a line into whole pence"""
    line = InvoiceLine.from_csv("KT-100,3,24.99")
    assert line == InvoiceLine("KT-100", 3, 2499), f"got {line!r}"
    assert line.total_pence == 7497

def test_exact_pence():
    """Prices convert exactly, with no float rounding errors"""
    cases = {"0.29": 29, "1.13": 113, "10": 1000, "3.5": 350, "1034.00": 103400, "0.07": 7}
    for text, pence in cases.items():
        got = InvoiceLine.from_csv(f"X,1,{text}").unit_pence
        assert got == pence and isinstance(got, int), f"{text!r} gave {got!r}, expected {pence}"

def test_bad_lines():
    """Malformed lines raise ValueError"""
    for bad in ["KT-100,3", "KT-100,0,1.00", "KT-100,-2,1.00", "KT-100,two,1.00", "KT-100,1,1.999", "KT-100,1,£5", "KT-100,1,abc"]:
        assert raises_value_error(bad), f"{bad!r} should raise ValueError"

def test_subclass():
    """from_csv returns the class it was called on"""
    class ServiceLine(InvoiceLine):
        pass
    got = ServiceLine.from_csv("CLEAN-HR,4,18.50")
    assert type(got) is ServiceLine, f"got a {type(got).__name__}: use cls(...), not InvoiceLine(...)"
    assert got.total_pence == 7400

def test_total():
    """invoice_total adds the lines"""
    lines = [InvoiceLine.from_csv("A,2,0.10"), InvoiceLine.from_csv("B,1,0.20"), InvoiceLine.from_csv("C,3,24.99")]
    assert invoice_total(lines) == 7537
    assert invoice_total([]) == 0

@@hint
Split the price with `price_text.partition(".")` into pounds and pence text. Pad the pence on the right to two digits (`"5"` becomes `"50"`) with `.ljust(2, "0")`.

@@hint
`@classmethod def from_csv(cls, line):` and finish with `return cls(sku, quantity, pence)`.
:::

:::exercise cp2-dedupe-fast Remove duplicate orders in linear time
A payments export sometimes contains the same order id more than once. `first_orders(order_ids)` must return the ids with duplicates removed, **keeping the first occurrence of each, in order**. The starter works, but checks `in` on a list inside the loop, which is O(n²). Rewrite it in linear time.

The tests pass in ids that count every comparison and hash: with 3,000 ids, you may use at most 20,000 operations.

@@starter
def first_orders(order_ids):
    result = []
    for order_id in order_ids:
        if order_id not in result:
            result.append(order_id)
    return result

@@solution
def first_orders(order_ids):
    seen = set()
    result = []
    for order_id in order_ids:
        if order_id not in seen:
            seen.add(order_id)
            result.append(order_id)
    return result

@@tests
class Counted:
    ops = 0
    def __init__(self, value):
        self.value = value
    def __eq__(self, other):
        Counted.ops += 1
        return isinstance(other, Counted) and self.value == other.value
    def __lt__(self, other):
        Counted.ops += 1
        return self.value < other.value
    def __hash__(self):
        Counted.ops += 1
        return hash(self.value)
    def __repr__(self):
        return f"Counted({self.value!r})"

def test_keeps_first_occurrence_in_order():
    """Duplicates go; the first of each stays, in order"""
    assert first_orders(["B7", "A1", "B7", "C3", "A1", "D9"]) == ["B7", "A1", "C3", "D9"]
    assert first_orders([]) == []

def test_operation_count():
    """3,000 ids (half duplicates): at most 20,000 comparisons and hashes"""
    ids = [Counted(f"ORD-{i % 1500}") for i in range(3000)]
    Counted.ops = 0
    got = first_orders(ids)
    assert [c.value for c in got] == [f"ORD-{i}" for i in range(1500)]
    assert Counted.ops <= 20_000, f"{Counted.ops:,} operations: use a set to remember what you've seen"

@@hint
Keep a `set` of ids you've already seen alongside the result list. Membership in a set doesn't get slower as it grows.
:::

:::exercise cp2-async-quotes The cheapest courier quote
A shop asks several couriers for a delivery quote and takes the cheapest. Write `cheapest_quote(client, couriers, limit, timeout)`:

- for each courier, `GET /quote/<courier>` with the `httpx.AsyncClient` given (its `base_url` is set); the JSON reply is `{"price_pence": 499}`,
- at most `limit` requests in flight at once, each with a deadline of `timeout` seconds (started inside the limit),
- ignore couriers that time out, return an error status or fail with an `httpx.TransportError`,
- return `(courier, price_pence)` for the cheapest; on a tie, the courier that comes first in `couriers`; `None` if no courier answered.

@@starter
import asyncio
import httpx

async def cheapest_quote(client, couriers, limit, timeout):
    quotes = []
    for courier in couriers:
        response = await client.get(f"/quote/{courier}")
        quotes.append((response.json()["price_pence"], courier))
    price, courier = min(quotes)
    return courier, price

@@solution
import asyncio
import httpx

async def cheapest_quote(client, couriers, limit, timeout):
    sem = asyncio.Semaphore(limit)

    async def ask(courier):
        async with sem:
            try:
                async with asyncio.timeout(timeout):
                    response = await client.get(f"/quote/{courier}")
                response.raise_for_status()
                return response.json()["price_pence"]
            except (TimeoutError, httpx.HTTPStatusError, httpx.TransportError):
                return None

    prices = await asyncio.gather(*(ask(c) for c in couriers))
    answered = [(price, index, courier) for index, (courier, price) in enumerate(zip(couriers, prices)) if price is not None]
    if not answered:
        return None
    price, _, courier = min(answered)
    return courier, price

@@tests
import asyncio
import httpx

PRICES = {"swiftpost": 650, "parcelnet": 499, "budgetbox": 499, "slowfreight": 99, "brokenco": 1, "goneco": 2, "dropco": 3}

class FakeCouriers:
    def __init__(self):
        self.now = 0
        self.peak = 0

    async def handler(self, request):
        courier = request.url.path.rsplit("/", 1)[-1]
        if courier == "dropco":
            raise httpx.ConnectError("refused", request=request)
        self.now += 1
        self.peak = max(self.peak, self.now)
        try:
            await asyncio.sleep(0.3 if courier == "slowfreight" else 0.005)
        finally:
            self.now -= 1
        if courier == "brokenco":
            return httpx.Response(500, json={"error": "oops"})
        if courier == "goneco":
            return httpx.Response(404, json={"error": "unknown courier"})
        return httpx.Response(200, json={"price_pence": PRICES[courier]})

def client_for(fake):
    return httpx.AsyncClient(base_url="https://quotes.example", transport=httpx.MockTransport(fake.handler))

async def test_cheapest_with_failures():
    """Slow, broken and unreachable couriers are ignored; ties go to the first listed"""
    fake = FakeCouriers()
    async with client_for(fake) as client:
        try:
            got = await cheapest_quote(client, list(PRICES), 7, 0.05)
        except* Exception as group:
            raise AssertionError(f"one courier's failure crashed the whole call: {group.exceptions[0]!r}")
    assert got == ("parcelnet", 499), f"got {got}"

async def test_limit():
    """12 couriers with limit 3: exactly 3 requests in flight at once"""
    fake = FakeCouriers()
    couriers = ["swiftpost", "parcelnet", "budgetbox"] * 4
    async with client_for(fake) as client:
        await cheapest_quote(client, couriers, 3, 1.0)
    assert fake.peak == 3, f"peak in flight was {fake.peak}, expected 3"

async def test_nobody_answers():
    """No answers gives None"""
    fake = FakeCouriers()
    async with client_for(fake) as client:
        assert await cheapest_quote(client, ["brokenco", "dropco"], 2, 0.05) is None

@@hint
A semaphore and a small `async def ask(courier)` that returns the price or `None`, run with `asyncio.gather`. Put the timeout inside the semaphore.

@@hint
Pair each answer with its position, `(price, index, courier)`, so `min` picks the cheapest and, on a tie, the earliest.
:::

## Phase 2 complete

You can now work on a shared codebase with git, design classes that use Python's object model well, choose data structures and algorithms that scale, find what's slow with a profiler, do many things at once with asyncio, threads and processes, call other people's APIs reliably, and test all of it, including the parts that touch the outside world. That's the toolkit of a professional Python developer.

Phase 3 puts it to work on data. It starts with [NumPy arrays](/learn/data-analysis/numpy-arrays), then pandas, SQL for analysis, data too big for memory, and charts.
