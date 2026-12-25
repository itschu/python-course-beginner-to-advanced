"""A small Raspberry Pi Pico simulator for the embedded lessons.

Loaded after public/pyodide-harness.py by the browser worker and by
scripts/validate_content.py. It installs MicroPython-style modules so lesson
code can be written the way it runs on a real board:

    machine     Pin, PWM, ADC, I2C, UART, Timer, WDT, freq, lightsleep, ...
    micropython const, schedule, ...
    time        gains MicroPython's sleep_ms, sleep_us, ticks_ms, ticks_us, ticks_diff, ticks_add
    utime       alias of time

and a `pico_sim` module that lessons and tests use to control the simulated
world (press buttons, set sensor values, read back pin history).

Time is virtual: sleep_ms(1000) returns instantly but moves the simulated clock
forward by one second, firing any timers and pin interrupts that fall due. Every
hardware access moves the clock on by a few microseconds, so polling loops end.
The harness calls pico_sim.reset() before every run, so each cell starts with a
fresh board.
"""
import math as _math
import random as _random
from collections import namedtuple as _namedtuple
import sys as _sys
import time as _time
import types as _types

_TICK_US = 10          # each hardware access or ticks_*() call costs 10 µs of virtual time
_VREF = 3.3
_PIN_NAMES = {"LED": 25}


class _World:
    def __init__(self):
        self.now_us = 0
        self.pins = {}           # id -> Pin (last constructed object for that id)
        self.levels = {}         # id -> current logic level
        self.history = {}        # id -> [(t_ms, value)]
        self.inputs = []         # scheduled (t_us, pin_id, value)
        self.timers = []
        self.adc_sources = {}    # channel -> (fn(t_s) -> volts, noise_volts)
        self.pwm = {}            # pin id -> PWM
        self.i2c_devices = {0x48: TMP102(), 0x68: MPU6050()}
        self.uart_rx = {}        # uart id -> bytearray waiting to be read
        self.uart_tx = {}        # uart id -> bytearray written by code
        self.wdt = None
        self.rng = _random.Random(1234)
        self.log = []
        self.trace = False
        self.in_callback = False
        self.bus_trace = []      # BusEvent records of every I2C transfer
        self.i2c_faults = {}     # address -> [fault dict] injected with i2c_fault()
        self.i2c_pins = {}       # I2C bus id -> (scl pin id, sda pin id), when given
        self.i2c_wiring = {"pullup_ohms": 4700, "capacitance_pf": 50}
        self.fault_rng = _random.Random(4321)   # separate, so faults don't change ADC noise
        self.plants = {}         # ADC channel -> _Plant
        self.bus_free_us = 0.0   # when the last I2C event on the wire ended
        self.irq_enabled = True  # machine.disable_irq() holds callbacks back until enable_irq()
        self.pending_irqs = []


_world = None


def _now_ms():
    return _world.now_us // 1000


def _set_level(pin_id, value, source="code"):
    value = 1 if value else 0
    old = _world.levels.get(pin_id)
    if old == value:
        return
    _world.levels[pin_id] = value
    _world.history.setdefault(pin_id, []).append((_now_ms(), value))
    if value == 1 and _world.i2c_faults:
        _clock_stuck_bus(pin_id)
    if _world.trace:
        print(f"[{_now_ms():>6} ms] GP{pin_id} -> {value}")
    pin = _world.pins.get(pin_id)
    if pin is not None and old is not None and pin._handler is not None and source == "input":
        rising = value == 1
        if (rising and pin._trigger & Pin.IRQ_RISING) or (not rising and pin._trigger & Pin.IRQ_FALLING):
            _run_callback(pin._handler, pin)


def _run_callback(fn, arg):
    if not _world.irq_enabled:
        # Hardware latches the request; several edges while disabled still run the handler once.
        if not any(f is fn and a is arg for f, a in _world.pending_irqs):
            _world.pending_irqs.append((fn, arg))
        return
    if _world.in_callback:
        return
    _world.in_callback = True
    try:
        fn(arg)
    finally:
        _world.in_callback = False


def _advance(us):
    """Move the virtual clock forward, firing inputs and timers in time order."""
    target = _world.now_us + max(0, int(us))
    while True:
        next_input = min((e[0] for e in _world.inputs), default=None)
        next_timer = min((t._next_us for t in _world.timers if t._active), default=None)
        candidates = [t for t in (next_input, next_timer) if t is not None and t <= target]
        if not candidates or _world.in_callback:
            break
        when = min(candidates)
        _world.now_us = max(_world.now_us, when)
        if next_input is not None and next_input == when:
            due = [e for e in _world.inputs if e[0] == when]
            _world.inputs = [e for e in _world.inputs if e[0] != when]
            for _, pin_id, value in due:
                _set_level(pin_id, value, source="input")
        else:
            for timer in [t for t in _world.timers if t._active and t._next_us == when]:
                if timer._mode == Timer.ONE_SHOT:
                    timer._active = False
                else:
                    timer._next_us += timer._period_us
                _run_callback(timer._callback, timer)
        _check_watchdog()
    _world.now_us = max(_world.now_us, target)
    _check_watchdog()


def _check_watchdog():
    wdt = _world.wdt
    if wdt is not None and _world.now_us - wdt._fed_us > wdt._timeout_us:
        _world.wdt = None
        raise WatchdogReset(
            f"Watchdog reset at {_now_ms()} ms: feed() wasn't called within {wdt._timeout_us // 1000} ms"
        )


def _tick():
    _advance(_TICK_US)


class WatchdogReset(Exception):
    """Raised when the simulated watchdog timer resets the board."""


# ------------------------------------------------------------------ machine


class Pin:
    IN = 0
    OUT = 1
    OPEN_DRAIN = 2
    PULL_UP = 1
    PULL_DOWN = 2
    IRQ_FALLING = 4
    IRQ_RISING = 8

    def __init__(self, id, mode=-1, pull=None, value=None):
        if isinstance(id, str):
            if id not in _PIN_NAMES:
                raise ValueError(f"unknown pin name {id!r}")
            id = _PIN_NAMES[id]
        if not isinstance(id, int) or not 0 <= id <= 29:
            raise ValueError("invalid pin: the Pico has GP0 to GP29")
        self._id = id
        self._handler = None
        self._trigger = 0
        _world.pins[id] = self
        self.init(mode, pull, value)

    def init(self, mode=-1, pull=None, value=None):
        if mode != -1:
            self._mode = mode
        elif not hasattr(self, "_mode"):
            self._mode = Pin.IN
        self._pull = pull
        if self._id not in _world.levels:
            default = 1 if pull == Pin.PULL_UP else 0
            _world.levels[self._id] = default
            _world.history.setdefault(self._id, []).append((_now_ms(), default))
        if value is not None:
            _set_level(self._id, value)

    def value(self, v=None):
        _tick()
        if v is None:
            if _world.i2c_faults and self._id in _held_sda_pins():
                return 0
            return _world.levels.get(self._id, 0)
        if self._mode == Pin.IN:
            return None
        _set_level(self._id, v)

    def __call__(self, v=None):
        return self.value(v)

    def on(self):
        self.value(1)

    def off(self):
        self.value(0)

    def high(self):
        self.value(1)

    def low(self):
        self.value(0)

    def toggle(self):
        self.value(0 if _world.levels.get(self._id, 0) else 1)

    def irq(self, handler=None, trigger=IRQ_FALLING | IRQ_RISING, hard=False):
        self._handler = handler
        self._trigger = trigger

    def __repr__(self):
        mode = {0: "IN", 1: "OUT", 2: "OPEN_DRAIN"}.get(self._mode, "?")
        return f"Pin(GPIO{self._id}, mode={mode})"


class Signal:
    def __init__(self, pin, invert=False):
        self._pin = pin
        self._invert = invert

    def value(self, v=None):
        if v is None:
            return self._pin.value() ^ self._invert
        self._pin.value(bool(v) ^ self._invert)

    def on(self):
        self.value(1)

    def off(self):
        self.value(0)


class PWM:
    def __init__(self, pin, freq=None, duty_u16=None, duty_ns=None):
        self._pin = pin
        self._freq = 1000
        self._duty = 0
        self.history = [(_now_ms(), 0)]
        _world.pwm[pin._id] = self
        if freq is not None:
            self.freq(freq)
        if duty_u16 is not None:
            self.duty_u16(duty_u16)
        if duty_ns is not None:
            self.duty_ns(duty_ns)

    def freq(self, value=None):
        if value is None:
            return self._freq
        if not 8 <= value <= 62_500_000:
            raise ValueError("freq out of range: the Pico's PWM runs from 8 Hz to 62.5 MHz")
        self._freq = int(value)

    def duty_u16(self, value=None):
        if value is None:
            return self._duty
        if not 0 <= value <= 65535:
            raise ValueError("duty_u16 must be between 0 and 65535")
        if _world.plants:
            _advance_plants()            # the old duty drove the plant until now
        self._duty = int(value)
        self.history.append((_now_ms(), self._duty))
        _tick()

    def duty_ns(self, value=None):
        period_ns = 1_000_000_000 / self._freq
        if value is None:
            return round(self._duty / 65535 * period_ns)
        self.duty_u16(round(min(value, period_ns) / period_ns * 65535))

    def deinit(self):
        self.duty_u16(0)


class ADC:
    CORE_TEMP = 4

    def __init__(self, pin):
        if isinstance(pin, Pin):
            pin = pin._id
        if pin in (26, 27, 28, 29):
            self._channel = pin - 26
        elif pin in (0, 1, 2, 3, 4):
            self._channel = pin
        else:
            raise ValueError("ADC needs GP26, GP27, GP28 or channel 0-4")

    def read_u16(self):
        _tick()
        if self._channel == 4:
            volts = 0.706 - (_core_temp - 27) * 0.001721
            noise = 0.0
        else:
            fn, noise = _world.adc_sources.get(self._channel, (lambda t: 0.0, 0.0))
            volts = fn(_world.now_us / 1_000_000)
        if noise:
            volts += _world.rng.gauss(0, noise)
        volts = min(max(volts, 0.0), _VREF)
        # The Pico's ADC is 12-bit; read_u16 scales it to 16 bits.
        raw12 = round(volts / _VREF * 4095)
        return raw12 << 4 | raw12 >> 8


BusEvent = _namedtuple("BusEvent", "t_us kind byte ack")
BusEvent.__doc__ = """One event on the simulated I2C bus, as a logic analyser's I2C decoder shows it.

kind is "start", "restart", "stop", "byte" (byte = the value, ack = True for ACK, False for NACK),
"timeout" (SCL held low too long) or "arb_lost" (SDA low when the controller sent a 1)."""

_EIO, _ENODEV, _ETIMEDOUT = 5, 19, 110
_RP2040_INTERNAL_PULLUP_OHMS = 60_000    # the datasheet gives 50 to 80 kΩ


def _rise_time_ratio(freq):
    """Rise time of the bus lines (0.8473 R C, 30% to 70%) over the I2C limit for this speed."""
    wiring = _world.i2c_wiring
    ohms = wiring["pullup_ohms"] or _RP2040_INTERNAL_PULLUP_OHMS
    rise_ns = 0.8473 * ohms * wiring["capacitance_pf"] * 1e-3
    limit_ns = 1000 if freq <= 100_000 else 300 if freq <= 400_000 else 120
    return rise_ns / limit_ns


def _active_faults(address, mode=None):
    now = _world.now_us
    return [f for f in _world.i2c_faults.get(address, ())
            if f["at_us"] <= now and (f["until_us"] is None or now < f["until_us"])
            and not f.get("released") and (mode is None or f["mode"] == mode)]


def _bus_stuck():
    return any(_active_faults(address, "stuck") for address in _world.i2c_faults)


def _held_sda_pins():
    if not _bus_stuck():
        return set()
    return {sda for _, sda in _world.i2c_pins.values()}


def _clock_stuck_bus(pin_id):
    """A rising edge on an SCL pin clocks a stuck device on by one bit, until it lets go of SDA."""
    if pin_id not in {scl for scl, _ in _world.i2c_pins.values()}:
        return
    for address in list(_world.i2c_faults):
        for fault in _active_faults(address, "stuck"):
            fault["clocks_left"] -= 1
            if fault["clocks_left"] <= 0:
                fault["released"] = True


def _fires(fault):
    return fault["rate"] >= 1 or _world.fault_rng.random() < fault["rate"]


class I2C:
    def __init__(self, id=0, scl=None, sda=None, freq=400_000, timeout=50_000):
        self._id = id
        self._freq = freq
        self._timeout_us = timeout
        self._pointer = {}
        self._t = 0.0
        self._open = False                   # a transfer ended without a STOP (writeto(..., stop=False))
        pins = [p._id if isinstance(p, Pin) else p for p in (scl, sda)]
        if None not in pins:
            _world.i2c_pins[id] = tuple(pins)
            for pin_id in pins:                      # an idle bus rests high, held by its pull-ups
                if _world.levels.get(pin_id) != 1:
                    _world.levels[pin_id] = 1
                    _world.history.setdefault(pin_id, []).append((_now_ms(), 1))

    # -- the wire, event by event (time stamps only; the clock moves as before)

    def _event(self, kind, byte=None, ack=None, bits=1):
        _world.bus_trace.append(BusEvent(round(self._t, 2), kind, byte, ack))
        self._t += bits * 1_000_000 / self._freq
        _world.bus_free_us = self._t

    def _begin(self):
        # Transfers that follow each other quickly (a scan) can't overlap on the wire.
        self._t = max(float(_world.now_us), _world.bus_free_us)

    def _start(self, kind="start"):
        if kind == "start" and self._open:
            kind = "restart"
        elif kind == "start":
            self._begin()
        self._open = False
        self._event(kind)
        ratio = _rise_time_ratio(self._freq)
        if _bus_stuck() or ratio > 3:
            self._event("arb_lost")
            raise OSError(_EIO, "EIO")

    def _address(self, addr, read):
        dev = _world.i2c_devices.get(addr)
        nacked = dev is None or any(_fires(f) for f in _active_faults(addr, "nack"))
        self._event("byte", (addr << 1) | (1 if read else 0), not nacked, bits=9)
        if nacked:
            self._event("stop")
            raise OSError(_ENODEV, "ENODEV: no I2C device answered at address " + hex(addr))
        if any(_fires(f) for f in _active_faults(addr, "timeout")):
            self._event("timeout")
            _advance(self._timeout_us)
            raise OSError(_ETIMEDOUT, "ETIMEDOUT")
        return dev

    def _write_byte(self, byte):
        self._event("byte", byte & 0xFF, True, bits=9)

    def _read_byte(self, addr, value, last):
        value &= 0xFF
        for fault in _active_faults(addr, "corrupt"):
            if _fires(fault):
                value ^= 1 << _world.fault_rng.randrange(8)
        ratio = _rise_time_ratio(self._freq)
        if ratio > 1 and value and _world.fault_rng.random() < min(0.9, (ratio - 1) * 0.5):
            ones = [b for b in range(8) if value >> b & 1]
            value &= ~(1 << _world.fault_rng.choice(ones))   # a slow rising edge reads as 0
        self._event("byte", value, not last, bits=9)
        return value

    def _mem_bytes(self, memaddr, addrsize):
        return [memaddr >> 8 & 0xFF, memaddr & 0xFF] if addrsize == 16 else [memaddr & 0xFF]

    # -- the MicroPython API

    def scan(self):
        _tick()
        found = []
        self._begin()
        if _bus_stuck() or _rise_time_ratio(self._freq) > 3:
            self._event("start")
            self._event("arb_lost")
            return found
        for addr in sorted(set(range(0x08, 0x78)) | set(_world.i2c_devices)):
            self._event("start")
            acked = addr in _world.i2c_devices and not any(_fires(f) for f in _active_faults(addr, "nack"))
            self._event("byte", addr << 1, acked, bits=9)
            self._event("stop")
            if acked:
                found.append(addr)
        return found

    def _device(self, addr):
        _tick()
        self._start()
        return self._address(addr, read=False)

    def readfrom_mem(self, addr, memaddr, nbytes, addrsize=8):
        dev = self._device(addr)
        for b in self._mem_bytes(memaddr, addrsize):
            self._write_byte(b)
        self._start("restart")
        self._address(addr, read=True)
        data = bytes(self._read_byte(addr, dev.read(memaddr + i), i == nbytes - 1) for i in range(nbytes))
        self._event("stop")
        return data

    def readfrom_mem_into(self, addr, memaddr, buf, addrsize=8):
        data = self.readfrom_mem(addr, memaddr, len(buf), addrsize)
        buf[:] = data

    def writeto_mem(self, addr, memaddr, buf, addrsize=8):
        dev = self._device(addr)
        for b in self._mem_bytes(memaddr, addrsize):
            self._write_byte(b)
        for i, b in enumerate(bytes(buf)):
            self._write_byte(b)
            dev.write(memaddr + i, b)
        self._event("stop")

    def writeto(self, addr, buf, stop=True):
        dev = self._device(addr)
        data = bytes(buf)
        for b in data:
            self._write_byte(b)
        if data:
            self._pointer[addr] = data[0]
            for i, b in enumerate(data[1:]):
                dev.write(data[0] + i, b)
        if stop:
            self._event("stop")
        self._open = not stop
        return 1

    def readfrom(self, addr, nbytes, stop=True):
        _tick()
        self._start()
        dev = self._address(addr, read=True)
        start = self._pointer.get(addr, 0)
        data = bytes(self._read_byte(addr, dev.read(start + i), i == nbytes - 1) for i in range(nbytes))
        if stop:
            self._event("stop")
        self._open = not stop
        return data


class SoftI2C(I2C):
    pass


class UART:
    def __init__(self, id, baudrate=115200, tx=None, rx=None, bits=8, parity=None, stop=1, timeout=0):
        self._id = id
        self._baud = baudrate
        _world.uart_rx.setdefault(id, bytearray())
        _world.uart_tx.setdefault(id, bytearray())

    def init(self, baudrate=115200, **kwargs):
        self._baud = baudrate

    def write(self, buf):
        if isinstance(buf, str):
            buf = buf.encode()
        _world.uart_tx[self._id].extend(buf)
        # 10 bits per byte on the wire (start + 8 data + stop)
        _advance(len(buf) * 10 * 1_000_000 // self._baud)
        return len(buf)

    def any(self):
        _tick()
        return len(_world.uart_rx[self._id])

    def read(self, nbytes=None):
        _tick()
        rx = _world.uart_rx[self._id]
        if not rx:
            return None
        n = len(rx) if nbytes is None else min(nbytes, len(rx))
        data = bytes(rx[:n])
        del rx[:n]
        return data

    def readline(self):
        _tick()
        rx = _world.uart_rx[self._id]
        if not rx:
            return None
        end = rx.find(b"\n")
        n = len(rx) if end == -1 else end + 1
        data = bytes(rx[:n])
        del rx[:n]
        return data


class Timer:
    ONE_SHOT = 0
    PERIODIC = 1

    def __init__(self, id=-1, mode=PERIODIC, period=-1, freq=-1, callback=None):
        self._active = False
        _world.timers.append(self)
        if callback is not None:
            self.init(mode=mode, period=period, freq=freq, callback=callback)

    def init(self, mode=PERIODIC, period=-1, freq=-1, callback=None, tick_hz=1000):
        if freq > 0:
            period_us = round(1_000_000 / freq)
        elif period > 0:
            period_us = round(period * 1_000_000 / tick_hz)
        else:
            raise ValueError("Timer needs period= (ms) or freq= (Hz)")
        self._mode = mode
        self._period_us = period_us
        self._callback = callback
        self._next_us = _world.now_us + period_us
        self._active = True

    def deinit(self):
        self._active = False


class WDT:
    def __init__(self, id=0, timeout=5000):
        if not 1 <= timeout <= 8388:
            raise ValueError("the Pico's watchdog timeout must be 1 to 8388 ms")
        self._timeout_us = timeout * 1000
        self._fed_us = _world.now_us
        _world.wdt = self

    def feed(self):
        self._fed_us = _world.now_us


_core_temp = 25.0


def freq(hz=None):
    return 125_000_000 if hz is None else None


def unique_id():
    return b"\xe6\x61\x38\x52\x83\x2c\x5a\x28"


def lightsleep(ms=None):
    _world.log.append((_now_ms(), "lightsleep", ms))
    _advance((ms or 0) * 1000)


def deepsleep(ms=None):
    _world.log.append((_now_ms(), "deepsleep", ms))
    _advance((ms or 0) * 1000)


def idle():
    _tick()


def disable_irq():
    """Hold back pin and timer callbacks. Returns the previous state for enable_irq()."""
    previous = 1 if _world.irq_enabled else 0
    _world.irq_enabled = False
    return previous


def enable_irq(state=1):
    """Restore the state disable_irq() returned; callbacks that came due meanwhile run now, once each."""
    if state:
        _world.irq_enabled = True
        pending, _world.pending_irqs = _world.pending_irqs, []
        for fn, arg in pending:
            _run_callback(fn, arg)


def reset_cause():
    return 1


# ------------------------------------------------------------------ simulated I2C devices


class I2CDevice:
    """Base class for simulated register-based devices. Subclass and override read/write."""

    def __init__(self):
        self.regs = bytearray(256)

    def read(self, reg):
        return self.regs[reg & 0xFF]

    def write(self, reg, value):
        self.regs[reg & 0xFF] = value & 0xFF


def _int16_bytes(value):
    value = max(-32768, min(32767, int(round(value))))
    value &= 0xFFFF
    return value >> 8, value & 0xFF


class TMP102(I2CDevice):
    """Texas Instruments TMP102 temperature sensor at 0x48 (register 0 = temperature)."""

    def __init__(self):
        super().__init__()
        self.temperature = 21.5          # °C, or a function of time in seconds
        self.regs[1], self.regs[2] = 0x60, 0xA0

    def _celsius(self):
        t = self.temperature
        return t(_world.now_us / 1_000_000) if callable(t) else t

    def read(self, reg):
        if reg in (0, 1):
            raw = round(self._celsius() / 0.0625) & 0xFFF   # 12-bit two's complement
            word = raw << 4
            return word >> 8 if reg == 0 else word & 0xFF
        if reg in (2, 3):
            return self.regs[reg - 1]
        return 0

    def write(self, reg, value):
        if reg in (2, 3):
            self.regs[reg - 1] = value & 0xFF


class MPU6050(I2CDevice):
    """InvenSense MPU-6050 accelerometer/gyro at 0x68. Wakes when 0 is written to PWR_MGMT_1 (0x6B)."""

    WHO_AM_I = 0x75
    PWR_MGMT_1 = 0x6B
    ACCEL_XOUT_H = 0x3B

    def __init__(self):
        super().__init__()
        self.regs[self.WHO_AM_I] = 0x68
        self.regs[self.PWR_MGMT_1] = 0x40          # asleep after power-on
        self.acceleration = (0.0, 0.0, 1.0)       # g, or a function of time returning (x, y, z)
        self.gyro = (0.0, 0.0, 0.0)               # degrees per second
        self.temperature = 24.0

    def _data_registers(self):
        acc = self.acceleration
        acc = acc(_world.now_us / 1_000_000) if callable(acc) else acc
        values = [a * 16384 for a in acc]                     # ±2 g range
        values.append((self.temperature - 36.53) * 340)
        values += [g * 131 for g in self.gyro]                # ±250 °/s range
        out = []
        for v in values:
            out.extend(_int16_bytes(v))
        return out

    def read(self, reg):
        if 0x3B <= reg <= 0x48:
            if self.regs[self.PWR_MGMT_1] & 0x40:
                return 0                                       # still asleep: no new samples
            return self._data_registers()[reg - 0x3B]
        return self.regs[reg]


# ------------------------------------------------------------------ pico_sim: control the world


def reset():
    """Start a fresh simulated board (the harness does this before every run)."""
    global _world, _core_temp
    _world = _World()
    _core_temp = 25.0


def now_ms():
    """The simulated time in milliseconds since the board started."""
    return _now_ms()


def history(pin):
    """[(time_ms, value), ...] for every change of a pin's level."""
    if isinstance(pin, Pin):
        pin = pin._id
    return list(_world.history.get(_PIN_NAMES.get(pin, pin), []))


def level(pin):
    if isinstance(pin, Pin):
        pin = pin._id
    pin = _PIN_NAMES.get(pin, pin)
    if _world.i2c_faults and pin in _held_sda_pins():
        return 0
    return _world.levels.get(pin, 0)


def waveform(pin, until_ms=None, step_ms=100):
    """Draw a pin's history as text: one character per step_ms."""
    events = history(pin)
    if not events:
        return f"GP{pin}: (never used)"
    end = _now_ms() if until_ms is None else until_ms
    chars = []
    t = 0
    while t < max(end, step_ms):
        value = 0
        for when, v in events:
            if when <= t:
                value = v
        chars.append("█" if value else "▁")
        t += step_ms
    name = pin._id if isinstance(pin, Pin) else pin
    return f"GP{name} {''.join(chars)}"


def press(pin, at_ms, hold_ms=100, active_low=True, bounce=False):
    """Schedule a button press on an input pin. Buttons usually pull the pin low (active_low)."""
    if isinstance(pin, Pin):
        pin = pin._id
    down, up = (0, 1) if active_low else (1, 0)
    start = int(at_ms * 1000)
    if bounce:
        # A real switch chatters for a few milliseconds when it closes and opens.
        for i in range(4):
            set_input(pin, down if i % 2 == 0 else up, at_us=start + i * 300)
        set_input(pin, down, at_us=start + 1500)
        end = start + int(hold_ms * 1000)
        for i in range(4):
            set_input(pin, up if i % 2 == 0 else down, at_us=end + i * 300)
        set_input(pin, up, at_us=end + 1500)
    else:
        set_input(pin, down, at_us=start)
        set_input(pin, up, at_us=start + int(hold_ms * 1000))


def set_input(pin, value, at_ms=None, at_us=None):
    """Drive an input pin from outside (now, or at a future time)."""
    if isinstance(pin, Pin):
        pin = pin._id
    when = _world.now_us if at_ms is None and at_us is None else (at_us if at_us is not None else int(at_ms * 1000))
    if when <= _world.now_us:
        _set_level(pin, value, source="input")
    else:
        _world.inputs.append((when, pin, 1 if value else 0))


def set_adc(pin, volts, noise=0.0):
    """Set the voltage on an ADC pin: a number, or a function of time in seconds. noise is a standard deviation in volts."""
    if isinstance(pin, Pin):
        pin = pin._id
    channel = pin - 26 if pin >= 26 else pin
    fn = volts if callable(volts) else (lambda t, v=float(volts): v)
    _world.adc_sources[channel] = (fn, noise)


def set_core_temperature(celsius):
    global _core_temp
    _core_temp = celsius


def set_temperature(celsius):
    """Temperature seen by the TMP102 at 0x48 (a number, or a function of time in seconds)."""
    _world.i2c_devices[0x48].temperature = celsius


def set_acceleration(x, y=None, z=None):
    """Acceleration in g seen by the MPU-6050 at 0x68. Pass x, y, z or one function of time returning a tuple."""
    _world.i2c_devices[0x68].acceleration = x if callable(x) else (x, y, z)


def add_i2c_device(address, device):
    _world.i2c_devices[address] = device


def remove_i2c_device(address):
    _world.i2c_devices.pop(address, None)


def i2c_device(address):
    return _world.i2c_devices[address]


def uart_feed(uart_id, data):
    """Bytes arriving on a UART's RX pin (e.g. from a GPS module)."""
    if isinstance(data, str):
        data = data.encode()
    _world.uart_rx.setdefault(uart_id, bytearray()).extend(data)


def uart_output(uart_id):
    """Everything the code has written to a UART, as text."""
    return bytes(_world.uart_tx.get(uart_id, b"")).decode(errors="replace")


def pwm_duty(pin):
    if isinstance(pin, Pin):
        pin = pin._id
    p = _world.pwm.get(pin)
    return None if p is None else p._duty


def pwm_history(pin):
    if isinstance(pin, Pin):
        pin = pin._id
    p = _world.pwm.get(pin)
    return [] if p is None else list(p.history)


def trace(enabled=True):
    """Print every output pin change as it happens."""
    _world.trace = enabled


def events():
    """Sleep events: [(time_ms, 'lightsleep' | 'deepsleep', ms)]."""
    return list(_world.log)


# ------------------------------------------------------------------ pico_sim: bus faults and traces


_FAULT_MODES = ("nack", "timeout", "stuck", "corrupt")


def i2c_fault(address, mode, at_ms=0, until_ms=None, rate=1.0, clocks=3):
    """Make the device at address misbehave from at_ms (until until_ms, or for good).

    mode is "nack" (it stops acknowledging its address: unplugged, unpowered or wrong address),
    "timeout" (it holds SCL low too long during its transfers), "stuck" (it holds SDA low, so the
    whole bus fails until SCL is clocked `clocks` times by hand) or "corrupt" (one bit flips in
    bytes read from it). rate is the chance that each transfer (each byte, for "corrupt") is hit.
    """
    if mode not in _FAULT_MODES:
        raise ValueError(f"mode must be one of {_FAULT_MODES}")
    _world.i2c_faults.setdefault(address, []).append({
        "mode": mode, "at_us": int(at_ms * 1000),
        "until_us": None if until_ms is None else int(until_ms * 1000),
        "rate": rate, "clocks_left": clocks, "released": False,
    })


def clear_i2c_faults():
    """Remove every injected I2C fault."""
    _world.i2c_faults.clear()


def set_i2c_wiring(pullup_ohms=4700, capacitance_pf=50):
    """The I2C bus's pull-up resistors (None: only the RP2040's weak internal ones) and capacitance.

    The rise time is 0.8473 x R x C. If it's over the I2C limit for the bus speed (1000 ns at
    100 kHz, 300 ns at 400 kHz, 120 ns above), bytes read back lose bits; at over three times the
    limit the bus doesn't work at all.
    """
    _world.i2c_wiring = {"pullup_ohms": pullup_ohms, "capacitance_pf": capacitance_pf}


def bus_trace(address=None, clear=False):
    """Every I2C event so far as BusEvent(t_us, kind, byte, ack), like a logic analyser capture.

    With address, only the transfers to that device. clear=True empties the capture afterwards.
    """
    events = list(_world.bus_trace)
    if address is not None:
        transfers = []
        for e in events:
            if e.kind == "start" or not transfers:
                transfers.append([])
            transfers[-1].append(e)
        events = [e for t in transfers if any(
            b.kind == "byte" and a.kind in ("start", "restart") and b.byte >> 1 == address
            for a, b in zip(t, t[1:])) for e in t]
    if clear:
        _world.bus_trace.clear()
    return events


def bus_trace_text(events=None):
    """A bus trace as text, one event per line, the way a logic analyser's I2C decoder lists it."""
    events = bus_trace() if events is None else events
    lines = ["    t (µs)  event"]
    after_start = False
    for e in events:
        if e.kind == "byte":
            note = ""
            if after_start:
                note = f"   address 0x{e.byte >> 1:02x} {'read' if e.byte & 1 else 'write'}"
            lines.append(f"{e.t_us:>10.1f}  0x{e.byte:02x} {'ACK' if e.ack else 'NACK'}{note}")
        else:
            lines.append(f"{e.t_us:>10.1f}  {e.kind.upper().replace('_', ' ')}")
        after_start = e.kind in ("start", "restart")
    return "\n".join(lines)


# ------------------------------------------------------------------ pico_sim: physical plants


class _Plant:
    def __init__(self, pwm_pin, update, output, state, dt_us):
        self.pwm_pin = pwm_pin
        self.update = update
        self.output = output
        self.state = state
        self.dt_us = dt_us
        self.last_us = _world.now_us
        self.history = [(_now_ms(), state)]

    def advance(self):
        pwm = _world.pwm.get(self.pwm_pin)
        duty = 0.0 if pwm is None else pwm._duty / 65535
        dt_s = self.dt_us / 1_000_000
        while self.last_us + self.dt_us <= _world.now_us:
            self.state = self.update(self.state, duty, dt_s, self.last_us / 1_000_000)
            self.last_us += self.dt_us
            self.history.append((self.last_us // 1000, self.state))


def _advance_plants():
    for plant in list(_world.plants.values()):
        plant.advance()


def set_plant(adc_pin, pwm_pin, update, output, state, dt_ms=10, noise=0.0):
    """Simulate a physical system driven by PWM on pwm_pin and measured on ADC pin adc_pin.

    Every dt_ms of simulated time, state = update(state, duty, dt_s, t_s), where duty is the PWM
    duty from 0.0 to 1.0. The ADC reads output(state) volts (plus Gaussian noise).
    """
    if isinstance(adc_pin, Pin):
        adc_pin = adc_pin._id
    if isinstance(pwm_pin, Pin):
        pwm_pin = pwm_pin._id
    channel = adc_pin - 26 if adc_pin >= 26 else adc_pin
    plant = _Plant(pwm_pin, update, output, state, max(1, int(dt_ms * 1000)))
    _world.plants[channel] = plant

    def volts(t, plant=plant):
        plant.advance()
        return plant.output(plant.state)

    _world.adc_sources[channel] = (volts, noise)


def _plant(adc_pin):
    if isinstance(adc_pin, Pin):
        adc_pin = adc_pin._id
    plant = _world.plants[adc_pin - 26 if adc_pin >= 26 else adc_pin]
    plant.advance()
    return plant


def plant_state(adc_pin):
    """The simulated plant's state now."""
    return _plant(adc_pin).state


def plant_history(adc_pin):
    """[(time_ms, state), ...] at every step of the simulated plant."""
    return list(_plant(adc_pin).history)


# ------------------------------------------------------------------ time additions


def sleep_ms(ms):
    _advance(int(ms) * 1000)


def sleep_us(us):
    _advance(int(us))


def ticks_ms():
    _tick()
    return (_world.now_us // 1000) & 0x3FFFFFFF


def ticks_us():
    _tick()
    return _world.now_us & 0x3FFFFFFF


def ticks_cpu():
    return ticks_us()


def ticks_add(ticks, delta):
    return (ticks + delta) & 0x3FFFFFFF


def ticks_diff(end, start):
    half = 0x40000000 // 2
    return ((end - start + half) & 0x3FFFFFFF) - half


# ------------------------------------------------------------------ install the modules


def _install():
    g = globals()
    machine = _types.ModuleType("machine", "Simulated MicroPython machine module (Raspberry Pi Pico)")
    for name in ("Pin", "Signal", "PWM", "ADC", "I2C", "SoftI2C", "UART", "Timer", "WDT", "freq", "unique_id",
                 "lightsleep", "deepsleep", "idle", "disable_irq", "enable_irq", "reset_cause"):
        setattr(machine, name, g[name])

    def machine_reset():
        raise SystemExit("machine.reset(): the board would restart here")

    machine.reset = machine_reset

    sim = _types.ModuleType("pico_sim", "Control the simulated Raspberry Pi Pico (not part of MicroPython)")
    for name in ("reset", "now_ms", "history", "level", "waveform", "press", "set_input", "set_adc",
                 "set_core_temperature", "set_temperature", "set_acceleration", "add_i2c_device",
                 "remove_i2c_device", "i2c_device", "uart_feed", "uart_output", "pwm_duty", "pwm_history",
                 "trace", "events", "I2CDevice", "TMP102", "MPU6050", "WatchdogReset",
                 "i2c_fault", "clear_i2c_faults", "set_i2c_wiring", "bus_trace", "bus_trace_text", "BusEvent",
                 "set_plant", "plant_state", "plant_history"):
        setattr(sim, name, g[name])

    upy = _types.ModuleType("micropython")
    upy.const = lambda x: x
    upy.schedule = lambda fn, arg: fn(arg)
    upy.alloc_emergency_exception_buf = lambda n: None
    upy.mem_info = lambda *a: print("stack: 532 out of 7936\nGC: total: 233024, used: 9248, free: 223776")
    upy.opt_level = lambda *a: 0

    for name in ("sleep_ms", "sleep_us", "ticks_ms", "ticks_us", "ticks_cpu", "ticks_add", "ticks_diff"):
        setattr(_time, name, g[name])

    import gc as _gc
    if not hasattr(_gc, "mem_free"):
        _gc.mem_free = lambda: 223_776
        _gc.mem_alloc = lambda: 9_248

    _sys.modules["machine"] = machine
    _sys.modules["pico_sim"] = sim
    _sys.modules["micropython"] = upy
    _sys.modules["utime"] = _time
    reset()


_install()
