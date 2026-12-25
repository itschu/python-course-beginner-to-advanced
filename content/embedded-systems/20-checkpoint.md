---
title: "Checkpoint: Embedded Systems"
summary: Electronics, MicroPython, buses, control, embedded Rust, concurrency, updates and connectivity, tested together.
minutes: 100
kind: checkpoint
language: rust
---

The quiz covers the whole phase; the exercises are firmware logic in Rust, written the way you would for a real device: no heap, no panics, testable on a laptop.

:::quiz emb-cp-quiz Concepts
? A red LED (forward voltage 2.0 V) should draw about 5 mA from a 3.3 V pin. Which resistor?
- [ ] 33 Ω
- [x] 270 Ω (260 Ω rounded up to a standard value)
- [ ] 10 kΩ
> (3.3 − 2.0) / 0.005 = 260 Ω; the next E12 value up is 270 Ω.

? Which protocol would you choose for 5 sensors on two wires?
- [x] I2C
- [ ] SPI
- [ ] UART
> I2C devices share SDA and SCL and are selected by address.

? An MPU-6050 register pair reads 0xC000 at the ±2 g range. What acceleration is that?
- [ ] 3 g
- [x] −1 g
- [ ] 0.75 g
> 0xC000 as a signed 16-bit number is −16384, and 16384 counts = 1 g.

? Why is an interrupt handler a bad place to log a message over UART?
- [ ] UART is too fast
- [x] It's slow and may allocate memory; handlers should only record the event
- [ ] UART can't be used with interrupts
> Set a flag or push to a queue; let the main loop do the slow work.

? Which are good reasons to put device logic in a pure state machine? (choose all that apply)
- [x] It can be unit tested without hardware
- [x] Every state and transition is explicit
- [x] The compiler checks that every state/event combination is handled
- [ ] It removes the need for a watchdog
> A watchdog guards against everything you didn't anticipate.

? Which statement about `#![no_std]` is true?
- [ ] You can't use iterators
- [x] You can use core (Option, Result, iterators, slices, traits) but not std's OS features
- [ ] You must write everything in unsafe Rust
> Most everyday Rust works without std.
:::

:::quiz emb-cp-advanced Buses, control, concurrency and the field
? A sensor board's I2C lines both read 3.3 V on a multimeter with nothing happening, but `scan()` finds no devices. What's the most useful next step?
- [ ] Replace the sensor
- [x] Capture a scan with a logic analyser and see whether the address is sent and whether anything acknowledges it
- [ ] Add stronger pull-up resistors
> The meter has shown power and pull-ups are fine. Now you need to see the conversation: the wrong address, swapped wires or a dead device each look different on a decoder.

? Two CAN nodes start a frame at the same moment, with identifiers 0x120 and 0x0F0. What happens?
- [ ] Both frames collide and both nodes retry later
- [x] 0x0F0 wins arbitration without delay, because its first differing bit is dominant (0); the other node stops sending and becomes a receiver
- [ ] 0x120 wins, because it's the larger number
> On CAN the lower identifier is the higher priority, and arbitration loses no time.

? An incubator's heater runs at 100% for twenty minutes while warming up, then the chamber overshoots its setpoint by 3 °C. What do you suspect in the PID controller?
- [ ] The derivative gain is too high
- [x] Integral windup: the integral kept growing while the output was saturated; add anti-windup
- [ ] The sample time is too short
> A saturated output with a still-growing integral is the classic cause of overshoot after a long warm-up.

? Vendor C code says `uint8_t a = 200, b = 100; if (a + b > 255) { ... }`. Does the branch run?
- [x] Yes: both are promoted to `int` before the addition, so the sum is 300
- [ ] No: the sum wraps to 44 in 8 bits
- [ ] It's undefined behaviour
> Integer promotion: arithmetic on small types happens in `int`. Only storing the result back into a `uint8_t` would wrap it.

? An RP2040 interrupt handler and the main loop both update a shared counter, and `fetch_add` doesn't compile. Which fix is sound?
- [ ] Declare the counter `volatile`
- [ ] Use `AtomicU32::load` and `store` from both sides
- [x] A critical section around each update, or restructure so only one side ever writes
> The Cortex-M0+ has atomic loads and stores but no compare-and-swap, so a read-modify-write from two sides needs a critical section or a single-writer design.

? A high-priority task misses deadlines only when a long medium-priority job runs, although it never shares anything with that job. It does share a lock with a low-priority task. What fixes it?
- [x] A mutex with priority inheritance (or a priority ceiling) for that lock
- [ ] Raising the medium task's priority
- [ ] A binary semaphore instead of the mutex
> That's priority inversion, the Mars Pathfinder bug: the low task holding the lock can't run while the medium job does.

? A fleet update must survive power cuts and broken releases. Which design does?
- [ ] Download over the running image, then check a CRC
- [x] Download into the second slot, verify its signature, boot it on trial, and roll back unless the new image confirms itself after a self-test
- [ ] Download into the second slot and switch to it permanently once its CRC matches
> Never touch the running image; verify authenticity, not just integrity; and keep a way back until the new image proves itself.

? Your dashboard can't tell a sensor that has died from one with nothing new to report. What MQTT feature fixes that?
- [ ] QoS 2
- [x] A retained last will of "offline" on the device's status topic, with a retained "online" published after each connection, and a keep-alive
- [ ] A shorter topic name
> The broker publishes the will when the connection dies, so the status topic always tells the truth.
:::

:::exercise emb-cp-ring-buffer A ring buffer for the main loop
The main loop often keeps its own queue of work: commands to process, log lines to send. Write `RingBuffer<const N: usize>` holding `u8`s in a `[u8; N]` with no heap:

- `new() -> Self`
- `push(&mut self, byte: u8) -> bool`: false (and nothing stored) if full
- `pop(&mut self) -> Option<u8>`: the oldest byte
- `len(&self) -> usize`, `is_empty(&self) -> bool`

Use a `head` index, a `tail` index and a `len` counter, wrapping with `% N`.

This design is for **one** context. Both `push` and `pop` change the shared `len`, and both take `&mut self`, so an interrupt handler and the main loop can't share it safely without a critical section around every call. For that, use the single-producer, single-consumer design from [Interrupt-safe data and DMA](/learn/embedded-systems/interrupt-safe-data-and-dma), in which each side writes only its own index.

@@starter
struct RingBuffer<const N: usize> {
    data: [u8; N],
    head: usize,
    tail: usize,
    len: usize,
}

impl<const N: usize> RingBuffer<N> {
    fn new() -> Self {
        todo!()
    }

    fn push(&mut self, byte: u8) -> bool {
        todo!()
    }

    fn pop(&mut self) -> Option<u8> {
        todo!()
    }

    fn len(&self) -> usize {
        todo!()
    }

    fn is_empty(&self) -> bool {
        todo!()
    }
}

@@solution
struct RingBuffer<const N: usize> {
    data: [u8; N],
    head: usize,
    tail: usize,
    len: usize,
}

impl<const N: usize> RingBuffer<N> {
    fn new() -> Self {
        RingBuffer { data: [0; N], head: 0, tail: 0, len: 0 }
    }

    fn push(&mut self, byte: u8) -> bool {
        if self.len == N {
            return false;
        }
        self.data[self.tail] = byte;
        self.tail = (self.tail + 1) % N;
        self.len += 1;
        true
    }

    fn pop(&mut self) -> Option<u8> {
        if self.len == 0 {
            return None;
        }
        let byte = self.data[self.head];
        self.head = (self.head + 1) % N;
        self.len -= 1;
        Some(byte)
    }

    fn len(&self) -> usize {
        self.len
    }

    fn is_empty(&self) -> bool {
        self.len == 0
    }
}

@@tests
/// First in, first out
#[test]
fn fifo() {
    let mut rb: RingBuffer<4> = RingBuffer::new();
    assert!(rb.push(1) && rb.push(2) && rb.push(3));
    assert_eq!(rb.pop(), Some(1));
    assert_eq!(rb.pop(), Some(2));
    assert_eq!(rb.len(), 1);
}

/// A full buffer refuses new bytes
#[test]
fn full() {
    let mut rb: RingBuffer<2> = RingBuffer::new();
    assert!(rb.push(7));
    assert!(rb.push(8));
    assert!(!rb.push(9));
    assert_eq!(rb.pop(), Some(7));
    assert_eq!(rb.pop(), Some(8));
    assert_eq!(rb.pop(), None);
}

/// Wraps around many times
#[test]
fn wraps() {
    let mut rb: RingBuffer<3> = RingBuffer::new();
    for i in 0..100u8 {
        assert!(rb.push(i));
        assert_eq!(rb.pop(), Some(i));
    }
    assert!(rb.is_empty());
}

@@hint
Write at `tail` and read at `head`, advancing each with `(index + 1) % N`. The `len` counter tells full (`len == N`) from empty (`len == 0`), since `head == tail` in both cases.
:::

:::exercise emb-cp-frame Parse a sensor packet
A wireless sensor sends 8-byte packets: `[0xAA, id, temp_hi, temp_lo, humidity, battery, seq, crc]`.

- byte 0 must be the start byte `0xAA`
- temperature is a big-endian `i16` in hundredths of a degree
- humidity is a `u8` percentage (must be at most 100)
- battery is a `u8` in **20 mV steps**, so `165` means 3300 mV
- `crc` is the Sensirion CRC-8 (poly `0x31`, init `0xFF`) of bytes 0 to 6

Write `parse_packet(p: &[u8]) -> Result<Reading, PacketError>`. Check, in this order: length (exactly 8), start byte, CRC, humidity. Never panic, whatever the input.

@@starter
#[derive(Debug, PartialEq)]
struct Reading {
    id: u8,
    temperature_c: f32,
    humidity: u8,
    battery_mv: u16,
    seq: u8,
}

#[derive(Debug, PartialEq)]
enum PacketError {
    WrongLength(usize),
    BadStart(u8),
    BadCrc { expected: u8, got: u8 },
    BadHumidity(u8),
}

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

fn parse_packet(p: &[u8]) -> Result<Reading, PacketError> {
    todo!()
}

@@solution
#[derive(Debug, PartialEq)]
struct Reading {
    id: u8,
    temperature_c: f32,
    humidity: u8,
    battery_mv: u16,
    seq: u8,
}

#[derive(Debug, PartialEq)]
enum PacketError {
    WrongLength(usize),
    BadStart(u8),
    BadCrc { expected: u8, got: u8 },
    BadHumidity(u8),
}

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

fn parse_packet(p: &[u8]) -> Result<Reading, PacketError> {
    let &[start, id, t_hi, t_lo, humidity, battery, seq, crc] = p else {
        return Err(PacketError::WrongLength(p.len()));
    };
    if start != 0xAA {
        return Err(PacketError::BadStart(start));
    }
    let expected = crc8(&p[..7]);
    if expected != crc {
        return Err(PacketError::BadCrc { expected, got: crc });
    }
    if humidity > 100 {
        return Err(PacketError::BadHumidity(humidity));
    }
    Ok(Reading {
        id,
        temperature_c: i16::from_be_bytes([t_hi, t_lo]) as f32 / 100.0,
        humidity,
        battery_mv: battery as u16 * 20,
        seq,
    })
}

@@tests
fn packet(body: [u8; 7]) -> Vec<u8> {
    let mut p = body.to_vec();
    p.push(crc8(&body));
    p
}

/// Parses a valid packet
#[test]
fn valid() {
    // 0x0866 = 2150 -> 21.50 °C
    let p = packet([0xAA, 3, 0x08, 0x66, 45, 165, 9]);
    assert_eq!(
        parse_packet(&p),
        Ok(Reading { id: 3, temperature_c: 21.5, humidity: 45, battery_mv: 3300, seq: 9 })
    );
}

/// Negative temperatures
#[test]
fn negative() {
    let t = (-725i16).to_be_bytes();
    let p = packet([0xAA, 1, t[0], t[1], 80, 150, 0]);
    assert_eq!(parse_packet(&p).unwrap().temperature_c, -7.25);
}

/// Each kind of error, in order
#[test]
fn errors() {
    assert_eq!(parse_packet(&[0xAA, 1, 2]), Err(PacketError::WrongLength(3)));
    assert_eq!(parse_packet(&[]), Err(PacketError::WrongLength(0)));
    assert_eq!(parse_packet(&packet([0x55, 1, 0, 0, 50, 150, 0])), Err(PacketError::BadStart(0x55)));
    let mut corrupted = packet([0xAA, 1, 0, 0, 50, 150, 0]);
    corrupted[3] ^= 0x01;
    assert!(matches!(parse_packet(&corrupted), Err(PacketError::BadCrc { .. })));
    assert_eq!(parse_packet(&packet([0xAA, 1, 0, 0, 101, 150, 0])), Err(PacketError::BadHumidity(101)));
}

@@hint
A slice pattern checks the length and names every byte at once: `let &[start, id, t_hi, t_lo, humidity, battery, seq, crc] = p else { return Err(...) };`

@@hint
`i16::from_be_bytes([t_hi, t_lo]) as f32 / 100.0` gives the temperature; `battery as u16 * 20` gives millivolts without overflowing a `u8`.
:::

:::exercise emb-cp-rollout Should the rollout continue?
A firmware update is going out to 10% of a fleet. Each device sends health reports: its ID, its firmware version, the hours it has been up since its last report, and how many watchdog resets happened in that time. Write:

- `resets_per_device_day(reports, version) -> Option<f64>`: for the reports from that version, total watchdog resets divided by total uptime in **days**; `None` if those reports cover no uptime at all.
- `decide(reports, old, new, min_devices) -> Decision`: `Wait` if fewer than `min_devices` **different** devices have reported the new version (or it has no uptime yet); otherwise `Halt` if the new version's rate is more than `max(2 × old rate, 0.1)` (treat a missing old rate as 0); otherwise `Continue`.

@@starter
#[derive(Debug, PartialEq)]
enum Decision {
    Continue,
    Halt,
    Wait,
}

struct Report {
    device: u32,
    version: u32,
    uptime_hours: u32,
    watchdog_resets: u32,
}

fn resets_per_device_day(reports: &[Report], version: u32) -> Option<f64> {
    todo!()
}

fn decide(reports: &[Report], old: u32, new: u32, min_devices: usize) -> Decision {
    todo!()
}

@@solution
use std::collections::HashSet;

#[derive(Debug, PartialEq)]
enum Decision {
    Continue,
    Halt,
    Wait,
}

struct Report {
    device: u32,
    version: u32,
    uptime_hours: u32,
    watchdog_resets: u32,
}

fn resets_per_device_day(reports: &[Report], version: u32) -> Option<f64> {
    let (resets, hours) = reports
        .iter()
        .filter(|r| r.version == version)
        .fold((0u64, 0u64), |(n, h), r| (n + r.watchdog_resets as u64, h + r.uptime_hours as u64));
    (hours > 0).then(|| resets as f64 / (hours as f64 / 24.0))
}

fn decide(reports: &[Report], old: u32, new: u32, min_devices: usize) -> Decision {
    let devices: HashSet<u32> = reports.iter().filter(|r| r.version == new).map(|r| r.device).collect();
    let Some(new_rate) = resets_per_device_day(reports, new) else {
        return Decision::Wait;
    };
    if devices.len() < min_devices {
        return Decision::Wait;
    }
    let old_rate = resets_per_device_day(reports, old).unwrap_or(0.0);
    if new_rate > (2.0 * old_rate).max(0.1) {
        Decision::Halt
    } else {
        Decision::Continue
    }
}

@@tests
fn r(device: u32, version: u32, uptime_hours: u32, watchdog_resets: u32) -> Report {
    Report { device, version, uptime_hours, watchdog_resets }
}

/// Resets per device-day over all of a version's reports
#[test]
fn rates() {
    let reports = [r(1, 7, 24, 1), r(2, 7, 48, 0), r(3, 8, 12, 2)];
    assert_eq!(resets_per_device_day(&reports, 7), Some(1.0 / 3.0));
    assert_eq!(resets_per_device_day(&reports, 8), Some(4.0));
    assert_eq!(resets_per_device_day(&reports, 9), None);
    assert_eq!(resets_per_device_day(&[r(1, 7, 0, 3)], 7), None);
}

/// Too few distinct devices on the new version: wait, however bad it looks
#[test]
fn waits() {
    let reports = [r(1, 8, 24, 9), r(1, 8, 24, 9), r(2, 7, 240, 1)];
    assert_eq!(decide(&reports, 7, 8, 2), Decision::Wait, "device 1 reported twice: one device");
    assert_eq!(decide(&[r(1, 7, 24, 0)], 7, 8, 1), Decision::Wait, "no reports from the new version");
}

/// Halts when the new version resets much more often
#[test]
fn halts() {
    let mut reports: Vec<Report> = (0..50).map(|d| r(d, 7, 240, 1)).collect(); // 0.1 per device-day
    reports.extend((100..120).map(|d| r(d, 8, 24, 1))); // 1.0 per device-day
    assert_eq!(decide(&reports, 7, 8, 20), Decision::Halt);
}

/// Continues when the new version is no worse, or only slightly worse
#[test]
fn continues() {
    let mut reports: Vec<Report> = (0..50).map(|d| r(d, 7, 240, 1)).collect();
    reports.extend((100..120).map(|d| r(d, 8, 240, if d % 2 == 0 { 2 } else { 1 })));
    assert_eq!(decide(&reports, 7, 8, 20), Decision::Continue, "0.15 per day against 0.1: under twice");
}

/// A tiny rate isn't a reason to halt, even if the old version had none
#[test]
fn floor() {
    let mut reports: Vec<Report> = (0..30).map(|d| r(d, 7, 240, 0)).collect();
    reports.extend((100..130).map(|d| r(d, 8, 240, if d == 100 { 1 } else { 0 })));
    assert_eq!(decide(&reports, 7, 8, 20), Decision::Continue);
    reports.push(r(200, 8, 24, 30));
    assert_eq!(decide(&reports, 7, 8, 20), Decision::Halt);
}

@@hint
Sum resets and hours over the reports for that version (in `u64`, so a large fleet can't overflow), and return `None` when the hours are 0. A rate per device-day is resets divided by hours / 24.

@@hint
Count distinct devices with a `HashSet` of IDs. Check the conditions in order: no new-version uptime or too few devices, then the halt threshold.
:::

## Phase 13 complete

You can now read a datasheet; wire and program sensors and actuators; read sensors over I2C and UART and know how SPI differs; find hardware faults with a meter, a logic analyser and a scope; work with CAN, RS-485 and Modbus; drive motors and tune PID loops; write responsive firmware with interrupts, timers and state machines in MicroPython; read vendor C; and write portable, testable, panic-free embedded Rust with HALs, embedded-hal and Embassy. You can share data safely with interrupts and DMA, reason about priorities and deadlines, update a fleet without bricking it, and connect devices over MQTT and Bluetooth.

Phase 14 brings the course together: you'll train a model in Python and run it on a microcontroller.
