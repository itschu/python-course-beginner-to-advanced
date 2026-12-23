---
title: Errors, exceptions and debugging
summary: Handle errors gracefully with try/except, raise your own, and debug systematically instead of guessing.
minutes: 50
kind: lesson
---

Bugs are not a sign you're bad at programming. They're the job. What separates professionals from beginners is *how* they find and fix them, and how their code behaves when something unexpected happens.

## Reading a traceback

When an error isn't handled, Python prints a **traceback**: the chain of function calls that led to the error, most recent last.

```python expect-error
def unit_price(total, quantity):
    return total / quantity

def basket_unit_prices(lines):
    return [unit_price(total, quantity) for total, quantity in lines]

print(basket_unit_prices([(12.00, 4), (9.99, 3), (4.50, 0)]))
```

Read it **from the bottom up**:

1. The last line says *what* happened: `ZeroDivisionError: division by zero`.
2. The line above shows *where*: inside `unit_price`, at `return total / quantity`.
3. Going up the chain shows *how you got there*: `basket_unit_prices` called it, and the top-level code passed a basket line with a quantity of `0`.

The bug isn't really in `unit_price`. The bad value came from the data at the top. Tracebacks tell you where the problem *surfaced*; you often have to walk back to where it *started*.

## Common exceptions

| Exception | Typical cause |
| --- | --- |
| `SyntaxError` | Invalid Python: a missing colon, quote or bracket |
| `IndentationError` | Inconsistent indentation |
| `NameError` | Using a variable before defining it, or a typo |
| `TypeError` | Wrong type: `"3" + 4`, or calling a function with the wrong number of arguments |
| `ValueError` | Right type, bad value: `int("three")` |
| `IndexError` | List index out of range |
| `KeyError` | Dictionary key doesn't exist |
| `AttributeError` | The value doesn't have that method: `[1, 2].upper()` |
| `ZeroDivisionError` | Dividing by zero |
| `FileNotFoundError` | Opening a file that isn't there |

## Handling exceptions: try / except

Some errors are expected in normal operation: a user types letters instead of a number, a file is missing, a web request times out. Handle them with `try`/`except`:

```python
def parse_odds(text):
    try:
        return float(text)
    except ValueError:
        return None

for raw in ["2.50", "evens", "3.1", ""]:
    print(repr(raw), "->", parse_odds(raw))
```

The code in `try` runs. If it raises a `ValueError`, Python jumps to the `except` block instead of crashing.

**Always catch specific exceptions.** A bare `except:` (or `except Exception:`) also hides bugs you didn't expect, like typos. It makes problems much harder to find.

The full form has `else` (runs if nothing went wrong) and `finally` (always runs, used for clean-up):

```python
def safe_divide(a, b):
    try:
        result = a / b
    except ZeroDivisionError:
        print("Can't divide by zero")
        return None
    except TypeError as error:          # `as` gives you the exception object
        print("Bad input:", error)
        return None
    else:
        return result
    finally:
        print("(division attempted)")

print(safe_divide(10, 4))
print(safe_divide(10, 0))
print(safe_divide(10, "x"))
```

## Raising exceptions

Your own functions should complain loudly when given nonsense, rather than silently returning a wrong answer. Use `raise`:

```python
def implied_probability(odds):
    if odds <= 1:
        raise ValueError(f"Decimal odds must be greater than 1, got {odds}")
    return 1 / odds

print(implied_probability(2.5))
try:
    implied_probability(0.5)
except ValueError as e:
    print("Caught:", e)
```

This principle is called **fail fast**. A crash with a clear message right where the problem is beats a wrong number that quietly flows through your whole analysis. In ML, silent errors (a column shifted by one row, a unit mixed up) are far more dangerous than crashes.

## Your own exceptions

Built-in exceptions describe *Python* problems. Your program has its own: an order for a product that's out of stock, a meter reading that doesn't parse. Define an exception class for each kind of problem callers might want to handle separately. It's one line, because all the behaviour comes from `Exception`:

```python
class OrderError(Exception):
    """Base class for problems with an order."""

class OutOfStock(OrderError):
    def __init__(self, sku, wanted, available):
        super().__init__(f"{sku}: wanted {wanted}, only {available} left")
        self.sku = sku
        self.available = available

class UnknownProduct(OrderError):
    pass

stock = {"KT-100": 3, "MUG-07": 40}

def reserve(sku, quantity):
    if sku not in stock:
        raise UnknownProduct(sku)
    if stock[sku] < quantity:
        raise OutOfStock(sku, quantity, stock[sku])
    stock[sku] -= quantity

for sku, qty in [("MUG-07", 4), ("KT-100", 5), ("LAMP-2", 1)]:
    try:
        reserve(sku, qty)
        print("reserved", qty, sku)
    except OutOfStock as error:
        print("Out of stock:", error, "| we could offer", error.available)
    except OrderError as error:              # catches every other kind of order problem
        print("Can't order:", type(error).__name__, error)
```

`class OutOfStock(OrderError)` means "an `OutOfStock` is a kind of `OrderError`" (you'll meet this, **inheritance**, properly in Phase 2). That's why `except OrderError` also catches `UnknownProduct`: callers can handle one specific problem, or the whole family. Name exception classes after the problem, and put the useful facts on them as attributes, as `OutOfStock` does with `available`.

## Chaining: raise ... from

Often you catch a low-level error and raise a clearer one for your callers. Use `raise NewError(...) from error`, so the original error is kept as the new one's **cause** instead of being thrown away:

```python
class InvalidReading(ValueError):
    pass

def parse_reading(line):
    meter, kwh = line.split(",")
    try:
        return meter, float(kwh)
    except ValueError as error:
        raise InvalidReading(f"bad reading {line!r}") from error

try:
    parse_reading("MTR-0042,7.4kWh")
except InvalidReading as error:
    print("Problem:", error)
    print("Caused by:", repr(error.__cause__))
```

On your computer, an uncaught chained error prints both tracebacks, joined by a line that tells you how they're related (this course's runner shows only the last one):

```text
Traceback (most recent call last):
  File "/home/sam/meters/chain.py", line 7, in parse_reading
    return meter, float(kwh)
                  ~~~~~^^^^^
ValueError: could not convert string to float: '7.4kWh'

The above exception was the direct cause of the following exception:

Traceback (most recent call last):
  File "/home/sam/meters/chain.py", line 11, in <module>
    parse_reading("MTR-0042,7.4kWh")
    ~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^
  File "/home/sam/meters/chain.py", line 9, in parse_reading
    raise InvalidReading(f"bad reading {line!r}") from error
InvalidReading: bad reading 'MTR-0042,7.4kWh'
```

Without `from error`, Python still shows both, but says "During handling of the above exception, another exception occurred", which reads like a *second* bug in your error handling. `from` says "this was deliberate".

## Reading a traceback across several files

Real programs span several files, plus the standard library and other packages. Here's a traceback from a nightly script, `nightly.py`, that loads its settings through a helper module, `settings.py`, which uses the `json` module:

```text
Traceback (most recent call last):
  File "/home/sam/shop/nightly.py", line 7, in <module>
    main()
    ~~~~^^
  File "/home/sam/shop/nightly.py", line 4, in main
    settings = load_settings("settings.json")
  File "/home/sam/shop/settings.py", line 5, in load_settings
    return json.load(f)
           ~~~~~~~~~^^^
  File "/usr/lib/python3.14/json/__init__.py", line 298, in load
    return loads(fp.read(),
        cls=cls, object_hook=object_hook,
        parse_float=parse_float, parse_int=parse_int,
        parse_constant=parse_constant, object_pairs_hook=object_pairs_hook, **kw)
  File "/usr/lib/python3.14/json/__init__.py", line 352, in loads
    return _default_decoder.decode(s)
           ~~~~~~~~~~~~~~~~~~~~~~~^^^
  File "/usr/lib/python3.14/json/decoder.py", line 345, in decode
    obj, end = self.raw_decode(s, idx=_w(s, 0).end())
               ~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^
  File "/usr/lib/python3.14/json/decoder.py", line 361, in raw_decode
    obj, end = self.scan_once(s, idx)
               ~~~~~~~~~~~~~~^^^^^^^^
json.decoder.JSONDecodeError: Illegal trailing comma before end of object: line 1 column 18 (char 17)
```

1. **The last line**: a `JSONDecodeError`. The message is precise: a trailing comma at line 1, column 18 *of the JSON being parsed*, not of your code.
2. **Skip the library frames.** The bottom four frames are inside Python's own `json` package (`/usr/lib/python3.14/...`). The bug is almost never there.
3. **Find the last frame in your own code**: `settings.py`, line 5, `json.load(f)`. That's where your program handed over the bad data.
4. **Ask where the data came from**: the file `settings.json`, named one frame up in `nightly.py`. Open it: `{"depot": "Leeds",}`. JSON doesn't allow that last comma.

## Using a debugger

`print` debugging is fine, but for a puzzling bug a **debugger** is faster: it pauses your program at a line of your choice and lets you look at every variable, run expressions, and step through the code one line at a time. Python has one built in, `pdb`, and you start it by calling `breakpoint()` where you want to stop:

```python static
def unit_price_pence(line):
    total, quantity = line.split(",")
    breakpoint()                     # the program pauses here
    return int(total) // int(quantity)
```

Run the script in a terminal on your computer (the browser runner can't pause like this) and you get a `(Pdb)` prompt. The commands you'll use most:

| Command | Does |
| --- | --- |
| `p total, quantity` | print expressions (any Python expression works) |
| `n` | run the next line, stepping over function calls |
| `s` | step into the function called on this line |
| `c` | continue until the next breakpoint (or the end) |
| `l` | list the code around the current line |
| `w` | where am I? Show the call stack, like a traceback |
| `q` | quit |

A session with `report.py` calling `unit_price_pence("450,0")` looks like this (Python 3.14; the commands after `(Pdb)` are typed by you):

```text
> /home/sam/shop/pricing.py(3)unit_price_pence()
-> breakpoint()                     # the program pauses here
(Pdb) p total, quantity
('450', '0')
(Pdb) w
  /home/sam/shop/report.py(6)<module>()
-> print(summarise(["450,0"]))
  /home/sam/shop/report.py(4)summarise()
-> return [unit_price_pence(row) for row in rows]
> /home/sam/shop/pricing.py(3)unit_price_pence()
-> breakpoint()                     # the program pauses here
(Pdb) q
Quitting pdb will kill the process. Quit anyway? [y/n] y
```

The quantity is the string `'0'`: the division on the next line will fail, and `w` shows which call brought the bad row in.

Two more ways in: `python -m pdb -c continue script.py` runs the script and stops **at the line that crashes**, with every variable still there to inspect ("post-mortem" debugging). And VS Code's debugger (Phase 2 sets it up) does the same with a click in the margin instead of `breakpoint()`, plus panels showing every variable. Remove `breakpoint()` calls before you commit: a forgotten one freezes the program in production, waiting for someone to type.

## assert: checking your assumptions

`assert condition, message` raises an `AssertionError` if the condition is false. It's a quick way to state "this must be true here":

```python
probabilities = [0.45, 0.28, 0.27]
assert abs(sum(probabilities) - 1) < 1e-9, "probabilities must sum to 1"
print("OK")
```

The tests in this course's exercises are made of `assert` statements. Use `assert` for internal sanity checks; use `raise ValueError` for validating inputs to your functions, because assertions can be disabled when Python runs in optimised mode.

## A debugging method

When something's wrong, don't change code at random. Work like a scientist:

1. **Reproduce** the bug reliably with the smallest input you can.
2. **Read** the error message and traceback carefully.
3. **Form a hypothesis**: "I think `total` is a string, not a number."
4. **Test it**: add a `print()` (or use a debugger) to check the actual values and types.
5. **Fix** one thing, then re-run.

Printing is a perfectly respectable debugging tool. f-strings have a shortcut for it: `{name=}` prints the expression and its value:

```python
odds = "2.5"
stake = 10
print(f"{odds=}, {type(odds)=}, {stake=}")
```

:::tip Rubber duck debugging
Explain your code, line by line, out loud, to someone or something (traditionally a rubber duck). You'll often spot the bug halfway through the explanation. Explaining to an AI assistant works too, but ask it to explain the bug rather than just fix it.
:::

## Classic bugs to recognise

```python
# 1. Off by one: range stops before its end
for i in range(1, 5):
    print(i, end=" ")      # prints 1 to 4, not 1 to 5
print()

# 2. Integer vs string
print("10" > "9")          # False! strings compare character by character

# 3. Changing a list while looping over it
nums = [1, 2, 2, 3]
for n in nums:
    if n == 2:
        nums.remove(n)
print(nums)                # [1, 2, 3], one 2 survived
nums = [1, 2, 2, 3]
nums = [n for n in nums if n != 2]   # build a new list instead
print(nums)
```

## Practice

:::exercise chain-errors A clear error for a bad reading
A water company's meters send lines like `"WTR-0042,2026-11-30,183.5"` (meter id, date, cubic metres). Write:

- a class `InvalidReading` that inherits from `ValueError`,
- `parse_reading(line)` returning `(meter_id, date_text, cubic_metres)` with the last part as a float.

If the line doesn't have exactly 3 comma-separated parts, raise `InvalidReading` with a message that includes the line. If the reading isn't a number, catch the `ValueError` from `float()` and raise `InvalidReading` **from** it, so the original error is kept as the cause. Negative readings are invalid too.

@@starter
class InvalidReading(ValueError):
    pass

def parse_reading(line):
    meter_id, date_text, reading = line.split(",")
    return meter_id, date_text, float(reading)

@@solution
class InvalidReading(ValueError):
    pass

def parse_reading(line):
    parts = line.split(",")
    if len(parts) != 3:
        raise InvalidReading(f"expected 3 fields in {line!r}")
    meter_id, date_text, reading = parts
    try:
        cubic_metres = float(reading)
    except ValueError as error:
        raise InvalidReading(f"reading isn't a number in {line!r}") from error
    if cubic_metres < 0:
        raise InvalidReading(f"negative reading in {line!r}")
    return meter_id, date_text, cubic_metres

@@tests
def catch(line):
    try:
        parse_reading(line)
    except InvalidReading as error:
        return error
    except Exception as error:
        raise AssertionError(f"{line!r} raised {type(error).__name__}, expected InvalidReading")
    raise AssertionError(f"{line!r} should raise InvalidReading")

def test_valid():
    """A good line is parsed"""
    assert parse_reading("WTR-0042,2026-11-30,183.5") == ("WTR-0042", "2026-11-30", 183.5)

def test_is_a_value_error():
    """InvalidReading is a kind of ValueError"""
    assert issubclass(InvalidReading, ValueError)

def test_wrong_number_of_fields():
    """Too few or too many fields raise InvalidReading mentioning the line"""
    for line in ["WTR-0042,183.5", "WTR-0042,2026-11-30,183.5,extra"]:
        error = catch(line)
        assert line in str(error), f"the message should include the line: {error}"

def test_bad_number_keeps_the_cause():
    """A reading that isn't a number is chained to the original ValueError"""
    error = catch("WTR-0042,2026-11-30,183.5m3")
    assert "WTR-0042,2026-11-30,183.5m3" in str(error), f"message: {error}"
    assert isinstance(error.__cause__, ValueError) and not isinstance(error.__cause__, InvalidReading), \
        "use `raise InvalidReading(...) from error` so the float() error is the cause"

def test_negative():
    """A negative reading raises InvalidReading"""
    catch("WTR-0042,2026-11-30,-4")

@@hint
Split first and check `len(parts) != 3` before unpacking. Wrap only the `float(...)` call in `try`/`except ValueError as error:`.

@@hint
Inside the `except` block: `raise InvalidReading(f"reading isn't a number in {line!r}") from error`.
:::

:::exercise safe-parse Parse odds safely
Complete `parse_odds_list(values)`. It receives a list of strings that should be decimal odds. Return a list of floats for the values that are valid, **skipping** anything that can't be converted to a float or is not greater than 1.

`parse_odds_list(["2.5", "evens", "1.8", "-3", "0.9", " 4 "])` returns `[2.5, 1.8, 4.0]`.

@@starter
def parse_odds_list(values):
    result = []
    for v in values:
        result.append(float(v))
    return result

@@solution
def parse_odds_list(values):
    result = []
    for v in values:
        try:
            odds = float(v)
        except ValueError:
            continue
        if odds > 1:
            result.append(odds)
    return result

@@tests
def test_example():
    """Keeps valid odds and skips the rest"""
    got = parse_odds_list(["2.5", "evens", "1.8", "-3", "0.9", " 4 "])
    assert got == [2.5, 1.8, 4.0], f"got {got}"

def test_all_bad():
    """No valid values gives an empty list"""
    assert parse_odds_list(["x", "", "1.0"]) == []

def test_catches_specific_error():
    """Catches ValueError specifically, not every exception"""
    assert "except ValueError" in source, "Catch ValueError specifically: except ValueError:"

@@hint
Wrap `float(v)` in `try`/`except ValueError` and `continue` to skip bad values. Check `odds > 1` after converting.
:::

:::exercise validate-stake Validate inputs
Complete `kelly_stake(bankroll, probability, odds)`, which returns how much to bet using the Kelly formula (explained in the project):

$$
\text{fraction} = \frac{p \times (o - 1) - (1 - p)}{o - 1}, \qquad \text{stake} = \text{bankroll} \times \max(0, \text{fraction})
$$

The formula is written for you. Add validation that **raises `ValueError`** with a helpful message if:

- `bankroll` is negative,
- `probability` is not between 0 and 1 (inclusive),
- `odds` is not greater than 1.

@@starter
def kelly_stake(bankroll, probability, odds):
    b = odds - 1
    fraction = (probability * b - (1 - probability)) / b
    return bankroll * max(0, fraction)

@@solution
def kelly_stake(bankroll, probability, odds):
    if bankroll < 0:
        raise ValueError(f"bankroll can't be negative: {bankroll}")
    if not 0 <= probability <= 1:
        raise ValueError(f"probability must be between 0 and 1: {probability}")
    if odds <= 1:
        raise ValueError(f"odds must be greater than 1: {odds}")
    b = odds - 1
    fraction = (probability * b - (1 - probability)) / b
    return bankroll * max(0, fraction)

@@tests
import math

def raises_value_error(*args):
    try:
        kelly_stake(*args)
    except ValueError:
        return True
    except Exception:
        return False
    return False

def test_valid():
    """Valid inputs still work"""
    assert math.isclose(kelly_stake(1000, 0.5, 3.0), 250)
    assert kelly_stake(1000, 0.2, 3.0) == 0

def test_bad_bankroll():
    """Negative bankroll raises ValueError"""
    assert raises_value_error(-1, 0.5, 2.0)

def test_bad_probability():
    """Probability outside 0..1 raises ValueError"""
    assert raises_value_error(100, 1.2, 2.0)
    assert raises_value_error(100, -0.1, 2.0)

def test_bad_odds():
    """Odds of 1 or less raise ValueError"""
    assert raises_value_error(100, 0.5, 1.0), "odds of 1.0 should raise ValueError (not ZeroDivisionError)"
    assert raises_value_error(100, 0.5, 0.5)

@@hint
Put the checks at the top of the function, before the calculation. `raise ValueError("message")` stops the function immediately.
:::

:::exercise fix-average Debug: the average is wrong
This function should return the average number of goals per match from a list of score strings like `"2-1"`. It has **three** bugs. Find and fix them.

`average_goals(["2-1", "0-0", "3-3"])` should return `3.0` (that's 9 goals in 3 matches).

@@starter
def average_goals(scores):
    total = 0
    for score in scores:
        home, away = score.split("-")
        total = home + away
    return total / len(scores) - 1

@@solution
def average_goals(scores):
    total = 0
    for score in scores:
        home, away = score.split("-")
        total += int(home) + int(away)
    return total / len(scores)

@@tests
import math

def test_example():
    """Average of 2-1, 0-0 and 3-3 is 3.0"""
    assert math.isclose(average_goals(["2-1", "0-0", "3-3"]), 3.0)

def test_single():
    """A single 4-2 match averages 6"""
    assert math.isclose(average_goals(["4-2"]), 6.0)

def test_low_scoring():
    """1-0 and 0-0 average 0.5"""
    assert math.isclose(average_goals(["1-0", "0-0"]), 0.5)

@@hint
Bug 1: what type are `home` and `away` after `split`?

@@hint
Bug 2: `total = ...` replaces the total each time instead of adding to it.

@@hint
Bug 3: look closely at the `return` line.
:::

:::quiz errors-quiz Quick check
? Where should you start reading a traceback?
- [ ] At the top
- [x] At the bottom
> The last line says what the error is; the lines above show how the code got there.

? Why avoid a bare `except:`?
- [x] It hides unexpected bugs, like typos, that you'd want to see
- [ ] It's slower
- [ ] It's a syntax error
> Catch only the specific exceptions you expect and know how to handle.

? Which exception should a function raise when it's given a bad argument value, such as negative odds?
- [x] `ValueError`
- [ ] `SyntaxError`
- [ ] `NameError`
> `ValueError` means "right type, inappropriate value".

? A function catches `KeyError` from a dictionary lookup and raises `ConfigError("missing setting 'depot'")`. How should it raise it?
- [ ] `raise ConfigError(...)` on its own, so the user only sees the clear message
- [x] `raise ConfigError(...) from error`, so the original KeyError is kept as the cause
- [ ] It shouldn't catch the KeyError at all
> Chaining keeps the full story for whoever debugs it, and marks the translation as deliberate.

? In a traceback that runs through your files and then into a library's files, where is the bug most likely to be?
- [ ] In the library frame at the very bottom
- [x] At or before the last frame in your own code, in what it passed to the library
> Libraries are heavily used and tested. Start from your last frame and ask where its data came from.

? When does a `finally` block run?
- [ ] Only if there was an error
- [ ] Only if there was no error
- [x] Always
> `finally` is for clean-up that must happen either way, like closing a file.
:::
