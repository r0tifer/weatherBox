# Stand-in for the DHT22 driver; tests set RESULT to (humidity, temp_c)
DHT22 = 22
RESULT = (45.2, 21.3)


def read_retry(sensor, pin):
    return RESULT
