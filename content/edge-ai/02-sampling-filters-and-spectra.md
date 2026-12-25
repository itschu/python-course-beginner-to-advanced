---
title: Sampling, filters and spectra
summary: Choose a sample rate, predict and prevent aliasing, configure a sensor's low-pass filter, build moving-average, EMA, FIR and biquad filters in integer arithmetic, read a spectrum with the FFT, fix leakage with a window, compute single frequencies with Goertzel, and turn spectra into features.
minutes: 90
kind: lesson
---

A logistics company gives its warehouse pickers a wrist band: shake your wrist to confirm a pick, wave to skip. It works perfectly in the office. On the warehouse floor it confirms picks nobody made. The pattern in the complaints: it happens while people are using a cordless screwdriver to open crates.

The band reads an MPU-6050 accelerometer 25 times a second, which is what the gesture model was trained on. But the screwdriver shakes the wrist at about 20 Hz, and a 20 Hz vibration read 25 times a second **looks exactly like a 5 Hz movement**: a shake. No model, however well trained, can tell the two apart, because after sampling they are the same numbers. The fix is one register write in the firmware (or a better sampling design), and knowing *why* is the subject of this lesson.

The same knowledge runs the other big edge-AI application, **condition monitoring**: a sensor on a pump that has to find the faint tone of a damaged bearing at 88 Hz under everything else the pump is doing. For that you need spectra: what frequencies a signal contains, and how strongly.

[Analog in and out: ADC, filtering and PWM](/learn/embedded-systems/analog-adc-and-pwm) (Phase 13) introduced aliasing, moving averages, EMAs and medians. This lesson goes further: alias arithmetic, sensor low-pass settings, decimation, filters in integer arithmetic (and the ways they break), the FFT, windowing, Goertzel, and spectral features. NumPy and SciPy run in your browser, so every number here is computed; the firmware versions are integer-only, in Python and in Rust.

## Sampling and the Nyquist frequency

A sampled signal is a list of numbers taken every $1/f_s$ seconds. The **Nyquist frequency** is $f_s/2$: the highest frequency the samples can represent unambiguously. Anything above it **folds** back into the range 0 to $f_s/2$:

$$
f_{\text{apparent}} = \left| f - k f_s \right| \quad \text{for the whole number } k \text{ that makes it smallest}
$$

So at $f_s = 25$ Hz, a 20 Hz vibration appears at $|20 - 25| = 5$ Hz. It isn't *like* a 5 Hz signal; it is one:

```python
import numpy as np

fs = 25
n = np.arange(40)                                  # 1.6 s of samples, one gesture window
vibration = np.sin(2 * np.pi * 20 * n / fs)        # 20 Hz, sampled at 25 Hz
movement = np.sin(2 * np.pi * 5 * n / fs)          # 5 Hz, sampled at 25 Hz

print("largest |vibration + movement|:", np.abs(vibration + movement).max())
print("first samples of the 20 Hz signal:", np.round(vibration[:6], 3))
print("first samples of the 5 Hz signal: ", np.round(movement[:6], 3))
```

The sum is zero to within rounding: the sampled 20 Hz sine is the 5 Hz sine upside down (a phase flip, which changes nothing about the features). Once the numbers are in memory the information about which one happened is gone.

Here is the folding rule as a function, checked against a few cases you'll meet in practice:

```python
def apparent_frequency(f, fs):
    """Where a frequency f appears after sampling at fs (both in Hz)."""
    f = f % fs                      # sampling can't tell f from f - fs, f - 2 fs, ...
    return min(f, fs - f)           # ... nor from fs - f

cases = [
    ("screwdriver on a wrist band", 20, 25),
    ("same, sampled at 100 Hz", 20, 100),
    ("50 Hz mains on an ADC at 45 Hz", 50, 45),
    ("pump shaft (24.7 Hz) on a 25 Hz logger", 24.7, 25),
    ("bearing tone 88.6 Hz at 100 Hz", 88.6, 100),
]
for name, f, fs in cases:
    print(f"{name:<40} {f:>6} Hz at fs = {fs:>3} Hz -> appears at {apparent_frequency(f, fs):5.1f} Hz")
```

The pump line is a classic trap: a slow data logger on a machine shows a gentle 0.3 Hz "wobble" that is really the shaft rotating 24.7 times a second.

:::note What "Nyquist" doesn't promise
Sampling at more than twice the highest frequency present makes reconstruction *possible in theory*, with an ideal filter and infinitely long records. In practice you sample 2.5 to 10 times faster than the highest frequency you care about, and you make sure nothing above the Nyquist frequency reaches the converter. Both halves matter: the first is about the signal you want, the second about the signals you don't.
:::

## The wrist band: why 25 Hz polling aliases

Inside the MPU-6050, the accelerometer is converted at 1 kHz. The output registers hold the latest result, and a microcontroller that reads them every 40 ms simply picks one value in every 40. That's **decimation without a filter**: everything between 12.5 Hz and 500 Hz folds into the 0 to 12.5 Hz band where the gestures live.

The sensor has a digital low-pass filter, set by the low three bits (`DLPF_CFG`) of register `0x1A` (`CONFIG`). The register map (RM-MPU-6000A, which also covers the MPU-6050) gives:

| `DLPF_CFG` | Accelerometer bandwidth | Accelerometer delay |
| --- | --- | --- |
| 0 (the reset value) | 260 Hz | 0 ms |
| 1 | 184 Hz | 2.0 ms |
| 2 | 94 Hz | 3.0 ms |
| 3 | 44 Hz | 4.9 ms |
| 4 | 21 Hz | 8.5 ms |
| 5 | 10 Hz | 13.8 ms |
| 6 | 5 Hz | 19.0 ms |

At the reset value the accelerometer passes everything up to 260 Hz, and the band reading it 25 times a second aliases the screwdriver straight into the gesture band. Two fixes:

1. **Set `DLPF_CFG = 5` (10 Hz).** One register write. It attenuates vibration well above 10 Hz, but the register map gives only the bandwidth and the delay, not the filter's shape, so you don't know how much of a 15 to 20 Hz vibration still gets through. Measure it on the bench (a phone app that plays a tone into a small speaker with the band strapped on is a cheap vibration source).
2. **Sample faster, then filter and decimate in firmware.** Read at 100 Hz with `DLPF_CFG = 3` (44 Hz, which protects the new Nyquist frequency of 50 Hz), low-pass with a digital filter whose response you *do* know, and keep every 4th output, giving the 25 Hz stream the model expects. The sample rate divider sets the rate: `rate = 1 kHz / (1 + SMPLRT_DIV)` when the low-pass filter is on, so `SMPLRT_DIV` (register `0x19`) is 9.

Simulate all three on a wave gesture (1.5 Hz, 0.5 g) with screwdriver vibration (21 Hz, 0.6 g) on top. The "sensor" runs at 1 kHz; the firmware sees what each design passes on. For the 100 Hz designs we assume the sensor's 44 Hz filter passes 21 Hz unchanged, the worst case:

```python
import numpy as np
from scipy import signal

f_sensor = 1000
t = np.arange(8 * f_sensor) / f_sensor                       # 8 seconds at the sensor's internal rate
gesture = 0.5 * np.sin(2 * np.pi * 1.5 * t)
vibration = 0.6 * np.sin(2 * np.pi * 21 * t)
inside = gesture + vibration

def tone(x, fs, f):
    """Amplitude of the component at frequency f (an exact FFT bin here: 8 s records)."""
    spectrum = np.abs(np.fft.rfft(x)) * 2 / len(x)
    return spectrum[int(round(f * len(x) / fs))]

designs = {}
designs["poll at 25 Hz, DLPF off"] = inside[::40]
at_100 = inside[::10]                                          # 100 Hz from the sensor
designs["100 Hz, average 4, keep 1 in 4"] = np.convolve(at_100, np.ones(4) / 4)[3::4][:200]
taps = signal.firwin(31, 10, fs=100)                           # 31-tap low-pass FIR, 10 Hz cut-off
designs["100 Hz, 31-tap FIR, keep 1 in 4"] = np.convolve(at_100, taps)[3::4][:200]

for name, x in designs.items():
    x = x[25:175]                     # skip the filters' start-up; 6 s holds whole cycles of 1.5 and 4 Hz
    print(f"{name:<34} gesture at 1.5 Hz: {tone(x, 25, 1.5):.3f} g   alias at 4 Hz: {tone(x, 25, 4.0):.3f} g")
```

Polling at 25 Hz puts the full 0.6 g of vibration at 4 Hz ($|21 - 25|$), bigger than the gesture itself. Averaging blocks of 4 cuts it to 0.118 g, still almost a quarter of the gesture's size: an average is a weak low-pass filter. The FIR filter, designed for the job, removes it to three decimal places and leaves the gesture untouched.

What it does to the model's inputs is what matters. The zero-crossing count from [Sensor data, windows and features](/learn/edge-ai/sensor-data-and-features) is the model's measure of "how fast":

```python
import numpy as np

fs = 25
t = np.arange(40) / fs
gesture = 0.5 * np.sin(2 * np.pi * 1.5 * t)
aliased = gesture + 0.6 * np.sin(2 * np.pi * 21 * t)    # what 25 Hz polling sees

def crossings(x):
    counts = np.round(np.asarray(x) * 16384).astype(int)
    n, s = len(counts), int(counts.sum())
    d = [n * int(v) - s for v in counts]
    return sum(1 for a, b in zip(d, d[1:]) if a * b < 0)

print("zero crossings, wave alone:      ", crossings(gesture))
print("zero crossings, with screwdriver:", crossings(aliased))
```

A wave with more than twice as many crossings, and more spread, is on its way to looking like a shake as far as the features are concerned. The bug report was right.

:::tip Every sensor has this setting
Accelerometers, IMUs, pressure sensors and ADCs with built-in decimation all expose a bandwidth or output-data-rate setting. When you choose a sample rate, look up what the sensor does between your reads, and set its filter to match. Leaving the reset value in place is the most common aliasing bug in shipped devices.
:::

## Filters in integer arithmetic

A microcontroller without a floating-point unit filters in integers. Four filters cover most needs, and each has an integer pitfall.

### The EMA, and its dead band

The exponential moving average from Phase 13, $y \leftarrow y + \alpha (x - y)$, becomes a shift when $\alpha = 2^{-k}$: `y += (x - y) >> k`. It costs one subtraction, one shift and one addition. But watch what happens when the input steps from 0 to 1,000 counts:

```python
def ema_shift(samples, k):
    y, out = 0, []
    for x in samples:
        y += (x - y) >> k
        out.append(y)
    return out

def ema_fraction(samples, k, frac_bits=8):
    acc, out = 0, []                         # acc holds y with frac_bits extra fractional bits
    for x in samples:
        acc += ((x << frac_bits) - acc) >> k
        out.append((acc + (1 << (frac_bits - 1))) >> frac_bits)
    return out

step = [1000] * 200
print("plain shift, k = 4, after 200 samples:  ", ema_shift(step, 4)[-1])
print("with 8 fractional bits:                 ", ema_fraction(step, 4)[-1])
down = [0] * 200
print("plain shift, falling from 1000 to 0:    ", ema_shift([1000] + down, 4)[-1])
```

The plain version stops 15 counts short of 1,000 for ever: once $x - y < 2^k$, the shift gives 0 and nothing changes. Falling, it reaches 0, because `>>` rounds towards minus infinity. So the filter has a **dead band** and a **bias** that depends on direction. Keeping a few extra fractional bits in the state (here 8) removes both, for the price of a wider integer. This is the same fixed-point idea as Q16.16 in [Reliable firmware](/learn/embedded-systems/reliable-firmware).

### Moving averages and EMAs are weak low-pass filters

Both smooth noise well, and both are poor at removing a specific band, which is what an anti-alias filter must do. Compare their gain at a few frequencies, at 100 samples a second:

```python
import numpy as np
from scipy import signal

fs = 100
freqs = [1.5, 5, 10, 21, 30]
filters = {
    "moving average of 8": (np.ones(8) / 8, [1.0]),
    "EMA, alpha = 1/8": ([1 / 8], [1, -7 / 8]),
    "31-tap FIR, 10 Hz": (signal.firwin(31, 10, fs=fs), [1.0]),
}
print(f"{'filter':<22}" + "".join(f"{f:>9} Hz" for f in freqs))
for name, (b, a) in filters.items():
    _, h = signal.freqz(b, a, worN=freqs, fs=fs)
    print(f"{name:<22}" + "".join(f"{20 * np.log10(abs(g)):>9.1f} dB" for g in h))
```

The EMA is only 19 dB down at 21 Hz (it lets a ninth of the amplitude through), and it already takes 8 dB off the gesture band at 5 Hz. The moving average has notches at multiples of 12.5 Hz but leaks between them: 15 dB down at 21 Hz. The FIR filter passes the gesture band almost flat and is more than 60 dB down at 21 and 30 Hz. Smoothing filters are for noise; **anti-alias and decimation filters must be designed for a stop band.**

### FIR filters in Q15

A finite impulse response filter computes $y[n] = \sum_k h[k]\, x[n-k]$: a weighted sum of the last few inputs. `scipy.signal.firwin` designs the weights; the firmware stores them as **Q15** integers ($h \times 2^{15}$, rounded) and accumulates in 32 bits:

```python
import numpy as np
from scipy import signal

taps = signal.firwin(31, 10, fs=100)
q = np.round(taps * 32768).astype(int)
print("float taps sum to", round(taps.sum(), 6), "  Q15 taps sum to", q.sum(), "(32768 is a gain of exactly 1)")
q[len(q) // 2] += 32768 - q.sum()            # put the rounding residue in the centre tap: DC gain exactly 1
print("after adjusting:", q.sum())

# worst case for the accumulator: every input at full scale with the sign of its tap
worst = 32767 * np.abs(q).sum()
print(f"largest possible |accumulator|: {worst:,}  (i32 limit {2**31 - 1:,})")

rng = np.random.default_rng(0)
x = rng.integers(-20000, 20000, 400)
exact = np.convolve(x, taps)[: len(x)]
integer = (np.convolve(x, q)[: len(x)] + (1 << 14)) >> 15
print("largest difference from the float filter:", np.abs(integer - exact).max().round(3), "counts")
```

The integer filter stays within a few counts of the float one (on inputs of up to 20,000 counts). Two habits are visible. Rounding each tap separately leaves the gain at DC slightly off, so the firmware fixes the sum to exactly $2^{15}$. And the worst-case accumulator is computed, not hoped for: here it fits in an `i32` with room to spare. A decimating filter only needs the outputs it keeps, so at 100 Hz in and 25 Hz out it does a quarter of the work: 31 multiply-accumulates per output, 25 outputs a second per axis.

On the device, the filter keeps the last 31 samples in a ring buffer. This Rust version runs on the Playground and on a Pico unchanged (no heap, no floats):

```rust
/// A decimating FIR filter: push samples at the input rate, get an output every FACTOR samples.
struct Decimator<const TAPS: usize, const FACTOR: usize> {
    taps: [i32; TAPS],        // Q15
    history: [i16; TAPS],     // ring buffer of the last TAPS inputs
    head: usize,              // where the next sample goes
    phase: usize,             // samples since the last output
}

impl<const TAPS: usize, const FACTOR: usize> Decimator<TAPS, FACTOR> {
    fn new(taps: [i32; TAPS]) -> Self {
        Decimator { taps, history: [0; TAPS], head: 0, phase: 0 }
    }

    fn push(&mut self, x: i16) -> Option<i16> {
        self.history[self.head] = x;
        self.head = (self.head + 1) % TAPS;
        self.phase += 1;
        if self.phase < FACTOR {
            return None;
        }
        self.phase = 0;
        // newest sample times taps[0], the one before times taps[1], ...
        let mut acc: i32 = 0;
        for k in 0..TAPS {
            let idx = (self.head + TAPS - 1 - k) % TAPS;
            acc += self.taps[k] * self.history[idx] as i32;
        }
        let y = (acc + (1 << 14)) >> 15;
        Some(y.clamp(i16::MIN as i32, i16::MAX as i32) as i16)
    }
}

fn main() {
    // a 5-tap smoothing filter (taps sum to 32768) for a quick check
    let mut d: Decimator<5, 4> = Decimator::new([3277, 6554, 13106, 6554, 3277]);
    let outputs: Vec<i16> = (0..20).filter_map(|_| d.push(10_000)).collect();
    println!("constant input 10000 -> {outputs:?}");
    assert_eq!(*outputs.last().unwrap(), 10_000);
}
```

The first output is 9,000, not 10,000: the history started at zero, so only four of the five taps had seen the signal. Every filter has a **start-up transient** as long as its memory, and windows computed during it are wrong. Firmware discards them or pre-fills the history with the first sample.

### Biquads, and coefficients that round to nothing

An **infinite impulse response** (IIR) filter also feeds back its own past outputs, so a second-order section, a **biquad**, gets a sharp response from five coefficients:

$$
y[n] = b_0 x[n] + b_1 x[n-1] + b_2 x[n-2] - a_1 y[n-1] - a_2 y[n-2]
$$

`scipy.signal.butter(..., output="sos")` designs filters as cascades of biquads (second-order sections), which is also the right structure for fixed point. The danger is in the coefficients. Design a 1 Hz low-pass on a 1 kHz stream (say, to track slow drift on a sensor's raw output) and quantize the coefficients to Q14:

```python
import numpy as np
from scipy import signal

for fc, fs in [(10, 100), (1, 1000)]:
    sos = signal.butter(2, fc, fs=fs, output="sos")[0]
    b, a = sos[:3], sos[3:]
    for bits in (14, 30):
        bq = np.round(b * 2**bits) / 2**bits
        aq = np.round(a * 2**bits) / 2**bits
        _, h = signal.freqz(bq, aq, worN=[0.001], fs=fs)
        print(f"{fc:>3} Hz low-pass at {fs:>4} Hz, Q{bits}: b = {np.round(b * 2**bits).astype(np.int64)}, "
              f"gain at DC {abs(h[0]):.4f}")
```

At Q14 the 10 Hz filter at 100 Hz is fine. The 1 Hz filter at 1 kHz has $b$ coefficients near $10^{-5}$, which round to **zero**: the filter outputs nothing at all, for ever. The ratio of cut-off to sample rate decides how much precision a biquad needs. The fixes: more bits (Q30 coefficients with a 64-bit accumulator, as the second line shows), or **decimate first**, so the filter runs at a rate closer to its cut-off. (The same section in another arrangement, *direct form II transposed*, has smaller internal values; CMSIS-DSP's `arm_biquad_cascade_df1_q15` uses direct form I with a 64-bit accumulator and a post-shift, for exactly these reasons.)

Two more IIR facts to keep in mind: the poles must stay inside the unit circle after rounding, or the filter oscillates or grows without limit; and IIR filters delay different frequencies by different amounts, which matters for control loops and for aligning several sensors, but not for most features.

## Spectra with the FFT

The **discrete Fourier transform** of $N$ samples gives $N/2 + 1$ complex numbers (for real input), one per frequency **bin**, spaced $f_s/N$ apart. The **FFT** is a fast algorithm for it ($N \log N$ operations instead of $N^2$). Its magnitude, scaled by $2/N$, is the **amplitude spectrum**: a pure tone of amplitude $A$ that sits exactly on a bin shows up as $A$ in that bin.

`vibration_snapshots.csv` holds one-second captures from vibration sensors on the eight pumps of a water-treatment works, sampled at 4,096 Hz, in integer milli-g. One second gives 1 Hz bins up to 2,048 Hz. Snapshot 0 is a healthy pump:

```python
import numpy as np
import pandas as pd

fs = 4096
snaps = pd.read_csv("data/vibration_snapshots.csv")
trend = pd.read_csv("data/vibration_trend.csv")
x = snaps[snaps.snapshot == 0].accel_mg.to_numpy() / 1000          # g
x = x - x.mean()
row = trend[trend.snapshot == 0].iloc[0]
print(f"pump {row.pump}, day {row.day}, speed {row.speed_rpm} rpm = {row.speed_rpm / 60:.2f} Hz")

amp = np.abs(np.fft.rfft(x)) * 2 / len(x)
freqs = np.fft.rfftfreq(len(x), 1 / fs)
top = np.argsort(amp)[::-1][:6]
for k in sorted(top, key=lambda k: freqs[k]):
    print(f"{freqs[k]:7.0f} Hz  {amp[k] * 1000:6.1f} mg   ({freqs[k] / (row.speed_rpm / 60):.2f} x shaft speed)")
```

The largest peaks sit at once and six times the shaft speed (each spread over three bins, which is the leakage explained next): the shaft itself (any residual imbalance), and the **vane-pass** frequency of a six-vane impeller. Expressing peaks as multiples of the running speed ("orders") is how vibration analysts read spectra, because it stays meaningful when the speed changes.

### Leakage, and why you window

The shaft turns 24.7 times a second, which isn't a whole number of bins. A one-second record then contains a fractional number of cycles, the FFT sees a jump where the record wraps around, and the tone's energy **leaks** into neighbouring bins, with a skirt that falls off slowly. A small tone nearby can drown in it. Here is a big 1× tone (an imbalanced pump, 0.3 g) and a faint bearing tone (2 mg at 88.6 Hz):

```python
import numpy as np

fs, n = 4096, 4096
t = np.arange(n) / fs
rng = np.random.default_rng(1)
x = 0.3 * np.sin(2 * np.pi * 24.7 * t) + 0.002 * np.sin(2 * np.pi * 88.6 * t) + rng.normal(0, 0.0005, n)

for name, w in [("rectangular (no window)", np.ones(n)), ("Hann", np.hanning(n))]:
    amp = np.abs(np.fft.rfft(x * w)) * 2 / w.sum()              # divide by the window's sum: amplitude-correct
    print(f"{name:<24} at 24.7 Hz: {amp[24:27].max():.4f} g   "
          f"skirt at 80 Hz: {amp[80] * 1000:.2f} mg   at 88.6 Hz: {amp[88:91].max() * 1000:.2f} mg")
```

Without a window, the skirt of the big tone at 80 Hz is 1.3 mg, two thirds of the bearing tone, and the reading at 88.6 Hz is the tone plus leakage (2.4 mg for a 2 mg tone). The big tone itself reads 0.257 g instead of 0.3. With a **Hann window** (the record tapered smoothly to zero at both ends), the skirt drops to 0.02 mg and the bearing tone stands clear. The price is a wider main peak and an amplitude that depends on where the tone falls between bins: up to about 15% low for a Hann window, and here 9% low (1.82 mg) because 88.6 Hz sits between bins. Dividing by `w.sum()` instead of `N` corrects for the window's average gain. Vibration analysers default to Hann for this reason; a **flat-top** window measures amplitudes more accurately at the cost of even wider peaks.

Two more things that catch people out:

- **Resolution is $f_s/N$, full stop.** Zero-padding a record (adding zeros before the FFT) interpolates the spectrum and makes it look smoother; it doesn't separate two tones closer than $f_s/N$. Only a longer record does.
- **Averaging spectra** (Welch's method, `scipy.signal.welch`) lowers the noise in the spectrum by averaging several windowed segments, at the cost of resolution. Condition-monitoring systems average a few spectra before trending them.

## Goertzel: one bin at a time

A microcontroller often needs only a handful of frequencies: the shaft speed, its harmonics, a defect frequency, the 697 Hz and 1209 Hz of a phone keypad's tone. The **Goertzel algorithm** computes a single DFT bin with one multiply and two adds per sample, no complex numbers, and three state variables:

$$
s[n] = x[n] + c\, s[n-1] - s[n-2], \qquad c = 2\cos\left(\frac{2\pi k}{N}\right)
$$

and after $N$ samples the bin's squared magnitude is $s[N-1]^2 + s[N-2]^2 - c\, s[N-1]\, s[N-2]$. In integers, $c$ is stored in Q14 and the state in 64-bit integers:

```python
import math
import numpy as np

def goertzel_power_int(samples, k, n):
    """|X_k|^2 of n integer samples, integer arithmetic only (coefficient in Q14)."""
    coeff = round(2 * math.cos(2 * math.pi * k / n) * (1 << 14))
    s1 = s2 = 0
    for x in samples[:n]:
        s = x + ((coeff * s1) >> 14) - s2
        s2, s1 = s1, s
    return s1 * s1 + s2 * s2 - ((coeff * s1) >> 14) * s2

fs, n = 4096, 4096
t = np.arange(n) / fs
x = np.round(1000 * (0.05 * np.sin(2 * np.pi * 25 * t) + 0.01 * np.sin(2 * np.pi * 88 * t))).astype(int)
for k in (25, 88, 300):
    exact = abs(np.fft.rfft(x)[k]) ** 2
    print(f"bin {k:>3} Hz: Goertzel {goertzel_power_int([int(v) for v in x], k, n):>16,}   FFT {exact:>18,.0f}")
```

The integer Goertzel agrees with the FFT to within about half a percent where there is a tone (the Q14 coefficient's rounding), and both are tiny where there isn't. For a few bins it's far cheaper than a full FFT: 4,096 multiply-adds per bin, against roughly $N \log_2 N \approx 50{,}000$ complex operations for the FFT. Past a dozen or so bins, use an FFT library (CMSIS-DSP's `arm_rfft_q15` on Arm, or the `microfft` crate in Rust), which also needs the window and scaling decisions above.

The firmware version in Rust is a direct translation:

```rust
/// |X_k|^2 of the samples, as in the Python version: Q14 coefficient, i64 state.
fn goertzel_power(samples: &[i16], coeff_q14: i64) -> i64 {
    let (mut s1, mut s2) = (0i64, 0i64);
    for &x in samples {
        let s = x as i64 + ((coeff_q14 * s1) >> 14) - s2;
        s2 = s1;
        s1 = s;
    }
    s1 * s1 + s2 * s2 - ((coeff_q14 * s1) >> 14) * s2
}

fn main() {
    // 2*cos(2*pi*k/N) in Q14 is computed once, on the laptop, and stored as a constant.
    // A 64-sample record with a tone exactly on bin 8: coeff = round(2*cos(2*pi*8/64) * 16384)
    let coeff: i64 = 23170;
    let tone: Vec<i16> = (0..64)
        .map(|i| (1000.0 * (2.0 * std::f64::consts::PI * 8.0 * i as f64 / 64.0).sin()).round() as i16)
        .collect();
    let silence = [0i16; 64];
    let p = goertzel_power(&tone, coeff);
    println!("tone on the bin: {p}  (ideal (1000 * 64 / 2)^2 = {})", (1000i64 * 64 / 2).pow(2));
    println!("silence: {}", goertzel_power(&silence, coeff));
}
```

(The `f64` in `main` only makes the test signal; the filter itself is integer-only.)

## From spectra to features

A model wants a few numbers, not 2,049 bins. Common spectral features:

- **Tone amplitudes at known frequencies** (in orders: 1×, 2×, 3× the shaft speed, the vane-pass frequency, bearing defect frequencies), taken as the largest bin within a couple of bins of the expected frequency, because the speed varies.
- **Band energies**: the sum of squared magnitudes over a band. By **Parseval's theorem** the total over all bins equals the energy in the time signal, so band energies divide the signal's RMS between frequency ranges.
- **Spectral centroid** (the "centre of mass" of the spectrum) and the **dominant frequency**.

For gestures, the useful split is "slow" (0.5 to 2.5 Hz: waves and circles) against "fast" (3 to 8 Hz: shakes): the same information as the zero-crossing count, measured more robustly.

## Worked case: the water-treatment pumps

A water utility monitors eight pumps. Each sensor sends a one-second capture every four hours, and a server keeps a row of features per capture in `vibration_trend.csv`. Two of the pumps were taken out of service during the 120 days: P05 for balancing and P06 for realignment. Which feature should have told the maintenance team what to do, and how early?

Imbalance pushes the rotor sideways once per revolution, so it raises the **1×** tone. Misalignment between motor and pump bends the coupling twice per revolution, so it raises **2×** (and often 3×). Compute both from the raw snapshots of those two pumps, early and late:

```python
import numpy as np
import pandas as pd

fs = 4096
snaps = pd.read_csv("data/vibration_snapshots.csv")
trend = pd.read_csv("data/vibration_trend.csv")

def order_amplitudes(mg, rpm):
    x = mg / 1000
    x = x - x.mean()
    w = np.hanning(len(x))
    amp = np.abs(np.fft.rfft(x * w)) * 2 / w.sum()
    df = fs / len(x)
    def near(f):
        k = int(round(f / df))
        return amp[k - 2 : k + 3].max()           # allow for the speed estimate being slightly off
    fr = rpm / 60
    rms = np.sqrt(np.mean(x ** 2))
    return rms, near(fr), near(2 * fr), near(3 * fr), near(6 * fr)

print(f"{'pump':<5}{'day':>4}  {'RMS g':>7} {'1x mg':>7} {'2x mg':>7} {'3x mg':>7} {'vane mg':>8}")
for pump in ["P05", "P06"]:
    for _, row in trend[(trend.pump == pump) & trend.snapshot.notna()].iterrows():
        mg = snaps[snaps.snapshot == row.snapshot].accel_mg.to_numpy()
        rms, a1, a2, a3, vane = order_amplitudes(mg, row.speed_rpm)
        print(f"{pump:<5}{row.day:>4}  {rms:7.4f} {a1 * 1000:7.1f} {a2 * 1000:7.1f} {a3 * 1000:7.1f} {vane * 1000:8.1f}")
```

The spectral features point straight at the cause: on P05 the 1× tone grows more than twentyfold while 2× doesn't move; on P06 the 2× and 3× tones grow while 1× barely changes. The overall RMS rises too, but it can't tell you *which* fault, and it is also what moves when the flow through the pump changes. That's why condition-monitoring systems trend order amplitudes, not just a level. (Bearing defects need one more trick, the envelope spectrum, in [Anomaly detection and predictive maintenance](/learn/edge-ai/anomaly-detection-and-predictive-maintenance).)

And the trend over time, from the stored features, shows how early it was visible:

```python
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
pumps = pd.read_csv("data/vibration_pumps.csv")
for pump, col in [("P05", "a1x_g"), ("P06", "a2x_g")]:
    t = trend[trend.pump == pump]
    baseline = t[t.day < 20][col]
    limit = baseline.mean() + 4 * baseline.std()
    daily = t.groupby("day")[col].median()
    first = daily[daily > limit].index.min()
    info = pumps.set_index("pump").loc[pump]
    print(f"{pump} ({info.fault}): {col} first above baseline mean + 4 sd on day {first}; "
          f"fault began day {int(info.onset_day)}, removed day {info.end_day}")
```

A simple limit on the right feature flags each problem within five days of its (simulated) start, and about two months before the pump was taken out. Choosing limits properly, without alarms that cry wolf, is the next lesson's subject.

## Common mistakes

- **Leaving the sensor's filter at its reset value** and polling it slowly. Read the register map; set the bandwidth below your Nyquist frequency, or sample faster and decimate.
- **Filtering after sampling to remove aliasing.** Once aliased, the vibration *is* a low-frequency signal; no digital filter can separate it. Anti-alias filtering happens before or inside the converter.
- **Decimating by dropping samples.** Keeping every 4th sample of a 100 Hz stream is the same mistake as polling at 25 Hz. Filter, then keep every 4th.
- **Integer EMAs with no fractional bits**, which stop short of the true value and behave differently rising and falling.
- **Q15 or Q14 biquad coefficients for a cut-off far below the sample rate**, which round to nothing or move the poles. Check the quantized filter's response with `freqz` before shipping.
- **Reading amplitudes off an unwindowed FFT** of a tone that isn't on a bin, or forgetting the window's gain correction.
- **Using zero-padding to "improve resolution".** Only a longer record does.
- **Features computed during a filter's start-up**, before its history is full.

## How it's done at work

Filters are designed on the laptop (`scipy.signal`, or MATLAB in many companies), quantized there, and checked there: the frequency response of the quantized filter, the worst-case accumulator, and a bit-exact comparison between the Python reference and the firmware on recorded data, exactly as the gesture model is checked in this phase. The coefficients are exported as constants, like the model in [Exporting a model to firmware](/learn/edge-ai/exporting-to-firmware). On Arm microcontrollers, teams use CMSIS-DSP's tested FIR, biquad and FFT functions rather than writing their own, but they still choose the format (Q15, Q31 or float), the scaling and the windowing. Reviewers ask: what does the sensor do between reads? Where is the anti-alias filter, and what is its attenuation at the first alias? What's the largest value each accumulator can hold? Does the device's output match the reference on a recorded file? And on the bench, someone puts the device on a shaker (or a phone speaker) and sweeps the frequency to see what gets through.

## Practice

:::exercise edge-alias-frequency Where will it appear?
Write `apparent_frequency(f, fs)`: the frequency in Hz (between 0 and `fs / 2`) at which a tone of frequency `f` appears after sampling at `fs`.

Then write `aliases_into(sources, fs, lo, hi)`. `sources` is a dict of name to frequency. Return a sorted list of the names whose frequency is **above** the Nyquist frequency (`fs / 2`) and whose apparent frequency lies in the band `lo <= apparent <= hi`: the vibrations that would land inside your signal band.

@@starter
def apparent_frequency(f, fs):
    pass

def aliases_into(sources, fs, lo, hi):
    pass

@@solution
def apparent_frequency(f, fs):
    f = f % fs
    return min(f, fs - f)

def aliases_into(sources, fs, lo, hi):
    return sorted(name for name, f in sources.items()
                  if f > fs / 2 and lo <= apparent_frequency(f, fs) <= hi)

@@tests
def test_screwdriver():
    """20 Hz sampled at 25 Hz appears at 5 Hz"""
    assert apparent_frequency(20, 25) == 5

def test_below_nyquist_unchanged():
    """A frequency below fs/2 is unchanged"""
    assert apparent_frequency(3, 25) == 3
    assert apparent_frequency(12.5, 25) == 12.5

def test_multiples():
    """Whole multiples of fs appear at 0 Hz; far frequencies fold several times"""
    assert apparent_frequency(100, 25) == 0
    assert apparent_frequency(50, 45) == 5
    assert abs(apparent_frequency(88.6, 25) - 11.4) < 1e-9

def test_aliases_into():
    """Only sources above Nyquist that land in the band"""
    sources = {"wave": 1.5, "screwdriver": 21.0, "fan": 30.0, "motor": 49.0, "mains": 50.0, "forklift": 37.0}
    # at 25 Hz: screwdriver -> 4, fan -> 5, motor -> 1, mains -> 0, forklift -> 12
    assert aliases_into(sources, 25, 0.5, 8) == ["fan", "motor", "screwdriver"]
    assert aliases_into(sources, 100, 0.5, 8) == []

@@hint
`f % fs` removes whole multiples of the sample rate; then a frequency above `fs / 2` folds back to `fs - f`.
:::

:::exercise edge-integer-ema An integer EMA without a dead band
Write a class `IntEma(shift, frac_bits)` for integer samples, with `update(x) -> int`:

- The state `acc` holds the filtered value scaled by `2**frac_bits`. The first sample sets `acc = x << frac_bits` exactly.
- Each later sample does `acc += ((x << frac_bits) - acc) >> shift`.
- `update` returns the filtered value rounded to the nearest integer: `(acc + (1 << (frac_bits - 1))) >> frac_bits`.

Use only integer operations. `frac_bits` is at least 1.

@@starter
class IntEma:
    def __init__(self, shift, frac_bits):
        pass

    def update(self, x):
        pass

@@solution
class IntEma:
    def __init__(self, shift, frac_bits):
        self.shift = shift
        self.frac_bits = frac_bits
        self.acc = None

    def update(self, x):
        if self.acc is None:
            self.acc = x << self.frac_bits
        else:
            self.acc += ((x << self.frac_bits) - self.acc) >> self.shift
        return (self.acc + (1 << (self.frac_bits - 1))) >> self.frac_bits

@@tests
def test_first_sample():
    """The first sample comes straight through"""
    assert IntEma(4, 8).update(-1234) == -1234

def test_reaches_target():
    """A step from 0 to 1000 settles at exactly 1000 (no dead band)"""
    f = IntEma(4, 8)
    f.update(0)
    out = [f.update(1000) for _ in range(300)]
    assert out[-1] == 1000

def test_falls_to_target():
    """And settles at exactly -1000 coming down"""
    f = IntEma(4, 8)
    f.update(1000)
    out = [f.update(-1000) for _ in range(400)]
    assert out[-1] == -1000

def test_trajectory():
    """Matches the reference step by step"""
    f = IntEma(2, 4)
    got = [f.update(x) for x in [0, 100, 100, 100, -50, -50]]
    assert got == [0, 25, 44, 58, 31, 11], got

def test_integers():
    """Returns ints"""
    f = IntEma(3, 6)
    assert all(type(f.update(x)) is int for x in [5, 7, 9])

@@hint
Store `acc = None` until the first sample. Python's `>>` floors like Rust's on signed integers, so this code is what the firmware does.
:::

:::exercise edge-fir-q15 A Q15 decimating FIR filter
Write `quantize_taps(taps)`: round each float tap to Q15 (`round(t * 32768)`, as Python ints), then add `32768 - sum` to the **middle** tap (index `len(taps) // 2`) so that the taps sum to exactly 32768.

Then write `fir_decimate(samples, q, factor)`: for every index `n` in `factor - 1, 2 * factor - 1, ...` (while `n < len(samples)`), compute `acc = sum(q[k] * samples[n - k])` over `k = 0 .. len(q) - 1`, treating samples before index 0 as 0, and output `(acc + 16384) >> 15`. Return the list of outputs.

@@starter
def quantize_taps(taps):
    pass

def fir_decimate(samples, q, factor):
    pass

@@solution
def quantize_taps(taps):
    q = [round(t * 32768) for t in taps]
    q[len(q) // 2] += 32768 - sum(q)
    return q

def fir_decimate(samples, q, factor):
    out = []
    for n in range(factor - 1, len(samples), factor):
        acc = 0
        for k, h in enumerate(q):
            if n - k >= 0:
                acc += h * samples[n - k]
        out.append((acc + 16384) >> 15)
    return out

@@tests
from scipy import signal

def test_taps_sum():
    """Taps are ints that sum to exactly 32768"""
    q = quantize_taps(signal.firwin(31, 10, fs=100))
    assert all(type(v) is int for v in q) and sum(q) == 32768 and len(q) == 31

def test_middle_adjusted():
    """Only the middle tap absorbs the rounding residue"""
    taps = [0.1, 0.2, 0.30001, 0.2, 0.1]
    q = quantize_taps(taps)
    assert q[0] == 3277 and q[1] == 6554 and q[3] == 6554 and q[4] == 3277 and sum(q) == 32768

def test_constant_passes():
    """A constant input settles to the same constant"""
    q = quantize_taps(signal.firwin(15, 10, fs=100))
    out = fir_decimate([5000] * 80, q, 4)
    assert out[-1] == 5000 and len(out) == 20

def test_impulse_and_phase():
    """An impulse gives back every 4th tap, starting with tap 3"""
    q = [100, 200, 300, 400, 500, 600, 700, 800]
    out = fir_decimate([32768] + [0] * 11, q, 4)
    assert out == [400, 800, 0]

def test_removes_alias():
    """A 21 Hz tone at 100 Hz is almost gone after a 31-tap 10 Hz filter"""
    import math
    q = quantize_taps(signal.firwin(31, 10, fs=100))
    x = [round(10000 * math.sin(2 * math.pi * 21 * n / 100)) for n in range(400)]
    out = fir_decimate(x, q, 4)
    assert max(abs(v) for v in out[10:]) < 50

@@hint
Loop `for n in range(factor - 1, len(samples), factor)` and inside it over `enumerate(q)`, skipping `n - k < 0`.
:::

:::exercise edge-pump-orders Order amplitudes, as the monitoring system computes them
The server computed `a1x_g`, `a2x_g` and `a3x_g` in `vibration_trend.csv` like this, from a snapshot of integer milli-g:

1. `x = mg / 1000`, then subtract its mean.
2. Multiply by a Hann window `w = np.hanning(len(x))`; amplitude spectrum `amp = abs(rfft(x * w)) * 2 / w.sum()`.
3. Bin spacing `df = fs / len(x)`. The amplitude "at" frequency `f` is the maximum of `amp` over bins `k - 2` to `k + 2` inclusive, where `k = round(f / df)`.
4. `fr = rpm / 60`; the features are the amplitudes at `fr`, `2 * fr` and `3 * fr`.

Write `orders(mg, rpm, fs=4096)` returning a tuple `(a1, a2, a3)` of floats, and `suspect(a1, a2)` returning `"misalignment"` if `a2 > a1`, else `"imbalance"` if `a1 > 0.05`, else `"ok"`. The tests check your numbers against the server's stored features on real snapshots.

@@starter
import numpy as np

def orders(mg, rpm, fs=4096):
    pass

def suspect(a1, a2):
    pass

@@solution
import numpy as np

def orders(mg, rpm, fs=4096):
    x = np.asarray(mg) / 1000
    x = x - x.mean()
    w = np.hanning(len(x))
    amp = np.abs(np.fft.rfft(x * w)) * 2 / w.sum()
    df = fs / len(x)

    def at(f):
        k = int(round(f / df))
        return float(amp[max(k - 2, 0) : k + 3].max())

    fr = rpm / 60
    return at(fr), at(2 * fr), at(3 * fr)

def suspect(a1, a2):
    if a2 > a1:
        return "misalignment"
    if a1 > 0.05:
        return "imbalance"
    return "ok"

@@tests
import pandas as pd

snaps = pd.read_csv("data/vibration_snapshots.csv")
trend = pd.read_csv("data/vibration_trend.csv")

def stored(sid):
    row = trend[trend.snapshot == sid].iloc[0]
    mg = snaps[snaps.snapshot == sid].accel_mg.to_numpy()
    return row, mg

def test_matches_server():
    """Matches the stored a1x, a2x and a3x on six snapshots"""
    for sid in [0, 7, 12, 14, 17, 20]:
        row, mg = stored(sid)
        a1, a2, a3 = orders(mg, row.speed_rpm)
        assert abs(a1 - row.a1x_g) < 2e-5 and abs(a2 - row.a2x_g) < 2e-5 and abs(a3 - row.a3x_g) < 2e-5, sid

def test_returns_floats():
    """Returns three floats"""
    row, mg = stored(0)
    result = orders(mg, row.speed_rpm)
    assert len(result) == 3 and all(isinstance(v, float) for v in result)

def test_diagnosis():
    """Imbalance on P05's last snapshot, misalignment on P06's, healthy early on"""
    for sid, want in [(14, "imbalance"), (17, "misalignment"), (0, "ok")]:
        row, mg = stored(sid)
        a1, a2, _ = orders(mg, row.speed_rpm)
        assert suspect(a1, a2) == want, (sid, a1, a2)

@@hint
Use `amp[max(k - 2, 0) : k + 3].max()` for the five bins around `k`, and convert to `float`.
:::

:::exercise edge-goertzel Goertzel in integers
Write `goertzel_power(samples, k, n)` for a list of integer samples: the squared magnitude of DFT bin `k` of the first `n` samples, using only integer arithmetic after computing the coefficient:

- `coeff = round(2 * cos(2 * pi * k / n) * 2**14)` (the only float operation)
- for each sample `x`: `s = x + ((coeff * s1) >> 14) - s2`, then `s2, s1 = s1, s` (starting with `s1 = s2 = 0`)
- return `s1 * s1 + s2 * s2 - ((coeff * s1) >> 14) * s2`

Then write `dominant_bin(samples, n, bins)`: the bin from the list `bins` with the largest Goertzel power (the first one on ties).

@@starter
import math

def goertzel_power(samples, k, n):
    pass

def dominant_bin(samples, n, bins):
    pass

@@solution
import math

def goertzel_power(samples, k, n):
    coeff = round(2 * math.cos(2 * math.pi * k / n) * (1 << 14))
    s1 = s2 = 0
    for x in samples[:n]:
        s = x + ((coeff * s1) >> 14) - s2
        s2, s1 = s1, s
    return s1 * s1 + s2 * s2 - ((coeff * s1) >> 14) * s2

def dominant_bin(samples, n, bins):
    best = bins[0]
    for k in bins[1:]:
        if goertzel_power(samples, k, n) > goertzel_power(samples, best, n):
            best = k
    return best

@@tests
import math
import numpy as np

def tone(k, n, amp=1000):
    return [round(amp * math.sin(2 * math.pi * k * i / n)) for i in range(n)]

def test_exact_reference():
    """Bit-exact with the reference on a fixed input"""
    x = [3, -7, 12, 0, 5, 9, -2, -11, 4, 6, 1, -3, 8, -5, 2, 7]
    assert goertzel_power(x, 3, 16) == 721      # |FFT|² is 739.85: the Q14 coefficient and floor shifts cost a little

def test_close_to_fft():
    """Within 1% of |FFT|^2 for a tone on the bin"""
    x = tone(8, 64)
    exact = abs(np.fft.fft(x)[8]) ** 2
    assert abs(goertzel_power(x, 8, 64) - exact) / exact < 0.01

def test_ints():
    """Integer result, and zero for silence"""
    assert goertzel_power([0] * 32, 5, 32) == 0
    assert type(goertzel_power(tone(3, 32), 3, 32)) is int

def test_dominant():
    """Finds the strongest of a few candidate bins"""
    x = [a + b for a, b in zip(tone(5, 128, 200), tone(20, 128, 900))]
    assert dominant_bin(x, 128, [5, 10, 20, 40]) == 20
    assert dominant_bin([0] * 128, 128, [7, 9]) == 7

@@hint
Python's `>>` floors, like Rust's on signed integers, so this matches the firmware exactly. Only `coeff` uses `math.cos`.
:::

:::quiz edge-spectra-check Quick check
? A vibration sensor on a fan reads 30 times a second, and the fan blade passes at 28 Hz. What does the logged data show?
- [ ] Nothing: 28 Hz is above the Nyquist frequency, so it's filtered out
- [x] A 2 Hz oscillation, unless the sensor's own low-pass filter removed the 28 Hz before sampling
- [ ] A 28 Hz oscillation at reduced amplitude
> Frequencies above Nyquist fold back: |28 − 30| = 2 Hz. Sampling never removes them; only a filter before the converter does.

? Your wrist band polls the accelerometer at 25 Hz with its low-pass filter at the reset value. Which fix actually removes the aliased screwdriver vibration?
- [ ] A moving average over the last 4 samples in firmware
- [ ] Retraining the model with screwdriver data labelled idle
- [x] Setting the sensor's DLPF to 10 Hz, or reading at 100 Hz and filtering and decimating in firmware
> After 25 Hz sampling the vibration *is* a 4 or 5 Hz signal. Retraining would teach the model to ignore real shakes too.

? A biquad low-pass works at Q14 when designed for 10 Hz at 100 Hz, but outputs only zeros when designed for 1 Hz at 1 kHz. Why?
- [ ] Biquads can't be low-pass filters at 1 kHz
- [x] Its feed-forward coefficients are about 10⁻⁵, which round to 0 at Q14
- [ ] The accumulator overflows
> A cut-off far below the sample rate needs more coefficient precision: use Q30 with a 64-bit accumulator, or decimate first.

? You need the amplitude of a 24.7 Hz tone from a one-second, 4,096-sample record. What do you do?
- [ ] Zero-pad to 65,536 samples to get 0.06 Hz resolution, then read the bin
- [x] Apply a Hann window, correct by the window's sum, and take the largest bin near 24.7 Hz
- [ ] Read bin 25 of the unwindowed FFT
> Without a window, the tone leaks and its skirt can hide smaller tones; zero-padding interpolates but adds no information.

? The pump monitor's overall RMS has risen 30%. The 1× and 2× tones haven't changed. What's the most likely explanation?
- [ ] Imbalance
- [ ] Misalignment
- [x] Something not tied to running speed: a change in flow or load, a sensor re-mount, or broadband noise from a developing bearing defect, so look at the spectrum and the envelope before calling it a fault
> Order features tell you which mechanical fault; a level change alone could be many things, including no fault at all.
:::

## What's next

You can now get clean samples, filter them in integers and read a spectrum. [Sensor data, windows and features](/learn/edge-ai/sensor-data-and-features) turns the gesture stream into windows and integer features for a classifier, and [Anomaly detection and predictive maintenance](/learn/edge-ai/anomaly-detection-and-predictive-maintenance) uses the pump spectra to find faults before they become failures.
