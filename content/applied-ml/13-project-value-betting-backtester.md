---
title: "Project: a value-betting backtester"
summary: Build a complete, honest betting research pipeline, from margin-free market probabilities and value-bet selection to bankroll simulation, performance reports and a luck test, then run a pre-registered strategy once on a season that no lesson has touched.
minutes: 150
kind: project
---

Time to put Phase 6 together into a tool you can reuse on real data: a **backtester** that takes model probabilities and bookmaker odds, decides which bets to place and how much to stake, and reports whether the result is skill or luck.

You'll build it in four tested pieces:

1. **Market probabilities** with the margin removed.
2. **Bet selection** by expected value, with a cap on the odds.
3. **Bankroll simulation** with any staking rule.
4. **Evaluation**: ROI, drawdown, and a Monte Carlo luck test.

Then you'll run a strategy that's **fixed in advance** on three seasons, and be honest about what each one can tell you:

- **2023-24** was used to choose the strategy's blend weight, so a good result there is expected, not evidence.
- **2024-25** has been scored again and again in this phase's lessons (a near-identical strategy was backtested on it in [Value betting and backtesting](/learn/applied-ml/value-betting-and-backtesting)). It's a useful check, but not a clean test.
- **2025-26** is a fourth season of the same simulated league, in `data/matches_2025_26.csv`, with the goal model's walk-forward predictions in `data/poisson_predictions_2025_26.csv`. No lesson before this one uses it. It's the test, and you run it once.

## Step 1: Margin-free market probabilities

:::exercise proj-market Market probabilities
Write `market_probs(odds, method="power")`. `odds` is an array of shape (n, 3) of decimal odds. Return an (n, 3) array of probabilities that sum to 1 in each row:

- `"proportional"`: divide each row's implied probabilities `1 / odds` by their sum.
- `"power"`: for each row, find `k` with `scipy.optimize.brentq` on the interval `[0.5, 3.0]` such that `sum(implied ** k) == 1`, and return `implied ** k`.

@@starter
import numpy as np
from scipy.optimize import brentq

def market_probs(odds, method="power"):
    return 1 / np.asarray(odds, dtype=float)

@@solution
import numpy as np
from scipy.optimize import brentq

def market_probs(odds, method="power"):
    implied = 1 / np.asarray(odds, dtype=float)
    if method == "proportional":
        return implied / implied.sum(axis=1, keepdims=True)
    rows = []
    for imp in implied:
        k = brentq(lambda k: (imp ** k).sum() - 1, 0.5, 3.0)
        rows.append(imp ** k)
    return np.array(rows)

@@tests
import numpy as np

odds = np.array([[1.30, 5.50, 11.0], [2.40, 3.30, 3.10], [2.05, 3.40, 3.90]])

def test_proportional():
    """Proportional normalisation"""
    p = market_probs(odds, "proportional")
    implied = 1 / odds
    assert p.shape == (3, 3)
    assert np.allclose(p, implied / implied.sum(axis=1, keepdims=True))

def test_power_known_values():
    """Power method matches the worked example and sums to 1"""
    p = market_probs(odds, "power")
    assert np.allclose(p.sum(axis=1), 1)
    assert np.allclose(p[0], [0.7572, 0.1641, 0.0787], atol=1e-4)

def test_power_favours_favourites():
    """The power method gives the favourite more than proportional does"""
    power, prop = market_probs(odds), market_probs(odds, "proportional")
    assert power[0, 0] > prop[0, 0] and power[0, 2] < prop[0, 2]
:::

## Step 2: Choosing the bets

For each match, take the outcome with the highest expected value. Two filters guard against your model's mistakes: a **minimum EV** (a buffer for estimation error) and a **maximum price** (long shots are where models are least reliable and where the bookmaker's margin is biggest).

:::exercise proj-bets Find value bets
Write `find_bets(df, probs, odds, min_ev=0.0, max_odds=None)`. `df` has columns `Date`, `HomeTeam`, `AwayTeam` and `FTR`; `probs` and `odds` are (n, 3) arrays in the order H, D, A.

1. Compute `ev = probs * odds - 1`. If `max_odds` is given, outcomes with odds above it can't be picked.
2. For each match, pick the outcome with the highest EV, and keep the match only if that EV is greater than `min_ev`.
3. Return a DataFrame with one row per bet and columns `Date`, `HomeTeam`, `AwayTeam`, `Pick` (`"H"`, `"D"` or `"A"`), `Odds`, `P` (your probability), `EV` and `Won` (bool), with a fresh 0, 1, 2… index.

@@starter
import numpy as np
import pandas as pd

def find_bets(df, probs, odds, min_ev=0.0, max_odds=None):
    return pd.DataFrame(columns=["Date", "HomeTeam", "AwayTeam", "Pick", "Odds", "P", "EV", "Won"])

@@solution
import numpy as np
import pandas as pd

def find_bets(df, probs, odds, min_ev=0.0, max_odds=None):
    labels = np.array(["H", "D", "A"])
    probs, odds = np.asarray(probs, dtype=float), np.asarray(odds, dtype=float)
    ev = probs * odds - 1
    if max_odds is not None:
        ev = np.where(odds <= max_odds, ev, -np.inf)
    pick = ev.argmax(axis=1)
    best = ev[np.arange(len(ev)), pick]
    rows = np.flatnonzero(best > min_ev)
    j = pick[rows]
    return pd.DataFrame({
        "Date": df["Date"].to_numpy()[rows],
        "HomeTeam": df["HomeTeam"].to_numpy()[rows],
        "AwayTeam": df["AwayTeam"].to_numpy()[rows],
        "Pick": labels[j],
        "Odds": odds[rows, j],
        "P": probs[rows, j],
        "EV": best[rows],
        "Won": df["FTR"].to_numpy()[rows] == labels[j],
    })

@@tests
import numpy as np
import pandas as pd

df = pd.DataFrame({
    "Date": pd.to_datetime(["2024-08-17", "2024-08-17", "2024-08-18", "2024-08-18"]),
    "HomeTeam": ["A", "C", "E", "G"], "AwayTeam": ["B", "D", "F", "H"],
    "FTR": ["H", "D", "H", "H"],
})
probs = np.array([[0.50, 0.30, 0.20], [0.40, 0.35, 0.25], [0.30, 0.25, 0.45], [0.10, 0.20, 0.70]])
odds = np.array([[2.20, 3.40, 4.00], [2.40, 3.10, 3.00], [2.50, 3.60, 2.30], [8.00, 4.50, 1.40]])
# EVs: row 0 -> 0.10, 0.02, -0.20 | row 1 -> -0.04, 0.085, -0.25 | row 2 -> -0.25, -0.10, 0.035 | row 3 -> -0.20, -0.10, -0.02

def test_columns_and_picks():
    """Best outcome per match, losers dropped"""
    bets = find_bets(df, probs, odds)
    assert list(bets.columns) == ["Date", "HomeTeam", "AwayTeam", "Pick", "Odds", "P", "EV", "Won"]
    assert bets["Pick"].tolist() == ["H", "D", "A"]
    assert bets["Won"].tolist() == [True, True, False]
    assert np.allclose(bets["EV"], [0.10, 0.085, 0.035])
    assert bets.index.tolist() == [0, 1, 2]

def test_min_ev():
    """Minimum EV filter"""
    assert find_bets(df, probs, odds, min_ev=0.05)["HomeTeam"].tolist() == ["A", "C"]

def test_max_odds():
    """Outcomes priced above max_odds can't be picked"""
    bets = find_bets(df, probs, odds, max_odds=3.2)
    # row 1's draw (3.10) is still allowed; row 0's home win (2.20) too
    assert bets["Pick"].tolist() == ["H", "D", "A"]
    bets = find_bets(df, probs, odds, max_odds=3.0)
    # row 1 loses its draw; its best remaining EV is negative
    assert bets["HomeTeam"].tolist() == ["A", "E"]
:::

## Step 3: Simulating the bankroll

:::exercise proj-simulate Bankroll simulation
Up to ten matches are played on the same day, and you place all of a day's bets before any of them is settled. Write `simulate(bets, stake_fn, bankroll=100.0, max_daily=None)`. `bets` has columns `Date`, `P`, `Odds` and `Won`, sorted by date. Work through it **one day at a time**:

1. For each of the day's bets, compute `stake = stake_fn(P, Odds, morning)`, where `morning` is the bankroll at the start of that day.
2. If `max_daily` is given and the day's stakes add up to more than `max_daily * morning`, scale every stake that day by the same factor so they add up to exactly that.
3. Settle the day's bets (profit `stake * (Odds - 1)` if `Won`, otherwise `-stake`) and update the bankroll.

Return a copy of `bets` with three new columns: `Stake`, `Profit` and `Bankroll` (the bankroll after that bet's day has been settled, so the same for every bet on a day).

@@starter
import pandas as pd

def simulate(bets, stake_fn, bankroll=100.0, max_daily=None):
    stakes, profits, banks = [], [], []
    for p, odds, won in zip(bets["P"], bets["Odds"], bets["Won"]):
        stake = stake_fn(p, odds, bankroll)
        profit = stake * (odds - 1) if won else -stake
        bankroll += profit
        stakes.append(stake)
        profits.append(profit)
        banks.append(bankroll)
    return bets.assign(Stake=stakes, Profit=profits, Bankroll=banks)

@@solution
import pandas as pd

def simulate(bets, stake_fn, bankroll=100.0, max_daily=None):
    stakes, profits, banks = [], [], []
    for _, day in bets.groupby("Date", sort=True):
        morning = bankroll
        day_stakes = [stake_fn(p, odds, morning) for p, odds in zip(day["P"], day["Odds"])]
        total = sum(day_stakes)
        if max_daily is not None and total > max_daily * morning:
            day_stakes = [stake * max_daily * morning / total for stake in day_stakes]
        for stake, odds, won in zip(day_stakes, day["Odds"], day["Won"]):
            profit = stake * (odds - 1) if won else -stake
            bankroll += profit
            stakes.append(stake)
            profits.append(profit)
        banks.extend([bankroll] * len(day))
    return bets.assign(Stake=stakes, Profit=profits, Bankroll=banks)

@@tests
import numpy as np
import pandas as pd

def frame():
    return pd.DataFrame({
        "Date": pd.to_datetime(["2025-08-16", "2025-08-16", "2025-08-17"]),
        "P": [0.5, 0.4, 0.6], "Odds": [2.2, 3.0, 1.9], "Won": [True, False, True],
    })

def test_flat():
    """Flat stakes of 10"""
    bets = frame()
    out = simulate(bets, lambda p, o, b: 10.0)
    assert np.allclose(out["Profit"], [12.0, -10.0, 9.0])
    assert np.allclose(out["Bankroll"], [102.0, 102.0, 111.0])
    assert "Stake" not in bets.columns, "return a copy; don't modify the input"

def test_stakes_use_the_mornings_bankroll():
    """Both bets on the 16th are sized from the 200 held that morning"""
    out = simulate(frame(), lambda p, o, b: 0.1 * b, bankroll=200.0)
    # 16th: 20 and 20 staked; +24 and -20 -> 204. 17th: 20.4 staked at 1.9, wins 18.36 -> 222.36
    assert np.allclose(out["Stake"], [20.0, 20.0, 20.4])
    assert np.isclose(out["Bankroll"].iloc[-1], 222.36)

def test_daily_cap():
    """The day's stakes are scaled down together to the cap"""
    out = simulate(frame(), lambda p, o, b: 0.3 * b, max_daily=0.4)
    # 16th: 30 + 30 = 60 > 40, so both become 20; +24 - 20 -> 104. 17th: 31.2 <= 41.6, unchanged
    assert np.allclose(out["Stake"], [20.0, 20.0, 31.2])
    assert np.isclose(out["Bankroll"].iloc[1], 104.0)

def test_rows_keep_their_index():
    """Rows keep their order and index"""
    bets = frame().set_index(pd.Index([10, 11, 12]))
    out = simulate(bets, lambda p, o, b: 1.0)
    assert list(out.index) == [10, 11, 12]

@@hint
Loop over `bets.groupby("Date", sort=True)`. Record the morning's bankroll before staking anything that day, and update the bankroll only as you settle.
:::

## Step 4: Evaluating

:::exercise proj-evaluate Report and luck test
Write two functions:

- `summarise(results, start=100.0)` returns a dict with `"bets"` (count), `"profit"` (sum of `Profit`), `"roi"` (profit / total `Stake`), `"max_drawdown"` (largest fall from a running peak of the bankroll curve, starting from `start`, as a fraction) and `"final"` (last bankroll).
- `luck_test(odds, won, market_p, n_sims=10000, seed=0)` returns the share of simulations in which flat 1-unit bets on these odds, with each bet winning with probability `market_p`, achieve an ROI at least as high as the actual flat ROI. Use `rng = np.random.default_rng(seed)` and draw all outcomes at once with `rng.random((n_sims, len(odds))) < market_p`.

@@starter
import numpy as np

def summarise(results, start=100.0):
    return {}

def luck_test(odds, won, market_p, n_sims=10000, seed=0):
    return 1.0

@@solution
import numpy as np

def summarise(results, start=100.0):
    curve = np.concatenate([[start], results["Bankroll"].to_numpy()])
    return {
        "bets": len(results),
        "profit": float(results["Profit"].sum()),
        "roi": float(results["Profit"].sum() / results["Stake"].sum()),
        "max_drawdown": float((1 - curve / np.maximum.accumulate(curve)).max()),
        "final": float(curve[-1]),
    }

def luck_test(odds, won, market_p, n_sims=10000, seed=0):
    odds, won, market_p = np.asarray(odds, dtype=float), np.asarray(won, dtype=bool), np.asarray(market_p, dtype=float)
    actual = np.where(won, odds - 1, -1.0).mean()
    rng = np.random.default_rng(seed)
    simulated = ((rng.random((n_sims, len(odds))) < market_p) * odds - 1).mean(axis=1)
    return float(np.mean(simulated >= actual))

@@tests
import math
import numpy as np
import pandas as pd

def test_summarise():
    """ROI, drawdown and final bankroll"""
    results = pd.DataFrame({"Stake": [10, 10, 10, 10], "Profit": [12.0, -10.0, -10.0, 15.0],
                            "Bankroll": [112.0, 102.0, 92.0, 107.0]})
    s = summarise(results)
    assert s["bets"] == 4 and math.isclose(s["profit"], 7.0) and math.isclose(s["roi"], 0.175)
    assert math.isclose(s["max_drawdown"], 20 / 112) and math.isclose(s["final"], 107.0)

def test_drawdown_from_start():
    """A loss on the first bet counts from the starting bankroll"""
    results = pd.DataFrame({"Stake": [50.0], "Profit": [-50.0], "Bankroll": [50.0]})
    assert math.isclose(summarise(results)["max_drawdown"], 0.5)

def test_luck_test():
    """Matches a reference simulation"""
    rng = np.random.default_rng(3)
    odds = rng.uniform(1.6, 4.0, 300)
    market_p = 0.97 / odds
    won = rng.random(300) < market_p * 1.08
    actual = np.where(won, odds - 1, -1.0).mean()
    sims = ((np.random.default_rng(0).random((10000, 300)) < market_p) * odds - 1).mean(axis=1)
    assert math.isclose(luck_test(odds, won, market_p), np.mean(sims >= actual))

def test_obvious_cases():
    """Winning every bet is very unlikely to be luck; losing every bet is not suspicious at all"""
    odds = np.full(50, 2.0)
    p = np.full(50, 0.48)
    assert luck_test(odds, np.ones(50, bool), p) < 0.001
    assert luck_test(odds, np.zeros(50, bool), p) == 1.0
:::

## Step 5: A pre-registered test

The most important rule of backtesting: **decide the strategy before you see the test results**. Here it is, written down in advance:

- Probabilities: 0.4 × goal model + 0.6 × market, with the market's margin removed by the power method. (The weight was chosen in [Calibration and blending with the market](/learn/applied-ml/calibration-and-blending) by **log loss** on 2023-24, not by profit.)
- Bet when EV is above 2% and the odds are at most 5.0.
- Staking: compare flat 1-unit stakes with quarter Kelly, capped at 5% of the bankroll per bet and 20% per day, with each day's bets sized from that morning's bankroll.
- 2023-24 is where the weight was chosen; 2024-25 is a check on a season the earlier lessons have already used; **2025-26 is the test**, run once, and whatever it says is the result.

```python
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import brentq
from sklearn.metrics import log_loss

LABELS = np.array(["H", "D", "A"])

def market_probs(odds, method="power"):
    implied = 1 / np.asarray(odds, dtype=float)
    if method == "proportional":
        return implied / implied.sum(axis=1, keepdims=True)
    return np.array([imp ** brentq(lambda k: (imp ** k).sum() - 1, 0.5, 3.0) for imp in implied])

def find_bets(df, probs, odds, min_ev=0.0, max_odds=None):
    ev = probs * odds - 1
    if max_odds is not None:
        ev = np.where(odds <= max_odds, ev, -np.inf)
    pick = ev.argmax(axis=1)
    best = ev[np.arange(len(ev)), pick]
    rows = np.flatnonzero(best > min_ev)
    j = pick[rows]
    return pd.DataFrame({"Date": df["Date"].to_numpy()[rows], "Pick": LABELS[j], "Odds": odds[rows, j],
                         "P": probs[rows, j], "EV": best[rows], "Won": df["FTR"].to_numpy()[rows] == LABELS[j],
                         "row": rows, "col": j})

def simulate(bets, stake_fn, bankroll=100.0, max_daily=None):
    stakes, profits, banks = [], [], []
    for _, day in bets.groupby("Date", sort=True):
        morning = bankroll
        day_stakes = [stake_fn(p, odds, morning) for p, odds in zip(day["P"], day["Odds"])]
        total = sum(day_stakes)
        if max_daily is not None and total > max_daily * morning:
            day_stakes = [stake * max_daily * morning / total for stake in day_stakes]
        for stake, odds, won in zip(day_stakes, day["Odds"], day["Won"]):
            profit = stake * (odds - 1) if won else -stake
            bankroll += profit
            stakes.append(stake); profits.append(profit)
        banks.extend([bankroll] * len(day))
    return bets.assign(Stake=stakes, Profit=profits, Bankroll=banks)

def summarise(results, start=100.0):
    curve = np.concatenate([[start], results["Bankroll"].to_numpy()])
    return {"bets": len(results), "ROI": round(float(results["Profit"].sum() / results["Stake"].sum()), 3),
            "final bankroll": round(float(curve[-1]), 1),
            "max drawdown": round(float((1 - curve / np.maximum.accumulate(curve)).max()), 3)}

def luck_test(odds, won, market_p, n_sims=10000, seed=0):
    actual = np.where(won, odds - 1, -1.0).mean()
    rng = np.random.default_rng(seed)
    return float(np.mean(((rng.random((n_sims, len(odds))) < market_p) * odds - 1).mean(axis=1) >= actual))

strategies = {
    "flat": (lambda p, o, b: 1.0, None),
    "quarter Kelly": (lambda p, o, b: max(0.0, min(0.25 * (p * o - 1) / (o - 1), 0.05)) * b, 0.20),
}
preds = pd.concat([pd.read_csv("data/poisson_predictions.csv", parse_dates=["Date"]),
                   pd.read_csv("data/poisson_predictions_2025_26.csv", parse_dates=["Date"])], ignore_index=True)
roles = {"2023-24": "weight chosen here", "2024-25": "used in earlier lessons", "2025-26": "TEST"}

fig, axes = plt.subplots(1, 3, figsize=(11, 3.5), sharey=True)
for ax, (season, role) in zip(axes, roles.items()):
    df = preds[preds["Season"] == season].sort_values(["Date", "HomeTeam"]).reset_index(drop=True)
    odds = df[["AvgH", "AvgD", "AvgA"]].to_numpy()
    market = market_probs(odds, "power")
    probs = 0.4 * df[["pH", "pD", "pA"]].to_numpy() + 0.6 * market
    bets = find_bets(df, probs, odds, min_ev=0.02, max_odds=5.0)
    p_value = luck_test(bets["Odds"].to_numpy(), bets["Won"].to_numpy(), market[bets["row"], bets["col"]])
    loss = {name: log_loss(df["FTR"], p[:, ::-1], labels=["A", "D", "H"])      # columns H, D, A reversed to A, D, H
            for name, p in [("blend", probs), ("market", market)]}
    print(f"{season} ({role}): luck test p = {p_value:.3f}; log loss blend {loss['blend']:.4f}, market {loss['market']:.4f}")
    for name, (stake_fn, max_daily) in strategies.items():
        results = simulate(bets, stake_fn, max_daily=max_daily)
        print(f"   {name:>13}: {summarise(results)}")
        ax.plot(results["Date"], results["Bankroll"], label=name)
    ax.axhline(100, color="grey", ls="--")
    ax.set_title(f"{season} ({role})", fontsize=9)
    ax.tick_params(axis="x", rotation=45)
axes[0].set_ylabel("bankroll")
axes[0].legend()
fig.tight_layout()
plt.show()
```

### Interpreting the result

Write your own conclusions before reading these:

- **On the two seasons it had already seen, the strategy looked promising.** Flat stakes returned about 6% on 2023-24 and 8% on 2024-25, and each luck-test p-value was around 0.1. That's the result an earlier version of this project reported as its test. But 2023-24 chose the weight, and 2024-25 had been analysed repeatedly in earlier lessons, so neither was a fair test.
- **On the untouched season, it lost.** In 2025-26 flat stakes lost about 2% over 138 bets, quarter Kelly about 10%, and the luck test gives p ≈ 0.4: a bettor with no edge at all would do this well or better four times in ten. The blend's log loss was also slightly *worse* than the market's alone, so this season the goal model added nothing the market didn't already know.
- **One season can't settle it either way.** The standard error of a 138-bet ROI is around 12 points, so the test is consistent with a small real edge and with none. What it does settle is the earlier claim: "promising on two seasons" was largely a product of looking at those seasons, and the fresh one didn't confirm it. That's what a held-out test is for, and why it only works once.
- **Quarter Kelly did worse than flat stakes in every season**, with roughly twice the drawdown: it bets most where the estimated edge is biggest, and estimated edges are inflated (the winner's curse from [Value betting and backtesting](/learn/applied-ml/value-betting-and-backtesting)).
- **What a professional does next**: not tweak the threshold until 2025-26 looks good (that would use up the test season too), but get more independent data (more leagues and seasons), measure closing line value, which is far less noisy than profit, and pre-register again.
- Remember the data is synthetic and the bookmaker deliberately noisy. On a sharp real market, expect less, not more.

## Step 6: Taking it to real data

The pipeline is built so you can swap in real data:

1. Download several seasons for a league from [Football-Data.co.uk](https://www.football-data.co.uk/data.php). The files include average odds and Pinnacle's prices, including **closing** odds (columns such as `PSCH`, `PSCD`, `PSCA`).
2. Rebuild the goal model from [Goal models: Poisson regression and Dixon–Coles](/learn/applied-ml/goal-models) and produce walk-forward predictions, as `scripts/generate_model_predictions.py` in this course's repository does.
3. Bet at the prices available when you'd really bet (opening or average odds), and measure **closing line value** against Pinnacle's closing prices: it'll tell you far sooner than profit whether you have an edge.
4. Pre-register each strategy in your experiment log before running it on the test seasons.

:::tip Portfolio piece
Package this as a small repository: a `backtest` module with tests (pytest, from Phase 2), a notebook or report showing one pre-registered test, and a README that explains the method and states the limitations honestly. A careful "here's what I found and why it might be luck" impresses far more than a too-good-to-be-true equity curve.
:::
