---
title: Bootloaders, updates and device security
summary: Update firmware in the field without bricking devices or letting attackers in. The boot flow, flash erase and program rules, A/B slots, swaps, trial boots and rollback, power loss at every step, CRCs versus signatures, anti-rollback, secure boot and debug-port locking, secrets on devices, embassy-boot and MCUboot, and the ways updates fail.
minutes: 90
kind: lesson
language: rust
---

A company sells irrigation controllers to farms: a microcontroller that opens and closes water valves on a schedule, with a cellular modem. There are 8,000 in the field, many an hour's drive from the nearest road. A bug is found in the valve timing, and the fix must go out. Think about what can happen during that update. Power fails halfway through writing the new firmware, because a farmer switches off the pump circuit. The download is cut short by a weak signal. The new version has a bug that only appears on hardware revision C, and crashes at start-up. And somebody who has bought one controller to take apart works out how to send it, and then everyone else's, firmware of their own.

Each of these has bricked real fleets or let real attackers in. The answer is a small piece of code that runs before your application, the **bootloader**, and an update design in which every step can fail without leaving the device unable to boot or willing to run something it shouldn't. This lesson builds that design up, tests it against a power cut at every step, and then adds the security: signatures, secure boot, locked debug ports and per-device secrets. Rust runs the simulations and checks; the real bootloader code is shown as static code because it needs a board.

## From reset to your code

When an RP2040 comes out of reset, the first code to run is in its **boot ROM**, fixed at manufacture. It checks the BOOTSEL button (and offers the USB drive if it's held), then loads a 256-byte **second-stage** loader from the start of the external flash, which configures the flash interface so code can run from it, and jumps to your program's vector table. [Embedded Rust: no_std and the toolchain](/learn/embedded-systems/embedded-rust-and-no-std) covers what happens next: the reset handler, `.data` and `.bss`, and your `main`.

A field-updatable product inserts one more stage:

```text
boot ROM ──► (second stage) ──► YOUR BOOTLOADER ──► application in slot A or B
 fixed           fixed           rarely changes       updated in the field
```

The bootloader decides **which** image to run and **whether** to trust it. Because a broken bootloader can't be fixed remotely, it's kept small, tested exhaustively, and normally never updated in the field.

## What flash allows

Firmware updates are shaped by how NOR flash works, so it's worth being exact:

- **Erasing** sets every bit in a whole **sector** to 1 (bytes read `0xFF`). On the Pico's flash a sector is 4,096 bytes, and erasing one takes tens of milliseconds.
- **Programming** can only change bits from 1 to 0, a page (256 bytes on the Pico) at a time. To turn a 0 back into a 1, you must erase the whole sector.
- While the flash is being erased or programmed, the RP2040 can't run code from it, so that code must run from RAM with interrupts that live in flash kept off (HALs such as embassy-rp handle this).
- Each sector survives a limited number of erase cycles (often around 100,000 for NOR flash; check the part's datasheet), which matters for settings written often, not for occasional updates.
- A power cut during an erase or program leaves the sector in an **unknown** state: partly erased, partly programmed, sometimes reading differently from one read to the next.

The last point is the whole problem. Any design where the only copy of a bootable image is being rewritten has a window in which a power cut bricks the device.

## A/B slots, swaps and trial boots

The fix is to never touch the image you're running. Flash is split into partitions:

```text
┌────────────┬────────────────────┬────────────────────┬───────┐
│ bootloader │ slot A (active)    │ slot B (update)    │ state │
└────────────┴────────────────────┴────────────────────┴───────┘
```

The application downloads the new image into the **other** slot, in chunks, while carrying on with its job. A power cut there loses only the download. When the new image is complete and verified, the application writes a small record to the **state** partition saying "try slot B" and resets. Designs then differ in how slot B gets run:

- **Direct boot (A/B)**: the bootloader jumps to whichever slot is selected. Simple and fast, but each image must be built to run at its slot's address (two builds, or position-independent code). MCUboot calls this "direct-xip".
- **Swap**: the bootloader exchanges the contents of the two slots, sector by sector, so the application always runs from slot A. It records its progress in the state partition after each step, so a power cut mid-swap resumes where it left off. embassy-boot and MCUboot's default modes work this way, which is why embassy-boot's update partition must be at least one page larger than the active one: the extra space lets it move sectors around without ever holding the only copy of one.
- **Overwrite**: copy B over A, with no way back. Simplest, and it loses rollback.

### Trial boot and rollback

A verified image can still be broken: it boots, then crashes on hardware revision C. So the new image runs **on trial**. The bootloader records that this is a trial before jumping to it. The new application runs a self-test (can it read its sensors, open the valve, reach the network?) and only then **confirms** itself. If it crashes, hangs (the watchdog resets it) or loses power before confirming, the bootloader sees an unconfirmed trial on the next boot and **reverts** to the old image. Many designs allow a few attempts first, counting them in the state partition **before** each jump, so that a crash loop can't escape the count.

The state partition itself must survive a power cut mid-write. The usual technique: keep two copies of the state record, each with a sequence number and a CRC, always overwrite the older one, and on boot use the newest copy whose CRC is valid. A torn write damages only the copy being written, and the other one is still good.

### embassy-boot and MCUboot

In Rust, **embassy-boot** (version 0.7, with `embassy-boot-rp` 0.10 for the RP2040) implements the swap design with trial boots. The bootloader is a small separate program; the application uses a `FirmwareUpdater`:

```rust static
use core::cell::RefCell;
use embassy_boot_rp::{AlignedBuffer, BlockingFirmwareUpdater, FirmwareUpdaterConfig, State};
use embassy_rp::flash::Flash;
use embassy_sync::blocking_mutex::Mutex;
use embedded_storage::nor_flash::NorFlash;

const FLASH_SIZE: usize = 2 * 1024 * 1024;

// In the application (the partitions come from the linker script):
let flash = Flash::<_, FLASH_SIZE>::new_blocking(p.FLASH);
let flash = Mutex::new(RefCell::new(flash));
let config = FirmwareUpdaterConfig::from_linkerfile_blocking(&flash, &flash);
let mut aligned = AlignedBuffer([0; 1]);
let mut updater = BlockingFirmwareUpdater::new(config, &mut aligned.0);

// At start-up: if we're a new image on trial, test ourselves, then confirm.
if updater.get_state().unwrap() == State::Swap {
    if self_test_passes() {
        updater.mark_booted().unwrap(); // confirmed: no rollback on the next reset
    } // else: don't confirm; the next reset reverts to the old image
}

// When an update arrives, chunk by chunk:
let dfu = updater.prepare_update().unwrap(); // erases the update partition
dfu.write(offset, &chunk).unwrap();          // repeated for every chunk
// ...then, once the whole image is in and verified:
updater.mark_updated().unwrap();             // tell the bootloader to swap on the next boot
cortex_m::peripheral::SCB::sys_reset();
```

With its `ed25519-dalek` or `ed25519-salty` feature, `verify_and_mark_updated(public_key, signature, length)` checks an ed25519 signature over the image before marking it. The Embassy repository's `examples/boot` directory has complete bootloader and application projects for the RP2040.

**MCUboot** is the C equivalent and the most widely used open-source secure bootloader, integrated into Zephyr and several vendors' SDKs. Images are signed on the build machine with its `imgtool` (RSA-2048, RSA-3072, ECDSA P-256 or ed25519 keys), which adds a header and a trailer carrying the version, an optional **security counter** and the signature:

```bash
imgtool keygen -k fleet-signing.pem -t ed25519
imgtool sign --key fleet-signing.pem --version 2.4.0 --header-size 0x200 \
    --slot-size 0x100000 --pad --security-counter 7 app.bin app-signed.bin
```

It supports swap modes (using a scratch area, or by moving sectors), overwrite-only, and direct execution from either slot, each with test-then-confirm and revert.

## Integrity is not authenticity

Every bootloader checks something before it jumps. What it checks decides what it protects against:

- A **CRC** detects accidental damage: a flipped bit, a truncated download.
- A **hash** such as SHA-256 detects any change, accidental or deliberate, *if* you know the right hash from somewhere trustworthy.
- A **signature** proves who made the image: only the holder of the private key can produce one that verifies with the public key the device holds.

A CRC alone protects against nothing deliberate, because anyone can compute one:

```rust
/// CRC-32 (the one in Ethernet, zip and many bootloaders).
fn crc32(data: &[u8]) -> u32 {
    let mut crc = 0xFFFF_FFFFu32;
    for &byte in data {
        crc ^= byte as u32;
        for _ in 0..8 {
            crc = if crc & 1 != 0 { (crc >> 1) ^ 0xEDB8_8320 } else { crc >> 1 };
        }
    }
    !crc
}

/// A bootloader that trusts a CRC appended to the image.
fn bootloader_accepts(image: &[u8]) -> bool {
    let (body, tail) = image.split_at(image.len() - 4);
    crc32(body) == u32::from_le_bytes(tail.try_into().unwrap())
}

fn main() {
    assert_eq!(crc32(b"123456789"), 0xCBF4_3926); // the standard check value
    let mut firmware = b"VALVE-CTRL v2.4 limit=180kPa ...".to_vec();
    let crc = crc32(&firmware);
    firmware.extend_from_slice(&crc.to_le_bytes());
    println!("genuine image accepted: {}", bootloader_accepts(&firmware));

    // A flipped bit in transit: caught
    let mut damaged = firmware.clone();
    damaged[5] ^= 0x01;
    println!("damaged image accepted: {}", bootloader_accepts(&damaged));

    // An attacker raises the pressure limit, then simply recomputes the CRC
    let mut forged = b"VALVE-CTRL v2.4 limit=990kPa ...".to_vec();
    let crc = crc32(&forged);
    forged.extend_from_slice(&crc.to_le_bytes());
    println!("forged image accepted:  {}", bootloader_accepts(&forged));
}
```

A shared secret key (an HMAC) is better than a CRC, but every device must hold the secret, so extracting it from **one** device lets an attacker sign updates for **all** of them. Signatures avoid that: devices hold only the public key, which is no use for signing. Production systems use **ed25519** or **ECDSA** (P-256, or secp256k1 on the RP2350's boot ROM), usually signing a hash of the image. Never write your own: use a reviewed implementation such as `ed25519-dalek`, `salty` or the chip vendor's library. The exercises use a toy stand-in for signature verification so that the logic around it is testable here; that toy is not secure.

### What to check, and in what order

A signed **manifest** describes the update: which hardware it's for, its version, its length and its hash. The device should:

1. Find the public key the manifest names among the keys it trusts.
2. Verify the signature over the manifest. **Nothing in the manifest means anything until this passes**: don't even act on its length.
3. Check that it's for this hardware.
4. Check the **security counter** against the one stored on the device (anti-rollback, below).
5. Check the version is newer.
6. Check the image's length and hash against the manifest, as the image arrives and once more before marking it for boot.

### Anti-rollback

A signature proves an image came from you, not that it's your **latest**. An attacker who can't forge a new image can install an old, genuinely signed one with a known vulnerability. Defence: a **security counter** in each signed image, and a matching value stored on the device in memory that can only go up, such as one-time-programmable (OTP) fuses. The bootloader refuses any image whose counter is below the stored one, and raises the stored value once a new image is confirmed. Increase the counter only for security fixes: once raised, you can never roll back past it either, even to recover from a bad release.

## Secure boot and locked debug ports

A signed update only helps if the attacker can't replace the bootloader that checks the signature, or read the flash directly.

**Secure boot** builds a chain of trust from silicon. On the RP2350 (Pico 2), the boot ROM can enforce signed boot: a SHA-256 hash of your secp256k1 public key is written into the chip's OTP memory, and once the secure-boot bit in OTP is set (which also permanently disables the RP2350's RISC-V cores), the ROM refuses to run anything not signed with that key. Your bootloader then verifies the application the same way. The RP2040 has none of this: its program lives in a separate flash chip that anyone with a clip and a programmer can read or rewrite, and it has no signed boot, so firmware secrets and integrity on an RP2040 product depend on physical protection.

**The debug port** (SWD on Arm) can read and write all memory and flash, halt the CPU and change registers. It's how you develop, and in a shipped product it's an open door. Production devices lock it: the RP2350 has OTP settings that disable debug access entirely or restrict it to non-secure code; STM32 parts have readout-protection levels, the highest of which disables debug permanently. Decide before production whether you'll ever need to debug returned units (some designs allow re-enabling debug only with a signed, per-device unlock token), because a permanent lock is permanent.

Attackers with physical access also try **fault injection**: glitching the supply voltage or clock at the moment the ROM compares a signature, so a "no" becomes a "yes". Higher-security chips add glitch detectors and redundant checks; for most products it's enough to know the attack exists, and that secrets shouldn't rely on one chip staying unopened.

## Secrets on devices

A connected device needs secrets: a TLS client key, a Wi-Fi password, a cloud credential. The rules:

- **One per device.** Generate or inject a unique key during manufacturing (or in a provisioning step), never a key shared by the fleet. One extracted device then compromises one device.
- **Never in the firmware image.** The image is identical on every device and usually downloadable; anything in it is public. And never in version control.
- **Store keys where they're hardest to read**: OTP or protected flash on chips that have them, or a separate **secure element** chip that holds the private key and performs signatures without ever revealing it.
- **Plan for rotation and revocation**: signing keys get compromised too. Devices should trust more than one public key, so you can switch to a backup key with a signed update and revoke the old one.

## How updates fail

| Failure | What prevents it |
| --- | --- |
| Power cut while downloading or writing | never write the running slot; verify before marking; resumable downloads |
| Power cut while swapping or writing state | progress recorded per step; two state copies with sequence numbers and CRCs |
| Image corrupted in transit | hash checked against the signed manifest |
| Image built for the wrong hardware | hardware ID in the signed manifest |
| New image crashes or hangs | trial boot with confirm, watchdog, attempt counter, automatic revert |
| New image boots but is subtly wrong | staged rollout: 1%, then 10%, then everyone, stopping on bad telemetry |
| Malicious image | signature verification in a bootloader the attacker can't replace (secure boot) |
| Old vulnerable image reinstalled | security counter in OTP |
| Signing key leaked | keys kept in a hardware security module, several trusted keys, rotation |
| Bootloader bug | keep it tiny, test it exhaustively, don't update it in the field |
| Flash worn out by a settings log | wear levelling across sectors; log rarely |

The staged rollout deserves emphasis: almost every fleet-wide disaster is a bug that would have shown up in the first 1% of devices. Ship to a small group, watch crash and confirm rates in telemetry, and only then continue.

## Common mistakes

- **Erasing the running image** to make room for the new one.
- **A CRC treated as security**, or one fleet-wide HMAC key in every device.
- **Acting on manifest fields before verifying the signature.**
- **Confirming the new image too early** (first thing in `main`), before it has proved it can do its job; or never confirming it, so every reset reverts.
- **Counting boot attempts after a successful boot** instead of before the jump, so a crash loop never reaches the limit.
- **No watchdog during the trial**: a new image that hangs (instead of crashing) is never reverted.
- **Secrets compiled into the image**, and debug ports left open in production.
- **Shipping to the whole fleet at once.**

## How it's done at work

Most teams adopt an existing bootloader (MCUboot, the vendor's, or embassy-boot) instead of writing one, and spend their effort on the **update system around it**: a build pipeline that signs release images with a key held in a hardware security module, never on a laptop; a server that serves signed manifests and images per hardware revision, in stages; device firmware that downloads in the background, verifies as it goes, and reports its version, confirm status and reset causes; and a test rig that cuts power at random moments during thousands of updates. Security reviews check the chain of trust from ROM to application, where every key lives, how devices are provisioned in the factory, and what happens when a key must be revoked. Regulated products add their own requirements: medical device makers must document their update and cybersecurity processes for regulators, and the EU's Cyber Resilience Act brings security updates and vulnerability handling into the obligations for connected products sold there.

## Practice

:::exercise emb-rs-nor-flash Simulate NOR flash
Write a fake flash that enforces NOR rules, the kind of test double used to test bootloaders and settings stores on a laptop. `Flash::new(sectors)` creates `sectors × 4096` bytes, all erased (`0xFF`).

- `read(&self, addr, len) -> Result<&[u8], FlashError>`
- `erase_sector(&mut self, sector) -> Result<(), FlashError>`: sets that sector's bytes to `0xFF`.
- `program(&mut self, addr, data) -> Result<(), FlashError>`: programming can only clear bits. If any byte would need a bit to go from 0 to 1, return `Err(FlashError::NeedsErase(address_of_first_such_byte))` and change **nothing**; otherwise each byte becomes `old & new`.
- Any access that goes past the end returns `Err(FlashError::OutOfRange)` and changes nothing.

@@starter
pub const SECTOR: usize = 4096;

#[derive(Debug, PartialEq)]
pub enum FlashError {
    OutOfRange,
    NeedsErase(usize),
}

pub struct Flash {
    bytes: Vec<u8>,
}

impl Flash {
    pub fn new(sectors: usize) -> Flash {
        todo!()
    }

    pub fn read(&self, addr: usize, len: usize) -> Result<&[u8], FlashError> {
        todo!()
    }

    pub fn erase_sector(&mut self, sector: usize) -> Result<(), FlashError> {
        todo!()
    }

    pub fn program(&mut self, addr: usize, data: &[u8]) -> Result<(), FlashError> {
        todo!()
    }
}

@@solution
pub const SECTOR: usize = 4096;

#[derive(Debug, PartialEq)]
pub enum FlashError {
    OutOfRange,
    NeedsErase(usize),
}

pub struct Flash {
    bytes: Vec<u8>,
}

impl Flash {
    pub fn new(sectors: usize) -> Flash {
        Flash { bytes: vec![0xFF; sectors * SECTOR] }
    }

    pub fn read(&self, addr: usize, len: usize) -> Result<&[u8], FlashError> {
        let end = addr.checked_add(len).ok_or(FlashError::OutOfRange)?;
        self.bytes.get(addr..end).ok_or(FlashError::OutOfRange)
    }

    pub fn erase_sector(&mut self, sector: usize) -> Result<(), FlashError> {
        let start = sector.checked_mul(SECTOR).ok_or(FlashError::OutOfRange)?;
        let bytes = self.bytes.get_mut(start..start + SECTOR).ok_or(FlashError::OutOfRange)?;
        bytes.fill(0xFF);
        Ok(())
    }

    pub fn program(&mut self, addr: usize, data: &[u8]) -> Result<(), FlashError> {
        let end = addr.checked_add(data.len()).ok_or(FlashError::OutOfRange)?;
        let target = self.bytes.get_mut(addr..end).ok_or(FlashError::OutOfRange)?;
        if let Some(i) = target.iter().zip(data).position(|(&old, &new)| new & !old != 0) {
            return Err(FlashError::NeedsErase(addr + i));
        }
        for (old, &new) in target.iter_mut().zip(data) {
            *old &= new;
        }
        Ok(())
    }
}

@@tests
/// New flash reads as erased
#[test]
fn starts_erased() {
    let f = Flash::new(2);
    assert_eq!(f.read(0, 4), Ok(&[0xFF; 4][..]));
    assert_eq!(f.read(2 * SECTOR - 1, 1), Ok(&[0xFF][..]));
}

/// Programming clears bits; programming again can clear more but not set any
#[test]
fn program_clears_bits() {
    let mut f = Flash::new(1);
    f.program(10, &[0xF0, 0x0F]).unwrap();
    assert_eq!(f.read(10, 2), Ok(&[0xF0, 0x0F][..]));
    f.program(10, &[0x30, 0x0F]).unwrap();
    assert_eq!(f.read(10, 2), Ok(&[0x30, 0x0F][..]));
}

/// Setting a bit needs an erase, and a refused write changes nothing
#[test]
fn needs_erase() {
    let mut f = Flash::new(1);
    f.program(100, &[0x00, 0x00, 0x00]).unwrap();
    assert_eq!(f.program(99, &[0x00, 0x00, 0x01, 0x00]), Err(FlashError::NeedsErase(101)));
    assert_eq!(f.read(99, 4), Ok(&[0xFF, 0x00, 0x00, 0x00][..]), "a failed program must not write anything");
}

/// Erasing a sector restores it, and only it
#[test]
fn erase() {
    let mut f = Flash::new(2);
    f.program(SECTOR - 1, &[0x00, 0x00]).unwrap();
    f.erase_sector(1).unwrap();
    assert_eq!(f.read(SECTOR - 1, 2), Ok(&[0x00, 0xFF][..]));
    f.program(SECTOR, &[0x12]).unwrap();
}

/// Out-of-range accesses are errors, not panics
#[test]
fn out_of_range() {
    let mut f = Flash::new(1);
    assert_eq!(f.read(SECTOR - 2, 3), Err(FlashError::OutOfRange));
    assert_eq!(f.read(usize::MAX, 2), Err(FlashError::OutOfRange));
    assert_eq!(f.erase_sector(1), Err(FlashError::OutOfRange));
    assert_eq!(f.program(SECTOR - 1, &[0, 0]), Err(FlashError::OutOfRange));
    assert_eq!(f.read(SECTOR - 1, 1), Ok(&[0xFF][..]));
}

@@hint
A byte can be programmed if it doesn't need any 1 where the flash has a 0: `new & !old == 0`. Check every byte first, then write, so a refused write changes nothing.

@@hint
`self.bytes.get(addr..end)` returns `None` when the range is out of bounds; compute `end` with `checked_add` so a huge address can't overflow.
:::

:::exercise emb-rs-update-check Check a signed manifest, in the right order
Write `check_update(manifest, image, trusted_keys, device) -> Result<(), Reject>` for the irrigation controller. The starter provides `toy_hash` (FNV-1a, **not** cryptographic), `signed_bytes` (the manifest fields covered by the signature) and `toy_verify`, which stands in for ed25519 verification (it is not secure: anyone who knows the key can forge it). Check, and stop at the first failure, in this order:

1. `manifest.key_id` is in `trusted_keys` (a list of `(key_id, public_key)`): else `UnknownKey`.
2. `toy_verify(public_key, &signed_bytes(manifest), manifest.signature)`: else `BadSignature`.
3. `manifest.hardware == device.hardware`: else `WrongHardware`.
4. `manifest.security_counter >= device.security_counter`: else `Rollback`.
5. `manifest.version > device.version`: else `NotNewer`.
6. `image.len() == manifest.image_len as usize`: else `WrongLength`.
7. `toy_hash(image) == manifest.image_hash`: else `BadImageHash`.

@@starter
pub struct Manifest {
    pub key_id: u8,
    pub hardware: u16,
    pub version: u32,
    pub security_counter: u32,
    pub image_len: u32,
    pub image_hash: u64,
    pub signature: u64,
}

pub struct Device {
    pub hardware: u16,
    pub version: u32,
    pub security_counter: u32,
}

#[derive(Debug, PartialEq)]
pub enum Reject {
    UnknownKey,
    BadSignature,
    WrongHardware,
    Rollback,
    NotNewer,
    WrongLength,
    BadImageHash,
}

/// FNV-1a: fine for spotting accidents, useless against attackers.
pub fn toy_hash(data: &[u8]) -> u64 {
    data.iter().fold(0xcbf2_9ce4_8422_2325, |h, &b| (h ^ b as u64).wrapping_mul(0x0100_0000_01b3))
}

/// The bytes the signature covers: every field except the signature.
pub fn signed_bytes(m: &Manifest) -> Vec<u8> {
    let mut v = vec![m.key_id];
    v.extend(m.hardware.to_le_bytes());
    v.extend(m.version.to_le_bytes());
    v.extend(m.security_counter.to_le_bytes());
    v.extend(m.image_len.to_le_bytes());
    v.extend(m.image_hash.to_le_bytes());
    v
}

/// Stands in for ed25519 verification. NOT secure: anyone with the key can forge it.
pub fn toy_verify(public_key: u64, message: &[u8], signature: u64) -> bool {
    toy_hash(message) ^ public_key == signature
}

pub fn check_update(m: &Manifest, image: &[u8], trusted_keys: &[(u8, u64)], device: &Device) -> Result<(), Reject> {
    todo!()
}

@@solution
pub struct Manifest {
    pub key_id: u8,
    pub hardware: u16,
    pub version: u32,
    pub security_counter: u32,
    pub image_len: u32,
    pub image_hash: u64,
    pub signature: u64,
}

pub struct Device {
    pub hardware: u16,
    pub version: u32,
    pub security_counter: u32,
}

#[derive(Debug, PartialEq)]
pub enum Reject {
    UnknownKey,
    BadSignature,
    WrongHardware,
    Rollback,
    NotNewer,
    WrongLength,
    BadImageHash,
}

/// FNV-1a: fine for spotting accidents, useless against attackers.
pub fn toy_hash(data: &[u8]) -> u64 {
    data.iter().fold(0xcbf2_9ce4_8422_2325, |h, &b| (h ^ b as u64).wrapping_mul(0x0100_0000_01b3))
}

/// The bytes the signature covers: every field except the signature.
pub fn signed_bytes(m: &Manifest) -> Vec<u8> {
    let mut v = vec![m.key_id];
    v.extend(m.hardware.to_le_bytes());
    v.extend(m.version.to_le_bytes());
    v.extend(m.security_counter.to_le_bytes());
    v.extend(m.image_len.to_le_bytes());
    v.extend(m.image_hash.to_le_bytes());
    v
}

/// Stands in for ed25519 verification. NOT secure: anyone with the key can forge it.
pub fn toy_verify(public_key: u64, message: &[u8], signature: u64) -> bool {
    toy_hash(message) ^ public_key == signature
}

pub fn check_update(m: &Manifest, image: &[u8], trusted_keys: &[(u8, u64)], device: &Device) -> Result<(), Reject> {
    let &(_, key) = trusted_keys.iter().find(|(id, _)| *id == m.key_id).ok_or(Reject::UnknownKey)?;
    if !toy_verify(key, &signed_bytes(m), m.signature) {
        return Err(Reject::BadSignature);
    }
    if m.hardware != device.hardware {
        return Err(Reject::WrongHardware);
    }
    if m.security_counter < device.security_counter {
        return Err(Reject::Rollback);
    }
    if m.version <= device.version {
        return Err(Reject::NotNewer);
    }
    if image.len() != m.image_len as usize {
        return Err(Reject::WrongLength);
    }
    if toy_hash(image) != m.image_hash {
        return Err(Reject::BadImageHash);
    }
    Ok(())
}

@@tests
const KEYS: [(u8, u64); 2] = [(1, 0x1111_2222_3333_4444), (2, 0x5555_6666_7777_8888)];

fn device() -> Device {
    Device { hardware: 0x0C03, version: 240, security_counter: 7 }
}

/// A correctly signed manifest for `image`, then `tweak` applied, then re-signed with key 2
fn manifest(image: &[u8], tweak: impl Fn(&mut Manifest)) -> Manifest {
    let mut m = Manifest {
        key_id: 2,
        hardware: 0x0C03,
        version: 241,
        security_counter: 7,
        image_len: image.len() as u32,
        image_hash: toy_hash(image),
        signature: 0,
    };
    tweak(&mut m);
    m.signature = toy_hash(&signed_bytes(&m)) ^ KEYS[1].1;
    m
}

/// A good update is accepted
#[test]
fn accepts() {
    let image = b"valve firmware 2.4.1";
    assert_eq!(check_update(&manifest(image, |_| {}), image, &KEYS, &device()), Ok(()));
}

/// Unknown key and a tampered manifest are rejected before anything else is looked at
#[test]
fn signature_first() {
    let image = b"valve firmware 2.4.1";
    let mut m = manifest(image, |m| m.hardware = 0x0B01);
    m.key_id = 9;
    assert_eq!(check_update(&m, image, &KEYS, &device()), Err(Reject::UnknownKey));
    let mut m = manifest(image, |_| {});
    m.version = 999; // changed after signing
    m.image_len = 3;
    assert_eq!(check_update(&m, image, &KEYS, &device()), Err(Reject::BadSignature));
}

/// Hardware, rollback and version, in that order
#[test]
fn device_checks() {
    let image = b"valve firmware 2.4.1";
    let m = manifest(image, |m| { m.hardware = 0x0B01; m.security_counter = 6; });
    assert_eq!(check_update(&m, image, &KEYS, &device()), Err(Reject::WrongHardware));
    let m = manifest(image, |m| { m.security_counter = 6; m.version = 300; });
    assert_eq!(check_update(&m, image, &KEYS, &device()), Err(Reject::Rollback));
    let m = manifest(image, |m| m.version = 240);
    assert_eq!(check_update(&m, image, &KEYS, &device()), Err(Reject::NotNewer));
    let m = manifest(image, |m| m.security_counter = 8);
    assert_eq!(check_update(&m, image, &KEYS, &device()), Ok(()), "a higher counter is fine");
}

/// The image must match the signed length and hash
#[test]
fn image_checks() {
    let image = b"valve firmware 2.4.1";
    let m = manifest(image, |_| {});
    assert_eq!(check_update(&m, b"valve firmware 2.4.", &KEYS, &device()), Err(Reject::WrongLength));
    assert_eq!(check_update(&m, b"valve firmware 9.4.1", &KEYS, &device()), Err(Reject::BadImageHash));
}

@@hint
`trusted_keys.iter().find(|(id, _)| *id == m.key_id).ok_or(Reject::UnknownKey)?` gives you the key. Then one `if` per check, returning the error.

@@hint
The order is the point: the signature check comes before any field of the manifest is trusted.
:::

:::exercise emb-rs-hash-chain Verify an image as it streams in
The controller has too little RAM to hold the whole image before checking it, but it mustn't write unverified data to flash either. The server sends the image as **records**, each made of an 8-byte little-endian hash of the **next** record followed by a block of data. The signed manifest contains the hash of the first record. The last record's "next hash" is 0.

Write `StreamVerifier::new(first_hash)` and `feed(&mut self, record) -> Result<&[u8], ChainError>`:

- a record shorter than 8 bytes: `Err(ChainError::Malformed)`;
- after the last record has been accepted: `Err(ChainError::AfterEnd)`;
- `toy_hash(record)` must equal the expected hash, else `Err(ChainError::BadHash)`;
- on success, return the data part (to be written to flash), and expect the record's "next hash" next (0 means this was the last one).

`finished(&self) -> bool` is true once the last record has been accepted. A failed `feed` changes nothing.

@@starter
pub fn toy_hash(data: &[u8]) -> u64 {
    data.iter().fold(0xcbf2_9ce4_8422_2325, |h, &b| (h ^ b as u64).wrapping_mul(0x0100_0000_01b3))
}

#[derive(Debug, PartialEq)]
pub enum ChainError {
    Malformed,
    BadHash,
    AfterEnd,
}

pub struct StreamVerifier {
    expected: u64,
    done: bool,
}

impl StreamVerifier {
    pub fn new(first_hash: u64) -> StreamVerifier {
        todo!()
    }

    pub fn feed<'a>(&mut self, record: &'a [u8]) -> Result<&'a [u8], ChainError> {
        todo!()
    }

    pub fn finished(&self) -> bool {
        todo!()
    }
}

@@solution
pub fn toy_hash(data: &[u8]) -> u64 {
    data.iter().fold(0xcbf2_9ce4_8422_2325, |h, &b| (h ^ b as u64).wrapping_mul(0x0100_0000_01b3))
}

#[derive(Debug, PartialEq)]
pub enum ChainError {
    Malformed,
    BadHash,
    AfterEnd,
}

pub struct StreamVerifier {
    expected: u64,
    done: bool,
}

impl StreamVerifier {
    pub fn new(first_hash: u64) -> StreamVerifier {
        StreamVerifier { expected: first_hash, done: false }
    }

    pub fn feed<'a>(&mut self, record: &'a [u8]) -> Result<&'a [u8], ChainError> {
        if self.done {
            return Err(ChainError::AfterEnd);
        }
        let (next, data) = record.split_first_chunk::<8>().ok_or(ChainError::Malformed)?;
        if toy_hash(record) != self.expected {
            return Err(ChainError::BadHash);
        }
        self.expected = u64::from_le_bytes(*next);
        self.done = self.expected == 0;
        Ok(data)
    }

    pub fn finished(&self) -> bool {
        self.done
    }
}

@@tests
/// Builds the records for `blocks`, last first, and returns (first hash, records)
fn chain(blocks: &[&[u8]]) -> (u64, Vec<Vec<u8>>) {
    let mut next = 0u64;
    let mut records = Vec::new();
    for block in blocks.iter().rev() {
        let mut r = next.to_le_bytes().to_vec();
        r.extend_from_slice(block);
        next = toy_hash(&r);
        records.push(r);
    }
    records.reverse();
    (next, records)
}

/// A genuine stream is accepted block by block
#[test]
fn genuine() {
    let blocks: [&[u8]; 3] = [b"vector table", b"valve timing", b"the rest"];
    let (first, records) = chain(&blocks);
    let mut v = StreamVerifier::new(first);
    for (record, block) in records.iter().zip(blocks) {
        assert!(!v.finished());
        assert_eq!(v.feed(record), Ok(block));
    }
    assert!(v.finished());
}

/// A changed block is caught, and doesn't move the verifier on
#[test]
fn tampered() {
    let (first, records) = chain(&[b"aaaa", b"bbbb", b"cccc"]);
    let mut v = StreamVerifier::new(first);
    v.feed(&records[0]).unwrap();
    let mut bad = records[1].clone();
    bad[9] ^= 0x20;
    assert_eq!(v.feed(&bad), Err(ChainError::BadHash));
    assert_eq!(v.feed(&records[1]), Ok(&b"bbbb"[..]), "the genuine record should still be accepted");
}

/// Records out of order are caught
#[test]
fn reordered() {
    let (first, records) = chain(&[b"aaaa", b"bbbb", b"cccc"]);
    let mut v = StreamVerifier::new(first);
    assert_eq!(v.feed(&records[1]), Err(ChainError::BadHash));
}

/// A stream cut short is not finished; anything after the end is refused
#[test]
fn ends() {
    let (first, records) = chain(&[b"aaaa", b"bbbb"]);
    let mut v = StreamVerifier::new(first);
    v.feed(&records[0]).unwrap();
    assert!(!v.finished(), "only one of two records so far");
    v.feed(&records[1]).unwrap();
    assert_eq!(v.feed(&records[1]), Err(ChainError::AfterEnd));
}

/// Short records are malformed, not a panic
#[test]
fn malformed() {
    let mut v = StreamVerifier::new(1);
    assert_eq!(v.feed(&[1, 2, 3]), Err(ChainError::Malformed));
    assert_eq!(v.feed(&[]), Err(ChainError::Malformed));
}

@@hint
`record.split_first_chunk::<8>()` gives `Some((&[u8; 8], rest))`, or `None` if the record is too short.

@@hint
Check everything before changing `self`: only after the hash matches do you set `self.expected = u64::from_le_bytes(*next)` and `self.done = self.expected == 0`.
:::

:::exercise emb-rs-trial-boot A/B trial boot that survives every power cut
Write the bootloader's decision and the application's confirm step for a direct-boot A/B design. The persistent state is `BootState { active, pending, attempts }`: `active` is the confirmed slot, `pending` is a new slot to try, and `attempts` counts trial boots. Writing the state record is atomic (the real one uses two copies). Each slot's `SlotInfo` says whether it holds a complete, verified image.

`boot(state: &mut BootState, slots: &[SlotInfo; 2]) -> Option<usize>`, run on every reset:

- If a slot is `pending`: if it isn't valid, forget it (`pending = None`, `attempts = 0`) and carry on below. If it's valid and `attempts < MAX_ATTEMPTS`, add one to `attempts` (before jumping, so a crash loop is counted) and boot it. If attempts are used up, forget it (rollback) and carry on below.
- Otherwise boot `active` if it's valid; if not, boot the other slot if that's valid; if neither, `None` (stay in recovery mode).

`confirm(state: &mut BootState, running: usize)`, called by the application after its self-test: if `running` is the pending slot, it becomes `active`, and `pending` and `attempts` are cleared. Otherwise nothing changes.

The tests cut the power after every step of an update, for a good new image and for one that crashes at start-up, and check the controller always boots something valid.

@@starter
pub const MAX_ATTEMPTS: u8 = 3;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct BootState {
    pub active: usize,
    pub pending: Option<usize>,
    pub attempts: u8,
}

#[derive(Clone, Copy, Debug)]
pub struct SlotInfo {
    pub valid: bool,
    pub version: u32,
}

pub fn boot(state: &mut BootState, slots: &[SlotInfo; 2]) -> Option<usize> {
    todo!()
}

pub fn confirm(state: &mut BootState, running: usize) {
    todo!()
}

@@solution
pub const MAX_ATTEMPTS: u8 = 3;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct BootState {
    pub active: usize,
    pub pending: Option<usize>,
    pub attempts: u8,
}

#[derive(Clone, Copy, Debug)]
pub struct SlotInfo {
    pub valid: bool,
    pub version: u32,
}

pub fn boot(state: &mut BootState, slots: &[SlotInfo; 2]) -> Option<usize> {
    if let Some(p) = state.pending {
        if slots[p].valid && state.attempts < MAX_ATTEMPTS {
            state.attempts += 1; // persisted before the jump
            return Some(p);
        }
        state.pending = None; // invalid, or out of attempts: roll back
        state.attempts = 0;
    }
    if slots[state.active].valid {
        Some(state.active)
    } else if slots[1 - state.active].valid {
        Some(1 - state.active)
    } else {
        None
    }
}

pub fn confirm(state: &mut BootState, running: usize) {
    if state.pending == Some(running) {
        state.active = running;
        state.pending = None;
        state.attempts = 0;
    }
}

@@tests
/// Runs an update from v1 in slot 0 to v2 in slot 1, cutting the power after `cut` steps
/// (None: no cut). Returns the version finally running and the state.
fn update(cut: Option<usize>, new_image_works: bool) -> (u32, BootState) {
    let mut slots = [SlotInfo { valid: true, version: 1 }, SlotInfo { valid: false, version: 0 }];
    let mut state = BootState { active: 0, pending: None, attempts: 0 };
    let steps = 6;
    let mut running = None;
    for step in 0..steps {
        if cut == Some(step) {
            break; // power lost: nothing more of the update happens
        }
        match step {
            0 => slots[1] = SlotInfo { valid: false, version: 0 }, // erase slot 1
            1 | 2 => {}                                              // write chunks
            3 => slots[1] = SlotInfo { valid: true, version: 2 },   // last chunk, verified
            4 => state.pending = Some(1),                            // mark for trial
            _ => running = boot(&mut state, &slots),                 // reset into the bootloader
        }
    }
    // Keep powering up (after a cut, or after a crash) until something confirms
    for _ in 0..10 {
        let slot = match running.take() {
            Some(slot) => slot,
            None => boot(&mut state, &slots).expect("no bootable image: the controller is bricked"),
        };
        assert!(slots[slot].valid, "booted an invalid image in slot {slot}");
        let crashes = slots[slot].version == 2 && !new_image_works;
        if !crashes {
            confirm(&mut state, slot);
            return (slots[slot].version, state);
        }
    }
    panic!("never settled on a working image: {state:?}");
}

/// Without a power cut, a good update ends up confirmed
#[test]
fn good_update() {
    let (version, state) = update(None, true);
    assert_eq!(version, 2);
    assert_eq!(state, BootState { active: 1, pending: None, attempts: 0 });
}

/// A power cut at any step never bricks the controller
#[test]
fn power_cut_everywhere() {
    for cut in 0..6 {
        let (version, state) = update(Some(cut), true);
        let expected = if cut >= 5 { 2 } else { 1 };
        assert_eq!(version, expected, "cut after {cut} steps");
        assert_eq!(state.pending, None, "cut after {cut} steps");
    }
}

/// A new image that crashes is rolled back to v1, at any cut point
#[test]
fn bad_image_rolls_back() {
    for cut in [None, Some(5), Some(4), Some(2)] {
        let (version, state) = update(cut, false);
        assert_eq!(version, 1, "cut {cut:?}");
        assert_eq!(state, BootState { active: 0, pending: None, attempts: 0 }, "cut {cut:?}");
    }
}

/// Attempts are counted before each trial boot, up to the limit
#[test]
fn counts_attempts() {
    let slots = [SlotInfo { valid: true, version: 1 }, SlotInfo { valid: true, version: 2 }];
    let mut s = BootState { active: 0, pending: Some(1), attempts: 0 };
    for n in 1..=MAX_ATTEMPTS {
        assert_eq!(boot(&mut s, &slots), Some(1));
        assert_eq!(s.attempts, n);
    }
    assert_eq!(boot(&mut s, &slots), Some(0), "out of attempts: roll back");
    assert_eq!(s.pending, None);
}

/// A damaged active slot falls back to the other; nothing valid gives None
#[test]
fn fallbacks() {
    let mut s = BootState { active: 0, pending: None, attempts: 0 };
    let slots = [SlotInfo { valid: false, version: 1 }, SlotInfo { valid: true, version: 2 }];
    assert_eq!(boot(&mut s, &slots), Some(1));
    let none = [SlotInfo { valid: false, version: 1 }, SlotInfo { valid: false, version: 2 }];
    assert_eq!(boot(&mut s, &none), None);
}

/// Confirming when nothing is pending changes nothing
#[test]
fn confirm_without_pending() {
    let mut s = BootState { active: 0, pending: None, attempts: 0 };
    confirm(&mut s, 1);
    assert_eq!(s, BootState { active: 0, pending: None, attempts: 0 });
}

@@hint
Handle `pending` first with `if let Some(p) = state.pending`. Return early only when you boot the trial slot; in every other case clear `pending` and `attempts` and fall through to the active slot.

@@hint
`state.attempts += 1` must happen before `return Some(p)`: the state is written to flash before the jump, so a crash during the trial still counts.
:::

:::quiz emb-update-quiz Check your judgement
? An update writes the new image over the running one, sector by sector, then reboots. What happens if the power fails halfway?
- [ ] The bootloader finishes the copy on the next boot
- [x] The only bootable image is half old and half new: the device is bricked unless there's a separate recovery path
- [ ] Nothing, because flash keeps the old data until erased
> Never rewrite the image you depend on. Download into a second slot, then switch.

? Your devices check a CRC-32 over each update. A security reviewer objects. Why?
- [ ] CRC-32 is too slow on a microcontroller
- [x] Anyone can compute a valid CRC for a modified image; it detects accidents, not attackers
- [ ] CRC-32 can't detect single-bit errors
> Integrity against accidents needs a CRC or hash; authenticity needs a signature verified with a key the attacker doesn't have.

? A design signs updates with an HMAC key stored in every device's firmware. What's the main weakness?
- [x] Extracting the key from one device lets an attacker sign updates for the whole fleet
- [ ] HMACs are slower than signatures
- [ ] HMACs can't be checked during a stream
> With public-key signatures, devices hold only the public key, which can't sign anything.

? Where should the new firmware call "confirm" (mark itself booted)?
- [ ] First thing in `main`, so a later crash doesn't cause a rollback
- [x] After a self-test shows it can do its job (sensors, actuators, network), with the watchdog running meanwhile
- [ ] Never: the bootloader confirms automatically
> Confirming early defeats the trial; confirming never means every reset rolls back.

? You fix a security hole in version 3.1 and want to stop attackers reinstalling 3.0, which is genuinely signed. What do you use?
- [ ] A new signing key for 3.1
- [x] A security counter in the signed image, compared with a value in OTP that only goes up
- [ ] A check that the version is newer, done by the application
> A version check in the application can be bypassed by the old application itself. Anti-rollback belongs in the bootloader, with a counter that can't be lowered.
:::

## What's next

Your devices can now be updated safely. [Connected devices](/learn/embedded-systems/connected-devices) covers the network they're updated over: Wi-Fi and Bluetooth on the Pico W, MQTT, TLS on small chips, provisioning, and the telemetry that tells you how a fleet is doing.
