#!/usr/bin/env python3
"""salemctl - configure the ARDOR GAMING Salem keyboard (Telink 320f:5055) on Linux.

The protocol was reverse-engineered from the vendor's Windows app ("ARDOR GAMING Salem.exe",
an Eevision OEM build). Everything goes over HID report 4 on interface 1 (vendor page 0xFF1C),
64-byte packets in both directions:

    [04, sum_lo, sum_hi, cmd, len, off0, off1, off2, data[56]]   sum = 16-bit sum of bytes 3..63

The keyboard echoes the header; reply byte 7 == 0xFF / 0xFE means the command was rejected.
Writes are wrapped in BEGIN (0x01) ... END (0x02), exactly like the Windows app does.
"""
import argparse
import datetime as dt
import glob
import json
import os
import select
import sys
import time

__version__ = '0.1.0'

VID, PID = 0x320F, 0x5055

CMD_BEGIN = 0x01
CMD_END = 0x02
CMD_INFO = 0x03           # read 0x22 bytes of device info
CMD_READ_CFG = 0x05       # read the settings block
CMD_WRITE_CFG = 0x06      # write the settings block
CMD_READ_KEYMAP = 0x07    # read keymap, 3 bytes per key
CMD_WRITE_KEYMAP = 0x09   # write keymap (offset = layer << 9)
CMD_WRITE_LEDS = 0x0B     # custom per-key colours, 3 bytes per LED
CMD_READ_LEDMAP = 0x1B    # key index -> LED index table (+ LED driver wiring)
CMD_WRITE_SCREEN = 0x21   # RGB565 frames for the 160x96 screen, 24-bit offset

INFO_LEN = 0x22
CFG_LEN, CFG_STRIDE = 0x30, 0x2D
WIRED_CHUNK, WIRELESS_CHUNK = 0x38, 0x18

# Settings block layout (offsets into the 0x30-byte block).
F_PROFILE, F_MODE, F_BRIGHTNESS, F_SPEED, F_DIRECTION, F_COLORFUL = 0, 1, 2, 3, 4, 5
F_RED, F_GREEN, F_BLUE = 6, 7, 8
F_WFLAG, F_KEY6, F_WINLOCK, F_POLLING = 0x13, 0x14, 0x15, 0x16
F_SCREEN_MODE, F_SCREEN_FRAMES = 0x21, 0x22
F_SEC, F_MIN, F_HOUR, F_WEEKDAY, F_DAY, F_MONTH = 0x23, 0x24, 0x25, 0x26, 0x27, 0x28
F_INTERVAL = 0x2A         # u16 LE, ms between animation frames
F_KEYSHAKE = 0x2C
F_SLEEP = 0x2E            # u16 LE, minutes; 0xFFFF = never

SCREEN_W, SCREEN_H, SCREEN_MAX_FRAMES = 160, 96, 8
FRAME_BYTES = SCREEN_W * SCREEN_H * 2
SCREEN_MODE_CUSTOM = 4

# Device lighting mode byte -> name (names follow the app's English UI).
MODES = {
    1: 'corrugated', 2: 'cloud', 3: 'serpentine', 4: 'spectrum', 5: 'breath', 6: 'static',
    7: 'reaction', 8: 'ripples', 9: 'traverse', 10: 'stars', 11: 'flowers', 12: 'roll',
    13: 'wave', 14: 'cartoon', 15: 'rain', 16: 'scan', 17: 'surmount', 18: 'speed', 19: 'custom',
}
MODE_CUSTOM = 19
SLEEP_CHOICES = {'1': 1, '3': 3, '5': 5, '30': 30, 'never': 0xFFFF}

# HID keyboard usages.
USAGE = {
    **{chr(ord('a') + i): 0x04 + i for i in range(26)},
    **{str((i + 1) % 10): 0x1E + i for i in range(10)},
    'enter': 0x28, 'esc': 0x29, 'backspace': 0x2A, 'tab': 0x2B, 'space': 0x2C, 'minus': 0x2D,
    'equal': 0x2E, 'lbracket': 0x2F, 'rbracket': 0x30, 'backslash': 0x31, 'hash': 0x32,
    'semicolon': 0x33, 'apostrophe': 0x34, 'grave': 0x35, 'comma': 0x36, 'dot': 0x37,
    'slash': 0x38, 'capslock': 0x39,
    **{f'f{i}': 0x3A + i - 1 for i in range(1, 13)},
    'printscreen': 0x46, 'scrolllock': 0x47, 'pause': 0x48, 'insert': 0x49, 'home': 0x4A,
    'pageup': 0x4B, 'delete': 0x4C, 'end': 0x4D, 'pagedown': 0x4E, 'right': 0x4F, 'left': 0x50,
    'down': 0x51, 'up': 0x52, 'numlock': 0x53, 'kp_slash': 0x54, 'kp_asterisk': 0x55,
    'kp_minus': 0x56, 'kp_plus': 0x57, 'kp_enter': 0x58,
    **{f'kp_{(i + 1) % 10}': 0x59 + i for i in range(10)},
    'kp_dot': 0x63, 'iso_backslash': 0x64, 'menu': 0x65, 'power': 0x66, 'kp_equal': 0x67,
    **{f'f{i}': 0x68 + i - 13 for i in range(13, 25)},
    'mute': 0x7F, 'volumeup': 0x80, 'volumedown': 0x81,
    'ro': 0x87, 'katakana': 0x88, 'yen': 0x89, 'henkan': 0x8A, 'muhenkan': 0x8B,
    'lang1': 0x90, 'lang2': 0x91,
}
USAGE_NAME = {v: k for k, v in USAGE.items()}
MODIFIERS = {'lctrl': 0x01, 'lshift': 0x02, 'lalt': 0x04, 'lgui': 0x08,
             'rctrl': 0x10, 'rshift': 0x20, 'ralt': 0x40, 'rgui': 0x80}
MOD_ALIASES = {'ctrl': 'lctrl', 'shift': 'lshift', 'alt': 'lalt', 'gui': 'lgui', 'super': 'lgui',
               'win': 'lgui', 'altgr': 'ralt'}
KEY_ALIASES = {'escape': 'esc', 'return': 'enter', 'del': 'delete', 'ins': 'insert', 'caps': 'capslock',
               'pgup': 'pageup', 'pgdn': 'pagedown', '-': 'minus', '=': 'equal', '[': 'lbracket',
               ']': 'rbracket', ';': 'semicolon', "'": 'apostrophe', ',': 'comma', '.': 'dot',
               '/': 'slash', '`': 'grave', 'bksp': 'backspace', 'lwin': 'lgui', 'rwin': 'rgui'}

# Physical keys: device key index -> name. This is the factory keymap read from the keyboard
# (ISO 68-key layout); entries are [type 0x20, modifier bits, HID usage].
LAYOUT = {
    16: 'esc', 17: '1', 18: '2', 19: '3', 20: '4', 21: '5', 22: '6', 23: '7', 24: '8', 25: '9',
    26: '0', 27: 'minus', 28: 'equal', 29: 'backspace', 30: 'insert',
    32: 'tab', 33: 'q', 34: 'w', 35: 'e', 36: 'r', 37: 't', 38: 'y', 39: 'u', 40: 'i', 41: 'o',
    42: 'p', 43: 'lbracket', 44: 'rbracket', 45: 'backslash', 46: 'delete',
    48: 'capslock', 49: 'a', 50: 's', 51: 'd', 52: 'f', 53: 'g', 54: 'h', 55: 'j', 56: 'k',
    57: 'l', 58: 'semicolon', 59: 'apostrophe', 60: 'hash', 61: 'enter', 62: 'pageup', 63: 'pagedown',
    64: 'lshift', 65: 'iso_backslash', 66: 'z', 67: 'x', 68: 'c', 69: 'v', 70: 'b', 71: 'n',
    72: 'm', 73: 'comma', 74: 'dot', 75: 'slash', 77: 'rshift', 78: 'up',
    80: 'lctrl', 81: 'lgui', 82: 'lalt', 83: 'lang2', 84: 'muhenkan', 85: 'space', 86: 'henkan',
    87: 'katakana', 88: 'lang1', 89: 'ralt', 90: 'fn', 92: 'rctrl', 93: 'left', 94: 'down',
    95: 'right',
}
KEY_INDEX = {name: idx for idx, name in LAYOUT.items()}
# Non-HID entries of the factory keymap (Fn and two firmware function slots).
SPECIAL_DEFAULTS = {90: bytes([0xA0, 0x01, 0x00]), 124: bytes([0xA0, 0x31, 0x00]),
                    125: bytes([0xA0, 0x30, 0x00])}

STATE_DIR = os.path.join(os.environ.get('XDG_CONFIG_HOME', os.path.expanduser('~/.config')), 'salemctl')


class SalemError(Exception):
    pass


def find_node():
    for d in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        try:
            uevent = open(d + '/device/uevent').read()
            desc = open(d + '/device/report_descriptor', 'rb').read()
        except OSError:
            continue
        # vendor page 0xFF1C with report id 4 = the configuration channel
        if f'{VID:08X}:{PID:08X}' in uevent and b'\x06\x1c\xff' in desc and b'\x85\x04' in desc:
            return '/dev/' + os.path.basename(d)
    raise SalemError('ARDOR Salem (320f:5055) not found. Is it plugged in by USB cable? '
                     'If lsusb shows it with another ID, try --device /dev/hidrawN and open an issue.')


class Salem:
    def __init__(self, node=None, wireless=False, verbose=False):
        self.node = node or find_node()
        try:
            self.fd = os.open(self.node, os.O_RDWR)
        except PermissionError:
            raise SalemError(f'no permission for {self.node}; install 70-ardor-salem.rules (see README)')
        self.chunk = WIRELESS_CHUNK if wireless else WIRED_CHUNK
        self.timeout = 5.0 if wireless else 1.0
        self.verbose = verbose
        self.key_count = None

    def close(self):
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- transport -------------------------------------------------------------------------
    def _drain(self):
        while select.select([self.fd], [], [], 0)[0]:
            os.read(self.fd, 64)

    def xfer(self, cmd, length=0, offset=0, data=b'', timeout=None):
        pkt = build_packet(cmd, length, offset, data)
        self._drain()
        os.write(self.fd, pkt)
        if self.verbose:
            print('>>', pkt[:16].hex(' '), file=sys.stderr)
        end = time.monotonic() + (timeout or self.timeout)
        while (left := end - time.monotonic()) > 0:
            if not select.select([self.fd], [], [], left)[0]:
                break
            rep = os.read(self.fd, 64)
            if len(rep) < 8 or rep[0] != 0x04 or rep[3] != cmd:
                continue  # keyboard input reports share this node
            if self.verbose:
                print('<<', rep[:16].hex(' '), file=sys.stderr)
            if cmd != CMD_WRITE_SCREEN and rep[7] in (0xFE, 0xFF):
                raise SalemError(f'keyboard rejected command 0x{cmd:02x} (status 0x{rep[7]:02x})')
            return rep
        raise SalemError(f'no reply to command 0x{cmd:02x}')

    def read(self, cmd, total, base=0):
        out = bytearray()
        for off in range(0, total, self.chunk):
            n = min(self.chunk, total - off)
            out += self.xfer(cmd, n, base + off)[8:8 + n]
        return bytes(out)

    def write(self, cmd, data, base=0):
        for off in range(0, len(data), self.chunk):
            part = data[off:off + self.chunk]
            self.xfer(cmd, len(part), base + off, part)

    def transaction(self, cmd, data, base=0):
        self.xfer(CMD_BEGIN)
        try:
            self.write(cmd, data, base)
        finally:
            self.xfer(CMD_END, timeout=max(self.timeout, 3.0))

    # -- device data -----------------------------------------------------------------------
    def info(self):
        data = self.read(CMD_INFO, INFO_LEN)
        if data[:2] != b'\xaa\x55':
            raise SalemError('unexpected device info: ' + data.hex(' '))
        self.key_count = data[5]
        return data

    def table_len(self):
        if self.key_count is None:
            self.info()
        return self.key_count * 3

    def read_config(self):
        profile = self.read(CMD_READ_CFG, 1)[0]
        return bytearray(self.read(CMD_READ_CFG, CFG_LEN, profile * CFG_STRIDE))

    def write_config(self, cfg, sync_clock=True):
        cfg = bytearray(cfg)
        if sync_clock:
            set_clock(cfg, dt.datetime.now())
        self.transaction(CMD_WRITE_CFG, bytes(cfg), cfg[F_PROFILE] * CFG_STRIDE)

    def read_keymap(self):
        return bytearray(self.read(CMD_READ_KEYMAP, self.table_len()))

    def write_keymap(self, keymap):
        if len(keymap) != self.table_len():
            raise SalemError('keymap has the wrong size')
        self.transaction(CMD_WRITE_KEYMAP, bytes(keymap), 0)  # layer 0

    def read_ledmap(self):
        raw = self.read(CMD_READ_LEDMAP, self.table_len())
        return {k: raw[k] for k in LAYOUT if raw[k] != 0xFF}

    def write_key_colors(self, colors):
        """colors: {key index: (r, g, b)}"""
        ledmap = self.read_ledmap()
        buf = bytearray(self.table_len())
        for k, rgb in colors.items():
            led = ledmap.get(k)
            if led is not None and led * 3 + 3 <= len(buf):
                buf[led * 3:led * 3 + 3] = bytes(rgb)
        self.transaction(CMD_WRITE_LEDS, bytes(buf), 0)

    def write_screen(self, frames):
        data = b''.join(frames)
        self.xfer(CMD_BEGIN)
        try:
            self.write(CMD_WRITE_SCREEN, data)
        finally:
            self.xfer(CMD_END, timeout=10.0)


# -- helpers ---------------------------------------------------------------------------------
def build_packet(cmd, length=0, offset=0, data=b''):
    pkt = bytearray(64)
    pkt[0], pkt[3], pkt[4] = 0x04, cmd, length
    pkt[5], pkt[6], pkt[7] = offset & 0xFF, (offset >> 8) & 0xFF, (offset >> 16) & 0xFF
    pkt[8:8 + len(data)] = data
    s = sum(pkt[3:]) & 0xFFFF
    pkt[1], pkt[2] = s & 0xFF, s >> 8
    return bytes(pkt)


def rgb565(rgb):
    """Packed RGB888 -> big-endian RGB565, the screen's pixel format."""
    out = bytearray(len(rgb) // 3 * 2)
    for i in range(len(rgb) // 3):
        r, g, b = rgb[i * 3], rgb[i * 3 + 1], rgb[i * 3 + 2]
        v = (r >> 3) << 11 | (g >> 2) << 5 | b >> 3
        out[i * 2], out[i * 2 + 1] = v >> 8, v & 0xFF
    return bytes(out)


def bcd(v):
    return (v // 10) << 4 | v % 10


def unbcd(b):
    return (b >> 4) * 10 + (b & 0xF)


def set_clock(cfg, now):
    cfg[F_SEC], cfg[F_MIN], cfg[F_HOUR] = bcd(now.second), bcd(now.minute), bcd(now.hour)
    cfg[F_WEEKDAY] = (now.weekday() + 1) % 7  # 0 = Sunday
    cfg[F_DAY], cfg[F_MONTH] = bcd(now.day), bcd(now.month)


def u16(cfg, off):
    return cfg[off] | cfg[off + 1] << 8


def put_u16(cfg, off, v):
    cfg[off], cfg[off + 1] = v & 0xFF, v >> 8


def parse_color(s):
    s = s.strip().lstrip('#')
    if len(s) == 3:
        s = ''.join(c * 2 for c in s)
    if len(s) != 6:
        raise argparse.ArgumentTypeError(f'bad colour {s!r}, use RRGGBB')
    try:
        return tuple(bytes.fromhex(s))
    except ValueError:
        raise argparse.ArgumentTypeError(f'bad colour {s!r}, use RRGGBB')


def key_index(name):
    n = name.lower()
    n = KEY_ALIASES.get(n, n)
    if n not in KEY_INDEX:
        raise SalemError(f'unknown key {name!r} (see: salemctl keys)')
    return KEY_INDEX[n]


def parse_action(spec, idx):
    """'b', 'lctrl', 'ctrl+shift+t', 'none', 'default' -> 3 keymap bytes."""
    s = spec.lower()
    if s == 'default':
        return default_entry(idx)
    if s in ('none', 'disable', 'off'):
        return bytes([0x20, 0, 0])
    mods, usage = 0, 0
    for part in s.split('+'):
        part = MOD_ALIASES.get(part, KEY_ALIASES.get(part, part))
        if part in MODIFIERS:
            mods |= MODIFIERS[part]
        elif part in USAGE and not usage:
            usage = USAGE[part]
        else:
            raise SalemError(f'cannot map to {spec!r}: unknown or repeated key {part!r}')
    return bytes([0x20, mods, usage])


def describe_action(entry):
    t, mods, usage = entry
    if t != 0x20:
        return 'fn' if bytes(entry) == SPECIAL_DEFAULTS[90] else f'special({bytes(entry).hex()})'
    parts = [name for name, bit in MODIFIERS.items() if mods & bit]
    if usage:
        parts.append(USAGE_NAME.get(usage, f'0x{usage:02x}'))
    return '+'.join(parts) or 'none'


def default_entry(idx):
    if idx in SPECIAL_DEFAULTS:
        return SPECIAL_DEFAULTS[idx]
    name = LAYOUT.get(idx)
    if name in MODIFIERS:
        return bytes([0x20, MODIFIERS[name], 0])
    return bytes([0x20, 0, USAGE.get(name, 0)])


def default_keymap(length):
    km = bytearray()
    for i in range(length // 3):
        km += default_entry(i)
    return km


def state_path(name):
    os.makedirs(STATE_DIR, exist_ok=True)
    return os.path.join(STATE_DIR, name)


def backup_keymap(keymap):
    path = state_path('keymap-backup.bin')
    if not os.path.exists(path):
        with open(path, 'wb') as f:
            f.write(keymap)
        print(f'saved the original keymap to {path}')


# -- commands --------------------------------------------------------------------------------
def cmd_info(dev, args):
    info = dev.info()
    cfg = dev.read_config()
    mode = MODES.get(cfg[F_MODE], f'0x{cfg[F_MODE]:02x}')
    sleep = u16(cfg, F_SLEEP)
    print(f'device       {dev.node}  ({dev.key_count} key slots)')
    print(f'lighting     {mode}  brightness {cfg[F_BRIGHTNESS]}/4  speed {4 - cfg[F_SPEED]}/4  '
          f'direction {cfg[F_DIRECTION]}')
    print(f'colour       #{bytes(cfg[F_RED:F_BLUE + 1]).hex()}  '
          f'({"colourful" if cfg[F_COLORFUL] else "single colour"})')
    print(f'sleep        {"never" if sleep == 0xFFFF else f"{sleep} min"}')
    print(f'windows lock {"on" if cfg[F_WINLOCK] else "off"}')
    print(f'screen       mode {cfg[F_SCREEN_MODE]}'
          f'{" (custom)" if cfg[F_SCREEN_MODE] == SCREEN_MODE_CUSTOM else ""}, '
          f'{cfg[F_SCREEN_FRAMES]} frame(s), {u16(cfg, F_INTERVAL)} ms/frame')
    print(f'clock        {unbcd(cfg[F_HOUR]):02d}:{unbcd(cfg[F_MIN]):02d}:{unbcd(cfg[F_SEC]):02d} '
          f'{unbcd(cfg[F_DAY]):02d}.{unbcd(cfg[F_MONTH]):02d}  (last set by a config write)')
    print(f'other flags  W={cfg[F_WFLAG]} key6={cfg[F_KEY6]} polling={cfg[F_POLLING]} '
          f'keyshake={cfg[F_KEYSHAKE]}')
    if args.raw:
        print('info  ', info.hex(' '))
        print('config', bytes(cfg).hex(' '))


def cmd_light(dev, args):
    cfg = dev.read_config()
    if args.mode is not None:
        cfg[F_MODE] = args.mode
    if args.brightness is not None:
        cfg[F_BRIGHTNESS] = args.brightness
    if args.speed is not None:
        cfg[F_SPEED] = 4 - args.speed
    if args.direction is not None:
        cfg[F_DIRECTION] = args.direction
    if args.color is not None:
        cfg[F_RED:F_BLUE + 1] = bytes(args.color)
        if args.colorful is None:
            cfg[F_COLORFUL] = 0
    if args.colorful is not None:
        cfg[F_COLORFUL] = int(args.colorful)
    dev.write_config(cfg)
    cmd_info(dev, argparse.Namespace(raw=False))


def cmd_set(dev, args):
    cfg = dev.read_config()
    if args.sleep is not None:
        put_u16(cfg, F_SLEEP, SLEEP_CHOICES[args.sleep])
    if args.win_lock is not None:
        cfg[F_WINLOCK] = int(args.win_lock == 'on')
    dev.write_config(cfg)  # also syncs the clock
    cmd_info(dev, argparse.Namespace(raw=False))


def cmd_keys(dev, args):
    km = dev.read_keymap()
    ledmap = dev.read_ledmap()
    print(f'{"key":15s} {"index":>5s}  {"led":>4s}  current action')
    for idx, name in sorted(LAYOUT.items()):
        action = describe_action(km[idx * 3:idx * 3 + 3])
        led = ledmap.get(idx)
        mark = '' if km[idx * 3:idx * 3 + 3] == default_entry(idx) else '   (remapped)'
        print(f'{name:15s} {idx:5d}  {"-" if led is None else led:>4}  {action}{mark}')


def cmd_remap(dev, args):
    km = dev.read_keymap()
    backup_keymap(bytes(km))
    if args.reset:
        km = default_keymap(len(km))
    for item in args.mappings:
        if '=' not in item:
            raise SalemError(f'use KEY=ACTION, got {item!r}')
        key, action = item.split('=', 1)
        idx = key_index(key)
        if LAYOUT[idx] == 'fn' and not args.force:
            raise SalemError('refusing to remap Fn (you could lose Fn shortcuts); use --force')
        km[idx * 3:idx * 3 + 3] = parse_action(action, idx)
    dev.write_keymap(km)
    if dev.read_keymap() != km:
        raise SalemError('keymap verification failed after writing')
    changed = [n for i, n in sorted(LAYOUT.items()) if km[i * 3:i * 3 + 3] != default_entry(i)]
    print('keymap written.', 'Remapped keys: ' + ', '.join(changed) if changed else 'All keys at default.')


def cmd_keycolor(dev, args):
    path = state_path('keycolors.json')
    state = {}
    if os.path.exists(path) and not args.reset:
        state = json.load(open(path))
    base = state.get('base', '000000')
    keys = state.get('keys', {})
    if args.base:
        base = bytes(args.base).hex()
    for item in args.colors:
        if '=' not in item:
            raise SalemError(f'use KEY=RRGGBB, got {item!r}')
        key, color = item.split('=', 1)
        if key.lower() == 'all':
            base, keys = bytes(parse_color(color)).hex(), {}
            continue
        keys[LAYOUT[key_index(key)]] = bytes(parse_color(color)).hex()
    colors = {i: tuple(bytes.fromhex(keys.get(n, base))) for i, n in LAYOUT.items()}
    dev.write_key_colors(colors)
    cfg = dev.read_config()
    if cfg[F_MODE] != MODE_CUSTOM:
        cfg[F_MODE] = MODE_CUSTOM
        dev.write_config(cfg)
    with open(path, 'w') as f:
        json.dump({'base': base, 'keys': keys}, f, indent=1)
    print(f'custom colours written (base #{base}, {len(keys)} individual keys); mode set to custom')


def load_frames(path, fit, max_frames, background=(255, 255, 255)):
    try:
        from PIL import Image, ImageOps, ImageSequence
    except ImportError:
        raise SalemError('the screen command needs Pillow (python-pillow)')
    frames, durations = [], []
    with Image.open(path) as img:
        for fr in ImageSequence.Iterator(img):
            # Transparent pixels keep stale colours from earlier GIF frames; flatten onto a solid
            # background instead of dropping the alpha channel.
            rgba = fr.convert('RGBA')
            flat = Image.new('RGB', rgba.size, background)
            flat.paste(rgba, mask=rgba.getchannel('A'))
            frames.append(flat)
            durations.append(fr.info.get('duration', 100) or 100)
    if len(frames) > max_frames:  # keep frames evenly spread over the animation
        step = len(frames) / max_frames
        picks = [int(i * step) for i in range(max_frames)]
        durations = [sum(durations[picks[i]:(picks[i + 1] if i + 1 < len(picks) else len(durations))])
                     for i in range(len(picks))]
        frames = [frames[p] for p in picks]
    size = (SCREEN_W, SCREEN_H)
    out = []
    for fr in frames:
        if fit == 'cover':
            fr = ImageOps.fit(fr, size, Image.LANCZOS)
        elif fit == 'contain':
            fr = ImageOps.pad(fr, size, Image.LANCZOS, color=background)
        else:
            fr = fr.resize(size, Image.LANCZOS)
        out.append(rgb565(fr.tobytes()))
    interval = round(sum(durations) / len(durations))
    return out, interval


def cmd_screen(dev, args):
    cfg = dev.read_config()
    if args.builtin is not None:
        cfg[F_SCREEN_MODE] = args.builtin
        dev.write_config(cfg)
        print(f'screen mode set to {args.builtin}')
        return
    if not args.image:
        raise SalemError('give an image/GIF, or --builtin N')
    frames, gif_interval = load_frames(args.image, args.fit, SCREEN_MAX_FRAMES, args.background)
    interval = args.interval or (gif_interval if len(frames) > 1 else u16(cfg, F_INTERVAL) or 100)
    interval = max(1, min(interval, 0xFFFF))
    print(f'uploading {len(frames)} frame(s), {interval} ms/frame ...', flush=True)
    t0 = time.monotonic()
    dev.write_screen(frames)
    cfg = dev.read_config()
    cfg[F_SCREEN_MODE] = SCREEN_MODE_CUSTOM
    cfg[F_SCREEN_FRAMES] = len(frames)
    put_u16(cfg, F_INTERVAL, interval)
    dev.write_config(cfg)
    print(f'done in {time.monotonic() - t0:.1f} s')


def cmd_clock(dev, args):
    dev.write_config(dev.read_config())
    print('keyboard clock set to', dt.datetime.now().strftime('%H:%M:%S %d.%m'))


def mode_arg(s):
    if s.isdigit():
        return int(s)
    for k, v in MODES.items():
        if v == s.lower():
            return k
    raise argparse.ArgumentTypeError(f'unknown mode {s!r}; choose from: {", ".join(MODES.values())}')


def int_range(lo, hi):
    def conv(s):
        v = int(s)
        if not lo <= v <= hi:
            raise argparse.ArgumentTypeError(f'must be {lo}..{hi}')
        return v
    return conv


def main(argv=None):
    p = argparse.ArgumentParser(prog='salemctl', description=__doc__.split('\n')[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog='lighting modes: ' + ', '.join(MODES.values()))
    p.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    p.add_argument('--device', help='hidraw node (default: autodetect)')
    p.add_argument('--wireless', action='store_true', help='use 24-byte chunks (2.4 GHz dongle)')
    p.add_argument('-v', '--verbose', action='store_true', help='print raw packets')
    sub = p.add_subparsers(dest='cmd', required=True)

    s = sub.add_parser('info', help='show current settings')
    s.add_argument('--raw', action='store_true', help='also dump the raw blocks')
    s.set_defaults(func=cmd_info)

    s = sub.add_parser('light', help='change the lighting effect')
    s.add_argument('-m', '--mode', type=mode_arg, help='effect name or number')
    s.add_argument('-b', '--brightness', type=int_range(0, 4))
    s.add_argument('-s', '--speed', type=int_range(0, 4))
    s.add_argument('-d', '--direction', type=int_range(0, 7), help='effect direction (meaning depends on effect)')
    s.add_argument('-c', '--color', type=parse_color, help='RRGGBB (implies --single-color)')
    g = s.add_mutually_exclusive_group()
    g.add_argument('--colorful', dest='colorful', action='store_true', default=None, help='rainbow colours')
    g.add_argument('--single-color', dest='colorful', action='store_false', help='use --color')
    s.set_defaults(func=cmd_light, colorful=None)

    s = sub.add_parser('set', help='sleep timer, Windows-key lock')
    s.add_argument('--sleep', choices=list(SLEEP_CHOICES), help='minutes until the lights sleep')
    s.add_argument('--win-lock', choices=['on', 'off'])
    s.set_defaults(func=cmd_set)

    s = sub.add_parser('keys', help='list keys and their current mapping')
    s.set_defaults(func=cmd_keys)

    s = sub.add_parser('remap', help='remap keys in the keyboard itself',
                       description='KEY=ACTION, e.g. capslock=lctrl  insert=printscreen  '
                                   'pageup=ctrl+c  lang1=none  capslock=default')
    s.add_argument('mappings', nargs='*')
    s.add_argument('--reset', action='store_true', help='restore the factory keymap first')
    s.add_argument('--force', action='store_true', help='allow remapping Fn')
    s.set_defaults(func=cmd_remap)

    s = sub.add_parser('keycolor', help='per-key colours (custom mode)',
                       description='KEY=RRGGBB ...; all=RRGGBB sets every key. Remembered between runs.')
    s.add_argument('colors', nargs='*')
    s.add_argument('--base', type=parse_color, help='colour for keys not listed')
    s.add_argument('--reset', action='store_true', help='forget remembered per-key colours')
    s.set_defaults(func=cmd_keycolor)

    s = sub.add_parser('screen', help='put an image or GIF (max 8 frames) on the screen')
    s.add_argument('image', nargs='?')
    s.add_argument('--fit', choices=['cover', 'contain', 'stretch'], default='cover')
    s.add_argument('--interval', type=int_range(1, 0xFFFF), help='ms per frame (default: from the GIF)')
    s.add_argument('--background', type=parse_color, default=(255, 255, 255),
                   help='RRGGBB behind transparent pixels and --fit contain borders (default ffffff)')
    s.add_argument('--builtin', type=int_range(0, 3),
                   help='switch to a built-in screen mode instead (yours came set to 2)')
    s.set_defaults(func=cmd_screen)

    s = sub.add_parser('clock', help="set the keyboard's clock to the PC time")
    s.set_defaults(func=cmd_clock)

    args = p.parse_args(argv)
    try:
        with Salem(args.device, args.wireless, args.verbose) as dev:
            args.func(dev, args)
    except SalemError as e:
        sys.exit(f'salemctl: {e}')


if __name__ == '__main__':
    main()
