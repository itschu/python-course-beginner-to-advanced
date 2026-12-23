---
title: Caching and rate limiting
summary: Serve repeated requests without repeating the work, and stop any one client from overwhelming the API. Cache-aside with TTLs and invalidation, stampedes, HTTP caching with ETags and 304, Redis, then fixed-window, sliding-window and token-bucket limits per user and per IP, with 429 and Retry-After. All built behind a store interface with an injected clock, so it can be tested.
minutes: 75
kind: lesson
---

The homeware shop opens its product catalogue to partner sites. Within a week, one partner's price-comparison crawler asks for every product every few seconds, the same 92 products, hundreds of thousands of times a day. Meanwhile someone discovers the login page's "text me a code" button and makes it send thousands of SMS messages to premium-rate numbers, each one paid for by the shop.

The first problem is about **caching**: answering a repeated question without redoing the work. The second is about **rate limiting**: deciding how often each client may ask at all. Both are built from the same two pieces, a fast key-value store and a clock, so this lesson builds both behind small interfaces you can swap: an in-memory store here, Redis in production, and a fake clock in tests.

## A store and a clock you can swap

Code that reads `time.time()` directly can only be tested by waiting. Code that's handed a clock can be tested by moving the clock. The same goes for the store: write against a small interface, and the in-memory version and the Redis version become interchangeable.

```python
import time
from typing import Any, Protocol

class Clock(Protocol):
    def now(self) -> float: ...

class SystemClock:
    def now(self) -> float:
        return time.monotonic()          # never jumps backwards, unlike the wall clock

class FakeClock:
    def __init__(self, start: float = 0.0):
        self.t = start
    def now(self) -> float:
        return self.t
    def advance(self, seconds: float) -> None:
        self.t += seconds

class Store(Protocol):
    def get(self, key: str) -> Any | None: ...
    def set(self, key: str, value: Any, ttl: float) -> None: ...
    def delete(self, key: str) -> None: ...

class MemoryStore:
    """A dict with expiry times, like a tiny Redis inside the process."""
    def __init__(self, clock: Clock):
        self.clock, self.data = clock, {}
    def get(self, key):
        item = self.data.get(key)
        if item is None:
            return None
        value, expires_at = item
        if self.clock.now() >= expires_at:
            del self.data[key]
            return None
        return value
    def set(self, key, value, ttl):
        self.data[key] = (value, self.clock.now() + ttl)
    def delete(self, key):
        self.data.pop(key, None)

clock = FakeClock()
store = MemoryStore(clock)
store.set("product:101", {"name": "Cafetiere", "price_pence": 2499}, ttl=60)
print(store.get("product:101"))
clock.advance(59.9)
print(store.get("product:101") is not None, "after 59.9 s")
clock.advance(0.1)
print(store.get("product:101"), "after 60 s")
```

Every later cell uses these same three classes (repeated, because each cell runs on its own). Note `time.monotonic()` for measuring intervals: the wall clock can jump when the computer syncs its time.

## Cache-aside

The most common pattern is **cache-aside** (also called lazy loading): look in the cache; on a **miss**, load from the database and store the result with a **time to live** (TTL); on a **hit**, skip the database. Here the "database" is the shop's product table, with a counter of how often it's queried, and the traffic is a crawler-like stream where a few popular products get most of the requests:

```python
import random
import time

import pandas as pd

class FakeClock:
    def __init__(self, start=0.0): self.t = start
    def now(self): return self.t
    def advance(self, seconds): self.t += seconds

class MemoryStore:
    def __init__(self, clock): self.clock, self.data = clock, {}
    def get(self, key):
        item = self.data.get(key)
        if item is None or self.clock.now() >= item[1]:
            self.data.pop(key, None)
            return None
        return item[0]
    def set(self, key, value, ttl): self.data[key] = (value, self.clock.now() + ttl)
    def delete(self, key): self.data.pop(key, None)

products = pd.read_csv("data/products.csv").set_index("product_id")
db_queries = 0

def load_product(product_id):
    global db_queries
    db_queries += 1
    row = products.loc[product_id]
    return {"id": int(product_id), "name": row["product_name"], "price_pence": int(row["unit_price_pence"])}

def get_product(store, product_id, ttl=60):
    key = f"product:{product_id}"
    cached = store.get(key)
    if cached is not None:
        return cached
    product = load_product(product_id)
    store.set(key, product, ttl)
    return product

rng = random.Random(7)
ids = list(products.index)
weights = [1 / (rank + 1) for rank in range(len(ids))]          # a few products are far more popular
requests = rng.choices(ids, weights=weights, k=20_000)

for ttl in [0, 10, 60, 600]:
    clock, db_queries = FakeClock(), 0
    store = MemoryStore(clock)
    for product_id in requests:                                  # 20,000 requests spread over an hour
        clock.advance(3600 / len(requests))
        if ttl:
            get_product(store, product_id, ttl)
        else:
            load_product(product_id)
    print(f"TTL {ttl:4} s: {db_queries:6} database queries, hit rate {1 - db_queries / len(requests):.1%}")
```

Even a 10-second TTL more than halves the database work, because popular items are requested many times within any 10 seconds, and a minute removes over 80% of it. Longer TTLs save more, at the cost of serving older data. That's the real decision: **how stale may this answer be?** A product description can be an hour old; a price shown at checkout must not be; a stock level somewhere in between, as long as the final order checks the real one.

What to keep in mind with cache-aside:

- **Cache what's expensive and read often.** Caching what's cheap or rarely repeated adds a network hop and memory for nothing.
- **Cache keys must include everything the answer depends on**: the id, but also the currency, language, user (for personal data) and a version of the format (`product:v2:101`), so a deploy that changes the shape doesn't read old entries.
- **A cache is not storage.** Entries can disappear at any moment (evicted for memory, or a restart), and the code must still work, just slower.
- **Bound the memory.** An in-process dict grows without limit; `functools.lru_cache(maxsize=...)` and Redis's `maxmemory` with an eviction policy don't.

## Invalidation

When a price changes, the cached copy is wrong until its TTL runs out. You can wait, or **invalidate**: delete the cached entry when the data changes, so the next read loads the new value.

```python
class FakeClock:
    def __init__(self, start=0.0): self.t = start
    def now(self): return self.t
    def advance(self, seconds): self.t += seconds

class MemoryStore:
    def __init__(self, clock): self.clock, self.data = clock, {}
    def get(self, key):
        item = self.data.get(key)
        if item is None or self.clock.now() >= item[1]:
            self.data.pop(key, None)
            return None
        return item[0]
    def set(self, key, value, ttl): self.data[key] = (value, self.clock.now() + ttl)
    def delete(self, key): self.data.pop(key, None)

database = {101: {"name": "Cafetiere", "price_pence": 2499}}

def get_product(store, pid):
    cached = store.get(f"product:{pid}")
    if cached is None:
        cached = dict(database[pid])
        store.set(f"product:{pid}", cached, ttl=600)
    return cached

def update_price(store, pid, price, invalidate):
    database[pid]["price_pence"] = price           # in real code: commit the transaction first...
    if invalidate:
        store.delete(f"product:{pid}")             # ...then delete the cache entry

for invalidate in [False, True]:
    clock = FakeClock()
    store = MemoryStore(clock)
    database[101]["price_pence"] = 2499
    get_product(store, 101)
    update_price(store, 101, 1999, invalidate)     # a sale starts
    clock.advance(5)
    print(f"invalidate={invalidate}: shop shows {get_product(store, 101)['price_pence']}p, database says {database[101]['price_pence']}p")
```

Invalidation has traps of its own:

- **Delete after the commit**, never before: delete first, and a request in between can reload the old value and cache it for another ten minutes.
- **Even then, a race remains.** A slow reader loads the old row, the writer commits and deletes, then the slow reader stores what it loaded. A TTL is the safety net that bounds how long that can last, so keep one even when you invalidate.
- **Know every key a change affects**: the product page, the category listing, the search results. When that list gets long, put a version number in the key prefix (`catalogue:v57:...`) and bump it on any change, which orphans every old entry at once.

## Stampedes

When a popular entry expires, every request that arrives before it's reloaded misses at the same moment, and they all hit the database together. This **cache stampede** (or thundering herd) is how caches cause outages: the database was sized for the cached load. The cure is to let only one request load while the others wait for its result, often called **single-flight** or request coalescing:

```python
import asyncio

loads = 0

async def load_bestsellers():
    global loads
    loads += 1
    await asyncio.sleep(0.05)                      # a heavy query
    return ["Cafetiere", "Linen tea towel", "Enamel mug"]

class Cache:
    def __init__(self, single_flight):
        self.value, self.single_flight, self.in_flight = None, single_flight, None

    async def get(self):
        if self.value is not None:
            return self.value
        if not self.single_flight:
            self.value = await load_bestsellers()
            return self.value
        if self.in_flight is None:                 # the first miss starts the load...
            self.in_flight = asyncio.ensure_future(load_bestsellers())
        task = self.in_flight
        try:
            self.value = await asyncio.shield(task)   # ...and every other request awaits the same one
        finally:
            if self.in_flight is task and task.done():
                self.in_flight = None              # so a later expiry can start a fresh load
        return self.value

for single_flight in [False, True]:
    loads = 0
    cache = Cache(single_flight)                   # the entry has just expired
    results = await asyncio.gather(*(cache.get() for _ in range(200)))
    print(f"single_flight={single_flight}: 200 requests, {loads} database loads, all answers equal: {len(set(map(tuple, results))) == 1}")
```

This works within one process. Across many processes, a Redis lock does the same (`SET lock:key me NX EX 10`: only one process gets it). Two other defences are common:

- **Jitter the TTL** (for example 600 seconds ± 10%), so entries written together don't all expire together.
- **Serve stale while revalidating**: keep the old value a little past its TTL and refresh it in the background, so no request waits for the reload.

## HTTP caching: let the client keep it

The cheapest request is the one that never reaches your server. HTTP has caching built in, controlled by response headers:

- **`Cache-Control: max-age=60`**: the client (and shared caches such as CDNs) may reuse the response for 60 seconds without asking. Add `public` if shared caches may store it, `private` if only the user's own browser may (anything personal), `no-store` for things that must never be kept (account pages, anything with a token).
- **`ETag`**: a fingerprint of the response body. Once `max-age` has passed, the client asks again with `If-None-Match: <etag>`; if nothing changed, the server answers **`304 Not Modified`** with no body. The server still does the lookup, but sends a few bytes instead of the whole representation.

```python
import hashlib
import json

import httpx
from fastapi import FastAPI, HTTPException, Request, Response

PRODUCTS = {101: {"id": 101, "name": "Cafetiere", "price_pence": 2499}}
app = FastAPI()

@app.get("/products/{product_id}")
async def get_product(product_id: int, request: Request):
    product = PRODUCTS.get(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="No such product")
    body = json.dumps(product, separators=(",", ":"), sort_keys=True).encode()
    etag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
    headers = {"ETag": etag, "Cache-Control": "public, max-age=60"}
    if etag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    first = await client.get("/products/101")
    print(first.status_code, first.headers["etag"], first.headers["cache-control"], len(first.content), "bytes")
    again = await client.get("/products/101", headers={"If-None-Match": first.headers["etag"]})
    print(again.status_code, len(again.content), "bytes")
    PRODUCTS[101]["price_pence"] = 1999
    changed = await client.get("/products/101", headers={"If-None-Match": first.headers["etag"]})
    print(changed.status_code, changed.json(), "new etag:", changed.headers["etag"])
```

The ETag must change whenever the body does, so hash the exact bytes you send (or use a version number or `updated_at` from the database, which avoids building the body just to compare). Two refinements in the standard: a `W/` prefix marks a **weak** ETag ("equivalent", not byte-identical), and `If-None-Match` may list several ETags; the comparison for `If-None-Match` ignores the `W/`. And when a response differs by a request header (language, encoding), say so with `Vary: Accept-Language` so shared caches keep the versions apart. CDNs such as Cloudflare and Fastly honour these headers, which makes `Cache-Control` the cheapest scaling tool you have for public data.

## Redis

An in-process cache is fast but private to each worker, lost on every restart, and each process holds its own copy. **Redis** (or its open-source fork **Valkey**) is a separate in-memory server that every process shares, with expiry built in. It isn't available in the browser, so this is static; it ran against Redis 8 with the `redis` package (`pip install redis`):

```python static
import json

import redis.asyncio as redis

r = redis.Redis(host="localhost", port=6379, decode_responses=True)

async def get_product(product_id, load):
    key = f"product:v1:{product_id}"
    cached = await r.get(key)                                   # None on a miss
    if cached is not None:
        return json.loads(cached)
    product = await load(product_id)
    await r.set(key, json.dumps(product), ex=300)               # ex: TTL in seconds
    return product

await r.delete("product:v1:101")                                # invalidate
await r.set("lock:product:101", "worker-1", nx=True, ex=10)     # True if we got the lock, None if someone has it
await r.ttl("product:v1:101")                                   # seconds left, -2 if the key doesn't exist
```

Redis runs each command atomically and one at a time, which makes it a natural home for counters: `INCR` adds 1 and returns the new value, with no lost updates however many processes call it. Treat it as a cache, not a database, unless you've configured persistence and understood its guarantees, and set `maxmemory` with an eviction policy such as `allkeys-lru` so it drops old entries instead of refusing writes.

## Rate limiting

A rate limit caps how many requests a client may make in a period. It protects against abuse (password guessing, scraping, SMS fraud), shares capacity fairly, and keeps costs bounded. Each algorithm makes a different trade-off between memory, accuracy and how it treats bursts. All three below use the injected clock:

```python
from collections import deque

class FakeClock:
    def __init__(self, start=0.0): self.t = start
    def now(self): return self.t
    def advance(self, seconds): self.t += seconds

class FixedWindow:
    """Count requests in each calendar window (minute 0, minute 1, ...). One counter per client."""
    def __init__(self, limit, window, clock):
        self.limit, self.window, self.clock, self.counts = limit, window, clock, {}
    def allow(self, key):
        slot = (key, int(self.clock.now() // self.window))
        self.counts[slot] = self.counts.get(slot, 0) + 1         # Redis: INCR + EXPIRE
        return self.counts[slot] <= self.limit

class SlidingLog:
    """Keep each request's time; allow if fewer than `limit` in the last `window` seconds. Exact, but stores every request."""
    def __init__(self, limit, window, clock):
        self.limit, self.window, self.clock, self.logs = limit, window, clock, {}
    def allow(self, key):
        log, now = self.logs.setdefault(key, deque()), self.clock.now()
        while log and log[0] <= now - self.window:
            log.popleft()
        if len(log) < self.limit:
            log.append(now)
            return True
        return False

class TokenBucket:
    """A bucket of `capacity` tokens, refilled at `rate` per second; each request takes one. Allows bursts, caps the average."""
    def __init__(self, capacity, rate, clock):
        self.capacity, self.rate, self.clock, self.buckets = capacity, rate, clock, {}
    def allow(self, key):
        now = self.clock.now()
        tokens, last = self.buckets.get(key, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.rate)
        allowed = tokens >= 1
        self.buckets[key] = (tokens - 1 if allowed else tokens, now)
        return allowed

def burst_at_boundary(limiter_class, **kwargs):
    """10 requests per minute allowed. A client sends 10 at 0:59.9 and 10 more at 1:00.1."""
    clock = FakeClock()
    limiter = limiter_class(clock=clock, **kwargs)
    clock.advance(59.9)
    first = sum(limiter.allow("client") for _ in range(10))
    clock.advance(0.2)
    second = sum(limiter.allow("client") for _ in range(10))
    return first + second

print("fixed window:", burst_at_boundary(FixedWindow, limit=10, window=60), "allowed in 0.2 s")
print("sliding log: ", burst_at_boundary(SlidingLog, limit=10, window=60), "allowed in 0.2 s")
print("token bucket:", burst_at_boundary(TokenBucket, capacity=10, rate=10 / 60), "allowed in 0.2 s")
```

- **Fixed window** is one counter per client per window, the cheapest possible, but a client can send twice the limit across a window boundary, as above.
- **Sliding log** is exact, but stores a timestamp per request: fine for "3 SMS per 15 minutes", too much for "1,000 requests per minute" across a million clients. A common middle ground, the **sliding window counter**, keeps the current and previous fixed-window counts and weights the previous one by how much of it still overlaps the sliding window.
- **Token bucket** allows a burst up to its capacity, then a steady rate. It stores two numbers per client and matches how people describe limits ("bursts of 10, 1 per 6 seconds on average"). Its relative, the **leaky bucket**, smooths requests into a constant outflow instead.

## Who is "a client"?

A limit is only as good as its key:

- **Authenticated requests**: limit per user or per API key. That's fair and can't be dodged by changing networks.
- **Anonymous requests** (login, sign-up, "send me a code"): limit per IP address, and also **per target**, such as per phone number or per account being logged into, because an attacker with many IP addresses can still be stopped by "3 codes per number per 15 minutes".
- **Behind a proxy or load balancer**, `request.client.host` is the proxy's address, so every user shares one limit. The real address is in `X-Forwarded-For`, but any client can send that header with any value. Trust it only when it was set by **your** proxy: Uvicorn's `--forwarded-allow-ips` lists the proxies whose headers it believes (by default only `127.0.0.1`), and then it puts the client's address in `request.client.host`.
- **Many users can share an IP** (an office, a mobile network's carrier-grade NAT), and one IPv6 user may control a whole `/64` network. Set per-IP limits generously, or limit IPv6 by prefix.
- **Global limits** on costly actions (total SMS per hour) cap the damage when everything else fails.

## Saying no properly: 429 and Retry-After

A limited request gets **`429 Too Many Requests`** with a **`Retry-After`** header saying how many seconds to wait (it may also be an HTTP date). Well-behaved clients, including the retry logic in [Calling APIs and web scraping](/learn/professional-python/calling-apis-and-web-scraping), honour it. Many APIs also send the limit and what's left; an IETF draft standardises `RateLimit-Policy` and `RateLimit` headers for this, but it isn't final, so check what your clients expect.

## Worked case: one-time codes by SMS

A pharmacy app logs people in with a code sent by text message. Each message costs money, and fraudsters abuse such endpoints to send messages to premium-rate numbers they profit from, which telecoms companies call **SMS pumping**. The endpoint gets three limits: per phone number (3 codes per 15 minutes, sliding log), per IP (token bucket: a burst of 5, then one every 30 seconds), and a global ceiling. Each limit says how long to wait, so the 429 carries an honest `Retry-After`. The clock and store are injected as FastAPI dependencies, so the test drives time directly:

```python
import math
from collections import deque

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

class FakeClock:
    def __init__(self, start=0.0): self.t = start
    def now(self): return self.t
    def advance(self, seconds): self.t += seconds

class SlidingLog:
    def __init__(self, limit, window, clock):
        self.limit, self.window, self.clock, self.logs = limit, window, clock, {}
    def check(self, key):
        """Returns 0 if allowed (and records the request), else seconds until it would be."""
        log, now = self.logs.setdefault(key, deque()), self.clock.now()
        while log and log[0] <= now - self.window:
            log.popleft()
        if len(log) < self.limit:
            log.append(now)
            return 0
        return log[0] + self.window - now

class TokenBucket:
    def __init__(self, capacity, rate, clock):
        self.capacity, self.rate, self.clock, self.buckets = capacity, rate, clock, {}
    def check(self, key):
        now = self.clock.now()
        tokens, last = self.buckets.get(key, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.rate)
        if tokens >= 1:
            self.buckets[key] = (tokens - 1, now)
            return 0
        self.buckets[key] = (tokens, now)
        return (1 - tokens) / self.rate

clock = FakeClock()
LIMITS = {
    "phone": SlidingLog(limit=3, window=15 * 60, clock=clock),
    "ip": TokenBucket(capacity=5, rate=1 / 30, clock=clock),
    "global": TokenBucket(capacity=1000, rate=1000 / 3600, clock=clock),
}
sent = []

class CodeRequest(BaseModel):
    phone: str = Field(pattern=r"^\+[1-9]\d{7,14}$")      # E.164 format

async def get_limits():
    return LIMITS

async def sms_limits(body: CodeRequest, request: Request, limits=Depends(get_limits)):
    # Check the narrowest limit first, so a refused request doesn't use up the broader ones
    for name, key in [("phone", body.phone), ("ip", request.client.host), ("global", "all")]:
        wait = limits[name].check(key)
        if wait:
            raise HTTPException(status_code=429, detail=f"Too many code requests ({name} limit)",
                                headers={"Retry-After": str(math.ceil(wait))})

app = FastAPI()

@app.post("/auth/sms-code", status_code=202, dependencies=[Depends(sms_limits)])
async def send_code(body: CodeRequest):
    sent.append(body.phone)                        # in real life: generate, store a hash, call the SMS provider
    return {"status": "sent"}

def client_from(ip):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(ip, 50000)), base_url="http://test")

async def ask(ip, phone):
    async with client_from(ip) as c:
        r = await c.post("/auth/sms-code", json={"phone": phone})
    return r.status_code, r.headers.get("retry-after"), r.json().get("detail", "")

# A genuine user who doesn't get the first text
for _ in range(4):
    print("user:     ", await ask("198.51.100.20", "+447700900123"))
    clock.advance(20)
clock.advance(15 * 60)
print("15 min on:", await ask("198.51.100.20", "+447700900123"))

# A script on one address cycling through premium-rate numbers
results = [await ask("203.0.113.7", f"+4490790{n:05d}") for n in range(12)]
print("attacker: ", [status for status, *_ in results], "Retry-After:", results[-1][1])
print("texts sent:", len(sent))
```

The genuine user gets three codes, then a 429 that says exactly when to try again, and is served normally later. The script gets five codes from its address, the size of the bucket, then nothing but 429s; each refusal costs the shop nothing. A real attacker would rotate addresses, which is why the per-number limit exists, and why the global ceiling and an alert on unusual SMS volume are the last line of defence. In production the limits would live in Redis, so every worker shares them, keyed exactly as here.

The token bucket for Redis needs its read-and-update to happen atomically, which a small Lua script does inside Redis. This ran against Redis 8:

```python static
LUA_TOKEN_BUCKET = """
local key      = KEYS[1]
local capacity = tonumber(ARGV[1])
local rate     = tonumber(ARGV[2])
local now      = tonumber(ARGV[3])
local state    = redis.call('HMGET', key, 'tokens', 'ts')
local tokens   = tonumber(state[1]) or capacity
local ts       = tonumber(state[2]) or now
tokens = math.min(capacity, tokens + (now - ts) * rate)
local allowed = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
end
redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', key, math.ceil(capacity / rate) + 1)
return allowed
"""
bucket = r.register_script(LUA_TOKEN_BUCKET)
allowed = await bucket(keys=[f"tb:ip:{ip}"], args=[5, 1 / 30, time.time()])      # 1 or 0

# A fixed window needs no script: INCR and EXPIRE in one transaction
async with r.pipeline(transaction=True) as pipe:
    count, _ = await pipe.incr(key).expire(key, 60).execute()
```

## Common mistakes

- **No TTL**, so a missed invalidation serves wrong data forever.
- **Cache keys that leave something out** (currency, language, user), so one customer sees another's prices or data. Never put personal responses in a shared cache.
- **Deleting the cache entry before the database commit.**
- **Treating the cache as the source of truth**, or failing when it's down instead of falling back to the database (with a limit, so the database survives).
- **Ignoring stampedes** on hot keys.
- **Trusting `X-Forwarded-For` from anyone**, or limiting by the load balancer's address.
- **In-process limiters with several workers**: each worker allows the full limit, so four workers allow four times as much.
- **429 without `Retry-After`**, which invites clients to retry immediately and make things worse.
- **Limits only per IP on login and SMS endpoints.** Limit per target account or phone number as well.

## How it's done at work

Teams cache in layers: `Cache-Control` and a CDN for public responses, Redis (or Valkey, or a managed service such as ElastiCache or Memorystore) for shared application caching, and small in-process LRU caches for hot, rarely changing data such as configuration. They watch hit rate, evictions and memory, and test that the service survives the cache being empty or down. Rate limits are often enforced twice: coarse limits at the edge (an API gateway, a CDN's firewall rules or a reverse proxy such as NGINX), and per-user or per-action limits in the application, where it knows who the user is. Libraries such as `limits` and `slowapi` (built on it) implement the algorithms above with Redis storage. Reviewers check cache keys for missing dimensions and personal data, TTLs on everything, the order of commit and invalidation, which header the client address comes from, that limits are shared across workers, and that 429s carry `Retry-After`.

## Practice

:::exercise ttl-cache A TTL cache with a loader
Write a class `TTLCache(clock)` where `clock` has a `now()` method returning seconds. It needs:

- `set(key, value, ttl)`: store `value` for `ttl` seconds;
- `get(key)`: the value, or `None` if it's missing or expired (an entry set at time 0 with a TTL of 60 is valid at 59.99 and expired at 60);
- `delete(key)`: remove it if present;
- `get_or_load(key, loader, ttl)`: return the cached value, or call `loader()` once, cache the result and return it. If the loader raises, cache nothing and let the error propagate.

Values may be falsy (`0`, `""`, `[]`): those are real values, not misses. (Assume nobody caches `None`.)

@@starter
class TTLCache:
    def __init__(self, clock):
        self.clock = clock
        self.data = {}

    def set(self, key, value, ttl):
        self.data[key] = value

    def get(self, key):
        return self.data.get(key)

    def delete(self, key):
        pass

    def get_or_load(self, key, loader, ttl):
        return self.get(key) or loader()

@@solution
class TTLCache:
    def __init__(self, clock):
        self.clock = clock
        self.data = {}

    def set(self, key, value, ttl):
        self.data[key] = (value, self.clock.now() + ttl)

    def get(self, key):
        item = self.data.get(key)
        if item is None:
            return None
        value, expires_at = item
        if self.clock.now() >= expires_at:
            del self.data[key]
            return None
        return value

    def delete(self, key):
        self.data.pop(key, None)

    def get_or_load(self, key, loader, ttl):
        value = self.get(key)
        if value is None:
            value = loader()
            self.set(key, value, ttl)
        return value

@@tests
class _Clock:
    def __init__(self):
        self.t = 1000.0
    def now(self):
        return self.t

def test_expiry_boundary():
    """Valid just before the TTL ends, gone exactly at it"""
    clock = _Clock()
    cache = TTLCache(clock)
    cache.set("rate:GBP/EUR", 1.1702, 60)
    clock.t += 59.99
    assert cache.get("rate:GBP/EUR") == 1.1702
    clock.t += 0.01
    assert cache.get("rate:GBP/EUR") is None, "the entry should expire exactly at its TTL"

def test_delete_and_missing():
    """delete removes an entry; deleting or getting a missing key is fine"""
    cache = TTLCache(_Clock())
    cache.set("a", 1, 10)
    cache.delete("a")
    cache.delete("never-set")
    assert cache.get("a") is None and cache.get("never-set") is None

def test_loader_called_once_per_ttl():
    """get_or_load calls the loader on a miss only, and again after expiry"""
    clock = _Clock()
    cache = TTLCache(clock)
    calls = []
    loader = lambda: calls.append(1) or {"timetable": "weekday"}
    for _ in range(5):
        assert cache.get_or_load("route:42", loader, 30) == {"timetable": "weekday"}
    assert len(calls) == 1, f"loader called {len(calls)} times within the TTL"
    clock.t += 30
    cache.get_or_load("route:42", loader, 30)
    assert len(calls) == 2, "after the TTL the loader should run again"

def test_falsy_values_are_cached():
    """0 and empty lists are values, not misses"""
    cache = TTLCache(_Clock())
    calls = []
    for _ in range(3):
        assert cache.get_or_load("stock:101", lambda: calls.append(1) or 0, 60) == 0
        assert cache.get_or_load("alerts", lambda: calls.append(1) or [], 60) == []
    assert len(calls) == 2, f"loader ran {len(calls)} times: falsy values should still count as cached"

def test_failed_load_is_not_cached():
    """If the loader raises, nothing is cached and the error propagates"""
    cache = TTLCache(_Clock())
    def broken():
        raise TimeoutError("database timeout")
    try:
        cache.get_or_load("x", broken, 60)
    except TimeoutError:
        pass
    else:
        raise AssertionError("the loader's TimeoutError should propagate")
    assert cache.get_or_load("x", lambda: "ok", 60) == "ok"

@@hint
Store `(value, expires_at)` with `expires_at = clock.now() + ttl`, and treat `now >= expires_at` as expired.

@@hint
In `get_or_load`, test `value is None`, not `not value`, so `0` and `[]` count as hits.
:::

:::exercise token-bucket A token bucket
Write `TokenBucket(capacity, rate, clock)`: it starts full with `capacity` tokens and gains `rate` tokens per second, never more than `capacity`. Give it:

- `allow()`: if at least one token is available, take one and return `True`; otherwise return `False` (and take nothing);
- `retry_after()`: seconds until the next token is available (0 if one is available now).

Work out the refill from the time since you last looked: don't use a timer or a loop.

@@starter
class TokenBucket:
    def __init__(self, capacity, rate, clock):
        self.capacity = capacity
        self.tokens = capacity

    def allow(self):
        if self.tokens > 0:
            self.tokens -= 1
            return True
        return False

    def retry_after(self):
        return 0

@@solution
class TokenBucket:
    def __init__(self, capacity, rate, clock):
        self.capacity, self.rate, self.clock = capacity, rate, clock
        self.tokens = float(capacity)
        self.last = clock.now()

    def _refill(self):
        now = self.clock.now()
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now

    def allow(self):
        self._refill()
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False

    def retry_after(self):
        self._refill()
        return 0 if self.tokens >= 1 else (1 - self.tokens) / self.rate

@@tests
import math

class _Clock:
    def __init__(self):
        self.t = 500.0
    def now(self):
        return self.t

def test_burst_then_refuse():
    """A full bucket of 4 allows 4 at once, then refuses"""
    bucket = TokenBucket(4, 1.0, _Clock())
    assert [bucket.allow() for _ in range(6)] == [True] * 4 + [False] * 2

def test_refill_rate():
    """At 0.5 tokens per second, one more request is allowed every 2 seconds"""
    clock = _Clock()
    bucket = TokenBucket(2, 0.5, clock)
    bucket.allow(); bucket.allow()
    clock.t += 1.9
    assert bucket.allow() is False, "only 0.95 tokens after 1.9 s"
    clock.t += 0.1
    assert bucket.allow() is True, "a whole token after 2 s"
    assert bucket.allow() is False

def test_never_above_capacity():
    """A long idle period refills to capacity, not beyond"""
    clock = _Clock()
    bucket = TokenBucket(3, 10.0, clock)
    for _ in range(3):
        bucket.allow()
    clock.t += 3600
    assert sum(bucket.allow() for _ in range(10)) == 3

def test_refused_requests_take_nothing():
    """Refusals don't use up the refill"""
    clock = _Clock()
    bucket = TokenBucket(1, 1.0, clock)
    bucket.allow()
    for _ in range(5):
        clock.t += 0.1
        assert bucket.allow() is False
    clock.t += 0.5
    assert bucket.allow() is True, "1 s after the last success there should be a token, despite the refusals"

def test_retry_after():
    """retry_after says how long until the next token"""
    clock = _Clock()
    bucket = TokenBucket(1, 0.25, clock)
    assert bucket.retry_after() == 0
    bucket.allow()
    assert math.isclose(bucket.retry_after(), 4.0)
    clock.t += 1
    assert math.isclose(bucket.retry_after(), 3.0)
    clock.t += 3
    assert bucket.retry_after() == 0 and bucket.allow()

@@hint
Keep `tokens` as a float and `last`, the time you last updated it. Before every decision: `tokens = min(capacity, tokens + (now - last) * rate)`, then `last = now`.

@@hint
If `tokens` is below 1, the wait is the missing fraction divided by the rate: `(1 - tokens) / rate`.
:::

:::exercise limit-429 A 429 dependency
A tutoring platform's API limits each API key to `LIMIT` requests per `WINDOW` seconds, using fixed windows (window number = `int(clock.now() // WINDOW)`). Write the dependency `rate_limit(request: Request)` and apply it to `GET /lessons`:

- read the key from the `X-API-Key` header; with no key, use the client's IP address (`request.client.host`), so anonymous callers are limited too;
- count the request in `COUNTS` (a dict) under the key and window;
- over the limit, raise `HTTPException(429)` with a `Retry-After` header: the whole number of seconds until the next window starts, rounded **up**.

`clock` and `COUNTS` are provided; the tests replace `clock.t` to move time.

@@starter
import math

from fastapi import Depends, FastAPI, HTTPException, Request

class Clock:
    def __init__(self):
        self.t = 0.0
    def now(self):
        return self.t

clock = Clock()
COUNTS = {}
LIMIT, WINDOW = 3, 60
app = FastAPI()

async def rate_limit(request: Request):
    pass

@app.get("/lessons")
async def lessons():
    return [{"id": 1, "subject": "GCSE maths"}]

@@solution
import math

from fastapi import Depends, FastAPI, HTTPException, Request

class Clock:
    def __init__(self):
        self.t = 0.0
    def now(self):
        return self.t

clock = Clock()
COUNTS = {}
LIMIT, WINDOW = 3, 60
app = FastAPI()

async def rate_limit(request: Request):
    who = request.headers.get("x-api-key") or f"ip:{request.client.host}"
    now = clock.now()
    window = int(now // WINDOW)
    COUNTS[(who, window)] = COUNTS.get((who, window), 0) + 1
    if COUNTS[(who, window)] > LIMIT:
        wait = math.ceil((window + 1) * WINDOW - now)
        raise HTTPException(status_code=429, detail="Too many requests", headers={"Retry-After": str(wait)})

@app.get("/lessons", dependencies=[Depends(rate_limit)])
async def lessons():
    return [{"id": 1, "subject": "GCSE maths"}]

@@tests
import httpx

async def _get(headers=None, ip="192.0.2.10"):
    transport = httpx.ASGITransport(app=app, client=(ip, 40000))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        return await c.get("/lessons", headers=headers or {})

def _reset(t):
    COUNTS.clear()
    clock.t = t

async def test_limit_per_key():
    """Three requests per key per minute, the fourth gets 429"""
    _reset(120.0)
    codes = [(await _get({"X-API-Key": "tutor-a"})).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429], codes
    assert (await _get({"X-API-Key": "tutor-b"})).status_code == 200, "another key has its own limit"

async def test_retry_after():
    """Retry-After is the seconds to the next window, rounded up"""
    _reset(130.2)
    for _ in range(3):
        await _get({"X-API-Key": "k"})
    r = await _get({"X-API-Key": "k"})
    assert r.status_code == 429
    assert r.headers.get("retry-after") == "50", f"at t=130.2 the next window starts at 180: expected '50', got {r.headers.get('retry-after')!r}"

async def test_new_window_resets():
    """The next window starts a new count"""
    _reset(59.0)
    for _ in range(3):
        await _get({"X-API-Key": "k"})
    assert (await _get({"X-API-Key": "k"})).status_code == 429
    clock.t = 60.0
    assert (await _get({"X-API-Key": "k"})).status_code == 200

async def test_anonymous_limited_by_ip():
    """Without a key, each IP address has its own limit"""
    _reset(0.0)
    codes = [(await _get(ip="198.51.100.1")).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429], codes
    assert (await _get(ip="198.51.100.2")).status_code == 200

@@hint
Key the counter on `(who, window)`, where `who` is the header value or `"ip:" + request.client.host`. Then add `dependencies=[Depends(rate_limit)]` to the route decorator.

@@hint
The next window starts at `(window + 1) * WINDOW`; `math.ceil` of the difference from `now` gives whole seconds.
:::

:::exercise etag-304 ETags and 304 Not Modified
A council's public bin-collection API returns each street's collection days. Make `GET /streets/{street_id}` cacheable:

- the body is the street's dict from `STREETS` as compact JSON: `json.dumps(street, separators=(",", ":"), sort_keys=True)`;
- send `ETag` (a quoted string, such as `'"' + sha256 hex digest[:16] + '"'`, that changes whenever the body changes) and `Cache-Control: public, max-age=300`;
- if the request's `If-None-Match` contains the current ETag, return **304** with no body but the same two headers. `If-None-Match` may hold several comma-separated ETags, may be `*`, and an ETag in it may have a `W/` prefix, which should be ignored when comparing;
- unknown streets get a 404.

@@starter
import hashlib
import json

from fastapi import FastAPI, HTTPException, Request, Response

STREETS = {
    17: {"street": "Mill Lane", "refuse": "Tuesday", "recycling": "Tuesday (fortnightly)"},
    18: {"street": "Harbour Road", "refuse": "Thursday", "recycling": "Friday (fortnightly)"},
}
app = FastAPI()

@app.get("/streets/{street_id}")
async def street(street_id: int, request: Request):
    return STREETS[street_id]

@@solution
import hashlib
import json

from fastapi import FastAPI, HTTPException, Request, Response

STREETS = {
    17: {"street": "Mill Lane", "refuse": "Tuesday", "recycling": "Tuesday (fortnightly)"},
    18: {"street": "Harbour Road", "refuse": "Thursday", "recycling": "Friday (fortnightly)"},
}
app = FastAPI()

def matches(if_none_match: str, etag: str) -> bool:
    tags = [t.strip() for t in if_none_match.split(",") if t.strip()]
    return "*" in tags or any(t.removeprefix("W/") == etag for t in tags)

@app.get("/streets/{street_id}")
async def street(street_id: int, request: Request):
    if street_id not in STREETS:
        raise HTTPException(status_code=404, detail="Unknown street")
    body = json.dumps(STREETS[street_id], separators=(",", ":"), sort_keys=True).encode()
    etag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
    headers = {"ETag": etag, "Cache-Control": "public, max-age=300"}
    if matches(request.headers.get("if-none-match", ""), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)

@@tests
import httpx

async def _get(path, headers=None):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        return await c.get(path, headers=headers or {})

async def test_headers_on_200():
    """A normal response carries an ETag and Cache-Control"""
    r = await _get("/streets/17")
    assert r.status_code == 200 and r.json()["refuse"] == "Tuesday"
    etag = r.headers.get("etag", "")
    assert etag.startswith('"') and etag.endswith('"') and len(etag) > 2, f"ETag should be a quoted string, got {etag!r}"
    assert r.headers.get("cache-control") == "public, max-age=300"
    assert (await _get("/streets/18")).headers["etag"] != etag, "different bodies need different ETags"

async def test_304_when_unchanged():
    """If-None-Match with the current ETag gets an empty 304 with the same headers"""
    etag = (await _get("/streets/17")).headers["etag"]
    r = await _get("/streets/17", {"If-None-Match": etag})
    assert r.status_code == 304, f"expected 304, got {r.status_code}"
    assert r.content == b"" and r.headers.get("etag") == etag and r.headers.get("cache-control") == "public, max-age=300"

async def test_lists_weak_and_star():
    """Several ETags, a W/ prefix, and * all count as matches"""
    etag = (await _get("/streets/18")).headers["etag"]
    for value in [f'"zzz", {etag}', f"W/{etag}", "*"]:
        assert (await _get("/streets/18", {"If-None-Match": value})).status_code == 304, f"If-None-Match: {value}"
    assert (await _get("/streets/18", {"If-None-Match": '"something-else"'})).status_code == 200

async def test_change_invalidates():
    """When the data changes, the old ETag no longer matches"""
    old = (await _get("/streets/17")).headers["etag"]
    STREETS[17]["refuse"] = "Wednesday"
    try:
        r = await _get("/streets/17", {"If-None-Match": old})
        assert r.status_code == 200 and r.json()["refuse"] == "Wednesday" and r.headers["etag"] != old
    finally:
        STREETS[17]["refuse"] = "Tuesday"

async def test_unknown_street():
    """Unknown streets are 404"""
    assert (await _get("/streets/99")).status_code == 404

@@hint
Build the body bytes first, hash them for the ETag, then compare against the `if-none-match` header split on commas, with `.strip()` and `.removeprefix("W/")` on each entry.

@@hint
Return `Response(status_code=304, headers=headers)` for a match, and `Response(content=body, media_type="application/json", headers=headers)` otherwise.
:::

:::quiz cache-quiz Check your judgement
? A product page is cached for 10 minutes. Prices change a few times a day, and checkout re-reads the price from the database. What's a sensible setup?
- [x] Cache-aside with a TTL, delete the entry after a price change commits, and keep the TTL as a safety net
- [ ] No cache: prices must always be fresh
- [ ] Cache with no TTL, and rely on invalidation alone
> The page tolerates seconds of staleness, and checkout uses the real price. Invalidation keeps it fresh; the TTL bounds the damage from any missed invalidation.

? The cache for "today's best-sellers" expires, and the database's CPU jumps to 100% for a few seconds every hour. What's happening, and what helps?
- [ ] The TTL is too long
- [x] A stampede: every request misses at once. Single-flight loading, a jittered TTL or serving stale while refreshing
- [ ] Redis is too slow
> Requests that arrive before the first reload finishes all go to the database together.

? Your API runs behind a load balancer. The rate limiter keys on `request.client.host`, and suddenly every user is limited together. Why, and what's the fix?
- [ ] The limit is too low
- [x] Every request appears to come from the load balancer; trust `X-Forwarded-For` only from your own proxy (for example Uvicorn's `--forwarded-allow-ips`)
- [ ] Use `X-Forwarded-For` from any request
> Trusting the header from anyone lets attackers pick their own address and dodge the limit.

? Four workers each run an in-memory limiter allowing 100 requests per minute per key. What does a client actually get?
- [ ] 100 per minute
- [x] Up to 400 per minute, depending on which worker each request lands on
- [ ] 25 per minute
> Each process counts separately. Shared limits need a shared store, such as Redis.

? Which response is right for a client over its limit?
- [ ] 403 Forbidden
- [ ] 503 Service Unavailable with no headers
- [x] 429 Too Many Requests with a `Retry-After` header
> 429 says "you, specifically, are sending too much", and `Retry-After` says when to come back.

? A login endpoint is limited to 10 attempts per IP per minute. What does that still allow?
- [x] A botnet trying one password per address against the same account, many thousands of times an hour
- [ ] Nothing: IP limits stop password guessing
- [ ] Users behind a shared office IP logging in
> Add limits per target account (with care not to lock real users out), and alert on unusual failure rates.
:::

## What's next

Caching and limits protect the service from outside. [Testing APIs](/learn/backend/testing-apis) makes sure it behaves, including tests that move a fake clock instead of waiting.
