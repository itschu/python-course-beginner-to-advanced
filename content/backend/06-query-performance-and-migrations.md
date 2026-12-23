---
title: Query performance and migrations
summary: Find out why a query is slow and fix it. Read query plans in SQLite and PostgreSQL, choose B-tree and composite indexes (and know when they hurt), remove N+1 queries, size connection pools, paginate with keyset cursors, then change a live schema safely with Alembic and expand-and-contract migrations.
minutes: 80
kind: lesson
---

An online homeware shop's support team uses an internal page that lists orders, newest first, with their lines. When the shop was new it loaded instantly. Two years and a few hundred thousand orders later it takes seconds, page 300 times out, and the database's CPU sits near 100% every Monday morning. Last month, a migration that renamed one column took the checkout down for four minutes.

None of this is fixed by a faster server. It's fixed by knowing what the database does with each query, sending it fewer and better queries, and changing the schema in steps that never break the code that's running. This lesson uses the shop data from [SQL for analysis](/learn/data-analysis/sql-for-analysis) (`orders.csv` and `order_items.csv`) and the models from [Databases with SQL and SQLAlchemy](/learn/backend/databases-sql-sqlalchemy).

## Measure the work, not the stopwatch

Timings in a browser, on a shared laptop or in CI jump around too much to compare two versions of a query. Two measures don't:

- **How many queries a request sends.** A page that sends 51 queries is slow on any machine.
- **How much work each query does.** SQLite can call a Python function every few steps of its virtual machine; counting the calls gives a repeatable measure of effort. On PostgreSQL the equivalents are the row and buffer counts in `EXPLAIN ANALYZE`.

```python
import sqlite3

import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
print(con.execute("SELECT COUNT(*), COUNT(DISTINCT customer_id) FROM orders").fetchone())

steps = 0
def tick():
    global steps
    steps += 1
con.set_progress_handler(tick, 1)          # call tick() on every virtual-machine step

def work(sql, params=()):
    """Run a query and return (rows, steps the database took)."""
    global steps
    steps = 0
    rows = con.execute(sql, params).fetchall()
    return rows, steps

query = "SELECT order_id, order_ts, status FROM orders WHERE customer_id = ? ORDER BY order_ts DESC LIMIT 20"
rows, cost = work(query, (10001,))
print(len(rows), "orders for one customer, in", cost, "steps")
```

That's tens of thousands of steps to find a handful of rows. To see why, ask the database for its plan.

## Reading a query plan

`EXPLAIN QUERY PLAN` (SQLite) and `EXPLAIN` (PostgreSQL) show how the database intends to run a query, without running it:

```python
import sqlite3

import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)

def plan(sql, params=()):
    return [row[3] for row in con.execute("EXPLAIN QUERY PLAN " + sql, params)]

query = "SELECT order_id, order_ts, status FROM orders WHERE customer_id = ? ORDER BY order_ts DESC LIMIT 20"
print("no index:       ", plan(query, (10001,)))
con.execute("CREATE INDEX ix_orders_customer ON orders (customer_id)")
print("customer index: ", plan(query, (10001,)))
con.execute("CREATE INDEX ix_orders_customer_ts ON orders (customer_id, order_ts)")
print("composite index:", plan(query, (10001,)))
```

- **`SCAN orders`** reads every row. Fine for a small table or a query that needs most rows; a disaster for "find one customer's orders" in a big one.
- **`SEARCH orders USING INDEX ...`** jumps to the matching rows through an index.
- **`USE TEMP B-TREE FOR ORDER BY`** means the database sorts the results itself, after finding them. With the composite index the rows come out of the index already in order, and the sort disappears.

With the composite index the same query takes a few dozen steps instead of tens of thousands (run the measuring cell above again with the index added to see it).

### PostgreSQL's EXPLAIN ANALYZE

PostgreSQL's `EXPLAIN (ANALYZE, BUFFERS)` runs the query and reports what really happened. This is the same query on a PostgreSQL 18 table of one million orders (generated with `generate_series`), before and after the composite index. It can't run in the browser; the output is copied from a real run:

```text static
-- before
Limit  (cost=14542.50..14544.83 rows=20 width=25) (actual time=22.628..26.834 rows=16.00 loops=1)
  Buffers: shared hit=8410
  ->  Gather Merge  (cost=14542.50..14544.95 rows=21 width=25) (actual time=22.626..26.830 rows=16.00 loops=1)
        Workers Planned: 2
        ->  Sort  (cost=13542.48..13542.50 rows=9 width=25) (actual time=15.229..15.230 rows=5.33 loops=3)
              Sort Key: order_ts DESC
              ->  Parallel Seq Scan on orders  (cost=0.00..13542.33 rows=9 width=25) (actual time=1.384..15.015 rows=5.33 loops=3)
                    Filter: (customer_id = 4242)
                    Rows Removed by Filter: 333328
Execution Time: 26.869 ms

-- after CREATE INDEX ix_orders_customer_ts ON orders (customer_id, order_ts)
Limit  (cost=0.42..84.58 rows=20 width=25) (actual time=0.034..0.058 rows=16.00 loops=1)
  Buffers: shared hit=16 read=3
  ->  Index Scan Backward using ix_orders_customer_ts on orders  (cost=0.42..88.79 rows=21 width=25) (actual time=0.032..0.055 rows=16.00 loops=1)
        Index Cond: (customer_id = 4242)
Execution Time: 0.076 ms
```

How to read it:

- Read from the most indented line outwards: that's where rows start. Each node feeds its parent.
- **`cost=startup..total`** is the planner's estimate in arbitrary units; **`actual time`** is milliseconds per loop. **`rows`** (estimated) versus **actual `rows`** is the most useful comparison: when they differ by orders of magnitude, the planner's statistics are stale or misleading, and it chooses badly. `ANALYZE orders` refreshes them.
- **`Rows Removed by Filter: 333328`** (per worker, three workers) is the smoking gun: a million rows read to return 16.
- **`Buffers: shared hit=8410`** is 8 KB pages read from memory; `read=` would be pages read from disk. Before the index, 8,410 pages; after, 19. That ratio holds on any machine, unlike the milliseconds.
- **`Index Scan Backward`**: the index is stored in ascending order, and PostgreSQL walks it backwards for `ORDER BY order_ts DESC`. No sort node.

Run `EXPLAIN ANALYZE` on a copy of production data, not your laptop's ten test rows: the planner rightly scans tiny tables, so plans on toy data tell you nothing. And remember that `ANALYZE` really runs the statement: wrap an `UPDATE` or `DELETE` in `BEGIN; ... ROLLBACK;`.

## How B-tree indexes work

The default index type in SQLite, PostgreSQL and MySQL is a **B-tree**: the indexed values kept sorted in a shallow tree of pages, each entry pointing at its row. Finding a value means walking from the root to a leaf, three or four page reads even for millions of rows. Because the entries are sorted, a B-tree also serves **ranges** (`order_ts >= '2025-01-01'`), **prefixes** (`LIKE 'Fern%'`) and **ordering** (`ORDER BY`), not only equality.

A **composite index** on `(customer_id, order_ts)` is sorted by customer, then by time within each customer, like a phone book sorted by surname, then first name. That gives the **leftmost-prefix rule**: the index helps queries that constrain its leading columns.

```python
import sqlite3

import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
con.execute("CREATE INDEX ix_orders_customer_ts ON orders (customer_id, order_ts)")

def plan(sql):
    return " | ".join(row[3] for row in con.execute("EXPLAIN QUERY PLAN " + sql))

print(plan("SELECT * FROM orders WHERE customer_id = 10001"))
print(plan("SELECT * FROM orders WHERE customer_id = 10001 AND order_ts >= '2024-01-01'"))
print(plan("SELECT * FROM orders WHERE order_ts >= '2024-01-01'"))                       # second column only
print(plan("SELECT customer_id, order_ts FROM orders WHERE customer_id = 10001"))        # everything is in the index
print(plan("SELECT * FROM orders WHERE date(order_ts) = '2024-03-01'"))                   # a function of the column
```

- Equality on the first column, then a range on the second: the index is used for both.
- A condition on the second column alone can't use it: the times are scattered across every customer. That query needs its own index on `order_ts`.
- When every column the query needs is in the index, the database never touches the table: a **covering index**. PostgreSQL can add non-key columns with `INCLUDE (...)` for this.
- Wrapping the column in a function (`date(order_ts)`, `lower(email)`) hides it from the index. Rewrite the condition as a range (`order_ts >= '2024-03-01' AND order_ts < '2024-03-02'`), or create an **expression index** on exactly that function.

Put equality columns first and the range or sort column last. The order matters: an index on `(order_ts, customer_id)` would be almost useless for one customer's orders.

## When indexes hurt

An index isn't free:

- **Every write updates every index.** An insert into a table with six indexes does seven B-tree inserts.
- **They take space and memory**, and an index that doesn't fit in memory is read from disk.
- **They don't help unselective conditions.** If a third of orders are `completed`, reading the table straight through is cheaper than jumping between index and table a third of a million times, so the planner ignores the index (and was right to).
- **Each one is a decision the planner has to make**, and with many overlapping indexes it occasionally makes the wrong one.

```python
import sqlite3

import pandas as pd

rows = pd.read_csv("data/orders.csv").drop_duplicates()
records = list(rows[["order_id", "customer_id", "order_ts", "channel", "status", "shipping_pence"]].itertuples(index=False, name=None))

def insert_cost(indexes):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE orders (order_id INTEGER PRIMARY KEY, customer_id INTEGER, order_ts TEXT, channel TEXT, status TEXT, shipping_pence INTEGER)")
    for i, cols in enumerate(indexes):
        con.execute(f"CREATE INDEX ix_{i} ON orders ({cols})")
    steps = 0
    def tick():
        nonlocal steps
        steps += 1
    con.set_progress_handler(tick, 1)
    con.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)", records)
    return steps

base = insert_cost([])
for indexes in [["customer_id, order_ts"], ["customer_id, order_ts", "order_ts", "status", "channel", "shipping_pence"]]:
    print(f"{len(indexes)} index(es): {insert_cost(indexes) / base:.2f}x the work of inserting with none")
```

Index the queries you actually run, check with the plan that each index is used, and drop the ones that aren't (PostgreSQL counts index use in `pg_stat_user_indexes.idx_scan`).

## N+1 queries

The support page shows 50 orders, each with its total. With SQLAlchemy's default **lazy loading**, touching `order.items` on each order sends another query, so the page sends 1 query for the orders plus 1 per order: **N+1**. Each query is fast; fifty round trips to a database server across a network are not. The cell counts every statement with a SQLAlchemy event, which works on any database:

```python
import pandas as pd
from sqlalchemy import ForeignKey, create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, joinedload, mapped_column, relationship, selectinload

class Base(DeclarativeBase):
    pass

class Order(Base):
    __tablename__ = "orders"
    order_id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(index=True)
    order_ts: Mapped[str] = mapped_column(index=True)
    status: Mapped[str]
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order")

class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.order_id"), index=True)
    quantity: Mapped[int]
    unit_price_pence: Mapped[int]
    order: Mapped[Order] = relationship(back_populates="items")

engine = create_engine("sqlite://")
Base.metadata.create_all(engine)
with engine.begin() as conn:
    pd.read_csv("data/orders.csv").drop_duplicates()[["order_id", "customer_id", "order_ts", "status"]].to_sql("orders", conn, if_exists="append", index=False)
    pd.read_csv("data/order_items.csv")[["order_id", "quantity", "unit_price_pence"]].to_sql("order_items", conn, if_exists="append", index=False)

statements = []
@event.listens_for(engine, "before_cursor_execute")
def record(conn, cursor, statement, parameters, context, executemany):
    statements.append(statement)

def latest_orders(session, *options):
    stmt = select(Order).order_by(Order.order_ts.desc(), Order.order_id.desc()).limit(50).options(*options)
    return [(o.order_id, sum(i.quantity * i.unit_price_pence for i in o.items)) for o in session.scalars(stmt).unique()]

for label, options in [("lazy (default)", ()), ("selectinload", (selectinload(Order.items),)), ("joinedload", (joinedload(Order.items),))]:
    statements.clear()
    with Session(engine) as session:
        result = latest_orders(session, *options)
    print(f"{label:15} {len(statements):3} queries  first rows: {result[:2]}")
```

Same answer, 51 queries against 2 or 1.

- **`selectinload`** sends a second query, `SELECT ... FROM order_items WHERE order_id IN (...)`, for all the orders at once. It's the right default for one-to-many collections.
- **`joinedload`** fetches everything in one query with a `LEFT OUTER JOIN`. Each order's columns are repeated on every one of its lines, which wastes bandwidth for big collections, and SQLAlchemy needs `.unique()` to fold the duplicates back together. It suits many-to-one links (each item's product).
- Set `lazy="raise"` on a relationship (or use the `raiseload("*")` option) to make any accidental lazy load an error in development, so N+1s are caught in tests rather than in production.

The loop over `m.home_team` in [Databases with SQL and SQLAlchemy](/learn/backend/databases-sql-sqlalchemy) is an N+1 too, invisible with three matches.

## Connection pooling

Opening a database connection costs a network round trip, authentication and, for PostgreSQL, a new server process. So applications keep a **pool** of open connections and lend them out per request. SQLAlchemy's `QueuePool` keeps up to `pool_size` connections (5 by default), allows `max_overflow` extra (10) under load, and makes a request wait up to `pool_timeout` seconds (30) for one to come free before failing:

```python
import os
import tempfile

from sqlalchemy import create_engine
from sqlalchemy.exc import TimeoutError as PoolTimeout

path = os.path.join(tempfile.mkdtemp(), "shop.db")
engine = create_engine(f"sqlite:///{path}", pool_size=2, max_overflow=1, pool_timeout=0.2)

held = [engine.connect() for _ in range(3)]       # three slow requests, each holding a connection
print(type(engine.pool).__name__, "|", engine.pool.status())
try:
    engine.connect()                              # a fourth request
except PoolTimeout as e:
    print("fourth request:", str(e).split(" (Background")[0])
for conn in held:
    conn.close()                                  # closing returns the connection to the pool
print(engine.pool.status())
engine.dispose()
```

The arithmetic that matters in production: every worker process has its own pool. Four containers with two Uvicorn workers each and SQLAlchemy's defaults can open 4 × 2 × (5 + 10) = 120 connections, and PostgreSQL's default `max_connections` is 100. When the pool is the bottleneck, requests queue for a connection and time out even though the database is idle; when it's too big, the database spends its memory on idle connections. Rules of thumb:

- Size pools so the total across all processes stays well under the server's limit, leaving room for migrations and admin sessions.
- Never hold a connection while waiting on something else (an external API, a long computation): it's a connection nobody else can use.
- Hosted databases close idle connections. `pool_pre_ping=True` checks each connection before lending it out; `pool_recycle=1800` replaces connections older than 30 minutes.
- **Serverless functions** start many short-lived processes, so per-process pools multiply fast. Use the provider's pooled connection string (Neon, Supabase and others run PgBouncer in front of PostgreSQL) and a small pool, or `poolclass=NullPool` so the external pooler does the pooling.

## Pagination that stays fast: keyset cursors

`LIMIT 20 OFFSET 5980` (page 300) makes the database produce and throw away 5,980 rows before returning 20. The cost grows with the page number. Offsets also misbehave when data changes: if a new order arrives while someone reads page 1, every row shifts down by one, and the first row of page 2 is the last row they already saw.

**Keyset pagination** (also called cursor or seek pagination) remembers where the last page ended and asks for the rows after it. With an index on the sort columns, every page costs the same:

```python
import sqlite3

import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
con.execute("CREATE INDEX ix_orders_ts_id ON orders (order_ts, order_id)")
print("timestamps shared by more than one order:",
      con.execute("SELECT COUNT(*) FROM (SELECT order_ts FROM orders GROUP BY order_ts HAVING COUNT(*) > 1)").fetchone()[0])

steps = 0
def tick():
    global steps
    steps += 1
con.set_progress_handler(tick, 1)

OFFSET_SQL = "SELECT order_id, order_ts FROM orders ORDER BY order_ts DESC, order_id DESC LIMIT 20 OFFSET ?"
KEYSET_SQL = """SELECT order_id, order_ts FROM orders
                WHERE (order_ts, order_id) < (?, ?)
                ORDER BY order_ts DESC, order_id DESC LIMIT 20"""

for page in [2, 50, 500]:
    offset = (page - 1) * 20
    con.set_progress_handler(None, 1)
    last_ts, last_id = con.execute("SELECT order_ts, order_id FROM orders ORDER BY order_ts DESC, order_id DESC LIMIT 1 OFFSET ?", (offset - 1,)).fetchone()
    con.set_progress_handler(tick, 1)
    steps = 0
    by_offset = con.execute(OFFSET_SQL, (offset,)).fetchall()
    offset_steps = steps
    steps = 0
    by_keyset = con.execute(KEYSET_SQL, (last_ts, last_id)).fetchall()
    print(f"page {page:3}: offset {offset_steps:6} steps, keyset {steps:4} steps, same rows: {by_offset == by_keyset}")
print([row[3] for row in con.execute("EXPLAIN QUERY PLAN " + KEYSET_SQL, ("2024-01-01", 1))])
```

The sort must be **unique**, or rows with equal timestamps can be skipped or repeated between pages; the cell shows the shop has many shared timestamps, so `order_id` breaks the ties. The row-value comparison `(order_ts, order_id) < (?, ?)` works in SQLite and PostgreSQL. In an API, return the last row's values as an opaque `next_cursor` string (often base64-encoded JSON) and accept it back as `?cursor=`. The trade-off: there's no "jump to page 300", only next (and, with a reversed query, previous). That's what feeds, logs and admin lists need anyway.

## Migrations with Alembic

The schema of a live database changes through **migrations**: small, versioned scripts kept in the repository, reviewed like code, and applied in order by a tool that records which ones have run. For SQLAlchemy that tool is **Alembic**. It isn't available in the browser, so this section is static; run it in the companion project or any project with `pip install alembic`.

```bash static
alembic init migrations                                   # creates alembic.ini and migrations/env.py
# in migrations/env.py:  from app.db import Base;  target_metadata = Base.metadata
alembic revision --autogenerate -m "orders: rename channel, add total and index"
alembic upgrade head                                      # apply everything not yet applied
alembic downgrade -1                                      # undo the last one
alembic upgrade head --sql                                # print the SQL instead of running it
```

`--autogenerate` compares your models with the real database and writes a draft. Here the model's `channel` column was renamed to `sales_channel`, a `total_pence` column and a composite index were added, and this is what Alembic 1.20 generated against PostgreSQL:

```python static
def upgrade() -> None:
    """Upgrade schema."""
    # ### commands auto generated by Alembic - please adjust! ###
    op.add_column('orders', sa.Column('sales_channel', sa.String(length=20), nullable=False))
    op.add_column('orders', sa.Column('total_pence', sa.Integer(), nullable=False))
    op.create_index('ix_orders_customer_ts', 'orders', ['customer_id', 'order_ts'], unique=False)
    op.drop_column('orders', 'channel')
    # ### end Alembic commands ###
```

The comment says "please adjust!", and it means it. Reviewing this draft finds three problems:

1. **The rename became add-and-drop.** Alembic can't tell a rename from a new column plus a deleted one, so applying this would throw away every order's channel.
2. **`NOT NULL` columns with no default** can't be added to a table that has rows. Applied to a table with one order, it failed: `column "sales_channel" of relation "orders" contains null values`.
3. **`CREATE INDEX` blocks writes** to the table while it builds, which on a big table means minutes of failed checkouts.

Autogenerate also misses or mishandles changes to server defaults, some type changes, enum values, constraint names and anything about data, so every generated migration gets read before it's committed. The fixed version follows the approach in the next section; it ran forwards and backwards against PostgreSQL:

```python static
def upgrade() -> None:
    # Expand only: nothing here breaks the code that is running now.
    op.add_column("orders", sa.Column("sales_channel", sa.String(length=20), nullable=True))
    op.add_column("orders", sa.Column("total_pence", sa.Integer(), nullable=False, server_default="0"))
    # CREATE INDEX CONCURRENTLY doesn't block writes, but can't run inside a transaction
    with op.get_context().autocommit_block():
        op.create_index("ix_orders_customer_ts", "orders", ["customer_id", "order_ts"],
                        postgresql_concurrently=True, if_not_exists=True)
    # channel is dropped by a later migration, once no running code reads it


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index("ix_orders_customer_ts", table_name="orders", postgresql_concurrently=True, if_exists=True)
    op.drop_column("orders", "total_pence")
    op.drop_column("orders", "sales_channel")
```

Adding a column with a constant default is instant in PostgreSQL 11 and later (older versions rewrote the whole table). Run migrations as a separate deploy step (a release command or a one-off job), not at application startup, so ten starting containers don't all try at once. It's also what makes `create_all` at startup, as the companion project does, unnecessary in bigger projects.

## Expand and contract

During a deploy, old and new versions of your code run side by side for a while, and a rollback brings the old one back. So every schema change must work with **both** versions. Renaming `orders.channel` to `sales_channel` with a single `RENAME COLUMN` breaks whichever version expects the other name. **Expand and contract** splits it into safe steps:

1. **Expand**: add `sales_channel`, nullable. Old code ignores it.
2. Deploy code that **writes both** columns and still reads `channel`.
3. **Backfill**: copy `channel` into `sales_channel` for old rows, in batches.
4. Add the `NOT NULL` constraint, now that every row has a value.
5. Deploy code that **reads** `sales_channel` (still writing both, so a rollback is safe).
6. Deploy code that stops writing `channel`.
7. **Contract**: drop `channel`.

The backfill is the step that most often takes a site down: one `UPDATE` over millions of rows holds row locks for its whole duration and produces a huge transaction. Do it in small batches, each its own transaction, walking the primary key:

```python
import sqlite3

import pandas as pd

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
con.execute("ALTER TABLE orders ADD COLUMN sales_channel TEXT")         # step 1: expand

def backfill(con, batch_size=1000):
    last_id, batches = 0, 0
    while True:
        with con:                                                       # one short transaction per batch
            ids = [r[0] for r in con.execute(
                "SELECT order_id FROM orders WHERE order_id > ? ORDER BY order_id LIMIT ?", (last_id, batch_size))]
            if not ids:
                return batches
            con.execute(
                "UPDATE orders SET sales_channel = channel WHERE order_id BETWEEN ? AND ? AND sales_channel IS NULL",
                (ids[0], ids[-1]))
        last_id, batches = ids[-1], batches + 1

print("batches:", backfill(con))
print("rows still missing a value:", con.execute("SELECT COUNT(*) FROM orders WHERE sales_channel IS NULL").fetchone()[0])
print("rows that differ:", con.execute("SELECT COUNT(*) FROM orders WHERE sales_channel <> channel").fetchone()[0])
```

The `AND sales_channel IS NULL` makes the backfill safe to stop and rerun, and stops it overwriting values the new code has already written. On PostgreSQL, step 4 is `ALTER TABLE orders ADD CONSTRAINT sales_channel_not_null CHECK (sales_channel IS NOT NULL) NOT VALID`, then `ALTER TABLE orders VALIDATE CONSTRAINT sales_channel_not_null` (which checks old rows without blocking writes); since PostgreSQL 12, `SET NOT NULL` then uses that constraint instead of scanning the table under a lock. Set `lock_timeout` in migrations too, so a migration waiting behind a long query gives up rather than queueing every request behind it.

## Worked case: the support team's order list

Here is the slow page and the fix, as FastAPI endpoints over the shop's real orders. `v1` is what the shop had: offset pages, lazy-loaded lines, no index on the sort. `v2` uses a composite index, `selectinload` and a keyset cursor. A middleware-style counter records the queries and SQLite steps per request.

```python
import base64
import json

import httpx
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from sqlalchemy import ForeignKey, Index, create_engine, event, select, tuple_
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, selectinload
from sqlalchemy.pool import StaticPool

class Base(DeclarativeBase):
    pass

class Order(Base):
    __tablename__ = "orders"
    order_id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int]
    order_ts: Mapped[str]
    status: Mapped[str]
    items: Mapped[list["OrderItem"]] = relationship()

class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.order_id"), index=True)
    quantity: Mapped[int]
    unit_price_pence: Mapped[int]

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
Base.metadata.create_all(engine)
with engine.begin() as conn:
    pd.read_csv("data/orders.csv").drop_duplicates()[["order_id", "customer_id", "order_ts", "status"]].to_sql("orders", conn, if_exists="append", index=False)
    pd.read_csv("data/order_items.csv")[["order_id", "quantity", "unit_price_pence"]].to_sql("order_items", conn, if_exists="append", index=False)

meter = {"queries": 0, "steps": 0}
@event.listens_for(engine, "before_cursor_execute")
def count_query(conn, cursor, statement, parameters, context, executemany):
    meter["queries"] += 1
raw = engine.raw_connection()                     # StaticPool: the one connection every session uses
raw.driver_connection.set_progress_handler(lambda: meter.__setitem__("steps", meter["steps"] + 1) or 0, 1)
raw.close()

def as_json(o):
    return {"order_id": o.order_id, "ts": o.order_ts, "status": o.status,
            "total_pence": sum(i.quantity * i.unit_price_pence for i in o.items)}

app = FastAPI()

@app.get("/v1/orders")
async def orders_v1(page: int = Query(1, ge=1)):
    with Session(engine) as session:
        stmt = select(Order).order_by(Order.order_ts.desc(), Order.order_id.desc()).limit(20).offset((page - 1) * 20)
        return {"orders": [as_json(o) for o in session.scalars(stmt)]}

def encode(o):
    return base64.urlsafe_b64encode(json.dumps([o.order_ts, o.order_id]).encode()).decode()

@app.get("/v2/orders")
async def orders_v2(cursor: str | None = None):
    stmt = (select(Order).options(selectinload(Order.items))
            .order_by(Order.order_ts.desc(), Order.order_id.desc()).limit(20))
    if cursor:
        try:
            ts, oid = json.loads(base64.urlsafe_b64decode(cursor))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid cursor")
        stmt = stmt.where(tuple_(Order.order_ts, Order.order_id) < (ts, oid))
    with Session(engine) as session:
        rows = session.scalars(stmt).all()
        return {"orders": [as_json(o) for o in rows], "next_cursor": encode(rows[-1]) if len(rows) == 20 else None}

async def measure(client, url, **params):
    meter.update(queries=0, steps=0)
    body = (await client.get(url, params=params)).json()
    return body, dict(meter)

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    # the cursor v2 hands out at the end of page 299 (the last row before page 300)
    with Session(engine) as session:
        last = session.scalars(select(Order).order_by(Order.order_ts.desc(), Order.order_id.desc()).offset(299 * 20 - 1).limit(1)).one()
        cursor = encode(last)

    old, old_cost = await measure(client, "/v1/orders", page=300)
    Index("ix_orders_ts_id", Order.order_ts, Order.order_id).create(engine)     # v2's index
    new, new_cost = await measure(client, "/v2/orders", cursor=cursor)
    print("v1 page 300:", old_cost)
    print("v2 page 300:", new_cost)
    print("same orders:", old["orders"] == new["orders"])
    print((await client.get("/v2/orders", params={"cursor": "not-a-cursor"})).status_code)
```

The new version sends 2 queries instead of 21 and does a small fraction of the database work, and the gap widens with every page. On PostgreSQL across a network, the 19 saved round trips alone are worth tens of milliseconds per request. The cursor is opaque to clients and validated on the way in: a garbage cursor is a 400, not a 500. (The endpoints are `async def` with a synchronous session because the browser has no threads; on a server, make them plain `def` or use `AsyncSession`, as [Databases with SQL and SQLAlchemy](/learn/backend/databases-sql-sqlalchemy) explains.)

## Common mistakes

- **Optimising by guesswork.** Get the plan, count the queries, then change one thing and measure again.
- **Indexing every column** "just in case": slower writes, more memory, and indexes nobody uses.
- **Composite indexes in the wrong order**, or a function on the indexed column in the `WHERE` clause.
- **Testing plans on ten rows.** The planner scans small tables, correctly.
- **Lazy loading in loops**, and `joinedload` on large collections without `.unique()`.
- **Pools sized per process without multiplying** by the number of processes.
- **Deep `OFFSET` pagination** on big tables, or a cursor on a non-unique sort key.
- **Applying autogenerated migrations unread**, and renaming or dropping columns in the same deploy as the code change.
- **One huge backfill `UPDATE`** instead of small, resumable batches.

## How it's done at work

Teams find slow queries with PostgreSQL's `pg_stat_statements` extension (total and mean time per normalised query), `auto_explain` or the `log_min_duration_statement` setting, and an APM tool that shows the queries inside each request. A query counter in the test suite (the event listener above, asserting a maximum per endpoint) stops N+1s from returning. Index changes go through migrations with `CONCURRENTLY`, and big tables get partial indexes (`WHERE status = 'pending'`) when only a small slice is queried. Migrations run in CI against a real PostgreSQL, upgrade and downgrade, and the deploy pipeline applies them before the new code starts. Reviewers check each migration for locks on big tables, `NOT NULL` without defaults, renames and drops that running code still needs, data loss in `downgrade`, and backfills that aren't batched.

## Practice

:::exercise index-plan Indexes for two queries
The support tool runs two queries against the shop's `orders` table:

```sql
-- A: a customer's completed orders, newest first
SELECT order_id, order_ts FROM orders WHERE customer_id = ? AND status = 'completed' ORDER BY order_ts DESC LIMIT 10
-- B: how many orders were placed in a time range
SELECT COUNT(*) FROM orders WHERE order_ts >= ? AND order_ts < ?
```

Set `INDEXES` to a list of at most **two** `CREATE INDEX` statements so that both plans `SEARCH` through an index and neither needs a temporary B-tree for sorting. The tests load `orders.csv` into SQLite, run your statements, and read the plans.

@@starter
import sqlite3
import pandas as pd

INDEXES = [
    "CREATE INDEX ix_orders_status ON orders (status)",
]

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
for statement in INDEXES:
    con.execute(statement)
for q in ["SELECT order_id, order_ts FROM orders WHERE customer_id = 10001 AND status = 'completed' ORDER BY order_ts DESC LIMIT 10",
          "SELECT COUNT(*) FROM orders WHERE order_ts >= '2024-01-01' AND order_ts < '2024-02-01'"]:
    print([row[3] for row in con.execute("EXPLAIN QUERY PLAN " + q)])

@@solution
import sqlite3
import pandas as pd

INDEXES = [
    "CREATE INDEX ix_orders_customer_status_ts ON orders (customer_id, status, order_ts)",
    "CREATE INDEX ix_orders_ts ON orders (order_ts)",
]

con = sqlite3.connect(":memory:")
pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
for statement in INDEXES:
    con.execute(statement)
for q in ["SELECT order_id, order_ts FROM orders WHERE customer_id = 10001 AND status = 'completed' ORDER BY order_ts DESC LIMIT 10",
          "SELECT COUNT(*) FROM orders WHERE order_ts >= '2024-01-01' AND order_ts < '2024-02-01'"]:
    print([row[3] for row in con.execute("EXPLAIN QUERY PLAN " + q)])

@@tests
import sqlite3
import pandas as pd

QUERY_A = "SELECT order_id, order_ts FROM orders WHERE customer_id = ? AND status = 'completed' ORDER BY order_ts DESC LIMIT 10"
QUERY_B = "SELECT COUNT(*) FROM orders WHERE order_ts >= ? AND order_ts < ?"

def _con():
    con = sqlite3.connect(":memory:")
    pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", con, index=False)
    for statement in INDEXES:
        con.execute(statement)
    return con

def _plan(con, sql, params):
    return [row[3] for row in con.execute("EXPLAIN QUERY PLAN " + sql, params)]

def test_at_most_two_indexes():
    """Two indexes at most, each a CREATE INDEX statement"""
    assert 1 <= len(INDEXES) <= 2, f"{len(INDEXES)} statements: use at most two indexes"
    assert all(s.strip().upper().startswith("CREATE INDEX") for s in INDEXES)

def test_query_a_uses_an_index_and_no_sort():
    """Query A searches an index on customer_id and needs no temporary B-tree"""
    plan = _plan(_con(), QUERY_A, (10001,))
    assert any(p.startswith("SEARCH") and "customer_id=?" in p for p in plan), f"plan: {plan}"
    assert not any("TEMP B-TREE" in p for p in plan), f"still sorting: {plan}. Put order_ts last in the index"

def test_query_b_uses_an_index():
    """Query B searches an index on order_ts"""
    plan = _plan(_con(), QUERY_B, ("2024-01-01", "2024-02-01"))
    assert any(p.startswith("SEARCH") and "order_ts>?" in p for p in plan), f"plan: {plan}. An index must start with order_ts"

def test_results_unchanged():
    """Indexes don't change answers"""
    con = _con()
    plain = sqlite3.connect(":memory:")
    pd.read_csv("data/orders.csv").drop_duplicates().to_sql("orders", plain, index=False)
    for params in [(10001,), (10010,)]:
        assert con.execute(QUERY_A, params).fetchall() == plain.execute(QUERY_A, params).fetchall()

@@hint
For A, the equality columns go first and the sort column last: `(customer_id, status, order_ts)` (or `(customer_id, order_ts)`, which still avoids the sort). Query B constrains only `order_ts`, so it needs an index that **starts** with `order_ts`.
:::

:::exercise count-queries Get rid of an N+1
A delivery company's dispatch screen lists a depot's routes with their stops. Write `route_summaries(session, depot)` returning a list of `(route_id, number_of_stops, total_parcels)` for that depot's routes, ordered by `route_id`. The models are in the starter. The tests count the SQL statements your function sends: **at most 2**, however many routes there are. The starter's loop sends one query per route.

@@starter
from sqlalchemy import ForeignKey, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, selectinload

class Base(DeclarativeBase):
    pass

class Route(Base):
    __tablename__ = "routes"
    id: Mapped[int] = mapped_column(primary_key=True)
    depot: Mapped[str]
    stops: Mapped[list["Stop"]] = relationship()

class Stop(Base):
    __tablename__ = "stops"
    id: Mapped[int] = mapped_column(primary_key=True)
    route_id: Mapped[int] = mapped_column(ForeignKey("routes.id"))
    parcels: Mapped[int]

def route_summaries(session, depot):
    routes = session.scalars(select(Route).where(Route.depot == depot).order_by(Route.id)).all()
    return [(r.id, len(r.stops), sum(s.parcels for s in r.stops)) for r in routes]

@@solution
from sqlalchemy import ForeignKey, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, selectinload

class Base(DeclarativeBase):
    pass

class Route(Base):
    __tablename__ = "routes"
    id: Mapped[int] = mapped_column(primary_key=True)
    depot: Mapped[str]
    stops: Mapped[list["Stop"]] = relationship()

class Stop(Base):
    __tablename__ = "stops"
    id: Mapped[int] = mapped_column(primary_key=True)
    route_id: Mapped[int] = mapped_column(ForeignKey("routes.id"))
    parcels: Mapped[int]

def route_summaries(session, depot):
    stmt = select(Route).where(Route.depot == depot).order_by(Route.id).options(selectinload(Route.stops))
    routes = session.scalars(stmt).all()
    return [(r.id, len(r.stops), sum(s.parcels for s in r.stops)) for r in routes]

@@tests
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

def _setup(n_routes):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        for r in range(1, n_routes + 1):
            depot = "Leeds" if r % 3 else "York"
            s.add(Route(id=r, depot=depot, stops=[Stop(parcels=(r * k) % 7 + 1) for k in range(r % 5)]))
        s.commit()
    seen = []
    event.listen(engine, "before_cursor_execute", lambda *a: seen.append(a[2]))
    return engine, seen

def _expected(n_routes, depot):
    out = []
    for r in range(1, n_routes + 1):
        if ("Leeds" if r % 3 else "York") == depot:
            parcels = [(r * k) % 7 + 1 for k in range(r % 5)]
            out.append((r, len(parcels), sum(parcels)))
    return out

def test_correct_summaries():
    """Right routes, stop counts and parcel totals, in route order (routes with no stops included)"""
    engine, _ = _setup(12)
    with Session(engine) as s:
        assert list(route_summaries(s, "Leeds")) == _expected(12, "Leeds")
        assert list(route_summaries(s, "York")) == _expected(12, "York")
        assert list(route_summaries(s, "Hull")) == []

def test_query_count_does_not_grow():
    """At most 2 SQL statements, for 12 routes and for 60"""
    for n in (12, 60):
        engine, seen = _setup(n)
        with Session(engine) as s:
            route_summaries(s, "Leeds")
        assert len(seen) <= 2, f"{len(seen)} statements for {n} routes: load the stops for all routes at once"

@@hint
Add `.options(selectinload(Route.stops))` to the `select`. SQLAlchemy then loads every route's stops in one extra query.
:::

:::exercise keyset-cursor Keyset pagination
An events feed shows a support ticket's history, newest first. Write `page_events(conn, cursor=None, limit=20)` over a table `events(id INTEGER PRIMARY KEY, created_at TEXT, kind TEXT)`, returning `(rows, next_cursor)`:

- `rows` is a list of `(id, created_at, kind)` tuples ordered by `created_at` descending, then `id` descending (timestamps can repeat);
- `next_cursor` is a string the caller passes back to get the next page, or `None` when there are no more rows;
- a cursor that isn't one of yours raises `ValueError`.

Use a keyset condition, not `OFFSET`. The tests insert a new event between pages, which makes an offset version show a row twice.

@@starter
def page_events(conn, cursor=None, limit=20):
    offset = int(cursor) if cursor else 0
    rows = conn.execute(
        "SELECT id, created_at, kind FROM events ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    ).fetchall()
    return rows, (str(offset + limit) if len(rows) == limit else None)

@@solution
import json

def page_events(conn, cursor=None, limit=20):
    if cursor is None:
        rows = conn.execute(
            "SELECT id, created_at, kind FROM events ORDER BY created_at DESC, id DESC LIMIT ?", (limit + 1,)
        ).fetchall()
    else:
        try:
            created_at, last_id = json.loads(cursor)
            if not isinstance(created_at, str) or not isinstance(last_id, int):
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError("invalid cursor") from None
        rows = conn.execute(
            """SELECT id, created_at, kind FROM events
               WHERE (created_at, id) < (?, ?)
               ORDER BY created_at DESC, id DESC LIMIT ?""",
            (created_at, last_id, limit + 1),
        ).fetchall()
    page = rows[:limit]
    more = len(rows) > limit
    return page, (json.dumps([page[-1][1], page[-1][0]]) if more else None)

@@tests
import sqlite3

def _db(n=47):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, created_at TEXT, kind TEXT)")
    # several events share a timestamp
    conn.executemany("INSERT INTO events (id, created_at, kind) VALUES (?, ?, ?)",
                     [(i, f"2026-05-01T10:{i // 3:02d}:00Z", f"kind-{i % 4}") for i in range(1, n + 1)])
    return conn

def _expected(conn):
    return conn.execute("SELECT id, created_at, kind FROM events ORDER BY created_at DESC, id DESC").fetchall()

def _walk(conn, limit, between=None):
    seen, cursor, pages = [], None, 0
    while True:
        rows, cursor = page_events(conn, cursor, limit)
        seen.extend(rows)
        pages += 1
        if between and pages == 1:
            between(conn)
        if cursor is None:
            return seen, pages
        assert isinstance(cursor, str), "next_cursor should be a string"
        assert pages < 100, "pagination never ended"

def test_walks_every_row_once_in_order():
    """Walking every page returns each event exactly once, newest first, ties broken by id"""
    conn = _db()
    expected = _expected(conn)
    for limit in (5, 20, 47, 100):
        seen, _ = _walk(conn, limit)
        assert [tuple(r) for r in seen] == expected, f"limit {limit}: wrong rows or order"

def test_last_page_has_no_cursor():
    """Exactly 40 events with pages of 20: two pages, the second ends the walk"""
    conn = _db(40)
    rows, cursor = page_events(conn, None, 20)
    rows2, cursor2 = page_events(conn, cursor, 20)
    assert len(rows) == 20 and len(rows2) == 20 and cursor2 is None

def test_new_event_between_pages():
    """A new event arriving after page 1 doesn't make an old event appear twice"""
    conn = _db()
    original = _expected(conn)
    add = lambda c: c.execute("INSERT INTO events (id, created_at, kind) VALUES (1000, '2026-05-01T23:59:00Z', 'new')")
    seen, _ = _walk(conn, 10, between=add)
    ids = [r[0] for r in seen]
    assert len(ids) == len(set(ids)), "an event appeared twice: pages shifted when the new event arrived"
    assert [tuple(r) for r in seen] == original

def test_bad_cursor():
    """A made-up cursor raises ValueError"""
    conn = _db()
    for bad in ["not-a-cursor", "[1, 2, 3]", "{}"]:
        try:
            page_events(conn, bad, 10)
        except ValueError:
            continue
        raise AssertionError(f"cursor {bad!r} should raise ValueError")

@@hint
Encode the last row's `(created_at, id)` as the cursor (for example with `json.dumps`), and fetch the next page with `WHERE (created_at, id) < (?, ?) ORDER BY created_at DESC, id DESC`.

@@hint
To know whether another page exists without an extra query, ask for `limit + 1` rows, return the first `limit`, and only give a cursor if the extra row came back.
:::

:::exercise expand-contract Plan a zero-downtime rename
A clinic booking service renames `patients.fullname` to `full_name`. Its API runs on several servers, deploys roll out one server at a time, and the team must be able to roll back any deploy. Set `PLAN` to the letters of the steps to take, in order. Leave out any step that would break running code.

- `"A"`: deploy code that writes both `fullname` and `full_name`, and reads `fullname`
- `"B"`: migration: add a nullable `full_name` column
- `"C"`: backfill `full_name` from `fullname`, in batches
- `"D"`: deploy code that reads `full_name` (still writing both)
- `"E"`: deploy code that stops writing `fullname`
- `"F"`: migration: drop `fullname`
- `"G"`: migration: `ALTER TABLE patients RENAME COLUMN fullname TO full_name`
- `"H"`: migration: make `full_name` `NOT NULL`

@@starter
PLAN = ["G"]

@@solution
PLAN = ["B", "A", "C", "H", "D", "E", "F"]

@@tests
def _pos():
    return {step: i for i, step in enumerate(PLAN)}

def test_no_big_bang_rename():
    """The one-step rename breaks whichever code version expects the other name"""
    assert "G" not in PLAN, "G renames the column under the running code: every server still using fullname fails"

def test_every_safe_step_once():
    """All of A-F and H, each once"""
    assert sorted(PLAN) == sorted("ABCDEFH"), f"PLAN should contain A, B, C, D, E, F and H once each; got {PLAN}"

def test_order():
    """Each step only after what it depends on"""
    p = _pos()
    rules = [
        ("B", "A", "code can't write full_name before the column exists"),
        ("A", "C", "backfill after every server writes both columns, or rows created during the backfill are missed"),
        ("C", "H", "NOT NULL fails while old rows are still empty"),
        ("A", "H", "NOT NULL would reject inserts from code that doesn't write full_name yet"),
        ("C", "D", "reading full_name before the backfill shows blanks for old patients"),
        ("D", "E", "stop writing fullname only once nothing reads it"),
        ("E", "F", "drop fullname only once no running code writes it"),
    ]
    for first, then, why in rules:
        assert p[first] < p[then], f"{first} must come before {then}: {why}"

@@hint
Expand first (add the column), then make the code tolerate both, then move the data, then switch reads, then stop the old writes, and contract last.
:::

:::quiz perf-quiz Check your judgement
? An endpoint got slow. Its plan shows `Seq Scan on orders`, `Filter: (customer_id = 4242)`, `Rows Removed by Filter: 999984`. What's the first thing to try?
- [x] An index whose first column is `customer_id` (plus the sort column, if the query sorts)
- [ ] A bigger database server
- [ ] Caching the response for an hour
- [ ] `VACUUM FULL orders`
> Almost every row is read and thrown away. An index on the filtered column turns that into a lookup.

? A table has an index on `(order_ts, customer_id)`. Which query benefits least?
- [ ] `WHERE order_ts >= ? AND order_ts < ?`
- [ ] `WHERE order_ts = ? AND customer_id = ?`
- [x] `WHERE customer_id = ?`
> The index is sorted by time first, so one customer's rows are scattered all through it. Equality columns go first.

? A page sends 101 queries, each taking under a millisecond on your laptop. Why is it slow in production?
- [ ] Production queries are compiled differently
- [x] Each query is a network round trip to the database, so the waits add up; load the related rows in one or two queries
- [ ] The pool is too large
> N+1 queries cost little locally and a lot across a network. `selectinload` or `joinedload` fixes it.

? Twelve containers each run 4 workers with SQLAlchemy's default pool (5 + 10 overflow) against a PostgreSQL with `max_connections = 100`. What can happen under load?
- [x] Up to 720 connections are attempted, so connections are refused long before the app's CPU is busy
- [ ] Nothing: SQLAlchemy shares one pool across containers
- [ ] Requests get faster as more connections open
> Every process has its own pool. Size pools against the total, or put a pooler such as PgBouncer in front.

? Autogenerate produced `op.add_column('orders', sa.Column('sales_channel', ...))` and `op.drop_column('orders', 'channel')` for a rename. What do you do?
- [ ] Commit it: autogenerate knows the schema
- [ ] Replace it with one `RENAME COLUMN` in the same deploy as the code change
- [x] Rewrite it as an expand step (add the new column), with the backfill, read switch and drop in later steps
> As generated it deletes every value of `channel`. A one-step rename breaks the code that's still running during the deploy.

? Why does keyset pagination need a unique sort order, such as `(created_at, id)`?
- [ ] Indexes can't contain duplicate values
- [x] With ties, rows sharing the last timestamp can be skipped or repeated between pages
- [ ] Row-value comparisons only work on integers
> The cursor must point at exactly one position in the order.
:::

## What's next

The data is now correct and fast to reach. [Authentication and security](/learn/backend/authentication-and-security) makes sure only the right people reach it. After that, [Caching and rate limiting](/learn/backend/caching-and-rate-limiting) avoids sending queries at all, by keeping answers you've already computed.
