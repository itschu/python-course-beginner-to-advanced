---
title: "Quantization: from float32 to int8"
summary: Represent weights and activations as 8-bit integers with a scale, do a whole layer in integer arithmetic, fold the scaler into the input, and measure what accuracy it costs. Then the production details - multiplier-and-shift requantization as in CMSIS-NN and TFLite Micro, per-channel scales, activation outliers and quantization-aware training.
minutes: 65
kind: lesson
---

Your trained network stores every weight as a 64-bit float in scikit-learn (32-bit in PyTorch). **Quantization** replaces each one with an 8-bit integer plus one shared **scale** per tensor. The model gets 4 to 8 times smaller, and every multiply becomes a fast integer multiply, which matters enormously on a chip like the RP2040 with no floating-point unit.

## Symmetric quantization

Choose a scale so the largest weight maps to 127:

$$
s = \frac{\max |w|}{127}, \qquad q = \text{round}\left(\frac{w}{s}\right) \in [-127, 127], \qquad w \approx q \times s
$$

```python
import numpy as np

w = np.array([0.823, -0.314, 0.052, -1.27, 0.661, 0.0009])
scale = np.abs(w).max() / 127
q = np.round(w / scale).astype(np.int8)
restored = q * scale

print("scale", scale)
print("int8 ", q)
print("error", np.round(restored - w, 4))
print("max error", np.abs(restored - w).max(), "<= scale / 2 =", scale / 2)
```

Each weight is off by at most half a step ($s/2$). Small weights lose the most relative precision: `0.0009` became `0`. That's usually fine, because a tiny weight barely affects the output anyway.

There's also **asymmetric** (affine) quantization, $w \approx s (q - z)$ with a **zero point** $z$, which uses the full range when values are mostly positive (like ReLU outputs). TensorFlow Lite uses symmetric int8 for weights and asymmetric int8 for activations. We'll keep everything symmetric, and since ReLU outputs are never negative, they use the range 0 to 127.

## A dense layer in integers

A dense layer computes $y_k = b_k + \sum_j W_{kj} x_j$. If inputs have scale $s_x$ and weights have scale $s_w$, then

$$
y_k \approx s_x s_w \underbrace{\Big( \frac{b_k}{s_x s_w} + \sum_j q^W_{kj}\, q^x_j \Big)}_{\text{an integer: } acc_k}
$$

So the device computes the **accumulator** `acc` entirely in integers (int8 × int8 products summed in an `i32`), with the bias pre-quantized to the scale $s_x s_w$ as an `i32`. The real value is `acc × s_x × s_w`.

Before the next layer, the output must become int8 again with its own scale $s_y$ (chosen by looking at the range of activations on training data, called **calibration**): $q^y = \text{round}(acc \times \frac{s_x s_w}{s_y})$. The ratio $M = s_x s_w / s_y$ is a float, which we don't want on the device. Store it as a **fixed-point multiplier** instead: $m = \text{round}(M \times 2^{24})$, and compute

```text
q_y = (acc × m + 2^23) >> 24          // + 2^23 rounds to nearest; >> 24 divides by 2^24
```

with a 64-bit intermediate. This course uses one fixed shift of 24 because it's simple to read and precise enough for this model. Production runtimes use the same idea with one refinement, a multiplier normalised to 31 bits with its own shift, covered after the full model below.

## Folding the scaler into the input

The model was trained on **standardised** features, $z = (f - \mu) / \sigma$. On the device, we standardise and quantize in one integer step, with a fixed-point multiplier per feature:

$$
q^x_j = \text{clamp}\Big(\big((f_j - \mu_j) \cdot m_j + 2^{23}\big) \gg 24,\ -127,\ 127\Big), \qquad m_j = \text{round}\Big(\frac{2^{24}}{\sigma_j\, s_x}\Big)
$$

where $\mu_j$ is rounded to an integer (the features are integers anyway).

## The whole quantized model

This cell trains the network from [Training a tiny model](/learn/edge-ai/training-a-tiny-model), quantizes it, and runs integer-only inference, written exactly as the Rust firmware will do it, so it serves as the **reference implementation**:

```python
import math
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler

N, SHIFT = 40, 24
ROUND = 1 << (SHIFT - 1)

def features(counts):
    out = []
    for axis in range(3):
        x = [int(v) for v in counts[:, axis]]
        s, sq = sum(x), sum(v * v for v in x)
        out.append(math.isqrt(N * sq - s * s))
    for axis in range(2):
        x = [int(v) for v in counts[:, axis]]
        s = sum(x)
        d = [N * v - s for v in x]
        out.append(sum(1 for a, b in zip(d, d[1:]) if a * b < 0))
    return out

df = pd.read_csv("data/gestures.csv")
windows = [w for _, w in df.groupby("window")]
X = np.array([features(np.round(w[["ax", "ay", "az"]].to_numpy() * 16384).astype(int)) for w in windows])
y = np.array([w.gesture.iloc[0] for w in windows])
X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.25, random_state=0, stratify=y)

scaler = StandardScaler().fit(X_train)
mlp = MLPClassifier(hidden_layer_sizes=(8,), max_iter=4000, random_state=1).fit(scaler.transform(X_train), y_train)
W1, b1 = mlp.coefs_[0].T, mlp.intercepts_[0]          # (8, 5), (8,)
W2, b2 = mlp.coefs_[1].T, mlp.intercepts_[1]          # (4, 8), (4,)

# --- calibrate scales on the training data ---
Z = scaler.transform(X_train)
s_x = np.abs(Z).max() / 127
s_w1 = np.abs(W1).max() / 127
s_h = np.maximum(0, Z @ W1.T + b1).max() / 127
s_w2 = np.abs(W2).max() / 127

# --- quantize ---
mean_q = np.round(scaler.mean_).astype(int)
in_mult = np.round((1 << SHIFT) / (scaler.scale_ * s_x)).astype(int)
w1_q, b1_q = np.round(W1 / s_w1).astype(int), np.round(b1 / (s_x * s_w1)).astype(int)
w2_q, b2_q = np.round(W2 / s_w2).astype(int), np.round(b2 / (s_h * s_w2)).astype(int)
h_mult = int(round((1 << SHIFT) * s_x * s_w1 / s_h))

def clamp(v, lo, hi):
    return max(lo, min(hi, v))

def predict_int(f):
    """Integer-only inference: the reference for the Rust version."""
    xq = [clamp(((int(f[j]) - int(mean_q[j])) * int(in_mult[j]) + ROUND) >> SHIFT, -127, 127) for j in range(5)]
    h = []
    for k in range(8):
        acc = int(b1_q[k]) + sum(int(w1_q[k, j]) * xq[j] for j in range(5))
        h.append(clamp((max(acc, 0) * h_mult + ROUND) >> SHIFT, 0, 127))      # ReLU + requantize
    logits = [int(b2_q[c]) + sum(int(w2_q[c, k]) * h[k] for k in range(8)) for c in range(4)]
    return logits.index(max(logits))                                          # argmax: no softmax needed

float_pred = mlp.predict(scaler.transform(X_test))
int_pred = np.array([mlp.classes_[predict_int(f)] for f in X_test])
print(f"float model accuracy: {(float_pred == y_test).mean():.3f}")
print(f"int8 model accuracy:  {(int_pred == y_test).mean():.3f}")
print(f"agreement:            {(int_pred == float_pred).mean():.3f}")
print("weights layer 1 (int8):\n", w1_q)
print("hidden multiplier", h_mult, "≈", round(h_mult / (1 << SHIFT), 6))
```

Two details make the integer version simple:

- The **softmax** isn't needed to pick a class: it never changes which logit is largest. If you need a confidence measure, compare the gap between the top two logits (what the smoother in [Deploying on a microcontroller](/learn/edge-ai/deploying-on-a-microcontroller) does), or dequantize all the logits and run softmax over all of them: its denominator needs every logit, so there's no softmax "of the winner" alone.
- **ReLU** before requantization is just `max(acc, 0)`.

Quantization usually costs a little accuracy. Here, one test window out of 60 flips. If the drop were larger, there are three standard fixes, each covered below: per-channel scales, better calibration of activations, and quantization-aware training.

## Multiplier and shift: how CMSIS-NN and TFLite Micro requantize

A fixed Q24 multiplier has a weakness: its precision depends on the size of $M$. $M = 0.5$ becomes $2^{23}$, with 24 significant bits, but a small $M$ such as $10^{-6}$ becomes 17: only about four significant bits, so the rescaling is off by more than 1%. Requantization factors span many orders of magnitude in real networks (they depend on each layer's scales), so production runtimes **normalise** the multiplier. TensorFlow Lite's `QuantizeMultiplier` writes $M = q \times 2^{\text{shift}}$ with $0.5 \le q < 1$ (that's `frexp`), stores $q$ as a 31-bit integer $m = \text{round}(q \times 2^{31})$ and keeps the shift separately. CMSIS-NN's `arm_nn_requantize` takes exactly that pair, per tensor or per channel, and computes $\text{acc} \times m \times 2^{\text{shift} - 31}$ in two rounded steps: a "doubling high multiply" (the top 32 bits of $2 \times \text{acc} \times m$, rounded) and a rounding right shift by $-\text{shift}$ (ties away from zero) when the shift is negative.

```python
import math

def quantize_multiplier(real):
    """(m, shift) with real = m * 2**(shift - 31) and 2**30 <= m < 2**31, as TFLite's QuantizeMultiplier."""
    q, shift = math.frexp(real)                     # real = q * 2**shift, 0.5 <= q < 1
    m = round(q * (1 << 31))
    if m == 1 << 31:                                # q rounded up to 1.0
        m, shift = m // 2, shift + 1
    return m, shift

def requantize(acc, m, shift):
    """CMSIS-NN's arm_nn_requantize (its default build), on Python ints."""
    x = (acc * (1 << max(shift, 0)) * m + (1 << 30)) >> 31   # doubling high multiply, rounded
    right = max(-shift, 0)
    if right:                                                 # rounding divide by 2**right, ties away from 0
        mask = (1 << right) - 1
        remainder, x = x & mask, x >> right
        x += remainder > (mask >> 1) + (x < 0)
    return x

for real in (0.5, 0.0123, 3e-4, 1e-6):
    m, shift = quantize_multiplier(real)
    q24 = round(real * (1 << 24))
    err31 = abs(m * 2.0 ** (shift - 31) - real) / real
    err24 = abs(q24 / (1 << 24) - real) / real
    print(f"M = {real:<7}: (m, shift) = ({m}, {shift:>3}), error {err31:.1e} | Q24 m = {q24:>8}, error {err24:.1e}")

acc = 123_456
for real in (0.0123, 1e-6):
    m, shift = quantize_multiplier(real)
    print(f"requantize({acc}, M = {real}): {requantize(acc, m, shift)}  (exact {acc * real:.4f})")
```

The normalised multiplier keeps the relative error below $10^{-9}$ whatever the size of $M$; Q24's error grows past 1% for the smallest factor. For this lesson's gesture model the factors are moderate and Q24 is exact enough, which is why the rest of the phase keeps it. If you need outputs that match TensorFlow Lite Micro or CMSIS-NN bit for bit (for example, to check a converted model against your own reference), use their representation and their rounding exactly: [Convolutions and keyword spotting](/learn/edge-ai/convolutions-and-keyword-spotting) does.

## Per-channel scales

One scale for a whole weight matrix is set by its single largest weight. A hidden unit whose weights are all small then uses only a few of the 255 int8 levels, and loses relative precision. **Per-channel** quantization gives each output unit (each row of $W$, each output channel of a convolution) its own scale. The bias of unit $k$ is quantized to $s_x s_{w,k}$, and each unit gets its own requantization factor; nothing else changes. Look at how many levels each row of a weight matrix uses:

```python
import numpy as np

rng = np.random.default_rng(7)
W = rng.normal(0, 1, (6, 5)) * np.array([[2.0], [1.0], [0.5], [0.2], [0.1], [0.05]])   # rows of very different size

def max_abs_level(q):
    return np.abs(q).max(axis=1)

per_tensor = np.round(W / (np.abs(W).max() / 127))
scales = np.abs(W).max(axis=1, keepdims=True) / 127
per_channel = np.round(W / scales)
err_tensor = np.abs(per_tensor * np.abs(W).max() / 127 - W).max(axis=1) / np.abs(W).max(axis=1)
err_channel = np.abs(per_channel * scales - W).max(axis=1) / np.abs(W).max(axis=1)
for k in range(6):
    print(f"row {k}: largest |w| {np.abs(W[k]).max():.3f} | per-tensor uses levels up to {int(max_abs_level(per_tensor)[k]):>3}, "
          f"worst error {err_tensor[k]:6.1%} | per-channel up to {int(max_abs_level(per_channel)[k])}, worst error {err_channel[k]:.1%}")
```

With one scale, the smallest row uses only 9 levels and its worst weight is off by 4.5% of the row's largest weight; per channel, every row uses all 127 levels and stays within 0.4%. TensorFlow Lite quantizes convolution weights per channel by default, and CMSIS-NN's convolution kernels take per-channel multipliers and shifts.

## Activation outliers and calibration

Activations are calibrated on data, and the maximum is a fragile statistic: one unusual window (a knock, a clipped sample) can set the scale for every other input, leaving the typical activations with few levels. The usual remedy is to calibrate on a **percentile** (say the 99.9th) or to minimise the quantization error over a calibration set, and let the rare outliers clip at 127:

```python
import numpy as np

rng = np.random.default_rng(1)
activations = np.abs(rng.normal(0, 1, 10_000))
activations[17] = 40.0                                   # one outlier in the calibration data

for name, top in [("max", activations.max()), ("99.9th percentile", np.percentile(activations, 99.9))]:
    scale = top / 127
    q = np.clip(np.round(activations / scale), 0, 127)
    typical = activations < 2
    err = np.abs(q * scale - activations)[typical].mean()
    print(f"calibrate on the {name:<18}: scale {scale:.4f}, typical values use levels up to {int(q[typical].max()):>3}, "
          f"mean error on them {err:.4f}")
```

Calibrated on the maximum, the outlier squeezes all typical activations into the bottom few levels. On the percentile, they use levels up to 74, their mean error falls more than tenfold, and only the outlier (and a few values near it) clip. The calibration set must also be **representative**: if it has no shakes, the shake activations will clip in the field.

## Quantization-aware training

When post-training quantization costs too much accuracy, **quantization-aware training** (QAT) trains the network with the rounding in the loop. In the forward pass every weight (and activation) goes through a *fake quantizer*, $\hat{w} = s \cdot \text{clamp}(\text{round}(w/s), -127, 127)$, so the loss sees the quantized network. Rounding has a zero gradient almost everywhere, so the backward pass treats the fake quantizer as the identity inside the clamp range (the **straight-through estimator**), and the float weights keep learning. The network learns weights that sit well on the int8 grid. TensorFlow's Model Optimization Toolkit and PyTorch's quantization tools provide it; it's usually applied as a short fine-tuning run on an already-trained model, and it rarely matters for a network as small and tolerant as the gesture model.

## Practice

:::exercise tinyml-quantize-symmetric Symmetric quantization
Write `quantize(values)` returning `(q, scale)`: `scale = max(|v|) / 127` and `q` a list of Python ints, `round(v / scale)` clamped to [-127, 127]. If every value is 0, use `scale = 1.0`.

Then write `dequantize(q, scale)` returning a list of floats, and `max_error(values)` returning the largest absolute difference between the values and their quantize/dequantize round trip.

@@starter
def quantize(values):
    pass

def dequantize(q, scale):
    pass

def max_error(values):
    pass

@@solution
def quantize(values):
    largest = max(abs(v) for v in values)
    scale = largest / 127 if largest > 0 else 1.0
    q = [max(-127, min(127, round(v / scale))) for v in values]
    return q, scale

def dequantize(q, scale):
    return [v * scale for v in q]

def max_error(values):
    q, scale = quantize(values)
    return max(abs(a - b) for a, b in zip(values, dequantize(q, scale)))

@@tests
def test_largest_maps_to_127():
    """The largest magnitude maps to ±127"""
    q, scale = quantize([0.5, -2.0, 1.0])
    assert q == [32, -127, 64] and abs(scale - 2.0 / 127) < 1e-12

def test_ints():
    """Returns plain ints"""
    q, _ = quantize([0.1, 0.2])
    assert all(type(v) is int for v in q)

def test_zeros():
    """All zeros don't divide by zero"""
    assert quantize([0.0, 0.0]) == ([0, 0], 1.0)

def test_error_bound():
    """The error is at most half a step"""
    values = [0.82, -0.31, 0.05, -1.27, 0.66, 0.0009]
    _, scale = quantize(values)
    assert max_error(values) <= scale / 2 + 1e-12

@@hint
`round(v / scale)` then clamp with `max(-127, min(127, ...))`.
:::

:::exercise tinyml-requantize Fixed-point requantization
Write:

- `quantize_multiplier(real, shift=24)`: `round(real × 2**shift)`, as an int
- `requantize(acc, multiplier, shift=24, lo=-127, hi=127)`: `(acc × multiplier + 2**(shift − 1)) >> shift`, clamped to `[lo, hi]`
- `dense_int(xq, wq, bq)`: the int accumulators of a dense layer: for each output `k`, `bq[k] + Σ_j wq[k][j] × xq[j]` (lists of ints in, list of ints out)

@@starter
def quantize_multiplier(real, shift=24):
    pass

def requantize(acc, multiplier, shift=24, lo=-127, hi=127):
    pass

def dense_int(xq, wq, bq):
    pass

@@solution
def quantize_multiplier(real, shift=24):
    return round(real * (1 << shift))

def requantize(acc, multiplier, shift=24, lo=-127, hi=127):
    value = (acc * multiplier + (1 << (shift - 1))) >> shift
    return max(lo, min(hi, value))

def dense_int(xq, wq, bq):
    return [b + sum(w * x for w, x in zip(row, xq)) for row, b in zip(wq, bq)]

@@tests
def test_multiplier():
    """0.5 is 2**23 in Q24"""
    assert quantize_multiplier(0.5) == 1 << 23
    assert quantize_multiplier(0.001) == 16777

def test_requantize_rounds():
    """Rounds to nearest"""
    half = quantize_multiplier(0.5)
    assert requantize(10, half) == 5
    assert requantize(11, half) == 6       # 5.5 rounds up
    assert requantize(-11, half) == -5     # -5.5 rounds up (toward +infinity) too

def test_requantize_clamps():
    """Clamps to the int8 range (or a custom one)"""
    assert requantize(10_000, quantize_multiplier(1.0)) == 127
    assert requantize(-3, quantize_multiplier(1.0), lo=0) == 0

def test_dense():
    """Integer dense layer"""
    assert dense_int([1, -2, 3], [[10, 20, 30], [-1, 0, 1]], [100, -5]) == [100 + 10 - 40 + 90, -5 - 1 + 3]

@@hint
Python's `>>` on negative numbers rounds toward negative infinity, exactly like Rust's `>>` on signed integers. Adding `2**(shift - 1)` first turns that into round-to-nearest.
:::

:::exercise tinyml-requantize-q31 Multiplier and shift, as CMSIS-NN does it
Write `quantize_multiplier(real)` for a positive float: use `math.frexp(real)` to get `q, shift` with `real = q * 2**shift`; then `m = round(q * 2**31)`; if `m == 2**31`, halve `m` and add 1 to `shift`. Return `(m, shift)`.

Then write `requantize(acc, m, shift)` exactly as CMSIS-NN's default build does, on Python ints:

1. `x = acc * 2**max(shift, 0)`
2. `x = (x * m + 2**30) >> 31` (the rounded "doubling high multiply")
3. if `shift < 0`, divide by `2**(-shift)` rounding to nearest with ties **away from zero**: with `e = -shift`, `mask = 2**e - 1`, `remainder = x & mask`, `x = x >> e`, `threshold = (mask >> 1) + (1 if x < 0 else 0)`, and add 1 to `x` if `remainder > threshold`.

@@starter
import math

def quantize_multiplier(real):
    pass

def requantize(acc, m, shift):
    pass

@@solution
import math

def quantize_multiplier(real):
    q, shift = math.frexp(real)
    m = round(q * (1 << 31))
    if m == 1 << 31:
        m, shift = m // 2, shift + 1
    return m, shift

def requantize(acc, m, shift):
    x = acc * (1 << max(shift, 0))
    x = (x * m + (1 << 30)) >> 31
    if shift < 0:
        e = -shift
        mask = (1 << e) - 1
        remainder, x = x & mask, x >> e
        threshold = (mask >> 1) + (1 if x < 0 else 0)
        if remainder > threshold:
            x += 1
    return x

@@tests
def test_multiplier():
    """Normalised to [2**30, 2**31), with the right shift"""
    assert quantize_multiplier(0.5) == (1 << 30, 0)
    assert quantize_multiplier(0.0123) == (1690499128, -6)
    assert quantize_multiplier(1.75) == (1879048192, 1)
    m, shift = quantize_multiplier(2e-6)
    assert 1 << 30 <= m < 1 << 31 and abs(m * 2.0 ** (shift - 31) - 2e-6) < 1e-15

def test_rounds_up_to_one():
    """A q that rounds to 2**31 is renormalised"""
    m, shift = quantize_multiplier(1 - 2**-40)
    assert (m, shift) == (1 << 30, 1)

def test_requantize_values():
    """Matches CMSIS-NN on several accumulators"""
    m, s = quantize_multiplier(0.0123)
    assert [requantize(a, m, s) for a in (123456, -123456, 0, 40, 41)] == [1519, -1519, 0, 0, 1]

def test_ties_away_from_zero():
    """The final shift rounds ties away from zero"""
    m, s = quantize_multiplier(0.25)       # (2**30, -1): halves after the doubling high multiply
    assert [requantize(a, m, s) for a in (2, 6, -2, -6)] == [1, 2, -1, -2]

def test_left_shift():
    """Factors above 1 shift left first"""
    m, s = quantize_multiplier(1.75)
    assert requantize(100, m, s) == 175

@@hint
`math.frexp(0.0123)` gives `(0.7872, -6)`. In Python, `x & mask` and `x >> e` behave on negative numbers exactly like C's on two's-complement `int32`.
:::

:::exercise tinyml-per-channel Per-channel weight scales
Write `quantize_per_channel(W)` for a weight matrix given as a list of rows (one row per output unit). Each row gets its own scale `max(|w|) / 127` (1.0 for an all-zero row), and its weights become `round(w / scale)`, clamped to [-127, 127], as ints. Return `(q_rows, scales)`.

Then write `bias_and_multipliers(bias, scales, s_x, s_y)`: for each output unit `k`, the int32 bias `round(bias[k] / (s_x * scales[k]))` and the requantization factor `s_x * scales[k] / s_y` (a float). Return `(bias_q, factors)`.

@@starter
def quantize_per_channel(W):
    pass

def bias_and_multipliers(bias, scales, s_x, s_y):
    pass

@@solution
def quantize_per_channel(W):
    q_rows, scales = [], []
    for row in W:
        largest = max(abs(w) for w in row)
        scale = largest / 127 if largest > 0 else 1.0
        q_rows.append([max(-127, min(127, round(w / scale))) for w in row])
        scales.append(scale)
    return q_rows, scales

def bias_and_multipliers(bias, scales, s_x, s_y):
    bias_q = [round(b / (s_x * s)) for b, s in zip(bias, scales)]
    factors = [s_x * s / s_y for s in scales]
    return bias_q, factors

@@tests
def test_each_row_full_range():
    """Every row's largest weight maps to 127"""
    q, scales = quantize_per_channel([[2.0, -1.0, 0.5], [0.02, -0.01, 0.005]])
    assert q == [[127, -64, 32], [127, -64, 32]]
    assert abs(scales[0] - 2 / 127) < 1e-12 and abs(scales[1] - 0.02 / 127) < 1e-12

def test_zero_row():
    """An all-zero row doesn't divide by zero"""
    q, scales = quantize_per_channel([[0.0, 0.0], [1.0, -1.0]])
    assert q[0] == [0, 0] and scales[0] == 1.0 and q[1] == [127, -127]

def test_ints():
    """Quantized weights are plain ints"""
    q, _ = quantize_per_channel([[0.3, -0.7, 0.11]])
    assert all(type(v) is int for v in q[0])

def test_bias_and_factors():
    """Each unit's bias and factor use its own scale"""
    _, scales = quantize_per_channel([[1.27, 0.0], [0.127, 0.0]])
    bias_q, factors = bias_and_multipliers([0.5, 0.5], scales, s_x=0.02, s_y=0.1)
    assert bias_q == [2500, 25000]
    assert abs(factors[0] - 0.002) < 1e-12 and abs(factors[1] - 0.0002) < 1e-12
:::

:::quiz tinyml-quant-check Quick check
? With symmetric int8 quantization and scale s, what's the largest rounding error for one weight?
- [ ] s
- [x] s / 2
- [ ] 1 / 127
> Rounding to the nearest step is off by at most half a step.

? Why is the bias quantized to the scale s_x × s_w as an int32?
- [x] So it can be added directly to the int32 accumulator of int8 × int8 products
- [ ] Biases are always large
- [ ] int8 can't be negative
> The accumulator's scale is s_x × s_w.

? Why don't we need softmax to classify on the device?
- [ ] Softmax is too slow to exist
- [x] Softmax never changes which output is largest, so argmax of the logits gives the same class
- [ ] The int8 logits are already probabilities
> Softmax is monotonic.

? A layer's requantization factor is 0.000002. Why do CMSIS-NN and TFLite Micro store it as a 31-bit multiplier with a separate shift, rather than as round(M × 2²⁴)?
- [ ] Because 2²⁴ overflows an int32
- [x] Q24 would store it as 34, a six-bit number; a normalised multiplier keeps 31 bits of precision for any size of factor
- [ ] Because shifts are faster than multiplies
> 0.000002 × 2²⁴ ≈ 33.6, which rounds to 34: an error of about 1%. frexp-style normalisation avoids that.

? Accuracy drops a lot after quantization. Which are reasonable fixes? (choose all that apply)
- [x] Per-channel scales
- [x] Calibrating with a percentile instead of the maximum
- [x] Quantization-aware training
- [ ] Removing the bias
> All three are standard; TFLite supports each of them.
:::
