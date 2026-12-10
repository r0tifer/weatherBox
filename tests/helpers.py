import tempfile
import unittest
from unittest import mock

from tests import TESTS_DIR  # noqa: F401  (sets up sys.path)
from epaper_station import geocode, runtime_state, settings


class TempStationTest(unittest.TestCase):
    # Points the settings file and runtime state directory at a temporary folder
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [
                (settings, 'CONFIG_FILE', self.tmp.name + '/config.json'),
                (settings, 'LEGACY_GEO_FILE', self.tmp.name + '/geo_ip.json'),
                (settings, 'WLAN_ADDRESS_FILE', self.tmp.name + '/address'),
                (runtime_state, 'STATE_DIR', self.tmp.name + '/run'),
                # Never look up this machine's real IP location from a test
                (geocode, 'ip_location', lambda: None)]:
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        with open(self.tmp.name + '/address', 'w') as out_file:
            out_file.write('b8:27:eb:12:1a:2b\n')
