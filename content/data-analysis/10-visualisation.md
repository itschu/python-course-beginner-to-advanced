---
title: Visualising data with Matplotlib
summary: Line, bar, histogram and scatter charts, small multiples, uncertainty bands, a before-and-after critique, and the principles of charts that tell the truth.
minutes: 65
kind: lesson
---

A good chart shows in a second what a table hides. You'll use charts to explore data, to check models, and to convince other people. **Matplotlib** is Python's foundational plotting library; pandas and most other plotting tools are built on it.

Charts appear below each code cell. In your own projects, `plt.show()` opens a window (or displays inline in a notebook), and `fig.savefig("chart.png", dpi=150)` saves the image.

## Figures and axes

Always use the "object-oriented" style: create a **figure** (the whole image) and one or more **axes** (the plotting areas), then call methods on the axes:

```python
import matplotlib.pyplot as plt
import pandas as pd

fx = pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"])

fig, ax = plt.subplots(figsize=(8, 3.5))
ax.plot(fx["Date"], fx["Close"], linewidth=1, label="Close")
ax.plot(fx["Date"], fx["Close"].rolling(200).mean(), linewidth=2, label="200-day average")
ax.set_title("Simulated EUR/USD")
ax.set_xlabel("Date")
ax.set_ylabel("Price")
ax.legend()
ax.grid(alpha=0.3)
fig.tight_layout()
plt.show()
```

Every chart needs a title, axis labels (with units) and a legend when there's more than one series.

## Bar charts: comparing categories

```python
import matplotlib.pyplot as plt
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["promised_by", "delivered_at"])
late = (d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])
rates = late.groupby(d["carrier"]).mean().sort_values()

fig, ax = plt.subplots(figsize=(5, 3.5))
bars = ax.bar(rates.index, rates.values, color=["#2563eb", "#9ca3af", "#dc2626"])
ax.bar_label(bars, labels=[f"{v:.0%}" for v in rates.values])
ax.set_ylabel("Share of parcels late or failed")
ax.set_title("Parcelway is late about three times as often")
ax.set_ylim(0, 0.35)
fig.tight_layout()
plt.show()
```

A title that states the finding ("Parcelway is late about three times as often") does more work than one that names the data ("Late rate by carrier"). Sorted horizontal bars work well for long category names:

```python
import matplotlib.pyplot as plt
import pandas as pd

items = pd.read_csv("data/order_items.csv")
products = pd.read_csv("data/products.csv")
items["revenue"] = items["quantity"] * items["unit_price_pence"] - items["discount_pence"]
top = (items.groupby("product_id")["revenue"].sum() / 100).nlargest(12)
top.index = top.index.map(products.set_index("product_id")["product_name"])

fig, ax = plt.subplots(figsize=(6, 4.5))
ax.barh(top.index[::-1], top.values[::-1], color="#2563eb")      # reversed: the biggest at the top
ax.set_xlabel("Revenue, January 2023 to June 2025 (£)")
ax.set_title("The twelve best-selling products")
fig.tight_layout()
plt.show()
```

## Histograms: distributions

```python
import matplotlib.pyplot as plt
import pandas as pd

fx = pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"])
returns = fx["Close"].pct_change().dropna()

fig, ax = plt.subplots(figsize=(6, 3.5))
ax.hist(returns, bins=60, color="#2563eb", alpha=0.8)
ax.axvline(0, color="black", linewidth=1)
ax.set_title("Distribution of daily returns")
ax.set_xlabel("Daily return")
ax.set_ylabel("Number of days")
fig.tight_layout()
plt.show()
```

## Scatter plots: relationships

```python
import matplotlib.pyplot as plt
import pandas as pd

houses = pd.read_csv("data/houses.csv")

fig, ax = plt.subplots(figsize=(6, 4))
points = ax.scatter(houses["size_sqm"], houses["price"] / 1000, c=houses["distance_km"], cmap="viridis", s=12, alpha=0.7)
fig.colorbar(points, ax=ax, label="Distance to centre (km)")
ax.set_xlabel("Size (m²)")
ax.set_ylabel("Price (£ thousands)")
ax.set_title("Bigger and more central homes cost more")
fig.tight_layout()
plt.show()
```

Colour adds a third variable. Scatter plots are how you'll eyeball relationships before modelling them in Phase 5.

## Small multiples

Six lines on one chart become spaghetti. **Small multiples** draw the same chart once per group, in a grid, with the **same axes**, so the eye compares shapes instead of untangling colours. `plt.subplots(rows, cols, sharex=True, sharey=True)` does the alignment:

```python
import matplotlib.pyplot as plt
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d["late"] = (d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])
monthly = d.pivot_table(index=pd.Grouper(key="dispatched_at", freq="MS"), columns="depot", values="late", aggfunc="mean")

fig, axes = plt.subplots(2, 3, figsize=(10, 5), sharex=True, sharey=True)
for ax, depot in zip(axes.flat, sorted(monthly.columns)):
    ax.plot(monthly.index, monthly[depot] * 100, color="#2563eb")
    ax.axvline(pd.Timestamp("2024-09-01"), color="#9ca3af", linestyle="--", linewidth=1)
    ax.set_title(depot)
    ax.grid(alpha=0.3)
for ax in axes[:, 0]:
    ax.set_ylabel("Late or failed (%)")
for ax in axes[1]:
    ax.tick_params(axis="x", labelrotation=45)
fig.suptitle("Every depot peaks before Christmas; the dashed line is the September 2024 carrier change")
fig.tight_layout()
plt.show()
```

Because the y-axes are shared, a taller peak really is a worse month. Let each panel scale itself (`sharey=False`) and every depot looks equally dramatic. Use small multiples whenever you'd otherwise draw more than three or four lines on one chart.

## Showing uncertainty

A rate from 30 parcels is much less certain than a rate from 3,000, but a line chart draws both with the same confident stroke. A **band** shows how far the true value could plausibly be from what you measured. For a proportion $p$ from $n$ cases, an approximate 95% interval is

$$
p \pm 1.96 \sqrt{\frac{p(1-p)}{n}}
$$

which Phase 4 explains (and improves on for small samples). `fill_between` draws the band:

```python
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

d = pd.read_csv("data/deliveries.csv", parse_dates=["dispatched_at", "promised_by", "delivered_at"])
d = d[d["carrier"] == "Parcelway"]
d["late"] = (d["status"] == "failed") | (d["delivered_at"] > d["promised_by"])
weekly = d.set_index("dispatched_at")["late"].resample("W").agg(["mean", "size"])
weekly = weekly[weekly["size"] > 0]
se = np.sqrt(weekly["mean"] * (1 - weekly["mean"]) / weekly["size"])

fig, ax = plt.subplots(figsize=(8, 3.5))
ax.fill_between(weekly.index, (weekly["mean"] - 1.96 * se).clip(0) * 100, (weekly["mean"] + 1.96 * se) * 100,
                color="#dc2626", alpha=0.2, linewidth=0, label="95% interval")
ax.plot(weekly.index, weekly["mean"] * 100, color="#dc2626", linewidth=1.5, label="Weekly late rate")
ax.set_ylabel("Late or failed (%)")
ax.set_title("Parcelway's weekly late rate: early weeks are too small to read much into")
ax.legend(loc="upper left")
fig.tight_layout()
plt.show()
print(weekly["size"].describe().round(0))
```

In its quietest weeks (the early ones) Parcelway carried as few as 7 parcels, and there the band is wide: a jump from 10% to 40% in one week means almost nothing. In its busiest weeks it carried well over 100, the band is narrow, and a change of a few points starts to mean something. Without the band, a reader can't tell those apart.

## Before and after

Here's a chart of the kind that gets made every day, followed by a fixed version. The question: how long do patients in the hospital's emergency department wait to be seen, by triage category (1 is the most urgent, 5 the least)?

```python
import matplotlib.pyplot as plt
import pandas as pd

ed = pd.read_csv("data/ed_visits.csv")
waits = ed.dropna(subset=["triage_category"]).groupby("triage_category")["wait_minutes"]

# BEFORE
mean_wait = waits.mean().sample(frac=1, random_state=3)       # categories in no particular order
fig, ax = plt.subplots(figsize=(5, 3))
ax.bar(mean_wait.index.astype(int).astype(str), mean_wait.values, color=["red", "orange", "yellow", "green", "blue"])
ax.set_ylim(40, mean_wait.max() * 1.05)
ax.set_title("Wait")
plt.show()

# AFTER
summary = waits.describe(percentiles=[0.25, 0.5, 0.75, 0.9])[["25%", "50%", "75%", "90%"]]
cats = summary.index.astype(int).astype(str)
fig, ax = plt.subplots(figsize=(6, 3.5))
ax.bar(cats, summary["90%"], color="#dbeafe", label="90th percentile")
ax.bar(cats, summary["75%"], color="#93c5fd", label="75th percentile")
ax.bar(cats, summary["50%"], color="#2563eb", label="Median")
ax.set_xlabel("Triage category (1 = immediate, 5 = non-urgent)")
ax.set_ylabel("Minutes from arrival to being seen")
ax.set_title("Urgent patients are seen fast; one in ten category 4-5 patients waits nearly 4 hours")
ax.legend()
fig.tight_layout()
plt.show()
print(summary.round(0))
```

What changed, and why:

- **The axis starts at zero.** The "before" chart started at 40 minutes, so category 1 (a median of about a minute) vanished entirely and the other differences looked enormous.
- **Categories are in their natural order**, 1 to 5, so the pattern reads left to right.
- **Medians and percentiles instead of the mean.** Waits are skewed: a few very long waits drag the mean up. The median says what a typical patient experiences, and the 90th percentile what the unlucky ones do, which is what a hospital is judged on.
- **One colour family, meaning something.** The rainbow implied the categories differ in kind; shades of one colour show "more of the same".
- **Labels with units, and a title that states the finding.** "Wait" told the reader nothing.

## Quick plots with pandas

DataFrames and Series have a `.plot()` method that builds Matplotlib charts for you, great for quick exploration:

```python
import matplotlib.pyplot as plt
import pandas as pd

sales = pd.read_csv("data/sales.csv", parse_dates=["Date"])
sales["Revenue"] = sales["Units"] * sales["UnitPrice"]
monthly = sales.pivot_table(index=pd.Grouper(key="Date", freq="ME"), columns="Category", values="Revenue", aggfunc="sum")

ax = monthly.plot(figsize=(8, 3.5), title="Monthly revenue by category", marker="o")
ax.set_ylabel("Revenue (£)")
plt.tight_layout()
plt.show()
```

## Charts that tell the truth

- **Start bar charts at zero.** Bar length encodes the value; a truncated axis exaggerates differences. Line charts can zoom in.
- **Pick the chart for the question:** comparing categories → bar; change over time → line; distribution → histogram; relationship → scatter; many groups → small multiples.
- **Label everything** and put units on axes. Let the title state the finding.
- **Avoid 3D, pie charts with many slices and rainbow colours.** They make values harder to compare, and about one man in twelve can't tell red from green.
- **Show uncertainty** when samples are small or uneven: bands, error bars, or at least the number of cases.

:::tip Other libraries
**seaborn** makes statistical charts with less code (small multiples are one argument: `col="depot"`), and **Plotly** makes interactive charts. Both are worth learning later, and both are built on the same ideas. In this browser runner you can add seaborn with `import micropip; await micropip.install("seaborn")`.
:::

## Practice

These exercises return a Matplotlib figure. The tests inspect it: titles, labels, and the number of lines, bars or bands.

:::exercise viz-line Line chart of a rolling average
Complete `price_chart(fx)`. Create a figure with one axes and plot two lines against the `Date` column: `Close`, and its 50-day rolling mean. Set the title to `"Close and 50-day average"`, the y-axis label to `"Price"`, add a legend, and return the figure.

@@starter
import matplotlib.pyplot as plt

def price_chart(fx):
    fig, ax = plt.subplots()
    return fig

@@solution
import matplotlib.pyplot as plt

def price_chart(fx):
    fig, ax = plt.subplots(figsize=(8, 3.5))
    ax.plot(fx["Date"], fx["Close"], label="Close")
    ax.plot(fx["Date"], fx["Close"].rolling(50).mean(), label="50-day average")
    ax.set_title("Close and 50-day average")
    ax.set_ylabel("Price")
    ax.legend()
    return fig

@@tests
import pandas as pd

def chart():
    return price_chart(pd.read_csv("data/eurusd_daily.csv", parse_dates=["Date"]))

def test_two_lines():
    """Plots two lines"""
    ax = chart().axes[0]
    assert len(ax.get_lines()) == 2, f"found {len(ax.get_lines())} lines"

def test_labels():
    """Title, y label and legend"""
    ax = chart().axes[0]
    assert ax.get_title() == "Close and 50-day average"
    assert ax.get_ylabel() == "Price"
    assert ax.get_legend() is not None, "add a legend with ax.legend()"
:::

:::exercise viz-bar Bar chart of team points
Complete `points_chart(table)`. `table` is a DataFrame indexed by team with a `Pts` column. Draw a **horizontal** bar chart (`ax.barh`) of points, sorted so the team with the most points is at the **top**. Set the x label to `"Points"` and the title to `"League table"`. Return the figure.

@@starter
import matplotlib.pyplot as plt

def points_chart(table):
    fig, ax = plt.subplots()
    return fig

@@solution
import matplotlib.pyplot as plt

def points_chart(table):
    ordered = table["Pts"].sort_values()
    fig, ax = plt.subplots(figsize=(6, 6))
    ax.barh(ordered.index, ordered.values)
    ax.set_xlabel("Points")
    ax.set_title("League table")
    return fig

@@tests
import pandas as pd

TABLE = pd.DataFrame({"Pts": [71, 85, 60, 78]}, index=["Bramley", "Ashford", "Dunmore", "Castleton"])

def test_bars():
    """One horizontal bar per team"""
    ax = points_chart(TABLE).axes[0]
    widths = [p.get_width() for p in ax.patches]
    assert len(widths) == 4, f"found {len(widths)} bars"

def test_order():
    """Most points at the top"""
    ax = points_chart(TABLE).axes[0]
    bars = sorted(ax.patches, key=lambda p: p.get_y())
    assert [p.get_width() for p in bars][-1] == 85, "the top bar should be the highest points"
    assert [p.get_width() for p in bars] == sorted(p.get_width() for p in bars)

def test_labels():
    """Has the title and x label"""
    ax = points_chart(TABLE).axes[0]
    assert ax.get_title() == "League table" and ax.get_xlabel() == "Points"

@@hint
`barh` draws the first item at the bottom. Sort ascending with `sort_values()` so the largest ends up at the top.
:::

:::exercise viz-small-multiples Small multiples of hospital arrivals
Complete `arrivals_by_hour(ed)`. `ed` is the emergency department table. Draw **one panel per arrival mode** (`"ambulance"` and `"walk_in"`), side by side, with a **shared y-axis**. In each panel, plot one line: the number of arrivals in each local hour of the day (0 to 23), using the hour of `arrival_time` in UK time (parse with `utc=True`, then convert to `"Europe/London"`). Title each panel with its arrival mode, label the left panel's y-axis `"Arrivals"`, and return the figure.

@@starter
import matplotlib.pyplot as plt
import pandas as pd

def arrivals_by_hour(ed):
    fig, ax = plt.subplots()
    return fig

@@solution
import matplotlib.pyplot as plt
import pandas as pd

def arrivals_by_hour(ed):
    hour = pd.to_datetime(ed["arrival_time"], utc=True).dt.tz_convert("Europe/London").dt.hour
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2), sharey=True)
    for ax, mode in zip(axes, ["ambulance", "walk_in"]):
        counts = hour[ed["arrival_mode"] == mode].value_counts().reindex(range(24), fill_value=0)
        ax.plot(counts.index, counts.values)
        ax.set_title(mode)
        ax.set_xlabel("Hour of day")
    axes[0].set_ylabel("Arrivals")
    return fig

@@tests
import pandas as pd

def chart():
    return arrivals_by_hour(pd.read_csv("data/ed_visits.csv"))

def test_panels():
    """Two panels titled by arrival mode, sharing the y-axis"""
    fig = chart()
    titles = [ax.get_title() for ax in fig.axes]
    assert titles == ["ambulance", "walk_in"], titles
    assert fig.axes[0].get_ylim() == fig.axes[1].get_ylim(), "share the y-axis: plt.subplots(1, 2, sharey=True)"
    assert fig.axes[0].get_ylabel() == "Arrivals"

def test_lines():
    """Each panel has one line of 24 hourly counts, in local time"""
    ed = pd.read_csv("data/ed_visits.csv")
    hour = pd.to_datetime(ed["arrival_time"], utc=True).dt.tz_convert("Europe/London").dt.hour
    fig = chart()
    for ax, mode in zip(fig.axes, ["ambulance", "walk_in"]):
        lines = ax.get_lines()
        assert len(lines) == 1, f"{mode}: found {len(lines)} lines"
        y = list(lines[0].get_ydata())
        exp = hour[ed["arrival_mode"] == mode].value_counts().reindex(range(24), fill_value=0).tolist()
        assert len(y) == 24 and y == exp, f"{mode}: counts per local hour don't match"

@@hint
Get the local hour once: `pd.to_datetime(ed["arrival_time"], utc=True).dt.tz_convert("Europe/London").dt.hour`. For each mode, `value_counts().reindex(range(24), fill_value=0)` gives 24 counts in hour order.
:::

:::exercise viz-band A rate with an uncertainty band
Complete `rate_chart(weekly)`. `weekly` is a DataFrame indexed by week start date with columns `late` (number of late parcels) and `parcels` (number of parcels). Plot the late **rate** (`late / parcels`) as one line, and a band from `rate - 1.96 * se` to `rate + 1.96 * se` with `fill_between`, where `se = sqrt(rate * (1 - rate) / parcels)`. Clip the band's lower edge at 0. Set the y label to `"Late rate"` and return the figure.

@@starter
import matplotlib.pyplot as plt
import numpy as np

def rate_chart(weekly):
    fig, ax = plt.subplots()
    ax.plot(weekly.index, weekly["late"])
    return fig

@@solution
import matplotlib.pyplot as plt
import numpy as np

def rate_chart(weekly):
    rate = weekly["late"] / weekly["parcels"]
    se = np.sqrt(rate * (1 - rate) / weekly["parcels"])
    fig, ax = plt.subplots(figsize=(8, 3.5))
    ax.fill_between(weekly.index, (rate - 1.96 * se).clip(lower=0), rate + 1.96 * se, alpha=0.25)
    ax.plot(weekly.index, rate)
    ax.set_ylabel("Late rate")
    return fig

@@tests
import numpy as np
import pandas as pd

WEEKLY = pd.DataFrame({"late": [1, 10, 30, 2], "parcels": [4, 100, 120, 50]},
                      index=pd.date_range("2024-01-07", periods=4, freq="W"))

def test_line_is_rate():
    """Plots the rate, not the count"""
    ax = rate_chart(WEEKLY).axes[0]
    lines = ax.get_lines()
    assert len(lines) == 1, f"found {len(lines)} lines"
    assert np.allclose(lines[0].get_ydata(), [0.25, 0.1, 0.25, 0.04])
    assert ax.get_ylabel() == "Late rate"

def test_band():
    """Draws a band with fill_between, wider where there are fewer parcels and never below 0"""
    ax = rate_chart(WEEKLY).axes[0]
    assert len(ax.collections) == 1, "draw the band with ax.fill_between"
    verts = ax.collections[0].get_paths()[0].vertices
    assert verts[:, 1].min() >= 0, "clip the lower edge at 0"
    rate = WEEKLY["late"] / WEEKLY["parcels"]
    upper = rate + 1.96 * np.sqrt(rate * (1 - rate) / WEEKLY["parcels"])
    assert np.isclose(verts[:, 1].max(), upper.max()), "the band's upper edge is rate + 1.96 * se"

@@hint
Compute `rate` and `se` as Series, then `ax.fill_between(weekly.index, (rate - 1.96 * se).clip(lower=0), rate + 1.96 * se, alpha=0.25)` and `ax.plot(weekly.index, rate)`.
:::

:::quiz viz-quiz Quick check
? Which chart best shows how a price changed over time?
- [x] Line chart
- [ ] Pie chart
- [ ] Histogram
> Lines show change over a continuous axis.

? Why should bar charts start at zero?
- [x] Bar length represents the value; a cut-off axis exaggerates differences
- [ ] Matplotlib requires it
> Line charts can zoom in; bars shouldn't.

? You want to compare monthly late rates at six depots. What works best?
- [ ] Six lines on one chart in six colours
- [x] Small multiples: one panel per depot, with shared axes
- [ ] A pie chart per month
> Shared axes keep the panels comparable; separate panels avoid spaghetti.

? Two weeks show late rates of 40% and 12%. The first week had 5 parcels, the second 300. How should a chart show this?
- [x] With an uncertainty band or error bars, so the 40% is visibly unreliable
- [ ] Drop the small week without saying so
- [ ] Plot both the same way: the numbers are the numbers
> A rate from 5 cases is consistent with almost anything. Show it, and show how uncertain it is.

? Hospital waiting times are skewed by a few very long waits. Which summary describes a typical patient best?
- [x] The median, with a high percentile for the long waits
- [ ] The mean
- [ ] The maximum
> Skewed data drags the mean; percentiles describe both the typical and the unlucky.
:::

## What's next

You can now load, clean, reshape, query and chart data. [Project: analyse three football seasons](/learn/data-analysis/project-season-analysis) and [Project: an online shop's orders and deliveries](/learn/data-analysis/project-commerce-and-operations) put it all together.
