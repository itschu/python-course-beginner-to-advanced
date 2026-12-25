---
title: Closures and iterators
summary: Anonymous functions that capture their environment, storing and returning closures, iterator adapters that replace most loops, and making your own types iterable.
minutes: 75
kind: lesson
language: rust
---

## Closures

A **closure** is an anonymous function, like a Python `lambda` but allowed to contain whole blocks. Parameters go between pipes:

```rust
fn main() {
    let with_vat = |pence: u64| pence * 6 / 5;
    let add = |a, b| a + b;                  // types inferred from use
    let describe = |item: &str, pence: u64| {
        let gross = with_vat(pence);
        format!("{item}: £{}.{:02}", gross / 100, gross % 100)
    };
    println!("{}", with_vat(1_000));
    println!("{}", add(2, 3));
    println!("{}", describe("Desk lamp", 2_495));
}
```

Closures **capture** variables from their surroundings:

```rust
fn main() {
    let surcharge = 0.05;
    let with_surcharge = |price: f64| price * (1.0 + surcharge);   // borrows surcharge
    println!("{:.3}", with_surcharge(2.0));

    let mut count = 0;
    let mut record = || count += 1;                   // mutably borrows count
    record();
    record();
    println!("recorded {count}");

    let name = String::from("warehouse-7");
    let owns = move || name.len();                    // move: the closure takes ownership of name
    println!("{}", owns());
}
```

By default a closure borrows what it uses, as little as it can. `move` forces it to take ownership, which you need when the closure outlives the current function, for example when it runs on another thread ([Fearless concurrency](/learn/professional-rust/concurrency)).

## Passing closures to functions

Functions that take closures use one of three traits, depending on what the closure is allowed to do:

| Trait | The closure may | Can be called |
| --- | --- | --- |
| `Fn` | read captured values | many times |
| `FnMut` | change captured values | many times |
| `FnOnce` | consume captured values | once |

```rust
fn apply_to_all(values: &[f64], f: impl Fn(f64) -> f64) -> Vec<f64> {
    let mut out = Vec::new();
    for &v in values {
        out.push(f(v));
    }
    out
}

fn main() {
    let odds = [2.0, 4.0, 5.0];
    let scale = 100.0;
    println!("{:?}", apply_to_all(&odds, |o| scale / o));
    println!("{:?}", apply_to_all(&odds, f64::sqrt));     // a named function works too
}
```

## Iterators

An **iterator** produces a sequence of values on demand, like a Python generator. Every collection can give you one: `.iter()` (borrows each item), `.iter_mut()` (mutably borrows) or `.into_iter()` (takes ownership).

Iterators have dozens of **adapter** methods that transform them. Chained together they replace most loops, and they read like a description of the result:

```rust
fn main() {
    let goals = vec![2, 0, 3, 1, 4, 0, 2];

    let total: i32 = goals.iter().sum();
    let high: Vec<i32> = goals.iter().filter(|&&g| g >= 3).copied().collect();
    let doubled: Vec<i32> = goals.iter().map(|g| g * 2).collect();
    let clean_sheets = goals.iter().filter(|&&g| g == 0).count();
    let max = goals.iter().max();
    let first_big = goals.iter().position(|&g| g >= 3);
    let any_seven = goals.iter().any(|&g| g >= 7);

    println!("{total} {high:?} {doubled:?} {clean_sheets} {max:?} {first_big:?} {any_seven}");
}
```

| Python | Rust iterator |
| --- | --- |
| `[f(x) for x in xs]` | `xs.iter().map(f).collect()` |
| `[x for x in xs if p(x)]` | `xs.iter().filter(p).collect()` |
| `sum(xs)`, `max(xs)`, `len(...)` | `.sum()`, `.max()`, `.count()` |
| `enumerate(xs)` | `.enumerate()` |
| `zip(a, b)` | `a.iter().zip(&b)` |
| `any(...)`, `all(...)` | `.any(...)`, `.all(...)` |
| `itertools.islice(xs, n)` | `.take(n)`, `.skip(n)` |
| `itertools.accumulate` | `.scan(...)` |
| `functools.reduce` | `.fold(init, f)` |
| `sorted(...)`, `reversed(...)` | collect then `.sort()`, or `.rev()` |
| `itertools.chain` | `.chain(...)` |
| `xs[::2]` | `.step_by(2)` |
| `itertools.pairwise` | `.windows(2)` on a slice |

(Why `|&&g|` in `filter`? `.iter()` yields `&i32`, and `filter` passes a reference to *that*, so the closure receives `&&i32`. The `&&g` pattern unwraps both. `.copied()` turns `&i32` items into `i32`.)

## Laziness and collect

Adapters are **lazy**: nothing happens until something consumes the iterator, like `sum`, `count`, a `for` loop or `collect`. Like Python generators, this lets you process huge or even infinite sequences:

```rust
fn main() {
    // the first 5 square numbers above 50, from an infinite range
    let squares: Vec<u64> = (1..).map(|n: u64| n * n).filter(|&s| s > 50).take(5).collect();
    println!("{squares:?}");
}
```

`collect` can build many kinds of collection. Tell it which with a type annotation:

```rust
use std::collections::{HashMap, HashSet};

fn main() {
    let teams = ["Arsenal", "Chelsea", "Arsenal", "Spurs"];
    let unique: HashSet<&str> = teams.iter().copied().collect();
    let lengths: HashMap<&str, usize> = teams.iter().map(|t| (*t, t.len())).collect();
    let joined: String = teams.iter().map(|t| &t[..1]).collect();
    // Collecting Results: Ok(Vec) if all parse, or the first Err
    let parsed: Result<Vec<f64>, _> = "2.1 3.4 3.6".split(' ').map(str::parse::<f64>).collect();
    println!("{} {} {joined} {parsed:?}", unique.len(), lengths["Spurs"]);
}
```

## Iterators are fast

You might expect all those closures to be slower than a hand-written loop. They aren't: the compiler inlines everything and usually produces exactly the same machine code, sometimes better (it can skip bounds checks). This is another **zero-cost abstraction**. Write the clear version.

## fold and scan

`fold` carries an accumulator through the sequence; `scan` does the same but yields each intermediate value:

```rust
fn main() {
    let movements = [40, -15, 25, -60, 10];          // stock in (+) and out (-)
    let final_stock = movements.iter().fold(100, |stock, m| stock + m);
    let history: Vec<i32> = movements
        .iter()
        .scan(100, |stock, m| {
            *stock += m;
            Some(*stock)
        })
        .collect();
    println!("{final_stock} {history:?}");

    let prices = [1.10, 1.12, 1.11, 1.15];
    let returns: Vec<f64> = prices.windows(2).map(|w| w[1] / w[0] - 1.0).collect();
    println!("{returns:.4?}");
}
```

## Implementing Iterator

Any type can be an iterator by implementing one method, `next`, returning `Some(item)` or `None` when it's finished. Then every adapter works on it:

```rust
struct Fibonacci {
    a: u64,
    b: u64,
}

impl Iterator for Fibonacci {
    type Item = u64;

    fn next(&mut self) -> Option<u64> {
        let current = self.a;
        self.a = self.b;
        self.b += current;
        Some(current)
    }
}

fn main() {
    let fib = Fibonacci { a: 0, b: 1 };
    let even: Vec<u64> = fib.filter(|n| n % 2 == 0).take(6).collect();
    println!("{even:?}");
}
```

`type Item = u64;` is an **associated type**: part of the trait that each implementor fills in.

## Storing and returning closures

Every closure has its own unique, unnameable type. That's why functions *take* closures with `impl Fn(...)` or a generic. To *return* one, use `impl Fn` too; to store closures of different kinds together, box them as `Box<dyn Fn(...)>`:

```rust
// Returns a closure: each call builds a different discount rule.
fn percent_off(percent: u64) -> impl Fn(u64) -> u64 {
    move |pence| pence * (100 - percent) / 100
}

fn main() {
    // Different closure types in one Vec: box them as trait objects.
    let rules: Vec<(&str, Box<dyn Fn(u64) -> u64>)> = vec![
        ("10% off", Box::new(percent_off(10))),
        ("£5 off over £50", Box::new(|pence| if pence >= 5_000 { pence - 500 } else { pence })),
        ("free item", Box::new(|_| 0)),
    ];
    for (name, rule) in &rules {
        println!("{name:>16}: {} -> {}", 6_000, rule(6_000));
    }

    // Applying the rules one after another is a fold over the list.
    let after_all_but_last = rules[..2].iter().fold(6_000, |price, (_, rule)| rule(price));
    println!("10% then £5: {after_all_but_last}");
}
```

`move` is required in `percent_off`: the closure outlives the function call, so it must own `percent` rather than borrow it. A rule engine, a middleware chain or an event handler registry is often exactly this: a `Vec<Box<dyn Fn...>>`.

## More adapters worth knowing

```rust
fn main() {
    // flat_map: each item produces several, flattened into one sequence
    let orders = [vec!["lamp", "bulb"], vec![], vec!["desk"]];
    let items: Vec<&str> = orders.iter().flat_map(|o| o.iter().copied()).collect();
    println!("{items:?}");

    // chunk_by on slices: group runs of neighbouring items
    let statuses = [200, 200, 500, 503, 200, 404];
    let runs: Vec<&[u16]> = statuses.chunk_by(|a, b| (a / 100) == (b / 100)).collect();
    println!("{runs:?}");

    // peekable: look at the next item without taking it
    let mut readings = [3, 3, 3, 7, 7, 2].into_iter().peekable();
    while let Some(value) = readings.next() {
        let mut count = 1;
        while readings.peek() == Some(&value) {
            readings.next();
            count += 1;
        }
        print!("{value}x{count} ");
    }
    println!();

    // try_fold: a fold that can stop with an error
    let lines = ["120", "80", "x5", "40"];
    let total: Result<u32, String> = lines.iter().try_fold(0u32, |sum, line| {
        let n: u32 = line.parse().map_err(|_| format!("bad number {line:?}"))?;
        sum.checked_add(n).ok_or("total overflowed".to_string())
    });
    println!("{total:?}");

    // min_by_key / max_by_key, and partition
    let parcels: [(&str, u32); 3] = [("DPX1", 1_250), ("DPX2", 31_000), ("DPX3", 400)];
    println!("{:?}", parcels.iter().max_by_key(|(_, grams)| *grams));
    let (heavy, light): (Vec<(&str, u32)>, Vec<(&str, u32)>) = parcels.iter().partition(|(_, grams)| *grams > 1_000);
    println!("heavy {heavy:?}, light {light:?}");
}
```

`chunk_by` is the iterator version of Python's `itertools.groupby` for slices: it groups *neighbouring* items, so sort first if you want all equal items together. `try_fold` stops at the first `Err` (or `None`), which makes it the natural way to total, validate or parse a sequence in one pass.

## Making your own types work with for loops

`for x in collection` calls `IntoIterator::into_iter(collection)`. To let users loop over your type, implement `IntoIterator`, usually for a reference to it so the loop borrows:

```rust
struct Route {
    stops: Vec<String>,
}

impl<'a> IntoIterator for &'a Route {
    type Item = &'a String;
    type IntoIter = std::slice::Iter<'a, String>;

    fn into_iter(self) -> Self::IntoIter {
        self.stops.iter()
    }
}

fn main() {
    let route = Route { stops: vec!["Depot".into(), "LS1 4AP".into(), "LS6 2QT".into()] };
    for stop in &route {                       // works because of the impl above
        print!("{stop} -> ");
    }
    println!("back to depot");
    let count = (&route).into_iter().count();
    println!("{count} stops");
}
```

Here the iterator type is the slice's own iterator, so there's nothing new to write. When a type yields computed items, write a struct that implements `Iterator` (as `Fibonacci` does above) and return it from `into_iter`.

## Practice

:::exercise prust-iter-stats Delivery statistics with iterators
A courier depot records each day as `(delivered, failed)` parcel counts. Using iterator methods (no `for` loops), write:

- `total_parcels(days: &[(u32, u32)]) -> u32`: delivered plus failed, over all days
- `perfect_day_rate(days: &[(u32, u32)]) -> f64`: the fraction of days with no failures (0.0 for no days)
- `busy_days(days: &[(u32, u32)], min_parcels: u32) -> Vec<usize>`: the indexes of days that handled at least `min_parcels` parcels in total

@@starter
fn total_parcels(days: &[(u32, u32)]) -> u32 {
    todo!()
}

fn perfect_day_rate(days: &[(u32, u32)]) -> f64 {
    todo!()
}

fn busy_days(days: &[(u32, u32)], min_parcels: u32) -> Vec<usize> {
    todo!()
}

@@solution
fn total_parcels(days: &[(u32, u32)]) -> u32 {
    days.iter().map(|(delivered, failed)| delivered + failed).sum()
}

fn perfect_day_rate(days: &[(u32, u32)]) -> f64 {
    if days.is_empty() {
        return 0.0;
    }
    let perfect = days.iter().filter(|(_, failed)| *failed == 0).count();
    perfect as f64 / days.len() as f64
}

fn busy_days(days: &[(u32, u32)], min_parcels: u32) -> Vec<usize> {
    days.iter()
        .enumerate()
        .filter(|(_, (delivered, failed))| delivered + failed >= min_parcels)
        .map(|(i, _)| i)
        .collect()
}

@@tests
const WEEK: [(u32, u32); 4] = [(120, 3), (95, 0), (210, 12), (60, 0)];

/// Total parcels handled
#[test]
fn total() {
    assert_eq!(total_parcels(&WEEK), 500);
    assert_eq!(total_parcels(&[]), 0);
}

/// Fraction of days with no failed deliveries
#[test]
fn rate() {
    assert_eq!(perfect_day_rate(&WEEK), 0.5);
    assert_eq!(perfect_day_rate(&[]), 0.0);
}

/// Indexes of busy days
#[test]
fn busy() {
    assert_eq!(busy_days(&WEEK, 100), vec![0, 2]);
    assert_eq!(busy_days(&WEEK, 222), vec![2]);
    assert!(busy_days(&WEEK, 1_000).is_empty());
}

@@hint
`days.iter().map(|(delivered, failed)| delivered + failed).sum()`. Closures can destructure tuples in their parameters.

@@hint
For `busy_days`: `.enumerate()`, then `.filter(|(_, (delivered, failed))| delivered + failed >= min_parcels)`, then `.map(|(i, _)| i)`, then `.collect()`.
:::

:::exercise prust-iter-impl A countdown iterator
Implement `Iterator` for `Countdown` so that `Countdown::new(3)` yields `3, 2, 1` and then stops. Then write `launch_sequence(from: u32) -> String` that returns, for example, `"3...2...1...liftoff!"` using your iterator and adapters.

@@starter
struct Countdown {
    remaining: u32,
}

impl Countdown {
    fn new(from: u32) -> Countdown {
        Countdown { remaining: from }
    }
}

// impl Iterator for Countdown { ... }

fn launch_sequence(from: u32) -> String {
    todo!()
}

@@solution
struct Countdown {
    remaining: u32,
}

impl Countdown {
    fn new(from: u32) -> Countdown {
        Countdown { remaining: from }
    }
}

impl Iterator for Countdown {
    type Item = u32;

    fn next(&mut self) -> Option<u32> {
        if self.remaining == 0 {
            return None;
        }
        let current = self.remaining;
        self.remaining -= 1;
        Some(current)
    }
}

fn launch_sequence(from: u32) -> String {
    let steps: String = Countdown::new(from).map(|n| format!("{n}...")).collect();
    steps + "liftoff!"
}

@@tests
/// Counts down and stops
#[test]
fn counts() {
    let values: Vec<u32> = Countdown::new(3).collect();
    assert_eq!(values, vec![3, 2, 1]);
}

/// Works with adapters
#[test]
fn adapters() {
    let total: u32 = Countdown::new(4).sum();
    assert_eq!(total, 10);
}

/// The launch sequence
#[test]
fn launch() {
    assert_eq!(launch_sequence(3), "3...2...1...liftoff!");
    assert_eq!(launch_sequence(0), "liftoff!");
}

@@hint
`impl Iterator for Countdown { type Item = u32; fn next(&mut self) -> Option<u32> { ... } }`. Return `None` when `remaining` is 0.

@@hint
`Countdown::new(from).map(|n| format!("{n}...")).collect::<String>()` builds the first part.
:::

:::exercise prust-iter-rules A pricing rule engine
A shop's pricing service applies discount rules in order. Each rule is a closure from a price in pence to a new price.

- `percent_off(percent: u64) -> impl Fn(u64) -> u64`: takes `percent`% off, rounding down to the penny.
- `amount_off_over(threshold: u64, amount: u64) -> impl Fn(u64) -> u64`: if the price is at least `threshold`, take `amount` off (never going below 0); otherwise leave it.
- `apply_all(price: u64, rules: &[Box<dyn Fn(u64) -> u64>]) -> u64`: apply every rule in order, using `fold`.
- `parse_rule(text: &str) -> Option<Box<dyn Fn(u64) -> u64>>`: build a rule from text. `"10%"` is `percent_off(10)`; `"500 over 5000"` is `amount_off_over(5000, 500)`. Anything else, or a percentage over 100, is `None`.

@@starter
fn percent_off(percent: u64) -> impl Fn(u64) -> u64 {
    move |price| todo!()
}

fn amount_off_over(threshold: u64, amount: u64) -> impl Fn(u64) -> u64 {
    move |price| todo!()
}

fn apply_all(price: u64, rules: &[Box<dyn Fn(u64) -> u64>]) -> u64 {
    todo!()
}

fn parse_rule(text: &str) -> Option<Box<dyn Fn(u64) -> u64>> {
    todo!()
}

@@solution
fn percent_off(percent: u64) -> impl Fn(u64) -> u64 {
    move |price| price * (100 - percent) / 100
}

fn amount_off_over(threshold: u64, amount: u64) -> impl Fn(u64) -> u64 {
    move |price| if price >= threshold { price.saturating_sub(amount) } else { price }
}

fn apply_all(price: u64, rules: &[Box<dyn Fn(u64) -> u64>]) -> u64 {
    rules.iter().fold(price, |current, rule| rule(current))
}

fn parse_rule(text: &str) -> Option<Box<dyn Fn(u64) -> u64>> {
    let text = text.trim();
    if let Some(number) = text.strip_suffix('%') {
        let percent: u64 = number.trim().parse().ok()?;
        if percent > 100 {
            return None;
        }
        return Some(Box::new(percent_off(percent)));
    }
    let (amount, threshold) = text.split_once(" over ")?;
    let amount: u64 = amount.trim().parse().ok()?;
    let threshold: u64 = threshold.trim().parse().ok()?;
    Some(Box::new(amount_off_over(threshold, amount)))
}

@@tests
/// Percentages round down to the penny
#[test]
fn percent() {
    assert_eq!(percent_off(10)(6_000), 5_400);
    assert_eq!(percent_off(15)(999), 849);
    assert_eq!(percent_off(0)(999), 999);
    assert_eq!(percent_off(100)(999), 0);
}

/// Amount off only above the threshold, never below zero
#[test]
fn amount() {
    let rule = amount_off_over(5_000, 500);
    assert_eq!(rule(6_000), 5_500);
    assert_eq!(rule(5_000), 4_500);
    assert_eq!(rule(4_999), 4_999);
    assert_eq!(amount_off_over(0, 500)(300), 0);
}

/// Rules apply in order
#[test]
fn in_order() {
    let rules: Vec<Box<dyn Fn(u64) -> u64>> = vec![Box::new(percent_off(10)), Box::new(amount_off_over(5_000, 500))];
    assert_eq!(apply_all(6_000, &rules), 4_900);
    let reversed: Vec<Box<dyn Fn(u64) -> u64>> = vec![Box::new(amount_off_over(5_000, 500)), Box::new(percent_off(10))];
    assert_eq!(apply_all(6_000, &reversed), 4_950);
    assert_eq!(apply_all(6_000, &[]), 6_000);
}

/// Parses rules from text
#[test]
fn parses() {
    let rules: Vec<_> = ["10%", " 500 over 5000 "].iter().filter_map(|t| parse_rule(t)).collect();
    assert_eq!(rules.len(), 2);
    assert_eq!(apply_all(6_000, &rules), 4_900);
}

/// Rejects nonsense
#[test]
fn rejects() {
    for bad in ["", "ten%", "150%", "500 under 5000", "500 over", "-5%"] {
        assert!(parse_rule(bad).is_none(), "{bad:?} should be rejected");
    }
}

@@hint
Each rule-maker returns `move |price| ...`. `saturating_sub` stops at 0. `apply_all` is `rules.iter().fold(price, |current, rule| rule(current))`.

@@hint
In `parse_rule`, try `text.strip_suffix('%')` first; otherwise `text.split_once(" over ")`. Wrap the closure with `Box::new(...)`; `.ok()?` turns a failed parse into `None`.
:::

:::quiz prust-iter-check Quick check
? When does `v.iter().map(f).filter(p)` run `f`?
- [ ] Immediately, for every item
- [x] Only when something consumes the iterator, like collect or sum
> Adapters are lazy, like Python generators.

? Which closure trait does a closure that increments a captured counter implement?
- [ ] Fn
- [x] FnMut
- [ ] Only FnOnce
> It changes captured state, so it needs FnMut (and can be called many times).

? Are iterator chains slower than hand-written loops?
- [ ] Yes, closures add overhead
- [x] Usually not: they compile to the same machine code
> Iterators are a zero-cost abstraction.

? What does `move` before a closure do?
- [x] Makes the closure take ownership of the variables it captures
- [ ] Moves the closure to another thread
- [ ] Makes the closure callable only once
> It's needed when the closure must outlive the variables' scope, e.g. on another thread.

? You need a `Vec` of validation rules, some written as different closures. What element type?
- [ ] `impl Fn(&str) -> bool`
- [x] `Box<dyn Fn(&str) -> bool>`
- [ ] `fn(&str) -> bool`, always
> Each closure has its own type, so a collection of different ones needs trait objects. (Plain `fn` pointers work only for closures that capture nothing.)

? You're summing amounts parsed from text, and want to stop at the first bad line with an error. Which adapter fits?
- [ ] `fold`
- [x] `try_fold`
- [ ] `scan`
> `try_fold` threads an accumulator and stops at the first `Err` or `None`.
:::
