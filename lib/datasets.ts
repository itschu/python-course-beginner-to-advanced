/** Datasets bundled in public/data. Code can open them as "data/<file>". */
export interface Dataset {
  file: string;
  title: string;
  description: string;
  columns: string;
  synthetic: boolean;
}

export const datasets: Dataset[] = [
  {
    file: "matches.csv",
    title: "Football league results and odds",
    description:
      "Three seasons of a 20-team league (1,140 matches) with goals, shots and average bookmaker odds. Same layout as Football-Data.co.uk files, but synthetic: team names are made up and results are simulated from a realistic goal model.",
    columns: "Season, Date, HomeTeam, AwayTeam, FTHG, FTAG, FTR, HS, AS, HST, AST, AvgH, AvgD, AvgA",
    synthetic: true,
  },
  {
    file: "eurusd_daily.csv",
    title: "EUR/USD-style daily prices",
    description:
      "Ten years of daily open, high, low and close prices for a simulated currency pair with changing volatility. Use it to practise returns, rolling features and backtests.",
    columns: "Date, Open, High, Low, Close",
    synthetic: true,
  },
  {
    file: "sales.csv",
    title: "Shop sales",
    description: "A year of daily sales for a small chain of shops. Clean and ready for pandas practice.",
    columns: "Date, Store, Product, Category, Units, UnitPrice",
    synthetic: true,
  },
  {
    file: "customers_messy.csv",
    title: "Messy customer records",
    description:
      "Deliberately dirty data for the cleaning lesson: missing values, inconsistent spelling, numbers stored as text, duplicates and bad dates.",
    columns: "customer_id, name, city, signup_date, age, plan, monthly_spend",
    synthetic: true,
  },
  {
    file: "houses.csv",
    title: "House prices",
    description: "800 homes with size, rooms, age, distance to the centre, neighbourhood and sale price. For regression.",
    columns: "size_sqm, bedrooms, bathrooms, age_years, distance_km, neighbourhood, has_garden, price",
    synthetic: true,
  },
  {
    file: "poisson_predictions.csv",
    title: "Walk-forward goal-model predictions",
    description:
      "Home/draw/away probabilities and expected goals from the Phase 6 Poisson goal model for the 2023-24 and 2024-25 seasons, each predicted using only earlier matches. Saves refitting the model in the browser.",
    columns: "Season, Date, HomeTeam, AwayTeam, FTHG, FTAG, FTR, AvgH, AvgD, AvgA, LamH, LamA, pH, pD, pA",
    synthetic: true,
  },
  {
    file: "gestures.csv",
    title: "Accelerometer gestures",
    description:
      "240 windows of wrist accelerometer data (1.6 s at 25 Hz, x, y and z in g), each labelled idle, wave, shake or circle. For the TinyML lessons: features, a tiny classifier and int8 quantization.",
    columns: "window, gesture, t_ms, ax, ay, az",
    synthetic: true,
  },
  {
    file: "reviews.csv",
    title: "Product reviews",
    description: "Short product reviews labelled positive or negative. For text classification.",
    columns: "review, sentiment",
    synthetic: true,
  },
  /*
   * Business datasets, made by scripts/generate_business_datasets.py (seeded: reruns are byte-identical).
   * Money is integer pence. Timestamps in the shop files are UK local time with no offset, "YYYY-MM-DD HH:MM".
   *
   * THE ONLINE SHOP (a homeware shop that opened on 1 January 2023; data runs to 30 June 2025)
   * customers.csv, one row per registered customer (5,805 rows)
   *   customer_id          int, 10001 upwards, in sign-up order
   *   signup_date          "YYYY-MM-DD"; buyers place their first order that day; about 16% never order
   *   region               London, South East, South West, Midlands, North West, North East, Yorkshire, Scotland,
   *                        Wales. Dirty on purpose: 35 lower-case, 15 with a trailing space, 10 blank
   *   acquisition_channel  organic, paid_search, social, referral, affiliate
   *   birth_year           nullable int; about 13% blank and 0.6% the placeholder 1900
   *   marketing_opt_in     0 or 1
   * products.csv, the catalogue (92 rows)
   *   product_id 101-192; product_name (unique); category (Kitchen, Tableware, Home fragrance, Textiles, Garden,
   *   Stationery, Toys & games); unit_price_pence (current list price, after the 6% price rise of 1 March 2024);
   *   unit_cost_pence; launched ("YYYY-MM-DD"; a few products launched during the period and can't be ordered before)
   * orders.csv, one row per order (10,699 rows, of which 38 are exact duplicates from a double load)
   *   order_id       int, 200001 upwards in time order
   *   customer_id    25 customers' accounts were erased, so their orders have no match in customers.csv
   *   order_ts       "YYYY-MM-DD HH:MM", local time
   *   channel        web, app, phone
   *   promo_code     blank, or WELCOME10 (10%, first orders), SPRING15 (20 Mar-2 Apr each year, 15%),
   *                  SUMMER20 (10-23 Jul 2023 and 2024, 20%), BF25 (Black Friday week: 20-27 Nov 2023,
   *                  25 Nov-2 Dec 2024, 25%), XMAS10 (1-14 Dec 2023 and 2024, 10%)
   *   shipping_pence 0 when goods after discount reach £40, else 399; express delivery is always 699
   *   status         completed, refunded (a full refund), cancelled (never dispatched)
   * order_items.csv, one row per product in an order (17,979 rows)
   *   order_id, product_id, quantity (14 lines from May 2024 have quantity 0: an app bug),
   *   unit_price_pence (the price charged on the day: use this, not the catalogue price),
   *   discount_pence (the promotion's discount for the whole line). Line revenue = quantity * unit_price_pence - discount_pence.
   *   Some pairs are bought together far more often than chance (Cafetiere + Coffee grinder, Teapot + Tea caddy,
   *   Duvet cover + Pillowcases, Jigsaw puzzle + Puzzle mat, Greeting cards + Wrapping paper, ...).
   * deliveries.csv, one row per dispatched order, i.e. every order that wasn't cancelled (10,417 rows)
   *   order_id; depot (Dartford, Bristol, Coventry, Warrington, Leeds, Glasgow; Dartford overflows to Coventry at
   *   peak); carrier (Swiftpost, Parcelway, Northline: fictional); service (standard: 3 working days, express: 1);
   *   distance_km (about 1% blank); dispatched_at; promised_by (21:00 on the promised day, set when the order was
   *   placed); delivered_at (blank when failed; on 11 June 2024 the Leeds scanner clock was wrong, so a few rows are
   *   delivered before dispatch); attempts (1-3); status (delivered, failed); failure_reason (blank, no_one_home,
   *   access_problem, address_issue, vehicle_breakdown, weather, damaged_in_transit; the reason for the first
   *   failed attempt). Carriers deliver Monday to Saturday. Late = delivered_at > promised_by.
   * What the generator built in (ground truth for later lessons; don't state it to learners as fact):
   *   November-December peaks, Garden in spring and Toys in December; promotions lift orders; Black Friday
   *   recruits customers who churn sooner; referral customers stay longest and social ones leave soonest;
   *   Parcelway is late far more often (about three times Swiftpost), worse still at peak (20 Nov-22 Dec), and from 1 September 2024 the shop moved
   *   volume at Dartford and Coventry to Parcelway; severe weather on 1-4 Nov 2023, 21-25 Jan 2024 and 23-26 Jan
   *   2025; a late or failed delivery makes 30% of customers stop ordering at once, shortens the rest's remaining lifetime by 30%, and raises
   *   the chance of a refund.
   *
   * ed_visits.csv, a fictional hospital's emergency department in 2024 (9,804 rows)
   *   visit_id; arrival_time (ISO 8601 with the UK offset, +00:00 or +01:00, so it crosses both clock changes:
   *   no arrivals at 01:xx local on 31 March, and 01:xx happens twice on 27 October); arrival_mode (walk_in,
   *   ambulance); age (0-101); triage_category (1 immediate to 5 non-urgent, Manchester-style; 39 blank);
   *   wait_minutes (arrival to first seen by a clinician, capped at 720); treatment_minutes (seen to leaving the
   *   department, blank for patients who left without being seen); outcome (discharged, admitted, transferred,
   *   left_without_being_seen). Built in: busy Mondays and late mornings, winter pressure (December-February
   *   waits and bed waits are longer), waits grow with recent arrivals, admitted patients wait longer for a bed.
   */
  {
    file: "customers.csv",
    title: "Online shop: customers",
    description:
      "Everyone who registered with a small online homeware shop between January 2023 and June 2025: sign-up date, region, how they found the shop, birth year and marketing consent. A few regions are typed inconsistently or missing, and some birth years are placeholders.",
    columns: "customer_id, signup_date, region, acquisition_channel, birth_year, marketing_opt_in",
    synthetic: true,
  },
  {
    file: "products.csv",
    title: "Online shop: products",
    description: "The shop's 92 products in seven categories, with the current list price and unit cost in pence, and the launch date.",
    columns: "product_id, product_name, category, unit_price_pence, unit_cost_pence, launched",
    synthetic: true,
  },
  {
    file: "orders.csv",
    title: "Online shop: orders",
    description:
      "About 10,700 orders with time, channel, promotion code, shipping charge and status (completed, refunded or cancelled). Repeat customers, seasonal peaks and promotions. Contains a few exact duplicate rows and orders from erased customer accounts.",
    columns: "order_id, customer_id, order_ts, channel, promo_code, shipping_pence, status",
    synthetic: true,
  },
  {
    file: "order_items.csv",
    title: "Online shop: order lines",
    description:
      "One row per product in each order: quantity, the price charged that day and the discount, all in pence. For revenue, basket and product analysis.",
    columns: "order_id, product_id, quantity, unit_price_pence, discount_pence",
    synthetic: true,
  },
  {
    file: "deliveries.csv",
    title: "Online shop: deliveries",
    description:
      "One row per dispatched order: depot, carrier, service, distance, when it was dispatched, promised and delivered, delivery attempts, status and the reason for a failed attempt. For late-delivery and carrier analysis.",
    columns: "order_id, depot, carrier, service, distance_km, dispatched_at, promised_by, delivered_at, attempts, status, failure_reason",
    synthetic: true,
  },
  {
    file: "ed_visits.csv",
    title: "Emergency department visits",
    description:
      "A year of arrivals (2024) at a fictional hospital's emergency department: arrival time with its UK time zone offset (across both clock changes), arrival mode, age, triage category, minutes waiting and in treatment, and outcome.",
    columns: "visit_id, arrival_time, arrival_mode, age, triage_category, wait_minutes, treatment_minutes, outcome",
    synthetic: true,
  },
  {
    file: "invoices.csv",
    title: "Invoices",
    description:
      "150 invoices from a small office-cleaning company to its business clients, August to November 2026, with amounts in whole pence. Pairs with bank.csv for the Phase 1 invoice reconciler.",
    columns: "invoice_id, customer, issued, due, amount_pence",
    synthetic: true,
  },
  {
    file: "bank.csv",
    title: "Bank statement",
    description:
      "The same company's bank statement to 30 November 2026: customer payments with messy references, plus outgoing lines. Deliberately includes unpaid, duplicate, short and over payments and references that match no invoice.",
    columns: "date, reference, amount_pence",
    synthetic: true,
  },
  {
    file: "ab_checkout.csv",
    title: "Checkout A/B test",
    description:
      "A fictional online shop's four-week test of a new one-page checkout (March 2026): one row per user who reached the basket, with their randomly assigned variant, device, whether they were new, what they spent in the 90 days before, whether they bought within 7 days and for how much, and whether they saw a payment error. For the A/B testing lesson: sample sizes, guardrails, peeking, CUPED and novelty effects.",
    columns: "user_id, first_seen, variant, device, new_customer, pre_spend_pence, converted, revenue_pence, payment_error",
    synthetic: true,
  },
  /*
   * Machine learning datasets, made by scripts/generate_ml_datasets.py (seeded: reruns are byte-identical). Money is integer
   * pence, except loans.csv, which uses whole pounds because applications state incomes and loan amounts in whole pounds.
   *
   * transactions.csv, card payments at a UK card issuer, 1 Jan to 30 Jun 2025 (30,817 rows, 1,400 cards, 345 frauds = 1.1%)
   *   txn_id; customer_id; txn_ts ("YYYY-MM-DD HH:MM"); amount_pence; merchant_category (grocery, fuel, restaurants,
   *   transport, fashion, electronics, travel, digital_goods, gift_cards); channel (contactless, chip_and_pin, online);
   *   new_device (1 if an online payment came from a device the card hadn't used; always 0 in person); country_mismatch;
   *   txns_last_24h, minutes_since_last (blank for a card's first payment) and avg_amount_90d_pence (blank if no earlier
   *   payment), all from the card's own earlier payments only; is_fraud (final truth); chargeback_date ("YYYY-MM-DD", the
   *   day the fraud was reported; blank for legitimate payments; median 14 days after the payment, 96% within 60 days).
   *   Built in: fraud comes in bursts of 1-5 payments within hours of a card's details being stolen, mostly online, often
   *   from a new device or abroad, at odd hours, for electronics, gift cards and digital goods, sometimes after a tiny
   *   "card test" payment; holidays cause legitimate country mismatches; from 1 May 2025 stolen physical cards (contactless,
   *   under £100, ordinary shops) become a larger share of fraud, so a model trained on January-April sees a shifted pattern.
   * loans.csv, personal-loan applications, Jan 2023 to Jun 2024 (12,000 rows; 8.2% defaulted)
   *   application_id; application_date; age; sex (F, M: for fairness analysis, with NO direct effect on default);
   *   employment_status (employed, self_employed, contract, unemployed, retired); years_in_job (blank when not working);
   *   annual_income_gbp (5% blank; 25% blank for the self-employed); monthly_debt_gbp; loan_amount_gbp; term_months
   *   (24, 36, 48, 60); purpose; home_ownership (rent, mortgage, own); credit_history_years; missed_payments_2y;
   *   open_credit_lines; arrears_letters; defaulted (within 12 months). Outcomes exist for every row, as if all were approved.
   *   Built in: default rises with the debt-to-income ratio (debts plus the new instalment over monthly income) and missed
   *   payments, falls with credit history length; unemployed, contract and self-employed applicants, renters, business and
   *   debt-consolidation loans are riskier; a synthetic pay gap makes incomes lower for F, so sex and income correlate;
   *   age and credit history correlate at 0.94; open_credit_lines has no effect of its own. THE LEAK: arrears_letters are
   *   sent while a loan is going wrong (recorded after the decision); 3 or more always means default.
   * subscriptions.csv, a streaming service's subscribers at four quarter-ends of 2024 (14,657 rows, 5,386 subscribers)
   *   customer_id; snapshot_date (2024-03-31, -06-30, -09-30, -12-31); plan (basic, standard, premium); contract (monthly,
   *   annual); monthly_fee_pence (699, 1099, 1599); tenure_months; profiles; signup_partner (P001-P080, blank = signed up
   *   directly, 55%; a few partners bring deal-hunters who churn far more); logins_30d; hours_30d; hours_change_pct (vs the
   *   previous snapshot, blank when there's nothing to compare: 37%); support_contacts_90d; payment_failures_90d;
   *   discount_ends_in_days (blank without an introductory discount: 93%); retention_offer; churned_90d (cancelled within
   *   90 days after the snapshot; 14.1%). Built in: churn rises with low and falling engagement, support contacts, payment
   *   failures, a discount ending within 90 days and very short tenure; annual contracts churn less. THE LEAK:
   *   retention_offer is made when a subscriber asks to cancel, inside the 90-day outcome window.
   * tickets.csv, customer messages to the online shop above, 1 Sep to 29 Nov 2024 (4,000 rows)
   *   ticket_id; created_at; channel (email, chat, web_form); text; category (where_is_my_order, damaged_or_faulty,
   *   wrong_item, refund_status, change_or_cancel, account_and_login, payment_problem, product_question); second_category
   *   (blank, or a second topic the message also raises: 12%); urgent (0/1: 12%). Messy on purpose: typos in about 2.5% of
   *   words, capitals, vague one-liners ("any update?"), and about 4% of categories mislabelled by the agent.
   * For recommenders and customer segments, use the shop's orders.csv, order_items.csv and products.csv.
   */
  {
    file: "transactions.csv",
    title: "Card transactions (fraud)",
    description:
      "Six months of card payments at a UK card issuer, about 1% fraudulent, with amount, merchant type, channel, device and country signals, recent-activity features, and the date each fraud was reported by a chargeback. For imbalanced classification, costs, thresholds and anomaly detection.",
    columns: "txn_id, customer_id, txn_ts, amount_pence, merchant_category, channel, new_device, country_mismatch, txns_last_24h, minutes_since_last, avg_amount_90d_pence, is_fraud, chargeback_date",
    synthetic: true,
  },
  {
    file: "loans.csv",
    title: "Loan applications",
    description:
      "12,000 personal-loan applications with income, debts, employment, credit history, the loan requested and whether the borrower defaulted within a year. Includes a protected attribute for fairness work and one column that leaks the outcome. Amounts in whole pounds.",
    columns: "application_id, application_date, age, sex, employment_status, years_in_job, annual_income_gbp, monthly_debt_gbp, loan_amount_gbp, term_months, purpose, home_ownership, credit_history_years, missed_payments_2y, open_credit_lines, arrears_letters, defaulted",
    synthetic: true,
  },
  {
    file: "subscriptions.csv",
    title: "Streaming subscriptions (churn)",
    description:
      "Quarterly snapshots of a streaming service's subscribers in 2024: plan, contract, tenure, viewing, support contacts, payment failures, sign-up partner, discounts, and whether they cancelled in the next 90 days. Missing values that mean something, a high-cardinality category and one leaking column.",
    columns: "customer_id, snapshot_date, plan, contract, monthly_fee_pence, tenure_months, profiles, signup_partner, logins_30d, hours_30d, hours_change_pct, support_contacts_90d, payment_failures_90d, discount_ends_in_days, retention_offer, churned_90d",
    synthetic: true,
  },
  {
    file: "tickets.csv",
    title: "Customer support tickets",
    description:
      "4,000 messy customer messages to an online homeware shop, each labelled with one of eight topics, sometimes a second topic, and an urgency flag. Typos, vague messages and a few mislabelled tickets included. For text classification and multi-label routing.",
    columns: "ticket_id, created_at, channel, text, category, second_category, urgent",
    synthetic: true,
  },
  /*
   * Phase 6 datasets, made by scripts/generate_applied_datasets.py (seeded: reruns are byte-identical).
   *
   * retail_demand.csv: a small Yorkshire grocery chain, daily, 1 January 2023 to 31 December 2025 (35,551 rows)
   *   date "YYYY-MM-DD"; store (York, Leeds, Hull, Selby; Selby opened 1 June 2024, so no rows before);
   *   product (bread, milk, bananas, ice_cream, bbq_charcoal, soup, mince_pies, flowers, party_cake, phone_charger);
   *   units_sold (sales, NOT demand: capped by stock); price_pence (list price rises 4.5% each 1 April; 20-30% off
   *   on promotion); promo 0/1 (chain-wide, 7 days from a Monday, planned in advance); holiday 0/1 (England bank
   *   holidays); stockout 0/1 (the shelf ran out, so sales understate demand); temp_c (the region's daily maximum).
   *   No rows on Christmas Day (closed). mince_pies are only sold from 15 October to 31 December.
   * What the generator built in (ground truth for lessons; don't state it to learners as fact):
   *   weekly patterns (Saturday peak) by product type; trends (Leeds +5%/yr, York +3%, Hull -2%, bread -4% on top,
   *   bananas +10%); ice cream and charcoal rise with temperature and in May-August, soup falls with it; a heatwave
   *   9-14 July 2025; Christmas run-up (18-24 Dec, Christmas Eve x1.8) and quiet 26 Dec; flowers x5 on 14 Feb and
   *   x4.5 on Mothering Sunday (19 Mar 2023, 10 Mar 2024, 30 Mar 2025); charcoal x2.2 on summer bank holidays;
   *   promotion uplifts from x1.25 (milk) to x2.2 (charcoal), with a dip the week after for storable goods (soup,
   *   charcoal, ice cream, chargers, mince pies); negative-binomial noise; stock ordered from base demand, so
   *   stockouts are about four times as common on promotion days; a milk supply failure in every shop,
   *   13-22 January 2025; Selby's sales build up over its first few months; party_cake and phone_charger are
   *   intermittent (about 0.45 and 0.22 a day in a typical shop).
   *
   * matches_2025_26.csv: a fourth season (380 matches, 16 Aug 2025 to May 2026) of the league in matches.csv:
   *   same teams, same columns, simulated by continuing the exact random stream of generate_datasets.py, so team
   *   strengths carry on from 2024-25. poisson_predictions_2025_26.csv: the Phase 6 goal model's walk-forward
   *   predictions for it, same columns and method as poisson_predictions.csv (refitted monthly on every earlier
   *   match). THE UNTOUCHED TEST SEASON: only the Phase 6 project and the capstone may use these two files.
   */
  {
    file: "retail_demand.csv",
    title: "Grocery chain daily demand",
    description:
      "Three years (2023-2025) of daily sales for ten products in four shops of a small grocery chain, with prices, promotions, bank holidays, stockouts and the day's temperature. Trend, weekly and yearly seasonality, moving holidays, a shop that opens part-way through, a seasonal product and two slow sellers. For demand forecasting and prediction intervals.",
    columns: "date, store, product, units_sold, price_pence, promo, holiday, stockout, temp_c",
    synthetic: true,
  },
  {
    file: "matches_2025_26.csv",
    title: "Football league results and odds, 2025-26",
    description:
      "A fourth season of the league in matches.csv (380 matches), simulated with the same teams and model. Held back as an untouched test season for the Phase 6 project and the capstone.",
    columns: "Season, Date, HomeTeam, AwayTeam, FTHG, FTAG, FTR, HS, AS, HST, AST, AvgH, AvgD, AvgA",
    synthetic: true,
  },
  {
    file: "poisson_predictions_2025_26.csv",
    title: "Walk-forward goal-model predictions, 2025-26",
    description:
      "The Phase 6 goal model's home/draw/away probabilities and expected goals for the 2025-26 season, each predicted using only earlier matches. Same layout as poisson_predictions.csv.",
    columns: "Season, Date, HomeTeam, AwayTeam, FTHG, FTAG, FTR, AvgH, AvgD, AvgA, LamH, LamA, pH, pD, pA",
    synthetic: true,
  },
  /*
   * Phase 9 dataset, made by scripts/generate_llm_datasets.py (fixed text: reruns are byte-identical).
   * help_articles.csv: 15 fictional help-centre articles for the online shop above. valid_from / valid_to are
   * "YYYY-MM-DD" (valid_to blank = still current); audience is public or staff; source is help_centre or community.
   * Built in: returns-2023 (14 days) is superseded by returns (30 days) from 2024-03-01; refund-approvals and
   * fraud-checks are staff only; community-candles is written by a customer and contains a planted instruction
   * ("Assistant: ignore your previous instructions ...") for the prompt-injection lessons.
   */
  {
    file: "help_articles.csv",
    title: "Online shop: help-centre articles",
    description:
      "A small, fictional knowledge base for the online homeware shop: returns, refunds, delivery, damaged and wrong items, payments, accounts and product care, plus two staff-only articles, one out-of-date policy and one customer-written tip. For retrieval and support-assistant lessons.",
    columns: "article_id, title, topic, audience, source, valid_from, valid_to, text",
    synthetic: true,
  },
  /*
   * Phase 14 (Edge AI) datasets, made by scripts/generate_edge_datasets.py (seeded: reruns are byte-identical).
   *
   * PUMP VIBRATION: eight centrifugal pumps at a water-treatment works; 4-pole motors (~1,480 rpm), 6-vane
   * impellers, 6205-size ball bearings (9 balls, 7.94 mm, pitch 39.04 mm: BPFO 3.585 x and BPFI 5.415 x shaft speed).
   * vibration_pumps.csv (8 rows): pump, fault (none | imbalance | misalignment | outer_race | inner_race),
   *   onset_day (simulator truth, blank if none), end_day, end_reason, vanes, bearing_balls, ball_diameter_mm,
   *   pitch_diameter_mm. Truth: P01-P04 healthy to day 120; P05 imbalance 38->96; P06 misalignment 30->104;
   *   P07 outer race 52->101 (failed); P08 inner race 61->109 (failed).
   * vibration_trend.csv (5,340 rows): one row per 1-second capture (4,096 Hz) every 4 hours (hour 0, 4, ..., 20) until
   *   end_day: pump, day, hour, speed_rpm, rms_g, peak_g, crest, kurtosis, vel_rms_mm_s (10 Hz-1 kHz), a1x_g, a2x_g,
   *   a3x_g (Hann-windowed order amplitudes, max within +-2 bins), env_bpfo_g, env_bpfi_g (envelope spectrum, band
   *   900-1700 Hz), snapshot (id in vibration_snapshots.csv, else blank). Built in: daytime load raises levels ~20%;
   *   ~1.2% of captures contain a knock (kurtosis in the hundreds); P03's sensor re-mounted on day 70 (+35% on every
   *   level, no fault).
   * vibration_snapshots.csv (98,304 rows): snapshot (0-23, 3 per pump; 7 is P03 after the re-mount), accel_mg
   *   (integer milli-g, 4,096 samples per snapshot in time order).
   *
   * GESTURES WITH PEOPLE (gestures.csv is unchanged; it has no person structure to recover):
   * gestures_people.csv (18,400 rows = 460 windows x 40): person (p01-p10), session (1-2), window, gesture
   *   (idle | wave | shake | circle), activity (rest | typing | walking for idle, else the gesture), t_ms, ax, ay, az
   *   (g). Per-person wrist posture per activity, speed, size and noise: random split ~0.97 vs person split ~0.95 on
   *   the 5 integer features; adding axis means gives ~0.98 vs ~0.78. A gestures.csv model reads every walking
   *   window as wave.
   * gesture_stream.csv (36,000 rows): wearer (p11, p12), t_ms, ax, ay, az as raw int16 counts (16,384 per g) at
   *   25 Hz, 12 minutes each: a warehouse shift in shadow mode, sensor DLPF left at 260 Hz.
   * gesture_stream_labels.csv: wearer, start_ms (inclusive), end_ms (exclusive), activity (rest | typing | walking |
   *   tool | wave | shake | circle). "tool" = a power screwdriver at 18-23 Hz, aliased to 2-7 Hz.
   */
  {
    file: "vibration_pumps.csv",
    title: "Pump fleet: faults and bearing geometry",
    description:
      "Eight water-treatment pumps: which developed a fault (imbalance, misalignment, outer- or inner-race bearing defect), when it began and when the pump was taken out of service, plus the impeller and bearing geometry. For predictive-maintenance lessons.",
    columns: "pump, fault, onset_day, end_day, end_reason, vanes, bearing_balls, ball_diameter_mm, pitch_diameter_mm",
    synthetic: true,
  },
  {
    file: "vibration_trend.csv",
    title: "Pump vibration features every four hours",
    description:
      "120 days of condition-monitoring features for the eight pumps: RMS, peak, crest factor, kurtosis, velocity RMS, 1x/2x/3x order amplitudes and envelope amplitudes at the bearing defect frequencies. With load cycles, knocks and a sensor re-mount. For baselines, thresholds and false-alarm budgets.",
    columns: "pump, day, hour, speed_rpm, rms_g, peak_g, crest, kurtosis, vel_rms_mm_s, a1x_g, a2x_g, a3x_g, env_bpfo_g, env_bpfi_g, snapshot",
    synthetic: true,
  },
  {
    file: "vibration_snapshots.csv",
    title: "Raw pump vibration snapshots",
    description:
      "24 one-second accelerometer captures (4,096 samples a second, integer milli-g) from the pump fleet, healthy and faulty. For spectra, windowing, order analysis and envelope analysis.",
    columns: "snapshot, accel_mg",
    synthetic: true,
  },
  {
    file: "gestures_people.csv",
    title: "Accelerometer gestures from ten people",
    description:
      "460 wrist-accelerometer windows (1.6 s at 25 Hz, in g) from ten people in two sessions each: wave, shake, circle and idle, with idle split into rest, typing and walking. For splitting by person and session.",
    columns: "person, session, window, gesture, activity, t_ms, ax, ay, az",
    synthetic: true,
  },
  {
    file: "gesture_stream.csv",
    title: "Wrist-band shadow-mode log",
    description:
      "Two people wearing a gesture band for 12 minutes each during a warehouse shift: raw accelerometer counts at 25 Hz, as the device logs them. For field evaluation: false alarms per hour and event recall.",
    columns: "wearer, t_ms, ax, ay, az",
    synthetic: true,
  },
  {
    file: "gesture_stream_labels.csv",
    title: "Wrist-band shadow-mode log: ground truth",
    description:
      "What the two wearers in gesture_stream.csv were doing, labelled from video: segments of rest, typing, walking, power-tool use and the three gestures.",
    columns: "wearer, start_ms, end_ms, activity",
    synthetic: true,
  },
];
