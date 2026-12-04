"""Scouting data for opponents: for every team in data/opponent_sites.json that is on a program's schedule, read its official
athletics site and store

  * the last two seasons' cumulative stats (every player's batting, pitching and fielding line, game-by-game results,
    team and opponent totals)                                    data/opponents/<team>.json
  * the roster of each of those seasons, and the newest roster the site has posted (number, position, class, height, weight,
    B/T, the bio link the stats page uses, and the address of the roster headshot on the school's site; no hometowns, high
    schools, and no image files)

oppscout.py turns these into the scouting reports. Usage (from the repo root):
    python -m scrapers.opponents                  # every opponent on any program's schedule
    python -m scrapers.opponents --team westmont  # one team (repeatable)
    python -m scrapers.opponents --years 2025 2026
"""
import argparse
import datetime
import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import store                              # noqa: E402
from scrapers import sidearm              # noqa: E402

SITES_PATH = os.path.join(store.BUILD_DIR, 'data', 'opponent_sites.json')
OUT_DIR = os.path.join(store.BUILD_DIR, 'data', 'opponents')


def sites():
    try:
        with open(SITES_PATH) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if not k.startswith('_')}


def norm(name):
    return re.sub(r'[^a-z0-9]+', '', (name or '').lower().replace('hawaiʻi', 'hawaii'))


def team_for(name):
    """The opponent_sites key for a schedule or box-score spelling, or None."""
    n = norm(name)
    if not n:
        return None
    for k, v in sites().items():
        if n in {norm(x) for x in v.get('names', []) + [v['label']]}:
            return k
    return None


def scheduled_teams():
    """Every opponent_sites key that appears on any program's schedule."""
    d = os.path.join(store.DATA_DIR, 'schedules')
    out = set()
    for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        try:
            with open(os.path.join(d, fn)) as f:
                S = json.load(f)
        except (OSError, ValueError):
            continue
        for g in S.get('games', []):
            k = team_for(g.get('opp'))
            if k:
                out.add(k)
    return out


def stat_years(today=None):
    """The last completed spring and the one before it; once a new spring starts (January), that spring and the last one."""
    today = today or datetime.date.today()
    y = today.year
    return [y - 1, y]


def _date(s, year):
    """'3/18/26', '3/18/2026' (or a site's '3/18/1926') -> '2026-03-18'. Fall months belong to the year before the spring season."""
    m = re.match(r'(\d{1,2})/(\d{1,2})', s or '')
    if not m:
        return ''
    mo, da = int(m.group(1)), int(m.group(2))
    return f'{year - 1 if mo >= 8 else year}-{mo:02d}-{da:02d}'


def _season(cfg, year, log):
    try:
        S = sidearm.stats_page(cfg['site'], cfg.get('sport', 'baseball'), year)
    except Exception as e:
        log(f'  {year} stats: not available ({e})')
        return None
    if not S.get('bat') and not S.get('pit'):
        log(f'  {year} stats: no players on the page yet')
        return None
    games = []
    for g in S.get('games') or []:
        loc = (g.get('Loc') or '').strip().lower()
        games.append({'date': _date(g.get('Date'), year), 'at': 'away' if loc == 'at' else ('neutral' if loc == 'vs' else 'home'),
                      'opp': re.sub(r'\s*\*\s*$', '', g.get('Opponent') or '').strip(), 'res': g.get('W/L'), 'score': g.get('Score'),
                      'conf': '*' in (g.get('Opponent') or '')})
    tp = (S['totals'].get('pit') or {}).get('team') or {}
    cp = (S['totals'].get('conf_pit') or {}).get('team') or {}
    return {'year': year, 'record': [tp.get('W'), tp.get('L')] if tp.get('W') is not None else None,
            'conf_record': [cp.get('W'), cp.get('L')] if cp.get('W') is not None else None,
            'bat': S.get('bat') or [], 'pit': S.get('pit') or [], 'fld': S.get('fld') or [], 'games': games,
            'totals': {k: S['totals'].get(k) for k in ('bat', 'pit', 'fld') if S['totals'].get(k)}}


def _roster(cfg, year, log):
    try:
        season, players = sidearm.roster_page(cfg['site'], cfg.get('sport', 'baseball'), year)
    except Exception as e:
        log(f'  roster {year or "(current)"}: not available ({e})')
        return None, []
    keep = ('name', 'num', 'pos', 'cls', 'ht', 'wt', 'bt', 'link', 'photo')
    return season, [{k: (p.get(k) or '') for k in keep} for p in players if p.get('name')]


# ------------------------------------------------------------------ trend snapshots: each player's season totals, one per day
SNAP_BAT = ('GP', 'AB', 'H', '2B', '3B', 'HR', 'BB', 'HBP', 'SF', 'SH', 'SO', 'SB', 'ATT', 'R', 'RBI')
SNAP_PIT = ('APP', 'GS', 'outs', 'H', 'R', 'ER', 'BB', 'HBP', 'SO', 'HR', 'AB', 'SFA', 'SHA', 'WP')
SNAP_DAYS = 70                            # long enough for "the last two weeks" (or a month) all season


def _outs(ip):
    w, _, f = str(ip if ip is not None else '').partition('.')
    try:
        return int(w or 0) * 3 + int((f or '0')[:1])
    except ValueError:
        return 0


def _snap_rows(rows, cols):
    out = {}
    for r in rows or []:
        if not r.get('name'):
            continue
        v = [(_outs(r.get('IP')) if c == 'outs' else r.get(c)) for c in cols]
        out[r['name']] = [x if isinstance(x, (int, float)) else 0 for x in v]
    return out


def snapshot(old, seasons, today=None):
    """{year: [{'d': date, 'g': games, 'b': {name: [SNAP_BAT...]}, 'p': {name: [SNAP_PIT...]}}]}: the newest season's player totals
    as read today, added only when its game count changed (so a quiet day or a re-read adds nothing; a second read the same day
    replaces that day's). oppscout.trend subtracts an older one to get each player's line over the last couple of weeks."""
    today = today or datetime.date.today()
    snaps = {y: list(v) for y, v in (old or {}).items()}
    if not seasons:
        return snaps
    y = max(seasons, key=int)
    S = seasons[y]
    g = len(S.get('games') or [])
    last = max((x.get('date') or '' for x in S.get('games') or []), default='')
    in_season = last >= (today - datetime.timedelta(days=21)).isoformat()      # a finished season needs no trend
    L = snaps.setdefault(y, [])
    if g and in_season and (not L or L[-1]['g'] != g):
        snap = {'d': today.isoformat(), 'g': g, 'b': _snap_rows(S.get('bat'), SNAP_BAT), 'p': _snap_rows(S.get('pit'), SNAP_PIT)}
        if L and L[-1]['d'] == snap['d']:
            L[-1] = snap
        else:
            L.append(snap)
    cut = (today - datetime.timedelta(days=SNAP_DAYS)).isoformat()
    for k in list(snaps):
        snaps[k] = [s_ for s_ in snaps[k] if s_['d'] >= cut]
        if not snaps[k]:
            del snaps[k]
    return snaps


def update(key, cfg, years, log=print):
    """Reads one team's site and writes data/opponents/<key>.json. Seasons the site can't give keep their stored copy."""
    path = os.path.join(OUT_DIR, key + '.json')
    try:
        with open(path) as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    out = {'team': key, 'label': cfg['label'], 'site': cfg['site'], 'conf': cfg.get('conf'), 'level': cfg.get('level'),
           'seasons': dict(old.get('seasons') or {}), 'rosters': dict(old.get('rosters') or {}), 'current_roster': old.get('current_roster')}
    for y in years:
        S = _season(cfg, y, log)
        if S:
            out['seasons'][str(y)] = S
            log(f'  {y} stats: {len(S["bat"])} hitters, {len(S["pit"])} pitchers, {len(S["games"])} games, record {S["record"]}')
        season, players = _roster(cfg, y, log)
        if players and season == y:
            out['rosters'][str(y)] = {'players': players, 'read': datetime.date.today().isoformat()}
    season, players = _roster(cfg, None, log)
    if season:
        if players:
            out['rosters'][str(season)] = {'players': players, 'read': datetime.date.today().isoformat()}
        out['current_roster'] = {'season': season, 'players': len(players), 'read': datetime.date.today().isoformat()}
        log(f'  current roster: {season} season, {len(players)} players' + ('' if players else ' (page posted, no players listed yet)'))
    snaps = snapshot(old.get('snaps'), out['seasons'])
    if snaps:
        out['snaps'] = snaps
    keep_years = sorted(out['seasons'])[-3:]
    out['seasons'] = {y: out['seasons'][y] for y in keep_years}
    out['rosters'] = {y: v for y, v in out['rosters'].items() if int(y) >= int(keep_years[0] if keep_years else 0)}
    out['updated'] = datetime.date.today().isoformat()
    def same(a, b):
        strip = lambda d: json.dumps({'s': d.get('seasons'), 'r': {y: v.get('players') for y, v in (d.get('rosters') or {}).items()},
                                      'c': (d.get('current_roster') or {}).get('season'), 'n': d.get('snaps')}, sort_keys=True)
        return strip(a) == strip(b)
    if old and same(out, old):
        log('  no change')
        return False
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(path, 'w') as f:
        json.dump(out, f, separators=(',', ':'), sort_keys=True, ensure_ascii=False)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--team', action='append', help='only this team key from data/opponent_sites.json (repeatable)')
    ap.add_argument('--years', type=int, nargs='+', help='seasons to read (default: the last two)')
    a = ap.parse_args(argv)
    S = sites()
    keys = a.team or sorted(scheduled_teams())
    years = a.years or stat_years()
    ok = True
    for k in keys:
        if k not in S:
            print(f'{k}: not in data/opponent_sites.json')
            ok = False
            continue
        print(f"{S[k]['label']} ({S[k]['site']})")
        try:
            update(k, S[k], years)
        except Exception as e:
            ok = False
            print(f'  FAILED: {e}')
            traceback.print_exc(limit=2)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
