---
title: Schema design and transactions
summary: Design tables that refuse bad data, store money and time safely, and keep data correct when requests run at the same time. Keys and constraints, many-to-many tables, ACID transactions, isolation levels and their anomalies, row locks, optimistic locking, deadlocks, retries and idempotent inserts, ending with a payments ledger.
minutes: 80
kind: lesson
---

A small-business payments app lets shops hold a balance and pay suppliers from it. Two bug reports arrive in the same week. A shop with £100 in its wallet paid two £80 invoices a second apart, and both went through. Another shop was charged twice for one payment: the phone app timed out waiting for an answer and sent the request again.

Neither bug shows up in tests that send one request at a time, and neither is fixed by more careful Python. Both are fixed in the database: by how the tables are designed, and by **transactions**, which control what happens when several requests touch the same rows at once. This lesson covers both, in SQLite, which runs here, and PostgreSQL, which you'll meet at work.

You need the SQL from [SQL for analysis](/learn/data-analysis/sql-for-analysis) and [Databases with SQL and SQLAlchemy](/learn/backend/databases-sql-sqlalchemy), and the idea of tasks taking turns from [Asyncio](/learn/professional-python/asyncio).

## One fact in one place

Here's how the payments data might look if someone designed it like a spreadsheet:

| payment_id | shop_name | shop_email | supplier | amount |
| --- | --- | --- | --- | --- |
| 1 | Corner Bakery | hello@cornerbakery.example | Mill Flour Ltd | 120.50 |
| 2 | Corner Bakery | hello@cornerbakery.example | Dairy Direct | 64.00 |
| 3 | Corner Bakery | orders@cornerbakery.example | Mill Flour Ltd | 98.10 |

The shop's email is stored on every payment, so changing it means changing many rows, and row 3 shows what happens when one is missed: the database now holds two answers to "what is this shop's email?". **Normalisation** is the cure: store each fact once, in a table whose key it depends on, and refer to it by that key everywhere else. Shops go in a `shops` table, suppliers in `suppliers`, and a payment holds a `shop_id` and a `supplier_id`. In textbook terms that's third normal form; in practice the rule is "every column describes the key of its own table, and nothing else".

Denormalising on purpose (keeping a copy of a value somewhere else, for speed) is sometimes right, as the ledger later in this lesson does with balances. When you do it, something must keep the copies in step, in the same transaction.

## Keys and constraints

Constraints are rules the database enforces on every write, from every piece of code, forever. Your Python validation only covers the paths you remembered to validate.

- A **primary key** identifies a row. Most teams use a meaningless **surrogate key** (an auto-increment integer or a UUID), because real-world identifiers change: shops rebrand, people change email.
- A **`UNIQUE`** constraint on the real-world identifier (email, VAT number, idempotency key) stops duplicates.
- A **foreign key** (`REFERENCES`) says a value must exist in another table.
- **`NOT NULL`** and **`CHECK`** constraints rule out missing and impossible values.

```python
import sqlite3

conn = sqlite3.connect(":memory:")
conn.execute("PRAGMA foreign_keys = ON")       # SQLite ignores foreign keys without this, on every connection
conn.executescript("""
CREATE TABLE shops (
    id     INTEGER PRIMARY KEY,
    name   TEXT NOT NULL,
    email  TEXT NOT NULL UNIQUE
);
CREATE TABLE payments (
    id            INTEGER PRIMARY KEY,
    shop_id       INTEGER NOT NULL REFERENCES shops(id),
    amount_pence  INTEGER NOT NULL CHECK (amount_pence > 0),
    currency      TEXT NOT NULL CHECK (currency IN ('GBP', 'EUR')),
    created_at    TEXT NOT NULL
);
""")
conn.execute("INSERT INTO shops (name, email) VALUES ('Corner Bakery', 'hello@cornerbakery.example')")

attempts = {
    "duplicate email": ("INSERT INTO shops (name, email) VALUES ('Copycat', 'hello@cornerbakery.example')", ()),
    "unknown shop":    ("INSERT INTO payments (shop_id, amount_pence, currency, created_at) VALUES (99, 500, 'GBP', '2026-03-02T09:00:00Z')", ()),
    "negative amount": ("INSERT INTO payments (shop_id, amount_pence, currency, created_at) VALUES (1, -500, 'GBP', '2026-03-02T09:00:00Z')", ()),
    "missing time":    ("INSERT INTO payments (shop_id, amount_pence, currency) VALUES (1, 500, 'GBP')", ()),
}
for label, (sql, params) in attempts.items():
    try:
        conn.execute(sql, params)
        print(f"{label:16} accepted (!)")
    except sqlite3.IntegrityError as e:
        print(f"{label:16} rejected: {e}")
```

Every bad row is refused with an `IntegrityError` that names the rule. In an API you catch that error, roll back, and return a 4xx status, as [Databases with SQL and SQLAlchemy](/learn/backend/databases-sql-sqlalchemy) does for duplicate names.

:::warning SQLite and foreign keys
SQLite checks foreign keys only after `PRAGMA foreign_keys = ON`, and the setting lasts for one connection. With SQLAlchemy, turn it on for every connection with an event listener (shown in the previous lesson). PostgreSQL always enforces them.
:::

## Money and time

**Money** must add up exactly, and binary floats can't represent most decimal fractions:

```python
from decimal import Decimal

print(0.1 + 0.2 == 0.3, 0.1 + 0.2)

balance_float, balance_pence, balance_decimal = 0.0, 0, Decimal("0.00")
for _ in range(1000):                       # a thousand 10p fees, added to a running balance one at a time
    balance_float += 0.10
    balance_pence += 10
    balance_decimal += Decimal("0.10")
print(balance_float, balance_pence, balance_decimal)
print(balance_float == 100)
```

The float balance is already wrong after a thousand small payments, and comparing it with 100 fails. (Python's built-in `sum()` compensates for rounding since Python 3.12, which can hide the problem in a quick test; a balance stored in a database and updated one payment at a time gets no such help.)

Store amounts as **integers in the smallest unit** (pence, cents), as the rest of this course does, or as PostgreSQL's exact `NUMERIC(12, 2)`. Never use `REAL`, `FLOAT` or `DOUBLE PRECISION`. PostgreSQL also has a `money` type, but its formatting depends on a server locale setting, so most teams avoid it. Store the **currency** next to the amount: 500 means nothing until you know whether it's pence or cents. Some currencies have no minor unit (the Japanese yen) and some have three decimal places (the Kuwaiti dinar), so "divide by 100" isn't universal.

**Time** should be stored as an instant in UTC and converted to local time only for display. In PostgreSQL that's `timestamptz` (`timestamp with time zone`), which stores an instant and converts to and from the session's time zone; plain `timestamp` stores a wall-clock reading with no zone, which goes wrong twice a year when the clocks change. SQLite has no date type at all: store ISO 8601 text with the offset (`2026-03-29T00:30:00+00:00`), which also sorts correctly as text, or a Unix timestamp integer. A calendar *date* (an invoice's due date, a birthday) is a different thing from an instant; store it as a date.

## Many-to-many

A shop can have several staff logins, and one accountant can look after several shops. That's a **many-to-many** relationship, and it needs its own table, often called a junction or link table, holding one row per pair. Its primary key is the pair itself, so the same pair can't be added twice, and it's the natural place for facts about the relationship, such as the person's role in that shop:

```python
import sqlite3

conn = sqlite3.connect(":memory:")
conn.execute("PRAGMA foreign_keys = ON")
conn.executescript("""
CREATE TABLE shops (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE);
CREATE TABLE shop_members (
    shop_id  INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role     TEXT NOT NULL CHECK (role IN ('owner', 'staff', 'accountant')),
    PRIMARY KEY (shop_id, user_id)
);
INSERT INTO shops VALUES (1, 'Corner Bakery'), (2, 'Fern & Field Florist');
INSERT INTO users VALUES (10, 'priya@example.com'), (11, 'tom@example.com'), (12, 'books@ledgerly.example');
INSERT INTO shop_members VALUES (1, 10, 'owner'), (1, 12, 'accountant'), (2, 11, 'owner'), (2, 12, 'accountant');
""")

print(conn.execute("""
    SELECT u.email, GROUP_CONCAT(s.name || ' (' || m.role || ')', '; ')
    FROM users u JOIN shop_members m ON m.user_id = u.id JOIN shops s ON s.id = m.shop_id
    GROUP BY u.email ORDER BY u.email
""").fetchall())
try:
    conn.execute("INSERT INTO shop_members VALUES (1, 10, 'staff')")
except sqlite3.IntegrityError as e:
    print("rejected:", e)
conn.execute("DELETE FROM shops WHERE id = 2")
print(conn.execute("SELECT * FROM shop_members ORDER BY shop_id, user_id").fetchall())
```

`ON DELETE CASCADE` removed the florist's memberships with the shop. Choose the delete rule for each foreign key deliberately: `CASCADE` for rows that mean nothing without their parent, the default (refuse the delete) for anything with history, such as payments. Financial records are rarely deleted at all; they're marked closed.

## Transactions: all or nothing

A **transaction** groups statements so they succeed or fail together. The guarantees are known as **ACID**:

- **Atomic**: either every statement takes effect or none does.
- **Consistent**: constraints hold when the transaction commits.
- **Isolated**: concurrent transactions don't see each other's half-finished work (how strictly depends on the isolation level, below).
- **Durable**: once committed, the change survives a crash.

A transfer between two wallets is the classic case. The code below credits first and debits second, so if the debit fails, a non-atomic version would have created money:

```python
import sqlite3

conn = sqlite3.connect(":memory:")
conn.executescript("""
CREATE TABLE wallets (
    id INTEGER PRIMARY KEY,
    owner TEXT NOT NULL,
    balance_pence INTEGER NOT NULL CHECK (balance_pence >= 0)
);
INSERT INTO wallets VALUES (1, 'Corner Bakery', 10000), (2, 'Mill Flour Ltd', 0);
""")

def transfer(conn, src, dst, amount_pence):
    with conn:        # starts a transaction; commits at the end, or rolls back if anything raises
        conn.execute("UPDATE wallets SET balance_pence = balance_pence + ? WHERE id = ?", (amount_pence, dst))
        conn.execute("UPDATE wallets SET balance_pence = balance_pence - ? WHERE id = ?", (amount_pence, src))

transfer(conn, 1, 2, 6000)
try:
    transfer(conn, 1, 2, 6000)                 # only £40 left: the CHECK constraint fails on the debit
except sqlite3.IntegrityError as e:
    print("refused:", e)
print(conn.execute("SELECT owner, balance_pence FROM wallets").fetchall())
```

The second transfer's credit was rolled back with its failed debit, so the balances still add up to £100. The `with conn:` block is how Python's `sqlite3` does it; SQLAlchemy's equivalent is `with session.begin():`, and FastAPI code usually commits once at the end of a request.

## Concurrency: the lost update

Now the first bug. A payout handler reads the balance, checks it, calls a fraud-check service (awaiting the network), and writes the new balance. Two payouts for the same shop arrive together. Under asyncio they take turns at every `await`, which is exactly what a real server does, so this cell reproduces the bug faithfully:

```python
import asyncio
import sqlite3

conn = sqlite3.connect(":memory:", isolation_level=None)       # each statement commits on its own
conn.execute("CREATE TABLE wallets (id INTEGER PRIMARY KEY, balance_pence INTEGER NOT NULL)")
conn.execute("INSERT INTO wallets VALUES (1, 10000)")

async def pay_out(amount_pence):
    (balance,) = conn.execute("SELECT balance_pence FROM wallets WHERE id = 1").fetchone()
    if balance < amount_pence:
        return "declined"
    await asyncio.sleep(0.01)                                  # the fraud check, over the network
    conn.execute("UPDATE wallets SET balance_pence = ? WHERE id = 1", (balance - amount_pence,))
    return "paid"

print(await asyncio.gather(pay_out(8000), pay_out(8000)))
print("balance:", conn.execute("SELECT balance_pence FROM wallets").fetchone()[0])
```

Both payouts read £100, both passed the check, both wrote £20. The shop paid out £160 from £100, and the database shows a balance that's off by £80. This is a **lost update**: the second write was computed from a value the first write had already made stale. It needs no threads, only two requests and a gap between reading and writing. There are three standard fixes.

### Fix 1: let the database do the arithmetic

Put the check and the change in one statement. The database runs each statement atomically, so there's no gap to fall into, and `rowcount` tells you whether the condition held:

```python
import asyncio
import sqlite3

conn = sqlite3.connect(":memory:", isolation_level=None)
conn.execute("CREATE TABLE wallets (id INTEGER PRIMARY KEY, balance_pence INTEGER NOT NULL)")
conn.execute("INSERT INTO wallets VALUES (1, 10000)")

async def pay_out(amount_pence):
    await asyncio.sleep(0.01)                                  # the fraud check
    cur = conn.execute(
        "UPDATE wallets SET balance_pence = balance_pence - ? WHERE id = 1 AND balance_pence >= ?",
        (amount_pence, amount_pence),
    )
    return "paid" if cur.rowcount == 1 else "declined"

print(await asyncio.gather(pay_out(8000), pay_out(8000)))
print("balance:", conn.execute("SELECT balance_pence FROM wallets").fetchone()[0])
```

This is the simplest and fastest fix, and the one to reach for whenever the rule fits in a `WHERE` clause. A `CHECK (balance_pence >= 0)` constraint is a good second line of defence.

### Fix 2: optimistic locking with a version column

Sometimes the decision can't be written as SQL: an admin edits a shop's payout settings in a form, and saves a minute later. If two admins edit at once, the second save silently overwrites the first. Give the row a `version` number, read it with the data, and make the write conditional on it being unchanged:

```python
import sqlite3

conn = sqlite3.connect(":memory:", isolation_level=None)
conn.execute("""CREATE TABLE payout_settings (
    shop_id INTEGER PRIMARY KEY, daily_limit_pence INTEGER NOT NULL, bank_account TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1)""")
conn.execute("INSERT INTO payout_settings VALUES (1, 50000, 'GB33BUKB20201555555555', 1)")

def load(shop_id):
    return conn.execute("SELECT daily_limit_pence, bank_account, version FROM payout_settings WHERE shop_id = ?",
                        (shop_id,)).fetchone()

def save(shop_id, limit, account, expected_version):
    cur = conn.execute(
        """UPDATE payout_settings SET daily_limit_pence = ?, bank_account = ?, version = version + 1
           WHERE shop_id = ? AND version = ?""",
        (limit, account, shop_id, expected_version),
    )
    return "saved" if cur.rowcount == 1 else "conflict: someone else changed it, reload and try again"

alice = load(1)                # both admins open the form
bob = load(1)
print("alice:", save(1, 80000, alice[1], alice[2]))            # Alice raises the limit
print("bob:  ", save(1, bob[0], "GB94BARC10201530093459", bob[2]))   # Bob's form still shows the old limit
print(load(1))
```

Without the version check, Bob's save would have put the limit back to £500 without anyone noticing. With it, Bob gets a conflict (an API returns **409 Conflict**, or **412 Precondition Failed** when the version travels in an `If-Match` header) and reloads. It's called *optimistic* because nothing is locked while people think; conflicts are detected at the end. It suits data that's read often and rarely edited at the same moment. SQLAlchemy can do it for you with `__mapper_args__ = {"version_id_col": version}` on a model.

### Fix 3: lock the row first

**Pessimistic locking** takes a lock when reading, so anyone else who wants that row waits. In PostgreSQL that's `SELECT ... FOR UPDATE`, held until the transaction ends. SQLite has no row locks (it allows one writer at a time for the whole database), so this block is PostgreSQL and doesn't run here. It's the payout again, written as two sessions side by side; the output is from running it against PostgreSQL 18:

```python static
# session A                                             # session B
BEGIN;
SELECT balance_pence FROM wallets WHERE id = 1 FOR UPDATE;   -- 10000, row now locked
                                                        BEGIN;
                                                        SELECT balance_pence FROM wallets
                                                        WHERE id = 1 FOR UPDATE;       -- waits...
UPDATE wallets SET balance_pence = 2000 WHERE id = 1;
COMMIT;                                                 -- ...and now returns 2000, the committed value
                                                        -- 2000 < 8000: declined
                                                        ROLLBACK;
```

B didn't just wait; once A committed, B's locked read returned A's new balance, so B declined. Locks suit short, hot sections like this, where a conflict is likely and retrying would be wasteful. Hold them for as little time as possible: never across a network call to someone else's service, and never while waiting for a user. Add `NOWAIT` to fail at once instead of waiting (`could not obtain lock on row in relation "wallets"`), or `SET LOCAL lock_timeout = '2s'` to give up after a while. In SQLAlchemy, add `.with_for_update()` to a `select()`.

## Isolation levels and their anomalies

The **isolation level** of a transaction says which effects of other, concurrent transactions it can see. The SQL standard defines four levels by the anomalies they allow. Here's what PostgreSQL does, from its documentation:

| Level | Dirty read | Non-repeatable read | Phantom read | Serialization anomaly |
| --- | --- | --- | --- | --- |
| Read uncommitted | not in PostgreSQL | possible | possible | possible |
| **Read committed** (the default) | no | possible | possible | possible |
| Repeatable read | no | no | not in PostgreSQL | possible |
| Serializable | no | no | no | no |

- A **dirty read** sees another transaction's uncommitted change. PostgreSQL never allows it.
- A **non-repeatable read**: reading the same row twice in one transaction gives different values, because someone committed in between.
- A **phantom read**: rerunning a query with a `WHERE` clause returns different rows.
- A **serialization anomaly**: the result couldn't have happened if the transactions had run one after the other.

At **read committed**, each statement sees what was committed when *it* started. That's why the read-then-write payout loses updates, and why the single-statement `UPDATE ... SET balance = balance - ?` doesn't: when two such updates hit one row, the second waits for the first to commit, then re-checks its `WHERE` clause against the new row.

At **repeatable read**, the whole transaction sees one snapshot taken at its first statement. PostgreSQL won't let you overwrite a row that changed after your snapshot. Running the lost-update interleaving at this level, the second writer gets:

```text static
ERROR:  could not serialize access due to concurrent update        (SQLSTATE 40001)
```

The data stays correct, but the application has to **retry the whole transaction**: start again, re-read, re-decide.

Repeatable read still allows **write skew**, a serialization anomaly where two transactions read the same data and then write *different* rows. A joint account has a current and a savings wallet, £100 each, and the rule is that their total mustn't go negative. Two £150 withdrawals start together, one from each wallet; each reads the total (£200), approves, and updates its own row. Neither overwrites the other, so both commit, leaving the total at -£100. At **serializable**, PostgreSQL tracks what each transaction read, and the second commit fails:

```text static
ERROR:  could not serialize access due to read/write dependencies among transactions   (SQLSTATE 40001)
```

Both outcomes above are from running the scenarios against PostgreSQL 18. Other databases differ: MySQL's InnoDB defaults to repeatable read but implements it differently, and SQLite is always serializable because it lets only one transaction write at a time (`BEGIN IMMEDIATE` takes the write lock up front; a second writer waits up to the connection's `timeout`, then gets `database is locked`).

Which level to use? Most applications stay at read committed and protect the few places that matter with single-statement updates, row locks or version checks. Serializable is the simplest to reason about (if every transaction is correct on its own, they're correct together), at the price of retries under contention.

## Deadlocks, and retrying properly

Two transfers run at once: A pays B and B pays A. The first locks A's row and wants B's; the second locks B's and wants A's. Neither can continue. PostgreSQL notices after `deadlock_timeout` (1 second by default) and kills one of them:

```text static
ERROR:  deadlock detected        (SQLSTATE 40P01)
```

The cure is to take locks **in a consistent order**: lock both wallets in one statement, ordered by id, before changing either. Keep transactions short, and treat serialization failures (`40001`) and deadlocks (`40P01`) as normal events to retry, with a backoff. This is the SQLAlchemy version, which ran here against PostgreSQL with six threads making 300 opposite-direction transfers with no failures and no deadlocks; with the lock order depending on the direction, it deadlocked repeatedly:

```python static
import random
import time

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

RETRYABLE = {"40001", "40P01"}            # serialization_failure, deadlock_detected

def run_transaction(engine, work, attempts=5):
    """Run work(session) in a transaction, retrying the whole thing on a serialization failure or deadlock."""
    for attempt in range(1, attempts + 1):
        try:
            with Session(engine) as session, session.begin():
                return work(session)
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) not in RETRYABLE or attempt == attempts:
                raise
            time.sleep(random.uniform(0, 0.01 * 2 ** attempt))      # back off, with jitter

def transfer(session, src, dst, amount_pence):
    # Lock both rows, always in id order, so two opposite transfers can't deadlock
    rows = session.scalars(
        select(Wallet).where(Wallet.id.in_([src, dst])).order_by(Wallet.id).with_for_update()
    ).all()
    wallets = {w.id: w for w in rows}
    if wallets[src].balance_pence < amount_pence:
        raise InsufficientFunds(src)
    wallets[src].balance_pence -= amount_pence
    wallets[dst].balance_pence += amount_pence

run_transaction(engine, lambda session: transfer(session, 1, 2, 2500))
```

Retry the **whole** transaction, never just the failed statement: everything it read may be out of date. And only retry work that's safe to repeat, which brings us to the second bug.

## Upserts and idempotent inserts

The phone app timed out and sent the payment again. The server can't tell a retry from a new payment unless the client says so. The standard answer is an **idempotency key**: the client generates a unique id for each payment it *intends* to make (a UUID), and sends the same id on every retry. The server stores it under a `UNIQUE` constraint, so a second insert with the same key can't create a second payment. Payment providers such as Stripe accept exactly this, in an `Idempotency-Key` header.

`INSERT ... ON CONFLICT` (an **upsert**) handles the duplicate in the same statement, so there's no check-then-insert race. It works in SQLite and PostgreSQL with the same syntax; `RETURNING` hands back the new row:

```python
import sqlite3

conn = sqlite3.connect(":memory:", isolation_level=None)
conn.execute("""CREATE TABLE payments (
    id INTEGER PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
    shop_id INTEGER NOT NULL, amount_pence INTEGER NOT NULL)""")

def create_payment(key, shop_id, amount_pence):
    row = conn.execute(
        """INSERT INTO payments (idempotency_key, shop_id, amount_pence) VALUES (?, ?, ?)
           ON CONFLICT (idempotency_key) DO NOTHING RETURNING id""",
        (key, shop_id, amount_pence),
    ).fetchone()
    if row:
        return row[0], "created"
    existing = conn.execute("SELECT id, shop_id, amount_pence FROM payments WHERE idempotency_key = ?", (key,)).fetchone()
    if existing[1:] != (shop_id, amount_pence):
        raise ValueError("idempotency key reused for a different payment")
    return existing[0], "replayed"

print(create_payment("7c1e-4a", 1, 12050))
print(create_payment("7c1e-4a", 1, 12050))     # the app's retry
print(create_payment("90bd-11", 1, 6400))
try:
    create_payment("7c1e-4a", 1, 99900)
except ValueError as e:
    print("refused:", e)
print(conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0], "payments stored")

# The other kind of upsert: insert, or update the existing row
conn.execute("CREATE TABLE fx_rates (pair TEXT PRIMARY KEY, rate TEXT NOT NULL, updated_at TEXT NOT NULL)")
for rate, at in [("1.1684", "2026-03-02T09:00Z"), ("1.1702", "2026-03-02T10:00Z")]:
    conn.execute("""INSERT INTO fx_rates VALUES ('GBP/EUR', ?, ?)
                    ON CONFLICT (pair) DO UPDATE SET rate = excluded.rate, updated_at = excluded.updated_at""",
                 (rate, at))
print(conn.execute("SELECT * FROM fx_rates").fetchall())
```

A retry gets the original payment back, and reusing a key for a *different* payment is refused rather than silently ignored. `excluded` refers to the row you tried to insert. (The exchange rate is text here to keep it exact; `NUMERIC` would do in PostgreSQL.)

## Worked case: a payments ledger

Time to fix the payments app properly. The design follows **double-entry bookkeeping**: every movement of money is a `transfer` with two `entries`, a debit and a credit that sum to zero. Wallets keep a running `balance_pence` for fast reads, a deliberate copy of `SUM(entries)` that is only ever changed in the same transaction as the entries. Each transfer has an idempotency key.

```python
import random
import sqlite3

SCHEMA = """
CREATE TABLE wallets (
    id             INTEGER PRIMARY KEY,
    owner          TEXT NOT NULL,
    currency       TEXT NOT NULL CHECK (currency = 'GBP'),
    balance_pence  INTEGER NOT NULL CHECK (balance_pence >= 0)
);
CREATE TABLE transfers (
    id               INTEGER PRIMARY KEY,
    idempotency_key  TEXT NOT NULL UNIQUE,
    from_wallet      INTEGER NOT NULL REFERENCES wallets(id),
    to_wallet        INTEGER NOT NULL REFERENCES wallets(id),
    amount_pence     INTEGER NOT NULL CHECK (amount_pence > 0),
    CHECK (from_wallet <> to_wallet)
);
CREATE TABLE entries (
    transfer_id   INTEGER NOT NULL REFERENCES transfers(id),
    wallet_id     INTEGER NOT NULL REFERENCES wallets(id),
    amount_pence  INTEGER NOT NULL,              -- negative for the debit, positive for the credit
    PRIMARY KEY (transfer_id, wallet_id)
);
"""

class InsufficientFunds(Exception):
    pass

def transfer(conn, key, src, dst, amount_pence):
    """Move money between wallets once per key. Returns the transfer id; all or nothing."""
    with conn:
        row = conn.execute(
            """INSERT INTO transfers (idempotency_key, from_wallet, to_wallet, amount_pence) VALUES (?, ?, ?, ?)
               ON CONFLICT (idempotency_key) DO NOTHING RETURNING id""",
            (key, src, dst, amount_pence),
        ).fetchone()
        if row is None:                                   # a retry: return what happened the first time
            tid, *details = conn.execute(
                "SELECT id, from_wallet, to_wallet, amount_pence FROM transfers WHERE idempotency_key = ?", (key,)
            ).fetchone()
            if details != [src, dst, amount_pence]:
                raise ValueError(f"key {key} was used for a different transfer")
            return tid
        tid = row[0]
        debit = conn.execute(
            "UPDATE wallets SET balance_pence = balance_pence - ? WHERE id = ? AND balance_pence >= ?",
            (amount_pence, src, amount_pence),
        )
        if debit.rowcount != 1:
            raise InsufficientFunds(src)                  # rolls back the transfer row as well
        conn.execute("UPDATE wallets SET balance_pence = balance_pence + ? WHERE id = ?", (amount_pence, dst))
        conn.executemany("INSERT INTO entries VALUES (?, ?, ?)", [(tid, src, -amount_pence), (tid, dst, amount_pence)])
        return tid

conn = sqlite3.connect(":memory:")
conn.execute("PRAGMA foreign_keys = ON")
conn.executescript(SCHEMA)
opening = {1: 50000, 2: 20000, 3: 5000, 4: 0, 5: 120000}
conn.executemany("INSERT INTO wallets VALUES (?, ?, 'GBP', ?)", [(w, f"shop-{w}", b) for w, b in opening.items()])

# 400 payment requests between the five wallets. One in ten is a client retry of an earlier request.
rng = random.Random(42)
sent, outcomes = [], {"done": 0, "declined": 0, "replayed": 0}
for n in range(400):
    if sent and rng.random() < 0.1:
        key, src, dst, amount = rng.choice(sent)          # same key, same details
    else:
        src, dst = rng.sample(sorted(opening), 2)
        key, amount = f"req-{n}", rng.randint(100, 15000)
        sent.append((key, src, dst, amount))
    before = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
    try:
        transfer(conn, key, src, dst, amount)
        after = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
        outcomes["done" if after > before else "replayed"] += 1
    except InsufficientFunds:
        outcomes["declined"] += 1

print(outcomes)
total = conn.execute("SELECT SUM(balance_pence) FROM wallets").fetchone()[0]
print("money in the system:", total, "of", sum(opening.values()))
print("entries sum to zero:", conn.execute("SELECT SUM(amount_pence) FROM entries").fetchone()[0] == 0)
for wallet_id, balance in conn.execute("SELECT id, balance_pence FROM wallets"):
    from_entries = conn.execute("SELECT COALESCE(SUM(amount_pence), 0) FROM entries WHERE wallet_id = ?", (wallet_id,)).fetchone()[0]
    assert balance == opening[wallet_id] + from_entries, wallet_id
print("every balance matches its entries; transfers stored:", conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0])
```

Every retry was recognised (none created a second transfer), every declined payment left no trace, no money was created or destroyed, and each wallet's cached balance agrees with its entries. Those last checks are worth running nightly in production: a **reconciliation** job that compares the cached balances with the ledger, and the ledger with the bank's statements, is how finance teams find bugs before customers do.

On PostgreSQL the same function is safe under concurrency too: the conditional `UPDATE` serialises the two debits of one wallet, the unique key stops a retry that arrives while the original is still running (the second insert waits for the first transaction, then does nothing), and debiting before crediting means two opposite transfers lock their wallets in a different order, so production code would either lock both wallets in id order first, as in the deadlock section, or retry on `40P01`.

## Common mistakes

- **Read, decide in Python, write back.** The gap between the read and the write is where lost updates live, with or without threads. Use a conditional `UPDATE`, a version column or `FOR UPDATE`.
- **Check-then-insert for uniqueness.** Two requests both see "not there yet". Rely on a `UNIQUE` constraint and handle the `IntegrityError` (or `ON CONFLICT`).
- **Money as floats**, or an amount without its currency.
- **`timestamp` without a time zone** for instants, or local time stored without its offset.
- **Forgetting `PRAGMA foreign_keys = ON`** in SQLite and believing the foreign keys protect you.
- **Long transactions**: holding locks across a call to another service or a user's think time. Do the slow work first, then open a short transaction.
- **Retrying a single statement** after a serialization failure, or retrying work that isn't idempotent.
- **Ignoring `rowcount`.** An `UPDATE` that matched no rows isn't an error to the database; it's your job to notice.

## How it's done at work

Production systems use PostgreSQL (or MySQL) behind SQLAlchemy, and the schema lives in migrations, reviewed like code ([Query performance and migrations](/learn/backend/query-performance-and-migrations) covers them). Money is integer minor units or `NUMERIC`, with currency; times are `timestamptz`. Handlers open one transaction per unit of work (`with session.begin():`), and a small helper retries on `40001` and `40P01`. Payment-like endpoints accept an `Idempotency-Key` header, store it with a unique constraint and the response, and replay the stored response for repeats. Teams monitor lock waits and deadlocks (PostgreSQL's `pg_stat_activity` and `log_lock_waits`), and run reconciliation jobs.

In review, people look for: constraints that match the business rules (not only Python validation), foreign keys with a deliberate `ON DELETE`, `rowcount` checked after conditional updates, transactions that are short and contain no network calls, a consistent lock order, idempotency on anything a client might retry, and tests that run two requests concurrently rather than one after the other.

## Practice

:::exercise schema-constraints Constraints that refuse bad data
An invoicing service stores customers, invoices and tags (an invoice can have many tags, and a tag many invoices). Set `SCHEMA` to SQL that creates these tables so that **the database itself** rejects every bad row the tests try:

- `customers(id, email)`: `id` integer primary key; `email` required and unique.
- `invoices(id, customer_id, amount_pence, currency, due_on)`: `customer_id` required and must refer to an existing customer; `amount_pence` a required integer greater than 0; `currency` required and one of `'GBP'`, `'EUR'`, `'USD'`; `due_on` required.
- `invoice_tags(invoice_id, tag)`: `invoice_id` must refer to an existing invoice, and the rows for an invoice are deleted when the invoice is; `tag` required; the same tag can't be on the same invoice twice.

The tests run your `SCHEMA` with `executescript` on a connection that has `PRAGMA foreign_keys = ON`.

@@starter
SCHEMA = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, email TEXT);
CREATE TABLE invoices (id INTEGER PRIMARY KEY, customer_id INTEGER, amount_pence INTEGER, currency TEXT, due_on TEXT);
CREATE TABLE invoice_tags (invoice_id INTEGER, tag TEXT);
"""

@@solution
SCHEMA = """
CREATE TABLE customers (
    id     INTEGER PRIMARY KEY,
    email  TEXT NOT NULL UNIQUE
);
CREATE TABLE invoices (
    id            INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers(id),
    amount_pence  INTEGER NOT NULL CHECK (amount_pence > 0),
    currency      TEXT NOT NULL CHECK (currency IN ('GBP', 'EUR', 'USD')),
    due_on        TEXT NOT NULL
);
CREATE TABLE invoice_tags (
    invoice_id  INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    tag         TEXT NOT NULL,
    PRIMARY KEY (invoice_id, tag)
);
"""

@@tests
import sqlite3

def _db():
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO customers (id, email) VALUES (1, 'ap@harbourcafe.example')")
    conn.execute("INSERT INTO invoices (id, customer_id, amount_pence, currency, due_on) VALUES (1, 1, 4500, 'GBP', '2026-04-30')")
    conn.execute("INSERT INTO invoice_tags (invoice_id, tag) VALUES (1, 'catering')")
    return conn

def _rejected(sql, params=()):
    conn = _db()
    try:
        conn.execute(sql, params)
    except sqlite3.IntegrityError:
        return True
    return False

def test_good_rows_are_accepted():
    """Valid customers, invoices and tags insert without errors"""
    conn = _db()
    conn.execute("INSERT INTO customers (id, email) VALUES (2, 'accounts@millworks.example')")
    conn.execute("INSERT INTO invoices (id, customer_id, amount_pence, currency, due_on) VALUES (2, 2, 1, 'USD', '2026-05-01')")
    conn.execute("INSERT INTO invoice_tags (invoice_id, tag) VALUES (2, 'catering')")
    conn.execute("INSERT INTO invoice_tags (invoice_id, tag) VALUES (1, 'urgent')")

def test_customer_rules():
    """Emails are required and unique"""
    assert _rejected("INSERT INTO customers (id, email) VALUES (2, 'ap@harbourcafe.example')"), "duplicate email accepted"
    assert _rejected("INSERT INTO customers (id, email) VALUES (2, NULL)"), "missing email accepted"

def test_invoice_rules():
    """Invoices need a real customer, a positive amount, a known currency and a due date"""
    base = "INSERT INTO invoices (customer_id, amount_pence, currency, due_on) VALUES (?, ?, ?, ?)"
    assert _rejected(base, (99, 100, "GBP", "2026-04-30")), "invoice for a customer that doesn't exist accepted"
    assert _rejected(base, (None, 100, "GBP", "2026-04-30")), "invoice with no customer accepted"
    assert _rejected(base, (1, 0, "GBP", "2026-04-30")), "zero amount accepted"
    assert _rejected(base, (1, -50, "GBP", "2026-04-30")), "negative amount accepted"
    assert _rejected(base, (1, 100, "gbp", "2026-04-30")), "currency 'gbp' accepted"
    assert _rejected(base, (1, None, "GBP", "2026-04-30")), "missing amount accepted"
    assert _rejected(base, (1, 100, "GBP", None)), "missing due date accepted"

def test_tag_rules():
    """Tags need a real invoice, can't repeat, and go when their invoice is deleted"""
    assert _rejected("INSERT INTO invoice_tags (invoice_id, tag) VALUES (1, 'catering')"), "the same tag twice on one invoice accepted"
    assert _rejected("INSERT INTO invoice_tags (invoice_id, tag) VALUES (42, 'catering')"), "tag on a missing invoice accepted"
    assert _rejected("INSERT INTO invoice_tags (invoice_id, tag) VALUES (1, NULL)"), "missing tag accepted"
    conn = _db()
    conn.execute("DELETE FROM invoices WHERE id = 1")
    assert conn.execute("SELECT COUNT(*) FROM invoice_tags").fetchone()[0] == 0, "deleting an invoice should delete its tags (ON DELETE CASCADE)"

@@hint
`NOT NULL`, `UNIQUE`, `REFERENCES other(id)` and `CHECK (...)` go after a column's type. A rule about two columns together, like "this pair is unique", is a table constraint: `PRIMARY KEY (invoice_id, tag)`.

@@hint
`currency TEXT NOT NULL CHECK (currency IN ('GBP', 'EUR', 'USD'))`, and `REFERENCES invoices(id) ON DELETE CASCADE` for the tags.
:::

:::exercise atomic-transfer An atomic transfer
Write `transfer(conn, src, dst, amount_pence)` for a table `wallets(id, balance_pence)` (no constraints: it's your job to keep the data right). It must:

- raise `ValueError` if `amount_pence` isn't a positive integer, or if `src == dst`,
- raise `LookupError` if either wallet doesn't exist,
- raise `InsufficientFunds` (provided) if `src` has less than `amount_pence`,
- otherwise move the money and insert one row into `transfers(from_wallet, to_wallet, amount_pence)`,
- and **change nothing at all** whenever it raises.

The tests include a transfer to a wallet that doesn't exist. A version that debits first and then credits a missing wallet "succeeds" while the money vanishes.

@@starter
import sqlite3

class InsufficientFunds(Exception):
    pass

def transfer(conn, src, dst, amount_pence):
    conn.execute("UPDATE wallets SET balance_pence = balance_pence - ? WHERE id = ?", (amount_pence, src))
    conn.execute("UPDATE wallets SET balance_pence = balance_pence + ? WHERE id = ?", (amount_pence, dst))
    conn.execute("INSERT INTO transfers (from_wallet, to_wallet, amount_pence) VALUES (?, ?, ?)", (src, dst, amount_pence))
    conn.commit()

@@solution
import sqlite3

class InsufficientFunds(Exception):
    pass

def transfer(conn, src, dst, amount_pence):
    if not isinstance(amount_pence, int) or isinstance(amount_pence, bool) or amount_pence <= 0:
        raise ValueError("amount must be a positive whole number of pence")
    if src == dst:
        raise ValueError("can't transfer to the same wallet")
    with conn:
        debit = conn.execute(
            "UPDATE wallets SET balance_pence = balance_pence - ? WHERE id = ? AND balance_pence >= ?",
            (amount_pence, src, amount_pence),
        )
        if debit.rowcount != 1:
            if conn.execute("SELECT 1 FROM wallets WHERE id = ?", (src,)).fetchone() is None:
                raise LookupError(f"no wallet {src}")
            raise InsufficientFunds(src)
        credit = conn.execute("UPDATE wallets SET balance_pence = balance_pence + ? WHERE id = ?", (amount_pence, dst))
        if credit.rowcount != 1:
            raise LookupError(f"no wallet {dst}")
        conn.execute("INSERT INTO transfers (from_wallet, to_wallet, amount_pence) VALUES (?, ?, ?)", (src, dst, amount_pence))

@@tests
import sqlite3

def _db():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE wallets (id INTEGER PRIMARY KEY, balance_pence INTEGER NOT NULL);
        CREATE TABLE transfers (id INTEGER PRIMARY KEY, from_wallet INTEGER, to_wallet INTEGER, amount_pence INTEGER);
        INSERT INTO wallets VALUES (1, 10000), (2, 2500);
    """)
    conn.commit()
    return conn

def _state(conn):
    return (conn.execute("SELECT id, balance_pence FROM wallets ORDER BY id").fetchall(),
            conn.execute("SELECT from_wallet, to_wallet, amount_pence FROM transfers").fetchall())

def _raises(exc_type, conn, *args):
    try:
        transfer(conn, *args)
    except exc_type:
        return True
    return False

def test_moves_money_and_records_it():
    """A good transfer changes both balances and records one transfer"""
    conn = _db()
    transfer(conn, 1, 2, 4000)
    assert _state(conn) == ([(1, 6000), (2, 6500)], [(1, 2, 4000)]), _state(conn)

def test_exact_balance_is_allowed():
    """Spending the whole balance is fine"""
    conn = _db()
    transfer(conn, 2, 1, 2500)
    assert _state(conn)[0] == [(1, 12500), (2, 0)]

def test_insufficient_funds_changes_nothing():
    """Not enough money: InsufficientFunds, and nothing changes"""
    conn = _db()
    before = _state(conn)
    assert _raises(InsufficientFunds, conn, 2, 1, 2501), "expected InsufficientFunds"
    assert _state(conn) == before, f"data changed: {_state(conn)}"

def test_missing_wallets_change_nothing():
    """A missing source or destination: LookupError, and no money appears or vanishes"""
    conn = _db()
    before = _state(conn)
    assert _raises(LookupError, conn, 1, 99, 1000), "transfer to wallet 99 should raise LookupError"
    assert _state(conn) == before, f"after a failed transfer to a missing wallet: {_state(conn)}"
    assert _raises(LookupError, conn, 99, 1, 1000), "transfer from wallet 99 should raise LookupError"
    assert _state(conn) == before, f"after a failed transfer from a missing wallet: {_state(conn)}"

def test_bad_arguments():
    """Zero, negative and fractional amounts, and same-wallet transfers, are ValueErrors"""
    conn = _db()
    before = _state(conn)
    for args in [(1, 2, 0), (1, 2, -500), (1, 2, 10.5), (1, 1, 100)]:
        assert _raises(ValueError, conn, *args), f"transfer{args} should raise ValueError"
    assert _state(conn) == before

@@hint
Wrap the database work in `with conn:` so any exception rolls it all back. Debit with a condition (`... WHERE id = ? AND balance_pence >= ?`) and check `rowcount`.

@@hint
An `UPDATE` that matches no rows isn't an error: check the credit's `rowcount` too, and raise `LookupError` inside the `with` block so the debit is rolled back. To tell "no such wallet" from "not enough money" after a failed debit, look the wallet up.
:::

:::exercise optimistic-update Reject stale writes
A clinic's booking system lets reception staff edit a patient's contact details. Write `update_phone(conn, patient_id, new_phone, expected_version)` for a table `patients(id, name, phone, version)`:

- if the row's `version` still equals `expected_version`, set `phone` and add 1 to `version`, and return the new version;
- if the row exists but its version has moved on, raise `StaleWrite` (provided) and change nothing;
- if there's no such patient, raise `LookupError` (not `StaleWrite`: the screen should say something different).

Do it with a conditional `UPDATE`, not by reading the version first and comparing in Python.

@@starter
class StaleWrite(Exception):
    pass

def update_phone(conn, patient_id, new_phone, expected_version):
    conn.execute("UPDATE patients SET phone = ? WHERE id = ?", (new_phone, patient_id))
    conn.commit()
    return expected_version

@@solution
class StaleWrite(Exception):
    pass

def update_phone(conn, patient_id, new_phone, expected_version):
    with conn:
        cur = conn.execute(
            "UPDATE patients SET phone = ?, version = version + 1 WHERE id = ? AND version = ?",
            (new_phone, patient_id, expected_version),
        )
        if cur.rowcount == 1:
            return expected_version + 1
        if conn.execute("SELECT 1 FROM patients WHERE id = ?", (patient_id,)).fetchone() is None:
            raise LookupError(f"no patient {patient_id}")
        raise StaleWrite(f"patient {patient_id} was changed by someone else")

@@tests
import sqlite3

def _db():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE patients (id INTEGER PRIMARY KEY, name TEXT, phone TEXT, version INTEGER NOT NULL)")
    conn.execute("INSERT INTO patients VALUES (7, 'R. Okafor', '07700 900123', 3)")
    conn.commit()
    return conn

def test_update_bumps_version():
    """A write with the current version succeeds and returns the next version"""
    conn = _db()
    assert update_phone(conn, 7, "07700 900456", 3) == 4
    assert conn.execute("SELECT phone, version FROM patients WHERE id = 7").fetchone() == ("07700 900456", 4)

def test_second_editor_is_rejected():
    """Two receptionists load version 3; the second save raises StaleWrite and changes nothing"""
    conn = _db()
    update_phone(conn, 7, "07700 900456", 3)
    try:
        update_phone(conn, 7, "07700 900999", 3)
    except StaleWrite:
        pass
    else:
        raise AssertionError("the second save with version 3 should raise StaleWrite")
    assert conn.execute("SELECT phone, version FROM patients WHERE id = 7").fetchone() == ("07700 900456", 4)

def test_chain_of_edits():
    """Each save must use the version the previous one returned"""
    conn = _db()
    v = update_phone(conn, 7, "a", 3)
    v = update_phone(conn, 7, "b", v)
    assert v == 5 and conn.execute("SELECT phone FROM patients").fetchone()[0] == "b"

def test_missing_patient():
    """An unknown patient is a LookupError, not a StaleWrite"""
    conn = _db()
    try:
        update_phone(conn, 99, "07700 900000", 1)
    except StaleWrite:
        raise AssertionError("a missing patient should raise LookupError, not StaleWrite")
    except LookupError:
        return
    raise AssertionError("expected LookupError for patient 99")

@@hint
`UPDATE patients SET phone = ?, version = version + 1 WHERE id = ? AND version = ?`, then look at `cur.rowcount`. If it's 0, find out whether the patient exists at all.
:::

:::exercise idempotent-payment A payment endpoint that's safe to retry
A ticketing site's checkout calls `create_payment(conn, key, order_id, amount_pence)`, where `key` is the idempotency key the browser generated for this checkout. The table is `payments(id INTEGER PRIMARY KEY, idempotency_key TEXT UNIQUE, order_id, amount_pence)`. Return a tuple `(payment_id, created)`:

- a new key creates a payment: `(new id, True)`;
- a repeated key with the **same** order and amount returns the original: `(original id, False)`, with no new row;
- a repeated key with different details raises `ValueError`.

The last test plays a race: another request with the same key inserts its payment just after your code has looked and found nothing. A "check, then insert" version crashes with an `IntegrityError` there. Use `INSERT ... ON CONFLICT`, or catch the `IntegrityError`.

@@starter
def create_payment(conn, key, order_id, amount_pence):
    existing = conn.execute("SELECT id FROM payments WHERE idempotency_key = ?", (key,)).fetchone()
    if existing:
        return existing[0], False
    cur = conn.execute("INSERT INTO payments (idempotency_key, order_id, amount_pence) VALUES (?, ?, ?)",
                       (key, order_id, amount_pence))
    conn.commit()
    return cur.lastrowid, True

@@solution
def create_payment(conn, key, order_id, amount_pence):
    with conn:
        row = conn.execute(
            """INSERT INTO payments (idempotency_key, order_id, amount_pence) VALUES (?, ?, ?)
               ON CONFLICT (idempotency_key) DO NOTHING RETURNING id""",
            (key, order_id, amount_pence),
        ).fetchone()
        if row is not None:
            return row[0], True
        pid, got_order, got_amount = conn.execute(
            "SELECT id, order_id, amount_pence FROM payments WHERE idempotency_key = ?", (key,)
        ).fetchone()
        if (got_order, got_amount) != (order_id, amount_pence):
            raise ValueError("idempotency key reused for a different payment")
        return pid, False

@@tests
import sqlite3

def _db():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE payments (id INTEGER PRIMARY KEY, idempotency_key TEXT UNIQUE, order_id INTEGER, amount_pence INTEGER)")
    conn.commit()
    return conn

def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0]

def test_new_and_repeat():
    """First call creates; the retry returns the same id and creates nothing"""
    conn = _db()
    first = create_payment(conn, "k-1", 501, 3800)
    again = create_payment(conn, "k-1", 501, 3800)
    other = create_payment(conn, "k-2", 502, 1200)
    assert first[1] is True and again == (first[0], False), f"got {first} then {again}"
    assert other[1] is True and other[0] != first[0]
    assert _count(conn) == 2

def test_key_reused_for_different_payment():
    """The same key with a different amount or order is refused"""
    conn = _db()
    create_payment(conn, "k-1", 501, 3800)
    for args in [("k-1", 501, 9999), ("k-1", 777, 3800)]:
        try:
            create_payment(conn, *args)
        except ValueError:
            continue
        raise AssertionError(f"create_payment{args} should raise ValueError")
    assert _count(conn) == 1

class _RacingConnection:
    """Wraps a connection. Just after the first SELECT on payments, another request inserts the same key."""
    def __init__(self, conn, key, order_id, amount):
        self._conn, self._row, self._fired = conn, (key, order_id, amount), False
    def execute(self, sql, params=()):
        cur = self._conn.execute(sql, params)
        if not self._fired and sql.lstrip().upper().startswith("SELECT") and "payments" in sql.lower():
            self._fired = True
            rows = cur.fetchall()
            self._conn.execute("INSERT OR IGNORE INTO payments (idempotency_key, order_id, amount_pence) VALUES (?, ?, ?)", self._row)
            class _Done:
                def fetchone(_self):
                    return rows[0] if rows else None
                def fetchall(_self):
                    return rows
            return _Done()
        return cur
    def __enter__(self):
        return self._conn.__enter__()
    def __exit__(self, *exc):
        return self._conn.__exit__(*exc)
    def __getattr__(self, name):
        return getattr(self._conn, name)

def test_race_with_another_request():
    """Another request inserts the same key between your check and your insert: return its payment, don't crash"""
    conn = _db()
    racing = _RacingConnection(conn, "k-race", 600, 2500)
    try:
        pid, created = create_payment(racing, "k-race", 600, 2500)
    except sqlite3.IntegrityError:
        raise AssertionError("IntegrityError: the check-then-insert lost the race. Use ON CONFLICT or catch the error")
    assert _count(conn) == 1, "there should be exactly one payment for the key"
    stored = conn.execute("SELECT id FROM payments WHERE idempotency_key = 'k-race'").fetchone()[0]
    assert pid == stored, f"returned id {pid}, but the payment for this key has id {stored}"

@@hint
`INSERT ... ON CONFLICT (idempotency_key) DO NOTHING RETURNING id` returns a row only if it inserted one. If it returns nothing, the key exists: select that row and compare its details.

@@hint
If you'd rather keep a check-then-insert, wrap the insert in `try` / `except sqlite3.IntegrityError`, and on a clash select the existing row instead.
:::

:::quiz schema-quiz Check your judgement
? Two requests each read a stock level of 1, both decide to sell the last item, and both write 0. Which change fixes it most simply?
- [x] `UPDATE stock SET qty = qty - 1 WHERE sku = ? AND qty >= 1`, and check `rowcount`
- [ ] Wrap the read and the write in a `try`/`except`
- [ ] Add an index on `sku`
- [ ] Run the server with one worker process
> One statement checks and changes the row atomically. A single worker doesn't help: async requests still interleave at every `await`.

? A mobile app times out on "Pay now" and retries. What stops the customer being charged twice?
- [ ] Checking whether a payment for the same amount exists in the last minute
- [x] A client-generated idempotency key stored under a `UNIQUE` constraint, with repeats returning the original result
- [ ] Making the endpoint a `PUT`
- [ ] A longer client timeout
> Amount-and-time heuristics block genuine repeat purchases and still race. The key identifies the *intention*, and the constraint enforces it.

? A transaction at PostgreSQL's repeatable read fails with SQLSTATE 40001. What should the code do?
- [ ] Retry the statement that failed
- [x] Roll back and run the whole transaction again, re-reading the data, a few times with a backoff
- [ ] Report a 500 to the user
- [ ] Switch to read uncommitted
> Everything the transaction read may be stale, so the whole unit of work must be redone. Serialization failures are expected at this level, not bugs.

? Transfers between wallets occasionally fail with "deadlock detected". What's the best fix?
- [ ] Raise `deadlock_timeout`
- [x] Lock both wallets in a consistent order (for example by id) before changing either, and retry on 40P01
- [ ] Use a separate transaction for the debit and the credit
- [ ] Add `NOWAIT` to every query
> Splitting the transaction breaks atomicity. A consistent lock order removes the cycle that causes the deadlock.

? Which column type should an invoice's total use?
- [ ] `REAL`, rounded to 2 places when displayed
- [x] An integer number of pence (or `NUMERIC(12, 2)`), with a currency column
- [ ] `TEXT`, such as `"£45.00"`
> Floats can't represent most decimal amounts exactly, and totals drift. Text can't be summed.

? Two doctors each check that at least one other doctor is on call, then each takes themselves off call, at repeatable read. Both commit, and nobody is on call. What is this, and what prevents it?
- [ ] A dirty read; read committed prevents it
- [ ] A lost update; a version column prevents it
- [x] Write skew; serializable isolation (or locking the rows that were read) prevents it
> Each transaction wrote a different row, so neither overwrote the other. Only serializable isolation, or an explicit lock on what was read, catches it.
:::

## What's next

The data is now correct. [Query performance and migrations](/learn/backend/query-performance-and-migrations) makes it fast, by reading query plans and choosing indexes, and changes the schema of a live database without downtime.
