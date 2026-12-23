"""Generate the Phase 5 (machine learning) datasets in public/data.

* transactions.csv: six months of card payments at a UK card issuer, about 1% fraudulent, with velocity
  features, device and country signals, and the date each fraud was reported by a chargeback.
* loans.csv: personal-loan applications with income, debts, employment, credit history, the outcome
  (defaulted within 12 months), a protected attribute (sex) for fairness work, and one planted leak.
* subscriptions.csv: quarterly snapshots of a streaming service's subscribers with usage, tenure, plan,
  support contacts, payment failures, a high-cardinality sign-up partner, whether they cancelled in the
  next 90 days, and one planted leak.
* tickets.csv: customer-service messages to the online homeware shop in generate_business_datasets.py,
  each with a category (8 topics), sometimes a second category, and an urgency flag. Typos, vague
  messages and a few mislabelled tickets are deliberate.

Everything is synthetic and seeded: running the script twice gives byte-identical files.
Money is in integer pence, except the loan file, which uses whole pounds (see lib/datasets.ts).
Column meanings and the rules the generator built in are documented in lib/datasets.ts.
Run from the repo root:  python scripts/generate_ml_datasets.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_business_datasets import CATALOGUE  # noqa: E402  (product names for the tickets)

OUT = Path(__file__).resolve().parent.parent / "public" / "data"


def logistic(z):
    return 1 / (1 + np.exp(-z))


# ---------------------------------------------------------------------------------------------
# Card transactions
# ---------------------------------------------------------------------------------------------
CATEGORIES = ["grocery", "fuel", "restaurants", "transport", "fashion", "electronics", "travel",
              "digital_goods", "gift_cards"]
# typical amount in pounds (median of a log-normal) and how often an ordinary customer uses it
CAT_MEDIAN = {"grocery": 28, "fuel": 45, "restaurants": 24, "transport": 9, "fashion": 38,
              "electronics": 85, "travel": 140, "digital_goods": 7, "gift_cards": 25}
CAT_WEIGHT = {"grocery": 0.30, "fuel": 0.10, "restaurants": 0.17, "transport": 0.13, "fashion": 0.09,
              "electronics": 0.04, "travel": 0.03, "digital_goods": 0.11, "gift_cards": 0.03}
ONLINE_SHARE = {"grocery": 0.15, "fuel": 0.0, "restaurants": 0.10, "transport": 0.35, "fashion": 0.55,
                "electronics": 0.70, "travel": 0.90, "digital_goods": 1.0, "gift_cards": 0.6}
TX_START = pd.Timestamp("2025-01-01")
TX_DAYS = 181                                   # to 30 June 2025
DRIFT_FROM = pd.Timestamp("2025-05-01")         # stolen physical cards become more common


def legit_hour(rng, n):
    # daytime peaks at lunch and early evening, very little at night
    hours = np.arange(24)
    w = np.array([0.3, 0.2, 0.15, 0.1, 0.1, 0.2, 0.6, 1.5, 2.6, 3.0, 3.2, 3.6, 4.6, 4.2, 3.6, 3.5,
                  3.8, 4.6, 5.0, 4.4, 3.4, 2.4, 1.4, 0.7])
    return rng.choice(hours, size=n, p=w / w.sum())


def make_transactions() -> pd.DataFrame:
    rng = np.random.default_rng(5101)
    n_customers = 1400
    cats = np.array(CATEGORIES)
    base_w = np.array([CAT_WEIGHT[c] for c in CATEGORIES])
    rows = []
    for c in range(n_customers):
        cid = 300001 + c
        rate = rng.gamma(4, 0.03)                       # transactions per day, mean 0.12
        scale = rng.lognormal(0, 0.35)                  # big spenders and small spenders
        mix = rng.dirichlet(base_w * 40)
        online_lean = rng.normal(0, 0.15)
        n = rng.poisson(rate * TX_DAYS)
        if n == 0:
            continue
        t = np.sort(rng.uniform(0, TX_DAYS, n))
        days = np.floor(t).astype(int)
        hours = legit_hour(rng, n)
        minutes = rng.integers(0, 60, n)
        cat = rng.choice(cats, size=n, p=mix)
        amount = np.array([CAT_MEDIAN[k] for k in cat]) * scale * rng.lognormal(0, 0.6, n)
        p_online = np.clip(np.array([ONLINE_SHARE[k] for k in cat]) + online_lean, 0, 1)
        online = rng.random(n) < p_online
        # abroad on holiday: in-person payments carry a country mismatch
        abroad = np.zeros(n, bool)
        if rng.random() < 0.12:
            for _ in range(rng.integers(1, 3)):
                start = rng.uniform(0, TX_DAYS - 10)
                abroad |= (t >= start) & (t < start + rng.uniform(3, 11))
        mismatch = (abroad & ~online) | (online & (rng.random(n) < 0.05))
        new_device = online & (rng.random(n) < 0.06)
        for i in range(n):
            ts = TX_START + pd.Timedelta(days=int(days[i]), hours=int(hours[i]), minutes=int(minutes[i]))
            pounds = amount[i]
            if online[i]:
                channel = "online"
            elif pounds <= 100 and rng.random() < 0.8:
                channel = "contactless"
            else:
                channel = "chip_and_pin"
            rows.append((cid, ts, max(50, int(round(pounds * 100))), cat[i], channel, int(new_device[i]),
                         int(mismatch[i]), 0))

    legit = pd.DataFrame(rows, columns=["customer_id", "txn_ts", "amount_pence", "merchant_category",
                                        "channel", "new_device", "country_mismatch", "is_fraud"])

    # fraud: a card's details are stolen and used in a burst of payments over a few hours
    fraud_rows = []
    customers = legit["customer_id"].unique()
    n_bursts = 100
    victims = rng.choice(customers, size=n_bursts, replace=False)
    for cid in victims:
        start_day = rng.uniform(0, TX_DAYS - 0.5)
        start = TX_START + pd.Timedelta(days=float(start_day))
        stolen_card = rng.random() < (0.35 if start >= DRIFT_FROM else 0.12)
        k = rng.integers(1, 6)
        offsets = np.sort(rng.exponential(1.5, k)).cumsum()          # hours after the first payment
        # fraudsters work at odd hours more often than customers do
        if rng.random() < 0.3:
            start = start.normalize() + pd.Timedelta(hours=int(rng.integers(0, 6)), minutes=int(rng.integers(0, 60)))
        if not stolen_card and rng.random() < 0.4:                     # card testing first
            for j in range(rng.integers(1, 3)):
                ts = start - pd.Timedelta(minutes=int(rng.integers(5, 90)))
                fraud_rows.append((cid, ts, int(rng.integers(50, 250)), "digital_goods", "online",
                                   int(rng.random() < 0.7), int(rng.random() < 0.4), 1))
        for off in offsets:
            ts = start + pd.Timedelta(hours=float(off))
            if stolen_card:
                category = rng.choice(["grocery", "fuel", "restaurants", "fashion", "gift_cards"])
                pounds = rng.uniform(20, 99)
                channel = "contactless"
                new_dev, mism = 0, int(rng.random() < 0.1)
            else:
                category = rng.choice(["electronics", "gift_cards", "digital_goods", "travel", "fashion"],
                                      p=[0.32, 0.25, 0.18, 0.13, 0.12])
                pounds = CAT_MEDIAN[category] * rng.lognormal(0.9, 0.7)
                channel = "online"
                new_dev = int(rng.random() < 0.4)
                mism = int(rng.random() < 0.25)
            fraud_rows.append((cid, ts, int(round(pounds * 100)), category, channel, new_dev, mism, 1))

    fraud = pd.DataFrame(fraud_rows, columns=legit.columns)
    df = pd.concat([legit, fraud], ignore_index=True)
    df = df[(df["txn_ts"] >= TX_START) & (df["txn_ts"] < TX_START + pd.Timedelta(days=TX_DAYS))]
    df["txn_ts"] = df["txn_ts"].dt.floor("min")
    df = df.sort_values(["txn_ts", "customer_id", "amount_pence"], kind="stable").reset_index(drop=True)

    # velocity features from each customer's own history, strictly before the payment
    df["txns_last_24h"] = 0
    df["minutes_since_last"] = np.nan
    df["avg_amount_90d_pence"] = np.nan
    for cid, idx in df.groupby("customer_id").indices.items():
        ts = df.loc[idx, "txn_ts"].to_numpy()
        amt = df.loc[idx, "amount_pence"].to_numpy().astype(float)
        last24 = np.zeros(len(idx), int)
        since = np.full(len(idx), np.nan)
        avg90 = np.full(len(idx), np.nan)
        for j in range(len(idx)):
            prev = ts[:j]
            if j:
                since[j] = (ts[j] - ts[j - 1]) / np.timedelta64(1, "m")
                last24[j] = int(np.sum(prev > ts[j] - np.timedelta64(24, "h")))
                window = prev > ts[j] - np.timedelta64(90, "D")
                if window.any():
                    avg90[j] = amt[:j][window].mean()
        df.loc[idx, "txns_last_24h"] = last24
        df.loc[idx, "minutes_since_last"] = since
        df.loc[idx, "avg_amount_90d_pence"] = avg90

    # fraud is labelled when the customer disputes it: a chargeback, days or weeks later
    delay = np.clip(rng.lognormal(np.log(14), 0.7, len(df)), 2, 120).round()
    cb = df["txn_ts"].dt.normalize() + pd.to_timedelta(delay, unit="D")
    df["chargeback_date"] = np.where(df["is_fraud"] == 1, cb.dt.strftime("%Y-%m-%d"), "")

    df.insert(0, "txn_id", np.arange(len(df)) + 7000001)
    df["txn_ts"] = df["txn_ts"].dt.strftime("%Y-%m-%d %H:%M")
    df["minutes_since_last"] = df["minutes_since_last"].round().astype("Int64")
    df["avg_amount_90d_pence"] = df["avg_amount_90d_pence"].round().astype("Int64")
    cols = ["txn_id", "customer_id", "txn_ts", "amount_pence", "merchant_category", "channel", "new_device",
            "country_mismatch", "txns_last_24h", "minutes_since_last", "avg_amount_90d_pence", "is_fraud",
            "chargeback_date"]
    return df[cols]


# ---------------------------------------------------------------------------------------------
# Loan applications
# ---------------------------------------------------------------------------------------------
def make_loans() -> pd.DataFrame:
    rng = np.random.default_rng(5102)
    n = 12000
    days = rng.integers(0, 547, n)
    date = pd.Timestamp("2023-01-01") + pd.to_timedelta(np.sort(days), unit="D")
    sex = rng.choice(["F", "M"], n)
    age = np.clip(rng.gamma(5, 5.0, n) + 18, 18, 79).astype(int)
    emp = np.where(age >= 66, rng.choice(["retired", "employed", "self_employed"], n, p=[0.8, 0.12, 0.08]),
                   rng.choice(["employed", "self_employed", "contract", "unemployed"], n, p=[0.7, 0.12, 0.11, 0.07]))
    years_job = np.where(np.isin(emp, ["employed", "self_employed", "contract"]),
                         np.minimum(rng.exponential(5, n), age - 17).round(1), np.nan)
    # incomes: a synthetic pay gap, so sex and income are correlated (but sex has no direct effect on default)
    base = np.where(emp == "employed", 33000, np.where(emp == "self_employed", 36000,
                    np.where(emp == "contract", 40000, np.where(emp == "retired", 21000, 9000))))
    age_curve = np.exp(-((age - 47) / 25.0) ** 2)
    income = base * (0.65 + 0.6 * age_curve) * np.where(sex == "F", 0.84, 1.0) * rng.lognormal(0, 0.35, n)
    income = np.round(income / 100) * 100
    ownership = np.where(age < 30, rng.choice(["rent", "mortgage", "own"], n, p=[0.72, 0.26, 0.02]),
                         np.where(age < 60, rng.choice(["rent", "mortgage", "own"], n, p=[0.32, 0.55, 0.13]),
                                  rng.choice(["rent", "mortgage", "own"], n, p=[0.2, 0.25, 0.55])))
    history = np.clip(np.minimum(age - 18, rng.normal(age - 20, 6, n)), 0, None).round(1)
    missed = rng.poisson(np.where(rng.random(n) < 0.18, 1.6, 0.08))
    lines = np.clip(rng.poisson(3 + history / 8), 0, 25)
    monthly_debt = np.round(income / 12 * rng.beta(2, 9, n) * (1 + 0.15 * missed) / 5) * 5
    purpose = rng.choice(["car", "home_improvement", "debt_consolidation", "wedding", "business", "holiday", "other"],
                         n, p=[0.27, 0.2, 0.25, 0.05, 0.06, 0.07, 0.1])
    loan = np.round(np.clip(income * rng.uniform(0.05, 0.45, n), 1000, 35000) / 250) * 250
    term = rng.choice([24, 36, 48, 60], n, p=[0.2, 0.35, 0.15, 0.3])
    rate = 0.09 / 12
    instalment = loan * rate / (1 - (1 + rate) ** -term)
    dti = (monthly_debt + instalment) / np.maximum(income / 12, 500)

    z = (-2.3 + 4.0 * (dti - 0.3) + 0.7 * np.minimum(missed, 4) - 0.045 * np.minimum(history, 30)
         + 0.012 * np.maximum(30 - age, 0) ** 1.3 / 3
         + np.select([emp == "unemployed", emp == "contract", emp == "self_employed"], [1.0, 0.35, 0.3], 0)
         - 0.25 * (ownership != "rent")
         + np.select([purpose == "business", purpose == "debt_consolidation", purpose == "holiday"], [0.6, 0.35, 0.25], 0)
         + 0.25 * (np.nan_to_num(years_job, nan=5) < 1)
         + 0.5 * (missed >= 2) * (history < 5))
    p = logistic(z)
    default = (rng.random(n) < p).astype(int)

    # the leak: letters sent while the loan was running, so they're recorded after the decision
    letters = np.where(default == 1, rng.poisson(2.5, n) + 1, (rng.random(n) < 0.06) * rng.integers(1, 3, n))

    # self-reported income is blank more often for the self-employed
    blank = rng.random(n) < np.where(emp == "self_employed", 0.22, 0.03)
    income_out = pd.array(np.where(blank, np.nan, income), dtype="Float64").round().astype("Int64")
    df = pd.DataFrame({
        "application_id": np.arange(n) + 810001,
        "application_date": date.strftime("%Y-%m-%d"),
        "age": age, "sex": sex, "employment_status": emp, "years_in_job": years_job,
        "annual_income_gbp": income_out, "monthly_debt_gbp": monthly_debt.astype(int),
        "loan_amount_gbp": loan.astype(int), "term_months": term, "purpose": purpose,
        "home_ownership": ownership, "credit_history_years": history, "missed_payments_2y": missed,
        "open_credit_lines": lines, "arrears_letters": letters.astype(int), "defaulted": default,
    })
    return df


# ---------------------------------------------------------------------------------------------
# Streaming subscriptions
# ---------------------------------------------------------------------------------------------
PLANS = {"basic": 699, "standard": 1099, "premium": 1599}


def make_subscriptions() -> pd.DataFrame:
    rng = np.random.default_rng(5103)
    partners = [f"P{i:03d}" for i in range(1, 81)]
    partner_effect = rng.normal(0, 0.45, len(partners))
    partner_effect[:6] += 0.9                               # six deal-hunting partners
    partner_weight = rng.dirichlet(np.full(len(partners), 0.6))
    snapshots = pd.to_datetime(["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31"])
    next_id = 600001
    pop: list[dict] = []

    def new_customer(signup: pd.Timestamp) -> dict:
        nonlocal next_id
        plan = rng.choice(list(PLANS), p=[0.35, 0.45, 0.2])
        partner = rng.choice(partners, p=partner_weight) if rng.random() < 0.45 else ""
        cust = {"customer_id": next_id, "signup": signup, "plan": plan,
                "contract": "annual" if rng.random() < 0.22 else "monthly",
                "profiles": int(rng.integers(1, 5)) if plan != "basic" else 1,
                "partner": partner,
                "partner_effect": partner_effect[partners.index(partner)] if partner else 0.0,
                "engagement": rng.normal(0, 1),
                "discount_end": signup + pd.Timedelta(days=int(rng.choice([90, 180]))) if (partner and rng.random() < 0.7) else None,
                "hours_prev": None}
        next_id += 1
        return cust

    # the base at the start of 2024: people who joined during 2021-2023 and are still here
    for _ in range(2900):
        pop.append(new_customer(pd.Timestamp("2021-01-01") + pd.Timedelta(days=int(rng.integers(0, 1095)))))

    rows = []
    for snap in snapshots:
        # new sign-ups during the quarter before the snapshot
        for _ in range(int(rng.poisson(620))):
            pop.append(new_customer(snap - pd.Timedelta(days=int(rng.integers(1, 91)))))
        survivors = []
        for cust in pop:
            cust["engagement"] = 0.85 * cust["engagement"] + rng.normal(0, 0.55)
            e = cust["engagement"]
            tenure = (snap - cust["signup"]).days // 30
            logins = int(rng.poisson(np.exp(2.3 + 0.55 * e)))
            hours = round(float(rng.gamma(2, np.exp(2.0 + 0.6 * e) / 2)) * (1 + 0.3 * (cust["profiles"] - 1)), 1)
            if logins == 0:
                hours = 0.0
            prev = cust["hours_prev"]
            change = round(100 * (hours - prev) / prev, 1) if prev else np.nan
            cust["hours_prev"] = hours if hours > 0 else None
            support = int(rng.poisson(0.25 + 0.35 * max(-e, 0)))
            pay_fail = int(rng.poisson(0.12))
            disc_days = (cust["discount_end"] - snap).days if cust["discount_end"] is not None else None
            if disc_days is not None and disc_days < 0:
                disc_days = None
            z = (-2.1 - 0.75 * e + 0.32 * support + 0.75 * pay_fail - 0.012 * min(tenure, 48)
                 + (0.9 if (disc_days is not None and disc_days <= 90) else 0)
                 - (1.1 if cust["contract"] == "annual" else 0)
                 + {"basic": 0.15, "standard": 0.0, "premium": -0.1}[cust["plan"]]
                 + cust["partner_effect"] + (0.5 if tenure <= 3 else 0)
                 + (0.4 if (not np.isnan(change) and change < -50) else 0))
            churned = int(rng.random() < logistic(z))
            # the leak: the retention team makes an offer when someone asks to cancel
            offer = int(rng.random() < (0.55 if churned else 0.03))
            rows.append({
                "customer_id": cust["customer_id"], "snapshot_date": snap.strftime("%Y-%m-%d"),
                "plan": cust["plan"], "contract": cust["contract"], "monthly_fee_pence": PLANS[cust["plan"]],
                "tenure_months": int(tenure), "profiles": cust["profiles"], "signup_partner": cust["partner"],
                "logins_30d": logins, "hours_30d": hours, "hours_change_pct": change,
                "support_contacts_90d": support, "payment_failures_90d": pay_fail,
                "discount_ends_in_days": disc_days, "retention_offer": offer, "churned_90d": churned,
            })
            if not churned:
                survivors.append(cust)
        pop = survivors

    df = pd.DataFrame(rows)
    df["discount_ends_in_days"] = df["discount_ends_in_days"].astype("Int64")
    return df


# ---------------------------------------------------------------------------------------------
# Support tickets for the online homeware shop
# ---------------------------------------------------------------------------------------------
TOPICS = ["where_is_my_order", "damaged_or_faulty", "wrong_item", "refund_status", "change_or_cancel",
          "account_and_login", "payment_problem", "product_question"]

PHRASES = {
    "where_is_my_order": [
        "where is my order {order}", "my parcel still hasn't arrived", "order {order} was meant to come {day} and nothing",
        "tracking hasn't updated in {n} days", "the courier says delivered but there's nothing here",
        "still waiting for my {product}", "when will my {product} be delivered", "is my order lost?",
        "it says out for delivery since {day}", "parcelway left a card but i was in all day",
        "can you chase the delivery for {order}", "ordered the {product} {n} days ago and no sign of it",
        "the delivery date keeps moving", "no email with tracking for order {order}",
    ],
    "damaged_or_faulty": [
        "the {product} arrived broken", "my {product} came cracked", "{product} stopped working after {n} days",
        "box was crushed and the {product} is chipped", "the {product} is faulty", "handle came off the {product}",
        "there's a crack in the {product}", "the {product} leaks", "one of the {product} was smashed in the box",
        "{product} has a big scratch on it", "the {product} arrived damaged, can you send another",
        "the glaze on the {product} is flaking",
    ],
    "wrong_item": [
        "i ordered the {product} but got the {product2}", "wrong item in my parcel",
        "you sent me a {product2} instead of a {product}", "the colour is not what i ordered",
        "received someone else's order", "only got half my order, the {product} is missing",
        "item missing from order {order}", "got two {product2} and no {product}", "this isn't what i ordered",
        "the size is wrong on the {product}",
    ],
    "refund_status": [
        "where is my refund for {order}", "i returned the {product} {n} weeks ago and no refund yet",
        "still no money back", "you said the refund was processed but my bank shows nothing",
        "how long do refunds take", "refund for order {order} please update me",
        "partial refund was less than expected", "when will i get my money back for the {product}",
        "returned it on {day}, has it been received?", "my refund was for the wrong amount",
    ],
    "change_or_cancel": [
        "please cancel order {order}", "can i change the delivery address", "i want to cancel my order",
        "can i add a {product} to my order", "change my order to express please", "ordered twice by mistake, cancel one",
        "can i swap the {product} for the {product2}", "wrong address on order {order}, can you update it",
        "please hold my order until {day}", "cancel the {product} from my order",
    ],
    "account_and_login": [
        "can't log in to my account", "password reset email never arrives", "my account is locked",
        "how do i delete my account", "i want to change my email address", "the app keeps logging me out",
        "can you unsubscribe me from marketing emails", "i have two accounts, can you merge them",
        "the verification code doesn't work", "update my phone number on my account",
    ],
    "payment_problem": [
        "i was charged twice for order {order}", "my card was declined but money left my account",
        "the discount code {code} didn't work", "paid but no order confirmation", "charged the wrong amount",
        "payment keeps failing at checkout", "can i pay with paypal", "the promo {code} wasn't applied",
        "taken {amount} from my account twice", "why was i charged for delivery",
    ],
    "product_question": [
        "is the {product} dishwasher safe", "what are the dimensions of the {product}",
        "will the {product} be back in stock", "is the {product} suitable for a gas hob",
        "what is the {product} made of", "does the {product} come in other colours",
        "can the {product} go in the oven", "is the {product} a good gift for a {n} year old",
        "how do i clean the {product}", "do you sell refills for the {product}",
    ],
}
OPENERS = ["", "", "", "hi, ", "hello, ", "hi there. ", "good morning, ", "hey ", "dear team, ", "hello. "]
CLOSERS = ["", "", "", " thanks", " thank you", " cheers", " thanks in advance", " regards", " please help",
           " very disappointed", " not happy"]
URGENT_BITS = [" urgent!", " asap please", " i need this today", " this is the third time i've asked",
               " please respond, it's a gift for tomorrow", "!!!", " need an answer now"]
VAGUE = ["any update?", "still waiting", "hello?? no reply to my last email", "order {order}", "please call me",
         "see my previous message", "what is happening with my order"]
LINKS = [". also ", ". and ", ". oh and ", " - also "]
CODES = ["WELCOME10", "SPRING15", "SUMMER20", "BF25", "XMAS10"]
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "yesterday", "last week"]


def typo(word: str, rng) -> str:
    if len(word) < 4:
        return word
    i = int(rng.integers(1, len(word) - 1))
    kind = rng.integers(0, 3)
    if kind == 0:
        return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    if kind == 1:
        return word[:i] + word[i + 1:]
    return word[:i] + word[i] + word[i:]


def fill(template: str, rng, products) -> str:
    p1, p2 = rng.choice(products, 2, replace=False)
    return template.format(order=int(rng.integers(200001, 210700)), product=p1.lower(), product2=p2.lower(),
                           n=int(rng.integers(2, 15)), day=rng.choice(DAYS), code=rng.choice(CODES),
                           amount=f"£{rng.integers(8, 160)}.{rng.integers(0, 100):02d}")


def make_tickets() -> pd.DataFrame:
    rng = np.random.default_rng(5104)
    products = [name for items in CATALOGUE.values() for name, _ in items]
    n = 4000
    weights = np.array([0.24, 0.15, 0.09, 0.14, 0.11, 0.08, 0.09, 0.10])
    start = pd.Timestamp("2024-09-01")
    rows = []
    for t in range(n):
        topic = rng.choice(TOPICS, p=weights)
        if rng.random() < 0.05 and topic in ("where_is_my_order", "refund_status"):
            text = fill(rng.choice(VAGUE), rng, products)
        else:
            text = fill(rng.choice(PHRASES[topic]), rng, products)
            if rng.random() < 0.3:            # a second sentence on the same topic
                text += ". " + fill(rng.choice(PHRASES[topic]), rng, products)
        second = ""
        if rng.random() < 0.12:
            other = rng.choice([x for x in TOPICS if x != topic])
            text += rng.choice(LINKS) + fill(rng.choice(PHRASES[other]), rng, products)
            second = other
        urgent_p = 0.08 + 0.12 * (topic in ("payment_problem", "where_is_my_order")) + 0.1 * (second != "")
        urgent = int(rng.random() < urgent_p)
        if urgent and rng.random() < 0.75:
            text += rng.choice(URGENT_BITS)
        text = rng.choice(OPENERS) + text + rng.choice(CLOSERS)
        words = [typo(w, rng) if rng.random() < 0.025 else w for w in text.split(" ")]
        text = " ".join(words)
        style = rng.random()
        if style < 0.12:
            text = text.upper()
        elif style < 0.6:
            text = text[:1].upper() + text[1:]
        label = topic
        if rng.random() < 0.04:               # the agent picked the wrong category
            label = rng.choice([x for x in TOPICS if x != topic])
        created = start + pd.Timedelta(minutes=int(rng.integers(0, 90 * 24 * 60)))
        channel = rng.choice(["email", "chat", "web_form"], p=[0.45, 0.35, 0.2])
        rows.append((created, channel, text, label, second if second != label else "", urgent))
    df = pd.DataFrame(rows, columns=["created_at", "channel", "text", "category", "second_category", "urgent"])
    df = df.sort_values("created_at", kind="stable").reset_index(drop=True)
    df.insert(0, "ticket_id", np.arange(n) + 90001)
    df["created_at"] = df["created_at"].dt.strftime("%Y-%m-%d %H:%M")
    return df


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, df in [("transactions.csv", make_transactions()), ("loans.csv", make_loans()),
                     ("subscriptions.csv", make_subscriptions()), ("tickets.csv", make_tickets())]:
        df.to_csv(OUT / name, index=False)
        print(f"{name}: {len(df):,} rows")


if __name__ == "__main__":
    main()
