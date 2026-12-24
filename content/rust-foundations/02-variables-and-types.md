---
title: Variables, mutability and types
summary: let and mut, shadowing, Rust's number types, overflow in debug and release builds, bits and hex, conversions and type inference.
minutes: 65
kind: lesson
language: rust
---

## Variables are immutable by default

In Python, any variable can be reassigned. In Rust, a variable declared with `let` can't change unless you say so with `mut`:

```rust
fn main() {
    let delivery = 24;
    let mut in_stock = 10;      // mut: this one is allowed to change
    in_stock += delivery;
    in_stock -= 7;              // an order goes out
    println!("In stock: {in_stock}");
}
```

Try to change `stake` and the compiler stops you:

```rust expect-error
fn main() {
    let delivery = 24;
    delivery = 30;
    println!("{delivery}");
}
```

The error says `cannot assign twice to immutable variable` and suggests the fix: `help: consider making this binding mutable: mut delivery`.

Why make immutability the default? Most values never change after they're computed. When a variable *is* marked `mut`, that tells every reader "watch this one, it changes". It also lets the compiler catch bugs where something is modified by accident.

## Shadowing

You can declare a new variable with the same name. The new one **shadows** the old one:

```rust
fn main() {
    let port = "8080";                       // text from a config file
    let port: u16 = port.parse().unwrap();   // now a number, same name
    let port = port + 1;                     // the admin port is the next one
    println!("{port}");
}
```

Shadowing is common when converting a value step by step: you don't need `port_text`, `port_number` and `admin_port`. Each `let` creates a brand new variable, so the type can change; `mut` can't do that.

## Every value has a type

Python checks types while the program runs. Rust checks them at compile time, and every variable has exactly one type that never changes. Usually the compiler **infers** it, so you rarely write it:

```rust
fn main() {
    let goals = 3;            // i32: a 32-bit integer (the default)
    let odds = 2.5;           // f64: a 64-bit float (the default)
    let home_win = true;      // bool
    let result = 'H';         // char: one Unicode character, in single quotes
    let team = "Arsenal";     // &str: a piece of text (see the Strings lesson)

    // You can always write the type explicitly:
    let attendance: u32 = 60_704;
    println!("{goals} {odds} {home_win} {result} {team} {attendance}");
}
```

Mixing types is a compile error, not a run-time surprise. Python happily computes `3 + 2.5`; Rust refuses until you convert one side:

```rust expect-error
fn main() {
    let goals = 3;
    let xg = 2.4;
    println!("{}", goals + xg);
}
```

## Integer types

Python has one `int` that grows as large as needed. Rust makes you choose a size, because a size is what the hardware actually works with:

| Type | Range | Typical use |
| --- | --- | --- |
| `u8` | 0 to 255 | bytes, pixel values, sensor registers |
| `i8` | -128 to 127 | small signed offsets, audio samples on tiny devices |
| `i16` | -32,768 to 32,767 | raw accelerometer readings |
| `u16` | 0 to 65,535 | ADC readings on a microcontroller |
| `i32` | about ±2.1 billion | the default integer |
| `u32` | 0 to about 4.3 billion | counts, IDs, hardware registers |
| `i64` / `u64` | about ±9.2 × 10¹⁸ / 0 to 1.8 × 10¹⁹ | timestamps, money in pence, big totals |
| `i128` / `u128` | about ±1.7 × 10³⁸ | very large intermediate products, IDs such as UUIDs |
| `usize` / `isize` | depends on the machine (64-bit on your laptop, 32-bit on a Pico) | indexes and lengths / differences between them |

`i` means signed (can be negative), `u` means unsigned. The number is the size in bits. In embedded systems (Phase 13) these choices really matter: a microcontroller has kilobytes of memory, and registers are exactly 8, 16 or 32 bits wide.

```rust
fn main() {
    println!("u8:  {} to {}", u8::MIN, u8::MAX);
    println!("i16: {} to {}", i16::MIN, i16::MAX);
    println!("u32 max: {}", u32::MAX);
    let big = 1_000_000_000_000_u64;      // a suffix sets the type; _ separates digits
    println!("{big}");
}
```

## Overflow

What happens if a `u8` goes past 255? In a debug build, Rust **panics** (crashes with a message) instead of silently giving a wrong answer:

```rust expect-error
fn main() {
    let readings: Vec<u8> = vec![200, 100];
    let total: u8 = readings[0] + readings[1];
    println!("{total}");
}
```

When you *want* specific overflow behaviour, say so with a method:

```rust
fn main() {
    let a: u8 = 200;
    let b: u8 = 100;
    println!("checked:    {:?}", a.checked_add(b));     // None: it would overflow
    println!("saturating: {}", a.saturating_add(b));    // 255: stops at the maximum
    println!("wrapping:   {}", a.wrapping_add(b));      // 44: wraps around like a car odometer
    println!("widened:    {}", a as u16 + b as u16);    // 300: use a bigger type
}
```

Saturating arithmetic is handy for sensor values and audio; wrapping arithmetic is how hardware counters and checksums behave.

### Debug and release builds behave differently

The panic above only happens in a **debug** build, the kind `cargo run` and this site make. A **release** build (`cargo build --release`), the kind you ship to servers and microcontrollers, leaves out the overflow check for speed, and `+` silently **wraps**: 200 + 100 becomes 44, exactly like `wrapping_add`. So the same bug crashes on your laptop and quietly produces wrong numbers in production.

The compiler does catch overflow it can see at compile time. `let x: u8 = 255 + 1;` doesn't compile at all (`this arithmetic operation will overflow`). It's values that only appear at run time, like `readings[0] + readings[1]`, that need care.

Three habits keep you safe:

- Use `checked_*`, `saturating_*` or `wrapping_*` whenever a value could genuinely go out of range, so the behaviour is the same in every build.
- Choose a type with room to spare: a total of many `u8` readings belongs in a `u32`.
- If you want overflow to panic in release builds too, turn the check back on in `Cargo.toml`. Many teams do this for services and firmware, where a crash with a clear message beats a wrong answer:

```toml
[profile.release]
overflow-checks = true
```

## Hex, binary and bits

Hardware registers, network packets and file formats are described in bits, so Rust has literals for them: `0x` for hexadecimal, `0b` for binary and `0o` for octal. Underscores can group digits however you like:

```rust
fn main() {
    let status: u8 = 0b1010_0001;        // bit 7, bit 5 and bit 0 are set
    let address: u32 = 0x4001_4000;      // a peripheral address, written as in a datasheet
    println!("{status} {status:#010b} {status:#04x}");   // decimal, binary, hex
    println!("{address:#x}");

    let ready = status & 0b0000_0001 != 0;   // AND: test bit 0
    let with_bit_3 = status | (1 << 3);      // OR: set bit 3
    let without_bit_7 = status & !(1 << 7);  // AND NOT: clear bit 7 (! flips every bit)
    let toggled = status ^ 0b1;              // XOR: flip bit 0
    println!("{ready} {with_bit_3:#010b} {without_bit_7:#010b} {toggled:#010b}");
    println!("{}", status.count_ones());     // how many bits are set
}
```

`<<` shifts bits left (each step doubles), `>>` shifts them right. Python has the same operators, except that Python writes NOT as `~` and Rust writes it as `!`. You'll use all of these to control hardware in Phase 13.

## Floats and integer division

`f64` is the same 64-bit float as Python's `float`. `f32` uses half the memory and is what most microcontrollers and GPUs prefer.

Dividing two integers gives an integer, rounded toward zero, like Python's `//` (for positive numbers):

```rust
fn main() {
    println!("{}", 7 / 2);          // 3
    println!("{}", 7 % 2);          // 1, the remainder
    println!("{}", 7.0 / 2.0);      // 3.5
    println!("{}", -7 / 2);         // -3 (Python's -7 // 2 is -4!)
    println!("{}", 2_f64.powi(10)); // 1024: powers are methods
    println!("{:.4}", 2_f64.sqrt());
    println!("{}", (2.567_f64 * 100.0).round() / 100.0);
}
```

## Converting between types with `as`

`as` converts between number types. It's explicit, so you always see where a conversion happens:

```rust
fn main() {
    let goals: i32 = 7;
    let matches: i32 = 3;
    let average = goals as f64 / matches as f64;
    println!("{average:.2} goals per match");

    let raw: u16 = 40_000;
    let volts = raw as f32 / 65_535.0 * 3.3;     // an ADC reading to volts
    println!("{volts:.3} V");

    println!("{}", 3.99_f64 as i32);   // 3: float to int drops the fraction
    println!("{}", 300_i32 as u8);     // 44: int to smaller int keeps the low bits
}
```

`as` never fails, so when the value doesn't fit it has to give *some* answer, and the rule depends on the kind of conversion:

```rust
fn main() {
    // Float to integer: drop the fraction, then SATURATE at the type's limits.
    println!("{}", 300.0_f64 as u8);       // 255
    println!("{}", -5.0_f64 as u8);        // 0
    println!("{}", f64::NAN as u8);        // 0
    // Integer to smaller integer: keep the low bits (300 - 256 = 44).
    println!("{}", 300_i32 as u8);         // 44
    println!("{}", -1_i32 as u8);          // 255: the same bits, read as unsigned
}
```

Both are silent. A sensor glitch that produces `NaN` becomes a perfectly ordinary-looking 0.

:::warning Prefer conversions that can't lose information
- When the conversion is always safe (a `u8` always fits in a `u16`, an `i32` in an `i64`), use `From`: `u16::from(byte)` or `i64::from(count)`. It only compiles for conversions that can never lose information, so a later change of type can't silently introduce a bug.
- When it might not fit, use `u8::try_from(x)`, which returns an error instead of a wrong number ([Error handling with Result](/learn/rust-foundations/error-handling)).
- Keep `as` for float conversions and for the cases where you *want* the low bits.
:::

```rust
fn main() {
    let byte: u8 = 200;
    let wide = u16::from(byte);                 // always fits
    println!("{wide}");
    println!("{:?}", u8::try_from(300_i32));    // Err(...): doesn't fit
    println!("{:?}", u8::try_from(120_i32));    // Ok(120)
}
```

## Constants

Values that never change and are known before the program runs are `const`. They need a type and are written in `SCREAMING_SNAKE_CASE`:

```rust
const MAX_STAKE: f64 = 50.0;
const LED_PIN: u8 = 25;

fn main() {
    println!("Max stake {MAX_STAKE}, LED on GP{LED_PIN}");
}
```

## Tuples

A tuple groups a fixed number of values, possibly of different types, like a Python tuple:

```rust
fn main() {
    let score: (u8, u8) = (2, 1);
    let (home, away) = score;          // unpacking, like home, away = score
    println!("{home}-{away}, total {}", score.0 + score.1);
}
```

## Practice

:::exercise rust-adc-to-volts ADC to volts
A microcontroller's analog-to-digital converter turns a voltage between 0 and 3.3 V into a `u16` from 0 to 65535.

Write `adc_to_volts(raw: u16) -> f32` that converts a reading back to volts: `raw / 65535 * 3.3`.

@@starter
fn adc_to_volts(raw: u16) -> f32 {
    todo!()
}

@@solution
fn adc_to_volts(raw: u16) -> f32 {
    raw as f32 / 65_535.0 * 3.3
}

@@tests
fn close(a: f32, b: f32) -> bool {
    (a - b).abs() < 1e-4
}

/// 0 is 0 V
#[test]
fn zero() {
    assert!(close(adc_to_volts(0), 0.0));
}

/// 65535 is 3.3 V
#[test]
fn full_scale() {
    assert!(close(adc_to_volts(65_535), 3.3), "got {}", adc_to_volts(65_535));
}

/// Half scale is about 1.65 V
#[test]
fn half() {
    assert!(close(adc_to_volts(32_768), 1.650025), "got {}", adc_to_volts(32_768));
}

@@hint
Convert first: `raw as f32`. A `u16` can't be divided by a float.
:::

:::exercise rust-units-per-hour Units per hour
A packing line reports how many units it packed and how many minutes it ran. Write `units_per_hour(units: u32, minutes: u32) -> f64` that returns the throughput in units per hour, rounded to 2 decimal places. If `minutes` is 0 (the line never started), return `0.0` instead of dividing by zero.

@@starter
fn units_per_hour(units: u32, minutes: u32) -> f64 {
    todo!()
}

@@solution
fn units_per_hour(units: u32, minutes: u32) -> f64 {
    if minutes == 0 {
        return 0.0;
    }
    let rate = units as f64 / minutes as f64 * 60.0;
    (rate * 100.0).round() / 100.0
}

@@tests
/// 500 units in 45 minutes is 666.67 an hour
#[test]
fn rounds() {
    assert_eq!(units_per_hour(500, 45), 666.67);
}

/// 120 units in 60 minutes is 120 an hour
#[test]
fn exact() {
    assert_eq!(units_per_hour(120, 60), 120.0);
}

/// 7 units in 3 minutes is 140 an hour (integer division would give 120)
#[test]
fn not_integer_division() {
    assert_eq!(units_per_hour(7, 3), 140.0);
}

/// A line that never ran gives 0.0
#[test]
fn never_ran() {
    assert_eq!(units_per_hour(5, 0), 0.0);
}

@@hint
Convert both numbers with `as f64` before dividing, otherwise `7 / 3` is `2`. Then multiply by 60 to turn minutes into hours.

@@hint
To round to 2 places: multiply by 100, `.round()`, divide by 100. `if minutes == 0 { return 0.0; }` handles the special case.
:::

:::exercise rust-saturating-volume A volume knob
A volume setting is a `u8` from 0 to 255. Write `turn_up(volume: u8, steps: u8) -> u8` that adds `steps`, but stops at 255 instead of overflowing, and `turn_down(volume: u8, steps: u8) -> u8` that stops at 0.

@@starter
fn turn_up(volume: u8, steps: u8) -> u8 {
    volume + steps
}

fn turn_down(volume: u8, steps: u8) -> u8 {
    volume - steps
}

@@solution
fn turn_up(volume: u8, steps: u8) -> u8 {
    volume.saturating_add(steps)
}

fn turn_down(volume: u8, steps: u8) -> u8 {
    volume.saturating_sub(steps)
}

@@tests
/// Normal steps up and down
#[test]
fn normal() {
    assert_eq!(turn_up(100, 20), 120);
    assert_eq!(turn_down(100, 20), 80);
}

/// Stops at 255
#[test]
fn max() {
    assert_eq!(turn_up(250, 10), 255);
}

/// Stops at 0
#[test]
fn min() {
    assert_eq!(turn_down(5, 10), 0);
}

@@hint
The starter overflows and panics. Integer types have `saturating_add` and `saturating_sub` methods.
:::

:::quiz rust-types-check Quick check
? What happens when you compile `let x = 5; x = 6;`?
- [ ] x becomes 6
- [x] A compile error: x isn't mutable
- [ ] A new variable is created
> Use `let mut x = 5;` to allow reassignment, or `let x = 6;` to shadow it with a new variable.

? Which type would you choose for a value from 0 to 1023 read from a 10-bit sensor, to use as little memory as possible?
- [ ] u8
- [x] u16
- [ ] i64
> A `u8` only goes to 255. A `u16` holds up to 65,535 in 2 bytes.

? What is `7 / 2` in Rust?
- [ ] 3.5
- [x] 3
- [ ] 4
> Both operands are integers, so the result is an integer, rounded toward zero.

? What does `300_i32 as u8` give?
- [ ] 255
- [ ] A compile error
- [x] 44
> Integer to integer, `as` keeps the low 8 bits (300 − 256 = 44). Use `u8::try_from` if you want an error instead.

? A temperature arrives as `f64::NAN` after a sensor glitch, and the code does `reading as u8`. What happens?
- [ ] The program panics
- [x] It silently becomes 0
- [ ] It becomes 255
> Float to integer `as` saturates and turns NaN into 0, with no error. Check `reading.is_finite()` before converting.

? `fn add(a: u8, b: u8) -> u8 { a + b }` is called with 200 and 100 in a release build with the default settings. What happens?
- [ ] It panics with an overflow error
- [x] It returns 44
- [ ] It returns 255
> Release builds leave out the overflow check, so `+` wraps. Debug builds panic. Use `checked_add` or `saturating_add` when the behaviour matters, or set `overflow-checks = true` in the release profile.
:::
