---
title: RTOS concepts
summary: What a real-time operating system adds to firmware. Tasks, stacks and context switches, the scheduler, priorities and pre-emption versus cooperative async, utilisation and response-time analysis, mutexes and priority inversion (with the Mars Pathfinder case), semaphores and queues, stack sizing, FreeRTOS and Zephyr at a reading level, and when to choose an RTOS, Embassy or a plain loop.
minutes: 90
kind: lesson
language: rust
---

An electric-vehicle charger's controller does four jobs. Every 10 ms it checks the residual-current sensor and opens the contactor within a few milliseconds if current is leaking to earth: that's what stops a wet cable from becoming a fatal one. Every 100 ms it reads the energy meter, every 200 ms it updates the display, and once a second it talks to the operator's back office over the network. The first firmware is a simple loop that calls each job in turn. It passes every test on the bench. Then, on site, the network connection drops and comes back, and the firmware opens a new TLS connection: about 800 ms of cryptography on a small microcontroller, during which the loop calls nothing else. For most of a second, nobody is watching for leaking current.

[Async firmware with Embassy](/learn/embedded-systems/async-firmware-with-embassy) solves half of this: a task that **waits** gives the CPU away. But a task that **computes** for 800 ms has nothing to await. This lesson is about the other half: **pre-emption**, where a more urgent task interrupts a less urgent one at any instruction, and the operating systems built around it. You'll simulate schedulers, calculate worst-case response times, reproduce the priority-inversion bug that reset a spacecraft on Mars, and read enough FreeRTOS and Zephyr to find your way around the C code most products run.

## Tasks, stacks and context switches

A **real-time operating system** (RTOS) for a microcontroller is a small library, not an operating system in the desktop sense: no processes, no files, often no memory protection, and only a few kilobytes of code. What it provides is **tasks** (also called threads): functions that each look like their own `loop { ... }`, which the RTOS runs in turn.

Each task has:

- its own **stack**, sized when the task is created, holding its local variables and return addresses;
- a **task control block**: its priority, its state, and the saved CPU registers while it isn't running;
- a **state**: running (on the CPU), ready (could run, waiting for the CPU), blocked (waiting for a delay, a queue, a lock or an event) or suspended.

Switching from one task to another is a **context switch**: save the running task's registers on its own stack, pick the next task, restore its registers and stack pointer. On a Cortex-M the hardware pushes half the registers automatically on entry to an exception, and RTOS ports do the switch in a low-priority exception (`PendSV`), so a context switch costs tens to a few hundred cycles, depending on the RTOS and on whether floating-point registers must be saved: microseconds, not milliseconds. Measure it on your target if it matters.

Compare Embassy: its tasks are state machines that share **one** stack, because a task gives up the CPU only at an `.await`, where its state is saved in its future. That's why Embassy tasks are cheap in RAM, and also why they can't be interrupted in the middle of a computation: there's nowhere to save a half-finished function call.

## The scheduler

The **scheduler** decides which ready task runs. Almost every RTOS for microcontrollers uses **fixed-priority pre-emptive scheduling**:

- each task has a priority, set by the designer;
- the highest-priority ready task always runs;
- when a higher-priority task becomes ready (its delay expires, an interrupt gives it a semaphore, a queue it waits on gets a message), it **pre-empts** the running task immediately, not at the next convenient point;
- tasks of equal priority usually take turns on each tick (**time slicing**).

A periodic **tick** interrupt, typically every 1 ms, drives delays and time slicing. Some RTOSes go "tickless" when nothing is due, to let the chip sleep longer.

Here's the charger simulated both ways, 10 seconds in 1 ms steps, with the network task doing its 800 ms handshake once at start-up and 60 ms of work a second after that. Each task's deadline is the end of its period:

```rust
use std::collections::VecDeque;

/// A periodic task. `first` is the run time of its first job (a TLS handshake, say).
struct Task {
    name: &'static str,
    period: u32, // ms; the deadline is the end of the period
    run: u32,    // ms of CPU per job
    first: u32,
}

/// Simulate `horizon` ms in 1 ms steps. Tasks are listed highest priority first.
/// Returns each task's worst response time and number of missed deadlines.
fn simulate(tasks: &[Task], horizon: u32, preemptive: bool) -> Vec<(u32, u32)> {
    let mut jobs: Vec<VecDeque<(u32, u32)>> = tasks.iter().map(|_| VecDeque::new()).collect(); // (released, left)
    let mut stats = vec![(0u32, 0u32); tasks.len()];
    let mut running: Option<usize> = None;
    for t in 0..horizon {
        for (i, task) in tasks.iter().enumerate() {
            if t % task.period == 0 {
                let run = if t == 0 { task.first } else { task.run };
                jobs[i].push_back((t, run));
            }
        }
        // Pre-emptive: always the highest-priority ready task. Cooperative: a task
        // that has started keeps the CPU until its job is done.
        let keep = running.filter(|&i| !preemptive && !jobs[i].is_empty());
        running = keep.or_else(|| (0..tasks.len()).find(|&i| !jobs[i].is_empty()));
        if let Some(i) = running {
            let job = jobs[i].front_mut().unwrap();
            job.1 -= 1;
            if job.1 == 0 {
                let response = t + 1 - job.0;
                stats[i].0 = stats[i].0.max(response);
                if response > tasks[i].period {
                    stats[i].1 += 1;
                }
                jobs[i].pop_front();
            }
        }
    }
    stats
}

fn main() {
    let charger = [
        Task { name: "safety monitor", period: 10, run: 2, first: 2 },
        Task { name: "metering", period: 100, run: 15, first: 15 },
        Task { name: "display", period: 200, run: 30, first: 30 },
        Task { name: "network", period: 1000, run: 60, first: 800 }, // TLS handshake first
    ];
    for preemptive in [false, true] {
        println!("{}:", if preemptive { "pre-emptive priorities" } else { "cooperative (run to completion)" });
        for (task, (worst, missed)) in charger.iter().zip(simulate(&charger, 10_000, preemptive)) {
            println!("  {:<15} deadline {:>4} ms  worst response {:>4} ms  missed {missed}", task.name, task.period, worst);
        }
    }
}
```

Run to completion, the safety monitor waits up to 799 ms and misses 342 deadlines in ten seconds. With pre-emption it never waits at all: its worst response is its own 2 ms. Notice who pays: the network task, at the bottom, takes 1,600 ms to finish its handshake and misses its one-second deadline once. That's the design working as intended. Priorities decide **who suffers in an overload**, and you want it to be the job that can tolerate it.

Cooperative async behaves like the first case whenever a task computes without awaiting. Embassy's answer is to run urgent tasks in an `InterruptExecutor`: a second executor driven by an interrupt at a higher priority, which pre-empts the normal one. That's pre-emption by priority, built from the interrupt controller, with no RTOS. (Embassy 0.10's executor can also order ready tasks by priority or deadline, but within one executor a running task still runs until its next `.await`.)

## Timing analysis: will it meet its deadlines?

Simulation shows what happens in the cases you simulate. Industry also wants a guarantee, and for fixed priorities there's a classic method.

Start with **utilisation**: the fraction of the CPU each task needs, $U = \sum_i C_i / T_i$, where $C_i$ is the task's **worst-case execution time** (WCET) and $T_i$ its period. Over 1 (100%), the task set can't work on any scheduler. Liu and Layland proved in 1973 that if priorities follow the periods (shortest period, highest priority: **rate-monotonic** order) and

$$
U \le n \left(2^{1/n} - 1\right)
$$

for $n$ tasks, every deadline is met. The bound falls towards 69% for many tasks. It's sufficient but pessimistic: many task sets above it still work. To find out, compute each task's **worst-case response time** $R_i$: its own run time plus the time stolen by every release of a higher-priority task during it,

$$
R_i = C_i + \sum_{j \in hp(i)} \left\lceil \frac{R_i}{T_j} \right\rceil C_j
$$

$R_i$ appears on both sides, so you iterate from $R_i = C_i$ until it stops changing (it meets its deadline) or exceeds the deadline (it can miss):

```rust
/// Response-time analysis for fixed priorities. `tasks` are (period, run time) in ms,
/// highest priority first; the deadline is the period. Returns each response time,
/// or None if it exceeds the deadline.
fn response_times(tasks: &[(u32, u32)]) -> Vec<Option<u32>> {
    let mut result = Vec::new();
    for (i, &(period, run)) in tasks.iter().enumerate() {
        let mut r = run;
        loop {
            // Interference: every release of a higher-priority task within r.
            let next = run + tasks[..i].iter().map(|&(p, c)| r.div_ceil(p) * c).sum::<u32>();
            if next == r || next > period {
                result.push((next <= period).then_some(next));
                break;
            }
            r = next;
        }
    }
    result
}

fn main() {
    let names = ["safety monitor", "metering", "display", "network"];
    for (label, network_run) in [("normal job", 60), ("TLS handshake", 800)] {
        let tasks = [(10, 2), (100, 15), (200, 30), (1000, network_run)];
        let u: f64 = tasks.iter().map(|&(p, c)| c as f64 / p as f64).sum();
        let n = tasks.len() as f64;
        let bound = n * (2f64.powf(1.0 / n) - 1.0);
        println!("{label}: utilisation {u:.2}, Liu and Layland bound for {n} tasks {bound:.3}");
        for (name, r) in names.iter().zip(response_times(&tasks)) {
            match r {
                Some(r) => println!("  {name:<15} worst response {r} ms"),
                None => println!("  {name:<15} can miss its deadline"),
            }
        }
    }
}
```

The analysis agrees with the simulation: 57 ms for the display, a guaranteed 2 ms for the safety monitor even during the handshake, and the network task the only one at risk. The analysis is only as good as its inputs:

- **WCET** is the hard part. Measure it on the target with optimisation on, under the worst inputs you can construct, by toggling a GPIO around the code and watching it on a logic analyser, or with the cycle counter on cores that have one. Add margin; safety-critical teams also use static WCET analysis tools.
- **Interrupts** steal time too: add each interrupt handler as a top-priority task.
- **Blocking**: time a task waits for a lock held by a lower-priority task adds to its response time. That's the next section, and the exercise.
- **Jitter**: if a task's start varies (because higher-priority work delayed it), its output varies too. Control loops and sampling care about jitter as much as about deadlines.

## Mutexes and priority inversion

Tasks that share data need mutual exclusion, and an RTOS provides a **mutex**: a task that wants the shared data takes the mutex, and if another task holds it, the first one **blocks** until it's given back. That's correct, but it lets a low-priority task delay a high-priority one, which is unavoidable and short if the lock is held briefly. What turns it into a disaster is a **third** task.

In July 1997, a few days after Mars Pathfinder landed, the lander's computer started resetting itself, losing each day's remaining activities. Glenn Reeves, the mission's flight software cognizant engineer at JPL, later described the cause. The software ran on the VxWorks RTOS with pre-emptive priorities. A high-priority task (`bc_dist`) distributed data from the spacecraft's data bus, and had to finish within each 1/8-second bus cycle; another task (`bc_sched`) checked that it had, and treated a miss as a fatal error and reset the computer. The low-priority task for the meteorological instrument (ASI/MET) had taken a mutex inside VxWorks' `select()` mechanism. `bc_dist` then needed the same mutex and blocked, waiting for the weather task to give it back. But several **medium**-priority tasks were ready, and they pre-empted the weather task, so it couldn't run to release the mutex, so `bc_dist` couldn't run either. The highest-priority task was effectively running at the lowest priority: **priority inversion**. The next bus cycle found `bc_dist` unfinished, and the spacecraft reset.

Here's the same shape in miniature, with priorities where a higher number is more urgent (as in FreeRTOS):

```rust
/// One job: released at `release`, then a list of steps, each (ms of CPU, holds the lock?).
struct Job {
    name: &'static str,
    priority: u8, // higher number = more urgent, as in FreeRTOS
    release: u32,
    steps: Vec<(u32, bool)>,
}

fn main() {
    // Shaped like Pathfinder: the urgent bus task needs a lock that the
    // low-priority weather task holds, and a long medium-priority job arrives.
    let mut jobs = vec![
        Job { name: "bus (high)", priority: 3, release: 2, steps: vec![(2, true), (8, false)] },
        Job { name: "comms (medium)", priority: 2, release: 3, steps: vec![(150, false)] },
        Job { name: "weather (low)", priority: 1, release: 0, steps: vec![(5, true), (5, false)] },
    ];
    let mut lock_holder: Option<usize> = None;
    let mut timeline: Vec<(usize, u32)> = Vec::new(); // (job, how many ms in a row)
    for t in 0..400 {
        // Runnable: released, not finished, and not waiting for a lock someone else holds.
        let runnable = |i: usize, j: &Job| {
            t >= j.release
                && !j.steps.is_empty()
                && !(j.steps[0].1 && lock_holder.is_some_and(|h| h != i))
        };
        let pick = (0..jobs.len()).filter(|&i| runnable(i, &jobs[i])).max_by_key(|&i| jobs[i].priority);
        let Some(i) = pick else { continue };
        let step = &mut jobs[i].steps[0];
        if step.1 {
            lock_holder = Some(i); // take (or keep) the lock
        }
        step.0 -= 1;
        if step.0 == 0 {
            let held = step.1;
            jobs[i].steps.remove(0);
            if held && !jobs[i].steps.first().is_some_and(|s| s.1) {
                lock_holder = None; // release it
            }
            if jobs[i].steps.is_empty() {
                println!("{:<15} finished at {:>3} ms (released at {} ms)", jobs[i].name, t + 1, jobs[i].release);
            }
        }
        match timeline.last_mut() {
            Some((last, n)) if *last == i => *n += 1,
            _ => timeline.push((i, 1)),
        }
    }
    let order: Vec<String> = timeline.iter().map(|&(i, n)| format!("{} {n} ms", jobs[i].name)).collect();
    println!("CPU: {}", order.join(" -> "));
}
```

The bus task needs 10 ms of CPU and waits 163 ms for it, behind a medium-priority job that doesn't even use the lock. Any deadline under that is missed, and how badly depends on how long the medium work runs, which is why the bug appeared only occasionally.

The standard fixes:

- **Priority inheritance**: while a task holds a mutex that a higher-priority task is waiting for, it runs at the waiter's priority. The weather task would have run at the bus task's priority, finished its few milliseconds with the lock, and handed it over before the medium task got a look in. You'll add this to the scheduler in the last exercise.
- **Priority ceiling**: each mutex has a ceiling (the priority of the most urgent task that uses it), and whoever takes the mutex runs at that ceiling at once. It also prevents deadlock between mutexes. RTIC's resource locks work this way, and so does masking interrupts below a priority with `BASEPRI`.
- **Don't share**: give the data to one task and send it messages.

On Mars, the VxWorks mutex had been created with priority inheritance turned off. The engineers reproduced the reset on a replica in the lab with the trace facility they had left in the flight software by design, then sent the spacecraft a small software patch that changed the mutex's creation option, through a global variable VxWorks provided, so that it used inheritance. The resets stopped. The original theory was Sha, Rajkumar and Lehoczky's 1990 paper on priority inheritance protocols; the original lesson, in Reeves's account, is that reproducing a once-a-week bug needed a trace of what the system actually did.

## Semaphores, queues and interrupts

The other RTOS primitives:

- A **semaphore** is a counter of available "things": take decrements (blocking at zero), give increments. A **binary semaphore** is the classic way for an interrupt to wake a task: the handler gives it, the task blocks taking it. Unlike a mutex, it has no owner, so it has **no priority inheritance**: never use one as a lock.
- A **queue** passes copies of messages between tasks, or from an interrupt to a task, and blocks the receiver when empty and (optionally) the sender when full. Most RTOS designs end up as tasks connected by queues, which avoids shared data altogether.
- **Event flags** and **task notifications** are lighter-weight signals.

Interrupt handlers can't block, so RTOSes have separate ISR-safe calls (FreeRTOS's `xQueueSendFromISR`, `xSemaphoreGiveFromISR`), and you must never take a mutex in an interrupt handler.

## Stack sizing

Each task's stack is fixed when it's created. Too small and it overflows into whatever memory lies below it, usually another task's stack or the RTOS's own data, and the crash appears somewhere unrelated, often much later. Too large and you run out of RAM: a dozen tasks with 4 KB each is 48 KB of the RP2040's 264 KB.

How teams size them:

1. **Estimate** from the deepest call chain: local arrays, formatting buffers (a `printf` can need a kilobyte), and the space interrupts push onto the running task's stack.
2. **Measure** with **stack painting**: the RTOS fills each new stack with a known byte (FreeRTOS uses `0xA5`), and later counts how many bytes at the far end are still untouched, the **high-water mark** (`uxTaskGetStackHighWaterMark()` in FreeRTOS). Run the worst-case scenarios, then read it. You'll write this check in the exercises.
3. **Detect overflow at run time**: FreeRTOS's `configCHECK_FOR_STACK_OVERFLOW` checks on each context switch; a memory protection unit (MPU) region below each stack turns an overflow into an immediate fault; in Rust firmware without an RTOS, `flip-link` puts the single stack below the static data so an overflow faults instead of corrupting it.
4. **Keep margin**, typically 20 to 50% above the measured peak, because you never measured the true worst case.

One trap: FreeRTOS gives stack sizes in **words**, not bytes (on a Cortex-M a word is 4 bytes, so `256` means 1 KB), while Zephyr gives them in bytes.

## FreeRTOS and Zephyr, at a reading level

**FreeRTOS** is the most widely used small RTOS: a few C files, ported to almost every microcontroller, and part of many vendor SDKs. The charger in FreeRTOS:

```c
#include "FreeRTOS.h"
#include "task.h"
#include "semphr.h"
#include "queue.h"

static SemaphoreHandle_t meter_lock;     /* protects the energy totals */
static QueueHandle_t     events;         /* safety task -> network task */

static void safety_task(void *arg)
{
    TickType_t last_wake = xTaskGetTickCount();
    for (;;) {
        check_residual_current();                          /* about 2 ms */
        xTaskDelayUntil(&last_wake, pdMS_TO_TICKS(10));    /* every 10 ms, without drift */
    }
}

int main(void)
{
    meter_lock = xSemaphoreCreateMutex();                  /* a mutex: has priority inheritance */
    events = xQueueCreate(16, sizeof(struct event));       /* 16 messages, copied in and out */

    /*          function     name      stack (WORDS)  arg   priority (higher = more urgent) */
    xTaskCreate(safety_task, "safety",  256,          NULL, 4, NULL);
    xTaskCreate(meter_task,  "meter",   512,          NULL, 3, NULL);
    xTaskCreate(ui_task,     "display", 512,          NULL, 2, NULL);
    xTaskCreate(net_task,    "net",     2048,         NULL, 1, NULL);
    vTaskStartScheduler();                                 /* starts the tasks; never returns */
}
```

Things to read for: the priority and stack of each `xTaskCreate`; `xTaskDelayUntil` (a fixed rate) versus `vTaskDelay` (a fixed gap, which drifts, like `last = now` in [Timers, interrupts and state machines](/learn/embedded-systems/timers-and-interrupts)); `xSemaphoreCreateMutex` versus `xSemaphoreCreateBinary` (only the mutex has inheritance); and every blocking call's timeout (`portMAX_DELAY` waits forever, which is usually a bug waiting to happen).

**Zephyr** is a larger RTOS with a Linux-style build system, device drivers, networking and Bluetooth stacks, maintained by a foundation and used widely in connected products. Its threads are often declared statically:

```c
K_MUTEX_DEFINE(meter_lock);                                   /* mutexes have priority inheritance */
K_MSGQ_DEFINE(events, sizeof(struct event), 16, 4);           /* 16 messages, 4-byte aligned */

void safety_entry(void *a, void *b, void *c)
{
    while (1) {
        check_residual_current();
        k_sleep(K_MSEC(10));                                  /* a fixed gap: use a k_timer for a fixed rate */
    }
}

/*              name    stack (BYTES)  entry         args              priority  options  delay */
K_THREAD_DEFINE(safety, 1024,          safety_entry, NULL, NULL, NULL, 1,        0,       0);
```

Watch the priority direction: in Zephyr a **lower** number is more urgent, and negative priorities are **cooperative** threads that are never pre-empted by other threads. Mixing up the two conventions when porting between them inverts every priority in the system.

**In Rust**, the options are Embassy (async, cooperative, with interrupt executors for pre-emption), **RTIC** (tasks bound to hardware interrupts, using the interrupt controller's priorities as the scheduler, one shared stack, and resource locks that the framework proves deadlock-free at compile time), and Rust bindings to FreeRTOS or Zephyr when a product needs their drivers or certification.

## When to choose what

| Situation | A good fit |
| --- | --- |
| One or two jobs, simple timing | a super loop with timers and state machines |
| Many jobs that mostly **wait** (sensors, buses, radio, UI) | Embassy: one stack, low power, readable code |
| Some work is **long and CPU-bound**, and urgent work must cut in | pre-emption: Embassy with an interrupt executor, RTIC, or an RTOS |
| Hard deadlines you must **prove** | fixed priorities with response-time analysis: RTIC or an RTOS |
| You need a vendor's Wi-Fi, Bluetooth or certified middleware, which assumes an RTOS | FreeRTOS or Zephyr |
| Safety certification (IEC 61508, ISO 26262) | a pre-certified RTOS (SafeRTOS and others) and a team that knows the process |

Many products combine them: the charger's safety monitor in a high-priority interrupt-driven task, the rest as cooperative async tasks.

## Common mistakes

- **Priorities by importance instead of by deadline.** The network task may be "important" to the business, but its deadline is long. Rate-monotonic order (shortest period, highest priority) is the usual starting point.
- **A binary semaphore used as a lock**: no owner, no inheritance, Pathfinder waiting to happen.
- **Holding a mutex across a slow call** (a flash write, a network send, a log), which turns every waiter's response time into that call's time.
- **Waiting forever** (`portMAX_DELAY`, an `.await` without a timeout) for something that can fail.
- **Guessing stack sizes**, and confusing words with bytes.
- **Doing work in interrupt handlers** that belongs in a task, which bypasses the scheduler's priorities entirely.
- **Trusting average CPU load.** A system at 56% can miss deadlines if one job overruns at the wrong moment.

## How it's done at work

Teams write down every task with its period, deadline, priority, stack size and measured WCET, in a table that's kept up to date and reviewed when anything changes. Priorities are assigned from that table, response times are checked (by hand, by spreadsheet or by tool), and the measurements come from the target with a logic analyser or an RTOS-aware trace tool (SEGGER SystemView and Percepio Tracealyzer are common), which shows every context switch on a timeline, exactly the evidence the Pathfinder team needed. Stack high-water marks are reported in debug builds and often in field telemetry. Code review looks for locks held too long, blocking calls without timeouts, priority-unaware semaphores used as mutexes, and work done in interrupt handlers.

## Practice

:::exercise emb-rs-rm-bound Is this task set schedulable?
Write a first check for a fixed-priority design, with tasks as `(period_ms, wcet_ms)`:

- `utilisation(tasks) -> f64`: the sum of `wcet / period`.
- `rm_bound(n) -> f64`: Liu and Layland's bound, `n * (2^(1/n) - 1)`.
- `verdict(tasks) -> Verdict`: `Overloaded` if the utilisation is over 1.0; `Schedulable` if it's at most the bound for this number of tasks; otherwise `NeedsAnalysis` (it may still work, but the bound can't tell you).

@@starter
#[derive(Debug, PartialEq)]
enum Verdict {
    Schedulable,
    NeedsAnalysis,
    Overloaded,
}

fn utilisation(tasks: &[(u32, u32)]) -> f64 {
    todo!()
}

fn rm_bound(n: usize) -> f64 {
    todo!()
}

fn verdict(tasks: &[(u32, u32)]) -> Verdict {
    todo!()
}

@@solution
#[derive(Debug, PartialEq)]
enum Verdict {
    Schedulable,
    NeedsAnalysis,
    Overloaded,
}

fn utilisation(tasks: &[(u32, u32)]) -> f64 {
    tasks.iter().map(|&(period, wcet)| wcet as f64 / period as f64).sum()
}

fn rm_bound(n: usize) -> f64 {
    let n = n as f64;
    n * (2f64.powf(1.0 / n) - 1.0)
}

fn verdict(tasks: &[(u32, u32)]) -> Verdict {
    let u = utilisation(tasks);
    if u > 1.0 {
        Verdict::Overloaded
    } else if u <= rm_bound(tasks.len()) {
        Verdict::Schedulable
    } else {
        Verdict::NeedsAnalysis
    }
}

@@tests
fn close(a: f64, b: f64) -> bool {
    (a - b).abs() < 1e-9
}

/// Utilisation adds up each task's share of the CPU
#[test]
fn utilisation_sums() {
    assert!(close(utilisation(&[(10, 2), (100, 15), (200, 30), (1000, 60)]), 0.56));
    assert!(close(utilisation(&[]), 0.0));
}

/// The bound is 1.0 for one task, about 0.828 for two, and falls towards ln 2
#[test]
fn bound_values() {
    assert!(close(rm_bound(1), 1.0));
    assert!((rm_bound(2) - 0.8284).abs() < 1e-4);
    assert!((rm_bound(4) - 0.7568).abs() < 1e-4);
    assert!((rm_bound(1000) - std::f64::consts::LN_2).abs() < 1e-3);
}

/// The three verdicts
#[test]
fn verdicts() {
    assert_eq!(verdict(&[(10, 2), (100, 15), (200, 30), (1000, 60)]), Verdict::Schedulable);
    assert_eq!(verdict(&[(10, 5), (20, 7)]), Verdict::NeedsAnalysis, "U = 0.85 is above the bound for 2 tasks");
    assert_eq!(verdict(&[(10, 2), (1000, 800), (100, 15)]), Verdict::Overloaded);
}

/// Exactly 100% is not overloaded
#[test]
fn exactly_full() {
    assert_eq!(verdict(&[(10, 5), (20, 10)]), Verdict::NeedsAnalysis);
}

@@hint
`tasks.iter().map(|&(period, wcet)| wcet as f64 / period as f64).sum()`; and `2f64.powf(1.0 / n)` for the bound.
:::

:::exercise emb-rs-stack-watermark Read a painted stack
An RTOS filled a task's stack with `0xA5` when it created it. The stack grows **downwards**, so index 0 of the slice is the far end, the last part to be used. Write:

- `high_water_mark(stack: &[u8]) -> usize`: how many bytes at the start of the slice still hold `0xA5`, i.e. were never used.
- `check(stack: &[u8], margin_percent: u32) -> Result<usize, usize>`: the number of bytes used so far (`len - high_water_mark`). Return `Ok(used)` if the unused part is at least `margin_percent` of the stack's size, otherwise `Err(used)`. An unused part of zero always fails: the stack may already have overflowed.

@@starter
const FILL: u8 = 0xA5;

fn high_water_mark(stack: &[u8]) -> usize {
    todo!()
}

fn check(stack: &[u8], margin_percent: u32) -> Result<usize, usize> {
    todo!()
}

@@solution
const FILL: u8 = 0xA5;

fn high_water_mark(stack: &[u8]) -> usize {
    stack.iter().take_while(|&&b| b == FILL).count()
}

fn check(stack: &[u8], margin_percent: u32) -> Result<usize, usize> {
    let free = high_water_mark(stack);
    let used = stack.len() - free;
    if free > 0 && free as u64 * 100 >= stack.len() as u64 * margin_percent as u64 {
        Ok(used)
    } else {
        Err(used)
    }
}

@@tests
fn painted(size: usize, used: usize) -> Vec<u8> {
    let mut s = vec![FILL; size];
    for (i, b) in s[size - used..].iter_mut().enumerate() {
        *b = (i % 200) as u8 + 1; // anything but the fill byte, mostly
    }
    s
}

/// Counts the untouched bytes at the far end
#[test]
fn watermark() {
    assert_eq!(high_water_mark(&painted(1024, 300)), 724);
    assert_eq!(high_water_mark(&painted(1024, 0)), 1024);
    assert_eq!(high_water_mark(&painted(1024, 1024)), 0);
}

/// A 0xA5 byte inside the used part doesn't count as free
#[test]
fn fill_byte_in_use() {
    let mut s = painted(64, 40);
    s[50] = FILL;
    assert_eq!(high_water_mark(&s), 24);
}

/// Enough margin passes, too little fails
#[test]
fn margins() {
    assert_eq!(check(&painted(1000, 700), 30), Ok(700));
    assert_eq!(check(&painted(1000, 701), 30), Err(701));
    assert_eq!(check(&painted(4096, 1024), 50), Ok(1024));
}

/// A stack with nothing left has failed, whatever the margin
#[test]
fn exhausted() {
    assert_eq!(check(&painted(512, 512), 0), Err(512));
}

@@hint
`stack.iter().take_while(|&&b| b == FILL).count()` counts the run of fill bytes from the start.

@@hint
Compare in integers to avoid rounding trouble: `free * 100 >= len * margin_percent`.
:::

:::exercise emb-rs-rta-blocking Response times with blocking
Extend response-time analysis with **blocking**: the longest time a task can wait for a lock held by a lower-priority task. Write `response_times(tasks: &[(u32, u32)], blocking: &[u32]) -> Vec<Option<u32>>`, with tasks as `(period, wcet)` in priority order (highest first), deadline equal to period, and `blocking[i]` the blocking time of task `i`:

$$
R_i = C_i + B_i + \sum_{j \in hp(i)} \left\lceil \frac{R_i}{T_j} \right\rceil C_j
$$

Start from $R_i = C_i + B_i$ and iterate until it stops changing (`Some(r)`) or exceeds the deadline (`None`).

@@starter
fn response_times(tasks: &[(u32, u32)], blocking: &[u32]) -> Vec<Option<u32>> {
    todo!()
}

@@solution
fn response_times(tasks: &[(u32, u32)], blocking: &[u32]) -> Vec<Option<u32>> {
    tasks
        .iter()
        .enumerate()
        .map(|(i, &(period, wcet))| {
            let base = wcet + blocking[i];
            let mut r = base;
            loop {
                let next = base + tasks[..i].iter().map(|&(p, c)| r.div_ceil(p) * c).sum::<u32>();
                if next > period {
                    return None;
                }
                if next == r {
                    return Some(r);
                }
                r = next;
            }
        })
        .collect()
}

@@tests
/// The charger without locks matches the lesson
#[test]
fn charger() {
    let tasks = [(10, 2), (100, 15), (200, 30), (1000, 60)];
    assert_eq!(response_times(&tasks, &[0, 0, 0, 0]), vec![Some(2), Some(19), Some(57), Some(150)]);
}

/// Blocking adds to a task's own time, and to the interference it suffers
#[test]
fn with_blocking() {
    let tasks = [(10, 2), (100, 15), (200, 30), (1000, 60)];
    // the safety and metering tasks may wait up to 3 ms for a lock the display holds
    assert_eq!(response_times(&tasks, &[3, 3, 0, 0]), vec![Some(5), Some(24), Some(57), Some(150)]);
}

/// A long critical section makes the top task miss its deadline
#[test]
fn too_much_blocking() {
    let tasks = [(10, 2), (100, 15)];
    assert_eq!(response_times(&tasks, &[9, 0]), vec![None, Some(19)]);
}

/// An overloaded lower task gets None without looping forever
#[test]
fn overloaded() {
    let tasks = [(10, 6), (20, 9)];
    assert_eq!(response_times(&tasks, &[0, 0]), vec![Some(6), None]);
}

@@hint
For task `i`, let `base = wcet + blocking[i]`, start with `r = base`, and compute `next = base + Σ r.div_ceil(p) * c` over the tasks before `i`.

@@hint
Check `next > period` (return `None`) before `next == r` (return `Some(r)`), so a task whose own time already exceeds its deadline is caught.
:::

:::exercise emb-rs-inheritance Fix Pathfinder: priority inheritance
Write the scheduler's decision for one time step, with and without priority inheritance. Each job's state says its base `priority` (higher is more urgent), whether it's `ready` (released and not finished), and whether its next step `wants_lock`. `lock_holder` is the job holding the single mutex, if any.

`pick(jobs: &[JobState], lock_holder: Option<usize>, inherit: bool) -> Option<usize>`:

- A job can run if it's ready and isn't waiting for a lock that **another** job holds.
- Its effective priority is its base priority, except that with `inherit`, the lock holder runs at the highest priority of any ready job waiting for the lock (if that's higher than its own).
- Return the runnable job with the highest effective priority; on a tie, the lowest index. `None` if nothing can run.

The tests run the Pathfinder scenario from the lesson through a simulator that calls your `pick`.

@@starter
#[derive(Clone, Copy, Debug)]
struct JobState {
    priority: u8,
    ready: bool,
    wants_lock: bool,
}

fn pick(jobs: &[JobState], lock_holder: Option<usize>, inherit: bool) -> Option<usize> {
    todo!()
}

@@solution
#[derive(Clone, Copy, Debug)]
struct JobState {
    priority: u8,
    ready: bool,
    wants_lock: bool,
}

fn pick(jobs: &[JobState], lock_holder: Option<usize>, inherit: bool) -> Option<usize> {
    let blocked = |i: usize| jobs[i].wants_lock && lock_holder.is_some_and(|h| h != i);
    let effective = |i: usize| {
        let own = jobs[i].priority;
        if inherit && lock_holder == Some(i) {
            let waiting = (0..jobs.len()).filter(|&w| jobs[w].ready && blocked(w)).map(|w| jobs[w].priority);
            waiting.max().map_or(own, |p| p.max(own))
        } else {
            own
        }
    };
    let mut best: Option<usize> = None;
    for i in (0..jobs.len()).filter(|&i| jobs[i].ready && !blocked(i)) {
        if best.is_none_or(|b| effective(i) > effective(b)) {
            best = Some(i);
        }
    }
    best
}

@@tests
fn job(priority: u8, ready: bool, wants_lock: bool) -> JobState {
    JobState { priority, ready, wants_lock }
}

/// Without a lock involved, the highest priority wins; ties go to the lowest index
#[test]
fn plain_priorities() {
    let jobs = [job(1, true, false), job(3, true, false), job(3, true, false), job(9, false, false)];
    assert_eq!(pick(&jobs, None, true), Some(1));
    assert_eq!(pick(&[job(1, false, false)], None, false), None);
}

/// A job waiting for a lock someone else holds can't run
#[test]
fn blocked_job() {
    let jobs = [job(3, true, true), job(2, true, false), job(1, true, true)];
    assert_eq!(pick(&jobs, Some(2), false), Some(1), "without inheritance the medium job runs");
    assert_eq!(pick(&jobs, Some(0), false), Some(0), "the holder itself isn't blocked");
}

/// With inheritance, the holder runs at its waiter's priority
#[test]
fn inherits() {
    let jobs = [job(3, true, true), job(2, true, false), job(1, true, true)];
    assert_eq!(pick(&jobs, Some(2), true), Some(2));
}

/// A waiter that isn't ready yet doesn't lend its priority
#[test]
fn only_ready_waiters() {
    let jobs = [job(3, false, true), job(2, true, false), job(1, true, true)];
    assert_eq!(pick(&jobs, Some(2), true), Some(1));
}

/// The holder never drops below its own priority
#[test]
fn keeps_own_priority() {
    let jobs = [job(5, true, true), job(4, true, false), job(1, true, true)];
    assert_eq!(pick(&jobs, Some(0), true), Some(0));
}

/// Pathfinder: the bus task's response time, from release to finish
fn bus_response(inherit: bool) -> u32 {
    // (priority, release, steps of (ms, holds lock))
    let mut steps: Vec<Vec<(u32, bool)>> = vec![vec![(2, true), (8, false)], vec![(150, false)], vec![(5, true), (5, false)]];
    let prio = [3u8, 2, 1];
    let release = [2u32, 3, 0];
    let mut holder: Option<usize> = None;
    for t in 0..400 {
        let states: Vec<JobState> = (0..3)
            .map(|i| job(prio[i], t >= release[i] && !steps[i].is_empty(), steps[i].first().is_some_and(|s| s.1)))
            .collect();
        let Some(i) = pick(&states, holder, inherit) else { continue };
        assert!(states[i].ready, "picked a job that isn't ready");
        assert!(!(states[i].wants_lock && holder.is_some_and(|h| h != i)), "picked a job that's blocked on the lock");
        if steps[i][0].1 {
            holder = Some(i);
        }
        steps[i][0].0 -= 1;
        if steps[i][0].0 == 0 {
            let held = steps[i][0].1;
            steps[i].remove(0);
            if held && !steps[i].first().is_some_and(|s| s.1) {
                holder = None;
            }
            if i == 0 && steps[0].is_empty() {
                return t + 1 - release[0];
            }
        }
    }
    panic!("the bus task never finished");
}

/// Without inheritance, the bus task waits behind the medium job (the Mars resets)
#[test]
fn pathfinder_without() {
    assert_eq!(bus_response(false), 163);
}

/// With inheritance, it finishes within its 125 ms bus cycle
#[test]
fn pathfinder_with() {
    let r = bus_response(true);
    assert_eq!(r, 13, "the bus task took {r} ms");
}

@@hint
Write two small closures: `blocked(i)` (wants the lock and someone else holds it) and `effective(i)` (base priority, raised to the highest waiting ready job's priority if `inherit` and `i` holds the lock).

@@hint
Loop over the runnable jobs in index order and keep the best so far, replacing it only when the new one's effective priority is strictly higher: that keeps the lowest index on ties.
:::

:::quiz emb-rtos-quiz Check your judgement
? An Embassy firmware has a 400 ms CPU-bound image-compression step in one task, and a sensor task with a 20 ms deadline. What do you change?
- [ ] Add more `.await` points to the sensor task
- [x] Move the sensor work to a higher-priority interrupt executor (or split the compression into chunks with an `.await` between them)
- [ ] Raise the CPU clock until the compression takes under 20 ms
> Cooperative tasks can't be interrupted mid-computation. Either make the long job yield often, or give the urgent work pre-emption.

? A task set's utilisation is 0.82 with three tasks, above the Liu and Layland bound of 0.78. What do you conclude?
- [ ] It will miss deadlines
- [x] Nothing yet: the bound is only sufficient, so run response-time analysis (and keep measuring WCET)
- [ ] It's fine, because 0.82 is under 1.0
> Below the bound is guaranteed; above it, the exact analysis decides.

? A developer protects shared data with a binary semaphore because "it's the same as a mutex". What's the risk?
- [ ] None: a binary semaphore is a mutex with a count of one
- [x] A binary semaphore has no owner and no priority inheritance, so a high-priority task can be stuck behind medium-priority work, as on Pathfinder
- [ ] Binary semaphores can't be used between tasks
> Use mutexes for mutual exclusion, and semaphores for signalling.

? You port FreeRTOS code to Zephyr and keep the priority numbers (safety task 4, network task 1). What happens?
- [x] The priorities are inverted: in Zephyr a lower number is more urgent, so the network task now pre-empts the safety task
- [ ] Nothing: both RTOSes use the same scale
- [ ] Zephyr rejects priorities above 3
> Always check the direction of the priority scale when moving between RTOSes.

? A task's stack high-water mark shows 40 bytes free out of 2 KB after a week on the bench. What do you do?
- [ ] Nothing: it didn't overflow
- [x] Increase the stack (keep 20 to 50% margin) and find out which path used it, because the field will find a deeper one
- [ ] Reduce the stack to 2,008 bytes, since only that much is used
> The measured peak is only the worst case you happened to test.
:::

## What's next

You can now reason about who gets the CPU and when. [Reliable firmware](/learn/embedded-systems/reliable-firmware) turns to what happens when things go wrong anyway: panics, watchdogs, brownouts, fault logs and safe states.
