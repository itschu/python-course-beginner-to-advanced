# Rust, embedded and edge-AI audit

Read in full: all 55 lessons in the five phases, `content/README.md`, the five phase entries in `curriculum.ts` for title/outcome context, and the simulator's device/bus/timer code. `validate_content.py` was not run. Paths are relative to `content/`.

Evidence labels: **[ran]** = I ran a snippet locally (rustc 1.97.0, edition 2024, or Python); **[src]** = checked in the crate source, vendor source or datasheet; **[text]** = provable from the lesson text or arithmetic alone; **[known]** = standard knowledge, not looked up in this audit; **[unverified]** = estimate.

---

## 0. The text probe, confirmed or corrected

| Topic | Result |
| --- | --- |
| `macro_rules!`, procedural macros | Confirmed absent. Macros are only named in `rust-foundations/01` ("explained later"), and are never explained. |
| `RwLock`, `Condvar`, `OnceLock`, `LazyLock` | Confirmed absent. |
| `Weak` | One callout sentence (`professional-rust/06:166`). No code. |
| `Cow` | Confirmed absent. |
| `sqlx`, `clap`, `tracing` | Confirmed absent. |
| `serde` | A dependency line, a table row and one static axum snippet. Never taught. |
| `tokio`, `axum` | Two static snippets (`professional-rust/09`, `rust-for-ml/08`). Never taught. |
| `criterion`, `thiserror`, `anyhow` | One sentence each. |
| `defmt` | One static line plus use in Embassy snippets. |
| DMA | Only a box in the RP2040 diagram (`embedded-systems/01:37`). |
| RTOS | Two passing mentions. Scheduling ideas are partly taught under other names (super loop, state machine, cooperative async, the scheduler exercise in `professional-rust/12`), but pre-emption, priorities and priority inversion are not. |
| CAN, PID | Confirmed absent. Hysteresis control is taught well. |
| Bootloader / OTA | One good paragraph in `edge-ai/07:109-117` (A/B slots, CRC, version, `embassy-boot`). No exercise, no signing. |
| Logic analyser / oscilloscope / multimeter | One mention of a logic analyser (`edge-ai/07:101`). |

**The probe missed other gaps that matter as much:**

- `Drop` is never implemented or named as a trait.
- `std::error::Error` is never implemented; `From` + `?` is described in one sentence with no code.
- No lesson reads a file, stdin or command-line arguments. The only mention is a to-do at the end of the league project.
- Object (dyn) safety, supertraits, blanket impls, `AsRef`/`Deref`, Cargo features and workspaces are absent.
- I2C pull-ups, SPI modes, decoupling capacitors and flyback diodes are absent.
- Sampling theory (Nyquist, aliasing), FFT and anomaly detection are absent from Edge AI.

**What matters most:** Rust: error design, files/CLI, serde, Tokio, an axum + database service, `Drop`, deeper shared state. Embedded: DMA and interrupt-safe sharing, RTOS concepts, bus debugging, control loops, CAN/Modbus, OTA. `Cow`, `Weak` and proc macros matter less.

### An important platform fact

The lessons say runnable cells may use only std. That is this site's rule, not the Playground's limit. The Playground's crate list (`play.rust-lang.org/meta/crates`, fetched today, 485 crates) includes **tokio, serde, serde_json, clap, thiserror, anyhow, tracing, tracing-subscriber, rand, rayon, regex, csv, bytes, tower, reqwest, hyper, syn, quote, ndarray and heapless**. It does **not** include axum, sqlx, proptest, criterion or embedded-hal. [src]

`scripts/validate_content.py:276` compiles with bare `rustc`, so it cannot check such cells. **Recommendation:** add a fence such as `rust crates` that runs on the Playground and is validated through one small pinned Cargo project. That would make the Tokio, serde, clap, error and tracing lessons hands-on rather than read-only. It is the change with the best return in this scope. It needs a validator change and possibly a change in `lib/rust-runner.ts` (I did not inspect that file's behaviour). Everything proposed below also has a std-only fallback.

---

## 1. Verified errors

### High priority (teaches something false, or the code breaks)

1. **`rust-foundations/12-checkpoint.md:36-40`**: "What does `let x: u8 = 255; let y = x + 1;` do in a debug build?" marked answer: "It panics with an overflow error".
   Wrong: it does not compile. `error: this arithmetic operation will overflow ... #[deny(arithmetic_overflow)] on by default`. [ran]
   Fix: ask about `fn next(x: u8) -> u8 { x + 1 }` called with 255, and add the release-build answer (wraps to 0).

2. **`rust-foundations/09-collections.md:17`**: "`collections.OrderedDict` / sorted dict | `BTreeMap<K, V>` | Keys kept in sorted order".
   `OrderedDict` keeps **insertion** order, not sorted order. [known]
   Fix: remove `OrderedDict` from this row; say its equivalent is the `indexmap` crate.

3. **`embedded-systems/10-reliable-firmware.md:126` and `:352-356`**: "Sleep current usually dominates" and "Microamps for 99.9% of the time add up to more than milliamps for 0.1%."
   The lesson's own numbers contradict this: 25 mA x 50 ms = 1250, against 0.02 mA x 59,950 ms = 1199, so **active** current is slightly larger. [ran]
   Fix: "Neither can be ignored: compute both", and rewrite the quiz with numbers. Add an exercise that returns which part dominates.

4. **`edge-ai/04-quantization.md:141`**: "compute softmax only on the winner".
   Impossible: softmax needs every logit for its denominator. [text]
   Fix: "compare the gap between the top two logits, or run softmax over all logits after dequantizing".

5. **`edge-ai/04-quantization.md:52`**: "This is exactly how TensorFlow Lite Micro and CMSIS-NN requantize."
   Not exactly. CMSIS-NN's `arm_nn_requantize` takes a 32-bit multiplier **and a per-tensor or per-channel shift**: it uses a doubling high multiply and then a rounding divide by a power of two (or one shift by `31 - shift`). There is no fixed 24-bit shift. [src: `arm_nnsupportfunctions.h`] TFLite Micro uses the same multiplier-plus-shift representation [known].
   It matters because a learner comparing outputs would expect bit-exact results, and a fixed Q24 loses precision for small multipliers.
   Fix: "the same idea; they normalise the multiplier to 31 bits and store a shift". Add a `(multiplier, shift)` exercise.

6. **`edge-ai/01-what-is-tinyml.md:28`**: Pico 2: "~150 MHz, a few million ops per ms".
   150 MHz is 150,000 cycles per millisecond. Even with two cores and dual-MAC DSP instructions, that is hundreds of thousands of operations per ms. The table is about 10 times too high. [text]
   Fix: "a few hundred thousand ops per ms".

7. **`embedded-systems/01-what-is-an-embedded-system.md:20`**: Pico power "~0.1 W, **microwatts asleep**".
   The Pico datasheet, tables 4 and 5: about **0.8 mA (DORMANT)** and **1.3 mA (SLEEP)** from 5 V at 25 °C, so roughly **4 to 7 milliwatts**. [src]
   Fix the table, and mention that microamp designs need a different chip or power switching. This also makes 20 µA in lesson 10 unrealistic for a Pico board: say it describes a low-power MCU.

8. **`embedded-systems/06-i2c-spi-and-uart.md:274-298`** (`parse_gga` solution):
   - It **crashes** on the sentence a GPS sends before it has a fix. With empty fields and a valid checksum it raises `ValueError: invalid literal for int() with base 10: ''`. [ran]
   - It returns `None` for `$GNGGA`. [ran] Multi-constellation receivers use that prefix [known].
   Fix: accept any talker ID ending in `GGA`; return `None` (or `fix: False`) when fix quality is 0; add both as tests.

9. **`embedded-systems/09-async-firmware-with-embassy.md:148-150`**: `State::AutoOn { until_ms: now_ms + AUTO_ON_MS }` then `now_ms >= until_ms`, with `u32` milliseconds.
   This is the wrap-around bug that `embedded-systems/03:75` warns about. Near 49.7 days, a debug build panics with "attempt to add with overflow", and a release build wraps so the light switches off at once. [ran]
   Fix: store `started_ms` and test `now_ms.wrapping_sub(started_ms) >= AUTO_ON_MS`, or use `u64`. Turn it into an exercise.

10. **`rust-for-ml/06-the-rust-ml-ecosystem.md:122-148`**: `struct Mlp<B: Backend>`, `Tensor<B, 2>`, "Notice the generic `B: Backend`".
    Outdated. In burn 0.22.1 (current stable) "model code has no backend type parameter"; it is `Tensor<2>` and `init(&device)` with a `Device` value. [src]
    Fix the code and prose. Also change the quiz explanation at `:251` ("the backend is chosen at compile time"): backends are now selected through `Device`.

11. **Embassy spawning**: `professional-rust/09-async-under-the-hood.md:157` and `embedded-systems/09-async-firmware-with-embassy.md:34`: `spawner.spawn(blink(...)).unwrap()`.
    Since embassy-executor 0.10.0 (March 2026) the error comes from creating the token, and `spawn` returns `()`. This code does not compile on the current release. [src]
    Fix: `spawner.spawn(blink(...).unwrap());` (official examples use `unwrap!(...)`). The warning box at `:49` is good, but the code should match a stated version. Add `embassy-executor 0.10, embassy-rp 0.10, embassy-time 0.5, embassy-sync 0.9`.

12. **`rust-for-ml/08-deploying-models-in-rust.md:48-73`**: `to_onnx(model, ...)` then load with tract and print `outputs[0]`.
    Two problems:
    - skl2onnx wraps classifier probabilities in a **ZipMap** by default. tract's `ai.onnx.ml` operators are CategoryMapper, LinearClassifier, LinearRegressor, Normalizer and TreeEnsembleClassifier, with **no ZipMap**. [src] I expect the load or optimise step to fail; I did not run it.
    - The first output is the **label**; probabilities are the second. [src]
    Fix: `to_onnx(..., options={id(model): {"zipmap": False}})` and read `outputs[1]`.

### Medium priority (misleading, outdated or bad practice)

13. **`rust-for-ml/01-why-rust-for-ml.md:33`**: "The same plain loop in Rust is as fast as the NumPy call".
    On this machine, one million squares: Rust **release** 0.93 ms, `np.dot` 0.16 ms, Rust debug 3.7 ms. NumPy is about 6 times faster. [ran] Rust will not reorder float additions, so a plain float sum is not vectorised [known]. The cell also runs a debug build.
    Fix: "about as fast as C, and far faster than Python; `np.dot` still wins through SIMD". Show `chunks_exact` as the follow-up.

14. **`embedded-systems/10-reliable-firmware.md:89`**: "widen to i64 so it can't overflow", then `as i32`.
    The product no longer overflows, but the **result** is silently truncated: 200 x 200 in Q16.16 gives **-25536**. [ran] In a reliability lesson this is the wrong lesson.
    Fix: saturate, using `.clamp(i32::MIN as i64, i32::MAX as i64) as i32`, and test it in `emb-rs-fixed-ema`.

15. **`rust-foundations/02-variables-and-types.md:172`**: "`as` never fails: it truncates floats and chops off high bits."
    Float to int **saturates**: `300.0_f64 as u8` is 255, `-5.0 as u8` is 0, NaN becomes 0. Only int to int drops bits (`300_i32 as u8` is 44). [ran]

16. **Release-build overflow is never explained.** `rust-foundations/02:108`, `rust-foundations/10:11` and `embedded-systems/10:18` mention only debug panics. Firmware and servers ship in release mode, where `+` wraps silently.
    Fix: say so in both phases and show `[profile.release] overflow-checks = true`.

17. **`professional-rust/09-async-under-the-hood.md:35`**: lists "smol, async-std".
    async-std is discontinued (RUSTSEC-2025-0052, unmaintained; its maintainers recommend smol). [src] Remove it.

18. **`professional-rust/09:172`**: "Holding a `std::sync::Mutex` guard across an `.await`. Use the runtime's async mutex instead."
    Tokio's own docs say an ordinary mutex is "ok and often preferred"; the async one is mainly for sharing IO resources. [src]
    Fix: first shorten the critical section so the guard is dropped before `.await`; then consider a task that owns the data; use the async mutex last.

19. **`embedded-systems/05-analog-adc-and-pwm.md:94`**: "an LED at 25% duty looks a quarter as bright", which contradicts `:114` on perceived brightness. [text]
    Fix: "emits a quarter of the light (it looks brighter than that)".

20. **The hardware advice and the code target different boards.** The kit list (`embedded-systems/01:113`) recommends a **Pico 2 W first**, but:
    - `0xd000_0014` (`embedded-systems/01:51`, `professional-rust/10:71-76`) is `GPIO_OUT_SET` on RP2040 only. On RP2350 that register is at offset `0x18`, and `0x14` is `GPIO_HI_OUT`. [src: pico-sdk headers]
    - The on-board LED of W boards is not GPIO 25, so "runs unchanged on a real Pico" (`:101`) is wrong for the recommended board. Lesson 3 has the right note in a comment.
    - `rp2040-hal`, `memory.x`, the `probe-rs --chip` value and the target all differ for the Pico 2.
    Fix: choose one reference board. Simplest: recommend a Pico or Pico W for the lessons as written, plus a "Pico 2 differences" table.

21. **`embedded-systems/09:276-282`** (battery charger): `Charging` becomes `Full` as soon as voltage reaches 4200 mV.
    Lithium cells charge at constant current and then constant voltage. Reaching 4.2 V starts the constant-voltage stage; "full" is when the current tapers off. [known] As a model for real hardware this is misleading and safety-relevant.
    Fix: add a `ConstantVoltage` state, a `Current(ma)` event and a safety timer, and tell learners to use a charger IC.

22. **`embedded-systems/12-checkpoint.md:50`**: "A lock-free-style ring buffer".
    It has a shared `len` and needs `&mut self`, so an interrupt and the main loop cannot share it without a critical section. [text]
    Fix: rename it, and teach a real single-producer single-consumer queue with atomics in the new DMA/concurrency lesson.

23. **Atomics on the RP2040.** `professional-rust/08:164` says atomics are "how interrupt handlers and the main loop communicate on microcontrollers" and shows `fetch_add`. Cortex-M0+ (`thumbv6m`) has atomic load and store but no compare-and-swap, so `AtomicU32::fetch_add` is not available there without `portable-atomic` or a critical section. [known] `embedded-systems/07:17` also lists atomics in `core` without this caveat.

24. **`rust-for-ml/07-python-and-rust-with-pyo3.md:108`**: `home[i] as usize` on an `i64` from Python. A negative or too-large id indexes out of range, and the panic surfaces in Python as a `PanicException` instead of a `ValueError`. Validate with `usize::try_from` and a bounds check.
    **`:9`** also lists ruff among projects with "a Rust core with a Python interface"; ruff is a standalone Rust program [known].
    If the parallelism tip at `:137` gets code, use `Python::detach`, the new name for `allow_threads`. [src]

25. **`rust-for-ml/08:40` and `:107`**: "Always include a check value ... refuses to start if it doesn't match", but the exercise's format **rejects** a `check` line as unknown, and `Model::parse` never verifies anything. `"NaN"` also parses successfully as an `f64` [ran], and a scale of 0 is accepted.
    Fix: make the check line, finite values and non-zero scale part of the exercise.

26. **`rust-for-ml/08:114`**: "the Docker image can be tiny (`FROM scratch`...)". A default Linux build links glibc dynamically, so it will not run in `scratch`. It needs the musl target. [known]
    "serde validates the JSON like Pydantic" is only true for types and missing fields, not ranges.

27. **`rust-for-ml/01:71`**: cites routers in TGI. Hugging Face has put TGI in maintenance mode. [src] Cite text-embeddings-inference alone.

28. **`rust-for-ml/02:132`**: "`Matrix<f64, 2, 3>`" in nalgebra. The fixed-size type is `SMatrix<f64, 2, 3>` (`Matrix` also needs a storage parameter). [known]

29. **`edge-ai/07-deploying-on-a-microcontroller.md:42-60`**: the sampler has three practical problems. [text]
    - `.unwrap()` when waking the IMU: a loose wire stops the device, one phase after "Don't panic".
    - A failed read is skipped, so the window silently covers more than 1.6 s and the features no longer match training.
    - No low-pass filter is set. With `DLPF_CFG = 0` the accelerometer bandwidth is **260 Hz** [src: register map], sampled at 25 Hz, so vibration aliases into the gesture band. Set register `0x1A` to 5 (10 Hz).

30. **`edge-ai/07:101`**: inference "is tens of microseconds". `predict(&window)` includes feature extraction. The Newton `isqrt` takes **19 to 24** iterations per axis for these values [ran], each with a 64-bit software division on the M0+. My estimate is hundreds of microseconds on an RP2040. **[unverified: measure it]** `edge-ai/06:104` ("well under 10 microseconds" for the 72 MACs) is also optimistic **[unverified]**.
    `u64::isqrt` is now in core [ran]; mention it after the hand-written version.

31. **`edge-ai/05:182-187`**: large tables should be `static`, not `const`. A `const` is copied into each place it is used and may be placed on the stack. [known]

### Low priority

32. `professional-rust/01:39`: "commit [Cargo.lock] for applications". `cargo new` now tracks it for every package, and the Cargo FAQ leaves it to the package's needs. [src]
33. `rust-foundations/05:100-109`: the example is explained as a dropped value, but the learner sees `E0106: missing lifetime specifier`. [ran] Quote that message.
34. `embedded-systems/08:173`: "Thousands of drivers on crates.io". The `embedded-hal-driver` keyword lists **433** crates. [src] Say "hundreds".
35. `embedded-systems/08:182`: `release(self)` "so it can be shared with other drivers" is the old pattern. Use `embedded-hal-bus` (0.3.0). [src for the crate]
36. `embedded-systems/07:158` and `:287`: "Memory use is fixed and known at compile time" ignores the **stack**. Mention `flip-link`, which appears only in Edge AI.
37. `embedded-systems/07:9`: C memory bugs "cause the majority of security vulnerabilities in embedded devices". No source; the well-known 70% figures are for Microsoft and Chromium. **[unverified]** Soften it.
38. `embedded-systems/01:47` "You'll use every one of these in this phase" and `12:313` "use I2C, SPI and UART": SPI appears only in one static block.
39. `embedded-systems/02:113`: gives 0.8 mV resolution. The RP2040 datasheet gives an effective 8.7 bits (erratum E11). [src] Add the difference between resolution and accuracy.
40. `rust-foundations/11:539` "50 to 100 times faster" and `rust-for-ml/07:131` "typically 50-100x": no measurement shown. **[unverified]**
41. `rust-foundations/06:212`: the test described as "Works with accented letters" uses `Malmö`, whose accent is beyond the first three letters. Use `Örebro`.
42. `professional-rust/10:136-161`: the `ctypes` example loads a `.so`, but the lesson never says the crate needs `crate-type = ["cdylib"]`.
43. `professional-rust/10:17`: mentions `static mut` without saying that edition 2024 **denies** references to it by default. [ran]

### Checked and correct

Sensirion CRC vector, TMP102 and MPU-6050 decoding, NMEA checksum, the RP2040 memory map, logic levels, the 5-8-4 parameter and MAC counts, XOR derivation, backprop formulas, the `rp2040-hal` blinky (matches the current official example), `write_read_async` in embassy-rp 0.10, the Polars and linfa calls, rust-numpy's `as_slice`.

---

## 2. Phase by phase

### Rust Foundations: good as an introduction

**Verdict.** The strongest of the five in clarity. Ownership, borrowing, enums and `Result` are well sequenced, and the compile-error cells are excellent. A finisher can read and write single-file Rust. They cannot read a file, take command-line arguments, build a program anyone can run, or work with an error type from another library.

**Too shallow, add:**
- 02: `i8`, `i128`, `isize`; lossless `From`; release overflow; bit operations and hex/binary literals (first used in Phase 10's register work).
- 05: reborrowing, borrowing two different fields, `split_at_mut`, fixing three common borrow errors.
- 06: byte strings, `char` versus what users see as a character, `char_indices`, `strip_prefix`, `split_once`.
- 07: `Self`, builder pattern, **money as integer minor units** (the project uses `f64` for stakes).
- 08: `matches!`, `@` bindings, `Option` combinators (`and_then`, `ok_or`, `take`, `replace`), `#[must_use]`. Slice patterns, needed by the checkpoint, belong here.
- 09: `VecDeque`, `BTreeMap` ranges, `BinaryHeap`, `retain`, `drain`, `dedup`, `chunks`, capacity.
- 10: `impl std::error::Error`, `Box<dyn Error>`, and `From` with `?` as runnable code.

**Prerequisites:** closures and `.iter().map/filter` are used in 05, 06, 08, 09 and 10 before Phase 10 teaches them. Add a half-page "closures in one minute" to 05. `words.as_slice()` and slice patterns appear first in the checkpoint's solution.

**Examples:** 18 of 34 exercises are football or betting. Keep the project if the owner wants the Phase 1 comparison, but vary the lessons (section 4).

### Professional Rust: the largest gap in scope

**Verdict.** Good explanations of language features; not yet professional. A finisher can write a tested library and explain futures. They could not pick up a typical Rust ticket: no Tokio experience, no serde, no web service, no database, no logging, no error strategy, no CLI, no CI or release. The checkpoint's claim "You now know the Rust that professionals use" (`12:246`) is not yet true.

**Too shallow, add:**
- 01: Cargo features, workspaces, profiles, semver, `cargo tree`, `cargo audit`/`deny`, `rust-version`, `pub(crate)`, re-exports.
- 02: supertraits, blanket and extension traits, associated constants, `Eq`/`Ord`/`Hash` consistency, `AsRef`/`Borrow`.
- 03: associated types versus generics, `impl Trait` in return position, `PhantomData` (first used in embedded 08).
- 04: several lifetimes in one signature, `for<'a>`, why self-referential structs fail.
- 05: returning closures, `Box<dyn Fn>`, `flat_map`, `peekable`, `chunk_by`, `try_fold`, `IntoIterator` for your own types.
- 06: **`Drop`/RAII**, `Deref`, `Cell`, `Weak` with a working tree, dyn compatibility.
- 07: property tests, fuzzing, snapshot tests, coverage, a CI workflow; tests that must **fail** on a broken version (the current "write the tests" exercise only checks they pass).
- 08: poisoning, deadlock and lock ordering, `sync_channel` back-pressure, `RwLock`, `Condvar`, `OnceLock`/`LazyLock`, acquire/release ordering.
- 09: `join`, `select`, timeouts, cancellation. The existing executor can host a std-only `join` exercise.
- 10: `CString` ownership across FFI, panics at the boundary, aliasing rules, `MaybeUninit`, `cdylib`.

### Rust for ML: good maths, thin on production

**Verdict.** The from-scratch models and the "prove it matches Python" discipline are excellent; keep them. A finisher can port a small model safely. They cannot deliver a deployable inference service, profile a slow kernel or ship a wheel for several platforms. The ecosystem lesson is a read-only tour with one outdated API.

**Too shallow, add:**
- 02: cache blocking, autovectorisation, `chunks_exact`, why float sums do not vectorise.
- 05: mini-batches, initialisation, an optimiser with momentum.
- 06: pin crate versions for each snippet; say when they were last checked.
- 07: releasing the GIL with `detach`, error mapping, `abi3`, a multi-platform wheel build, Numba as the cheaper alternative.
- 08: request limits, validation, health endpoints, `spawn_blocking` for CPU work, batching, metrics, load testing, shadow deployment.

**Good enough:** 03, 04, 09 and 10 need only small edits.

### Embedded Systems: very good start, not job-ready

**Verdict.** Excellent for a hobbyist or a software engineer moving across. State machines, mocks and pure logic are taught the way good teams work. A finisher can write a driver against a datasheet and structured firmware. They could not: debug a silent bus with instruments, use DMA, reason about priorities, drive a motor safely, tune a control loop, work on CAN or Modbus, or ship a firmware update. Most employers in this field also use C, which the course does not show at all.

**Too shallow, add:**
- 02: decoupling capacitors, transistor and MOSFET drive with a **flyback diode**, level shifting, regulators, RC time constants, reading a schematic, using a multimeter, ESD.
- 03: RP2040 pad drive strength.
- 04: interrupt priorities, latency and jitter, drift (`last += period`), hard and soft interrupts in MicroPython.
- 05: ADC accuracy, oversampling, median filter for spikes, calibration, aliasing.
- 06: open drain and **I2C pull-ups**, start/stop, ACK/NACK, clock stretching, stuck-bus recovery; SPI modes; UART framing and buffer overruns.
- 07: what happens from reset to `main` (vector table, `.data`/`.bss`), `cargo size`, stack overflow, panic strategy, `picotool`.
- 08: `modify` and read-modify-write hazards, `embedded-hal-bus`, `transaction`, async traits.
- 10: brownout, persisted fault logs, safe state on failure, degraded mode, an introduction to IEC 61508, ISO 26262 and IEC 62304.
- 11: **handle a sensor failure.** The firmware crashes if the I2C read raises, one lesson after "Timeouts everywhere". `pico_sim.remove_i2c_device` already exists, so this test can be written now.

**Prerequisites:** Embassy (09) uses `CriticalSectionRawMutex` with a one-line explanation; critical sections need teaching first. Lesson 04 mentions `disable_irq` but the simulator makes it a no-op, so it is never practised.

### Edge AI: an excellent single thread, but only one

**Verdict.** The bit-exact pipeline from Python to integer Rust is the best teaching in the scope. But it is one tiny, clean, synthetic problem. A finisher can quantize a dense network. They could not handle audio, vibration or images, use a convolution, detect anomalies, or judge a model by false alarms per hour.

**Too shallow, add:**
- 02: sampling rate, aliasing, anti-alias filters, windowing; the zero-crossing edge case when a value equals the mean.
- 03: the text says to split by person, but `gestures.csv` has only `window,gesture,t_ms,ax,ay,az`. Add a `person` column and use `GroupKFold`. The model comparison also selects on the test set.
- 04: multiplier plus shift, per-channel scales as an exercise, activation outliers, quantization-aware training.
- 07: energy per inference (current x time x voltage) as an exercise; a missed-sample policy; model-update state machine.

**Good enough:** 05, 06 and 08.

---

## 3. New lessons

Priority: **M** = must-have for job readiness, **S** = should-have, **N** = nice-to-have.

### Rust Foundations

**M1. `files-input-and-the-command-line`**: after 10, before the project.
Subtopics: `std::env::args`; reading files whole and by line; `BufRead` and `Write`; stdin pipelines; stderr and exit codes; `Path`; buffered output; `?` with `io::Error`; testing by passing readers and writers.
Graded (std): `run(args, input: impl BufRead, out: &mut impl Write) -> Result<(), CliError>` for a log filter, tested with `Cursor` and `Vec<u8>` (works on this toolchain [ran]); CSV column totals with line-numbered errors. Static: installing and running the binary.

### Professional Rust

**M2. `designing-errors`**: after 03 Generics.
`std::error::Error` and `source`; `From` with `?`; `Box<dyn Error + Send + Sync>`; adding context; thiserror for libraries and anyhow for applications; retryable versus permanent; what to log and what to show users; panic boundaries.
Graded (std): build an error with a source chain; print the chain; classify payment-gateway failures as retry, decline or bug. thiserror/anyhow runnable with `rust crates`, otherwise static.

**M3. `resources-and-api-patterns`**: after 06.
`Drop` and RAII guards; drop order; `Weak` parent links; `Cow`; `AsRef`; builders; `#[must_use]`; dyn compatibility; sealed traits; Rust API guidelines.
Graded (std): a transaction guard that rolls back unless committed; a log scrubber returning `Cow` that borrows when nothing changes; a device tree with `Weak`.

**M4. `serde-and-data-formats`**: after 07.
Derive; rename, default, skip; enum representations; unknown fields and versioning; validation with `try_from`; borrowed data; JSON, TOML and binary formats; money and dates.
Graded: with `rust crates`, real serde. Std fallback: hand-written encode/decode for a versioned record. Static otherwise.

**M5. `locks-atomics-and-worker-pools`**: after 08.
Poisoning; deadlock and lock order; `RwLock`; `Condvar`; `OnceLock`/`LazyLock`; bounded channels; relaxed, acquire and release; false sharing; graceful shutdown.
Graded (std): bounded queue with `Condvar`; worker pool that joins on drop; a double-lock bug to fix; an SPSC flag with correct ordering.

**M6. `tokio-in-practice`**: after 09.
Tasks and `JoinSet`; `select!`; timeouts; cancellation safety; `mpsc`, `oneshot`, `watch`, `broadcast`; semaphores; `Send + 'static` errors; `spawn_blocking`; graceful shutdown; paused time in tests.
Graded: with `rust crates`, real Tokio. Std fallback: write `join2` and a timeout future on the lesson 9 executor.

**M7. `web-services-with-axum-and-sqlx`**: after M6.
Routing and extractors; state; mapping errors to responses; validation; middleware (timeouts, tracing, limits); pools and migrations; compile-time checked queries; transactions; idempotency keys; integration tests; pagination.
Graded (std): a pure handler core `fn handle(req, &mut impl Store) -> Response` with an in-memory store and an idempotent payment endpoint. Static: all axum and sqlx code (neither is on the Playground).

**M8. `shipping-rust`**: before the project.
clap; configuration; `tracing` spans and structured logs; CI with fmt, clippy, test and audit; features and workspaces; release profiles; musl and Docker; semver and publishing; benchmarks with criterion; flamegraphs.
Graded: a semver-compatibility quiz and a layered-config merger (std); clap and tracing with `rust crates`. Mostly static.

**M9. `project-network-key-value-store`** (second project).
Length-prefixed protocol; partial reads; malformed input; store behind a trait; expiry with an injected clock; append-only log and recovery; concurrency; metrics.
Graded (std): parser and server generic over `Read + Write`, tested in memory. Static: Tokio version.
I did not test whether the Playground sandbox allows loopback sockets, so do not depend on them.

**S1. `macros`**: after 05 or M3.
Fragments and repetition; hygiene; a `hashmap!`-style macro; a register-definition macro; `cargo expand`; how derive works; when not to use one.
Graded (std): `macro_rules!` exercises (compile fine here [ran]). Static: a derive macro.

**S2. `performance-and-profiling`**: near the end.
Measuring; allocation counting; struct layout; iterator versus index; vectorisation; `black_box`; LTO; data-oriented layout.
Graded (std): reduce allocations, checked by a counting global allocator.

### Rust for ML

**S3. `serving-models-in-production`**: after 08.
Request validation; micro-batching; CPU work off the async threads; versions and shadow mode; latency percentiles; metrics; load shedding; drift signals; parity tests in CI.
Graded (std): micro-batcher on a virtual clock; percentile histogram; shadow comparison. Static: axum with ort or tract.

Otherwise extend existing lessons. A vector-search or tokenizer lesson is **N**.

### Embedded Systems

**M10. `finding-hardware-faults`**: after 06.
Multimeter checks; reading I2C, SPI and UART on a logic analyser; oscilloscope for edges, ringing and ripple; missing pull-ups; stuck SDA recovery; noise and grounding; probe-rs breakpoints and RTT; a fault-finding order.
Graded (simulator): decode a captured trace into address, register and data; diagnose five broken boards; write a bus-recovery routine.
**New simulator capability:** a bus trace (`pico_sim.bus_trace()`) and fault injection (`i2c_fault(addr, mode, at_ms)` for NACK, timeout, stuck bus, corrupted bytes). Static: instrument screenshots.

**M11. `interrupt-safe-data-and-dma`**: after 08, before Embassy.
Race conditions between ISR and main; critical sections; priorities; atomics on M0+ and M33; SPSC queues; DMA channels, ping-pong buffers and overruns; aligned buffers and lifetimes; PIO overview.
Graded (std): SPSC ring buffer with acquire/release atomics; ping-pong buffer state machine with overrun detection; find the race in an interleaving.
**New capability only if** Python DMA cells are wanted (`rp2.DMA`); I would keep it in Rust. Static: embassy-rp DMA.

**M12. `rtos-concepts`**: after 09.
Tasks, stacks and context switches; pre-emptive and cooperative; priorities; priority inversion and inheritance; mutex, semaphore, queue; rate-monotonic analysis; jitter and WCET; FreeRTOS, Zephyr, RTIC and Embassy compared; when a super loop is enough.
Graded (std): fixed-priority scheduler simulator; response-time analysis; reproduce and fix priority inversion. Static: FreeRTOS C and RTIC snippets.

**M13. `motors-and-pid-control`**: after 05 or 10.
MOSFET, H-bridge, flyback diode; encoders; P, I and D; integral windup; derivative on measurement; sample time; output limits; tuning; safe stop.
Graded: PID with anti-windup in Rust; heater or motor control in the simulator, with overshoot and settling-time checks. **No new capability strictly needed:** `set_adc` accepts a function, which can hold a plant model that reads `pwm_duty`. A `set_plant()` helper would be cleaner.

**M14. `can-rs485-and-modbus`**: after 06 or M10.
Differential signalling and termination; CAN arbitration, identifiers, error states and bus-off; signal packing (DBC) and endianness; CAN FD; RS-485 direction control; Modbus RTU framing, CRC-16 and timing; timeouts and plausibility checks.
Graded (std): arbitration simulator; decode signals from frames; Modbus request and response with exceptions.
**New capability:** a simulated CAN bus only if MicroPython cells are wanted; not needed for grading. Static: a CAN controller driver.

**M15. `bootloaders-updates-and-device-security`**: after 10.
Flash layout and sectors; A/B slots; trial boot, confirm and rollback; power loss at every step; CRC versus signature; version and anti-rollback; key provisioning; debug-port lock; staged rollout; wear levelling and settings storage.
Graded (std): updater state machine tested with power cut at every step; wear-levelled settings store on a fake flash that only clears bits by sector.
**New capability only for Python:** simulated flash and reboot. Static: `embassy-boot`, signing.

**S4. `connected-devices`**: after M15.
Wi-Fi, BLE, LoRa and cellular trade-offs; MQTT topics, QoS and retained messages; reconnect with backoff and jitter; store and forward; TLS on small devices; time sync; provisioning.
Graded: offline queue with bounded storage; backoff calculator. **New capability:** a fake broker with outages. Static: real network code.

**S5. `reading-c-firmware`**: after 08.
Registers and bit-fields in C; `volatile`; vendor HAL style; header files; common C firmware bugs; calling a vendor SDK from Rust; bindgen; MISRA.
Graded: translate C fragments to safe Rust; spot-the-bug quiz. C must be static. Honest job advice belongs here: most openings still ask for C or C++ **[known]**.

### Edge AI

**M16. `sampling-filters-and-spectra`**: before 02 or directly after it.
Nyquist; aliasing; anti-alias filtering; windowing; FFT and Goertzel; band energy; FIR and biquad filters in fixed point; the MPU-6050's low-pass setting.
Graded: predict the alias frequency; Goertzel in integers; band-energy features. Python and std Rust are enough.

**M17. `anomaly-detection-and-predictive-maintenance`**: after 03.
Why faults are rare; training on normal data only; z-score, Mahalanobis and k-means distance; thresholds from a false-alarm budget; RMS, crest factor and kurtosis; bearing frequencies; drift; alarm design.
Graded: threshold for a target false-alarm rate; streaming mean and variance (Welford) in Rust; detect a simulated bearing fault. Needs a **new synthetic vibration dataset** from `generate_datasets.py`.

**M18. `convolutions-and-keyword-spotting`**: after 06.
1-D and depthwise convolution; receptive field; log-mel features; int8 convolution with per-channel scales; streaming buffers; tensor arena planning; TFLite Micro and CMSIS-NN.
Graded: int8 1-D convolution in Rust with check vectors; peak-memory calculator; streaming equals batch. Static: PyTorch training (use Colab) and TFLite Micro.

**S6. `data-collection-and-field-evaluation`**: before 08.
Protocols and consent; labels; group splits; unknown and negative classes; false alarms per hour; precision at a deployment threshold; on-device logging; drift; model cards.
Graded: event-level false alarms per hour; group split; threshold choice. Needs the `person` column.

**Not recommended:** separate lessons on `Cow`, `Weak`, type-level programming, embedded Linux, or on-device LLMs. They would be padding here. Procedural macros need only a section in S1.

### Suggested build order

1. All section 1 fixes. 2. The `rust crates` fence. 3. M1, M2, M4, M6, M7. 4. M10, M11, M15 with simulator fault injection. 5. M12, M13, M14. 6. M16, M17, M18. 7. M3, M5, M8, M9. 8. The S lessons.

---

## 4. Examples

Exercises I matched as football or betting: Foundations 18 of 34, Professional 8 of 24, Rust for ML 4 of 16, Embedded 0, Edge AI 0. (Keyword match, so approximate.) The league project, the match-model project and most prose examples add to this. The two project choices repeat work from earlier Python phases.

| Where | Now | Replace with |
| --- | --- | --- |
| Foundations 01 | odds text | server status line with uptime and latency |
| Foundations 03 | goals, Kelly | HTTP status class; retry backoff; tyre-pressure warning |
| Foundations 04-05 | team names, commission | patient record hand-off; audio gain on a slice; moving average of vibration |
| Foundations 07 | `Bet`, `Bankroll` | payment `Money { minor, currency }`; infusion pump dose; ledger account |
| Foundations 08 | `Outcome` | payment state (authorised, captured, refunded); door-lock events |
| Foundations 09 | points table | access-log counts by IP; stock by warehouse; duplicate invoice detection |
| Foundations 10 | betting slip | bank statement line; device config with line numbers |
| Foundations 11 (project) | betting toolkit | keep as an optional comparison; add an **expense or invoice reconciler** using integer money |
| Professional 02-06 | models, teams | payment providers behind a trait; discount-rule tree; notification channels |
| Professional 08 | match results | parallel log scan; image tile processing; rate limiter |
| Professional 11 (project) | league engine | **network key-value store** (M9) or a **log-analysis CLI** |
| Rust for ML 04, 07 | win prediction, season simulator | fraud score; sequential order-book or battery state-of-charge update; hospital queue simulation |
| Rust for ML 09 (project) | match model | **card-fraud or equipment-failure model**: same port-and-prove workflow, asymmetric costs |
| Embedded 09 | hallway light, charger | keep the light; charger with CC/CV; elevator door interlock |
| Embedded 11 (project) | weather station | keep; add faults, then a second project: **cold-chain logger** (vaccine fridge) with alarms, power budget, flash log and update |
| Edge AI 08 (project) | wrist gestures | keep; add **motor-bearing monitor** (M17) as a second project |

Worked real cases to add: Ariane 5 (overflow in a conversion), Therac-25 (race condition and interlocks), Mars Pathfinder (priority inversion), a bricked-device update story for OTA. Cite primary sources when writing them.

---

## 5. Limits of this audit

- I did not build the static crate snippets. I compared the Embassy, burn, tract, rust-numpy, Polars and rp2040-hal calls with source; linfa and rp2040-hal were compared with their official examples; axum and Candle code was only read.
- I did not run anything on hardware. Timing claims in item 30 are estimates.
- Speed measurements (item 13) are from one busy machine.
