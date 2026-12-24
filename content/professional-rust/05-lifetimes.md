---
title: Lifetimes
summary: How the compiler proves references are always valid, when you have to write lifetime annotations, several lifetimes in one signature, structs that borrow, and why a struct can't borrow from itself.
minutes: 65
kind: lesson
language: rust
---

Every reference in Rust has a **lifetime**: the stretch of code during which it's valid. Most of the time the compiler works lifetimes out by itself. Occasionally it needs a hint, and that's what the strange-looking `'a` syntax is for.

## The problem lifetimes solve

Which string does this function return a reference to?

```rust expect-error
fn longer(a: &str, b: &str) -> &str {
    if a.len() >= b.len() { a } else { b }
}

fn main() {
    println!("{}", longer("Arsenal", "Chelsea"));
}
```

The compiler can't tell whether the result borrows from `a` or from `b`, so it can't check that callers keep the right one alive. The error message suggests the fix:

```rust
fn longer<'a>(a: &'a str, b: &'a str) -> &'a str {
    if a.len() >= b.len() { a } else { b }
}

fn main() {
    let home = String::from("Wolverhampton");
    let result;
    {
        let away = String::from("Spurs");
        result = longer(&home, &away);
        println!("{result}");
    }
}
```

`<'a>` declares a lifetime parameter (lifetimes are written with an apostrophe and usually a short name). The signature says: "the result lives at most as long as **both** inputs". Annotations don't change how long anything lives; they describe the relationship so the compiler can check every call.

Now the borrow checker can catch a real bug. Move the `println!` outside the inner block and it refuses to compile, because `result` might point at `away`, which has already been dropped:

```rust expect-error
fn longer<'a>(a: &'a str, b: &'a str) -> &'a str {
    if a.len() >= b.len() { a } else { b }
}

fn main() {
    let home = String::from("Wolverhampton");
    let result;
    {
        let away = String::from("Spurs");
        result = longer(&home, &away);
    }
    println!("{result}");
}
```

## Lifetime elision: why you rarely write them

You've written dozens of functions returning references without annotations. The compiler applies three **elision rules**:

1. Each reference parameter gets its own lifetime.
2. If there's exactly one input lifetime, the output gets that lifetime.
3. If one of the parameters is `&self` or `&mut self`, the output gets `self`'s lifetime.

So `fn first_word(s: &str) -> &str` needs nothing: there's only one input, so the output must borrow from it. You only annotate when there are several reference inputs and the compiler can't guess, as in `longer`.

## Structs that hold references

A struct can borrow data instead of owning it, if it promises not to outlive that data. This is common in fast parsers: no copying, just views into the original text:

```rust
#[derive(Debug)]
struct MatchLine<'a> {
    home: &'a str,
    away: &'a str,
    score: &'a str,
}

fn parse(line: &str) -> Option<MatchLine<'_>> {
    let mut parts = line.split(',');
    Some(MatchLine { home: parts.next()?, away: parts.next()?, score: parts.next()? })
}

fn main() {
    let csv = String::from("Arsenal,Chelsea,2-1\nSpurs,Leeds,0-0");
    let matches: Vec<MatchLine> = csv.lines().filter_map(parse).collect();
    println!("{matches:?}");
    println!("{} v {}: {}", matches[0].home, matches[0].away, matches[0].score);
    // drop(csv) here would not compile: the matches still borrow from it
}
```

`MatchLine<'a>` reads "a MatchLine that borrows from something that lives for `'a`". `'_` asks the compiler to infer it. Every `&str` in `matches` points into `csv`: parsing copied no text at all.

:::tip Owned or borrowed?
When learning, prefer structs that **own** their data (`String`, `Vec`). They're simpler and you'll rarely need lifetimes. Reach for borrowing structs when profiling shows that copying is slow, or for zero-copy parsers.
:::

## Several lifetimes in one signature

`longer` used one lifetime for both inputs because the result could come from either. When the result can only come from **one** of the inputs, say so with separate lifetimes, or you'll force callers to keep the other one alive for no reason:

```rust
// The result borrows from `record` only; `field` can be dropped straight away.
fn field_value<'r, 'f>(record: &'r str, field: &'f str) -> Option<&'r str> {
    record
        .split(';')
        .filter_map(|pair| pair.split_once('='))
        .find(|(name, _)| *name == field)
        .map(|(_, value)| value)
}

fn main() {
    let record = String::from("patient=4857;ward=B3;bed=12");
    let ward;
    {
        let wanted = String::from("ward");      // a short-lived String
        ward = field_value(&record, &wanted);
    }                                            // wanted is dropped here
    println!("{ward:?}");                        // fine: ward borrows from record only
}
```

With a single `'a` for both parameters, this `main` wouldn't compile: the compiler would have to assume `ward` might point into `wanted`. Lifetimes in signatures are a promise about **where results come from**, and precise promises give callers more freedom.

## Lifetimes on methods and in impl blocks

A struct with a lifetime parameter needs it in its `impl` block too. The elision rules then usually do the rest:

```rust
struct Tokenizer<'a> {
    rest: &'a str,
}

impl<'a> Tokenizer<'a> {
    fn new(text: &'a str) -> Self {
        Tokenizer { rest: text }
    }

    // Returns &'a str, not &str tied to &mut self: the token borrows from the
    // original text, so it stays valid while the tokenizer moves on.
    fn next_token(&mut self) -> Option<&'a str> {
        let text = self.rest.trim_start();
        if text.is_empty() {
            return None;
        }
        let end = text.find(' ').unwrap_or(text.len());
        let (token, rest) = text.split_at(end);
        self.rest = rest;
        Some(token)
    }
}

fn main() {
    let command = String::from("MOVE  arm-2 to 140");
    let mut tokens = Tokenizer::new(&command);
    let first = tokens.next_token();
    let second = tokens.next_token();      // first is still usable
    println!("{first:?} {second:?} {:?}", tokens.next_token());
}
```

If `next_token` were written `fn next_token(&mut self) -> Option<&str>`, elision rule 3 would tie each token to the `&mut self` borrow, and you couldn't hold `first` while calling `next_token` again. Writing `'a` explicitly says the truth: tokens point into the text, not into the tokenizer.

## Why a struct can't borrow from itself

A natural idea fails: a struct that owns a `String` and also holds slices into it.

```rust expect-error
struct Document {
    text: String,
    first_line: &str,      // meant to point into `text`
}

fn main() {}
```

There's no lifetime you can write for `first_line`: it would have to be "the lifetime of this struct's own `text` field", and Rust has no such thing. The deeper reason is that structs move: if a `Document` moved to a new address, `first_line` would point at the old one. (For a `String` the heap data wouldn't actually move, but the compiler can't rely on that in general.)

The usual fixes, in order of preference:

- **Store positions instead of references**: `first_line: std::ops::Range<usize>`, and slice `&self.text[self.first_line.clone()]` when needed.
- **Split owner and borrower**: keep the `String` in one place and create a borrowing view struct (like `MatchLine<'a>` above) when you need it.
- **Use a crate** such as `ouroboros` or `yoke` that implements self-referential structs with unsafe code reviewed by others. Reach for this last.

## Higher-ranked bounds: for<'a>

Occasionally you'll see `for<'a>` in a bound, usually on closures that take references:

```rust
fn apply_to_lines<F>(text: &str, f: F) -> Vec<usize>
where
    F: for<'a> Fn(&'a str) -> usize,      // F must work for a borrow of ANY lifetime
{
    text.lines().map(|line| f(line)).collect()
}

fn main() {
    let words = |line: &str| line.split_whitespace().count();
    println!("{:?}", apply_to_lines("one two\nthree\nfour five six", words));
}
```

`for<'a> Fn(&'a str) -> usize` reads "for every lifetime `'a`, F can be called with a `&'a str`". It's needed because each line borrowed inside the function has its own short lifetime that the caller can't name. You'll rarely write it, because `Fn(&str) -> usize` is shorthand for exactly this, but it appears in compiler errors and in library documentation, so it's worth recognising.

## 'static

`'static` means "valid for the whole program". String literals are `&'static str`: they're stored in the program file itself. You'll also see `'static` as a bound, `T: 'static`, meaning "T contains no short-lived references", which is required for data sent to a new thread ([Fearless concurrency](/learn/professional-rust/concurrency)) or stored in a global on a microcontroller.

```rust
const GREETING: &'static str = "hello";
static LED_PIN: u8 = 25;

fn main() {
    println!("{GREETING} from GP{LED_PIN}");
}
```

## Practice

:::exercise prust-lifetimes-best Cheapest supplier
A restaurant buys ingredients from several suppliers. Write `cheapest<'a>(quotes: &[(&'a str, u32)]) -> Option<&'a str>` that returns the name of the supplier with the **lowest** price in pence. The returned name must borrow from the input data, not be copied. On ties, return the first.

@@starter
fn cheapest<'a>(quotes: &[(&'a str, u32)]) -> Option<&'a str> {
    todo!()
}

@@solution
fn cheapest<'a>(quotes: &[(&'a str, u32)]) -> Option<&'a str> {
    let mut best: Option<(&'a str, u32)> = None;
    for &(name, price) in quotes {
        match best {
            Some((_, best_price)) if best_price <= price => {}
            _ => best = Some((name, price)),
        }
    }
    best.map(|(name, _)| name)
}

@@tests
/// Picks the lowest price
#[test]
fn lowest() {
    let quotes = [("Fresh Farms", 1_250), ("Valley Produce", 1_180), ("City Wholesale", 1_310)];
    assert_eq!(cheapest(&quotes), Some("Valley Produce"));
}

/// Ties go to the first
#[test]
fn tie() {
    assert_eq!(cheapest(&[("A", 900), ("B", 900)]), Some("A"));
}

/// Empty gives None
#[test]
fn empty() {
    assert_eq!(cheapest(&[]), None);
}

/// The result outlives the slice of quotes, because it borrows the names
#[test]
fn outlives_slice() {
    let name = String::from("Harbour Fish");
    let result = {
        let quotes = vec![(name.as_str(), 2_400)];
        cheapest(&quotes)
    };
    assert_eq!(result, Some("Harbour Fish"));
}

@@hint
Keep `let mut best: Option<(&'a str, u32)> = None;`, update it in a loop, and finish with `best.map(|(name, _)| name)`.
:::

:::exercise prust-lifetimes-split Zero-copy key=value parser
Write `parse_config(text: &str) -> Vec<(&str, &str)>` that turns lines like `pin = 25` into `("pin", "25")`, trimming spaces. Skip blank lines, lines starting with `#`, and lines without `=`. The results must borrow from `text` (no `String`s).

@@starter
fn parse_config(text: &str) -> Vec<(&str, &str)> {
    todo!()
}

@@solution
fn parse_config(text: &str) -> Vec<(&str, &str)> {
    let mut out = Vec::new();
    for line in text.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        if let Some((key, value)) = line.split_once('=') {
            out.push((key.trim(), value.trim()));
        }
    }
    out
}

@@tests
/// Parses key = value lines
#[test]
fn parses() {
    let text = "pin = 25\nbaud=9600";
    assert_eq!(parse_config(text), vec![("pin", "25"), ("baud", "9600")]);
}

/// Skips comments, blanks and junk
#[test]
fn skips() {
    let text = "# settings\n\nled = on\nnonsense\n  # indented comment";
    assert_eq!(parse_config(text), vec![("led", "on")]);
}

/// Splits on the first = only
#[test]
fn first_equals() {
    assert_eq!(parse_config("expr = a=b"), vec![("expr", "a=b")]);
}

@@hint
`line.split_once('=')` returns `Some((before, after))` or `None`. With one input reference, lifetime elision connects the output to `text` automatically.
:::

:::exercise prust-lifetimes-two Borrow from the right input
A hospital system stores records as `key=value` pairs separated by semicolons: `patient=4857;ward=B3;bed=12`. `field_value` returns the value for a key, borrowed from the record.

The signature in the starter uses one lifetime for both parameters, so the last test, which drops the key before using the result, doesn't compile. Read the compiler error, then fix the **signature** so the result borrows only from `record`, and write the body. Return `None` if the key isn't there; keys must match exactly (`war` doesn't match `ward`).

@@starter
fn field_value<'a>(record: &'a str, key: &'a str) -> Option<&'a str> {
    todo!()
}

@@solution
fn field_value<'r>(record: &'r str, key: &str) -> Option<&'r str> {
    record
        .split(';')
        .filter_map(|pair| pair.split_once('='))
        .find(|(name, _)| *name == key)
        .map(|(_, value)| value)
}

@@tests
/// Finds values by key
#[test]
fn finds() {
    let record = "patient=4857;ward=B3;bed=12";
    assert_eq!(field_value(record, "ward"), Some("B3"));
    assert_eq!(field_value(record, "bed"), Some("12"));
}

/// Missing and partial keys give None
#[test]
fn missing() {
    assert_eq!(field_value("patient=4857;ward=B3", "consultant"), None);
    assert_eq!(field_value("patient=4857;ward=B3", "war"), None);
    assert_eq!(field_value("", "ward"), None);
}

/// The key can be dropped before the result is used
#[test]
fn key_dropped_first() {
    let record = String::from("patient=4857;ward=B3");
    let ward;
    {
        let key = String::from("ward");
        ward = field_value(&record, &key);
    }
    assert_eq!(ward, Some("B3"));
}

@@hint
Give `record` its own lifetime and leave `key` without one: `fn field_value<'r>(record: &'r str, key: &str) -> Option<&'r str>`. Now the signature says the result comes from `record` only.

@@hint
For the body: `record.split(';')`, then `.filter_map(|pair| pair.split_once('='))`, then `.find(|(name, _)| *name == key)`, then take the value.
:::

:::quiz prust-lifetimes-check Quick check
? Do lifetime annotations change how long values live?
- [ ] Yes, they extend lifetimes
- [x] No, they describe relationships so the compiler can check them
> Annotations are a contract between a function and its callers.

? Why does `fn first(s: &str) -> &str` need no annotation?
- [x] With one input reference, the output must borrow from it (elision)
- [ ] &str is 'static
- [ ] Return values never need lifetimes
> The elision rules cover the common cases.

? What does `T: 'static` require?
- [ ] T is a constant
- [x] T holds no references that could expire, so it can be kept as long as needed
- [ ] T lives on the stack
> Owned types like String and Vec<u8> satisfy 'static; a `&'a str` with a short 'a doesn't.

? A struct owns a `String` and you want it to also keep a `&str` pointing at the first word of that string. What's the usual fix?
- [ ] Add a lifetime parameter `'self`
- [x] Store the word's position (a range of byte indexes) and slice the string when needed
- [ ] Make the field `&'static str`
> A struct can't borrow from its own fields. Positions are owned data, so the problem disappears.

? `fn lookup<'a>(table: &'a Table, key: &'a str) -> &'a Row` makes callers keep `key` alive as long as the row. How should it be written?
- [x] `fn lookup<'t>(table: &'t Table, key: &str) -> &'t Row`
- [ ] `fn lookup(table: &Table, key: &str) -> &Row`
- [ ] `fn lookup<'a>(table: &'a Table, key: &'a str) -> &'static Row`
> The row comes from the table, so only the table's lifetime should be connected to it. (Without annotations, elision can't decide between the two inputs.)
:::
