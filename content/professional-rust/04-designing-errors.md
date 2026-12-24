---
title: Designing errors
summary: The Error trait and source chains, From and ?, errors that callers can act on, thiserror for libraries and anyhow for applications, errors at module boundaries, and when to panic.
minutes: 75
kind: lesson
language: rust
crates: true
---

In [Error handling with Result](/learn/rust-foundations/error-handling) you learnt the mechanics: `Result`, `?`, an error enum with `Display`, and `From`. This lesson is about **design**: what an error type should contain, who it's for, and how errors change shape as they travel from the bottom of a program to the top.

Here's why it matters. A shop's checkout service calls a card payment gateway. That call can fail in very different ways:

- The network timed out. **Try again** in a moment; the customer shouldn't even notice.
- The bank declined the card. **Tell the customer**, politely, and don't retry: retrying a declined card can look like fraud.
- The gateway sent back something the code can't parse. That's **a bug or a changed API**, so alert an engineer, and show the customer a generic message.

If every failure is a `String`, the checkout code can only guess which case it's in by searching the text. If every failure panics, one bad response takes down the server. The error type is what lets the code make the right decision, and lets people understand what happened afterwards.

## What a good error type does

An error has three audiences, and a good type serves all of them:

1. **The calling code**, which needs to decide what to do. It needs something it can `match` on: an enum, or a method like `is_retryable()`.
2. **The person reading the message**: a user, or an engineer looking at a log. They need `Display`: a short, clear sentence.
3. **The engineer debugging it**, who needs the full story: *what* failed, *because of* what. That's the **source chain**: each error can point at the lower-level error that caused it.

## The Error trait and source chains

`std::error::Error` is a small trait:

```rust static
pub trait Error: Debug + Display {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        None
    }
}
```

`Debug + Display` means every error can be printed for developers and for people. `source` returns the error that caused this one, if there is one. Each source can have its own source, so errors form a chain, from the high-level "couldn't charge order 1182" down to "connection reset by peer".

Here's the gateway error, written by hand with the standard library only:

```rust
use std::error::Error;
use std::fmt;
use std::io;

#[derive(Debug)]
enum GatewayError {
    Timeout { after_ms: u64 },
    Network(io::Error),
    Declined { reason: String },
    BadResponse { body: String },
}

impl fmt::Display for GatewayError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            GatewayError::Timeout { after_ms } => write!(f, "gateway timed out after {after_ms} ms"),
            GatewayError::Network(_) => write!(f, "network error talking to the gateway"),
            GatewayError::Declined { reason } => write!(f, "card declined: {reason}"),
            GatewayError::BadResponse { body } => {
                write!(f, "unreadable response from the gateway ({} bytes)", body.len())
            }
        }
    }
}

impl Error for GatewayError {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        match self {
            GatewayError::Network(e) => Some(e),     // the io::Error that caused it
            _ => None,
        }
    }
}

// A higher-level error that adds context: WHICH order failed.
#[derive(Debug)]
struct ChargeError {
    order_id: u64,
    cause: GatewayError,
}

impl fmt::Display for ChargeError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "couldn't charge order {}", self.order_id)
    }
}

impl Error for ChargeError {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        Some(&self.cause)
    }
}

/// Every message in the chain, outermost first, joined with ": ".
fn report(e: &dyn Error) -> String {
    let mut text = e.to_string();
    let mut current = e.source();
    while let Some(cause) = current {
        text.push_str(": ");
        text.push_str(&cause.to_string());
        current = cause.source();
    }
    text
}

fn main() {
    let reset = io::Error::new(io::ErrorKind::ConnectionReset, "connection reset by peer");
    let errors = [
        ChargeError { order_id: 1182, cause: GatewayError::Network(reset) },
        ChargeError { order_id: 1183, cause: GatewayError::Timeout { after_ms: 3_000 } },
        ChargeError { order_id: 1184, cause: GatewayError::Declined { reason: "insufficient funds".into() } },
        ChargeError { order_id: 1185, cause: GatewayError::BadResponse { body: "<html>502</html>".into() } },
    ];
    for e in &errors {
        println!("{}", report(e));
    }
}
```

Notice two conventions in the `Display` messages:

- **Lower case, no full stop**, and short. Messages get joined into chains like the ones above, so each should read as a fragment of a sentence. The standard library's own errors follow this style.
- **Don't repeat the source's message.** `Network` says "network error talking to the gateway", not "network error: connection reset by peer", because the reset is already returned by `source()`. If both did it, a chain report would print the reset twice. Choose one: return the cause from `source`, *or* include its text in your message, never both.

## Errors that callers can act on

The point of an enum is that callers can `match`. Often the most useful thing is a method that answers the caller's actual question, so the knowledge of which failures are temporary lives in one place:

```rust
#[derive(Debug)]
enum GatewayError {
    Timeout,
    Http { status: u16 },
    Declined { reason: String },
}

impl GatewayError {
    /// Worth trying again later? Timeouts, rate limits and server errors usually pass.
    fn is_retryable(&self) -> bool {
        match self {
            GatewayError::Timeout => true,
            GatewayError::Http { status } => *status == 429 || (500..=599).contains(status),
            GatewayError::Declined { .. } => false,
        }
    }
}

fn main() {
    let cases = [
        GatewayError::Timeout,
        GatewayError::Http { status: 503 },
        GatewayError::Http { status: 400 },
        GatewayError::Declined { reason: "card expired".into() },
    ];
    for e in &cases {
        println!("{e:?}: retry? {}", e.is_retryable());
        if let GatewayError::Declined { reason } = e {
            println!("  tell the customer: {reason}");
        }
    }
}
```

This is the difference between an error type designed for its callers and one designed only to be printed.

:::tip #[non_exhaustive] on public error enums
If your error enum is part of a library's public API, mark it `#[non_exhaustive]`. Callers outside your crate must then include a `_ =>` arm when they match, so you can add a new variant later without breaking their code. Adding a variant to an ordinary public enum is a breaking change.
:::

## From, ? and Box&lt;dyn Error&gt;

`?` calls `From::from` on the error, so an `impl From<LowLevel> for HighLevel` makes `?` convert automatically. That's the right tool when the conversion needs no extra information. When it does (like the order id above), use `map_err` at the point where you know it:

```rust static
let response = send(request).map_err(|cause| ChargeError { order_id, cause })?;
```

At the top of a program, or in a quick tool, you often don't need to match on errors at all, only report them. `Box<dyn Error + Send + Sync>` holds **any** error, and `?` converts anything that implements `Error` into it:

```rust
use std::error::Error;
use std::num::ParseIntError;

type BoxError = Box<dyn Error + Send + Sync>;

fn parse_amounts(text: &str) -> Result<Vec<u64>, BoxError> {
    let mut amounts = Vec::new();
    for word in text.split_whitespace() {
        amounts.push(word.parse::<u64>()?);          // ParseIntError -> BoxError
    }
    if amounts.is_empty() {
        return Err("no amounts given".into());       // a &str becomes an error too
    }
    Ok(amounts)
}

fn main() {
    println!("{:?}", parse_amounts("1299 450"));
    for text in ["12 x", ""] {
        let e = parse_amounts(text).unwrap_err();
        // You can still ask "is it this type?" at run time:
        let kind = if e.downcast_ref::<ParseIntError>().is_some() { "parse error" } else { "other" };
        println!("{e} ({kind})");
    }
}
```

The `+ Send + Sync` matters: without it the error can't be sent to another thread, or returned from a Tokio task. Write it from the start.

## thiserror: error types for libraries

Writing `Display`, `Error::source` and `From` by hand is repetitive. The [`thiserror`](https://docs.rs/thiserror) crate derives them. This is the gateway error again, in much less code:

```rust
use std::error::Error as _;     // brings .source() into scope
use std::io;
use thiserror::Error;

#[derive(Debug, Error)]
enum GatewayError {
    #[error("gateway timed out after {after_ms} ms")]
    Timeout { after_ms: u64 },

    #[error("network error talking to the gateway")]
    Network(#[from] io::Error),                  // #[from]: source() AND From<io::Error>

    #[error("card declined: {reason}")]
    Declined { reason: String },
}

#[derive(Debug, Error)]
#[error("couldn't charge order {order_id}")]
struct ChargeError {
    order_id: u64,
    #[source]                                    // source() returns this field
    cause: GatewayError,
}

fn send() -> Result<String, GatewayError> {
    let failure = io::Error::new(io::ErrorKind::ConnectionReset, "connection reset by peer");
    Err(failure)?          // io::Error -> GatewayError, thanks to #[from]
}

fn charge(order_id: u64) -> Result<String, ChargeError> {
    send().map_err(|cause| ChargeError { order_id, cause })
}

fn main() {
    let e = charge(1182).unwrap_err();
    println!("{e}");
    let mut cause = e.source();
    while let Some(c) = cause {
        println!("  because: {c}");
        cause = c.source();
    }
    let timeout = GatewayError::Timeout { after_ms: 3_000 };
    println!("{timeout}");
    let declined = GatewayError::Declined { reason: "card expired".into() };
    println!("{declined}");
}
```

The generated code is exactly what you'd write by hand; thiserror doesn't appear in your public API, so callers don't need it. A field named `source` is treated as the source automatically, and `#[error(transparent)]` forwards both the message and the source to the wrapped error, for variants that add nothing.

## anyhow: errors for applications

In an application binary, most errors are only ever reported, never matched on. Defining an enum for every layer would be busywork. The [`anyhow`](https://docs.rs/anyhow) crate gives you one error type, `anyhow::Error` (a better `Box<dyn Error + Send + Sync>`), and a way to add **context** as errors travel upwards:

```rust
use anyhow::{bail, Context, Result};
use std::collections::HashMap;

fn parse_limits(text: &str) -> Result<HashMap<String, u64>> {
    let mut limits = HashMap::new();
    for (i, line) in text.lines().enumerate() {
        let (method, pence) = line
            .split_once('=')
            .with_context(|| format!("line {}: expected method = pence", i + 1))?;
        let method = method.trim();
        let pence: u64 = pence
            .trim()
            .parse()
            .with_context(|| format!("line {}: the limit for {method:?} isn't a whole number of pence", i + 1))?;
        if pence == 0 {
            bail!("line {}: a limit of 0 would block every {method} payment", i + 1);
        }
        limits.insert(method.to_string(), pence);
    }
    Ok(limits)
}

fn load(text: &str) -> Result<HashMap<String, u64>> {
    parse_limits(text).context("couldn't load payment limits from limits.conf")
}

fn main() {
    let ok = load("card = 500000\nbank_transfer = 2000000");
    println!("{:?}", ok.map(|limits| limits.len()));

    let err = load("card = 500000\nwallet = lots").unwrap_err();
    println!("{err}");          // the outermost message only
    println!("{err:#}");        // the whole chain on one line
    println!("{err:?}");        // the report you get when main returns this error
}
```

- `anyhow::Result<T>` is `Result<T, anyhow::Error>`. `?` converts any `std::error::Error + Send + Sync + 'static` into it.
- `.context("...")` and `.with_context(|| ...)` wrap the error in a new layer with your message; the original becomes its source. They work on `Option` too, turning `None` into an error. Use `with_context` when building the message costs something, so it only runs on failure.
- `bail!(...)` returns early with a new error; `anyhow!(...)` creates one; `ensure!(cond, ...)` bails if the condition is false.
- `{:#}` prints the chain on one line, ideal for logs. `{:?}` prints the multi-line "Caused by" report, which is what you see when `main` returns `anyhow::Result<()>` and fails.
- `err.downcast_ref::<T>()` and `err.chain()` let you look for a particular error type inside, when you really must.

**The rule of thumb:** libraries use **thiserror** (callers need to match on your errors, and shouldn't depend on anyhow), applications use **anyhow** (you mostly report errors, and you want context). A typical service uses both: thiserror enums in its internal modules, anyhow in `main` and the glue code.

## Errors at module boundaries

Errors change shape as they cross layers. Consider an order service with three layers: storage, the order logic, and the HTTP handler. Each layer should return errors **in its own vocabulary**:

- The storage layer talks about rows, connections and constraints.
- The order layer talks about orders: out of stock, payment declined, order not found. It *wraps* storage errors rather than exposing them, so callers don't need to know which database you use.
- The HTTP layer turns order errors into status codes and messages that are safe for the public, and logs the details for engineers.

```rust
use thiserror::Error;

#[derive(Debug, Error)]
enum StorageError {
    #[error("connection to {host} refused")]
    ConnectionRefused { host: String },
    #[error("no row with id {0}")]
    NotFound(u64),
}

#[derive(Debug, Error)]
enum OrderError {
    #[error("order {0} doesn't exist")]
    UnknownOrder(u64),
    #[error("only {available} left in stock")]
    OutOfStock { available: u32 },
    #[error("storage failure")]
    Storage(#[source] StorageError),
}

// Translate storage errors into the order layer's vocabulary.
impl From<StorageError> for OrderError {
    fn from(e: StorageError) -> Self {
        match e {
            StorageError::NotFound(id) => OrderError::UnknownOrder(id),   // meaningful to callers
            other => OrderError::Storage(other),                          // an internal failure
        }
    }
}

fn load_order(id: u64) -> Result<u32, StorageError> {
    match id {
        1 => Ok(3),
        2 => Err(StorageError::ConnectionRefused { host: "db-primary.internal:5432".into() }),
        _ => Err(StorageError::NotFound(id)),
    }
}

fn reserve(id: u64, quantity: u32) -> Result<(), OrderError> {
    let available = load_order(id)?;
    if quantity > available {
        return Err(OrderError::OutOfStock { available });
    }
    Ok(())
}

/// The HTTP boundary: a status code and a message that is safe to show anyone.
fn to_response(result: Result<(), OrderError>) -> (u16, String) {
    match result {
        Ok(()) => (200, "reserved".into()),
        Err(e @ OrderError::UnknownOrder(_)) => (404, e.to_string()),
        Err(e @ OrderError::OutOfStock { .. }) => (409, e.to_string()),
        Err(e @ OrderError::Storage(_)) => {
            // Engineers get the full chain in the logs; the public gets nothing internal.
            eprintln!("ERROR reserving stock: {e}: {}", std::error::Error::source(&e).unwrap());
            (503, "temporarily unavailable, please try again".into())
        }
    }
}

fn main() {
    for (id, quantity) in [(1, 2), (1, 5), (7, 1), (2, 1)] {
        println!("{:?}", to_response(reserve(id, quantity)));
    }
}
```

Two decisions here are worth copying. `NotFound` from storage becomes `UnknownOrder`, a business fact the HTTP layer maps to 404; a refused connection stays an opaque `Storage` failure, mapped to 503. And the database host name, which an attacker would love to see, appears only in the server's log, never in the response.

## When to panic

`Result` is for things that can go wrong in a correct program: bad input, missing files, networks, other people's services. A **panic** is for a bug: a broken invariant that means the program's own logic is wrong, where carrying on could do more damage than stopping.

- **Do panic** when an invariant you control is broken: an index your own code computed is out of range, a state machine reached a state that can't happen. Prefer `.expect("why this can't fail")` to `.unwrap()`, so the message explains the invariant to whoever sees it.
- **Don't panic** on anything that comes from outside: user input, files, network data, configuration, another service's response. Return an error.
- **`unwrap` is fine** in tests, examples and throwaway prototypes, and on values that truly can't fail (`"42".parse::<u8>().unwrap()` on a literal).
- **Panics stop at thread boundaries.** A panic unwinds the current thread only; `join` reports it as an `Err`. Web servers and job runners use this: one request's bug fails that request, not the whole process (Tokio does the same for tasks). Never let a panic cross into C code through FFI: catch it at the boundary with `std::panic::catch_unwind` and return an error code instead ([Unsafe Rust and FFI](/learn/professional-rust/unsafe-and-ffi) covers the boundary).

```rust
use std::thread;

fn main() {
    let worker = thread::spawn(|| {
        let batch: Vec<u32> = vec![];
        let first = batch.first().expect("the scheduler never sends an empty batch");
        println!("processing from {first}");
    });
    match worker.join() {
        Ok(()) => println!("batch done"),
        Err(_) => println!("the worker panicked; the service keeps running and reports it"),
    }
}
```

The panic message, including the `expect` text, appears on standard error. On microcontrollers, panics usually stop or reset the device (`panic = "abort"` or a `panic-halt`-style handler), so the same rules apply with higher stakes.

## Common mistakes

- **Losing the cause.** `.map_err(|_| MyError::Parse)` throws the original error away. Keep it as a source: `.map_err(|e| MyError::Parse { line, source: e })`.
- **Stringly typed errors** (`Result<T, String>`) in code that others call. Callers end up matching on message text, which breaks the day someone fixes a typo.
- **One giant error enum for a whole crate.** Every function then appears to fail in 30 ways. Prefer an error type per module or per operation, with only the variants that can actually happen.
- **Logging and returning.** If every layer logs the error *and* returns it, one failure produces five log lines. Log once, at the boundary that handles it.
- **anyhow in a library's public API.** Callers can no longer match on your errors. Keep anyhow for binaries.
- **Leaking internals in user-facing messages:** host names, SQL, file paths, stack traces. Log them; show a generic message and, ideally, a request id that links the two.
- **Forgetting `Send + Sync`** on boxed errors, then discovering it when the code moves into a thread or async task.

## How it's done at work

Most Rust codebases follow the split above: `thiserror` in library crates and internal modules, `anyhow` (or its cousin `eyre`) in binaries. Errors are logged with their full chain using the `tracing` crate at the point where they're handled, and services return structured error bodies with a stable error code that clients can match on, rather than a message.

What reviewers look for: can the caller tell the failures it needs to handle apart? Is the source kept? Do messages follow the lower-case, no-duplication style? Is there a `panic!`, `unwrap` or `expect` on data from outside? And at public boundaries: does anything internal leak, and is the enum `#[non_exhaustive]` if the crate is published?

## Practice

This lesson's exercises may use the `thiserror` and `anyhow` crates.

:::exercise prust-err-chain Follow the source chain
`ConfigError` has a `Display` implementation already. Finish the rest:

- Implement `Error::source` so that `BadPort` returns its `ParseIntError` and `Missing` returns `None`.
- Write `parse_port(value: &str) -> Result<u16, ConfigError>`: trim the value; an empty value is `Missing("port")`; otherwise parse it, keeping the `ParseIntError` as the source of a `BadPort` (with the trimmed value).
- Write `chain(e: &dyn Error) -> Vec<String>`: the message of `e` and of every source below it, outermost first.

@@starter
use std::error::Error;
use std::fmt;
use std::num::ParseIntError;

#[derive(Debug)]
enum ConfigError {
    Missing(String),
    BadPort { value: String, source: ParseIntError },
}

impl fmt::Display for ConfigError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            ConfigError::Missing(key) => write!(f, "missing setting {key:?}"),
            ConfigError::BadPort { value, .. } => write!(f, "port {value:?} isn't a number"),
        }
    }
}

impl Error for ConfigError {
    // add source() here
}

fn parse_port(value: &str) -> Result<u16, ConfigError> {
    todo!()
}

fn chain(e: &dyn Error) -> Vec<String> {
    todo!()
}

@@solution
use std::error::Error;
use std::fmt;
use std::num::ParseIntError;

#[derive(Debug)]
enum ConfigError {
    Missing(String),
    BadPort { value: String, source: ParseIntError },
}

impl fmt::Display for ConfigError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            ConfigError::Missing(key) => write!(f, "missing setting {key:?}"),
            ConfigError::BadPort { value, .. } => write!(f, "port {value:?} isn't a number"),
        }
    }
}

impl Error for ConfigError {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        match self {
            ConfigError::Missing(_) => None,
            ConfigError::BadPort { source, .. } => Some(source),
        }
    }
}

fn parse_port(value: &str) -> Result<u16, ConfigError> {
    let value = value.trim();
    if value.is_empty() {
        return Err(ConfigError::Missing("port".to_string()));
    }
    value.parse().map_err(|source| ConfigError::BadPort { value: value.to_string(), source })
}

fn chain(e: &dyn Error) -> Vec<String> {
    let mut messages = vec![e.to_string()];
    let mut current = e.source();
    while let Some(cause) = current {
        messages.push(cause.to_string());
        current = cause.source();
    }
    messages
}

@@tests
/// Parses a port, trimming spaces
#[test]
fn parses() {
    assert_eq!(parse_port(" 8080 ").unwrap(), 8080);
}

/// An empty value is Missing, with no source
#[test]
fn missing() {
    let e = parse_port("  ").unwrap_err();
    assert!(matches!(e, ConfigError::Missing(ref key) if key == "port"), "got {e:?}");
    assert!(e.source().is_none());
}

/// A bad port keeps the ParseIntError as its source
#[test]
fn keeps_source() {
    let e = parse_port("80a").unwrap_err();
    let source = e.source().expect("BadPort should return its ParseIntError from source()");
    assert!(source.downcast_ref::<ParseIntError>().is_some());
}

/// The chain of a bad port has two messages
#[test]
fn chain_of_two() {
    let e = parse_port("80a").unwrap_err();
    assert_eq!(chain(&e), vec!["port \"80a\" isn't a number".to_string(), "invalid digit found in string".to_string()]);
}

/// Too large for a u16 is a bad port too
#[test]
fn too_large() {
    let e = parse_port("70000").unwrap_err();
    assert_eq!(chain(&e)[1], "number too large to fit in target type");
}

/// An error with no source has a chain of one
#[test]
fn chain_of_one() {
    let e = "x".parse::<u8>().unwrap_err();
    assert_eq!(chain(&e), vec!["invalid digit found in string".to_string()]);
}

@@hint
`fn source(&self) -> Option<&(dyn Error + 'static)> { match self { ConfigError::BadPort { source, .. } => Some(source), _ => None } }`.

@@hint
In `parse_port`, `value.parse().map_err(|source| ConfigError::BadPort { value: value.to_string(), source })` keeps the original error.

@@hint
For `chain`, start with `vec![e.to_string()]` and `let mut current = e.source();`, then `while let Some(cause) = current { ...; current = cause.source(); }`.
:::

:::exercise prust-err-classify Retry, decline or alert
A payment gateway client returns `GatewayError`. Write `action(&self) -> Action`:

- `Timeout` and `ConnectionReset` are temporary: `Retry`.
- `Http { status }`: `Retry` for 429 (rate limited) and 500 to 599; any other status means our request was wrong: `Bug`.
- `Declined`: `Decline` (never retry a declined card).
- `MalformedResponse`: `Bug`.

Then write `charge_with_retries(max_attempts, attempt)`, which calls the closure `attempt` until it succeeds. It returns `Ok` as soon as an attempt succeeds, returns an error at once if it isn't retryable, and gives up after `max_attempts` calls, returning the last error. It always makes at least one call, even if `max_attempts` is 0.

@@starter
#[derive(Debug, Clone, PartialEq)]
enum GatewayError {
    Timeout,
    ConnectionReset,
    Http { status: u16 },
    Declined { reason: String },
    MalformedResponse,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Action {
    Retry,
    Decline,
    Bug,
}

impl GatewayError {
    fn action(&self) -> Action {
        todo!()
    }
}

fn charge_with_retries<T>(
    max_attempts: u32,
    mut attempt: impl FnMut() -> Result<T, GatewayError>,
) -> Result<T, GatewayError> {
    todo!()
}

@@solution
#[derive(Debug, Clone, PartialEq)]
enum GatewayError {
    Timeout,
    ConnectionReset,
    Http { status: u16 },
    Declined { reason: String },
    MalformedResponse,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Action {
    Retry,
    Decline,
    Bug,
}

impl GatewayError {
    fn action(&self) -> Action {
        match self {
            GatewayError::Timeout | GatewayError::ConnectionReset => Action::Retry,
            GatewayError::Http { status } if *status == 429 || (500..=599).contains(status) => Action::Retry,
            GatewayError::Http { .. } => Action::Bug,
            GatewayError::Declined { .. } => Action::Decline,
            GatewayError::MalformedResponse => Action::Bug,
        }
    }
}

fn charge_with_retries<T>(
    max_attempts: u32,
    mut attempt: impl FnMut() -> Result<T, GatewayError>,
) -> Result<T, GatewayError> {
    let mut tries = 1;
    loop {
        match attempt() {
            Ok(value) => return Ok(value),
            Err(e) if e.action() == Action::Retry && tries < max_attempts => tries += 1,
            Err(e) => return Err(e),
        }
    }
}

@@tests
/// Each failure gets the right action
#[test]
fn actions() {
    assert_eq!(GatewayError::Timeout.action(), Action::Retry);
    assert_eq!(GatewayError::ConnectionReset.action(), Action::Retry);
    assert_eq!(GatewayError::Http { status: 429 }.action(), Action::Retry);
    assert_eq!(GatewayError::Http { status: 500 }.action(), Action::Retry);
    assert_eq!(GatewayError::Http { status: 599 }.action(), Action::Retry);
    assert_eq!(GatewayError::Http { status: 400 }.action(), Action::Bug);
    assert_eq!(GatewayError::Http { status: 404 }.action(), Action::Bug);
    assert_eq!(GatewayError::Declined { reason: "expired".into() }.action(), Action::Decline);
    assert_eq!(GatewayError::MalformedResponse.action(), Action::Bug);
}

/// Retries temporary failures until one succeeds
#[test]
fn retries_until_success() {
    let mut script = vec![Err(GatewayError::Timeout), Err(GatewayError::Http { status: 503 }), Ok("receipt-7")].into_iter();
    let mut calls = 0;
    let result = charge_with_retries(5, || {
        calls += 1;
        script.next().unwrap()
    });
    assert_eq!(result, Ok("receipt-7"));
    assert_eq!(calls, 3);
}

/// Never retries a declined card
#[test]
fn no_retry_on_decline() {
    let mut calls = 0;
    let result: Result<(), _> = charge_with_retries(5, || {
        calls += 1;
        Err(GatewayError::Declined { reason: "stolen".into() })
    });
    assert_eq!(result, Err(GatewayError::Declined { reason: "stolen".into() }));
    assert_eq!(calls, 1);
}

/// Gives up after max_attempts and returns the last error
#[test]
fn gives_up() {
    let mut calls = 0;
    let result: Result<(), _> = charge_with_retries(3, || {
        calls += 1;
        if calls < 3 { Err(GatewayError::Timeout) } else { Err(GatewayError::ConnectionReset) }
    });
    assert_eq!(result, Err(GatewayError::ConnectionReset));
    assert_eq!(calls, 3);
}

/// Always makes at least one call
#[test]
fn at_least_once() {
    let mut calls = 0;
    let result = charge_with_retries(0, || {
        calls += 1;
        Ok::<_, GatewayError>(42)
    });
    assert_eq!(result, Ok(42));
    assert_eq!(calls, 1);
}

@@hint
A guard handles the HTTP status range: `GatewayError::Http { status } if *status == 429 || (500..=599).contains(status) => Action::Retry`, then a second `Http { .. }` arm for everything else.

@@hint
In `charge_with_retries`, keep a counter starting at 1 and `loop { match attempt() { ... } }`. Retry only when `e.action() == Action::Retry` and the counter is below `max_attempts`; otherwise return the error.
:::

:::exercise prust-err-thiserror A library error with thiserror
A stock-import library reads lines of `sku,quantity` after a header line, and returns the total quantity. Give its `ImportError` the right messages with `thiserror`, and write `import`.

| Variant | Message (`Display`) | `source()` |
| --- | --- | --- |
| `MissingHeader` | `the file is empty: expected a header line` | none |
| `BadQuantity { line, source }` | `line 3: quantity isn't a whole number` | the `ParseIntError` |
| `TooLarge { line, quantity }` | `line 4: quantity 20000 is over the limit of 10000` | none |

`import(text: &str) -> Result<u64, ImportError>`: an empty text (no lines at all) is `MissingHeader`. Skip the header (line 1) and blank lines. The quantity is the text after the last comma, trimmed, parsed as a `u64`. A quantity over 10,000 is `TooLarge`. Line numbers count from 1.

@@starter
use std::num::ParseIntError;
use thiserror::Error;

#[derive(Debug, Error)]
enum ImportError {
    #[error("todo")]
    MissingHeader,
    #[error("todo")]
    BadQuantity { line: usize, source: ParseIntError },
    #[error("todo")]
    TooLarge { line: usize, quantity: u64 },
}

fn import(text: &str) -> Result<u64, ImportError> {
    todo!()
}

@@solution
use std::num::ParseIntError;
use thiserror::Error;

#[derive(Debug, Error)]
enum ImportError {
    #[error("the file is empty: expected a header line")]
    MissingHeader,
    #[error("line {line}: quantity isn't a whole number")]
    BadQuantity { line: usize, source: ParseIntError },
    #[error("line {line}: quantity {quantity} is over the limit of 10000")]
    TooLarge { line: usize, quantity: u64 },
}

fn import(text: &str) -> Result<u64, ImportError> {
    if text.lines().next().is_none() {
        return Err(ImportError::MissingHeader);
    }
    let mut total = 0;
    for (i, row) in text.lines().enumerate().skip(1) {
        let line = i + 1;
        if row.trim().is_empty() {
            continue;
        }
        let field = row.rsplit(',').next().unwrap_or(row).trim();
        let quantity: u64 = field.parse().map_err(|source| ImportError::BadQuantity { line, source })?;
        if quantity > 10_000 {
            return Err(ImportError::TooLarge { line, quantity });
        }
        total += quantity;
    }
    Ok(total)
}

@@tests
use std::error::Error as _;

/// Totals the rows after the header
#[test]
fn totals() {
    assert_eq!(import("sku,quantity\nA,40\n\nB, 2\n").unwrap(), 42);
    assert_eq!(import("sku,quantity").unwrap(), 0);
}

/// An empty file has no header
#[test]
fn empty() {
    let e = import("").unwrap_err();
    assert_eq!(e.to_string(), "the file is empty: expected a header line");
    assert!(e.source().is_none());
}

/// A bad quantity names the line and keeps the ParseIntError as the source
#[test]
fn bad_quantity() {
    let e = import("sku,quantity\nA,1\nB,lots\n").unwrap_err();
    assert_eq!(e.to_string(), "line 3: quantity isn't a whole number");
    let source = e.source().expect("BadQuantity should have a source");
    assert_eq!(source.to_string(), "invalid digit found in string");
}

/// Too large is an error with its own message and no source
#[test]
fn too_large() {
    let e = import("sku,quantity\nA,1\nB,2\nC,20000\n").unwrap_err();
    assert_eq!(e.to_string(), "line 4: quantity 20000 is over the limit of 10000");
    assert!(e.source().is_none());
    assert!(import("sku,quantity\nA,10000\n").is_ok());
}

@@hint
`#[error("line {line}: quantity isn't a whole number")]` can use the variant's named fields. A field called `source` is used as the error's source automatically.

@@hint
`row.rsplit(',').next()` gives the text after the last comma. `field.parse().map_err(|source| ImportError::BadQuantity { line, source })?` keeps the cause.
:::

:::exercise prust-err-boundary Errors at the HTTP boundary
A checkout application uses `anyhow` for its glue code. Errors arrive at the HTTP handler as an `anyhow::Error`, possibly wrapped in context layers, possibly with a `PaymentError` hidden inside another error's source chain.

Write `respond(result: anyhow::Result<String>) -> (u16, String)`:

- `Ok(receipt)`: `(200, receipt)`
- a `PaymentError::Declined { reason }` **anywhere in the chain**: `(402, "payment declined: <reason>")`
- a `PaymentError::InvalidAmount` anywhere in the chain: `(400, <that error's message>)`
- anything else: `(500, "internal error")`. Nothing from the error may appear in the body, because it can contain internal details. (Print the full chain with `eprintln!("{error:#}")` if you like: that's the log.)

@@starter
use thiserror::Error;

#[derive(Debug, Error)]
enum PaymentError {
    #[error("card declined: {reason}")]
    Declined { reason: String },
    #[error("amount must be between 1 and 1000000 pence, got {0}")]
    InvalidAmount(i64),
}

#[derive(Debug, Error)]
enum OrderError {
    #[error("payment failed")]
    Payment(#[from] PaymentError),
    #[error("database unavailable on {host}")]
    Database { host: String },
}

fn respond(result: anyhow::Result<String>) -> (u16, String) {
    todo!()
}

@@solution
use thiserror::Error;

#[derive(Debug, Error)]
enum PaymentError {
    #[error("card declined: {reason}")]
    Declined { reason: String },
    #[error("amount must be between 1 and 1000000 pence, got {0}")]
    InvalidAmount(i64),
}

#[derive(Debug, Error)]
enum OrderError {
    #[error("payment failed")]
    Payment(#[from] PaymentError),
    #[error("database unavailable on {host}")]
    Database { host: String },
}

fn respond(result: anyhow::Result<String>) -> (u16, String) {
    let error = match result {
        Ok(receipt) => return (200, receipt),
        Err(error) => error,
    };
    let payment = error.chain().find_map(|cause| cause.downcast_ref::<PaymentError>());
    match payment {
        Some(PaymentError::Declined { reason }) => (402, format!("payment declined: {reason}")),
        Some(e @ PaymentError::InvalidAmount(_)) => (400, e.to_string()),
        None => {
            eprintln!("internal error: {error:#}");
            (500, "internal error".to_string())
        }
    }
}

@@tests
use anyhow::Context;

/// Success passes the receipt through
#[test]
fn ok() {
    assert_eq!(respond(Ok("receipt 7".into())), (200, "receipt 7".to_string()));
}

/// A declined card is a 402 with the reason
#[test]
fn declined() {
    let result: anyhow::Result<String> = Err(PaymentError::Declined { reason: "insufficient funds".into() }.into());
    assert_eq!(respond(result), (402, "payment declined: insufficient funds".to_string()));
}

/// Context layers don't hide the payment error
#[test]
fn declined_with_context() {
    let result: anyhow::Result<String> =
        Err(PaymentError::Declined { reason: "card expired".into() }).context("charging order 7");
    assert_eq!(respond(result), (402, "payment declined: card expired".to_string()));
}

/// Nor does being the source of another error
#[test]
fn declined_inside_order_error() {
    let inner = OrderError::from(PaymentError::Declined { reason: "card reported stolen".into() });
    let result: anyhow::Result<String> = Err(inner).context("placing order 9");
    assert_eq!(respond(result), (402, "payment declined: card reported stolen".to_string()));
}

/// An invalid amount is a 400 with its message
#[test]
fn invalid_amount() {
    let result: anyhow::Result<String> = Err(PaymentError::InvalidAmount(-5)).context("validating basket");
    assert_eq!(respond(result), (400, "amount must be between 1 and 1000000 pence, got -5".to_string()));
}

/// Anything else is a 500 that reveals nothing internal
#[test]
fn internal() {
    let result: anyhow::Result<String> =
        Err(OrderError::Database { host: "db-primary.internal".into() }).context("saving receipt for order 12");
    let (status, body) = respond(result);
    assert_eq!(status, 500);
    assert!(!body.contains("db-primary") && !body.contains("order 12"), "the body leaks details: {body:?}");
    let other: anyhow::Result<String> = Err(anyhow::anyhow!("token abc123 rejected"));
    assert_eq!(respond(other), (500, "internal error".to_string()));
}

@@hint
`error.chain()` iterates over the error and all its sources, outermost first. `cause.downcast_ref::<PaymentError>()` returns `Some(&PaymentError)` if that layer is one.

@@hint
`let payment = error.chain().find_map(|cause| cause.downcast_ref::<PaymentError>());` then `match payment { Some(PaymentError::Declined { reason }) => ..., Some(e @ PaymentError::InvalidAmount(_)) => ..., None => ... }`.
:::

:::quiz prust-errors-check Quick check
? You're writing a library that parses invoices, used by three other teams. Which error type should its public functions return?
- [ ] `anyhow::Error`
- [ ] `String`
- [x] An enum deriving `thiserror::Error`, marked `#[non_exhaustive]`
> Callers need to match on what went wrong, and shouldn't have to depend on anyhow. `#[non_exhaustive]` lets you add variants later without breaking them.

? A function wraps a `ParseIntError` in `MyError::BadLine { line, source }`, returns it from `source()`, and its `Display` prints `line 4: invalid digit found in string`. What's the problem?
- [ ] Nothing
- [x] A chain report prints the ParseIntError's message twice
- [ ] `source` must return `None` for parse errors
> Either return the cause from `source()` or include its text in your message, never both.

? Your checkout service gets an HTTP 503 from the card gateway. What should the client code do?
- [x] Retry after a short wait, up to a limit
- [ ] Panic, because the gateway is broken
- [ ] Tell the customer their card was declined
> 503 means "temporarily unavailable". Encoding that in an `is_retryable` method keeps the decision in one place.

? Where does `.unwrap()` on `serde_json::from_str(&request_body)` belong?
- [ ] In the request handler, because the client should send valid JSON
- [x] Only in tests and prototypes: a bad request body must become a 400 error, not a panic
- [ ] Anywhere, because Rust catches panics automatically
> Data from outside the program is never a reason to panic.

? Every layer of your service logs an error and then returns it with `?`. What happens when the database goes down?
- [ ] One clear log line
- [x] The same failure is logged several times, once per layer, which makes incidents harder to read
- [ ] Nothing is logged
> Log once, where the error is handled (usually the outermost boundary), with the full chain.

? Why write `Box<dyn Error + Send + Sync>` rather than `Box<dyn Error>`?
- [ ] It's faster
- [x] So the error can be moved to another thread or returned from an async task
- [ ] `Box<dyn Error>` can't hold standard library errors
> Threads and Tokio tasks require `Send`; many APIs also require `Sync`.
:::

## What's next

With errors designed, the next step is [Lifetimes](/learn/professional-rust/lifetimes): how the compiler proves that the references inside your types (including borrowed error messages) are always valid. Errors come back in [Serde and data formats](/learn/professional-rust/serde-and-data-formats), where parsing and validating outside data is where most real errors start.
