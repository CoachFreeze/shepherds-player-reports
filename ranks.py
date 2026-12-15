"""Opponents' national ranks as each program's own schedule page prints them ('#4 Point Loma', 'No. 12 Tampa').

A rank is the one the school listed for that game, so a played game keeps the rank the opponent held that day and an upcoming game
shows the newest one (the schedule is read again twice a day in the spring). The school's page doesn't say which poll it follows.
Stored as data/ranks/<program>/<year>.json: {'updated', 'games': [{'date', 'opp', 'rank'}]}, written by the scrape
(scrapers/run.py for every season it reads, onramp.refresh_schedule for the coming one); read from the deployed code."""
import datetime
import json
import os
import re

import store

RANK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'ranks')
# a '#3' on a conference tournament or NCAA game is that team's seed in the bracket, not a national rank
SEEDED = re.compile(r'championship|regional|world series|tournament|\bplayoffs?\b|\bpost-?season\b', re.I)
_RX = re.compile(r'^\s*(?:vs\.?\s+|at\s+|@\s*)?(?:#|No\.\s*)(\d{1,2})\b')


def parse(raw):
    """'#4 Point Loma' / 'at No. 12 Tampa' -> 4 / 12; None when the name carries no rank (seeds, 'RV' and 'NR' are not ranks)."""
    m = _RX.match(raw or '')
    n = int(m.group(1)) if m else 0
    return n if 1 <= n <= 50 else None


def _path(program, year):
    return os.path.join(RANK_DIR, store.program_slug(program), f'{int(year)}.json')


def save(program, year, games):
    """games: the schedule page's games ({'date', 'opp' (as the page prints it), 'rank' when read apart}). Writes the season's ranks,
    keeping ranks of days the page no longer lists.
    Games of a conference tournament or the NCAA postseason are skipped: there the mark is the bracket seed. -> number of ranked games."""
    import schedule as sched
    p = _path(program, year)
    try:
        old = json.load(open(p)).get('games') or []
    except (OSError, ValueError):
        old = []
    new = []
    for g in games:
        if SEEDED.search(g.get('tournament') or ''):
            continue
        r = g.get('rank') or parse(g.get('opp'))
        if r and g.get('date'):
            row = {'date': g['date'], 'opp': sched._clean_opp(g['opp'])[:60], 'rank': r}
            if row not in new:                                    # a doubleheader is one line
                new.append(row)
    keep = [o for o in old if not any(o['date'] == n['date'] and sched._same_opp(o['opp'], n['opp']) for n in new)
            and not any(g.get('date') == o['date'] and sched._same_opp(sched._clean_opp(g.get('opp')), o['opp']) for g in games)]
    rows = sorted(keep + new, key=lambda r: (r['date'], r['opp']))
    if rows != old:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w') as f:
            json.dump({'updated': datetime.date.today().isoformat(), 'games': rows}, f, indent=1)
    return len(new)


_CACHE = {}


def _season(program, year):
    p = _path(program, year)
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return []
    hit = _CACHE.get(p)
    if hit and hit[0] == mt:
        return hit[1]
    try:
        rows = json.load(open(p)).get('games') or []
    except (OSError, ValueError):
        rows = []
    _CACHE[p] = (mt, rows)
    return rows


def of_game(program, date, opp):
    """The opponent's rank on that game's line of the schedule, or None. Fall dates (July on) belong to the next spring's page."""
    import schedule as sched
    if not date or not opp:
        return None
    y = int(date[:4]) + (1 if int(date[5:7]) >= 7 else 0)
    for r in _season(program, y):
        if r['date'] == date and sched._same_opp(r['opp'], opp):
            return r['rank']
    return None


def upcoming(program, opp):
    """The opponent's rank on its next game on the program's schedule (the newest rank the school lists), or None when that game
    shows none or no game against it is left."""
    import schedule as sched
    today = datetime.date.today().isoformat()
    nxt = sorted((g for g in sched.load(program) if g.get('date', '') >= today and sched._same_opp(g.get('opp'), opp)), key=lambda g: g['date'])
    return of_game(program, nxt[0]['date'], nxt[0]['opp']) if nxt else None
