---
title: "Project: a network key-value store"
summary: Build a small Redis-like server step by step - a line protocol parser, the store, a write-ahead log that survives crashes, a concurrent Tokio server over TCP, and a load test that checks it under pressure.
minutes: 150
kind: project
language: rust
crates: true
---

In this project you'll build a networked key-value store: a much smaller cousin of Redis or memcached. Services all over the world use stores like this for sessions, feature flags, rate-limit counters and job queues. A logistics company's depots, for example, might keep "parcels scanned today" counters in one, updated by hundreds of handheld scanners at once.

It's the second project of the phase, and it's deliberately different from [the league table engine](/learn/professional-rust/project-league-engine): that was a library, this is a **service**. It has to parse untrusted input from the network, stay correct when many clients write at once, not lose acknowledged data when the process is killed, and keep working under load. Every step is graded, and the server is tested with real TCP connections over loopback, which the Rust Playground allows.

```text
parse_command(line) -> Result<Command, ProtocolError>        (step 1)
Store::apply(Command) -> (Response, Option<log record>)       (step 2)
replay(log) -> Result<Store, ReplayError>, snapshot(&Store)   (step 3)
serve(listener, Arc<Db>): one Tokio task per connection       (step 4)
load_test(addr, clients, ops) -> LoadReport                   (step 5)
```

## The protocol

Clients send one command per line, ending in `\n` (a trailing `\r` is ignored, so `telnet` and `nc` work). The server answers each with one line:

| Command | Reply |
| --- | --- |
| `SET key value` | `OK` |
| `GET key` | `VALUE value`, or `NIL` if there's no such key |
| `DEL key` | `DELETED`, or `NIL` |
| `INCR key` | `VALUE n`, the new value (a missing key counts as 0) |
| anything wrong | `ERR message` |

Command names are case-insensitive. Keys are 1 to 64 characters from `A-Z a-z 0-9 _ : . -`. A value is the rest of the line after the key (it may contain spaces), between 1 and 1024 bytes.

A text protocol like this is easy to debug by hand, which is why Redis, SMTP and HTTP/1.1 use one. The price is parsing: every field is a string from a stranger, so the parser is the first line of defence and the first thing to test.

## Step 1: Parse commands

:::exercise proj-kv-parse Parse a command line
Write `parse_command(line: &str) -> Result<Command, ProtocolError>`:

- remove one trailing `\r`, if present; a line that's then empty (or only spaces) is `Empty`;
- the command name is the first word, matched case-insensitively; an unknown one is `UnknownCommand(name)` (as the client wrote it);
- `GET`, `DEL` and `INCR` take exactly one argument, the key; `SET` takes a key and a value, where the value is everything after the single space following the key. A wrong number of arguments is `WrongArguments(<the name in upper case>)`;
- an invalid key is `BadKey`; a `SET` value longer than 1024 bytes is `ValueTooLong`, and an empty one is `WrongArguments("SET")`.

`Display` for `ProtocolError` is provided: it's the text after `ERR`.

@@starter
use std::fmt;

#[derive(Debug, Clone, PartialEq)]
enum Command {
    Get(String),
    Set(String, String),
    Del(String),
    Incr(String),
}

#[derive(Debug, PartialEq)]
enum ProtocolError {
    Empty,
    UnknownCommand(String),
    WrongArguments(&'static str),
    BadKey,
    ValueTooLong,
}

impl fmt::Display for ProtocolError {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        match self {
            ProtocolError::Empty => write!(f, "empty command"),
            ProtocolError::UnknownCommand(name) => write!(f, "unknown command {name:?}"),
            ProtocolError::WrongArguments(name) => write!(f, "wrong number of arguments for {name}"),
            ProtocolError::BadKey => write!(f, "keys are 1-64 characters of A-Z a-z 0-9 _ : . -"),
            ProtocolError::ValueTooLong => write!(f, "values are at most 1024 bytes"),
        }
    }
}

fn parse_command(line: &str) -> Result<Command, ProtocolError> {
    todo!()
}

@@solution
use std::fmt;

#[derive(Debug, Clone, PartialEq)]
enum Command {
    Get(String),
    Set(String, String),
    Del(String),
    Incr(String),
}

#[derive(Debug, PartialEq)]
enum ProtocolError {
    Empty,
    UnknownCommand(String),
    WrongArguments(&'static str),
    BadKey,
    ValueTooLong,
}

impl fmt::Display for ProtocolError {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        match self {
            ProtocolError::Empty => write!(f, "empty command"),
            ProtocolError::UnknownCommand(name) => write!(f, "unknown command {name:?}"),
            ProtocolError::WrongArguments(name) => write!(f, "wrong number of arguments for {name}"),
            ProtocolError::BadKey => write!(f, "keys are 1-64 characters of A-Z a-z 0-9 _ : . -"),
            ProtocolError::ValueTooLong => write!(f, "values are at most 1024 bytes"),
        }
    }
}

fn valid_key(key: &str) -> bool {
    (1..=64).contains(&key.len()) && key.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | ':' | '.' | '-'))
}

fn one_key(rest: &str, name: &'static str) -> Result<String, ProtocolError> {
    let mut words = rest.split_whitespace();
    match (words.next(), words.next()) {
        (Some(key), None) if valid_key(key) => Ok(key.to_string()),
        (Some(_), None) => Err(ProtocolError::BadKey),
        _ => Err(ProtocolError::WrongArguments(name)),
    }
}

fn parse_command(line: &str) -> Result<Command, ProtocolError> {
    let line = line.strip_suffix('\r').unwrap_or(line);
    let line = line.trim_start();
    if line.trim().is_empty() {
        return Err(ProtocolError::Empty);
    }
    let (name, rest) = line.split_once(' ').unwrap_or((line, ""));
    match name.to_ascii_uppercase().as_str() {
        "GET" => Ok(Command::Get(one_key(rest, "GET")?)),
        "DEL" => Ok(Command::Del(one_key(rest, "DEL")?)),
        "INCR" => Ok(Command::Incr(one_key(rest, "INCR")?)),
        "SET" => {
            let rest = rest.trim_start();
            let Some((key, value)) = rest.split_once(' ') else {
                return Err(ProtocolError::WrongArguments("SET"));
            };
            if !valid_key(key) {
                return Err(ProtocolError::BadKey);
            }
            if value.is_empty() {
                return Err(ProtocolError::WrongArguments("SET"));
            }
            if value.len() > 1024 {
                return Err(ProtocolError::ValueTooLong);
            }
            Ok(Command::Set(key.to_string(), value.to_string()))
        }
        _ => Err(ProtocolError::UnknownCommand(name.to_string())),
    }
}

@@tests
/// The four commands, in any case
#[test]
fn commands() {
    assert_eq!(parse_command("GET depot:leeds:scanned"), Ok(Command::Get("depot:leeds:scanned".into())));
    assert_eq!(parse_command("del session.42"), Ok(Command::Del("session.42".into())));
    assert_eq!(parse_command("Incr hits"), Ok(Command::Incr("hits".into())));
    assert_eq!(parse_command("SET greeting hello there, world\r"), Ok(Command::Set("greeting".into(), "hello there, world".into())));
}

/// Wrong argument counts name the command
#[test]
fn arguments() {
    assert_eq!(parse_command("GET"), Err(ProtocolError::WrongArguments("GET")));
    assert_eq!(parse_command("get a b"), Err(ProtocolError::WrongArguments("GET")));
    assert_eq!(parse_command("SET onlykey"), Err(ProtocolError::WrongArguments("SET")));
    assert_eq!(parse_command("SET key "), Err(ProtocolError::WrongArguments("SET")));
    assert_eq!(parse_command("incr"), Err(ProtocolError::WrongArguments("INCR")));
}

/// Keys, values and unknown commands are checked
#[test]
fn validation() {
    assert_eq!(parse_command("GET bad/key"), Err(ProtocolError::BadKey));
    assert_eq!(parse_command(&format!("GET {}", "k".repeat(65))), Err(ProtocolError::BadKey));
    assert!(parse_command(&format!("GET {}", "k".repeat(64))).is_ok());
    assert_eq!(parse_command("SET k\u{e9}y v"), Err(ProtocolError::BadKey));
    assert_eq!(parse_command(&format!("SET k {}", "v".repeat(1025))), Err(ProtocolError::ValueTooLong));
    assert!(parse_command(&format!("SET k {}", "v".repeat(1024))).is_ok());
    assert_eq!(parse_command("FLUSHALL"), Err(ProtocolError::UnknownCommand("FLUSHALL".into())));
    assert_eq!(parse_command("   \r"), Err(ProtocolError::Empty));
    assert_eq!(parse_command(""), Err(ProtocolError::Empty));
}

@@hint
`line.split_once(' ')` separates the name from the rest; `name.to_ascii_uppercase()` makes the match case-insensitive. For one-key commands, `rest.split_whitespace()` must give exactly one word.

@@hint
For `SET`, split the rest once more: `rest.split_once(' ')` gives the key and the whole value, spaces included.
:::

## Step 2: The store

The store applies commands to a `HashMap<String, String>`. One design decision matters for the next step: besides the reply, `apply` returns the **log record** for any change it made, as the text of a command that recreates the change.

Look at `INCR`. Logging `INCR hits` would make the log depend on what came before it; logging the **result**, `SET hits 42`, makes every record self-contained, and replaying it is trivially correct. Databases make the same choice ("log the effect, not the operation"). A command that changes nothing (a `GET`, or a `DEL` of a missing key) logs nothing.

:::exercise proj-kv-store Apply commands
Write `Store::apply(&mut self, command: Command) -> (Response, Option<String>)`:

- `Get(k)`: `Value(v)` or `Nil`; no record;
- `Set(k, v)`: `Ok`; record `SET k v`;
- `Del(k)`: `Deleted` with record `DEL k` if it existed, otherwise `Nil` and no record;
- `Incr(k)`: a missing key counts as 0. If the current value isn't an `i64`, reply `Error("value is not an integer")`; if adding 1 would overflow, `Error("increment would overflow")`; neither changes anything. Otherwise store the new number and reply `Value(n)` with record `SET k n`.

Then write `Display` for `Response`: `OK`, `VALUE <v>`, `NIL`, `DELETED`, `ERR <message>`.

@@starter
use std::collections::HashMap;
use std::fmt;

#[derive(Debug, Clone, PartialEq)]
enum Command {
    Get(String),
    Set(String, String),
    Del(String),
    Incr(String),
}

#[derive(Debug, PartialEq)]
enum Response {
    Ok,
    Value(String),
    Nil,
    Deleted,
    Error(String),
}

impl fmt::Display for Response {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        todo!()
    }
}

#[derive(Debug, Default)]
struct Store {
    data: HashMap<String, String>,
}

impl Store {
    fn apply(&mut self, command: Command) -> (Response, Option<String>) {
        todo!()
    }
}

@@solution
use std::collections::HashMap;
use std::fmt;

#[derive(Debug, Clone, PartialEq)]
enum Command {
    Get(String),
    Set(String, String),
    Del(String),
    Incr(String),
}

#[derive(Debug, PartialEq)]
enum Response {
    Ok,
    Value(String),
    Nil,
    Deleted,
    Error(String),
}

impl fmt::Display for Response {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        match self {
            Response::Ok => write!(f, "OK"),
            Response::Value(v) => write!(f, "VALUE {v}"),
            Response::Nil => write!(f, "NIL"),
            Response::Deleted => write!(f, "DELETED"),
            Response::Error(message) => write!(f, "ERR {message}"),
        }
    }
}

#[derive(Debug, Default)]
struct Store {
    data: HashMap<String, String>,
}

impl Store {
    fn apply(&mut self, command: Command) -> (Response, Option<String>) {
        match command {
            Command::Get(key) => match self.data.get(&key) {
                Some(value) => (Response::Value(value.clone()), None),
                None => (Response::Nil, None),
            },
            Command::Set(key, value) => {
                let record = format!("SET {key} {value}");
                self.data.insert(key, value);
                (Response::Ok, Some(record))
            }
            Command::Del(key) => match self.data.remove(&key) {
                Some(_) => (Response::Deleted, Some(format!("DEL {key}"))),
                None => (Response::Nil, None),
            },
            Command::Incr(key) => {
                let current = match self.data.get(&key) {
                    None => 0,
                    Some(text) => match text.parse::<i64>() {
                        Ok(n) => n,
                        Err(_) => return (Response::Error("value is not an integer".into()), None),
                    },
                };
                let Some(next) = current.checked_add(1) else {
                    return (Response::Error("increment would overflow".into()), None);
                };
                let record = format!("SET {key} {next}");
                self.data.insert(key, next.to_string());
                (Response::Value(next.to_string()), Some(record))
            }
        }
    }
}

@@tests
fn run(store: &mut Store, command: Command) -> (String, Option<String>) {
    let (response, record) = store.apply(command);
    (response.to_string(), record)
}

/// SET, GET and DEL with their replies and log records
#[test]
fn basics() {
    let mut s = Store::default();
    assert_eq!(run(&mut s, Command::Get("k".into())), ("NIL".into(), None));
    assert_eq!(run(&mut s, Command::Set("k".into(), "two words".into())), ("OK".into(), Some("SET k two words".into())));
    assert_eq!(run(&mut s, Command::Get("k".into())), ("VALUE two words".into(), None));
    assert_eq!(run(&mut s, Command::Del("k".into())), ("DELETED".into(), Some("DEL k".into())));
    assert_eq!(run(&mut s, Command::Del("k".into())), ("NIL".into(), None), "deleting nothing logs nothing");
}

/// INCR starts from 0 and logs the result, not the command
#[test]
fn incr() {
    let mut s = Store::default();
    assert_eq!(run(&mut s, Command::Incr("scanned".into())), ("VALUE 1".into(), Some("SET scanned 1".into())));
    assert_eq!(run(&mut s, Command::Incr("scanned".into())), ("VALUE 2".into(), Some("SET scanned 2".into())));
    s.apply(Command::Set("t".into(), "-5".into()));
    assert_eq!(run(&mut s, Command::Incr("t".into())).0, "VALUE -4");
}

/// INCR refuses non-numbers and overflow, changing nothing
#[test]
fn incr_errors() {
    let mut s = Store::default();
    s.apply(Command::Set("name".into(), "Leeds".into()));
    assert_eq!(run(&mut s, Command::Incr("name".into())), ("ERR value is not an integer".into(), None));
    s.apply(Command::Set("big".into(), i64::MAX.to_string()));
    assert_eq!(run(&mut s, Command::Incr("big".into())), ("ERR increment would overflow".into(), None));
    assert_eq!(run(&mut s, Command::Get("big".into())).0, format!("VALUE {}", i64::MAX));
}

@@hint
`match command { Command::Get(key) => ..., Command::Set(key, value) => ..., ... }`. Build the log record with `format!` before moving `key` and `value` into the map.

@@hint
For `INCR`, parse the current value (or use 0), then `current.checked_add(1)` returns `None` on overflow.
:::

## Step 3: Survive a crash

The store lives in memory. If the process dies (a deploy, a crash, a power cut), everything is gone. The classic fix is a **write-ahead log (WAL)**: before replying `OK`, append the change's record to a file and make sure it's on disk. On start-up, **replay** the log to rebuild the store.

Two details make or break it:

- **Torn writes.** If the power fails half-way through appending a record, the file ends with part of a line. That record was never acknowledged (the reply is only sent after the write), so the right thing is to ignore an incomplete **last** line. A damaged line in the **middle** is different: something else went wrong, and silently skipping it would lose data the client was told was safe. Stop with an error naming the line.
- **Durability costs time.** `write` puts data in the operating system's cache; only `File::sync_data()` (fsync) waits until it's on the disk, and that can take milliseconds. Real stores batch many clients' records into one fsync (**group commit**), or let you choose: Redis's `appendfsync` setting offers every write, every second, or never.

The log grows forever, so stores periodically write a **snapshot** (the current contents, one `SET` per key) to a new file, rename it over the old log in one step (a rename within one filesystem is atomic), and carry on appending. On your own machine, a file-backed log looks like this:

```rust static
use std::fs::{File, OpenOptions};
use std::io::{self, Write};

struct FileLog {
    file: File,
}

impl FileLog {
    fn open(path: &str) -> io::Result<FileLog> {
        Ok(FileLog { file: OpenOptions::new().create(true).append(true).open(path)? })
    }

    /// Returns only once the record is on disk: then, and only then, may the server reply OK.
    fn append(&mut self, record: &str) -> io::Result<()> {
        self.file.write_all(format!("{record}\n").as_bytes())?;
        self.file.sync_data()
    }
}
```

:::exercise proj-kv-wal Replay the log, and compact it
Write:

- `replay(log: &str) -> Result<Store, ReplayError>`: apply every complete line (one ending in `\n`) in order. Each must parse with `parse_command` (provided) as a `Set` or a `Del`; anything else is `Err(ReplayError { line })` with the 1-based line number. An incomplete final line (no `\n` after it) is a torn write: ignore it.
- `snapshot(store: &Store) -> String`: one `SET key value\n` line per key, **sorted by key**, so the same contents always give the same file.

`replay(&snapshot(&s))` must give back the same contents as `s`.

@@starter
use std::collections::HashMap;

#[derive(Debug, Clone, PartialEq)]
enum Command {
    Get(String),
    Set(String, String),
    Del(String),
    Incr(String),
}

// A compact version of step 1's parser, enough for log records.
fn parse_command(line: &str) -> Option<Command> {
    let (name, rest) = line.split_once(' ')?;
    match name {
        "SET" => {
            let (key, value) = rest.split_once(' ')?;
            (!key.is_empty() && !value.is_empty()).then(|| Command::Set(key.into(), value.into()))
        }
        "DEL" if !rest.is_empty() && !rest.contains(' ') => Some(Command::Del(rest.into())),
        "GET" => Some(Command::Get(rest.into())),
        "INCR" => Some(Command::Incr(rest.into())),
        _ => None,
    }
}

#[derive(Debug, Default, PartialEq)]
struct Store {
    data: HashMap<String, String>,
}

#[derive(Debug, PartialEq)]
struct ReplayError {
    line: usize,
}

fn replay(log: &str) -> Result<Store, ReplayError> {
    todo!()
}

fn snapshot(store: &Store) -> String {
    todo!()
}

@@solution
use std::collections::HashMap;

#[derive(Debug, Clone, PartialEq)]
enum Command {
    Get(String),
    Set(String, String),
    Del(String),
    Incr(String),
}

// A compact version of step 1's parser, enough for log records.
fn parse_command(line: &str) -> Option<Command> {
    let (name, rest) = line.split_once(' ')?;
    match name {
        "SET" => {
            let (key, value) = rest.split_once(' ')?;
            (!key.is_empty() && !value.is_empty()).then(|| Command::Set(key.into(), value.into()))
        }
        "DEL" if !rest.is_empty() && !rest.contains(' ') => Some(Command::Del(rest.into())),
        "GET" => Some(Command::Get(rest.into())),
        "INCR" => Some(Command::Incr(rest.into())),
        _ => None,
    }
}

#[derive(Debug, Default, PartialEq)]
struct Store {
    data: HashMap<String, String>,
}

#[derive(Debug, PartialEq)]
struct ReplayError {
    line: usize,
}

fn replay(log: &str) -> Result<Store, ReplayError> {
    let mut store = Store::default();
    let mut pieces: Vec<&str> = log.split('\n').collect();
    pieces.pop(); // after the last '\n': empty, or a torn write
    for (i, record) in pieces.into_iter().enumerate() {
        match parse_command(record) {
            Some(Command::Set(key, value)) => {
                store.data.insert(key, value);
            }
            Some(Command::Del(key)) => {
                store.data.remove(&key);
            }
            _ => return Err(ReplayError { line: i + 1 }),
        }
    }
    Ok(store)
}

fn snapshot(store: &Store) -> String {
    let mut keys: Vec<&String> = store.data.keys().collect();
    keys.sort();
    keys.into_iter().map(|k| format!("SET {k} {}\n", store.data[k])).collect()
}

@@tests
fn store(pairs: &[(&str, &str)]) -> Store {
    Store { data: pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect() }
}

/// Replays SET and DEL in order
#[test]
fn replays() {
    let log = "SET a 1\nSET b two words\nSET a 2\nDEL b\nSET c 3\n";
    assert_eq!(replay(log), Ok(store(&[("a", "2"), ("c", "3")])));
    assert_eq!(replay(""), Ok(Store::default()));
}

/// A torn final record is ignored
#[test]
fn torn_tail() {
    assert_eq!(replay("SET a 1\nSET b 2\nSET c 3"), Ok(store(&[("a", "1"), ("b", "2")])));
    assert_eq!(replay("SET a 1\nSE"), Ok(store(&[("a", "1")])));
}

/// Damage in the middle stops replay at that line
#[test]
fn corrupt_middle() {
    assert_eq!(replay("SET a 1\nSXT b 2\nSET c 3\n"), Err(ReplayError { line: 2 }));
    assert_eq!(replay("SET a 1\n\nSET c 3\n"), Err(ReplayError { line: 2 }));
    assert_eq!(replay("SET a 1\nGET a\n"), Err(ReplayError { line: 2 }), "only changes belong in the log");
}

/// Snapshots are sorted and replay to the same contents
#[test]
fn snapshots() {
    let s = store(&[("parcels:york", "18"), ("depot", "Leeds North"), ("parcels:hull", "7")]);
    let text = snapshot(&s);
    assert_eq!(text, "SET depot Leeds North\nSET parcels:hull 7\nSET parcels:york 18\n");
    assert_eq!(replay(&text), Ok(s));
    assert_eq!(snapshot(&Store::default()), "");
}

@@hint
`log.split('\n')` gives one more piece than there are newlines: the last piece is whatever follows the final `\n` (empty for a clean file, a fragment after a torn write). Drop it with `pop()`, then replay the rest with `enumerate()` for line numbers.

@@hint
For the snapshot, collect the keys, sort them, and `map` each to `format!("SET {k} {}\n", ...)`; `collect::<String>()` joins them.
:::

## Step 4: Serve it over TCP

Now the network. The design follows [Tokio in practice](/learn/professional-rust/tokio-in-practice):

- one Tokio task per connection, so a slow client never holds up the others;
- the shared state in an `Arc<Db>`, with a `std::sync::Mutex` locked inside a **non-async** method, so no lock is ever held across an `.await`;
- the log appended **while the store lock is held**, so the log's order is exactly the order the changes were applied. If two clients' `SET`s could be applied in one order and logged in the other, replay would rebuild a different store. That's the lock-ordering rule from [Locks, atomics and worker pools](/learn/professional-rust/locks-atomics-and-worker-pools): always store, then log.

In this exercise the log is a `Vec<String>` in memory, so the tests can inspect it. In the real server it's the `FileLog` above; because `sync_data` blocks, the real server would hand records to one dedicated log-writer task or thread (which can also do group commit) and reply once it confirms.

Reading lines needs one more defence: a client that sends gigabytes without a newline. `read_line` would keep buffering until memory runs out. The solution below reads through `AsyncReadExt::take`, which stops after a set number of bytes, so a line longer than the limit gets an error and the connection is closed.

:::exercise proj-kv-server The server
Steps 1 and 2 are included (compactly). Write:

- `handle(stream: TcpStream, db: Arc<Db>) -> io::Result<()>`: read lines until the client hangs up. For each line, reply with `db.execute(command)`, or `ERR <message>` for a `ProtocolError`, then `\n`. A line longer than `MAX_LINE` bytes (without its `\n`) gets `ERR line too long` and the connection is closed.
- `serve(listener: TcpListener, db: Arc<Db>)`: accept connections for ever, spawning `handle` for each.

`Db::execute` is provided: it locks the store, applies the command, and appends any record to the log before unlocking.

@@starter
use std::collections::HashMap;
use std::io;
use std::sync::{Arc, Mutex};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};

const MAX_LINE: usize = 2048;

#[derive(Debug, Clone, PartialEq)]
enum Command {
    Get(String),
    Set(String, String),
    Del(String),
    Incr(String),
}

fn parse_command(line: &str) -> Result<Command, String> {
    let line = line.strip_suffix('\r').unwrap_or(line);
    let (name, rest) = line.split_once(' ').unwrap_or((line, ""));
    let key_ok = |k: &str| (1..=64).contains(&k.len()) && k.chars().all(|c| c.is_ascii_alphanumeric() || "_:.-".contains(c));
    let one = |name: &str| match rest.split_whitespace().collect::<Vec<_>>()[..] {
        [k] if key_ok(k) => Ok(k.to_string()),
        [_] => Err("bad key".to_string()),
        _ => Err(format!("wrong number of arguments for {name}")),
    };
    match name.to_ascii_uppercase().as_str() {
        "GET" => one("GET").map(Command::Get),
        "DEL" => one("DEL").map(Command::Del),
        "INCR" => one("INCR").map(Command::Incr),
        "SET" => match rest.split_once(' ') {
            Some((k, v)) if key_ok(k) && !v.is_empty() && v.len() <= 1024 => Ok(Command::Set(k.into(), v.into())),
            _ => Err("usage: SET key value".to_string()),
        },
        "" => Err("empty command".to_string()),
        _ => Err(format!("unknown command {name:?}")),
    }
}

#[derive(Default)]
struct Store {
    data: HashMap<String, String>,
}

impl Store {
    fn apply(&mut self, command: Command) -> (String, Option<String>) {
        match command {
            Command::Get(k) => (self.data.get(&k).map_or("NIL".into(), |v| format!("VALUE {v}")), None),
            Command::Set(k, v) => {
                let record = format!("SET {k} {v}");
                self.data.insert(k, v);
                ("OK".into(), Some(record))
            }
            Command::Del(k) => match self.data.remove(&k) {
                Some(_) => ("DELETED".into(), Some(format!("DEL {k}"))),
                None => ("NIL".into(), None),
            },
            Command::Incr(k) => {
                let current = self.data.get(&k).map_or(Ok(0), |v| v.parse::<i64>());
                match current.ok().and_then(|n| n.checked_add(1)) {
                    Some(n) => {
                        self.data.insert(k.clone(), n.to_string());
                        (format!("VALUE {n}"), Some(format!("SET {k} {n}")))
                    }
                    None => ("ERR value is not an integer or would overflow".into(), None),
                }
            }
        }
    }
}

#[derive(Default)]
struct Db {
    store: Mutex<Store>,
    log: Mutex<Vec<String>>,
}

impl Db {
    /// Applies a command and logs its record, holding the store lock throughout so the log
    /// order matches the order of changes. Not async: no lock is held across an .await.
    fn execute(&self, command: Command) -> String {
        let mut store = self.store.lock().unwrap();
        let (reply, record) = store.apply(command);
        if let Some(record) = record {
            self.log.lock().unwrap().push(record);
        }
        reply
    }
}

async fn handle(stream: TcpStream, db: Arc<Db>) -> io::Result<()> {
    todo!()
}

async fn serve(listener: TcpListener, db: Arc<Db>) {
    todo!()
}

@@solution
use std::collections::HashMap;
use std::io;
use std::sync::{Arc, Mutex};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};

const MAX_LINE: usize = 2048;

#[derive(Debug, Clone, PartialEq)]
enum Command {
    Get(String),
    Set(String, String),
    Del(String),
    Incr(String),
}

fn parse_command(line: &str) -> Result<Command, String> {
    let line = line.strip_suffix('\r').unwrap_or(line);
    let (name, rest) = line.split_once(' ').unwrap_or((line, ""));
    let key_ok = |k: &str| (1..=64).contains(&k.len()) && k.chars().all(|c| c.is_ascii_alphanumeric() || "_:.-".contains(c));
    let one = |name: &str| match rest.split_whitespace().collect::<Vec<_>>()[..] {
        [k] if key_ok(k) => Ok(k.to_string()),
        [_] => Err("bad key".to_string()),
        _ => Err(format!("wrong number of arguments for {name}")),
    };
    match name.to_ascii_uppercase().as_str() {
        "GET" => one("GET").map(Command::Get),
        "DEL" => one("DEL").map(Command::Del),
        "INCR" => one("INCR").map(Command::Incr),
        "SET" => match rest.split_once(' ') {
            Some((k, v)) if key_ok(k) && !v.is_empty() && v.len() <= 1024 => Ok(Command::Set(k.into(), v.into())),
            _ => Err("usage: SET key value".to_string()),
        },
        "" => Err("empty command".to_string()),
        _ => Err(format!("unknown command {name:?}")),
    }
}

#[derive(Default)]
struct Store {
    data: HashMap<String, String>,
}

impl Store {
    fn apply(&mut self, command: Command) -> (String, Option<String>) {
        match command {
            Command::Get(k) => (self.data.get(&k).map_or("NIL".into(), |v| format!("VALUE {v}")), None),
            Command::Set(k, v) => {
                let record = format!("SET {k} {v}");
                self.data.insert(k, v);
                ("OK".into(), Some(record))
            }
            Command::Del(k) => match self.data.remove(&k) {
                Some(_) => ("DELETED".into(), Some(format!("DEL {k}"))),
                None => ("NIL".into(), None),
            },
            Command::Incr(k) => {
                let current = self.data.get(&k).map_or(Ok(0), |v| v.parse::<i64>());
                match current.ok().and_then(|n| n.checked_add(1)) {
                    Some(n) => {
                        self.data.insert(k.clone(), n.to_string());
                        (format!("VALUE {n}"), Some(format!("SET {k} {n}")))
                    }
                    None => ("ERR value is not an integer or would overflow".into(), None),
                }
            }
        }
    }
}

#[derive(Default)]
struct Db {
    store: Mutex<Store>,
    log: Mutex<Vec<String>>,
}

impl Db {
    /// Applies a command and logs its record, holding the store lock throughout so the log
    /// order matches the order of changes. Not async: no lock is held across an .await.
    fn execute(&self, command: Command) -> String {
        let mut store = self.store.lock().unwrap();
        let (reply, record) = store.apply(command);
        if let Some(record) = record {
            self.log.lock().unwrap().push(record);
        }
        reply
    }
}

async fn handle(stream: TcpStream, db: Arc<Db>) -> io::Result<()> {
    let (reader, mut writer) = stream.into_split();
    let mut reader = BufReader::new(reader);
    let mut buf = Vec::new();
    loop {
        buf.clear();
        // Read at most MAX_LINE + 1 bytes, so a missing newline can't use unlimited memory.
        let n = (&mut reader).take(MAX_LINE as u64 + 1).read_until(b'\n', &mut buf).await?;
        if n == 0 {
            return Ok(());
        }
        let complete = buf.last() == Some(&b'\n');
        if complete {
            buf.pop();
        }
        if buf.len() > MAX_LINE {
            writer.write_all(b"ERR line too long\n").await?;
            return Ok(());
        }
        let reply = match std::str::from_utf8(&buf) {
            Ok(line) => match parse_command(line) {
                Ok(command) => db.execute(command),
                Err(message) => format!("ERR {message}"),
            },
            Err(_) => "ERR commands must be UTF-8".to_string(),
        };
        writer.write_all(format!("{reply}\n").as_bytes()).await?;
        if !complete {
            return Ok(()); // the client hung up mid-line
        }
    }
}

async fn serve(listener: TcpListener, db: Arc<Db>) {
    loop {
        if let Ok((stream, _)) = listener.accept().await {
            let db = Arc::clone(&db);
            tokio::spawn(async move {
                let _ = handle(stream, db).await;
            });
        }
    }
}

@@tests
use tokio::io::BufReader as TestReader;

async fn start() -> (std::net::SocketAddr, Arc<Db>, tokio::task::JoinHandle<()>) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    let db = Arc::new(Db::default());
    let server = tokio::spawn(serve(listener, Arc::clone(&db)));
    (addr, db, server)
}

struct Client {
    lines: tokio::io::Lines<TestReader<tokio::net::tcp::OwnedReadHalf>>,
    writer: tokio::net::tcp::OwnedWriteHalf,
}

impl Client {
    async fn connect(addr: std::net::SocketAddr) -> Client {
        let (r, w) = TcpStream::connect(addr).await.unwrap().into_split();
        Client { lines: TestReader::new(r).lines(), writer: w }
    }

    async fn send(&mut self, line: &str) -> Option<String> {
        self.writer.write_all(format!("{line}\n").as_bytes()).await.unwrap();
        self.lines.next_line().await.unwrap()
    }
}

/// Answers commands and errors, line by line
#[tokio::test]
async fn session() {
    let (addr, db, server) = start().await;
    let mut c = Client::connect(addr).await;
    assert_eq!(c.send("SET depot Leeds North").await.as_deref(), Some("OK"));
    assert_eq!(c.send("GET depot").await.as_deref(), Some("VALUE Leeds North"));
    assert_eq!(c.send("INCR scanned\r").await.as_deref(), Some("VALUE 1"));
    assert_eq!(c.send("FLY away").await.as_deref(), Some("ERR unknown command \"FLY\""));
    assert_eq!(c.send("DEL depot").await.as_deref(), Some("DELETED"));
    assert_eq!(c.send("GET depot").await.as_deref(), Some("NIL"));
    assert_eq!(*db.log.lock().unwrap(), vec!["SET depot Leeds North", "SET scanned 1", "DEL depot"]);
    server.abort();
}

/// Clients are served concurrently: an idle connection doesn't block another
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn concurrent_clients() {
    let (addr, _db, server) = start().await;
    let _idle = Client::connect(addr).await;
    let mut busy = Client::connect(addr).await;
    let reply = tokio::time::timeout(std::time::Duration::from_secs(5), busy.send("GET nothing")).await;
    assert_eq!(reply.expect("the second client wasn't served").as_deref(), Some("NIL"));
    server.abort();
}

/// Eight clients incrementing one counter lose no updates, and the log replays to the same value
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn atomic_increments() {
    let (addr, db, server) = start().await;
    let mut clients = tokio::task::JoinSet::new();
    for _ in 0..8 {
        clients.spawn(async move {
            let mut c = Client::connect(addr).await;
            for _ in 0..100 {
                assert!(c.send("INCR parcels").await.unwrap().starts_with("VALUE "));
            }
        });
    }
    clients.join_all().await;
    let mut c = Client::connect(addr).await;
    assert_eq!(c.send("GET parcels").await.as_deref(), Some("VALUE 800"));
    let log = db.log.lock().unwrap();
    assert_eq!(log.len(), 800);
    assert_eq!(log.last().map(|s| s.as_str()), Some("SET parcels 800"), "log order must match apply order");
    server.abort();
}

/// An over-long line gets an error and the connection is closed
#[tokio::test]
async fn line_too_long() {
    let (addr, _db, server) = start().await;
    let mut c = Client::connect(addr).await;
    let long = format!("SET k {}", "x".repeat(5000));
    assert_eq!(c.send(&long).await.as_deref(), Some("ERR line too long"));
    assert_eq!(c.lines.next_line().await.unwrap_or(None), None, "the server should close the connection");
    let mut fresh = Client::connect(addr).await;
    assert_eq!(fresh.send("GET k").await.as_deref(), Some("NIL"), "other clients are unaffected");
    server.abort();
}

@@hint
In `handle`, split the stream (`stream.into_split()`), wrap the read half in a `BufReader`, and loop. For each line, `parse_command`, then `db.execute(command)` or `format!("ERR {message}")`, and write the reply plus `\n`.

@@hint
To limit line length, read with `(&mut reader).take(MAX_LINE as u64 + 1).read_until(b'\n', &mut buf)`: it stops after that many bytes even without a newline. If what you read (minus the `\n`) is longer than `MAX_LINE`, reply `ERR line too long` and return. A read of 0 bytes means the client hung up.

@@hint
`serve` is a loop around `listener.accept().await`, spawning `handle(stream, Arc::clone(&db))` in a new task each time.
:::

## Step 5: Load-test it

A server that passes functional tests can still fall over under load: a lock held too long, a connection leak, latency that explodes at the 99th percentile. Before anyone depends on a service, push it harder than real traffic will, and look at **percentiles**, not averages ([Observability](/learn/backend/observability) explains why the average lies).

Real tools for HTTP services are `oha`, `k6` and `wrk`; for a custom protocol you write a small client. Run the server and the load generator on separate machines for real numbers, and always in release builds; on the Playground both share 4 CPU cores, so treat any timing as a smoke test, not a benchmark.

:::exercise proj-kv-load A load generator
Write `load_test(addr: SocketAddr, clients: usize, ops_per_client: usize) -> io::Result<LoadReport>`:

- open `clients` connections **at the same time** (one Tokio task each);
- each sends `INCR load:counter` `ops_per_client` times, waiting for each reply before sending the next, and records each round trip's latency with `tokio::time::Instant`;
- a reply that doesn't start with `VALUE ` counts as an error;
- afterwards, one more connection sends `GET load:counter` to read the final value.

Return the number of operations, the errors, the final counter value, and the 50th and 99th percentile latencies, using `percentile` (provided: nearest rank on a sorted list).

The tests run your load generator against a small reference server.

@@starter
use std::io;
use std::net::SocketAddr;
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::TcpStream;
use tokio::task::JoinSet;
use tokio::time::Instant;

#[derive(Debug)]
struct LoadReport {
    ops: usize,
    errors: usize,
    final_value: i64,
    p50: Duration,
    p99: Duration,
}

/// Nearest-rank percentile of an ascending list: the value at rank ceil(p/100 * n).
fn percentile(sorted: &[Duration], p: f64) -> Duration {
    if sorted.is_empty() {
        return Duration::ZERO;
    }
    let rank = ((p / 100.0) * sorted.len() as f64).ceil() as usize;
    sorted[rank.clamp(1, sorted.len()) - 1]
}

async fn load_test(addr: SocketAddr, clients: usize, ops_per_client: usize) -> io::Result<LoadReport> {
    todo!()
}

@@solution
use std::io;
use std::net::SocketAddr;
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::TcpStream;
use tokio::task::JoinSet;
use tokio::time::Instant;

#[derive(Debug)]
struct LoadReport {
    ops: usize,
    errors: usize,
    final_value: i64,
    p50: Duration,
    p99: Duration,
}

/// Nearest-rank percentile of an ascending list: the value at rank ceil(p/100 * n).
fn percentile(sorted: &[Duration], p: f64) -> Duration {
    if sorted.is_empty() {
        return Duration::ZERO;
    }
    let rank = ((p / 100.0) * sorted.len() as f64).ceil() as usize;
    sorted[rank.clamp(1, sorted.len()) - 1]
}

async fn request(addr: SocketAddr, line: &str) -> io::Result<String> {
    let (r, mut w) = TcpStream::connect(addr).await?.into_split();
    w.write_all(format!("{line}\n").as_bytes()).await?;
    let mut lines = BufReader::new(r).lines();
    Ok(lines.next_line().await?.unwrap_or_default())
}

async fn one_client(addr: SocketAddr, ops: usize) -> io::Result<(Vec<Duration>, usize)> {
    let (r, mut w) = TcpStream::connect(addr).await?.into_split();
    let mut lines = BufReader::new(r).lines();
    let mut latencies = Vec::with_capacity(ops);
    let mut errors = 0;
    for _ in 0..ops {
        let start = Instant::now();
        w.write_all(b"INCR load:counter\n").await?;
        let reply = lines.next_line().await?.unwrap_or_default();
        latencies.push(start.elapsed());
        if !reply.starts_with("VALUE ") {
            errors += 1;
        }
    }
    Ok((latencies, errors))
}

async fn load_test(addr: SocketAddr, clients: usize, ops_per_client: usize) -> io::Result<LoadReport> {
    let mut set = JoinSet::new();
    for _ in 0..clients {
        set.spawn(one_client(addr, ops_per_client));
    }
    let mut latencies = Vec::new();
    let mut errors = 0;
    while let Some(result) = set.join_next().await {
        let (mut l, e) = result.map_err(io::Error::other)??;
        latencies.append(&mut l);
        errors += e;
    }
    latencies.sort();
    let reply = request(addr, "GET load:counter").await?;
    let final_value = reply.strip_prefix("VALUE ").and_then(|v| v.parse().ok()).unwrap_or(0);
    Ok(LoadReport {
        ops: latencies.len(),
        errors,
        final_value,
        p50: percentile(&latencies, 50.0),
        p99: percentile(&latencies, 99.0),
    })
}

@@tests
use std::collections::HashMap;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use tokio::net::TcpListener;

/// A small reference server: INCR and GET, with a count of connections open at once.
async fn reference_server(fail_every: usize) -> (SocketAddr, Arc<AtomicUsize>) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    let data = Arc::new(Mutex::new(HashMap::<String, i64>::new()));
    let peak = Arc::new(AtomicUsize::new(0));
    let open = Arc::new(AtomicUsize::new(0));
    let served = Arc::new(AtomicUsize::new(0));
    let peak_out = Arc::clone(&peak);
    tokio::spawn(async move {
        loop {
            let (stream, _) = listener.accept().await.unwrap();
            let (data, peak, open, served) = (data.clone(), peak.clone(), open.clone(), served.clone());
            tokio::spawn(async move {
                let now = open.fetch_add(1, Ordering::SeqCst) + 1;
                peak.fetch_max(now, Ordering::SeqCst);
                let (r, mut w) = stream.into_split();
                let mut lines = BufReader::new(r).lines();
                while let Ok(Some(line)) = lines.next_line().await {
                    let reply = match line.split_once(' ') {
                        Some(("INCR", k)) => {
                            let n = served.fetch_add(1, Ordering::SeqCst) + 1;
                            if fail_every > 0 && n % fail_every == 0 {
                                "ERR busy".to_string()
                            } else {
                                let mut d = data.lock().unwrap();
                                let v = d.entry(k.to_string()).or_insert(0);
                                *v += 1;
                                format!("VALUE {v}")
                            }
                        }
                        Some(("GET", k)) => data.lock().unwrap().get(k).map_or("NIL".into(), |v| format!("VALUE {v}")),
                        _ => "ERR".into(),
                    };
                    if w.write_all(format!("{reply}\n").as_bytes()).await.is_err() {
                        break;
                    }
                }
                open.fetch_sub(1, Ordering::SeqCst);
            });
        }
    });
    (addr, peak_out)
}

/// Every operation is counted and the counter matches
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn counts() {
    let (addr, _) = reference_server(0).await;
    let r = load_test(addr, 6, 50).await.unwrap();
    assert_eq!((r.ops, r.errors, r.final_value), (300, 0, 300));
    assert!(r.p50 <= r.p99 && r.p99 > Duration::ZERO, "{r:?}");
}

/// Clients really run at the same time
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn concurrent() {
    let (addr, peak) = reference_server(0).await;
    load_test(addr, 8, 200).await.unwrap();
    assert!(peak.load(Ordering::SeqCst) >= 4, "at most {} connections were open at once", peak.load(Ordering::SeqCst));
}

/// Error replies are counted, not fatal
#[tokio::test]
async fn errors() {
    let (addr, _) = reference_server(10).await;
    let r = load_test(addr, 2, 50).await.unwrap();
    assert_eq!((r.ops, r.errors, r.final_value), (100, 10, 90));
}

/// The provided percentile uses nearest rank
#[test]
fn nearest_rank() {
    let ms: Vec<Duration> = (1..=100).map(Duration::from_millis).collect();
    assert_eq!(percentile(&ms, 50.0), Duration::from_millis(50));
    assert_eq!(percentile(&ms, 99.0), Duration::from_millis(99));
}

@@hint
Write `one_client(addr, ops) -> io::Result<(Vec<Duration>, usize)>` that connects, loops `ops` times (write the command, read one line, push `start.elapsed()`), and counts replies not starting with `VALUE `. Spawn it `clients` times in a `JoinSet`.

@@hint
`join_next()` gives `Result<io::Result<...>, JoinError>`; `result.map_err(io::Error::other)??` unwraps both. Merge the latency lists, `sort()`, and use `percentile`. Read the final value with one more connection and `strip_prefix("VALUE ")`.
:::

## What you've built, and what's missing

You have a concurrent, crash-tolerant network service with a defended parser, a log whose order is guaranteed, tests over real sockets, and a load generator. Run it on your own machine: put the steps into modules of one crate, replace the in-memory log with `FileLog`, add `tokio::signal::ctrl_c()` for graceful shutdown as in [Tokio in practice](/learn/professional-rust/tokio-in-practice), and talk to it with `nc 127.0.0.1 6380`. Then measure it with your load generator in a release build, and profile the busiest path as in [Performance and profiling](/learn/professional-rust/performance-and-profiling).

What production stores add, and where to read about it:

- **Durability with throughput**: a log-writer task doing group commit, so one fsync covers many clients' records.
- **Expiry** (`SET key value EX 60`), with the clock injected so tests don't wait.
- **Snapshots in the background**, so a large snapshot doesn't block writers (Redis forks the process for this).
- **Replication** to a second machine, and the hard question of what happens when the first one dies: that's the field of distributed consensus (Raft, used by etcd and TiKV, is the readable starting point).
- **A binary protocol** with length prefixes (RESP, Redis's protocol, is a good one to read), so values can contain newlines.
- **Metrics**: operations per second, latency percentiles, connections, log size, exported as in [Observability](/learn/backend/observability).
