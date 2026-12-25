---
title: "Capstone, part 3: ship a model on a device"
summary: The edge alternative to the server capstone. Specify, build, verify and operate a model that runs inside microcontroller firmware, and analyse a field log from the device.
minutes: 120
kind: project
---

Parts 1 and 2 built a system that runs on a server. Many of the most interesting ML products run somewhere else entirely: on a wrist, in a machine, on a farm. This part is the alternative (or additional) capstone for the second half of the course: **a model you trained, running inside firmware you wrote, on hardware you wired**.

It's deliberately open-ended. Pick a problem you care about; [Project: an end-to-end gesture recogniser](/learn/edge-ai/project-gesture-recognizer) is the template, and the bar is the one a product team would set: measured on the device, in the field, with people who didn't build it, and able to fail safely and be updated without a cable.

## Project ideas

| Idea | Sensor | Model | What makes it interesting |
| --- | --- | --- | --- |
| Exercise rep counter | accelerometer on the wrist or a dumbbell | classifier + peak counting | Counting, not just classifying; different exercises |
| Machine health monitor | accelerometer on a fan, pump or washing machine | anomaly detection on spectral features (train on "normal" only), as in [Anomaly detection and predictive maintenance](/learn/edge-ai/anomaly-detection-and-predictive-maintenance) | No labelled failures: the threshold comes from a false-alarm budget |
| Fall detector | accelerometer at the hip | classifier with a very low false-alarm rate | The cost of errors is lopsided |
| Plant or room monitor | temperature, humidity, light (I2C) | forecasting the next hour, or "window left open" detection | Time series on a device (Phase 6 meets Phase 13) |
| Keyword or clap detector | microphone (I2S or ADC) | small depthwise-separable CNN on log-mel features, as in [Convolutions and keyword spotting](/learn/edge-ai/convolutions-and-keyword-spotting) | Audio features, a much bigger model, and streaming inference |
| Parcel handling logger | IMU inside a parcel | drop and impact classifier | Rare, fast events at a high sample rate; long battery life between them |

## Milestones

### 1. Write the specification first

Before collecting data, write a one-page design doc ([Designing an ML system](/learn/capstone/ml-system-design) showed you how), adapted to a device:

```markdown
# Design: rep counter v1

## Decision and users
Count squats and push-ups for a home-workout app. The user sees the count live.

## Requirements (measured on the device)
- Accuracy: rep count within ±1 on 95% of 10-rep sets
- Latency: count appears within 1 s of each rep
- False reps: < 1 per 10 minutes of non-exercise movement
- Battery: 2 weeks on a 200 mAh LiPo at 1 hour of use per day
- Flash < 64 KB, RAM < 16 KB for the whole application

## Data
Sample rate, window, sensor range, who recorded it, how it's split (by person!)

## Features and model
Integer-friendly features; model family; parameter and MAC budget

## Verification
Python reference implementation; check vectors; bit-exact Rust tests

## Failure modes
Sensor disconnected; battery low; unknown movement; user wears it upside down
```

Notice the requirements are **measurable on the device**, including false alarms and battery life, not just "95% test accuracy".

### 2. Collect your own data

Write MicroPython (Phase 13) or Embassy firmware that streams raw samples over USB serial, and a Python script on your laptop that saves them with labels. Follow the collection plan from [Data collection and field evaluation](/learn/edge-ai/data-collection-and-field-evaluation): who, what (with far more "none of the above" than gestures), how it's labelled, on exactly which device and sensor settings, at least two sessions per person, and consent. Choose the sample rate and filter deliberately ([Sampling, filters and spectra](/learn/edge-ai/sampling-filters-and-spectra)): aliasing can't be fixed in software afterwards. Split train and test **by person** (or by device or site), never by window.

### 3. Train, quantize and export

Reuse the Phase 14 pipeline: integer features, the smallest model that meets the requirement, int8 quantization with calibration, measured accuracy cost, and a generated `model.rs` with check vectors. Gate the exported model the way [Shipping models safely](/learn/capstone/shipping-models-safely) gates a server model: on held-out people, against the previous version, with the false-alarm rate as one of the rules.

### 4. Firmware

An Embassy application with:

- a sampling task on a `Ticker`,
- an inference task fed by a channel or signal,
- smoothing and a confidence threshold,
- a boot self-test that runs the check vectors,
- a watchdog, fed only when the essential work has been done, and a fault log that survives a reset ([Reliable firmware](/learn/embedded-systems/reliable-firmware)),
- a safe state for every failure you can name: sensor missing, implausible readings, a model that fails its self-test,
- a model version string reported over the log or BLE,
- logic (features, inference, smoothing, state machines) in a hardware-free module with `cargo test` coverage.

### 5. Break it on purpose

A device that works on the bench has only been tested on the happy path. Before field testing, **inject the faults** it will meet: unplug the sensor mid-run, hold the I2C bus, corrupt a byte, brown out the supply, fill the log, feed it a window of constant values. The MicroPython simulator's `i2c_fault` does the bus faults in the browser ([Finding hardware faults](/learn/embedded-systems/finding-hardware-faults)); on the bench, a jumper wire and a bench supply do the rest. For each fault, write down what the device did, and whether that's what the specification says it should do. "Reported `SensorMissing`, stopped predicting, recovered when reconnected" is a pass; "kept reporting gestures from stale data" is the classic failure.

### 6. Plan the update

A model in the field will need replacing. Design how before you ship one: A/B firmware slots with a trial boot that confirms itself only after the self-test passes, automatic rollback if it doesn't, signed images, and an anti-rollback counter ([Bootloaders, updates and device security](/learn/embedded-systems/bootloaders-updates-and-device-security)). Roll an update out to a few devices first, exactly like a server canary, and watch fleet telemetry ([Connected devices](/learn/embedded-systems/connected-devices)) for crash counts, self-test failures and event rates before going wider. Rehearse one update and one rollback on real hardware.

### 7. Field test and report

Run the device in **shadow mode** first: it logs what it would have reported, but nobody acts on it. Then wear it, use it, and log everything: raw windows (or at least features), predictions, latencies and the model version. Evaluate the way the user experiences it, in **events, not windows**: event recall, false alarms per hour (with an interval: one hour of wear can't tell 1 per hour from 3), and latency ([Data collection and field evaluation](/learn/edge-ai/data-collection-and-field-evaluation)). The exercise below practises the device-versus-reference part of that analysis.

## The deliverables

A repository with:

```text
README.md            results first: device metrics vs. requirements, a photo or video, the model card
data/                (or a link to it) with a data card: who, how, when, sample rate, sensor settings, consent
training/            Python: features.py (the reference), train.py, export.py, gate.py
firmware/            Rust: Cargo.toml, src/main.rs (tasks), src/inference.rs (pure, tested), src/model.rs (generated)
analysis/            field evaluation: events, false alarms per hour with intervals, latency, by person
docs/faults.md       each injected fault, what the device did, and whether that met the specification
docs/updates.md      how a new model reaches devices, and how it's rolled back
```

Include a **model card** (see [Presenting your work: portfolio, README and model card](/learn/capstone/presenting-your-work)) describing intended use, the people the data came from, the measured false-alarm rate in the field, and known failure cases. A device that works well for the person who recorded the data and badly for everyone else is the classic TinyML failure; say honestly how far you tested.

## Practice

:::exercise edge-field-report Analyse a field log
Your device logs one record per prediction. Each record is a dict with:

- `"t_ms"`: device time
- `"device"`: the class the firmware reported (`None` when the smoother reported nothing)
- `"reference"`: the class the Python reference computed from the same logged window
- `"latency_us"`: how long inference took on the device

Write `field_report(log, hours)` returning a dict with:

- `"mismatches"`: the number of records where `device` is not `None` and differs from `reference` (these are **implementation bugs**: they should be 0)
- `"events_per_hour"`: the number of records where `device` is not `None` and not `"idle"`, divided by `hours`, rounded to 2 decimal places
- `"p95_latency_us"`: the 95th percentile of `latency_us` using the nearest-rank method: sort the values and take the one at position `ceil(0.95 × n)` (counting from 1)

@@starter
import math

def field_report(log, hours):
    pass

@@solution
import math

def field_report(log, hours):
    reported = [r for r in log if r["device"] is not None]
    mismatches = sum(1 for r in reported if r["device"] != r["reference"])
    events = sum(1 for r in reported if r["device"] != "idle")
    latencies = sorted(r["latency_us"] for r in log)
    rank = math.ceil(0.95 * len(latencies))
    return {
        "mismatches": mismatches,
        "events_per_hour": round(events / hours, 2),
        "p95_latency_us": latencies[rank - 1],
    }

@@tests
def record(t, device, reference, latency):
    return {"t_ms": t, "device": device, "reference": reference, "latency_us": latency}

LOG = [record(i * 400, None, "idle", 30 + i % 7) for i in range(40)]
LOG[5] = record(2000, "shake", "shake", 31)
LOG[12] = record(4800, "wave", "wave", 35)
LOG[20] = record(8000, "idle", "idle", 29)
LOG[30] = record(12000, "circle", "wave", 90)

def test_mismatches():
    """Counts reported predictions that disagree with the reference"""
    assert field_report(LOG, 0.5)["mismatches"] == 1

def test_events_per_hour():
    """Non-idle events per hour"""
    assert field_report(LOG, 0.5)["events_per_hour"] == 6.0

def test_p95():
    """Nearest-rank 95th percentile"""
    latencies = sorted(r["latency_us"] for r in LOG)
    assert field_report(LOG, 1)["p95_latency_us"] == latencies[37]

def test_small():
    """Works for a tiny log"""
    log = [record(0, "idle", "idle", 10), record(1, None, "idle", 20)]
    assert field_report(log, 2) == {"mismatches": 0, "events_per_hour": 0.0, "p95_latency_us": 20}

@@hint
Filter to the records where the device reported something first. For the percentile, `math.ceil(0.95 * n)` is a 1-based position, so index the sorted list with `rank - 1`.
:::

:::quiz edge-capstone-check Quick check
? You unplug the accelerometer while the device is running, and it keeps reporting gestures. What's the most likely cause, and the fix?
- [x] The firmware keeps classifying the last buffered (or zeroed) data; a read failure must put it in a safe state that stops predicting and reports the fault
- [ ] The model needs more training data
- [ ] The watchdog timeout is too long
> Fault injection finds the paths the happy-path test never runs. A sensor error is an input the model must never see.

? A new model passes every bench test. How should it reach 2,000 devices in the field?
- [x] Signed image to an A/B slot, trial boot with a self-test, a few devices first while telemetry is watched, then wider, with automatic rollback
- [ ] To every device at once, overnight, so nobody notices
- [ ] Only by cable, at a service visit
> The same staged release as a server canary, plus the bootloader's rollback for the cases where the device can't phone home.

? Which requirement is most often missing from student TinyML projects?
- [ ] Test accuracy
- [x] A false-alarm rate measured on realistic "none of the above" activity
- [ ] The number of layers
> A gesture device that fires while you walk is unusable, whatever its accuracy.

? The field log shows 3 mismatches between the device and the Python reference. What does that mean?
- [ ] The model needs more training data
- [x] The firmware's feature or inference code differs from the reference: an implementation bug
- [ ] Normal quantization noise
> Quantization noise is already included in the int8 reference; device and reference should agree exactly.
:::
