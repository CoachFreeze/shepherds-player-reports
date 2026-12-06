"""Approximate spray charts from box-score play-by-play (Dec 2026).

A scouted opponent's hitters have no tracked batted balls for most of their games, but every box score's play-by-play says where
each ball in play went: "singled through the left side", "flied out to cf to left center", "doubled down the rf line",
"grounded out to ss". This turns those words into a spot on the field, so a season report can show where each hitter hits the ball.

The spot is approximate: the direction comes from the zone or the fielder named, the distance from the result, the kind of batted
ball and the fielder (an infield grounder is drawn at that fielder's depth, a fly out at outfield depth, a double in the gap), with a
small fixed scatter so balls to the same zone don't sit on top of each other. Pages say so wherever these charts appear.

Sources, for team T and season Y:
  * T's own box scores (data/opponents/T.json 'usage' games, 'b': [[batter as written, code]] from scrapers/opponents.py), and
  * the box scores of programs in the app that played T (data/boxscores/<program>/Y.json, T's half innings), for games T's own
    site didn't give.
Only derived codes are stored (result, kind of ball, zone, fielder, depth word), never the play-by-play text.
"""
import hashlib
import html
import json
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


def place(c, seed=''):
    """'RES BB ZONE FLD DEPTH' -> (spray angle, distance ft, chart result, bb) or None."""
    res, bb, zone, fld, depth = (c.split() + ['-'] * 5)[:5]
    bb = None if bb == '-' else bb
    zone = None if zone == '-' else zone
    fld = None if fld == '-' else fld
    ja, jd = _jit(seed + c, 2)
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


def name_key(name):
    """'Contreras,Paul' / 'P. Contreras' / 'Paul Contreras' -> 'contreras:p' (as oppscout._bx_key)."""
    import oppscout
    n = (name or '').strip()
    if ',' in n:
        return oppscout._bx_key(n)
    parts = n.replace('.', '. ').split()
    if len(parts) > 1 and not parts[0].endswith('.') and len(parts[0]) > 1:
        return _norm(parts[-1]) + ':' + _norm(parts[0])[:1]
    return oppscout._bx_key(n)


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
    """{hitter key: [ball]} for a report's hitter rows (each with 'raw' name and 'key'); unmatched balls are dropped."""
    S = season_balls(team, year)
    idx = {}
    for x in hitters:
        k = name_key(x.get('raw') or x.get('name'))
        idx.setdefault(k, []).append(x)
        idx.setdefault('last:' + k.split(':')[0], []).append(x)
    out = {}
    for b in S['balls']:
        k = name_key(b['who'])
        hit = idx.get(k) or []
        if len(hit) != 1:
            hit = idx.get('last:' + k.split(':')[0]) or []
        if len(hit) == 1:
            out.setdefault(hit[0]['key'], []).append(b)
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


def chart_html(balls, park=None, width=380):
    pts = []
    for b in balls:
        p = place(b['c'], b['seed'])
        if not p:
            continue
        ang, dist, res, bb = p
        when = b['d'][5:].lstrip('0').replace('-0', '-').replace('-', '/')
        pts.append({'direction': ang, 'distance': dist, 'ev': None, 'la': None, 'type': '', 'res': res,
                    'tip': f"{describe(b['c'])}\n{when} vs {b['opp']}" if b.get('opp') else describe(b['c'])})
    if not pts:
        return '<div class="empty">No balls in play could be placed from the play-by-play.</div>'
    import savant_components as sc
    counts = {}
    for q in pts:
        k = {'FC': 'OUT', 'SAC': 'OUT'}.get(q['res'], q['res'])
        counts[k] = counts.get(k, 0) + 1
    tally = ' &middot; '.join(f'{n} {lab}' for lab, n in ((lab, counts.get(k, 0)) for k, lab in
                              (('1B', '1B'), ('2B', '2B'), ('3B', '3B'), ('HR', 'HR'), ('OUT', 'Out'), ('ERR', 'Error'))) if n)
    chart = sc.spray_chart_interactive_html(pts, svg_fn=lambda p: field_art.make_svg(p, width=width, park=park, result_mode=True))
    cap = (f'<div class="park-cap">Drawn on {html.escape(__import__("ballparks").caption(park))}</div>' if park else '')
    return f'{chart}{cap}<div class="tally">{tally}</div>'


def legend_html():
    return ''.join(f'<span class="lg"><i style="background:{c};{"border:1.3px solid #22303a;" if lab in field_art.HITS else ""}"></i>{lab}</span>'
                   for lab, c in field_art.RESULT_LEGEND)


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
