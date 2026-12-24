---
title: Observability
summary: Find out what a running service is doing, and why it's slow or failing, without guessing. Structured JSON logs with request ids carried by contextvars, the RED metrics, histograms and percentiles computed from buckets, Prometheus, traces and OpenTelemetry, SLOs and error budgets, alerts worth waking up for, and an incident worked through from page to postmortem.
minutes: 80
kind: lesson
---

A rail-ticketing company sells train tickets through its app and a public API that travel sites use. On a Friday evening, a travel site's engineers email: "your journey search has been slow and timing out for twenty minutes". The team looks at its dashboard. Average response time is up a bit, to around 300 ms, which is slower but hardly alarming; every health check is green; CPU is fine. The logs are a wall of lines like `INFO search ok`. Nobody can say which requests are suffering, since when, or why, and the only theory anyone has is "the database?".

**Observability** is being able to answer questions like those from the outside, from what the running system emits, without shipping new code to find out. It rests on three kinds of signal:

| Signal | Answers | Costs |
| --- | --- | --- |
| **Logs**: one record per event | What exactly happened to *this* request? | Volume: every request writes several lines |
| **Metrics**: numbers aggregated over time | How many, how fast, how often failing, for everyone? | Cheap per request; expensive per *label value* |
| **Traces**: the timed steps of one request, across services | Where did *this* request spend its time? | Usually sampled: you keep some, not all |

This lesson builds each one from the standard library first, so you see what the tools do, then shows the tools: Prometheus for metrics and OpenTelemetry for traces. It ends with the evening above, worked through from the first alert to the fix. You'll need the request-id middleware from [Configuration, logging and deployment](/learn/backend/deployment) and the query counting from [Query performance and migrations](/learn/backend/query-performance-and-migrations).

## Structured logs

A log line written for a human, `search ok for LDS-KGX in 812ms`, is hard to search by machine: which part is the route, which the duration? A **structured** log writes each event as one JSON object, with named fields, so a log platform can answer "every search slower than a second, for this travel site, since 18:40" directly.

The fields every line needs are the time, the level, the message and the **request id**, so all the lines from one request can be found together. Passing the id as an argument through every function is hopeless. Python's `contextvars` solves it: a `ContextVar` holds a value for the current request, the middleware sets it, and anything that runs during that request, however deep, can read it. Each request (and each asyncio task, which copies the context when it starts) sees its own value, so concurrent requests don't mix up their ids.

```python
import asyncio
import json
import logging
import sys
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, Request

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
REDACT = {"password", "authorization", "card_number", "api_key"}

class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        for key, value in getattr(record, "fields", {}).items():      # log.info("...", extra={"fields": {...}})
            entry[key] = "[redacted]" if key.lower() in REDACT else value
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info).splitlines()[-1]
        return json.dumps(entry)

handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
log = logging.getLogger("tickets")
log.handlers[:] = [handler]
log.setLevel(logging.INFO)
log.propagate = False

app = FastAPI()

@app.middleware("http")
async def request_context(request: Request, call_next):
    token = request_id_var.set(request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12])
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id_var.get()
        return response
    finally:
        request_id_var.reset(token)

async def price_journey(origin, destination):
    """Deep inside the code: no request id passed in, yet every line carries it."""
    log.info("pricing", extra={"fields": {"origin": origin, "destination": destination, "fares_checked": 14}})
    await asyncio.sleep(0.01)
    return 4250

@app.get("/journeys/search")
async def search(origin: str, destination: str):
    async with asyncio.TaskGroup() as tg:                      # tasks inherit the request's context
        price = tg.create_task(price_journey(origin, destination))
    log.info("search done", extra={"fields": {"price_pence": price.result(), "api_key": "pk_live_123"}})
    return {"price_pence": price.result()}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    await asyncio.gather(
        client.get("/journeys/search", params={"origin": "LDS", "destination": "KGX"}, headers={"X-Request-ID": "req-aaa"}),
        client.get("/journeys/search", params={"origin": "MAN", "destination": "EUS"}, headers={"X-Request-ID": "req-bbb"}),
    )
print("outside a request, request_id is", request_id_var.get())
try:
    1 / 0
except ZeroDivisionError:
    log.exception("refund calculation failed", extra={"fields": {"booking": "BK-55120"}})
```

The two requests ran at the same time and their lines interleave, but every line carries the right id, including the one written from inside a separate task. The API key was redacted on its way out: never log passwords, tokens, keys or card numbers, and think twice about personal data (names, emails, addresses), which log platforms keep for weeks and many people can read.

Habits that make logs useful:

- **Levels mean something.** `ERROR` is "someone may need to act", `WARNING` "unusual but handled", `INFO` "normal business events", `DEBUG` off in production.
- **One event, one line**, with the numbers as fields (`duration_ms`, `queries`, `status`) rather than inside the message, so they can be filtered and summed.
- **Log at the edges**: one line per request (method, route, status, duration, request id), plus lines for decisions and failures. A line per loop iteration costs money and hides the important ones.
- **Write to standard output** and let the platform collect it. Libraries such as **structlog** do all of the above with less code, and the request-id middleware stays the same.

## Metrics: rate, errors, duration

Logs tell you about one request. To see the whole service at a glance you need numbers aggregated over time. For anything that serves requests, three per route cover most questions; Tom Wilkie called them the **RED** metrics:

- **Rate**: requests per second.
- **Errors**: failed requests per second (or as a fraction of the rate).
- **Duration**: how long requests take, as a distribution, not an average.

(For resources such as a database or a queue, Brendan Gregg's **USE** method asks the matching questions: utilisation, saturation, errors. A job queue's depth and the age of its oldest job, from [Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks), are saturation metrics.)

Prometheus, the most common metrics system, uses three main types. A **counter** only goes up (requests served, errors); the monitoring system works out rates from how fast it rises. A **gauge** goes up and down (open WebSocket connections, queue depth). A **histogram** counts observations into **buckets** ("how many requests took at most 50 ms, at most 100 ms, ...") plus a running sum and count. The cell builds the counter and histogram behind a middleware, labels them by **route template** (`/journeys/{journey_id}`, not `/journeys/88213`), and prints them in Prometheus's text format, which is what a `/metrics` endpoint serves:

```python
import asyncio
import random
import time
from bisect import bisect_left
from collections import defaultdict

import httpx
from fastapi import FastAPI, HTTPException, Request

class Counter:
    def __init__(self, name):
        self.name, self.values = name, defaultdict(int)
    def inc(self, **labels):
        self.values[tuple(sorted(labels.items()))] += 1

class Histogram:
    BUCKETS = (0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, float("inf"))
    def __init__(self, name):
        self.name = name
        self.counts = defaultdict(lambda: [0] * len(self.BUCKETS))
        self.sums = defaultdict(float)
    def observe(self, value, **labels):
        key = tuple(sorted(labels.items()))
        self.counts[key][bisect_left(self.BUCKETS, value)] += 1      # the first bucket whose bound is >= value
        self.sums[key] += value

def exposition(counter, histogram):
    lines = []
    for key, value in sorted(counter.values.items()):
        labels = ",".join(f'{k}="{v}"' for k, v in key)
        lines.append(f"{counter.name}{{{labels}}} {value}")
    for key, counts in sorted(histogram.counts.items()):
        labels = ",".join(f'{k}="{v}"' for k, v in key)
        running = 0
        for bound, count in zip(histogram.BUCKETS, counts):            # buckets are cumulative in the output
            running += count
            le = "+Inf" if bound == float("inf") else bound
            lines.append(f'{histogram.name}_bucket{{{labels},le="{le}"}} {running}')
        lines.append(f"{histogram.name}_sum{{{labels}}} {histogram.sums[key]:.3f}")
        lines.append(f"{histogram.name}_count{{{labels}}} {running}")
    return "\n".join(lines)

REQUESTS = Counter("http_requests_total")
DURATION = Histogram("http_request_duration_seconds")
app = FastAPI()

@app.middleware("http")
async def red_metrics(request: Request, call_next):
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        template = route.path if route else "unmatched"             # never the raw path: ids would explode the labels
        REQUESTS.inc(method=request.method, route=template, status=str(status))
        DURATION.observe(time.perf_counter() - start, route=template)

@app.get("/journeys/{journey_id}")
async def journey(journey_id: int):
    await asyncio.sleep(0.002)
    if journey_id % 10 == 0:
        raise HTTPException(status_code=404, detail="No such journey")
    return {"id": journey_id}

@app.get("/stations")
async def stations():
    return ["LDS", "KGX", "MAN", "EUS"]

rng = random.Random(8)
async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    for _ in range(40):
        await client.get(f"/journeys/{rng.randint(1, 99_999)}")
    for _ in range(10):
        await client.get("/stations")
print(exposition(REQUESTS, DURATION))
```

Fifty requests for different journey ids produced one series per route and status, not fifty. That's the most important rule of metrics: **every distinct combination of label values is a separate time series**, stored and queried for as long as you keep metrics. Labels with a handful of values (route, method, status class, region) are fine. Labels with unbounded values (user id, journey id, raw URL, error message) create a series per value, a problem known as **high cardinality**, and can run up a large bill or take the metrics system down. Per-user and per-request detail belongs in logs and traces.

## Percentiles, and why the average lies

Here are twenty thousand journey searches. Most take around 80 ms; 3% hit a slow path and take over a second:

```python
import numpy as np

rng = np.random.default_rng(14)
n = 20_000
fast = rng.lognormal(np.log(0.080), 0.35, n)
slow_path = rng.random(n) < 0.03
latency = np.where(slow_path, rng.lognormal(np.log(1.4), 0.3, n), fast)

print(f"mean {latency.mean() * 1000:6.0f} ms")
for q in [50, 90, 95, 99, 99.9]:
    print(f"p{q:<4} {np.percentile(latency, q) * 1000:6.0f} ms")
print(f"requests over 1 s: {(latency > 1).mean():.1%}")
```

The mean says "126 ms, fine". The 99th percentile (**p99**: 99% of requests are faster than this) says one search in a hundred takes about one and a half seconds. A user who searches ten times in a session has about a one-in-ten chance of hitting it at least once, and the travel sites calling the API thousands of times a minute hit it constantly. Averages blend the fast majority with the slow minority and hide the minority. Use the median (p50) for "typical", and p95 or p99 for "how bad does it get".

Storing every request's latency to compute exact percentiles is too expensive, so metrics systems keep the histogram's bucket counts and *estimate* a percentile from them: find the bucket the percentile falls in, and assume observations are spread evenly inside it. That's what Prometheus's `histogram_quantile` does:

```python
import math

import numpy as np

rng = np.random.default_rng(14)
n = 20_000
latency = np.where(rng.random(n) < 0.03, rng.lognormal(np.log(1.4), 0.3, n), rng.lognormal(np.log(0.080), 0.35, n))

def bucket_counts(values, bounds):
    """Cumulative counts: how many values are <= each bound (the last bound is infinity)."""
    return [int((values <= b).sum()) for b in bounds]

def quantile_from_buckets(q, bounds, cumulative):
    total = cumulative[-1]
    rank = q * total
    for i, (bound, count) in enumerate(zip(bounds, cumulative)):
        if count >= rank:
            if math.isinf(bound):
                return bounds[i - 1]                       # can't interpolate into +Inf: return the last finite bound
            lower = bounds[i - 1] if i else 0.0
            below = cumulative[i - 1] if i else 0
            return lower + (bound - lower) * (rank - below) / (count - below)

coarse = [0.1, 0.25, 0.5, 1.0, 2.5, math.inf]
fine = [0.05, 0.075, 0.1, 0.15, 0.25, 0.5, 1.0, 1.25, 1.5, 2.0, 2.5, math.inf]
for q in [0.5, 0.95, 0.99]:
    exact = np.quantile(latency, q)
    est_coarse = quantile_from_buckets(q, coarse, bucket_counts(latency, coarse))
    est_fine = quantile_from_buckets(q, fine, bucket_counts(latency, fine))
    print(f"p{q * 100:g}: exact {exact * 1000:5.0f} ms   coarse buckets {est_coarse * 1000:5.0f} ms   fine buckets {est_fine * 1000:5.0f} ms")

# Two servers: one healthy, one small and degraded
a, b = latency[:18_000], latency[18_000:] * 4                # the second server has a tenth of the traffic and is degraded
avg_of_p99s = (np.quantile(a, 0.99) + np.quantile(b, 0.99)) / 2
merged = [x + y for x, y in zip(bucket_counts(a, fine), bucket_counts(b, fine))]
print(f"\naverage of two servers' p99: {avg_of_p99s * 1000:.0f} ms")
print(f"p99 of the merged buckets:   {quantile_from_buckets(0.99, fine, merged) * 1000:.0f} ms")
print(f"true p99 of all requests:    {np.quantile(np.concatenate([a, b]), 0.99) * 1000:.0f} ms")
```

Two lessons from this cell:

- **Bucket boundaries decide accuracy.** The estimate can only be as good as the buckets around the percentile you care about. With coarse buckets the p99 estimate is out by hundreds of milliseconds; put boundaries near your latency target (if the goal is "under 300 ms", have a bucket at 0.3). Prometheus's default boundaries run from 5 ms to 10 s, made for typical web services. Newer "native" (exponential) histograms in Prometheus and OpenTelemetry choose boundaries automatically and are much more precise.
- **You can't average percentiles.** The average of the two servers' p99s isn't the p99 of all requests. Bucket counts *can* be added, so add the buckets across servers first, then compute the percentile, as the query in the next section does.

## Prometheus

**Prometheus** scrapes each service's `/metrics` endpoint every 15 to 60 seconds and stores the numbers; **Grafana** draws dashboards from them. The official `prometheus_client` package replaces the classes above. It isn't available in the browser, so this is static (written against `prometheus_client` 0.27):

```python static
import time

from fastapi import FastAPI, Request
from prometheus_client import Counter, Histogram, make_asgi_app

REQUESTS = Counter("http_requests_total", "Requests served", ["method", "route", "status"])
DURATION = Histogram("http_request_duration_seconds", "Request duration", ["route"],
                     buckets=(0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0))

app = FastAPI()
app.mount("/metrics", make_asgi_app())              # serve it only on an internal port or behind auth

@app.middleware("http")
async def red_metrics(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    template = route.path if route else "unmatched"
    REQUESTS.labels(request.method, template, str(response.status_code)).inc()
    DURATION.labels(template).observe(time.perf_counter() - start)
    return response
```

Each Uvicorn worker is a separate process with its own counters, and a scrape reaches only one of them. Either run one worker per container (and let Prometheus scrape every container), or use `prometheus_client`'s multiprocess mode, which needs the `PROMETHEUS_MULTIPROC_DIR` environment variable and a collector set up as its documentation describes.

Dashboards and alerts are written in **PromQL**. The queries you'll use most:

```text
# Requests per second, per route, averaged over 5 minutes
sum by (route) (rate(http_requests_total[5m]))

# Fraction of requests failing with a 5xx
sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))

# p99 latency per route: add up the buckets across all servers first, then estimate
histogram_quantile(0.99, sum by (le, route) (rate(http_request_duration_seconds_bucket[5m])))
```

`rate()` turns an ever-rising counter into a per-second rate (and copes with counters resetting when a process restarts). Hosted alternatives such as Grafana Cloud, Datadog, New Relic and Honeycomb accept the same data, or OpenTelemetry's, so the instrumentation outlives the choice of vendor.

## Traces

Metrics say journey search is slow; logs say which requests were slow. A **trace** says where the time went. It's a tree of **spans**: each span is a named, timed operation (the whole request, a database query, a call to the fares service), with a parent. All spans of one request share a **trace id**, and when the request calls another service the ids travel in a header, so the second service's spans join the same tree. The W3C standard header is `traceparent: 00-<trace id, 32 hex>-<parent span id, 16 hex>-01`, where the last byte holds flags such as "sampled".

The cell builds a tiny tracer, using a `ContextVar` for the current span exactly as the logs used one for the request id, and a fake clock so the timings are repeatable. A search calls the fares service over HTTP (an `httpx.MockTransport` standing in for it), passing `traceparent`, and the fares service continues the same trace:

```python
import secrets
from contextlib import contextmanager
from contextvars import ContextVar

import httpx

class FakeClock:
    def __init__(self): self.ms = 0.0
    def work(self, ms): self.ms += ms

clock = FakeClock()
SPANS = []                                              # what an exporter would send to the tracing backend
current_span: ContextVar[dict | None] = ContextVar("current_span", default=None)

@contextmanager
def span(name, service, remote_parent=None, **attributes):
    parent = current_span.get()
    if parent:
        trace_id, parent_id = parent["trace_id"], parent["span_id"]
    elif remote_parent:                                 # continuing a trace from another service
        _, trace_id, parent_id, _ = remote_parent.split("-")
    else:
        trace_id, parent_id = secrets.token_hex(16), None
    s = {"trace_id": trace_id, "span_id": secrets.token_hex(8), "parent_id": parent_id,
         "name": name, "service": service, "start": clock.ms, "attributes": attributes}
    token = current_span.set(s)
    try:
        yield s
    finally:
        s["end"] = clock.ms
        current_span.reset(token)
        SPANS.append(s)

def traceparent():
    s = current_span.get()
    return f"00-{s['trace_id']}-{s['span_id']}-01"

# --- the fares service, at the other end of an HTTP call ---
def fares_service(request):
    with span("GET /fares", "fares", remote_parent=request.headers["traceparent"]):
        for leg in range(3):
            with span("SELECT fares", "fares", leg=leg):
                clock.work(4)
        with span("apply railcard discount", "fares"):
            clock.work(1)
    return httpx.Response(200, json={"price_pence": 4250})

fares = httpx.Client(transport=httpx.MockTransport(fares_service), base_url="http://fares")

# --- the search service ---
with span("GET /journeys/search", "search", origin="LDS", destination="KGX"):
    with span("SELECT timetable", "search"):
        clock.work(18)
    with span("call fares", "search"):
        fares.get("/fares", headers={"traceparent": traceparent()})
    with span("rank results", "search"):
        clock.work(3)

def waterfall(spans, scale=1.0):
    by_parent = {}
    for s in spans:
        by_parent.setdefault(s["parent_id"], []).append(s)
    def show(parent_id, depth):
        for s in sorted(by_parent.get(parent_id, []), key=lambda s: s["start"]):
            bar = " " * int(s["start"] * scale) + "#" * max(1, int((s["end"] - s["start"]) * scale))
            print(f"{'  ' * depth + s['name']:30} {s['service']:7} {s['end'] - s['start']:5.1f} ms |{bar}")
            show(s["span_id"], depth + 1)
    show(None, 0)

print("one trace id for both services:", {s["trace_id"] for s in SPANS} == {SPANS[0]["trace_id"]})
waterfall(SPANS)
```

The waterfall shows the shape of the request at a glance: the timetable query is the biggest single cost, and the fares call is three sequential queries that could be one. Tracing tools draw exactly this, across every service the request touched, and let you search for traces by attribute ("slowest searches from LDS in the last hour").

### OpenTelemetry

**OpenTelemetry** (OTel) is the vendor-neutral standard for traces, metrics and logs: an API you instrument your code with, an SDK that batches and exports the data, and automatic **instrumentations** for common libraries (FastAPI, httpx, SQLAlchemy, Redis, Celery) so you get spans for every request, outgoing call and query without writing them. You send the data over OTLP to a collector or a backend: Jaeger, Grafana Tempo, Honeycomb, Datadog and most other vendors accept it. Static here; written against `opentelemetry-sdk` 1.46 and `opentelemetry-instrumentation-fastapi` 0.67b2:

```python static
# pip install opentelemetry-sdk opentelemetry-exporter-otlp-proto-http opentelemetry-instrumentation-fastapi
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

provider = TracerProvider(resource=Resource.create({"service.name": "journey-search", "service.version": "2026.12.3"}))
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))    # sends to http://localhost:4318/v1/traces by default
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("journey_search")

app = FastAPI()
FastAPIInstrumentor.instrument_app(app)                                # a span for every request

@app.get("/journeys/search")
async def search(origin: str, destination: str):
    with tracer.start_as_current_span("rank results") as span:        # your own spans for the interesting steps
        span.set_attribute("journeys.candidates", 42)
        ...
```

In practice, set the exporter's endpoint and the sampling rate with the standard environment variables (`OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_TRACES_SAMPLER`), not in code. High-traffic services keep a fraction of traces (**head sampling**, decided when the request starts), or use a collector that keeps all slow and failed traces and a sample of the rest (**tail sampling**). Put the trace id in every log line too, as the request id is above, and you can jump from a log line to its trace and back.

## SLOs and error budgets

"Fast and reliable" isn't a target anyone can check. A **service level indicator** (SLI) is a measurable fraction of good events, such as "the proportion of search requests that return a non-5xx response in under 500 ms". A **service level objective** (SLO) is the target for it over a window: "99.5% over 30 days". The SLO is deliberately below 100%, because users can't tell 99.99% from 100% but engineers can tell what it costs, and the gap is the **error budget**: the number of bad events you can afford.

```python
requests_per_30_days = 52_000_000
slo = 0.995
budget = (1 - slo) * requests_per_30_days
print(f"error budget: {budget:,.0f} bad requests in 30 days ({budget / 30 / 24:,.0f} an hour on average)")

# Burn rate: how fast you're spending the budget. 1 means you'd spend exactly all of it in 30 days.
for bad_fraction in [0.005, 0.02, 0.10]:
    burn = bad_fraction / (1 - slo)
    print(f"{bad_fraction:5.1%} of requests bad -> burn rate {burn:4.1f} -> the whole budget gone in {30 / burn:4.1f} days")
```

The budget turns arguments into arithmetic. If a quarter of the month's budget went on one bad deploy, the team slows releases and spends the time on reliability; if the budget is barely touched, it can ship faster or run riskier experiments. The **burn rate** (the bad fraction divided by the allowed fraction) is the number alerts are built on.

## Alerts worth waking up for

An alert that pages someone at 3 a.m. should mean "users are being hurt now, and a person must act". Alerts on causes ("CPU over 80%", "one pod restarted") fire constantly without anyone being hurt, and people learn to ignore them, including the one that matters. Page on **symptoms** that threaten the SLO; send everything else to a ticket queue or a dashboard.

A simple rule such as "error rate over 1% for one minute" fails both ways: brief blips page people for nothing, and a steady 0.8% that will spend the whole month's budget never fires. Google's *Site Reliability Workbook* recommends **multi-window, multi-burn-rate** alerts instead: page when the budget is burning fast over a long window (so it's real) *and* over a short one (so it's still happening). The thresholds come from how much budget you'd accept losing before someone looks:

```python
slo_window_hours = 30 * 24
for budget_spent, long_window_h, short_window_min, action in [(0.02, 1, 5, "page"), (0.05, 6, 30, "page"), (0.10, 72, 360, "ticket")]:
    burn = budget_spent * slo_window_hours / long_window_h
    print(f"{action:6}: {budget_spent:.0%} of the budget in {long_window_h:2} h -> burn rate >= {burn:4.1f} "
          f"over the last {long_window_h} h and the last {short_window_min} min")
```

A burn rate of 14.4 for an hour spends 2% of a 30-day budget; at that pace the whole budget lasts about two days, so a person should look now. A burn rate of 1 for three days is slow enough for a ticket. Every page should link to a **runbook**: what this alert means, the dashboard to open, and the first things to check.

## Worked case: the Friday evening incident

Here is the rail company's evening as data: two hours of requests to the API, with the route, status, duration, the number of database queries each request sent, and the release it ran on. At 19:00 a release goes out. The SLO is that 99.5% of requests succeed within 500 ms.

```python
import numpy as np
import pandas as pd

rng = np.random.default_rng(2026)
minutes = pd.date_range("2026-12-18 18:00", "2026-12-18 19:59", freq="min", tz="UTC")
rows = []
for minute in minutes:
    released = minute >= pd.Timestamp("2026-12-18 19:00", tz="UTC")
    rolled_back = minute >= pd.Timestamp("2026-12-18 19:41", tz="UTC")
    version = "2026.12.3" if released and not rolled_back else "2026.12.2"
    for route, per_minute in [("/journeys/search", 420), ("/bookings", 90), ("/stations", 160)]:
        k = rng.poisson(per_minute)
        base = rng.lognormal(np.log(0.07), 0.35, k)
        if route == "/journeys/search":
            legs = rng.choice([1, 2, 3, 4, 5, 6], size=k, p=[0.4, 0.3, 0.15, 0.08, 0.04, 0.03])
            n_plus_one = version == "2026.12.3"
            queries = 1 + 8 * legs if n_plus_one else np.full(k, 3)     # the release fetches fares leg by leg
            per_query = 0.020 if n_plus_one else 0.003                  # and the busier database answers slower
            duration = base + queries * per_query * rng.lognormal(0, 0.4, k)
        else:
            queries, duration = np.full(k, 2), base
        status = np.where(duration > 2.0, 504, 200)                     # the gateway gives up after 2 s
        duration = np.minimum(duration, 2.0)
        rows.append(pd.DataFrame({"minute": minute, "route": route, "version": version, "status": status,
                                  "duration": duration, "queries": queries}))
requests = pd.concat(rows, ignore_index=True)
requests["good"] = (requests["status"] < 500) & (requests["duration"] <= 0.5)
requests["request_id"] = [f"req-{i:06x}" for i in range(len(requests))]
print(f"{len(requests):,} requests")

# 1. The alert. Burn rate over the last 60 and last 5 minutes, for an SLO of 99.5%.
per_minute = requests.groupby("minute")["good"].agg(total="size", good="sum")
bad_rate = lambda window: 1 - per_minute["good"].rolling(window, min_periods=window).sum() / per_minute["total"].rolling(window, min_periods=window).sum()
burn_1h, burn_5m = bad_rate(60) / 0.005, bad_rate(5) / 0.005
page = per_minute.index[(burn_1h >= 14.4) & (burn_5m >= 14.4)]
print(f"\nfirst page: {page[0]:%H:%M}  (burn rate {burn_1h[page[0]]:.1f} over 1 h, {burn_5m[page[0]]:.1f} over 5 min)")
at_page = requests[requests["minute"] == page[0]]
print(f"average latency at that moment: {at_page['duration'].mean() * 1000:.0f} ms, CPU-style 'is it up?' check: "
      f"{(at_page['status'] < 500).mean():.1%} of requests succeeded")

# 2. RED by route, the half hour before the release against the half hour after it
def red(frame):
    return frame.groupby("route").agg(rate_per_s=("status", lambda s: len(s) / 1800), errors=("status", lambda s: (s >= 500).mean()),
                                      p50_ms=("duration", lambda d: d.quantile(0.5) * 1000), p99_ms=("duration", lambda d: d.quantile(0.99) * 1000))
before = requests[(requests["minute"] >= "2026-12-18 18:30") & (requests["minute"] < "2026-12-18 19:00")]
after = requests[(requests["minute"] >= "2026-12-18 19:00") & (requests["minute"] < "2026-12-18 19:30")]
print("\nbefore the release\n", red(before).round(3), "\n\nafter the release\n", red(after).round(3), sep="")

# 3. Drill down: by version, and the slowest searches' log lines
search = requests[requests["route"] == "/journeys/search"]
print("\n", search.groupby("version").agg(requests=("status", "size"), mean_queries=("queries", "mean"),
                                         p99_ms=("duration", lambda d: d.quantile(0.99) * 1000)).round(1), sep="")
print("\nslowest searches:\n", search.nlargest(3, "duration")[["request_id", "minute", "version", "status", "queries"]].to_string(index=False), sep="")

# 4. After the rollback at 19:41
spent = (~requests["good"]).sum() / (0.005 * 52_000_000)
print(f"\nburn rate over the last 5 min at 19:59: {burn_5m.iloc[-1]:.1f}")
print(f"bad requests this evening: {(~requests['good']).sum():,}, about {spent:.0%} of the month's error budget")
```

Walk through it as the on-call engineer would:

1. **The page** arrives at 19:20, from the burn-rate alert, at about the time the travel site's email lands. The five-minute window crossed the threshold within minutes of the release; the page waited until the one-hour window had enough bad minutes in it, which is the price of not paging for blips. At that moment 99.9% of requests still succeeded and the average latency was about 300 ms: an "is it up?" check or an alert on the average would have stayed quiet.
2. **RED by route** points at one place. Bookings and stations are unchanged. Journey search's median has gone from about 80 ms to nearly 400 ms, its p99 from under 200 ms to around 1.5 seconds, and a handful of searches now hit the gateway's 2-second limit and fail with 504.
3. **By version**, the slow searches are all on `2026.12.3`, and they send six times as many queries on average. The slowest requests' log lines show 41 or 49 queries each; their trace, opened from the request id, would show a long column of identical `SELECT fares` spans, one per leg and fare type. That's the N+1 pattern from [Query performance and migrations](/learn/backend/query-performance-and-migrations), introduced by the release and invisible in tests that used two-leg journeys.
4. **Mitigate first, fix later.** The engineer rolls back to `2026.12.2` at 19:41 rather than debugging in production; by 19:59 the five-minute burn rate is back to zero. The fix (one `selectinload`, plus a test that counts queries for a six-leg journey) ships on Monday, through the normal review.
5. **The postmortem**, written in the following days, is **blameless**: it describes what happened, the timeline, what went well (the alert fired within minutes, the rollback took one command) and what didn't (no test caught it, and the release went to all traffic at once), and ends with actions that have owners: a query-count assertion in the search tests, a canary release step ([Serving machine learning models](/learn/backend/serving-ml-models) describes canaries), and a `queries` field in the request log line, which is what made step 3 quick.

The evening cost about 2% of the month's error budget: the amount the fast-burn alert is designed to catch, and a figure the team can weigh against how fast it wants to release.

## Common mistakes

- **Averages instead of percentiles**, which hide the slow minority.
- **Averaging percentiles across servers.** Add the histogram buckets, then compute.
- **High-cardinality labels**: user ids, raw URLs or error messages as metric labels.
- **Free-text logs** with the numbers buried in the message, and no request id.
- **Logging secrets or personal data**, which then live in a log platform for weeks.
- **Alerting on causes** (CPU, memory, one restart) instead of symptoms, until everyone ignores the pager.
- **Alerts without a runbook**, so the person woken up has to work out what the alert even means.
- **Debugging in production during an incident** instead of rolling back first.
- **Metrics that live in one worker** while the scrape reaches another, so the numbers jump about.

## How it's done at work

Most teams instrument with OpenTelemetry (or a vendor's agent), ship logs as JSON to a platform (Grafana Loki, Elasticsearch or OpenSearch, Datadog, Google Cloud Logging and so on), scrape metrics with Prometheus or a hosted equivalent, and look at traces in Jaeger, Grafana Tempo, Honeycomb or a vendor's tool. Errors with stack traces go to an error tracker such as Sentry. Each service has a small RED dashboard per route plus the USE view of its dependencies (database connections in use, queue depth and age, cache hit rate), SLOs for its most important user journeys, and burn-rate alerts that page a rota with runbooks. New code is reviewed for: a log line per request with the route, status, duration and request id; no secrets in logs; bounded label values; spans around calls to other services; and, for anything new and important, an SLI. After incidents, teams write blameless postmortems and track their actions to completion.

## Practice

:::exercise json-formatter A JSON log formatter
A pharmacy's prescription API wants JSON logs. Write a `logging.Formatter` subclass `JsonFormatter` whose `format(record)` returns one line of JSON with:

- `"level"`: the level name, `"logger"`: the logger's name, `"msg"`: the formatted message (`record.getMessage()`),
- `"request_id"`: the current value of the provided `request_id_var` (`None` outside a request),
- every item of `record.fields` if the record has that attribute (passed as `extra={"fields": {...}}`), at the top level, except that the value of any key in `REDACT` (compared in lower case) is replaced with `"[redacted]"`,
- `"error"`: the formatted exception (`self.formatException(record.exc_info)`) when `record.exc_info` is set, and no `"error"` key otherwise.

@@starter
import json
import logging
from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
REDACT = {"password", "nhs_number", "authorization"}

class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({"msg": record.msg})

@@solution
import json
import logging
from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
REDACT = {"password", "nhs_number", "authorization"}

class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        for key, value in getattr(record, "fields", {}).items():
            entry[key] = "[redacted]" if key.lower() in REDACT else value
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry)

@@tests
import asyncio
import io
import json
import logging

def _logger():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("pharmacy.test")
    logger.handlers[:] = [handler]
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    return logger, stream

def _lines(stream):
    return [json.loads(line) for line in stream.getvalue().splitlines()]

def test_basic_fields():
    """Level, logger, formatted message, and request_id None outside a request"""
    logger, stream = _logger()
    logger.warning("stock low for %s", "amoxicillin")
    [line] = _lines(stream)
    assert line["level"] == "WARNING" and line["logger"] == "pharmacy.test"
    assert line["msg"] == "stock low for amoxicillin", "use record.getMessage() so %s arguments are filled in"
    assert line["request_id"] is None and "error" not in line

def test_request_id_and_fields():
    """The request id comes from the context variable; extra fields are top-level"""
    logger, stream = _logger()
    token = request_id_var.set("req-77")
    try:
        logger.info("dispensed", extra={"fields": {"prescription": "RX-9001", "items": 3}})
    finally:
        request_id_var.reset(token)
    [line] = _lines(stream)
    assert line["request_id"] == "req-77" and line["prescription"] == "RX-9001" and line["items"] == 3

def test_redaction():
    """Sensitive keys are redacted, whatever their case"""
    logger, stream = _logger()
    logger.info("login", extra={"fields": {"user": "p.shah", "Password": "hunter2", "NHS_Number": "943 476 5919"}})
    [line] = _lines(stream)
    assert line["user"] == "p.shah"
    assert line["Password"] == "[redacted]" and line["NHS_Number"] == "[redacted]"
    assert "hunter2" not in json.dumps(line)

def test_exception():
    """logger.exception adds the formatted traceback as "error\""""
    logger, stream = _logger()
    try:
        {}["missing"]
    except KeyError:
        logger.exception("lookup failed")
    [line] = _lines(stream)
    assert line["level"] == "ERROR" and "KeyError" in line["error"] and "Traceback" in line["error"]

async def test_concurrent_requests_keep_their_ids():
    """Two concurrent tasks each log their own request id"""
    logger, stream = _logger()
    async def handle(rid):
        request_id_var.set(rid)
        await asyncio.sleep(0.01)
        logger.info("done")
    await asyncio.gather(handle("req-a"), handle("req-b"))
    assert sorted(line["request_id"] for line in _lines(stream)) == ["req-a", "req-b"]

@@hint
`getattr(record, "fields", {})` returns the extra fields, or an empty dict if there were none.

@@hint
Only add `"error"` inside `if record.exc_info:`, using `self.formatException(record.exc_info)`.
:::

:::exercise bucket-quantile Percentiles from histogram buckets
Write `quantile_from_buckets(q, buckets)` the way Prometheus's `histogram_quantile` works. `buckets` is a list of `(upper_bound, cumulative_count)` pairs sorted by bound, where each count is how many observations were **at most** that bound, and the last bound is `math.inf`. For `0 < q <= 1`:

1. If the total (the last count) is 0, return `math.nan`.
2. The rank is `q * total`. Find the first bucket whose cumulative count is `>= rank`.
3. If that bucket's bound is `math.inf`, return the previous bucket's bound.
4. Otherwise interpolate linearly inside it: with `lower` the previous bound (0 for the first bucket) and `below` the previous count (0 for the first), return `lower + (upper - lower) * (rank - below) / (count - below)`.

@@starter
import math

def quantile_from_buckets(q, buckets):
    for bound, count in buckets:
        if count >= q * buckets[-1][1]:
            return bound

@@solution
import math

def quantile_from_buckets(q, buckets):
    total = buckets[-1][1]
    if total == 0:
        return math.nan
    rank = q * total
    for i, (upper, count) in enumerate(buckets):
        if count >= rank:
            if math.isinf(upper):
                return buckets[i - 1][0]
            lower, below = (buckets[i - 1][0], buckets[i - 1][1]) if i else (0.0, 0)
            return lower + (upper - lower) * (rank - below) / (count - below)

@@tests
import math

B = [(0.1, 50), (0.25, 80), (0.5, 95), (1.0, 99), (math.inf, 100)]

def test_interpolates():
    """The median falls in the first bucket; p90 in the third"""
    assert math.isclose(quantile_from_buckets(0.5, B), 0.1)
    assert math.isclose(quantile_from_buckets(0.25, B), 0.05), "interpolate from 0 inside the first bucket"
    assert math.isclose(quantile_from_buckets(0.9, B), 0.25 + 0.25 * (90 - 80) / (95 - 80))

def test_counts_are_cumulative():
    """p97 is in the (0.5, 1.0] bucket, which holds 4 observations"""
    assert math.isclose(quantile_from_buckets(0.97, B), 0.5 + 0.5 * (97 - 95) / 4)

def test_inf_bucket():
    """A quantile in the +Inf bucket returns the highest finite bound"""
    assert quantile_from_buckets(0.995, B) == 1.0
    assert quantile_from_buckets(1.0, B) == 1.0

def test_empty():
    """No observations gives nan"""
    assert math.isnan(quantile_from_buckets(0.99, [(0.1, 0), (math.inf, 0)]))

def test_against_real_data():
    """Within the bucket width of the exact quantile, for uniform data"""
    values = [i / 1000 for i in range(1, 1001)]                      # 0.001 to 1.0
    bounds = [0.2, 0.4, 0.6, 0.8, 1.0, math.inf]
    buckets = [(b, sum(v <= b for v in values)) for b in bounds]
    assert abs(quantile_from_buckets(0.7, buckets) - 0.7) < 0.01

@@hint
The counts are cumulative: the number of observations inside bucket `i` is `count - below`, where `below` is the previous bucket's count.

@@hint
Loop with `enumerate` so you can look at `buckets[i - 1]`; for `i == 0` use a lower bound and count of 0.
:::

:::exercise slow-span Find where the time went
A trace from an insurance quote service is a list of spans, each a dict with `"id"`, `"parent"` (`None` for the root), `"name"`, `"start"` and `"end"` in milliseconds. A span's **self time** is its duration minus the time during which at least one of its **direct children** was running (children can run concurrently and overlap; clip them to the parent's interval). Write `self_times(spans)` returning `{name: self_time}` (names are unique), and `slowest_step(spans)` returning the name with the largest self time.

@@starter
def self_times(spans):
    return {s["name"]: s["end"] - s["start"] for s in spans}

def slowest_step(spans):
    times = self_times(spans)
    return max(times, key=times.get)

@@solution
def self_times(spans):
    children = {}
    for s in spans:
        children.setdefault(s["parent"], []).append(s)
    result = {}
    for s in spans:
        intervals = sorted((max(c["start"], s["start"]), min(c["end"], s["end"])) for c in children.get(s["id"], []))
        covered, current_start, current_end = 0.0, None, None
        for start, end in intervals:
            if end <= start:
                continue
            if current_end is None or start > current_end:
                if current_end is not None:
                    covered += current_end - current_start
                current_start, current_end = start, end
            else:
                current_end = max(current_end, end)
        if current_end is not None:
            covered += current_end - current_start
        result[s["name"]] = (s["end"] - s["start"]) - covered
    return result

def slowest_step(spans):
    times = self_times(spans)
    return max(times, key=lambda name: times[name])

@@tests
import math

def S(id, parent, name, start, end):
    return {"id": id, "parent": parent, "name": name, "start": start, "end": end}

def test_sequential_children():
    """Self time subtracts the children's time"""
    spans = [S(1, None, "POST /quotes", 0, 100), S(2, 1, "load policy", 5, 25), S(3, 1, "price risk", 30, 90)]
    t = self_times(spans)
    assert math.isclose(t["POST /quotes"], 20) and math.isclose(t["load policy"], 20) and math.isclose(t["price risk"], 60)
    assert slowest_step(spans) == "price risk"

def test_overlapping_children():
    """Concurrent children overlap: count covered time once, not twice"""
    spans = [S(1, None, "POST /quotes", 0, 100),
             S(2, 1, "credit check", 10, 70), S(3, 1, "claims history", 20, 85), S(4, 1, "address lookup", 30, 40)]
    t = self_times(spans)
    assert math.isclose(t["POST /quotes"], 25), f"children cover 10-85, so self time is 25, got {t['POST /quotes']}"
    assert slowest_step(spans) == "claims history"

def test_grandchildren_belong_to_their_parent():
    """Only direct children are subtracted"""
    spans = [S(1, None, "root", 0, 50), S(2, 1, "db", 0, 40), S(3, 2, "query", 0, 39)]
    t = self_times(spans)
    assert math.isclose(t["root"], 10) and math.isclose(t["db"], 1) and math.isclose(t["query"], 39)
    assert slowest_step(spans) == "query"

def test_children_outside_the_parent_are_clipped():
    """A child that runs past its parent (asynchronous work) only counts inside the parent"""
    spans = [S(1, None, "handler", 0, 20), S(2, 1, "send email", 15, 60)]
    t = self_times(spans)
    assert math.isclose(t["handler"], 15) and math.isclose(t["send email"], 45)

def test_slow_parent_with_fast_children():
    """The slowest step can be the parent's own code"""
    spans = [S(1, None, "render PDF", 0, 300), S(2, 1, "fetch template", 0, 10), S(3, 1, "fetch logo", 10, 15)]
    assert slowest_step(spans) == "render PDF"

@@hint
Group spans by parent. For each span, clip its children's intervals to the span, sort them by start, and merge overlapping ones before adding up their lengths.

@@hint
Merging: keep a current interval; if the next one starts after the current ends, add the current's length and start a new one; otherwise extend the current end with `max`.
:::

:::exercise burn-alert A burn-rate alert
A food-delivery app's checkout has an SLO of 99.9% good requests. You get one `(total, bad)` pair per minute, oldest first. Write `alert(minutes, slo=0.999)` returning `"page"`, `"ticket"` or `"ok"`:

- The burn rate over the last `w` minutes is `(sum of bad / sum of total) / (1 - slo)` over those minutes (0 if there was no traffic).
- `"page"` if the burn rate is at least **14.4** over both the last 60 and the last 5 minutes, **or** at least **6** over both the last 360 and the last 30.
- Otherwise `"ticket"` if it's at least **1** over both the last 4,320 (three days) and the last 360.
- Otherwise `"ok"`. Windows longer than the data simply use all the data there is.

@@starter
def alert(minutes, slo=0.999):
    total, bad = minutes[-1]
    if total and bad / total > 0.01:
        return "page"
    return "ok"

@@solution
def alert(minutes, slo=0.999):
    def burn(window):
        recent = minutes[-window:]
        total = sum(t for t, _ in recent)
        bad = sum(b for _, b in recent)
        return 0.0 if total == 0 else (bad / total) / (1 - slo)
    if (burn(60) >= 14.4 and burn(5) >= 14.4) or (burn(360) >= 6 and burn(30) >= 6):
        return "page"
    if burn(4320) >= 1 and burn(360) >= 1:
        return "ticket"
    return "ok"

@@tests
def steady(n, total=1000, bad=0):
    return [(total, bad)] * n

def test_quiet():
    """A healthy service is ok"""
    assert alert(steady(4320, bad=0)) == "ok"

def test_fast_burn_pages():
    """2% errors for the last hour pages (burn rate 20)"""
    assert alert(steady(4000) + steady(60, bad=20)) == "page"

def test_blip_does_not_page():
    """A one-minute spike to 50% errors doesn't page: the hour's burn rate stays low"""
    assert alert(steady(4000) + steady(1, bad=500) + steady(10)) == "ok"

def test_recovered_does_not_page():
    """A bad hour that ended 10 minutes ago no longer pages"""
    assert alert(steady(4000) + steady(50, bad=20) + steady(10)) != "page"

def test_slow_burn_pages_over_six_hours():
    """0.7% errors for six hours (burn rate 7) pages through the 6-hour window"""
    assert alert(steady(4000) + steady(360, bad=7)) == "page"

def test_steady_leak_is_a_ticket():
    """0.15% errors for three days spends the budget too fast, but slowly: a ticket"""
    assert alert(steady(4320, bad=1.5)) == "ticket"

def test_no_traffic():
    """No traffic at all is ok, not a division by zero"""
    assert alert(steady(100, total=0)) == "ok"

def test_short_history():
    """With only 30 minutes of data, a fast burn still pages"""
    assert alert(steady(30, bad=30)) == "page"

@@hint
Write a helper `burn(window)` that sums the last `window` pairs (`minutes[-window:]` takes all of them when there are fewer).

@@hint
Check the two page conditions first, then the ticket condition.
:::

:::quiz observability-quiz Check your judgement
? Average latency is 120 ms and steady, but customers complain that the app is often slow. What should you look at first?
- [ ] CPU usage
- [x] The p95 and p99 latency per route, from histograms
- [ ] The average latency per minute instead of per hour
- [ ] The number of log lines
> An average hides a slow minority. Percentiles per route show how bad it gets, and where.

? Someone proposes adding `user_id` as a label on the request-duration histogram, to debug slow customers. What's the problem?
- [ ] Prometheus doesn't allow string labels
- [x] Every user creates a new set of time series (high cardinality), multiplying storage and query cost; per-user detail belongs in logs and traces
- [ ] Histograms can't have labels
- [ ] It would reveal the user's password
> Labels should have a small, fixed set of values. Find slow users through log fields and trace attributes instead.

? Each of three servers reports its own p99 latency. How do you get the p99 for the whole service?
- [ ] Average the three p99s
- [ ] Take the largest of the three
- [x] Add the three servers' histogram bucket counts, then estimate the percentile from the merged buckets
- [ ] Take the median of the three
> Percentiles don't average. Bucket counts add up, which is why `histogram_quantile` is applied after `sum by (le)`.

? Which of these should page someone at night?
- [ ] CPU above 80% for 10 minutes
- [ ] One container restarted
- [x] The checkout SLO's error budget burning at 14 times the sustainable rate over the last hour and the last 5 minutes
- [ ] Disk 70% full
> Page on user-facing symptoms that threaten the SLO. The others are worth a dashboard or a ticket.

? Every log line has a request id, but lines written from tasks started with `asyncio.create_task` inside a request show the wrong id or none. The id is stored in a module-level variable that the middleware sets. What's the fix?
- [ ] Pass the id to every function as an argument
- [x] Store it in a `ContextVar`: each request and each task (which copies the context when created) sees its own value
- [ ] Use a lock around the variable
- [ ] Log only from the endpoint
> A module-level variable is shared by every concurrent request. Context variables are per request, and tasks inherit them.

? Mid-incident, the team finds that a release an hour ago is the likely cause, and a fix looks simple. What should they do first?
- [ ] Write the fix, test it quickly and deploy it
- [x] Roll back to the previous release, confirm the burn rate falls, and fix it properly afterwards
- [ ] Keep investigating until the root cause is certain
- [ ] Restart all the servers
> Mitigation first: a rollback is quick and well understood. A rushed fix under pressure can make things worse.
:::

## What's next

The project, [a match-prediction API](/learn/backend/project-prediction-api), brings the phase together in a service with configuration, logging, tests and a container. Then Phase 9, LLM Engineering, applies everything here to applications built on language models, where evaluation and monitoring matter even more because the outputs are open-ended.
