# -*- coding:utf-8 -*-

# Weather icons drawn with Pillow shapes, so the station needs no icon files. Each icon fits
# a square box; draw(draw, icon, x, y, size) takes the icon code from weather.py ('01d',
# '10n', ...). Phase 9 replaces these with a designed set.

import math

BLACK = 0
WHITE = 255


def _sun(d, cx, cy, r, w):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=BLACK, width=w)
    for i in range(8):
        a = i * math.pi / 4
        d.line((cx + math.cos(a) * r * 1.35, cy + math.sin(a) * r * 1.35,
                cx + math.cos(a) * r * 1.8, cy + math.sin(a) * r * 1.8), fill=BLACK, width=w)


def _moon(d, cx, cy, r, w):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BLACK)
    off = r * 0.55
    d.ellipse((cx - r + off, cy - r - off * 0.4, cx + r + off, cy + r - off * 0.4), fill=WHITE)


def _cloud(d, x, y, w, h, lw, fill=WHITE):
    # A cloud in the box (x, y, x + w, y + h): a flat base with three bumps
    base = y + h
    parts = [(x, y + h * 0.45, x + w * 0.45, base),
             (x + w * 0.2, y + h * 0.1, x + w * 0.7, y + h * 0.9),
             (x + w * 0.5, y + h * 0.3, x + w, base)]
    for p in parts:
        d.ellipse(p, fill=BLACK)
    inset = lw
    for x0, y0, x1, y1 in parts:
        d.ellipse((x0 + inset, y0 + inset, x1 - inset, y1 - inset), fill=fill)
    d.rectangle((x + w * 0.22, y + h * 0.6, x + w * 0.78, base - inset), fill=fill)
    d.line((x + w * 0.2, base - lw / 2, x + w * 0.8, base - lw / 2), fill=BLACK, width=lw)


def _drops(d, x, y, w, size, lw, kind):
    for i in range(3):
        cx = x + w * (0.25 + 0.25 * i)
        if kind == 'snow':
            r = size * 0.06
            for a in range(3):
                ang = a * math.pi / 3
                d.line((cx - math.cos(ang) * r, y + r - math.sin(ang) * r,
                        cx + math.cos(ang) * r, y + r + math.sin(ang) * r), fill=BLACK, width=max(2, lw // 2))
        else:
            length = size * (0.16 if kind == 'rain' else 0.1)
            d.line((cx, y, cx - length * 0.35, y + length), fill=BLACK, width=lw)


def _bolt(d, x, y, size):
    s = size
    d.polygon([(x + s * 0.12, y), (x - s * 0.05, y + s * 0.18), (x + s * 0.05, y + s * 0.18),
               (x - s * 0.06, y + s * 0.36), (x + s * 0.16, y + s * 0.12),
               (x + s * 0.05, y + s * 0.12)], fill=BLACK)


def draw(d, icon, x, y, size):
    """Draw the icon for code icon ('01d', '04n', ...) in the square at (x, y)."""
    code, night = icon[:2], icon.endswith('n')
    lw = max(3, size // 30)
    celestial = _moon if night else _sun
    if code == '01':
        celestial(d, x + size / 2, y + size / 2, size * 0.24, lw)
        return
    if code in ('02', '03'):
        celestial(d, x + size * 0.62, y + size * 0.32, size * 0.17, lw)
        _cloud(d, x + size * 0.05, y + size * 0.35, size * 0.7, size * 0.42, lw)
        return
    if code == '50':
        for i in range(4):
            yy = y + size * (0.3 + 0.13 * i)
            d.line((x + size * (0.1 + 0.05 * (i % 2)), yy, x + size * (0.9 - 0.05 * (i % 2)), yy),
                   fill=BLACK, width=lw)
        return
    # Overcast and every kind of precipitation start from one big cloud
    _cloud(d, x + size * 0.08, y + size * 0.12, size * 0.84, size * 0.5, lw)
    below = y + size * 0.7
    if code == '09':
        _drops(d, x + size * 0.1, below, size * 0.8, size, lw, 'shower')
    elif code == '10':
        _drops(d, x + size * 0.1, below, size * 0.8, size, lw, 'rain')
    elif code == '13':
        _drops(d, x + size * 0.1, below, size * 0.8, size, lw, 'snow')
    elif code == '11':
        _bolt(d, x + size * 0.45, below - size * 0.05, size)
