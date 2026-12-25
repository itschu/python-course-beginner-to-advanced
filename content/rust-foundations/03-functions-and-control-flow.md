---
title: Functions and control flow
summary: Functions with typed parameters, expressions versus statements, if, loop, while and for.
minutes: 50
kind: lesson
language: rust
---

## Functions

A Rust function lists the type of every parameter and of the return value. Python type hints are optional suggestions; in Rust they're required and enforced:

```rust
fn with_vat(net: f64) -> f64 {
    net * 1.2
}

fn print_line(item: &str, net: f64) {        // no -> means it returns nothing
    println!("{item}: {:.2} including VAT", with_vat(net));
}

fn main() {
    print_line("Kettle", 24.99);
    print_line("Toaster", 31.50);
    print_line("Mug", 4.25);
}
```

Functions can be defined in any order: `main` can call a function written below it.

## Expressions and statements

This is the idea that makes Rust code look different from Python. Almost everything in Rust is an **expression**: it produces a value. A **statement** performs an action and produces nothing. Adding `;` to the end of an expression turns it into a statement.

The last expression of a block `{ ... }` is the block's value. That's why the function above has no `return`: its body is the expression `net * 1.2`.

```rust
fn main() {
    let average_ms = {
        let total = 38.0 + 41.0 + 120.0;
        total / 3.0                      // no semicolon: the block's value
    };
    println!("Average latency: {average_ms:.1} ms");
}
```

A common beginner mistake is a stray semicolon at the end of a function:

```rust expect-error
fn double(x: i32) -> i32 {
    x * 2;
}

fn main() {
    println!("{}", double(4));
}
```

The error says `expected i32, found ()`. `()` is called the **unit type**: the "nothing" value, Rust's version of `None` for functions that return nothing. The semicolon turned `x * 2` into a statement, so the body produced `()`. The compiler even suggests removing it.

You *can* use `return` to leave a function early, just like Python:

```rust
// How long to wait before retrying a failed network request:
// 100 ms, then 200, 400, 800, ... but never more than 30 seconds.
fn backoff_ms(attempt: u32) -> u64 {
    if attempt >= 9 {
        return 30_000;    // 100 × 2⁹ would be over the cap: stop growing
    }
    100 * 2_u64.pow(attempt)
}

fn main() {
    for attempt in [0, 1, 2, 8, 9, 40] {
        println!("attempt {attempt}: wait {} ms", backoff_ms(attempt));
    }
}
```

## if is an expression

`if` works like Python's, without the colon and with braces. The condition must be a `bool`: Rust doesn't treat `0`, `""` or empty lists as false.

```rust
fn main() {
    let tyre_kpa = 205;               // a tyre-pressure sensor reading
    if tyre_kpa < 180 {
        println!("Low pressure: check the tyre");
    } else if tyre_kpa > 260 {
        println!("Over-inflated");
    } else {
        println!("Pressure OK");
    }
}
```

Because `if` is an expression, it can produce a value, which replaces Python's `x if cond else y`:

```rust
fn main() {
    let cpu_percent = 93;
    let label = if cpu_percent > 90 { "alert" } else { "ok" };
    println!("{label}");
}
```

Both branches must have the same type.

## Loops

Rust has three loops.

**`loop`** repeats forever until you `break`. It can return a value from `break`, which is unusual and handy:

```rust
fn main() {
    let mut charge = 100.0;
    let mut hours = 0;
    let hours_to_half = loop {
        charge *= 0.9;            // the battery loses 10% of its charge each hour
        hours += 1;
        if charge < 50.0 {
            break hours;          // the loop's value
        }
    };
    println!("Below half after {hours_to_half} hours ({charge:.2}% left)");
}
```

On a microcontroller, `main` usually ends with a `loop {}` that runs forever: read sensors, update outputs, repeat. You'll write plenty of those in Phase 13.

**`while`** loops while a condition is true:

```rust
fn main() {
    let mut countdown = 3;
    while countdown > 0 {
        println!("{countdown}...");
        countdown -= 1;
    }
    println!("Lift-off!");
}
```

**`for`** loops over anything iterable, like Python's `for`. Ranges are written `start..end` (end excluded, like `range(start, end)`) or `start..=end` (end included):

```rust
fn main() {
    for minute in 0..3 {
        print!("{minute} ");
    }
    println!();
    for minute in (1..=10).step_by(3) {
        print!("{minute} ");
    }
    println!();
    for minute in (1..=3).rev() {
        print!("{minute} ");
    }
    println!();

    let servers = ["web-1", "web-2", "db-1"];
    for (i, server) in servers.iter().enumerate() {
        println!("{}. {server}", i + 1);
    }
}
```

`continue` and `break` work as in Python. When loops are nested, you can label them and break out of the outer one directly, which Python can't do:

```rust
fn main() {
    // Find the first box size (width × height) with an area of 24 that is wider than it is tall.
    'search: for width in 1..10 {
        for height in 1..10 {
            if width * height == 24 && width > height {
                println!("First fit: {width} × {height}");
                break 'search;
            }
        }
    }
}
```

## Practice

:::exercise rust-status-class HTTP status classes
Every HTTP response has a three-digit status code, and the first digit says what kind of answer it is. Write `status_class(code: u16) -> &'static str` that returns:

- `"informational"` for 100 to 199
- `"success"` for 200 to 299
- `"redirect"` for 300 to 399
- `"client error"` for 400 to 499
- `"server error"` for 500 to 599
- `"invalid"` for anything else

(`&'static str` is the type of a piece of text written directly in your program, like `"success"`. [Strings and text](/learn/rust-foundations/strings) explains it.)

@@starter
fn status_class(code: u16) -> &'static str {
    todo!()
}

@@solution
fn status_class(code: u16) -> &'static str {
    if code < 100 || code > 599 {
        "invalid"
    } else if code < 200 {
        "informational"
    } else if code < 300 {
        "success"
    } else if code < 400 {
        "redirect"
    } else if code < 500 {
        "client error"
    } else {
        "server error"
    }
}

@@tests
/// 200 and 204 are successes
#[test]
fn success() {
    assert_eq!(status_class(200), "success");
    assert_eq!(status_class(204), "success");
}

/// 404 is the client's fault, 503 the server's
#[test]
fn errors() {
    assert_eq!(status_class(404), "client error");
    assert_eq!(status_class(503), "server error");
}

/// The edges of each range
#[test]
fn edges() {
    assert_eq!(status_class(100), "informational");
    assert_eq!(status_class(299), "success");
    assert_eq!(status_class(300), "redirect");
    assert_eq!(status_class(499), "client error");
    assert_eq!(status_class(599), "server error");
}

/// Codes outside 100-599 are invalid
#[test]
fn invalid() {
    assert_eq!(status_class(0), "invalid");
    assert_eq!(status_class(99), "invalid");
    assert_eq!(status_class(600), "invalid");
}

@@hint
Check the invalid codes first: `if code < 100 || code > 599 { "invalid" }`. Then an `else if` chain where each branch only needs an upper limit, because the earlier branches already handled everything below it.

@@hint
Every branch is a string literal with no semicolon, so the whole `if` is the function's value.
:::

:::exercise rust-sum-of-squares Sum of squares
Write `sum_of_squares(n: u64) -> u64` that returns 1² + 2² + ... + n², using a `for` loop over a range. `sum_of_squares(3)` is 1 + 4 + 9 = 14.

@@starter
fn sum_of_squares(n: u64) -> u64 {
    todo!()
}

@@solution
fn sum_of_squares(n: u64) -> u64 {
    let mut total = 0;
    for i in 1..=n {
        total += i * i;
    }
    total
}

@@tests
/// 1 + 4 + 9 = 14
#[test]
fn three() {
    assert_eq!(sum_of_squares(3), 14);
}

/// Zero gives zero
#[test]
fn zero() {
    assert_eq!(sum_of_squares(0), 0);
}

/// Matches the formula n(n+1)(2n+1)/6 for n = 100
#[test]
fn hundred() {
    assert_eq!(sum_of_squares(100), 338_350);
}

@@hint
`let mut total = 0;` then `for i in 1..=n { total += i * i; }`, and end the function with `total`.
:::

:::exercise rust-collatz Collatz steps
The Collatz sequence starts at a positive number `n`. If `n` is even, halve it; if it's odd, replace it with `3n + 1`. Repeat until you reach 1.

Write `collatz_steps(n: u64) -> u32` that returns how many steps it takes to reach 1. `collatz_steps(6)` is 8: 6 → 3 → 10 → 5 → 16 → 8 → 4 → 2 → 1.

@@starter
fn collatz_steps(n: u64) -> u32 {
    todo!()
}

@@solution
fn collatz_steps(n: u64) -> u32 {
    let mut n = n;
    let mut steps = 0;
    while n != 1 {
        n = if n % 2 == 0 { n / 2 } else { 3 * n + 1 };
        steps += 1;
    }
    steps
}

@@tests
/// 6 takes 8 steps
#[test]
fn six() {
    assert_eq!(collatz_steps(6), 8);
}

/// 1 takes no steps
#[test]
fn one() {
    assert_eq!(collatz_steps(1), 0);
}

/// 27 takes 111 steps
#[test]
fn twenty_seven() {
    assert_eq!(collatz_steps(27), 111);
}

@@hint
Parameters are immutable, so shadow it first: `let mut n = n;`. Then `while n != 1 { ... }`.

@@hint
`n = if n % 2 == 0 { n / 2 } else { 3 * n + 1 };` uses `if` as an expression.
:::

:::quiz rust-control-check Quick check
? What does this function return? `fn f() -> i32 { let x = 3; x + 1 }`
- [x] 4
- [ ] 3
- [ ] Nothing: it needs `return`
> The last expression without a semicolon, `x + 1`, is the return value.

? What is `()`?
- [ ] An empty list
- [x] The unit type: the value of expressions that produce nothing
- [ ] A syntax error
> Functions without `->` return `()`, and so do statements.

? Which range includes 10?
- [ ] `1..10`
- [x] `1..=10`
- [ ] `range(1, 10)`
> `..` excludes the end, like Python's `range`; `..=` includes it.

? Is `if 1 { ... }` valid Rust?
- [ ] Yes, 1 is truthy
- [x] No, the condition must be a bool
> Write `if x != 0 { ... }`. Rust has no truthiness.
:::
