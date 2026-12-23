---
title: Filtering, conditions and text columns
summary: Ask precise questions of your data with boolean filters, query, isin and the .str and .dt accessors, on a shop's delivery records.
minutes: 45
kind: lesson
---

Most analysis is asking questions: *How many parcels arrived late? Which carrier fails most at Christmas? Which deliveries needed a second attempt?* Filtering is how you ask them.

This lesson uses `data/deliveries.csv`: one row per order the online shop dispatched, with the depot, carrier, distance, when it was dispatched, the time the customer was promised (`promised_by`) and when it actually arrived (`delivered_at`, blank if it never did).

## Boolean filtering

Exactly like NumPy masks: build a True/False Series, then index with it:

```python
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])

late = d[d["delivered_at"] > d["promised_by"]]
print(len(late), "of", len(d), "parcels arrived after the promised time")
print(f"That's {len(late) / len(d):.1%}")
print(late[["order_id", "carrier", "promised_by", "delivered_at"]].head(3))
```

Comparing two date columns works row by row, just like comparing numbers. A parcel that was never delivered has a missing `delivered_at`, and any comparison with a missing value is `False`, so failed deliveries are **not** in `late`. Whether they should count as late is a business decision you'll make in a moment.

Combine conditions with `&` (and), `|` (or) and `~` (not), each in parentheses:

```python
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])

late_or_failed = (d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])
print(f"Late or failed: {late_or_failed.mean():.1%}")

express_late = d[(d["service"] == "express") & late_or_failed]
print(len(express_late), "express parcels late or failed")

not_first_time = d[~(d["attempts"] == 1)]
print(len(not_first_time), "parcels needed more than one attempt")
```

`late_or_failed` is a Series of True/False values, so `.mean()` gives the share that are True. Naming a condition like this and reusing it keeps long filters readable.

## Useful helpers

```python
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])

south = ["Dartford", "Bristol"]
print(len(d[d["depot"].isin(south)]), "parcels from the two southern depots")

local = d[d["distance_km"].between(0, 20)]          # inclusive at both ends
print(len(local), "parcels travelled 20 km or less")

# query() lets you write conditions as a string, which can be more readable
print(d.query("attempts >= 3 and service == 'standard'").shape)
carrier = "Northline"
print(d.query("carrier == @carrier")["distance_km"].mean().round(1), "km on average")   # @ refers to a Python variable
```

`distance_km` has a few missing values (the carrier's feed didn't send them). `between`, like every comparison, is `False` for those rows, so they're silently left out of `local`. That's usually what you want, but count them with `d["distance_km"].isna().sum()` so you know.

## Setting values with loc

To change values for the rows that match a condition, use `loc[rows, column]` in a **single** step:

```python
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d["outcome"] = "on time"
d.loc[d["delivered_at"] > d["promised_by"], "outcome"] = "late"
d.loc[d["status"] == "failed", "outcome"] = "failed"
print(d["outcome"].value_counts())
```

The order of the assignments matters: a later one overwrites an earlier one, so the rarer, more serious label goes last.

:::warning Don't chain indexing when assigning
`d[d["attempts"] > 1]["outcome"] = "retried"` looks reasonable but does nothing: the first `[...]` creates a new object (a copy, under pandas 3's copy-on-write rules) and the assignment changes that copy. pandas will warn you. Always use `d.loc[condition, "column"] = value`.
:::

## Text columns: the .str accessor

String methods for a whole column live under `.str`. The product catalogue has plenty of text:

```python
import pandas as pd

products = pd.read_csv("data/products.csv")
names = products["product_name"]

print(names[names.str.contains("set")].tolist())
print(names[names.str.startswith("C")].tolist())
print(names.str.upper().head(3).tolist())
print(names.str.split(" ").str[0].head(3).tolist())     # first word of each name
print(names.str.len().max(), "characters in the longest name")

d = pd.read_csv("data/deliveries.csv")
reasons = d["failure_reason"].dropna()
print(reasons.str.replace("_", " ").str.capitalize().value_counts())
```

`str.contains("set")` is case-sensitive, so it misses "Set" at the start of a name. Pass `case=False` to ignore case. Missing values stay missing through `.str` methods, which is why the failure reasons are dropped first.

## Dates: the .dt accessor

Once a column holds real dates, `.dt` gives you their parts:

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"])
orders["weekday"] = orders["order_ts"].dt.day_name()
orders["hour"] = orders["order_ts"].dt.hour

print(orders["weekday"].value_counts())
print(orders["hour"].value_counts().sort_index().tail(6))      # evenings are busy
december = orders[orders["order_ts"].dt.month == 12]
print(len(december), "December orders")
print(orders[(orders["order_ts"] >= "2024-11-01") & (orders["order_ts"] < "2024-12-01")].shape)   # compare with date strings
```

For a range of dates, compare with strings and use a half-open range (`>=` the start, `<` the day after the end). `<= "2024-11-30"` would mean "up to midnight at the *start* of 30 November" and quietly drop that day's orders.

## Practice

:::exercise filt-carrier-report How reliable is a carrier?
Complete `carrier_report(d, carrier, max_km)`. `d` is the deliveries table with the three time columns parsed as dates. For parcels sent with `carrier` over a distance of **less than** `max_km`, return a dictionary:

- `"parcels"`: how many such parcels
- `"late_rate"`: the share that were late **or** failed (`status == "failed"`), rounded to 3 decimals
- `"avg_attempts"`: the average number of delivery attempts, rounded to 2 decimals

@@starter
import pandas as pd

def carrier_report(d, carrier, max_km):
    return {}

@@solution
import pandas as pd

def carrier_report(d, carrier, max_km):
    chosen = d[(d["carrier"] == carrier) & (d["distance_km"] < max_km)]
    late = (chosen["status"] == "failed") | (chosen["delivered_at"] > chosen["promised_by"])
    return {
        "parcels": len(chosen),
        "late_rate": round(late.mean(), 3),
        "avg_attempts": round(chosen["attempts"].mean(), 2),
    }

@@tests
import pandas as pd

def load():
    return pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])

def expected(d, carrier, max_km):
    c = d[(d["carrier"] == carrier) & (d["distance_km"] < max_km)]
    late = (c["status"] == "failed") | (c["delivered_at"] > c["promised_by"])
    return {"parcels": len(c), "late_rate": round(late.mean(), 3), "avg_attempts": round(c["attempts"].mean(), 2)}

def test_report():
    """Reports on one carrier's shorter deliveries"""
    d = load()
    got, exp = carrier_report(d, "Parcelway", 50), expected(d, "Parcelway", 50)
    assert got == exp, f"got {got}, expected {exp}"

def test_failed_count_as_late():
    """Failed deliveries count as late"""
    d = pd.DataFrame({"carrier": ["A", "A"], "distance_km": [5.0, 7.0], "status": ["failed", "delivered"], "attempts": [3, 1],
                      "promised_by": pd.to_datetime(["2024-01-04 21:00", "2024-01-04 21:00"]),
                      "delivered_at": pd.to_datetime([None, "2024-01-03 12:00"])})
    assert carrier_report(d, "A", 10) == {"parcels": 2, "late_rate": 0.5, "avg_attempts": 2.0}

def test_other_carrier():
    """Works for another carrier and distance"""
    d = load()
    assert carrier_report(d, "Northline", 30)["parcels"] == int(((d["carrier"] == "Northline") & (d["distance_km"] < 30)).sum())
:::

:::exercise filt-problem-deliveries Find the problem parcels
Complete `problem_deliveries(d)`. Return the deliveries that had a problem, sorted by `dispatched_at` (oldest first), with a new column `"problem"`:

- `"failed"` if `status` is `"failed"`,
- otherwise `"very late"` if it was delivered **more than 24 hours** after `promised_by`,
- otherwise `"retried"` if it needed more than one attempt.

Parcels with none of these problems are left out. Keep the original index labels.

@@starter
import pandas as pd

def problem_deliveries(d):
    return d

@@solution
import pandas as pd

def problem_deliveries(d):
    failed = d["status"] == "failed"
    very_late = d["delivered_at"] > d["promised_by"] + pd.Timedelta(hours=24)
    retried = d["attempts"] > 1
    out = d[failed | very_late | retried].copy()
    out["problem"] = "retried"
    out.loc[very_late, "problem"] = "very late"
    out.loc[failed, "problem"] = "failed"
    return out.sort_values("dispatched_at")

@@tests
import pandas as pd

def small():
    return pd.DataFrame({
        "status": ["delivered", "failed", "delivered", "delivered", "delivered"],
        "attempts": [1, 3, 2, 2, 1],
        "dispatched_at": pd.to_datetime(["2024-01-05", "2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"]),
        "promised_by": pd.to_datetime(["2024-01-08 21:00"] * 5),
        "delivered_at": pd.to_datetime(["2024-01-08 10:00", None, "2024-01-08 20:00", "2024-01-10 08:00", "2024-01-09 20:00"]),
    }, index=[10, 11, 12, 13, 14])

def test_labels():
    """Labels each problem, most serious first"""
    got = problem_deliveries(small())
    assert got.loc[11, "problem"] == "failed"
    assert got.loc[13, "problem"] == "very late", "late by more than a day beats retried"
    assert got.loc[12, "problem"] == "retried"
    assert 14 not in got.index, "23 hours late isn't 'very late'"
    assert 10 not in got.index, "on time, first attempt: no problem"

def test_sorted_and_index():
    """Sorted by dispatch time, keeping index labels"""
    got = problem_deliveries(small())
    assert list(got.index) == [11, 12, 13]

def test_real_file():
    """Every row in the real file has a problem label"""
    d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
    got = problem_deliveries(d)
    assert set(got["problem"]) == {"failed", "very late", "retried"}
    assert got["dispatched_at"].is_monotonic_increasing
    assert (got.loc[got["problem"] == "failed", "status"] == "failed").all()

@@hint
Build three boolean Series first. Filter with `failed | very_late | retried` and `.copy()`. Set every row to "retried", then overwrite with `loc` for "very late", then "failed", so the most serious label wins. `pd.Timedelta(hours=24)` adds a day to a datetime column.
:::

:::exercise filt-late-weekday Late parcels by weekday
Complete `late_by_weekday(d)`. Return a Series of the share of parcels that were late or failed, for each weekday name of `dispatched_at` (e.g. `"Monday"`), rounded to 3 decimals and sorted from highest to lowest.

You'll need `groupby`, which the next lessons cover in depth: `d.groupby("weekday")["late"].mean()` gives one share per weekday.

@@starter
import pandas as pd

def late_by_weekday(d):
    d = d.copy()
    return pd.Series(dtype=float)

@@solution
import pandas as pd

def late_by_weekday(d):
    d = d.copy()
    d["weekday"] = d["dispatched_at"].dt.day_name()
    d["late"] = (d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])
    return d.groupby("weekday")["late"].mean().round(3).sort_values(ascending=False)

@@tests
import pandas as pd

def test_weekdays():
    """Late share for each dispatch weekday"""
    d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
    got = late_by_weekday(d)
    late = (d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])
    exp = late.groupby(d["dispatched_at"].dt.day_name()).mean().round(3).sort_values(ascending=False)
    assert set(got.index) == {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}, f"weekdays found: {list(got.index)}"
    assert got.tolist() == exp.tolist(), "count failed parcels as late too"
    assert got.is_monotonic_decreasing
:::

:::quiz filtering-quiz Quick check
? Which correctly selects express parcels that failed?
- [ ] `d[d["service"] == "express" and d["status"] == "failed"]`
- [x] `d[(d["service"] == "express") & (d["status"] == "failed")]`
- [ ] `d["service" == "express"]`
> Use `&` with parentheses around each condition.

? `d[d["delivered_at"] > d["promised_by"]]` is meant to find every parcel with a delivery problem. What does it miss?
- [x] Parcels never delivered: their `delivered_at` is missing, and comparisons with missing values are False
- [ ] Nothing
- [ ] Parcels delivered on the promised day
> Decide explicitly how failed deliveries count, and add `| (d["status"] == "failed")` if they're late.

? What's the right way to set a column for some rows?
- [ ] `d[d["attempts"] > 1]["note"] = "retry"`
- [x] `d.loc[d["attempts"] > 1, "note"] = "retry"`
> Chained indexing modifies a temporary copy.

? You want November's orders. What's wrong with `(o["order_ts"] >= "2024-11-01") & (o["order_ts"] <= "2024-11-30")`?
- [x] It stops at midnight at the start of 30 November, dropping that day's orders
- [ ] Nothing
- [ ] You can't compare timestamps with strings
> Use `< "2024-12-01"` for the end: a half-open range.
:::
