import unittest

from tests.fake_i2c import FakeBME280, FakeBus, FakeSCD41
from epaper_station import manager, sensors


def no_sleep(seconds):
    pass


class SensorPollerTest(unittest.TestCase):
    def setUp(self):
        self.bus = FakeBus(x62=FakeSCD41(), x76=FakeBME280())
        self.opened = 0
        self.published = []

    def open_sensors(self):
        self.opened += 1
        return sensors.IndoorSensors(self.bus, sleep=no_sleep)

    def poller(self, open_sensors=None):
        return manager.SensorPoller(open_sensors or self.open_sensors,
                                    lambda **fields: self.published.append(fields),
                                    clock=lambda: 1000.0)

    def test_publishes_a_timestamped_reading(self):
        self.poller().step()
        indoor = self.published[-1]['indoor']
        self.assertEqual(indoor['co2'], 640)
        self.assertAlmostEqual(indoor['temp_c'], 25.08, places=2)
        self.assertEqual(indoor['time'], 1000.0)

    def test_sensors_are_found_once_and_reused(self):
        poller = self.poller()
        poller.step()
        poller.step()
        self.assertEqual(self.opened, 1)
        self.assertEqual(len(self.published), 2)

    def test_no_sensors_publishes_nothing_and_keeps_looking(self):
        self.bus.devices.clear()
        poller = self.poller()
        poller.step()
        poller.step()
        self.assertEqual(self.published, [])
        self.assertEqual(self.opened, 2)

    def test_sensor_that_stops_answering_is_looked_for_again(self):
        poller = self.poller()
        poller.step()
        del self.bus.devices[0x76]
        poller.step()                       # fails: nothing new published
        self.assertEqual(len(self.published), 1)
        poller.step()                       # detects again, now with the SCD41 only
        self.assertEqual(self.opened, 2)
        self.assertAlmostEqual(self.published[-1]['indoor']['temp_c'], 21.5, places=1)

    def test_missing_i2c_bus_does_not_crash(self):
        def no_bus():
            raise FileNotFoundError('/dev/i2c-1')
        poller = self.poller(no_bus)
        poller.step()
        self.assertEqual(self.published, [])


if __name__ == '__main__':
    unittest.main()
