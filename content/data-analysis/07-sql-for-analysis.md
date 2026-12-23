---
title: SQL for analysis
summary: Answer business questions in SQL. Joins and their traps, NULL logic, CTEs, window functions, dates, cohorts and gaps and islands, on an online shop's orders. Then when to reach for SQL and when for pandas.
minutes: 75
kind: lesson
---

On your first day as an analyst at an online homeware shop, the finance lead asks three questions: how revenue moved month on month, which products sell best in each region, and how many customers come back after their first order. The data isn't in a CSV on your laptop. It's in a database, and the shared language for asking a database questions is **SQL**. Postgres, MySQL, SQLite, DuckDB, BigQuery and Snowflake all speak it with small differences in dialect, and almost every data job interview includes some.

You already know how to answer these questions in pandas. This lesson teaches the SQL way, including the parts that catch out experienced people: joins that multiply rows, `NULL` that isn't equal to itself, and window functions.

The data is the shop's: `customers.csv`, `products.csv`, `orders.csv` and `order_items.csv`. It's synthetic, generated for this course, and it has the problems real exports have. Money is in **pence**, as integers, so sums are exact.

## A database in one cell

Python ships with **SQLite**, a complete SQL database in a single file (or in memory). `DataFrame.to_sql` copies a table into it, and `pd.read_sql_query` runs a query and returns a DataFrame:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")            # a fresh database in memory
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

print(pd.read_sql_query("SELECT * FROM orders LIMIT 3", con))
print(pd.read_sql_query("SELECT COUNT(*) AS rows, COUNT(DISTINCT order_id) AS orders FROM orders", con))
print("SQLite version:", sqlite3.sqlite_version)
```

The first check already finds a problem: there are more rows than distinct order ids. A loading job ran twice one night, and 38 orders appear twice. Checking a table's **grain** (what one row means, and whether its key is unique) is the first thing to do with any new table. From here on, cells drop the duplicates as they load `orders`.

Every cell in this lesson starts with the same few lines, because each cell runs on its own. Window functions need SQLite 3.25 or later; if the version printed above is older, the cells further down will fail.

## SELECT to HAVING

A query is written in one order and run in another. It's written `SELECT ... FROM ... WHERE ... GROUP BY ... HAVING ... ORDER BY ... LIMIT`, but the database works through it like this:

1. `FROM` and `JOIN`: which rows exist
2. `WHERE`: keep some rows
3. `GROUP BY`: put them into groups
4. `HAVING`: keep some groups
5. `SELECT`: compute the output columns
6. `ORDER BY` and `LIMIT`

That order explains most error messages. `WHERE` can't see an aggregate like `COUNT(*)` because groups don't exist yet; that's what `HAVING` is for.

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)

query = """
SELECT channel,
       COUNT(*)                                              AS orders,
       SUM(CASE WHEN status = 'refunded' THEN 1 ELSE 0 END) AS refunded,
       ROUND(AVG(shipping_pence) / 100.0, 2)                 AS avg_shipping_gbp
FROM orders
WHERE order_ts >= '2024-01-01' AND order_ts < '2025-01-01'
GROUP BY channel
HAVING COUNT(*) >= 100
ORDER BY orders DESC
"""
print(pd.read_sql_query(query, con))
```

Three habits are visible here:

- **Dates as ISO text compare correctly.** `'2024-03-07 14:05' < '2025-01-01'` works because the format sorts in time order. Use a half-open range (`>= start AND < end`) rather than `BETWEEN`, which includes the end and silently drops 31 December's afternoon if you write `BETWEEN '2024-01-01' AND '2024-12-31'`.
- **`/ 100.0`, not `/ 100`.** Dividing two integers in SQLite (and Postgres) throws away the fraction.
- **`SUM(CASE WHEN ... THEN 1 ELSE 0 END)`** counts rows that match a condition and works in every dialect. SQLite and MySQL also accept `SUM(status = 'refunded')`, but Postgres doesn't; Postgres and DuckDB have the tidier `COUNT(*) FILTER (WHERE status = 'refunded')`. Likewise, repeat the aggregate in `HAVING` rather than using its alias: SQLite allows `HAVING orders >= 100`, Postgres refuses it.

`COUNT(*)` counts rows, `COUNT(column)` counts non-missing values and `COUNT(DISTINCT column)` counts different non-missing values. Mixing them up is a classic way to get a plausible, wrong number.

## Joins, and the row counts they produce

A join matches rows from two tables on a condition. The kind of join decides what happens to rows without a partner:

| Join | Keeps |
| --- | --- |
| `INNER JOIN` | only rows with a match on both sides |
| `LEFT JOIN` | every row of the left table; the right side's columns are `NULL` when there's no match |
| `RIGHT JOIN` | every row of the right table (rarely used: swap the tables and use `LEFT`) |
| `FULL OUTER JOIN` | every row of both |
| `CROSS JOIN` | every combination: rows × rows |

Two patterns answer "which X have no Y?" and "which X have at least one Y?". They're called an **anti-join** and a **semi-join**:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "orders"]:
    pd.read_csv(f"data/{table}.csv").drop_duplicates().to_sql(table, con, index=False)
sql = lambda q: pd.read_sql_query(q, con)

# anti-join: registered customers who never ordered
print(sql("""
SELECT COUNT(*) AS never_ordered
FROM customers c
LEFT JOIN orders o ON o.customer_id = c.customer_id
WHERE o.order_id IS NULL
"""))

# the other direction: orders whose customer isn't in the customers table
print(sql("""
SELECT COUNT(*) AS orphan_orders, COUNT(DISTINCT o.customer_id) AS missing_customers
FROM orders o
LEFT JOIN customers c ON c.customer_id = o.customer_id
WHERE c.customer_id IS NULL
"""))

# semi-join: customers with at least one refunded order (each listed once, however many refunds)
print(sql("""
SELECT COUNT(*) AS customers_with_a_refund
FROM customers c
WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id AND o.status = 'refunded')
"""))
```

The second query finds orders from 25 customers who aren't in `customers.csv`: those customers asked for their accounts to be erased, and their orders stayed. An `INNER JOIN` from orders to customers would silently drop that revenue. Whenever a join could lose rows, count before and after.

### Fan-out: the join that inflates your totals

Joining a table to one with **several matching rows** repeats the first table's rows. That's correct, and it's how you get one row per order line, but any column of the first table that you then sum is counted once per line:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
pd.read_csv("data/order_items.csv").to_sql("order_items", con, index=False)
sql = lambda q: pd.read_sql_query(q, con)

print(sql("SELECT SUM(shipping_pence) AS shipping FROM orders"))
print(sql("""
SELECT SUM(o.shipping_pence) AS shipping_wrong
FROM orders o JOIN order_items i ON i.order_id = o.order_id
"""))

# right: aggregate the lines to one row per order first, then join
print(sql("""
WITH lines AS (
    SELECT order_id, SUM(quantity * unit_price_pence - discount_pence) AS goods_pence
    FROM order_items
    GROUP BY order_id
)
SELECT SUM(o.shipping_pence) AS shipping, SUM(l.goods_pence) AS goods
FROM orders o JOIN lines l ON l.order_id = o.order_id
"""))
```

The wrong query reports 4,642,677p of shipping against the 3,320,547p actually charged, 40% too much, and nothing about it looks broken. The fix is to bring both tables to the same grain (one row per order) before joining. In pandas you met the same trap as a `merge` with duplicate keys in the right-hand table.

## NULL means "unknown"

`NULL` is not a value; it's the absence of one. Any comparison with it is neither true nor false but `NULL`, and `WHERE` only keeps rows where the condition is true:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
sql = lambda q: pd.read_sql_query(q, con)

print(sql("SELECT COUNT(*) AS n FROM orders WHERE promo_code = NULL"))       # always 0
print(sql("SELECT COUNT(*) AS n FROM orders WHERE promo_code IS NULL"))      # the right test
print(sql("SELECT COUNT(*) AS n FROM orders WHERE promo_code <> 'BF25'"))    # leaves out every NULL too!
print(sql("""
SELECT COUNT(*) AS rows, COUNT(promo_code) AS with_code,
       COALESCE(promo_code, 'none') AS code
FROM orders GROUP BY code ORDER BY rows DESC
"""))
print(sql("SELECT COUNT(*) AS n FROM orders WHERE promo_code NOT IN ('BF25', NULL)"))   # 0 rows!
```

The last one is the nastiest. `x NOT IN ('BF25', NULL)` means `x <> 'BF25' AND x <> NULL`, and `x <> NULL` is never true, so no row survives. It bites when the list comes from a subquery whose column contains a `NULL`. Prefer `NOT EXISTS`, which behaves as you'd expect. `COALESCE(a, b)` returns the first non-`NULL` argument, and aggregates like `SUM`, `AVG` and `COUNT(column)` skip `NULL`s, just as pandas does.

## CTEs: one step at a time

A **common table expression** (`WITH name AS (...)`) names an intermediate result, so a long query reads top to bottom like a pandas chain instead of inside out like nested subqueries. Here's the revenue definition the rest of the lesson uses: goods revenue is the order lines' `quantity * unit_price_pence - discount_pence`, for **completed** orders only (cancelled orders never shipped and refunded ones were paid back). Shipping is reported separately.

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
pd.read_csv("data/order_items.csv").to_sql("order_items", con, index=False)
pd.read_csv("data/products.csv").to_sql("products", con, index=False)

query = """
WITH completed AS (
    SELECT order_id FROM orders WHERE status = 'completed'
),
lines AS (
    SELECT i.product_id, i.quantity, i.quantity * i.unit_price_pence - i.discount_pence AS revenue
    FROM order_items i JOIN completed c ON c.order_id = i.order_id
)
SELECT p.category,
       SUM(l.quantity)                 AS units,
       ROUND(SUM(l.revenue) / 100.0)   AS revenue_gbp,
       ROUND(100.0 * SUM(l.revenue) / SUM(SUM(l.revenue)) OVER (), 1) AS pct_of_total
FROM lines l JOIN products p ON p.product_id = l.product_id
GROUP BY p.category
ORDER BY revenue_gbp DESC
"""
print(pd.read_sql_query(query, con))
```

The last column is a **percent of total**: `SUM(SUM(l.revenue)) OVER ()` adds up the grouped sums across all groups. That's a window function, which is next.

## Window functions

An aggregate with `GROUP BY` collapses rows into groups. A **window function** computes across a set of related rows but keeps every row, like `groupby(...).transform(...)` in pandas. The syntax is `function() OVER (PARTITION BY ... ORDER BY ... frame)`:

- `PARTITION BY` splits rows into independent groups (like `groupby`),
- `ORDER BY` orders rows within each partition,
- the **frame** says which rows around the current one to use.

### Ranking

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
scores = pd.DataFrame({"region": ["North"] * 4 + ["South"] * 3,
                       "product": ["mug", "teapot", "candle", "kite", "mug", "kite", "candle"],
                       "units": [50, 40, 40, 10, 30, 30, 20]})
scores.to_sql("sales", con, index=False)
print(pd.read_sql_query("""
SELECT region, product, units,
       ROW_NUMBER() OVER (PARTITION BY region ORDER BY units DESC, product) AS row_number,
       RANK()       OVER (PARTITION BY region ORDER BY units DESC) AS rank,
       DENSE_RANK() OVER (PARTITION BY region ORDER BY units DESC) AS dense_rank
FROM sales
""", con))
```

They differ only on ties. `ROW_NUMBER` always gives 1, 2, 3, so add a tie-breaker to `ORDER BY` or the result can change between runs. `RANK` gives tied rows the same number and then skips (1, 2, 2, 4); `DENSE_RANK` doesn't skip (1, 2, 2, 3). For "top 3 per group" you filter on the rank in an outer query, because `WHERE` runs before window functions do.

### LAG, LEAD and running totals

`LAG(x)` is the previous row's `x` in the window's order and `LEAD(x)` the next one: SQL's `shift`. Here's the monthly report the finance lead asked for. SQLite has no date type, so `strftime('%Y-%m', order_ts)` turns a timestamp into its month:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
pd.read_csv("data/order_items.csv").to_sql("order_items", con, index=False)

monthly = pd.read_sql_query("""
WITH monthly AS (
    SELECT strftime('%Y-%m', o.order_ts) AS month,
           SUM(i.quantity * i.unit_price_pence - i.discount_pence) AS revenue
    FROM orders o JOIN order_items i ON i.order_id = o.order_id
    WHERE o.status = 'completed'
    GROUP BY month
)
SELECT month,
       revenue,
       LAG(revenue) OVER (ORDER BY month) AS previous,
       ROUND(100.0 * (revenue - LAG(revenue) OVER (ORDER BY month))
             / LAG(revenue) OVER (ORDER BY month), 1) AS mom_pct,
       LAG(revenue, 12) OVER (ORDER BY month) AS a_year_ago,
       SUM(revenue) OVER (PARTITION BY substr(month, 1, 4) ORDER BY month) AS year_to_date
FROM monthly
ORDER BY month
""", con)
print(monthly.tail(8).to_string(index=False))
```

Month-on-month change in a seasonal business mostly measures the season. January 2025 is down 51.2% on December, which sounds alarming, yet it's 61% up on January 2024 (1,483,014p against 919,372p). That's why trading reports put **year on year** (`LAG(revenue, 12)`) and year to date next to it. `LAG` over months also assumes no month is missing; with sparse data, a missing month would make "the previous row" two months ago.

### Frames, and the default that surprises everyone

A frame limits the window to rows near the current one. `ROWS BETWEEN 6 PRECEDING AND CURRENT ROW` is a 7-row moving window. When you write `ORDER BY` without a frame, the default is `RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`, and `RANGE` treats rows with the same `ORDER BY` value as one step:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.DataFrame({"day": ["Mon", "Mon", "Tue", "Wed"], "seq": [1, 1, 2, 3], "amount": [10, 20, 5, 1]}).to_sql("t", con, index=False)
print(pd.read_sql_query("""
SELECT day, amount,
       SUM(amount) OVER (ORDER BY seq) AS default_frame,
       SUM(amount) OVER (ORDER BY seq ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS rows_frame
FROM t
""", con))
```

With the default frame, both Monday rows show 30: each "includes" the other. For a running balance per transaction you want `ROWS`, and a unique `ORDER BY`.

Moving averages have a second trap: `ROWS` counts rows, not days. If some days have no orders, there's no row for them, and "the last 7 rows" covers more than a week. The fix is a **date spine**: a table with every day, built with a recursive CTE, left-joined to the data:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)

daily = pd.read_sql_query("""
WITH RECURSIVE days(day) AS (
    SELECT '2023-01-01'
    UNION ALL
    SELECT date(day, '+1 day') FROM days WHERE day < '2023-03-31'
),
counts AS (
    SELECT date(order_ts) AS day, COUNT(*) AS orders FROM orders GROUP BY day
)
SELECT d.day,
       COALESCE(c.orders, 0) AS orders,
       ROUND(AVG(COALESCE(c.orders, 0)) OVER (ORDER BY d.day ROWS BETWEEN 6 PRECEDING AND CURRENT ROW), 2) AS avg_7d
FROM days d LEFT JOIN counts c ON c.day = d.day
""", con)
print(daily.head(10).to_string(index=False))
print("days with no orders:", (daily["orders"] == 0).sum(), "of", len(daily))
```

The shop opened on 1 January 2023, so its first weeks have quiet days. Without the spine those days vanish and every average is too high. (The first six averages cover fewer than 7 days; drop them or say so.)

## Dates in SQL

Each database has its own date functions, which is the least portable part of SQL:

| Task | SQLite | Postgres and DuckDB |
| --- | --- | --- |
| Start of the month | `date(ts, 'start of month')` | `date_trunc('month', ts)` |
| Month as text | `strftime('%Y-%m', ts)` | `strftime(ts, '%Y-%m')` (DuckDB), `to_char(ts, 'YYYY-MM')` (Postgres) |
| Days between | `julianday(b) - julianday(a)` | `b - a`, or `date_diff('day', a, b)` in DuckDB |
| Add a month | `date(ts, '+1 month')` | `ts + INTERVAL 1 MONTH` |

Months between two dates, which cohort analysis needs, is plain arithmetic on the year and month: `(year_b - year_a) * 12 + (month_b - month_a)`. Time zones are worse still: these timestamps are UK local time with no offset, which is fine for a shop's daily report and wrong for anything that crosses a clock change. [Time series with pandas](/learn/data-analysis/time-series) deals with that.

## Worked case: a retail trading pack

Retail analysts produce the same pack every month: revenue, orders, customers, new versus returning, and a **cohort retention** table showing what share of each month's new customers ordered again. Here's the retention table in one query. Each step is a CTE you can run and check on its own by changing the final `SELECT`:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)

retention = pd.read_sql_query("""
WITH valid AS (                       -- orders that count: not cancelled
    SELECT customer_id, order_ts FROM orders WHERE status <> 'cancelled'
),
firsts AS (                           -- each customer's first order month: their cohort
    SELECT customer_id, MIN(strftime('%Y-%m', order_ts)) AS cohort FROM valid GROUP BY customer_id
),
activity AS (                         -- each month a customer ordered in, as months since joining
    SELECT DISTINCT v.customer_id, f.cohort,
           (CAST(strftime('%Y', v.order_ts) AS INTEGER) - CAST(substr(f.cohort, 1, 4) AS INTEGER)) * 12
         + (CAST(strftime('%m', v.order_ts) AS INTEGER) - CAST(substr(f.cohort, 6, 2) AS INTEGER)) AS month_number
    FROM valid v JOIN firsts f ON f.customer_id = v.customer_id
)
SELECT cohort, month_number, COUNT(*) AS customers,
       ROUND(1.0 * COUNT(*) / FIRST_VALUE(COUNT(*)) OVER (PARTITION BY cohort ORDER BY month_number), 3) AS retention
FROM activity
WHERE cohort BETWEEN '2024-01' AND '2024-06' AND month_number <= 6
GROUP BY cohort, month_number
""", con)

print(retention.pivot(index="cohort", columns="month_number", values="retention").to_string())
```

Read it across a row: of the customers whose first order was in a given month, what share ordered again one month later, two months later and so on. Month 0 is always 1.0. Here between about 6% and 19% of a cohort orders in any given later month, typically around one customer in ten: a normal shape for a shop people visit a few times a year. The pivot at the end is done in pandas because pivoting is clumsy in SQL; that division of labour (SQL to filter, join and aggregate close to the data, pandas to reshape, model and chart) is how most analysts work.

Two judgement calls hide in that query. "Retained" here means "ordered in that calendar month", so a customer who orders every six weeks looks patchy; some teams use "ordered at least once within N days" instead. And recent cohorts haven't had six months yet, which is why the query stops at the June 2024 cohort. Write such decisions next to the table, or someone will compare numbers built on different definitions.

## Gaps and islands

"How many separate spells of activity did each customer have?" is a **gaps and islands** problem: rows ordered in time form islands separated by gaps longer than some threshold. The trick takes three steps: measure each gap with `LAG`, flag the rows that start a new island, and number the islands with a running `SUM` of the flags.

```python
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)

spells = pd.read_sql_query("""
WITH ordered AS (
    SELECT customer_id, order_ts,
           julianday(order_ts) - julianday(LAG(order_ts) OVER (PARTITION BY customer_id ORDER BY order_ts)) AS gap_days
    FROM orders WHERE status <> 'cancelled'
),
flagged AS (
    SELECT *, CASE WHEN gap_days IS NULL OR gap_days > 90 THEN 1 ELSE 0 END AS new_spell
    FROM ordered
),
numbered AS (
    SELECT *, SUM(new_spell) OVER (PARTITION BY customer_id ORDER BY order_ts
                                   ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS spell
    FROM flagged
)
SELECT customer_id, spell, COUNT(*) AS orders, MIN(order_ts) AS first_order, MAX(order_ts) AS last_order
FROM numbered
WHERE customer_id = 10005
GROUP BY customer_id, spell
""", con)
print(spells.to_string(index=False))
```

Customer 10005 ordered three times between January and April 2023 (the April order came 88 days after the previous one, so it's the same spell), once in August 2023, then came back in September 2024 for three more orders: three spells. The same pattern finds outages in sensor data, streaks in sport, and periods a patient was on a medication. Change the threshold and you change the answer, so pick it from the business (a customer who hasn't ordered for 90 days gets a win-back email, say), not from what makes a nice chart.

## The same SQL in DuckDB

**DuckDB** is an analytical database that runs inside Python like SQLite, but is built for this kind of query: it stores data by column, queries CSV and Parquet files directly, and has a richer dialect. [Data bigger than memory](/learn/data-analysis/larger-than-memory-data) uses it on big files.

:::note A big download
The first `import duckdb` downloads about 9 MB in the browser and can take 10 to 15 seconds. After that it's cached.
:::

```python
import duckdb

print(duckdb.sql("""
WITH orders AS (SELECT DISTINCT * FROM 'data/orders.csv'),
units AS (
    SELECT lower(trim(c.region)) AS region, p.product_name, SUM(i.quantity) AS units
    FROM 'data/order_items.csv' i
    JOIN orders o USING (order_id)
    JOIN 'data/customers.csv' c USING (customer_id)
    JOIN 'data/products.csv' p USING (product_id)
    WHERE o.status = 'completed' AND c.region IS NOT NULL
    GROUP BY 1, 2
)
SELECT * FROM units
QUALIFY ROW_NUMBER() OVER (PARTITION BY region ORDER BY units DESC, product_name) = 1
ORDER BY units DESC
"""))

print(duckdb.sql("""
SELECT date_trunc('month', order_ts) AS month, COUNT(*) AS orders,
       COUNT(*) FILTER (WHERE promo_code IS NOT NULL) AS with_code
FROM (SELECT DISTINCT * FROM 'data/orders.csv')
WHERE order_ts >= TIMESTAMP '2024-10-01' AND order_ts < TIMESTAMP '2025-01-01'
GROUP BY month ORDER BY month
"""))
```

DuckDB detected that `order_ts` holds timestamps when it read the CSV, so `date_trunc` works directly. `QUALIFY` filters on a window function without an outer query, and `FILTER` counts conditionally. DuckDB also has `FULL OUTER JOIN` and can query a pandas DataFrame by its variable name (`duckdb.sql("SELECT * FROM df")`), which makes it a handy SQL engine for data you already have in pandas.

The region column is cleaned in the query (`lower(trim(region))`) because some customers' regions were typed by hand as `london` or `Midlands `. Without that, one region would be split into three groups.

## SQL or pandas?

Both can answer every question in this lesson. The practical differences:

| Prefer SQL when | Prefer pandas when |
| --- | --- |
| The data lives in a database and is bigger than your laptop's memory | The data is a few files that fit in memory |
| The query becomes a dashboard, a scheduled report or a dbt model | You're exploring, reshaping (pivots) or charting |
| Other analysts and BI tools need to reuse the logic | The next step is a model in scikit-learn |
| You want the database to do the work near the data | The logic needs loops, custom functions or statistics |

Most work mixes them: SQL to pull a tidy, aggregated table out of the warehouse, pandas from there. Pulling raw rows into pandas to filter them is slower and costs more than letting the database filter.

## Common mistakes

- **Not checking the grain.** Duplicate rows, or a join to a table with several rows per key, inflate every sum after it. Count rows and distinct keys before and after each join.
- **`= NULL` and `NOT IN` with `NULL`s.** Use `IS NULL`, `COALESCE` and `NOT EXISTS`.
- **`INNER JOIN` by habit.** It silently drops unmatched rows. Ask whether you want them, then choose.
- **Integer division.** `1 / 4` is 0 in SQLite and Postgres. Multiply by `1.0` first.
- **`BETWEEN` on timestamps** and date strings in mixed formats. Use half-open ranges on ISO timestamps.
- **Window defaults.** `ORDER BY` without a frame means `RANGE`, which lumps ties together, and `ROWS` counts rows, not days.

## How it's done at work

Analytical SQL usually runs in a warehouse (BigQuery, Snowflake, Redshift, Databricks) or in Postgres. Teams keep queries in version control, often as **dbt** models: each `SELECT` becomes a table or view, with tests that keys are unique and not null, so a broken load is caught before the monthly pack goes out. In review, people look for the grain of every CTE, join types and row counts, how `NULL`s and refunds are treated, time zones, and whether the definitions ("active", "revenue", "retained") match the ones finance uses. Values from users never go into SQL by string formatting: pass them as parameters (`con.execute("... WHERE customer_id = ?", (cid,))`), which Phase 8 covers.

## Practice

Each exercise asks for a SQL query in `QUERY`. The tests load the four CSV files into tables named `customers`, `products`, `orders` and `order_items` **exactly as they are**, so `orders` still contains its duplicate rows: remove them in your query (`SELECT DISTINCT * FROM orders`). The starter code builds the same database so you can run and inspect your query.

:::exercise sql-channel-revenue Revenue by channel without fan-out
Write a query that returns one row per `channel` with these columns, for **completed** orders only (each order counted once):

- `channel`
- `orders`: the number of completed orders
- `goods_pence`: the sum of `quantity * unit_price_pence - discount_pence` over their order lines
- `shipping_pence`: the sum of their `shipping_pence`

Order the rows by `goods_pence`, largest first.

@@starter
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
SELECT o.channel,
       COUNT(*) AS orders,
       SUM(i.quantity * i.unit_price_pence - i.discount_pence) AS goods_pence,
       SUM(o.shipping_pence) AS shipping_pence
FROM orders o JOIN order_items i ON i.order_id = o.order_id
WHERE o.status = 'completed'
GROUP BY o.channel
ORDER BY goods_pence DESC
"""
print(pd.read_sql_query(QUERY, con))

@@solution
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
WITH orders_clean AS (
    SELECT DISTINCT * FROM orders WHERE status = 'completed'
),
lines AS (
    SELECT order_id, SUM(quantity * unit_price_pence - discount_pence) AS goods
    FROM order_items GROUP BY order_id
)
SELECT o.channel,
       COUNT(*) AS orders,
       SUM(l.goods) AS goods_pence,
       SUM(o.shipping_pence) AS shipping_pence
FROM orders_clean o JOIN lines l ON l.order_id = o.order_id
GROUP BY o.channel
ORDER BY goods_pence DESC
"""
print(pd.read_sql_query(QUERY, con))

@@tests
import sqlite3
import pandas as pd

def _db():
    con = sqlite3.connect(":memory:")
    for table in ["customers", "products", "orders", "order_items"]:
        pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)
    return con

def _expected():
    orders = pd.read_csv("data/orders.csv").drop_duplicates()
    done = orders[orders["status"] == "completed"]
    items = pd.read_csv("data/order_items.csv")
    goods = (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]).groupby(items["order_id"]).sum()
    done = done.assign(goods=done["order_id"].map(goods))
    out = done.groupby("channel").agg(orders=("order_id", "size"), goods_pence=("goods", "sum"), shipping_pence=("shipping_pence", "sum"))
    return out.sort_values("goods_pence", ascending=False).reset_index()

def test_columns():
    """Returns channel, orders, goods_pence and shipping_pence"""
    got = pd.read_sql_query(QUERY, _db())
    assert list(got.columns) == ["channel", "orders", "goods_pence", "shipping_pence"], list(got.columns)

def test_order_counts():
    """Counts each completed order once (watch the duplicate rows and the join)"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert got["channel"].tolist() == exp["channel"].tolist()
    assert got["orders"].tolist() == exp["orders"].tolist(), f"got {got['orders'].tolist()}, expected {exp['orders'].tolist()}"

def test_money():
    """Goods and shipping totals aren't inflated by the join"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert got["goods_pence"].tolist() == exp["goods_pence"].tolist(), "goods_pence is off: duplicates or status?"
    assert got["shipping_pence"].tolist() == exp["shipping_pence"].tolist(), "shipping_pence is off: is it summed once per order?"

@@hint
Shipping belongs to the order, so aggregate the order lines to one row per order in a CTE first, then join that to the de-duplicated completed orders.
:::

:::exercise sql-mom-revenue Month-on-month revenue
Write a query returning one row per month (all 30 months, oldest first) with:

- `month`: `'YYYY-MM'`
- `revenue_pence`: goods revenue of **completed** orders placed that month (lines' `quantity * unit_price_pence - discount_pence`)
- `previous_pence`: the previous month's revenue (`NULL` for the first month)
- `mom_pct`: the change from the previous month in percent, rounded to 1 decimal place (`NULL` for the first month)

@@starter
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
SELECT strftime('%Y-%m', o.order_ts) AS month,
       SUM(i.quantity * i.unit_price_pence - i.discount_pence) AS revenue_pence
FROM orders o JOIN order_items i ON i.order_id = o.order_id
GROUP BY month
ORDER BY month
"""
print(pd.read_sql_query(QUERY, con).tail())

@@solution
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
WITH monthly AS (
    SELECT strftime('%Y-%m', o.order_ts) AS month,
           SUM(i.quantity * i.unit_price_pence - i.discount_pence) AS revenue_pence
    FROM (SELECT DISTINCT * FROM orders WHERE status = 'completed') o
    JOIN order_items i ON i.order_id = o.order_id
    GROUP BY month
)
SELECT month, revenue_pence,
       LAG(revenue_pence) OVER (ORDER BY month) AS previous_pence,
       ROUND(100.0 * (revenue_pence - LAG(revenue_pence) OVER (ORDER BY month))
             / LAG(revenue_pence) OVER (ORDER BY month), 1) AS mom_pct
FROM monthly
ORDER BY month
"""
print(pd.read_sql_query(QUERY, con).tail())

@@tests
import sqlite3
import numpy as np
import pandas as pd

def _db():
    con = sqlite3.connect(":memory:")
    for table in ["customers", "products", "orders", "order_items"]:
        pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)
    return con

def _expected():
    orders = pd.read_csv("data/orders.csv").drop_duplicates()
    done = orders[orders["status"] == "completed"]
    items = pd.read_csv("data/order_items.csv").merge(done[["order_id", "order_ts"]], on="order_id")
    items["month"] = items["order_ts"].str[:7]
    rev = (items["quantity"] * items["unit_price_pence"] - items["discount_pence"]).groupby(items["month"]).sum()
    return rev.sort_index()

def test_shape():
    """30 months, oldest first, with the four columns"""
    got = pd.read_sql_query(QUERY, _db())
    assert list(got.columns) == ["month", "revenue_pence", "previous_pence", "mom_pct"], list(got.columns)
    assert len(got) == 30 and got["month"].iloc[0] == "2023-01" and got["month"].iloc[-1] == "2025-06"

def test_revenue():
    """Revenue counts completed orders once each"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert got["revenue_pence"].tolist() == exp.tolist(), "check the status filter and the duplicate orders"

def test_lag_and_change():
    """previous_pence is last month's revenue and mom_pct the % change"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert pd.isna(got["previous_pence"].iloc[0]) and pd.isna(got["mom_pct"].iloc[0])
    assert got["previous_pence"].iloc[1:].tolist() == exp.iloc[:-1].tolist()
    pct = (100 * (exp - exp.shift(1)) / exp.shift(1)).round(1)
    assert np.allclose(got["mom_pct"].iloc[1:].astype(float), pct.iloc[1:], atol=0.051), "mom_pct = 100 * (this - previous) / previous"

@@hint
Build monthly revenue in a CTE from `(SELECT DISTINCT * FROM orders WHERE status = 'completed')` joined to `order_items`, then use `LAG(revenue_pence) OVER (ORDER BY month)` in the outer query. Multiply by `100.0`, not `100`.
:::

:::exercise sql-top3-region Top three products per region
For **completed** orders placed in **2024**, find each region's three best-selling products by units sold. Regions were typed inconsistently, so group by `LOWER(TRIM(region))` and return that lower-case form; leave out customers with no region and orders whose customer isn't in `customers`.

Return `region`, `product_name`, `units` and `rank` (1 to 3), ordered by `region` then `rank`. Break ties in units by `product_id` (lower first), so there are exactly three rows per region.

@@starter
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
SELECT c.region, p.product_name, SUM(i.quantity) AS units
FROM orders o
JOIN customers c ON c.customer_id = o.customer_id
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
GROUP BY c.region, p.product_name
ORDER BY units DESC
LIMIT 3
"""
print(pd.read_sql_query(QUERY, con))

@@solution
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
WITH units AS (
    SELECT LOWER(TRIM(c.region)) AS region, p.product_id, p.product_name, SUM(i.quantity) AS units
    FROM (SELECT DISTINCT * FROM orders
          WHERE status = 'completed' AND order_ts >= '2024-01-01' AND order_ts < '2025-01-01') o
    JOIN customers c ON c.customer_id = o.customer_id
    JOIN order_items i ON i.order_id = o.order_id
    JOIN products p ON p.product_id = i.product_id
    WHERE c.region IS NOT NULL
    GROUP BY 1, 2, 3
),
ranked AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY region ORDER BY units DESC, product_id) AS rank
    FROM units
)
SELECT region, product_name, units, rank
FROM ranked
WHERE rank <= 3
ORDER BY region, rank
"""
print(pd.read_sql_query(QUERY, con))

@@tests
import sqlite3
import pandas as pd

def _db():
    con = sqlite3.connect(":memory:")
    for table in ["customers", "products", "orders", "order_items"]:
        pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)
    return con

def _expected():
    o = pd.read_csv("data/orders.csv").drop_duplicates()
    o = o[(o["status"] == "completed") & (o["order_ts"] >= "2024-01-01") & (o["order_ts"] < "2025-01-01")]
    c = pd.read_csv("data/customers.csv").dropna(subset=["region"])
    c["region"] = c["region"].str.strip().str.lower()
    df = (pd.read_csv("data/order_items.csv").merge(o[["order_id", "customer_id"]], on="order_id")
          .merge(c[["customer_id", "region"]], on="customer_id").merge(pd.read_csv("data/products.csv"), on="product_id"))
    u = df.groupby(["region", "product_id", "product_name"], as_index=False)["quantity"].sum()
    u = u.sort_values(["region", "quantity", "product_id"], ascending=[True, False, True])
    u["rank"] = u.groupby("region").cumcount() + 1
    return u[u["rank"] <= 3].reset_index(drop=True)

def test_columns_and_size():
    """Three rows for each of the nine regions"""
    got = pd.read_sql_query(QUERY, _db())
    assert list(got.columns) == ["region", "product_name", "units", "rank"], list(got.columns)
    assert sorted(got["region"].unique()) == sorted(_expected()["region"].unique()), sorted(got["region"].unique())
    assert len(got) == 27 and got.groupby("region").size().eq(3).all()

def test_products_and_units():
    """The right products and unit counts, in rank order"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert got["product_name"].tolist() == exp["product_name"].tolist()
    assert got["units"].tolist() == exp["quantity"].tolist(), "units differ: duplicates, status or the year filter?"
    assert got["rank"].tolist() == [1, 2, 3] * 9

@@hint
Aggregate units per cleaned region and product in one CTE, then add `ROW_NUMBER() OVER (PARTITION BY region ORDER BY units DESC, product_id)` in a second CTE, and keep rows with a rank of 3 or less in the final `SELECT`.
:::

:::exercise sql-cohort-retention Cohort retention
A customer's **cohort** is the month of their first order that wasn't cancelled. Using de-duplicated, non-cancelled orders, return for the cohorts `2024-01` to `2024-06` and `month_number` 0 to 6:

- `cohort`: `'YYYY-MM'`
- `month_number`: months between the cohort month and the order's month (0 is the first month)
- `customers`: distinct customers from the cohort who ordered in that month
- `cohort_size`: customers in the cohort
- `retention`: `customers / cohort_size`, rounded to 3 decimal places

Order by `cohort`, then `month_number`. (Every combination has at least one customer, so there are 42 rows.)

@@starter
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
SELECT strftime('%Y-%m', MIN(order_ts)) AS cohort, COUNT(*) AS cohort_size
FROM orders
GROUP BY customer_id
LIMIT 5
"""
print(pd.read_sql_query(QUERY, con))

@@solution
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
WITH valid AS (
    SELECT DISTINCT customer_id, order_ts FROM orders WHERE status <> 'cancelled'
),
firsts AS (
    SELECT customer_id, strftime('%Y-%m', MIN(order_ts)) AS cohort FROM valid GROUP BY customer_id
),
activity AS (
    SELECT DISTINCT v.customer_id, f.cohort,
           (CAST(strftime('%Y', v.order_ts) AS INTEGER) - CAST(substr(f.cohort, 1, 4) AS INTEGER)) * 12
         + (CAST(strftime('%m', v.order_ts) AS INTEGER) - CAST(substr(f.cohort, 6, 2) AS INTEGER)) AS month_number
    FROM valid v JOIN firsts f ON f.customer_id = v.customer_id
),
sizes AS (
    SELECT cohort, COUNT(*) AS cohort_size FROM firsts GROUP BY cohort
)
SELECT a.cohort, a.month_number, COUNT(*) AS customers, s.cohort_size,
       ROUND(1.0 * COUNT(*) / s.cohort_size, 3) AS retention
FROM activity a JOIN sizes s ON s.cohort = a.cohort
WHERE a.cohort BETWEEN '2024-01' AND '2024-06' AND a.month_number <= 6
GROUP BY a.cohort, a.month_number, s.cohort_size
ORDER BY a.cohort, a.month_number
"""
print(pd.read_sql_query(QUERY, con).head(8))

@@tests
import sqlite3
import numpy as np
import pandas as pd

def _db():
    con = sqlite3.connect(":memory:")
    for table in ["customers", "products", "orders", "order_items"]:
        pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)
    return con

def _expected():
    o = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
    o = o[o["status"] != "cancelled"]
    month = o["order_ts"].dt.year * 12 + o["order_ts"].dt.month
    first = month.groupby(o["customer_id"]).transform("min")
    act = pd.DataFrame({"customer_id": o["customer_id"], "first": first, "n": month - first}).drop_duplicates()
    act["cohort"] = ((act["first"] - 1) // 12).astype(str) + "-" + ((act["first"] - 1) % 12 + 1).map("{:02d}".format)
    sizes = act[act["n"] == 0].groupby("cohort").size()
    t = act[(act["cohort"] >= "2024-01") & (act["cohort"] <= "2024-06") & (act["n"] <= 6)]
    t = t.groupby(["cohort", "n"]).size().rename("customers").reset_index()
    t["cohort_size"] = t["cohort"].map(sizes)
    return t

def test_shape():
    """42 rows: six cohorts, months 0 to 6"""
    got = pd.read_sql_query(QUERY, _db())
    assert list(got.columns) == ["cohort", "month_number", "customers", "cohort_size", "retention"], list(got.columns)
    assert len(got) == 42, f"got {len(got)} rows"
    assert got["month_number"].tolist() == list(range(7)) * 6

def test_cohort_sizes():
    """Cohort sizes ignore cancelled and duplicate orders"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert got["cohort_size"].tolist() == exp["cohort_size"].tolist()
    assert (got.loc[got["month_number"] == 0, "retention"] == 1.0).all(), "month 0 retention should be 1.0"

def test_retention():
    """Customers active in each month, and the retention rate"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert got["customers"].tolist() == exp["customers"].tolist(), "count distinct customers per month, not orders"
    assert np.allclose(got["retention"], (exp["customers"] / exp["cohort_size"]).round(3))

@@hint
Build it in CTEs: valid orders; each customer's first month (`firsts`); one row per customer per month they ordered with its `month_number` (`SELECT DISTINCT` matters: two orders in a month count once); cohort sizes. Then join and group by cohort and month number.
:::

:::exercise sql-inactivity-spells Customer inactivity spells
The shop sends a win-back email to customers who haven't ordered for 90 days. Using de-duplicated orders that weren't cancelled, split each customer's orders into **active spells**: a new spell starts with their first order, and with any order placed **more than 90 days** after their previous one (measure the gap with `julianday`).

Return one row per customer who had **at least two spells**, with:

- `customer_id`
- `orders`: their number of valid orders
- `spells`: their number of spells
- `longest_gap_days`: the longest gap between consecutive orders, in days, rounded to 1 decimal place

Order by `spells` (most first), then `customer_id`.

@@starter
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
SELECT customer_id, COUNT(*) AS orders, 1 AS spells, 0.0 AS longest_gap_days
FROM orders
GROUP BY customer_id
HAVING COUNT(*) >= 2
"""
print(pd.read_sql_query(QUERY, con).head())

@@solution
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for table in ["customers", "products", "orders", "order_items"]:
    pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)

QUERY = """
WITH valid AS (
    SELECT DISTINCT * FROM orders WHERE status <> 'cancelled'
),
gaps AS (
    SELECT customer_id, order_ts,
           julianday(order_ts) - julianday(LAG(order_ts) OVER (PARTITION BY customer_id ORDER BY order_ts, order_id)) AS gap
    FROM valid
)
SELECT customer_id,
       COUNT(*) AS orders,
       SUM(CASE WHEN gap IS NULL OR gap > 90 THEN 1 ELSE 0 END) AS spells,
       ROUND(MAX(gap), 1) AS longest_gap_days
FROM gaps
GROUP BY customer_id
HAVING SUM(CASE WHEN gap IS NULL OR gap > 90 THEN 1 ELSE 0 END) >= 2
ORDER BY spells DESC, customer_id
"""
print(pd.read_sql_query(QUERY, con).head())

@@tests
import sqlite3
import numpy as np
import pandas as pd

def _db():
    con = sqlite3.connect(":memory:")
    for table in ["customers", "products", "orders", "order_items"]:
        pd.read_csv(f"data/{table}.csv").to_sql(table, con, index=False)
    return con

def _expected():
    o = pd.read_csv("data/orders.csv", parse_dates=["order_ts"]).drop_duplicates()
    o = o[o["status"] != "cancelled"].sort_values(["customer_id", "order_ts", "order_id"])
    gap = o.groupby("customer_id")["order_ts"].diff().dt.total_seconds() / 86400
    o = o.assign(gap=gap, new=(gap.isna() | (gap > 90)).astype(int))
    t = o.groupby("customer_id").agg(orders=("order_id", "size"), spells=("new", "sum"), longest_gap_days=("gap", "max"))
    t = t[t["spells"] >= 2].reset_index()
    return t.sort_values(["spells", "customer_id"], ascending=[False, True]).reset_index(drop=True)

def test_columns_and_customers():
    """One row per customer with two or more spells, in the right order"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert list(got.columns) == ["customer_id", "orders", "spells", "longest_gap_days"], list(got.columns)
    assert len(got) == len(exp), f"got {len(got)} customers, expected {len(exp)}"
    assert got["customer_id"].tolist() == exp["customer_id"].tolist()

def test_counts():
    """Orders and spells per customer"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert got["orders"].tolist() == exp["orders"].tolist(), "count valid, de-duplicated orders"
    assert got["spells"].tolist() == exp["spells"].tolist(), "a spell starts at the first order and after any gap over 90 days"

def test_longest_gap():
    """Longest gap in days"""
    got = pd.read_sql_query(QUERY, _db())
    exp = _expected()
    assert np.allclose(got["longest_gap_days"], exp["longest_gap_days"].round(1), atol=0.11)

@@hint
Use `LAG(order_ts) OVER (PARTITION BY customer_id ORDER BY order_ts)` to get each order's previous order, and `julianday(...) - julianday(...)` for the gap. A spell starts where the gap is `NULL` (the first order) or over 90, so the number of spells is the sum of that flag. You don't need to number the islands to count them.
:::

:::quiz sql-quiz Check your judgement
? A query joining `orders` to `order_items` reports total shipping about 40% higher than finance invoiced. What's the most likely cause?
- [ ] SQLite rounds integers
- [x] Shipping is an order-level column, repeated on every order line by the join
- [ ] The `LEFT JOIN` should have been an `INNER JOIN`
> Aggregate each table to the same grain before joining, or sum order-level columns from the orders table alone.

? `SELECT * FROM customers WHERE customer_id NOT IN (SELECT referrer_id FROM customers)` returns no rows, though you know some customers referred nobody. Why?
- [x] `referrer_id` contains `NULL`s, and `x NOT IN (..., NULL)` is never true
- [ ] `NOT IN` doesn't work with subqueries in SQLite
- [ ] The subquery needs `DISTINCT`
> Use `NOT EXISTS`, or filter the `NULL`s out of the subquery.

? You need each customer's three most recent orders, exactly three even if two share a timestamp. Which do you use?
- [x] `ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_ts DESC, order_id DESC)`
- [ ] `RANK() OVER (PARTITION BY customer_id ORDER BY order_ts DESC)`
- [ ] `GROUP BY customer_id ... LIMIT 3`
> `RANK` gives ties the same number, so you could get four rows; `LIMIT` applies to the whole result, not per customer.

? Your 7-day moving average of daily orders comes out higher than expected for the shop's first months. What's the likely bug?
- [ ] `AVG` ignores zeros
- [x] Days with no orders have no row, so 7 rows span more than 7 days and quiet days are skipped
- [ ] The frame should be `RANGE`
> Left-join to a date spine and treat missing days as 0.

? A month-on-month revenue chart shows December up and January down every year. What should the trading pack add?
- [ ] Nothing: the growth rates are what they are
- [x] Year-on-year change (`LAG(revenue, 12)`), so seasonal swings don't look like trends
- [ ] A 3-month moving average instead of monthly figures
> In a seasonal business, compare a month with the same month last year.

? When is SQL a better tool than pandas?
- [x] When the data is in a database too big to pull into memory and the logic will run as a scheduled report
- [ ] When you need a pivot table for a chart
- [ ] Never: pandas can do everything SQL can
> Let the database filter and aggregate near the data; reshape and model the result in pandas.
:::

## What's next

SQL lets the database do the heavy lifting. [Time series with pandas](/learn/data-analysis/time-series) returns to pandas for data ordered in time, including time zones and clock changes, and [Data bigger than memory](/learn/data-analysis/larger-than-memory-data) uses DuckDB, Parquet and Polars on files too big for pandas alone.
