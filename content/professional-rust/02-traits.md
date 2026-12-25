---
title: Traits
summary: Define shared behaviour with traits, implement standard traits like Display, From and Ord, use supertraits, associated constants and blanket implementations, and write functions that accept any type with a given trait.
minutes: 70
kind: lesson
language: rust
---

A **trait** describes behaviour that many types can share: "anything that can be printed", "anything that can predict a probability", "anything that can be turned into an output pin". It's similar to an abstract base class or a `typing.Protocol` in Python, but checked at compile time.

## Defining and implementing a trait

```rust
trait Model {
    fn name(&self) -> String;
    fn predict(&self, features: &[f64]) -> f64;
}

struct AlwaysHome;

struct Linear {
    weights: Vec<f64>,
    bias: f64,
}

impl Model for AlwaysHome {
    fn name(&self) -> String {
        "always home".to_string()
    }
    fn predict(&self, _features: &[f64]) -> f64 {
        0.46
    }
}

impl Model for Linear {
    fn name(&self) -> String {
        format!("linear ({} weights)", self.weights.len())
    }
    fn predict(&self, features: &[f64]) -> f64 {
        let mut z = self.bias;
        for (w, x) in self.weights.iter().zip(features) {
            z += w * x;
        }
        1.0 / (1.0 + (-z).exp())
    }
}

fn main() {
    let baseline = AlwaysHome;
    let model = Linear { weights: vec![0.004, -0.2], bias: 0.1 };
    let features = [120.0, 1.0];
    println!("{}: {:.3}", baseline.name(), baseline.predict(&features));
    println!("{}: {:.3}", model.name(), model.predict(&features));
}
```

`impl Model for Linear` says "Linear implements Model", and the compiler checks that every method in the trait is provided with exactly the right signature. (`_features` starts with an underscore to say "deliberately unused", which silences the warning.)

## Default methods

A trait can provide default implementations that use its other methods. Implementors get them for free, and can override them:

```rust
trait Model {
    fn predict(&self, features: &[f64]) -> f64;

    fn predict_label(&self, features: &[f64]) -> bool {
        self.predict(features) >= 0.5
    }

    fn predict_many(&self, rows: &[Vec<f64>]) -> Vec<f64> {
        let mut out = Vec::new();
        for row in rows {
            out.push(self.predict(row));
        }
        out
    }
}

struct Threshold(f64);

impl Model for Threshold {
    fn predict(&self, features: &[f64]) -> f64 {
        if features[0] > self.0 { 0.8 } else { 0.2 }
    }
}

fn main() {
    let m = Threshold(100.0);
    println!("{}", m.predict_label(&[150.0]));
    println!("{:?}", m.predict_many(&[vec![50.0], vec![150.0]]));
}
```

This mirrors scikit-learn's design, where every classifier provides `predict_proba` and inherits other behaviour from shared base classes.

## Functions that accept any implementor

You can write a function that works with **any** type implementing a trait:

```rust
trait Model {
    fn predict(&self, x: f64) -> f64;
}

struct Constant(f64);
struct Doubler;

impl Model for Constant {
    fn predict(&self, _x: f64) -> f64 {
        self.0
    }
}

impl Model for Doubler {
    fn predict(&self, x: f64) -> f64 {
        2.0 * x
    }
}

// `impl Model` means "some type that implements Model"
fn mean_squared_error(model: &impl Model, xs: &[f64], ys: &[f64]) -> f64 {
    let mut total = 0.0;
    for (x, y) in xs.iter().zip(ys) {
        let err = model.predict(*x) - y;
        total += err * err;
    }
    total / xs.len() as f64
}

fn main() {
    let xs = [1.0, 2.0, 3.0];
    let ys = [2.0, 4.1, 5.9];
    println!("constant: {:.3}", mean_squared_error(&Constant(4.0), &xs, &ys));
    println!("doubler:  {:.3}", mean_squared_error(&Doubler, &xs, &ys));
}
```

Rust generates a separate, fully optimised copy of `mean_squared_error` for each model type it's called with, so using a trait costs nothing at run time. The next lesson explains this in detail.

## Standard library traits

Much of Rust's convenience comes from implementing standard traits on your own types.

**`Display`** controls how `{}` prints a value, like Python's `__str__`:

```rust
use std::fmt;

struct Score {
    home: u8,
    away: u8,
}

impl fmt::Display for Score {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{}-{}", self.home, self.away)
    }
}

fn main() {
    let s = Score { home: 2, away: 1 };
    println!("Final score: {s}");
    let text = s.to_string();          // Display gives you to_string() for free
    println!("{}", text.len());
}
```

**`From`** defines a conversion, and gives you `.into()` in the other direction:

```rust
#[derive(Debug)]
struct Celsius(f64);

#[derive(Debug)]
struct Fahrenheit(f64);

impl From<Celsius> for Fahrenheit {
    fn from(c: Celsius) -> Self {
        Fahrenheit(c.0 * 9.0 / 5.0 + 32.0)
    }
}

fn main() {
    let f = Fahrenheit::from(Celsius(100.0));
    println!("{f:?}");
    let g: Fahrenheit = Celsius(-40.0).into();     // into() comes for free
    println!("{g:?} is {} degrees", g.0);
}
```

`From` is also what makes `?` convert errors automatically: if `impl From<ParseFloatError> for MyError` exists, then `?` on a `ParseFloatError` inside a function returning `Result<_, MyError>` converts it for you.

Other traits you'll use constantly:

| Trait | Gives you | Python equivalent |
| --- | --- | --- |
| `Debug` | `{:?}` | `__repr__` |
| `Display` | `{}` and `.to_string()` | `__str__` |
| `Clone`, `Copy` | `.clone()`, implicit copies | `copy` |
| `PartialEq`, `Eq` | `==` | `__eq__` |
| `PartialOrd`, `Ord` | `<`, `>`, sorting | `__lt__` etc. |
| `Hash` | use as a `HashMap` key | `__hash__` |
| `Default` | `T::default()` | default arguments |
| `From` / `Into` | conversions | constructors / `__init__` overloads |
| `Iterator` | `for` loops and adapters | `__iter__` / `__next__` |
| `Add`, `Mul`, ... | `+`, `*`, ... | `__add__`, `__mul__` |

Operator overloading works through these traits:

```rust
use std::ops::Add;

#[derive(Debug, Clone, Copy, PartialEq)]
struct Vec2 {
    x: f64,
    y: f64,
}

impl Add for Vec2 {
    type Output = Vec2;
    fn add(self, other: Vec2) -> Vec2 {
        Vec2 { x: self.x + other.x, y: self.y + other.y }
    }
}

fn main() {
    let a = Vec2 { x: 1.0, y: 2.0 };
    let b = Vec2 { x: 0.5, y: -1.0 };
    println!("{:?}", a + b);
}
```

## Supertraits, associated constants and blanket implementations

A trait can require another trait: a **supertrait**. Every type that implements `Notifier` below must also implement `Display`, so the trait's default method can use `{}` on `self`:

```rust
use std::fmt;

trait Notifier: fmt::Display {
    const MAX_LENGTH: usize;                     // an associated constant: each type sets its own

    fn deliver(&self, text: &str) -> String;

    fn send(&self, text: &str) -> String {
        let text: String = text.chars().take(Self::MAX_LENGTH).collect();
        format!("[{self}] {}", self.deliver(&text))
    }
}

struct Sms {
    number: String,
}

struct Email {
    address: String,
}

impl fmt::Display for Sms {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "sms {}", self.number)
    }
}

impl fmt::Display for Email {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "email {}", self.address)
    }
}

impl Notifier for Sms {
    const MAX_LENGTH: usize = 20;
    fn deliver(&self, text: &str) -> String {
        format!("texted {text:?}")
    }
}

impl Notifier for Email {
    const MAX_LENGTH: usize = 1_000;
    fn deliver(&self, text: &str) -> String {
        format!("mailed {text:?}")
    }
}

fn main() {
    let message = "Your parcel DPX0001182 arrives tomorrow between 9 and 11";
    println!("{}", Sms { number: "+447700900123".into() }.send(message));
    println!("{}", Email { address: "ana@example.org".into() }.send(message));
    println!("SMS limit: {}", Sms::MAX_LENGTH);
}
```

A **blanket implementation** implements a trait for every type that meets a bound: `impl<T: Display> MyTrait for T`. The standard library is full of them: `impl<T: Display> ToString for T` is why `Display` gives you `to_string()`. Combined with a trait you define, it lets you add methods to types you don't own, which is called an **extension trait**:

```rust
trait Truncate {
    fn truncate_chars(&self, max: usize) -> String;
}

// Every type that can be viewed as a &str gets the method: &str, String, Box<str>, ...
impl<T: AsRef<str> + ?Sized> Truncate for T {
    fn truncate_chars(&self, max: usize) -> String {
        let text = self.as_ref();
        match text.char_indices().nth(max) {
            Some((byte, _)) => format!("{}…", &text[..byte]),
            None => text.to_string(),
        }
    }
}

fn main() {
    println!("{}", "Zoë's order has shipped".truncate_chars(10));
    println!("{}", String::from("short").truncate_chars(10));
}
```

(`?Sized` allows `T` to be `str` itself, which has no fixed size. `AsRef` is explained in [Resources and API patterns](/learn/professional-rust/resources-and-api-patterns).) The orphan rule below still applies: the extension trait is yours, so implementing it for `String` is allowed.

## Equality, ordering and hashing must agree

`PartialEq`, `Eq`, `PartialOrd`, `Ord` and `Hash` work as a team, and the standard collections trust them to agree:

- If `a == b`, then `hash(a) == hash(b)`. Otherwise a `HashMap` can hold two "equal" keys, or fail to find one.
- `Ord` must be consistent with `PartialEq`: `a.cmp(&b) == Equal` exactly when `a == b`. Otherwise `sort`, `BTreeMap` and `binary_search` give odd results.
- `Eq` and `Ord` promise the relation is total. `f64` only implements `PartialEq` and `PartialOrd`, because `NaN != NaN`; that's why you can't sort floats with `sort()` or use them as `HashMap` keys.

Deriving all of them keeps them consistent automatically, comparing fields in declaration order. When you need a custom order (support tickets by severity, then by age), implement `Ord` by hand, and either derive `PartialEq` from the same fields or implement it with `cmp`. You'll do exactly that in the second exercise.

## The orphan rule

You can implement a trait for a type only if you own the trait or the type (or both). You can implement `Display` for your `Score`, or your `Model` for `f64`, but not `Display` for `Vec<f64>`, because both belong to the standard library. This stops two crates from providing conflicting implementations.

## Practice

:::exercise prust-trait-display Display a delivery
Implement `Display` for `Delivery` so that it prints like `DPX0001182 to LS1 4AP (2 parcels)`, or `(1 parcel)` when there is exactly one. Then implement `From<(&str, &str, u8)>` for `Delivery`, so a tuple of tracking number, postcode and parcel count can be converted with `.into()`.

@@starter
use std::fmt;

#[derive(Debug, PartialEq)]
struct Delivery {
    tracking: String,
    postcode: String,
    parcels: u8,
}

impl fmt::Display for Delivery {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        todo!()
    }
}

impl From<(&str, &str, u8)> for Delivery {
    fn from(t: (&str, &str, u8)) -> Self {
        todo!()
    }
}

@@solution
use std::fmt;

#[derive(Debug, PartialEq)]
struct Delivery {
    tracking: String,
    postcode: String,
    parcels: u8,
}

impl fmt::Display for Delivery {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        let noun = if self.parcels == 1 { "parcel" } else { "parcels" };
        write!(f, "{} to {} ({} {noun})", self.tracking, self.postcode, self.parcels)
    }
}

impl From<(&str, &str, u8)> for Delivery {
    fn from(t: (&str, &str, u8)) -> Self {
        Delivery { tracking: t.0.to_string(), postcode: t.1.to_string(), parcels: t.2 }
    }
}

@@tests
/// Displays the tracking number, postcode and parcel count
#[test]
fn display() {
    let d = Delivery { tracking: "DPX0001182".into(), postcode: "LS1 4AP".into(), parcels: 2 };
    assert_eq!(d.to_string(), "DPX0001182 to LS1 4AP (2 parcels)");
}

/// One parcel is singular
#[test]
fn singular() {
    let d = Delivery { tracking: "DPX9".into(), postcode: "M1 2WD".into(), parcels: 1 };
    assert_eq!(format!("{d}"), "DPX9 to M1 2WD (1 parcel)");
}

/// Converts from a tuple with into()
#[test]
fn from_tuple() {
    let d: Delivery = ("DPX7", "BS1 5TR", 3).into();
    assert_eq!(d, Delivery { tracking: "DPX7".into(), postcode: "BS1 5TR".into(), parcels: 3 });
}

@@hint
Choose the word first: `let noun = if self.parcels == 1 { "parcel" } else { "parcels" };`. Then `write!(f, "{} to {} ({} {noun})", self.tracking, self.postcode, self.parcels)`.
:::

:::exercise prust-trait-shapes A Sensor trait
Define a trait `Sensor` with:

- a required method `read_raw(&self) -> u16`
- a required method `scale(&self) -> f64` (units per raw count)
- a **default** method `read(&self) -> f64` that returns `read_raw() as f64 * scale()`

Implement it for `Thermometer { raw: u16 }` (scale `0.0625`) and `LightSensor { raw: u16 }` (scale `0.5`, and it overrides `read` to cap the result at `1000.0`).

Finally write `total(sensors: &[&dyn Sensor]) -> f64` that adds up `read()` for every sensor. (`&dyn Sensor` means "a reference to any type that implements Sensor"; [Smart pointers and trait objects](/learn/professional-rust/smart-pointers-and-trait-objects) explains it.)

@@starter
trait Sensor {
    // add the three methods here
}

struct Thermometer {
    raw: u16,
}

struct LightSensor {
    raw: u16,
}

fn total(sensors: &[&dyn Sensor]) -> f64 {
    todo!()
}

@@solution
trait Sensor {
    fn read_raw(&self) -> u16;
    fn scale(&self) -> f64;
    fn read(&self) -> f64 {
        self.read_raw() as f64 * self.scale()
    }
}

struct Thermometer {
    raw: u16,
}

struct LightSensor {
    raw: u16,
}

impl Sensor for Thermometer {
    fn read_raw(&self) -> u16 {
        self.raw
    }
    fn scale(&self) -> f64 {
        0.0625
    }
}

impl Sensor for LightSensor {
    fn read_raw(&self) -> u16 {
        self.raw
    }
    fn scale(&self) -> f64 {
        0.5
    }
    fn read(&self) -> f64 {
        (self.read_raw() as f64 * self.scale()).min(1000.0)
    }
}

fn total(sensors: &[&dyn Sensor]) -> f64 {
    let mut sum = 0.0;
    for s in sensors {
        sum += s.read();
    }
    sum
}

@@tests
/// The thermometer uses the default read
#[test]
fn thermometer() {
    assert_eq!(Thermometer { raw: 344 }.read(), 21.5);
}

/// The light sensor overrides read and caps at 1000
#[test]
fn light() {
    assert_eq!(LightSensor { raw: 600 }.read(), 300.0);
    assert_eq!(LightSensor { raw: 5000 }.read(), 1000.0);
}

/// total adds different sensor types
#[test]
fn totals() {
    let t = Thermometer { raw: 160 };
    let l = LightSensor { raw: 20 };
    assert_eq!(total(&[&t, &l]), 20.0);
}

@@hint
Inside the trait: `fn read_raw(&self) -> u16;` (a semicolon, no body, means "required"), and `fn read(&self) -> f64 { self.read_raw() as f64 * self.scale() }` for the default.

@@hint
Then `impl Sensor for Thermometer { ... }` and `impl Sensor for LightSensor { ... }`. The light sensor also defines its own `read` using `.min(1000.0)`.
:::

:::exercise prust-trait-ord Sort the support queue
A help desk sorts its tickets so the most urgent come first. Implement `Ord` (and `PartialOrd`) for `Ticket` so that sorting a `Vec<Ticket>` in **ascending** order puts:

1. higher `severity` first (severity 1 is low, 4 is critical);
2. for equal severity, the **older** ticket first (smaller `opened_at`);
3. for equal severity and age, the smaller `id` first.

Every field takes part in the comparison, so the derived `PartialEq` and `Eq` agree with your `Ord`.

@@starter
use std::cmp::Ordering;

#[derive(Debug, Clone, PartialEq, Eq)]
struct Ticket {
    id: u32,
    severity: u8,
    opened_at: u64,
}

impl Ord for Ticket {
    fn cmp(&self, other: &Self) -> Ordering {
        todo!()
    }
}

impl PartialOrd for Ticket {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        todo!()
    }
}

@@solution
use std::cmp::Ordering;

#[derive(Debug, Clone, PartialEq, Eq)]
struct Ticket {
    id: u32,
    severity: u8,
    opened_at: u64,
}

impl Ord for Ticket {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .severity
            .cmp(&self.severity)
            .then(self.opened_at.cmp(&other.opened_at))
            .then(self.id.cmp(&other.id))
    }
}

impl PartialOrd for Ticket {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

@@tests
fn t(id: u32, severity: u8, opened_at: u64) -> Ticket {
    Ticket { id, severity, opened_at }
}

/// Higher severity first, then older first
#[test]
fn sorts() {
    let mut queue = vec![t(1, 2, 100), t(2, 4, 300), t(3, 2, 50), t(4, 4, 200)];
    queue.sort();
    let ids: Vec<u32> = queue.iter().map(|x| x.id).collect();
    assert_eq!(ids, vec![4, 2, 3, 1]);
}

/// The id breaks exact ties
#[test]
fn ties() {
    let mut queue = vec![t(9, 3, 10), t(5, 3, 10)];
    queue.sort();
    assert_eq!(queue[0].id, 5);
}

/// Ordering agrees with equality
#[test]
fn consistent() {
    assert_eq!(t(1, 2, 3).cmp(&t(1, 2, 3)), Ordering::Equal);
    assert_ne!(t(1, 2, 3).cmp(&t(2, 2, 3)), Ordering::Equal);
    assert!(t(1, 4, 900) < t(2, 1, 1));
    assert_eq!(t(1, 4, 900).partial_cmp(&t(2, 1, 1)), Some(Ordering::Less));
}

/// min() finds the next ticket to work on
#[test]
fn next_ticket() {
    let queue = [t(1, 1, 5), t(2, 3, 9), t(3, 3, 7)];
    assert_eq!(queue.iter().min().map(|x| x.id), Some(3));
}

@@hint
Compare `other.severity` with `self.severity` (the reverse order puts higher severities first), then chain the other comparisons with `.then(...)`: `.then(self.opened_at.cmp(&other.opened_at))`.

@@hint
`partial_cmp` should agree with `cmp`, so it's one line: `Some(self.cmp(other))`.
:::

:::quiz prust-traits-check Quick check
? What does `impl Display for Score` give you besides `{}` formatting?
- [x] A `to_string()` method
- [ ] A `Debug` implementation
- [ ] Nothing else
> Any type that implements Display automatically gets `to_string()`.

? Which can you NOT write in your own crate?
- [ ] `impl Display for MyType`
- [ ] `impl MyTrait for f64`
- [x] `impl Display for Vec<f64>`
> The orphan rule: you must own the trait or the type.

? In a trait, what does `fn predict(&self) -> f64;` (ending in a semicolon) mean?
- [x] Implementors must provide this method
- [ ] It has an empty default body
- [ ] It's private
> A method with a body is a default; one without is required.

? What does implementing `From<A> for B` give you for free?
- [ ] `B::to_a()`
- [x] `a.into()` producing a B
- [ ] `Display` for B
> `Into` is implemented automatically for every `From`.
:::
