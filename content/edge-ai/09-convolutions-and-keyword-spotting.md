---
title: Convolutions and keyword spotting
summary: Build a tiny keyword spotter end to end. 1-D and depthwise-separable convolutions, receptive fields, log-mel and MFCC features, a small network trained in the browser, int8 convolution with per-channel scales and CMSIS-NN-style requantization, false activations per hour, memory and latency budgets, streaming inference, and where CMSIS-NN and TensorFlow Lite Micro fit.
minutes: 100
kind: lesson
language: rust
---

A company that makes fittings for assisted-living flats wants a light switch that responds to "on" and "off". Residents with limited mobility shouldn't have to find the switch, and the flats must stay private: no audio may leave the room, and the switch runs from a battery that's changed once a year. So the whole recogniser has to live on a microcontroller, listen all the time, and spend almost nothing doing it.

Two requirements dominate the design review. The switch must respond to the words, from any resident, in a room with a television on. And it must **almost never switch the light by itself**: a light that turns on at 3 a.m. because someone on the radio said "honest" gets the product returned. The second requirement is measured in **false activations per hour**, and you'll see that a model with excellent test accuracy can fail it badly.

The gesture model in this phase works on five hand-designed features. Audio doesn't suit that approach: the useful patterns are shapes in time and frequency, they can start anywhere in the window, and nobody can write down a short list of numbers that captures "the word *off*". **Convolutional networks** learn those patterns from the raw time-frequency picture, and they are the standard architecture for keyword spotting on microcontrollers (the "Hello Edge" study by Zhang and colleagues, 2017, compared several on Arm Cortex-M chips; its depthwise-separable CNN is the design used here, much shrunk).

This lesson builds the whole thing: features from audio, a small convolutional network trained in your browser, int8 quantization with per-channel scales, the integer convolution in Rust, and the budgets that decide whether it fits. The audio is synthetic (generated speech-like sounds, described below), so every number can be computed here; the techniques are the same for recorded speech, such as Google's Speech Commands dataset.

## Convolution in one dimension

A 1-D convolution slides a small **kernel** along time. With an input of $T$ time steps and $C_{in}$ channels, and $C_{out}$ kernels of width $K$, the output at time $t$ and channel $o$ is

$$
y_{t,o} = b_o + \sum_{k=0}^{K-1} \sum_{c=0}^{C_{in}-1} w_{o,k,c}\; x_{t \cdot s + k,\, c}
$$

where $s$ is the **stride** (how far the kernel moves each step). "Valid" padding gives $T_{out} = \lfloor (T - K) / s \rfloor + 1$ outputs. The same weights are used at every position, which is the point: a pattern learned at the start of the window is recognised at the end too, and the layer has $K \cdot C_{in} \cdot C_{out} + C_{out}$ parameters however long the input is.

```python
import numpy as np

def conv1d(x, w, b, stride=1):
    """x: (T, C_in); w: (C_out, K, C_in); b: (C_out,). Valid padding."""
    c_out, k, _ = w.shape
    t_out = (len(x) - k) // stride + 1
    y = np.empty((t_out, c_out))
    for t in range(t_out):
        window = x[t * stride : t * stride + k]          # (K, C_in)
        y[t] = b + np.einsum("okc,kc->o", w, window)
    return y

x = np.zeros((12, 2))
x[5:8, 0] = [1, 2, 1]                                    # a small bump on channel 0
w = np.zeros((1, 3, 2))
w[0, :, 0] = [1, 2, 1]                                   # a kernel shaped like the bump
print("stride 1:", conv1d(x, w, np.zeros(1))[:, 0])
print("stride 2:", conv1d(x, w, np.zeros(1), stride=2)[:, 0])
x_shift = np.roll(x, 3, axis=0)
print("bump 3 steps later:", conv1d(x_shift, w, np.zeros(1))[:, 0])
```

The output peaks where the input matches the kernel, and moves when the bump moves: a convolution detects a pattern *wherever it occurs*. Stride 2 halves the output length (and the work of every later layer) at the cost of coarser timing.

Two numbers describe a convolutional layer's cost:

- **parameters** $= K\, C_{in}\, C_{out} + C_{out}$, stored in flash;
- **multiply-accumulates** $= T_{out}\, K\, C_{in}\, C_{out}$, which set the time and energy per inference.

And one describes what it can see: the **receptive field**, the number of input steps that affect one output. Each layer adds $(K - 1)$ times the product of the strides before it. A stack of three width-3 layers with stride 1 sees 7 steps; make the first one stride 2 and the next two see further: 3, then 3 + 2 × 2 = 7, then 11. In audio with 20 ms between frames, a receptive field of 11 frames is 220 ms, about one syllable.

## Depthwise-separable convolutions

A standard convolution mixes time and channels in one step, and its cost grows with $C_{in} \times C_{out}$. A **depthwise-separable** convolution (the building block of MobileNet) splits it in two:

1. **depthwise**: one kernel of width $K$ per input channel, each looking only at its own channel ($K \cdot C$ weights);
2. **pointwise**: a width-1 convolution that mixes channels at each time step ($C_{in} \cdot C_{out}$ weights).

```python
import numpy as np

def costs(t_out, k, c_in, c_out):
    standard = (k * c_in * c_out, t_out * k * c_in * c_out)
    separable = (k * c_in + c_in * c_out, t_out * (k * c_in + c_in * c_out))
    return standard, separable

for k, c_in, c_out in [(3, 16, 24), (3, 64, 64), (9, 64, 64)]:
    (p_std, m_std), (p_sep, m_sep) = costs(25, k, c_in, c_out)
    print(f"K={k}, {c_in}->{c_out}: standard {p_std:>6,} weights {m_std:>8,} MACs | "
          f"separable {p_sep:>5,} weights {m_sep:>7,} MACs ({m_sep / m_std:.0%})")

# a separable layer is a standard one whose kernel is constrained to w[o, k, c] = point[o, c] * depth[k, c]
rng = np.random.default_rng(0)
x = rng.normal(size=(20, 4))
depth, point = rng.normal(size=(3, 4)), rng.normal(size=(5, 4))
dw = np.stack([np.convolve(x[:, c], depth[::-1, c], mode="valid") for c in range(4)], axis=1)
separable = dw @ point.T
full_kernel = np.einsum("oc,kc->okc", point, depth)
standard = np.stack([np.einsum("okc,kc->o", full_kernel, x[t:t + 3]) for t in range(18)])
print("same outputs:", np.allclose(separable, standard))
```

The saving is a factor of roughly $1/C_{out} + 1/K$: for wide layers with wide kernels it's close to $1/K$. The last lines show what you give up: a separable layer is a standard convolution whose kernel is forced to factorise, so it can express less per layer, and networks make up for it with more layers or channels. On microcontrollers that trade almost always pays.

## From audio to log-mel features

A network could take raw audio, but 8,000 samples a second is a lot of input for a small chip, and the useful structure of speech is in its **spectrum over time**. The standard front end:

1. **Frames**: cut the audio into overlapping frames, here 25 ms long (200 samples at 8 kHz) every 20 ms (160 samples): 49 frames per second.
2. **Window and FFT**: a Hamming window on each frame (you saw why in [Sampling, filters and spectra](/learn/edge-ai/sampling-filters-and-spectra)), then a 256-point FFT and its power.
3. **Mel filterbank**: sum the power in triangular bands spaced evenly on the **mel scale**, which spaces them closely at low frequencies and widely at high ones, roughly as hearing does. Here 16 bands from 60 Hz to 3.8 kHz.
4. **Log**: loudness differences become additive, and a quiet speaker differs from a loud one by roughly a constant.

The result is a 49 × 16 **log-mel spectrogram** per second. **MFCCs** go one step further: a discrete cosine transform of each frame's log-mel values, keeping the first 10 or so coefficients, which compresses and decorrelates them. Older keyword spotters used MFCCs; many newer ones feed log-mel directly to the network.

The synthetic words here are built the way speech is: a voice source (a pulse train at the speaker's pitch, between 95 and 240 Hz) shaped by two resonances, the **formants**, whose frequencies distinguish vowels; noise in a high band for "f" and "s"; a weaker, low-formant sound for "n"; a short burst for "p" and "d". "On" and "off" share a vowel and differ only in how they end. Speakers vary in pitch, vocal-tract length (which scales the formants) and speaking rate. The **unknown** class holds look-alike words ("in", "if", "up", "us", "odd"), and **silence** is room noise. Look at two of them:

```python
import matplotlib.pyplot as plt
import numpy as np
from scipy import signal
from scipy.fft import dct

FS, N_FFT, FRAME, HOP, N_MELS = 8000, 256, 200, 160, 16

def resonator(x, f, bw):
    r, th = np.exp(-np.pi * bw / FS), 2 * np.pi * f / FS
    return signal.lfilter([1 - r], [1, -2 * r * np.cos(th), r * r], x)

def word(segments, f0, rng):
    parts = []
    for kind, f1, f2, dur in segments:
        n = int(dur * FS)
        if kind in "vn":
            pulses = (np.diff(np.floor(np.arange(n) * f0 / FS), prepend=-1) > 0).astype(float)
            seg = (resonator(pulses, f1, 90) + 0.6 * resonator(pulses, f2, 120)) * (0.35 if kind == "n" else 1)
        else:
            b, a = signal.butter(2, [1400, 3800], btype="bandpass", fs=FS)
            seg = signal.lfilter(b, a, rng.normal(0, 1, n)) * 0.25
        parts.append(seg * np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / 80))
    w = np.concatenate(parts)
    return w / np.abs(w).max()

def mel_filterbank():
    mel, imel = (lambda f: 2595 * np.log10(1 + f / 700)), (lambda m: 700 * (10 ** (m / 2595) - 1))
    edges = imel(np.linspace(mel(60), mel(3800), N_MELS + 2))
    bins = np.fft.rfftfreq(N_FFT, 1 / FS)
    rise = (bins[None, :] - edges[:-2, None]) / (edges[1:-1] - edges[:-2])[:, None]
    fall = (edges[2:, None] - bins[None, :]) / (edges[2:] - edges[1:-1])[:, None]
    return np.clip(np.minimum(rise, fall), 0, None)

def log_mel(audio):
    n_frames = 1 + (len(audio) - FRAME) // HOP
    idx = np.arange(n_frames)[:, None] * HOP + np.arange(FRAME)[None, :]
    power = np.abs(np.fft.rfft(audio[idx] * np.hamming(FRAME), N_FFT)) ** 2
    return np.log(power @ mel_filterbank().T + 1e-6)

rng = np.random.default_rng(4)
fig, axes = plt.subplots(1, 2, figsize=(10, 3), sharey=True)
for ax, (name, segs) in zip(axes, [("on", [("v", 570, 840, 0.2), ("n", 250, 1700, 0.13)]),
                                   ("off", [("v", 570, 840, 0.2), ("f", 0, 0, 0.16)])]):
    audio = rng.normal(0, 0.01, FS)
    w = word(segs, 140, rng)
    audio[2400:2400 + len(w)] += 0.6 * w
    feats = log_mel(audio)
    ax.imshow(feats.T, origin="lower", aspect="auto", cmap="magma")
    ax.set_title(f'"{name}": {feats.shape[0]} frames x {feats.shape[1]} mel bands')
    ax.set_xlabel("frame (20 ms)")
axes[0].set_ylabel("mel band")
plt.tight_layout()
plt.show()

mfcc = dct(feats, type=2, norm="ortho", axis=1)[:, :10]
share = (dct(feats, type=2, norm="ortho", axis=1) ** 2)[:, :10].sum() / (feats ** 2).sum()
print(f"MFCCs: {mfcc.shape}; the first 10 DCT coefficients hold {share:.1%} of the log-mel energy")
```

The two words look the same for their first 200 ms; "off" then has energy in the top bands (the "f"), and "on" a faint low band. The network has to learn exactly that difference, at any position in the second.

On the device, the front end costs one 256-point FFT, 16 band sums and 16 logarithms every 20 ms. CMSIS-DSP provides it in fixed point (`arm_rfft_q15`, and the `arm_mfcc_q15` and `arm_mfcc_f32` functions, which include the windowing, filterbank, log and DCT). Whatever the implementation, it must match the features the model was trained on, bit for bit if you can: the same rule as for the gesture features.

## The whole pipeline in the browser

This cell builds the dataset (480 training clips, 200 test clips), computes log-mel features, trains a small depthwise-separable network, quantizes it to int8 and measures both versions, then runs the model over three minutes of other speech to count false activations. It's long because every cell runs on its own; the sections are marked. It takes a few seconds.

The network:

```text
 input   49 frames x 16 mel bands, standardised
 conv    kernel 3, stride 2, 16 -> 16 channels, ReLU        24 x 16
 depthwise  kernel 3, 16 channels, ReLU                     22 x 16
 pointwise  16 -> 24 channels, ReLU                         22 x 24
 average over time                                          24
 dense   24 -> 4 (on, off, unknown, silence)
```

It's trained with plain NumPy: a forward pass, a hand-written backward pass (the same chain rule as [Backpropagation](/learn/deep-learning/backpropagation), applied to convolutions), and the Adam optimiser. You don't need to follow every line of `backward`; in PyTorch, autograd writes it for you.

```python
import numpy as np
from scipy import signal

FS, N_FFT, FRAME, HOP, N_MELS = 8000, 256, 200, 160, 16
CLASSES = ["on", "off", "unknown", "silence"]
WORDS = {  # (kind, F1, F2, seconds): v = vowel, n = nasal, f/s = fricative noise, p = burst
    "on": [("v", 570, 840, 0.20), ("n", 250, 1700, 0.13)],
    "off": [("v", 570, 840, 0.20), ("f", 0, 0, 0.16)],
    "in": [("v", 390, 1990, 0.18), ("n", 250, 1700, 0.13)],
    "if": [("v", 390, 1990, 0.18), ("f", 0, 0, 0.16)],
    "up": [("v", 640, 1190, 0.16), ("p", 0, 0, 0.05)],
    "us": [("v", 640, 1190, 0.18), ("s", 0, 0, 0.16)],
    "odd": [("v", 570, 840, 0.20), ("p", 0, 0, 0.05)],
}

def resonator(x, f, bw):
    r, th = np.exp(-np.pi * bw / FS), 2 * np.pi * f / FS
    return signal.lfilter([1 - r], [1, -2 * r * np.cos(th), r * r], x)

def say(word, rng, f0, tract, rate):
    parts = []
    for kind, f1, f2, dur in WORDS[word]:
        n = int(dur * rate * FS)
        if kind in "vn":
            pulses = (np.diff(np.floor(np.arange(n) * f0 / FS), prepend=-1) > 0).astype(float)
            seg = resonator(pulses, f1 * tract, 90) + 0.6 * resonator(pulses, f2 * tract, 120)
            seg *= 0.35 if kind == "n" else 1.0
        else:
            lo, hi = {"f": (1400, 3800), "s": (2800, 3900), "p": (300, 3000)}[kind]
            b, a = signal.butter(2, [lo, hi], btype="bandpass", fs=FS)
            seg = signal.lfilter(b, a, rng.normal(0, 1, n)) * (0.6 if kind == "p" else 0.25)
        ramp = np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / (0.01 * FS))
        parts.append(seg * ramp)
    w = np.concatenate(parts)
    return w / np.abs(w).max()

def make_clips(n_per_class, seed):
    rng = np.random.default_rng(seed)
    clips, labels = [], []
    for i in range(4 * n_per_class):
        label = i % 4
        clip = signal.lfilter([1], [1, -0.95], rng.normal(0, 1, FS)) * rng.uniform(0.002, 0.03)  # room noise
        if label < 3:
            word = CLASSES[label] if label < 2 else str(rng.choice(["in", "if", "up", "us", "odd"]))
            w = say(word, rng, rng.uniform(95, 240), rng.uniform(0.88, 1.15), rng.uniform(0.8, 1.25))
            start = int(rng.uniform(0.05, 0.55) * FS)
            clip[start:start + len(w)] += rng.uniform(0.15, 0.9) * w[: FS - start]
        clips.append(clip)
        labels.append(label)
    return np.array(clips), np.array(labels)

def mel_filterbank():
    mel, imel = (lambda f: 2595 * np.log10(1 + f / 700)), (lambda m: 700 * (10 ** (m / 2595) - 1))
    edges = imel(np.linspace(mel(60), mel(3800), N_MELS + 2))
    bins = np.fft.rfftfreq(N_FFT, 1 / FS)
    rise = (bins[None, :] - edges[:-2, None]) / (edges[1:-1] - edges[:-2])[:, None]
    fall = (edges[2:, None] - bins[None, :]) / (edges[2:] - edges[1:-1])[:, None]
    return np.clip(np.minimum(rise, fall), 0, None)

def log_mel(clips):
    n_frames = 1 + (clips.shape[1] - FRAME) // HOP
    idx = np.arange(n_frames)[:, None] * HOP + np.arange(FRAME)[None, :]
    power = np.abs(np.fft.rfft(clips[:, idx] * np.hamming(FRAME), N_FFT)) ** 2
    return np.log(power @ mel_filterbank().T + 1e-6)

# ---------------- data ----------------
train_clips, y_train = make_clips(120, seed=1)
test_clips, y_test = make_clips(50, seed=2)
F_train, F_test = log_mel(train_clips), log_mel(test_clips)
mu, sd = F_train.mean(axis=(0, 1)), F_train.std(axis=(0, 1))
X_train, X_test = (F_train - mu) / sd, (F_test - mu) / sd          # (clips, 49 frames, 16 bands)

# ---------------- the model: conv(3, stride 2) -> depthwise(3) -> pointwise -> average -> dense ----------------
def windows(x, k, stride):
    idx = np.arange((x.shape[1] - k) // stride + 1)[:, None] * stride + np.arange(k)[None, :]
    return x[:, idx, :], idx                                        # (B, T_out, k, C)

def forward(x, P):
    p1, i1 = windows(x, 3, 2)
    a1 = np.einsum("btkc,kco->bto", p1, P["w1"]) + P["b1"]; h1 = np.maximum(a1, 0)
    p2, i2 = windows(h1, 3, 1)
    a2 = np.einsum("btkc,kc->btc", p2, P["wd"]) + P["bd"]; h2 = np.maximum(a2, 0)
    a3 = h2 @ P["wp"] + P["bp"]; h3 = np.maximum(a3, 0)
    g = h3.mean(axis=1)
    return g @ P["wf"] + P["bf"], (p1, a1, h1, p2, i2, a2, h2, a3, h3, g)

def backward(dlogits, cache, P):
    p1, a1, h1, p2, i2, a2, h2, a3, h3, g = cache
    G = {"wf": g.T @ dlogits, "bf": dlogits.sum(0)}
    da3 = np.repeat((dlogits @ P["wf"].T)[:, None, :], h3.shape[1], 1) / h3.shape[1] * (a3 > 0)
    G["wp"], G["bp"] = np.einsum("btc,bto->co", h2, da3), da3.sum((0, 1))
    da2 = (da3 @ P["wp"].T) * (a2 > 0)
    G["wd"], G["bd"] = np.einsum("btkc,btc->kc", p2, da2), da2.sum((0, 1))
    dh1 = np.zeros_like(h1)
    np.add.at(dh1, (slice(None), i2), np.einsum("btc,kc->btkc", da2, P["wd"]))
    da1 = dh1 * (a1 > 0)
    G["w1"], G["b1"] = np.einsum("btkc,bto->kco", p1, da1), da1.sum((0, 1))
    return G

rng = np.random.default_rng(0)
P = {"w1": rng.normal(0, 0.2, (3, 16, 16)), "b1": np.zeros(16), "wd": rng.normal(0, 0.5, (3, 16)),
     "bd": np.zeros(16), "wp": rng.normal(0, 0.25, (16, 24)), "bp": np.zeros(24),
     "wf": rng.normal(0, 0.3, (24, 4)), "bf": np.zeros(4)}
m1 = {k: np.zeros_like(v) for k, v in P.items()}
m2 = {k: np.zeros_like(v) for k, v in P.items()}
onehot = np.eye(4)[y_train]
for step in range(1, 151):                                          # Adam, full batch
    logits, cache = forward(X_train, P)
    p = np.exp(logits - logits.max(1, keepdims=True))
    p /= p.sum(1, keepdims=True)
    G = backward((p - onehot) / len(onehot), cache, P)
    for k in P:
        m1[k] = 0.9 * m1[k] + 0.1 * G[k]
        m2[k] = 0.999 * m2[k] + 0.001 * G[k] ** 2
        P[k] -= 0.01 * (m1[k] / (1 - 0.9 ** step)) / (np.sqrt(m2[k] / (1 - 0.999 ** step)) + 1e-8)

float_pred = forward(X_test, P)[0].argmax(1)
print(f"float model: test accuracy {(float_pred == y_test).mean():.3f}")
import math

# ---------------- int8 with per-channel scales ----------------
def quantize_multiplier(real):
    """(multiplier, shift) with real = multiplier * 2**(shift - 31), as CMSIS-NN and TFLite Micro store it."""
    q, shift = math.frexp(real)                       # real = q * 2**shift with 0.5 <= q < 1
    m = round(q * (1 << 31))
    if m == 1 << 31:
        m, shift = m // 2, shift + 1
    return m, shift

def requantize(acc, m, shift):
    """CMSIS-NN's arm_nn_requantize (default build), on an int64 numpy array."""
    x = acc.astype(np.int64) * (1 << max(shift, 0))
    x = (x * m + (1 << 30)) >> 31                     # doubling high multiply, rounded
    right = max(-shift, 0)
    if right:                                         # rounding divide by 2**right, ties away from zero
        mask = (1 << right) - 1
        rem, x = x & mask, x >> right
        x = x + (rem > (mask >> 1) + (x < 0))
    return x

def per_channel(acc, mults):                          # requantize the last axis channel by channel
    out = np.empty_like(acc, dtype=np.int64)
    for c, (m, s) in enumerate(mults):
        out[..., c] = requantize(acc[..., c], m, s)
    return out

_, (p1, a1, h1, p2, i2, a2, h2, a3, h3, g) = forward(X_train, P)
s_in = np.abs(X_train).max() / 127
s_h1, s_h2, s_h3 = h1.max() / 127, h2.max() / 127, h3.max() / 127
w_scale = lambda w, axes: np.abs(w).max(axis=axes) / 127          # one scale per output channel
s_w1, s_wd, s_wp = w_scale(P["w1"], (0, 1)), w_scale(P["wd"], 0), w_scale(P["wp"], 0)
s_wf = np.abs(P["wf"]).max() / 127                                 # last layer: one scale, so logits compare
Q = {
    "w1": np.round(P["w1"] / s_w1).astype(np.int64), "b1": np.round(P["b1"] / (s_in * s_w1)).astype(np.int64),
    "wd": np.round(P["wd"] / s_wd).astype(np.int64), "bd": np.round(P["bd"] / (s_h1 * s_wd)).astype(np.int64),
    "wp": np.round(P["wp"] / s_wp).astype(np.int64), "bp": np.round(P["bp"] / (s_h2 * s_wp)).astype(np.int64),
    "wf": np.round(P["wf"] / s_wf).astype(np.int64), "bf": np.round(P["bf"] / (s_h3 * s_wf)).astype(np.int64),
}
M1 = [quantize_multiplier(s_in * s / s_h1) for s in s_w1]
M2 = [quantize_multiplier(s_h1 * s / s_h2) for s in s_wd]
M3 = [quantize_multiplier(s_h2 * s / s_h3) for s in s_wp]

def forward_int8(x):
    q = np.clip(np.round(x / s_in), -127, 127).astype(np.int64)
    w, _ = windows(q, 3, 2)
    h = np.clip(per_channel(np.einsum("btkc,kco->bto", w, Q["w1"]) + Q["b1"], M1), 0, 127)
    w, _ = windows(h, 3, 1)
    h = np.clip(per_channel(np.einsum("btkc,kc->btc", w, Q["wd"]) + Q["bd"], M2), 0, 127)
    h = np.clip(per_channel(h @ Q["wp"] + Q["bp"], M3), 0, 127)
    m, s = quantize_multiplier(1 / h.shape[1])                       # average = sum x (1/T)
    pooled = np.clip(requantize(h.sum(axis=1), m, s), 0, 127)
    return pooled @ Q["wf"] + Q["bf"]                                # int32 logits, one common scale

int_pred = forward_int8(X_test).argmax(1)
print(f"int8 model:  test accuracy {(int_pred == y_test).mean():.3f}, agrees with float on {(int_pred == float_pred).mean():.1%}")
n_params = sum(v.size for v in Q.values())
print(f"{n_params} parameters; layer-1 multipliers {M1[:3]} ...")

# ---------------- a long stream of other speech: how often does it trigger? ----------------
def conversation(seconds, seed):
    rng = np.random.default_rng(seed)
    audio = signal.lfilter([1], [1, -0.95], rng.normal(0, 1, seconds * FS)) * 0.01
    t = 0.5
    while t < seconds - 1:
        w = say(str(rng.choice(["in", "if", "up", "us", "odd"])), rng, rng.uniform(95, 240), rng.uniform(0.88, 1.15), rng.uniform(0.8, 1.25))
        k = int(t * FS)
        audio[k:k + len(w)] += rng.uniform(0.15, 0.9) * w[: len(audio) - k]
        t += rng.uniform(0.4, 1.5)
    return audio

def posteriors(audio, step_frames=5):
    feats = (log_mel(audio[None, :])[0] - mu) / sd
    starts = np.arange(0, len(feats) - 49 + 1, step_frames)
    logits = forward(np.stack([feats[s:s + 49] for s in starts]), P)[0]
    p = np.exp(logits - logits.max(1, keepdims=True))
    return p / p.sum(1, keepdims=True), starts * HOP / FS

def activations(p, times, threshold, smooth=3, refractory=1.0):
    avg = np.array([p[max(0, i - smooth + 1): i + 1].mean(0) for i in range(len(p))])
    events, last = [], -np.inf
    for i, t in enumerate(times):
        c = int(avg[i].argmax())
        if c < 2 and avg[i, c] > threshold and t - last > refractory:
            events.append((t, CLASSES[c]))
            last = t
    return events

minutes = 3
p, times = posteriors(conversation(minutes * 60, seed=3))
for threshold in (0.5, 0.8, 0.95):
    n = len(activations(p, times, threshold))
    # misses: keyword test clips whose best smoothed window doesn't fire
    missed = 0
    for clip, label in zip(test_clips, y_test):
        if label < 2:
            pc, tc = posteriors(clip, step_frames=1)
            missed += not any(c == CLASSES[label] for _, c in activations(pc, tc, threshold))
    print(f"threshold {threshold}: {n} false activations in {minutes} min = {n * 60 / minutes:.0f} per hour; missed {missed} of 100 keywords")
```

Read the results in order.

**Accuracy.** Both models get most test clips right, and the int8 model agrees with the float one on almost every clip. Quantization with per-channel scales costs essentially nothing here.

**Size.** About 1,400 parameters: about 1.4 KB of int8 weights plus the int32 biases. Real keyword spotters are larger (tens of thousands of parameters for a dozen words, recorded speech and real noise) and still fit easily in flash.

**False activations.** This is the number the design review cares about, and it's sobering: at a threshold of 0.5, the model that's right on 96% of balanced test clips switched the light 8 times in three minutes of conversation, about 160 times an hour. Raising the threshold to 0.95 cuts that to one (20 an hour), but now 7 of 100 real commands are missed. That's the trade-off every wake-word and keyword product lives on, and it's invisible in an accuracy figure computed on balanced clips. Products report **false accepts per hour** at a fixed **false reject rate**, measured on hours of realistic background audio (television, conversation, kitchen noise). With three minutes of audio, the counts here are also very uncertain: 3 events in 3 minutes is consistent with a true rate anywhere from about 12 to 175 an hour (the exact 95% Poisson interval). The remedies are the ones you'd expect: much more "unknown" training data (especially near-misses like "odd"), a larger model, a two-stage design (a tiny always-on detector that wakes a bigger verifier), and product design (a confirmation chime, or "light on" rather than "on").

### Per-channel scales and the multiplier-and-shift

The quantization section of the cell differs from the gesture model's in two ways, both standard in TensorFlow Lite and CMSIS-NN:

- **Per-channel weight scales.** Each output channel of a convolution gets its own scale, `max |w|` over that channel's weights divided by 127. A channel with small weights would otherwise be squeezed into a few int8 levels by a neighbour with large ones. The bias of channel $o$ is quantized to $s_x\, s_{w,o}$, and each channel gets its own requantization factor $M_o = s_x s_{w,o} / s_y$.
- **(multiplier, shift) instead of one fixed shift.** Each $M_o$ is stored as a 31-bit multiplier and a power-of-two shift, $M \approx m \cdot 2^{\text{shift} - 31}$ with $2^{30} \le m < 2^{31}$, so every channel keeps 31 bits of precision whatever its size. That's what [Quantization: from float32 to int8](/learn/edge-ai/quantization) builds up to, and `requantize` in the cell reproduces CMSIS-NN's `arm_nn_requantize` (its default build): a rounding "doubling high multiply" followed by a rounding shift.

One trap is avoided on purpose: the **last** layer uses a single scale for all four classes. With per-channel scales there, the raw int32 logits of different classes would be in different units, and comparing them with `argmax` would quietly pick the wrong class. Either use one scale for the final layer, or requantize every logit to a common output scale before comparing.

The average over time is an integer sum followed by a requantization with $M = 1/22$: averaging is just another rescale.

## The same network in PyTorch

For recorded speech you'd train in PyTorch on a GPU (Colab, as in Phase 7), with batch normalisation after each convolution, data augmentation (shifting the word in time, mixing in background noise at random levels) and a validation split **by speaker**, for the same reason the gestures are split by person in [Data collection and field evaluation](/learn/edge-ai/data-collection-and-field-evaluation). The model itself is a few lines:

```python static
import torch
from torch import nn

class TinyKWS(nn.Module):
    """The same network in PyTorch. Conv1d wants (batch, channels, time)."""
    def __init__(self, n_mels=16, n_classes=4):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv1d(n_mels, 16, kernel_size=3, stride=2), nn.BatchNorm1d(16), nn.ReLU(),
            nn.Conv1d(16, 16, kernel_size=3, groups=16), nn.BatchNorm1d(16), nn.ReLU(),   # depthwise
            nn.Conv1d(16, 24, kernel_size=1), nn.BatchNorm1d(24), nn.ReLU(),              # pointwise
            nn.AdaptiveAvgPool1d(1), nn.Flatten(),
            nn.Linear(24, n_classes),
        )

    def forward(self, x):                  # x: (batch, frames, mels)
        return self.net(x.transpose(1, 2))

model = TinyKWS()
print(model(torch.randn(8, 49, 16)).shape, sum(p.numel() for p in model.parameters()))
# torch.Size([8, 4]) 1468   (the extra parameters are batch norm's, folded into the convolutions at export)
```

`groups=16` with 16 input and 16 output channels is what makes the second layer depthwise. Before export, each batch-norm layer is **folded** into the convolution before it (its scale multiplies that convolution's weights, its shift is added to the bias), so the deployed network is exactly the conv, depthwise, pointwise and dense layers above.

## Memory and latency budgets

Flash holds the weights. RAM holds the **activations**, and only two tensors need to exist at once: the input of the layer that's running and its output. A runtime places tensors in one pre-allocated block, the **tensor arena**, and reuses space as tensors die:

```python
layers = [  # (name, output time steps, output channels, MACs, parameters)
    ("input", 49, 16, 0, 0),
    ("conv k3 s2", 24, 16, 24 * 3 * 16 * 16, 3 * 16 * 16 + 16),
    ("depthwise k3", 22, 16, 22 * 3 * 16, 3 * 16 + 16),
    ("pointwise", 22, 24, 22 * 16 * 24, 16 * 24 + 24),
    ("average", 1, 24, 22 * 24, 0),
    ("dense", 1, 4, 24 * 4, 24 * 4 + 4),
]
sizes = [t * c for _, t, c, _, _ in layers]                 # int8 activations: one byte each
peak = max(a + b for a, b in zip(sizes, sizes[1:]))
even, odd = max(sizes[0::2]), max(sizes[1::2])
total_macs = sum(m for *_, m, _ in layers)
print(f"activations {sizes} bytes")
print(f"peak of input + output: {peak} bytes; a two-buffer (ping-pong) arena needs {even} + {odd} = {even + odd} bytes")
print(f"MACs per inference: {total_macs:,}; weights: {sum(p for *_, p in layers):,} values")
print(f"audio: 1 s of 16-bit samples would take {8000 * 2:,} bytes; 49 frames of int8 features take {49 * 16} bytes")
```

Three things to take from it:

- **The arena is small** next to anything else on the chip, and a real planner (TensorFlow Lite Micro's, or yours in the exercises) packs tensors more tightly than two fixed buffers. Kernel scratch buffers (CMSIS-NN asks for one with `arm_convolve_s8_get_buffer_size`) are added on top.
- **Don't keep a second of raw audio.** Compute each frame's features as it arrives and keep a ring buffer of 49 feature frames: 784 bytes instead of 16,000.
- **Latency is MACs times cycles per MAC.** About 28,000 MACs per inference is tiny. How many cycles each takes depends on the core and the kernels: CMSIS-NN uses the DSP extension's dual 16-bit multiply-accumulate (`SMLAD`) on cores that have it (Cortex-M4, M7, M33, including the RP2350 in the Pico 2), and plain C loops on the M0+ in the original Pico, which has no DSP instructions. Treat any cycles-per-MAC figure as an estimate until you've timed it on the target, as [Deploying on a microcontroller](/learn/edge-ai/deploying-on-a-microcontroller) does.

### Streaming instead of re-running

Running the whole network on the last second, every 20 ms, recomputes 48 of the 49 frames' worth of work each time. A **streaming** model keeps state instead. A convolution layer only needs its last $K - 1$ inputs to compute its newest output, so each layer can keep a tiny buffer and do one time step of work per new frame; the average over time becomes a running sum (add the newest, subtract the one leaving the window). The outputs are identical to the batch computation (you'll prove that in the exercises), and the work per 20 ms falls to about one time step's worth per layer. Strides need care: a stride-2 layer produces an output only on every second input frame.

## CMSIS-NN and TensorFlow Lite Micro

You've written the arithmetic by hand so you know what the libraries do. In a product you'd normally use them:

- **CMSIS-NN** is Arm's library of optimised int8 (and int16) kernels for Cortex-M: `arm_convolve_s8`, `arm_depthwise_conv_s8`, `arm_fully_connected_s8`, pooling, softmax. A convolution call takes the quantization parameters as arrays of per-channel multipliers and shifts, exactly the `M1`, `M2`, `M3` lists in the cell, and an input and output **offset** for asymmetric (zero-point) activations:

```c static
// One layer, CMSIS-NN style (from arm_nnfunctions.h). Data is NHWC: a 1-D layer is height 1.
cmsis_nn_conv_params conv_params = {
    .input_offset = 0, .output_offset = 0,          // symmetric activations, as in this lesson
    .stride = {.w = 2, .h = 1}, .padding = {.w = 0, .h = 0}, .dilation = {.w = 1, .h = 1},
    .activation = {.min = 0, .max = 127},           // ReLU, applied after requantization
};
cmsis_nn_per_channel_quant_params quant = {.multiplier = conv1_mult, .shift = conv1_shift};
cmsis_nn_context ctx = {.buf = scratch, .size = arm_convolve_s8_get_buffer_size(&in_dims, &filter_dims)};
arm_cmsis_nn_status status = arm_convolve_s8(&ctx, &conv_params, &quant, &in_dims, input,
                                             &filter_dims, conv1_weights, &bias_dims, conv1_bias,
                                             NULL /* upscale_dims */, &out_dims, output);
```

- **TensorFlow Lite for Microcontrollers** (LiteRT for Microcontrollers) runs a whole `.tflite` model: you register the operators the model uses, give it a tensor arena, and call `Invoke`. On Arm targets it calls CMSIS-NN underneath. The model comes from the TensorFlow Lite converter with full-integer quantization and a representative dataset for calibration (the same job as the calibration lines in the cell).

```cpp static
// The shape of a TFLite Micro application (from the hello_world example).
const tflite::Model* model = tflite::GetModel(g_kws_model);        // the .tflite file, compiled in
tflite::MicroMutableOpResolver<5> resolver;
resolver.AddConv2D();
resolver.AddDepthwiseConv2D();
resolver.AddMean();                                                // average over time
resolver.AddFullyConnected();
resolver.AddReshape();
alignas(16) static uint8_t tensor_arena[8 * 1024];
tflite::MicroInterpreter interpreter(model, resolver, tensor_arena, sizeof(tensor_arena));
if (interpreter.AllocateTensors() != kTfLiteOk) { /* the arena is too small: fail loudly */ }
// interpreter.arena_used_bytes() tells you how much of the arena the model needed.

TfLiteTensor* input = interpreter.input(0);
// ... copy 49 x 16 int8 features into input->data.int8 ...
interpreter.Invoke();
const int8_t* scores = interpreter.output(0)->data.int8;
```

From Rust, you'd call TensorFlow Lite Micro or CMSIS-NN through FFI (bindgen and a C build step, as in [Reading C firmware](/learn/embedded-systems/reading-c-firmware)), or write the kernels in Rust as in this lesson's exercises; for a network this size, hand-written loops are entirely practical.

## Common mistakes

- **Judging a keyword spotter by accuracy on balanced clips.** Measure false activations per hour on long, realistic background audio, at the miss rate you can accept.
- **Too little "unknown" data.** The model learns what isn't a keyword only from examples of what isn't a keyword; near-misses matter most.
- **Training and test clips from the same speakers.** Split by speaker, or the test set measures memory of voices.
- **A front end on the device that differs from training**: a different window, FFT scaling, mel bands or log base. The model sees different numbers and nobody notices until it's in the field.
- **Comparing int32 logits that have different per-channel scales.**
- **Keeping raw audio for the whole window**, and recomputing every layer every frame, when a streaming design needs a fraction of the memory and work.
- **Sizing the arena by guesswork.** Ask the runtime (`arena_used_bytes`) or plan it, and leave margin for kernel scratch buffers.

## How it's done at work

Teams start from a known architecture (a DS-CNN or a small residual network from the keyword-spotting literature), train in TensorFlow or PyTorch on thousands of speakers with heavy augmentation, and spend most of their effort on data: collecting the target words from the right population (here, older residents), recording hours of realistic negative audio, and labelling near-misses. Quantization is done by the converter with a representative dataset, then checked: float against int8 on the test set, and the device against the reference on recorded audio. On the device, the front end, the model and a small post-processing state machine (smoothing, threshold, refractory period, as in the cell) are tested separately. Reviewers ask for false accepts per hour on named background sets at a stated false reject rate, the arena size and the latency measured on the target, the current drawn while listening, and what happens on a word the model has never heard.

## Practice

:::exercise kws-rs-layer-cost Parameters and MACs
Write two functions for "valid" 1-D convolutions:

- `conv_cost(t_in: usize, k: usize, stride: usize, c_in: usize, c_out: usize) -> (usize, usize, usize)` returning `(t_out, parameters, macs)` for a standard convolution with bias: `t_out = (t_in - k) / stride + 1`, `parameters = k * c_in * c_out + c_out`, `macs = t_out * k * c_in * c_out`.
- `separable_cost(t_in, k, stride, c_in, c_out)` with the same return type for a depthwise layer (kernel `k`, `stride`, with bias) followed by a pointwise layer (`c_in -> c_out`, with bias): parameters `k * c_in + c_in + c_in * c_out + c_out`, MACs `t_out * (k * c_in + c_in * c_out)`.

If `t_in < k`, return `(0, parameters, 0)`: the layer has weights but no outputs.

@@starter
fn conv_cost(t_in: usize, k: usize, stride: usize, c_in: usize, c_out: usize) -> (usize, usize, usize) {
    todo!()
}

fn separable_cost(t_in: usize, k: usize, stride: usize, c_in: usize, c_out: usize) -> (usize, usize, usize) {
    todo!()
}

@@solution
fn out_len(t_in: usize, k: usize, stride: usize) -> usize {
    if t_in < k { 0 } else { (t_in - k) / stride + 1 }
}

fn conv_cost(t_in: usize, k: usize, stride: usize, c_in: usize, c_out: usize) -> (usize, usize, usize) {
    let t_out = out_len(t_in, k, stride);
    (t_out, k * c_in * c_out + c_out, t_out * k * c_in * c_out)
}

fn separable_cost(t_in: usize, k: usize, stride: usize, c_in: usize, c_out: usize) -> (usize, usize, usize) {
    let t_out = out_len(t_in, k, stride);
    (t_out, k * c_in + c_in + c_in * c_out + c_out, t_out * (k * c_in + c_in * c_out))
}

@@tests
/// The first layer of the lesson's network
#[test]
fn first_layer() {
    assert_eq!(conv_cost(49, 3, 2, 16, 16), (24, 784, 18_432));
}

/// The depthwise + pointwise block
#[test]
fn separable_block() {
    assert_eq!(separable_cost(24, 3, 1, 16, 24), (22, 472, 9_504));
}

/// Separable is much cheaper for wide layers
#[test]
fn cheaper() {
    let (_, p_std, m_std) = conv_cost(25, 9, 1, 64, 64);
    let (_, p_sep, m_sep) = separable_cost(25, 9, 1, 64, 64);
    assert!(p_sep * 5 < p_std && m_sep * 5 < m_std);
}

/// Too short an input gives no outputs and no MACs, and no panic
#[test]
fn too_short() {
    assert_eq!(conv_cost(2, 3, 1, 4, 4), (0, 52, 0));
    assert_eq!(separable_cost(0, 3, 2, 4, 8), (0, 56, 0));
}

@@hint
Compute `t_out` with a check first: `if t_in < k { 0 } else { (t_in - k) / stride + 1 }`. Subtracting first would underflow a `usize`.
:::

:::exercise kws-rs-arena Plan the tensor arena
A network is a chain: tensor 0 is the input, tensor `i + 1` is the output of layer `i`. While layer `i` runs, tensors `i` and `i + 1` must both be in memory, and nothing else.

Write:

- `lower_bound(sizes: &[usize]) -> usize`: the largest `sizes[i] + sizes[i + 1]` (no arena can be smaller); `sizes[0]` if there's one tensor, 0 if none.
- `ping_pong(sizes: &[usize]) -> (usize, Vec<usize>)`: a simple plan with two buffers. Even-numbered tensors go at offset 0, odd-numbered ones at offset `A`, where `A` is the largest even-numbered tensor. The arena size is `A` plus the largest odd-numbered tensor. Return the arena size and each tensor's offset.
- `fits(sizes: &[usize], scratch: usize, budget: usize) -> bool`: whether the ping-pong arena plus a scratch buffer fits in `budget` bytes.

@@starter
fn lower_bound(sizes: &[usize]) -> usize {
    todo!()
}

fn ping_pong(sizes: &[usize]) -> (usize, Vec<usize>) {
    todo!()
}

fn fits(sizes: &[usize], scratch: usize, budget: usize) -> bool {
    todo!()
}

@@solution
fn lower_bound(sizes: &[usize]) -> usize {
    match sizes.len() {
        0 => 0,
        1 => sizes[0],
        _ => sizes.windows(2).map(|w| w[0] + w[1]).max().unwrap_or(0),
    }
}

fn ping_pong(sizes: &[usize]) -> (usize, Vec<usize>) {
    let even = sizes.iter().step_by(2).copied().max().unwrap_or(0);
    let odd = sizes.iter().skip(1).step_by(2).copied().max().unwrap_or(0);
    let offsets = (0..sizes.len()).map(|i| if i % 2 == 0 { 0 } else { even }).collect();
    (even + odd, offsets)
}

fn fits(sizes: &[usize], scratch: usize, budget: usize) -> bool {
    ping_pong(sizes).0 + scratch <= budget
}

@@tests
const KWS: [usize; 6] = [784, 384, 352, 528, 24, 4];

/// The lesson's network
#[test]
fn kws_network() {
    assert_eq!(lower_bound(&KWS), 1168);
    let (size, offsets) = ping_pong(&KWS);
    assert_eq!(size, 784 + 528);
    assert_eq!(offsets, vec![0, 784, 0, 784, 0, 784]);
}

/// Neighbouring tensors never overlap in the plan
#[test]
fn no_overlap() {
    let sizes = [100, 300, 50, 400, 20];
    let (size, off) = ping_pong(&sizes);
    for i in 0..sizes.len() - 1 {
        let (a, b) = ((off[i], off[i] + sizes[i]), (off[i + 1], off[i + 1] + sizes[i + 1]));
        assert!(a.1 <= b.0 || b.1 <= a.0, "tensors {i} and {} overlap", i + 1);
        assert!(a.1 <= size && b.1 <= size);
    }
}

/// Edge cases: one tensor, none
#[test]
fn small() {
    assert_eq!(lower_bound(&[]), 0);
    assert_eq!(lower_bound(&[64]), 64);
    assert_eq!(ping_pong(&[64]), (64, vec![0]));
}

/// The budget includes the scratch buffer
#[test]
fn budget() {
    assert!(fits(&KWS, 600, 2048));
    assert!(!fits(&KWS, 800, 2048));
}

@@hint
`sizes.iter().step_by(2)` visits the even-numbered tensors; `.skip(1).step_by(2)` the odd ones. `max()` returns an `Option`.
:::

:::exercise kws-rs-conv-s8 An int8 convolution with per-channel requantization
Write `conv1d_s8`, the integer layer from the lesson's pipeline:

```text
acc[t][o] = bias[o] + sum over k, c of  w[o][k][c] * x[t * stride + k][c]       (in i32)
out[t][o] = clamp(requantize(acc[t][o], mult[o], shift[o]), act_min, act_max)
```

for `t` in `0..T_OUT`. `requantize` (CMSIS-NN's rounding, as in the lesson) is given. The caller passes `T_OUT`; return `None` if it isn't `(T_IN - K) / stride + 1` (or if `T_IN < K`).

@@starter
fn doubling_high_mult(a: i32, b: i32) -> i32 {
    ((a as i64 * b as i64 + (1 << 30)) >> 31) as i32
}

fn divide_by_power_of_two(x: i32, exponent: i32) -> i32 {
    let mask = (1i32 << exponent) - 1;
    let remainder = x & mask;
    let mut result = x >> exponent;
    let mut threshold = mask >> 1;
    if result < 0 {
        threshold += 1;
    }
    if remainder > threshold {
        result += 1;
    }
    result
}

/// CMSIS-NN's arm_nn_requantize: val * mult * 2^(shift - 31), rounded.
fn requantize(val: i32, mult: i32, shift: i32) -> i32 {
    let left = shift.max(0);
    let right = (-shift).max(0);
    divide_by_power_of_two(doubling_high_mult(val * (1 << left), mult), right)
}

fn conv1d_s8<const T_IN: usize, const T_OUT: usize, const C_IN: usize, const C_OUT: usize, const K: usize>(
    x: &[[i8; C_IN]; T_IN],
    w: &[[[i8; C_IN]; K]; C_OUT],
    bias: &[i32; C_OUT],
    mult: &[i32; C_OUT],
    shift: &[i32; C_OUT],
    stride: usize,
    act_min: i32,
    act_max: i32,
) -> Option<[[i8; C_OUT]; T_OUT]> {
    todo!()
}

@@solution
fn doubling_high_mult(a: i32, b: i32) -> i32 {
    ((a as i64 * b as i64 + (1 << 30)) >> 31) as i32
}

fn divide_by_power_of_two(x: i32, exponent: i32) -> i32 {
    let mask = (1i32 << exponent) - 1;
    let remainder = x & mask;
    let mut result = x >> exponent;
    let mut threshold = mask >> 1;
    if result < 0 {
        threshold += 1;
    }
    if remainder > threshold {
        result += 1;
    }
    result
}

/// CMSIS-NN's arm_nn_requantize: val * mult * 2^(shift - 31), rounded.
fn requantize(val: i32, mult: i32, shift: i32) -> i32 {
    let left = shift.max(0);
    let right = (-shift).max(0);
    divide_by_power_of_two(doubling_high_mult(val * (1 << left), mult), right)
}

fn conv1d_s8<const T_IN: usize, const T_OUT: usize, const C_IN: usize, const C_OUT: usize, const K: usize>(
    x: &[[i8; C_IN]; T_IN],
    w: &[[[i8; C_IN]; K]; C_OUT],
    bias: &[i32; C_OUT],
    mult: &[i32; C_OUT],
    shift: &[i32; C_OUT],
    stride: usize,
    act_min: i32,
    act_max: i32,
) -> Option<[[i8; C_OUT]; T_OUT]> {
    if stride == 0 || T_IN < K || (T_IN - K) / stride + 1 != T_OUT {
        return None;
    }
    let mut out = [[0i8; C_OUT]; T_OUT];
    for t in 0..T_OUT {
        for o in 0..C_OUT {
            let mut acc = bias[o];
            for k in 0..K {
                for c in 0..C_IN {
                    acc += w[o][k][c] as i32 * x[t * stride + k][c] as i32;
                }
            }
            out[t][o] = requantize(acc, mult[o], shift[o]).clamp(act_min, act_max) as i8;
        }
    }
    Some(out)
}

@@tests
const X: [[i8; 2]; 7] = [[12, -40], [87, 5], [-127, 60], [33, 33], [-7, 110], [64, -90], [100, 2]];
const W: [[[i8; 2]; 3]; 2] = [[[25, -3], [-60, 14], [8, 90]], [[-127, 40], [7, 7], [55, -21]]];
const BIAS: [i32; 2] = [1500, -800];
const MULT: [i32; 2] = [1690499128, 1291926163];     // quantize_multiplier(0.0123), (0.0047)
const SHIFT: [i32; 2] = [-6, -7];

/// Stride 2 with ReLU: matches the Python reference
#[test]
fn stride_two() {
    let y: [[i8; 2]; 3] = conv1d_s8(&X, &W, &BIAS, &MULT, &SHIFT, 2, 0, 127).unwrap();
    assert_eq!(y, [[14, 0], [80, 73], [0, 46]]);
}

/// Stride 1, with and without ReLU (one output saturates at 127)
#[test]
fn stride_one() {
    let y: [[i8; 2]; 5] = conv1d_s8(&X, &W, &BIAS, &MULT, &SHIFT, 1, 0, 127).unwrap();
    assert_eq!(y, [[14, 0], [127, 0], [80, 73], [0, 12], [0, 46]]);
    let z: [[i8; 2]; 5] = conv1d_s8(&X, &W, &BIAS, &MULT, &SHIFT, 1, -127, 127).unwrap();
    assert_eq!(z, [[14, -54], [127, -52], [80, 73], [-42, 12], [-38, 46]]);
}

/// A wrong output length is refused, not a panic
#[test]
fn wrong_length() {
    let y: Option<[[i8; 2]; 4]> = conv1d_s8(&X, &W, &BIAS, &MULT, &SHIFT, 2, 0, 127);
    assert!(y.is_none());
}

/// The provided requantize rounds as CMSIS-NN does
#[test]
fn requantize_rounding() {
    assert_eq!([5, -5, 7, -7].map(|v| requantize(v, 1 << 30, 0)), [3, -2, 4, -3]);
    assert_eq!(requantize(100, 1879048192, 1), 175);   // 1.75 = 0.875 * 2^1
}

@@hint
Accumulate in `i32`: cast both the weight and the input with `as i32` before multiplying. Check the length first: `(T_IN - K) / stride + 1 != T_OUT` (after making sure `T_IN >= K`).

@@hint
Apply the activation limits after requantizing: `requantize(acc, mult[o], shift[o]).clamp(act_min, act_max) as i8`.
:::

:::exercise kws-rs-streaming Streaming equals batch
Write a streaming convolution that receives one input frame at a time, and prove it gives the same results as the batch version.

- `conv_acc(x: &[[i8; C]], w: &[[[i8; C]; K]; O], bias: &[i32; O]) -> Vec<[i32; O]>`: batch, stride 1, valid padding, returning the int32 accumulators (no requantization).
- `Streaming<const K, const C, const O>` with `new(w, bias)` and `push(&mut self, frame: [i8; C]) -> Option<[i32; O]>`. It keeps only the last `K` frames (no `Vec`, no growing buffer). It returns `None` until it has seen `K` frames, then the accumulators for the window ending at the newest frame.

The tests feed a long sequence through `push` and compare with `conv_acc`.

@@starter
fn conv_acc<const K: usize, const C: usize, const O: usize>(
    x: &[[i8; C]],
    w: &[[[i8; C]; K]; O],
    bias: &[i32; O],
) -> Vec<[i32; O]> {
    todo!()
}

struct Streaming<const K: usize, const C: usize, const O: usize> {
    w: [[[i8; C]; K]; O],
    bias: [i32; O],
    // add the state you need: a fixed-size buffer of the last K frames
}

impl<const K: usize, const C: usize, const O: usize> Streaming<K, C, O> {
    fn new(w: [[[i8; C]; K]; O], bias: [i32; O]) -> Self {
        todo!()
    }

    fn push(&mut self, frame: [i8; C]) -> Option<[i32; O]> {
        todo!()
    }
}

@@solution
fn conv_acc<const K: usize, const C: usize, const O: usize>(
    x: &[[i8; C]],
    w: &[[[i8; C]; K]; O],
    bias: &[i32; O],
) -> Vec<[i32; O]> {
    if x.len() < K {
        return Vec::new();
    }
    (0..=x.len() - K)
        .map(|t| {
            let mut acc = *bias;
            for o in 0..O {
                for k in 0..K {
                    for c in 0..C {
                        acc[o] += w[o][k][c] as i32 * x[t + k][c] as i32;
                    }
                }
            }
            acc
        })
        .collect()
}

struct Streaming<const K: usize, const C: usize, const O: usize> {
    w: [[[i8; C]; K]; O],
    bias: [i32; O],
    history: [[i8; C]; K],
    head: usize,
    seen: usize,
}

impl<const K: usize, const C: usize, const O: usize> Streaming<K, C, O> {
    fn new(w: [[[i8; C]; K]; O], bias: [i32; O]) -> Self {
        Streaming { w, bias, history: [[0; C]; K], head: 0, seen: 0 }
    }

    fn push(&mut self, frame: [i8; C]) -> Option<[i32; O]> {
        self.history[self.head] = frame;
        self.head = (self.head + 1) % K;
        self.seen += 1;
        if self.seen < K {
            return None;
        }
        // after the push, `head` points at the oldest frame of the window
        let mut acc = self.bias;
        for o in 0..O {
            for k in 0..K {
                let f = &self.history[(self.head + k) % K];
                for c in 0..C {
                    acc[o] += self.w[o][k][c] as i32 * f[c] as i32;
                }
            }
        }
        Some(acc)
    }
}

@@tests
fn sequence(n: usize) -> Vec<[i8; 2]> {
    // a deterministic pseudo-random sequence, the same every run
    let mut state: u32 = 12345;
    (0..n)
        .map(|_| {
            let mut v = [0i8; 2];
            for c in v.iter_mut() {
                state = state.wrapping_mul(1103515245).wrapping_add(12345);
                *c = (((state >> 16) % 255) as i32 - 127) as i8;
            }
            v
        })
        .collect()
}

const W: [[[i8; 2]; 3]; 3] = [[[1, 2], [3, 4], [5, 6]], [[-7, 8], [9, -10], [11, 12]], [[127, -127], [0, 0], [-127, 127]]];
const B: [i32; 3] = [10, -20, 0];

/// Batch: a small hand-checked case
#[test]
fn batch_small() {
    let x = [[1i8, 0], [0, 1], [2, 2], [1, -1]];
    let y = conv_acc(&x, &W, &B);
    assert_eq!(y.len(), 2);
    assert_eq!(y[0][0], 10 + 1 * 1 + 4 * 1 + 5 * 2 + 6 * 2);
    assert_eq!(y[1], conv_acc(&x[1..], &W, &B)[0]);
}

/// Streaming gives exactly the batch outputs, frame by frame
#[test]
fn streaming_equals_batch() {
    let x = sequence(200);
    let batch = conv_acc(&x, &W, &B);
    let mut s: Streaming<3, 2, 3> = Streaming::new(W, B);
    let streamed: Vec<[i32; 3]> = x.iter().filter_map(|f| s.push(*f)).collect();
    assert_eq!(streamed, batch);
}

/// Nothing until K frames have arrived
#[test]
fn warm_up() {
    let mut s: Streaming<3, 2, 3> = Streaming::new(W, B);
    assert_eq!(s.push([1, 1]), None);
    assert_eq!(s.push([1, 1]), None);
    assert!(s.push([1, 1]).is_some());
}

/// Too short an input: no batch outputs, no panic
#[test]
fn short_batch() {
    assert!(conv_acc(&[[1i8, 1]], &W, &B).is_empty());
}

@@hint
Keep `history: [[i8; C]; K]` as a ring buffer with a `head` index, and count how many frames you've seen. After writing the newest frame at `head` and advancing it, `head` points at the oldest frame, so window position `k` is `history[(head + k) % K]`.
:::

:::quiz kws-check Quick check
? Your keyword spotter scores 97% on a balanced test set of one-second clips. What do you still need before you can call it good enough?
- [ ] Nothing: 97% is excellent
- [x] False activations per hour on long, realistic background audio, at a miss rate the product can accept
- [ ] A larger test set of the same clips
> A device listens to hours of non-keyword audio for every keyword it hears; balanced-clip accuracy doesn't measure that.

? A layer has 64 input and 64 output channels and kernel width 9. Roughly how much do you save by making it depthwise-separable?
- [ ] Nothing: it computes the same thing
- [x] About 85 to 90% of the weights and MACs, at the cost of a less expressive layer
- [ ] About 50%
> The cost ratio is about 1/C_out + 1/K = 1/64 + 1/9 ≈ 0.13.

? The final dense layer uses per-channel weight scales, and the firmware picks the class with the largest int32 accumulator. What's wrong?
- [x] The accumulators are in different units per class, so argmax can pick the wrong class; use one scale for the last layer or requantize to a common output scale
- [ ] Nothing, argmax is unaffected by scaling
- [ ] int32 accumulators overflow
> Argmax is unaffected by a scale shared by all classes, not by different scales per class.

? Why do CMSIS-NN and TFLite Micro store each requantization factor as a 31-bit multiplier and a shift?
- [ ] Because floats are not allowed in C
- [x] So every channel keeps about 31 bits of precision however small or large its factor is, using only integer operations
- [ ] To save flash
> A fixed shift (like Q24) loses precision for small factors; a normalised multiplier with its own shift doesn't.

? You run the whole network on the last second of features every 20 ms. What does a streaming design change?
- [ ] It changes the outputs, so it needs retraining
- [x] Each layer keeps its last few inputs and computes only its newest output, giving identical results for a fraction of the work
- [ ] It removes the need for a feature front end
> Convolutions only need K − 1 past inputs per layer; the average becomes a running sum.
:::

## What's next

[Deploying on a microcontroller](/learn/edge-ai/deploying-on-a-microcontroller) puts a model into Embassy firmware: sampling without gaps, sensor configuration, measuring latency and memory on the device, and updating the model in the field.
