---
title: Files, CSV, JSON and modules
summary: Read and write files, load real CSV data, save JSON, and use Python's huge standard library.
minutes: 55
kind: lesson
---

Data lives in files. This lesson connects your Python skills to real data, and introduces the standard library: the thousands of ready-made tools that come with Python.

:::note Files in the browser
Code here runs in your browser, which has its own small, temporary file system. The course datasets live in a `data/` folder, and files you create last until you reload the page. On your own computer, the same code reads and writes real files.
:::

## Writing and reading text files

```python
with open("notes.txt", "w", encoding="utf-8") as f:
    f.write("First line\n")
    f.write("Second line: café, naïve, 東京\n")

with open("notes.txt", encoding="utf-8") as f:
    content = f.read()
print(content)
```

- `open(path, mode)` opens a file. Modes: `"r"` read (the default), `"w"` write (replaces the file!), `"a"` append.
- The `with` block closes the file automatically when the block ends, even if an error happens. Always use `with` for files.
- **Always pass `encoding="utf-8"` for text files.** A file stores bytes, and the encoding says how characters become bytes. Without it, Python uses your operating system's default, which on some Windows setups isn't UTF-8, so the same code reads `café` correctly on one machine and as `cafÃ©` or a `UnicodeDecodeError` on another. [Dates, text and automation](/learn/python-foundations/dates-text-and-automation) shows what goes wrong in detail.

Reading line by line is the usual approach for big files, because it doesn't load everything into memory at once:

```python
with open("notes.txt", "a", encoding="utf-8") as f:
    f.write("Third line\n")

with open("notes.txt", encoding="utf-8") as f:
    for number, line in enumerate(f, start=1):
        print(number, line.strip())     # strip() removes the trailing newline
```

## CSV files

CSV (comma-separated values) is the most common format for tabular data. Here are the first lines of this course's football dataset:

```python
with open("data/matches.csv", encoding="utf-8") as f:
    for _ in range(4):
        print(f.readline().strip())
```

The first line is a **header** with column names. Python's `csv` module handles the details (quoted values with commas inside, and so on). `csv.DictReader` gives you each row as a dictionary keyed by column name:

```python
import csv

with open("data/matches.csv", encoding="utf-8", newline="") as f:
    reader = csv.DictReader(f)
    rows = list(reader)

print(len(rows), "matches")
print(rows[0])
print(rows[0]["HomeTeam"], rows[0]["FTHG"], "-", rows[0]["FTAG"], rows[0]["AwayTeam"])
```

Notice that every value is a **string**, including the goals and odds. You have to convert them yourself:

```python
import csv

home_wins = 0
total_goals = 0
with open("data/matches.csv", encoding="utf-8", newline="") as f:
    rows = list(csv.DictReader(f))

for row in rows:
    total_goals += int(row["FTHG"]) + int(row["FTAG"])
    if row["FTR"] == "H":
        home_wins += 1

print(f"Home win rate: {home_wins / len(rows):.1%}")
print(f"Goals per match: {total_goals / len(rows):.2f}")
```

You've just done real data analysis with nothing but core Python. In Phase 3, pandas will make this a one-liner, and you'll appreciate what it's doing for you.

Notice `newline=""` when opening a CSV file. The csv module handles line endings itself (including line breaks *inside* quoted values, like a multi-line address), and `newline=""` stops Python's own line-ending translation from interfering. Without it, CSVs written on Windows get a blank line after every row. Use it for reading and writing.

Writing a CSV:

```python
import csv

stock_report = [
    {"sku": "KT-100", "name": "Steel kettle, 1.7L", "units": 78},
    {"sku": "MUG-07", "name": "Mug \"Morning\"", "units": 71},
]
with open("stock.csv", "w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=["sku", "name", "units"])
    writer.writeheader()
    writer.writerows(stock_report)

with open("stock.csv", encoding="utf-8") as f:
    print(f.read())
```

The csv module quoted the name containing a comma and doubled the quotes inside the other one, so the file reads back correctly. That's why you shouldn't write CSVs with `",".join(...)`.

## JSON

JSON is the format web APIs speak, and it maps neatly onto Python dicts and lists:

```python
import json

model_config = {"model": "logistic_regression", "features": ["elo_diff", "form"], "C": 0.5}

text = json.dumps(model_config, indent=2)   # Python -> JSON text
print(text)

loaded = json.loads(text)                   # JSON text -> Python
print(loaded["features"][0])

with open("config.json", "w", encoding="utf-8") as f:     # straight to and from files
    json.dump(model_config, f)
with open("config.json", encoding="utf-8") as f:
    print(json.load(f))
```

## Paths with pathlib

File paths are fiddly strings: `/` on macOS and Linux, `\` on Windows, extensions to split off, folders to create. The standard library's `pathlib` turns a path into an object with methods for all of it:

```python
from pathlib import Path

reports = Path("reports") / "2026" / "december"      # / joins path parts on any operating system
reports.mkdir(parents=True, exist_ok=True)           # create it, and its parents, if needed

summary = reports / "summary.txt"
summary.write_text("Orders: 1,204\nReturns: 37\n", encoding="utf-8")
(reports / "orders.csv").write_text("id,total\nORD-1,24.99\n", encoding="utf-8")

print(summary)                                       # reports/2026/december/summary.txt
print(summary.name, "|", summary.stem, "|", summary.suffix, "|", summary.parent)
print(summary.exists(), summary.read_text(encoding="utf-8").splitlines()[0])
print(sorted(p.name for p in reports.iterdir()))     # everything in the folder
print([p.name for p in reports.glob("*.csv")])       # only CSV files
print(summary.with_suffix(".bak").name)
```

`Path` objects work everywhere a file name does, including `open(path)`. Prefer them to building paths with `+` and string slicing.

### Writing a file safely

Opening a file with `"w"` empties it immediately. If your program crashes halfway through writing (or the disk fills up), you're left with half a file and the old version gone. For files that matter, write to a temporary file next to it, then swap it into place with `os.replace`, which replaces the old file in one step:

```python
import os
from pathlib import Path

def write_atomically(path, text):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)          # the old file is replaced in one step

write_atomically("prices.json", '{"KT-100": 2499}')
print(Path("prices.json").read_text(encoding="utf-8"))
```

Anyone reading `prices.json` sees either the complete old version or the complete new one, never half of each.

## Modules and imports

A **module** is a file of Python code. You've already imported a few. There are several styles:

```python
import math                      # use as math.sqrt
from statistics import mean      # use as mean
import datetime as dt            # use a shorter name

print(math.sqrt(2))
print(mean([2, 3, 7]))
print(dt.date(2024, 8, 17).strftime("%A %d %B %Y"))
```

Prefer `import module` or `from module import name`. Avoid `from module import *`, which dumps everything into your namespace and makes it unclear where names came from.

## A tour of the standard library

Python comes "batteries included". A few modules you'll use constantly:

```python
import random
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta

random.seed(42)                              # makes "random" results reproducible
print(random.randint(1, 6), random.choice(["H", "D", "A"]), random.random())

data = [2, 0, 3, 1, 1, 4, 0, 2]
print(statistics.mean(data), statistics.median(data), round(statistics.stdev(data), 3))

print(Counter("HHDAHHA").most_common())

orders = defaultdict(list)                   # a dict that creates missing values
orders["C-104"].append(24.99)
print(dict(orders))

opened = date(2024, 8, 17)
print(opened + timedelta(weeks=1), (date(2025, 5, 25) - opened).days, "days later")
print(date.fromisoformat("2026-03-29").strftime("%A %d %B %Y"))   # parse text into a date, and format it
```

Dates and times have their own lesson, [Dates, text and automation](/learn/python-foundations/dates-text-and-automation), including the time-zone traps.

`random.seed()` matters a lot in ML: setting a seed makes experiments **reproducible**, so you get the same "random" numbers every time.

## Installing packages: pip and PyPI

Beyond the standard library, there are over half a million packages on [PyPI](https://pypi.org/) (the Python Package Index). On your own computer you install them with `pip` in a terminal:

```bash
pip install pandas
```

In Phase 2 you'll learn to do this properly inside a **virtual environment**, so each project has its own packages. In this browser runner, the major data science packages are already installed, and you can add other pure-Python packages with `micropip`.

## Your own modules

Any `.py` file is a module. If you save functions in `betting.py`, another file in the same folder can use `from betting import implied_probability`. You'll organise real projects like this in Phase 2.

## Practice

:::exercise team-goals Goals scored at home
Using `csv.DictReader` on `data/matches.csv` (opened with `encoding="utf-8"` and `newline=""`), complete `home_goals_by_team()` so it returns a dictionary mapping each team to the **total goals it scored at home** across all seasons.

@@starter
import csv

def home_goals_by_team():
    totals = {}
    with open("data/matches.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            pass
    return totals

@@solution
import csv

def home_goals_by_team():
    totals = {}
    with open("data/matches.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            team = row["HomeTeam"]
            totals[team] = totals.get(team, 0) + int(row["FTHG"])
    return totals

@@tests
import csv

def expected():
    out = {}
    with open("data/matches.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out[r["HomeTeam"]] = out.get(r["HomeTeam"], 0) + int(r["FTHG"])
    return out

def test_all_teams():
    """Includes all 20 teams"""
    got = home_goals_by_team()
    assert len(got) == 20, f"expected 20 teams, got {len(got)}"

def test_totals():
    """Totals match the data"""
    got = home_goals_by_team()
    exp = expected()
    wrong = [t for t in exp if got.get(t) != exp[t]]
    assert not wrong, f"wrong totals for: {wrong[:3]}"

def test_ints():
    """Totals are numbers, not strings"""
    assert all(isinstance(v, int) for v in home_goals_by_team().values()), "convert goals with int()"

@@hint
Inside the loop, `row["HomeTeam"]` is the team and `int(row["FTHG"])` the goals. Use the `totals.get(team, 0) + ...` pattern.
:::

:::exercise save-load-json Save and load a job log
A boiler-repair firm keeps its engineers' job log as JSON. Complete two functions:

- `save_jobs(jobs, path)` writes a list of job dictionaries to `path` as JSON, using UTF-8.
- `load_jobs(path)` reads the file back and returns the list. If the file doesn't exist, return an empty list instead of crashing.

@@starter
import json

def save_jobs(jobs, path):
    pass

def load_jobs(path):
    pass

@@solution
import json

def save_jobs(jobs, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(jobs, f)

def load_jobs(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []

@@tests
def test_round_trip():
    """Saved jobs load back unchanged, including accented names"""
    jobs = [{"job": "J-1042", "engineer": "Zoë Brennan", "minutes": 95, "fixed": True}]
    save_jobs(jobs, "jobs_test.json")
    assert load_jobs("jobs_test.json") == jobs

def test_missing_file():
    """A missing file gives an empty list"""
    assert load_jobs("does_not_exist.json") == []

def test_overwrites():
    """Saving again replaces the old contents"""
    save_jobs([{"a": 1}], "jobs_test2.json")
    save_jobs([{"b": 2}], "jobs_test2.json")
    assert load_jobs("jobs_test2.json") == [{"b": 2}]

def test_uses_utf8():
    """Both files are opened with encoding utf-8"""
    assert source.count("utf-8") >= 2 or source.count("utf8") >= 2, 'pass encoding="utf-8" to both open() calls'

@@hint
`json.dump(data, f)` writes; `json.load(f)` reads. Open with `"w"` to write, and pass `encoding="utf-8"` both times.

@@hint
Catch `FileNotFoundError` in `load_jobs`.
:::

:::exercise atomic-write Never leave half a file
A shop's pricing script rewrites `prices.json` every hour, and the website reads it. Complete `write_atomically(path, text)` so that the file at `path` ends up containing `text`, written as UTF-8, **via a temporary file** that is then moved into place with `os.replace`:

- write to a temporary file in the same folder, named `path`'s name plus `".tmp"` (for `prices.json`, `prices.json.tmp`),
- then `os.replace(temporary, path)`,
- if writing fails (for example `text` isn't a string), the original file must be untouched and the temporary file removed, and the error must still be raised.

@@starter
from pathlib import Path

def write_atomically(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

@@solution
import os
from pathlib import Path

def write_atomically(path, text):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with open(temporary, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()

@@tests
import os
from pathlib import Path

def fresh_folder(name):
    folder = Path(name)
    folder.mkdir(exist_ok=True)
    for p in folder.iterdir():
        p.unlink()
    return folder

def test_writes_the_text():
    """The file ends up with the new text, and no .tmp file is left"""
    folder = fresh_folder("atomic_a")
    write_atomically(folder / "prices.json", '{"KT-100": 2499}')
    assert (folder / "prices.json").read_text(encoding="utf-8") == '{"KT-100": 2499}'
    assert sorted(p.name for p in folder.iterdir()) == ["prices.json"], f"files left: {sorted(p.name for p in folder.iterdir())}"

def test_replaces_old_version():
    """An existing file is replaced, and string paths work too"""
    folder = fresh_folder("atomic_b")
    (folder / "prices.json").write_text("old", encoding="utf-8")
    write_atomically(str(folder / "prices.json"), "new: £24.99")
    assert (folder / "prices.json").read_text(encoding="utf-8") == "new: £24.99"

def test_uses_a_temporary_file():
    """It writes prices.json.tmp first and moves it into place"""
    folder = fresh_folder("atomic_c")
    seen = []
    real_replace = os.replace
    def spy(src, dst):
        seen.append((Path(src).name, Path(dst).name))
        return real_replace(src, dst)
    os.replace = spy
    try:
        write_atomically(folder / "prices.json", "{}")
    finally:
        os.replace = real_replace
    assert seen == [("prices.json.tmp", "prices.json")], f"os.replace calls: {seen}"

def test_failure_leaves_the_original():
    """If writing fails, the old file is intact, the .tmp is gone and the error is raised"""
    folder = fresh_folder("atomic_d")
    (folder / "prices.json").write_text("old prices", encoding="utf-8")
    try:
        write_atomically(folder / "prices.json", None)
    except TypeError:
        pass
    else:
        raise AssertionError("writing None should raise TypeError")
    assert (folder / "prices.json").read_text(encoding="utf-8") == "old prices", "the original file was damaged"
    assert not (folder / "prices.json.tmp").exists(), "remove the temporary file when writing fails"

@@hint
`path = Path(path)` then `temporary = path.with_name(path.name + ".tmp")`. Write to `temporary`, then `os.replace(temporary, path)`.

@@hint
Wrap it in `try:` / `finally:` and in the `finally`, delete the temporary file if it still exists (`temporary.exists()`, `temporary.unlink()`). After a successful replace it no longer exists, so nothing is deleted.
:::

:::quiz files-quiz Quick check
? Why use `with open(...) as f:`?
- [x] It closes the file automatically, even if an error happens
- [ ] It's the only way to read a file
- [ ] It makes reading faster
> Forgetting to close files can lose data or leak resources. `with` handles it for you.

? A script reads a customer CSV with `open("customers.csv")` and works on your Mac, but a colleague on Windows sees names like `ZoÃ«`. What's the fix?
- [x] Open the file with `encoding="utf-8"` (and `newline=""` for csv)
- [ ] Use `.title()` on the names
- [ ] Save the file again in Excel
> Without an encoding, Python uses the operating system's default, which can differ between machines.

? Why write to a temporary file and then `os.replace` it into place?
- [ ] It's faster
- [x] Readers never see a half-written file, and a crash leaves the old version intact
- [ ] It avoids needing `with`
> Opening with `"w"` empties the file at once; the swap makes the change all-or-nothing.

? What type is `row["FTHG"]` when read with `csv.DictReader`?
- [ ] int
- [x] str
- [ ] float
> The csv module gives you text. Convert it with `int()` or `float()`.

? What does opening a file with mode `"w"` do if the file already exists?
- [ ] Adds to the end
- [x] Erases it and starts fresh
- [ ] Raises an error
> Use `"a"` to append.

? Why call `random.seed(42)` in an experiment?
- [ ] To make the numbers more random
- [x] To make the "random" results the same every run, so experiments are reproducible
- [ ] Because 42 gives the best results
> Reproducibility matters a lot in ML: you want to know a change in results came from your change, not from luck.
:::
