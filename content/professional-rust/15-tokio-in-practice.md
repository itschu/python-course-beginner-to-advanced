---
title: Tokio in practice
summary: Runtime flavours, spawn and JoinSet, timeouts and select!, cancellation safety, mpsc, oneshot, broadcast and watch channels, which mutex to use, spawn_blocking, graceful shutdown, tracing, and testing with a paused clock.
minutes: 85
kind: lesson
language: rust
crates: true
---

[Async Rust under the hood](/learn/professional-rust/async-under-the-hood) built an executor from scratch to show what a future is. In real services you use [Tokio](https://tokio.rs/), the runtime behind axum, sqlx, tonic, reqwest and most networked Rust. This lesson is about using it well: the parts that are easy to get wrong are rarely the syntax, and usually timeouts, cancellation, shared state and shutdown.

Here's the problem that runs through the lesson. A freight marketplace shows shippers a price for moving a pallet. For each request it asks several carriers' APIs for a quote. Most answer in 100 ms; one sometimes takes 30 seconds; one occasionally returns nonsense. The page must answer within half a second with whatever quotes it has, the service must not fall over when a carrier misbehaves, and deploying a new version mustn't cut off requests half-way through.

Every cell here runs on the Rust Playground, which has Tokio. Several use Tokio's **paused clock** (`start_paused = true`): time stands still until every task is waiting, then jumps straight to the next timer. Sleeps cost nothing, and the timings printed are exact, which makes them good for teaching and, as you'll see, for tests.

## The runtime

`#[tokio::main]` is shorthand for building a runtime and running your `async fn main` on it. There are two flavours:

- **multi-thread** (the default for `#[tokio::main]`): a pool of worker threads, one per CPU core, with work stealing. Tasks can move between threads, so they must be `Send`. Use it for servers.
- **current-thread** (`#[tokio::main(flavor = "current_thread")]`, and the default for `#[tokio::test]`): everything runs on the thread that called it. Cheaper to start, no `Send` needed for local futures, ideal for command-line tools and tests.

You can also build one by hand, which is what the macro does for you:

```rust crates
use std::time::Duration;
use tokio::runtime::Builder;

fn main() {
    let rt = Builder::new_current_thread().enable_all().build().unwrap();
    let answer = rt.block_on(async {
        tokio::time::sleep(Duration::from_millis(10)).await;
        42
    });
    println!("current-thread runtime returned {answer}");

    let rt = Builder::new_multi_thread().worker_threads(2).enable_all().build().unwrap();
    let total: u64 = rt.block_on(async {
        let handles: Vec<_> = (1..=4u64).map(|i| tokio::spawn(async move { i * 10 })).collect();
        let mut total = 0;
        for handle in handles {
            total += handle.await.unwrap();
        }
        total
    });
    println!("multi-thread runtime summed {total}");
}
```

`enable_all()` turns on the timer and the I/O driver; forget it and the first `sleep` panics with a message saying so. Build the runtime once, near the top of the program. Creating a runtime inside async code, or calling `block_on` from inside a runtime, panics.

## Concurrency: join!, spawn and JoinSet

Asking three carriers one after another takes the sum of their times. Asking them **concurrently** takes the longest:

```rust crates
use std::time::Duration;
use tokio::time::{sleep, Instant};

async fn quote(carrier: &str, delay_ms: u64, pence: u64) -> (String, u64) {
    sleep(Duration::from_millis(delay_ms)).await;    // stands in for an HTTP call
    (carrier.to_string(), pence)
}

#[tokio::main(flavor = "current_thread", start_paused = true)]
async fn main() {
    let start = Instant::now();
    let a = quote("Northline", 120, 8_400).await;
    let b = quote("Pallex", 300, 7_950).await;
    let c = quote("Swiftfreight", 180, 9_100).await;
    println!("one after another: {:?} in {} ms", [a.1, b.1, c.1], start.elapsed().as_millis());

    let start = Instant::now();
    let (a, b, c) = tokio::join!(quote("Northline", 120, 8_400), quote("Pallex", 300, 7_950), quote("Swiftfreight", 180, 9_100));
    println!("tokio::join!:      {:?} in {} ms", [a.1, b.1, c.1], start.elapsed().as_millis());
}
```

`join!` runs the futures concurrently **inside one task**: they take turns on one thread, which is perfect for waiting on I/O. `tokio::try_join!` does the same for futures returning `Result` and stops at the first error.

`tokio::spawn` creates a new **task**, which the runtime schedules independently and, on the multi-thread runtime, possibly in parallel on another core. Spawn when the work should outlive the current function, or to use several cores. For a variable number of tasks, collect them in a `JoinSet`:

```rust crates
use std::time::Duration;
use tokio::task::JoinSet;
use tokio::time::sleep;

#[tokio::main(flavor = "current_thread", start_paused = true)]
async fn main() {
    let carriers = vec![("Northline", 120u64), ("Pallex", 300), ("Faultyfreight", 50), ("Swiftfreight", 180)];
    let mut set = JoinSet::new();
    for (name, delay) in carriers {
        set.spawn(async move {
            sleep(Duration::from_millis(delay)).await;
            if name == "Faultyfreight" {
                panic!("{name}: unexpected response format");
            }
            (name, delay * 70)
        });
    }

    // join_next returns tasks in the order they finish.
    while let Some(result) = set.join_next().await {
        match result {
            Ok((name, pence)) => println!("{name}: {pence}p"),
            Err(e) if e.is_panic() => println!("a carrier task panicked; carrying on"),
            Err(e) => println!("task cancelled: {e}"),
        }
    }
}
```

Three things to notice:

- **`spawn` needs `Send + 'static`.** The task may run on another thread and outlive the function, so it must own everything it uses: hence `async move` and owned values. A borrowed `&str` from a local `String` won't compile; clone it or wrap shared data in an `Arc`.
- **A panic stays in its task.** The runtime catches it and `join_next` (or awaiting a `JoinHandle`) returns a `JoinError` with `is_panic()`. The panic message still goes to standard error.
- **Dropping a `JoinSet` aborts its tasks**, so a function that returns early can't leave stray work running. Dropping a plain `JoinHandle` does *not*: the task keeps running, detached. `JoinSet::join_all()` waits for everything and returns the results in spawn order.

## Timeouts and select!

Every call to something outside your process needs a deadline. `tokio::time::timeout` wraps any future:

```rust crates
use std::time::Duration;
use tokio::time::{sleep, timeout, Instant};

async fn slow_carrier() -> u64 {
    sleep(Duration::from_secs(30)).await;   // the carrier's API is having a bad day
    6_900
}

#[tokio::main(flavor = "current_thread", start_paused = true)]
async fn main() {
    let start = Instant::now();
    match timeout(Duration::from_millis(400), slow_carrier()).await {
        Ok(pence) => println!("quote: {pence}p"),
        Err(_elapsed) => println!("gave up after {} ms", start.elapsed().as_millis()),
    }

    // select! waits for whichever branch finishes first and drops the others.
    let start = Instant::now();
    tokio::select! {
        pence = slow_carrier() => println!("slow carrier answered {pence}p"),
        _ = sleep(Duration::from_millis(250)) => println!("deadline hit at {} ms; showing cached price", start.elapsed().as_millis()),
    }
}
```

How does a timeout stop the slow call? It **drops** the future. A future only makes progress when polled, so a dropped future simply never runs again: its `Drop` code runs, connections close, and that's the cancellation. There's no exception to catch, and no way for the future to refuse.

`select!` is the general form: wait on several futures, run the handler of the first to finish, and drop the rest. Add `biased;` as the first line to check branches in order rather than randomly (useful to prefer a shutdown signal over new work).

## Cancellation safety

Dropping a future half-way is safe for memory, but can lose **data**. A future is *cancellation safe* if dropping it before it finishes loses nothing. Tokio's documentation states this for each method, and the difference matters inside a `select!` loop, where the losing branches are dropped every time round.

Here a laboratory freezer's monitor sends temperature lines over a serial link, and the reader also has a 20 ms heartbeat. The second half of a line arrives 50 ms after the first:

```rust crates
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader, DuplexStream};
use tokio::time::sleep;

async fn freezer(mut port: DuplexStream) {
    port.write_all(b"TEMP -80.").await.unwrap();        // half a line...
    sleep(Duration::from_millis(50)).await;
    port.write_all(b"5\nTEMP -80.6\n").await.unwrap();  // ...the rest arrives 50 ms later
}

#[tokio::main(flavor = "current_thread", start_paused = true)]
async fn main() {
    // read_line is NOT cancel safe: a dropped call loses what it had read.
    let (port, ours) = tokio::io::duplex(64);           // an in-memory serial link
    let writer = tokio::spawn(freezer(port));
    let mut reader = BufReader::new(ours);
    let mut got = Vec::new();
    loop {
        let mut line = String::new();
        tokio::select! {
            n = reader.read_line(&mut line) => {
                if n.unwrap() == 0 { break; }
                got.push(line.trim_end().to_string());
            }
            _ = sleep(Duration::from_millis(20)) => {}  // heartbeat
        }
    }
    writer.await.unwrap();
    println!("read_line in select!: {got:?}");

    // Lines::next_line IS cancel safe: partial data waits inside `lines`.
    let (port, ours) = tokio::io::duplex(64);
    let writer = tokio::spawn(freezer(port));
    let mut lines = BufReader::new(ours).lines();
    let mut got = Vec::new();
    loop {
        tokio::select! {
            line = lines.next_line() => match line.unwrap() {
                Some(line) => got.push(line),
                None => break,
            },
            _ = sleep(Duration::from_millis(20)) => {}
        }
    }
    writer.await.unwrap();
    println!("next_line in select!: {got:?}");
}
```

The first loop reported a temperature of `5`: the heartbeat dropped `read_line` while it held `TEMP -80.`, and those bytes were gone. Code like this passes every test where data arrives in whole lines, then corrupts readings in production.

Rules of thumb, all from Tokio's documentation:

- **Cancel safe:** `mpsc::Receiver::recv`, `broadcast::Receiver::recv`, `watch::Receiver::changed`, `TcpListener::accept`, `AsyncReadExt::read` into a buffer, `Lines::next_line`, `sleep`.
- **Not cancel safe:** `read_line`, `read_exact`, `read_to_end`, `write_all`, and `Mutex::lock` (you lose your place in the queue). `mpsc::Sender::send` loses the message if cancelled; `reserve()` first, then send with the permit.
- **Or don't recreate the future.** Create it once outside the loop, `tokio::pin!` it, and `select!` on `&mut fut`: the same future is polled again next time instead of being dropped.

## Channels: four shapes

Tokio has four channel types, each for one communication shape:

| Channel | Shape | Typical use |
| --- | --- | --- |
| `mpsc` | many senders, one receiver, bounded | a queue of jobs or commands |
| `oneshot` | one value, once | the reply to one request |
| `broadcast` | many senders, many receivers, every receiver gets every message | events: price changes, chat messages |
| `watch` | many receivers see the **latest** value only | configuration, health, a shutdown flag |

`mpsc` and `oneshot` together give you the **actor** pattern: one task owns some state, and everyone else sends it commands with a `oneshot::Sender` for the answer. No locks, because only the actor touches the state, and every command is handled in order:

```rust crates
use std::collections::HashMap;
use tokio::sync::{mpsc, oneshot};

enum Command {
    Book { room: u32, guest: String, reply: oneshot::Sender<Result<(), String>> },
    Occupied { reply: oneshot::Sender<usize> },
}

async fn hotel(mut commands: mpsc::Receiver<Command>) {
    let mut rooms: HashMap<u32, String> = HashMap::new();   // owned by this task alone
    while let Some(command) = commands.recv().await {
        match command {
            Command::Book { room, guest, reply } => {
                let result = match rooms.get(&room) {
                    Some(current) => Err(format!("room {room} is taken by {current}")),
                    None => {
                        rooms.insert(room, guest);
                        Ok(())
                    }
                };
                let _ = reply.send(result);                 // the caller may have given up; that's fine
            }
            Command::Occupied { reply } => {
                let _ = reply.send(rooms.len());
            }
        }
    }
    // The loop ends when every Sender has been dropped.
}

#[tokio::main]
async fn main() {
    let (tx, rx) = mpsc::channel(32);
    let actor = tokio::spawn(hotel(rx));

    let mut bookings = Vec::new();
    for guest in ["Okafor", "Lindqvist", "Tanaka"] {
        let tx = tx.clone();
        bookings.push(tokio::spawn(async move {
            let (reply, answer) = oneshot::channel();
            tx.send(Command::Book { room: 101, guest: guest.to_string(), reply }).await.unwrap();
            answer.await.unwrap()
        }));
    }
    let mut ok = 0;
    for booking in bookings {
        if booking.await.unwrap().is_ok() {
            ok += 1;
        }
    }

    let (reply, answer) = oneshot::channel();
    tx.send(Command::Occupied { reply }).await.unwrap();
    println!("{ok} of 3 guests got room 101; rooms occupied: {}", answer.await.unwrap());
    drop(tx);
    actor.await.unwrap();
}
```

`broadcast` and `watch` look similar but behave differently when a receiver is slow:

```rust crates
use tokio::sync::{broadcast, watch};

#[tokio::main(flavor = "current_thread")]
async fn main() {
    // broadcast: every receiver gets every message, from a buffer of fixed size.
    let (tx, mut slow) = broadcast::channel::<u32>(2);
    for price in [100, 101, 102, 103] {
        tx.send(price).unwrap();
    }
    println!("{:?}", slow.recv().await);   // the receiver fell behind
    println!("{:?}", slow.recv().await);   // and continues from the oldest message still kept

    // watch: receivers only ever see the latest value.
    let (config_tx, mut config_rx) = watch::channel("rate_limit=100");
    config_tx.send("rate_limit=80").unwrap();
    config_tx.send("rate_limit=50").unwrap();
    config_rx.changed().await.unwrap();
    println!("config now {}", *config_rx.borrow_and_update());
}
```

A lagging `broadcast` receiver gets `RecvError::Lagged(n)` telling it how many messages it missed, then carries on. Decide what that means for you: for prices, skip to the latest; for an audit log, `broadcast` is the wrong tool. `watch` never lags because it only keeps one value, which is exactly right for "what is the configuration now?" or "are we shutting down?".

## Shared state: which mutex?

[Async Rust under the hood](/learn/professional-rust/async-under-the-hood) warned about holding a lock across `.await`. The fix is not "always use Tokio's mutex". Tokio's own documentation says: *"Contrary to popular belief, it is ok and often preferred to use the ordinary `Mutex` from the standard library in asynchronous code."* The async mutex can be held across an `.await`, but it costs more, and its main use is guarding an I/O resource such as a single database connection.

In order of preference:

1. **A `std::sync::Mutex`, locked only inside non-async methods**, so a guard can never be alive at an `.await`. Wrap it in a small type, as below.
2. **A task that owns the data** (the actor above), when operations involve I/O or must happen in order.
3. **`tokio::sync::Mutex`**, when you really must hold the lock across an `.await`.

```rust crates
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;

/// A count of failed sign-ins per account, shared by every request handler.
#[derive(Clone, Default)]
struct FailedLogins {
    counts: Arc<Mutex<HashMap<String, u32>>>,
}

impl FailedLogins {
    // Not async: the guard lives only inside these few lines.
    fn record(&self, account: &str) -> u32 {
        let mut counts = self.counts.lock().unwrap();
        let n = counts.entry(account.to_string()).or_insert(0);
        *n += 1;
        *n
    }
}

async fn handle_bad_password(failed: FailedLogins, account: &'static str) -> bool {
    let attempts = failed.record(account);                    // lock, update, unlock
    tokio::time::sleep(Duration::from_millis(5)).await;       // slow path: no lock is held here
    attempts >= 3                                             // lock the account?
}

#[tokio::main]
async fn main() {
    let failed = FailedLogins::default();
    let mut locked = Vec::new();
    for _ in 0..4 {
        locked.push(tokio::spawn(handle_bad_password(failed.clone(), "j.mensah")));
    }
    let mut results = Vec::new();
    for handle in locked {
        results.push(handle.await.unwrap());
    }
    println!("requests that locked the account: {}", results.iter().filter(|&&lock| lock).count());
}
```

If you do hold a `std::sync::MutexGuard` across an `.await` in a spawned task, the compiler usually stops you, because the guard isn't `Send` and the task might resume on another thread:

```rust crates expect-error
use std::sync::{Arc, Mutex};
use std::time::Duration;

#[tokio::main]
async fn main() {
    let total = Arc::new(Mutex::new(0u64));
    let shared = Arc::clone(&total);
    tokio::spawn(async move {
        let mut guard = shared.lock().unwrap();
        tokio::time::sleep(Duration::from_millis(10)).await;   // guard still alive here
        *guard += 1;
    })
    .await
    .unwrap();
}
```

The error is "future cannot be sent between threads safely", pointing at the `.await` where the guard is held. Don't reach for the async mutex to silence it: move the `.await` out of the locked region.

## Blocking work: spawn_blocking

A Tokio worker thread runs many tasks by switching between them at `.await` points. Code that doesn't reach an `.await` for a long time (a CPU-heavy calculation, a synchronous file or database call, `std::thread::sleep`) stops every other task on that thread. Tokio's guidance is to keep the time between `.await`s short (tens to hundreds of microseconds). Here a heartbeat task tries to tick every 10 ms while the service does 200 ms of blocking work:

```rust crates
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::Arc;
use std::time::Duration;

fn blocking_work() {
    std::thread::sleep(Duration::from_millis(200));   // stands in for compressing a file, a sync DB driver...
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let ticks = Arc::new(AtomicU32::new(0));
    let t = ticks.clone();
    let heartbeat = tokio::spawn(async move {
        loop {
            tokio::time::sleep(Duration::from_millis(10)).await;
            t.fetch_add(1, Ordering::Relaxed);
        }
    });
    tokio::task::yield_now().await;                    // let the heartbeat start

    let before = ticks.load(Ordering::Relaxed);
    blocking_work();                                   // on the runtime's only thread
    let during_blocking = ticks.load(Ordering::Relaxed) - before;

    let before = ticks.load(Ordering::Relaxed);
    tokio::task::spawn_blocking(blocking_work).await.unwrap();   // on Tokio's blocking pool
    let during_spawn_blocking = ticks.load(Ordering::Relaxed) - before;

    heartbeat.abort();
    println!("heartbeats while blocking the runtime: {during_blocking}");
    println!("heartbeat kept running during spawn_blocking: {}", during_spawn_blocking > 5);
}
```

`spawn_blocking` runs a closure on a separate pool of threads meant for blocking work (up to 512 by default) and gives you a future for the result. Use it for:

- synchronous libraries: file compression, image resizing, a blocking database driver, password hashing;
- CPU-heavy steps such as running an ML model on one request (Phase 12's [Serving models in production](/learn/rust-for-ml/serving-models-in-production) does exactly this).

For large CPU-bound batches, hand the work to rayon (inside `spawn_blocking`, or with a `oneshot` for the answer) rather than starting hundreds of blocking threads. And a `spawn_blocking` closure can't be cancelled once it starts: a timeout around it stops *waiting*, not the work.

## Limiting concurrency with a Semaphore

Carriers rate-limit their APIs. If 2,000 shippers ask for quotes at once, you mustn't open 2,000 connections to one carrier. A `Semaphore` holds a number of permits; each call takes one and returns it when the permit is dropped:

```rust crates
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::Semaphore;
use tokio::task::JoinSet;

#[tokio::main(flavor = "current_thread", start_paused = true)]
async fn main() {
    let carrier_limit = Arc::new(Semaphore::new(5));   // the carrier allows 5 calls at once
    let in_flight = Arc::new(AtomicUsize::new(0));
    let peak = Arc::new(AtomicUsize::new(0));

    let mut calls = JoinSet::new();
    for _ in 0..40 {
        let (limit, in_flight, peak) = (carrier_limit.clone(), in_flight.clone(), peak.clone());
        calls.spawn(async move {
            let _permit = limit.acquire_owned().await.unwrap();   // waits while 5 are in flight
            let now = in_flight.fetch_add(1, Ordering::SeqCst) + 1;
            peak.fetch_max(now, Ordering::SeqCst);
            tokio::time::sleep(Duration::from_millis(100)).await;
            in_flight.fetch_sub(1, Ordering::SeqCst);
        });                                                       // permit returned here
    }
    let start = tokio::time::Instant::now();
    calls.join_all().await;
    println!("40 calls, at most {} at once, {} ms", peak.load(Ordering::SeqCst), start.elapsed().as_millis());
}
```

## Graceful shutdown

When a new version deploys, the orchestrator (Kubernetes, systemd, a container platform) sends the old process `SIGTERM` and kills it a few seconds later. A graceful shutdown in that window means: stop taking new work, finish the work in hand, flush logs, exit. The usual shape:

1. One `watch` channel (or `tokio_util::sync::CancellationToken`, from the `tokio-util` crate) that every long-running task listens to.
2. Each task checks it **between** units of work, in a `select!` that prefers it with `biased;`.
3. Main waits for the signal, flips the flag, and waits for the tasks with a deadline.

```rust crates
use std::time::Duration;
use tokio::sync::{mpsc, watch};
use tokio::task::JoinSet;
use tokio::time::{sleep, timeout, Instant};

/// Resolves once shutdown has started (at once, if it already has).
async fn stopping(stop: &mut watch::Receiver<bool>) {
    let _ = stop.wait_for(|stopping| *stopping).await;   // drop the watch::Ref here: it holds a read lock
}

/// Prints shipping labels until the queue closes or shutdown starts.
async fn label_printer(id: u32, mut jobs: mpsc::Receiver<u32>, mut stop: watch::Receiver<bool>) -> (u32, Vec<u32>) {
    let mut printed = Vec::new();
    loop {
        tokio::select! {
            biased;
            _ = stopping(&mut stop) => break,                   // checked first, but only between jobs
            job = jobs.recv() => match job {
                Some(order) => {
                    sleep(Duration::from_millis(40)).await;    // printing: in the handler, so never cut short
                    printed.push(order);
                }
                None => break,
            },
        }
    }
    (id, printed)
}

#[tokio::main(flavor = "current_thread", start_paused = true)]
async fn main() {
    let (stop_tx, stop_rx) = watch::channel(false);
    let mut printers = JoinSet::new();
    let mut queues = Vec::new();
    for id in 1..=2 {
        let (tx, rx) = mpsc::channel(16);
        queues.push(tx);
        printers.spawn(label_printer(id, rx, stop_rx.clone()));
    }
    for order in 1000..1010u32 {
        queues[(order % 2) as usize].send(order).await.unwrap();
    }

    sleep(Duration::from_millis(100)).await;     // in a real service: wait for Ctrl-C or SIGTERM
    let start = Instant::now();
    stop_tx.send(true).unwrap();

    match timeout(Duration::from_secs(10), printers.join_all()).await {
        Ok(mut finished) => {
            finished.sort();
            for (id, printed) in finished {
                println!("printer {id} printed {printed:?}");
            }
            println!("shutdown took {} ms: the labels being printed were finished", start.elapsed().as_millis());
        }
        Err(_) => println!("grace period over: the JoinSet is dropped, which aborts what's left"),
    }
}
```

The labels still queued when shutdown started weren't printed. That's acceptable only if the queue is durable (a database table or a message broker, as in [Background jobs and webhooks](/learn/backend/background-jobs-and-webhooks)) so the next instance picks them up. An in-memory queue loses them, which is one reason production services keep work that matters somewhere other than process memory.

## Observability with tracing

`println!` doesn't tell you which request a line belongs to once a thousand requests interleave. The [`tracing`](https://docs.rs/tracing) crate records **events** (like log lines) inside **spans** (a unit of work with fields, such as one request), and a subscriber decides where they go: text for development, JSON for a log platform, OpenTelemetry for distributed traces:

```rust crates
use tracing::{info, instrument, warn};

#[instrument(skip(items), fields(items = items.len()))]
async fn price_shipment(shipment_id: u32, items: &[u64]) -> Option<u64> {
    let weight_kg: u64 = items.iter().sum();
    if weight_kg > 1_000 {
        warn!(weight_kg, "too heavy for one pallet");
        return None;
    }
    let pence = 2_500 + weight_kg * 12;
    info!(pence, "priced");
    Some(pence)
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    tracing_subscriber::fmt().without_time().with_target(false).with_ansi(false).init();
    price_shipment(5521, &[120, 80, 40]).await;
    price_shipment(5522, &[900, 300]).await;
}
```

`#[instrument]` opens a span named after the function, recording its arguments as fields (`skip` leaves out large or secret ones; `fields` adds your own). Every event inside carries the span's context, even when tasks interleave. In production you'd write `tracing_subscriber::fmt().json()` and filter with `RUST_LOG=info,my_service=debug` through an `EnvFilter`. Two rules: in async code, use `#[instrument]` or `.instrument(span)` rather than holding `span.enter()` across an `.await`, and never record secrets (tokens, passwords, card numbers) as fields. [Observability](/learn/backend/observability) in Phase 8 covers what to log and measure; the ideas carry over directly.

## Testing async code with a paused clock

`#[tokio::test]` runs an async test on a current-thread runtime. With `start_paused = true`, timers complete instantly in virtual time, so a test of a 30-second retry policy runs in microseconds and checks the timing **exactly**:

```rust static
#[tokio::test(start_paused = true)]
async fn retries_three_times_with_backoff() {
    let start = tokio::time::Instant::now();
    let result = fetch_with_retry(&flaky_carrier).await;
    assert!(result.is_ok());
    assert_eq!(start.elapsed(), Duration::from_millis(100 + 200 + 400));   // exact, not "about"
}
```

`tokio::time::advance(d)` moves the paused clock forward by hand, for tests that need to stop half-way through. Use `tokio::time::Instant` (not `std::time::Instant`) in code you want to test this way, because only Tokio's clock is paused. The exercises below are tested like this.

## Common mistakes

- **Blocking in async code**: `std::thread::sleep`, synchronous file or network calls, long loops. Use Tokio's async versions or `spawn_blocking`.
- **No timeout on an outside call.** One hung dependency then holds a task, a connection and its memory forever.
- **Detached tasks.** `tokio::spawn` without keeping the handle means errors and panics vanish, and shutdown can't wait for them. Keep handles in a `JoinSet`.
- **Non-cancel-safe futures in a `select!` loop**, losing data when another branch wins.
- **Unbounded channels** (`mpsc::unbounded_channel`) between fast producers and slow consumers: the same memory problem as in [Locks, atomics and worker pools](/learn/professional-rust/locks-atomics-and-worker-pools).
- **"Fixing" a `Send` error with `tokio::sync::Mutex`** when the real fix is to drop the std guard before the `.await`.
- **Creating a runtime per request**, or calling `block_on` inside async code. Build one runtime in `main`.

## How it's done at work

A typical Tokio service has `#[tokio::main]` in `main.rs`, a `tracing_subscriber` set up first, configuration read once and shared through an `Arc` (or a `watch` if it can change), every outbound client call wrapped in a timeout, background workers in a `JoinSet` or behind a `CancellationToken`, and a shutdown sequence on `tokio::signal::ctrl_c()` plus `SIGTERM`:

```rust static
let mut sigterm = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
tokio::select! {
    _ = tokio::signal::ctrl_c() => {}
    _ = sigterm.recv() => {}
}
stop_tx.send(true)?;
```

Reviewers look for: a timeout on every outbound call; bounded channels; no `std::thread::sleep` or blocking I/O in async functions; locks never held across `.await`; every spawned task's result looked at; and a tested shutdown path. `tokio-console` shows live tasks and how long they've gone without yielding, which finds blocking code quickly.

## Practice

:::exercise prust-tokio-quotes Quotes within a deadline
The freight marketplace must answer within a budget. `ask(&Carrier)` (provided) simulates one carrier's API: it waits `delay_ms`, then returns a price or an error.

Write `collect_quotes(carriers: Vec<Carrier>, budget: Duration) -> Vec<(&'static str, Quote)>`:

- ask every carrier **concurrently** (a `JoinSet` of spawned tasks is one way);
- wrap each call in `tokio::time::timeout(budget, ...)`: a carrier that takes longer gives `Quote::TimedOut`;
- a carrier error gives `Quote::Failed(message)`; a price gives `Quote::Price(pence)`;
- return one entry per carrier, sorted by carrier name.

The tests use a paused clock, so they also check that the whole call takes no longer than the budget.

@@starter
use std::time::Duration;
use tokio::task::JoinSet;
use tokio::time::{sleep, timeout};

struct Carrier {
    name: &'static str,
    delay_ms: u64,
    price_pence: Option<u64>,
}

#[derive(Debug, PartialEq)]
enum Quote {
    Price(u64),
    Failed(String),
    TimedOut,
}

async fn ask(carrier: &Carrier) -> Result<u64, String> {
    sleep(Duration::from_millis(carrier.delay_ms)).await;
    carrier.price_pence.ok_or_else(|| format!("{} returned an invalid response", carrier.name))
}

async fn collect_quotes(carriers: Vec<Carrier>, budget: Duration) -> Vec<(&'static str, Quote)> {
    todo!()
}

@@solution
use std::time::Duration;
use tokio::task::JoinSet;
use tokio::time::{sleep, timeout};

struct Carrier {
    name: &'static str,
    delay_ms: u64,
    price_pence: Option<u64>,
}

#[derive(Debug, PartialEq)]
enum Quote {
    Price(u64),
    Failed(String),
    TimedOut,
}

async fn ask(carrier: &Carrier) -> Result<u64, String> {
    sleep(Duration::from_millis(carrier.delay_ms)).await;
    carrier.price_pence.ok_or_else(|| format!("{} returned an invalid response", carrier.name))
}

async fn collect_quotes(carriers: Vec<Carrier>, budget: Duration) -> Vec<(&'static str, Quote)> {
    let mut set = JoinSet::new();
    for carrier in carriers {
        set.spawn(async move {
            let quote = match timeout(budget, ask(&carrier)).await {
                Ok(Ok(pence)) => Quote::Price(pence),
                Ok(Err(message)) => Quote::Failed(message),
                Err(_) => Quote::TimedOut,
            };
            (carrier.name, quote)
        });
    }
    let mut quotes = set.join_all().await;
    quotes.sort_by(|a, b| a.0.cmp(b.0));
    quotes
}

@@tests
use tokio::time::Instant;

fn carrier(name: &'static str, delay_ms: u64, price_pence: Option<u64>) -> Carrier {
    Carrier { name, delay_ms, price_pence }
}

/// Prices, failures and timeouts, sorted by name
#[tokio::test(start_paused = true)]
async fn mixed() {
    let quotes = collect_quotes(
        vec![carrier("Swiftfreight", 180, Some(9_100)), carrier("Northline", 120, Some(8_400)), carrier("Pallex", 30_000, Some(7_000)), carrier("Faultyfreight", 50, None)],
        Duration::from_millis(500),
    )
    .await;
    assert_eq!(
        quotes,
        vec![
            ("Faultyfreight", Quote::Failed("Faultyfreight returned an invalid response".to_string())),
            ("Northline", Quote::Price(8_400)),
            ("Pallex", Quote::TimedOut),
            ("Swiftfreight", Quote::Price(9_100)),
        ]
    );
}

/// A hung carrier costs exactly the budget, not 30 seconds
#[tokio::test(start_paused = true)]
async fn respects_budget() {
    let start = Instant::now();
    collect_quotes(vec![carrier("Pallex", 30_000, Some(1)), carrier("Northline", 100, Some(2))], Duration::from_millis(500)).await;
    assert_eq!(start.elapsed(), Duration::from_millis(500));
}

/// Carriers are asked at the same time, not one after another
#[tokio::test(start_paused = true)]
async fn concurrent() {
    let start = Instant::now();
    let quotes = collect_quotes(vec![carrier("A", 300, Some(1)), carrier("B", 300, Some(2)), carrier("C", 300, Some(3))], Duration::from_secs(1)).await;
    assert_eq!(quotes.len(), 3);
    assert_eq!(start.elapsed(), Duration::from_millis(300), "three 300 ms calls should overlap");
}

/// No carriers, no quotes
#[tokio::test(start_paused = true)]
async fn empty() {
    assert!(collect_quotes(vec![], Duration::from_millis(100)).await.is_empty());
}

@@hint
Move each `Carrier` into its own task: `set.spawn(async move { ... (carrier.name, quote) })`. Inside, `timeout(budget, ask(&carrier)).await` gives `Result<Result<u64, String>, Elapsed>`: match on `Ok(Ok(p))`, `Ok(Err(m))` and `Err(_)`.

@@hint
`set.join_all().await` waits for every task and returns their results; then `sort_by(|a, b| a.0.cmp(b.0))`.
:::

:::exercise prust-tokio-retry Retries with exponential backoff
Reuse the classification idea from [Designing errors](/learn/professional-rust/designing-errors): an error type tells you whether retrying can help. Write

`async fn retry<T, E, F, Fut>(policy: &Backoff, mut op: F) -> Result<T, E>`

where `op(attempt)` starts one attempt (attempts are numbered from 1) and returns a future of `Result<T, E>`, and `E: Retryable`:

- success: return it at once;
- a non-retryable error: return it at once;
- a retryable error: if `attempt == policy.max_attempts`, return it; otherwise sleep and try again. The first wait is `policy.first`, and each later wait is multiplied by `policy.factor`, but never longer than `policy.max_delay`.

Use `tokio::time::sleep`, so the paused-clock tests can check the exact waits.

@@starter
use std::future::Future;
use std::time::Duration;

trait Retryable {
    fn is_retryable(&self) -> bool;
}

struct Backoff {
    first: Duration,
    factor: u32,
    max_delay: Duration,
    max_attempts: u32,
}

async fn retry<T, E, F, Fut>(policy: &Backoff, mut op: F) -> Result<T, E>
where
    F: FnMut(u32) -> Fut,
    Fut: Future<Output = Result<T, E>>,
    E: Retryable,
{
    todo!()
}

@@solution
use std::future::Future;
use std::time::Duration;

trait Retryable {
    fn is_retryable(&self) -> bool;
}

struct Backoff {
    first: Duration,
    factor: u32,
    max_delay: Duration,
    max_attempts: u32,
}

async fn retry<T, E, F, Fut>(policy: &Backoff, mut op: F) -> Result<T, E>
where
    F: FnMut(u32) -> Fut,
    Fut: Future<Output = Result<T, E>>,
    E: Retryable,
{
    let mut delay = policy.first;
    let mut attempt = 1;
    loop {
        match op(attempt).await {
            Ok(value) => return Ok(value),
            Err(e) if !e.is_retryable() || attempt >= policy.max_attempts => return Err(e),
            Err(_) => {
                tokio::time::sleep(delay).await;
                delay = (delay * policy.factor).min(policy.max_delay);
                attempt += 1;
            }
        }
    }
}

@@tests
use std::sync::atomic::{AtomicU32, Ordering};
use tokio::time::Instant;

#[derive(Debug, PartialEq)]
enum GatewayError {
    Unavailable,
    Declined,
}

impl Retryable for GatewayError {
    fn is_retryable(&self) -> bool {
        *self == GatewayError::Unavailable
    }
}

fn policy(max_attempts: u32) -> Backoff {
    Backoff { first: Duration::from_millis(100), factor: 2, max_delay: Duration::from_millis(1_000), max_attempts }
}

/// Succeeds on the third attempt after waiting 100 ms then 200 ms
#[tokio::test(start_paused = true)]
async fn succeeds_after_retries() {
    let start = Instant::now();
    let result = retry(&policy(5), |attempt| async move {
        if attempt < 3 { Err(GatewayError::Unavailable) } else { Ok(attempt) }
    })
    .await;
    assert_eq!(result, Ok(3));
    assert_eq!(start.elapsed(), Duration::from_millis(300));
}

/// A declined payment is never retried
#[tokio::test(start_paused = true)]
async fn not_retryable() {
    let calls = AtomicU32::new(0);
    let start = Instant::now();
    let result: Result<(), _> = retry(&policy(5), |_| {
        calls.fetch_add(1, Ordering::Relaxed);
        async { Err(GatewayError::Declined) }
    })
    .await;
    assert_eq!(result, Err(GatewayError::Declined));
    assert_eq!(calls.load(Ordering::Relaxed), 1);
    assert_eq!(start.elapsed(), Duration::ZERO);
}

/// Gives up after max_attempts, with waits capped at max_delay
#[tokio::test(start_paused = true)]
async fn gives_up_with_cap() {
    let calls = AtomicU32::new(0);
    let start = Instant::now();
    let result: Result<(), _> = retry(&policy(6), |_| {
        calls.fetch_add(1, Ordering::Relaxed);
        async { Err(GatewayError::Unavailable) }
    })
    .await;
    assert_eq!(result, Err(GatewayError::Unavailable));
    assert_eq!(calls.load(Ordering::Relaxed), 6);
    // waits: 100, 200, 400, 800, then 1600 capped to 1000
    assert_eq!(start.elapsed(), Duration::from_millis(100 + 200 + 400 + 800 + 1_000));
}

/// One attempt allowed means no waiting at all
#[tokio::test(start_paused = true)]
async fn single_attempt() {
    let start = Instant::now();
    let result: Result<(), _> = retry(&policy(1), |_| async { Err(GatewayError::Unavailable) }).await;
    assert_eq!(result, Err(GatewayError::Unavailable));
    assert_eq!(start.elapsed(), Duration::ZERO);
}

@@hint
Loop with an `attempt` counter and a `delay`. `match op(attempt).await` and use a guard: `Err(e) if !e.is_retryable() || attempt >= policy.max_attempts => return Err(e)`.

@@hint
After sleeping, `delay = (delay * policy.factor).min(policy.max_delay);` (a `Duration` can be multiplied by a `u32`).
:::

:::exercise prust-tokio-actor A stock-reservation actor
A ticketing site sells limited seats. Thousands of requests reserve seats at once, and you must never sell a seat twice. Build an actor: one task owns the stock levels, and `Inventory` handles talk to it with `mpsc` commands and `oneshot` replies.

- `Inventory::start(stock: HashMap<String, u32>) -> Inventory` spawns the actor task and returns a handle (the handle is `Clone`, so many tasks can share it).
- `reserve(&self, sku: &str, qty: u32) -> Result<u32, StockError>` returns the stock **remaining** after the reservation, `UnknownSku`, or `Insufficient { available }` (changing nothing).
- `level(&self, sku: &str) -> Option<u32>`.
- If the actor has stopped, `reserve` returns `Err(StockError::Closed)` and `level` returns `None`.

@@starter
use std::collections::HashMap;
use tokio::sync::{mpsc, oneshot};

#[derive(Debug, PartialEq)]
enum StockError {
    UnknownSku,
    Insufficient { available: u32 },
    Closed,
}

enum Command {
    Reserve { sku: String, qty: u32, reply: oneshot::Sender<Result<u32, StockError>> },
    Level { sku: String, reply: oneshot::Sender<Option<u32>> },
}

#[derive(Clone)]
struct Inventory {
    tx: mpsc::Sender<Command>,
}

impl Inventory {
    fn start(stock: HashMap<String, u32>) -> Inventory {
        todo!()
    }

    async fn reserve(&self, sku: &str, qty: u32) -> Result<u32, StockError> {
        todo!()
    }

    async fn level(&self, sku: &str) -> Option<u32> {
        todo!()
    }
}

@@solution
use std::collections::HashMap;
use tokio::sync::{mpsc, oneshot};

#[derive(Debug, PartialEq)]
enum StockError {
    UnknownSku,
    Insufficient { available: u32 },
    Closed,
}

enum Command {
    Reserve { sku: String, qty: u32, reply: oneshot::Sender<Result<u32, StockError>> },
    Level { sku: String, reply: oneshot::Sender<Option<u32>> },
}

#[derive(Clone)]
struct Inventory {
    tx: mpsc::Sender<Command>,
}

async fn run(mut stock: HashMap<String, u32>, mut rx: mpsc::Receiver<Command>) {
    while let Some(command) = rx.recv().await {
        match command {
            Command::Reserve { sku, qty, reply } => {
                let result = match stock.get_mut(&sku) {
                    None => Err(StockError::UnknownSku),
                    Some(available) if *available < qty => Err(StockError::Insufficient { available: *available }),
                    Some(available) => {
                        *available -= qty;
                        Ok(*available)
                    }
                };
                let _ = reply.send(result);
            }
            Command::Level { sku, reply } => {
                let _ = reply.send(stock.get(&sku).copied());
            }
        }
    }
}

impl Inventory {
    fn start(stock: HashMap<String, u32>) -> Inventory {
        let (tx, rx) = mpsc::channel(64);
        tokio::spawn(run(stock, rx));
        Inventory { tx }
    }

    async fn reserve(&self, sku: &str, qty: u32) -> Result<u32, StockError> {
        let (reply, answer) = oneshot::channel();
        let command = Command::Reserve { sku: sku.to_string(), qty, reply };
        self.tx.send(command).await.map_err(|_| StockError::Closed)?;
        answer.await.unwrap_or(Err(StockError::Closed))
    }

    async fn level(&self, sku: &str) -> Option<u32> {
        let (reply, answer) = oneshot::channel();
        self.tx.send(Command::Level { sku: sku.to_string(), reply }).await.ok()?;
        answer.await.ok().flatten()
    }
}

@@tests
fn seats(n: u32) -> HashMap<String, u32> {
    HashMap::from([("row-A".to_string(), n), ("row-B".to_string(), 2)])
}

/// Reserves and reports what's left
#[tokio::test]
async fn reserves() {
    let inv = Inventory::start(seats(10));
    assert_eq!(inv.reserve("row-A", 3).await, Ok(7));
    assert_eq!(inv.reserve("row-A", 7).await, Ok(0));
    assert_eq!(inv.level("row-A").await, Some(0));
}

/// Refuses unknown items and over-reservation, changing nothing
#[tokio::test]
async fn refuses() {
    let inv = Inventory::start(seats(10));
    assert_eq!(inv.reserve("row-Z", 1).await, Err(StockError::UnknownSku));
    assert_eq!(inv.reserve("row-B", 3).await, Err(StockError::Insufficient { available: 2 }));
    assert_eq!(inv.level("row-B").await, Some(2));
    assert_eq!(inv.level("row-Z").await, None);
}

/// 300 concurrent buyers for 120 seats: exactly 120 succeed
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn never_oversells() {
    let inv = Inventory::start(seats(120));
    let mut buyers = tokio::task::JoinSet::new();
    for _ in 0..300 {
        let inv = inv.clone();
        buyers.spawn(async move { inv.reserve("row-A", 1).await.is_ok() });
    }
    let sold = buyers.join_all().await.into_iter().filter(|&ok| ok).count();
    assert_eq!(sold, 120);
    assert_eq!(inv.level("row-A").await, Some(0));
}

/// A handle whose actor has gone reports Closed instead of hanging
#[tokio::test]
async fn closed() {
    let (tx, rx) = mpsc::channel(1);
    drop(rx);
    let inv = Inventory { tx };
    assert_eq!(inv.reserve("row-A", 1).await, Err(StockError::Closed));
    assert_eq!(inv.level("row-A").await, None);
}

@@hint
`start`: create `mpsc::channel(64)`, `tokio::spawn` an `async fn run(stock, rx)` that loops `while let Some(command) = rx.recv().await` and matches on the command, then return `Inventory { tx }`.

@@hint
`reserve`: make a `oneshot::channel()`, send `Command::Reserve { ..., reply }`, and await the answer. `send(...).await` fails if the actor is gone (`map_err(|_| StockError::Closed)?`), and so does awaiting the oneshot.
:::

:::exercise prust-tokio-shutdown A line server that shuts down gracefully
A warehouse's label printers talk to a small TCP service, one command per line:

- `PING` replies `PONG`
- `ECHO <text>` replies `<text>`
- anything else replies `ERR unknown command`

Write `serve(listener: TcpListener, shutdown: watch::Receiver<bool>) -> usize` that serves connections concurrently (one task per connection, kept in a `JoinSet`) and returns the total number of commands answered once it has shut down:

- when `shutdown` becomes `true`, stop accepting new connections;
- each connection finishes the command it's answering, then closes, even if the client is idle and never sends another line;
- `serve` waits for every connection task before returning.

Read lines with `BufReader::new(reader).lines()` and `next_line()`, which is cancel safe, inside a `select!` with the shutdown signal. For the signal, use the `stopping` helper provided: `shutdown.wait_for(...)` returns a `watch::Ref`, which isn't `Send`, so it mustn't be kept inside a spawned task's `select!`. The tests run a real server and clients over loopback TCP.

@@starter
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::watch;
use tokio::task::JoinSet;

fn answer(line: &str) -> String {
    match line.split_once(' ') {
        _ if line == "PING" => "PONG".to_string(),
        Some(("ECHO", text)) => text.to_string(),
        _ => "ERR unknown command".to_string(),
    }
}

/// Resolves once shutdown has started.
async fn stopping(shutdown: &mut watch::Receiver<bool>) {
    let _ = shutdown.wait_for(|stop| *stop).await;
}

async fn serve(listener: TcpListener, shutdown: watch::Receiver<bool>) -> usize {
    todo!()
}

@@solution
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::watch;
use tokio::task::JoinSet;

fn answer(line: &str) -> String {
    match line.split_once(' ') {
        _ if line == "PING" => "PONG".to_string(),
        Some(("ECHO", text)) => text.to_string(),
        _ => "ERR unknown command".to_string(),
    }
}

async fn stopping(shutdown: &mut watch::Receiver<bool>) {
    let _ = shutdown.wait_for(|stop| *stop).await;
}

async fn handle(stream: TcpStream, mut shutdown: watch::Receiver<bool>) -> usize {
    let (reader, mut writer) = stream.into_split();
    let mut lines = BufReader::new(reader).lines();
    let mut answered = 0;
    loop {
        tokio::select! {
            biased;
            _ = stopping(&mut shutdown) => break,
            line = lines.next_line() => match line {
                Ok(Some(line)) => {
                    let reply = answer(line.trim_end());
                    if writer.write_all(format!("{reply}\n").as_bytes()).await.is_err() {
                        break;
                    }
                    answered += 1;
                }
                Ok(None) | Err(_) => break,
            },
        }
    }
    answered
}

async fn serve(listener: TcpListener, mut shutdown: watch::Receiver<bool>) -> usize {
    let mut connections = JoinSet::new();
    loop {
        tokio::select! {
            biased;
            _ = stopping(&mut shutdown) => break,
            accepted = listener.accept() => {
                if let Ok((stream, _)) = accepted {
                    connections.spawn(handle(stream, shutdown.clone()));
                }
            }
        }
    }
    drop(listener);
    connections.join_all().await.into_iter().sum()
}

@@tests
use std::time::Duration;
use tokio::io::AsyncReadExt;

async fn start() -> (std::net::SocketAddr, watch::Sender<bool>, tokio::task::JoinHandle<usize>) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    let (stop_tx, stop_rx) = watch::channel(false);
    let server = tokio::spawn(serve(listener, stop_rx));
    (addr, stop_tx, server)
}

async fn ask(stream: &mut TcpStream, line: &str) -> String {
    stream.write_all(format!("{line}\n").as_bytes()).await.unwrap();
    let mut reply = Vec::new();
    let mut byte = [0u8; 1];
    loop {
        stream.read_exact(&mut byte).await.unwrap();
        if byte[0] == b'\n' {
            return String::from_utf8(reply).unwrap();
        }
        reply.push(byte[0]);
    }
}

/// Answers PING, ECHO and unknown commands
#[tokio::test]
async fn answers() {
    let (addr, stop, server) = start().await;
    let mut client = TcpStream::connect(addr).await.unwrap();
    assert_eq!(ask(&mut client, "PING").await, "PONG");
    assert_eq!(ask(&mut client, "ECHO bay 4, shelf 2").await, "bay 4, shelf 2");
    assert_eq!(ask(&mut client, "PRINT").await, "ERR unknown command");
    drop(client);
    stop.send(true).unwrap();
    assert_eq!(tokio::time::timeout(Duration::from_secs(5), server).await.expect("serve didn't return").unwrap(), 3);
}

/// Serves several clients at once and counts every command
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn concurrent_clients() {
    let (addr, stop, server) = start().await;
    let mut a = TcpStream::connect(addr).await.unwrap();
    let mut b = TcpStream::connect(addr).await.unwrap();
    assert_eq!(ask(&mut b, "PING").await, "PONG");   // b is served while a is still connected
    assert_eq!(ask(&mut a, "ECHO a").await, "a");
    assert_eq!(ask(&mut b, "ECHO b").await, "b");
    stop.send(true).unwrap();
    assert_eq!(tokio::time::timeout(Duration::from_secs(5), server).await.expect("serve didn't return").unwrap(), 3);
}

/// An idle client doesn't keep the server alive after shutdown, and new connections are refused
#[tokio::test]
async fn idle_client_and_refusal() {
    let (addr, stop, server) = start().await;
    let mut idle = TcpStream::connect(addr).await.unwrap();
    assert_eq!(ask(&mut idle, "PING").await, "PONG");
    stop.send(true).unwrap();
    let total = tokio::time::timeout(Duration::from_secs(5), server).await.expect("serve waited forever for an idle client").unwrap();
    assert_eq!(total, 1);
    let mut rest = Vec::new();
    let n = idle.read_to_end(&mut rest).await.unwrap_or(0);
    assert_eq!(n, 0, "the server should close the idle connection");
    assert!(TcpStream::connect(addr).await.is_err(), "the listener should be closed after shutdown");
}

@@hint
Split the work: `async fn handle(stream, shutdown) -> usize` serves one connection, and `serve` loops on `select!` between a shutdown future and `listener.accept()`, spawning `handle(stream, shutdown.clone())` into a `JoinSet`. Put `biased;` first so shutdown wins.

@@hint
In `handle`: `let (reader, mut writer) = stream.into_split(); let mut lines = BufReader::new(reader).lines();` then loop on `select!` between the shutdown signal and `lines.next_line()`. `Ok(None)` means the client hung up.

@@hint
After the accept loop, `drop(listener)` so new connections are refused, then `connections.join_all().await.into_iter().sum()`.
:::

:::quiz prust-tokio-check Quick check
? A handler awaits three independent HTTP calls of 200 ms each with `.await` one after another. What's the simplest change to bring that to about 200 ms?
- [ ] Use a multi-thread runtime
- [x] Await them together with `tokio::join!` (or `try_join!`)
- [ ] Wrap each in `spawn_blocking`
> join! runs the futures concurrently in the same task; they're all waiting on the network, so one thread is plenty.

? A `select!` loop reads a TCP stream with `read_line` and also waits on a 1-second heartbeat. Customers report occasional truncated messages. Why?
- [ ] TCP lost the data
- [x] read_line isn't cancel safe: when the heartbeat wins, the partly read line is dropped
- [ ] The heartbeat is too slow
> Use a cancel-safe reader such as `Lines::next_line`, or keep one future alive across loop iterations.

? Your handler updates a `HashMap` of counters and then awaits a database call. The compiler says the future isn't `Send`. Best fix?
- [ ] Switch to `tokio::sync::Mutex`
- [x] Finish the map update in a block (or a non-async method) so the std guard is dropped before the `.await`
- [ ] Use a current-thread runtime
> Tokio's docs recommend the std Mutex for plain data, as long as the guard is never held across an await.

? You need every connection task to learn that a shutdown has started, even ones that subscribe later. Which channel fits?
- [ ] mpsc
- [ ] oneshot
- [x] watch
> watch keeps the latest value; a new receiver sees it immediately, and `wait_for` returns at once if it's already true.

? An image-resize step takes 300 ms of CPU per request inside an axum handler, and latency for every other endpoint has jumped. What do you do?
- [ ] Add `.await` after the resize
- [x] Run it with `spawn_blocking` (or hand it to rayon) so the async worker threads stay free
- [ ] Raise the request timeout
> Long CPU work between awaits starves every task on that worker thread.
:::

## What's next

You now have the pieces of an async service: tasks, timeouts, channels, shared state, shutdown and tracing. [Web services with axum and sqlx](/learn/professional-rust/web-services-with-axum-and-sqlx) assembles them into an HTTP API backed by a database.
