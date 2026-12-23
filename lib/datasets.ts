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
];
