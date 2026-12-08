# -*- coding:utf-8 -*-

# Driver for the Waveshare 7.5" e-Paper V2 (800×480, black and white) on SPI.
#
# The panel commands come from Waveshare's epd7in5_V2.py and epdconfig.py
# (https://github.com/waveshareteam/e-Paper, RaspberryPi_JetsonNano/python/lib/waveshare_epd).
# This version takes Pillow images, resends the previous frame for partial updates (the panel
# is powered off between the station's per-minute updates), and gives up instead of hanging
# when the panel never reports ready.
#
# Waveshare's licence for the original files:
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documnetation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to  whom the Software is
# furished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS OR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.

import time

WIDTH = 800
HEIGHT = 480

# BCM pin numbers, fixed by the Waveshare driver board (CS is the SPI bus's own CE0, GPIO 8)
RST_PIN = 17
DC_PIN = 25
BUSY_PIN = 24
PWR_PIN = 18
SPI_BUS, SPI_DEVICE, SPI_HZ = 0, 0, 4000000

BUSY_TIMEOUT = 30  # seconds; a full refresh takes about 4


class DisplayError(Exception):
    pass


class PiHardware(object):
    # gpiozero pins and spidev; only imported on the Pi
    def __init__(self):
        import gpiozero
        import spidev
        self._spi = spidev.SpiDev()
        self._rst = gpiozero.LED(RST_PIN)
        self._dc = gpiozero.LED(DC_PIN)
        self._pwr = gpiozero.LED(PWR_PIN)
        self._busy = gpiozero.Button(BUSY_PIN, pull_up=False)

    def open(self):
        self._pwr.on()
        self._spi.open(SPI_BUS, SPI_DEVICE)
        self._spi.max_speed_hz = SPI_HZ
        self._spi.mode = 0b00

    def close(self):
        self._spi.close()
        for pin in (self._rst, self._dc, self._pwr):
            pin.off()  # PWR off cuts the panel's power
        for pin in (self._rst, self._dc, self._pwr, self._busy):
            pin.close()

    def set_reset(self, value):
        self._rst.value = value

    def set_dc(self, value):
        self._dc.value = value

    def spi(self, data):
        self._spi.writebytes2(data)

    def busy(self):
        return not self._busy.value  # the BUSY line is low while the panel works

    def sleep_ms(self, ms):
        time.sleep(ms / 1000.0)


def _check_size(image):
    if image.size != (WIDTH, HEIGHT):
        raise ValueError('Image must be {}x{}, not {}x{}'.format(WIDTH, HEIGHT, *image.size))


def _window_bytes(image, x0, y0, x1, y1):
    # Pillow's 1-bit format: 8 pixels per byte, leftmost pixel in the top bit, 1 = white
    return image.convert('1').crop((x0, y0, x1, y1)).tobytes()


class EPD(object):
    def __init__(self, hw, monotonic=time.monotonic):
        self.hw = hw
        self.monotonic = monotonic
        self.is_open = False

    def _open(self):
        if not self.is_open:
            self.hw.open()
            self.is_open = True

    def close(self):
        if self.is_open:
            self.is_open = False
            self.hw.close()

    def _command(self, command, *data):
        self.hw.set_dc(0)
        self.hw.spi([command])
        if data:
            self._data(data)

    def _data(self, data):
        self.hw.set_dc(1)
        self.hw.spi(data)

    def _reset(self):
        self.hw.set_reset(1)
        self.hw.sleep_ms(20)
        self.hw.set_reset(0)
        self.hw.sleep_ms(2)
        self.hw.set_reset(1)
        self.hw.sleep_ms(20)

    def _wait(self):
        deadline = self.monotonic() + BUSY_TIMEOUT
        self._command(0x71)
        while self.hw.busy():
            if self.monotonic() > deadline:
                self.close()
                raise DisplayError('The display did not finish within {} s. Check its '
                                   'wiring.'.format(BUSY_TIMEOUT))
            self.hw.sleep_ms(10)
            self._command(0x71)
        self.hw.sleep_ms(20)

    def _init_full(self):
        self._open()
        self._reset()
        self._command(0x06, 0x17, 0x17, 0x28, 0x17)   # booster soft start
        self._command(0x01, 0x07, 0x07, 0x28, 0x17)   # power setting: VGH/VGL ±20 V, VDH/VDL ±15 V
        self._command(0x04)                           # power on
        self.hw.sleep_ms(100)
        self._wait()
        self._command(0x00, 0x1F)                     # panel setting: black/white, OTP waveform
        self._command(0x61, 0x03, 0x20, 0x01, 0xE0)   # resolution 800 x 480
        self._command(0x15, 0x00)
        self._command(0x50, 0x10, 0x07)               # VCOM and data interval
        self._command(0x60, 0x22)                     # TCON

    def _init_partial(self):
        self._open()
        self._reset()
        self._command(0x00, 0x1F)
        self._command(0x04)
        self.hw.sleep_ms(100)
        self._wait()
        self._command(0xE0, 0x02)                     # fast waveform via temperature setting
        self._command(0xE5, 0x6E)

    def _refresh(self):
        self._command(0x12)
        self.hw.sleep_ms(100)
        self._wait()

    def full(self, image):
        # Full refresh (about 4 s, flashes): clears ghosting
        _check_size(image)
        frame = bytes(b ^ 0xFF for b in _window_bytes(image, 0, 0, WIDTH, HEIGHT))  # 1 = black
        self._init_full()
        self._command(0x10)
        self._data(bytes(b ^ 0xFF for b in frame))    # "old" frame: every pixel changes
        self._command(0x13)
        self._data(frame)
        self._refresh()

    def partial(self, old_image, new_image, box):
        # Partial refresh (about 0.4 s, no flash) of box = (x0, y0, x1, y1), end exclusive.
        # The window is widened to whole bytes (multiples of 8 pixels) horizontally.
        _check_size(old_image)
        _check_size(new_image)
        x0, y0, x1, y1 = box
        x0 = max(0, x0 // 8 * 8)
        x1 = min(WIDTH, -(-x1 // 8) * 8)
        y0, y1 = max(0, y0), min(HEIGHT, y1)
        self._init_partial()
        self._command(0x50, 0xA9, 0x07)               # partial-mode data polarity: 1 = white
        self._command(0x91)                           # enter partial mode
        self._command(0x90, x0 >> 8, x0 & 0xFF, (x1 - 1) >> 8, (x1 - 1) & 0xFF,
                      y0 >> 8, y0 & 0xFF, (y1 - 1) >> 8, (y1 - 1) & 0xFF, 0x01)
        self._command(0x10)
        self._data(_window_bytes(old_image, x0, y0, x1, y1))
        self._command(0x13)
        self._data(_window_bytes(new_image, x0, y0, x1, y1))
        self._refresh()

    def sleep(self):
        # Waveshare warns against leaving the panel powered; always call after an update
        if not self.is_open:
            return  # already powered off, for example after a timeout
        try:
            self._command(0x50, 0xF7)
            self._command(0x02)                       # power off
            self._wait()
            self._command(0x07, 0xA5)                 # deep sleep
            self.hw.sleep_ms(2000)
        finally:
            self.close()
