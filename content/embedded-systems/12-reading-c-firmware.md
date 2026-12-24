---
title: Reading C firmware
summary: Most firmware, vendor SDKs and datasheet examples are written in C. Read headers, macros, stdint types, volatile registers, masks and bit-fields, interrupt handlers and vendor HAL patterns; spot the C bugs that bite embedded code; translate C behaviour exactly into tested Rust; and see how Rust calls C through bindgen.
minutes: 85
kind: lesson
language: rust
---

You've picked a pressure sensor for a ventilator's flow module. Its datasheet explains the registers, and then, for the part that matters most (turning raw readings into a pressure), it says "use the following compensation code" and prints thirty lines of C. The chip vendor's SDK for your microcontroller is C. The legacy firmware you're asked to extend is C. The RTOS is C. Even if every line you write is Rust, you will **read** C every week of an embedded career, and most embedded job adverts still ask for C, often C++ too.

This lesson won't make you a C programmer. It teaches you to read firmware C accurately, which is a narrower skill: the dozen idioms that fill every vendor header, the places where C quietly does something other than what it appears to say, and how to carry the exact behaviour across to Rust, with tests that prove the translation. C code here is shown, not run; the Rust runs, and the exercises are graded.

## Headers and the preprocessor

A C project is split into `.c` files (code) and `.h` **header** files (declarations that other files `#include`). Before the compiler sees any code, the **preprocessor** pastes headers in and expands macros. A typical vendor header for a UART looks like this:

```c
#ifndef UART_H                      /* include guard: paste this file only once */
#define UART_H

#include <stdint.h>                 /* uint8_t, int16_t, uint32_t: fixed-width integers */

#define UART_BAUD_DEFAULT  115200u  /* a constant; the u suffix makes it unsigned */

#define UART_CR_UARTEN     (1u << 0)            /* bit 0: enable the UART */
#define UART_CR_TXE        (1u << 8)            /* bit 8: enable the transmitter */
#define UART_CR_RXE        (1u << 9)            /* bit 9: enable the receiver */

#define UART_LCRH_WLEN_Pos 5u                   /* a 2-bit field at bits 5..6 */
#define UART_LCRH_WLEN_Msk (0x3u << UART_LCRH_WLEN_Pos)
#define UART_LCRH_WLEN_8   (0x3u << UART_LCRH_WLEN_Pos)   /* 8 data bits */

typedef struct {
    volatile uint32_t DR;           /* 0x00 data register */
    volatile uint32_t RSR;          /* 0x04 receive status */
    uint32_t RESERVED[4];           /* 0x08 to 0x17: a gap in the register map */
    volatile uint32_t FR;           /* 0x18 flags */
    /* ... */
} UART_TypeDef;

#define UART0  ((UART_TypeDef *) 0x40034000u)   /* the registers live at this address */

void uart_init(UART_TypeDef *uart, uint32_t baud);
int  uart_write(UART_TypeDef *uart, const uint8_t *data, uint32_t len);

#endif
```

Read it the way you'd read a Rust module's public interface:

- **`#define NAME value`** is text substitution, not a typed constant. The Rust equivalent is `const UART_CR_TXE: u32 = 1 << 8;`. Parentheses around every macro body are not decoration: without them, `#define TWO_X x + x` turns `3 * TWO_X` into `3 * x + x`.
- **`stdint.h` types** map one to one: `uint8_t` is `u8`, `int16_t` is `i16`, `uint32_t` is `u32`. Plain `int` and `long` have sizes that depend on the platform (on a Cortex-M both are 32 bits), which is why firmware avoids them.
- **`_Pos` and `_Msk` pairs** describe a field inside a register: where it starts and which bits it covers. You'll use them constantly.
- **`typedef struct { volatile uint32_t ...; } X_TypeDef`** is a **register block**: a struct laid out exactly like the hardware's registers, with `RESERVED` padding for the gaps. Casting the base address to a pointer to it (`UART0`) lets code write `UART0->DR = byte;`. Vendors generate these headers from the same SVD files that Rust's PACs come from ([Registers, HALs and portable drivers](/learn/embedded-systems/registers-hals-and-drivers)), following Arm's CMSIS conventions.
- **Function declarations** with no body (`void uart_init(...)`) are promises that a `.c` file somewhere defines them.

## Masks and fields

Almost every register access in C is one of four bit operations, and they read the same in Rust:

```c
UART0->CR |= UART_CR_TXE | UART_CR_RXE;          /* set bits     */
UART0->CR &= ~UART_CR_UARTEN;                     /* clear a bit  */
if (UART0->FR & UART_FR_TXFF) { /* full */ }      /* test a bit   */
UART0->LCRH = (UART0->LCRH & ~UART_LCRH_WLEN_Msk) /* write a field: clear it, then OR in the value */
            | UART_LCRH_WLEN_8;
```

```rust
const UART_CR_UARTEN: u32 = 1 << 0;
const UART_CR_TXE: u32 = 1 << 8;
const UART_CR_RXE: u32 = 1 << 9;
const WLEN_POS: u32 = 5;
const WLEN_MSK: u32 = 0x3 << WLEN_POS;

fn set_field(reg: u32, mask: u32, pos: u32, value: u32) -> u32 {
    (reg & !mask) | ((value << pos) & mask)       // C's ~ is Rust's ! on integers
}

fn main() {
    let mut cr: u32 = 0x0000_0301;                // as read from the register
    cr &= !UART_CR_UARTEN;                        // disable before changing settings
    cr |= UART_CR_TXE | UART_CR_RXE;
    let lcrh = set_field(0x0000_0010, WLEN_MSK, WLEN_POS, 0b11);   // 8 data bits
    println!("CR = {cr:#010x}, LCRH = {lcrh:#010x}");
    println!("word length field = {}", (lcrh & WLEN_MSK) >> WLEN_POS);
}
```

Each `|=` and `&=` on a register is a **read-modify-write**: read the register, change some bits, write it back. If an interrupt handler modifies the same register between the read and the write, its change is lost: the same race as the bottle counter in [Timers, interrupts and state machines](/learn/embedded-systems/timers-and-interrupts). Many chips provide separate SET and CLEAR registers (the RP2040's `GPIO_OUT_SET` is one) precisely so that a single write changes bits atomically. When you see a vendor driver use `->BSRR` or `_SET` registers instead of `|=`, that's why.

### Bit-fields

C can also declare fields of a given number of bits inside a struct:

```c
typedef struct {
    uint32_t enable  : 1;
    uint32_t mode    : 3;
    uint32_t         : 4;      /* unused */
    uint32_t divider : 8;
} ctrl_bits_t;
```

It looks tidy, but C leaves the bit order, padding and access width of bit-fields to the compiler. Two compilers can lay the same struct out differently, and a bit-field write may be done as a byte access to a register that only accepts 32-bit writes. That's why vendor register headers use masks and shifts, and why bit-fields appear mostly in protocol structs inside one codebase. When you meet one, check the compiler's documentation (or the generated assembly) before assuming a layout. In Rust there are no bit-fields: you write the masks, or use a crate that generates them.

## volatile

`volatile` tells the C compiler that every read and write of a variable must really happen, in program order, because something outside the program can see or change it. Without it, the compiler may decide that a loop reading a status register over and over can read it once, since "nothing changes it":

```c
while (!(UART0->FR & UART_FR_TXFE)) { }   /* wait until the transmit FIFO is empty */
```

It needs `volatile` on `FR`, or the loop may never end. `volatile` is right for **memory-mapped registers** and for variables an interrupt handler changes. It does **not** make anything atomic, does not stop interrupts, and doesn't order accesses on multi-core chips. A `volatile uint32_t counter` incremented in both an interrupt and the main loop still loses counts. Rust has no `volatile` keyword: it has `core::ptr::read_volatile` and `write_volatile` for registers (wrapped by PACs, as you saw), and atomics or critical sections for sharing data with interrupts ([Interrupt-safe data and DMA](/learn/embedded-systems/interrupt-safe-data-and-dma)).

## Interrupt handlers and the vector table

In C firmware, an interrupt handler is an ordinary function with a special name:

```c
volatile uint32_t rx_count;

void UART0_IRQHandler(void)          /* the name the startup file's vector table expects */
{
    while (!(UART0->FR & UART_FR_RXFE)) {   /* while the receive FIFO isn't empty */
        ring_put(&rx_ring, (uint8_t) UART0->DR);
        rx_count++;
    }
}
```

The vendor's **startup file** declares a **vector table**: an array of function addresses, one per interrupt, with every entry pointing at a default handler that's marked `weak`. Defining a function with exactly that name replaces the default. Misspell it (`UART0_IRQHandle`) and nothing complains: the interrupt fires, the default handler runs (usually an infinite loop), and the device hangs. That's one of the first things to check when "the interrupt never fires" or "it locks up when data arrives". In Rust, the `#[interrupt]` attribute of the PAC checks the name at compile time.

## Vendor HAL patterns

Vendor hardware abstraction layers (ST's STM32 HAL, NXP's MCUXpresso SDK, Espressif's ESP-IDF, the Raspberry Pi Pico SDK) look different, but share a style:

```c
HAL_StatusTypeDef status;
uint8_t buf[2];

status = HAL_I2C_Mem_Read(&hi2c1,              /* a "handle": a struct describing the peripheral */
                          0x48 << 1,           /* ST's HAL wants the 7-bit address shifted left */
                          0x00, I2C_MEMADD_SIZE_8BIT,
                          buf, sizeof buf,     /* the result goes into a buffer you pass in */
                          10);                 /* timeout in ms */
if (status != HAL_OK) {
    /* HAL_ERROR, HAL_BUSY or HAL_TIMEOUT */
}
```

- **Handles**: a struct holding a peripheral's configuration and state, passed by pointer to every call.
- **Status codes** instead of exceptions: every call returns `HAL_OK` or an error, and **nothing forces the caller to check it**. Unchecked status codes are one of the most common bugs in C firmware.
- **Out-parameters**: results are written into memory the caller passes in, with the length as a separate argument. Pass the wrong length and the function writes past the end of your buffer.
- **Callbacks**: `HAL_UART_RxCpltCallback()` and friends, weak functions you override, called from interrupt context, with all the rules of interrupt handlers.
- **Quirks in the documentation**: ST's HAL takes the 7-bit I2C address shifted left by one, as above; other SDKs take it unshifted. Reading the vendor's comment above each function is not optional.

The Rust equivalents are `Result` (which the compiler warns you about if you ignore it), slices (which carry their length), and ownership of the peripheral instead of a shared handle.

## The C bugs that bite firmware

These are the ones to look for when reviewing or porting C:

| Bug | What it looks like | What happens |
| --- | --- | --- |
| Integer promotion | `uint8_t a = 200, b = 100; if (a + b > 255)` | `a + b` is computed as `int` (300), so the test is true, though an 8-bit sum would wrap to 44 |
| `~` on a small type | `uint16_t r = ~u8_value;` | promoted to `int` first, so the top byte of `r` is `0xFF`, not `0x00` |
| Signed overflow | `int32_t x = INT32_MAX; x + 1` | undefined behaviour: the compiler may assume it never happens and remove your check |
| Shifts | `1 << 31` on a 32-bit `int`; `x >> n` on a negative `x` | undefined, or implementation-defined; write `1u << 31` |
| Buffer overrun | `char name[8]; strcpy(name, input);` | writes past the array: corrupts the stack, the classic security hole |
| `sizeof` a pointer | `void f(uint8_t buf[64]) { memset(buf, 0, sizeof buf); }` | an array parameter is a pointer: `sizeof buf` is 4, not 64 |
| Missing `volatile` | a flag set in an interrupt, polled in a loop | the loop never sees it change in an optimised build |
| Shared data race | `volatile` counter changed by an ISR and by `main` | lost updates; `volatile` isn't atomic |
| Unchecked status | `HAL_I2C_Mem_Read(...);` with no `if` | garbage in `buf` used as a measurement |
| Macro side effects | `#define MAX(a, b) ((a) > (b) ? (a) : (b))` then `MAX(i++, j)` | `i` incremented twice |

The first two are the ones that make "correct-looking" translations wrong, and they're easy to reproduce in Rust, where conversions are always explicit:

```rust
fn main() {
    // C: uint8_t sum = 0xA5;  uint16_t r = ~sum;
    let sum: u8 = 0xA5;
    let as_c_does = !(sum as i32) as u16;   // promote to int, invert all 32 bits, keep 16
    let literal = (!sum) as u16;            // invert 8 bits, then widen: NOT what C does
    println!("C gives {as_c_does:#06x}; a literal translation gives {literal:#06x}");

    // C: uint8_t a = 200, b = 100;  int total = a + b;  uint8_t stored = a + b;
    let (a, b): (u8, u8) = (200, 100);
    let total = a as i32 + b as i32;        // computed as int: 300
    let stored = a.wrapping_add(b);         // stored back into 8 bits: wraps to 44
    println!("as int: {total}, stored in a uint8_t: {stored}");
}
```

The rule for translating: decide, for every expression, **what width C computes it in** (usually `int`, 32 bits on a Cortex-M, whenever the operands are smaller) and **where it gets truncated** (on assignment or a cast). Then write that explicitly in Rust. When C wraps on purpose, use `wrapping_add` and friends; a plain `+` would panic in a debug build.

Industry's answer to this list is coding standards. **MISRA C**, used across automotive, medical and industrial firmware, restricts C to a subset that avoids most of these traps (no implicit narrowing, no unchecked return values, no dynamic memory, and so on), checked by static analysis tools. CERT C is a similar standard focused on security.

## Worked case: porting a sensor's compensation code

The ventilator's pressure module uses a Bosch BMP280 for its absolute pressure and temperature readings. Its datasheet gives the temperature compensation in C, using integer arithmetic so it runs on chips without a floating-point unit:

```c
// From the BMP280 datasheet: returns temperature in 0.01 °C ("5123" is 51.23 °C).
// t_fine carries a fine temperature value on to the pressure calculation.
BMP280_S32_t t_fine;
BMP280_S32_t bmp280_compensate_T_int32(BMP280_S32_t adc_T)
{
    BMP280_S32_t var1, var2, T;
    var1 = ((((adc_T>>3) - ((BMP280_S32_t)dig_T1<<1))) * ((BMP280_S32_t)dig_T2)) >> 11;
    var2 = (((((adc_T>>4) - ((BMP280_S32_t)dig_T1)) * ((adc_T>>4) - ((BMP280_S32_t)dig_T1))) >> 12) *
            ((BMP280_S32_t)dig_T3)) >> 14;
    t_fine = var1 + var2;
    T = (t_fine * 5 + 128) >> 8;
    return T;
}
```

Reading it carefully:

- `BMP280_S32_t` is the datasheet's name for a signed 32-bit integer: `i32`.
- `dig_T1` is an **unsigned** 16-bit calibration value, and `dig_T2`, `dig_T3` are **signed** 16-bit values, read from the chip's memory at manufacture. Each is cast to 32-bit signed before use, so the arithmetic happens in `i32`.
- `>>` on a negative signed value is implementation-defined in C; on every compiler used for these chips it's an **arithmetic** shift (it keeps the sign), which is what Rust's `>>` on `i32` does.
- `t_fine` is a **global** that this function sets and the pressure function reads: a hidden dependency. A Rust port should return it, not hide it.
- The function never overflows `i32` over the sensor's range: the formula was designed for that. A port that "simplifies" the order of operations can break that guarantee.

The datasheet also prints a worked example: with `dig_T1 = 27504`, `dig_T2 = 26435`, `dig_T3 = -1000` and a raw reading `adc_T = 519888`, the result is `t_fine = 128422` and a temperature of 25.08 °C. That's a free test vector, and the first thing to check a port against:

```rust
/// Bosch BMP280 temperature compensation, from the datasheet's C, returning
/// (temperature in 0.01 °C, t_fine) instead of hiding t_fine in a global.
fn compensate_t(adc_t: i32, dig_t1: u16, dig_t2: i16, dig_t3: i16) -> (i32, i32) {
    let t1 = dig_t1 as i32;
    let var1 = (((adc_t >> 3) - (t1 << 1)) * dig_t2 as i32) >> 11;
    let var2 = (((((adc_t >> 4) - t1) * ((adc_t >> 4) - t1)) >> 12) * dig_t3 as i32) >> 14;
    let t_fine = var1 + var2;
    ((t_fine * 5 + 128) >> 8, t_fine)
}

fn main() {
    let (t, t_fine) = compensate_t(519888, 27504, 26435, -1000);
    println!("t_fine = {t_fine}, T = {}.{:02} °C", t / 100, t % 100);
    assert_eq!((t, t_fine), (2508, 128422), "doesn't match the datasheet's example");
}
```

It matches the datasheet. The port then gets more test vectors from the C itself: compile the vendor's C on a laptop, feed both versions the same few thousand inputs (including the extremes of the sensor's range), and compare every output. That **differential test** is how teams port C with confidence, and it's what catches a promotion or sign mistake in the one corner the datasheet example doesn't cover.

## Calling C from Rust: FFI and bindgen

Often you don't port the C at all: you call it. The vendor's Wi-Fi stack, a certified safety library, or a codec may only exist as C. Rust calls C functions through `extern "C"` declarations, as in [Unsafe Rust and FFI](/learn/professional-rust/unsafe-and-ffi). Writing those declarations by hand for a vendor SDK with hundreds of functions and structs is error-prone, so tools generate them:

- **bindgen** reads C headers (using the Clang compiler's parser) and generates Rust declarations: `extern "C"` functions, `#[repr(C)]` structs with the same layout, constants for `#define`d numbers, and type aliases. It usually runs from a `build.rs` script, so the bindings always match the headers you build against.
- **cbindgen** goes the other way, generating a C header for a Rust library that C code calls.

What bindgen generates is a faithful, **unsafe** mirror of the C API: raw pointers, status codes as integers, no lifetimes. The real work is the thin **safe wrapper** you write on top, which turns pointers and lengths into slices, status codes into `Result`, handles into owned values, and the C documentation's rules ("the buffer must stay valid until the callback") into types the compiler checks. A typical shape:

```rust static
// Generated by bindgen from the vendor's header (abridged):
//   pub fn HAL_I2C_Mem_Read(hi2c: *mut I2C_HandleTypeDef, DevAddress: u16, MemAddress: u16,
//                           MemAddSize: u16, pData: *mut u8, Size: u16, Timeout: u32)
//                           -> HAL_StatusTypeDef;

pub fn read_register(bus: &mut I2cHandle, addr7: u8, reg: u8, buf: &mut [u8]) -> Result<(), HalError> {
    let len = u16::try_from(buf.len()).map_err(|_| HalError::TooLong)?;
    // SAFETY: the handle is initialised and owned by `bus`; `buf` is valid for `len` bytes
    // for the whole call, which doesn't keep the pointer afterwards.
    let status = unsafe {
        HAL_I2C_Mem_Read(bus.raw(), (addr7 as u16) << 1, reg as u16, 1, buf.as_mut_ptr(), len, 10)
    };
    HalError::check(status)
}
```

This needs the vendor's SDK and a cross-compiler, so it's shown, not run. The last exercise below builds exactly this kind of wrapper around a fake vendor function you can test.

## Common mistakes

- **Translating the syntax instead of the behaviour**: `~x` becomes `!x` on the wrong width; `a + b` on bytes becomes a `u8` addition that C never did.
- **Assuming C's `int` is the same everywhere.** It's 32 bits on Cortex-M, but 16 bits on some small microcontrollers (AVR, MSP430), where vendor code written for them overflows differently.
- **Trusting bit-field layouts** across compilers.
- **Treating `volatile` as thread-safe.**
- **Porting without test vectors.** The datasheet's example is the minimum; a differential test against the original C is the standard.
- **Hiding unsafe C calls everywhere** instead of in one small, reviewed wrapper module.

## How it's done at work

Most embedded teams work in C or C++, many with MISRA rules enforced by static analysis in their CI. Teams adopting Rust usually do it incrementally: a new module, a parser that handles untrusted input, or a driver, written in Rust behind a C interface, with the vendor SDK still in C underneath. Code review of C firmware focuses on exactly the table above: widths and conversions, buffer lengths, `volatile` and sharing with interrupts, and every unchecked return value. When reading a large vendor codebase, engineers start from the startup file and `main`, follow the initialisation of the one peripheral they care about, and keep the reference manual open at that peripheral's register chapter.

## Practice

:::exercise emb-rs-c-fields Masks and fields from a C header
Port this from a vendor header to Rust:

```c
#define UART_CR_UARTEN      (1u << 0)
#define UART_CR_TXE         (1u << 8)
#define UART_CR_RXE         (1u << 9)
#define UART_LCRH_WLEN_Pos  5u
#define UART_LCRH_WLEN_Msk  (0x3u << UART_LCRH_WLEN_Pos)

static inline uint32_t set_field(uint32_t reg, uint32_t msk, uint32_t pos, uint32_t val)
{ return (reg & ~msk) | ((val << pos) & msk); }

static inline uint32_t get_field(uint32_t reg, uint32_t msk, uint32_t pos)
{ return (reg & msk) >> pos; }
```

Write the five constants (`UART_CR_UARTEN`, `UART_CR_TXE`, `UART_CR_RXE`, `UART_LCRH_WLEN_POS`, `UART_LCRH_WLEN_MSK`, all `u32`), `set_field`, `get_field`, and `enable_tx_rx(cr: u32) -> u32`, which returns the control register value with the transmitter and receiver enabled and **every other bit unchanged**.

@@starter
// constants here

fn set_field(reg: u32, msk: u32, pos: u32, val: u32) -> u32 {
    todo!()
}

fn get_field(reg: u32, msk: u32, pos: u32) -> u32 {
    todo!()
}

fn enable_tx_rx(cr: u32) -> u32 {
    todo!()
}

@@solution
const UART_CR_UARTEN: u32 = 1 << 0;
const UART_CR_TXE: u32 = 1 << 8;
const UART_CR_RXE: u32 = 1 << 9;
const UART_LCRH_WLEN_POS: u32 = 5;
const UART_LCRH_WLEN_MSK: u32 = 0x3 << UART_LCRH_WLEN_POS;

fn set_field(reg: u32, msk: u32, pos: u32, val: u32) -> u32 {
    (reg & !msk) | ((val << pos) & msk)
}

fn get_field(reg: u32, msk: u32, pos: u32) -> u32 {
    (reg & msk) >> pos
}

fn enable_tx_rx(cr: u32) -> u32 {
    cr | UART_CR_TXE | UART_CR_RXE
}

@@tests
/// The constants have the header's values
#[test]
fn constants() {
    assert_eq!(UART_CR_UARTEN, 0x001);
    assert_eq!(UART_CR_TXE, 0x100);
    assert_eq!(UART_CR_RXE, 0x200);
    assert_eq!(UART_LCRH_WLEN_MSK, 0x60);
}

/// set_field replaces only the field's bits
#[test]
fn set_field_keeps_other_bits() {
    assert_eq!(set_field(0xFFFF_FF9F, UART_LCRH_WLEN_MSK, UART_LCRH_WLEN_POS, 0b10), 0xFFFF_FFDF);
    assert_eq!(set_field(0x0000_0070, UART_LCRH_WLEN_MSK, UART_LCRH_WLEN_POS, 0b00), 0x0000_0010);
}

/// A value too wide for the field is cut to the field, as the C does
#[test]
fn set_field_masks_the_value() {
    assert_eq!(set_field(0, UART_LCRH_WLEN_MSK, UART_LCRH_WLEN_POS, 0b111), 0x60);
}

/// get_field reads the field back
#[test]
fn get_field_reads() {
    assert_eq!(get_field(0x0000_0070, UART_LCRH_WLEN_MSK, UART_LCRH_WLEN_POS), 0b11);
    assert_eq!(get_field(0xFFFF_FFDF, UART_LCRH_WLEN_MSK, UART_LCRH_WLEN_POS), 0b10);
}

/// Enabling TX and RX leaves the enable bit and everything else alone
#[test]
fn enable_keeps_bits() {
    assert_eq!(enable_tx_rx(0x0000_0001), 0x0000_0301);
    assert_eq!(enable_tx_rx(0x8000_0000), 0x8000_0300);
    assert_eq!(enable_tx_rx(0x0000_0300), 0x0000_0300);
}

@@hint
C's `~` on an integer is Rust's `!`. Everything else (`|`, `&`, `<<`, `>>`) is spelled the same.
:::

:::exercise emb-rs-c-promotion Reproduce C's arithmetic exactly
A legacy infusion-pump controller sends status frames with this checksum, and your new Rust module must produce identical values:

```c
uint16_t frame_check(const uint8_t *buf, size_t len)
{
    uint8_t sum = 0;
    for (size_t i = 0; i < len; i++) {
        sum += buf[i];                    /* stored in 8 bits: wraps at 256 */
    }
    return (uint16_t) ~sum;               /* sum is promoted to int before ~ */
}

int16_t pressure_raw(const uint8_t *buf)  /* big-endian, two's complement */
{
    return (int16_t) ((buf[0] << 8) | buf[1]);
}
```

Write `frame_check(buf: &[u8]) -> u16` and `pressure_raw(buf: &[u8; 2]) -> i16` with exactly the C behaviour (on a 32-bit `int`), and no panics in a debug build.

@@starter
fn frame_check(buf: &[u8]) -> u16 {
    todo!()
}

fn pressure_raw(buf: &[u8; 2]) -> i16 {
    todo!()
}

@@solution
fn frame_check(buf: &[u8]) -> u16 {
    let mut sum: u8 = 0;
    for &b in buf {
        sum = sum.wrapping_add(b);
    }
    !(sum as i32) as u16
}

fn pressure_raw(buf: &[u8; 2]) -> i16 {
    i16::from_be_bytes(*buf)
}

@@tests
/// An empty frame: ~0 as int, truncated to 16 bits, is 0xFFFF
#[test]
fn empty() {
    assert_eq!(frame_check(&[]), 0xFFFF);
}

/// The top byte is 0xFF, because ~ worked on a promoted int
#[test]
fn promotion() {
    assert_eq!(frame_check(&[0xA5]), 0xFF5A);
    assert_eq!(frame_check(&[0x01, 0x02, 0x03]), 0xFFF9);
}

/// The 8-bit sum wraps around without panicking
#[test]
fn wraps() {
    assert_eq!(frame_check(&[200, 100]), 0xFF00 | (!44u8) as u16);
    assert_eq!(frame_check(&[0xFF; 300]), 0xFF00 | (!(0u8.wrapping_sub(44))) as u16);
}

/// Big-endian two's complement
#[test]
fn raw_values() {
    assert_eq!(pressure_raw(&[0x12, 0x34]), 0x1234);
    assert_eq!(pressure_raw(&[0xFF, 0xF0]), -16);
    assert_eq!(pressure_raw(&[0x80, 0x00]), i16::MIN);
}

@@hint
Use `wrapping_add` for the 8-bit sum. For the return value, do what C does in order: widen to `i32`, invert, then cast to `u16`.

@@hint
`(buf[0] << 8) | buf[1]` builds a big-endian value, and the cast to `int16_t` reinterprets it as signed: `i16::from_be_bytes`.
:::

:::exercise emb-rs-bmp280 Port the BMP280 temperature driver
Complete the ventilator's BMP280 temperature reading in Rust. The C driver does three things:

```c
/* calibration: 6 bytes read from registers 0x88..0x8D, little-endian */
dig_T1 = (uint16_t) (cal[1] << 8 | cal[0]);
dig_T2 = (int16_t)  (cal[3] << 8 | cal[2]);
dig_T3 = (int16_t)  (cal[5] << 8 | cal[4]);

/* the raw reading: 20 bits from registers 0xFA (msb), 0xFB (lsb), 0xFC (xlsb, top 4 bits) */
adc_T = (int32_t) (((uint32_t) msb << 12) | ((uint32_t) lsb << 4) | ((uint32_t) xlsb >> 4));
```

and then the datasheet's `bmp280_compensate_T_int32` from the lesson. Write:

- `Calibration::from_bytes(cal: &[u8; 6]) -> Calibration`, filling `t1: u16`, `t2: i16`, `t3: i16`;
- `raw_temperature(msb: u8, lsb: u8, xlsb: u8) -> i32`;
- `Calibration::compensate(&self, adc_t: i32) -> (i32, i32)`: (temperature in 0.01 °C, `t_fine`), exactly as the C.

@@starter
struct Calibration {
    t1: u16,
    t2: i16,
    t3: i16,
}

impl Calibration {
    fn from_bytes(cal: &[u8; 6]) -> Calibration {
        todo!()
    }

    fn compensate(&self, adc_t: i32) -> (i32, i32) {
        todo!()
    }
}

fn raw_temperature(msb: u8, lsb: u8, xlsb: u8) -> i32 {
    todo!()
}

@@solution
struct Calibration {
    t1: u16,
    t2: i16,
    t3: i16,
}

impl Calibration {
    fn from_bytes(cal: &[u8; 6]) -> Calibration {
        Calibration {
            t1: u16::from_le_bytes([cal[0], cal[1]]),
            t2: i16::from_le_bytes([cal[2], cal[3]]),
            t3: i16::from_le_bytes([cal[4], cal[5]]),
        }
    }

    fn compensate(&self, adc_t: i32) -> (i32, i32) {
        let t1 = self.t1 as i32;
        let var1 = (((adc_t >> 3) - (t1 << 1)) * self.t2 as i32) >> 11;
        let var2 = (((((adc_t >> 4) - t1) * ((adc_t >> 4) - t1)) >> 12) * self.t3 as i32) >> 14;
        let t_fine = var1 + var2;
        ((t_fine * 5 + 128) >> 8, t_fine)
    }
}

fn raw_temperature(msb: u8, lsb: u8, xlsb: u8) -> i32 {
    (((msb as u32) << 12) | ((lsb as u32) << 4) | ((xlsb as u32) >> 4)) as i32
}

@@tests
/// The datasheet's calibration values, as the chip stores them
const DATASHEET: [u8; 6] = [0x70, 0x6B, 0x43, 0x67, 0x18, 0xFC];

/// Calibration bytes are little-endian; T2 and T3 are signed
#[test]
fn calibration() {
    let c = Calibration::from_bytes(&DATASHEET);
    assert_eq!((c.t1, c.t2, c.t3), (27504, 26435, -1000));
}

/// The 20-bit raw reading is assembled from three registers
#[test]
fn raw() {
    assert_eq!(raw_temperature(0x7E, 0xED, 0x00), 519888);
    assert_eq!(raw_temperature(0x65, 0x51, 0x80), 415000);
    assert_eq!(raw_temperature(0xFF, 0xFF, 0xF0), 0xFFFFF);
}

/// The datasheet's worked example: t_fine 128422, 25.08 °C
#[test]
fn datasheet_example() {
    let c = Calibration::from_bytes(&DATASHEET);
    assert_eq!(c.compensate(519888), (2508, 128422));
}

/// Below zero (arithmetic shifts keep the sign) and warmer readings
#[test]
fn other_readings() {
    let c = Calibration::from_bytes(&DATASHEET);
    assert_eq!(c.compensate(415000), (-791, -40477));
    assert_eq!(c.compensate(600000), (5011, 256562));
}

/// A different chip's calibration, end to end
#[test]
fn another_chip() {
    let c = Calibration::from_bytes(&[0x60, 0x6D, 0x90, 0x65, 0x32, 0x00]);
    assert_eq!(c.compensate(raw_temperature(0x7A, 0x12, 0x00)), (1612, 82526));
}

@@hint
`u16::from_le_bytes([cal[0], cal[1]])` and `i16::from_le_bytes(...)` replace the C shifts and casts.

@@hint
In `compensate`, convert `t1`, `t2` and `t3` to `i32` first, exactly where the C casts them, and keep the operations in the same order.
:::

:::exercise emb-rs-hal-wrapper A safe wrapper around a vendor call
bindgen has turned the vendor's I2C read into the declaration below (in the starter, with a fake body so it runs here). Like ST's HAL, it takes the 7-bit address **shifted left by one**, writes `size` bytes through a raw pointer, and returns a status code: `HAL_OK` (0), `HAL_ERROR` (1), `HAL_BUSY` (2) or `HAL_TIMEOUT` (3).

Write the safe wrapper `read_u16(bus: &mut FakeBus, addr7: u8, reg: u8) -> Result<u16, HalError>`:

- If `addr7 > 0x7F`, return `Err(HalError::InvalidAddress)` without calling the HAL.
- Call `hal_i2c_mem_read` with the shifted address, the register, a 2-byte buffer, `size` 2 and a timeout of 10 ms. Call it inside an `unsafe` block with a `// SAFETY:` comment saying why the pointer is valid.
- `HAL_OK`: return the two bytes as a big-endian `u16`.
- `HAL_BUSY`: try again, making **at most 3 calls** in all; still busy after the third: `Err(HalError::Busy)`.
- `HAL_ERROR`: `Err(HalError::Bus)`. `HAL_TIMEOUT`: `Err(HalError::Timeout)`, without retrying. Any other code: `Err(HalError::Unknown(code))`.

@@starter
pub const HAL_OK: i32 = 0;
pub const HAL_ERROR: i32 = 1;
pub const HAL_BUSY: i32 = 2;
pub const HAL_TIMEOUT: i32 = 3;

/// Stands in for the vendor's I2C peripheral so this runs on a laptop.
pub struct FakeBus {
    pub statuses: Vec<i32>,              // the status each call returns, in order
    pub data: [u8; 2],                   // what a successful read returns
    pub calls: Vec<(u16, u16, u16, u32)>, // (dev_address, mem_address, size, timeout) per call
}

impl FakeBus {
    /// Mirrors HAL_I2C_Mem_Read(handle, DevAddress, MemAddress, ..., pData, Size, Timeout).
    ///
    /// # Safety
    /// `data` must be valid for writes of `size` bytes.
    pub unsafe fn hal_i2c_mem_read(&mut self, dev_address: u16, mem_address: u16, data: *mut u8, size: u16, timeout: u32) -> i32 {
        self.calls.push((dev_address, mem_address, size, timeout));
        let status = if self.statuses.is_empty() { HAL_OK } else { self.statuses.remove(0) };
        if status == HAL_OK {
            let n = (size as usize).min(self.data.len());
            // SAFETY: the caller promised `data` is valid for `size` bytes, and n <= size.
            unsafe { core::ptr::copy_nonoverlapping(self.data.as_ptr(), data, n) };
        }
        status
    }
}

#[derive(Debug, PartialEq)]
pub enum HalError {
    InvalidAddress,
    Bus,
    Busy,
    Timeout,
    Unknown(i32),
}

pub fn read_u16(bus: &mut FakeBus, addr7: u8, reg: u8) -> Result<u16, HalError> {
    todo!()
}

@@solution
pub const HAL_OK: i32 = 0;
pub const HAL_ERROR: i32 = 1;
pub const HAL_BUSY: i32 = 2;
pub const HAL_TIMEOUT: i32 = 3;

/// Stands in for the vendor's I2C peripheral so this runs on a laptop.
pub struct FakeBus {
    pub statuses: Vec<i32>,              // the status each call returns, in order
    pub data: [u8; 2],                   // what a successful read returns
    pub calls: Vec<(u16, u16, u16, u32)>, // (dev_address, mem_address, size, timeout) per call
}

impl FakeBus {
    /// Mirrors HAL_I2C_Mem_Read(handle, DevAddress, MemAddress, ..., pData, Size, Timeout).
    ///
    /// # Safety
    /// `data` must be valid for writes of `size` bytes.
    pub unsafe fn hal_i2c_mem_read(&mut self, dev_address: u16, mem_address: u16, data: *mut u8, size: u16, timeout: u32) -> i32 {
        self.calls.push((dev_address, mem_address, size, timeout));
        let status = if self.statuses.is_empty() { HAL_OK } else { self.statuses.remove(0) };
        if status == HAL_OK {
            let n = (size as usize).min(self.data.len());
            // SAFETY: the caller promised `data` is valid for `size` bytes, and n <= size.
            unsafe { core::ptr::copy_nonoverlapping(self.data.as_ptr(), data, n) };
        }
        status
    }
}

#[derive(Debug, PartialEq)]
pub enum HalError {
    InvalidAddress,
    Bus,
    Busy,
    Timeout,
    Unknown(i32),
}

pub fn read_u16(bus: &mut FakeBus, addr7: u8, reg: u8) -> Result<u16, HalError> {
    if addr7 > 0x7F {
        return Err(HalError::InvalidAddress);
    }
    let mut buf = [0u8; 2];
    for _ in 0..3 {
        // SAFETY: `buf` is a local 2-byte array, valid for writes of 2 bytes for the whole
        // call, and the HAL doesn't keep the pointer after it returns.
        let status = unsafe { bus.hal_i2c_mem_read((addr7 as u16) << 1, reg as u16, buf.as_mut_ptr(), 2, 10) };
        match status {
            HAL_OK => return Ok(u16::from_be_bytes(buf)),
            HAL_BUSY => continue,
            HAL_ERROR => return Err(HalError::Bus),
            HAL_TIMEOUT => return Err(HalError::Timeout),
            other => return Err(HalError::Unknown(other)),
        }
    }
    Err(HalError::Busy)
}

@@tests
fn bus(statuses: Vec<i32>) -> FakeBus {
    FakeBus { statuses, data: [0x12, 0x34], calls: Vec::new() }
}

/// A good read: big-endian value, shifted address, 2 bytes, 10 ms
#[test]
fn reads() {
    let mut b = bus(vec![HAL_OK]);
    assert_eq!(read_u16(&mut b, 0x48, 0x05), Ok(0x1234));
    assert_eq!(b.calls, vec![(0x90, 0x05, 2, 10)]);
}

/// Busy twice, then OK: three calls
#[test]
fn retries_busy() {
    let mut b = bus(vec![HAL_BUSY, HAL_BUSY, HAL_OK]);
    assert_eq!(read_u16(&mut b, 0x48, 0), Ok(0x1234));
    assert_eq!(b.calls.len(), 3);
}

/// Busy three times: give up after exactly three calls
#[test]
fn busy_gives_up() {
    let mut b = bus(vec![HAL_BUSY, HAL_BUSY, HAL_BUSY, HAL_OK]);
    assert_eq!(read_u16(&mut b, 0x48, 0), Err(HalError::Busy));
    assert_eq!(b.calls.len(), 3);
}

/// Errors and timeouts are reported at once, without retrying
#[test]
fn errors() {
    let mut b = bus(vec![HAL_ERROR, HAL_OK]);
    assert_eq!(read_u16(&mut b, 0x48, 0), Err(HalError::Bus));
    assert_eq!(b.calls.len(), 1);
    let mut b = bus(vec![HAL_TIMEOUT, HAL_OK]);
    assert_eq!(read_u16(&mut b, 0x48, 0), Err(HalError::Timeout));
    assert_eq!(b.calls.len(), 1);
    let mut b = bus(vec![7]);
    assert_eq!(read_u16(&mut b, 0x48, 0), Err(HalError::Unknown(7)));
}

/// An 8-bit address is refused before touching the bus
#[test]
fn invalid_address() {
    let mut b = bus(vec![]);
    assert_eq!(read_u16(&mut b, 0x90, 0), Err(HalError::InvalidAddress));
    assert!(b.calls.is_empty());
}

@@hint
A `for _ in 0..3` loop around the call; inside, `match status { HAL_OK => return Ok(...), HAL_BUSY => continue, ... }`. After the loop, every attempt was busy.

@@hint
`buf.as_mut_ptr()` gives the `*mut u8` for a local `[0u8; 2]`, and `(addr7 as u16) << 1` is the address ST-style HALs expect.
:::

:::quiz emb-c-quiz Check your judgement
? Vendor C polls a status register in a loop and works in a debug build, but hangs forever with optimisation on. What do you suspect?
- [ ] A compiler bug
- [x] The register (or flag) isn't declared `volatile`, so the optimiser reads it once and loops on the stale value
- [ ] The loop needs a delay
> `volatile` forces every access to really happen. It's needed for registers and for flags changed by interrupts.

? A `volatile uint32_t` counter is incremented in an interrupt handler and reset in `main`. Is it safe?
- [ ] Yes: `volatile` makes the accesses atomic
- [x] No: `volatile` prevents caching, but a read-modify-write in `main` can still be interrupted between its read and its write
- [ ] Yes, on a 32-bit chip
> Use a critical section or an atomic operation for anything more than a single read or write.

? You port `uint16_t r = ~checksum8;` to Rust as `let r = !checksum8 as u16;`. The tests against the old firmware fail. Why?
- [ ] Rust's `!` isn't bitwise
- [x] C promotes the 8-bit value to `int` before `~`, so the top byte of the C result is 0xFF; the Rust inverts only 8 bits
- [ ] The cast should be `as i16`
> Find the width C computes in, then write it explicitly: `!(checksum8 as i32) as u16`.

? Your team wants to use a certified C safety library from Rust. What's the sensible approach?
- [ ] Rewrite it in Rust first
- [x] Generate bindings with bindgen, and wrap the unsafe calls in a small safe Rust module with tests
- [ ] Call it through a shell command
> The certification belongs to the C code; the Rust wrapper's job is to make misuse impossible from the Rust side.

? A datasheet's C compensation code keeps an intermediate value in a global variable used by another function. What do you do in the Rust port?
- [ ] Use a `static mut`, to match the C exactly
- [x] Return it from the first function and pass it to the second, so the dependency is visible and testable
- [ ] Recompute it inside the second function from scratch
> Port the behaviour, not the structure: hidden state becomes an explicit value.
:::

## What's next

You can read the C around you and carry its behaviour into Rust with tests. [Interrupt-safe data and DMA](/learn/embedded-systems/interrupt-safe-data-and-dma) returns to the problem that both languages share, and that `volatile` doesn't solve: sharing data safely between interrupts, the main loop and hardware that moves data on its own.
