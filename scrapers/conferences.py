"""Reads each conference's season stats page (data/conferences.json) into data/conferences/<conf>/<year>.json, for the division and
conference benchmarks (benchmark.py).

A Sidearm conference site's stats page (stats.aspx?path=baseball&year=YYYY) lists every member's team batting, pitching and
fielding totals for the season, with each team's overall and conference record. Those are school- and conference-published
facts; only the team rows and records are kept, no player lines. A conference whose site turns away automated requests is not
read (its entry says so). A conference that posts no stats page lists its members' sites instead (`members`), and each member's
own season stats page is read for its team row.

    python -m scrapers.conferences                      # every conference: the spring under way, and finished ones not read yet
    python -m scrapers.conferences --conf gnac --years 2025 2026
"""
import argparse
import datetime
import json
import os
import re
import sys

from scrapers import sidearm

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR_FILE = os.path.join(APP_DIR, 'data', 'conferences.json')
OUT_DIR = os.path.join(APP_DIR, 'data', 'conferences')
TABLES = {'overall batting stats': 'bat', 'overall pitching stats': 'pit', 'overall field stats': 'fld'}


def directory():
    try:
        d = json.load(open(DIR_FILE))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if not k.startswith('_') and isinstance(v, dict)}


def _num(v):
    v = (v or '').strip()
    if re.fullmatch(r'-?\d+', v):
        return int(v)
    if re.fullmatch(r'-?\d*\.\d+', v):
        return float(v)
    return v


def _row(hdr, cells):
    r = {}
    for h, c in zip(hdr, cells):
        if h in ('', 'Index', 'Team'):
            continue
        if '-' in h and re.fullmatch(r'\d+-\d+', c or ''):          # 'SB-ATT' 12-15, 'W-L' 40-18
            a, b = (int(x) for x in c.split('-'))
            k1, k2 = h.split('-', 1)
            r[k1], r['ATT' if k2 == 'ATT' else k2] = a, b
        elif re.fullmatch(r'\d+-\d+', c or ''):                      # 'SO' printed as SO-looking, '344-105'
            r[h] = int(c.split('-')[0])
        else:
            r[h] = _num(c)
    if 'G' in r:
        r['GP'] = r['G']
    return r


def parse(html):
    """{team name: {'bat': {...}, 'pit': {...}, 'fld': {...}, 'overall': [W, L, T], 'conf': [W, L, T]}} from a conference stats page."""
    d = sidearm._soup(html)
    teams = {}
    for tb in d.find_all('table'):
        cap = sidearm._txt(tb.find('caption')).lower()
        rows = tb.find_all('tr')
        if cap in TABLES and rows:
            hdr = [sidearm._txt(c) for c in rows[0].find_all(['th', 'td'])]
            if 'Team' not in hdr:
                continue
            ti = hdr.index('Team')
            for tr in rows[1:]:
                cells = [sidearm._txt(c) for c in tr.find_all(['th', 'td'])]
                if len(cells) <= ti or not cells[ti] or cells[ti].lower() in ('totals', 'total', 'opponents'):
                    continue
                teams.setdefault(cells[ti], {})[TABLES[cap]] = _row(hdr, cells)
            continue
        m = re.match(r'(.+?)\s*\((\d+)-(\d+)-(\d+),\s*(\d+)-(\d+)-(\d+)\)\s*$', sidearm._txt(tb.find('caption')))
        if m:                                                    # 'Northwest Nazarene (40-18-0, 25-7-0)': overall, conference
            t = teams.setdefault(m.group(1).strip(), {})
            t['overall'] = [int(m.group(i)) for i in (2, 3, 4)]
            t['conf'] = [int(m.group(i)) for i in (5, 6, 7)]
    return {k: v for k, v in teams.items() if v.get('bat') and v.get('pit')}


def read(key, cfg, year, log=print):
    url = f"{cfg['site'].rstrip('/')}/stats.aspx?path={cfg.get('sport', 'baseball')}&year={int(year)}"
    try:
        teams = parse(sidearm.fetch(url))
    except Exception as e:
        log(f'  {year}: not read ({e})')
        return None
    if not teams:
        log(f'  {year}: no team totals on the page yet')
        return None
    return _save(key, cfg, year, teams, url, log)


def _members(key, cfg, year, log=print):
    """A conference that posts no stats page of its own: each member's own season stats page (cfg['members']: label, site, and
    the first and last spring it played in the conference), kept as the same team rows. A member whose page can't be read is left
    out and named in the log."""
    teams, missed = {}, []
    for m in cfg.get('members') or []:
        if not (m.get('from', 0) <= int(year) <= m.get('to', 9999)):
            continue
        try:
            S = sidearm.stats_page(m['site'], cfg.get('sport', 'baseball'), year)
        except Exception as e:
            missed.append(f"{m['label']} ({str(e)[:60]})")
            continue
        T = S.get('totals') or {}
        bat, pit = (T.get('bat') or {}).get('team'), (T.get('pit') or {}).get('team')
        if not (bat and pit):
            missed.append(f"{m['label']} (no team totals)")
            continue
        cp = (T.get('conf_pit') or {}).get('team') or {}
        rec = [pit.get('W'), pit.get('L'), 0] if isinstance(pit.get('W'), int) else None
        teams[m['label']] = {'bat': bat, 'pit': pit, 'fld': (T.get('fld') or {}).get('team') or {}, 'overall': rec,
                             'conf': [cp.get('W'), cp.get('L'), 0] if isinstance(cp.get('W'), int) else None, 'site': m['site']}
    if missed:
        log(f"  {year}: not read for {', '.join(missed)}")
    if len(teams) < 3:
        log(f'  {year}: only {len(teams)} member page(s) read; not saved')
        return None
    return _save(key, cfg, year, teams, 'members\' own stats pages', log)


def _save(key, cfg, year, teams, source, log=print):
    out = {'conf': key, 'label': cfg.get('label') or key, 'level': cfg.get('level'), 'year': int(year), 'source': source,
           'updated': datetime.date.today().isoformat(), 'teams': teams}
    p = os.path.join(OUT_DIR, key, f'{int(year)}.json')
    try:
        old = json.load(open(p))
    except (OSError, ValueError):
        old = None
    if old and old.get('teams') == teams:
        log(f'  {year}: {len(teams)} teams (no change)')
        return old
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w') as f:
        json.dump(out, f, indent=1, sort_keys=True)
    log(f'  {year}: {len(teams)} teams')
    return out


def current_years(today=None):
    """The spring season worth reading today and the one before it (late corrections; last spring stays the benchmark until the
    new one is a few weeks old)."""
    today = today or datetime.date.today()
    y = today.year if today.month <= 7 else today.year + 1
    return [y - 1, y] if today.month <= 7 else [y - 1]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--conf', action='append', help='only this conference key (repeatable)')
    ap.add_argument('--years', type=int, nargs='+')
    a = ap.parse_args(argv)
    years = a.years or current_years()
    today = datetime.date.today()
    playing = today.year if today.month <= 7 else None           # the spring under way (or none, August to December)
    ok = True
    for key, cfg in directory().items():
        if a.conf and key not in a.conf:
            continue
        print(f"{cfg.get('label', key)} ({cfg.get('site')})")
        if not cfg.get('read', True):
            print(f"  not read: {cfg.get('why') or 'turned off'}")
            continue
        for y in years:
            if not a.years and y != playing and os.path.exists(os.path.join(OUT_DIR, key, f'{y}.json')):
                continue                                         # a finished spring already read: its page doesn't change
            try:
                (_members if cfg.get('members') else read)(key, cfg, y)
            except Exception as e:
                ok = False
                print(f'  {y}: FAILED ({e})')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
