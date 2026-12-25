---
title: "Analog in and out: ADC, filtering and PWM"
summary: Read sensors with the ADC, tame noise and spikes with averages, medians and oversampling, calibrate, avoid aliasing, read industrial 4-20 mA transmitters, and use PWM to dim LEDs and position servos.
minutes: 80
kind: lesson
---

## Reading voltages with the ADC

The Pico has three ADC pins (GP26, GP27, GP28) plus an internal temperature sensor on channel 4. `read_u16()` returns 0 to 65535 for 0 to 3.3 V:

```python
from machine import ADC
import pico_sim

pico_sim.set_adc(26, 1.2)            # simulator: put 1.2 V on GP26 (e.g. from a potentiometer)

pot = ADC(26)                        # or ADC(0): channel 0 is GP26
raw = pot.read_u16()
volts = raw / 65535 * 3.3
print(raw, f"{volts:.3f} V")
```

The RP2040's internal temperature sensor gives a voltage that falls as the chip warms up. The datasheet's formula converts it:

```python
from machine import ADC
import pico_sim

pico_sim.set_core_temperature(31.0)   # simulator only

sensor = ADC(ADC.CORE_TEMP)           # channel 4
volts = sensor.read_u16() / 65535 * 3.3
celsius = 27 - (volts - 0.706) / 0.001721       # from the RP2040 datasheet
print(f"{celsius:.1f} °C")
```

It measures the chip's own temperature, not the room's (and it's not very accurate), but it's a handy sensor that needs no wiring.

## Noise

Real analog readings jitter: electrical noise, a wobbly power supply, the ADC's own imperfections. The simulator can add realistic noise:

```python
from machine import ADC
import time
import pico_sim

pico_sim.set_adc(26, 1.65, noise=0.03)      # 1.65 V with about ±30 mV of noise

adc = ADC(26)
readings = []
for _ in range(10):
    readings.append(round(adc.read_u16() / 65535 * 3.3, 3))
    time.sleep_ms(10)
print(readings)
```

If you used these raw readings to switch a heater on above 1.65 V, it would flicker on and off. Two fixes: **filter** the readings, and add **hysteresis** to decisions.

## Filtering

A **moving average** of the last N readings smooths noise but reacts slowly, and needs memory for N values. An **exponential moving average** (EMA) needs just one number:

$$
\text{smoothed} \leftarrow \text{smoothed} + \alpha \times (\text{reading} - \text{smoothed})
$$

A small α (like 0.1) is very smooth but slow; a large α (like 0.5) is fast but noisier. It's exactly the `ewm(alpha=...)` you used in pandas, computed one reading at a time.

```python
from machine import ADC
import time
import pico_sim

# a signal that steps from 1.0 V to 2.0 V after half a second, with noise
pico_sim.set_adc(26, lambda t: 1.0 if t < 0.5 else 2.0, noise=0.05)
adc = ADC(26)

smoothed = None
alpha = 0.2
for i in range(100):
    volts = adc.read_u16() / 65535 * 3.3
    smoothed = volts if smoothed is None else smoothed + alpha * (volts - smoothed)
    if i % 10 == 9:
        print(f"t={i * 10 + 10:>4} ms  raw {volts:.3f}  smoothed {smoothed:.3f}")
    time.sleep_ms(10)
```

**Hysteresis** means using two thresholds: switch on above 1.70 V, but only switch off below 1.60 V. Small wobbles around a single threshold no longer cause flicker. Thermostats work this way.

### Spikes: the median filter

Averages handle noise that wobbles evenly around the true value. They handle **spikes** badly: a relay switching nearby, or a loose connector, produces the occasional wild reading, and an average spreads it over many outputs. A **median** of the last few readings ignores it completely, as long as fewer than half the window are bad:

```python
readings = [21.4, 21.5, 21.4, 85.0, 21.5, 21.6, 21.5, 21.5, -40.0, 21.6, 21.6, 21.7]   # °C, two spikes

def median_filter(values, size=5):
    out = []
    for i in range(len(values)):
        window = sorted(values[max(0, i - size + 1): i + 1])
        out.append(window[len(window) // 2])
    return out

ema, smoothed = None, []
for r in readings:
    ema = r if ema is None else ema + 0.2 * (r - ema)
    smoothed.append(round(ema, 1))
print("EMA:   ", smoothed)
print("median:", median_filter(readings))
```

The EMA was dragged up to 34 °C and down to 13 °C, and took many readings to recover; the median never moved. Firmware often chains them: a median of 5 to remove spikes, then an EMA to smooth what's left.

### Oversampling

[Electronics essentials](/learn/embedded-systems/electronics-essentials) showed that the ADC's accuracy is several millivolts, far worse than its 0.8 mV step. Averaging many readings recovers some of it, because random noise partly cancels out: averaging $N$ readings divides random noise by $\sqrt{N}$.

```python
from machine import ADC
import pico_sim

TRUE_VOLTS = 1.23456
pico_sim.set_adc(26, TRUE_VOLTS, noise=0.002)     # a couple of millivolts of noise
adc = ADC(26)

def read_volts(samples):
    total = sum(adc.read_u16() >> 4 for _ in range(samples))   # back to 12-bit counts
    return total / samples / 4095 * 3.3

for n in (1, 16, 256):
    errors = [abs(read_volts(n) - TRUE_VOLTS) * 1000 for _ in range(50)]
    print(f"average of {n:>3} readings: worst error over 50 tries {max(errors):.2f} mV")
```

Averaging 256 readings cut the worst error from about 5 mV to a third of a millivolt, at the cost of 256 conversions per result. It only helps with **random** noise: an offset in the reference voltage or the ADC's non-linearity is the same in every reading, and averaging keeps it. For those you calibrate.

### Calibration

Each sensor, resistor and ADC is slightly off, in its own way. **Two-point calibration** measures two known inputs during production (a reference gauge, a precision voltage), and stores a gain and an offset that map what the firmware reads to the truth:

```python
# Two-point calibration: apply known pressures and note what the firmware reads
known = (0.0, 8.0)          # bar, from a reference gauge
measured = (0.12, 7.95)     # bar, what the uncalibrated reading said

gain = (known[1] - known[0]) / (measured[1] - measured[0])
offset = known[0] - gain * measured[0]
print(f"gain {gain:.5f}, offset {offset:.4f} bar")
for raw in (0.12, 4.0, 7.95):
    print(f"read {raw:.2f} -> corrected {gain * raw + offset:.3f} bar")
```

Store the two numbers in flash, per device, with the date and the reference used, so an auditor (or you, a year later) can trace any reading back. In regulated industries (medical devices, legal-for-trade scales) that traceability is mandatory.

## Industrial sensors: the 4-20 mA loop

Factories don't send sensor readings as voltages: across a 100 m cable, through motor noise, a voltage arrives changed. They send a **current**, which is the same at every point of a loop, between **4 and 20 mA**. A pressure transmitter rated 0 to 10 bar sends 4 mA at 0 bar and 20 mA at 10 bar. The controller measures the current as the voltage across a precision resistor, a **shunt**:

```python
SHUNT = 150          # ohms: 4 mA gives 0.6 V and 20 mA gives 3.0 V at the ADC

def loop_ma(volts):
    return volts / SHUNT * 1000

def pressure_bar(ma, low=0.0, high=10.0):
    return low + (ma - 4) / 16 * (high - low)

for volts in (0.6, 1.8, 3.0, 0.02):
    ma = loop_ma(volts)
    print(f"{volts:.2f} V -> {ma:5.2f} mA -> {pressure_bar(ma):6.2f} bar")
```

Why start at 4 mA rather than 0? Because **0 mA means something is wrong**: a cut cable or a dead transmitter reads as "no current", which the last line would otherwise report as a pressure of −2.4 bar. The NAMUR NE 43 recommendation, widely used in process plants, makes this explicit: measurements live between 3.8 and 20.5 mA, and a current at or below 3.6 mA or at or above 21 mA signals a failure. Transmitters deliberately drive their output to one of those levels when their own self-test fails, and the controller must treat it as a fault, never as a reading.

## Aliasing: sampling too slowly lies

A digital system sees a signal only at its sample times. If the signal contains frequencies above **half** the sample rate (the **Nyquist frequency**), they don't disappear: they show up disguised as lower frequencies. This is **aliasing**:

```python
from machine import ADC
import math
import time
import pico_sim

# 50 Hz mains hum picked up by a long sensor cable, on top of a steady 1.65 V
pico_sim.set_adc(26, lambda t: 1.65 + 0.5 * math.sin(2 * math.pi * 50 * t))
adc = ADC(26)

def apparent_hz(sample_hz):
    readings = []
    for _ in range(sample_hz):                       # one second of samples
        readings.append(adc.read_u16() / 65535 * 3.3)
        time.sleep_us(1_000_000 // sample_hz)
    # count upward crossings of the middle: one per cycle of whatever the samples show
    return sum(1 for a, b in zip(readings, readings[1:]) if a < 1.65 <= b)

for rate in (1000, 200, 45):
    print(f"sampling at {rate:>4} Hz, the signal looks like {apparent_hz(rate)} Hz")
```

At 45 samples a second, 50 Hz mains hum looks exactly like a 5 Hz wobble, and no amount of software afterwards can tell the difference: the information is gone. The apparent frequency is the distance from the signal's frequency to the nearest whole multiple of the sample rate: $|50 - 1 \times 45| = 5$ Hz.

The defences, in order:

1. **Sample at least twice as fast as the highest frequency present**, with a margin (2.5 to 5 times is common), or
2. **Filter before sampling**: an analog low-pass filter (an RC filter on the sensor input, or a sensor's built-in digital low-pass setting) removes what you can't sample fast enough. Filtering in software *after* sampling is too late.
3. When you can choose the sample rate freely, sample so mains hum averages out: averaging over exactly 20 ms (one 50 Hz cycle) or 100 ms (five 50 Hz cycles and six 60 Hz cycles) cancels it.

Vibration monitoring, audio and motor-current sensing all live or die by this. The Edge AI phase (Phase 14) goes further in [Sampling, filters and spectra](/learn/edge-ai/sampling-filters-and-spectra).

## PWM: analog-ish output

A digital pin can only be fully on or fully off. **Pulse-width modulation** switches it very fast, and the fraction of time it's on, the **duty cycle**, sets the average power. At 1 kHz, an LED at 25% duty emits a quarter of the light (it looks brighter than that, as you'll see below), and a motor gets a quarter of the average voltage.

```text
 duty 25%   ▔|____|▔|____|▔|____     average 0.83 V
 duty 75%   ▔▔▔|_|▔▔▔|_|▔▔▔|_|      average 2.48 V
```

```python
from machine import Pin, PWM
import time
import pico_sim

led = PWM(Pin(15), freq=1000)
for percent in (0, 10, 50, 100, 50, 0):         # fade up and down
    led.duty_u16(int(percent / 100 * 65535))
    time.sleep_ms(100)

print(pico_sim.pwm_history(15))
```

Our eyes perceive brightness logarithmically, so a linear fade looks like it jumps quickly to bright and then barely changes. Real projects apply **gamma correction**, `duty = (brightness ** 2.2)`, to make fades look smooth.

## Servos

A hobby servo motor reads its target angle from the **width** of a pulse sent 50 times a second (every 20 ms): about 0.5 ms means 0°, 1.5 ms means 90° and 2.5 ms means 180° (check your servo's datasheet; many use 1 to 2 ms).

```python
from machine import Pin, PWM
import pico_sim

servo = PWM(Pin(16), freq=50)

def set_angle(degrees):
    pulse_ns = 500_000 + degrees / 180 * 2_000_000     # 0.5 ms to 2.5 ms
    servo.duty_ns(int(pulse_ns))

for angle in (0, 90, 180):
    set_angle(angle)
    print(angle, "° ->", servo.duty_u16(), "/ 65535 duty")
print(pico_sim.pwm_duty(16))
```

Servos and motors draw more current than a GPIO pin can supply. Power them from a separate 5 V supply (with a shared ground); the GPIO pin only carries the signal.

## Practice

:::exercise emb-ema-filter An EMA filter with hysteresis
Write a class `Smoother` with:

- `__init__(self, alpha)`
- `update(self, value)`: updates and returns the smoothed value. The first value is used as-is.

Then write a class `Thermostat` with `__init__(self, on_above, off_below)` and `update(self, temperature)`, which returns whether the fan should be on. It turns on when the temperature goes **above** `on_above`, turns off when it goes **below** `off_below`, and otherwise keeps its current state. It starts off.

@@starter
class Smoother:
    def __init__(self, alpha):
        pass

    def update(self, value):
        pass


class Thermostat:
    def __init__(self, on_above, off_below):
        pass

    def update(self, temperature):
        pass

@@solution
class Smoother:
    def __init__(self, alpha):
        self.alpha = alpha
        self.value = None

    def update(self, value):
        if self.value is None:
            self.value = value
        else:
            self.value += self.alpha * (value - self.value)
        return self.value


class Thermostat:
    def __init__(self, on_above, off_below):
        self.on_above = on_above
        self.off_below = off_below
        self.on = False

    def update(self, temperature):
        if temperature > self.on_above:
            self.on = True
        elif temperature < self.off_below:
            self.on = False
        return self.on

@@tests
def test_first_value():
    """The first reading is used as-is"""
    assert Smoother(0.1).update(20.0) == 20.0

def test_smoothing():
    """Moves a fraction alpha toward each new reading"""
    s = Smoother(0.25)
    s.update(20.0)
    assert abs(s.update(24.0) - 21.0) < 1e-9
    assert abs(s.update(24.0) - 21.75) < 1e-9

def test_hysteresis():
    """The fan doesn't flicker between the thresholds"""
    t = Thermostat(on_above=28.0, off_below=26.0)
    temps = [25, 27, 28.5, 27.5, 26.5, 25.9, 27, 28.1]
    assert [t.update(x) for x in temps] == [False, False, True, True, True, False, False, True]

@@hint
`Smoother` stores `self.value = None` and replaces it with the first reading. `Thermostat` stores `self.on = False` and only changes it when a threshold is crossed.
:::

:::exercise emb-servo-and-dimmer Map sensors to outputs
Write:

- `servo_duty_u16(degrees, min_ms=0.5, max_ms=2.5, freq=50)`: the `duty_u16` value (0 to 65535, rounded to an int) for a servo angle from 0 to 180. Clamp the angle to that range first. The pulse width moves linearly from `min_ms` to `max_ms`, and the period is `1000 / freq` ms.
- `light_to_brightness(raw_u16)`: a night light. In the dark (low ADC readings) the LED is bright. Return a `duty_u16` equal to `65535 - raw_u16`, but squared for gamma correction: `int(65535 * (1 - raw_u16 / 65535) ** 2)`.

@@starter
def servo_duty_u16(degrees, min_ms=0.5, max_ms=2.5, freq=50):
    pass

def light_to_brightness(raw_u16):
    pass

@@solution
def servo_duty_u16(degrees, min_ms=0.5, max_ms=2.5, freq=50):
    degrees = max(0, min(180, degrees))
    pulse_ms = min_ms + degrees / 180 * (max_ms - min_ms)
    period_ms = 1000 / freq
    return round(pulse_ms / period_ms * 65535)

def light_to_brightness(raw_u16):
    return int(65535 * (1 - raw_u16 / 65535) ** 2)

@@tests
def test_servo_ends():
    """0° is 0.5 ms and 180° is 2.5 ms of a 20 ms period"""
    assert servo_duty_u16(0) == round(0.5 / 20 * 65535)
    assert servo_duty_u16(180) == round(2.5 / 20 * 65535)

def test_servo_middle_and_clamp():
    """90° is 1.5 ms, and angles are clamped"""
    assert servo_duty_u16(90) == round(1.5 / 20 * 65535)
    assert servo_duty_u16(-30) == servo_duty_u16(0)
    assert servo_duty_u16(200) == servo_duty_u16(180)

def test_brightness():
    """Bright in the dark, off in full light, gamma in between"""
    assert light_to_brightness(0) == 65535
    assert light_to_brightness(65535) == 0
    assert light_to_brightness(32768) == int(65535 * (1 - 32768 / 65535) ** 2)

@@hint
Pulse width: `min_ms + degrees / 180 * (max_ms - min_ms)`. Duty is the pulse width divided by the period (`1000 / freq` ms), times 65535.
:::

:::exercise emb-alias-frequency Where does the noise land?
Write `alias_frequency(signal_hz, sample_hz)`: the frequency a sine wave of `signal_hz` appears to have when sampled at `sample_hz`. It's the distance from `signal_hz` to the nearest whole multiple of `sample_hz` (0, 1×, 2×, ...), so the answer is always between 0 and `sample_hz / 2`.

Then write `safe_sample_rate(max_signal_hz, margin=2.5)`: the lowest sample rate, in whole hertz (round up), that is at least `margin` times the highest frequency in the signal.

@@starter
def alias_frequency(signal_hz, sample_hz):
    pass

def safe_sample_rate(max_signal_hz, margin=2.5):
    pass

@@solution
import math

def alias_frequency(signal_hz, sample_hz):
    nearest = round(signal_hz / sample_hz) * sample_hz
    return abs(signal_hz - nearest)

def safe_sample_rate(max_signal_hz, margin=2.5):
    return math.ceil(max_signal_hz * margin)

@@tests
def test_mains_hum():
    """50 Hz hum sampled at 45 Hz looks like 5 Hz"""
    assert alias_frequency(50, 45) == 5

def test_fast_enough():
    """Below the Nyquist frequency, a signal keeps its frequency"""
    assert alias_frequency(50, 1000) == 50
    assert alias_frequency(10, 25) == 10

def test_high_multiples():
    """A frequency near a multiple of the sample rate folds down to near 0"""
    assert alias_frequency(95, 40) == 15
    assert alias_frequency(119, 40) == 1
    assert alias_frequency(120, 40) == 0

def test_always_in_range():
    """The answer is never more than half the sample rate"""
    for f in range(0, 500, 7):
        assert 0 <= alias_frequency(f, 60) <= 30

def test_safe_rate():
    """2.5 times the highest frequency, rounded up"""
    assert safe_sample_rate(40) == 100
    assert safe_sample_rate(33) == 83
    assert safe_sample_rate(1000, margin=5) == 5000

@@hint
`round(signal_hz / sample_hz)` is how many whole sample rates fit nearest to the signal. Multiply back and take the absolute difference.
:::

:::exercise emb-current-loop Read a 4-20 mA transmitter
A water-treatment plant measures tank level with a transmitter that sends 4 mA at `low` metres and 20 mA at `high` metres, through a 150 Ω shunt into the ADC. Write `read_level(volts, low=0.0, high=5.0, shunt_ohms=150)`:

- Convert the voltage to milliamps.
- At or below **3.6 mA**, or at or above **21.0 mA**: raise `SensorFault` (defined in the starter) with a message saying which: `"low"` (cut wire, dead transmitter) or `"high"` (short circuit, transmitter fault) must appear in it.
- Between 3.6 and 3.8 mA, or between 20.5 and 21.0 mA (exclusive of the fault limits): return `None`. The reading is out of range but not clearly a fault, so don't use it.
- Otherwise return the level in metres, **not** clamped: 3.9 mA is slightly below `low`, and that is useful information.

@@starter
class SensorFault(Exception):
    pass

def read_level(volts, low=0.0, high=5.0, shunt_ohms=150):
    pass

@@solution
class SensorFault(Exception):
    pass

def read_level(volts, low=0.0, high=5.0, shunt_ohms=150):
    ma = volts / shunt_ohms * 1000
    if ma <= 3.6:
        raise SensorFault(f"loop current low: {ma:.2f} mA")
    if ma >= 21.0:
        raise SensorFault(f"loop current high: {ma:.2f} mA")
    if ma < 3.8 or ma > 20.5:
        return None
    return low + (ma - 4) / 16 * (high - low)

@@tests
import pytest

def test_range():
    """4 mA is low, 12 mA is half way, 20 mA is high"""
    assert abs(read_level(0.6) - 0.0) < 1e-9
    assert abs(read_level(1.8) - 2.5) < 1e-9
    assert abs(read_level(3.0) - 5.0) < 1e-9

def test_other_scale():
    """Works for any range and shunt"""
    assert abs(read_level(1.2, low=-1.0, high=3.0, shunt_ohms=100) - 1.0) < 1e-9

def test_not_clamped():
    """Slightly below 4 mA gives a slightly negative level"""
    assert read_level(3.9 * 0.15) < 0

def test_cut_wire():
    """No current is a fault, not a level"""
    with pytest.raises(SensorFault, match="low"):
        read_level(0.0)
    with pytest.raises(SensorFault, match="low"):
        read_level(0.53)   # 3.53 mA

def test_short():
    """21 mA or more is a fault"""
    with pytest.raises(SensorFault, match="high"):
        read_level(3.16)   # 21.07 mA
    with pytest.raises(SensorFault, match="high"):
        read_level(3.3)

def test_uncertain():
    """Between the valid range and the fault limits, return None; just inside is fine"""
    assert read_level(3.7 * 0.15) is None
    assert read_level(20.8 * 0.15) is None
    assert read_level(20.4 * 0.15) is not None

@@hint
Milliamps are `volts / shunt_ohms * 1000`. Check the fault limits first, then the uncertain bands, then scale.
:::

:::quiz emb-analog-check Quick check
? What does a 25% PWM duty cycle on a 3.3 V pin deliver on average?
- [ ] 3.3 V at quarter speed
- [x] About 0.83 V
- [ ] 25 mA
> The pin is fully on a quarter of the time: 0.25 × 3.3 V.

? A vibration sensor's signal contains energy up to 400 Hz, and you sample at 500 Hz. What do you see?
- [ ] Everything below 500 Hz correctly
- [x] Content between 250 and 400 Hz folded down to false frequencies between 100 and 250 Hz
- [ ] Only the frequencies below 250 Hz, the rest is removed
> Above half the sample rate, energy aliases rather than vanishing. Filter before sampling, or sample faster.

? A 4-20 mA pressure input suddenly reads 0 mA. What should the firmware report?
- [ ] A pressure below the bottom of the range
- [x] A sensor fault (cut wire or dead transmitter), and stop using the value
- [ ] The last good reading, silently
> The "live zero" at 4 mA exists so that 0 mA can mean "broken".

? A reading occasionally jumps to an impossible value for one sample. Which filter suits it best?
- [ ] An EMA with a small alpha
- [x] A median of the last few readings
- [ ] Averaging 256 readings
> A median ignores outliers completely; averages smear them across many outputs.

? An EMA with alpha = 0.05 versus alpha = 0.5. Which reacts faster to a real change?
- [ ] 0.05
- [x] 0.5
> Larger alpha follows new readings more closely, and lets more noise through.

? Why use two thresholds (hysteresis) for a thermostat?
- [x] So noise around a single threshold doesn't switch the output on and off rapidly
- [ ] To save memory
- [ ] Because the ADC has two channels
> It's the standard cure for flickering outputs.

? How is a hobby servo's angle set?
- [ ] By the PWM frequency
- [x] By the width of a pulse repeated every 20 ms
- [ ] By the voltage on its power wire
> About 0.5 to 2.5 ms (or 1 to 2 ms) covers its range.
:::
