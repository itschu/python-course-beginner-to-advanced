"""Generate the business datasets in public/data.

* An online homeware shop, January 2023 to June 2025: customers.csv, products.csv, orders.csv and
  order_items.csv, with repeat customers, seasonality, promotions, a price rise, refunds and a few
  deliberate data-quality problems.
* deliveries.csv: one row per order the shop dispatched, with promised and actual times, depot,
  carrier, distance, status and failure reasons. Late or failed deliveries make the customer less
  likely to order again, so the shop's data and its deliveries tell one story.
* ed_visits.csv: a year of arrivals at a hospital emergency department (2024, UK time, so it
  crosses both clock changes), with triage category, waits, treatment times and outcomes.

Everything is synthetic and seeded: running the script twice gives byte-identical files.
Money is in integer pence. Column meanings are documented in lib/datasets.ts.
Run from the repo root:  python scripts/generate_business_datasets.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent.parent / "public" / "data"

START = pd.Timestamp("2023-01-01")
END = pd.Timestamp("2025-06-30 23:59")
PRICE_RISE = pd.Timestamp("2024-03-01")
CARRIER_SWITCH = pd.Timestamp("2024-09-01")

# ---------------------------------------------------------------------------------------------
# Catalogue: (name, price in pounds) by category
# ---------------------------------------------------------------------------------------------
CATALOGUE: dict[str, list[tuple[str, float]]] = {
    "Kitchen": [
        ("Cafetiere", 24), ("Coffee grinder", 32), ("Chef's knife", 45), ("Chopping board", 18),
        ("Mixing bowl set", 22), ("Oven gloves", 9), ("Spice rack", 28), ("Measuring jug", 8),
        ("Utensil set", 19), ("Cast iron pan", 39), ("Baking tray", 12), ("Cake tin", 14),
        ("Herb keeper", 11), ("Pestle and mortar", 21), ("Salad spinner", 16), ("Rolling pin", 10),
        ("Knife block", 29), ("Storage jars", 17),
    ],
    "Tableware": [
        ("Dinner plates", 36), ("Side plates", 28), ("Pasta bowls", 32), ("Stoneware mug", 9),
        ("Teapot", 26), ("Tea caddy", 14), ("Wine glasses", 24), ("Decanter", 34),
        ("Tumblers", 18), ("Serving platter", 25), ("Cutlery set", 48), ("Napkins", 12),
        ("Table runner", 19), ("Butter dish", 13), ("Milk jug", 11), ("Espresso cups", 16),
    ],
    "Home fragrance": [
        ("Fig candle", 22), ("Cedar candle", 22), ("Sea salt candle", 22), ("Reed diffuser", 28),
        ("Diffuser refill", 16), ("Room spray", 14), ("Candle snuffer", 9), ("Matches tin", 6),
        ("Wax melts", 8), ("Travel candle", 12), ("Linen spray", 13), ("Incense set", 10),
    ],
    "Textiles": [
        ("Duvet cover", 55), ("Pillowcases", 22), ("Linen throw", 42), ("Cushion cover", 18),
        ("Bath towel", 20), ("Hand towel", 12), ("Bath mat", 18), ("Tea towels", 10),
        ("Wool blanket", 65), ("Apron", 16), ("Table cloth", 30), ("Fitted sheet", 28),
    ],
    "Garden": [
        ("Watering can", 24), ("Plant pots", 15), ("Trowel", 11), ("Pruning shears", 19),
        ("Gardening gloves", 9), ("Bird feeder", 17), ("Herb seed kit", 12), ("Kneeling pad", 10),
        ("Plant labels", 5), ("Hanging basket", 21), ("Solar lights", 26), ("Potting mix", 8),
    ],
    "Stationery": [
        ("Notebook", 12), ("Fountain pen", 28), ("Ink cartridges", 6), ("Desk planner", 18),
        ("Greeting cards", 9), ("Wrapping paper", 7), ("Pencil set", 10), ("Letter set", 14),
        ("Photo album", 24), ("Gift tags", 5), ("Wall calendar", 13), ("Desk tidy", 16),
    ],
    "Toys & games": [
        ("Jigsaw puzzle", 18), ("Puzzle mat", 15), ("Wooden train set", 38), ("Card game", 12),
        ("Board game", 29), ("Building blocks", 24), ("Kite", 19), ("Craft kit", 16),
        ("Soft toy", 14), ("Marble run", 32),
    ],
}

# Bought together more often than chance: if the first is in a basket, the second joins it with
# probability BUNDLE_P (both ways).
BUNDLES = [
    ("Cafetiere", "Coffee grinder"), ("Teapot", "Tea caddy"), ("Dinner plates", "Side plates"),
    ("Side plates", "Pasta bowls"), ("Wine glasses", "Decanter"), ("Reed diffuser", "Diffuser refill"),
    ("Duvet cover", "Pillowcases"), ("Bath towel", "Hand towel"), ("Jigsaw puzzle", "Puzzle mat"),
    ("Fountain pen", "Ink cartridges"), ("Watering can", "Plant pots"), ("Plant pots", "Potting mix"),
    ("Greeting cards", "Wrapping paper"), ("Wrapping paper", "Gift tags"), ("Fig candle", "Matches tin"),
    ("Chef's knife", "Chopping board"),
]
BUNDLE_P = 0.35

# Demand by category and month (Jan..Dec)
CATEGORY_SEASON = {
    "Kitchen": [0.9, 0.9, 1.0, 1.0, 1.0, 0.9, 0.9, 0.9, 1.0, 1.0, 1.2, 1.4],
    "Tableware": [0.9, 0.9, 1.0, 1.0, 1.0, 1.0, 1.0, 0.9, 1.0, 1.0, 1.2, 1.5],
    "Home fragrance": [0.8, 0.8, 0.8, 0.8, 0.7, 0.6, 0.6, 0.7, 1.0, 1.4, 1.8, 2.0],
    "Textiles": [1.2, 1.0, 1.0, 1.0, 1.0, 0.9, 0.9, 0.9, 1.0, 1.1, 1.1, 1.2],
    "Garden": [0.3, 0.5, 1.4, 2.2, 2.3, 1.8, 1.2, 0.8, 0.6, 0.4, 0.3, 0.4],
    "Stationery": [1.1, 0.8, 0.8, 0.8, 0.8, 0.8, 0.9, 1.4, 1.5, 0.9, 1.2, 1.5],
    "Toys & games": [0.6, 0.6, 0.7, 0.8, 0.8, 0.8, 0.9, 0.9, 0.8, 1.0, 2.2, 2.8],
}

COMPLEMENTS = {
    "Kitchen": "Tableware", "Tableware": "Kitchen", "Home fragrance": "Textiles", "Textiles": "Home fragrance",
    "Garden": "Garden", "Stationery": "Toys & games", "Toys & games": "Stationery",
}

REGIONS = ["London", "South East", "South West", "Midlands", "North West", "North East", "Yorkshire", "Scotland", "Wales"]
REGION_P = [0.15, 0.17, 0.10, 0.19, 0.12, 0.05, 0.09, 0.08, 0.05]
REGION_DEPOT = {
    "London": "Dartford", "South East": "Dartford", "South West": "Bristol", "Wales": "Bristol",
    "Midlands": "Coventry", "North West": "Warrington", "Yorkshire": "Leeds", "North East": "Leeds",
    "Scotland": "Glasgow",
}
# median distance (km) from the depot, and the spread of its log
REGION_DISTANCE = {
    "London": (22, 0.45), "South East": (38, 0.55), "South West": (55, 0.6), "Wales": (75, 0.6),
    "Midlands": (32, 0.55), "North West": (28, 0.55), "Yorkshire": (30, 0.55), "North East": (85, 0.35),
    "Scotland": (55, 0.8),
}
CHANNELS = ["organic", "paid_search", "social", "referral", "affiliate"]
CHANNEL_P = [0.32, 0.24, 0.20, 0.12, 0.12]
# (purchase-rate multiplier, lifetime multiplier): referrals stay longer, social buyers churn sooner
CHANNEL_QUALITY = {
    "organic": (1.0, 1.0), "paid_search": (0.9, 0.85), "social": (0.8, 0.6),
    "referral": (1.25, 1.4), "affiliate": (0.85, 0.75),
}

CARRIERS = ["Swiftpost", "Parcelway", "Northline"]
DEPOT_CARRIERS = {
    "Dartford": [0.55, 0.45, 0.0], "Bristol": [0.45, 0.55, 0.0], "Coventry": [0.5, 0.5, 0.0],
    "Warrington": [0.35, 0.35, 0.3], "Leeds": [0.15, 0.35, 0.5], "Glasgow": [0.2, 0.0, 0.8],
}
# From September 2024 the shop moved volume to the cheaper carrier at its two busiest depots
DEPOT_CARRIERS_AFTER = {
    **DEPOT_CARRIERS, "Dartford": [0.3, 0.7, 0.0], "Coventry": [0.3, 0.7, 0.0],
}
CARRIER_DELAY = {"Swiftpost": 0.12, "Parcelway": 0.42, "Northline": 0.18}  # mean extra days, off-peak
CARRIER_PEAK = {"Swiftpost": 1.8, "Parcelway": 3.0, "Northline": 2.0}
SEVERE_WEATHER = [(pd.Timestamp("2023-11-01"), pd.Timestamp("2023-11-04")),
                  (pd.Timestamp("2024-01-21"), pd.Timestamp("2024-01-25")),
                  (pd.Timestamp("2025-01-23"), pd.Timestamp("2025-01-26"))]

# Promotions: code, start, end (inclusive), discount, demand uplift
PROMOS = []
for year in (2023, 2024, 2025):
    PROMOS.append(("SPRING15", pd.Timestamp(f"{year}-03-20"), pd.Timestamp(f"{year}-04-02"), 0.15, 1.35))
for year in (2023, 2024):
    PROMOS.append(("SUMMER20", pd.Timestamp(f"{year}-07-10"), pd.Timestamp(f"{year}-07-23"), 0.20, 1.4))
    black_friday = pd.Timestamp(f"{year}-11-01") + pd.offsets.Week(weekday=4) * 4  # fourth Friday
    PROMOS.append(("BF25", black_friday - pd.Timedelta(days=4), black_friday + pd.Timedelta(days=3), 0.25, 2.3))
    PROMOS.append(("XMAS10", pd.Timestamp(f"{year}-12-01"), pd.Timestamp(f"{year}-12-14"), 0.10, 1.15))

MONTH_ORDERS = [0.85, 0.85, 0.95, 1.0, 1.0, 0.95, 0.95, 0.9, 0.95, 1.05, 1.3, 1.45]
WEEKDAY_ORDERS = [1.0, 0.95, 0.95, 1.0, 0.95, 1.1, 1.2]
HOUR_ORDERS = np.array([0.15, 0.08, 0.05, 0.04, 0.04, 0.08, 0.25, 0.5, 0.75, 0.9, 1.0, 1.05,
                        1.25, 1.2, 1.0, 0.95, 0.95, 1.0, 1.15, 1.5, 1.7, 1.55, 1.0, 0.45])
HOUR_ORDERS = HOUR_ORDERS / HOUR_ORDERS.sum()


def promo_on(day: pd.Timestamp):
    for code, start, end, discount, uplift in PROMOS:
        if start <= day.normalize() <= end:
            return code, discount, uplift
    return None, 0.0, 1.0


def demand(day: pd.Timestamp) -> float:
    """Relative order demand on a day (1.0 is an ordinary day)."""
    return MONTH_ORDERS[day.month - 1] * WEEKDAY_ORDERS[day.dayofweek] * promo_on(day)[2]


def price_at(base_pence: int, when: pd.Timestamp) -> int:
    if when < PRICE_RISE:
        return base_pence
    return int(round(base_pence * 1.06 / 100)) * 100 - 1


def add_working_days(day: pd.Timestamp, n: int) -> pd.Timestamp:
    """Carriers deliver Monday to Saturday."""
    while n > 0:
        day += pd.Timedelta(days=1)
        if day.dayofweek != 6:
            n -= 1
    return day


def next_dispatch_day(day: pd.Timestamp) -> pd.Timestamp:
    """The warehouse dispatches Monday to Friday."""
    day += pd.Timedelta(days=1)
    while day.dayofweek >= 5:
        day += pd.Timedelta(days=1)
    return day


# ---------------------------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------------------------
def make_products(rng: np.random.Generator) -> pd.DataFrame:
    rows = []
    pid = 101
    for category, items in CATALOGUE.items():
        popularity = 1 / np.arange(1, len(items) + 1) ** 0.8
        rng.shuffle(popularity)
        for (name, pounds), pop in zip(items, popularity):
            base = int(pounds * 100) - 1                      # £24 -> 2399
            launched = pd.Timestamp("2021-03-01") + pd.Timedelta(days=int(rng.integers(0, 600)))
            if rng.random() < 0.12:                            # a few new lines during the period
                launched = START + pd.Timedelta(days=int(rng.integers(60, 760)))
            rows.append({
                "product_id": pid, "product_name": name, "category": category,
                "base_price_pence": base, "popularity": float(pop), "launched": launched.normalize(),
            })
            pid += 1
    df = pd.DataFrame(rows)
    df["unit_price_pence"] = [price_at(b, END) for b in df["base_price_pence"]]
    df["unit_cost_pence"] = (df["unit_price_pence"] * rng.uniform(0.38, 0.6, len(df))).round().astype(int)
    return df


# ---------------------------------------------------------------------------------------------
# Customers, orders, order items and deliveries (generated together: deliveries affect loyalty)
# ---------------------------------------------------------------------------------------------
def make_shop() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(20250630)
    products = make_products(rng)
    by_name = dict(zip(products["product_name"], products.index))
    partners: dict[int, list[int]] = {}
    for a, b in BUNDLES:
        partners.setdefault(by_name[a], []).append(by_name[b])
        partners.setdefault(by_name[b], []).append(by_name[a])
    cat_index = {c: products.index[products["category"] == c].to_numpy() for c in CATALOGUE}
    base_price = products["base_price_pence"].to_numpy()
    popularity = products["popularity"].to_numpy()
    launched = products["launched"].to_numpy()
    category = products["category"].to_numpy()

    def pick_product(when: pd.Timestamp, within: np.ndarray | None = None) -> int:
        idx = np.arange(len(products)) if within is None else within
        season = np.array([CATEGORY_SEASON[category[i]][when.month - 1] for i in idx])
        w = popularity[idx] * season * (launched[idx] <= np.datetime64(when))
        if w.sum() == 0:
            return pick_product(when)
        return int(rng.choice(idx, p=w / w.sum()))

    # --- customers ---------------------------------------------------------------------------
    days = pd.date_range(START, END.normalize(), freq="D")
    years_in = (days - START).days / 365.25
    signup_rate = 3.9 * (1 + 0.35 * years_in) * np.array([demand(d) for d in days])
    # promotions attract many new customers, especially Black Friday
    signup_rate *= np.array([1.6 if promo_on(d)[0] == "BF25" else 1.0 for d in days])
    n_per_day = rng.poisson(signup_rate)
    signup_days = np.repeat(days.to_numpy(), n_per_day)
    n_customers = len(signup_days)
    customer_ids = np.arange(10001, 10001 + n_customers)

    regions = rng.choice(REGIONS, size=n_customers, p=REGION_P)
    acq = rng.choice(CHANNELS, size=n_customers, p=CHANNEL_P)
    ages = np.clip(rng.normal(44, 15, n_customers), 18, 88).round()
    birth_year = np.where(rng.random(n_customers) < 0.13, np.nan, 2024 - ages)
    birth_year[rng.random(n_customers) < 0.006] = 1900          # placeholder typed by a call centre
    opt_in = (rng.random(n_customers) < 0.58).astype(int)
    uses_app = rng.random(n_customers) < 0.38

    customers = pd.DataFrame({
        "customer_id": customer_ids,
        "signup_date": pd.to_datetime(signup_days).strftime("%Y-%m-%d"),
        "region": regions,
        "acquisition_channel": acq,
        "birth_year": pd.array(birth_year, dtype="Int64"),
        "marketing_opt_in": opt_in,
    })

    # --- orders ------------------------------------------------------------------------------
    max_demand = max(MONTH_ORDERS) * max(WEEKDAY_ORDERS) * max(p[4] for p in PROMOS)
    order_rows, item_rows, delivery_rows = [], [], []
    order_id = 200001

    def order_time(day: pd.Timestamp) -> pd.Timestamp:
        hour = int(rng.choice(24, p=HOUR_ORDERS))
        return day + pd.Timedelta(hours=hour, minutes=int(rng.integers(0, 60)))

    for c in range(n_customers):
        signup = pd.Timestamp(signup_days[c])
        if rng.random() < 0.16:          # registered but never ordered
            continue
        rate_mult, life_mult = CHANNEL_QUALITY[acq[c]]
        joined_in_bf = promo_on(signup)[0] == "BF25"
        yearly_rate = rng.gamma(1.1, 2.3 / 1.1) * rate_mult * (0.7 if joined_in_bf else 1.0)
        lifetime_days = rng.exponential(480) * life_mult * (0.6 if joined_in_bf else 1.0)
        churn_at = signup + pd.Timedelta(days=lifetime_days)

        when = order_time(signup)
        first = True
        while when <= END:
            # ---- build the order ----
            code, discount, _ = promo_on(when)
            if first and code is None and rng.random() < 0.3:
                code, discount = "WELCOME10", 0.10
            elif code is not None and rng.random() > 0.6:
                code, discount = None, 0.0        # many shoppers don't enter the code
            if uses_app[c] and not first:
                channel = "app" if rng.random() < 0.8 else "web"
            else:
                channel = "phone" if rng.random() < 0.03 else ("app" if uses_app[c] and rng.random() < 0.4 else "web")

            lines: dict[int, int] = {}
            primary = pick_product(when)
            lines[primary] = 1
            n_extra = min(rng.poisson(0.55), 5)
            for _ in range(n_extra):
                r = rng.random()
                if r < 0.5:
                    p = pick_product(when, cat_index[category[primary]])
                elif r < 0.75:
                    p = pick_product(when, cat_index[COMPLEMENTS[category[primary]]])
                else:
                    p = pick_product(when)
                lines[p] = lines.get(p, 0) + 1
            for p in list(lines):
                for q in partners.get(p, []):
                    if q not in lines and rng.random() < BUNDLE_P and launched[q] <= np.datetime64(when):
                        lines[q] = 1
            subtotal = 0
            for p, qty in lines.items():
                if rng.random() < 0.12:
                    qty += int(rng.integers(1, 3))
                price = price_at(int(base_price[p]), when)
                line_discount = int(round(price * qty * discount))
                subtotal += price * qty - line_discount
                item_rows.append((order_id, int(products.at[p, "product_id"]), qty, price, line_discount))

            express = rng.random() < 0.12
            shipping = 699 if express else (0 if subtotal >= 4000 else 399)

            # ---- dispatch and delivery ----
            cancelled = rng.random() < 0.025
            delivery_bad = False
            refunded = False
            if not cancelled:
                day = when.normalize()
                planned = day if (when.hour < 14 and day.dayofweek < 5) else next_dispatch_day(day)
                peak = (pd.Timestamp(f"{day.year}-11-20") <= day <= pd.Timestamp(f"{day.year}-12-22"))
                slip = rng.random() < (0.3 if peak else 0.03)
                actual = next_dispatch_day(planned) if slip else planned
                dispatched_at = actual + pd.Timedelta(hours=int(rng.integers(16, 19)), minutes=int(rng.integers(0, 60)))
                promised_by = add_working_days(planned, 1 if express else 3) + pd.Timedelta(hours=21)

                region = regions[c]
                depot = REGION_DEPOT[region]
                if peak and depot == "Dartford" and rng.random() < 0.25:
                    depot = "Coventry"            # overflow at peak
                mix = DEPOT_CARRIERS_AFTER if when >= CARRIER_SWITCH else DEPOT_CARRIERS
                carrier = str(rng.choice(CARRIERS, p=mix[depot]))
                med, spread = REGION_DISTANCE[region]
                distance = float(np.round(med * np.exp(rng.normal(0, spread)) + (90 if depot != REGION_DEPOT[region] else 0), 1))

                stormy = any(s <= actual <= e + pd.Timedelta(days=2) for s, e in SEVERE_WEATHER)
                mu = CARRIER_DELAY[carrier] * (CARRIER_PEAK[carrier] if peak else 1.0) * (1 + distance / 120)
                mu *= 4.0 if stormy else 1.0
                transit = (1 if express else 2) + rng.poisson(mu)

                attempts, reason, status = 1, None, "delivered"
                fail_p = 0.045 + (0.08 if stormy else 0.0) + (0.02 if carrier == "Parcelway" else 0.0)
                if rng.random() < 0.006:
                    reason, status = "damaged_in_transit", "failed"
                else:
                    while rng.random() < fail_p and attempts <= 3:
                        if reason is None:
                            reason = str(rng.choice(
                                ["no_one_home", "access_problem", "address_issue", "vehicle_breakdown", "weather"],
                                p=[0.55, 0.15, 0.12, 0.06, 0.12] if stormy else [0.62, 0.17, 0.13, 0.06, 0.02]))
                        attempts += 1
                        fail_p = 0.35 if reason in ("address_issue", "access_problem") else 0.2
                    if attempts > 3:
                        attempts, status = 3, "failed"
                delivered_day = add_working_days(actual, transit + attempts - 1)
                if status == "delivered":
                    delivered_at = delivered_day + pd.Timedelta(minutes=int(rng.integers(8 * 60, 21 * 60)))
                    late_days = (delivered_at - promised_by) / pd.Timedelta(days=1)
                else:
                    delivered_at = pd.NaT
                    late_days = 5.0
                delivery_bad = status == "failed" or late_days > 0
                refunded = status == "failed" or rng.random() < (0.035 + (0.05 if late_days > 2 else 0.0))
                if rng.random() < 0.01:
                    distance = np.nan                                   # missing from the carrier feed
                delivery_rows.append({
                    "order_id": order_id, "depot": depot, "carrier": carrier,
                    "service": "express" if express else "standard", "distance_km": distance,
                    "dispatched_at": dispatched_at, "promised_by": promised_by, "delivered_at": delivered_at,
                    "attempts": attempts, "status": status, "failure_reason": reason,
                })

            order_rows.append({
                "order_id": order_id, "customer_id": int(customer_ids[c]),
                "order_ts": when, "channel": channel, "promo_code": code,
                "shipping_pence": shipping,
                "status": "cancelled" if cancelled else ("refunded" if refunded else "completed"),
            })
            order_id += 1

            # ---- the next order ----
            if delivery_bad:
                # a late or failed delivery loses some customers at once and shortens the rest's relationship
                if rng.random() < 0.3:
                    churn_at = when
                else:
                    churn_at = when + (churn_at - when) * 0.7
            first = False
            while True:
                gap = rng.exponential(365.25 / (yearly_rate * max_demand)) if yearly_rate > 0 else 1e6
                when = when + pd.Timedelta(days=min(gap, 5000))
                if when > churn_at or when > END:
                    when = END + pd.Timedelta(days=1)
                    break
                if rng.random() < demand(when) / max_demand:
                    when = order_time(when.normalize())
                    break

    orders = pd.DataFrame(order_rows).sort_values(["order_ts", "order_id"]).reset_index(drop=True)
    # order ids were handed out customer by customer; renumber them in time order like a real shop
    new_id = dict(zip(orders["order_id"], range(200001, 200001 + len(orders))))
    orders["order_id"] = orders["order_id"].map(new_id)
    items = pd.DataFrame(item_rows, columns=["order_id", "product_id", "quantity", "unit_price_pence", "discount_pence"])
    items["order_id"] = items["order_id"].map(new_id)
    items = items.sort_values(["order_id", "product_id"], kind="stable").reset_index(drop=True)
    deliveries = pd.DataFrame(delivery_rows)
    deliveries["order_id"] = deliveries["order_id"].map(new_id)
    deliveries = deliveries.sort_values("order_id").reset_index(drop=True)

    # --- deliberate data-quality problems ------------------------------------------------------
    # 1. A loading job ran twice one night: 38 orders appear twice, identical in every column.
    dupes = orders.sample(38, random_state=7)
    orders = pd.concat([orders, dupes]).sort_values(["order_ts", "order_id"], kind="stable").reset_index(drop=True)
    # 2. 25 customers asked for their accounts to be erased; their orders stay (anonymised).
    buyers = orders["customer_id"].drop_duplicates().sort_values().to_numpy()
    erased = rng.choice(buyers, size=25, replace=False)
    customers = customers[~customers["customer_id"].isin(erased)].reset_index(drop=True)
    # 3. A few order lines with quantity 0 (a bug in the app's basket in May 2024).
    may = items["order_id"].isin(orders.loc[orders["order_ts"].dt.strftime("%Y-%m") == "2024-05", "order_id"])
    zero_rows = items[may].sample(14, random_state=3).index
    items.loc[zero_rows, "quantity"] = 0
    # 4. Region typed by hand for some phone sign-ups: inconsistent text and a few blanks.
    messy = customers.sample(60, random_state=11).index
    customers.loc[messy[:35], "region"] = customers.loc[messy[:35], "region"].str.lower()
    customers.loc[messy[35:50], "region"] = customers.loc[messy[35:50], "region"] + " "
    customers.loc[messy[50:], "region"] = None
    # 5. A depot scanner's clock was wrong for a day: delivered before it was dispatched.
    bad_clock = deliveries[(deliveries["depot"] == "Leeds") & deliveries["delivered_at"].notna()
                           & (deliveries["dispatched_at"].dt.strftime("%Y-%m-%d") == "2024-06-11")].index
    deliveries.loc[bad_clock, "delivered_at"] = deliveries.loc[bad_clock, "dispatched_at"] - pd.Timedelta(hours=11)

    fmt = "%Y-%m-%d %H:%M"
    orders["order_ts"] = orders["order_ts"].dt.strftime(fmt)
    for col in ["dispatched_at", "promised_by", "delivered_at"]:
        deliveries[col] = deliveries[col].dt.strftime(fmt)
    products_out = products[["product_id", "product_name", "category", "unit_price_pence", "unit_cost_pence", "launched"]].copy()
    products_out["launched"] = products_out["launched"].dt.strftime("%Y-%m-%d")
    return {
        "customers.csv": customers,
        "products.csv": products_out,
        "orders.csv": orders,
        "order_items.csv": items,
        "deliveries.csv": deliveries,
    }


# ---------------------------------------------------------------------------------------------
# Emergency department visits, 2024, Europe/London
# ---------------------------------------------------------------------------------------------
ED_HOUR = np.array([0.55, 0.45, 0.38, 0.32, 0.3, 0.32, 0.45, 0.7, 1.0, 1.3, 1.45, 1.45,
                    1.4, 1.35, 1.3, 1.3, 1.3, 1.3, 1.3, 1.25, 1.15, 1.0, 0.85, 0.7])
ED_WEEKDAY = [1.15, 1.02, 0.98, 0.97, 0.98, 0.93, 0.97]
ED_MONTH = [1.08, 1.04, 0.98, 0.97, 1.0, 1.0, 1.03, 0.98, 0.97, 0.98, 1.0, 1.1]


def make_ed_visits() -> pd.DataFrame:
    rng = np.random.default_rng(20240101)
    tz = "Europe/London"
    first = pd.Timestamp("2024-01-01", tz=tz).tz_convert("UTC")
    last = pd.Timestamp("2025-01-01", tz=tz).tz_convert("UTC")
    hours_utc = pd.date_range(first, last, freq="h", inclusive="left")
    local = hours_utc.tz_convert(tz)
    per_day = 27.5
    rate = (per_day / 24) * ED_HOUR[local.hour] * np.array(ED_WEEKDAY)[local.dayofweek] * np.array(ED_MONTH)[local.month - 1]
    counts = rng.poisson(rate)
    arrivals = np.repeat(hours_utc.tz_convert(None).as_unit("ns").to_numpy(), counts) + (rng.random(counts.sum()) * 3600e9).astype("timedelta64[ns]")
    arrivals = pd.DatetimeIndex(np.sort(arrivals)).tz_localize("UTC")
    n = len(arrivals)
    arr_local = arrivals.tz_convert(tz)

    # crowding: arrivals in the previous 3 hours compared with what's usual
    secs = (arrivals - arrivals[0]).total_seconds().to_numpy()
    recent = np.arange(n) - np.searchsorted(secs, secs - 3 * 3600)
    crowding = recent / np.median(recent)
    winter = np.isin(arr_local.month, [12, 1, 2])

    age = np.where(rng.random(n) < 0.2, rng.integers(0, 16, n), np.clip(rng.gamma(4.2, 12.5, n), 16, 101)).astype(int)
    p_amb = np.clip(0.08 + 0.004 * np.maximum(age - 40, 0), 0, 0.6)
    ambulance = rng.random(n) < p_amb
    acuity = rng.normal(0, 1, n) + 0.9 * ambulance + 0.012 * np.maximum(age - 50, 0)
    triage = np.select([acuity > 2.6, acuity > 1.2, acuity > -0.1, acuity > -1.3], [1, 2, 3, 4], 5)

    base_wait = np.array([0, 2, 10, 45, 80, 75])[triage]
    wait = base_wait * crowding ** 1.3 * np.where(winter, 1.35, 1.0) * rng.lognormal(0, 0.55, n)
    wait = np.minimum(wait, 720)                       # nobody waits more than 12 hours to be seen here
    wait = np.where(triage == 1, rng.integers(0, 4, n), wait).round().astype(int)

    p_admit = np.clip(np.array([0, 0.75, 0.5, 0.3, 0.08, 0.03])[triage] + 0.003 * np.maximum(age - 60, 0), 0, 0.95)
    u = rng.random(n)
    outcome = np.where(u < p_admit, "admitted", np.where(u < p_admit + 0.03, "transferred", "discharged"))
    # some low-acuity patients give up after a long wait
    p_leave = np.where(triage >= 4, np.clip((wait - 90) / 400, 0, 0.35), 0.0)
    left = rng.random(n) < p_leave
    outcome = np.where(left, "left_without_being_seen", outcome)

    treat_base = np.array([0, 180, 160, 120, 70, 45])[triage]
    treatment = treat_base * rng.lognormal(0, 0.45, n)
    # admitted patients wait in the department for a bed, longer in winter
    treatment += np.where(outcome == "admitted", rng.gamma(2.0, 60, n) * np.where(winter, 1.8, 1.0), 0)
    treatment = np.where(left, np.nan, np.round(treatment))

    visits = pd.DataFrame({
        "visit_id": np.arange(1, n + 1) + 500000,
        "arrival_time": arr_local.strftime("%Y-%m-%dT%H:%M:%S%z").str.replace(r"(\d\d)(\d\d)$", r"\1:\2", regex=True),
        "arrival_mode": np.where(ambulance, "ambulance", "walk_in"),
        "age": age,
        "triage_category": pd.array(triage, dtype="Int64"),
        "wait_minutes": wait,
        "treatment_minutes": pd.array(treatment, dtype="Float64").round().astype("Int64"),
        "outcome": outcome,
    })
    # Triage not recorded for a few patients (the triage nurse's screen was down)
    missing = visits.sample(frac=0.004, random_state=5).index
    visits.loc[missing, "triage_category"] = pd.NA
    return visits


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    outputs = {**make_shop(), "ed_visits.csv": make_ed_visits()}
    for name, df in outputs.items():
        df.to_csv(OUT / name, index=False)
        size = (OUT / name).stat().st_size
        print(f"{name}: {len(df)} rows, {size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
