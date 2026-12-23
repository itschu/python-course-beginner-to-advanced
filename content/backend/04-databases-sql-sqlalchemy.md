---
title: Databases with SQL and SQLAlchemy
summary: Store and query data with SQL in SQLite - tables, filters, aggregates and joins - avoid SQL injection with parameters, then use SQLAlchemy's ORM to work with tables as Python classes and plug a database session into FastAPI.
minutes: 60
kind: lesson
---

An API needs somewhere to keep data that outlives a single request: users, bets, predictions, results. That's a **database**. Relational databases (PostgreSQL, MySQL, SQLite) store data in tables and are queried with **SQL**, a language every backend and data job expects you to know.

Python ships with **SQLite**, a complete database in a single file (or in memory), which is what this lesson uses. Production systems usually run PostgreSQL. Most SQL is the same in both, but each database has its own **dialect**, and code that leans on SQLite's quirks fails on PostgreSQL. This lesson writes portable SQL and points out the differences as they come up. [SQL for analysis](/learn/data-analysis/sql-for-analysis) in Phase 3 covers querying in more depth; this lesson is about using a database from an application.

## Tables and queries

```python
import sqlite3

conn = sqlite3.connect(":memory:")          # a database in memory; use a filename to keep it
conn.execute("""
    CREATE TABLE teams (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        city TEXT
    )
""")
conn.executemany("INSERT INTO teams (name, city) VALUES (?, ?)", [
    ("Fairhaven FC", "Fairhaven"), ("Lakeside Rangers", "Lakeside"), ("Ashford City", "Ashford"),
])
conn.commit()

for row in conn.execute("SELECT id, name FROM teams WHERE city LIKE 'A%' OR id = 2 ORDER BY name"):
    print(row)
print(conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0], "teams")
```

- `CREATE TABLE` defines columns and their types. `PRIMARY KEY` gives each row a unique id; `NOT NULL` and `UNIQUE` are **constraints** the database enforces for you. ([Schema design and transactions](/learn/backend/schema-design-and-transactions) goes further: foreign keys, `CHECK` constraints, money and time types.)
- `INSERT` adds rows, `SELECT … WHERE … ORDER BY` reads them, `UPDATE` and `DELETE` change and remove them.
- `commit()` makes changes permanent. Until then they're part of a **transaction** that can be rolled back.

## Real data: aggregates and joins

pandas can load a DataFrame into a table and run a query back into a DataFrame. Here are three seasons of matches, plus a teams table:

```python
import sqlite3

import pandas as pd

conn = sqlite3.connect(":memory:")
pd.read_csv("data/matches.csv").to_sql("matches", conn, index=False)
teams = pd.DataFrame({"name": sorted(pd.read_csv("data/matches.csv")["HomeTeam"].unique())})
teams["founded"] = [1880 + 7 * i for i in range(len(teams))]
teams.to_sql("teams", conn, index_label="id")

# Aggregates: home record per team in 2024-25
print(pd.read_sql_query("""
    SELECT HomeTeam AS team,
           COUNT(*) AS played,
           SUM(CASE WHEN FTR = 'H' THEN 1 ELSE 0 END) AS won,
           ROUND(AVG(FTHG), 2) AS avg_goals
    FROM matches
    WHERE Season = '2024-25'
    GROUP BY HomeTeam
    HAVING SUM(CASE WHEN FTR = 'H' THEN 1 ELSE 0 END) >= 10
    ORDER BY won DESC, avg_goals DESC
""", conn))

# A join: combine rows from two tables on a matching column
print(pd.read_sql_query("""
    SELECT m.Date, m.HomeTeam, t.founded, m.FTHG, m.FTAG
    FROM matches AS m
    JOIN teams AS t ON t.name = m.HomeTeam
    WHERE m.Season = '2024-25' AND t.founded < 1900
    ORDER BY m.Date
    LIMIT 5
""", conn))
```

| SQL | pandas equivalent |
| --- | --- |
| `WHERE` | boolean filtering `df[df.col == x]` |
| `GROUP BY … COUNT/SUM/AVG` | `df.groupby(...).agg(...)` |
| `HAVING` | filtering after `groupby` |
| `JOIN … ON` | `df.merge(other, on=...)` |
| `ORDER BY … LIMIT` | `df.sort_values(...).head(n)` |

### Dialects: what SQLite lets you get away with

SQLite would also have accepted `SUM(FTR = 'H')` and `HAVING won >= 10`, shorter versions of the query above. PostgreSQL rejects both. These are its errors, from running the short versions against PostgreSQL 18 (it can't run in the browser):

```text static
SELECT team, SUM(ftr = 'H') AS won FROM m GROUP BY team;
ERROR:  function sum(boolean) does not exist

SELECT team, COUNT(*) AS played FROM m GROUP BY team HAVING played >= 2;
ERROR:  column "played" does not exist
```

A comparison is a boolean in PostgreSQL, not the number 1 or 0, so count matches with `SUM(CASE WHEN ... THEN 1 ELSE 0 END)`, or with `COUNT(*) FILTER (WHERE FTR = 'H')`, which PostgreSQL and SQLite (since version 3.30) both support. And `HAVING` runs before `SELECT` names its outputs, so repeat the expression there (`ORDER BY` may use the alias in both). Other differences you'll meet:

| | SQLite (`sqlite3`) | PostgreSQL (`psycopg`) |
| --- | --- | --- |
| Parameter placeholder | `?` | `%s` (SQLAlchemy's `text()` uses `:name` for both) |
| Types | Loose: any column holds any value unless the table is `STRICT` | Strict: `'abc'` in an `INTEGER` column is an error |
| Booleans | 1 and 0 | `true` and `false` |
| Dates and times | Text or numbers, plus date functions | `date`, `timestamptz` and `interval` types |
| Auto-increment ids | `INTEGER PRIMARY KEY` | `GENERATED ALWAYS AS IDENTITY` (or `SERIAL`) |
| Foreign keys | Checked only after `PRAGMA foreign_keys = ON` | Always checked |
| `LIKE` | Ignores case for ASCII letters | Case-sensitive; `ILIKE` ignores case |

The surest way to avoid surprises is to run your tests against the same database you use in production, at least in CI.

## Changing data: LEFT JOIN, UPDATE and DELETE

An inner `JOIN` keeps only rows with a match in both tables. A newly promoted team with no fixtures yet disappears from an inner join; a `LEFT JOIN` keeps every row from the left table and fills the missing side with `NULL`. `UPDATE` and `DELETE` change and remove rows, and their `WHERE` clause matters more than anything else you'll write: without one, they change **every** row.

```python
import sqlite3

conn = sqlite3.connect(":memory:")
conn.executescript("""
CREATE TABLE teams (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, city TEXT);
CREATE TABLE fixtures (id INTEGER PRIMARY KEY, home_id INTEGER NOT NULL, away_id INTEGER NOT NULL, kickoff TEXT NOT NULL);
INSERT INTO teams VALUES (1, 'Fairhaven FC', 'Fairhaven'), (2, 'Lakeside Rangers', 'Lakeside'), (3, 'Riverside Athletic', 'Riverside');
INSERT INTO fixtures (home_id, away_id, kickoff) VALUES (1, 2, '2025-08-16'), (2, 1, '2025-12-20'), (1, 2, '2026-03-14');
""")

query = """
    SELECT t.name, COUNT(f.id) AS home_fixtures
    FROM teams t {join} fixtures f ON f.home_id = t.id
    GROUP BY t.id ORDER BY t.id
"""
print("inner:", conn.execute(query.format(join="JOIN")).fetchall())
print("left: ", conn.execute(query.format(join="LEFT JOIN")).fetchall())   # Riverside appears, with 0

with conn:                                    # a transaction: both changes or neither
    cur = conn.execute("UPDATE teams SET city = ? WHERE name = ?", ("New Lakeside", "Lakeside Rangers"))
    print("updated", cur.rowcount, "row")
    cur = conn.execute("DELETE FROM fixtures WHERE kickoff < ?", ("2026-01-01",))
    print("deleted", cur.rowcount, "rows")
print(conn.execute("SELECT name, city FROM teams").fetchall())
print(conn.execute("SELECT * FROM fixtures").fetchall())
```

`COUNT(f.id)` counts only matched rows, so the team with no fixtures gets 0 (`COUNT(*)` would count its one row of `NULL`s and say 1). Check `rowcount` after an `UPDATE` or `DELETE`: an `UPDATE` that matches nothing isn't an error, and a number much bigger than you expected means a `WHERE` clause went wrong. Before a risky change by hand, run the same `WHERE` as a `SELECT COUNT(*)` first.

## SQL injection: always use parameters

Never build SQL by pasting user input into a string. Watch what a crafted "team name" does:

```python
import sqlite3

conn = sqlite3.connect(":memory:")
conn.execute("CREATE TABLE bets (id INTEGER PRIMARY KEY, user TEXT, stake REAL)")
conn.executemany("INSERT INTO bets (user, stake) VALUES (?, ?)", [("ada", 10), ("bob", 25), ("cy", 5)])

user_input = "nobody' OR '1'='1"

unsafe = f"SELECT * FROM bets WHERE user = '{user_input}'"          # DON'T do this
print("unsafe query:", unsafe)
print("returned:", conn.execute(unsafe).fetchall())                 # every user's bets!

safe = conn.execute("SELECT * FROM bets WHERE user = ?", (user_input,)).fetchall()
print("parameterised query returned:", safe)                         # nothing: no such user
```

With a `?` placeholder, the database treats the input purely as a value, never as SQL. SQL injection has caused some of the largest data breaches ever; parameters (or an ORM, which uses them for you) prevent it for every **value** you pass.

Parameters can only stand in for values, though, not for **identifiers** (table and column names) or keywords such as `ASC` and `DESC`. That bites when users choose how to sort a list:

```python
import sqlite3

conn = sqlite3.connect(":memory:")
conn.execute("CREATE TABLE bets (id INTEGER PRIMARY KEY, user TEXT, stake REAL)")
conn.executemany("INSERT INTO bets (user, stake) VALUES (?, ?)", [("ada", 10), ("bob", 25), ("cy", 5)])

# A placeholder in ORDER BY is a value: every row sorts by the same constant string, so nothing is sorted
print(conn.execute("SELECT id, stake FROM bets ORDER BY ? DESC", ("stake",)).fetchall())

# Allow-list the identifiers instead: only names you wrote yourself ever reach the SQL
SORTABLE = {"stake": "stake", "newest": "id", "user": "user"}
DIRECTIONS = {"asc": "ASC", "desc": "DESC"}

def list_bets(sort="newest", direction="desc"):
    if sort not in SORTABLE or direction not in DIRECTIONS:
        raise ValueError(f"can't sort by {sort!r} {direction!r}")
    return conn.execute(f"SELECT id, stake FROM bets ORDER BY {SORTABLE[sort]} {DIRECTIONS[direction]}, id").fetchall()

print(list_bets("stake", "desc"))
try:
    list_bets("stake; DROP TABLE bets", "desc")
except ValueError as e:
    print("refused:", e)
```

The placeholder version runs without any error and returns the rows unsorted, so the bug is easy to miss. The f-string in `list_bets` is safe only because every piece it inserts comes from a dictionary in the code, never from the request. In an API, declare the choices with `Literal["stake", "newest", "user"]` so FastAPI rejects anything else with a 422 before your function runs.

## SQLAlchemy: tables as Python classes

Writing SQL strings everywhere gets repetitive and error-prone in a large application. **SQLAlchemy**, Python's standard database toolkit, lets you define tables as classes (the **ORM**, object-relational mapper) and build queries in Python. It works with SQLite, PostgreSQL, MySQL and others with the same code.

```python
from datetime import date

from sqlalchemy import ForeignKey, String, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship

class Base(DeclarativeBase):
    pass

class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    home_matches: Mapped[list["Match"]] = relationship(back_populates="home_team", foreign_keys="Match.home_id")

class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    kickoff: Mapped[date]
    home_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    away_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    home_goals: Mapped[int | None]
    away_goals: Mapped[int | None]
    home_team: Mapped[Team] = relationship(back_populates="home_matches", foreign_keys=[home_id])
    away_team: Mapped[Team] = relationship(foreign_keys=[away_id])

engine = create_engine("sqlite://")              # in-memory SQLite; "postgresql+psycopg://..." in production
Base.metadata.create_all(engine)                 # creates the tables

with Session(engine) as session:
    fair, lake, ash = Team(name="Fairhaven FC"), Team(name="Lakeside Rangers"), Team(name="Ashford City")
    session.add_all([
        Match(kickoff=date(2024, 8, 17), home_team=fair, away_team=lake, home_goals=2, away_goals=1),
        Match(kickoff=date(2024, 8, 24), home_team=ash, away_team=fair, home_goals=0, away_goals=0),
        Match(kickoff=date(2024, 8, 31), home_team=fair, away_team=ash, home_goals=None, away_goals=None),
    ])
    session.commit()

    # Queries are built with select(); session.scalars() returns model objects
    upcoming = session.scalars(select(Match).where(Match.home_goals.is_(None))).all()
    for m in upcoming:
        # m.home_team and m.away_team are loaded on first access: one extra query each (see below)
        print("upcoming:", m.kickoff, m.home_team.name, "v", m.away_team.name)

    # Relationships let you navigate between tables
    print("Fairhaven home fixtures:", [str(m.kickoff) for m in fair.home_matches])

    # Aggregates and joins
    stmt = (select(Team.name, func.sum(Match.home_goals).label("goals"))
            .join(Match, Match.home_id == Team.id)
            .group_by(Team.name)
            .order_by(Team.name))
    print(session.execute(stmt).all())
    print(stmt)                                  # the SQL SQLAlchemy generates
```

- `Mapped[int]` and `mapped_column(...)` declare columns with type hints; `Mapped[int | None]` means the column can be NULL.
- `relationship()` links objects through foreign keys, so `match.home_team.name` just works.
- A **session** tracks the objects you load and change, and writes everything to the database in one transaction when you `commit()`.
- Relationships load **lazily** by default: the loop over `upcoming` sends a separate query the first time it touches each match's `home_team` and `away_team`. With 3 matches nobody notices; with 500 it's 1,000 extra queries for one page. This is the **N+1 query problem**, and the fix is to ask for the related rows up front: `select(Match).options(selectinload(Match.home_team), selectinload(Match.away_team))`. [Query performance and migrations](/learn/backend/query-performance-and-migrations) measures it.

### Foreign keys in SQLite need switching on

The `ForeignKey("teams.id")` columns above look like protection, but SQLite only enforces foreign keys on connections that have run `PRAGMA foreign_keys = ON`. Without it, a match can point at a team that doesn't exist:

```python
from sqlalchemy import ForeignKey, create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

class Base(DeclarativeBase):
    pass

class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]

class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    home_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))

def try_orphan(engine):
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Match(home_id=999))          # there is no team 999
        try:
            session.commit()
            return "accepted a match for team 999"
        except IntegrityError as e:
            return f"rejected: {e.orig}"

print("default:      ", try_orphan(create_engine("sqlite://")))

engine = create_engine("sqlite://")
@event.listens_for(engine, "connect")            # runs for every new connection the pool opens
def enable_foreign_keys(dbapi_connection, connection_record):
    dbapi_connection.execute("PRAGMA foreign_keys = ON")
print("with PRAGMA:  ", try_orphan(engine))
```

Put that listener next to `create_engine` in any project that uses SQLite. PostgreSQL always enforces foreign keys, which is one more reason to test against the database you run in production.

## A database session in FastAPI

Each request should get its own session, closed afterwards even if something fails. That's what FastAPI's **dependencies** are for: a function that `yield`s a resource, declared with `Depends`.

```python
import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import String, create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool

class Base(DeclarativeBase):
    pass

class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)

# StaticPool shares one connection, so every session sees the same in-memory database
engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
Base.metadata.create_all(engine)

async def get_session():
    with Session(engine) as session:     # opened for this request...
        yield session                    # ...handed to the endpoint...
                                         # ...and closed afterwards, whatever happens

class TeamIn(BaseModel):
    name: str

class TeamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)    # read fields from ORM objects
    id: int
    name: str

app = FastAPI()

@app.post("/teams", response_model=TeamOut, status_code=201)
async def create_team(team: TeamIn, session: Session = Depends(get_session)):
    row = Team(name=team.name)
    session.add(row)
    try:
        session.commit()                 # the UNIQUE constraint decides, not a check beforehand
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Team already exists")
    session.refresh(row)                 # load the id the database assigned
    return row

@app.get("/teams", response_model=list[TeamOut])
async def list_teams(session: Session = Depends(get_session)):
    return session.scalars(select(Team).order_by(Team.name)).all()

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    for name in ["Lakeside Rangers", "Fairhaven FC", "Fairhaven FC"]:
        r = await client.post("/teams", json={"name": name})
        print(r.status_code, r.json())
    print((await client.get("/teams")).json())
```

- `ConfigDict(from_attributes=True)` lets a Pydantic model read an ORM object's attributes, so endpoints can return database rows directly.
- **409 Conflict** is the right status for "that already exists".

### Why not check first?

The obvious version looks first (`if session.scalar(select(Team).where(Team.name == ...)): raise 409`) and then inserts. Under load, two requests for the same new name both look, both find nothing, and both insert. The database's `UNIQUE` constraint stops the second insert, but as an `IntegrityError` the code never expected: a **500** instead of a 409. Here are the two requests interleaved by hand, each with its own session:

```python
from sqlalchemy import String, create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

class Base(DeclarativeBase):
    pass

class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)

engine = create_engine("sqlite://")
Base.metadata.create_all(engine)

first, second = Session(engine), Session(engine)
for session in (first, second):                 # both requests check: no such team yet
    print("exists?", session.scalar(select(Team).where(Team.name == "Ashford City")) is not None)
first.add(Team(name="Ashford City"))
first.commit()                                  # the first request inserts
second.add(Team(name="Ashford City"))
try:
    second.commit()                             # the second one's check is out of date
except IntegrityError as e:
    second.rollback()                           # the session is unusable until you roll back
    print("second request:", type(e).__name__, "-", e.orig)
first.close(); second.close()
```

So let the constraint decide, as the endpoint above does: insert, and turn the `IntegrityError` into a 409 after rolling back. A check beforehand is still fine for a friendlier message, as long as the `except` is there for the race. ([Schema design and transactions](/learn/backend/schema-design-and-transactions) covers this race and its relatives in depth.)

### async def and a synchronous session

The endpoints above are `async def` but call a synchronous `Session`, which waits for the database while holding the event loop: while one request waits, no other request on that worker makes progress ([Asyncio](/learn/professional-python/asyncio) explains why). That's harmless with in-memory SQLite in the browser, which has no threads anyway, but on a real server with a networked database it serialises your traffic. Pick one of two correct styles:

```python static
# 1. Plain def endpoints: FastAPI runs them in a thread pool, so blocking calls don't block the loop.
#    This is what the companion project does.
@app.get("/teams", response_model=list[TeamOut])
def list_teams(session: Session = Depends(get_session)):
    return session.scalars(select(Team).order_by(Team.name)).all()

# 2. Async all the way: an async driver and AsyncSession (pip install "sqlalchemy[asyncio]" psycopg)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

engine = create_async_engine("postgresql+psycopg://app:secret@db/app")     # or "sqlite+aiosqlite:///./app.db"
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

async def get_session():
    async with SessionLocal() as session:
        yield session

@app.get("/teams", response_model=list[TeamOut])
async def list_teams(session: AsyncSession = Depends(get_session)):
    return (await session.scalars(select(Team).order_by(Team.name))).all()
```

With `AsyncSession`, lazy loading can't happen implicitly (it would need to `await`), so load relationships explicitly with `selectinload`. What you must not do on a server is the mix this lesson uses for the browser: `async def` with a synchronous session.

On a real server the database would be a file or a PostgreSQL server, not memory, and schema changes would be managed with **migrations** (the Alembic tool, covered in [Query performance and migrations](/learn/backend/query-performance-and-migrations)), never by editing tables by hand.

## Practice

:::exercise sql-query Write the SQL
The tests load the course's matches into a SQLite table called `matches` (with the same columns as `matches.csv`). Set `QUERY` to a SQL string that returns, for the **2024-25** season, each **away** team's name (as `team`) and its number of away wins (as `wins`), ordered by wins descending, then team name ascending, keeping only the top 5. Write it so it would also run on PostgreSQL: count wins with `CASE` (or `FILTER`), not by summing a comparison.

@@starter
QUERY = """
SELECT ...
"""

@@solution
QUERY = """
SELECT AwayTeam AS team, SUM(CASE WHEN FTR = 'A' THEN 1 ELSE 0 END) AS wins
FROM matches
WHERE Season = '2024-25'
GROUP BY AwayTeam
ORDER BY wins DESC, team ASC
LIMIT 5
"""

@@tests
import sqlite3
import pandas as pd

def run():
    conn = sqlite3.connect(":memory:")
    df = pd.read_csv("data/matches.csv")
    df.to_sql("matches", conn, index=False)
    return pd.read_sql_query(QUERY, conn), df

def test_columns_and_rows():
    """Columns team and wins, five rows"""
    result, _ = run()
    assert list(result.columns) == ["team", "wins"] and len(result) == 5

def test_values():
    """Matches the same calculation in pandas"""
    result, df = run()
    season = df[df["Season"] == "2024-25"]
    expected = (season.assign(win=season["FTR"] == "A").groupby("AwayTeam")["win"].sum()
                .reset_index().sort_values(["win", "AwayTeam"], ascending=[False, True]).head(5))
    assert result["team"].tolist() == expected["AwayTeam"].tolist()
    assert result["wins"].tolist() == expected["win"].astype(int).tolist()

def test_portable():
    """No summing of a comparison, which PostgreSQL rejects"""
    import re
    assert not re.search(r"SUM\s*\(\s*\w+\s*=", QUERY, re.IGNORECASE), "SUM(FTR = 'A') only works in SQLite: use SUM(CASE WHEN ... THEN 1 ELSE 0 END)"

@@hint
`SUM(CASE WHEN FTR = 'A' THEN 1 ELSE 0 END) AS wins`, grouped by `AwayTeam`.
:::

:::exercise sql-safe A safe query function
Write `bets_for_user(conn, user, min_stake=0)` that returns a list of `(id, stake)` tuples for that user's bets with stake of at least `min_stake`, ordered by `id`, from a table `bets(id, user, stake)`. Use `?` placeholders: the tests include an injection attempt.

@@starter
def bets_for_user(conn, user, min_stake=0):
    return conn.execute(f"SELECT id, stake FROM bets WHERE user = '{user}' AND stake >= {min_stake} ORDER BY id").fetchall()

@@solution
def bets_for_user(conn, user, min_stake=0):
    return conn.execute(
        "SELECT id, stake FROM bets WHERE user = ? AND stake >= ? ORDER BY id", (user, min_stake)
    ).fetchall()

@@tests
import sqlite3

def make_db():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE bets (id INTEGER PRIMARY KEY, user TEXT, stake REAL)")
    conn.executemany("INSERT INTO bets (user, stake) VALUES (?, ?)",
                     [("ada", 10), ("bob", 25), ("ada", 2.5), ("cy", 5), ("ada", 40)])
    return conn

def test_filters():
    """User and minimum stake"""
    conn = make_db()
    assert bets_for_user(conn, "ada") == [(1, 10.0), (3, 2.5), (5, 40.0)]
    assert bets_for_user(conn, "ada", min_stake=10) == [(1, 10.0), (5, 40.0)]

def test_injection_attempt():
    """A crafted name returns nothing, not everyone's bets"""
    conn = make_db()
    assert bets_for_user(conn, "x' OR '1'='1") == []

def test_quotes_in_names():
    """Names with apostrophes work"""
    conn = make_db()
    conn.execute("INSERT INTO bets (user, stake) VALUES (?, ?)", ("o'neil", 7))
    assert bets_for_user(conn, "o'neil") == [(6, 7.0)]
:::

:::exercise sql-orm An ORM model and queries
Using SQLAlchemy, define a model `Bet` (table name `"bets"`) with columns `id` (integer primary key), `user` (string), `stake` (float) and `settled` (bool, default `False`). Then write `total_staked(session, user)`, returning the sum of that user's stakes as a float (0.0 if none), and `unsettled_count(session)`, returning how many bets have `settled == False`.

@@starter
from sqlalchemy import String, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

class Base(DeclarativeBase):
    pass

def total_staked(session, user):
    return 0.0

def unsettled_count(session):
    return 0

@@solution
from sqlalchemy import String, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

class Base(DeclarativeBase):
    pass

class Bet(Base):
    __tablename__ = "bets"
    id: Mapped[int] = mapped_column(primary_key=True)
    user: Mapped[str] = mapped_column(String(50))
    stake: Mapped[float]
    settled: Mapped[bool] = mapped_column(default=False)

def total_staked(session, user):
    return float(session.scalar(select(func.coalesce(func.sum(Bet.stake), 0.0)).where(Bet.user == user)))

def unsettled_count(session):
    return session.scalar(select(func.count()).select_from(Bet).where(Bet.settled.is_(False)))

@@tests
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.add_all([Bet(user="ada", stake=10), Bet(user="ada", stake=2.5, settled=True),
                     Bet(user="bob", stake=25), Bet(user="cy", stake=5, settled=True)])
    session.commit()
    return session

def test_model():
    """Columns and default"""
    session = make_session()
    bet = session.get(Bet, 1)
    assert bet.user == "ada" and bet.stake == 10 and bet.settled is False

def test_queries():
    """Totals and counts"""
    session = make_session()
    assert total_staked(session, "ada") == 12.5
    assert total_staked(session, "nobody") == 0.0
    assert unsettled_count(session) == 2
:::

:::exercise sql-sort Sorting chosen by the user
An online bookshop's admin page lists orders, and the user picks the sort. Write `list_orders(conn, sort, direction)` for a table `orders(id, customer, total_pence, placed_at)` that returns `(id, customer, total_pence)` tuples:

- `sort` is one of `"total"` (sorts by `total_pence`), `"date"` (by `placed_at`) or `"customer"` (by `customer`);
- `direction` is `"asc"` or `"desc"`;
- ties are broken by `id` ascending, so the order is always the same;
- anything else raises `ValueError`, and nothing from the arguments is ever pasted into the SQL.

A placeholder (`ORDER BY ?`) won't work: it sorts by a constant and returns the rows unsorted.

@@starter
def list_orders(conn, sort, direction):
    return conn.execute(
        "SELECT id, customer, total_pence FROM orders ORDER BY ? " + direction, (sort,)
    ).fetchall()

@@solution
COLUMNS = {"total": "total_pence", "date": "placed_at", "customer": "customer"}
DIRECTIONS = {"asc": "ASC", "desc": "DESC"}

def list_orders(conn, sort, direction):
    if sort not in COLUMNS or direction not in DIRECTIONS:
        raise ValueError(f"can't sort by {sort!r} {direction!r}")
    sql = f"SELECT id, customer, total_pence FROM orders ORDER BY {COLUMNS[sort]} {DIRECTIONS[direction]}, id ASC"
    return conn.execute(sql).fetchall()

@@tests
import sqlite3

def _db():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT, total_pence INTEGER, placed_at TEXT)")
    conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", [
        (1, "Okafor", 2599, "2026-02-03T10:00Z"), (2, "Brennan", 899, "2026-02-01T09:30Z"),
        (3, "Ahmed", 2599, "2026-02-05T16:45Z"), (4, "Brennan", 15000, "2026-01-28T12:00Z"),
    ])
    return conn

def test_sorts():
    """Each column and direction, with ties broken by id"""
    conn = _db()
    assert [r[0] for r in list_orders(conn, "total", "asc")] == [2, 1, 3, 4]
    assert [r[0] for r in list_orders(conn, "total", "desc")] == [4, 1, 3, 2], "equal totals: lower id first"
    assert [r[0] for r in list_orders(conn, "date", "desc")] == [3, 1, 2, 4]
    assert [r[0] for r in list_orders(conn, "customer", "asc")] == [3, 2, 4, 1]
    assert list_orders(conn, "date", "asc")[0] == (4, "Brennan", 15000)

def test_rejects_anything_else():
    """Unknown columns, directions and injection attempts raise ValueError, and the table survives"""
    conn = _db()
    for sort, direction in [("price", "asc"), ("total", "up"), ("total_pence", "asc"),
                            ("total; DROP TABLE orders", "asc"), ("total", "asc; DROP TABLE orders")]:
        try:
            list_orders(conn, sort, direction)
        except ValueError:
            continue
        raise AssertionError(f"list_orders(conn, {sort!r}, {direction!r}) should raise ValueError")
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 4

@@hint
Map the allowed choices to SQL with dictionaries you write yourself, check membership, and build the `ORDER BY` from the dictionary values only. Add `, id ASC` for the tie-break.
:::

:::quiz sql-quiz Quick check
? Why must user input never be pasted directly into a SQL string?
- [x] Crafted input can change the query itself (SQL injection)
- [ ] It makes queries slower
- [ ] SQL can't contain text
> Use `?` placeholders or an ORM, which treat input purely as values.

? Which SQL clause filters groups *after* aggregation?
- [ ] WHERE
- [x] HAVING
- [ ] ORDER BY
> WHERE filters rows before grouping; HAVING filters the grouped results.

? What does a FastAPI dependency that `yield`s a database session give you?
- [x] One session per request, reliably closed afterwards even if the endpoint fails
- [ ] A single session shared by all users forever
- [ ] Automatic caching of every query
> Code after the `yield` runs when the request is finished.

? Two requests create a team with the same new name at the same moment. The endpoint checks for an existing team, then inserts. What happens?
- [ ] The second request gets a 409 from the check
- [x] Both checks pass; the database's UNIQUE constraint rejects the second insert with an IntegrityError, which is a 500 unless the code catches it and returns 409
- [ ] Both teams are inserted
> The check and the insert aren't atomic. Rely on the constraint and handle `IntegrityError`.

? A user picks the sort column for a list. Why can't you write `ORDER BY ?` with the column name as a parameter?
- [x] Parameters stand for values, not column names: it sorts by a constant string, so the rows come back unsorted
- [ ] SQLite doesn't allow `ORDER BY` with parameters, so it raises an error
- [ ] It works, but slowly
> Map allowed choices to column names you wrote yourself (an allow-list) instead.

? Which status code fits "a team with that name already exists"?
- [ ] 404
- [x] 409
- [ ] 500
> 409 Conflict: the request clashes with the current state.
:::
