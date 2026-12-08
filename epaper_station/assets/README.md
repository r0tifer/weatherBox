# Display assets

Fonts the screen is drawn with. They ship with the station so the screen looks the same on
every install and in the tests, without depending on the fonts the OS happens to have.

| File | Used for | Source | Licence |
|------|----------|--------|---------|
| `DejaVuSans.ttf`, `DejaVuSans-Bold.ttf` | all text | [DejaVu Fonts 2.37](https://dejavu-fonts.github.io/) | Bitstream Vera licence, see `DejaVu-LICENSE.txt` |
| `weathericons-regular.ttf` | weather icons | [Weather Icons](https://github.com/erikflowers/weather-icons) by Erik Flowers | SIL OFL 1.1, see `WeatherIcons-OFL.txt` |

Weather icons are drawn as font glyphs, so any size works (the large current-conditions icon
and the small forecast icons planned for Phase 9). The glyph for each weather code is in
`render.ICONS`; look up more in the project's `css/weather-icons.css` (for example
`.wi-day-sunny` is `\f00d`).
