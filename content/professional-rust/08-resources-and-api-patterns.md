---
title: Resources and API patterns
summary: Drop and RAII guards that clean up on every path, newtypes, typestate, builders and Default, the conversion traits From, Into, AsRef and TryFrom, Cow, and the conventions that make a Rust API pleasant to use.
minutes: 75
kind: lesson
language: rust
---

Some things must always be undone. A file opened must be closed, a database transaction must be committed or rolled back, a lock must be released, a laboratory sample taken out of a freezer must be logged back in. The hard part is "always": on the normal path, on the early `return`, and on every `?` in between.

Python solves this with `with` blocks and `try`/`finally`, and you have to remember to use them. Rust solves it with **ownership**: a value that represents a resource cleans up when it's dropped, and the compiler knows exactly when that is. This lesson starts there, then covers the patterns that turn a collection of types and functions into an API other people find easy to use and hard to misuse.

## Drop: code that runs when a value goes away

You've relied on this since [Ownership and moves](/learn/rust-foundations/ownership): when a `String` goes out of scope, its memory is freed. That's the `Drop` trait, and you can implement it for your own types:

```rust
struct Noisy(&'static str);

impl Drop for Noisy {
    fn drop(&mut self) {
        println!("drop {}", self.0);
    }
}

fn main() {
    let _a = Noisy("a");
    let _b = Noisy("b");
    {
        let _inner = Noisy("inner");
    }                                  // inner is dropped here
    let c = Noisy("c");
    drop(c);                           // drop early, explicitly
    let _ = Noisy("never named");      // `let _ =` drops it immediately!
    println!("end of main");
}                                      // then b, then a: reverse order of creation
```

The rules:

- A value is dropped when its owner goes out of scope, or earlier with `drop(value)`. A value that has been moved somewhere else isn't dropped here; its new owner drops it.
- Local variables are dropped in **reverse order** of declaration, so things created later (which may depend on earlier ones) go first. A struct's fields are dropped after the struct's own `drop`, in declaration order.
- `let _ = expr;` doesn't bind anything, so the value is dropped at once. `let _guard = expr;` keeps it alive until the end of the scope. Mixing these up is a classic bug with lock guards.
- `drop` can't return an error and shouldn't panic. If clean-up can fail (flushing a file, committing a transaction), provide an explicit method that returns a `Result`, and let `Drop` be the safety net.
- A type can't be both `Copy` and `Drop`: copies would mean several clean-ups.

## RAII guards

A type whose whole job is to release something when it's dropped is called a **guard**, and the pattern is called RAII ("resource acquisition is initialisation", a name from C++ that stuck). You've already used two: `MutexGuard` unlocks a mutex when dropped, and `File` closes its file.

Here's a temporary file that deletes itself, however the function exits:

```rust
use std::fs;
use std::io;
use std::path::PathBuf;

struct TempFile {
    path: PathBuf,
}

impl TempFile {
    fn create(name: &str, contents: &str) -> io::Result<TempFile> {
        let path = std::env::temp_dir().join(name);
        fs::write(&path, contents)?;
        Ok(TempFile { path })
    }
}

impl Drop for TempFile {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);   // ignore errors: nothing useful to do with them here
        println!("removed {}", self.path.display());
    }
}

fn count_rows(name: &str, contents: &str) -> io::Result<usize> {
    let file = TempFile::create(name, contents)?;
    let text = fs::read_to_string(&file.path)?;
    if text.trim().is_empty() {
        return Err(io::Error::other("export is empty"));   // early return: still removed
    }
    Ok(text.lines().count())
}                                                          // normal return: removed here

fn main() {
    println!("{:?}", count_rows("export-a.csv", "id,total\n1,1299\n2,450\n"));
    println!("{:?}", count_rows("export-b.csv", "   "));
}
```

The guard pattern gets most interesting when the clean-up depends on how things went. A database transaction should be **rolled back** unless it was explicitly **committed**. Real database libraries (SQLx, Diesel, rusqlite) all work like this: their `Transaction` type rolls back in `Drop`, and `commit(self)` takes the transaction **by value**, so after committing you can't use it again, and its `Drop` knows not to roll back. You'll build one in the first exercise.

## Newtypes: types that carry meaning

A **newtype** is a struct with one field, used to give a plain value its own type. You met it in [Structs and methods](/learn/rust-foundations/structs-and-methods) as `Celsius(f64)`. In an API it does three jobs:

- **Stops mix-ups.** `fn refund(order: OrderId, customer: CustomerId)` can't be called with the arguments swapped, though both are `u64` inside.
- **Guarantees validity.** With a private field and a validating constructor, every value of the type is valid, so functions that receive one never check again. This is "parse, don't validate" from the Phase 10 project.
- **Hides the representation.** You can change `SampleId` from a `String` to a `[u8; 9]` later without breaking callers.

It costs nothing at run time: a newtype has exactly the same size and layout as its field.

## Conversions: From, Into, TryFrom and AsRef

The standard library's conversion traits are how a Rust API says "you can make one of these from one of those":

| Trait | Means | Use it for |
| --- | --- | --- |
| `From<T>` / `Into<T>` | an infallible conversion | wrapping, widening, building errors for `?` |
| `TryFrom<T>` / `TryInto<T>` | a conversion that can fail | validated newtypes, narrowing numbers |
| `AsRef<T>` | a cheap borrowed view as `&T` | parameters that accept several types |
| `Borrow<T>` | like `AsRef`, plus hashing and equality agree | looking up a `HashMap<String, _>` with a `&str` |

Implement `From` (you get `Into` for free) and `TryFrom` (you get `TryInto`). Then use them to make parameters flexible:

- `fn new(name: impl Into<String>)` accepts a `&str` or a `String`. The caller doesn't need `.to_string()`, and if they already have a `String` it's moved in without a copy.
- `fn open(path: impl AsRef<Path>)` accepts `&str`, `String`, `&Path` and `PathBuf`, which is exactly what `std::fs` does.

## Cow: borrow when you can, own when you must

Many functions *usually* return their input unchanged, and only sometimes need to build something new: normalising phone numbers, escaping HTML, masking card numbers in log lines. Returning `String` means allocating a copy every time, even when nothing changed. `std::borrow::Cow` ("clone on write") is an enum that holds either a borrowed value or an owned one:

```rust
use std::borrow::Cow;

/// UK mobile numbers to the international form: "07700 900123" -> "+447700900123".
fn normalise_phone(input: &str) -> Cow<'_, str> {
    if input.starts_with("+44") && !input.contains(' ') {
        return Cow::Borrowed(input);                    // already fine: no allocation
    }
    let digits: String = input.chars().filter(|c| c.is_ascii_digit()).collect();
    match digits.strip_prefix('0') {
        Some(rest) => Cow::Owned(format!("+44{rest}")),
        None => Cow::Owned(format!("+{digits}")),
    }
}

fn main() {
    for number in ["+447700900123", "07700 900123", "+44 7700 900123"] {
        let n = normalise_phone(number);
        let kind = match &n {
            Cow::Borrowed(_) => "borrowed",
            Cow::Owned(_) => "owned",
        };
        println!("{number:>16} -> {n} ({kind})");
    }
}
```

A `Cow<str>` dereferences to `&str`, so callers use it like any string, and `.into_owned()` turns it into a `String` when they need one. Use `Cow` where profiling shows allocations matter, or where most inputs need no change, such as a hot logging path. In ordinary code, returning `String` is simpler and fine.

## Default, builders and #[must_use]

Configuration structs often have many fields with sensible defaults. `Default` provides them, and **struct update syntax** fills in the rest:

```rust
#[derive(Debug, Clone)]
struct RetryPolicy {
    max_attempts: u32,
    base_delay_ms: u64,
    max_delay_ms: u64,
    jitter: bool,
}

impl Default for RetryPolicy {
    fn default() -> Self {
        RetryPolicy { max_attempts: 3, base_delay_ms: 100, max_delay_ms: 10_000, jitter: true }
    }
}

impl RetryPolicy {
    /// How long to wait before retry number `attempt`, or None to give up.
    fn delay_ms(&self, attempt: u32) -> Option<u64> {
        if attempt >= self.max_attempts {
            return None;
        }
        Some((self.base_delay_ms << attempt).min(self.max_delay_ms))
    }
}

fn main() {
    let standard = RetryPolicy::default();
    let patient = RetryPolicy { max_attempts: 10, ..Default::default() };   // the rest from default()
    println!("{standard:?}");
    println!("{patient:?}");
    let delays: Vec<Option<u64>> = (0..4).map(|n| standard.delay_ms(n)).collect();
    println!("standard: {delays:?}, jitter {}", standard.jitter);
    println!("patient, 9th retry: {:?}", patient.delay_ms(8));
}
```

When construction involves validation, optional parts or many arguments, use a **builder**: a separate type with one method per setting, each taking `self` and returning it, so calls chain, and a final `build()` that checks everything and returns a `Result`. You'll write one in the third exercise. Mark the builder type `#[must_use]`, so that a forgotten `.build()` gives a compiler warning instead of silently doing nothing. `#[must_use]` is also worth adding to functions whose result is the whole point, like a `with_vat(&self) -> Pence` that doesn't change `self`.

## Typestate: let the compiler check the order of operations

Some operations only make sense in a particular order: you can't ship an order that hasn't been paid for, or read from a pin configured as an output. The **typestate** pattern puts the state in the type, so the wrong order doesn't compile:

```rust
use std::marker::PhantomData;

struct Draft;
struct Paid;

struct Order<State> {
    id: u64,
    total_pence: u64,
    state: PhantomData<State>,      // zero-sized: records the state in the type only
}

impl Order<Draft> {
    fn new(id: u64, total_pence: u64) -> Self {
        Order { id, total_pence, state: PhantomData }
    }
    fn pay(self) -> Order<Paid> {   // consumes the draft, returns a paid order
        println!("charging {} pence for order {}", self.total_pence, self.id);
        Order { id: self.id, total_pence: self.total_pence, state: PhantomData }
    }
}

impl Order<Paid> {
    fn ship(&self) {
        println!("shipping order {}", self.id);
    }
}

fn main() {
    let order = Order::new(1182, 2_499);
    // order.ship();             // doesn't compile: no method `ship` on Order<Draft>
    let paid = order.pay();
    paid.ship();
    // order.pay();              // doesn't compile: `order` was moved by pay()
}
```

`PhantomData<State>` tells the compiler the struct is "about" `State` without storing one, so it takes no space. Because `pay` takes `self`, the draft can't be paid twice. Embedded HALs use exactly this for pins; see the typestate section of [Registers, HALs and drivers](/learn/embedded-systems/registers-hals-and-drivers). Use it where getting the order wrong is costly; for simple cases an enum state checked at run time is easier to work with.

## Worked example: a lab sample-tracking API

A pathology lab stores blood samples in freezers. Every time a sample leaves the freezer, the audit log must record who took it, and when it came back, even if the assay fails halfway through. Here's a small API that makes the right thing automatic:

```rust
use std::cell::RefCell;
use std::fmt;
use std::rc::Rc;

/// A sample barcode such as "PX-004211": two letters, a dash, six digits.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct SampleId(String);

impl TryFrom<&str> for SampleId {
    type Error = String;

    fn try_from(text: &str) -> Result<Self, Self::Error> {
        let text = text.trim().to_ascii_uppercase();
        let ok = text.is_ascii()
            && text.len() == 9
            && text[..2].chars().all(|c| c.is_ascii_alphabetic())
            && &text[2..3] == "-"
            && text[3..].chars().all(|c| c.is_ascii_digit());
        if ok { Ok(SampleId(text)) } else { Err(format!("{text:?} isn't a sample id like PX-004211")) }
    }
}

impl fmt::Display for SampleId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl AsRef<str> for SampleId {
    fn as_ref(&self) -> &str {
        &self.0
    }
}

/// The freezer's audit log, shared by every checkout.
type AuditLog = Rc<RefCell<Vec<String>>>;

/// While this guard exists, the sample is out of the freezer.
#[must_use = "dropping the checkout returns the sample immediately"]
pub struct Checkout {
    id: SampleId,
    by: String,
    log: AuditLog,
}

impl Checkout {
    pub fn new(id: SampleId, by: impl Into<String>, log: &AuditLog) -> Checkout {
        let by = by.into();
        log.borrow_mut().push(format!("OUT {id} by {by}"));
        Checkout { id, by, log: Rc::clone(log) }
    }

    pub fn id(&self) -> &SampleId {
        &self.id
    }
}

impl Drop for Checkout {
    fn drop(&mut self) {
        self.log.borrow_mut().push(format!("IN  {} from {}", self.id, self.by));
    }
}

fn run_assay(sample: &Checkout, volume_ul: u32) -> Result<f64, String> {
    if volume_ul < 50 {
        return Err(format!("{}: need at least 50 µl, got {volume_ul}", sample.id()));
    }
    Ok(4.7)
}

fn main() {
    let log: AuditLog = Rc::new(RefCell::new(Vec::new()));
    let id = SampleId::try_from(" px-004211 ").unwrap();
    println!("{:?}", SampleId::try_from("PX-42"));

    for volume in [120, 20] {
        let sample = Checkout::new(id.clone(), "Dr Osei", &log);
        match run_assay(&sample, volume) {
            Ok(result) => println!("{} glucose {result} mmol/L", sample.id()),
            Err(e) => println!("assay failed: {e}"),
        }
    }   // `sample` is dropped at the end of each iteration: always checked back in

    for line in log.borrow().iter() {
        println!("{line}");
    }
}
```

What each design choice buys:

- **`SampleId` can only hold a valid barcode**, normalised to upper case. Every function that takes a `SampleId` can trust it. `TryFrom` is the conventional way to say "this conversion can fail", and `AsRef<str>` and `Display` let callers use it as text without reaching into the field.
- **`Checkout` is a guard.** There's no `check_in` method to forget: the sample is logged back in when the guard is dropped, on the success path and the error path alike. (The `Rc<RefCell<...>>` log is from [Smart pointers and trait objects](/learn/professional-rust/smart-pointers-and-trait-objects); in a multi-threaded service it would be an `Arc<Mutex<...>>`.)
- **`#[must_use]` with a reason.** `Checkout::new(id, "Dr Osei", &log);` on its own line would check the sample out and straight back in. The compiler now warns, and the message explains why.
- **`by: impl Into<String>`** accepts `"Dr Osei"` or a `String` without fuss.

## API conventions

The [Rust API Guidelines](https://rust-lang.github.io/api-guidelines/) collect the conventions that make crates feel familiar. The ones you'll use most:

| Convention | Example |
| --- | --- |
| `as_` is a cheap borrowed view; `to_` makes a new owned value (possibly expensive); `into_` consumes `self` | `as_str()`, `to_string()`, `into_bytes()` |
| Getters have no `get_` prefix | `order.id()`, not `order.get_id()` |
| Constructors are `new`, `with_...` or `from_...`; fallible ones return `Result` or implement `TryFrom` | `Vec::with_capacity(10)` |
| Implement the common traits where they make sense | `Debug` always; `Clone`, `PartialEq`, `Eq`, `Hash`, `Default`, `Display` when meaningful |
| Take borrowed parameters, return owned values | `fn parse(text: &str) -> Order` |
| Accept generic conversions at the edges | `impl Into<String>`, `impl AsRef<Path>` |
| Make types `Send` and `Sync` unless there's a reason not to | so callers can use them across threads |
| Keep fields private; expose methods | so you can change the representation later |

One more pattern from the guidelines is the **sealed trait**: a public trait that outside crates can use but not implement, made by giving it a private supertrait. It lets a library add methods to the trait later without breaking anyone. You'll see it in large crates' documentation; you rarely need to write one.

## Common mistakes

- **`let _ = lock.lock().unwrap();`** releases the lock immediately. Name the guard: `let _guard = ...`.
- **Doing fallible work only in `Drop`.** A failed flush or commit inside `drop` can't be reported. Offer `close()`/`commit()` returning `Result`, and keep `Drop` as the fallback.
- **Newtypes with public fields**: `pub struct Email(pub String)` lets anyone build an invalid one and defeats the point.
- **`Cow` everywhere.** It adds a lifetime and a little complexity to every caller. Use it where allocation actually matters.
- **Builders for two-field structs.** A plain constructor or struct literal with `..Default::default()` is clearer.
- **Calling `std::mem::forget` on a guard** "to keep it alive": it skips `Drop` entirely, so the clean-up never happens.

## How it's done at work

Guards are everywhere in production Rust: transactions, locks, spans in the `tracing` crate (a span is entered while its guard lives), temporary directories in tests (the `tempfile` crate), and connection-pool checkouts. Reviewers look for resources tied to a value's lifetime rather than to "remember to call close", for validated newtypes at the boundary between outside data and core logic, for conversions via the standard traits instead of ad-hoc `to_foo` functions, and for `#[must_use]` on anything that does nothing if ignored. Run `cargo clippy`: several of its lints (like `new_without_default` and `wrong_self_convention`) enforce these conventions.

## Practice

:::exercise prust-api-transaction A transaction that rolls back
A `Ledger` stores posted amounts. Changes go through a `Transaction`:

- `ledger.begin()` starts one. `post(amount)` adds an amount to the transaction's pending list.
- `commit(self)` moves the pending amounts into `ledger.entries` and writes `"committed N"` to `ledger.log` (N is the number of amounts).
- If a transaction is **dropped without being committed**, nothing reaches `entries`, and `"rolled back N"` is written to `ledger.log`.

Implement `commit` and `Drop`. The `committed` field lets `drop` know which case it's in.

@@starter
struct Ledger {
    entries: Vec<i64>,
    log: Vec<String>,
}

struct Transaction<'a> {
    ledger: &'a mut Ledger,
    pending: Vec<i64>,
    committed: bool,
}

impl Ledger {
    fn new() -> Ledger {
        Ledger { entries: Vec::new(), log: Vec::new() }
    }

    fn begin(&mut self) -> Transaction<'_> {
        Transaction { ledger: self, pending: Vec::new(), committed: false }
    }
}

impl Transaction<'_> {
    fn post(&mut self, amount: i64) {
        self.pending.push(amount);
    }

    fn commit(self) {
        todo!()
    }
}

// impl Drop for Transaction<'_> { ... }

@@solution
struct Ledger {
    entries: Vec<i64>,
    log: Vec<String>,
}

struct Transaction<'a> {
    ledger: &'a mut Ledger,
    pending: Vec<i64>,
    committed: bool,
}

impl Ledger {
    fn new() -> Ledger {
        Ledger { entries: Vec::new(), log: Vec::new() }
    }

    fn begin(&mut self) -> Transaction<'_> {
        Transaction { ledger: self, pending: Vec::new(), committed: false }
    }
}

impl Transaction<'_> {
    fn post(&mut self, amount: i64) {
        self.pending.push(amount);
    }

    fn commit(mut self) {
        let n = self.pending.len();
        self.ledger.entries.append(&mut self.pending);
        self.ledger.log.push(format!("committed {n}"));
        self.committed = true;
    }
}

impl Drop for Transaction<'_> {
    fn drop(&mut self) {
        if !self.committed {
            let n = self.pending.len();
            self.ledger.log.push(format!("rolled back {n}"));
        }
    }
}

@@tests
/// Committing applies the amounts and logs once
#[test]
fn commit() {
    let mut ledger = Ledger::new();
    let mut tx = ledger.begin();
    tx.post(100);
    tx.post(-30);
    tx.commit();
    assert_eq!(ledger.entries, vec![100, -30]);
    assert_eq!(ledger.log, vec!["committed 2"]);
}

/// Dropping without commit rolls back
#[test]
fn rollback() {
    let mut ledger = Ledger::new();
    {
        let mut tx = ledger.begin();
        tx.post(5);
    }
    assert!(ledger.entries.is_empty());
    assert_eq!(ledger.log, vec!["rolled back 1"]);
}

fn transfer(ledger: &mut Ledger, amount: i64) -> Result<(), String> {
    let mut tx = ledger.begin();
    tx.post(-amount);
    if amount > 1_000 {
        return Err("over the transfer limit".to_string());
    }
    tx.post(amount);
    tx.commit();
    Ok(())
}

/// An early return rolls back the half-finished transfer
#[test]
fn early_return() {
    let mut ledger = Ledger::new();
    assert!(transfer(&mut ledger, 50).is_ok());
    assert!(transfer(&mut ledger, 5_000).is_err());
    assert_eq!(ledger.entries, vec![-50, 50]);
    assert_eq!(ledger.log, vec!["committed 2", "rolled back 1"]);
}

/// An empty transaction still reports what happened
#[test]
fn empty() {
    let mut ledger = Ledger::new();
    ledger.begin().commit();
    drop(ledger.begin());
    assert_eq!(ledger.log, vec!["committed 0", "rolled back 0"]);
}

@@hint
`commit` needs to change `self`, so write `fn commit(mut self)`. `self.ledger.entries.append(&mut self.pending)` moves every pending amount across.

@@hint
Set `self.committed = true;` at the end of `commit`. When `commit` returns, `self` is dropped, so your `drop` runs and must do nothing in that case: `if !self.committed { ... }`.
:::

:::exercise prust-api-cow-scrub Mask card numbers in logs
Payment logs must never contain full card numbers. Write `scrub(line: &str) -> Cow<'_, str>` that replaces every run of **12 or more consecutive ASCII digits** with `*` for each digit except the last four: `4111111111111111` becomes `************1111`. Shorter runs of digits (order numbers, amounts) are left alone.

Most log lines contain no card numbers, so when nothing changes, return `Cow::Borrowed(line)` and allocate nothing.

@@starter
use std::borrow::Cow;

fn scrub(line: &str) -> Cow<'_, str> {
    todo!()
}

@@solution
use std::borrow::Cow;

fn scrub(line: &str) -> Cow<'_, str> {
    let bytes = line.as_bytes();
    let mut out: Option<String> = None;
    let mut copied = 0;
    let mut i = 0;
    while i < bytes.len() {
        if !bytes[i].is_ascii_digit() {
            i += 1;
            continue;
        }
        let start = i;
        while i < bytes.len() && bytes[i].is_ascii_digit() {
            i += 1;
        }
        let len = i - start;
        if len >= 12 {
            let masked = out.get_or_insert_with(String::new);
            masked.push_str(&line[copied..start]);
            masked.push_str(&"*".repeat(len - 4));
            masked.push_str(&line[i - 4..i]);
            copied = i;
        }
    }
    match out {
        None => Cow::Borrowed(line),
        Some(mut masked) => {
            masked.push_str(&line[copied..]);
            Cow::Owned(masked)
        }
    }
}

@@tests
/// Masks a card number, keeping the last four digits
#[test]
fn masks() {
    assert_eq!(scrub("paid with 4111111111111111 ok"), "paid with ************1111 ok");
}

/// Lines without card numbers are borrowed, not copied
#[test]
fn borrows() {
    assert!(matches!(scrub("order 123456 shipped"), Cow::Borrowed(_)));
    assert!(matches!(scrub("café: £12.50"), Cow::Borrowed("café: £12.50")));
    assert!(matches!(scrub(""), Cow::Borrowed("")));
}

/// Changed lines are owned
#[test]
fn owns() {
    assert!(matches!(scrub("card 5555444433332222"), Cow::Owned(_)));
}

/// Masks several numbers, at the start and end of the line too
#[test]
fn several() {
    assert_eq!(scrub("123456789012 and 5555444433332222"), "********9012 and ************2222");
}

/// Exactly 11 digits is left alone; exactly 12 is masked
#[test]
fn boundary() {
    assert_eq!(scrub("id 12345678901"), "id 12345678901");
    assert_eq!(scrub("id 123456789012"), "id ********9012");
}

@@hint
Walk through `line.as_bytes()` with an index. When you reach a digit, move forward to the end of the run of digits and measure its length.

@@hint
Keep `let mut out: Option<String> = None;` and only create the `String` (with `out.get_or_insert_with(String::new)`) the first time you need to mask something. Remember how much of `line` you've copied, so you can copy the text between numbers. At the end, `None` means nothing changed: return `Cow::Borrowed(line)`.
:::

:::exercise prust-api-builder Appointment reminder emails
A clinic sends appointment reminders by email. Build the small API it needs.

**`Email`**, a validated newtype. Implement `TryFrom<&str>`: trim the text, split it at the `@`. It's valid when there's exactly one `@`, the part before is not empty, and the part after contains a `.` that isn't its first or last character. Store it in lower case. Also implement `AsRef<str>`.

**`MessageBuilder`**: `new(to: Email)`, then chainable `subject(impl Into<String>)`, `body(impl Into<String>)`, `cc(Email)` (can be called several times) and `priority(Priority)`. `build()` returns `Result<Message, String>`:

- the subject is trimmed, and must not be empty or longer than 78 **characters**;
- the `to` address must not also be in `cc`;
- unset fields default to an empty body, no cc and `Priority::Normal` (use `Priority::default()`).

@@starter
#[derive(Debug, Clone, PartialEq)]
struct Email(String);

impl TryFrom<&str> for Email {
    type Error = String;

    fn try_from(text: &str) -> Result<Self, Self::Error> {
        todo!()
    }
}

impl AsRef<str> for Email {
    fn as_ref(&self) -> &str {
        todo!()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Default)]
enum Priority {
    Low,
    #[default]
    Normal,
    Urgent,
}

#[derive(Debug, Clone, PartialEq)]
struct Message {
    to: Email,
    cc: Vec<Email>,
    subject: String,
    body: String,
    priority: Priority,
}

#[must_use]
struct MessageBuilder {
    to: Email,
    cc: Vec<Email>,
    subject: String,
    body: String,
    priority: Priority,
}

impl MessageBuilder {
    fn new(to: Email) -> Self {
        todo!()
    }

    fn subject(mut self, subject: impl Into<String>) -> Self {
        todo!()
    }

    fn body(mut self, body: impl Into<String>) -> Self {
        todo!()
    }

    fn cc(mut self, address: Email) -> Self {
        todo!()
    }

    fn priority(mut self, priority: Priority) -> Self {
        todo!()
    }

    fn build(self) -> Result<Message, String> {
        todo!()
    }
}

@@solution
#[derive(Debug, Clone, PartialEq)]
struct Email(String);

impl TryFrom<&str> for Email {
    type Error = String;

    fn try_from(text: &str) -> Result<Self, Self::Error> {
        let text = text.trim();
        let Some((local, domain)) = text.split_once('@') else {
            return Err(format!("{text:?} has no @"));
        };
        let domain_ok = domain.contains('.') && !domain.starts_with('.') && !domain.ends_with('.') && !domain.contains('@');
        if local.is_empty() || !domain_ok {
            return Err(format!("{text:?} isn't an email address"));
        }
        Ok(Email(text.to_lowercase()))
    }
}

impl AsRef<str> for Email {
    fn as_ref(&self) -> &str {
        &self.0
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Default)]
enum Priority {
    Low,
    #[default]
    Normal,
    Urgent,
}

#[derive(Debug, Clone, PartialEq)]
struct Message {
    to: Email,
    cc: Vec<Email>,
    subject: String,
    body: String,
    priority: Priority,
}

#[must_use]
struct MessageBuilder {
    to: Email,
    cc: Vec<Email>,
    subject: String,
    body: String,
    priority: Priority,
}

impl MessageBuilder {
    fn new(to: Email) -> Self {
        MessageBuilder { to, cc: Vec::new(), subject: String::new(), body: String::new(), priority: Priority::default() }
    }

    fn subject(mut self, subject: impl Into<String>) -> Self {
        self.subject = subject.into();
        self
    }

    fn body(mut self, body: impl Into<String>) -> Self {
        self.body = body.into();
        self
    }

    fn cc(mut self, address: Email) -> Self {
        self.cc.push(address);
        self
    }

    fn priority(mut self, priority: Priority) -> Self {
        self.priority = priority;
        self
    }

    fn build(self) -> Result<Message, String> {
        let subject = self.subject.trim().to_string();
        if subject.is_empty() {
            return Err("a message needs a subject".to_string());
        }
        if subject.chars().count() > 78 {
            return Err("the subject is longer than 78 characters".to_string());
        }
        if self.cc.contains(&self.to) {
            return Err(format!("{} is already the recipient", self.to.as_ref()));
        }
        Ok(Message { to: self.to, cc: self.cc, subject, body: self.body, priority: self.priority })
    }
}

@@tests
fn email(text: &str) -> Email {
    Email::try_from(text).unwrap()
}

/// Valid addresses are trimmed and lower-cased; invalid ones are rejected
#[test]
fn emails() {
    assert_eq!(email(" Ana@Clinic.NHS.uk ").as_ref(), "ana@clinic.nhs.uk");
    for bad in ["", "ana", "@clinic.org", "ana@clinic", "ana@.org", "ana@clinic.", "a@b@c.org"] {
        assert!(Email::try_from(bad).is_err(), "{bad:?} should be rejected");
    }
}

/// Unset fields get their defaults
#[test]
fn defaults() {
    let m = MessageBuilder::new(email("ana@clinic.org")).subject("Your appointment").build().unwrap();
    assert_eq!(m.to.as_ref(), "ana@clinic.org");
    assert_eq!(m.subject, "Your appointment");
    assert_eq!(m.body, "");
    assert!(m.cc.is_empty());
    assert_eq!(m.priority, Priority::Normal);
}

/// Every setting can be chained
#[test]
fn chained() {
    let m = MessageBuilder::new(email("ana@clinic.org"))
        .subject("  Results ready ")
        .body(String::from("Please call the clinic."))
        .cc(email("gp@surgery.org"))
        .cc(email("nurse@clinic.org"))
        .priority(Priority::Urgent)
        .build()
        .unwrap();
    assert_eq!(m.subject, "Results ready");
    assert_eq!(m.body, "Please call the clinic.");
    assert_eq!(m.cc, vec![email("gp@surgery.org"), email("nurse@clinic.org")]);
    assert_eq!(m.priority, Priority::Urgent);
    assert_ne!(Priority::Low, m.priority);
}

/// Subjects must be present and at most 78 characters (not bytes)
#[test]
fn subjects() {
    assert!(MessageBuilder::new(email("a@b.org")).build().is_err());
    assert!(MessageBuilder::new(email("a@b.org")).subject("   ").build().is_err());
    assert!(MessageBuilder::new(email("a@b.org")).subject("é".repeat(79)).build().is_err());
    assert!(MessageBuilder::new(email("a@b.org")).subject("é".repeat(78)).build().is_ok());
}

/// The recipient can't also be copied in
#[test]
fn cc_recipient() {
    let result = MessageBuilder::new(email("a@b.org")).subject("x").cc(email("A@B.org")).build();
    assert!(result.is_err());
}

@@hint
For `Email`, `text.split_once('@')` gives the parts on either side of the first `@`; a second `@` would then be inside the domain part, so reject a domain containing `@`.

@@hint
Each builder method sets one field and ends with `self`, which is what makes chaining work: `fn body(mut self, body: impl Into<String>) -> Self { self.body = body.into(); self }`.

@@hint
In `build`, count characters with `subject.chars().count()`, and check the cc list with `self.cc.contains(&self.to)` (it works because `Email` derives `PartialEq`).
:::

:::quiz prust-api-check Quick check
? A function locks a mutex with `let _ = counter.lock().unwrap();` and then updates the counter through another path, assuming it holds the lock. What's wrong?
- [ ] Nothing: the lock is held until the end of the function
- [x] The guard is dropped immediately, so the lock is released at once
- [ ] It deadlocks
> `let _ =` doesn't bind the value, so it's dropped on that line. Write `let _guard = ...` or, better, use the guard you get back.

? Flushing a buffered file can fail. Where should that happen?
- [ ] Only in `Drop`
- [x] In an explicit method like `close(self) -> io::Result<()>`, with `Drop` flushing as a fallback that ignores errors
- [ ] Nowhere: Rust flushes automatically and reports errors
> `drop` can't return an error. Give callers a way to see failures, and make `Drop` the safety net.

? You're writing `fn open(path: ???)`. Which parameter type lets callers pass `"data.csv"`, a `String` or a `PathBuf`?
- [ ] `&PathBuf`
- [ ] `String`
- [x] `impl AsRef<Path>`
> That's how `std::fs` functions are written.

? A function normalises product names and 95% of names are already normalised. Which return type avoids a copy for those?
- [ ] `String`
- [ ] `&str`
- [x] `Cow<'_, str>`
> Return `Cow::Borrowed` when nothing changes, `Cow::Owned` when it does. A plain `&str` can't hold a newly built string.

? When is the typestate pattern worth its extra types?
- [x] When doing things in the wrong order is costly and can be ruled out at compile time, like shipping an unpaid order or misconfiguring a hardware pin
- [ ] For every struct with a state field
- [ ] Only in embedded code
> It turns order-of-operations bugs into compile errors, at the cost of more types. For simple, frequently changing states, an enum is easier.
:::

## What's next

You can now design types that manage resources and guide their users. [Macros](/learn/professional-rust/macros) shows how to remove the repetition that remains, and how `#[derive(...)]` writes trait implementations for you.
