---
title: Dates, text and automation
summary: Work with dates, times and time zones without the classic bugs, read text in any encoding, find patterns with regular expressions, and automate folder chores safely with pathlib.
minutes: 70
kind: lesson
---

A facilities-management company runs a helpdesk for 200 office buildings. Its contracts promise a reply to every fault report within **two working days**, by 17:00. Three jobs land on the new analyst's desk in her first week:

1. The deadline report is wrong for a few days every spring and autumn, and nobody knows why.
2. The engineers' app writes a log file. Someone needs to know how many requests failed and how slow the slow ones were.
3. A shared folder holds 3,000 scanned documents with names like `Scan 2026-3-4 Invoice ACME Ltd.PDF` and `IMG_0042.jpg`, and it needs tidying into folders by type and date.

Each is a few dozen lines of Python, once you know the tools: `datetime` and `zoneinfo` for dates and times, encodings and the `re` module for text, and `pathlib` for files. This lesson covers all three, with the mistakes that cause problems like number 1.

## Dates and times

The `datetime` module has four types you'll use constantly:

| Type | Holds | Example |
| --- | --- | --- |
| `date` | a calendar day | `date(2026, 3, 27)` |
| `time` | a time of day | `time(17, 0)` |
| `datetime` | a day and a time | `datetime(2026, 3, 27, 17, 0)` |
| `timedelta` | a length of time | `timedelta(days=2, hours=3)` |

```python
from datetime import date, datetime, timedelta

reported = date(2026, 3, 27)
print(reported, reported.strftime("%A"), reported.weekday())    # Monday is 0, Sunday is 6
print(reported + timedelta(days=4))
print(date(2026, 12, 25) - reported)                            # subtracting dates gives a timedelta
print((date(2026, 12, 25) - reported).days, "days to Christmas")

visit = datetime(2026, 3, 27, 9, 30)
print(visit + timedelta(hours=7, minutes=45))
print(visit.date(), visit.time(), visit < datetime(2026, 3, 27, 12, 0))
```

### Parsing and formatting

Text becomes a date by **parsing** and goes back to text by **formatting**. For the international standard format, ISO 8601 (`2026-03-27` and `2026-03-27T09:30:00`), use `fromisoformat` and `isoformat`. For anything else, describe the format with codes: `strptime` ("string parse time") reads, `strftime` ("string format time") writes.

| Code | Means | Example |
| --- | --- | --- |
| `%Y` `%m` `%d` | year, month, day (numbers) | `2026` `03` `27` |
| `%H` `%M` `%S` | hour (24-hour), minute, second | `17` `05` `09` |
| `%a` `%A` | weekday, short and full | `Fri` `Friday` |
| `%b` `%B` | month name, short and full | `Mar` `March` |
| `%z` | UTC offset | `+0100` |

```python
from datetime import datetime

print(datetime.fromisoformat("2026-03-27T09:30:00"))
print(datetime.strptime("27/03/2026 09:30", "%d/%m/%Y %H:%M"))      # a UK-style spreadsheet
print(datetime.strptime("Fri 27 Mar 2026", "%a %d %b %Y").date())
when = datetime(2026, 3, 27, 9, 30)
print(when.strftime("%d %B %Y at %H:%M"), "|", when.isoformat())
```

Is `03/04/2026` the 3rd of April or the 4th of March? In the UK it's April; in the US, March. No program can tell from the text alone. Always find out which format a source uses, write it in your code explicitly, and store dates as ISO 8601, which sorts correctly as text and means the same everywhere.

### Naive and aware times

A `datetime` without a time zone is **naive**: `datetime(2026, 3, 27, 9, 30)` is 09:30 *somewhere*. One with a time zone is **aware**: it marks one exact instant. Python refuses to compare the two, because the answer would be a guess:

```python expect-error
from datetime import datetime, timezone

logged = datetime(2026, 3, 27, 9, 30, tzinfo=timezone.utc)     # aware: 09:30 UTC
deadline = datetime(2026, 3, 27, 17, 0)                         # naive: 17:00 where?
print(logged < deadline)
```

`datetime.now()` returns your computer's local time, naive. `datetime.now(timezone.utc)` returns the current instant, aware. Prefer the second: a naive "now" means something different on your laptop, on a server in Frankfurt and in a container set to UTC.

### Time zones and daylight saving time

For real places, use `zoneinfo`, which knows every region's rules, including **daylight saving time (DST)**. In 2026 UK clocks go forward one hour on 29 March (GMT, UTC+0, becomes BST, UTC+1) and back on 25 October. The US changes on different dates (8 March and 1 November in 2026).

```python
import tzdata    # the time zone database: the browser loads it on demand
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

london, new_york = ZoneInfo("Europe/London"), ZoneInfo("America/New_York")
for day in (27, 30):
    meeting = datetime(2026, 3, day, 9, 0, tzinfo=london)
    print(f"09:00 in London on {day} March is {meeting.astimezone(timezone.utc):%H:%M} UTC "
          f"and {meeting.astimezone(new_york):%H:%M} in New York")
```

The same 09:00 London meeting is at a different UTC time after the clocks change, and for three weeks in March the gap to New York is four hours instead of five. That's bug number 1: the helpdesk report computed "17:00" in UTC, which is 18:00 in London all summer.

`import tzdata` loads the time zone database. On macOS and Linux, Python uses the system's copy and you don't need that line; on Windows, install it with `pip install tzdata` (or `uv add tzdata`). In this course's browser runner, keep the line.

Arithmetic across a DST change has one more trap. Adding `timedelta(days=1)` to an aware time keeps the same **clock time** the next day; and subtracting two times in the same zone compares clock times too. To measure the **real time elapsed**, convert to UTC first:

```python
import tzdata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

london = ZoneInfo("Europe/London")
saturday_noon = datetime(2026, 3, 28, 12, 0, tzinfo=london)
sunday_noon = saturday_noon + timedelta(days=1)          # the clocks go forward overnight

print(sunday_noon, "| offset", sunday_noon.utcoffset())
print("by the clock:", sunday_noon - saturday_noon)
print("really elapsed:", sunday_noon.astimezone(timezone.utc) - saturday_noon.astimezone(timezone.utc))
```

Noon to noon was only 23 hours that weekend. A shift-pay calculation or an "every 24 hours" job that gets this wrong pays an hour too much, or runs twice, twice a year.

The rules professionals follow:

- **Store and compute instants in UTC**, as aware datetimes (or ISO strings with `+00:00`).
- **Convert to local time at the edges**: for display, and for rules that are really about local time ("by 17:00", "working hours").
- **Name zones by region** (`Europe/London`, `Asia/Kolkata`), never by abbreviation (`BST` means British Summer Time and Bangladesh Standard Time).
- **Times that don't exist or happen twice** are real: 01:30 on 29 March 2026 never happened in London, and 01:30 on 25 October happened twice. Avoid scheduling things then.

## Text and encodings

A `str` is a sequence of characters. Files and networks carry **bytes**. An **encoding** is the rule that turns one into the other. UTF-8 can encode every character and is the standard on the web and in modern files; older systems use others, such as Windows-1252 (`cp1252`) from older versions of Excel and Windows tools:

```python
text = "Café, £5"
data = text.encode("utf-8")
print(data, len(text), "characters,", len(data), "bytes")
print(data.decode("utf-8"))
print(data.decode("cp1252"))                   # the right bytes read with the wrong encoding
print("Café, £5".encode("cp1252"))             # the same text in Windows-1252 is different bytes
```

Reading bytes with the wrong encoding gives either **mojibake** (`CafÃ©, Â£5`), silently, or an error:

```python expect-error
legacy = "Zoë paid £5".encode("cp1252")       # bytes from an old Windows export
print(legacy.decode("utf-8"))
```

What to do about it:

- **Always pass `encoding=` when opening text files**, as [Files, CSV, JSON and modules](/learn/python-foundations/files-and-modules) does. Find out what encoding a source really uses; don't guess.
- **Excel's "CSV UTF-8" files start with a byte-order mark (BOM)**, three invisible bytes that end up glued to the first column name (`"\ufeffsku"` instead of `"sku"`). Read them with `encoding="utf-8-sig"`, which removes it.
- **`errors="replace"`** turns undecodable bytes into `�` instead of failing. Use it to *look at* a broken file, not to hide the problem in production.

```python
excel_bytes = b"\xef\xbb\xbfsku,qty\nKT-100,4\n"        # what Excel's "CSV UTF-8" writes
print(excel_bytes.decode("utf-8").splitlines()[0].split(","))
print(excel_bytes.decode("utf-8-sig").splitlines()[0].split(","))
print("Zoë paid £5".encode("cp1252").decode("utf-8", errors="replace"))
```

## Finding patterns: regular expressions

String methods find fixed text. **Regular expressions** (regexes) find *patterns*: "four digits, a dash, two digits", "a word after `ERROR`". The `re` module runs them. The pieces you'll use most:

| Pattern | Matches |
| --- | --- |
| `\d` `\w` `\s` | a digit, a "word" character (letter, digit or `_`), whitespace |
| `.` | any character except a newline |
| `[A-Z]` `[^,]` | one character from a set; one character *not* in a set |
| `*` `+` `?` `{2}` `{1,3}` | repeat: 0 or more, 1 or more, 0 or 1, exactly 2, 1 to 3 |
| `^` `$` | the start and end of the text |
| `(...)` `(?P<name>...)` | a group you can pull out, optionally named |
| `\.` | a literal dot (a backslash removes the special meaning) |

Write patterns as **raw strings**, `r"..."`, so Python leaves the backslashes alone for `re`.

```python
import re

line = "2026-03-27T08:14:03Z POST /api/jobs/5521 503 1840ms"

match = re.search(r"(\d{3}) (\d+)ms$", line)       # search anywhere in the text
print(match.group(0), "|", match.group(1), "|", match.group(2))

pattern = re.compile(r"^(?P<time>\S+) (?P<method>[A-Z]+) (?P<path>\S+) (?P<status>\d{3}) (?P<ms>\d+)ms$")
match = pattern.fullmatch(line)                    # the whole line must fit
print(match.groupdict())
print(pattern.fullmatch("garbage in the log"))     # no match gives None

print(re.findall(r"\d+", "Units 4 and 12, floors 2-3"))
print(re.sub(r"\s+", " ", "too    many \t spaces"))
print(re.sub(r"(\d{4})-(\d{1,2})-(\d{1,2})", r"\3/\2/\1", "due 2026-3-4"))
```

- `re.search` finds the pattern anywhere; `re.fullmatch` requires the whole string to match, which is what you want for **validation**. (`re.match` only anchors at the start, a common source of bugs.)
- A match object's `group(n)` gives the text of group *n*; `groupdict()` gives named groups as a dict. No match returns `None`, so check before using it.
- `re.compile` saves a pattern you use many times, with a name that says what it's for.
- `*` and `+` are **greedy**: they take as much as they can. `<.+>` on `<b>bold</b>` matches the whole thing; `<.+?>` (with `?`, "lazy") matches just `<b>`.

Regexes get unreadable fast. Keep them short, test them on real examples (including bad lines), and don't use them for formats that have proper parsers: HTML, JSON, CSV, email addresses and dates all have better tools.

### Counting the helpdesk's errors

Job number 2: how many requests failed, and how slow were they? Parse each line into a dict, skip the ones that don't fit, then summarise:

```python
import re

LOG = """2026-03-27T08:14:01Z GET /api/jobs 200 85ms
2026-03-27T08:14:03Z POST /api/jobs/5521 503 1840ms
2026-03-27T08:14:04Z GET /api/buildings/17 200 42ms
-- engineer app restarted --
2026-03-27T08:15:10Z GET /api/jobs/5521 404 12ms
2026-03-27T08:15:12Z POST /api/jobs/5521/photos 500 2210ms
2026-03-27T08:15:15Z GET /api/jobs 200 97ms"""

LINE = re.compile(r"(?P<time>\S+) (?P<method>[A-Z]+) (?P<path>\S+) (?P<status>\d{3}) (?P<ms>\d+)ms")

requests, skipped = [], 0
for line in LOG.splitlines():
    match = LINE.fullmatch(line.strip())
    if match is None:
        skipped += 1
        continue
    row = match.groupdict()
    row["status"], row["ms"] = int(row["status"]), int(row["ms"])
    requests.append(row)

errors = [r for r in requests if r["status"] >= 500]
print(len(requests), "requests,", skipped, "line(s) skipped")
print(len(errors), "server errors:", [f"{r['method']} {r['path']} ({r['ms']} ms)" for r in errors])
print("slowest:", max(requests, key=lambda r: r["ms"])["path"])
```

## Automating files with pathlib

[Files, CSV, JSON and modules](/learn/python-foundations/files-and-modules) introduced `Path`. For automation you'll also use `iterdir()` and `glob()` to list files, `rglob()` to search folders inside folders, `stat()` for sizes and dates, `rename()` and `mkdir()`.

The golden rule for any script that moves, renames or deletes files: **plan first, then act**. Work out the full list of changes without touching anything, check it (no two files going to the same place, nothing overwritten), print it for a human to read (a "dry run"), and only then carry it out. A bug in the plan costs nothing; a bug while renaming 3,000 files costs a weekend.

### Worked case: tidying the scanned documents

Job number 3. The scanner and phones have produced names like these, and the team wants invoices filed as `invoices/<year>/<date> <supplier>.pdf`, with everything else left alone for a human to check:

```python
import re
from pathlib import Path

# Build a small demo folder to work on.
inbox = Path("scans_inbox")
inbox.mkdir(exist_ok=True)
for name in ["Scan 2026-3-4 Invoice ACME Ltd.PDF", "scan_2026_03_05_invoice_Brightwell.pdf",
             "Scan 2026-03-04 invoice acme ltd.pdf", "IMG_0042.jpg", "notes.txt"]:
    (inbox / name).write_text("demo", encoding="utf-8")

INVOICE = re.compile(r"scan[ _](\d{4})[-_](\d{1,2})[-_](\d{1,2})[ _]invoice[ _](.+)", re.IGNORECASE)

def target_for(path):
    """Where an invoice scan should go, or None if the name doesn't look like one."""
    match = INVOICE.fullmatch(path.stem)
    if match is None or path.suffix.lower() != ".pdf":
        return None
    year, month, day, supplier = match.groups()
    supplier = re.sub(r"[^a-z0-9]+", "-", supplier.lower()).strip("-")
    return Path("invoices") / year / f"{year}-{int(month):02}-{int(day):02} {supplier}.pdf"

# 1. Plan: (source, destination) pairs, without touching the disk.
plan, taken = [], set()
for path in sorted(inbox.iterdir()):
    target = target_for(path)
    if target is None:
        continue
    candidate, n = target, 2
    while candidate in taken or candidate.exists():          # never overwrite anything
        candidate = target.with_name(f"{target.stem} ({n}){target.suffix}")
        n += 1
    taken.add(candidate)
    plan.append((path, candidate))

# 2. Show the dry run.
for src, dst in plan:
    print(f"{src.name:<42} -> {dst}")

# 3. Act.
for src, dst in plan:
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dst)
print("left in the inbox:", sorted(p.name for p in inbox.iterdir()))
print("filed:", sorted(str(p) for p in Path("invoices").rglob("*.pdf")))
```

Things to notice:

- **One regex handles both naming styles** (spaces or underscores, one- or two-digit months), and `re.IGNORECASE` handles `Invoice` and `invoice`. Names it doesn't recognise are left alone rather than guessed at.
- **The two ACME scans from 4 March would have collided.** The plan noticed and gave the second one ` (2)`. Without that check, `rename` would have silently replaced the first file on macOS and Linux (and failed on Windows).
- **The supplier name is normalised** into a safe file name: lower case, runs of anything else replaced with `-`.
- Run the plan-and-act steps again and nothing happens: the inbox no longer contains matching invoices. (Running the whole cell again recreates the demo scans, and they're filed as ` (3)` and so on beside the first ones: the plan never overwrites.) Automation that's safe to re-run is far less stressful.

## How it's done at work

- **Dates**: UTC everywhere in storage and logs, ISO 8601 in files and APIs, local time only at the edges. Public holidays come from a maintained source (the UK government publishes bank holidays as JSON; the `holidays` package covers many countries), not a hand-typed list that goes stale.
- **Parsing messy dates** at scale is pandas' job (`pd.to_datetime` with an explicit `format=`), which Phase 3 covers.
- **Text**: UTF-8 in and out; agree encodings with whoever sends you files; treat `UnicodeDecodeError` as a question to ask the supplier, not something to suppress.
- **File automation** runs with a dry-run option, logs every change, never deletes (it moves to an archive folder instead), and is tested on a copy of the real folder first. `shutil.move` and `shutil.copy2` handle moves across drives and copying with timestamps.
- **Reviewers look for** naive datetimes, `datetime.now()` without a zone, zone abbreviations, `strftime` formats that differ between the code and the data, regexes without `fullmatch` used for validation, and file scripts that can overwrite.

## Common mistakes

- **Comparing or storing naive datetimes** from different places.
- **Assuming a day is 24 hours**, or that the UK and US change clocks on the same day.
- **Guessing a date format** (`03/04/2026`) instead of knowing it.
- **Opening files without `encoding=`**, then "fixing" the mojibake by hand.
- **`re.match` for validation**, which accepts `"12abc"` for `r"\d+"` because it only checks the start.
- **Renaming without a plan**, so two files collide and one is lost.

## Practice

:::exercise dta-parse-log Parse a log line
The engineers' app writes lines like this:

```text
2026-03-27T08:14:03Z POST /api/jobs/5521 503 1840ms
```

Complete `parse_log_line(line)`. For a valid line, return a dict:

```python static
{"time": datetime(2026, 3, 27, 8, 14, 3, tzinfo=timezone.utc), "method": "POST",
 "path": "/api/jobs/5521", "status": 503, "ms": 1840}
```

- `time` is an **aware** UTC datetime (the `Z` at the end means UTC); `status` and `ms` are ints,
- the method is one or more capital letters, the status exactly three digits,
- surrounding spaces and the trailing newline are ignored,
- for any line that doesn't fit the format exactly, return `None`.

@@starter
import re
from datetime import datetime, timezone

def parse_log_line(line):
    parts = line.split()
    return {"time": parts[0], "method": parts[1], "path": parts[2], "status": parts[3], "ms": parts[4]}

@@solution
import re
from datetime import datetime, timezone

LINE = re.compile(r"(?P<time>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z (?P<method>[A-Z]+) (?P<path>/\S*) (?P<status>\d{3}) (?P<ms>\d+)ms")

def parse_log_line(line):
    match = LINE.fullmatch(line.strip())
    if match is None:
        return None
    row = match.groupdict()
    return {
        "time": datetime.strptime(row["time"], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc),
        "method": row["method"],
        "path": row["path"],
        "status": int(row["status"]),
        "ms": int(row["ms"]),
    }

@@tests
from datetime import datetime, timezone

def test_valid_line():
    """Parses a normal line"""
    got = parse_log_line("2026-03-27T08:14:03Z POST /api/jobs/5521 503 1840ms")
    assert got == {"time": datetime(2026, 3, 27, 8, 14, 3, tzinfo=timezone.utc), "method": "POST",
                   "path": "/api/jobs/5521", "status": 503, "ms": 1840}, f"got {got}"

def test_time_is_aware_utc():
    """The time is aware, in UTC"""
    got = parse_log_line("2026-10-25T01:30:00Z GET /api/jobs 200 85ms\n")
    assert got is not None, "a line with a trailing newline is still valid"
    assert got["time"].utcoffset() is not None, "the time must be aware: add tzinfo=timezone.utc"
    assert got["time"] == datetime(2026, 10, 25, 1, 30, tzinfo=timezone.utc)

def test_bad_lines():
    """Lines that don't fit the format give None"""
    for bad in ["-- engineer app restarted --", "", "2026-03-27T08:14:03Z GET /api/jobs 200",
                "2026-03-27T08:14:03Z get /api/jobs 200 85ms", "2026-03-27T08:14:03Z GET /api/jobs 2000 85ms",
                "2026-03-27T08:14:03Z GET /api/jobs 200 85ms trailing", "2026-03-27 08:14:03 GET /api/jobs 200 85ms"]:
        assert parse_log_line(bad) is None, f"{bad!r} should give None, got {parse_log_line(bad)!r}"

def test_types():
    """status and ms are ints"""
    got = parse_log_line("  2026-03-27T08:15:15Z DELETE /api/photos/9 204 7ms  ")
    assert got is not None and got["status"] == 204 and got["ms"] == 7 and got["method"] == "DELETE"

@@hint
Build one pattern with named groups and use `re.fullmatch` on `line.strip()`. `\d{3}` matches exactly three digits, and `[A-Z]+` one or more capitals.

@@hint
Parse the time with `datetime.strptime(text, "%Y-%m-%dT%H:%M:%S")` (leave the `Z` out of the group), then `.replace(tzinfo=timezone.utc)`.
:::

:::exercise dta-working-days Add working days
Contracts often count **working days**: Monday to Friday, skipping public holidays. Complete `add_working_days(start, days, holidays)`:

- `start` is a `date`, `days` a whole number of working days (0 or more), `holidays` a set of `date`s,
- return the date that is `days` working days **after** `start` (the start day itself doesn't count, even if it's a working day),
- with `days=0`, return `start` unchanged.

For example, from Thursday 2 April 2026 with Good Friday (3 April) and Easter Monday (6 April) as holidays, 2 working days later is Wednesday 8 April.

@@starter
from datetime import date, timedelta

def add_working_days(start, days, holidays):
    return start + timedelta(days=days)

@@solution
from datetime import date, timedelta

def add_working_days(start, days, holidays):
    current = start
    remaining = days
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < 5 and current not in holidays:
            remaining -= 1
    return current

@@tests
from datetime import date

EASTER = {date(2026, 4, 3), date(2026, 4, 6)}

def test_within_a_week():
    """Monday plus 2 working days is Wednesday"""
    assert add_working_days(date(2026, 3, 23), 2, set()) == date(2026, 3, 25)

def test_over_a_weekend():
    """Thursday plus 2 working days is Monday"""
    got = add_working_days(date(2026, 3, 26), 2, set())
    assert got == date(2026, 3, 30), f"got {got}"

def test_from_a_saturday():
    """Saturday plus 1 working day is Monday"""
    assert add_working_days(date(2026, 3, 28), 1, set()) == date(2026, 3, 30)

def test_holidays_skipped():
    """Good Friday and Easter Monday are skipped"""
    got = add_working_days(date(2026, 4, 2), 2, EASTER)
    assert got == date(2026, 4, 8), f"got {got}, expected Wednesday 8 April"

def test_zero_days():
    """0 working days returns the start date"""
    assert add_working_days(date(2026, 4, 3), 0, EASTER) == date(2026, 4, 3)

def test_christmas():
    """Over Christmas 2026 (25 and 28 December are bank holidays)"""
    xmas = {date(2026, 12, 25), date(2026, 12, 28), date(2027, 1, 1)}
    assert add_working_days(date(2026, 12, 23), 3, xmas) == date(2026, 12, 30)

@@hint
Step forward one day at a time with `timedelta(days=1)`, and only count a day when `day.weekday() < 5` and it's not in `holidays`.
:::

:::exercise dta-sla-deadline A deadline in the right time zone
The helpdesk promises a reply by **17:00 UK time** on the working day that is `working_days` working days after the day a fault was reported. Fault reports are timestamped in UTC.

Complete `sla_deadline(reported_utc, working_days, holidays)`:

- `reported_utc` is an aware datetime in UTC,
- first find the **UK date** on which the fault was reported (convert to `ZoneInfo("Europe/London")`: just after midnight UTC in summer is already 1 am the next day in the UK),
- add working days to that date (the function from the previous exercise is provided),
- return 17:00 UK time on that date, **converted back to UTC**, as an aware datetime.

So a fault reported at 14:00 UTC on Thursday 26 March 2026 with 2 working days is due on Monday 30 March at 17:00 UK time, which is **16:00 UTC**, because the clocks went forward in between.

@@starter
import tzdata
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")

def add_working_days(start, days, holidays):
    current = start
    while days > 0:
        current += timedelta(days=1)
        if current.weekday() < 5 and current not in holidays:
            days -= 1
    return current

def sla_deadline(reported_utc, working_days, holidays):
    due_day = add_working_days(reported_utc.date(), working_days, holidays)
    return datetime.combine(due_day, time(17, 0), tzinfo=timezone.utc)

@@solution
import tzdata
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")

def add_working_days(start, days, holidays):
    current = start
    while days > 0:
        current += timedelta(days=1)
        if current.weekday() < 5 and current not in holidays:
            days -= 1
    return current

def sla_deadline(reported_utc, working_days, holidays):
    reported_day = reported_utc.astimezone(UK).date()
    due_day = add_working_days(reported_day, working_days, holidays)
    return datetime.combine(due_day, time(17, 0), tzinfo=UK).astimezone(timezone.utc)

@@tests
import tzdata  # the time zone database (the browser loads it on demand)
from datetime import date, datetime, timezone

def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)

def test_across_the_spring_change():
    """Reported Thu 26 March, 2 working days: Mon 30 March 17:00 BST = 16:00 UTC"""
    got = sla_deadline(utc(2026, 3, 26, 14, 0), 2, set())
    assert got == utc(2026, 3, 30, 16, 0), f"got {got}"

def test_winter():
    """In winter, 17:00 UK time is 17:00 UTC"""
    got = sla_deadline(utc(2026, 10, 23, 9, 0), 1, set())
    assert got == utc(2026, 10, 26, 17, 0), f"got {got}"

def test_reported_date_is_the_uk_date():
    """23:30 UTC on 1 July is 00:30 on 2 July in the UK, so counting starts from 2 July"""
    got = sla_deadline(utc(2026, 7, 1, 23, 30), 1, set())
    assert got == utc(2026, 7, 3, 16, 0), f"got {got}, expected Friday 3 July 17:00 UK time (16:00 UTC)"

def test_bank_holidays():
    """Easter bank holidays are skipped"""
    easter = {date(2026, 4, 3), date(2026, 4, 6)}
    got = sla_deadline(utc(2026, 4, 2, 10, 0), 2, easter)
    assert got == utc(2026, 4, 8, 16, 0), f"got {got}"

def test_returns_aware_utc():
    """The result is aware and in UTC"""
    got = sla_deadline(utc(2026, 1, 12, 9, 0), 2, set())
    assert got.utcoffset() is not None and got.utcoffset().total_seconds() == 0, f"got {got!r}: convert it with .astimezone(timezone.utc)"
    assert got == utc(2026, 1, 14, 17, 0)

@@hint
`reported_utc.astimezone(UK).date()` gives the UK date. `datetime.combine(due_day, time(17, 0), tzinfo=UK)` builds 17:00 UK time on the due day.

@@hint
Finish with `.astimezone(timezone.utc)`. Don't build 17:00 with `tzinfo=timezone.utc`: that's 18:00 in the UK all summer.
:::

:::exercise dta-tidy-plan Plan a folder tidy-up
A design agency's download folder is a mess. Complete `plan_tidy(names, existing)`, which **plans** a tidy-up without touching the disk. `names` is a list of file names in the folder; `existing` is a set of paths (strings like `"images/logo.png"`) that already exist in the destination folders.

Return a list of `(name, destination)` pairs, in the order of `names`:

- the folder comes from the extension, compared in lower case: `.jpg .jpeg .png .gif .heic` go to `images`, `.pdf .docx .txt` to `documents`, `.xlsx .csv` to `spreadsheets`, anything else (including no extension) to `other`,
- the destination is `folder/name` with the **extension in lower case** (`Logo.PNG` becomes `images/Logo.png`),
- skip hidden files (names starting with `.`): they get no pair at all,
- never plan two files to the same destination, and never plan onto one in `existing`: add ` (2)`, ` (3)` and so on before the extension until the destination is free (`images/logo (2).png`).

`PurePosixPath(name).suffix` and `.stem` split a name for you without touching the disk.

@@starter
from pathlib import PurePosixPath

FOLDERS = {
    ".jpg": "images", ".jpeg": "images", ".png": "images", ".gif": "images", ".heic": "images",
    ".pdf": "documents", ".docx": "documents", ".txt": "documents",
    ".xlsx": "spreadsheets", ".csv": "spreadsheets",
}

def plan_tidy(names, existing):
    plan = []
    for name in names:
        path = PurePosixPath(name)
        plan.append((name, f"{FOLDERS[path.suffix]}/{name}"))
    return plan

@@solution
from pathlib import PurePosixPath

FOLDERS = {
    ".jpg": "images", ".jpeg": "images", ".png": "images", ".gif": "images", ".heic": "images",
    ".pdf": "documents", ".docx": "documents", ".txt": "documents",
    ".xlsx": "spreadsheets", ".csv": "spreadsheets",
}

def plan_tidy(names, existing):
    plan = []
    taken = set(existing)
    for name in names:
        if name.startswith("."):
            continue
        path = PurePosixPath(name)
        suffix = path.suffix.lower()
        folder = FOLDERS.get(suffix, "other")
        destination = f"{folder}/{path.stem}{suffix}"
        n = 2
        while destination in taken:
            destination = f"{folder}/{path.stem} ({n}){suffix}"
            n += 1
        taken.add(destination)
        plan.append((name, destination))
    return plan

@@tests
def test_sorts_by_type():
    """Files go to the folder for their type"""
    got = plan_tidy(["brief.pdf", "photo.jpg", "budget.xlsx", "song.mp3"], set())
    assert got == [("brief.pdf", "documents/brief.pdf"), ("photo.jpg", "images/photo.jpg"),
                   ("budget.xlsx", "spreadsheets/budget.xlsx"), ("song.mp3", "other/song.mp3")], f"got {got}"

def test_extension_case():
    """Extensions are matched and written in lower case"""
    assert plan_tidy(["Logo.PNG", "Report.Docx"], set()) == [("Logo.PNG", "images/Logo.png"), ("Report.Docx", "documents/Report.docx")]

def test_no_extension_and_hidden():
    """No extension goes to other; hidden files are skipped"""
    assert plan_tidy(["README", ".DS_Store", "notes.txt"], set()) == [("README", "other/README"), ("notes.txt", "documents/notes.txt")]

def test_collision_within_the_plan():
    """Three files that all become logo.png get distinct destinations"""
    got = plan_tidy(["logo.png", "logo.PNG", "logo.Png"], set())
    assert [d for _, d in got] == ["images/logo.png", "images/logo (2).png", "images/logo (3).png"], f"got {got}"

def test_collision_with_existing():
    """Existing files are never overwritten"""
    got = plan_tidy(["invoice.pdf"], {"documents/invoice.pdf", "documents/invoice (2).pdf"})
    assert got == [("invoice.pdf", "documents/invoice (3).pdf")], f"got {got}"

def test_does_not_touch_disk():
    """It plans only: nothing is created or moved"""
    import os
    before = sorted(os.listdir("."))
    plan_tidy(["photo.jpg"], set())
    assert sorted(os.listdir(".")) == before

@@hint
Keep a set `taken`, starting as a copy of `existing`. For each file, build the destination, and while it's in `taken` try `f"{folder}/{stem} ({n}){suffix}"` with `n` = 2, 3, ...

@@hint
`FOLDERS.get(suffix, "other")` handles unknown extensions, including `""` for a name with none.
:::

:::quiz dates-text-quiz Quick check
? A server in Frankfurt and a laptop in London both run `datetime.now()` and store the results. What's the problem?
- [x] The values are naive local times from different zones, so comparing them is wrong by an hour
- [ ] Nothing: `now()` is always UTC
- [ ] `datetime.now()` is too slow for servers
> Use `datetime.now(timezone.utc)` and store aware UTC times; convert to local time only for display.

? A care home pays night shifts from 20:00 to 08:00. Which night needs special care in the UK in 2026?
- [x] 24-25 October and 28-29 March, when the shift is 13 and 11 hours long
- [ ] None: a shift is always 12 hours
- [ ] Only 31 December
> On DST nights the clock time and the real time elapsed differ. Compute durations in UTC.

? A supplier's file shows `ZoÃ« Ã–zil` in your output. What's most likely going on?
- [ ] The names are misspelt in the source
- [x] UTF-8 bytes are being decoded with a different encoding such as cp1252
- [ ] Python can't handle accents
> That pattern of `Ã` followed by another character is UTF-8 read as Windows-1252. Open the file with `encoding="utf-8"`.

? Which call checks that a whole string is a valid five-digit order number?
- [ ] `re.search(r"\d{5}", text)`
- [ ] `re.match(r"\d{5}", text)`
- [x] `re.fullmatch(r"\d{5}", text)`
> `search` finds five digits anywhere; `match` only anchors the start, so `"123456"` and `"12345abc"` pass.

? Your script renames 3,000 files. What's the safest structure?
- [ ] Rename each file as soon as you've worked out its new name
- [x] Build the whole plan first, check it for collisions, show it as a dry run, then apply it
- [ ] Delete the folder and recreate the files
> Planning first makes mistakes cheap, and a dry run lets a person check before anything changes.
:::

## What's next

You now have the full Phase 1 toolkit. [Project: a betting maths toolkit](/learn/python-foundations/project-betting-toolkit) puts it to work in a larger program, with an optional second project that reconciles a company's invoices against its bank statement.
