---
title: Testing and documentation
summary: Unit, integration and doc tests, mocks through traits, table-driven and property tests, fuzzing, snapshots, coverage, mutation testing and CI.
minutes: 70
kind: lesson
language: rust
---

Testing is built into Rust: no extra framework to install. You've been passing tests all phase; now you'll write them.

## Unit tests

Tests live in a `tests` module in the same file as the code, marked `#[cfg(test)]` so they're only compiled when testing:

```rust static
pub fn implied_probability(odds: f64) -> f64 {
    1.0 / odds
}

#[cfg(test)]
mod tests {
    use super::*;          // the parent module's items, including private ones

    #[test]
    fn evens_is_half() {
        assert_eq!(implied_probability(2.0), 0.5);
    }

    #[test]
    fn probabilities_are_below_one() {
        for odds in [1.01, 2.0, 50.0] {
            let p = implied_probability(odds);
            assert!(p > 0.0 && p < 1.0, "odds {odds} gave {p}");
        }
    }
}
```

Run them with `cargo test`. Each `#[test]` function passes if it returns without panicking.

| Macro | Checks | pytest equivalent |
| --- | --- | --- |
| `assert!(cond)` | `cond` is true | `assert cond` |
| `assert!(cond, "msg {x}")` | the same, with a message | `assert cond, f"msg {x}"` |
| `assert_eq!(a, b)` | `a == b`, printing both on failure | `assert a == b` |
| `assert_ne!(a, b)` | `a != b` | `assert a != b` |
| `#[should_panic]` | the test panics | `pytest.raises(...)` |

Floats rarely compare exactly, so write a helper like `fn close(a: f64, b: f64) -> bool { (a - b).abs() < 1e-9 }`, or use the `approx` crate.

Tests can also return `Result`, so you can use `?` inside them:

```rust static
#[test]
fn parses_market() -> Result<(), String> {
    let m = Market::parse("2.10 3.40 3.60")?;
    assert!(m.margin() > 0.0);
    Ok(())
}
```

## Testing panics

```rust static
#[test]
#[should_panic(expected = "stake can't be negative")]
fn negative_stake_panics() {
    Bet::new(2.0, -5.0);
}
```

## Integration tests and doc tests

- **Integration tests** go in a `tests/` folder next to `src/`. Each file is compiled as a separate crate that uses your library like an outside user would: only `pub` items are visible.
- **Doc tests**: code examples in `///` documentation comments are compiled and run by `cargo test`. Your documentation can never go out of date:

```rust static
/// Converts decimal odds to an implied probability.
///
/// ```
/// let p = betting::implied_probability(4.0);
/// assert_eq!(p, 0.25);
/// ```
pub fn implied_probability(odds: f64) -> f64 {
    1.0 / odds
}
```

`cargo doc --open` turns these comments into a website like the ones on [docs.rs](https://docs.rs/), where every published crate's documentation lives.

## Testing code that talks to hardware

How do you test code that reads a sensor or sends an email? Put the outside world behind a **trait**, and give the tests a fake ("mock") implementation. This is the single most useful testing pattern in embedded Rust, and you'll use it heavily in Phase 13:

```rust
trait Thermometer {
    fn read_celsius(&mut self) -> f64;
}

struct Fan {
    on: bool,
}

// The controller works with ANY thermometer: a real sensor or a fake one.
fn update_fan<T: Thermometer>(sensor: &mut T, fan: &mut Fan) {
    let t = sensor.read_celsius();
    if t > 28.0 {
        fan.on = true;
    } else if t < 25.0 {
        fan.on = false;          // between 25 and 28: leave it alone (hysteresis)
    }
}

// A fake thermometer that replays a list of readings.
struct FakeThermometer {
    readings: Vec<f64>,
}

impl Thermometer for FakeThermometer {
    fn read_celsius(&mut self) -> f64 {
        self.readings.remove(0)
    }
}

fn main() {
    let mut sensor = FakeThermometer { readings: vec![24.0, 29.0, 27.0, 24.5] };
    let mut fan = Fan { on: false };
    for _ in 0..4 {
        update_fan(&mut sensor, &mut fan);
        println!("fan on: {}", fan.on);
    }
}
```

The `update_fan` logic is now fully testable on your laptop, with no hardware attached. On the device, a real `Tmp102` driver implements the same trait.

## Table-driven tests

When one function needs many cases, put them in a table and loop. The failure message should say which case failed:

```rust
fn shipping_band(grams: u32) -> &'static str {
    match grams {
        0 => "invalid",
        1..=1_000 => "small",
        1_001..=10_000 => "medium",
        10_001..=30_000 => "large",
        _ => "freight",
    }
}

fn main() {
    let cases = [
        (0, "invalid"),
        (1, "small"),
        (1_000, "small"),
        (1_001, "medium"),
        (30_000, "large"),
        (30_001, "freight"),
    ];
    for (grams, expected) in cases {
        let got = shipping_band(grams);
        assert_eq!(got, expected, "shipping_band({grams})");
    }
    println!("all {} cases pass", cases.len());
}
```

Notice which inputs the table uses: the **edges** of every band, where off-by-one mistakes live, plus zero and something huge. Choosing cases is the skill; the loop is just bookkeeping. (In a real test file this is the body of a `#[test]` function; it's in `main` here so you can run it.)

## Property tests: let the computer choose the cases

Example-based tests check the cases you thought of. **Property tests** state something that must be true for *every* input, then try hundreds of generated inputs. Good properties: "formatting then parsing gives back the original", "sorting twice is the same as sorting once", "the total never changes when items are moved between baskets".

Here's the idea by hand, with a tiny random-number generator so it runs anywhere:

```rust
/// Pence to "12.50"-style text, and back.
fn format_pence(pence: u64) -> String {
    format!("{}.{:02}", pence / 100, pence % 100)
}

fn parse_pence(text: &str) -> Option<u64> {
    let (pounds, pence) = text.split_once('.')?;
    if pence.len() != 2 {
        return None;
    }
    Some(pounds.parse::<u64>().ok()? * 100 + pence.parse::<u64>().ok()?)
}

/// A small xorshift generator: deterministic, so a failure can be reproduced.
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }
}

fn main() {
    let mut rng = Rng(0x2545_F491_4F6C_DD1D);
    let mut checked = 0;
    for _ in 0..10_000 {
        let pence = rng.next() % 100_000_000;            // up to a million pounds
        let text = format_pence(pence);
        assert_eq!(parse_pence(&text), Some(pence), "round trip failed for {pence} ({text})");
        checked += 1;
    }
    // Edge cases random numbers rarely hit:
    for pence in [0, 1, 9, 10, 99, 100, 101] {
        assert_eq!(parse_pence(&format_pence(pence)), Some(pence));
    }
    println!("{checked} random values and 7 edge cases round-trip");
}
```

At work you'd use the [`proptest`](https://docs.rs/proptest) crate, which generates inputs for you and, when it finds a failure, **shrinks** it to the simplest failing input before reporting it. It isn't available on the Playground, so this is static:

```rust static
use proptest::prelude::*;

proptest! {
    #[test]
    fn pence_round_trip(pence in 0u64..100_000_000) {
        prop_assert_eq!(parse_pence(&format_pence(pence)), Some(pence));
    }

    #[test]
    fn parse_never_panics(text in "\\PC*") {      // any printable text
        let _ = parse_pence(&text);
    }
}
```

The second test checks a property every parser needs: whatever the input, it returns `None` rather than panicking.

## Fuzzing, snapshots and coverage

Three more tools fill specific gaps. All run on your own machine:

- **Fuzzing** (`cargo install cargo-fuzz`, nightly toolchain) feeds a function millions of mutated byte strings, guided by which code paths they reach, looking for panics, overflows and hangs. Use it on anything that parses untrusted input: file formats, network protocols, configuration. A fuzz target is a few lines: `fuzz_target!(|data: &[u8]| { let _ = parse_packet(data); });`.
- **Snapshot tests** with the [`insta`](https://docs.rs/insta) crate save a function's output (a rendered report, an error message, a JSON response) to a file the first time, and fail when it changes. `cargo insta review` shows the difference and lets you accept intentional changes. They're ideal for output too long to write in an `assert_eq!`.
- **Coverage** (`cargo install cargo-llvm-cov`, then `cargo llvm-cov`) shows which lines your tests run. Uncovered lines are untested for certain; covered lines aren't necessarily tested *well*, because a line can run without any assertion checking its result.

## Tests that catch bugs

That last point deserves a section. A test suite's job is to **fail** when the code is wrong. Tests that pass on correct code prove little by themselves: `assert!(median(&mut v).is_some())` passes for many wrong medians.

**Mutation testing** measures this directly. The [`cargo-mutants`](https://mutants.rs/) tool makes small changes to your code (replace `<` with `<=`, return a default value, delete a statement), runs your tests against each changed version, and reports every "mutant" your tests failed to catch. Each surviving mutant is a bug your tests would miss. You'll do the same thing by hand in the second exercise below: write tests strong enough to reject several broken versions of a function.

## Continuous integration

Tests only help if they run on every change. A typical GitHub Actions workflow for a Rust project checks formatting, lints, tests and known vulnerabilities on every push and pull request:

```yaml
# .github/workflows/ci.yml
name: CI
on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: dtolnay/rust-toolchain@stable
        with:
          components: rustfmt, clippy
      - run: cargo fmt --check
      - run: cargo clippy --all-targets -- -D warnings     # warnings fail the build
      - run: cargo test --all-features
      - run: cargo install cargo-audit --locked && cargo audit
```

`-D warnings` turns clippy's warnings into errors, so they're fixed rather than accumulated. Larger projects add a job that builds with the oldest supported Rust version (`rust-version` in `Cargo.toml`), and one for each target platform.

## Benchmarks and profiling

- `cargo bench` with the [`criterion`](https://docs.rs/criterion) crate measures how long code takes, with statistics, so you can compare changes reliably.
- Always benchmark `--release` builds.
- `cargo flamegraph` shows where time is spent.

[Performance and profiling](/learn/professional-rust/performance-and-profiling) covers measuring and speeding up Rust code properly.

## Practice

:::exercise prust-write-tests Write the tests
This time the function is written for you, and **you write the tests**. `median(values: &mut [f64]) -> Option<f64>` sorts the values and returns the median. Write at least three `#[test]` functions in the editor below the function:

1. `odd_length`: the median of `[3.0, 1.0, 2.0]` is `Some(2.0)`
2. `even_length`: the median of `[4.0, 1.0, 3.0, 2.0]` is `Some(2.5)`
3. `empty`: the median of an empty slice is `None`

The checker calls each of your test functions and reports whether it exists and passes. (Once it passes, try breaking `median` on purpose, for example by deleting the `sort_by` line, and run your tests with **Run only** to see them catch the bug.)

@@starter
fn median(values: &mut [f64]) -> Option<f64> {
    if values.is_empty() {
        return None;
    }
    values.sort_by(|a, b| a.total_cmp(b));
    let mid = values.len() / 2;
    if values.len() % 2 == 0 {
        Some((values[mid - 1] + values[mid]) / 2.0)
    } else {
        Some(values[mid])
    }
}

#[test]
fn odd_length() {
    todo!()
}

@@solution
fn median(values: &mut [f64]) -> Option<f64> {
    if values.is_empty() {
        return None;
    }
    values.sort_by(|a, b| a.total_cmp(b));
    let mid = values.len() / 2;
    if values.len() % 2 == 0 {
        Some((values[mid - 1] + values[mid]) / 2.0)
    } else {
        Some(values[mid])
    }
}

#[test]
fn odd_length() {
    assert_eq!(median(&mut [3.0, 1.0, 2.0]), Some(2.0));
}

#[test]
fn even_length() {
    assert_eq!(median(&mut [4.0, 1.0, 3.0, 2.0]), Some(2.5));
}

#[test]
fn empty() {
    assert_eq!(median(&mut []), None);
}

@@tests
/// Your odd_length test exists and passes
#[test]
fn has_odd_length() {
    super::odd_length();
}

/// Your even_length test exists and passes
#[test]
fn has_even_length() {
    super::even_length();
}

/// Your empty test exists and passes
#[test]
fn has_empty() {
    super::empty();
}

@@hint
Each test is a function marked `#[test]` containing an assertion, for example `assert_eq!(median(&mut [3.0, 1.0, 2.0]), Some(2.0));`.

@@hint
For the empty case, `median(&mut [])` works: Rust infers the slice type from the function's parameter.
:::

:::exercise prust-test-catch-bugs Tests that catch broken code
A median function is being rewritten for speed, and you want a check that rejects any broken version. Write `check_median(median: fn(&mut [f64]) -> Option<f64>)`. It must **panic** (with `assert_eq!` or `assert!`) if the function it's given is wrong, and return normally if it's right.

The tests run your checker against a correct median and against **five broken ones**, each with a realistic bug: one forgets to sort, one takes the upper middle value for even lengths, one panics on an empty slice, one returns `None` for a single value, and one has a subtler even-length bug that only shows when the two middle values are far apart. Choose your cases so that every bug is caught. (The broken versions are hidden in the tests, as they would be in real mutation testing.)

The median of an empty slice is `None`; of an odd number of values, the middle one after sorting; of an even number, the average of the two middle ones.

@@starter
fn check_median(median: fn(&mut [f64]) -> Option<f64>) {
    assert_eq!(median(&mut [3.0, 1.0, 2.0]), Some(2.0));
}

@@solution
fn check_median(median: fn(&mut [f64]) -> Option<f64>) {
    assert_eq!(median(&mut []), None, "empty slice");
    assert_eq!(median(&mut [7.0]), Some(7.0), "one value");
    assert_eq!(median(&mut [3.0, 1.0, 2.0]), Some(2.0), "odd length, unsorted");
    assert_eq!(median(&mut [4.0, 1.0, 3.0, 2.0]), Some(2.5), "even length, unsorted");
    assert_eq!(median(&mut [10.0, 1.0, 2.0, 3.0, 4.0]), Some(3.0), "largest value first");
    assert_eq!(median(&mut [1.0, 2.0, 100.0, 200.0]), Some(51.0), "even length with a wide gap");
}

@@tests
use std::panic;

fn correct(v: &mut [f64]) -> Option<f64> {
    if v.is_empty() {
        return None;
    }
    v.sort_by(|a, b| a.total_cmp(b));
    let mid = v.len() / 2;
    if v.len() % 2 == 0 { Some((v[mid - 1] + v[mid]) / 2.0) } else { Some(v[mid]) }
}

fn no_sort(v: &mut [f64]) -> Option<f64> {
    if v.is_empty() {
        return None;
    }
    let mid = v.len() / 2;
    if v.len() % 2 == 0 { Some((v[mid - 1] + v[mid]) / 2.0) } else { Some(v[mid]) }
}

fn even_takes_upper(v: &mut [f64]) -> Option<f64> {
    if v.is_empty() {
        return None;
    }
    v.sort_by(|a, b| a.total_cmp(b));
    Some(v[v.len() / 2])
}

fn panics_on_empty(v: &mut [f64]) -> Option<f64> {
    v.sort_by(|a, b| a.total_cmp(b));
    let mid = v.len() / 2;
    if v.len() % 2 == 0 { Some((v[mid - 1] + v[mid]) / 2.0) } else { Some(v[mid]) }
}

fn none_for_one(v: &mut [f64]) -> Option<f64> {
    if v.len() < 2 {
        return None;
    }
    correct(v)
}

fn sorts_descending_for_even(v: &mut [f64]) -> Option<f64> {
    if v.len() % 2 == 0 && !v.is_empty() {
        v.sort_by(|a, b| b.total_cmp(a));
        let mid = v.len() / 2;
        return Some(v[mid] + (v[mid - 1] - v[mid]) / 4.0);
    }
    correct(v)
}

fn rejects(broken: fn(&mut [f64]) -> Option<f64>) -> bool {
    panic::catch_unwind(|| check_median(broken)).is_err()
}

/// Accepts a correct median
#[test]
fn accepts_correct() {
    check_median(correct);
}

/// Catches a median that forgets to sort
#[test]
fn catches_no_sort() {
    assert!(rejects(no_sort), "your checks passed a median that never sorts");
}

/// Catches a median that takes the upper middle value for even lengths
#[test]
fn catches_even_bug() {
    assert!(rejects(even_takes_upper), "your checks passed a median that gets even lengths wrong");
}

/// Catches a median that panics on an empty slice
#[test]
fn catches_empty_panic() {
    assert!(rejects(panics_on_empty), "your checks passed a median that panics on []");
}

/// Catches a median that returns None for a single value
#[test]
fn catches_single_value() {
    assert!(rejects(none_for_one), "your checks passed a median that returns None for one value");
}

/// Catches a median that is only wrong when the middle values are far apart
#[test]
fn catches_subtle_bug() {
    assert!(rejects(sorts_descending_for_even), "your checks passed a median that is wrong for even lengths with a gap between the middle values");
}

@@hint
Think about which inputs make each bug visible: an empty slice, a single value, an unsorted odd-length slice, and even-length slices. An even-length slice like `[2.0, 4.0]` hides some bugs, because many wrong formulas happen to give the right answer when the middle values are close.

@@hint
Use unsorted inputs (so a missing sort shows), and an even-length case whose two middle values are far apart, like `[1.0, 2.0, 100.0, 200.0]` with median 51.0.
:::

:::exercise prust-mock-sensor Test with a mock
Write a `FakeButton` that implements the `Button` trait by returning the values from a list, one per call (and `false` once the list runs out). Then write `count_presses(button: &mut impl Button, polls: usize) -> u32` that polls the button `polls` times and counts **presses**: changes from not-pressed to pressed. Holding the button down counts once.

@@starter
trait Button {
    fn is_pressed(&mut self) -> bool;
}

struct FakeButton {
    states: Vec<bool>,
    next: usize,
}

impl FakeButton {
    fn new(states: Vec<bool>) -> FakeButton {
        FakeButton { states, next: 0 }
    }
}

// impl Button for FakeButton { ... }

fn count_presses(button: &mut impl Button, polls: usize) -> u32 {
    todo!()
}

@@solution
trait Button {
    fn is_pressed(&mut self) -> bool;
}

struct FakeButton {
    states: Vec<bool>,
    next: usize,
}

impl FakeButton {
    fn new(states: Vec<bool>) -> FakeButton {
        FakeButton { states, next: 0 }
    }
}

impl Button for FakeButton {
    fn is_pressed(&mut self) -> bool {
        let state = self.states.get(self.next).copied().unwrap_or(false);
        self.next += 1;
        state
    }
}

fn count_presses(button: &mut impl Button, polls: usize) -> u32 {
    let mut was_pressed = false;
    let mut count = 0;
    for _ in 0..polls {
        let pressed = button.is_pressed();
        if pressed && !was_pressed {
            count += 1;
        }
        was_pressed = pressed;
    }
    count
}

@@tests
/// The fake replays its states, then reports false
#[test]
fn fake_replays() {
    let mut b = FakeButton::new(vec![true, false]);
    assert!(b.is_pressed());
    assert!(!b.is_pressed());
    assert!(!b.is_pressed());
}

/// Holding the button counts as one press
#[test]
fn hold_counts_once() {
    let mut b = FakeButton::new(vec![false, true, true, true, false]);
    assert_eq!(count_presses(&mut b, 5), 1);
}

/// Separate presses are counted
#[test]
fn separate_presses() {
    let mut b = FakeButton::new(vec![true, false, true, true, false, true]);
    assert_eq!(count_presses(&mut b, 10), 3);
}

@@hint
In the fake: `self.states.get(self.next).copied().unwrap_or(false)`, then increase `self.next`.

@@hint
In `count_presses`, remember the previous state. A press is `pressed && !was_pressed`.
:::

:::quiz prust-testing-check Quick check
? Why are unit tests wrapped in `#[cfg(test)]`?
- [x] So they're only compiled when running tests, not in the final program
- [ ] To make them run in parallel
- [ ] It's required for assert_eq!
> `cfg(test)` is conditional compilation: the module disappears from normal builds.

? Where are doc tests written?
- [ ] In tests/
- [x] In code blocks inside /// documentation comments
- [ ] In README.md only
> `cargo test` compiles and runs every example in your docs.

? How do you unit test logic that reads a hardware sensor?
- [ ] You can't without hardware
- [x] Put the sensor behind a trait and use a fake implementation in tests
- [ ] Use unsafe code
> Traits let the same logic run against a real driver or a mock.

? Your tests reach 100% line coverage. What does that tell you?
- [ ] The code has no bugs
- [x] Every line ran during the tests, but not that the tests checked the results
- [ ] Mutation testing is unnecessary
> Coverage finds untested code. Whether the tests would notice a wrong answer is what mutation testing measures.

? Which property is the best fit for a property test of a JSON encoder and decoder?
- [ ] The output is shorter than 1 KB
- [x] Decoding what was encoded gives back the original value
- [ ] Encoding takes less than a millisecond
> Round trips are the classic property: true for every input, and easy to state.

? A function parses packets from the network. Which kind of testing is most likely to find a panic on malformed input that nobody thought of?
- [ ] More example-based unit tests
- [x] Fuzzing
- [ ] Snapshot tests
> A fuzzer generates millions of unusual inputs, guided towards unexplored code.
:::
