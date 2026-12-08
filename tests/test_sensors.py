import unittest

from tests.fake_i2c import (FakeBME280, FakeBus, FakeSCD41, H1, H2, H3, H4, H5, H6, words)
from epaper_station import sensors


def no_sleep(seconds):
    pass


def int_humidity(adc_t, adc_h, t1=27504, t2=26435, t3=-1000):
    # The datasheet's integer compensation, to check the floating-point version against
    var1 = (((adc_t >> 3) - (t1 << 1)) * t2) >> 11
    var2 = (((((adc_t >> 4) - t1) * ((adc_t >> 4) - t1)) >> 12) * t3) >> 14
    v = var1 + var2 - 76800
    v = ((((adc_h << 14) - (H4 << 20) - (H5 * v)) + 16384) >> 15) * \
        (((((((v * H6) >> 10) * (((v * H3) >> 11) + 32768)) >> 10) + 2097152) * H2 + 8192) >> 14)
    v = v - (((((v >> 15) * (v >> 15)) >> 7) * H1) >> 4)
    v = min(max(v, 0), 419430400)
    return (v >> 12) / 1024.0


class CrcTest(unittest.TestCase):
    def test_datasheet_example(self):
        self.assertEqual(sensors.crc8(b'\xbe\xef'), 0x92)


class SCD41Test(unittest.TestCase):
    def setUp(self):
        self.chip = FakeSCD41()
        self.scd = sensors.SCD41(FakeBus(x62=self.chip), sleep=no_sleep)

    def test_reads_co2_temperature_and_humidity(self):
        self.scd.start()
        co2, temp_c, humidity = self.scd.read()
        self.assertTrue(self.chip.periodic)
        self.assertEqual(co2, 640)
        self.assertAlmostEqual(temp_c, 21.5, places=2)
        self.assertAlmostEqual(humidity, 40.0, places=2)

    def test_no_reading_until_data_ready(self):
        self.chip.ready = False
        self.assertIsNone(self.scd.read())
        self.assertNotIn(0xEC05, self.chip.commands)

    def test_bad_crc_is_rejected(self):
        self.chip.corrupt = True
        with self.assertRaises(sensors.SensorError):
            self.scd.read()

    def test_ambient_pressure_is_sent_in_hpa(self):
        self.scd.set_ambient_pressure(1006.6)
        self.assertEqual(self.chip.pressure, 1007)

    def test_forced_recalibration_stops_measuring_and_restarts(self):
        self.scd.start()
        correction = self.scd.calibrate_co2(420)
        self.assertEqual(self.chip.frc_reference, 420)
        self.assertEqual(correction, 25)
        self.assertTrue(self.chip.periodic)

    def test_failed_recalibration_raises(self):
        self.chip.frc_result = 0xFFFF
        with self.assertRaises(sensors.SensorError):
            self.scd.calibrate_co2(420)

    def test_automatic_self_calibration_switch(self):
        self.scd.start()
        self.scd.set_auto_calibration(False)
        self.assertEqual(self.chip.asc, 0)
        self.assertTrue(self.chip.periodic)

    def test_serial_number(self):
        self.assertEqual(self.scd.serial_number(), 0x123456789ABC)


class BME280Test(unittest.TestCase):
    def setUp(self):
        self.chip = FakeBME280()
        self.bme = sensors.BME280(FakeBus(x76=self.chip), 0x76, sleep=no_sleep)

    def test_datasheet_temperature_and_pressure(self):
        temp_c, humidity, pressure_hpa = self.bme.read()
        self.assertAlmostEqual(temp_c, 25.08, places=2)
        self.assertAlmostEqual(pressure_hpa, 1006.5327, places=2)
        self.assertEqual(self.chip.forced, 1)

    def test_humidity_matches_integer_formula(self):
        for adc_h in (26000, 30000, 33000):
            self.chip.set_adc(519888, 415148, adc_h)
            self.assertAlmostEqual(self.bme.read()[1], int_humidity(519888, adc_h), delta=0.1)

    def test_humidity_is_clamped(self):
        self.chip.set_adc(519888, 415148, 0)
        self.assertEqual(self.bme.read()[1], 0.0)
        self.chip.set_adc(519888, 415148, 65535)
        self.assertEqual(self.bme.read()[1], 100.0)

    def test_bmp280_has_no_humidity(self):
        bmp = sensors.BME280(FakeBus(x77=FakeBME280(chip_id=0x58)), 0x77, sleep=no_sleep)
        temp_c, humidity, _ = bmp.read()
        self.assertAlmostEqual(temp_c, 25.08, places=2)
        self.assertIsNone(humidity)

    def test_wrong_chip_is_refused(self):
        with self.assertRaises(sensors.SensorError):
            sensors.BME280(FakeBus(x76=FakeBME280(chip_id=0x99)), 0x76, sleep=no_sleep)


class IndoorSensorsTest(unittest.TestCase):
    def indoor(self, **devices):
        sensors_ = sensors.IndoorSensors(FakeBus(**devices), sleep=no_sleep)
        sensors_.detect()
        return sensors_

    def test_both_sensors(self):
        scd = FakeSCD41()
        reading = self.indoor(x62=scd, x77=FakeBME280()).read()
        # Temperature and humidity come from the BME280, which heats itself less
        self.assertAlmostEqual(reading['temp_c'], 25.08, places=2)
        self.assertAlmostEqual(reading['humidity'], int_humidity(519888, 30000), delta=0.1)
        self.assertAlmostEqual(reading['pressure_hpa'], 1006.53, places=2)
        self.assertEqual(reading['co2'], 640)
        self.assertEqual(scd.pressure, 1007)  # CO₂ corrected for altitude

    def test_scd41_only(self):
        reading = self.indoor(x62=FakeSCD41()).read()
        self.assertAlmostEqual(reading['temp_c'], 21.5, places=1)
        self.assertAlmostEqual(reading['humidity'], 40.0, places=1)
        self.assertIsNone(reading['pressure_hpa'])
        self.assertEqual(reading['co2'], 640)

    def test_bme280_only(self):
        reading = self.indoor(x76=FakeBME280()).read()
        self.assertAlmostEqual(reading['temp_c'], 25.08, places=2)
        self.assertIsNone(reading['co2'])

    def test_bmp280_humidity_comes_from_scd41(self):
        reading = self.indoor(x62=FakeSCD41(), x76=FakeBME280(chip_id=0x58)).read()
        self.assertAlmostEqual(reading['temp_c'], 25.08, places=2)
        self.assertAlmostEqual(reading['humidity'], 40.0, places=1)

    def test_last_co2_is_kept_while_next_is_not_ready(self):
        scd = FakeSCD41()
        indoor = self.indoor(x62=scd, x76=FakeBME280())
        indoor.read()
        scd.ready = False
        self.assertEqual(indoor.read()['co2'], 640)

    def test_no_sensors(self):
        indoor = self.indoor()
        self.assertEqual(indoor.found(), [])
        with self.assertRaises(sensors.SensorError):
            indoor.read()

    def test_a_sensor_that_stops_answering_raises(self):
        bus = FakeBus(x62=FakeSCD41(), x76=FakeBME280())
        indoor = sensors.IndoorSensors(bus, sleep=no_sleep)
        indoor.detect()
        del bus.devices[0x76]
        with self.assertRaises(sensors.SensorError):
            indoor.read()

    def test_found_lists_sensors(self):
        self.assertEqual(self.indoor(x62=FakeSCD41(), x77=FakeBME280()).found(),
                         ['SCD41 (CO₂) at 0x62', 'BME280 at 0x77'])


class ForDisplayTest(unittest.TestCase):
    READING = {'temp_c': 21.3, 'humidity': 45.2, 'pressure_hpa': 1013.25, 'co2': 641.4,
               'time': 1000.0}

    def test_imperial(self):
        self.assertEqual(sensors.for_display(self.READING, 'imperial', now=1010.0),
                         {'temp': 70, 'unit': 'F', 'humidity': 45, 'co2': 641,
                          'pressure': '29.92 inHg'})

    def test_metric(self):
        shown = sensors.for_display(self.READING, 'metric', now=1010.0)
        self.assertEqual((shown['temp'], shown['unit'], shown['pressure']), (21, 'C', '1013 hPa'))

    def test_missing_values(self):
        reading = dict(self.READING, humidity=None, pressure_hpa=None, co2=None)
        shown = sensors.for_display(reading, 'imperial', now=1010.0)
        self.assertEqual((shown['humidity'], shown['co2'], shown['pressure']), (None, None, None))

    def test_stale_or_missing_reading(self):
        self.assertIsNone(sensors.for_display(self.READING, 'imperial', now=1000.0 + 301))
        self.assertIsNone(sensors.for_display(None, 'imperial', now=1010.0))
        self.assertIsNone(sensors.for_display(dict(self.READING, temp_c=None), 'imperial',
                                              now=1010.0))


if __name__ == '__main__':
    unittest.main()
