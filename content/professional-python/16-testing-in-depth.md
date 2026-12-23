---
title: Testing in depth
summary: Test code that talks to the outside world. Fakes, stubs and mocks, patching in the right place, controlling time and randomness, property-based tests, coverage and mutation testing, flaky tests, and what not to mock.
minutes: 70
kind: lesson
---

A chain of physiotherapy clinics has a booking system with 600 tests, and nobody trusts them. Some fail only at weekends, because the code asks the computer what day it is. One fails about once in fifty runs, and people just press "re-run". The tests for appointment reminders once sent real text messages to real patients from the CI server, at 4 am. And last month a developer tidied up the booking code without changing what it did, and 40 tests failed, because they checked *how* the code worked internally rather than *what* it did.

[Testing with pytest](/learn/professional-python/testing-with-pytest) covered tests for pure functions: give inputs, check outputs. Real code reads the clock, generates random ids, sends messages, charges cards and calls APIs, and that's where tests go wrong. This lesson is about testing that code properly: replacing the outside world with stand-ins you control, choosing the right kind of stand-in, testing properties instead of examples, and measuring whether your tests would actually catch a bug.

## Seams: make the outside world replaceable

You can only control what you can replace. Compare two versions of a reminder function:

```python static
# Hard to test: reaches out to the real world from inside.
def send_reminder(appointment):
    if appointment.start - datetime.now() < timedelta(hours=24):
        twilio_client.messages.create(to=appointment.phone, body="See you tomorrow!")

# Easy to test: the clock and the sender come in as arguments.
def send_reminder(appointment, now, sms):
    if appointment.start - now < timedelta(hours=24):
        sms.send(appointment.phone, "See you tomorrow!")
```

The second version has **seams**: places where a test can plug in something else. Production passes `datetime.now(timezone.utc)` and the real SMS client; tests pass a fixed time and a stand-in that records messages. This is **dependency injection**, and it's most of the battle. It doesn't need a framework: function arguments and constructor parameters are enough. A `Protocol` (see [Type hints and clean code](/learn/professional-python/type-hints-and-clean-code)) can describe what a stand-in must provide.

## Test doubles

A **test double** is anything that stands in for a real collaborator in a test, the way a stunt double stands in for an actor. The names below are the standard vocabulary (from Gerard Meszaros's *xUnit Test Patterns*), and choosing the right one matters more than the name:

| Double | What it does | Use it when |
| --- | --- | --- |
| **Dummy** | Fills a parameter and is never used | The code needs an argument the test doesn't care about |
| **Stub** | Returns canned answers | The code needs *input* from a collaborator: "the calendar says Monday is a holiday" |
| **Spy** | Records how it was called | You need to check what the code *sent*: "one SMS, to this number" |
| **Mock** | A spy with expectations checked at the end | Same as a spy; `unittest.mock` makes these |
| **Fake** | A working, simplified implementation | The collaborator has behaviour and state: an in-memory database, a fake payment gateway |

```python
from datetime import date

class StubHolidays:
    """A stub: canned answers to the question the code asks."""
    def __init__(self, holidays):
        self.holidays = set(holidays)
    def is_holiday(self, day):
        return day in self.holidays

class RecordingSms:
    """A spy: remembers every message instead of sending it."""
    def __init__(self):
        self.sent = []
    def send(self, phone, text):
        self.sent.append((phone, text))

class FakeDiary:
    """A fake: a real, working diary, kept in a dict instead of a database."""
    def __init__(self):
        self.slots = {}
    def book(self, day, patient):
        if day in self.slots:
            raise ValueError(f"{day} is already booked")
        self.slots[day] = patient

def book_and_confirm(day, patient, phone, holidays, diary, sms):
    if day.weekday() >= 5 or holidays.is_holiday(day):
        raise ValueError(f"the clinic is closed on {day}")
    diary.book(day, patient)
    sms.send(phone, f"Booked: {patient} on {day:%a %d %b}")

holidays, diary, sms = StubHolidays([date(2026, 12, 25)]), FakeDiary(), RecordingSms()
book_and_confirm(date(2026, 12, 23), "R. Okafor", "+447700900123", holidays, diary, sms)
for day in (date(2026, 12, 25), date(2026, 12, 23)):
    try:
        book_and_confirm(day, "J. Lim", "+447700900456", holidays, diary, sms)
    except ValueError as error:
        print("refused:", error)
print(diary.slots)
print(sms.sent)
```

Three hand-written classes, ten lines each, and the test controls everything: holidays, what's already booked, and what was sent. Hand-written doubles like these are often clearer than mocks, and they keep working when the code under test is refactored.

## unittest.mock

The standard library's `unittest.mock` builds spies and stubs on the fly. A `Mock` accepts any attribute or call, records everything, and returns whatever you configure:

```python
from unittest.mock import Mock, call

sms = Mock()
sms.send.return_value = "msg-001"                 # a stub answer
print(sms.send("+447700900123", "Hello"))         # records the call, returns the canned value
sms.send("+447700900456", "Hi")

sms.send.assert_called_with("+447700900456", "Hi")    # the most recent call
print(sms.send.call_count, sms.send.call_args_list)
assert sms.send.call_args_list == [call("+447700900123", "Hello"), call("+447700900456", "Hi")]

gateway = Mock()
gateway.charge.side_effect = [ConnectionError("timeout"), "ch_123"]   # fail once, then succeed
for attempt in (1, 2):
    try:
        print("attempt", attempt, "->", gateway.charge("card_1", 4500))
    except ConnectionError as error:
        print("attempt", attempt, "-> raised", error)
```

- `return_value` sets what a call returns; `side_effect` can be an exception to raise, a list of results (one per call), or a function to call.
- `assert_called_once_with`, `assert_called_with`, `assert_not_called` and `call_args_list` check what happened.

A plain `Mock` has a dangerous habit: it accepts *anything*. Misspell a method, or call one with the wrong arguments, and the mock happily records it, so the test passes while the real code would crash. `create_autospec` builds a mock that copies the real class's methods and signatures:

```python
from unittest.mock import Mock, create_autospec

class PaymentGateway:
    def charge(self, card_token, amount_pence, idempotency_key):
        raise NotImplementedError("talks to the real payment provider")

loose = Mock()
loose.chrage("card_1", 4500)                 # a typo, silently accepted
print("loose mock accepted the typo")

strict = create_autospec(PaymentGateway, instance=True)
for attempt in (lambda: strict.chrage("card_1", 4500), lambda: strict.charge("card_1", 4500)):
    try:
        attempt()
    except (AttributeError, TypeError) as error:
        print(type(error).__name__ + ":", error)
```

Use `create_autospec` (or `Mock(spec=PaymentGateway)` for attributes only) whenever you mock a real class. Python 3.12 and later also raise an error for misspelt assertions like `mock.assret_called_once()`, which older versions silently "passed".

## Patching: replace it where it's used

Sometimes you can't inject a dependency, because the code imports it directly. `unittest.mock.patch` temporarily replaces a name in a module for the duration of a test. The rule everyone gets wrong once: **patch the name where it is looked up, not where it's defined.**

```python
import os
import sys
from unittest.mock import patch

if os.getcwd() not in sys.path:
    sys.path.insert(0, os.getcwd())       # make files in this folder importable, as they are for a script

with open("sms.py", "w", encoding="utf-8") as f:
    f.write("def send(phone, text):\n    raise RuntimeError('sent a REAL text message!')\n")
with open("reminders.py", "w", encoding="utf-8") as f:
    f.write("from sms import send\n\ndef remind(phone):\n    send(phone, 'Your appointment is tomorrow')\n    return 'sent'\n")
for name in ("sms", "reminders"):
    sys.modules.pop(name, None)             # forget any old copies of these modules
import reminders

with patch("sms.send") as fake_send:        # wrong: reminders already has its own name 'send'
    try:
        reminders.remind("+447700900123")
    except RuntimeError as error:
        print("patched sms.send:", error)

with patch("reminders.send") as fake_send:  # right: the name the code under test actually uses
    print("patched reminders.send:", reminders.remind("+447700900123"))
    fake_send.assert_called_once_with("+447700900123", "Your appointment is tomorrow")
```

`from sms import send` copies a reference to the function into `reminders`' own namespace when the module is imported. Patching `sms.send` afterwards changes `sms`, not the copy. If `reminders` had done `import sms` and called `sms.send(...)`, then patching `sms.send` would work, because the lookup happens at call time.

## pytest's monkeypatch

pytest has a simpler tool, the `monkeypatch` fixture, for the same job: `monkeypatch.setattr(obj, "name", value)`, `monkeypatch.setenv("NAME", "value")`, `monkeypatch.delenv(...)` and `monkeypatch.chdir(path)`. Everything is undone automatically when the test ends, even if it fails:

```python
import sys
import pytest

with open("settings.py", "w", encoding="utf-8") as f:
    f.write('''import os

def sms_enabled():
    return os.environ.get("CLINIC_SMS_ENABLED", "false").lower() == "true"
''')

with open("test_settings.py", "w", encoding="utf-8") as f:
    f.write('''import settings

def test_sms_off_by_default(monkeypatch):
    monkeypatch.delenv("CLINIC_SMS_ENABLED", raising=False)
    assert settings.sms_enabled() is False

def test_sms_on_when_configured(monkeypatch):
    monkeypatch.setenv("CLINIC_SMS_ENABLED", "TRUE")
    assert settings.sms_enabled() is True

def test_replace_a_function(monkeypatch):
    monkeypatch.setattr(settings, "sms_enabled", lambda: "patched")
    assert settings.sms_enabled() == "patched"
''')

sys.modules.pop("settings", None)
exit_code = pytest.main(["-q", "--capture=sys", "-p", "no:cacheprovider", "test_settings.py"])
print("exit code:", int(exit_code))
```

Patching (with either tool) is the fallback, not the first choice. If you find yourself patching five things to test one function, the function needs seams.

## Controlling time and randomness

Code that reads the clock or draws random numbers gives different results on every run, which makes tests either flaky or impossible. Inject both:

- **Time**: pass a `now` value, or a `clock` function you can call (`clock()` returning an aware `datetime`). In tests, use a fake clock you can move forward.
- **Randomness**: pass a `random.Random` instance (`rng=random.Random(42)` in tests, `random.Random()` in production), never call the module-level `random.random()` deep inside your code.

```python
import random
from datetime import datetime, timedelta, timezone

class FakeClock:
    """A clock that only moves when the test says so."""
    def __init__(self, start):
        self.now = start
    def __call__(self):
        return self.now
    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)

class HoldingSlot:
    """A slot held in a basket for 10 minutes while the patient pays."""
    def __init__(self, clock, rng):
        self.clock = clock
        self.reference = "H-" + "".join(rng.choices("ABCDEFGHJKMNPQRSTUVWXYZ23456789", k=6))
        self.expires = clock() + timedelta(minutes=10)
    def is_held(self):
        return self.clock() < self.expires

clock = FakeClock(datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc))
hold = HoldingSlot(clock, random.Random(7))
print(hold.reference, hold.is_held())
clock.advance(minutes=9, seconds=59)
print("after 9:59 ->", hold.is_held())
clock.advance(seconds=1)
print("after 10:00 ->", hold.is_held())
print("same seed, same reference:", HoldingSlot(clock, random.Random(7)).reference == hold.reference)
```

The test checked the exact boundary (9:59 held, 10:00 released) in microseconds, with no `sleep`. Libraries such as time-machine and freezegun can also freeze the clock by patching `datetime` globally; they're handy for code you can't change, but an injected clock is clearer and works everywhere.

## Property-based testing

Example-based tests check the cases you thought of. Bugs live in the cases you didn't. **Property-based testing** turns it round: describe something that must be true for *every* input, then generate hundreds of random inputs and check it. Useful kinds of property:

- **Invariants**: the output is sorted; no two booked slots overlap; money in equals money out.
- **Round trips**: `parse(format(x)) == x`; `decrypt(encrypt(m)) == m`.
- **A reference model**: a slow, obviously correct version gives the same answer as the fast one.
- **Idempotence**: doing it twice equals doing it once (`merge(merge(x)) == merge(x)`, or a sync job run twice sends no duplicate messages).

Here's a function that merges a clinician's booked time ranges (minutes since midnight) into blocks, with a subtle bug, and a hand-rolled property check that finds it, then **shrinks** the failing input to a minimal example:

```python
import random

def merge_slots(slots):
    """Merge overlapping or touching (start, end) ranges. Has a bug."""
    merged = []
    for start, end in sorted(slots):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], end)          # bug: should be max(merged[-1][1], end)
        else:
            merged.append((start, end))
    return merged

def minutes(slots):
    return {m for start, end in slots for m in range(start, end)}

def holds(slots):
    """The properties: same minutes covered, and the blocks are sorted and separate."""
    out = merge_slots(slots)
    separate = all(a_end < b_start for (_, a_end), (b_start, _) in zip(out, out[1:]))
    return minutes(out) == minutes(slots) and separate

def random_slots(rng):
    slots = []
    for _ in range(rng.randint(0, 6)):
        start = rng.randrange(0, 600, 15)
        slots.append((start, start + rng.choice([15, 30, 45, 60, 120])))
    return slots

def shrink(slots):
    """Remove ranges one at a time while the property still fails, to find a minimal example."""
    changed = True
    while changed:
        changed = False
        for i in range(len(slots)):
            smaller = slots[:i] + slots[i + 1:]
            if not holds(smaller):
                slots, changed = smaller, True
                break
    return slots

rng = random.Random(2026)
for trial in range(1, 501):
    slots = random_slots(rng)
    if not holds(slots):
        print(f"trial {trial} failed with {len(slots)} slots: {slots}")
        smallest = shrink(slots)
        print("shrunk to:", smallest, "->", merge_slots(smallest))
        break
else:
    print("no counterexample in 500 trials")
```

The minimal example is two ranges where the second lies entirely inside the first: the merge shortens the block and loses booked minutes. Nobody writes that example by hand, and the random search found it within a few trials. A fixed seed makes the search reproducible; in CI, many teams also run with a fresh seed each time and print it on failure.

The [Hypothesis](https://hypothesis.readthedocs.io/) library does all of this properly: strategies to generate structured data, much better shrinking, and a database of past failures that are retried first. It isn't available in this course's runner, so here's what the same test looks like with it (run it locally after `uv add --dev hypothesis`):

```python static
from hypothesis import given, strategies as st

slot = st.tuples(st.integers(0, 600), st.integers(15, 120)).map(lambda s: (s[0], s[0] + s[1]))

@given(st.lists(slot, max_size=8))
def test_merge_keeps_minutes_and_separates_blocks(slots):
    out = merge_slots(slots)
    assert minutes(out) == minutes(slots)
    assert all(a_end < b_start for (_, a_end), (b_start, _) in zip(out, out[1:]))
```

## Coverage, and why it isn't enough

**Coverage** measures which lines (and, with branch coverage, which sides of each `if`) your tests executed. coverage.py is the standard tool, usually through the pytest-cov plugin:

```bash
uv add --dev pytest-cov
uv run pytest --cov=clinic --cov-branch --cov-report=term-missing
```

The report lists the lines never run. That's valuable: code no test runs is code no test checks. But high coverage proves much less than it seems, because *running* a line isn't *checking* it. This cell measures line coverage by hand, with Python's tracing hook:

```python
import sys

source = '''def delivery_pence(basket_pence, express):
    if basket_pence >= 5000:
        cost = 0
    else:
        cost = 399
    if express:
        cost += 500
    return cost
'''
namespace = {}
exec(compile(source, "delivery.py", "exec"), namespace)
delivery_pence = namespace["delivery_pence"]

executed = set()
def tracer(frame, event, arg):
    if frame.f_code.co_filename == "delivery.py" and event == "line":
        executed.add(frame.f_lineno)
    return tracer

sys.settrace(tracer)
try:
    assert delivery_pence(8000, False) == 0          # free delivery
    assert delivery_pence(1000, True) == 899         # paid, plus express
finally:
    sys.settrace(None)

statements = {line for _, _, line in delivery_pence.__code__.co_lines() if line and line > 1}
print(f"line coverage: {len(executed & statements)}/{len(statements)} statements, missed: {sorted(statements - executed)}")
```

100% line coverage from two tests, yet the most important rule, the £50.00 threshold, was never tested at its boundary. Change `>=` to `>` and both tests still pass, while every customer spending exactly £50 is charged £3.99. Coverage shows what you *didn't* test; it can't show that what you ran was checked.

## Mutation testing: testing your tests

**Mutation testing** answers the real question: "if the code had a bug, would my tests notice?" A tool makes many small changes to your code (**mutants**): `>=` to `>`, `+` to `-`, `True` to `False`, a constant to another value. It runs your tests against each mutant. Tests that fail have **killed** the mutant; a mutant that **survives** points at behaviour no test pins down. [Testing with pytest](/learn/professional-python/testing-with-pytest) had you write tests that catch hand-made broken versions; mutation tools make the broken versions automatically. Here's a tiny one:

```python
source = '''def delivery_pence(basket_pence, express):
    if basket_pence >= 5000:
        cost = 0
    else:
        cost = 399
    if express:
        cost += 500
    return cost
'''

def weak_tests(f):
    assert f(8000, False) == 0
    assert f(1000, True) == 899

def strong_tests(f):
    weak_tests(f)
    assert f(5000, False) == 0            # exactly on the threshold
    assert f(4999, False) == 399          # just under it
    assert f(5000, True) == 500           # express on a free-delivery basket

swaps = [(">=", ">"), (">=", "<="), ("399", "400"), ("+= 500", "-= 500"), ("cost = 0", "cost = 1")]

def mutants():
    for old, new in swaps:
        namespace = {}
        exec(source.replace(old, new, 1), namespace)
        yield f"{old!r} -> {new!r}", namespace["delivery_pence"]

for suite in (weak_tests, strong_tests):
    survivors = []
    for name, mutant in mutants():
        try:
            suite(mutant)
            survivors.append(name)        # the tests passed on broken code
        except AssertionError:
            pass
    print(f"{suite.__name__}: {len(swaps) - len(survivors)}/{len(swaps)} killed; survivors: {survivors}")
```

The weak suite has 100% line coverage and lets a boundary bug through; three boundary tests kill every mutant. For Python projects, [mutmut](https://github.com/boxed/mutmut) and cosmic-ray do this across a whole code base. Mutation runs are slow (the test suite runs once per mutant), so teams run them on the most important modules (billing, permissions, calculations) or on changed files, rather than on every commit.

## Flaky tests

A **flaky** test passes and fails on the same code. Pressing "re-run" until it goes green teaches the team to ignore red, and then real failures get ignored too. The usual causes, and the fixes:

| Cause | Fix |
| --- | --- |
| The real clock or date (fails at midnight, at weekends, on 29 February, when the clocks change) | Inject a clock; test the edge dates on purpose |
| Unseeded randomness | Inject a seeded `random.Random`; print the seed when a test fails |
| Real network, real APIs, real time limits | Fake the transport (as in [Calling APIs and web scraping](/learn/professional-python/calling-apis-and-web-scraping)); keep a few separate, clearly labelled integration tests |
| `sleep` to "wait for" something to finish | Wait for the event itself (await the task, poll with a deadline) |
| Tests that depend on each other's leftovers: a shared database row, a module-level list, a file | Fresh state per test (fixtures, `tmp_path`); find order dependence by shuffling the order with the pytest-randomly plugin |
| Set or dict ordering of strings across runs, float rounding | Compare sorted values; use `pytest.approx` |
| Concurrency races | Control the interleaving, as in [Threads, processes and the GIL](/learn/professional-python/threads-processes-and-the-gil) |

When a flaky test appears, quarantine it (mark it and track it as a bug) and fix the cause. Plugins that re-run failures automatically (pytest-rerunfailures) hide the problem; use them, if at all, as a stopgap with a ticket attached.

## What not to mock

Mocks are powerful, and over-using them produces exactly the 40-tests-break-on-refactor problem from the start of the lesson. Rules of thumb:

- **Don't mock the code under test**, or its private helpers. Test through its public interface, and let its internals change freely.
- **Don't mock values.** Dataclasses, dicts, `Decimal`s and `datetime`s are cheap to create for real.
- **Mock roles, not types you don't own.** Instead of mocking the vendor SDK's twelve methods, wrap it in a small class of your own (`SmsSender.send(phone, text)`), use that everywhere, and fake *your* class in tests. One small integration test checks the wrapper against the real SDK.
- **Prefer fakes for things with state.** A fake repository or an in-memory SQLite database catches far more bugs than a mock returning canned rows. For the real database engine, run integration tests against a real instance (the backend phase uses Testcontainers for this).
- **Assert on outcomes, not call sequences.** "The patient got one reminder" survives refactoring; "`_build_message` was called before `_lookup_phone`" doesn't.
- **Mock at the boundary of your system**: network, clock, randomness, email, payments, file system when needed. Everything inside the boundary should run for real.

## Worked case: subscription renewals

A software-as-a-service company bills customers monthly. Each night a job finds subscriptions due for renewal, charges each card through a payment gateway and emails a receipt. Its rules: charge only subscriptions whose renewal time has passed; never charge the same subscription twice for the same period, even if the job runs twice or crashes halfway; on a declined card, mark the subscription `past_due` and email the customer; move the next renewal date on by one month.

```python
from dataclasses import dataclass, field
from datetime import datetime, timezone
from unittest.mock import create_autospec

class CardDeclined(Exception):
    pass

@dataclass
class Subscription:
    id: str
    card: str
    price_pence: int
    renews_at: datetime
    status: str = "active"
    periods_paid: list = field(default_factory=list)

def add_month(when):
    year, month = (when.year + 1, 1) if when.month == 12 else (when.year, when.month + 1)
    return when.replace(year=year, month=month, day=min(when.day, 28))

class Mailer:                                       # our own small interface, faked in tests
    def receipt(self, subscription_id, amount_pence): ...
    def card_declined(self, subscription_id): ...

def renew_due(subscriptions, clock, gateway, mailer):
    now = clock()
    for sub in subscriptions:
        if sub.status != "active" or sub.renews_at > now:
            continue
        period = sub.renews_at.strftime("%Y-%m")
        key = f"{sub.id}:{period}"                  # same key on a re-run: the gateway won't charge twice
        try:
            gateway.charge(sub.card, sub.price_pence, idempotency_key=key)
        except CardDeclined:
            sub.status = "past_due"
            mailer.card_declined(sub.id)
            continue
        sub.periods_paid.append(period)
        sub.renews_at = add_month(sub.renews_at)
        mailer.receipt(sub.id, sub.price_pence)

class FakeGateway:
    """A fake: remembers charges by idempotency key, declines listed cards."""
    def __init__(self, declined=()):
        self.declined, self.charges = set(declined), {}
    def charge(self, card, amount_pence, idempotency_key):
        if card in self.declined:
            raise CardDeclined(card)
        return self.charges.setdefault(idempotency_key, (card, amount_pence))

# --- the tests ---
def at(day, hour=2):
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc)

def make_world():
    subs = [Subscription("sub_1", "card_ok", 1200, at(22)),
            Subscription("sub_2", "card_bad", 4900, at(22)),
            Subscription("sub_3", "card_ok", 990, at(24))]          # not due yet
    return subs, FakeGateway(declined={"card_bad"}), create_autospec(Mailer, instance=True)

def test_charges_only_due_subscriptions():
    subs, gateway, mailer = make_world()
    renew_due(subs, lambda: at(23), gateway, mailer)
    assert gateway.charges == {"sub_1:2026-12": ("card_ok", 1200)}
    assert subs[0].renews_at == datetime(2027, 1, 22, 2, tzinfo=timezone.utc)
    mailer.receipt.assert_called_once_with("sub_1", 1200)

def test_declined_card_is_past_due_and_emailed():
    subs, gateway, mailer = make_world()
    renew_due(subs, lambda: at(23), gateway, mailer)
    assert subs[1].status == "past_due"
    mailer.card_declined.assert_called_once_with("sub_2")

def test_running_twice_never_charges_twice():
    subs, gateway, mailer = make_world()
    for _ in range(2):
        renew_due(subs, lambda: at(23), gateway, mailer)
    assert len(gateway.charges) == 1 and subs[0].periods_paid == ["2026-12"]

def test_crash_and_rerun_charges_each_period_once():
    """Property: whatever point a run crashes at, re-running charges each period exactly once."""
    for crash_after in range(4):
        subs, gateway, mailer = make_world()
        subs[2].renews_at = at(22)
        calls = 0
        def crashing_receipt(*args):
            nonlocal calls
            calls += 1
            if calls == crash_after:
                raise RuntimeError("email server down")
        mailer.receipt.side_effect = crashing_receipt
        try:
            renew_due(subs, lambda: at(23), gateway, mailer)
        except RuntimeError:
            pass
        mailer.receipt.side_effect = None
        renew_due(subs, lambda: at(23), gateway, mailer)
        assert sorted(gateway.charges) == ["sub_1:2026-12", "sub_3:2026-12"], (crash_after, gateway.charges)

for test in (test_charges_only_due_subscriptions, test_declined_card_is_past_due_and_emailed,
             test_running_twice_never_charges_twice, test_crash_and_rerun_charges_each_period_once):
    test()
    print("passed:", test.__name__)
```

What made this testable, and what the tests chose to check:

- **The clock is a function** passed in (`lambda: at(23)`), so "due" and "not due yet" are tested without waiting for midnight.
- **The gateway is a fake with real behaviour**: it remembers idempotency keys. That's what lets the "run twice" and "crash halfway" tests mean something; a mock returning `"ok"` would pass them whatever the code did.
- **The mailer is an autospec mock**, because the tests care what was *sent* (a spy's job), and the autospec catches misspelt methods.
- **The crash test is a small property**: for every possible crash point, a re-run charges each period exactly once. It found nothing here, but it would catch someone moving `periods_paid.append` and the date update above the charge, or generating a fresh idempotency key per run.
- **Nothing mocks `renew_due`'s internals**, so it can be refactored freely.

## How it's done at work

- **A test pyramid**: many fast unit tests with fakes, fewer integration tests against real databases and services in containers, a handful of end-to-end tests. Most of the confidence per second comes from the bottom.
- **Fakes live next to the real implementations** (`clinic/payments/fake.py` beside `clinic/payments/stripe.py`) and are tested against the same contract tests, so the fake can't drift from reality.
- **CI runs the suite on every pull request**, with coverage reported (often a floor such as 80% on changed lines, not a target to game), random test order, and a fixed or printed seed.
- **Property-based tests guard the core logic** (money, scheduling, parsing), and mutation testing is run on those modules periodically.
- **Reviewers look for** tests that mock the code under test, assertions on internal calls, plain `Mock()` where `create_autospec` belongs, patches in the wrong module, real clocks, `sleep` in tests, tests that can't fail, and missing boundary cases.

## Common mistakes

- **Patching where it's defined** instead of where it's used.
- **Plain `Mock` for a real class**, which accepts typos and wrong arguments.
- **Mocking so much that the test only checks the mocks.**
- **Testing implementation, not behaviour**, so every refactor breaks tests.
- **`datetime.now()` and `random` deep inside logic**, making tests depend on the day and the luck.
- **Treating coverage as the goal.** 100% coverage with weak assertions catches little.
- **Re-running flaky tests until they pass** instead of fixing the cause.

## Practice

:::exercise test-fake-gateway Write a fake payment gateway
An online shop's checkout code talks to a payment provider. Write `FakeGateway`, a fake with enough real behaviour that tests of the checkout mean something:

- `FakeGateway(declined_cards=())` starts with no charges.
- `charge(card, amount_pence, idempotency_key)` returns a charge id: `"ch_1"` for the first charge, `"ch_2"` for the next, and so on.
  - `amount_pence` must be a positive `int`, otherwise raise `ValueError`.
  - A card in `declined_cards` raises `CardDeclined`, and nothing is charged.
  - A repeated `idempotency_key` with the same card and amount returns the **original** charge id and charges nothing new. The same key with a different card or amount raises `ValueError` (real providers reject that too).
- `refund(charge_id, amount_pence)`: an unknown charge id raises `KeyError`; refunds for one charge may not add up to more than it charged (`ValueError`).
- `balance_pence()` returns everything charged minus everything refunded.

The tests use your fake to test a provided `checkout` function, and also check the fake directly.

@@starter
class CardDeclined(Exception):
    pass

class FakeGateway:
    def __init__(self, declined_cards=()):
        pass

    def charge(self, card, amount_pence, idempotency_key):
        raise NotImplementedError

    def refund(self, charge_id, amount_pence):
        raise NotImplementedError

    def balance_pence(self):
        raise NotImplementedError

@@solution
class CardDeclined(Exception):
    pass

class FakeGateway:
    def __init__(self, declined_cards=()):
        self.declined = set(declined_cards)
        self.charges = {}         # charge id -> (card, amount_pence)
        self.by_key = {}          # idempotency key -> charge id
        self.refunded = {}        # charge id -> pence refunded so far

    def charge(self, card, amount_pence, idempotency_key):
        if not isinstance(amount_pence, int) or isinstance(amount_pence, bool) or amount_pence <= 0:
            raise ValueError(f"amount must be a positive whole number of pence, got {amount_pence!r}")
        if idempotency_key in self.by_key:
            charge_id = self.by_key[idempotency_key]
            if self.charges[charge_id] != (card, amount_pence):
                raise ValueError(f"idempotency key {idempotency_key!r} reused with different details")
            return charge_id
        if card in self.declined:
            raise CardDeclined(card)
        charge_id = f"ch_{len(self.charges) + 1}"
        self.charges[charge_id] = (card, amount_pence)
        self.by_key[idempotency_key] = charge_id
        return charge_id

    def refund(self, charge_id, amount_pence):
        _, charged = self.charges[charge_id]
        already = self.refunded.get(charge_id, 0)
        if already + amount_pence > charged:
            raise ValueError(f"can't refund {amount_pence}: only {charged - already} left on {charge_id}")
        self.refunded[charge_id] = already + amount_pence

    def balance_pence(self):
        return sum(amount for _, amount in self.charges.values()) - sum(self.refunded.values())

@@tests
def checkout(gateway, order_id, card, basket_pence):
    """The code under test: charge once per order, even if the customer clicks Pay twice."""
    try:
        charge_id = gateway.charge(card, basket_pence, idempotency_key=f"order-{order_id}")
    except CardDeclined:
        return {"order": order_id, "status": "declined"}
    return {"order": order_id, "status": "paid", "charge": charge_id}

def raises(error, fn, *args):
    try:
        fn(*args)
    except error:
        return True
    return False

def test_charge_ids():
    """Charges get ids ch_1, ch_2, ... and add to the balance"""
    g = FakeGateway()
    assert g.charge("card_a", 1999, "k1") == "ch_1"
    assert g.charge("card_b", 500, "k2") == "ch_2"
    assert g.balance_pence() == 2499

def test_checkout_double_click():
    """Paying twice for the same order charges once"""
    g = FakeGateway()
    first = checkout(g, "A100", "card_a", 4500)
    second = checkout(g, "A100", "card_a", 4500)
    assert first == second == {"order": "A100", "status": "paid", "charge": "ch_1"}, f"{first} / {second}"
    assert g.balance_pence() == 4500, f"balance {g.balance_pence()}: the second click charged again"

def test_key_reused_with_different_details():
    """The same idempotency key with a different amount raises ValueError"""
    g = FakeGateway()
    g.charge("card_a", 1000, "order-7")
    assert raises(ValueError, g.charge, "card_a", 2000, "order-7"), "reusing a key for a different charge should raise ValueError"

def test_declined():
    """A declined card raises CardDeclined and charges nothing"""
    g = FakeGateway(declined_cards={"card_stolen"})
    assert checkout(g, "B200", "card_stolen", 3000) == {"order": "B200", "status": "declined"}
    assert g.balance_pence() == 0
    assert g.charge("card_ok", 100, "k") == "ch_1", "a declined attempt shouldn't use up a charge id"

def test_invalid_amounts():
    """Zero, negative, float and bool amounts raise ValueError"""
    g = FakeGateway()
    for bad in (0, -50, 19.99, True):
        assert raises(ValueError, g.charge, "card_a", bad, f"k{bad}"), f"amount {bad!r} should raise ValueError"

def test_refunds():
    """Refunds reduce the balance, can be partial, and can't exceed the charge"""
    g = FakeGateway()
    cid = g.charge("card_a", 5000, "k1")
    g.refund(cid, 2000)
    g.refund(cid, 3000)
    assert g.balance_pence() == 0
    assert raises(ValueError, g.refund, cid, 1), "refunding more than was charged should raise ValueError"
    assert raises(KeyError, g.refund, "ch_999", 100), "an unknown charge id should raise KeyError"

@@hint
Keep three dicts: charge id to `(card, amount)`, idempotency key to charge id, and charge id to the amount refunded so far.

@@hint
Check the idempotency key **before** the declined list and before creating a new id. `isinstance(True, int)` is `True` in Python, so reject bools separately.
:::

:::exercise test-mock-overdue Test with a mock sender
A property-management company texts tenants whose rent invoices are overdue. `notify_overdue` is written for you:

```python static
def notify_overdue(invoices, sender, today):
    sent = 0
    for inv in invoices:
        if not inv["paid"] and inv["due"] < today:
            sender.send(inv["phone"], f"Invoice {inv['id']} for £{inv['amount_pence'] / 100:.2f} is overdue")
            sent += 1
    return sent
```

Write **at least three** tests (functions named `test_...`) that use `unittest.mock.Mock` as the `sender`. They must pass on the correct code and catch four hidden broken versions:

- one that also texts tenants who have already paid,
- one that treats an invoice due **today** as overdue,
- one that sends the amount in pence instead of pounds (`for £125000` instead of `for £1250.00`),
- one that returns the number of invoices instead of the number of texts sent.

@@starter
from datetime import date
from unittest.mock import Mock, call

def notify_overdue(invoices, sender, today):
    sent = 0
    for inv in invoices:
        if not inv["paid"] and inv["due"] < today:
            sender.send(inv["phone"], f"Invoice {inv['id']} for £{inv['amount_pence'] / 100:.2f} is overdue")
            sent += 1
    return sent

# Write your tests below. For example:
# def test_nothing_overdue():
#     sender = Mock()
#     ...

@@solution
from datetime import date
from unittest.mock import Mock, call

def notify_overdue(invoices, sender, today):
    sent = 0
    for inv in invoices:
        if not inv["paid"] and inv["due"] < today:
            sender.send(inv["phone"], f"Invoice {inv['id']} for £{inv['amount_pence'] / 100:.2f} is overdue")
            sent += 1
    return sent

TODAY = date(2026, 12, 23)

def invoice(id, due, paid=False, amount_pence=125000, phone="+447700900001"):
    return {"id": id, "due": due, "paid": paid, "amount_pence": amount_pence, "phone": phone}

def test_texts_an_overdue_tenant_with_the_amount_in_pounds():
    sender = Mock()
    count = notify_overdue([invoice("INV-1", date(2026, 12, 1))], sender, TODAY)
    sender.send.assert_called_once_with("+447700900001", "Invoice INV-1 for £1250.00 is overdue")
    assert count == 1

def test_skips_paid_invoices_and_counts_only_texts_sent():
    sender = Mock()
    invoices = [invoice("INV-1", date(2026, 12, 1), paid=True), invoice("INV-2", date(2026, 12, 2))]
    assert notify_overdue(invoices, sender, TODAY) == 1
    assert sender.send.call_count == 1

def test_due_today_is_not_overdue():
    sender = Mock()
    assert notify_overdue([invoice("INV-3", TODAY)], sender, TODAY) == 0
    sender.send.assert_not_called()

@@tests
def correct(invoices, sender, today):
    sent = 0
    for inv in invoices:
        if not inv["paid"] and inv["due"] < today:
            sender.send(inv["phone"], f"Invoice {inv['id']} for £{inv['amount_pence'] / 100:.2f} is overdue")
            sent += 1
    return sent

def texts_paid(invoices, sender, today):
    sent = 0
    for inv in invoices:
        if inv["due"] < today:
            sender.send(inv["phone"], f"Invoice {inv['id']} for £{inv['amount_pence'] / 100:.2f} is overdue")
            sent += 1
    return sent

def due_today_counts(invoices, sender, today):
    sent = 0
    for inv in invoices:
        if not inv["paid"] and inv["due"] <= today:
            sender.send(inv["phone"], f"Invoice {inv['id']} for £{inv['amount_pence'] / 100:.2f} is overdue")
            sent += 1
    return sent

def pence_in_message(invoices, sender, today):
    sent = 0
    for inv in invoices:
        if not inv["paid"] and inv["due"] < today:
            sender.send(inv["phone"], f"Invoice {inv['id']} for £{inv['amount_pence']} is overdue")
            sent += 1
    return sent

def counts_invoices(invoices, sender, today):
    correct(invoices, sender, today)
    return len(invoices)

def learner_tests():
    return [f for name, f in globals().items()
            if name.startswith("test_") and callable(f) and getattr(f, "__code__", None)
            and f.__code__.co_filename == "main.py"]

def failures(impl):
    count = 0
    for t in learner_tests():
        t.__globals__["notify_overdue"] = impl
        try:
            t()
        except BaseException:
            count += 1
    for t in learner_tests():
        t.__globals__["notify_overdue"] = correct
    return count

def test_enough_tests():
    """You wrote at least 3 tests that use Mock"""
    assert len(learner_tests()) >= 3, f"found {len(learner_tests())} test functions"
    assert "Mock(" in source, "use unittest.mock.Mock() as the sender"

def test_pass_on_correct_code():
    """Your tests pass on the correct code"""
    assert failures(correct) == 0, "some of your tests fail on the correct notify_overdue"

def test_catches_texting_paid_tenants():
    """Catches the version that texts tenants who have paid"""
    assert failures(texts_paid) > 0, "include a paid, past-due invoice and check no text is sent for it"

def test_catches_due_today():
    """Catches the version that treats 'due today' as overdue"""
    assert failures(due_today_counts) > 0, "include an invoice due exactly today"

def test_catches_message_in_pence():
    """Catches the version that puts pence in the message"""
    assert failures(pence_in_message) > 0, "check the exact message with assert_called_once_with or call_args"

def test_catches_wrong_count():
    """Catches the version that returns the number of invoices"""
    assert failures(counts_invoices) > 0, "check the return value when some invoices are not overdue"

@@hint
`sender = Mock()`, call `notify_overdue(..., sender, today)`, then `sender.send.assert_called_once_with(phone, "Invoice INV-1 for £1250.00 is overdue")` or `sender.send.assert_not_called()`.

@@hint
Use dates from `datetime.date`: an invoice due today, one due last week but paid, and one due last week and unpaid cover most of it. Check the return value too.
:::

:::exercise test-property-merge Hunt bugs with properties
A clinic's diary merges each clinician's booked time ranges into blocks. Ranges are `(start, end)` tuples of whole minutes since midnight with `start < end`. Write `find_counterexample(merge, trials=300, seed=0)`, a hand-rolled property-based tester. It should:

- make a `random.Random(seed)` and generate `trials` random lists of ranges (0 to 8 ranges each is plenty),
- for each list, call `merge` on a **copy** and check these properties:
  1. the output covers exactly the same minutes as the input,
  2. the output blocks are in order and separate: each block's end is **less than** the next block's start (touching blocks should have been merged),
  3. `merge` didn't change the list you gave it,
- return the first list that breaks a property, or `None` if every trial passes.

The tests give your function a correct `merge` (you must return `None`) and three buggy ones (you must return a list that really breaks a property).

@@starter
import random

def find_counterexample(merge, trials=300, seed=0):
    return None

@@solution
import random

def covered(ranges):
    return {m for start, end in ranges for m in range(start, end)}

def breaks_a_property(merge, ranges):
    given = list(ranges)
    out = merge(given)
    if given != ranges:
        return True
    if covered(out) != covered(ranges):
        return True
    return any(a_end >= b_start for (_, a_end), (b_start, _) in zip(out, out[1:]))

def find_counterexample(merge, trials=300, seed=0):
    rng = random.Random(seed)
    for _ in range(trials):
        ranges = []
        for _ in range(rng.randint(0, 8)):
            start = rng.randrange(8 * 60, 18 * 60, 15)
            ranges.append((start, start + rng.choice([15, 30, 45, 60, 90])))
        if breaks_a_property(merge, ranges):
            return ranges
    return None

@@tests
def good_merge(ranges):
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged

def loses_contained(ranges):
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged

def leaves_touching(ranges):
    merged = []
    for start, end in sorted(ranges):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged

def sorts_in_place(ranges):
    ranges.sort()
    return good_merge(ranges)

def really_breaks(merge, ranges):
    if not isinstance(ranges, list) or not all(isinstance(r, tuple) and len(r) == 2 and r[0] < r[1] for r in ranges):
        return False
    given = list(ranges)
    out = merge(given)
    minutes = lambda rs: {m for s, e in rs for m in range(s, e)}
    return (given != ranges or minutes(out) != minutes(ranges)
            or any(a_end >= b_start for (_, a_end), (b_start, _) in zip(out, out[1:])))

def check_finds(buggy, what):
    case = find_counterexample(buggy, trials=300, seed=0)
    assert case is not None, f"no counterexample found for the merge that {what}"
    assert really_breaks(buggy, list(case)), f"{case} doesn't break a property for the merge that {what}"

def test_correct_merge_passes():
    """A correct merge gives None"""
    assert find_counterexample(good_merge, trials=300, seed=0) is None

def test_finds_lost_minutes():
    """Finds the bug where a range inside another shortens the block"""
    check_finds(loses_contained, "loses minutes when one range is inside another")

def test_finds_touching_blocks():
    """Finds the bug where touching ranges aren't merged"""
    check_finds(leaves_touching, "leaves touching ranges like (540, 570) and (570, 600) separate")

def test_finds_mutated_input():
    """Finds the bug where merge sorts the caller's list in place"""
    check_finds(sorts_in_place, "changes the list it was given")

def test_reproducible():
    """The same seed gives the same counterexample"""
    assert find_counterexample(loses_contained, seed=3) == find_counterexample(loses_contained, seed=3)

@@hint
Generate starts on a 15-minute grid within a working day (`rng.randrange(480, 1080, 15)`) and short lengths, so overlaps, touches and containment are all common.

@@hint
For property 3, call `merge(list(ranges))` and then compare that copy with `ranges`: if they differ, merge changed its input. The minutes covered by a list are `{m for s, e in ranges for m in range(s, e)}`.
:::

:::exercise test-clinic-reminders A reminder job you can test
Write the clinic's reminder job so that it can be tested without a real clock or real texts. `send_due_reminders(appointments, clock, sms, sent)`:

- `appointments` is a list of dicts: `{"id": "APT-1", "phone": "+44...", "start": <aware datetime in UTC>, "cancelled": False}`,
- `clock()` returns the current time as an aware UTC `datetime` (never call `datetime.now()` yourself),
- `sms.send(phone, text)` sends a text; `sent` is a set of appointment ids already reminded, which you update,
- send one reminder for each appointment that isn't cancelled, isn't already in `sent`, and starts **after** now and **no more than 24 hours** after now,
- **quiet hours**: if it's 21:00 or later, or before 08:00, in UK time (`ZoneInfo("Europe/London")`), send nothing at all,
- the text is `f"Reminder: your appointment is at {local:%H:%M} on {local:%a %d %b}"`, where `local` is the start time in UK time,
- return the number of texts sent.

@@starter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

def send_due_reminders(appointments, clock, sms, sent):
    count = 0
    for appt in appointments:
        if appt["start"] - datetime.now() < timedelta(hours=24):
            sms.send(appt["phone"], "Reminder: your appointment is soon")
            count += 1
    return count

@@solution
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")

def send_due_reminders(appointments, clock, sms, sent):
    now = clock()
    local_now = now.astimezone(UK)
    if local_now.hour >= 21 or local_now.hour < 8:
        return 0
    count = 0
    for appt in appointments:
        if appt["cancelled"] or appt["id"] in sent:
            continue
        if not now < appt["start"] <= now + timedelta(hours=24):
            continue
        local = appt["start"].astimezone(UK)
        sms.send(appt["phone"], f"Reminder: your appointment is at {local:%H:%M} on {local:%a %d %b}")
        sent.add(appt["id"])
        count += 1
    return count

@@tests
import tzdata  # the time zone database (the browser loads it on demand)
from datetime import datetime, timedelta, timezone

class FakeClock:
    def __init__(self, now):
        self.now = now
    def __call__(self):
        return self.now

class RecordingSms:
    def __init__(self):
        self.sent = []
    def send(self, phone, text):
        self.sent.append((phone, text))

def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)

def appt(id, start, cancelled=False):
    return {"id": id, "phone": f"+4477009{id[-3:]}", "start": start, "cancelled": cancelled}

NOW = utc(2026, 12, 22, 10, 0)            # 10:00 in London (GMT in December)

def test_window():
    """Reminds appointments starting in the next 24 hours, and no others"""
    sms = RecordingSms()
    appts = [appt("APT-001", NOW + timedelta(hours=3)), appt("APT-002", NOW + timedelta(hours=24)),
             appt("APT-003", NOW + timedelta(hours=24, minutes=1)), appt("APT-004", NOW - timedelta(minutes=5))]
    count = send_due_reminders(appts, FakeClock(NOW), sms, set())
    phones = [p for p, _ in sms.sent]
    assert phones == ["+4477009001", "+4477009002"], f"texted {phones}"
    assert count == 2

def test_message_in_uk_time():
    """The message shows the start in UK time, including summer time"""
    sms = RecordingSms()
    send_due_reminders([appt("APT-010", NOW + timedelta(hours=5))], FakeClock(NOW), sms, set())
    assert sms.sent[0][1] == "Reminder: your appointment is at 15:00 on Tue 22 Dec", f"got {sms.sent[0][1]!r}"
    summer_now = utc(2026, 7, 1, 9, 0)    # 10:00 in London (BST, UTC+1)
    sms = RecordingSms()
    send_due_reminders([appt("APT-011", utc(2026, 7, 1, 13, 30))], FakeClock(summer_now), sms, set())
    assert sms.sent[0][1] == "Reminder: your appointment is at 14:30 on Wed 01 Jul", f"got {sms.sent[0][1]!r}"

def test_skips_cancelled_and_already_sent():
    """Cancelled appointments and ones already reminded get nothing; running twice sends once"""
    sms, sent = RecordingSms(), {"APT-021"}
    appts = [appt("APT-020", NOW + timedelta(hours=2), cancelled=True), appt("APT-021", NOW + timedelta(hours=2)),
             appt("APT-022", NOW + timedelta(hours=2))]
    assert send_due_reminders(appts, FakeClock(NOW), sms, sent) == 1
    assert send_due_reminders(appts, FakeClock(NOW + timedelta(minutes=30)), sms, sent) == 0
    assert [p for p, _ in sms.sent] == ["+4477009022"] and "APT-022" in sent

def test_quiet_hours_in_uk_time():
    """Nothing is sent from 21:00 to 08:00 UK time, which is an hour off UTC in summer"""
    soon = lambda now: [appt("APT-030", now + timedelta(hours=12))]
    for now, expected in [(utc(2026, 12, 22, 20, 59), 1), (utc(2026, 12, 22, 21, 0), 0),
                          (utc(2026, 12, 23, 7, 59), 0), (utc(2026, 12, 23, 8, 0), 1),
                          (utc(2026, 7, 1, 6, 30), 0), (utc(2026, 7, 1, 7, 0), 1), (utc(2026, 7, 1, 19, 59), 1),
                          (utc(2026, 7, 1, 20, 0), 0)]:
        sms = RecordingSms()
        got = send_due_reminders(soon(now), FakeClock(now), sms, set())
        assert got == expected, f"at {now:%d %b %H:%M} UTC sent {got}, expected {expected}"

def test_uses_the_clock():
    """Uses the clock it's given, not datetime.now()"""
    assert "datetime.now" not in source and "utcnow" not in source, "call clock() instead of datetime.now()"

@@hint
Start with `now = clock()` and `local_now = now.astimezone(ZoneInfo("Europe/London"))`. Return 0 straight away in quiet hours.

@@hint
The window test is `now < appt["start"] <= now + timedelta(hours=24)`. Add each id to `sent` after texting it.
:::

:::quiz testing-depth-quiz Quick check
? `reports.py` does `from mailer import send_email`. Which patch stops tests of `reports.build_and_send()` sending real email?
- [ ] `patch("mailer.send_email")`
- [x] `patch("reports.send_email")`
- [ ] Either works
> `from ... import` copies the name into `reports` at import time. Patch the name where the code under test looks it up.

? A test of an order service mocks the database, the pricing module, the tax calculator and three private helpers of the service itself. What's the main problem?
- [ ] It will run too slowly
- [x] It mostly tests the mocks: it will break on harmless refactors and miss real bugs between the parts
- [ ] Mocks can't be used for databases
> Mock at the system's boundary (network, clock, payments) and let your own code run for real. Use a fake or a real test database for persistence.

? A test of `is_business_hours()` fails every Saturday. What's the right fix?
- [ ] Skip the test at weekends
- [ ] Re-run it until it passes
- [x] Pass the current time in (or a clock), and test Saturday, Monday 08:59 and Monday 09:00 explicitly
> Hidden clock reads make tests depend on the calendar. Injecting time makes the edge cases testable on purpose.

? Your suite has 100% line coverage. What does that guarantee?
- [ ] That the tests would catch any bug
- [x] Only that every line ran at least once during the tests
- [ ] That every branch was tested
> Running a line isn't checking it. Mutation testing measures whether the tests would notice a change.

? Which is the best candidate for a property-based test?
- [x] A function that converts invoice amounts between currencies and back, which should round-trip to within a penny
- [ ] A function that returns the clinic's phone number
- [ ] A one-off migration script
> Round trips, invariants and comparisons with a reference implementation make strong properties. Constants and one-off code don't.

? A gateway mock returns `"ok"` for every charge, and the test "running the billing job twice charges once" passes. Why might that be worthless?
- [x] The mock never refuses or remembers anything, so the test passes whether or not the job sends an idempotency key
- [ ] Mocks can't be called twice
- [ ] The test should use the real gateway
> A fake with real behaviour (remembering idempotency keys) makes the test check something. The real gateway belongs in a separate, small integration test.
:::

## What's next

[Project structure, logging and configuration](/learn/professional-python/project-structure-and-tooling) turns your code and tests into a real project: a package layout, logging, settings, a command-line interface, and CI that runs these tests on every pull request.
