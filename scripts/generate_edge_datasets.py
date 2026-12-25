"""Generate the Phase 14 (Edge AI) datasets in public/data.

Pump vibration, for the sampling/spectra and the anomaly-detection / predictive-maintenance lessons:

* vibration_pumps.csv: one row per pump. Eight centrifugal pumps at a water-treatment works, each driven by a
  4-pole motor (about 1,480 rpm) with a 6-vane impeller and a 6205-size deep-groove ball bearing (9 balls, ball
  diameter 7.94 mm, pitch diameter 39.04 mm, contact angle 0). Four stay healthy; four develop a fault
  (imbalance, misalignment, an outer-race defect, an inner-race defect). onset_day is the simulator's truth (in
  real life nobody knows it); end_day is when the pump was taken out of service, and end_reason says why.
* vibration_trend.csv: what a condition-monitoring system stores. Every 4 hours (hour 0, 4, ..., 20) each pump's
  sensor captures one second of acceleration at 4,096 samples a second, and the system keeps a row of features
  computed from it (definitions in `features` below; the lessons recompute them from the raw snapshots).
  Rows stop at a pump's end_day. Built in on purpose: daily load cycles that move the levels without any fault,
  occasional knocks on the pipework (one big impulse in a snapshot), and pump P03's sensor re-mounted on day 70
  (a step change in level and a shifted resonance, with no fault).
* vibration_snapshots.csv: the raw acceleration, in integer milli-g, of 24 of those snapshots (3 per pump),
  4,096 samples each, in time order. `snapshot` matches the snapshot column of vibration_trend.csv.

Wrist gestures with people, for the data-collection and field-evaluation lesson (gestures.csv is untouched):

* gestures_people.csv: the same four gestures as gestures.csv (25 Hz, 40-sample windows, x/y/z in g), but
  recorded from 10 named people in 2 sessions each, so that splits by person and by session are possible. Each
  person has their own wrist angle (and a habitual posture for each activity), speed, size of movement, way of
  drawing a circle and sensor noise, so features that encode posture let a random split memorise people. The idle
  class has three activities: rest, typing and walking (walking is the realistic look-alike for wave).
* gesture_stream.csv: two further people (p11 and p12, in neither gesture file) wearing the device for 12
  minutes each during a warehouse shift, logged as raw signed 16-bit counts (16,384 per g) at 25 Hz, exactly as
  the device's shadow-mode log would hold them. The wrist turns smoothly (over about 0.6 s) between activities.
  The sensor's low-pass filter was left at its widest setting, so vibration from a hand-held power tool (18-23 Hz)
  aliases into the gesture band.
* gesture_stream_labels.csv: the ground truth for the stream, labelled afterwards from video: one row per
  segment with start_ms (inclusive), end_ms (exclusive) and the activity (rest, typing, walking, tool, or a
  gesture: wave, shake, circle).

Everything is synthetic and seeded: running the script twice gives byte-identical files.
Run from the repo root:  python scripts/generate_edge_datasets.py
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.signal import butter, hilbert, sosfiltfilt

OUT = Path(__file__).resolve().parent.parent / "public" / "data"

# ---------------------------------------------------------------------------------------------
# Pump vibration
# ---------------------------------------------------------------------------------------------
FS = 4096                      # samples per second
N_SNAP = 4096                  # one second per snapshot: 1 Hz FFT bins
DAYS = 120
HOURS = (0, 4, 8, 12, 16, 20)
VANES = 6
BALLS, BALL_D, PITCH_D = 9, 7.94, 39.04
BPFO_X = BALLS / 2 * (1 - BALL_D / PITCH_D)       # outer-race defect frequency / shaft frequency (about 3.585)
BPFI_X = BALLS / 2 * (1 + BALL_D / PITCH_D)       # inner-race defect frequency / shaft frequency (about 5.415)
ENV_BAND = (900, 1700)                            # Hz: the band around the housing resonance used for envelopes

# pump, fault, onset_day, end_day, end_reason
PUMPS = [
    ("P01", "none", None, DAYS, "still running"),
    ("P02", "none", None, DAYS, "still running"),
    ("P03", "none", None, DAYS, "still running"),      # sensor re-mounted on day 70
    ("P04", "none", None, DAYS, "still running"),
    ("P05", "imbalance", 38, 96, "removed for balancing"),
    ("P06", "misalignment", 30, 104, "removed for realignment"),
    ("P07", "outer_race", 52, 101, "bearing failed"),
    ("P08", "inner_race", 61, 109, "bearing failed"),
]
REMOUNT_PUMP, REMOUNT_DAY = "P03", 70


def severity(day: float, onset: int | None, end: int) -> float:
    """0 before onset, rising exponentially to 1 at the end day."""
    if onset is None or day < onset:
        return 0.0
    x = min(1.0, (day - onset) / (end - onset))
    r = 3.0
    return (math.exp(r * x) - 1) / (math.exp(r) - 1)


def impulse_response(fres: float, tau: float) -> np.ndarray:
    t = np.arange(int(0.012 * FS)) / FS
    return np.exp(-t / tau) * np.sin(2 * math.pi * fres * t)


def snapshot(rng: np.random.Generator, pump: dict, day: int, hour: int) -> tuple[np.ndarray, float]:
    """One second of acceleration in integer milli-g, and the shaft speed in rpm."""
    daytime = hour in (8, 12, 16, 20)
    load = float(np.clip((0.75 if daytime else 0.45) + rng.normal(0, 0.08), 0.2, 1.0))
    slip = 0.006 + 0.010 * load
    rpm = 1500 * (1 - slip) + rng.normal(0, 0.4)
    fr = rpm / 60
    t = np.arange(N_SNAP) / FS
    s = severity(day + hour / 24, pump["onset"], pump["end"])
    fault = pump["fault"]

    a1 = pump["a1"] * (0.8 + 0.4 * load)
    a2 = pump["a2"]
    a3 = 0.002
    if fault == "imbalance":
        a1 += 0.30 * s
    if fault == "misalignment":
        a1 += 0.04 * s
        a2 += 0.22 * s
        a3 += 0.07 * s
    vane = pump["vane"] * (0.6 + 0.8 * load)
    x = (a1 * np.sin(2 * math.pi * fr * t + rng.uniform(0, 2 * math.pi))
         + a2 * np.sin(2 * math.pi * 2 * fr * t + rng.uniform(0, 2 * math.pi))
         + a3 * np.sin(2 * math.pi * 3 * fr * t + rng.uniform(0, 2 * math.pi))
         + vane * np.sin(2 * math.pi * VANES * fr * t + rng.uniform(0, 2 * math.pi)))

    fres = pump["fres"]
    gain = 1.0
    if pump["name"] == REMOUNT_PUMP and day >= REMOUNT_DAY:
        fres, gain = fres * 0.88, 1.35

    # broadband: flow turbulence that grows with load, shaped a little by the housing resonance
    white = rng.normal(0, 1, N_SNAP + 200)
    shaped = np.convolve(white, impulse_response(fres, 0.0015), mode="full")[200:200 + N_SNAP]
    x = x + (0.010 + 0.012 * load) * rng.normal(0, 1, N_SNAP) + (0.006 + 0.004 * load) * shaped

    # bearing defects: an impulse each time a ball passes the defect, ringing the housing resonance
    if fault in ("outer_race", "inner_race") and s > 0:
        rate = (BPFO_X if fault == "outer_race" else BPFI_X) * fr
        times, tk = [], rng.uniform(0, 1 / rate)
        while tk < N_SNAP / FS:
            times.append(tk)
            tk += (1 / rate) * (1 + rng.normal(0, 0.01))       # 1% slip between rollers and races
        train = np.zeros(N_SNAP)
        amp = 0.03 + 1.6 * s
        for tk in times:
            k = int(tk * FS)
            m = 1.0
            if fault == "inner_race":                            # the defect rotates through the load zone
                m = 0.5 + 0.5 * math.cos(2 * math.pi * fr * tk)
            train[k] += amp * m * (1 + rng.normal(0, 0.15))
        x = x + np.convolve(train, impulse_response(fres, 0.0018), mode="full")[:N_SNAP]
        x = x + 0.05 * s * rng.normal(0, 1, N_SNAP)              # late-stage broadband rise

    # occasional knocks on the pipework: not a fault
    if rng.random() < 0.012:
        k = int(rng.integers(100, N_SNAP - 200))
        knock = np.zeros(N_SNAP)
        knock[k] = rng.uniform(1.5, 3.0) * rng.choice([-1, 1])
        x = x + np.convolve(knock, impulse_response(fres * 0.7, 0.003), mode="full")[:N_SNAP]

    mg = np.round(gain * x * 1000).astype(np.int64)
    return mg, round(rpm, 1)


def tone_amplitude(spec: np.ndarray, f: float, df: float) -> float:
    k = int(round(f / df))
    return float(spec[max(k - 2, 0):k + 3].max())


def features(mg: np.ndarray, rpm: float) -> dict:
    """The features stored in vibration_trend.csv, from one snapshot in integer milli-g."""
    x = mg / 1000.0
    x = x - x.mean()
    n = len(x)
    rms = float(np.sqrt(np.mean(x ** 2)))
    peak = float(np.abs(x).max())
    kurt = float(np.mean(x ** 4) / np.mean(x ** 2) ** 2)
    fr = rpm / 60
    df = FS / n
    win = np.hanning(n)
    spec = np.abs(np.fft.rfft(x * win)) * 2 / win.sum()                 # amplitude spectrum, g peak
    freqs = np.fft.rfftfreq(n, 1 / FS)
    # velocity RMS from 10 Hz to 1 kHz, in mm/s: divide each acceleration bin by 2*pi*f (Parseval, no window)
    full = np.fft.rfft(x)
    band = (freqs >= 10) & (freqs <= 1000)
    vel = full[band] / (2j * math.pi * freqs[band]) * 9.80665 * 1000    # mm/s
    v_rms = float(np.sqrt(2 * np.sum(np.abs(vel) ** 2)) / n)
    # envelope spectrum around the housing resonance
    sos = butter(4, ENV_BAND, btype="bandpass", fs=FS, output="sos")
    env = np.abs(hilbert(sosfiltfilt(sos, x)))
    env = env - env.mean()
    env_spec = np.abs(np.fft.rfft(env * win)) * 2 / win.sum()
    return {
        "rms_g": round(rms, 5),
        "peak_g": round(peak, 4),
        "crest": round(peak / rms, 3),
        "kurtosis": round(kurt, 3),
        "vel_rms_mm_s": round(v_rms, 4),
        "a1x_g": round(tone_amplitude(spec, fr, df), 5),
        "a2x_g": round(tone_amplitude(spec, 2 * fr, df), 5),
        "a3x_g": round(tone_amplitude(spec, 3 * fr, df), 5),
        "env_bpfo_g": round(tone_amplitude(env_spec, BPFO_X * fr, df), 5),
        "env_bpfi_g": round(tone_amplitude(env_spec, BPFI_X * fr, df), 5),
    }


def make_vibration() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(1414)
    pumps = []
    for name, fault, onset, end, reason in PUMPS:
        pumps.append({
            "name": name, "fault": fault, "onset": onset, "end": end, "reason": reason,
            "a1": float(rng.uniform(0.010, 0.022)), "a2": float(rng.uniform(0.004, 0.009)),
            "vane": float(rng.uniform(0.025, 0.045)), "fres": float(rng.uniform(1180, 1320)),
        })
    keep = {}
    for p in pumps:
        last = p["end"] - 1
        keep[(p["name"], 10, 12)] = None
        keep[(p["name"], (10 + last) // 2 if p["onset"] is None else (p["onset"] + last) // 2, 12)] = None
        keep[(p["name"], last, 12)] = None
    keep[("P03", 75, 12)] = None            # after the re-mount
    keep.pop(("P03", (10 + DAYS - 1) // 2, 12), None)
    snap_ids = {key: i for i, key in enumerate(sorted(keep))}

    rows, raw = [], []
    for p in pumps:
        for day in range(p["end"]):
            for hour in HOURS:
                mg, rpm = snapshot(rng, p, day, hour)
                key = (p["name"], day, hour)
                sid = snap_ids.get(key)
                row = {"pump": p["name"], "day": day, "hour": hour, "speed_rpm": rpm}
                row.update(features(mg, rpm))
                row["snapshot"] = "" if sid is None else sid
                rows.append(row)
                if sid is not None:
                    raw.append(pd.DataFrame({"snapshot": sid, "accel_mg": mg}))
    trend = pd.DataFrame(rows)
    snaps = pd.concat(raw).sort_values("snapshot", kind="stable").reset_index(drop=True)
    info = pd.DataFrame([{
        "pump": p["name"], "fault": p["fault"], "onset_day": "" if p["onset"] is None else p["onset"],
        "end_day": p["end"], "end_reason": p["reason"], "vanes": VANES, "bearing_balls": BALLS,
        "ball_diameter_mm": BALL_D, "pitch_diameter_mm": PITCH_D,
    } for p in pumps])
    return info, trend, snaps


# ---------------------------------------------------------------------------------------------
# Wrist gestures with people, and a field stream
# ---------------------------------------------------------------------------------------------
RATE, WIN = 25, 40


ACTIVITIES = ("rest", "typing", "walking", "wave", "shake", "circle", "tool")


def make_person(rng: np.random.Generator, name: str) -> dict:
    return {
        "name": name,
        "tilt": rng.normal(0, 0.3), "roll": rng.normal(0, 0.3),
        "speed": rng.uniform(0.7, 1.45), "size": rng.uniform(0.55, 1.5),
        "noise": rng.uniform(0.02, 0.07), "circle_y": rng.uniform(0.15, 1.0),
        "wave_y": rng.uniform(0.0, 0.3), "stride": rng.uniform(0.85, 1.0), "swing": rng.uniform(0.22, 0.45),
        # how this person habitually holds the wrist for each activity (tilt, roll offsets in radians)
        "posture": {a: (rng.normal(0, 0.35), rng.normal(0, 0.35)) for a in ACTIVITIES},
    }


def motion(rng: np.random.Generator, person: dict, activity: str, t: np.ndarray) -> np.ndarray:
    """Acceleration (n, 3) in g, without gravity or noise, for one activity over times t (seconds)."""
    n = len(t)
    out = np.zeros((n, 3))
    ph = rng.uniform(0, 2 * math.pi)
    sp, sz = person["speed"], person["size"]
    if activity == "rest":
        f, a = rng.uniform(0.2, 2.5), rng.uniform(0.0, 0.08)
        out[:, 0] = a * np.sin(2 * math.pi * f * t + ph)
        out[:, 1] = 0.5 * a * np.cos(2 * math.pi * f * t + ph)
    elif activity == "typing":
        bursts = (np.sin(2 * math.pi * rng.uniform(0.3, 0.7) * t + ph) > 0).astype(float)
        out[:, 0] = bursts * rng.uniform(0.02, 0.05) * np.sin(2 * math.pi * rng.uniform(4, 8) * t)
        out[:, 1] = bursts * rng.uniform(0.02, 0.05) * np.sin(2 * math.pi * rng.uniform(4, 8) * t + 1)
        out[:, 2] = bursts * 0.03 * np.sin(2 * math.pi * rng.uniform(4, 8) * t + 2)
    elif activity == "walking":
        f = person["stride"] * rng.uniform(0.95, 1.05)            # arm swing: one cycle per stride
        a = person["swing"] * rng.uniform(0.85, 1.15)
        out[:, 0] = a * np.sin(2 * math.pi * f * t + ph)
        out[:, 1] = 0.3 * a * np.sin(2 * math.pi * f * t + ph + 0.7)
        out[:, 2] = 0.18 * np.sin(2 * math.pi * 2 * f * t + 2 * ph)   # heel strikes, two per stride
    elif activity == "wave":
        f, a = sp * rng.uniform(1.4, 1.6), sz * rng.uniform(0.4, 0.55)
        out[:, 0] = a * np.sin(2 * math.pi * f * t + ph)
        out[:, 1] = person["wave_y"] * a * np.sin(2 * math.pi * f * t + ph + 0.5)
        out[:, 2] = 0.25 * a * np.sin(4 * math.pi * f * t + ph)
    elif activity == "shake":
        f, a = sp * rng.uniform(3.4, 3.9), sz * rng.uniform(0.55, 0.75)
        out[:, 0] = a * np.sin(2 * math.pi * f * t + ph)
        out[:, 1] = rng.uniform(0.1, 0.5) * a * np.sin(2 * math.pi * f * t + ph + 1.0)
    elif activity == "circle":
        f, a = sp * rng.uniform(0.95, 1.1), sz * rng.uniform(0.35, 0.5)
        out[:, 0] = a * np.sin(2 * math.pi * f * t + ph)
        out[:, 1] = person["circle_y"] * a * np.cos(2 * math.pi * f * t + ph)
    elif activity == "tool":
        # a hand-held power screwdriver: strong vibration at 18-23 Hz, sampled at 25 Hz with no low-pass filter
        f = rng.uniform(18.0, 23.0)
        a = rng.uniform(0.5, 0.8)
        out[:, 0] = a * np.sin(2 * math.pi * f * t + ph)
        out[:, 1] = 0.6 * a * np.sin(2 * math.pi * f * t + ph + 1.3)
        out[:, 2] = 0.3 * a * np.sin(2 * math.pi * 2 * f * t + ph)
    else:
        raise ValueError(activity)
    return out


def gravity(tilt: float, roll: float) -> np.ndarray:
    return np.array([math.sin(tilt), math.sin(roll) * math.cos(tilt), math.cos(roll) * math.cos(tilt)])


def make_gestures_people() -> pd.DataFrame:
    rng = np.random.default_rng(1415)
    people = [make_person(rng, f"p{i:02d}") for i in range(1, 11)]
    plan = [("wave", 5), ("shake", 5), ("circle", 5), ("rest", 3), ("typing", 2), ("walking", 3)]
    t = np.arange(WIN) / RATE
    windows = []
    for person in people:
        for session in (1, 2):
            s_tilt = person["tilt"] + rng.normal(0, 0.08)        # the strap sits a little differently each day
            s_roll = person["roll"] + rng.normal(0, 0.08)
            for activity, count in plan:
                for _ in range(count):
                    dt, dr = person["posture"][activity]
                    g = gravity(s_tilt + dt + rng.normal(0, 0.05), s_roll + dr + rng.normal(0, 0.05))
                    acc = g + motion(rng, person, activity, t) + rng.normal(0, person["noise"], (WIN, 3))
                    gesture = activity if activity in ("wave", "shake", "circle") else "idle"
                    windows.append((person["name"], session, gesture, activity, acc))
    order = rng.permutation(len(windows))
    rows = []
    for w_id, idx in enumerate(order):
        name, session, gesture, activity, acc = windows[idx]
        for i in range(WIN):
            rows.append([name, session, w_id, gesture, activity, int(round(t[i] * 1000)),
                         round(float(acc[i, 0]), 3), round(float(acc[i, 1]), 3), round(float(acc[i, 2]), 3)])
    df = pd.DataFrame(rows, columns=["person", "session", "window", "gesture", "activity", "t_ms", "ax", "ay", "az"])
    return df


def make_stream() -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(1416)
    for _ in range(10):                      # p01-p10 belong to gestures_people.csv; draw past them
        make_person(rng, "skip")
    wearers = [make_person(rng, "p11"), make_person(rng, "p12")]
    total_s = 12 * 60
    streams, labels = [], []
    for person in wearers:
        segments = []                        # (activity, seconds)
        tsum = 0.0
        while tsum < total_s:
            activity = str(rng.choice(["rest", "typing", "walking", "tool"], p=[0.2, 0.2, 0.3, 0.3]))
            dur = float(rng.uniform(15, 45))
            segments.append((activity, dur))
            tsum += dur
            for _ in range(int(rng.integers(1, 3))):  # a gesture or two between activities
                gesture = str(rng.choice(["wave", "shake", "circle"]))
                g_dur = float(rng.uniform(2.4, 4.0))
                segments.append(("rest", float(rng.uniform(2, 6))))
                segments.append((gesture, g_dur))
                segments.append(("rest", float(rng.uniform(2, 6))))
                tsum += g_dur + 8
        segments.append(("rest", 60.0))      # covers any rounding shortfall; cut to length below
        n_total = total_s * RATE
        grav = np.zeros((n_total, 3))
        acc = np.zeros((n_total, 3))
        tilt, roll = person["tilt"], person["roll"]
        k = 0
        for activity, dur in segments:
            n = int(round(dur * RATE))
            n = min(n, n_total - k)
            if n <= 0:
                break
            t = (k + np.arange(n)) / RATE
            dt, dr = person["posture"][activity]
            target = gravity(tilt + dt + rng.normal(0, 0.06), roll + dr + rng.normal(0, 0.06))
            grav[k:k + n] = target
            acc[k:k + n] = motion(rng, person, activity, t)
            labels.append([person["name"], k * 1000 // RATE, (k + n) * 1000 // RATE, activity])
            k += n
        # the wrist turns smoothly between postures: about 0.6 s, not a jump
        padded = np.pad(grav, ((7, 7), (0, 0)), mode="edge")
        acc += np.stack([np.convolve(padded[:, a], np.ones(15) / 15, mode="valid") for a in range(3)], axis=1)
        acc += rng.normal(0, person["noise"], acc.shape)
        counts = np.clip(np.round(acc * 16384), -32768, 32767).astype(int)
        t_ms = np.arange(n_total) * 1000 // RATE
        streams.append(pd.DataFrame({"wearer": person["name"], "t_ms": t_ms, "ax": counts[:, 0],
                                     "ay": counts[:, 1], "az": counts[:, 2]}))
    stream = pd.concat(streams, ignore_index=True)
    lab = pd.DataFrame(labels, columns=["wearer", "start_ms", "end_ms", "activity"])
    # merge neighbouring segments with the same activity
    merged = []
    for row in lab.itertuples(index=False):
        if merged and merged[-1][0] == row.wearer and merged[-1][3] == row.activity and merged[-1][2] == row.start_ms:
            merged[-1][2] = row.end_ms
        else:
            merged.append([row.wearer, row.start_ms, row.end_ms, row.activity])
    return stream, pd.DataFrame(merged, columns=["wearer", "start_ms", "end_ms", "activity"])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    pumps, trend, snaps = make_vibration()
    stream, stream_labels = make_stream()
    outputs = {
        "vibration_pumps.csv": pumps,
        "vibration_trend.csv": trend,
        "vibration_snapshots.csv": snaps,
        "gestures_people.csv": make_gestures_people(),
        "gesture_stream.csv": stream,
        "gesture_stream_labels.csv": stream_labels,
    }
    for name, df in outputs.items():
        df.to_csv(OUT / name, index=False)
        print(f"{name}: {len(df)} rows, {(OUT / name).stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
