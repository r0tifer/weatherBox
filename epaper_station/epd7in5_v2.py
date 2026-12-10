# *****************************************************************************
# * | File        :   epd7in5_v2.py (from Waveshare's epd7in5_V2.py and epdconfig.py)
# * | Author      :   Waveshare team; trimmed and adapted for the weather station
# * | Function    :   Electronic paper driver for the 7.5inch e-Paper HAT V2 (800x480)
# *----------------
# * | Upstream    :   https://github.com/waveshareteam/e-Paper
# *                   RaspberryPi_JetsonNano/python/lib/waveshare_epd/epd7in5_V2.py (V4.0)
# -----------------------------------------------------------------------------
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
#
# Changes from upstream: only the Raspberry Pi pieces are kept; the busy wait has a timeout so
# a missing or faulty panel can't hang the render run forever; images are passed as Pillow
# '1' images; the partial update writes the previous frame into the controller's OLD buffer
# itself, so it does not rely on RAM surviving deep sleep between the per-minute runs.

import time

WIDTH = 800
HEIGHT = 480

# BCM pin numbers used by the HAT
RST_PIN = 17
DC_PIN = 25
BUSY_PIN = 24
PWR_PIN = 18

BUSY_TIMEOUT = 30  # seconds; a full refresh takes about 4 s


class DisplayError(Exception):
    pass


class Hardware(object):
    # GPIO and SPI for the HAT (Waveshare's epdconfig.RaspberryPi). CS is driven by the SPI
    # controller on CE0 (GPIO 8).
    def __init__(self):
        import gpiozero
        import spidev
        self.spi = spidev.SpiDev()
        self.rst = gpiozero.LED(RST_PIN)
        self.dc = gpiozero.LED(DC_PIN)
        self.pwr = gpiozero.LED(PWR_PIN)
        # A plain input: it is only polled. Button would also turn on edge interrupts, and
        # the BUSY line toggling while that line is claimed and released every minute set
        # off a GPIO interrupt storm ("irq NN: nobody cared") that hung the Pi.
        self.busy = gpiozero.InputDevice(BUSY_PIN, pull_up=False)

    def open(self):
        self.pwr.on()
        self.spi.open(0, 0)
        self.spi.max_speed_hz = 4000000
        self.spi.mode = 0b00

    def close(self):
        self.spi.close()
        self.rst.off()
        self.dc.off()
        self.pwr.off()
        for pin in (self.rst, self.dc, self.pwr, self.busy):
            pin.close()

    def write_pin(self, pin, value):
        {RST_PIN: self.rst, DC_PIN: self.dc, PWR_PIN: self.pwr}[pin].value = 1 if value else 0

    def busy_value(self):
        return self.busy.value

    def write(self, data):
        self.spi.writebytes2(data)

    @staticmethod
    def delay_ms(ms):
        time.sleep(ms / 1000.0)


class EPD(object):
    def __init__(self, hardware=None):
        self.hw = hardware or Hardware()

    # -- Low level -------------------------------------------------------------------------

    def reset(self):
        self.hw.write_pin(RST_PIN, 1)
        self.hw.delay_ms(20)
        self.hw.write_pin(RST_PIN, 0)
        self.hw.delay_ms(2)
        self.hw.write_pin(RST_PIN, 1)
        self.hw.delay_ms(20)

    def command(self, cmd, *data):
        self.hw.write_pin(DC_PIN, 0)
        self.hw.write([cmd])
        if data:
            self.data(bytes(data))

    def data(self, payload):
        self.hw.write_pin(DC_PIN, 1)
        self.hw.write(payload)

    def wait_busy(self):
        # BUSY reads 0 while the panel works; 0x71 (get status) keeps the line updated
        deadline = time.monotonic() + BUSY_TIMEOUT
        self.command(0x71)
        while self.hw.busy_value() == 0:
            if time.monotonic() > deadline:
                raise DisplayError('The e-paper panel stayed busy; check its cable.')
            self.hw.delay_ms(10)
            self.command(0x71)
        self.hw.delay_ms(20)

    # -- Modes -----------------------------------------------------------------------------

    def open(self):
        self.hw.open()

    def init(self):
        # Full refresh mode (upstream init())
        self.reset()
        self.command(0x06, 0x17, 0x17, 0x28, 0x17)   # booster soft start
        self.command(0x01, 0x07, 0x07, 0x28, 0x17)   # power setting
        self.command(0x04)                            # power on
        self.hw.delay_ms(100)
        self.wait_busy()
        self.command(0x00, 0x1F)                      # panel setting: KW mode
        self.command(0x61, 0x03, 0x20, 0x01, 0xE0)   # resolution 800x480
        self.command(0x15, 0x00)
        self.command(0x50, 0x10, 0x07)                # VCOM and data interval
        self.command(0x60, 0x22)                      # TCON

    def init_part(self):
        # Partial refresh mode (upstream init_part())
        self.reset()
        self.command(0x00, 0x1F)
        self.command(0x04)
        self.hw.delay_ms(100)
        self.wait_busy()
        self.command(0xE0, 0x02)
        self.command(0xE5, 0x6E)

    # -- Drawing ---------------------------------------------------------------------------

    @staticmethod
    def _raw(image):
        # Pillow '1' bytes: 1 bit per pixel, MSB first, 1 = white
        if image.size != (WIDTH, HEIGHT):
            raise ValueError('The image must be {}x{}'.format(WIDTH, HEIGHT))
        return image.convert('1').tobytes()

    def display(self, image):
        # Full refresh, about 4 s. As upstream: OLD (0x10) gets 1 = white, NEW (0x13) 1 = black.
        raw = self._raw(image)
        self.command(0x10)
        self.data(raw)
        self.command(0x13)
        self.data(bytes(b ^ 0xFF for b in raw))
        self.command(0x12)
        self.hw.delay_ms(100)
        self.wait_busy()

    def display_partial(self, old_image, new_image, box):
        # Partial refresh of box (x0, y0, x1, y1), no flash. In this mode (0x50 = 0xA9) both
        # buffers take 1 = white: upstream writes only NEW and relies on OLD still holding the
        # last frame; writing OLD here as well makes the result independent of that.
        x0, y0, x1, y1 = box
        x0 = max(0, x0 // 8 * 8)
        x1 = min(WIDTH, (x1 + 7) // 8 * 8)
        y0, y1 = max(0, y0), min(HEIGHT, y1)
        if x1 <= x0 or y1 <= y0:
            return
        self.command(0x50, 0xA9, 0x07)
        self.command(0x91)                            # enter partial mode
        self.command(0x90, x0 >> 8, x0 & 0xFF, (x1 - 1) >> 8, (x1 - 1) & 0xFF,
                     y0 >> 8, y0 & 0xFF, (y1 - 1) >> 8, (y1 - 1) & 0xFF, 0x01)
        self.command(0x10)
        self.data(old_image.convert('1').crop((x0, y0, x1, y1)).tobytes())
        self.command(0x13)
        self.data(new_image.convert('1').crop((x0, y0, x1, y1)).tobytes())
        self.command(0x12)
        self.hw.delay_ms(100)
        self.wait_busy()
        self.command(0x92)                            # leave partial mode

    def sleep(self):
        # Deep sleep; Waveshare warns against leaving the panel powered between updates
        self.command(0x50, 0xF7)
        self.command(0x02)                            # power off
        self.wait_busy()
        self.command(0x07, 0xA5)                      # deep sleep
        self.hw.delay_ms(2000)

    def close(self):
        self.hw.close()
