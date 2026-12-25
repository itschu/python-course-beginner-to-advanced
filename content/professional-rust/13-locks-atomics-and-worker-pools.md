---
title: Locks, atomics and worker pools
summary: Lock poisoning, RwLock, Condvar and LazyLock, deadlocks and lock ordering, bounded channels and back-pressure, atomics and memory ordering, Arc cycles, a worker pool that shuts down cleanly, and rayon.
minutes: 80
kind: lesson
language: rust
crates: true
---

[Fearless concurrency](/learn/professional-rust/concurrency) showed the building blocks: threads, channels, `Arc<Mutex<T>>` and an atomic counter. The compiler guarantees there are no data races. It doesn't guarantee that the program is *correct*: threads can still wait for each other forever, a queue can grow until the machine runs out of memory, and a counter can be read in a state that never existed.

Here's a real shape of problem. An insurance company scans paper claim forms and runs text recognition (OCR) on each page. On Monday mornings, branch offices upload a weekend's worth of scans in a few minutes; OCR takes about a second a page. The first version put every page on an unbounded channel and let four threads work through it. At 9:15 one Monday the service had 400,000 pages queued in memory, was killed by the operating system, and lost them all.

The fix needed every idea in this lesson: a **bounded** queue that pushes back on uploaders, a fixed **pool** of workers that survives one bad page, counters that many threads can update without a lock, and a shutdown that finishes the work in hand. By the end you'll have built each piece.

## Mutex, in more depth

You know the basics: the data lives inside the `Mutex`, `lock()` returns a guard, and dropping the guard unlocks. Three details matter in production.

**Keep the critical section short.** While one thread holds the lock, every other thread that wants it waits. Copy out what you need, drop the guard, *then* do the slow work:

```rust static
// Holds the lock during a slow network call: every other thread waits too.
let config = settings.lock().unwrap();
send_report(&config.endpoint, &report)?;

// Better: clone what you need, release the lock at the end of the statement.
let endpoint = settings.lock().unwrap().endpoint.clone();
send_report(&endpoint, &report)?;
```

**Name the guard.** `let _ = data.lock().unwrap();` drops the guard at once, so the lock protects nothing. `let _guard = ...` keeps it until the end of the scope. [Resources and API patterns](/learn/professional-rust/resources-and-api-patterns) explains why, with the other RAII guards.

**Poisoning.** If a thread panics while it holds a `std::sync::Mutex`, the mutex is marked **poisoned**, because the data may be half-updated. Every later `lock()` returns `Err(PoisonError)`. Here a hospital pharmacy's stock update panics in the middle:

```rust
use std::sync::{Arc, Mutex};
use std::thread;

fn main() {
    let stock = Arc::new(Mutex::new(vec![("bandage", 40u32), ("syringe", 0u32)]));

    let ward = Arc::clone(&stock);
    let worker = thread::spawn(move || {
        let mut items = ward.lock().unwrap();
        items[0].1 -= 5;            // the first half of the update happens...
        items[1].1 -= 1;            // ...then 0 - 1 overflows: a panic while holding the lock
    });
    println!("worker panicked: {}", worker.join().is_err());

    match stock.lock() {
        Ok(items) => println!("clean: {items:?}"),
        Err(poisoned) => {
            let items = poisoned.into_inner();   // you can still get at the data
            println!("poisoned, and half-updated: {:?}", *items);
        }
    }
}
```

The bandages went down by 5 but the syringes never did: exactly the half-finished state poisoning warns you about. You have three choices:

- **Propagate the panic** with `.lock().unwrap()`. This is the common choice and usually right: a panic is a bug, and data a bug left half-written shouldn't be trusted.
- **Recover** with `.lock().unwrap_or_else(|e| e.into_inner())` when the data can't be left inconsistent by a panic (a counter, a cache you can rebuild), or when you restore an invariant yourself. `Mutex::clear_poison` resets the flag afterwards.
- **Avoid panicking while holding a lock** in the first place: validate first, then lock and apply changes that can't fail.

`parking_lot::Mutex`, a popular crate, doesn't poison at all; Tokio's mutex doesn't either. Know which one you have.

## RwLock: many readers or one writer

Some data is read constantly and written rarely: feature flags, a price list, routing tables. A `Mutex` makes readers queue for each other for no reason. `RwLock` allows **many readers at once, or one writer**:

```rust
use std::collections::HashMap;
use std::sync::{LazyLock, RwLock};
use std::thread;

// Built on first use, then shared by every thread for the life of the program.
static FLAGS: LazyLock<RwLock<HashMap<&'static str, bool>>> =
    LazyLock::new(|| RwLock::new(HashMap::from([("new_checkout", false), ("gift_wrap", true)])));

fn enabled(flag: &str) -> bool {
    FLAGS.read().unwrap().get(flag).copied().unwrap_or(false)
}

fn main() {
    let before: Vec<bool> = thread::scope(|s| {
        let handles: Vec<_> = (0..4).map(|_| s.spawn(|| enabled("new_checkout"))).collect();
        handles.into_iter().map(|h| h.join().unwrap()).collect()
    });
    println!("four readers at once: {before:?}");

    FLAGS.write().unwrap().insert("new_checkout", true);   // the writer waits for readers to finish
    println!("after the rollout: {}", enabled("new_checkout"));
    println!("unknown flags are off: {}", enabled("dark_mode"));
}
```

Two standard-library helpers appear here. `LazyLock` runs its closure the first time the static is used, exactly once even if many threads race to use it. `OnceLock` is the same idea when the value is set at run time (`CONFIG.set(loaded)` in `main`, `CONFIG.get()` everywhere else). Together they replace most uses of `static mut`.

`RwLock` isn't automatically faster. It does more bookkeeping than a `Mutex`, and whether waiting writers get priority over new readers depends on the operating system, so a constant stream of readers can delay a writer. Use it when reads clearly dominate and each read holds the lock for a while; for tiny critical sections a `Mutex` often wins. Measure.

## Deadlocks and lock ordering

A **deadlock** is two threads each holding a lock the other needs. Neither can continue, and nothing reports an error: the program just stops making progress. The classic case is a bank transfer that locks the source account and then the destination:

```rust static
fn transfer(from: &Account, to: &Account, pence: i64) {
    let mut a = from.balance.lock().unwrap();
    let mut b = to.balance.lock().unwrap();   // thread 1 holds Alice, waits for Bob;
    *a -= pence;                              // thread 2 holds Bob, waits for Alice.
    *b += pence;
}
```

Alice paying Bob while Bob pays Alice can hang both threads forever. The standard cure is a **global lock order**: whenever you need two locks, always take them in the same order, for example by account id:

```rust
use std::sync::Mutex;
use std::thread;

struct Account {
    id: u32,
    balance: Mutex<i64>,   // pence
}

fn transfer(from: &Account, to: &Account, pence: i64) {
    assert_ne!(from.id, to.id, "locking one mutex twice would deadlock");
    let (first, second) = if from.id < to.id { (from, to) } else { (to, from) };
    let mut first_balance = first.balance.lock().unwrap();
    let mut second_balance = second.balance.lock().unwrap();
    if from.id < to.id {
        *first_balance -= pence;
        *second_balance += pence;
    } else {
        *second_balance -= pence;
        *first_balance += pence;
    }
}

fn main() {
    let alice = Account { id: 1, balance: Mutex::new(10_000) };
    let bob = Account { id: 2, balance: Mutex::new(10_000) };
    thread::scope(|s| {
        s.spawn(|| (0..50_000).for_each(|_| transfer(&alice, &bob, 1)));
        s.spawn(|| (0..50_000).for_each(|_| transfer(&bob, &alice, 1)));
    });
    let total = *alice.balance.lock().unwrap() + *bob.balance.lock().unwrap();
    println!("100,000 opposing transfers finished; total still {total} pence");
}
```

Other rules that prevent deadlocks:

- **Never lock the same `std::sync::Mutex` twice in one thread.** The documentation says this "might panic or deadlock". It happens through function calls: `a()` holds the lock and calls `b()`, which locks it again.
- **Don't call unknown code while holding a lock**: a callback, a trait object, a logging hook. You can't know what it locks.
- **Prefer one lock** around related data to two locks you must take together.
- **`try_lock`** returns at once instead of waiting; useful for "skip if busy" work, not as a deadlock fix.

## Condvar: wait until something is true

A `Condvar` (condition variable) lets a thread sleep until another thread says that the data behind a mutex has changed. Here a blood-test analyser waits until a rack of four samples has been loaded:

```rust
use std::sync::{Condvar, Mutex};
use std::thread;
use std::time::Duration;

fn main() {
    let rack = Mutex::new(Vec::new());
    let loaded = Condvar::new();

    thread::scope(|s| {
        s.spawn(|| {
            for sample in ["S-101", "S-102", "S-103", "S-104"] {
                thread::sleep(Duration::from_millis(5));        // a technician loads a tube
                rack.lock().unwrap().push(sample);
                loaded.notify_one();                             // wake the analyser to re-check
            }
        });

        // wait_while releases the lock while asleep, re-locks when woken,
        // and goes back to sleep while the condition still holds.
        let full = loaded.wait_while(rack.lock().unwrap(), |r| r.len() < 4).unwrap();
        println!("analysing rack: {:?}", *full);
    });
}
```

Always wait in a loop on a **condition about the data**, never on the notification itself: a thread can wake up without being notified (a *spurious wakeup*), and a notification sent before anyone waits is lost. `wait_while` writes the loop for you. `wait_timeout_while` adds a deadline. Use `notify_one` when any single waiter can make progress, and `notify_all` when the change might matter to all of them (closing a queue, say).

Most code should use a channel instead, which is built on these primitives. You'll build a bounded queue with a `Condvar` in the practice section, because it's the clearest way to see what `sync_channel` does inside.

## Bounded channels and back-pressure

`mpsc::channel()` is **unbounded**: `send` never waits, so a fast producer and a slow consumer fill memory, which is what killed the claims service. `mpsc::sync_channel(n)` holds at most `n` messages; when it's full, `send` **blocks** until the consumer catches up. The slowness travels back to whoever is producing the work, and that is called **back-pressure**.

Sometimes blocking is wrong too: an upload request shouldn't hang for minutes. `try_send` returns at once with `TrySendError::Full`, so you can refuse politely ("try again in a minute", HTTP 503) instead. That's **load shedding**:

```rust
use std::sync::mpsc::{sync_channel, TrySendError};

fn main() {
    let (tx, rx) = sync_channel::<&str>(2);     // room for two pages

    for page in ["claim-7/p1", "claim-7/p2", "claim-7/p3"] {
        match tx.try_send(page) {
            Ok(()) => println!("queued {page}"),
            Err(TrySendError::Full(page)) => println!("busy: rejected {page}, ask the branch to retry"),
            Err(TrySendError::Disconnected(_)) => println!("the workers have stopped"),
        }
    }

    println!("worker takes {:?}", rx.recv().unwrap());
    tx.try_send("claim-7/p3").unwrap();          // there's room again
    drop(tx);
    println!("remaining: {:?}", rx.iter().collect::<Vec<_>>());
}
```

How big should the queue be? Big enough to absorb normal bursts, small enough that a full queue means "we're overloaded" rather than "everything will be an hour late". A queue of 10,000 pages at one second each, across four workers, is 40 minutes of waiting: no one wants that answer. `sync_channel(0)` is a **rendezvous**: every `send` waits until a receiver takes the value.

## Atomics and memory ordering

An **atomic** type (`AtomicBool`, `AtomicU64`, `AtomicUsize` and friends) is updated by a single indivisible instruction, without a lock. Besides `load` and `store` there are read-modify-write operations that no other thread can interrupt half-way: `fetch_add`, `fetch_sub`, `fetch_max`, `swap` and `compare_exchange`.

The catch is the `Ordering` argument. Modern CPUs and compilers reorder memory operations for speed; the ordering says which reorderings are forbidden. At a practical level you need three:

| Ordering | Use it for | Guarantee |
| --- | --- | --- |
| `Relaxed` | counters and statistics, where each atomic stands alone | the operation itself is atomic; nothing about other memory |
| `Release` (on the store) + `Acquire` (on the load) | a flag that **publishes** other data | everything written before the `Release` store is visible to a thread whose `Acquire` load sees it |
| `SeqCst` | when you're unsure | the above, plus one order of all `SeqCst` operations that every thread agrees on |

The publish pattern is the one people get wrong. One thread prepares data, then raises a flag; another waits for the flag, then reads the data:

```rust
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::thread;

static CALIBRATION: AtomicU64 = AtomicU64::new(0);
static READY: AtomicBool = AtomicBool::new(false);

fn main() {
    thread::scope(|s| {
        s.spawn(|| {
            CALIBRATION.store(4_096, Ordering::Relaxed);   // 1. write the data
            READY.store(true, Ordering::Release);          // 2. publish: earlier writes go first
        });
        s.spawn(|| {
            while !READY.load(Ordering::Acquire) {         // 3. wait for the flag...
                std::hint::spin_loop();
            }
            // 4. ...and Acquire guarantees we now see the write from step 1.
            println!("calibration: {}", CALIBRATION.load(Ordering::Relaxed));
        });
    });
}
```

With `Relaxed` on the flag, the second thread could see `READY == true` and still read the old calibration 0. On x86 laptops it rarely happens, which is exactly why the bug survives testing and then appears on ARM servers and phones, whose CPUs reorder more freely.

Some practical rules:

- **Counters: `Relaxed`.** `fetch_add(1, Relaxed)` never loses an increment.
- **Several atomics aren't one snapshot.** Reading `count`, then `total`, then `max` may mix values from before and after another thread's update. If they must agree with each other, put them behind one `Mutex`.
- **`load` then `store` is not an update.** Two threads can both load 5 and both store 6. Use `fetch_add`, `fetch_max`, or a `compare_exchange` loop.
- **Spinning wastes a core.** The loop above is fine for a few microseconds; to wait longer, use a channel, a `Condvar`, or `thread::park`.
- **False sharing.** Two atomics on the same 64-byte cache line, updated by different cores, make the cores fight over that line even though they touch different values. High-performance code pads hot per-thread counters to separate cache lines (`#[repr(align(64))]`, or `crossbeam_utils::CachePadded`).
- **Microcontrollers differ.** Cortex-M0+ chips such as the RP2040 have atomic `load` and `store` but no compare-and-swap, so `fetch_add` doesn't exist there. Embedded code uses the `portable-atomic` crate or a critical section instead (Phase 13).

## Arc cycles and Weak

`Arc` counts owners, so two values that own each other are never freed: the same leak as an `Rc` cycle in [Smart pointers and trait objects](/learn/professional-rust/smart-pointers-and-trait-objects). With threads it's nastier, because the leaked value is often a whole service. A common version: worker threads each hold an `Arc<Pool>` so they can read its settings, and the pool's `Drop` is what tells the workers to stop. The pool can never be dropped while workers own it, and workers never stop until it's dropped.

`std::sync::Weak` breaks the cycle. A worker holds a `Weak<Pool>` and calls `upgrade()` when it needs the pool; it gets `None` once the owner has dropped it:

```rust
use std::sync::{Arc, Weak};

struct Registry {
    name: String,
}

impl Drop for Registry {
    fn drop(&mut self) {
        println!("registry {} freed", self.name);
    }
}

fn main() {
    let registry = Arc::new(Registry { name: "printers".into() });
    let handle: Weak<Registry> = Arc::downgrade(&registry);    // doesn't keep it alive

    if let Some(r) = handle.upgrade() {
        println!("worker sees {} (strong owners now: {})", r.name, Arc::strong_count(&r));
    }
    drop(registry);
    println!("after the owner lets go: {:?}", handle.upgrade().map(|r| r.name.clone()));
}
```

The usual alternative is simpler: give workers only what they need (a channel receiver, an `Arc<Settings>`), not a pointer back to the thing that owns them.

## Worked case: the claims OCR pool

Back to the insurance company. The rebuilt intake service has:

- a `sync_channel` of capacity 8, so uploads get back-pressure (or a polite rejection) instead of eating memory;
- three worker threads sharing the **receiving** end through `Arc<Mutex<Receiver>>`: a worker holds the lock only while taking one job, not while processing it;
- `catch_unwind` around each job, so one corrupt scan that panics the OCR code doesn't kill a worker;
- atomic counters for the dashboard;
- a shutdown that drops the sender, so each worker's `recv()` fails once the queue is empty, and then joins every worker.

```rust
use std::panic::{self, AssertUnwindSafe};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::mpsc::{sync_channel, Receiver};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

struct Page {
    claim: u32,
    number: u32,
    corrupt: bool,
}

fn ocr(page: &Page) -> usize {
    thread::sleep(Duration::from_millis(2));                    // pretend to read the scan
    if page.corrupt {
        panic!("claim {} page {}: unreadable TIFF header", page.claim, page.number);
    }
    120 + (page.claim as usize * 7 + page.number as usize * 13) % 80   // "words recognised"
}

fn worker(rx: Arc<Mutex<Receiver<Page>>>, done: Arc<AtomicUsize>, failed: Arc<AtomicUsize>, words: Arc<AtomicUsize>) {
    loop {
        // The guard is a temporary: it's dropped at the end of this statement,
        // so other workers can take jobs while this one runs OCR.
        let page = match rx.lock().unwrap().recv() {
            Ok(page) => page,
            Err(_) => return,                                   // sender gone and queue empty
        };
        match panic::catch_unwind(AssertUnwindSafe(|| ocr(&page))) {
            Ok(n) => {
                words.fetch_add(n, Ordering::Relaxed);
                done.fetch_add(1, Ordering::Relaxed);
            }
            Err(_) => {
                failed.fetch_add(1, Ordering::Relaxed);
            }
        }
    }
}

fn main() {
    let (tx, rx) = sync_channel::<Page>(8);
    let rx = Arc::new(Mutex::new(rx));
    let done = Arc::new(AtomicUsize::new(0));
    let failed = Arc::new(AtomicUsize::new(0));
    let words = Arc::new(AtomicUsize::new(0));

    let workers: Vec<_> = (0..3)
        .map(|_| {
            let (rx, done, failed, words) = (rx.clone(), done.clone(), failed.clone(), words.clone());
            thread::spawn(move || worker(rx, done, failed, words))
        })
        .collect();

    for claim in 1..=10 {
        for number in 1..=4 {
            let corrupt = claim == 7 && number == 2;
            tx.send(Page { claim, number, corrupt }).unwrap();   // blocks while 8 are waiting
        }
    }

    drop(tx);                                                    // no more work: let workers finish
    for w in workers {
        w.join().unwrap();                                       // no worker died, despite the panic
    }
    println!(
        "pages done: {}, failed: {}, words: {}",
        done.load(Ordering::Relaxed),
        failed.load(Ordering::Relaxed),
        words.load(Ordering::Relaxed)
    );
}
```

The panic message for the corrupt page still appears on standard error (that's the default panic hook), and the service carries on. In production the failed page would go to a "needs a human" queue with its claim number, and the counters would be exported as metrics rather than printed.

`AssertUnwindSafe` is you promising that nothing the closure captured is left in a broken state if it panics. Here the closure only reads `page`, so the promise is easy to keep.

## Rayon: data parallelism without the plumbing

A pool like the one above is right for a *stream* of independent jobs arriving over time. When you already have all the data and want to split one computation across cores, use [`rayon`](https://docs.rs/rayon). Change `iter()` to `par_iter()`; rayon splits the work and uses **work stealing**: idle threads take work from busy ones, so uneven chunks still balance out.

```rust crates
use rayon::prelude::*;

fn main() {
    // Synthetic readings from 1,000,000 smart electricity meters (watts).
    let readings: Vec<u32> = (0..1_000_000u32).map(|i| (i.wrapping_mul(2_654_435_761) >> 16) % 5_000).collect();

    let total_seq: u64 = readings.iter().map(|&w| w as u64).sum();
    let total_par: u64 = readings.par_iter().map(|&w| w as u64).sum();

    let peak = readings.par_iter().copied().max();
    let over_limit = readings.par_iter().filter(|&&w| w > 4_500).count();

    // fold + reduce: build a histogram per thread, then merge them.
    let histogram = readings
        .par_iter()
        .fold(|| [0u32; 5], |mut h, &w| {
            h[(w / 1_000) as usize] += 1;
            h
        })
        .reduce(|| [0u32; 5], |mut a, b| {
            for i in 0..5 {
                a[i] += b[i];
            }
            a
        });

    println!("same total: {}", total_seq == total_par);
    println!("peak {peak:?} W, {over_limit} meters over 4,500 W");
    println!("by kW band: {histogram:?}");
}
```

Things to know:

- Rayon uses one global pool with a thread per core. `rayon::ThreadPoolBuilder::new().num_threads(2).build()?.install(|| ...)` runs work on a pool of your own size.
- `rayon::join(a, b)` runs two closures, possibly in parallel: the building block for parallel divide and conquer.
- **Order is kept** for `collect`, `map` and friends. `for_each` runs in any order.
- **Floating-point sums can differ** slightly from the sequential answer, because the additions happen in a different order. Integer results are identical.
- **Not for waiting.** Rayon threads that block on files, locks or the network starve the pool. Use it for CPU work; use threads or Tokio for I/O.
- **Small work doesn't pay.** Splitting a 100-element sum costs more than it saves. Measure, as [Performance and profiling](/learn/professional-rust/performance-and-profiling) shows.

## Common mistakes

- **Unbounded queues between stages.** They hide overload until memory runs out. Bound them and decide what happens when they're full.
- **Holding a lock while doing slow work**: I/O, a network call, a long computation. Copy out, unlock, then work.
- **`while let Ok(job) = rx.lock().unwrap().recv() { job() }`** in a worker loop. Temporaries in a `while let` condition live until the end of the loop body, so this worker holds the lock while it runs the job, and the pool runs one job at a time. Take the job in a `let` statement first, as the worked case does.
- **Taking two locks in different orders** in different places. Write the order down, and make a function that takes both.
- **`Relaxed` on a "ready" flag** that publishes other data. Use `Release` to set it and `Acquire` to read it.
- **`load` then `store` to update an atomic.** Use `fetch_*` or `compare_exchange`.
- **Waiting on a `Condvar` without a condition.** Use `wait_while`.
- **Spawning a thread per job.** Thousands of jobs mean thousands of threads, each with its own stack. Use a pool.
- **Forgetting to join.** A detached thread can be killed half-way through when `main` returns. Join on shutdown, or let a guard's `Drop` do it.

## How it's done at work

Most teams reach for higher-level tools before raw primitives: `crossbeam-channel` (faster channels with `select!`), `rayon` for data parallelism, `dashmap` for a concurrent hash map, `parking_lot` for smaller, non-poisoning locks, and Tokio for anything I/O-bound, which is the subject of [Tokio in practice](/learn/professional-rust/tokio-in-practice). The primitives in this lesson are what those crates are built from, and what you'll debug when they misbehave.

What reviewers look for: Is every queue bounded, and is the "full" case handled? Is there a documented lock order where code takes two locks? Is anything slow done under a lock? Does every `Ordering` other than `Relaxed` or `SeqCst` have a comment saying what it synchronises with? Is there a clean shutdown path, and is it tested? Tools help: `cargo miri test` catches some data races in `unsafe` code, ThreadSanitizer (`RUSTFLAGS="-Zsanitizer=thread"`, nightly) catches races at run time, and the `loom` crate runs concurrent tests under every possible interleaving of a small model.

## Practice

:::exercise prust-locks-transfer Transfers without deadlock
Accounts hold their balance in pence behind a `Mutex`. Write `transfer(from: &Account, to: &Account, pence: i64) -> Result<(), TransferError>` that is safe when many threads transfer in both directions at once:

- `pence <= 0`: `Err(TransferError::InvalidAmount)`
- the same account on both sides: `Err(TransferError::SameAccount)` (check this **before** locking anything; locking one mutex twice would deadlock)
- not enough money: `Err(TransferError::InsufficientFunds { available })`, changing nothing
- otherwise move the money

Lock the two accounts **in order of `id`**, whichever direction the money goes.

@@starter
use std::sync::Mutex;

struct Account {
    id: u32,
    balance: Mutex<i64>,
}

#[derive(Debug, PartialEq)]
enum TransferError {
    InvalidAmount,
    SameAccount,
    InsufficientFunds { available: i64 },
}

fn transfer(from: &Account, to: &Account, pence: i64) -> Result<(), TransferError> {
    todo!()
}

@@solution
use std::sync::Mutex;

struct Account {
    id: u32,
    balance: Mutex<i64>,
}

#[derive(Debug, PartialEq)]
enum TransferError {
    InvalidAmount,
    SameAccount,
    InsufficientFunds { available: i64 },
}

fn transfer(from: &Account, to: &Account, pence: i64) -> Result<(), TransferError> {
    if pence <= 0 {
        return Err(TransferError::InvalidAmount);
    }
    if from.id == to.id {
        return Err(TransferError::SameAccount);
    }
    let from_first = from.id < to.id;
    let (first, second) = if from_first { (from, to) } else { (to, from) };
    let mut first_balance = first.balance.lock().unwrap();
    let mut second_balance = second.balance.lock().unwrap();
    let (from_balance, to_balance) = if from_first {
        (&mut *first_balance, &mut *second_balance)
    } else {
        (&mut *second_balance, &mut *first_balance)
    };
    if *from_balance < pence {
        return Err(TransferError::InsufficientFunds { available: *from_balance });
    }
    *from_balance -= pence;
    *to_balance += pence;
    Ok(())
}

@@tests
use std::thread;

fn account(id: u32, pence: i64) -> Account {
    Account { id, balance: Mutex::new(pence) }
}

fn balance(a: &Account) -> i64 {
    *a.balance.lock().unwrap()
}

/// Moves money from one account to the other
#[test]
fn moves_money() {
    let (a, b) = (account(1, 500), account(2, 100));
    assert_eq!(transfer(&a, &b, 200), Ok(()));
    assert_eq!((balance(&a), balance(&b)), (300, 300));
    assert_eq!(transfer(&b, &a, 300), Ok(()), "money must also move from the higher id to the lower");
    assert_eq!((balance(&a), balance(&b)), (600, 0));
}

/// Refuses bad amounts and the same account, without hanging
#[test]
fn refuses() {
    let (a, b) = (account(1, 500), account(2, 0));
    assert_eq!(transfer(&a, &b, 0), Err(TransferError::InvalidAmount));
    assert_eq!(transfer(&a, &b, -5), Err(TransferError::InvalidAmount));
    assert_eq!(transfer(&a, &a, 10), Err(TransferError::SameAccount));
    assert_eq!((balance(&a), balance(&b)), (500, 0));
}

/// Not enough money changes nothing and says what was available
#[test]
fn insufficient() {
    let (a, b) = (account(1, 50), account(2, 0));
    assert_eq!(transfer(&b, &a, 1), Err(TransferError::InsufficientFunds { available: 0 }));
    assert_eq!(transfer(&a, &b, 51), Err(TransferError::InsufficientFunds { available: 50 }));
    assert_eq!((balance(&a), balance(&b)), (50, 0));
}

/// Opposite transfers on four threads finish and keep the total (a deadlock would hang here)
#[test]
fn no_deadlock() {
    let (a, b) = (account(7, 1_000), account(3, 1_000));
    thread::scope(|s| {
        for i in 0..4 {
            let (a, b) = (&a, &b);
            s.spawn(move || {
                for _ in 0..5_000 {
                    if i % 2 == 0 {
                        let _ = transfer(a, b, 1);
                    } else {
                        let _ = transfer(b, a, 1);
                    }
                }
            });
        }
    });
    assert_eq!(balance(&a) + balance(&b), 2_000);
}

@@hint
Check the amount and `from.id == to.id` first. Then pick `(first, second)` so that `first.id < second.id`, and lock `first` before `second`.

@@hint
After locking, work out which guard belongs to `from`: if `from.id < to.id` it's the first one. `(&mut *first_balance, &mut *second_balance)` gives you two `&mut i64` you can swap round.
:::

:::exercise prust-locks-atomic-stats Lock-free latency statistics
A payments API records how long each request took. Many threads call `record` at once, so `LatencyStats` uses atomics, not a lock. Write:

- `record(&self, ms: u64)`: add one to `count`, add `ms` to `total_ms`, and raise `max_ms` if `ms` is larger
- `snapshot(&self) -> (u64, u64, u64)`: `(count, total_ms, max_ms)`
- `take_max(&self) -> u64`: return the current maximum **and** reset it to 0 in one atomic step (the dashboard shows "worst request since the last refresh")

`Ordering::Relaxed` is right here: each counter stands alone. Use `fetch_add`, `fetch_max` and `swap`: a `load` followed by a `store` loses updates when threads race.

@@starter
use std::sync::atomic::{AtomicU64, Ordering};

#[derive(Default)]
struct LatencyStats {
    count: AtomicU64,
    total_ms: AtomicU64,
    max_ms: AtomicU64,
}

impl LatencyStats {
    fn record(&self, ms: u64) {
        todo!()
    }

    fn snapshot(&self) -> (u64, u64, u64) {
        todo!()
    }

    fn take_max(&self) -> u64 {
        todo!()
    }
}

@@solution
use std::sync::atomic::{AtomicU64, Ordering};

#[derive(Default)]
struct LatencyStats {
    count: AtomicU64,
    total_ms: AtomicU64,
    max_ms: AtomicU64,
}

impl LatencyStats {
    fn record(&self, ms: u64) {
        self.count.fetch_add(1, Ordering::Relaxed);
        self.total_ms.fetch_add(ms, Ordering::Relaxed);
        self.max_ms.fetch_max(ms, Ordering::Relaxed);
    }

    fn snapshot(&self) -> (u64, u64, u64) {
        (
            self.count.load(Ordering::Relaxed),
            self.total_ms.load(Ordering::Relaxed),
            self.max_ms.load(Ordering::Relaxed),
        )
    }

    fn take_max(&self) -> u64 {
        self.max_ms.swap(0, Ordering::Relaxed)
    }
}

@@tests
use std::thread;

/// Records count, total and maximum
#[test]
fn records() {
    let s = LatencyStats::default();
    for ms in [12, 250, 40] {
        s.record(ms);
    }
    assert_eq!(s.snapshot(), (3, 302, 250));
}

/// take_max returns the maximum and starts again from zero
#[test]
fn take_max_resets() {
    let s = LatencyStats::default();
    s.record(90);
    s.record(30);
    assert_eq!(s.take_max(), 90);
    assert_eq!(s.snapshot(), (2, 120, 0), "count and total keep going; only the maximum resets");
    s.record(15);
    assert_eq!(s.take_max(), 15);
}

/// Eight threads recording at once lose nothing
#[test]
fn concurrent() {
    let s = LatencyStats::default();
    thread::scope(|scope| {
        for t in 0..8u64 {
            let s = &s;
            scope.spawn(move || {
                for i in 0..20_000u64 {
                    s.record((i * 7 + t) % 1_000);
                }
            });
        }
    });
    let expected_total: u64 = (0..8u64).map(|t| (0..20_000u64).map(|i| (i * 7 + t) % 1_000).sum::<u64>()).sum();
    assert_eq!(s.snapshot(), (160_000, expected_total, 999));
}

@@hint
Each method is one or three atomic calls: `fetch_add(x, Ordering::Relaxed)`, `fetch_max(ms, Ordering::Relaxed)`, `load(Ordering::Relaxed)`.

@@hint
`swap(0, Ordering::Relaxed)` stores 0 and returns the value that was there, in one step.
:::

:::exercise prust-locks-bounded-queue A bounded queue with Condvar
Build the queue that `sync_channel` gives you, to see how it works. `BoundedQueue<T>` keeps its items and a `closed` flag behind one `Mutex`, with two condition variables:

- `push(&self, item: T) -> Result<(), T>`: wait while the queue is full; then add the item and wake a waiting `pop`. If the queue is closed, return `Err(item)` without waiting.
- `pop(&self) -> Option<T>`: wait while the queue is empty **and** not closed; return the oldest item and wake a waiting `push`. Return `None` once it's closed and empty.
- `close(&self)`: mark it closed and wake **every** waiter.

Use `wait_while`, so spurious wakeups can't break it.

@@starter
use std::collections::VecDeque;
use std::sync::{Condvar, Mutex};

struct State<T> {
    items: VecDeque<T>,
    closed: bool,
}

struct BoundedQueue<T> {
    state: Mutex<State<T>>,
    not_empty: Condvar,
    not_full: Condvar,
    capacity: usize,
}

impl<T> BoundedQueue<T> {
    fn new(capacity: usize) -> Self {
        assert!(capacity > 0);
        BoundedQueue {
            state: Mutex::new(State { items: VecDeque::new(), closed: false }),
            not_empty: Condvar::new(),
            not_full: Condvar::new(),
            capacity,
        }
    }

    fn push(&self, item: T) -> Result<(), T> {
        todo!()
    }

    fn pop(&self) -> Option<T> {
        todo!()
    }

    fn close(&self) {
        todo!()
    }
}

@@solution
use std::collections::VecDeque;
use std::sync::{Condvar, Mutex};

struct State<T> {
    items: VecDeque<T>,
    closed: bool,
}

struct BoundedQueue<T> {
    state: Mutex<State<T>>,
    not_empty: Condvar,
    not_full: Condvar,
    capacity: usize,
}

impl<T> BoundedQueue<T> {
    fn new(capacity: usize) -> Self {
        assert!(capacity > 0);
        BoundedQueue {
            state: Mutex::new(State { items: VecDeque::new(), closed: false }),
            not_empty: Condvar::new(),
            not_full: Condvar::new(),
            capacity,
        }
    }

    fn push(&self, item: T) -> Result<(), T> {
        let state = self.state.lock().unwrap();
        let mut state = self
            .not_full
            .wait_while(state, |s| s.items.len() >= self.capacity && !s.closed)
            .unwrap();
        if state.closed {
            return Err(item);
        }
        state.items.push_back(item);
        self.not_empty.notify_one();
        Ok(())
    }

    fn pop(&self) -> Option<T> {
        let state = self.state.lock().unwrap();
        let mut state = self.not_empty.wait_while(state, |s| s.items.is_empty() && !s.closed).unwrap();
        let item = state.items.pop_front();
        if item.is_some() {
            self.not_full.notify_one();
        }
        item
    }

    fn close(&self) {
        self.state.lock().unwrap().closed = true;
        self.not_empty.notify_all();
        self.not_full.notify_all();
    }
}

@@tests
use std::thread;
use std::time::Duration;

/// First in, first out
#[test]
fn fifo() {
    let q = BoundedQueue::new(3);
    for i in 1..=3 {
        q.push(i).unwrap();
    }
    assert_eq!((q.pop(), q.pop(), q.pop()), (Some(1), Some(2), Some(3)));
}

/// push waits while the queue is full, until a pop makes room
#[test]
fn push_blocks_when_full() {
    let q = BoundedQueue::new(1);
    q.push("a").unwrap();
    thread::scope(|s| {
        let pusher = s.spawn(|| q.push("b"));
        thread::sleep(Duration::from_millis(100));
        assert!(!pusher.is_finished(), "push returned while the queue was full");
        assert_eq!(q.pop(), Some("a"));
        assert_eq!(pusher.join().unwrap(), Ok(()));
    });
    assert_eq!(q.pop(), Some("b"));
}

/// close wakes a waiting pop, which returns None; later pushes are refused
#[test]
fn close_wakes_pop() {
    let q: BoundedQueue<u32> = BoundedQueue::new(2);
    thread::scope(|s| {
        let popper = s.spawn(|| q.pop());
        thread::sleep(Duration::from_millis(100));
        assert!(!popper.is_finished(), "pop returned while the queue was empty");
        q.close();
        assert_eq!(popper.join().unwrap(), None);
    });
    assert_eq!(q.push(5), Err(5));
}

/// Items queued before close are still delivered
#[test]
fn drains_after_close() {
    let q = BoundedQueue::new(2);
    q.push(1).unwrap();
    q.close();
    assert_eq!(q.pop(), Some(1));
    assert_eq!(q.pop(), None);
}

/// Three producers and two consumers pass every item exactly once
#[test]
fn many_threads() {
    let q = BoundedQueue::new(4);
    let total: u64 = thread::scope(|s| {
        let consumers: Vec<_> = (0..2)
            .map(|_| {
                s.spawn(|| {
                    let mut sum = 0u64;
                    while let Some(v) = q.pop() {
                        sum += v;
                    }
                    sum
                })
            })
            .collect();
        let producers: Vec<_> = (0..3u64)
            .map(|p| {
                let q = &q;
                s.spawn(move || {
                    for i in 0..1_000 {
                        q.push(p * 1_000 + i).unwrap();
                    }
                })
            })
            .collect();
        for p in producers {
            p.join().unwrap();
        }
        q.close();
        consumers.into_iter().map(|c| c.join().unwrap()).sum()
    });
    assert_eq!(total, (0..3_000u64).sum());
}

@@hint
`let state = self.state.lock().unwrap();` then `let mut state = self.not_full.wait_while(state, |s| s.items.len() >= self.capacity && !s.closed).unwrap();`. When it returns you hold the lock again and the condition is false.

@@hint
After changing the queue, call `notify_one()` on the *other* condition variable: a push wakes a popper (`not_empty`), a pop wakes a pusher (`not_full`). `close` uses `notify_all()` on both.
:::

:::exercise prust-locks-rayon-logs Parallel access-log report
A content delivery network keeps access logs with one request per line:

`203.0.113.9 GET /img/logo.png 200 5120`

(client IP, method, path, status code, bytes sent). Write `summarise(lines: &[&str]) -> Summary` with **rayon**, counting requests by status code and adding up the bytes. Skip lines that don't have exactly 5 fields or whose status or bytes don't parse, and count them in `malformed`.

Use `par_iter().fold(...)` to build a `Summary` per thread, then `.reduce(...)` to merge them. The result must equal a sequential count.

@@starter
use rayon::prelude::*;
use std::collections::HashMap;

#[derive(Debug, Default, PartialEq)]
struct Summary {
    by_status: HashMap<u16, u64>,
    bytes: u64,
    malformed: u64,
}

fn summarise(lines: &[&str]) -> Summary {
    todo!()
}

@@solution
use rayon::prelude::*;
use std::collections::HashMap;

#[derive(Debug, Default, PartialEq)]
struct Summary {
    by_status: HashMap<u16, u64>,
    bytes: u64,
    malformed: u64,
}

fn parse(line: &str) -> Option<(u16, u64)> {
    let fields: Vec<&str> = line.split_whitespace().collect();
    if fields.len() != 5 {
        return None;
    }
    Some((fields[3].parse().ok()?, fields[4].parse().ok()?))
}

fn merge(mut a: Summary, b: Summary) -> Summary {
    for (status, n) in b.by_status {
        *a.by_status.entry(status).or_insert(0) += n;
    }
    a.bytes += b.bytes;
    a.malformed += b.malformed;
    a
}

fn summarise(lines: &[&str]) -> Summary {
    lines
        .par_iter()
        .fold(Summary::default, |mut s, line| {
            match parse(line) {
                Some((status, bytes)) => {
                    *s.by_status.entry(status).or_insert(0) += 1;
                    s.bytes += bytes;
                }
                None => s.malformed += 1,
            }
            s
        })
        .reduce(Summary::default, merge)
}

@@tests
/// Counts statuses and bytes
#[test]
fn small() {
    let lines = [
        "203.0.113.9 GET /img/logo.png 200 5120",
        "198.51.100.4 GET /missing 404 0",
        "203.0.113.9 GET /index.html 200 880",
    ];
    let s = summarise(&lines);
    assert_eq!(s.by_status, HashMap::from([(200, 2), (404, 1)]));
    assert_eq!((s.bytes, s.malformed), (6000, 0));
}

/// Malformed lines are counted, not added
#[test]
fn malformed() {
    let lines = ["", "203.0.113.9 GET /a 200", "203.0.113.9 GET /a OK 10", "203.0.113.9 GET /a 200 -5", "1.2.3.4 GET /b 500 7"];
    let s = summarise(&lines);
    assert_eq!(s.malformed, 4);
    assert_eq!(s.by_status, HashMap::from([(500, 1)]));
    assert_eq!(s.bytes, 7);
}

/// 200,000 lines match a sequential count
#[test]
fn large() {
    let owned: Vec<String> = (0..200_000u64)
        .map(|i| {
            if i % 997 == 0 {
                "garbage".to_string()
            } else {
                let status = [200, 200, 200, 304, 404, 503][(i % 6) as usize];
                format!("10.0.{}.{} GET /p/{i} {status} {}", i % 256, i % 7, i % 9_000)
            }
        })
        .collect();
    let lines: Vec<&str> = owned.iter().map(|s| s.as_str()).collect();
    let mut expected = Summary::default();
    for (i, line) in lines.iter().enumerate() {
        if *line == "garbage" {
            expected.malformed += 1;
        } else {
            let status = [200u16, 200, 200, 304, 404, 503][i % 6];
            *expected.by_status.entry(status).or_insert(0) += 1;
            expected.bytes += i as u64 % 9_000;
        }
    }
    assert_eq!(summarise(&lines), expected);
}

@@hint
Write a helper `parse(line) -> Option<(u16, u64)>` first; `?` on `.parse().ok()` keeps it short. Test it on its own before going parallel.

@@hint
`lines.par_iter().fold(Summary::default, |mut s, line| { ...; s }).reduce(Summary::default, merge)`, where `merge(a, b)` adds `b`'s counts into `a`.
:::

:::exercise prust-locks-worker-pool A worker pool with back-pressure
Build the claims intake pool as a reusable type. `WorkerPool::new(workers, queue)` starts `workers` threads that take jobs from a `sync_channel(queue)` shared through `Arc<Mutex<Receiver<Job>>>`.

- `submit(&self, job)` queues a job, waiting if the queue is full.
- `try_submit(&self, job) -> Result<(), Rejected>` never waits: a full queue returns `Err(Rejected)`.
- Each job runs inside `catch_unwind`, so a panicking job doesn't kill its worker. Count completed and panicked jobs.
- `shutdown(self) -> Report` stops accepting jobs, lets the workers finish everything already queued, joins them, and returns the counts.
- Dropping a pool without calling `shutdown` must also wait for queued jobs to finish (implement `Drop`).

`shutdown` and `drop` share the work: store the sender and the handles in fields you can `take()`.

@@starter
use std::panic::{self, AssertUnwindSafe};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::mpsc::{sync_channel, Receiver, SyncSender, TrySendError};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};

type Job = Box<dyn FnOnce() + Send + 'static>;

#[derive(Debug, PartialEq)]
struct Rejected;

#[derive(Debug, PartialEq)]
struct Report {
    completed: usize,
    panicked: usize,
}

struct WorkerPool {
    sender: Option<SyncSender<Job>>,
    workers: Vec<JoinHandle<()>>,
    completed: Arc<AtomicUsize>,
    panicked: Arc<AtomicUsize>,
}

impl WorkerPool {
    fn new(workers: usize, queue: usize) -> WorkerPool {
        todo!()
    }

    fn submit(&self, job: impl FnOnce() + Send + 'static) {
        todo!()
    }

    fn try_submit(&self, job: impl FnOnce() + Send + 'static) -> Result<(), Rejected> {
        todo!()
    }

    fn shutdown(mut self) -> Report {
        todo!()
    }
}

@@solution
use std::panic::{self, AssertUnwindSafe};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::mpsc::{sync_channel, Receiver, SyncSender, TrySendError};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};

type Job = Box<dyn FnOnce() + Send + 'static>;

#[derive(Debug, PartialEq)]
struct Rejected;

#[derive(Debug, PartialEq)]
struct Report {
    completed: usize,
    panicked: usize,
}

struct WorkerPool {
    sender: Option<SyncSender<Job>>,
    workers: Vec<JoinHandle<()>>,
    completed: Arc<AtomicUsize>,
    panicked: Arc<AtomicUsize>,
}

fn work(rx: Arc<Mutex<Receiver<Job>>>, completed: Arc<AtomicUsize>, panicked: Arc<AtomicUsize>) {
    loop {
        let job = match rx.lock().unwrap().recv() {
            Ok(job) => job,
            Err(_) => return,
        };
        match panic::catch_unwind(AssertUnwindSafe(job)) {
            Ok(()) => completed.fetch_add(1, Ordering::Relaxed),
            Err(_) => panicked.fetch_add(1, Ordering::Relaxed),
        };
    }
}

impl WorkerPool {
    fn new(workers: usize, queue: usize) -> WorkerPool {
        let (tx, rx) = sync_channel::<Job>(queue);
        let rx = Arc::new(Mutex::new(rx));
        let completed = Arc::new(AtomicUsize::new(0));
        let panicked = Arc::new(AtomicUsize::new(0));
        let handles = (0..workers)
            .map(|_| {
                let (rx, c, p) = (rx.clone(), completed.clone(), panicked.clone());
                thread::spawn(move || work(rx, c, p))
            })
            .collect();
        WorkerPool { sender: Some(tx), workers: handles, completed, panicked }
    }

    fn submit(&self, job: impl FnOnce() + Send + 'static) {
        if let Some(tx) = &self.sender {
            tx.send(Box::new(job)).expect("workers stopped while the pool was running");
        }
    }

    fn try_submit(&self, job: impl FnOnce() + Send + 'static) -> Result<(), Rejected> {
        let tx = self.sender.as_ref().ok_or(Rejected)?;
        match tx.try_send(Box::new(job)) {
            Ok(()) => Ok(()),
            Err(TrySendError::Full(_)) | Err(TrySendError::Disconnected(_)) => Err(Rejected),
        }
    }

    fn stop(&mut self) {
        self.sender.take();                       // dropping the sender ends each worker's loop
        for handle in self.workers.drain(..) {
            let _ = handle.join();
        }
    }

    fn shutdown(mut self) -> Report {
        self.stop();
        Report { completed: self.completed.load(Ordering::Relaxed), panicked: self.panicked.load(Ordering::Relaxed) }
    }
}

impl Drop for WorkerPool {
    fn drop(&mut self) {
        self.stop();
    }
}

@@tests
use std::sync::mpsc::channel;
use std::time::Duration;

/// Runs every job, then reports
#[test]
fn runs_everything() {
    let pool = WorkerPool::new(3, 4);
    let counter = Arc::new(AtomicUsize::new(0));
    for _ in 0..50 {
        let counter = counter.clone();
        pool.submit(move || {
            counter.fetch_add(1, Ordering::Relaxed);
        });
    }
    assert_eq!(pool.shutdown(), Report { completed: 50, panicked: 0 });
    assert_eq!(counter.load(Ordering::Relaxed), 50, "shutdown must wait for queued jobs");
}

/// A panicking job is counted and the workers keep going
#[test]
fn survives_panics() {
    let pool = WorkerPool::new(2, 2);
    for i in 0..10 {
        pool.submit(move || {
            if i % 4 == 0 {
                panic!("corrupt scan {i}");
            }
        });
    }
    assert_eq!(pool.shutdown(), Report { completed: 7, panicked: 3 });
}

/// try_submit refuses when the queue is full, instead of waiting
#[test]
fn back_pressure() {
    let pool = WorkerPool::new(1, 1);
    let (started_tx, started_rx) = channel();
    let (gate_tx, gate_rx) = channel::<()>();
    pool.submit(move || {
        started_tx.send(()).unwrap();
        let _ = gate_rx.recv();                    // hold the only worker
    });
    started_rx.recv_timeout(Duration::from_secs(5)).expect("the worker never started the first job");
    assert_eq!(pool.try_submit(|| {}), Ok(()), "one job fits in the queue");
    assert_eq!(pool.try_submit(|| {}), Err(Rejected), "the queue is full");
    gate_tx.send(()).unwrap();
    assert_eq!(pool.shutdown(), Report { completed: 2, panicked: 0 });
}

/// Dropping the pool waits for queued work
#[test]
fn drop_joins() {
    let done = Arc::new(AtomicUsize::new(0));
    {
        let pool = WorkerPool::new(2, 8);
        for _ in 0..4 {
            let done = done.clone();
            pool.submit(move || {
                thread::sleep(Duration::from_millis(30));
                done.fetch_add(1, Ordering::Relaxed);
            });
        }
    }
    assert_eq!(done.load(Ordering::Relaxed), 4);
}

@@hint
`new`: create the channel, wrap the receiver in `Arc<Mutex<...>>`, and spawn `workers` threads running a loop like the worked case's `worker`. `catch_unwind(AssertUnwindSafe(job))` works directly on a boxed `FnOnce`.

@@hint
Write a private `stop(&mut self)` that does `self.sender.take();` (dropping it) and then joins every handle from `self.workers.drain(..)`. Call it from both `shutdown` and `drop`; the second call finds nothing left to do.
:::

:::quiz prust-locks-check Quick check
? A Monday-morning burst makes your import service run out of memory. Work goes from an HTTP handler to four worker threads through `mpsc::channel()`. What's the first fix?
- [ ] More worker threads
- [x] A bounded `sync_channel`, with `try_send` so the handler can answer "busy, retry later" when it's full
- [ ] Wrap the channel in a Mutex
> An unbounded queue hides overload until memory runs out. Bounding it turns overload into a visible, handled condition.

? A worker panics while holding a `Mutex<Inventory>`. Every later `lock().unwrap()` panics too. Is that a bug in Mutex?
- [ ] Yes: the lock should have been released normally
- [x] No: it's poisoning, warning that the inventory may be half-updated
- [ ] No: the mutex is permanently deadlocked
> The lock was released during unwinding; poisoning records that the data might be inconsistent. Recover with `into_inner()` only if you can restore the invariant.

? Thread A locks `orders` then `stock`. Thread B locks `stock` then `orders`. What can happen, and what's the usual fix?
- [ ] A data race; use atomics
- [x] A deadlock; always take the two locks in one agreed order
- [ ] Nothing, because Rust prevents it
> The compiler prevents data races, not deadlocks. A global lock order (or one lock for both) does.

? One thread writes a config struct into an `AtomicPtr` and then sets `READY` with `Ordering::Relaxed`. Another spins on `READY` with `Relaxed`, then reads the config. What's wrong?
- [ ] Nothing: atomics are always synchronised
- [x] The reader may see READY but not the config; use Release on the store and Acquire on the load
- [ ] Relaxed is slower than SeqCst
> Relaxed makes each atomic operation indivisible but orders nothing else. Release/Acquire is the "publish" pairing.

? You have 50 million rows already in memory and want to compute statistics on every core. Which tool fits best?
- [x] rayon's `par_iter`
- [ ] A hand-written worker pool with a channel per row
- [ ] Tokio tasks
> Rayon splits existing data across cores with work stealing. A job queue suits streams of independent jobs; Tokio suits waiting on I/O.
:::

## What's next

Threads suit CPU work and a moderate number of jobs. A server with 10,000 open connections mostly *waits*, and a thread per connection wastes memory. [Async Rust under the hood](/learn/professional-rust/async-under-the-hood) shows how one thread can juggle thousands of waiting tasks, and [Tokio in practice](/learn/professional-rust/tokio-in-practice) puts that to work.
