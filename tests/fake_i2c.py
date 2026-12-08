# Simulated I²C bus with an SCD41 and a BME280, for the sensor tests
import struct

from tests import TESTS_DIR  # noqa: F401  (sets up sys.path)
from epaper_station.sensors import crc8


def words(*values):
    # Sensirion replies: each 16-bit word is followed by its CRC
    out = b''
    for value in values:
        word = struct.pack('>H', value)
        out += word + bytes([crc8(word)])
    return out


class FakeSCD41(object):
    def __init__(self):
        self.periodic = False
        self.ready = True
        self.co2, self.temp_c, self.humidity = 640, 21.5, 40.0
        self.pressure = None
        self.frc_reference = None
        self.frc_result = 0x8000 + 25   # correction of +25 ppm
        self.asc = None
        self.self_test = 0
        self.commands = []
        self.reply = b''
        self.corrupt = False

    def write(self, data):
        cmd = struct.unpack('>H', data[:2])[0]
        args = data[2:]
        for i in range(0, len(args), 3):
            assert crc8(args[i:i + 2]) == args[i + 2], 'bad argument CRC'
        arg = struct.unpack('>H', args[:2])[0] if args else None
        self.commands.append(cmd)
        self.reply = b''
        if cmd == 0x21B1:
            self.periodic = True
        elif cmd == 0x3F86:
            self.periodic = False
        elif cmd == 0xE4B8:
            self.reply = words(0x8006 if self.ready else 0x8000)
        elif cmd == 0xEC05:
            raw_t = round((self.temp_c + 45) * 65535 / 175)
            raw_rh = round(self.humidity * 65535 / 100)
            self.reply = words(self.co2, raw_t, raw_rh)
        elif cmd == 0xE000:
            self.pressure = arg
        elif cmd == 0x362F:
            assert not self.periodic, 'forced recalibration needs the sensor idle'
            self.frc_reference = arg
            self.reply = words(self.frc_result)
        elif cmd == 0x2416:
            assert not self.periodic
            self.asc = arg
        elif cmd == 0x3682:
            assert not self.periodic
            self.reply = words(0x1234, 0x5678, 0x9ABC)
        elif cmd == 0x3639:
            assert not self.periodic
            self.reply = words(self.self_test)
        elif cmd == 0x219D:
            assert not self.periodic
        if self.corrupt and self.reply:
            self.reply = self.reply[:-1] + bytes([self.reply[-1] ^ 0xFF])

    def read(self, n):
        assert len(self.reply) == n, (len(self.reply), n)
        return self.reply


# Calibration from the Bosch BMP280 datasheet worked example (adc_T 519888 -> 25.08 °C,
# adc_P 415148 -> 100653.27 Pa); the humidity values are typical BME280 ones
CALIB_TP = struct.pack('<HhhHhhhhhhhh', 27504, 26435, -1000, 36477, -10685, 3024, 2855, 140,
                       -7, 15500, -14600, 6000)
H1, H2, H3, H4, H5, H6 = 75, 362, 0, 314, 50, 30


class FakeBME280(object):
    def __init__(self, chip_id=0x60):
        self.registers = bytearray(256)
        self.registers[0xD0] = chip_id
        self.registers[0x88:0x88 + 24] = CALIB_TP
        self.registers[0xA1] = H1
        self.registers[0xE1:0xE3] = struct.pack('<h', H2)
        self.registers[0xE3] = H3
        self.registers[0xE4] = (H4 >> 4) & 0xFF
        self.registers[0xE5] = (H4 & 0x0F) | ((H5 & 0x0F) << 4)
        self.registers[0xE6] = (H5 >> 4) & 0xFF
        self.registers[0xE7] = H6 & 0xFF
        self.set_adc(519888, 415148, 30000)
        self.pointer = 0
        self.forced = 0

    def set_adc(self, adc_t, adc_p, adc_h):
        self.registers[0xF7:0xFA] = bytes([adc_p >> 12, (adc_p >> 4) & 0xFF, (adc_p & 0x0F) << 4])
        self.registers[0xFA:0xFD] = bytes([adc_t >> 12, (adc_t >> 4) & 0xFF, (adc_t & 0x0F) << 4])
        self.registers[0xFD:0xFF] = bytes([adc_h >> 8, adc_h & 0xFF])

    def write(self, data):
        self.pointer = data[0]
        if len(data) == 2:
            self.registers[data[0]] = data[1]
            if data[0] == 0xF4 and data[1] & 0x03 == 0x01:
                self.forced += 1

    def read(self, n):
        return bytes(self.registers[self.pointer:self.pointer + n])


class FakeBus(object):
    def __init__(self, **devices):
        # Keyword names are hex addresses, for example FakeBus(x62=FakeSCD41())
        self.devices = {int(name[1:], 16): device for name, device in devices.items()}

    def device(self, address):
        if address not in self.devices:
            raise OSError(121, 'Remote I/O error')  # no ACK, like smbus2
        return self.devices[address]

    def write(self, address, data):
        self.device(address).write(bytes(data))

    def read(self, address, n):
        return self.device(address).read(n)
