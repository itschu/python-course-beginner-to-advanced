---
title: Calling APIs and web scraping
summary: Talk to other people's servers reliably with httpx. Timeouts, status codes, authentication, pagination, retries with backoff and Retry-After, caching and saving raw responses, then parse HTML with BeautifulSoup, and the legal and ethical rules of scraping.
minutes: 70
kind: lesson
---

A housing association collects smart-meter readings for 4,000 flats from an energy supplier's API every night, to spot heating faults and leaks before tenants complain. The first version was twelve lines long and worked for a month. Then, one night, the supplier's server accepted the connection and never answered: the script waited until morning, because it had no timeout. A week later the API started returning `429 Too Many Requests` on page 37; the script crashed and the night's readings were lost. Someone added a retry loop, which hammered the API with no pause until the supplier blocked the association's key. And when the supplier quietly changed a field from kWh to Wh, nobody could tell which nights' data were affected, because the raw responses had never been kept.

None of these are exotic. They're what happens to *every* program that calls someone else's server. This lesson builds the habits that prevent them: timeouts on everything, careful status handling, pagination, polite retries, caching, keeping raw data. Then it covers the case where there's no API at all and you have to read data out of web pages.

:::note How the examples run
Real network requests can't run on this page, so every runnable example talks to a **fake API**: `httpx.MockTransport` hands each request to a Python function that plays the server. The client code is exactly what you'd write against the real thing; on your computer, you'd just leave out the `transport=` argument.
:::

## A first request with httpx

[httpx](https://www.python-httpx.org/) is a modern HTTP client with the same interface for ordinary and async code. (`requests` is older and still everywhere; its API is very similar, but it has no async support and **no default timeout**.)

```python
import httpx

def fake_supplier(request):
    """Plays the energy supplier's server."""
    if request.headers.get("authorization") != "Bearer demo-token":
        return httpx.Response(401, json={"error": "missing or bad token"})
    meter = request.url.path.rsplit("/", 1)[-1]
    return httpx.Response(200, json={"meter": meter, "date": request.url.params["date"], "kwh": 7.4})

client = httpx.Client(
    base_url="https://api.supplier.example/v2",
    headers={"Authorization": "Bearer demo-token", "User-Agent": "flat-monitor/1.4 (ops@housing.example)"},
    timeout=10.0,
    transport=httpx.MockTransport(fake_supplier),
)

response = client.get("/meters/MTR-0042", params={"date": "2026-12-01"})
print(response.request.method, response.request.url)
print(response.status_code, response.headers["content-type"])
print(response.json())
client.close()
```

What's worth copying:

- **One `Client` for many requests.** It holds shared settings (base URL, headers, timeout) and reuses connections, which is much faster than opening a new one for every request. Use it as a context manager (`with httpx.Client(...) as client:`) so it's closed afterwards.
- **`params=`** builds the query string and escapes it for you. Never glue URLs together with f-strings from user input.
- **An honest `User-Agent`** with a way to contact you. API owners who can see who's calling will email before they block.

## Timeouts, always

A request without a timeout can wait forever, and "forever" is what happens at 3 am. httpx applies a **5-second default** to each stage of a request (connecting, writing, reading each chunk, waiting for a pooled connection); you can set them separately:

```python static
timeout = httpx.Timeout(10.0, connect=3.0)     # 3 s to connect, 10 s for everything else
client = httpx.Client(timeout=timeout)
```

These limits are per stage, not for the whole request: a server that trickles one byte every 9 seconds never trips a 10-second read timeout. When you need a hard deadline on the total, wrap the call in `asyncio.timeout()` (see [Asyncio](/learn/professional-python/asyncio)) or check the elapsed time yourself.

A timeout raises an exception you must decide how to handle:

```python
import httpx

def stalled_server(request):
    raise httpx.ReadTimeout("the server stopped answering", request=request)

with httpx.Client(transport=httpx.MockTransport(stalled_server), timeout=10.0) as client:
    try:
        client.get("https://api.supplier.example/v2/meters/MTR-0042")
    except httpx.TimeoutException as error:
        print("timed out:", type(error).__name__, "-", error)
    except httpx.TransportError as error:
        print("network problem:", error)
```

The exception family is worth knowing: `httpx.TimeoutException` (connect, read, write and pool timeouts) and `httpx.ConnectError` are both kinds of `httpx.TransportError`: the request never got a proper answer. `httpx.HTTPStatusError` is different: an answer arrived, and it was an error.

## Status codes: what the answer means

The status code tells you what to do next, and the right reaction differs a lot between codes:

| Code | Meaning | What your code should do |
| --- | --- | --- |
| 200, 201, 204 | Success | Use the body (204 has none) |
| 301, 302, 307, 308 | Redirect | httpx doesn't follow redirects unless you pass `follow_redirects=True`; decide whether you want to |
| 304 | Not modified | Your cached copy is still valid (see caching below) |
| 400, 422 | Your request is wrong | Don't retry: fix the request, and log the body, which usually says what's wrong |
| 401, 403 | Not authenticated / not allowed | Don't retry: check the token, its expiry and its permissions |
| 404 | Not found | Often a normal answer ("no readings for this meter"); decide per endpoint |
| 408, 429 | Too slow / too many requests | Retry later, honouring `Retry-After` |
| 500 | Server bug | Maybe retry once or twice; it may be a bug that will fail every time |
| 502, 503, 504 | Gateway or overload problems | Retry with backoff: usually temporary |

`response.raise_for_status()` raises `httpx.HTTPStatusError` for any 4xx or 5xx, with the response attached, and returns the response otherwise:

```python
import httpx

def flaky(request):
    code = int(request.url.params["code"])
    return httpx.Response(code, json={"detail": f"you asked for {code}"})

with httpx.Client(transport=httpx.MockTransport(flaky), base_url="https://api.example") as client:
    for code in (200, 404, 429, 503):
        response = client.get("/status", params={"code": code})
        try:
            data = response.raise_for_status().json()
            print(code, "ok:", data)
        except httpx.HTTPStatusError as error:
            kind = "client error" if error.response.is_client_error else "server error"
            print(code, kind, "->", error.response.json()["detail"])
```

## Authentication and secrets

Most APIs identify you with a key or token sent in a header, typically `Authorization: Bearer <token>` or a vendor header such as `X-API-Key`. Some use OAuth 2, where you exchange credentials for a short-lived access token and refresh it before it expires.

- **Keep tokens out of code.** Read them from environment variables or a secrets manager (see [Project structure, logging and configuration](/learn/professional-python/project-structure-and-tooling)): `token = os.environ["SUPPLIER_API_TOKEN"]`. A token committed to git must be treated as leaked and revoked.
- **Don't log them.** Logging whole requests or headers writes your token into log files that many people can read. Log the method, URL and status instead.
- **Use the least privilege available.** A read-only key can't delete anything when it leaks.

httpx's **event hooks** are a tidy place for that logging, because they see every request the client sends:

```python
import httpx

def log_request(request):
    print(f"-> {request.method} {request.url}")             # no headers: they hold the token

def log_response(response):
    print(f"<- {response.status_code} {response.request.url.path}")

def api(request):
    return httpx.Response(200, json={"ok": True})

with httpx.Client(transport=httpx.MockTransport(api), base_url="https://api.supplier.example",
                  headers={"Authorization": "Bearer secret-value"},
                  event_hooks={"request": [log_request], "response": [log_response]}) as client:
    client.get("/v2/meters", params={"site": "ELM-COURT"})
```

## Pagination: getting all of it

APIs return big collections a page at a time. Three styles are common:

- **Page numbers** (`?page=3&per_page=100`) and **offsets** (`?offset=200&limit=100`): simple, but if rows are added or deleted while you page, you skip or repeat some.
- **Cursors** (`?cursor=eyJpZCI6...`): the response includes an opaque `next_cursor` to send for the next page, and `null` on the last one. Stable while the data changes, and the most common style in modern APIs.
- **Link headers**: the response has a header like `Link: <https://api.example/items?page=4>; rel="next"`, which httpx parses into `response.links`.

A generator hides the paging from the code that uses the data:

```python
import httpx

READINGS = [{"meter": f"MTR-{n:04}", "kwh": round(5 + n * 0.37 % 4, 2)} for n in range(23)]

def cursor_api(request):
    start = int(request.url.params.get("cursor", "0"))
    limit = int(request.url.params["limit"])
    page = READINGS[start:start + limit]
    more = start + limit < len(READINGS)
    return httpx.Response(200, json={"data": page, "next_cursor": str(start + limit) if more else None})

def iter_readings(client, limit=10):
    """Yield every reading, one page at a time, following the cursor until there isn't one."""
    params = {"limit": limit}
    while True:
        body = client.get("/readings", params=params).raise_for_status().json()
        yield from body["data"]
        if body["next_cursor"] is None:
            return
        params["cursor"] = body["next_cursor"]

calls = []
with httpx.Client(base_url="https://api.supplier.example", transport=httpx.MockTransport(cursor_api),
                  event_hooks={"request": [calls.append]}) as client:
    readings = list(iter_readings(client))
print(len(readings), "readings in", len(calls), "requests")
print([str(r.url.params) for r in calls])
```

The cursor here is just a number in disguise; real cursors are opaque strings you must pass back unchanged. Two more rules: stop when the API says there's no next page (not when a page is "short", which some APIs do mid-stream), and put a sanity limit on the number of pages, so a server bug that always returns a next cursor can't loop forever.

## Retries: politely, and only when safe

Networks fail. A good client retries **temporary** failures and gives up quickly on permanent ones. [Decorators and context managers](/learn/professional-python/decorators-and-context-managers) built a retry decorator with **exponential backoff** (wait longer after each failure) and **jitter** (randomise the wait so a thousand clients don't all retry in the same instant). For HTTP, three more decisions matter.

**What to retry.** Transport errors (timeouts, refused connections) and the statuses 408, 429, 502, 503 and 504. Not 400, 401, 403, 404 or 422: they'll fail the same way every time.

**Whether it's safe to retry.** A timeout doesn't tell you whether the server did the work. Retrying a `GET` is harmless; retrying a `POST /payments` might pay twice. HTTP defines `GET`, `HEAD`, `OPTIONS`, `PUT` and `DELETE` as **idempotent**: sending them twice has the same effect as once. `POST` and `PATCH` aren't. Many APIs (payment providers especially) let you make a `POST` safe to retry by sending an **idempotency key**, a unique id per logical operation in a header such as `Idempotency-Key`; the server remembers it and returns the original result to repeats. Generate the key once, before the first attempt, and reuse it for every retry.

**How long to wait.** If the response has a `Retry-After` header, the server has told you: either a number of seconds (`Retry-After: 30`) or an HTTP date. Honour it. Otherwise, use backoff with jitter. Always cap the number of attempts (and the total time), and log each retry so a struggling API shows up in your monitoring.

```python
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

def retry_after_seconds(value, now):
    """Seconds to wait from a Retry-After header: '120' or an HTTP date. None if missing or unreadable."""
    if value is None:
        return None
    if value.strip().isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, (when - now).total_seconds())

now = datetime(2026, 12, 1, 2, 0, 0, tzinfo=timezone.utc)
for header in ["30", "Tue, 01 Dec 2026 02:01:30 GMT", "Tue, 01 Dec 2026 01:59:00 GMT", "soon", None]:
    print(repr(header), "->", retry_after_seconds(header, now))
```

At work, use a library rather than hand-rolling the loop. httpx itself retries only failed *connections* (`httpx.HTTPTransport(retries=3)`), which is always safe because nothing reached the server. For the rest, [tenacity](https://tenacity.readthedocs.io/) is the common choice:

```python static
import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_random_exponential

@retry(
    retry=retry_if_exception_type((httpx.TransportError, httpx.HTTPStatusError)),  # narrow this to 429/5xx in real code
    wait=wait_random_exponential(multiplier=0.5, max=30),    # backoff with full jitter, capped at 30 s
    stop=stop_after_attempt(5),
    reraise=True,                                             # raise the real error at the end
)
def get_readings(client, meter):
    return client.get(f"/meters/{meter}/readings").raise_for_status().json()
```

(Not run here: tenacity isn't installed in this course's browser runner. Install it with `uv add tenacity`.) The fourth exercise has you write the HTTP-aware version yourself, so you know exactly what such libraries are doing.

## Caching and conditional requests

The cheapest request is the one you don't send. Two layers of caching help:

- **Your own cache**: keep responses you've already fetched (in a dict, a file or Redis) when the data can't have changed, such as yesterday's meter readings.
- **HTTP caching**: many APIs send an `ETag` (a fingerprint of the content) or `Last-Modified` header. Next time, send it back as `If-None-Match` (or `If-Modified-Since`); if nothing changed, the server answers `304 Not Modified` with an empty body, and you reuse your copy. Many APIs don't count 304s against your rate limit.

```python
import hashlib
import json
import httpx

TARIFFS = {"standard": 0.2467, "economy7_night": 0.1352}

def tariff_api(request):
    body = json.dumps(TARIFFS).encode()
    etag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
    if request.headers.get("if-none-match") == etag:
        return httpx.Response(304, headers={"ETag": etag})
    return httpx.Response(200, content=body, headers={"ETag": etag, "Content-Type": "application/json"})

cache = {}   # url -> (etag, data)

def get_cached(client, url):
    headers = {"If-None-Match": cache[url][0]} if url in cache else {}
    response = client.get(url, headers=headers)
    if response.status_code == 304:
        return cache[url][1], "from cache (304)"
    data = response.raise_for_status().json()
    cache[url] = (response.headers["etag"], data)
    return data, "downloaded"

with httpx.Client(base_url="https://api.supplier.example", transport=httpx.MockTransport(tariff_api)) as client:
    for _ in range(2):
        print(get_cached(client, "/tariffs"))
    TARIFFS["standard"] = 0.2511          # the supplier changes a price
    print(get_cached(client, "/tariffs"))
```

## Keep the raw responses

Before parsing a response, **save it exactly as it arrived**, with when and where it came from. It costs some disk space and buys a lot:

- When you find a parsing bug, you re-parse last month's files instead of re-fetching (which may be impossible: many APIs only keep recent data).
- When the supplier changes a field, as with the kWh and Wh mix-up above, you can see exactly which day it started.
- When someone asks "where did this number come from?", you can show them.

```python
import json
from datetime import datetime, timezone
from pathlib import Path

def save_raw(response_bytes, source, fetched_at, folder="raw"):
    """Write one response to raw/<source>/<date>/<time>.json, plus a small metadata file. Returns the path."""
    day_dir = Path(folder) / source / fetched_at.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    path = day_dir / fetched_at.strftime("%H%M%S.json")
    path.write_bytes(response_bytes)
    meta = {"source": source, "fetched_at": fetched_at.isoformat(), "bytes": len(response_bytes)}
    path.with_suffix(".meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return path

fetched_at = datetime(2026, 12, 1, 2, 14, 5, tzinfo=timezone.utc)
path = save_raw(b'{"data": [{"meter": "MTR-0042", "kwh": 7.4}], "next_cursor": null}', "supplier-readings", fetched_at)
print(path, "->", path.read_text(encoding="utf-8"))
print(sorted(p.name for p in path.parent.iterdir()))
```

At scale the "folder" is usually object storage (S3, Google Cloud Storage, Azure Blob) with the same date-based layout, and the parsed data goes into a database or Parquet files ([Larger-than-memory data](/learn/data-analysis/larger-than-memory-data) shows them). Watch out for **personal data** in raw files: they need the same protection, and the same deletion rules, as your database.

## Async clients

When you need many requests at once, `httpx.AsyncClient` has the same methods, awaited. Combine it with a semaphore to limit how many are in flight, exactly as in [Asyncio](/learn/professional-python/asyncio):

```python static
async with httpx.AsyncClient(base_url=BASE, timeout=10, headers=AUTH) as client:
    sem = asyncio.Semaphore(8)                      # the supplier allows 8 concurrent requests

    async def one(meter):
        async with sem:
            return (await client.get(f"/meters/{meter}/latest")).raise_for_status().json()

    latest = await asyncio.gather(*(one(m) for m in meters))
```

Concurrency is not a licence to go faster than the API allows. Read its rate limits (often in the documentation and in headers such as `X-RateLimit-Remaining`) and stay under them.

## Web scraping: when there's no API

Sometimes the data you need is only on web pages: competitors' prices, public notices, a regulator's register. **Scraping** means downloading the HTML and pulling the data out of it. First, ask whether you should:

- **Look for an API or a data download first.** Many sites have one, sometimes hidden in the page (open the browser's developer tools, Network tab, and watch for JSON requests). It's faster, more stable, and usually what the owner wants you to use.
- **Read the site's terms of service.** Many forbid automated access or reuse of their content. Breaching them can get you blocked or sued, whatever the technical possibility.
- **Check `robots.txt`** (next section) and respect it.
- **Personal data is regulated wherever it came from.** Under UK and EU GDPR, scraping names, emails or profiles of people is processing personal data: you need a lawful basis, must tell people, and must keep only what you need. Avoid it unless your organisation's data-protection lead has approved it.
- **Copyright and database rights** may protect the content even when it's publicly visible.
- **Never get around access controls**: logins you aren't entitled to, paywalls, CAPTCHAs or IP blocks.
- **Be gentle**: one request at a time or a small number, with pauses, an honest User-Agent, and off-peak hours for big jobs. Your scraper must not slow the site down for its real users.

This isn't legal advice; at work, ask your legal or data-protection team before scraping anything that matters.

### robots.txt

`robots.txt` is a file at the root of a site saying which paths automated clients may fetch. It isn't enforced by anything but convention, and well-behaved scrapers follow it. The standard library parses it:

```python
from urllib.robotparser import RobotFileParser

robots_txt = """
User-agent: *
Disallow: /checkout/
Disallow: /account/
Crawl-delay: 5

User-agent: price-watch-bot
Disallow: /
"""

parser = RobotFileParser()
parser.parse(robots_txt.splitlines())
for agent, url in [("flat-monitor", "https://shop.example/kettles"),
                   ("flat-monitor", "https://shop.example/checkout/basket"),
                   ("price-watch-bot", "https://shop.example/kettles")]:
    print(f"{agent:<16} {url:<40} allowed: {parser.can_fetch(agent, url)}")
print("crawl delay for everyone else:", parser.crawl_delay("flat-monitor"), "seconds")
```

On a real site you'd call `parser.set_url("https://shop.example/robots.txt")` and `parser.read()`, which fetches it (with no timeout setting, so many teams fetch the file with httpx and pass the lines to `parse` as above).

### Parsing HTML with BeautifulSoup

HTML is a tree of elements. [Beautiful Soup](https://www.crummy.com/software/BeautifulSoup/bs4/doc/) parses it, however messy, and lets you find elements with **CSS selectors**, the same patterns stylesheets use: `table.prices tr` means "every `tr` inside a `table` with the class `prices`".

```python
from bs4 import BeautifulSoup
from urllib.parse import urljoin

html = """
<html><body>
  <h1>Kettles</h1>
  <table class="prices">
    <tr><th>Product</th><th>Price</th><th>Stock</th></tr>
    <tr data-sku="KT-100"><td><a href="/p/kt-100">Steel kettle 1.7L</a></td><td class="price">£24.99</td><td>In stock</td></tr>
    <tr data-sku="KT-220"><td><a href="/p/kt-220">Glass kettle</a></td><td class="price">£1,034.00</td><td class="oos">Out of stock</td></tr>
    <tr data-sku="KT-305"><td><a href="/p/kt-305">Travel kettle</a></td><td class="price"></td><td>In stock</td></tr>
  </table>
</body></html>
"""

soup = BeautifulSoup(html, "html.parser")
print(soup.select_one("h1").get_text())
for row in soup.select("table.prices tr[data-sku]"):        # rows that have a data-sku attribute
    link = row.select_one("a")
    price = row.select_one("td.price").get_text(strip=True)
    print(row["data-sku"], "|", link.get_text(strip=True), "|", urljoin("https://shop.example/kettles", link["href"]),
          "|", price or "no price", "|", "out of stock" if row.select_one(".oos") else "in stock")
```

Habits that make scrapers survive:

- **Prefer stable hooks.** `data-sku` attributes and semantic class names change less often than layout (`div > div:nth-child(3)`).
- **Expect gaps.** Empty cells, missing elements (`select_one` returns `None`), odd formats like `£1,034.00`. Parse defensively and count what you skipped.
- **Check that the page is what you think it is.** If the selector finds nothing, the site may have changed or served you an error page or a CAPTCHA. Fail loudly rather than saving zero rows.
- **Save the raw HTML** too, for the same reasons as raw API responses.
- **Pages built by JavaScript** contain little data in the HTML; the content arrives later. Look for the JSON request the page makes, or as a last resort drive a real browser with a tool such as Playwright.

Use the `"html.parser"` built into Python, or `"lxml"`, which is faster and more forgiving of broken markup (both work on this page).

## Worked case: the nightly meter sync

Here's the housing association's job rebuilt: a small client class that owns all the API rules, so the rest of the code just asks for readings. The fake supplier misbehaves on purpose: page 2 is rate-limited once with `Retry-After: 2`, and page 3 fails once with a 503. The `sleep` function is passed in, so the example (and its tests) record the waits instead of actually waiting.

```python
import json
import random
from datetime import datetime, timezone
from pathlib import Path
import httpx

READINGS = [{"meter": f"MTR-{n:04}", "date": "2026-11-30", "kwh": round(4 + (n * 7 % 23) / 5, 1)} for n in range(45)]
failures = {"cursor=20": [429], "cursor=40": [503]}       # scripted trouble, by query string

def supplier(request):
    query = str(request.url.params)
    key = next((k for k in failures if k in query), None)
    if key and failures[key]:
        status = failures[key].pop()
        return httpx.Response(status, headers={"Retry-After": "2"} if status == 429 else {})
    start, limit = int(request.url.params.get("cursor", "0")), int(request.url.params["limit"])
    nxt = start + limit if start + limit < len(READINGS) else None
    return httpx.Response(200, json={"data": READINGS[start:start + limit],
                                     "next_cursor": None if nxt is None else str(nxt)})

class SupplierClient:
    RETRY_STATUSES = {408, 429, 502, 503, 504}

    def __init__(self, client, sleep, rand=random.random, max_attempts=4, base_delay=1.0, raw_dir="raw"):
        self.client, self.sleep, self.rand = client, sleep, rand
        self.max_attempts, self.base_delay, self.raw_dir = max_attempts, base_delay, Path(raw_dir)

    def _get(self, path, params):
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self.client.get(path, params=params)
            except httpx.TransportError:
                if attempt == self.max_attempts:
                    raise
                response = None
            if response is not None and response.status_code not in self.RETRY_STATUSES:
                return response.raise_for_status()
            if attempt == self.max_attempts:
                return response.raise_for_status()
            retry_after = response.headers.get("retry-after") if response is not None else None
            delay = float(retry_after) if retry_after and retry_after.isdigit() else \
                self.rand() * self.base_delay * 2 ** (attempt - 1)
            status = response.status_code if response is not None else "no answer"
            print(f"   attempt {attempt} got {status}, waiting {delay:.2f} s")
            self.sleep(delay)

    def readings(self, day, page_size=20, max_pages=1000):
        params = {"date": day, "limit": page_size}
        for page in range(max_pages):
            response = self._get("/readings", params)
            raw = self.raw_dir / day / f"page-{page:04}.json"
            raw.parent.mkdir(parents=True, exist_ok=True)
            raw.write_bytes(response.content)                  # keep exactly what arrived
            body = response.json()
            yield from body["data"]
            if body["next_cursor"] is None:
                return
            params["cursor"] = body["next_cursor"]
        raise RuntimeError(f"more than {max_pages} pages: is the API looping?")

waits = []
with httpx.Client(base_url="https://api.supplier.example/v2", timeout=10.0,
                  transport=httpx.MockTransport(supplier)) as http:
    api = SupplierClient(http, sleep=waits.append, rand=random.Random(1).random)
    readings = list(api.readings("2026-11-30"))

print(len(readings), "readings; waited", [round(w, 2) for w in waits], "seconds")
print("raw pages:", sorted(p.name for p in Path("raw/2026-11-30").iterdir()))
high = [r for r in readings if r["kwh"] > 8]
print(len(high), "flats used more than 8 kWh, first:", high[0])
```

The job survived a rate limit and an outage, waited as long as the server asked (2 seconds) or a jittered backoff, and kept every page as it arrived. Notice what the design gives you:

- **One place for the rules.** Timeouts, retries, pagination and raw storage live in `SupplierClient`. The analysis code just iterates over readings.
- **Injected `sleep` and `rand`**, so tests run instantly and deterministically. [Testing in depth](/learn/professional-python/testing-in-depth) builds on this.
- **A page limit**, so a bug on the server can't trap the job in an endless loop.
- **Only `GET`s are retried.** If this client ever sends readings *to* the supplier with `POST`, it needs an idempotency key before it may retry.

## How it's done at work

- **A thin client class per external API**, like `SupplierClient`, with typed results. Pydantic models (from the backend phase) validate responses at the boundary, so a changed field fails loudly at the edge instead of quietly corrupting data downstream.
- **Mock the transport in tests**, as this lesson does, or use libraries built on the same idea, such as respx or pytest-httpx. Some teams also record real responses once and replay them in tests ("VCR" style), and run a small **contract test** against the real API every day to catch changes.
- **Observe it.** Log every request's method, path, status and duration (not its headers), count retries and 429s, and alert when they climb.
- **Secrets in a secret manager**, rotated, one key per environment.
- **Reviewers look for** missing timeouts, retries on `POST` without an idempotency key, retry loops with no cap or no backoff, `Retry-After` ignored, f-string URLs built from user input, tokens in logs, pagination that can loop forever, and scrapers with no rate limit or no check that the page parsed.

## Common mistakes

- **No timeout** (`requests` has none by default).
- **Retrying everything**: 400s that will never succeed, or payments that already went through.
- **Retrying instantly in a tight loop**, which turns a hiccup into an outage and gets you blocked.
- **Ignoring `Retry-After`**.
- **Assuming a short page means the last page**, or never stopping on a server bug.
- **Parsing without saving the raw response**, so mistakes can't be repaired later.
- **Scraping when there's an API**, or scraping personal data without approval.
- **Selectors tied to layout**, and saving zero rows silently when the site changes.

## Practice

:::exercise api-cursor-pages Follow the cursor
A logistics company's carrier API lists shipments a page at a time. `GET <path>?limit=<n>` returns `{"data": [...], "next_cursor": "..."}`; to get the next page, send the same request with `cursor=<next_cursor>` added. The last page has `"next_cursor": null`.

Write `fetch_all(client, path, page_size=50, max_pages=100)` that returns every item from every page, in order. Use `client.get(path, params=...)` and `raise_for_status()`. Rules:

- send `limit=page_size` on every request, and no `cursor` on the first,
- keep going until `next_cursor` is `None`, even if a page has fewer items than `page_size` (this API sometimes returns short pages in the middle),
- if you'd need more than `max_pages` requests, raise `RuntimeError` instead of looping forever.

@@starter
import httpx

def fetch_all(client, path, page_size=50, max_pages=100):
    body = client.get(path, params={"limit": page_size}).raise_for_status().json()
    return body["data"]

@@solution
import httpx

def fetch_all(client, path, page_size=50, max_pages=100):
    items = []
    params = {"limit": page_size}
    for _ in range(max_pages):
        body = client.get(path, params=params).raise_for_status().json()
        items.extend(body["data"])
        if body["next_cursor"] is None:
            return items
        params["cursor"] = body["next_cursor"]
    raise RuntimeError(f"gave up after {max_pages} pages")

@@tests
import httpx

class FakeCarrierAPI:
    """Serves `total` shipments. Cursors are opaque strings. short_pages makes some pages smaller than asked."""
    def __init__(self, total, short_pages=(), endless=False):
        self.items = [{"shipment": f"SHP-{n:05}"} for n in range(total)]
        self.short_pages = set(short_pages)
        self.endless = endless
        self.requests = []

    def handler(self, request):
        params = dict(request.url.params)
        self.requests.append(params)
        if request.url.path != "/v1/shipments":
            return httpx.Response(404, json={"error": "wrong path"})
        start = int(params["cursor"].removeprefix("c-")) if "cursor" in params else 0
        limit = int(params["limit"])
        page_number = len(self.requests) - 1
        size = 3 if page_number in self.short_pages else limit
        page = self.items[start:start + size]
        end = start + len(page)
        more = self.endless or end < len(self.items)
        return httpx.Response(200, json={"data": page, "next_cursor": f"c-{end}" if more else None})

def client_for(api):
    return httpx.Client(base_url="https://carrier.example", transport=httpx.MockTransport(api.handler))

def test_all_items_in_order():
    """Collects 120 shipments over 3 pages of 50, in order"""
    api = FakeCarrierAPI(120)
    with client_for(api) as client:
        got = fetch_all(client, "/v1/shipments", page_size=50)
    assert [s["shipment"] for s in got] == [s["shipment"] for s in api.items], f"got {len(got)} items"
    assert len(api.requests) == 3, f"made {len(api.requests)} requests, expected 3"

def test_parameters():
    """Sends limit on every request and the cursor from the previous page"""
    api = FakeCarrierAPI(25)
    with client_for(api) as client:
        fetch_all(client, "/v1/shipments", page_size=10)
    assert api.requests[0] == {"limit": "10"}, f"first request sent {api.requests[0]}"
    assert api.requests[1] == {"limit": "10", "cursor": "c-10"}, f"second request sent {api.requests[1]}"

def test_short_page_in_the_middle():
    """A short page isn't the last page: follow next_cursor"""
    api = FakeCarrierAPI(30, short_pages={1})
    with client_for(api) as client:
        got = fetch_all(client, "/v1/shipments", page_size=10)
    assert len(got) == 30, f"got {len(got)} of 30 shipments: stop only when next_cursor is None"

def test_empty():
    """No shipments: an empty list from one request"""
    api = FakeCarrierAPI(0)
    with client_for(api) as client:
        assert fetch_all(client, "/v1/shipments") == []
    assert len(api.requests) == 1

def test_endless_api():
    """An API that never stops gives a RuntimeError after max_pages requests"""
    api = FakeCarrierAPI(1000, endless=True)
    with client_for(api) as client:
        try:
            fetch_all(client, "/v1/shipments", page_size=5, max_pages=7)
        except RuntimeError:
            assert len(api.requests) == 7, f"made {len(api.requests)} requests with max_pages=7"
            return
    raise AssertionError("expected RuntimeError when the pages never end")

def test_errors_raise():
    """An error status raises instead of being parsed"""
    api = FakeCarrierAPI(10)
    with client_for(api) as client:
        try:
            fetch_all(client, "/v1/wrong")
        except httpx.HTTPStatusError:
            return
    raise AssertionError("call raise_for_status() so a 404 raises httpx.HTTPStatusError")

@@hint
Keep a `params` dict. After each page, `params["cursor"] = body["next_cursor"]`. Loop with `for _ in range(max_pages):` and raise after the loop.
:::

:::exercise api-retry-decision Decide whether to retry
Write `retry_delay(method, status, headers, attempt, base_delay, rand)`, the decision at the heart of an HTTP retry loop. It returns the number of seconds to wait before trying again, or `None` for "don't retry".

- `status` is the response's status code, or `None` if no response arrived (a timeout or refused connection).
- Retry only if `status` is `None` or one of 408, 429, 502, 503, 504.
- Retry only if the request is safe to repeat: the method is `GET`, `HEAD`, `OPTIONS`, `PUT` or `DELETE` (in any case), **or** the headers include an `Idempotency-Key` (header names are case-insensitive).
- If the headers include `Retry-After` with a whole number of seconds, wait exactly that long.
- Otherwise wait `rand() * base_delay * 2 ** (attempt - 1)`, where `attempt` is 1 after the first failure (exponential backoff with full jitter).

`headers` is a plain dict here; it holds the request's headers merged with the response's.

@@starter
def retry_delay(method, status, headers, attempt, base_delay, rand):
    if status in (500, 502, 503, 504):
        return base_delay
    return None

@@solution
RETRY_STATUSES = {408, 429, 502, 503, 504}
IDEMPOTENT = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}

def retry_delay(method, status, headers, attempt, base_delay, rand):
    lower = {name.lower(): value for name, value in headers.items()}
    if status is not None and status not in RETRY_STATUSES:
        return None
    if method.upper() not in IDEMPOTENT and "idempotency-key" not in lower:
        return None
    retry_after = lower.get("retry-after", "").strip()
    if retry_after.isdigit():
        return float(retry_after)
    return rand() * base_delay * 2 ** (attempt - 1)

@@tests
import math

def fixed(value):
    return lambda: value

def test_which_statuses():
    """Retries 408, 429, 502, 503, 504 and no response; not 400, 401, 404, 409, 422 or 500"""
    for status in (408, 429, 502, 503, 504, None):
        assert retry_delay("GET", status, {}, 1, 1.0, fixed(0.5)) is not None, f"GET with status {status} should be retried"
    for status in (400, 401, 403, 404, 409, 422, 500):
        assert retry_delay("GET", status, {}, 1, 1.0, fixed(0.5)) is None, f"status {status} should not be retried"

def test_unsafe_methods():
    """POST and PATCH are only retried with an Idempotency-Key"""
    assert retry_delay("POST", 503, {}, 1, 1.0, fixed(0.5)) is None, "a POST without an idempotency key might run twice"
    assert retry_delay("patch", None, {}, 1, 1.0, fixed(0.5)) is None
    assert retry_delay("POST", 503, {"Idempotency-Key": "pay-81f3"}, 1, 1.0, fixed(0.5)) is not None
    assert retry_delay("POST", 503, {"idempotency-key": "pay-81f3"}, 1, 1.0, fixed(0.5)) is not None, "header names are case-insensitive"

def test_safe_methods_any_case():
    """GET, HEAD, OPTIONS, PUT and DELETE are safe, in any case"""
    for method in ("get", "HEAD", "Options", "PUT", "delete"):
        assert retry_delay(method, 503, {}, 1, 1.0, fixed(0.5)) is not None, f"{method} should be retried"

def test_retry_after():
    """Retry-After in seconds is used exactly"""
    assert retry_delay("GET", 429, {"Retry-After": "7"}, 1, 1.0, fixed(0.5)) == 7
    assert retry_delay("GET", 503, {"retry-after": "120"}, 3, 1.0, fixed(0.5)) == 120

def test_backoff_with_jitter():
    """Without Retry-After: rand() * base_delay * 2 ** (attempt - 1)"""
    assert math.isclose(retry_delay("GET", 503, {}, 1, 0.5, fixed(1.0)), 0.5)
    assert math.isclose(retry_delay("GET", 503, {}, 3, 0.5, fixed(1.0)), 2.0)
    assert math.isclose(retry_delay("GET", 503, {}, 4, 0.5, fixed(0.25)), 1.0)
    assert retry_delay("GET", 503, {}, 2, 0.5, fixed(0.0)) == 0

def test_unreadable_retry_after_falls_back():
    """A Retry-After that isn't a whole number of seconds falls back to backoff"""
    assert math.isclose(retry_delay("GET", 429, {"Retry-After": "soon"}, 2, 1.0, fixed(0.5)), 1.0)

@@hint
Lower-case the header names first: `{name.lower(): value for name, value in headers.items()}`. Then check the status, then the method, then `Retry-After`.

@@hint
`"120".isdigit()` is `True` and `"soon".isdigit()` is `False`.
:::

:::exercise api-send-with-retries A retrying request
Now build the loop. `retry_delay` from the previous exercise is provided. Write `send_with_retries(client, method, url, *, max_attempts=4, base_delay=0.5, sleep, rand, **kwargs)`:

- send `client.request(method, url, **kwargs)` (pass `kwargs` through: they hold `json=`, `headers=` and so on),
- after a response, or an `httpx.TransportError`, ask `retry_delay` what to do. Give it the request's headers merged with the response's (`{**dict(response.request.headers), **dict(response.headers)}`), or just the request's headers when there was no response (`kwargs.get("headers", {})`),
- if it says retry and attempts remain, call `sleep(delay)` and try again,
- otherwise: return the response if there was one (successful or not; the caller decides), or re-raise the transport error.

Never make more than `max_attempts` requests in total.

@@starter
import httpx

RETRY_STATUSES = {408, 429, 502, 503, 504}
IDEMPOTENT = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}

def retry_delay(method, status, headers, attempt, base_delay, rand):
    lower = {name.lower(): value for name, value in headers.items()}
    if status is not None and status not in RETRY_STATUSES:
        return None
    if method.upper() not in IDEMPOTENT and "idempotency-key" not in lower:
        return None
    retry_after = lower.get("retry-after", "").strip()
    if retry_after.isdigit():
        return float(retry_after)
    return rand() * base_delay * 2 ** (attempt - 1)

def send_with_retries(client, method, url, *, max_attempts=4, base_delay=0.5, sleep, rand, **kwargs):
    return client.request(method, url, **kwargs)

@@solution
import httpx

RETRY_STATUSES = {408, 429, 502, 503, 504}
IDEMPOTENT = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}

def retry_delay(method, status, headers, attempt, base_delay, rand):
    lower = {name.lower(): value for name, value in headers.items()}
    if status is not None and status not in RETRY_STATUSES:
        return None
    if method.upper() not in IDEMPOTENT and "idempotency-key" not in lower:
        return None
    retry_after = lower.get("retry-after", "").strip()
    if retry_after.isdigit():
        return float(retry_after)
    return rand() * base_delay * 2 ** (attempt - 1)

def send_with_retries(client, method, url, *, max_attempts=4, base_delay=0.5, sleep, rand, **kwargs):
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.request(method, url, **kwargs)
        except httpx.TransportError:
            delay = retry_delay(method, None, kwargs.get("headers", {}), attempt, base_delay, rand)
            if delay is None or attempt == max_attempts:
                raise
        else:
            headers = {**dict(response.request.headers), **dict(response.headers)}
            delay = retry_delay(method, response.status_code, headers, attempt, base_delay, rand)
            if delay is None or attempt == max_attempts:
                return response
        sleep(delay)

@@tests
import httpx

class ScriptedServer:
    """Answers each request with the next item in `script`: a status code, (status, headers), or 'drop'."""
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def handler(self, request):
        self.calls.append((request.method, request.content))
        item = self.script.pop(0) if self.script else 200
        if item == "drop":
            raise httpx.ConnectError("connection refused", request=request)
        status, headers = item if isinstance(item, tuple) else (item, {})
        return httpx.Response(status, headers=headers, json={"status": status})

def run(script, method="GET", max_attempts=4, **kwargs):
    server = ScriptedServer(script)
    waits = []
    with httpx.Client(base_url="https://api.example", transport=httpx.MockTransport(server.handler)) as client:
        try:
            result = send_with_retries(client, method, "/rates", max_attempts=max_attempts, base_delay=1.0,
                                       sleep=waits.append, rand=lambda: 0.5, **kwargs)
        except httpx.TransportError as error:
            result = error
    return result, server, waits

def test_success_first_time():
    """A 200 is returned straight away, with no waiting"""
    result, server, waits = run([200])
    assert result.status_code == 200 and len(server.calls) == 1 and waits == []

def test_retries_then_succeeds():
    """503, then a dropped connection, then 200: three requests, two waits with backoff"""
    result, server, waits = run([503, "drop", 200])
    assert isinstance(result, httpx.Response) and result.status_code == 200, f"got {result!r}"
    assert len(server.calls) == 3, f"made {len(server.calls)} requests"
    assert waits == [0.5, 1.0], f"waited {waits}; expected rand() * 1.0 * 2 ** (attempt - 1) = [0.5, 1.0]"

def test_honours_retry_after():
    """A 429 with Retry-After: 30 waits 30 seconds"""
    result, server, waits = run([(429, {"Retry-After": "30"}), 200])
    assert waits == [30.0] and result.status_code == 200, f"waits {waits}"

def test_gives_up_after_max_attempts():
    """Four 503s with max_attempts=4: four requests, three waits, the last response returned"""
    result, server, waits = run([503] * 10)
    assert len(server.calls) == 4, f"made {len(server.calls)} requests; max_attempts is 4"
    assert len(waits) == 3, f"waited {len(waits)} times; there's no point waiting after the last attempt"
    assert isinstance(result, httpx.Response) and result.status_code == 503

def test_transport_error_reraised():
    """If every attempt drops, the ConnectError is raised"""
    result, server, waits = run(["drop"] * 5, max_attempts=3)
    assert isinstance(result, httpx.ConnectError), f"expected the ConnectError to be raised, got {result!r}"
    assert len(server.calls) == 3

def test_no_retry_on_client_error():
    """A 400 is returned at once"""
    result, server, waits = run([400, 200])
    assert result.status_code == 400 and len(server.calls) == 1 and waits == []

def test_post_needs_an_idempotency_key():
    """A failed POST isn't retried, unless it carries an Idempotency-Key"""
    result, server, waits = run([503, 200], method="POST", json={"amount_pence": 4999})
    assert len(server.calls) == 1, "a POST without an idempotency key must not be retried"
    result, server, waits = run(["drop", 200], method="POST", json={"amount_pence": 4999})
    assert len(server.calls) == 1 and isinstance(result, httpx.ConnectError), \
        "a POST that may have reached the server must not be retried without an idempotency key"
    result, server, waits = run(["drop", 200], method="POST", json={"amount_pence": 4999},
                                headers={"Idempotency-Key": "pay-7f2e"})
    assert len(server.calls) == 2 and result.status_code == 200, "with an Idempotency-Key, the POST can be retried"
    assert server.calls[0] == server.calls[1], "send the same body on the retry"

@@hint
Loop `for attempt in range(1, max_attempts + 1):`. Put `client.request` in `try`; in `except httpx.TransportError:` decide with `status=None`, in `else:` with the response's status.

@@hint
If `delay is None or attempt == max_attempts`, stop: `raise` (inside the except block) or `return response`. Otherwise `sleep(delay)` and loop again.
:::

:::exercise api-scrape-products Scrape a price list
A retailer monitors a supplier's public price list, which has no API (and whose terms allow automated reading). Write `parse_products(html, base_url)` returning one dict per product row:

```python static
{"sku": "KT-100", "name": "Steel kettle 1.7L", "url": "https://shop.example/p/kt-100",
 "price_pence": 2499, "in_stock": True}
```

- product rows are the `tr` elements with a `data-sku` attribute inside `table.prices`,
- `name` is the text of the row's link, stripped; `url` is the link's `href` made absolute with `urllib.parse.urljoin(base_url, href)`,
- `price_pence` is the `td.price` text in pence as an int (`"£1,034.00"` is `103400`), or `None` if the cell is empty,
- `in_stock` is `False` if the row contains an element with the class `oos`, otherwise `True`,
- if the page has no `table.prices` at all, raise `ValueError`: the site has changed, or you were sent an error page, and saving nothing silently would hide it.

@@starter
from bs4 import BeautifulSoup
from urllib.parse import urljoin

def parse_products(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    return []

@@solution
from bs4 import BeautifulSoup
from urllib.parse import urljoin

def to_pence(text):
    cleaned = text.strip().replace("£", "").replace(",", "")
    if not cleaned:
        return None
    pounds, _, pence = cleaned.partition(".")
    return int(pounds) * 100 + int((pence + "00")[:2])

def parse_products(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table.prices")
    if table is None:
        raise ValueError("no table.prices on the page: has the site changed?")
    products = []
    for row in table.select("tr[data-sku]"):
        link = row.select_one("a")
        products.append({
            "sku": row["data-sku"],
            "name": link.get_text(strip=True),
            "url": urljoin(base_url, link["href"]),
            "price_pence": to_pence(row.select_one("td.price").get_text()),
            "in_stock": row.select_one(".oos") is None,
        })
    return products

@@tests
PAGE = """
<html><body>
<nav><a href="/">Home</a></nav>
<table class="prices">
  <tr><th>Product</th><th>Price</th><th>Stock</th></tr>
  <tr data-sku="KT-100"><td><a href="/p/kt-100"> Steel kettle 1.7L </a></td><td class="price">£24.99</td><td>In stock</td></tr>
  <tr data-sku="KT-220"><td><a href="/p/kt-220">Glass kettle</a></td><td class="price"> £1,034.00 </td><td><span class="oos">Out of stock</span></td></tr>
  <tr data-sku="TS-010"><td><a href="https://cdn.example/p/ts-010">Toaster</a></td><td class="price">£0.29</td><td>In stock</td></tr>
  <tr data-sku="KT-305"><td><a href="p/kt-305">Travel kettle</a></td><td class="price"></td><td>In stock</td></tr>
</table>
<table class="related"><tr data-sku="XX-1"><td><a href="/x">Not a product row</a></td><td class="price">£1.00</td></tr></table>
</body></html>
"""

def products():
    return parse_products(PAGE, "https://shop.example/kettles/")

def test_rows():
    """One dict per product row in table.prices, in page order"""
    got = products()
    assert [p["sku"] for p in got] == ["KT-100", "KT-220", "TS-010", "KT-305"], f"got {[p.get('sku') for p in got]}"

def test_names_and_urls():
    """Names are stripped and URLs are absolute"""
    got = {p["sku"]: p for p in products()}
    assert got["KT-100"]["name"] == "Steel kettle 1.7L", f"name: {got['KT-100']['name']!r}"
    assert got["KT-100"]["url"] == "https://shop.example/p/kt-100"
    assert got["TS-010"]["url"] == "https://cdn.example/p/ts-010", "an absolute href stays as it is"
    assert got["KT-305"]["url"] == "https://shop.example/kettles/p/kt-305", "a relative href is relative to the page"

def test_prices():
    """Prices are whole pence, and an empty price is None"""
    got = {p["sku"]: p["price_pence"] for p in products()}
    assert got == {"KT-100": 2499, "KT-220": 103400, "TS-010": 29, "KT-305": None}, f"got {got}"
    assert all(isinstance(v, int) for v in got.values() if v is not None), "use ints, not floats, for money"

def test_stock():
    """A row with an .oos element is out of stock"""
    got = {p["sku"]: p["in_stock"] for p in products()}
    assert got == {"KT-100": True, "KT-220": False, "TS-010": True, "KT-305": True}, f"got {got}"

def test_changed_page():
    """A page without table.prices raises ValueError"""
    try:
        parse_products("<html><body><h1>Please verify you are human</h1></body></html>", "https://shop.example/")
    except ValueError:
        return
    raise AssertionError("expected ValueError when table.prices is missing")

@@hint
`table = soup.select_one("table.prices")`, then `table.select("tr[data-sku]")`. In each row: `row["data-sku"]`, `row.select_one("a")`, `row.select_one("td.price").get_text()`.

@@hint
For the price, strip spaces, remove `£` and `,`, then split pounds and pence with `.partition(".")`. Avoid `float`: `float("0.29") * 100` is `28.999999999999996`.
:::

:::quiz apis-quiz Quick check
? A nightly job calls a partner's API with `requests.get(url)` and occasionally runs until morning. What's the most likely cause?
- [x] No timeout: `requests` waits forever by default when a server stops answering
- [ ] The API is too slow for Python
- [ ] It needs async
> Always set a timeout. httpx defaults to 5 seconds per stage; `requests` has no default.

? A `POST /payments` request times out. Should your client retry it automatically?
- [ ] Yes, timeouts are always temporary
- [x] Only if the request carries an idempotency key the server honours, because the first attempt may have succeeded
- [ ] No, never retry anything after a timeout
> A timeout means you don't know what happened on the server. Retrying a non-idempotent request without a key can charge twice.

? Which responses should a well-behaved client retry? (Choose all that apply.)
- [x] 503 Service Unavailable
- [x] 429 Too Many Requests, after the time in Retry-After
- [ ] 401 Unauthorized
- [ ] 422 Unprocessable Content
> 4xx errors other than 408 and 429 mean your request is wrong and will fail the same way again.

? Your scraper's selector suddenly finds zero products, and the job "succeeds", saving an empty file. What should it have done?
- [x] Treated "no rows found" as an error and failed loudly, keeping the raw HTML for inspection
- [ ] Retried until it found some rows
- [ ] Switched to a regular expression
> An empty result usually means the page changed or you were served an error or CAPTCHA page. Silent success hides it.

? You want to collect public profile pages (names, job titles, locations) from a professional networking site for a sales list. What should you do first?
- [ ] Check robots.txt; if it allows it, go ahead
- [x] Check the site's terms and ask your data-protection lead, because it's personal data and the terms may forbid scraping
- [ ] Use rotating IP addresses so you don't get blocked
> robots.txt is only one of the rules. Personal data needs a lawful basis under GDPR, and getting around blocks is a clear sign you shouldn't be doing it.
:::

## What's next

[Type hints and clean code](/learn/professional-python/type-hints-and-clean-code) adds a checker that catches whole classes of bugs before the code runs, and the habits that keep code like `SupplierClient` readable. After the pytest lesson, [Testing in depth](/learn/professional-python/testing-in-depth) turns this lesson's fake servers into a skill: fakes, stubs and mocks, patching, and controlling time and randomness.
