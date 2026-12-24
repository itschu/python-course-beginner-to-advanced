---
title: Electronics essentials
summary: Voltage, current and resistance, LED resistors, driving loads with MOSFETs and flyback diodes, decoupling, RC time constants, dividers, pull-ups, logic levels and level shifting, ADC accuracy, schematics and datasheets.
minutes: 70
kind: lesson
---

You don't need an electronics degree to program microcontrollers, but you do need a handful of ideas so you don't destroy a board (or misread a sensor). This lesson covers them, with Python doing the arithmetic.

## Voltage, current and resistance

The classic analogy is water in pipes:

| Quantity | Symbol, unit | Water analogy | Example |
| --- | --- | --- | --- |
| **Voltage** | V, volts | water pressure | the Pico's pins are 3.3 V when high |
| **Current** | I, amperes (A) | flow rate | an LED uses about 10 mA (0.010 A) |
| **Resistance** | R, ohms (Ω) | a narrow pipe | a 330 Ω resistor |

They're linked by **Ohm's law**:

$$
V = I \times R
$$

and the power turned into heat is $P = V \times I$.

```python
def current_amps(volts, ohms):
    return volts / ohms

# 3.3 V across a 330 Ω resistor
i = current_amps(3.3, 330)
print(f"{i * 1000:.1f} mA, {3.3 * i * 1000:.1f} mW")
```

## LEDs need a resistor

An LED isn't a resistor: once the voltage across it reaches its **forward voltage** ($V_f$, about 2 V for red, 3 V for blue or white), it conducts almost without limit, and burns out (or damages the pin) in a fraction of a second. A **series resistor** limits the current:

$$
R = \frac{V_{supply} - V_f}{I_{LED}}
$$

```text
 GPIO 15 ──[ 330 Ω ]──►|── GND        (►| is the LED; its longer leg goes toward the GPIO)
```

```python
def led_resistor(supply_v, forward_v, current_ma):
    return (supply_v - forward_v) / (current_ma / 1000)

print(f"red LED at 10 mA from 3.3 V:  {led_resistor(3.3, 2.0, 10):.0f} Ω")
print(f"blue LED at 5 mA from 3.3 V:  {led_resistor(3.3, 3.0, 5):.0f} Ω")
```

Resistors come in standard values (the E12 series: 100, 120, 150, 180, 220, 270, 330, 390, 470, 560, 680, 820 and those × 10, × 100, ...). Pick the **next higher** standard value so the current stays below your target.

:::warning Know your pin limits
An RP2040 GPIO pin can safely supply about 12 mA, and the whole chip about 50 mA. Motors, relays, speakers and long LED strips need far more: drive them through a transistor or a driver board, never directly from a pin. And never connect a 5 V signal to a 3.3 V pin.
:::

## Driving bigger loads: MOSFETs and flyback diodes

A solenoid valve, a relay, a heater or a motor needs amps, often at 12 or 24 V. The pin's job is only to **switch** something that can carry that current. The usual part is an N-channel **MOSFET** used as a low-side switch: the load sits between the supply and the MOSFET's drain, the source goes to ground, and the GPIO drives the gate.

```text
 +24 V ──────┬──────────┐
             │          │
          [ load ]   ──►|──  flyback diode: cathode (|) to +24 V
             │          │
             ├──────────┘
             │ drain
 GPIO ─[100 Ω]─┤ gate   N-channel MOSFET
             │ source
 GND ──[100 kΩ from gate to GND keeps it off while the pin floats at reset]
```

Three things decide whether this works:

1. **Gate voltage.** A MOSFET's on-resistance, $R_{DS(on)}$, depends on the voltage on its gate. Many MOSFETs are specified at a 10 V gate, and with only 3.3 V they're barely on. Look for a **logic-level** part whose datasheet gives $R_{DS(on)}$ at 2.5 V or 3.3 V.
2. **Heat.** A switch that's on dissipates $P = I^2 \times R_{DS(on)}$:

```python
# A 24 V solenoid valve on a dosing pump draws 0.5 A. How hot does the MOSFET switching it get?
current = 0.5
for gate, rds_on in [("logic-level MOSFET, 3.3 V gate", 0.05), ("standard MOSFET, 3.3 V gate", 2.0)]:
    print(f"{gate:<32} R_DS(on) {rds_on:>5} Ω -> {current ** 2 * rds_on:.3f} W")
```

   Half a watt in a small package gets too hot to touch, and keeps getting hotter. The logic-level part barely warms up. (The figures are illustrative; take yours from the datasheet, at your gate voltage.)
3. **The flyback diode.** A coil (a relay, a solenoid, a motor) stores energy in its magnetic field, and its current can't stop instantly. Switch it off and the voltage across it jumps until the current finds a path, $V = L \, di/dt$:

```python
# Switching off a relay coil: V = L × di/dt
inductance_h = 0.1        # 100 mH, a typical small relay coil
current_a = 0.05          # 50 mA through it
switch_off_s = 1e-6       # the transistor turns off in about a microsecond
print(f"spike without a diode: {inductance_h * current_a / switch_off_s:,.0f} V")
```

   In practice that spike punches through the MOSFET instead, and destroys it, sometimes after weeks of working. A diode across the coil, pointing "backwards" (cathode to the positive supply), gives the current a path to circulate and die away. Every inductive load needs one. Motor drivers and relay modules usually include them: check before you rely on it. [Motors and PID control](/learn/embedded-systems/motors-and-pid-control) covers motors and H-bridges.

## Decoupling capacitors

When a chip switches, it draws current in short spikes, and the thin wires back to the power supply can't deliver it fast enough: the supply voltage at the chip dips for nanoseconds. Enough of those dips and a microcontroller resets, or an ADC reading jumps. The cure is a **decoupling capacitor**, typically 100 nF, as close as possible to every power pin, plus a larger one (10 µF or so) where power enters the board. The board's capacitors act as tiny local batteries for those spikes. The Pico board already has them; a sensor you wire up on a breadboard with long leads may need its own.

## RC time constants

A resistor charging a capacitor is the most common timing circuit in electronics: hardware debouncing, power-on reset delays, filters, and the rising edges of an I2C bus. The voltage rises along a curve with **time constant** $\tau = R \times C$: after one $\tau$ it has reached 63% of the supply, and after about five it's essentially there. The time to reach a particular voltage is

$$
t = -RC \ln\left(1 - \frac{V_{target}}{V_{supply}}\right)
$$

```python
import math

def rc_time_to(v_target, v_supply, r_ohms, c_farads):
    """Seconds for a capacitor charging through a resistor to reach v_target."""
    return -r_ohms * c_farads * math.log(1 - v_target / v_supply)

tau = 10_000 * 1e-6
print(f"10 kΩ and 1 µF: tau = {tau * 1000:.0f} ms")
print(f"reaches 2.0 V (V_IH) after {rc_time_to(2.0, 3.3, 10_000, 1e-6) * 1000:.1f} ms")
print(f"reaches 63% after {rc_time_to(0.632 * 3.3, 3.3, 10_000, 1e-6) * 1000:.1f} ms")
```

A button with 10 kΩ and 1 µF therefore takes about 9 ms to read as high: a hardware debounce. The same arithmetic explains why I2C needs **strong enough** pull-up resistors, in [Talking to chips: I2C, SPI and UART](/learn/embedded-systems/i2c-spi-and-uart).

## Voltage dividers

Two resistors in series split a voltage. This is how you measure a voltage that's too high for the ADC (like a 9 V battery), and how most analog sensors (light, temperature, potentiometers) produce a voltage the microcontroller can read:

```text
 V_in ──[ R1 ]──┬──[ R2 ]── GND
                │
              V_out = V_in × R2 / (R1 + R2)
```

```python
def divider_out(v_in, r1, r2):
    return v_in * r2 / (r1 + r2)

# Measure a 9 V battery safely on a 3.3 V ADC with 20 kΩ and 10 kΩ
print(f"{divider_out(9.0, 20_000, 10_000):.2f} V at the ADC")

# A photoresistor (LDR) as R1 with a 10 kΩ fixed resistor as R2:
for lux, ldr_ohms in [("dark", 200_000), ("room", 10_000), ("sunlight", 500)]:
    print(f"{lux:>8}: {divider_out(3.3, ldr_ohms, 10_000):.2f} V")
```

## Logic levels

A digital input reads a voltage as 0 or 1. For a 3.3 V chip like the RP2040, roughly: below about 0.8 V is **low** (0), above about 2.0 V is **high** (1), and in between is undefined. Datasheets call these $V_{IL}$ and $V_{IH}$.

### Mixing 5 V and 3.3 V parts

Many modules (older sensors, character LCDs, industrial boards) run at 5 V, and the RP2040's pins are **not 5 V tolerant**. The usual fixes:

- **5 V output into a 3.3 V input**: a voltage divider (for example 2.2 kΩ over 3.3 kΩ turns 5 V into 3.0 V), fine for slow, one-way signals like a UART's TX.
- **Both directions**, such as I2C: a level-shifter board, usually one small MOSFET per line with pull-ups on both sides.
- **3.3 V output into a 5 V input**: often works directly, since many 5 V parts read 2.0 V or more as high. Check $V_{IH}$ in the 5 V part's datasheet before you rely on it.

### Regulators

The Pico runs from 3.3 V made by its own regulator from the USB or battery voltage. If you power sensors from its 3V3 pin, they share that regulator's current limit (a few hundred milliamps; check the board datasheet). A linear regulator (an LDO) turns the voltage it drops into heat: 12 V down to 3.3 V at 100 mA wastes 0.87 W. A switching regulator (a buck converter) wastes far less, at the cost of electrical noise that can show up in ADC readings.

## Pull-up and pull-down resistors

A button connected between a pin and ground works when pressed (the pin is pulled to 0 V). But when it's released, the pin isn't connected to anything: it's **floating**, and it reads random values from electrical noise.

A **pull-up resistor** (e.g. 10 kΩ from the pin to 3.3 V) holds the pin high when the button is open. Pressing the button connects the pin straight to ground, so it reads low:

```text
 3.3 V ──[ 10 kΩ ]──┬── GPIO 14         released: reads 1
                    │                   pressed:  reads 0 ("active low")
                   [ button ]
                    │
                   GND
```

Microcontrollers have **built-in** pull-ups you can switch on in software, so a button needs no extra parts: `Pin(14, Pin.IN, Pin.PULL_UP)` in MicroPython. Remember that the logic is inverted: **0 means pressed**.

## Analog-to-digital conversion

An ADC turns a voltage into a number. The RP2040's ADC is **12-bit**: 0 V reads 0 and 3.3 V reads 4095 ($2^{12} - 1$). MicroPython's `read_u16()` scales that up to 0–65535 so code is the same on every chip.

$$
V = \frac{\text{reading}}{2^{\text{bits}} - 1} \times V_{ref}
$$

The **resolution** is the smallest step it can report. **Accuracy** is how close a reading is to the truth, and it's always worse. Noise, the reference voltage's own error, and non-linearity all add up: the RP2040 datasheet gives an **effective number of bits** (ENOB) of about 8.7, and its erratum RP2040-E11 describes extra error at four particular codes.

```python
vref = 3.3
print(f"one step of a 12-bit ADC: {vref / 4095 * 1000:.2f} mV")
print(f"one step at 8.7 effective bits: {vref / 2 ** 8.7 * 1000:.1f} mV")
```

So treat a single reading as good to roughly 8 mV, not 0.8 mV. [Analog in and out](/learn/embedded-systems/analog-adc-and-pwm) shows how filtering, oversampling and calibration win some of that back.

## Reading a schematic

A **schematic** shows how parts connect, not where they sit. A few conventions cover most of what you'll meet:

- Each part has a **reference designator**: R for resistors (R1, R2), C for capacitors, D for diodes and LEDs, Q for transistors and MOSFETs, U for chips, J for connectors, SW for switches.
- A line is a wire; a dot where lines cross means they connect, no dot means they don't.
- **Net labels**: two wires with the same name (like `SDA` or `3V3`) are connected even if no line joins them. Ground symbols are all connected to each other.
- Values sit next to the part (10k, 100n, 3V3). "100n" is 100 nF, "4k7" is 4.7 kΩ: the letter replaces the decimal point.

## Measuring, and not destroying, a board

A **multimeter** answers most "why doesn't it work" questions before any code does. Measure **voltage** across two points with the circuit powered (is there really 3.3 V at the sensor's VCC pin?); measure **resistance** and **continuity** (the beep) with the power **off** (is this wire actually connected? are SDA and SCL shorted?); measure **current** by breaking the circuit and putting the meter in series. [Finding hardware faults](/learn/embedded-systems/finding-hardware-faults) turns this into a method.

Static electricity from your fingers can be thousands of volts. Chips survive most of it, until one doesn't, or is weakened and fails later. Touch something grounded before handling boards, and use an antistatic mat and wrist strap for anything valuable.

## Reading a datasheet

Every chip and sensor has a datasheet. They're long, but you only need a few things at first:

1. **Absolute maximum ratings**: never exceed these (e.g. supply voltage). They're limits for not breaking, not for working: design to the operating conditions.
2. **Operating conditions**: supply voltage, logic levels, current draw.
3. **Pinout**: which pin does what.
4. **Interface**: the protocol (I2C, SPI, UART), its address and speed.
5. **Register map**: what each register does, and how to convert raw readings into units ([Talking to chips: I2C, SPI and UART](/learn/embedded-systems/i2c-spi-and-uart)).

## Practice

:::exercise emb-led-resistor Choose an LED resistor
Write `led_resistor(supply_v, forward_v, current_ma)` returning the exact resistance in ohms, and `standard_resistor(ohms)` returning the smallest value from the E12 series (below) that is **at least** `ohms`. The series repeats every decade: multiply the base values by 1, 10, 100, 1000, 10000 and 100000.

Raise `ValueError` from `led_resistor` if `supply_v <= forward_v` (the LED can't light).

@@starter
E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]

def led_resistor(supply_v, forward_v, current_ma):
    pass

def standard_resistor(ohms):
    pass

@@solution
E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]

def led_resistor(supply_v, forward_v, current_ma):
    if supply_v <= forward_v:
        raise ValueError("supply voltage must be above the LED's forward voltage")
    return (supply_v - forward_v) / (current_ma / 1000)

def standard_resistor(ohms):
    for decade in [1, 10, 100, 1_000, 10_000, 100_000]:
        for base in E12:
            value = round(base * decade, 6)
            if value >= ohms:
                return value
    raise ValueError("too large for this table")

@@tests
import pytest

def test_exact():
    """Red LED at 10 mA from 3.3 V needs 130 Ω"""
    assert abs(led_resistor(3.3, 2.0, 10) - 130) < 1e-9

def test_invalid():
    """A supply below the forward voltage is an error"""
    with pytest.raises(ValueError):
        led_resistor(3.3, 3.4, 10)

def test_standard():
    """Rounds up to the E12 series"""
    assert standard_resistor(130) == 150
    assert standard_resistor(330) == 330
    assert standard_resistor(331) == 390
    assert standard_resistor(9_000) == 10_000
    assert standard_resistor(1.1) == 1.2

@@hint
Convert milliamps to amps: `current_ma / 1000`.

@@hint
For the standard value, loop over decades and base values in increasing order and return the first `base * decade >= ohms`. `round(..., 6)` avoids floating-point surprises like `3.3 * 100 = 329.99999999999994`.
:::

:::exercise emb-adc-convert ADC conversions
Write:

- `adc_to_volts(reading, bits=12, vref=3.3)`: convert a raw ADC reading to volts.
- `battery_volts(reading, r1, r2, bits=12, vref=3.3)`: the battery voltage when the ADC measures the middle of a divider (`r1` on top, `r2` to ground). Undo the divider: `V_in = V_out × (r1 + r2) / r2`.
- `battery_percent(volts, empty=3.0, full=4.2)`: a linear estimate from 0 to 100, clamped to that range and rounded to a whole number.

@@starter
def adc_to_volts(reading, bits=12, vref=3.3):
    pass

def battery_volts(reading, r1, r2, bits=12, vref=3.3):
    pass

def battery_percent(volts, empty=3.0, full=4.2):
    pass

@@solution
def adc_to_volts(reading, bits=12, vref=3.3):
    return reading / (2 ** bits - 1) * vref

def battery_volts(reading, r1, r2, bits=12, vref=3.3):
    return adc_to_volts(reading, bits, vref) * (r1 + r2) / r2

def battery_percent(volts, empty=3.0, full=4.2):
    percent = (volts - empty) / (full - empty) * 100
    return round(min(100, max(0, percent)))

@@tests
def test_full_scale():
    """4095 on a 12-bit ADC is 3.3 V"""
    assert abs(adc_to_volts(4095) - 3.3) < 1e-9
    assert adc_to_volts(0) == 0

def test_16_bit():
    """Works for read_u16 values too"""
    assert abs(adc_to_volts(32767.5, bits=16) - 1.65) < 1e-9

def test_battery():
    """A 100k/100k divider halves the voltage"""
    reading = 4095 * 1.9 / 3.3
    assert abs(battery_volts(reading, 100_000, 100_000) - 3.8) < 1e-9

def test_percent():
    """Linear between empty and full, clamped"""
    assert battery_percent(3.6) == 50
    assert battery_percent(4.5) == 100
    assert battery_percent(2.5) == 0

@@hint
`reading / (2 ** bits - 1) * vref`. For the battery, convert to volts first, then multiply by `(r1 + r2) / r2`.
:::

:::exercise emb-rc-delay RC timing
A pressure switch on a compressor chatters for up to 15 ms when it changes. You'll debounce it in hardware with a resistor and a capacitor, and the pin reads high once the capacitor passes $V_{IH}$.

Write:

- `rc_time_to(v_target, v_supply, r_ohms, c_farads)`: seconds for the capacitor to charge from 0 V to `v_target`, using $t = -RC \ln(1 - V_{target}/V_{supply})$. Raise `ValueError` if `v_target` is not below `v_supply` (it would never get there) or is negative.
- `capacitor_for_delay(r_ohms, delay_s, v_target, v_supply)`: the capacitance in farads that makes `rc_time_to` equal `delay_s`.

@@starter
import math

def rc_time_to(v_target, v_supply, r_ohms, c_farads):
    pass

def capacitor_for_delay(r_ohms, delay_s, v_target, v_supply):
    pass

@@solution
import math

def rc_time_to(v_target, v_supply, r_ohms, c_farads):
    if not 0 <= v_target < v_supply:
        raise ValueError("the target must be between 0 V and the supply voltage")
    return -r_ohms * c_farads * math.log(1 - v_target / v_supply)

def capacitor_for_delay(r_ohms, delay_s, v_target, v_supply):
    return delay_s / (-r_ohms * math.log(1 - v_target / v_supply))

@@tests
import math
import pytest

def test_one_tau():
    """After one time constant the capacitor is at 63.2% of the supply"""
    t = rc_time_to(3.3 * (1 - math.exp(-1)), 3.3, 10_000, 1e-6)
    assert abs(t - 0.010) < 1e-9

def test_logic_high():
    """10 kΩ and 1 µF reach 2.0 V after about 9.3 ms"""
    assert abs(rc_time_to(2.0, 3.3, 10_000, 1e-6) - 0.009316) < 1e-5

def test_zero():
    """Reaching 0 V takes no time"""
    assert rc_time_to(0, 3.3, 10_000, 1e-6) == 0

def test_unreachable():
    """The capacitor never reaches the supply voltage"""
    with pytest.raises(ValueError):
        rc_time_to(3.3, 3.3, 10_000, 1e-6)
    with pytest.raises(ValueError):
        rc_time_to(5.0, 3.3, 10_000, 1e-6)

def test_inverse():
    """capacitor_for_delay gives the capacitor that produces that delay"""
    c = capacitor_for_delay(10_000, 0.015, 2.0, 3.3)
    assert abs(rc_time_to(2.0, 3.3, 10_000, c) - 0.015) < 1e-12
    assert 1.5e-6 < c < 1.7e-6

@@hint
`math.log` is the natural logarithm. Check the range of `v_target` before taking the log.

@@hint
Rearrange $t = -RC \ln(1 - V_t/V_s)$ for $C$: divide the delay by $-R \ln(1 - V_t/V_s)$.
:::

:::quiz emb-electronics-check Quick check
? Why does an LED need a series resistor?
- [ ] To make it brighter
- [x] To limit the current; otherwise it draws far too much and burns out
- [ ] To change its colour
> R = (V_supply − V_f) / I.

? A button connects GPIO 14 to ground and the pin has a pull-up. What does the pin read when the button is pressed?
- [x] 0
- [ ] 1
- [ ] A random value
> Pressing connects the pin to ground: "active low". Released, the pull-up makes it read 1.

? What's wrong with an input pin connected to nothing?
- [ ] Nothing
- [x] It floats and reads random values
- [ ] It always reads 1
> Use a pull-up or pull-down resistor (internal or external).

? A MOSFET switching a 24 V solenoid valve from a GPIO pin fails after a few weeks. The valve works, and the MOSFET is rated for 60 V. What's the most likely cause?
- [ ] The GPIO pin's current limit
- [x] No flyback diode: each switch-off spike exceeds the MOSFET's rating
- [ ] The solenoid's resistance
> A coil switched off without a diode produces a spike far above its supply. A diode across the coil, cathode to the positive supply, absorbs it.

? Your ADC reads 1.6500 V to four decimal places. How much should you trust the last two digits?
- [ ] Fully: the resolution is 0.8 mV
- [x] Not much: noise, reference error and non-linearity make the effective accuracy several millivolts
- [ ] Only if you use read_u16
> Resolution is the step size; accuracy is how close a reading is to the truth.

? A 12-bit ADC with a 3.3 V reference reads 2048. Roughly what voltage is that?
- [ ] 2.048 V
- [x] 1.65 V
- [ ] 3.3 V
> 2048 / 4095 × 3.3 ≈ 1.65 V.
:::
