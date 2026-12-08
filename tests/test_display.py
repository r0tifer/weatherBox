import unittest

from PIL import Image, ImageDraw

from tests.helpers import TempStationTest
from epaper_station import display, epd7in5_v2


def frame(clock='10:42', extra=''):
    image = Image.new('1', (800, 480), 255)
    draw = ImageDraw.Draw(image)
    draw.text((20, 10), clock, fill=0)
    draw.text((20, 300), extra, fill=0)
    return image


class FakePanel(object):
    # Records calls instead of talking to the hardware
    calls = []

    def __getattr__(self, name):
        return lambda *args: FakePanel.calls.append((name,) + args)


class DisplayTest(TempStationTest):
    CFG = {'partial_refresh': True, 'full_refresh_minutes': 60}

    def setUp(self):
        super().setUp()
        FakePanel.calls = []

    def show(self, image, mode='normal', cfg=None, now=1000.0):
        return display.show(image, mode, cfg or self.CFG, panel_factory=FakePanel, now=now)

    def names(self):
        names = [c[0] for c in FakePanel.calls]
        FakePanel.calls = []
        return names

    def test_first_frame_after_boot_is_a_full_refresh(self):
        self.assertEqual(self.show(frame()), 'full')
        self.assertEqual(self.names(), ['open', 'init', 'display', 'sleep', 'close'])

    def test_unchanged_frame_does_nothing(self):
        self.show(frame())
        self.names()
        self.assertEqual(self.show(frame(), now=1060), 'none')
        self.assertEqual(self.names(), [])

    def test_clock_change_is_a_partial_refresh_of_the_clock(self):
        self.show(frame('10:42'))
        self.names()
        self.assertEqual(self.show(frame('10:43'), now=1060), 'partial')
        call = [c for c in FakePanel.calls if c[0] == 'display_partial'][0]
        old, new, box = call[1:]
        self.assertEqual(old.tobytes(), frame('10:42').tobytes())
        x0, y0, x1, y1 = box
        self.assertLess(y1, 40)  # only the clock area
        self.assertEqual(self.names(), ['open', 'init_part', 'display_partial', 'sleep', 'close'])

    def test_mode_change_is_a_full_refresh(self):
        self.show(frame())
        self.assertEqual(self.show(frame('10:43'), mode='hotspot', now=1060), 'full')

    def test_full_refresh_every_hour(self):
        self.show(frame('10:00'), now=0)
        self.assertEqual(self.show(frame('10:59'), now=3540), 'partial')
        self.assertEqual(self.show(frame('11:00'), now=3600), 'full')
        self.assertEqual(self.show(frame('11:01'), now=3660), 'partial')

    def test_without_partial_refresh_it_updates_every_five_minutes(self):
        cfg = {'partial_refresh': False, 'full_refresh_minutes': 60}
        self.show(frame('10:00'), cfg=cfg, now=0)
        self.assertEqual(self.show(frame('10:01'), cfg=cfg, now=60), 'none')
        self.assertEqual(self.show(frame('10:05'), cfg=cfg, now=300), 'full')

    def test_failed_update_releases_pins_and_forces_full_refresh_next_time(self):
        self.show(frame())

        class Broken(FakePanel):
            def display_partial(self, *args):
                raise epd7in5_v2.DisplayError('busy')

        with self.assertRaises(epd7in5_v2.DisplayError):
            display.show(frame('10:43'), 'normal', self.CFG, panel_factory=Broken, now=1060)
        self.assertEqual(self.names()[-1], 'close')
        # The panel may show anything now, so the saved frame must not be trusted
        self.assertEqual(self.show(frame('10:43'), now=1120), 'full')


class FakeHardware(object):
    def __init__(self, busy=1):
        self.log = []
        self.dc = 0
        self.busy = busy

    def write_pin(self, pin, value):
        if pin == epd7in5_v2.DC_PIN:
            self.dc = value

    def write(self, data):
        self.log.append(('data' if self.dc else 'cmd', bytes(data)))

    def busy_value(self):
        return self.busy

    def delay_ms(self, ms):
        pass


class DriverTest(unittest.TestCase):
    def commands(self, hw):
        return [d[0] for kind, d in hw.log if kind == 'cmd']

    def test_full_display_sends_both_buffers(self):
        hw = FakeHardware()
        epd = epd7in5_v2.EPD(hw)
        image = frame()
        epd.display(image)
        data = [d for kind, d in hw.log if kind == 'data']
        self.assertEqual(data[0], image.tobytes())
        self.assertEqual(data[1], bytes(b ^ 0xFF for b in image.tobytes()))
        self.assertEqual(self.commands(hw)[:3], [0x10, 0x13, 0x12])

    def test_partial_window_is_byte_aligned(self):
        hw = FakeHardware()
        epd = epd7in5_v2.EPD(hw)
        epd.display_partial(frame('10:42'), frame('10:43'), (21, 10, 60, 30))
        window = [d for kind, d in hw.log if kind == 'data'][1]
        self.assertEqual(list(window), [0, 16, 0, 63, 0, 10, 0, 29, 1])
        old, new = [d for kind, d in hw.log if kind == 'data'][2:4]
        self.assertEqual(len(old), len(new))
        self.assertEqual(len(new), (64 - 16) // 8 * 20)
        self.assertEqual(self.commands(hw), [0x50, 0x91, 0x90, 0x10, 0x13, 0x12, 0x71, 0x92])

    def test_busy_panel_times_out(self):
        hw = FakeHardware(busy=0)
        epd = epd7in5_v2.EPD(hw)
        from unittest import mock
        with mock.patch.object(epd7in5_v2, 'BUSY_TIMEOUT', 0):
            with self.assertRaises(epd7in5_v2.DisplayError):
                epd.wait_busy()


if __name__ == '__main__':
    unittest.main()
