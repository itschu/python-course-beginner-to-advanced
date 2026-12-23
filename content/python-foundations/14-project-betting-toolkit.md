---
title: "Project: a betting maths toolkit"
summary: Build a set of tested functions that convert odds, measure the bookmaker's margin, find fair odds, calculate expected value and stakes, and analyse a real-format dataset. Then, optionally, reconcile a company's invoices against its bank statement.
minutes: 180
kind: project
---

Time to build something real. You'll write a small library of functions, the same maths that betting models, bookmakers and trading desks use every day. Later phases import these ideas directly: your value-betting model in Phase 6 needs every one of them.

Each step is an exercise with tests. Take your time, and use the hints.

If betting isn't your thing, or you want more practice, there's a second, optional project at the end: an **invoice reconciler** that matches a company's bank statement against the invoices it sent, the kind of job every finance team does monthly.

:::warning A note before we start
This project is about understanding the maths, and the maths is not kind to bettors: bookmakers build a margin into every price, so most people lose over time. Treat it as an engineering and statistics project, not a plan for your money. If betting is ever causing you stress, [BeGambleAware](https://www.begambleaware.org/) offers free, confidential support.
:::

## The ideas

**Decimal odds** (e.g. `2.50`) are the total return per unit staked, including the stake. Other countries use other formats:

- **Fractional** (UK): `"3/2"` means a profit of 3 for every 2 staked. Decimal = 1 + 3/2 = 2.5.
- **American (moneyline)**: `+150` means a profit of 150 on a 100 stake (decimal 2.5). `-200` means you must stake 200 to make 100 profit (decimal 1.5).

**Implied probability** is `1 / decimal_odds`. Add up the implied probabilities of every outcome in a market and you get more than 1 (more than 100%). The excess is the bookmaker's **margin** (also called the overround or vig):

```python
prices = [2.10, 3.40, 3.60]          # home, draw, away
implied = [1 / p for p in prices]
print([round(p, 3) for p in implied])
print(f"Total: {sum(implied):.3f}, margin: {sum(implied) - 1:.1%}")
```

Dividing each implied probability by the total removes the margin and gives the market's **fair probabilities**: its best guess at the true chances, which sum to exactly 1.

**Expected value (EV)** is what a bet makes on average, if you could place it many times. With probability $p$ of winning at odds $o$ and stake $s$:

$$
\text{EV} = p \times s \times (o - 1) - (1 - p) \times s
$$

A bet only makes sense if its EV is positive. That requires your probability to be higher than the bookmaker's implied one, which is hard.

**Kelly staking** says what fraction of your bankroll to bet, given your edge:

$$
f = \frac{p \times (o - 1) - (1 - p)}{o - 1}
$$

If $f \le 0$ there's no edge, so you bet nothing. Full Kelly is very aggressive, so professionals use a fraction of it (half Kelly, quarter Kelly).

## Step 1: Odds conversion

:::exercise odds-convert Convert odds formats
Write two functions:

- `fractional_to_decimal(text)`: `"5/2"` returns `3.5`, `"1/4"` returns `1.25`, and `"evens"` (any capitalisation) returns `2.0`.
- `american_to_decimal(value)`: a positive number $v$ returns $1 + v/100$; a negative number returns $1 + 100/|v|$.

Round both results to 4 decimal places.

@@starter
def fractional_to_decimal(text):
    pass

def american_to_decimal(value):
    pass

@@solution
def fractional_to_decimal(text):
    if text.strip().lower() == "evens":
        return 2.0
    numerator, denominator = text.split("/")
    return round(1 + int(numerator) / int(denominator), 4)

def american_to_decimal(value):
    if value > 0:
        return round(1 + value / 100, 4)
    return round(1 + 100 / abs(value), 4)

@@tests
def test_fractional():
    """Fractional odds convert to decimal"""
    assert fractional_to_decimal("5/2") == 3.5
    assert fractional_to_decimal("1/4") == 1.25
    assert fractional_to_decimal("11/10") == 2.1

def test_evens():
    """'evens' is 2.0, whatever the case"""
    assert fractional_to_decimal("evens") == 2.0
    assert fractional_to_decimal("Evens") == 2.0

def test_american_positive():
    """+150 is 2.5"""
    assert american_to_decimal(150) == 2.5

def test_american_negative():
    """-200 is 1.5 and -110 is 1.9091"""
    assert american_to_decimal(-200) == 1.5
    assert american_to_decimal(-110) == 1.9091

@@hint
`"5/2".split("/")` gives `["5", "2"]`. Convert both to numbers before dividing.

@@hint
`abs(value)` removes the minus sign.
:::

## Step 2: Implied probability with validation

:::exercise implied-prob Implied probability
Write `implied_probability(odds)` returning `1 / odds`. If `odds` is 1.0 or less, raise a `ValueError` with a helpful message (odds of 1.0 would mean a certain outcome with no profit, so it's not a real price).

@@starter
def implied_probability(odds):
    return 1 / odds

@@solution
def implied_probability(odds):
    if odds <= 1:
        raise ValueError(f"Decimal odds must be greater than 1, got {odds}")
    return 1 / odds

@@tests
import math

def test_values():
    """Converts odds to probability"""
    assert math.isclose(implied_probability(2.0), 0.5)
    assert math.isclose(implied_probability(4.0), 0.25)

def test_invalid():
    """Odds of 1.0 or less raise ValueError"""
    for bad in [1.0, 0.5, -2]:
        try:
            implied_probability(bad)
        except ValueError:
            continue
        except Exception as e:
            raise AssertionError(f"odds={bad} raised {type(e).__name__}, expected ValueError")
        raise AssertionError(f"odds={bad} should raise ValueError")
:::

## Step 3: The bookmaker's margin

:::exercise margin-calc Margin and fair odds
Write three functions. Each takes a list of decimal prices for every outcome of a market (e.g. `[2.10, 3.40, 3.60]`):

- `margin(prices)`: total implied probability minus 1, e.g. `0.0481` for the example above. Round to 4 decimals.
- `fair_probabilities(prices)`: implied probabilities divided by their total, so they sum to 1. Round each to 4 decimals.
- `fair_odds(prices)`: `1 / fair_probability` for each outcome (use the **unrounded** fair probabilities), rounded to 2 decimals.

@@starter
def margin(prices):
    pass

def fair_probabilities(prices):
    pass

def fair_odds(prices):
    pass

@@solution
def margin(prices):
    return round(sum(1 / p for p in prices) - 1, 4)

def _fair(prices):
    implied = [1 / p for p in prices]
    total = sum(implied)
    return [x / total for x in implied]

def fair_probabilities(prices):
    return [round(p, 4) for p in _fair(prices)]

def fair_odds(prices):
    return [round(1 / p, 2) for p in _fair(prices)]

@@tests
import math

PRICES = [2.10, 3.40, 3.60]

def test_margin():
    """Margin of [2.10, 3.40, 3.60] is 0.0481"""
    assert margin(PRICES) == 0.0481, f"got {margin(PRICES)}"

def test_no_margin():
    """A fair coin at 2.0 / 2.0 has no margin"""
    assert margin([2.0, 2.0]) == 0

def test_fair_probabilities():
    """Fair probabilities remove the margin"""
    probs = fair_probabilities(PRICES)
    assert probs == [0.4543, 0.2806, 0.265], f"got {probs}"

def test_sum_to_one():
    """Fair probabilities sum to 1"""
    assert math.isclose(sum(fair_probabilities([1.5, 4.2, 6.5])), 1, abs_tol=1e-3)

def test_fair_odds():
    """Fair odds are longer than the bookmaker's"""
    assert fair_odds(PRICES) == [2.2, 3.56, 3.77], f"got {fair_odds(PRICES)}"

@@hint
Build the list of implied probabilities with a comprehension, then use `sum()`.

@@hint
You can write a helper function that both `fair_probabilities` and `fair_odds` use, so the rounding only happens at the end.
:::

## Step 4: Expected value and staking

:::exercise ev-kelly Expected value and Kelly
Write:

- `expected_value(probability, odds, stake=1.0)` using the EV formula above, rounded to 4 decimals.
- `kelly_fraction(probability, odds, fraction=1.0)`: the Kelly fraction multiplied by `fraction` (for half Kelly, `fraction=0.5`). Return `0.0` when there's no edge. Round to 4 decimals.

@@starter
def expected_value(probability, odds, stake=1.0):
    pass

def kelly_fraction(probability, odds, fraction=1.0):
    pass

@@solution
def expected_value(probability, odds, stake=1.0):
    return round(probability * stake * (odds - 1) - (1 - probability) * stake, 4)

def kelly_fraction(probability, odds, fraction=1.0):
    b = odds - 1
    full = (probability * b - (1 - probability)) / b
    return round(max(0.0, full) * fraction, 4)

@@tests
def test_ev_positive():
    """55% at evens has positive EV"""
    assert expected_value(0.55, 2.0) == 0.1
    assert expected_value(0.55, 2.0, stake=10) == 1.0

def test_ev_negative():
    """A fair price minus the margin is negative EV"""
    assert expected_value(0.5, 1.9, stake=100) == -5.0

def test_kelly():
    """Kelly fraction for a 50% chance at 3.0 is 0.25"""
    assert kelly_fraction(0.5, 3.0) == 0.25
    assert kelly_fraction(0.5, 3.0, fraction=0.5) == 0.125

def test_kelly_no_edge():
    """No edge means a stake of 0"""
    assert kelly_fraction(0.3, 3.0) == 0.0
    assert kelly_fraction(0.4, 2.0) == 0.0
:::

## Step 5: Settle a list of bets

:::exercise settle Settle bets and measure ROI
Each bet is a dictionary like `{"stake": 10, "odds": 2.5, "won": True}`. Write `settle_bets(bets)` returning a dictionary:

- `"bets"`: number of bets
- `"staked"`: total staked
- `"profit"`: total profit (winning bets make `stake * (odds - 1)`, losing bets lose their stake), rounded to 2 decimals
- `"roi"`: profit divided by total staked, rounded to 4 decimals (`0.0` if nothing was staked)

ROI (return on investment) is how betting and trading strategies are compared: profit per unit risked.

@@starter
def settle_bets(bets):
    return {"bets": 0, "staked": 0, "profit": 0, "roi": 0.0}

@@solution
def settle_bets(bets):
    staked = sum(b["stake"] for b in bets)
    profit = sum(b["stake"] * (b["odds"] - 1) if b["won"] else -b["stake"] for b in bets)
    roi = round(profit / staked, 4) if staked else 0.0
    return {"bets": len(bets), "staked": staked, "profit": round(profit, 2), "roi": roi}

@@tests
def test_example():
    """Settles a mix of wins and losses"""
    bets = [
        {"stake": 10, "odds": 2.5, "won": True},
        {"stake": 10, "odds": 3.0, "won": False},
        {"stake": 20, "odds": 1.8, "won": True},
    ]
    assert settle_bets(bets) == {"bets": 3, "staked": 40, "profit": 21.0, "roi": 0.525}, f"got {settle_bets(bets)}"

def test_all_lost():
    """All losing bets have an ROI of -1"""
    bets = [{"stake": 5, "odds": 2.0, "won": False}] * 4
    assert settle_bets(bets) == {"bets": 4, "staked": 20, "profit": -20, "roi": -1.0}

def test_empty():
    """No bets doesn't divide by zero"""
    assert settle_bets([]) == {"bets": 0, "staked": 0, "profit": 0, "roi": 0.0}
:::

## Step 6: Analyse a season of real-format data

`data/matches.csv` has the average bookmaker odds for each match in the `AvgH`, `AvgD` and `AvgA` columns, and the result in `FTR` (`H`, `D` or `A`).

:::exercise market-analysis How good are the bookmakers?
Write `analyse_market(path)` that reads the CSV and returns a dictionary:

- `"matches"`: number of matches
- `"avg_margin"`: the average bookmaker margin across all matches, rounded to 4 decimals
- `"favourite_win_rate"`: how often the **favourite** (the outcome with the lowest odds) actually happened, rounded to 4 decimals
- `"favourite_roi"`: the ROI of betting 1 unit on the favourite in every match, rounded to 4 decimals

@@starter
import csv

def analyse_market(path):
    with open(path) as f:
        rows = list(csv.DictReader(f))
    return {}

@@solution
import csv

def analyse_market(path):
    with open(path) as f:
        rows = list(csv.DictReader(f))
    margins = []
    fav_wins = 0
    profit = 0.0
    for row in rows:
        prices = {"H": float(row["AvgH"]), "D": float(row["AvgD"]), "A": float(row["AvgA"])}
        margins.append(sum(1 / p for p in prices.values()) - 1)
        favourite = min(prices, key=prices.get)
        if row["FTR"] == favourite:
            fav_wins += 1
            profit += prices[favourite] - 1
        else:
            profit -= 1
    n = len(rows)
    return {
        "matches": n,
        "avg_margin": round(sum(margins) / n, 4),
        "favourite_win_rate": round(fav_wins / n, 4),
        "favourite_roi": round(profit / n, 4),
    }

@@tests
import csv

def reference(path):
    with open(path) as f:
        rows = list(csv.DictReader(f))
    margins, wins, profit = [], 0, 0.0
    for r in rows:
        p = {"H": float(r["AvgH"]), "D": float(r["AvgD"]), "A": float(r["AvgA"])}
        margins.append(sum(1 / v for v in p.values()) - 1)
        fav = min(p, key=p.get)
        if r["FTR"] == fav:
            wins += 1
            profit += p[fav] - 1
        else:
            profit -= 1
    n = len(rows)
    return {"matches": n, "avg_margin": round(sum(margins) / n, 4),
            "favourite_win_rate": round(wins / n, 4), "favourite_roi": round(profit / n, 4)}

def test_matches():
    """Counts all 1,140 matches"""
    assert analyse_market("data/matches.csv").get("matches") == 1140

def test_margin():
    """Average margin is correct"""
    got = analyse_market("data/matches.csv").get("avg_margin")
    assert got == reference("data/matches.csv")["avg_margin"], f"got {got}"

def test_favourite():
    """Favourite win rate and ROI are correct"""
    got = analyse_market("data/matches.csv")
    exp = reference("data/matches.csv")
    assert got.get("favourite_win_rate") == exp["favourite_win_rate"], f"win rate: got {got.get('favourite_win_rate')}, expected {exp['favourite_win_rate']}"
    assert got.get("favourite_roi") == exp["favourite_roi"], f"ROI: got {got.get('favourite_roi')}, expected {exp['favourite_roi']}"

@@hint
For each row, build a dict like `{"H": 2.1, "D": 3.4, "A": 3.6}` with `float()`. The favourite is `min(prices, key=prices.get)`: the key with the smallest value.

@@hint
Profit for a winning 1-unit bet is `odds - 1`; a losing one is `-1`. ROI is total profit divided by the number of bets.
:::

## What did you find?

Run your finished `analyse_market` to see the numbers:

```python
import csv

with open("data/matches.csv") as f:
    rows = list(csv.DictReader(f))

margins = [sum(1 / float(r[c]) for c in ("AvgH", "AvgD", "AvgA")) - 1 for r in rows]
print(f"Average margin: {sum(margins) / len(margins):.2%}")

profit = 0
for r in rows:
    prices = {"H": float(r["AvgH"]), "D": float(r["AvgD"]), "A": float(r["AvgA"])}
    fav = min(prices, key=prices.get)
    profit += prices[fav] - 1 if r["FTR"] == fav else -1
print(f"Backing every favourite: ROI {profit / len(rows):.2%}")
```

The favourites win often, but the prices already account for that, and the margin makes the long-run return negative. That's the core lesson behind the rest of this course: **to profit, your probabilities must be better than the market's, by more than the margin**. Phases 4 to 6 teach you to estimate probabilities and test them honestly.

:::tip Make it yours
Put these functions in a file called `betting.py` in your own GitHub repository once you've set up Python locally (Phase 2). You'll add tests with pytest and reuse it in later projects.
:::

## Optional project: an invoice reconciler

Betting maths is one kind of number work. Here's another that every business does, usually in a spreadsheet, often badly: **reconciliation**. A small office-cleaning company sends its clients invoices and gets paid by bank transfer. At the end of the month, someone has to match the bank statement to the invoices and answer: who has paid, who hasn't, who paid twice, who paid the wrong amount, and which payments can't be matched to anything? Every accounting system has a screen for this, and someone had to program it.

The data is synthetic, in two files:

- `data/invoices.csv`: 150 invoices with `invoice_id`, `customer`, `issued`, `due` (30 days after issue) and `amount_pence`.
- `data/bank.csv`: the bank statement to 30 November 2026, with `date`, `reference` (whatever the customer typed) and `amount_pence` (negative for money going out).

Money is in **whole pence**, as `int`s, so totals are exact (see [Numbers and arithmetic](/learn/python-foundations/numbers-and-math)). Have a look first:

```python
import csv

with open("data/invoices.csv", encoding="utf-8", newline="") as f:
    invoices = list(csv.DictReader(f))
with open("data/bank.csv", encoding="utf-8", newline="") as f:
    bank = list(csv.DictReader(f))

print(len(invoices), "invoices, first:", invoices[0])
print(len(bank), "bank lines")
for row in bank[:12]:
    print(f"{row['date']}  {row['reference']:<32} {int(row['amount_pence']) / 100:>10,.2f}")
```

Customers type references however they like: `INV1003`, `inv 1015`, `KESTREL LOGISTICS INV-1024`, or just their company name. Some lines are money going out. That's the mess this project untangles, using regular expressions from [Dates, text and automation](/learn/python-foundations/dates-text-and-automation) and the dictionaries and CSV skills from earlier lessons.

### Step 7: Find the invoice number in a reference

:::exercise rec-invoice-ref Read a payment reference
Write `invoice_ref(reference)` that finds an invoice number in a bank reference and returns it in the standard form `"INV-1234"`, or `None` if there isn't one.

An invoice number is the letters `INV` (any case), then optionally **one** separator character (a space, `-`, `_` or `/`), then exactly four digits. It can appear anywhere in the reference.

| Reference | Result |
| --- | --- |
| `"INV-1004"` | `"INV-1004"` |
| `"inv 1015"` | `"INV-1015"` |
| `"Payment for INV/1020 thanks"` | `"INV-1020"` |
| `"BRIGHTWELL DENTAL INV1004"` | `"INV-1004"` |
| `"NORTHFIELD VETS PAYMENT"` | `None` |

@@starter
import re

def invoice_ref(reference):
    if reference.startswith("INV-"):
        return reference
    return None

@@solution
import re

INVOICE_NUMBER = re.compile(r"INV[ \-_/]?(\d{4})(?!\d)", re.IGNORECASE)

def invoice_ref(reference):
    match = INVOICE_NUMBER.search(reference)
    if match is None:
        return None
    return f"INV-{match.group(1)}"

@@tests
def test_standard():
    """The standard form is returned unchanged"""
    assert invoice_ref("INV-1004") == "INV-1004"

def test_variations():
    """Case, separators and position vary"""
    cases = {"inv 1015": "INV-1015", "INV1003": "INV-1003", "Payment for INV/1020 thanks": "INV-1020",
             "BRIGHTWELL DENTAL INV1004": "INV-1004", "Inv_1111": "INV-1111"}
    for reference, expected in cases.items():
        assert invoice_ref(reference) == expected, f"{reference!r}: got {invoice_ref(reference)!r}"

def test_no_number():
    """References without an invoice number give None"""
    for reference in ["NORTHFIELD VETS PAYMENT", "BANK CHARGES", "INVOICE PAYMENT", "INV-12", "INV--1234"]:
        assert invoice_ref(reference) is None, f"{reference!r} should give None, got {invoice_ref(reference)!r}"

def test_not_five_digits():
    """Five digits in a row aren't an invoice number"""
    assert invoice_ref("INV12345") is None

@@hint
`re.search` with a pattern like `r"INV[ \-_/]?(\d{4})"` and the flag `re.IGNORECASE`. Then build `"INV-" + match.group(1)`.

@@hint
To reject five digits, add `(?!\d)` after the group: it means "not followed by another digit".
:::

### Step 8: Load the files

:::exercise rec-load Load invoices and payments
Write two functions that read the CSVs into lists of dicts with proper types. Open the files with `encoding="utf-8"` and `newline=""`.

- `load_invoices(path)`: each dict has `"invoice_id"` and `"customer"` (strings), `"issued"` and `"due"` (`datetime.date`s) and `"amount_pence"` (an `int`).
- `load_payments(path)`: only the **incoming** lines (amount greater than 0), each with `"date"` (a `date`), `"reference"` (a string) and `"amount_pence"` (an `int`).

@@starter
import csv
from datetime import date

def load_invoices(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))

def load_payments(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))

@@solution
import csv
from datetime import date

def load_invoices(path):
    with open(path, encoding="utf-8", newline="") as f:
        return [{"invoice_id": row["invoice_id"], "customer": row["customer"],
                 "issued": date.fromisoformat(row["issued"]), "due": date.fromisoformat(row["due"]),
                 "amount_pence": int(row["amount_pence"])} for row in csv.DictReader(f)]

def load_payments(path):
    payments = []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            amount = int(row["amount_pence"])
            if amount > 0:
                payments.append({"date": date.fromisoformat(row["date"]), "reference": row["reference"],
                                 "amount_pence": amount})
    return payments

@@tests
from datetime import date

def test_invoices():
    """150 invoices with dates and int amounts"""
    invoices = load_invoices("data/invoices.csv")
    assert len(invoices) == 150, f"got {len(invoices)}"
    first = invoices[0]
    assert first == {"invoice_id": "INV-1001", "customer": "Quayside Gym", "issued": date(2026, 8, 3),
                     "due": date(2026, 9, 2), "amount_pence": 240345}, f"got {first}"

def test_payments_incoming_only():
    """Only incoming payments, with dates and int amounts"""
    payments = load_payments("data/bank.csv")
    assert len(payments) == 132, f"got {len(payments)} payments; skip lines with amounts of 0 or less"
    assert all(p["amount_pence"] > 0 for p in payments)
    assert payments[0] == {"date": date(2026, 8, 19), "reference": "INV1003", "amount_pence": 29880}, f"got {payments[0]}"

def test_types():
    """Every amount is an int and every date a date"""
    for inv in load_invoices("data/invoices.csv"):
        assert isinstance(inv["amount_pence"], int) and isinstance(inv["due"], date)
    for p in load_payments("data/bank.csv"):
        assert isinstance(p["amount_pence"], int) and isinstance(p["date"], date)

@@hint
`date.fromisoformat("2026-08-03")` turns the text into a `date`. Build each dict in a loop (or a list comprehension) over `csv.DictReader(f)`.
:::

### Step 9: Reconcile

:::exercise rec-reconcile Match payments to invoices
Write `reconcile(invoices, payments)` returning a tuple `(status, unmatched)`:

- `status` maps **every** invoice id to one of `"paid"`, `"unpaid"`, `"duplicate"`, `"underpaid"` or `"overpaid"`,
- `unmatched` is a list of the references of payments that couldn't be matched (no invoice number, or a number that isn't one of the invoices), in statement order.

Match each payment to an invoice with `invoice_ref` (provided below). Then, for each invoice, look at its matched payments:

- none: `"unpaid"`,
- two or more, **each** for the full invoice amount: `"duplicate"` (the customer paid twice and needs a refund),
- otherwise compare the total paid with the amount: equal is `"paid"`, less is `"underpaid"`, more is `"overpaid"`.

@@starter
import re

INVOICE_NUMBER = re.compile(r"INV[ \-_/]?(\d{4})(?!\d)", re.IGNORECASE)

def invoice_ref(reference):
    match = INVOICE_NUMBER.search(reference)
    return f"INV-{match.group(1)}" if match else None

def reconcile(invoices, payments):
    status = {}
    unmatched = []
    return status, unmatched

@@solution
import re

INVOICE_NUMBER = re.compile(r"INV[ \-_/]?(\d{4})(?!\d)", re.IGNORECASE)

def invoice_ref(reference):
    match = INVOICE_NUMBER.search(reference)
    return f"INV-{match.group(1)}" if match else None

def reconcile(invoices, payments):
    amounts = {inv["invoice_id"]: inv["amount_pence"] for inv in invoices}
    matched = {invoice_id: [] for invoice_id in amounts}
    unmatched = []
    for payment in payments:
        ref = invoice_ref(payment["reference"])
        if ref in matched:
            matched[ref].append(payment["amount_pence"])
        else:
            unmatched.append(payment["reference"])
    status = {}
    for invoice_id, paid in matched.items():
        amount = amounts[invoice_id]
        if not paid:
            status[invoice_id] = "unpaid"
        elif len(paid) > 1 and all(p == amount for p in paid):
            status[invoice_id] = "duplicate"
        elif sum(paid) == amount:
            status[invoice_id] = "paid"
        elif sum(paid) < amount:
            status[invoice_id] = "underpaid"
        else:
            status[invoice_id] = "overpaid"
    return status, unmatched

@@tests
import csv
from collections import Counter
from datetime import date

def inv(invoice_id, amount):
    return {"invoice_id": invoice_id, "customer": "Test Ltd", "issued": date(2026, 9, 1), "due": date(2026, 10, 1), "amount_pence": amount}

def pay(reference, amount):
    return {"date": date(2026, 9, 20), "reference": reference, "amount_pence": amount}

def test_small_case():
    """Each status, and unmatched references in order"""
    invoices = [inv("INV-1001", 5000), inv("INV-1002", 7000), inv("INV-1003", 9000), inv("INV-1004", 1000), inv("INV-1005", 2000)]
    payments = [pay("inv 1001", 5000), pay("INV-1003", 9000), pay("ACME PAYMENT", 7000), pay("INV1003", 9000),
                pay("INV-1004", 800), pay("INV-1005", 2500), pay("INV-9999", 100)]
    status, unmatched = reconcile(invoices, payments)
    assert status == {"INV-1001": "paid", "INV-1002": "unpaid", "INV-1003": "duplicate",
                      "INV-1004": "underpaid", "INV-1005": "overpaid"}, f"got {status}"
    assert unmatched == ["ACME PAYMENT", "INV-9999"], f"got {unmatched}"

def test_two_part_payments():
    """Two part-payments that add up to the amount count as paid, not duplicate"""
    status, _ = reconcile([inv("INV-1001", 5000)], [pay("INV-1001", 2000), pay("INV-1001", 3000)])
    assert status == {"INV-1001": "paid"}, f"got {status}"

def test_real_data():
    """On the real files: 97 paid, 36 unpaid, 9 duplicates, 6 overpaid, 2 underpaid, 9 unmatched"""
    with open("data/invoices.csv", encoding="utf-8", newline="") as f:
        invoices = [{"invoice_id": r["invoice_id"], "amount_pence": int(r["amount_pence"])} for r in csv.DictReader(f)]
    with open("data/bank.csv", encoding="utf-8", newline="") as f:
        payments = [{"reference": r["reference"], "amount_pence": int(r["amount_pence"])}
                    for r in csv.DictReader(f) if int(r["amount_pence"]) > 0]
    status, unmatched = reconcile(invoices, payments)
    counts = Counter(status.values())
    assert counts == Counter({"paid": 97, "unpaid": 36, "duplicate": 9, "overpaid": 6, "underpaid": 2}), f"got {dict(counts)}"
    assert len(unmatched) == 9, f"got {len(unmatched)} unmatched: {unmatched}"

@@hint
First build `matched = {invoice_id: [] for ...}`, then loop over payments, appending each amount to its invoice's list (or its reference to `unmatched`).

@@hint
Then loop over `matched.items()` and apply the rules in order: no payments, duplicate, then compare `sum(paid)` with the amount.
:::

### Step 10: Who owes what, and for how long?

:::exercise rec-ageing An aged debt report
Finance teams sort money owed by how overdue it is, because the older a debt, the less likely it is to be paid. Write `ageing(invoices, payments, today)` returning a dict with exactly these four keys, each the total **pence still owed** on invoices in that band:

- `"not due"`: due today or later,
- `"1-30"`, `"31-60"` and `"61+"`: that many days past the due date (`(today - due).days`).

The amount still owed on an invoice is its amount minus everything matched to it, and only counts if it's more than 0 (overpaid and duplicate invoices owe nothing). Use `invoice_ref` (provided) to match payments, as before.

@@starter
import re
from datetime import date

INVOICE_NUMBER = re.compile(r"INV[ \-_/]?(\d{4})(?!\d)", re.IGNORECASE)

def invoice_ref(reference):
    match = INVOICE_NUMBER.search(reference)
    return f"INV-{match.group(1)}" if match else None

def ageing(invoices, payments, today):
    return {"not due": 0, "1-30": 0, "31-60": 0, "61+": 0}

@@solution
import re
from datetime import date

INVOICE_NUMBER = re.compile(r"INV[ \-_/]?(\d{4})(?!\d)", re.IGNORECASE)

def invoice_ref(reference):
    match = INVOICE_NUMBER.search(reference)
    return f"INV-{match.group(1)}" if match else None

def ageing(invoices, payments, today):
    paid = {}
    for payment in payments:
        ref = invoice_ref(payment["reference"])
        paid[ref] = paid.get(ref, 0) + payment["amount_pence"]
    report = {"not due": 0, "1-30": 0, "31-60": 0, "61+": 0}
    for inv in invoices:
        owed = inv["amount_pence"] - paid.get(inv["invoice_id"], 0)
        if owed <= 0:
            continue
        days_late = (today - inv["due"]).days
        if days_late <= 0:
            band = "not due"
        elif days_late <= 30:
            band = "1-30"
        elif days_late <= 60:
            band = "31-60"
        else:
            band = "61+"
        report[band] += owed
    return report

@@tests
import csv
from datetime import date

def inv(invoice_id, due, amount):
    return {"invoice_id": invoice_id, "customer": "Test Ltd", "issued": date(2026, 8, 1), "due": due, "amount_pence": amount}

def pay(reference, amount):
    return {"date": date(2026, 9, 20), "reference": reference, "amount_pence": amount}

TODAY = date(2026, 11, 30)

def test_bands():
    """Owed amounts land in the right band, with the boundaries in the right place"""
    invoices = [inv("INV-1001", date(2026, 11, 30), 100), inv("INV-1002", date(2026, 11, 29), 200),
                inv("INV-1003", date(2026, 10, 31), 400), inv("INV-1004", date(2026, 10, 30), 800),
                inv("INV-1005", date(2026, 10, 1), 1600), inv("INV-1006", date(2026, 9, 30), 3200)]
    got = ageing(invoices, [], TODAY)
    assert got == {"not due": 100, "1-30": 600, "31-60": 2400, "61+": 3200}, f"got {got}"

def test_payments_reduce_what_is_owed():
    """Part-payments reduce the debt; paid, overpaid and unrelated payments owe nothing"""
    invoices = [inv("INV-1001", date(2026, 10, 1), 5000), inv("INV-1002", date(2026, 10, 1), 5000),
                inv("INV-1003", date(2026, 10, 1), 5000)]
    payments = [pay("inv 1001", 1500), pay("INV-1002", 5000), pay("INV1003", 9000), pay("SOMEONE ELSE", 4000)]
    got = ageing(invoices, payments, TODAY)
    assert got == {"not due": 0, "1-30": 0, "31-60": 3500, "61+": 0}, f"got {got}"

def test_real_data():
    """On the real files at 30 November 2026"""
    with open("data/invoices.csv", encoding="utf-8", newline="") as f:
        invoices = [{"invoice_id": r["invoice_id"], "due": date.fromisoformat(r["due"]), "amount_pence": int(r["amount_pence"])}
                    for r in csv.DictReader(f)]
    with open("data/bank.csv", encoding="utf-8", newline="") as f:
        payments = [{"reference": r["reference"], "amount_pence": int(r["amount_pence"])}
                    for r in csv.DictReader(f) if int(r["amount_pence"]) > 0]
    got = ageing(invoices, payments, TODAY)
    assert got == {"not due": 2101880, "1-30": 1405425, "31-60": 644450, "61+": 350625}, f"got {got}"

@@hint
Total the payments per invoice id first (a dict and `.get(ref, 0)`). Then for each invoice, `owed = amount - paid`, skip it if `owed <= 0`, and pick the band from `(today - inv["due"]).days`.
:::

Run the whole reconciliation and read the results like the company's finance manager would:

```python
import csv
import re
from collections import Counter
from datetime import date

INVOICE_NUMBER = re.compile(r"INV[ \-_/]?(\d{4})(?!\d)", re.IGNORECASE)

with open("data/invoices.csv", encoding="utf-8", newline="") as f:
    invoices = {r["invoice_id"]: r for r in csv.DictReader(f)}
with open("data/bank.csv", encoding="utf-8", newline="") as f:
    payments = [r for r in csv.DictReader(f) if int(r["amount_pence"]) > 0]

paid, unmatched = {}, []
for p in payments:
    match = INVOICE_NUMBER.search(p["reference"])
    ref = f"INV-{match.group(1)}" if match else None
    if ref in invoices:
        paid.setdefault(ref, []).append(int(p["amount_pence"]))
    else:
        unmatched.append((p["reference"], int(p["amount_pence"])))

today = date(2026, 11, 30)
overdue = {}
refunds = 0
for invoice_id, inv in invoices.items():
    amount, received = int(inv["amount_pence"]), paid.get(invoice_id, [])
    owed = amount - sum(received)
    if owed > 0 and date.fromisoformat(inv["due"]) < today:
        overdue[inv["customer"]] = overdue.get(inv["customer"], 0) + owed
    if owed < 0:
        refunds += -owed

print(f"Unmatched payments to investigate: {len(unmatched)}, worth £{sum(a for _, a in unmatched) / 100:,.2f}")
for reference, amount in unmatched:
    print(f"   {reference:<30} £{amount / 100:>9,.2f}")
print(f"Overpaid or paid twice, to refund or credit: £{refunds / 100:,.2f}")
print("Biggest overdue balances:")
for customer, owed in sorted(overdue.items(), key=lambda item: item[1], reverse=True)[:3]:
    print(f"   {customer:<24} £{owed / 100:>9,.2f}")
```

The unmatched payments are from customers who left out the invoice number or mistyped it (there's no `INV-9215`): a human (or a smarter matcher that compares customer names and amounts) can resolve them. That's the honest shape of this work: automate the clear cases, and produce a short, precise list for a person to check.

:::tip Make it yours
Turn the reconciler into a script that takes the two file paths and writes the results to a new CSV, then try it on a bank export of your own (a personal account works: treat your regular bills as the "invoices"). Add a rule that matches a payment with no invoice number when exactly one unpaid invoice from that customer has that exact amount.
:::
