---
title: Data collection and field evaluation
summary: Collect training data on the device with a protocol, consent and labels you can trust; split by person, session and device; measure what users experience (false alarms per hour, event recall, latency) on continuous field recordings; find the confusion that matters; choose a deployment threshold; run in shadow mode; and feed what you learn back into the next model.
minutes: 85
kind: lesson
---

The logistics company from [Sampling, filters and spectra](/learn/edge-ai/sampling-filters-and-spectra) is ready to pilot its wrist band: shake to confirm a pick, wave to skip, circle to call a supervisor. The gesture model scores close to 100% on its test set. Before a thousand bands go to five warehouses, two pickers wear one for a shift, in **shadow mode**: the band runs the model and logs everything, but its decisions aren't sent to the warehouse system.

The pilot log is a shock. Over 24 minutes the band reports dozens of gestures nobody made. This lesson is about why that happens to almost every first deployment, and the discipline that catches it before customers do: collecting the right data, splitting it honestly, evaluating the way the device is actually used, and closing the loop from the field back to training.

Three new files hold the material, all from the same synthetic wrist sensor as `gestures.csv` (25 Hz, ±2 g, 16,384 counts per g):

- `gestures_people.csv`: 460 labelled windows from **10 people in 2 sessions each**, with an `activity` column that splits the idle class into rest, typing and walking;
- `gesture_stream.csv`: the raw shadow-mode log of two other people (p11 and p12) over 12 minutes each, in counts, exactly as the band records it;
- `gesture_stream_labels.csv`: what they were really doing, labelled afterwards from video, as segments with start and end times.

`gestures.csv` itself is unchanged, because the earlier lessons and the project depend on its exact numbers. It has no person column, and it can't be given one honestly: each of its windows was generated with its own random wrist angle, speed and size, so there are no people in it to recover. A new file with real person structure is the only way to make a split by person mean something.

## Collecting data on the device

Every serious edge-AI project collects its own data, because public datasets never match your sensor, its position, its configuration and your users. A collection plan answers these questions before anyone straps on a sensor:

- **Who.** The population that will use it: left- and right-handed, young and old, small and large wrists, people who gesture briskly and people who barely move. Recruit for the spread, not for convenience: ten engineers from the office are one kind of person ten times.
- **What.** Every gesture, and every activity the device will see when nobody is gesturing. The second list is longer and matters more: walking, typing, carrying, driving a forklift, using tools, eating. A detector learns what isn't a gesture only from examples.
- **How it's labelled.** *Prompted* collection (the app says "wave now" and records five seconds) gives clean labels fast but unnatural movements. *Free-living* collection (wear it for a shift, annotate from video or a button press afterwards) gives realistic data and messy labels: start and end times are fuzzy by a second or more, so evaluation must tolerate that.
- **On what.** The exact device, firmware version and sensor configuration (range, sample rate, low-pass filter setting) of the product, recorded with every file. Data collected with the filter at a different setting is data from a different sensor.
- **When.** At least two sessions per person on different days. People strap a band on slightly differently each time, and a model that has only ever seen one session per person hasn't seen that variation.
- **Consent and privacy.** Movement data can identify people and reveal health conditions. Under UK and EU data-protection law (UK GDPR, GDPR) that means a lawful basis (usually informed consent for collection studies), a stated purpose, keeping only what you need, pseudonymous IDs instead of names, a retention period, and a way for a participant to withdraw and have their data deleted. Workplace monitoring raises the stakes further: agree with staff representatives what the pilot logs and who sees it.

On the device, the logger is simple and must be dependable: raw sensor counts, a monotonic timestamp, a sequence number (so gaps are visible, as with the DMA blocks in [Interrupt-safe data and DMA](/learn/embedded-systems/interrupt-safe-data-and-dma)), the device ID, firmware and model versions, and the sensor configuration, written to flash in blocks with a CRC and uploaded when the device docks. Twelve minutes at 25 Hz is 18,000 samples of 6 bytes: about 108 KB, small for flash but not for a slow radio link, which is why shadow-mode logs often keep raw data only around events.

```python
import pandas as pd

people = pd.read_csv("data/gestures_people.csv")
windows = people.groupby("window").first()
print(windows.groupby(["gesture", "activity"]).size().to_string())
print()
print("people:", sorted(windows.person.unique()))
print("windows per person and session:", windows.groupby(["person", "session"]).size().unique())
```

## Split by person, session or device

A model will meet people it has never seen. The test set must contain only such people, or it measures how well the model remembers the people it trained on. With `gestures_people.csv` you can measure the difference directly: cross-validate the same model with a random split and with a **group** split (scikit-learn's `GroupKFold`), where each fold holds out whole people.

Do it twice: with the five integer features from [Sensor data, windows and features](/learn/edge-ai/sensor-data-and-features), and with three extra, tempting features, the mean of each axis (which encode how the wrist is held):

```python
import math
import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold, StratifiedKFold, cross_val_score
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

N = 40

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

people = pd.read_csv("data/gestures_people.csv")
groups = list(people.groupby("window"))
X5 = np.array([features(np.round(w[["ax", "ay", "az"]].to_numpy() * 16384).astype(int)) for _, w in groups])
means = np.array([w[["ax", "ay", "az"]].mean().to_numpy() for _, w in groups])
meta = pd.DataFrame([w.iloc[0] for _, w in groups])
y, person = meta.gesture.to_numpy(), meta.person.to_numpy()

model = make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(16,), max_iter=4000, random_state=1))
for name, X in [("5 integer features", X5), ("5 features + axis means", np.hstack([X5, means]))]:
    random_split = cross_val_score(model, X, y, cv=StratifiedKFold(5, shuffle=True, random_state=0)).mean()
    by_person = cross_val_score(model, X, y, cv=GroupKFold(5), groups=person).mean()
    print(f"{name:<26} random split {random_split:.3f}   split by person {by_person:.3f}")
```

With the five features, the honest estimate is a few points lower than the random split. With the axis means added, the random split *improves* and the person split collapses. Each person holds their wrist in a habitual way for each gesture, so with a random split the model can recognise "Priya's wave posture" from windows of Priya it saw in training. Under a person split there's no Priya in training, and that shortcut fails. The random split didn't just overstate accuracy; it would have chosen the worse feature set.

That's the general pattern: **a random split rewards features that identify the group**. The group to hold out is whatever will differ in deployment: the person for wearables, the patient for medical devices, the machine for condition monitoring, the recording session, the device unit (sensors vary), the site, the day. When several apply, hold out the one with the largest effect, and check the others.

Averages hide the people the product fails for. Look at each held-out person:

```python
import math
import numpy as np
import pandas as pd
from sklearn.model_selection import LeaveOneGroupOut, cross_val_predict
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

N = 40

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

people = pd.read_csv("data/gestures_people.csv")
groups = list(people.groupby("window"))
X = np.array([features(np.round(w[["ax", "ay", "az"]].to_numpy() * 16384).astype(int)) for _, w in groups])
meta = pd.DataFrame([w.iloc[0] for _, w in groups])
model = make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(16,), max_iter=4000, random_state=1))
pred = cross_val_predict(model, X, meta.gesture, cv=LeaveOneGroupOut(), groups=meta.person)
meta["correct"] = pred == meta.gesture.to_numpy()
print(meta.groupby("person").correct.mean().round(3).sort_values().to_string())
```

Half the people are recognised perfectly; p09 only 74% of the time. Report the worst people as well as the mean, and look at what goes wrong for them: for p09, eight of ten circles are read as waves (p09 draws flat, narrow circles) and three waves as idle. People like p09 are where the next round of data collection should go.

## The confusion that matters

The deployed model was trained on `gestures.csv`, whose idle windows are people resting. Run it on the people file and break the predictions down by what people were actually doing:

```python
import math
import numpy as np
import pandas as pd
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

N = 40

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

def table(df):
    groups = list(df.groupby("window"))
    X = np.array([features(np.round(w[["ax", "ay", "az"]].to_numpy() * 16384).astype(int)) for _, w in groups])
    return X, pd.DataFrame([w.iloc[0] for _, w in groups])

X_old, meta_old = table(pd.read_csv("data/gestures.csv"))
X_new, meta_new = table(pd.read_csv("data/gestures_people.csv"))
model = make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(8,), max_iter=4000, random_state=1))
model.fit(X_old, meta_old.gesture)
print(pd.crosstab(meta_new.activity, model.predict(X_new), rownames=["actually"], colnames=["predicted"]).to_string())
```

Every walking window is a wave. That's not noise: walking swings the arm about once a second, which is exactly what a wave looks like to five features, and the training data contained no walking. Not all confusions cost the same, either. For this product:

| Mistake | What happens | Cost |
| --- | --- | --- |
| A missed shake | the picker shakes again | a second of annoyance |
| A wave read as a circle | a supervisor walks over for nothing | a few minutes of someone's time |
| A **false shake** while walking or working | a pick confirmed that wasn't made: wrong stock shipped | a customer complaint, a return, a stock error |

So the confusion that matters is idle-read-as-gesture, above all idle-read-as-shake, and the metric that captures it is how often it happens per hour of wear. Write the cost table down with the product owner before choosing any threshold; [Imbalanced data and costs](/learn/machine-learning/imbalanced-data-and-costs) in Phase 5 has the tools for turning it into a decision rule.

## Field evaluation: events, not windows

Window accuracy is the wrong unit in the field. The band classifies a window every 0.4 s, smooths the results (the `Smoother` from [Deploying on a microcontroller](/learn/edge-ai/deploying-on-a-microcontroller) reports a gesture after 3 confident windows in a row), and the user experiences **events**: a buzz and a confirmation. So field evaluation counts:

- **event recall**: of the gestures people really made, how many produced an event of the right kind;
- **false alarms per hour**: events that match no real gesture, divided by hours of wear;
- **latency**: how long after the gesture an event arrives.

Matching events to the labelled segments needs a **tolerance**. An event is reported when the last window of a streak ends, which is up to a couple of seconds after the gesture ended, and video labels are fuzzy too. Here an event matches a gesture segment if it falls between the segment's start and 2.4 s after its end (a 1.6 s window plus two 0.4 s steps), and each real gesture can be matched only once.

Replay the shadow-mode log through the deployed pipeline, exactly as the band ran it:

```python
import math
import numpy as np
import pandas as pd
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

N, STEP, TOLERANCE_MS = 40, 10, 2400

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

old = pd.read_csv("data/gestures.csv")
groups = list(old.groupby("window"))
X = np.array([features(np.round(w[["ax", "ay", "az"]].to_numpy() * 16384).astype(int)) for _, w in groups])
y = np.array([w.gesture.iloc[0] for _, w in groups])
model = make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(8,), max_iter=4000, random_state=1)).fit(X, y)

stream = pd.read_csv("data/gesture_stream.csv")
labels = pd.read_csv("data/gesture_stream_labels.csv")

def events_for(wearer, p_min=0.5, stable=3):
    """Replay the band: a window every STEP samples, report a gesture after `stable` confident windows."""
    s = stream[stream.wearer == wearer]
    counts = s[["ax", "ay", "az"]].to_numpy()
    ends = np.arange(N, len(counts) + 1, STEP)
    probs = model.predict_proba(np.array([features(counts[e - N:e]) for e in ends]))
    events, current, streak = [], None, 0
    for t, p in zip(s.t_ms.to_numpy()[ends - 1], probs):
        best = int(p.argmax())
        if p[best] < p_min:
            current, streak = None, 0
            continue
        streak = streak + 1 if best == current else 1
        current = best
        if streak == stable and model.classes_[best] != "idle":
            events.append((int(t), str(model.classes_[best])))
    return events

def match(events, segments):
    """Split events into hits and false alarms; return (hits, false_alarms, number of missed gestures)."""
    used, hits, false = set(), [], []
    for t, kind in events:
        for i, seg in segments.iterrows():
            if i not in used and seg.start_ms <= t <= seg.end_ms + TOLERANCE_MS:
                used.add(i)
                hits.append((t, kind, seg.activity, t - seg.start_ms))
                break
        else:
            false.append((t, kind))
    return hits, false, len(segments) - len(used)

hours = stream.groupby("wearer").t_ms.max().sum() / 3_600_000
all_hits, all_false, gestures, missed = [], [], 0, 0
for wearer in ["p11", "p12"]:
    seg = labels[labels.wearer == wearer]
    gesture_segments = seg[seg.activity.isin(["wave", "shake", "circle"])]
    hits, false, miss = match(events_for(wearer), gesture_segments)
    gestures += len(gesture_segments)
    missed += miss
    all_hits += hits
    for t, kind in false:                    # what was the wearer doing in the middle of that window?
        doing = seg[(seg.start_ms <= t - 800) & (seg.end_ms > t - 800)].activity.iloc[0]
        all_false.append((wearer, t, kind, doing))

right_kind = sum(1 for _, kind, truth, _ in all_hits if kind == truth)
print(f"{hours * 60:.0f} minutes of wear, {gestures} real gestures")
print(f"event recall: {len(all_hits)} matched, {right_kind} of the right kind, {missed} missed")
print(f"median time from the start of a gesture to its event: {np.median([d for *_, d in all_hits]) / 1000:.1f} s")
print(f"false alarms: {len(all_false)} = {len(all_false) / hours:.0f} per hour")
fa = pd.DataFrame(all_false, columns=["wearer", "t_ms", "reported", "doing"])
print(pd.crosstab(fa.doing, fa.reported).to_string())
```

More than a hundred false gestures an hour, against a test accuracy near 100%. (The real gestures produce their event a median of 1.8 s after they start: the smoother needs three confident windows 0.4 s apart, and a window turns confident once it holds about a second of the movement. That's the latency users feel.) The cross-table says where they come from, and each source needs a different fix:

- **Walking → wave.** The training data had no walking. That's a data problem with a data fix.
- **Rest and typing → wave**, each one about a second after the person changed activity: the wrist turning to a new position looks like half a wave. Also a data problem: transitions belong in the idle class.
- **Tool → shake, wave and circle.** That's the screwdriver vibration from [Sampling, filters and spectra](/learn/edge-ai/sampling-filters-and-spectra), aliased into the gesture band because the sensor's low-pass filter was left at its reset value. It's **not** a model problem, and no amount of retraining fixes it properly: after aliasing, the vibration is a 2 to 7 Hz signal, a real shake's frequency range. Teach the model that such signals are idle and it learns to ignore some real shakes.

How could you spot the aliasing from the log alone, without knowing about the tool? Look at the false "shakes": they last tens of seconds without a break (nobody shakes their wrist for 30 seconds), their frequency and amplitude hardly vary, and they coincide with a work activity. Those clues are enough to put a band on a shaker on the bench and sweep the frequency, which confirms it.

### How sure are you of "per hour"?

False alarms are counts of rare events, so they're uncertain, and 24 minutes of wear is not much. The exact 95% interval for a Poisson rate from $k$ events in $T$ hours uses the chi-squared distribution:

```python
from scipy.stats import chi2

def rate_interval(count, hours):
    low = chi2.ppf(0.025, 2 * count) / 2 / hours if count > 0 else 0.0
    high = chi2.ppf(0.975, 2 * count + 2) / 2 / hours
    return count / hours, low, high

for count, hours in [(46, 0.4), (3, 0.4), (0, 0.4), (3, 40)]:
    rate, low, high = rate_interval(count, hours)
    print(f"{count:>3} false alarms in {hours:>4} h: {rate:6.1f} per hour (95% interval {low:6.2f} to {high:6.2f})")
```

With dozens of events the rate is clear enough to act on. But once the rate is low, a short trial can't tell you much: zero false alarms in 24 minutes is consistent with up to 9 an hour. To show a rate below one per shift (8 hours), you need many shifts of wear: plan the pilot's length from the rate you need to demonstrate, not from the calendar.

## Fixing it, and choosing the threshold

Retrain with the people data, whose idle class contains walking, typing and resting in many postures, and replay the shift again. Then try several confidence thresholds, because the threshold is a deployment decision, not a training one:

```python
import math
import numpy as np
import pandas as pd
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

N, STEP, TOLERANCE_MS = 40, 10, 2400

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

def table(df):
    groups = list(df.groupby("window"))
    X = np.array([features(np.round(w[["ax", "ay", "az"]].to_numpy() * 16384).astype(int)) for _, w in groups])
    return X, np.array([w.gesture.iloc[0] for _, w in groups])

X_old, y_old = table(pd.read_csv("data/gestures.csv"))
X_new, y_new = table(pd.read_csv("data/gestures_people.csv"))
models = {
    "gestures.csv only": make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(8,), max_iter=4000, random_state=1)).fit(X_old, y_old),
    "+ people data": make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(8,), max_iter=4000, random_state=1)).fit(np.vstack([X_old, X_new]), np.concatenate([y_old, y_new])),
}
stream = pd.read_csv("data/gesture_stream.csv")
labels = pd.read_csv("data/gesture_stream_labels.csv")

def evaluate(model, wearer, p_min, stable=3):
    s = stream[stream.wearer == wearer]
    counts = s[["ax", "ay", "az"]].to_numpy()
    ends = np.arange(N, len(counts) + 1, STEP)
    probs = model.predict_proba(np.array([features(counts[e - N:e]) for e in ends]))
    events, current, streak = [], None, 0
    for t, p in zip(s.t_ms.to_numpy()[ends - 1], probs):
        best = int(p.argmax())
        if p[best] < p_min:
            current, streak = None, 0
            continue
        streak = streak + 1 if best == current else 1
        current = best
        if streak == stable and model.classes_[best] != "idle":
            events.append(int(t))
    seg = labels[(labels.wearer == wearer)]
    gestures = seg[seg.activity.isin(["wave", "shake", "circle"])]
    used, false, tool = set(), 0, 0
    for t in events:
        for i, g in gestures.iterrows():
            if i not in used and g.start_ms <= t <= g.end_ms + TOLERANCE_MS:
                used.add(i)
                break
        else:
            false += 1
            tool += seg[(seg.start_ms <= t - 800) & (seg.end_ms > t - 800)].activity.iloc[0] == "tool"
    return len(used), len(gestures), false, tool, s.t_ms.max() / 3_600_000

for name, model in models.items():
    for p_min in (0.5, 0.8, 0.95):
        found = total = false = tool = 0
        hours = 0.0
        for wearer in ["p11", "p12"]:
            f, n, fa, tl, h = evaluate(model, wearer, p_min)
            found, total, false, tool, hours = found + f, total + n, false + fa, tool + tl, hours + h
        print(f"{name:<18} p_min {p_min:<4}: recall {found}/{total} = {found / total:.0%}, "
              f"false alarms {false / hours:5.1f}/h, of which during tool use {tool / hours:5.1f}/h")
```

The retrained model cuts the false alarms outside tool use from 65 an hour to about 12 at the same threshold (and to none at the highest), at a cost of two missed gestures. What's left is mostly tool use, and no threshold removes it without throwing away half the real gestures: a firmware change (the sensor's `DLPF_CFG`, or sampling faster and decimating) is the fix, and the next shadow-mode run, on the new firmware, is the test.

Two cautions about choosing the threshold from this table. First, it was chosen on the same 24 minutes it's evaluated on, the same mistake as selecting a model on the test set: in a real pilot, choose on one group of wearers (or days) and confirm on another. Second, the recall here counts any matched event; for confirmations, the *kind* matters too, so report the confusion between gestures alongside.

## Shadow mode, rollout and feeding back

Shadow mode is the safest way to learn how a model behaves in the world: the device runs the new model on real inputs, logs what it would have done, and changes nothing. What to log:

- every event the model would have raised, with the logits or probabilities and a few seconds of raw data around it (so each one can be labelled later);
- a random sample of non-event windows (so you can measure misses, not just false alarms), sized for your privacy agreement and storage;
- counters that cost nothing: windows processed, events per class, samples dropped, sensor errors, the distribution of the winning probability (a shift in it is an early sign of drift);
- the firmware, model and sensor-configuration versions, on every record.

Then roll out in stages: shadow mode on a few devices, then live on a small fraction (a **canary** group), then everyone, with the false-alarm rate per device per hour on a dashboard and a rule, agreed in advance, for rolling back ([Bootloaders, updates and device security](/learn/embedded-systems/bootloaders-updates-and-device-security) covers how devices switch versions safely).

Feeding back closes the loop: field events labelled by people (or by users' corrections, such as an "undo" within five seconds of a confirmation) become new training data; new failure types (the tool) become new rows in the data-collection plan and new tests on the bench; and the evaluation set grows with **held-out** field data that's never trained on, so you can compare model versions on the same ground. Write it all down in a **model card**: what the model is for and not for, the data it was trained on (people, sessions, activities), metrics broken down by group and by activity, the known failure modes, and the firmware it requires.

## Common mistakes

- **Random splits** of data with repeated people, sessions, machines or devices.
- **Collecting only the gestures**, not the hours of everything else the device will see.
- **Evaluating windows instead of events**, and accuracy instead of false alarms per hour.
- **Too short a pilot** to measure the false-alarm rate you need, and no interval on the number.
- **Fixing a sensor problem with training data**: aliasing, a saturated range or a loose strap show up as "model errors" but have hardware fixes.
- **Choosing the threshold on the evaluation data.**
- **Logging without the versions and sensor configuration**, so field data can't be matched to what produced it.
- **Treating privacy as an afterthought**: consent, minimisation and retention belong in the plan before the first recording.

## How it's done at work

Data collection is planned like an experiment: a written protocol, a participant sheet and consent form, a recruitment plan for the population, a labelling guide with examples of edge cases, and an inter-annotator check (two people label the same hour; where they disagree, the guide needs work). Evaluation reports lead with the user-facing metrics (false alarms per hour, event recall, latency) with intervals, broken down by person, activity and site, and the worst groups are named. Models ship behind a shadow-mode or canary stage with a rollback rule. Reviewers ask: how was the test data split, and could anyone in it be in training? How many hours of non-gesture wear is the false-alarm rate based on? Which activities produce the false alarms, and which are hardware problems? What does the device log in the field, and is the participants' consent compatible with it?

## Practice

:::exercise edge-person-folds Folds by person
Write `person_folds(persons, k)`. `persons` is a list with the person ID of each window. Sort the distinct IDs, assign them to folds in turn (the first ID to fold 0, the second to fold 1, ..., the `k`-th to fold `k - 1`, the next to fold 0 again), and return a list of `k` pairs `(train_indices, test_indices)`, each a sorted list of window indices. Fold `f`'s test set is every window whose person is assigned to fold `f`; its training set is everything else.

If there are fewer distinct people than `k`, raise `ValueError`.

@@starter
def person_folds(persons, k):
    pass

@@solution
def person_folds(persons, k):
    ids = sorted(set(persons))
    if len(ids) < k:
        raise ValueError(f"only {len(ids)} people for {k} folds")
    fold_of = {p: i % k for i, p in enumerate(ids)}
    folds = []
    for f in range(k):
        test = [i for i, p in enumerate(persons) if fold_of[p] == f]
        train = [i for i, p in enumerate(persons) if fold_of[p] != f]
        folds.append((train, test))
    return folds

@@tests
import pytest

PERSONS = ["p02", "p01", "p03", "p01", "p02", "p04", "p03", "p04", "p01"]

def test_assignment():
    """IDs are sorted, then dealt to folds in turn"""
    folds = person_folds(PERSONS, 2)
    assert folds[0][1] == [1, 2, 3, 6, 8]           # p01 and p03
    assert folds[1][1] == [0, 4, 5, 7]              # p02 and p04

def test_no_leak():
    """No person is in both train and test, and every window is tested exactly once"""
    folds = person_folds(PERSONS, 3)
    tested = sorted(i for _, test in folds for i in test)
    assert tested == list(range(len(PERSONS)))
    for train, test in folds:
        assert not {PERSONS[i] for i in train} & {PERSONS[i] for i in test}
        assert sorted(train + test) == list(range(len(PERSONS)))

def test_too_few_people():
    """More folds than people is an error"""
    with pytest.raises(ValueError):
        person_folds(["a", "b", "a"], 3)

def test_real_data():
    """On gestures_people.csv, 5 folds of 2 people each"""
    import pandas as pd
    persons = pd.read_csv("data/gestures_people.csv").groupby("window").person.first().tolist()
    folds = person_folds(persons, 5)
    assert all(len({persons[i] for i in test}) == 2 for _, test in folds)

@@hint
Build `fold_of = {person: index % k}` from the sorted IDs, then one list comprehension for each of test and train.
:::

:::exercise edge-match-events Match events to labelled gestures
Write `match_events(events, gestures, tolerance_ms)`.

- `events` is a list of `(t_ms, kind)` reported by the device, in time order.
- `gestures` is a list of `(start_ms, end_ms, kind)` labelled from video, in time order.

Go through the events in order. An event **hits** the first gesture that hasn't been matched yet and has `start_ms <= t_ms <= end_ms + tolerance_ms` (whatever its kind). Otherwise it's a **false alarm**. Return a dict with:

- `"hits"`: the number of events that hit a gesture,
- `"right_kind"`: how many of those hits have the same kind as the gesture,
- `"false_alarms"`: a list of the false-alarm events,
- `"missed"`: the number of gestures never matched.

@@starter
def match_events(events, gestures, tolerance_ms):
    pass

@@solution
def match_events(events, gestures, tolerance_ms):
    used = set()
    hits = right = 0
    false = []
    for t, kind in events:
        for i, (start, end, truth) in enumerate(gestures):
            if i not in used and start <= t <= end + tolerance_ms:
                used.add(i)
                hits += 1
                right += kind == truth
                break
        else:
            false.append((t, kind))
    return {"hits": hits, "right_kind": right, "false_alarms": false, "missed": len(gestures) - len(used)}

@@tests
GESTURES = [(10_000, 12_500, "wave"), (30_000, 33_000, "shake"), (50_000, 52_000, "circle")]

def test_typical():
    """A late event still matches within the tolerance; others are false alarms"""
    events = [(5_000, "wave"), (13_800, "wave"), (34_900, "wave"), (70_000, "shake")]
    r = match_events(events, GESTURES, 2400)
    assert r["hits"] == 2 and r["right_kind"] == 1 and r["missed"] == 1
    assert r["false_alarms"] == [(5_000, "wave"), (70_000, "shake")]

def test_once_only():
    """A second event on the same gesture is a false alarm (a double confirmation)"""
    r = match_events([(31_000, "shake"), (33_500, "shake")], GESTURES, 2400)
    assert r["hits"] == 1 and r["false_alarms"] == [(33_500, "shake")]

def test_boundaries():
    """The window is inclusive at both ends"""
    r = match_events([(10_000, "wave"), (35_400, "shake")], GESTURES, 2400)
    assert r["hits"] == 2 and r["false_alarms"] == []

def test_empty():
    """No events: everything missed"""
    assert match_events([], GESTURES, 2400) == {"hits": 0, "right_kind": 0, "false_alarms": [], "missed": 3}

@@hint
Python's `for ... else` runs the `else` block only when the loop didn't `break`: exactly "no gesture matched".
:::

:::exercise edge-rate-interval False alarms per hour, with an interval
Write `rate_interval(count, hours)` returning `(rate, low, high)`: the false-alarm rate per hour and its exact 95% Poisson interval, `low = chi2.ppf(0.025, 2 * count) / 2 / hours` (0 when `count` is 0) and `high = chi2.ppf(0.975, 2 * count + 2) / 2 / hours`.

Then write `hours_needed(max_rate)`: the smallest whole number of hours of wear with **no** false alarms that would show the rate is below `max_rate` per hour, meaning the interval's `high` is at most `max_rate`. (With zero events, `high = chi2.ppf(0.975, 2) / 2 / hours`.)

@@starter
import math
from scipy.stats import chi2

def rate_interval(count, hours):
    pass

def hours_needed(max_rate):
    pass

@@solution
import math
from scipy.stats import chi2

def rate_interval(count, hours):
    low = chi2.ppf(0.025, 2 * count) / 2 / hours if count > 0 else 0.0
    high = chi2.ppf(0.975, 2 * count + 2) / 2 / hours
    return count / hours, low, high

def hours_needed(max_rate):
    return math.ceil(chi2.ppf(0.975, 2) / 2 / max_rate)

@@tests
def test_some_events():
    """3 events in 0.4 h"""
    rate, low, high = rate_interval(3, 0.4)
    assert abs(rate - 7.5) < 1e-9 and abs(low - 1.5467) < 1e-3 and abs(high - 21.918) < 1e-3

def test_zero():
    """Zero events: the lower end is 0, the upper about 3.69 / hours"""
    rate, low, high = rate_interval(0, 2.0)
    assert rate == 0 and low == 0 and abs(high - 1.8444) < 1e-3

def test_hours_needed():
    """Showing below one false alarm per 8-hour shift takes about 30 clean hours"""
    assert hours_needed(1 / 8) == 30
    assert hours_needed(1.0) == 4
    _, _, high = rate_interval(0, hours_needed(0.5))
    assert high <= 0.5

@@hint
`chi2.ppf(0.975, 2) / 2` is about 3.69: the "rule of three" made exact for a 95% two-sided interval.
:::

:::exercise edge-field-report A field report by activity
Write `field_report(events, labels, tolerance_ms=2400, lookback_ms=800)` for one wearer.

- `events`: a list of `(t_ms, kind)` from the device.
- `labels`: a pandas DataFrame with columns `start_ms`, `end_ms` (exclusive) and `activity`, covering the whole recording; the gesture segments are those whose activity is `wave`, `shake` or `circle`.

Match events to gesture segments as in the matching exercise (first unmatched gesture with `start_ms <= t <= end_ms + tolerance_ms`). Return a dict with:

- `"recall"`: matched gestures / gesture segments (0.0 if there are none),
- `"false_per_hour"`: false alarms per hour of recording (from the smallest `start_ms` to the largest `end_ms`),
- `"false_by_activity"`: a dict from activity to number of false alarms, using the activity whose segment contains `t_ms - lookback_ms` (the middle of the window).

@@starter
import pandas as pd

def field_report(events, labels, tolerance_ms=2400, lookback_ms=800):
    pass

@@solution
import pandas as pd

def field_report(events, labels, tolerance_ms=2400, lookback_ms=800):
    gestures = labels[labels.activity.isin(["wave", "shake", "circle"])]
    used, by_activity, false = set(), {}, 0
    for t, kind in events:
        for i, g in gestures.iterrows():
            if i not in used and g.start_ms <= t <= g.end_ms + tolerance_ms:
                used.add(i)
                break
        else:
            false += 1
            at = t - lookback_ms
            doing = labels[(labels.start_ms <= at) & (labels.end_ms > at)].activity.iloc[0]
            by_activity[doing] = by_activity.get(doing, 0) + 1
    hours = (labels.end_ms.max() - labels.start_ms.min()) / 3_600_000
    recall = len(used) / len(gestures) if len(gestures) else 0.0
    return {"recall": recall, "false_per_hour": false / hours, "false_by_activity": by_activity}

@@tests
import pandas as pd

LABELS = pd.DataFrame({
    "start_ms": [0, 60_000, 63_000, 120_000, 180_000, 183_000],
    "end_ms": [60_000, 63_000, 120_000, 180_000, 183_000, 360_000],
    "activity": ["rest", "shake", "walking", "tool", "wave", "rest"],
})

def test_report():
    """One hit each, a walking and two tool false alarms, over 6 minutes"""
    events = [(64_000, "shake"), (90_000, "wave"), (130_000, "shake"), (150_000, "shake"), (184_500, "wave")]
    r = field_report(events, LABELS)
    assert r["recall"] == 1.0
    assert abs(r["false_per_hour"] - 30.0) < 1e-9
    assert r["false_by_activity"] == {"walking": 1, "tool": 2}

def test_lookback():
    """An event just after an activity changes is charged to the activity before"""
    r = field_report([(120_500, "shake")], LABELS)
    assert r["false_by_activity"] == {"walking": 1}

def test_no_events():
    """No events: recall 0, no false alarms"""
    r = field_report([], LABELS)
    assert r == {"recall": 0.0, "false_per_hour": 0.0, "false_by_activity": {}}

def test_real_stream():
    """On the real labels: every gesture segment matched by events placed at its end"""
    labels = pd.read_csv("data/gesture_stream_labels.csv")
    p11 = labels[labels.wearer == "p11"].reset_index(drop=True)
    g = p11[p11.activity.isin(["wave", "shake", "circle"])]
    events = [(int(e) + 1000, k) for e, k in zip(g.end_ms, g.activity)]
    r = field_report(events, p11)
    assert r["recall"] == 1.0 and r["false_per_hour"] == 0.0

@@hint
Hours are `(labels.end_ms.max() - labels.start_ms.min()) / 3_600_000`. For the activity, filter `labels` with `start_ms <= t - lookback_ms < end_ms`.
:::

:::quiz edge-field-check Quick check
? A random split gives 98% and a split by person gives 78% for the same model. What does it tell you?
- [ ] The person split is unlucky; average the two
- [x] The model relies on features that identify people; the person split is the estimate for new users, and those features should be questioned
- [ ] The model needs more epochs
> A random split lets windows from the same person sit on both sides, so person-specific shortcuts look like skill.

? A pilot found zero false alarms in 2 hours of wear. The requirement is under one per 8-hour shift. What can you conclude?
- [ ] The requirement is met
- [x] Not much yet: the 95% upper bound is about 1.8 per hour; you need roughly 30 clean hours to show the requirement
- [ ] The model is overfitted
> Zero events in T hours is consistent with rates up to about 3.7 / T.

? Most false "shakes" happen while people use a power screwdriver, last for tens of seconds, and have a steady frequency. What do you do first?
- [ ] Add screwdriver recordings to the idle class and retrain
- [x] Suspect aliasing: check the sensor's low-pass setting and test the band on a shaker
- [ ] Raise the confidence threshold until they stop
> Retraining would teach the model to ignore real shakes in the same frequency range; the fix is upstream of the model.

? Why log a random sample of non-event windows in shadow mode, not only the events?
- [x] Without them you can measure false alarms but not missed gestures, or how the input distribution drifts
- [ ] To fill the flash evenly
- [ ] Because events are rare
> Events only show what the model said yes to.

? You chose the smoother's threshold on the same field recordings you report results on. What's the problem?
- [ ] None, it's field data
- [x] The reported rates are optimistic, like selecting a model on its test set; choose on some wearers or days and confirm on others
- [ ] The threshold should be chosen on the training set
> Any choice made on evaluation data makes that data optimistic about the choice.
:::

## What's next

[Project: an end-to-end gesture recogniser](/learn/edge-ai/project-gesture-recognizer) puts the pipeline together in Rust, now with a split by person; the checkpoint then tests the whole phase.
