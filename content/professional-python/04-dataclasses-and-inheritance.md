---
title: Dataclasses, inheritance and special methods
summary: Write less boilerplate with dataclasses, share behaviour with inheritance, and make your objects work with Python's operators.
minutes: 55
kind: lesson
---

## Dataclasses: classes for holding data

Many classes mostly *hold data*. Writing `__init__`, `__repr__` and `__eq__` by hand for them is tedious. The `dataclass` decorator writes them for you from type-annotated fields:

```python
from dataclasses import dataclass

@dataclass
class Match:
    home: str
    away: str
    home_goals: int
    away_goals: int

    def result(self) -> str:
        if self.home_goals > self.away_goals:
            return "H"
        if self.home_goals < self.away_goals:
            return "A"
        return "D"


m = Match("Ashford City", "Bramley Rovers", 2, 1)
print(m)                                              # a free, readable __repr__
print(m.result())
print(m == Match("Ashford City", "Bramley Rovers", 2, 1))   # a free __eq__ compares fields
```

The `name: type` lines are **type hints**. The dataclass uses them to know which fields exist. (Python doesn't enforce the types at runtime. [Type hints and clean code](/learn/professional-python/type-hints-and-clean-code) covers them properly.)

### Defaults, frozen objects and computed fields

```python
from dataclasses import dataclass, field

@dataclass(frozen=True)                 # frozen: fields can't be changed after creation
class Odds:
    home: float
    draw: float
    away: float

    @property
    def margin(self) -> float:
        return 1 / self.home + 1 / self.draw + 1 / self.away - 1


@dataclass
class BetSlip:
    owner: str
    stakes_pence: list[int] = field(default_factory=list)   # a fresh list for every slip
    currency: str = "GBP"

    def total_pence(self) -> int:
        return sum(self.stakes_pence)


o = Odds(2.1, 3.4, 3.6)
print(o, round(o.margin, 4))

a, b = BetSlip("Ada"), BetSlip("Alan")
a.stakes_pence.append(1000)
print(a, b)          # b has its own empty list
```

- `frozen=True` makes instances immutable (and usable as dictionary keys). Use it for values that shouldn't change, like a set of odds.
- `field(default_factory=list)` is the safe way to give a mutable default. Remember the shared default list trap from Phase 1?
- `@property` turns a method into something you read like an attribute: `o.margin`, not `o.margin()`. Use it for values computed from other fields.
- `@dataclass(slots=True)` adds `__slots__`, which makes each instance smaller and turns a misspelt attribute assignment into an error. It's worth it for classes with very many instances; [The Python object model](/learn/professional-python/the-python-object-model) explains the trade-offs.

Validation can go in `__post_init__`, which runs after the generated `__init__`:

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class Probability:
    value: float

    def __post_init__(self):
        if not 0 <= self.value <= 1:
            raise ValueError(f"probability must be in [0, 1], got {self.value}")

print(Probability(0.4))
try:
    Probability(1.4)
except ValueError as e:
    print(e)
```

## Money: never use floats

Before going further, one rule that matters in every business system. Floats are binary fractions, so most decimal amounts can't be stored exactly:

```python
print(0.1 + 0.2 == 0.3, 0.1 + 0.2)
print(round(2.675, 2))            # 2.675 is really 2.67499999..., so it rounds down
```

Tiny errors like these add up across thousands of transactions, and an invoice total that's off by a penny fails reconciliation. There are two standard fixes:

1. **Integer minor units.** Store £12.50 as `1250` pence. Integers are exact, fast and easy to store in a database. Many payment APIs take amounts this way.
2. **`decimal.Decimal`**, which does exact decimal arithmetic and lets you choose how to round:

```python
from decimal import Decimal, ROUND_HALF_UP

price = Decimal("19.99")                       # always create Decimals from strings
vat = price * Decimal("0.20")
print(vat, "->", vat.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
print(Decimal("0.1") * 3 == Decimal("0.3"))
print(Decimal(0.1))                            # from a float: the float's error comes too
```

Use integer pence for storing and moving amounts around, and `Decimal` when you calculate things that need rounding (tax, interest, currency conversion), rounding explicitly to whole pence at the end. The exercise below builds a `Money` type on integer pence.

## Inheritance

A class can **inherit** from another, reusing its attributes and methods and adding or changing some. A shop offers several ways to price delivery:

```python
from abc import ABC, abstractmethod

class ShippingRate(ABC):
    """Base class: every rate has a name and can quote a price in pence."""

    def __init__(self, name):
        self.name = name

    @abstractmethod
    def price(self, weight_kg):
        """Price in pence for a parcel of this weight."""

    def describe(self):
        return f"{self.name}: 2 kg costs £{self.price(2) / 100:.2f}"


class FlatRate(ShippingRate):
    def __init__(self, pence):
        super().__init__("Flat rate")
        self.pence = pence

    def price(self, weight_kg):
        return self.pence


class PerKgRate(ShippingRate):
    def __init__(self, base_pence, per_kg_pence):
        super().__init__("Per kg")
        self.base_pence = base_pence
        self.per_kg_pence = per_kg_pence

    def price(self, weight_kg):
        return self.base_pence + round(self.per_kg_pence * weight_kg)


for rate in [FlatRate(499), PerKgRate(250, 120)]:
    print(rate.describe())
```

- `class PerKgRate(ShippingRate):` means PerKgRate **is a** ShippingRate and gets all of its methods.
- `super().__init__(...)` calls the parent's initialiser so the shared setup runs.
- Both subclasses provide `price`, so code that works with "any ShippingRate" (like `describe`) works with both. This idea, many classes sharing one interface, is called **polymorphism**.
- `ShippingRate` inherits from `ABC` and marks `price` with `@abstractmethod`, so it's an **abstract base class**: Python refuses to create a `ShippingRate`, or any subclass that forgot to write `price`:

```python
from abc import ABC, abstractmethod

class ShippingRate(ABC):
    @abstractmethod
    def price(self, weight_kg): ...

class Forgetful(ShippingRate):
    pass

try:
    Forgetful()
except TypeError as e:
    print("TypeError:", e)
```

The older style, `raise NotImplementedError` in the base method, only fails when the missing method is *called*, which might be in production. [The Python object model](/learn/professional-python/the-python-object-model) goes further into ABCs.

This is exactly how scikit-learn is designed: every model has `fit` and `predict`, so you can swap a logistic regression for a random forest by changing one line.

:::tip Prefer composition
Inheritance is powerful but creates tight coupling. Deep hierarchies (A inherits B inherits C inherits D) get hard to follow. Often it's simpler for an object to *have* another object (composition) than to *be* one (inheritance). A `Checkout` that has a `shipping_rate` attribute is usually cleaner than a `Checkout` that inherits from a rate class.
:::

## Special (dunder) methods

Dunder methods let your objects work with Python's built-in syntax:

| You write | Python calls |
| --- | --- |
| `len(x)` | `x.__len__()` |
| `a + b` | `a.__add__(b)` |
| `a == b` | `a.__eq__(b)` |
| `a < b` | `a.__lt__(b)` (used by `sorted`) |
| `x[i]` | `x.__getitem__(i)` |
| `item in x` | `x.__contains__(item)` |
| `for v in x` | `x.__iter__()` |

```python
class Basket:
    def __init__(self, items=()):
        self.items = list(items)          # (sku, quantity) pairs

    def __len__(self):
        return sum(qty for _, qty in self.items)

    def __getitem__(self, index):
        return self.items[index]

    def __iter__(self):
        return iter(self.items)

    def __contains__(self, sku):
        return any(s == sku for s, _ in self.items)

    def __add__(self, other):
        if not isinstance(other, Basket):
            return NotImplemented         # "I don't know how": lets Python raise a clear TypeError
        return Basket(self.items + other.items)


saved = Basket([("MUG-01", 2)])
current = Basket([("TEA-12", 1), ("MUG-01", 1)])
merged = saved + current                  # a guest logs in: merge their baskets
print(len(merged), merged[0], "TEA-12" in merged)
for sku, qty in merged:
    print(sku, qty)

try:
    merged + 5
except TypeError as e:
    print("TypeError:", e)
```

### Returning NotImplemented

When an operator method gets a type it doesn't understand, it should **return** (not raise) the special value `NotImplemented`. Python then tries the other operand's reflected method (`other.__radd__(self)`, for example), and if that also declines, raises a `TypeError` with a clear message. For `==`, it falls back to comparing identity, so `merged == 5` is simply `False`. Raising your own error, or crashing with an `AttributeError` on `other.items`, would block both.

### Equality and hashing

Sets and dict keys find objects by their **hash**, then confirm with `==`. That only works if **objects that are equal have equal hashes**, and if the hash never changes while the object is in the set. Python enforces part of this for you: a class that defines `__eq__` without `__hash__` becomes unhashable. Dataclasses follow the same rule:

```python
from dataclasses import dataclass

@dataclass
class Sku:
    code: str

@dataclass(frozen=True)
class FrozenSku:
    code: str

print({FrozenSku("MUG-01"), FrozenSku("MUG-01")})      # equal, so one item
try:
    {Sku("MUG-01")}
except TypeError as e:
    print("TypeError:", e)
```

A mutable object that's equal by value can't safely be hashed: change a field after putting it in a set and it's in the wrong bucket, lost. So a plain `@dataclass` sets `__hash__` to `None`, and `frozen=True` makes it hashable. Make value objects (money, SKUs, coordinates) frozen and you get hashing for free. If you write `__eq__` by hand, write `__hash__` from the same fields, as `hash((self.a, self.b))`.

### Ordering

`@dataclass(order=True)` generates `<`, `<=`, `>` and `>=`, comparing fields in order. For hand-written classes, `functools.total_ordering` fills in the rest if you write `__eq__` and one of the others. Version numbers are a good example, because comparing them as strings is wrong:

```python
import functools

@functools.total_ordering
class Version:
    def __init__(self, text):
        self.parts = tuple(int(p) for p in text.split("."))

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self.parts == other.parts

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self.parts < other.parts

    def __hash__(self):
        return hash(self.parts)

    def __repr__(self):
        return "Version(" + ".".join(map(str, self.parts)) + ")"

print("1.10.0" > "1.9.3")                         # string comparison: wrong
print(Version("1.10.0") > Version("1.9.3"))       # generated from __lt__ and __eq__
print(sorted([Version("2.0.0"), Version("1.10.0"), Version("1.9.3")]))
```

## Practice

:::exercise money-dataclass A Money value
Write a frozen dataclass `Money` that stores amounts exactly, as a whole number of pence (or cents), with fields `pence: int` and `currency: str`:

- `__post_init__` raises `TypeError` if `pence` isn't an `int` (a `float` or `bool` must be rejected), and `ValueError` if `currency` isn't exactly 3 uppercase letters (like `"GBP"`).
- `__add__(self, other)` returns a new `Money` with the summed pence. Raise `ValueError` if the currencies differ. If `other` isn't a `Money`, return `NotImplemented`.
- `__str__` returns e.g. `"12.50 GBP"` for 1250 pence, and `"-0.05 GBP"` for -5.
- `split(self, parts)` divides the amount into `parts` amounts (a list of `Money`) that differ by at most one penny and add up **exactly** to the original, larger ones first: £1.00 split three ways is 34p, 33p, 33p.

@@starter
from dataclasses import dataclass

@dataclass(frozen=True)
class Money:
    pence: int
    currency: str

@@solution
from dataclasses import dataclass

@dataclass(frozen=True)
class Money:
    pence: int
    currency: str

    def __post_init__(self):
        if isinstance(self.pence, bool) or not isinstance(self.pence, int):
            raise TypeError(f"pence must be an int, got {type(self.pence).__name__}")
        if not (len(self.currency) == 3 and self.currency.isalpha() and self.currency.isupper()):
            raise ValueError(f"invalid currency code: {self.currency!r}")

    def __add__(self, other):
        if not isinstance(other, Money):
            return NotImplemented
        if self.currency != other.currency:
            raise ValueError("can't add different currencies")
        return Money(self.pence + other.pence, self.currency)

    def __str__(self):
        sign = "-" if self.pence < 0 else ""
        whole, frac = divmod(abs(self.pence), 100)
        return f"{sign}{whole}.{frac:02d} {self.currency}"

    def split(self, parts):
        base, extra = divmod(self.pence, parts)
        return [Money(base + (1 if i < extra else 0), self.currency) for i in range(parts)]

@@tests
def raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def test_add():
    """Adding returns a new Money"""
    total = Money(1000, "GBP") + Money(250, "GBP")
    assert total == Money(1250, "GBP")

def test_exact():
    """Ten 10p amounts are exactly £1"""
    total = Money(0, "GBP")
    for _ in range(10):
        total = total + Money(10, "GBP")
    assert total == Money(100, "GBP")

def test_str():
    """str shows pounds and pence"""
    assert str(Money(1250, "GBP")) == "12.50 GBP"
    assert str(Money(7, "EUR")) == "0.07 EUR"
    assert str(Money(-5, "GBP")) == "-0.05 GBP"
    assert str(Money(-1999, "USD")) == "-19.99 USD"

def test_rejects_floats():
    """pence must be an int: floats and bools are rejected"""
    assert raises(lambda: Money(12.5, "GBP"), TypeError)
    assert raises(lambda: Money(True, "GBP"), TypeError)

def test_currency():
    """Currencies must match and be 3 uppercase letters"""
    assert raises(lambda: Money(1, "GBP") + Money(1, "EUR"))
    assert raises(lambda: Money(1, "gbp"))
    assert raises(lambda: Money(1, "POUND"))

def test_not_implemented():
    """Adding a non-Money gives a TypeError from Python"""
    assert Money(1, "GBP").__add__(5) is NotImplemented
    assert raises(lambda: Money(1, "GBP") + 5, TypeError)

def test_split():
    """Splitting never gains or loses a penny"""
    assert [m.pence for m in Money(100, "GBP").split(3)] == [34, 33, 33]
    assert [m.pence for m in Money(1000, "GBP").split(4)] == [250, 250, 250, 250]
    assert [m.pence for m in Money(2, "GBP").split(5)] == [1, 1, 0, 0, 0]
    for total in (1, 99, 12345):
        for parts in (1, 2, 7):
            pieces = Money(total, "GBP").split(parts)
            assert sum(p.pence for p in pieces) == total and all(p.currency == "GBP" for p in pieces)

def test_frozen_and_hashable():
    """Money is immutable and can be used in a set"""
    m = Money(1, "GBP")
    assert raises(lambda: setattr(m, "pence", 5), Exception)
    assert len({Money(5, "GBP"), Money(5, "GBP"), Money(5, "EUR")}) == 2

@@hint
For `__str__`, take the sign first, then `divmod(abs(self.pence), 100)` gives pounds and pence; format pence with `:02d`.

@@hint
For `split`, `divmod(self.pence, parts)` gives the base amount and how many parts need one extra penny.
:::

:::exercise model-hierarchy Two models, one interface
A base class `Predictor` is provided. Write two subclasses:

- `HomeBias(Predictor)`: `predict(home_goals_avg, away_goals_avg)` always returns `"H"`.
- `GoalsModel(Predictor)`: returns `"H"` if `home_goals_avg` is more than `margin` above `away_goals_avg`, `"A"` if it's more than `margin` below, otherwise `"D"`. `margin` is set in `__init__` (default `0.3`), and it should call `super().__init__("goals")`.

The base class's `accuracy` method must work for both without changes.

@@starter
class Predictor:
    def __init__(self, name):
        self.name = name

    def predict(self, home_goals_avg, away_goals_avg):
        raise NotImplementedError

    def accuracy(self, rows):
        """rows: list of (home_avg, away_avg, actual_result)"""
        correct = sum(self.predict(h, a) == actual for h, a, actual in rows)
        return correct / len(rows)

@@solution
class Predictor:
    def __init__(self, name):
        self.name = name

    def predict(self, home_goals_avg, away_goals_avg):
        raise NotImplementedError

    def accuracy(self, rows):
        """rows: list of (home_avg, away_avg, actual_result)"""
        correct = sum(self.predict(h, a) == actual for h, a, actual in rows)
        return correct / len(rows)


class HomeBias(Predictor):
    def __init__(self):
        super().__init__("home bias")

    def predict(self, home_goals_avg, away_goals_avg):
        return "H"


class GoalsModel(Predictor):
    def __init__(self, margin=0.3):
        super().__init__("goals")
        self.margin = margin

    def predict(self, home_goals_avg, away_goals_avg):
        diff = home_goals_avg - away_goals_avg
        if diff > self.margin:
            return "H"
        if diff < -self.margin:
            return "A"
        return "D"

@@tests
ROWS = [(1.8, 1.0, "H"), (1.1, 1.6, "A"), (1.3, 1.2, "D"), (1.5, 1.4, "H")]

def test_home_bias():
    """HomeBias always predicts H"""
    m = HomeBias()
    assert isinstance(m, Predictor)
    assert m.predict(0.5, 3.0) == "H"
    assert m.accuracy(ROWS) == 0.5

def test_goals_model():
    """GoalsModel uses the margin"""
    m = GoalsModel()
    assert isinstance(m, Predictor) and m.name == "goals"
    assert [m.predict(h, a) for h, a, _ in ROWS] == ["H", "A", "D", "D"]
    assert m.accuracy(ROWS) == 0.75

def test_custom_margin():
    """The margin can be changed"""
    assert GoalsModel(margin=0.05).predict(1.5, 1.4) == "H"
:::

:::quiz dataclass-quiz Quick check
? What does `@dataclass` generate for you?
- [x] `__init__`
- [x] `__repr__`
- [x] `__eq__`
- [ ] A database table
> And optionally ordering and hashing methods.

? Why use `field(default_factory=list)` instead of `= []`?
- [x] So each instance gets its own new list
- [ ] Because lists aren't allowed in dataclasses
- [ ] It's faster
> A plain `[]` default would be shared, and dataclasses refuse it with an error to protect you.

? What does `super().__init__(...)` do in a subclass?
- [x] Runs the parent class's initialiser
- [ ] Creates a new parent object
- [ ] Deletes the parent class
> It lets the subclass reuse the parent's setup code.

? Which dunder method makes `len(obj)` work?
- [ ] `__size__`
- [x] `__len__`
- [ ] `__count__`
> Python calls `obj.__len__()` behind the scenes.

? An invoice system stores prices as floats and the monthly total is a penny out. What's the fix?
- [ ] Round to 2 decimals after every addition
- [x] Store amounts as integer pence (or `Decimal`), and round explicitly only where a rule says to
- [ ] Use `float` with more precision
> Floats can't represent most decimal amounts exactly. Integers and `Decimal` can.

? You put a mutable, non-frozen dataclass into a set and get `TypeError: unhashable`. Why does Python refuse?
- [x] If a field changed after insertion, the object's hash would change and the set could no longer find it
- [ ] Dataclasses can never be hashed
- [ ] Sets only hold built-in types
> Use `frozen=True` for value objects you want in sets or as dict keys.

? `Money.__add__` receives an `int`. What should it do?
- [ ] Raise `AttributeError`
- [ ] Treat the int as pence
- [x] Return `NotImplemented`, so Python can try the other operand and then raise a clear `TypeError`
> Returning `NotImplemented` cooperates with Python's operator protocol; guessing what an int means invites bugs.
:::

## What's next

[The Python object model](/learn/professional-python/the-python-object-model) explains the machinery behind everything in this lesson: how attribute lookup, `super()`, `property` and abstract classes actually work.
