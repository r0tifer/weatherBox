import struct
import threading
import unittest
from unittest import mock

from epaper_station import manager, sensors

# The BMP280 datasheet's worked example (section 3.12)
CAL = (27504, 26435, -1000, 36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000)
ADC_T, ADC_P = 519888, 415148


def word(value):
    pair = bytes([value >> 8, value & 0xFF])
    return pair + bytes([sensors.crc8(pair)])


class FakeBus(object):
    # A BMP280 at 0x77 and an SCD41 at 0x62, answering only what the drivers ask
    def __init__(self, bmp=True, scd=True, chip_id=0x58):
        self.bmp, self.scd, self.chip_id = bmp, scd, chip_id
        self.last_command = None
        self.written = []
        self.ready = True
        self.scd_reading = (640, 25.0, 40.0)

    # BMP280 (register access)
    def read_reg(self, address, register, length):
        if not self.bmp or address != 0x77:
            raise OSError('no device')
        if register == 0xD0:
            return bytes([self.chip_id])
        if register == 0x88:
            return struct.pack('<HhhHhhhhhhhh', *CAL)
        if register == 0xF3:
            return b'\x00'
        if register == 0xF7:
            return bytes([ADC_P >> 12, (ADC_P >> 4) & 0xFF, (ADC_P & 0xF) << 4,
                          ADC_T >> 12, (ADC_T >> 4) & 0xFF, (ADC_T & 0xF) << 4])
        raise AssertionError(hex(register))

    def write_reg(self, address, register, value):
        if not self.bmp or address != 0x77:
            raise OSError('no device')

    # SCD41 (raw commands)
    def write(self, address, data):
        if not self.scd or address != 0x62:
            raise OSError('no device')
        self.last_command = (data[0] << 8) | data[1]
        self.written.append(list(data))

    def read(self, address, length):
        if not self.scd or address != 0x62:
            raise OSError('no device')
        if self.last_command == 0x3682:
            return word(0x1234) + word(0x5678) + word(0x9ABC)
        if self.last_command == 0xE4B8:
            return word(0x8006 if self.ready else 0x8000)
        if self.last_command == 0xEC05:
            co2, temp, rh = self.scd_reading
            return (word(co2) + word(round((temp + 45) * 65535 / 175)) +
                    word(round(rh * 65535 / 100)))
        raise AssertionError(hex(self.last_command))


class SensorTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(sensors.time, 'sleep')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_bmp280_datasheet_example(self):
        temperature, pressure = sensors.bmp280_compensate(CAL, ADC_T, ADC_P)
        self.assertAlmostEqual(temperature, 25.08, places=2)
        self.assertAlmostEqual(pressure, 100653.27, places=1)

    def test_crc_datasheet_example(self):
        self.assertEqual(sensors.crc8(b'\xbe\xef'), 0x92)

    def test_bad_crc_is_rejected(self):
        with self.assertRaises(sensors.SensorError):
            sensors._words(b'\xbe\xef\x00')

    def test_humidity_at_another_temperature(self):
        self.assertAlmostEqual(sensors.humidity_at(40, 25, 25), 40)
        # Air measured at a warm sensor is more humid at the cooler room temperature
        self.assertAlmostEqual(sensors.humidity_at(40, 27, 22), 53.9, places=1)
        self.assertEqual(sensors.humidity_at(90, 30, 10), 100)

    def test_both_sensors(self):
        bus = FakeBus()
        found = sensors.Sensors(bus)
        self.assertEqual(found.detect(), ['BMP280', 'SCD41'])
        reading = found.read()
        self.assertEqual(reading['co2'], 640)
        self.assertAlmostEqual(reading['temp_c'], 25.08, places=2)
        self.assertAlmostEqual(reading['pressure_hpa'], 1006.53, places=2)
        self.assertAlmostEqual(reading['humidity'], 40, delta=0.5)  # nearly the same temperature
        # The SCD41 was given the pressure for its altitude correction
        self.assertIn([0xE0, 0x00, 0x03, 0xEF, sensors.crc8(b'\x03\xef')], bus.written)
        # Periodic measurement was stopped, then started again
        self.assertEqual(bus.written[0][:2], [0x3F, 0x86])
        self.assertIn([0x21, 0xB1], bus.written)

    def test_scd41_warmer_than_room(self):
        bus = FakeBus()
        bus.scd_reading = (640, 30.0, 30.0)
        found = sensors.Sensors(bus)
        found.detect()
        self.assertGreater(found.read()['humidity'], 30)

    def test_scd41_keeps_last_reading_between_measurements(self):
        bus = FakeBus()
        found = sensors.Sensors(bus)
        found.detect()
        found.read()
        bus.ready = False
        self.assertEqual(found.read()['co2'], 640)

    def test_only_scd41(self):
        found = sensors.Sensors(FakeBus(bmp=False))
        self.assertEqual(found.detect(), ['SCD41'])
        reading = found.read()
        self.assertEqual((reading['co2'], reading['pressure_hpa']), (640, None))
        self.assertAlmostEqual(reading['temp_c'], 25.0, places=1)
        self.assertAlmostEqual(reading['humidity'], 40.0, places=1)

    def test_only_bmp280(self):
        found = sensors.Sensors(FakeBus(scd=False))
        self.assertEqual(found.detect(), ['BMP280'])
        reading = found.read()
        self.assertIsNone(reading['co2'])
        self.assertIsNone(reading['humidity'])
        self.assertIsNotNone(reading['temp_c'])

    def test_bme280_is_not_mistaken_for_bmp280(self):
        self.assertEqual(sensors.Sensors(FakeBus(chip_id=0x60, scd=False)).detect(), [])

    def test_failed_sensor_is_dropped(self):
        bus = FakeBus()
        found = sensors.Sensors(bus)
        found.detect()
        bus.scd = False
        reading = found.read()
        self.assertIsNone(reading['co2'])
        self.assertEqual(found.found(), ['BMP280'])


class SensorLoopTest(unittest.TestCase):
    def test_publishes_readings_and_redetects_missing_sensor(self):
        bus = FakeBus(scd=False)
        found = sensors.Sensors(bus)
        published = []
        stop = threading.Event()
        clock = [0]
        waits = []

        def wait(seconds):
            waits.append(seconds)
            clock[0] += seconds
            if len(waits) >= 12:
                stop.set()

        with mock.patch.object(sensors.time, 'sleep'), \
                mock.patch.object(stop, 'wait', side_effect=wait):
            manager.sensor_loop(found, lambda **f: published.append(f), stop,
                                clock=lambda: clock[0], wall_clock=lambda: 5.0)
        self.assertEqual(published[0], {'sensors_found': ['BMP280']})
        self.assertEqual(published[1]['sensors']['time'], 5.0)
        self.assertIsNone(published[1]['sensors']['co2'])

    def test_redetect_finds_sensor_plugged_in_later(self):
        bus = FakeBus(scd=False)
        found = sensors.Sensors(bus)
        published = []
        stop = threading.Event()
        clock = [0]

        def wait(seconds):
            clock[0] += seconds
            if clock[0] >= 90:
                bus.scd = True
            if clock[0] >= 400:
                stop.set()

        with mock.patch.object(sensors.time, 'sleep'), \
                mock.patch.object(stop, 'wait', side_effect=wait):
            manager.sensor_loop(found, lambda **f: published.append(f), stop,
                                clock=lambda: clock[0], wall_clock=lambda: 5.0)
        self.assertEqual(published[-1]['sensors_found'], ['BMP280', 'SCD41'])
        self.assertEqual(published[-1]['sensors']['co2'], 640)


class ButtonTest(unittest.TestCase):
    def test_reserved_pin_disables_button(self):
        with self.assertLogs('epaper_station.manager', 'WARNING'):
            self.assertIsNone(manager.start_button(object(), 17))


if __name__ == '__main__':
    unittest.main()
