"""Scouting data for opponents: for every team in data/opponent_sites.json that is on a program's schedule, read its official
athletics site and store

  * the last two seasons' cumulative stats (every player's batting, pitching and fielding line, game-by-game results,
    team and opponent totals)                                    data/opponents/<team>.json
  * the roster of each of those seasons, and the newest roster the site has posted (number, position, class, height, weight,
    B/T, previous school, the bio link the stats page uses, and the address of the roster headshot on the school's site; no
    hometowns, high schools, and no image files)

  * every game's pitching lines from its box scores (who pitched, in order, with outs, pitches, earned runs and batters
    faced), for the starting rotation, rest and bullpen use                                           ('usage' in the same file)
  * every game's balls in play from its play-by-play, as codes (result, kind of ball, zone, fielder; boxspray.py), for the
    season reports' spray zones                                                            ('b' on each 'usage' game)
  * every game's plate appearances (count and pitch sequence), steals and pickoffs, batting order and pitchers in order, as codes
    (pbpscout.py), for the Tendencies tab                                                 ('x' on each 'usage' game)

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
import time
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
    keep = ('name', 'num', 'pos', 'cls', 'ht', 'wt', 'bt', 'link', 'photo', 'prev')
    return season, [{k: (p.get(k) or '') for k in keep} for p in players if p.get('name')]


# ------------------------------------------------------------------ trend snapshots: each player's season totals, one per day
from oppscout import SNAP_BAT, SNAP_PIT   # noqa: E402  (defined with the web app, which can't import the scrapers)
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


# ------------------------------------------------------------------ pitcher usage: each game's pitching lines from its box score
MAX_NEW_BOX = 120          # box scores read per team per run at most; a first run fills in over a few runs
# box scores are read only until this many minutes into the run, so the run always gets to save (the job has 40 minutes)
DEADLINE = time.time() + 60 * float(os.environ.get('OPP_BOX_MINUTES') or 18)
REREAD = {'left': int(os.environ.get('OPP_BALLS_REREAD') or 800)}   # stored games read again for their play-by-play codes, per run (all teams)
BOX_REFRESH_DAYS = 3       # a recent game is re-read (sites fix box scores for a day or two)


def _box_pitching(raw, key, cfg):
    """{'d', 'opp', 'home', 'p': [[name, outs, pitches, ER, BF, decision]]} for this team's pitchers in one box score (the starter
    first, as box scores list them), or None."""
    title = raw.get('title') or ''
    m = re.search(r'\b(vs\.?|at)\s+(.+?)\s+on\s+(\d{1,2})/(\d{1,2})/(\d{4})', title)
    if not m:
        return None
    opp, date = m.group(2).strip(), datetime.date(int(m.group(5)), int(m.group(3)), int(m.group(4))).isoformat()
    import oppscout
    norm = oppscout._norm
    mine = {norm(x) for x in [cfg.get('label') or ''] + list(cfg.get('names') or [])} - {''}
    tabs = [(lab, rows) for lab, rows in raw.get('tables') or []
            if rows and rows[0] and rows[0][0] in ('Player', 'Pitcher', 'Pitchers', 'Name') and 'IP' in rows[0] and lab.strip()]   # 'Team - Pitching Stats' (older pages) or just 'Team'
    if len(tabs) < 2:
        return None
    who = lambda lab: lab.split(' - ')[0].strip()
    ours = next((t for t in tabs if norm(who(t[0])) in mine or oppscout.team_for(who(t[0])) == key), None)
    if ours is None:                       # the table that isn't the opponent named in the title
        o = norm(opp)
        rest = [t for t in tabs if not (norm(who(t[0])) and (norm(who(t[0])) in o or o in norm(who(t[0]))))]
        ours = rest[0] if len(rest) == 1 else None
    if ours is None:
        return None
    hdr = ours[1][0]
    col = lambda r, c: r[hdr.index(c)] if c in hdr and hdr.index(c) < len(r) else ''
    num = lambda v: int(v) if str(v).strip().isdigit() else 0
    lines = []
    for r in ours[1][1:]:
        nm = r[0] if r else ''
        if not nm or nm.strip().lower().startswith('total'):
            continue
        dm = re.search(r'\((W|L|S|SV)\b', nm)
        nm = re.sub(r'\s*\(.*?\)\s*', ' ', nm).strip()
        lines.append([nm, _outs(col(r, 'IP')), num(col(r, 'NP') or col(r, 'PC') or col(r, '#P')), num(col(r, 'ER')), num(col(r, 'BF')),
                      (dm.group(1)[:1] if dm else '')])
    if not lines:
        return None
    out = {'d': date, 'opp': opp, 'home': m.group(1).startswith('vs'), 'p': lines, 'b': _box_balls(raw, who(ours[0]), m.group(1).startswith('vs'))}
    try:                                   # counts, pitch sequences, the running game, lineup and bullpen order (pbpscout.py)
        import pbpscout
        x = pbpscout.from_raw(raw, [who(ours[0])], cfg.get('level'), int(date[:4]))
        if x and x['a']:
            out['x'] = x
    except Exception:
        pass
    return out


def _box_balls(raw, name, home):
    """[[batter as written, code]] for this team's balls in play, from the play-by-play (boxspray.code: result, kind of ball, zone,
    fielder; never the play text itself). The team's half innings are the ones labeled with the name its pitching table uses,
    else the bottom halves at home and the top halves away."""
    import boxscores
    import boxspray
    import oppscout
    halves = [(lab, rows) for lab, rows in raw.get('tables') or []
              if rows and rows[0] and rows[0][0] in ('Play Description', 'Plays') and re.search(r' - (Top|Bottom) of ', lab)]
    if not halves:
        return []
    n = oppscout._norm(name)
    mine = [rows for lab, rows in halves if n and oppscout._norm(boxscores._team_of(lab)) == n]
    if not mine:
        mine = [rows for lab, rows in halves if (' - Bottom of ' in lab) == home]
    return boxspray.balls_from_rows([r[0] for rows in mine for r in rows[1:] if r and r[0]])


def usage(key, cfg, years, old, log=print):
    """{year: [game]} with every finished game's pitching lines, oldest first. Games already stored are kept (a recent one is
    re-read); at most MAX_NEW_BOX new box scores are read per run."""
    out = {y: list(v) for y, v in (old or {}).items()}
    recent = (datetime.date.today() - datetime.timedelta(days=BOX_REFRESH_DAYS)).isoformat()
    budget = MAX_NEW_BOX
    for y in years:
        try:
            L = sidearm.season_links(cfg['site'], cfg.get('sport', 'baseball'), y)['links']
        except Exception as e:
            log(f'  {y} box scores: not available ({e})')
            continue
        have = {}
        for g in out.get(str(y)) or []:            # a game stored twice (a site listing its box score twice) keeps the copy with balls
            if g['id'] not in have or (len(g) > len(have[g['id']])):
                have[g['id']] = g
        games, new, seen = [], 0, set()
        for link in L:
            bid = sidearm.box_id(link)
            if not bid or bid in seen:
                continue
            seen.add(bid)
            g = have.get(bid)
            if g and g['d'] < recent and ('x' in g or REREAD['left'] <= 0 or time.time() > DEADLINE):   # games stored before the play-by-play
                games.append(g)                                                  # codes were kept are read once more, REREAD a run
                continue
            if g and g['d'] < recent:
                REREAD['left'] -= 1
            if budget <= 0 or time.time() > DEADLINE:
                if g:
                    games.append(g)
                continue
            budget -= 1
            try:
                raw = sidearm.extract_page(sidearm.fetch(link if link.startswith('http') else cfg['site'] + link))
                ng = _box_pitching(raw, key, cfg)
            except Exception as e:
                log(f'  could not read box score {bid}: {e}')
                ng = None
            if ng:
                ng['id'] = bid
                games.append(ng)
                new += 1
            elif g:
                games.append(g)
        if games:
            out[str(y)] = sorted(games, key=lambda g: (g['d'], int(g['id']) if str(g['id']).isdigit() else 0))
        log(f'  {y} box scores: {len(L)} on the site, {len(games)} with pitching lines, {new} read now')
    return out


def update(key, cfg, years, log=print, box=True):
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
    if box:
        U = usage(key, cfg, years, old.get('usage'), log)
        if U:
            out['usage'] = {y: v for y, v in U.items() if int(y) >= min(years)}
    elif old.get('usage'):
        out['usage'] = old['usage']
    snaps = snapshot(old.get('snaps'), out['seasons'])
    if snaps:
        out['snaps'] = snaps
    keep_years = sorted(out['seasons'])[-3:]
    out['seasons'] = {y: out['seasons'][y] for y in keep_years}
    out['rosters'] = {y: v for y, v in out['rosters'].items() if int(y) >= int(keep_years[0] if keep_years else 0)}
    out['updated'] = datetime.date.today().isoformat()
    def same(a, b):
        strip = lambda d: json.dumps({'s': d.get('seasons'), 'r': {y: v.get('players') for y, v in (d.get('rosters') or {}).items()},
                                      'c': (d.get('current_roster') or {}).get('season'), 'n': d.get('snaps'), 'u': d.get('usage')},
                                     sort_keys=True)
        return strip(a) == strip(b)
    if old and same(out, old):
        log('  no change')
        return False
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(path, 'w') as f:
        json.dump(out, f, separators=(',', ':'), sort_keys=True, ensure_ascii=False)
    return True


def _box_filled(key):
    """(games with balls in play stored, key): sorts the teams with the least box-score data first, so a run that hits the time
    budget fills different teams each time."""
    try:
        with open(os.path.join(OUT_DIR, key + '.json')) as f:
            u = json.load(f).get('usage') or {}
        return sum(1 for v in u.values() for g in v if 'x' in g), key
    except (OSError, ValueError):
        return 0, key


READ_ORDER = os.path.join(OUT_DIR, '.read_order')   # {team key: when last read}; no .json ending, so it is never taken for a team


def _read_order():
    try:
        with open(READ_ORDER) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_read_order(d):
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(READ_ORDER, 'w') as f:
        json.dump(d, f, indent=0, sort_keys=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--team', action='append', help='only this team key from data/opponent_sites.json (repeatable)')
    ap.add_argument('--years', type=int, nargs='+', help='seasons to read (default: the last two)')
    ap.add_argument('--no-box', action='store_true', help="skip reading box scores for pitcher usage")
    a = ap.parse_args(argv)
    S = sites()
    last = _read_order()
    keys = a.team or sorted(scheduled_teams(), key=lambda k: (last.get(k, ''), _box_filled(k)))   # never read, then longest ago
    years = a.years or stat_years()
    ok = True
    stop = time.time() + 60 * float(os.environ.get('OPP_MINUTES') or 24)   # whole pass: stop cleanly inside the workflow step's limit
    # A team that starts just before the stop can still take minutes (a slow site waits up to 30 s a request, three tries each),
    # so no request starts after the hard stop either. A team cut off there keeps its stored copy and goes first next run.
    sidearm.DEADLINE = stop + 60 * float(os.environ.get('OPP_HARD_MINUTES') or 2)
    for i, k in enumerate(keys):
        if time.time() > stop:
            print(f'Out of time: {len(keys) - i} team(s) left for the next run, which reads them first: {", ".join(keys[i:])}')
            break
        before = last.get(k)
        last[k] = datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M')
        _save_read_order(last)
        if k not in S:
            print(f'{k}: not in data/opponent_sites.json')
            ok = False
            continue
        print(f"{S[k]['label']} ({S[k]['site']})")
        try:
            update(k, S[k], years, box=not a.no_box)
        except Exception as e:
            if time.time() < sidearm.DEADLINE:
                ok = False
                print(f'  FAILED: {e}')
                traceback.print_exc(limit=2)
        if time.time() >= sidearm.DEADLINE:
            if before is None:
                last.pop(k, None)
            else:
                last[k] = before
            _save_read_order(last)
            left = keys[i:]
            print(f'Out of time while reading {S[k]["label"]}: its stored copy is kept. {len(left)} team(s) left for the next run, '
                  f'which reads them first: {", ".join(left)}')
            break
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
