---
title: Grouping, joining and reshaping
summary: Split-apply-combine with groupby, shares of a total, rolling windows per group, joins with merge (and how they go wrong), time-based joins with merge_asof, stacking with concat, and reshaping with pivot_table and melt. Then build a league table from raw results.
minutes: 75
kind: lesson
---

These four operations (grouping, joining, stacking and reshaping) turn raw records into answers. Master them and you can answer almost any question a table can answer. The examples use the online shop's orders and products, and, at the end, the football results that the later betting and prediction phases build on.

## groupby: split, apply, combine

`groupby` splits rows into groups, applies a calculation to each group, and combines the results:

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv").drop_duplicates()     # the file has a few duplicated rows
print(orders.groupby("channel")["shipping_pence"].mean().round(1))            # one value per channel
print(orders.groupby("promo_code")["order_id"].count().sort_values(ascending=False))
print(orders.groupby("channel")["status"].value_counts(normalize=True).round(3))
```

`groupby` leaves out rows whose key is missing, so orders without a promo code aren't in the second table. Pass `dropna=False` to keep them as their own group.

Several statistics at once with `agg`, using **named aggregation** to label the results:

```python
import pandas as pd

items = pd.read_csv("data/order_items.csv")
items["revenue"] = items["quantity"] * items["unit_price_pence"] - items["discount_pence"]

per_product = items.groupby("product_id").agg(
    lines=("order_id", "size"),
    units=("quantity", "sum"),
    revenue=("revenue", "sum"),
    discounted_share=("discount_pence", lambda d: (d > 0).mean()),
)
print(per_product.sort_values("revenue", ascending=False).round(3).head())
```

Group by several columns to get one row per combination:

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
orders["year"] = orders["order_ts"].dt.year
by = orders.groupby(["year", "channel"])["order_id"].count()
print(by)
print(by.loc[2024])
```

### Shares of a total

"What share of revenue does each category bring in?" is one of the most common business questions. Divide each group's total by the grand total:

```python
import pandas as pd

items = pd.read_csv("data/order_items.csv")
products = pd.read_csv("data/products.csv")
lines = items.merge(products[["product_id", "category"]], on="product_id")     # merge: explained below
lines["revenue"] = lines["quantity"] * lines["unit_price_pence"] - lines["discount_pence"]

by_category = lines.groupby("category")["revenue"].sum().sort_values(ascending=False)
print((by_category / by_category.sum() * 100).round(1))
```

### transform: a group value on every row

`agg` returns one row per group. `transform` returns a value for **every original row**, which is how you get "share of the group" or "this customer's average" next to each row:

```python
import pandas as pd

items = pd.read_csv("data/order_items.csv")
items["revenue"] = items["quantity"] * items["unit_price_pence"] - items["discount_pence"]

# each line's share of its own order's revenue
items["share_of_order"] = items["revenue"] / items.groupby("order_id")["revenue"].transform("sum")
print(items[["order_id", "product_id", "revenue", "share_of_order"]].head(6).round(3))

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates().sort_values("order_ts")
orders["order_number"] = orders.groupby("customer_id").cumcount() + 1          # 1st, 2nd, 3rd order...
orders["customer_orders"] = orders.groupby("customer_id")["order_id"].transform("size")
print(orders[orders["customer_id"] == 10005][["order_ts", "order_number", "customer_orders"]])
```

:::warning Leakage alert
`customer_orders` counts *all* of a customer's orders, including ones placed after the row's date. Fine for describing customers, but as a feature for predicting, say, whether an order will be refunded, it **leaks the future**: the model would know how loyal a customer turns out to be. `cumcount` only counts what came before, so `order_number` is safe. [Time series with pandas](/learn/data-analysis/time-series) shows how to build features that only use the past.
:::

### Rolling windows per group

To smooth each product category's daily sales, group, then roll within each group. The rolling window must never cross from one category into the next:

```python
import pandas as pd

items = pd.read_csv("data/order_items.csv")
orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
products = pd.read_csv("data/products.csv")
lines = items.merge(orders[["order_id", "order_ts"]], on="order_id").merge(products[["product_id", "category"]], on="product_id")
lines["day"] = lines["order_ts"].dt.normalize()

daily = (lines.groupby(["category", "day"])["quantity"].sum()
              .unstack("category", fill_value=0)       # one column per category, zero on days with no sales
              .asfreq("D", fill_value=0))               # and a row for every day
weekly_avg = daily.rolling(7).mean()
print(weekly_avg.loc["2024-12-01":"2024-12-05", ["Garden", "Toys & games"]].round(1))
```

Putting each category in its own column makes the rolling window per category automatically, and `fill_value=0` with `asfreq("D")` makes sure a quiet day counts as zero rather than being skipped. In long format you'd write `lines.groupby("category")["quantity"].transform(lambda s: s.rolling(7).mean())`, which only works if every category has a row for every day.

## merge: joining tables

`merge` combines tables that share a key column, like a SQL join:

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv").drop_duplicates()
customers = pd.read_csv("data/customers.csv")

joined = orders.merge(customers, on="customer_id", how="left", validate="many_to_one", indicator=True)
print(len(orders), "orders ->", len(joined), "rows after the merge")
print(joined["_merge"].value_counts())
print(joined.loc[joined["_merge"] == "left_only", ["order_id", "customer_id", "region"]].head(3))
```

| `how` | Keeps |
| --- | --- |
| `inner` | rows with a match in both tables |
| `left` | every row of the left table |
| `right` | every row of the right table |
| `outer` | every row of both |

Two arguments make merges safe:

- **`validate="many_to_one"`** checks that each key appears at most once in the right-hand table (many orders, one customer each). If it doesn't, pandas raises an error instead of quietly duplicating rows. `"one_to_one"` and `"one_to_many"` work the same way.
- **`indicator=True`** adds a `_merge` column saying whether each row matched (`both`) or came from only one side (`left_only`, `right_only`). Here it finds orders from customers who aren't in the customers table: they asked to have their accounts erased, and an `inner` merge would have silently dropped their sales.

### How a merge multiplies rows

After every merge, check the number of rows. A key that appears **more than once in the right-hand table** repeats the matching left rows, once per match. You don't need duplicates on both sides; one duplicated customer is enough:

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv").drop_duplicates()
customers = pd.read_csv("data/customers.csv")
oops = pd.concat([customers, customers[customers["customer_id"] == 10001]])   # one customer loaded twice

print(len(orders), len(orders.merge(oops, on="customer_id", how="left")))
try:
    orders.merge(oops, on="customer_id", how="left", validate="many_to_one")
except pd.errors.MergeError as err:
    print("MergeError:", str(err).splitlines()[0])
```

Every order of customer 10001 now appears twice, so revenue, order counts and anything else you sum is inflated, with no error and no warning. `validate` turns that silent bug into a loud one. The same thing in SQL is called **fan-out**, and [SQL for analysis](/learn/data-analysis/sql-for-analysis) meets it again.

### merge_asof: the latest value as of a time

Some joins match on time, not equality: "the price in force when the order was placed", "the exchange rate at the time of the trade", "the last sensor calibration before this reading". `pd.merge_asof` matches each left row to the **last** right row whose key is at or before it, optionally within groups (`by`). Both tables must be sorted by the time column.

```python
import pandas as pd

items = pd.read_csv("data/order_items.csv")
orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
lines = items.merge(orders[["order_id", "order_ts"]], on="order_id")
lines = lines[lines["product_id"].isin([101, 102])].sort_values("order_ts")

# the shop's price list for two products: a price rise on 1 March 2024
price_list = pd.DataFrame({
    "product_id": [101, 101, 102, 102],
    "valid_from": pd.to_datetime(["2022-01-03", "2024-03-01", "2022-02-09", "2024-03-01"]),
    "list_price": [2399, 2499, 3199, 3399],
}).sort_values("valid_from")

priced = pd.merge_asof(lines, price_list, left_on="order_ts", right_on="valid_from", by="product_id")
print(priced[["order_ts", "product_id", "unit_price_pence", "list_price"]].iloc[[0, 1, -2, -1]])
print("charged the list price:", (priced["unit_price_pence"] == priced["list_price"]).mean())
```

A plain `merge` on `product_id` would attach both prices to every line. `merge_asof` attaches the one that applied at the time. Use `direction="forward"` or `"nearest"` for other matches, and `tolerance=pd.Timedelta(...)` to refuse matches that are too old.

## pivot_table: summaries as a grid

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
orders["year"] = orders["order_ts"].dt.year
grid = pd.pivot_table(orders, index="channel", columns="year", values="order_id", aggfunc="count")
print(grid)

print(pd.crosstab(orders["channel"], orders["status"], normalize="index").round(3))   # crosstab: counts (or shares)
```

## melt: wide to long

`melt` is the reverse of a pivot. It turns columns into rows, which is often needed before plotting or modelling:

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv").drop_duplicates()
orders["month"] = orders["order_ts"].str[:7]
wide = orders.pivot_table(index="month", columns="channel", values="order_id", aggfunc="count").tail(2).reset_index()
print(wide)                                   # one column per channel
long = wide.melt(id_vars="month", var_name="channel", value_name="orders")
print(long)                                   # one row per month and channel
```

## concat: stacking tables

`pd.concat` stacks DataFrames on top of each other (or side by side with `axis=1`). A classic use is turning **one row per match** into **one row per team per match**, so each football match appears once from the home team's view and once from the away team's. The prediction projects in Phases 5 and 6 build every team feature this way.

```python
import pandas as pd

df = pd.read_csv("data/matches.csv")
home = pd.DataFrame({
    "Season": df["Season"], "Team": df["HomeTeam"], "Opponent": df["AwayTeam"],
    "GF": df["FTHG"], "GA": df["FTAG"], "Venue": "H",
})
away = pd.DataFrame({
    "Season": df["Season"], "Team": df["AwayTeam"], "Opponent": df["HomeTeam"],
    "GF": df["FTAG"], "GA": df["FTHG"], "Venue": "A",
})
long = pd.concat([home, away], ignore_index=True)
print(long.shape)
print(long.head())
```

This "long" format makes team-level questions easy, as the league table shows.

## Building a league table

Now combine it all: stack team rows, compute points, then group:

```python
import pandas as pd

df = pd.read_csv("data/matches.csv")
season = df[df["Season"] == "2024-25"]

rows = pd.concat([
    pd.DataFrame({"Team": season["HomeTeam"], "GF": season["FTHG"], "GA": season["FTAG"]}),
    pd.DataFrame({"Team": season["AwayTeam"], "GF": season["FTAG"], "GA": season["FTHG"]}),
], ignore_index=True)

rows["W"] = (rows["GF"] > rows["GA"]).astype(int)
rows["D"] = (rows["GF"] == rows["GA"]).astype(int)
rows["L"] = (rows["GF"] < rows["GA"]).astype(int)

table = rows.groupby("Team").agg(P=("GF", "size"), W=("W", "sum"), D=("D", "sum"), L=("L", "sum"),
                                 GF=("GF", "sum"), GA=("GA", "sum"))
table["GD"] = table["GF"] - table["GA"]
table["Pts"] = 3 * table["W"] + table["D"]
table = table.sort_values(["Pts", "GD", "GF"], ascending=False)
table.insert(0, "Pos", range(1, len(table) + 1))
print(table.to_string())
```

## Practice

:::exercise grp-category-summary Category summary
Complete `category_summary(items, products)`. `items` is the order lines table and `products` the catalogue. Return a DataFrame indexed by `category` with:

- `lines`: number of order lines
- `units`: total `quantity`
- `revenue_pence`: total `quantity * unit_price_pence - discount_pence`
- `revenue_share`: the category's share of all revenue, rounded to 3 decimals

sorted by `revenue_pence`, highest first. Every order line must be counted exactly once.

@@starter
import pandas as pd

def category_summary(items, products):
    return pd.DataFrame()

@@solution
import pandas as pd

def category_summary(items, products):
    lines = items.merge(products[["product_id", "category"]], on="product_id", how="left", validate="many_to_one")
    lines["revenue"] = lines["quantity"] * lines["unit_price_pence"] - lines["discount_pence"]
    out = lines.groupby("category").agg(lines=("order_id", "size"), units=("quantity", "sum"), revenue_pence=("revenue", "sum"))
    out["revenue_share"] = (out["revenue_pence"] / out["revenue_pence"].sum()).round(3)
    return out.sort_values("revenue_pence", ascending=False)

@@tests
import pandas as pd

def load():
    return pd.read_csv("data/order_items.csv"), pd.read_csv("data/products.csv")

def test_structure():
    """One row per category with the four columns"""
    out = category_summary(*load())
    assert list(out.columns) == ["lines", "units", "revenue_pence", "revenue_share"], list(out.columns)
    assert len(out) == 7 and out["revenue_pence"].is_monotonic_decreasing

def test_totals():
    """Counts every line once and shares add up to 1"""
    items, products = load()
    out = category_summary(items, products)
    assert out["lines"].sum() == len(items), "every order line, once"
    assert out["units"].sum() == items["quantity"].sum()
    assert out["revenue_pence"].sum() == (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]).sum()
    assert abs(out["revenue_share"].sum() - 1) < 0.005

def test_one_category():
    """Values for one category"""
    items, products = load()
    out = category_summary(items, products)
    garden = items[items["product_id"].isin(products.loc[products["category"] == "Garden", "product_id"])]
    assert out.loc["Garden", "lines"] == len(garden)
    assert out.loc["Garden", "revenue_pence"] == (garden["quantity"] * garden["unit_price_pence"] - garden["discount_pence"]).sum()
:::

:::exercise grp-merge-check A safe merge
Complete `attach_customers(orders, customers)`. Left-merge the customers' `region` and `acquisition_channel` onto `orders` (on `customer_id`) so that:

- every order is kept, and the number of rows doesn't change,
- the merge **raises** `pandas.errors.MergeError` if a customer id appears more than once in `customers` (use `validate`),
- the result has a boolean column `known_customer`: `True` when the order's customer was found.

Return the merged DataFrame without the `_merge` helper column, if you used one.

@@starter
import pandas as pd

def attach_customers(orders, customers):
    return orders.merge(customers[["customer_id", "region", "acquisition_channel"]], on="customer_id")

@@solution
import pandas as pd

def attach_customers(orders, customers):
    cols = customers[["customer_id", "region", "acquisition_channel"]]
    out = orders.merge(cols, on="customer_id", how="left", validate="many_to_one", indicator=True)
    out["known_customer"] = out["_merge"] == "both"
    return out.drop(columns="_merge")

@@tests
import pandas as pd

ORDERS = pd.DataFrame({"order_id": [1, 2, 3, 4], "customer_id": [10, 11, 10, 99]})
CUSTOMERS = pd.DataFrame({"customer_id": [10, 11, 12], "region": ["Wales", None, "London"],
                          "acquisition_channel": ["social", "organic", "referral"], "birth_year": [1990, 1980, 1970]})

def test_keeps_every_order():
    """Every order is kept, in order, with region attached"""
    out = attach_customers(ORDERS, CUSTOMERS)
    assert out["order_id"].tolist() == [1, 2, 3, 4], "use a left merge"
    assert out.loc[0, "region"] == "Wales" and out.loc[2, "acquisition_channel"] == "social"
    assert "_merge" not in out.columns and "birth_year" not in out.columns

def test_known_customer():
    """known_customer is False only where no customer matched (not where region is blank)"""
    out = attach_customers(ORDERS, CUSTOMERS)
    assert out["known_customer"].tolist() == [True, True, True, False]

def test_duplicate_customers_raise():
    """A duplicated customer id raises MergeError instead of duplicating orders"""
    dup = pd.concat([CUSTOMERS, CUSTOMERS.iloc[[0]]])
    try:
        attach_customers(ORDERS, dup)
    except pd.errors.MergeError:
        return
    raise AssertionError("pass validate='many_to_one' so duplicate keys raise an error")

def test_real_files():
    """On the shop's files, 52 orders have no known customer"""
    orders = pd.read_csv("data/orders.csv").drop_duplicates()
    out = attach_customers(orders, pd.read_csv("data/customers.csv"))
    assert len(out) == len(orders)
    assert (~out["known_customer"]).sum() == (~orders["customer_id"].isin(pd.read_csv("data/customers.csv")["customer_id"])).sum()

@@hint
`orders.merge(..., how="left", validate="many_to_one", indicator=True)` does all three jobs. `known_customer` is `out["_merge"] == "both"`; a missing `region` can't tell you that, because some known customers have no region.
:::

:::exercise grp-merge-asof The price at the time
Complete `price_check(lines, price_list)`. `lines` has `order_ts` (datetime), `product_id` and `unit_price_pence`; `price_list` has `product_id`, `valid_from` (datetime) and `list_price`, one row each time a product's price changed. Using `pd.merge_asof`, attach to each line the `list_price` in force when it was ordered (the latest `valid_from` at or before `order_ts`, for the same product), and add a boolean column `off_list` that is `True` when `unit_price_pence` differs from it.

Return the result sorted by `order_ts`, with a fresh 0, 1, 2... index.

@@starter
import pandas as pd

def price_check(lines, price_list):
    out = lines.merge(price_list, on="product_id")
    out["off_list"] = out["unit_price_pence"] != out["list_price"]
    return out

@@solution
import pandas as pd

def price_check(lines, price_list):
    out = pd.merge_asof(lines.sort_values("order_ts"), price_list.sort_values("valid_from"),
                        left_on="order_ts", right_on="valid_from", by="product_id")
    out["off_list"] = out["unit_price_pence"] != out["list_price"]
    return out.reset_index(drop=True)

@@tests
import pandas as pd

PRICES = pd.DataFrame({
    "product_id": [1, 1, 2],
    "valid_from": pd.to_datetime(["2024-01-01", "2024-03-01", "2024-01-01"]),
    "list_price": [1000, 1100, 500],
})
LINES = pd.DataFrame({
    "order_ts": pd.to_datetime(["2024-03-01 09:00", "2024-02-28 23:59", "2024-02-10 12:00", "2024-04-01 08:30"]),
    "product_id": [1, 1, 2, 1],
    "unit_price_pence": [1100, 1000, 450, 1100],
})

def test_prices_in_force():
    """Each line gets the price that applied when it was ordered"""
    out = price_check(LINES, PRICES)
    assert len(out) == 4, "one row per order line"
    assert out["order_ts"].is_monotonic_increasing and list(out.index) == [0, 1, 2, 3]
    assert out["list_price"].tolist() == [500, 1000, 1100, 1100]

def test_off_list():
    """Flags lines charged a different price"""
    out = price_check(LINES, PRICES)
    assert out["off_list"].tolist() == [True, False, False, False]

def test_before_any_price():
    """A line ordered before the first price has no list price"""
    early = pd.DataFrame({"order_ts": pd.to_datetime(["2023-12-31"]), "product_id": [1], "unit_price_pence": [1000]})
    out = price_check(early, PRICES)
    assert out["list_price"].isna().all()

@@hint
Sort `lines` by `order_ts` and `price_list` by `valid_from`, then `pd.merge_asof(lines, price_list, left_on="order_ts", right_on="valid_from", by="product_id")`.
:::

:::exercise grp-table League table function
Complete `league_table(df, season)` for the football results. Return a DataFrame indexed by team with columns `P, W, D, L, GF, GA, GD, Pts`, sorted by points, then goal difference, then goals scored (all descending).

@@starter
import pandas as pd

def league_table(df, season):
    s = df[df["Season"] == season]
    return pd.DataFrame()

@@solution
import pandas as pd

def league_table(df, season):
    s = df[df["Season"] == season]
    rows = pd.concat([
        pd.DataFrame({"Team": s["HomeTeam"], "GF": s["FTHG"], "GA": s["FTAG"]}),
        pd.DataFrame({"Team": s["AwayTeam"], "GF": s["FTAG"], "GA": s["FTHG"]}),
    ], ignore_index=True)
    rows["W"] = (rows["GF"] > rows["GA"]).astype(int)
    rows["D"] = (rows["GF"] == rows["GA"]).astype(int)
    rows["L"] = (rows["GF"] < rows["GA"]).astype(int)
    t = rows.groupby("Team").agg(P=("GF", "size"), W=("W", "sum"), D=("D", "sum"), L=("L", "sum"),
                                 GF=("GF", "sum"), GA=("GA", "sum"))
    t["GD"] = t["GF"] - t["GA"]
    t["Pts"] = 3 * t["W"] + t["D"]
    return t.sort_values(["Pts", "GD", "GF"], ascending=False)

@@tests
import pandas as pd

def test_structure():
    """20 teams, 38 games each, the right columns"""
    t = league_table(pd.read_csv("data/matches.csv"), "2024-25")
    assert list(t.columns) == ["P", "W", "D", "L", "GF", "GA", "GD", "Pts"], list(t.columns)
    assert len(t) == 20 and (t["P"] == 38).all()

def test_consistency():
    """Totals add up"""
    t = league_table(pd.read_csv("data/matches.csv"), "2022-23")
    assert (t["W"] + t["D"] + t["L"] == t["P"]).all()
    assert t["GF"].sum() == t["GA"].sum()
    assert t["W"].sum() == t["L"].sum()

def test_sorted():
    """Sorted by points"""
    t = league_table(pd.read_csv("data/matches.csv"), "2023-24")
    assert t["Pts"].is_monotonic_decreasing

def test_points():
    """Points are 3 per win and 1 per draw"""
    t = league_table(pd.read_csv("data/matches.csv"), "2023-24")
    assert (t["Pts"] == 3 * t["W"] + t["D"]).all()

@@hint
Follow the league table example in the lesson: stack a home view and an away view with `pd.concat`, then group by team.
:::

:::exercise grp-merge Merge in ratings
You have football match rows and a separate table of pre-season ratings, one row per team per season (`Season`, `Team`, `Rating`). Complete `add_ratings(matches, ratings)` to add `HomeRating` and `AwayRating` columns by merging twice. Every match must be kept, in the original order, and the row count must not change.

@@starter
import pandas as pd

def add_ratings(matches, ratings):
    return matches

@@solution
import pandas as pd

def add_ratings(matches, ratings):
    home = ratings.rename(columns={"Team": "HomeTeam", "Rating": "HomeRating"})
    away = ratings.rename(columns={"Team": "AwayTeam", "Rating": "AwayRating"})
    out = matches.merge(home, on=["Season", "HomeTeam"], how="left", validate="many_to_one")
    out = out.merge(away, on=["Season", "AwayTeam"], how="left", validate="many_to_one")
    return out

@@tests
import pandas as pd

matches = pd.DataFrame({
    "Season": ["S1", "S1", "S2"],
    "HomeTeam": ["A", "B", "A"],
    "AwayTeam": ["B", "C", "C"],
})
ratings = pd.DataFrame({
    "Season": ["S1", "S1", "S1", "S2", "S2"],
    "Team": ["A", "B", "C", "A", "C"],
    "Rating": [1600, 1500, 1450, 1580, 1490],
})

def test_columns_and_rows():
    """Adds both ratings without changing the rows"""
    out = add_ratings(matches, ratings)
    assert len(out) == 3
    assert out["HomeRating"].tolist() == [1600, 1500, 1580]
    assert out["AwayRating"].tolist() == [1500, 1450, 1490]
    assert out["HomeTeam"].tolist() == ["A", "B", "A"]

def test_missing_rating():
    """A team without a rating gets NaN rather than being dropped"""
    m = pd.DataFrame({"Season": ["S2"], "HomeTeam": ["B"], "AwayTeam": ["A"]})
    out = add_ratings(m, ratings)
    assert len(out) == 1 and out["HomeRating"].isna().all()

@@hint
Rename the ratings table's columns to match each side (`Team` → `HomeTeam`, `Rating` → `HomeRating`), then `merge(..., on=["Season", "HomeTeam"], how="left")`. Do the same for the away side.
:::

:::quiz groupby-quiz Quick check
? What's the difference between `agg` and `transform` on a groupby?
- [x] `agg` returns one row per group; `transform` returns a value for every original row
- [ ] They're identical
- [ ] `transform` only works on strings
> Use transform to attach group statistics, like a share of the group's total, to each row.

? A `left` merge keeps:
- [x] Every row of the left table
- [ ] Only rows with a match in both
- [ ] Every row of both tables
> Unmatched rows get NaN in the right table's columns.

? You left-merge 10,661 orders with the customers table and get 10,663 rows. What's the likely cause?
- [x] A key appears more than once in the right-hand table (here, one customer is listed twice)
- [ ] pandas added a header row
- [ ] The merge used the wrong `how`
> Duplicates in the right table alone are enough. `validate="many_to_one"` turns this into an error.

? You need each trade's exchange rate, from a table of rates published every few minutes. Which join?
- [ ] `merge` on the timestamp
- [x] `pd.merge_asof` on the timestamp, taking the latest rate at or before each trade
- [ ] `concat` the two tables
> Exact timestamps rarely match; `merge_asof` takes the last known value, and `tolerance` stops it using a stale one.

? What does `melt` do?
- [x] Turns columns into rows (wide to long)
- [ ] Removes duplicate rows
- [ ] Merges two tables
> `pivot_table` goes the other way.
:::
