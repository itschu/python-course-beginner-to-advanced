---
title: Algorithms and complexity
summary: Predict how code scales by counting the work it does, learn the costs of Python's built-in operations, and use sorting, binary search, sliding windows and dynamic programming to turn hours into seconds.
minutes: 70
kind: lesson
---

A retailer's fraud check flags orders placed twice by mistake. It was written in an afternoon, tested on a day's 1,000 orders, and worked well. Then someone ran it on a year of orders, 2 million of them, and it was still running the next morning.

Nothing was wrong with the code's *logic*. The problem was how the amount of work grew with the size of the input. That's what **complexity** describes, and it's the single most useful idea for predicting whether code will survive real data. You can't fix it later by buying a faster machine: a faster machine is maybe 2 times quicker, while the right algorithm can be 100,000 times quicker.

This lesson measures complexity the honest way, by **counting operations** rather than timing them. Timings vary with the machine, the load and the phase of the moon; counts don't. [Profiling and performance](/learn/professional-python/profiling-and-performance) then covers timing real programs.

## Counting the work

Here's an instrument: a wrapper around a value that counts every time Python compares or hashes it.

```python
class Counted:
    """Wraps a value and counts every comparison and hash Python performs on it."""
    ops = 0

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        Counted.ops += 1
        return self.value == other.value

    def __lt__(self, other):
        Counted.ops += 1
        return self.value < other.value

    def __hash__(self):
        Counted.ops += 1
        return hash(self.value)


def has_duplicate_nested(orders):
    for i in range(len(orders)):
        for j in range(i + 1, len(orders)):        # compare with every later order
            if orders[i] == orders[j]:
                return True
    return False

def has_duplicate_set(orders):
    seen = set()
    for order in orders:
        if order in seen:                           # hash it, look in one bucket
            return True
        seen.add(order)
    return False

for n in [100, 1_000, 2_000]:
    orders = [Counted(f"ORD-{i}") for i in range(n)]      # no duplicates: the worst case
    Counted.ops = 0
    has_duplicate_nested(orders)
    nested = Counted.ops
    Counted.ops = 0
    has_duplicate_set(orders)
    print(f"n={n:>5}: nested loops {nested:>9,} ops, set {Counted.ops:>5,} ops")
```

The nested version compared 4,950 pairs for 100 orders and 1,999,000 for 2,000. Doubling the input from 1,000 to 2,000 **quadrupled** the work. The set version did 2 operations per order (one hash to check, one to add), so doubling the input doubled the work.

For 2 million orders, the nested loops need about 2 × 10¹² comparisons; the set needs 4 million operations. That's the difference between overnight and well under a second.

## Big-O notation

**Big-O** names how the work grows as the input size *n* grows, ignoring constant factors and smaller terms. The nested loop does n(n−1)/2 comparisons; the n² term dominates as n grows, so it's **O(n²)**, "quadratic". The set version does 2n operations, which is **O(n)**, "linear".

| Big-O | Name | Example | Work for n = 1,000 | Work for n = 1,000,000 |
| --- | --- | --- | --- | --- |
| O(1) | constant | `d[key]`, `x in a_set` | 1 | 1 |
| O(log n) | logarithmic | binary search | 10 | 20 |
| O(n) | linear | one loop over the data | 1,000 | 1,000,000 |
| O(n log n) | linearithmic | sorting | 10,000 | 20,000,000 |
| O(n²) | quadratic | all pairs | 1,000,000 | 10¹² |
| O(2ⁿ) | exponential | every subset | 10³⁰¹ | forget it |

(The work column ignores constants: it shows the shape, not exact counts. log here is base 2.)

Why ignore constants? Because for large n the shape wins. An O(n) algorithm that does 50 operations per item beats an O(n²) one that does 1 per item as soon as n passes 50. Constants matter when comparing two algorithms of the *same* shape, and for small inputs, where the simple O(n²) code is often fine. A nested loop over 20 menu items is not a problem.

Some vocabulary you'll hear:

- **Worst case** is the usual meaning of Big-O. The duplicate finder above stops early if it finds a duplicate, but if there's none it does all the work.
- **Average case** matters for things like hash tables, whose worst case is bad but practically never happens.
- **Space complexity** is how memory grows. The set version is faster but uses O(n) extra memory for `seen`; the nested version uses O(1). That trade (memory for speed) is the most common one in practice.

## What Python's operations cost

You can't reason about your code's complexity without knowing what the built-ins cost. These are the typical (average) costs in CPython, from the [TimeComplexity](https://wiki.python.org/moin/TimeComplexity) page of the Python wiki:

| Operation | Cost | Notes |
| --- | --- | --- |
| `lst[i]`, `lst[i] = x`, `len(lst)` | O(1) | |
| `lst.append(x)`, `lst.pop()` | O(1) amortised | at the end |
| `lst.insert(0, x)`, `lst.pop(0)` | O(n) | everything after shifts along |
| `x in lst`, `lst.index(x)`, `lst.count(x)` | O(n) | scans the list |
| `lst[a:b]` | O(b − a) | copies the slice |
| `sorted(lst)`, `lst.sort()` | O(n log n) | |
| `x in s`, `s.add(x)`, `d[k]`, `d[k] = v`, `k in d` | O(1) average | hashing |
| `deque.append`, `deque.popleft` | O(1) | both ends |
| `heapq.heappush`, `heappop` | O(log n) | |
| `bisect.bisect_left` | O(log n) | but `insort` is O(n): the insert shifts items |
| `"".join(parts)` | O(total length) | build strings this way, not with `+=` in a loop |

The one to burn into memory: **`x in some_list` is a loop.** Put it inside another loop and you have O(n²) without writing a nested `for`.

### Amortised cost: why append is cheap

A list stores its items in a block of memory. When the block is full, `append` allocates a bigger one and copies everything across, which is O(n). How can append be O(1)? Because the list grows the block **proportionally** (by about an eighth plus a bit each time in CPython), so copies are rare, and averaged ("amortised") over all appends the cost per append is constant:

```python
import sys

items = []
resizes = 0
last_size = sys.getsizeof(items)
for i in range(1_000):
    items.append(i)
    size = sys.getsizeof(items)
    if size != last_size:
        resizes += 1
        last_size = size
print(f"1,000 appends, {resizes} reallocations")
```

It printed 28 reallocations for 1,000 appends. Growing by a fixed amount instead (say 10 slots) would mean 100 reallocations, each copying more, and O(n²) total. The same idea makes `dict` and `set` insertion O(1) amortised.

## Sorting

Python's `sorted` and `list.sort` use **Timsort**, which does O(n log n) comparisons in the worst case and is much faster on data that's already partly sorted. Count them:

```python
import random

class Counted:
    ops = 0
    def __init__(self, value):
        self.value = value
    def __lt__(self, other):
        Counted.ops += 1
        return self.value < other.value

rng = random.Random(1)
for n in [1_000, 10_000]:
    shuffled = [Counted(rng.random()) for _ in range(n)]
    Counted.ops = 0
    sorted(shuffled)
    random_count = Counted.ops
    Counted.ops = 0
    sorted(sorted(shuffled, key=lambda c: c.value))      # already sorted input
    print(f"n={n:>6}: random {random_count:>7,} comparisons, already sorted {Counted.ops:>6,}")
```

For 1,000 random items it used 8,652 comparisons, under n log₂ n ≈ 9,966; for already-sorted input, n − 1. You'll never beat it by hand, so the questions at work are *whether* to sort and *by what key*.

Python's sort is **stable**: items that compare equal keep their original order. That makes multi-key sorting easy: sort by the secondary key first, then by the primary key.

```python
tickets = [("high", "2026-03-02"), ("low", "2026-03-01"), ("high", "2026-03-01"), ("low", "2026-02-27")]
rank = {"high": 0, "low": 1}

by_date = sorted(tickets, key=lambda t: t[1])                 # secondary key first
by_priority_then_date = sorted(by_date, key=lambda t: rank[t[0]])
print(by_priority_then_date)

print(sorted(tickets, key=lambda t: (rank[t[0]], t[1])))      # same result with a tuple key
```

## Binary search: O(log n)

If data is sorted, you don't need to scan it: look at the middle, discard the half that can't contain the answer, repeat. Each step halves the range, so a million items need about 20 steps.

```python
def binary_search(sorted_items, target):
    steps = 0
    lo, hi = 0, len(sorted_items)
    while lo < hi:
        steps += 1
        mid = (lo + hi) // 2
        if sorted_items[mid] < target:
            lo = mid + 1                # the answer is to the right
        else:
            hi = mid                    # the answer is here or to the left
    found = lo < len(sorted_items) and sorted_items[lo] == target
    return found, steps

invoice_numbers = list(range(0, 2_000_000, 2))      # a million sorted, even numbers
print(binary_search(invoice_numbers, 1_234_568))
print(binary_search(invoice_numbers, 1_234_567))    # odd: not there
```

Writing binary search correctly is famously fiddly (off-by-one errors at the ends), so in real code use `bisect`, from [Recursion and data structures](/learn/professional-python/recursion-and-data-structures). Sorting once for O(n log n) and then searching many times at O(log n) each beats scanning each time once you search more than about log n times.

## Two pointers and sliding windows

Some problems on sequences have a quadratic obvious solution and a linear clever one, because the answer for one position can be updated cheaply from the answer for the previous one.

**Sliding window.** A shop wants its best 7-day sales run of the year. The obvious way sums 7 days for each of the 359 possible windows. The window way keeps a running total: when the window slides one day, add the day entering and subtract the day leaving.

```python
import random

rng = random.Random(3)
daily_sales = [rng.randint(40, 160) for _ in range(365)]

def best_week_slow(sales, k=7):
    reads = 0
    best = None
    for start in range(len(sales) - k + 1):
        total = 0
        for day in range(start, start + k):
            total += sales[day]
            reads += 1
        best = total if best is None else max(best, total)
    return best, reads

def best_week_window(sales, k=7):
    reads = k
    total = sum(sales[:k])
    best = total
    for day in range(k, len(sales)):
        total += sales[day] - sales[day - k]     # one in, one out
        reads += 2
        best = max(best, total)
    return best, reads

print(best_week_slow(daily_sales))
print(best_week_window(daily_sales))
```

Same answer: the slow version reads a day's sales 2,513 times (n × k), the window version 723 times (about 2n). With k = 7 the gap is modest; for "best 90-day period over ten years of daily data", the slow version does 90 reads per window and the window version still does 2.

**Two pointers.** Given transaction amounts *sorted* ascending, is there a pair that sums exactly to a refund total? Start one pointer at each end. If the pair sums too low, move the left pointer right (bigger); too high, move the right pointer left (smaller). Each step discards one candidate for good, so it's O(n) instead of checking all O(n²) pairs:

```python
def pair_with_sum(sorted_amounts, target):
    left, right = 0, len(sorted_amounts) - 1
    while left < right:
        s = sorted_amounts[left] + sorted_amounts[right]
        if s == target:
            return sorted_amounts[left], sorted_amounts[right]
        if s < target:
            left += 1
        else:
            right -= 1
    return None

amounts = [120, 450, 899, 1_250, 1_999, 2_400, 3_150]   # pence
print(pair_with_sum(amounts, 3_249))
print(pair_with_sum(amounts, 1_000))
```

(If the amounts aren't sorted, a set of "amounts seen so far" solves the same problem in O(n) too: for each amount, check whether `target - amount` has been seen.)

## Memoisation and dynamic programming

Some recursive functions solve the same sub-problem again and again. The classic is Fibonacci, but the pattern appears in pricing, routing and scheduling. Count the calls:

```python
import functools

calls = 0
def fib(n):
    global calls
    calls += 1
    return n if n < 2 else fib(n - 1) + fib(n - 2)

fib(25)
print("plain:", calls, "calls")

calls = 0
@functools.cache
def fib_cached(n):
    global calls
    calls += 1
    return n if n < 2 else fib_cached(n - 1) + fib_cached(n - 2)

fib_cached(25)
print("cached:", calls, "calls")
```

242,785 calls without a cache, 26 with one: **memoisation** (remembering answers) turns exponential work into linear. [Decorators and context managers](/learn/professional-python/decorators-and-context-managers) shows how `functools.cache` works and its memory risks.

**Dynamic programming** (DP) is the same idea done deliberately: define the answer to a big problem in terms of answers to smaller ones, then compute the small ones first and store them in a table. You need two things: a clear definition of "the answer for a sub-problem", and an order in which every sub-problem's ingredients are ready before it's needed.

## Worked case: scheduling delivery jobs

A van can do one delivery job at a time. Each job has a start, an end and a fee. Jobs that overlap can't both be taken; one may start at the exact minute the previous ends. Which jobs maximise the day's fees? This is called **weighted interval scheduling**.

Trying every subset of jobs is O(2ⁿ): 40 jobs means about a trillion subsets. Greedy rules ("take the highest fee first", "take the earliest finish first") are fast but wrong for some inputs. DP gets it right:

1. Sort jobs by end time.
2. Define `best[i]` = the most money possible using only the first `i` jobs.
3. For job `i`, either skip it (`best[i-1]`) or take it, earning its fee plus the best you could do with jobs that ended by its start: `fee + best[p]`, where `p` is the number of jobs ending at or before its start.
4. Find `p` with binary search over the sorted end times.

```python
import bisect

def best_day(jobs):
    """jobs: list of (start_minute, end_minute, fee). Returns (total_fee, chosen jobs)."""
    jobs = sorted(jobs, key=lambda j: j[1])
    ends = [end for _, end, _ in jobs]
    best = [0] * (len(jobs) + 1)             # best[i]: best total using the first i jobs
    for i, (start, end, fee) in enumerate(jobs, start=1):
        p = bisect.bisect_right(ends, start, 0, i - 1)   # jobs that end by this start
        best[i] = max(best[i - 1], fee + best[p])
    chosen = []                              # walk back to recover which jobs were taken
    i = len(jobs)
    while i > 0:
        start, end, fee = jobs[i - 1]
        p = bisect.bisect_right(ends, start, 0, i - 1)
        if fee + best[p] >= best[i - 1]:
            chosen.append(jobs[i - 1])
            i = p
        else:
            i -= 1
    return best[-1], chosen[::-1]

jobs = [(9*60, 11*60, 80), (10*60, 12*60, 150), (11*60, 13*60, 90),
        (12*60, 15*60, 120), (13*60, 14*60, 70), (14*60, 16*60, 60)]
total, chosen = best_day(jobs)
print("total fee:", total)
for s, e, fee in chosen:
    print(f"  {s//60:02}:{s%60:02}-{e//60:02}:{e%60:02}  £{fee}")
```

The DP takes four modest jobs for £300. Taking the highest fee first would grab the £150 job (10:00-12:00), then the £120 job, and stop at £270, because every other job overlaps one of those two. The DP is guaranteed optimal for every input, at O(n log n): one sort, and one binary search per job. The fourth exercise has you write it and checks the operation count.

## Spotting accidental O(n²)

Most slow code at work isn't a bad algorithm chosen on purpose; it's a linear operation hidden inside a loop. Patterns to recognise in review:

```python static
for order in orders:
    if order.customer_id in vip_ids_list:        # O(n) scan each time -> make it a set

for order in orders:
    customer = next(c for c in customers if c.id == order.customer_id)   # build a dict first

while queue:
    job = queue.pop(0)                           # O(n) each -> collections.deque

report = ""
for line in lines:
    report += line + "\n"                        # may copy the whole string each time -> "\n".join

for day in days:
    top = sorted(scores)[:10]                    # re-sorting unchanged data -> sort once, outside

for row in df.itertuples():
    df = pd.concat([df, new_row])                # copies the frame every iteration -> collect, concat once
```

The fix is almost always the same: **build an index (a dict or set) once, outside the loop**, or move the repeated work out of the loop.

## How it's done at work

- **Estimate before you write.** "2 million orders, compared pairwise, is 2 × 10¹² operations. At very roughly 10⁷ simple Python operations a second, that's days." Back-of-envelope sums like this are what senior engineers do in their heads.
- **Prefer the library.** `set`, `dict`, `sorted`, `bisect`, `heapq` and pandas/NumPy are implemented in C and already optimal for their job.
- **Reviewers look for** loops inside loops over data that grows (orders, users, rows), `in` on lists inside loops, and queries inside loops (the database version, called "N+1", in Phase 8).
- **Don't optimise what doesn't grow.** A quadratic loop over 12 months is fine. Clarity wins until measurement says otherwise.
- In interviews, you'll be asked the complexity of your solution; it's the same reasoning.

## Common mistakes

- **Timing once on small data** and concluding it's fast. Quadratic code is fast on 1,000 rows. Test with realistic sizes, or count.
- **`x in list` inside a loop.**
- **Forgetting the cost of building the index.** Building a set is O(n); worthwhile if you look things up many times, pointless for one lookup.
- **Binary search on unsorted data.** No error, wrong answer.
- **Greedy shortcuts on problems that need DP**, which work on your examples and fail on the customer's.
- **Ignoring memory.** A cache or index that makes code fast can also make it run out of memory.

## Practice

The tests in these exercises count operations rather than timing your code. Each test's docstring says what's counted and the limit.

:::exercise algo-duplicate-orders Find duplicate orders in linear time
Write `has_duplicate(order_ids)` that returns `True` if any order id appears more than once.

The tests pass in special ids that count every comparison (`==`, `<`) and hash Python performs on them. With 2,000 ids, a nested-loop solution needs about 2 million comparisons; yours must use fewer than 20,000 operations. Ids may be any hashable values.

@@starter
def has_duplicate(order_ids):
    for i in range(len(order_ids)):
        for j in range(i + 1, len(order_ids)):
            if order_ids[i] == order_ids[j]:
                return True
    return False

@@solution
def has_duplicate(order_ids):
    seen = set()
    for order_id in order_ids:
        if order_id in seen:
            return True
        seen.add(order_id)
    return False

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

def test_small_cases():
    """Finds duplicates, and reports none when there are none"""
    assert has_duplicate(["A1", "B2", "A1"]) is True
    assert has_duplicate(["A1", "B2", "C3"]) is False
    assert has_duplicate([]) is False
    assert has_duplicate(["only"]) is False

def test_duplicate_at_the_end():
    """A duplicate pair at the very end is found"""
    ids = [f"ORD-{i}" for i in range(5000)] + ["ORD-4999"]
    assert has_duplicate(ids) is True

def test_operation_count():
    """2,000 unique ids: fewer than 20,000 comparisons and hashes"""
    ids = [Counted(f"ORD-{i}") for i in range(2000)]
    Counted.ops = 0
    assert has_duplicate(ids) is False
    assert Counted.ops < 20_000, f"your code performed {Counted.ops:,} operations; a nested loop is about 2 million"

def test_operation_count_with_duplicate():
    """A late duplicate is still found cheaply"""
    ids = [Counted(i) for i in range(2000)] + [Counted(1999)]
    Counted.ops = 0
    assert has_duplicate(ids) is True
    assert Counted.ops < 20_000, f"{Counted.ops:,} operations"

@@hint
Remember the ids you've already seen in a `set`. Checking `x in some_set` costs about the same however big the set is.
:::

:::exercise algo-attach-customers Fix a quadratic join
An order report attaches each order's customer name. The starter scans the whole customer list for every order, which is O(orders × customers). Rewrite `attach_names(orders, customers)` so it reads each customer record **once** and then looks names up in a dict.

- `orders` is a list of dicts with `"id"` and `"customer_id"`.
- `customers` is a sequence of dicts with `"id"` and `"name"`.
- Return a list of `(order_id, customer_name)` tuples in order. If an order's customer doesn't exist, use `"UNKNOWN"`.

The tests pass `customers` as a sequence that counts how many records are read. With 2,000 orders and 2,000 customers, you may read at most 2 × the number of customers.

@@starter
def attach_names(orders, customers):
    result = []
    for order in orders:
        name = "UNKNOWN"
        for customer in customers:
            if customer["id"] == order["customer_id"]:
                name = customer["name"]
                break
        result.append((order["id"], name))
    return result

@@solution
def attach_names(orders, customers):
    names = {c["id"]: c["name"] for c in customers}
    return [(o["id"], names.get(o["customer_id"], "UNKNOWN")) for o in orders]

@@tests
class CountingRecords:
    """A read-only sequence that counts how many records are read from it."""
    def __init__(self, records):
        self._records = list(records)
        self.reads = 0
    def __len__(self):
        return len(self._records)
    def __getitem__(self, i):
        if isinstance(i, slice):
            items = self._records[i]
            self.reads += len(items)
            return items
        self.reads += 1
        return self._records[i]
    def __iter__(self):
        for r in self._records:
            self.reads += 1
            yield r

def test_small():
    """Attaches names, with UNKNOWN for a missing customer"""
    orders = [{"id": "o1", "customer_id": 2}, {"id": "o2", "customer_id": 1}, {"id": "o3", "customer_id": 9}]
    customers = [{"id": 1, "name": "Ana"}, {"id": 2, "name": "Ben"}]
    assert attach_names(orders, customers) == [("o1", "Ben"), ("o2", "Ana"), ("o3", "UNKNOWN")]

def test_empty():
    """No orders gives an empty list"""
    assert attach_names([], [{"id": 1, "name": "Ana"}]) == []

def test_reads_customers_once():
    """2,000 orders and 2,000 customers: at most 4,000 customer reads"""
    customers = CountingRecords({"id": i, "name": f"Customer {i}"} for i in range(2000))
    orders = [{"id": f"o{i}", "customer_id": (i * 7919) % 2100} for i in range(2000)]
    result = attach_names(orders, customers)
    assert len(result) == 2000
    assert result[1] == ("o1", "Customer 1619")
    assert sum(name == "UNKNOWN" for _, name in result) > 0
    assert customers.reads <= 4000, f"read {customers.reads:,} customer records; build a dict once"

def test_answer_matches_slow_version():
    """Gives the same answer as the slow version"""
    customers = [{"id": i, "name": f"C{i}"} for i in range(0, 300, 3)]
    orders = [{"id": i, "customer_id": i % 320} for i in range(500)]
    expected = [(o["id"], next((c["name"] for c in customers if c["id"] == o["customer_id"]), "UNKNOWN")) for o in orders]
    assert attach_names(orders, customers) == expected

@@hint
Loop over `customers` once to build `names = {customer_id: name}`. Then each order needs one dict lookup.

@@hint
`names.get(order["customer_id"], "UNKNOWN")` handles missing customers.
:::

:::exercise algo-busiest-window The busiest stretch of a server log
A server's monitoring stores the number of requests per minute. Write `busiest_window(counts, k)` that returns `(start_index, total)` for the `k` consecutive minutes with the most requests. If several windows tie, return the **earliest**. Raise `ValueError` if `k` is less than 1 or greater than `len(counts)`.

The tests count every value read from `counts` (a slice of length 5 counts as 5 reads). For 10,000 minutes and k = 60, you may read at most 3 × 10,000 values, so recomputing each window's sum (about 600,000 reads) fails.

@@starter
def busiest_window(counts, k):
    best_start, best_total = 0, sum(counts[0:k])
    for start in range(1, len(counts) - k + 1):
        total = sum(counts[start:start + k])
        if total > best_total:
            best_start, best_total = start, total
    return best_start, best_total

@@solution
def busiest_window(counts, k):
    if k < 1 or k > len(counts):
        raise ValueError(f"k must be between 1 and {len(counts)}, got {k}")
    total = sum(counts[0:k])
    best_start, best_total = 0, total
    for end in range(k, len(counts)):
        total += counts[end] - counts[end - k]
        if total > best_total:
            best_start, best_total = end - k + 1, total
    return best_start, best_total

@@tests
class Tracked:
    """A read-only sequence that counts how many values are read."""
    def __init__(self, values):
        self._v = list(values)
        self.reads = 0
    def __len__(self):
        return len(self._v)
    def __getitem__(self, i):
        if isinstance(i, slice):
            out = self._v[i]
            self.reads += len(out)
            return out
        self.reads += 1
        return self._v[i]
    def __iter__(self):
        for x in self._v:
            self.reads += 1
            yield x

def test_small():
    """Finds the busiest window"""
    assert busiest_window([3, 1, 4, 1, 5, 9, 2, 6], 3) == (5, 17)
    assert busiest_window([5], 1) == (0, 5)

def test_earliest_tie():
    """Ties go to the earliest window"""
    assert busiest_window([2, 2, 2, 2], 2) == (0, 4)
    assert busiest_window([1, 5, 1, 5, 1], 2) == (0, 6)

def test_whole_list():
    """k equal to the length gives the whole list"""
    assert busiest_window([1, 2, 3], 3) == (0, 6)

def test_bad_k():
    """k must be between 1 and len(counts)"""
    for k in (0, -1, 4):
        try:
            busiest_window([1, 2, 3], k)
        except ValueError:
            continue
        raise AssertionError(f"k={k} should raise ValueError")

def test_read_count():
    """10,000 minutes, k = 60: at most 30,000 reads"""
    import random
    rng = random.Random(11)
    values = [rng.randint(0, 500) for _ in range(10_000)]
    values[7000:7060] = [900] * 60
    counts = Tracked(values)
    assert busiest_window(counts, 60) == (7000, 54_000)
    assert counts.reads <= 30_000, f"{counts.reads:,} reads; slide the window instead of re-summing it"

@@hint
Sum the first window once. Then, as the window slides one place to the right, add the value that enters and subtract the value that leaves.

@@hint
Only replace the best when the new total is strictly greater, so ties keep the earliest start.
:::

:::exercise algo-schedule-dp Schedule the most valuable delivery jobs
Write `best_total(jobs)` returning the maximum total fee from a set of non-overlapping delivery jobs. Each job is `(start, end, fee)`. Two jobs overlap if one starts before the other ends; a job may start exactly when another ends. Return `0` for no jobs.

Use dynamic programming over jobs sorted by end time, finding the last compatible job with binary search (`bisect`), as in the worked case. The tests pass start and end times that count comparisons: for 3,000 jobs, an O(n log n) solution uses well under 200,000 comparisons, while comparing every job with every earlier one needs about 4.5 million.

@@starter
import bisect

def best_total(jobs):
    return 0

@@solution
import bisect

def best_total(jobs):
    jobs = sorted(jobs, key=lambda j: j[1])
    ends = [end for _, end, _ in jobs]
    best = [0] * (len(jobs) + 1)
    for i, (start, end, fee) in enumerate(jobs, start=1):
        p = bisect.bisect_right(ends, start, 0, i - 1)
        best[i] = max(best[i - 1], fee + best[p])
    return best[-1]

@@tests
import itertools, random

class Time:
    """A time that counts comparisons made with it."""
    ops = 0
    def __init__(self, minute):
        self.minute = minute
    def _m(self, other):
        Time.ops += 1
        return other.minute if isinstance(other, Time) else other
    def __lt__(self, other): return self.minute < self._m(other)
    def __le__(self, other): return self.minute <= self._m(other)
    def __gt__(self, other): return self.minute > self._m(other)
    def __ge__(self, other): return self.minute >= self._m(other)
    def __eq__(self, other): return self.minute == self._m(other)
    def __hash__(self): return hash(self.minute)

def brute_force(jobs):
    best = 0
    for r in range(len(jobs) + 1):
        for combo in itertools.combinations(jobs, r):
            ordered = sorted(combo, key=lambda j: j[0])
            if all(a[1] <= b[0] for a, b in zip(ordered, ordered[1:])):
                best = max(best, sum(j[2] for j in combo))
    return best

def test_example():
    """The worked example's jobs"""
    jobs = [(540, 660, 80), (600, 720, 150), (660, 780, 90), (720, 900, 120), (780, 840, 70), (840, 960, 60)]
    assert best_total(jobs) == brute_force(jobs)

def test_greedy_fails_here():
    """Taking the highest fee first isn't optimal: two smaller jobs beat one big one"""
    assert best_total([(0, 10, 100), (0, 5, 60), (5, 10, 60)]) == 120

def test_touching_jobs():
    """A job may start exactly when another ends"""
    assert best_total([(0, 5, 10), (5, 10, 10), (10, 15, 10)]) == 30

def test_empty_and_single():
    """No jobs gives 0; one job gives its fee"""
    assert best_total([]) == 0
    assert best_total([(3, 4, 25)]) == 25

def test_random_against_brute_force():
    """Matches a brute-force answer on 200 small random cases"""
    rng = random.Random(5)
    for _ in range(200):
        jobs = []
        for _ in range(rng.randint(1, 8)):
            s = rng.randint(0, 20)
            jobs.append((s, s + rng.randint(1, 6), rng.randint(1, 50)))
        assert best_total(jobs) == brute_force(jobs), jobs

def test_comparison_count():
    """3,000 jobs: fewer than 200,000 time comparisons"""
    rng = random.Random(9)
    jobs = []
    for _ in range(3000):
        s = rng.randint(0, 50_000)
        jobs.append((Time(s), Time(s + rng.randint(5, 300)), rng.randint(10, 200)))
    plain = [(s.minute, e.minute, f) for s, e, f in jobs]
    expected = best_total(plain)
    Time.ops = 0
    assert best_total(jobs) == expected
    assert Time.ops < 200_000, f"{Time.ops:,} comparisons; use bisect to find the last compatible job"

@@hint
Sort by end time and collect the end times in a list. `best[i]` is the best total using the first `i` jobs; `best[0] = 0`.

@@hint
For job `i` (1-based) with start `s`, `p = bisect.bisect_right(ends, s, 0, i - 1)` counts the earlier jobs that end by `s`. Then `best[i] = max(best[i - 1], fee + best[p])`.
:::

:::quiz algo-quiz Quick check
? A function checks each of n new sign-ups against a list of n banned emails with `if email in banned:`. What's its complexity, and the fix?
- [ ] O(n); it's already fine
- [x] O(n²); convert `banned` to a set once, before the loop
- [ ] O(log n); sort the list
> `in` on a list scans it, so the loop does n scans of n items. A set lookup is O(1) on average.

? Algorithm A takes 100n steps; algorithm B takes n² steps. Which is better?
- [ ] A, always
- [ ] B, always
- [x] B for n under 100, A for anything larger
> Big-O describes growth. For small inputs, constants decide; the crossover here is n = 100.

? You test a report on 1,000 rows: 0.2 seconds. Production has 100,000 rows. The code has a loop inside a loop over the rows. Roughly how long will it take?
- [ ] About 20 seconds
- [x] About 2,000 seconds: 100 times more rows means 10,000 times more work
- [ ] About 0.2 seconds
> Quadratic work scales with the square of the size change.

? When is sorting a list first worth it, if all you need is to look up values?
- [ ] Always
- [x] When you'll do many lookups: one O(n log n) sort, then each lookup is O(log n) with binary search
- [ ] Never: sorting is slower than scanning
> For one lookup, a scan (O(n)) is cheaper than a sort. For many, sort once (or build a set or dict).

? A colleague's greedy scheduler (always take the highest-paying job next) passes every test. What should you ask for?
- [ ] Nothing: tests pass
- [x] A test where two smaller compatible jobs together beat one overlapping big job, or a comparison against brute force on small random cases
- [ ] A faster machine
> Greedy rules are wrong for weighted interval scheduling. Random cases checked against brute force catch such errors.
:::

## What's next

Counting tells you the shape of the cost. [Profiling and performance](/learn/professional-python/profiling-and-performance) finds where a real program actually spends its time, and how to make it faster without guessing.
