"""Transfers' stats at their previous school, for the newcomers on a season report's Roster tab.

A roster's Previous School column ('UC Davis', 'Saddleback / UC Riverside', 'Edmonds + Gonzaga') is split into schools. Each one
is looked up as an opponent we already read (data/opponents/<key>.json, via oppscout.team_for) or in data/prior_sites.json, whose
stats scrapers/prior.py reads into data/prior/<key>.json. The transfer's lines are found by name in that school's stat sheets for
the two springs before the season being scouted. Built each time from those files; nothing stored here.
"""
import json
import os
import re

import store

SITES = os.path.join(store.BUILD_DIR, 'data', 'prior_sites.json')
DIR = os.path.join(store.BUILD_DIR, 'data', 'prior')
_cache = {}

JUCO = re.compile(r'\b(c\.?c\.?|community|junior|jc|j\.c\.)\b|\bcollege\b', re.I)
HS = re.compile(r'\b(h\.?s\.?|high school|academy|prep|home study|christian school)\b', re.I)
_SUFFIX = re.compile(r',?\s+(jr|sr|ii|iii|iv)\.?(?=\s*(,|$))', re.I)
_SPLIT = re.compile(r'\s*(?:/|\+|,|;|&|\band\b)\s*')


def _mt(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0


def sites():
    """{key: {label, site, level, names}} from data/prior_sites.json."""
    sig = ('sites', _mt(SITES))
    if _cache.get('sites_sig') != sig:
        try:
            with open(SITES, encoding='utf-8') as f:
                d = {k: v for k, v in json.load(f).items() if not k.startswith('_')}
        except (OSError, ValueError):
            d = {}
        _cache.update(sites_sig=sig, sites=d)
    return _cache['sites']


def stored(key):
    """data/prior/<key>.json, or {}."""
    p = os.path.join(DIR, f'{key}.json')
    sig = _mt(p)
    c = _cache.setdefault('files', {})
    if key not in c or c[key][0] != sig:
        try:
            with open(p, encoding='utf-8') as f:
                c[key] = (sig, json.load(f))
        except (OSError, ValueError):
            c[key] = (sig, {})
    return c[key][1]


def _clean(s):
    s = re.sub(r'\([^)]*\)', ' ', s or '')                    # 'Linfield University (Ore.)'
    return re.sub(r'\s+', ' ', s).strip(' .-')


def parts(prev):
    """The schools a Previous School entry names, most recent last as rosters list them."""
    return [p for p in (_clean(x) for x in _SPLIT.split(prev or '')) if p]


def resolve(name):
    """('opp', key, label, level) for an opponent we read, ('prior', key, label, level) for a school in prior_sites.json, else
    ('juco' | 'hs' | '', None, name, None)."""
    import oppscout
    k = oppscout.team_for(name)
    if k:
        s = oppscout._sites().get(k) or {}
        return 'opp', k, s.get('label') or name, (oppscout._load_all().get(k) or {}).get('level') or s.get('level')
    n, ln = oppscout._norm(name), oppscout._loose(name)
    if n:
        hit = [k for k, v in sites().items() if n in {oppscout._norm(x) for x in v.get('names', []) + [v['label']]}]
        if not hit and ln:
            hit = [k for k, v in sites().items() if ln in {oppscout._loose(x) for x in v.get('names', []) + [v['label']]}]
        if len(hit) == 1:
            v = sites()[hit[0]]
            return 'prior', hit[0], v['label'], v.get('level')
    if HS.search(name):
        return 'hs', None, name, None
    if JUCO.search(name):
        return 'juco', None, name, None
    return '', None, name, None


def _seasons(kind, key):
    """{year: {'bat': [...], 'pit': [...]}} for a resolved school."""
    if kind == 'opp':
        import oppscout
        return (oppscout._load_all().get(key) or {}).get('seasons') or {}
    if kind == 'prior':
        return stored(key).get('seasons') or {}
    return {}


def _find(rows, name):
    """The stat row for this player: the same first and last name, else the same last name and first initial when only one row
    has it."""
    import oppscout
    nm = lambda x: oppscout._first_last(_SUFFIX.sub('', x or ''))
    f, l = nm(name)
    fn, ln = oppscout._norm(f), oppscout._norm(l)
    if not ln:
        return None
    same = []
    for r in rows:
        rf, rl = nm(r.get('name'))
        if oppscout._norm(rl) != ln:
            continue
        if oppscout._norm(rf) == fn:
            return r
        if fn[:1] and oppscout._norm(rf)[:1] == fn[:1]:
            same.append(r)
    return same[0] if len(same) == 1 else None


def _n(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _outs(ip):
    w, _, f = str(ip or '0').partition('.')
    return int(_n(w)) * 3 + int(_n(f[:1] or 0))


def _bat(r):
    ab, h, bb, hbp, sf, sh, so = (_n(r.get(k)) for k in ('AB', 'H', 'BB', 'HBP', 'SF', 'SH', 'SO'))
    pa = ab + bb + hbp + sf + sh
    if pa <= 0:
        return None
    tb = _n(r.get('TB')) or (h + _n(r.get('2B')) + 2 * _n(r.get('3B')) + 3 * _n(r.get('HR')))
    obd = ab + bb + hbp + sf
    return {'PA': int(pa), 'AVG': h / ab if ab else None, 'OBP': (h + bb + hbp) / obd if obd else None, 'SLG': tb / ab if ab else None,
            'HR': int(_n(r.get('HR'))), 'SB': int(_n(r.get('SB'))), 'K': so / pa, 'BB': bb / pa}


def _pit(r):
    outs = _outs(r.get('IP'))
    if outs <= 0 and not _n(r.get('APP')):
        return None
    h, bb, hbp, so, er = (_n(r.get(k)) for k in ('H', 'BB', 'HBP', 'SO', 'ER'))
    bf = _n(r.get('BF')) or (outs + h + bb + hbp)
    ip = outs / 3
    return {'IP': f'{outs // 3}.{outs % 3}', 'outs': outs, 'ERA': 9 * er / ip if ip else None, 'APP': int(_n(r.get('APP'))),
            'GS': int(_n(r.get('GS'))), 'SV': int(_n(r.get('SV'))), 'K': so / bf if bf else None, 'BB': bb / bf if bf else None,
            'WHIP': (h + bb) / ip if ip else None}


def lines(prev, name, season):
    """What the transfer did at his previous school(s) in the two springs before `season`:
    [{'school', 'level', 'kind', 'read' (we have that school's stat sheets), 'years': [{'year', 'bat', 'pit'}]}], most recent
    school last. A school we read where he has no line means he didn't play there in those springs (or redshirted)."""
    out = []
    for p in parts(prev):
        kind, key, label, level = resolve(p)
        S = _seasons(kind, key)
        years = []
        for y in (season - 2, season - 1):
            s = S.get(str(y)) or {}
            if not s:
                continue
            b, q = _find(s.get('bat') or [], name), _find(s.get('pit') or [], name)
            row = {'year': y, 'bat': _bat(b) if b else None, 'pit': _pit(q) if q else None}
            if row['pit'] and row['bat'] and row['bat']['PA'] < 10:      # a pitcher's few at-bats
                row['bat'] = None
            if row['bat'] or row['pit']:
                years.append(row)
        read = any(str(y) in S for y in (season - 2, season - 1))
        out.append({'school': label, 'level': level, 'kind': kind, 'read': read, 'years': years})
    return out
