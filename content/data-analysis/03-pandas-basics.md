---
title: pandas DataFrames
summary: Load a CSV into a DataFrame, inspect it, select rows and columns, create new columns, and check what each column's type costs.
minutes: 55
kind: lesson
---

**pandas** is the Python library for tables. A **DataFrame** is a table with labelled columns and rows, built on NumPy arrays. It's how almost every data science project starts: load the data, look at it, clean it, explore it.

By convention it's imported as `pd`. Most of this phase uses the records of a small online homeware shop: its orders, the products in each order, its customers and its deliveries. (They're synthetic, made for this course, with the quirks real exports have.) Here's a first question, answered in three lines:

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv")
print(orders.shape)
print((orders["channel"] == "app").mean())
```

That's the number of rows and columns, and the share of orders placed in the app. Remember the 15 lines of `csv` code it took in Phase 1?

## First look at a dataset

Always start by inspecting your data:

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"])
print(orders.head())          # first 5 rows (orders.tail() for the last)
print(orders.shape)           # (rows, columns)
print(orders.columns.tolist())
print(orders.dtypes)
```

`parse_dates=["order_ts"]` converts the timestamp column from text into real dates and times, which you need for any time-based work.

`info()` summarises columns, types and missing values; `describe()` gives statistics for numeric columns:

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv", parse_dates=["order_ts"])
orders.info()
print(orders.describe().round(1))
```

`info()` shows that `promo_code` has far fewer non-null values than the other columns: most orders didn't use a code. Missing values in pandas show up as `NaN`. Money in these files is in **pence**, stored as whole numbers, so totals are exact; divide by 100 only when you display pounds.

| File | One row per | Key columns |
| --- | --- | --- |
| `orders.csv` | order | `order_id`, `customer_id`, `order_ts`, `channel`, `promo_code`, `shipping_pence`, `status` |
| `order_items.csv` | product in an order | `order_id`, `product_id`, `quantity`, `unit_price_pence`, `discount_pence` |
| `products.csv` | product | `product_id`, `product_name`, `category`, `unit_price_pence`, `unit_cost_pence` |
| `customers.csv` | customer | `customer_id`, `signup_date`, `region`, `acquisition_channel`, `birth_year` |

## Series: one column

Selecting one column gives a **Series**: a 1D array with an index (the row labels):

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv")
shipping = orders["shipping_pence"]
print(type(shipping))
print(shipping.head())
print(shipping.mean(), shipping.max(), shipping.median())
print(orders["channel"].value_counts())
print(orders["status"].value_counts(normalize=True).round(3))
print(orders["customer_id"].nunique(), "different customers")
```

`value_counts()` is one of the most useful methods in pandas: it counts how often each value occurs. With `normalize=True` it gives shares instead of counts. Here about 93% of orders were completed, and the rest were refunded or cancelled.

## Selecting columns and rows

```python
import pandas as pd

products = pd.read_csv("data/products.csv")

print(products[["product_name", "category", "unit_price_pence"]].head(3))   # several columns: a list inside []

print(products.iloc[0])            # row by position
print(products.iloc[0:3, 1:4])     # rows 0-2, columns 1-3, by position (like NumPy)
print(products.loc[5, "product_name"])   # by label: row label 5, column "product_name"
print(products.loc[0:2, ["product_name", "category"]])   # note: loc slices INCLUDE the end label
```

- `iloc` is **i**nteger **loc**ation: positions, like NumPy and lists.
- `loc` is **label**-based: row index labels and column names.

The row labels here are 0, 1, 2... so they look the same as positions, but after filtering or sorting they won't be. When in doubt, use `loc` with column names.

An index doesn't have to be numbers. Making the product id the index turns `loc` into a lookup by id:

```python
import pandas as pd

products = pd.read_csv("data/products.csv").set_index("product_id")
print(products.loc[101, "product_name"])
print(products.loc[[101, 102, 140], ["product_name", "unit_price_pence"]])
```

## Creating columns

New columns are calculated from existing ones, vectorised like NumPy. Each order line has a quantity, the price charged that day and a promotion discount for the whole line:

```python
import pandas as pd

items = pd.read_csv("data/order_items.csv")
items["gross_pence"] = items["quantity"] * items["unit_price_pence"]
items["net_pence"] = items["gross_pence"] - items["discount_pence"]
items["discounted"] = items["discount_pence"] > 0
print(items.head())
print(f"{items['discounted'].mean():.1%} of lines had a discount; net revenue £{items['net_pence'].sum() / 100:,.2f}")
```

That revenue includes cancelled and refunded orders, because `order_items.csv` doesn't know an order's status. Combining the two tables is a **merge**, in [Grouping, joining and reshaping](/learn/data-analysis/groupby-merge-reshape).

`assign` does the same but returns a new DataFrame, which is handy for chaining:

```python
import pandas as pd

products = pd.read_csv("data/products.csv")
summary = (
    products.assign(margin=(products["unit_price_pence"] - products["unit_cost_pence"]) / products["unit_price_pence"])
            .sort_values("margin", ascending=False)
            [["product_name", "category", "unit_price_pence", "margin"]]
            .head(5)
)
print(summary.round(3))
```

## Sorting

```python
import pandas as pd

products = pd.read_csv("data/products.csv")
print(products.sort_values("unit_price_pence").head(3)[["product_name", "unit_price_pence"]])           # cheapest
print(products.sort_values(["category", "unit_price_pence"], ascending=[True, False]).head(3)[["category", "product_name", "unit_price_pence"]])
print(products.nlargest(3, "unit_price_pence")[["product_name", "unit_price_pence"]])                   # most expensive
```

## Types and memory

Every column has one **dtype**, and it decides both what you can do with the column and how much memory it takes. `info(memory_usage="deep")` measures the real cost, including text:

```python
import pandas as pd

customers = pd.read_csv("data/customers.csv")
print(customers.dtypes)
print(customers["birth_year"].head(3).tolist())          # floats, because some are missing

customers = pd.read_csv(
    "data/customers.csv",
    usecols=["customer_id", "region", "acquisition_channel", "birth_year"],   # load only what you need
    dtype={"region": "category", "acquisition_channel": "category", "birth_year": "Int64"},
)
customers.info(memory_usage="deep")
print(customers["birth_year"].head(3).tolist())
```

Three tools appear here:

- **`usecols`** reads only some columns. The cheapest data is data you never load.
- **`category`** stores each distinct text value once, plus a small code per row. It suits columns with a few values repeated many times, like `region`.
- **`Int64`** (capital I) is a *nullable* integer: it holds whole numbers and missing values (`<NA>`). Plain `int64` can't hold a missing value, so pandas reads a column of years with a few blanks as floats (`1960.0`).

None of this matters for a file this size. It matters a lot for a file of millions of rows, which [Data bigger than memory](/learn/data-analysis/larger-than-memory-data) deals with.

## Saving

```python
import pandas as pd

orders = pd.read_csv("data/orders.csv")
orders.head(20).to_csv("first_20.csv", index=False)     # index=False: don't write the row labels
print(pd.read_csv("first_20.csv").shape)
```

## The football file

Some lessons in this phase, and the betting and prediction projects in Phases 4 to 6, use `data/matches.csv`: three seasons of a synthetic 20-team football league, one row per match, in the layout of the Football-Data.co.uk files that many sports analysts start from.

```python
import pandas as pd

matches = pd.read_csv("data/matches.csv", parse_dates=["Date"])
print(matches.shape)
print(matches[["Season", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR", "AvgH"]].head(3))
print(matches["FTR"].value_counts(normalize=True).round(3))
```

| Column | Meaning |
| --- | --- |
| `FTHG`, `FTAG` | Full-time home and away goals |
| `FTR` | Full-time result: H, D or A |
| `HS`, `AS` | Home and away shots |
| `HST`, `AST` | Home and away shots on target |
| `AvgH`, `AvgD`, `AvgA` | Average bookmaker decimal odds for home, draw and away |

## A note on pandas 3

This course uses pandas 3. If you read older tutorials, two changes matter:

- Text columns have a dedicated **string dtype** (shown as `str`), where older versions showed `object`.
- **Copy-on-write** is always on: selecting part of a DataFrame behaves like a copy. Modifying it never silently changes the original, and "chained assignment" like `df[df.x > 1]["y"] = 0` doesn't work. Use `df.loc[df.x > 1, "y"] = 0` instead (next lesson).

## Practice

:::exercise pd-explore-shop Explore the orders
Using `data/orders.csv`, complete `explore()` to return a dictionary with:

- `"rows"`: the number of rows in the file
- `"orders"`: the number of **distinct** `order_id`s
- `"customers"`: the number of distinct customers
- `"app_share"`: the fraction of rows placed through the `app` channel, rounded to 3 decimals
- `"max_shipping"`: the largest `shipping_pence`, as an int

Look at `"rows"` and `"orders"` together. What do they tell you about the file?

@@starter
import pandas as pd

def explore():
    orders = pd.read_csv("data/orders.csv")
    return {}

@@solution
import pandas as pd

def explore():
    orders = pd.read_csv("data/orders.csv")
    return {
        "rows": len(orders),
        "orders": orders["order_id"].nunique(),
        "customers": orders["customer_id"].nunique(),
        "app_share": round((orders["channel"] == "app").mean(), 3),
        "max_shipping": int(orders["shipping_pence"].max()),
    }

@@tests
import pandas as pd

def ref():
    o = pd.read_csv("data/orders.csv")
    return {"rows": len(o), "orders": o["order_id"].nunique(), "customers": o["customer_id"].nunique(),
            "app_share": round((o["channel"] == "app").mean(), 3), "max_shipping": int(o["shipping_pence"].max())}

def test_counts():
    """Counts rows, distinct orders and customers"""
    got, exp = explore(), ref()
    for key in ["rows", "orders", "customers"]:
        assert got.get(key) == exp[key], f"{key}: got {got.get(key)}, expected {exp[key]}"
    assert got["rows"] > got["orders"], "some orders appear twice: rows and distinct orders differ"

def test_stats():
    """App share and largest shipping charge"""
    got, exp = explore(), ref()
    for key in ["app_share", "max_shipping"]:
        assert got.get(key) == exp[key], f"{key}: got {got.get(key)}, expected {exp[key]}"

@@hint
`len(orders)` counts rows and `orders["order_id"].nunique()` counts distinct ids. `(orders["channel"] == "app")` is a column of True/False values, and `.mean()` of it is the fraction that are True.
:::

:::exercise pd-line-revenue Line revenue
Complete `add_revenue(items)` so it returns a copy of the order lines with three new columns:

- `"gross_pence"`: `quantity * unit_price_pence`
- `"net_pence"`: `gross_pence - discount_pence`
- `"discount_rate"`: `discount_pence / gross_pence`, rounded to 3 decimals, and `0.0` where `gross_pence` is 0 (a few lines have a quantity of 0, and dividing 0 by 0 gives `NaN`)

@@starter
import pandas as pd

def add_revenue(items):
    items = items.copy()
    return items

@@solution
import pandas as pd

def add_revenue(items):
    items = items.copy()
    items["gross_pence"] = items["quantity"] * items["unit_price_pence"]
    items["net_pence"] = items["gross_pence"] - items["discount_pence"]
    rate = items["discount_pence"] / items["gross_pence"]
    items["discount_rate"] = rate.where(items["gross_pence"] > 0, 0.0).round(3)
    return items

@@tests
import numpy as np
import pandas as pd

def test_columns():
    """Adds the three columns without changing the input"""
    items = pd.read_csv("data/order_items.csv")
    out = add_revenue(items)
    for col in ["gross_pence", "net_pence", "discount_rate"]:
        assert col in out.columns, f"missing {col}"
    assert "gross_pence" not in items.columns, "work on a copy"

def test_values():
    """Calculates them correctly"""
    items = pd.read_csv("data/order_items.csv")
    out = add_revenue(items)
    gross = items["quantity"] * items["unit_price_pence"]
    assert (out["gross_pence"] == gross).all()
    assert (out["net_pence"] == gross - items["discount_pence"]).all()
    ok = gross > 0
    assert np.allclose(out.loc[ok, "discount_rate"], (items.loc[ok, "discount_pence"] / gross[ok]).round(3))

def test_zero_quantity():
    """A line with nothing sold gets a discount rate of 0, not NaN"""
    small = pd.DataFrame({"quantity": [0, 2], "unit_price_pence": [999, 1000], "discount_pence": [0, 500]})
    out = add_revenue(small)
    assert out["discount_rate"].tolist() == [0.0, 0.25], out["discount_rate"].tolist()

@@hint
Compute the rate, then keep it only where `gross_pence > 0`: `rate.where(items["gross_pence"] > 0, 0.0)` replaces the other rows with 0.0.
:::

:::exercise pd-select-margins Best margins in a category
Complete `best_margins(products, category, n)`. The **margin** of a product is `(unit_price_pence - unit_cost_pence) / unit_price_pence`. Return a DataFrame of the `n` products in `category` with the **highest** margin, highest first, containing only the columns `product_name`, `unit_price_pence` and `margin` (rounded to 3 decimals), with the index reset to 0, 1, 2, ...

@@starter
import pandas as pd

def best_margins(products, category, n):
    return products.head(n)

@@solution
import pandas as pd

def best_margins(products, category, n):
    chosen = products[products["category"] == category].copy()
    chosen["margin"] = ((chosen["unit_price_pence"] - chosen["unit_cost_pence"]) / chosen["unit_price_pence"]).round(3)
    top = chosen.sort_values("margin", ascending=False).head(n)
    return top[["product_name", "unit_price_pence", "margin"]].reset_index(drop=True)

@@tests
import pandas as pd

def expected(category, n):
    p = pd.read_csv("data/products.csv")
    p = p[p["category"] == category].copy()
    p["margin"] = ((p["unit_price_pence"] - p["unit_cost_pence"]) / p["unit_price_pence"]).round(3)
    return p.sort_values("margin", ascending=False).head(n)

def test_result():
    """Returns the highest-margin products in the category"""
    got = best_margins(pd.read_csv("data/products.csv"), "Kitchen", 4)
    exp = expected("Kitchen", 4)
    assert list(got.columns) == ["product_name", "unit_price_pence", "margin"], list(got.columns)
    assert list(got.index) == [0, 1, 2, 3], "reset the index with reset_index(drop=True)"
    assert got["margin"].tolist() == exp["margin"].tolist()

def test_other_category():
    """Only includes products from the requested category"""
    got = best_margins(pd.read_csv("data/products.csv"), "Garden", 3)
    assert set(got["product_name"]) <= set(expected("Garden", 20)["product_name"])
    assert got["margin"].is_monotonic_decreasing

@@hint
Filter with `products[products["category"] == category]` (more on this next lesson) and `.copy()` it, add the `margin` column, then `sort_values(..., ascending=False)`, `head(n)`, select columns, and `reset_index(drop=True)`.
:::

:::quiz pandas-basics-quiz Quick check
? What does `orders["status"]` return?
- [x] A Series
- [ ] A DataFrame
- [ ] A list
> One column is a Series; `orders[["status"]]` (a list of names) would be a one-column DataFrame.

? What's the difference between `loc` and `iloc`?
- [x] `loc` uses labels; `iloc` uses integer positions
- [ ] `loc` is faster
- [ ] `iloc` only works on columns
> `loc` slices include the end label; `iloc` slices don't include the end position.

? A file should have one row per order, but it has 10,699 rows and only 10,661 distinct order ids. What should you suspect first?
- [x] Some orders appear more than once, so totals computed from the file will be too high
- [ ] pandas miscounted the rows
- [ ] Nothing: files always have extra rows
> Check what one row should mean, then whether the key is unique. [Cleaning messy data](/learn/data-analysis/cleaning-data) removes duplicates properly.

? A `birth_year` column with a few blanks loads as `1960.0`, `1994.0`... Why, and what keeps them as whole numbers?
- [x] NumPy integers can't hold missing values, so pandas uses floats; the nullable `Int64` dtype keeps integers and `<NA>`
- [ ] pandas always reads years as floats; nothing can change it
- [ ] The CSV stores them with decimals
> Pass `dtype={"birth_year": "Int64"}` to `read_csv`.

? Why pass `index=False` to `to_csv`?
- [x] To avoid writing the row labels as an extra column
- [ ] To make the file smaller by removing the header
> Otherwise, reading the file back gives you an unwanted "Unnamed: 0" column.
:::
