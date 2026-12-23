"""Make the synthetic datasets used by the Math & Statistics phase (content/math-for-ml).

    .venv/bin/python scripts/generate_maths_datasets.py

Writes public/data/ab_checkout.csv. Seeded, so reruns are byte-identical.

ab_checkout.csv: a fictional online shop's four-week A/B test of a new one-page checkout. One row per user who
reached the basket page between Monday 2 March and Sunday 29 March 2026.

    user_id          int, unique
    first_seen       "YYYY-MM-DD", the day the user first reached the basket during the test
    variant          A (the current checkout) or B (the new one-page checkout). Assigned by hashing
                     "checkout-v2:<user_id>" with MD5 and taking the first 8 hex digits modulo 100: below 50 is A.
    device           mobile or desktop
    new_customer     1 if the user had never ordered before, else 0
    pre_spend_pence  what the user spent in the 90 days before the test (0 for new customers)
    converted        1 if the user completed an order within 7 days of first_seen
    revenue_pence    the value of that order in pence (0 when converted is 0)
    payment_error    1 if the user saw a payment error at checkout (a guardrail metric)

Built in (ground truth for the lesson; the lesson estimates these rather than stating them):
    * conversion around 30% in A, higher for returning customers and for those who spent more before the test;
    * B raises conversion by about 1.3 percentage points from the second week on, and by more in the first week
      (a novelty effect), and by a little more on mobile than on desktop;
    * B does not change order values or the payment error rate;
    * pre-test spend predicts revenue strongly, which is what makes CUPED work.
"""

from __future__ import annotations

import csv
import hashlib
from datetime import date, timedelta
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parent.parent / "public" / "data"
START = date(2026, 3, 2)
DAYS = 28


def variant_for(user_id: int) -> str:
    digest = hashlib.md5(f"checkout-v2:{user_id}".encode()).hexdigest()
    return "A" if int(digest[:8], 16) % 100 < 50 else "B"


def ab_checkout(rng: np.random.Generator) -> list[dict]:
    rows = []
    ids = rng.choice(np.arange(10_000_000, 99_999_999), size=40_000, replace=False)
    next_id = 0
    for day in range(DAYS):
        weekday = (START + timedelta(days=day)).weekday()
        n = rng.poisson(1_080 if weekday >= 5 else 980)
        for _ in range(n):
            user_id = int(ids[next_id])
            next_id += 1
            variant = variant_for(user_id)
            mobile = rng.random() < 0.62
            new = rng.random() < 0.40
            pre_spend = 0 if new else int(round(rng.lognormal(np.log(4_500), 0.8)))
            # log-odds of converting
            z = -1.05 + (0.0 if new else 0.30) - (0.15 if mobile else 0.0)
            if not new:
                z += 0.75 * (np.log(pre_spend) - np.log(4_500))
            if variant == "B":
                z += 0.065 + (0.03 if mobile else 0.0)
                if day < 7:
                    z += 0.22 * (7 - day) / 7 + 0.04     # novelty: strongest on the first days
            converted = rng.random() < 1 / (1 + np.exp(-z))
            revenue = 0
            if converted:
                centre = np.log(3_800) + (0.0 if new else 0.55 * (np.log(pre_spend) - np.log(4_500)) + 0.15)
                revenue = int(round(rng.lognormal(centre, 0.45)))
            payment_error = rng.random() < (0.024 if mobile else 0.016)
            rows.append({
                "user_id": user_id,
                "first_seen": (START + timedelta(days=day)).isoformat(),
                "variant": variant,
                "device": "mobile" if mobile else "desktop",
                "new_customer": int(new),
                "pre_spend_pence": pre_spend,
                "converted": int(converted),
                "revenue_pence": revenue,
                "payment_error": int(payment_error),
            })
    return rows


def write(name: str, rows: list[dict]) -> None:
    path = OUT / name
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {path.relative_to(OUT.parent.parent)} ({len(rows):,} rows)")


def main() -> None:
    write("ab_checkout.csv", ab_checkout(np.random.default_rng(20260306)))


if __name__ == "__main__":
    main()
