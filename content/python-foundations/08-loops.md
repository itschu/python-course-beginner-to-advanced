---
title: Loops
summary: Repeat work with for and while loops, and learn the patterns behind almost every data task.
minutes: 55
kind: lesson
---

Computers are good at doing the same thing many times without getting bored. Loops are how you tell them to.

## for loops

A `for` loop runs its block once for each item in a sequence:

```python
depots = ["Leeds", "Bristol", "Glasgow"]
for depot in depots:
    print(f"Stock count loaded for {depot}")
print("Done")
```

Each time round, the loop variable (`depot`) refers to the next item. The indented block is the **loop body**. The unindented line runs once, after the loop finishes.

You can loop over any sequence, including strings:

```python
for letter in "odds":
    print(letter)
```

## range()

`range` produces a sequence of numbers, which is perfect for "do this n times":

```python
for i in range(5):           # 0, 1, 2, 3, 4
    print(i, end=" ")
print()
for i in range(1, 6):        # 1 to 5
    print(i, end=" ")
print()
for i in range(0, 20, 5):    # step of 5
    print(i, end=" ")
```

Like slicing, `range(start, stop)` stops *before* `stop`.

## The accumulator pattern

The most important loop pattern: start with an empty result, then update it on every pass.

```python
orders_per_day = [12, 0, 31, 7, 9, 44, 3]

total = 0
for n in orders_per_day:
    total += n
print("Orders this week:", total)

busy_days = 0
for n in orders_per_day:
    if n >= 30:
        busy_days += 1
print("Days with 30+ orders:", busy_days)

boxes_needed = []
for n in orders_per_day:
    boxes_needed.append(n * 2)      # two boxes per order
print(boxes_needed)
```

Summing, counting, filtering and transforming are behind a huge share of all data processing. Later, pandas will do them for you on whole columns at once, but it's important to understand what happens underneath.

## Finding the best item

```python
quotes = {"Northern Freight": 410.00, "Swift Haulage": 385.50, "Coastline Logistics": 392.25}

cheapest_name = None
cheapest_price = None
for name in ["Northern Freight", "Swift Haulage", "Coastline Logistics"]:
    price = quotes[name]
    if cheapest_price is None or price < cheapest_price:
        cheapest_price = price
        cheapest_name = name
print(f"Cheapest quote: £{cheapest_price:.2f} from {cheapest_name}")
```

Starting with `None` (rather than a made-up number like 999999) means the first item always wins the first comparison, whatever the prices are. (That used a *dictionary*, `quotes[name]`. Dictionaries are the next lesson.)

## enumerate and zip

`enumerate` gives you the position and the item together:

```python
waiting = ["A. Mensah", "B. Kowalski", "C. Nguyen"]
for position, patient in enumerate(waiting, start=1):
    print(position, patient)
```

`zip` walks through several lists side by side:

```python
home = ["Ashford City", "Dunmore Athletic"]
away = ["Bramley Rovers", "Eastbrook Town"]
scores = [(2, 1), (0, 0)]

for h, a, (hg, ag) in zip(home, away, scores):
    print(f"{h} {hg}-{ag} {a}")
```

## while loops

A `while` loop repeats as long as a condition is true. Use it when you don't know in advance how many repetitions you need:

```python
battery = 100
hours = 0
while battery > 50:
    battery -= 7       # the sensor uses 7% of its battery an hour
    hours += 1
print(f"Battery fell to {battery}% after {hours} hours")
```

If the condition never becomes false, the loop runs forever. In this course's runner, the **Stop** button (or a 60-second timeout) rescues you.

### Loops that wait for good input: while True

Sometimes the condition to stop is easiest to check in the middle of the loop. Then write `while True:` and leave with `break` when you're done. The classic case is asking for input until it's valid. `input()` doesn't work in this browser runner, so here a list of replies stands in for what a person types:

```python
replies = iter(["", "twelve", "-3", "0", "12"])    # stands in for a person typing

while True:
    text = next(replies)       # on your computer: text = input("How many boxes? ")
    if not text.isdigit():
        print(f"{text!r} isn't a whole number, try again")
        continue
    boxes = int(text)
    if boxes == 0:
        print("At least one box, please")
        continue
    break                      # valid: leave the loop
print("Ordering", boxes, "boxes")
```

`iter()` turns the list into something you can take items from one at a time with `next()`. The loop's shape is what matters: check, `continue` to ask again, `break` once the input is good. Every `while True` needs a reachable `break` (or a `return` inside a function).

## break and continue

- `break` leaves the loop immediately.
- `continue` skips the rest of this pass and moves to the next item.

```python
results = ["W", "W", "D", "W", "L", "W"]

streak = 0
for r in results:
    if r != "W":
        break
    streak += 1
print("Winning streak at the start:", streak)

for r in results:
    if r == "D":
        continue
    print(r, end=" ")
```

### for ... else

A `for` loop can have an `else` block, which runs only if the loop finished **without** a `break`. It reads as "no break":

```python
def find_parcel(parcels, wanted):
    for parcel in parcels:
        if parcel == wanted:
            print("found", wanted)
            break
    else:
        print(wanted, "is not on this van")

van = ["PCL-104", "PCL-221", "PCL-387"]
find_parcel(van, "PCL-221")
find_parcel(van, "PCL-999")
```

It's handy for searches, but many programmers find it surprising, so a function that `return`s from inside the loop is often clearer. For simple membership, `wanted in van` does the whole job.

## Nested loops

A loop inside a loop runs the inner loop completely for each pass of the outer one:

```python
teams = ["A", "B", "C"]
for home in teams:
    for away in teams:
        if home != away:
            print(f"{home} v {away}", end="   ")
    print()
```

With 20 teams that produces all 380 fixtures of a league season. Be careful: nested loops multiply the work. With big data, they get slow fast.

## Practice

:::exercise first-valid-quantity Keep asking until it's valid
A warehouse scanner app asks the picker how many items they took from a shelf. Complete `read_quantity(replies)`. `replies` is a list of the strings the person typed, in order (it stands in for repeated `input()` calls). Return the **first** reply that is a whole number from 1 to 99, as an `int`. Skip anything else: blank replies, words, `"0"`, `"100"` or more. If no reply is valid, return `None`.

Use a `while True` loop with `break` (or `return`), or a `for` loop.

@@starter
def read_quantity(replies):
    replies = iter(replies)
    while True:
        text = next(replies, None)   # None when there are no replies left
        return int(text)

@@solution
def read_quantity(replies):
    replies = iter(replies)
    while True:
        text = next(replies, None)
        if text is None:
            return None
        text = text.strip()
        if text.isdigit() and 1 <= int(text) <= 99:
            return int(text)

@@tests
def test_first_reply_valid():
    """A valid first reply is returned as an int"""
    assert read_quantity(["7"]) == 7

def test_skips_invalid():
    """Blank, words, 0 and 100 are skipped"""
    assert read_quantity(["", "seven", "0", "100", "-4", "12"]) == 12, f"got {read_quantity(['', 'seven', '0', '100', '-4', '12'])!r}"

def test_spaces_allowed():
    """Spaces around a number are fine"""
    assert read_quantity(["  42 "]) == 42

def test_boundaries():
    """1 and 99 are allowed"""
    assert read_quantity(["1"]) == 1 and read_quantity(["99"]) == 99

def test_nothing_valid():
    """No valid reply gives None"""
    assert read_quantity(["x", "", "0"]) is None
    assert read_quantity([]) is None

@@hint
Inside the loop: if `text is None`, there are no replies left, so return `None`. Otherwise `strip()` it, and check `text.isdigit()` before converting with `int()`.

@@hint
`"-4".isdigit()` is `False`, so negative numbers are skipped by that check too. Then check `1 <= int(text) <= 99`.
:::

:::exercise count-results Count results
Complete `count_results(results)`. It receives a list of `"H"`, `"D"` and `"A"` strings and returns a tuple `(home_wins, draws, away_wins)`.

Use a loop (don't use the `.count()` method, for practice).

@@starter
def count_results(results):
    home_wins = 0
    draws = 0
    away_wins = 0
    # loop here
    return (home_wins, draws, away_wins)

@@solution
def count_results(results):
    home_wins = 0
    draws = 0
    away_wins = 0
    for r in results:
        if r == "H":
            home_wins += 1
        elif r == "D":
            draws += 1
        elif r == "A":
            away_wins += 1
    return (home_wins, draws, away_wins)

@@tests
def test_example():
    """Counts a mix of results"""
    assert count_results(["H", "A", "H", "D", "H", "A"]) == (3, 1, 2)

def test_empty():
    """An empty list gives (0, 0, 0)"""
    assert count_results([]) == (0, 0, 0)

def test_all_draws():
    """All draws"""
    assert count_results(["D", "D"]) == (0, 2, 0)

def test_uses_loop():
    """Uses a loop rather than .count()"""
    assert "for " in source or "while " in source, "Use a for loop"
    assert ".count(" not in source, "Try it with a loop instead of .count()"

@@hint
Loop over `results` and use `if`/`elif` to decide which counter to increase with `+= 1`.
:::

:::exercise running-total Running bankroll
Complete `bankroll_history(start, profits)`. It returns a list showing the bankroll after each bet, starting with the starting amount.

For example `bankroll_history(100, [10, -5, -20])` returns `[100, 110, 105, 85]`.

@@starter
def bankroll_history(start, profits):
    history = []
    return history

@@solution
def bankroll_history(start, profits):
    history = [start]
    current = start
    for p in profits:
        current += p
        history.append(current)
    return history

@@tests
def test_example():
    """Tracks the bankroll after each bet"""
    assert bankroll_history(100, [10, -5, -20]) == [100, 110, 105, 85], f"got {bankroll_history(100, [10, -5, -20])}"

def test_no_bets():
    """No bets: just the starting amount"""
    assert bankroll_history(50, []) == [50]

def test_length():
    """One entry per bet, plus the start"""
    assert len(bankroll_history(0, [1] * 10)) == 11

@@hint
Start the list with the starting amount. Keep a `current` variable, add each profit, and append it.
:::

:::exercise longest-streak Longest winning streak
Complete `longest_streak(results)`. Given a list like `["W", "W", "L", "W", "W", "W", "D"]`, return the length of the longest run of consecutive `"W"`s (here, 3).

@@starter
def longest_streak(results):
    return 0

@@solution
def longest_streak(results):
    best = 0
    current = 0
    for r in results:
        if r == "W":
            current += 1
            best = max(best, current)
        else:
            current = 0
    return best

@@tests
def test_example():
    """Finds the run of 3"""
    assert longest_streak(["W", "W", "L", "W", "W", "W", "D"]) == 3

def test_streak_at_end():
    """A streak at the very end counts"""
    assert longest_streak(["L", "W", "W", "W", "W"]) == 4

def test_no_wins():
    """No wins gives 0"""
    assert longest_streak(["L", "D", "L"]) == 0
    assert longest_streak([]) == 0

def test_all_wins():
    """All wins"""
    assert longest_streak(["W"] * 6) == 6

@@hint
Keep two counters: `current` (the streak you're in now) and `best` (the longest seen so far). Reset `current` to 0 when the streak breaks.
:::

:::exercise until-broke Simulate until broke
A gambler starts with `bankroll` pounds and bets `stake` pounds each time. The results of their bets are given as a list of `True` (won) and `False` (lost) values. A win adds `stake * (odds - 1)`; a loss subtracts `stake`.

Complete `bets_until_broke(bankroll, stake, odds, results)`. Return how many bets were placed before the bankroll became **too small to place another bet** (less than `stake`). If they never run out, return the total number of results.

Use a `while` loop or a `for` loop with `break`.

@@starter
def bets_until_broke(bankroll, stake, odds, results):
    count = 0
    return count

@@solution
def bets_until_broke(bankroll, stake, odds, results):
    count = 0
    for won in results:
        if bankroll < stake:
            break
        if won:
            bankroll += stake * (odds - 1)
        else:
            bankroll -= stake
        count += 1
    return count

@@tests
def test_goes_broke():
    """Loses everything after 3 losing bets"""
    assert bets_until_broke(30, 10, 2.0, [False, False, False, False, True]) == 3

def test_wins_extend_play():
    """A win in the middle keeps them going"""
    assert bets_until_broke(20, 10, 2.0, [False, True, False, False, False]) == 4

def test_never_broke():
    """Never runs out: every result is used"""
    assert bets_until_broke(100, 10, 2.0, [True, False, True]) == 3

def test_cannot_start():
    """Can't afford a single bet"""
    assert bets_until_broke(5, 10, 2.0, [True, True]) == 0

@@hint
At the start of each pass, check whether the bankroll is below the stake and `break` if so. Otherwise settle the bet and add one to the count.
:::

:::quiz loops-quiz Quick check
? How many times does `for i in range(2, 10, 3):` run its body?
- [ ] 8
- [x] 3
- [ ] 2
> It produces 2, 5 and 8.

? What does `break` do?
- [ ] Skips to the next item
- [x] Exits the loop immediately
- [ ] Stops the whole program
> `continue` skips to the next item; `break` leaves the loop.

? What does this print?
```python
total = 0
for n in [1, 2, 3]:
    total = n
print(total)
```
- [ ] 6
- [x] 3
- [ ] 0
> `total = n` replaces the value each time. To add, you'd need `total += n`.

? When does the `else` block of a `for` loop run?
- [ ] When the loop body raises an error
- [x] When the loop finishes without hitting `break`
- [ ] When the list is empty, and only then
> It runs whenever there was no `break`, including for an empty list.

? What do you get from `list(enumerate(["a", "b"]))`?
- [x] `[(0, "a"), (1, "b")]`
- [ ] `[("a", 0), ("b", 1)]`
- [ ] `["a", "b"]`
> `enumerate` pairs each item with its index, starting at 0 by default.
:::
