---
title: Generics
summary: Write one function or type that works for many types, constrain it with trait bounds, choose between associated types and generic parameters, return impl Trait, and use const generics and PhantomData.
minutes: 70
kind: lesson
language: rust
---

Python functions work on any type that happens to support the operations you use ("duck typing"), and you find out at run time if it doesn't. Rust gets the same flexibility with **generics**, checked at compile time.

## Generic functions

`T` is a **type parameter**: a placeholder for "some type". The `<T: PartialOrd + Copy>` part is a **trait bound**: it says which abilities `T` must have.

```rust
fn largest<T: PartialOrd + Copy>(items: &[T]) -> T {
    let mut best = items[0];
    for &item in items {
        if item > best {
            best = item;
        }
    }
    best
}

fn main() {
    println!("{}", largest(&[3, 9, 2]));            // T = i32
    println!("{}", largest(&[2.1, 3.4, 1.9]));      // T = f64
    println!("{}", largest(&['a', 'z', 'm']));      // T = char
}
```

Without the bound, the compiler refuses: it can't know that every possible `T` supports `>`. Bounds turn "hopefully it works" into a checked contract.

When bounds get long, move them into a `where` clause:

```rust
use std::fmt::Display;

fn report<T, U>(label: T, values: &[U]) -> String
where
    T: Display,
    U: Display + PartialOrd,
{
    let mut parts = Vec::new();
    for v in values {
        parts.push(v.to_string());
    }
    format!("{label}: {}", parts.join(", "))
}

fn main() {
    println!("{}", report("goals", &[2, 0, 3]));
    println!("{}", report(2024, &[1.5, 2.25]));
}
```

## Generic structs and enums

You already use generic types every day: `Vec<T>`, `Option<T>`, `Result<T, E>` and `HashMap<K, V>`. You can write your own:

```rust
#[derive(Debug)]
struct Labelled<T> {
    label: String,
    value: T,
}

impl<T: std::fmt::Debug> Labelled<T> {
    fn describe(&self) -> String {
        format!("{} = {:?}", self.label, self.value)
    }
}

fn main() {
    let a = Labelled { label: "odds".to_string(), value: 2.5 };
    let b = Labelled { label: "teams".to_string(), value: vec!["Arsenal", "Chelsea"] };
    println!("{}", a.describe());
    println!("{}", b.describe());
}
```

## Zero-cost: monomorphization

How can generic code be as fast as hand-written code? When you call `largest` with `i32` and with `f64`, the compiler generates two separate functions, `largest_i32` and `largest_f64`, each optimised for its type. This is called **monomorphization**. There's no type checking at run time, unlike Python, where every `>` asks "what type is this?".

The trade-off: more generated code means slightly longer compile times and bigger binaries. On a microcontroller with 2 MB of flash, that occasionally matters; [Smart pointers and trait objects](/learn/professional-rust/smart-pointers-and-trait-objects) shows the alternative.

## Generic over traits you define

Generics and traits combine into very flexible designs. Here's a moving-average filter that works on any numeric type that can be converted to `f64`:

```rust
fn mean<T>(values: &[T]) -> Option<f64>
where
    T: Copy + Into<f64>,
{
    if values.is_empty() {
        return None;
    }
    let mut total = 0.0;
    for &v in values {
        total += v.into();
    }
    Some(total / values.len() as f64)
}

fn main() {
    let adc: [u16; 4] = [1000, 1010, 990, 1004];   // raw sensor counts
    let temps: [f32; 3] = [21.5, 21.7, 21.6];
    println!("{:?}", mean(&adc));
    println!("{:?}", mean(&temps));
}
```

## Const generics: sizes as parameters

Generics can also be parameterised by **values**, usually sizes. `[T; N]` is an array of exactly `N` elements, and `N` can be a generic parameter. This is how embedded Rust builds fixed-size buffers that live on the stack, with no heap allocation:

```rust
struct RingBuffer<const N: usize> {
    data: [f32; N],
    next: usize,
    len: usize,
}

impl<const N: usize> RingBuffer<N> {
    fn new() -> Self {
        RingBuffer { data: [0.0; N], next: 0, len: 0 }
    }

    fn push(&mut self, value: f32) {
        self.data[self.next] = value;
        self.next = (self.next + 1) % N;
        if self.len < N {
            self.len += 1;
        }
    }

    fn average(&self) -> Option<f32> {
        if self.len == 0 {
            return None;
        }
        let total: f32 = self.data[..self.len].iter().sum();
        Some(total / self.len as f32)
    }
}

fn main() {
    let mut last_four: RingBuffer<4> = RingBuffer::new();
    for reading in [20.0, 21.0, 22.0, 23.0, 30.0] {
        last_four.push(reading);
        println!("after {reading}: average {:?}", last_four.average());
    }
    println!("uses {} bytes, fixed at compile time", std::mem::size_of::<RingBuffer<4>>());
}
```

The size is part of the type, so `RingBuffer<4>` and `RingBuffer<64>` are different types, and the memory needed is known before the program runs. That's exactly what firmware needs.

## Associated types or generic parameters?

Traits can be generic too, and there are two ways to say "this trait involves another type". Compare `Iterator` with `From`:

```rust static
trait Iterator {
    type Item;                       // an ASSOCIATED type: one per implementing type
    fn next(&mut self) -> Option<Self::Item>;
}

trait From<T> {                      // a GENERIC parameter: many impls per type
    fn from(value: T) -> Self;
}
```

A `Vec<u8>` iterator yields exactly one kind of item, so `Item` is an associated type: the implementing type decides it, and users never have to spell it out. But `String` implements `From<&str>`, `From<char>`, `From<Box<str>>` and more, so `T` must be a parameter.

The rule: if each type implements the trait **once**, with the other type fixed by the implementation, use an associated type. If a type could sensibly implement it **several times** for different types, use a generic parameter.

```rust
trait Decoder {
    type Output;                                   // each decoder produces one type
    fn decode(&self, raw: &[u8]) -> Option<Self::Output>;
}

struct TemperatureDecoder;                        // two bytes, big-endian, in 0.01 °C
struct DoorDecoder;                               // one byte: 0 closed, 1 open

impl Decoder for TemperatureDecoder {
    type Output = f64;
    fn decode(&self, raw: &[u8]) -> Option<f64> {
        let [hi, lo] = raw else { return None };
        Some(i16::from_be_bytes([*hi, *lo]) as f64 / 100.0)
    }
}

impl Decoder for DoorDecoder {
    type Output = bool;
    fn decode(&self, raw: &[u8]) -> Option<bool> {
        match raw {
            [0] => Some(false),
            [1] => Some(true),
            _ => None,
        }
    }
}

// Generic code can name the output as D::Output.
fn decode_all<D: Decoder>(decoder: &D, packets: &[&[u8]]) -> Vec<Option<D::Output>> {
    packets.iter().map(|p| decoder.decode(p)).collect()
}

fn main() {
    println!("{:?}", decode_all(&TemperatureDecoder, &[&[0x08, 0x66], &[0xFF, 0x38], &[1]]));
    println!("{:?}", decode_all(&DoorDecoder, &[&[0], &[1], &[7]]));
}
```

## Returning impl Trait

`impl Trait` also works in **return** position. It means "this function returns some type that implements the trait; I'm not saying which":

```rust
fn above(readings: &[f64], limit: f64) -> impl Iterator<Item = f64> {
    readings.iter().copied().filter(move |&r| r > limit)
}

fn sensor_ids(prefix: &str) -> impl Iterator<Item = String> {
    (1..=3).map(move |n| format!("{prefix}-{n:02}"))
}

fn main() {
    let temps = [3.9, 4.6, 5.2, 4.1, 8.0];
    let alarms: Vec<f64> = above(&temps, 5.0).collect();
    println!("{alarms:?}");
    for id in sensor_ids("fridge") {
        print!("{id} ");
    }
    println!();
}
```

This matters for iterators and closures, whose real types are long or can't be written at all. The caller can use every `Iterator` method, but can't depend on the concrete type, so you're free to change the implementation later. The function still returns one concrete type: two branches returning different iterator types won't compile (that's what `Box<dyn Iterator>` from [Smart pointers and trait objects](/learn/professional-rust/smart-pointers-and-trait-objects) is for). In edition 2024, the returned type may borrow from any of the arguments, as `above` borrows `readings`; older editions needed `+ '_` to allow that.

## PhantomData: type parameters you don't store

Sometimes a type parameter exists only to make the compiler keep two things apart. A length in metres and a length in feet are both an `f64` at run time, but adding one to the other is a bug: the one that destroyed NASA's Mars Climate Orbiter in 1999 was of exactly this kind. A struct can carry a **marker type** that it never stores, using `std::marker::PhantomData`:

```rust
use std::marker::PhantomData;

struct Metres;
struct Feet;

struct Length<Unit> {
    value: f64,
    unit: PhantomData<Unit>,      // takes no space; records the unit in the type
}

impl<Unit> Length<Unit> {
    fn new(value: f64) -> Self {
        Length { value, unit: PhantomData }
    }
}

fn add<U>(a: &Length<U>, b: &Length<U>) -> Length<U> {
    Length::new(a.value + b.value)
}

fn main() {
    let runway = Length::<Metres>::new(2_500.0);
    let extension = Length::<Metres>::new(300.0);
    println!("{} m", add(&runway, &extension).value);
    let altitude = Length::<Feet>::new(1_000.0);
    // add(&runway, &altitude);   // doesn't compile: Length<Metres> vs Length<Feet>
    println!("{} ft, {} bytes", altitude.value, std::mem::size_of::<Length<Feet>>());
}
```

`Length<Feet>` is 8 bytes, the size of its `f64`: the unit costs nothing at run time. The same trick underlies the typestate pattern in [Resources and API patterns](/learn/professional-rust/resources-and-api-patterns) and in embedded HALs. You'll finish the unit type in the last exercise.

## Practice

:::exercise prust-generic-pair A generic min-max
Write `min_max<T: PartialOrd + Copy>(items: &[T]) -> Option<(T, T)>` returning the smallest and largest items, or `None` for an empty slice.

@@starter
fn min_max<T: PartialOrd + Copy>(items: &[T]) -> Option<(T, T)> {
    todo!()
}

@@solution
fn min_max<T: PartialOrd + Copy>(items: &[T]) -> Option<(T, T)> {
    let first = *items.first()?;
    let mut lo = first;
    let mut hi = first;
    for &item in items {
        if item < lo {
            lo = item;
        }
        if item > hi {
            hi = item;
        }
    }
    Some((lo, hi))
}

@@tests
/// Works for integers
#[test]
fn ints() {
    assert_eq!(min_max(&[3, -1, 9, 4]), Some((-1, 9)));
}

/// Works for floats
#[test]
fn floats() {
    assert_eq!(min_max(&[2.5, 1.5]), Some((1.5, 2.5)));
}

/// Works for chars
#[test]
fn chars() {
    assert_eq!(min_max(&['m', 'a', 'z']), Some(('a', 'z')));
}

/// Empty gives None
#[test]
fn empty() {
    let empty: [u8; 0] = [];
    assert_eq!(min_max(&empty), None);
}

@@hint
`let first = *items.first()?;` returns `None` early for an empty slice (`?` works on `Option` too).
:::

:::exercise prust-generic-stack A generic bounded stack
Implement `Stack<T, const N: usize>`, a stack that holds at most `N` items in a `Vec<T>`:

- `new() -> Self`
- `push(&mut self, item: T) -> Result<(), T>`: if the stack is full, give the item back in an `Err`
- `pop(&mut self) -> Option<T>`
- `len(&self) -> usize` and `is_full(&self) -> bool`

@@starter
struct Stack<T, const N: usize> {
    items: Vec<T>,
}

impl<T, const N: usize> Stack<T, N> {
    fn new() -> Self {
        todo!()
    }

    fn push(&mut self, item: T) -> Result<(), T> {
        todo!()
    }

    fn pop(&mut self) -> Option<T> {
        todo!()
    }

    fn len(&self) -> usize {
        todo!()
    }

    fn is_full(&self) -> bool {
        todo!()
    }
}

@@solution
struct Stack<T, const N: usize> {
    items: Vec<T>,
}

impl<T, const N: usize> Stack<T, N> {
    fn new() -> Self {
        Stack { items: Vec::with_capacity(N) }
    }

    fn push(&mut self, item: T) -> Result<(), T> {
        if self.is_full() {
            return Err(item);
        }
        self.items.push(item);
        Ok(())
    }

    fn pop(&mut self) -> Option<T> {
        self.items.pop()
    }

    fn len(&self) -> usize {
        self.items.len()
    }

    fn is_full(&self) -> bool {
        self.items.len() >= N
    }
}

@@tests
/// Push and pop in LIFO order
#[test]
fn lifo() {
    let mut s: Stack<&str, 3> = Stack::new();
    s.push("a").unwrap();
    s.push("b").unwrap();
    assert_eq!(s.pop(), Some("b"));
    assert_eq!(s.len(), 1);
}

/// A full stack gives the item back
#[test]
fn full() {
    let mut s: Stack<String, 2> = Stack::new();
    assert!(s.push("x".to_string()).is_ok());
    assert!(s.push("y".to_string()).is_ok());
    assert!(s.is_full());
    assert_eq!(s.push("z".to_string()), Err("z".to_string()));
    assert_eq!(s.len(), 2);
}

/// Popping an empty stack gives None
#[test]
fn empty() {
    let mut s: Stack<u8, 1> = Stack::new();
    assert_eq!(s.pop(), None);
}

@@hint
`N` is usable like a normal constant inside the impl: `self.items.len() >= N`.
:::

:::exercise prust-generic-units Lengths that can't be mixed up
Finish a unit-safe length type for a surveying tool. Each unit is a marker type implementing `Unit`, which says how many metres one unit is and how to write it.

- `describe(&self) -> String`: the value with 2 decimal places, a space and the unit's symbol, like `"3.28 ft"`.
- `convert<V: Unit>(self) -> Length<V>`: the same length in another unit. Convert to metres with `U::TO_METRES`, then to the target unit.
- `impl<U> Add for Length<U>`: adding two lengths **of the same unit** gives a length of that unit. (Adding different units won't compile, which is the point.)

@@starter
use std::marker::PhantomData;
use std::ops::Add;

trait Unit {
    const TO_METRES: f64;
    const SYMBOL: &'static str;
}

struct Metres;
struct Feet;
struct Miles;

impl Unit for Metres {
    const TO_METRES: f64 = 1.0;
    const SYMBOL: &'static str = "m";
}

impl Unit for Feet {
    const TO_METRES: f64 = 0.3048;
    const SYMBOL: &'static str = "ft";
}

impl Unit for Miles {
    const TO_METRES: f64 = 1609.344;
    const SYMBOL: &'static str = "mi";
}

struct Length<U> {
    value: f64,
    unit: PhantomData<U>,
}

impl<U: Unit> Length<U> {
    fn new(value: f64) -> Self {
        Length { value, unit: PhantomData }
    }

    fn describe(&self) -> String {
        todo!()
    }

    fn convert<V: Unit>(self) -> Length<V> {
        todo!()
    }
}

// impl<U> Add for Length<U> { ... }

@@solution
use std::marker::PhantomData;
use std::ops::Add;

trait Unit {
    const TO_METRES: f64;
    const SYMBOL: &'static str;
}

struct Metres;
struct Feet;
struct Miles;

impl Unit for Metres {
    const TO_METRES: f64 = 1.0;
    const SYMBOL: &'static str = "m";
}

impl Unit for Feet {
    const TO_METRES: f64 = 0.3048;
    const SYMBOL: &'static str = "ft";
}

impl Unit for Miles {
    const TO_METRES: f64 = 1609.344;
    const SYMBOL: &'static str = "mi";
}

struct Length<U> {
    value: f64,
    unit: PhantomData<U>,
}

impl<U: Unit> Length<U> {
    fn new(value: f64) -> Self {
        Length { value, unit: PhantomData }
    }

    fn describe(&self) -> String {
        format!("{:.2} {}", self.value, U::SYMBOL)
    }

    fn convert<V: Unit>(self) -> Length<V> {
        Length { value: self.value * U::TO_METRES / V::TO_METRES, unit: PhantomData }
    }
}

impl<U> Add for Length<U> {
    type Output = Length<U>;

    fn add(self, other: Length<U>) -> Length<U> {
        Length { value: self.value + other.value, unit: PhantomData }
    }
}

@@tests
/// Describes a length with its unit
#[test]
fn describes() {
    assert_eq!(Length::<Metres>::new(12.0).describe(), "12.00 m");
    assert_eq!(Length::<Feet>::new(3.28084).describe(), "3.28 ft");
}

/// Converts between units
#[test]
fn converts() {
    assert_eq!(Length::<Metres>::new(1.0).convert::<Feet>().describe(), "3.28 ft");
    assert_eq!(Length::<Miles>::new(1.0).convert::<Metres>().describe(), "1609.34 m");
    let back = Length::<Feet>::new(100.0).convert::<Metres>().convert::<Feet>();
    assert!((back.value - 100.0).abs() < 1e-9);
}

/// Adds lengths of the same unit
#[test]
fn adds() {
    let total = Length::<Feet>::new(1_000.0) + Length::<Feet>::new(250.5);
    assert_eq!(total.describe(), "1250.50 ft");
    let metres = Length::<Metres>::new(400.0) + Length::<Miles>::new(1.0).convert::<Metres>();
    assert_eq!(metres.describe(), "2009.34 m");
}

@@hint
`describe` reads the unit's associated constant through the type parameter: `format!("{:.2} {}", self.value, U::SYMBOL)`.

@@hint
`convert` builds a new `Length` with `unit: PhantomData`: `self.value * U::TO_METRES / V::TO_METRES`. The `Add` impl needs `type Output = Length<U>;` and an `add` method that does the same with the sum.
:::

:::quiz prust-generics-check Quick check
? Why does `fn largest<T>(items: &[T]) -> T` fail to compile if it uses `>`?
- [ ] Generic functions can't compare
- [x] Nothing says T supports comparison; add a PartialOrd bound
- [ ] T must be a number
> Trait bounds tell the compiler what a generic type can do.

? What is monomorphization?
- [x] Generating a separate optimised copy of generic code for each concrete type used
- [ ] Checking types at run time
- [ ] Converting all types to one type
> It's why generics in Rust cost nothing at run time.

? What's special about `RingBuffer<const N: usize>`?
- [ ] It can grow
- [x] Its size is part of the type and known at compile time, so it needs no heap
- [ ] N must be a power of two
> Const generics give fixed-size, stack-allocated buffers: ideal for embedded code.

? You're designing `trait Codec` for message formats. Each codec turns bytes into exactly one message type. Should that type be an associated type or a generic parameter?
- [x] An associated type: `type Message;`
- [ ] A generic parameter: `trait Codec<M>`
> One implementation per codec, with the output fixed by the codec: an associated type. Generic parameters are for traits a type implements many times, like `From<T>`.

? A function returns `impl Iterator<Item = u32>`. What can the caller rely on?
- [ ] The exact iterator type, so it can store it in a struct field of that type
- [x] Only that it's some iterator of `u32`, so the function can change how it's built later
- [ ] That it's a `Vec<u32>`
> Return-position `impl Trait` hides the concrete type while keeping static dispatch.
:::
