# ARDOR GAMING Salem — USB protocol

Reverse-engineered from the official Windows app by static analysis, and checked against a real
keyboard (USB `320f:5055`, product string `Telink ARDOR_Salem`). The app is an OEM build of
Eevision's generic keyboard/mouse/headset software, so other Eevision-based keyboards probably use
the same protocol with different layouts.

Reference build: `ARDOR GAMING Salem.exe`, 3 525 632 bytes, dated 2025-05-19,
SHA-256 `d08ddf576530ee061b36fdd0b9270c064f8f7fa445a277ae344f4a58e454cc03`.
Addresses below are virtual addresses in that file (32-bit, image base 0x400000).

## Transport

The keyboard has three HID interfaces. Configuration uses **interface 1, report ID 4**:
usage page `0xFF1C`, usage `0x92`, 63-byte output and 63-byte input reports. On Linux, write
64 bytes (report ID first) to the matching `/dev/hidrawN` and read replies from it. The same node
also carries normal keyboard and mouse reports, so ignore anything that isn't report 4.

Every packet:

```
byte 0     0x04                 report ID
byte 1-2   checksum, LE         16-bit sum of bytes 3..63
byte 3     command
byte 4     data length in this packet
byte 5-6   offset, LE           (command 0x21 uses bytes 5-7 as a 24-bit offset)
byte 7     0x00
byte 8..   data (up to 0x38 bytes wired, 0x18 over the 2.4 GHz dongle)
```

The keyboard replies with a packet that echoes the header and carries read data at byte 8.
Reply byte 7 = `0xFF` or `0xFE` means an error. Bigger transfers are split into chunks with
increasing offsets. The app waits 1 s per reply when wired and 5 s over the dongle
(`0x480db0` sets the chunk size from the connection type).

Writes are framed as `0x01` (begin) … data … `0x02` (end/commit).

## Commands

| cmd | direction | purpose | app builder |
|---|---|---|---|
| `01` | — | begin configuration | `0x47e620` |
| `02` | — | end / commit | `0x47e830` |
| `03` | read | device info, 0x22 bytes | `0x47ec60` |
| `05` | read | settings block | `0x4806a0` |
| `06` | write | settings block | `0x480420` |
| `07` | read | keymap, key_count × 3 bytes | `0x47f6d0` |
| `09` | write | keymap, offset `(layer << 9) + chunk`, app only allows layer 0 | `0x47ef40` |
| `0b` | write | custom per-key colours, offset `page × size + chunk` (app: page 0, size 0x200) | `0x47fed0` |
| `15` | write | macros (4-byte event records from `macro.config`) | `0x47f200` |
| `1b` | read | key → LED map + LED driver wiring, key_count × 3 bytes | `0x47f970` |
| `21` | write | screen frames (24-bit offset) | `0x47fc20` |
| `17`, `1a`, `1c`, `aa` | ? | seen in the code, but not used by the keyboard class | |

The generic send/receive routine is `0x47d910`, and the HID write is `0x4c7950` (overlapped `WriteFile`).

## Device info (`03`)

```
aa 55 00 00 06 80 18 00 02 00 00 … 00 0f 32 00 50 00 02 00 00 00 00 01 02 03
            ^^ key slots (0x80 = 128)
```

## Settings block (`05` / `06`)

First read 1 byte at offset 0 (the active profile *P*), then 0x30 bytes at offset `P × 0x2D`.
The app keeps the block it read and writes it back with only its own fields changed
(`0x49cc40`), so unknown bytes are preserved.

| offset | meaning |
|---|---|
| `00` | profile |
| `01` | effect: 1 corrugated, 2 cloud, 3 serpentine, 4 spectrum, 5 breath, 6 static, 7 reaction, 8 ripples, 9 traverse, 10 stars, 11 flowers, 12 roll, 13 wave, 14 cartoon, 15 rain, 16 scan, 17 surmount, 18 speed, 19 custom; `0xFE` = colours driven by the PC (audio / screen-capture modes) |
| `02` | brightness 0-4 |
| `03` | speed, stored as `4 − UI value` |
| `04` | direction |
| `05` | colourful (rainbow) flag |
| `06-08` | R, G, B |
| `12`, `19`, `2d` | further light settings (unknown, preserved) |
| `13` | "W" flag |
| `14` | key6 flag (rollover mode?) |
| `15` | Windows-key lock |
| `16` | polling rate |
| `21` | screen mode; the app sets 4 after uploading an image/animation. 0-3 are built-in modes |
| `22` | screen frame count |
| `23-28` | clock in BCD: seconds, minutes, hours, weekday (0 = Sunday), day, month. The app writes it on every save |
| `2a-2b` | frame interval in ms, LE (default 100) |
| `2c` | key-shake |
| `2e-2f` | sleep in minutes, LE; the app offers 1, 3, 5, 30 and `0xFFFF` = never |

## Keymap (`07` / `09`)

3 bytes per key slot, indexed by the keyboard's internal key index:
`[0x20, modifier bits, HID usage]`. Modifier bits are `01` LCtrl, `02` LShift, `04` LAlt, `08` LGui,
`10` RCtrl, `20` RShift, `40` RAlt, `80` RGui. Type `0xA0` is firmware functions: `a0 01 00` is Fn,
and slots 124/125 hold `a0 31 00` / `a0 30 00`. See `LAYOUT` in `salemctl.py` for the index of every
physical key (factory map of the ISO 68-key board).

## LEDs (`1b` / `0b`)

The first bytes of the `1b` table map key index → LED index (`0xFF` = no LED; on this board the
LED index equals the key index). The rest describes the LED driver's R/G/B channel wiring.
Custom colours (`0b`) are a buffer of key_count × 3 bytes with RGB at `LED index × 3`, sent while
the effect is 19 (custom). See `0x4a9250`.

## Screen (`21`)

160 × 96 pixels, RGB565, **big-endian** (high byte first), row-major. One frame is 0x7800 bytes.
An animation is frames concatenated from offset 0. The app allows at most 8 frames (`0x4ac201`).
After the upload, the app sets settings `21` = 4, `22` = frame count and `2a` = interval, and saves
the settings (`0x4abb10` still image, `0x4abe00` animation).

## Not covered yet

- Macro format (cmd `15`, built in `0x49bfc0` from `macro.config`)
- Fn-layer remapping (the app rejects layer ≥ 1)
- PC-driven effects (audio wave, "shadow" screen capture), where the app streams colours live
