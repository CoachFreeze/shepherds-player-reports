# Dugout Tracer brand guide

Tagline: **Every pitch. Every game. Everywhere.** A product of Shepherds Baseball.
The logo files are in `static/site/brand/`. The colors and type below are the ones the public site uses (`templates/site_base.html`).

## Logo mark
A baseball whose stitches carry a copper trend line.

| File | Use |
| --- | --- |
| <img src="../static/site/brand/mark_dark.svg" width="72" style="background:#15483a"> `mark_dark.svg` | On dark green |
| <img src="../static/site/brand/mark_light.svg" width="72"> `mark_light.svg` | On cream or white |
| <img src="../static/site/brand/touch_icon.png" width="72"> `touch_icon.png` | 180×180 app and home-screen icon (the dark mark on green) |
| <img src="../static/site/brand/favicon.svg" width="72"> `favicon.svg`, `favicon.ico` | Browser tab icon (the mark on a green rounded square, so it shows on light and dark tab bars). Added to every page by `app.favicon_tags`; `/favicon.ico` serves the .ico |

It stays readable down to 24 px.

## Logos
| File | Use |
| --- | --- |
| `logo_dark_full.svg` / `logo_light_full.svg` | Mark, name and tagline: footers, covers, documents |
| `logo_dark_nav.svg` / `logo_light_nav.svg` | Mark and name: the site header (52 px tall) |
| `logo_mono_nav.svg` | One color (gray `#8a949a`): print and partner pages |

<img src="../static/site/brand/logo_light_full.svg" width="360">

## Colors
| Name | Hex | Used for |
| --- | --- | --- |
| Dugout green | `#15483a` | Hero, header, bands |
| Deep green | `#0f3a2e` | Footer |
| Ink | `#12372c` | Headings and body text |
| Copper | `#b5763a` | The mark, accents, pilot buttons |
| Saddle | `#9c6128` | Main buttons, eyebrow labels |
| Saddle dark | `#7e4e1f` | Links, button hover |
| Cream | `#f6f1e4` | Page background; the mark on dark |
| Card | `#fffdf8` | Cards |
| Muted | `#5d6b63` | Secondary text |
| Line | `#e4dccb` | Borders and rules |

## Type
- **Oswald** (500–700): headlines (h1 56 px, h2 38 px), team and player names. Eyebrow labels in Oswald 600, 12–13 px, uppercase,
  letter-spacing .16em, in saddle.
- **Barlow** (400–700): body copy at 15–19 px, line height 1.5; buttons in Barlow 700.
- Both come from Google Fonts; Arial is the fallback.

## Components
- Pill buttons (fully rounded): saddle for the main action, copper for the pilot, an outline on dark backgrounds, and a gray
  "Coming Soon" that can't be clicked.
- Cards: cream-white, 16 px corners, a soft shadow.
- The "Now selecting" badge: a copper outline pill with a filled copper label.

## Rules
- The name is always **Dugout Tracer**, two words, both capitalized. Never the old working name.
- Dark versions go on green, light versions on cream or white.
- Don't recolor, stretch or add effects to the mark, and leave clear space around it of at least a quarter of its width
  (owner may change these two).
- Team pages inside the app use each school's own theme colors; green and copper are for Dugout Tracer itself.
- No "Statcast" or "Baseball Savant" branding. Trackman is the only tracking system named.
