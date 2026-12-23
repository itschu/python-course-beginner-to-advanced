---
title: The Python object model
summary: How attribute lookup, inheritance order, abstract base classes, descriptors, __slots__ and __init_subclass__ really work, so frameworks stop being magic and you know when (not) to use these tools yourself.
minutes: 65
kind: lesson
---

You've written `@property` and `@dataclass`, and you'll soon write Pydantic models like `class Order(BaseModel): total: int = Field(gt=0)`. Somehow a plain class attribute turns into a validated field that every instance has its own copy of. Somehow `@property` makes a method look like an attribute. Somehow scikit-learn refuses to create an estimator that's missing a method.

None of it is magic. It's built from a handful of hooks in Python's **object model**, the rules for how objects, classes and attributes behave. This lesson teaches those rules, then uses them to build the core of a payment library: adapters for several payment gateways that register themselves, validate their settings, and can't be created half-finished.

Most of your code should never use these tools directly. But you'll read them in every framework you use, and once or twice a year they're exactly the right tool.

## Classes are objects too

Everything in Python is an object, including functions and classes. A class is an object whose job is to make other objects, and its type is `type`:

```python
class Shipment:
    carrier = "Royal Mail"            # a class attribute

    def __init__(self, ref):
        self.ref = ref                # an instance attribute

s = Shipment("SH-1001")
print(type(s), type(Shipment), type(type))
print(s.__dict__)                     # the instance's own attributes
print("carrier" in Shipment.__dict__, "carrier" in s.__dict__)
```

Each instance has a `__dict__` holding its own attributes. The class has its own namespace holding methods and class attributes. Python looks in both.

## Attribute lookup

When you write `s.carrier`, Python roughly does this:

1. Look for `carrier` on the class and its parents (in a specific order, covered below). If it finds a **data descriptor** there, use it (more on these soon).
2. Otherwise look in the instance's `__dict__`.
3. Otherwise use what was found on the class in step 1.
4. Otherwise call `__getattr__` if the class defines one, or raise `AttributeError`.

Steps 2 and 3 explain the most common surprise:

```python
class Shipment:
    carrier = "Royal Mail"
    events = []                       # one list, shared by every Shipment!

    def __init__(self, ref):
        self.ref = ref

    def log(self, event):
        self.events.append(event)     # finds the class's list and mutates it

a, b = Shipment("SH-1"), Shipment("SH-2")
a.carrier = "DPD"                     # assignment creates an instance attribute
print(a.carrier, b.carrier)           # a's shadows the class's; b still sees the class's

a.log("picked")
print(b.events)                       # b has a's event
```

Assignment (`a.carrier = ...`) always writes to the instance, so it shadows the class attribute safely. But `self.events.append(...)` isn't an assignment: it *reads* `events`, finds the shared class-level list, and mutates it. Mutable state belongs in `__init__` (or in `field(default_factory=list)` in a dataclass).

`__getattr__` is only called when normal lookup fails, which makes it a safe fallback, for example for a wrapper that forwards unknown attributes to the object it wraps:

```python
class Recorded:
    """Wraps any object and records which attributes are read through it."""

    def __init__(self, target):
        self._target = target
        self.reads = []

    def __getattr__(self, name):      # only called for names not found normally
        self.reads.append(name)
        return getattr(self._target, name)

class Shipment:
    def __init__(self, ref, weight_kg):
        self.ref, self.weight_kg = ref, weight_kg

w = Recorded(Shipment("SH-7", 2.5))
print(w.ref, w.weight_kg, w.reads)
```

`reads` and `_target` are found normally, so they never reach `__getattr__`. If `__init__` forgot to set `self._target`, then `self._target` inside `__getattr__` would itself call `__getattr__`, forever, until a `RecursionError`. It's the classic bug with this hook.

## Methods are functions that bind

A method is a plain function stored on the class. Reading it through an instance gives a **bound method**, which remembers the instance and passes it as `self`:

```python
class Shipment:
    def __init__(self, ref):
        self.ref = ref

    def label(self, prefix):
        return f"{prefix}-{self.ref}"

s = Shipment("1001")
print(Shipment.label)                 # a plain function
print(s.label)                        # a bound method
print(s.label("UK") == Shipment.label(s, "UK"))
```

`s.label("UK")` is `Shipment.label(s, "UK")`. The binding happens through the descriptor protocol, which is the core idea of this lesson. First, though, the order in which classes are searched.

## Inheritance order: the MRO and super()

With single inheritance, lookup goes child, parent, grandparent. With multiple inheritance Python computes a single list called the **method resolution order** (MRO), with an algorithm called C3. It keeps every class before its parents, and keeps parents in the order you listed them:

```python
class Model:
    def save(self):
        return ["Model.save"]

class Validated(Model):
    def save(self):
        return ["Validated.save"] + super().save()

class Timestamped(Model):
    def save(self):
        return ["Timestamped.save"] + super().save()

class Invoice(Validated, Timestamped):
    def save(self):
        return ["Invoice.save"] + super().save()

print([cls.__name__ for cls in Invoice.__mro__])
print(Invoice().save())
```

Look at what `super()` did inside `Validated.save`. `Validated`'s parent is `Model`, but `super()` called `Timestamped.save`. **`super()` doesn't mean "my parent". It means "the next class in the MRO of the object I'm actually working on".** That's what lets small classes called **mixins** each add one behaviour and pass control along, with every class running exactly once, even though `Model` is reachable through two paths (the "diamond").

For this cooperation to work, every class in the chain must call `super()` rather than naming a parent directly. If `Validated.save` called `Model.save(self)`, `Timestamped.save` would silently never run. The second exercise tests exactly that.

## Abstract base classes

A base class often defines an interface that subclasses must fill in. Raising `NotImplementedError` in the base works, but only fails when the missing method is *called*, perhaps in production. An **abstract base class** fails when the object is *created*:

```python
from abc import ABC, abstractmethod

class PaymentGateway(ABC):
    @abstractmethod
    def charge(self, amount_pence: int, card_token: str) -> str:
        """Take a payment and return the gateway's transaction id."""

    @abstractmethod
    def refund(self, transaction_id: str) -> None:
        ...

    def charge_pounds(self, pounds: str, card_token: str) -> str:
        # Concrete methods can use the abstract ones
        return self.charge(round(float(pounds) * 100), card_token)

class HalfFinished(PaymentGateway):
    def charge(self, amount_pence, card_token):
        return "tx-1"

try:
    HalfFinished()
except TypeError as e:
    print("TypeError:", e)

try:
    PaymentGateway()
except TypeError as e:
    print("TypeError:", e)
```

The error names the missing method, at the moment someone writes the incomplete class and tries it. (`charge_pounds` uses `float` for brevity; [Dataclasses, inheritance and special methods](/learn/professional-python/dataclasses-and-inheritance) explains why real money code avoids it.)

**ABC or Protocol?** [Type hints and clean code](/learn/professional-python/type-hints-and-clean-code) shows `typing.Protocol`, which describes an interface *structurally*: any class with the right methods fits, without inheriting anything. Use an ABC when you own the hierarchy and want to share code and enforce completeness at runtime. Use a Protocol when you want to accept objects from code you don't control, like a third-party client that happens to have a `charge` method.

## Descriptors: how property works

A **descriptor** is any object, stored as a class attribute, that defines `__get__`, `__set__` or `__delete__`. When attribute lookup finds one on the class, Python calls its method instead of returning it:

- `obj.attr` calls `descriptor.__get__(obj, type(obj))`
- `obj.attr = value` calls `descriptor.__set__(obj, value)`

That's the whole protocol. Functions are descriptors (their `__get__` creates the bound method you saw earlier), and so are `property`, `classmethod`, `staticmethod` and `functools.cached_property`.

To see there's nothing special about `property`, here is a working version in a few lines:

```python
class my_property:
    def __init__(self, getter):
        self.getter = getter

    def __get__(self, obj, objtype=None):
        if obj is None:                    # accessed on the class itself
            return self
        return self.getter(obj)

    def __set__(self, obj, value):
        raise AttributeError("read-only property")

class Parcel:
    def __init__(self, length_cm, width_cm, height_cm):
        self.dims = (length_cm, width_cm, height_cm)

    @my_property
    def volumetric_kg(self):
        """Couriers charge by size as well as weight: cm³ / 5000."""
        l, w, h = self.dims
        return l * w * h / 5000

p = Parcel(40, 30, 20)
print(p.volumetric_kg)
try:
    p.volumetric_kg = 1
except AttributeError as e:
    print("AttributeError:", e)
```

`@my_property` replaces the function with a `my_property` object on the class. Reading `p.volumetric_kg` finds that object, sees it has `__get__`, and calls it.

### Data and non-data descriptors

A descriptor with `__set__` (or `__delete__`) is a **data descriptor**, and it takes priority over the instance's `__dict__` (step 1 of the lookup). One with only `__get__` is a **non-data descriptor**, and the instance's `__dict__` wins over it. `functools.cached_property` relies on this: the first read calls the function and stores the result in the instance's `__dict__` under the same name, and every later read finds the stored value and never reaches the descriptor again.

```python
import functools

class Route:
    def __init__(self, stops):
        self.stops = stops

    @functools.cached_property
    def distance_km(self):
        print("  computing...")
        return sum(abs(b - a) for a, b in zip(self.stops, self.stops[1:]))

r = Route([0, 12, 7, 30])
print(r.distance_km)
print(r.distance_km)                       # no "computing": read from r.__dict__
print(r.__dict__)
```

### A validated field

Here's the pattern behind Pydantic-style and ORM fields: a reusable descriptor that validates every assignment. `__set_name__` is called once, when the class is created, and tells the descriptor the attribute name it was assigned to:

```python
class Positive:
    def __set_name__(self, owner, name):
        self.name = name                   # e.g. "weight_kg"
        self.storage = "_" + name          # where each instance keeps its value

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        return getattr(obj, self.storage)

    def __set__(self, obj, value):
        if not value > 0:
            raise ValueError(f"{self.name} must be positive, got {value!r}")
        setattr(obj, self.storage, value)

class Parcel:
    weight_kg = Positive()
    declared_value_pence = Positive()

    def __init__(self, weight_kg, declared_value_pence):
        self.weight_kg = weight_kg                     # goes through Positive.__set__
        self.declared_value_pence = declared_value_pence

a = Parcel(2.5, 4000)
b = Parcel(0.4, 1500)
print(a.weight_kg, b.weight_kg, a.__dict__)
try:
    a.weight_kg = -1
except ValueError as e:
    print("ValueError:", e)
```

There's one descriptor object per *field*, shared by every instance, so it must never store the value on itself (`self.value = value`): every parcel would then share one weight. The value goes on the instance, under a private name. That's the bug the third exercise checks for.

## \_\_slots\_\_

Every normal instance carries a `__dict__`, which is flexible but costs memory. If a class will have millions of small instances, `__slots__` declares the attributes up front, and Python stores them in fixed positions instead:

```python
import tracemalloc

class Reading:
    def __init__(self, sensor, value):
        self.sensor = sensor
        self.value = value

class SlotReading:
    __slots__ = ("sensor", "value")

    def __init__(self, sensor, value):
        self.sensor = sensor
        self.value = value

def bytes_per_object(cls, n=100_000):
    tracemalloc.start()
    items = [cls("t1", float(i)) for i in range(n)]
    current, _ = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return current / n

print(f"{bytes_per_object(Reading):.0f} bytes per reading with __dict__")
print(f"{bytes_per_object(SlotReading):.0f} bytes per reading with __slots__")

r = SlotReading("t1", 21.5)
try:
    r.vaule = 22.0                      # a typo
except AttributeError as e:
    print("AttributeError:", e)
```

On 64-bit CPython 3.14 this printed 120 and 80 bytes (each including the reading's float value); the browser's Python is a 32-bit build, so its numbers are smaller. Recent Python versions already store instance attributes compactly, so the saving is smaller than older blog posts claim. A bonus is that a typo like `r.vaule = ...` becomes an error instead of silently creating a new attribute.

The costs: no `__dict__` (so no adding attributes later, and some libraries that expect one break), every class in an inheritance chain needs its own `__slots__` to get the benefit, and you can't give a slot a default with a class attribute of the same name. With dataclasses, write `@dataclass(slots=True)` and let it handle the details. Reach for slots when you've measured that memory matters, not by default.

## \_\_init_subclass__: classes that register themselves

Back to the payment library. You want each gateway adapter to be available by name, from configuration, so that `PaymentGateway.create("card", ...)` works without anyone maintaining a dictionary by hand. A parent class can run code whenever a subclass is *defined* by implementing `__init_subclass__`. Keyword arguments in the class statement are passed to it:

```python
from abc import ABC, abstractmethod

class PaymentGateway(ABC):
    registry: dict[str, type["PaymentGateway"]] = {}

    def __init_subclass__(cls, *, key=None, **kwargs):
        super().__init_subclass__(**kwargs)
        if key is not None:
            if key in PaymentGateway.registry:
                raise ValueError(f"duplicate gateway key {key!r}")
            PaymentGateway.registry[key] = cls

    @classmethod
    def create(cls, key, **settings):
        try:
            gateway_cls = PaymentGateway.registry[key]
        except KeyError:
            known = ", ".join(sorted(PaymentGateway.registry))
            raise ValueError(f"unknown gateway {key!r}; known: {known}") from None
        return gateway_cls(**settings)

    @abstractmethod
    def charge(self, amount_pence: int) -> str: ...


class CardGateway(PaymentGateway, key="card"):
    def __init__(self, merchant_id):
        self.merchant_id = merchant_id

    def charge(self, amount_pence):
        return f"card:{self.merchant_id}:{amount_pence}"


class BankTransferGateway(PaymentGateway, key="bank"):
    def charge(self, amount_pence):
        return f"bank-transfer:{amount_pence}"


print(sorted(PaymentGateway.registry))
gateway = PaymentGateway.create("card", merchant_id="M-42")
print(gateway.charge(1999))
try:
    PaymentGateway.create("crypto")
except ValueError as e:
    print("ValueError:", e)
```

Defining the class is registering it. Adding a gateway means writing one class in one file, and nothing else changes. The same pattern registers file-format parsers, command-line subcommands, or message handlers by type. `create` is a **class method**: it receives the class as `cls` instead of an instance, which is what you want for a function that *makes* instances. [Classes and objects](/learn/professional-python/classes-and-objects) covers class methods in detail.

Two details to copy: call `super().__init_subclass__(**kwargs)` so other classes in the MRO get their turn, and `raise ... from None` hides the internal `KeyError` from the traceback because the new message already says everything useful.

## Metaclasses, briefly

Since a class is an object, something must create it. That something is its **metaclass**, which is `type` by default. You can even call `type` directly to create a class:

```python
def describe(self):
    return f"{self.ref} via {self.carrier}"

Shipment = type("Shipment", (), {"carrier": "DPD", "describe": describe, "__init__": lambda self, ref: setattr(self, "ref", ref)})
print(Shipment("SH-9").describe())
```

A custom metaclass (`class Meta(type): ...` then `class Model(metaclass=Meta)`) can change how classes are built: rewrite their namespace, add methods, validate them. `ABCMeta` (behind `ABC`) and `EnumType` (behind `Enum`) are metaclasses, and older ORMs used them to turn class attributes into database columns.

You'll almost never need to write one. `__init_subclass__` handles "do something when a subclass is defined", `__set_name__` handles "fields that know their names", and a class decorator (like `@dataclass`) handles "rewrite this class". Metaclasses also conflict: a class can't inherit from two bases with unrelated metaclasses. If you think you need one, check the simpler tools first.

## When not to use any of this

These tools let a short line of code do a lot of invisible work. That's great in a framework used by thousands of people who read its documentation, and costly in application code your colleagues must debug at 2am.

- Prefer a plain method or function to a descriptor, a dataclass to `__slots__` by hand, and an explicit dictionary to a registry, until you have several real cases.
- Type checkers understand `property`, dataclasses, ABCs and `__init_subclass__` well, but struggle with `__getattr__` and dynamically created classes. Code that mypy can't follow is code your editor can't autocomplete either.
- Magic should be discoverable: one documented base class (`class MyGateway(PaymentGateway, key="x")`) beats behaviour triggered by naming conventions.

## Common mistakes

- **Mutable class attributes** (`events = []` in the class body) shared by every instance.
- **Naming a parent instead of calling `super()`** in a class meant to be combined with others, so some classes in the MRO never run.
- **Storing per-instance data on a descriptor**, so all instances share one value.
- **`__getattr__` that touches an attribute which might not exist yet**, recursing until `RecursionError`. Use `__getattr__` (fallback) rather than `__getattribute__` (called for *every* access) unless you really mean it.
- **Forgetting `if obj is None: return self`** in `__get__`, so reading the attribute on the class (as documentation tools and `help()` do) crashes.
- **Adding `__slots__` to a subclass whose parent has none**, and wondering why there's still a `__dict__`.

## Practice

:::exercise om-shared-state Fix the shared basket
Every `Basket` in this checkout service ends up containing every customer's items. Fix the class so that:

- each basket has its own `items` list,
- `Basket.created` counts how many baskets have been created in total (a deliberately shared class attribute, starting at 0),
- `add(sku)` appends to this basket only.

@@starter
class Basket:
    items = []
    created = 0

    def __init__(self, customer):
        self.customer = customer

    def add(self, sku):
        self.items.append(sku)

@@solution
class Basket:
    created = 0

    def __init__(self, customer):
        self.customer = customer
        self.items = []
        Basket.created += 1

    def add(self, sku):
        self.items.append(sku)

@@tests
def test_baskets_are_independent():
    """Items added to one basket don't appear in another"""
    a, b = Basket("ana"), Basket("ben")
    a.add("SKU-1")
    a.add("SKU-2")
    b.add("SKU-9")
    assert a.items == ["SKU-1", "SKU-2"] and b.items == ["SKU-9"]

def test_new_basket_is_empty():
    """A new basket starts empty even after others were filled"""
    Basket("x").add("SKU-5")
    assert Basket("y").items == []

def test_items_not_on_class():
    """The list lives on the instance, not the class"""
    assert "items" not in Basket.__dict__, "remove the class-level items list"
    assert "items" in Basket("z").__dict__

def test_created_counts_all_baskets():
    """Basket.created counts every basket created"""
    before = Basket.created
    Basket("p"), Basket("q"), Basket("r")
    assert Basket.created == before + 3
    assert "created" not in Basket("s").__dict__, "increment Basket.created, not self.created"

@@hint
Create the list in `__init__` with `self.items = []`, so each instance gets its own.

@@hint
`self.created += 1` would create an instance attribute that shadows the class one. Write `Basket.created += 1`.
:::

:::exercise om-cooperative-mixins Mixins that cooperate
An invoicing service builds its models from small mixins. `Record.save()` returns the list of steps that ran. Write two mixins, each with a `save(self)` method that records its step and then hands over to the next class in the MRO:

- `Validated`: raises `ValueError("total must not be negative")` if `self.total < 0`, **before** anything else runs. Otherwise its step is `"validated"`.
- `Timestamped`: sets `self.saved_at = self.clock()` and its step is `"timestamped"`.

Each `save` returns its own step followed by whatever the next class's `save` returns. With `class Invoice(Validated, Timestamped, Record)`, `Invoice(total=500).save()` returns `["validated", "timestamped", "stored"]`. The mixins must work in either order and combined with any other cooperating classes.

@@starter
class Record:
    def __init__(self, total, clock=lambda: "2026-03-01T09:00"):
        self.total = total
        self.clock = clock

    def save(self):
        return ["stored"]


class Validated:
    def save(self):
        return Record.save(self)


class Timestamped:
    def save(self):
        return Record.save(self)


class Invoice(Validated, Timestamped, Record):
    pass

@@solution
class Record:
    def __init__(self, total, clock=lambda: "2026-03-01T09:00"):
        self.total = total
        self.clock = clock

    def save(self):
        return ["stored"]


class Validated:
    def save(self):
        if self.total < 0:
            raise ValueError("total must not be negative")
        return ["validated"] + super().save()


class Timestamped:
    def save(self):
        self.saved_at = self.clock()
        return ["timestamped"] + super().save()


class Invoice(Validated, Timestamped, Record):
    pass

@@tests
def test_order():
    """Invoice runs every step once, in MRO order"""
    inv = Invoice(500)
    assert inv.save() == ["validated", "timestamped", "stored"]
    assert inv.saved_at == "2026-03-01T09:00"

def test_reversed_order():
    """The mixins also work the other way round"""
    class CreditNote(Timestamped, Validated, Record):
        pass
    assert CreditNote(10).save() == ["timestamped", "validated", "stored"]

def test_validation_stops_everything():
    """A negative total raises before the timestamp is set"""
    inv = Invoice(-1)
    try:
        inv.save()
    except ValueError as e:
        assert "negative" in str(e)
        assert not hasattr(inv, "saved_at"), "validate before calling the next save"
        return
    raise AssertionError("expected ValueError")

def test_works_with_other_mixins():
    """Another cooperating mixin in the chain still runs"""
    class Audited:
        def save(self):
            return ["audited"] + super().save()
    class AuditedInvoice(Validated, Audited, Timestamped, Record):
        pass
    assert AuditedInvoice(1).save() == ["validated", "audited", "timestamped", "stored"]

def test_uses_super():
    """Neither mixin calls Record.save directly"""
    assert "Record.save" not in source, "call super().save() instead of Record.save(self)"

@@hint
`Record.save(self)` jumps straight to `Record` and skips everything between. `super().save()` calls the *next* class in the MRO of the actual object.

@@hint
In `Validated.save`, check the total first, then `return ["validated"] + super().save()`.
:::

:::exercise om-bounded-descriptor A validated field descriptor
An appointment-booking system has several numeric fields with limits. Write a descriptor class `Bounded(low, high)` so that:

- assigning a value outside `low..high` (inclusive) raises `ValueError`, with the **attribute name** in the message, e.g. `"duration_min must be between 5 and 240, got 300"`;
- assigning a value that isn't an `int` or `float` raises `TypeError` (and `bool` doesn't count as a number here);
- each instance keeps its own value;
- reading the attribute on the class (`Appointment.duration_min`) returns the descriptor itself.

@@starter
class Bounded:
    def __init__(self, low, high):
        self.low = low
        self.high = high


class Appointment:
    duration_min = Bounded(5, 240)
    party_size = Bounded(1, 8)

    def __init__(self, duration_min, party_size=1):
        self.duration_min = duration_min
        self.party_size = party_size

@@solution
class Bounded:
    def __init__(self, low, high):
        self.low = low
        self.high = high

    def __set_name__(self, owner, name):
        self.name = name
        self.storage = "_" + name

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        return getattr(obj, self.storage)

    def __set__(self, obj, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{self.name} must be a number, got {type(value).__name__}")
        if not self.low <= value <= self.high:
            raise ValueError(f"{self.name} must be between {self.low} and {self.high}, got {value}")
        setattr(obj, self.storage, value)


class Appointment:
    duration_min = Bounded(5, 240)
    party_size = Bounded(1, 8)

    def __init__(self, duration_min, party_size=1):
        self.duration_min = duration_min
        self.party_size = party_size

@@tests
def raises(exc, fn):
    try:
        fn()
    except exc as e:
        return str(e)
    return None

def test_valid_values():
    """Valid values are stored and read back"""
    a = Appointment(30, 2)
    assert a.duration_min == 30 and a.party_size == 2

def test_instances_are_independent():
    """Each appointment keeps its own value"""
    a, b = Appointment(30), Appointment(90)
    a.duration_min = 45
    assert (a.duration_min, b.duration_min) == (45, 90), "store the value on the instance, not on the descriptor"

def test_bounds_inclusive():
    """The limits themselves are allowed; one step outside is not"""
    assert Appointment(5).duration_min == 5 and Appointment(240).duration_min == 240
    assert raises(ValueError, lambda: Appointment(4)) is not None
    assert raises(ValueError, lambda: Appointment(241)) is not None

def test_message_names_the_field():
    """The error message names the field"""
    msg = raises(ValueError, lambda: Appointment(30, party_size=12))
    assert msg is not None and "party_size" in msg and "12" in msg, msg
    msg = raises(ValueError, lambda: Appointment(300))
    assert msg is not None and "duration_min" in msg, msg

def test_assignment_after_creation_is_checked():
    """Assigning later is validated too, and a failed assignment keeps the old value"""
    a = Appointment(60)
    assert raises(ValueError, lambda: setattr(a, "duration_min", 0)) is not None
    assert a.duration_min == 60

def test_type_errors():
    """Non-numbers, including True, raise TypeError"""
    assert raises(TypeError, lambda: Appointment("30")) is not None
    assert raises(TypeError, lambda: Appointment(30, party_size=True)) is not None

def test_class_access():
    """Reading on the class returns the descriptor"""
    assert isinstance(Appointment.duration_min, Bounded)

@@hint
Use `__set_name__(self, owner, name)` to learn the field's name, and store each instance's value on the instance under a private name such as `"_" + name` with `setattr`.

@@hint
Check `isinstance(value, bool)` first: `True` is an `int` in Python. In `__get__`, return `self` when `obj is None`.
:::

:::exercise om-gateway-registry A self-registering gateway library
Build the core of a payment library's plugin system.

`PaymentGateway` is an abstract base class with:

- an abstract method `charge(self, amount_pence)`;
- a class attribute `registry`, a dict from key to class;
- `__init_subclass__(cls, *, key=None, **kwargs)`: subclasses that pass `key="..."` are registered under that key. Subclasses without a key (for example an intermediate base class) are not registered. A key that's already registered raises `ValueError`.
- a class method `create(key, **settings)` that builds an instance of the registered class with those settings. An unknown key raises `ValueError` whose message lists the known keys in sorted order, separated by `", "`.

Then write one concrete gateway, `CardGateway`, registered as `"card"`, whose `__init__` takes `merchant_id` and whose `charge` returns `f"card:{merchant_id}:{amount_pence}"`. Also make `charge` reject amounts that aren't positive integers with `ValueError` (put that check in a helper on the base class so every gateway can use it).

@@starter
from abc import ABC, abstractmethod


class PaymentGateway(ABC):
    registry = {}


class CardGateway(PaymentGateway):
    pass

@@solution
from abc import ABC, abstractmethod


class PaymentGateway(ABC):
    registry = {}

    def __init_subclass__(cls, *, key=None, **kwargs):
        super().__init_subclass__(**kwargs)
        if key is not None:
            if key in PaymentGateway.registry:
                raise ValueError(f"duplicate gateway key {key!r}")
            PaymentGateway.registry[key] = cls

    @classmethod
    def create(cls, key, **settings):
        if key not in PaymentGateway.registry:
            known = ", ".join(sorted(PaymentGateway.registry))
            raise ValueError(f"unknown gateway {key!r}; known: {known}")
        return PaymentGateway.registry[key](**settings)

    @staticmethod
    def check_amount(amount_pence):
        if isinstance(amount_pence, bool) or not isinstance(amount_pence, int) or amount_pence <= 0:
            raise ValueError(f"amount must be a positive whole number of pence, got {amount_pence!r}")

    @abstractmethod
    def charge(self, amount_pence): ...


class CardGateway(PaymentGateway, key="card"):
    def __init__(self, merchant_id):
        self.merchant_id = merchant_id

    def charge(self, amount_pence):
        self.check_amount(amount_pence)
        return f"card:{self.merchant_id}:{amount_pence}"

@@tests
def raises(exc, fn):
    try:
        fn()
    except exc as e:
        return str(e)
    return None

def test_card_registered_and_created():
    """CardGateway is registered as 'card' and create() builds it"""
    assert PaymentGateway.registry.get("card") is CardGateway
    g = PaymentGateway.create("card", merchant_id="M-42")
    assert isinstance(g, CardGateway) and g.charge(1999) == "card:M-42:1999"

def test_abstract():
    """PaymentGateway is abstract, and so is a subclass without charge"""
    assert raises(TypeError, lambda: PaymentGateway()) is not None
    class NoCharge(PaymentGateway, key="test-nocharge"):
        pass
    try:
        assert raises(TypeError, lambda: NoCharge()) is not None
    finally:
        PaymentGateway.registry.pop("test-nocharge", None)

def test_new_gateway_registers_itself():
    """Defining a subclass with a key is enough to make it available"""
    class Voucher(PaymentGateway, key="test-voucher"):
        def charge(self, amount_pence):
            return f"voucher:{amount_pence}"
    try:
        assert PaymentGateway.create("test-voucher").charge(500) == "voucher:500"
    finally:
        PaymentGateway.registry.pop("test-voucher", None)

def test_no_key_not_registered():
    """An intermediate base class without a key is not registered"""
    before = dict(PaymentGateway.registry)
    class WalletBase(PaymentGateway):
        pass
    assert PaymentGateway.registry == before
    class AppWallet(WalletBase, key="test-wallet"):
        def charge(self, amount_pence):
            return "wallet"
    try:
        assert PaymentGateway.registry["test-wallet"] is AppWallet
    finally:
        PaymentGateway.registry.pop("test-wallet", None)

def test_duplicate_key():
    """Registering a key twice raises ValueError"""
    def define():
        class Imposter(PaymentGateway, key="card"):
            def charge(self, amount_pence):
                return "x"
    assert raises(ValueError, define) is not None
    assert PaymentGateway.registry["card"] is CardGateway, "the original registration must survive"

def test_unknown_key_lists_known():
    """An unknown key raises ValueError listing the known keys"""
    class Bank(PaymentGateway, key="test-bank"):
        def charge(self, amount_pence):
            return "bank"
    try:
        msg = raises(ValueError, lambda: PaymentGateway.create("crypto"))
        assert msg is not None and "card, test-bank" in msg, msg
    finally:
        PaymentGateway.registry.pop("test-bank", None)

def test_amount_checks():
    """Amounts must be positive whole numbers of pence"""
    g = CardGateway("M-1")
    for bad in (0, -100, 19.99, "1999", True):
        assert raises(ValueError, lambda: g.charge(bad)) is not None, f"{bad!r} should be rejected"

@@hint
In `__init_subclass__`, call `super().__init_subclass__(**kwargs)` first, then register `cls` in `PaymentGateway.registry` only when `key is not None`, after checking for a duplicate.

@@hint
`create` is a `@classmethod`. Build the message with `", ".join(sorted(PaymentGateway.registry))`. For the amount check, remember `True` is an `int`, and `19.99` is not.
:::

:::quiz object-model-quiz Quick check
? A class body says `tags = []`, and a method does `self.tags.append(t)`. What happens?
- [ ] Each instance gets its own list on first append
- [x] Every instance appends to the same list, stored on the class
- [ ] It raises an error because `self.tags` isn't defined
> Reading `self.tags` finds the class attribute; `append` mutates it. Only *assignment* creates an instance attribute.

? In `class Invoice(Validated, Timestamped, Record)`, `Validated.save` calls `super().save()`. Which method runs next?
- [ ] `Record.save`, because Record is the base class
- [x] `Timestamped.save`, the next class in `Invoice`'s MRO
- [ ] `object.save`
> `super()` follows the MRO of the object's actual class, not the class where the code is written.

? You want every subclass of `Exporter` to be available by a short name in a config file. What's the simplest good tool?
- [ ] A metaclass
- [x] `__init_subclass__` with a keyword argument
- [ ] `__getattr__` on the module
> It runs when each subclass is defined, takes keywords from the class statement, and needs no metaclass.

? Why does `functools.cached_property` only compute once?
- [x] It's a non-data descriptor, so after it stores the result in the instance's `__dict__`, the instance value wins
- [ ] It uses an LRU cache keyed on `self`
- [ ] Properties are always cached
> A descriptor with only `__get__` loses to the instance dictionary, so the second read never reaches it.

? A teammate proposes `__slots__` on every class "for speed". What's the best response?
- [ ] Agree: slots are always better
- [x] Measure first: slots save memory per instance, but remove `__dict__`, complicate inheritance, and matter only with very many instances
- [ ] Refuse: slots are deprecated
> They're a targeted optimisation, not a default.
:::

## What's next

[Iterators, generators and itertools](/learn/professional-python/iterators-and-generators) uses the same idea, a protocol of dunder methods that Python calls for you, to make objects that produce data lazily.
