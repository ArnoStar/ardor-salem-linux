"""Offline tests: no keyboard needed. Fixtures were captured from a real Salem (firmware as shipped)."""
import datetime as dt
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import salemctl as s  # noqa: E402

# Factory keymap as read from the keyboard with command 0x07 (128 slots x 3 bytes).
FACTORY_KEYMAP = bytes.fromhex(
    '200000200000200000200000200000200000200000200000200000200000200000200000200000200000200000200000'
    '20002920001e20001f20002020002120002220002320002420002520002620002720002d20002e20002a200049200000'
    '20002b20001420001a20000820001520001720001c20001820000c20001220001320002f20003020003120004c200000'
    '20003920000420001620000720000920000a20000b20000d20000e20000f20003320003420003220002820004b20004e'
    '20020020006420001d20001b200006200019200005200011200010200036200037200038200000202000200052200000'
    '20010020080020040020009120008b20002c20008a200088200090204000a0010020000020100020005020005120004f'
    '200000200000200000200000200000200000200000200000200000200000200000200000200000200000200000200000'
    '200000200000200000200000200000200000200000200000200000200000200000200000a03100a03000200000200000')


class PacketTest(unittest.TestCase):
    def test_header_matches_captured_requests(self):
        # requests the Windows app sends, as observed on the wire
        self.assertEqual(s.build_packet(s.CMD_INFO, 0x22)[:8].hex(' '), '04 25 00 03 22 00 00 00')
        self.assertEqual(s.build_packet(s.CMD_READ_CFG, 0x30)[:8].hex(' '), '04 35 00 05 30 00 00 00')

    def test_checksum_covers_payload_and_24bit_offset(self):
        pkt = s.build_packet(s.CMD_WRITE_SCREEN, 3, 0x012345, b'\xff\x01\x02')
        self.assertEqual(len(pkt), 64)
        self.assertEqual(pkt[5:8], b'\x45\x23\x01')
        total = sum(pkt[3:])
        self.assertEqual(pkt[1] | pkt[2] << 8, total & 0xFFFF)


class KeymapTest(unittest.TestCase):
    def test_default_keymap_is_factory(self):
        self.assertEqual(s.default_keymap(len(FACTORY_KEYMAP)), FACTORY_KEYMAP)

    def test_layout_names_match_factory_usages(self):
        for idx, name in s.LAYOUT.items():
            entry = FACTORY_KEYMAP[idx * 3:idx * 3 + 3]
            self.assertEqual(s.describe_action(entry), name, f'key index {idx}')

    def test_parse_action(self):
        caps = s.key_index('capslock')
        self.assertEqual(s.parse_action('lctrl', caps), bytes([0x20, 0x01, 0x00]))
        self.assertEqual(s.parse_action('ctrl+shift+t', caps), bytes([0x20, 0x03, 0x17]))
        self.assertEqual(s.parse_action('none', caps), bytes([0x20, 0, 0]))
        self.assertEqual(s.parse_action('default', caps), bytes([0x20, 0, 0x39]))
        with self.assertRaises(s.SalemError):
            s.parse_action('ctrl+nope', caps)
        with self.assertRaises(s.SalemError):
            s.parse_action('a+b', caps)  # only one non-modifier key per slot

    def test_aliases(self):
        self.assertEqual(s.key_index('Escape'), s.key_index('esc'))
        with self.assertRaises(s.SalemError):
            s.key_index('f5')  # no such physical key on this board


class ConfigTest(unittest.TestCase):
    def test_clock_is_bcd_with_sunday_zero(self):
        cfg = bytearray(s.CFG_LEN)
        s.set_clock(cfg, dt.datetime(2026, 12, 13, 10, 51, 59))  # a Sunday
        self.assertEqual(bytes(cfg[s.F_SEC:s.F_MONTH + 1]).hex(' '), '59 51 10 00 13 12')


class ScreenTest(unittest.TestCase):
    def test_rgb565_big_endian(self):
        self.assertEqual(s.rgb565(bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255])),
                         bytes.fromhex('f800 07e0 001f ffff'))

    def test_transparent_gif_gets_solid_background(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow not installed')
        frames = []
        for i in range(20):
            im = Image.new('RGBA', (200, 200), (i * 10, 50, 50, 0))  # junk colour under alpha 0
            im.paste((0, 0, 0, 255), (80, 80, 120, 120))
            frames.append(im)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 't.gif')
            frames[0].save(path, save_all=True, append_images=frames[1:], duration=50, loop=0,
                           disposal=2)
            out, interval = s.load_frames(path, 'contain', s.SCREEN_MAX_FRAMES)
        self.assertEqual(len(out), s.SCREEN_MAX_FRAMES)
        self.assertEqual(interval, 125)  # 20 x 50 ms spread over 8 frames
        for frame in out:
            self.assertEqual(len(frame), s.FRAME_BYTES)
            self.assertEqual(frame[:2], b'\xff\xff')  # top-left corner is white


if __name__ == '__main__':
    unittest.main()
