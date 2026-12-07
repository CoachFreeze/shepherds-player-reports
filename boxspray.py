"""Spray zones from box-score play-by-play (Dec 2026).

A scouted opponent's hitters have no tracked batted balls for most of their games, but every box score's play-by-play says where
each ball in play went: "singled through the left side", "flied out to cf to left center", "doubled down the rf line",
"grounded out to ss". This counts each ball in a section of the field (five infield, five outfield, and the area in front of the
plate), so a season report can show the share of each hitter's balls in play that went to each section.

The direction comes from the zone or the fielder named. Infield or outfield comes from the result, the kind of batted ball and the
fielder: an infield grounder or pop up stays in the infield, as does a single through the hole (in the section it went through);
a fly out or a hit to an outfield zone is in the outfield. A box score gives no exact spots, and the page says so.

Sources, for team T and season Y:
  * T's own box scores (data/opponents/T.json 'usage' games, 'b': [[batter as written, code]] from scrapers/opponents.py), and
  * the box scores of programs in the app that played T (data/boxscores/<program>/Y.json, T's half innings), for games T's own
    site didn't give.
Only derived codes are stored (result, kind of ball, zone, fielder, depth word), never the play-by-play text.
"""
import hashlib
import html
import json
import math
import os
import re

import boxscores as B
import field_art
import store

# fielder -> (spray angle, depth in feet where he plays a ground ball)
FIELDER = {'p': (0, 58), 'c': (0, 12), '1b': (33, 102), '2b': (13, 142), 'ss': (-13, 142), '3b': (-33, 106),
           'lf': (-28, 275), 'cf': (0, 305), 'rf': (28, 275)}
INFIELD = ('p', 'c', '1b', '2b', 'ss', '3b')
# zone words -> spray angle (0 = center, + = right field)
ZONE = {'lfl': -41, 'lf': -28, 'lc': -16, 'cf': 0, 'rc': 16, 'rf': 28, 'rfl': 41, 'mid': 0, 'ls': -24, 'rs': 24}
ZONE_RX = [(r'down the (?:lf|left field) line|down the left[- ]field line', 'lfl'), (r'down the (?:rf|right field) line|down the right[- ]field line', 'rfl'),
           (r'left[- ]cent(?:er|re)|\blcf\b', 'lc'), (r'right[- ]cent(?:er|re)|\brcf\b', 'rc'), (r'up the middle|through the middle', 'mid'),
           (r'through the left side|left side of the infield', 'ls'), (r'through the right side|right side of the infield', 'rs'),
           (r'left field', 'lf'), (r'right field', 'rf'), (r'cent(?:er|re) field', 'cf')]
FIELD_WORDS = [(r'\bshortstop\b|\bshort\b', 'ss'), (r'\bsecond base(?:man)?\b', '2b'), (r'\bthird base(?:man)?\b', '3b'),
               (r'\bfirst base(?:man)?\b', '1b'), (r'\bpitcher\b', 'p'), (r'\bcatcher\b', 'c'),
               (r'\b(ss|2b|3b|1b|lf|cf|rf|p|c)\b', None)]
ZONE_NAMES = {'lfl': 'down the left-field line', 'lf': 'to left field', 'lc': 'to left-center', 'cf': 'to center field',
              'rc': 'to right-center', 'rf': 'to right field', 'rfl': 'down the right-field line', 'mid': 'up the middle',
              'ls': 'through the left side', 'rs': 'through the right side'}
FIELD_NAMES = {'p': 'the pitcher', 'c': 'the catcher', '1b': 'first base', '2b': 'second base', 'ss': 'short', '3b': 'third base',
               'lf': 'left field', 'cf': 'center field', 'rf': 'right field'}
BB_NAMES = {'GB': 'ground ball', 'LD': 'line drive', 'FB': 'fly ball', 'PU': 'pop up', 'BU': 'bunt'}
CHART_RES = {'1B': '1B', '2B': '2B', '3B': '3B', 'HR': 'HR', 'OUT': 'OUT', 'DP': 'OUT', 'FC': 'FC', 'ROE': 'ERR', 'SF': 'SAC', 'SH': 'SAC'}


# ------------------------------------------------------------------ words -> code
def code(text):
    """One play's text -> (batter as written, 'RES BB ZONE FLD DEPTH') for a ball in play, or None (a strikeout, walk, runner
    event, or a line that isn't a plate appearance). Missing parts are '-'."""
    t = re.sub(r'\([^)]*\)', '', text or '').strip()
    first = t.split(';')[0].strip()
    mb, mr = B._BAT.search(first), B._RUN.search(first)
    if not mb or (mr and mr.start() < mb.start()):
        return None
    fl = first.lower()
    if 'out at first' in fl and ('picked off' in fl or 'caught stealing' in fl):
        return None
    res = B._result(first)
    if res not in CHART_RES:
        return None
    name = B._subject(first, B._BAT)
    rest = fl[mb.start():]
    rest = re.sub(r',?\s*\d*\s*rbi\b.*$', '', rest)
    zone = next((z for rx, z in ZONE_RX if re.search(rx, rest)), '-')
    fld = '-'
    for rx, f in FIELD_WORDS:
        m = re.search(rx, re.sub(r'(left|right|center) field|down the \w+ line|left side|right side', ' ', rest))
        if m:
            fld = f or m.group(1)
            break
    bb = B._bb_type(first) or '-'
    if bb == '-' and ('bunt' in rest):
        bb = 'BU'
    depth = 'deep' if re.search(r'\bdeep\b|warning track|off the wall', rest) else ('shallow' if re.search(r'\bshallow\b|\bblooper\b|in the infield', rest) else '-')
    if 'fouled out' in rest or 'foul territory' in rest:
        depth = 'foul'
    if zone == '-' and fld == '-' and res in ('FC', 'DP'):     # 'reached on a fielder's choice; Jones out at second ss to 2b'
        m = re.search(r'\bout at \w+(?: base)?,? (ss|2b|3b|1b|p|c)\b', t.lower())
        if m:
            fld = m.group(1)
            bb = 'GB' if bb == '-' else bb
    if zone == '-' and fld == '-':
        return None
    return name, ' '.join((res, bb, zone, fld, depth))


def balls_from_rows(rows):
    """[[batter, code]] from a list of play texts (one team's half innings, in order)."""
    out = []
    for t in rows:
        c = code(t)
        if c:
            out.append([c[0], c[1]])
    return out


# ------------------------------------------------------------------ code -> spot
def _jit(seed, n):
    h = hashlib.md5(seed.encode()).digest()
    return [(h[i] / 255.0) * 2 - 1 for i in range(n)]


def place(c, seed='', jitter=True):
    """'RES BB ZONE FLD DEPTH' -> (spray angle, distance ft, chart result, bb) or None. jitter=False: the zone's or fielder's own
    spot, for counting balls by section."""
    res, bb, zone, fld, depth = (c.split() + ['-'] * 5)[:5]
    bb = None if bb == '-' else bb
    zone = None if zone == '-' else zone
    fld = None if fld == '-' else fld
    ja, jd = _jit(seed + c, 2) if jitter else (0.0, 0.0)
    if zone:
        ang = ZONE[zone] + ja * (3 if zone in ('lfl', 'rfl') else 6)
    elif fld:
        ang = FIELDER[fld][0] + ja * (4 if fld in INFIELD else 9)
    else:
        return None
    of_zone = zone in ('lfl', 'lf', 'lc', 'cf', 'rc', 'rf', 'rfl')
    inf = fld in INFIELD
    if res == 'HR':
        dist = 470
    elif depth == 'foul' and fld:
        ang = (47 if ang > 0 else -47) if fld != 'c' else ang
        dist = 18 if fld == 'c' else (95 if inf else 230)
    elif bb == 'BU':
        dist = {'p': 38, 'c': 12, '1b': 52, '3b': 55}.get(fld, 45)
    elif res == '3B':
        dist = 318 if zone in ('lfl', 'rfl') else 350
    elif res == '2B':
        dist = 282 if zone in ('lfl', 'rfl') else (325 if zone in ('lc', 'rc') else (255 if zone in ('mid', 'ls', 'rs') else 300))
        if depth == 'deep':
            dist += 30
    elif res == '1B':
        if zone in ('mid', 'ls', 'rs') or (inf and not of_zone and bb != 'LD'):
            dist = 150 if zone else FIELDER[fld][1] * 0.85          # through the infield, or an infield hit
        elif depth == 'shallow':
            dist = 150
        else:
            dist = 165 if bb == 'GB' else (190 if zone not in ('lfl', 'rfl') else 205)
    elif inf and not (of_zone and not inf):
        base = FIELDER[fld][1]
        dist = base * (0.92 if bb == 'PU' else 1.0) if bb != 'FB' else base * 0.95
        if zone in ('lfl', 'rfl'):
            ang = (-43 if zone == 'lfl' else 43) + ja * 2
    else:                                                        # an outfielder's play
        dist = {'LD': 240, 'PU': 195}.get(bb, 305 if (fld == 'cf' or zone in ('cf', 'lc', 'rc')) else 282)
        if res == 'ROE':
            dist = 235
        if depth == 'deep':
            dist += 40
        elif depth == 'shallow':
            dist -= 75
    return ang, dist * (1 + jd * 0.06), CHART_RES[res], bb


def describe(c):
    res, bb, zone, fld, depth = (c.split() + ['-'] * 5)[:5]
    words = field_art.RESULT_NAMES.get(CHART_RES.get(res, ''), res)
    if res == 'DP':
        words = 'Double play'
    elif res == 'SF':
        words = 'Sacrifice fly'
    elif res == 'SH':
        words = 'Sacrifice bunt'
    kind = BB_NAMES.get(bb)
    where = ZONE_NAMES.get(zone) or (('to ' + FIELD_NAMES[fld]) if fld in FIELD_NAMES else '')
    if res == 'ROE' and fld in FIELD_NAMES:
        where = 'by the ' + {'p': 'pitcher', 'c': 'catcher', '1b': 'first baseman', '2b': 'second baseman', 'ss': 'shortstop',
                             '3b': 'third baseman', 'lf': 'left fielder', 'cf': 'center fielder', 'rf': 'right fielder'}[fld]
    if depth == 'foul':
        return 'Foul out' + ((' to ' + FIELD_NAMES[fld]) if fld in FIELD_NAMES else '')
    return ' '.join(x for x in (words + (',' if kind else ''), kind or '', where) if x).replace(' ,', ',')


# ------------------------------------------------------------------ collecting a team's season
def _norm(s):
    return re.sub(r'[^a-z]', '', (s or '').lower())


_SUFFIX = re.compile(r'^(jr|sr|ii|iii|iv|v)\.?$', re.I)


def _name_parts(name):
    """'Contreras,Paul' / 'P. Contreras' / 'Paul Contreras' / 'FarmerIV,Tommy' / 'Ortega II, Efren' -> (['contreras'], 'p'):
    the surname's words without a suffix (Jr., II, IV, even when glued on), and the first initial."""
    n = re.sub(r'\s+', ' ', (name or '').strip())
    if ',' in n:
        last, _, first = n.partition(',')
    else:
        parts = n.replace('.', '. ').split()
        parts = [w for w in parts if not _SUFFIX.match(w)]
        first, last = (parts[0], ' '.join(parts[1:])) if len(parts) > 1 else ('', n)
    last = re.sub(r'(?<=[a-z])(?:IV|III|II|Jr\.?|Sr\.?)$', '', last.strip())
    words = [_norm(w) for w in last.split() if not _SUFFIX.match(w) and _norm(w)]
    first = [w for w in first.split() if not _SUFFIX.match(w)]
    return words or [_norm(last)], _norm(first[0] if first else '')[:1]


def name_keys(name):
    """Ways to find a player, most exact first: full surname + initial, its last word + initial, full surname, its last word."""
    words, fi = _name_parts(name)
    full, tail = ''.join(words), words[-1]
    return [f'f:{full}:{fi}', f't:{tail}:{fi}', f'F:{full}', f'T:{tail}']


def season_balls(team, year):
    """{'games': n, 'own': n from T's site, 'ours': n from our programs' box scores, 'balls': [{'who','c','d','opp','seed'}]}."""
    import oppscout
    d = oppscout._load_all().get(team) or {}
    games = (d.get('usage') or {}).get(str(year)) or []
    out, dates, own = [], set(), 0
    for g in games:
        if 'b' not in g:
            continue
        dates.add(g['d'])
        own += 1
        for i, (who, c) in enumerate(g['b']):
            out.append({'who': who, 'c': c, 'd': g['d'], 'opp': g.get('opp') or '', 'seed': f"{g.get('id')}:{i}"})
    ours = 0
    for prog in sorted(B.PROGRAMS):
        try:
            S = B.season(prog, year) if B.has(prog) else None
        except Exception:
            S = None
        for g in (S or {}).get('games', []):
            if oppscout.team_for(g.get('opp')) != team or g['date'] in dates or not g.get('pbp'):
                continue
            if g['date'][5:7] not in ('01', '02', '03', '04', '05', '06'):
                continue                                         # fall games aren't part of a season
            half = 0 if g['us_home'] else 1                      # the opponent bats in the top when we're home
            rows = [r['t'] for r in g['pbp'] if r['tb'] == half]
            dates.add(g['date'])
            ours += 1
            for i, (who, c) in enumerate(balls_from_rows(rows)):
                out.append({'who': who, 'c': c, 'd': g['date'], 'opp': store.program_label(prog), 'seed': f"{prog}:{g.get('gid')}:{i}"})
    return {'games': own + ours, 'own': own, 'ours': ours, 'balls': out}


def by_hitter(team, year, hitters):
    """{hitter key: [ball]} for a report's hitter rows (each with 'raw' name and 'key'); a ball goes to the one hitter its name
    finds (Jr., II and IV ignored, 'J. Maggio' finds Di Maggio, Jesse); unmatched or ambiguous balls are dropped."""
    S = season_balls(team, year)
    idx = {}
    for x in hitters:
        for k in name_keys(x.get('raw') or x.get('name')):
            if x not in idx.setdefault(k, []):
                idx[k].append(x)
    out = {}
    for b in S['balls']:
        for k in name_keys(b['who']):
            hit = idx.get(k) or []
            if len(hit) == 1:
                out.setdefault(hit[0]['key'], []).append(b)
                break
    return S, out


# ------------------------------------------------------------------ the chart
def summary(balls, bats=''):
    """Field split (left / center / right of the placed balls, with pull and opposite field when he bats one way), share on the
    ground, and the result tally."""
    pts = [p for p in (place(b['c'], b['seed']) for b in balls) if p]
    n = len(pts)
    if not n:
        return None
    left = sum(1 for p in pts if p[0] < -15)
    right = sum(1 for p in pts if p[0] > 15)
    cen = n - left - right
    pull = oppo = None
    if bats in ('R', 'L'):
        pull, oppo = (left, right) if bats == 'R' else (right, left)
    typed = [p[3] for p in pts if p[3] in ('GB', 'LD', 'FB', 'PU')]
    gb = sum(1 for t in typed if t == 'GB')
    return {'n': n, 'left': left / n, 'center': cen / n, 'right': right / n, 'pull': None if pull is None else pull / n,
            'oppo': None if oppo is None else oppo / n, 'gb': gb / len(typed) if len(typed) >= 5 else None}


# ------------------------------------------------------------------ the zone map: share of balls in play by section
IF_R, PLATE_R = 160, 62          # ft: the edge of the infield grass, and the area in front of the plate (bunts, the pitcher, the catcher)
IF_F, PL_F = 0.56, 0.17          # drawn as these shares of the fence distance: not to scale, so the infield's sections can be read
SECTIONS = [  # id, name, infield?, from deg, to deg
    ('i3b', 'Third-base side', True, -45, -27), ('iss', 'Shortstop side', True, -27, -9), ('imid', 'Up the middle', True, -9, 9),
    ('i2b', 'Second-base side', True, 9, 27), ('i1b', 'First-base side', True, 27, 45),
    ('olf', 'Left field', False, -45, -27), ('olc', 'Left-center', False, -27, -9), ('ocf', 'Center field', False, -9, 9),
    ('orc', 'Right-center', False, 9, 27), ('orf', 'Right field', False, 27, 45)]
SECTION_NAMES = {k: n for k, n, *_ in SECTIONS}
SECTION_NAMES['plate'] = 'In front of the plate'


def section(c):
    """The section a ball's code puts it in (no scatter), or None."""
    p = place(c, jitter=False)
    if not p:
        return None
    ang, dist = max(-44.9, min(44.9, p[0])), p[1]
    if dist < PLATE_R + 8:
        return 'plate'
    inf = dist < IF_R + 15
    return next(k for k, _, i, a0, a1 in SECTIONS if i == inf and a0 <= ang < a1 + (0.01 if a1 == 45 else 0))


def zones(balls):
    """{'n': placed balls, 'by': {section: {'n', 'share', 'res': {chart result: n}}}, 'inf': infield share}."""
    by = {}
    for b in balls:
        k = section(b['c'])
        if not k:
            continue
        z = by.setdefault(k, {'n': 0, 'res': {}})
        z['n'] += 1
        r = CHART_RES.get(b['c'].split()[0], '')
        r = {'FC': 'OUT', 'SAC': 'OUT'}.get(r, r)
        z['res'][r] = z['res'].get(r, 0) + 1
    n = sum(z['n'] for z in by.values())
    for z in by.values():
        z['share'] = z['n'] / n
    inf = sum(z['n'] for k, z in by.items() if k == 'plate' or k.startswith('i')) / n if n else None
    return {'n': n, 'by': by, 'inf': inf}


LO_C, HI_C = (246, 236, 230), (140, 45, 34)        # one hue, light to dark: more balls, darker
EMPTY_C = '#f2f3f1'


def _shade(t):
    t = max(0.0, min(1.0, t)) ** 0.8
    return '#%02x%02x%02x' % tuple(round(a + (b - a) * t) for a, b in zip(LO_C, HI_C))


def zone_svg(balls, park=None, width=360, uid='z'):
    """The field split into sections, each shaded and labeled with its share of the hitter's balls in play."""
    import ballparks
    Z = zones(balls)
    if not Z['n']:
        return '<div class="empty">No balls in play could be placed from the play-by-play.</div>'
    fence = ballparks.fence(park) if park else field_art._std_fence
    xmax = max(field_art._std_fence(45), max(fence(d) for d in (-45, 45))) * 0.7072
    top = max(430, max(fence(d) * math.cos(math.radians(d)) for d in range(-45, 46, 5)) + 22)
    pad = 30
    k = (width - 2 * pad) / (2 * xmax)
    H = int((top + 20) * k)
    cx = width / 2

    def P(d, deg):
        r = math.radians(deg)
        return cx + d * math.sin(r) * k, (top - d * math.cos(r)) * k

    def arc(r_of, a0, a1):
        return [P(r_of(a), a) for a in [a0 + (a1 - a0) * i / 24 for i in range(25)]]

    def poly(pts):
        return ' '.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    mx = max(z['share'] for z in Z['by'].values())
    out = [f'<svg viewBox="0 0 {width} {H}" width="{width}" height="{H}" xmlns="http://www.w3.org/2000/svg" role="img" '
           f'aria-label="Share of balls in play by section of the field" style="display:block;max-width:100%;height:auto;margin:0 auto;" font-family="Barlow,Arial,sans-serif">']

    def cell(key, pts, lx, ly, big):
        z = Z['by'].get(key)
        share = z['share'] if z else 0
        t = share / mx if mx else 0
        fill = _shade(t) if z else EMPTY_C
        ink = '#fff' if z and t > 0.55 else '#22303a'
        if z:
            hits = sum(v for r, v in z['res'].items() if r in field_art.HITS)
            parts = [f"{v} {field_art.RESULT_NAMES.get(r, r).lower() + ('s' if v != 1 else '') if r in field_art.HITS else ('out' + ('s' if v != 1 else '') if r == 'OUT' else 'error' + ('s' if v != 1 else ''))}"
                     for r, v in sorted(z['res'].items(), key=lambda kv: ['HR', '3B', '2B', '1B', 'OUT', 'ERR'].index(kv[0]) if kv[0] in ('HR', '3B', '2B', '1B', 'OUT', 'ERR') else 9)]
            tip = f"{SECTION_NAMES[key]}: {z['n']} of {Z['n']} ({share * 100:.0f}%) · " + ', '.join(parts)
        else:
            tip = f"{SECTION_NAMES[key]}: none of {Z['n']}"
        out.append(f'<polygon class="zc" points="{poly(pts)}" fill="{fill}" stroke="#fff" stroke-width="2" stroke-linejoin="round" '
                   f'data-tip="{html.escape(tip)}" style="cursor:pointer;"><title>{html.escape(tip)}</title></polygon>')
        if z:
            out.append(f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-family="Oswald,Arial,sans-serif" font-weight="700" '
                       f'font-size="{big}" fill="{ink}" pointer-events="none">{share * 100:.0f}%</text>')
    for key, name, inf, a0, a1 in SECTIONS:
        if inf:
            pts = arc(lambda a: IF_F * fence(a), a0, a1) + arc(lambda a: PL_F * fence(a), a1, a0)
            mid = (a0 + a1) / 2
            lab = P((IF_F + PL_F) / 2 * fence(mid) + 4, mid)
            cell(key, pts, lab[0], lab[1] + 5, 13)
        else:
            pts = arc(fence, a0, a1) + arc(lambda a: IF_F * fence(a), a1, a0)
            mid = (a0 + a1) / 2
            lab = P((1 + IF_F) / 2 * fence(mid), mid)
            cell(key, pts, lab[0], lab[1] + 6, 17)
    pl = [P(0, 0)] + arc(lambda a: PL_F * fence(a), -45, 45)
    cell('plate', pl, P(PL_F * fence(0) * 0.55, 0)[0], P(PL_F * fence(0) * 0.55, 0)[1] + 4, 11)
    out.append(f'<polyline points="{poly(arc(fence, -45, 45))}" fill="none" stroke="#22303a" stroke-width="2.4" stroke-linejoin="round"/>')
    for d, deg in ((fence(-45), -45), (fence(45), 45)):
        x, y = P(d, deg)
        hx, hy = P(0, 0)
        out.append(f'<line x1="{hx:.1f}" y1="{hy:.1f}" x2="{x:.1f}" y2="{y:.1f}" stroke="#22303a" stroke-width="1.4"/>')
    for deg, kk in zip(ballparks.ANGLES, ballparks.KEYS):
        x, y = P(fence(deg) + 12, deg)
        anchor = 'middle' if deg == 0 else ('end' if deg < 0 else 'start')
        dist = park[kk] if park else ballparks.STANDARD[kk]
        out.append(f'<text x="{x:.1f}" y="{y + 3:.1f}" font-size="10" font-weight="700" fill="#6b7680" text-anchor="{anchor}">{dist}</text>')
    out.append('</svg>')
    script = (f'<script>(function(){{var w=document.getElementById("{uid}");if(!w)return;var c=w.querySelector(".zt");var d=c.textContent;'
              f'w.querySelectorAll(".zc").forEach(function(p){{function on(){{c.textContent=p.getAttribute("data-tip");c.classList.add("on");}}'
              f'p.addEventListener("mouseenter",on);p.addEventListener("click",function(e){{e.stopPropagation();on();}});'
              f'p.addEventListener("mouseleave",function(){{c.textContent=d;c.classList.remove("on");}});}});}})();</script>')
    return (f'<div id="{uid}">{"".join(out)}<div class="zt">Infield {Z["inf"] * 100:.0f}% &middot; outfield {(1 - Z["inf"]) * 100:.0f}%'
            f' &middot; tap a section for its plays</div>{script}</div>')


def _check():
    assert code('Fernandes,Alex singled to right field (0-2 KKF).') == ('Fernandes,Alex', '1B - rf - -')
    assert code('Klein,Rohne flied out to lf (1-2 SBS).')[1] == 'OUT FB - lf -'
    assert code('Smith,J flied out to cf to left center.')[1] == 'OUT FB lc cf -'
    assert code('Smith,J grounded into double play ss to 2b to 1b; X out.')[1].startswith('DP GB - ss')
    assert code('Smith,J struck out swinging.') is None
    assert code('Smith,J doubled down the lf line, RBI; Jones scored.')[1] == '2B - lfl - -'
    assert code('Smith,J reached on a fielding error by 3b.')[1] == 'ROE - - 3b -'
    assert code('Smith,J singled through the left side.')[1] == '1B GB ls - -'
    assert code('Smith,J fouled out to 1b.')[1] == 'OUT FB - 1b foul'
    a, d, r, _ = place('OUT GB - ss -', 'x')
    assert -18 < a < -8 and 125 < d < 155 and r == 'OUT'
    assert place('HR - lc - -', 'x')[1] > 400
