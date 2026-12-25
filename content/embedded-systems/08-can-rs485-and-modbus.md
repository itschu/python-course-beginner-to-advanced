---
title: CAN, RS-485 and Modbus
summary: The buses that connect a car's controllers and a factory's machines. Differential signalling and termination, RS-485 multidrop and direction control, Modbus RTU frames, CRC-16, exceptions and timing, CAN frames, arbitration, error counters and bus-off, and decoding signals from CAN frames.
minutes: 90
kind: lesson
---

A water company runs forty pumping stations. In each one, a small controller polls eight energy meters and four variable-speed pump drives over a single twisted pair of wires, up to 300 metres long, past pump motors drawing hundreds of amps. It reads each device's registers every second and sends the totals to the control room. Meanwhile, in an electric bus, the battery manager, the motor inverter, the brakes and the dashboard share another pair of wires, exchanging a few thousand short messages a second, where a lost or late message matters.

I2C and SPI can't do either job: they're built for a few centimetres on one board. This lesson covers the buses that can. **RS-485** is the physical layer of most industrial serial links, and **Modbus RTU** is the protocol most often spoken over it. **CAN** (Controller Area Network) is the bus in every car built in the last twenty years, in trucks, tractors, lifts, medical beds and industrial machines. You'll implement the parts engineers have to get exactly right (CRCs, framing, arbitration, signal decoding) in plain Python, which is how you'd test them on a laptop before they go anywhere near a controller.

## Differential signalling

A UART signal is one wire measured against ground. Across a factory floor, "ground" at the two ends isn't the same voltage, and every motor nearby induces noise in the wire. Both shift the voltage the receiver sees.

A **differential** pair sends each bit on two wires at once, in opposite directions: for a 1, wire A goes up and wire B goes down; for a 0, the reverse. The receiver looks only at the **difference** A − B. Noise induced by a motor hits both wires of a twisted pair almost equally (it's **common-mode**), so it cancels in the subtraction:

```python
import random

rng = random.Random(7)
bits = [1, 0, 1, 1, 0, 0, 1, 0]
print("bit  noise   single wire (V)  A (V)   B (V)   A - B (V)")
for bit in bits:
    noise = rng.uniform(-2.0, 2.0)            # a motor starting nearby: the same on both wires
    single = (2.5 if bit else 0.0) + noise    # one wire against ground: threshold 1.25 V
    a = (3.5 if bit else 1.5) + noise         # a differential pair: A and B swap levels
    b = (1.5 if bit else 3.5) + noise
    print(f"{bit:>3}  {noise:+5.2f}   {single:+6.2f} -> {int(single > 1.25)}"
          f"     {a:+5.2f}   {b:+5.2f}   {a - b:+5.2f} -> {int(a - b > 0)}")
```

The single wire misread two of the eight bits; the differential pair read all eight, with the same noise. That's why RS-485, CAN, Ethernet and USB are all differential. Two practical rules come with it:

- **Twist the pair.** Twisting makes both wires pick up the same noise, which is what lets it cancel.
- **Terminate both ends.** At long distances and high speeds, a signal reflects off the end of the cable like a wave off a wall, and the reflection corrupts the next bits. A resistor matching the cable's impedance, **120 Ω**, at each of the two physical ends absorbs it. Not at every node: just the two ends. Measured with the power off between the two signal wires, a correctly terminated bus reads about 60 Ω (two 120 Ω in parallel). 120 Ω means one terminator is missing; 40 Ω means there's one too many. It's one of the most useful multimeter checks in the field.

## RS-485: many devices, one pair

**RS-485** is an electrical standard: a differential pair that many devices share (32 standard "unit loads", more with modern low-load transceivers), up to about 1200 m at low speeds. It defines voltages, not bytes: on top of it, devices usually speak UART framing, and a protocol such as Modbus.

Most RS-485 links are **half duplex**: one pair, so only one device may talk at a time. Each node's transceiver chip has a **driver enable** pin (DE). The firmware must:

1. Set DE high (take the bus),
2. Send the frame,
3. Wait until the **last stop bit has left the UART**, not just until the last byte was handed to it,
4. Set DE low (release the bus) before the other device starts its reply.

Getting step 3 wrong is the classic RS-485 bug. Release too early and the last byte is cut off, so its CRC fails at the other end; release too late and you're still driving the bus when the reply starts, and you collide with it. MicroPython's `UART.write()` returns once the bytes are queued, so the firmware waits for `uart.txdone()` (on ports that have it) or for the calculated transmission time. Many microcontrollers can drive DE automatically in hardware, which removes the problem.

When nobody is talking, nothing drives the pair, and noise could look like a start bit. **Bias resistors** (a pull-up on A and a pull-down on B, usually at the controller end) hold the idle bus in a defined state.

## Modbus RTU

**Modbus** dates from 1979 and is still the most common protocol in industrial automation, because it is simple: one **client** (historically "master") asks, and one **server** ("slave") answers. Every server has an address from 1 to 247. A server holds numbered 16-bit **registers**, and the most common requests are:

| Function | Name | Does |
| --- | --- | --- |
| 0x03 | Read Holding Registers | read 1 to 125 read/write registers |
| 0x04 | Read Input Registers | read 1 to 125 read-only registers (measurements) |
| 0x06 | Write Single Register | write one register |
| 0x10 | Write Multiple Registers | write several registers |

An RTU frame is binary:

```text
 [ server address ][ function ][ data ... ][ CRC low ][ CRC high ]
       1 byte          1 byte      N bytes      2 bytes, low byte first
```

A request to read 10 holding registers starting at register 0 from server 1 is `01 03 00 00 00 0A` plus a CRC. The reply is `01 03 14` (20 data bytes follow), then the 10 registers, each big-endian, then a CRC.

### The CRC-16

Every frame ends with a **CRC-16**: a 16-bit checksum that detects every burst of errors up to 16 bits long, and far more than a simple sum or XOR does. Modbus uses the variant with polynomial 0x8005, processed least significant bit first (so the code uses 0xA001, the polynomial bit-reversed), starting from 0xFFFF:

```python
def crc16_modbus(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001     # 0xA001 is the polynomial 0x8005, bit-reversed
            else:
                crc >>= 1
    return crc

print(hex(crc16_modbus(b"123456789")))          # the standard check value

request = bytes([0x01, 0x03, 0x00, 0x00, 0x00, 0x0A])   # slave 1: read 10 holding registers from 0
crc = crc16_modbus(request)
frame = request + bytes([crc & 0xFF, crc >> 8])          # CRC goes low byte first
print(frame.hex(" "))
print("a frame with its CRC appended checks to", crc16_modbus(frame))
```

`0x4b37` for the ASCII string `123456789` is the published check value for CRC-16/MODBUS: test any CRC implementation against its check value before trusting it. The last line shows a useful property: running the CRC over a frame **including** its own CRC gives 0, which is how receivers check it in one pass.

### Exceptions

If a server can't do what was asked, it doesn't stay silent: it replies with the function code plus 0x80, and an **exception code**:

| Code | Meaning | Usually |
| --- | --- | --- |
| 01 | Illegal function | the device doesn't support that function |
| 02 | Illegal data address | the register doesn't exist on this model |
| 03 | Illegal data value | a write value out of range, or too many registers requested |
| 04 | Server device failure | the device's own fault |

So `01 83 02` plus a CRC means "server 1, function 3 failed: illegal data address". A client must tell three outcomes apart, because they need different reactions: **an exception** (the device is alive; your request is wrong, don't retry it), **no reply** (the device is off, disconnected or too slow: retry, then report it offline), and **a corrupt reply** (noise: retry).

### Registers aren't values

A register is 16 bits. A meter's energy total needs 32, so it spans two registers, and Modbus says nothing about which comes first. Some vendors put the high word first, others the low word, and some store IEEE floats. The register map in each device's manual is the only authority, and mixing two vendors on one bus is the classic source of readings that are wrong by a factor of 65,536. Register numbering adds one more trap: manuals often list "40001" for the first holding register, which is address 0 on the wire.

### Timing

RTU frames have no start or end marker. A receiver knows a frame has ended when the line has been **silent for 3.5 character times**. A character is 11 bits on the wire (start, 8 data, parity or a second stop bit, stop), and above 19,200 baud the specification fixes the gap at 1.75 ms. That timing also limits how fast you can poll:

```python
def char_time_us(baud, bits_per_char=11):
    return bits_per_char * 1_000_000 / baud

for baud in (9600, 19200, 115200):
    char = char_time_us(baud)
    gap = 3.5 * char if baud <= 19200 else 1750         # the spec fixes it above 19200 baud
    request = 8 * char                                  # an 8-byte read request
    response = (5 + 2 * 10) * char                      # reply with 10 registers
    print(f"{baud:>6} baud: a character {char:6.1f} µs, frame gap {gap:6.0f} µs, "
          f"one 10-register poll {(request + response + 2 * gap) / 1000:5.1f} ms")
```

At 9600 baud, a common default for meters, polling twelve devices takes over half a second even if every one answers at once, and real devices take a few milliseconds more to respond. That's why a client sets a **response timeout** (typically a few hundred milliseconds) and why polling schedules are planned, not improvised.

## CAN

**CAN** was designed by Bosch in the 1980s for cars, to replace bundles of point-to-point wires with one shared bus. It solves a harder problem than Modbus: there is **no client**. Any node can send at any time, so two nodes will often start at the same moment, and the bus must decide who goes first without losing time or corrupting anything.

### Dominant and recessive

CAN's differential pair (CAN_H and CAN_L) has two states. **Dominant** (a 0) is actively driven. **Recessive** (a 1) is the idle state that nobody drives. If any node sends dominant, the bus is dominant: a wired-AND, like an I2C line pulled low. Every node reads the bus while it sends.

### The frame

A classical CAN data frame carries an **identifier** and 0 to 8 data bytes:

```text
 SOF | identifier (11 bits) | RTR | IDE | r0 | DLC (4 bits) | data (0-8 bytes) | CRC (15 bits) | ACK | EOF
```

- The **identifier** says what the message **is** ("wheel speeds", "battery status"), not who it's for. Every node receives every frame and keeps the identifiers it cares about, usually with hardware filters. Extended frames use 29-bit identifiers (J1939 in trucks and tractors uses them).
- **DLC** is the number of data bytes.
- A 15-bit **CRC** protects the frame, and every receiver that got it intact drives the **ACK** bit dominant. A sender that sees no ACK knows nobody received it.
- After five identical bits in a row, the sender inserts one opposite **stuff bit**, so the receivers' clocks always have edges to resynchronise on. Receivers remove them.

**CAN FD** (flexible data rate) is the newer version: up to 64 data bytes, with the data part sent at a higher bit rate. Its frames are longer and its identifiers and arbitration work the same way.

### Arbitration: the identifier is the priority

When several nodes start a frame at once, each sends its identifier bit by bit, most significant first, and reads the bus at the same time. A node that sends recessive (1) but reads dominant (0) knows someone with a more important message is talking: it stops immediately and becomes a receiver. The winner never notices anything happened, so no time is lost:

```python
nodes = {"brake controller": 0x0A0, "cruise control": 0x0B4, "battery manager": 0x3C2}

def bits(identifier):
    return [(identifier >> (10 - i)) & 1 for i in range(11)]   # 11 bits, most significant first

still_sending = dict(nodes)
for position in range(11):
    sent = {name: bits(i)[position] for name, i in still_sending.items()}
    bus = min(sent.values())                       # wired-AND: any 0 (dominant) wins the wire
    for name, bit in sent.items():
        if bit == 1 and bus == 0:                  # sent recessive, saw dominant: lost
            print(f"bit {position:>2}: {name} sent 1, read 0, stops and becomes a receiver")
            del still_sending[name]
print("wins arbitration:", *still_sending)
```

The **lowest identifier always wins**. Assigning identifiers is therefore assigning priorities, and it's a design decision: brake and steering messages get low identifiers, the dashboard's fuel level a high one. A consequence worth remembering: two nodes must **never** send the same identifier with different data, because arbitration can't separate them, and the clash shows up as errors.

### Errors, error counters and bus-off

Every node checks every frame (bit errors, stuff errors, CRC errors, form errors, missing ACK), and a node that detects an error destroys the frame for everyone by sending an **error frame**: six dominant bits in a row, which breaks the stuffing rule so everyone notices. The sender then retries automatically. One faulty node must not be able to jam the bus forever, so each node keeps two counters:

- **TEC**, the transmit error counter: +8 for each error while sending, −1 for each successful frame.
- **REC**, the receive error counter: +1 (sometimes +8) for each receive error, −1 for each good frame.

A node starts **error active**. Once a counter reaches 128 it becomes **error passive**: it may still talk, but its error frames are recessive and can't destroy other nodes' frames. When TEC exceeds 255, it goes **bus off** and disconnects itself:

```python
tec = 0                    # transmit error counter
state = "error active"
for attempt in range(1, 40):
    tec += 8               # each failed transmission: +8 (each success would subtract 1)
    new_state = "bus off" if tec > 255 else "error passive" if tec >= 128 else "error active"
    if new_state != state:
        print(f"after {attempt} failed frames, TEC = {tec}: {new_state}")
        state = new_state
    if state == "bus off":
        break
```

A node with a broken transceiver takes itself off the bus after 32 failed frames, while the brakes and steering carry on. Bus-off isn't permanent: after the bus has been idle for 128 × 11 recessive bits the controller may rejoin. Whether the firmware should let it rejoin automatically, and how many times, is a safety decision; in a car it's specified per message.

### Signals: what's in the bytes

Eight bytes don't mean anything on their own. A vehicle's **DBC file** (a text format from Vector, the de facto standard) describes every message: for each **signal**, its start bit, length, byte order, whether it's signed, and a **factor** and **offset** that turn the raw integer into a physical value. For example, the battery manager's status message:

| Signal | Start bit | Length | Signed | Factor | Offset | Unit |
| --- | --- | --- | --- | --- | --- | --- |
| PackVoltage | 0 | 16 | no | 0.1 | 0 | V |
| PackCurrent | 16 | 16 | yes | 0.1 | 0 | A |
| StateOfCharge | 32 | 8 | no | 0.5 | 0 | % |
| MaxCellTemp | 40 | 8 | no | 1 | −40 | °C |

physical value = raw × factor + offset:

```python
frame = bytes.fromhex("8c 0e 38 ff a5 3b 00 00")      # ID 0x3C2 from the battery manager

pack_v = int.from_bytes(frame[0:2], "little") * 0.1                  # unsigned, 0.1 V per bit
current_a = int.from_bytes(frame[2:4], "little", signed=True) * 0.1  # signed, 0.1 A per bit
soc_pct = frame[4] * 0.5                                             # 0.5 % per bit
temp_c = frame[5] - 40                                               # offset -40 °C
print(f"{pack_v:.1f} V, {current_a:.1f} A, {soc_pct:.1f} %, {temp_c} °C")
```

This table uses **Intel** (little-endian) byte order. DBC files also have **Motorola** (big-endian) signals, whose bits are numbered differently, and getting the two confused is the CAN equivalent of the Modbus word-order trap. Tools such as Vector's CANalyzer, the open-source SavvyCAN, or Python's `cantools` read DBC files and decode for you; your firmware still needs to get it right.

### A CAN driver in Rust

The RP2040 has no CAN controller. Boards add one, usually an MCP2515 on SPI, or use `can2040`, a software CAN controller that runs on the RP2040's PIO. Chips designed for vehicles and machines (most STM32s, NXP's S32K, the ESP32's TWAI) have one built in. In Rust, the `embedded-can` crate (0.4) defines portable traits, so application code can be written once:

```rust static
use embedded_can::{blocking::Can, Frame, StandardId};

/// Sends the battery manager's status, as in the DBC table above,
/// on any CAN controller whose driver implements embedded-can.
fn send_status<C: Can>(can: &mut C, pack_dv: u16, current_da: i16, soc_half_pct: u8, temp_c: i16)
    -> Result<(), C::Error>
{
    let mut data = [0u8; 8];
    data[0..2].copy_from_slice(&pack_dv.to_le_bytes());       // 0.1 V per bit
    data[2..4].copy_from_slice(&current_da.to_le_bytes());    // 0.1 A per bit, signed
    data[4] = soc_half_pct;                                   // 0.5 % per bit
    data[5] = (temp_c + 40).clamp(0, 255) as u8;              // offset -40 °C
    let id = StandardId::new(0x3C2).unwrap();
    let frame = C::Frame::new(id, &data).unwrap();
    can.transmit(&frame)
}
```

This needs a controller driver for your hardware (it can't run on the Rust Playground). Notice the shape: the encoding is plain byte arithmetic that you can unit test on a laptop, and the hardware is behind a trait, as in [Registers, HALs and portable drivers](/learn/embedded-systems/registers-hals-and-drivers).

## Worked case: the pumping station

Back at the pumping station, a new controller has been installed and two of the eight energy meters report nonsense: one reads 98,304,000 kWh where its predecessor showed about 1500, and the other flips between sensible values and a CRC error a few times an hour. The engineer works through it.

**The nonsense value.** 98,304,000 is exactly 1500 × 65,536. A reading that's a familiar number times $2^{16}$ means the two 16-bit halves of a 32-bit value were combined the wrong way round, not that the meter is broken. The new meter is from a different vendor, whose register map stores the low word first; the controller's driver assumed high word first. The fix is a per-model register map in the controller's configuration, not a code change for each meter.

**The intermittent CRC errors.** A multimeter between A and B, power off, reads 120 Ω: only one terminator. The cable was extended last year to reach the new meter, and the terminator stayed at the old end. With the second terminator fitted at the new physical end, the bus reads 60 Ω and the CRC errors stop. The controller's error counters, which logged every CRC failure per device, are what pointed at the far end of the cable in the first place.

**The polling budget.** Twelve devices at 9600 baud take more than half a second a round, and the control room wanted one-second data. The engineer raises the bus to 19,200 baud (every device supports it) and reads each meter's registers in one block request instead of four small ones, so each poll pays the frame overhead once.

## Common mistakes

- **Terminators at every node**, or only at one end. Measure: about 60 Ω between the signal wires with the power off.
- **No common reference.** RS-485 and CAN transceivers tolerate some ground difference, not unlimited; long runs between buildings need isolated transceivers.
- **Switching the RS-485 driver off before the last byte has left.** The far end sees the last byte (often half of the CRC) corrupted.
- **Treating an exception reply as "no answer" and retrying it.** The device told you your request is wrong; retrying won't change that.
- **Assuming word order, byte order or register numbering** instead of reading the device's register map.
- **Reusing a CAN identifier** for a new message, or giving a chatty, unimportant message a low identifier that starves everything else.
- **Ignoring bus-off.** A controller that silently stops sending after bus-off looks, from the outside, like a dead node.

## How it's done at work

In industry, a Modbus integration starts from the device's register map, which goes into configuration rather than code. Engineers check a new device with a PC tool (a USB to RS-485 adapter and a Modbus client program) before writing firmware, and keep per-device counters of timeouts, exceptions and CRC errors.

In vehicles, the **DBC file is the contract** between teams: messages, identifiers, signals and send rates are decided centrally, and code is often generated from it. Teams test with a CAN interface on a laptop (from Vector, Kvaser, PEAK or cheap open-source adapters with Linux's SocketCAN), replay recorded bus traffic against new firmware, and inject faults. Higher-level protocols sit on top of CAN: J1939 in trucks and agricultural machines, CANopen in industrial machines and medical devices, UDS for diagnostics and firmware updates in cars. Safety-relevant messages carry an alive counter and their own checksum on top of CAN's CRC, so a frozen or repeated message is detected (an "end-to-end protection" layer in AUTOSAR terms).

Reviewers check: is every CRC and length verified before data is used, is every wait bounded by a timeout, is each failure counted per device, and does the code decode exactly what the register map or DBC file says, including signedness and byte order?

## Practice

:::exercise emb-modbus-crc CRC-16 and frame timing
Write:

- `crc16_modbus(data)`: the Modbus CRC of a `bytes` object: start at `0xFFFF`; for each byte, XOR it into the low byte of the CRC, then 8 times: if the lowest bit is 1, shift right by one and XOR with `0xA001`, otherwise just shift right.
- `add_crc(frame)`: the frame with its CRC appended, **low byte first**.
- `crc_ok(frame)`: `True` if a received frame (CRC included) is intact. Frames shorter than 4 bytes are never intact.
- `silent_interval_us(baud)`: the gap that ends an RTU frame: 3.5 character times of 11 bits each, or exactly 1750 µs above 19,200 baud.

@@starter
def crc16_modbus(data):
    pass

def add_crc(frame):
    pass

def crc_ok(frame):
    pass

def silent_interval_us(baud):
    pass

@@solution
def crc16_modbus(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc

def add_crc(frame):
    crc = crc16_modbus(frame)
    return bytes(frame) + bytes([crc & 0xFF, crc >> 8])

def crc_ok(frame):
    return len(frame) >= 4 and crc16_modbus(frame) == 0

def silent_interval_us(baud):
    if baud > 19200:
        return 1750
    return 3.5 * 11 * 1_000_000 / baud

@@tests
def test_check_value():
    """The published check value: CRC-16/MODBUS of b'123456789' is 0x4B37"""
    assert crc16_modbus(b"123456789") == 0x4B37

def test_empty():
    """The CRC of nothing is the starting value"""
    assert crc16_modbus(b"") == 0xFFFF

def test_known_frame():
    """Read 10 registers from server 1: the CRC bytes are C5 CD"""
    assert add_crc(bytes.fromhex("01 03 00 00 00 0A")) == bytes.fromhex("01 03 00 00 00 0A C5 CD")

def test_check():
    """A frame checks only if nothing changed"""
    frame = add_crc(bytes.fromhex("11 06 00 01 00 03"))
    assert crc_ok(frame)
    damaged = bytearray(frame)
    damaged[3] ^= 0x04
    assert not crc_ok(bytes(damaged))
    assert not crc_ok(frame[:-1])
    assert not crc_ok(b"\x01\x03")

def test_gap():
    """3.5 characters below 19,200 baud, 1750 µs above"""
    assert abs(silent_interval_us(9600) - 4010.4167) < 0.01
    assert abs(silent_interval_us(19200) - 2005.2083) < 0.01
    assert silent_interval_us(38400) == 1750

@@hint
Python's `>>` and `^` work exactly as in the description. Check your function against `0x4B37` before anything else.

@@hint
Appending: `bytes([crc & 0xFF, crc >> 8])`. Checking: the CRC over the whole frame, CRC included, is 0 when it's intact.
:::

:::exercise emb-modbus-read Read registers from a meter
Write a Modbus client's two halves for function 0x03 (Read Holding Registers):

- `read_request(server, start, count)`: the request frame `[server, 0x03, start (2 bytes, big-endian), count (2 bytes, big-endian)]` plus its CRC (low byte first). Raise `ValueError` unless `1 <= server <= 247` and `1 <= count <= 125`.
- `parse_read_response(frame, server, count)`: check the reply and return the `count` register values as a list of ints. In this order:
  1. a bad CRC (or a frame under 5 bytes), a different server address, or a function that's neither `0x03` nor `0x83`: raise `ValueError`;
  2. function `0x83`: raise `ModbusException` (in the starter) with `.code` set to the exception code (the byte after the function);
  3. a byte count that isn't `2 * count`, or a frame whose length doesn't match it: raise `ValueError`.

A CRC function is in the starter.

@@starter
def crc16_modbus(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc

class ModbusException(Exception):
    def __init__(self, code):
        super().__init__(f"Modbus exception {code}")
        self.code = code

def read_request(server, start, count):
    pass

def parse_read_response(frame, server, count):
    pass

@@solution
def crc16_modbus(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc

class ModbusException(Exception):
    def __init__(self, code):
        super().__init__(f"Modbus exception {code}")
        self.code = code

def read_request(server, start, count):
    if not 1 <= server <= 247 or not 1 <= count <= 125:
        raise ValueError("server must be 1-247 and count 1-125")
    body = bytes([server, 0x03]) + start.to_bytes(2, "big") + count.to_bytes(2, "big")
    crc = crc16_modbus(body)
    return body + bytes([crc & 0xFF, crc >> 8])

def parse_read_response(frame, server, count):
    if len(frame) < 5 or crc16_modbus(frame) != 0:
        raise ValueError("bad CRC")
    if frame[0] != server:
        raise ValueError("reply from the wrong server")
    if frame[1] == 0x83:
        raise ModbusException(frame[2])
    if frame[1] != 0x03:
        raise ValueError("unexpected function")
    if frame[2] != 2 * count or len(frame) != 3 + frame[2] + 2:
        raise ValueError("wrong length")
    data = frame[3:-2]
    return [int.from_bytes(data[i:i + 2], "big") for i in range(0, len(data), 2)]

@@tests
import pytest

def framed(hex_body):
    body = bytes.fromhex(hex_body)
    crc = crc16_modbus(body)
    return body + bytes([crc & 0xFF, crc >> 8])

def test_request():
    """The classic request: server 1, 10 registers from 0"""
    assert read_request(1, 0, 10) == bytes.fromhex("01 03 00 00 00 0A C5 CD")
    assert read_request(17, 0x006B, 3)[:6] == bytes.fromhex("11 03 00 6B 00 03")

def test_request_limits():
    """Rejects addresses and counts the protocol doesn't allow"""
    for args in [(0, 0, 1), (248, 0, 1), (1, 0, 0), (1, 0, 126)]:
        with pytest.raises(ValueError):
            read_request(*args)

def test_response():
    """Decodes big-endian registers"""
    reply = framed("11 03 06 AE 41 56 52 43 40")
    assert parse_read_response(reply, 17, 3) == [0xAE41, 0x5652, 0x4340]

def test_exception():
    """An exception reply raises ModbusException with its code"""
    with pytest.raises(ModbusException) as info:
        parse_read_response(framed("01 83 02"), 1, 10)
    assert info.value.code == 2

def test_corrupt():
    """A damaged reply is a ValueError, even if it looks like an exception"""
    bad = bytearray(framed("01 83 02"))
    bad[2] = 0x03
    with pytest.raises(ValueError):
        parse_read_response(bytes(bad), 1, 10)

def test_wrong_server_and_length():
    """Replies from another server, or with the wrong number of registers, are rejected"""
    with pytest.raises(ValueError):
        parse_read_response(framed("02 03 02 00 01"), 1, 1)
    with pytest.raises(ValueError):
        parse_read_response(framed("01 03 02 00 01"), 1, 2)
    with pytest.raises(ValueError):
        parse_read_response(framed("01 03 04 00 01"), 1, 2)
    with pytest.raises(ValueError):
        parse_read_response(b"\x01\x03", 1, 1)

@@hint
`start.to_bytes(2, "big")` gives the two big-endian bytes. Check the CRC first: a corrupted frame's other bytes can't be trusted, not even its function code.

@@hint
The registers are the bytes between the byte count and the CRC, `frame[3:-2]`, two at a time: `int.from_bytes(data[i:i + 2], "big")`.
:::

:::exercise emb-can-arbitration Simulate CAN arbitration
Write `arbitrate(identifiers)` for nodes that all start a frame at the same moment. Each sends its 11-bit identifier, most significant bit first (bit position 0 is the identifier's bit 10). At each position the bus carries the AND of the bits still being sent (0 is dominant). A node that sent 1 and sees 0 drops out at that position.

Return `(winner, lost_at)`, where `lost_at` maps each losing identifier to the bit position where it dropped out. Raise `ValueError` if the list is empty, if any identifier is outside `0..=0x7FF`, or if two nodes send the same identifier (arbitration can't separate them).

@@starter
def arbitrate(identifiers):
    pass

@@solution
def arbitrate(identifiers):
    if not identifiers:
        raise ValueError("no nodes")
    if any(not 0 <= i <= 0x7FF for i in identifiers):
        raise ValueError("identifiers are 11 bits")
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("two nodes sent the same identifier")
    sending = list(identifiers)
    lost_at = {}
    for position in range(11):
        shift = 10 - position
        bus = min((i >> shift) & 1 for i in sending)
        for i in list(sending):
            if (i >> shift) & 1 and not bus:
                sending.remove(i)
                lost_at[i] = position
    return sending[0], lost_at

@@tests
import pytest

def test_lowest_wins():
    """The lowest identifier wins"""
    winner, lost = arbitrate([0x3C2, 0x0A0, 0x0B4])
    assert winner == 0x0A0

def test_where_they_lost():
    """Each loser drops out at its first 1 where the winner has 0"""
    winner, lost = arbitrate([0x3C2, 0x0A0, 0x0B4])
    assert lost == {0x3C2: 1, 0x0B4: 6}

def test_close_identifiers():
    """Identifiers differing only in the last bit are decided at position 10"""
    assert arbitrate([0x101, 0x100]) == (0x100, {0x101: 10})

def test_single_node():
    """One node always wins, losing nothing"""
    assert arbitrate([0x7FF]) == (0x7FF, {})

def test_many():
    """Works for any number of nodes"""
    ids = [0x700, 0x123, 0x124, 0x7FF, 0x000]
    winner, lost = arbitrate(ids)
    assert winner == 0x000 and set(lost) == set(ids) - {0x000}

def test_invalid():
    """Empty lists, duplicates and out-of-range identifiers are errors"""
    for bad in ([], [0x100, 0x100], [0x800], [-1]):
        with pytest.raises(ValueError):
            arbitrate(bad)

@@hint
Bit `position` of identifier `i`, counting from the most significant, is `(i >> (10 - position)) & 1`. The bus is the minimum of the bits still being sent.
:::

:::exercise emb-can-signals Decode the battery manager
An electric bus's battery manager sends ID `0x3C2` every 100 ms with the signals in the lesson's DBC table (Intel byte order). Write:

- `extract(data, start_bit, length, signed=False, factor=1.0, offset=0.0)`: read an Intel (little-endian) signal: treat the 8 data bytes as one little-endian integer, take `length` bits starting at bit `start_bit` (bit 0 is the lowest bit of byte 0), apply two's complement if `signed`, and return `raw * factor + offset`.
- `decode_bms(data)`: a dict with keys `"pack_v"`, `"current_a"`, `"soc_pct"` and `"max_cell_temp_c"`, each rounded to 1 decimal place. Following a common convention, a raw value with **every bit set** (`0xFFFF` for 16 bits, `0xFF` for 8) means "not available" and decodes to `None` instead of a number. Raise `ValueError` unless `data` is exactly 8 bytes.

@@starter
def extract(data, start_bit, length, signed=False, factor=1.0, offset=0.0):
    pass

def decode_bms(data):
    pass

@@solution
def raw_bits(data, start_bit, length):
    whole = int.from_bytes(data, "little")
    return (whole >> start_bit) & ((1 << length) - 1)

def extract(data, start_bit, length, signed=False, factor=1.0, offset=0.0):
    raw = raw_bits(data, start_bit, length)
    if signed and raw & (1 << (length - 1)):
        raw -= 1 << length
    return raw * factor + offset

def decode_bms(data):
    if len(data) != 8:
        raise ValueError("a classical CAN frame here has 8 data bytes")
    signals = {
        "pack_v": (0, 16, False, 0.1, 0),
        "current_a": (16, 16, True, 0.1, 0),
        "soc_pct": (32, 8, False, 0.5, 0),
        "max_cell_temp_c": (40, 8, False, 1, -40),
    }
    result = {}
    for name, (start, length, signed, factor, offset) in signals.items():
        if raw_bits(data, start, length) == (1 << length) - 1:
            result[name] = None
        else:
            result[name] = round(extract(data, start, length, signed, factor, offset), 1)
    return result

@@tests
import pytest

def test_extract_unsigned():
    """Reads a little-endian field"""
    data = bytes.fromhex("8c 0e 00 00 00 00 00 00")
    assert abs(extract(data, 0, 16, factor=0.1) - 372.4) < 1e-9

def test_extract_bits():
    """Fields need not start on a byte boundary"""
    data = bytes([0b1011_0100, 0, 0, 0, 0, 0, 0, 0])
    assert extract(data, 2, 3) == 0b101
    assert extract(data, 4, 4) == 0b1011

def test_extract_signed():
    """Signed fields use two's complement"""
    data = bytes.fromhex("00 00 38 ff 00 00 00 00")
    assert abs(extract(data, 16, 16, signed=True, factor=0.1) - (-20.0)) < 1e-9
    assert extract(data, 16, 16) == 0xFF38

def test_decode():
    """The lesson's example frame"""
    assert decode_bms(bytes.fromhex("8c 0e 38 ff a5 3b 00 00")) == {
        "pack_v": 372.4, "current_a": -20.0, "soc_pct": 82.5, "max_cell_temp_c": 19}

def test_charging():
    """Positive current while charging, and a cold pack"""
    assert decode_bms(bytes.fromhex("10 0e 2c 01 c8 1e 00 00")) == {
        "pack_v": 360.0, "current_a": 30.0, "soc_pct": 100.0, "max_cell_temp_c": -10}

def test_not_available():
    """All bits set means 'not available'"""
    result = decode_bms(bytes.fromhex("ff ff 00 00 ff 3b 00 00"))
    assert result["pack_v"] is None and result["soc_pct"] is None
    assert result["current_a"] == 0.0 and result["max_cell_temp_c"] == 19

def test_length():
    """Only 8-byte frames"""
    with pytest.raises(ValueError):
        decode_bms(bytes(7))

@@hint
`int.from_bytes(data, "little")` turns the frame into one integer whose bit 0 is bit 0 of byte 0. Then `(whole >> start_bit) & ((1 << length) - 1)` is the raw field.

@@hint
Check for "not available" on the **raw** bits, before applying the sign, factor and offset: a signed 16-bit field of all ones would otherwise decode as −0.1.
:::

:::quiz emb-fieldbus-quiz Check your judgement
? An RS-485 bus measures 120 Ω between A and B with the power off. What does that tell you?
- [ ] It's correctly terminated
- [x] Only one of the two terminators is fitted
- [ ] There are too many terminators
> Two 120 Ω terminators in parallel read 60 Ω. A missing one causes reflections, and errors that get worse with cable length and speed.

? A Modbus meter replies `01 83 02` with a valid CRC. What should the client do?
- [ ] Retry three times, then mark the meter offline
- [x] Treat it as a configuration error: the register address doesn't exist on this meter. Don't retry
- [ ] Ignore it and use the last value
> An exception proves the device is alive and understood you. Retrying a wrong request just repeats the error.

? A new node is added to a car's CAN bus sending a 10 ms diagnostic message with identifier 0x010. What's the risk?
- [ ] None: identifiers are only names
- [x] It outranks almost every other message in arbitration and can delay safety-relevant messages
- [ ] It will be rejected by the other nodes
> On CAN the identifier is the priority. Low identifiers are a scarce resource, assigned centrally.

? A CAN node's transceiver fails so none of its frames get through. What happens to the rest of the bus?
- [ ] The bus is jammed until the node is unplugged
- [x] Its transmit error counter climbs by 8 per failure; it goes error passive, then bus off, and the others carry on
- [ ] The other nodes go bus off too
> Fault confinement is built into every CAN controller, so one faulty node removes itself.

? Two energy meters from different vendors report the same energy as 1500 and 98,304,000 kWh. What's the likely cause?
- [ ] One meter is faulty
- [x] The 32-bit value spans two registers and the two vendors use different word orders
- [ ] A CRC error
> 98,304,000 is 1500 × 65,536: the words are swapped. Follow each device's register map.
:::

## What's next

These buses carry measurements, and often commands. [Motors and PID control](/learn/embedded-systems/motors-and-pid-control) closes the loop: driving a motor or a heater, and using measurements to hold a speed or a temperature steady.
