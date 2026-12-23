---
title: "Checkpoint: Data Analysis"
summary: Prove you can load, clean, reshape, query, analyse and chart data with NumPy, pandas, SQL and Matplotlib, including data too big to load at once.
minutes: 90
kind: checkpoint
---

**Passing standard:** all five exercises pass, and you score at least 8/10 on the first quiz and 5/6 on the second.

:::quiz phase3-final Phase 3 quiz
? `X` has shape (1000, 5). What's the shape of `X.mean(axis=0)`?
- [x] (5,)
- [ ] (1000,)
- [ ] (1000, 5)
> One mean per column.

? Which line correctly keeps rows where `odds` is below 2 **or** above 5?
- [ ] `df[df.odds < 2 or df.odds > 5]`
- [x] `df[(df.odds < 2) | (df.odds > 5)]`
- [ ] `df[df.odds < 2 | df.odds > 5]`
> Use `|` and parentheses.

? What does `df.groupby("Team")["Goals"].transform("mean")` return?
- [ ] One row per team
- [x] A Series the same length as `df`, with each row's team average
- [ ] A DataFrame of all teams' goals
> `transform` broadcasts group results back to every row.

? A `pd.to_datetime(..., dayfirst=True, format="mixed")` call parses `"2023-05-07"`. What's the risk?
- [x] It may be read as 5 July instead of 7 May
- [ ] It raises an error
- [ ] None
> Parse known formats explicitly.

? You merged matches (1,140 rows) with a ratings table and got 2,280 rows. Most likely?
- [x] The ratings table has duplicate keys
- [ ] The merge worked correctly
- [ ] pandas doubled the data for performance
> Check uniqueness of keys, or use `validate=`.

? Which feature is safe to use when predicting a match before kickoff?
- [ ] The team's average goals over the whole season
- [x] The team's average goals over its previous 5 matches
- [ ] The number of goals in this match
> Only information available before kickoff is allowed.

? What does `fx["Close"].pct_change()` compute?
- [x] Each day's return relative to the previous day
- [ ] The cumulative return since the start
- [ ] The percentage of days with a rise
> The first value is NaN.

? Which chart compares the average home goals of 20 teams?
- [x] A sorted (horizontal) bar chart
- [ ] A line chart
- [ ] A pie chart
> Bars compare categories; sorting makes them easy to read.

? What does it mean for a forecaster to be well calibrated?
- [x] Events they call 60% happen about 60% of the time
- [ ] They're always right
- [ ] Their forecasts are always close to 50%
> Calibration is essential for betting models: probabilities must mean what they say.

? What is `pd.Series([1, None, 3]).mean()`?
- [x] 2.0
- [ ] NaN
- [ ] 1.33
> pandas skips missing values by default.
:::

:::exercise cp3-clean Clean a sales export
A CSV export of orders has messy columns. Complete `clean_orders(raw)` to return a DataFrame with:

- `order_id` as int
- `customer` stripped and title-cased
- `amount` as float (values look like `"£1,234.50"`; anything unparseable becomes NaN)
- `date` as datetime (all values are day-first like `"03/04/2024"`; unparseable values become NaT)
- rows with a missing `amount` **dropped**, and exact duplicate rows removed
- sorted by `date`, with a fresh 0, 1, 2... index

@@starter
import pandas as pd

def clean_orders(raw):
    return raw

@@solution
import pandas as pd

def clean_orders(raw):
    df = raw.drop_duplicates().copy()
    df["order_id"] = df["order_id"].astype(int)
    df["customer"] = df["customer"].str.strip().str.title()
    df["amount"] = pd.to_numeric(df["amount"].str.replace("£", "", regex=False).str.replace(",", "", regex=False), errors="coerce")
    df["date"] = pd.to_datetime(df["date"], format="%d/%m/%Y", errors="coerce")
    return df.dropna(subset=["amount"]).sort_values("date").reset_index(drop=True)

@@tests
import pandas as pd

RAW = pd.DataFrame({
    "order_id": ["3", "1", "2", "2", "4"],
    "customer": [" ada lovelace", "ALAN TURING ", "grace hopper", "grace hopper", "ken"],
    "amount": ["£1,234.50", "£20", "n/a", "n/a", "£5.25"],
    "date": ["03/04/2024", "01/02/2024", "15/03/2024", "15/03/2024", "bad"],
})

def test_result():
    """Cleans, drops and sorts"""
    out = clean_orders(RAW)
    assert out["order_id"].tolist() == [1, 3, 4], out["order_id"].tolist()
    assert out["customer"].tolist() == ["Alan Turing", "Ada Lovelace", "Ken"]
    assert out["amount"].tolist() == [20.0, 1234.5, 5.25]
    assert out["date"].iloc[0] == pd.Timestamp("2024-02-01") and out["date"].iloc[1] == pd.Timestamp("2024-04-03")
    assert pd.isna(out["date"].iloc[2])
    assert list(out.index) == [0, 1, 2]
:::

Customers found through different channels behave differently, and marketing budgets depend on it.

:::exercise cp3-channel-loyalty Loyalty by acquisition channel
Complete `channel_loyalty(orders, customers)` for the online shop. `orders` is `orders.csv` as loaded (it contains duplicate rows) and `customers` is `customers.csv`.

1. Remove duplicate orders and cancelled orders.
2. Count each customer's remaining orders, and attach their `acquisition_channel`. Leave out orders whose customer isn't in `customers`.
3. Return a DataFrame indexed by `acquisition_channel` with:
   - `customers`: customers with at least one order
   - `repeat_rate`: the share of those with **two or more** orders, rounded to 3 decimals
   - `orders_per_customer`: average orders per customer, rounded to 2 decimals

Sort by `repeat_rate`, highest first.

@@starter
import pandas as pd

def channel_loyalty(orders, customers):
    merged = orders.merge(customers, on="customer_id")
    return merged.groupby("acquisition_channel").agg(customers=("customer_id", "nunique"))

@@solution
import pandas as pd

def channel_loyalty(orders, customers):
    valid = orders.drop_duplicates()
    valid = valid[valid["status"] != "cancelled"]
    per_customer = valid.groupby("customer_id").size().rename("orders").reset_index()
    per_customer = per_customer.merge(customers[["customer_id", "acquisition_channel"]], on="customer_id",
                                      how="inner", validate="one_to_one")
    out = per_customer.groupby("acquisition_channel").agg(
        customers=("orders", "size"),
        repeat_rate=("orders", lambda n: (n >= 2).mean()),
        orders_per_customer=("orders", "mean"),
    )
    out = out.round({"repeat_rate": 3, "orders_per_customer": 2})
    return out.sort_values("repeat_rate", ascending=False)

@@tests
import pandas as pd

def test_small_case():
    """Duplicates and cancelled orders don't count; unknown customers are left out"""
    orders = pd.DataFrame({
        "order_id": [1, 1, 2, 3, 4, 5, 6],
        "customer_id": [10, 10, 10, 11, 11, 12, 99],
        "status": ["completed", "completed", "refunded", "completed", "cancelled", "completed", "completed"],
    })
    customers = pd.DataFrame({"customer_id": [10, 11, 12, 13], "acquisition_channel": ["social", "social", "referral", "social"]})
    got = channel_loyalty(orders, customers)
    assert list(got.columns) == ["customers", "repeat_rate", "orders_per_customer"], list(got.columns)
    assert got.loc["social"].tolist() == [2, 0.5, 1.5], got.loc["social"].tolist()
    assert got.loc["referral"].tolist() == [1, 0.0, 1.0]
    assert list(got.index) == ["social", "referral"]

def test_real_files():
    """Matches the shop's data"""
    o, c = pd.read_csv("data/orders.csv"), pd.read_csv("data/customers.csv")
    got = channel_loyalty(o, c)
    v = o.drop_duplicates()
    v = v[v["status"] != "cancelled"]
    n = v.groupby("customer_id").size()
    n = n[n.index.isin(c["customer_id"])]
    ch = c.set_index("customer_id")["acquisition_channel"].reindex(n.index)
    exp = (n >= 2).groupby(ch).mean().round(3)
    assert got["customers"].sum() == len(n), "count customers with at least one valid order"
    assert all(abs(got.loc[k, "repeat_rate"] - exp[k]) < 1e-9 for k in exp.index), got
    assert got["repeat_rate"].is_monotonic_decreasing

@@hint
De-duplicate and drop cancelled orders first, then `groupby("customer_id").size()` gives orders per customer. Merge that with the customers' channel (an inner merge leaves out unknown customers), and aggregate by channel: `(n >= 2).mean()` is the repeat rate.
:::

:::exercise cp3-volatility Volatility regimes
Complete `volatility_regimes(fx, window)` for a DataFrame with a date index and a `Close` column. Return a DataFrame with:

- `Return`: daily percentage change
- `Vol`: rolling standard deviation of `Return` over `window` days, **shifted by one day** (so each day only uses past data)
- `Regime`: `"high"` where `Vol` is above the median of all `Vol` values **up to and including that day** (an expanding median), `"low"` where it's at or below, and missing (NaN) where `Vol` is NaN

Comparing with the median of the whole series would use future volatility to label the past, which is exactly the leak the shift is there to prevent.

@@starter
import pandas as pd

def volatility_regimes(fx, window):
    out = fx.copy()
    return out

@@solution
import numpy as np
import pandas as pd

def volatility_regimes(fx, window):
    out = fx.copy()
    out["Return"] = out["Close"].pct_change()
    out["Vol"] = out["Return"].rolling(window).std().shift(1)
    median_so_far = out["Vol"].expanding().median()
    out["Regime"] = np.where(out["Vol"] > median_so_far, "high", "low")
    out.loc[out["Vol"].isna(), "Regime"] = np.nan
    return out

@@tests
import numpy as np
import pandas as pd

def load():
    return pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"], index_col="Date")

def test_vol_shifted():
    """Vol is the shifted rolling std"""
    fx = load()
    out = volatility_regimes(fx, 20)
    exp = fx["Close"].pct_change().rolling(20).std().shift(1)
    assert np.allclose(out["Vol"].dropna(), exp.dropna())
    assert out["Vol"].isna().sum() == exp.isna().sum()

def test_regimes():
    """Regimes split at the median of the volatility seen so far"""
    out = volatility_regimes(load(), 20)
    valid = out.dropna(subset=["Vol"])
    so_far = out["Vol"].expanding().median()[valid.index]
    assert set(valid["Regime"]) == {"high", "low"}
    assert ((valid["Regime"] == "high") == (valid["Vol"] > so_far)).all(), "compare with the expanding median, not the overall one"
    assert out.loc[out["Vol"].isna(), "Regime"].isna().all()

def test_no_future():
    """A day's regime doesn't change when later data is removed"""
    fx = load()
    full = volatility_regimes(fx, 20)
    early = volatility_regimes(fx.iloc[:600], 20)
    assert (early["Regime"].dropna() == full["Regime"].iloc[:600].dropna()).all()
:::

:::exercise cp3-sql-second-order Time to a second order
Set `QUERY` to a SQLite query over the shop's `orders` table (loaded unchanged, so it has duplicate rows). Using de-duplicated orders that weren't cancelled, return one row for each customer whose **first** order was placed in **2024** and who placed a **second** order, with:

- `customer_id`
- `first_order` and `second_order`: the `order_ts` of their first and second orders
- `days_between`: the days between them (use `julianday`), rounded to 1 decimal place

Order by `customer_id`. If two orders share a timestamp, the one with the lower `order_id` comes first.

@@starter
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").to_sql("orders", con, index=False)

QUERY = """
SELECT customer_id, MIN(order_ts) AS first_order, MAX(order_ts) AS second_order, 0.0 AS days_between
FROM orders
GROUP BY customer_id
"""
print(pd.read_sql_query(QUERY, con).head())

@@solution
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").to_sql("orders", con, index=False)

QUERY = """
WITH valid AS (
    SELECT DISTINCT * FROM orders WHERE status <> 'cancelled'
),
numbered AS (
    SELECT customer_id, order_ts,
           ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_ts, order_id) AS n
    FROM valid
),
pairs AS (
    SELECT f.customer_id, f.order_ts AS first_order, s.order_ts AS second_order
    FROM numbered f JOIN numbered s ON s.customer_id = f.customer_id AND s.n = 2
    WHERE f.n = 1
)
SELECT customer_id, first_order, second_order,
       ROUND(julianday(second_order) - julianday(first_order), 1) AS days_between
FROM pairs
WHERE first_order >= '2024-01-01' AND first_order < '2025-01-01'
ORDER BY customer_id
"""
print(pd.read_sql_query(QUERY, con).head())

@@tests
import sqlite3
import numpy as np
import pandas as pd

def _run():
    con = sqlite3.connect(":memory:")
    pd.read_csv("data/orders.csv").to_sql("orders", con, index=False)
    return pd.read_sql_query(QUERY, con)

def _expected():
    o = pd.read_csv("data/orders.csv").drop_duplicates()
    o = o[o["status"] != "cancelled"].sort_values(["customer_id", "order_ts", "order_id"])
    o["n"] = o.groupby("customer_id").cumcount() + 1
    first = o[o["n"] == 1].set_index("customer_id")["order_ts"]
    second = o[o["n"] == 2].set_index("customer_id")["order_ts"]
    t = pd.DataFrame({"first_order": first, "second_order": second}).dropna()
    t = t[(t["first_order"] >= "2024-01-01") & (t["first_order"] < "2025-01-01")]
    days = (pd.to_datetime(t["second_order"]) - pd.to_datetime(t["first_order"])).dt.total_seconds() / 86400
    return t.assign(days_between=days).reset_index()

def test_columns_and_customers():
    """One row per 2024 customer with a second order"""
    got, exp = _run(), _expected()
    assert list(got.columns) == ["customer_id", "first_order", "second_order", "days_between"], list(got.columns)
    assert got["customer_id"].tolist() == exp["customer_id"].tolist(), f"got {len(got)} customers, expected {len(exp)}"

def test_orders():
    """The first and second valid orders (duplicates and cancellations removed)"""
    got, exp = _run(), _expected()
    assert got["first_order"].tolist() == exp["first_order"].tolist()
    assert got["second_order"].tolist() == exp["second_order"].tolist(), "a duplicated row isn't a second order"

def test_days():
    """Days between the two orders"""
    got, exp = _run(), _expected()
    assert np.allclose(got["days_between"], exp["days_between"].round(1), atol=0.11)
:::

:::exercise cp3-chunked-waits Waiting times, chunk by chunk
Complete `waits_by_triage(path, chunksize)`. The CSV at `path` has the emergency department's columns, including `triage_category` and `wait_minutes`. Read it **in chunks** of `chunksize` rows, loading only those two columns, and return a DataFrame indexed by `triage_category` (as integers, in order) with:

- `visits`: number of visits
- `mean_wait`: mean `wait_minutes`, rounded to 1 decimal place
- `max_wait`: the longest `wait_minutes`

Visits without a triage category are left out. The result must equal what you'd get by loading the whole file.

@@starter
import pandas as pd

def waits_by_triage(path, chunksize):
    df = pd.read_csv(path)
    out = df.groupby("triage_category")["wait_minutes"].agg(visits="size", mean_wait="mean", max_wait="max")
    return out.round({"mean_wait": 1})

@@solution
import pandas as pd

def waits_by_triage(path, chunksize):
    parts = []
    for chunk in pd.read_csv(path, usecols=["triage_category", "wait_minutes"], chunksize=chunksize):
        parts.append(chunk.groupby("triage_category")["wait_minutes"].agg(["size", "sum", "max"]))
    combined = pd.concat(parts).groupby(level=0).agg({"size": "sum", "sum": "sum", "max": "max"})
    combined.index = combined.index.astype(int)
    out = pd.DataFrame({
        "visits": combined["size"],
        "mean_wait": (combined["sum"] / combined["size"]).round(1),
        "max_wait": combined["max"],
    })
    out.index.name = "triage_category"
    return out.sort_index()

@@tests
import numpy as np
import pandas as pd

def _expected():
    ed = pd.read_csv("data/ed_visits.csv").dropna(subset=["triage_category"])
    g = ed.groupby(ed["triage_category"].astype(int))["wait_minutes"]
    return pd.DataFrame({"visits": g.size(), "mean_wait": g.mean().round(1), "max_wait": g.max()})

def test_matches_full_read():
    """Same answer as loading the whole file"""
    got, exp = waits_by_triage("data/ed_visits.csv", 1500), _expected()
    assert list(got.index) == [1, 2, 3, 4, 5], list(got.index)
    assert got["visits"].tolist() == exp["visits"].tolist()
    assert np.allclose(got["mean_wait"], exp["mean_wait"], atol=0.051), "combine sums and counts, not chunk means"
    assert got["max_wait"].tolist() == exp["max_wait"].tolist()

def test_chunk_sizes():
    """Works with small and large chunks"""
    exp = _expected()
    for size in [700, 100_000]:
        got = waits_by_triage("data/ed_visits.csv", size)
        assert np.allclose(got["mean_wait"], exp["mean_wait"], atol=0.051), size

def test_reads_in_chunks():
    """Reads in chunks, loading only the columns it needs"""
    assert "chunksize" in source and "usecols" in source
:::

:::quiz phase3-sql-scale SQL, scale and time
? A SQL query joins `orders` to `order_items` and sums `orders.shipping_pence`. The total is too high. Why?
- [x] Each order's shipping is repeated once per order line by the join
- [ ] SQL sums integers incorrectly
- [ ] The join should be a `CROSS JOIN`
> Aggregate to one row per order before joining, or sum order-level columns from the orders table alone.

? Which finds customers who have never ordered?
- [x] `customers LEFT JOIN orders ... WHERE orders.order_id IS NULL`
- [ ] `customers INNER JOIN orders ... WHERE orders.order_id IS NULL`
- [ ] `customers WHERE customer_id NOT IN (SELECT customer_id FROM orders WHERE ...)` when that column can be NULL
> An anti-join keeps unmatched rows; an inner join can't produce them, and `NOT IN` returns nothing if the list contains a NULL.

? You need the average order value per region from a 40 GB order history on a 16 GB laptop. What's the sensible plan?
- [ ] `pd.read_csv` the whole file, then `groupby`
- [x] Convert it once to Parquet and run a DuckDB query (or a chunked pandas read of only the needed columns)
- [ ] Average each chunk's averages
> Load less and let an engine stream it. Averages of averages are wrong when chunks differ in size.

? A timestamp column holds values like `2024-10-27T01:22:00+01:00` and `2024-10-27T01:18:00+00:00`. How should you parse it?
- [x] `pd.to_datetime(col, utc=True)`, then `tz_convert` to local time for reporting
- [ ] Cut off the offset and parse the rest
- [ ] `pd.to_datetime(col)` and ignore the warning
> Keep instants in UTC; the wall-clock times here are out of order.

? Customers who spend most are the likeliest to leave "annual spend" blank. Filling blanks with the median spend...
- [ ] fixes the problem
- [x] understates spend for exactly the customers who spend most, so averages stay too low
- [ ] is fine because the median ignores outliers
> That's missing not at random. Say so, and find out how the data was collected.

? A chart shows weekly refund rates, with one week at 30% when the usual is 5%. That week had 10 orders. What should the chart do?
- [x] Show uncertainty, such as a band or the number of orders, so readers don't over-react to a tiny week
- [ ] Remove the week
- [ ] Start the y-axis at 5% to make the usual level clearer
> Small samples swing wildly. Show how much you know, not just the number.
:::

## Phase 3 complete

You can now turn raw data into answers: load and clean it, query it in SQL, reshape and join it in pandas, handle time zones and data too big to load, and chart it honestly. That alone is a valuable, employable skill. Phase 4 adds the mathematical foundations of machine learning, including how sure you can be about a difference like the ones you found in the shop's data, and Phase 5 puts it all together to train your first models.
