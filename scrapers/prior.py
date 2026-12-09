"""Reads the previous schools of opponents' transfers (data/prior_sites.json) for their stats there: each school's cumulative stats
page for the two springs before the season its transfers are joining, into data/prior/<key>.json. priorschool.py shows them on
season reports' Roster tab.

Only schools named in the Previous School column of an opponent's newly posted roster are read, and a school is read only after
its roster page names it (a wrong address in prior_sites.json is skipped, never stored as another school). A finished spring is
read once; a spring still being played is read again every week. Schools we already read as opponents need nothing here.

    python -m scrapers.prior [--school uc_davis] [--minutes 8]
"""
import argparse
import datetime
import json
import os
import sys
import time
import traceback

import store
from scrapers import sidearm

OUT_DIR = os.path.join(store.BUILD_DIR, 'data', 'prior')
BAT_KEEP = ('name', 'num', 'link', 'GP', 'GS', 'AB', 'R', 'H', '2B', '3B', 'HR', 'RBI', 'TB', 'BB', 'HBP', 'SO', 'SF', 'SH', 'SB', 'ATT')
PIT_KEEP = ('name', 'num', 'link', 'APP', 'GS', 'IP', 'H', 'R', 'ER', 'BB', 'SO', 'HR', 'HBP', 'BF', 'W', 'L', 'SV', 'WP')
RECHECK_DAYS = 60          # a school whose roster page didn't name it is tried again after this long
LIVE_DAYS = 7              # a spring still being played is read again after this long


def needed():
    """{prior_sites key: set of springs} for every school named by a transfer on an opponent's newly posted roster."""
    import oppscout
    import priorschool
    out = {}
    for d in oppscout._load_all().values():
        ly = oppscout._last_year(d)
        if not ly:
            continue
        _, nr = oppscout._status_mode(d, ly)
        for p in (nr or {}).get('players') or []:
            for part in priorschool.parts(p.get('prev')):
                kind, key, _, _ = priorschool.resolve(part)
                if kind == 'prior':
                    out.setdefault(key, set()).update({ly - 1, ly})
    return out


def _same_school(found, cfg):
    import oppscout
    f = oppscout._loose(found)
    if not f:
        return False
    for n in [cfg['label']] + cfg.get('names', []):
        x = oppscout._loose(n)
        if x and (x in f or f in x):
            return True
    return False


def _trim(rows, keep):
    return [{k: r[k] for k in keep if r.get(k) not in (None, '')} for r in rows or [] if r.get('name')]


def _load(key):
    try:
        with open(os.path.join(OUT_DIR, f'{key}.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(key, d):
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, f'{key}.json'), 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, separators=(',', ':'))


def update(key, cfg, years, today=None, log=print):
    """Reads what's missing for one school. Returns True when anything was stored."""
    today = today or datetime.date.today()
    d = _load(key)
    d.update(label=cfg['label'], site=cfg['site'], level=cfg.get('level'))
    days = lambda s: (today - datetime.date.fromisoformat(s)).days if s else 10 ** 6
    chk = d.get('check') or {}
    if not chk.get('ok') and days(chk.get('on')) < RECHECK_DAYS:
        log(f'  skipped: {chk.get("why")} (checked {chk.get("on")})')
        return False
    if not chk.get('ok'):
        try:
            found = sidearm.site_school(cfg['site'])
        except Exception as e:
            found, err = '', str(e)
        else:
            err = ''
        ok = _same_school(found, cfg)
        d['check'] = {'ok': ok, 'on': today.isoformat(), 'school': found,
                      'why': '' if ok else (f'roster page not readable ({err})' if err or not found else f'roster page names {found!r}')}
        if not ok:
            log(f"  not read: {d['check']['why']}")
            _save(key, d)
            return True
    S = d.setdefault('seasons', {})
    read = d.setdefault('read', {})
    changed = False
    for y in sorted(years):
        live = y == today.year and today.month <= 6
        if str(y) in S and not (live and days(read.get(str(y))) >= LIVE_DAYS):
            continue
        try:
            P = sidearm.stats_page(cfg['site'], cfg.get('sport', 'baseball'), y)
        except Exception as e:
            log(f'  {y}: not available ({e})')
            continue
        if not P.get('bat') and not P.get('pit'):
            log(f'  {y}: no players on the stats page')
            continue
        S[str(y)] = {'bat': _trim(P.get('bat'), BAT_KEEP), 'pit': _trim(P.get('pit'), PIT_KEEP)}
        read[str(y)] = today.isoformat()
        changed = True
        log(f"  {y}: {len(S[str(y)]['bat'])} hitters, {len(S[str(y)]['pit'])} pitchers")
    if changed:
        _save(key, d)
    return changed


def main(argv=None):
    import priorschool
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--school', action='append', help='only this key from data/prior_sites.json (repeatable)')
    ap.add_argument('--minutes', type=float, default=float(os.environ.get('PRIOR_MINUTES') or 8))
    a = ap.parse_args(argv)
    deadline = time.time() + 60 * a.minutes
    S = priorschool.sites()
    need = needed()
    keys = a.school or sorted(need, key=lambda k: len((_load(k).get('seasons') or {})))   # schools never read go first
    for k in keys:
        if time.time() > deadline:
            print('Out of time; the rest wait for the next run.')
            break
        if k not in S:
            print(f'{k}: not in data/prior_sites.json')
            continue
        print(f"{S[k]['label']} ({S[k]['site']})")
        try:
            update(k, S[k], need.get(k) or set())
        except Exception as e:
            print(f'  FAILED: {e}')
            traceback.print_exc(limit=2)
    return 0


if __name__ == '__main__':
    sys.exit(main())
