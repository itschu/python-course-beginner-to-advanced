---
title: Performance and profiling
summary: Measure before you optimise - release builds, benchmarks with criterion, profilers and flamegraphs, counting allocations, data layout and caches, avoiding clones, vectorisation and SIMD, and release profiles with LTO.
minutes: 75
kind: lesson
language: rust
---

Rust is fast by default, which makes it easy to assume your Rust program is fast. Often it isn't, and the reason is rarely the one you'd guess.

A train operator runs a nightly job over the day's GPS reports: about 50 million lines of timestamp, station, train and delay, summed into delay minutes per station for the regulator. It was ported from Python and ran in four minutes. A year later, with more trains reporting more often, it took forty, and overran into the morning timetable upload. A developer spent two days rewriting the delay arithmetic with bit tricks. It made no measurable difference. A profiler, run once, showed that most of the time was going on memory allocation for strings that were thrown away a microsecond later.

This lesson is the method that would have found that in ten minutes: **measure, find the hot spot, change one thing, measure again**. [Profiling and performance](/learn/professional-python/profiling-and-performance) taught the same loop in Python; Rust gives you sharper tools and different usual suspects.

## Step zero: a release build

`cargo run` and `cargo test` build in **debug** mode: no optimisation, plus overflow checks. For the code in this lesson, debug builds were between 4 and 90 times slower than `cargo run --release`, and sometimes the *ranking* of two versions flips between the two, as you'll see below. Never time a debug build, and never conclude "Rust is slow" from one.

The cells in this lesson run on the Rust Playground in **debug** mode, so the timings they print show the effect of debug builds as much as of the code. Where the lesson quotes timings, they come from release builds of the same code, run on the Apple M1 Pro laptop this lesson was written on. Yours will differ; the ratios are what matter.

## Measuring a function properly

A one-off `Instant::now()` around a call measures noise: the first run pays for cold caches and page faults, and an optimising compiler may delete work whose result you never use. The minimum for a quick check:

- run it many times and take the **median**;
- pass inputs and results through `std::hint::black_box`, which stops the compiler from optimising them away;
- measure the release build.

```rust
use std::hint::black_box;
use std::time::{Duration, Instant};

fn median_time<T>(runs: usize, mut f: impl FnMut() -> T) -> Duration {
    let mut times: Vec<Duration> = (0..runs)
        .map(|_| {
            let start = Instant::now();
            black_box(f());
            start.elapsed()
        })
        .collect();
    times.sort();
    times[runs / 2]
}

fn main() {
    let readings: Vec<u32> = (0..100_000).map(|i| (i * 7919) % 10_007).collect();
    let t = median_time(21, || black_box(&readings).iter().map(|&r| r as u64).sum::<u64>());
    println!("median of 21 runs: {t:?} (a debug build: don't compare this with anything)");
}
```

For anything you'll make decisions on, use a benchmarking library. [Criterion](https://docs.rs/criterion) (0.8 at the time of writing) runs a function until the measurement is statistically stable, reports the spread, and tells you whether a change made things faster or slower than the last run. It needs Cargo, so it isn't runnable here:

```toml
# Cargo.toml
[dev-dependencies]
criterion = "0.8"

[[bench]]
name = "parse"
harness = false
```

```rust static
// benches/parse.rs
use criterion::{criterion_group, criterion_main, Criterion, Throughput};
use railjob::total_delay;
use std::hint::black_box;

fn bench_parse(c: &mut Criterion) {
    let input: String = (0..10_000).map(|i| format!("PAD,{i},{}\n", i % 600)).collect();
    let mut group = c.benchmark_group("parse");
    group.throughput(Throughput::Bytes(input.len() as u64));   // report MB/s as well as time
    group.bench_function("total_delay 10k lines", |b| b.iter(|| total_delay(black_box(&input))));
    group.finish();
}

criterion_group!(benches, bench_parse);
criterion_main!(benches);
```

`cargo bench` builds in release mode and runs it. Use `std::hint::black_box`; `criterion::black_box` is deprecated. Benchmarks on a laptop are noisy (other programs, thermal throttling, battery saving), so rerun before believing a difference under about 5%, and in CI compare against a baseline rather than a fixed number.

## Profiling: where does the time go?

A benchmark tells you *how long*; a **sampling profiler** tells you *where*. It interrupts the program thousands of times a second and records the call stack each time; functions that appear in many samples are where the time goes.

- **[samply](https://github.com/mstange/samply)** (macOS and Linux): `cargo install samply`, then `samply record ./target/release/railjob input.csv`. It opens the Firefox Profiler in your browser with a call tree and a flame graph.
- **[cargo-flamegraph](https://github.com/flamegraph-rs/flamegraph)**: `cargo install flamegraph`, then `cargo flamegraph --bin railjob -- input.csv` writes `flamegraph.svg`. It uses `perf` on Linux and `dtrace` on macOS.
- **perf** on Linux directly: `perf record -g ./target/release/railjob input.csv`, then `perf report`.

Profilers need to map machine code back to function names, so keep some debug information in release builds:

```toml
[profile.release]
debug = "line-tables-only"   # function names and line numbers, small binaries, same speed
```

**Reading a flame graph.** Each box is a function; its **width** is the share of samples in which it was on the stack, and boxes above it are what it called. Look for wide boxes near the top: that's where the CPU actually spent its time. In a job like the train operator's, the tell-tale sign is wide towers of `malloc`, `free` and `alloc::raw_vec::finish_grow` above `to_string` and `collect` in the parsing loop: allocation, not arithmetic.

Two more tools for specific questions: **heaptrack** or **dhat** (via the `dhat` crate) show where allocations come from, and `cargo build --timings` shows where *compile* time goes, which is often the performance problem developers actually feel.

## Counting allocations

Allocating is fast, but not free: each `String`, `Vec` or `Box` asks the allocator for memory, and freeing it costs again. In a loop over 50 million lines, five small allocations per line is a quarter of a billion calls. Rust lets you replace the global allocator, so you can **count** allocations in a test and make "this loop doesn't allocate" a checked property rather than a hope.

Here are two versions of the train job's core. Both give the same answer:

```rust
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;
use std::collections::HashMap;

/// Wraps the system allocator and counts allocations made by the current thread.
struct Counting;

thread_local! {
    static ALLOCATIONS: Cell<usize> = const { Cell::new(0) };
}

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

#[global_allocator]
static GLOBAL: Counting = Counting;

/// Runs `f`, returning its result and how many allocations it made.
fn counting<T>(f: impl FnOnce() -> T) -> (T, usize) {
    let before = ALLOCATIONS.with(|n| n.get());
    let result = f();
    (result, ALLOCATIONS.with(|n| n.get()) - before)
}

// Each line: timestamp, station, train, delay in seconds.
fn delays_v1(input: &str) -> HashMap<String, u64> {
    let mut totals = HashMap::new();
    for line in input.lines() {
        let fields: Vec<String> = line.split(',').map(|f| f.to_string()).collect();
        let delay: u64 = fields[3].trim().parse().unwrap_or(0);
        *totals.entry(fields[1].clone()).or_insert(0) += delay;
    }
    totals
}

fn delays_v2(input: &str) -> HashMap<&str, u64> {
    let mut totals = HashMap::new();
    for line in input.lines() {
        let mut fields = line.split(',');
        let (Some(_), Some(station), Some(_), Some(delay)) = (fields.next(), fields.next(), fields.next(), fields.next()) else {
            continue;
        };
        *totals.entry(station).or_insert(0) += delay.trim().parse::<u64>().unwrap_or(0);
    }
    totals
}

fn main() {
    let stations = ["PAD", "RDG", "SWI", "BRI", "CDF", "OXF", "DID", "BTH"];
    let input: String = (0..100_000)
        .map(|i| format!("2027-01-04T07:{:02}:{:02},{},1F{:02},{}\n", (i / 60) % 60, i % 60, stations[i % 8], i % 97, (i * 37) % 600))
        .collect();

    let (a, allocations_v1) = counting(|| delays_v1(&input));
    let (b, allocations_v2) = counting(|| delays_v2(&input));
    let same = stations.iter().all(|s| a[*s] == b[*s]);
    println!("100,000 lines. v1: {allocations_v1} allocations; v2: {allocations_v2}; same totals: {same}");
}
```

Version 1 makes six allocations per line: a `Vec`, four `String`s, and a clone for the map key, even for keys already in the map. Version 2 borrows `&str` slices of the input and allocates only when the `HashMap` grows: 600,003 allocations become 3. In a release build on the lesson's laptop, v1 took 25 ms for these 100,000 lines and v2 took 7.9 ms.

The habits behind that change:

- **Borrow instead of owning.** `&str` slices of a buffer you already have; `split` and `split_once` instead of `collect::<Vec<String>>()`.
- **Look up before you allocate a key.** `map.get_mut(name)` first, and only `insert(name.to_string(), ...)` when it's missing, or intern names to integer ids (an exercise below).
- **Reuse buffers.** Read lines into one `String` with `read_line` and `clear()` it each time, rather than allocating a new one; `Vec::clear` keeps the capacity.
- **Size things once.** `Vec::with_capacity` and `String::with_capacity` when you know or can estimate the size.
- **Don't `clone()` to quiet the borrow checker** in hot code: restructure so a reference lives long enough, or pass ownership along once.
- **`Cow`** (from [Resources and API patterns](/learn/professional-rust/resources-and-api-patterns)) for functions that usually return their input unchanged.

The `thread_local!` counter counts only the current thread, so tests running in parallel don't disturb each other's counts. It's `const`-initialised and has no destructor, which matters: an allocator that allocated while counting would recurse forever.

## Data layout and the cache

A modern CPU can do several arithmetic operations in the time it takes to fetch one value from main memory. Caches hide that by loading memory in 64-byte **cache lines**, betting that you'll use the neighbours next. Code that walks memory in order wins that bet; code that jumps around loses it.

```rust
use std::time::Instant;

const N: usize = 3_000;

fn main() {
    let grid: Vec<u32> = (0..N * N).map(|i| (i % 97) as u32).collect();   // row-major, like ndarray and NumPy

    let start = Instant::now();
    let mut by_rows = 0u64;
    for r in 0..N {
        for c in 0..N {
            by_rows += grid[r * N + c] as u64;      // neighbours in memory: one cache line serves 16 values
        }
    }
    let rows = start.elapsed();

    let start = Instant::now();
    let mut by_columns = 0u64;
    for c in 0..N {
        for r in 0..N {
            by_columns += grid[r * N + c] as u64;   // 12 KB apart: almost every read misses the cache
        }
    }
    let columns = start.elapsed();

    println!("rows: {rows:?}, columns: {columns:?}, same sum: {}", by_rows == by_columns);
}
```

Same numbers, same additions, different order. For a 4,000 × 4,000 grid in a release build, the row-wise loop took 1.6 ms and the column-wise loop 55 ms on the lesson's laptop: 35 times slower. (In the debug build above, the gap is smaller, because the unoptimised loop is slow for other reasons too.)

The same idea at the level of types:

- **Struct of arrays.** A `Vec<Train>` where each `Train` holds 20 fields, scanned for one field, drags all 20 through the cache. Keeping hot fields in their own `Vec`s (`delays: Vec<u32>`, `stations: Vec<u16>`) means every byte loaded is used. Columnar formats (Arrow, Polars) are this idea at scale.
- **Smaller types.** `u32` instead of `u64` where the range allows, `f32` where precision allows, an index (`u32`) instead of a `String` or a pointer: twice as many values per cache line.
- **Fewer pointers to chase.** `Vec<Box<T>>` and linked structures scatter values around the heap; `Vec<T>` keeps them together.

```rust
use std::mem::size_of;
use std::num::NonZeroU32;

#[allow(dead_code)]
struct PingLoose {
    timestamp: u64,          // seconds since 1970
    station: String,         // "PAD"
    train: String,           // "1F23"
    delay_s: Option<u32>,
}

#[allow(dead_code)]
struct PingCompact {
    seconds_since_2027: u32, // good until 2163
    station: u16,            // index into a table of station names
    train: [u8; 4],          // the headcode's four ASCII characters
    delay_s: Option<u16>,    // up to 18 hours late, which is plenty
}

fn main() {
    println!("PingLoose:   {} bytes, plus two heap allocations", size_of::<PingLoose>());
    println!("PingCompact: {} bytes, no heap", size_of::<PingCompact>());
    println!("Option<u32>: {} bytes, Option<NonZeroU32>: {} bytes", size_of::<Option<u32>>(), size_of::<Option<NonZeroU32>>());
    println!("Option<Box<u8>>: {} bytes, Option<&str>: {} bytes", size_of::<Option<Box<u8>>>(), size_of::<Option<&str>>());
}
```

`Option<NonZeroU32>` costs nothing extra because Rust uses the forbidden zero to mean `None` (a **niche**); references and `Box` get the same treatment from their forbidden null. It suits ids that start at 1, like database keys, but not delays: a train exactly on time has a delay of zero. Rust already reorders struct fields to minimise padding, so reordering by hand rarely helps; choosing smaller types does.

## Vectorisation and SIMD

Modern CPUs have **SIMD** instructions (single instruction, multiple data) that add or multiply 2, 4 or 8 numbers at once. The compiler uses them automatically (**auto-vectorisation**) when it can prove it's safe. Integer sums vectorise easily. Floating-point sums usually don't: float addition isn't associative (`(a + b) + c` can differ from `a + (b + c)` in the last bits), and the compiler won't change your answer to go faster.

You can give it permission by writing the reordering yourself, with several independent accumulators:

```rust
fn sum_squares_plain(values: &[f64]) -> f64 {
    let mut total = 0.0;
    for v in values {
        total += v * v;                  // each addition waits for the previous one
    }
    total
}

fn sum_squares_chunked(values: &[f64]) -> f64 {
    let mut acc = [0.0f64; 8];           // eight independent running sums
    let chunks = values.chunks_exact(8);
    let rest = chunks.remainder();
    for chunk in chunks {
        for i in 0..8 {
            acc[i] += chunk[i] * chunk[i];
        }
    }
    acc.iter().sum::<f64>() + rest.iter().map(|v| v * v).sum::<f64>()
}

fn main() {
    let values: Vec<f64> = (0..1_000_003u64).map(|i| ((i * 7919) % 1000) as f64 / 1000.0).collect();
    let a = sum_squares_plain(&values);
    let b = sum_squares_chunked(&values);
    println!("plain {a:.6}, chunked {b:.6}, relative difference {:.1e}", ((a - b) / a).abs());
}
```

The answers differ only in the last digits, as expected when additions happen in another order. For a million `f64`s in a release build on the lesson's laptop, the plain loop took 1.13 ms and the chunked one 0.15 ms; NumPy's `np.dot` on the same machine took 0.19 ms. In the **debug** build, the chunked version was *slower* (10 ms against 4 ms): another reason never to judge optimisations in debug mode. `chunks_exact` helps because the compiler knows every chunk has exactly 8 elements, so it drops the bounds checks.

When auto-vectorisation isn't enough:

- **`-C target-cpu=native`** (`RUSTFLAGS="-C target-cpu=native" cargo build --release`) lets the compiler use every instruction your CPU has (AVX2, AVX-512). The binary may then crash on older CPUs, so use it for programs that run where they're built.
- **`std::arch`** gives the CPU's intrinsics directly (`_mm256_fmadd_pd` and friends). They're `unsafe`, platform-specific, and need run-time checks such as `is_x86_feature_detected!("avx2")`.
- **`std::simd`** (portable SIMD) is still nightly-only; crates such as `wide` and `pulp` offer portable SIMD on stable.

Most of the time, the right answer is a library that has done this already: ndarray with a BLAS backend, Polars, or `faer` for linear algebra.

## Release profiles and LTO

`Cargo.toml` profiles control how the compiler optimises:

```toml
[profile.release]
opt-level = 3            # the default for release
lto = "fat"              # link-time optimisation across all crates: slower builds, often faster code
codegen-units = 1        # optimise the crate as one unit: slower builds, a little faster code
panic = "abort"          # no unwinding: smaller binaries, but catch_unwind no longer works
debug = "line-tables-only"

[profile.dev.package."*"]
opt-level = 2            # optimise dependencies even in debug builds: faster tests, same debugging of your code
```

- **LTO** lets the optimiser inline across crate boundaries. `lto = "thin"` gets much of the benefit with shorter builds. Gains vary a lot between programs, from nothing to worthwhile; measure.
- **`panic = "abort"`** is common for command-line tools and firmware. Don't use it in a server that relies on catching panics per request or per task.
- **`opt-level = "s"` or `"z"`** optimise for size: useful for WebAssembly and microcontrollers (Phase 13).
- **Profile-guided optimisation** (PGO, via `cargo-pgo`) builds once with instrumentation, runs a typical workload, and rebuilds using what it learnt. The Rust compiler itself is built this way.
- **Overflow checks** are off in release builds, so `+` wraps silently. Add `overflow-checks = true` to `[profile.release]` if wrapping would be a bug rather than a crash; the cost is usually small.

## Worked case, continued: the nightly job

The train operator's fix, in order of the gain each step gave:

1. **Measure**: a criterion benchmark on 100,000 representative lines, and `samply` on the full job. Allocation dominated the profile.
2. **Stop allocating per line**: borrowed `&str` fields and a buffer reused across lines. This was the change from v1 to v2 above.
3. **Intern station codes** to `u16` ids at the start, so the per-station totals became a `Vec<u64>` indexed by id instead of a `HashMap` with string keys: no hashing in the inner loop.
4. **Parallelise**: the input is split into byte ranges at line boundaries and processed with rayon ([Locks, atomics and worker pools](/learn/professional-rust/locks-atomics-and-worker-pools)), each thread with its own totals, merged at the end.
5. **Check the result**: a test asserting the new totals equal the old ones on a recorded day of data, and an allocation-count test asserting the inner loop allocates nothing.

Steps 2 and 3 are in the exercises. The lesson's last point is the one that mattered most: step 5 stops the next person from undoing the work without noticing.

## Common mistakes

- **Timing debug builds**, or timing once.
- **Optimising without a profile**: guessing the hot spot is usually wrong.
- **Micro-optimising arithmetic** while the program spends its time allocating, hashing strings, or waiting on I/O.
- **`clone()` and `to_string()` in hot loops** to satisfy the borrow checker.
- **`collect()` into a `Vec` just to iterate it once.** Chain the iterator instead.
- **`HashMap<String, _>` keyed by a handful of known values.** An index into a `Vec`, or a `match`, is far cheaper.
- **Unbuffered I/O**: writing a file line by line through `File` makes one system call per write. Wrap it in `BufWriter`, and lock `stdout` once for many writes.
- **Believing a 2% improvement** measured once on a laptop.

## How it's done at work

Performance work at a company starts with a target ("the nightly job finishes by 03:00", "p99 under 50 ms") and a measurement of how far off you are, not with code changes. Teams keep criterion benchmarks for hot paths in the repository and run them in CI against the main branch (tools such as `cargo-codspeed` or `bencher` track them over time), so regressions are caught in review. Profiles from production (continuous profilers such as Parca or Pyroscope) show what real traffic does.

What reviewers look for in performance changes: a benchmark or profile showing the problem, numbers before and after from a release build, a test proving the behaviour didn't change, and a justification for any `unsafe` (with a `// SAFETY:` comment, as in [Unsafe Rust and FFI](/learn/professional-rust/unsafe-and-ffi)). Clarity is still the default: optimise the 5% of code that the profile points at, and leave the rest readable.

## Practice

The exercises use the same counting allocator as the worked case. It's already in the starter code; leave it as it is.

:::exercise prust-perf-zero-alloc A parser that doesn't allocate
Write `total_delay(input: &str) -> Result<u64, LineError>`. Each non-blank line is `timestamp,station,train,delay_seconds`; return the sum of the delays.

- skip blank lines (including lines of only spaces);
- a line that doesn't have exactly four fields, or whose delay isn't a whole number, is `Err(LineError { line })`, where `line` is the 1-based line number;
- spaces around the delay are allowed.

The tests count allocations: parsing 10,000 lines must make **none**. That rules out `to_string`, `format!`, `collect::<Vec<_>>()` and friends. (`LineError` holds only a number, so even the error path doesn't allocate.)

@@starter
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

struct Counting;

thread_local! {
    static ALLOCATIONS: Cell<usize> = const { Cell::new(0) };
}

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

#[global_allocator]
static GLOBAL: Counting = Counting;

fn counting<T>(f: impl FnOnce() -> T) -> (T, usize) {
    let before = ALLOCATIONS.with(|n| n.get());
    let result = f();
    (result, ALLOCATIONS.with(|n| n.get()) - before)
}

#[derive(Debug, PartialEq)]
struct LineError {
    line: usize,
}

fn total_delay(input: &str) -> Result<u64, LineError> {
    todo!()
}

@@solution
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

struct Counting;

thread_local! {
    static ALLOCATIONS: Cell<usize> = const { Cell::new(0) };
}

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

#[global_allocator]
static GLOBAL: Counting = Counting;

fn counting<T>(f: impl FnOnce() -> T) -> (T, usize) {
    let before = ALLOCATIONS.with(|n| n.get());
    let result = f();
    (result, ALLOCATIONS.with(|n| n.get()) - before)
}

#[derive(Debug, PartialEq)]
struct LineError {
    line: usize,
}

fn total_delay(input: &str) -> Result<u64, LineError> {
    let mut total = 0;
    for (i, line) in input.lines().enumerate() {
        if line.trim().is_empty() {
            continue;
        }
        let error = LineError { line: i + 1 };
        let mut fields = line.split(',');
        let delay = match (fields.next(), fields.next(), fields.next(), fields.next(), fields.next()) {
            (Some(_), Some(_), Some(_), Some(delay), None) => delay,
            _ => return Err(error),
        };
        total += delay.trim().parse::<u64>().map_err(|_| error)?;
    }
    Ok(total)
}

@@tests
fn day(lines: usize) -> String {
    (0..lines).map(|i| format!("2027-01-04T07:{:02}:{:02},PAD,1F{:02},{}\n", (i / 60) % 60, i % 60, i % 97, i % 600)).collect()
}

/// Sums the delays, skipping blank lines and allowing spaces
#[test]
fn sums() {
    let input = "2027-01-04T07:00:00,PAD,1F23,120\n\n   \n2027-01-04T07:00:05,RDG,2C11, 45 \n";
    assert_eq!(total_delay(input), Ok(165));
    assert_eq!(total_delay(""), Ok(0));
}

/// Reports the 1-based line number of a bad line
#[test]
fn errors() {
    assert_eq!(total_delay("a,b,c,10\na,b,c\n"), Err(LineError { line: 2 }));
    assert_eq!(total_delay("a,b,c,10\n\na,b,c,10,extra\n"), Err(LineError { line: 3 }));
    assert_eq!(total_delay("a,b,c,ten"), Err(LineError { line: 1 }));
    assert_eq!(total_delay("a,b,c,-5"), Err(LineError { line: 1 }));
}

/// 10,000 lines without a single allocation
#[test]
fn no_allocations() {
    let input = day(10_000);
    let expected: u64 = (0..10_000u64).map(|i| i % 600).sum();
    let (result, allocations) = counting(|| total_delay(&input));
    assert_eq!(result, Ok(expected));
    assert_eq!(allocations, 0, "total_delay allocated {allocations} times");
}

@@hint
`input.lines().enumerate()` gives `(index, &str)` without allocating. Pull fields with `line.split(',')` and `next()` five times: you want four `Some`s and then `None`.

@@hint
`delay.trim().parse::<u64>()` works on a borrowed slice. Turn its error into yours with `.map_err(|_| error)?`.
:::

:::exercise prust-perf-capacity A report in one allocation
The job ends by writing a report, one line per station: `PAD 4520\n`. Write `render(totals: &[(&str, u64)]) -> String` that builds it with **exactly one** allocation: work out the final length first, create the `String` with that capacity, then fill it without it ever growing.

For the length of a number, `n.checked_ilog10().map_or(1, |d| d as usize + 1)` counts its decimal digits (0 has one). An empty slice returns an empty `String`, which doesn't allocate at all.

@@starter
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;
use std::fmt::Write;

struct Counting;

thread_local! {
    static ALLOCATIONS: Cell<usize> = const { Cell::new(0) };
}

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

#[global_allocator]
static GLOBAL: Counting = Counting;

fn counting<T>(f: impl FnOnce() -> T) -> (T, usize) {
    let before = ALLOCATIONS.with(|n| n.get());
    let result = f();
    (result, ALLOCATIONS.with(|n| n.get()) - before)
}

fn render(totals: &[(&str, u64)]) -> String {
    let mut out = String::new();
    for (station, total) in totals {
        out += &format!("{station} {total}\n");
    }
    out
}

@@solution
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;
use std::fmt::Write;

struct Counting;

thread_local! {
    static ALLOCATIONS: Cell<usize> = const { Cell::new(0) };
}

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

#[global_allocator]
static GLOBAL: Counting = Counting;

fn counting<T>(f: impl FnOnce() -> T) -> (T, usize) {
    let before = ALLOCATIONS.with(|n| n.get());
    let result = f();
    (result, ALLOCATIONS.with(|n| n.get()) - before)
}

fn digits(n: u64) -> usize {
    n.checked_ilog10().map_or(1, |d| d as usize + 1)
}

fn render(totals: &[(&str, u64)]) -> String {
    let length: usize = totals.iter().map(|(station, total)| station.len() + 1 + digits(*total) + 1).sum();
    let mut out = String::with_capacity(length);
    for (station, total) in totals {
        writeln!(out, "{station} {total}").expect("writing to a String can't fail");
    }
    out
}

@@tests
/// Renders one line per station
#[test]
fn renders() {
    assert_eq!(render(&[("PAD", 4520), ("RDG", 0), ("SWI", 1_000_000)]), "PAD 4520\nRDG 0\nSWI 1000000\n");
    assert_eq!(render(&[]), "");
}

/// Exactly one allocation, however many stations
#[test]
fn one_allocation() {
    let names: Vec<String> = (0..2_000).map(|i| format!("ST{i}")).collect();
    let totals: Vec<(&str, u64)> = names.iter().enumerate().map(|(i, n)| (n.as_str(), (i as u64).pow(3))).collect();
    let expected: String = totals.iter().map(|(n, t)| format!("{n} {t}\n")).collect();
    let (out, allocations) = counting(|| render(&totals));
    assert_eq!(out, expected);
    assert_eq!(allocations, 1, "render allocated {allocations} times");
    assert_eq!(out.capacity(), out.len(), "the capacity should be exactly the length");
}

/// Large numbers and u64::MAX are measured correctly
#[test]
fn big_numbers() {
    let (out, allocations) = counting(|| render(&[("BTH", u64::MAX), ("DID", 9), ("OXF", 10)]));
    assert_eq!(out, format!("BTH {}\nDID 9\nOXF 10\n", u64::MAX));
    assert_eq!(allocations, 1);
}

/// Nothing to render, nothing allocated
#[test]
fn empty_is_free() {
    assert_eq!(counting(|| render(&[])).1, 0);
}

@@hint
Each line is the station's length, plus 1 for the space, plus the number of digits, plus 1 for the newline. Sum that over all stations and pass it to `String::with_capacity`.

@@hint
`writeln!(out, "{station} {total}")` writes straight into the `String` (thanks to `std::fmt::Write`) without creating a temporary `String` the way `format!` does.
:::

:::exercise prust-perf-interner Intern the station codes
Replace string keys in the hot loop with small integer ids. Write an `Interner`:

- `intern(&mut self, name: &str) -> u16`: the id of `name`, giving new names the next id (0, 1, 2...). It may allocate when it sees a **new** name, but looking up a known name must not allocate;
- `name(&self, id: u16) -> &str`.

Then write `delays_by_station(input: &str) -> (Interner, Vec<u64>)`: for each `timestamp,station,train,delay` line, add the delay to `totals[id]` (grow the `Vec` when a new station appears). Skip lines that don't parse.

`HashMap<String, u16>::get` accepts a `&str` (through the `Borrow` trait), which is how you look up without allocating.

@@starter
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;
use std::collections::HashMap;

struct Counting;

thread_local! {
    static ALLOCATIONS: Cell<usize> = const { Cell::new(0) };
}

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

#[global_allocator]
static GLOBAL: Counting = Counting;

fn counting<T>(f: impl FnOnce() -> T) -> (T, usize) {
    let before = ALLOCATIONS.with(|n| n.get());
    let result = f();
    (result, ALLOCATIONS.with(|n| n.get()) - before)
}

#[derive(Default)]
struct Interner {
    ids: HashMap<String, u16>,
    names: Vec<String>,
}

impl Interner {
    fn intern(&mut self, name: &str) -> u16 {
        todo!()
    }

    fn name(&self, id: u16) -> &str {
        todo!()
    }
}

fn delays_by_station(input: &str) -> (Interner, Vec<u64>) {
    todo!()
}

@@solution
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;
use std::collections::HashMap;

struct Counting;

thread_local! {
    static ALLOCATIONS: Cell<usize> = const { Cell::new(0) };
}

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let _ = ALLOCATIONS.try_with(|n| n.set(n.get() + 1));
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

#[global_allocator]
static GLOBAL: Counting = Counting;

fn counting<T>(f: impl FnOnce() -> T) -> (T, usize) {
    let before = ALLOCATIONS.with(|n| n.get());
    let result = f();
    (result, ALLOCATIONS.with(|n| n.get()) - before)
}

#[derive(Default)]
struct Interner {
    ids: HashMap<String, u16>,
    names: Vec<String>,
}

impl Interner {
    fn intern(&mut self, name: &str) -> u16 {
        if let Some(&id) = self.ids.get(name) {
            return id;
        }
        let id = u16::try_from(self.names.len()).expect("more than 65,536 stations");
        self.names.push(name.to_string());
        self.ids.insert(name.to_string(), id);
        id
    }

    fn name(&self, id: u16) -> &str {
        &self.names[id as usize]
    }
}

fn delays_by_station(input: &str) -> (Interner, Vec<u64>) {
    let mut interner = Interner::default();
    let mut totals: Vec<u64> = Vec::new();
    for line in input.lines() {
        let mut fields = line.split(',');
        let (Some(_), Some(station), Some(_), Some(delay), None) =
            (fields.next(), fields.next(), fields.next(), fields.next(), fields.next())
        else {
            continue;
        };
        let Ok(delay) = delay.trim().parse::<u64>() else {
            continue;
        };
        let id = interner.intern(station) as usize;
        if id >= totals.len() {
            totals.resize(id + 1, 0);
        }
        totals[id] += delay;
    }
    (interner, totals)
}

@@tests
fn day(lines: usize) -> String {
    let stations = ["PAD", "RDG", "SWI"];
    (0..lines).map(|i| format!("2027-01-04T07:00:{:02},{},1F01,{}\n", i % 60, stations[i % 3], i % 10)).collect()
}

/// Ids are given in order of first appearance and are stable
#[test]
fn ids() {
    let mut i = Interner::default();
    assert_eq!((i.intern("PAD"), i.intern("RDG"), i.intern("PAD"), i.intern("SWI")), (0, 1, 0, 2));
    assert_eq!((i.name(0), i.name(1), i.name(2)), ("PAD", "RDG", "SWI"));
}

/// Looking up a known name doesn't allocate
#[test]
fn known_names_are_free() {
    let mut i = Interner::default();
    i.intern("PAD");
    i.intern("RDG");
    let (_, allocations) = counting(|| {
        for _ in 0..10_000 {
            i.intern("PAD");
            i.intern("RDG");
        }
    });
    assert_eq!(allocations, 0, "intern allocated {allocations} times for names it already knew");
}

/// Totals per station, skipping bad lines
#[test]
fn totals() {
    let input = "t,PAD,1F01,10\nt,RDG,1F02,5\nbad line\nt,PAD,1F03,x\nt,PAD,1F04,7\nt,BTH,1F05,1\n";
    let (interner, totals) = delays_by_station(input);
    assert_eq!(totals, vec![17, 5, 1]);
    assert_eq!(interner.name(2), "BTH");
}

/// 30,000 lines over three stations allocate only a handful of times
#[test]
fn few_allocations() {
    let input = day(30_000);
    let ((interner, totals), allocations) = counting(|| delays_by_station(&input));
    assert_eq!(totals.len(), 3);
    assert_eq!(totals.iter().sum::<u64>(), (0..30_000u64).map(|i| i % 10).sum::<u64>());
    assert_eq!(interner.name(1), "RDG");
    assert!(allocations <= 20, "{allocations} allocations: something allocates per line");
}

@@hint
In `intern`, try `self.ids.get(name)` first and return the id if it's there. Only for a new name do you call `to_string()` (twice: one copy for the map, one for `names`).

@@hint
In `delays_by_station`, after interning, grow the totals with `totals.resize(id + 1, 0)` when `id >= totals.len()`, then `totals[id] += delay`.
:::

:::quiz prust-perf-check Quick check
? A colleague says the Rust port is slower than the Python original. What do you check first?
- [ ] Whether to use unsafe
- [x] Whether it was built and timed with `--release`
- [ ] Whether the CPU supports AVX-512
> Debug builds skip optimisation and can be many times slower; never compare their timings.

? The flame graph's widest boxes near the top are `malloc`, `free` and `finish_grow`. What's the likely fix?
- [ ] Faster arithmetic
- [x] Allocate less in the hot loop: borrow slices, reuse buffers, size collections once
- [ ] More threads
> The profile says the time goes on allocating, not computing.

? Why might the compiler not vectorise `for v in values { total += v * v }` on f64?
- [ ] f64 has no SIMD instructions
- [x] Vectorising would change the order of additions, which changes the floating-point result
- [ ] The loop is too short
> Independent accumulators make the reordering explicit, which allows SIMD.

? A server uses `catch_unwind` to turn a panicking request into a 500. Someone adds `panic = "abort"` to the release profile for a smaller binary. What happens?
- [ ] Nothing changes
- [x] A panic in one request now kills the whole process
- [ ] Panics become errors automatically
> With abort, there is no unwinding to catch.

? Your benchmark shows a 3% improvement from one run on your laptop. What should you conclude?
- [ ] Merge it: 3% is free speed
- [x] Nothing yet: rerun, check the spread, and confirm with a profile or in CI
- [ ] Rust benchmarks are unreliable
> Laptop noise is often larger than a few per cent; criterion's confidence intervals tell you whether the change is real.
:::

## What's next

You can now make a Rust program fast and prove it stayed correct. [Shipping Rust](/learn/professional-rust/shipping-rust) covers getting it to users: workspaces, features, versions, CI, cross-compilation, releases and supply-chain checks.
