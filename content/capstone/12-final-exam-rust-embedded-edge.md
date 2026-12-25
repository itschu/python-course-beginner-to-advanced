---
title: "Final exam, part 2: Rust, embedded and edge AI"
summary: The second final test, covering Rust, professional Rust, Rust for ML, embedded systems and edge AI, followed by where to go from here.
minutes: 100
kind: checkpoint
language: rust
---

This test covers Phases 10 to 14: Rust foundations, professional Rust, Rust for ML, embedded systems and edge AI. As before, take it without looking back at the lessons first.

**Passing standard:** at least five of the six exercises pass, and you score at least 26/32 on the quiz.

:::quiz final-rs-quiz Final quiz, part 2
? Which line fails to compile? `let s = String::from("a"); let t = s; let u = &t; println!("{s}");`
- [x] `println!("{s}")`: s was moved into t
- [ ] `let u = &t;`
- [ ] Nothing fails
> A String has one owner; after `let t = s;` the name `s` can't be used.

? A function signature is `fn parse(text: &str) -> Result<Market, ParseError>`. What does `?` do on an `Err` inside it?
- [ ] Panics
- [x] Returns the error to the caller (converting it with From if needed)
- [ ] Ignores it
> `?` is early return for errors.

? You need a collection of different model types that all implement `Predict`. What do you use?
- [ ] `Vec<impl Predict>`
- [x] `Vec<Box<dyn Predict>>`
- [ ] A generic `Vec<T>`
> Trait objects allow mixed types.

? Which type lets several threads update a shared counter map?
- [ ] `Rc<RefCell<HashMap<..>>>`
- [x] `Arc<Mutex<HashMap<..>>>`
- [ ] `&mut HashMap<..>` passed to each thread
> Arc for shared ownership across threads, Mutex for exclusive access.

? What does an async function return when called?
- [x] A future that does nothing until it's polled
- [ ] The result, after waiting
- [ ] A thread handle
> An executor (Tokio, Embassy) drives futures to completion.

? Why move a Python hot loop into Rust with PyO3 rather than rewriting the whole project?
- [x] Python stays for what it's good at; only the measured bottleneck changes, and it can be tested against the Python version
- [ ] PyO3 rewrites the rest automatically
- [ ] Rust can't read CSV files
> Profile first, then replace the hot spot.

? A button reads 1 when released and 0 when pressed. Which pin configuration is that?
- [x] Input with a pull-up, button to ground
- [ ] Input with a pull-down, button to 3.3 V
- [ ] Output
> Active low.

? An I2C sensor's 16-bit register reads 0xFF38. As a signed (two's complement) value, that's:
- [ ] 65336
- [x] −200
- [ ] 200
> 0xFF38 = 65336, and 65336 − 65536 = −200.

? Where should firmware feed the watchdog?
- [ ] In a timer interrupt
- [x] In the main loop, after the essential work is done
- [ ] Once at boot
> Feeding it from an interrupt keeps a frozen main loop alive.

? Why are TinyML models quantized to int8?
- [x] 4× less memory than f32 and fast integer arithmetic on chips without an FPU
- [ ] int8 models are more accurate
- [ ] Rust can't use floats
> At a small, measured accuracy cost.

? How is a layer's output turned back into int8 without floats on the device?
- [ ] By dividing by 256
- [x] Multiplying the int32 accumulator by a fixed-point multiplier and shifting right
- [ ] It isn't: the next layer uses int32 inputs
> (acc × m + 2^(shift−1)) >> shift.

? A command-line tool can't open the file the user named. What should it do?
- [x] Print a clear message to stderr and exit with a non-zero status
- [ ] Panic with `unwrap()`, so the stack trace explains it
- [ ] Print the error to stdout and exit with status 0
> Scripts and CI check the exit code; people read stderr.

? You're writing a library that three other teams will call. Which error type should its public functions return?
- [x] An enum deriving `thiserror::Error`, marked `#[non_exhaustive]`, so callers can match on the cases
- [ ] `anyhow::Error`, because it's the most flexible
- [ ] `String`
> anyhow suits applications that only report errors; libraries give callers something to act on.

? A worker thread panics while holding a `Mutex<Inventory>`, and every later `lock().unwrap()` panics too. What's happening?
- [x] Poisoning: the mutex warns that the inventory may have been left half-updated
- [ ] A bug in the standard library
- [ ] A deadlock
> Decide whether the data can be checked and recovered with `into_inner`, or whether the process should stop.

? One thread fills a buffer and then sets a `READY` flag with `Ordering::Relaxed`; another spins on `READY` with `Relaxed`, then reads the buffer. What's wrong?
- [x] The reader may see the flag before the buffer's contents; use `Release` on the store and `Acquire` on the load
- [ ] Nothing: atomics are always sequentially consistent
- [ ] Relaxed is slower than Acquire
> Release/Acquire pairs make the earlier writes visible to the thread that sees the flag.

? A 300 ms CPU-heavy image resize runs inside an axum handler, and every other endpoint's latency jumps. What do you do?
- [x] Run it with `spawn_blocking` (or on rayon) so the async worker threads stay free
- [ ] Add more `.await`s to the handler
- [ ] Switch to `std::thread::sleep` between steps
> Async workers must not be blocked; blocking work goes to threads made for it.

? A `select!` loop reads lines with `read_line` and also waits on a heartbeat timer. Messages are occasionally truncated. Why?
- [x] `read_line` isn't cancel safe: when the timer wins, the partly read line is dropped
- [ ] The timer is too short
- [ ] Tokio loses data under load
> Check each branch's cancel safety, or keep the reading in its own task.

? A colleague says the Rust port is slower than the Python original. What do you check first?
- [x] Whether it was built and timed with `--release`
- [ ] Whether Rust is the right language
- [ ] The number of CPU cores
> Debug builds can be many times slower than release builds.

? Version 1.4.2 of your crate adds a variant to a public enum that isn't `#[non_exhaustive]`. What version should it be?
- [x] 2.0.0: callers' exhaustive `match`es stop compiling, so it's a breaking change
- [ ] 1.4.3
- [ ] 1.5.0
> Semantic versioning is a promise about what still compiles.

? A Rust fraud-scoring service times out on 0.5% of requests during a traffic peak. What should it do with those payments?
- [x] Decide with a labelled rules fallback, and alert if the fallback rate keeps rising
- [ ] Wait as long as it takes
- [ ] Approve them silently
> A deadline needs a defined fallback, and the fallback rate is itself a metric.

? A parity test between the Python model and its Rust port passes on precomputed features, but production scores differ. Where's the bug likely to be?
- [x] In the feature code, which the test didn't cover: parity tests should start from raw inputs
- [ ] In floating-point rounding, which can't be avoided
- [ ] In the model weights
> Test the whole path that production runs.

? After a watchdog reset, an I2C scan finds no devices until the power is cycled. What's the most likely cause, and the firmware fix?
- [x] A device was mid-transfer and is holding SDA low; clock SCL by hand (up to nine pulses) and send a STOP before initialising the bus
- [ ] The sensors are broken
- [ ] The pull-ups are too strong
> A reset of the microcontroller doesn't reset the devices on its bus.

? A temperature loop overshoots by 8 °C after every cold start but behaves well for small changes. What's the most likely cause?
- [x] Integral windup: the integral grows while the heater is saturated during warm-up
- [ ] The proportional gain is too low
- [ ] The sensor is too slow
> Stop integrating while the output is saturated (or clamp the integral).

? A function starts a DMA transfer into a local array and returns; an interrupt later processes the data. What's wrong?
- [x] The array lived on a stack frame that no longer exists, so the DMA writes into memory that's being reused
- [ ] DMA can't write to arrays
- [ ] Nothing, as long as interrupts are enabled
> DMA buffers must outlive the transfer: static, or owned by the transfer.

? A developer protects shared data in an RTOS with a binary semaphore because "it's the same as a mutex". What's the risk?
- [x] A semaphore has no owner and no priority inheritance, so a high-priority task can be stuck behind medium-priority work
- [ ] Semaphores are slower
- [ ] There's no risk
> Use a mutex with priority inheritance for mutual exclusion.

? Your devices check a CRC-32 over each firmware update. Why does a security reviewer object?
- [x] Anyone can compute a valid CRC for a modified image; it detects accidents, not attackers, so updates must be signed
- [ ] CRC-32 is too slow on a microcontroller
- [ ] CRCs can't detect corrupted bytes
> Integrity is not authenticity.

? After a router reboot, 70 sensors reconnect to the MQTT broker at the same instant and most are rejected. What's missing?
- [x] Jitter in the reconnection backoff, so devices spread their attempts out
- [ ] QoS 2
- [ ] A longer keep-alive
> Synchronised retries are a self-inflicted denial of service.

? A sensor samples 30 times a second, and a fan blade passes at 28 Hz. What does the logged data show?
- [x] A 2 Hz oscillation, unless an analogue or on-chip low-pass filter removed the 28 Hz before sampling
- [ ] Nothing: 28 Hz is too fast to appear
- [ ] A 28 Hz tone
> Frequencies above half the sample rate fold down. Aliasing can't be removed after sampling.

? A gesture model scores 98% with a random split of windows and 78% when split by person. What does it tell you?
- [x] The person split is the estimate for new users; the model has partly learned to recognise people
- [ ] The random split is right, because it uses more data
- [ ] The person split is unlucky
> Split by person, session or device: whatever the deployed model will meet new.

? A pilot found no false alarms in 2 hours of wear. The requirement is under one per 8-hour shift. What can you conclude?
- [x] Not much yet: two clean hours are consistent with a rate well above the requirement, so you need many more hours of realistic wear
- [ ] The requirement is met
- [ ] The device has a zero false-alarm rate
> Zero events in a short time only bounds the rate loosely; count rates over enough exposure.

? A keyword-spotting layer has 64 input and 64 output channels and kernel width 9. Roughly what does making it depthwise-separable save?
- [x] About 85 to 90% of the weights and multiply-accumulates, at the cost of a less expressive layer
- [ ] Nothing: it's the same computation
- [ ] About 10%
> Depthwise (9 × 64) plus pointwise (64 × 64) weights, against 9 × 64 × 64.

? The device and the Python int8 reference disagree on a logged window. What does it indicate?
- [ ] The model needs retraining
- [x] An implementation difference in the features or integer inference
- [ ] Normal quantization error
> The int8 reference already includes quantization error; they should match exactly.
:::

:::exercise final-rs-top-teams Elo leaderboard
Write `top_teams(results: &[(&str, &str, u8, u8)], k: f64, n: usize) -> Vec<(String, i32)>`. Every team starts at 1500. For each result in order, update both teams' Elo ratings (expected home score `1 / (1 + 10^((away − home) / 400))`, actual 1, 0.5 or 0, change `k × (actual − expected)`). Return the `n` highest-rated teams as `(name, rating rounded to the nearest integer)`, highest first, breaking ties alphabetically.

@@starter
use std::collections::HashMap;

fn top_teams(results: &[(&str, &str, u8, u8)], k: f64, n: usize) -> Vec<(String, i32)> {
    todo!()
}

@@solution
use std::collections::HashMap;

fn top_teams(results: &[(&str, &str, u8, u8)], k: f64, n: usize) -> Vec<(String, i32)> {
    let mut ratings: HashMap<&str, f64> = HashMap::new();
    for &(home, away, hg, ag) in results {
        let rh = *ratings.get(home).unwrap_or(&1500.0);
        let ra = *ratings.get(away).unwrap_or(&1500.0);
        let expected = 1.0 / (1.0 + 10f64.powf((ra - rh) / 400.0));
        let actual = if hg > ag { 1.0 } else if hg == ag { 0.5 } else { 0.0 };
        let change = k * (actual - expected);
        ratings.insert(home, rh + change);
        ratings.insert(away, ra - change);
    }
    let mut table: Vec<(String, f64)> = ratings.into_iter().map(|(t, r)| (t.to_string(), r)).collect();
    table.sort_by(|a, b| b.1.total_cmp(&a.1).then(a.0.cmp(&b.0)));
    table.into_iter().take(n).map(|(t, r)| (t, r.round() as i32)).collect()
}

@@tests
/// One win between equal teams
#[test]
fn one_match() {
    assert_eq!(top_teams(&[("A", "B", 1, 0)], 20.0, 2), vec![("A".to_string(), 1510), ("B".to_string(), 1490)]);
}

/// A short season
#[test]
fn season() {
    let results = [("A", "B", 2, 0), ("C", "A", 1, 1), ("B", "C", 0, 3), ("A", "C", 2, 1)];
    let top = top_teams(&results, 20.0, 3);
    assert_eq!(top[0].0, "A");
    assert_eq!(top.iter().map(|t| t.1).sum::<i32>(), 4500, "Elo is zero-sum: {top:?}");
}

/// Ties are alphabetical, and n limits the list
#[test]
fn ties() {
    let top = top_teams(&[("Z", "Y", 0, 0), ("B", "A", 1, 1)], 20.0, 3);
    assert_eq!(top, vec![("A".to_string(), 1500), ("B".to_string(), 1500), ("Y".to_string(), 1500)]);
}

@@hint
Keep a `HashMap<&str, f64>`, then collect into a Vec and sort with `b.1.total_cmp(&a.1).then(a.0.cmp(&b.0))`.
:::

:::exercise final-rs-neuron An int8 neuron
Write `neuron(x: &[i8], w: &[i8], bias: i32, mult: i64, shift: u32) -> i8`: the int32 dot product of `x` and `w` plus `bias`, then ReLU, then requantize with `(acc × mult + 2^(shift − 1)) >> shift` and clamp to `0..=127`. It must never panic or overflow, for any slices of equal length up to 1000 elements.

@@starter
fn neuron(x: &[i8], w: &[i8], bias: i32, mult: i64, shift: u32) -> i8 {
    todo!()
}

@@solution
fn neuron(x: &[i8], w: &[i8], bias: i32, mult: i64, shift: u32) -> i8 {
    let mut acc = bias as i64;
    for (a, b) in x.iter().zip(w) {
        acc += *a as i64 * *b as i64;
    }
    let acc = acc.max(0);
    ((acc * mult + (1i64 << (shift - 1))) >> shift).clamp(0, 127) as i8
}

@@tests
/// Dot product, bias and requantization
#[test]
fn basic() {
    // 2*3 + (-1)*4 + 100 = 102; × 0.5 = 51
    assert_eq!(neuron(&[2, -1], &[3, 4], 100, 1 << 23, 24), 51);
}

/// ReLU zeroes negative sums
#[test]
fn relu() {
    assert_eq!(neuron(&[10], &[-10], 0, 1 << 24, 24), 0);
}

/// Extreme inputs don't overflow and saturate at 127
#[test]
fn extremes() {
    let x = [-128i8; 1000];
    let w = [-128i8; 1000];
    assert_eq!(neuron(&x, &w, i32::MAX, 1 << 24, 24), 127);
}

@@hint
Accumulate in `i64`: 1000 products of 128 × 128 plus `i32::MAX` overflows an `i32`.
:::

:::exercise final-rs-long-press A long-press detector
Write a `LongPress` state machine for a button sampled every few milliseconds. `update(&mut self, pressed: bool, now_ms: u32) -> Option<Event>`:

- when the button goes down, remember the time
- if it's held for `HOLD_MS` (1000 ms) or more, report `Event::Long` **once**, while it's still held
- when it's released before that, report `Event::Short`
- releasing after a long press reports nothing

@@starter
const HOLD_MS: u32 = 1000;

#[derive(Debug, PartialEq)]
enum Event {
    Short,
    Long,
}

struct LongPress {
    down_since: Option<u32>,
    reported_long: bool,
}

impl LongPress {
    fn new() -> LongPress {
        LongPress { down_since: None, reported_long: false }
    }

    fn update(&mut self, pressed: bool, now_ms: u32) -> Option<Event> {
        todo!()
    }
}

@@solution
const HOLD_MS: u32 = 1000;

#[derive(Debug, PartialEq)]
enum Event {
    Short,
    Long,
}

struct LongPress {
    down_since: Option<u32>,
    reported_long: bool,
}

impl LongPress {
    fn new() -> LongPress {
        LongPress { down_since: None, reported_long: false }
    }

    fn update(&mut self, pressed: bool, now_ms: u32) -> Option<Event> {
        match (pressed, self.down_since) {
            (true, None) => {
                self.down_since = Some(now_ms);
                self.reported_long = false;
                None
            }
            (true, Some(start)) if !self.reported_long && now_ms.wrapping_sub(start) >= HOLD_MS => {
                self.reported_long = true;
                Some(Event::Long)
            }
            (false, Some(_)) => {
                self.down_since = None;
                if self.reported_long { None } else { Some(Event::Short) }
            }
            _ => None,
        }
    }
}

@@tests
fn run(samples: &[(bool, u32)]) -> Vec<Event> {
    let mut lp = LongPress::new();
    samples.iter().filter_map(|&(p, t)| lp.update(p, t)).collect()
}

/// A quick press is Short
#[test]
fn short() {
    assert_eq!(run(&[(false, 0), (true, 10), (true, 200), (false, 300)]), vec![Event::Short]);
}

/// Holding reports Long once, while held, and nothing on release
#[test]
fn long() {
    let samples: Vec<(bool, u32)> = (0..30).map(|i| (i < 25, i * 50)).collect();
    assert_eq!(run(&samples), vec![Event::Long]);
}

/// Works across the u32 timer wrap-around
#[test]
fn wraps() {
    let start = u32::MAX - 100;
    let samples = [(true, start), (true, start.wrapping_add(500)), (true, start.wrapping_add(1100)), (false, start.wrapping_add(1200))];
    assert_eq!(run(&samples), vec![Event::Long]);
}

@@hint
`match (pressed, self.down_since)` covers the cases: just pressed, held long enough, released, and everything else.

@@hint
Use `now_ms.wrapping_sub(start)` for elapsed time: millisecond timers wrap around, just like MicroPython's `ticks_ms`.
:::

:::exercise final-rs-backoff Reconnect with backoff and jitter
A fleet of sensors reconnects to its broker after a failure. Write `backoff_ms(attempt: u32, base_ms: u64, cap_ms: u64, jitter: f64) -> u64`. The ceiling for attempt `n` (counting from 0) is `base_ms × 2ⁿ`, but never more than `cap_ms`. The delay is the ceiling multiplied by `jitter` (a random number in `0.0..1.0`, supplied by the caller so the function is testable), rounded down. It must never panic or overflow, for any `attempt`.

@@starter
fn backoff_ms(attempt: u32, base_ms: u64, cap_ms: u64, jitter: f64) -> u64 {
    todo!()
}

@@solution
fn backoff_ms(attempt: u32, base_ms: u64, cap_ms: u64, jitter: f64) -> u64 {
    let ceiling = base_ms.saturating_mul(2u64.saturating_pow(attempt)).min(cap_ms);
    (ceiling as f64 * jitter).floor() as u64
}

@@tests
/// Doubles each attempt, scaled by the jitter
#[test]
fn doubles() {
    assert_eq!(backoff_ms(0, 500, 60_000, 0.5), 250);
    assert_eq!(backoff_ms(3, 500, 60_000, 0.5), 2_000);
    assert_eq!(backoff_ms(3, 500, 60_000, 0.999), 3_996);
}

/// Never above the cap
#[test]
fn capped() {
    assert_eq!(backoff_ms(10, 500, 60_000, 0.5), 30_000);
}

/// Huge attempt numbers don't overflow or panic
#[test]
fn no_overflow() {
    assert_eq!(backoff_ms(64, 500, 60_000, 0.5), 30_000);
    assert_eq!(backoff_ms(u32::MAX, u64::MAX, u64::MAX, 0.0), 0);
}

/// Zero jitter means retry at once
#[test]
fn zero_jitter() {
    assert_eq!(backoff_ms(5, 500, 60_000, 0.0), 0);
}

@@hint
`2u64.saturating_pow(attempt)` and `saturating_mul` stop at `u64::MAX` instead of overflowing; then `.min(cap_ms)`.
:::

:::exercise final-rs-pid A PI(D) controller that doesn't wind up
Write a `Pid` with `new(kp, ki, kd, out_min, out_max)` and `update(&mut self, setpoint: f64, measurement: f64, dt: f64) -> f64`:

1. `error = setpoint - measurement`.
2. The derivative term uses the **measurement**, not the error, so changing the setpoint gives no kick: `-(measurement - previous_measurement) / dt`, and 0 on the first call.
3. A provisional integral is `integral + error × dt`, and the output is `kp × error + ki × provisional + kd × derivative`.
4. If that output is within `out_min..=out_max`, keep the provisional integral and return the output. Otherwise **don't** keep it (the integral stays as it was, so it can't wind up) and return the output clamped to the limits.

@@starter
struct Pid {
    kp: f64,
    ki: f64,
    kd: f64,
    out_min: f64,
    out_max: f64,
    integral: f64,
    previous: Option<f64>,
}

impl Pid {
    fn new(kp: f64, ki: f64, kd: f64, out_min: f64, out_max: f64) -> Pid {
        Pid { kp, ki, kd, out_min, out_max, integral: 0.0, previous: None }
    }

    fn update(&mut self, setpoint: f64, measurement: f64, dt: f64) -> f64 {
        todo!()
    }
}

@@solution
struct Pid {
    kp: f64,
    ki: f64,
    kd: f64,
    out_min: f64,
    out_max: f64,
    integral: f64,
    previous: Option<f64>,
}

impl Pid {
    fn new(kp: f64, ki: f64, kd: f64, out_min: f64, out_max: f64) -> Pid {
        Pid { kp, ki, kd, out_min, out_max, integral: 0.0, previous: None }
    }

    fn update(&mut self, setpoint: f64, measurement: f64, dt: f64) -> f64 {
        let error = setpoint - measurement;
        let derivative = match self.previous {
            Some(previous) => -(measurement - previous) / dt,
            None => 0.0,
        };
        self.previous = Some(measurement);
        let provisional = self.integral + error * dt;
        let output = self.kp * error + self.ki * provisional + self.kd * derivative;
        if output >= self.out_min && output <= self.out_max {
            self.integral = provisional;
            output
        } else {
            output.clamp(self.out_min, self.out_max)
        }
    }
}

@@tests
fn close(a: f64, b: f64) -> bool {
    (a - b).abs() < 1e-9
}

/// Proportional and integral terms
#[test]
fn p_and_i() {
    let mut pid = Pid::new(2.0, 0.5, 0.0, -100.0, 100.0);
    assert!(close(pid.update(10.0, 7.0, 0.1), 2.0 * 3.0 + 0.5 * 0.3));
    assert!(close(pid.update(10.0, 7.0, 0.1), 2.0 * 3.0 + 0.5 * 0.6));
}

/// The derivative acts on the measurement: a setpoint change gives no kick
#[test]
fn no_derivative_kick() {
    let mut pid = Pid::new(0.0, 0.0, 1.0, -100.0, 100.0);
    assert!(close(pid.update(20.0, 5.0, 0.1), 0.0));
    assert!(close(pid.update(80.0, 5.0, 0.1), 0.0));
    assert!(close(pid.update(80.0, 6.0, 0.1), -10.0));
}

/// Saturated for a long warm-up, the integral doesn't wind up, so the output leaves the limit as soon as it's close
#[test]
fn anti_windup() {
    let mut pid = Pid::new(1.0, 1.0, 0.0, 0.0, 10.0);
    for _ in 0..1000 {
        assert!(close(pid.update(100.0, 20.0, 0.1), 10.0));
    }
    let out = pid.update(100.0, 95.0, 0.1);
    assert!(out <= 10.0 && out >= 0.0);
    let near = pid.update(100.0, 99.5, 0.1);
    assert!(near < 10.0, "a wound-up integral would keep the output at the limit: {near}");
}

/// Clamped at both ends
#[test]
fn clamps() {
    let mut pid = Pid::new(5.0, 0.0, 0.0, -1.0, 1.0);
    assert!(close(pid.update(0.0, 10.0, 0.1), -1.0));
    assert!(close(pid.update(10.0, 0.0, 0.1), 1.0));
}

@@hint
Work out the provisional integral and the output first; only store the integral if the output is inside the limits.
:::

:::exercise final-rs-events Score a field log in events
A wrist band reports gesture **events**. Videos give the real gestures as `(start_ms, end_ms, label)`. Write `score_events(events: &[(u32, &str)], gestures: &[(u32, u32, &str)], tolerance_ms: u32) -> (usize, usize, usize)` returning `(hits, misses, false_alarms)`.

Take the events in order of time. An event matches a gesture with the **same label** whose window `start_ms..=end_ms + tolerance_ms` contains the event's time and that hasn't been matched yet; if several qualify, use the one with the earliest start. Each gesture can be matched at most once. Matched events are hits; unmatched events are false alarms; unmatched gestures are misses.

@@starter
fn score_events(events: &[(u32, &str)], gestures: &[(u32, u32, &str)], tolerance_ms: u32) -> (usize, usize, usize) {
    todo!()
}

@@solution
fn score_events(events: &[(u32, &str)], gestures: &[(u32, u32, &str)], tolerance_ms: u32) -> (usize, usize, usize) {
    let mut sorted: Vec<(u32, &str)> = events.to_vec();
    sorted.sort_by_key(|e| e.0);
    let mut order: Vec<usize> = (0..gestures.len()).collect();
    order.sort_by_key(|&i| gestures[i].0);
    let mut used = vec![false; gestures.len()];
    let mut hits = 0;
    for (t, label) in sorted {
        let found = order.iter().copied().find(|&i| {
            let (start, end, g) = gestures[i];
            !used[i] && g == label && start <= t && t <= end.saturating_add(tolerance_ms)
        });
        if let Some(i) = found {
            used[i] = true;
            hits += 1;
        }
    }
    (hits, gestures.len() - hits, events.len() - hits)
}

@@tests
/// A hit, a late but tolerated hit, a wrong label and a stray event
#[test]
fn mixed() {
    let gestures = [(1_000, 2_600, "wave"), (10_000, 11_600, "shake"), (20_000, 21_600, "circle")];
    let events = [(2_000, "wave"), (13_500, "shake"), (21_000, "wave"), (30_000, "shake")];
    assert_eq!(score_events(&events, &gestures, 2_400), (2, 1, 2));
}

/// One gesture can't be matched twice
#[test]
fn double_report() {
    let gestures = [(1_000, 2_600, "wave")];
    let events = [(2_000, "wave"), (2_400, "wave")];
    assert_eq!(score_events(&events, &gestures, 2_400), (1, 0, 1));
}

/// Events are taken in time order, whatever order they arrive in
#[test]
fn unsorted() {
    let gestures = [(1_000, 2_000, "shake"), (3_000, 4_000, "shake")];
    let events = [(3_500, "shake"), (1_500, "shake")];
    assert_eq!(score_events(&events, &gestures, 2_400), (2, 0, 0));
}

/// No events: every gesture is missed
#[test]
fn silent_device() {
    assert_eq!(score_events(&[], &[(0, 1_600, "wave")], 2_400), (0, 1, 0));
}

@@hint
Sort the events by time, and the gestures by start. For each event, find the first unused gesture with the same label whose tolerated window contains it.
:::

## You made it

If you've worked through the whole course, you've gone from `print("Hello")` to:

- clean, tested, packaged **Python**; data work with **pandas, SQL, Parquet and DuckDB**;
- the **maths and statistics** behind models, and how to judge evidence: experiments, Bayesian updating and causal questions;
- **classical ML** with imbalanced data, explanations, anomalies and recommenders; **applied ML** on time-ordered data, with forecasts, intervals and monitoring; and **deep learning**, from backpropagation to transformers and LoRA;
- **backends** with FastAPI that serve your models and tell you when they're unwell, and **LLM applications** that are evaluated, defended and served like any other model;
- **Rust**, from ownership and borrowing to traits, concurrency, async services and unsafe code;
- **ML in Rust**: models from scratch, PyO3 extensions, and services that prove they match the Python original;
- **embedded systems**: electronics, buses, fault-finding, control loops, interrupt-safe firmware, RTOS concepts, and updates that can't brick a device;
- **edge AI**: signals and spectra, anomaly detection, int8 models running bit-exact in firmware, and field evaluation that counts what users experience;
- and a **capstone** system, on a server, on a device or for a business, shipped with gates, canaries and a way back.

Most importantly, you've learned to be **skeptical of your own results**: to ask what was known at prediction time, what the baseline is, whether a difference is bigger than luck, whether the test data was really untouched, and whether the deployed system really computes what you tested. That habit separates professionals from people who just fit models, or just write firmware.

**Where next:** follow the 90-day plan in [ML careers and interviews](/learn/capstone/careers-and-interviews). Build something of your own (ideally something that solves a real problem for someone), contribute to an open-source Rust or ML project, read a paper a month, and write about what you learn. Good luck.
