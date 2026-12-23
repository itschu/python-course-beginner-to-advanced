"""Generate the Phase 6 (applied ML) datasets in public/data.

* retail_demand.csv: three years (2023-2025) of daily sales for ten products in four shops of a small
  Yorkshire grocery chain, with prices, promotions, bank holidays, stockouts and the day's temperature.
  Built for the demand-forecasting and prediction-interval lessons: trend, weekly and yearly seasonality,
  moving holidays, promotions with a post-promotion dip, stockouts that hide demand, a shop that opens
  part-way through, a seasonal product and two intermittent products.
* matches_2025_26.csv: a fourth season (2025-26) of the football league in matches.csv. Same teams, same
  simulation, same random stream: the first three seasons this script simulates are byte-identical to
  matches.csv (the script checks), and 2025-26 carries on from where 2024-25 ended.
* poisson_predictions_2025_26.csv: walk-forward predictions for 2025-26 from the same goal model as
  poisson_predictions.csv (refitted monthly on every earlier match, including all of matches.csv).

The 2025-26 season is the course's untouched test season: only the Phase 6 project and the capstone use it.

Everything is synthetic and seeded: running the script twice gives byte-identical files. It reads
matches.csv but never writes it. Column meanings and the rules built in are documented in lib/datasets.ts.
Run from the repo root:  python scripts/generate_applied_datasets.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_datasets import TEAMS, poisson_outcome_probs, round_robin  # noqa: E402
from generate_model_predictions import ALPHA, XI, outcome_probs, team_design  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "public" / "data"


# ---------------------------------------------------------------------------------------------
# The football league, one more season
# ---------------------------------------------------------------------------------------------
SEASONS = [("2022-23", "2022-08-06"), ("2023-24", "2023-08-12"), ("2024-25", "2024-08-17"),
           ("2025-26", "2025-08-16")]


def make_league() -> pd.DataFrame:
    """generate_datasets.make_matches with a fourth season appended. The loop is copied exactly, so the
    random stream (and the first three seasons) match matches.csv."""
    rng = np.random.default_rng(2024)
    attack = dict(zip(TEAMS, rng.normal(0, 0.22, len(TEAMS))))
    defence = dict(zip(TEAMS, rng.normal(0, 0.18, len(TEAMS))))
    base, home_adv = math.log(1.28), 0.21
    rows = []
    for season, start in SEASONS:
        for team in TEAMS:
            attack[team] = 0.75 * attack[team] + rng.normal(0, 0.1)
            defence[team] = 0.75 * defence[team] + rng.normal(0, 0.08)
        rounds = round_robin(TEAMS, rng)
        first_saturday = pd.Timestamp(start)
        for r, matches in enumerate(rounds):
            for team in TEAMS:
                attack[team] += rng.normal(0, 0.015)
                defence[team] += rng.normal(0, 0.012)
            round_date = first_saturday + pd.Timedelta(weeks=r)
            for k, (home, away) in enumerate(matches):
                day = round_date + pd.Timedelta(days=int(k >= 8))
                lam_h = math.exp(base + home_adv + attack[home] - defence[away])
                lam_a = math.exp(base + attack[away] - defence[home])
                hg, ag = int(rng.poisson(lam_h)), int(rng.poisson(lam_a))
                hs = int(rng.poisson(lam_h * 8.5 + 2)) + hg
                as_ = int(rng.poisson(lam_a * 8.5 + 2)) + ag
                hst = hg + int(rng.binomial(max(hs - hg, 0), 0.25))
                ast = ag + int(rng.binomial(max(as_ - ag, 0), 0.25))
                bh = lam_h * math.exp(rng.normal(0, 0.07))
                ba = lam_a * math.exp(rng.normal(0, 0.07))
                probs = np.array(poisson_outcome_probs(bh, ba))
                margin = rng.uniform(0.045, 0.065)
                weights = (1 - probs) ** 1.5
                implied = probs + margin * weights / weights.sum()
                odds = np.round(1 / implied, 2)
                result = "H" if hg > ag else "A" if ag > hg else "D"
                rows.append([season, day.date().isoformat(), home, away, hg, ag, result, hs, as_, hst, ast, *odds])
    cols = ["Season", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR", "HS", "AS", "HST", "AST",
            "AvgH", "AvgD", "AvgA"]
    return pd.DataFrame(rows, columns=cols).sort_values(["Date", "HomeTeam"], kind="stable").reset_index(drop=True)


def check_and_split_league() -> pd.DataFrame:
    league = make_league()
    old = league[league["Season"] != "2025-26"]
    if old.to_csv(index=False) != (OUT / "matches.csv").read_text():
        raise SystemExit("The first three simulated seasons don't match matches.csv: the simulation has drifted.")
    return league[league["Season"] == "2025-26"].reset_index(drop=True)


def predict_new_season(new: pd.DataFrame) -> pd.DataFrame:
    """Walk-forward goal-model predictions for 2025-26, exactly as generate_model_predictions.py does."""
    from sklearn.linear_model import PoissonRegressor

    old = pd.read_csv(OUT / "matches.csv")
    df = pd.concat([old, new], ignore_index=True)
    df["Date"] = pd.to_datetime(df["Date"])
    teams = sorted(df["HomeTeam"].unique())
    test = df[df["Season"] == "2025-26"]
    parts = []
    for _, chunk in test.groupby(test["Date"].dt.to_period("M")):
        start = chunk["Date"].min()
        train = df[df["Date"] < start]
        Xh, Xa = team_design(train, teams)
        w = np.exp(-XI * (start - train["Date"]).dt.days.to_numpy())
        model = PoissonRegressor(alpha=ALPHA, max_iter=1000).fit(
            np.vstack([Xh, Xa]), np.concatenate([train["FTHG"], train["FTAG"]]), sample_weight=np.concatenate([w, w]))
        ch, ca = team_design(chunk, teams)
        lam_h, lam_a = model.predict(ch), model.predict(ca)
        probs = outcome_probs(lam_h, lam_a)
        out = chunk[["Season", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR", "AvgH", "AvgD", "AvgA"]].copy()
        out["LamH"], out["LamA"] = lam_h.round(4), lam_a.round(4)
        out["pH"], out["pD"], out["pA"] = probs[:, 0].round(10), probs[:, 1].round(10), probs[:, 2].round(10)
        parts.append(out)
    result = pd.concat(parts).sort_values(["Date", "HomeTeam"]).reset_index(drop=True)
    result["Date"] = result["Date"].dt.date
    return result


# ---------------------------------------------------------------------------------------------
# Retail demand
# ---------------------------------------------------------------------------------------------
STORES = {  # name: (size multiplier, yearly growth, opening date)
    "York": (1.30, 0.03, "2023-01-01"),
    "Leeds": (1.00, 0.05, "2023-01-01"),
    "Hull": (0.80, -0.02, "2023-01-01"),
    "Selby": (0.60, 0.04, "2024-06-01"),
}

# name: (base units a day in a 1.0 store, list price in pence on 1 Jan 2023, promo uplift, post-promo dip, kind)
PRODUCTS = {
    "bread": (42, 135, 1.35, 1.00, "staple"),
    "milk": (58, 155, 1.25, 1.00, "staple"),
    "bananas": (30, 110, 1.45, 1.00, "staple"),
    "ice_cream": (9, 350, 1.90, 0.85, "summer"),
    "bbq_charcoal": (2.2, 600, 2.20, 0.70, "summer"),
    "soup": (12, 180, 1.70, 0.80, "winter"),
    "mince_pies": (14, 225, 1.60, 0.90, "christmas"),
    "flowers": (6, 500, 1.50, 1.00, "flowers"),
    "party_cake": (0.45, 1200, 1.40, 1.00, "intermittent"),
    "phone_charger": (0.22, 999, 2.00, 0.75, "intermittent"),
}

WEEKDAY = {  # Monday..Sunday
    "staple": [0.92, 0.88, 0.90, 0.95, 1.10, 1.30, 0.95],
    "summer": [0.75, 0.70, 0.75, 0.85, 1.15, 1.60, 1.40],
    "winter": [1.00, 0.95, 0.95, 1.00, 1.05, 1.10, 0.95],
    "christmas": [0.90, 0.85, 0.90, 0.95, 1.10, 1.35, 0.95],
    "flowers": [0.70, 0.70, 0.75, 0.90, 1.40, 1.55, 1.00],
    "intermittent": [0.80, 0.75, 0.80, 0.90, 1.20, 1.50, 1.05],
}

BANK_HOLIDAYS = pd.to_datetime([
    "2023-01-02", "2023-04-07", "2023-04-10", "2023-05-01", "2023-05-08", "2023-05-29", "2023-08-28",
    "2023-12-25", "2023-12-26",
    "2024-01-01", "2024-03-29", "2024-04-01", "2024-05-06", "2024-05-27", "2024-08-26", "2024-12-25",
    "2024-12-26",
    "2025-01-01", "2025-04-18", "2025-04-21", "2025-05-05", "2025-05-26", "2025-08-25", "2025-12-25",
    "2025-12-26",
])
MOTHERING_SUNDAY = pd.to_datetime(["2023-03-19", "2024-03-10", "2025-03-30"])
MILK_SUPPLY_PROBLEM = (pd.Timestamp("2025-01-13"), pd.Timestamp("2025-01-22"))


def temperatures(dates: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Daily maximum temperature (C) for the region: a yearly cycle plus weather that persists for days."""
    doy = dates.dayofyear.to_numpy()
    normal = 13.5 - 7.5 * np.cos(2 * np.pi * (doy - 20) / 365.25)
    anomaly = np.zeros(len(dates))
    for i in range(1, len(dates)):
        anomaly[i] = 0.8 * anomaly[i - 1] + rng.normal(0, 1.6)
    heatwave = (dates >= "2025-07-09") & (dates <= "2025-07-14")            # a heatwave in July 2025
    return np.round(normal + anomaly + np.where(heatwave, 7.0, 0.0), 1)


def promotion_calendar(dates: pd.DatetimeIndex, rng: np.random.Generator) -> dict[str, np.ndarray]:
    """Chain-wide promotions: each product gets several 7-day promotions a year, starting on a Monday."""
    mondays = np.flatnonzero(dates.dayofweek == 0)
    promos = {}
    for name, (_, _, _, _, kind) in PRODUCTS.items():
        flag = np.zeros(len(dates), dtype=int)
        per_year = {"staple": 5, "summer": 4, "winter": 4, "christmas": 2, "flowers": 3, "intermittent": 3}[kind]
        for year in (2023, 2024, 2025):
            options = [m for m in mondays if dates[m].year == year]
            if kind == "summer":
                options = [m for m in options if 5 <= dates[m].month <= 8]
            elif kind == "winter":
                options = [m for m in options if dates[m].month in (1, 2, 10, 11, 12)]
            elif kind == "christmas":
                options = [m for m in options if (dates[m].month == 11) or (dates[m].month == 12 and dates[m].day <= 15)]
            chosen = sorted(rng.choice(options, size=min(per_year, len(options)), replace=False))
            for m in chosen:
                if flag[max(0, m - 14):m].any():                             # keep promotions apart
                    continue
                flag[m:m + 7] = 1
        promos[name] = flag
    return promos


def make_retail() -> pd.DataFrame:
    rng = np.random.default_rng(6201)
    dates = pd.date_range("2023-01-01", "2025-12-31")
    temp = temperatures(dates, rng)
    promos = promotion_calendar(dates, rng)
    doy = dates.dayofyear.to_numpy()
    dow = dates.dayofweek.to_numpy()
    years = (dates - dates[0]).days.to_numpy() / 365.25
    holiday = dates.isin(BANK_HOLIDAYS).astype(int)
    month, day = dates.month.to_numpy(), dates.day.to_numpy()

    # Christmas: the run-up lifts food, Christmas Eve is the peak, the days after are quiet; 25 Dec closed
    xmas = np.ones(len(dates))
    xmas[(month == 12) & (day >= 18) & (day <= 23)] = 1.35
    xmas[(month == 12) & (day == 24)] = 1.8
    xmas[(month == 12) & (day >= 27)] = 0.85
    xmas[(month == 12) & (day == 26)] = 0.6
    xmas[(month == 1) & (day <= 3)] = 0.9

    rows = []
    for store, (size, growth, opened) in STORES.items():
        open_mask = (dates >= opened) & ~((month == 12) & (day == 25))
        store_age = np.clip((dates - pd.Timestamp(opened)).days.to_numpy(), 0, None)
        ramp = np.where(store == "Selby", 1 - 0.35 * np.exp(-store_age / 60), 1.0)   # a new shop builds up custom
        store_noise = np.exp(np.cumsum(rng.normal(0, 0.004, len(dates))))             # slow local drift
        for product, (base, price0, uplift, dip, kind) in PRODUCTS.items():
            weekday = np.array(WEEKDAY[kind])[dow]
            if kind == "summer":
                season = np.exp(np.clip(temp - 15, -8, 14) * (0.11 if product == "ice_cream" else 0.13))
                season = season * np.where((month >= 5) & (month <= 8), 1.25, 0.8)
            elif kind == "winter":
                season = np.exp(-(temp - 12) * 0.06)
            elif kind == "christmas":
                season = np.where(((month == 10) & (day >= 15)) | (month >= 11), 1.0, 0.0)
                season = season * np.where(month == 12, 2.2 + 1.5 * (day >= 15) * (day <= 24), np.where(month == 11, 1.0, 0.45))
            elif kind == "flowers":
                season = 1 + 0.15 * np.sin(2 * np.pi * (doy - 80) / 365.25)
                season = season * np.where((month == 2) & (day == 14), 5.0, np.where((month == 2) & (day == 13), 2.5, 1.0))
                for ms in MOTHERING_SUNDAY:
                    season = season * np.where(dates == ms, 4.5, np.where((dates >= ms - pd.Timedelta(days=2)) & (dates < ms), 2.2, 1.0))
            elif product == "party_cake":
                season = 1 + 0.2 * np.sin(2 * np.pi * (doy - 120) / 365.25)
            else:
                season = np.ones(len(dates))
            hol = np.ones(len(dates))
            if kind == "summer":
                hol = np.where(holiday == 1, np.where((month >= 4) & (month <= 9), 2.2, 1.0), 1.0)
                hol = hol * np.where(np.roll(holiday, -1) == 1, 1.4, 1.0)            # the weekend before a bank holiday Monday
            elif kind in ("staple", "winter"):
                hol = np.where(holiday == 1, 0.85, 1.0) * np.where(np.roll(holiday, -1) == 1, 1.12, 1.0)
            trend = np.exp((growth + (-0.04 if product == "bread" else 0.0) + (0.10 if product == "bananas" else 0.0)) * years)
            # promotions: the uplift during the week, and a dip in the week after for goods people stock up on
            promo = promos[product]
            after = np.zeros(len(dates), dtype=int)
            ends = np.flatnonzero(np.diff(np.concatenate([[0], promo])) == -1)
            for e in ends:
                after[e:e + 7] = 1
            effect = np.where(promo == 1, uplift, np.where(after == 1, dip, 1.0))
            xmas_effect = xmas if kind in ("staple", "christmas", "intermittent") else np.ones(len(dates))
            demand_mean = (base * size * ramp * store_noise * weekday * season * hol * trend * effect * xmas_effect)
            # overdispersed counts (negative binomial as a gamma-Poisson mixture)
            shape = 2.5 if kind == "intermittent" else 18.0
            lam = demand_mean * rng.gamma(shape, 1 / shape, len(dates))
            demand = rng.poisson(lam)
            # stock: ordered from last year's habits, so promotions and heat often run the shelf empty
            planned = base * size * ramp * weekday * np.where(kind == "summer", np.maximum(season, 0.6), season) * trend * xmas_effect
            planned = planned * np.where(promo == 1, 1 + 0.5 * (uplift - 1), 1.0)
            stock = np.ceil(planned * rng.uniform(1.15, 1.6, len(dates)) + (3 if kind == "intermittent" else 2)).astype(int)
            if product == "milk":
                trouble = (dates >= MILK_SUPPLY_PROBLEM[0]) & (dates <= MILK_SUPPLY_PROBLEM[1])
                stock = np.where(trouble, (stock * 0.45).astype(int), stock)
            sold = np.minimum(demand, stock)
            stockout = (demand > stock).astype(int)
            # prices: a rise every April, promotions take 20-30% off
            rises = (dates >= "2023-04-01").astype(int) + (dates >= "2024-04-01") + (dates >= "2025-04-01")
            price = np.round(price0 * 1.045 ** rises / 5) * 5
            disc = {"staple": 0.2, "intermittent": 0.25}.get(kind, 0.3)
            price = np.where(promo == 1, np.round(price * (1 - disc) / 5) * 5, price).astype(int)
            for i in np.flatnonzero(open_mask & (season > 0)):
                rows.append((dates[i].date().isoformat(), store, product, int(sold[i]), int(price[i]), int(promo[i]),
                             int(holiday[i]), int(stockout[i]), float(temp[i])))
    df = pd.DataFrame(rows, columns=["date", "store", "product", "units_sold", "price_pence", "promo", "holiday",
                                     "stockout", "temp_c"])
    return df.sort_values(["date", "store", "product"], kind="stable").reset_index(drop=True)


def main() -> None:
    new_season = check_and_split_league()
    outputs = {
        "retail_demand.csv": make_retail(),
        "matches_2025_26.csv": new_season,
        "poisson_predictions_2025_26.csv": predict_new_season(new_season),
    }
    for name, df in outputs.items():
        df.to_csv(OUT / name, index=False)
        print(f"{name}: {len(df)} rows, {(OUT / name).stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
