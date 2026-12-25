---
title: Interrupt-safe data and DMA
summary: Share data between interrupt handlers and the main loop without races. Critical sections, what atomics a Cortex-M0+ really has, single-writer counters, lock-free single-producer single-consumer queues, DMA channels, descriptors and double buffering, cache coherency, and how to find a race that happens once a week.
minutes: 90
kind: lesson
language: rust
---

A patient monitor samples an ECG front end 500 times a second. An interrupt handler reads each sample over SPI and stores it; the main loop detects heartbeats, computes the heart rate and sends it to the nurses' station. In testing it's perfect. In the field, roughly once a day per device, the displayed heart rate jumps to an absurd value for one update and then returns to normal. Nobody can reproduce it on the bench, and the log shows nothing wrong with the sensor.

The bug is a few lines long: the main loop reads two related variables that the interrupt handler updates, and very occasionally the handler runs **between** the two reads. You met this race with the bottle counter in [Timers, interrupts and state machines](/learn/embedded-systems/timers-and-interrupts), and saw in [Reading C firmware](/learn/embedded-systems/reading-c-firmware) that C's `volatile` doesn't prevent it. This lesson is about the tools that do: critical sections, atomics (and the surprising limits of the RP2040's), lock-free queues, and **DMA**, the hardware that moves data while the CPU does something else, and which brings its own version of the same problem.

Interrupts can't run on the Rust Playground, so the runnable code here models them: either by trying every point where an interrupt could arrive, or with a second thread standing in for the interrupt handler. The firmware versions are shown as static code; they need a board.

## Where interrupts can strike

A line of Rust is not one step for the CPU. `count -= taken` is a **load** from RAM into a register, a **subtraction**, and a **store** back. An interrupt can arrive before any of them. Here's every possibility, for a flow meter whose interrupt handler adds one pulse while the main loop takes the ten it has counted:

```rust
// The main loop takes the pulse count with `count -= taken`, which the CPU does in
// three steps: load into a register, subtract, store back. The interrupt can arrive
// before any of them. Try every position.
fn main() {
    for irq_at in 0..=3 {
        let mut count: u32 = 10; // in RAM: 10 pulses so far
        let taken = 10; // the main loop reports these 10...
        let mut register = 0; // ...using a CPU register
        for step in 0..=3 {
            if step == irq_at {
                count += 1; // the ISR: one more pulse
            }
            match step {
                0 => register = count,   // load
                1 => register -= taken,  // subtract
                2 => count = register,   // store
                _ => {}
            }
        }
        let verdict = if count == 1 { "correct" } else { "LOST A PULSE" };
        println!("interrupt before step {irq_at}: count = {count} ({verdict})");
    }
}
```

Two of the four positions lose the pulse. That's the whole method for reasoning about races: list the points where the other context can run, and check each one. The window here is two instructions wide, so on a real chip it's hit rarely, which is exactly why such bugs survive testing.

The ECG monitor's bug is the second classic shape, a **torn read**: a value that takes more than one access to read. A 32-bit CPU reads a 64-bit timestamp as two 32-bit halves:

```rust
fn main() {
    // A 64-bit microsecond counter, kept as two 32-bit words because the
    // interrupt handler and the main loop both run on a 32-bit CPU.
    let (mut hi, mut lo): (u32, u32) = (0, u32::MAX); // the low word is about to roll over
    let lo_seen = lo; // the main loop reads the low word...
    // ...the timer interrupt fires here and adds one microsecond
    let (new_lo, carry) = lo.overflowing_add(1);
    lo = new_lo;
    if carry {
        hi += 1;
    }
    let hi_seen = hi; // ...then the main loop reads the high word
    let seen = ((hi_seen as u64) << 32) | lo_seen as u64;
    let actual = ((hi as u64) << 32) | lo as u64;
    let error_us = seen - actual;
    println!("main saw {seen} µs, the counter was {actual} µs");
    println!("off by {error_us} µs: {:.1} minutes in the future", error_us as f64 / 60e6);
}
```

A heart rate computed from an interval that's 71 minutes wrong is the absurd value on the nurses' screen. The same tearing happens with any pair of variables that must agree: a reading and its timestamp, a buffer pointer and its length, a minimum and a maximum.

## Rust won't let you share a plain variable

In C, the flow meter's `count` would be a global, and the compiler would accept the race. In Rust, a global you can change from two places is a `static mut`, and edition 2024 refuses even to take a reference to one:

```rust expect-error
static mut PULSES: u32 = 0;

fn on_pulse() {
    unsafe { PULSES += 1; } // the interrupt handler
}

fn main() {
    on_pulse();
    let pulses = unsafe { &PULSES }; // the main loop takes a reference to read it
    println!("{pulses}");
}
```

The error is `creating a shared reference to mutable static`. A non-`mut` `static` must be `Sync`, meaning safe to use from several contexts at once, and Rust only lets you put mutable data in one through types that are: atomics, and mutexes. On a microcontroller, the mutex is a critical section.

## Critical sections

A **critical section** stops the other context from running while you touch the shared data. On a single-core Cortex-M that means masking interrupts (the `cpsid i` instruction), doing the work, and restoring the previous state. Requests that arrive meanwhile wait, latched by the interrupt controller, as you saw with `machine.disable_irq()` in MicroPython.

The `critical-section` crate (version 1.2) gives every library the same API, and each platform supplies the implementation: `cortex-m` for single-core chips, and `rp2040-hal` or `embassy-rp` for the RP2040, whose two cores need more than masking interrupts (their implementation also takes one of the chip's hardware spinlocks, so the other core waits too). Its `Mutex` only hands out the data inside a critical section, as a borrow that can't outlive it:

```rust static
use core::cell::{Cell, RefCell};
use critical_section::Mutex;

static PULSES: Mutex<Cell<u32>> = Mutex::new(Cell::new(0));
static LATEST: Mutex<RefCell<Sample>> = Mutex::new(RefCell::new(Sample { t_us: 0, millivolts: 0 }));

#[derive(Clone, Copy)]
struct Sample {
    t_us: u64,
    millivolts: i16,
}

#[interrupt]
fn IO_IRQ_BANK0() {
    // clear the pin's interrupt flag here (HAL-specific)
    critical_section::with(|cs| {
        let pulses = PULSES.borrow(cs);
        pulses.set(pulses.get() + 1);
    });
}

fn take_pulses() -> u32 {
    critical_section::with(|cs| PULSES.borrow(cs).replace(0)) // read and reset, as one step
}

fn latest_sample() -> Sample {
    critical_section::with(|cs| *LATEST.borrow_ref(cs)) // both fields from the same update
}
```

`critical_section::with` hands the closure a token, `cs`, and `borrow(cs)` only accepts that token, so the compiler checks that every access really is inside a critical section. Copy the data out and do the slow work afterwards: the critical section adds its length to the latency of **every** interrupt in the system, as [Timers, interrupts and state machines](/learn/embedded-systems/timers-and-interrupts) showed.

Masking all interrupts is a blunt tool. Cortex-M3, M4, M7 and M33 cores also have a `BASEPRI` register that masks only interrupts at or below a chosen priority, so urgent ones still get in; the `cortex-m` crate provides it only on those cores. The Cortex-M0+ in the RP2040 has just the all-or-nothing mask (`PRIMASK`). Frameworks such as RTIC use these priority masks to build critical sections that block only the tasks that share a resource ([RTOS concepts](/learn/embedded-systems/rtos-concepts) comes back to this).

## Atomics, and what an M0+ really has

An **atomic** operation happens as one indivisible step, so no interrupt (or other core) can see it half done. Rust's `core::sync::atomic` has `AtomicU32`, `AtomicBool` and friends, with `load`, `store`, and read-modify-write operations such as `fetch_add`, `swap` and `compare_exchange` (compare-and-swap, CAS).

The read-modify-write operations need hardware help: on Arm, a pair of **exclusive** instructions (`LDREX`/`STREX`) that let the CPU detect whether anything touched the location in between, and retry. The Cortex-M3 and later have them. The **ARMv6-M** architecture of the Cortex-M0 and M0+ doesn't. The Rust standard library's own documentation says so plainly: "ARMv6-M and ARMv8-M baseline targets (`thumbv6m-*` and `thumbv8m.base-*`) only provide `load` and `store` operations, and do not support Compare and Swap (CAS) operations, such as `swap`, `fetch_add`, etc." So on `thumbv6m-none-eabi`, the RP2040's target, `AtomicU32::fetch_add` doesn't exist: the code doesn't compile. On the RP2350's Cortex-M33 (`thumbv8m.main-none-eabihf`) it does.

You have three ways round it:

| Approach | How | Cost |
| --- | --- | --- |
| A critical section | `critical_section::with` around the read-modify-write | interrupt latency while it runs |
| `portable-atomic` | the crate provides `fetch_add` and CAS on thumbv6m, implemented with a critical section (feature `critical-section`, or `unsafe-assume-single-core` on single-core chips) | the same latency, hidden behind a familiar API |
| A **single writer** | design the data so only one context writes each variable; the other only reads | nothing: plain loads and stores |

The third is the one experienced firmware engineers reach for first. If only the interrupt handler ever writes the pulse total, it can do `load`, add one, `store`: nothing can interrupt the handler in between except a higher-priority handler, which doesn't touch this variable. The main loop never resets the total; it remembers what it saw last time and subtracts, with `wrapping_sub`, so the total can roll over at `u32::MAX` without harm. You'll build exactly this in the exercises.

### Ordering: the data before the flag

Atomics also control **ordering**. When an interrupt handler writes a sample into a buffer and then sets a "ready" flag, the main loop must not see the flag before the sample. The compiler is free to reorder ordinary memory accesses unless told otherwise, and on bigger cores the CPU may reorder them too. The rule is simple to state:

- the writer publishes with a **Release** store (`flag.store(true, Ordering::Release)`): everything written before it is visible to whoever sees the flag;
- the reader checks with an **Acquire** load (`flag.load(Ordering::Acquire)`): nothing after it is read early.

`Relaxed` makes only the variable itself atomic, with no promise about anything else, which is right for a counter that carries no other data. [Locks, atomics and worker pools](/learn/professional-rust/locks-atomics-and-worker-pools) explains the memory model in full; for a firmware engineer, "Release when publishing, Acquire when consuming" covers almost every case.

## A lock-free queue between an interrupt and the main loop

A UART receiving GPS sentences, a CAN controller receiving frames, a button handler logging events: in each case an interrupt **produces** items and the main loop **consumes** them. The standard structure is a **single-producer, single-consumer (SPSC) ring buffer**. Its trick is that each index has exactly one writer: only the producer moves `tail`, only the consumer moves `head`. Each side reads the other's index but never writes it, so no read-modify-write is shared and plain atomic loads and stores are enough, which is why it works on an M0+.

Here's one, with a thread standing in for the interrupt handler and a million values passing through a 64-slot buffer:

```rust
use std::cell::UnsafeCell;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;

/// A single-producer, single-consumer ring buffer. With N slots it holds N - 1
/// items: one slot stays empty so that "full" and "empty" look different.
struct Spsc<const N: usize> {
    slots: [UnsafeCell<u32>; N],
    head: AtomicUsize, // next slot to read: only the consumer writes it
    tail: AtomicUsize, // next slot to write: only the producer writes it
}

// SAFETY: sound only with exactly one producer and one consumer. The producer
// writes a slot before publishing it with a Release store of `tail`; the consumer
// reads a slot only after an Acquire load of `tail` shows it, and hands it back
// with a Release store of `head`.
unsafe impl<const N: usize> Sync for Spsc<N> {}

impl<const N: usize> Spsc<N> {
    const fn new() -> Self {
        Spsc {
            slots: [const { UnsafeCell::new(0) }; N],
            head: AtomicUsize::new(0),
            tail: AtomicUsize::new(0),
        }
    }

    /// Producer side: the interrupt handler, say. Never waits.
    fn push(&self, value: u32) -> Result<(), u32> {
        let tail = self.tail.load(Ordering::Relaxed); // only we change it
        let next = (tail + 1) % N;
        if next == self.head.load(Ordering::Acquire) {
            return Err(value); // full: the caller decides what to drop
        }
        unsafe { *self.slots[tail].get() = value }; // 1. write the data
        self.tail.store(next, Ordering::Release); // 2. then publish it
        Ok(())
    }

    /// Consumer side: the main loop.
    fn pop(&self) -> Option<u32> {
        let head = self.head.load(Ordering::Relaxed); // only we change it
        if head == self.tail.load(Ordering::Acquire) {
            return None; // empty
        }
        let value = unsafe { *self.slots[head].get() }; // 1. read the data
        self.head.store((head + 1) % N, Ordering::Release); // 2. then free the slot
        Some(value)
    }
}

static QUEUE: Spsc<64> = Spsc::new();

fn main() {
    // A thread plays the interrupt handler; it pushes a million readings,
    // retrying when the queue is full.
    let producer = thread::spawn(|| {
        for i in 0..1_000_000u32 {
            while QUEUE.push(i).is_err() {
                std::hint::spin_loop();
            }
        }
    });
    let mut next = 0u32;
    while next < 1_000_000 {
        if let Some(value) = QUEUE.pop() {
            assert_eq!(value, next, "out of order or lost");
            next += 1;
        }
    }
    producer.join().unwrap();
    println!("received all {next} values, in order, with no lock");
}
```

Three things to notice:

- **The full queue is the producer's problem, and it must not wait.** An interrupt handler can't spin until the main loop catches up (the main loop can't run while the handler does). It drops the item and counts the drop, so the overrun shows up in your diagnostics instead of as missing data.
- **The `unsafe impl Sync` is a promise the type can't enforce.** Two producers would corrupt it. Real libraries make misuse impossible by **splitting** the queue into a `Producer` and a `Consumer` handle, each of which can be moved to one context. The one embedded Rust uses is `heapless::spsc::Queue` (version 0.9), which also uses only atomic loads and stores:

```rust static
use heapless::spsc::{Consumer, Producer, Queue};

static mut RX_QUEUE: Queue<u8, 256> = Queue::new(); // holds 255 bytes: one slot stays empty

// At start-up, once: split it and give the producer to the interrupt handler
// (through a critical_section::Mutex, or as an RTIC or Embassy resource).
let (producer, mut consumer): (Producer<'static, u8>, Consumer<'static, u8>) =
    unsafe { (*core::ptr::addr_of_mut!(RX_QUEUE)).split() };

// In the UART interrupt:     if producer.enqueue(byte).is_err() { overruns += 1; }
// In the main loop:          while let Some(byte) = consumer.dequeue() { parser.feed(byte); }
```

- **Size it from the worst case, not the average.** At 115,200 baud a UART delivers about 11,500 bytes a second. If the main loop can be busy for 20 ms (writing flash, say), 256 bytes is barely enough. Measure the longest gap between main-loop passes, multiply by the arrival rate, and add margin.

## DMA: data that moves by itself

At 8,000 samples a second, an interrupt per ADC sample costs the CPU 8,000 handler entries and exits every second. **DMA** (direct memory access) removes them: a DMA controller is a small engine that copies data between peripherals and memory on its own, while the CPU runs other code or sleeps. You configure a **channel** with:

- a **source** and **destination** address, and whether each one increments after every transfer (a peripheral's data register stays put; a buffer in RAM moves along);
- a **transfer count** and an item size (8, 16 or 32 bits);
- a **pacing signal** (the RP2040 calls it DREQ): the peripheral tells the DMA when it has data, so the copy goes at the ADC's or UART's speed, not as fast as possible;
- what to do at the end: raise an interrupt, and optionally trigger another channel.

The RP2040 has 12 DMA channels and the RP2350 has 16. Bigger systems describe whole sequences of transfers with **descriptors**: small structures in RAM, each holding the addresses and count for one transfer plus a pointer to the next, which the DMA engine follows by itself (scatter-gather). The RP2040 gets a similar effect by letting one channel reprogram another, and by **chaining**: when channel A finishes, it starts channel B.

The RP2040 and RP2350 add a third kind of helper, **PIO** (programmable I/O): blocks of small state machines (two blocks of four on the RP2040) that each run a tiny program, a few instructions long, to wiggle and sample pins with cycle-exact timing. They implement protocols the chip has no peripheral for (WS2812 LED strips, extra UARTs, I2S audio, quadrature encoders), and each has FIFOs that DMA can fill and empty, so a PIO program plus a DMA channel can stream data to or from pins with no CPU involvement at all. embassy-rp and the Pico SDK include PIO drivers for the common cases.

Here's DMA in embassy-rp 0.10: the ADC driver's `read_many` takes a DMA channel, and the CPU is free (or asleep) while 512 samples arrive:

```rust static
use embassy_rp::adc::{self, Adc, Channel, Config};
use embassy_rp::bind_interrupts;
use embassy_rp::dma;
use embassy_rp::gpio::Pull;
use embassy_rp::peripherals::DMA_CH0;

bind_interrupts!(struct Irqs {
    ADC_IRQ_FIFO => adc::InterruptHandler;
    DMA_IRQ_0 => dma::InterruptHandler<DMA_CH0>;
});

#[embassy_executor::main]
async fn main(_spawner: embassy_executor::Spawner) {
    let p = embassy_rp::init(Default::default());
    let mut adc = Adc::new(p.ADC, Irqs, Config::default());
    let mut vibration = Channel::new_pin(p.PIN_26, Pull::None);
    let mut dma = dma::Channel::new(p.DMA_CH0, Irqs);
    let mut block = [0u16; 512];
    loop {
        // 48 MHz / (5999 + 1) = 8 kHz. The DMA copies each result from the ADC's FIFO
        // into `block`; this task sleeps until the last one lands.
        adc.read_many(&mut vibration, &mut block, 5999, &mut dma).await.unwrap();
        analyse(&block);
    }
}
```

This captures one block per call, so no samples are taken while `analyse` runs. For many sensors that gap is fine. For vibration analysis, audio or power metering it isn't: the signal must be continuous.

### Double buffering

The answer is **double buffering** (also called ping-pong): two buffers, A and B. The DMA fills A; when A is full, it switches to B at once (chaining makes the switch happen in hardware, without waiting for the CPU) and an interrupt tells the CPU that A is ready. The CPU processes A while B fills, then hands A back. As long as processing a block takes less time than capturing one, nothing is lost.

When it takes longer, you have an **overrun**, and the firmware must decide what happens, because the DMA won't wait. Either it overwrites a buffer the CPU hasn't finished with (corrupted data that looks valid, the worst outcome), or the driver re-arms the DMA on a buffer it already filled and that block is dropped (a gap, which you can count and report). Good drivers choose the second, and number every block so the code downstream can see the gap.

### Buffers the CPU must not touch

DMA writes memory behind the compiler's back, which makes it a race with the CPU:

- **Ownership.** While a transfer runs, the buffer belongs to the DMA. Reading it gives half-old, half-new data; writing it corrupts the transfer. Rust expresses this by borrowing the buffer mutably for the whole transfer. Embassy's DMA `Transfer` future borrows it and, if the future is dropped early, its `Drop` aborts the channel and waits for it to stop. That's also why embassy-rp's raw `Channel::copy` is an `unsafe fn`: if someone leaked the future with `mem::forget`, the drop would never run and the DMA would keep writing into memory that's been reused.
- **Lifetime.** A buffer on the stack of a function that returns while the DMA is still writing is the DMA version of a dangling pointer, and a favourite C bug. Use a `static` buffer, or one that provably outlives the transfer.
- **Ordering.** The compiler must not move writes to the buffer after the instruction that starts the DMA, or reads of it before the completion check. Drivers put a `compiler_fence(Ordering::SeqCst)` around starting a transfer (embassy-rp's does).
- **Caches.** The RP2040 and RP2350 have no data cache (the RP2040's cache sits in front of flash only), so the CPU and DMA always see the same RAM. Faster chips (Cortex-M7 parts such as the STM32H7 and i.MX RT) do have a data cache, and then the CPU can be looking at a stale cached copy. Before the DMA **reads** a buffer the CPU wrote, **clean** the cache over it (write dirty lines to RAM); after the DMA **writes** a buffer, **invalidate** the cache over it before the CPU reads. Align such buffers to the cache line size (32 bytes on the M7) so that cleaning or invalidating them doesn't touch neighbouring variables, or place DMA buffers in a region configured as non-cacheable.

## Worked case: a pump vibration monitor

A water utility fits vibration monitors to its pumps: an accelerometer sampled at 8 kHz in blocks of 512 samples (64 ms per block). For each block the firmware computes the RMS level and a spectrum, which takes 41 ms. Every 25th block it also sends a summary over a low-power radio, which adds 55 ms. On average the CPU is busy about 75% of the time, so it looks comfortable. Is it? Here's a simulation of 1,000 blocks with two, three and four buffers, using the drop-and-count policy:

```rust
/// Processing time for block k, in ms: the RMS and spectrum take 41 ms, and every
/// 25th block the radio also sends a summary, which adds 55 ms.
fn processing_ms(k: u32) -> f64 {
    if k % 25 == 24 { 41.0 + 55.0 } else { 41.0 }
}

/// Simulate `blocks` DMA blocks of `period_ms` each, with `buffers` buffers.
/// When a block finishes and there's no free buffer for the next one, the driver
/// re-arms the DMA on the buffer it just filled: that block is lost.
/// Returns (blocks lost, worst delay from a block's end to the end of its processing).
fn simulate(buffers: usize, blocks: u32, period_ms: f64) -> (u32, f64) {
    let mut done_at: Vec<f64> = Vec::new(); // when each accepted block's buffer is released
    let mut cpu_free_at = 0.0;
    let (mut lost, mut worst) = (0, 0.0f64);
    for k in 0..blocks {
        let end = (k + 1) as f64 * period_ms;
        let busy = done_at.iter().filter(|&&t| t > end).count(); // buffers still full or in use
        if busy + 2 > buffers {
            lost += 1; // this block's buffer must be reused at once
            continue;
        }
        let start = end.max(cpu_free_at);
        cpu_free_at = start + processing_ms(k);
        done_at.push(cpu_free_at);
        worst = worst.max(cpu_free_at - end);
    }
    (lost, worst)
}

fn main() {
    let blocks = 1000; // 512 samples at 8 kHz = 64 ms per block, about 64 seconds in all
    for buffers in [2, 3, 4] {
        let (lost, worst) = simulate(buffers, blocks, 64.0);
        println!("{buffers} buffers: {lost:>3} of {blocks} blocks lost, worst latency {worst:.0} ms");
    }
}
```

With two buffers, every radio transmission costs a block: 39 of 1,000 lost, about 4% of the data, and always the block right after a transmission, which a careless analysis would never notice. A third buffer absorbs the 32 ms of extra work, because the normal blocks leave 23 ms of slack each to catch up. The lessons generalise: average load says little; **the worst case over one period decides**, and a buffer is often cheaper than a faster CPU. The other fix is to move the radio work to a lower priority so that it can be interrupted, which is the subject of [RTOS concepts](/learn/embedded-systems/rtos-concepts).

## Finding races

Races hide from testing because the window is tiny. What works:

- **Reason about every interleaving point.** For each piece of shared data, list who writes it and who reads it, and ask "what if the other side runs between these two lines?", as at the start of this lesson. Code review for firmware does exactly this.
- **Widen the window on purpose.** In a test build, add a short busy-wait between the two reads, or fire the interrupt from a fast timer. A once-a-week race becomes once-a-second.
- **Count what can't happen.** Overrun counters on queues and DMA buffers, a sequence number on every block, a check that timestamps never go backwards: report them in your telemetry. A counter that isn't zero is a race you haven't found yet.
- **Watch it on an instrument.** Toggle a spare GPIO at the start and end of the handler and of the critical section, and look at both on a logic analyser ([Finding hardware faults](/learn/embedded-systems/finding-hardware-faults)): overlaps and long gaps are visible at a glance.
- **Test the logic on the host.** Queues and state machines written in plain Rust can be hammered by threads, as above, and model-checked: the `loom` crate runs a concurrent test under every possible interleaving.

## Common mistakes

- **Treating `volatile` as thread-safe.** It stops the compiler caching a value; it doesn't make a read-modify-write atomic or stop a torn read.
- **Reaching for `fetch_add` on an RP2040** and being surprised it doesn't compile; or pulling in `portable-atomic` without noticing that every operation now masks interrupts.
- **Long critical sections**: formatting a log line or writing flash inside one. Copy, release, then work.
- **Waiting in an interrupt handler** for the main loop to make room in a queue: it never will.
- **Reading related values separately** (a pointer and its length, a value and its timestamp) when they must be read together.
- **A DMA buffer on the stack**, or touched by the CPU during a transfer.
- **Forgetting cache maintenance** when moving a design from a cacheless M0+ or M33 to an M7.
- **Sizing queues and buffers for the average** instead of the longest busy period.

## How it's done at work

Teams keep the code that runs in interrupt context tiny and review it line by line: clear the flag, move the data (into a queue or a DMA buffer), signal the main loop or a task, return. Shared state goes through a small number of well-tested primitives (an SPSC queue such as `heapless::spsc`, a critical-section mutex, Embassy's channels and signals, or an RTOS's queues), never through ad hoc globals. Static analysis and coding rules (MISRA in C, the `static_mut_refs` lint and `Sync` in Rust) catch the obvious cases; the rest are found by reviewers asking "what if an interrupt arrives here?" and by overrun counters in field telemetry. For DMA, engineers start from the vendor's or HAL's example for that peripheral, keep buffers `static` and aligned, and write down which side owns each buffer at each moment, because that table is what reviewers check.

## Practice

:::exercise emb-rs-torn-read Read a 64-bit counter safely
A timer keeps a 64-bit microsecond count in two 32-bit registers, which the hardware updates on its own between your reads. Write `read_counter(read_hi, read_lo) -> u64`, where `read_hi()` and `read_lo()` each read one register.

Reading the two halves one after the other gives a value that's about 71 minutes wrong whenever the low word rolls over in between. The standard fix: read the high word, then the low word, then the high word again. If the two high reads agree, the low word belongs with them; if not, the low word rolled over, so try again.

@@starter
fn read_counter(mut read_hi: impl FnMut() -> u32, mut read_lo: impl FnMut() -> u32) -> u64 {
    todo!()
}

@@solution
fn read_counter(mut read_hi: impl FnMut() -> u32, mut read_lo: impl FnMut() -> u32) -> u64 {
    loop {
        let hi = read_hi();
        let lo = read_lo();
        if read_hi() == hi {
            return ((hi as u64) << 32) | lo as u64;
        }
    }
}

@@tests
use std::cell::Cell;

/// Reads `start`, advancing the counter by `step` µs after every register read.
fn run(start: u64, step: u64) -> (u64, u64, u32) {
    let counter = Cell::new(start);
    let reads = Cell::new(0u32);
    let advance = || {
        reads.set(reads.get() + 1);
        counter.set(counter.get() + step);
    };
    let value = read_counter(
        || { let v = (counter.get() >> 32) as u32; advance(); v },
        || { let v = counter.get() as u32; advance(); v },
    );
    (value, counter.get(), reads.get())
}

/// A counter that doesn't move gives its exact value
#[test]
fn still() {
    assert_eq!(run(0x0000_0005_1234_5678, 0).0, 0x0000_0005_1234_5678);
}

/// A rollover during the read never gives a value outside the time the read took
#[test]
fn rollover() {
    for start in [0xFFFF_FFFFu64, 0x0000_0001_FFFF_FFFE, 0x0000_0009_FFFF_FFFF] {
        let (value, end, _) = run(start, 1);
        assert!(value >= start && value <= end, "read {value:#x}, but the counter went from {start:#x} to {end:#x}");
    }
}

/// Without a rollover, three register reads are enough
#[test]
fn cheap() {
    let (value, end, reads) = run(0x0000_0002_0000_0000, 1);
    assert!(value >= 0x0000_0002_0000_0000 && value <= end);
    assert_eq!(reads, 3, "read the registers {reads} times");
}

/// A fast-moving counter still gives a consistent value
#[test]
fn fast() {
    let (value, end, _) = run(0x0000_0003_FFFF_F000, 0x400);
    assert!(value >= 0x0000_0003_FFFF_F000 && value <= end, "read {value:#x}");
}

@@hint
`loop { let hi = read_hi(); let lo = read_lo(); if read_hi() == hi { return ...; } }`

@@hint
Combine the halves with `((hi as u64) << 32) | lo as u64`.
:::

:::exercise emb-rs-single-writer Count pulses without compare-and-swap
A flow meter's interrupt handler counts pulses, and the main loop reports how many arrived since its last report. The chip is a Cortex-M0+, so the starter's `M0AtomicU32` offers what that core has: `load` and `store`, and nothing else.

Make the interrupt handler the **only writer**:

- `PulseCounter::on_pulse(&self)` (interrupt handler): add one to the total, wrapping from `u32::MAX` to 0.
- `PulseCounter::total(&self) -> u32`: read the total.
- `Reader::new(counter) -> Reader` remembers the current total; `Reader::take(&mut self, counter) -> u32` returns how many pulses arrived since the last `take` (or since `new`). The main loop never writes the counter, so use `wrapping_sub` to survive the total rolling over.

@@starter
use std::sync::atomic::{AtomicU32, Ordering};

/// What a Cortex-M0+ gives you: atomic load and store of a u32, and nothing else.
pub struct M0AtomicU32(AtomicU32);

impl M0AtomicU32 {
    pub const fn new(value: u32) -> Self {
        M0AtomicU32(AtomicU32::new(value))
    }
    pub fn load(&self) -> u32 {
        self.0.load(Ordering::Acquire)
    }
    pub fn store(&self, value: u32) {
        self.0.store(value, Ordering::Release)
    }
}

pub struct PulseCounter {
    total: M0AtomicU32,
}

impl PulseCounter {
    /// Tests use this to start near the top of the range.
    pub const fn starting_at(total: u32) -> Self {
        PulseCounter { total: M0AtomicU32::new(total) }
    }

    pub fn on_pulse(&self) {
        todo!()
    }

    pub fn total(&self) -> u32 {
        todo!()
    }
}

pub struct Reader {
    last: u32,
}

impl Reader {
    pub fn new(counter: &PulseCounter) -> Reader {
        todo!()
    }

    pub fn take(&mut self, counter: &PulseCounter) -> u32 {
        todo!()
    }
}

@@solution
use std::sync::atomic::{AtomicU32, Ordering};

/// What a Cortex-M0+ gives you: atomic load and store of a u32, and nothing else.
pub struct M0AtomicU32(AtomicU32);

impl M0AtomicU32 {
    pub const fn new(value: u32) -> Self {
        M0AtomicU32(AtomicU32::new(value))
    }
    pub fn load(&self) -> u32 {
        self.0.load(Ordering::Acquire)
    }
    pub fn store(&self, value: u32) {
        self.0.store(value, Ordering::Release)
    }
}

pub struct PulseCounter {
    total: M0AtomicU32,
}

impl PulseCounter {
    /// Tests use this to start near the top of the range.
    pub const fn starting_at(total: u32) -> Self {
        PulseCounter { total: M0AtomicU32::new(total) }
    }

    pub fn on_pulse(&self) {
        // Safe without CAS: this handler is the only writer, and nothing that
        // writes the total can run between the load and the store.
        let n = self.total.load();
        self.total.store(n.wrapping_add(1));
    }

    pub fn total(&self) -> u32 {
        self.total.load()
    }
}

pub struct Reader {
    last: u32,
}

impl Reader {
    pub fn new(counter: &PulseCounter) -> Reader {
        Reader { last: counter.total() }
    }

    pub fn take(&mut self, counter: &PulseCounter) -> u32 {
        let now = counter.total();
        let delta = now.wrapping_sub(self.last);
        self.last = now;
        delta
    }
}

@@tests
use std::sync::Arc;
use std::thread;

/// Counts pulses between reports
#[test]
fn counts() {
    let c = PulseCounter::starting_at(0);
    let mut r = Reader::new(&c);
    for _ in 0..7 {
        c.on_pulse();
    }
    assert_eq!(r.take(&c), 7);
    assert_eq!(r.take(&c), 0);
    c.on_pulse();
    assert_eq!(r.take(&c), 1);
    assert_eq!(c.total(), 8);
}

/// The total wraps at u32::MAX and the reports stay right
#[test]
fn wraps() {
    let c = PulseCounter::starting_at(u32::MAX - 2);
    let mut r = Reader::new(&c);
    for _ in 0..5 {
        c.on_pulse();
    }
    assert_eq!(c.total(), 2, "the total should wrap to 0 after u32::MAX");
    assert_eq!(r.take(&c), 5);
}

/// A reader created later only sees pulses after it was created
#[test]
fn late_reader() {
    let c = PulseCounter::starting_at(1000);
    c.on_pulse();
    let mut r = Reader::new(&c);
    c.on_pulse();
    assert_eq!(r.take(&c), 1);
}

/// With pulses arriving from another thread, no pulse is lost or counted twice
#[test]
fn concurrent() {
    let c = Arc::new(PulseCounter::starting_at(u32::MAX - 50_000));
    let mut r = Reader::new(&c);
    let isr = {
        let c = Arc::clone(&c);
        thread::spawn(move || {
            for _ in 0..200_000 {
                c.on_pulse();
            }
        })
    };
    let mut reported: u64 = 0;
    while !isr.is_finished() {
        reported += r.take(&c) as u64;
    }
    isr.join().unwrap();
    reported += r.take(&c) as u64;
    assert_eq!(reported, 200_000);
}

@@hint
`on_pulse` is `let n = self.total.load(); self.total.store(n.wrapping_add(1));`. That's only safe because nothing else ever writes `total`.

@@hint
In `take`, read the total once, return `now.wrapping_sub(self.last)`, and remember `now`.
:::

:::exercise emb-rs-spsc A queue that uses every slot
The SPSC queue in the lesson wastes a slot to tell "full" from "empty". Another design uses **free-running counters**: `head` and `tail` count every item ever popped and pushed, and only wrap at `usize::MAX`. The slot for a counter is `counter % N`, the number of items is `tail.wrapping_sub(head)`, and the queue is full when that equals `N`. Because a `usize` wraps at a power of two, this only works when `N` is a power of two (the starter checks).

Write `push` (`Err(value)` when full), `pop` and `len`, using Acquire and Release as in the lesson. The tests start the counters near `usize::MAX`, as after years of uptime, and pass 200,000 values between two threads.

@@starter
use std::cell::UnsafeCell;
use std::sync::atomic::{AtomicUsize, Ordering};

pub struct Spsc<const N: usize> {
    slots: [UnsafeCell<u32>; N],
    head: AtomicUsize, // items popped so far (wrapping); only the consumer writes it
    tail: AtomicUsize, // items pushed so far (wrapping); only the producer writes it
}

// SAFETY: one producer and one consumer only, as in the lesson.
unsafe impl<const N: usize> Sync for Spsc<N> {}

impl<const N: usize> Spsc<N> {
    pub const fn new() -> Self {
        Self::starting_at(0)
    }

    /// Both counters start at `count`: tests use this to simulate a long uptime.
    pub const fn starting_at(count: usize) -> Self {
        assert!(N.is_power_of_two(), "N must be a power of two");
        Spsc {
            slots: [const { UnsafeCell::new(0) }; N],
            head: AtomicUsize::new(count),
            tail: AtomicUsize::new(count),
        }
    }

    pub fn push(&self, value: u32) -> Result<(), u32> {
        todo!()
    }

    pub fn pop(&self) -> Option<u32> {
        todo!()
    }

    pub fn len(&self) -> usize {
        todo!()
    }
}

@@solution
use std::cell::UnsafeCell;
use std::sync::atomic::{AtomicUsize, Ordering};

pub struct Spsc<const N: usize> {
    slots: [UnsafeCell<u32>; N],
    head: AtomicUsize, // items popped so far (wrapping); only the consumer writes it
    tail: AtomicUsize, // items pushed so far (wrapping); only the producer writes it
}

// SAFETY: one producer and one consumer only, as in the lesson.
unsafe impl<const N: usize> Sync for Spsc<N> {}

impl<const N: usize> Spsc<N> {
    pub const fn new() -> Self {
        Self::starting_at(0)
    }

    /// Both counters start at `count`: tests use this to simulate a long uptime.
    pub const fn starting_at(count: usize) -> Self {
        assert!(N.is_power_of_two(), "N must be a power of two");
        Spsc {
            slots: [const { UnsafeCell::new(0) }; N],
            head: AtomicUsize::new(count),
            tail: AtomicUsize::new(count),
        }
    }

    pub fn push(&self, value: u32) -> Result<(), u32> {
        let tail = self.tail.load(Ordering::Relaxed);
        let head = self.head.load(Ordering::Acquire);
        if tail.wrapping_sub(head) == N {
            return Err(value);
        }
        unsafe { *self.slots[tail % N].get() = value };
        self.tail.store(tail.wrapping_add(1), Ordering::Release);
        Ok(())
    }

    pub fn pop(&self) -> Option<u32> {
        let head = self.head.load(Ordering::Relaxed);
        let tail = self.tail.load(Ordering::Acquire);
        if head == tail {
            return None;
        }
        let value = unsafe { *self.slots[head % N].get() };
        self.head.store(head.wrapping_add(1), Ordering::Release);
        Some(value)
    }

    pub fn len(&self) -> usize {
        let tail = self.tail.load(Ordering::Acquire);
        let head = self.head.load(Ordering::Acquire);
        tail.wrapping_sub(head)
    }
}

@@tests
use std::sync::Arc;
use std::thread;

/// All N slots are usable, and the N + 1th push is refused
#[test]
fn full_capacity() {
    let q: Spsc<4> = Spsc::new();
    for i in 0..4 {
        assert_eq!(q.push(i), Ok(()), "push {i} into a queue of 4");
    }
    assert_eq!(q.len(), 4);
    assert_eq!(q.push(99), Err(99));
}

/// First in, first out; empty gives None
#[test]
fn fifo() {
    let q: Spsc<8> = Spsc::new();
    assert_eq!(q.pop(), None);
    q.push(1).unwrap();
    q.push(2).unwrap();
    assert_eq!(q.pop(), Some(1));
    q.push(3).unwrap();
    assert_eq!((q.pop(), q.pop(), q.pop()), (Some(2), Some(3), None));
    assert_eq!(q.len(), 0);
}

/// Keeps working when the counters wrap past usize::MAX
#[test]
fn counters_wrap() {
    let q: Spsc<4> = Spsc::starting_at(usize::MAX - 2);
    for round in 0..5u32 {
        for i in 0..4 {
            q.push(round * 10 + i).unwrap();
        }
        assert_eq!(q.push(0), Err(0), "round {round}: should be full");
        for i in 0..4 {
            assert_eq!(q.pop(), Some(round * 10 + i));
        }
        assert_eq!(q.pop(), None);
    }
}

/// A producer thread and a consumer thread pass 200,000 values in order
#[test]
fn two_threads() {
    let q: Arc<Spsc<16>> = Arc::new(Spsc::starting_at(usize::MAX - 1000));
    let producer = {
        let q = Arc::clone(&q);
        thread::spawn(move || {
            for i in 0..200_000u32 {
                while q.push(i).is_err() {
                    std::hint::spin_loop();
                }
            }
        })
    };
    let mut next = 0u32;
    while next < 200_000 {
        if let Some(v) = q.pop() {
            assert_eq!(v, next);
            next += 1;
        }
    }
    producer.join().unwrap();
}

@@hint
Full is `tail.wrapping_sub(head) == N`; empty is `head == tail`. The slot is `counter % N`, and counters move on with `wrapping_add(1)`.

@@hint
In `push`: load your own `tail` Relaxed and the other side's `head` Acquire; write the slot; then store `tail` with Release. `pop` is the mirror image.
:::

:::exercise emb-rs-ping-pong Ping-pong DMA buffers for the pump monitor
Write the buffer bookkeeping for the vibration monitor's double-buffered DMA. There are two buffers, each `Free`, `Filling` (the DMA is writing it), `Full` (waiting for the CPU) or `InUse` (the CPU is processing it). Blocks are numbered from 0 in the order the DMA captures them.

- `PingPong::new()`: buffer 0 is `Filling` and buffer 1 is `Free`; nothing lost yet.
- `on_dma_complete(&mut self)` (the DMA interrupt): the filling buffer has just completed a block. If the **other** buffer is `Free`, the completed one becomes `Full` (remember its block number) and the other becomes `Filling`. Otherwise the DMA must re-fill the same buffer, so the block just completed is **lost**: add one to `lost`. Either way, the next block has the next number.
- `take(&mut self) -> Option<(usize, u32)>` (main loop): if a buffer is `Full`, mark it `InUse` and return its index and block number.
- `release(&mut self, index) -> Result<(), BadRelease>` (main loop): an `InUse` buffer becomes `Free`; any other index or state is an error and changes nothing.

@@starter
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Buf {
    Free,
    Filling,
    Full,
    InUse,
}

#[derive(Debug, PartialEq)]
pub struct BadRelease;

pub struct PingPong {
    pub bufs: [Buf; 2],
    pub block: [u32; 2], // the block number each Full or InUse buffer holds
    pub filling: usize,  // which buffer the DMA is writing
    pub next_block: u32, // the number of the block being captured now
    pub lost: u32,
}

impl PingPong {
    pub fn new() -> Self {
        todo!()
    }

    pub fn on_dma_complete(&mut self) {
        todo!()
    }

    pub fn take(&mut self) -> Option<(usize, u32)> {
        todo!()
    }

    pub fn release(&mut self, index: usize) -> Result<(), BadRelease> {
        todo!()
    }
}

@@solution
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Buf {
    Free,
    Filling,
    Full,
    InUse,
}

#[derive(Debug, PartialEq)]
pub struct BadRelease;

pub struct PingPong {
    pub bufs: [Buf; 2],
    pub block: [u32; 2], // the block number each Full or InUse buffer holds
    pub filling: usize,  // which buffer the DMA is writing
    pub next_block: u32, // the number of the block being captured now
    pub lost: u32,
}

impl PingPong {
    pub fn new() -> Self {
        PingPong { bufs: [Buf::Filling, Buf::Free], block: [0, 0], filling: 0, next_block: 0, lost: 0 }
    }

    pub fn on_dma_complete(&mut self) {
        let other = 1 - self.filling;
        if self.bufs[other] == Buf::Free {
            self.bufs[self.filling] = Buf::Full;
            self.block[self.filling] = self.next_block;
            self.bufs[other] = Buf::Filling;
            self.filling = other;
        } else {
            self.lost += 1; // keep filling the same buffer: this block is dropped
        }
        self.next_block += 1;
    }

    pub fn take(&mut self) -> Option<(usize, u32)> {
        let index = self.bufs.iter().position(|&b| b == Buf::Full)?;
        self.bufs[index] = Buf::InUse;
        Some((index, self.block[index]))
    }

    pub fn release(&mut self, index: usize) -> Result<(), BadRelease> {
        match self.bufs.get(index) {
            Some(Buf::InUse) => {
                self.bufs[index] = Buf::Free;
                Ok(())
            }
            _ => Err(BadRelease),
        }
    }
}

@@tests
/// Nothing to take before the first block completes
#[test]
fn starts_filling() {
    let mut p = PingPong::new();
    assert_eq!(p.bufs, [Buf::Filling, Buf::Free]);
    assert_eq!(p.take(), None);
}

/// A fast CPU gets every block, alternating buffers
#[test]
fn alternates() {
    let mut p = PingPong::new();
    for expected in 0..6u32 {
        p.on_dma_complete();
        let (index, block) = p.take().expect("a full buffer");
        assert_eq!((index, block), ((expected % 2) as usize, expected));
        assert_eq!(p.release(index), Ok(()));
    }
    assert_eq!(p.lost, 0);
}

/// A slow CPU loses blocks, and the block numbers show the gap
#[test]
fn slow_cpu() {
    let mut p = PingPong::new();
    p.on_dma_complete(); // block 0 ready in buffer 0
    assert_eq!(p.take(), Some((0, 0)));
    p.on_dma_complete(); // block 1: buffer 0 still in use, so it's lost
    p.on_dma_complete(); // block 2: lost too
    assert_eq!(p.lost, 2);
    assert_eq!(p.bufs, [Buf::InUse, Buf::Filling]);
    p.release(0).unwrap();
    p.on_dma_complete(); // block 3 lands in buffer 1
    assert_eq!(p.take(), Some((1, 3)));
}

/// A full buffer the CPU hasn't taken also blocks the DMA
#[test]
fn not_taken() {
    let mut p = PingPong::new();
    p.on_dma_complete();
    p.on_dma_complete();
    assert_eq!(p.lost, 1);
    assert_eq!(p.take(), Some((0, 0)));
}

/// Releasing a buffer you don't hold is an error and changes nothing
#[test]
fn bad_release() {
    let mut p = PingPong::new();
    assert_eq!(p.release(0), Err(BadRelease));
    assert_eq!(p.release(7), Err(BadRelease));
    p.on_dma_complete();
    assert_eq!(p.release(0), Err(BadRelease), "a Full buffer hasn't been taken yet");
    let (i, _) = p.take().unwrap();
    assert_eq!(p.release(i), Ok(()));
    assert_eq!(p.release(i), Err(BadRelease), "released twice");
    assert_eq!(p.bufs, [Buf::Free, Buf::Filling]);
}

/// The pump monitor's timeline: 64 ms blocks, 41 ms of work, +55 ms every 25th block
#[test]
fn pump_timeline() {
    let mut p = PingPong::new();
    let mut holding: Option<(usize, u32)> = None;
    let mut busy_until = 0u32;
    let mut processed = Vec::new();
    for t in 0..64_000u32 {
        if let Some((i, _)) = holding {
            if t >= busy_until {
                p.release(i).unwrap();
                holding = None;
            }
        }
        if t > 0 && t % 64 == 0 {
            p.on_dma_complete();
        }
        if holding.is_none() {
            if let Some((i, block)) = p.take() {
                processed.push(block);
                busy_until = t + if block % 25 == 24 { 96 } else { 41 };
                holding = Some((i, block));
            }
        }
    }
    assert!(processed.windows(2).all(|w| w[0] < w[1]), "blocks out of order");
    assert_eq!(p.lost as usize + processed.len(), 999);
    assert_eq!(p.lost, 39);
}

@@hint
In `on_dma_complete`, look at `self.bufs[1 - self.filling]`. Only if it's `Free` do you mark the current one `Full`, store `self.next_block` in `self.block[...]`, and switch. Increment `next_block` in both cases.

@@hint
`take` can use `self.bufs.iter().position(|&b| b == Buf::Full)?`; `release` can `match self.bufs.get(index)`, which also handles an index out of range.
:::

:::quiz emb-isr-data-quiz Check your judgement
? Your RP2040 firmware needs a counter that two interrupt handlers (at different priorities) and the main loop all increment. `AtomicU32::fetch_add` doesn't compile. What do you do?
- [ ] Switch to `static mut` and `unsafe`
- [x] Wrap the increment in a critical section (directly, or through `portable-atomic`), or give each context its own counter and add them up when reading
- [ ] Mark the counter `volatile`
> The Cortex-M0+ has no compare-and-swap. With several writers you need a critical section; better still, make each counter single-writer and sum them in the reader.

? An interrupt handler runs at 10 kHz. A colleague's critical section in the main loop formats a log message and takes 300 µs. What's the risk?
- [ ] None: the interrupts are latched and run afterwards
- [x] Up to three interrupts' worth of events collapse into one latched request, so events are lost, and every interrupt is delayed by up to 300 µs
- [ ] The log message might be corrupted
> A latched request remembers *that* the source fired, not how many times. Keep critical sections to a few instructions: copy the data out, then format.

? A UART interrupt pushes bytes into an SPSC queue. The queue is full. What should the handler do?
- [ ] Wait until the main loop pops a byte
- [ ] Overwrite the oldest byte in place
- [x] Drop the byte and increment an overrun counter that the firmware reports
> The handler can't wait for the main loop, which can't run until the handler returns. Overwriting from the producer side would break the single-writer rule. Count the loss so it's visible.

? A function starts a DMA transfer into a local array and returns, and a later interrupt processes the data. Tests pass. What's wrong?
- [x] The array lived on the stack of a function that has returned, so the DMA writes into memory that's being reused
- [ ] Nothing, as long as the array is big enough
- [ ] DMA can't write to arrays
> The buffer must outlive the transfer: use a `static`, or an API (like Embassy's) that borrows it until the transfer completes.

? You move working DMA code from an RP2040 to a Cortex-M7 chip with a data cache. Received data is sometimes stale. Why?
- [ ] The M7 DMA is slower
- [x] The CPU reads cached copies of the buffer; invalidate the cache over the buffer after each receive (and clean it before each send), or make the buffer non-cacheable
- [ ] The buffers need to be `volatile`
> The RP2040 has no data cache, so the problem never showed. On cached cores, cache maintenance is part of every DMA transfer.

? The heart rate on a patient monitor is wrong for one update about once a day. What's the most productive first step?
- [ ] Add a median filter to hide the outliers
- [x] List every variable shared between the interrupt and the main loop, check each read for a point where the interrupt could split it, and add a check that timestamps never go backwards
- [ ] Increase the interrupt priority
> A rare, transient wrong value is the signature of a torn read or lost update. Hiding it with a filter leaves a real bug in a medical device.
:::

## What's next

You can now share data safely between an interrupt, the main loop and the DMA. [Async firmware with Embassy](/learn/embedded-systems/async-firmware-with-embassy) builds on exactly these pieces: its executor sleeps until an interrupt wakes a task, and its channels are critical-section-protected queues like the ones you've just written.
