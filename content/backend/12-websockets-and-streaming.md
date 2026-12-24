---
title: WebSockets and streaming
summary: Push updates to clients the moment they happen. Polling, server-sent events and WebSockets compared; FastAPI's SSE and WebSocket endpoints; testing them in memory; a connection manager with rooms; back-pressure for slow clients; authenticating on connect; scaling across processes with pub/sub; and streaming a language model's reply token by token, stopping when the user leaves.
minutes: 75
kind: lesson
---

A parcel carrier runs six depots, from Glasgow to Dartford. Three parts of its system need to know about changes as they happen:

- **Customers** watch a tracking page for their parcel: "out for delivery", "3 stops away", "delivered". Today the page asks the API every ten seconds, and almost every answer is "no change".
- **Dispatchers** watch a live map of their depot's vans, updated every few seconds, and some work from home on poor connections.
- **The support assistant**, built on a language model, takes several seconds to write a full answer. Customers stare at a spinner, and many give up before it appears.

All three need the server to **push**. This lesson compares the ways of doing that, builds each in FastAPI, and deals with what goes wrong in production: slow clients, authentication, many processes, and users who close the tab.

You'll need [Asyncio](/learn/professional-python/asyncio) (tasks, queues and cancellation) and the job queue ideas from [Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks).

## Polling, SSE and WebSockets

First, what polling costs. The carrier has 40,000 parcels out for delivery on a busy day, each with a tracking page open for, say, two hours, and each parcel changes status about six times in that window:

```python
parcels_watched = 40_000
hours_open = 2
poll_every_s = 10
status_changes = 6

polls = parcels_watched * hours_open * 3600 / poll_every_s
useful = parcels_watched * status_changes
print(f"{polls:,.0f} polls, {polls / (hours_open * 3600):,.0f} a second while the pages are open")
print(f"{useful:,} of them can see a change: {useful / polls:.1%}")
print(f"average delay before a customer sees a change: {poll_every_s / 2:.0f} s")
```

Over 99% of those requests do nothing but cost a database query and a TLS handshake's worth of work, and customers still see changes five seconds late on average. Polling faster makes both numbers worse in opposite directions. The alternatives:

| | Polling | Long polling | Server-sent events (SSE) | WebSockets |
| --- | --- | --- | --- | --- |
| Direction | Client asks | Client asks; server holds the request until there's news | Server → client | Both ways |
| Transport | Ordinary HTTP | Ordinary HTTP | One long HTTP response | HTTP upgraded to its own protocol |
| Reconnects and resumes | Every request is new | Every response is new | Built into browsers (`EventSource`, `Last-Event-ID`) | You write it |
| Works through proxies and HTTP/2 | Yes | Yes | Yes (turn off proxy buffering) | Usually; needs upgrade support |
| Good for | Rare changes, simple clients | Legacy clients | Feeds, notifications, progress, LLM output | Chat, collaboration, games, two-way control |

The rule of thumb: if the server talks and the client mostly listens, use **SSE**; if both sides talk often, use **WebSockets**; if changes are rare or clients are simple scripts, polling with `Retry-After` is fine. A tracking page and an LLM reply are SSE. A dispatcher who also sends "reassign this parcel" could be either, because the commands can go as ordinary POST requests.

## Server-sent events

SSE is a plain HTTP response with the content type `text/event-stream` that never quite finishes. Each event is a few `field: value` lines followed by a blank line:

```text
event: status
id: 3
data: {"parcel": "PX-4471", "status": "out_for_delivery"}

```

The browser's `EventSource` reads these, calls your handler for each event, and if the connection drops it reconnects by itself, sending the last `id` it saw in a `Last-Event-ID` header so the server can carry on from there.

Recent versions of FastAPI (this course uses 0.136) have SSE built in: give the route `response_class=EventSourceResponse` and `yield` the events. Each `ServerSentEvent` is turned into those lines; `data` is sent as JSON. Here a parcel's tracking stream sends the events after the one the client last saw:

```python
import asyncio

import httpx
from fastapi import FastAPI, Header
from fastapi.sse import EventSourceResponse, ServerSentEvent

TIMELINE = {
    "PX-4471": [
        {"status": "at_depot", "depot": "Coventry"},
        {"status": "out_for_delivery", "van": "CV-12"},
        {"status": "stops_away", "stops": 3},
        {"status": "delivered", "signed_by": "R. Okafor"},
    ]
}

app = FastAPI()

@app.get("/parcels/{parcel_id}/events", response_class=EventSourceResponse)
async def parcel_events(parcel_id: str, last_event_id: int | None = Header(default=None)):
    start = 0 if last_event_id is None else last_event_id + 1
    for i, update in enumerate(TIMELINE[parcel_id][start:], start=start):
        await asyncio.sleep(0.01)                      # in real life: wait for the next change
        yield ServerSentEvent(data=update, event="status", id=str(i), retry=5000)

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    r = await client.get("/parcels/PX-4471/events")
    print(r.headers["content-type"], "| cache-control:", r.headers["cache-control"], "| x-accel-buffering:", r.headers["x-accel-buffering"])
    print(r.text[:200])
    resumed = await client.get("/parcels/PX-4471/events", headers={"Last-Event-ID": "2"})
    print("after reconnecting with Last-Event-ID: 2 ->", resumed.text.strip())
```

`retry: 5000` tells the browser to wait five seconds before reconnecting. FastAPI also adds `Cache-Control: no-cache` and `X-Accel-Buffering: no` (which stops nginx holding the stream back until it ends), and sends a `: ping` comment line if the generator is quiet for 15 seconds, so proxies don't close the connection as idle. (`httpx.ASGITransport` collects the whole response before returning it, which is why these streams end; a real one stays open.)

In the browser, the client side is a few lines:

```javascript
const source = new EventSource("/parcels/PX-4471/events");
source.addEventListener("status", (e) => showStatus(JSON.parse(e.data)));
source.onerror = () => console.log("lost the connection; the browser will reconnect");
```

`EventSource` only does `GET` and can't set headers such as `Authorization`, so it relies on cookies for authentication. When you need `POST` (an LLM prompt, say) or headers, read the stream with `fetch` instead and parse the lines yourself; the first exercise writes that parser.

## WebSockets

A WebSocket starts as an HTTP request with `Upgrade: websocket`. If the server agrees (status 101), the TCP connection stops speaking HTTP and carries **messages** in both directions, text or binary, until either side sends a **close** with a code: 1000 for a normal close, 1001 when a server is going away (a deploy), 1008 for a policy violation (failed authentication), 1011 for an unexpected server error, and 1013 for "try again later" (overload).

In FastAPI a WebSocket endpoint is an `async def` that accepts the connection, then loops receiving and sending, and catches `WebSocketDisconnect` when the client goes:

```python static
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

app = FastAPI()

@app.websocket("/ws/echo")
async def echo(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            text = await websocket.receive_text()
            await websocket.send_json({"you_said": text})
    except WebSocketDisconnect as e:
        print("client left with code", e.code)

# Tested on a real machine with FastAPI's TestClient, which runs the app in a background thread:
from fastapi.testclient import TestClient

def test_echo():
    with TestClient(app).websocket_connect("/ws/echo") as ws:
        ws.send_text("hello")
        assert ws.receive_json() == {"you_said": "hello"}
```

`TestClient` needs a thread, and the browser has none, so the lessons use a small in-memory client instead. It does what a server does: sends the app the ASGI messages a real connection would produce (`websocket.connect`, `websocket.receive`, `websocket.disconnect`) and collects what the app sends back. You don't need to know ASGI to use it; read it once, then treat it as a tool:

```python
import asyncio
import json

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

class Rejected(Exception):
    """The server closed the connection (with this code) instead of accepting it."""

class WSClient:
    """An in-memory WebSocket client for an ASGI app: TestClient's job, without the thread."""
    def __init__(self, app, path, query="", headers=None):
        self.app, self.path, self.query, self.headers = app, path, query, headers or {}
        self.to_app, self.from_app = asyncio.Queue(), asyncio.Queue()

    async def __aenter__(self):
        scope = {"type": "websocket", "asgi": {"version": "3.0"}, "scheme": "ws", "http_version": "1.1",
                 "path": self.path, "raw_path": self.path.encode(), "query_string": self.query.encode(),
                 "headers": [(k.lower().encode(), v.encode()) for k, v in self.headers.items()],
                 "client": ("203.0.113.9", 50000), "server": ("test", 80), "subprotocols": []}
        self.task = asyncio.create_task(self.app(scope, self.to_app.get, self.from_app.put))
        await self.to_app.put({"type": "websocket.connect"})
        first = await self.from_app.get()
        if first["type"] == "websocket.close":
            await self.task
            raise Rejected(first["code"])
        return self

    async def send_text(self, text):
        await self.to_app.put({"type": "websocket.receive", "text": text})

    async def receive_json(self):
        message = await asyncio.wait_for(self.from_app.get(), timeout=1)
        if message["type"] == "websocket.close":
            raise Rejected(message["code"])
        return json.loads(message["text"])

    async def __aexit__(self, *exc):
        if not self.task.done():
            await self.to_app.put({"type": "websocket.disconnect", "code": 1000})
        await self.task

app = FastAPI()

@app.websocket("/ws/echo")
async def echo(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            text = await websocket.receive_text()
            await websocket.send_json({"you_said": text})
    except WebSocketDisconnect as e:
        print("server: client left with code", e.code)

async with WSClient(app, "/ws/echo") as ws:
    await ws.send_text("hello")
    print(await ws.receive_json())
    await ws.send_text("van CV-12 is at the depot")
    print(await ws.receive_json())
```

Every later WebSocket cell repeats this client, since each cell runs on its own.

## A connection manager

A real endpoint doesn't echo; it delivers updates that happen elsewhere: a van reports its position, and every dispatcher watching that depot needs it. So the server keeps a registry of open connections grouped into **rooms** (here, one per depot), and code anywhere in the process can broadcast to a room. Sending to a client that has vanished raises an error, and the manager must drop that connection rather than let one dead socket stop the broadcast:

```python
import asyncio

class FakeSocket:
    """Stands in for a WebSocket: records what it's sent, or fails like a dropped connection."""
    def __init__(self, name, broken=False):
        self.name, self.broken, self.received = name, broken, []
    async def send_json(self, message):
        if self.broken:
            raise ConnectionResetError(f"{self.name} has gone")
        self.received.append(message)

class ConnectionManager:
    def __init__(self):
        self.rooms: dict[str, set] = {}

    def join(self, websocket, room):
        self.rooms.setdefault(room, set()).add(websocket)

    def leave(self, websocket):
        for members in self.rooms.values():
            members.discard(websocket)

    async def broadcast(self, room, message):
        members = list(self.rooms.get(room, ()))             # a copy: leave() changes the set
        results = await asyncio.gather(*(ws.send_json(message) for ws in members), return_exceptions=True)
        for ws, result in zip(members, results):
            if isinstance(result, Exception):
                self.leave(ws)
        return sum(not isinstance(r, Exception) for r in results)

manager = ConnectionManager()
amy, ben, gone, cara = FakeSocket("amy"), FakeSocket("ben"), FakeSocket("old tab", broken=True), FakeSocket("cara")
for ws in (amy, ben, gone):
    manager.join(ws, "Leeds")
manager.join(cara, "Bristol")

print("delivered:", await manager.broadcast("Leeds", {"van": "LS-04", "lat": 53.795, "lon": -1.548}))
print("delivered:", await manager.broadcast("Leeds", {"van": "LS-04", "lat": 53.797, "lon": -1.551}))
print({room: sorted(ws.name for ws in members) for room, members in manager.rooms.items()})
print("amy got", len(amy.received), "| cara got", len(cara.received))
```

`asyncio.gather` sends to every member at once, so one slow client doesn't make the others wait for it, and `return_exceptions=True` collects failures instead of abandoning the rest of the broadcast. The broken connection was removed after its first failure. In the endpoint, `join` happens after `accept`, and `leave` in a `finally` block, so every way of leaving (a clean close, a dropped network, a server error) cleans up.

## Back-pressure: when a client can't keep up

`gather` waits for the slowest send to finish. A dispatcher on a train with a weak signal reads slowly; the server's send buffer for that connection fills, and `send_json` waits. If broadcasts wait for it, everyone gets updates at the slow client's pace. If instead each connection gets its own **queue** and its own sender task, the broadcast just drops the message in each queue and moves on, and only the slow client falls behind. But its queue grows without limit: memory climbs, and the updates it does receive are minutes old.

That's **back-pressure**: what to do when the producer is faster than the consumer. The options are to **slow the producer** (fine for a file upload, impossible for live vans), to **buffer** (a bounded queue), to **drop** (old messages first, since newer ones matter more), to **coalesce** (keep only the latest message per van), or to **disconnect** the client (close with 1013) and let it reconnect and resync. Here are three of them, with ten vans reporting every second and a dispatcher who can read one message per second:

```python
from collections import OrderedDict, deque

def simulate(policy, seconds=60, vans=10, reads_per_second=1, limit=20):
    queue = OrderedDict() if policy == "coalesce" else deque()
    peak, dropped, latest_sent, ages = 0, 0, {}, []
    for t in range(seconds):
        for van in range(vans):                                  # every van reports once a second
            message = (van, t)
            if policy == "coalesce":
                queue[van] = message                             # replace the van's pending position, in its place
            else:
                queue.append(message)
                if policy == "drop oldest" and len(queue) > limit:
                    queue.popleft()
                    dropped += 1
        peak = max(peak, len(queue))
        for _ in range(reads_per_second):                        # the client reads what it can
            if queue:
                van, sent_at = queue.popitem(last=False)[1] if policy == "coalesce" else queue.popleft()
                ages.append(t - sent_at)
                latest_sent[van] = sent_at
    lag = max(seconds - 1 - s for s in latest_sent.values())
    print(f"{policy:12} peak queue {peak:4}   dropped {dropped:4}   oldest position delivered {max(ages):3} s old   "
          f"stalest van on screen at the end: {lag:3} s behind")

for policy in ["unbounded", "drop oldest", "coalesce"]:
    simulate(policy)
```

The unbounded queue never drops anything, which sounds good until you see that its newest delivered position is getting on for a minute old, and the queue would keep growing for as long as the dispatcher stays connected. Dropping the oldest messages caps memory, and each message delivered is fresh, but the client only ever reads the front of the queue, so most positions are dropped before their turn and some vans never move on screen at all. Coalescing fits the data: a van's old position is worthless once a newer one exists, so each van has at most one pending message, memory is bounded by the number of vans, the client works through every van in turn, and no van on screen is more than ten seconds stale. Replace a waiting message *in its place* in the queue: if a replaced van moved to the back instead, the same van would keep reaching the front and the client would see it over and over while the others never arrived. Status events (*delivered*, *failed*) aren't like positions, though: dropping one loses information. Send those through a separate, small, reliable channel, or disconnect the client and let it resync from the database when it comes back.

## Authentication on connect

A WebSocket handshake is an HTTP request, so your normal authentication *could* apply, with two catches:

- **Browsers can't set headers on a WebSocket.** `new WebSocket(url)` has no way to add `Authorization: Bearer ...`. That leaves cookies (sent automatically), a token in the URL, or a token in the first message.
- **Cookies are sent from any site.** A malicious page can open a WebSocket to your API, and the browser attaches the user's cookies. This is **cross-site WebSocket hijacking**, and CORS doesn't stop it, because WebSockets aren't covered by CORS. If you authenticate with cookies, check the `Origin` header against an allow-list before accepting.

A common, robust pattern is a **ticket**: the page asks an ordinary authenticated endpoint for a short-lived, single-use ticket, then connects with `?ticket=...`. A ticket in a URL can end up in access logs, which is why it expires in seconds and works once. Authorisation matters as much as authentication: a Bristol dispatcher's ticket mustn't let them watch Leeds. Refuse by closing with 1008 **before** `accept()`, which the client sees as a failed handshake (HTTP 403).

```python
import asyncio
import json
import secrets
import time

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

class Rejected(Exception):
    pass

class WSClient:
    def __init__(self, app, path, query="", headers=None):
        self.app, self.path, self.query, self.headers = app, path, query, headers or {}
        self.to_app, self.from_app = asyncio.Queue(), asyncio.Queue()
    async def __aenter__(self):
        scope = {"type": "websocket", "asgi": {"version": "3.0"}, "scheme": "ws", "http_version": "1.1", "path": self.path,
                 "raw_path": self.path.encode(), "query_string": self.query.encode(), "client": ("203.0.113.9", 50000),
                 "headers": [(k.lower().encode(), v.encode()) for k, v in self.headers.items()], "server": ("test", 80), "subprotocols": []}
        self.task = asyncio.create_task(self.app(scope, self.to_app.get, self.from_app.put))
        await self.to_app.put({"type": "websocket.connect"})
        first = await self.from_app.get()
        if first["type"] == "websocket.close":
            await self.task
            raise Rejected(first["code"])
        return self
    async def receive_json(self):
        message = await asyncio.wait_for(self.from_app.get(), timeout=1)
        if message["type"] == "websocket.close":
            raise Rejected(message["code"])
        return json.loads(message["text"])
    async def __aexit__(self, *exc):
        if not self.task.done():
            await self.to_app.put({"type": "websocket.disconnect", "code": 1000})
        await self.task

ALLOWED_ORIGINS = {"https://dispatch.example.com"}
DISPATCHERS = {"amy": {"Leeds"}, "cara": {"Bristol", "Glasgow"}}
TICKETS: dict[str, tuple[str, float]] = {}            # in production: Redis, with a TTL

def issue_ticket(user):
    """Called by an ordinary, authenticated POST /ws-tickets endpoint."""
    ticket = secrets.token_urlsafe(16)
    TICKETS[ticket] = (user, time.monotonic() + 30)
    return ticket

def redeem(ticket):
    user, expires = TICKETS.pop(ticket, (None, 0.0))   # pop: a ticket works once
    return user if time.monotonic() < expires else None

app = FastAPI()

@app.websocket("/ws/depots/{depot}")
async def depot_feed(websocket: WebSocket, depot: str, ticket: str = ""):
    if websocket.headers.get("origin") not in ALLOWED_ORIGINS:
        await websocket.close(code=1008, reason="origin not allowed")
        return
    user = redeem(ticket)
    if user is None or depot not in DISPATCHERS.get(user, set()):
        await websocket.close(code=1008, reason="not allowed")
        return
    await websocket.accept()
    await websocket.send_json({"type": "welcome", "user": user, "depot": depot})
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass

GOOD_ORIGIN = {"Origin": "https://dispatch.example.com"}

async def attempt(label, path, query="", headers=GOOD_ORIGIN):
    try:
        async with WSClient(app, path, query, headers) as ws:
            print(f"{label:38} accepted: {await ws.receive_json()}")
    except Rejected as e:
        print(f"{label:38} refused with close code {e}")

ticket = issue_ticket("amy")
await attempt("amy, Leeds, fresh ticket", "/ws/depots/Leeds", f"ticket={ticket}")
await attempt("the same ticket again", "/ws/depots/Leeds", f"ticket={ticket}")
await attempt("cara asks for Leeds", "/ws/depots/Leeds", f"ticket={issue_ticket('cara')}")
await attempt("a page on another site, amy's cookie", "/ws/depots/Leeds", f"ticket={issue_ticket('amy')}",
              {"Origin": "https://evil.example"})
await attempt("no ticket", "/ws/depots/Glasgow")
```

Two more things belong in a real system. A connection can outlive the permission that opened it (a dispatcher is moved to another depot, a session is revoked), so long-lived connections either re-check periodically or are closed when permissions change. And every message the client *sends* is untrusted input: validate it with Pydantic exactly as you would a request body, and rate-limit it ([Caching and rate limiting](/learn/backend/caching-and-rate-limiting)).

## Scaling: many processes, one conversation

The manager above lives in one process's memory. Run four Uvicorn workers, or three containers, and a van's update arrives at one process while the dispatchers watching it are connected to others. The standard fix is **publish/subscribe**: every process subscribes to a shared channel, publishes each update there, and delivers what it hears to *its own* connections. Redis `PUBLISH`/`SUBSCRIBE` is the usual broker; PostgreSQL's `LISTEN`/`NOTIFY` works for modest volumes; NATS or Kafka for very large ones.

```python static
import redis.asyncio as redis

r = redis.Redis()

async def publish_position(depot: str, update: dict):
    await r.publish(f"depot:{depot}", json.dumps(update))         # from whichever process received it

async def relay_to_local_clients(manager):
    """One task per process, started in the lifespan handler."""
    pubsub = r.pubsub()
    await pubsub.psubscribe("depot:*")
    async for message in pubsub.listen():
        if message["type"] == "pmessage":
            depot = message["channel"].decode().split(":", 1)[1]
            await manager.broadcast(depot, json.loads(message["data"]))
```

Redis pub/sub is fire-and-forget: a process that's restarting misses whatever was published meanwhile. That's fine for positions (the next one is seconds away) and not for status changes, which should be stored first, published second, and re-read by clients when they reconnect (by `Last-Event-ID`, or by a "since" cursor). When every message matters, use Redis Streams or a log such as Kafka, where a consumer can ask for everything after a position.

Other things that bite at scale:

- **Deploys disconnect everyone.** Closing with 1001 is polite; clients must reconnect with backoff and jitter (the herd from [Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks) again, now with 10,000 browsers), then resync.
- **Load balancers close idle connections**, often after 60 seconds. WebSockets have ping/pong frames (Uvicorn sends pings every 20 seconds by default) and SSE has comment lines; make sure they're more frequent than the shortest idle timeout on the path.
- **Each connection costs memory and a file descriptor.** An async server holds tens of thousands per process comfortably if each holds little state; don't keep a database connection per WebSocket.
- **Sticky sessions** aren't needed for WebSockets (a connection stays on its process), but they are for fallbacks that spread one logical session over several HTTP requests, such as long polling.

## Streaming a language model's reply

A language model generates text a token (a word or part of one) at a time, and a long answer can take many seconds. Streaming the tokens as they're produced doesn't make the answer faster, but the user sees the first words almost at once, and that **time to first token** is what makes an assistant feel responsive. Model APIs stream over SSE themselves, so your endpoint is usually a relay: read the provider's stream, pass the tokens on, and record usage at the end. Phase 9 builds real LLM applications; here the model is a fake that produces tokens on a timer, so the plumbing is the same and the cell runs anywhere:

```python
import asyncio
import json
import time

import httpx
from fastapi import FastAPI
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field

class FakeModel:
    """Stands in for a hosted model's streaming API."""
    def __init__(self):
        self.tokens_generated = 0
    async def stream(self, prompt):
        reply = ("Your parcel PX-4471 is out for delivery with van CV-12 and is three stops away. "
                 "You can follow the van on the tracking page, or choose a safe place if you'll be out.").split(" ")
        for word in reply:
            await asyncio.sleep(0.004)                 # a real model takes tens of milliseconds per token
            self.tokens_generated += 1
            yield word + " "

model = FakeModel()
app = FastAPI()

class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

@app.post("/chat", response_class=EventSourceResponse)
async def chat(body: ChatIn):
    count = 0
    try:
        async for token in model.stream(body.message):
            count += 1
            yield ServerSentEvent(data={"token": token}, event="token")
        yield ServerSentEvent(data={"tokens": count}, event="done")
    except Exception:
        yield ServerSentEvent(data={"message": "The assistant failed; please try again."}, event="error")
    finally:
        print(f"  server: stream closed after {count} tokens")

def parse_events(text):
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":"))
        events.append((fields.get("event", "message"), json.loads(fields["data"])))
    return events

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    r = await client.post("/chat", json={"message": "Where is my parcel?"})
events = parse_events(r.text)
print("".join(e[1]["token"] for e in events if e[0] == "token"))
print("last event:", events[-1])

# Time to first token versus the whole reply, reading straight from the model
start = time.perf_counter()
first = None
async for token in model.stream("Where is my parcel?"):
    first = first or time.perf_counter() - start
total = time.perf_counter() - start
print(f"first token after {first / total:.0%} of the total time")
```

Three things separate a production stream from this one:

- **Errors mid-stream.** Once the first token is sent, the status code (200) is gone; you can't switch to a 500. Send an `error` event the client knows how to show, and log the real exception.
- **Stop when the user leaves.** If the customer closes the tab, every further token is paid for and thrown away. When the client disconnects, the server cancels the generator, and an `async for` over the provider's stream stops reading it (close the provider's stream in `finally` if its client needs that). The next cell plays a client that hangs up after five events, by speaking ASGI directly as the WebSocket client did; watch the server's count.
- **Limits.** Cap the prompt size (the `max_length` above), the reply length, and the number of streams per user, since each one holds a connection and costs money.

```python
import asyncio

from fastapi import FastAPI
from fastapi.sse import EventSourceResponse, ServerSentEvent

generated = []

async def fake_model_tokens():
    for i in range(200):
        await asyncio.sleep(0.002)
        generated.append(i)
        yield f"token{i} "

app = FastAPI()

@app.post("/chat", response_class=EventSourceResponse)
async def chat():
    try:
        async for token in fake_model_tokens():
            yield ServerSentEvent(data={"token": token}, event="token")
    finally:
        print(f"server: generator closed after {len(generated)} of 200 tokens")

async def post_and_hang_up(app, path, after_events):
    """A client that reads a few events of a streamed response, then closes the tab."""
    inbox = asyncio.Queue()
    await inbox.put({"type": "http.request", "body": b"{}", "more_body": False})
    received = []
    async def send(message):
        if message["type"] == "http.response.body" and message.get("body"):
            received.append(message["body"])
            if len(received) == after_events:
                await inbox.put({"type": "http.disconnect"})
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
             "headers": [(b"content-type", b"application/json")], "client": ("203.0.113.9", 50000), "server": ("test", 80)}
    await app(scope, inbox.get, send)
    return received

received = await post_and_hang_up(app, "/chat", after_events=5)
print("client read", len(received), "events before leaving")
```

The model stopped within a token or two of the client leaving, instead of writing all 200. With a hosted model billed per output token, that's the difference between paying for the answer someone read and paying for every abandoned one.

## Worked case: the dispatch dashboard

Now the dispatchers' live map, across two API processes. Vans report positions to whichever process the load balancer picks. Each process publishes the update to a broker (an in-memory stand-in for Redis pub/sub), and every process delivers it to its own dispatchers in that depot's room. Each connection has a coalescing outbox and its own sender, so a slow dispatcher only slows themselves. Ben works from a train, and his connection carries only two messages a second, while his depot's ten vans send ten positions a second between them.

```python
import asyncio
import random
from collections import OrderedDict

import pandas as pd

class Broker:
    """Stands in for Redis pub/sub: every subscriber hears every message on its channels."""
    def __init__(self):
        self.subscribers = {}
    def subscribe(self, channel, callback):
        self.subscribers.setdefault(channel, []).append(callback)
    async def publish(self, channel, message):
        for callback in self.subscribers.get(channel, []):
            await callback(message)

class Connection:
    """One dispatcher's WebSocket: a coalescing outbox (latest position per van) and a sender that drains it."""
    def __init__(self, user, reads_per_tick):
        self.user, self.reads_per_tick = user, reads_per_tick
        self.pending, self.screen, self.messages_sent = OrderedDict(), {}, 0
    def offer(self, update):
        self.pending[update["van"]] = update            # replaces a waiting update for this van, keeping its place
    def drain(self):                                    # the network lets this many messages through per tick
        for _ in range(self.reads_per_tick):
            if not self.pending:
                return
            _, update = self.pending.popitem(last=False)
            self.screen[update["van"]] = update["t"]
            self.messages_sent += 1

class ApiProcess:
    def __init__(self, name, broker, depots):
        self.name, self.broker, self.rooms = name, broker, {}
        for depot in depots:
            broker.subscribe(f"depot:{depot}", lambda update, depot=depot: self.deliver(depot, update))
    def connect(self, user, depot, allowed, reads_per_tick=50):
        if depot not in allowed.get(user, set()):
            print(f"{self.name}: refused {user} for {depot} (close code 1008)")
            return None
        conn = Connection(user, reads_per_tick)
        self.rooms.setdefault(depot, []).append(conn)
        return conn
    async def deliver(self, depot, update):
        for conn in self.rooms.get(depot, []):
            conn.offer(update)
    async def receive_position(self, update):       # a van's HTTP POST landed on this process
        await self.broker.publish(f"depot:{update['depot']}", update)

deliveries = pd.read_csv("data/deliveries.csv")
depots = ["Leeds", "Bristol"]
print(deliveries[deliveries["depot"].isin(depots)].groupby("depot").size().rename("parcels in the data"))

allowed = {"amy": {"Leeds"}, "ben": {"Leeds"}, "cara": {"Bristol"}, "dan": {"Bristol"}}
broker = Broker()
p1, p2 = ApiProcess("api-1", broker, depots), ApiProcess("api-2", broker, depots)
amy = p1.connect("amy", "Leeds", allowed)
cara = p1.connect("cara", "Bristol", allowed)
ben = p2.connect("ben", "Leeds", allowed, reads_per_tick=2)          # on a train
dan = p2.connect("dan", "Leeds", allowed)                            # a Bristol dispatcher trying Leeds

vans = {"Leeds": [f"LS-{i:02}" for i in range(1, 11)], "Bristol": [f"BS-{i:02}" for i in range(1, 7)]}
rng = random.Random(4)
for t in range(120):                                                 # two minutes, one tick a second
    for depot, depot_vans in vans.items():
        for van in depot_vans:
            process = rng.choice([p1, p2])                           # the load balancer picks
            await process.receive_position({"depot": depot, "van": van, "t": t})
    for conn in (amy, ben, cara):
        conn.drain()

for conn in (amy, ben, cara):
    staleness = 119 - min(conn.screen.values())
    print(f"{conn.user:5} sees {len(conn.screen):2} vans, messages sent {conn.messages_sent:4}, "
          f"pending {len(conn.pending):2}, stalest van {staleness} s behind")
```

Every dispatcher sees every van of their own depot, whichever process the van's update landed on and whichever process the dispatcher is connected to. Ben received far fewer messages than Amy, but because his outbox coalesces, nothing piled up and no van on his screen is more than a few seconds old. Dan was refused at the handshake. Cara saw only Bristol. In production the `Broker` is Redis, `offer` and `drain` are a per-connection `asyncio` task that awaits `send_json`, and positions and status changes travel separately, because a missed "delivered" matters and a missed position doesn't.

## Common mistakes

- **Broadcasting with a plain `for` loop and `await`**, so one slow or dead client delays everyone, and the first exception stops the broadcast.
- **Unbounded per-client queues**, which turn one slow client into a memory leak.
- **No cleanup on disconnect**: connections that leave without a clean close stay in the room, and every broadcast tries them again.
- **Trusting cookies without checking `Origin`**, which allows cross-site WebSocket hijacking.
- **Long-lived tokens in the URL**, which end up in access logs. Use short, single-use tickets.
- **An in-memory connection registry with several workers**, so clients connected to other workers never hear updates.
- **Assuming the connection lasts.** Deploys, phones changing networks and load-balancer idle timeouts all close connections; clients need reconnection with backoff and a way to catch up.
- **Streaming LLM output without stopping on disconnect**, paying for tokens nobody reads.
- **Buffering proxies** that hold an SSE stream until it ends. Send `X-Accel-Buffering: no` (FastAPI's `EventSourceResponse` does) and check every proxy and CDN on the path.

## How it's done at work

For feeds, notifications and model output, teams default to SSE because it's plain HTTP: it passes through proxies and HTTP/2, reconnects by itself, and is easy to test. WebSockets are kept for genuinely two-way traffic such as chat, collaborative editing and trading screens. Many teams don't run the connection layer at all: managed services (Ably, Pusher, AWS API Gateway WebSocket APIs, and Supabase or Firebase realtime features, for example) hold the connections, and the backend publishes to them over HTTP. Where it is self-hosted, the pattern is the one in the worked case: per-connection queues with a policy for slow clients, Redis pub/sub or streams between processes, a ticket or cookie-plus-Origin check on connect, and metrics for open connections, messages per second, dropped or coalesced messages and send latency. Reviewers look for cleanup in `finally`, bounded buffers, authorisation per room, validation of incoming messages, behaviour on reconnect, and, for LLM streams, cancellation and a cap on cost.

## Practice

:::exercise sse-parser Parse a server-sent event stream
When you read an SSE stream with `fetch` (because `EventSource` can't send a POST or headers), you parse it yourself. Write `parse_sse(text)` that returns a list of events, each a dict `{"event": ..., "data": ..., "id": ...}`:

- Events are separated by a blank line. Lines end in `"\n"`.
- A line `field: value` sets a field; the single space after the colon is optional and is removed if present (`data:x` and `data: x` both give `"x"`).
- Several `data` lines in one event are joined with `"\n"`.
- Lines starting with `:` are comments: ignore them.
- `event` defaults to `"message"`, and `id` to `None`.
- A block with no `data` lines isn't an event (skip it), and a final block that isn't followed by a blank line is incomplete: skip it too.

@@starter
def parse_sse(text):
    events = []
    for block in text.split("\n\n"):
        for line in block.split("\n"):
            if line.startswith("data: "):
                events.append({"event": "message", "data": line[6:], "id": None})
    return events

@@solution
def parse_sse(text):
    events = []
    blocks = text.split("\n\n")
    for block in blocks[:-1]:                    # the last piece has no blank line after it: incomplete
        event, data, event_id = "message", [], None
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            name, _, value = line.partition(":")
            if value.startswith(" "):
                value = value[1:]
            if name == "data":
                data.append(value)
            elif name == "event":
                event = value
            elif name == "id":
                event_id = value
        if data:
            events.append({"event": event, "data": "\n".join(data), "id": event_id})
    return events

@@tests
def test_simple():
    """Two events, with defaults"""
    assert parse_sse("data: hello\n\ndata: world\n\n") == [
        {"event": "message", "data": "hello", "id": None},
        {"event": "message", "data": "world", "id": None},
    ]

def test_fields():
    """event and id are read, and the space after the colon is optional"""
    text = 'event: token\nid: 7\ndata:{"token": "Hi"}\n\n'
    assert parse_sse(text) == [{"event": "token", "data": '{"token": "Hi"}', "id": "7"}]

def test_multiline_data():
    """Several data lines are joined with newlines"""
    assert parse_sse("data: line one\ndata: line two\n\n")[0]["data"] == "line one\nline two"

def test_comments_and_keepalives():
    """Comment lines are ignored, and a block of only comments isn't an event"""
    text = ": ping\n\ndata: real\n: a comment inside\n\n"
    assert parse_sse(text) == [{"event": "message", "data": "real", "id": None}]

def test_incomplete_tail():
    """A last event with no blank line after it hasn't fully arrived"""
    assert [e["data"] for e in parse_sse("data: a\n\ndata: b")] == ["a"]
    assert parse_sse("") == []

def test_values_with_colons():
    """Only the first colon separates the field name"""
    assert parse_sse("data: time: 10:42\n\n")[0]["data"] == "time: 10:42"

def test_only_one_space_removed():
    """Leading spaces after the first are part of the value"""
    assert parse_sse("data:   indented\n\n")[0]["data"] == "  indented"

@@hint
Split on `"\n\n"`. The last piece never ends with a blank line, so it's either empty or incomplete: drop it.

@@hint
`name, _, value = line.partition(":")` splits on the first colon only. Then remove one leading space if there is one.
:::

:::exercise ws-rooms A connection manager with rooms
Write a class `Rooms` for a live auction site, where each lot has a room of bidders watching it. Sockets have an `async def send_json(message)` that raises an exception if the connection has gone.

- `join(socket, room)`: add the socket to the room. A socket can be in several rooms.
- `leave(socket)`: remove it from **every** room. Remove rooms that become empty.
- `async broadcast(room, message)`: send to every socket in the room, **concurrently**, and return how many sends succeeded. Any socket whose send fails must be removed from every room, and must not stop the others receiving the message. Broadcasting to an unknown room returns 0.
- `count(room)`: how many sockets are in the room.

@@starter
class Rooms:
    def __init__(self):
        self.rooms = {}

    def join(self, socket, room):
        self.rooms.setdefault(room, []).append(socket)

    def leave(self, socket):
        pass

    async def broadcast(self, room, message):
        for socket in self.rooms[room]:
            await socket.send_json(message)
        return len(self.rooms[room])

    def count(self, room):
        return len(self.rooms.get(room, []))

@@solution
import asyncio

class Rooms:
    def __init__(self):
        self.rooms = {}

    def join(self, socket, room):
        self.rooms.setdefault(room, set()).add(socket)

    def leave(self, socket):
        for room in list(self.rooms):
            self.rooms[room].discard(socket)
            if not self.rooms[room]:
                del self.rooms[room]

    async def broadcast(self, room, message):
        members = list(self.rooms.get(room, ()))
        results = await asyncio.gather(*(s.send_json(message) for s in members), return_exceptions=True)
        for socket, result in zip(members, results):
            if isinstance(result, BaseException):
                self.leave(socket)
        return sum(not isinstance(r, BaseException) for r in results)

    def count(self, room):
        return len(self.rooms.get(room, ()))

@@tests
import asyncio
import time

class Sock:
    def __init__(self, name, fail=False, delay=0.0):
        self.name, self.fail, self.delay, self.got = name, fail, delay, []
    async def send_json(self, message):
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionResetError(self.name)
        self.got.append(message)

async def test_join_and_broadcast():
    """Everyone in the room receives the message; other rooms don't"""
    r = Rooms()
    a, b, c = Sock("a"), Sock("b"), Sock("c")
    r.join(a, "lot-17"); r.join(b, "lot-17"); r.join(c, "lot-18")
    assert await r.broadcast("lot-17", {"bid": 420}) == 2
    assert a.got == [{"bid": 420}] and b.got == [{"bid": 420}] and c.got == []
    assert await r.broadcast("lot-99", {"bid": 1}) == 0

async def test_dead_socket_removed_everywhere():
    """A failing socket doesn't stop the others, and is removed from all its rooms"""
    r = Rooms()
    good, dead = Sock("good"), Sock("dead", fail=True)
    for room in ("lot-1", "lot-2"):
        r.join(dead, room)
    r.join(good, "lot-1")
    assert await r.broadcast("lot-1", {"bid": 5}) == 1
    assert good.got == [{"bid": 5}]
    assert r.count("lot-1") == 1 and r.count("lot-2") == 0

async def test_leave_and_empty_rooms():
    """leave removes from every room, and empty rooms disappear"""
    r = Rooms()
    s = Sock("s")
    r.join(s, "lot-1"); r.join(s, "lot-2")
    r.leave(s)
    assert r.count("lot-1") == 0 and r.count("lot-2") == 0
    assert r.rooms == {}, f"empty rooms should be removed, got {r.rooms}"

async def test_concurrent():
    """Ten clients that each take 50 ms are sent to at once, not one after another"""
    r = Rooms()
    for i in range(10):
        r.join(Sock(f"s{i}", delay=0.05), "lot-3")
    start = time.perf_counter()
    assert await r.broadcast("lot-3", {"bid": 9}) == 10
    assert time.perf_counter() - start < 0.3, "broadcast sends one at a time; use asyncio.gather"

async def test_joining_twice():
    """Joining the same room twice doesn't send twice"""
    r = Rooms()
    s = Sock("s")
    r.join(s, "lot-1"); r.join(s, "lot-1")
    await r.broadcast("lot-1", {"bid": 1})
    assert s.got == [{"bid": 1}] and r.count("lot-1") == 1

@@hint
Keep each room as a `set`, so joining twice is harmless. `asyncio.gather(..., return_exceptions=True)` gives you a result or an exception for every socket, in order.

@@hint
Copy the room's members to a list before broadcasting, because `leave` changes the sets. Delete a room when its set becomes empty.
:::

:::exercise latest-outbox A coalescing outbox
A trading screen receives prices for many instruments; a slow client only needs the latest price of each. Write `LatestOutbox(limit)`:

- `put(key, message)`: queue `message` for `key`. If `key` already has a message waiting, **replace** it, keeping its place in the queue (so an instrument that updates constantly can't hog the front, and can't be pushed to the back for ever either). Otherwise add it at the back; if more than `limit` keys are then waiting, discard the **oldest** waiting message and add 1 to `self.dropped`.
- `take()`: remove and return the oldest waiting message, or `None` if nothing is waiting.
- `len(outbox)`: how many messages are waiting.

`self.dropped` starts at 0, and replacing a waiting message doesn't count as dropping.

@@starter
class LatestOutbox:
    def __init__(self, limit):
        self.limit = limit
        self.items = []
        self.dropped = 0

    def put(self, key, message):
        self.items.append(message)

    def take(self):
        return self.items.pop(0) if self.items else None

    def __len__(self):
        return len(self.items)

@@solution
from collections import OrderedDict

class LatestOutbox:
    def __init__(self, limit):
        self.limit = limit
        self.items = OrderedDict()
        self.dropped = 0

    def put(self, key, message):
        self.items[key] = message                 # an existing key keeps its place
        if len(self.items) > self.limit:
            self.items.popitem(last=False)
            self.dropped += 1

    def take(self):
        if not self.items:
            return None
        return self.items.popitem(last=False)[1]

    def __len__(self):
        return len(self.items)

@@tests
def test_coalesces():
    """A newer price replaces the waiting one for the same instrument"""
    box = LatestOutbox(limit=10)
    box.put("GBPUSD", 1.27)
    box.put("EURUSD", 1.08)
    box.put("GBPUSD", 1.28)
    assert len(box) == 2 and box.dropped == 0
    assert [box.take(), box.take(), box.take()] == [1.28, 1.08, None]

def test_replacement_keeps_its_place():
    """A replaced message stays where the key was in the queue"""
    box = LatestOutbox(limit=10)
    for key, price in [("A", 1), ("B", 2), ("A", 3)]:
        box.put(key, price)
    assert [box.take(), box.take()] == [3, 2]

def test_no_starvation():
    """Five instruments update every round and one message is read per round: every instrument gets through"""
    box = LatestOutbox(limit=10)
    seen = set()
    for round_ in range(50):
        for key in "ABCDE":
            box.put(key, (key, round_))
        seen.add(box.take()[0])
    assert seen == set("ABCDE"), f"only {sorted(seen)} ever reached the client"

def test_limit_drops_oldest():
    """With more keys than the limit, the oldest key's message is dropped and counted"""
    box = LatestOutbox(limit=2)
    box.put("A", 1); box.put("B", 2); box.put("C", 3)
    assert len(box) == 2 and box.dropped == 1
    assert [box.take(), box.take()] == [2, 3]

def test_replacement_isnt_a_drop():
    """Replacing a waiting message at the limit doesn't drop anything"""
    box = LatestOutbox(limit=2)
    box.put("A", 1); box.put("B", 2); box.put("B", 3)
    assert box.dropped == 0 and len(box) == 2
    assert [box.take(), box.take()] == [1, 3]

def test_many_updates_stay_bounded():
    """10,000 updates for 5 instruments never hold more than 5 messages"""
    box = LatestOutbox(limit=100)
    for i in range(10_000):
        box.put(f"I{i % 5}", i)
    assert len(box) == 5 and box.dropped == 0
    assert sorted(box.take() for _ in range(5)) == [9995, 9996, 9997, 9998, 9999]

@@hint
`collections.OrderedDict` keeps insertion order. Assigning to a key that's already there replaces the value without moving the key, and `popitem(last=False)` removes the oldest.
:::

:::exercise ws-ticket Authenticate a WebSocket with a ticket
A hospital's bed-management board pushes ward updates to nurses' screens. The starter has the in-memory `WSClient` used in the lesson, a `TICKETS` dict mapping each ticket to `(user, expires_at)`, a `WARDS` dict of which wards each user may see, and a fake clock `CLOCK`. Write the endpoint `@app.websocket("/ws/wards/{ward}")` with a `ticket` query parameter:

- Close with code **1008** before accepting if the ticket is unknown, has expired (`CLOCK.now() >= expires_at`), or belongs to a user who may not see this ward.
- A ticket works **once**, whether or not the connection succeeds.
- Otherwise accept, and send `{"type": "welcome", "user": <user>, "ward": <ward>}`. Then, for each text message the client sends, reply `{"type": "pong"}` if it is `"ping"`, and `{"type": "error", "detail": "unknown message"}` otherwise, until the client disconnects.

@@starter
import asyncio
import json

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

class Rejected(Exception):
    pass

class WSClient:
    def __init__(self, app, path, query=""):
        self.app, self.path, self.query = app, path, query
        self.to_app, self.from_app = asyncio.Queue(), asyncio.Queue()
    async def __aenter__(self):
        scope = {"type": "websocket", "asgi": {"version": "3.0"}, "scheme": "ws", "http_version": "1.1", "path": self.path,
                 "raw_path": self.path.encode(), "query_string": self.query.encode(), "headers": [],
                 "client": ("203.0.113.9", 50000), "server": ("test", 80), "subprotocols": []}
        self.task = asyncio.create_task(self.app(scope, self.to_app.get, self.from_app.put))
        await self.to_app.put({"type": "websocket.connect"})
        first = await self.from_app.get()
        if first["type"] == "websocket.close":
            await self.task
            raise Rejected(first["code"])
        return self
    async def send_text(self, text):
        await self.to_app.put({"type": "websocket.receive", "text": text})
    async def receive_json(self):
        message = await asyncio.wait_for(self.from_app.get(), timeout=1)
        if message["type"] == "websocket.close":
            raise Rejected(message["code"])
        return json.loads(message["text"])
    async def __aexit__(self, *exc):
        if not self.task.done():
            await self.to_app.put({"type": "websocket.disconnect", "code": 1000})
        await self.task

class FakeClock:
    def __init__(self): self.t = 1000.0
    def now(self): return self.t

CLOCK = FakeClock()
TICKETS = {}                       # ticket -> (user, expires_at)
WARDS = {"nurse.lee": {"ward-3", "ward-4"}, "nurse.ahmed": {"ward-7"}}

app = FastAPI()

@app.websocket("/ws/wards/{ward}")
async def ward_feed(websocket: WebSocket, ward: str, ticket: str = ""):
    await websocket.accept()

@@solution
import asyncio
import json

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

class Rejected(Exception):
    pass

class WSClient:
    def __init__(self, app, path, query=""):
        self.app, self.path, self.query = app, path, query
        self.to_app, self.from_app = asyncio.Queue(), asyncio.Queue()
    async def __aenter__(self):
        scope = {"type": "websocket", "asgi": {"version": "3.0"}, "scheme": "ws", "http_version": "1.1", "path": self.path,
                 "raw_path": self.path.encode(), "query_string": self.query.encode(), "headers": [],
                 "client": ("203.0.113.9", 50000), "server": ("test", 80), "subprotocols": []}
        self.task = asyncio.create_task(self.app(scope, self.to_app.get, self.from_app.put))
        await self.to_app.put({"type": "websocket.connect"})
        first = await self.from_app.get()
        if first["type"] == "websocket.close":
            await self.task
            raise Rejected(first["code"])
        return self
    async def send_text(self, text):
        await self.to_app.put({"type": "websocket.receive", "text": text})
    async def receive_json(self):
        message = await asyncio.wait_for(self.from_app.get(), timeout=1)
        if message["type"] == "websocket.close":
            raise Rejected(message["code"])
        return json.loads(message["text"])
    async def __aexit__(self, *exc):
        if not self.task.done():
            await self.to_app.put({"type": "websocket.disconnect", "code": 1000})
        await self.task

class FakeClock:
    def __init__(self): self.t = 1000.0
    def now(self): return self.t

CLOCK = FakeClock()
TICKETS = {}                       # ticket -> (user, expires_at)
WARDS = {"nurse.lee": {"ward-3", "ward-4"}, "nurse.ahmed": {"ward-7"}}

app = FastAPI()

@app.websocket("/ws/wards/{ward}")
async def ward_feed(websocket: WebSocket, ward: str, ticket: str = ""):
    user, expires_at = TICKETS.pop(ticket, (None, 0.0))
    if user is None or CLOCK.now() >= expires_at or ward not in WARDS.get(user, set()):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    await websocket.send_json({"type": "welcome", "user": user, "ward": ward})
    try:
        while True:
            text = await websocket.receive_text()
            if text == "ping":
                await websocket.send_json({"type": "pong"})
            else:
                await websocket.send_json({"type": "error", "detail": "unknown message"})
    except WebSocketDisconnect:
        pass

@@tests
async def _refused(path, query):
    try:
        async with WSClient(app, path, query):
            return None
    except Rejected as e:
        return int(str(e))

async def test_welcome_and_ping():
    """A valid ticket is welcomed, and ping gets pong"""
    TICKETS["t-ok"] = ("nurse.lee", CLOCK.now() + 30)
    async with WSClient(app, "/ws/wards/ward-3", "ticket=t-ok") as ws:
        assert await ws.receive_json() == {"type": "welcome", "user": "nurse.lee", "ward": "ward-3"}
        await ws.send_text("ping")
        assert await ws.receive_json() == {"type": "pong"}
        await ws.send_text("hello?")
        assert await ws.receive_json() == {"type": "error", "detail": "unknown message"}
        await ws.send_text("ping")
        assert await ws.receive_json() == {"type": "pong"}

async def test_bad_tickets_refused_with_1008():
    """Unknown, missing and expired tickets are refused before accepting"""
    TICKETS["t-old"] = ("nurse.lee", CLOCK.now() - 1)
    assert await _refused("/ws/wards/ward-3", "ticket=nope") == 1008
    assert await _refused("/ws/wards/ward-3", "") == 1008
    assert await _refused("/ws/wards/ward-3", "ticket=t-old") == 1008

async def test_ward_permission():
    """A nurse can't watch a ward they aren't assigned to"""
    TICKETS["t-ahmed"] = ("nurse.ahmed", CLOCK.now() + 30)
    assert await _refused("/ws/wards/ward-3", "ticket=t-ahmed") == 1008

async def test_single_use():
    """A ticket works once, and a refused attempt uses it up too"""
    TICKETS["t-once"] = ("nurse.lee", CLOCK.now() + 30)
    async with WSClient(app, "/ws/wards/ward-4", "ticket=t-once") as ws:
        await ws.receive_json()
    assert await _refused("/ws/wards/ward-4", "ticket=t-once") == 1008
    TICKETS["t-wrong-ward"] = ("nurse.lee", CLOCK.now() + 30)
    assert await _refused("/ws/wards/ward-7", "ticket=t-wrong-ward") == 1008
    assert "t-wrong-ward" not in TICKETS, "a ticket should be used up even when the ward is refused"

@@hint
`TICKETS.pop(ticket, (None, 0.0))` removes the ticket whatever happens next, which makes it single-use. Then check the user, the expiry and the ward, and `await websocket.close(code=1008)` and `return` before `accept()` if any check fails.

@@hint
After accepting, loop on `await websocket.receive_text()` inside `try`, and catch `WebSocketDisconnect` to finish quietly.
:::

:::quiz streaming-quiz Check your judgement
? A news site wants to push breaking-news alerts to readers' open pages. Readers never send anything back. What fits best?
- [ ] WebSockets, because they're the fastest
- [x] Server-sent events: one-way, plain HTTP, automatic reconnection with `Last-Event-ID`
- [ ] Polling every second
- [ ] Long polling
> Nothing flows from client to server, so WebSockets' two-way channel adds complexity without benefit.

? Your API authenticates WebSockets with the session cookie. What else must the handshake check?
- [ ] Nothing: the cookie proves who the user is
- [x] The `Origin` header, against an allow-list, because any site's page can open a WebSocket with the user's cookies
- [ ] The CORS settings, which already cover WebSockets
- [ ] The `User-Agent`
> CORS doesn't apply to WebSockets. Without an Origin check, a malicious page can act as the user (cross-site WebSocket hijacking).

? You run four Uvicorn workers. Chat messages reach only some of the users in a room. Why?
- [ ] WebSockets don't work with several workers
- [x] Each worker's connection manager only knows its own connections; publish messages through a shared broker such as Redis pub/sub
- [ ] The messages are too large
- [ ] Sticky sessions are missing
> A message received by worker 1 is broadcast only to worker 1's sockets unless the workers share a channel.

? One dispatcher on a bad connection makes position updates late for every dispatcher in the depot. What's the likely cause, and the fix?
- [ ] Too few workers
- [x] Broadcasts await each send in turn; give each connection its own bounded (or coalescing) queue and sender, so a slow client only slows itself
- [ ] The positions should be sent as binary
- [ ] Positions should be polled instead
> Decouple the broadcaster from each client's speed, and choose a policy for the slow client's backlog.

? A chat assistant streams replies from a hosted model billed per output token. Users often close the tab mid-answer. What should the endpoint do?
- [ ] Finish generating so the answer can be cached
- [x] Stop reading the model's stream when the client disconnects, so generation (and billing) stops
- [ ] Switch to a non-streaming request
- [ ] Return a 499 status
> The disconnect cancels the generator; make sure the model's stream is closed with it.

? An SSE stream works locally, but in production the browser receives everything in one burst at the end. What's the most likely cause?
- [ ] The browser doesn't support SSE
- [x] A proxy or CDN buffers the response; disable buffering (for example `X-Accel-Buffering: no` for nginx) along the path
- [ ] The events need ids
- [ ] The response must be gzip-compressed
> Buffering proxies wait for the response to end. Streaming responses must pass through unbuffered.
:::

## What's next

You can now push results to clients as they happen. [Configuration, logging and deployment](/learn/backend/deployment) packages the service and runs it for real, and [Observability](/learn/backend/observability) shows how to see what it's doing once it's there: connections, queue depths, latencies and errors.
