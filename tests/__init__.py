import os
import sys

# Make the epaper_station package and the hardware stubs importable from the tests
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(TESTS_DIR, 'stubs'))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
