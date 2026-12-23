---
title: Time series with pandas
summary: Date indexes, resampling, returns, rolling windows, lags, time zones and clock changes, irregular events, and how to build features and targets that never peek at the future.
minutes: 75
kind: lesson
---

Prices, match results, sales, sensor readings: much of the world's data is ordered in time. Time series need special care, both for the tools you use and for one rule you must never break: **a feature for time t may only use information available before time t.**

## A date index

Setting the dates as the index unlocks time-based selection and resampling:

```python
import pandas as pd

fx = pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"], index_col="Date")
print(fx.head())
print(fx.index.min(), "to", fx.index.max(), f"({len(fx)} trading days)")
print(fx.loc["2024-03"].head(3))                 # all of March 2024
print(fx.loc["2023-12-20":"2024-01-05", "Close"])   # a date range (inclusive)
```

## Resampling: changing the frequency

`resample` groups by time period, like `groupby` for dates:

```python
import pandas as pd

fx = pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"], index_col="Date")
monthly = fx["Close"].resample("ME").last()            # month-end closing price
print(monthly.tail(3))

weekly = fx.resample("W").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"})
print(weekly.tail(3))                                  # daily bars to weekly bars

sales = pd.read_csv("data/sales.csv", parse_dates=["Date"])
sales["Revenue"] = sales["Units"] * sales["UnitPrice"]
print(sales.set_index("Date")["Revenue"].resample("QE").sum().round(0))    # quarterly revenue
```

Common frequency codes: `D` day, `W` week, `ME` month end, `QE` quarter end, `YE` year end, `h` hour.

## Returns

In finance you model **returns** (percentage changes), not prices. Prices wander; returns are much better behaved:

```python
import numpy as np
import pandas as pd

fx = pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"], index_col="Date")
fx["Return"] = fx["Close"].pct_change()               # (today / yesterday) - 1
fx["LogReturn"] = np.log(fx["Close"]).diff()           # log returns add up over time
print(fx[["Close", "Return", "LogReturn"]].head())
print(f"Average daily return {fx['Return'].mean():.5%}, daily volatility {fx['Return'].std():.3%}")
print(f"Annualised volatility: {fx['Return'].std() * np.sqrt(252):.1%}")
```

The first row of each is `NaN`: there's no previous day to compare with.

## shift: looking back

`shift(1)` moves values down one row, so each row sees the **previous** value. It's the key to building features safely:

```python
import pandas as pd

s = pd.DataFrame({"Close": [1.10, 1.12, 1.11, 1.15, 1.14]})
s["Yesterday"] = s["Close"].shift(1)
s["Tomorrow"] = s["Close"].shift(-1)      # the future: a TARGET, never a feature
s["Change"] = s["Close"].diff()
print(s)
```

## Rolling windows

`rolling(n)` calculates statistics over a moving window of the last `n` rows:

```python
import pandas as pd

fx = pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"], index_col="Date")
fx["Return"] = fx["Close"].pct_change()
fx["SMA50"] = fx["Close"].rolling(50).mean()                 # 50-day moving average
fx["Vol20"] = fx["Return"].rolling(20).std()                 # 20-day volatility
fx["High20"] = fx["High"].rolling(20).max()
fx["Expanding"] = fx["Return"].expanding().mean()            # average of everything so far
print(fx[["Close", "SMA50", "Vol20", "High20"]].dropna().head())
```

Note that a rolling window **includes the current row**. Whether that's leakage depends on *when* you'd use the feature: a 50-day average including today's close is fine for a decision made after today's close, but not for a prediction made this morning. The safe default for ML features is to `shift(1)` first.

## The golden rule: no peeking

Suppose you want to predict whether tomorrow's return is positive. Here's a feature that looks brilliant and is completely useless:

```python
import pandas as pd

fx = pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"], index_col="Date")
fx["Return"] = fx["Close"].pct_change()
next_return = fx["Return"].shift(-1)
fx["Target"] = (next_return > 0).astype(int).where(next_return.notna())   # did the NEXT day go up?
print(fx["Target"].tail(3))                                   # the last day has no next day: no label

leaky = fx["Return"].rolling(3, center=True).mean()           # centred window: uses tomorrow!
honest = fx["Return"].shift(1).rolling(3).mean()              # only uses the past

labelled = fx["Target"].notna()
for name, feature in [("leaky", leaky), ("honest", honest)]:
    prediction = (feature > 0).astype(int)
    accuracy = (prediction[labelled] == fx.loc[labelled, "Target"]).mean()
    print(f"{name}: accuracy {accuracy:.1%}")
```

Look at the target first. The last day has no next day, so its target is **unknown**, and it stays missing (`NaN`). Writing `(next_return > 0).astype(int)` alone would quietly turn that unknown into 0, "the price went down", inventing a label for a day that hasn't happened. One wrong row out of thousands barely moves an accuracy figure, but in a live system the last row is the one you're predicting today, and in a monthly dataset it's one of only a few dozen. Keep targets missing where they're unknown, and drop those rows before training.

As for the features: the leaky one "predicts" far better than chance because it contains tomorrow's return. The honest one is around 50%, which is what you'd expect for a random-walk price. In real projects leakage is rarely this obvious, and it's the most common reason a model that looks great in testing loses money in reality. Phase 6 is largely about avoiding it.

## Team form: rolling features per group

For football, a team's recent form is a classic feature, and the prediction projects in Phases 5 and 6 build on this recipe. The data has one row per *match*, but form belongs to a *team*, so first make one row per team per match (as in [Grouping, joining and reshaping](/learn/data-analysis/groupby-merge-reshape)), then compute rolling statistics **within each team**, shifted so a match never sees its own result:

```python
import pandas as pd

df = pd.read_csv("data/matches.csv", parse_dates=["Date"])
df["MatchId"] = df.index

home = pd.DataFrame({"MatchId": df["MatchId"], "Season": df["Season"], "Date": df["Date"], "Team": df["HomeTeam"],
                     "GF": df["FTHG"], "GA": df["FTAG"]})
away = pd.DataFrame({"MatchId": df["MatchId"], "Season": df["Season"], "Date": df["Date"], "Team": df["AwayTeam"],
                     "GF": df["FTAG"], "GA": df["FTHG"]})
long = pd.concat([home, away]).sort_values(["Team", "Date"]).reset_index(drop=True)
long["Points"] = (long["GF"] > long["GA"]) * 3 + (long["GF"] == long["GA"]) * 1

# average points over the previous 5 matches of the same season, NOT including this one
last5 = lambda s: s.shift(1).rolling(5, min_periods=3).mean()
long["Form5"] = long.groupby(["Team", "Season"])["Points"].transform(last5)
long["Form5_carried"] = long.groupby("Team")["Points"].transform(last5)       # ignores the summer break

ashford = long[long["Team"] == "Ashford City"]
print(ashford.head(5)[["Season", "Date", "Points", "Form5", "Form5_carried"]])
print(ashford[ashford["Date"].between("2023-04-01", "2023-09-01")][["Season", "Date", "Points", "Form5", "Form5_carried"]])
```

`min_periods=3` means "give a value once at least 3 previous matches exist", otherwise `NaN`.

Look at the start of the 2023-24 season. Grouping by team alone (`Form5_carried`) gives the first match of August a "form" made of the last matches of April, three and a half months and a summer of transfers earlier: Ashford City start 2023-24 with a carried-over form of 0.4 points a game from a bad April, then win their first three matches. Grouping by team **and season** resets the window, so a team has no form until it has played three matches. Neither is wrong, but it's a modelling decision, and you should make it on purpose: carrying form over is reasonable for a stable squad and misleading after a big summer. (A common compromise is to carry it over but give old matches less weight.) The rest of this lesson resets each season.

Now attach each side's form to the match rows:

```python
import pandas as pd

df = pd.read_csv("data/matches.csv", parse_dates=["Date"])
df["MatchId"] = df.index
home = pd.DataFrame({"MatchId": df["MatchId"], "Season": df["Season"], "Date": df["Date"], "Team": df["HomeTeam"], "GF": df["FTHG"], "GA": df["FTAG"], "Side": "Home"})
away = pd.DataFrame({"MatchId": df["MatchId"], "Season": df["Season"], "Date": df["Date"], "Team": df["AwayTeam"], "GF": df["FTAG"], "GA": df["FTHG"], "Side": "Away"})
long = pd.concat([home, away]).sort_values(["Team", "Date"])
long["Points"] = (long["GF"] > long["GA"]) * 3 + (long["GF"] == long["GA"]) * 1
long["Form5"] = long.groupby(["Team", "Season"])["Points"].transform(lambda s: s.shift(1).rolling(5, min_periods=3).mean())

form = long.pivot(index="MatchId", columns="Side", values="Form5").add_suffix("Form5")
matches = df.join(form)
matches["FormDiff"] = matches["HomeForm5"] - matches["AwayForm5"]
print(matches[["Date", "HomeTeam", "AwayTeam", "HomeForm5", "AwayForm5", "FTR"]].dropna().head())

print(matches.groupby(pd.cut(matches["FormDiff"], [-3, -1, 0, 1, 3]), observed=True)["FTR"]
      .value_counts(normalize=True).unstack().round(2))
```

The last table shows how results depend on the form difference, and the honest reading is: hardly at all. Home teams in much better form won 46% of the time, against 44% for home teams in much worse form, and with a few hundred matches per row a gap that size is well within chance. Five matches is a noisy measure of a team, so form on its own is a weak feature. That's a useful result, not a failure: you built a feature without leaking the future and found out how much it's worth. Phase 6 builds team ratings from every past match, which do much better.


## Time zones and clock changes

Everything so far used **naive** timestamps: dates and times with no time zone. That's fine for daily prices or a shop's local sales, but it breaks as soon as data crosses a clock change, comes from several countries, or has to line up with another system's events.

`data/ed_visits.csv` holds a year of arrivals at a (fictional) hospital emergency department in 2024. Each arrival time carries its UTC offset: `+00:00` in winter (GMT) and `+01:00` in summer (BST). Parse it with `utc=True`, which turns every time into one unambiguous instant, then convert to UK time for reporting:

```python
import pandas as pd

ed = pd.read_csv("data/ed_visits.csv")
print(ed["arrival_time"].iloc[[0, 4000]].tolist())

try:
    pd.to_datetime(ed["arrival_time"])
except ValueError as err:
    print("ValueError:", err)

utc = pd.to_datetime(ed["arrival_time"], utc=True)
local = utc.dt.tz_convert("Europe/London")
print(utc.dtype, "->", local.dtype)

# the night the clocks went back: 01:00-01:59 happened twice
autumn = ed[ed["arrival_time"].str.startswith("2024-10-27T01")]
print(autumn["arrival_time"].tolist())
print("sorted by wall clock:", sorted(autumn["arrival_time"].str[11:19]))
print("sorted in time:", utc[autumn.index].sort_values().dt.tz_convert("Europe/London").dt.strftime("%H:%M:%S %Z").tolist())
```

pandas refuses to parse mixed offsets into one naive column, because there's no correct answer. With `utc=True` it works, and the autumn night shows why it matters: the arrival at 01:18 GMT came *after* the one at 01:22 BST, 56 minutes later. Sort those by wall-clock time and you'd get the order wrong; compute a wait from them and you'd be an hour out.

Store and compute in UTC; convert to local time only to report or group by "local hour" and "local day". The clock changes make local days uneven, and pandas handles that when you resample a time-zone-aware index:

```python
import pandas as pd

ed = pd.read_csv("data/ed_visits.csv")
local = pd.to_datetime(ed["arrival_time"], utc=True).dt.tz_convert("Europe/London")

hours = pd.date_range("2024-03-31", "2024-04-01", freq="h", tz="Europe/London", inclusive="left")
print(len(hours), "hours on 31 March;", len(pd.date_range("2024-10-27", "2024-10-28", freq="h", tz="Europe/London", inclusive="left")), "on 27 October")

arrivals = pd.Series(1, index=local).sort_index()
print(arrivals.resample("D").size().loc["2024-03-30":"2024-04-01"])

try:
    pd.Timestamp("2024-10-27 01:30").tz_localize("Europe/London")
except ValueError as err:
    print("ValueError:", err)
try:
    local.iloc[0] < pd.Timestamp("2024-06-01")
except TypeError as err:
    print("TypeError:", err)
```

Three traps show up here:

- **Ambiguous and missing local times.** 01:30 on 27 October happened twice, and 01:30 on 31 March never happened. Attaching a zone to a naive local time (`tz_localize`) raises an error unless you say what to do (`ambiguous=`, `nonexistent=`). Rounding a local time with `.dt.floor("h")` can hit the same error; round in UTC, then convert.
- **Naive versus aware.** You can't compare a zone-aware timestamp with a naive one. Give the naive one a zone, or convert both to UTC.
- **Per-day averages.** A "per hour" rate on a 23-hour or 25-hour day needs the real number of hours, not 24.

Databases have the same split: Postgres's `timestamptz` stores an instant, `timestamp` a naive wall-clock time. The shop's order times in this phase are naive UK times, which is fine for a daily sales report but would be off by an hour for anything that lines up with another system's timestamps across a clock change.

## Irregular events: counts per period

Prices arrive once a day, but many series are **events** at irregular times: hospital arrivals, website clicks, machine faults. To model or chart them, turn them into a regular series of counts. `resample(...).size()` does it, and includes periods with no events as 0:

```python
import pandas as pd

ed = pd.read_csv("data/ed_visits.csv")
local = pd.to_datetime(ed["arrival_time"], utc=True).dt.tz_convert("Europe/London")
arrivals = pd.Series(1, index=local).sort_index()

hourly = arrivals.resample("h").size()
print(len(hourly), "hours;", (hourly == 0).sum(), "with no arrivals")
print(hourly.loc["2024-01-01 00:00":"2024-01-01 05:00"])

profile = hourly.groupby(hourly.index.hour).mean()             # average arrivals by local hour of day
print(profile.round(2).iloc[[3, 9, 11, 15, 21]])

daily = arrivals.resample("D").size()
by_weekday = daily.groupby(daily.index.day_name()).mean().sort_values(ascending=False)
print(by_weekday.round(1))
```

Hospitals staff by exactly these profiles: arrivals rise through the morning, stay high until the evening and fall overnight, and Mondays are the busiest day. `asfreq("h")` is the other tool, for series that already have one value per period but some periods missing: it inserts the missing timestamps (as `NaN`, or a `fill_value`) without aggregating anything. Use `resample` to aggregate events and `asfreq` to regularise a series that's already aggregated.

## Practice

:::exercise ts-weekly Weekly revenue
Complete `weekly_revenue(sales)`. `sales` has `Date` (real dates), `Units` and `UnitPrice`. Return a Series of total revenue (`Units * UnitPrice`) per week using `resample("W")`, rounded to 2 decimals.

@@starter
import pandas as pd

def weekly_revenue(sales):
    return pd.Series(dtype=float)

@@solution
import pandas as pd

def weekly_revenue(sales):
    revenue = (sales["Units"] * sales["UnitPrice"]).groupby(sales["Date"]).sum()
    return revenue.resample("W").sum().round(2)

@@tests
import pandas as pd

def test_weekly():
    """Weekly totals match"""
    sales = pd.read_csv("data/sales.csv", parse_dates=["Date"])
    got = weekly_revenue(sales)
    exp = sales.assign(R=sales["Units"] * sales["UnitPrice"]).set_index("Date")["R"].resample("W").sum().round(2)
    assert len(got) == len(exp), f"expected {len(exp)} weeks, got {len(got)}"
    assert (got.values == exp.values).all()
    assert isinstance(got.index, pd.DatetimeIndex)
:::

:::exercise ts-features Price features
Complete `add_features(fx)` for a DataFrame with a date index and a `Close` column. Return a copy with:

- `Return`: daily percentage change of `Close`
- `Vol20`: rolling 20-day standard deviation of `Return`
- `SMA50`: rolling 50-day mean of `Close`
- `AboveSMA`: `True` when **yesterday's** close was above **yesterday's** `SMA50` (shift both by 1), else `False`
- `Target`: `1` if the **next** day's return is positive, `0` if it isn't, and missing (`NaN`) on the last day, which has no next day

@@starter
import pandas as pd

def add_features(fx):
    fx = fx.copy()
    return fx

@@solution
import pandas as pd

def add_features(fx):
    fx = fx.copy()
    fx["Return"] = fx["Close"].pct_change()
    fx["Vol20"] = fx["Return"].rolling(20).std()
    fx["SMA50"] = fx["Close"].rolling(50).mean()
    fx["AboveSMA"] = fx["Close"].shift(1) > fx["SMA50"].shift(1)
    next_return = fx["Return"].shift(-1)
    fx["Target"] = (next_return > 0).astype(int).where(next_return.notna())
    return fx

@@tests
import pandas as pd
import numpy as np

def load():
    return pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"], index_col="Date")

def test_return_vol_sma():
    """Return, Vol20 and SMA50"""
    fx = load()
    out = add_features(fx)
    r = fx["Close"].pct_change()
    assert np.allclose(out["Return"].dropna(), r.dropna())
    assert np.allclose(out["Vol20"].dropna(), r.rolling(20).std().dropna())
    assert np.allclose(out["SMA50"].dropna(), fx["Close"].rolling(50).mean().dropna())

def test_above_sma_uses_yesterday():
    """AboveSMA only uses yesterday's values"""
    fx = load()
    out = add_features(fx)
    exp = fx["Close"].shift(1) > fx["Close"].rolling(50).mean().shift(1)
    assert (out["AboveSMA"] == exp).all()

def test_target():
    """Target is whether the next day's return is positive"""
    fx = load()
    out = add_features(fx)
    nxt = fx["Close"].pct_change().shift(-1)
    exp = (nxt > 0).astype(int)
    known = nxt.notna()
    assert (out["Target"][known] == exp[known]).all()

def test_last_target_missing():
    """The last day has no next day, so its Target is missing, not 0"""
    out = add_features(load())
    assert pd.isna(out["Target"].iloc[-1]), "leave the last Target missing: use .where(next_return.notna())"
    assert out["Target"].iloc[:-1].notna().all()
:::

:::exercise ts-form Pre-match form
Complete `previous_points(long, n)`. `long` has one row per team per match, with columns `Team`, `Date` and `Points`. Return a Series (aligned with `long`'s index) giving, for each row, the team's **average points over its previous `n` matches**, not counting the current one. Use `NaN` until the team has played at least one previous match (`min_periods=1`).

Rows may not be sorted, so sort by team and date inside the function, but return values aligned to the original index.

@@starter
import pandas as pd

def previous_points(long, n):
    return long["Points"].rolling(n).mean()

@@solution
import pandas as pd

def previous_points(long, n):
    ordered = long.sort_values(["Team", "Date"])
    result = ordered.groupby("Team")["Points"].transform(lambda s: s.shift(1).rolling(n, min_periods=1).mean())
    return result.reindex(long.index)

@@tests
import pandas as pd
import numpy as np

long = pd.DataFrame({
    "Team":   ["A", "B", "A", "B", "A", "A", "B"],
    "Date":   pd.to_datetime(["2024-01-06", "2024-01-06", "2024-01-13", "2024-01-13", "2024-01-27", "2024-01-20", "2024-01-20"]),
    "Points": [3, 0, 1, 3, 0, 3, 1],
}, index=[10, 11, 12, 13, 14, 15, 16])

def test_values():
    """Averages previous matches only"""
    got = previous_points(long, 2)
    # A's matches by date: 3 (06), 1 (13), 3 (20), 0 (27)
    assert np.isnan(got[10])
    assert got[12] == 3.0
    assert got[15] == 2.0          # mean of 3 and 1
    assert got[14] == 2.0          # mean of 1 and 3 (window of 2)
    # B's: 0 (06), 3 (13), 1 (20)
    assert np.isnan(got[11]) and got[13] == 0.0 and got[16] == 1.5

def test_alignment():
    """Returned values align with the original index"""
    got = previous_points(long, 3)
    assert list(got.index) == list(long.index)

@@hint
Sort a copy by `["Team", "Date"]`, then `groupby("Team")["Points"].transform(lambda s: s.shift(1).rolling(n, min_periods=1).mean())`. Finally `.reindex(long.index)` puts the results back in the original order.
:::

:::exercise ts-local-days Arrivals per local day
Complete `daily_arrivals(arrival_time)`. `arrival_time` is a Series of ISO 8601 strings with UTC offsets, like `"2024-07-01T00:30:00+01:00"`. Return a Series of the number of arrivals on each **UK calendar day** (time zone `"Europe/London"`), indexed by the date as a `"YYYY-MM-DD"` string and sorted by date.

An arrival at `"2024-06-30T23:30:00+00:00"` happened at 00:30 on 1 July in UK time, so it counts for 1 July.

@@starter
import pandas as pd

def daily_arrivals(arrival_time):
    day = arrival_time.str[:10]
    return day.value_counts().sort_index()

@@solution
import pandas as pd

def daily_arrivals(arrival_time):
    local = pd.to_datetime(arrival_time, utc=True).dt.tz_convert("Europe/London")
    return local.dt.strftime("%Y-%m-%d").value_counts().sort_index()

@@tests
import pandas as pd

def test_offsets():
    """Uses each time's offset and UK local time"""
    times = pd.Series(["2024-06-30T23:30:00+00:00", "2024-07-01T00:30:00+01:00", "2024-07-01T22:59:00+00:00", "2024-07-01T23:10:00+00:00"])
    got = daily_arrivals(times)
    assert got.to_dict() == {"2024-07-01": 3, "2024-07-02": 1}, got.to_dict()

def test_winter():
    """In winter UK time equals UTC"""
    got = daily_arrivals(pd.Series(["2024-01-15T23:59:00+00:00", "2024-01-16T00:01:00+00:00"]))
    assert got.to_dict() == {"2024-01-15": 1, "2024-01-16": 1}

def test_real_file():
    """Counts every arrival in the hospital's year"""
    ed = pd.read_csv("data/ed_visits.csv")
    got = daily_arrivals(ed["arrival_time"])
    assert got.sum() == len(ed) and got.index.is_monotonic_increasing
    local = pd.to_datetime(ed["arrival_time"], utc=True).dt.tz_convert("Europe/London")
    assert got["2024-10-27"] == (local.dt.strftime("%Y-%m-%d") == "2024-10-27").sum()

@@hint
`pd.to_datetime(arrival_time, utc=True)` parses mixed offsets into UTC; `.dt.tz_convert("Europe/London")` gives UK time; `.dt.strftime("%Y-%m-%d")` gives the local date as text, ready for `value_counts()`.
:::

:::quiz ts-quiz Quick check
? What does `s.shift(1)` give at each row?
- [x] The previous row's value
- [ ] The next row's value
- [ ] The value plus 1
> Shifting by 1 is how you safely use the past.

? Why is `rolling(3, center=True)` dangerous for a prediction feature?
- [x] A centred window includes future values
- [ ] It's too slow
- [ ] It ignores the current row
> Any feature that includes information from after the prediction time is leakage.

? Which resample code gives month-end values?
- [ ] "M"
- [x] "ME"
- [ ] "MS"
> "ME" is month end and "MS" month start. (Older pandas used "M".)

? You label each day `1` if tomorrow's price rises, else `0`. What should the label be on the last day of the data?
- [ ] 0, because the price didn't rise
- [x] Missing: tomorrow hasn't happened, so the label is unknown
- [ ] 1, to balance the classes
> `(next > 0).astype(int)` turns an unknown into 0. Keep it missing and drop it before training.

? Two hospital arrivals are logged as `01:22+01:00` and `01:18+00:00` on 27 October. Which came first?
- [x] The 01:22 one: it was 00:22 UTC, and the other was 01:18 UTC
- [ ] The 01:18 one, because 01:18 is earlier
- [ ] You can't tell
> Compare instants, not wall-clock times: parse with `utc=True`.

? Why compute rolling form within each team with `groupby("Team")`?
- [x] Otherwise the window would mix rows from different teams
- [ ] groupby makes rolling faster
> Each team's form must only use that team's previous matches.
:::
