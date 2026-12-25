---
title: Anomaly detection and predictive maintenance
summary: Detect developing machine faults from vibration with almost no failure labels. Healthy baselines, time-domain and spectral features, bearing defect frequencies and envelope analysis, thresholds set from a false-alarm budget, persistence rules, drift and re-baselining, streaming statistics on the device, alarm design and a brief look at remaining useful life.
minutes: 95
kind: lesson
---

The water-treatment works from [Sampling, filters and spectra](/learn/edge-ai/sampling-filters-and-spectra) runs eight pumps. When one fails without warning, the plant runs short of capacity, a contractor is called out at night, and a seized bearing can wreck a shaft that a planned bearing change would have saved. The maintenance manager wants two things that pull against each other:

- **warning weeks before a failure**, so the repair can be planned, parts ordered and the pump swapped during a quiet shift;
- **almost no false alarms**, because a team that's sent to inspect healthy pumps twice a week stops trusting the system within a month, and then misses the real warning.

The usual machine-learning recipe doesn't apply directly: there's no big labelled set of failures. A well-run plant sees a handful of pump failures a year, each a little different. What it does have is a great deal of data from **healthy** machines. This lesson builds a detector from that: learn what normal looks like for each machine, measure how far today is from it, and set the alarm level from the number of false alarms the team can afford.

[Anomaly detection](/learn/machine-learning/anomaly-detection) in Phase 5 covered the general tools: robust z-scores, CUSUM, Isolation Forest, thresholds from an alert budget, and evaluating with few labels. Here they meet physics: features that respond to specific faults, defect frequencies you can compute from a bearing's geometry, and a sensor that runs on a small device next to the machine.

## The data

`vibration_pumps.csv` lists the eight pumps, and `vibration_trend.csv` holds the features a condition-monitoring system computed from a one-second capture every four hours (hours 0, 4, ..., 20) over 120 days. Four pumps developed a fault; their rows stop on the day they were taken out of service. The `onset_day` column is the simulator's truth: in a real plant nobody knows it, and you'll only use it to score detectors.

```python
import pandas as pd

pumps = pd.read_csv("data/vibration_pumps.csv")
trend = pd.read_csv("data/vibration_trend.csv")
print(pumps[["pump", "fault", "onset_day", "end_day", "end_reason"]].to_string(index=False))
print()
print(trend.columns.tolist())
print(trend.groupby("pump").size().to_dict())
```

The features are the ones from the last lesson plus a few more: overall acceleration RMS, peak, crest factor (peak / RMS) and kurtosis; velocity RMS from 10 Hz to 1 kHz in mm/s (the quantity vibration severity standards such as ISO 20816 are written in); the order amplitudes 1×, 2× and 3×; and two **envelope** amplitudes at the bearing's defect frequencies, explained below.

## What each feature responds to

Different faults show up in different places, and a detector built on the wrong feature is either blind or noisy. Take a healthy pump, the imbalanced one and the two with bearing faults, and compare the median of each feature in their first two weeks and their last week:

```python
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
cols = ["rms_g", "kurtosis", "vel_rms_mm_s", "a1x_g", "a2x_g", "env_bpfo_g", "env_bpfi_g"]
rows = []
for pump in ["P01", "P05", "P06", "P07", "P08"]:
    t = trend[trend.pump == pump]
    early = t[t.day < 14][cols].median()
    late = t[t.day >= t.day.max() - 6][cols].median()
    rows.append((late / early).rename(pump))
print("ratio of last week's median to the first two weeks':")
print(pd.DataFrame(rows).round(1).to_string())
```

Read it row by row:

- **P01 (healthy)**: everything about 1. Good: no feature drifts on its own.
- **P05 (imbalance)**: 1× and velocity RMS up more than tenfold. Kurtosis goes *down*: a big sinusoid is about as un-spiky as a signal gets (a pure sine has kurtosis 1.5).
- **P06 (misalignment)**: 2× up dramatically, 1× much less.
- **P07 (outer-race defect)** and **P08 (inner-race defect)**: velocity RMS barely moves, even at the end, because the defect makes short, high-frequency impacts that carry little velocity. Kurtosis and the envelope amplitude at the matching defect frequency (and only that one) rise sharply.

So velocity RMS, the classic severity measure, is excellent for imbalance and misalignment and nearly useless for early bearing damage, which is the most common reason rolling-element machines fail. Kurtosis catches impacts but also catches anything else impulsive. The envelope features are specific. That's why practical systems trend several features and alarm on each against its own baseline.

## Bearing defect frequencies

A rolling-element bearing has an outer race, an inner race, rolling elements (balls here) and a cage. A crack or pit on one of them is struck at a regular rate that depends only on the geometry and the shaft speed $f_r$. For $n$ balls of diameter $d$ on a pitch circle of diameter $D$, with contact angle $\phi$:

$$
\text{BPFO} = \frac{n}{2} f_r \left(1 - \frac{d}{D}\cos\phi\right), \qquad \text{BPFI} = \frac{n}{2} f_r \left(1 + \frac{d}{D}\cos\phi\right)
$$

$$
\text{BSF} = \frac{D}{2d} f_r \left(1 - \left(\frac{d}{D}\cos\phi\right)^2\right), \qquad \text{FTF} = \frac{f_r}{2}\left(1 - \frac{d}{D}\cos\phi\right)
$$

BPFO and BPFI are the ball-pass frequencies of the outer and inner race, BSF the ball spin frequency, and FTF the cage (fundamental train) frequency. The pumps use a 6205-size deep-groove ball bearing:

```python
import math
import pandas as pd

pump = pd.read_csv("data/vibration_pumps.csv").iloc[0]
n, d, D, phi = pump.bearing_balls, pump.ball_diameter_mm, pump.pitch_diameter_mm, 0.0
r = d / D * math.cos(phi)
orders = {
    "BPFO": n / 2 * (1 - r),
    "BPFI": n / 2 * (1 + r),
    "BSF": D / (2 * d) * (1 - r * r),
    "FTF": 0.5 * (1 - r),
}
fr = 1480 / 60
for name, k in orders.items():
    print(f"{name}: {k:.4f} x shaft speed = {k * fr:6.1f} Hz at 1480 rpm")
```

(A damaged ball strikes both races once per spin, so ball defects often show at twice the BSF.) The defect frequencies aren't whole multiples of the shaft speed, which is how an analyst tells a bearing defect from imbalance or looseness in a spectrum. In practice, take them from the bearing maker's data or calculator: real bearings slip a little, so measured frequencies sit 1 to 2% off the formula, which is why features search a couple of bins around the expected frequency.

## Envelope analysis: hearing the clicks

The defect frequency itself barely shows in an ordinary spectrum. Each impact is a sharp click that rings the bearing housing at its resonance (around 1.2 kHz on these pumps), so the energy appears up there, not at 88 Hz. What repeats at 88 Hz is the **envelope** of those bursts. Envelope analysis recovers it:

1. **Band-pass** the signal around the resonance, keeping the clicks and removing the big low-frequency tones.
2. Take the **envelope**: the magnitude of the analytic signal (`abs(scipy.signal.hilbert(x))`). On a device, rectifying and low-pass filtering does nearly the same job.
3. Take the **spectrum of the envelope**. The click rate now appears as a peak, with harmonics.

Compare a healthy capture of P07 with one from day 76:

```python
import numpy as np
import pandas as pd
from scipy.signal import butter, hilbert, sosfiltfilt

fs = 4096
snaps = pd.read_csv("data/vibration_snapshots.csv")
trend = pd.read_csv("data/vibration_trend.csv")

def spectrum(x):
    w = np.hanning(len(x))
    return np.abs(np.fft.rfft(x * w)) * 2 / w.sum()

def near(amp, f):
    k = int(round(f))                     # 1 Hz bins
    return amp[k - 2 : k + 3].max()

sos = butter(4, [900, 1700], btype="bandpass", fs=fs, output="sos")
for sid in (18, 19):
    row = trend[trend.snapshot == sid].iloc[0]
    x = snaps[snaps.snapshot == sid].accel_mg.to_numpy() / 1000
    x = x - x.mean()
    bpfo = 3.5848 * row.speed_rpm / 60
    env = np.abs(hilbert(sosfiltfilt(sos, x)))
    env = env - env.mean()
    plain, envelope = spectrum(x), spectrum(env)
    top = np.argsort(envelope)[::-1][:3]
    print(f"P07 day {row.day:>3}: BPFO {bpfo:.1f} Hz | ordinary spectrum there {near(plain, bpfo) * 1000:5.1f} mg | "
          f"envelope spectrum there {near(envelope, bpfo) * 1000:5.1f} mg | biggest envelope peaks at "
          f"{sorted(int(k) for k in top)} Hz")
```

On day 76 the ordinary spectrum at BPFO has risen only a few milli-g, lost among everything else. The envelope spectrum has a peak more than ten times larger, at BPFO and its second harmonic. An inner-race defect looks similar at BPFI, with **sidebands** one shaft speed either side, because the defect rotates in and out of the loaded zone. Envelope analysis (also called demodulation, or "high-frequency resonance technique") is the standard first test for rolling-element bearings, and condition-monitoring products compute it on the sensor or the gateway, because sending raw kHz data from every pump is expensive.

## Healthy baselines

"Unusual" only means something against a baseline, and the right baseline is **this machine, in this condition**. Pumps differ (P04's kurtosis sits higher than P01's), and each pump's levels move with its load: the works pumps more water by day.

```python
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
healthy = trend[trend.pump.isin(["P01", "P02", "P04"])].copy()
healthy["period"] = healthy.hour.map(lambda h: "day (08-20)" if h in (8, 12, 16, 20) else "night (00, 04)")
print(healthy.groupby(["pump", "period"])[["rms_g", "vel_rms_mm_s", "a1x_g", "kurtosis", "env_bpfo_g"]]
      .median().round(4).to_string())
```

Overall RMS is about 20% higher by day on every pump, with no fault anywhere. A fleet-wide threshold on RMS would have to be loose enough for the noisiest pump at its busiest hour, which makes it blind to a quiet pump developing a fault. Three standard remedies:

- **One baseline per machine**, learned during a commissioning period (here, the first two weeks) when the machine is known to be in good condition.
- **Baselines per operating condition** (load, speed, product), or features normalised by the condition. Variable-speed machines are compared at similar speeds, or in orders.
- **Log features with robust statistics**: vibration amplitudes are positive and multiplicative, so their logarithms are closer to normal, and a median and MAD aren't thrown by the odd knock in the baseline (the robust z-score from Phase 5).

### Several features at once

Features move together. Velocity RMS and the 1× amplitude rise and fall together with load; a separate z-score for each counts the same evidence twice, and misses a capture where they *stop* moving together. The **Mahalanobis distance** measures distance from the baseline taking the correlations into account:

$$
D^2 = (x - \mu)^\top \Sigma^{-1} (x - \mu)
$$

where $\mu$ and $\Sigma$ are the baseline mean and covariance (of the log features). Compare two made-up captures of pump P01: one where both features are two standard deviations high (a busy hour: they move together), and one where the 1× amplitude is normal but velocity is two standard deviations high (something other than the shaft is adding vibration, such as looseness or flow noise):

```python
import numpy as np
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
cols = ["a1x_g", "vel_rms_mm_s"]
base = np.log(trend[(trend.pump == "P01") & (trend.day < 14)][cols])
mu, cov = base.mean().to_numpy(), np.cov(base.to_numpy().T)
sd = np.sqrt(np.diag(cov))
inv = np.linalg.inv(cov)
print("baseline correlation of log 1x and log velocity:", round(base.corr().iloc[0, 1], 2))

for name, z in [("both 2 sd high (busy hour)", [2, 2]), ("1x normal, velocity 2 sd high", [0, 2])]:
    d = np.array(z) * sd                                   # offset from the baseline mean, in log units
    print(f"{name:<32} largest single z {max(abs(v) for v in z)}, Mahalanobis {np.sqrt(d @ inv @ d):.1f}")
```

Each feature on its own says "two standard deviations" in both cases. Mahalanobis distance says the first is ordinary (the features moved together, as they do every afternoon) and the second is far more unusual, because with a correlation of 0.93 velocity almost never rises without the 1× amplitude. Mahalanobis distance needs a covariance estimated from enough healthy data (several times more points than features, and more if the data has outliers: `sklearn.covariance.MinCovDet` gives a robust estimate). Distance to the nearest of a few k-means centres, or an Isolation Forest, play the same role when "normal" has several distinct operating modes.

## Thresholds from a false-alarm budget

The maintenance manager's budget: **at most one false alarm a week across the eight pumps**. Translate that into numbers the detector can be tuned to:

- 8 pumps × 6 captures a day = 48 checks a day, 336 a week.
- If every check were independent, the chance that a healthy check alarms would have to be below 1 in 336, about 0.3%.

Now look at the scores of healthy data in a calibration period (days 14 to 27, after the baseline and before any fault started). Score each capture by its largest robust z-score over six log features:

```python
import numpy as np
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
FEATURES = ["env_bpfo_g", "env_bpfi_g", "a1x_g", "a2x_g", "kurtosis", "vel_rms_mm_s"]

def score(trend, base_days=14):
    out = []
    for pump, t in trend.groupby("pump"):
        logs = np.log(t[FEATURES])
        base = logs[t.day < base_days]
        med = base.median()
        mad = (base - med).abs().median() * 1.4826          # robust standard deviation
        z = (logs - med) / mad
        out.append(t.assign(score=z.max(axis=1), feature=z.idxmax(axis=1)))
    return pd.concat(out)

s = score(trend)
calib = s[(s.day >= 14) & (s.day < 28)]
print(f"{len(calib)} healthy checks in the calibration period")
for q in (0.9, 0.99, 0.997):
    print(f"  {q:.1%} quantile of the score: {calib.score.quantile(q):8.1f}")
print("the largest scores and what drove them:")
print(calib.nlargest(6, "score")[["pump", "day", "hour", "score", "feature", "peak_g"]].to_string(index=False))
```

The 99% quantile is around 4, as you'd expect for z-scores, but the tail above it is something else entirely: scores in the hundreds, all driven by kurtosis, each with a peak of 1.4 to 2.6 g. Those are **knocks**: someone hitting the pipework, a valve slamming. They're real events in the signal and not faults. A threshold at the 99.7% quantile would sit among them and be meaningless.

The fix isn't a higher threshold. A developing fault is **persistent**: it's there at the next capture and the one after. A knock is a single capture. So alarm only when the score exceeds the threshold in **k of the last n** captures. If single checks false-alarm independently with probability $p$, requiring 2 of 3 brings it down to about $3p^2$, and 3 of 3 to $p^3$. At $p = 1\%$, that's 0.03% and 0.0001%.

Try thresholds and persistence rules against the whole history, counting false alarms on the four healthy pumps (after the baseline period) and the day each faulty pump was first flagged:

```python
import numpy as np
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
pumps = pd.read_csv("data/vibration_pumps.csv").set_index("pump")
FEATURES = ["env_bpfo_g", "env_bpfi_g", "a1x_g", "a2x_g", "kurtosis", "vel_rms_mm_s"]

def score(trend, base_days=14):
    out = []
    for pump, t in trend.groupby("pump"):
        logs = np.log(t[FEATURES])
        base = logs[t.day < base_days]
        med = base.median()
        mad = (base - med).abs().median() * 1.4826
        out.append(t.assign(score=((logs - med) / mad).max(axis=1)))
    return pd.concat(out)

def alarm_days(t, threshold, k, n):
    """Days on which the score exceeded the threshold in at least k of the last n captures."""
    over = (t.score > threshold).astype(int).to_numpy()
    recent = np.convolve(over, np.ones(n, dtype=int))[: len(over)]
    return t.day[recent >= k]

s = score(trend)
s = s[s.day >= 14]
for threshold in (5, 6):
    for k, n in ((1, 1), (2, 3), (3, 3)):
        healthy_alarms, found = 0, []
        for pump, t in s.groupby("pump"):
            days = alarm_days(t, threshold, k, n)
            if pumps.loc[pump, "fault"] == "none":
                healthy_alarms += days.nunique()
            else:
                info = pumps.loc[pump]
                early = days[days < info.onset_day]
                first = days[days >= info.onset_day].min()
                found.append(f"{pump} day {first} ({int(info.end_day - first)} d before removal{', + early alarm' if len(early) else ''})")
        print(f"z > {threshold}, {k} of {n}: healthy alarm-days {healthy_alarms:>3} | " + "; ".join(found))
```

Read the table the way the maintenance manager would. With no persistence rule, both thresholds produce dozens of false alarm-days (knocks, and the event described in the next section) and flag every faulty pump before its fault started. At z > 6, two of three cuts the false alarm-days to 3 and three of three to none, while still flagging each faulty pump 40 to 65 days before it was removed. At z > 5, even three of three leaves 10. The cost of persistence is a few hours of delay (two more captures), which is nothing against a warning measured in weeks. That trade, a little delay for far fewer false alarms, is the core of alarm design.

:::warning Count alarms the way people experience them
Report false alarms **per pump per day (or week)**, counted as episodes, not as the fraction of captures above a line. "99.9% specificity" sounds excellent; at 48 checks a day it's a false alarm every three weeks, and across a fleet of 500 pumps it's 24 a day. The unit that matters is the one in the budget.
:::

## Drift: when normal moves

One healthy pump produced most of the false alarms that survive a persistence rule. Look at it:

```python
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
t = trend[trend.pump == "P03"]
weekly = t.groupby(t.day // 7 * 7)[["rms_g", "vel_rms_mm_s", "a1x_g", "a2x_g", "kurtosis", "crest"]].median()
print(weekly.loc[49:91].round(4).to_string())
```

On day 70 every level-based feature (RMS, velocity, 1×, 2×) jumped by about 35% at once, while the shape features (kurtosis, crest factor) didn't move. The maintenance log says a fitter re-mounted P03's sensor that day. A different mounting changes the transmission path from the machine to the sensor: the machine didn't change, the measurement did.

That signature (every amplitude scaled by the same factor, overnight, with no change in shape or in the ratios between orders) is characteristic of a **sensor or mounting change**. A real fault grows over days and moves specific features. Drift in condition monitoring comes in several forms:

- **Step changes** from maintenance: sensor re-mounts, a new coupling, a rebuilt pump. Handle them in the process: maintenance work orders trigger a **re-baseline** (a new commissioning period) for that machine, and the detector suppresses alarms on it meanwhile, with a visible "learning" status.
- **Slow drift** in the operating point: seasonal temperature, a slowly fouling impeller, a change in what the plant produces. Baselines that are refreshed on a rolling window adapt to it, but beware: a rolling baseline also adapts to a slowly developing fault. Keep the commissioning baseline as a reference and alarm on both.
- **Sensor faults**: a loose sensor (noisy, with random knocks), a dead channel (flat), a saturated one (clipped peaks). Check for them explicitly, with their own alarms routed to instrumentation, not mechanical maintenance.

Here's the re-baseline in action: refit P03's baseline from the two weeks after the re-mount, and score again:

```python
import numpy as np
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
FEATURES = ["env_bpfo_g", "env_bpfi_g", "a1x_g", "a2x_g", "kurtosis", "vel_rms_mm_s"]
t = trend[trend.pump == "P03"]
logs = np.log(t[FEATURES])

def zmax(base_rows):
    base = logs[base_rows]
    med = base.median()
    mad = (base - med).abs().median() * 1.4826
    return ((logs - med) / mad).max(axis=1)

old = zmax(t.day < 14)
new = zmax((t.day >= 70) & (t.day < 84))
after = t.day >= 84
print(f"after day 84 ({after.sum()} captures):")
print(f"  original baseline: median score {old[after].median():.1f}, captures above 4: {(old[after] > 4).sum()}")
print(f"  re-baselined:      median score {new[after].median():.1f}, captures above 4: {(new[after] > 4).sum()}")
```

## Streaming statistics on the device

So far a server did the work. Increasingly the sensor itself computes features and baselines, and sends only a few numbers or an alarm: radio time is the main cost of a battery-powered sensor (see the power budgets in [Reliable firmware](/learn/embedded-systems/reliable-firmware)), and a site may have no network at all. The device can't store months of history to take a median, so it keeps **running statistics** that update with each new value.

The obvious way, accumulating $\sum x$ and $\sum x^2$ and computing $\frac{1}{n}\sum x^2 - \bar{x}^2$, fails in floating point when the mean is large compared with the spread: both terms are huge and nearly equal, and their difference is mostly rounding error. **Welford's algorithm** updates the mean and the sum of squared deviations directly, and stays accurate:

$$
\delta = x - \bar{x}, \qquad \bar{x} \leftarrow \bar{x} + \frac{\delta}{n}, \qquad M_2 \leftarrow M_2 + \delta\,(x - \bar{x}), \qquad s^2 = \frac{M_2}{n - 1}
$$

The difference shows up quickly in `f32`, the only fast float type on a Pico 2 (whose Cortex-M33 cores have a single-precision FPU; the original Pico's M0+ has none):

```python
import numpy as np

rng = np.random.default_rng(3)
values = (20_000 + rng.normal(0, 3, 5000)).astype(np.float32)   # e.g. a raw count with a large offset

s = np.float32(0)
sq = np.float32(0)
for v in values:
    s += v
    sq += v * v
n = np.float32(len(values))
naive = (sq - s * s / n) / (n - 1)

mean = np.float32(0)
m2 = np.float32(0)
for i, v in enumerate(values, start=1):
    delta = v - mean
    mean += delta / np.float32(i)
    m2 += delta * (v - mean)
welford = m2 / np.float32(len(values) - 1)

print(f"true variance (float64): {values.astype(np.float64).var(ddof=1):.4f}")
print(f"naive, float32:          {naive:.4f}")
print(f"Welford, float32:        {welford:.4f}")
```

In firmware it's a few lines, and it's the same code whether it tracks a baseline during commissioning or a statistic over each capture:

```rust
/// Running mean and variance (Welford). f32, so it's fast on a Cortex-M4F or M33.
struct Running {
    n: u32,
    mean: f32,
    m2: f32,
}

impl Running {
    const fn new() -> Self {
        Running { n: 0, mean: 0.0, m2: 0.0 }
    }

    fn push(&mut self, x: f32) {
        self.n += 1;
        let delta = x - self.mean;
        self.mean += delta / self.n as f32;
        self.m2 += delta * (x - self.mean);
    }

    fn variance(&self) -> Option<f32> {
        if self.n < 2 { None } else { Some(self.m2 / (self.n - 1) as f32) }
    }
}

fn main() {
    let mut r = Running::new();
    for x in [20_001.0, 19_998.0, 20_003.0, 19_999.0, 20_000.0] {
        r.push(x);
    }
    println!("mean {:.2}, variance {:?}", r.mean, r.variance());
    assert!((r.mean - 20_000.2).abs() < 0.01);
    assert!((r.variance().unwrap() - 3.7).abs() < 0.01);
}
```

Two practical extensions. An **exponentially weighted** mean and variance (the EMA idea) tracks slow drift with fixed memory. And because medians can't be updated cheaply, devices often use the mean and standard deviation of **log** features with a clip on each new value (say at the baseline mean plus 5 standard deviations) so one knock can't drag the baseline.

## Worked case: a detector the maintenance team will trust

Put it together for the water utility. The design decisions, each traceable to something above:

1. **Features**: log envelope amplitudes at BPFO and BPFI, log 1× and 2×, log kurtosis, log velocity RMS.
2. **Baseline**: per pump, robust median and MAD over the first 14 days; re-baselined for 14 days after a maintenance event on that pump.
3. **Score**: the largest absolute z-score, remembering which feature it came from (the diagnosis).
4. **Alarm**: score above 6 in 3 consecutive captures (the alarm comes 8 hours after the first one), then **latched** until someone acknowledges it, so a fault produces one alarm, not one per capture.
5. **Message**: the pump, the feature that drove it, its value against baseline, and what it usually means.

```python
import numpy as np
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
pumps = pd.read_csv("data/vibration_pumps.csv").set_index("pump")
FEATURES = ["env_bpfo_g", "env_bpfi_g", "a1x_g", "a2x_g", "kurtosis", "vel_rms_mm_s"]
MEANING = {
    "env_bpfo_g": "outer-race bearing defect", "env_bpfi_g": "inner-race bearing defect",
    "a1x_g": "imbalance (or bent shaft)", "a2x_g": "misalignment (or looseness)",
    "kurtosis": "impacts: bearing damage, looseness or rubbing", "vel_rms_mm_s": "overall severity",
}
MAINTENANCE = {"P03": 70}            # from the maintenance log: sensor re-mounted on P03 on day 70
THRESHOLD, PERSIST, BASE_DAYS = 6.0, 3, 14

alarms = []
for pump, t in trend.groupby("pump"):
    t = t.reset_index(drop=True)
    logs = np.log(t[FEATURES])
    start = MAINTENANCE.get(pump)
    scores, which = [], []
    for i, row in t.iterrows():
        base_from = start if start is not None and row.day >= start else 0
        if row.day < base_from + BASE_DAYS:                 # learning: no alarms
            scores.append(0.0)
            which.append(None)
            continue
        base = logs[(t.day >= base_from) & (t.day < base_from + BASE_DAYS)]
        med = base.median()
        mad = (base - med).abs().median() * 1.4826
        z = (logs.loc[i] - med) / mad
        scores.append(z.max())
        which.append(z.idxmax())
    run = 0
    for i, sc in enumerate(scores):
        run = run + 1 if sc > THRESHOLD else 0
        if run == PERSIST:                                  # latched: one alarm per pump
            row = t.loc[i]
            ratio = row[which[i]] / np.exp(np.log(t[FEATURES])[which[i]].iloc[: 6 * BASE_DAYS].median())
            alarms.append((pump, int(row.day), int(row.hour), which[i], ratio))
            break

pump_days = trend[trend.day >= BASE_DAYS].groupby("pump").day.nunique()
for pump, day, hour, feature, ratio in alarms:
    info = pumps.loc[pump]
    verdict = "FALSE ALARM" if info.fault == "none" else f"true: {info.fault}, {int(info.end_day - day)} days before removal"
    print(f"ALARM {pump} day {day} {hour:02d}:00  {feature} at {ratio:.1f}x baseline: {MEANING[feature]}   [{verdict}]")
healthy = [p for p in pumps.index if pumps.loc[p, "fault"] == "none"]
false = sum(1 for a in alarms if a[0] in healthy)
print(f"false alarms: {false} in {pump_days[healthy].sum()} healthy pump-days")
```

Every fault is flagged with the right feature and 40 to 65 days of warning, and the healthy pumps, including the re-mounted one, stay quiet. Two honest caveats belong in the report to the manager. First, **zero false alarms in 424 healthy pump-days doesn't prove the rate is zero**: by the "rule of three", the 95% upper bound on a rate with no events in $T$ is about $3/T$, so here roughly one false alarm per 140 pump-days, or one every two and a half weeks across eight pumps. That's within the budget of one a week, and it's all the data can support so far; keep counting in operation. Second, four faults is four faults: the thresholds were tuned with them in view, so the detection times are optimistic until the detector has caught faults it was not tuned on.

## Remaining useful life, briefly

Once a fault is detected, the next question is "how long have we got?". **Remaining useful life** (RUL) estimation ranges from simple to research-grade:

- **Trend extrapolation**: fit the growth of the diagnostic feature (often exponential, so a straight line in log scale) and extrapolate to the level at which this kind of machine has been repaired or failed before.
- **Similarity-based**: compare the current trajectory with past run-to-failure histories of similar machines.
- **Physics-based** models of crack growth or wear, used where the stakes justify them (aircraft engines, wind-turbine gearboxes).

Here's the first, for P07, made on day 80 with the envelope amplitude, extrapolated to the 0.3 g at which a bearing of this type failed before (in this plant's maintenance history; the number is the kind of thing a reliability engineer keeps):

```python
import numpy as np
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
t = trend[trend.pump == "P07"]
daily = t.groupby("day").env_bpfo_g.median()
recent = daily.loc[66:80]
slope, intercept = np.polyfit(recent.index, np.log(recent.to_numpy()), 1)
limit = 0.3
predicted = (np.log(limit) - intercept) / slope

# a rough interval: refit on bootstrap resamples of the same 15 days
rng = np.random.default_rng(0)
days, logs = recent.index.to_numpy(), np.log(recent.to_numpy())
estimates = []
for _ in range(500):
    i = rng.integers(0, len(days), len(days))
    b, a = np.polyfit(days[i], logs[i], 1)
    estimates.append((np.log(limit) - a) / b)
low, high = np.percentile(estimates, [5, 95])
print(f"doubling time of the envelope amplitude: {np.log(2) / slope:.1f} days")
print(f"predicted to reach {limit} g on day {predicted:.0f} (90% range {low:.0f} to {high:.0f}); it failed on day 101")
```

The estimate is six days early, which would have been fine for planning. But look at the interval: 94 to 96, reassuringly narrow, and it doesn't contain the actual failure day. It only covers the noise around a straight line in log scale, not the real uncertainties (whether growth stays exponential, what the right failure level is for this machine, how the load changes). In practice RUL is reported as a planning window ("change the bearing within three weeks"), revised with every new capture, and the decision rests on the cost of a planned repair against the cost of a failure.

## Common mistakes

- **Training a "normal" model on data that includes faults**, or on a period you haven't checked. The baseline defines normal; make sure it was.
- **One threshold for a whole fleet** on a feature that differs between machines and with load.
- **Tuning on the faults you have and reporting the same numbers** as expected performance.
- **Counting false alarms per capture** instead of per machine per week, as experienced by the people who respond.
- **No persistence rule**, so every knock is an alarm; or no latching, so one fault sends forty alarms.
- **Ignoring maintenance events**, then deciding the detector "doesn't work" when it fires after every sensor re-mount.
- **Relying on overall RMS for bearings**, which moves only when the damage is already severe.
- **Naive variance in `f32` on the device**, which goes badly wrong when the mean is large.

## How it's done at work

Condition monitoring is an established discipline with its own standards (ISO 17359 for the general programme, ISO 13373 for vibration condition monitoring, ISO 20816 for vibration severity of different machine classes) and qualified analysts (ISO 18436 certifies them), so the first job is to fit in with how the maintenance team already works: their criticality ranking of machines, their work-order system, their alarm levels (often "alert" and "danger" per machine, set from baseline multiples or the standards' zones). Data scientists add what's hard to do by hand: per-machine baselines at scale, multivariate scores, alarm suppression during known events, and automatic first-pass diagnosis. Reviewers ask: what's the false-alarm rate per machine per month, measured how? How long is the warning before failure for each fault type, and how many faults is that based on? What happens after maintenance? Who receives an alarm, and what are they expected to do with it? And for the device: what does it send, how often, and what does it do when the network is down?

## Practice

:::exercise edge-bearing-frequencies Bearing defect frequencies
Write `defect_frequencies(rpm, balls, ball_d, pitch_d, contact_deg=0.0)` returning a dict with keys `"BPFO"`, `"BPFI"`, `"BSF"` and `"FTF"`, each in Hz, using the formulas in the lesson (`contact_deg` is in degrees; the shaft frequency is `rpm / 60`).

Then write `closest_fault(peak_hz, rpm, balls, ball_d, pitch_d, tolerance=0.02)`: the name of the defect frequency (or of its 2nd or 3rd harmonic, still reported by the base name) closest to `peak_hz`, provided the relative difference `abs(peak - f) / f` is at most `tolerance`; otherwise `None`.

@@starter
import math

def defect_frequencies(rpm, balls, ball_d, pitch_d, contact_deg=0.0):
    pass

def closest_fault(peak_hz, rpm, balls, ball_d, pitch_d, tolerance=0.02):
    pass

@@solution
import math

def defect_frequencies(rpm, balls, ball_d, pitch_d, contact_deg=0.0):
    fr = rpm / 60
    r = ball_d / pitch_d * math.cos(math.radians(contact_deg))
    return {
        "BPFO": balls / 2 * fr * (1 - r),
        "BPFI": balls / 2 * fr * (1 + r),
        "BSF": pitch_d / (2 * ball_d) * fr * (1 - r * r),
        "FTF": fr / 2 * (1 - r),
    }

def closest_fault(peak_hz, rpm, balls, ball_d, pitch_d, tolerance=0.02):
    best, best_err = None, None
    for name, f in defect_frequencies(rpm, balls, ball_d, pitch_d).items():
        for h in (1, 2, 3):
            err = abs(peak_hz - h * f) / (h * f)
            if err <= tolerance and (best_err is None or err < best_err):
                best, best_err = name, err
    return best

@@tests
def test_6205():
    """A 6205-size bearing at 1480 rpm"""
    f = defect_frequencies(1480, 9, 7.94, 39.04)
    assert abs(f["BPFO"] - 88.42) < 0.01 and abs(f["BPFI"] - 133.58) < 0.01
    assert abs(f["BSF"] - 58.13) < 0.01 and abs(f["FTF"] - 9.82) < 0.01

def test_contact_angle():
    """A 15 degree contact angle moves BPFO and BPFI towards each other"""
    f0 = defect_frequencies(3000, 12, 10, 50)
    f15 = defect_frequencies(3000, 12, 10, 50, contact_deg=15)
    assert f15["BPFO"] > f0["BPFO"] and f15["BPFI"] < f0["BPFI"]
    assert abs(f15["BPFO"] - 6 * 50 * (1 - 0.2 * 0.9659258)) < 1e-3

def test_closest():
    """Finds the defect behind a peak, including harmonics, within 2%"""
    assert closest_fault(88.9, 1480, 9, 7.94, 39.04) == "BPFO"
    assert closest_fault(267.0, 1480, 9, 7.94, 39.04) == "BPFI"      # 2 x 133.6
    assert closest_fault(24.7, 1480, 9, 7.94, 39.04) is None          # the shaft itself

@@hint
`math.cos(math.radians(contact_deg))`. Check harmonics with `for h in (1, 2, 3)` and compare `abs(peak - h * f) / (h * f)`.
:::

:::exercise edge-welford Streaming mean and variance
Write a class `Running` with `push(x)`, and properties or methods `count()`, `mean()` and `variance()` (the sample variance, dividing by n − 1; `None` with fewer than 2 values), using **Welford's algorithm**. Don't store the values.

Then add `merge(other)`, which returns a new `Running` equal to having pushed both sets of values (devices compute statistics per capture and a gateway combines them). With counts $n_a, n_b$, means $\bar a, \bar b$ and sums of squared deviations $M_a, M_b$: $n = n_a + n_b$, $\delta = \bar b - \bar a$, mean $= \bar a + \delta\, n_b / n$, $M = M_a + M_b + \delta^2 n_a n_b / n$.

@@starter
class Running:
    def __init__(self):
        pass

    def push(self, x):
        pass

    def count(self):
        pass

    def mean(self):
        pass

    def variance(self):
        pass

    def merge(self, other):
        pass

@@solution
class Running:
    def __init__(self):
        self.n = 0
        self.m = 0.0
        self.m2 = 0.0

    def push(self, x):
        self.n += 1
        delta = x - self.m
        self.m += delta / self.n
        self.m2 += delta * (x - self.m)

    def count(self):
        return self.n

    def mean(self):
        return self.m

    def variance(self):
        return self.m2 / (self.n - 1) if self.n >= 2 else None

    def merge(self, other):
        out = Running()
        out.n = self.n + other.n
        if out.n == 0:
            return out
        delta = other.m - self.m
        out.m = self.m + delta * other.n / out.n
        out.m2 = self.m2 + other.m2 + delta * delta * self.n * other.n / out.n
        return out

@@tests
import statistics

def test_basic():
    """Mean and sample variance of a few values"""
    r = Running()
    for x in [2, 4, 4, 4, 5, 5, 7, 9]:
        r.push(x)
    assert r.count() == 8 and r.mean() == 5
    assert abs(r.variance() - statistics.variance([2, 4, 4, 4, 5, 5, 7, 9])) < 1e-12

def test_too_few():
    """No variance from fewer than two values"""
    r = Running()
    assert r.variance() is None
    r.push(3.0)
    assert r.variance() is None and r.mean() == 3.0

def test_large_offset():
    """Accurate when the mean is huge compared with the spread (the naive formula fails here)"""
    values = [1e9 + v for v in [0.1, -0.3, 0.2, 0.05, -0.15, 0.4, -0.2]]
    r = Running()
    for v in values:
        r.push(v)
    assert abs(r.variance() - statistics.variance([v - 1e9 for v in values])) < 1e-6

def test_merge():
    """Merging two halves equals pushing everything"""
    a, b, whole = Running(), Running(), Running()
    xs = [3.1, 2.7, 9.4, -1.2, 5.5, 6.0, 0.3, 8.8, 4.4]
    for x in xs[:4]:
        a.push(x)
    for x in xs[4:]:
        b.push(x)
    for x in xs:
        whole.push(x)
    m = a.merge(b)
    assert m.count() == 9 and abs(m.mean() - whole.mean()) < 1e-12 and abs(m.variance() - whole.variance()) < 1e-9

@@hint
`delta = x - mean; mean += delta / n; m2 += delta * (x - mean)`, in that order: the last line uses the *updated* mean.
:::

:::exercise edge-alarm-budget Thresholds and persistence
Write `threshold_for_budget(healthy_scores, checks_per_day, false_per_day)`: the value of `numpy.quantile(healthy_scores, 1 - false_per_day / checks_per_day)`, assuming each check is independent.

Write `persistent_alarms(scores, threshold, k, n)`: a list of booleans, one per score, that is `True` where at least `k` of the last `n` scores (including the current one, fewer at the start) are **above** the threshold.

Write `alarm_episodes(flags)`: the number of separate runs of `True` (an alarm that stays on for many checks is one episode).

@@starter
import numpy as np

def threshold_for_budget(healthy_scores, checks_per_day, false_per_day):
    pass

def persistent_alarms(scores, threshold, k, n):
    pass

def alarm_episodes(flags):
    pass

@@solution
import numpy as np

def threshold_for_budget(healthy_scores, checks_per_day, false_per_day):
    return float(np.quantile(healthy_scores, 1 - false_per_day / checks_per_day))

def persistent_alarms(scores, threshold, k, n):
    over = [s > threshold for s in scores]
    return [sum(over[max(0, i - n + 1) : i + 1]) >= k for i in range(len(over))]

def alarm_episodes(flags):
    return sum(1 for i, f in enumerate(flags) if f and (i == 0 or not flags[i - 1]))

@@tests
import numpy as np

def test_budget():
    """48 checks a day, one false alarm a week: the 1 - 1/336 quantile"""
    scores = np.arange(10_000) / 100
    t = threshold_for_budget(scores, 48, 1 / 7)
    assert abs(t - np.quantile(scores, 1 - 1 / 336)) < 1e-12

def test_persistence():
    """A single spike is ignored by 2-of-3; a sustained rise is not"""
    scores = [1, 9, 1, 1, 7, 8, 9, 2]
    assert persistent_alarms(scores, 5, 2, 3) == [False, False, False, False, False, True, True, True]
    assert persistent_alarms(scores, 5, 1, 1) == [s > 5 for s in scores]

def test_strictly_above():
    """Equal to the threshold is not above it"""
    assert persistent_alarms([5, 5, 5], 5, 1, 1) == [False, False, False]

def test_episodes():
    """Runs of True count once each"""
    assert alarm_episodes([False, True, True, False, True, False, False, True, True]) == 3
    assert alarm_episodes([]) == 0 and alarm_episodes([True]) == 1
:::

:::exercise edge-pump-detector A detector for the pump fleet
Write `first_alarms(trend)` that takes the whole `vibration_trend.csv` DataFrame and returns a dict mapping **every** pump to the day of its first alarm (an int), or `None` if it never alarms. You may use any features and rules you like, but only the data: the tests check outcomes, not your method. The only extra knowledge you may use is the maintenance log: P03's sensor was re-mounted on day 70.

The requirements, as the maintenance manager wrote them:

- no alarms on the healthy pumps P01 to P04, ever;
- no alarm on any pump during its first 14 days (commissioning);
- every faulty pump (P05 to P08) flagged at least 25 days before its `end_day`, and not before its fault began (`onset_day`, which you may not use in your code).

@@starter
import numpy as np
import pandas as pd

def first_alarms(trend):
    pass

@@solution
import numpy as np
import pandas as pd

FEATURES = ["env_bpfo_g", "env_bpfi_g", "a1x_g", "a2x_g", "kurtosis", "vel_rms_mm_s"]
MAINTENANCE = {"P03": 70}

def first_alarms(trend, threshold=6.0, persist=3, base_days=14):
    result = {}
    for pump, t in trend.groupby("pump"):
        t = t.sort_values(["day", "hour"]).reset_index(drop=True)
        logs = np.log(t[FEATURES])
        start = MAINTENANCE.get(pump)
        run, result[pump] = 0, None
        for i, row in t.iterrows():
            base_from = start if start is not None and row.day >= start else 0
            if row.day < base_from + base_days:
                run = 0
                continue
            base = logs[(t.day >= base_from) & (t.day < base_from + base_days)]
            med = base.median()
            mad = (base - med).abs().median() * 1.4826
            score = ((logs.loc[i] - med) / mad).max()
            run = run + 1 if score > threshold else 0
            if run >= persist:
                result[pump] = int(row.day)
                break
    return result

@@tests
import pandas as pd

trend = pd.read_csv("data/vibration_trend.csv")
pumps = pd.read_csv("data/vibration_pumps.csv").set_index("pump")
result = first_alarms(trend)

def test_every_pump():
    """Returns a day or None for every pump"""
    assert set(result) == set(pumps.index)
    assert all(v is None or isinstance(v, int) for v in result.values())

def test_no_false_alarms():
    """The healthy pumps never alarm"""
    for p in ["P01", "P02", "P03", "P04"]:
        assert result[p] is None, f"{p} alarmed on day {result[p]}"

def test_warning_time():
    """Each fault is flagged after it began and at least 25 days before removal"""
    for p in ["P05", "P06", "P07", "P08"]:
        info = pumps.loc[p]
        assert result[p] is not None, f"{p} never alarmed"
        assert result[p] >= info.onset_day, f"{p} alarmed on day {result[p]}, before its fault began"
        assert info.end_day - result[p] >= 25, f"{p}: only {info.end_day - result[p]} days of warning"

def test_commissioning():
    """Nothing in the first 14 days"""
    assert all(v is None or v >= 14 for v in result.values())

@@hint
Start from the worked case: per-pump median and MAD of the log features over the first 14 days, the largest z-score per capture, and an alarm after 3 consecutive captures above 6.

@@hint
For P03, use days 70 to 83 as the baseline for captures from day 70 on, and don't alarm during those 14 days.
:::

:::quiz edge-pdm-check Quick check
? A bearing has an outer-race defect. Which feature is likely to rise first?
- [ ] Velocity RMS from 10 Hz to 1 kHz
- [x] The envelope spectrum amplitude at the outer-race defect frequency
- [ ] The 1× amplitude
> The defect's impacts ring the housing at high frequency; the envelope recovers their repetition rate long before the overall level moves.

? Your detector's score on healthy data has a 99th percentile of 4, but a few captures score above 200, all with a very high kurtosis and a single large peak. What do you do?
- [ ] Set the threshold above 200
- [ ] Remove kurtosis from the features
- [x] Treat them as one-off impacts and require the score to persist over several captures before alarming
> Knocks are real but transient; persistence removes them without blinding the detector to impulsive faults that persist.

? Every amplitude feature of one pump jumps by 35% overnight, while kurtosis, crest factor and the ratios between orders stay the same. Most likely?
- [ ] A rapidly developing bearing fault
- [x] A change in the measurement, such as the sensor being re-mounted; check the maintenance log and re-baseline
- [ ] Imbalance
> A real fault grows over days and moves specific features; a uniform overnight scale change is the signature of the measurement path.

? A plant has 300 monitored machines with 6 checks a day each, and the team can handle 2 false alarms a day. With independent checks and no persistence rule, what false-alarm probability per check do you need?
- [ ] 2%
- [ ] 0.1%
- [x] About 0.11%
> 300 × 6 = 1,800 checks a day; 2 / 1,800 ≈ 0.0011.

? Your detector had zero false alarms in 300 healthy machine-days. What can you honestly say?
- [ ] The false-alarm rate is zero
- [x] The rate is probably below about 1 per 100 machine-days (the rule of three), and you should keep counting in operation
- [ ] Nothing at all
> With no events in T, the 95% upper bound on the rate is about 3/T.
:::

## What's next

You've built detectors from healthy data alone. [Quantization: from float32 to int8](/learn/edge-ai/quantization) returns to the gesture model and makes it small enough for a microcontroller, and the same integer techniques apply to the features and statistics in this lesson when they move onto the sensor.
