---
title: Reliable firmware
summary: Firmware must run for years without a restart. Panic-free code and overflow, watchdogs, timeouts, saturating fixed-point arithmetic, checksums, power budgets, brownouts, fault logs that survive a reset, safe states and degraded modes, and the functional safety standards.
minutes: 85
kind: lesson
language: rust
---

A crashed web server restarts in a second and someone gets paged. A crashed thermostat, pacemaker or car controller is a real problem, and often nobody is there to press reset. This lesson collects the habits that make firmware dependable.

## 1. Don't panic

In `no_std` firmware a panic usually halts the chip or resets it. Rust code can panic in places that are easy to overlook:

| Panics | Panic-free alternative |
| --- | --- |
| `slice[i]` out of bounds | `slice.get(i)` → `Option` |
| `a + b` overflowing (in debug builds; release builds wrap silently unless `overflow-checks = true`) | `checked_add`, `saturating_add`, `wrapping_add` |
| `x / 0` | `checked_div` |
| `.unwrap()`, `.expect()` | `match`, `if let`, `?`, `unwrap_or` |
| `todo!()`, `unreachable!()` | handle the case |

```rust
fn average_reading(buffer: &[u16], count: usize) -> Option<u16> {
    let window = buffer.get(..count)?;               // None instead of a panic if count is too big
    let sum = window.iter().try_fold(0u32, |acc, &x| acc.checked_add(x as u32))?;
    let avg = sum.checked_div(window.len() as u32)?; // None for an empty window
    u16::try_from(avg).ok()
}

fn main() {
    let samples = [1000, 1010, 990, 1004];
    println!("{:?}", average_reading(&samples, 4));
    println!("{:?}", average_reading(&samples, 10));
    println!("{:?}", average_reading(&samples, 0));
}
```

Clippy can enforce this across a whole crate with lints like `clippy::indexing_slicing`, `clippy::unwrap_used` and `clippy::arithmetic_side_effects`.

Overflow needs a decision in both directions. A release build doesn't panic on overflow, it **wraps**, and a wrapped value is worse than a crash: it's wrong data that looks fine. So either keep the checks on in release (`overflow-checks = true` under `[profile.release]`, as in [Embedded Rust: no_std and the toolchain](/learn/embedded-systems/embedded-rust-and-no-std)), or, better, say what you mean at every place it can happen: `wrapping_*` for counters that are meant to wrap, `checked_*` where overflow is an error to handle, `saturating_*` where clamping to the limit is the safe answer.

## 2. Watchdogs

Even careful code can get stuck: a sensor that never answers, a loop with a bug, a cosmic ray flipping a bit. A **watchdog timer** is a hardware counter that resets the chip unless the program "feeds" it regularly. Feed it only from the main loop, after all the important work has completed, so it proves the whole system is alive:

```python static
from machine import WDT

wdt = WDT(timeout=2000)        # reset if not fed for 2 seconds
while True:
    read_sensors()
    update_outputs()
    wdt.feed()                 # "I'm still alive"
```

The course's MicroPython simulator implements `WDT` too: forget to feed it and the run stops with `WatchdogReset`. After a reset, firmware should check `machine.reset_cause()` and log that a watchdog reset happened, so you find the bug instead of hiding it.

## 3. Timeouts everywhere

Every wait for hardware needs a timeout. A disconnected sensor must not freeze the device:

```rust static
// Embassy: give the sensor 50 ms, then carry on without it
match embassy_time::with_timeout(Duration::from_millis(50), sensor.read()).await {
    Ok(Ok(value)) => use_reading(value),
    Ok(Err(bus_error)) => log_and_retry(bus_error),
    Err(_timeout) => mark_sensor_offline(),
}
```

## 4. Fixed-point arithmetic

The RP2040's Cortex-M0+ has **no floating-point unit**: every `f32` operation is emulated in software, roughly 50 to 100 times slower than an integer operation. Even chips with an FPU often lack fast `f64`. The classic solution is **fixed-point**: store numbers as integers scaled by a power of two.

In **Q16.16** format, a value `v` is stored as the `i32` `v × 65536`: 16 bits for the integer part and 16 for the fraction. Addition is ordinary integer addition. Multiplication needs a wider intermediate and a shift back, and a decision about results that don't fit:

```rust
const FRAC_BITS: u32 = 16;
const ONE: i32 = 1 << FRAC_BITS; // 1.0 in Q16.16

fn to_fixed(v: f32) -> i32 {
    (v * ONE as f32).round() as i32
}

fn to_float(q: i32) -> f64 {
    q as f64 / ONE as f64
}

/// The tempting version: the i64 product can't overflow, but `as i32` silently chops the result.
fn mul_truncating(a: i32, b: i32) -> i32 {
    ((a as i64 * b as i64) >> FRAC_BITS) as i32
}

/// Saturating: a result that doesn't fit becomes the largest (or smallest) Q16.16 value.
fn mul(a: i32, b: i32) -> i32 {
    ((a as i64 * b as i64) >> FRAC_BITS).clamp(i32::MIN as i64, i32::MAX as i64) as i32
}

fn main() {
    let gain = to_fixed(1.25);
    let reading = to_fixed(21.5);
    let offset = to_fixed(-0.75);
    let calibrated = mul(reading, gain) + offset; // 21.5 × 1.25 − 0.75
    println!("{} (exact: {})", to_float(calibrated), 21.5 * 1.25 - 0.75);
    println!("resolution: {}, largest value: {:.5}", to_float(1), to_float(i32::MAX));

    // 200 × 200 = 40,000, which Q16.16 (range about ±32,768) can't hold
    let big = to_fixed(200.0);
    println!("truncating: 200 × 200 = {}", to_float(mul_truncating(big, big)));
    println!("saturating: 200 × 200 = {:.5}", to_float(mul(big, big)));
}
```

Widening to `i64` stops the **multiplication** overflowing, but Q16.16 can only hold about ±32,768, and casting a result that doesn't fit back with `as i32` silently chops off the top bits: 200 × 200 comes out as −25,536, a plausible-looking number with the wrong sign. In a reliability lesson that's the important part. **Saturate** instead (clamp to the largest or smallest value), and choose the format so that saturation never happens in normal operation: if your values can reach 40,000, use fewer fraction bits.

Fixed-point is also the foundation of **quantised neural networks** on microcontrollers, which is exactly what Phase 14 does with int8 weights.

## 5. Checksums: trust no byte

Data arriving over I2C, UART or radio can be corrupted. Many sensors append a **CRC** (cyclic redundancy check) to each reading; Sensirion's popular humidity sensors (SHT3x, SHT4x) use CRC-8 with polynomial `0x31` and initial value `0xFF`. Check it, and discard bad readings:

```text
for each byte:
    crc ^= byte
    repeat 8 times:
        if the top bit of crc is set: crc = (crc << 1) ^ 0x31
        else:                         crc = crc << 1
```

You'll implement it in the exercise. The datasheet's test value: the CRC of `[0xBE, 0xEF]` is `0x92`.

## 6. Power budgets

Battery devices live or die by their average current. A device that's awake for 50 ms every minute and asleep the rest of the time has an average current of:

$$
I_{avg} = \frac{I_{active} \times t_{active} + I_{sleep} \times t_{sleep}}{t_{active} + t_{sleep}}
$$

and lasts about `capacity (mAh) / I_avg (mA)` hours. Which part dominates depends entirely on the numbers, so **compute both**. Here's a logger awake for 50 ms at 25 mA each minute, on two chips:

```rust
fn main() {
    // A soil-moisture logger: measure and send for 50 ms at 25 mA, once a minute
    let (active_ma, active_ms, period_ms) = (25.0, 50.0, 60_000.0);
    for (chip, sleep_ma) in [("low-power MCU asleep at 20 µA", 0.020), ("Pico board in SLEEP, 1.3 mA", 1.3)] {
        let sleep_ms = period_ms - active_ms;
        let active_charge = active_ma * active_ms; // mA·ms per minute
        let sleep_charge = sleep_ma * sleep_ms;
        let average_ma = (active_charge + sleep_charge) / period_ms;
        println!(
            "{chip:<30} active {:>4.0}%  sleep {:>4.0}%  average {average_ma:.3} mA  -> {:.0} days on 2000 mAh",
            100.0 * active_charge / (active_charge + sleep_charge),
            100.0 * sleep_charge / (active_charge + sleep_charge),
            2000.0 / average_ma / 24.0
        );
    }
}
```

With a low-power microcontroller that sleeps at 20 µA, the active and sleep parts are about equal: neither can be ignored, and halving either one helps. (Low-power chips designed for this, often with sleep currents of a few microamps, are what such figures describe; a Pico board can't get near them.) On a Pico board in SLEEP, at about 1.3 mA from the datasheet, sleep is 98% of the charge and shortening the active time is almost pointless. The general rule: the longer the device sleeps between short bursts, the more the sleep current matters, which is why `lightsleep`, `deepsleep`, Embassy's sleeping executor and the choice of chip matter so much. And measure, with a current meter over a whole cycle: datasheet sleep figures exclude everything else on the board, such as regulators, pull-up resistors and sensors left powered.

## 7. Brownouts and power loss

Batteries sag under load, and mains supplies dip when a motor starts. A microcontroller running below its minimum voltage doesn't stop cleanly: it can execute garbage, misread flash or write corrupt data. A **brown-out detector** holds the chip in reset while the supply is too low (the RP2040 has one, with a programmable threshold, on its core supply). Check that it's enabled, and what it actually watches, because sensors, radios and flash chips on the same rail may misbehave before the microcontroller's detector trips. And design for the power disappearing at any instruction: never leave the only copy of important data half-written ([Bootloaders, updates and device security](/learn/embedded-systems/bootloaders-updates-and-device-security) shows how).

## 8. Fault logs that survive a reset

A watchdog reset or a panic that resets the chip hides the evidence. Firmware that runs unattended should leave a note for its next boot: the reset cause, where it panicked, how long it had been up. Options:

- a small region of RAM that the start-up code **doesn't** clear (`cortex-m-rt` leaves the `.uninit` section alone), which survives a reset but not a power cut;
- the RP2040 watchdog's **scratch registers**, which keep their contents through a soft reset (the boot ROM uses some of them, so check which are free);
- flash, for faults that must survive power loss, written rarely because flash wears out.

RAM after a power cut holds random bits, so the record needs a **magic number** and a **checksum**, or the firmware will report nonsense faults on every cold start. On the next boot, read the record, report it in telemetry, and clear it. You'll write one in the exercises.

## 9. Safe states and degraded modes

Decide, for every output, what **safe** means, and make sure it's what happens at power-on, after a watchdog reset and when the firmware detects a fault it can't handle: heater off, motor stopped, valve closed (or open, for a cooling valve), relay de-energised. Hardware should enforce the same state with pull-down or pull-up resistors, so a crashed or unprogrammed chip is safe too.

Between "working" and "safe state" there's often a better option: a **degraded mode**. A thermostat whose sensor has failed can keep the heating at a conservative fixed level and raise an alarm, rather than switching everything off in winter; a pump controller that loses its network keeps running its last schedule. Write the degraded modes down as part of the design, test them by injecting faults ([Finding hardware faults](/learn/embedded-systems/finding-hardware-faults)), and make sure the device reports that it's degraded.

## 10. Functional safety standards

When firmware can hurt someone, how it's developed is regulated. The standards you'll meet:

- **IEC 61508**: functional safety of electrical and electronic systems in general, with four Safety Integrity Levels (SIL 1 to 4) setting how rigorous the development and the hardware must be. Industrial machinery and process control build on it.
- **ISO 26262**: the automotive version, with Automotive Safety Integrity Levels (ASIL A to D).
- **IEC 62304**: the software life cycle for medical devices, with software safety classes A, B and C.

They don't prescribe code; they require a process: hazard analysis, safety requirements traced to design, code and tests, coding standards (MISRA C, and safety-qualified Rust toolchains now exist), reviews, independent verification, and records of all of it. The habits in this lesson (no panics, timeouts, watchdogs, safe states, tests) are what such processes check for.

## 11. Test on the laptop, then on the bench

- **Unit tests** for all logic (state machines, parsers, filters, fixed-point maths) on your laptop, with mocks for hardware ([Registers, HALs and portable drivers](/learn/embedded-systems/registers-hals-and-drivers)).
- **Hardware-in-the-loop** tests on a real board, run by `cargo test` with tools like `probe-rs` and `embedded-test`.
- **Soak tests**: leave it running for days and log resets.

## Practice

:::exercise emb-rs-crc8 Sensirion CRC-8
Write `crc8(data: &[u8]) -> u8` using polynomial `0x31` and initial value `0xFF`, then `check_reading(frame: [u8; 3]) -> Option<u16>`: the first two bytes are a big-endian reading and the third is its CRC. Return the reading if the CRC matches, otherwise `None`.

@@starter
fn crc8(data: &[u8]) -> u8 {
    todo!()
}

fn check_reading(frame: [u8; 3]) -> Option<u16> {
    todo!()
}

@@solution
fn crc8(data: &[u8]) -> u8 {
    let mut crc: u8 = 0xFF;
    for &byte in data {
        crc ^= byte;
        for _ in 0..8 {
            crc = if crc & 0x80 != 0 { (crc << 1) ^ 0x31 } else { crc << 1 };
        }
    }
    crc
}

fn check_reading(frame: [u8; 3]) -> Option<u16> {
    if crc8(&frame[..2]) == frame[2] {
        Some(u16::from_be_bytes([frame[0], frame[1]]))
    } else {
        None
    }
}

@@tests
/// The datasheet's test vector: CRC(0xBE, 0xEF) = 0x92
#[test]
fn datasheet_vector() {
    assert_eq!(crc8(&[0xBE, 0xEF]), 0x92);
}

/// Empty data gives the initial value
#[test]
fn empty() {
    assert_eq!(crc8(&[]), 0xFF);
}

/// A good frame returns the reading
#[test]
fn good_frame() {
    assert_eq!(check_reading([0xBE, 0xEF, 0x92]), Some(0xBEEF));
}

/// A corrupted frame is rejected
#[test]
fn bad_frame() {
    assert_eq!(check_reading([0xBE, 0xEE, 0x92]), None);
    assert_eq!(check_reading([0xBE, 0xEF, 0x93]), None);
}

@@hint
Start with `let mut crc: u8 = 0xFF;`. For each byte, `crc ^= byte;` then 8 times: if the top bit (`crc & 0x80`) is set, `crc = (crc << 1) ^ 0x31`, else `crc <<= 1`. Shifting a `u8` left drops the top bit, which is what you want.
:::

:::exercise emb-rs-fixed-ema A fixed-point filter
Implement an exponential moving average using only integers, for a chip without an FPU. Values are Q16.16 `i32`s and `alpha` is also Q16.16.

- `mul(a: i32, b: i32) -> i32`: Q16.16 multiplication (widen to `i64`, shift right 16), **saturating** at `i32::MIN` and `i32::MAX` instead of wrapping
- `struct Ema { alpha: i32, value: Option<i32> }` with `new(alpha: i32)` and `update(&mut self, sample: i32) -> i32`: the first sample is used as-is; after that `value + alpha × (sample − value)`.

@@starter
const ONE: i32 = 1 << 16;

fn mul(a: i32, b: i32) -> i32 {
    todo!()
}

struct Ema {
    alpha: i32,
    value: Option<i32>,
}

impl Ema {
    fn new(alpha: i32) -> Ema {
        todo!()
    }

    fn update(&mut self, sample: i32) -> i32 {
        todo!()
    }
}

@@solution
const ONE: i32 = 1 << 16;

fn mul(a: i32, b: i32) -> i32 {
    ((a as i64 * b as i64) >> 16).clamp(i32::MIN as i64, i32::MAX as i64) as i32
}

struct Ema {
    alpha: i32,
    value: Option<i32>,
}

impl Ema {
    fn new(alpha: i32) -> Ema {
        Ema { alpha, value: None }
    }

    fn update(&mut self, sample: i32) -> i32 {
        let next = match self.value {
            None => sample,
            Some(v) => v + mul(self.alpha, sample - v),
        };
        self.value = Some(next);
        next
    }
}

@@tests
fn q(v: f64) -> i32 {
    (v * ONE as f64).round() as i32
}

/// Fixed-point multiplication
#[test]
fn multiplies() {
    assert_eq!(mul(q(1.5), q(2.0)), q(3.0));
    assert_eq!(mul(q(-0.5), q(21.5)), q(-10.75));
}

/// No overflow for large intermediate products
#[test]
fn no_overflow() {
    assert_eq!(mul(q(1000.0), q(30.0)), q(30000.0));
}

/// Results too big for Q16.16 saturate instead of wrapping to nonsense
#[test]
fn saturates() {
    assert_eq!(mul(q(200.0), q(200.0)), i32::MAX);
    assert_eq!(mul(q(-200.0), q(200.0)), i32::MIN);
}

/// The EMA moves a fraction alpha toward each sample
#[test]
fn ema() {
    let mut f = Ema::new(q(0.25));
    assert_eq!(f.update(q(20.0)), q(20.0));
    assert_eq!(f.update(q(24.0)), q(21.0));
    assert_eq!(f.update(q(24.0)), q(21.75));
}

@@hint
Compute `(a as i64 * b as i64) >> 16`, then `.clamp(i32::MIN as i64, i32::MAX as i64)` before casting back with `as i32`. Without the `i64`, `1000.0 × 30.0` overflows the intermediate; without the clamp, `200.0 × 200.0` wraps.
:::

:::exercise emb-rs-battery-life Battery life
Write `battery_life_days(capacity_mah: f32, active_ma: f32, active_ms: u32, sleep_ua: f32, period_s: u32) -> f32`: the device wakes for `active_ms` milliseconds every `period_s` seconds, drawing `active_ma` milliamps, and sleeps the rest of the period drawing `sleep_ua` **micro**amps. Return the battery life in days.

Then write `sleep_share(active_ma, active_ms, sleep_ua, period_s) -> f32`: the fraction (0 to 1) of each period's charge that's used while asleep, which tells you where to spend your effort.

@@starter
fn battery_life_days(capacity_mah: f32, active_ma: f32, active_ms: u32, sleep_ua: f32, period_s: u32) -> f32 {
    todo!()
}

fn sleep_share(active_ma: f32, active_ms: u32, sleep_ua: f32, period_s: u32) -> f32 {
    todo!()
}

@@solution
fn battery_life_days(capacity_mah: f32, active_ma: f32, active_ms: u32, sleep_ua: f32, period_s: u32) -> f32 {
    let period_ms = period_s as f32 * 1000.0;
    let active = active_ms as f32;
    let sleep = period_ms - active;
    let average_ma = (active_ma * active + sleep_ua / 1000.0 * sleep) / period_ms;
    capacity_mah / average_ma / 24.0
}

fn sleep_share(active_ma: f32, active_ms: u32, sleep_ua: f32, period_s: u32) -> f32 {
    let active_charge = active_ma * active_ms as f32;
    let sleep_charge = sleep_ua / 1000.0 * (period_s as f32 * 1000.0 - active_ms as f32);
    sleep_charge / (active_charge + sleep_charge)
}

@@tests
fn close(a: f32, b: f32) -> bool {
    (a - b).abs() / b < 1e-4
}

/// Always awake: 1000 mAh at 25 mA is 40 hours
#[test]
fn always_on() {
    assert!(close(battery_life_days(1000.0, 25.0, 1000, 0.0, 1), 40.0 / 24.0));
}

/// A sensor node waking 50 ms per minute
#[test]
fn duty_cycled() {
    // average = (25 × 50 + 0.02 × 59950) / 60000 ≈ 0.04083 mA
    let days = battery_life_days(1000.0, 25.0, 50, 20.0, 60);
    assert!(close(days, 1000.0 / ((25.0 * 50.0 + 0.02 * 59950.0) / 60000.0) / 24.0), "got {days}");
}

/// Sleep current matters
#[test]
fn sleep_current_matters() {
    let good = battery_life_days(1000.0, 25.0, 50, 20.0, 60);
    let leaky = battery_life_days(1000.0, 25.0, 50, 500.0, 60);
    assert!(good > 2.0 * leaky);
}

/// Which part dominates depends on the numbers
#[test]
fn shares() {
    let low_power = sleep_share(25.0, 50, 20.0, 60);
    assert!((low_power - 1199.0 / 2449.0).abs() < 1e-4, "got {low_power}: about half");
    let pico = sleep_share(25.0, 50, 1300.0, 60);
    assert!(pico > 0.98, "got {pico}: sleep dominates");
    let rare_wake = sleep_share(25.0, 50, 20.0, 3600);
    assert!(rare_wake > 0.98, "got {rare_wake}: waking hourly, sleep dominates even at 20 µA");
    assert_eq!(sleep_share(25.0, 1000, 20.0, 1), 0.0);
}

@@hint
Work in milliseconds and milliamps: convert `sleep_ua` to mA by dividing by 1000. The average current is the time-weighted average; hours = capacity / average; days = hours / 24. For `sleep_share`, compute the charge in each part (current × time) and divide the sleep part by the total.
:::

:::exercise emb-rs-fault-record A fault record that survives a reset
Write the record a device leaves in uncleared RAM before it resets, so the next boot can report what happened. It's 16 bytes:

| Bytes | Content |
| --- | --- |
| 0-3 | the magic number `b"FLT1"` |
| 4 | the cause: 1 panic, 2 watchdog, 3 brown-out, 4 assertion |
| 5 | 0 |
| 6-7 | the source line, `u16` little-endian |
| 8-11 | uptime in seconds, `u32` little-endian |
| 12-13 | the boot count, `u16` little-endian |
| 14 | 0 |
| 15 | the Sensirion CRC-8 (given) of bytes 0 to 14 |

Write `encode(&self) -> [u8; 16]` and `decode(bytes: &[u8; 16]) -> Option<FaultRecord>`, which returns `None` for anything that isn't a valid record: a wrong magic number, a wrong CRC, an unknown cause, or a non-zero reserved byte. Power-on RAM is random, so `decode` must reject garbage.

@@starter
fn crc8(data: &[u8]) -> u8 {
    let mut crc: u8 = 0xFF;
    for &byte in data {
        crc ^= byte;
        for _ in 0..8 {
            crc = if crc & 0x80 != 0 { (crc << 1) ^ 0x31 } else { crc << 1 };
        }
    }
    crc
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Cause {
    Panic = 1,
    Watchdog = 2,
    Brownout = 3,
    Assertion = 4,
}

#[derive(Debug, PartialEq)]
struct FaultRecord {
    cause: Cause,
    line: u16,
    uptime_s: u32,
    boot_count: u16,
}

impl FaultRecord {
    fn encode(&self) -> [u8; 16] {
        todo!()
    }

    fn decode(bytes: &[u8; 16]) -> Option<FaultRecord> {
        todo!()
    }
}

@@solution
fn crc8(data: &[u8]) -> u8 {
    let mut crc: u8 = 0xFF;
    for &byte in data {
        crc ^= byte;
        for _ in 0..8 {
            crc = if crc & 0x80 != 0 { (crc << 1) ^ 0x31 } else { crc << 1 };
        }
    }
    crc
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Cause {
    Panic = 1,
    Watchdog = 2,
    Brownout = 3,
    Assertion = 4,
}

#[derive(Debug, PartialEq)]
struct FaultRecord {
    cause: Cause,
    line: u16,
    uptime_s: u32,
    boot_count: u16,
}

impl FaultRecord {
    fn encode(&self) -> [u8; 16] {
        let mut b = [0u8; 16];
        b[0..4].copy_from_slice(b"FLT1");
        b[4] = self.cause as u8;
        b[6..8].copy_from_slice(&self.line.to_le_bytes());
        b[8..12].copy_from_slice(&self.uptime_s.to_le_bytes());
        b[12..14].copy_from_slice(&self.boot_count.to_le_bytes());
        b[15] = crc8(&b[..15]);
        b
    }

    fn decode(bytes: &[u8; 16]) -> Option<FaultRecord> {
        if &bytes[0..4] != b"FLT1" || crc8(&bytes[..15]) != bytes[15] || bytes[5] != 0 || bytes[14] != 0 {
            return None;
        }
        let cause = match bytes[4] {
            1 => Cause::Panic,
            2 => Cause::Watchdog,
            3 => Cause::Brownout,
            4 => Cause::Assertion,
            _ => return None,
        };
        Some(FaultRecord {
            cause,
            line: u16::from_le_bytes([bytes[6], bytes[7]]),
            uptime_s: u32::from_le_bytes([bytes[8], bytes[9], bytes[10], bytes[11]]),
            boot_count: u16::from_le_bytes([bytes[12], bytes[13]]),
        })
    }
}

@@tests
fn sample() -> FaultRecord {
    FaultRecord { cause: Cause::Watchdog, line: 412, uptime_s: 3_600_000, boot_count: 17 }
}

/// The layout matches the table
#[test]
fn layout() {
    let b = sample().encode();
    assert_eq!(&b[0..4], b"FLT1");
    assert_eq!(b[4], 2);
    assert_eq!(&b[6..8], &412u16.to_le_bytes());
    assert_eq!(&b[8..12], &3_600_000u32.to_le_bytes());
    assert_eq!(&b[12..14], &17u16.to_le_bytes());
    assert_eq!((b[5], b[14]), (0, 0));
    assert_eq!(b[15], crc8(&b[..15]));
}

/// Encode then decode gives the record back, for every cause
#[test]
fn round_trip() {
    for cause in [Cause::Panic, Cause::Watchdog, Cause::Brownout, Cause::Assertion] {
        let r = FaultRecord { cause, line: u16::MAX, uptime_s: u32::MAX, boot_count: 0 };
        assert_eq!(FaultRecord::decode(&r.encode()), Some(r));
    }
}

/// Any single flipped bit is rejected
#[test]
fn bit_flips() {
    let good = sample().encode();
    for i in 0..16 {
        for bit in 0..8 {
            let mut b = good;
            b[i] ^= 1 << bit;
            assert_eq!(FaultRecord::decode(&b), None, "byte {i} bit {bit} flipped");
        }
    }
}

/// Random power-on RAM is (almost always) rejected
#[test]
fn garbage() {
    let mut x: u64 = 0x9E37_79B9_7F4A_7C15;
    let mut accepted = 0;
    for _ in 0..10_000 {
        let mut b = [0u8; 16];
        for byte in b.iter_mut() {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            *byte = x as u8;
        }
        if FaultRecord::decode(&b).is_some() {
            accepted += 1;
        }
    }
    assert_eq!(accepted, 0);
    assert_eq!(FaultRecord::decode(&[0u8; 16]), None);
    assert_eq!(FaultRecord::decode(&[0xFF; 16]), None);
}

/// A valid CRC with an unknown cause or a non-zero reserved byte is still rejected
#[test]
fn unknown_values() {
    for (index, value) in [(4, 9u8), (5, 1), (14, 7)] {
        let mut b = sample().encode();
        b[index] = value;
        b[15] = crc8(&b[..15]);
        assert_eq!(FaultRecord::decode(&b), None, "byte {index} = {value}");
    }
}

@@hint
Build the array with `copy_from_slice` and `to_le_bytes`, and compute the CRC last over `&b[..15]`.

@@hint
In `decode`, check the magic number, the CRC and the reserved bytes first, then turn the cause byte into a `Cause` with a `match` whose `_` arm returns `None`.
:::

:::quiz emb-reliable-check Quick check
? Which of these can panic? (choose all that apply)
- [x] `buffer[i]`
- [x] `value.unwrap()`
- [ ] `buffer.get(i)`
- [ ] `a.saturating_add(b)`
> `get` returns an Option and saturating arithmetic never panics.

? When should firmware feed the watchdog?
- [ ] In a timer interrupt, every 10 ms
- [x] In the main loop, after the important work has completed
- [ ] Once at startup
> Feeding it from an interrupt would keep a frozen main loop alive.

? Why use fixed-point arithmetic on an RP2040?
- [x] It has no floating-point unit, so floats are emulated and slow
- [ ] Floats are inaccurate
- [ ] Rust doesn't support f32 in no_std
> f32 works, just much more slowly; integers are fast everywhere.

? A sensor node wakes for 50 ms at 25 mA every minute and sleeps at 20 µA. Which part of its battery use should you work on?
- [ ] Only the sleep current, because it's asleep 99.9% of the time
- [ ] Only the active current, because it's 1,000 times larger
- [x] Both: compute the charge in each (1,250 against 1,199 mA·ms per minute), and they're about equal
> Neither part can be assumed to dominate. Multiply current by time for each and compare.

? A thermostat's temperature sensor fails in winter. What should the firmware do?
- [ ] Reset with the watchdog until the sensor comes back
- [ ] Switch the heating off: that's the safe state
- [x] Enter a documented degraded mode (for example a conservative fixed heating level), raise an alarm and keep reporting
> The safe state is the last resort. A degraded mode keeps doing the job as well as it safely can, and tells someone.

? After every power cut, a device's telemetry reports a "panic at line 61,423" from the previous run. What's wrong?
- [ ] The firmware panics just before every power cut
- [x] The fault record in RAM has no magic number and checksum, so random power-on RAM contents are read as a record
- [ ] The watchdog is too short
> RAM survives a reset but not a power cut. Validate the record before believing it.
:::

## What's next

A reliable device still needs updating in the field, which is where many fleets get bricked. [Bootloaders, updates and device security](/learn/embedded-systems/bootloaders-updates-and-device-security) covers doing it safely.
