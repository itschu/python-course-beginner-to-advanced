---
title: "Checkpoint: Professional Rust"
summary: Traits, generics, lifetimes, iterators, smart pointers, errors, serde, macros, API design, concurrency, Tokio, web services, performance and shipping, tested together.
minutes: 120
kind: checkpoint
language: rust
crates: true
---

:::quiz prust-cp-quiz Concepts
? You need a list holding a mix of model types that all implement `Model`. Which type?
- [ ] `Vec<impl Model>`
- [x] `Vec<Box<dyn Model>>`
- [ ] `Vec<&Model>`
> Trait objects allow different concrete types in one collection.

? Which of these give you zero-cost abstractions (no run-time overhead compared with hand-written code)? (choose all that apply)
- [x] Generics with trait bounds
- [x] Iterator adapter chains
- [x] async functions compiled to state machines
- [ ] `Rc<RefCell<T>>`
> Rc and RefCell do real work at run time: counting references and checking borrows.

? Several threads must append to the same Vec. What do you wrap it in?
- [ ] `Rc<RefCell<Vec<T>>>`
- [x] `Arc<Mutex<Vec<T>>>`
- [ ] `Box<Vec<T>>`
> Arc for shared ownership across threads, Mutex for exclusive access.

? When do you have to write lifetime annotations?
- [ ] On every reference
- [x] When a function returns a reference and the compiler can't tell which input it borrows from
- [ ] Never in safe code
> Elision handles single-input and &self cases.

? What does `#[cfg(test)]` do?
- [x] Compiles the item only when running tests
- [ ] Marks a function as a test
- [ ] Turns on debug assertions
> `#[test]` marks individual test functions.

? What must a `// SAFETY:` comment explain?
- [ ] What the code does
- [x] Why the conditions required by the unsafe operation actually hold here
- [ ] Who wrote the code
> It's the proof the compiler couldn't do.
:::

:::exercise prust-cp-generic-window A generic sliding window
Write `struct Window<T, const N: usize>` that keeps the last `N` values pushed (oldest are dropped) using a `VecDeque<T>`, with:

- `new() -> Self`
- `push(&mut self, value: T)`
- `is_full(&self) -> bool`
- `iter(&self) -> impl Iterator<Item = &T>` (oldest first)

and a generic function `window_mean<const N: usize>(w: &Window<f64, N>) -> Option<f64>` (None if empty).

@@starter
use std::collections::VecDeque;

struct Window<T, const N: usize> {
    values: VecDeque<T>,
}

impl<T, const N: usize> Window<T, N> {
    fn new() -> Self {
        todo!()
    }

    fn push(&mut self, value: T) {
        todo!()
    }

    fn is_full(&self) -> bool {
        todo!()
    }

    fn iter(&self) -> impl Iterator<Item = &T> {
        self.values.iter()
    }
}

fn window_mean<const N: usize>(w: &Window<f64, N>) -> Option<f64> {
    todo!()
}

@@solution
use std::collections::VecDeque;

struct Window<T, const N: usize> {
    values: VecDeque<T>,
}

impl<T, const N: usize> Window<T, N> {
    fn new() -> Self {
        Window { values: VecDeque::with_capacity(N) }
    }

    fn push(&mut self, value: T) {
        if self.values.len() == N {
            self.values.pop_front();
        }
        self.values.push_back(value);
    }

    fn is_full(&self) -> bool {
        self.values.len() == N
    }

    fn iter(&self) -> impl Iterator<Item = &T> {
        self.values.iter()
    }
}

fn window_mean<const N: usize>(w: &Window<f64, N>) -> Option<f64> {
    let count = w.iter().count();
    if count == 0 {
        return None;
    }
    Some(w.iter().sum::<f64>() / count as f64)
}

@@tests
/// Keeps only the last N values
#[test]
fn keeps_last() {
    let mut w: Window<u32, 3> = Window::new();
    for v in 1..=5 {
        w.push(v);
    }
    assert!(w.is_full());
    assert_eq!(w.iter().copied().collect::<Vec<_>>(), vec![3, 4, 5]);
}

/// Works with non-Copy types
#[test]
fn strings() {
    let mut w: Window<String, 2> = Window::new();
    w.push("a".into());
    assert!(!w.is_full());
    w.push("b".into());
    w.push("c".into());
    assert_eq!(w.iter().cloned().collect::<Vec<_>>(), vec!["b".to_string(), "c".to_string()]);
}

/// Mean of the window
#[test]
fn mean() {
    let mut w: Window<f64, 2> = Window::new();
    assert_eq!(window_mean(&w), None);
    w.push(1.0);
    w.push(2.0);
    w.push(4.0);
    assert_eq!(window_mean(&w), Some(3.0));
}

@@hint
In `push`, if `self.values.len() == N`, call `pop_front()` before `push_back(value)`.
:::

:::exercise prust-cp-scheduler A tiny task scheduler
Firmware often runs several jobs at different rates from one loop. Write a `Scheduler` that holds tasks as `Box<dyn FnMut(u64) -> Option<String>>` with a period in milliseconds:

- `add(&mut self, period_ms: u64, task: Box<dyn FnMut(u64) -> Option<String>>)`
- `run_until(&mut self, end_ms: u64) -> Vec<String>`: for every millisecond `t` from 1 to `end_ms` inclusive, call each task whose period divides `t` (in the order they were added), passing `t`. Collect every `Some(message)` returned, in order.

@@starter
struct Scheduler {
    tasks: Vec<(u64, Box<dyn FnMut(u64) -> Option<String>>)>,
}

impl Scheduler {
    fn new() -> Scheduler {
        Scheduler { tasks: Vec::new() }
    }

    fn add(&mut self, period_ms: u64, task: Box<dyn FnMut(u64) -> Option<String>>) {
        todo!()
    }

    fn run_until(&mut self, end_ms: u64) -> Vec<String> {
        todo!()
    }
}

@@solution
struct Scheduler {
    tasks: Vec<(u64, Box<dyn FnMut(u64) -> Option<String>>)>,
}

impl Scheduler {
    fn new() -> Scheduler {
        Scheduler { tasks: Vec::new() }
    }

    fn add(&mut self, period_ms: u64, task: Box<dyn FnMut(u64) -> Option<String>>) {
        self.tasks.push((period_ms, task));
    }

    fn run_until(&mut self, end_ms: u64) -> Vec<String> {
        let mut log = Vec::new();
        for t in 1..=end_ms {
            for (period, task) in self.tasks.iter_mut() {
                if t % *period == 0 {
                    if let Some(message) = task(t) {
                        log.push(message);
                    }
                }
            }
        }
        log
    }
}

@@tests
/// Runs tasks at their own rates, in order
#[test]
fn rates() {
    let mut s = Scheduler::new();
    s.add(250, Box::new(|t| Some(format!("blink@{t}"))));
    s.add(500, Box::new(|t| Some(format!("sensor@{t}"))));
    assert_eq!(
        s.run_until(500),
        vec!["blink@250", "blink@500", "sensor@500"]
    );
}

/// Tasks can keep state and stay quiet
#[test]
fn stateful() {
    let mut s = Scheduler::new();
    let mut count = 0;
    s.add(100, Box::new(move |_| {
        count += 1;
        if count % 3 == 0 { Some(format!("third call ({count})")) } else { None }
    }));
    assert_eq!(s.run_until(700), vec!["third call (3)", "third call (6)"]);
}

@@hint
`add` just pushes `(period_ms, task)`. In `run_until`, loop `for t in 1..=end_ms`, then `for (period, task) in self.tasks.iter_mut()`; call a boxed closure with `task(t)`.
:::

## Errors, data and services

:::quiz prust-cp-quiz-services Concepts, continued
? A library crate's public function returns `anyhow::Result<Invoice>`. What's the review comment?
- [ ] None: anyhow is the standard error type
- [x] Return a thiserror enum, so callers can match on what went wrong without depending on anyhow
- [ ] Return `Box<dyn Error>` instead, which is the same
> anyhow suits applications, which mostly report errors; libraries need errors callers can act on.

? A JSON config with a misspelt key (`timout_ms`) loads without complaint, and the default timeout is used. What prevents this?
- [x] `#[serde(deny_unknown_fields)]` on the config struct
- [ ] `#[serde(default)]`
- [ ] Parsing it twice
> Unknown keys are ignored by default, which is right for messages you don't control and wrong for your own config files.

? When is a `macro_rules!` macro the right choice over a function?
- [ ] Whenever the code is used in more than two places
- [x] When a function can't do it: a variable number of arguments, generating items such as types or impls, or capturing syntax
- [ ] When the code must be fast, because macros are inlined
> Functions are easier to read, type-check and debug; the optimiser inlines them anyway.

? `let _ = cache.lock().unwrap(); cache_refresh();` What's wrong?
- [ ] Nothing
- [x] `let _ =` drops the guard immediately, so `cache_refresh` runs without the lock
- [ ] `lock()` can't be called on a cache
> Bind it to a name (`let _guard = ...`) to keep it for the scope.

? One thread locks `accounts` then `ledger`; another locks `ledger` then `accounts`. What can happen?
- [ ] A data race
- [x] A deadlock, fixed by always taking the two locks in one agreed order
- [ ] A compile error
> Rust prevents data races, not deadlocks.

? An axum handler computes a 200 ms risk score on the CPU for every request, and other endpoints slow down. What's the fix?
- [x] Run the scoring in `spawn_blocking` (or on a rayon pool), keeping Tokio's worker threads free
- [ ] Wrap it in `tokio::time::timeout`
- [ ] Use a `tokio::sync::Mutex`
> Long stretches without an `.await` block every task on that worker thread.

? Two clients book the same slot at the same moment. Which layer should guarantee only one succeeds?
- [ ] The handler, with a check before inserting
- [x] The database, with a UNIQUE constraint whose violation the storage layer maps to a 409
- [ ] The load balancer
> Check-then-insert races; a constraint is atomic across every replica.

? A Rust rewrite is slower than the Python original in a colleague's benchmark. What's the first question?
- [x] Was it built with `--release`?
- [ ] Is the code using `unsafe`?
- [ ] Is the machine's CPU modern enough?
> Debug builds can be many times slower than release builds.

? Your library adds a field to a public struct with all-public fields and no `#[non_exhaustive]`. Version 2.3.1 becomes:
- [ ] 2.3.2
- [ ] 2.4.0
- [x] 3.0.0
> Code that builds the struct with a literal stops compiling. cargo-semver-checks catches this in CI.
:::

:::exercise prust-cp-ledger-import Import a ledger with useful errors
A bank's batch job imports transactions as JSON lines:

`{"account": "GB-0042", "kind": "debit", "amount": "12.50"}`

Write `import(text: &str) -> Result<BTreeMap<String, i64>, ImportError>` returning each account's balance in pence, starting from 0, with lines applied in order:

- read `amount` through `#[serde(deserialize_with = "deserialize_pence")]` using the provided `pence_from_text` (write `deserialize_pence`, turning its error into a serde error with `serde::de::Error::custom`); `kind` is `"credit"` or `"debit"`;
- skip blank lines;
- a line that doesn't deserialise is `ImportError::BadLine { line, source }` (1-based), keeping the `serde_json::Error` as the **source**, not in the message;
- a debit that would take an account below 0 is `ImportError::Overdrawn { line, account }`.

@@starter
use serde::{Deserialize, Deserializer};
use std::collections::BTreeMap;
use thiserror::Error;

/// "12.50" -> 1250. At most two decimal places; no signs.
fn pence_from_text(text: &str) -> Result<i64, String> {
    let (whole, frac) = text.split_once('.').unwrap_or((text, ""));
    let digits = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    if !digits(whole) || frac.len() > 2 || (!frac.is_empty() && !digits(frac)) {
        return Err(format!("{text:?} isn't an amount like 12.50"));
    }
    let whole: i64 = whole.parse().map_err(|_| format!("{text:?} is too large"))?;
    let frac: i64 = format!("{frac:0<2}").parse().unwrap_or(0);
    whole.checked_mul(100).and_then(|p| p.checked_add(frac)).ok_or_else(|| format!("{text:?} is too large"))
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Kind {
    Credit,
    Debit,
}

#[derive(Debug, Deserialize)]
struct Transaction {
    account: String,
    kind: Kind,
    amount: i64,          // add the deserialize_with attribute
}

#[derive(Debug, Error)]
enum ImportError {
    #[error("line {line}: invalid transaction")]
    BadLine { line: usize, source: serde_json::Error },
    #[error("line {line}: account {account} would be overdrawn")]
    Overdrawn { line: usize, account: String },
}

fn import(text: &str) -> Result<BTreeMap<String, i64>, ImportError> {
    todo!()
}

@@solution
use serde::{Deserialize, Deserializer};
use std::collections::BTreeMap;
use thiserror::Error;

/// "12.50" -> 1250. At most two decimal places; no signs.
fn pence_from_text(text: &str) -> Result<i64, String> {
    let (whole, frac) = text.split_once('.').unwrap_or((text, ""));
    let digits = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    if !digits(whole) || frac.len() > 2 || (!frac.is_empty() && !digits(frac)) {
        return Err(format!("{text:?} isn't an amount like 12.50"));
    }
    let whole: i64 = whole.parse().map_err(|_| format!("{text:?} is too large"))?;
    let frac: i64 = format!("{frac:0<2}").parse().unwrap_or(0);
    whole.checked_mul(100).and_then(|p| p.checked_add(frac)).ok_or_else(|| format!("{text:?} is too large"))
}

fn deserialize_pence<'de, D: Deserializer<'de>>(deserializer: D) -> Result<i64, D::Error> {
    let text = String::deserialize(deserializer)?;
    pence_from_text(&text).map_err(serde::de::Error::custom)
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Kind {
    Credit,
    Debit,
}

#[derive(Debug, Deserialize)]
struct Transaction {
    account: String,
    kind: Kind,
    #[serde(deserialize_with = "deserialize_pence")]
    amount: i64,
}

#[derive(Debug, Error)]
enum ImportError {
    #[error("line {line}: invalid transaction")]
    BadLine { line: usize, source: serde_json::Error },
    #[error("line {line}: account {account} would be overdrawn")]
    Overdrawn { line: usize, account: String },
}

fn import(text: &str) -> Result<BTreeMap<String, i64>, ImportError> {
    let mut balances = BTreeMap::new();
    for (i, raw) in text.lines().enumerate() {
        let line = i + 1;
        if raw.trim().is_empty() {
            continue;
        }
        let t: Transaction = serde_json::from_str(raw).map_err(|source| ImportError::BadLine { line, source })?;
        let balance = balances.entry(t.account.clone()).or_insert(0i64);
        match t.kind {
            Kind::Credit => *balance += t.amount,
            Kind::Debit => {
                if *balance < t.amount {
                    return Err(ImportError::Overdrawn { line, account: t.account });
                }
                *balance -= t.amount;
            }
        }
    }
    Ok(balances)
}

@@tests
use std::error::Error as _;

/// Balances per account, in pence
#[test]
fn balances() {
    let text = r#"{"account": "GB-0042", "kind": "credit", "amount": "100"}

{"account": "GB-0042", "kind": "debit", "amount": "12.5"}
{"account": "GB-0007", "kind": "credit", "amount": "0.99"}"#;
    let b = import(text).unwrap();
    assert_eq!(b, BTreeMap::from([("GB-0007".to_string(), 99), ("GB-0042".to_string(), 8750)]));
}

/// A bad line reports its number, with the serde error as the source
#[test]
fn bad_line() {
    let text = "{\"account\": \"A\", \"kind\": \"credit\", \"amount\": \"5\"}\n{\"account\": \"A\", \"kind\": \"refund\", \"amount\": \"5\"}";
    let err = import(text).unwrap_err();
    assert!(matches!(err, ImportError::BadLine { line: 2, .. }), "{err:?}");
    assert_eq!(err.to_string(), "line 2: invalid transaction");
    assert!(err.source().is_some(), "keep the serde_json::Error as the source");
}

/// Amounts go through pence_from_text
#[test]
fn amounts() {
    for bad in ["12.345", "-5", "1e3", "12,50", ""] {
        let text = format!("{{\"account\": \"A\", \"kind\": \"credit\", \"amount\": \"{bad}\"}}");
        assert!(matches!(import(&text), Err(ImportError::BadLine { line: 1, .. })), "{bad:?} should be refused");
    }
    let number_not_text = r#"{"account": "A", "kind": "credit", "amount": 12.5}"#;
    assert!(import(number_not_text).is_err(), "amounts must be strings, never floats");
}

/// Overdrafts stop the import at that line
#[test]
fn overdrawn() {
    let text = "{\"account\": \"A\", \"kind\": \"credit\", \"amount\": \"10\"}\n{\"account\": \"A\", \"kind\": \"debit\", \"amount\": \"10.01\"}";
    let err = import(text).unwrap_err();
    assert!(matches!(&err, ImportError::Overdrawn { line: 2, account } if account == "A"), "{err:?}");
}

@@hint
`deserialize_pence` reads a `String` with `String::deserialize(deserializer)?`, then `pence_from_text(&text).map_err(serde::de::Error::custom)`.

@@hint
A field named `source` is treated as the error's source by thiserror automatically. In `import`, `.map_err(|source| ImportError::BadLine { line, source })?` keeps it.
:::

:::exercise prust-cp-rate-limiter A rate limiter shared by threads
An SMS gateway allows each customer a burst of `capacity` messages, refilled at `per_second` messages per second (a **token bucket**). Write `RateLimiter::check(&self, customer: &str, now: Instant) -> Result<(), Duration>`:

- each customer has their own bucket, starting full;
- before checking, add `elapsed seconds × per_second` tokens since that bucket was last updated, up to `capacity`;
- if at least one token is left, take it and return `Ok(())`;
- otherwise return `Err(wait)`: how long until one token is available.

The current time is passed in (an injected clock), so tests can move time forward without sleeping. `check` takes `&self`, so many threads can share one limiter: keep the buckets behind a `Mutex`.

@@starter
use std::collections::HashMap;
use std::sync::Mutex;
use std::time::{Duration, Instant};

struct Bucket {
    tokens: f64,
    updated: Instant,
}

struct RateLimiter {
    capacity: f64,
    per_second: f64,
    buckets: Mutex<HashMap<String, Bucket>>,
}

impl RateLimiter {
    fn new(capacity: u32, per_second: u32) -> RateLimiter {
        RateLimiter { capacity: capacity as f64, per_second: per_second as f64, buckets: Mutex::new(HashMap::new()) }
    }

    fn check(&self, customer: &str, now: Instant) -> Result<(), Duration> {
        todo!()
    }
}

@@solution
use std::collections::HashMap;
use std::sync::Mutex;
use std::time::{Duration, Instant};

struct Bucket {
    tokens: f64,
    updated: Instant,
}

struct RateLimiter {
    capacity: f64,
    per_second: f64,
    buckets: Mutex<HashMap<String, Bucket>>,
}

impl RateLimiter {
    fn new(capacity: u32, per_second: u32) -> RateLimiter {
        RateLimiter { capacity: capacity as f64, per_second: per_second as f64, buckets: Mutex::new(HashMap::new()) }
    }

    fn check(&self, customer: &str, now: Instant) -> Result<(), Duration> {
        let mut buckets = self.buckets.lock().unwrap();
        let bucket = match buckets.get_mut(customer) {
            Some(bucket) => bucket,
            None => buckets.entry(customer.to_string()).or_insert(Bucket { tokens: self.capacity, updated: now }),
        };
        let elapsed = now.saturating_duration_since(bucket.updated).as_secs_f64();
        bucket.tokens = (bucket.tokens + elapsed * self.per_second).min(self.capacity);
        bucket.updated = now;
        if bucket.tokens >= 1.0 {
            bucket.tokens -= 1.0;
            Ok(())
        } else {
            Err(Duration::from_secs_f64((1.0 - bucket.tokens) / self.per_second))
        }
    }
}

@@tests
use std::thread;

fn close(a: Duration, b: Duration) -> bool {
    a.abs_diff(b) < Duration::from_millis(1)
}

/// A full bucket allows a burst, then says how long to wait
#[test]
fn burst() {
    let limiter = RateLimiter::new(3, 1);
    let t0 = Instant::now();
    for _ in 0..3 {
        assert_eq!(limiter.check("acme", t0), Ok(()));
    }
    let wait = limiter.check("acme", t0).unwrap_err();
    assert!(close(wait, Duration::from_secs(1)), "{wait:?}");
}

/// Tokens refill over time, up to the capacity
#[test]
fn refills() {
    let limiter = RateLimiter::new(3, 2);
    let t0 = Instant::now();
    for _ in 0..3 {
        limiter.check("acme", t0).unwrap();
    }
    let later = t0 + Duration::from_millis(1_250);   // 2.5 tokens
    assert_eq!(limiter.check("acme", later), Ok(()));
    assert_eq!(limiter.check("acme", later), Ok(()));
    let wait = limiter.check("acme", later).unwrap_err();
    assert!(close(wait, Duration::from_millis(250)), "{wait:?}");
    let much_later = t0 + Duration::from_secs(60);
    for _ in 0..3 {
        assert_eq!(limiter.check("acme", much_later), Ok(()));
    }
    assert!(limiter.check("acme", much_later).is_err(), "never more than the capacity");
}

/// Customers have separate buckets
#[test]
fn separate() {
    let limiter = RateLimiter::new(1, 1);
    let t0 = Instant::now();
    assert_eq!(limiter.check("acme", t0), Ok(()));
    assert!(limiter.check("acme", t0).is_err());
    assert_eq!(limiter.check("globex", t0), Ok(()));
}

/// Eight threads share one limiter and get exactly the capacity
#[test]
fn threads() {
    let limiter = RateLimiter::new(50, 1);
    let t0 = Instant::now();
    let allowed: usize = thread::scope(|s| {
        let handles: Vec<_> = (0..8)
            .map(|_| s.spawn(|| (0..20).filter(|_| limiter.check("acme", t0).is_ok()).count()))
            .collect();
        handles.into_iter().map(|h| h.join().unwrap()).sum()
    });
    assert_eq!(allowed, 50);
}

@@hint
Lock the map once at the start of `check`. Get or create the customer's bucket (a new one is full, updated `now`), then add `elapsed × per_second` tokens with `.min(self.capacity)`.

@@hint
`now.saturating_duration_since(bucket.updated).as_secs_f64()` gives the elapsed seconds. The wait for one token is `(1.0 - tokens) / per_second` seconds: `Duration::from_secs_f64(...)`.
:::

:::exercise prust-cp-hedged-read The fastest replica wins
A product catalogue is stored on several replicas. To keep latency low, the service asks all of them at once and uses the **first successful** answer, cancelling the rest. Write `first_ok(replicas: Vec<Replica>, budget: Duration) -> Result<(String, String), Vec<String>>`:

- ask every replica concurrently with `fetch` (provided);
- return `Ok((replica name, answer))` from the first replica that succeeds, without waiting for the others (dropping a `JoinSet` aborts its tasks);
- if every replica fails, return `Err` with all their error messages, in the order they failed;
- if the `budget` runs out first, return `Err` with the messages collected so far plus `"timed out"`.

The tests use a paused clock, so they check timings exactly.

@@starter
use std::time::Duration;
use tokio::task::JoinSet;
use tokio::time::{sleep, timeout};

struct Replica {
    name: &'static str,
    delay_ms: u64,
    answer: Result<&'static str, &'static str>,
}

async fn fetch(replica: Replica) -> Result<(String, String), String> {
    sleep(Duration::from_millis(replica.delay_ms)).await;
    match replica.answer {
        Ok(a) => Ok((replica.name.to_string(), a.to_string())),
        Err(e) => Err(format!("{}: {e}", replica.name)),
    }
}

async fn first_ok(replicas: Vec<Replica>, budget: Duration) -> Result<(String, String), Vec<String>> {
    todo!()
}

@@solution
use std::time::Duration;
use tokio::task::JoinSet;
use tokio::time::{sleep, timeout};

struct Replica {
    name: &'static str,
    delay_ms: u64,
    answer: Result<&'static str, &'static str>,
}

async fn fetch(replica: Replica) -> Result<(String, String), String> {
    sleep(Duration::from_millis(replica.delay_ms)).await;
    match replica.answer {
        Ok(a) => Ok((replica.name.to_string(), a.to_string())),
        Err(e) => Err(format!("{}: {e}", replica.name)),
    }
}

async fn first_ok(replicas: Vec<Replica>, budget: Duration) -> Result<(String, String), Vec<String>> {
    let mut set = JoinSet::new();
    for replica in replicas {
        set.spawn(fetch(replica));
    }
    let mut errors = Vec::new();
    let race = async {
        while let Some(result) = set.join_next().await {
            match result {
                Ok(Ok(answer)) => return Some(answer),
                Ok(Err(message)) => errors.push(message),
                Err(e) => errors.push(format!("task failed: {e}")),
            }
        }
        None
    };
    match timeout(budget, race).await {
        Ok(Some(answer)) => Ok(answer),
        Ok(None) => Err(errors),
        Err(_) => {
            errors.push("timed out".to_string());
            Err(errors)
        }
    }
}

@@tests
use tokio::time::Instant;

fn r(name: &'static str, delay_ms: u64, answer: Result<&'static str, &'static str>) -> Replica {
    Replica { name, delay_ms, answer }
}

/// The first success wins, as soon as it arrives
#[tokio::test(start_paused = true)]
async fn fastest_success() {
    let start = Instant::now();
    let result = first_ok(vec![r("eu-1", 300, Ok("v7")), r("eu-2", 80, Err("disk error")), r("eu-3", 120, Ok("v7"))], Duration::from_secs(1)).await;
    assert_eq!(result, Ok(("eu-3".to_string(), "v7".to_string())));
    assert_eq!(start.elapsed(), Duration::from_millis(120), "don't wait for the slower replicas");
}

/// All failures are reported, in the order they happened
#[tokio::test(start_paused = true)]
async fn all_fail() {
    let result = first_ok(vec![r("a", 50, Err("down")), r("b", 10, Err("stale"))], Duration::from_secs(1)).await;
    assert_eq!(result, Err(vec!["b: stale".to_string(), "a: down".to_string()]));
}

/// The budget caps the wait
#[tokio::test(start_paused = true)]
async fn budget() {
    let start = Instant::now();
    let result = first_ok(vec![r("a", 20, Err("down")), r("b", 5_000, Ok("late"))], Duration::from_millis(200)).await;
    assert_eq!(result, Err(vec!["a: down".to_string(), "timed out".to_string()]));
    assert_eq!(start.elapsed(), Duration::from_millis(200));
}

/// No replicas: an empty error list
#[tokio::test(start_paused = true)]
async fn empty() {
    assert_eq!(first_ok(vec![], Duration::from_secs(1)).await, Err(vec![]));
}

@@hint
Spawn every `fetch` into a `JoinSet`, then loop on `join_next()` inside an `async` block that returns `Some(answer)` on the first success and `None` when the set is empty. Wrap that block in `timeout(budget, ...)`.

@@hint
Keep `errors` outside the async block and push into it from inside; after the timeout, the block has been dropped, so you can use `errors` again. Returning from `first_ok` drops the `JoinSet`, which aborts the replicas still running.
:::

## Phase 11 complete

You've covered the Rust that most professional work needs: traits and generics for flexible, zero-cost APIs; lifetimes; iterator pipelines; smart pointers and RAII guards; error types that callers can act on; serde for every data format; macros where they pay for themselves; threads, locks, atomics and worker pools; Tokio for services that wait on the network; an HTTP API with a database; profiling and performance; unsafe code and FFI; and a release process with CI and supply-chain checks. What remains is experience: reading large codebases, and the domain knowledge of whatever you build next. The two projects are a start; contributing to an open-source Rust project is the best next one.

Next, Phase 12 puts Rust to work on machine learning, and Phase 13 takes it onto a microcontroller.
