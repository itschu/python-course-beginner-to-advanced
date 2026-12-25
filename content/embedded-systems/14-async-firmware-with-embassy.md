---
title: Async firmware with Embassy
summary: Write firmware as concurrent async tasks that sleep between events, share data between tasks with channels, and design the logic as testable state machines.
minutes: 60
kind: lesson
language: rust
---

In Phase 11 you saw that async Rust compiles to state machines that need no threads and no heap. **Embassy** turns that into a framework for microcontrollers: each job in your firmware is an `async` task, and while every task is waiting (for a timer, a pin edge, an I2C transfer) the executor puts the CPU to sleep. You get the simplicity of "one loop per job" without an RTOS, and low power for free.

The code in this lesson is written for **embassy-executor 0.10, embassy-rp 0.10, embassy-time 0.5 and embassy-sync 0.9**, the releases current in December 2026.

## Blinky and a button, concurrently

```rust static
#![no_std]
#![no_main]

use defmt::info;
use embassy_executor::Spawner;
use embassy_rp::gpio::{Input, Level, Output, Pull};
use embassy_time::Timer;
use {defmt_rtt as _, panic_probe as _};

#[embassy_executor::task]
async fn heartbeat(mut led: Output<'static>) {
    loop {
        led.toggle();
        Timer::after_millis(500).await;           // sleeps; other tasks run meanwhile
    }
}

#[embassy_executor::main]
async fn main(spawner: Spawner) {
    let p = embassy_rp::init(Default::default());
    // The task function returns Result<SpawnToken, SpawnError>: unwrap it, then spawn.
    // (GPIO 25 is the LED on a Pico or Pico 2; on a W board, wire an LED to another pin.)
    spawner.spawn(heartbeat(Output::new(p.PIN_25, Level::Low)).unwrap());

    let mut button = Input::new(p.PIN_14, Pull::Up);
    let mut presses = 0u32;
    loop {
        button.wait_for_falling_edge().await;     // woken by the GPIO interrupt
        presses += 1;
        info!("pressed {} times", presses);
        Timer::after_millis(30).await;            // simple debounce
    }
}
```

Compare this with the MicroPython non-blocking loop from [Timers, interrupts and state machines](/learn/embedded-systems/timers-and-interrupts): no `ticks_diff` bookkeeping, no flags set by interrupt handlers. Each job reads top to bottom like a simple blocking program, and Embassy wires up the interrupts and timers underneath. This is the same `async`/`.await` you know from FastAPI, running on a $4 chip.

:::warning Embassy moves quickly
Embassy's APIs still change between releases. Spawning is an example: before embassy-executor 0.10 the error came from `spawn` (`spawner.spawn(task()).unwrap()`); since 0.10 it comes from creating the task, so the `unwrap` moved inside (`spawner.spawn(task().unwrap())`, or `unwrap!(...)` from `defmt` in the official examples). When you build for real, start from the example for your Embassy version and board.
:::

Get started with the Embassy examples for your board: `embassy/examples/rp` (Pico and Pico W) or `examples/rp235x` (Pico 2) in the [Embassy repository](https://github.com/embassy-rs/embassy).

## Async I2C

HAL drivers in Embassy are async too, so a sensor read doesn't block other tasks while the bytes travel over the bus:

```rust static
use embassy_rp::i2c::{self, Config, I2c};
use embassy_rp::bind_interrupts;
use embassy_rp::peripherals::I2C0;

bind_interrupts!(struct Irqs {
    I2C0_IRQ => i2c::InterruptHandler<I2C0>;
});

#[embassy_executor::task]
async fn read_temperature(mut i2c: I2c<'static, I2C0, i2c::Async>) {
    loop {
        let mut buf = [0u8; 2];
        match i2c.write_read_async(0x48u16, [0x00], &mut buf).await {
            Ok(()) => {
                let celsius = (i16::from_be_bytes(buf) >> 4) as f32 * 0.0625;
                info!("temperature {} °C", celsius);
            }
            Err(e) => defmt::warn!("TMP102 read failed: {}", e),
        }
        Timer::after_secs(1).await;
    }
}
```

Async drivers implement the `embedded-hal-async` traits, so the portable TMP102 driver from [Registers, HALs and portable drivers](/learn/embedded-systems/registers-hals-and-drivers) can be made async by adding `async` and `.await`.

## Sharing data between tasks: channels

Tasks shouldn't share mutable globals. As in Phase 11, they **send messages**. `embassy-sync` provides a channel with a fixed capacity, stored in a `static` (no heap):

```rust static
use embassy_sync::blocking_mutex::raw::CriticalSectionRawMutex;
use embassy_sync::channel::Channel;

#[derive(Clone, Copy, defmt::Format)]
enum Event {
    ButtonPressed,
    Temperature(i16),        // tenths of a degree
}

static EVENTS: Channel<CriticalSectionRawMutex, Event, 8> = Channel::new();

#[embassy_executor::task]
async fn button_task(mut button: Input<'static>) {
    loop {
        button.wait_for_falling_edge().await;
        EVENTS.send(Event::ButtonPressed).await;   // waits if the channel is full
    }
}

#[embassy_executor::task]
async fn controller(mut fan: Output<'static>) {
    let mut logic = FanLogic::new();               // the state machine below
    loop {
        let event = EVENTS.receive().await;
        let on = logic.handle(event);
        fan.set_level(if on { Level::High } else { Level::Low });
    }
}
```

The first type parameter says how the channel protects itself, and it's the critical section from [Interrupt-safe data and DMA](/learn/embedded-systems/interrupt-safe-data-and-dma) (and `machine.disable_irq()` in [Timers, interrupts and state machines](/learn/embedded-systems/timers-and-interrupts)) under another name:

- `CriticalSectionRawMutex` masks interrupts (and, on the RP2040, takes a hardware spinlock for the other core) for the few instructions each operation needs, so the channel can be used from interrupt handlers, from tasks on either core, and from several executors;
- `NoopRawMutex` does nothing at all, for a channel that never leaves one executor and is never touched by an interrupt.

(Older code also uses `ThreadModeRawMutex`; embassy-sync 0.9 removed it, and points to the `mutex` crate for it.)

The capacity (8) is part of the type: memory is fixed at compile time. Embassy-sync also has `Signal` (latest value wins, for "something changed"), `Watch` and `PubSubChannel` (several receivers), and a `Mutex` for data that tasks must share.

## Keep the logic pure

Notice the `controller` task above: it receives events, asks `FanLogic` what to do, and sets a pin. **All the decisions live in plain Rust** that doesn't touch hardware, so you can test it on your laptop, exhaustively. This is the most valuable habit in firmware: the hardware layer is thin; the logic is a pure function or a state machine you can unit test.

Here's a complete example: a hallway light with a motion sensor and a button.

```rust
#[derive(Debug, Clone, Copy, PartialEq)]
enum Event {
    Motion,
    ButtonPress,
    Tick,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum State {
    Off,
    AutoOn { since_ms: u32 },     // switched on by motion, turns itself off
    ManualOn,                     // switched on by the button, stays on
}

const AUTO_ON_MS: u32 = 30_000;

/// `now_ms` is a free-running u32 millisecond counter, which wraps to 0 after about 49.7 days.
fn next(state: State, event: Event, now_ms: u32) -> State {
    match (state, event) {
        (State::Off | State::AutoOn { .. }, Event::Motion) => State::AutoOn { since_ms: now_ms },
        // Elapsed time with wrapping_sub is correct across the wrap; `now >= start + 30_000` isn't.
        (State::AutoOn { since_ms }, Event::Tick) if now_ms.wrapping_sub(since_ms) >= AUTO_ON_MS => State::Off,
        (State::Off | State::AutoOn { .. }, Event::ButtonPress) => State::ManualOn,
        (State::ManualOn, Event::ButtonPress) => State::Off,
        (state, _) => state,                      // everything else: no change
    }
}

fn light_on(state: State) -> bool {
    !matches!(state, State::Off)
}

fn main() {
    // Start 20 seconds before the u32 counter wraps, 49.7 days after power-on.
    let t0 = u32::MAX - 19_999;
    let script = [
        (0, Event::Motion),
        (10_000, Event::Tick),
        (20_000, Event::Motion),                  // extends the timer, right at the wrap
        (45_000, Event::Tick),
        (50_001, Event::Tick),                    // 30 s after the last motion
        (60_000, Event::ButtonPress),
        (99_000, Event::Tick),                    // manual mode ignores the timer
    ];
    let mut state = State::Off;
    for (dt, event) in script {
        let now = t0.wrapping_add(dt);
        state = next(state, event, now);
        println!("{now:>10} ms {event:?} -> {state:?} (light {})", if light_on(state) { "on" } else { "off" });
    }
}
```

An earlier version of this code stored `until_ms: now_ms + AUTO_ON_MS` and tested `now_ms >= until_ms`. Run it near the wrap, as above, and it breaks both ways: a debug build panics with "attempt to add with overflow", and a release build wraps `until_ms` to a small number, so the very next tick turns the light off. The fix is the rule from [Timers, interrupts and state machines](/learn/embedded-systems/timers-and-interrupts): store when something **started**, and compare the **elapsed** time, `now.wrapping_sub(start)`, which is correct across one wrap. Embassy's own `Instant` and `Duration` avoid the problem differently: they count 64-bit ticks (at 1 MHz on the RP2040), which won't wrap for over 580,000 years, so in Embassy code prefer `Instant::now()` and `elapsed()` to your own `u32` counters.

The `match` on `(state, event)` pairs is the whole specification of the device, readable at a glance, and the compiler checks that every combination is handled (the final `(state, _)` arm makes "ignore it" an explicit decision).

## Practice

:::exercise emb-rs-click-classifier Short, long and double clicks
Many devices have a single button that does different things for a short press, a long press and a double click. Write `classify(events: &[(u32, bool)]) -> Vec<Click>`, where each event is `(time_ms, pressed)` (true = pressed, false = released), alternating press and release, starting with a press.

Rules, with `LONG_MS = 800` and `DOUBLE_GAP_MS = 300`:

- a press held for `LONG_MS` or more is a `Long` click
- otherwise it's a short press. If the **next** press starts within `DOUBLE_GAP_MS` of this release, and is also short, the two together are one `Double` click. Otherwise it's a `Short` click.

@@starter
#[derive(Debug, Clone, Copy, PartialEq)]
enum Click {
    Short,
    Long,
    Double,
}

const LONG_MS: u32 = 800;
const DOUBLE_GAP_MS: u32 = 300;

fn classify(events: &[(u32, bool)]) -> Vec<Click> {
    todo!()
}

@@solution
#[derive(Debug, Clone, Copy, PartialEq)]
enum Click {
    Short,
    Long,
    Double,
}

const LONG_MS: u32 = 800;
const DOUBLE_GAP_MS: u32 = 300;

fn classify(events: &[(u32, bool)]) -> Vec<Click> {
    // Pair up presses and releases: (pressed_at, released_at)
    let presses: Vec<(u32, u32)> = events.chunks(2).filter(|c| c.len() == 2).map(|c| (c[0].0, c[1].0)).collect();
    let is_long = |p: &(u32, u32)| p.1 - p.0 >= LONG_MS;
    let mut clicks = Vec::new();
    let mut i = 0;
    while i < presses.len() {
        let current = presses[i];
        if is_long(&current) {
            clicks.push(Click::Long);
            i += 1;
        } else if i + 1 < presses.len()
            && !is_long(&presses[i + 1])
            && presses[i + 1].0 - current.1 <= DOUBLE_GAP_MS
        {
            clicks.push(Click::Double);
            i += 2;
        } else {
            clicks.push(Click::Short);
            i += 1;
        }
    }
    clicks
}

@@tests
/// A quick press is Short, a held press is Long
#[test]
fn short_and_long() {
    assert_eq!(classify(&[(0, true), (100, false)]), vec![Click::Short]);
    assert_eq!(classify(&[(0, true), (900, false)]), vec![Click::Long]);
}

/// Two quick presses close together are a Double
#[test]
fn double() {
    assert_eq!(classify(&[(0, true), (80, false), (250, true), (330, false)]), vec![Click::Double]);
}

/// Presses too far apart are two Shorts
#[test]
fn two_shorts() {
    assert_eq!(classify(&[(0, true), (80, false), (600, true), (680, false)]), vec![Click::Short, Click::Short]);
}

/// A long press is never part of a double
#[test]
fn long_after_short() {
    let events = [(0, true), (80, false), (200, true), (1200, false), (1300, true), (1350, false)];
    assert_eq!(classify(&events), vec![Click::Short, Click::Long, Click::Short]);
}

@@hint
First pair the events into `(pressed_at, released_at)` tuples with `events.chunks(2)`. Then walk through the presses with an index, looking one press ahead to detect doubles.
:::

Before the charger exercise, a word about lithium cells, because the obvious model is wrong. A lithium-ion cell is charged in two stages: **constant current** until its voltage reaches about 4.2 V, then **constant voltage** at 4.2 V while the current falls away. It's full when the current has dropped to a small fraction of the charge rate, not when it first reaches 4.2 V. Overcharging, charging when too hot or too cold, or charging for too long is dangerous. Real products use a **charger IC** that does all of this in hardware; the firmware supervises it, reads its status and adds independent limits, which is what the state machine below models.

:::exercise emb-rs-pca-lockout A dose lockout that survives the wrap
A patient-controlled analgesia pump lets a patient press a button for a dose of pain relief, but never twice within a **lockout** of 10 minutes. The firmware has a free-running `u32` millisecond counter that wraps after about 49.7 days, and pumps stay on for months.

Write `Lockout` with `new()`, `request(&mut self, now_ms: u32) -> bool` (grant the dose and remember the time if there has been no dose yet or at least `LOCKOUT_MS` has passed since the last **granted** dose; otherwise refuse, without changing anything) and `remaining_ms(&self, now_ms: u32) -> u32` (how long until a request would be granted: 0 if it would be granted now).

@@starter
const LOCKOUT_MS: u32 = 10 * 60 * 1000;

struct Lockout {
    last_dose_ms: Option<u32>,
}

impl Lockout {
    fn new() -> Lockout {
        todo!()
    }

    fn request(&mut self, now_ms: u32) -> bool {
        todo!()
    }

    fn remaining_ms(&self, now_ms: u32) -> u32 {
        todo!()
    }
}

@@solution
const LOCKOUT_MS: u32 = 10 * 60 * 1000;

struct Lockout {
    last_dose_ms: Option<u32>,
}

impl Lockout {
    fn new() -> Lockout {
        Lockout { last_dose_ms: None }
    }

    fn request(&mut self, now_ms: u32) -> bool {
        if self.remaining_ms(now_ms) == 0 {
            self.last_dose_ms = Some(now_ms);
            true
        } else {
            false
        }
    }

    fn remaining_ms(&self, now_ms: u32) -> u32 {
        match self.last_dose_ms {
            None => 0,
            Some(last) => LOCKOUT_MS.saturating_sub(now_ms.wrapping_sub(last)),
        }
    }
}

@@tests
/// The first request is granted; a second inside 10 minutes is refused
#[test]
fn lockout() {
    let mut l = Lockout::new();
    assert!(l.request(1_000));
    assert!(!l.request(1_000 + LOCKOUT_MS - 1));
    assert!(l.request(1_000 + LOCKOUT_MS));
}

/// A refused request doesn't restart the lockout
#[test]
fn refused_changes_nothing() {
    let mut l = Lockout::new();
    l.request(0);
    assert!(!l.request(300_000));
    assert!(l.request(LOCKOUT_MS));
}

/// Works across the wrap of the u32 millisecond counter, in debug builds too
#[test]
fn across_the_wrap() {
    let mut l = Lockout::new();
    let dose = u32::MAX - 60_000; // a minute before the counter wraps
    assert!(l.request(dose));
    assert!(!l.request(dose.wrapping_add(120_000)), "2 minutes later, after the wrap");
    assert_eq!(l.remaining_ms(dose.wrapping_add(120_000)), LOCKOUT_MS - 120_000);
    assert!(l.request(dose.wrapping_add(LOCKOUT_MS)));
}

/// Remaining time counts down to zero and stays there
#[test]
fn remaining() {
    let mut l = Lockout::new();
    assert_eq!(l.remaining_ms(5), 0);
    l.request(100);
    assert_eq!(l.remaining_ms(100), LOCKOUT_MS);
    assert_eq!(l.remaining_ms(100 + LOCKOUT_MS), 0);
    assert_eq!(l.remaining_ms(100 + LOCKOUT_MS + 5_000), 0);
}

@@hint
Elapsed time is `now_ms.wrapping_sub(last)`. Never compute a deadline with `last + LOCKOUT_MS`: that overflows near the wrap.

@@hint
`LOCKOUT_MS.saturating_sub(elapsed)` gives the remaining time, and 0 once the lockout has passed. `request` can then grant exactly when `remaining_ms(now_ms) == 0`.
:::

:::exercise emb-rs-charger A battery charger supervisor
Model the firmware that supervises a lithium-ion charger IC. Write `next(state: Charger, event: Input) -> Charger`:

- `Idle` + `Plugged` → `ConstantCurrent`
- `ConstantCurrent` + `Voltage(mv)` → `Fault` if `mv > 4300` (check this first), `ConstantVoltage` if `mv >= 4200`, otherwise no change
- `ConstantVoltage` + `Voltage(mv)` → `Fault` if `mv > 4300`
- `ConstantVoltage` + `Current(ma)` → `Full` if `ma <= TERMINATION_MA` (the current has tapered off)
- `ConstantCurrent` or `ConstantVoltage` + `TemperatureC(t)` → `Fault` if `t > 45` or `t < 0`
- `ConstantCurrent` or `ConstantVoltage` + `ChargingMinutes(m)` → `Fault` if `m > MAX_CHARGE_MINUTES` (a safety timer: a healthy cell is full well before this)
- `Full` + `Voltage(mv)` → `ConstantCurrent` if `mv < 4000` (top up)
- any state + `Unplugged` → `Idle`, **except** `Fault`, which stays `Fault` until `Reset`
- `Fault` + `Reset` → `Idle`
- everything else: no change

@@starter
const TERMINATION_MA: u32 = 50;
const MAX_CHARGE_MINUTES: u32 = 240;

#[derive(Debug, Clone, Copy, PartialEq)]
enum Charger {
    Idle,
    ConstantCurrent,
    ConstantVoltage,
    Full,
    Fault,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Input {
    Plugged,
    Unplugged,
    Voltage(u32),
    Current(u32),
    TemperatureC(i32),
    ChargingMinutes(u32),
    Reset,
}

fn next(state: Charger, event: Input) -> Charger {
    todo!()
}

@@solution
const TERMINATION_MA: u32 = 50;
const MAX_CHARGE_MINUTES: u32 = 240;

#[derive(Debug, Clone, Copy, PartialEq)]
enum Charger {
    Idle,
    ConstantCurrent,
    ConstantVoltage,
    Full,
    Fault,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Input {
    Plugged,
    Unplugged,
    Voltage(u32),
    Current(u32),
    TemperatureC(i32),
    ChargingMinutes(u32),
    Reset,
}

fn next(state: Charger, event: Input) -> Charger {
    use Charger::*;
    match (state, event) {
        (Fault, Input::Reset) => Idle,
        (Fault, _) => Fault,
        (_, Input::Unplugged) => Idle,
        (Idle, Input::Plugged) => ConstantCurrent,
        (ConstantCurrent | ConstantVoltage, Input::Voltage(mv)) if mv > 4300 => Fault,
        (ConstantCurrent, Input::Voltage(mv)) if mv >= 4200 => ConstantVoltage,
        (ConstantVoltage, Input::Current(ma)) if ma <= TERMINATION_MA => Full,
        (ConstantCurrent | ConstantVoltage, Input::TemperatureC(t)) if !(0..=45).contains(&t) => Fault,
        (ConstantCurrent | ConstantVoltage, Input::ChargingMinutes(m)) if m > MAX_CHARGE_MINUTES => Fault,
        (Full, Input::Voltage(mv)) if mv < 4000 => ConstantCurrent,
        (s, _) => s,
    }
}

@@tests
use Charger::*;

/// A normal charge: constant current, constant voltage, then full when the current tapers
#[test]
fn normal_cycle() {
    let mut s = Idle;
    for e in [Input::Plugged, Input::Voltage(3900), Input::TemperatureC(30), Input::Voltage(4200)] {
        s = next(s, e);
    }
    assert_eq!(s, ConstantVoltage, "reaching 4.2 V starts the constant-voltage stage; it isn't full yet");
    assert_eq!(next(s, Input::Current(400)), ConstantVoltage);
    s = next(s, Input::Current(50));
    assert_eq!(s, Full);
    assert_eq!(next(s, Input::Voltage(3990)), ConstantCurrent);
    assert_eq!(next(s, Input::Unplugged), Idle);
}

/// Current readings mean nothing until the constant-voltage stage
#[test]
fn current_only_in_cv() {
    assert_eq!(next(ConstantCurrent, Input::Current(10)), ConstantCurrent);
    assert_eq!(next(Idle, Input::Current(0)), Idle);
}

/// Over-voltage, temperature and the safety timer fault, in both stages
#[test]
fn faults() {
    for stage in [ConstantCurrent, ConstantVoltage] {
        assert_eq!(next(stage, Input::Voltage(4400)), Fault);
        assert_eq!(next(stage, Input::TemperatureC(50)), Fault);
        assert_eq!(next(stage, Input::TemperatureC(-5)), Fault);
        assert_eq!(next(stage, Input::TemperatureC(45)), stage);
        assert_eq!(next(stage, Input::ChargingMinutes(241)), Fault);
        assert_eq!(next(stage, Input::ChargingMinutes(240)), stage);
    }
}

/// A fault latches until reset
#[test]
fn fault_latches() {
    assert_eq!(next(Fault, Input::Unplugged), Fault);
    assert_eq!(next(Fault, Input::Plugged), Fault);
    assert_eq!(next(Fault, Input::Reset), Idle);
}

/// Irrelevant events change nothing
#[test]
fn ignored() {
    assert_eq!(next(Idle, Input::Voltage(4200)), Idle);
    assert_eq!(next(Idle, Input::Reset), Idle);
    assert_eq!(next(Full, Input::Plugged), Full);
    assert_eq!(next(Full, Input::ChargingMinutes(500)), Full);
}

@@hint
`match (state, event)` with the `Fault` arms first, then `Unplugged`, then the rest. An or-pattern such as `(ConstantCurrent | ConstantVoltage, Input::TemperatureC(t))` covers both charging stages in one arm.

@@hint
Order matters, since the first matching arm wins: put the over-voltage arm before the `mv >= 4200` arm.
:::

:::quiz emb-embassy-check Quick check
? What does the CPU do while every Embassy task is waiting?
- [ ] Polls each task in a busy loop
- [x] Sleeps until an interrupt (timer, GPIO, peripheral) wakes a task
- [ ] Runs the garbage collector
> That's how async firmware saves power.

? How should two Embassy tasks share events?
- [ ] Through a global `static mut`
- [x] Through a fixed-capacity channel (or another embassy-sync primitive)
- [ ] By calling each other directly
> Channels are safe across tasks and interrupts and need no heap.

? Why keep device logic in a pure state machine separate from the hardware tasks?
- [x] It can be unit tested exhaustively on a laptop
- [ ] It runs faster
- [ ] Embassy requires it
> The hardware layer stays thin; the decisions are testable code.

? Firmware stores `deadline = now_ms + 30_000` in a `u32` and checks `now_ms >= deadline`. When does it go wrong?
- [ ] Never, as long as the build is in release mode
- [x] Near the wrap of the millisecond counter, about 49.7 days after power-on: debug builds panic, release builds fire the timeout at once
- [ ] Only if two timers run at once
> Store the start time and compare `now.wrapping_sub(start) >= duration`, or use Embassy's 64-bit `Instant`.

? A channel is used only between two tasks on the same executor, never from an interrupt. Which raw mutex does it need?
- [ ] Always `CriticalSectionRawMutex`
- [x] `NoopRawMutex` is enough; `CriticalSectionRawMutex` also works, at the cost of masking interrupts briefly
- [ ] None: channels can't be shared between tasks
> The raw mutex protects against whatever else can run during an operation. Within one executor, tasks never pre-empt each other.
:::

## What's next

Embassy's tasks share the CPU by agreement: each runs until its next `.await`. [RTOS concepts](/learn/embedded-systems/rtos-concepts) covers what to do when that isn't enough: pre-emption, priorities, and proving that deadlines are met.
