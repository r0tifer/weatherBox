# -*- coding:utf-8 -*-

# The welcome screen a gifted station shows in its box. "Get ready to gift" on the Status page
# resets the station, draws this and powers off; e-paper keeps the picture with no power, so
# it is the first thing the recipient sees. The next boot replaces it with the WiFi setup
# screen.

from PIL import Image, ImageDraw

BLACK = 0
WHITE = 255

# The 8-bit cloud raining ones and zeros engraved on the back of the case
# (enclosure/weatherbox_frame.scad, cloud_bitmap and pixel_cloud)
CLOUD = ['.......#####........',
         '.....#########......',
         '....###########.###.',
         '..#################.',
         '.###################',
         '####################',
         '####################',
         '.##################.']
DIGITS = [['###', '#.#', '#.#', '#.#', '###'],   # 0
          ['.#.', '##.', '.#.', '.#.', '###']]   # 1
# (column offset in cloud pixels from the cloud's centre, row, digit), as on the case
RAIN = [(-11, 0, 1), (-4, 0, 0), (3, 0, 1), (10, 0, 1), (-7.5, 1, 0), (-0.5, 1, 1), (6.5, 1, 0)]

STEPS = (('Plug me in', 'Any outlet will do'),
         ('Join my WiFi', 'Using your phone'),
         ('Pick your town', 'Then enjoy!'))
CARD_HINT = 'The card in the box shows you how.'


def bitmap(draw, rows, x, y, px):
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            if cell == '#':
                draw.rectangle((x + c * px, y + r * px, x + (c + 1) * px - 1,
                                y + (r + 1) * px - 1), fill=BLACK)


def outline(rows):
    # Keep only the edge pixels of a bitmap: those with an empty neighbour or on its border
    def filled(r, c):
        return 0 <= r < len(rows) and 0 <= c < len(rows[r]) and rows[r][c] == '#'
    return [''.join('#' if filled(r, c) and not all(filled(r + dr, c + dc) for dr, dc in
                                                   ((-1, 0), (1, 0), (0, -1), (0, 1)))
                    else '.' for c in range(len(row)))
            for r, row in enumerate(rows)]


def draw_cloud(draw, x, y, px=15, digit_px=9):
    # Drawn as an outline, so the cloud doesn't read as a solid black blob
    bitmap(draw, outline(CLOUD), x, y, px)
    centre = x + len(CLOUD[0]) * px // 2
    for column, row, digit in RAIN:
        bitmap(draw, DIGITS[digit], int(centre + column * px * 0.95 - 1.5 * digit_px),
               y + len(CLOUD) * px + 16 + row * 60, digit_px)


def build(width, height, font, fit, note=''):
    image = Image.new('1', (width, height), WHITE)
    draw = ImageDraw.Draw(image)
    draw.rectangle((6, 6, width - 7, height - 7), outline=BLACK, width=4)
    draw.rectangle((14, 14, width - 15, height - 15), outline=BLACK, width=1)
    draw_cloud(draw, 50, 60)

    draw.text((400, 48), 'Hello!', font=font(80, True), fill=BLACK)
    draw.text((402, 146), "I'm your weatherBox.", font=font(32), fill=BLACK)
    draw.text((402, 196), "Today's forecast:", font=font(24), fill=BLACK)
    draw.text((402, 226), '100% chance of', font=font(30, True), fill=BLACK)
    draw.text((402, 262), 'something good', font=font(30, True), fill=BLACK)

    draw.line((30, 322, width - 30, 322), fill=BLACK, width=3)
    for i, (x, (title, detail)) in enumerate(zip((32, 284, 524), STEPS)):
        draw.ellipse((x, 350, x + 44, 394), fill=BLACK)
        draw.text((x + 22, 372), str(i + 1), font=font(30, True), fill=WHITE, anchor='mm')
        draw.text((x + 56, 348), title, font=font(23, True), fill=BLACK)
        draw.text((x + 56, 378), detail, font=font(19), fill=BLACK)

    if note:
        draw.text((width // 2, 432), fit(draw, note, font(22, True), width - 80),
                  font=font(22, True), fill=BLACK, anchor='mm')
    else:
        draw.text((width // 2, 432), CARD_HINT, font=font(20), fill=BLACK, anchor='mm')
    return image
