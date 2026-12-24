---
title: "Talking to chips: I2C, SPI and UART"
summary: Scan an I2C bus, read and write sensor registers, decode two's complement data, see what's on the wire, size pull-up resistors, choose an SPI mode, get UART framing right, and parse GPS sentences robustly.
minutes: 90
kind: lesson
---

Sensors, displays, radios and GPS modules are chips of their own. The microcontroller talks to them over one of three serial protocols:

| | I2C | SPI | UART |
| --- | --- | --- | --- |
| Wires | 2 (SDA data, SCL clock) + ground | 4 (SCK, MOSI, MISO, CS) + ground | 2 (TX, RX) + ground |
| Devices | many on one bus, each with a 7-bit **address** | many, one **chip-select** wire each | one to one |
| Speed | 100 kHz – 1 MHz | 10+ MHz | 9600 – 115200 baud typically |
| Typical use | sensors (temperature, IMU), small OLED displays | SD cards, fast displays, radios | GPS, Bluetooth modules, PC serial |

## I2C: addresses and registers

Every I2C device has an address (from its datasheet), and most expose numbered **registers**: one register holds the temperature, another the configuration, and so on. Reading a sensor is "write the register number, then read some bytes back".

The simulated Pico has two devices on its I2C bus: a **TMP102** temperature sensor at `0x48` and an **MPU-6050** accelerometer and gyroscope at `0x68`. Start by scanning the bus, the first thing to do with any new circuit:

```python
from machine import I2C, Pin

i2c = I2C(0, scl=Pin(5), sda=Pin(4), freq=400_000)
print([hex(address) for address in i2c.scan()])
```

If a device you wired up doesn't appear, check the wiring and power before anything else.

## Reading a temperature sensor

The TMP102 datasheet says register `0x00` holds the temperature as a **12-bit two's complement** number, left-aligned in two bytes, at 0.0625 °C per step. So:

1. Read 2 bytes from register 0.
2. Combine them **big-endian** (most significant byte first) and shift right 4 bits to get the 12-bit value.
3. If bit 11 (the sign bit) is set, the number is negative: subtract 4096.
4. Multiply by 0.0625.

```python
from machine import I2C, Pin
import pico_sim

pico_sim.set_temperature(-7.25)          # simulator: a cold day

i2c = I2C(0, scl=Pin(5), sda=Pin(4))
data = i2c.readfrom_mem(0x48, 0x00, 2)  # 2 bytes from register 0 of device 0x48
print("raw bytes:", data.hex())

raw = (data[0] << 4) | (data[1] >> 4)   # 12 bits
if raw & 0x800:                          # sign bit set: negative
    raw -= 1 << 12
print(f"{raw * 0.0625} °C")
```

**Two's complement** is how every computer stores negative integers: for an n-bit number, values with the top bit set represent `value - 2^n`. You'll meet it in almost every sensor datasheet. Python's `int.from_bytes(data, "big", signed=True)` handles the common 16-bit case for you.

## Waking an accelerometer

Many devices start in a low-power sleep mode and must be configured first. The MPU-6050's register map says:

| Register | Name | Meaning |
| --- | --- | --- |
| `0x75` | WHO_AM_I | always reads `0x68`: a quick "is this the right chip?" check |
| `0x6B` | PWR_MGMT_1 | bit 6 = SLEEP (set after power-on). Write 0 to wake it. |
| `0x3B`–`0x40` | ACCEL_XOUT_H ... ACCEL_ZOUT_L | X, Y, Z acceleration: three signed 16-bit big-endian values |

At the default ±2 g range, 16384 counts = 1 g.

```python
from machine import I2C, Pin
import struct
import pico_sim

pico_sim.set_acceleration(0.0, 0.5, 0.866)      # board tilted 30° (gravity is 1 g)

i2c = I2C(0, scl=Pin(5), sda=Pin(4))
MPU = 0x68
print("WHO_AM_I:", hex(i2c.readfrom_mem(MPU, 0x75, 1)[0]))

print("asleep:", i2c.readfrom_mem(MPU, 0x3B, 6).hex())   # all zeros: still asleep
i2c.writeto_mem(MPU, 0x6B, b"\x00")                       # wake up

raw = i2c.readfrom_mem(MPU, 0x3B, 6)
x, y, z = struct.unpack(">hhh", raw)          # > big-endian, h signed 16-bit
print("counts:", x, y, z)
print("g:", [round(v / 16384, 3) for v in (x, y, z)])
```

`struct.unpack(">hhh", ...)` decodes three big-endian signed 16-bit numbers in one go. It works the same in MicroPython.

## What's on the wire

`readfrom_mem` hides a conversation. The simulator records every I2C transfer the way a logic analyser's I2C decoder shows it (see [Finding hardware faults](/learn/embedded-systems/finding-hardware-faults) for the real instrument):

```python
from machine import I2C, Pin
import pico_sim

i2c = I2C(0, scl=Pin(5), sda=Pin(4), freq=400_000)
pico_sim.set_temperature(21.5)
data = i2c.readfrom_mem(0x48, 0x00, 2)        # read the TMP102's temperature register

print(pico_sim.bus_trace_text(pico_sim.bus_trace(0x48)[-8:]))
```

Read it line by line:

1. **START**: the controller pulls SDA low while SCL is high. Every device on the bus wakes up and listens.
2. **0x90 ACK**: the address byte. The top seven bits are the address (`0x90 >> 1 = 0x48`), the last bit says write (0) or read (1). The TMP102 recognises its address and **acknowledges** by pulling SDA low for a ninth clock pulse. Nobody at that address means nobody pulls SDA low: a **NACK**, and `OSError`.
3. **0x00 ACK**: the register number, written to the sensor.
4. **RESTART**: a new START without a STOP in between, so no other controller can grab the bus.
5. **0x91 ACK**: the same address, now with the read bit set.
6. **0x15 ACK, 0x80 NACK**: the sensor sends two bytes. The **controller** acknowledges each byte it wants more after, and NACKs the last to say "that's enough".
7. **STOP**: SDA rises while SCL is high. The bus is free.

At 400 kHz each byte takes 9 clock pulses, 22.5 µs; this whole read took about 120 µs. One more rule you'll meet: a slow device may hold SCL low to say "wait" (**clock stretching**). The controller waits, up to a timeout (50 ms by default in MicroPython's RP2040 port), and then gives up with `ETIMEDOUT`.

## Pull-up resistors: the part everyone forgets

I2C devices never drive a line **high**. Their outputs are **open drain**: they can only pull SDA or SCL to ground, or let go. Something else must pull the line back up when everyone lets go, and that's a pair of **pull-up resistors**, one on SDA and one on SCL, to 3.3 V. This is what lets many devices share two wires without fighting: if any device pulls low, the line is low, and nobody can short 3.3 V to ground.

The value matters, in both directions:

- **Too strong** (too small a resistance): when a chip pulls the line low, it must sink the resistor's current. The I2C specification's devices only guarantee 3 mA while keeping the line below 0.4 V, so $R_{min} = (3.3 - 0.4) / 0.003 \approx 967\ Ω$.
- **Too weak** (too large): every wire and pin adds capacitance, and when the line is released, the resistor has to charge it, along the RC curve from [Electronics essentials](/learn/embedded-systems/electronics-essentials). The specification limits the rise time (30% to 70% of the supply, $0.8473 \, R C$) to 1000 ns at 100 kHz and 300 ns at 400 kHz, so $R_{max} = t_{rise} / (0.8473 \, C)$.

```python
def pullup_range(bus_pf, freq_hz, vdd=3.3, v_ol=0.4, i_ol=0.003):
    rise_limit_s = 1e-6 if freq_hz <= 100_000 else 300e-9
    r_min = (vdd - v_ol) / i_ol                        # strongest: the chips must pull it low
    r_max = rise_limit_s / (0.8473 * bus_pf * 1e-12)   # weakest: edges must rise in time
    return r_min, r_max

for pf in (50, 100, 200):
    for freq in (100_000, 400_000):
        lo, hi = pullup_range(pf, freq)
        print(f"{pf:>3} pF at {freq // 1000:>3} kHz: {lo:,.0f} Ω to {hi:,.0f} Ω")
```

A short bus on a breadboard is around 50 to 100 pF; 4.7 kΩ is the usual choice, and 2.2 kΩ for longer wires at 400 kHz. Many sensor breakout boards already carry pull-ups (often 4.7 kΩ or 10 kΩ), and **several boards in parallel** add up: three boards with 4.7 kΩ each make about 1.6 kΩ. The RP2040's own internal pull-ups are switched on by MicroPython, but at 50 to 80 kΩ they're far too weak for anything but the shortest, slowest bus.

What do wrong pull-ups look like? The simulator models the rise time, so you can see it:

```python
from machine import I2C, Pin
import pico_sim

def read_temperature(i2c):
    data = i2c.readfrom_mem(0x48, 0x00, 2)
    raw = (data[0] << 4) | (data[1] >> 4)
    return (raw - 4096 if raw & 0x800 else raw) * 0.0625

pico_sim.set_temperature(23.9375)
for pullup, freq in [(4700, 400_000), (10_000, 400_000), (10_000, 100_000), (None, 100_000), (None, 400_000)]:
    pico_sim.set_i2c_wiring(pullup_ohms=pullup, capacitance_pf=50)
    i2c = I2C(0, scl=Pin(5), sda=Pin(4), freq=freq)
    try:
        readings = [read_temperature(i2c) for _ in range(6)]
    except OSError as e:
        readings = f"OSError: {e}"
    label = f"{pullup} Ω" if pullup else "internal only"
    print(f"{label:>13} at {freq // 1000} kHz: {readings}")
```

Look at the second line: 10 kΩ at 400 kHz mostly works, but some readings come back exactly 1 °C or 2 °C low. A slow rising edge was sampled before it reached "high", so a 1 bit read as 0. Slowing the bus to 100 kHz fixed it. With only the internal pull-ups, readings are wrong all the time at 100 kHz, and at 400 kHz the bus doesn't work at all. **Marginal pull-ups don't fail cleanly**: they give occasional, plausible, wrong data, which is the worst kind of fault. If a sensor misreads "sometimes", check the pull-ups and the bus speed before the code.

:::warning A stuck bus
If a device is reset (or the microcontroller restarts) in the middle of a read, the device may still be holding SDA low, waiting to send the rest of a byte. Every transfer then fails, even after a reboot of the microcontroller, until someone clocks SCL a few times to let it finish. [Finding hardware faults](/learn/embedded-systems/finding-hardware-faults) shows how to recover.
:::

## SPI in brief

SPI is faster and simpler electrically: the controller drives a clock, and data flows both ways at once (MOSI out, MISO in) while that device's **chip-select** pin is held low. There are no addresses; the chip-select wire picks the device. Its pins are driven both ways (push-pull), so there are no pull-ups to size, and it runs at tens of megahertz. In MicroPython:

```python static
from machine import SPI, Pin

spi = SPI(0, baudrate=10_000_000, sck=Pin(18), mosi=Pin(19), miso=Pin(16))
cs = Pin(17, Pin.OUT, value=1)

cs.value(0)                       # select the device
spi.write(b"\x9f")                # send a command (here: "read ID" for a flash chip)
chip_id = spi.read(3)             # read 3 bytes back
cs.value(1)                       # deselect
```

SPI drives the colour displays, SD cards, flash memory, LoRa radios and fast ADCs you might add later. The newer names for its signals are SCLK, SDO/COPI (controller out) and SDI/CIPO (controller in), but MOSI and MISO are still everywhere in datasheets.

### SPI modes

SPI has no single standard for **when** data is valid. Two settings, which every datasheet states somewhere, give four **modes**:

| Mode | CPOL (clock when idle) | CPHA (data sampled on) | MicroPython |
| --- | --- | --- | --- |
| 0 | low | the first (rising) edge | `polarity=0, phase=0` (the default) |
| 1 | low | the second (falling) edge | `polarity=0, phase=1` |
| 2 | high | the first (falling) edge | `polarity=1, phase=0` |
| 3 | high | the second (rising) edge | `polarity=1, phase=1` |

Get it wrong and the device often still answers, with every byte shifted by one bit: an ID of `0x4D` reads as `0x9A` or `0x26`. That's the signature to remember. Mode 0 is the most common; many devices accept modes 0 and 3. Check the timing diagram in the datasheet, and read an ID register first, as with `WHO_AM_I`.

Two more SPI habits: keep the wires short (at 10 MHz, a 30 cm ribbon cable rings), and when several devices share the bus, make sure every chip-select is high (deselected) **before** the first transfer, by setting them in the pin's constructor, as above with `value=1`.

## UART and GPS

A **UART** sends bytes one bit at a time at an agreed speed (the **baud rate**), with no clock wire. Each byte is a **frame**: a start bit (low), 8 data bits (least significant first), an optional parity bit, and a stop bit (high). The usual setting is written **8N1**: 8 data bits, no parity, 1 stop bit, so 10 bits on the wire per byte, and 9600 baud carries 960 bytes a second.

With no clock wire, both ends must agree on the timing. The receiver samples each bit in its middle, timed from the start bit, so by the tenth bit a small speed difference has added up: the two ends' clocks must agree to within about 2%. A wrong baud rate produces garbage characters, often with a `framing error` because the stop bit wasn't high where it should be. A device that prints `Ã¿Ã¿` on boot is almost always a baud-rate mismatch.

The receiver must also **keep up**. At 115200 baud a byte arrives every 87 µs. The RP2040's UART has a 32-byte hardware FIFO, which fills in under 3 ms; MicroPython's driver moves bytes into a larger buffer in an interrupt, but if your code doesn't read that buffer often enough, it overflows and bytes are silently lost. A GPS sends several sentences each second, so read them in the main loop, not after a long sleep. Lost bytes show up as sentences that fail their checksum, which is one more reason to check it.

Connect the GPS module's TX to the Pico's RX and vice versa. GPS modules send text lines called **NMEA sentences**, like:

```text
$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47
```

Fields are comma-separated: time (12:35:19 UTC), latitude 48° 07.038' N, longitude 11° 31.000' E, fix quality 1 (GPS fix), 8 satellites, and so on. The two hex digits after `*` are a **checksum**: the XOR of every character between `$` and `*`. Always check it: serial lines pick up noise, and a corrupted position is worse than none.

Two things catch out code tested only on this example. The first two letters are the **talker**: `GP` is GPS, and a receiver that combines GPS with Galileo, GLONASS or BeiDou sends `$GNGGA` instead. And until the receiver has a fix (for the first minute after power-on, or in a tunnel or a car park), it still sends GGA sentences, with fix quality 0 and empty position fields: `$GPGGA,002153.000,,,,,0,00,,,M,,M,,*` followed by a valid checksum. A parser that calls `int()` on every field crashes on it, which, for a fleet tracker, is every morning in the depot.

```python
from machine import UART, Pin
import pico_sim

pico_sim.uart_feed(0, "$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\r\n")

uart = UART(0, baudrate=9600, tx=Pin(0), rx=Pin(1))
line = uart.readline().decode().strip()
print(line)

body, checksum = line[1:].split("*")
calculated = 0
for ch in body:
    calculated ^= ord(ch)
print("checksum ok:", calculated == int(checksum, 16))

fields = body.split(",")
print("time", fields[1], "satellites", int(fields[7]))
```

## Practice

:::exercise emb-tmp102 Read the TMP102
Write `read_temperature(i2c, address=0x48)` that reads register 0 of a TMP102 and returns the temperature in °C, handling negative temperatures. Use `i2c.readfrom_mem`.

@@starter
def read_temperature(i2c, address=0x48):
    pass

@@solution
def read_temperature(i2c, address=0x48):
    data = i2c.readfrom_mem(address, 0x00, 2)
    raw = (data[0] << 4) | (data[1] >> 4)
    if raw & 0x800:
        raw -= 1 << 12
    return raw * 0.0625

@@tests
from machine import I2C, Pin
import pico_sim

def bus():
    return I2C(0, scl=Pin(5), sda=Pin(4))

def test_positive():
    """Reads a warm temperature"""
    pico_sim.set_temperature(23.5)
    assert read_temperature(bus()) == 23.5

def test_negative():
    """Handles two's complement for negative temperatures"""
    pico_sim.set_temperature(-12.0625)
    assert read_temperature(bus()) == -12.0625

def test_resolution():
    """Resolution is 0.0625 °C"""
    pico_sim.set_temperature(0.0625)
    assert read_temperature(bus()) == 0.0625

@@hint
`raw = (data[0] << 4) | (data[1] >> 4)` gives the 12-bit value. If `raw & 0x800` is non-zero, subtract 4096.
:::

:::exercise emb-mpu6050 An MPU-6050 driver
Write a class `MPU6050` with:

- `__init__(self, i2c, address=0x68)`: check `WHO_AM_I` (register `0x75`) is `0x68`, raising `OSError` otherwise, then wake the chip by writing `0` to register `0x6B`.
- `acceleration(self)`: read 6 bytes from `0x3B` and return `(x, y, z)` in g (16384 counts per g), each rounded to 3 decimal places.
- `tilt_degrees(self)`: the angle between the board's Z axis and vertical, `degrees(acos(z / magnitude))`, rounded to 1 decimal place.

@@starter
import math
import struct

class MPU6050:
    def __init__(self, i2c, address=0x68):
        pass

    def acceleration(self):
        pass

    def tilt_degrees(self):
        pass

@@solution
import math
import struct

class MPU6050:
    def __init__(self, i2c, address=0x68):
        self.i2c = i2c
        self.address = address
        who = i2c.readfrom_mem(address, 0x75, 1)[0]
        if who != 0x68:
            raise OSError(f"unexpected WHO_AM_I {who:#x}")
        i2c.writeto_mem(address, 0x6B, b"\x00")

    def acceleration(self):
        raw = self.i2c.readfrom_mem(self.address, 0x3B, 6)
        return tuple(round(v / 16384, 3) for v in struct.unpack(">hhh", raw))

    def tilt_degrees(self):
        x, y, z = self.acceleration()
        magnitude = math.sqrt(x * x + y * y + z * z)
        return round(math.degrees(math.acos(z / magnitude)), 1)

@@tests
from machine import I2C, Pin
import pico_sim

def make():
    return MPU6050(I2C(0, scl=Pin(5), sda=Pin(4)))

def test_wakes_and_reads():
    """Wakes the chip and reads acceleration in g"""
    pico_sim.set_acceleration(0.25, -0.5, 1.0)
    assert make().acceleration() == (0.25, -0.5, 1.0)

def test_tilt():
    """Flat is 0°, on its side is 90°"""
    pico_sim.set_acceleration(0.0, 0.0, 1.0)
    assert make().tilt_degrees() == 0.0
    pico_sim.set_acceleration(1.0, 0.0, 0.0)
    assert make().tilt_degrees() == 90.0

def test_wrong_chip():
    """Refuses a device with the wrong WHO_AM_I"""
    pico_sim.i2c_device(0x68).regs[0x75] = 0x70
    try:
        make()
    except OSError:
        return
    raise AssertionError("expected OSError for the wrong chip")

@@hint
In `__init__`, `i2c.readfrom_mem(address, 0x75, 1)[0]` is the WHO_AM_I byte. Wake with `i2c.writeto_mem(address, 0x6B, b"\x00")`.

@@hint
`struct.unpack(">hhh", raw)` decodes the three signed 16-bit values.
:::

:::exercise emb-nmea Parse GPS sentences
Write `parse_gga(line)` for a GGA sentence from any talker (`$GPGGA`, `$GNGGA`, `$GLGGA`, ...: a `$`, two letters, then `GGA`). Return `None` if the line isn't a GGA sentence, has no `*`, its checksum is wrong, or the receiver has **no fix** (the fix-quality field, index 6, is empty or `0`). Otherwise return a dict with:

- `"time"`: the time field as `"HH:MM:SS"`
- `"lat"` and `"lon"`: decimal degrees, rounded to 6 places. NMEA writes latitude as `ddmm.mmmm` and longitude as `dddmm.mmmm` (degrees, then minutes); decimal = degrees + minutes / 60, negative for `S` or `W`.
- `"satellites"`: an int

@@starter
def parse_gga(line):
    pass

@@solution
def parse_gga(line):
    line = line.strip()
    if not line.startswith("$") or line[3:6] != "GGA" or "*" not in line:
        return None
    body, checksum = line[1:].split("*", 1)
    calculated = 0
    for ch in body:
        calculated ^= ord(ch)
    try:
        if calculated != int(checksum, 16):
            return None
    except ValueError:
        return None
    f = body.split(",")
    if len(f) < 8 or f[6] in ("", "0") or not f[2] or not f[4]:
        return None                       # no fix yet: the position fields are empty

    def to_degrees(value, hemisphere, degree_digits):
        degrees = int(value[:degree_digits]) + float(value[degree_digits:]) / 60
        return round(-degrees if hemisphere in ("S", "W") else degrees, 6)

    return {
        "time": f"{f[1][0:2]}:{f[1][2:4]}:{f[1][4:6]}",
        "lat": to_degrees(f[2], f[3], 2),
        "lon": to_degrees(f[4], f[5], 3),
        "satellites": int(f[7]),
    }

@@tests
GOOD = "$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47"

def test_parses():
    """Parses a valid sentence"""
    assert parse_gga(GOOD) == {"time": "12:35:19", "lat": 48.1173, "lon": 11.516667, "satellites": 8}

def test_bad_checksum():
    """Rejects a corrupted sentence"""
    assert parse_gga(GOOD.replace("4807", "4817")) is None

def test_southern_western():
    """South and west are negative"""
    body = "GPGGA,000102,3352.000,S,15112.000,W,1,05,1.0,10.0,M,0.0,M,,"
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    result = parse_gga(f"${body}*{cs:02X}\r\n")
    assert result["lat"] == -33.866667 and result["lon"] == -151.2, result

def test_other_sentences():
    """Ignores other sentence types and junk"""
    assert parse_gga("$GPRMC,123519,A,4807.038,N*6A") is None
    assert parse_gga("garbage") is None
    assert parse_gga("") is None

def with_checksum(body):
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return f"${body}*{cs:02X}"

def test_multi_constellation():
    """Accepts $GNGGA from a GPS + Galileo receiver"""
    line = with_checksum("GNGGA,092750.000,5321.6802,N,00630.3372,W,1,10,1.0,9.0,M,55.0,M,,")
    assert parse_gga(line) == {"time": "09:27:50", "lat": 53.361337, "lon": -6.50562, "satellites": 10}

def test_no_fix():
    """Before a fix: fix quality 0 and empty fields give None, not a crash"""
    assert parse_gga(with_checksum("GPGGA,002153.000,,,,,0,00,,,M,,M,,")) is None
    assert parse_gga(with_checksum("GNGGA,002154.000,,,,,,,,,M,,M,,")) is None

@@hint
Split off the checksum with `line[1:].split("*", 1)` and XOR the `ord()` of every character of the body. Compare with `int(checksum, 16)`.

@@hint
For latitude `4807.038`: degrees are `int("48")`, minutes are `float("07.038")`. Longitude has three degree digits.

@@hint
`line[3:6] == "GGA"` accepts every talker. After splitting the body, return `None` if `f[6]` is `""` or `"0"`, before converting anything.
:::

:::exercise emb-i2c-pullups Size the pull-ups
A ventilator's sensor board has a pressure sensor, a flow sensor and an EEPROM on one I2C bus. Write `pullup_range(bus_pf, freq_hz, vdd=3.3)` that returns `(r_min, r_max)` in ohms:

- `r_min = (vdd - 0.4) / 0.003`: the chips can sink 3 mA and must still pull the line below 0.4 V.
- `r_max = t_rise / (0.8473 * C)`, with `C = bus_pf * 1e-12` farads and `t_rise` 1000 ns for buses up to 100 kHz, 300 ns up to 400 kHz, and 120 ns up to 1 MHz (Fast-mode Plus).
- Raise `ValueError` for a frequency above 1 MHz, or if `r_min > r_max`: no resistor can work, so the bus needs to be slower, shorter or buffered.

Then write `parallel(*ohms)`: the combined resistance of several pull-ups in parallel (several breakout boards each bringing their own), $1 / \sum (1/R_i)$.

@@starter
def pullup_range(bus_pf, freq_hz, vdd=3.3):
    pass

def parallel(*ohms):
    pass

@@solution
def pullup_range(bus_pf, freq_hz, vdd=3.3):
    if freq_hz <= 100_000:
        t_rise = 1000e-9
    elif freq_hz <= 400_000:
        t_rise = 300e-9
    elif freq_hz <= 1_000_000:
        t_rise = 120e-9
    else:
        raise ValueError("I2C runs at up to 1 MHz here")
    r_min = (vdd - 0.4) / 0.003
    r_max = t_rise / (0.8473 * bus_pf * 1e-12)
    if r_min > r_max:
        raise ValueError("no pull-up value works: slow down, shorten or buffer the bus")
    return r_min, r_max

def parallel(*ohms):
    return 1 / sum(1 / r for r in ohms)

@@tests
import pytest

def close(a, b, tol=1.0):
    return abs(a - b) <= tol

def test_fast_mode():
    """100 pF at 400 kHz: about 967 Ω to 3541 Ω"""
    lo, hi = pullup_range(100, 400_000)
    assert close(lo, 966.67) and close(hi, 3540.7), (lo, hi)

def test_standard_mode():
    """100 kHz allows a rise time of 1000 ns"""
    lo, hi = pullup_range(200, 100_000)
    assert close(hi, 5901.1), hi

def test_fast_mode_plus():
    """1 MHz allows only 120 ns"""
    lo, hi = pullup_range(50, 1_000_000)
    assert close(hi, 2832.5), hi

def test_five_volt():
    """A 5 V bus needs a larger minimum"""
    lo, _ = pullup_range(100, 100_000, vdd=5.0)
    assert close(lo, 1533.33), lo

def test_impossible():
    """400 pF at 1 MHz can't work, and 3.4 MHz isn't supported"""
    with pytest.raises(ValueError):
        pullup_range(400, 1_000_000)
    with pytest.raises(ValueError):
        pullup_range(50, 3_400_000)

def test_parallel():
    """Three boards with 4.7 kΩ each make about 1.57 kΩ"""
    assert close(parallel(4700, 4700, 4700), 1566.67)
    assert close(parallel(10_000), 10_000)

@@hint
Choose `t_rise` from the frequency first, then compute both limits and compare them.
:::

:::quiz emb-protocols-check Quick check
? How does an I2C controller choose which device to talk to?
- [x] Each device has an address, sent at the start of every transfer
- [ ] With a separate chip-select wire per device
- [ ] It talks to all devices at once
> SPI uses chip-select wires; I2C uses addresses on a shared two-wire bus.

? A 16-bit two's complement register reads 0xFFF0. What value is it?
- [ ] 65520
- [x] −16
- [ ] 16
> 0xFFF0 = 65520, and 65520 − 65536 = −16.

? A temperature sensor on I2C reads correctly most of the time, but now and then exactly 2 °C or 4 °C low. It's fine at 100 kHz. What do you suspect first?
- [ ] A software bug in the conversion
- [x] Pull-ups too weak for 400 kHz: slow rising edges make some 1 bits read as 0
- [ ] The sensor's address
> Occasional, plausible, wrong values that improve at a lower speed point at rise time: stronger pull-ups, shorter wires, or a slower bus.

? A new SPI flash chip returns its ID as 0x9A instead of the datasheet's 0x4D. What's the likely cause?
- [ ] The wrong chip-select pin
- [x] The wrong SPI mode: the bits are sampled on the wrong clock edge, shifting them by one
- [ ] A baud-rate mismatch
> 0x4D shifted left by one bit is 0x9A. Check CPOL and CPHA against the datasheet's timing diagram.

? Why does the MPU-6050 read all zeros straight after power-on?
- [ ] It's broken
- [x] It starts in sleep mode; write 0 to PWR_MGMT_1 to wake it
- [ ] I2C needs a pull-down
> Datasheets always describe the power-on state; read that section first.

? What's the NMEA checksum for?
- [x] Detecting sentences corrupted on the serial line
- [ ] Encrypting the position
- [ ] Counting satellites
> Discard sentences whose XOR checksum doesn't match.
:::
