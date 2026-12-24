---
title: Structs and methods
summary: Group data into your own types, add methods with impl, and derive Debug, Clone and PartialEq.
minutes: 50
kind: lesson
language: rust
---

A **struct** groups related values into one named type. It's Rust's equivalent of a Python dataclass:

```python static
from dataclasses import dataclass

@dataclass
class LineItem:
    product: str
    unit_price_pence: int
    quantity: int
```

```rust
struct LineItem {
    product: String,
    unit_price_pence: u64,
    quantity: u32,
}

fn main() {
    let item = LineItem {
        product: String::from("USB-C cable"),
        unit_price_pence: 899,
        quantity: 3,
    };
    println!("{} × {} at {}p", item.quantity, item.product, item.unit_price_pence);
}
```

:::tip Money is a whole number of pence
Notice `unit_price_pence: u64`, not `price: f64`. Floats can't represent most decimal amounts exactly (`0.1 + 0.2` is `0.30000000000000004`), and those tiny errors add up across millions of transactions. Payment systems store money as an integer count of the smallest unit (pence, cents) and only format it as pounds for display. You did the same in Phase 2.
:::

Fields are accessed with a dot, like Python. Every field must be given a value: there are no defaults unless you write them.

If a local variable has the same name as a field, you can write it once (the **field init shorthand**):

```rust
struct Match {
    home: String,
    away: String,
    home_goals: u8,
    away_goals: u8,
}

fn main() {
    let home = String::from("Arsenal");
    let away = String::from("Chelsea");
    let m = Match { home, away, home_goals: 2, away_goals: 1 };
    println!("{} {}-{} {}", m.home, m.home_goals, m.away_goals, m.away);
}
```

## Mutability is all or nothing

To change a field, the whole variable must be `mut`:

```rust
struct Account {
    balance_pence: i64,
}

fn main() {
    let mut account = Account { balance_pence: 10_000 };
    account.balance_pence -= 2_499;
    println!("{}", account.balance_pence);
}
```

## Methods with impl

Methods go in a separate `impl` block. The first parameter says how the method uses the value:

| First parameter | Meaning | Python equivalent |
| --- | --- | --- |
| `&self` | Read the value (borrow) | a normal method that doesn't change `self` |
| `&mut self` | Change the value (mutable borrow) | a method that changes `self.x` |
| `self` | Take ownership (the value is consumed) | no real equivalent |
| none | An **associated function**, called on the type | `@staticmethod` / `@classmethod` |

```rust
struct LineItem {
    product: String,
    unit_price_pence: u64,
    quantity: u32,
}

impl LineItem {
    // An associated function: called as LineItem::new(...). Like a constructor.
    fn new(product: &str, unit_price_pence: u64, quantity: u32) -> LineItem {
        LineItem { product: product.to_string(), unit_price_pence, quantity }
    }

    fn total_pence(&self) -> u64 {
        self.unit_price_pence * self.quantity as u64
    }

    fn describe(&self) -> String {
        let total = self.total_pence();
        format!("{} × {}: £{}.{:02}", self.quantity, self.product, total / 100, total % 100)
    }

    fn add_one(&mut self) {
        self.quantity += 1;
    }
}

fn main() {
    let mut item = LineItem::new("USB-C cable", 899, 3);
    println!("{}", item.describe());
    item.add_one();
    println!("after adding one: {}", item.describe());
}
```

`new` isn't special in Rust: it's just the conventional name for a constructor. `Self` (capital S) is shorthand for the type being implemented, so `fn new(...) -> Self` is common too.

## Printing structs: derive

Try printing a struct with `{:?}`. It fails, because Rust doesn't assume every type should be printable:

```rust expect-error
struct Point {
    x: f64,
    y: f64,
}

fn main() {
    println!("{:?}", Point { x: 1.0, y: 2.0 });
}
```

The fix is one line. `#[derive(...)]` asks the compiler to write standard behaviour for you, the way `@dataclass` writes `__repr__` and `__eq__`:

```rust
#[derive(Debug, Clone, PartialEq)]
struct Point {
    x: f64,
    y: f64,
}

fn main() {
    let a = Point { x: 1.0, y: 2.0 };
    let b = a.clone();
    println!("{a:?}");
    println!("{b:#?}");
    println!("equal? {}", a == b);
}
```

| Derive | Gives you | Python equivalent |
| --- | --- | --- |
| `Debug` | `{:?}` printing | `__repr__` |
| `Clone` | `.clone()` | `copy.deepcopy` |
| `Copy` | Implicit copies instead of moves (only if all fields are `Copy`) | n/a |
| `PartialEq` | `==` and `!=` | `__eq__` |
| `Default` | `Type::default()` with zeros and empty strings | default field values |

These names (`Debug`, `Clone`, ...) are **traits**: shared behaviour that types can implement. Phase 11 covers traits properly.

## Tuple structs and unit-like structs

A **tuple struct** has fields without names. It's great for giving a distinct type to a plain number, so you can't mix them up:

```rust
#[derive(Debug, Clone, Copy, PartialEq)]
struct Celsius(f64);

#[derive(Debug, Clone, Copy, PartialEq)]
struct Fahrenheit(f64);

fn to_fahrenheit(c: Celsius) -> Fahrenheit {
    Fahrenheit(c.0 * 9.0 / 5.0 + 32.0)
}

fn main() {
    let room = Celsius(21.0);
    println!("{:?}", to_fahrenheit(room));
    // to_fahrenheit(Fahrenheit(70.0)) would not compile: wrong type!
}
```

This "newtype" pattern costs nothing at run time and prevents real bugs. NASA lost the Mars Climate Orbiter in 1999 because one team used pound-force seconds and another used newton-seconds.

## Practice

:::exercise rust-struct-line-item An invoice line with VAT
Complete the `LineItem` methods. Money is in whole pence.

- `LineItem::new(unit_pence: u64, quantity: u32) -> LineItem`
- `net(&self) -> u64`: unit price × quantity
- `with_vat(&self, vat_percent: u64) -> u64`: the net amount plus VAT, rounded to the **nearest** penny (half a penny rounds up). For example, 20% VAT on 1,299p is 259.8p, so the total is 1,559p.

To round to the nearest penny using only whole numbers, add half the divisor before dividing: `(net * (100 + vat_percent) + 50) / 100`.

@@starter
#[derive(Debug, Clone, PartialEq)]
struct LineItem {
    unit_pence: u64,
    quantity: u32,
}

impl LineItem {
    fn new(unit_pence: u64, quantity: u32) -> LineItem {
        todo!()
    }

    fn net(&self) -> u64 {
        todo!()
    }

    fn with_vat(&self, vat_percent: u64) -> u64 {
        todo!()
    }
}

@@solution
#[derive(Debug, Clone, PartialEq)]
struct LineItem {
    unit_pence: u64,
    quantity: u32,
}

impl LineItem {
    fn new(unit_pence: u64, quantity: u32) -> LineItem {
        LineItem { unit_pence, quantity }
    }

    fn net(&self) -> u64 {
        self.unit_pence * self.quantity as u64
    }

    fn with_vat(&self, vat_percent: u64) -> u64 {
        (self.net() * (100 + vat_percent) + 50) / 100
    }
}

@@tests
/// new stores the price and quantity
#[test]
fn constructs() {
    assert_eq!(LineItem::new(899, 3), LineItem { unit_pence: 899, quantity: 3 });
}

/// net is price × quantity
#[test]
fn net() {
    assert_eq!(LineItem::new(899, 3).net(), 2697);
    assert_eq!(LineItem::new(899, 0).net(), 0);
}

/// 20% VAT on 1,299p rounds 1,558.8 up to 1,559
#[test]
fn vat_rounds_up() {
    assert_eq!(LineItem::new(1299, 1).with_vat(20), 1559);
}

/// 20% VAT on 101p rounds 121.2 down to 121
#[test]
fn vat_rounds_down() {
    assert_eq!(LineItem::new(101, 1).with_vat(20), 121);
}

/// Exactly half a penny rounds up: 5% of 10p is 0.5p
#[test]
fn half_penny() {
    assert_eq!(LineItem::new(10, 1).with_vat(5), 11);
}

/// Zero-rated goods have no VAT
#[test]
fn zero_rated() {
    assert_eq!(LineItem::new(250, 4).with_vat(0), 1000);
}

@@hint
`LineItem { unit_pence, quantity }` uses the field init shorthand. In `net`, convert the quantity: `self.quantity as u64`.

@@hint
`with_vat` can call `self.net()`. Then `(net * (100 + vat_percent) + 50) / 100`: integer division throws away the remainder, so adding 50 first turns "round down" into "round to nearest".
:::

:::exercise rust-struct-account A bank account with history
Implement an `Account` that records every balance it has had. Amounts are in pence and can be negative (an overdraft).

- `Account::new(opening: i64)`: balance `opening`, empty history
- `post(&mut self, amount: i64)`: adds `amount` (negative for a payment out) to the balance, and pushes the new balance onto `history`
- `lowest(&self) -> i64`: the lowest balance ever seen, including the opening balance
- `days_overdrawn(&self) -> usize`: how many entries in `history` are below zero

@@starter
struct Account {
    opening: i64,
    balance: i64,
    history: Vec<i64>,
}

impl Account {
    fn new(opening: i64) -> Account {
        todo!()
    }

    fn post(&mut self, amount: i64) {
        todo!()
    }

    fn lowest(&self) -> i64 {
        todo!()
    }

    fn days_overdrawn(&self) -> usize {
        todo!()
    }
}

@@solution
struct Account {
    opening: i64,
    balance: i64,
    history: Vec<i64>,
}

impl Account {
    fn new(opening: i64) -> Account {
        Account { opening, balance: opening, history: Vec::new() }
    }

    fn post(&mut self, amount: i64) {
        self.balance += amount;
        self.history.push(self.balance);
    }

    fn lowest(&self) -> i64 {
        let mut low = self.opening;
        for &b in &self.history {
            if b < low {
                low = b;
            }
        }
        low
    }

    fn days_overdrawn(&self) -> usize {
        let mut days = 0;
        for &b in &self.history {
            if b < 0 {
                days += 1;
            }
        }
        days
    }
}

@@tests
/// Starts with the opening balance and empty history
#[test]
fn starts() {
    let a = Account::new(5_000);
    assert_eq!(a.balance, 5_000);
    assert!(a.history.is_empty());
}

/// post updates the balance and history
#[test]
fn posts() {
    let mut a = Account::new(5_000);
    a.post(1_500);
    a.post(-2_000);
    assert_eq!(a.balance, 4_500);
    assert_eq!(a.history, vec![6_500, 4_500]);
}

/// The lowest balance and overdrawn days
#[test]
fn overdraft() {
    let mut a = Account::new(1_000);
    for amount in [-1_500, -200, 3_000, -4_000] {
        a.post(amount);
    }
    assert_eq!(a.history, vec![-500, -700, 2_300, -1_700]);
    assert_eq!(a.lowest(), -1_700);
    assert_eq!(a.days_overdrawn(), 3);
}

/// The opening balance counts as a low point
#[test]
fn opening_is_lowest() {
    let mut a = Account::new(-300);
    a.post(500);
    assert_eq!(a.lowest(), -300);
    assert_eq!(a.days_overdrawn(), 0);
}

@@hint
`post` needs `&mut self` because it changes the struct: `self.balance += amount; self.history.push(self.balance);`.

@@hint
For `lowest`, start with `self.opening` and loop over `&self.history` keeping the minimum. `days_overdrawn` is the same kind of loop with a counter.
:::

:::quiz rust-structs-check Quick check
? Which first parameter should a method have if it only reads the struct?
- [x] `&self`
- [ ] `&mut self`
- [ ] `self`
> `&self` borrows the value; the caller keeps it.

? How do you call an associated function like `new`?
- [ ] `item.new()`
- [x] `LineItem::new()`
- [ ] `new LineItem()`
> Associated functions don't take `self`, so they're called on the type with `::`.

? What does `#[derive(Debug)]` do?
- [x] Generates the code needed to print the type with `{:?}`
- [ ] Turns on the debugger
- [ ] Makes the type copyable
> Derives write standard implementations of traits for you.

? Why wrap a plain f64 in `struct Celsius(f64)`?
- [ ] It's faster
- [x] The compiler stops you mixing it up with other f64 values, like Fahrenheit
- [ ] Floats can't be stored in structs otherwise
> The newtype pattern adds type safety for free.
:::
