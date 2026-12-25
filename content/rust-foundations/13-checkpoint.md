---
title: "Checkpoint: Rust Foundations"
summary: Test yourself on ownership, borrowing, enums, collections, error handling and reading input before moving on.
minutes: 90
kind: checkpoint
language: rust
---

This checkpoint mixes everything from the phase. Try each exercise without hints first; if you get stuck, go back to the lesson rather than straight to the solution.

:::quiz rust-cp-quiz Concepts
? Which line moves ownership?
- [ ] `let n = 5; let m = n;`
- [x] `let s = String::from("a"); let t = s;`
- [ ] `let s = "a"; let t = s;`
> Integers and `&str` are `Copy`. A `String` owns heap memory, so assignment moves it.

? A function only needs to read a list of team names. Which parameter type is best?
- [ ] `Vec<String>`
- [x] `&[String]`
- [ ] `&mut Vec<String>`
> Borrow it, as a slice: the caller keeps ownership, and arrays and parts of vectors work too.

? What's wrong with this code? `let r; { let x = 5; r = &x; } println!("{r}");`
- [ ] Nothing
- [x] r would point at x after x has been dropped
- [ ] x must be mut
> The borrow checker rejects references that outlive the value they point to.

? Which is the idiomatic way to say "this lookup may find nothing"?
- [ ] Return -1
- [ ] Return a null pointer
- [x] Return an `Option`
> Rust has no null; `Option<T>` makes absence explicit in the type.

? `fn next(x: u8) -> u8 { x + 1 }` is called with a value read from a sensor, which turns out to be 255. What happens?
- [ ] It returns 256
- [ ] It returns 0 in every build
- [x] A debug build panics with an overflow error; a release build silently returns 0
- [ ] It doesn't compile
> Debug builds check for overflow at run time; release builds wrap unless `overflow-checks = true` is set in the release profile. (Writing `255u8 + 1` directly doesn't compile at all, because the compiler can see the overflow.) Use `checked_add`, `saturating_add` or `wrapping_add` to choose the behaviour in every build.

? A command-line tool reads a CSV file and finds a bad row. Which response is best?
- [ ] `panic!` with the row's contents
- [ ] Print the problem with `println!` and exit with code 0
- [x] Print the file name, line number and problem with `eprintln!`, and exit with a non-zero code
> Problems go to standard error so they don't mix with the output, and a non-zero exit code tells scripts and schedulers that the run failed.

? Which signature makes a log-parsing function easiest to test?
- [ ] `fn parse_log(path: &str) -> Vec<Entry>`
- [x] `fn parse_log(input: impl BufRead) -> io::Result<Vec<Entry>>`
- [ ] `fn parse_log() -> Vec<Entry>` that reads standard input
> Any reader works: a file, standard input, or `"text".as_bytes()` in a test. And read errors are returned, not hidden.

? Which of these will the compiler refuse? (choose all that apply)
- [x] Using a `String` after it has been moved
- [x] A `match` on an enum that forgets a variant
- [x] Adding an `i32` to an `f64` without converting
- [ ] Shadowing a variable with a new `let`
> Shadowing is allowed. The other three are compile errors.
:::

:::exercise rust-cp-form Recent form
`results` is a list of results from a team's point of view, oldest first, each `'W'`, `'D'` or `'L'`. Write `form_points(results: &[char], last: usize) -> u32` returning the points (3, 1, 0) from the **most recent** `last` matches. If there are fewer matches than `last`, use them all. Panic-free: ignore any other characters (they count as 0 points but still use up a match).

@@starter
fn form_points(results: &[char], last: usize) -> u32 {
    todo!()
}

@@solution
fn form_points(results: &[char], last: usize) -> u32 {
    let start = results.len().saturating_sub(last);
    let mut total = 0;
    for &r in &results[start..] {
        total += match r {
            'W' => 3,
            'D' => 1,
            _ => 0,
        };
    }
    total
}

@@tests
/// The last 3 of W W L D W are L D W = 4 points
#[test]
fn last_three() {
    assert_eq!(form_points(&['W', 'W', 'L', 'D', 'W'], 3), 4);
}

/// Fewer matches than asked for uses them all
#[test]
fn short() {
    assert_eq!(form_points(&['W', 'D'], 5), 4);
}

/// Unknown characters score nothing
#[test]
fn unknown() {
    assert_eq!(form_points(&['W', '?', 'W'], 2), 3);
}

/// No matches
#[test]
fn empty() {
    assert_eq!(form_points(&[], 5), 0);
}

@@hint
`results.len().saturating_sub(last)` is the index to start from, without underflowing.
:::

:::exercise rust-cp-inventory Component inventory
You're stocking parts for the embedded phase. Write an `Inventory` struct backed by a `HashMap<String, u32>` with:

- `Inventory::new()`
- `add(&mut self, part: &str, count: u32)`
- `take(&mut self, part: &str, count: u32) -> Result<u32, String>`: removes `count` and returns how many are left. If there aren't enough (or the part is unknown), return an `Err` and change nothing.
- `low_stock(&self, threshold: u32) -> Vec<String>`: parts with fewer than `threshold` left, sorted alphabetically.

@@starter
use std::collections::HashMap;

struct Inventory {
    parts: HashMap<String, u32>,
}

impl Inventory {
    fn new() -> Inventory {
        todo!()
    }

    fn add(&mut self, part: &str, count: u32) {
        todo!()
    }

    fn take(&mut self, part: &str, count: u32) -> Result<u32, String> {
        todo!()
    }

    fn low_stock(&self, threshold: u32) -> Vec<String> {
        todo!()
    }
}

@@solution
use std::collections::HashMap;

struct Inventory {
    parts: HashMap<String, u32>,
}

impl Inventory {
    fn new() -> Inventory {
        Inventory { parts: HashMap::new() }
    }

    fn add(&mut self, part: &str, count: u32) {
        *self.parts.entry(part.to_string()).or_insert(0) += count;
    }

    fn take(&mut self, part: &str, count: u32) -> Result<u32, String> {
        let Some(have) = self.parts.get_mut(part) else {
            return Err(format!("unknown part {part}"));
        };
        if *have < count {
            return Err(format!("only {have} {part} left"));
        }
        *have -= count;
        Ok(*have)
    }

    fn low_stock(&self, threshold: u32) -> Vec<String> {
        let mut low: Vec<String> = Vec::new();
        for (part, &count) in &self.parts {
            if count < threshold {
                low.push(part.clone());
            }
        }
        low.sort();
        low
    }
}

@@tests
/// Adding twice accumulates
#[test]
fn add() {
    let mut inv = Inventory::new();
    inv.add("LED", 10);
    inv.add("LED", 5);
    assert_eq!(inv.take("LED", 0), Ok(15));
}

/// Taking reduces the stock
#[test]
fn take() {
    let mut inv = Inventory::new();
    inv.add("resistor 330R", 20);
    assert_eq!(inv.take("resistor 330R", 8), Ok(12));
}

/// Taking too many is an error and changes nothing
#[test]
fn not_enough() {
    let mut inv = Inventory::new();
    inv.add("button", 2);
    assert!(inv.take("button", 3).is_err());
    assert_eq!(inv.take("button", 0), Ok(2));
    assert!(inv.take("servo", 1).is_err());
}

/// Lists low stock alphabetically
#[test]
fn low() {
    let mut inv = Inventory::new();
    inv.add("LED", 3);
    inv.add("button", 1);
    inv.add("wire", 50);
    assert_eq!(inv.low_stock(5), vec!["LED".to_string(), "button".to_string()]);
}

@@hint
`let Some(have) = self.parts.get_mut(part) else { return Err(...); };` gives you a `&mut u32` to change.

@@hint
For `low_stock`, loop over `&self.parts`, push `part.clone()` for low counts, then `.sort()`. (Uppercase letters sort before lowercase ones.)
:::

:::exercise rust-cp-commands Parse a robot command
A small robot accepts commands as text. Write `parse_command(text: &str) -> Result<Command, String>` for:

- `"forward 10"` → `Command::Forward(10)` (a `u32` distance)
- `"turn -90"` → `Command::Turn(-90)` (an `i32` angle, which must be between -180 and 180)
- `"stop"` → `Command::Stop`

Anything else, including missing or bad numbers and extra words, is an `Err`. Extra spaces between words are fine.

@@starter
#[derive(Debug, PartialEq)]
enum Command {
    Forward(u32),
    Turn(i32),
    Stop,
}

fn parse_command(text: &str) -> Result<Command, String> {
    todo!()
}

@@solution
#[derive(Debug, PartialEq)]
enum Command {
    Forward(u32),
    Turn(i32),
    Stop,
}

fn parse_command(text: &str) -> Result<Command, String> {
    let words: Vec<&str> = text.split_whitespace().collect();
    match words.as_slice() {
        ["stop"] => Ok(Command::Stop),
        ["forward", n] => {
            let distance = n.parse().map_err(|_| format!("bad distance {n}"))?;
            Ok(Command::Forward(distance))
        }
        ["turn", n] => {
            let angle: i32 = n.parse().map_err(|_| format!("bad angle {n}"))?;
            if !(-180..=180).contains(&angle) {
                return Err(format!("angle {angle} out of range"));
            }
            Ok(Command::Turn(angle))
        }
        _ => Err(format!("unknown command {text:?}")),
    }
}

@@tests
/// Parses all three commands
#[test]
fn valid() {
    assert_eq!(parse_command("forward 10"), Ok(Command::Forward(10)));
    assert_eq!(parse_command("turn -90"), Ok(Command::Turn(-90)));
    assert_eq!(parse_command("stop"), Ok(Command::Stop));
}

/// Extra spaces are fine
#[test]
fn spaces() {
    assert_eq!(parse_command("  forward    3 "), Ok(Command::Forward(3)));
}

/// Bad numbers and ranges are errors
#[test]
fn bad_numbers() {
    assert!(parse_command("forward -3").is_err());
    assert!(parse_command("forward ten").is_err());
    assert!(parse_command("turn 270").is_err());
}

/// Unknown or malformed commands are errors
#[test]
fn unknown() {
    assert!(parse_command("jump 3").is_err());
    assert!(parse_command("stop now").is_err());
    assert!(parse_command("forward").is_err());
    assert!(parse_command("").is_err());
}

@@hint
Collect the words into a `Vec<&str>` and `match words.as_slice()`. Slice patterns like `["forward", n]` match exactly two words and bind the second to `n`.
:::

:::exercise rust-cp-config-file Load a configuration file
A device reads its settings from a text file of `key = value` lines. Lines starting with `#` are comments, and blank lines are ignored. Spaces around keys and values are trimmed.

Write `load_config(input: impl BufRead) -> Result<HashMap<String, String>, ConfigError>`:

- a line without `=`, or with an empty key, is `ConfigError::Syntax { line }`
- a key that appears twice is `ConfigError::Duplicate { key, line }`, where `line` is the second occurrence
- a read failure is `ConfigError::Io`, so implement `From<io::Error>` and use `?`

Line numbers count from 1 and include comments and blank lines.

@@starter
use std::collections::HashMap;
use std::io::{self, BufRead};

#[derive(Debug)]
enum ConfigError {
    Io(io::Error),
    Syntax { line: usize },
    Duplicate { key: String, line: usize },
}

fn load_config(input: impl BufRead) -> Result<HashMap<String, String>, ConfigError> {
    todo!()
}

@@solution
use std::collections::HashMap;
use std::io::{self, BufRead};

#[derive(Debug)]
enum ConfigError {
    Io(io::Error),
    Syntax { line: usize },
    Duplicate { key: String, line: usize },
}

impl From<io::Error> for ConfigError {
    fn from(e: io::Error) -> Self {
        ConfigError::Io(e)
    }
}

fn load_config(input: impl BufRead) -> Result<HashMap<String, String>, ConfigError> {
    let mut settings = HashMap::new();
    for (i, line) in input.lines().enumerate() {
        let line = line?;
        let line_number = i + 1;
        let text = line.trim();
        if text.is_empty() || text.starts_with('#') {
            continue;
        }
        let Some((key, value)) = text.split_once('=') else {
            return Err(ConfigError::Syntax { line: line_number });
        };
        let key = key.trim();
        if key.is_empty() {
            return Err(ConfigError::Syntax { line: line_number });
        }
        if settings.contains_key(key) {
            return Err(ConfigError::Duplicate { key: key.to_string(), line: line_number });
        }
        settings.insert(key.to_string(), value.trim().to_string());
    }
    Ok(settings)
}

@@tests
use std::io::Read;

/// Reads settings, skipping comments and blank lines
#[test]
fn reads() {
    let text = "# sensor box\n\nname = greenhouse-2\ninterval_s=30\n  # indented comment\n";
    let c = load_config(text.as_bytes()).unwrap();
    assert_eq!(c.len(), 2);
    assert_eq!(c["name"], "greenhouse-2");
    assert_eq!(c["interval_s"], "30");
}

/// Splits at the first = only, and allows empty values
#[test]
fn values() {
    let c = load_config("url = http://x/?a=b\nlabel =\n".as_bytes()).unwrap();
    assert_eq!(c["url"], "http://x/?a=b");
    assert_eq!(c["label"], "");
}

/// A line without = is a syntax error with its line number
#[test]
fn syntax() {
    let result = load_config("a = 1\n# ok\nbroken line\n".as_bytes());
    assert!(matches!(result, Err(ConfigError::Syntax { line: 3 })), "got {result:?}");
}

/// An empty key is a syntax error
#[test]
fn empty_key() {
    let result = load_config(" = 5\n".as_bytes());
    assert!(matches!(result, Err(ConfigError::Syntax { line: 1 })), "got {result:?}");
}

/// A repeated key reports the second line
#[test]
fn duplicate() {
    let result = load_config("port = 1\n\nport = 2\n".as_bytes());
    match result {
        Err(ConfigError::Duplicate { key, line }) => assert_eq!((key.as_str(), line), ("port", 3)),
        other => panic!("expected a duplicate error, got {other:?}"),
    }
}

struct Unplugged;

impl Read for Unplugged {
    fn read(&mut self, _buf: &mut [u8]) -> io::Result<usize> {
        Err(io::Error::other("card removed"))
    }
}

/// A read failure is ConfigError::Io, keeping the original error
#[test]
fn io_error() {
    match load_config(io::BufReader::new(Unplugged)) {
        Err(ConfigError::Io(e)) => assert_eq!(e.to_string(), "card removed"),
        other => panic!("expected ConfigError::Io, got {other:?}"),
    }
}

@@hint
`impl From<io::Error> for ConfigError { fn from(e: io::Error) -> Self { ConfigError::Io(e) } }` lets you write `let line = line?;`.

@@hint
`text.split_once('=')` returns `None` when there's no `=`: use `let Some((key, value)) = ... else { return Err(...) };`. Check `settings.contains_key(key)` before inserting.
:::

## Phase 10 complete

You can now write real Rust: you understand ownership and borrowing, model data with structs and enums, handle every case with `match`, treat errors as values, and build a command-line tool that reads files and input and reports failures properly. Those ideas are what make Rust both fast and safe, and they're exactly what you'll need on a microcontroller.

Phase 11 covers the professional toolkit: Cargo projects, traits and generics, error design, lifetimes, iterators, smart pointers, macros, serde, testing, concurrency, async with Tokio, web services and unsafe code.
