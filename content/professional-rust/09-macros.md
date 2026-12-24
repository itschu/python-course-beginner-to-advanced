---
title: Macros
summary: Write declarative macros with macro_rules (fragments, repetition, hygiene), know when a macro is the right tool, see how derive and procedural macros work, and read expanded code.
minutes: 65
kind: lesson
language: rust
---

You've used macros since your first program: `println!`, `vec!`, `format!`, `assert_eq!`, `todo!`, and every `#[derive(...)]`. They're how Rust does things a function can't: take any number of arguments, check a format string at compile time, or write a whole `impl` block for you.

This lesson shows you how to write your own, and, just as important, when not to. Macros are powerful and easy to overuse: a function is easier to read, debug and get help with from your editor. Reach for a macro when a function, generic or trait genuinely can't do the job.

## What a macro is

A macro is code that **writes code** at compile time. The compiler sees `vec![1, 2, 3]`, runs the `vec!` macro on those tokens, and replaces the call with the code the macro produces, roughly a `Vec` built from an array, *before* type checking. That's why macros can do things functions can't:

- **Any number of arguments.** Rust functions have a fixed number of parameters. `println!` takes one, two or ten.
- **Generate items.** A macro can produce structs, `impl` blocks and functions. A function can only run code.
- **Inspect syntax.** `println!("{name}")` reads its format string at compile time and fails to compile if `name` doesn't exist. A function would only see the string at run time.

Rust has two kinds:

| Kind | Written with | Typical use |
| --- | --- | --- |
| **Declarative** macros | `macro_rules!`, in any crate | removing repetitive code, small variadic helpers |
| **Procedural** macros | Rust functions in a special crate, usually with `syn` and `quote` | `#[derive(Serialize)]`, attributes like `#[tokio::main]`, `sqlx::query!` |

## Your first macro_rules

A `macro_rules!` macro is a list of **rules**. Each rule is a pattern to match against the call's tokens, and a template to produce:

```rust
macro_rules! square {
    ($x:expr) => {
        $x * $x
    };
}

fn main() {
    println!("{}", square!(7));
    println!("{}", square!(1 + 2));     // 9, not 1 + 2 * 1 + 2 = 5
}
```

`$x:expr` means "match one Rust expression and call it `$x`". The second call shows a key difference from C's text-substitution macros: `$x` is captured as a *whole expression*, so `square!(1 + 2)` is `(1 + 2) * (1 + 2)`.

There's still a trap. The expression is pasted in twice, so it's also **evaluated** twice:

```rust
macro_rules! square {
    ($x:expr) => {
        $x * $x
    };
}

macro_rules! square_once {
    ($x:expr) => {{
        let value = $x;          // evaluate once, then reuse
        value * value
    }};
}

fn next_reading(counter: &mut i32) -> i32 {
    *counter += 1;
    *counter
}

fn main() {
    let mut calls = 0;
    println!("square:      {}", square!(next_reading(&mut calls)));       // 1 * 2
    println!("calls so far: {calls}");
    let mut calls = 0;
    println!("square_once: {}", square_once!(next_reading(&mut calls)));  // 1 * 1
    println!("calls so far: {calls}");
}
```

The double braces in `square_once` matter: the outer pair belongs to the rule, the inner pair makes the expansion a block, so the macro can contain statements and still be used as an expression.

## Fragment specifiers

The part after the colon says what kind of syntax a variable matches:

| Specifier | Matches | Example |
| --- | --- | --- |
| `expr` | an expression | `2 + 3`, `f(x)`, `"text"` |
| `ident` | an identifier (a name) | `OrderId`, `count` |
| `ty` | a type | `u64`, `Vec<String>` |
| `literal` | a literal | `42`, `"ORD"`, `true` |
| `pat` | a pattern | `Some(x)`, `1..=5` |
| `block` | a block in braces | `{ a + b }` |
| `path` | a path | `std::io::Error` |
| `tt` | a single token tree: one token, or anything in matching brackets | the escape hatch |
| `item`, `stmt`, `vis`, `lifetime`, `meta` | items, statements, visibility, lifetimes, attribute contents | rarer |

A macro can have several rules. They're tried in order, and the first that matches wins, like `match` arms. Literal tokens in a pattern, like `=>` or a keyword, must appear exactly.

## Repetition

`$( ... ),*` matches a pattern repeated zero or more times, separated by commas; `$( ... );+` matches one or more, separated by semicolons. In the template, the same `$( ... )*` repeats the output once per match:

```rust
use std::collections::HashMap;

macro_rules! hashmap {
    () => {
        HashMap::new()
    };
    ($($key:expr => $value:expr),+ $(,)?) => {{
        let mut map = HashMap::new();
        $(
            map.insert($key, $value);
        )*
        map
    }};
}

fn main() {
    let status_text = hashmap! {
        200 => "OK",
        404 => "Not Found",
        503 => "Service Unavailable",      // a trailing comma is allowed by $(,)?
    };
    let mut codes: Vec<_> = status_text.keys().collect();
    codes.sort();
    println!("{codes:?}");
    println!("{}", status_text[&404]);

    let empty: HashMap<&str, u32> = hashmap! {};
    println!("{}", empty.len());
}
```

`$(,)?` is an optional trailing comma: a small courtesy that makes the macro behave like Rust's own syntax. The separate `()` rule handles an empty map; without it, `hashmap! {}` would expand to a `let mut map` that's never changed, and the compiler would warn about the unneeded `mut`.

Repetitions can also be handled by **recursion**: a rule that deals with the first item and calls the macro again on the rest. That's how you'd write a `max_of!(a, b, c)`, which you'll do in the first exercise.

## Hygiene and paths

Macros are **hygienic** for local variables: a variable created inside a macro can't clash with one in the caller's code, even if they have the same name.

```rust
macro_rules! double_it {
    ($x:expr) => {{
        let value = $x * 2;     // this `value` belongs to the macro
        value
    }};
}

fn main() {
    let value = 10;
    let result = double_it!(value + 1);   // `value` here is the caller's 10
    println!("{value} {result}");          // 10 22
}
```

Hygiene doesn't cover everything. Items a macro defines (functions, structs) are visible by their names, which is what you want when generating types. And paths inside a macro are resolved where the macro is *used*. A macro exported from a library should therefore write `$crate::module::item` for its own items and `::std::...` for the standard library, so it works whatever the user has imported.

To use a `macro_rules!` macro, it must be defined **above** the code that calls it in the file (macros are visible in textual order), or exported from a crate with `#[macro_export]`, which puts it at the crate root.

## Generating items: a family of ID types

Here's a typical real use. An order system has many kinds of ID (orders, customers, invoices, shipments), and each should be its own newtype so they can't be mixed up (see [Resources and API patterns](/learn/professional-rust/resources-and-api-patterns)). Writing the same struct and `Display` impl four times is exactly the repetition a macro removes:

```rust
macro_rules! id_type {
    ($name:ident, $prefix:literal) => {
        #[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
        pub struct $name(u64);

        impl $name {
            pub fn new(value: u64) -> Self {
                $name(value)
            }
        }

        impl std::fmt::Display for $name {
            fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                write!(f, "{}-{:06}", $prefix, self.0)
            }
        }
    };
}

id_type!(OrderId, "ORD");
id_type!(CustomerId, "CUS");
id_type!(InvoiceId, "INV");

fn bill(customer: CustomerId, order: OrderId) -> InvoiceId {
    println!("billing {customer} for {order}");
    InvoiceId::new(order_number(order) + 900_000)
}

fn order_number(order: OrderId) -> u64 {
    order.0
}

fn main() {
    let invoice = bill(CustomerId::new(17), OrderId::new(1182));
    println!("{invoice}");
    // bill(OrderId::new(1182), CustomerId::new(17));   // doesn't compile: arguments swapped
}
```

`$name:ident` lets the macro define a type with a name chosen by the caller, and `$prefix:literal` carries the text. Each call produces a full, independent type. This is the kind of macro worth writing: small, obviously correct once read, and removing real duplication.

## How derive works: procedural macros

`#[derive(Debug)]` isn't magic, and it isn't a `macro_rules!` macro either. It's a **procedural macro**: an ordinary Rust function that the compiler runs during compilation. It receives the struct's tokens and returns new tokens: the `impl` block.

You can see exactly what any macro generates with [`cargo expand`](https://github.com/dtolnay/cargo-expand) (install it with `cargo install cargo-expand`; it needs the nightly toolchain installed, `rustup toolchain install nightly`, but your project can stay on stable). Here is part of the real output for the `id_type!` call above and for `#[derive(Debug)]` on a `Point { x: f64, y: f64 }`, from rustc 1.97, lightly trimmed:

```rust static
pub struct OrderId(u64);
#[automatically_derived]
impl ::core::fmt::Debug for OrderId {
    #[inline]
    fn fmt(&self, f: &mut ::core::fmt::Formatter) -> ::core::fmt::Result {
        ::core::fmt::Formatter::debug_tuple_field1_finish(f, "OrderId", &&self.0)
    }
}
// ... Clone, Copy, PartialEq, Eq and Hash impls ...
impl std::fmt::Display for OrderId {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_fmt(format_args!("{0}-{1:06}", "ORD", self.0))
    }
}

#[automatically_derived]
impl ::core::fmt::Debug for Point {
    #[inline]
    fn fmt(&self, f: &mut ::core::fmt::Formatter) -> ::core::fmt::Result {
        ::core::fmt::Formatter::debug_struct_field2_finish(f, "Point", "x", &self.x, "y", &&self.y)
    }
}
```

Three things to notice. Our macro's `$name` and `$prefix` have been replaced by `OrderId` and `"ORD"`. The derives inside the macro expanded in turn. And `write!` itself is a macro, expanded to `f.write_fmt(format_args!(...))`. When a macro misbehaves, reading the expansion is usually the fastest way to see why.

There are three kinds of procedural macro:

| Kind | Looks like | Examples |
| --- | --- | --- |
| Derive | `#[derive(Serialize)]` on a struct or enum | `serde`, `thiserror`, `clap` |
| Attribute | `#[tokio::main]`, `#[tracing::instrument]` on an item | wraps or rewrites the item |
| Function-like | `sqlx::query!("SELECT ...")`, `serde_json::json!({...})` | arbitrary syntax inside |

A procedural macro lives in its own crate with `proc-macro = true` in `Cargo.toml`. Nearly all of them use two crates by David Tolnay: **`syn`** parses the incoming tokens into a syntax tree, and **`quote`** turns Rust-like templates back into tokens. Here's a complete derive macro that adds a `field_names()` function to a struct. It needs two crates and a terminal, so it can't run on this site; it builds with syn 3.0 and quote 1.0:

```toml
# field_names/Cargo.toml
[package]
name = "field_names"
version = "0.1.0"
edition = "2024"

[lib]
proc-macro = true

[dependencies]
syn = "3"
quote = "1"
```

```rust static
// field_names/src/lib.rs
use proc_macro::TokenStream;
use quote::quote;
use syn::{parse_macro_input, Data, DeriveInput, Fields};

/// Adds `fn field_names() -> &'static [&'static str]` to a struct with named fields.
#[proc_macro_derive(FieldNames)]
pub fn derive_field_names(input: TokenStream) -> TokenStream {
    let input = parse_macro_input!(input as DeriveInput);    // tokens -> syntax tree
    let name = &input.ident;

    let fields = match &input.data {
        Data::Struct(data) => match &data.fields {
            Fields::Named(named) => &named.named,
            _ => {
                return syn::Error::new_spanned(name, "FieldNames needs named fields")
                    .to_compile_error()
                    .into();
            }
        },
        _ => {
            return syn::Error::new_spanned(name, "FieldNames only works on structs")
                .to_compile_error()
                .into();
        }
    };
    let names = fields.iter().map(|f| f.ident.as_ref().unwrap().to_string());

    // quote! is a template: #name inserts a value, #(#names),* repeats like macro_rules.
    let expanded = quote! {
        impl #name {
            pub fn field_names() -> &'static [&'static str] {
                &[#(#names),*]
            }
        }
    };
    expanded.into()                                           // syntax -> tokens
}
```

```rust static
// app/src/main.rs, with field_names = { path = "../field_names" } in its Cargo.toml
use field_names::FieldNames;

#[derive(FieldNames)]
struct Reading {
    sensor_id: u32,
    celsius: f64,
}

fn main() {
    println!("{:?}", Reading::field_names());   // ["sensor_id", "celsius"]
}
```

Notice how errors are reported: `syn::Error::new_spanned` points the compile error at the struct's name in the *user's* code, so `#[derive(FieldNames)]` on an enum produces a clear message in the right place rather than a confusing error inside generated code. Good procedural macros spend much of their code on this.

You'll write procedural macros rarely. You'll *use* them constantly, and knowing that `#[derive(Serialize)]` simply generates an `impl Serialize for YourType` makes the error messages from serde, thiserror and clap much easier to understand.

## When to write a macro

Write a macro when:

- the same structure is repeated across several **items** (types, impls, test functions) and only names or constants change;
- you need a variable number of arguments, as in `hashmap!` or `assert_close!(a, b, tolerance = 1e-9)`;
- you're building a small domain-specific syntax that the team will use a lot, such as a table of hardware registers or test cases.

Don't write one when a function, a generic function or a trait would do. Macros are harder to read, the compiler's errors inside them are worse, and editors understand them less well. A useful test: if you could write it as `fn` with generics, do that.

## Common mistakes

- **Evaluating an argument twice**, as in `square!`. Bind it with `let` first.
- **Missing braces**: a template with several statements used as an expression needs `{{ ... }}`.
- **Bare paths in exported macros.** Use `$crate::` and `::std::`, or the macro breaks for users who haven't imported the same names.
- **A macro where a generic function would do.** `macro_rules! add_vat` is just a worse `fn add_vat`.
- **Confusing errors for bad input.** Add a final rule that matches anything and calls `compile_error!("usage: id_type!(Name, \"PREFIX\")")`, so misuse gets a helpful message.

## How it's done at work

Most teams write few macros and use many. Typical home-grown ones generate families of similar types (IDs, units, error conversions), table-driven tests, and register maps in embedded code. Procedural macros live in a separate `*-macros` or `*-derive` crate next to the main one, and are tested with snapshot tests of `cargo expand` output and compile-fail tests (the `trybuild` crate). Reviewers ask: could this be a function? Is the macro's input syntax obvious from one example? Does misuse produce a clear error?

## Practice

:::exercise prust-macro-max A variadic maximum
Write a macro `max_of!` that returns the largest of one or more expressions: `max_of!(7)` is `7`, `max_of!(3, 9, 2)` is `9`. Each argument must be evaluated exactly once. It should work for any type that can be compared with `>`, such as integers and `char`.

Use two rules: one for a single expression, and one that handles the first expression and recurses on the rest.

@@starter
macro_rules! max_of {
    ($($x:expr),+) => {
        todo!()
    };
}

@@solution
macro_rules! max_of {
    ($x:expr) => {
        $x
    };
    ($first:expr, $($rest:expr),+) => {{
        let first = $first;
        let rest = max_of!($($rest),+);
        if first > rest { first } else { rest }
    }};
}

@@tests
/// One argument is returned as it is
#[test]
fn one() {
    assert_eq!(max_of!(7), 7);
}

/// Finds the largest of several
#[test]
fn several() {
    assert_eq!(max_of!(3, 9, 2), 9);
    assert_eq!(max_of!(-5, -2, -9, -3), -2);
    assert_eq!(max_of!('m', 'z', 'a'), 'z');
}

/// Works with expressions, evaluating each once
#[test]
fn evaluates_once() {
    let mut calls = 0;
    let mut reading = |v: i32| {
        calls += 1;
        v
    };
    assert_eq!(max_of!(reading(4), reading(10), reading(1) + 1), 10);
    assert_eq!(calls, 3);
}

@@hint
The single-expression rule is just `($x:expr) => { $x };`. Put it first, so it's tried first.

@@hint
The recursive rule matches `($first:expr, $($rest:expr),+)`. In its body (inside `{{ ... }}`), bind `let first = $first;` and `let rest = max_of!($($rest),+);`, then return the larger.
:::

:::exercise prust-macro-hashmap A hashmap! macro
Write `hashmap!` so that

```text
hashmap! { "LHR" => "London Heathrow", "MAN" => "Manchester" }
```

builds a `HashMap` with those entries. It must accept no entries at all (`hashmap! {}`), and an optional trailing comma after the last entry. If a key appears twice, the later value wins (that's what `insert` does).

@@starter
use std::collections::HashMap;

macro_rules! hashmap {
    () => {
        todo!()
    };
}

@@solution
use std::collections::HashMap;

macro_rules! hashmap {
    () => {
        HashMap::new()
    };
    ($($key:expr => $value:expr),+ $(,)?) => {{
        let mut map = HashMap::new();
        $(
            map.insert($key, $value);
        )*
        map
    }};
}

@@tests
/// Builds a map from pairs
#[test]
fn pairs() {
    let airports = hashmap! { "LHR" => "London Heathrow", "MAN" => "Manchester" };
    assert_eq!(airports.len(), 2);
    assert_eq!(airports["MAN"], "Manchester");
}

/// A trailing comma is fine
#[test]
fn trailing_comma() {
    let stock = hashmap! {
        "SKU-1" => 40,
        "SKU-2" => 7,
    };
    assert_eq!(stock["SKU-2"], 7);
}

/// An empty map
#[test]
fn empty() {
    let m: HashMap<u16, &str> = hashmap! {};
    assert!(m.is_empty());
}

/// Later values win, and keys can be any expression
#[test]
fn later_wins() {
    let base = 400;
    let m = hashmap! { base + 4 => "Not Found", 200 => "OK", 404 => "Gone" };
    assert_eq!(m.len(), 2);
    assert_eq!(m[&404], "Gone");
}

@@hint
Use two rules. `() => { HashMap::new() };` handles the empty map. The other matches the pairs with a repetition: `($($key:expr => $value:expr),+ $(,)?)`, where `$(,)?` allows one optional trailing comma.

@@hint
In the template, create the map, then `$( map.insert($key, $value); )*` repeats the insert once per pair, then end the block with `map`. Use double braces so the whole thing is one expression.
:::

:::exercise prust-macro-id-type A family of ID types
Write `id_type!(Name, "PREFIX")` that generates a newtype ID, like the one in the lesson but with parsing too. For `id_type!(OrderId, "ORD")` it must produce:

- `pub struct OrderId(u64)`, deriving `Debug, Clone, Copy, PartialEq, Eq, Hash`
- `OrderId::new(value: u64) -> OrderId` and `value(&self) -> u64`
- `Display`, showing the prefix, a dash and the number padded to 6 digits: `ORD-001182`
- `OrderId::parse(text: &str) -> Option<OrderId>`, the reverse: it accepts exactly `PREFIX-` followed by one or more digits (`ORD-1182` is fine too), and returns `None` for anything else, including another type's prefix.

The tests call the macro three times, for `OrderId`, `CustomerId` and `InvoiceId`.

@@starter
macro_rules! id_type {
    ($name:ident, $prefix:literal) => {
        // generate the struct and its impls here
    };
}

id_type!(OrderId, "ORD");
id_type!(CustomerId, "CUS");
id_type!(InvoiceId, "INV");

@@solution
macro_rules! id_type {
    ($name:ident, $prefix:literal) => {
        #[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
        pub struct $name(u64);

        impl $name {
            pub fn new(value: u64) -> Self {
                $name(value)
            }

            pub fn value(&self) -> u64 {
                self.0
            }

            pub fn parse(text: &str) -> Option<Self> {
                let digits = text.strip_prefix($prefix)?.strip_prefix('-')?;
                if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
                    return None;
                }
                digits.parse().ok().map($name)
            }
        }

        impl std::fmt::Display for $name {
            fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                write!(f, "{}-{:06}", $prefix, self.0)
            }
        }
    };
}

id_type!(OrderId, "ORD");
id_type!(CustomerId, "CUS");
id_type!(InvoiceId, "INV");

@@tests
use std::collections::HashSet;

/// Displays with the prefix and six digits
#[test]
fn display() {
    assert_eq!(OrderId::new(1182).to_string(), "ORD-001182");
    assert_eq!(CustomerId::new(17).to_string(), "CUS-000017");
    assert_eq!(InvoiceId::new(1_234_567).to_string(), "INV-1234567");
}

/// Parses its own prefix, padded or not
#[test]
fn parses() {
    assert_eq!(OrderId::parse("ORD-001182"), Some(OrderId::new(1182)));
    assert_eq!(OrderId::parse("ORD-7").map(|id| id.value()), Some(7));
}

/// Rejects other prefixes and junk
#[test]
fn rejects() {
    assert_eq!(OrderId::parse("CUS-000017"), None);
    assert_eq!(OrderId::parse("ORD-"), None);
    assert_eq!(OrderId::parse("ORD-12a"), None);
    assert_eq!(OrderId::parse("ORD-+12"), None);
    assert_eq!(OrderId::parse("ORD001182"), None);
    assert_eq!(CustomerId::parse("ord-000001"), None);
}

/// Display and parse round-trip
#[test]
fn round_trip() {
    let id = InvoiceId::new(42);
    assert_eq!(InvoiceId::parse(&id.to_string()), Some(id));
}

/// The derives work: copy, hash and compare
#[test]
fn derives() {
    let a = CustomerId::new(1);
    let b = a;
    let set: HashSet<CustomerId> = [a, b, CustomerId::new(2)].into_iter().collect();
    assert_eq!(set.len(), 2);
    assert_eq!(format!("{a:?}"), "CustomerId(1)");
}

@@hint
Start from the lesson's `id_type!` and add `value` and `parse` to the `impl $name` block. `$prefix` can be used anywhere a string literal can.

@@hint
In `parse`, `text.strip_prefix($prefix)?.strip_prefix('-')?` leaves the digits (the `?` returns `None` if either prefix is missing). `"+12".parse::<u64>()` succeeds, so check every byte is a digit before parsing. `.map($name)` wraps the number, because a tuple struct's name works like a function.
:::

:::quiz prust-macros-check Quick check
? Why can `println!` take any number of arguments when a Rust function can't?
- [ ] It's built into the compiler as a special function
- [x] It's a macro: it expands at compile time into code that handles exactly the arguments given
- [ ] It takes a slice of arguments
> Macros match the call's tokens and generate code for them, so variadic syntax is possible.

? A teammate writes `macro_rules! add_tax { ($x:expr) => { $x * 1.2 } }`. What should you suggest in review?
- [ ] Add `{{ }}` around the body
- [x] Make it a function: `fn add_tax(x: f64) -> f64`
- [ ] Use `$x:literal` instead
> Nothing here needs a macro. A function is easier to read, type-check and debug.

? `macro_rules! log_twice { ($e:expr) => { println!("{}", $e); println!("{}", $e); } }` is called as `log_twice!(queue.pop().unwrap())`. What happens?
- [ ] One item is popped and printed twice
- [x] Two different items are popped, because the expression is evaluated twice
- [ ] It doesn't compile
> The expression is pasted in twice. Bind it once with `let value = $e;` inside the macro.

? What does `#[derive(Debug)]` actually do?
- [ ] Turns on a debugging mode for the type
- [x] Runs a procedural macro that generates an `impl Debug` block for the type
- [ ] Copies Debug code from the standard library at run time
> `cargo expand` shows the generated `impl`. serde's and thiserror's derives work the same way.

? An exported macro calls `HashMap::new()`. A user whose file doesn't import `HashMap` gets a compile error from inside your macro. What's the fix?
- [x] Use a full path in the macro: `::std::collections::HashMap::new()`
- [ ] Tell users to import HashMap
- [ ] Mark the macro `#[macro_export]`
> Paths in a macro resolve where it's used, so exported macros spell out full paths (and `$crate::` for their own items).
:::

## What's next

Macros remove repetition from code. [Testing and documentation](/learn/professional-rust/testing-and-documentation) makes sure the code that remains does what you think, including tests that are themselves generated by small macros.
