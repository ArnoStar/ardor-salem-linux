# ARDOR GAMING Salem keyboard on Linux — `salemctl`

**[Русская версия](README.ru.md)**

The ARDOR GAMING Salem keyboard (the one with the little screen) only ships with a Windows app.
`salemctl` is a small command-line tool that does the same things on Linux:
lighting effects, per-key colours, key remapping, sleep timer, Windows-key lock, the screen clock,
and pictures or GIFs on the 160×96 screen.

It talks to the keyboard directly over USB HID. You don't need Wine, a driver, or a Windows
partition. The protocol was reverse-engineered from the official app (see [PROTOCOL.md](PROTOCOL.md)).

### Is this my keyboard?

```
$ lsusb | grep -i salem
Bus 003 Device 005: ID 320f:5055 Telink ARDOR_Salem
```

If you see `320f:5055 Telink ARDOR_Salem`, yes. If your ARDOR keyboard shows a different ID, the
tool won't detect it automatically. Please [open an issue](../../issues) with your `lsusb` line.

## Install

You need Python 3.8+ and Pillow (only for the screen command).

**Option A, with pipx:**
```sh
pipx install git+https://github.com/ArnoStar/ardor-salem-linux
sudo curl -o /etc/udev/rules.d/70-ardor-salem.rules \
  https://raw.githubusercontent.com/ArnoStar/ardor-salem-linux/main/70-ardor-salem.rules
sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=hidraw --action=change
```

**Option B, from a clone:**
```sh
git clone https://github.com/ArnoStar/ardor-salem-linux && cd ardor-salem-linux
./install.sh        # installs the udev rule (asks for sudo) and ~/.local/bin/salemctl
```

The udev rule only lets the logged-in user open this one keyboard's HID device, so you don't have
to run `salemctl` as root.

## Usage

```sh
salemctl info                                  # show current settings

# lighting: -m effect, -b brightness 0-4, -s speed 0-4, -c colour, --colorful
salemctl light -m breath -c ff0080
salemctl light -m spectrum --colorful -b 2 -s 4
salemctl light -b 0                            # dim all the way

# sleep timer (1/3/5/30 minutes or never) and Windows-key lock
salemctl set --sleep 5 --win-lock on

# key remapping, stored inside the keyboard so it works everywhere
salemctl keys                                  # list keys and what they do now
salemctl remap capslock=lctrl insert=printscreen
salemctl remap pageup=ctrl+c lang1=none        # combos and disabling work too
salemctl remap capslock=default                # one key back to normal
salemctl remap --reset                         # everything back to factory

# per-key colours (switches the lighting to "custom")
salemctl keycolor all=101010 w=ff0000 a=ff0000 s=ff0000 d=ff0000

# the screen: picture or GIF, up to 8 frames
salemctl screen cat.gif
salemctl screen photo.jpg --fit contain --background 000000
salemctl screen --builtin 2                    # back to the built-in screen mode

salemctl clock                                 # set the screen clock to the PC time
```

Effects: `corrugated cloud serpentine spectrum breath static reaction ripples traverse stars
flowers roll wave cartoon rain scan surmount speed custom`.

Run `salemctl <command> --help` for all options.

## What has been tested

| Feature | Status |
|---|---|
| Reading settings, keymap, LED map | ✅ tested on hardware |
| Settings write (clock sync, sleep, effects) | ✅ tested on hardware |
| Key remapping (write + read-back verify) | ✅ tested on hardware |
| Screen images / GIFs | ✅ tested on hardware |
| Per-key colours (`keycolor`) | ⚠️ implemented from the app's code, not yet confirmed on hardware. Please report! |
| 2.4 GHz dongle (`--wireless`) | ⚠️ untested |
| Macros, Fn layer, audio-reactive / screen-capture effects | ❌ not implemented |

## Good to know

- **Screen limit is 8 frames.** The official app enforces this too, and it's probably all the memory
  the keyboard reserves for it. Longer GIFs are sampled down to 8 frames, and the frame time is
  stretched so the loop keeps its length. Uploading replaces whatever was in the custom screen slot.
  The keyboard has no command to read it back.
- **GIFs with a transparent background** are drawn on white by default. Use `--background RRGGBB` to change that.
- **Your original keymap is backed up** to `~/.config/salemctl/keymap-backup.bin` before the first
  remap, and `salemctl remap --reset` restores the factory layout. Fn can't be remapped unless you
  pass `--force`.
- Every settings change also sets the keyboard's clock, just like the Windows app does.
- `-v` prints the raw USB packets, which helps with bug reports.

## Troubleshooting

| Message | Fix |
|---|---|
| `not found` | Plug it in with the USB cable. Check `lsusb` shows `320f:5055`. |
| `no permission for /dev/hidrawN` | Install the udev rule (see Install), then unplug and replug the keyboard. |
| `no reply to command …` | If you're on the 2.4 GHz dongle, add `--wireless`. Otherwise try another USB port. |

## Contributing

Bug reports and confirmations are welcome, especially for `keycolor`, the dongle, what the
`--direction` values do per effect, and other ARDOR/Eevision keyboards. When reporting, please include
the output of `salemctl info --raw` and, if something fails, `salemctl -v <command>`.

Tests run without a keyboard: `python -m unittest discover -s tests`.

## Disclaimer

This is an unofficial project, not affiliated with ARDOR GAMING, DNS or Eevision. It writes to your
keyboard's memory the same way the official app does, but use it at your own risk. MIT licensed.
