---
title: Shipping Rust
summary: Get Rust code to users safely - workspace layout, additive features, semver and cargo-semver-checks, an MSRV policy, CI with rustfmt and clippy, layered configuration and a clap command line, cross-compilation, release builds with dist, publishing to crates.io, licences, and supply-chain checks with cargo-deny and cargo-audit.
minutes: 80
kind: lesson
language: rust
crates: true
---

Writing the code is half the job. The other half is getting it to the people who use it, again and again, without breaking them. [Cargo and modules](/learn/professional-rust/cargo-and-modules) introduced workspaces, features, semantic versioning and `cargo audit`. This lesson turns those into a release process.

The running example: an agricultural technology company makes soil-moisture probes. One repository holds `soil-core` (a library that converts raw probe readings, published on crates.io because two partner companies use it), `soilctl` (a command-line tool field technicians run on Windows laptops and Raspberry Pis) and `soil-ingest` (a server that receives readings). In one bad month:

- a minor release of `soil-core` added a variant to a public enum, and a partner's build broke on a Friday afternoon;
- `soilctl` worked on every developer's Mac and failed on the technicians' Windows laptops and on the Pis;
- a security advisory was published for a crate deep in the dependency tree, and nobody noticed for six weeks;
- a lawyer asked whether the product could ship a GPL-licensed dependency, and nobody could answer.

Each section below prevents one of those.

## A workspace that scales

```text
soil/
├── Cargo.toml              # the workspace
├── Cargo.lock              # one lock file for everything
├── deny.toml               # supply-chain policy (later in the lesson)
├── rust-toolchain.toml     # optional: pin the toolchain for contributors
├── crates/
│   ├── soil-core/          # library: published
│   ├── soilctl/            # binary: released as downloads
│   └── soil-ingest/        # binary: deployed as a container
└── .github/workflows/ci.yml
```

```toml
# Cargo.toml at the root
[workspace]
members = ["crates/*"]
resolver = "3"

[workspace.package]                     # inherited by members with `edition.workspace = true`
edition = "2024"
rust-version = "1.88"
license = "MIT OR Apache-2.0"
repository = "https://github.com/example/soil"

[workspace.dependencies]
serde = { version = "1", features = ["derive"] }
thiserror = "2"
tokio = { version = "1", features = ["full"] }

[workspace.lints.rust]
unsafe_code = "forbid"

[workspace.lints.clippy]
unwrap_used = "warn"                    # in library code, prefer errors or expect("why")
dbg_macro = "warn"
```

```toml
# crates/soil-core/Cargo.toml
[package]
name = "soil-core"
version = "1.4.2"
edition.workspace = true
rust-version.workspace = true
license.workspace = true
repository.workspace = true
description = "Convert raw capacitive soil-moisture readings to calibrated values"

[dependencies]
serde = { workspace = true, optional = true }
thiserror.workspace = true

[features]
serde = ["dep:serde"]

[lints]
workspace = true
```

Shared settings live in one place, so the crates can't drift apart. `[workspace.lints]` puts your lint policy in the repository instead of in each developer's head: everyone, and CI, gets the same warnings.

## Features: additive, and tested in combination

Cargo compiles each crate **once** per build, with the **union** of every feature anything in the build asked for. That's **feature unification**, and it's why features must be additive:

- A feature may add functions, trait implementations or dependencies. It must never remove or change behaviour.
- Never write mutually exclusive features (`backend-a` *or* `backend-b`). Some other crate in your users' builds will turn on the one you didn't expect.
- Code under `#[cfg(feature = "...")]` is only compiled when the feature is on, so a typo or a missing import there goes unnoticed until someone enables it.

That last point is why CI should build the combinations. [cargo-hack](https://github.com/taiki-e/cargo-hack) does it: `cargo hack check --feature-powerset --workspace` checks every combination (`--each-feature` checks each one alone, for crates with many features). `cargo tree -e features -i serde` shows which crate turned a feature on, when you're surprised by one.

## Semver in practice

For a library like `soil-core`, the version number is a promise about what won't break. The [Cargo book's SemVer chapter](https://doc.rust-lang.org/cargo/reference/semver.html) lists every case; the ones that catch people:

| Change | Level |
| --- | --- |
| Remove or rename a public item, or change a public signature | major |
| Add a variant to a public enum without `#[non_exhaustive]` | major (users' `match`es stop compiling) |
| Add a public field to a struct whose fields are all public | major (struct literals stop compiling) |
| Add a public field to a struct that has a private field, or is `#[non_exhaustive]` | minor |
| Add a required method to a trait users can implement | major |
| Add a method with a default body to a trait | minor (possibly breaking, if a user's type has a method of the same name) |
| Remove a feature, or make an optional dependency required | major |
| Add a feature, a function, a type, or a variant to a `#[non_exhaustive]` enum | minor |
| Raise the minimum supported Rust version | minor, by common convention, if announced |
| Fix a bug without changing the API | patch |

Before 1.0 everything shifts one place to the left: for `0.y.z`, a breaking change bumps `y` and everything else bumps `z`, and Cargo treats `0.3` and `0.4` as incompatible. For `0.0.z`, every release is breaking.

Humans miss these. [cargo-semver-checks](https://github.com/obi1kenobi/cargo-semver-checks) compares your crate's public API with the last version on crates.io and reports changes that need a bigger version bump than the one in `Cargo.toml`:

`cargo install cargo-semver-checks --locked`, then `cargo semver-checks` in the crate's folder (or `--package soil-core` in a workspace). Each problem it finds names the lint (for the probe company's mistake, `enum_variant_added`: "enum variant added on exhaustive enum", which requires a major release), the item and the file and line, and links to the matching rule in the Cargo SemVer reference. Run it in CI on every pull request to a library, before the release, not after a partner's build breaks. Design your API so most growth is minor: `#[non_exhaustive]` on public error enums and configuration structs, private fields with constructors, and sealed traits (from [Resources and API patterns](/learn/professional-rust/resources-and-api-patterns)) for traits users shouldn't implement.

## MSRV: say which Rust you support, and test it

`rust-version = "1.88"` declares the oldest compiler a crate builds with. Two things make that more than documentation:

- **Cargo's MSRV-aware resolver** (the default with `resolver = "3"`, which edition 2024 uses) prefers dependency versions whose own `rust-version` your toolchain satisfies, so `cargo update` doesn't silently pull in a dependency that needs a newer compiler.
- **A CI job on that exact version.** Without it, someone uses a feature stabilised last month and the declared MSRV becomes false. The tool `cargo-msrv` finds the real minimum if you don't know it.

How old should it be? Applications can track the latest stable. Libraries usually support several recent stable releases, and raise the minimum only when a new language or library feature is worth it; embedded and Linux-distribution users push for older ones. Write the policy in the README and keep to it.

## CI: the pipeline every change goes through

```yaml
# .github/workflows/ci.yml
name: CI
on:
  pull_request:
  push:
    branches: [main]

env:
  CARGO_TERM_COLOR: always
  RUSTFLAGS: -D warnings                     # compiler warnings fail CI

jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: dtolnay/rust-toolchain@stable
        with:
          components: rustfmt, clippy
      - uses: Swatinem/rust-cache@v2
      - run: cargo fmt --all --check
      - run: cargo clippy --workspace --all-targets --all-features --locked

  test:
    strategy:
      matrix:
        os: [ubuntu-latest, windows-latest, macos-latest]
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@v7
      - uses: dtolnay/rust-toolchain@stable
      - uses: Swatinem/rust-cache@v2
      - run: cargo test --workspace --all-features --locked

  msrv:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: dtolnay/rust-toolchain@1.88      # the rust-version in Cargo.toml
      - run: cargo check --workspace --locked

  semver:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: obi1kenobi/cargo-semver-checks-action@v2
        with:
          package: soil-core

  supply-chain:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: EmbarkStudios/cargo-deny-action@v2
```

Notes on the choices:

- **`--locked`** makes Cargo fail if `Cargo.lock` is out of date instead of quietly changing it, so CI tests exactly what was committed.
- **The OS matrix** would have caught the Windows failure: path separators, line endings, and case-insensitive file names are the usual causes.
- **`RUSTFLAGS: -D warnings`** in CI rather than `#![deny(warnings)]` in the code: a new compiler release adding a warning shouldn't break your users' builds, only your CI.
- **Caching** (`Swatinem/rust-cache`) saves most of the dependency compile time on each run.
- Pin third-party actions to a full version (or a commit hash) if your security policy requires it; the moving `@v2` tags shown here are convenient but trust the action's maintainer with every update.

`rustfmt` settings go in `rustfmt.toml` (many teams use only `max_width = 120` or nothing at all), and clippy's in `clippy.toml` or the `[lints]` table. Fix clippy's warnings rather than silencing them; when you must allow one, do it on the item with a reason: `#[allow(clippy::too_many_arguments, reason = "mirrors the vendor's C API")]`.

## Configuration and the command line

A tool or service reads settings from several places. The usual order of precedence, lowest first: **built-in defaults, a configuration file, environment variables, command-line flags**. Each layer only overrides what it sets, and the result is validated once, at start-up, so a bad setting stops the program with a clear message instead of failing at 3 a.m.

[Files, input and the command line](/learn/rust-foundations/files-input-and-the-command-line) introduced clap. Bigger tools use subcommands, global flags, value validation and environment variables:

```rust crates
use clap::{Parser, Subcommand};

/// Field tool for soil-moisture probes.
#[derive(Debug, Parser)]
#[command(name = "soilctl", version = "1.4.2")]
struct Cli {
    /// More output (-v, -vv)
    #[arg(short, long, action = clap::ArgAction::Count, global = true)]
    verbose: u8,

    /// The ingest server
    #[arg(long, env = "SOILCTL_ENDPOINT", default_value = "https://ingest.example.com", global = true)]
    endpoint: String,

    #[command(subcommand)]
    command: Command,
}

#[derive(Debug, Subcommand)]
enum Command {
    /// Upload readings files for a site
    Upload {
        #[arg(long)]
        site: u32,
        /// Check the files without sending them
        #[arg(long)]
        dry_run: bool,
        #[arg(required = true)]
        files: Vec<String>,
    },
    /// Show a probe's status
    Status {
        #[arg(long, value_parser = clap::value_parser!(u16).range(1..=999))]
        probe: u16,
    },
}

fn main() {
    let cli = Cli::parse_from(["soilctl", "-v", "upload", "--site", "42", "--dry-run", "north.csv", "south.csv"]);
    println!("{cli:?}");

    let error = Cli::try_parse_from(["soilctl", "status", "--probe", "1200"]).unwrap_err();
    println!("exit code {}:\n{error}", error.exit_code());
}
```

`parse_from` and `try_parse_from` take the arguments as a list, which is how you test a command line without a terminal (the real program calls `Cli::parse()`). `error.exit_code()` is 2 for usage errors and 0 for `--help` and `--version`, following the convention from Phase 10. The `env = "..."` attribute (clap's `env` feature) gives the environment-variable layer for free for individual flags; a configuration file needs a few lines of your own, which you'll write in the exercises.

## Cross-compilation

Rust compiles for another platform with a **target**: `rustup target add aarch64-unknown-linux-gnu`, then `cargo build --release --target aarch64-unknown-linux-gnu`. The compiler part always works; **linking** is where it gets hard, because you need a linker and C libraries for the target.

| Approach | How | Good for |
| --- | --- | --- |
| Native runners | a CI matrix on `ubuntu-latest`, `ubuntu-24.04-arm`, `windows-latest`, `macos-latest` | the simplest: build each platform on that platform |
| [`cross`](https://github.com/cross-rs/cross) | `cross build --target aarch64-unknown-linux-gnu` runs Cargo in a container with the right toolchain | Linux targets from any machine with Docker |
| [`cargo-zigbuild`](https://github.com/rust-cross/cargo-zigbuild) | uses Zig as a cross-linker; can target an older glibc | Linux binaries that run on older distributions |
| musl | `--target x86_64-unknown-linux-musl` links C code statically | single-file binaries and `FROM scratch` containers |

A normal Linux build links the system's C library (glibc) dynamically, so it won't run in an empty `scratch` container, and may not run on an older distribution than the one it was built on. That's one reason for musl or for a `distroless` base image. Crates with C dependencies (OpenSSL is the usual one) make cross-compiling harder; many projects choose `rustls` instead for that reason.

For containers, a multi-stage `Dockerfile` builds in a Rust image and copies only the binary into a small runtime image; the `cargo-chef` tool caches the dependency build as its own layer so code changes rebuild in seconds.

## Releases: binaries people can install

For `soilctl`, technicians need a download, not `cargo install`. [dist](https://opensource.axo.dev/cargo-dist/) (the `cargo-dist` crate; the command is `dist`) generates a GitHub Actions release workflow: `dist init` asks which platforms and installers you want, and from then on pushing a tag such as `v1.5.0` builds archives for each platform, shell and PowerShell installers, checksums, and a GitHub Release. Alternatives: `cargo-release` to automate the version bump and tag, `release-plz` to open a release pull request with the version and changelog worked out from your commits (it runs cargo-semver-checks too).

Whatever tool you use, a release should be: built by CI from a tag (never from a laptop), reproducible from the lock file (`--locked`), with a changelog entry, and with checksums next to the binaries. `cargo auditable build` embeds the dependency list in the binary so scanners can check a deployed binary for vulnerable crates later.

## Publishing to crates.io

For `soil-core`:

1. Fill in `description`, `license`, `repository` (and ideally `readme`, `keywords`, `categories`).
2. `cargo package --list` shows exactly which files would be uploaded; use `include = [...]` to leave out test data and fixtures.
3. `cargo publish --dry-run` builds the packaged crate as crates.io would.
4. `cargo publish`. docs.rs builds and hosts the documentation automatically.

Published versions are **permanent**: you can't delete or overwrite one. `cargo yank --version 1.5.0` stops new projects from resolving to it, but existing lock files keep working; yank releases that are broken, and publish a fix. Publish from CI with **trusted publishing**: you register the repository and workflow on crates.io, and the workflow exchanges GitHub's identity token for a short-lived crates.io token, so no long-lived API token sits in your secrets:

```yaml
  publish:
    runs-on: ubuntu-latest
    permissions:
      id-token: write                       # needed for trusted publishing
    steps:
      - uses: actions/checkout@v7
      - uses: dtolnay/rust-toolchain@stable
      - uses: rust-lang/crates-io-auth-action@v1.0.6
        id: auth
      - run: cargo publish --package soil-core --locked
        env:
          CARGO_REGISTRY_TOKEN: ${{ steps.auth.outputs.token }}
```

## Licences

Every crate declares a licence as an [SPDX expression](https://spdx.org/licenses/): `MIT`, `Apache-2.0`, or a combination. `MIT OR Apache-2.0`, the Rust community's usual choice, means users may pick either. `AND` means both apply. Your product's obligations are the combination of every dependency's licence, which is why the lawyer's question needs a tool to answer:

- **Permissive** licences (MIT, Apache-2.0, BSD, ISC, Zlib, Unicode-3.0) require keeping copyright notices, which release tools can collect into a `THIRD-PARTY` file (`cargo about`).
- **Copyleft** licences (GPL, AGPL, LGPL, MPL to a lesser degree) can require you to publish your own source code under some conditions. Whether that's acceptable is a legal and business decision; the engineering job is to know when one appears.

## Supply chain: cargo-deny and cargo-audit

`cargo audit` checks `Cargo.lock` against the [RustSec advisory database](https://rustsec.org/): known vulnerabilities, and crates their maintainers have declared unmaintained. (For example, RUSTSEC-2025-0052 marks async-std as discontinued; its maintainers recommend smol.) [cargo-deny](https://github.com/EmbarkStudios/cargo-deny) does that and more, from a policy file in the repository:

```toml
# deny.toml
[advisories]
ignore = []                          # every exception needs a comment and an expiry date

[licenses]
allow = ["MIT", "Apache-2.0", "BSD-3-Clause", "ISC", "Unicode-3.0", "Zlib"]
confidence-threshold = 0.9

[bans]
multiple-versions = "warn"           # two versions of one crate: longer builds, bigger binaries
deny = [{ crate = "openssl", reason = "use rustls" }]

[sources]
unknown-registry = "deny"
unknown-git = "deny"                 # no dependencies from random git repositories
```

`cargo deny check` fails CI when a new dependency brings an unlisted licence, a banned crate, an unknown source or a known advisory. Run it on every pull request (it's the `supply-chain` job above) **and on a schedule**, say daily: advisories are published about code you already ship, so a repository with no new commits can still become vulnerable, which is what happened to the probe company for six weeks.

Beyond that: Dependabot or Renovate to propose dependency updates as pull requests, `cargo vet` for teams that want a human to have reviewed every dependency's code, and a short checklist before adding a crate (is it maintained, widely used, and worth its transitive dependencies?).

## Common mistakes

- **Releasing from a laptop.** Builds from CI, from a tag, with `--locked`.
- **A minor release that breaks users**, because nobody ran cargo-semver-checks.
- **Mutually exclusive features**, or features that change behaviour.
- **A declared MSRV that nothing tests.**
- **Testing only on the developers' operating system.**
- **`#![deny(warnings)]` in library code**, which turns every new compiler warning into a broken build for your users.
- **Long-lived publish tokens in CI secrets** when trusted publishing is available.
- **Running `cargo audit` only when code changes.** Schedule it.
- **Ignoring an advisory without a note** saying why it doesn't apply and when to look again.

## How it's done at work

A healthy Rust repository has a short `CONTRIBUTING.md` saying how to run what CI runs (`cargo fmt`, `cargo clippy --all-targets --all-features`, `cargo test`, `cargo deny check`), a CI pipeline like the one above that must pass before merging, release automation (dist, release-plz or cargo-release), and a changelog. Larger organisations add a policy for which crates may be used, an internal registry mirror, SBOMs (software bills of materials, from `cargo cyclonedx` or `cargo auditable`) for every release, and an owner for dependency updates.

Reviewers of a release look for: the version bump matches the changes (and cargo-semver-checks agrees), the changelog says what users must do, the MSRV job passed, and no new licence or advisory appeared in `cargo deny check`.

## Practice

:::exercise prust-ship-semver Which version comes next?
Write `next_version(current: Version, changes: &[Change]) -> Version`. First find the most significant `Level` any change needs (use the table in the lesson; `level(change)` is yours to write too), then bump:

- for `1.0.0` and above: major → `(x+1).0.0`, minor → `x.(y+1).0`, patch → `x.y.(z+1)`;
- for `0.y.z` with `y > 0`: major → `0.(y+1).0`; minor **or** patch → `0.y.(z+1)`;
- for `0.0.z`: anything → `0.0.(z+1)`.

An empty list of changes returns the current version unchanged.

@@starter
#[derive(Debug, Clone, Copy, PartialEq)]
struct Version {
    major: u64,
    minor: u64,
    patch: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, PartialOrd)]
enum Level {
    Patch,
    Minor,
    Major,
}

#[derive(Debug, Clone, Copy)]
enum Change {
    RemovePublicItem,
    ChangeFunctionSignature,
    AddVariant { non_exhaustive: bool },
    AddPublicField { has_private_field: bool, non_exhaustive: bool },
    AddTraitMethod { has_default: bool, sealed: bool },
    AddFunction,
    AddFeature,
    RemoveFeature,
    RaiseMsrv,
    BugFix,
}

fn level(change: Change) -> Level {
    todo!()
}

fn next_version(current: Version, changes: &[Change]) -> Version {
    todo!()
}

@@solution
#[derive(Debug, Clone, Copy, PartialEq)]
struct Version {
    major: u64,
    minor: u64,
    patch: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, PartialOrd)]
enum Level {
    Patch,
    Minor,
    Major,
}

#[derive(Debug, Clone, Copy)]
enum Change {
    RemovePublicItem,
    ChangeFunctionSignature,
    AddVariant { non_exhaustive: bool },
    AddPublicField { has_private_field: bool, non_exhaustive: bool },
    AddTraitMethod { has_default: bool, sealed: bool },
    AddFunction,
    AddFeature,
    RemoveFeature,
    RaiseMsrv,
    BugFix,
}

fn level(change: Change) -> Level {
    match change {
        Change::RemovePublicItem | Change::ChangeFunctionSignature | Change::RemoveFeature => Level::Major,
        Change::AddVariant { non_exhaustive } => {
            if non_exhaustive { Level::Minor } else { Level::Major }
        }
        Change::AddPublicField { has_private_field, non_exhaustive } => {
            if has_private_field || non_exhaustive { Level::Minor } else { Level::Major }
        }
        Change::AddTraitMethod { has_default, sealed } => {
            if has_default || sealed { Level::Minor } else { Level::Major }
        }
        Change::AddFunction | Change::AddFeature | Change::RaiseMsrv => Level::Minor,
        Change::BugFix => Level::Patch,
    }
}

fn next_version(current: Version, changes: &[Change]) -> Version {
    let Some(highest) = changes.iter().map(|&c| level(c)).reduce(|a, b| if b > a { b } else { a }) else {
        return current;
    };
    let Version { major, minor, patch } = current;
    match (major, minor, highest) {
        (0, 0, _) => Version { major: 0, minor: 0, patch: patch + 1 },
        (0, _, Level::Major) => Version { major: 0, minor: minor + 1, patch: 0 },
        (0, _, _) => Version { major: 0, minor, patch: patch + 1 },
        (_, _, Level::Major) => Version { major: major + 1, minor: 0, patch: 0 },
        (_, _, Level::Minor) => Version { major, minor: minor + 1, patch: 0 },
        (_, _, Level::Patch) => Version { major, minor, patch: patch + 1 },
    }
}

@@tests
fn v(major: u64, minor: u64, patch: u64) -> Version {
    Version { major, minor, patch }
}

/// Classifies each kind of change
#[test]
fn levels() {
    assert_eq!(level(Change::AddVariant { non_exhaustive: false }), Level::Major);
    assert_eq!(level(Change::AddVariant { non_exhaustive: true }), Level::Minor);
    assert_eq!(level(Change::AddPublicField { has_private_field: false, non_exhaustive: false }), Level::Major);
    assert_eq!(level(Change::AddPublicField { has_private_field: true, non_exhaustive: false }), Level::Minor);
    assert_eq!(level(Change::AddPublicField { has_private_field: false, non_exhaustive: true }), Level::Minor);
    assert_eq!(level(Change::AddTraitMethod { has_default: false, sealed: false }), Level::Major);
    assert_eq!(level(Change::AddTraitMethod { has_default: true, sealed: false }), Level::Minor);
    assert_eq!(level(Change::AddTraitMethod { has_default: false, sealed: true }), Level::Minor);
    assert_eq!(level(Change::RemoveFeature), Level::Major);
    assert_eq!(level(Change::RaiseMsrv), Level::Minor);
    assert_eq!(level(Change::BugFix), Level::Patch);
}

/// After 1.0, the most significant change wins
#[test]
fn stable() {
    assert_eq!(next_version(v(1, 4, 2), &[Change::BugFix]), v(1, 4, 3));
    assert_eq!(next_version(v(1, 4, 2), &[Change::BugFix, Change::AddFunction]), v(1, 5, 0));
    assert_eq!(next_version(v(1, 4, 2), &[Change::AddFunction, Change::AddVariant { non_exhaustive: false }, Change::BugFix]), v(2, 0, 0));
}

/// Before 1.0, everything shifts one place
#[test]
fn pre_one() {
    assert_eq!(next_version(v(0, 3, 7), &[Change::RemovePublicItem]), v(0, 4, 0));
    assert_eq!(next_version(v(0, 3, 7), &[Change::AddFeature]), v(0, 3, 8));
    assert_eq!(next_version(v(0, 3, 7), &[Change::BugFix]), v(0, 3, 8));
    assert_eq!(next_version(v(0, 0, 4), &[Change::BugFix]), v(0, 0, 5));
    assert_eq!(next_version(v(0, 0, 4), &[Change::ChangeFunctionSignature]), v(0, 0, 5));
}

/// No changes, no new version
#[test]
fn nothing() {
    assert_eq!(next_version(v(2, 1, 0), &[]), v(2, 1, 0));
}

@@hint
`level` is one `match`; struct-like variants can bind their fields: `Change::AddVariant { non_exhaustive } => if non_exhaustive { Level::Minor } else { Level::Major }`.

@@hint
`Level` derives `PartialOrd` in the order it's declared, so `Patch < Minor < Major`. Take the maximum with `reduce`, then `match (major, minor, highest)` with the `0.0.z` case first.
:::

:::exercise prust-ship-config Layered configuration
`soilctl` reads its settings from defaults, an optional TOML file, environment variables and command-line flags, in that order of precedence (flags win). Write `load(file: Option<&str>, env: &HashMap<String, String>, flags: Layer) -> Result<Config, ConfigError>`:

- **file**: parse with `toml::from_str::<Layer>`; unknown keys are errors (`Layer` has `deny_unknown_fields`), reported as `ConfigError::File(message)`;
- **environment**: `SOILCTL_ENDPOINT`, `SOILCTL_TIMEOUT_MS`, `SOILCTL_RETRIES`; a number that doesn't parse is `ConfigError::Env { var, value }`; other variables are ignored;
- **merge**: each layer overrides only the fields it sets; defaults are `timeout_ms` 5000 and `retries` 3; there's no default endpoint (`ConfigError::Missing("endpoint")`);
- **validate** the merged result: `endpoint` must start with `https://`, `timeout_ms` must be 100 to 60000, `retries` at most 10; otherwise `ConfigError::Invalid { field, reason }` with the field's name.

@@starter
use serde::Deserialize;
use std::collections::HashMap;

#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct Layer {
    endpoint: Option<String>,
    timeout_ms: Option<u64>,
    retries: Option<u32>,
}

#[derive(Debug, PartialEq)]
struct Config {
    endpoint: String,
    timeout_ms: u64,
    retries: u32,
}

#[derive(Debug, PartialEq)]
enum ConfigError {
    File(String),
    Env { var: String, value: String },
    Missing(&'static str),
    Invalid { field: &'static str, reason: String },
}

fn load(file: Option<&str>, env: &HashMap<String, String>, flags: Layer) -> Result<Config, ConfigError> {
    todo!()
}

@@solution
use serde::Deserialize;
use std::collections::HashMap;

#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct Layer {
    endpoint: Option<String>,
    timeout_ms: Option<u64>,
    retries: Option<u32>,
}

#[derive(Debug, PartialEq)]
struct Config {
    endpoint: String,
    timeout_ms: u64,
    retries: u32,
}

#[derive(Debug, PartialEq)]
enum ConfigError {
    File(String),
    Env { var: String, value: String },
    Missing(&'static str),
    Invalid { field: &'static str, reason: String },
}

fn env_number<T: std::str::FromStr>(env: &HashMap<String, String>, var: &str) -> Result<Option<T>, ConfigError> {
    match env.get(var) {
        None => Ok(None),
        Some(value) => value
            .trim()
            .parse()
            .map(Some)
            .map_err(|_| ConfigError::Env { var: var.to_string(), value: value.clone() }),
    }
}

fn from_env(env: &HashMap<String, String>) -> Result<Layer, ConfigError> {
    Ok(Layer {
        endpoint: env.get("SOILCTL_ENDPOINT").cloned(),
        timeout_ms: env_number(env, "SOILCTL_TIMEOUT_MS")?,
        retries: env_number(env, "SOILCTL_RETRIES")?,
    })
}

fn load(file: Option<&str>, env: &HashMap<String, String>, flags: Layer) -> Result<Config, ConfigError> {
    let file_layer = match file {
        Some(text) => toml::from_str::<Layer>(text).map_err(|e| ConfigError::File(e.to_string()))?,
        None => Layer::default(),
    };
    let env_layer = from_env(env)?;

    let mut endpoint = None;
    let mut timeout_ms = 5_000;
    let mut retries = 3;
    for layer in [file_layer, env_layer, flags] {
        if layer.endpoint.is_some() {
            endpoint = layer.endpoint;
        }
        timeout_ms = layer.timeout_ms.unwrap_or(timeout_ms);
        retries = layer.retries.unwrap_or(retries);
    }

    let endpoint = endpoint.ok_or(ConfigError::Missing("endpoint"))?;
    if !endpoint.starts_with("https://") {
        return Err(ConfigError::Invalid { field: "endpoint", reason: format!("{endpoint:?} must start with https://") });
    }
    if !(100..=60_000).contains(&timeout_ms) {
        return Err(ConfigError::Invalid { field: "timeout_ms", reason: format!("{timeout_ms} is outside 100 to 60000") });
    }
    if retries > 10 {
        return Err(ConfigError::Invalid { field: "retries", reason: format!("{retries} is more than 10") });
    }
    Ok(Config { endpoint, timeout_ms, retries })
}

@@tests
fn env(pairs: &[(&str, &str)]) -> HashMap<String, String> {
    pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect()
}

const FILE: &str = "endpoint = \"https://ingest.example.com\"\ntimeout_ms = 2000\n";

/// Defaults fill in what nobody sets
#[test]
fn defaults() {
    let c = load(Some(FILE), &env(&[]), Layer::default()).unwrap();
    assert_eq!(c, Config { endpoint: "https://ingest.example.com".into(), timeout_ms: 2000, retries: 3 });
}

/// Environment beats the file, and flags beat the environment
#[test]
fn precedence() {
    let e = env(&[("SOILCTL_TIMEOUT_MS", "3000"), ("SOILCTL_RETRIES", "5"), ("HOME", "/home/tech")]);
    let flags = Layer { retries: Some(1), ..Layer::default() };
    let c = load(Some(FILE), &e, flags).unwrap();
    assert_eq!((c.timeout_ms, c.retries), (3000, 1));
    let c = load(None, &env(&[("SOILCTL_ENDPOINT", "https://eu.example.com")]), Layer::default()).unwrap();
    assert_eq!(c.endpoint, "https://eu.example.com");
}

/// File and environment errors say where the problem is
#[test]
fn source_errors() {
    assert!(matches!(load(Some("endpont = \"https://x.example\""), &env(&[]), Layer::default()), Err(ConfigError::File(_))), "a misspelt key must be an error");
    assert!(matches!(load(Some("timeout_ms = \"fast\""), &env(&[]), Layer::default()), Err(ConfigError::File(_))));
    assert_eq!(
        load(Some(FILE), &env(&[("SOILCTL_TIMEOUT_MS", "2s")]), Layer::default()),
        Err(ConfigError::Env { var: "SOILCTL_TIMEOUT_MS".into(), value: "2s".into() })
    );
}

/// The merged result is validated
#[test]
fn validation() {
    assert_eq!(load(None, &env(&[]), Layer::default()), Err(ConfigError::Missing("endpoint")));
    let insecure = Layer { endpoint: Some("http://ingest.example.com".into()), ..Layer::default() };
    assert!(matches!(load(None, &env(&[]), insecure), Err(ConfigError::Invalid { field: "endpoint", .. })));
    let slow = Layer { timeout_ms: Some(120_000), ..Layer::default() };
    assert!(matches!(load(Some(FILE), &env(&[]), slow), Err(ConfigError::Invalid { field: "timeout_ms", .. })));
    assert!(matches!(load(Some(FILE), &env(&[("SOILCTL_RETRIES", "50")]), Layer::default()), Err(ConfigError::Invalid { field: "retries", .. })));
}

@@hint
Turn every source into a `Layer` first (the file with `toml::from_str`, the environment with a small helper that parses numbers), then fold the three layers in order, letting each `Some` replace what came before.

@@hint
Validate only after merging: a file may set an invalid timeout that a flag then fixes. `(100..=60_000).contains(&timeout_ms)` checks the range.
:::

:::exercise prust-ship-cli A command line with proper exit codes
Write the `soilctl convert` command. `run(args: &[&str], out: &mut Vec<u8>, err: &mut Vec<u8>) -> u8` parses `args` (including the program name) with clap's `try_parse_from` and returns the exit code `main` would use:

- `soilctl convert --dry <RAW> --wet <RAW> <READINGS>...` prints one line per reading: the moisture percentage `(dry - reading) / (dry - wet) * 100`, clamped to 0 to 100, with one decimal place (`42.5%`). Raw values are 12-bit ADC readings (0 to 4095): let clap check the range.
- `-v` (a global flag) also writes `dry=<D> wet=<W>` to `err` first.
- **Usage errors** (unknown flags, missing or out-of-range values): write clap's message to `err`, return 2.
- `--help` and `--version`: write clap's output to `out`, return 0.
- `dry <= wet` is a calibration mistake, not a usage error: write `error: dry (<D>) must be greater than wet (<W>)` to `err` and return 1.

@@starter
use clap::{Parser, Subcommand};
use std::io::Write;

#[derive(Debug, Parser)]
#[command(name = "soilctl", version = "1.4.2")]
struct Cli {
    #[arg(short, long, action = clap::ArgAction::Count, global = true)]
    verbose: u8,

    #[command(subcommand)]
    command: Command,
}

#[derive(Debug, Subcommand)]
enum Command {
    /// Convert raw readings to moisture percentages
    Convert {
        // add --dry, --wet and the readings here
    },
}

fn run(args: &[&str], out: &mut Vec<u8>, err: &mut Vec<u8>) -> u8 {
    todo!()
}

@@solution
use clap::{Parser, Subcommand};
use std::io::Write;

#[derive(Debug, Parser)]
#[command(name = "soilctl", version = "1.4.2")]
struct Cli {
    #[arg(short, long, action = clap::ArgAction::Count, global = true)]
    verbose: u8,

    #[command(subcommand)]
    command: Command,
}

#[derive(Debug, Subcommand)]
enum Command {
    /// Convert raw readings to moisture percentages
    Convert {
        /// Raw reading in dry air
        #[arg(long, value_parser = clap::value_parser!(u16).range(0..=4095))]
        dry: u16,
        /// Raw reading in water
        #[arg(long, value_parser = clap::value_parser!(u16).range(0..=4095))]
        wet: u16,
        /// Raw readings to convert
        #[arg(required = true, value_parser = clap::value_parser!(u16).range(0..=4095))]
        readings: Vec<u16>,
    },
}

fn run(args: &[&str], out: &mut Vec<u8>, err: &mut Vec<u8>) -> u8 {
    let cli = match Cli::try_parse_from(args) {
        Ok(cli) => cli,
        Err(e) => {
            let code = e.exit_code();
            let target = if code == 0 { out } else { err };
            let _ = write!(target, "{e}");
            return code as u8;
        }
    };
    match cli.command {
        Command::Convert { dry, wet, readings } => {
            if cli.verbose > 0 {
                let _ = writeln!(err, "dry={dry} wet={wet}");
            }
            if dry <= wet {
                let _ = writeln!(err, "error: dry ({dry}) must be greater than wet ({wet})");
                return 1;
            }
            let span = (dry - wet) as f64;
            for r in readings {
                let percent = ((dry as f64 - r as f64) / span * 100.0).clamp(0.0, 100.0);
                let _ = writeln!(out, "{percent:.1}%");
            }
            0
        }
    }
}

@@tests
fn call(args: &[&str]) -> (u8, String, String) {
    let (mut out, mut err) = (Vec::new(), Vec::new());
    let code = run(args, &mut out, &mut err);
    (code, String::from_utf8(out).unwrap(), String::from_utf8(err).unwrap())
}

/// Converts readings, clamping to 0-100%
#[test]
fn converts() {
    let (code, out, err) = call(&["soilctl", "convert", "--dry", "3100", "--wet", "1400", "3100", "2250", "1400", "3500", "1000"]);
    assert_eq!(code, 0, "stderr: {err}");
    assert_eq!(out, "0.0%\n50.0%\n100.0%\n0.0%\n100.0%\n");
    assert_eq!(err, "");
}

/// -v works before or after the subcommand
#[test]
fn verbose() {
    let (code, _, err) = call(&["soilctl", "convert", "-v", "--dry", "3000", "--wet", "1000", "2000"]);
    assert_eq!((code, err.as_str()), (0, "dry=3000 wet=1000\n"));
    let (code, _, err) = call(&["soilctl", "-v", "convert", "--dry", "3000", "--wet", "1000", "2000"]);
    assert_eq!((code, err.as_str()), (0, "dry=3000 wet=1000\n"));
}

/// Usage errors exit with 2 and explain on stderr
#[test]
fn usage_errors() {
    let (code, out, err) = call(&["soilctl", "convert", "--dry", "3000", "2000"]);
    assert_eq!(code, 2);
    assert!(out.is_empty() && err.contains("--wet"), "stderr: {err}");
    let (code, _, err) = call(&["soilctl", "convert", "--dry", "5000", "--wet", "1000", "2000"]);
    assert_eq!(code, 2, "5000 is outside the 12-bit range");
    assert!(err.contains("5000"), "stderr: {err}");
    let (code, _, _) = call(&["soilctl", "convert", "--dry", "3000", "--wet", "1000"]);
    assert_eq!(code, 2, "at least one reading is required");
}

/// --help and --version print to stdout and exit 0
#[test]
fn help_and_version() {
    let (code, out, _) = call(&["soilctl", "--help"]);
    assert_eq!(code, 0);
    assert!(out.contains("Usage"), "{out}");
    let (code, out, _) = call(&["soilctl", "--version"]);
    assert_eq!((code, out.trim()), (0, "soilctl 1.4.2"));
}

/// A calibration mistake exits with 1
#[test]
fn bad_calibration() {
    let (code, out, err) = call(&["soilctl", "convert", "--dry", "1400", "--wet", "3100", "2000"]);
    assert_eq!(code, 1);
    assert!(out.is_empty());
    assert_eq!(err, "error: dry (1400) must be greater than wet (3100)\n");
}

@@hint
Add the fields to `Convert` with `#[arg(long, value_parser = clap::value_parser!(u16).range(0..=4095))]` for `dry` and `wet`, and `#[arg(required = true, value_parser = ...)] readings: Vec<u16>` for the positional readings.

@@hint
`Cli::try_parse_from(args)` returns a `clap::Error` on failure. `e.exit_code()` is 0 for help and version, 2 for usage errors; `write!(target, "{e}")` prints clap's message to the right stream.
:::

:::exercise prust-ship-licences Check licences against a policy
cargo-deny decides whether each dependency's licence expression is acceptable. Write `allowed(expression: &str, allow: &[&str]) -> Result<bool, SpdxError>` for SPDX expressions made of:

- licence identifiers (letters, digits, `.`, `-`, `+`), allowed if they appear in `allow`;
- `AND` (both sides must be allowed), `OR` (either side), and parentheses;
- `AND` binds more tightly than `OR`, so `A AND B OR C` means `(A AND B) OR C`.

Anything else (an empty expression, a missing operand, an unclosed parenthesis, two identifiers in a row) is `Err(SpdxError::Invalid)`.

A small recursive-descent parser does it: `parse_or` reads `parse_and` terms separated by `OR`; `parse_and` reads `parse_atom`s separated by `AND`; `parse_atom` reads an identifier or a parenthesised `parse_or`.

@@starter
#[derive(Debug, PartialEq)]
enum SpdxError {
    Invalid,
}

fn allowed(expression: &str, allow: &[&str]) -> Result<bool, SpdxError> {
    todo!()
}

@@solution
#[derive(Debug, PartialEq)]
enum SpdxError {
    Invalid,
}

fn tokens(expression: &str) -> Result<Vec<String>, SpdxError> {
    let mut out = Vec::new();
    let mut current = String::new();
    for c in expression.chars() {
        match c {
            '(' | ')' | ' ' => {
                if !current.is_empty() {
                    out.push(std::mem::take(&mut current));
                }
                if c != ' ' {
                    out.push(c.to_string());
                }
            }
            c if c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '+') => current.push(c),
            _ => return Err(SpdxError::Invalid),
        }
    }
    if !current.is_empty() {
        out.push(current);
    }
    Ok(out)
}

struct Parser<'a> {
    tokens: Vec<String>,
    pos: usize,
    allow: &'a [&'a str],
}

impl Parser<'_> {
    fn peek(&self) -> Option<&str> {
        self.tokens.get(self.pos).map(|t| t.as_str())
    }

    fn parse_or(&mut self) -> Result<bool, SpdxError> {
        let mut value = self.parse_and()?;
        while self.peek() == Some("OR") {
            self.pos += 1;
            let right = self.parse_and()?;
            value = value || right;
        }
        Ok(value)
    }

    fn parse_and(&mut self) -> Result<bool, SpdxError> {
        let mut value = self.parse_atom()?;
        while self.peek() == Some("AND") {
            self.pos += 1;
            let right = self.parse_atom()?;
            value = value && right;
        }
        Ok(value)
    }

    fn parse_atom(&mut self) -> Result<bool, SpdxError> {
        let token = self.peek().ok_or(SpdxError::Invalid)?.to_string();
        self.pos += 1;
        match token.as_str() {
            "(" => {
                let value = self.parse_or()?;
                if self.peek() != Some(")") {
                    return Err(SpdxError::Invalid);
                }
                self.pos += 1;
                Ok(value)
            }
            ")" | "AND" | "OR" => Err(SpdxError::Invalid),
            id => Ok(self.allow.contains(&id)),
        }
    }
}

fn allowed(expression: &str, allow: &[&str]) -> Result<bool, SpdxError> {
    let mut parser = Parser { tokens: tokens(expression)?, pos: 0, allow };
    let value = parser.parse_or()?;
    if parser.pos != parser.tokens.len() {
        return Err(SpdxError::Invalid);
    }
    Ok(value)
}

@@tests
const POLICY: &[&str] = &["MIT", "Apache-2.0", "BSD-3-Clause", "Unicode-3.0"];

/// Single licences
#[test]
fn single() {
    assert_eq!(allowed("MIT", POLICY), Ok(true));
    assert_eq!(allowed("GPL-3.0-only", POLICY), Ok(false));
}

/// OR needs one side, AND needs both
#[test]
fn or_and() {
    assert_eq!(allowed("MIT OR Apache-2.0", POLICY), Ok(true));
    assert_eq!(allowed("GPL-3.0-only OR MIT", POLICY), Ok(true));
    assert_eq!(allowed("MIT AND GPL-3.0-only", POLICY), Ok(false));
    assert_eq!(allowed("(MIT OR Apache-2.0) AND Unicode-3.0", POLICY), Ok(true));
    assert_eq!(allowed("(MIT OR Apache-2.0) AND Unicode-3.0", &["MIT", "Apache-2.0"]), Ok(false));
}

/// AND binds more tightly than OR
#[test]
fn precedence() {
    assert_eq!(allowed("GPL-3.0-only AND MIT OR Apache-2.0", POLICY), Ok(true), "means (GPL AND MIT) OR Apache");
    assert_eq!(allowed("Apache-2.0 OR MIT AND GPL-3.0-only", POLICY), Ok(true), "means Apache OR (MIT AND GPL)");
    assert_eq!(allowed("MPL-2.0 OR MIT AND GPL-3.0-only", POLICY), Ok(false));
    assert_eq!(allowed("((MIT))", POLICY), Ok(true));
}

/// Malformed expressions are errors
#[test]
fn invalid() {
    for bad in ["", "MIT OR", "OR MIT", "(MIT", "MIT)", "MIT Apache-2.0", "MIT AND AND Apache-2.0", "()", "MIT/Apache-2.0"] {
        assert_eq!(allowed(bad, POLICY), Err(SpdxError::Invalid), "{bad:?}");
    }
}

@@hint
Split the text into tokens first: identifiers, `(`, `)`, with spaces separating them. Any other character is an error.

@@hint
Keep the tokens and a position in a small struct. `parse_or` calls `parse_and` and, while the next token is `OR`, skips it and calls `parse_and` again; `parse_and` does the same with `AND` and `parse_atom`. After parsing, every token must have been used.
:::

:::quiz prust-ship-check Quick check
? `soil-core` 1.4.2 adds a variant to its public `ProbeError` enum, which isn't `#[non_exhaustive]`. What's the right version?
- [ ] 1.4.3
- [ ] 1.5.0
- [x] 2.0.0
> Users' exhaustive `match`es stop compiling. Marking the enum `#[non_exhaustive]` in 2.0.0 lets future variants be minor releases.

? Your crate has features `sqlite` and `postgres`, and the code does `#[cfg(not(feature = "postgres"))]` to pick SQLite. Why will this hurt someone?
- [ ] Features can't use `not`
- [x] Features are unified across a build, so another dependency enabling `postgres` silently switches everyone's backend
- [ ] It only fails on Windows
> Features must be additive. Offer both backends when both features are on, and let the caller choose at run time.

? CI passes, but a partner says your crate no longer builds on their Rust 1.88, the `rust-version` you declare. What was missing?
- [x] A CI job that builds on the declared MSRV
- [ ] `cargo fmt --check`
- [ ] `--release` in CI
> An MSRV nothing tests drifts. A job pinned to that toolchain keeps the promise honest.

? Nothing has been merged for a month. Why should `cargo deny check` still run every day?
- [ ] To keep the cache warm
- [x] New advisories are published about dependencies you already ship
- [ ] crates.io deletes old versions
> The code didn't change, but what's known about it did.

? A Linux binary built on Ubuntu runs on the build machine but fails in a `FROM scratch` container. Most likely cause?
- [ ] Rust binaries need the Rust runtime installed
- [x] It's dynamically linked to glibc, which the empty image doesn't have
- [ ] The container has no network
> Build for the musl target for a fully static binary, or use a distroless image with the C library.
:::

## What's next

That completes the toolkit for working on Rust professionally. [Project: a league table engine](/learn/professional-rust/project-league-engine) and [Project: a network key-value store](/learn/professional-rust/project-network-key-value-store) put it together in two projects: one a library, the other a networked service.
