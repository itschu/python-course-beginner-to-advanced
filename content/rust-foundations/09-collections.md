---
title: Vec, HashMap and HashSet
summary: Rust's equivalents of list, dict and set, how to loop over them without moving them, the entry API, queues, sorted maps and priority queues.
minutes: 60
kind: lesson
language: rust
---

| Python | Rust | Notes |
| --- | --- | --- |
| `list` | `Vec<T>` | Every element has the same type `T` |
| `dict` | `HashMap<K, V>` | `use std::collections::HashMap;` |
| `set` | `HashSet<T>` | `use std::collections::HashSet;` |
| `tuple` | `(A, B, C)` | Fixed size, mixed types |
| fixed-size list | `[T; N]` (array) | Size known at compile time, lives on the stack |
| `collections.deque` | `VecDeque<T>` | Fast push and pop at both ends |
| a dict kept sorted by key (`sortedcontainers.SortedDict`) | `BTreeMap<K, V>` | Keys kept in **sorted** order |
| `heapq` | `BinaryHeap<T>` | Always pops the largest item first |

Python's `dict` (and `OrderedDict`) keep **insertion** order. None of Rust's standard maps does: `HashMap` has no order and `BTreeMap` is sorted. If you need insertion order, the `indexmap` crate provides `IndexMap`.

## Vec

```rust
fn main() {
    let mut goals: Vec<u32> = Vec::new();
    goals.push(2);
    goals.push(0);
    goals.extend([3, 1]);                 // like list.extend

    let odds = vec![2.1, 3.4, 3.6];       // vec! builds one from values
    println!("{goals:?} has {} items", goals.len());
    println!("first {}, last {:?}", goals[0], goals.last());
    println!("contains 3? {}", goals.contains(&3));

    goals.sort();
    println!("sorted {goals:?}");
    goals.reverse();
    println!("popped {:?}, left {goals:?}", goals.pop());
    goals.insert(0, 9);
    goals.remove(1);
    println!("{goals:?}");
    println!("odds {odds:?}");
}
```

Every element must have the same type. If you need a list of different things, use a `Vec` of an enum or of a struct.

## Looping without giving the Vec away

This is where ownership shows up in everyday code. `for x in v` **consumes** the vector: each element moves into `x`, and `v` can't be used afterwards. Usually you want to borrow instead:

```rust
fn main() {
    let mut teams = vec![String::from("Arsenal"), String::from("Chelsea")];

    for team in &teams {                 // borrow: team is a &String
        println!("{team}");
    }

    for team in &mut teams {             // mutable borrow: team is a &mut String
        team.push_str(" FC");
    }

    for (i, team) in teams.iter().enumerate() {
        println!("{i}: {team}");
    }

    for team in teams {                  // consumes teams: each String moves into team
        println!("taking {team}");
    }
    // teams can't be used here any more
}
```

| Loop | Element type | Vec afterwards |
| --- | --- | --- |
| `for x in &v` (or `v.iter()`) | `&T` | still usable |
| `for x in &mut v` (or `v.iter_mut()`) | `&mut T` | still usable, possibly changed |
| `for x in v` (or `v.into_iter()`) | `T` | gone |

## Sorting floats

`f64` can be `NaN` ("not a number"), which isn't less than, equal to or greater than anything, so `vec_of_f64.sort()` doesn't compile. Use `sort_by` with `total_cmp`:

```rust
fn main() {
    let mut odds: Vec<f64> = vec![3.4, 2.1, 3.6, 1.9];
    odds.sort_by(|a, b| a.total_cmp(b));
    println!("{odds:?}");
    odds.sort_by(|a, b| b.total_cmp(a));     // descending
    println!("{odds:?}");

    let mut teams = vec![("Arsenal", 70), ("Chelsea", 74), ("Spurs", 66)];
    teams.sort_by_key(|&(_, points)| std::cmp::Reverse(points));
    println!("{teams:?}");
}
```

## HashMap

```rust
use std::collections::HashMap;

fn main() {
    let mut stock: HashMap<String, u32> = HashMap::new();
    stock.insert("SKU-1001".to_string(), 40);
    stock.insert("SKU-2002".to_string(), 7);

    // get returns an Option: the key might not exist
    match stock.get("SKU-1001") {
        Some(count) => println!("SKU-1001: {count} in stock"),
        None => println!("unknown product"),
    }
    println!("SKU-9999: {}", stock.get("SKU-9999").copied().unwrap_or(0));

    // change a value in place
    if let Some(count) = stock.get_mut("SKU-2002") {
        *count += 12;
    }

    println!("has SKU-1001? {}", stock.contains_key("SKU-1001"));
    for (sku, count) in &stock {
        println!("{sku}: {count}");
    }
}
```

A `HashMap`'s iteration order is **random** (unlike a Python dict, which keeps insertion order). If you need sorted keys, collect them and sort, or use a `BTreeMap`.

## The entry API

Counting things, the job of Python's `Counter` or `dict.get(k, 0) + 1`, uses `entry`:

```rust
use std::collections::HashMap;

fn main() {
    let statuses = [200, 404, 200, 500, 200, 404];
    let mut counts: HashMap<u16, u32> = HashMap::new();
    for code in statuses {
        *counts.entry(code).or_insert(0) += 1;
    }
    let mut codes: Vec<_> = counts.keys().collect();
    codes.sort();
    for code in codes {
        println!("{code}: {}", counts[code]);
    }

    // grouping, like defaultdict(list)
    let orders = [("alice", 1_299), ("bob", 450), ("alice", 3_000)];
    let mut by_customer: HashMap<&str, Vec<u32>> = HashMap::new();
    for (customer, pence) in orders {
        by_customer.entry(customer).or_default().push(pence);
    }
    println!("{:?}", by_customer["alice"]);
}
```

`entry(key)` finds the slot for a key, `or_insert(default)` fills it if it's empty, and you get back a `&mut` to the value. `or_default()` uses the type's default (0, an empty `Vec`, ...).

## HashSet

```rust
use std::collections::HashSet;

fn main() {
    let june: HashSet<&str> = ["alice", "bob", "chen"].into_iter().collect();
    let july: HashSet<&str> = ["bob", "dara"].into_iter().collect();

    let mut returning: Vec<_> = june.intersection(&july).collect();
    returning.sort();
    let mut all: Vec<_> = june.union(&july).collect();
    all.sort();
    let mut lapsed: Vec<_> = june.difference(&july).collect();
    lapsed.sort();
    println!("bought in both months: {returning:?}");
    println!("all customers: {all:?}");
    println!("bought in June only: {lapsed:?}");
    println!("dara in June? {}", june.contains("dara"));
}
```

## The rest of the toolbox

A handful of other collections and `Vec` methods cover most remaining jobs:

```rust
use std::collections::{BTreeMap, BinaryHeap, VecDeque};

fn main() {
    // VecDeque: a queue. push_back to join, pop_front to be served.
    let mut queue: VecDeque<&str> = VecDeque::new();
    queue.push_back("ticket 1");
    queue.push_back("ticket 2");
    queue.push_front("urgent ticket");
    println!("{:?} then {:?}", queue.pop_front(), queue.pop_front());

    // BTreeMap: sorted keys, and range queries over them.
    let mut readings: BTreeMap<u32, f64> = BTreeMap::new();   // seconds -> temperature
    for (t, temp) in [(0, 20.5), (60, 21.0), (120, 21.4), (180, 22.1)] {
        readings.insert(t, temp);
    }
    let first_two_minutes: Vec<_> = readings.range(0..120).collect();
    println!("{first_two_minutes:?}");

    // BinaryHeap: always gives you the largest item next (a priority queue).
    let mut jobs = BinaryHeap::new();
    jobs.push((2, "send newsletter"));
    jobs.push((9, "restore database"));
    jobs.push((5, "rotate logs"));
    println!("{:?}", jobs.pop());

    // Vec methods that change a list in place
    let mut ids = vec![7, 3, 3, 9, 1, 9, 9];
    ids.sort();
    ids.dedup();                         // remove consecutive duplicates
    ids.retain(|&id| id != 7);           // keep only what passes the test
    println!("{ids:?}");
    for batch in ids.chunks(2) {         // fixed-size pieces (the last may be shorter)
        println!("batch {batch:?}");
    }
    let mut big: Vec<u64> = Vec::with_capacity(1_000);   // reserve space up front
    big.push(1);
    println!("len {}, capacity at least {}", big.len(), big.capacity() >= 1_000);
}
```

`with_capacity` matters when you know roughly how many items are coming: a `Vec` that grows one push at a time has to move its contents to a bigger block several times on the way.

## Practice

:::exercise rust-hashmap-requests Requests per IP address
A web server's access log has been parsed into `(ip, status)` pairs. Write `requests_per_ip(log: &[(&str, u16)]) -> HashMap<String, (u32, u32)>` that returns, for each IP address, the total number of requests and how many of them were errors (status 400 or above). Every IP that appears must be in the map, even with 0 errors.

`HashMap` is already imported for you.

@@starter
use std::collections::HashMap;

fn requests_per_ip(log: &[(&str, u16)]) -> HashMap<String, (u32, u32)> {
    todo!()
}

@@solution
use std::collections::HashMap;

fn requests_per_ip(log: &[(&str, u16)]) -> HashMap<String, (u32, u32)> {
    let mut table: HashMap<String, (u32, u32)> = HashMap::new();
    for &(ip, status) in log {
        let entry = table.entry(ip.to_string()).or_insert((0, 0));
        entry.0 += 1;
        if status >= 400 {
            entry.1 += 1;
        }
    }
    table
}

@@tests
/// Counts requests and errors per IP
#[test]
fn counts() {
    let log = [
        ("10.0.0.1", 200),
        ("10.0.0.2", 404),
        ("10.0.0.1", 500),
        ("10.0.0.1", 200),
        ("10.0.0.2", 401),
    ];
    let t = requests_per_ip(&log);
    assert_eq!(t["10.0.0.1"], (3, 1));
    assert_eq!(t["10.0.0.2"], (2, 2));
}

/// An IP with no errors still appears
#[test]
fn no_errors() {
    let t = requests_per_ip(&[("192.168.1.5", 200), ("192.168.1.5", 304)]);
    assert_eq!(t.get("192.168.1.5"), Some(&(2, 0)));
    assert_eq!(t.len(), 1);
}

/// 399 isn't an error but 400 is
#[test]
fn boundary() {
    let t = requests_per_ip(&[("a", 399), ("a", 400)]);
    assert_eq!(t["a"], (2, 1));
}

/// An empty log gives an empty map
#[test]
fn empty() {
    assert!(requests_per_ip(&[]).is_empty());
}

@@hint
`let entry = table.entry(ip.to_string()).or_insert((0, 0));` gives you a `&mut (u32, u32)`. Change its parts with `entry.0 += 1;`.
:::

:::exercise rust-word-frequency Most common word
Write `most_common(text: &str) -> Option<(String, usize)>` that returns the most frequent word (case-insensitive, split on whitespace) and its count. If two words tie, return the one that comes first alphabetically. Return `None` for text with no words.

@@starter
use std::collections::HashMap;

fn most_common(text: &str) -> Option<(String, usize)> {
    todo!()
}

@@solution
use std::collections::HashMap;

fn most_common(text: &str) -> Option<(String, usize)> {
    let mut counts: HashMap<String, usize> = HashMap::new();
    for word in text.split_whitespace() {
        *counts.entry(word.to_lowercase()).or_insert(0) += 1;
    }
    let mut best: Option<(String, usize)> = None;
    for (word, count) in counts {
        let better = match &best {
            None => true,
            Some((best_word, best_count)) => {
                count > *best_count || (count == *best_count && word < *best_word)
            }
        };
        if better {
            best = Some((word, count));
        }
    }
    best
}

@@tests
/// Finds the most common word, ignoring case
#[test]
fn basic() {
    assert_eq!(most_common("Timeout timeout TIMEOUT refused"), Some(("timeout".to_string(), 3)));
}

/// Ties go to the alphabetically first word
#[test]
fn tie() {
    assert_eq!(most_common("retry fail fail retry"), Some(("fail".to_string(), 2)));
}

/// No words gives None
#[test]
fn empty() {
    assert_eq!(most_common("   "), None);
}

@@hint
First count with `*counts.entry(word.to_lowercase()).or_insert(0) += 1;`.

@@hint
Then loop over the counts keeping the best `Option<(String, usize)>`. A word is better if its count is higher, or equal with a smaller word (`word < best_word` compares strings alphabetically).
:::

:::exercise rust-duplicate-invoices Duplicate invoices
An accounts team pays suppliers from a list of invoice numbers. Paying the same invoice twice is an expensive mistake, so before a payment run they want the duplicates. Write `duplicates(invoices: &[&str]) -> Vec<String>` that returns every invoice number that appears **more than once**, each listed once, sorted alphabetically. Invoice numbers are compared exactly as written.

@@starter
use std::collections::HashSet;

fn duplicates(invoices: &[&str]) -> Vec<String> {
    todo!()
}

@@solution
use std::collections::HashSet;

fn duplicates(invoices: &[&str]) -> Vec<String> {
    let mut seen: HashSet<&str> = HashSet::new();
    let mut repeated: HashSet<&str> = HashSet::new();
    for &invoice in invoices {
        if !seen.insert(invoice) {
            repeated.insert(invoice);
        }
    }
    let mut out: Vec<String> = repeated.iter().map(|i| i.to_string()).collect();
    out.sort();
    out
}

@@tests
/// Finds the repeated invoices, sorted
#[test]
fn finds() {
    let invoices = ["INV-104", "INV-101", "INV-104", "INV-102", "INV-101"];
    assert_eq!(duplicates(&invoices), vec!["INV-101".to_string(), "INV-104".to_string()]);
}

/// An invoice that appears three times is listed once
#[test]
fn three_times() {
    assert_eq!(duplicates(&["A", "A", "A"]), vec!["A".to_string()]);
}

/// No duplicates, empty result
#[test]
fn none() {
    assert!(duplicates(&["A", "B", "C"]).is_empty());
    assert!(duplicates(&[]).is_empty());
}

/// Comparison is exact: different case is a different invoice
#[test]
fn exact() {
    assert!(duplicates(&["inv-1", "INV-1"]).is_empty());
}

@@hint
`HashSet::insert` returns `false` if the value was already there. Keep one set of everything seen, and another of the repeats.

@@hint
`.map(|i| i.to_string()).collect()` turns the repeats into a `Vec<String>`; then `.sort()` it.
:::

:::quiz rust-collections-check Quick check
? After `for x in v { ... }`, can you still use `v`?
- [ ] Yes
- [x] No: the loop consumed it
> Loop over `&v` to borrow instead.

? Why doesn't `Vec<f64>::sort()` compile?
- [ ] Floats can't be stored in a Vec
- [x] NaN means floats have no total order, so you must choose one with sort_by
- [ ] sort only works on strings
> `v.sort_by(|a, b| a.total_cmp(b))` sorts floats.

? What is the Rust way to write Python's `counts[k] = counts.get(k, 0) + 1`?
- [x] `*counts.entry(k).or_insert(0) += 1;`
- [ ] `counts[k] += 1;`
- [ ] `counts.get(k) + 1`
> The entry API finds or creates the slot in one lookup.

? In what order does a HashMap iterate?
- [ ] Insertion order
- [ ] Sorted order
- [x] No guaranteed order
> Use a BTreeMap, or collect and sort, when order matters.
:::
