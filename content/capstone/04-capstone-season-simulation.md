---
title: "Capstone, part 1: run a season as if it were live"
summary: Simulate operating the system week by week through a whole season - ingest, retrain, predict, pick bets - with no access to the future, then produce the evaluation report a real deployment would have generated.
minutes: 150
kind: project
---

This is the capstone: the whole system, operated the way it would be in real life. Instead of a single backtest, you'll **replay a season one week at a time**. Each week the system:

1. receives last week's results (the pipeline from [Data pipelines and data quality](/learn/capstone/data-pipelines)),
2. **retrains** the goal model on everything known so far,
3. **predicts** this week's fixtures, blends them with the market, and picks value bets,
4. **logs** everything, exactly as the API in Phase 8 logs predictions.

At the end, you'll produce the report the system would have generated, and judge it honestly. Running a season "as if live" rules out any accidental use of the future, which is the most common way a backtest flatters a model.

### Which season is the test?

Be precise about what each season has already been used for, because a test season stops being a test once you've looked at it:

| Season | Status | Why |
| --- | --- | --- |
| 2022-23 | Training history only | The goal model's first season of data |
| 2023-24 | Already seen | Phase 6 chose the blend weight (0.4) on it |
| 2024-25 | Already seen | Phase 6 compared time decays on it, and many lessons scored strategies on it, including the backtests that shaped the betting rules |
| 2025-26 | The test | In `data/matches_2025_26.csv`. Only the Phase 6 project has touched it, once, with monthly refits |

So 2025-26 is the honest test, with one caveat you should write down: the Phase 6 project has already reported how the monthly-refit version of this strategy did on it (it lost). This part asks a narrower question, whether operating the system **weekly** changes that answer, and you fix the rules before running it. The data files keep the seasons apart, so you'll join them with `pd.concat`, as every cell below does.

## Step 1: Weekly batches

:::exercise cap-weeks Split a season into weeks
Write `weekly_batches(season)`. `season` is a DataFrame of matches with a datetime `Date` column. Return a list of DataFrames, one per calendar week (Monday to Sunday; `season["Date"].dt.to_period("W-SUN")` gives each match's week), in date order, each keeping the original columns and index.

@@starter
import pandas as pd

def weekly_batches(season):
    return [season]

@@solution
import pandas as pd

def weekly_batches(season):
    week = season["Date"].dt.to_period("W-SUN")
    return [batch for _, batch in season.groupby(week, sort=True)]

@@tests
import pandas as pd

def load():
    return pd.read_csv("data/matches_2025_26.csv", parse_dates=["Date"])

def test_count_and_coverage():
    """38 weeks, together exactly the season"""
    season = load()
    weeks = weekly_batches(season)
    assert len(weeks) == 38
    assert sum(len(w) for w in weeks) == len(season)
    assert pd.concat(weeks).index.sort_values().equals(season.index.sort_values())

def test_each_batch_is_one_week_in_order():
    """Within a Monday-Sunday week, and in date order"""
    weeks = weekly_batches(load())
    for w in weeks:
        assert w["Date"].dt.to_period("W-SUN").nunique() == 1
    starts = [w["Date"].min() for w in weeks]
    assert starts == sorted(starts)
:::

## Step 2: Fast outcome probabilities

The system will compute probabilities for hundreds of matches each time it runs, so it's worth vectorising the Poisson score grid you've used since Phase 6.

:::exercise cap-probs Vectorised outcome probabilities
Write `outcome_probs(lam_home, lam_away, max_goals=10)` that takes arrays of expected goals and returns an array of shape `(n, 3)` with the probabilities of an **away win, draw and home win** for each match, with no Python loop over matches. Build each match's `(max_goals + 1) × (max_goals + 1)` grid of independent Poisson probabilities (`scipy.stats.poisson.pmf` broadcasts over arrays), normalise each grid to sum to 1, then add up the right cells.

@@starter
import numpy as np
from scipy import stats

def outcome_probs(lam_home, lam_away, max_goals=10):
    return np.zeros((len(lam_home), 3))

@@solution
import numpy as np
from scipy import stats

def outcome_probs(lam_home, lam_away, max_goals=10):
    g = np.arange(max_goals + 1)
    ph = stats.poisson.pmf(g[None, :], np.asarray(lam_home, dtype=float)[:, None])
    pa = stats.poisson.pmf(g[None, :], np.asarray(lam_away, dtype=float)[:, None])
    grid = ph[:, :, None] * pa[:, None, :]                    # grid[m, i, j] = P(home i, away j)
    grid /= grid.sum(axis=(1, 2), keepdims=True)
    home = np.tril(np.ones((max_goals + 1, max_goals + 1)), -1)
    away = np.triu(np.ones((max_goals + 1, max_goals + 1)), 1)
    return np.column_stack([(grid * away).sum(axis=(1, 2)), np.trace(grid, axis1=1, axis2=2), (grid * home).sum(axis=(1, 2))])

@@tests
import numpy as np
from scipy import stats

def reference(lh, la):
    g = np.arange(11)
    m = np.outer(stats.poisson(lh).pmf(g), stats.poisson(la).pmf(g))
    m /= m.sum()
    return [np.triu(m, 1).sum(), np.trace(m), np.tril(m, -1).sum()]

def test_matches_loop_version():
    """Same as the per-match calculation"""
    lh, la = np.array([1.4, 2.4, 0.8]), np.array([1.05, 1.16, 1.9])
    out = outcome_probs(lh, la)
    assert out.shape == (3, 3)
    assert np.allclose(out, [reference(a, b) for a, b in zip(lh, la)])
    assert np.allclose(out.sum(axis=1), 1)

def test_symmetry():
    """Equal teams: home and away win equally likely"""
    out = outcome_probs([1.3], [1.3])
    assert np.isclose(out[0, 0], out[0, 2])

def test_many_matches_at_once():
    """Handles thousands of matches in one call, each row correct"""
    rng = np.random.default_rng(0)
    lh, la = rng.uniform(0.5, 3, 5000), rng.uniform(0.5, 3, 5000)
    out = outcome_probs(lh, la)
    assert out.shape == (5000, 3)
    for i in [0, 1234, 4999]:
        assert np.allclose(out[i], reference(lh[i], la[i]))
:::

## Step 3: The weekly loop, with no peeking

The heart of the simulation: for each week, hand the model **only** the matches played before that week, and record its predictions. The tests use a spy model that checks it never sees the future.

:::exercise cap-simulate Simulate the season
Write `simulate(matches, season_name, predict)`. `matches` holds every season, already joined. For each week of the season `season_name` (use your `weekly_batches` logic), call `predict(history, fixtures)`, where `history` is every row of `matches` dated **strictly before the week's first match** and `fixtures` is that week's matches. `predict` returns an array of shape `(len(fixtures), 3)` with columns A, D, H. Return a DataFrame of all the season's matches (original columns and index) plus columns `pA`, `pD` and `pH`, in date order.

@@starter
import numpy as np
import pandas as pd

def simulate(matches, season_name, predict):
    season = matches[matches["Season"] == season_name]
    probs = predict(matches, season)
    return season.assign(pA=probs[:, 0], pD=probs[:, 1], pH=probs[:, 2])

@@solution
import numpy as np
import pandas as pd

def simulate(matches, season_name, predict):
    season = matches[matches["Season"] == season_name]
    parts = []
    for _, fixtures in season.groupby(season["Date"].dt.to_period("W-SUN"), sort=True):
        history = matches[matches["Date"] < fixtures["Date"].min()]
        probs = np.asarray(predict(history, fixtures))
        parts.append(fixtures.assign(pA=probs[:, 0], pD=probs[:, 1], pH=probs[:, 2]))
    return pd.concat(parts).sort_values("Date", kind="stable")

@@tests
import numpy as np
import pandas as pd

def load():
    return pd.concat([pd.read_csv("data/matches.csv", parse_dates=["Date"]),
                      pd.read_csv("data/matches_2025_26.csv", parse_dates=["Date"])], ignore_index=True)

def test_never_sees_the_future():
    """Each call gets only matches before that week; one call per week"""
    matches = load()
    calls = []
    def spy(history, fixtures):
        assert history["Date"].max() < fixtures["Date"].min(), "the model saw a match from this week or later"
        calls.append((len(history), len(fixtures)))
        return np.tile([0.3, 0.25, 0.45], (len(fixtures), 1))
    log = simulate(matches, "2025-26", spy)
    assert len(calls) == 38
    assert calls[0][0] == (matches["Season"] < "2025-26").sum()
    assert [c[0] for c in calls] == sorted(c[0] for c in calls)
    assert len(log) == 380 and {"pA", "pD", "pH"} <= set(log.columns)

def test_predictions_line_up():
    """Each row gets its own prediction"""
    matches = load()
    def by_goals(history, fixtures):
        home = (fixtures["HomeTeam"] == "Fairhaven FC").to_numpy().astype(float)
        return np.column_stack([1 - home, np.zeros(len(fixtures)), home])
    log = simulate(matches, "2025-26", by_goals)
    assert (log.loc[log["HomeTeam"] == "Fairhaven FC", "pH"] == 1).all()
    assert (log.loc[log["HomeTeam"] != "Fairhaven FC", "pA"] == 1).all()
    assert log["Date"].is_monotonic_increasing
:::

## Step 4: Run it and write the report

Now the real thing: the time-weighted Poisson model, retrained every week, blended with the market (weight 0.4, chosen on 2023-24 in Phase 6), with the market's margin removed by the power method and the same value-bet rules as the Phase 6 project: EV above 2%, odds at most 5.0, one flat unit per bet. Write those rules down before you run the cell. They were chosen after earlier lessons had looked at 2023-24 and 2024-25, so only 2025-26 can test them.

The cell replays both 2024-25 (for comparison) and 2025-26, so it fits 76 models; give it a few seconds in the browser.

```python
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats
from scipy.optimize import brentq
from sklearn.linear_model import PoissonRegressor
from sklearn.metrics import log_loss

LABELS = ["A", "D", "H"]
matches = pd.concat([pd.read_csv("data/matches.csv", parse_dates=["Date"]),
                     pd.read_csv("data/matches_2025_26.csv", parse_dates=["Date"])], ignore_index=True)
TEAMS = sorted(matches["HomeTeam"].unique())
INDEX = {t: i for i, t in enumerate(TEAMS)}

def design(df):
    n, T = len(df), len(TEAMS)
    h, a, r = df["HomeTeam"].map(INDEX).to_numpy(), df["AwayTeam"].map(INDEX).to_numpy(), np.arange(len(df))
    X_home, X_away = np.zeros((n, 2 * T + 1)), np.zeros((n, 2 * T + 1))
    X_home[r, h] = 1; X_home[r, T + a] = 1; X_home[:, -1] = 1
    X_away[r, a] = 1; X_away[r, T + h] = 1
    return X_home, X_away

def outcome_probs(lam_home, lam_away, max_goals=10):
    g = np.arange(max_goals + 1)
    grid = stats.poisson.pmf(g[None, :], lam_home[:, None])[:, :, None] * stats.poisson.pmf(g[None, :], lam_away[:, None])[:, None, :]
    grid /= grid.sum(axis=(1, 2), keepdims=True)
    away, home = np.triu(np.ones((11, 11)), 1), np.tril(np.ones((11, 11)), -1)
    return np.column_stack([(grid * away).sum(axis=(1, 2)), np.trace(grid, axis1=1, axis2=2), (grid * home).sum(axis=(1, 2))])

def poisson_predict(history, fixtures, decay=0.004):
    X_home, X_away = design(history)
    w = np.exp(-decay * (fixtures["Date"].min() - history["Date"]).dt.days.to_numpy())
    model = PoissonRegressor(alpha=1e-3, max_iter=1000).fit(
        np.vstack([X_home, X_away]), np.concatenate([history["FTHG"], history["FTAG"]]), sample_weight=np.concatenate([w, w]))
    f_home, f_away = design(fixtures)
    return outcome_probs(model.predict(f_home), model.predict(f_away))

def simulate(matches, season_name, predict):
    season = matches[matches["Season"] == season_name]
    parts = []
    for _, fixtures in season.groupby(season["Date"].dt.to_period("W-SUN"), sort=True):
        probs = predict(matches[matches["Date"] < fixtures["Date"].min()], fixtures)
        parts.append(fixtures.assign(pA=probs[:, 0], pD=probs[:, 1], pH=probs[:, 2]))
    return pd.concat(parts)

def market_probs(odds):
    """Margin removed by the power method, as in the Phase 6 project."""
    return np.array([imp ** brentq(lambda k: (imp ** k).sum() - 1, 0.5, 3.0) for imp in 1 / odds])

def report(log):
    odds = log[["AvgA", "AvgD", "AvgH"]].to_numpy()
    market = market_probs(odds)
    model = log[["pA", "pD", "pH"]].to_numpy()
    blend = 0.4 * model + 0.6 * market
    rows, outcome = np.arange(len(log)), log["FTR"].map({"A": 0, "D": 1, "H": 2}).to_numpy()
    losses = {name: -np.log(p[rows, outcome]) for name, p in [("goal model", model), ("market", market), ("blend", blend)]}
    # Value bets: EV above 2%, odds at most 5.0, one flat unit per bet
    ev = np.where(odds <= 5.0, blend * odds - 1, -np.inf)
    pick = ev.argmax(axis=1)
    bet = ev[rows, pick] > 0.02
    taken_odds = odds[bet, pick[bet]]
    won = outcome[bet] == pick[bet]
    profit = np.where(won, taken_odds - 1, -1.0)
    bankroll = 100 + np.cumsum(profit)
    peak = np.maximum.accumulate(np.concatenate([[100], bankroll]))[1:]
    rng = np.random.default_rng(0)
    null_roi = ((rng.random((10_000, bet.sum())) < market[bet, pick[bet]]) * taken_odds - 1).mean(axis=1)
    return {"losses": losses, "blend": blend, "market": market, "bet": bet, "profit": profit, "bankroll": bankroll,
            "drawdown": (1 - bankroll / peak).max(), "p_luck": np.mean(null_roi >= profit.mean())}

results = {}
for season, role in [("2024-25", "already seen"), ("2025-26", "the test")]:
    log = simulate(matches, season, poisson_predict)
    r = results[season] = report(log) | {"log": log}
    print(f"{season} ({role})")
    print("  log loss: " + ", ".join(f"{name} {loss.mean():.4f}" for name, loss in r["losses"].items()))
    print(f"  value bets: {r['bet'].sum()} bets, ROI {r['profit'].mean():+.3f}, profit {r['profit'].sum():+.1f} units, "
          f"max drawdown {r['drawdown']:.1%}, luck test p = {r['p_luck']:.2f}")

# How sure can we be about 2025-26? Paired bootstrap against the market, and a plain bootstrap of ROI
test = results["2025-26"]
resample = np.random.default_rng(1).integers(0, 380, (5000, 380))
for name in ["goal model", "blend"]:
    diff = test["losses"][name] - test["losses"]["market"]
    low, high = np.percentile(diff[resample].mean(axis=1), [2.5, 97.5])
    print(f"2025-26 {name} minus market: {diff.mean():+.4f} (95% CI {low:+.4f} to {high:+.4f})")
n_bets = len(test["profit"])
roi_boot = test["profit"][np.random.default_rng(2).integers(0, n_bets, (5000, n_bets))].mean(axis=1)
print(f"2025-26 ROI 95% CI: {np.percentile(roi_boot, 2.5):+.3f} to {np.percentile(roi_boot, 97.5):+.3f}")

fig, axes = plt.subplots(1, 2, figsize=(11, 4))
log = test["log"]
bins = np.linspace(0.1, 0.8, 8)
for name, p in [("blend", test["blend"][:, 2]), ("market", test["market"][:, 2])]:
    table = pd.DataFrame({"p": p, "y": (log["FTR"] == "H").to_numpy()}).groupby(pd.cut(p, bins), observed=True).agg(
        forecast=("p", "mean"), observed=("y", "mean"), n=("y", "size"))
    table = table[table["n"] >= 15]
    axes[0].plot(table["forecast"], table["observed"], "o-", label=name)
axes[0].plot([0, 1], [0, 1], "--", color="grey")
axes[0].set_title("Calibration: P(home win), 2025-26")
axes[0].set_xlabel("forecast"); axes[0].set_ylabel("observed")
axes[0].legend()
for season, r in results.items():
    axes[1].plot(np.arange(1, len(r["bankroll"]) + 1), r["bankroll"], label=season)
axes[1].axhline(100, color="grey", ls="--")
axes[1].set_title("Flat-stake bankroll")
axes[1].set_xlabel("bet number")
axes[1].legend()
fig.tight_layout()
plt.show()
```

### Reading the report

When we ran it:

| Season | Goal model | Market | Blend | Bets | ROI | Max drawdown | Luck test p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2024-25 (already seen) | 1.0507 | 1.0387 | 1.0377 | 187 | +6.5% | 8.3% | 0.11 |
| 2025-26 (the test) | 1.0701 | 1.0535 | 1.0562 | 138 | −7.8% | 19.6% | 0.61 |

The first three columns are log loss (lower is better). On the season everyone had already looked at, the system looks promising: the blend edges out the market and the bets made 6.5%. On the season nobody had used to make choices, **it lost**: 10.7 units over 138 bets, the blend was *worse* than the market on its own, and a bettor with no edge at all would have done at least this well 61% of the time.

The intervals say how much one season can tell you:

- **Blend minus market, 2025-26:** +0.0027 log loss, 95% interval −0.0047 to +0.0099. Consistent with a tiny edge, with none, and with a small loss.
- **ROI, 2025-26:** a 95% interval of about −29% to +14%. A 138-bet season can't separate a 2% edge from a 5% loss.

So the honest summary is: **no evidence of an edge, and a real loss on the test season.** Three things are worth writing down in any report like this:

1. **The season you've looked at flatters you.** 2024-25 shaped the rules, so of course it looks good. That's the whole reason to keep a test season untouched, and why it only works once. If you now tweak the threshold until 2025-26 looks better, you've used it up.
2. **Small design choices move results more than you'd think.** The Phase 6 project's monthly-refit version of this strategy lost about 2% on 2025-26; refitting weekly, it lost about 8%. Neither number is "the truth": both are noisy estimates of something close to zero.
3. **Never promise a profit from a backtest.** Even a backtest that wins on a clean season is evidence about the past, from one synthetic league, with a bookmaker built to be beatable. Real markets are sharper, prices move, and bookmakers limit accounts that win ([Value betting and backtesting](/learn/applied-ml/value-betting-and-backtesting)).

A negative result, honestly reported, is a good capstone. It shows you can build the system, run it without fooling yourself, and say what the evidence supports.

## Your write-up

Before moving on, write a one-page report as if for a colleague, using the report template in [Presenting your work: portfolio, README and model card](/learn/capstone/presenting-your-work). Include: the question, the data and its limitations, which seasons were already seen and which was the test, the method in a few sentences, the log losses with the interval against the market, the betting results **with** the luck test and the ROI interval, the two charts, and what you'd try next. "No edge found on the test season" is a perfectly good conclusion; "profitable strategy" isn't one this evidence supports.

Ideas for going further (none of them should use 2025-26 to make a choice):

1. Choose the blend weight and the EV threshold by replaying 2023-24 and 2024-25 the same way, and see how much the choice moves between those two seasons. That spread tells you how much a "best" setting is worth.
2. Add the Dixon–Coles correction ([Goal models: Poisson regression and Dixon–Coles](/learn/applied-ml/goal-models), Phase 6) and compare log loss over the seen seasons.
3. Record which week each prediction was made in and monitor rolling log loss against the market, as you'll do in part 2.
4. Measure closing line value instead of profit, as the Phase 6 project suggests: it says far sooner whether you have an edge.
