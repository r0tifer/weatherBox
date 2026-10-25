#!/usr/bin/env python
#-*- coding:utf-8 -*-

import datetime
import json
import os
import sys
import time
import Adafruit_DHT
from json import load
from urllib2 import urlopen
from Waveshare_43inch_ePaper import *

def main():
    # Construct required variables to outline basic screen functionality
    screen_width = 800
    screen_height = 600
    screen = Screen('/dev/ttyAMA0')
    screen.connect()
    screen.handshake()

    # Set where to retrieve images and font
    screen.set_memory(MEM_FLASH)
    #screen.set_memory(MEM_SD)

    # The following group of  variables should only be required when uploading new images or fonts
    #screen.set_memory(MEM_SD)
    #time.sleep(5)
    #screen.load_pic()
    #time.sleep(30)

    # End of group

    screen.clear()
    screen.set_rotation(ROTATION_180)
    clock_x = 0
    clock_y = 0
    temp_x = 0

    # Construct date and time variables
    time_now = datetime.datetime.now()
    time_string = time_now.strftime('%I:%M %p')
    date_string = time_now.strftime('%Y-%m-%d')
    week_string = [u'Monday',u'Tuesday',u'Wednesday',u'Thursday',u'Friday',u'Saturday',u'Sunday'][time_now.isoweekday() - 1]


    # Retrieve zip code from json file located in same directory as this script.
    zip_data_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'test_geo_ip.json')
    wdata = {}
    try:
        with open(zip_data_file, 'r') as in_file:
            In_Data = json.load(in_file)
    except IOError:
        zip_fail(u'ERROR:Can not load zip data!')

    my_zip = In_Data['zip']
    my_lat = str(In_Data['lat'])
    my_lon = str(In_Data['lon'])


    # Construct the required url to generate weather data to be stored in variables.
    url = "https://api.openweathermap.org/data/2.5/onecall?lat=" + my_lat + "&lon=" + my_lon + "&exclude=minutely,hourly,alerts&units=imperial&appid=9f0562532581c3f23ee61b0147860497"

    wdata = {}

    try:
        wdata = load(urlopen(url))
    except IOError:
        weather_fail(u'ERROR:Can not load weather data!')

    if wdata.get('error'):
        weather_fail(wdata.get('error'))

    # Construct required variables for generating weather data.
    #Frcst_Temp = int(load(urlopen(frcst_url))['0']['main']['temp'])
    Out_Temp = wdata['current']['temp']
    Out_humidity = wdata['current']['humidity']
    Feels_like = wdata['current']['feels_like']
    Clouds = load(urlopen(url))
    Temp_High = wdata['daily']['0']['temp']['max']
    Wind_Speed = str(wdata['current']['wind_speed'])
    Wind_Degree = str(wdata['current']['wind_deg'])
    City_name = In_data['city']
    degree = u"\u00b0"


    # Gather Tempature data from indoor sensor
    h, t = Adafruit_DHT.read_retry(Adafruit_DHT.DHT22, 7)
    result = {'temp': int(t), 'humidity': int(h), 'update': int(time.time())}
    In_temp_c = result['temp']
    In_temp_f = In_temp_c * 9/5 + 32
    In_humidity = result['humidity']

    # Iterate through json data to gather clouds description and icon. Required to correct the way the results are stored in
    # the json dump.
    for clouds in Clouds['weather']:
        current = clouds['description']

    for data in Clouds['weather']:
        icon = data['icon']

    #############################################
    # Icon numbers - file name - description
    # 1d  CLRSKY  clear sky
    # 02d  FWCLDS  few clouds
    # 03d  SCTCLDS scattered clouds
    # 04d  BRKCLD  broken clouds
    # 09d  SHWR    shower rain
    # 10d  RAIN    rain
    # 11d  THNDR   thunderstorm
    # 13d  SNOW    snow
    # 50d  MIST    mist
    ############################################

    # Construct BMP to dictionary lookup
    cw = icon
    bmp_name = {u'01d': 'CLRSKY.BMP', u'02d': 'FWCLDS.BMP', u'03d': 'SCTCLDS.BMP', u'04d': 'BRKCLD.BMP', u'09d': 'SHWR.BMP',
                u'10d': 'RAIN.BMP', u'11d': 'THNDR.BMP', u'13d': 'SNOW.BMP', u'50d': 'MIST.BMP'}.get(cw, None)


    if not bmp_name:
        if u'01n' in cw:
            bmp_name = 'CLRSKY.BMP'
        elif u'02n' in cw:
            bmp_name = 'FWCLDS.BMP'
        elif u'03n' in cw:
            bmp_name = 'SCTCLDS.BMP'
        elif u'04n' in cw:
            bmp_name = 'BRKCLD.BMP'
        elif u'09n' in cw:
            bmp_name = 'SHWR.BMP'
        elif u'10n' in cw:
            bmp_name = 'RAIN.BMP'
        elif u'11n' in cw:
            bmp_name = 'THNDR.BMP'
        elif u'13n' in cw:
            bmp_name = 'SNOW.BMP'
        elif u'50n' in cw:
            bmp_name = 'MIST.BMP'

    # Draw the weather icon on the screen in middle right section
    if bmp_name:
        screen.bitmap(500, 85, bmp_name)

    # Draw frames to create seperate segments for information display
    line_x = 0
    line_start_y = 80
    line_end_y = 80
    line_length = 800

    # Top lines
    screen.line(line_x, line_start_y, line_length, line_end_y)
    screen.line(line_x, line_start_y + 1, line_length, line_end_y + 1)

    # Bottom Lines
    screen.line(line_x, line_start_y + 235, line_length, line_end_y + 235)
    screen.line(line_x, line_start_y + 236, line_length, line_end_y + 236)

    # Display time, date, and day of the week top section
    clock_x = 0
    clock_y = 10

    screen.set_en_font_size(FONT_SIZE_48)
    screen.text(clock_x, clock_y, week_string)
    screen.set_en_font_size(FONT_SIZE_64)
    screen.text(clock_x + 230, clock_y, time_string)
    screen.set_en_font_size(FONT_SIZE_48)
    screen.text(clock_x + 480, clock_y, date_string)

    # Populate middle section of display
    screen.set_en_font_size(FONT_SIZE_64)
    middle_x = 0
    middle_y = 100

    screen.text(middle_x, middle_y, City_name)
    screen.text(middle_x, middle_y + 65, str(Out_Temp) + 'F' + ', ' + str(Out_humidity) + '%')
    screen.text(middle_x, middle_y + 120, current)
    #screen.text(middle_x + 130, middle_y + 65, ', ' + str(Out_humidity) + '%')

    # Create box in lower left section
    screen.line(366, 315, 400, -315)

    # Populate lower left box with weather information
    screen.set_en_font_size(FONT_SIZE_48)
    lower_left_x = 0
    lower_left_y = 360

    screen.text(lower_left_x, lower_left_y, 'Wind Speed ' + Wind_Speed + ' MPH')
#    screen.text(lower_left_x, 420, Wind_Degree)

    #############################################
    # Range - file name - description
    # 0 = North
    # 90 = East
    # 180 = South
    # 270 = west
    #
    # 0 : 23    CMPSN  North
    # 23 : 68   CMPSNE North East
    # 68 : 113  CMPSE  East
    # 113 : 158 CMPSSE South East
    # 158 : 203 CMPSS  South
    # 203 : 225 CMPSW  South West
    # 225 : 293 CMPSW  West
    # 293 : 338 CMPSNW North West
    # 338 : 360 CMPSN  North

    WD = Wind_Degree
    bmp_name = {xrange(0,23): 'CMPSN.BMP', xrange(23,68): 'CMPSNE.BMP', xrange(68,113): 'CMPSE.BMP', xrange(113,158): 'CMPSSE.BMP', xrange(158,203): 'CMPSS.BMP',
                xrange(203,225): 'CMPSSW.BMP', xrange(225,293): 'CMPSW.BMP', xrange(293,338): 'CMPSNW.BMP', xrange(338,36): 'CMPSN.BMP'}
    #if bmp_name:


    for key in bmp_name:
        if WD in key:
             screen.bitmap(500, 420, bmp_name[key])



    #if Wind_Degree in range(0,23):
    #    screen.bitmap(0, 420, 'CMPSN.BMP')
    #elif Wind_Degree in range(23,68):
    #    screen.bitmap(0, 420, 'CMPSNE.BMP')
    #elif Wind_Degree in range(68,113):
    #    screen.bitmap(0, 420, 'CMPSE.BMP')
    #elif Wind_Degree in range(113,158):
    #    screen.bitmap(0, 420, 'CMPSSE.BMP')
    #elif Wind_Degree in range(158,203):
    #    screen.bitmap(0, 420, 'CMPSS.BMP')
    #elif Wind_Degree in range(203,225):
    #    screen.bitmap(0, 420, 'CMPSSW.BMP')
    #elif Wind_Degree in range(225,293):
    #    screen.bitmap(0, 420, 'CMPSW.BMP')
    #elif Wind_Degree in range(293,338):
    #    screen.bitmap(0, 420, 'CMPSNW.BMP')
    #elif Wind_Degree in range(338,360):
    #    screen.bitmap(0, 420, 'CMPSN.BMP')


    screen.update()
    screen.disconnect()

if __name__ == "__main__":
    while True:
        time.sleep(60)
        main()
