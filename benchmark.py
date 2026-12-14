"""Where a team stands: its record and key team stats ranked against its division and its conference, one season at a time.

The pool for a level (D1, D2) and season is every team-season we hold at that level:
  1. each conference's own season stats page (data/conferences/, scrapers/conferences.py): every member's team totals and records;
  2. the stat sheets of scheduled opponents (data/opponents/) for teams no conference page covers;
  3. a set-up program's own box scores (spring games only), which replace its conference row (they are the numbers its Season
     Stats show, and include games a conference page posts late).
Division percentiles are against that whole pool; conference percentiles and ranks against the teams of the same conference in it.
The page says how many teams each is against, so a thin pool reads as thin. Built from the sources each time; nothing stored."""
import json
import os

import boxscores
import identity
import oppscout

CONF_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'conferences')
MIN_GAMES = 10

# key, label, group, higher is better (+1) or worse (-1), format
METRICS = [
    ('wpct', 'Win %', 'Results', 1, 'f3'), ('rd_g', 'Run differential per game', 'Results', 1, 'sf1'),
    ('rs_g', 'Runs scored per game', 'Hitting', 1, 'f1'), ('avg', 'Batting average', 'Hitting', 1, 'f3'),
    ('obp', 'On-base %', 'Hitting', 1, 'f3'), ('slg', 'Slugging %', 'Hitting', 1, 'f3'), ('ops', 'OPS', 'Hitting', 1, 'f3'),
    ('iso', 'Isolated power', 'Hitting', 1, 'f3'), ('hr_g', 'Home runs per game', 'Hitting', 1, 'f2'),
    ('k', 'Strikeout rate', 'Hitting', -1, 'pct'), ('bb', 'Walk rate', 'Hitting', 1, 'pct'), ('sb_g', 'Steals per game', 'Hitting', 1, 'f2'),
    ('ra_g', 'Runs allowed per game', 'Pitching and defense', -1, 'f1'), ('era', 'ERA', 'Pitching and defense', -1, 'f2'),
    ('whip', 'WHIP', 'Pitching and defense', -1, 'f2'), ('pk', 'Pitcher strikeout rate', 'Pitching and defense', 1, 'pct'),
    ('pbb', 'Pitcher walk rate', 'Pitching and defense', -1, 'pct'), ('hr9', 'Home runs allowed per 9', 'Pitching and defense', -1, 'f2'),
    ('oavg', 'Opponent batting average', 'Pitching and defense', -1, 'f3'), ('fld', 'Fielding %', 'Pitching and defense', 1, 'f3'),
]
GROUPS = ['Results', 'Hitting', 'Pitching and defense']


def fmt(v, f):
    if v is None:
        return '—'
    if f == 'pct':
        return f'{100 * v:.1f}%'
    if f == 'sf1':
        return f'{v:+.1f}'
    if f == 'f3':
        return f'{v:.3f}'.replace('0.', '.', 1) if 0 <= v < 1 else f'{v:.3f}'
    return f'{v:.{int(f[1])}f}'


def _extra(r, rec, pit):
    g = r['g'] or 1
    outs = oppscout._outs(pit.get('IP'))
    r.update(wpct=((rec[0] + .5 * rec[2]) / sum(rec)) if rec and sum(rec) else None, rec=rec,
             rd_g=(r['rs'] - r['ra']) / g, rs_g=r['rs'] / g, ra_g=r['ra'] / g, hr_g=(r['hr'] or 0) / g,
             hr9=(27 * oppscout._n(pit, 'HR') / outs) if outs else None,
             oavg=(oppscout._n(pit, 'H') / oppscout._n(pit, 'AB')) if oppscout._n(pit, 'AB') else None)
    return r


def _conf_files(level, year):
    out = []
    try:
        keys = sorted(os.listdir(CONF_DIR))
    except OSError:
        return out
    for k in keys:
        try:
            d = json.load(open(os.path.join(CONF_DIR, k, f'{int(year)}.json')))
        except (OSError, ValueError):
            continue
        if d.get('level') == level:
            out.append(d)
    return out


def _from_conf(name, t, conf, year):
    bat, pit, fld = t['bat'], t['pit'], t.get('fld') or {}
    g = oppscout._n(bat, 'GP') or oppscout._n(pit, 'GP') or 0
    T = {'bat': {'team': bat, 'opp': {'R': oppscout._n(pit, 'R')}}, 'pit': {'team': pit}, 'fld': {'team': fld}}
    r = identity._rates(T, None, None, g)
    return _extra(r, t.get('overall'), pit) | {'name': name, 'conf': conf, 'conf_rec': t.get('conf'), 'src': 'conference'}


def _from_opp(key, d, year):
    S = (d.get('seasons') or {}).get(str(year)) or {}
    r = identity._opp_rates(d, year)
    if not r:
        return None
    rec = S.get('record')
    rec = (list(rec) + [0, 0, 0])[:3] if rec else None
    cr = S.get('conf_record')
    return _extra(r, rec, (S.get('totals') or {}).get('pit', {}).get('team') or {}) | {
        'name': d.get('label') or key, 'conf': d.get('conf') or '', 'conf_rec': (list(cr) + [0, 0, 0])[:3] if cr else None,
        'src': 'opponent', 'opp_key': key}


def _from_program(program, year):
    games = identity._spring(program, year)
    if len(games) < MIN_GAMES:
        return None
    T = identity._own_totals(games)
    r = identity._rates(T, None, None, len(games))
    w = sum(1 for gm in games if (gm.get('us') or 0) > (gm.get('them') or 0))
    l_ = sum(1 for gm in games if (gm.get('us') or 0) < (gm.get('them') or 0))
    cfg = boxscores.PROGRAMS.get(program) or {}
    rec, crec = _site_record((boxscores.stored_season_raw(program, year) or {}).get('record'))
    if not rec or sum(rec) != len(games):                     # the site's line only when it covers the same games
        rec = [w, l_, len(games) - w - l_]
    return _extra(r, rec, T['pit']['team']) | {
        'name': cfg.get('label') or program, 'conf': cfg.get('conf') or '', 'conf_rec': crec, 'src': 'box', 'program': program}


def _site_record(s):
    """The school's own record line, '26-26, 22-22' or '36-15-1' -> ([W, L, T], [conference W, L, T] or None)."""
    import re
    parts = [[int(x) for x in m.split('-')] for m in re.findall(r'\d+-\d+(?:-\d+)?', s or '')]
    parts = [(p + [0])[:3] for p in parts]
    return (parts[0] if parts else None), (parts[1] if len(parts) > 1 else None)


def conference_of(*names):
    """(conference label, level) of the team a conference page lists under one of these names, newest season first, or ('', '')."""
    import scrapers.opponents as so
    want = {so.norm(n) for n in names if n}
    want |= {so.norm(n.replace('University', '').replace('College', '')) for n in names if n}
    try:
        keys = sorted(os.listdir(CONF_DIR))
    except OSError:
        return '', ''
    for k in keys:
        for fn in sorted(os.listdir(os.path.join(CONF_DIR, k)), reverse=True):
            try:
                d = json.load(open(os.path.join(CONF_DIR, k, fn)))
            except (OSError, ValueError):
                continue
            if any(so.norm(t) in want for t in d.get('teams') or {}):
                return d.get('label') or '', d.get('level') or ''
    return '', ''


def _same(a, b):
    import scrapers.opponents as so
    ka, kb = so.team_for(a), so.team_for(b)
    return (ka and ka == kb) or so.norm(a) == so.norm(b)


_POOL = {}
POOL_SECONDS = 600


def _k(name):
    """A school's name for matching across sources: letters and digits, less 'University', 'College' and 'The'."""
    import re
    w = re.sub(r"[^a-z0-9 ]", '', (name or '').lower().replace('hawaiʻi', 'hawaii').replace('-', ' ')).split()
    return ''.join(x for x in w if x not in ('university', 'college', 'the', 'of'))


def pool(level, year, program=None):
    """[team-season rates] at this level and season, one per team (see the module note for the order of sources). Kept for
    POOL_SECONDS: building it reads every conference file and opponent sheet."""
    import time
    hit = _POOL.get((level, int(year)))
    if hit and time.time() - hit[0] < POOL_SECONDS:
        return hit[1]
    P = _pool(level, year)
    _POOL[(level, int(year))] = (time.time(), P)
    return P


def _pool(level, year):
    import scrapers.opponents as so
    sites = so.load_sites() if hasattr(so, 'load_sites') else _sites()
    out = []
    for d in _conf_files(level, year):
        for name, t in d['teams'].items():
            out.append(_from_conf(name, t, d['label'], year))
    for key, d in oppscout._load_all().items():
        if d.get('level') != level or str(year) not in (d.get('seasons') or {}):
            continue
        mine = {_k(n) for n in [d.get('label'), key.replace('_', ' ')] + list((sites.get(key) or {}).get('names') or [])} - {''}
        hit = next((e for e in out if e['src'] == 'conference' and _k(e['name']) in mine
                    and (not d.get('conf') or e['conf'] == d.get('conf'))), None)
        if hit is not None:
            hit['opp_key'] = key
            hit['conf_rec'] = hit.get('conf_rec') or ((d['seasons'][str(year)].get('conf_record') or None))
            continue
        e = _from_opp(key, d, year)
        if e:
            out.append(e)
    for p, cfg in boxscores.PROGRAMS.items():
        if cfg.get('level') != level:
            continue
        e = _from_program(p, year)
        if not e:
            continue
        i = next((i for i, x in enumerate(out) if boxscores._is_us(x['name'], p)), None)
        if i is not None:
            e['conf'] = e['conf'] or out[i]['conf']
            e['conf_rec'] = e['conf_rec'] or out[i].get('conf_rec')
            e['opp_key'] = out[i].get('opp_key')
            out[i] = e
        else:
            out.append(e)
    return [e for e in out if (e.get('g') or 0) >= MIN_GAMES]


def _sites():
    try:
        return json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'opponent_sites.json')))
    except (OSError, ValueError):
        return {}


def _rank(v, arr, sign):
    """1 = best; ties share the better place."""
    return 1 + sum(1 for a in arr if (a > v if sign > 0 else a < v))


def _ord(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def stand(me, P, level, year):
    """The panel for one team-season `me` (an entry of pool P)."""
    conf = me.get('conf') or ''
    others = [e for e in P if e is not me]
    mates = [e for e in P if conf and e.get('conf') == conf]
    rows = []
    for key, label, group, sign, f in METRICS:
        v = me.get(key)
        if v is None:
            continue
        div = [e[key] for e in others if e.get(key) is not None]
        cm = [e[key] for e in mates if e.get(key) is not None]
        rows.append({'key': key, 'label': label, 'group': group, 'txt': fmt(v, f),
                     'div_pct': identity._pct(v, div, sign) if len(div) >= 5 else None,
                     'conf_rank': _rank(v, [x for e, x in ((e, e.get(key)) for e in mates if e is not me) if x is not None], sign) if len(cm) >= 3 else None,
                     'conf_n': len(cm)})
    for r in rows:
        if r['div_pct'] is not None:
            r['div_pct'] = min(99, max(1, round(r['div_pct'])))
        r['div_txt'] = _ord(r['div_pct']) if r['div_pct'] is not None else None
        r['conf_txt'] = f"{_ord(r['conf_rank'])} of {r['conf_n']}" if r['conf_rank'] else None
    rec, crec = me.get('rec'), me.get('conf_rec')
    st = None
    if conf and crec and len([e for e in mates if e.get('conf_rec')]) >= 3:     # conference standing by conference win %
        pc = lambda c: (c[0] + .5 * c[2]) / sum(c) if c and sum(c) else 0
        st = {'place': _ord(_rank(pc(crec), [pc(e['conf_rec']) for e in mates if e is not me and e.get('conf_rec')], 1)),
              'n': sum(1 for e in mates if e.get('conf_rec')), 'rec': crec}
    wp = [e['wpct'] for e in P if e.get('wpct') is not None]
    return {'level': level, 'year': year, 'conf': conf, 'n_div': len(P), 'n_conf': len(mates), 'rec': rec, 'conf_rec': crec,
            'standing': st, 'win_rank': _rank(me['wpct'], [e['wpct'] for e in others if e.get('wpct') is not None], 1) if me.get('wpct') is not None else None,
            'n_win': len(wp), 'rows': rows, 'groups': GROUPS,
            'n_confs': len({e['conf'] for e in P if e.get('conf')}),
            'from_conf': sorted({e['conf'] for e in P if e['src'] == 'conference'}),
            'not_read': sorted(c['label'] for c in _directory().values() if c.get('level') == level and not c.get('read', True))}


def _directory():
    try:
        d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'conferences.json')))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if not k.startswith('_') and isinstance(v, dict)}


def for_program(program, year):
    """Where a set-up program's season stands, or None before it has MIN_GAMES spring games."""
    level = (boxscores.PROGRAMS.get(program) or {}).get('level')
    if not level:
        return None
    P = pool(level, year)
    me = next((e for e in P if e.get('program') == program), None)
    return stand(me, P, level, year) if me else None


def for_opponent(team, year, level):
    """Where a scheduled opponent's season stands (season report Overview), or None."""
    P = pool(level, year)
    me = next((e for e in P if e.get('opp_key') == team), None)
    return stand(me, P, level, year) if me else None
