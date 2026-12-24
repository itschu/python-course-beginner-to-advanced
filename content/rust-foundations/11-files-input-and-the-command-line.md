---
title: Files, input and the command line
summary: Read and write files with std::fs and buffered readers, take arguments and standard input, report errors with exit codes, and test it all in memory.
minutes: 75
kind: lesson
language: rust
---

Every program so far has worked on values written into its own code. Real tools read from the outside world. Here's a typical request from an operations team:

> Our payment service writes a log of a few gigabytes a day. Every morning we want a count of `ERROR` lines per service. It has to run from a scheduled job, so it must read a file *or* a pipe, print the summary to standard output, and **exit with a failure code** if anything goes wrong, so the job's alerting notices.

In Python you'd reach for `sys.argv`, `open()` and `sys.exit(1)`. This lesson covers the Rust versions of all three, and one design habit that makes command-line tools easy to test: **write the logic against "something to read from" and "something to write to", never against a particular file.**

## Reading and writing a whole file

`std::fs` has one-call functions for small files. Both return a `Result`, because files can be missing, unreadable or full of invalid bytes:

```rust
use std::fs;
use std::io;

fn main() -> io::Result<()> {
    let path = std::env::temp_dir().join("stock.csv");
    fs::write(&path, "sku,quantity\nSKU-1001,40\nSKU-2002,7\n")?;   // create or overwrite

    let text = fs::read_to_string(&path)?;      // the whole file as one String
    for line in text.lines().skip(1) {          // skip the header
        println!("{line}");
    }
    println!("{} bytes", fs::metadata(&path)?.len());
    fs::remove_file(&path)?;
    Ok(())
}
```

`io::Result<T>` is shorthand for `Result<T, std::io::Error>`, the error type of everything in `std::fs` and `std::io`. Because `main` returns it, `?` works there. (The Rust Playground lets programs write to the temporary directory, which is how this cell runs on the site.)

What does a failure look like? Ask for a file that isn't there:

```rust
use std::fs;
use std::io::ErrorKind;

fn main() {
    match fs::read_to_string("/no/such/folder/stock.csv") {
        Ok(text) => println!("read {} bytes", text.len()),
        Err(e) => {
            println!("error: {e}");
            println!("kind: {:?}", e.kind());
            if e.kind() == ErrorKind::NotFound {
                println!("(we could create a default file here)");
            }
        }
    }
}
```

Two things to notice. `e.kind()` lets you react to particular failures, like `NotFound` or `PermissionDenied`. And the message (`No such file or directory (os error 2)` on Linux and macOS) **doesn't mention the file**. Python's `FileNotFoundError` includes the path; Rust's `io::Error` doesn't. A tool that prints only that message leaves the user guessing which of its files is missing, so you'll add the path yourself later in this lesson.

`fs::read_to_string` also fails, with `ErrorKind::InvalidData`, if the file isn't valid UTF-8. For binary files, use `fs::read`, which returns the raw bytes as a `Vec<u8>`.

## Paths

File names are `Path` (borrowed, like `&str`) and `PathBuf` (owned, like `String`). They exist because file names aren't always valid UTF-8 on every operating system, and because they know about separators, extensions and parent folders:

```rust
use std::path::{Path, PathBuf};

fn main() {
    let data = Path::new("data");
    let file: PathBuf = data.join("2026-03").join("stock.csv");   // the right separator for the OS
    println!("{}", file.display());
    println!("{:?}", file.extension());      // Some("csv")
    println!("{:?}", file.file_stem());      // Some("stock")
    println!("{:?}", file.parent());         // Some("data/2026-03")

    let backup = file.with_extension("csv.bak");
    println!("{}", backup.display());
}
```

`display()` is how you print a path in messages. Functions that only need to look at a path take `&Path` (or `impl AsRef<Path>`, which also accepts `&str` and `String`, which is what `fs::write` does). Use `join`, never string concatenation with `"/"`: Windows paths use `\`.

## Reading line by line

`fs::read_to_string` loads the entire file into memory. For a log of several gigabytes that's several gigabytes of RAM. Instead, open the file and read it **one line at a time** through a `BufReader`:

```rust
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader};

fn main() -> io::Result<()> {
    let path = std::env::temp_dir().join("app.log");
    fs::write(&path, "10:00 INFO started\n10:01 ERROR payments timeout\n10:02 INFO ok\n")?;

    let reader = BufReader::new(File::open(&path)?);
    for (number, line) in reader.lines().enumerate() {
        let line = line?;                 // each line can fail on its own
        if line.contains("ERROR") {
            println!("line {}: {line}", number + 1);
        }
    }
    fs::remove_file(&path)?;
    Ok(())
}
```

A `BufReader` asks the operating system for a big block (8 KB by default) at a time and hands you lines from it, so a file of any size uses the same small amount of memory. `lines()` removes the line ending, whether it's `\n` or Windows' `\r\n`. Each item is an `io::Result<String>`, because the disk could fail, or a line could contain invalid UTF-8, in the middle of the file.

`BufRead` is the **trait** that provides `lines()`. Anything that implements it can be read line by line, and that's the key to the rest of the lesson.

## Writing, with buffering

Writing works the same way in reverse. The `Write` trait provides `write_all` and the `writeln!` macro (which works like `println!`, but takes a destination and returns a `Result`):

```rust
use std::fs::{self, File};
use std::io::{self, BufWriter, Write};

fn main() -> io::Result<()> {
    let path = std::env::temp_dir().join("report.txt");
    let mut out = BufWriter::new(File::create(&path)?);     // create or truncate
    for hour in 0..3 {
        writeln!(out, "{hour:02}:00 all systems normal")?;
    }
    out.flush()?;           // push the last block to disk, and see any error

    print!("{}", fs::read_to_string(&path)?);
    fs::remove_file(&path)?;
    Ok(())
}
```

Without the `BufWriter`, every `writeln!` would be a separate request to the operating system, which is slow for millions of lines. The buffer collects them and writes in big blocks. A `BufWriter` flushes itself when it's dropped, but it has to **ignore any error** at that point, because there's nobody to report it to. Call `flush()` yourself at the end so a full disk becomes an error you see.

## The design that makes it testable

Here's the habit that matters most. Don't write `fn count_errors(path: &str)`. Write a function that reads from **any** `BufRead` and writes to **any** `Write`:

```rust
use std::io::{self, BufRead, Write};

fn count_errors(input: impl BufRead, out: &mut impl Write) -> io::Result<usize> {
    let mut count = 0;
    for line in input.lines() {
        let line = line?;
        if line.contains("ERROR") {
            count += 1;
            writeln!(out, "{line}")?;
        }
    }
    Ok(count)
}

fn main() -> io::Result<()> {
    // A byte slice is a BufRead, and a Vec<u8> is a Write: no files needed.
    let log = "10:00 INFO up\n10:01 ERROR db timeout\n10:02 ERROR db timeout\n";
    let mut captured: Vec<u8> = Vec::new();
    let n = count_errors(log.as_bytes(), &mut captured)?;
    println!("{n} errors");
    println!("captured {:?}", String::from_utf8(captured).unwrap());

    // The same function, writing to the real standard output.
    let n = count_errors(io::Cursor::new("09:59 ERROR disk full\n"), &mut io::stdout())?;
    println!("{n} more");
    Ok(())
}
```

| Reads (`BufRead`) | Writes (`Write`) |
| --- | --- |
| `BufReader<File>`: a file | `BufWriter<File>`: a file |
| `io::stdin().lock()`: standard input | `io::stdout()` or `io::stdout().lock()`: standard output |
| `&[u8]`, e.g. `"text".as_bytes()`: bytes in memory | `Vec<u8>`: bytes in memory |
| `io::Cursor::new(...)`: bytes or text in memory | `io::stderr()`: standard error |

The real program passes a file or standard input; the tests pass a string. The logic is the same code either way, so it can be tested in microseconds with no temporary files. This is the same idea as the fake sensors in Phase 11 and the in-memory test client in the Python backend phase.

## Standard input and pipelines

Command-line tools are often joined together with pipes, so a tool that reads standard input when no file is given fits straight in:

```bash
cat app.log | errsum              # read the pipe
errsum app.log                    # read the file
zcat app.log.gz | errsum > summary.txt 2> problems.txt   # results and errors go to different files
```

In Rust, `io::stdin().lock()` gives you a `BufRead` over standard input, so it plugs into the same function as a file. On the Rust Playground standard input is always empty, so the cells on this site use files and strings instead.

## Arguments, standard error and exit codes

`std::env::args()` yields the command-line arguments as `String`s. The first is the program's own name, exactly like Python's `sys.argv`:

```rust
fn main() {
    let args: Vec<String> = std::env::args().collect();
    println!("{} argument(s): {args:?}", args.len());
    match args.get(1) {
        Some(path) => println!("would read {path}"),
        None => println!("no file given: would read standard input"),
    }
}
```

On the Playground there are never extra arguments, so this always takes the `None` branch. That's another reason to keep argument handling in its own function that takes a `&[String]`: tests can pass any list they like.

Two more conventions every command-line tool should follow:

- **Results go to standard output, problems to standard error.** `println!` writes to stdout and `eprintln!` to stderr. When someone runs `errsum app.log > summary.txt`, the summary goes into the file and the error messages still appear on screen, instead of being hidden inside the summary.
- **The exit code says whether it worked.** 0 means success and anything else means failure. Scheduled jobs, CI pipelines and shell scripts (`errsum app.log && send-report`) only look at that number. By convention 1 is a general failure and 2 is "you called me wrong".

`main` can return `std::process::ExitCode` to choose the code:

```rust expect-error
use std::process::ExitCode;

fn main() -> ExitCode {
    let threshold: Result<u32, _> = "fifty".parse::<u32>();
    match threshold {
        Ok(t) => {
            println!("threshold {t}");
            ExitCode::SUCCESS
        }
        Err(e) => {
            eprintln!("errsum: --threshold must be a whole number ({e})");
            ExitCode::from(2)
        }
    }
}
```

This cell deliberately fails: the site shows the message from standard error and the run is marked as failed, exactly as a scheduled job would see it. Change `"fifty"` to `"50"` and it succeeds.

:::warning Two ways to exit badly
- **`std::process::exit(1)` skips all clean-up**: no destructors run, so a `BufWriter` that hasn't been flushed loses its last block of output. Return an `ExitCode` from `main` instead, or flush first.
- **`fn main() -> Result<(), E>` prints the error with `{:?}`**, the Debug format, as `Error: Io { path: ..., source: Os { code: 2, kind: NotFound, ... } }`. That's fine for a quick script and ugly for a tool other people use. The pattern below prints a proper message.
:::

## Worked example: an error summary tool

Here's the tool the operations team asked for, put together the way production command-line tools usually are:

- `summarise` holds the logic and works on any `BufRead` and `Write`.
- `run` turns the arguments into a reader and a writer, and returns a `Result`.
- `main` is tiny: it calls `run`, prints any error to stderr, and picks the exit code.
- A `CliError` enum says what went wrong, and adds the file name that `io::Error` leaves out.

```rust
use std::collections::BTreeMap;
use std::error::Error;
use std::fmt;
use std::fs::File;
use std::io::{self, BufRead, BufReader, BufWriter, Write};
use std::path::PathBuf;
use std::process::ExitCode;

#[derive(Debug)]
enum CliError {
    Usage(String),
    Io { path: Option<PathBuf>, source: io::Error },
}

impl fmt::Display for CliError {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        match self {
            CliError::Usage(msg) => write!(f, "{msg}\nusage: errsum [FILE]"),
            CliError::Io { path: Some(path), source } => write!(f, "{}: {source}", path.display()),
            CliError::Io { path: None, source } => write!(f, "{source}"),
        }
    }
}

impl Error for CliError {}

// Lets `?` turn any io::Error into a CliError (without a path).
impl From<io::Error> for CliError {
    fn from(source: io::Error) -> Self {
        CliError::Io { path: None, source }
    }
}

/// Counts ERROR lines per service. Lines look like:
/// 2026-03-02T10:15:01Z ERROR payments timeout talking to the bank
fn summarise(input: impl BufRead, out: &mut impl Write) -> Result<u32, CliError> {
    let mut per_service: BTreeMap<String, u32> = BTreeMap::new();   // sorted output
    let mut total = 0;
    for line in input.lines() {
        let line = line?;
        let mut words = line.split_whitespace();
        let (Some(_time), Some("ERROR"), Some(service)) = (words.next(), words.next(), words.next()) else {
            continue;                       // not an error line, or too short
        };
        *per_service.entry(service.to_string()).or_insert(0) += 1;
        total += 1;
    }
    for (service, count) in &per_service {
        writeln!(out, "{service:<10} {count:>4}")?;
    }
    Ok(total)
}

fn run(args: &[String]) -> Result<u32, CliError> {
    let mut out = BufWriter::new(io::stdout().lock());
    let total = match args {
        [_program] => summarise(io::stdin().lock(), &mut out)?,
        [_program, path] => {
            let path = PathBuf::from(path);
            let file = File::open(&path).map_err(|source| CliError::Io { path: Some(path.clone()), source })?;
            summarise(BufReader::new(file), &mut out)?
        }
        _ => return Err(CliError::Usage("expected at most one file".to_string())),
    };
    out.flush()?;
    Ok(total)
}

/// Reports the outcome on stderr and chooses the exit code: 0 ok, 1 failed, 2 usage.
fn report(result: Result<u32, CliError>) -> u8 {
    match result {
        Ok(total) => {
            eprintln!("{total} errors");
            0
        }
        Err(e @ CliError::Usage(_)) => {
            eprintln!("errsum: {e}");
            2
        }
        Err(e) => {
            eprintln!("errsum: {e}");
            1
        }
    }
}

fn main() -> ExitCode {
    // A real main is one line:
    //     ExitCode::from(report(run(&std::env::args().collect::<Vec<_>>())))
    // Here we write a log file and call run with the arguments a user might type.
    let log = std::env::temp_dir().join("payments.log");
    let lines = "2026-03-02T10:15:01Z ERROR payments timeout talking to the bank\n\
                 2026-03-02T10:15:02Z INFO checkout order 1182 placed\n\
                 2026-03-02T10:16:40Z ERROR email bounce from mail server\n\
                 2026-03-02T10:17:03Z ERROR payments card declined by issuer\n";
    if let Err(e) = std::fs::write(&log, lines) {
        eprintln!("couldn't create the example log: {e}");
        return ExitCode::FAILURE;
    }

    let good = vec!["errsum".to_string(), log.display().to_string()];
    let missing = vec!["errsum".to_string(), "/var/log/nope.log".to_string()];
    let too_many = vec!["errsum".to_string(), "a.log".to_string(), "b.log".to_string()];
    for args in [good, missing, too_many] {
        println!("--- errsum {}", args[1..].join(" "));
        let code = report(run(&args));
        println!("exit code: {code}");
    }
    let _ = std::fs::remove_file(&log);
    ExitCode::SUCCESS
}
```

Run it and compare standard output with standard error. The summary lines and the exit codes are on stdout; the counts and the two error messages are on stderr. The missing file's message now says *which* file: `/var/log/nope.log: No such file or directory (os error 2)`.

A few details worth copying:

- `let (Some(_time), Some("ERROR"), Some(service)) = (...) else { continue; };` checks the shape of a line and pulls out the service in one statement, skipping anything that doesn't fit, including blank lines.
- `BTreeMap` keeps services sorted, so the output is the same on every run. With a `HashMap` the order would change between runs, which makes output hard to compare and tests flaky.
- `map_err` adds the path just where it's known, and `From<io::Error>` handles every other `?`.
- `run` never calls `std::process::exit`, so the `BufWriter` always flushes.

## A first look at clap

Parsing `--max 50 -s payments app.log` by hand gets tedious: flags in any order, missing values, `--help`, error messages. Almost every Rust command-line tool uses the [`clap`](https://docs.rs/clap) crate for this. You describe the arguments as a struct, and clap writes the parser, the help text and the error messages.

This cell uses a crate, so it's marked to run with the Playground's crates. Real programs call `Cli::parse()`, which reads `std::env::args()`; here `parse_from` takes a list instead, because there are no real arguments on the Playground:

```rust crates
use clap::Parser;
use std::path::PathBuf;

/// Count ERROR lines per service in an application log.
#[derive(Parser, Debug)]
#[command(name = "errsum")]
struct Cli {
    /// Only count services whose name starts with this
    #[arg(short, long)]
    service: Option<String>,

    /// Stop after this many errors
    #[arg(long, default_value_t = 1000)]
    max: usize,

    /// The log file to read (standard input if missing)
    file: Option<PathBuf>,
}

fn main() {
    let cli = Cli::parse_from(["errsum", "--max", "50", "-s", "pay", "app.log"]);
    println!("{cli:?}");
    println!("max {}, file {:?}", cli.max, cli.file);

    match Cli::try_parse_from(["errsum", "--max", "lots"]) {
        Ok(cli) => println!("{cli:?}"),
        Err(e) => println!("{e}"),
    }
    let help = Cli::try_parse_from(["errsum", "--help"]).unwrap_err();
    println!("{help}");
}
```

The `///` comments become the help text, `Option<...>` fields are optional, `default_value_t` supplies a default, and the field types do the validation: `--max lots` is rejected with a clear message because `max` is a `usize`. When `Cli::parse()` meets an error or `--help`, it prints the message and exits with code 2 (or 0 for help), following the conventions above. Phase 11 uses clap in bigger tools.

## On your own machine

Everything above runs on this site. To build a real tool once you've installed Rust (Phase 11 shows how):

```bash
cargo new errsum && cd errsum
cargo add clap --features derive
cargo run -- --max 50 app.log           # arguments after -- go to your program
cat app.log | cargo run                 # standard input
cargo build --release                   # the fast binary: target/release/errsum
cargo install --path .                  # put it on your PATH as `errsum`
echo $?                                 # the last command's exit code (shell)
```

## Common mistakes

- **`.unwrap()` on `File::open`.** A missing file is a normal event, not a bug. It deserves a message naming the file and a non-zero exit code, not a panic with a backtrace hint.
- **Reading everything into memory** with `read_to_string` when the input can be large. Stream with `BufReader` and `lines()`.
- **Error messages on stdout.** They end up inside the output file or the next program in the pipe. Use `eprintln!`.
- **Forgetting `flush()`**, or calling `std::process::exit` before the `BufWriter` is dropped. The last few kilobytes of output silently vanish.
- **Building paths with `format!("{dir}/{name}")`.** Use `Path::join`.
- **Assuming every line is valid UTF-8.** `lines()` returns an `InvalidData` error for bad bytes. For inputs you don't control (old exports, binary junk in logs), decide whether to stop with a clear error or skip the line; read raw bytes with `read_until(b'\n', &mut buf)` and `String::from_utf8_lossy` if you need to keep going.

## How it's done at work

Production command-line tools in Rust almost always use **clap** for arguments and an error type (an enum like `CliError`, or the `anyhow` crate you'll meet in Phase 11) with a `main` that maps errors to exit codes. Integration tests run the compiled binary with the `assert_cmd` crate and use the `tempfile` crate for real files, while most tests stay in memory as shown here.

What reviewers look for: no `unwrap` on input or output; every error message names the file and, for parse errors, the line number; data goes to stdout and messages to stderr; large inputs are streamed; the exit code is meaningful; and the core logic takes `impl BufRead` / `impl Write` so it's tested without touching the disk.

## Practice

The exercises use strings and `Vec<u8>` instead of real files, exactly as your tests would at work.

:::exercise rust-io-count-lines Count matching lines
Write `count_matching(input: impl BufRead, needle: &str) -> io::Result<usize>` that returns how many lines contain `needle`. Use `?` on each line, so a read error is returned instead of causing a panic.

The tests pass text with `.as_bytes()`, which is a `BufRead`.

@@starter
use std::io::{self, BufRead};

fn count_matching(input: impl BufRead, needle: &str) -> io::Result<usize> {
    todo!()
}

@@solution
use std::io::{self, BufRead};

fn count_matching(input: impl BufRead, needle: &str) -> io::Result<usize> {
    let mut count = 0;
    for line in input.lines() {
        if line?.contains(needle) {
            count += 1;
        }
    }
    Ok(count)
}

@@tests
/// Counts lines that contain the text
#[test]
fn counts() {
    let log = "INFO up\nERROR disk\nINFO ok\nERROR net\n";
    assert_eq!(count_matching(log.as_bytes(), "ERROR").unwrap(), 2);
}

/// Counts each line once, even with two matches on it
#[test]
fn once_per_line() {
    let log = "ERROR ERROR twice\nfine\n";
    assert_eq!(count_matching(log.as_bytes(), "ERROR").unwrap(), 1);
}

/// Windows line endings and a missing final newline are fine
#[test]
fn line_endings() {
    let log = "a WARN\r\nb\r\nc WARN";
    assert_eq!(count_matching(log.as_bytes(), "WARN").unwrap(), 2);
}

/// Empty input has no matches
#[test]
fn empty() {
    assert_eq!(count_matching("".as_bytes(), "x").unwrap(), 0);
}

/// Invalid UTF-8 is an error, not a panic
#[test]
fn invalid_utf8() {
    let bytes: &[u8] = b"ok\n\xff\xfe broken\n";
    assert!(count_matching(bytes, "ok").is_err());
}

@@hint
`for line in input.lines() { ... }`. Each `line` is an `io::Result<String>`, so use `line?` to get the text.

@@hint
`if line?.contains(needle) { count += 1; }` and finish with `Ok(count)`.
:::

:::exercise rust-io-parse-args Parse the arguments
A search tool is called like this:

```text
find [-i] [-m N] PATTERN [FILE]
```

`-i` means "ignore case", `-m N` means "stop after N matches", `PATTERN` is required, and `FILE` is optional (without it the tool reads standard input). Flags can come before or between the other arguments.

Write `parse_args(args: &[String]) -> Result<Config, String>`. As with `std::env::args()`, `args[0]` is the program's name and should be skipped. Return an `Err` (any message) for:

- a missing pattern
- `-m` without a number after it, or with something that isn't a whole number
- an unknown flag (anything else starting with `-`)
- more than two plain arguments

@@starter
#[derive(Debug, PartialEq)]
struct Config {
    pattern: String,
    file: Option<String>,
    ignore_case: bool,
    max: Option<usize>,
}

fn parse_args(args: &[String]) -> Result<Config, String> {
    todo!()
}

@@solution
#[derive(Debug, PartialEq)]
struct Config {
    pattern: String,
    file: Option<String>,
    ignore_case: bool,
    max: Option<usize>,
}

fn parse_args(args: &[String]) -> Result<Config, String> {
    let mut ignore_case = false;
    let mut max = None;
    let mut plain: Vec<String> = Vec::new();
    let mut rest = args.iter().skip(1);
    while let Some(arg) = rest.next() {
        match arg.as_str() {
            "-i" => ignore_case = true,
            "-m" => {
                let value = rest.next().ok_or("-m needs a number")?;
                let n = value.parse().map_err(|_| format!("-m: {value:?} isn't a whole number"))?;
                max = Some(n);
            }
            flag if flag.starts_with('-') => return Err(format!("unknown flag {flag}")),
            _ => plain.push(arg.clone()),
        }
    }
    match plain.len() {
        0 => Err("missing PATTERN".to_string()),
        1 | 2 => {
            let pattern = plain.remove(0);
            let file = plain.pop();
            Ok(Config { pattern, file, ignore_case, max })
        }
        _ => Err("too many arguments".to_string()),
    }
}

@@tests
fn args(list: &[&str]) -> Vec<String> {
    list.iter().map(|s| s.to_string()).collect()
}

/// Just a pattern
#[test]
fn pattern_only() {
    let c = parse_args(&args(&["find", "timeout"])).unwrap();
    assert_eq!(c, Config { pattern: "timeout".into(), file: None, ignore_case: false, max: None });
}

/// All the options, in the usual order
#[test]
fn everything() {
    let c = parse_args(&args(&["find", "-i", "-m", "5", "error", "app.log"])).unwrap();
    assert_eq!(c, Config { pattern: "error".into(), file: Some("app.log".into()), ignore_case: true, max: Some(5) });
}

/// Flags can come after the pattern
#[test]
fn flags_anywhere() {
    let c = parse_args(&args(&["find", "error", "-m", "2", "app.log", "-i"])).unwrap();
    assert_eq!(c.max, Some(2));
    assert!(c.ignore_case);
    assert_eq!(c.file.as_deref(), Some("app.log"));
}

/// The program name is not the pattern
#[test]
fn missing_pattern() {
    assert!(parse_args(&args(&["find"])).is_err());
    assert!(parse_args(&args(&["find", "-i"])).is_err());
}

/// -m needs a whole number
#[test]
fn bad_max() {
    assert!(parse_args(&args(&["find", "x", "-m"])).is_err());
    assert!(parse_args(&args(&["find", "-m", "lots", "x"])).is_err());
    assert!(parse_args(&args(&["find", "-m", "-3", "x"])).is_err());
}

/// Unknown flags and extra arguments are errors
#[test]
fn rejects() {
    assert!(parse_args(&args(&["find", "-v", "x"])).is_err());
    assert!(parse_args(&args(&["find", "x", "a.log", "b.log"])).is_err());
}

@@hint
Walk the arguments with an iterator so `-m` can take the next one: `let mut rest = args.iter().skip(1); while let Some(arg) = rest.next() { ... }`. Inside, `rest.next()` gives the value after `-m`.

@@hint
`match arg.as_str() { "-i" => ..., "-m" => ..., flag if flag.starts_with('-') => return Err(...), _ => plain.push(arg.clone()) }`. Collect the plain arguments, then check how many there are.

@@hint
`rest.next().ok_or("-m needs a number")?` turns a missing value into an error. `"-3".parse::<usize>()` fails, so negative numbers are rejected for free.
:::

:::exercise rust-io-filter-lines Write the matches
Now the core of the search tool. Write `filter_lines(input: impl BufRead, out: &mut impl Write, pattern: &str, ignore_case: bool) -> io::Result<usize>`.

For every line that contains `pattern`, write the line number (counting from 1), a colon, a space and the line, followed by a newline: `3: ERROR disk full`. If `ignore_case` is true, compare in lower case (but write the line as it was). Return how many lines were written.

@@starter
use std::io::{self, BufRead, Write};

fn filter_lines(input: impl BufRead, out: &mut impl Write, pattern: &str, ignore_case: bool) -> io::Result<usize> {
    todo!()
}

@@solution
use std::io::{self, BufRead, Write};

fn filter_lines(input: impl BufRead, out: &mut impl Write, pattern: &str, ignore_case: bool) -> io::Result<usize> {
    let needle = if ignore_case { pattern.to_lowercase() } else { pattern.to_string() };
    let mut written = 0;
    for (i, line) in input.lines().enumerate() {
        let line = line?;
        let found = if ignore_case { line.to_lowercase().contains(&needle) } else { line.contains(&needle) };
        if found {
            writeln!(out, "{}: {line}", i + 1)?;
            written += 1;
        }
    }
    Ok(written)
}

@@tests
fn run(text: &str, pattern: &str, ignore_case: bool) -> (String, usize) {
    let mut out: Vec<u8> = Vec::new();
    let n = filter_lines(text.as_bytes(), &mut out, pattern, ignore_case).unwrap();
    (String::from_utf8(out).unwrap(), n)
}

/// Writes numbered matching lines
#[test]
fn numbered() {
    let (out, n) = run("start\nERROR disk full\nok\nERROR net down\n", "ERROR", false);
    assert_eq!(out, "2: ERROR disk full\n4: ERROR net down\n");
    assert_eq!(n, 2);
}

/// Case-sensitive by default
#[test]
fn case_sensitive() {
    let (out, n) = run("Error one\nERROR two\n", "ERROR", false);
    assert_eq!(out, "2: ERROR two\n");
    assert_eq!(n, 1);
}

/// Ignores case when asked, but writes the original line
#[test]
fn ignore_case() {
    let (out, n) = run("Error one\nfine\nERROR two\n", "error", true);
    assert_eq!(out, "1: Error one\n3: ERROR two\n");
    assert_eq!(n, 2);
}

/// No matches writes nothing
#[test]
fn nothing() {
    assert_eq!(run("a\nb\n", "z", true), (String::new(), 0));
}

@@hint
`input.lines().enumerate()` gives `(index, line)`; the line number is `index + 1`. Write with `writeln!(out, "{}: {line}", i + 1)?;`.

@@hint
For `ignore_case`, lower-case the pattern once before the loop, and each line with `line.to_lowercase()` just for the comparison.
:::

:::exercise rust-io-stock-report A warehouse stock report
A warehouse system exports stock as CSV, with a header line and then `sku,warehouse,quantity`:

```text
sku,warehouse,quantity
SKU-1001,Leeds,40
SKU-2002,Leeds,3
SKU-2002,Bristol,9
```

Write `stock_report(input: impl BufRead, out: &mut impl Write, reorder_below: u32) -> Result<u32, StockError>` that:

- skips the first line (the header) and any blank lines;
- writes `REORDER <sku> at <warehouse> (<quantity> left)` and a newline for every row whose quantity is **below** `reorder_below`, in file order;
- returns the total quantity across all rows.

Errors must be useful to whoever fixes the file. A row without exactly three fields, or with a quantity that isn't a whole number, returns `StockError::Parse { line, message }`, where `line` counts from 1 and includes the header. An input or output failure returns `StockError::Io`. Implement `From<io::Error>` so `?` works, and `Display` so that a parse error prints as `line 3: <message>`.

@@starter
use std::fmt;
use std::io::{self, BufRead, Write};

#[derive(Debug)]
enum StockError {
    Io(io::Error),
    Parse { line: usize, message: String },
}

impl fmt::Display for StockError {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        todo!()
    }
}

impl From<io::Error> for StockError {
    fn from(e: io::Error) -> Self {
        todo!()
    }
}

fn stock_report(input: impl BufRead, out: &mut impl Write, reorder_below: u32) -> Result<u32, StockError> {
    todo!()
}

@@solution
use std::fmt;
use std::io::{self, BufRead, Write};

#[derive(Debug)]
enum StockError {
    Io(io::Error),
    Parse { line: usize, message: String },
}

impl fmt::Display for StockError {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        match self {
            StockError::Io(e) => write!(f, "input/output error: {e}"),
            StockError::Parse { line, message } => write!(f, "line {line}: {message}"),
        }
    }
}

impl From<io::Error> for StockError {
    fn from(e: io::Error) -> Self {
        StockError::Io(e)
    }
}

fn stock_report(input: impl BufRead, out: &mut impl Write, reorder_below: u32) -> Result<u32, StockError> {
    let mut total = 0;
    for (i, line) in input.lines().enumerate() {
        let line = line?;
        let number = i + 1;
        if number == 1 || line.trim().is_empty() {
            continue;
        }
        let fields: Vec<&str> = line.split(',').map(|f| f.trim()).collect();
        let [sku, warehouse, quantity] = fields[..] else {
            return Err(StockError::Parse { line: number, message: format!("expected 3 fields, found {}", fields.len()) });
        };
        let quantity: u32 = quantity.parse().map_err(|_| StockError::Parse {
            line: number,
            message: format!("quantity {quantity:?} isn't a whole number"),
        })?;
        if quantity < reorder_below {
            writeln!(out, "REORDER {sku} at {warehouse} ({quantity} left)")?;
        }
        total += quantity;
    }
    Ok(total)
}

@@tests
use std::io::Read;

const CSV: &str = "sku,warehouse,quantity\nSKU-1001,Leeds,40\nSKU-2002,Leeds,3\nSKU-2002,Bristol,9\n";

fn report(text: &str, below: u32) -> (Result<u32, StockError>, String) {
    let mut out: Vec<u8> = Vec::new();
    let result = stock_report(text.as_bytes(), &mut out, below);
    (result, String::from_utf8(out).unwrap())
}

/// Totals the stock and lists low rows in file order
#[test]
fn report_ok() {
    let (result, out) = report(CSV, 10);
    assert_eq!(result.unwrap(), 52);
    assert_eq!(out, "REORDER SKU-2002 at Leeds (3 left)\nREORDER SKU-2002 at Bristol (9 left)\n");
}

/// "Below" means strictly less than
#[test]
fn strictly_below() {
    let (_, out) = report(CSV, 9);
    assert_eq!(out, "REORDER SKU-2002 at Leeds (3 left)\n");
}

/// The header is skipped, and so are blank lines
#[test]
fn header_and_blanks() {
    let (result, out) = report("sku,warehouse,quantity\n\nA,Hull,1\n   \n", 5);
    assert_eq!(result.unwrap(), 1);
    assert_eq!(out, "REORDER A at Hull (1 left)\n");
}

/// A bad quantity is a parse error on the right line
#[test]
fn bad_quantity() {
    let (result, _) = report("sku,warehouse,quantity\nA,Hull,4\nB,Hull,lots\n", 5);
    match result {
        Err(StockError::Parse { line, .. }) => assert_eq!(line, 3),
        other => panic!("expected a parse error on line 3, got {other:?}"),
    }
}

/// A row with the wrong number of fields is a parse error
#[test]
fn wrong_fields() {
    let (result, _) = report("sku,warehouse,quantity\nA,Hull\n", 5);
    assert!(matches!(result, Err(StockError::Parse { line: 2, .. })), "got {result:?}");
    let (result, _) = report("sku,warehouse,quantity\nA,Hull,3,extra\n", 5);
    assert!(matches!(result, Err(StockError::Parse { line: 2, .. })), "got {result:?}");
}

/// Parse errors display as "line N: ..."
#[test]
fn display() {
    let e = StockError::Parse { line: 7, message: "bad".to_string() };
    assert_eq!(e.to_string(), "line 7: bad");
}

struct FailingReader;

impl Read for FailingReader {
    fn read(&mut self, _buf: &mut [u8]) -> io::Result<usize> {
        Err(io::Error::other("disk unplugged"))
    }
}

/// A read failure is returned as StockError::Io, not a panic
#[test]
fn io_error() {
    let mut out: Vec<u8> = Vec::new();
    let result = stock_report(io::BufReader::new(FailingReader), &mut out, 5);
    assert!(matches!(result, Err(StockError::Io(_))), "got {result:?}");
}

@@hint
`From<io::Error>` is one line: `StockError::Io(e)`. `Display` is a `match` with a `write!` per variant.

@@hint
Loop with `input.lines().enumerate()`, using `line?` (your `From` impl makes `?` work). The line number is `i + 1`; skip number 1 and blank lines.

@@hint
Split into a `Vec<&str>` and check there are exactly three fields: `let [sku, warehouse, quantity] = fields[..] else { return Err(...) };` is a slice pattern from [Enums and pattern matching](/learn/rust-foundations/enums-and-pattern-matching). Parse the quantity with `.parse::<u32>()` and `map_err` it into a `StockError::Parse`.
:::

:::quiz rust-io-check Quick check
? Why write `fn summarise(input: impl BufRead, out: &mut impl Write)` instead of `fn summarise(path: &str)`?
- [ ] It runs faster
- [x] The same code can read a file, standard input or a string, so it can be tested in memory
- [ ] Rust can't open files inside functions
> The caller decides where the data comes from and goes to. Tests pass `"text".as_bytes()` and a `Vec<u8>`.

? Your tool needs to scan a 5 GB log on a server with 2 GB of RAM. Which approach works?
- [ ] `fs::read_to_string` and then `.lines()`
- [x] `BufReader::new(File::open(path)?)` and `.lines()`
- [ ] `fs::read` into a `Vec<u8>`
> A `BufReader` holds one small block in memory at a time. The other two load the whole file.

? A tool prints its results with `println!` and its error messages with `println!` too. What goes wrong when someone runs `tool data.csv > report.txt`?
- [ ] Nothing
- [x] The error messages end up inside report.txt, and nobody sees them
- [ ] The program fails to compile
> Use `eprintln!` for problems, so they go to standard error and stay visible.

? After writing a report through a `BufWriter`, the code calls `std::process::exit(1)` when it finds a problem. What can happen?
- [x] The last part of the report is lost, because exit skips the BufWriter's flush
- [ ] Nothing: Rust flushes everything on exit
- [ ] The exit code becomes 0
> `process::exit` runs no destructors. Flush first, or return an `ExitCode` from `main`.

? Which exit code should a tool return when it's called with an unknown flag?
- [ ] 0, because nothing was damaged
- [ ] It should panic
- [x] A non-zero code, conventionally 2 for usage errors
> Scripts and schedulers only see the exit code. 0 tells them everything worked.

? `File::open(&path)?` fails and your tool prints the error with `{}`. What does the user see?
- [ ] The file name and the reason
- [x] Only the reason, like "No such file or directory (os error 2)", unless you add the path yourself
- [ ] A stack trace
> `io::Error` doesn't store the path. Add it with `map_err` where the path is known, as `CliError::Io` does.
:::

## What's next

You can now build a real tool: arguments in, files and pipes read, results and errors in the right places, and an honest exit code. The [betting toolkit project](/learn/rust-foundations/project-betting-toolkit-in-rust) puts the whole phase together by rebuilding your Phase 1 Python code in Rust, and Phase 11 starts with [Cargo projects and modules](/learn/professional-rust/cargo-and-modules), where you'll install Rust and turn programs like `errsum` into proper projects.
