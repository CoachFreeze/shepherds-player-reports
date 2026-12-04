"""Lineup helper: a suggested batting order and defensive alignment for a program's own team, from its box scores and play-by-play.

How it reads the hitters
  * Every plate appearance counts, with recent ones counting more: a game six weeks before the latest one counts half as much.
  * Rates are pulled toward the team's average in proportion to how small the sample is (BALLAST), so a hot 20-PA start doesn't
    outrank a steady 150-PA season. Against one throwing hand, the pull is toward the hitter's own overall line instead.
  * A hitter needs MIN_PA plate appearances to be picked, and can play only positions he has started at (MIN_STARTS starts, fewer
    early in the season); DH is open to anyone.

How it builds the order (the usual modern batting-order thinking)
  * The nine with the best combined value at the positions they can play (an exact search over the nine spots).
  * Of the best five bats: the best on-base man who doesn't strike out much leads off, the best remaining hitter bats second, the
    best power bat fourth, then third and fifth; spots six to nine go in order of value.
"""
import datetime
import re

import boxscores as bx

DECAY_DAYS = 42           # a game this many days before the latest one counts half
MIN_PA = 30
MIN_STARTS = 8
BALLAST = {'obp': 200, 'slg': 200, 'iso': 160, 'k': 60, 'woba': 200}
FIELD = ('C', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF')
SLOTS = FIELD + ('DH',)
_TB = {'1B': 1, '2B': 2, '3B': 3, 'HR': 4}
_NOT_AB = {'BB', 'IBB', 'HBP', 'SF', 'SH', 'CI'}


def _pos_of(p):
    t = (p or '').upper().split('/')[0].strip()
    return {'DH': 'DH', 'C': 'C', '1B': '1B', '2B': '2B', '3B': '3B', 'SS': 'SS', 'LF': 'LF', 'CF': 'CF', 'RF': 'RF'}.get(t)


def _hands(g, year):
    """{box-score pitcher key: 'L'|'R'} for the opponent of one game, from its roster when we hold that school."""
    import oppscout
    t = oppscout.team_for(g.get('opp'))
    d = oppscout._load_all().get(t) if t else None
    out = {}
    for y in (str(year), str(year - 1)):
        for p in ((d or {}).get('rosters') or {}).get(y, {}).get('players') or []:
            h = oppscout._throws(p.get('bt'), p.get('pos'))
            if h:
                f, l = oppscout._first_last(p.get('name'))
                out.setdefault(oppscout._norm(l) + ':' + oppscout._norm(f)[:1], h)
    return out


def _blank():
    return {'PA': 0.0, 'AB': 0.0, 'H': 0.0, 'TB': 0.0, 'OB': 0.0, 'SF': 0.0, 'K': 0.0, 'HR': 0.0, 'BB': 0.0, 'HBP': 0.0,
            '1B': 0.0, '2B': 0.0, '3B': 0.0, 'n': 0}


def _add(c, res, w):
    c['PA'] += w
    c['n'] += 1
    if res not in _NOT_AB:
        c['AB'] += w
    if res in _TB:
        c['H'] += w
        c['TB'] += w * _TB[res]
        c[res] += w
    if res in ('BB', 'IBB'):
        c['BB'] += w
    if res == 'HBP':
        c['HBP'] += w
    if res in ('BB', 'IBB', 'HBP'):
        c['OB'] += w
    if res == 'SF':
        c['SF'] += w
    if res == 'K':
        c['K'] += w


def _rates(c):
    if not c['PA']:
        return None
    od = c['AB'] + c['OB'] + c['SF']
    W = bx.W
    wd = c['AB'] + c['BB'] + c['SF'] + c['HBP']
    obp = (c['H'] + c['OB']) / od if od else 0
    slg = c['TB'] / c['AB'] if c['AB'] else 0
    return {'obp': obp, 'slg': slg, 'iso': slg - (c['H'] / c['AB'] if c['AB'] else 0), 'k': c['K'] / c['PA'],
            'woba': ((W['BB'] * c['BB'] + W['HBP'] * c['HBP'] + W['1B'] * c['1B'] + W['2B'] * c['2B'] + W['3B'] * c['3B']
                      + W['HR'] * c['HR']) / wd) if wd else 0}


def _shrink(r, n, toward):
    return {k: (r[k] * n + toward[k] * BALLAST[k]) / (n + BALLAST[k]) for k in BALLAST}


def build(program, year, hand=None):
    """{'order': [{'slot', 'pos', 'name', ...}], 'bench', 'why', 'hand', 'coverage', 'games', 'through'} or None.
    hand: None (every pitcher), 'R' or 'L' (plate appearances against that throwing hand, where we know it)."""
    S = bx.season(program, year)
    games = [g for g in (S or {}).get('games', []) if int(g['date'][5:7]) < 7]       # spring only
    if not games:
        return None
    last = max(g['date'] for g in games)
    tot, split, starts, names = {}, {}, {}, {}
    known = all_pa = 0
    for g in games:
        w = 0.5 ** ((datetime.date.fromisoformat(last) - datetime.date.fromisoformat(g['date'])).days / DECAY_DAYS)
        seen = set()
        for b in g['bat']['us']:
            p = _pos_of(b.get('pos'))
            pid = bx.player_id(b['name'])
            names[pid] = bx._pretty(b['name'])
            if p and p not in seen:                    # the first player listed at a position started there
                seen.add(p)
                starts.setdefault(pid, {}).setdefault(p, 0)
                starts[pid][p] += 1
        H = _hands(g, year) if hand else {}
        import oppscout
        for ev in bx.plays(program, year, g['gid']) or []:
            if ev.get('kind') != 'pa' or ev.get('bat') != 'us' or not ev.get('res'):
                continue
            pid = bx.player_id(ev['batter'])
            _add(tot.setdefault(pid, _blank()), ev['res'], w)
            if hand:
                all_pa += 1
                h = H.get(oppscout._bx_key(ev.get('pitcher') or ''))
                if h:
                    known += 1
                    if h == hand:
                        _add(split.setdefault(pid, _blank()), ev['res'], w)
    team = _blank()
    for c in tot.values():
        for k in team:
            team[k] += c[k]
    avg = _rates(team)
    n_games = len(games)
    min_starts = max(2, min(MIN_STARTS, n_games // 6))
    pool = []
    for pid, c in tot.items():
        if c['n'] < MIN_PA:
            continue
        r = _shrink(_rates(c), c['PA'], avg)
        if hand:
            s = split.get(pid)
            r = _shrink(_rates(s), s['PA'], r) if s and s['PA'] else r
        elig = {p for p, n in (starts.get(pid) or {}).items() if n >= min_starts and p in FIELD}
        pool.append({'id': pid, 'name': names.get(pid, pid), 'pa': c['n'], 'r': r, 'elig': elig,
                     'starts': starts.get(pid) or {}, 'split_pa': (split.get(pid) or {}).get('n', 0)})
    if len(pool) < 9:
        return {'short': True, 'pool': len(pool), 'games': n_games, 'through': last, 'min_pa': MIN_PA}
    pool.sort(key=lambda x: -x['r']['woba'])
    # exact search: best total wOBA over the nine spots (8 positions + DH), each hitter at most once
    best = {0: (0.0, ())}
    for i, x in enumerate(pool):
        nxt = dict(best)
        for mask, (val, picks) in best.items():
            for j, slot in enumerate(SLOTS):
                if mask & (1 << j) or not (slot == 'DH' or slot in x['elig']):
                    continue
                m2 = mask | (1 << j)
                v2 = val + x['r']['woba']
                if m2 not in nxt or nxt[m2][0] < v2:
                    nxt[m2] = (v2, picks + ((i, slot),))
        best = nxt
    full = (1 << len(SLOTS)) - 1
    if full not in best:
        missing = [s for s in FIELD if not any(s in x['elig'] for x in pool)]
        return {'short': True, 'missing': missing, 'games': n_games, 'through': last, 'min_pa': MIN_PA, 'min_starts': min_starts}
    nine = [dict(pool[i], pos=slot) for i, slot in best[full][1]]
    order = _order(nine)
    bench = [x for x in pool if x['id'] not in {y['id'] for y in nine}][:6]
    return {'order': order, 'bench': bench, 'hand': hand, 'games': n_games, 'through': last, 'min_pa': MIN_PA,
            'min_starts': min_starts, 'coverage': (known / all_pa) if hand and all_pa else None, 'avg': avg}


def _order(nine):
    """Batting order from the nine (see the module notes), each with a one-line reason."""
    left = sorted(nine, key=lambda x: -x['r']['woba'])
    top5, rest = left[:5], left[5:]
    k_avg = sum(x['r']['k'] for x in nine) / len(nine)
    lead = max([x for x in top5 if x['r']['k'] <= k_avg] or top5, key=lambda x: x['r']['obp'])
    top5.remove(lead)
    two = max(top5, key=lambda x: x['r']['woba'])
    top5.remove(two)
    four = max(top5, key=lambda x: x['r']['iso'])
    top5.remove(four)
    three, five = sorted(top5, key=lambda x: -x['r']['woba'])
    out = [(lead, 'Best on-base among the top bats, and doesn’t strike out much'), (two, 'Best bat left: the most trips to the plate'),
           (three, 'Next-best bat'), (four, 'Most power among the top bats, with men on'), (five, 'Next-best bat behind the power')]
    out += [(x, 'In order of value') for x in rest]
    return [dict(x, slot=i + 1, why=w) for i, (x, w) in enumerate(out)]
