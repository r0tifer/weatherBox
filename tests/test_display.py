import datetime
import os
from unittest import mock

from PIL import Image, ImageDraw

from tests.helpers import TempStationTest
from epaper_station import display, runtime_state


class FakePanel(object):
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def full(self, image):
        self.calls.append(('full', None))
        if self.fail:
            raise display.DisplayError('stuck')

    def partial(self, old_image, new_image, box):
        self.calls.append(('partial', box))
        self.old = old_image

    def sleep(self):
        self.calls.append(('sleep', None))


def frame(text_box=None):
    image = Image.new('1', (800, 480), 1)
    if text_box:
        ImageDraw.Draw(image).rectangle(text_box, fill=0)
    return image


def at(hour, minute):
    return datetime.datetime(2026, 10, 28, hour, minute).timestamp()


class ShowTest(TempStationTest):
    def setUp(self):
        super().setUp()
        self.panels = []
        patcher = mock.patch.object(display, 'open_panel', self.open_panel)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fail = False

    def open_panel(self):
        panel = FakePanel(self.fail)
        self.panels.append(panel)
        return panel

    def show(self, image, mode='normal', now=at(10, 0)):
        return display.show(image, mode, now=now)

    def test_first_update_after_boot_is_full(self):
        self.assertEqual(self.show(frame()), 'full')
        self.assertEqual(self.panels[-1].calls, [('full', None), ('sleep', None)])

    def test_unchanged_screen_is_not_updated(self):
        self.show(frame((10, 10, 20, 20)))
        self.assertEqual(self.show(frame((10, 10, 20, 20)), now=at(10, 1)), 'none')
        self.assertEqual(len(self.panels), 1)  # the panel was not even powered up

    def test_changed_area_gets_a_partial_update(self):
        self.show(frame())
        self.assertEqual(self.show(frame((100, 10, 120, 30)), now=at(10, 1)), 'partial')
        self.assertEqual(self.panels[-1].calls, [('partial', (100, 10, 121, 31)), ('sleep', None)])
        self.assertEqual(self.panels[-1].old.getpixel((110, 20)), 255)  # previous frame, all white

    def test_mode_change_is_full(self):
        self.show(frame())
        self.assertEqual(self.show(frame((0, 0, 5, 5)), mode='hotspot', now=at(10, 1)), 'full')

    def test_full_refresh_at_the_top_of_each_hour(self):
        self.show(frame(), now=at(10, 58))
        self.assertEqual(self.show(frame((0, 0, 5, 5)), now=at(10, 59)), 'partial')
        self.assertEqual(self.show(frame((0, 0, 9, 9)), now=at(11, 0)), 'full')
        self.assertEqual(self.show(frame((0, 0, 7, 7)), now=at(11, 1)), 'partial')

    def test_hourly_refresh_happens_even_without_changes(self):
        self.show(frame(), now=at(10, 30))
        self.assertEqual(self.show(frame(), now=at(11, 0)), 'full')

    def test_clock_going_backwards_forces_full(self):
        self.show(frame(), now=at(12, 0))
        self.assertEqual(self.show(frame((0, 0, 5, 5)), now=at(9, 0)), 'full')

    def test_failed_update_forgets_the_frame(self):
        self.show(frame())
        self.fail = True
        with self.assertRaises(display.DisplayError):
            self.show(frame((0, 0, 5, 5)), mode='hotspot', now=at(10, 1))
        self.assertEqual(self.panels[-1].calls[-1], ('sleep', None))  # powered down anyway
        self.assertFalse(os.path.exists(os.path.join(runtime_state.STATE_DIR, 'last_frame.png')))
        self.fail = False
        # What is on the panel is unknown now, so the next update is full
        self.assertEqual(self.show(frame((0, 0, 5, 5)), mode='hotspot', now=at(10, 2)), 'full')

    def test_corrupt_saved_frame_means_full(self):
        self.show(frame())
        with open(os.path.join(runtime_state.STATE_DIR, 'last_frame.png'), 'w') as out:
            out.write('not an image')
        self.assertEqual(self.show(frame((0, 0, 5, 5)), now=at(10, 1)), 'full')

    def test_rotation(self):
        image = frame((0, 0, 9, 9))  # top-left corner
        self.assertEqual(display.show(image, 'normal', now=at(10, 0), rotate_180=True), 'full')
        saved = Image.open(os.path.join(runtime_state.STATE_DIR, 'last_frame.png'))
        self.assertEqual(saved.getpixel((799, 479)), 0)  # ends up bottom-right on the panel
