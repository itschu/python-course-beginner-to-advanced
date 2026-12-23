---
title: Data bigger than memory
summary: Measure what a DataFrame costs, shrink it with the right dtypes, read in chunks, store data as partitioned Parquet, and query files with DuckDB and Polars without loading them. Plus when plain pandas is enough.
minutes: 70
kind: lesson
---

An energy supplier sends you a year of half-hourly smart-meter readings: one row per meter per half hour. For 200,000 meters that's 3.5 billion rows. As a CSV it's well over 100 GB, and pandas typically needs several times a file's size in memory to load it. Your laptop has 16 GB. `pd.read_csv` won't just be slow; it will crash, or make the machine swap until you give up.

There are three ways out, and a good analyst tries them in this order:

1. **Load less**: only the columns and rows you need, in compact types.
2. **Store it better**: a columnar format like Parquet, split into partitions, so a question reads a small part of the data.
3. **Use an engine that streams**: DuckDB or Polars, which read files in pieces, work in parallel and never hold the whole table.

This lesson builds a smaller version of that dataset inside your browser (about a million rows, 700 meters for 30 days) and applies each technique. The numbers are small enough for a browser tab, but every technique is the one you'd use at 100 GB.

## Measure first

`memory_usage(deep=True)` reports the bytes each column really uses. Without `deep=True`, pandas doesn't look inside text columns and under-reports them.

```python
import numpy as np
import pandas as pd

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]

def make_readings(meters=700, days=30, seed=1):
    """Synthetic half-hourly smart-meter readings: one row per meter per half hour."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=days * 48, freq="30min")
    hour = (ts.hour + ts.minute / 60).to_numpy()
    profile = 0.12 + 0.1 * np.exp(-((hour - 8) / 1.5) ** 2) + 0.25 * np.exp(-((hour - 18.5) / 2) ** 2)
    kwh = rng.lognormal(0, 0.4, (meters, 1)) * profile * rng.lognormal(0, 0.35, (meters, len(ts)))
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(REGIONS, meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev", "time_of_use"], meters, p=[0.6, 0.15, 0.1, 0.15]), len(ts)),
        "kwh": kwh.ravel().round(3),
    })

df = make_readings()
print(f"{len(df):,} rows")
print(df.head(3))
print((df.memory_usage(deep=True) / 1e6).round(1))
print(f"total: {df.memory_usage(deep=True).sum() / 1e6:.1f} MB")
```

The numeric columns cost exactly 8 bytes a row: `int64`, `float64` and `datetime64` are all 64 bits. The text columns cost more, and how much depends on how pandas stores text. pandas 3 uses PyArrow for its `str` dtype when PyArrow is installed, and plain Python strings (several times bigger) when it isn't, so your browser may print a bigger total than the course's checker did. Either way, the two text columns are the biggest, and each holds one of only a handful of values, repeated a million times.

## Shrink it: dtypes and category

Three changes cut this frame to a fraction of its size:

- **`category`** stores each distinct value once and a small integer code per row. It's ideal for columns with few distinct values (region, tariff, status), and useless for columns where nearly every value differs (names, ids).
- **Smaller integers.** Meter ids up to 2.1 billion fit in `int32` (4 bytes). Counts below 32,767 fit in `int16`.
- **`float32`** halves the floats, keeping about 7 significant digits: plenty for a meter reading to 3 decimal places, but convert back to `float64` before adding up millions of them.

```python
import numpy as np
import pandas as pd

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]

def make_readings(meters=700, days=30, seed=1):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=days * 48, freq="30min")
    hour = (ts.hour + ts.minute / 60).to_numpy()
    profile = 0.12 + 0.1 * np.exp(-((hour - 8) / 1.5) ** 2) + 0.25 * np.exp(-((hour - 18.5) / 2) ** 2)
    kwh = rng.lognormal(0, 0.4, (meters, 1)) * profile * rng.lognormal(0, 0.35, (meters, len(ts)))
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(REGIONS, meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev", "time_of_use"], meters, p=[0.6, 0.15, 0.1, 0.15]), len(ts)),
        "kwh": kwh.ravel().round(3),
    })

df = make_readings()
small = df.astype({"meter_id": "int32", "region": "category", "tariff": "category", "kwh": "float32"})

before, after = df.memory_usage(deep=True).sum(), small.memory_usage(deep=True).sum()
print(f"{before / 1e6:.1f} MB -> {after / 1e6:.1f} MB ({after / before:.0%} of the original)")
print(small.dtypes)
print(small["region"].cat.categories.tolist())

# float32 is fine for storage; add up in float64
print(f"{df['kwh'].sum():.3f}  {small['kwh'].sum():.3f}  {small['kwh'].astype('float64').sum():.3f}")
```

On the course's checker the frame drops to about a third of its size. Two cautions. A `category` column behaves differently in `groupby`: pass `observed=True` so groups for categories with no rows aren't added. And `pd.to_numeric(s, downcast="integer")` will pick the smallest type that fits *today's* data, which can overflow when tomorrow's data is bigger, so choose types from what the column can hold, not from one sample.

### Nullable types

A NumPy integer column can't hold a missing value, so a single blank turns a whole column of integers into floats (`3` becomes `3.0`). pandas' **nullable** dtypes, written with a capital letter, keep the integers and mark the gaps as `<NA>`:

```python
import pandas as pd

years = pd.read_csv("data/customers.csv")["birth_year"]
print(years.dtype, years.head(3).tolist())

years = pd.read_csv("data/customers.csv", dtype={"birth_year": "Int64"})["birth_year"]
print(years.dtype, years.head(3).tolist(), years.isna().sum(), "missing")
```

`Int64`, `Int32`, `Float64` and `boolean` all work this way. Use them when "missing" must stay distinct from a number.

## Load less: usecols and dtype

The cheapest data is data you never load. `read_csv` can skip columns (`usecols`) and set each column's type as it parses (`dtype`), so the large version never exists in memory:

```python
from pathlib import Path
import numpy as np
import pandas as pd

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]

def make_readings(meters=700, days=30, seed=1):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=days * 48, freq="30min")
    hour = (ts.hour + ts.minute / 60).to_numpy()
    profile = 0.12 + 0.1 * np.exp(-((hour - 8) / 1.5) ** 2) + 0.25 * np.exp(-((hour - 18.5) / 2) ** 2)
    kwh = rng.lognormal(0, 0.4, (meters, 1)) * profile * rng.lognormal(0, 0.35, (meters, len(ts)))
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(REGIONS, meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev", "time_of_use"], meters, p=[0.6, 0.15, 0.1, 0.15]), len(ts)),
        "kwh": kwh.ravel().round(3),
    })

csv = Path("readings.csv")
if not csv.exists():                       # writing a million rows takes a few seconds; do it once
    make_readings().to_csv(csv, index=False)
print(f"{csv.stat().st_size / 1e6:.1f} MB on disk")

everything = pd.read_csv(csv)
needed = pd.read_csv(csv, usecols=["region", "kwh"], dtype={"region": "category", "kwh": "float32"})
print(f"all columns: {everything.memory_usage(deep=True).sum() / 1e6:.1f} MB")
print(f"two columns, compact types: {needed.memory_usage(deep=True).sum() / 1e6:.1f} MB")
print(needed.groupby("region", observed=True)["kwh"].mean().round(4).sort_values().tail(3))
```

Notice that `ts` came back from the CSV as text, because CSV has no types: every reader has to guess them again, every time.

## Read in chunks

When even the columns you need don't fit, `chunksize` makes `read_csv` return an iterator of DataFrames, each with that many rows. You process one chunk, keep a small result, and let the chunk go:

```python
from pathlib import Path
import numpy as np
import pandas as pd

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]

def make_readings(meters=700, days=30, seed=1):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=days * 48, freq="30min")
    hour = (ts.hour + ts.minute / 60).to_numpy()
    profile = 0.12 + 0.1 * np.exp(-((hour - 8) / 1.5) ** 2) + 0.25 * np.exp(-((hour - 18.5) / 2) ** 2)
    kwh = rng.lognormal(0, 0.4, (meters, 1)) * profile * rng.lognormal(0, 0.35, (meters, len(ts)))
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(REGIONS, meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev", "time_of_use"], meters, p=[0.6, 0.15, 0.1, 0.15]), len(ts)),
        "kwh": kwh.ravel().round(3),
    })

csv = Path("readings.csv")
if not csv.exists():
    make_readings().to_csv(csv, index=False)

totals = []
for chunk in pd.read_csv(csv, usecols=["tariff", "kwh"], chunksize=300_000):
    totals.append(chunk.groupby("tariff")["kwh"].agg(["sum", "count"]))

combined = pd.concat(totals).groupby(level=0).sum()       # add up the partial sums and counts
print(len(totals), "chunks")
print((combined["sum"] / combined["count"]).round(4).rename("mean kWh per half hour"))
```

The rule for combining chunks: keep quantities that **add up**, and divide at the end. Sums and counts add up, and so do minimums and maximums. Means don't: the mean of chunk means is wrong whenever chunks hold different numbers of rows for a group, which they almost always do:

```python
import pandas as pd

chunk_a = pd.Series([10.0, 10.0, 10.0, 10.0])     # four readings averaging 10
chunk_b = pd.Series([20.0])                        # one reading of 20
print("mean of means:", (chunk_a.mean() + chunk_b.mean()) / 2)
print("true mean:    ", (chunk_a.sum() + chunk_b.sum()) / (len(chunk_a) + len(chunk_b)))
```

A standard deviation can be combined from the count, sum and sum of squares. A median or a distinct count can't be combined exactly from per-chunk results; you need a second pass, an approximate algorithm, or a tool that does it for you, which is where DuckDB comes in.

## Parquet: a better file format

CSV is text: every number is stored as characters and parsed again on every read, there are no types, and to read one column you must read them all. **Parquet** is the standard format for analytical data, and it fixes each of those:

- It's **columnar**: each column is stored separately, so reading two columns out of fifty reads only those two.
- It's **typed**: integers, floats, timestamps and categories come back as they went in.
- It's **compressed**, and repeated values (a region name repeated a million times) compress to almost nothing.
- It's split into **row groups**, each with the minimum and maximum of every column, so a reader can skip row groups that can't match a filter.

```python
from pathlib import Path
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]

def make_readings(meters=700, days=30, seed=1):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=days * 48, freq="30min")
    hour = (ts.hour + ts.minute / 60).to_numpy()
    profile = 0.12 + 0.1 * np.exp(-((hour - 8) / 1.5) ** 2) + 0.25 * np.exp(-((hour - 18.5) / 2) ** 2)
    kwh = rng.lognormal(0, 0.4, (meters, 1)) * profile * rng.lognormal(0, 0.35, (meters, len(ts)))
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(REGIONS, meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev", "time_of_use"], meters, p=[0.6, 0.15, 0.1, 0.15]), len(ts)),
        "kwh": kwh.ravel().round(3),
    })

df = make_readings().sort_values(["ts", "meter_id"])        # sorted by time, so each row group covers a time range
df.to_parquet("readings.parquet", index=False, row_group_size=100_000)
print(f"Parquet: {Path('readings.parquet').stat().st_size / 1e6:.1f} MB")

meta = pq.ParquetFile("readings.parquet").metadata
first = meta.row_group(0).column(1).statistics             # column 1 is ts
print(meta.num_row_groups, "row groups; the first covers", first.min, "to", first.max)

# column pruning: only two columns are read from disk
print(pd.read_parquet("readings.parquet", columns=["tariff", "kwh"]).shape)

# row-group skipping: only row groups whose ts range overlaps the filter are read
last_days = pd.read_parquet("readings.parquet", filters=[("ts", ">=", pd.Timestamp("2025-01-29"))])
print(len(last_days), "rows from the last two days;", last_days["ts"].min())
print(last_days.dtypes)
```

The Parquet file is 1.6 MB against 51.4 MB for the same rows as CSV, and its timestamps come back as timestamps. Sorting by the column you filter on most often (usually time) before writing makes row-group statistics useful: if rows from every day were mixed into every row group, each group's range would cover the whole month and none could be skipped.

### Partitions

For big datasets one file isn't enough. **Partitioning** writes one folder per value of a column, such as `region=Wales/`, and a reader that filters on that column opens only the matching folders:

```python
import shutil
from pathlib import Path
import numpy as np
import pandas as pd

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]

def make_readings(meters=700, days=30, seed=1):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=days * 48, freq="30min")
    hour = (ts.hour + ts.minute / 60).to_numpy()
    profile = 0.12 + 0.1 * np.exp(-((hour - 8) / 1.5) ** 2) + 0.25 * np.exp(-((hour - 18.5) / 2) ** 2)
    kwh = rng.lognormal(0, 0.4, (meters, 1)) * profile * rng.lognormal(0, 0.35, (meters, len(ts)))
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(REGIONS, meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev", "time_of_use"], meters, p=[0.6, 0.15, 0.1, 0.15]), len(ts)),
        "kwh": kwh.ravel().round(3),
    })

shutil.rmtree("readings_by_region", ignore_errors=True)
make_readings().to_parquet("readings_by_region", partition_cols=["region"], index=False)

for folder in sorted(Path("readings_by_region").iterdir())[:3]:
    print(folder.name, [f.name[:12] + "..." for f in folder.iterdir()])

wales = pd.read_parquet("readings_by_region", filters=[("region", "==", "Wales")])
print(len(wales), "rows for Wales; region came back as", wales["region"].dtype)
```

Folder names are URL-encoded, so `North East` becomes `region=North%20East`; readers decode it. This "Hive-style" layout (`column=value` folders) is what Spark, DuckDB, Polars, BigQuery and Athena all understand. Partition by a column you filter on and that has few distinct values: date (often year, month or day) and region are typical. Partitioning by a column with thousands of values creates thousands of tiny files, and opening files then costs more than reading them; aim for files of tens to hundreds of megabytes.

## DuckDB: SQL over files

[SQL for analysis](/learn/data-analysis/sql-for-analysis) introduced DuckDB. Its real strength is querying files directly: it reads Parquet column by column, uses the row-group statistics and partition folders to skip data, runs on all your cores, and can spill to disk when a query needs more memory than it's allowed. The result is a small DataFrame; the data itself is never loaded into pandas.

:::note Big downloads
The first `import duckdb` downloads about 9 MB in the browser and takes 10 to 15 seconds. In the browser DuckDB runs on one thread, so don't read anything into its timings here.
:::

```python
import shutil
import duckdb
import numpy as np
import pandas as pd

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]

def make_readings(meters=700, days=30, seed=1):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=days * 48, freq="30min")
    hour = (ts.hour + ts.minute / 60).to_numpy()
    profile = 0.12 + 0.1 * np.exp(-((hour - 8) / 1.5) ** 2) + 0.25 * np.exp(-((hour - 18.5) / 2) ** 2)
    kwh = rng.lognormal(0, 0.4, (meters, 1)) * profile * rng.lognormal(0, 0.35, (meters, len(ts)))
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(REGIONS, meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev", "time_of_use"], meters, p=[0.6, 0.15, 0.1, 0.15]), len(ts)),
        "kwh": kwh.ravel().round(3),
    })

shutil.rmtree("readings_by_region", ignore_errors=True)
make_readings().to_parquet("readings_by_region", partition_cols=["region"], index=False)

source = "read_parquet('readings_by_region/*/*.parquet', hive_partitioning = true)"
print(duckdb.sql(f"""
SELECT tariff, COUNT(DISTINCT meter_id) AS meters, ROUND(AVG(kwh), 4) AS avg_kwh,
       ROUND(MEDIAN(kwh), 4) AS median_kwh
FROM {source}
WHERE region = 'Scotland'
GROUP BY tariff ORDER BY avg_kwh DESC
"""))

plan = duckdb.sql(f"EXPLAIN SELECT AVG(kwh) FROM {source} WHERE region = 'Scotland'").fetchall()[0][1]
print("\n".join(line for line in plan.splitlines() if "Scanning" in line or "Filters" in line or "kwh" in line))
```

The `EXPLAIN` output shows what DuckDB plans to read: only the `kwh` column, and only one of the nine region folders. The query also computed a median and a distinct count, the two statistics that were awkward to combine across pandas chunks. On a server you'd cap its memory with `SET memory_limit = '4GB'`, and it would spill to a temporary folder rather than crash.

## Polars: lazy DataFrames

**Polars** is a DataFrame library written in Rust, with an API that looks like pandas' cousin. Its **lazy** mode doesn't run anything when you write a step: it builds a query plan, optimises it (pushing filters and column choices down into the file scan, like DuckDB), and runs it when you call `.collect()`.

:::note An even bigger download
Polars is about 18 MB in the browser and can take 15 seconds or more to load the first time.
:::

```python
import numpy as np
import pandas as pd
import polars as pl

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]

def make_readings(meters=700, days=30, seed=1):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=days * 48, freq="30min")
    hour = (ts.hour + ts.minute / 60).to_numpy()
    profile = 0.12 + 0.1 * np.exp(-((hour - 8) / 1.5) ** 2) + 0.25 * np.exp(-((hour - 18.5) / 2) ** 2)
    kwh = rng.lognormal(0, 0.4, (meters, 1)) * profile * rng.lognormal(0, 0.35, (meters, len(ts)))
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(REGIONS, meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev", "time_of_use"], meters, p=[0.6, 0.15, 0.1, 0.15]), len(ts)),
        "kwh": kwh.ravel().round(3),
    })

make_readings().to_parquet("readings.parquet", index=False)

query = (
    pl.scan_parquet("readings.parquet")                       # nothing is read yet
    .filter(pl.col("region") == "Wales")
    .with_columns(peak=pl.col("ts").dt.hour().is_between(16, 18))
    .group_by("tariff", "peak")
    .agg(avg_kwh=pl.col("kwh").mean().round(4), readings=pl.len())
    .sort("tariff", "peak")
)
print(query.explain())       # the plan: note the filter and the column list inside the scan
print(query.collect())       # now it runs
```

In the plan, the region filter (`SELECTION`) and the column list (`PROJECT 4/5 COLUMNS`) sit inside the Parquet scan: Polars worked out that it never needs `meter_id`, and that it can drop other regions' rows as it reads. On your own machine, `query.collect(engine="streaming")` processes the file in batches, for data that doesn't fit in memory.

## Worked case: peak demand at an energy supplier

Network charges for electricity are higher between 16:00 and 19:00, so a supplier wants to know which customers use most at peak and whether its time-of-use tariff, which charges more at peak, actually shifts demand. Here's the analysis as an analyst would run it on the full year: DuckDB over partitioned Parquet, returning only the small summary to pandas.

```python
import shutil
import duckdb
import numpy as np
import pandas as pd

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]

def make_readings(meters=700, days=30, seed=1):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=days * 48, freq="30min")
    hour = (ts.hour + ts.minute / 60).to_numpy()
    profile = 0.12 + 0.1 * np.exp(-((hour - 8) / 1.5) ** 2) + 0.25 * np.exp(-((hour - 18.5) / 2) ** 2)
    kwh = rng.lognormal(0, 0.4, (meters, 1)) * profile * rng.lognormal(0, 0.35, (meters, len(ts)))
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(REGIONS, meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev", "time_of_use"], meters, p=[0.6, 0.15, 0.1, 0.15]), len(ts)),
        "kwh": kwh.ravel().round(3),
    })

shutil.rmtree("readings_by_region", ignore_errors=True)
make_readings().to_parquet("readings_by_region", partition_cols=["region"], index=False)

share = duckdb.sql("""
WITH per_meter AS (
    SELECT meter_id, tariff,
           SUM(kwh) FILTER (WHERE hour(ts) BETWEEN 16 AND 18) / SUM(kwh) AS peak_share,
           SUM(kwh) AS total_kwh
    FROM read_parquet('readings_by_region/*/*.parquet', hive_partitioning = true)
    GROUP BY meter_id, tariff
)
SELECT tariff, COUNT(*) AS meters,
       ROUND(AVG(peak_share), 3) AS avg_peak_share,
       ROUND(AVG(total_kwh), 1) AS avg_kwh_in_month
FROM per_meter GROUP BY tariff ORDER BY tariff
""").df()
print(share)
```

Every tariff shows about the same peak share. That's the honest finding for this synthetic data, which wasn't built with any tariff effect, and it's also what a careful analyst would warn about with real data: customers choose their tariff, so even a real difference wouldn't prove the tariff caused it. Phase 6 covers how to estimate effects like that properly. The engineering point stands either way: the query read a million rows and returned four.

## When pandas is enough

Most datasets are not big. Reach for the techniques above only when you need them:

| Situation | What to use |
| --- | --- |
| Fits comfortably in memory (as a rule of thumb, under a fifth of your RAM once loaded) | pandas, with sensible dtypes |
| Too big, but you only need some columns or rows | `usecols`, `dtype`, Parquet with `columns` and `filters` |
| Too big, and the question is an aggregation or join | DuckDB (SQL) or Polars lazy (DataFrame API) over Parquet |
| Many machines' worth (terabytes), or a team platform | a warehouse (BigQuery, Snowflake) or Spark |

Converting a 2 GB CSV to Parquet once, then working from the Parquet, is often the only change a project needs.

## Common mistakes

- **Reading everything, then filtering.** `pd.read_csv(path)[["a", "b"]]` loads every column first. Filter at the source.
- **Averaging chunk averages**, or computing medians per chunk and averaging them.
- **`category` on high-cardinality columns.** A category of a million distinct ids is bigger than the strings.
- **Downcasting from one sample.** `int16` today overflows next month.
- **Thousands of tiny Parquet files** from partitioning on a fine-grained column, or from writing a file per small batch.
- **Quoting timings from the browser.** It runs DuckDB and Polars on one thread. Benchmark on the machine you'll use.

## How it's done at work

Data teams land raw files in cloud storage (S3, GCS, Azure) and convert them to partitioned Parquet, often managed by a table format such as Delta Lake or Apache Iceberg, which adds schema changes and safe concurrent writes on top. Analysts then query it with DuckDB on a laptop, Polars in a pipeline, or a warehouse for the biggest jobs. Reviewers ask how much data a query scans (warehouses bill by it), whether the partitioning matches the common filters, whether types are explicit rather than guessed from a CSV, and whether the result was checked against a small sample computed the simple way.

## Practice

:::exercise big-shrink Shrink a DataFrame
Complete `shrink(df)` for a smart-meter DataFrame with columns `meter_id` (int64), `ts`, `region`, `tariff` (text) and `kwh` (float64). Return a **new** DataFrame with the same values that uses less than 40% of the original memory, by converting:

- `region` and `tariff` to `category`,
- `meter_id` to `int32`,
- `kwh` to `float32`.

Leave `ts` alone and don't change the input.

@@starter
import pandas as pd

def shrink(df):
    return df.copy()

@@solution
import pandas as pd

def shrink(df):
    return df.astype({"meter_id": "int32", "region": "category", "tariff": "category", "kwh": "float32"})

@@tests
import numpy as np
import pandas as pd

def _frame(meters=120, days=7):
    rng = np.random.default_rng(3)
    ts = pd.date_range("2025-02-01", periods=days * 48, freq="30min")
    return pd.DataFrame({
        "meter_id": np.repeat(np.arange(100001, 100001 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(["London", "Wales", "Scotland", "Midlands"], meters), len(ts)),
        "tariff": np.repeat(rng.choice(["standard", "economy7", "ev"], meters), len(ts)),
        "kwh": rng.lognormal(-1.5, 0.5, meters * len(ts)).round(3),
    })

def test_dtypes():
    """region and tariff are categories; meter_id is int32; kwh is float32"""
    out = shrink(_frame())
    assert isinstance(out["region"].dtype, pd.CategoricalDtype) and isinstance(out["tariff"].dtype, pd.CategoricalDtype)
    assert out["meter_id"].dtype == "int32", out["meter_id"].dtype
    assert out["kwh"].dtype == "float32", out["kwh"].dtype

def test_memory():
    """Uses less than 40% of the original memory"""
    df = _frame()
    ratio = shrink(df).memory_usage(deep=True).sum() / df.memory_usage(deep=True).sum()
    assert ratio < 0.4, f"the result uses {ratio:.0%} of the original"

def test_values_and_input():
    """Values are unchanged and the input isn't modified"""
    df = _frame()
    out = shrink(df)
    assert df["region"].dtype != "category" and df["kwh"].dtype == "float64", "don't change the input"
    assert (out["region"].astype(str).to_numpy() == df["region"].to_numpy()).all()
    assert (out["meter_id"].to_numpy() == df["meter_id"].to_numpy()).all()
    assert np.allclose(out["kwh"].astype("float64"), df["kwh"], atol=1e-6)
    assert (out["ts"] == df["ts"]).all()

@@hint
`df.astype({...})` takes a dictionary of column names and types and returns a new DataFrame.
:::

:::exercise big-chunked-mean Average by chunks
Complete `mean_by_region(path, chunksize)`. The CSV at `path` has (at least) the columns `region` and `kwh`. Read it **in chunks** of `chunksize` rows, loading only those two columns, and return a Series of the mean `kwh` per region, indexed by region in alphabetical order and rounded to 4 decimal places.

Combine the chunks correctly: the result must equal the mean you'd get by loading the whole file at once.

@@starter
import pandas as pd

def mean_by_region(path, chunksize):
    means = []
    for chunk in pd.read_csv(path, chunksize=chunksize):
        means.append(chunk.groupby("region")["kwh"].mean())
    return pd.concat(means).groupby(level=0).mean().round(4)

@@solution
import pandas as pd

def mean_by_region(path, chunksize):
    parts = []
    for chunk in pd.read_csv(path, usecols=["region", "kwh"], chunksize=chunksize):
        parts.append(chunk.groupby("region")["kwh"].agg(["sum", "count"]))
    total = pd.concat(parts).groupby(level=0).sum().sort_index()
    return (total["sum"] / total["count"]).round(4)

@@tests
import numpy as np
import pandas as pd

def _write(path):
    rng = np.random.default_rng(8)
    # Wales is rare early in the file and common later, so chunk means mislead
    regions = np.r_[rng.choice(["London", "Wales"], 3000, p=[0.95, 0.05]), rng.choice(["London", "Wales"], 1000, p=[0.2, 0.8])]
    kwh = np.r_[rng.normal(0.2, 0.05, 3000), rng.normal(0.4, 0.05, 1000)].round(3)
    pd.DataFrame({"meter_id": np.arange(4000), "region": regions, "kwh": kwh, "note": "x"}).to_csv(path, index=False)

def test_matches_full_read():
    """Gives the same means as reading the whole file"""
    _write("chunk_test.csv")
    full = pd.read_csv("chunk_test.csv").groupby("region")["kwh"].mean().round(4)
    got = mean_by_region("chunk_test.csv", 700)
    assert list(got.index) == ["London", "Wales"], list(got.index)
    assert np.allclose(got.to_numpy(), full.to_numpy(), atol=1e-4), f"got {got.to_dict()}, expected {full.to_dict()}"

def test_any_chunk_size():
    """Works for any chunk size, including one bigger than the file"""
    _write("chunk_test.csv")
    full = pd.read_csv("chunk_test.csv").groupby("region")["kwh"].mean().round(4)
    for size in [333, 4000, 10_000]:
        assert np.allclose(mean_by_region("chunk_test.csv", size).to_numpy(), full.to_numpy(), atol=1e-4), size

def test_reads_in_chunks():
    """Reads with chunksize and only the two columns it needs"""
    assert "chunksize" in source and "usecols" in source

@@hint
For each chunk keep `groupby("region")["kwh"].agg(["sum", "count"])`. Concatenate those, `groupby(level=0).sum()`, and divide the summed `sum` by the summed `count`.
:::

:::exercise big-duckdb-peak Peak users with DuckDB
Complete `peak_users(folder, n)`. `folder` holds smart-meter readings as Parquet partitioned by region (`folder/region=London/...`), with columns `meter_id`, `ts`, `tariff` and `kwh` in the files. Using **DuckDB** over the files (`read_parquet(..., hive_partitioning = true)`), return a pandas DataFrame of the `n` meters with the highest **average kWh per reading at peak** (readings whose time is from 16:00 up to 18:30 inclusive, so `hour(ts)` is 16, 17 or 18), with columns:

- `meter_id`
- `region`
- `peak_kwh`: the average, rounded to 4 decimal places

Sort by `peak_kwh` descending, then `meter_id` ascending, with a fresh 0, 1, 2... index.

@@starter
import duckdb
import pandas as pd

def peak_users(folder, n):
    return pd.DataFrame(columns=["meter_id", "region", "peak_kwh"])

@@solution
import duckdb
import pandas as pd

def peak_users(folder, n):
    return duckdb.sql(f"""
        SELECT meter_id, region, ROUND(AVG(kwh), 4) AS peak_kwh
        FROM read_parquet('{folder}/*/*.parquet', hive_partitioning = true)
        WHERE hour(ts) BETWEEN 16 AND 18
        GROUP BY meter_id, region
        ORDER BY peak_kwh DESC, meter_id
        LIMIT {int(n)}
    """).df()

@@tests
import shutil
import numpy as np
import pandas as pd

def _write(folder):
    rng = np.random.default_rng(11)
    meters, ts = 60, pd.date_range("2025-03-01", periods=7 * 48, freq="30min")
    df = pd.DataFrame({
        "meter_id": np.repeat(np.arange(500, 500 + meters), len(ts)),
        "ts": np.tile(ts, meters),
        "region": np.repeat(rng.choice(["London", "Wales", "Scotland"], meters), len(ts)),
        "tariff": "standard",
        "kwh": rng.lognormal(-1.6, 0.6, meters * len(ts)).round(3),
    })
    shutil.rmtree(folder, ignore_errors=True)
    df.to_parquet(folder, partition_cols=["region"], index=False)
    return df

def _expected(df, n):
    peak = df[df["ts"].dt.hour.between(16, 18)]
    out = peak.groupby(["meter_id", "region"], as_index=False)["kwh"].mean()
    out["peak_kwh"] = out.pop("kwh").round(4)
    return out.sort_values(["peak_kwh", "meter_id"], ascending=[False, True]).head(n).reset_index(drop=True)

def test_columns():
    """Returns meter_id, region and peak_kwh"""
    _write("peak_test")
    got = peak_users("peak_test", 5)
    assert list(got.columns) == ["meter_id", "region", "peak_kwh"], list(got.columns)
    assert len(got) == 5 and list(got.index) == list(range(5))

def test_values():
    """The top meters, their regions and their peak averages"""
    df = _write("peak_test")
    got, exp = peak_users("peak_test", 8), _expected(df, 8)
    assert got["meter_id"].tolist() == exp["meter_id"].tolist(), f"got {got['meter_id'].tolist()}"
    assert got["region"].astype(str).tolist() == exp["region"].tolist()
    assert np.allclose(got["peak_kwh"], exp["peak_kwh"], atol=1e-4)

def test_uses_duckdb():
    """Queries the files with DuckDB"""
    assert "duckdb" in source and "read_parquet" in source

@@hint
`duckdb.sql(f"SELECT ... FROM read_parquet('{folder}/*/*.parquet', hive_partitioning = true) WHERE hour(ts) BETWEEN 16 AND 18 GROUP BY meter_id, region ORDER BY ... LIMIT {n}").df()` returns a DataFrame. The region comes from the folder names.
:::

:::quiz big-quiz Check your judgement
? A colleague's 3 GB CSV crashes pandas on a 16 GB laptop, but the analysis only uses 4 of its 60 columns. What's the first thing to try?
- [x] `read_csv` with `usecols` and explicit `dtype`s, then save those columns as Parquet
- [ ] Buy a laptop with more memory
- [ ] Rewrite the analysis in Spark
> Load less first. Most "big data" problems shrink once you stop loading what you don't need.

? You read a file in chunks and want each customer's median order value. Which plan is correct?
- [ ] Take each chunk's median per customer, then average them
- [x] Use a tool that computes the exact median over the whole file, such as DuckDB, or collect each customer's values in a second pass
- [ ] Take each chunk's median per customer and keep the largest
> Medians don't combine across chunks; sums, counts, minimums and maximums do.

? Which column is a poor choice for `category`?
- [ ] `status` with 4 distinct values
- [x] `order_id`, unique on every row
- [ ] `region` with 9 distinct values
> A category stores every distinct value once plus a code per row: with all values distinct, it's bigger than the original.

? A 500 GB events table is partitioned by `user_id`, and queries filter by date. What's wrong?
- [x] Queries can't skip partitions by date, and there are millions of tiny files
- [ ] Nothing: any partition column speeds up every query
- [ ] Parquet can't store dates
> Partition by the column you filter on, with few distinct values: here, date.

? When is plain pandas the right tool?
- [x] When the data fits comfortably in memory once loaded with sensible dtypes
- [ ] Never for more than 10,000 rows
- [ ] Only when the data is already in Parquet
> Most datasets are small. Add DuckDB or Polars when you need them, not by default.
:::

## What's next

[Visualising data with Matplotlib](/learn/data-analysis/visualisation) turns results like these into charts people can read, and [Project: an online shop's orders and deliveries](/learn/data-analysis/project-commerce-and-operations) puts SQL, pandas and charts together on a real business question.
