---
title: Background jobs and webhooks
summary: Move slow and unreliable work out of the request, and make sure it happens exactly once in effect. Why BackgroundTasks isn't a queue, a database-backed job queue with leases, at-least-once delivery, retries with backoff and jitter, dead letters, idempotent handlers, the transactional outbox, signed webhooks with replay protection, 202 and polling, scheduled jobs, and Celery, RQ and Arq.
minutes: 85
kind: lesson
---

A small-business invoicing service lets a gym, a café or a joinery send invoices that their customers pay by card. The card payment happens at a payment provider, which tells the invoicing service about it by calling a URL on its API: a **webhook**. Three support tickets arrive in one month:

- A café was sent two receipts for one payment, and its accounting export showed the invoice paid twice.
- A joinery's customer paid, but no receipt was ever sent. The receipt email was being sent in a `BackgroundTasks` function when a deploy restarted the server.
- Someone found the webhook URL in a browser's network tab and posted a fake "payment succeeded" to it. The invoice was marked paid.

None of these is a bug in one line. They come from treating work that happens *later*, or *because another system said so*, like an ordinary request. This lesson builds the tools for that work: a job queue you can reason about, handlers that are safe to run twice, and webhooks you can trust.

You need [Schema design and transactions](/learn/backend/schema-design-and-transactions) (transactions, `UNIQUE` constraints and idempotency keys) and [Asyncio](/learn/professional-python/asyncio). Everything here runs on SQLite in the browser; the real queue libraries at the end are static.

## Why BackgroundTasks isn't a queue

FastAPI's `BackgroundTasks` runs a function after the response has been sent, in the same process:

```python
import httpx
from fastapi import BackgroundTasks, FastAPI

app = FastAPI()
sent = []

async def send_receipt(invoice_id: str, email: str):
    sent.append((invoice_id, email))           # in real life: call the email provider

@app.post("/invoices/{invoice_id}/pay")
async def pay(invoice_id: str, background: BackgroundTasks):
    background.add_task(send_receipt, invoice_id, "accounts@quayside-gym.example")
    return {"invoice": invoice_id, "status": "paid"}

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    r = await client.post("/invoices/INV-1001/pay")
    print(r.status_code, r.json())
print("receipts sent:", sent)
```

That's fine for work you can afford to lose, such as warming a cache or a best-effort analytics ping. For anything that matters it's missing almost everything:

| A job queue gives you | `BackgroundTasks` |
| --- | --- |
| Survives a restart or deploy: the job is stored until it's done | Lost if the process stops first |
| Retries failures, with a delay | Runs once; an exception is logged and forgotten |
| Runs on separate worker processes, so slow jobs don't slow the API | Runs in the API process, using its CPU and connections |
| Limits how many run at once | Every request adds more |
| Records status you can show to users | Nothing to ask about |

A **job queue** has three parts. A **producer** (the API) stores a description of the work, a **broker** (Redis, RabbitMQ, a cloud queue or a database table) holds it, and **workers** (separate processes) take jobs, do them and mark them done.

## Delivery: at most once, at least once

A worker takes a job, does it, and tells the broker it's finished (it **acknowledges** it). The crash can come anywhere in between, and when it acknowledges decides what a crash costs:

- **Acknowledge first, then work**: a crash mid-job loses the job. That's **at-most-once** delivery.
- **Work first, then acknowledge**: a crash after the work but before the acknowledgement means another worker does it again. That's **at-least-once** delivery.

"Exactly once" isn't something a queue can promise, because the worker can always die between doing the work and recording that it did. What you *can* build is **exactly-once effect**: at-least-once delivery plus handlers that are safe to run twice. That's the plan for the rest of the lesson.

## A job queue in a database table

You can build a perfectly good queue in the database you already have, and doing so shows exactly what Celery or RQ do for you. Each job is a row. A worker **claims** a job by setting a **lease** (`locked_until`): if the worker dies, the lease runs out and another worker can claim the job. Time comes from an injected clock, as in [Caching and rate limiting](/learn/backend/caching-and-rate-limiting), so the cell can jump forward instead of waiting.

```python
import json
import sqlite3

class FakeClock:
    def __init__(self, t=0.0): self.t = t
    def now(self): return self.t
    def advance(self, seconds): self.t += seconds

class JobQueue:
    def __init__(self, conn, clock, lease_seconds=30):
        self.conn, self.clock, self.lease = conn, clock, lease_seconds
        conn.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'dead')),
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 5,
            run_at REAL NOT NULL,
            locked_until REAL,
            locked_by TEXT,
            last_error TEXT,
            dedupe_key TEXT UNIQUE)""")

    def enqueue(self, kind, payload, delay=0.0, dedupe_key=None, max_attempts=5):
        """Add a job, inside the caller's transaction. A repeated dedupe_key returns the existing job's id."""
        row = self.conn.execute(
            """INSERT INTO jobs (kind, payload, run_at, dedupe_key, max_attempts) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (dedupe_key) DO NOTHING RETURNING id""",
            (kind, json.dumps(payload), self.clock.now() + delay, dedupe_key, max_attempts)).fetchone()
        if row is None:
            row = self.conn.execute("SELECT id FROM jobs WHERE dedupe_key = ?", (dedupe_key,)).fetchone()
        return row[0]

    def claim(self, worker):
        """Take the oldest job that's due, or one whose lease has run out. One statement, so two workers can't both get it."""
        now = self.clock.now()
        with self.conn:
            row = self.conn.execute(
                """UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_until = ?, locked_by = ?
                   WHERE id = (SELECT id FROM jobs
                               WHERE (status = 'queued' AND run_at <= ?) OR (status = 'running' AND locked_until <= ?)
                               ORDER BY run_at, id LIMIT 1)
                   RETURNING id, kind, payload, attempts""",
                (now + self.lease, worker, now, now)).fetchone()
        if row is None:
            return None
        return {"id": row[0], "kind": row[1], "payload": json.loads(row[2]), "attempts": row[3]}

    def complete(self, job_id, worker):
        """Mark done, but only if this worker still holds the lease."""
        with self.conn:
            cur = self.conn.execute("UPDATE jobs SET status = 'done', locked_until = NULL WHERE id = ? AND locked_by = ? AND status = 'running'",
                                    (job_id, worker))
        return cur.rowcount == 1

clock = FakeClock()
conn = sqlite3.connect(":memory:")
queue = JobQueue(conn, clock)
with conn:
    queue.enqueue("send_receipt", {"invoice": "INV-1001"})
    queue.enqueue("send_receipt", {"invoice": "INV-1002"})

job = queue.claim("worker-a")
print("worker-a got", job)
print("worker-b got", queue.claim("worker-b")["payload"], "(the next job, not the same one)")
print("worker-a finishes:", queue.complete(job["id"], "worker-a"))

# worker-b crashes without finishing. Nobody can take its job until the lease runs out...
clock.advance(10)
print("worker-c, 10 s later:", queue.claim("worker-c"))
clock.advance(25)
retry = queue.claim("worker-c")
print("worker-c, 35 s later:", retry)
print("worker-b wakes up and tries to finish:", queue.complete(retry["id"], "worker-b"))
print(conn.execute("SELECT id, status, attempts, locked_by FROM jobs").fetchall())
```

The crashed job ran a second time, with `attempts` at 2: at-least-once delivery, as promised. Three details carry the weight:

- **The claim is one `UPDATE ... WHERE id = (SELECT ...)` statement**, so two workers can't both claim a job. A separate `SELECT` then `UPDATE` would race, exactly like the check-then-insert in [Schema design and transactions](/learn/backend/schema-design-and-transactions).
- **The lease** turns a crash into a delay instead of a lost job. Make it longer than the slowest normal job, or a slow worker's job gets handed to a second worker while the first is still on it.
- **`complete` checks `locked_by`**, so a worker that lost its lease (it was paused, or the network dropped) can't mark someone else's attempt done. That check is called **fencing**.

On PostgreSQL, many workers claim jobs at once without queueing behind each other's row locks by adding `FOR UPDATE SKIP LOCKED` to the inner select: each worker skips rows another transaction has locked. This is static here (SQLite has no row locks); it's the standard way to build a queue on PostgreSQL:

```python static
CLAIM = """
UPDATE jobs SET status = 'running', attempts = attempts + 1,
       locked_until = now() + interval '30 seconds', locked_by = %(worker)s
WHERE id = (SELECT id FROM jobs
            WHERE status = 'queued' AND run_at <= now()
            ORDER BY run_at, id
            FOR UPDATE SKIP LOCKED
            LIMIT 1)
RETURNING id, kind, payload, attempts
"""
```

A database queue suits most applications with up to a few hundred jobs a second, and it has one superpower: the job is written in the **same transaction** as the data it's about. A dedicated broker (Redis, RabbitMQ, SQS) handles far higher rates and fan-out, at the cost of a second system and the outbox problem further down.

## Retries, backoff and dead letters

Jobs fail for two kinds of reason, and they need opposite treatment:

- **Transient**: a timeout, a 503 or 429 from another service, a dropped connection, a deadlock. Trying again later will probably work.
- **Permanent**: a 400 or 422, a bug, a payload that can't be parsed, an invoice that no longer exists. Trying again will fail the same way, forever.

Retry transient failures with **exponential backoff** (wait longer each time) and **jitter** (randomness), and stop after a fixed number of attempts. Send permanent failures, and jobs that run out of attempts, to a **dead letter** state where a person looks at them, rather than retrying them forever. Here's why the jitter matters. A thousand clients all fail at the same moment because a service went down; each retries six times:

```python
import random
from collections import Counter

rng = random.Random(3)

def retry_traffic(policy, clients=1000, base=4, cap=60, attempts=6):
    """Count retries per second when every client failed at t=0."""
    per_second = Counter()
    for _ in range(clients):
        t = 0.0
        for attempt in range(1, attempts + 1):
            ceiling = min(cap, base * 2 ** (attempt - 1))       # 4, 8, 16, 32, 60, 60 seconds
            delay = {"fixed": base, "exponential": ceiling, "full jitter": rng.uniform(0, ceiling)}[policy]
            t += delay
            per_second[int(t)] += 1
    return per_second

for policy in ["fixed", "exponential", "full jitter"]:
    traffic = retry_traffic(policy)
    print(f"{policy:12} busiest second: {max(traffic.values()):5} requests, spread over {len(traffic):3} different seconds")
```

Without jitter, every client retries in the same second, again and again: the recovering service is knocked over by its own clients (a **thundering herd**). Exponential backoff alone spaces the waves out but keeps them as waves. **Full jitter**, a random delay between zero and the exponential ceiling, spreads the same retries over two and a half minutes and cuts the peak to about a third. If the failing service sent a `Retry-After` header, honour it instead.

Here are retries and dead letters added to the queue. The worker loop calls a handler for each kind of job, and an exception class marks failures that aren't worth retrying:

```python
import json
import random
import sqlite3

class FakeClock:
    def __init__(self, t=0.0): self.t = t
    def now(self): return self.t
    def advance(self, seconds): self.t += seconds

class Permanent(Exception):
    """A failure that will happen again however often we retry."""

class JobQueue:
    def __init__(self, conn, clock, lease_seconds=30, base=4, cap=600, rng=None):
        self.conn, self.clock, self.lease = conn, clock, lease_seconds
        self.base, self.cap, self.rng = base, cap, rng or random.Random()
        conn.execute("""CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 5,
            run_at REAL NOT NULL, locked_until REAL, locked_by TEXT, last_error TEXT, dedupe_key TEXT UNIQUE)""")

    def enqueue(self, kind, payload, delay=0.0, dedupe_key=None, max_attempts=5):
        row = self.conn.execute("""INSERT INTO jobs (kind, payload, run_at, dedupe_key, max_attempts) VALUES (?, ?, ?, ?, ?)
                                   ON CONFLICT (dedupe_key) DO NOTHING RETURNING id""",
                                (kind, json.dumps(payload), self.clock.now() + delay, dedupe_key, max_attempts)).fetchone()
        return row[0] if row else self.conn.execute("SELECT id FROM jobs WHERE dedupe_key = ?", (dedupe_key,)).fetchone()[0]

    def claim(self, worker):
        now = self.clock.now()
        with self.conn:
            row = self.conn.execute("""UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_until = ?, locked_by = ?
                WHERE id = (SELECT id FROM jobs WHERE (status = 'queued' AND run_at <= ?) OR (status = 'running' AND locked_until <= ?)
                            ORDER BY run_at, id LIMIT 1)
                RETURNING id, kind, payload, attempts, max_attempts""", (now + self.lease, worker, now, now)).fetchone()
        return None if row is None else dict(zip(["id", "kind", "payload", "attempts", "max_attempts"], row[:2] + (json.loads(row[2]),) + row[3:]))

    def complete(self, job_id, worker):
        with self.conn:
            return self.conn.execute("UPDATE jobs SET status = 'done' WHERE id = ? AND locked_by = ? AND status = 'running'",
                                     (job_id, worker)).rowcount == 1

    def fail(self, job, worker, error, permanent=False):
        if permanent or job["attempts"] >= job["max_attempts"]:
            status, run_at = "dead", None
        else:
            ceiling = min(self.cap, self.base * 2 ** (job["attempts"] - 1))
            status, run_at = "queued", self.clock.now() + self.rng.uniform(0, ceiling)
        with self.conn:
            self.conn.execute("""UPDATE jobs SET status = ?, run_at = COALESCE(?, run_at), locked_by = NULL, last_error = ?
                                 WHERE id = ? AND locked_by = ?""", (status, run_at, f"{type(error).__name__}: {error}", job["id"], worker))

def work_once(queue, handlers, worker="w1"):
    job = queue.claim(worker)
    if job is None:
        return False
    try:
        handlers[job["kind"]](job["payload"])
    except Permanent as e:
        queue.fail(job, worker, e, permanent=True)
    except Exception as e:
        queue.fail(job, worker, e)
    else:
        queue.complete(job["id"], worker)
    return True

# An accounting system that's down for the first 20 seconds, and one invoice with bad data
calls = []
def sync_to_accounting(payload):
    calls.append((round(clock.now(), 1), payload["invoice"]))
    if payload["invoice"] == "INV-9999":
        raise Permanent("invoice INV-9999 doesn't exist")
    if clock.now() < 20:
        raise ConnectionError("accounting API unavailable")

clock = FakeClock()
conn = sqlite3.connect(":memory:")
queue = JobQueue(conn, clock, rng=random.Random(1))
with conn:
    queue.enqueue("sync", {"invoice": "INV-1001"})
    queue.enqueue("sync", {"invoice": "INV-9999"})
    queue.enqueue("sync", {"invoice": "INV-1002"}, max_attempts=2)

for _ in range(120):                 # two minutes of a worker polling once a second
    while work_once(queue, {"sync": sync_to_accounting}):
        pass
    clock.advance(1)

print("attempts (time, invoice):", calls)
for row in conn.execute("SELECT payload, status, attempts, last_error FROM jobs"):
    print(row)
```

`INV-1001` kept trying with growing, randomised gaps and went through once the accounting system came back. `INV-9999` went straight to `dead` because retrying a missing invoice is pointless. `INV-1002` was only allowed two attempts and gave up while the outage was still on: a dead letter that someone (or a "retry dead jobs" button in an admin page) must deal with. Alert on the number of dead jobs; a dead-letter table nobody looks at is just a slower way to lose work. A job that crashes the worker every time it runs (a **poison message**) ends up there too, because each crash still uses up an attempt.

## Handlers that are safe to run twice

At-least-once delivery means every handler must be **idempotent**: running it twice has the same effect as running it once. There are three common ways, and real handlers combine them:

1. **Make the change conditional.** `UPDATE invoices SET status = 'paid' WHERE id = ? AND status = 'open'` changes nothing the second time, and `rowcount` tells you whether this run did the work.
2. **Record what you've processed under a unique key**, in the same transaction as the change: insert the event or job id into a `processed` table with a `UNIQUE` constraint. The second run's insert conflicts, and you skip the work. This is the idempotency key from [Schema design and transactions](/learn/backend/schema-design-and-transactions), applied to a job instead of a request.
3. **Pass an idempotency key to the other service.** You can't wrap an email or a card refund in your database transaction. If the worker crashes after the email provider accepted the message but before the job was marked done, the retry sends it again, unless the provider deduplicates by a key you send (many email and payment APIs accept one). Derive the key from the job (`receipt:INV-1001`), never generate a fresh random one per attempt.

When the other service has no idempotency key, record "about to send" before the call and "sent" after it, and on a retry that finds "about to send" without "sent", check with the service (or a person) before sending again. That's the honest limit: across two systems that don't share a transaction, you choose which way a crash can fail.

## The transactional outbox

The invoice is marked paid in the database, then the receipt job is sent to Redis. What if the process dies between the two?

```python
import sqlite3

class FlakyBroker:
    """A message broker (Redis, SQS...) that's unreachable for the first call."""
    def __init__(self):
        self.messages, self.calls = [], 0
    def publish(self, message):
        self.calls += 1
        if self.calls == 1:
            raise ConnectionError("broker unreachable")
        self.messages.append(message)

conn = sqlite3.connect(":memory:")
conn.executescript("""
    CREATE TABLE invoices (id TEXT PRIMARY KEY, status TEXT NOT NULL);
    INSERT INTO invoices VALUES ('INV-1001', 'open'), ('INV-1002', 'open');
    CREATE TABLE outbox (id INTEGER PRIMARY KEY, message TEXT NOT NULL, sent INTEGER NOT NULL DEFAULT 0);
""")

# The dual write: commit, then publish. A failure in between loses the message for good.
broker = FlakyBroker()
with conn:
    conn.execute("UPDATE invoices SET status = 'paid' WHERE id = 'INV-1001'")
try:
    broker.publish("send_receipt INV-1001")
except ConnectionError as e:
    print("dual write:", e, "- the invoice is paid, and no receipt will ever be sent")

# The outbox: the message is a row, written in the same transaction as the change
with conn:
    conn.execute("UPDATE invoices SET status = 'paid' WHERE id = 'INV-1002'")
    conn.execute("INSERT INTO outbox (message) VALUES ('send_receipt INV-1002')")

def relay(conn, broker):
    """Runs in a loop in its own process: publish unsent rows, then mark them sent."""
    for row_id, message in conn.execute("SELECT id, message FROM outbox WHERE sent = 0 ORDER BY id").fetchall():
        try:
            broker.publish(message)
        except ConnectionError as e:
            print("relay:", e, "- will try again on the next pass")
            return
        with conn:
            conn.execute("UPDATE outbox SET sent = 1 WHERE id = ?", (row_id,))

relay(conn, broker)
relay(conn, broker)
print("broker received:", broker.messages)
print(conn.execute("SELECT * FROM invoices").fetchall())
```

The **transactional outbox** writes the message as a row in the same transaction as the change, so either both happen or neither does. A separate **relay** publishes unsent rows and marks them sent. The relay can crash between publishing and marking, so the broker may get a message twice: at-least-once again, which the idempotent consumer handles. (Tools such as Debezium read the database's change log instead of polling the table, which is the same idea at higher volume.)

If your queue *is* a database table, as in the job queue above, you get this for free: `enqueue` runs inside the caller's transaction, so the job exists if and only if the change committed.

## Webhooks: trusting a message from another system

A webhook is an HTTP request another system sends you when something happens: a payment succeeded, a parcel was delivered, a repository was pushed to. Your endpoint is a public URL, so you must assume anyone can call it, and that the real sender will sometimes call it more than once, late, or out of order. Stripe's documentation is a good model of what a careful provider promises, and what it doesn't: it signs every event, retries failed deliveries for up to three days with exponential backoff, may deliver the same event more than once, and doesn't guarantee order.

### Signatures

The provider and you share a secret. With each delivery the provider sends a header holding a timestamp and an **HMAC** (a keyed hash, from Python's `hmac` module) of the timestamp and the exact request body. Stripe's header looks like `Stripe-Signature: t=1798765432,v1=5257a8...`: the signed text is the timestamp, a full stop, then the raw body, hashed with HMAC-SHA256. During a secret rotation there can be two `v1` entries, one per active secret, and any one matching is enough. To verify:

1. Parse the header into the timestamp and every `v1` signature; ignore anything else.
2. Compute the HMAC of `f"{t}.".encode() + raw_body` with your secret.
3. Compare it to each signature with `hmac.compare_digest`, which takes the same time whether the first or last character differs, so an attacker can't guess the signature one character at a time from response times.
4. Reject the request if the timestamp is too far from your clock. Stripe's libraries allow five minutes.

```python
import hashlib
import hmac
import json
import time

SECRET = b"whsec_test_8c1f0f3a"            # from the provider's dashboard, kept in an environment variable

def sign(secret: bytes, timestamp: int, body: bytes) -> str:
    """What the provider does when it sends a webhook."""
    mac = hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={mac}"

class BadSignature(Exception):
    pass

def verify(secret: bytes, header: str, body: bytes, now: float, tolerance: int = 300) -> None:
    timestamp, signatures = None, []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and value.isdigit():
            timestamp = int(value)
        elif key == "v1":
            signatures.append(value)
    if timestamp is None or not signatures:
        raise BadSignature("malformed signature header")
    expected = hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in signatures):
        raise BadSignature("signature doesn't match")
    if abs(now - timestamp) > tolerance:
        raise BadSignature("timestamp outside the tolerance: possible replay")

body = json.dumps({"id": "evt_001", "type": "payment.succeeded",
                   "data": {"invoice": "INV-1001", "amount_pence": 240345}}).encode()
now = int(time.time())
header = sign(SECRET, now, body)
print(header[:40] + "...")

checks = {
    "genuine": (header, body, now + 2),
    "body changed": (header, body.replace(b"240345", b"999999"), now + 2),
    "wrong secret": (sign(b"whsec_guess", now, body), body, now + 2),
    "replayed 10 minutes later": (header, body, now + 600),
    "re-signed to look fresh, without the secret": (header.replace(f"t={now}", f"t={now + 600}"), body, now + 600),
    "secret rotation: old and new": (sign(b"whsec_old", now, body) + "," + sign(SECRET, now, body).split(",")[1], body, now),
}
for name, (h, b, at) in checks.items():
    try:
        verify(SECRET, h, b, at)
        print(f"{name:45} accepted")
    except BadSignature as e:
        print(f"{name:45} rejected: {e}")
```

The timestamp is inside the signed text, so an attacker who captured a genuine delivery can't make it look fresh without the secret, and the tolerance stops them replaying it as it is. Within those five minutes, though, a replay *would* pass the signature check, which is one reason the next step matters.

Three details trip people up:

- **Verify the raw bytes.** Parse the JSON first and serialise it again, and the spacing or key order changes and the signature no longer matches. In FastAPI, read `await request.body()` rather than declaring a Pydantic body parameter, then parse it yourself after verifying.
- **A secret per endpoint, in configuration**, never in code. Rotate it if it might have leaked, keeping both secrets valid for the overlap.
- **Keep your clock right** (NTP). A server whose clock drifts ten minutes rejects every genuine webhook.

### Deduplicate, then answer quickly

Store each event's id under a `UNIQUE` constraint, and only enqueue work for ids you haven't seen. That handles the provider's retries and any replay that slipped inside the tolerance. Do the real work in a job, not in the request: providers wait only a few seconds for your answer, treat a timeout as a failure and send the event again. Return a 2xx as soon as the event is stored, and 400 for a bad signature (some teams return 401). Don't depend on order, either: a `payment.refunded` event can arrive before its `payment.succeeded`. Handlers should check the current state (or fetch the object from the provider's API) instead of assuming the previous event arrived.

### Sending webhooks yourself

If your service sends webhooks to customers, do what you'd want from a provider: sign each delivery with a per-customer secret and a timestamp, send an event id they can deduplicate on, deliver from a job queue with exponential backoff and jitter over hours or days, disable an endpoint that has failed for days and tell its owner, and show a delivery log with a "resend" button. Never send webhooks from the request that caused them: a slow customer endpoint would slow your API. And because customers choose the URL, check it isn't pointing into your own network (the SSRF risk from [Authentication and security](/learn/backend/authentication-and-security)).

## Long jobs: 202 Accepted and polling

Some work takes longer than any client will wait: a year-end VAT report, a bulk import, retraining a model. Accept the request, store the job, and return **202 Accepted** with a `Location` header pointing at a status resource. The client polls that URL (respecting `Retry-After`) until the job is done:

```python
import json
import sqlite3

import httpx
from fastapi import FastAPI, HTTPException, Response

conn = sqlite3.connect(":memory:")
conn.execute("""CREATE TABLE jobs (id INTEGER PRIMARY KEY, kind TEXT, payload TEXT, status TEXT NOT NULL DEFAULT 'queued',
                result TEXT, dedupe_key TEXT UNIQUE)""")

app = FastAPI()

@app.post("/reports/vat", status_code=202)
async def request_vat_report(quarter: str, response: Response):
    with conn:
        job_id = conn.execute("INSERT INTO jobs (kind, payload) VALUES ('vat_report', ?) RETURNING id",
                              (json.dumps({"quarter": quarter}),)).fetchone()[0]
    response.headers["Location"] = f"/jobs/{job_id}"
    response.headers["Retry-After"] = "2"
    return {"job_id": job_id, "status": "queued"}

@app.get("/jobs/{job_id}")
async def job_status(job_id: int, response: Response):
    row = conn.execute("SELECT status, result FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="No such job")
    status, result = row
    if status in ("queued", "running"):
        response.headers["Retry-After"] = "2"
    return {"job_id": job_id, "status": status, "result": json.loads(result) if result else None}

def worker_step():
    """Stands in for the worker process."""
    with conn:
        for job_id, payload in conn.execute("SELECT id, payload FROM jobs WHERE status = 'queued'").fetchall():
            report = {"quarter": json.loads(payload)["quarter"], "url": f"/files/vat-{job_id}.csv"}
            conn.execute("UPDATE jobs SET status = 'done', result = ? WHERE id = ?", (json.dumps(report), job_id))

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    r = await client.post("/reports/vat", params={"quarter": "2026-Q3"})
    print(r.status_code, r.headers["location"], r.json())
    print("poll:", (await client.get(r.headers["location"])).json())
    worker_step()
    print("poll:", (await client.get(r.headers["location"])).json())
```

In a real system the status row also records who asked (and only they may read it, as in the object-level checks of [Authentication and security](/learn/backend/authentication-and-security)), when it was created, progress for long jobs, and an error message for failures. Accept an `Idempotency-Key` header on the `POST` so a retried request returns the same job instead of starting a second report. Polling is simple and works everywhere; when clients need the result the moment it's ready, push it instead, with a webhook to a server or [WebSockets and server-sent events](/learn/backend/websockets-and-streaming) to a browser.

## Scheduled jobs

Some jobs run on a timetable: overdue-invoice reminders every morning, a nightly export, a cache refresh every five minutes. Celery has **beat**, RQ and Arq have schedulers, and the platform may have its own (Kubernetes CronJobs, cloud schedulers). Two problems come with every one of them:

- **Run once, not once per server.** If each of three API replicas runs its own scheduler, every job runs three times. Run a single scheduler process, or make the scheduled job's key unique per period so duplicates collapse.
- **Missed runs.** If the scheduler was down at 07:00, does the 07:00 job run at 07:20 or not at all? Decide per job, and write the job to cope either way: "remind about everything overdue and not yet reminded today" is correct whenever it runs; "remind about invoices that became overdue in the last 24 hours" misses some after an outage.

The unique key per period makes the first problem harmless even when three schedulers do run. Here, three replicas check the time every minute for three days:

```python
import sqlite3
from datetime import datetime, timedelta, timezone

conn = sqlite3.connect(":memory:")
conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, kind TEXT, dedupe_key TEXT UNIQUE)")

def scheduler_tick(replica, now):
    """Each replica runs this every minute. The job is due at 07:00 UTC each day."""
    if now.hour >= 7:
        key = f"overdue-reminders:{now:%Y-%m-%d}"
        with conn:
            conn.execute("INSERT INTO jobs (kind, dedupe_key) VALUES ('overdue_reminders', ?) ON CONFLICT DO NOTHING", (key,))

start = datetime(2026, 11, 2, tzinfo=timezone.utc)
ticks = 0
for minute in range(3 * 24 * 60):
    for replica in ["api-1", "api-2", "api-3"]:
        scheduler_tick(replica, start + timedelta(minutes=minute))
        ticks += 1
print(ticks, "scheduler ticks ->", conn.execute("SELECT dedupe_key FROM jobs").fetchall())
```

Over twelve thousand ticks, one job a day. Note the time zone: schedule in UTC and convert, or "07:00" moves by an hour twice a year. If 07:00 *local* time matters to customers, compute it with `zoneinfo`, as [Dates, text and automation](/learn/python-foundations/dates-text-and-automation) shows.

## Worked case: a payment webhook, processed once

Now the invoicing service from the start, properly built. The payment provider signs its webhooks as above. The endpoint verifies the signature, records the event id, and enqueues an `apply_payment` job in **the same transaction**, then answers at once. The job marks the invoice paid only if it's still open and enqueues a receipt job keyed by invoice. The receipt job calls an email provider that deduplicates on the idempotency key it's given. The run throws everything at it: a provider retry, a replay, a forged amount, a second event for the same payment, and a worker that crashes after sending the email but before recording that it did.

```python
import hashlib
import hmac
import json
import sqlite3

import httpx
import pandas as pd
from fastapi import FastAPI, HTTPException, Request

class FakeClock:
    def __init__(self, t): self.t = t
    def now(self): return self.t
    def advance(self, s): self.t += s

clock = FakeClock(1_798_000_000.0)
SECRET = b"whsec_live_example"

def sign(secret, timestamp, body):
    return f"t={timestamp},v1=" + hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()

class BadSignature(Exception):
    pass

def verify(secret, header, body, now, tolerance=300):
    parts = [p.strip().partition("=") for p in header.split(",")]
    ts = next((int(v) for k, _, v in parts if k == "t" and v.isdigit()), None)
    sigs = [v for k, _, v in parts if k == "v1"]
    if ts is None or not sigs:
        raise BadSignature("malformed header")
    expected = hmac.new(secret, f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in sigs):
        raise BadSignature("signature doesn't match")
    if abs(now - ts) > tolerance:
        raise BadSignature("too old")

# --- the database: invoices, received events, and the job queue ---
conn = sqlite3.connect(":memory:")
conn.executescript("""
    CREATE TABLE invoices (invoice_id TEXT PRIMARY KEY, customer TEXT, amount_pence INTEGER NOT NULL,
                           status TEXT NOT NULL DEFAULT 'open', paid_at REAL);
    CREATE TABLE webhook_events (event_id TEXT PRIMARY KEY, type TEXT NOT NULL, received_at REAL NOT NULL);
    CREATE TABLE jobs (id INTEGER PRIMARY KEY, kind TEXT, payload TEXT, status TEXT DEFAULT 'queued', attempts INTEGER DEFAULT 0,
                       locked_until REAL, locked_by TEXT, dedupe_key TEXT UNIQUE);
""")
invoices = pd.read_csv("data/invoices.csv").head(3)
with conn:
    conn.executemany("INSERT INTO invoices (invoice_id, customer, amount_pence) VALUES (?, ?, ?)",
                     invoices[["invoice_id", "customer", "amount_pence"]].itertuples(index=False))

def enqueue(kind, payload, dedupe_key):
    conn.execute("INSERT INTO jobs (kind, payload, dedupe_key) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                 (kind, json.dumps(payload), dedupe_key))

def claim(worker, lease=30):
    now = clock.now()
    with conn:
        row = conn.execute("""UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_until = ?, locked_by = ?
            WHERE id = (SELECT id FROM jobs WHERE status = 'queued' OR (status = 'running' AND locked_until <= ?) ORDER BY id LIMIT 1)
            RETURNING id, kind, payload""", (now + lease, worker, now)).fetchone()
    return row and (row[0], row[1], json.loads(row[2]))

def complete(job_id, worker):
    with conn:
        conn.execute("UPDATE jobs SET status = 'done' WHERE id = ? AND locked_by = ?", (job_id, worker))

# --- the API ---
app = FastAPI()

@app.post("/webhooks/payments")
async def payment_webhook(request: Request):
    body = await request.body()                                  # the raw bytes, before any parsing
    try:
        verify(SECRET, request.headers.get("Payment-Signature", ""), body, clock.now())
    except BadSignature as e:
        raise HTTPException(status_code=400, detail=f"Invalid signature: {e}")
    event = json.loads(body)
    with conn:                                                   # one transaction: the event and its job
        new = conn.execute("INSERT INTO webhook_events VALUES (?, ?, ?) ON CONFLICT DO NOTHING RETURNING event_id",
                           (event["id"], event["type"], clock.now())).fetchone()
        if new and event["type"] == "payment.succeeded":
            enqueue("apply_payment", event["data"], dedupe_key=f"event:{event['id']}")
    return {"received": True, "duplicate": new is None}

# --- the workers' handlers ---
class EmailProvider:
    """Deduplicates on the idempotency key, as many real email and payment APIs do."""
    def __init__(self):
        self.seen, self.delivered = set(), []
    def send(self, to, subject, idempotency_key):
        if idempotency_key not in self.seen:
            self.seen.add(idempotency_key)
            self.delivered.append((to, subject))

email = EmailProvider()

def apply_payment(data):
    with conn:
        changed = conn.execute("""UPDATE invoices SET status = 'paid', paid_at = ?
                                  WHERE invoice_id = ? AND status = 'open' AND amount_pence = ?""",
                               (clock.now(), data["invoice"], data["amount_pence"])).rowcount
        if changed:                                              # only the run that paid it queues a receipt
            enqueue("send_receipt", {"invoice": data["invoice"]}, dedupe_key=f"receipt:{data['invoice']}")
    return "paid" if changed else "no change (already paid, or the amount doesn't match)"

def send_receipt(data, crash_after_sending=False):
    customer = conn.execute("SELECT customer FROM invoices WHERE invoice_id = ?", (data["invoice"],)).fetchone()[0]
    email.send(customer, f"Receipt for {data['invoice']}", idempotency_key=f"receipt:{data['invoice']}")
    if crash_after_sending:
        raise SystemExit("worker killed by a deploy")

def run_worker(worker, crash_on=None):
    while (job := claim(worker)):
        job_id, kind, payload = job
        try:
            outcome = apply_payment(payload) if kind == "apply_payment" else send_receipt(payload, crash_after_sending=(kind == crash_on))
        except SystemExit as e:
            print(f"  {worker}: {kind} {payload} -> crashed ({e})")
            return
        complete(job_id, worker)
        print(f"  {worker}: {kind} {payload} -> {outcome or 'sent'}")

# --- the day's traffic ---
inv = invoices.iloc[0]
def event(event_id, amount=int(inv["amount_pence"])):
    return json.dumps({"id": event_id, "type": "payment.succeeded",
                       "data": {"invoice": inv["invoice_id"], "amount_pence": amount}}).encode()

async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
    async def deliver(label, body, signed_at=None, tamper=None):
        header = sign(SECRET, int(signed_at or clock.now()), body)
        r = await client.post("/webhooks/payments", content=tamper or body, headers={"Payment-Signature": header})
        print(f"{label:52} {r.status_code} {r.json()}")

    first = event("evt_A")
    captured_at = clock.now()
    await deliver("1. the provider delivers evt_A", first)
    clock.advance(20)
    await deliver("2. our reply timed out; the provider resends evt_A", first)
    clock.advance(600)
    await deliver("3. an attacker replays the captured delivery", first, signed_at=captured_at)
    await deliver("4. an attacker changes the amount", first, tamper=event("evt_A", amount=1))
    await deliver("5. a second event id for the same payment", event("evt_B"))

print("workers:")
run_worker("worker-1", crash_on="send_receipt")      # applies the payment, sends the email, then dies
clock.advance(31)                                    # the lease on the receipt job runs out
run_worker("worker-2")

print("invoice:", conn.execute("SELECT invoice_id, status FROM invoices WHERE invoice_id = ?", (inv["invoice_id"],)).fetchone())
print("events stored:", conn.execute("SELECT event_id FROM webhook_events").fetchall())
print("jobs:", conn.execute("SELECT kind, dedupe_key, status, attempts FROM jobs").fetchall())
print("emails delivered:", email.delivered)
```

Five deliveries, two of them hostile, one worker crash, and the effect is exactly one payment applied and one receipt delivered. Each layer handles one failure:

| Threat | What stopped it |
| --- | --- |
| The provider's retry of `evt_A` | `webhook_events` primary key: a duplicate is acknowledged and ignored |
| A replay of a captured delivery | The signed timestamp, outside the five-minute tolerance |
| A changed amount | The HMAC over the raw body |
| A second event for the same payment | The conditional `UPDATE ... WHERE status = 'open'` in the job |
| The worker dying after sending the email | The job's lease (it ran again) and the email provider's idempotency key (no second email) |

The handler also refuses an amount that doesn't match the invoice. In a real system that event would go to a person (a dead letter with a reason) rather than being silently ignored, because it means a customer paid the wrong amount.

## Common mistakes

- **Doing the work inside the webhook request.** The provider times out, retries, and your slow work runs twice, concurrently.
- **Verifying a re-serialised body**, or skipping verification "because the URL is secret". URLs leak through logs, browser tools and support tickets.
- **Comparing signatures with `==`**, which can leak how many leading characters matched.
- **A random idempotency key per attempt.** The key must be the same on every retry of the same work, so derive it from the job or event.
- **Enqueueing before the transaction commits.** The worker can pick the job up before the data exists, or the transaction rolls back and the job runs for something that never happened. Enqueue in the same transaction (a database queue or an outbox), or after commit.
- **Retrying everything, forever.** A 400 will fail every time; an unbounded retry loop of a poison message burns money and hides the problem. Cap attempts, and alert on dead letters.
- **Retrying without jitter**, so every client hammers a recovering service in the same second.
- **Scheduled jobs on every replica**, so the "daily" email goes out three times.
- **Putting large data in the job payload.** Store the file or row, and pass its id.

## How it's done at work

Most Python teams use **Celery** (with Redis or RabbitMQ), **RQ** (Redis), or for async code **Arq** (Redis); some use **Dramatiq**, a Postgres-backed queue, or a managed queue such as Amazon SQS or Google Cloud Tasks. None of them can run in the browser, so these are static; they follow the current documentation (Celery 5.7, RQ 3.1, Arq 0.28):

```python static
# Celery: tasks.py, run with `celery -A tasks worker` and, for schedules, `celery -A tasks beat`
from celery import Celery
from celery.schedules import crontab

app = Celery("billing", broker="redis://localhost:6379/0")
app.conf.task_acks_late = True                 # acknowledge after the task runs: at-least-once
app.conf.task_reject_on_worker_lost = True     # and redeliver if the worker process is killed mid-task

@app.task(bind=True, autoretry_for=(ConnectionError, TimeoutError), retry_backoff=True,
          retry_backoff_max=600, retry_jitter=True, max_retries=8)
def send_receipt(self, invoice_id: str):
    ...                                        # must be idempotent: it can run more than once

app.conf.beat_schedule = {
    "overdue-reminders": {"task": "billing.overdue_reminders", "schedule": crontab(hour=7, minute=0)},
}

send_receipt.delay("INV-1001")                 # from the API, after the transaction commits
```

```python static
# RQ: run a worker with `rq worker --with-scheduler`
from redis import Redis
from rq import Queue, Retry

queue = Queue("billing", connection=Redis())
job = queue.enqueue(send_receipt, "INV-1001", job_id="receipt-INV-1001", unique=True,
                    retry=Retry(max=5, interval=[10, 30, 60, 300, 900]))
print(job.get_status())
```

```python static
# Arq (asyncio): run with `arq worker.WorkerSettings`. The project is in maintenance-only mode.
from arq import Retry, create_pool, cron
from arq.connections import RedisSettings

async def send_receipt(ctx, invoice_id: str):
    if not await email_provider_is_up():
        raise Retry(defer=ctx["job_try"] * 10)          # 10 s, 20 s, 30 s...

async def overdue_reminders(ctx):
    ...

class WorkerSettings:
    functions = [send_receipt]
    cron_jobs = [cron(overdue_reminders, hour=7, minute=0)]
    redis_settings = RedisSettings()

redis = await create_pool(RedisSettings())
await redis.enqueue_job("send_receipt", "INV-1001", _job_id="receipt-INV-1001")   # None if that id exists
```

All three default to, or recommend, at-least-once delivery, and all three say the same thing in their documentation: tasks should be idempotent. When reviewing job code, colleagues check that each handler is safe to run twice, that jobs are enqueued after or with the commit, that retries are bounded and only for transient errors, that payloads hold ids rather than data, that webhook endpoints verify signatures on the raw body and deduplicate by event id, and that someone is alerted when dead letters pile up or the queue's oldest job gets old. Queue depth and the age of the oldest job are the two numbers to watch; [Observability](/learn/backend/observability) shows how.

## Practice

:::exercise verify-webhook Verify a signed webhook
A logistics partner signs its webhooks the way Stripe does. The header looks like `t=1798765432,v1=<hex>`, possibly with several `v1` entries during a secret rotation, and other entries (such as `v0=...`) that you must ignore. The signature is the hex HMAC-SHA256, keyed with `secret` (bytes), of the timestamp, a full stop, and the raw body (bytes).

Write `verify_webhook(secret, header, body, now, tolerance=300)` that returns `True` for a valid delivery and raises `ValueError` otherwise: for a header without a numeric `t` or without any `v1`, for no matching signature, and for a timestamp more than `tolerance` seconds before **or after** `now`. Compare signatures in constant time.

@@starter
import hashlib
import hmac

def verify_webhook(secret, header, body, now, tolerance=300):
    pass

@@solution
import hashlib
import hmac

def verify_webhook(secret, header, body, now, tolerance=300):
    timestamp, signatures = None, []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and value.isdigit():
            timestamp = int(value)
        elif key == "v1" and value:
            signatures.append(value)
    if timestamp is None or not signatures:
        raise ValueError("malformed signature header")
    expected = hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in signatures):
        raise ValueError("signature doesn't match")
    if abs(now - timestamp) > tolerance:
        raise ValueError("timestamp outside tolerance")
    return True

@@tests
import hashlib
import hmac

SECRET = b"whsec_partner_1"
BODY = b'{"id":"evt_9","type":"parcel.delivered","data":{"parcel":"PX-4471"}}'
T = 1_798_765_432

def _sig(secret=SECRET, t=T, body=BODY):
    return hmac.new(secret, f"{t}.".encode() + body, hashlib.sha256).hexdigest()

def _rejects(header, body=BODY, now=T, **kw):
    try:
        verify_webhook(SECRET, header, body, now, **kw)
    except ValueError:
        return True
    return False

def test_valid():
    """A genuine delivery verifies, a few seconds after signing"""
    assert verify_webhook(SECRET, f"t={T},v1={_sig()}", BODY, T + 3) is True

def test_tampering():
    """A changed body, a wrong secret or a signature over other text is rejected"""
    assert _rejects(f"t={T},v1={_sig()}", body=BODY.replace(b"PX-4471", b"PX-0001"))
    assert _rejects(f"t={T},v1={_sig(secret=b'whsec_other')}")
    wrong_text = hmac.new(SECRET, BODY, hashlib.sha256).hexdigest()        # forgot the timestamp
    assert _rejects(f"t={T},v1={wrong_text}"), "the signed text is the timestamp, '.', then the body"

def test_timestamp_is_signed():
    """Changing t invalidates the signature"""
    assert _rejects(f"t={T + 100},v1={_sig()}", now=T + 100)

def test_tolerance_both_ways():
    """Too old and too far in the future are both rejected; exactly at the limit is fine"""
    header = f"t={T},v1={_sig()}"
    assert _rejects(header, now=T + 301)
    assert _rejects(header, now=T - 301), "a timestamp far in the future is suspicious too"
    assert verify_webhook(SECRET, header, BODY, T + 300) is True
    assert _rejects(header, now=T + 61, tolerance=60)

def test_rotation_and_unknown_entries():
    """Any matching v1 is enough; v0 and unknown entries are ignored"""
    header = f"t={T},v1={_sig(secret=b'whsec_old')},v1={_sig()},v0={_sig()}"
    assert verify_webhook(SECRET, header, BODY, T) is True
    assert verify_webhook(SECRET, f"v1={_sig()}, t={T}, destination=we_123", BODY, T) is True
    assert _rejects(f"t={T},v0={_sig()}"), "v0 is not a valid scheme: with no v1 the delivery is rejected"

def test_malformed():
    """Missing or non-numeric t, missing v1, or an empty header raise ValueError rather than crashing"""
    for header in ["", f"v1={_sig()}", f"t=abc,v1={_sig()}", f"t={T}"]:
        assert _rejects(header), header

def test_constant_time():
    """Uses hmac.compare_digest"""
    assert "compare_digest" in source

@@hint
Split on commas, then each part on the first `=` (`str.partition`). Keep `t` as an int and collect every `v1` value in a list.

@@hint
`hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()` is the expected signature. Check it against each `v1` with `hmac.compare_digest`, then check `abs(now - timestamp) > tolerance`.
:::

:::exercise retry-policy A retry policy
A worker calls a courier's API and gets back an HTTP status code (or `None` for a timeout). Write `next_step(status, attempt, max_attempts=5, base=2.0, cap=300.0, retry_after=None, rand=random.random)` returning one of:

- `("done", None)` for any 2xx status;
- `("dead", None)` for a status that won't improve with retries: any 4xx **except** 408 (request timeout) and 429 (too many requests);
- `("dead", None)` when `attempt` (1 for the first try) has reached `max_attempts`, whatever the error;
- otherwise `("retry", delay)`: for a timeout (`None`), 408, 429 or any 5xx. If `retry_after` (seconds) is given, the delay is `min(retry_after, cap)`; if not, use full jitter, `rand() * min(cap, base * 2 ** (attempt - 1))`.

`rand` returns a number in [0, 1); the tests pass their own.

@@starter
import random

def next_step(status, attempt, max_attempts=5, base=2.0, cap=300.0, retry_after=None, rand=random.random):
    return ("retry", base)

@@solution
import random

def next_step(status, attempt, max_attempts=5, base=2.0, cap=300.0, retry_after=None, rand=random.random):
    if status is not None and 200 <= status < 300:
        return ("done", None)
    if status is not None and 400 <= status < 500 and status not in (408, 429):
        return ("dead", None)
    if attempt >= max_attempts:
        return ("dead", None)
    if retry_after is not None:
        return ("retry", min(retry_after, cap))
    return ("retry", rand() * min(cap, base * 2 ** (attempt - 1)))

@@tests
import math

def test_success():
    """Any 2xx is done, even on the last attempt"""
    assert next_step(200, 1) == ("done", None)
    assert next_step(204, 5) == ("done", None)

def test_permanent_errors():
    """400, 401, 404 and 422 are dead at once; 408 and 429 are not"""
    for status in [400, 401, 404, 422]:
        assert next_step(status, 1) == ("dead", None), status
    assert next_step(408, 1, rand=lambda: 0.5)[0] == "retry"
    assert next_step(429, 1, rand=lambda: 0.5)[0] == "retry"

def test_transient_errors_retry_with_full_jitter():
    """Timeouts and 5xx retry after rand() * min(cap, base * 2**(attempt - 1))"""
    assert next_step(None, 1, rand=lambda: 0.5) == ("retry", 1.0)
    assert next_step(503, 3, rand=lambda: 0.5) == ("retry", 4.0)
    assert next_step(500, 4, rand=lambda: 0.999)[1] < 16
    step, delay = next_step(502, 2, rand=lambda: 0.0)
    assert step == "retry" and delay == 0.0, "full jitter can retry immediately"

def test_cap():
    """The ceiling stops growing at cap"""
    assert math.isclose(next_step(503, 30, max_attempts=50, rand=lambda: 0.5)[1], 150.0)

def test_attempts_run_out():
    """The fifth failed attempt is the last when max_attempts is 5"""
    assert next_step(503, 4, rand=lambda: 0.5)[0] == "retry"
    assert next_step(503, 5, rand=lambda: 0.5) == ("dead", None)
    assert next_step(None, 2, max_attempts=2) == ("dead", None)

def test_retry_after():
    """A Retry-After value is used as the delay, capped"""
    assert next_step(429, 1, retry_after=30, rand=lambda: 0.0) == ("retry", 30)
    assert next_step(503, 1, retry_after=3600, rand=lambda: 0.0) == ("retry", 300.0)

def test_randomness_is_used():
    """Different random numbers give different delays"""
    assert next_step(503, 3, rand=lambda: 0.1)[1] != next_step(503, 3, rand=lambda: 0.9)[1]

@@hint
Check in this order: success, permanent 4xx, out of attempts, `Retry-After`, then full jitter.

@@hint
The ceiling is `min(cap, base * 2 ** (attempt - 1))`, and the delay is `rand()` times that.
:::

:::exercise idempotent-consumer An event handler that's safe to run twice
A wallet service receives `topup.completed` events from a queue with at-least-once delivery. Each event is a dict like `{"id": "evt_1", "wallet": 7, "amount_pence": 2000}`. The tables are:

- `wallets(id INTEGER PRIMARY KEY, balance_pence INTEGER NOT NULL)`
- `processed_events(event_id TEXT PRIMARY KEY)`

Write `handle_topup(conn, event)` that credits the wallet **once per event id**, and returns `True` if this call applied it or `False` if the event had already been applied. If the wallet doesn't exist, raise `LookupError`, and leave **no trace** of the event, so that a retry after the wallet is created does apply it. The record of the event and the credit must be one transaction.

@@starter
def handle_topup(conn, event):
    conn.execute("UPDATE wallets SET balance_pence = balance_pence + ? WHERE id = ?", (event["amount_pence"], event["wallet"]))
    conn.commit()
    return True

@@solution
def handle_topup(conn, event):
    with conn:
        new = conn.execute("INSERT INTO processed_events (event_id) VALUES (?) ON CONFLICT DO NOTHING RETURNING event_id",
                           (event["id"],)).fetchone()
        if new is None:
            return False
        changed = conn.execute("UPDATE wallets SET balance_pence = balance_pence + ? WHERE id = ?",
                               (event["amount_pence"], event["wallet"])).rowcount
        if changed == 0:
            raise LookupError(f"no wallet {event['wallet']}")
    return True

@@tests
import sqlite3

def _db():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""CREATE TABLE wallets (id INTEGER PRIMARY KEY, balance_pence INTEGER NOT NULL);
                          CREATE TABLE processed_events (event_id TEXT PRIMARY KEY);
                          INSERT INTO wallets VALUES (7, 500), (8, 0);""")
    return conn

def _balance(conn, wallet):
    return conn.execute("SELECT balance_pence FROM wallets WHERE id = ?", (wallet,)).fetchone()[0]

def test_applies_once():
    """Delivered three times, credited once"""
    conn = _db()
    event = {"id": "evt_1", "wallet": 7, "amount_pence": 2000}
    results = [handle_topup(conn, event) for _ in range(3)]
    assert results == [True, False, False], results
    assert _balance(conn, 7) == 2500

def test_different_events_both_apply():
    """Two events with the same amount are two top-ups"""
    conn = _db()
    handle_topup(conn, {"id": "evt_1", "wallet": 8, "amount_pence": 1000})
    handle_topup(conn, {"id": "evt_2", "wallet": 8, "amount_pence": 1000})
    assert _balance(conn, 8) == 2000

def test_missing_wallet_leaves_no_trace():
    """An unknown wallet raises LookupError, and the event can be applied once the wallet exists"""
    conn = _db()
    event = {"id": "evt_9", "wallet": 99, "amount_pence": 700}
    try:
        handle_topup(conn, event)
    except LookupError:
        pass
    else:
        raise AssertionError("expected LookupError for wallet 99")
    seen = conn.execute("SELECT COUNT(*) FROM processed_events WHERE event_id = 'evt_9'").fetchone()[0]
    assert seen == 0, "the event was recorded as processed even though nothing was credited"
    with conn:
        conn.execute("INSERT INTO wallets VALUES (99, 0)")
    assert handle_topup(conn, event) is True
    assert _balance(conn, 99) == 700

def test_crash_between_steps_rolls_back():
    """If the credit fails half-way, the event isn't marked processed"""
    conn = _db()
    conn.execute("CREATE TRIGGER no_big_topups BEFORE UPDATE ON wallets WHEN NEW.balance_pence > 1000000 BEGIN SELECT RAISE(ABORT, 'limit'); END")
    conn.commit()
    try:
        handle_topup(conn, {"id": "evt_big", "wallet": 7, "amount_pence": 5_000_000})
    except sqlite3.IntegrityError:
        pass
    assert conn.execute("SELECT COUNT(*) FROM processed_events").fetchone()[0] == 0
    assert _balance(conn, 7) == 500

@@hint
`with conn:` makes everything inside one transaction, committed at the end or rolled back if an exception escapes.

@@hint
Insert the event id first with `ON CONFLICT DO NOTHING RETURNING event_id`: no row back means a duplicate. Then update the wallet, and raise `LookupError` if `rowcount` is 0, inside the `with` block so the insert is rolled back too.
:::

:::exercise accepted-polling 202 Accepted and a status endpoint
A clinic's booking system exports a month of appointments for its accountants, which takes minutes. The starter has a `jobs` table and a `worker_step()` that does the work. Build `app` with:

- `POST /exports?month=2026-10` → **202**, a `Location` header of `/jobs/<id>`, and body `{"job_id": <id>, "status": "queued"}`. If the request has an `Idempotency-Key` header that was used before, return the **same** job (still 202) instead of creating a new one.
- `GET /jobs/{job_id}` → **200** with `{"job_id", "status", "result"}`, where `result` is the stored JSON result (or `None`), plus a `Retry-After: 5` header while the status is `queued` or `running`; **404** for an unknown id.

Store the key in the `idempotency_key` column (it's `UNIQUE`).

@@starter
import json
import sqlite3

from fastapi import FastAPI, Header, HTTPException, Response

conn = sqlite3.connect(":memory:")
conn.execute("""CREATE TABLE jobs (id INTEGER PRIMARY KEY, month TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
                result TEXT, idempotency_key TEXT UNIQUE)""")

def worker_step():
    with conn:
        for job_id, month in conn.execute("SELECT id, month FROM jobs WHERE status = 'queued'").fetchall():
            conn.execute("UPDATE jobs SET status = 'done', result = ? WHERE id = ?",
                         (json.dumps({"file": f"/files/appointments-{month}.csv", "rows": 1284}), job_id))

app = FastAPI()

@@solution
import json
import sqlite3

from fastapi import FastAPI, Header, HTTPException, Response

conn = sqlite3.connect(":memory:")
conn.execute("""CREATE TABLE jobs (id INTEGER PRIMARY KEY, month TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
                result TEXT, idempotency_key TEXT UNIQUE)""")

def worker_step():
    with conn:
        for job_id, month in conn.execute("SELECT id, month FROM jobs WHERE status = 'queued'").fetchall():
            conn.execute("UPDATE jobs SET status = 'done', result = ? WHERE id = ?",
                         (json.dumps({"file": f"/files/appointments-{month}.csv", "rows": 1284}), job_id))

app = FastAPI()

@app.post("/exports", status_code=202)
async def create_export(month: str, response: Response, idempotency_key: str | None = Header(default=None)):
    with conn:
        row = conn.execute("""INSERT INTO jobs (month, idempotency_key) VALUES (?, ?)
                              ON CONFLICT (idempotency_key) DO NOTHING RETURNING id, status""",
                           (month, idempotency_key)).fetchone()
        if row is None:
            row = conn.execute("SELECT id, status FROM jobs WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
    response.headers["Location"] = f"/jobs/{row[0]}"
    return {"job_id": row[0], "status": row[1]}

@app.get("/jobs/{job_id}")
async def job_status(job_id: int, response: Response):
    row = conn.execute("SELECT status, result FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="No such job")
    if row[0] in ("queued", "running"):
        response.headers["Retry-After"] = "5"
    return {"job_id": job_id, "status": row[0], "result": json.loads(row[1]) if row[1] else None}

@@tests
import httpx

def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

async def test_accepted_with_location():
    """POST returns 202, a Location header and the job id"""
    async with _client() as c:
        r = await c.post("/exports", params={"month": "2026-10"})
    assert r.status_code == 202, f"expected 202, got {r.status_code}"
    body = r.json()
    assert body["status"] == "queued" and isinstance(body["job_id"], int)
    assert r.headers.get("location") == f"/jobs/{body['job_id']}"

async def test_poll_until_done():
    """Status is queued with Retry-After, then done with the result and no Retry-After"""
    async with _client() as c:
        job = (await c.post("/exports", params={"month": "2026-09"})).json()
        first = await c.get(f"/jobs/{job['job_id']}")
        assert first.status_code == 200 and first.json()["status"] == "queued"
        assert first.headers.get("retry-after") == "5"
        worker_step()
        done = await c.get(f"/jobs/{job['job_id']}")
    assert done.json() == {"job_id": job["job_id"], "status": "done",
                           "result": {"file": "/files/appointments-2026-09.csv", "rows": 1284}}
    assert "retry-after" not in done.headers

async def test_idempotency_key():
    """The same key returns the same job; another key or no key makes a new one"""
    async with _client() as c:
        a = (await c.post("/exports", params={"month": "2026-08"}, headers={"Idempotency-Key": "k-77"})).json()
        b = await c.post("/exports", params={"month": "2026-08"}, headers={"Idempotency-Key": "k-77"})
        other = (await c.post("/exports", params={"month": "2026-08"}, headers={"Idempotency-Key": "k-78"})).json()
        none1 = (await c.post("/exports", params={"month": "2026-08"})).json()
        none2 = (await c.post("/exports", params={"month": "2026-08"})).json()
    assert b.status_code == 202 and b.json()["job_id"] == a["job_id"]
    assert other["job_id"] != a["job_id"]
    assert none1["job_id"] != none2["job_id"], "requests without a key are separate jobs"

async def test_unknown_job():
    """An unknown id is a 404"""
    async with _client() as c:
        assert (await c.get("/jobs/987654")).status_code == 404

@@hint
`idempotency_key: str | None = Header(default=None)` reads the `Idempotency-Key` header. Several `NULL`s don't clash in a `UNIQUE` column, so requests without a key insert normally.

@@hint
Use `INSERT ... ON CONFLICT (idempotency_key) DO NOTHING RETURNING id, status`; if nothing comes back, select the existing job by its key. Set headers on the injected `response`.
:::

:::quiz jobs-quiz Check your judgement
? An endpoint saves an order, commits, then calls `send_confirmation.delay(order_id)` on a Celery queue in Redis. Occasionally customers get no confirmation. What's the most likely cause, and the fix?
- [ ] Redis lost the message; switch to RabbitMQ
- [x] The process died, or Redis was unreachable, between the commit and the enqueue; write the job to an outbox table in the same transaction and relay it
- [ ] The task ran too early; add a delay
- [ ] Celery is at-most-once; set `acks_late`
> It's the dual-write problem. `acks_late` helps with crashes inside the worker, not with a message that was never sent.

? Your queue redelivers a job if the worker dies. The job charges a customer's saved card through a payment API. What must be true?
- [ ] Nothing: the queue guarantees exactly once
- [x] The job passes an idempotency key derived from the job (not a fresh random one) to the payment API, and records the result
- [ ] The job checks whether the customer was charged today
- [ ] The worker acknowledges the job before charging
> Acknowledging first would turn a crash into a lost charge. A stable key lets the provider recognise the retry; a "charged today" check races and blocks genuine repeat purchases.

? A webhook endpoint parses the JSON into a Pydantic model, then verifies the signature over `model.model_dump_json()`. Genuine webhooks fail verification. Why?
- [ ] The secret is wrong
- [x] The signature covers the exact raw bytes; re-serialising changes spacing, key order or number formatting
- [ ] Pydantic strips the signature header
- [ ] HMAC can't be used with JSON
> Read `await request.body()`, verify those bytes, and only then parse them.

? A partner's API is down. 2,000 of your jobs are retrying it with a fixed 30-second delay. It comes back up and immediately falls over again. What helps most?
- [ ] Retry more often, so jobs finish sooner
- [x] Exponential backoff with jitter, and a cap on attempts with dead letters
- [ ] Retry forever, so nothing is lost
- [ ] Use more workers
> Fixed delays make every job retry in the same instant, again and again. Jitter spreads them out, so the partner recovers.

? Three API replicas each run a scheduler that enqueues the 07:00 overdue-invoice reminders. What's the most robust way to make sure customers get one email a day?
- [ ] Run the scheduler only on the replica whose hostname ends in 1
- [x] Give each day's job a unique key (or run one scheduler), and make the job send only reminders not already sent today
- [ ] Add a random delay to each scheduler
- [ ] Schedule it at 07:00 local time instead
> Hostnames change, and delays only make duplicates rarer. A unique key per day collapses duplicate jobs, and an idempotent job copes with any that slip through.

? A user asks for an export that takes 10 minutes. Which design is right?
- [ ] Keep the request open for 10 minutes
- [ ] Return 200 with an empty body, and email the file
- [x] Return 202 with a `Location` of a status resource, let the client poll it (with `Retry-After`), and accept an idempotency key on the `POST`
- [ ] Return 201 Created with the file's future URL
> Long requests hit proxy and client timeouts. 202 says "accepted, not done", and the status resource tells the client when it's ready.
:::

## What's next

Polling is one way for a client to find out when a job finishes. [WebSockets and streaming](/learn/backend/websockets-and-streaming) pushes updates the moment they happen: live delivery tracking, dashboards, and the token-by-token replies of a language model.
