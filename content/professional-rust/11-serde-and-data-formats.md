---
title: Serde and data formats
summary: Turn Rust types into JSON, TOML and CSV and back with serde, with field attributes, enum representations, custom (de)serialisation, validation after parsing, and formats that change over time.
minutes: 80
kind: lesson
language: rust
crates: true
---

Almost every program exchanges data with something else: a partner's API sends JSON, an operator writes a TOML config file, a warehouse exports a CSV every night, yesterday's version of your own program saved a file that today's version must read. Parsing all of that by hand, as you did in Phase 10, is slow to write and easy to get subtly wrong.

In Python you'd use `json.loads` and then Pydantic or dataclasses to turn dictionaries into typed objects. Rust's answer is **serde** (SERialise/DEserialise): you derive two traits on your types, and serde-compatible format crates (`serde_json`, `toml`, `csv` and dozens more) convert them to and from text. Because the conversion is generated from your types at compile time, it's fast, and the types document the format.

This lesson's examples come from a parcel-delivery company: carriers send tracking events as JSON, the tracking service is configured with TOML, and warehouses upload CSV manifests. The cells use crates the Rust Playground provides, so they run here.

## Derive, then convert

```rust
use serde::{Deserialize, Serialize};

#[derive(Debug, Serialize, Deserialize)]
struct Parcel {
    tracking_number: String,
    weight_grams: u32,
    fragile: bool,
    dimensions_cm: [u16; 3],
}

fn main() -> Result<(), serde_json::Error> {
    let parcel = Parcel {
        tracking_number: "DPX0001182".to_string(),
        weight_grams: 1_250,
        fragile: true,
        dimensions_cm: [30, 20, 15],
    };

    let json = serde_json::to_string(&parcel)?;
    println!("{json}");
    println!("{}", serde_json::to_string_pretty(&parcel)?);

    let back: Parcel = serde_json::from_str(&json)?;
    println!("{back:?}");

    // Wrong types and missing fields are errors with a position, not crashes.
    let bad = r#"{"tracking_number": "DPX1", "weight_grams": "heavy", "fragile": false, "dimensions_cm": [1, 2, 3]}"#;
    println!("{}", serde_json::from_str::<Parcel>(bad).unwrap_err());
    let missing = r#"{"tracking_number": "DPX1"}"#;
    println!("{}", serde_json::from_str::<Parcel>(missing).unwrap_err());
    Ok(())
}
```

`Serialize` and `Deserialize` work for the standard types you'd expect: numbers, `bool`, `String`, `Option`, `Vec`, arrays, tuples, `HashMap` and `BTreeMap` with string keys, and any of your types that derive them. Deserialising checks types as it goes: `"heavy"` can't become a `u32`, and a `u8` field rejects 300. That's already more checking than `json.loads` does.

When you don't know the shape of the data in advance, `serde_json::Value` holds any JSON, and the `json!` macro builds one:

```rust
use serde_json::{json, Value};

fn main() {
    let webhook: Value = serde_json::from_str(r#"{"carrier": "DPX", "events": [{"code": "DL"}], "extra": null}"#).unwrap();
    println!("{}", webhook["carrier"]);
    println!("{:?}", webhook["events"][0]["code"].as_str());
    println!("{:?}", webhook["nothing"]["here"]);      // indexing missing keys gives Null, not a panic

    let reply = json!({ "accepted": true, "count": 1 });
    println!("{reply}");
}
```

`Value` is useful for exploring, logging and passing data through. For data your code actually *uses*, define a struct: the compiler then checks every access, and the structure is written down.

## Field attributes

Real formats rarely match Rust's naming conventions exactly. Attributes adjust the mapping without changing your code:

```rust
use serde::{Deserialize, Serialize};

#[derive(Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]              // tracking_number <-> trackingNumber
struct TrackingUpdate {
    tracking_number: String,
    #[serde(rename = "ts")]                     // this one field has a different name
    timestamp: u64,
    #[serde(default)]                           // missing -> Default::default() (an empty Vec)
    photos: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    signed_by: Option<String>,                  // missing -> None; None isn't written out
    #[serde(skip)]                              // never read or written
    retries: u32,
}

fn main() {
    let text = r#"{"trackingNumber": "DPX0001182", "ts": 1767225600, "carrierNote": "left in porch"}"#;
    let update: TrackingUpdate = serde_json::from_str(text).unwrap();
    println!("{} at {}: photos {:?}, signed by {:?}, retries {}",
        update.tracking_number, update.timestamp, update.photos, update.signed_by, update.retries);
    println!("{}", serde_json::to_string(&update).unwrap());
}
```

Notice what happened to `carrierNote`: nothing. **Unknown fields are ignored by default**, which is usually what you want for data from other systems: when a partner adds a field to their API, your service keeps working. `Option` fields that are missing become `None` without any attribute.

| Attribute | Effect |
| --- | --- |
| `#[serde(rename_all = "camelCase")]` on the type | renames every field (also `snake_case`, `kebab-case`, `SCREAMING_SNAKE_CASE`, ...) |
| `#[serde(rename = "ts")]` | renames one field |
| `#[serde(alias = "trackingNo")]` | also accept another name when reading |
| `#[serde(default)]` or `#[serde(default = "path::to::fn")]` | use a default when missing |
| `#[serde(skip_serializing_if = "Option::is_none")]` | leave it out of the output when the function says so |
| `#[serde(skip)]` | ignore the field entirely (it must implement `Default`) |
| `#[serde(flatten)]` | merge a nested struct's fields into this one |
| `#[serde(deny_unknown_fields)]` on the type | unknown fields become an error |

Use `deny_unknown_fields` for **configuration files** written by people, where an unknown field is almost always a typo (`timout = 30`) that would otherwise be silently ignored. Don't use it for data from other systems.

## Enums and their representations

Enums are where formats differ most, so serde offers four ways to write them. Here's the same carrier event in each:

```rust
use serde::Serialize;

#[derive(Serialize)]
#[serde(rename_all = "snake_case")]
enum External {
    PickedUp { depot: String },
}

#[derive(Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
enum Internal {
    PickedUp { depot: String },
}

#[derive(Serialize)]
#[serde(tag = "type", content = "data", rename_all = "snake_case")]
enum Adjacent {
    PickedUp { depot: String },
}

#[derive(Serialize)]
#[serde(untagged)]
enum Untagged {
    PickedUp { depot: String },
}

fn main() {
    let depot = || "leeds-3".to_string();
    println!("external: {}", serde_json::to_string(&External::PickedUp { depot: depot() }).unwrap());
    println!("internal: {}", serde_json::to_string(&Internal::PickedUp { depot: depot() }).unwrap());
    println!("adjacent: {}", serde_json::to_string(&Adjacent::PickedUp { depot: depot() }).unwrap());
    println!("untagged: {}", serde_json::to_string(&Untagged::PickedUp { depot: depot() }).unwrap());
}
```

| Representation | JSON | When |
| --- | --- | --- |
| externally tagged (the default) | `{"picked_up": {"depot": ...}}` | your own formats; works with every format |
| internally tagged, `tag = "type"` | `{"type": "picked_up", "depot": ...}` | most web APIs and event streams |
| adjacently tagged, `tag`, `content` | `{"type": "picked_up", "data": {...}}` | APIs that wrap a payload |
| untagged | `{"depot": ...}` | when the shape alone tells variants apart; serde tries each in order |

Untagged enums are convenient but have the worst error messages: when nothing matches, the error is only "data did not match any variant of untagged enum". Prefer a tag when you control the format.

Unit variants (no data) are written as plain strings, so an enum is also the right type for a field with a fixed set of values: `enum Currency { GBP, EUR }` reads `"GBP"` and rejects `"USD"`.

## Custom serialisation

Sometimes a field's format needs real code. The carrier sends amounts as decimal strings, like `"12.50"`, but money in this course is an integer number of pence. `#[serde(deserialize_with = "...")]` names a function that reads the field:

```rust
use serde::{Deserialize, Deserializer};

/// "12.50" -> 1250. At most two decimal places; no signs, no thousands separators.
fn pence_from_text(text: &str) -> Result<i64, String> {
    let (pounds, pence) = text.split_once('.').unwrap_or((text, ""));
    let digits = |s: &str| s.bytes().all(|b| b.is_ascii_digit());
    if pounds.is_empty() || !digits(pounds) || !digits(pence) || pence.len() > 2 {
        return Err(format!("{text:?} isn't an amount like 12.50"));
    }
    let pounds: i64 = pounds.parse().map_err(|_| format!("{text:?} is too large"))?;
    let pence: i64 = match pence.len() {
        0 => 0,
        1 => pence.parse::<i64>().unwrap() * 10,     // "12.5" means 12.50
        _ => pence.parse().unwrap(),
    };
    pounds.checked_mul(100).and_then(|p| p.checked_add(pence)).ok_or(format!("{text:?} is too large"))
}

fn deserialize_pence<'de, D: Deserializer<'de>>(deserializer: D) -> Result<i64, D::Error> {
    let text = String::deserialize(deserializer)?;          // first read the field as a String
    pence_from_text(&text).map_err(serde::de::Error::custom) // then convert, reporting errors serde's way
}

#[derive(Debug, Deserialize)]
struct Charge {
    reference: String,
    #[serde(deserialize_with = "deserialize_pence")]
    amount: i64,
}

fn main() {
    for json in [
        r#"{"reference": "SURCHARGE-7", "amount": "12.50"}"#,
        r#"{"reference": "SURCHARGE-8", "amount": "3.5"}"#,
        r#"{"reference": "SURCHARGE-9", "amount": "12.505"}"#,
        r#"{"reference": "SURCHARGE-10", "amount": 12.5}"#,
    ] {
        match serde_json::from_str::<Charge>(json) {
            Ok(c) => println!("{}: {} pence", c.reference, c.amount),
            Err(e) => println!("rejected: {e}"),
        }
    }
}
```

`serialize_with` is the mirror image, and `#[serde(with = "module")]` names a module containing both a `serialize` and a `deserialize` function. For common cases, check the `serde_with` crate before writing your own. For dates and times, the `chrono` and `time` crates implement serde for their types (ISO 8601 text by default); they aren't among this site's crates, so use them on your own machine.

## Validate after parsing

Serde checks *types*: a string is a string. It doesn't know your *rules*: that a tracking number starts with `DPX`, that a weight is positive, that a delivery window ends after it starts. Don't scatter those checks through your code. Deserialise into a "raw" type that mirrors the format, then convert it into your domain type with `TryFrom`, and let serde call that conversion for you with `#[serde(try_from = "...")]`:

```rust
use serde::Deserialize;

#[derive(Deserialize)]
struct RawWindow {
    from_hour: u8,
    to_hour: u8,
}

/// A delivery window that is always valid: 7:00 to 21:00, at least 1 hour long.
#[derive(Debug, Deserialize)]
#[serde(try_from = "RawWindow")]
struct DeliveryWindow {
    from_hour: u8,
    to_hour: u8,
}

impl TryFrom<RawWindow> for DeliveryWindow {
    type Error = String;

    fn try_from(raw: RawWindow) -> Result<Self, Self::Error> {
        if raw.from_hour < 7 || raw.to_hour > 21 {
            return Err(format!("{}:00-{}:00 is outside delivery hours (7-21)", raw.from_hour, raw.to_hour));
        }
        if raw.to_hour <= raw.from_hour {
            return Err(format!("the window ends at {}:00, before it starts", raw.to_hour));
        }
        Ok(DeliveryWindow { from_hour: raw.from_hour, to_hour: raw.to_hour })
    }
}

fn main() {
    for json in [r#"{"from_hour": 9, "to_hour": 12}"#, r#"{"from_hour": 14, "to_hour": 11}"#, r#"{"from_hour": 5, "to_hour": 8}"#] {
        match serde_json::from_str::<DeliveryWindow>(json) {
            Ok(w) => println!("ok: {}:00 to {}:00", w.from_hour, w.to_hour),
            Err(e) => println!("rejected: {e}"),
        }
    }
}
```

Now **any** `DeliveryWindow` in your program is valid, however it was created from JSON, because there's no other way to deserialise one. That's "parse, don't validate" again, from the Phase 10 project and [Resources and API patterns](/learn/professional-rust/resources-and-api-patterns), applied at the boundary where outside data enters.

## TOML for configuration

TOML is the format of `Cargo.toml`, and the usual choice for configuration files written by people. The `toml` crate works with the same derives:

```rust
use serde::Deserialize;

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Config {
    service: Service,
    #[serde(default)]
    carriers: Vec<Carrier>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Service {
    name: String,
    port: u16,
    #[serde(default = "default_workers")]
    workers: usize,
}

fn default_workers() -> usize {
    4
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Carrier {
    code: String,
    secret_env: String,    // the NAME of an environment variable, never the secret itself
}

fn main() {
    let text = r#"
[service]
name = "tracking"
port = 8080

[[carriers]]
code = "DPX"
secret_env = "DPX_WEBHOOK_SECRET"

[[carriers]]
code = "PARCELCO"
secret_env = "PARCELCO_WEBHOOK_SECRET"
"#;
    let config: Config = toml::from_str(text).unwrap();
    println!("{} on port {} with {} workers", config.service.name, config.service.port, config.service.workers);
    for c in &config.carriers {
        println!("carrier {} reads its secret from ${}", c.code, c.secret_env);
    }

    // A typo and an out-of-range port: both caught, with the line and column.
    for bad in ["[service]\nname = \"x\"\nport = 80800\n", "[service]\nname = \"x\"\nport = 80\nworkrs = 8\n"] {
        println!("{}", toml::from_str::<Config>(bad).unwrap_err());
    }
}
```

`[[carriers]]` is TOML's syntax for "one more item in the `carriers` list". The comment on `secret_env` is the real lesson of this cell: configuration files end up in version control and in support tickets, so they name where a secret lives (an environment variable, a secrets manager) rather than containing it.

## CSV for tables

The `csv` crate reads and writes CSV with serde, using the header row to match columns to fields:

```rust
use serde::{Deserialize, Serialize};

#[derive(Debug, Deserialize)]
struct ManifestRow {
    tracking_number: String,
    postcode: String,
    weight_grams: u32,
}

#[derive(Serialize)]
struct Heavy<'a> {
    tracking_number: &'a str,
    kilograms: f64,
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let manifest = "\
tracking_number,postcode,weight_grams
DPX0001182,LS1 4AP,1250
DPX0001183,M1 2WD,31000
DPX0001184,BS1 5TR,heavy
DPX0001185,EH1 1YZ,22000
";
    let mut reader = csv::Reader::from_reader(manifest.as_bytes());
    let mut rows = Vec::new();
    for result in reader.deserialize::<ManifestRow>() {
        match result {
            Ok(row) => rows.push(row),
            Err(e) => {
                let line = e.position().map(|p| p.line()).unwrap_or(0);
                println!("skipping line {line}: {e}");
            }
        }
    }

    let mut writer = csv::Writer::from_writer(Vec::new());
    for row in rows.iter().filter(|r| r.weight_grams > 20_000) {
        println!("{} to {}", row.tracking_number, row.postcode);
        writer.serialize(Heavy { tracking_number: &row.tracking_number, kilograms: row.weight_grams as f64 / 1000.0 })?;
    }
    print!("{}", String::from_utf8(writer.into_inner()?)?);
    Ok(())
}
```

The error includes the record and line number, which is what the warehouse needs to fix its export. Whether to skip bad rows or reject the whole file is a business decision: for a manifest, skipping a parcel silently would be wrong, so a real service would collect the errors and reject the upload with a list of them.

## Formats that change over time

Your program's data outlives its code. Next year's version must still read the files, queue messages and database blobs that this year's version wrote. Plan for it from the first release:

- **Additive changes are cheap.** A new field with `#[serde(default)]` (or of type `Option`) can be read from old data, and old readers ignore it because unknown fields are skipped.
- **Breaking changes need a version.** Renaming a field, changing its type or meaning, or splitting it in two: write a `"version"` field from day one, keep a struct for each old version, and convert old versions into the current type when reading.
- **Read the version first.** Deserialise into a tiny struct with just the `version` field, then deserialise the whole document into the right struct. (Internally tagged enums need a string tag, so `#[serde(tag = "version")]` only works with versions like `"2"`, not `2`.)
- **Never change what an existing version means.** Once version 2 is in the wild, it's frozen.

You'll implement this in the last exercise.

## Common mistakes

- **Floats for money.** `"amount": 12.10` read into an `f64` is 12.0999999.... Use integer minor units, read from a string or an integer.
- **`deny_unknown_fields` on data from partners.** Their next harmless change breaks your service. Keep it for config files.
- **`.unwrap()` on `from_str`.** Input from outside is never guaranteed to parse. Return the error, with context about which file or request it came from.
- **Validating in the wrong place.** If `weight_grams > 0` is checked in three handlers, the fourth will forget. Use `try_from` so an invalid value can't be constructed.
- **No version field.** The day you need one, every existing file lacks it. You can treat "no version" as version 1, but only if you thought about it before writing version 2.
- **Untagged enums for formats you design.** They're slower, ambiguous when two variants have similar shapes, and produce vague errors.

## How it's done at work

Serde is the foundation of Rust data handling: web frameworks deserialise request bodies with it (axum's `Json<T>` extractor, which you'll meet in [Web services with axum and SQLx](/learn/professional-rust/web-services-with-axum-and-sqlx)), configuration crates such as `figment` and `config` build on it, and message formats from JSON to MessagePack, CBOR and Protocol Buffers (via `prost`) plug into the same derives. For embedded devices, `postcard` is a compact binary serde format that works without the standard library.

Reviewers look for: domain types validated at the boundary (`try_from`), money and identifiers in suitable types, sensible defaults for new fields, a version field in anything persisted, tests that parse real sample payloads (saved from the partner's documentation or production logs, with personal data removed), and round-trip tests (`from_str(to_string(x)) == x`) for formats you write.

## Practice

The exercises in this lesson may use `serde`, `serde_json`, `toml` and `csv`.

:::exercise prust-serde-reading Readings from a sensor gateway
A cold-chain monitoring gateway sends fridge temperature readings as JSON with camelCase names:

```json
{"deviceId": "fridge-7", "temperatureC": 4.5, "batteryPct": 81, "tags": ["pharmacy"]}
```

Add serde attributes to `Reading` so that:

- field names are camelCase in JSON (`device_id` is `deviceId`);
- `batteryPct` may be missing (some devices are mains powered), and is left out of the output when it's `None`;
- `tags` may be missing, meaning an empty list, but is always written out.

Then write `parse_reading` and `to_json` (compact JSON, as `serde_json::to_string` produces).

@@starter
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
struct Reading {
    device_id: String,
    temperature_c: f64,
    battery_pct: Option<u8>,
    tags: Vec<String>,
}

fn parse_reading(json: &str) -> Result<Reading, serde_json::Error> {
    todo!()
}

fn to_json(reading: &Reading) -> String {
    todo!()
}

@@solution
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct Reading {
    device_id: String,
    temperature_c: f64,
    #[serde(skip_serializing_if = "Option::is_none")]
    battery_pct: Option<u8>,
    #[serde(default)]
    tags: Vec<String>,
}

fn parse_reading(json: &str) -> Result<Reading, serde_json::Error> {
    serde_json::from_str(json)
}

fn to_json(reading: &Reading) -> String {
    serde_json::to_string(reading).expect("a Reading always serialises")
}

@@tests
/// Reads camelCase names
#[test]
fn reads() {
    let r = parse_reading(r#"{"deviceId": "fridge-7", "temperatureC": 4.5, "batteryPct": 81, "tags": ["pharmacy"]}"#).unwrap();
    assert_eq!(r, Reading { device_id: "fridge-7".into(), temperature_c: 4.5, battery_pct: Some(81), tags: vec!["pharmacy".into()] });
}

/// Missing battery and tags are fine
#[test]
fn optional_fields() {
    let r = parse_reading(r#"{"deviceId": "fridge-9", "temperatureC": -18.0}"#).unwrap();
    assert_eq!(r.battery_pct, None);
    assert!(r.tags.is_empty());
}

/// Writes camelCase, leaves out a missing battery, always writes tags
#[test]
fn writes() {
    let r = Reading { device_id: "fridge-9".into(), temperature_c: 4.0, battery_pct: None, tags: vec![] };
    assert_eq!(to_json(&r), r#"{"deviceId":"fridge-9","temperatureC":4.0,"tags":[]}"#);
    let with_battery = Reading { battery_pct: Some(50), ..r };
    assert_eq!(to_json(&with_battery), r#"{"deviceId":"fridge-9","temperatureC":4.0,"batteryPct":50,"tags":[]}"#);
}

/// Bad values are errors: a battery percentage must fit in a u8
#[test]
fn rejects() {
    assert!(parse_reading(r#"{"deviceId": "x", "temperatureC": 4.5, "batteryPct": 300}"#).is_err());
    assert!(parse_reading(r#"{"deviceId": "x"}"#).is_err());
    assert!(parse_reading(r#"{"device_id": "x", "temperatureC": 4.5}"#).is_err());
}

/// A reading survives a round trip
#[test]
fn round_trip() {
    let r = Reading { device_id: "d".into(), temperature_c: 3.25, battery_pct: Some(9), tags: vec!["a".into(), "b".into()] };
    assert_eq!(parse_reading(&to_json(&r)).unwrap(), r);
}

@@hint
`#[serde(rename_all = "camelCase")]` goes on the struct, just above `struct Reading`. Field attributes go just above each field.

@@hint
`battery_pct` needs `#[serde(skip_serializing_if = "Option::is_none")]` (missing `Option` fields already read as `None`). `tags` needs `#[serde(default)]`.
:::

:::exercise prust-serde-events Tracking events
A carrier sends a parcel's tracking history as a JSON array of events, each with a `"type"` tag:

```json
[{"type": "picked_up", "depot": "Leeds 3"},
 {"type": "in_transit"},
 {"type": "failed_attempt", "reason": "no answer", "retry": true}]
```

Add serde attributes to `Event` so that it reads this format (an internally tagged enum, with snake_case variant names). Then write `track(json: &str) -> Result<String, serde_json::Error>`, which parses the array and describes the **last** event:

| Last event | Text |
| --- | --- |
| none (empty array) | `no scans yet` |
| `PickedUp { depot }` | `collected at <depot>` |
| `InTransit` | `on its way` |
| `FailedAttempt { reason, retry: true }` | `missed (<reason>), trying again` |
| `FailedAttempt { reason, retry: false }` | `returning to sender (<reason>)` |
| `Delivered { signed_by }` | `delivered, signed by <signed_by>` |

@@starter
use serde::Deserialize;

#[derive(Debug, Clone, PartialEq, Deserialize)]
enum Event {
    PickedUp { depot: String },
    InTransit,
    FailedAttempt { reason: String, retry: bool },
    Delivered { signed_by: String },
}

fn track(json: &str) -> Result<String, serde_json::Error> {
    todo!()
}

@@solution
use serde::Deserialize;

#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
enum Event {
    PickedUp { depot: String },
    InTransit,
    FailedAttempt { reason: String, retry: bool },
    Delivered { signed_by: String },
}

fn track(json: &str) -> Result<String, serde_json::Error> {
    let events: Vec<Event> = serde_json::from_str(json)?;
    let text = match events.last() {
        None => "no scans yet".to_string(),
        Some(Event::PickedUp { depot }) => format!("collected at {depot}"),
        Some(Event::InTransit) => "on its way".to_string(),
        Some(Event::FailedAttempt { reason, retry: true }) => format!("missed ({reason}), trying again"),
        Some(Event::FailedAttempt { reason, retry: false }) => format!("returning to sender ({reason})"),
        Some(Event::Delivered { signed_by }) => format!("delivered, signed by {signed_by}"),
    };
    Ok(text)
}

@@tests
/// Describes the last event
#[test]
fn last_event() {
    let json = r#"[{"type": "picked_up", "depot": "Leeds 3"}, {"type": "in_transit"},
                   {"type": "failed_attempt", "reason": "no answer", "retry": true}]"#;
    assert_eq!(track(json).unwrap(), "missed (no answer), trying again");
}

/// Every kind of event
#[test]
fn each_kind() {
    assert_eq!(track(r#"[{"type": "picked_up", "depot": "Hull 1"}]"#).unwrap(), "collected at Hull 1");
    assert_eq!(track(r#"[{"type": "in_transit"}]"#).unwrap(), "on its way");
    assert_eq!(
        track(r#"[{"type": "failed_attempt", "reason": "address not found", "retry": false}]"#).unwrap(),
        "returning to sender (address not found)"
    );
    assert_eq!(track(r#"[{"type": "delivered", "signed_by": "A. Khan"}]"#).unwrap(), "delivered, signed by A. Khan");
}

/// No events yet
#[test]
fn empty() {
    assert_eq!(track("[]").unwrap(), "no scans yet");
}

/// Unknown event types and missing fields are errors
#[test]
fn errors() {
    assert!(track(r#"[{"type": "lost"}]"#).is_err());
    assert!(track(r#"[{"type": "delivered"}]"#).is_err());
    assert!(track(r#"[{"depot": "Leeds 3"}]"#).is_err());
    assert!(track("not json").is_err());
}

@@hint
`#[serde(tag = "type", rename_all = "snake_case")]` above the enum reads `{"type": "picked_up", ...}` into `Event::PickedUp`.

@@hint
`let events: Vec<Event> = serde_json::from_str(json)?;` then `match events.last() { None => ..., Some(Event::PickedUp { depot }) => ..., ... }`. A pattern can match a field's value directly: `Some(Event::FailedAttempt { reason, retry: true })`.
:::

:::exercise prust-serde-invoice Validated invoices
A supplier sends invoices as JSON, with the amount as a decimal string:

```json
{"invoiceId": "INV-7", "amount": "12.50", "currency": "GBP"}
```

Your `Invoice` type stores money as integer pence and must only ever hold valid invoices. `pence_from_text` is written for you. Make deserialisation work in two stages:

1. `RawInvoice` mirrors the JSON. Give it camelCase names, and read `amount` through a function `deserialize_pence` (which you write) using `#[serde(deserialize_with = "deserialize_pence")]`. Turn the `String` error from `pence_from_text` into a serde error with `serde::de::Error::custom`.
2. `Invoice` is built from a `RawInvoice` by `TryFrom`, and deserialised with `#[serde(try_from = "RawInvoice")]`. Reject an id that doesn't start with `INV-` and an amount of 0.

`currency` must be `"GBP"` or `"EUR"` (the `Currency` enum does that already).

@@starter
use serde::{Deserialize, Deserializer};

/// "12.50" -> 1250. At most two decimal places; no signs.
fn pence_from_text(text: &str) -> Result<i64, String> {
    let (pounds, pence) = text.split_once('.').unwrap_or((text, ""));
    let digits = |s: &str| s.bytes().all(|b| b.is_ascii_digit());
    if pounds.is_empty() || !digits(pounds) || !digits(pence) || pence.len() > 2 {
        return Err(format!("{text:?} isn't an amount like 12.50"));
    }
    let pounds: i64 = pounds.parse().map_err(|_| format!("{text:?} is too large"))?;
    let pence: i64 = match pence.len() {
        0 => 0,
        1 => pence.parse::<i64>().unwrap() * 10,
        _ => pence.parse().unwrap(),
    };
    pounds.checked_mul(100).and_then(|p| p.checked_add(pence)).ok_or(format!("{text:?} is too large"))
}

fn deserialize_pence<'de, D: Deserializer<'de>>(deserializer: D) -> Result<i64, D::Error> {
    todo!()
}

#[derive(Debug, Clone, Copy, PartialEq, Deserialize)]
enum Currency {
    GBP,
    EUR,
}

#[derive(Deserialize)]
struct RawInvoice {
    invoice_id: String,
    amount: i64,
    currency: Currency,
}

#[derive(Debug, PartialEq, Deserialize)]
struct Invoice {
    id: String,
    amount_pence: i64,
    currency: Currency,
}

impl TryFrom<RawInvoice> for Invoice {
    type Error = String;

    fn try_from(raw: RawInvoice) -> Result<Self, Self::Error> {
        todo!()
    }
}

@@solution
use serde::{Deserialize, Deserializer};

/// "12.50" -> 1250. At most two decimal places; no signs.
fn pence_from_text(text: &str) -> Result<i64, String> {
    let (pounds, pence) = text.split_once('.').unwrap_or((text, ""));
    let digits = |s: &str| s.bytes().all(|b| b.is_ascii_digit());
    if pounds.is_empty() || !digits(pounds) || !digits(pence) || pence.len() > 2 {
        return Err(format!("{text:?} isn't an amount like 12.50"));
    }
    let pounds: i64 = pounds.parse().map_err(|_| format!("{text:?} is too large"))?;
    let pence: i64 = match pence.len() {
        0 => 0,
        1 => pence.parse::<i64>().unwrap() * 10,
        _ => pence.parse().unwrap(),
    };
    pounds.checked_mul(100).and_then(|p| p.checked_add(pence)).ok_or(format!("{text:?} is too large"))
}

fn deserialize_pence<'de, D: Deserializer<'de>>(deserializer: D) -> Result<i64, D::Error> {
    let text = String::deserialize(deserializer)?;
    pence_from_text(&text).map_err(serde::de::Error::custom)
}

#[derive(Debug, Clone, Copy, PartialEq, Deserialize)]
enum Currency {
    GBP,
    EUR,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct RawInvoice {
    invoice_id: String,
    #[serde(deserialize_with = "deserialize_pence")]
    amount: i64,
    currency: Currency,
}

#[derive(Debug, PartialEq, Deserialize)]
#[serde(try_from = "RawInvoice")]
struct Invoice {
    id: String,
    amount_pence: i64,
    currency: Currency,
}

impl TryFrom<RawInvoice> for Invoice {
    type Error = String;

    fn try_from(raw: RawInvoice) -> Result<Self, Self::Error> {
        if !raw.invoice_id.starts_with("INV-") {
            return Err(format!("invoice id {:?} must start with INV-", raw.invoice_id));
        }
        if raw.amount == 0 {
            return Err("an invoice can't be for 0".to_string());
        }
        Ok(Invoice { id: raw.invoice_id, amount_pence: raw.amount, currency: raw.currency })
    }
}

@@tests
fn parse(json: &str) -> Result<Invoice, serde_json::Error> {
    serde_json::from_str(json)
}

fn with_amount(amount: &str) -> String {
    format!(r#"{{"invoiceId": "INV-7", "amount": "{amount}", "currency": "GBP"}}"#)
}

/// Reads a valid invoice into pence
#[test]
fn valid() {
    let invoice = parse(r#"{"invoiceId": "INV-7", "amount": "12.50", "currency": "GBP"}"#).unwrap();
    assert_eq!(invoice, Invoice { id: "INV-7".into(), amount_pence: 1250, currency: Currency::GBP });
}

/// Whole pounds and one decimal place
#[test]
fn amounts() {
    assert_eq!(parse(&with_amount("3")).unwrap().amount_pence, 300);
    assert_eq!(parse(&with_amount("0.5")).unwrap().amount_pence, 50);
}

/// Bad amounts are rejected, including a JSON number instead of a string
#[test]
fn bad_amounts() {
    for amount in ["12.505", "-1.00", "abc", "", ".50", "1,000.00"] {
        assert!(parse(&with_amount(amount)).is_err(), "{amount:?} should be rejected");
    }
    assert!(parse(r#"{"invoiceId": "INV-7", "amount": 12.5, "currency": "GBP"}"#).is_err());
}

/// The business rules are enforced, with a helpful message
#[test]
fn rules() {
    let e = parse(r#"{"invoiceId": "X-7", "amount": "1.00", "currency": "GBP"}"#).unwrap_err();
    assert!(e.to_string().contains("INV-"), "the message was {e}");
    assert!(parse(&with_amount("0.00")).is_err());
}

/// Only GBP and EUR
#[test]
fn currencies() {
    assert_eq!(parse(r#"{"invoiceId": "INV-1", "amount": "1", "currency": "EUR"}"#).unwrap().currency, Currency::EUR);
    assert!(parse(r#"{"invoiceId": "INV-1", "amount": "1", "currency": "USD"}"#).is_err());
}

@@hint
`deserialize_pence` is two lines: `let text = String::deserialize(deserializer)?;` then `pence_from_text(&text).map_err(serde::de::Error::custom)`.

@@hint
`RawInvoice` needs `#[serde(rename_all = "camelCase")]` and the `deserialize_with` attribute on `amount`. `Invoice` needs `#[serde(try_from = "RawInvoice")]`: then its own field names no longer matter to serde.
:::

:::exercise prust-serde-versions Settings that survive upgrades
A fleet of cold-store monitors saves its settings as JSON. Two versions exist in the field:

```json
{"version": 1, "threshold": 8}
{"version": 2, "threshold_c": 7.5, "alert_email": "ops@coldstore.example", "sample_every_s": 30}
```

Version 1 stored a whole number of degrees, had no alert email and always sampled every 60 seconds. In version 2, `alert_email` is optional and `sample_every_s` defaults to 60 when missing.

Write `load(json: &str) -> Result<Settings, String>` that reads either version into the current `Settings`, and returns an `Err` for a missing or unknown version (or any other parse error). Read the `version` first, then the document as the right struct.

Then write `save(settings: &Settings) -> String` that writes the current format, version 2, so that `load(&save(&s))` gives `s` back.

@@starter
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Serialize)]
struct Settings {
    threshold_c: f64,
    alert_email: Option<String>,
    sample_every_s: u32,
}

fn load(json: &str) -> Result<Settings, String> {
    todo!()
}

fn save(settings: &Settings) -> String {
    todo!()
}

@@solution
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Serialize)]
struct Settings {
    threshold_c: f64,
    alert_email: Option<String>,
    sample_every_s: u32,
}

#[derive(Deserialize)]
struct VersionOnly {
    version: u32,
}

#[derive(Deserialize)]
struct V1 {
    threshold: i32,
}

#[derive(Deserialize)]
struct V2 {
    threshold_c: f64,
    alert_email: Option<String>,
    #[serde(default = "default_sample_every_s")]
    sample_every_s: u32,
}

fn default_sample_every_s() -> u32 {
    60
}

#[derive(Serialize)]
struct Stored<'a> {
    version: u32,
    #[serde(flatten)]
    settings: &'a Settings,
}

fn load(json: &str) -> Result<Settings, String> {
    let v: VersionOnly = serde_json::from_str(json).map_err(|e| format!("can't read the version: {e}"))?;
    match v.version {
        1 => {
            let old: V1 = serde_json::from_str(json).map_err(|e| format!("version 1: {e}"))?;
            Ok(Settings { threshold_c: f64::from(old.threshold), alert_email: None, sample_every_s: 60 })
        }
        2 => {
            let s: V2 = serde_json::from_str(json).map_err(|e| format!("version 2: {e}"))?;
            Ok(Settings { threshold_c: s.threshold_c, alert_email: s.alert_email, sample_every_s: s.sample_every_s })
        }
        other => Err(format!("unsupported settings version {other}")),
    }
}

fn save(settings: &Settings) -> String {
    serde_json::to_string(&Stored { version: 2, settings }).expect("settings always serialise")
}

@@tests
/// Reads version 1, filling in what it didn't have
#[test]
fn version_1() {
    let s = load(r#"{"version": 1, "threshold": 8}"#).unwrap();
    assert_eq!(s, Settings { threshold_c: 8.0, alert_email: None, sample_every_s: 60 });
}

/// Reads version 2, with and without the optional fields
#[test]
fn version_2() {
    let full = r#"{"version": 2, "threshold_c": 7.5, "alert_email": "ops@coldstore.example", "sample_every_s": 30}"#;
    assert_eq!(load(full).unwrap(), Settings { threshold_c: 7.5, alert_email: Some("ops@coldstore.example".into()), sample_every_s: 30 });
    let short = load(r#"{"version": 2, "threshold_c": -18.0}"#).unwrap();
    assert_eq!(short, Settings { threshold_c: -18.0, alert_email: None, sample_every_s: 60 });
}

/// Missing or unknown versions are errors
#[test]
fn bad_versions() {
    assert!(load(r#"{"threshold": 8}"#).is_err());
    assert!(load(r#"{"version": 3, "threshold_c": 1.0}"#).is_err());
    assert!(load(r#"{"version": "2", "threshold_c": 1.0}"#).is_err());
    assert!(load(r#"{"version": 1, "threshold": 8.5}"#).is_err());
    assert!(load("").is_err());
}

/// save writes version 2, and load reads it back
#[test]
fn round_trip() {
    let s = Settings { threshold_c: 5.5, alert_email: Some("a@b.example".into()), sample_every_s: 15 };
    let json = save(&s);
    assert!(json.contains(r#""version":2"#), "saved {json}");
    assert_eq!(load(&json).unwrap(), s);
    let quiet = Settings { alert_email: None, ..s };
    assert_eq!(load(&save(&quiet)).unwrap(), quiet);
}

@@hint
Define three small structs that derive `Deserialize`: one with only `version: u32`, one for version 1 and one for version 2. Unknown fields are ignored, so each can leave out the fields it doesn't need (including `version`).

@@hint
`load` parses the `VersionOnly` struct first, then `match`es on the number and parses the same text again as `V1` or `V2`. Use `#[serde(default = "a_function")]` for `sample_every_s` in V2.

@@hint
For `save`, a struct with `version: u32` and the settings marked `#[serde(flatten)]` writes them all at the same level: `{"version":2,"threshold_c":...}`.
:::

:::quiz prust-serde-check Quick check
? A partner's delivery API adds a new field, `"co2_grams"`, to every event. Your structs don't have it. What happens with serde's defaults?
- [x] Nothing: unknown fields are ignored, so your service keeps working
- [ ] Every event fails to parse
- [ ] The field is added to your struct at run time
> That's why `deny_unknown_fields` belongs on config files you control, not on data from partners.

? Where should the rule "a parcel's weight must be between 1 g and 30 kg" live?
- [ ] In each handler that receives parcels
- [x] In a `TryFrom<RawParcel> for Parcel`, used with `#[serde(try_from = "RawParcel")]`
- [ ] In a comment on the struct
> Then an invalid `Parcel` can't exist anywhere in the program.

? An operator writes `timout_s = 30` in your service's TOML config. What makes the mistake visible?
- [ ] `#[serde(default)]` on the field
- [x] `#[serde(deny_unknown_fields)]` on the config struct
- [ ] Making the field an `Option`
> With it, the typo is an error naming the unknown field. Without it, the typo is ignored and the default timeout silently applies.

? You're designing a new event format for your own message queue. Which enum representation is the best default?
- [ ] Untagged
- [x] Internally tagged, with a `"type"` field
- [ ] Whatever serde does with no attributes is always best
> A tag makes events self-describing and errors clear. Untagged enums guess from the shape.

? Version 1 of a saved file has `"threshold": 8`. Version 2 renames it to `"threshold_c"` and allows decimals. How should version 2 of the program read old files?
- [ ] Rename the field back
- [x] Read the version, deserialise old files into a V1 struct, and convert to the current type
- [ ] Ask users to edit their files
> Keep a struct per frozen version and convert forwards; never change what an existing version means.
:::

## What's next

You can now move data in and out of your programs safely. Next comes [Fearless concurrency](/learn/professional-rust/concurrency): processing many parcels, files or requests at once with threads.
