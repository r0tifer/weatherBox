import unittest

from PIL import Image

from tests import TESTS_DIR  # noqa: F401  (sets up sys.path)
from epaper_station import epd7in5_v2 as epd


class FakeHardware(object):
    # Records (command, data) pairs as the panel would see them
    def __init__(self, busy_for=0):
        self.sent = []
        self.dc = None
        self.opened = 0
        self.closed = 0
        self.busy_for = busy_for   # number of polls that report busy
        self.resets = 0

    def open(self):
        self.opened += 1

    def close(self):
        self.closed += 1

    def set_reset(self, value):
        if not value:
            self.resets += 1

    def set_dc(self, value):
        self.dc = value

    def spi(self, data):
        assert self.opened > self.closed, 'SPI used while closed'
        data = list(data)
        assert all(0 <= b <= 255 for b in data)
        if self.dc == 0:
            assert len(data) == 1
            self.sent.append([data[0], []])
        else:
            self.sent[-1][1].extend(data)

    def busy(self):
        if self.busy_for:
            self.busy_for -= 1
            return True
        return False

    def sleep_ms(self, ms):
        pass

    def data(self, command):
        # Data sent with the last use of a command
        return [d for c, d in self.sent if c == command][-1]

    def commands(self):
        # Without the status polls (0x71) sent while waiting for the panel
        return [c for c, _ in self.sent if c != 0x71]


def white():
    return Image.new('1', (epd.WIDTH, epd.HEIGHT), 1)


class FullUpdateTest(unittest.TestCase):
    def test_full_update_sends_both_frames(self):
        hw = FakeHardware()
        image = white()
        image.putpixel((0, 0), 0)          # one black pixel
        epd.EPD(hw).full(image)
        new = hw.data(0x13)
        self.assertEqual(len(new), 800 * 480 // 8)
        self.assertEqual(new[0], 0x80)     # 1 = black in full-refresh mode
        self.assertEqual(set(new[1:]), {0})
        self.assertEqual(hw.data(0x10), [b ^ 0xFF for b in new])
        self.assertEqual(hw.data(0x61), [0x03, 0x20, 0x01, 0xE0])  # 800 x 480
        self.assertEqual(hw.commands()[-1], 0x12)  # refresh last
        self.assertEqual(hw.resets, 1)

    def test_wrong_size_is_refused(self):
        with self.assertRaises(ValueError):
            epd.EPD(FakeHardware()).full(Image.new('1', (480, 800), 1))


class PartialUpdateTest(unittest.TestCase):
    def test_window_is_widened_to_whole_bytes(self):
        hw = FakeHardware()
        old, new = white(), white()
        new.putpixel((13, 5), 0)
        epd.EPD(hw).partial(old, new, (13, 5, 20, 9))
        # x 8..23 (2 bytes wide), y 5..8; the end coordinates are inclusive
        self.assertEqual(hw.data(0x90), [0, 8, 0, 23, 0, 5, 0, 8, 0x01])
        self.assertEqual(hw.data(0x50), [0xA9, 0x07])
        new_data = hw.data(0x13)
        self.assertEqual(len(new_data), 2 * 4)
        self.assertEqual(new_data[0], 0xFB)   # 1 = white in partial mode; x=13 is bit 2
        self.assertEqual(set(new_data[1:]), {0xFF})
        # The previous frame is resent too: the panel's memory is lost while it is powered off
        self.assertEqual(hw.data(0x10), [0xFF] * 8)
        self.assertEqual(hw.commands()[-1], 0x12)

    def test_window_reaching_the_right_edge(self):
        hw = FakeHardware()
        epd.EPD(hw).partial(white(), white(), (793, 470, 800, 480))
        self.assertEqual(hw.data(0x90), [0x03, 0x18, 0x03, 0x1F, 0x01, 0xD6, 0x01, 0xDF, 0x01])
        self.assertEqual(len(hw.data(0x13)), 1 * 10)


class BusyAndSleepTest(unittest.TestCase):
    def test_waits_while_busy(self):
        hw = FakeHardware(busy_for=5)
        epd.EPD(hw).full(white())
        self.assertEqual(hw.busy_for, 0)

    def test_stuck_busy_raises_instead_of_hanging(self):
        clock = iter(range(0, 1000, 10))
        hw = FakeHardware(busy_for=10 ** 6)
        panel = epd.EPD(hw, monotonic=lambda: next(clock))
        with self.assertRaises(epd.DisplayError):
            panel.full(white())
        self.assertEqual(hw.closed, 1)
        panel.sleep()  # display.show always calls this; it must not use the closed SPI bus
        self.assertEqual(hw.closed, 1)

    def test_sleep_powers_off_and_closes(self):
        hw = FakeHardware()
        panel = epd.EPD(hw)
        panel.full(white())
        panel.sleep()
        self.assertEqual(hw.commands()[-2:], [0x02, 0x07])
        self.assertEqual(hw.data(0x07), [0xA5])
        self.assertEqual(hw.closed, 1)


if __name__ == '__main__':
    unittest.main()
