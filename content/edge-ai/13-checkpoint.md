---
title: "Checkpoint: Edge AI & TinyML"
summary: Sampling and spectra, features, anomaly detection, quantization, convolutions, deployment and field evaluation, tested together.
minutes: 60
kind: checkpoint
---

:::quiz tinyml-cp-quiz Concepts
? A keyword-spotting model has 20,000 parameters. Roughly how much flash do its weights need as int8, and as float32?
- [x] About 20 KB and 80 KB
- [ ] About 2 KB and 8 KB
- [ ] About 20 MB and 80 MB
> One byte per int8 parameter, four per float32.

? Which feature is the most microcontroller-friendly?
- [ ] A 1024-point FFT in double precision
- [x] An integer zero-crossing count
- [ ] A per-window gradient-boosted embedding
> Cheap, integer-only and robust.

? After quantization, accuracy drops from 99% to 80%. What do you check first?
- [x] Whether the scales are dominated by an outlier, and whether per-channel scales or percentile calibration help
- [ ] The learning rate
- [ ] The microcontroller's clock speed
> A single huge activation or weight can leave every other value with only a few quantization levels.

? Why does the firmware run check vectors at boot?
- [x] To detect a model or feature implementation that doesn't match the training reference before acting on its predictions
- [ ] To warm up the CPU cache
- [ ] To calibrate the accelerometer
> A mismatch means wrong predictions; refusing to run is safer.

? Which of these belong on a TinyML deployment checklist? (choose all that apply)
- [x] Flash, RAM and latency measured on the device
- [x] Predictions on logged device data compared with the Python reference
- [x] Smoothing and a confidence threshold to limit false events
- [x] A model version reported by the device
> All four come up in real projects.
:::

:::exercise tinyml-cp-affine Asymmetric (affine) quantization
ReLU outputs and many sensor readings are never negative, so symmetric int8 wastes half its range on them. **Affine** quantization to `uint8` uses a scale and a **zero point**:

$$
s = \frac{\max - \min}{255}, \qquad z = \text{round}\left(-\frac{\min}{s}\right), \qquad q = \text{clamp}(\text{round}(v / s) + z,\ 0,\ 255), \qquad v \approx s\,(q - z)
$$

Write `affine_params(values)` returning `(scale, zero_point)` (include 0.0 in the range, as TensorFlow Lite does, so that zero is represented exactly), `affine_quantize(values, scale, zero_point)` returning a list of ints, and `affine_dequantize(q, scale, zero_point)` returning a list of floats.

@@starter
def affine_params(values):
    pass

def affine_quantize(values, scale, zero_point):
    pass

def affine_dequantize(q, scale, zero_point):
    pass

@@solution
def affine_params(values):
    lo = min(min(values), 0.0)
    hi = max(max(values), 0.0)
    scale = (hi - lo) / 255 if hi > lo else 1.0
    zero_point = round(-lo / scale)
    return scale, zero_point

def affine_quantize(values, scale, zero_point):
    return [max(0, min(255, round(v / scale) + zero_point)) for v in values]

def affine_dequantize(q, scale, zero_point):
    return [scale * (v - zero_point) for v in q]

@@tests
def test_positive_values():
    """Non-negative values use the full 0-255 range with zero point 0"""
    scale, zp = affine_params([0.0, 1.0, 2.55])
    assert zp == 0 and abs(scale - 0.01) < 1e-12
    assert affine_quantize([0.0, 1.0, 2.55], scale, zp) == [0, 100, 255]

def test_zero_exact():
    """Zero is represented exactly"""
    values = [-1.0, 0.0, 3.0]
    scale, zp = affine_params(values)
    q = affine_quantize(values, scale, zp)
    assert affine_dequantize(q, scale, zp)[1] == 0.0

def test_round_trip():
    """Round trip error is at most half a step"""
    values = [-0.7, 0.13, 1.9, 2.2, 0.0]
    scale, zp = affine_params(values)
    restored = affine_dequantize(affine_quantize(values, scale, zp), scale, zp)
    assert max(abs(a - b) for a, b in zip(values, restored)) <= scale / 2 + 1e-12

def test_ints():
    """Quantized values are ints in 0..255"""
    scale, zp = affine_params([-5.0, 5.0])
    q = affine_quantize([-5.0, 5.0, 100.0], scale, zp)
    assert all(type(v) is int and 0 <= v <= 255 for v in q) and q[2] == 255

@@hint
Extend the range to include zero: `lo = min(min(values), 0.0)`, `hi = max(max(values), 0.0)`. Then `scale = (hi - lo) / 255` and `zero_point = round(-lo / scale)`.
:::

:::exercise tinyml-cp-budget Pick the model that fits
You're choosing a model for a wearable. Write `choose(candidates, flash_bytes, max_macs)` where each candidate is a dict with `"name"`, `"layers"` (sizes like `[5, 8, 4]`) and `"accuracy"`. A candidate fits if its int8 weights plus int32 biases fit in `flash_bytes` and its MACs per prediction are at most `max_macs`. Return the name of the most accurate candidate that fits; on a tie, the one with fewer MACs. Return `None` if nothing fits.

@@starter
def choose(candidates, flash_bytes, max_macs):
    pass

@@solution
def cost(layers):
    flash = macs = 0
    for n_in, n_out in zip(layers, layers[1:]):
        flash += n_in * n_out + 4 * n_out
        macs += n_in * n_out
    return flash, macs

def choose(candidates, flash_bytes, max_macs):
    fitting = []
    for c in candidates:
        flash, macs = cost(c["layers"])
        if flash <= flash_bytes and macs <= max_macs:
            fitting.append((-c["accuracy"], macs, c["name"]))
    return min(fitting)[2] if fitting else None

@@tests
CANDIDATES = [
    {"name": "tiny", "layers": [5, 4, 4], "accuracy": 0.97},
    {"name": "small", "layers": [5, 8, 4], "accuracy": 0.98},
    {"name": "raw-cnn", "layers": [120, 64, 32, 4], "accuracy": 0.99},
    {"name": "small-twin", "layers": [5, 8, 8, 4], "accuracy": 0.98},
]

def test_best_that_fits():
    """Picks the most accurate model within budget"""
    assert choose(CANDIDATES, flash_bytes=1000, max_macs=200) == "small"

def test_big_budget():
    """With room to spare, the biggest model wins"""
    assert choose(CANDIDATES, flash_bytes=20_000, max_macs=20_000) == "raw-cnn"

def test_tie_prefers_cheaper():
    """Equal accuracy: fewer MACs wins"""
    assert choose(CANDIDATES[1:2] + CANDIDATES[3:], flash_bytes=1000, max_macs=1000) == "small"

def test_nothing_fits():
    """None when nothing fits"""
    assert choose(CANDIDATES, flash_bytes=10, max_macs=10) is None

@@hint
Compute flash as `n_in * n_out` (int8 weights) plus `4 * n_out` (int32 biases) per layer, and MACs as `n_in * n_out`. Sorting tuples like `(-accuracy, macs, name)` puts the best candidate first.
:::

:::quiz tinyml-cp-signals Signals, anomalies and the field
? An accelerometer is read 25 times a second with its low-pass filter at 260 Hz. A machine nearby vibrates at 18 Hz. What appears in the data?
- [ ] Nothing: 18 Hz is above the Nyquist frequency
- [x] A 7 Hz oscillation
- [ ] An 18 Hz oscillation, slightly weakened
> |18 − 25| = 7 Hz. Set the sensor's low-pass filter below 12.5 Hz, or sample faster and decimate with a proper filter.

? You decimate a 100 Hz stream to 25 Hz. Why filter first instead of keeping every fourth sample?
- [x] Keeping every fourth sample is sampling at 25 Hz, so everything between 12.5 and 50 Hz aliases; a low-pass FIR filter must remove it first
- [ ] To save memory
- [ ] Filtering is optional if the signal is smooth
> Decimation without a filter is the same mistake as polling a sensor slowly.

? A plant monitors 200 machines, each checked 24 times a day, and the team can handle one false alarm a day. Without a persistence rule, what false-alarm probability per check is that?
- [ ] 0.5%
- [x] About 0.02%
- [ ] 4%
> 200 × 24 = 4,800 checks a day: 1 / 4,800 ≈ 0.021%. A persistence rule (k of n) relaxes the per-check requirement a great deal.

? A rolling-element bearing is starting to fail. Which feature usually rises first?
- [ ] Velocity RMS
- [ ] The 1× amplitude
- [x] The envelope spectrum at the bearing's defect frequency
> The defect's impacts ring a high-frequency resonance; the envelope recovers their repetition rate long before overall levels move.

? A keyword spotter is 96% accurate on balanced test clips. What's the most important number still missing?
- [x] False activations per hour on long, realistic background audio, at an acceptable miss rate
- [ ] Accuracy on a second balanced test set
- [ ] The number of parameters
> A device hears hours of non-keywords for every keyword.

? Wrist-band windows come from 20 people. A random split gives 99% and a split by person 85%. Which do you report for a product launch, and why?
- [ ] 99%, because it uses more of the data
- [x] 85%, because launch users are new people; the random split lets person-specific patterns leak from training into test
- [ ] Their average
> The test set should look like deployment: people the model has never seen.
:::

:::exercise tinyml-cp-vibration-findings Read a vibration spectrum
Write `findings(spectrum, envelope, df, rpm, balls, ball_d, pitch_d, limits)`.

- `spectrum` and `envelope` are amplitude spectra (lists of floats, bin `k` at frequency `k * df`): the ordinary spectrum and the envelope spectrum of one capture.
- The amplitude "at" a frequency `f` is the maximum over bins `round(f / df) - 2` to `round(f / df) + 2` (inclusive, clipped to the list).
- With shaft frequency `fr = rpm / 60` and `r = ball_d / pitch_d`: BPFO `= balls / 2 * fr * (1 - r)` and BPFI `= balls / 2 * fr * (1 + r)`.
- `limits` is a dict with keys `"imbalance"`, `"misalignment"`, `"outer race"` and `"inner race"`.

Return a sorted list of the findings whose amplitude is **above** its limit: `"imbalance"` (the spectrum at 1× `fr`), `"misalignment"` (the spectrum at 2× `fr`), `"outer race"` (the envelope at BPFO) and `"inner race"` (the envelope at BPFI).

@@starter
def findings(spectrum, envelope, df, rpm, balls, ball_d, pitch_d, limits):
    pass

@@solution
def findings(spectrum, envelope, df, rpm, balls, ball_d, pitch_d, limits):
    def at(values, f):
        k = round(f / df)
        window = values[max(k - 2, 0) : k + 3]
        return max(window) if window else 0.0

    fr = rpm / 60
    r = ball_d / pitch_d
    amplitudes = {
        "imbalance": at(spectrum, fr),
        "misalignment": at(spectrum, 2 * fr),
        "outer race": at(envelope, balls / 2 * fr * (1 - r)),
        "inner race": at(envelope, balls / 2 * fr * (1 + r)),
    }
    return sorted(name for name, a in amplitudes.items() if a > limits[name])

@@tests
LIMITS = {"imbalance": 0.05, "misalignment": 0.05, "outer race": 0.01, "inner race": 0.01}

def spectra(peaks_spec, peaks_env, n=2049):
    spec, env = [0.002] * n, [0.001] * n
    for k, a in peaks_spec.items():
        spec[k] = a
    for k, a in peaks_env.items():
        env[k] = a
    return spec, env

def test_healthy():
    """Small tones: no findings"""
    spec, env = spectra({25: 0.02, 49: 0.01}, {88: 0.002})
    assert findings(spec, env, 1.0, 1480, 9, 7.94, 39.04, LIMITS) == []

def test_imbalance_and_outer_race():
    """A big 1x tone and an envelope peak at BPFO (88.4 Hz)"""
    spec, env = spectra({25: 0.3}, {89: 0.05})
    assert findings(spec, env, 1.0, 1480, 9, 7.94, 39.04, LIMITS) == ["imbalance", "outer race"]

def test_near_bins():
    """Peaks a bin or two away from the formula still count (speed and slip vary)"""
    spec, env = spectra({51: 0.2}, {135: 0.03})      # 2x = 49.3 Hz, BPFI = 133.6 Hz
    assert findings(spec, env, 1.0, 1480, 9, 7.94, 39.04, LIMITS) == ["inner race", "misalignment"]

def test_bpfo_peak_in_ordinary_spectrum_only():
    """A tone at BPFO in the ordinary spectrum isn't an envelope finding"""
    spec, env = spectra({88: 0.5}, {})
    assert findings(spec, env, 1.0, 1480, 9, 7.94, 39.04, LIMITS) == []

def test_coarser_bins():
    """Works with 2 Hz bins"""
    spec, env = spectra({12: 0.3}, {}, n=1025)       # 24.7 Hz is bin 12 at 2 Hz spacing
    assert findings(spec, env, 2.0, 1480, 9, 7.94, 39.04, LIMITS) == ["imbalance"]

@@hint
Write a helper `at(values, f)` that takes the maximum of `values[max(k - 2, 0) : k + 3]` with `k = round(f / df)`. Use the ordinary spectrum for 1× and 2×, and the envelope for the bearing frequencies.
:::

## Phase 14 complete

You've taken models all the way from raw sensor data to firmware and into the field: sampling without aliasing and filtering in integers, reading spectra, designing integer features, training under a budget, detecting machine faults from healthy data alone, quantizing to int8 with the multiplier-and-shift arithmetic real runtimes use, exporting as code, writing bit-exact integer inference and convolutions in Rust, deploying with sensor faults and missed samples handled, and judging the result the way users do, in false alarms per hour on people the model has never seen.

The final phase pulls everything together into a capstone (on a server, or on a device) and looks at careers in ML engineering and embedded systems.
