---
title: "Project: an online shop's orders and deliveries"
summary: An end-to-end analysis for an operations director. Check the data, report trading in SQL, find out why deliveries got later, test whether late deliveries cost repeat customers, find products bought together, and write a one-page brief.
minutes: 150
kind: project
---

You've joined a small online homeware shop as its first analyst. It opened in January 2023, and the operations director, who isn't technical, has three questions for the board meeting:

1. How is the business doing? Is growth real, or just Christmas?
2. Last September we moved more parcels to a cheaper carrier at our two busiest depots. Did deliveries get worse?
3. Does a bad delivery cost us customers? If so, what is the switch really costing?

She'd also like an idea for the website: which products should be suggested together?

Your deliverable is a **one-page brief** she can read in three minutes, backed by analysis you could hand to another analyst. Each step below is a tested function; the cells around them do the exploring. You'll use the shop's four tables plus `deliveries.csv`, which has one row per dispatched order. The data is synthetic, built for this course, and money is in pence.

## Step 1: Check the data before you trust it

Every analysis starts by finding out what's wrong with the data. You already know some of this shop's problems from [SQL for analysis](/learn/data-analysis/sql-for-analysis). Here you'll make the checks a function, so they run again on next month's extract.

:::exercise co-quality A data quality report
Write `quality_report(orders, items, customers, deliveries)`. It receives the four tables as loaded by `pd.read_csv` (deliveries with `dispatched_at` and `delivered_at` parsed as dates) and returns a dictionary of plain ints:

- `"duplicate_order_rows"`: rows of `orders` that exactly repeat an earlier row
- `"orders_without_customer"`: distinct `order_id`s whose `customer_id` isn't in `customers`
- `"zero_quantity_lines"`: order lines with a quantity of 0 or less
- `"delivered_before_dispatch"`: deliveries whose `delivered_at` is earlier than `dispatched_at`

@@starter
import pandas as pd

def quality_report(orders, items, customers, deliveries):
    return {
        "duplicate_order_rows": 0,
        "orders_without_customer": 0,
        "zero_quantity_lines": 0,
        "delivered_before_dispatch": 0,
    }

@@solution
import pandas as pd

def quality_report(orders, items, customers, deliveries):
    unique = orders.drop_duplicates()
    orphans = unique.loc[~unique["customer_id"].isin(customers["customer_id"]), "order_id"]
    return {
        "duplicate_order_rows": int(orders.duplicated().sum()),
        "orders_without_customer": int(orphans.nunique()),
        "zero_quantity_lines": int((items["quantity"] <= 0).sum()),
        "delivered_before_dispatch": int((deliveries["delivered_at"] < deliveries["dispatched_at"]).sum()),
    }

@@tests
import pandas as pd

def _load():
    return (pd.read_csv("data/orders.csv"), pd.read_csv("data/order_items.csv"), pd.read_csv("data/customers.csv"),
            pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "delivered_at"]))

def test_real_files():
    """Finds the problems in the shop's files"""
    o, i, c, d = _load()
    got = quality_report(o, i, c, d)
    exp = {
        "duplicate_order_rows": int(o.duplicated().sum()),
        "orders_without_customer": int(o.loc[~o["customer_id"].isin(c["customer_id"]), "order_id"].nunique()),
        "zero_quantity_lines": int((i["quantity"] <= 0).sum()),
        "delivered_before_dispatch": int((d["delivered_at"] < d["dispatched_at"]).sum()),
    }
    assert got == exp, f"got {got}, expected {exp}"

def test_small_case():
    """Counts each problem correctly on a small example"""
    o = pd.DataFrame({"order_id": [1, 2, 2, 3, 3], "customer_id": [10, 99, 99, 11, 11], "status": ["completed"] * 5})
    o.loc[4, "status"] = "refunded"      # order 3 appears twice but the rows differ: not an exact duplicate
    i = pd.DataFrame({"order_id": [1, 2, 3], "quantity": [1, 0, -1]})
    c = pd.DataFrame({"customer_id": [10, 11]})
    d = pd.DataFrame({"dispatched_at": pd.to_datetime(["2024-01-01 17:00", "2024-01-01 17:00"]),
                      "delivered_at": pd.to_datetime(["2024-01-01 09:00", None])})
    got = quality_report(o, i, c, d)
    assert got == {"duplicate_order_rows": 1, "orders_without_customer": 1, "zero_quantity_lines": 2,
                   "delivered_before_dispatch": 1}, got
    assert all(type(v) is int for v in got.values()), "return plain ints"

@@hint
`orders.duplicated().sum()` counts exact repeats. For orphans, filter the de-duplicated orders with `~orders["customer_id"].isin(customers["customer_id"])` and count distinct order ids. Comparisons with a missing date are `False`, so failed deliveries aren't counted.
:::

What to do about each problem is a decision, and the brief should say what you decided:

- **Duplicate orders**: drop them. They're a loading fault, not real orders.
- **Orders without a customer**: keep them. They're real sales from customers who asked to be erased; leave them out only of analyses that need customer details, such as regions.
- **Zero-quantity lines**: they add nothing to revenue, so they're harmless here, but report the bug.
- **Deliveries before dispatch**: a scanner clock was wrong; leave those rows out of delivery timing.

## Step 2: Trading, in SQL

Revenue is the order lines' `quantity * unit_price_pence - discount_pence` for completed orders, as in [SQL for analysis](/learn/data-analysis/sql-for-analysis). Write the monthly trading table as a SQL query, because that's where a report like this would live at work.

:::exercise co-monthly-kpis Monthly trading table
Set `QUERY` to a SQLite query over tables `orders` and `order_items` (loaded unchanged, so remove duplicate orders) that returns one row per month, oldest first, for **completed** orders:

- `month`: `'YYYY-MM'`
- `orders`: number of orders
- `customers`: number of distinct customers
- `revenue_pence`: goods revenue
- `aov_pence`: average order value, `revenue_pence / orders`, rounded to a whole number of pence

@@starter
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
SELECT strftime('%Y-%m', order_ts) AS month, COUNT(*) AS orders
FROM orders
GROUP BY month
"""
print(pd.read_sql_query(QUERY, con).tail())

@@solution
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
WITH done AS (
    SELECT DISTINCT * FROM orders WHERE status = 'completed'
),
per_order AS (
    SELECT d.order_id, d.customer_id, strftime('%Y-%m', d.order_ts) AS month,
           SUM(i.quantity * i.unit_price_pence - i.discount_pence) AS revenue
    FROM done d JOIN order_items i ON i.order_id = d.order_id
    GROUP BY d.order_id, d.customer_id, month
)
SELECT month,
       COUNT(*) AS orders,
       COUNT(DISTINCT customer_id) AS customers,
       SUM(revenue) AS revenue_pence,
       ROUND(1.0 * SUM(revenue) / COUNT(*)) AS aov_pence
FROM per_order
GROUP BY month
ORDER BY month
"""
print(pd.read_sql_query(QUERY, con).tail())

@@tests
import sqlite3
import numpy as np
import pandas as pd

def _run():
    con = sqlite3.connect(":memory:")
    for table in ["orders", "order_items"]:
        pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)
    return pd.read_sql_query(QUERY, con)

def _expected():
    o = pd.read_csv("data/orders.csv").drop_duplicates()
    o = o[o["status"] == "completed"]
    i = pd.read_csv("data/order_items.csv")
    rev = (i["quantity"] * i["unit_price_pence"] - i["discount_pence"]).groupby(i["order_id"]).sum()
    o = o.assign(month=o["order_ts"].str[:7], revenue=o["order_id"].map(rev))
    t = o.groupby("month").agg(orders=("order_id", "size"), customers=("customer_id", "nunique"), revenue_pence=("revenue", "sum"))
    t["aov_pence"] = (t["revenue_pence"] / t["orders"]).round()
    return t.reset_index()

def test_columns():
    """One row per month with the five columns"""
    got = _run()
    assert list(got.columns) == ["month", "orders", "customers", "revenue_pence", "aov_pence"], list(got.columns)
    assert len(got) == 30 and got["month"].is_monotonic_increasing

def test_counts():
    """Orders and distinct customers per month"""
    got, exp = _run(), _expected()
    assert got["orders"].tolist() == exp["orders"].tolist(), "count each completed order once"
    assert got["customers"].tolist() == exp["customers"].tolist()

def test_money():
    """Revenue and average order value"""
    got, exp = _run(), _expected()
    assert got["revenue_pence"].tolist() == exp["revenue_pence"].tolist()
    assert np.allclose(got["aov_pence"], exp["aov_pence"], atol=1), "AOV is revenue divided by orders"
:::

Growth in a seasonal business has to be judged like for like. Compare the first half of 2025 with the first half of 2024, and draw each year's months on top of each other:

```python
import sqlite3
import matplotlib.pyplot as plt
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
pd.read_csv("data/order_items.csv").to_sql("order_items", con, index=False)

monthly = pd.read_sql_query("""
SELECT strftime('%Y', o.order_ts) AS year, CAST(strftime('%m', o.order_ts) AS INTEGER) AS month,
       COUNT(DISTINCT o.order_id) AS orders,
       SUM(i.quantity * i.unit_price_pence - i.discount_pence) / 100.0 AS revenue_gbp
FROM orders o JOIN order_items i ON i.order_id = o.order_id
WHERE o.status = 'completed'
GROUP BY year, month
""", con)

h1 = monthly[monthly["month"] <= 6].groupby("year")[["orders", "revenue_gbp"]].sum()
h1["aov_gbp"] = h1["revenue_gbp"] / h1["orders"]
print(h1.round(2))
growth = h1.loc["2025"] / h1.loc["2024"] - 1
print("H1 2025 vs H1 2024:", (growth * 100).round(1).to_dict())
by_month = monthly.pivot(index="month", columns="year", values="revenue_gbp")
print("Months of 2025 above the same month of 2024:", int((by_month["2025"] > by_month["2024"]).sum()), "of", int(by_month["2025"].notna().sum()))

fig, ax = plt.subplots(figsize=(8, 3.5))
for year, colour in [("2023", "#9ca3af"), ("2024", "#60a5fa"), ("2025", "#1d4ed8")]:
    part = monthly[monthly["year"] == year]
    ax.plot(part["month"], part["revenue_gbp"] / 1000, marker="o", color=colour, label=year)
ax.set_xticks(range(1, 13), ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"])
ax.set_ylabel("Revenue (£ thousands)")
ax.set_title("Monthly revenue by year: each year above the last")
ax.legend()
fig.tight_layout()
plt.show()
```

Revenue in the first half of 2025 is up 42.7% on the same months of 2024, mostly from more orders (up 35.7%); the average order value rose only 5.2%. All six months of 2025 are above the same months of 2024, so the growth isn't just Christmas.

## Step 3: Did deliveries get worse?

A delivery is **late** if it was delivered after its `promised_by` time, or never delivered at all (`status == "failed"`). Leave out the rows with impossible timestamps.

:::exercise co-late-rate Late rate by group
Write `late_rate(deliveries, by)`. `deliveries` has `dispatched_at`, `promised_by` and `delivered_at` parsed as dates, and `status`; `by` is a column name or a list of them. Drop rows delivered before they were dispatched, mark each remaining delivery late (failed, or delivered after `promised_by`), and return a DataFrame indexed by `by` with:

- `deliveries`: the number of deliveries
- `late_rate`: the share that were late, rounded to 3 decimal places

@@starter
import pandas as pd

def late_rate(deliveries, by):
    late = deliveries["delivered_at"] > deliveries["promised_by"]
    return deliveries.assign(late=late).groupby(by).agg(deliveries=("late", "size"), late_rate=("late", "mean")).round(3)

@@solution
import pandas as pd

def late_rate(deliveries, by):
    ok = deliveries[~(deliveries["delivered_at"] < deliveries["dispatched_at"])]
    late = (ok["status"] == "failed") | (ok["delivered_at"] > ok["promised_by"])
    out = ok.assign(late=late).groupby(by).agg(deliveries=("late", "size"), late_rate=("late", "mean"))
    return out.round({"late_rate": 3})

@@tests
import numpy as np
import pandas as pd

def _load():
    return pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])

def test_small_case():
    """Failed counts as late; impossible rows are dropped"""
    d = pd.DataFrame({
        "carrier": ["A", "A", "A", "B", "B"],
        "status": ["delivered", "delivered", "failed", "delivered", "delivered"],
        "dispatched_at": pd.to_datetime(["2024-01-01 17:00"] * 5),
        "promised_by": pd.to_datetime(["2024-01-04 21:00"] * 5),
        "delivered_at": pd.to_datetime(["2024-01-03 12:00", "2024-01-05 09:00", None, "2024-01-04 20:59", "2024-01-01 06:00"]),
    })
    got = late_rate(d, "carrier")
    assert got.loc["A", "deliveries"] == 3 and got.loc["A", "late_rate"] == round(2 / 3, 3), got
    assert got.loc["B", "deliveries"] == 1 and got.loc["B", "late_rate"] == 0.0, "drop deliveries made before dispatch"

def test_real_by_carrier():
    """Matches the shop's deliveries by carrier"""
    d = _load()
    ok = d[~(d["delivered_at"] < d["dispatched_at"])]
    late = (ok["status"] == "failed") | (ok["delivered_at"] > ok["promised_by"])
    exp = late.groupby(ok["carrier"]).mean().round(3)
    got = late_rate(d, "carrier")
    assert list(got.columns) == ["deliveries", "late_rate"], list(got.columns)
    assert np.allclose(got.loc[exp.index, "late_rate"], exp), got

def test_several_columns():
    """Works with a list of columns"""
    got = late_rate(_load(), ["depot", "carrier"])
    assert got.index.nlevels == 2 and ("Glasgow", "Northline") in got.index
:::

Start with the carriers, then look at the two depots that changed. September to June is compared with the same months a year earlier, so both periods contain one Black Friday and one Christmas:

```python
import numpy as np
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d = d[~(d["delivered_at"] < d["dispatched_at"])].copy()
d["late"] = (d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])
print(f"Overall late rate: {d['late'].mean():.1%} of {len(d):,} deliveries")
print(d.groupby("carrier")["late"].mean().round(3))

d["period"] = np.select(
    [d["dispatched_at"].between("2023-09-01", "2024-06-30 23:59"), d["dispatched_at"].between("2024-09-01", "2025-06-30 23:59")],
    ["Sep 23 - Jun 24", "Sep 24 - Jun 25"], default="other")
like_for_like = d[d["period"] != "other"]

print("\nLate rate by depot")
print(like_for_like.pivot_table(index="depot", columns="period", values="late", aggfunc="mean").round(3))
print("\nShare of parcels sent with Parcelway")
print(like_for_like.pivot_table(index="depot", columns="period", values="carrier", aggfunc=lambda s: (s == "Parcelway").mean()).round(2))
print("\nLate rate by carrier, Dartford and Coventry only")
two = like_for_like[like_for_like["depot"].isin(["Dartford", "Coventry"])]
print(two.pivot_table(index="carrier", columns="period", values="late", aggfunc="mean").round(3))
```

The story holds together. At Dartford and Coventry, Parcelway's share of parcels rose from about half to about 70%, and their late rates rose (Dartford from 16.5% to 21.6%, Coventry from 22.3% to 24.8%). Within each carrier, performance barely changed between the two periods. So the depots didn't get worse at their jobs: more parcels went to the carrier that is late about three times as often. Depots that didn't switch stayed roughly level, which is the comparison that rules out "everything got worse this year".

Peak season matters too. A chart of late rates by month and carrier shows when the gap is widest:

```python
import matplotlib.pyplot as plt
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d = d[~(d["delivered_at"] < d["dispatched_at"])].copy()
d["late"] = (d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])
monthly = d.pivot_table(index=pd.Grouper(key="dispatched_at", freq="MS"), columns="carrier", values="late", aggfunc="mean")

fig, ax = plt.subplots(figsize=(8, 3.5))
for carrier, colour in [("Parcelway", "#dc2626"), ("Northline", "#9ca3af"), ("Swiftpost", "#2563eb")]:
    ax.plot(monthly.index, monthly[carrier] * 100, label=carrier, color=colour, linewidth=2)
ax.axvline(pd.Timestamp("2024-09-01"), color="black", linestyle="--", linewidth=1)
ax.text(pd.Timestamp("2024-09-10"), 60, "more volume\nto Parcelway", fontsize=8)
ax.set_ylabel("Late or failed (%)")
ax.set_ylim(0, 72)
ax.set_title("Parcelway is late far more often, and much more so before Christmas")
ax.legend(loc="upper left")
fig.tight_layout()
plt.show()
```

## Step 4: Does a late delivery cost customers?

The director's real question is about money: if a late parcel makes customers less likely to come back, the cheaper carrier may not be cheaper. Compare customers whose **first** delivery was late with those whose first delivery was on time, and see how many ordered again within 90 days.

:::exercise co-first-delivery Repeat rate after the first delivery
Write `repeat_after_first(orders, deliveries, days=90, cutoff="2025-04-01")`. `orders` has `order_ts` parsed as dates and may contain duplicate rows; `deliveries` is as in the previous step.

1. Remove duplicate orders and cancelled orders.
2. Find each customer's first order (earliest `order_ts`), keeping only customers whose first order was **before** `cutoff` (so everyone has had `days` days to come back).
3. Join the first order to its delivery (dropping first orders with no usable delivery, including rows delivered before dispatch) and mark it late as before.
4. A customer **repeated** if they placed another non-cancelled order within `days` days after the first (`order_ts` later than the first and no more than `days` days after it).

Return a DataFrame indexed by `first_late` (`False`, `True`) with columns `customers` and `repeat_rate` (rounded to 3 decimal places).

@@starter
import pandas as pd

def repeat_after_first(orders, deliveries, days=90, cutoff="2025-04-01"):
    return pd.DataFrame({"customers": [0, 0], "repeat_rate": [0.0, 0.0]}, index=pd.Index([False, True], name="first_late"))

@@solution
import pandas as pd

def repeat_after_first(orders, deliveries, days=90, cutoff="2025-04-01"):
    valid = orders.drop_duplicates()
    valid = valid[valid["status"] != "cancelled"]
    first = valid.sort_values(["order_ts", "order_id"]).groupby("customer_id").head(1)
    first = first[first["order_ts"] < pd.Timestamp(cutoff)]

    ok = deliveries[~(deliveries["delivered_at"] < deliveries["dispatched_at"])]
    ok = ok.assign(first_late=(ok["status"] == "failed") | (ok["delivered_at"] > ok["promised_by"]))
    first = first.merge(ok[["order_id", "first_late"]], on="order_id", how="inner")

    later = valid.merge(first[["customer_id", "order_ts"]].rename(columns={"order_ts": "first_ts"}), on="customer_id")
    window = (later["order_ts"] > later["first_ts"]) & (later["order_ts"] <= later["first_ts"] + pd.Timedelta(days=days))
    repeaters = set(later.loc[window, "customer_id"])
    first["repeated"] = first["customer_id"].isin(repeaters)

    out = first.groupby("first_late").agg(customers=("repeated", "size"), repeat_rate=("repeated", "mean"))
    return out.round({"repeat_rate": 3})

@@tests
import pandas as pd

def _load():
    return (pd.read_csv("data/orders.csv", parse_dates=["order_ts"]),
            pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"]))

def _small():
    orders = pd.DataFrame({
        "order_id": [1, 2, 3, 4, 5, 6, 7, 7],
        "customer_id": [10, 10, 11, 11, 12, 12, 13, 13],
        "order_ts": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-01-05", "2024-06-01",
                                    "2024-01-10", "2024-01-12", "2025-05-01", "2025-05-01"]),
        "status": ["completed", "completed", "completed", "completed", "completed", "cancelled", "completed", "completed"],
    })
    deliveries = pd.DataFrame({
        "order_id": [1, 3, 5, 7],
        "status": ["delivered", "delivered", "failed", "delivered"],
        "dispatched_at": pd.to_datetime(["2024-01-01 17:00", "2024-01-05 17:00", "2024-01-10 17:00", "2025-05-01 17:00"]),
        "promised_by": pd.to_datetime(["2024-01-04 21:00", "2024-01-08 21:00", "2024-01-13 21:00", "2025-05-05 21:00"]),
        "delivered_at": pd.to_datetime(["2024-01-03 10:00", "2024-01-09 10:00", None, "2025-05-03 10:00"]),
    })
    return orders, deliveries

def test_small_case():
    """Customer 10 on time and came back; 11 late, came back too late; 12 failed and only cancelled after; 13 too recent"""
    got = repeat_after_first(*_small())
    assert got.loc[False, "customers"] == 1 and got.loc[False, "repeat_rate"] == 1.0, got
    assert got.loc[True, "customers"] == 2 and got.loc[True, "repeat_rate"] == 0.0, got

def test_real_data():
    """Late first deliveries come back less often in the shop's data"""
    got = repeat_after_first(*_load())
    assert list(got.columns) == ["customers", "repeat_rate"], list(got.columns)
    assert got["customers"].sum() > 3000
    assert got.loc[True, "repeat_rate"] < got.loc[False, "repeat_rate"]

def test_window_parameter():
    """A longer window gives higher repeat rates"""
    o, d = _load()
    assert (repeat_after_first(o, d, days=180, cutoff="2025-01-01")["repeat_rate"]
            > repeat_after_first(o, d, days=30, cutoff="2025-01-01")["repeat_rate"]).all()
:::

A gap between those two numbers isn't proof that late deliveries *cause* customers to leave. Customers whose first order was late differ in other ways: more of them ordered at peak season, when the shop recruits bargain hunters through Black Friday, and more of them live where Parcelway delivers. If peak-season customers come back less anyway, part of the gap is the season, not the parcel. A first check is to compare like with like, **within** season:

```python
import numpy as np
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
orders = orders[orders["status"] != "cancelled"]
d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d = d[~(d["delivered_at"] < d["dispatched_at"])]
d = d.assign(late=(d["status"] == "failed") | (d["delivered_at"] > d["promised_by"]))

first = orders.sort_values(["order_ts", "order_id"]).groupby("customer_id").head(1)
first = first[first["order_ts"] < "2025-04-01"].merge(d[["order_id", "late", "carrier"]], on="order_id")
later = orders.merge(first[["customer_id", "order_ts"]].rename(columns={"order_ts": "first_ts"}), on="customer_id")
came_back = later[(later["order_ts"] > later["first_ts"]) & (later["order_ts"] <= later["first_ts"] + pd.Timedelta(days=90))]
first["repeated"] = first["customer_id"].isin(came_back["customer_id"])
first["season"] = np.where(first["order_ts"].dt.month.isin([11, 12]), "Nov-Dec", "rest of year")

def summary(g):
    p, n = g["repeated"].mean(), len(g)
    return pd.Series({"customers": n, "repeat_rate": round(p, 3), "std_error": round(np.sqrt(p * (1 - p) / n), 3)})

table = first.groupby(["season", "late"])[["repeated"]].apply(summary)
print(table)
gaps = table["repeat_rate"].xs(False, level="late") - table["repeat_rate"].xs(True, level="late")
print("\nGap (on time minus late), points:", (gaps * 100).round(1).to_dict())
print("Late first deliveries by season:", first.groupby("season")["late"].mean().round(3).to_dict())
print("All seasons:", first.groupby("late")["repeated"].mean().round(3).to_dict())
```

The gap holds within each season, and it's several times its standard error in both, so chance is an unlikely explanation. That makes "a late first delivery costs repeat custom" a reasonable working conclusion, though not a proven cause: region, carrier and what people bought could still differ between the groups. The way to settle it would be an experiment, such as randomly assigning some orders to each carrier for a month; Phase 4 covers experiments, and Phase 6 the methods for estimating effects from data like this.

You can still size the cost, as long as you say it's an estimate built on that assumption:

```python
import numpy as np
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
orders = orders[orders["status"] != "cancelled"]
items = pd.read_csv("data/order_items.csv")
d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d = d[~(d["delivered_at"] < d["dispatched_at"])]
d = d.assign(late=(d["status"] == "failed") | (d["delivered_at"] > d["promised_by"]))

first = orders.sort_values(["order_ts", "order_id"]).groupby("customer_id").head(1)
first = first.merge(d[["order_id", "late", "depot", "carrier"]], on="order_id")
recent = first[first["order_ts"].between("2024-09-01", "2025-06-30 23:59")]

# extra late first deliveries at the two depots, compared with the old carrier mix
two = recent[recent["depot"].isin(["Dartford", "Coventry"])]
rates = two.groupby("carrier")["late"].mean()
old_mix = {"Swiftpost": 0.5, "Parcelway": 0.5}         # roughly the mix before September 2024
new_mix = two["carrier"].value_counts(normalize=True)
extra_late_share = sum(new_mix.get(c, 0) * rates[c] for c in rates.index) - sum(old_mix[c] * rates[c] for c in old_mix)
extra_late = extra_late_share * len(two)

gap = 0.12                                              # repeat-rate gap from the analysis above, rounded
revenue = (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]).groupby(items["order_id"]).sum()
aov = orders["order_id"].map(revenue).mean() / 100
print(f"New customers at Dartford and Coventry, Sep 24 - Jun 25: {len(two)}")
all_parcels = d[d["depot"].isin(["Dartford", "Coventry"]) & d["dispatched_at"].between("2024-09-01", "2025-06-30 23:59")]
print(f"All parcels from those depots in that period: {len(all_parcels)}, so about {extra_late_share * len(all_parcels):.0f} extra late ones")
print(f"Extra late first deliveries from the new mix: {extra_late:.0f}")
print(f"Customers lost within 90 days (at a {gap:.0%} gap): {extra_late * gap:.0f}")
print(f"Average order value: £{aov:.2f}")
```

Six customers is small, and it's a lower bound: it counts only new customers' first parcels and only the next 90 days, while about 114 extra parcels in all arrived late, many of them to existing customers. Even so, the cost in lost repeat orders is modest, and it needs weighing against what the cheaper carrier saves per parcel, which isn't in this data (finance has it). A brief should give the director both halves and the assumptions behind the estimate.

## Step 5: Products bought together

For "customers also bought" suggestions, count how often two products appear in the same order. Raw counts favour popular products, so measure **lift**: how much more often the pair appears than if the two were bought independently.

$$
\text{lift}(A, B) = \frac{P(A \text{ and } B)}{P(A)\,P(B)}
$$

A lift of 1 means no association; 5 means the pair appears five times as often as chance would predict.

:::exercise co-pairs Pairs with the highest lift
Write `top_pairs(items, products, n, min_orders=20)`. Using every order in `items` (each product counted once per order, whatever its quantity), compute for every pair of products that appear together in at least `min_orders` orders:

- `product_a`, `product_b`: the two product **names**, with `product_a` the one with the lower `product_id`
- `orders`: the number of orders containing both
- `lift`: `P(A and B) / (P(A) * P(B))`, where each probability is a share of all orders in `items`, rounded to 2 decimal places

Return the `n` pairs with the highest lift (ties broken by more `orders`), with a fresh 0, 1, 2... index.

@@starter
import pandas as pd

def top_pairs(items, products, n, min_orders=20):
    return pd.DataFrame(columns=["product_a", "product_b", "orders", "lift"])

@@solution
import pandas as pd

def top_pairs(items, products, n, min_orders=20):
    baskets = items[["order_id", "product_id"]].drop_duplicates()
    total = baskets["order_id"].nunique()
    share = baskets["product_id"].value_counts() / total
    pairs = baskets.merge(baskets, on="order_id", suffixes=("_a", "_b"))
    pairs = pairs[pairs["product_id_a"] < pairs["product_id_b"]]
    counts = pairs.groupby(["product_id_a", "product_id_b"]).size().rename("orders").reset_index()
    counts = counts[counts["orders"] >= min_orders]
    counts["lift"] = (counts["orders"] / total / (counts["product_id_a"].map(share) * counts["product_id_b"].map(share))).round(2)
    names = products.set_index("product_id")["product_name"]
    counts["product_a"] = counts["product_id_a"].map(names)
    counts["product_b"] = counts["product_id_b"].map(names)
    top = counts.sort_values(["lift", "orders"], ascending=False).head(n)
    return top[["product_a", "product_b", "orders", "lift"]].reset_index(drop=True)

@@tests
import numpy as np
import pandas as pd

def test_small_case():
    """Lift on a tiny example"""
    items = pd.DataFrame({"order_id": [1, 1, 2, 2, 3, 4, 4], "product_id": [1, 2, 1, 2, 3, 1, 1], "quantity": 1})
    products = pd.DataFrame({"product_id": [1, 2, 3], "product_name": ["Mug", "Teapot", "Kite"]})
    got = top_pairs(items, products, 5, min_orders=1)
    assert len(got) == 1, got
    row = got.iloc[0]
    # 4 orders; mug in 3, teapot in 2, both in 2: lift = 0.5 / (0.75 * 0.5)
    assert (row["product_a"], row["product_b"], row["orders"]) == ("Mug", "Teapot", 2)
    assert row["lift"] == round(0.5 / (0.75 * 0.5), 2)

def test_real_data():
    """The shop's strongest pairs"""
    items, products = pd.read_csv("data/order_items.csv"), pd.read_csv("data/products.csv")
    got = top_pairs(items, products, 5)
    assert list(got.columns) == ["product_a", "product_b", "orders", "lift"], list(got.columns)
    assert len(got) == 5 and got["lift"].is_monotonic_decreasing
    assert (got["orders"] >= 20).all()
    b = items[["order_id", "product_id"]].drop_duplicates()
    ids = products.set_index("product_name")["product_id"]
    a_id, b_id = ids[got.loc[0, "product_a"]], ids[got.loc[0, "product_b"]]
    both = b[b["product_id"] == a_id]["order_id"].isin(b[b["product_id"] == b_id]["order_id"]).sum()
    total = b["order_id"].nunique()
    exp = both / total / ((b["product_id"] == a_id).sum() / total * (b["product_id"] == b_id).sum() / total)
    assert got.loc[0, "orders"] == both and abs(got.loc[0, "lift"] - round(exp, 2)) < 0.006

@@hint
Keep one row per order and product, merge that table with itself on `order_id`, and keep rows where the first product id is smaller than the second. Count the pairs, filter by `min_orders`, then divide each pair's share of orders by the product of the two products' shares.
:::

```python
import pandas as pd

items, products = pd.read_csv("data/order_items.csv"), pd.read_csv("data/products.csv")
baskets = items[["order_id", "product_id"]].drop_duplicates()
total = baskets["order_id"].nunique()
share = baskets["product_id"].value_counts() / total
pairs = baskets.merge(baskets, on="order_id", suffixes=("_a", "_b"))
pairs = pairs[pairs["product_id_a"] < pairs["product_id_b"]]
counts = pairs.groupby(["product_id_a", "product_id_b"]).size().rename("orders").reset_index()
counts = counts[counts["orders"] >= 20]
counts["lift"] = counts["orders"] / total / (counts["product_id_a"].map(share) * counts["product_id_b"].map(share))
names = products.set_index("product_id")["product_name"]
counts["pair"] = counts["product_id_a"].map(names) + " + " + counts["product_id_b"].map(names)
print(f"{total:,} orders, {(baskets.groupby('order_id').size() > 1).mean():.0%} with more than one product")
print(counts.sort_values("lift", ascending=False)[["pair", "orders", "lift"]].head(8).round(1).to_string(index=False))
```

These pairs are obvious once you see them (a cafetière and a coffee grinder), which is reassuring: lift finds real complements, not noise, as long as you require enough orders. Without the `min_orders` threshold, pairs bought together once by one customer would top the list with enormous lifts.

## Step 6: Write the brief

The director will read one page. It should lead with answers, give each claim one number, show one chart, say what you'd do, and be honest about what the data can't tell her. Definitions and method go in an appendix, not in her way.

Here's an example built from the numbers above. Yours should be in your own words, from your own run.

:::note Example brief
**Trading and deliveries, January 2023 to June 2025**

**The business is growing, and not just at Christmas.** Revenue for January to June 2025 was 43% higher than the same months of 2024, mostly from more orders rather than bigger baskets. Every month this year has beaten the same month last year.

**Deliveries got later at Dartford and Coventry after September's carrier change.** Late or failed deliveries at Dartford rose from 16.5% to 21.6% of parcels, comparing September-June with the year before, and at Coventry from 22.3% to 24.8%. The depots didn't get worse: Parcelway, which now carries about 70% of their parcels, is late about three times as often as Swiftpost, and far more often in the weeks before Christmas.

**Late deliveries probably cost us repeat customers.** Customers whose first parcel arrived late were about 12 percentage points less likely to order again within 90 days (22% against 34%), in and out of peak season. We can't prove the delivery caused this, but it's consistent everywhere we looked. A cautious estimate is that the switch has cost a handful of new customers so far, and more among existing ones that we can't yet measure (see the appendix).

**Recommendations.**
1. Ask finance to compare Parcelway's saving per parcel with the customers it's costing, before renewing the contract.
2. At minimum, move peak season (20 November to Christmas) back to Swiftpost: that's when Parcelway's lateness is worst and when most new customers arrive.
3. Add "customers also bought" suggestions using the strongest product pairs (for example, cafetière and coffee grinder).

**Caveats.** We cleaned the data first: 38 duplicated orders removed, and erased customers' orders kept in the revenue figures. The customer effect is an association, not a measured cause; a one-month trial that assigns parcels to carriers at random would measure it properly.
:::

What makes it work: the first sentence of each paragraph is the finding; every number is one she can repeat in the meeting; the recommendations follow from the findings and say who acts; the uncertainty is stated once, plainly, without hedging every sentence.

Check your own brief against these questions before sending it:

- Could the director act on it without asking you what a term means?
- Does every number have a comparison (versus last year, versus the other carrier)?
- Have you said what you *don't* know, and how to find out?
- Would another analyst get the same numbers from your code?

:::tip Take it further
Re-run the analysis by region, by acquisition channel (do referral customers really stay longer?), or for refunds instead of repeat orders. Or load all five tables into DuckDB and write the whole trading pack as SQL, the way a team would schedule it.
:::

:::quiz co-quiz Check your judgement
? Late rates at Dartford rose after the carrier change, but this year also had a stormier winter. Which comparison best isolates the carrier change?
- [ ] Dartford this year against Dartford last year
- [x] Each carrier's late rate within Dartford before and after, plus depots that didn't change carriers over the same months
- [ ] Dartford against Glasgow this year
> Compare like with like: within carrier, and against a control group that had the same weather but no change.

? Customers whose first parcel was late came back less often. Why isn't that proof that lateness drives them away?
- [x] Late first parcels cluster in peak season and certain regions, whose customers may come back less anyway
- [ ] The sample is too large
- [ ] Repeat rates can't be compared between groups
> Check within groups (here, season) and say plainly that it's an association. An experiment would settle it.

? Why is "Cafetière + Coffee grinder bought together in 92 orders" a weaker basis for a recommendation than its lift?
- [x] Raw counts favour popular products; lift compares the pair with what chance alone would produce
- [ ] 92 is too small to matter
- [ ] Counts can't be computed from order lines
> High lift with enough orders is the signal; high counts alone may just mean both products are popular.

? Which opening line suits a one-page brief for a non-technical director?
- [ ] "Using SQL window functions and a stratified cohort analysis, we examined..."
- [x] "Revenue is up 43% on last year, but the cheaper carrier is making deliveries later."
- [ ] "There are 10,699 rows in the orders table."
> Lead with the finding and its size. Method and caveats go below or in an appendix.
:::

## What's next

[Checkpoint: Data Analysis](/learn/data-analysis/checkpoint) tests the whole phase. Phase 4 then builds the statistics this project kept bumping into: how sure you can be about a 12-point gap, and how to design the experiment that would settle it.
