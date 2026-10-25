#!/usr/bin/env python
# -*- coding:utf-8 -*-

import json
import os
from urllib2 import urlopen
from json import load


#lat, lon, City = load(urlopen('https://ipapi.co/json'))['latitude']['longitude']['city']
lat = load(urlopen('https://ipapi.co/json'))['latitude']
lon = load(urlopen('https://ipapi.co/json'))['longitude']
City = load(urlopen('https://ipapi.co/json'))['city']
zip = load(urlopen('https://ipapi.co/json'))['postal']
result = {'lat': lat, 'lon': lon, 'city': City, 'zip': zip}
data_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'test_geo_ip.json')
with open(data_file, 'w') as out_file:
    json.dump(result, out_file)
