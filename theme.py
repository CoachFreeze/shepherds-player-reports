"""
Per-program color themes. A program's dashboard and reports pick up its school colors automatically:

  1. a coach/admin override saved on the Team Dashboard (data/team/<program>.json -> "theme"), else
  2. colors read from the school's logo in assets/schools/ (plus the badge background when it's a color, e.g. Long Beach State's gold), else
  3. the default Dugout Tracer teal.

A theme is two picked colors (brand = dark header color, accent = buttons, links and highlights). Everything else is derived so text stays
readable on every background: accent_ink (accent darkened for text on white), on_accent (text on an accent button), accent_dark (hover),
accent_on_dark (accent for text on the brand-colored header).
"""
import colorsys
import functools
import os
import re

DEFAULT = {'brand': '#22303a', 'accent': '#5c97a8'}
_HEX = re.compile(r'^#[0-9a-fA-F]{6}$')


# ------------------------------------------------------------------ color math
def _rgb(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return '#%02x%02x%02x' % tuple(max(0, min(255, round(c))) for c in rgb)


def _lum(rgb):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _hls(rgb):
    return colorsys.rgb_to_hls(*(c / 255 for c in rgb))


def _from_hls(h, l, s):
    return tuple(c * 255 for c in colorsys.hls_to_rgb(h, max(0, min(1, l)), max(0, min(1, s))))


def _shift(rgb, target_bg, want, direction):
    """Moves lightness (darker or lighter) until the color has `want` contrast against target_bg."""
    h, l, s = _hls(rgb)
    for _ in range(40):
        if contrast(_from_hls(h, l, s), target_bg) >= want:
            break
        l += 0.02 * direction
        if l <= 0.04 or l >= 0.96:
            break
    return _from_hls(h, l, s)


# ------------------------------------------------------------------ reading a logo
@functools.lru_cache(maxsize=64)
def _from_logo(path, badge_bg):
    """(brand hex, accent hex) from a logo PNG; None if it has no usable color."""
    from PIL import Image
    try:
        im = Image.open(path).convert('RGBA')
    except Exception:
        return None
    im.thumbnail((140, 140))
    px = [p for p in im.getdata() if p[3] > 200]
    if not px:
        return None
    dark_neutral = 0
    sectors = {}
    for r, g, b, _ in px:
        h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if l > 0.93 or (s < 0.12 and l > 0.25):          # white and gray: not a team color
            continue
        if s < 0.2 and l <= 0.25:
            dark_neutral += 1
            continue
        if s >= 0.35 and 0.1 < l < 0.8:
            k = int(h * 12) % 12                          # 30-degree hue sectors merge a color's shades
            a = sectors.setdefault(k, [0, 0, 0, 0])
            a[0] += 1
            a[1] += r
            a[2] += g
            a[3] += b
    chroma_n = sum(a[0] for a in sectors.values())
    clusters = sorted(([a[0], (a[1] / a[0], a[2] / a[0], a[3] / a[0])] for a in sectors.values() if a[0] >= 0.02 * max(chroma_n, 1)), key=lambda c: -c[0])
    total = len(px)
    if not clusters and not dark_neutral:
        return None
    top = clusters[0][1] if clusters else None
    if top is not None and _hls(top)[1] < 0.32:
        brand = top
    elif dark_neutral / total >= 0.15 or top is None:
        brand = (22, 25, 28)
    else:
        h, l, s = _hls(top)
        brand = _from_hls(h, 0.2, min(s, 0.6))
    neutral_brand = brand == (22, 25, 28)
    accent = _rgb(badge_bg) if (badge_bg and badge_bg.upper() != '#FFFFFF') else None
    if accent is None and top is not None:
        if neutral_brand:
            accent = top                                   # black + a color: the color is the accent
        else:
            th = _hls(top)[0]
            for n, c in clusters[1:]:                      # a real second team color (gold next to cardinal, orange next to navy)
                if n >= 0.08 * chroma_n and 0.3 < _hls(c)[1] < 0.85 and abs(((_hls(c)[0] - th + 0.5) % 1) - 0.5) > 0.11:
                    accent = c
                    break
            if accent is None:                             # one-color logo: the accent is that color, kept bright enough to read as a color
                h, l, s = _hls(top)
                accent = _from_hls(h, min(max(l, 0.42), 0.55), max(s, 0.55))
    if accent is None:
        accent = _rgb(DEFAULT['accent'])
    return _hex(brand), _hex(accent)


# ------------------------------------------------------------------ public API
def _valid(c):
    return bool(c) and bool(_HEX.match(c))


def _build(brand, accent):
    b, a = _rgb(brand), _rgb(accent)
    white = (255, 255, 255)
    ink = _shift(a, white, 4.5, -1)
    on_dark = _shift(a, b, 4.5, +1) if contrast(a, b) < 4.5 else a
    on_accent = '#ffffff' if contrast(white, a) >= contrast((27, 27, 27), a) else '#1b1b1b'
    h, l, s = _hls(a)
    return {'brand': _hex(b), 'accent': _hex(a), 'accent_ink': _hex(ink), 'accent_dark': _hex(_from_hls(h, l * 0.88, s)),
            'accent_on_dark': _hex(on_dark), 'on_accent': on_accent}


# Official school colors where the logo can't give them (Biola: red header with a blue stripe). A coach's saved override still wins.
PROGRAM_DEFAULTS = {'demo_university': ('#15483a', '#b5763a'),       # Dugout Tracer's own green and copper (site_base.html)
                    'biola_university': ('#d2373f', '#5f9dda'), 'shepherds': ('#744c28', '#79add3'), 'ucla': ('#4073a7', '#e8ad43')}


def _school_key(program):
    """'ucla', 'ucla_bruins' and 'ucla_baseball' all get UCLA's colors."""
    if program in PROGRAM_DEFAULTS:
        return program
    return next((k for k in PROGRAM_DEFAULTS if k == 'ucla' and (program or '').startswith('ucla')), None)


def default_pair(program):
    """(brand, accent, source) the program would get with no override: logo colors, else the Dugout Tracer default."""
    import pipeline
    import store
    if _school_key(program):
        return PROGRAM_DEFAULTS[_school_key(program)][0], PROGRAM_DEFAULTS[_school_key(program)][1], 'school'
    entry = pipeline._badge_entry(store.program_label(program), program) if program else None
    if entry:
        fname, bg = entry
        got = _from_logo(pipeline.school_file_path(fname), bg)
        if got:
            return got[0], got[1], 'logo'
    return DEFAULT['brand'], DEFAULT['accent'], 'default'


def for_program(program):
    """The full theme dict for a program (see module doc)."""
    brand, accent, src = default_pair(program)
    if program:
        try:
            import team
            ov = team.load(program).get('theme') or {}
            if _valid(ov.get('brand')) and _valid(ov.get('accent')):
                brand, accent, src = ov['brand'], ov['accent'], 'custom'
        except Exception:
            pass
    t = _build(brand, accent)
    t['source'] = src
    return t


def css(t):
    return (f":root{{--brand:{t['brand']};--accent:{t['accent']};--accent-ink:{t['accent_ink']};--accent-dark:{t['accent_dark']};"
            f"--accent-on-dark:{t['accent_on_dark']};--on-accent:{t['on_accent']};--accent-teal:{t['accent_ink']};}}")


# ---------------------------------------------------------------- header watermark logo
WM_BUILTIN = {'long_beach_state': 'long_beach_state.png', 'biola_university': 'biola_university.png', 'ucla': 'ucla.png'}


def custom_logo_path(program):
    import store
    return os.path.join(store.DATA_DIR, 'logos', f'{program}.png')


def builtin_logo_path(program):
    import pipeline
    key = program if program in WM_BUILTIN else ('ucla' if (program or '').startswith('ucla') else None)
    p = os.path.join(pipeline.APP_DIR, 'assets', 'watermarks', WM_BUILTIN[key]) if key else None
    return p if p and os.path.exists(p) else None


def watermark_source(program):
    """('custom'|'builtin'|'school', path or logo file name) for the logo that sits in the dashboard header, or None."""
    import pipeline
    import store
    if not program:
        return None
    p = custom_logo_path(program)
    if os.path.exists(p):
        return 'custom', p
    p = builtin_logo_path(program)
    if p:
        return 'builtin', p
    b = pipeline.school_badge_file(store.program_label(program), program)
    return ('school', b[0]) if b else None


# ------------------------------------------------------------------ team colors for charts (win probability)
def chart_color(brand, accent):
    """The one color that reads as a team on a white chart: the more colorful of the pair, kept between dark and washed out
    (Long Beach State's black and gold -> gold; Biola's red and blue -> red)."""
    best = None
    for c in (brand, accent):
        if not _valid(c):
            continue
        h, l, s = _hls(_rgb(c))
        score = s * (1 - abs(l - 0.45) * 1.4)
        if best is None or score > best[0]:
            best = (score, c)
    if not best or best[0] < 0.12:                                 # black / gray / white team: a slate that still reads
        return '#3b4b55'
    h, l, s = _hls(_rgb(best[1]))
    return _hex(_from_hls(h, min(max(l, 0.32), 0.55), s))


def _close(a, b):
    ha, la, sa = _hls(_rgb(a))
    hb, lb, sb = _hls(_rgb(b))
    dh = abs(((ha - hb + 0.5) % 1) - 0.5)
    if sa > 0.25 and sb > 0.25:
        return dh < 0.07                                           # same hue family (gold vs gold, red vs maroon)
    return contrast(_rgb(a), _rgb(b)) < 1.4                        # grays / near-blacks: only when they're also close in shade


@functools.lru_cache(maxsize=256)
def logo_palette(path):
    """The logo's team colors, most used first (each at least 8% of the colored pixels): ['#00274c', '#ffcb05']."""
    from PIL import Image
    try:
        im = Image.open(path).convert('RGBA')
    except Exception:
        return ()
    im.thumbnail((140, 140))
    sectors = {}
    for r, g, b, al in im.getdata():
        if al < 200:
            continue
        h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if s >= 0.3 and 0.08 < l < 0.85:
            k = int(h * 12) % 12
            a = sectors.setdefault(k, [0, 0, 0, 0])
            a[0] += 1
            a[1] += r
            a[2] += g
            a[3] += b
    tot = sum(a[0] for a in sectors.values())
    cl = sorted((a for a in sectors.values() if a[0] >= 0.08 * max(tot, 1)), key=lambda a: -a[0])
    return tuple(_hex((a[1] / a[0], a[2] / a[0], a[3] / a[0])) for a in cl)


def matchup_colors(us_pair, opp_colors):
    """(our chart color, theirs). The opponent gets the first of its colors that doesn't look like ours, else gray."""
    us = chart_color(*us_pair)
    for c in (opp_colors or ()):
        cc = chart_color(c, c)
        if cc != '#3b4b55' and not _close(us, cc):
            return us, cc
    return us, '#8a959c'


def logo_pair(path, bg=None):
    """Kept for callers that want (brand, accent) from a logo file, or None."""
    if not path:
        return None
    try:
        return _from_logo(path, bg)
    except Exception:
        return None


def on_color(c):
    """White or near-black text, whichever reads better on `c`."""
    rgb = _rgb(c)
    return '#ffffff' if contrast((255, 255, 255), rgb) >= contrast((27, 27, 27), rgb) else '#1b1b1b'
