---
title: Iterators, generators and itertools
summary: Process data lazily, one item at a time, so your programs handle files and streams far bigger than memory.
minutes: 50
kind: lesson
---

Real datasets can be gigabytes. Loading everything into a list at once can run out of memory. **Generators** produce values one at a time, only when asked, which is called **lazy evaluation**.

## How for loops really work

A `for` loop asks an object for an **iterator** (with `iter()`), then repeatedly asks the iterator for the next value (with `next()`) until it raises `StopIteration`:

```python
results = ["H", "D", "A"]
it = iter(results)
print(next(it))
print(next(it))
print(next(it))
try:
    next(it)
except StopIteration:
    print("finished")
```

Lists, strings, dicts, files and `range` are all **iterable**.

## Generator functions

A function containing `yield` is a **generator function**. Calling it doesn't run the body. Instead it returns a generator that runs the body step by step, pausing at each `yield`:

```python
def countdown(n):
    print("starting")
    while n > 0:
        yield n
        n -= 1
    print("done")

gen = countdown(3)
print(gen)                 # nothing has run yet
for value in gen:
    print(value)
```

Generators remember where they paused, including the values of their local variables. And they only ever hold one value at a time.

```python
def running_total(values):
    total = 0
    for v in values:
        total += v
        yield total

print(list(running_total([10, -5, 20, -15])))
```

## Infinite sequences

Because generators are lazy, they can even be infinite. You just stop asking:

```python
def fibonacci():
    a, b = 0, 1
    while True:
        yield a
        a, b = b, a + b

for i, f in enumerate(fibonacci()):
    if i >= 10:
        break
    print(f, end=" ")
```

## Generator pipelines

A web server writes one line to its access log for every request: millions a day. Chaining generators builds a processing pipeline that streams the file through, using almost no memory however big it is. The first part of this cell writes some log lines to work with (a real server would have written them); the pipeline follows:

```python
import random
from collections import Counter

rng = random.Random(8)
paths = ["/", "/products/42", "/basket", "/checkout", "/api/orders", "/login"]
with open("access.log", "w", encoding="utf-8") as f:
    for i in range(2_000):
        status = rng.choice([200] * 12 + [304, 404, 500, 503])
        f.write(f'198.51.100.{rng.randint(1, 40)} - - [12/Mar/2026:09:{i // 60 % 60:02}:{i % 60:02} +0000] '
                f'"GET {rng.choice(paths)} HTTP/1.1" {status} {rng.randint(200, 9000)}\n')

# The pipeline: find server errors (status 500 and above)
def read_lines(path):
    with open(path, encoding="utf-8") as f:
        for line in f:                         # a file is itself a lazy iterator of lines
            yield line.rstrip("\n")

def parse(lines):
    for line in lines:
        ip, rest = line.split(" ", 1)
        request = rest.split('"')[1]           # GET /basket HTTP/1.1
        status, size = rest.rsplit(" ", 2)[1:]
        yield {"ip": ip, "path": request.split()[1], "status": int(status), "bytes": int(size)}

def server_errors(records):
    for r in records:
        if r["status"] >= 500:
            yield r

pipeline = server_errors(parse(read_lines("access.log")))
print(next(pipeline))                                    # the first error
print(Counter(r["path"] for r in pipeline).most_common(3))   # the rest, counted by path
```

Nothing is read until the final loop asks for a value; then each line flows through all three stages before the next line is read. The file could be 50 GB and memory use would stay the same. This is the same idea behind streaming tools for big data.

## Delegating with yield from

Logs are usually split across files: `access.log`, `access.log.1`, and so on. A generator can hand over to another generator, or any iterable, with `yield from`, which yields everything the other one produces:

```python
def lines_from_all(paths):
    for path in paths:
        yield from read_lines(path)            # same as: for line in read_lines(path): yield line

def read_lines(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            yield line.rstrip("\n")

for name, rows in [("access.log.1", ["a1", "a2"]), ("access.log.2", ["b1"])]:
    with open(name, "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")

print(list(lines_from_all(["access.log.1", "access.log.2"])))
```

`yield from` shines with recursive data. Walking a nested structure of unknown depth (see [Recursion and data structures](/learn/professional-python/recursion-and-data-structures)) becomes a few lines:

```python
def flatten(items):
    for item in items:
        if isinstance(item, list):
            yield from flatten(item)           # delegate to a recursive generator
        else:
            yield item

print(list(flatten([1, [2, [3, 4]], [], [[5]], 6])))
```

(It also passes values and exceptions sent into the outer generator through to the inner one, which matters for coroutines; you won't need that in everyday code.)

## Generator expressions

You met these briefly in Phase 1: comprehension syntax with parentheses creates a generator:

```python
squares_list = [n * n for n in range(1_000_000)]     # builds a million-item list
squares_gen = (n * n for n in range(1_000_000))      # builds nothing yet

import sys
print(sys.getsizeof(squares_list), "bytes vs", sys.getsizeof(squares_gen), "bytes")
print(sum(squares_gen))
```

A generator can only be used **once**. After it's exhausted, it's empty:

```python
gen = (x for x in [1, 2, 3])
print(sum(gen))
print(sum(gen))   # 0: already used up
```

## itertools

The `itertools` module is a toolkit of fast iterator building blocks:

```python
import itertools

print(list(itertools.islice(itertools.count(10, 5), 4)))       # take 4 from an infinite count
print(list(itertools.accumulate([10, -5, 20, -15])))           # running totals
print(list(itertools.combinations(["A", "B", "C"], 2)))         # unordered pairs
print(list(itertools.permutations(["A", "B", "C"], 2)))         # ordered pairs: home and away fixtures!
print(list(itertools.product(["H", "D", "A"], repeat=2)))       # every result of 2 matches
print(list(itertools.chain([1, 2], [3], [4, 5])))               # join iterables

results = "WWLDDDWLLL"
for key, group in itertools.groupby(results):                  # consecutive runs
    print(key, len(list(group)), end="  ")
print()

for a, b in itertools.pairwise([1500, 1512, 1498, 1520]):      # neighbouring pairs
    print(b - a, end=" ")
```

`product(["H", "D", "A"], repeat=13)` would list all 1,594,323 ways a 13-match football pools coupon could come out, lazily.

`itertools.batched` (Python 3.12 and later) splits a stream into fixed-size chunks, which is how you insert rows into a database or call an API in batches of 500 instead of one at a time:

```python
import itertools

order_ids = (f"ORD-{n}" for n in range(1, 8))
for batch in itertools.batched(order_ids, 3):
    print(batch)                        # tuples; the last one may be shorter

try:
    list(itertools.batched(range(7), 3, strict=True))   # Python 3.13+: insist on full batches
except ValueError as e:
    print("ValueError:", e)
```

## Writing your own iterable class

If a class defines `__iter__` as a generator, its instances work in `for` loops:

```python
class Fixtures:
    def __init__(self, teams):
        self.teams = teams

    def __iter__(self):
        for home in self.teams:
            for away in self.teams:
                if home != away:
                    yield home, away

print(len(list(Fixtures(["A", "B", "C", "D"]))), "fixtures")
for match in Fixtures(["A", "B", "C"]):
    print(match)
```

## Practice

:::exercise batches Batch a stream
Write a generator `batched(items, size)` that yields lists of up to `size` items at a time. The last batch can be smaller.

`list(batched(range(7), 3))` gives `[[0, 1, 2], [3, 4, 5], [6]]`.

This is how ML training loops feed data to a model in mini-batches. In real code you'd use `itertools.batched` (which yields tuples); here you write it yourself to see how it works, so don't use it.

@@starter
def batched(items, size):
    pass

@@solution
def batched(items, size):
    batch = []
    for item in items:
        batch.append(item)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch

@@tests
import inspect

def test_example():
    """Splits 7 items into batches of 3"""
    assert list(batched(range(7), 3)) == [[0, 1, 2], [3, 4, 5], [6]]

def test_exact():
    """An exact multiple has no partial batch"""
    assert list(batched("abcd", 2)) == [["a", "b"], ["c", "d"]]

def test_empty():
    """No items, no batches"""
    assert list(batched([], 5)) == []

def test_is_generator():
    """Is a generator (uses yield)"""
    assert inspect.isgeneratorfunction(batched), "use yield to make batched a generator"

def test_lazy():
    """Works on an infinite stream without hanging"""
    import itertools
    first = next(batched(itertools.count(), 4))
    assert first == [0, 1, 2, 3]

def test_own_implementation():
    """Doesn't use itertools.batched"""
    assert "itertools.batched" not in source and "import batched" not in source

@@hint
Collect items into a list. Each time it reaches `size`, `yield` it and start a new list. After the loop, yield any leftovers.
:::

:::exercise moving-average Moving average generator
Write a generator `moving_average(values, window)` that yields the average of the last `window` values, starting once `window` values have been seen. Round each average to 2 decimals.

`list(moving_average([1, 2, 3, 4, 5], 3))` gives `[2.0, 3.0, 4.0]`.

Rolling averages like this are one of the most common features in time-series ML.

@@starter
from collections import deque

def moving_average(values, window):
    pass

@@solution
from collections import deque

def moving_average(values, window):
    recent = deque(maxlen=window)
    for v in values:
        recent.append(v)
        if len(recent) == window:
            yield round(sum(recent) / window, 2)

@@tests
import inspect

def test_example():
    """Window of 3"""
    assert list(moving_average([1, 2, 3, 4, 5], 3)) == [2.0, 3.0, 4.0]

def test_window_one():
    """A window of 1 returns the values"""
    assert list(moving_average([4, 8], 1)) == [4.0, 8.0]

def test_too_short():
    """Fewer values than the window gives nothing"""
    assert list(moving_average([1, 2], 3)) == []

def test_rounding():
    """Rounds to 2 decimals"""
    assert list(moving_average([1, 1, 2], 3)) == [1.33]

def test_generator():
    """Is a generator"""
    assert inspect.isgeneratorfunction(moving_average)

@@hint
A `deque(maxlen=window)` automatically drops the oldest item when a new one is appended.
:::

:::exercise unique-pairs All fixtures
Using `itertools`, write `fixtures(teams)` that returns a list of every `(home, away)` pairing where a team plays every other team once at home and once away, in the order `itertools.permutations` produces them.

@@starter
import itertools

def fixtures(teams):
    return []

@@solution
import itertools

def fixtures(teams):
    return list(itertools.permutations(teams, 2))

@@tests
def test_three_teams():
    """Three teams play six matches"""
    assert fixtures(["A", "B", "C"]) == [("A", "B"), ("A", "C"), ("B", "A"), ("B", "C"), ("C", "A"), ("C", "B")]

def test_league():
    """20 teams play 380 matches"""
    assert len(fixtures([f"T{i}" for i in range(20)])) == 380
:::

:::exercise log-pipeline Errors across rotated log files
A web server's access log is split across several files. Write a lazy pipeline:

- `read_all(files)`: `files` is a list of iterables of lines (in the real system, open files). Yield every line of every file in order, using `yield from`.
- `errors(lines)`: for each line of the form `'<ip> "<method> <path>" <status> <bytes>'`, yield a tuple `(path, status)` when the status is 500 or above. Skip lines that don't end in two whole numbers.
- `first_errors(files, n)`: return a list of the first `n` error tuples, reading **no more lines than needed**.

@@starter
def read_all(files):
    lines = []
    for f in files:
        lines.extend(f)
    return lines

def errors(lines):
    return []

def first_errors(files, n):
    return []

@@solution
import itertools

def read_all(files):
    for f in files:
        yield from f

def errors(lines):
    for line in lines:
        parts = line.rsplit(" ", 2)
        if len(parts) != 3 or not (parts[1].isdigit() and parts[2].isdigit()):
            continue
        status = int(parts[1])
        if status >= 500:
            path = parts[0].split('"')[1].split()[1]
            yield path, status

def first_errors(files, n):
    return list(itertools.islice(errors(read_all(files)), n))

@@tests
import inspect, itertools

DAY1 = ['1.1.1.1 "GET /" 200 512', '1.1.1.2 "POST /checkout" 503 0', 'garbage']
DAY2 = ['1.1.1.3 "GET /basket" 500 120', '1.1.1.4 "GET /login" 404 90', '1.1.1.5 "GET /api/orders" 502 0']

def test_read_all():
    """read_all yields every line in order, lazily"""
    assert inspect.isgeneratorfunction(read_all), "make read_all a generator"
    assert list(read_all([DAY1, DAY2])) == DAY1 + DAY2
    assert list(read_all([])) == []
    assert "yield from" in source, "use yield from"

def test_errors():
    """errors yields (path, status) for 5xx lines only"""
    assert list(errors(DAY1 + DAY2)) == [("/checkout", 503), ("/basket", 500), ("/api/orders", 502)]

def test_first_errors():
    """first_errors returns the first n errors"""
    assert first_errors([DAY1, DAY2], 2) == [("/checkout", 503), ("/basket", 500)]
    assert first_errors([DAY1], 10) == [("/checkout", 503)]

def test_reads_only_what_it_needs():
    """Stops reading as soon as it has n errors, even from an endless log"""
    read = []
    def endless():
        for i in itertools.count():
            status = 500 if i % 10 == 9 else 200
            line = f'10.0.0.1 "GET /p/{i}" {status} 100'
            read.append(line)
            yield line
    result = first_errors([DAY2[:1], endless()], 3)
    assert result == [("/basket", 500), ("/p/9", 500), ("/p/19", 500)]
    assert len(read) == 20, f"read {len(read)} lines from the endless log; 20 were enough"

@@hint
`read_all` is two lines: `for f in files: yield from f`. `errors` loops over lines and yields a tuple for each error.

@@hint
`itertools.islice(iterable, n)` takes the first `n` items lazily; wrap it in `list(...)` for `first_errors`.
:::

:::quiz generators-quiz Quick check
? What does calling a generator function return?
- [ ] The first yielded value
- [x] A generator object; the body hasn't started running yet
- [ ] A list of all values
> The body runs a step at a time as you ask for values.

? What's the main advantage of a generator over building a list?
- [x] It produces values on demand, using very little memory
- [ ] It's always faster for small data
- [ ] It can be reused many times
> Generators can only be consumed once.

? What is `sum(x for x in range(4))`?
- [x] 6
- [ ] 10
- [ ] A generator
> 0 + 1 + 2 + 3.

? Which `itertools` function gives every ordered (home, away) pairing of teams?
- [ ] combinations
- [x] permutations
- [ ] product
> `combinations` ignores order; `product` would include a team playing itself.

? A function reads a 40 GB log with `lines = f.readlines()` and then loops over `lines`. What's the problem, and the fix?
- [x] It loads the whole file into memory; loop over `f` directly (or a generator) instead
- [ ] Nothing: Python handles large files automatically
- [ ] It should use `f.read()` instead
> A file object is already a lazy iterator of lines.
:::

## What's next

You can now process data of any size one item at a time. [Recursion and data structures](/learn/professional-python/recursion-and-data-structures) adds the structures for data with shape: trees, graphs, queues and heaps.
