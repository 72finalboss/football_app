# Fonts

The app's two fonts live here so a build never downloads them. `next/font/google` used to fetch them from Google Fonts
at build time, and that download sometimes failed with `An error occurred in next/font` (`Cannot read properties of
null (reading '1')`). On 2026-12-18 it failed 3 of the 6 phone builds.

| File | Font | Version | Weights |
|---|---|---|---|
| `PlusJakartaSans-wght.woff2` | Plus Jakarta Sans, variable | 2.071 | 200–800 |
| `JetBrainsMono-wght.woff2` | JetBrains Mono, variable | 2.211 | 400–800 |

- **Source:** `ofl/plusjakartasans/PlusJakartaSans[wght].ttf` and `ofl/jetbrainsmono/JetBrainsMono[wght].ttf` in
  [google/fonts](https://github.com/google/fonts) at commit `f8656d9819bfc7754f09a597410c58825a5efcfc`. These are the
  same versions Google Fonts served.
- **Changes, made with fontTools 4.69.1:**
  - JetBrains Mono's weight axis is limited to 400–800, as Google Fonts served it.
  - Each file keeps exactly the characters the Google Fonts build shipped: 605 for Plus Jakarta Sans and 663 for
    JetBrains Mono. Those are Latin, Latin Extended and Vietnamese, plus Greek and Cyrillic for JetBrains Mono.
  - Every OpenType feature is kept, including `tnum` for the `tabular-nums` class.
  - The output is WOFF2.
- **Checked:** every character has the same outline and width as in Google's files at every weight the app uses.
  That is 3,630 glyph and weight pairs for Plus Jakarta Sans and 2,652 for JetBrains Mono.
- **Licence:** both fonts are under the SIL Open Font License 1.1 (`OFL-PlusJakartaSans.txt`, `OFL-JetBrainsMono.txt`).
