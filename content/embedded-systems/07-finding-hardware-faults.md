---
title: Finding hardware faults
summary: A method for boards that don't work. Measure power and wiring with a multimeter, read an I2C bus on a logic analyser, see edges and ripple on an oscilloscope, recognise the common failure signatures, recover a stuck bus, and write firmware that survives a flaky sensor.
minutes: 90
kind: lesson
---

A hospital pharmacy keeps its vaccines and insulin in forty medical fridges, each with a small logger: a microcontroller, a temperature sensor on a cable inside the fridge, and a radio that raises an alarm if the temperature leaves 2 to 8 °C. Three of the loggers raise "sensor missing" alarms a few times a day. Each time, a nurse walks over, finds the fridge at 4 °C, and silences the alarm. After a fortnight, the nurses have started silencing them without walking over. That is how a real alarm gets missed.

The firmware team's first theory is a software bug; the second is a bad batch of sensors. Neither is checked, because nobody knows how to check. This lesson is about how to find out: a method, the three instruments that answer most questions, the failure signatures worth recognising on sight, and firmware that reports a sick sensor honestly instead of crashing or crying wolf.

The simulated Pico from earlier lessons can now misbehave on demand. `pico_sim.i2c_fault()` breaks a device in one of four ways, `pico_sim.set_i2c_wiring()` changes the pull-up resistors, and `pico_sim.bus_trace()` records every transfer the way a logic analyser would.

## A fault-finding order

Experienced engineers don't start with the code. They work from the bottom up, because every layer depends on the one below it, and the bottom layers are the quickest to check:

1. **Write down the symptom exactly.** "The sensor doesn't work" is not a symptom. "`scan()` returns `[]` on this board, `[0x48, 0x68]` on that one" is. Note when it happens: always, after a reset, when the motor starts, when it's warm.
2. **Power.** Measure the supply **at the chip that misbehaves**, not at the power supply. A long thin wire, a bad breadboard contact or a regulator at its limit can leave 2.6 V where 3.3 V should be.
3. **Ground and wiring.** Continuity of every wire, with the power off. Is ground actually shared between the boards? Are SDA and SCL swapped (the most common wiring mistake of all)?
4. **Signal levels at rest.** With power on and nothing happening, both I2C lines should sit at the supply voltage, held there by the pull-ups.
5. **Signals in motion.** A logic analyser to see what was said; an oscilloscope to see whether the edges are clean enough to be understood.
6. **Firmware.** Only now: addresses, register numbers, timing, error handling.

Two habits make the method work. **Change one thing at a time**, and write down what you changed and what happened; otherwise two changes cancel out and you learn nothing. And **halve the problem**: if a bus has four devices, disconnect two. If the fault stays, it's in the half you kept.

## The multimeter

A £20 multimeter answers most "is it the hardware?" questions in a minute. The measurements that matter for a sensor bus:

| Measure | How | Expect | If not |
| --- | --- | --- | --- |
| Supply at the sensor | DC volts, power on, VCC pin to GND pin | 3.3 V (within about 0.1 V) | Bad connection, overloaded regulator, wrong pin |
| Idle bus levels | DC volts, power on, no traffic, SDA to GND and SCL to GND | 3.3 V on both | Near 0 V: something holds the line low (a stuck device, a short). Around 1 to 2 V: no pull-up, the line is floating |
| Pull-up resistance | Ohms, **power off**, SDA to 3V3 and SCL to 3V3 | 1 to 10 kΩ (several boards in parallel: lower) | Open circuit or tens of kΩ: no external pull-ups |
| Shorts | Continuity beep, power off, SDA to GND, SCL to GND, SDA to SCL | No beep | A solder bridge, a crushed cable |
| Ground | Continuity between each board's GND | Beep | Boards without a common ground can't agree what "low" means |

Measure voltage with the circuit powered, and resistance and continuity with it **off**: a resistance range on a live circuit gives meaningless numbers, and can damage the meter. A multimeter averages over a fraction of a second, so it can't see anything fast. A bus that reads 3.2 V on a meter may be dipping to 0 V a thousand times a second; that's what the other two instruments are for.

## The logic analyser

A **logic analyser** samples several digital lines millions of times a second and shows them as high or low over time. Its software then **decodes** protocols: point it at SDA and SCL, and it labels the start conditions, address bytes, ACKs and data, the way the bus trace in [Talking to chips: I2C, SPI and UART](/learn/embedded-systems/i2c-spi-and-uart) does. Cheap USB analysers with 8 channels at 24 MHz are enough for I2C, UART and slow SPI, and open-source software (sigrok's PulseView) or the vendor's own decodes them.

Rules for a useful capture:

- **Sample at least 4 to 10 times faster than the bus clock**: 4 MHz or more for a 400 kHz I2C bus.
- **Connect ground first**, to the board's ground, close to the signals.
- **Trigger** on the event you care about: SDA falling while SCL is high (a START), or an error pin your firmware raises when a read fails. A capture that starts just before the fault is worth a hundred that don't.

A real capture of a TMP102 read looks like this in the analyser's window (described here in text):

```text
SCL  ‾‾‾‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾\_/‾‾ ... ‾\_/‾\_/‾‾‾‾‾
SDA  ‾‾\___/‾‾‾‾‾‾\___________/‾‾‾\___ ...      ‾‾‾‾‾‾‾\_/‾‾‾‾
      [S][  Setup Write to 0x48  ][A][   0x00   ][A] ... [ 0x80 ][N][P]
```

The decoder row underneath is what you read: **S** for start, the address and direction, **A** for ACK, **N** for NACK, **P** for stop.

The simulator's `bus_trace()` gives you the same decoded view. Here is the one capture every embedded engineer has seen a hundred times: a device that doesn't answer.

```python
from machine import I2C, Pin
import pico_sim

i2c = I2C(0, scl=Pin(5), sda=Pin(4))
pico_sim.remove_i2c_device(0x48)        # the temperature sensor's cable has come off

try:
    i2c.readfrom_mem(0x48, 0x00, 2)
except OSError as e:
    print("OSError:", e)
print(pico_sim.bus_trace_text())
```

START, the address, NACK, STOP: the controller asked, and nobody at 0x48 pulled SDA low. The trace can't tell you *why* (no power, wrong address, broken wire, a device too busy to answer), but it rules out the firmware's register logic entirely: the conversation never got that far.

The **error number** carries the same information, and firmware should look at it. What a port reports varies: the RP2040's hardware I2C in MicroPython raises `EIO` (errno 5) for a NACK and `ETIMEDOUT` (110) for a timeout, MicroPython's software `SoftI2C` raises `ENODEV` (19) for a NACK, and the simulator uses 19, 110 and 5 (for a bus error). Code that handles faults should check `e.errno` against a set of values, not one number, and never match on the message text.

## The oscilloscope

A logic analyser decides "high or low" and shows you the decision. An **oscilloscope** shows the actual voltage, and that's where analog problems live:

- **Rise times.** An I2C edge pulled up by a resistor doesn't jump; it curves up like the RC charge from [Electronics essentials](/learn/embedded-systems/electronics-essentials). On a scope, a healthy 400 kHz bus shows square-ish edges. Weak pull-ups or a long cable show "shark fins": the line is still climbing when the next clock edge samples it. Measure the rise time from 30% to 70% of the supply and compare it with the I2C limit (300 ns at 400 kHz).
- **Ringing and overshoot.** Fast SPI edges on a long wire overshoot and ring, sometimes enough to count as an extra clock edge. That's the signature of an SPI device that works on the bench and garbles data in the enclosure with its longer cable.
- **Supply dips and ripple.** Set the scope to trigger on the 3.3 V rail falling below 3.1 V, then switch on the motor, the radio or the compressor. A dip that crosses the microcontroller's **brownout** threshold resets it; a smaller one corrupts a transfer or an ADC reading.

Two scope habits. Use the probe's short ground spring, not the long ground clip, for fast edges: the long lead is an antenna and adds ringing that isn't really there. And use the 10× setting on the probe, which loads the circuit far less than 1×.

Logic analysers answer "what was said?"; scopes answer "could it be heard?". You'll often need both: the analyser shows that byte 0x80 arrived as 0x00, and the scope shows why.

## Common failure signatures

Most bus faults fall into a handful of patterns. Recognising them saves hours:

| Symptom | Likely causes | Check first |
| --- | --- | --- |
| `scan()` finds nothing | No power to the device; no pull-ups; SDA and SCL swapped; SDA held low by a stuck device; missing ground | Supply at the device, idle bus levels, pull-up resistance |
| `scan()` finds every address, or nonsense addresses | SDA held low with a software I2C controller (every address seems to be acknowledged); a short | Idle SDA level |
| `scan()` finds the device, but at a different address | Address pins (A0, A1) wired differently; a different variant of the chip | The datasheet's address table, the board's address jumpers |
| `ENODEV` or `EIO` now and then | A loose connector, noise from motors or relays, marginal pull-ups | Correlate failures with other events; wiggle the cable while logging |
| Plausible but occasionally wrong values | Slow edges (pull-ups too weak, too much capacitance), noise, no checksum | Rise time on a scope; does it go away at 100 kHz? |
| `ETIMEDOUT` | A device stretching the clock too long; SCL held low; a device busy converting | Which device, and what was it asked to do just before? |
| Everything fails after a reset of the microcontroller, works after unplugging power | A stuck bus: the sensor didn't see the reset, and is still holding SDA low mid-byte | Idle SDA level after the reset |
| Works on the bench, fails in the machine | Longer cables, electrical noise, a weaker supply under load, temperature | Scope on the supply and the bus with the machine running |
| UART shows garbage | Wrong baud rate, TX and RX swapped, no common ground | Baud setting on both ends, a loopback test |
| SPI values shifted by one bit | Wrong SPI mode (clock polarity or phase) | The datasheet's timing diagram against your mode |

## Recovering a stuck bus

The "works after unplugging, fails after a reset" pattern deserves a closer look, because it's common and the fix is firmware. Suppose the microcontroller resets while a sensor is sending a byte whose next bit is 0: the sensor is holding SDA low, waiting for the next clock pulse to move on. The microcontroller restarts, sees SDA low, and concludes the bus is busy. Nothing will ever clock the sensor, so it never lets go.

The recovery, described in the I2C specification itself, is to clock SCL by hand up to nine times (enough to finish any byte and its acknowledge bit) until the device releases SDA, and then generate a STOP condition so every device resets its state machine:

```python
from machine import I2C, Pin
import time
import pico_sim

SCL, SDA = 5, 4
i2c = I2C(0, scl=Pin(SCL), sda=Pin(SDA))
pico_sim.i2c_fault(0x68, "stuck", clocks=5)   # the IMU was reset half way through sending a byte

print("scan:", i2c.scan())
try:
    i2c.readfrom_mem(0x48, 0x00, 2)
except OSError as e:
    print("read:", e)

def recover_bus(scl_id, sda_id, max_clocks=9):
    """Clock SCL until the stuck device lets go of SDA, then send a STOP. Returns clocks used."""
    scl = Pin(scl_id, Pin.OPEN_DRAIN, value=1)
    sda = Pin(sda_id, Pin.IN, Pin.PULL_UP)
    clocks = 0
    while sda.value() == 0:
        if clocks == max_clocks:
            raise OSError("SDA still held low after 9 clocks: power-cycle the device")
        scl.value(0)
        time.sleep_us(5)
        scl.value(1)                  # each rising edge lets the device shift out one more bit
        time.sleep_us(5)
        clocks += 1
    # STOP: SDA goes from low to high while SCL is high
    sda = Pin(sda_id, Pin.OPEN_DRAIN, value=0)
    time.sleep_us(5)
    sda.value(1)
    return clocks

print("SDA held low:", pico_sim.level(SDA) == 0)
print("recovered after", recover_bus(SCL, SDA), "clocks")
i2c = I2C(0, scl=Pin(SCL), sda=Pin(SDA))          # hand the pins back to the I2C peripheral
print("scan:", [hex(a) for a in i2c.scan()])
```

Notice the symptom first: one stuck device took down the **whole bus**, including the temperature sensor at 0x48, which was innocent. A stuck bus always looks like "everything broke at once". Professional firmware runs this recovery at every boot, before the first transfer, and again whenever a transfer fails with a bus error. If nine clocks don't free it, the only cure left is cutting the device's power, which is why some boards power their sensors from a GPIO-controlled switch.

## Worked case: the pharmacy fridges

Back to the three loggers raising false alarms. The team works through the method.

**Power, wiring, levels.** At the bench, all three loggers measure 3.3 V at the sensor, the bus idles at 3.3 V, the pull-ups measure 4.7 kΩ, and nothing is shorted. The sensors work perfectly on the bench for a whole day. So the fault needs something the bench doesn't have.

**Symptom detail.** The firmware only logged "sensor missing". The team changes it to log every failed read with its time and `errno`, and, since the logger already watches the compressor relay on GP10 to report compressor duty, the time since the compressor last started. Here is a simulation of two hours in one of the fridges:

```python
from machine import I2C, Pin
import time
import pico_sim

# --- the simulated fridge: the compressor starts every 17 minutes and runs for 6;
#     for 250 ms after each start, relay noise makes the sensor miss its address about a third of the time
starts_ms = list(range(60_000, 2 * 3_600_000, 17 * 60_000))
for at in starts_ms:
    pico_sim.set_input(10, 1, at_ms=at)                 # GP10 reads the compressor relay
    pico_sim.set_input(10, 0, at_ms=at + 6 * 60_000)
    pico_sim.i2c_fault(0x48, "nack", at_ms=at, until_ms=at + 250, rate=0.3)
pico_sim.set_temperature(4.5)

# --- the logger: read every 100 ms for two hours, and record every failure
i2c = I2C(0, scl=Pin(5), sda=Pin(4))
compressor = Pin(10, Pin.IN)
errors, last_start, was_on = [], None, 0
for _ in range(72_000):
    on = compressor.value()
    if on and not was_on:
        last_start = time.ticks_ms()
    was_on = on
    try:
        i2c.readfrom_mem(0x48, 0x00, 2)
    except OSError as e:
        since = None if last_start is None else time.ticks_diff(time.ticks_ms(), last_start)
        errors.append((time.ticks_ms(), e.errno, since))
    time.sleep_ms(100)

print(len(errors), "failed reads out of 72000;", len(starts_ms), "compressor starts")
print("errno values:", sorted({e for _, e, _ in errors}))
delays = [s for _, _, s in errors]
print("every failure came", min(delays), "to", max(delays), "ms after a compressor start")
```

Every failure is a NACK, and every one falls within a quarter of a second of the compressor starting. That's not a bad sensor or a software bug: it's **electrical noise** from the compressor's relay and motor current, coupling into the 1.5 m sensor cable that runs alongside the compressor's power wires. The three noisy loggers turn out to be the three fridges where the installer routed the sensor cable through the same grommet as the mains cable.

**The fix comes in two layers.** Hardware: reroute the cables, use a twisted pair (SDA with ground, SCL with ground), add a snubber across the relay contacts, drop the bus to 100 kHz. Firmware: a single failed read is not an alarm. The logger now retries, rejects readings that fail a plausibility check, and raises "sensor fault" only after the sensor has failed continuously for one minute, which is still far inside the pharmacy's requirement to alarm within ten minutes of losing a temperature record. The nurses stop getting false alarms, so they start trusting the real ones again.

Retries are the second layer, never the first. Here's why:

```python
from machine import I2C, Pin
import time
import pico_sim

pico_sim.set_temperature(4.5)
pico_sim.i2c_fault(0x48, "nack", rate=0.3)     # a marginal connection: 30% of transfers fail

i2c = I2C(0, scl=Pin(5), sda=Pin(4))

def read_celsius(i2c, address=0x48, attempts=3):
    for attempt in range(attempts):
        try:
            data = i2c.readfrom_mem(address, 0x00, 2)
        except OSError as e:
            last_error = e
            time.sleep_ms(2)                     # give the bus a moment, then try again
            continue
        raw = (data[0] << 4) | (data[1] >> 4)
        return (raw - 4096 if raw & 0x800 else raw) * 0.0625
    raise last_error

failed = 0
for _ in range(1000):
    try:
        read_celsius(i2c)
    except OSError:
        failed += 1
print(f"single attempts fail about {1 - 0.7 * 0.7:.0%} of the time; with 3 attempts, {failed} of 1000 reads failed")
```

Each read addresses the sensor twice (once to write the register number, once to read), so a 30% failure per transfer becomes about half of all single attempts. Three attempts bring it down to about one read in seven, which is still terrible, and the retries now hide how bad the connection is. Retry for the occasional glitch; **count** the retries and report them, so a connection that's getting worse shows up in your telemetry long before it fails outright.

## Debugging Rust firmware: probes, breakpoints and RTT

MicroPython gives you a REPL; compiled firmware gives you a **debug probe**. The Raspberry Pi Debug Probe (or any CMSIS-DAP probe) connects to the chip's SWD pins and, with `probe-rs`, lets you:

- flash and run in one step (`cargo run` with probe-rs configured as the runner),
- stop at **breakpoints**, step, and inspect variables and registers from VS Code,
- stream log messages over **RTT** (real-time transfer), which writes into a memory buffer the probe reads, so logging costs microseconds instead of the milliseconds a UART takes. The `defmt` crate formats those messages on your laptop rather than on the chip, keeping the firmware small.

When firmware crashes with a **hard fault**, the probe shows the program counter and the stack at the moment of the crash, and the panic message if the panic handler prints one over RTT. A crash that happens only in the field can't be caught this way, which is why [Reliable firmware](/learn/embedded-systems/reliable-firmware) keeps a fault log in flash.

## Common mistakes

- **Starting with the code.** An hour reading a driver for a bug, when the sensor's VCC wire was in the wrong breadboard row.
- **Trusting the power supply's display** instead of measuring at the chip.
- **Logging "error" without the errno, the time and the context.** The pharmacy team only cracked the case once each failure carried a time and a reason.
- **Retries without a count.** The retry hides the fault until the day it can't.
- **A long ground lead on a scope probe**, then chasing ringing that the probe itself created.
- **Crashing on a sensor error.** One failed I2C read should never take down a device whose other jobs (logging, alarms, the radio) still work. Mark the sensor as failed, keep running, and report it.
- **Changing three things at once.** It works now, and nobody knows which change mattered, or whether one of the others broke something else.

## How it's done at work

Hardware bring-up of a new board follows a checklist: inspect for solder bridges, power up through a current-limited bench supply (a short shows as current limiting instead of smoke), measure every rail, then bring up one peripheral at a time, each with a small test firmware. Teams keep the results, with scope screenshots, in the board's bring-up report, so the next revision can be compared against it.

Production firmware carries **diagnostics** built in: a self-test command that scans the bus and reads every device's ID, counters for retries and errors per device, and a fault log. Field returns are then diagnosed from data, not guesses. In medical and automotive work this is formalised: every detectable fault has an identifier, a defined reaction (retry, degrade, safe state) and a test that proves the reaction happens, under standards such as IEC 62304 and ISO 26262.

Reviewers of driver code ask: what happens when this transfer fails? Is every timeout bounded? Is the bus recovered at boot? Are failures counted and reported, and does a sensor fault leave the rest of the device working?

## Practice

:::exercise emb-decode-trace Decode a bus capture
A logic analyser capture arrives as a list of `BusEvent(t_us, kind, byte, ack)` tuples, the format `pico_sim.bus_trace()` returns. `kind` is `"start"`, `"restart"`, `"stop"`, `"byte"`, `"timeout"` or `"arb_lost"`. Write `decode(events)` that groups it into **transactions** and returns a list of dicts:

- `"addr"`: the 7-bit address (from the first byte after the start).
- `"write"`: a list of the data bytes written (not the address bytes).
- `"read"`: a list of the data bytes read.
- `"ok"`: `True` only if every address byte was ACKed and there was no `"timeout"` or `"arb_lost"`.

A transaction begins at `"start"` and ends at `"stop"` or at the next `"start"`. A `"restart"` continues the same transaction: the byte after it is an address byte again, and its lowest bit says whether the following bytes are written (0) or read (1).

@@starter
def decode(events):
    pass

@@solution
def decode(events):
    transactions = []
    current = None
    expect_address = False
    reading = False
    for e in events:
        if e.kind == "start":
            current = {"addr": None, "write": [], "read": [], "ok": True}
            transactions.append(current)
            expect_address = True
        elif current is None:
            continue
        elif e.kind == "restart":
            expect_address = True
        elif e.kind == "stop":
            current = None
        elif e.kind in ("timeout", "arb_lost"):
            current["ok"] = False
        elif e.kind == "byte":
            if expect_address:
                if current["addr"] is None:
                    current["addr"] = e.byte >> 1
                reading = bool(e.byte & 1)
                if not e.ack:
                    current["ok"] = False
                expect_address = False
            elif reading:
                current["read"].append(e.byte)
            else:
                current["write"].append(e.byte)
    return transactions

@@tests
import pico_sim
from machine import I2C, Pin

def capture(action):
    pico_sim.reset()
    i2c = I2C(0, scl=Pin(5), sda=Pin(4))
    try:
        action(i2c)
    except OSError:
        pass
    return pico_sim.bus_trace()

def test_register_read():
    """A register read is one transaction: the register written, two bytes read"""
    pico_sim.reset()
    pico_sim.set_temperature(21.5)
    events = capture(lambda i2c: i2c.readfrom_mem(0x48, 0x00, 2))
    assert decode(events) == [{"addr": 0x48, "write": [0x00], "read": [0x15, 0x80], "ok": True}]

def test_register_write():
    """A register write puts the register number first, then the data"""
    events = capture(lambda i2c: i2c.writeto_mem(0x68, 0x6B, b"\x00"))
    assert decode(events) == [{"addr": 0x68, "write": [0x6B, 0x00], "read": [], "ok": True}]

def test_nack():
    """A device that doesn't answer gives ok = False"""
    events = capture(lambda i2c: i2c.readfrom_mem(0x50, 0x10, 4))
    assert decode(events) == [{"addr": 0x50, "write": [], "read": [], "ok": False}]

def test_several():
    """Several transactions, in order"""
    def action(i2c):
        i2c.readfrom_mem(0x68, 0x75, 1)
        i2c.writeto_mem(0x68, 0x6B, b"\x00")
    result = decode(capture(action))
    assert [t["addr"] for t in result] == [0x68, 0x68]
    assert result[0]["read"] == [0x68] and result[1]["write"] == [0x6B, 0x00]

def test_bus_errors():
    """A timeout or lost arbitration marks the transaction as failed, even without a STOP"""
    E = pico_sim.BusEvent
    events = [E(0, "start", None, None), E(1, "arb_lost", None, None),
              E(50, "start", None, None), E(51, "byte", 0x90, True), E(60, "timeout", None, None),
              E(100, "start", None, None), E(101, "byte", 0x91, True), E(110, "byte", 0x42, False),
              E(120, "stop", None, None)]
    assert decode(events) == [
        {"addr": None, "write": [], "read": [], "ok": False},
        {"addr": 0x48, "write": [], "read": [], "ok": False},
        {"addr": 0x48, "write": [], "read": [0x42], "ok": True},
    ]

@@hint
Keep the current transaction, a flag saying "the next byte is an address", and a flag saying whether the data bytes are being read. Set the address flag on `"start"` and `"restart"`.

@@hint
For an address byte, the address is `byte >> 1` and the direction is `byte & 1`. A NACKed data byte at the end of a read is normal (the controller says "enough"), so only a NACKed **address** byte makes `ok` false.
:::

:::exercise emb-diagnose-board Diagnose the bench
Five loggers came back from the field. For each, a technician recorded a dict of measurements:

- `"vcc"`: volts at the sensor's VCC pin, powered.
- `"sda_idle"`, `"scl_idle"`: volts on each bus line, powered, with no traffic.
- `"pullup_ohms"`: resistance from SDA to 3V3 with the power off (`None` if the meter showed an open circuit).
- `"scan"`: the addresses `scan()` found; `"expected"`: the address the firmware uses.
- `"rise_ns"`: the SDA rise time a scope measured; `"freq"`: the bus speed in hertz.

Write `diagnose(m)` returning **the first** of these that applies, checking in this order (the fault-finding order: power, levels, pull-ups, addressing, signal quality):

1. `"no power"`: `vcc` is below 3.0.
2. `"stuck bus"`: either idle line is below 0.8 V.
3. `"missing pull-ups"`: `pullup_ohms` is `None` or above 20,000.
4. `"wrong address"`: `scan` isn't empty but doesn't contain `expected`.
5. `"slow edges"`: `rise_ns` is over the limit for the speed (1000 ns up to 100 kHz, 300 ns up to 400 kHz, 120 ns above).
6. `"ok"` otherwise.

@@starter
def diagnose(m):
    pass

@@solution
def diagnose(m):
    if m["vcc"] < 3.0:
        return "no power"
    if m["sda_idle"] < 0.8 or m["scl_idle"] < 0.8:
        return "stuck bus"
    if m["pullup_ohms"] is None or m["pullup_ohms"] > 20_000:
        return "missing pull-ups"
    if m["scan"] and m["expected"] not in m["scan"]:
        return "wrong address"
    limit = 1000 if m["freq"] <= 100_000 else 300 if m["freq"] <= 400_000 else 120
    if m["rise_ns"] > limit:
        return "slow edges"
    return "ok"

@@tests
GOOD = {"vcc": 3.29, "sda_idle": 3.28, "scl_idle": 3.29, "pullup_ohms": 4700,
        "scan": [0x48], "expected": 0x48, "rise_ns": 180, "freq": 400_000}

def board(**changes):
    m = dict(GOOD)
    m.update(changes)
    return m

def test_good():
    """A healthy board is ok"""
    assert diagnose(GOOD) == "ok"

def test_power_first():
    """A dead supply explains everything else, so it comes first"""
    assert diagnose(board(vcc=0.02, sda_idle=0.0, scl_idle=0.0, scan=[])) == "no power"

def test_stuck():
    """SDA or SCL held low at idle is a stuck bus"""
    assert diagnose(board(sda_idle=0.05, scan=[])) == "stuck bus"
    assert diagnose(board(scl_idle=0.1, scan=[])) == "stuck bus"

def test_pullups():
    """No pull-ups measured, or only the chip's weak internal ones"""
    assert diagnose(board(pullup_ohms=None, scan=[])) == "missing pull-ups"
    assert diagnose(board(pullup_ohms=55_000)) == "missing pull-ups"
    assert diagnose(board(pullup_ohms=20_000)) != "missing pull-ups"

def test_address():
    """The scan found something, but not what the firmware expects"""
    assert diagnose(board(scan=[0x49])) == "wrong address"
    assert diagnose(board(scan=[])) == "ok"

def test_edges():
    """Rise time against the limit for the bus speed"""
    assert diagnose(board(rise_ns=420)) == "slow edges"
    assert diagnose(board(rise_ns=420, freq=100_000)) == "ok"
    assert diagnose(board(rise_ns=150, freq=1_000_000)) == "slow edges"
:::

:::exercise emb-bus-recovery Recover a stuck bus
Write `recover_bus(scl_id, sda_id)` for the simulated Pico:

- Make SCL an open-drain output (`Pin.OPEN_DRAIN`, starting high) and SDA an input with a pull-up.
- While SDA reads 0, pulse SCL low then high (a few microseconds each), counting the pulses. Never send more than **9**: if SDA is still low after 9, raise `OSError`.
- Once SDA is high, send a STOP: drive SDA low (as an open-drain output), wait a few microseconds, then release it high, with SCL high throughout.
- Return the number of clock pulses used (0 if the bus wasn't stuck).

@@starter
from machine import Pin
import time

def recover_bus(scl_id, sda_id):
    pass

@@solution
from machine import Pin
import time

def recover_bus(scl_id, sda_id):
    scl = Pin(scl_id, Pin.OPEN_DRAIN, value=1)
    sda = Pin(sda_id, Pin.IN, Pin.PULL_UP)
    clocks = 0
    while sda.value() == 0:
        if clocks == 9:
            raise OSError("SDA still low after 9 clocks")
        scl.value(0)
        time.sleep_us(5)
        scl.value(1)
        time.sleep_us(5)
        clocks += 1
    sda = Pin(sda_id, Pin.OPEN_DRAIN, value=0)
    time.sleep_us(5)
    sda.value(1)
    return clocks

@@tests
import pico_sim
from machine import I2C, Pin

def stuck(clocks):
    pico_sim.reset()
    i2c = I2C(0, scl=Pin(5), sda=Pin(4))
    pico_sim.i2c_fault(0x68, "stuck", clocks=clocks)
    return i2c

def rising_edges(pin, since=0):
    h = pico_sim.history(pin)[since:]
    return sum(1 for (_, a), (_, b) in zip(h, h[1:]) if a == 0 and b == 1)

def test_recovers():
    """Frees a bus that needs 3 clocks, and the sensors answer again"""
    stuck(3)
    assert recover_bus(5, 4) == 3
    assert I2C(0, scl=Pin(5), sda=Pin(4)).scan() == [0x48, 0x68]

def test_more_clocks():
    """Keeps clocking until SDA is released (8 clocks here)"""
    stuck(8)
    assert recover_bus(5, 4) == 8

def test_sends_stop():
    """Ends with a STOP: SDA low then high while SCL stays high"""
    stuck(2)
    recover_bus(5, 4)
    sda = pico_sim.history(4)
    assert len(sda) >= 2 and sda[-2][1] == 0 and sda[-1][1] == 1, sda
    assert pico_sim.level(5) == 1

def test_not_stuck():
    """A healthy bus needs no clocks"""
    pico_sim.reset()
    I2C(0, scl=Pin(5), sda=Pin(4))
    before = len(pico_sim.history(5))
    assert recover_bus(5, 4) == 0
    assert rising_edges(5, before - 1) == 0

def test_gives_up():
    """Never more than 9 clocks: a device that won't let go needs a power cycle"""
    stuck(12)
    before = len(pico_sim.history(5))
    try:
        recover_bus(5, 4)
    except OSError:
        clocks = rising_edges(5, before - 1)
        assert clocks <= 9, f"{clocks} clocks"
        return
    raise AssertionError("expected OSError when 9 clocks aren't enough")

@@hint
`Pin(scl_id, Pin.OPEN_DRAIN, value=1)` and `Pin(sda_id, Pin.IN, Pin.PULL_UP)`. Loop `while sda.value() == 0:`, checking the count before each pulse.
:::

:::exercise emb-robust-sensor A sensor channel that survives faults
Write the temperature channel for the pharmacy logger: a class `TemperatureChannel(i2c, address=0x48)` with a method `read()` that never raises.

- One **attempt** reads the TMP102's register 0 **twice** (the TMP102 has no checksum, so two agreeing reads are your check) and converts each to °C (12-bit two's complement, 0.0625 °C per step). The attempt succeeds if both reads are within 0.125 °C of each other and the first is between −40 and 125 °C. An `OSError` fails the attempt.
- `read()` makes up to **3** attempts. On success it returns the first reading, sets `self.status = "ok"` and `self.consecutive_failures = 0`.
- If all 3 attempts fail, it returns `None` and adds one to `self.consecutive_failures`; when that reaches **3**, `self.status` becomes `"failed"`.
- A new channel starts with `status == "ok"` and `consecutive_failures == 0`.

The tests use the simulator's fault injection: corrupted bytes, intermittent NACKs and a sensor that disappears and comes back.

@@starter
class TemperatureChannel:
    def __init__(self, i2c, address=0x48):
        pass

    def read(self):
        pass

@@solution
class TemperatureChannel:
    def __init__(self, i2c, address=0x48):
        self.i2c = i2c
        self.address = address
        self.status = "ok"
        self.consecutive_failures = 0

    def _celsius(self):
        data = self.i2c.readfrom_mem(self.address, 0x00, 2)
        raw = (data[0] << 4) | (data[1] >> 4)
        return (raw - 4096 if raw & 0x800 else raw) * 0.0625

    def _attempt(self):
        try:
            first = self._celsius()
            second = self._celsius()
        except OSError:
            return None
        if abs(first - second) > 0.125 or not -40 <= first <= 125:
            return None
        return first

    def read(self):
        for _ in range(3):
            value = self._attempt()
            if value is not None:
                self.status = "ok"
                self.consecutive_failures = 0
                return value
        self.consecutive_failures += 1
        if self.consecutive_failures >= 3:
            self.status = "failed"
        return None

@@tests
import pico_sim
from machine import I2C, Pin

def channel():
    pico_sim.reset()
    pico_sim.set_temperature(4.5)
    return TemperatureChannel(I2C(0, scl=Pin(5), sda=Pin(4)))

def test_normal():
    """Reads the temperature from a healthy sensor"""
    ch = channel()
    assert ch.read() == 4.5
    assert ch.status == "ok" and ch.consecutive_failures == 0

def test_corrupt_bytes_rejected():
    """With 5% of bytes corrupted, almost no wrong value gets through"""
    ch = channel()
    pico_sim.i2c_fault(0x48, "corrupt", rate=0.05)
    values = [ch.read() for _ in range(200)]
    wrong = [v for v in values if v is not None and abs(v - 4.5) > 0.25]
    assert len(wrong) <= 1, f"{len(wrong)} wrong values got through: {wrong[:5]}"

def test_intermittent_nacks():
    """Occasional NACKs never raise, and most reads still succeed"""
    ch = channel()
    pico_sim.i2c_fault(0x48, "nack", rate=0.1)
    values = [ch.read() for _ in range(100)]
    assert sum(v is not None for v in values) >= 85
    assert all(v is None or v == 4.5 for v in values)

def test_sensor_lost_and_found():
    """A missing sensor gives None, 'failed' after 3 reads, and recovers when it's back"""
    ch = channel()
    sensor = pico_sim.i2c_device(0x48)
    pico_sim.remove_i2c_device(0x48)
    assert ch.read() is None and ch.status == "ok" and ch.consecutive_failures == 1
    ch.read()
    assert ch.status == "ok"
    ch.read()
    assert ch.status == "failed" and ch.consecutive_failures == 3
    pico_sim.add_i2c_device(0x48, sensor)
    assert ch.read() == 4.5
    assert ch.status == "ok" and ch.consecutive_failures == 0

def test_implausible():
    """A reading outside the sensor's range is rejected"""
    ch = channel()
    pico_sim.set_temperature(-60)
    assert ch.read() is None

@@hint
Split it into small methods: `_celsius()` does one transfer and the conversion; `_attempt()` calls it twice inside `try`/`except OSError` and returns the value or `None`; `read()` loops over three attempts and updates the counters.

@@hint
`abs(first - second) > 0.125` rejects a pair that disagrees; `not -40 <= first <= 125` rejects an impossible value.
:::

:::quiz emb-faults-quiz Check your judgement
? A board's I2C scan returned both sensors yesterday and returns `[]` today, after the firmware crashed and the watchdog reset it. Unplugging the USB cable and plugging it back in fixes it. What's the most likely cause?
- [ ] Both sensors failed overnight
- [x] A device was mid-transfer when the microcontroller reset, and is holding SDA low: a stuck bus
- [ ] The pull-up resistors are too weak
> "Everything fails after a reset, works after a power cycle" is the stuck-bus signature. Run the nine-clock recovery at boot.

? A motor controller logs occasional I2C NACKs from its current sensor. What do you do first?
- [ ] Add five retries to every transfer
- [ ] Replace the sensor
- [x] Log each failure with its time and errno, and correlate with what else the machine was doing
> Retries hide the problem; data finds it. If the failures line up with motor starts, it's noise, and the fix is wiring, filtering or layout.

? The multimeter shows 3.25 V on SDA with no traffic, but the scope shows edges that take 900 ns to rise on a 400 kHz bus. What does that tell you?
- [ ] The bus is fine: the voltage is correct
- [x] The pull-ups exist but are too weak for this speed and capacitance: stronger pull-ups, shorter wires, or 100 kHz
- [ ] SDA is stuck low
> A meter shows the resting level; only a scope shows how fast the line gets there. 900 ns is three times the 300 ns limit.

? Your firmware reads a sensor every second. One read raises `OSError`. What should the device do?
- [ ] Reset itself with the watchdog
- [ ] Raise an alarm at once
- [x] Retry a little, count it, and if failures continue, mark the sensor as failed and report it while the rest of the device keeps working
> A single failure is information, not an emergency. Persistent failure is a fault to report, not a reason to stop logging, alarming or communicating.

? You have only a multimeter. Which of these can it tell you?
- [x] Whether there's 3.3 V at the sensor and whether the pull-ups are fitted
- [ ] Whether the sensor acknowledged its address
- [ ] Whether the rising edges meet the I2C timing
> Meters show steady voltages and resistances. Acknowledgements need a logic analyser; edge timing needs a scope.
:::

## What's next

You can now find out *why* a bus doesn't work. [CAN, RS-485 and Modbus](/learn/embedded-systems/can-rs485-and-modbus) moves from buses inside one board to the buses that connect a car's controllers and a factory's machines, where noise, distance and many devices sharing one pair of wires are the normal case.
