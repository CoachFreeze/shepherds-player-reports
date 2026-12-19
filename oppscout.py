"""Season scouting reports for upcoming opponents, built from each opponent's own published season stats and rosters
(data/opponents/<team>.json, kept current by scrapers/opponents.py).

For each opponent on a program's schedule: who is back from last season (confirmed from the new roster when the school has posted
it, otherwise estimated from class year), last season's lines with advanced stats measured against every game these opponents
played, team tendencies ranked among the program's opponents, the likely weekend rotation, new faces, and the head-to-head results
from the program's own box scores. Private to the program whose schedule lists the opponent."""
import datetime
import json
import os
import re
import threading

import store
from boxscores import W, WOBA_SCALE

DIR = os.path.join(store.BUILD_DIR, 'data', 'opponents')
SITES = os.path.join(store.BUILD_DIR, 'data', 'opponent_sites.json')

MIN_PA = 40          # a hitter needs this many PA to get tags and to count in the percentile pool
MIN_BF = 60          # a pitcher needs this many batters faced
SENIOR = re.compile(r'\b(sr|senior|gr|grad|graduate|5th|fifth|r-sr|rs-sr)\b', re.I)

_cache = {}
_LOAD_LOCK = threading.Lock()   # one thread reads the files; the others wait for its copy instead of each building their own


# ------------------------------------------------------------------ loading
def _mt(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0


def _files():
    return sorted(f for f in os.listdir(DIR) if f.endswith('.json')) if os.path.isdir(DIR) else []


def _load_all():
    """{team key: stored file} for every opponent we have, cached until a file changes.

    Every opponent file together is about 100 MB once read (Dec 2026), on a 512 MB server. So only one thread reads them, the old
    copy is let go before the new one is built, and threads that arrive meanwhile wait and use that one copy."""
    return _loaded()[0]


def _loaded():
    """(data, sites), cached together under one key so a reader never sees half of a reload."""
    sig = tuple((f, _mt(os.path.join(DIR, f))) for f in _files()) + (('sites', _mt(SITES)),)
    hit = _cache.get('all')
    if hit and hit[0] == sig:
        return hit[1], hit[2]
    with _LOAD_LOCK:
        hit = _cache.get('all')
        if hit and hit[0] == sig:               # another thread read them while this one waited
            return hit[1], hit[2]
        _cache.clear()                          # let the old copy go first (pages still using it keep it until they finish)
        hit = None
        out, seen = {}, {}
        for f in _files():
            try:
                with open(os.path.join(DIR, f), encoding='utf-8') as fh:
                    out[f[:-5]] = _share_strings(json.load(fh), seen)
            except (OSError, ValueError):
                continue
        seen = None
        try:
            with open(SITES) as fh:
                sites = {k: v for k, v in json.load(fh).items() if not k.startswith('_')}
        except (OSError, ValueError):
            sites = {}
        _cache['all'] = (sig, out, sites)
        return out, sites


def _sites():
    return _loaded()[1] or {}


def _share_strings(o, seen):
    """Replaces every repeated string in a just-read file with one shared copy, in place, and returns the file. The play-by-play
    codes repeat the same names, results and counts thousands of times, and json.load makes a new string for each, so sharing them
    halves what the opponent files take in memory (about 150 MB to 78 MB, Dec 2026). Strings never change, so nothing else does."""
    stack = [o]
    while stack:
        c = stack.pop()
        items = enumerate(c) if isinstance(c, list) else c.items()
        for k, v in items:
            if isinstance(v, str):
                c[k] = seen.setdefault(v, v)
            elif isinstance(v, (list, dict)):
                stack.append(v)
    return o


def _norm(s):
    return re.sub(r'[^a-z0-9]+', '', (s or '').lower())


_FILLER = re.compile(r'\b(the|university|univ|college|of|at)\b\.?')


def _loose(s):
    """A school name without filler words: 'University of San Diego', 'San Diego Univ.' -> 'sandiego'. 'San Diego State' stays apart."""
    return _norm(_FILLER.sub(' ', (s or '').lower()))


def team_for(name):
    """The opponent_sites key for a school name as anyone typed it (a schedule, a box score, an upload's Opponent column):
    one of its listed names, or the same name once filler words (University, College, of, the) are dropped."""
    n = _norm(name)
    if not n:
        return None
    for k, v in _sites().items():
        if n in {_norm(x) for x in v.get('names', []) + [v['label']]}:
            return k
    ln = _loose(name)
    if not ln:
        return None
    hit = {k for k, v in _sites().items() if ln in {_loose(x) for x in v.get('names', []) + [v['label']]}}
    return hit.pop() if len(hit) == 1 else None


# ------------------------------------------------------------------ names
def _first_last(name):
    """'Veal, Isaac' -> ('Isaac', 'Veal'); 'Isaac Veal' -> ('Isaac', 'Veal')."""
    name = re.sub(r'\s+', ' ', (name or '').strip())
    if ',' in name:
        last, _, first = name.partition(',')
        return first.strip(), last.strip()
    parts = name.split(' ')
    return (' '.join(parts[:-1]), parts[-1]) if len(parts) > 1 else ('', name)


def pretty(name):
    f, l = _first_last(name)
    return f'{f} {l}'.strip()


def _slug(link):
    m = re.search(r'/roster/(?:season/\d+/player/)?([^/]+)', link or '')
    return re.sub(r'-\d+$', '', m.group(1)) if m else ''


def _keys(name, link=''):
    f, l = _first_last(name)
    k = [_slug(link), _norm(f + l), _norm(l) + ':' + _norm(f)[:1]]
    return [x if x and x != ':' else None for x in k]          # kept in place: a missing bio link must not shift the others


class _Index:
    """Finds a roster player (or stat line) by bio link, full name, or last name + first initial when that is unique."""
    def __init__(self, items):
        self.by = {}
        for it in items:
            for i, k in enumerate(_keys(it.get('name'), it.get('link'))):
                if k:
                    self.by.setdefault((i, k), []).append(it)

    def get(self, name, link=''):
        for i, k in enumerate(_keys(name, link)):
            if not k:
                continue
            hit = self.by.get((i, k)) or []
            if len(hit) == 1:
                return hit[0]
        return None


# ------------------------------------------------------------------ numbers
def _outs(ip):
    if ip is None:
        return 0
    w, _, f = str(ip).partition('.')
    return int(w or 0) * 3 + int((f or '0')[:1])


def _n(r, k):
    v = r.get(k)
    return v if isinstance(v, (int, float)) else 0


def env(year):
    """League constants from every game these opponents played that season (their own totals and their opponents')."""
    t = {k: 0 for k in ('AB', 'H', '2B', '3B', 'HR', 'BB', 'HBP', 'SF', 'SH', 'SO', 'R', 'outs', 'ER', 'g')}
    for d in _load_all().values():
        S = (d.get('seasons') or {}).get(str(year))
        if not S:
            continue
        for side in ('team', 'opp'):
            b = ((S.get('totals') or {}).get('bat') or {}).get(side) or {}
            p = ((S.get('totals') or {}).get('pit') or {}).get(side) or {}
            for k in ('AB', 'H', '2B', '3B', 'HR', 'BB', 'HBP', 'SF', 'SH', 'SO', 'R'):
                t[k] += _n(b, k)
            t['outs'] += _outs(p.get('IP'))
            t['ER'] += _n(p, 'ER')
            t['g'] += _n(b, 'GP')
    if not t['AB'] or not t['outs']:
        return None
    pa = t['AB'] + t['BB'] + t['HBP'] + t['SF'] + t['SH']
    single = t['H'] - t['2B'] - t['3B'] - t['HR']
    woba = (W['BB'] * t['BB'] + W['HBP'] * t['HBP'] + W['1B'] * single + W['2B'] * t['2B'] + W['3B'] * t['3B'] + W['HR'] * t['HR']) / (t['AB'] + t['BB'] + t['SF'] + t['HBP'])
    ip = t['outs'] / 3
    era = 9 * t['ER'] / ip
    fip_core = (13 * t['HR'] + 3 * (t['BB'] + t['HBP']) - 2 * t['SO']) / ip
    return {'year': year, 'woba': woba, 'r_pa': t['R'] / pa, 'era': era, 'fip_const': era - fip_core, 'k_pct': t['SO'] / pa,
            'bb_pct': t['BB'] / pa, 'teams': sum(1 for d in _load_all().values() if str(year) in (d.get('seasons') or {})), 'games': t['g'] // 2}


def bat_line(r, E):
    ab, h, bb, hbp, sf, sh = (_n(r, k) for k in ('AB', 'H', 'BB', 'HBP', 'SF', 'SH'))
    d2, d3, hr, so = _n(r, '2B'), _n(r, '3B'), _n(r, 'HR'), _n(r, 'SO')
    pa = ab + bb + hbp + sf + sh
    single = h - d2 - d3 - hr
    tb = single + 2 * d2 + 3 * d3 + 4 * hr
    obp_d = ab + bb + hbp + sf
    x = {'G': _n(r, 'GP'), 'GS': _n(r, 'GS'), 'PA': pa, 'AB': ab, 'H': h, '2B': d2, '3B': d3, 'HR': hr, 'BB': bb, 'HBP': hbp, 'SO': so,
         'SB': _n(r, 'SB'), 'ATT': _n(r, 'ATT') or _n(r, 'SB'), 'SH': sh, 'RBI': _n(r, 'RBI'), 'R': _n(r, 'R'), 'GDP': _n(r, 'GDP')}
    x['AVG'] = h / ab if ab else None
    x['OBP'] = (h + bb + hbp) / obp_d if obp_d else None
    x['SLG'] = tb / ab if ab else None
    x['ISO'] = (x['SLG'] - x['AVG']) if ab else None
    x['K%'] = so / pa if pa else None
    x['BB%'] = bb / pa if pa else None
    x['SB_rate'] = x['ATT'] / (single + bb + hbp) if (single + bb + hbp) else 0
    wd = ab + bb + sf + hbp
    x['wOBA'] = (W['BB'] * bb + W['HBP'] * hbp + W['1B'] * single + W['2B'] * d2 + W['3B'] * d3 + W['HR'] * hr) / wd if wd else None
    x['wRC+'] = None
    if E and x['wOBA'] is not None and pa:
        x['wRC+'] = 100 * (((x['wOBA'] - E['woba']) / WOBA_SCALE + E['r_pa']) / E['r_pa'])
    return x


def pit_line(r, E):
    outs = _outs(r.get('IP'))
    ip = outs / 3
    h, bb, hbp, so, hr, er = (_n(r, k) for k in ('H', 'BB', 'HBP', 'SO', 'HR', 'ER'))
    bf = _n(r, 'AB') + bb + hbp + _n(r, 'SFA') + _n(r, 'SHA')
    x = {'APP': _n(r, 'APP'), 'GS': _n(r, 'GS'), 'W': _n(r, 'W'), 'L': _n(r, 'L'), 'SV': _n(r, 'SV'), 'outs': outs,
         'IPs': f'{outs // 3}.{outs % 3}', 'BF': bf, 'H': h, 'BB': bb, 'HBP': hbp, 'SO': so, 'HR': hr, 'ER': er, 'WP': _n(r, 'WP')}
    x['ERA'] = 9 * er / ip if ip else None
    x['WHIP'] = (h + bb) / ip if ip else None
    x['K%'] = so / bf if bf else None
    x['BB%'] = bb / bf if bf else None
    x['K-BB%'] = (x['K%'] - x['BB%']) if bf else None
    x['HR9'] = 9 * hr / ip if ip else None
    x['OAVG'] = h / _n(r, 'AB') if _n(r, 'AB') else None
    x['FIP'] = ((13 * hr + 3 * (bb + hbp) - 2 * so) / ip + E['fip_const']) if (ip and E) else None
    return x


# Small samples: before a rate is ranked for a tag, it is pulled toward the pool's average by this many PA (hitters) or batters faced
# (pitchers), roughly where each stat becomes half skill, half noise (published stabilization research; strikeout and walk rates
# settle fast, batting average on balls in play and home runs allowed very slowly). A 45-PA hitter's 30% K rate is mostly noise;
# a 200-PA hitter's is mostly him. The numbers shown on the page stay his real ones.
BALLAST_H = {'K%': 60, 'BB%': 120, 'ISO': 160}
BALLAST_P = {'K%': 70, 'BB%': 170, 'HR9': 1000, 'OAVG': 900}


def _mean(lines, k, n_key):
    vals = [(x[k], x[n_key]) for x in lines if x.get(k) is not None and x[n_key]]
    tot = sum(n for _, n in vals)
    return sum(v * n for v, n in vals) / tot if tot else None


def _shrink(lines, ballast, n_key):
    """Adds 'r<stat>' (the shrunk rate) to every line, toward the sample-weighted average of these lines."""
    for k, b in ballast.items():
        mean = _mean(lines, k, n_key)
        for x in lines:
            v, n = x.get(k), x[n_key] or 0
            x['r' + k] = None if v is None or mean is None else (v * n + mean * b) / (n + b)


def _pool(year):
    """Every qualified hitter's and pitcher's line among all our opponents that season, for percentiles (rates shrunk for sample
    size, see BALLAST_H)."""
    E = env(year)
    hs, ps = [], []
    for d in _load_all().values():
        S = (d.get('seasons') or {}).get(str(year))
        if not S:
            continue
        hs += [x for x in (bat_line(r, E) for r in S.get('bat') or []) if x['PA'] >= MIN_PA]
        ps += [x for x in (pit_line(r, E) for r in S.get('pit') or []) if x['BF'] >= MIN_BF]
    _shrink(hs, BALLAST_H, 'PA')
    _shrink(ps, BALLAST_P, 'BF')
    return hs, ps


def _shrunk(x, k, ballast, n_key, pool):
    """One player's rate shrunk toward the pool's average."""
    v, mean = x.get(k), _mean(pool, k, n_key)
    if v is None or mean is None:
        return v
    return (v * x[n_key] + mean * ballast[k]) / (x[n_key] + ballast[k])


def _pct(v, arr):
    """Share of the pool below v (0..1)."""
    arr = [a for a in arr if a is not None]
    if v is None or not arr:
        return None
    return sum(1 for a in arr if a < v) / len(arr)


def _hit_tags(x, pool):
    if x['PA'] < MIN_PA:
        return []
    t = []
    P = lambda k: _pct(_shrunk(x, k, BALLAST_H, 'PA', pool), [p['r' + k] for p in pool])
    if (P('ISO') or 0) >= .8 and x['HR'] >= 3:
        t.append(('Power', 'bad', f"{x['HR']} HR, .{round(x['ISO'] * 1000):03d} ISO"))
    if (P('BB%') or 0) >= .8:
        t.append(('Walks', 'bad', f"{100 * x['BB%']:.0f}% BB"))
    if (P('K%') or 1) <= .2:
        t.append(('Tough to K', 'bad', f"{100 * x['K%']:.0f}% K"))
    if (P('K%') or 0) >= .8:
        t.append(('Swing and miss', 'good', f"{100 * x['K%']:.0f}% K"))
    if x['ATT'] >= 8 or (x['ATT'] >= 5 and x['SB_rate'] >= .15):
        t.append(('Runs', 'bad', f"{x['SB']}-for-{x['ATT']} SB"))
    if x['SH'] >= 4:
        t.append(('Bunts', 'neutral', f"{x['SH']} sac bunts"))
    if x['HBP'] >= 8:
        t.append(('Crowds plate', 'neutral', f"{x['HBP']} HBP"))
    return t


def _pit_tags(x, pool):
    if x['BF'] < MIN_BF:
        return []
    t = []
    P = lambda k: _pct(_shrunk(x, k, BALLAST_P, 'BF', pool), [p['r' + k] for p in pool])
    if (P('K%') or 0) >= .8:
        t.append(('Strikeouts', 'bad', f"{100 * x['K%']:.0f}% K"))
    if (P('BB%') or 1) <= .2:
        t.append(('Strike thrower', 'bad', f"{100 * x['BB%']:.0f}% BB"))
    if (P('BB%') or 0) >= .8:
        t.append(('Wild', 'good', f"{100 * x['BB%']:.0f}% BB"))
    if (P('HR9') or 0) >= .8 and x['HR'] >= 3:
        t.append(('HR prone', 'good', f"{x['HR9']:.1f} HR/9"))
    if (P('OAVG') or 0) >= .8:
        t.append(('Hittable', 'good', f".{round(x['OAVG'] * 1000):03d} opp AVG"))
    if x['WP'] >= 8:
        t.append(('Wild pitches', 'good', f"{x['WP']} WP"))
    return t


# ------------------------------------------------------------------ team view
def _team_rates(S, E):
    T = S.get('totals') or {}
    b, ob = (T.get('bat') or {}).get('team') or {}, (T.get('bat') or {}).get('opp') or {}
    p = (T.get('pit') or {}).get('team') or {}
    f = (T.get('fld') or {}).get('team') or {}
    g = _n(b, 'GP') or len(S.get('games') or []) or 1
    B, O, P = bat_line(b, E), bat_line(ob, E), pit_line(p, E)
    sba, csb = _n(f, 'SBA'), _n(f, 'CSB')
    return {'g': g, 'rpg': _n(b, 'R') / g, 'rapg': _n(ob, 'R') / g, 'avg': B['AVG'], 'obp': B['OBP'], 'slg': B['SLG'], 'woba': B['wOBA'],
            'wrc': B['wRC+'], 'hr_g': B['HR'] / g, 'k_pct': B['K%'], 'bb_pct': B['BB%'], 'sb_att_g': B['ATT'] / g,
            'sb_pct': B['SB'] / B['ATT'] if B['ATT'] else None, 'sh_g': B['SH'] / g, 'hbp_g': B['HBP'] / g,
            'era': P['ERA'], 'fip': P['FIP'], 'pk_pct': P['K%'], 'pbb_pct': P['BB%'], 'hr9': P['HR9'], 'wp9': 27 * P['WP'] / P['outs'] if P['outs'] else None,
            'fld': f.get('FLD%'), 'e_g': _n(f, 'E') / g, 'cs_pct': csb / (sba + csb) if (sba + csb) else None, 'sba_g': sba / g,
            'pb': _n(f, 'PB')}


# label, key, higher is (better for them: +1 / worse for them: -1), format
METRICS = [('Runs per game', 'rpg', 1, 'f1'), ('Batting average', 'avg', 1, 'f3'), ('On-base', 'obp', 1, 'f3'), ('Slugging', 'slg', 1, 'f3'),
           ('wRC+', 'wrc', 1, 'i0'), ('Home runs per game', 'hr_g', 1, 'f2'), ('Hitter K%', 'k_pct', -1, 'pct'), ('Hitter BB%', 'bb_pct', 1, 'pct'),
           ('Steal attempts per game', 'sb_att_g', 0, 'f2'), ('Sac bunts per game', 'sh_g', 0, 'f2'), ('Hit by pitch per game', 'hbp_g', 0, 'f2'),
           ('Runs allowed per game', 'rapg', -1, 'f1'), ('ERA', 'era', -1, 'f2'), ('FIP', 'fip', -1, 'f2'), ('Pitcher K%', 'pk_pct', 1, 'pct'),
           ('Pitcher BB%', 'pbb_pct', -1, 'pct'), ('HR allowed per 9', 'hr9', -1, 'f2'), ('Wild pitches per 9', 'wp9', -1, 'f2'),
           ('Fielding %', 'fld', 1, 'f3'), ('Errors per game', 'e_g', -1, 'f2'), ('Catchers: caught-stealing %', 'cs_pct', 1, 'pct'),
           ('Steals allowed per game', 'sba_g', -1, 'f2')]


def _fmt(v, f):
    if v is None:
        return '–'
    if f == 'f3':
        return ('%.3f' % v).replace('0.', '.', 1)
    if f == 'pct':
        return '%.1f%%' % (100 * v)
    if f == 'i0':
        return '%.0f' % v
    return ('%.' + f[1] + 'f') % v


def _ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _where(pos, of):
    """Position by value, highest first -> 'highest', '3rd-highest', 'lowest', '2nd-lowest'."""
    if pos == 1:
        return 'highest'
    if pos == of:
        return 'lowest'
    if pos <= (of + 1) // 2:
        return f'{_ordinal(pos)}-highest'
    return f'{_ordinal(of - pos + 1)}-lowest'


def team_table(keys, year):
    """{team: {metric: {'v', 'txt', 'pos' (1 = highest value), 'of', 'where', 'good' (True / False / None), 'label'}}}
    for the opponents in `keys` that have that season. 'good' is from the opponent's point of view, None for style metrics."""
    E = env(year)
    D = _load_all()
    R = {k: _team_rates(D[k]['seasons'][str(year)], E) for k in keys if str(year) in (D.get(k, {}).get('seasons') or {})}
    out = {k: {} for k in R}
    for lab, m, sign, f in METRICS:
        vals = sorted([(R[k][m], k) for k in R if R[k][m] is not None], reverse=True)
        n = len(vals)
        top = max(2, round(n * .2))
        for i, (v, k) in enumerate(vals):
            pos = i + 1
            hi, lo = pos <= top, pos > n - top
            good = None
            if sign and (hi or lo):
                good = (hi and sign > 0) or (lo and sign < 0)
            out[k][m] = {'v': v, 'txt': _fmt(v, f), 'pos': pos, 'of': n, 'where': _where(pos, n), 'edge': hi or lo,
                         'good': good, 'label': lab, 'sign': sign}
    return out


# ------------------------------------------------------------------ team strength: expected record and schedule
def _spring_games(d, year):
    """(us, them, opponent) for every spring game with a score (fall games, July to December, never count)."""
    out = []
    for g in ((d.get('seasons') or {}).get(str(year)) or {}).get('games') or []:
        m = re.match(r'\s*(\d+)\s*-\s*(\d+)', str(g.get('score') or ''))
        dt = g.get('date') or ''
        if not m or (len(dt) >= 7 and int(dt[5:7]) >= 7):
            continue
        us, them = int(m.group(1)), int(m.group(2))
        if (g.get('res') == 'L') != (us < them):          # some sites list the winner's score first
            us, them = them, us
        out.append((us, them, g.get('opp')))
    return out


def _pythag(rs, ra, g):
    """Expected win share from runs scored and allowed (Pythagenpat: the exponent grows with the run environment)."""
    if not g or not (rs + ra):
        return None
    x = ((rs + ra) / g) ** .287
    return rs ** x / (rs ** x + ra ** x)


def strength(year):
    """{team: {'w', 'l', 'rs', 'ra', 'g', 'pyth', 'xw', 'xl', 'luck', 'sos', 'sos_g', 'sos_rank', 'of'}} for every opponent we hold.
    sos: the average expected win share of the opponents it played that we also hold (sos_g of its g games), so it covers only
    part of a schedule; sos_rank ranks it among the teams at its level with 8+ such games (1 = toughest)."""
    D = _load_all()
    key = ('strength', year, (_cache.get('all') or (None,))[0])
    if _cache.get('strength_key') == key:
        return _cache['strength']
    G = {k: _spring_games(d, year) for k, d in D.items()}
    out = {}
    for k, L in G.items():
        if not L:
            continue
        rs, ra = sum(a for a, _, _ in L), sum(b for _, b, _ in L)
        w, l = sum(a > b for a, b, _ in L), sum(a < b for a, b, _ in L)
        p = _pythag(rs, ra, len(L))
        out[k] = {'w': w, 'l': l, 'rs': rs, 'ra': ra, 'g': len(L), 'pyth': p}
        if p is not None:
            out[k].update(xw=round(p * (w + l)), xl=(w + l) - round(p * (w + l)), luck=w - p * (w + l))
    for k, L in G.items():
        if k not in out:
            continue
        opp = [out[t]['pyth'] for t in (team_for(o) for _, _, o in L) if t and t != k and out.get(t, {}).get('pyth') is not None]
        out[k]['sos'] = sum(opp) / len(opp) if opp else None
        out[k]['sos_g'] = len(opp)
    lv = lambda k: (_load_all().get(k) or {}).get('level') or ''
    for level in {lv(k) for k in out}:               # opponents' records only compare within a level (D1 with D1, D2 with D2)
        ranked = sorted((k for k in out if lv(k) == level and out[k].get('sos') is not None and out[k]['sos_g'] >= 8),
                        key=lambda k: -out[k]['sos'])
        for i, k in enumerate(ranked):
            out[k]['sos_rank'], out[k]['of'], out[k]['level'], out[k]['sos_where'] = i + 1, len(ranked), level, _ordinal(i + 1)
    _cache['strength_key'], _cache['strength'] = key, out
    return out


def _str_for(st, record):
    """The team's strength line with its expected record scaled to the record the school posts (its game list can hold an
    exhibition or a tie that the record leaves out)."""
    if not st or st.get('pyth') is None or not record or len(record) < 2:
        return st
    n = record[0] + record[1]
    return dict(st, xw=round(st['pyth'] * n), xl=n - round(st['pyth'] * n), luck=record[0] - st['pyth'] * n)


# ------------------------------------------------------------------ the program's own games against them
def _vs_us(program, team, year):
    """(games, {hitter key: line}, {pitcher key: line}) from the program's box scores of that season against this team."""
    try:
        import boxscores as bx
        S = bx.season(program, year) if bx.has(program) else None
    except Exception:
        S = None
    games, H, P = [], {}, {}
    for g in (S or {}).get('games', []):
        if team_for(g.get('opp')) != team:
            continue
        games.append({'date': g['date'], 'us': g['us'], 'them': g['them'], 'at': g.get('at'), 'gid': g.get('gid'),
                      'res': 'W' if g['us'] > g['them'] else ('L' if g['us'] < g['them'] else 'T')})
        for b in g['bat']['opp']:
            k = _bx_key(b['name'])
            x = H.setdefault(k, {k2: 0 for k2 in ('AB', 'H', 'HR', 'BB', 'SO', 'G')})
            x['G'] += 1
            for k2 in ('AB', 'H', 'HR', 'BB', 'SO'):
                x[k2] += b.get(k2, 0)
        for q in g['pit']['opp']:
            k = _bx_key(q['name'])
            x = P.setdefault(k, {k2: 0 for k2 in ('IP', 'H', 'ER', 'BB', 'SO', 'G', 'GS')})
            x['G'] += 1
            x['GS'] += q.get('gs', 0)
            for k2 in ('IP', 'H', 'ER', 'BB', 'SO'):
                x[k2] += q.get(k2, 0)
    return sorted(games, key=lambda x: x['date']), H, P


def vs_career(program, team, name, kind, year):
    """One player's line against the program over every spring of its box scores we hold (up to four back, plus the next),
    with the seasons it covers, or None. kind 'h' or 'p'. Games played this spring land here as their box scores come in."""
    tot, years = {}, []
    for y in range(year - 3, year + 2):
        _g, H, P = _vs_us(program, team, y)
        line = _vs_line(H if kind == 'h' else P, name)
        if not line:
            continue
        years.append(y)
        for k, v in line.items():
            tot[k] = tot.get(k, 0) + v
    return dict(tot, years=years) if years else None


def _bx_key(name):
    """Box scores spell names 'Walsh,Carter', 'A. Harrison' or 'HARRISON, A' -> 'harrison:a'."""
    n = (name or '').strip()
    if ',' in n:
        last, _, first = n.partition(',')
    else:
        parts = n.replace('.', '. ').split()
        first, last = (parts[0], ' '.join(parts[1:])) if len(parts) > 1 else ('', n)
    return _norm(last) + ':' + _norm(first)[:1]


def _vs_line(lines, name):
    f, l = _first_last(name)
    return lines.get(_norm(l) + ':' + _norm(f)[:1])


# ------------------------------------------------------------------ MLB draft: who signed and won't be back
DRAFT_DIR = os.path.join(store.BUILD_DIR, 'data', 'draft')
_SCHOOL_REWRITES = [(r'^(the)?university(of)?', ''), (r'^u(?=(nevada|southern|south|north|texas|mississippi|alabama))', ''), (r'(university|college)$', ''),
                    (r'^californiastateuniversity(at)?', 'calstate'), (r'^calst(ate)?(u)?', 'calstate'), (r'^csu(?=[a-z]{4})', 'calstate'),
                    (r'^california(?=(irvine|riverside|sandiego|santabarbara|davis|berkeley|losangeles))', 'uc'),
                    (r'stu$', 'state'), (r'^nevadalasvegas$', 'unlv'), (r'^calstatenorthridge$', 'csun'), (r'^losangeles$', 'ucla'),
                    (r'^calstatelongbeach$', 'longbeachstate')]


def _draft(year):
    path = os.path.join(DRAFT_DIR, f'{year}.json')
    key = (year, _mt(path))
    if _cache.get('draft_key') != key:
        try:
            with open(path, encoding='utf-8') as f:
                picks = json.load(f).get('picks') or []
        except (OSError, ValueError):
            picks = []
        _cache['draft_key'], _cache['draft'] = key, picks
    return _cache['draft']


def _school_key(name):
    """'University of California - Irvine' and 'UC Irvine' -> 'ucirvine'; 'U Nevada Las Vegas' -> 'unlv'; 'Cal St Fullerton' ->
    'calstatefullerton'. Exact keys only: 'San Diego' is never 'San Diego State'."""
    k = _norm(name)
    for pat, rep in _SCHOOL_REWRITES:
        k = re.sub(pat, rep, k)
    return k


def _school_is(school, team, d):
    """Whether MLB's spelling of a school is this opponent."""
    if team_for(school) == team:
        return True
    key = _school_key(school)
    return bool(key) and any(_school_key(o) == key for o in [d.get('label') or ''] + list((_sites().get(team) or {}).get('names') or []))


def _pname(name):
    """A player's name for matching across MLB and school spellings: suffixes (Jr., II) dropped."""
    f, l = _first_last(name)
    l = re.sub(r'\s+(jr|sr|ii|iii|iv|v)\.?$', '', l.strip(), flags=re.I)
    f = re.sub(r'\s+(jr|sr|ii|iii|iv|v)\.?$', '', f.strip(), flags=re.I)
    return _norm(f + l)


def drafted(team, year):
    """{normalized name: pick} for this opponent's players taken in the MLB draft after that spring."""
    d = _load_all().get(team) or {}
    out = {}
    for p in _draft(year):
        if _school_is(p.get('school'), team, d):
            for nm in {p.get('name'), p.get('alt')}:
                if nm:
                    out[_pname(nm)] = p
                    f, l = _first_last(re.sub(r'\s+(jr|sr|ii|iii|iv|v)\.?$', '', nm, flags=re.I))
                    if '-' in l:                                     # 'Gutierrez-Contreras' may be listed as 'Contreras' by his school
                        for part in l.split('-'):
                            out.setdefault(_norm(f + part), p)
    return out


def _draft_pick(picks, name):
    return picks.get(_pname(name))


# ------------------------------------------------------------------ transfers: last spring's player now on another school's roster
def _spring(today=None):
    today = today or datetime.date.today()
    return today.year + 1 if today.month >= 7 else today.year


def _hand(bt):
    """Throwing hand from 'L/L', 'R-R' or a bare 'L', or ''."""
    t = re.split(r'[/-]', (bt or '').upper().strip())
    return t[-1][:1] if t and t[-1][:1] in ('L', 'R') else ''


_CLS_RANK = [(r'\b(fr|freshman|1st)\b', 1), (r'\b(so|soph|sophomore|2nd)\b', 2), (r'\b(jr|junior|3rd)\b', 3),
             (r'\b(sr|senior|4th)\b', 4), (r'\b(gr|grad|graduate|5th|6th)\b', 5)]


def _cls_rank(cls):
    c = re.sub(r'^(r|rs)[-. ]+', '', (cls or '').lower().replace('.', ' ').strip())
    return next((n for pat, n in _CLS_RANK if re.search(pat, c)), None)


def _kind(pos):
    """'P' (pitcher only), 'X' (position player only), '' (two-way or not listed)."""
    t = set(re.split(r'[^A-Z0-9]+', (pos or '').upper())) - {''}
    if not t:
        return ''
    pit = {x for x in t if x in ('P', 'RHP', 'LHP', 'SP', 'RP')}
    return 'P' if pit == t else ('' if pit else 'X')


def _inches(ht):
    m = re.match(r"\s*(\d)\s*(?:'|-|ft|\s)\s*(\d{1,2})", str(ht or ''))
    return int(m.group(1)) * 12 + int(m.group(2)) if m else None


def _lbs(wt):
    m = re.match(r'\s*(\d{3})', str(wt or ''))
    return int(m.group(1)) if m else None


def _where_now():
    """{player name key: [entry]} from every roster we hold: each opponent's season rosters, the programs' uploaded rosters, their
    box-score rosters, and the players they track in the app (this spring's roster). Entry: {'sid', 'label', 'season', 'throws',
    'cls', 'kind', 'ht', 'wt', 'prev'} ('prev': the 'Previous School' the roster lists, when it does)."""
    D = _load_all()
    sig = (_cache.get('all') or (None,))[0]
    if _cache.get('where_sig') == sig and 'where' in _cache:
        return _cache['where']
    out = {}

    def add(name, sid, label, season, throws='', cls='', pos='', ht=None, wt=None, prev=''):
        if name and season:
            out.setdefault(_pname(name), []).append({'sid': sid, 'label': label, 'season': int(str(season)[:4]), 'throws': throws or '',
                                                     'cls': _cls_rank(cls), 'kind': _kind(pos), 'ht': _inches(ht), 'wt': _lbs(wt),
                                                     'prev': prev or ''})

    for k, d in D.items():
        for y, r in (d.get('rosters') or {}).items():
            for p in r.get('players') or []:
                add(p.get('name'), k, d.get('label') or k, y, _hand(p.get('bt')), p.get('cls'), p.get('pos'), p.get('ht'), p.get('wt'),
                    p.get('prev'))

    def sid_of(program):
        lab = store.program_label(program)
        return (team_for(lab) or 'prog:' + program), lab
    try:
        import roster as roster_mod
        for prog, r in roster_mod.all_rosters().items():
            sid, lab = sid_of(prog)
            for p in r.get('players') or []:
                add(p.get('name'), sid, lab, r.get('season') or _spring(), _hand(p.get('throws') or p.get('bt')),
                    p.get('class_year') or p.get('cls'), p.get('pos_raw') or p.get('pos'), p.get('ht'), p.get('wt'))
    except Exception:
        pass
    box = os.path.join(store.BUILD_DIR, 'data', 'boxscores')
    for prog in (os.listdir(box) if os.path.isdir(box) else []):
        try:
            with open(os.path.join(box, prog, 'roster.json'), encoding='utf-8') as f:
                R = json.load(f)
        except (OSError, ValueError):
            continue
        sid, lab = sid_of(prog)
        for v in R.values():
            for y, line in (v.get('years') or {}).items():
                line = line or {}
                add(v.get('name'), sid, lab, y, _hand(line.get('bt')), line.get('cls'), line.get('pos'), line.get('ht'), line.get('wt'))
    spring = _spring()
    try:
        for v in store.list_players().values():
            if not v.get('program') or (v.get('grad_year') and int(v['grad_year']) < spring):
                continue
            sid, lab = sid_of(v['program'])
            ro = v.get('roster') or {}
            pos = ro.get('pos_raw') or '/'.join(x.get('position') or '' for x in (v.get('roles') or {}).values() if isinstance(x, dict))
            add(v.get('name'), sid, lab, spring, _hand(ro.get('throws')), ro.get('class_year'), pos,
                f"{int(v['height_in']) // 12}-{int(v['height_in']) % 12}" if v.get('height_in') else None, v.get('weight_lbs'))
    except Exception:
        pass
    _cache['where'], _cache['where_sig'] = out, sig
    return out


def _same_man(old, new):
    """Nothing on the two roster lines says they are different players (when both sides list it): throwing hand, a class that
    doesn't go backward, pitcher vs position player, and size."""
    if old.get('throws') and new.get('throws') and old['throws'] != new['throws']:
        return False
    if old.get('cls') and new.get('cls') and new['cls'] < old['cls']:
        return False
    if old.get('kind') and new.get('kind') and old['kind'] != new['kind']:
        return False
    if old.get('ht') and new.get('ht') and abs(old['ht'] - new['ht']) > 2:
        return False
    if old.get('wt') and new.get('wt') and abs(old['wt'] - new['wt']) > 30:
        return False
    return True


def _prev_says(prev, team):
    """What a roster's 'Previous School' text says about coming from this opponent: True (it names it), False (it names only other
    schools we know, so this is a namesake), None (empty, or schools we can't place, like a junior college or a high school)."""
    parts = [x.strip() for x in re.split(r'\s*(?:/|;|,|&|\band\b)\s*', prev or '') if x.strip()]
    if not parts:
        return None
    d = _load_all().get(team) or {}
    if any(_school_is(x, team, d) for x in parts):
        return True
    return False if any(team_for(x) for x in parts) else None


def transferred(team, year, name, old=None):
    """{'to': label, 'sid', 'season', 'how'} when last spring's player turns up on another school's later roster and not on his own
    school's. 'how' is 'prev' when that roster's Previous School column names this team (proof enough), else 'name': his name is on
    exactly one other school's later roster, that school didn't already list him while he played here, and nothing on the two roster
    lines disagrees. None otherwise (two schools listing the name, or any doubt)."""
    W = _where_now().get(_pname(name)) or []
    later = [w for w in W if w['season'] > year]
    if not later or any(w['sid'] == team for w in later):
        return None
    said = [w for w in later if _prev_says(w.get('prev'), team)]
    if said:
        new = min(said, key=lambda w: w['season'])
        return {'to': new['label'], 'sid': new['sid'], 'season': new['season'], 'how': 'prev'}
    later = [w for w in later if _prev_says(w.get('prev'), team) is not False]
    if not later:
        return None
    to = {w['sid'] for w in later}
    if len(to) != 1:
        return None
    sid = next(iter(to))
    if any(w['sid'] == sid and w['season'] <= year for w in W):         # a namesake who was already there
        return None
    mine = [w for w in W if w['sid'] == team and w['season'] <= year]
    old = dict(old or {}, **(max(mine, key=lambda w: w['season']) if mine else {}))
    new = min((w for w in later), key=lambda w: w['season'])
    if not _same_man(old, new):
        return None
    return {'to': new['label'], 'sid': sid, 'season': new['season'], 'how': 'name'}


# ------------------------------------------------------------------ recent form, from the scraper's daily snapshots
# The columns of the scraper's daily snapshots (scrapers/opponents.snapshot). Kept here: the web app doesn't install the scrapers'
# packages (BeautifulSoup, lxml), so nothing a page runs may import from scrapers/.
SNAP_BAT = ('GP', 'AB', 'H', '2B', '3B', 'HR', 'BB', 'HBP', 'SF', 'SH', 'SO', 'SB', 'ATT', 'R', 'RBI')
SNAP_PIT = ('APP', 'GS', 'outs', 'H', 'R', 'ER', 'BB', 'HBP', 'SO', 'HR', 'AB', 'SFA', 'SHA', 'WP')
TREND_DAYS = 14
TREND_MIN_PA, TREND_MIN_BF = 12, 12
HOT_OPS = .150                           # how far off his season OPS a hitter's recent OPS must be to be called hot or cold
HOT_ERA2, COLD_ERA2, MIN_OUTS2 = 2.0, 7.0, 3   # a pitcher's last two outings: combined ERA 2.00 or better is hot, 7.00 or worse cold
IDLE_DAYS = 14                           # a pitcher who hasn't appeared in this many days (while his team is playing) is flagged


def trend(d, year, days=TREND_DAYS):
    """Each player's line since about `days` ago: {'since', 'until', 'days', 'games', 'record', 'bat': {name: row}, 'pit': {name: row}},
    rows in the stats page's shape (so bat_line/pit_line read them). None until there are two snapshots at least 4 days apart."""
    L = (d.get('snaps') or {}).get(str(year)) or []
    if len(L) < 2:
        return None
    new = L[-1]
    want = (datetime.date.fromisoformat(new['d']) - datetime.timedelta(days=days)).isoformat()
    base = next((s_ for s_ in reversed(L[:-1]) if s_['d'] <= want), L[0])
    if (datetime.date.fromisoformat(new['d']) - datetime.date.fromisoformat(base['d'])).days < 4 or new['g'] <= base['g']:
        return None

    def diff(a, b, cols):
        out = {}
        for name, v in a.items():
            w = b.get(name) or [0] * len(cols)
            r = dict(zip(cols, [x - y for x, y in zip(v, w)]))
            if 'outs' in r:
                r['IP'] = f"{r['outs'] // 3}.{r['outs'] % 3}"
            out[name] = r
        return out
    S = (d.get('seasons') or {}).get(str(year)) or {}
    n = new['g'] - base['g']
    games = sorted(S.get('games') or [], key=lambda g: g.get('date') or '')[-n:] if n > 0 else []
    return {'since': base['d'], 'until': new['d'], 'days': (datetime.date.fromisoformat(new['d']) - datetime.date.fromisoformat(base['d'])).days,
            'games': new['g'] - base['g'], 'record': [sum(g.get('res') == 'W' for g in games), sum(g.get('res') == 'L' for g in games)],
            'bat': diff(new['b'], base['b'], SNAP_BAT), 'pit': diff(new['p'], base['p'], SNAP_PIT)}


def _ops(x):
    return (x['OBP'] or 0) + (x['SLG'] or 0) if x.get('OBP') is not None else None


def _form_hit(season, rec):
    """'hot', 'cold' or '' for a hitter's recent line against his season line."""
    if rec['PA'] < TREND_MIN_PA or _ops(rec) is None or _ops(season) is None:
        return ''
    dlt = _ops(rec) - _ops(season)
    return 'hot' if dlt >= HOT_OPS else ('cold' if dlt <= -HOT_OPS else '')


def outings(d, year):
    """{pitcher name: [(snapshot date, line)]}: each day his appearances went up between two daily snapshots, with what he did
    (SNAP_PIT columns plus 'IP'), and (first, last) snapshot dates. A day can hold two outings (a doubleheader); 'APP' says so."""
    L = (d.get('snaps') or {}).get(str(year)) or []
    out = {}
    for a, b in zip(L, L[1:]):
        for name, v in (b.get('p') or {}).items():
            w = (a.get('p') or {}).get(name) or [0] * len(SNAP_PIT)
            r = dict(zip(SNAP_PIT, [x - y for x, y in zip(v, w)]))
            if r.get('APP', 0) > 0:
                r['IP'] = f"{r['outs'] // 3}.{r['outs'] % 3}"
                out.setdefault(name, []).append((b['d'], r))
    return out, ((L[0]['d'], L[-1]['d']) if L else (None, None))


def last_two(lines):
    """His last two outings combined: {'n', 'outs', 'ER', 'ERA', 'IPs', 'from'}, or None if fewer than two are on file."""
    n = outs = er = 0
    since = None
    for day, r in reversed(lines or []):
        n, outs, er, since = n + r['APP'], outs + r['outs'], er + r['ER'], day
        if n >= 2:
            break
    if n < 2:
        return None
    return {'n': n, 'outs': outs, 'ER': er, 'ERA': er * 27 / outs if outs else None, 'IPs': f'{outs // 3}.{outs % 3}', 'from': since}


def _form_pit(l2):
    """'hot' or 'cold' from his last two outings (combined ERA 2.00 or better / 7.00 or worse over at least one inning), or ''."""
    if not l2 or l2['outs'] < MIN_OUTS2:
        return ''
    return 'hot' if l2['ERA'] <= HOT_ERA2 else ('cold' if l2['ERA'] >= COLD_ERA2 else '')


def _days(a, b):
    return (datetime.date.fromisoformat(b) - datetime.date.fromisoformat(a)).days


# ------------------------------------------------------------------ pitcher usage, from the opponent's own box scores
SERIES_GAP = 3        # games against the same team within this many days of each other are one series
TIRED_1, TIRED_3 = 30, 50   # pitches the day before, or over the last three days, that make a reliever doubtful


def _series(games):
    """Each game with 'series' (index of its series), 'gn' (game number in it, 1-4+) and 'slot': 'Weekend' (a series that starts
    Friday to Sunday, or any of 3+ games), 'Midweek' (Monday to Thursday) or 'Single' (a lone weekend game)."""
    out, run, n = [], [], 0

    def flush():
        if not run:
            return
        wk = datetime.date.fromisoformat(run[0]['d']).weekday()
        slot = 'Midweek' if wk <= 3 and len(run) <= 2 else ('Weekend' if len(run) >= 2 else 'Single')
        for i, g in enumerate(run):
            out.append(dict(g, series=n, gn=i + 1, slot=slot))
    for g in games:
        if run and (_norm(g['opp']) != _norm(run[-1]['opp']) or _days(run[-1]['d'], g['d']) > SERIES_GAP):
            flush()
            run = []
            n += 1
        run.append(g)
    flush()
    return out


# One-line plan for each scouting tag on the printable sheet: hitters' tags read as how to pitch to him, pitchers' as how to hit him.
ATTACK_H = {'Power': 'Keep it down; don’t give in when ahead', 'Tough to K': 'Puts it in play: get ahead, let the defense work',
            'Walks': 'Patient: attack the zone early', 'Runs': 'Hold him close, quick to the plate',
            'Swing and miss': 'Expand with two strikes', 'Bunts': 'Bunt threat: corners in', 'Crowds plate': 'Crowds the plate: pitch inside'}
ATTACK_P = {'Strike thrower': 'In the zone: be ready early', 'Strikeouts': 'Misses bats: shorten up with two strikes',
            'Wild': 'Make him throw strikes', 'Wild pitches': 'Balls in the dirt: be ready to run',
            'HR prone': 'Mistakes up: look to drive', 'Hittable': 'Hittable: be aggressive'}


def attack(x, pitcher=False):
    """The sheet's plan lines for one player, from his tags."""
    M = ATTACK_P if pitcher else ATTACK_H
    return [M[lab] for lab, _, _ in x.get('tags') or [] if lab in M]


OPENER_OUTS = 9        # a start shorter than three innings on average reads as an opener or bullpen game
RECENT_DAYS = 28       # "lately": the last four weeks of their season


def pitcher_usage(d, year, pitchers, today=None):
    """How the staff was used, from that season's box scores (spring only):
      'last_wk': the starters of their latest weekend series, in game order (the best guess at the next one);
      'starters': everyone with 2+ starts: starts by game of the weekend, starts lately, innings and pitches per start, usual rest
                  between outings, last start, and whether he reads as an opener;
      'pen': relievers: appearances (and lately), saves, innings and pitches per outing, back-to-back days, usual days between
             outings, last outing; in season (last game within 10 days) also pitches in the last one and three days, and 'tired'.
    None with fewer than five box scores."""
    games = (d.get('usage') or {}).get(str(year)) or []
    games = [g for g in games if g.get('p') and int(g['d'][5:7]) < 7]          # spring only
    if len(games) < 5:
        return None
    today = today or datetime.date.today()
    G = _series(games)
    info = {}
    for x in pitchers:
        f, l = _first_last(x['raw'])
        info[_norm(l) + ':' + _norm(f)[:1]] = x
    apps, names = {}, {}
    for g in G:
        for i, (nm, outs, np_, er, bf, dec) in enumerate(g['p']):
            k = _bx_key(nm)
            names.setdefault(k, nm)
            apps.setdefault(k, []).append({'d': g['d'], 'slot': g['slot'], 'gn': g['gn'], 'gs': i == 0, 'outs': outs,
                                           'np': np_, 'er': er, 'sv': dec == 'S'})
    who = lambda k: info.get(k) or {}
    disp = lambda k: who(k).get('name') or pretty(names[k])
    last = games[-1]['d']
    recent = (datetime.date.fromisoformat(last) - datetime.timedelta(days=RECENT_DAYS)).isoformat()
    cut30 = (datetime.date.fromisoformat(last) - datetime.timedelta(days=30)).isoformat()
    live = _days(last, today.isoformat()) <= 10

    def gaps(A):
        days = sorted({a['d'] for a in A})
        return [_days(a, b) for a, b in zip(days, days[1:])]

    def med(v):
        v = sorted(v)
        return v[len(v) // 2] if v else None

    def avg(v):
        return sum(v) / len(v) if v else None

    starters = []
    for k, A in apps.items():
        S = [a for a in A if a['gs']]
        if len(S) < 2:
            continue
        nps = [a['np'] for a in S if a['np']]
        wk = [a['gn'] for a in S if a['slot'] == 'Weekend']
        by = {}
        for n in wk:
            by[min(n, 4)] = by.get(min(n, 4), 0) + 1
        rest = [_days(p['d'], a['d']) for a in S for p in [max((b for b in A if b['d'] < a['d']), key=lambda b: b['d'], default=None)] if p]
        ip = avg([a['outs'] for a in S])
        starters.append({'name': disp(k), 'status': who(k).get('status'), 'throws': who(k).get('throws'), 'starts': len(S),
                         'lately': sum(1 for a in S if a['d'] >= recent), 'by_game': by, 'mid': sum(1 for a in S if a['slot'] == 'Midweek'),
                         'usual': med(wk), 'ip': ip / 3 if ip is not None else None, 'np': avg(nps), 'np_max': max(nps) if nps else None,
                         'which': ' · '.join([f"G{n}{'+' if n == 4 else ''} ×{by[n]}" for n in sorted(by)]
                                                  + ([f"Midweek ×{sum(1 for a in S if a['slot'] == 'Midweek')}"] if any(a['slot'] == 'Midweek' for a in S) else [])),
                         'rest': med(rest), 'last': S[-1]['d'], 'relief': len(A) - len(S), 'opener': ip is not None and ip < OPENER_OUTS})
    starters.sort(key=lambda r: (r['opener'], -r['lately'], r['usual'] or 9, -r['starts']))
    lw = [g for g in G if g['slot'] == 'Weekend']
    last_wk = None
    if lw:
        sid = lw[-1]['series']
        sg = [g for g in G if g['series'] == sid]
        last_wk = {'opp': sg[0]['opp'], 'first': sg[0]['d'], 'last': sg[-1]['d'],
                   'order': [{'gn': g['gn'], 'name': disp(_bx_key(g['p'][0][0])), 'outs': g['p'][0][1], 'np': g['p'][0][2],
                              'short': g['p'][0][1] < OPENER_OUTS} for g in sg]}
    pen, pen_keys = [], []
    for k, A in apps.items():
        rel = [a for a in A if not a['gs']]
        if len(rel) < 3 or len(rel) < len(A) / 2:
            continue
        nps = [a['np'] for a in rel if a['np']]
        g_ = gaps(A)
        row = {'name': disp(k), 'status': who(k).get('status'), 'throws': who(k).get('throws'), 'apps': len(rel),
               'apps30': sum(1 for a in rel if a['d'] >= cut30), 'sv': sum(a['sv'] for a in rel),
               'ip': sum(a['outs'] for a in rel) / 3 / len(rel), 'np': avg(nps), 'np_max': max(nps) if nps else None,
               'b2b': sum(1 for x in g_ if x == 1), 'gap': med(g_), 'last': A[-1]['d'], 'starts': len(A) - len(rel)}
        if live:
            p1 = sum(a['np'] for a in A if _days(a['d'], last) == 0)
            p3 = sum(a['np'] for a in A if 0 <= _days(a['d'], last) <= 2)
            row.update(p1=p1, p3=p3, tired=p1 >= TIRED_1 or p3 >= TIRED_3)
        pen.append(row)
        pen_keys.append(k)
    if not any(a['sv'] for A in apps.values() for a in A):     # newer box scores don't mark saves: use the season's
        for r, k in zip(pen, pen_keys):
            r['sv'] = who(k).get('SV') or 0
    pen.sort(key=lambda r: (-r['apps30'], -r['sv'], -r['apps']))
    has_np = any(a['np'] for A in apps.values() for a in A)
    return {'year': year, 'games': len(games), 'first': games[0]['d'], 'last': last, 'live': live, 'last_wk': last_wk,
            'starters': starters[:7], 'pen': pen[:8], 'has_np': has_np, 'recent_days': RECENT_DAYS}


# ------------------------------------------------------------------ times through the order, from the program's own games
_AB_NOT = {'BB', 'IBB', 'HBP', 'SF', 'SH', 'CI'}
_TB = {'1B': 1, '2B': 2, '3B': 3, 'HR': 4}


def _tto_add(c, res):
    c['PA'] += 1
    if res not in _AB_NOT:
        c['AB'] += 1
    if res in _TB:
        c['H'] += 1
        c['TB'] += _TB[res]
    if res in ('BB', 'IBB', 'HBP'):
        c['OB'] += 1
    if res == 'SF':
        c['SF'] += 1
    if res == 'K':
        c['K'] += 1


def _tto_line(c):
    if not c['PA']:
        return None
    obp_d = c['AB'] + c['OB'] + c['SF']
    obp = (c['H'] + c['OB']) / obp_d if obp_d else None
    slg = c['TB'] / c['AB'] if c['AB'] else None
    return {'PA': c['PA'], 'OPS': (obp or 0) + (slg or 0) if obp is not None else None, 'K%': c['K'] / c['PA']}


def times_through(program, team, years):
    """How this opponent's pitchers did the 1st, 2nd and 3rd+ time they faced the same hitter in a game, from the program's own
    play-by-play of its games against them: ({pitcher key: [line, line, line]}, [team line x3], games). Line: {'PA', 'OPS', 'K%'}."""
    try:
        import boxscores as bx
        if not bx.has(program):
            return {}, [None] * 3, 0
    except Exception:
        return {}, [None] * 3, 0
    z = lambda: {'PA': 0, 'AB': 0, 'H': 0, 'TB': 0, 'OB': 0, 'SF': 0, 'K': 0}
    arms, tot, games = {}, [z(), z(), z()], 0
    for y in years:
        S = bx.season(program, y) or {}
        for g in S.get('games', []):
            if team_for(g.get('opp')) != team:
                continue
            P = bx.plays(program, y, g['gid']) or []
            games += 1
            seen = {}
            for p in P:
                if p.get('kind') != 'pa' or p.get('bat') != 'us' or not p.get('res') or (p.get('pitcher') or 'Team') == 'Team':
                    continue
                k = (p['pitcher'], p.get('batter'))
                i = min(seen.get(k, 0), 2)
                seen[k] = seen.get(k, 0) + 1
                c = arms.setdefault(_bx_key(p['pitcher']), [z(), z(), z()])
                _tto_add(c[i], p['res'])
                _tto_add(tot[i], p['res'])
    return {k: [_tto_line(c) for c in v] for k, v in arms.items()}, [_tto_line(c) for c in tot], games


# ------------------------------------------------------------------ one opponent's report
def _status_mode(d, ly):
    """('confirmed', new roster) when the school has posted next season's roster with players, else ('estimated', None)."""
    nr = (d.get('rosters') or {}).get(str(ly + 1))
    if nr and nr.get('players'):
        return 'confirmed', nr
    return 'estimated', None


def _last_year(d):
    ys = sorted(int(y) for y in (d.get('seasons') or {}))
    return ys[-1] if ys else None


def report(program, team, today=None):
    d = _load_all().get(team)
    if not d:
        return None
    today = today or datetime.date.today()
    ly = _last_year(d)
    if not ly:
        return None
    S = d['seasons'][str(ly)]
    prev = (d.get('seasons') or {}).get(str(ly - 1))
    E, Ep = env(ly), env(ly - 1)
    hpool, ppool = _pool(ly)
    mode, new_roster = _status_mode(d, ly)
    old_roster = (d.get('rosters') or {}).get(str(ly)) or {'players': []}
    NI, OI = _Index((new_roster or {}).get('players') or []), _Index(old_roster['players'])
    photo_idx = [_Index(v.get('players') or []) for y, v in sorted((d.get('rosters') or {}).items(), reverse=True)]

    def photo(name, link=''):
        """Address of his newest roster headshot on the school's own site (shown from there, never stored), or ''."""
        for ix in photo_idx:
            p = ix.get(name, link)
            if p and p.get('photo'):
                return d['site'] + p['photo'] + ('' if p['photo'].startswith('/imgproxy/') else '?width=160&quality=80')
        return ''
    vs_games, vs_h, vs_p = _vs_us(program, team, ly)

    def status(name, link):
        """(status, roster line, '2027 Grad' from that roster's class and season)."""
        import classyear
        o = OI.get(name, link)
        if mode == 'confirmed':
            n = NI.get(name, link)
            ro, ys = (n, ly + 1) if n else (o, ly)
            return ('back' if n else 'gone'), ro, classyear.grad_label((ro or {}).get('cls'), ys)
        cls = (o or {}).get('cls') or ''
        return ('likely gone' if SENIOR.search(cls.replace('.', ' ')) else 'likely back'), o, classyear.grad_label(cls, ly)

    picks = drafted(team, ly)
    try:
        import scoutstatus
        calls = scoutstatus.for_team(program, team, ly)
    except Exception:
        calls = {}

    def why(name, st, ro, dp, mv):
        """The coach's call, if any, then a plain reason for a departure (signed draftees and transfers carry their own lines)."""
        c = calls.get(_pname(name))
        if c:
            when = c.get('at', '')[5:].replace('-', '/').lstrip('0')
            return {'k': 'coach', 't': ('Marked gone' if c['st'] == 'gone' else 'Marked back') + (f" by {c['by']}" if c.get('by') else '')
                    + (f', {when}' if when else '') + (f": {c['note']}" if c.get('note') else '')}
        if st not in ('gone', 'likely gone') or (dp and dp.get('signed')) or mv:
            return None
        rk = _cls_rank((ro or {}).get('cls'))
        if st == 'gone':
            return {'k': 'off', 't': 'Eligibility used up' if rk == 5 else (f'Senior, not on the {ly + 1} roster' if rk == 4 else f'Not on the {ly + 1} roster')}
        return {'k': 'class', 't': 'Grad student: eligibility likely used up' if rk == 5 else 'Senior: likely out of eligibility'}

    def call(name, st):
        c = calls.get(_pname(name))
        return c['st'] if c else st

    def draft_status(name, st, ro=None):
        """A drafted player who signed is gone whatever the roster says; one who didn't sign keeps his status. A player now on
        another school's roster (and not this one's) is gone too, as a transfer."""
        p = _draft_pick(picks, name)
        if p and p.get('signed') and st != 'gone':
            st = 'gone'
        mv = None
        if st != 'back' and not (p and p.get('signed')):
            mv = transferred(team, ly, name, {'throws': _hand((ro or {}).get('bt')), 'cls': _cls_rank((ro or {}).get('cls')),
                                              'kind': _kind((ro or {}).get('pos')), 'ht': _inches((ro or {}).get('ht')),
                                              'wt': _lbs((ro or {}).get('wt'))})
            if mv:
                mv['ours'] = mv['sid'] == team_for(store.program_label(program)) or mv['sid'] == 'prog:' + program
                st = 'gone'
        moved[name] = mv
        return st, p
    moved = {}

    def prev_line(name, link, kind):
        if not prev:
            return None
        r = _Index(prev.get(kind) or []).get(name, link)
        if not r:
            return None
        return bat_line(r, Ep) if kind == 'bat' else pit_line(r, Ep)

    hitters, pitchers = [], []
    for r in S.get('bat') or []:
        x = bat_line(r, E)
        if not x['PA']:
            continue
        st, ro, grad = status(r['name'], r.get('link'))
        st, dp = draft_status(r['name'], st, ro)
        x.update(why=why(r['name'], st, ro, dp, moved.get(r['name'])), key=_pname(r['name']))
        st = call(r['name'], st)
        x.update(moved=moved.get(r['name']), photo=photo(r['name'], r.get('link')), name=pretty(r['name']), num=(ro or {}).get('num') or r.get('num') or '', pos=(ro or {}).get('pos') or '',
                 cls=grad, bt=(ro or {}).get('bt') or '', status=st, draft=dp, tags=_hit_tags(x, hpool),
                 prev=prev_line(r['name'], r.get('link'), 'bat'), vs=_vs_line(vs_h, r['name']), raw=r['name'])
        hitters.append(x)
    for r in S.get('pit') or []:
        x = pit_line(r, E)
        if not x['outs'] and not x['BF']:
            continue
        st, ro, grad = status(r['name'], r.get('link'))
        st, dp = draft_status(r['name'], st, ro)
        x.update(why=why(r['name'], st, ro, dp, moved.get(r['name'])), key=_pname(r['name']))
        st = call(r['name'], st)
        bt = (ro or {}).get('bt') or ''
        x.update(photo=photo(r['name'], r.get('link')), name=pretty(r['name']), num=(ro or {}).get('num') or r.get('num') or '', pos=(ro or {}).get('pos') or '',
                 cls=grad, bt=bt, throws=_throws(bt, (ro or {}).get('pos')), status=st, draft=dp, moved=moved.get(r['name']), tags=_pit_tags(x, ppool),
                 prev=prev_line(r['name'], r.get('link'), 'pit'), vs=_vs_line(vs_p, r['name']), raw=r['name'])
        x['role'] = 'Starter' if x['GS'] >= max(3, x['APP'] * .5) else ('Swing' if x['GS'] >= 2 else 'Reliever')
        pitchers.append(x)
    TR = trend(d, ly)
    if TR:
        for x in hitters:
            rr = TR['bat'].get(x['raw'])
            x['rec'] = bat_line(rr, E) if rr else None
            x['form'] = _form_hit(x, x['rec']) if x['rec'] else ''
        for x in pitchers:
            rr = TR['pit'].get(x['raw'])
            x['rec'] = pit_line(rr, E) if rr else None
        TR['hot_h'] = sorted([x for x in hitters if x.get('rec') and x['rec']['PA'] >= TREND_MIN_PA], key=lambda x: -(_ops(x['rec']) or 0))[:5]
        TR['cold_h'] = sorted([x for x in hitters if x.get('rec') and x['rec']['PA'] >= TREND_MIN_PA and x['PA'] >= 40], key=lambda x: (_ops(x['rec']) or 0) - (_ops(x) or 0))[:3]
        TR['arms'] = sorted([x for x in pitchers if x.get('rec') and x['rec']['outs']], key=lambda x: -x['rec']['outs'])[:6]
    OUT, (snap0, snap1) = outings(d, ly)
    live = bool(snap1) and _days(snap1, today.isoformat()) <= 10        # still in season: the stats were re-read in the last 10 days
    for x in pitchers:
        L = OUT.get(x['raw']) or []
        x['last2'] = last_two(L)
        x['form'] = _form_pit(x['last2'])
        x['idle'] = None
        if live and x['APP']:
            last = L[-1][0] if L else snap0
            gap = _days(last, snap1)
            if gap >= IDLE_DAYS:
                x['idle'] = {'days': gap, 'plus': not L}           # plus: no outing on file at all, so at least this long
    hitters.sort(key=lambda x: -x['PA'])
    pitchers.sort(key=lambda x: -x['outs'])

    back = lambda x: x['status'] in ('back', 'likely back')
    pa_tot, ip_tot = sum(x['PA'] for x in hitters), sum(x['outs'] for x in pitchers)
    ret = {'pa': sum(x['PA'] for x in hitters if back(x)) / pa_tot if pa_tot else None,
           'ip': sum(x['outs'] for x in pitchers if back(x)) / ip_tot if ip_tot else None,
           'hr': (sum(x['HR'] for x in hitters if back(x)), sum(x['HR'] for x in hitters)),
           'gs': (sum(x['GS'] for x in pitchers if back(x)), sum(x['GS'] for x in pitchers))}

    # newcomers: on the new roster, not on last season's roster
    import classyear
    import priorschool
    new_faces, quiet = [], []
    if new_roster:
        stat_idx = _Index([dict(r, name=r['name']) for r in (S.get('bat') or []) + (S.get('pit') or [])])
        for p in new_roster['players']:
            if OI.get(p['name'], p.get('link')):
                if not stat_idx.get(p['name'], p.get('link')):
                    quiet.append(p)
                continue
            kind = _newcomer_kind(p.get('cls'))
            if p.get('prev') and kind != 'Freshman':
                kind = 'Transfer'
            before = priorschool.lines(p.get('prev'), p['name'], ly + 1) if p.get('prev') else []
            new_faces.append(dict(p, kind=kind, cls=classyear.grad_label(p.get('cls'), ly + 1), prev=p.get('prev') or '',
                                  photo=photo(p['name'], p.get('link')), before=before,
                                  played=any(b['years'] for b in before)))

    rot = sorted([x for x in pitchers if back(x) and x['GS'] >= 2], key=lambda x: (-x['GS'], -x['outs']))[:4]
    pen = sorted([x for x in pitchers if back(x) and x['GS'] == 0 and x['APP'] >= 6], key=lambda x: (-x['SV'], -x['APP']))[:4]

    tto_arms, tto_team, tto_games = times_through(program, team, (ly - 1, ly))
    tto = None
    if tto_games and tto_team[1]:
        rows = []
        for x in pitchers:
            f, l = _first_last(x['raw'])
            b = tto_arms.get(_norm(l) + ':' + _norm(f)[:1])
            if b and b[1]:
                rows.append({'name': x['name'], 'throws': x.get('throws'), 'role': x['role'], 'status': x['status'], 'b': b})
        rows.sort(key=lambda r: -sum(c['PA'] for c in r['b'] if c))
        tto = {'team': tto_team, 'arms': rows, 'games': tto_games, 'years': (ly - 1, ly)}

    keys = sorted(set(scheduled(program)) | {team})
    TT = team_table(keys, ly).get(team, {})
    notes = _team_notes(TT, len(keys))
    lineup = _hands([(x['bt'][:1], x['PA']) for x in hitters if back(x) and x['bt']])
    staff = _hands([(x['throws'], x['outs']) for x in pitchers if back(x) and x['throws']])

    upcoming = []
    try:
        import schedule as sched
        for gm in sched.load(program):
            if team_for(gm.get('opp')) == team and gm['date'] >= today.isoformat():
                upcoming.append(gm)
    except Exception:
        pass
    T = (S.get('totals') or {})
    return {'team': team, 'label': d['label'], 'site': d['site'], 'conf': d.get('conf'), 'level': d.get('level'), 'year': ly,
            'conf_then': ((_site_cfg().get(team) or {}).get('conf_was') or {}).get(str(ly)) or d.get('conf'),
            'record': S.get('record'), 'conf_record': S.get('conf_record'), 'games': S.get('games') or [], 'env': E,
            'mode': mode, 'roster_season': (d.get('current_roster') or {}).get('season'), 'roster_read': (d.get('current_roster') or {}).get('read'),
            'roster_players': (d.get('current_roster') or {}).get('players'), 'updated': d.get('updated'),
            'hitters': hitters, 'pitchers': pitchers, 'ret': ret, 'new_faces': new_faces, 'quiet': quiet, 'rotation': rot, 'pen': pen,
            'team_rates': TT, 'notes': notes, 'lineup': lineup, 'staff': staff, 'vs_games': vs_games, 'upcoming': upcoming,
            'n_opps': len(keys), 'has_totals': bool(T), 'trend': TR, 'tto': tto, 'live': live, 'str': _str_for(strength(ly).get(team), S.get('record')), 'usage': pitcher_usage(d, ly, pitchers, today),
            'idle_n': sum(1 for x in pitchers if x.get('idle') and x['status'] in ('back', 'likely back')),
            'calls': len(calls),
            'draft': {'year': ly, 'signed': sum(1 for x in hitters + pitchers if (x.get('draft') or {}).get('signed')),
                      'unsigned': sum(1 for x in hitters + pitchers if x.get('draft') and not x['draft'].get('signed')),
                      'read': bool(_draft(ly))},
            'moved': sum(1 for x in hitters + pitchers if x.get('moved')),
            'moved_prev': sum(1 for x in hitters + pitchers if (x.get('moved') or {}).get('how') == 'prev')}


def _throws(bt, pos):
    bt = (bt or '').upper()
    if '/' in bt:
        t = bt.split('/')[-1][:1]
        if t in ('L', 'R'):
            return t
    p = (pos or '').upper()
    return 'L' if 'LHP' in p else ('R' if 'RHP' in p else '')


def _newcomer_kind(cls):
    """A player new to the roster: a freshman, a transfer (listed as a sophomore or older), or just 'Newcomer' when the class
    the site lists can't tell (e.g. '1st', 'Rs.')."""
    c = (cls or '').lower().replace('.', '').strip()
    if re.fullmatch(r'(fr|freshman)', c):
        return 'Freshman'
    if re.search(r'\b(so|sophomore|jr|junior|sr|senior|gr|grad|graduate)\b', c.replace('-', ' ')):
        return 'Transfer'
    return 'Newcomer'


def _hands(pairs):
    tot = sum(w for _, w in pairs)
    if not tot:
        return None
    out = {}
    for h, w in pairs:
        h = {'B': 'S'}.get(h, h)
        if h in ('L', 'R', 'S'):
            out[h] = out.get(h, 0) + w
    return {k: v / tot for k, v in out.items()}


def _team_notes(TT, n):
    """Plain-language strengths, soft spots and habits: the metrics where this team sits near the top or bottom of the program's
    opponents."""
    good, bad, style = [], [], []
    for lab, m, sign, f in METRICS:
        x = TT.get(m)
        if not x or not x['edge']:
            continue
        line = {'label': lab, 'txt': x['txt'], 'where': f"{x['where']} of {x['of']}"}
        (style if not sign else good if x['good'] else bad).append(line)
    return {'good': good, 'bad': bad, 'style': style}


# ------------------------------------------------------------------ the list for a program
def scheduled(program, today=None):
    """Opponent keys on the program's schedule that we have stats for, in order of the next game against them."""
    try:
        import schedule as sched
        games = sched.load(program)
    except Exception:
        games = []
    D = _load_all()
    seen = []
    for g in games:
        k = team_for(g.get('opp'))
        if k and k in D and _last_year(D[k]) and k not in seen:
            seen.append(k)
    return seen


def _site_cfg():
    """data/opponent_sites.json (the scraped opponents' site list)."""
    try:
        with open(SITES, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def upcoming(program, today=None):
    """[{'team','label','next','n','record','ret_pa','ret_ip','mode','ready'}] for scheduled opponents we've read, next game first.
    ready is False when their site gave us no season stats yet (no report to open)."""
    today = (today or datetime.date.today()).isoformat()
    try:
        import schedule as sched
        games = sched.load(program)
    except Exception:
        games = []
    D = _load_all()
    out = {}
    for g in games:
        k = team_for(g.get('opp'))
        if not k or k not in D:
            continue
        o = out.setdefault(k, {'team': k, 'label': D[k]['label'], 'sched_name': g.get('opp'), 'next': None, 'n': 0, 'past': 0})
        if g['date'] >= today:
            o['n'] += 1
            o['next'] = o['next'] or g['date']
        else:
            o['past'] += 1
    try:
        import boxscores as _bxs
        ours = _norm((_bxs.PROGRAMS.get(program) or {}).get('conf') or '')
    except Exception:
        ours = ''
    rows = []
    for k, o in out.items():
        # conference opponent: same conference as the program (data/sources.json 'conf'); None when the program's isn't recorded
        o['in_conf'] = (_norm(D[k].get('conf') or '') == ours) if ours else None
        ly = _last_year(D[k])
        S = D[k]['seasons'][str(ly)] if ly else {}
        mode, _ = _status_mode(D[k], ly) if ly else ('estimated', None)
        o.update(year=ly, record=S.get('record'), conf_record=S.get('conf_record'), mode=mode, conf=D[k].get('conf'),
                 conf_then=((_site_cfg().get(k) or {}).get('conf_was') or {}).get(str(ly)) or D[k].get('conf'),
                 roster_season=(D[k].get('current_roster') or {}).get('season'), ready=bool(ly))
        rows.append(o)
    return sorted(rows, key=lambda o: (o['next'] is None, o['next'] or '', o['label']))


def returning_share(program, team):
    r = report(program, team)
    return r['ret'] if r else None


def defense(team, R):
    """Their defense for the season report's Defense & positioning tab: team fielding rates (with ranks), each catcher's running
    game (steals allowed, caught stealing, passed balls) and who made the errors, from the school's season fielding stats."""
    d = _load_all().get(team) or {}
    S = (d.get('seasons') or {}).get(str(R['year'])) or {}
    idx = _Index([dict(x, name=x.get('raw') or x['name']) for x in R['hitters'] + R['pitchers']])

    def who(r):
        x = idx.get(r.get('name'), r.get('link')) or {}
        return {'name': pretty(r.get('name')), 'num': r.get('num') or '', 'pos': x.get('pos') or '', 'status': x.get('status') or ''}
    catchers, errors = [], []
    for r in S.get('fld') or []:
        sba, cs, pb = _n(r, 'SBA'), _n(r, 'CSB'), _n(r, 'PB')
        if sba + cs >= 8 or pb >= 3:
            catchers.append(dict(who(r), g=_n(r, 'GP'), sb=sba, cs=cs, att=sba + cs, pct=cs / (sba + cs) if sba + cs else None, pb=pb))
        if _n(r, 'E') >= 3:
            errors.append(dict(who(r), e=_n(r, 'E'), ch=_n(r, 'C'), fld=r.get('FLD%')))
    catchers.sort(key=lambda c: -c['att'])
    errors.sort(key=lambda e: (-e['e'], e['fld'] or 1))
    rates = [R['team_rates'][k] for k in ('fld', 'e_g', 'cs_pct', 'sba_g') if R['team_rates'].get(k)]
    return {'rates': rates, 'catchers': catchers[:4], 'errors': errors[:8]}


def _ord(n):
    return f'{n}{"th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")}'


def approach(R):
    """How they try to score, for the Hitting tab: plain reads from where their team rates rank among the program's opponents
    (only the top or bottom third says anything), and the returning hitters who run and who bunt."""
    T = R['team_rates']
    reads = []

    def rank(k):
        x = T.get(k)
        if not x or not x.get('of'):
            return None, None
        third = max(1, x['of'] // 3)
        return x, ('high' if x['pos'] <= third else ('low' if x['pos'] > x['of'] - third else None))
    x, r = rank('sb_att_g')
    if r == 'high':
        sp = T.get('sb_pct')
        reads.append(('They run', f"{x['txt']} steal attempts a game, {x['where']} of {x['of']}" + (f", safe {sp['txt']} of the time" if sp else '') +
                      '. Vary your looks and times to the plate; your catcher will be tested.'))
    elif r == 'low':
        reads.append(('Station to station', f"{x['txt']} steal attempts a game, {x['where']} of {x['of']}. Pitch from the stretch without worrying much about the run game."))
    x, r = rank('sh_g')
    if r == 'high':
        reads.append(('They bunt', f"{x['txt']} sacrifice bunts a game, {x['where']} of {x['of']}. Expect the bunt with a runner on and less than two outs; have the corners ready."))
    x, r = rank('hr_g')
    if r == 'high':
        reads.append(('Power', f"{x['txt']} home runs a game, {x['where']} of {x['of']}. Damage comes in one swing: limit free passes ahead of the big bats."))
    elif r == 'low':
        reads.append(('Little power', f"{x['txt']} home runs a game, {x['where']} of {x['of']}. They have to string hits together: attack the zone."))
    x, r = rank('bb_pct')
    if r == 'high':
        reads.append(('Patient', f"Walk in {x['txt']} of plate appearances, {x['where']} of {x['of']}. Get ahead early: free passes add up against them."))
    x, r = rank('k_pct')
    if r == 'high':
        reads.append(('Swing and miss', f"Strike out in {x['txt']} of plate appearances, {x['where']} of {x['of']}. Put-away pitches play."))
    elif r == 'low':
        reads.append(('Put it in play', f"Strike out in only {x['txt']} of plate appearances, {x['where']} of {x['of']}. Expect contact: the defense will be busy."))
    x, r = rank('hbp_g')
    if r == 'high':
        reads.append(('Wear pitches', f"{x['txt']} hit by pitches a game, {x['where']} of {x['of']}. Expect hitters close to the plate who take the inside pitch."))
    back = [h for h in R['hitters'] if h['status'] in ('back', 'likely back')]
    runners = sorted([h for h in back if (h.get('ATT') or 0) >= 5], key=lambda h: -h['ATT'])[:5]
    bunters = sorted([h for h in back if (h.get('SH') or 0) >= 3], key=lambda h: -h['SH'])[:5]
    rows = [T[k] for k in ('sb_att_g', 'sb_pct', 'sh_g', 'hr_g', 'bb_pct', 'k_pct', 'hbp_g') if T.get(k)]
    return {'reads': reads, 'rows': rows, 'runners': runners, 'bunters': bunters}
