---
title: Motors and PID control
summary: Drive DC motors with H-bridges, flyback paths and the right PWM frequency, measure speed with quadrature encoders, and hold a temperature or a speed steady with PID control. Proportional, integral and derivative action, integral windup and anti-windup, derivative kick, sample time, tuning by experiment, and the safety limits a controller must enforce on its own.
minutes: 100
kind: lesson
---

A laboratory incubator keeps cell cultures at 37 °C. Cells tolerate a few tenths of a degree either way; an hour at 40 °C kills a fortnight's work. The first prototype's firmware switches its 60 W heater fully on below 36.5 °C and off above 37.5 °C, the thermostat from [Analog in and out](/learn/embedded-systems/analog-adc-and-pwm). On the bench the chamber swings between about 36 and 39 °C, and it never stops swinging. A conveyor in a parcel depot has the opposite problem: its motor should hold 1.2 m/s whether it carries one parcel or fifty, and with a fixed PWM duty it slows to a crawl under load.

Both are **control problems**: measure something, compare it with what you want, and adjust an output to close the gap, continuously. This lesson covers the hardware that drives motors and heaters, then the controller that industry uses for most such loops, **PID**, built and tuned on a simulated incubator. Everything is graded by how the loop behaves (how far it overshoots, how fast it settles, how close it holds), because that's how control engineers judge their work.

## Driving a DC motor

A brushed DC motor turns current into torque and voltage into speed. Two numbers from its datasheet matter immediately:

- **Stall current**: the current when the motor is held still, $V / R$ for its winding resistance $R$. It flows for a moment at every start, and continuously if the motor jams. A motor that runs at 0.3 A may stall at 5 A.
- **Back-EMF**: a spinning motor is also a generator, and its generated voltage opposes the supply. That's why a running motor draws far less than its stall current, and why a jammed one overheats.

### The H-bridge

A single MOSFET, as in [Electronics essentials](/learn/embedded-systems/electronics-essentials), runs a motor in one direction. To reverse it, you need to swap which terminal is positive, which takes four switches in an **H** shape:

```text
        +V                          forward: Q1 and Q4 on  (current flows left to right)
     ┌───┴───┐                      reverse: Q3 and Q2 on  (right to left)
    Q1       Q3                     brake:   Q2 and Q4 on  (motor shorted: it stops fast)
     ├──(M)──┤                      coast:   all off       (motor spins down freely)
    Q2       Q4
     └───┬───┘                      NEVER:   Q1 and Q2 together, or Q3 and Q4:
        GND                                  a short from +V to ground ("shoot-through")
```

Switching on both transistors of one side, even for a few nanoseconds while one turns off and the other turns on, shorts the supply through them. Bridge drivers insert a **dead time** between turning one off and the other on. In practice you rarely build an H-bridge from parts: driver chips (the DRV8833 and TB6612 are common for small motors, and larger drivers exist up to tens of amps) contain the bridge, the dead time, current limiting, thermal shutdown and the **flyback paths**. A motor is a coil, so every switch-off needs somewhere for the current to go, exactly as for the relay in [Electronics essentials](/learn/embedded-systems/electronics-essentials); in a bridge, diodes across each switch (or the MOSFETs' own built-in body diodes) carry it back to the supply.

### Choosing the PWM frequency

Speed is set by PWM duty: 40% duty gives the motor 40% of the supply voltage on average. The **frequency** is a trade-off. The winding's inductance smooths the current, with an **electrical time constant** $L / R$; a PWM period much shorter than that keeps the current nearly steady, and a period near or longer than it makes the current swing every cycle:

```python
import math

V, R, L = 12.0, 2.4, 1.2e-3          # a small 12 V gear motor: winding resistance and inductance
tau = L / R
print(f"electrical time constant L/R = {tau * 1000:.2f} ms; stall current V/R = {V / R:.1f} A")

def ripple_amps(freq_hz, duty=0.5):
    """Peak-to-peak current ripple in an RL load driven by PWM (steady state)."""
    T = 1 / freq_hz
    a, b = math.exp(-duty * T / tau), math.exp(-(1 - duty) * T / tau)
    return V / R * (1 - a) * (1 - b) / (1 - a * b)

for f in (500, 1_000, 5_000, 20_000):
    print(f"PWM at {f:>6} Hz: current swings by {ripple_amps(f):.2f} A around the {V / R * 0.5:.1f} A average")
```

(The figures are for the worst case, a motor held still, with no back-EMF.) At 500 Hz the current swings by more than its own average, which heats the motor without producing torque, and you can hear it whine. At 20 kHz the ripple is small and above human hearing, which is why motor drives commonly use 15 to 25 kHz. Higher still and the transistors' **switching losses** grow, since they spend a little energy on every transition. Check the driver chip's maximum PWM frequency.

## Measuring speed: quadrature encoders

To control speed, you must measure it. An **incremental encoder** on the motor shaft produces two square waves, A and B, a quarter of a cycle apart (in **quadrature**). Each edge of either signal is one **count**, so an encoder with 100 lines gives 400 counts per revolution. The order of the edges gives the direction:

```text
forward:  A B = 00 → 01 → 11 → 10 → 00 ...     each step: +1
reverse:  A B = 00 → 10 → 11 → 01 → 00 ...     each step: −1
00 → 11 or 01 → 10 (both changed at once): impossible if every edge was seen,
so an edge was missed: count it as an error, it means the decoder is too slow
```

Speed is counts per sample interval, divided by counts per revolution. At low speed that gets coarse (two counts or three in a 10 ms window is a 50% difference), so slow drives measure the **time between edges** instead. At high speed, interrupts on every edge overload a microcontroller: the RP2040's PIO state machines, or a timer's hardware encoder mode on other chips, count edges without the CPU.

## Closing the loop

A **closed-loop** controller repeats, at a fixed rate:

1. measure the **process variable** (the probe's temperature),
2. compute the **error**: setpoint minus measurement,
3. compute the output (heater duty) from the error,
4. apply it, and wait for the next sample.

The on/off controller does this with only two outputs, full or nothing. The incubator's trouble is **lag**: the heater element has to warm up before the air does, and the probe takes a while to follow the air. By the time the probe reads 37.5 °C, the element is hot enough to push the chamber well past it, and the reverse on the way down. Lags turn on/off control into a permanent oscillation.

### P, I and D

A **PID** controller computes the output from three terms:

$$
u = K_p \, e + K_i \sum e \, \Delta t + K_d \, \frac{\Delta e}{\Delta t}
$$

- **P**, proportional: output in proportion to the error now. Big error, lots of heat; small error, a little. On its own it leaves a **steady-state error**: holding 37 °C needs a steady 37% or so of heater power, and a P controller only outputs that much while there's an error to multiply. With $K_p = 0.3$, it needs an error of about 1.25 °C.
- **I**, integral: the sum of past errors. As long as any error remains, the integral keeps growing and adds output, until the error is gone. It removes the steady-state error, and it's what lets the controller find the 37% by itself. Too much of it, and the loop overshoots and oscillates, because it keeps pushing on the strength of errors that are already in the past.
- **D**, derivative: the rate of change. If the temperature is rising fast toward the setpoint, D reduces the output early, before the lag carries it past. It damps overshoot. It also amplifies noise, since noise changes fast, so it's used sparingly and often filtered.

### Integral windup

During the warm-up from 22 °C, the error is large for minutes, and the heater is already at 100%: the output **saturates**. A naive integral keeps accumulating all that error anyway. When the chamber finally reaches 37 °C, the integral is enormous, and the heater stays on full until the chamber has been **above** the setpoint long enough to unwind it. That is **integral windup**, and it's the commonest PID bug in real products.

The cure, **anti-windup**, is to stop integrating while the output is saturated and the error would only push it further into saturation (**conditional integration**). Other versions clamp the integral term to the output range, or feed the clipped part of the output back into it.

### The incubator, simulated

Here's the incubator as a simulated plant: the heater element, the chamber air and the probe, each lagging the one before. `pico_sim.set_plant` connects it to the Pico: the PWM duty on GP15 drives the heater, and the probe's output (10 mV per °C plus 0.5 V, like a TMP36 analogue sensor) appears on the ADC pin GP26. The same controller code would run on a real board; only the `pico_sim` lines would go.

```python
from machine import ADC, PWM, Pin
import time
import pico_sim

AMBIENT, TARGET = 22.0, 37.0

def incubator(state, duty, dt, t):
    """Heater element, chamber air and temperature probe: each lags the one before."""
    element, air, probe = state
    element += dt * (60.0 * duty - 2.0 * (element - air)) / 120.0        # 60 W element
    air += dt * (2.0 * (element - air) - 1.5 * (air - AMBIENT)) / 600.0   # chamber loses 1.5 W/°C
    probe += dt * (air - probe) / 20.0                                    # probe lags ~20 s
    return element, air, probe

class PID:
    def __init__(self, kp, ki, kd, dt, anti_windup=True):
        self.kp, self.ki, self.kd, self.dt = kp, ki, kd, dt
        self.anti_windup = anti_windup
        self.integral, self.last = 0.0, None

    def update(self, setpoint, measured):
        error = setpoint - measured
        derivative = 0.0 if self.last is None else -(measured - self.last) / self.dt
        self.last = measured
        unclamped = self.kp * error + self.integral + self.kd * derivative
        pushing_further = (unclamped >= 1 and error > 0) or (unclamped <= 0 and error < 0)
        if not (self.anti_windup and pushing_further):
            self.integral += self.ki * error * self.dt
        return min(1.0, max(0.0, self.kp * error + self.integral + self.kd * derivative))

class OnOff:
    def __init__(self):
        self.on = False

    def update(self, setpoint, measured):
        if measured < setpoint - 0.5:
            self.on = True
        elif measured > setpoint + 0.5:
            self.on = False
        return 1.0 if self.on else 0.0

def run(controller, minutes=60):
    pico_sim.reset()
    pico_sim.set_plant(26, 15, incubator, output=lambda s: 0.5 + 0.01 * s[2],   # 10 mV/°C probe
                       state=(AMBIENT,) * 3, dt_ms=100)
    adc, heater = ADC(26), PWM(Pin(15), freq=1000)
    for _ in range(minutes * 60):                       # once a second
        celsius = (adc.read_u16() / 65535 * 3.3 - 0.5) / 0.01
        heater.duty_u16(int(controller.update(TARGET, celsius) * 65535))
        time.sleep_ms(1000)
    probe = [(t / 60_000, s[2]) for t, s in pico_sim.plant_history(26)]
    late = [v for t, v in probe if t >= minutes - 10]
    outside = [t for t, v in probe if abs(v - TARGET) > 0.5]
    settled = "never" if outside and outside[-1] > minutes - 1 else f"{outside[-1] if outside else 0:4.1f} min"
    return (f"peak {max(v for _, v in probe):5.2f} °C   settled within ±0.5 °C at {settled:>8}   "
            f"last 10 min: {min(late):5.2f} to {max(late):5.2f} °C")

for name, controller in [
    ("on/off, ±0.5 °C", OnOff()),
    ("P,   kp=0.3", PID(0.3, 0, 0, dt=1)),
    ("PI,  no anti-windup", PID(0.3, 0.002, 0, dt=1, anti_windup=False)),
    ("PI,  anti-windup", PID(0.3, 0.002, 0, dt=1)),
    ("PI,  ki too high", PID(0.3, 0.005, 0, dt=1)),
    ("PID, kd=30", PID(0.6, 0.004, 30, dt=1)),
]:
    print(f"{name:<20} {run(controller)}")
```

Read the table from the top:

- **On/off** never settles: it swings by almost 3 °C, peaking above 39.
- **P only** is calm, but settles around 35.9 °C, the steady-state error.
- **PI without anti-windup** fixes the steady-state error and overshoots to **46.5 °C** on the way: with real cell cultures, the run is lost on the first warm-up.
- **The same PI with anti-windup** peaks at 37.8 °C and is within half a degree after 12 minutes.
- **Too much integral** brings back the oscillation.
- **PID** with some derivative action settles fastest here, after about 8 minutes, at the cost of a little more overshoot than the cautious PI.

### Derivative kick

The D term above uses the rate of change of the **measurement**, not of the error. The difference shows when someone changes the setpoint. The error jumps instantly, so its rate of change is enormous for one sample:

```python
def run(derivative_on_measurement):
    kp, kd, dt = 0.3, 30.0, 1.0
    last_error = last_measured = None
    outputs = []
    measured = 37.0                                   # the incubator is steady at 37 °C...
    for step in range(6):
        setpoint = 37.0 if step < 3 else 39.0         # ...and someone raises the setpoint to 39
        error = setpoint - measured
        if derivative_on_measurement:
            d = 0.0 if last_measured is None else -(measured - last_measured) / dt
        else:
            d = 0.0 if last_error is None else (error - last_error) / dt
        last_error, last_measured = error, measured
        outputs.append(round(kp * error + kd * d, 2))
    return outputs

print("derivative on error:      ", run(False))
print("derivative on measurement:", run(True))
```

With derivative on the error, raising the setpoint by 2 °C makes the controller demand 60 times full power for one sample: a **derivative kick**. Here the output clamp hides it as one second of full heat; on a motor it's a mechanical jolt every time the speed setpoint changes. The measurement doesn't jump when the setpoint does, so taking the derivative of the measurement (with a minus sign) gives the same damping without the kick. Every industrial PID does this.

### Sample time

A discrete PID assumes samples are **evenly spaced** at $\Delta t$. Two rules follow:

- **Sample fast compared with the plant**: about ten times faster than its quickest time constant you want to control. The incubator's slowest lags are minutes, so once a second is plenty; a motor's speed loop runs at hundreds or thousands of hertz; a motor's current loop at tens of kilohertz, usually in hardware.
- **Keep the rate steady** and use the real $\Delta t$ in the maths. If the loop runs late, the I and D terms are wrong. Schedule it with a hardware timer or a drift-free loop, as in [Timers, interrupts and state machines](/learn/embedded-systems/timers-and-interrupts), and if you change the rate, rescale $K_i$ and $K_d$, which are per second.

### Tuning by experiment

Control theory can derive gains from a model, and for large plants engineers do. For most embedded loops, tuning is a careful experiment, and the method is worth learning:

1. **Make it safe first**: output limits, a temperature or current cut-out, and an operator who can stop it.
2. **P only.** Start small and double $K_p$ until the response starts to oscillate. Use about half that value.
3. **Add I.** Start very small; increase until the steady-state error disappears within an acceptable time, and back off if overshoot or slow oscillation appears. Make sure anti-windup is in place before the first warm-up.
4. **Add D only if needed**, to reduce overshoot, with derivative on measurement and some filtering. Many loops (temperature, flow) run happily as PI.
5. **Test the disturbances**, not just the setpoint step: open the incubator door, drop a box on the conveyor, change the load. A controller tuned only for the warm-up may recover badly.
6. **Record** gains with the test results, so the next change can be compared.

Classic rule-based methods such as Ziegler–Nichols give a starting point from the oscillation found in step 2, but they aim for a fast response with noticeable overshoot, too aggressive for an incubator. A plant whose behaviour changes a lot (a heater that's empty or full) may need **gain scheduling**: different gains for different operating points.

## Safe limits

A controller is only as safe as its behaviour when something goes wrong, and PID makes some failures **worse**. If the probe falls off its bracket and reads room temperature, the controller sees a 15 °C error and drives the heater flat out, forever. Every control loop needs limits that don't depend on the controller's own logic:

- **Sensor plausibility**: a reading outside the physically possible range (a disconnected probe reads 0 V, which is −50 °C here), or one that doesn't change when it should, is a fault. On a fault, the output goes to its **safe state** (heater off, motor stopped) and **stays** there until a person resets it.
- **Output limits**: clamp the output, and limit its rate of change where the hardware needs it (motors and gearboxes dislike instant reversals).
- **An independent cut-out**: a thermal fuse or a separate thermostat that cuts the heater's power above, say, 40 °C, without any software. Medical devices such as infant incubators have their own safety standards requiring exactly this kind of protection, and motor drives have hardware current limits for the same reason.
- **Safe default pins**: at power-on and after a watchdog reset, the heater and motor pins must come up **off**. A pull-down on the MOSFET's gate does that, as in [Electronics essentials](/learn/embedded-systems/electronics-essentials).
- **A maximum on-time**: if the heater has been at 100% for far longer than any warm-up takes, something is wrong.

## Common mistakes

- **No anti-windup.** The loop looks fine in small steps, then overshoots badly on the first big one (a cold start, a long door opening).
- **Derivative on error**, giving a kick on every setpoint change, and **unfiltered derivative** amplifying ADC noise into a jittering output.
- **Ignoring the real sample time**: a loop scheduled with `last = now` drifts, and the I and D terms quietly change.
- **Tuning only the warm-up** and never testing disturbances or a different load.
- **Trusting the sensor**: a PID controller drives a faulty sensor's error to full output.
- **Low PWM frequency on motors**: audible whine and wasted heat.
- **Shoot-through** from switching both transistors of a bridge leg on together: use a driver with dead time.

## How it's done at work

Most industrial PID loops live in PLCs and drive controllers, whose PID blocks already include anti-windup, derivative filtering, bumpless switching between manual and automatic, and output rate limits; engineers mostly tune them. In firmware, teams write (or reuse) a small, well-tested PID module with exactly these features, test it against a **plant model** in simulation (as you just did) before it ever drives hardware, and log setpoint, measurement and output at the loop rate during commissioning so tuning decisions are based on plots, not impressions.

Motor control specialises further: brushless motors use **field-oriented control**, with fast current loops inside a speed loop inside a position loop, each tuned in turn from the inside out. Medical, automotive and industrial products wrap the controller in a safety layer that's analysed separately: what happens on sensor failure, actuator failure, and power loss.

## Practice

:::exercise emb-quadrature Decode a quadrature encoder
Write a class `QuadratureDecoder` with:

- `__init__(self, a=0, b=0)`: the starting levels; `position` and `errors` start at 0.
- `update(self, a, b)`: called with the new levels of A and B. Using state `a * 2 + b`, the forward sequence is 0 → 1 → 3 → 2 → 0 (each step `position += 1`), the reverse is 0 → 2 → 3 → 1 → 0 (each step `position -= 1`). No change does nothing. A change of **both** bits at once (0 ↔ 3 or 1 ↔ 2) means an edge was missed: add one to `errors` and leave `position` alone. Return `position`.

Then write `speed_rpm(delta_counts, dt_s, lines)`: the speed in revolutions per minute, for an encoder with `lines` lines (4 counts per line).

@@starter
class QuadratureDecoder:
    def __init__(self, a=0, b=0):
        pass

    def update(self, a, b):
        pass

def speed_rpm(delta_counts, dt_s, lines):
    pass

@@solution
FORWARD = {0: 1, 1: 3, 3: 2, 2: 0}

class QuadratureDecoder:
    def __init__(self, a=0, b=0):
        self.state = a * 2 + b
        self.position = 0
        self.errors = 0

    def update(self, a, b):
        new = a * 2 + b
        if new == self.state:
            pass
        elif FORWARD[self.state] == new:
            self.position += 1
        elif FORWARD[new] == self.state:
            self.position -= 1
        else:
            self.errors += 1
        self.state = new
        return self.position

def speed_rpm(delta_counts, dt_s, lines):
    return delta_counts / (4 * lines) / dt_s * 60

@@tests
def feed(decoder, states):
    for s in states:
        decoder.update(s >> 1, s & 1)
    return decoder.position

def test_forward():
    """Two full forward cycles are +8 counts"""
    assert feed(QuadratureDecoder(), [1, 3, 2, 0, 1, 3, 2, 0]) == 8

def test_reverse():
    """A reverse cycle is -4"""
    assert feed(QuadratureDecoder(), [2, 3, 1, 0]) == -4

def test_back_and_forth():
    """Forward then back returns to the start"""
    d = QuadratureDecoder()
    assert feed(d, [1, 3, 1, 0]) == 0 and d.errors == 0

def test_no_change():
    """Repeating a state changes nothing"""
    d = QuadratureDecoder()
    assert feed(d, [0, 0, 1, 1, 1]) == 1

def test_missed_edge():
    """Both bits changing at once is an error, not a count"""
    d = QuadratureDecoder()
    assert feed(d, [3]) == 0 and d.errors == 1
    assert feed(d, [2, 0]) == 2
    d.update(0, 1)
    d.update(1, 0)
    assert d.errors == 2

def test_start_state():
    """The decoder starts from the levels it was given"""
    d = QuadratureDecoder(a=1, b=1)
    assert d.update(1, 0) == 1

def test_speed():
    """400 counts in 0.1 s with a 100-line encoder is 600 rpm"""
    assert abs(speed_rpm(400, 0.1, 100) - 600) < 1e-9
    assert abs(speed_rpm(-50, 0.01, 500) - (-150)) < 1e-9

@@hint
Store the previous state. A dictionary `{0: 1, 1: 3, 3: 2, 2: 0}` gives the next forward state; if the new state is the *previous* one in that order, it's a reverse step.
:::

:::exercise emb-step-metrics Judge a step response
Control engineers judge a loop by its step response. Write `step_metrics(samples, target, band=0.5, tail_s=600)`, where `samples` is a list of `(time_s, value)` in time order, for a response rising towards `target`. Return a dict:

- `"overshoot"`: how far the highest value goes above `target`, or 0 if it never does.
- `"settling_time"`: the earliest sample time from which **every** later sample (including that one) is within `band` of `target`; `None` if the last sample is outside the band.
- `"steady_state_error"`: the absolute difference between `target` and the mean of the samples in the final `tail_s` seconds (those with `time >= last_time - tail_s`).

@@starter
def step_metrics(samples, target, band=0.5, tail_s=600):
    pass

@@solution
def step_metrics(samples, target, band=0.5, tail_s=600):
    overshoot = max(0.0, max(v for _, v in samples) - target)
    settling_time = None
    for t, v in reversed(samples):
        if abs(v - target) > band:
            break
        settling_time = t
    last = samples[-1][0]
    tail = [v for t, v in samples if t >= last - tail_s]
    return {
        "overshoot": overshoot,
        "settling_time": settling_time,
        "steady_state_error": abs(target - sum(tail) / len(tail)),
    }

@@tests
def close(a, b):
    return abs(a - b) < 1e-9

def test_clean_step():
    """Rises, overshoots by 0.8, settles at t = 30"""
    samples = [(0, 20), (10, 30), (20, 37.8), (30, 37.3), (40, 36.9), (50, 37.0)]
    m = step_metrics(samples, 37.0, tail_s=20)
    assert close(m["overshoot"], 0.8)
    assert m["settling_time"] == 30
    assert close(m["steady_state_error"], abs(37 - (37.3 + 36.9 + 37.0) / 3))

def test_no_overshoot():
    """A response that stays below the target has zero overshoot"""
    m = step_metrics([(0, 20), (60, 35.5), (120, 35.8)], 37.0)
    assert m["overshoot"] == 0
    assert m["settling_time"] is None

def test_leaves_band_again():
    """Settling time is after the LAST excursion from the band"""
    samples = [(0, 30), (10, 36.8), (20, 37.6), (30, 37.1), (40, 36.4), (50, 36.9), (60, 37.0)]
    assert step_metrics(samples, 37.0)["settling_time"] == 50

def test_always_in_band():
    """Already settled from the first sample"""
    assert step_metrics([(5, 37.1), (6, 36.9)], 37.0)["settling_time"] == 5

def test_tail():
    """Steady-state error uses only the final tail_s seconds"""
    samples = [(0, 0.0), (100, 10.0), (200, 10.0), (300, 10.4)]
    m = step_metrics(samples, 10.0, tail_s=100)
    assert close(m["steady_state_error"], 0.2)

@@hint
For the settling time, walk backwards from the last sample while samples are inside the band; the last one you reach is the answer.
:::

:::exercise emb-pid A PID controller with anti-windup
Write a class `PID(kp, ki, kd, dt, out_min=0.0, out_max=1.0)` with an `integral` attribute starting at 0 and a method `update(setpoint, measured)` that returns the output, clamped to `[out_min, out_max]`:

- `error = setpoint - measured`
- **Derivative on measurement**: `derivative = -(measured - previous_measured) / dt`, and 0 on the first call.
- **Conditional integration (anti-windup)**: compute `unclamped = kp * error + integral + kd * derivative` with the current integral. If `unclamped >= out_max` and `error > 0`, or `unclamped <= out_min` and `error < 0`, leave the integral alone. Otherwise add `ki * error * dt` to it.
- Output: `kp * error + integral + kd * derivative`, clamped.

@@starter
class PID:
    def __init__(self, kp, ki, kd, dt, out_min=0.0, out_max=1.0):
        pass

    def update(self, setpoint, measured):
        pass

@@solution
class PID:
    def __init__(self, kp, ki, kd, dt, out_min=0.0, out_max=1.0):
        self.kp, self.ki, self.kd, self.dt = kp, ki, kd, dt
        self.out_min, self.out_max = out_min, out_max
        self.integral = 0.0
        self.previous = None

    def update(self, setpoint, measured):
        error = setpoint - measured
        derivative = 0.0 if self.previous is None else -(measured - self.previous) / self.dt
        self.previous = measured
        unclamped = self.kp * error + self.integral + self.kd * derivative
        pushing_further = (unclamped >= self.out_max and error > 0) or (unclamped <= self.out_min and error < 0)
        if not pushing_further:
            self.integral += self.ki * error * self.dt
        output = self.kp * error + self.integral + self.kd * derivative
        return min(self.out_max, max(self.out_min, output))

@@tests
def close(a, b):
    return abs(a - b) < 1e-9

def test_proportional():
    """P only: kp times the error, clamped"""
    pid = PID(0.1, 0, 0, dt=1)
    assert close(pid.update(37, 32), 0.5)
    assert pid.update(37, 20) == 1.0
    assert pid.update(37, 40) == 0.0

def test_integral():
    """The integral adds ki x error x dt each update"""
    pid = PID(0, 0.01, 0, dt=1)
    for _ in range(3):
        out = pid.update(37, 27)
    assert close(out, 0.3) and close(pid.integral, 0.3)

def test_dt():
    """A shorter sample time integrates less per update"""
    pid = PID(0, 0.01, 0, dt=0.5)
    pid.update(37, 27)
    assert close(pid.integral, 0.05)

def test_anti_windup():
    """After a long saturated warm-up, the output drops as soon as the target is reached"""
    pid = PID(0.05, 0.01, 0, dt=1)
    for _ in range(300):
        assert pid.update(37, 17) == 1.0
    outputs = [pid.update(37, 37) for _ in range(5)]
    assert outputs[-1] < 0.5, f"still {outputs} after reaching the setpoint: the integral wound up"

def test_unwinds_from_saturation():
    """The integral still moves when the error points back out of saturation"""
    pid = PID(0, 0.1, 0, dt=1)
    for _ in range(20):
        pid.update(37, 27)
    high = pid.integral
    pid.update(37, 38)
    assert pid.integral < high

def test_no_derivative_kick():
    """A setpoint change with a steady measurement gives no derivative spike"""
    pid = PID(0, 0, 10, dt=1, out_min=-100, out_max=100)
    pid.update(37, 37)
    assert pid.update(39, 37) == 0

def test_derivative():
    """A falling measurement raises the output; the first call has no derivative"""
    pid = PID(0, 0, 2, dt=0.5, out_min=-100, out_max=100)
    assert pid.update(37, 37) == 0
    assert close(pid.update(37, 36.5), 2.0)

@@hint
Remember the previous measurement (start with `None`). Work out `unclamped` *before* changing the integral, decide whether to integrate, then compute the final output.
:::

:::exercise emb-incubator-loop Control the incubator
The incubator team's firmware has a working PID class, but **no anti-windup** and untuned gains, and it doesn't handle a faulty probe. Write `control_loop(duration_s, target=37.0)` for the simulated Pico. Once a second for `duration_s` seconds:

- read the probe on ADC GP26 and convert it: `celsius = (volts - 0.5) / 0.01`;
- if the reading is below 5 °C or above 60 °C, the probe is faulty: set the heater duty to 0 **and keep it at 0 for the rest of the run** (latched, until a technician resets the device);
- otherwise set the PWM duty on GP15 (any frequency) from a PID controller with anti-windup, output 0 to 1.

Fix the PID class and choose gains. The tests run the same simulated incubator as the lesson (you can run `make_incubator()` from the starter to experiment) for 60 minutes and require: a peak no more than **1.0 °C** above the target, the probe within **±0.5 °C** of the target from **20 minutes** on, and a mean error over the last 10 minutes under **0.2 °C**, for targets of 37 °C and 32 °C. Then the probe is unplugged mid-run.

@@starter
from machine import ADC, PWM, Pin
import time
import pico_sim

AMBIENT = 22.0

def incubator(state, duty, dt, t):
    element, air, probe = state
    element += dt * (60.0 * duty - 2.0 * (element - air)) / 120.0
    air += dt * (2.0 * (element - air) - 1.5 * (air - AMBIENT)) / 600.0
    probe += dt * (air - probe) / 20.0
    return element, air, probe

def make_incubator():
    """The simulated incubator (the tests build the same one)"""
    pico_sim.set_plant(26, 15, incubator, output=lambda s: 0.5 + 0.01 * s[2],
                       state=(AMBIENT,) * 3, dt_ms=100)

class PID:
    """The team's PID: correct, but it winds up during the warm-up."""
    def __init__(self, kp, ki, kd, dt):
        self.kp, self.ki, self.kd, self.dt = kp, ki, kd, dt
        self.integral, self.previous = 0.0, None

    def update(self, setpoint, measured):
        error = setpoint - measured
        derivative = 0.0 if self.previous is None else -(measured - self.previous) / self.dt
        self.previous = measured
        self.integral += self.ki * error * self.dt
        return min(1.0, max(0.0, self.kp * error + self.integral + self.kd * derivative))

def control_loop(duration_s, target=37.0):
    pass

@@solution
from machine import ADC, PWM, Pin
import time
import pico_sim

AMBIENT = 22.0

def incubator(state, duty, dt, t):
    element, air, probe = state
    element += dt * (60.0 * duty - 2.0 * (element - air)) / 120.0
    air += dt * (2.0 * (element - air) - 1.5 * (air - AMBIENT)) / 600.0
    probe += dt * (air - probe) / 20.0
    return element, air, probe

def make_incubator():
    """The simulated incubator (the tests build the same one)"""
    pico_sim.set_plant(26, 15, incubator, output=lambda s: 0.5 + 0.01 * s[2],
                       state=(AMBIENT,) * 3, dt_ms=100)

class PID:
    def __init__(self, kp, ki, kd, dt):
        self.kp, self.ki, self.kd, self.dt = kp, ki, kd, dt
        self.integral, self.previous = 0.0, None

    def update(self, setpoint, measured):
        error = setpoint - measured
        derivative = 0.0 if self.previous is None else -(measured - self.previous) / self.dt
        self.previous = measured
        unclamped = self.kp * error + self.integral + self.kd * derivative
        if not ((unclamped >= 1 and error > 0) or (unclamped <= 0 and error < 0)):
            self.integral += self.ki * error * self.dt
        return min(1.0, max(0.0, self.kp * error + self.integral + self.kd * derivative))

def control_loop(duration_s, target=37.0):
    adc = ADC(26)
    heater = PWM(Pin(15), freq=1000)
    pid = PID(0.3, 0.001, 10, dt=1.0)
    faulty = False
    for _ in range(duration_s):
        celsius = (adc.read_u16() / 65535 * 3.3 - 0.5) / 0.01
        if faulty or not 5 <= celsius <= 60:
            faulty = True
            heater.duty_u16(0)
        else:
            heater.duty_u16(int(pid.update(target, celsius) * 65535))
        time.sleep_ms(1000)

@@tests
import pico_sim

def plant(state, duty, dt, t):
    element, air, probe, unplug_at = state
    element += dt * (60.0 * duty - 2.0 * (element - air)) / 120.0
    air += dt * (2.0 * (element - air) - 1.5 * (air - 22.0)) / 600.0
    probe += dt * (air - probe) / 20.0
    return element, air, probe, unplug_at

def probe_volts(state):
    return 0.0 if pico_sim.now_ms() >= state[3] * 1000 else 0.5 + 0.01 * state[2]

def run(target, unplug_at=10 ** 9, duration=3600):
    pico_sim.reset()
    pico_sim.set_plant(26, 15, plant, output=probe_volts, state=(22.0, 22.0, 22.0, unplug_at), dt_ms=100)
    control_loop(duration, target)
    return [(t / 1000, s[2]) for t, s in pico_sim.plant_history(26)]

def check(target):
    probe = run(target)
    assert probe[-1][0] >= 3590, f"the loop ran for {probe[-1][0]:.0f} s of simulated time, not 3600"
    peak = max(v for _, v in probe)
    assert peak <= target + 1.0, f"peak {peak:.2f} °C: more than 1 °C of overshoot"
    late = [(t, v) for t, v in probe if t >= 1200]
    worst = max(late, key=lambda p: abs(p[1] - target))
    assert abs(worst[1] - target) <= 0.5, f"{worst[1]:.2f} °C at {worst[0] / 60:.1f} min: not settled by 20 min"
    tail = [v for t, v in probe if t >= 3000]
    assert abs(sum(tail) / len(tail) - target) < 0.2, "steady-state error too large"

def test_37():
    """Warms to 37 °C: overshoot at most 1 °C, settled by 20 min, steady after"""
    check(37.0)

def test_32():
    """The same gains work for 32 °C"""
    check(32.0)

def test_probe_unplugged():
    """An unplugged probe switches the heater off at once, and it stays off"""
    run(37.0, unplug_at=900, duration=1200)
    after = [(t, d) for t, d in pico_sim.pwm_history(15) if t >= 900_000]
    assert after and after[0][0] <= 902_000 and after[0][1] == 0, f"duty changes after unplugging: {after[:3]}"
    assert all(d == 0 for _, d in after), "the heater came back on with a faulty probe"
    assert pico_sim.pwm_duty(15) == 0

@@hint
Copy the anti-windup rule from the previous exercise into `update`. Then experiment: run `make_incubator()` and your loop for 3600 s, and print the peak and the last few minutes of `pico_sim.plant_history(26)`. Start from the lesson's comparison table, then test both targets: the PI gains that suit 37 °C overshoot at 32 °C, where the heater has less work to do. A smaller `ki` with a little `kd` (around 10) helps.

@@hint
Keep a `faulty` flag: once a reading is outside 5 to 60 °C, set it and write duty 0 on every later pass without calling the PID.
:::

:::quiz emb-pid-quiz Check your judgement
? A PI temperature loop behaves well in small setpoint changes but overshoots by 8 °C after every cold start. What's the most likely cause?
- [ ] The proportional gain is too low
- [x] Integral windup: the integral grows while the heater is saturated during warm-up
- [ ] The sample time is too short
> Big errors with a saturated output are exactly when a naive integral winds up. Add anti-windup.

? A motor's speed loop jolts the machine every time the operator changes the speed setpoint, but runs smoothly otherwise. What do you change?
- [x] Take the derivative of the measurement instead of the error
- [ ] Increase the integral gain
- [ ] Lower the PWM frequency
> A setpoint step makes the error's derivative spike; the measurement's derivative doesn't.

? An incubator's probe falls off its bracket and reads room temperature. What does a PID controller do, and what should the firmware do?
- [ ] The PID adapts and nothing needs to happen
- [x] The PID drives the heater to full power; the firmware must detect implausible readings, switch the heater off, and an independent cut-out must back it up
- [ ] The integral term limits the heating
> Feedback trusts its sensor. Safety needs plausibility checks and protection that doesn't depend on the controller.

? A small motor driven at 800 Hz whines and runs hot at light load. What's the first thing to try?
- [ ] A larger motor
- [x] Raise the PWM frequency to around 20 kHz, within the driver's limit
- [ ] Lower the duty cycle
> A period close to the winding's L/R lets the current swing every cycle: heat and noise, no extra torque.

? You tune a loop that ran at 10 Hz to run at 100 Hz instead, without changing the gains. What happens, if the code uses a fixed dt = 0.1 in its maths?
- [ ] Nothing: gains don't depend on the rate
- [x] The integral now accumulates ten times as fast and the derivative is ten times too small, so the loop behaves very differently
- [ ] It becomes more stable automatically
> Use the real sample interval in the I and D terms; gains in units per second then stay valid.
:::

## What's next

You've driven hardware from MicroPython and kept it under control. [Embedded Rust: no_std and the toolchain](/learn/embedded-systems/embedded-rust-and-no-std) starts the move to compiled firmware, where the same ideas, state machines, drivers and control loops, run with no interpreter and no operating system.
