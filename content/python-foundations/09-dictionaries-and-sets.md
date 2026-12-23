---
title: Dictionaries and sets
summary: Look things up by name with dictionaries, count and group data, and find unique values with sets.
minutes: 50
kind: lesson
---

Lists find items by **position**. Often you want to find things by **name** instead: the stock level of a product, the price for a postcode zone, the settings for a given model. That's what dictionaries are for.

## Dictionaries

A **dictionary** (`dict`) maps **keys** to **values**:

```python
stock = {"espresso beans": 78, "green tea": 71, "flapjack": 65}

print(stock["green tea"])         # look up by key
stock["oat milk"] = 60            # add a new key
stock["espresso beans"] -= 3      # update an existing value
print(stock)
print(len(stock))
print("croissant" in stock)       # `in` checks the keys
```

- Keys must be unique and **hashable**. Python finds a key by computing a number from it, its *hash*, and going straight to that spot, which is why lookups are fast. That only works if the key can never change after it's stored, so strings, numbers, tuples of those, and `frozenset`s can be keys; lists, dicts and sets can't. Try `hash("tea")` and `hash([1, 2])` to see the difference.
- Values can be anything, including lists and other dictionaries.
- Looking up a key is very fast, even with millions of keys.

Looking up a missing key raises a `KeyError`:

```python expect-error
stock = {"espresso beans": 78}
print(stock["croissant"])
```

Use `.get()` to supply a default instead:

```python
stock = {"espresso beans": 78}
print(stock.get("croissant"))        # None
print(stock.get("croissant", 0))     # 0
```

A tuple key is the natural way to look something up by two things at once, such as a delivery price by zone and weight band:

```python
price_pence = {("A", "small"): 399, ("A", "large"): 699, ("B", "small"): 549}
print(price_pence[("B", "small")])
print(hash(("B", "small")) == hash(("B", "small")))   # the same tuple always hashes the same
```

## Looping over a dictionary

```python
odds = {"home": 2.10, "draw": 3.40, "away": 3.60}

for outcome in odds:                   # loops over keys
    print(outcome)

for outcome, price in odds.items():    # keys and values together
    print(f"{outcome:>5}: {price:.2f}")

print(list(odds.keys()))
print(list(odds.values()))
print(sum(1 / p for p in odds.values()))   # total implied probability
```

Dictionaries remember the order in which keys were added.

## Removing items

```python
settings = {"learning_rate": 0.1, "epochs": 20, "debug": True}
del settings["debug"]
epochs = settings.pop("epochs")     # remove and return
print(epochs, settings)
```

## Counting with a dictionary

Counting how often things occur is one of the most common jobs in data analysis. Here, the status codes a web server returned:

```python
statuses = ["200", "404", "200", "500", "200", "404", "200"]

counts = {}
for s in statuses:
    counts[s] = counts.get(s, 0) + 1
print(counts)
```

`counts.get(s, 0)` means "the current count, or 0 if we haven't seen this one yet". The standard library has a ready-made tool for this, `collections.Counter`:

```python
from collections import Counter

statuses = ["200", "404", "200", "500", "200", "404", "200"]
c = Counter(statuses)
print(c)
print(c.most_common(1))
```

## Grouping

Collecting items into groups is the other classic pattern. Here, an online shop's orders grouped by customer:

```python
orders = [
    ("C-104", 25.00), ("C-221", 12.50), ("C-104", 40.00),
    ("C-221", 7.25), ("C-104", 18.00),
]

spend_by_customer = {}
for customer, amount in orders:
    if customer not in spend_by_customer:
        spend_by_customer[customer] = []
    spend_by_customer[customer].append(amount)

print(spend_by_customer)
for customer, amounts in spend_by_customer.items():
    print(f"{customer}: {len(amounts)} orders, average £{sum(amounts) / len(amounts):.2f}")
```

The "if the key is missing, start an empty list" step is so common that there are two shortcuts for it. `setdefault(key, default)` returns the value for `key`, inserting `default` first if the key is missing. `collections.defaultdict(list)` is a dictionary that creates an empty list by itself the first time you use a missing key:

```python
from collections import defaultdict

orders = [("C-104", 25.00), ("C-221", 12.50), ("C-104", 40.00)]

by_customer = {}
for customer, amount in orders:
    by_customer.setdefault(customer, []).append(amount)   # a normal dict
print(by_customer)

by_customer = defaultdict(list)
for customer, amount in orders:
    by_customer[customer].append(amount)                  # missing keys start as []
print(dict(by_customer))
print(by_customer["C-999"])          # careful: just *reading* a missing key adds it
print(sorted(by_customer))
```

Both give the same result. `defaultdict` reads more cleanly in a loop; its catch is that even *looking up* a missing key adds it, so pass it on as a normal `dict(...)` once it's built. `defaultdict(int)` works the same way for counting.

When you meet pandas, this is `groupby`. Knowing how it works by hand makes pandas much less magical.

## Nested data

Real data (especially JSON from web APIs) is often dictionaries inside lists inside dictionaries:

```python
order = {
    "id": "ORD-5531",
    "customer": {"name": "Priya Shah", "postcode": "BS1 4DJ"},
    "lines": [
        {"sku": "KT-100", "qty": 1, "price": 24.99},
        {"sku": "MUG-07", "qty": 4, "price": 6.50},
    ],
}

print(order["customer"]["postcode"])
print(order["lines"][1]["sku"])
priciest = max(order["lines"], key=lambda line: line["price"])   # more on this next lesson
print(priciest)
print(sum(line["qty"] * line["price"] for line in order["lines"]))
```

## Sets

A **set** is an unordered collection of **unique** values:

```python
buyers = ["C-104", "C-221", "C-104", "C-387", "C-221"]
unique = set(buyers)
print(unique)
print(len(unique))
print("C-104" in unique)
```

Sets support maths-style operations. Comparing who bought in two months is a one-liner each:

```python
january = {"C-104", "C-221", "C-387"}
february = {"C-221", "C-387", "C-450"}

print(january & february)   # in both: retained customers (intersection)
print(january | february)   # in either (union)
print(january - february)   # lost: bought in January but not February
print(february - january)   # new in February
```

Checking `x in some_set` is very fast, much faster than `x in some_list` for big collections.

## Which collection should I use?

| Need | Use |
| --- | --- |
| An ordered collection that changes | `list` |
| A fixed group of values | `tuple` |
| Look up values by a key | `dict` |
| Unique values, fast membership tests | `set` |

## Practice

:::exercise word-count Word frequency
Complete `word_counts(text)`. Return a dictionary mapping each word to how many times it appears. Ignore case and split on whitespace.

`word_counts("the cat and The hat")` returns `{"the": 2, "cat": 1, "and": 1, "hat": 1}`.

@@starter
def word_counts(text):
    counts = {}
    return counts

@@solution
def word_counts(text):
    counts = {}
    for word in text.lower().split():
        counts[word] = counts.get(word, 0) + 1
    return counts

@@tests
def test_example():
    """Counts words, ignoring case"""
    assert word_counts("the cat and The hat") == {"the": 2, "cat": 1, "and": 1, "hat": 1}

def test_empty():
    """Empty text gives an empty dict"""
    assert word_counts("") == {}

def test_spaces():
    """Extra spaces don't create empty words"""
    assert word_counts("  great   great  ") == {"great": 2}

@@hint
`text.lower().split()` gives you a list of lowercase words. Then use the `counts.get(word, 0) + 1` pattern.
:::

:::exercise league-table League points
Each match is a tuple `(home_team, away_team, home_goals, away_goals)`. A win is worth 3 points, a draw 1 each, and a loss 0.

Complete `league_points(matches)` to return a dictionary of points for every team that played, including teams with 0 points.

@@starter
def league_points(matches):
    points = {}
    for home, away, hg, ag in matches:
        pass
    return points

@@solution
def league_points(matches):
    points = {}
    for home, away, hg, ag in matches:
        points.setdefault(home, 0)
        points.setdefault(away, 0)
        if hg > ag:
            points[home] += 3
        elif hg < ag:
            points[away] += 3
        else:
            points[home] += 1
            points[away] += 1
    return points

@@tests
def test_small_league():
    """Calculates points for three matches"""
    matches = [
        ("Ashford", "Bramley", 2, 1),
        ("Bramley", "Castleton", 1, 1),
        ("Castleton", "Ashford", 0, 3),
    ]
    assert league_points(matches) == {"Ashford": 6, "Bramley": 1, "Castleton": 1}, f"got {league_points(matches)}"

def test_zero_points():
    """A team that lost everything still appears with 0"""
    assert league_points([("A", "B", 5, 0)]) == {"A": 3, "B": 0}

def test_empty():
    """No matches, no teams"""
    assert league_points([]) == {}

@@hint
Make sure both teams are in the dictionary before adding points: `points.setdefault(team, 0)` adds a key with 0 only if it's missing. Or use `points[home] = points.get(home, 0) + 3`.
:::

:::exercise promoted Promoted and relegated
Complete `changes(last_season, this_season)`. Both arguments are lists of team names. Return a tuple `(promoted, relegated)` of **sorted lists**:

- `promoted`: teams in this season but not last season,
- `relegated`: teams in last season but not this season.

@@starter
def changes(last_season, this_season):
    return ([], [])

@@solution
def changes(last_season, this_season):
    last, this = set(last_season), set(this_season)
    return (sorted(this - last), sorted(last - this))

@@tests
def test_example():
    """Finds promoted and relegated teams"""
    last = ["Ashford", "Bramley", "Castleton", "Dunmore"]
    this = ["Bramley", "Castleton", "Eastbrook", "Fairhaven"]
    assert changes(last, this) == (["Eastbrook", "Fairhaven"], ["Ashford", "Dunmore"])

def test_no_changes():
    """Same teams: nothing changes"""
    assert changes(["A", "B"], ["B", "A"]) == ([], [])

@@hint
Turn both lists into sets and use `-` (difference). Then `sorted()` turns each set back into a sorted list.
:::

:::quiz dicts-quiz Quick check
? What does `{"a": 1, "b": 2}.get("c", 0)` return?
- [ ] None
- [x] 0
- [ ] A KeyError
> `.get` returns the default when the key is missing.

? Which can be a dictionary key?
- [x] `"Ashford City"`
- [x] `(2024, 8)`
- [ ] `["a", "b"]`
- [x] `42`
> Keys must be hashable, which in practice means unchangeable. Lists can change, so they can't be keys.

? `counts = defaultdict(int)`, then `if counts["tea"] > 5: ...`. What's in `counts` afterwards?
- [ ] Nothing: you only read it
- [x] `{"tea": 0}`: reading a missing key added it
- [ ] A KeyError was raised
> A defaultdict creates missing keys on any lookup. Use `counts.get("tea", 0)` if you only want to read.

? What is `len(set([1, 1, 2, 3, 3, 3]))`?
- [ ] 6
- [x] 3
> A set keeps only unique values: {1, 2, 3}.

? You need to check whether each of 1,000,000 IDs has been seen before. What's the best collection to hold the IDs you've seen?
- [ ] list
- [x] set
- [ ] tuple
> Membership tests on a set are fast no matter how big it gets; on a list Python has to check every item.
:::
