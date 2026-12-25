---
title: Install Rust, Cargo projects and modules
summary: Set up Rust on your own machine, structure a project with modules, visibility and re-exports, and manage dependencies, versions, features, workspaces and profiles.
minutes: 70
kind: lesson
language: rust
---

Until now everything ran on the Rust Playground. Real projects live on your machine, so it's time to install Rust.

## Installing Rust

Rust is installed with **rustup**, which manages compiler versions and extra targets (like microcontrollers):

```bash
# macOS and Linux
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh

# Windows: download and run rustup-init.exe from https://rustup.rs
# (it will ask you to install the Visual Studio C++ build tools first)

rustc --version          # check it worked
cargo --version
rustup update            # update to the latest stable Rust (every 6 weeks)
```

In VS Code, install the **rust-analyzer** extension. It shows types inline, completes code, and underlines errors as you type, so you see the compiler's complaints before you even run `cargo build`.

## A Cargo project

```bash
cargo new league          # a binary (application) project
cargo new --lib ratings   # a library project
```

```text
league/
├── Cargo.toml        # the project file: name, version, edition, dependencies (like pyproject.toml)
├── Cargo.lock        # exact versions of every dependency (like uv.lock); commit it
├── src/
│   └── main.rs       # the binary's entry point (src/lib.rs for a library)
└── target/           # build output; ignored by git
```

```toml
[package]
name = "league"
version = "0.1.0"
edition = "2024"

[dependencies]
serde = { version = "1", features = ["derive"] }
csv = "1"
```

`cargo add csv` adds a dependency for you. The first `cargo build` downloads and compiles the dependencies; later builds only recompile what changed.

`Cargo.lock` records the exact version of every crate that was resolved, so the next build, your colleague's build and CI all use the same code. Commit it to git, for applications and libraries alike: `cargo new` no longer adds it to `.gitignore`. (When someone else depends on your library, their own lock file decides the versions; the Cargo FAQ discusses the trade-offs.)

| Command | Python equivalent |
| --- | --- |
| `cargo new` | `uv init` |
| `cargo add serde` | `uv add pydantic` |
| `cargo run` | `uv run python main.py` |
| `cargo test` | `pytest` |
| `cargo fmt` | `ruff format` |
| `cargo clippy` | `ruff check` (but much more thorough) |
| `cargo doc --open` | building Sphinx docs |
| `cargo build --release` | (no equivalent: Python isn't compiled) |

:::tip Always run cargo clippy
Clippy has hundreds of lints that catch bugs and suggest more idiomatic code, each with an explanation. Treat its warnings as free code review.
:::

## Modules

As a project grows, you split it into **modules**. A module is a namespace, like a Python module, and it can be written inline with `mod name { ... }` or in its own file:

```rust
mod odds {
    // Private by default: only code inside `odds` can call this.
    fn validate(value: f64) -> bool {
        value.is_finite() && value > 1.0
    }

    // `pub` makes it visible outside the module.
    pub fn implied_probability(value: f64) -> Option<f64> {
        if validate(value) { Some(1.0 / value) } else { None }
    }

    pub mod format {
        pub fn percent(p: f64) -> String {
            format!("{:.1}%", p * 100.0)
        }
    }
}

use odds::format::percent;      // bring a name into scope, like `from x import y`

fn main() {
    let p = odds::implied_probability(2.5).unwrap();
    println!("{}", percent(p));
    // odds::validate(2.5) would not compile: it's private
}
```

**Everything is private unless marked `pub`.** That's the opposite of Python, where everything is public and a leading underscore is only a convention. Rust enforces it: private items can't be used from outside, so you can change them freely without breaking anyone.

This applies to struct fields too. A `pub struct` with private fields can only be built through its public constructor, which is how the `Odds` type in the last project guaranteed valid values:

```rust
mod money {
    #[derive(Debug, Clone, Copy)]
    pub struct Stake {
        cents: u64,              // private field
    }

    impl Stake {
        pub fn from_units(units: f64) -> Option<Stake> {
            if units.is_finite() && units >= 0.0 {
                Some(Stake { cents: (units * 100.0).round() as u64 })
            } else {
                None
            }
        }

        pub fn units(&self) -> f64 {
            self.cents as f64 / 100.0
        }
    }
}

fn main() {
    let s = money::Stake::from_units(10.255).unwrap();
    println!("{:?} = {}", s, s.units());
    // money::Stake { cents: 5 } would not compile: cents is private
}
```

## Modules in files

In a real project, each module usually gets its own file. With this layout:

```text
src/
├── main.rs
├── odds.rs
└── ratings/
    ├── mod.rs        (or src/ratings.rs next to a ratings/ folder)
    └── elo.rs
```

```rust static
// src/main.rs
mod odds;        // load src/odds.rs as the module `odds`
mod ratings;     // load src/ratings/mod.rs

use ratings::elo::expected_score;

fn main() {
    println!("{:?}", odds::implied_probability(2.0));
    println!("{}", expected_score(1600.0, 1500.0));
}
```

```rust static
// src/ratings/mod.rs
pub mod elo;     // load src/ratings/elo.rs
```

Paths inside a crate start from `crate::` (the root), `super::` (the parent module) or `self::` (the current module), like absolute and relative imports in Python.

## Crates: binaries and libraries

A **crate** is one compilation unit: a binary (with `main`) or a library (with `lib.rs`). A **package** (one `Cargo.toml`) can contain a library and several binaries. A common layout puts all the logic in `src/lib.rs` and keeps `src/main.rs` tiny, so the logic is easy to test and reuse.

Some crates you'll meet in the rest of the course:

| Crate | Purpose |
| --- | --- |
| `serde`, `serde_json` | Serialise structs to and from JSON, TOML, CSV, ... |
| `rand` | Random numbers |
| `rayon` | Easy parallel iterators |
| `tokio`, `axum` | Async runtime and web framework |
| `ndarray`, `polars` | Arrays and DataFrames |
| `embedded-hal`, `embassy-*` | Microcontrollers (Phase 13) |
| `pyo3` | Python extensions in Rust (Phase 12) |

Crates on this site: the Rust Playground offers hundreds of popular crates. Cells marked to use crates (and lessons such as [Designing errors](/learn/professional-rust/designing-errors) and [Serde and data formats](/learn/professional-rust/serde-and-data-formats)) can use `serde`, `serde_json`, `toml`, `csv`, `thiserror`, `anyhow`, `clap`, `tokio`, `rayon`, `regex`, `rand`, `itertools`, `bytes`, `futures` and `tracing`. Code using other crates, like `axum` and `sqlx`, is shown as static code to run on your own machine.

## Visibility in between: pub(crate) and re-exports

`pub` and private aren't the only choices. `pub(crate)` means "visible anywhere in this crate, but not to users of it", which is ideal for helpers that several modules share. `pub(super)` makes an item visible to the parent module only.

A library's internal folder structure is rarely the best structure for its users. **Re-exports** (`pub use`) let you organise the code however suits you, and present a flat, simple API:

```rust
mod shop {
    mod pricing {
        pub(crate) const VAT_PERCENT: u64 = 20;          // shared inside the crate only

        pub fn with_vat(net_pence: u64) -> u64 {
            (net_pence * (100 + VAT_PERCENT) + 50) / 100
        }
    }

    mod basket {
        #[derive(Debug, Default)]
        pub struct Basket {
            lines: Vec<u64>,
        }

        impl Basket {
            pub fn add(&mut self, net_pence: u64) {
                self.lines.push(net_pence);
            }

            pub fn total(&self) -> u64 {
                super::pricing::with_vat(self.lines.iter().sum())
            }
        }
    }

    // The public face of `shop`: users write shop::Basket, not shop::basket::Basket.
    pub use basket::Basket;
    pub use pricing::with_vat;
}

fn main() {
    let mut basket = shop::Basket::default();
    basket.add(1_299);
    basket.add(450);
    println!("{} pence including VAT", basket.total());
    println!("{}", shop::with_vat(1_000));
    // shop::pricing::VAT_PERCENT would not compile here: `pricing` is a private module
}
```

Many crates have a `prelude` module that re-exports the handful of items almost every user needs, so they can write `use mycrate::prelude::*;`.

## Versions and semantic versioning

Every crate on crates.io follows **semantic versioning**: `MAJOR.MINOR.PATCH`. A patch release fixes bugs, a minor release adds features, and a major release may break code that uses the crate. Before 1.0, the minor number acts as the major one: 0.3 to 0.4 may break things.

In `Cargo.toml`, `serde = "1.0.200"` doesn't mean exactly that version. It means "1.0.200 or any later version that semver says is compatible", so anything from 1.0.200 up to (not including) 2.0.0. `cargo update` moves `Cargo.lock` to the newest compatible versions; `cargo update -p serde` updates just one.

If you publish a library, *you* make these promises, and the compiler won't check them for you. These are **breaking** changes that need a new major version:

- removing or renaming anything `pub`, or changing a public function's signature;
- adding a variant to a public enum (unless it's marked `#[non_exhaustive]`), or a public field to a struct that users can build with a literal;
- raising the minimum Rust version a lot, or removing a feature.

Adding a new function, a new type, or a variant to a `#[non_exhaustive]` enum is a minor change. The `cargo-semver-checks` tool compares two versions of your crate and reports breaking changes it can detect.

`rust-version = "1.85"` in `[package]` declares the oldest compiler your crate supports (its "MSRV"), so users on an older compiler get a clear message instead of strange errors.

## Features: optional parts of a crate

Crates often have optional functionality that pulls in extra dependencies. **Features** switch it on or off at compile time:

```toml
[dependencies]
serde = { version = "1", features = ["derive"], optional = true }

[features]
default = []                 # what you get if you don't ask for anything
serde = ["dep:serde"]        # `--features serde` turns on the optional dependency
```

```rust static
#[derive(Debug, Clone)]
#[cfg_attr(feature = "serde", derive(serde::Serialize, serde::Deserialize))]
pub struct Reading {
    pub celsius: f64,
}

#[cfg(feature = "serde")]
pub fn to_json(r: &Reading) -> String {
    serde_json::to_string(r).unwrap()
}
```

You've already used features on the consuming side: `serde = { version = "1", features = ["derive"] }` turns on serde's derive macros. Features must be **additive**: turning one on may add code, never remove or change existing behaviour, because Cargo builds each crate once with the union of every feature any dependency asked for.

## Workspaces: several crates, one repository

A real project often grows into several crates: a library with the core logic, a command-line tool, a web server, a crate of procedural macros. A **workspace** builds them together, with one `Cargo.lock` and one `target/` folder:

```toml
# Cargo.toml at the repository root
[workspace]
members = ["core", "cli", "server"]
resolver = "3"

[workspace.dependencies]          # versions chosen once, for every member
serde = { version = "1", features = ["derive"] }
tokio = { version = "1", features = ["full"] }
```

```toml
# server/Cargo.toml
[dependencies]
core = { path = "../core" }
serde = { workspace = true }
tokio = { workspace = true }
```

`cargo build` and `cargo test` at the root build and test every member; `cargo test -p core` picks one.

## Profiles: how the code is compiled

`cargo build` uses the `dev` profile (fast to compile, with debug checks); `cargo build --release` uses `release` (optimised). You can tune both in `Cargo.toml`:

```toml
[profile.release]
overflow-checks = true    # keep panicking on integer overflow, as in debug builds
lto = "thin"              # optimise across crates: faster code, slower builds
codegen-units = 1         # slower build, sometimes faster code
debug = "line-tables-only" # enough to get line numbers in profiles and backtraces
# panic = "abort"         # smaller binaries; panics end the process without unwinding
```

[Variables, mutability and types](/learn/rust-foundations/variables-and-types) explained why `overflow-checks = true` is worth considering for services: release builds otherwise wrap integers silently.

## Your dependencies are your code

Every crate you add runs inside your program, with all its permissions. Look at what you're pulling in:

```bash
cargo tree                 # the full dependency tree
cargo tree -i syn          # which of my dependencies pulls in syn?
cargo tree -d              # crates included in more than one version
cargo install cargo-audit && cargo audit   # check Cargo.lock against the RustSec advisory database
cargo install cargo-deny && cargo deny check   # licences, banned crates, duplicate versions, advisories
```

`cargo audit` reports dependencies with known security vulnerabilities, or that their maintainers have declared unmaintained, and suggests the fixed version. Run it in CI, so a newly published advisory fails a build instead of going unnoticed. When choosing a new crate, check how widely it's used, how recently it was updated, and whether its maintainers respond to issues.

## Practice

:::exercise prust-modules Make a module's API public
The `elo` module below is complete, but nothing in it is public, so the tests (which live outside the module) can't use it.

Press **Check my code** first and read the compiler errors: they name each private item the tests tried to use. Then make exactly the right things public: the `Rating` struct and its `value` method, `Rating::new`, and the `expected_score` and `update` functions. Leave the helper `k_factor` private.

@@starter
mod elo {
    #[derive(Debug, Clone, Copy, PartialEq)]
    struct Rating(f64);

    impl Rating {
        fn new(value: f64) -> Rating {
            Rating(value)
        }

        fn value(&self) -> f64 {
            self.0
        }
    }

    fn k_factor() -> f64 {
        20.0
    }

    fn expected_score(a: Rating, b: Rating) -> f64 {
        1.0 / (1.0 + 10f64.powf((b.0 - a.0) / 400.0))
    }

    fn update(a: Rating, b: Rating, score: f64) -> Rating {
        Rating(a.0 + k_factor() * (score - expected_score(a, b)))
    }
}

@@solution
mod elo {
    #[derive(Debug, Clone, Copy, PartialEq)]
    pub struct Rating(f64);

    impl Rating {
        pub fn new(value: f64) -> Rating {
            Rating(value)
        }

        pub fn value(&self) -> f64 {
            self.0
        }
    }

    fn k_factor() -> f64 {
        20.0
    }

    pub fn expected_score(a: Rating, b: Rating) -> f64 {
        1.0 / (1.0 + 10f64.powf((b.0 - a.0) / 400.0))
    }

    pub fn update(a: Rating, b: Rating, score: f64) -> Rating {
        Rating(a.0 + k_factor() * (score - expected_score(a, b)))
    }
}

@@tests
use super::elo::{expected_score, update, Rating};

/// Equal ratings expect 0.5
#[test]
fn equal() {
    assert_eq!(expected_score(Rating::new(1500.0), Rating::new(1500.0)), 0.5);
}

/// A win against an equal team gains 10 points
#[test]
fn win() {
    let a = update(Rating::new(1500.0), Rating::new(1500.0), 1.0);
    assert_eq!(a.value(), 1510.0);
}

/// 400 points stronger expects about 0.909
#[test]
fn stronger() {
    let e = expected_score(Rating::new(1900.0), Rating::new(1500.0));
    assert!((e - 10.0 / 11.0).abs() < 1e-9);
}

@@hint
Add `pub` in front of `struct Rating`, `fn new`, `fn value`, `fn expected_score` and `fn update`. Keep `k_factor` private: making it public isn't needed by anything outside.
:::

:::exercise prust-modules-reexport Present a tidy API
A small stock library keeps its code in nested modules: `stock::levels` and `stock::alerts`. Users (and the tests) should be able to write `stock::Level`, `stock::reorder_needed` and `stock::Alert`, without knowing about the inner modules.

Add the right `pub use` lines to `stock`, and make `DEFAULT_MINIMUM` visible to the rest of the crate (but not public) with `pub(crate)`, so that `alerts` can use it. The tests also check `crate::stock::DEFAULT_MINIMUM` from inside the crate.

@@starter
mod stock {
    mod levels {
        const DEFAULT_MINIMUM: u32 = 5;

        #[derive(Debug, Clone, Copy, PartialEq)]
        pub struct Level {
            pub on_hand: u32,
            pub minimum: u32,
        }

        impl Level {
            pub fn new(on_hand: u32) -> Level {
                Level { on_hand, minimum: DEFAULT_MINIMUM }
            }
        }

        pub fn reorder_needed(level: Level) -> bool {
            level.on_hand < level.minimum
        }
    }

    mod alerts {
        use super::levels::{reorder_needed, Level};

        #[derive(Debug, PartialEq)]
        pub enum Alert {
            Reorder { short_by: u32 },
            Ok,
        }

        pub fn check(level: Level) -> Alert {
            if reorder_needed(level) {
                Alert::Reorder { short_by: level.minimum - level.on_hand }
            } else {
                Alert::Ok
            }
        }
    }
}

@@solution
mod stock {
    mod levels {
        pub(crate) const DEFAULT_MINIMUM: u32 = 5;

        #[derive(Debug, Clone, Copy, PartialEq)]
        pub struct Level {
            pub on_hand: u32,
            pub minimum: u32,
        }

        impl Level {
            pub fn new(on_hand: u32) -> Level {
                Level { on_hand, minimum: DEFAULT_MINIMUM }
            }
        }

        pub fn reorder_needed(level: Level) -> bool {
            level.on_hand < level.minimum
        }
    }

    mod alerts {
        use super::levels::{reorder_needed, Level};

        #[derive(Debug, PartialEq)]
        pub enum Alert {
            Reorder { short_by: u32 },
            Ok,
        }

        pub fn check(level: Level) -> Alert {
            if reorder_needed(level) {
                Alert::Reorder { short_by: level.minimum - level.on_hand }
            } else {
                Alert::Ok
            }
        }
    }

    pub use alerts::{check, Alert};
    pub(crate) use levels::DEFAULT_MINIMUM;
    pub use levels::{reorder_needed, Level};
}

@@tests
use crate::stock::{check, reorder_needed, Alert, Level};

/// The re-exported names work
#[test]
fn flat_api() {
    let low = Level::new(2);
    assert!(reorder_needed(low));
    assert_eq!(check(low), Alert::Reorder { short_by: 3 });
    assert_eq!(check(Level::new(9)), Alert::Ok);
}

/// The default minimum is visible inside the crate
#[test]
fn crate_visible() {
    assert_eq!(crate::stock::DEFAULT_MINIMUM, 5);
    assert_eq!(Level::new(0).minimum, crate::stock::DEFAULT_MINIMUM);
}

@@hint
Inside `mod stock`, after the inner modules: `pub use levels::{reorder_needed, Level};` and `pub use alerts::{check, Alert};`.

@@hint
Mark the constant `pub(crate) const DEFAULT_MINIMUM` in `levels`, then re-export it at the same visibility with `pub(crate) use levels::DEFAULT_MINIMUM;`.
:::

:::quiz prust-cargo-check Quick check
? What is private by default in Rust?
- [ ] Nothing
- [ ] Only functions starting with _
- [x] Everything: functions, structs, fields and modules, unless marked pub
> Privacy is enforced by the compiler, not a naming convention.

? Which file lists a project's dependencies?
- [ ] requirements.txt
- [x] Cargo.toml
- [ ] Cargo.lock
> Cargo.toml lists them; Cargo.lock pins the exact versions that were resolved.

? Why put most logic in src/lib.rs and keep src/main.rs small?
- [x] The library can be tested and reused by other binaries and crates
- [ ] main.rs has a size limit
- [ ] Libraries compile faster
> A thin main is a common, testable layout.

? What does `cargo clippy` do?
- [ ] Formats code
- [x] Lints code for bugs and unidiomatic patterns
- [ ] Removes unused dependencies
> `cargo fmt` formats; clippy lints.

? Your published library adds a new variant to its public `ParseError` enum. Which version bump does semver require?
- [ ] Patch: it's only one variant
- [ ] Minor: it's a new feature
- [x] Major, unless the enum is `#[non_exhaustive]`, because callers' exhaustive `match`es stop compiling
> Plan for growth with `#[non_exhaustive]` on public enums that may gain variants.

? `Cargo.toml` says `regex = "1.10"`. Which version can Cargo choose?
- [ ] Exactly 1.10.0
- [x] Any compatible version from 1.10.0 up to, but not including, 2.0.0
- [ ] The newest version, even 2.x
> A plain version is a caret requirement. `Cargo.lock` then pins the exact one.

? A new security advisory is published for a crate deep in your dependency tree. What notices it?
- [ ] `cargo build`
- [x] `cargo audit` (or `cargo deny check`) running in CI
- [ ] `cargo fmt`
> Builds don't check advisories. Audit tools compare `Cargo.lock` with the RustSec database.
:::
