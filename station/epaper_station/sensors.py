# -*- coding:utf-8 -*-

# Indoor sensors on the Pi's I2C bus 1:
#   Adafruit BMP280 (0x77, or 0x76 with SDO tied to GND): temperature and pressure
#   SCD41 (0x62): CO2, plus its own temperature and humidity
# The BMP280 has no humidity sensor, so humidity comes from the SCD41. The SCD41 runs warmer
# than the room, so its relative humidity is converted to the BMP280's temperature through
# the dew point. The SCD41 measures continuously (every 5 s), so the long-running service owns
# the sensors; the render run only reads what the service published in runtime_state.
#
# Run python3 -m epaper_station.sensors on the Pi to print one reading.

import logging
import math
import time

log = logging.getLogger(__name__)

BMP280_ADDRESSES = (0x77, 0x76)
BMP280_CHIP_ID = 0x58
SCD41_ADDRESS = 0x62

# Magnus formula constants (Sensirion's application note, -45 to 60 °C)
MAGNUS_B = 17.62
MAGNUS_C = 243.12


class SensorError(Exception):
    pass


class I2CBus(object):
    # The few raw I2C operations the drivers need, on smbus2. Tests pass a fake with the
    # same four methods.
    def __init__(self, bus_number=1):
        from smbus2 import SMBus, i2c_msg
        self._msg = i2c_msg
        self.bus = SMBus(bus_number)

    def write(self, address, data):
        self.bus.i2c_rdwr(self._msg.write(address, list(data)))

    def read(self, address, length):
        msg = self._msg.read(address, length)
        self.bus.i2c_rdwr(msg)
        return bytes(msg)

    def read_reg(self, address, register, length):
        return bytes(self.bus.read_i2c_block_data(address, register, length))

    def write_reg(self, address, register, value):
        self.bus.write_byte_data(address, register, value)

    def close(self):
        self.bus.close()


# ---------------------------------------------------------------------------------------------
# BMP280

def bmp280_compensate(cal, adc_t, adc_p):
    """Datasheet floating-point compensation. Returns (temperature °C, pressure Pa)."""
    t1, t2, t3, p1, p2, p3, p4, p5, p6, p7, p8, p9 = cal
    var1 = (adc_t / 16384.0 - t1 / 1024.0) * t2
    var2 = ((adc_t / 131072.0 - t1 / 8192.0) ** 2) * t3
    t_fine = var1 + var2
    temperature = t_fine / 5120.0

    var1 = t_fine / 2.0 - 64000.0
    var2 = var1 * var1 * p6 / 32768.0
    var2 = var2 + var1 * p5 * 2.0
    var2 = var2 / 4.0 + p4 * 65536.0
    var1 = (p3 * var1 * var1 / 524288.0 + p2 * var1) / 524288.0
    var1 = (1.0 + var1 / 32768.0) * p1
    if var1 == 0:
        return temperature, None
    pressure = 1048576.0 - adc_p
    pressure = (pressure - var2 / 4096.0) * 6250.0 / var1
    var1 = p9 * pressure * pressure / 2147483648.0
    var2 = pressure * p8 / 32768.0
    return temperature, pressure + (var1 + var2 + p7) / 16.0


def _calibration(raw):
    # 0x88..0x9F: T1 unsigned, T2/T3 signed, P1 unsigned, P2..P9 signed, all little endian
    values = []
    for i in range(12):
        value = raw[2 * i] | (raw[2 * i + 1] << 8)
        if i not in (0, 3) and value >= 0x8000:
            value -= 0x10000
        values.append(value)
    return tuple(values)


class BMP280(object):
    def __init__(self, bus, address):
        self.bus = bus
        self.address = address
        self.cal = _calibration(bus.read_reg(address, 0x88, 24))
        bus.write_reg(address, 0xF5, 0x00)  # no IIR filter, standby irrelevant in forced mode

    @classmethod
    def detect(cls, bus):
        for address in BMP280_ADDRESSES:
            try:
                chip_id = bus.read_reg(address, 0xD0, 1)[0]
            except OSError:
                continue
            if chip_id == BMP280_CHIP_ID:
                return cls(bus, address)
            log.warning('Device at 0x%02x has chip ID 0x%02x, not a BMP280', address, chip_id)
        return None

    def read(self):
        # Forced mode: temperature x2, pressure x16 oversampling, about 40 ms
        self.bus.write_reg(self.address, 0xF4, (2 << 5) | (5 << 2) | 1)
        for _ in range(20):
            time.sleep(0.01)
            if not self.bus.read_reg(self.address, 0xF3, 1)[0] & 0x08:
                break
        raw = self.bus.read_reg(self.address, 0xF7, 6)
        adc_p = (raw[0] << 12) | (raw[1] << 4) | (raw[2] >> 4)
        adc_t = (raw[3] << 12) | (raw[4] << 4) | (raw[5] >> 4)
        if adc_t == 0x80000 or adc_p == 0x80000:
            raise SensorError('BMP280 returned no measurement')
        temperature, pressure = bmp280_compensate(self.cal, adc_t, adc_p)
        return temperature, (pressure / 100.0 if pressure is not None else None)


# ---------------------------------------------------------------------------------------------
# SCD41

def crc8(data):
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def _words(raw):
    # Sensirion replies are 16-bit words, each followed by its CRC
    words = []
    for i in range(0, len(raw), 3):
        if crc8(raw[i:i + 2]) != raw[i + 2]:
            raise SensorError('SCD41 CRC mismatch')
        words.append((raw[i] << 8) | raw[i + 1])
    return words


class SCD41(object):
    def __init__(self, bus, address=SCD41_ADDRESS):
        self.bus = bus
        self.address = address

    def _command(self, code, *args, delay=0.001):
        data = [code >> 8, code & 0xFF]
        for word in args:
            pair = [word >> 8, word & 0xFF]
            data += pair + [crc8(pair)]
        self.bus.write(self.address, data)
        time.sleep(delay)

    def _read(self, code, words, delay=0.001):
        self._command(code, delay=delay)
        return _words(self.bus.read(self.address, words * 3))

    @classmethod
    def detect(cls, bus):
        sensor = cls(bus)
        try:
            # Stop any measurement a previous run left going, then ask for the serial number
            sensor._command(0x3F86, delay=0.5)
            serial = sensor._read(0x3682, 3)
        except (OSError, SensorError):
            return None
        log.info('SCD41 serial %04x%04x%04x', *serial)
        sensor._command(0x21B1)  # start periodic measurement (a reading every 5 s)
        return sensor

    def data_ready(self):
        return bool(self._read(0xE4B8, 1)[0] & 0x07FF)

    def read(self):
        """Returns (co2 ppm, temperature °C, humidity %), or None if no new reading yet."""
        if not self.data_ready():
            return None
        co2, raw_t, raw_rh = self._read(0xEC05, 3)
        return co2, -45 + 175 * raw_t / 65535.0, 100 * raw_rh / 65535.0

    def set_ambient_pressure(self, hpa):
        # Allowed during periodic measurement; corrects the CO2 reading for altitude
        self._command(0xE000, int(round(hpa)))

    def stop(self):
        self._command(0x3F86, delay=0.5)


# ---------------------------------------------------------------------------------------------
# Combining the two

def humidity_at(humidity, measured_at, target):
    """Relative humidity measured at one temperature, expressed at another (same dew point)."""
    def magnus(t):
        return MAGNUS_B * t / (MAGNUS_C + t)
    value = humidity * math.exp(magnus(measured_at) - magnus(target))
    return max(0.0, min(100.0, value))


class Sensors(object):
    def __init__(self, bus):
        self.bus = bus
        self.bmp = None
        self.scd = None
        self.last_scd = None  # (co2, temperature, humidity); the SCD41 only updates every 5 s

    def detect(self):
        if self.bmp is None:
            self.bmp = BMP280.detect(self.bus)
        if self.scd is None:
            self.scd = SCD41.detect(self.bus)
        return self.found()

    def found(self):
        return [name for name, sensor in (('BMP280', self.bmp), ('SCD41', self.scd)) if sensor]

    def read(self):
        """One reading: temperature (°C), humidity (%), pressure (hPa) and co2 (ppm), each
        None when its sensor is missing or failed."""
        reading = {'temp_c': None, 'humidity': None, 'pressure_hpa': None, 'co2': None}
        if self.bmp:
            try:
                reading['temp_c'], reading['pressure_hpa'] = self.bmp.read()
            except (OSError, SensorError) as e:
                log.warning('BMP280 read failed: %s', e)
                self.bmp = None
        if self.scd:
            try:
                if reading['pressure_hpa']:
                    self.scd.set_ambient_pressure(reading['pressure_hpa'])
                new = self.scd.read()
                if new:
                    self.last_scd = new
            except (OSError, SensorError) as e:
                log.warning('SCD41 read failed: %s', e)
                self.scd = None
                self.last_scd = None
        if self.last_scd:
            co2, scd_temp, scd_rh = self.last_scd
            reading['co2'] = co2
            if reading['temp_c'] is None:
                reading['temp_c'] = scd_temp
                reading['humidity'] = scd_rh
            else:
                reading['humidity'] = humidity_at(scd_rh, scd_temp, reading['temp_c'])
        for key in ('temp_c', 'humidity', 'pressure_hpa'):
            if reading[key] is not None:
                reading[key] = round(reading[key], 2)
        return reading


def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s: %(message)s')
    sensors = Sensors(I2CBus())
    print('Found:', ', '.join(sensors.detect()) or 'nothing')
    time.sleep(6)  # the SCD41's first reading takes 5 s
    print(sensors.read())
    if sensors.scd:
        sensors.scd.stop()


if __name__ == '__main__':
    main()
