# -*- coding:utf-8 -*-

# Indoor sensors on the Pi's I²C bus (pins 3 and 5): a Sensirion SCD41 for CO₂ and a Bosch
# BME280 for temperature, humidity and pressure. Either may be missing. The station service
# reads them every 30 seconds (see manager.SensorPoller) and the screen shows the last reading.
#
# Check the sensors on the Pi with:  sudo python3 -m epaper_station.sensors

import struct
import sys
import time

I2C_BUS = 1
SCD41_ADDRESS = 0x62
BME280_ADDRESSES = (0x76, 0x77)
STALE_SECONDS = 300  # older readings show "Sensor error"
HPA_TO_INHG = 0.0295300


class SensorError(Exception):
    pass


def crc8(data):
    # Sensirion's CRC-8: polynomial 0x31, initial value 0xFF
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


class I2CBus(object):
    # Plain reads and writes with no register address, which the Sensirion protocol needs
    def __init__(self, bus=I2C_BUS):
        from smbus2 import SMBus, i2c_msg
        self._msg = i2c_msg
        self._bus = SMBus(bus)

    def write(self, address, data):
        self._bus.i2c_rdwr(self._msg.write(address, list(data)))

    def read(self, address, n):
        msg = self._msg.read(address, n)
        self._bus.i2c_rdwr(msg)
        return bytes(msg)


class SCD41(object):
    # Command codes and wait times from the SCD4x datasheet
    START_PERIODIC = 0x21B1
    STOP_PERIODIC = 0x3F86
    DATA_READY = 0xE4B8
    READ_MEASUREMENT = 0xEC05
    SET_AMBIENT_PRESSURE = 0xE000
    FORCED_RECALIBRATION = 0x362F
    SET_ASC_ENABLED = 0x2416
    SERIAL_NUMBER = 0x3682
    SELF_TEST = 0x3639
    SINGLE_SHOT = 0x219D

    def __init__(self, bus, address=SCD41_ADDRESS, sleep=time.sleep):
        self.bus = bus
        self.address = address
        self.sleep = sleep
        self.periodic = False

    def _command(self, cmd, arg=None, wait=0.001, reply_words=0):
        data = struct.pack('>H', cmd)
        if arg is not None:
            word = struct.pack('>H', arg)
            data += word + bytes([crc8(word)])
        self.bus.write(self.address, data)
        self.sleep(wait)
        if not reply_words:
            return None
        reply = self.bus.read(self.address, 3 * reply_words)
        values = []
        for i in range(0, len(reply), 3):
            if crc8(reply[i:i + 2]) != reply[i + 2]:
                raise SensorError('SCD41 reply failed its checksum')
            values.append(struct.unpack('>H', reply[i:i + 2])[0])
        return values

    def start(self):
        self._command(self.START_PERIODIC)
        self.periodic = True

    def stop(self):
        # The sensor ignores other commands for 500 ms after this one
        self._command(self.STOP_PERIODIC, wait=0.5)
        self.periodic = False

    def read(self):
        # Returns (co2 ppm, °C, %RH), or None when no new reading is ready (one every 5 s)
        if not self._command(self.DATA_READY, reply_words=1)[0] & 0x07FF:
            return None
        co2, raw_t, raw_rh = self._command(self.READ_MEASUREMENT, reply_words=3)
        return co2, -45 + 175 * raw_t / 65535.0, 100 * raw_rh / 65535.0

    def set_ambient_pressure(self, hpa):
        # Allowed while measuring; corrects the CO₂ reading for altitude and weather
        self._command(self.SET_AMBIENT_PRESSURE, arg=int(round(hpa)))

    def _idle(self, action):
        # Settings and calibration need periodic measurement stopped
        was_running = self.periodic
        if was_running:
            self.stop()
        try:
            return action()
        finally:
            if was_running:
                self.start()

    def calibrate_co2(self, reference_ppm):
        # Forced recalibration: the sensor must have been in air at reference_ppm for 3 minutes.
        # Returns the correction applied, in ppm.
        def frc():
            result = self._command(self.FORCED_RECALIBRATION, arg=reference_ppm, wait=0.4,
                                   reply_words=1)[0]
            if result == 0xFFFF:
                raise SensorError('SCD41 forced recalibration failed')
            return result - 0x8000
        return self._idle(frc)

    def set_auto_calibration(self, enabled):
        # Not persisted to the sensor's EEPROM (limited writes); set again after every start
        self._idle(lambda: self._command(self.SET_ASC_ENABLED, arg=1 if enabled else 0))

    def serial_number(self):
        def serial():
            high, mid, low = self._command(self.SERIAL_NUMBER, reply_words=3)
            return (high << 32) | (mid << 16) | low
        return self._idle(serial)

    def self_test(self):
        # Takes 10 seconds; True when the sensor reports no malfunction
        return self._idle(lambda: self._command(self.SELF_TEST, wait=10,
                                                reply_words=1)[0] == 0)

    def single_shot(self):
        # Only the SCD41 supports single-shot measurement; an SCD40 gives no reading
        def shot():
            self._command(self.SINGLE_SHOT, wait=5)
            return self.read()
        return self._idle(shot)


class BME280(object):
    CHIP_IDS = {0x60: 'BME280', 0x58: 'BMP280'}  # the BMP280 has no humidity sensor

    def __init__(self, bus, address, sleep=time.sleep):
        self.bus = bus
        self.address = address
        self.sleep = sleep
        chip_id = self._read(0xD0, 1)[0]
        if chip_id not in self.CHIP_IDS:
            raise SensorError('No BME280 at 0x{:02x} (chip id 0x{:02x})'.format(address, chip_id))
        self.name = self.CHIP_IDS[chip_id]
        self.has_humidity = chip_id == 0x60
        calib = self._read(0x88, 24)
        (self.t1, self.t2, self.t3, self.p1, self.p2, self.p3, self.p4, self.p5, self.p6,
         self.p7, self.p8, self.p9) = struct.unpack('<HhhHhhhhhhhh', calib)
        if self.has_humidity:
            self.h1 = self._read(0xA1, 1)[0]
            e1 = self._read(0xE1, 7)
            self.h2 = struct.unpack('<h', e1[0:2])[0]
            self.h3 = e1[2]
            e4, e5, e6 = struct.unpack('<bBb', e1[3:6])
            self.h4 = (e4 << 4) | (e5 & 0x0F)
            self.h5 = (e6 << 4) | (e5 >> 4)
            self.h6 = struct.unpack('<b', e1[6:7])[0]

    def _read(self, register, n):
        self.bus.write(self.address, bytes([register]))
        return self.bus.read(self.address, n)

    def read(self):
        # One forced-mode measurement (1x oversampling): returns (°C, %RH or None, hPa)
        if self.has_humidity:
            self.bus.write(self.address, bytes([0xF2, 0x01]))  # takes effect with 0xF4
        self.bus.write(self.address, bytes([0xF4, 0x25]))
        for _ in range(20):
            self.sleep(0.005)
            if not self._read(0xF3, 1)[0] & 0x08:
                break
        data = self._read(0xF7, 8 if self.has_humidity else 6)
        adc_p = (data[0] << 12) | (data[1] << 4) | (data[2] >> 4)
        adc_t = (data[3] << 12) | (data[4] << 4) | (data[5] >> 4)

        # Floating-point compensation from the BME280 datasheet, section 8.1
        var1 = (adc_t / 16384.0 - self.t1 / 1024.0) * self.t2
        var2 = (adc_t / 131072.0 - self.t1 / 8192.0) ** 2 * self.t3
        t_fine = var1 + var2
        temp_c = t_fine / 5120.0

        var1 = t_fine / 2.0 - 64000.0
        var2 = var1 * var1 * self.p6 / 32768.0
        var2 = var2 + var1 * self.p5 * 2.0
        var2 = var2 / 4.0 + self.p4 * 65536.0
        var1 = (self.p3 * var1 * var1 / 524288.0 + self.p2 * var1) / 524288.0
        var1 = (1.0 + var1 / 32768.0) * self.p1
        if var1 == 0:
            raise SensorError('BME280 pressure reading failed')
        pressure = 1048576.0 - adc_p
        pressure = (pressure - var2 / 4096.0) * 6250.0 / var1
        var1 = self.p9 * pressure * pressure / 2147483648.0
        var2 = pressure * self.p8 / 32768.0
        pressure = pressure + (var1 + var2 + self.p7) / 16.0

        humidity = None
        if self.has_humidity:
            adc_h = (data[6] << 8) | data[7]
            h = t_fine - 76800.0
            h = (adc_h - (self.h4 * 64.0 + self.h5 / 16384.0 * h)) * \
                (self.h2 / 65536.0 * (1.0 + self.h6 / 67108864.0 * h *
                                      (1.0 + self.h3 / 67108864.0 * h)))
            h = h * (1.0 - self.h1 * h / 524288.0)
            humidity = min(max(h, 0.0), 100.0)
        return temp_c, humidity, pressure / 100.0


class IndoorSensors(object):
    def __init__(self, bus, sleep=time.sleep):
        self.bus = bus
        self.sleep = sleep
        self.scd41 = None
        self.bme280 = None
        self.last_scd41 = None

    def detect(self):
        self.scd41 = self.bme280 = None
        self.last_scd41 = None
        for address in BME280_ADDRESSES:
            try:
                self.bme280 = BME280(self.bus, address, sleep=self.sleep)
                break
            except (OSError, SensorError):
                pass
        try:
            scd41 = SCD41(self.bus, sleep=self.sleep)
            scd41.stop()  # in case it was left measuring by an earlier run
            scd41.serial_number()
            scd41.start()
            self.scd41 = scd41
        except (OSError, SensorError):
            pass
        return self.found()

    def found(self):
        names = []
        if self.scd41:
            names.append('SCD41 (CO₂) at 0x{:02x}'.format(self.scd41.address))
        if self.bme280:
            names.append('{} at 0x{:02x}'.format(self.bme280.name, self.bme280.address))
        return names

    def read(self):
        # Returns temp_c, humidity, pressure_hpa and co2; each may be None. Raises SensorError
        # when there are no sensors or one stops answering, so the caller detects again.
        if not self.scd41 and not self.bme280:
            raise SensorError('No indoor sensors found')
        reading = dict(temp_c=None, humidity=None, pressure_hpa=None, co2=None)
        try:
            if self.bme280:
                reading['temp_c'], reading['humidity'], reading['pressure_hpa'] = \
                    self.bme280.read()
            if self.scd41:
                if reading['pressure_hpa'] is not None:
                    self.scd41.set_ambient_pressure(reading['pressure_hpa'])
                self.last_scd41 = self.scd41.read() or self.last_scd41
        except OSError as e:
            raise SensorError('Indoor sensor stopped answering: {}'.format(e))
        if self.last_scd41:
            co2, temp_c, humidity = self.last_scd41
            reading['co2'] = co2
            if reading['temp_c'] is None:
                reading['temp_c'] = temp_c
            if reading['humidity'] is None:
                reading['humidity'] = humidity
        return reading


def for_display(indoor, units, now=None):
    # Rounds and converts a published reading for the screen and web page; None means
    # "Sensor error" (no reading, no temperature, or older than STALE_SECONDS)
    now = time.time() if now is None else now
    if not indoor or indoor.get('temp_c') is None or now - indoor.get('time', 0) > STALE_SECONDS:
        return None
    imperial = units == 'imperial'
    temp = indoor['temp_c'] * 9 / 5 + 32 if imperial else indoor['temp_c']
    pressure = indoor.get('pressure_hpa')
    if pressure is not None:
        pressure = ('{:.2f} inHg'.format(pressure * HPA_TO_INHG) if imperial
                    else '{:.0f} hPa'.format(pressure))
    humidity, co2 = indoor.get('humidity'), indoor.get('co2')
    return {'temp': int(round(temp)), 'unit': 'F' if imperial else 'C',
            'humidity': None if humidity is None else int(round(humidity)),
            'co2': None if co2 is None else int(round(co2)), 'pressure': pressure}


def check():
    # On-Pi check that the sensors are present and that the CO₂ sensor is a genuine SCD41
    indoor = IndoorSensors(I2CBus())
    found = indoor.detect()
    print('Found: ' + (', '.join(found) if found else 'no sensors'))
    ok = bool(found)
    if indoor.bme280:
        temp_c, humidity, pressure = indoor.bme280.read()
        print('{}: {:.1f} °C, {} humidity, {:.1f} hPa'.format(
            indoor.bme280.name, temp_c, 'no' if humidity is None else '{:.0f}%'.format(humidity),
            pressure))
    if indoor.scd41:
        scd41 = indoor.scd41
        print('SCD41 serial number: {:012x}'.format(scd41.serial_number()))
        print('SCD41 self-test (10 s): ' + ('passed' if scd41.self_test() else 'FAILED'))
        shot = scd41.single_shot()
        if shot:
            print('SCD41 single shot: {} ppm, {:.1f} °C, {:.0f}%'.format(*shot))
        else:
            print('No single-shot reading: this is probably an SCD40, not an SCD41')
            ok = False
        scd41.stop()
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(check())
