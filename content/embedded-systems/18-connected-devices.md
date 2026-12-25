---
title: Connected devices
summary: Getting data off a device and commands onto it. Choosing a radio, Wi-Fi on the Pico W, MQTT topics, QoS, retained messages, last will and keep-alive down to the bytes, reconnecting with backoff and jitter, storing readings while offline, Bluetooth Low Energy basics, provisioning, TLS on microcontrollers, power versus connectivity, and fleet telemetry.
minutes: 90
kind: lesson
language: rust
---

A horticultural grower has six glasshouses of tomatoes, each with a dozen battery-powered sensors measuring temperature, humidity and CO₂. The readings go to a dashboard and to the climate computer that opens vents and runs heaters. The first version posts each reading to a web server over Wi-Fi. It works in the office. In the glasshouses, the Wi-Fi drops whenever the irrigation pumps start; sensors that lose their connection keep retrying flat out and flatten their batteries in a week; after a router reboot, all seventy reconnect in the same second and the server falls over; readings taken while offline are simply lost; and nobody can tell a dead sensor from a quiet one.

None of that is about the radio. It's about the protocol on top, and about designing firmware that expects the network to fail. This lesson covers the radio choices briefly, then **MQTT**, the protocol most IoT devices use, down to the bytes; reconnecting without stampeding; storing readings while offline; Bluetooth Low Energy; getting credentials onto a device; TLS on a small chip; power; and the telemetry that tells you how a fleet is doing. The Rust here runs on your laptop (packet encoding, backoff and buffering are pure logic); radio code needs a board and is shown as static code.

## Choosing a radio

| | Range | Data rate | Power | Needs |
| --- | --- | --- | --- | --- |
| **Wi-Fi** | a building | high | high while connected | an access point and its password |
| **Bluetooth Low Energy** | a room | low to moderate | low | a phone or gateway nearby |
| **LoRa / LoRaWAN** | kilometres | very low (bytes per minute) | very low | a gateway; strict airtime limits |
| **Cellular (LTE-M, NB-IoT)** | national | low to moderate | moderate, with deep-sleep modes | a SIM and a data plan |
| **Thread / Zigbee** | a building, as a mesh | low | low | a border router or hub |

The glasshouses have Wi-Fi already, and sensors close to mains power could use it; the battery sensors at the far end might be better on LoRa or BLE to a gateway. Most products pick by **where the device is, how much data it sends, and what the customer already has**, then live with the trade-offs.

## Wi-Fi on the Pico W

The Pico W and Pico 2 W add an Infineon CYW43439 radio chip, connected to the microcontroller over SPI. It provides 2.4 GHz 802.11n Wi-Fi (including a soft access point mode for up to four clients) and Bluetooth 5.2, with Bluetooth Low Energy. The chip runs its own firmware; the microcontroller drives it through a driver (`cyw43` in C and in Rust).

In MicroPython, connecting is a few lines:

```python static
import network
import time

wlan = network.WLAN(network.WLAN.IF_STA)      # station mode: join an existing network
wlan.active(True)
wlan.config(pm=network.WLAN.PM_POWERSAVE)     # let the radio doze between beacons
wlan.connect(ssid, password)                  # from provisioning, never written into the code
for _ in range(150):                          # give up after 15 s, and say why
    if wlan.isconnected():
        break
    time.sleep_ms(100)
else:
    raise OSError(f"Wi-Fi failed, status {wlan.status()}")
```

In Rust, Embassy's `cyw43` and `embassy-net` crates do the same with async tasks: one task runs the radio driver, another the network stack, and your tasks open TCP sockets. The Embassy repository's `examples/rp/src/bin/wifi_*.rs` are the place to start, and they change between releases, so copy the ones that match your versions.

## MQTT: publish and subscribe

Sending readings straight to a web server makes every device depend on that server's address and availability, and makes commands to the device awkward. **MQTT** puts a **broker** in the middle (Mosquitto, EMQX, HiveMQ, or a cloud IoT service). Devices keep one long-lived TCP connection to it, **publish** messages to **topics**, and **subscribe** to topics they want. Dashboards, databases and the climate computer subscribe to what they need. Nobody needs to know who else exists.

**Topics** are strings with levels separated by `/`. Design them like a file system, from general to specific:

```text
farm/gh3/sensor-07/climate        readings
farm/gh3/sensor-07/status         "online" or "offline" (retained)
farm/gh3/sensor-07/cmd/interval   commands to this sensor
farm/gh3/vent-2/cmd/position
```

Subscribers can use wildcards: `+` matches exactly one level (`farm/+/+/climate` is every sensor's readings) and `#` matches any number of levels at the end (`farm/gh3/#` is everything in glasshouse 3). Publishers can't use wildcards.

### Quality of service

Each message is published with a **QoS** level, which governs delivery between one client and the broker (the broker delivers to each subscriber at no more than the QoS that subscriber asked for):

- **QoS 0, at most once**: sent and forgotten. Fine for a reading that will be replaced in a few seconds anyway.
- **QoS 1, at least once**: the message carries a 16-bit **packet identifier** and is resent until the receiver replies with a `PUBACK`. It can arrive **twice** (if the acknowledgement is lost), so receivers must tolerate duplicates. A sequence number in every reading lets the server discard repeats.
- **QoS 2, exactly once**: a four-step handshake. Costly, and less common on small devices; MicroPython's `umqtt.simple`, for example, doesn't support it.

QoS 1 with idempotent handling (sequence numbers or timestamps) is the usual choice for telemetry.

### Retained messages, last will and keep-alive

Three features make device status trustworthy:

- A **retained** message is stored by the broker as the latest value on its topic and sent immediately to anyone who subscribes later. A dashboard that starts up sees each sensor's last status at once, instead of waiting for the next change. Publishing an empty retained message clears it.
- The **last will** is a message the device gives the broker when it connects. If the connection ends without a proper `DISCONNECT` (power lost, network down, crash), the broker publishes it. The standard pattern: the will is `offline`, retained, on the status topic; right after connecting, the device publishes `online`, retained, on the same topic. The status topic is then always true.
- The **keep-alive** interval, in seconds, is the longest the client promises to go without sending anything. If it has nothing to send, it sends a `PINGREQ`. If the broker hears nothing for one and a half times the interval, it closes the connection, which also triggers the will. Choose it from how quickly you need to notice a dead device versus how much radio time the pings cost.

In MicroPython with `umqtt.simple`:

```python static
import machine
import ubinascii
from umqtt.simple import MQTTClient

device = "sensor-" + ubinascii.hexlify(machine.unique_id()).decode()   # unique per board
status = f"farm/gh3/{device}/status"

client = MQTTClient(device, broker_host, keepalive=60, ssl=tls_context)  # port 8883 when ssl is set
client.set_last_will(status, b"offline", retain=True, qos=1)
client.connect()
client.publish(status, b"online", retain=True, qos=1)
client.publish(f"farm/gh3/{device}/climate", payload, qos=1)             # waits for the PUBACK
```

`umqtt.simple` doesn't send keep-alive pings by itself: if your loop might go 60 seconds without publishing, call `client.ping()`. And because the broker disconnects an existing client when another connects with the **same client ID**, two boards with a copied ID kick each other off in an endless loop; derive it from the chip's unique ID.

### What's on the wire

MQTT is a small binary protocol, which is part of why it suits microcontrollers. Every packet starts with a **fixed header**: one byte for the packet type and flags, then the **remaining length**, encoded in 1 to 4 bytes with 7 bits per byte and the top bit meaning "another byte follows". Strings are a 2-byte big-endian length followed by UTF-8 bytes. Here are a `CONNECT` with a will and a QoS 1 `PUBLISH`, built by hand (MQTT 3.1.1, the version most small clients speak):

```rust
/// MQTT's variable-length "remaining length": 7 bits per byte, top bit = "more follows".
fn remaining_length(mut n: usize, out: &mut Vec<u8>) {
    loop {
        let mut byte = (n % 128) as u8;
        n /= 128;
        if n > 0 {
            byte |= 0x80;
        }
        out.push(byte);
        if n == 0 {
            break;
        }
    }
}

/// A string or binary field: 2-byte big-endian length, then the bytes.
fn field(out: &mut Vec<u8>, bytes: &[u8]) {
    out.extend((bytes.len() as u16).to_be_bytes());
    out.extend(bytes);
}

/// Wraps a variable header + payload in a fixed header.
fn packet(first_byte: u8, body: Vec<u8>) -> Vec<u8> {
    let mut p = vec![first_byte];
    remaining_length(body.len(), &mut p);
    p.extend(body);
    p
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02X}")).collect::<Vec<_>>().join(" ")
}

fn main() {
    // CONNECT (MQTT 3.1.1): clean session, keep alive 60 s, and a last will that the
    // broker publishes, retained, if this device vanishes without saying goodbye.
    let mut body = Vec::new();
    field(&mut body, b"MQTT"); // protocol name
    body.push(4); // protocol level 4 = 3.1.1
    let (clean, will, will_qos1, will_retain) = (0x02, 0x04, 0x08, 0x20);
    body.push(clean | will | will_qos1 | will_retain); // connect flags
    body.extend(60u16.to_be_bytes()); // keep alive, seconds
    field(&mut body, b"gh3-sensor-07"); // client id
    field(&mut body, b"farm/gh3/sensor-07/status"); // will topic
    field(&mut body, b"offline"); // will message
    let connect = packet(0x10, body);
    println!("CONNECT ({} bytes): {}", connect.len(), hex(&connect));

    // PUBLISH, QoS 1, not retained: topic, packet identifier, then the payload.
    let mut body = Vec::new();
    field(&mut body, b"farm/gh3/sensor-07/climate");
    body.extend(1u16.to_be_bytes()); // packet id (QoS 1 and 2 only)
    body.extend(br#"{"t":24.6,"rh":71,"seq":5012}"#);
    let qos1 = 1 << 1;
    let publish = packet(0x30 | qos1, body);
    println!("PUBLISH ({} bytes): {}", publish.len(), hex(&publish));

    let mut long = Vec::new();
    remaining_length(321, &mut long);
    println!("a remaining length of 321 is encoded as {}", hex(&long));
}
```

Read the `PUBLISH` against the specification: `32` is type 3 (PUBLISH) in the top four bits, with QoS 1 in bits 2-1; `3B` is the remaining length, 59; then the topic's length `00 1A` (26) and its bytes; the packet identifier `00 01`; and the payload, whose length isn't stated anywhere because it's whatever is left. The 321 example is the specification's own: `C1 02`. Knowing this layout is what lets you read a broker's logs, a Wireshark capture or a hex dump from a misbehaving device. MQTT 5 (2019) keeps the same framing and adds properties such as reason codes, message expiry and session expiry; brokers speak both.

## When the network goes away

Firmware for a connected device must treat **disconnected** as a normal state, not an error.

### Reconnect with backoff and jitter

Retrying immediately and forever drains the battery and hammers a broker that's struggling. The standard pattern is **exponential backoff**: wait 1 s after the first failure, then 2, 4, 8 and so on, up to a cap (a minute, say), and reset to the start after a successful connection. Backoff alone isn't enough for a fleet, because devices that lost the connection at the same moment retry at the same moments too. **Jitter** (a random part of the wait) spreads them out:

```rust
/// A tiny deterministic random number generator (xorshift), so the run is repeatable.
struct Rng(u64);
impl Rng {
    fn next_f64(&mut self) -> f64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 >> 11) as f64 / (1u64 << 53) as f64
    }
}

/// Exponential backoff: 1 s, 2 s, 4 s ... capped at 60 s.
fn backoff_ms(attempt: u32) -> f64 {
    (1000.0 * 2f64.powi(attempt as i32)).min(60_000.0)
}

fn main() {
    let devices = 2000;
    let mut rng = Rng(0x2545_F491_4F6C_DD1D);
    // The broker restarts at t = 0 and every device notices at once. When does
    // each device make its first three reconnection attempts?
    for jitter in [false, true] {
        let mut per_100ms = vec![0u32; 1000]; // attempts in each 100 ms window, over 100 s
        for _ in 0..devices {
            let mut t = 0.0;
            for attempt in 0..3 {
                let delay = backoff_ms(attempt);
                // "Full jitter": wait a random time between 0 and the backoff
                t += if jitter { delay * rng.next_f64() } else { delay };
                per_100ms[(t / 100.0) as usize] += 1;
            }
        }
        let peak = per_100ms.iter().max().unwrap();
        let busy = per_100ms.iter().filter(|&&n| n > 0).count();
        println!(
            "{}: busiest 100 ms has {peak} connection attempts; attempts spread over {busy} windows",
            if jitter { "with jitter   " } else { "without jitter" }
        );
    }
}
```

Without jitter, all 2,000 devices hit the broker in the same 100 ms, three times over, which is how a short outage becomes a long one. With jitter, the busiest window has 296. On a real device, seed the random number generator from something that differs per board (the chip's unique ID, or a hardware random number generator), or every board makes the same "random" choices.

### Store and forward

Readings taken while offline should be kept and sent later, in order. RAM (or a flash log) is finite, so decide in advance what happens when it fills: for telemetry, usually **drop the oldest** (recent data matters more) and **count** what was dropped, so the gap is visible on the dashboard. With QoS 1, remove a reading from the queue only when its `PUBACK` arrives: if the connection drops first, the reading is sent again after reconnecting, and the sequence number lets the server ignore it if it had arrived after all. You'll build this in the last exercise.

## Bluetooth Low Energy

BLE suits devices that talk to a phone or a nearby gateway, run on coin cells, and send little data: a wearable, a medical sensor, a tool tag. Its model is different from TCP/IP:

- A **peripheral** (the sensor) **advertises**: it broadcasts short packets every so often saying who it is. A **central** (the phone or gateway) scans, and may connect.
- Once connected, the peripheral is a **GATT server**. Its data is organised as **services** (groups) containing **characteristics** (values), each identified by a UUID. Standard ones have short 16-bit UUIDs: the Environmental Sensing service is `0x181A`, and its Temperature characteristic `0x2A6E` holds a signed 16-bit value in hundredths of a degree, little-endian.
- The central can **read** a characteristic, **write** it (for commands and configuration), or subscribe to **notifications**, so the peripheral sends new values when they change.
- Data travels in small packets: with the default ATT MTU of 23 bytes, a notification carries 20 bytes of value, so designs send compact binary, not JSON. Centrals and peripherals can negotiate a larger MTU.
- Power is governed by the **advertising interval** and, once connected, the **connection interval**: the longer they are, the less often the radio wakes, and the slower the response.

In MicroPython on a Pico W, the `aioble` library from micropython-lib makes a temperature peripheral a few lines (adapted from its example):

```python static
import aioble
import bluetooth
import struct

ENV_SENSING = bluetooth.UUID(0x181A)
TEMPERATURE = bluetooth.UUID(0x2A6E)

service = aioble.Service(ENV_SENSING)
temperature = aioble.Characteristic(service, TEMPERATURE, read=True, notify=True)
aioble.register_services(service)

def publish(celsius):
    # sint16 in hundredths of a degree, little-endian, as the standard characteristic says
    temperature.write(struct.pack("<h", int(celsius * 100)), send_update=True)

async def advertise_forever():
    while True:
        async with await aioble.advertise(250_000, name="gh3-07", services=[ENV_SENSING]) as connection:
            await connection.disconnected(timeout_ms=None)
```

## Provisioning: credentials and identity

A device leaves the factory knowing nothing about the customer's Wi-Fi, and must end up with a network password, a broker address, and an identity the broker trusts. Common ways in:

- **A temporary access point**: the device starts its own Wi-Fi network with a set-up page (the Pico W's soft AP mode), the installer joins it with a phone and types the details.
- **Bluetooth**: a phone app sends the details over BLE, as many smart-home products do.
- **A QR code** on the device or box carrying its ID and a one-time claim code that links it to the customer's account.
- **Factory provisioning**: a unique client certificate and key written into each device on the production line, with the matching record registered with the cloud service.

Whatever the route, store the result in a dedicated flash sector (or a secure element), never in the firmware image; give each device its own credentials, so one stolen device can be revoked alone; and provide a deliberate, physical way to reset to factory settings. [Bootloaders, updates and device security](/learn/embedded-systems/bootloaders-updates-and-device-security) covers keeping those secrets safe.

## TLS on a microcontroller

Plain MQTT on port 1883 sends passwords and data in the clear, so production devices use TLS (MQTT over TLS conventionally uses port 8883). On a microcontroller, TLS costs:

- **RAM.** A TLS record can carry up to 16 KB of data, and a client that hasn't negotiated smaller records must be able to receive a whole one, so buffers of 16 KB or more for receiving alone are common. Extensions that limit record size exist (`max_fragment_length`, and `record_size_limit` in TLS 1.3), but the server must support them. The Rust `embedded-tls` crate, for example, implements TLS 1.3 only and documents that frame buffers smaller than 16 KB may fail to parse some records.
- **Time and energy.** The handshake's public-key operations take a noticeable time on a Cortex-M0+ (the half-second-scale pause that opened [RTOS concepts](/learn/embedded-systems/rtos-concepts)). Keep connections open rather than reconnecting for every message, and use session resumption where the library supports it.
- **Trust.** The device must check the server's certificate against a root certificate it carries, and check the certificate's dates, which means it needs to know the **time** before connecting: get it with SNTP (MicroPython's `ntptime`) or from a real-time clock. Skipping verification "to get it working" makes TLS pointless.
- **Client identity.** Brokers commonly authenticate devices by a client certificate (mutual TLS) or a per-device token, which is where provisioning comes in.

MicroPython on the Pico W uses mbedTLS; C projects often use mbedTLS or wolfSSL; Rust has `embedded-tls` and bindings to C libraries.

## Power versus connectivity

For a battery device, the radio usually dominates the power budget, and the biggest cost is often not sending data but **joining the network**: association, DHCP, the TLS handshake. That shapes the design:

- **Batch.** Measure every minute, but send every 15 minutes, in one connection.
- **Stay connected or reconnect?** Keeping the connection open costs keep-alives and radio power-save wake-ups; reconnecting costs a full join and handshake each time. The answer depends on the numbers for your radio and network, so **measure** both with a current meter, then compute the average as in [Reliable firmware](/learn/embedded-systems/reliable-firmware).
- **Use the radio's power-saving modes** (the Pico W's `PM_POWERSAVE`), and switch the radio off entirely between batches when latency doesn't matter.
- **Pick the radio for the duty cycle**: a sensor that wakes every 15 minutes on two AA cells is a poor fit for Wi-Fi and a good one for LoRa or BLE.

## Fleet telemetry

With 70 sensors you can't walk round and look. Every device should report, alongside its data, its own health, on a schedule and after every boot:

- firmware version and hardware revision;
- uptime and the **reset cause** of the last boot (power on, watchdog, crash, update);
- signal strength (RSSI) and reconnection count;
- queue depth, readings dropped, and other overrun counters;
- battery voltage, and stack high-water marks or free memory;
- the update state (running a trial image, confirmed).

Send it on its own topic (`farm/gh3/sensor-07/health`), keep the payload versioned so the server can parse old and new firmware, and build dashboards and alerts on it: "devices silent for an hour", "watchdog resets per day by firmware version". That's the same observability discipline as for back-end services ([Observability](/learn/backend/observability) in Phase 8), and it's what lets a staged rollout be stopped before it reaches the whole fleet.

## Common mistakes

- **Treating disconnection as an error**: crashing, blocking forever in `connect()`, or losing the data.
- **Retrying flat out**, with no backoff, cap or jitter.
- **Hard-coded or shared credentials** and **duplicate client IDs**.
- **QoS 1 without duplicate handling** on the server.
- **No last will**, so a dead device looks exactly like a quiet one.
- **TLS without certificate verification**, or certificate checks that fail because the clock was never set.
- **JSON everywhere**, including over BLE, where 20-byte notifications make compact binary the better choice.
- **No health telemetry**, so problems are found by customers.

## How it's done at work

Teams standardise a topic scheme and payload schema per product (often with a version field and a schema registry on the server), use a managed or clustered broker with per-device credentials and access rules (a device may only publish under its own topic prefix), and build the connectivity layer of the firmware as a state machine tested on the host against a fake broker that drops connections, delays acknowledgements and refuses logins. Field trials include deliberately bad conditions: routers rebooting, a broker restart with the whole test fleet connected, a weak signal at the edge of range. Power is measured, not estimated, across a full reporting cycle. And the cloud side gets the same attention as the device: alerting on missing heartbeats, and dashboards of firmware versions and reset causes across the fleet.

## Practice

:::exercise emb-rs-mqtt-varint Encode and decode the remaining length
Write MQTT's remaining-length encoding:

- `encode_remaining_length(n: u32) -> Result<Vec<u8>, VarIntError>`: 7 bits per byte, least significant group first, top bit set on every byte except the last. Values above 268,435,455 (the most four bytes can hold) are `Err(VarIntError::TooLarge)`.
- `decode_remaining_length(bytes: &[u8]) -> Result<(u32, usize), VarIntError>`: the value and how many bytes it used. If the bytes run out while the top bit says more follow, `Err(VarIntError::Incomplete)` (wait for more data); if a fourth byte still has its top bit set, `Err(VarIntError::Malformed)` (close the connection).

@@starter
#[derive(Debug, PartialEq)]
pub enum VarIntError {
    TooLarge,
    Incomplete,
    Malformed,
}

pub fn encode_remaining_length(n: u32) -> Result<Vec<u8>, VarIntError> {
    todo!()
}

pub fn decode_remaining_length(bytes: &[u8]) -> Result<(u32, usize), VarIntError> {
    todo!()
}

@@solution
#[derive(Debug, PartialEq)]
pub enum VarIntError {
    TooLarge,
    Incomplete,
    Malformed,
}

pub fn encode_remaining_length(n: u32) -> Result<Vec<u8>, VarIntError> {
    if n > 268_435_455 {
        return Err(VarIntError::TooLarge);
    }
    let mut n = n;
    let mut out = Vec::new();
    loop {
        let mut byte = (n % 128) as u8;
        n /= 128;
        if n > 0 {
            byte |= 0x80;
        }
        out.push(byte);
        if n == 0 {
            return Ok(out);
        }
    }
}

pub fn decode_remaining_length(bytes: &[u8]) -> Result<(u32, usize), VarIntError> {
    let mut value = 0u32;
    for i in 0..4 {
        let byte = *bytes.get(i).ok_or(VarIntError::Incomplete)?;
        value |= ((byte & 0x7F) as u32) << (7 * i);
        if byte & 0x80 == 0 {
            return Ok((value, i + 1));
        }
    }
    Err(VarIntError::Malformed)
}

@@tests
/// The specification's examples
#[test]
fn spec_examples() {
    assert_eq!(encode_remaining_length(0), Ok(vec![0x00]));
    assert_eq!(encode_remaining_length(127), Ok(vec![0x7F]));
    assert_eq!(encode_remaining_length(128), Ok(vec![0x80, 0x01]));
    assert_eq!(encode_remaining_length(321), Ok(vec![0xC1, 0x02]));
    assert_eq!(encode_remaining_length(16_383), Ok(vec![0xFF, 0x7F]));
    assert_eq!(encode_remaining_length(2_097_152), Ok(vec![0x80, 0x80, 0x80, 0x01]));
    assert_eq!(encode_remaining_length(268_435_455), Ok(vec![0xFF, 0xFF, 0xFF, 0x7F]));
}

/// Too large to encode
#[test]
fn too_large() {
    assert_eq!(encode_remaining_length(268_435_456), Err(VarIntError::TooLarge));
}

/// Decoding gives the value and the number of bytes used, ignoring what follows
#[test]
fn decodes() {
    assert_eq!(decode_remaining_length(&[0xC1, 0x02, 0x00, 0x1A]), Ok((321, 2)));
    assert_eq!(decode_remaining_length(&[0x00]), Ok((0, 1)));
    assert_eq!(decode_remaining_length(&[0xFF, 0xFF, 0xFF, 0x7F]), Ok((268_435_455, 4)));
}

/// Round trip over many values
#[test]
fn round_trip() {
    for n in (0..300_000u32).step_by(997).chain([127, 128, 16_383, 16_384, 2_097_151]) {
        let bytes = encode_remaining_length(n).unwrap();
        assert_eq!(decode_remaining_length(&bytes), Ok((n, bytes.len())), "n = {n}");
    }
}

/// Running out of bytes, and a fifth byte, are different errors
#[test]
fn errors() {
    assert_eq!(decode_remaining_length(&[]), Err(VarIntError::Incomplete));
    assert_eq!(decode_remaining_length(&[0x80, 0x80]), Err(VarIntError::Incomplete));
    assert_eq!(decode_remaining_length(&[0x80, 0x80, 0x80, 0x80, 0x01]), Err(VarIntError::Malformed));
}

@@hint
Encoding: `byte = n % 128; n /= 128; if n > 0 { byte |= 0x80 }`, until `n == 0`. Decoding: for each of at most four bytes, `value |= ((byte & 0x7F) as u32) << (7 * i)`, and stop when the top bit is clear.
:::

:::exercise emb-rs-mqtt-publish Build a PUBLISH packet
Write `encode_publish(topic, payload, qos, retain, packet_id) -> Result<Vec<u8>, PublishError>` for MQTT 3.1.1, using the starter's `remaining_length` helper:

- first byte: `0x30`, with `qos << 1` and `1` if `retain`;
- the remaining length (everything after it);
- the topic as a 2-byte big-endian length and its UTF-8 bytes;
- for QoS 1 and 2 only, the 2-byte big-endian packet identifier;
- the payload.

Refuse, in this order: an empty topic (`EmptyTopic`), a topic containing `+` or `#` (`Wildcard`), a topic over 65,535 bytes (`TopicTooLong`), a QoS above 2 (`BadQos`), and a packet identifier of 0 when QoS is 1 or 2 (`ZeroPacketId`). With QoS 0, `packet_id` is ignored.

@@starter
#[derive(Debug, PartialEq)]
pub enum PublishError {
    EmptyTopic,
    Wildcard,
    TopicTooLong,
    BadQos,
    ZeroPacketId,
}

pub fn remaining_length(mut n: usize, out: &mut Vec<u8>) {
    loop {
        let mut byte = (n % 128) as u8;
        n /= 128;
        if n > 0 {
            byte |= 0x80;
        }
        out.push(byte);
        if n == 0 {
            break;
        }
    }
}

pub fn encode_publish(topic: &str, payload: &[u8], qos: u8, retain: bool, packet_id: u16) -> Result<Vec<u8>, PublishError> {
    todo!()
}

@@solution
#[derive(Debug, PartialEq)]
pub enum PublishError {
    EmptyTopic,
    Wildcard,
    TopicTooLong,
    BadQos,
    ZeroPacketId,
}

pub fn remaining_length(mut n: usize, out: &mut Vec<u8>) {
    loop {
        let mut byte = (n % 128) as u8;
        n /= 128;
        if n > 0 {
            byte |= 0x80;
        }
        out.push(byte);
        if n == 0 {
            break;
        }
    }
}

pub fn encode_publish(topic: &str, payload: &[u8], qos: u8, retain: bool, packet_id: u16) -> Result<Vec<u8>, PublishError> {
    if topic.is_empty() {
        return Err(PublishError::EmptyTopic);
    }
    if topic.contains(['+', '#']) {
        return Err(PublishError::Wildcard);
    }
    if topic.len() > 65_535 {
        return Err(PublishError::TopicTooLong);
    }
    if qos > 2 {
        return Err(PublishError::BadQos);
    }
    if qos > 0 && packet_id == 0 {
        return Err(PublishError::ZeroPacketId);
    }
    let mut body = Vec::new();
    body.extend((topic.len() as u16).to_be_bytes());
    body.extend(topic.as_bytes());
    if qos > 0 {
        body.extend(packet_id.to_be_bytes());
    }
    body.extend(payload);
    let mut packet = vec![0x30 | (qos << 1) | retain as u8];
    remaining_length(body.len(), &mut packet);
    packet.extend(body);
    Ok(packet)
}

@@tests
/// QoS 0: no packet identifier
#[test]
fn qos0() {
    let p = encode_publish("a/b", b"hi", 0, false, 77).unwrap();
    assert_eq!(p, vec![0x30, 0x07, 0x00, 0x03, b'a', b'/', b'b', b'h', b'i']);
}

/// QoS 1 and retain set the flags and add the packet identifier
#[test]
fn qos1_retained() {
    let p = encode_publish("farm/gh3/s7/status", b"online", 1, true, 0x1234).unwrap();
    assert_eq!(p[0], 0x33);
    assert_eq!(p[1] as usize, p.len() - 2);
    assert_eq!(&p[2..4], &[0x00, 18]);
    assert_eq!(&p[22..24], &[0x12, 0x34]);
    assert_eq!(&p[24..], b"online");
}

/// QoS 2 sets bit 2
#[test]
fn qos2() {
    assert_eq!(encode_publish("t", b"", 2, false, 1).unwrap(), vec![0x34, 0x05, 0x00, 0x01, b't', 0x00, 0x01]);
}

/// A long payload needs a two-byte remaining length
#[test]
fn long_payload() {
    let p = encode_publish("t", &[7u8; 300], 0, false, 0).unwrap();
    assert_eq!(&p[..3], &[0x30, 0xAF, 0x02], "303 bytes after the fixed header");
    assert_eq!(p.len(), 306);
}

/// Invalid topics, QoS and packet identifiers are refused, in order
#[test]
fn refuses() {
    assert_eq!(encode_publish("", b"x", 9, false, 0), Err(PublishError::EmptyTopic));
    assert_eq!(encode_publish("farm/+/x", b"x", 9, false, 0), Err(PublishError::Wildcard));
    assert_eq!(encode_publish("farm/#", b"x", 0, false, 0), Err(PublishError::Wildcard));
    assert_eq!(encode_publish(&"a".repeat(65_536), b"x", 0, false, 0), Err(PublishError::TopicTooLong));
    assert_eq!(encode_publish("t", b"x", 3, false, 1), Err(PublishError::BadQos));
    assert_eq!(encode_publish("t", b"x", 1, false, 0), Err(PublishError::ZeroPacketId));
    assert!(encode_publish(&"a".repeat(65_535), b"x", 0, false, 0).is_ok());
}

@@hint
Build the body first (topic length and bytes, the packet identifier if `qos > 0`, the payload), then the packet: `vec![0x30 | (qos << 1) | retain as u8]`, the remaining length of the body, and the body.

@@hint
`topic.contains(['+', '#'])` checks for either character.
:::

:::exercise emb-rs-topic-match Match topic filters
Write `matches(filter: &str, topic: &str) -> bool` as an MQTT broker does:

- Levels are separated by `/`. A plain level must match exactly (an empty level is a level: `/finance` has two levels, the first empty).
- `+` matches exactly one level, whatever it holds (including an empty one).
- `#`, which can only be the last level, matches any number of remaining levels, **including none**: `farm/#` matches `farm`.
- A filter that **starts** with `+` or `#` doesn't match topics beginning with `$` (they're reserved for the broker's own information).

You can assume the filter is valid.

@@starter
pub fn matches(filter: &str, topic: &str) -> bool {
    todo!()
}

@@solution
pub fn matches(filter: &str, topic: &str) -> bool {
    if topic.starts_with('$') && (filter.starts_with('+') || filter.starts_with('#')) {
        return false;
    }
    let mut f = filter.split('/');
    let mut t = topic.split('/');
    loop {
        match (f.next(), t.next()) {
            (Some("#"), _) => return true,
            (Some("+"), Some(_)) => {}
            (Some(a), Some(b)) if a == b => {}
            (None, None) => return true,
            _ => return false,
        }
    }
}

@@tests
/// Exact matches, level by level
#[test]
fn exact() {
    assert!(matches("farm/gh3/s7/climate", "farm/gh3/s7/climate"));
    assert!(!matches("farm/gh3/s7/climate", "farm/gh3/s7"));
    assert!(!matches("farm/gh3", "farm/gh3/s7"));
    assert!(!matches("farm/gh3", "farm/gh4"));
}

/// + matches exactly one level
#[test]
fn single_level() {
    assert!(matches("farm/+/+/climate", "farm/gh3/s7/climate"));
    assert!(!matches("farm/+/climate", "farm/gh3/s7/climate"));
    assert!(!matches("sport/+", "sport"), "+ needs a level to match");
    assert!(matches("sport/+", "sport/"), "an empty level is still a level");
    assert!(matches("+/+", "/finance"));
    assert!(!matches("+", "/finance"));
}

/// # matches the rest, including the parent level itself
#[test]
fn multi_level() {
    assert!(matches("farm/gh3/#", "farm/gh3/s7/climate"));
    assert!(matches("farm/#", "farm"));
    assert!(matches("#", "anything/at/all"));
    assert!(matches("+/gh3/#", "farm/gh3/vent-2/cmd/position"));
    assert!(!matches("farm/gh3/#", "farm/gh4/s1"));
}

/// Wildcards at the start don't match $ topics
#[test]
fn dollar_topics() {
    assert!(!matches("#", "$SYS/broker/uptime"));
    assert!(!matches("+/broker/uptime", "$SYS/broker/uptime"));
    assert!(matches("$SYS/#", "$SYS/broker/uptime"));
}

@@hint
Split both on `/` and walk them together with `match (f.next(), t.next())`: `Some("#")` matches everything left; `Some("+")` needs some topic level; two plain levels must be equal; both ending together is a match.

@@hint
Check the `$` rule first: `topic.starts_with('$')` with a filter starting with `+` or `#` is never a match.
:::

:::exercise emb-rs-uplink Store, forward and back off
Write the connectivity core of a glasshouse sensor, as a state machine the firmware drives:

- `Uplink::new(capacity)`: an empty queue, nothing dropped, no failures, and ready to try connecting at time 0.
- `record(&mut self, reading)`: add to the back of the queue. If that makes it longer than `capacity`, drop the **oldest** reading and add one to `dropped`.
- `should_try(&self, now_ms) -> bool`: true if waiting to connect and `now_ms` has reached the retry time.
- `connected(&mut self)`: now connected; the failure count resets to 0.
- `failed(&mut self, now_ms, random)`: called when a connection attempt fails **or** a connection drops. Add one to `failures`, then wait `backoff = min(1000 × 2^(failures − 1), 60_000)` ms with "equal jitter": retry at `now_ms + backoff / 2 + floor(backoff / 2 × random)`, where `random` is in `[0, 1)`.
- `next_to_send(&self) -> Option<&Reading>`: the oldest reading, but only while connected.
- `acked(&mut self, seq)`: the broker acknowledged a reading. If it's the oldest in the queue (same `seq`), remove it; otherwise ignore it (a late or duplicate acknowledgement).

@@starter
use std::collections::VecDeque;

#[derive(Clone, Debug, PartialEq)]
pub struct Reading {
    pub seq: u32,
    pub tenths_c: i16,
}

#[derive(Debug, PartialEq)]
pub enum Link {
    Connected,
    Waiting { retry_at: u64 },
}

pub struct Uplink {
    pub queue: VecDeque<Reading>,
    pub capacity: usize,
    pub dropped: u32,
    pub failures: u32,
    pub link: Link,
}

impl Uplink {
    pub fn new(capacity: usize) -> Uplink {
        todo!()
    }

    pub fn record(&mut self, reading: Reading) {
        todo!()
    }

    pub fn should_try(&self, now_ms: u64) -> bool {
        todo!()
    }

    pub fn connected(&mut self) {
        todo!()
    }

    pub fn failed(&mut self, now_ms: u64, random: f64) {
        todo!()
    }

    pub fn next_to_send(&self) -> Option<&Reading> {
        todo!()
    }

    pub fn acked(&mut self, seq: u32) {
        todo!()
    }
}

@@solution
use std::collections::VecDeque;

#[derive(Clone, Debug, PartialEq)]
pub struct Reading {
    pub seq: u32,
    pub tenths_c: i16,
}

#[derive(Debug, PartialEq)]
pub enum Link {
    Connected,
    Waiting { retry_at: u64 },
}

pub struct Uplink {
    pub queue: VecDeque<Reading>,
    pub capacity: usize,
    pub dropped: u32,
    pub failures: u32,
    pub link: Link,
}

impl Uplink {
    pub fn new(capacity: usize) -> Uplink {
        Uplink { queue: VecDeque::new(), capacity, dropped: 0, failures: 0, link: Link::Waiting { retry_at: 0 } }
    }

    pub fn record(&mut self, reading: Reading) {
        self.queue.push_back(reading);
        if self.queue.len() > self.capacity {
            self.queue.pop_front();
            self.dropped += 1;
        }
    }

    pub fn should_try(&self, now_ms: u64) -> bool {
        matches!(self.link, Link::Waiting { retry_at } if now_ms >= retry_at)
    }

    pub fn connected(&mut self) {
        self.link = Link::Connected;
        self.failures = 0;
    }

    pub fn failed(&mut self, now_ms: u64, random: f64) {
        self.failures += 1;
        let backoff = 1000u64.saturating_mul(1 << (self.failures - 1).min(16)).min(60_000);
        let half = backoff / 2;
        self.link = Link::Waiting { retry_at: now_ms + half + (half as f64 * random) as u64 };
    }

    pub fn next_to_send(&self) -> Option<&Reading> {
        match self.link {
            Link::Connected => self.queue.front(),
            Link::Waiting { .. } => None,
        }
    }

    pub fn acked(&mut self, seq: u32) {
        if self.queue.front().is_some_and(|r| r.seq == seq) {
            self.queue.pop_front();
        }
    }
}

@@tests
fn reading(seq: u32) -> Reading {
    Reading { seq, tenths_c: 240 + seq as i16 }
}

/// A full queue drops the oldest reading and counts it
#[test]
fn drops_oldest() {
    let mut u = Uplink::new(3);
    for seq in 1..=5 {
        u.record(reading(seq));
    }
    assert_eq!(u.dropped, 2);
    assert_eq!(u.queue.iter().map(|r| r.seq).collect::<Vec<_>>(), vec![3, 4, 5]);
}

/// Tries at once at first; nothing is sent while not connected
#[test]
fn starts_waiting() {
    let mut u = Uplink::new(10);
    u.record(reading(1));
    assert!(u.should_try(0));
    assert_eq!(u.next_to_send(), None);
}

/// Backoff doubles from 1 s and is capped at 60 s; jitter adds up to half
#[test]
fn backoff() {
    let mut u = Uplink::new(10);
    let mut waits = Vec::new();
    for _ in 0..9 {
        u.failed(10_000, 0.0);
        let Link::Waiting { retry_at } = u.link else { panic!("should be waiting") };
        waits.push(retry_at - 10_000);
    }
    assert_eq!(waits, vec![500, 1000, 2000, 4000, 8000, 16_000, 30_000, 30_000, 30_000]);
    u.failed(10_000, 0.5);
    assert_eq!(u.link, Link::Waiting { retry_at: 10_000 + 30_000 + 15_000 });
    assert!(!u.should_try(54_999) && u.should_try(55_000));
}

/// Connecting resets the backoff
#[test]
fn resets() {
    let mut u = Uplink::new(10);
    for _ in 0..5 {
        u.failed(0, 0.0);
    }
    u.connected();
    assert_eq!(u.failures, 0);
    assert!(!u.should_try(1_000_000), "already connected");
    u.failed(100, 0.0);
    assert_eq!(u.link, Link::Waiting { retry_at: 600 });
}

/// A reading is removed only when acknowledged, so a drop before the ack resends it
#[test]
fn at_least_once() {
    let mut u = Uplink::new(10);
    u.record(reading(1));
    u.record(reading(2));
    u.connected();
    assert_eq!(u.next_to_send(), Some(&reading(1)));
    u.acked(1);
    assert_eq!(u.next_to_send(), Some(&reading(2)));
    u.failed(5000, 0.0); // dropped before reading 2 was acknowledged
    assert_eq!(u.next_to_send(), None);
    u.acked(2); // a late acknowledgement still counts
    u.connected();
    assert_eq!(u.next_to_send(), None);
}

/// Acknowledgements for anything but the oldest reading are ignored
#[test]
fn stray_acks() {
    let mut u = Uplink::new(10);
    u.record(reading(7));
    u.record(reading(8));
    u.connected();
    u.acked(8);
    u.acked(99);
    assert_eq!(u.queue.len(), 2);
}

@@hint
`should_try` is `matches!(self.link, Link::Waiting { retry_at } if now_ms >= retry_at)`. For the backoff, compute it in `u64` and cap it; take care that `2^(failures - 1)` can't overflow after many failures.

@@hint
`acked` uses `self.queue.front().is_some_and(|r| r.seq == seq)` before `pop_front()`.
:::

:::quiz emb-connected-quiz Check your judgement
? A dashboard should show which of 70 sensors are offline, within a couple of minutes. What do you build?
- [ ] The dashboard pings every sensor each minute
- [x] Each sensor connects with a retained last will of "offline" on its status topic, publishes a retained "online" after connecting, and uses a keep-alive of about a minute
- [ ] Each sensor publishes "offline" before it loses power
> The broker publishes the will when the connection dies, including power loss and silent network failures, which the device can't announce itself.

? After a router reboot, all sensors reconnect in the same instant and the broker rejects most of them. What's missing?
- [ ] A shorter keep-alive
- [x] Jitter in the reconnection backoff
- [ ] QoS 2
> Exponential backoff alone keeps devices in lockstep; randomness spreads them out.

? Readings are published with QoS 1, and the database occasionally contains the same reading twice. What's the right fix?
- [ ] Switch to QoS 0
- [ ] Switch to QoS 2 on every device
- [x] Accept that QoS 1 can deliver twice, and make the server ignore repeats using the reading's sequence number or timestamp
> At-least-once delivery plus idempotent handling is the standard, cheap combination.

? Two new sensors keep connecting and disconnecting every few seconds, and each time the other one drops. What do you suspect?
- [x] They have the same MQTT client ID, so the broker disconnects one whenever the other connects
- [ ] Their Wi-Fi signal is weak
- [ ] The keep-alive is too short
> The specification requires the broker to disconnect an existing client when another connects with the same ID. Derive IDs from the chip's unique ID.

? A battery sensor measures every minute and must last a year. It currently connects to Wi-Fi and the broker, with TLS, for every reading. What's the first thing to change?
- [ ] Use a smaller payload
- [x] Batch readings and connect less often, after measuring what a connection actually costs
- [ ] Use QoS 0
> Joining the network and the TLS handshake usually cost far more than the bytes of a reading.
:::

## What's next

You've now covered the whole path from a pin to the cloud. [Project: a smart weather station](/learn/embedded-systems/project-weather-station) puts the core of it together in one piece of firmware, including what it must do when a sensor fails.
