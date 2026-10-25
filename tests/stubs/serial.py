# Stand-in for pyserial that records every frame written to the display
STOPBITS_ONE = 1
EIGHTBITS = 8
SENT = []


class Serial(object):
    def __init__(self, **kwargs):
        pass

    def write(self, frame):
        assert isinstance(frame, bytes)
        SENT.append(frame)

    def read(self, n):
        return b''

    def close(self):
        pass
