#!/usr/bin/env python3
"""Redraws the screen pictures in docs/images/ from the station's own drawing code, so the
README shows exactly what the station draws. Needs Pillow and the DejaVu fonts
(/usr/share/fonts/truetype/dejavu). Run from anywhere:  python3 tools/readme-images.py"""
import datetime
import os
import sys

from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'station'))
from epaper_station import render  # noqa: E402

OUT = os.path.join(ROOT, 'docs', 'images')

CFG = {'units': 'imperial', 'place_name': 'Burlington, Vermont',
       'hotspot_ssid': 'WeatherStation-1A2B', 'hotspot_psk': 'snowy-otter-42',
       'admin_password_hash': ''}
NOW = datetime.datetime(2026, 12, 25, 9, 41)
WEATHER = {'units': 'imperial', 'icon': '13d', 'temp': 18, 'humidity': 84, 'wind_speed': 6,
           'wind_deg': 40, 'description': 'Light snow',
           'daily': [{'date': '2026-12-25', 'high': 21, 'low': 9,
                      'precipitation_probability': 70, 'weather_code': 71,
                      'sunrise': '2026-12-25T07:26', 'sunset': '2026-12-25T16:17'}]}
INDOOR = {'unit': 'F', 'temp': 70, 'humidity': 38, 'co2': 612, 'pressure': '29.92 inHg'}
TREND = {'pressure': 'up', 'indoor': 'flat', 'outdoor': 'down'}


def framed(screen, scale=1.25):
    """The screen inside a drawn wood frame and white mat, as on the wall."""
    sw, sh = int(screen.width * scale), int(screen.height * scale)
    screen = screen.convert('L').resize((sw, sh), Image.LANCZOS)
    panel = Image.composite(Image.new('RGB', (sw, sh), (236, 234, 227)),
                            Image.new('RGB', (sw, sh), (34, 34, 36)), screen)
    mat, frame, pad = 70, 64, 60
    w, h = sw + 2 * (mat + frame + pad), sh + 2 * (mat + frame + pad)
    shadow = Image.new('L', (w, h), 0)
    ImageDraw.Draw(shadow).rectangle((pad + 10, pad + 18, w - pad + 10, h - pad + 18), fill=110)
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    img = Image.composite(Image.new('RGBA', (w, h), (40, 30, 20, 255)),
                          Image.new('RGBA', (w, h), (0, 0, 0, 0)), shadow)
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = pad, pad, w - pad - 1, h - pad - 1
    bands = [(150, 100, 60), (184, 128, 78), (198, 142, 90), (176, 120, 72), (140, 92, 54),
             (112, 72, 42), (90, 58, 34)]
    for i, colour in enumerate(bands):
        k = int(i * frame / len(bands))
        d.rectangle((x0 + k, y0 + k, x1 - k, y1 - k), fill=colour + (255,))
    for ax, ay, bx, by in ((x0, y0, x0 + frame, y0 + frame), (x1, y0, x1 - frame, y0 + frame),
                           (x0, y1, x0 + frame, y1 - frame), (x1, y1, x1 - frame, y1 - frame)):
        d.line((ax, ay, bx, by), fill=(80, 50, 28, 255), width=2)
    mx0, my0, mx1, my1 = x0 + frame, y0 + frame, x1 - frame, y1 - frame
    d.rectangle((mx0, my0, mx1, my1), fill=(250, 249, 245, 255))
    d.rectangle((mx0, my0, mx1, my0 + 5), fill=(205, 203, 198, 255))
    d.rectangle((mx0, my0, mx0 + 5, my1), fill=(215, 213, 208, 255))
    px, py = mx0 + mat, my0 + mat
    d.rectangle((px - 8, py - 8, px + sw + 7, py + sh + 7), fill=(226, 224, 218, 255))
    d.rectangle((px - 8, py - 8, px + sw + 7, py - 1), fill=(200, 198, 192, 255))
    img.paste(panel, (px, py))
    return img


def bordered(screen):
    """The bare screen with a thin grey edge, so it doesn't melt into a white page."""
    img = Image.new('RGB', (screen.width + 4, screen.height + 4), (160, 160, 160))
    img.paste(screen.convert('RGB'), (2, 2))
    return img


def main():
    os.makedirs(OUT, exist_ok=True)
    weather = render.build_frame(CFG, {'mode': 'normal'}, WEATHER, INDOOR, [], NOW, TREND)
    bordered(weather).save(os.path.join(OUT, 'screen-weather.png'))
    bordered(render.build_frame(CFG, {'mode': 'hotspot'}, None, INDOOR, [], NOW, TREND)).save(
        os.path.join(OUT, 'screen-wifi-setup.png'))
    bordered(render.build_notice('welcome', {'gift_note': 'Merry Christmas! Love, Mike'})).save(
        os.path.join(OUT, 'screen-welcome.png'))
    framed(weather).save(os.path.join(OUT, 'hero.png'))


if __name__ == '__main__':
    main()
