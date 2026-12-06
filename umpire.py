"""Home plate umpire reports (staff only). Grades every taken pitch (a called ball or called strike) against the rule-book zone using Trackman's plate
location, keeps the umpire's name on the game's pitches, and rolls the games up per umpire so a coach can see if he is historically pitcher or hitter friendly.

The zone is fixed (no batter height in the data): 17 in. plate, 1.5 to 3.5 ft high, widened by the ball's radius so a pitch that touches it is a strike.
Calls within an inch of the edge are never counted as misses. Trackman location is good to about an inch, so those are coin flips.

Run impact (Dec 2026): each missed call is worth the change in the batter's expected runs between the count the right call would have
made and the count the umpire made (a 3-2 pitch called a strike instead of ball four is worth far more than 0-0). The count values come
from our own tracked college pitches (count_values), not MLB tables; they use the count alone, not the bases and outs.
Where he misses (edges): each miss is put on the edge it was nearest (high, low, or the inside or outside edge for that batter's side),
so a staff can see "gives the low strike" rather than only "pitcher friendly"."""
import datetime
import json
import os
import re

import cache
import gamereport as gr
import github_sync
import outings as outings_mod
import store

HALF = 17 / 24 + 0.121          # ft from the middle of the plate to the edge a ball can touch
BOT, TOP = 1.5 - 0.121, 3.5 + 0.121
MARGIN = 1 / 12                 # ft; calls this close to the edge are not counted as misses
MIN_GAMES, MIN_CALLS, LEAN = 2, 150, 1.5     # needed before a lean is stated; net extra strikes per 100 calls that counts as a lean


def clean(name):
    return re.sub(r'\s+', ' ', (name or '').strip())[:60]


def key(name):
    return re.sub(r'[^a-z0-9]+', ' ', clean(name).lower()).strip()


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- run value of a count, from our own tracked pitches
WOBA_SCALE = 1.20              # linear weights (boxscores.W, wOBA scale) to runs above an out
PRIOR_PITCHES = 60             # each count's pitch mix is pulled toward the all-count mix by this many pitches
PRIOR_BIP, PRIOR_BIP_V = 100, 0.33     # a ball in play is worth about a third of a run above an out before our data says otherwise


def _pitch_kind(r):
    pc = (r.get('PitchCall') or '').strip()
    if pc.startswith('Ball'):
        return 'b'
    if pc in ('StrikeCalled', 'StrikeSwinging'):
        return 's'
    if pc.startswith('Foul'):
        return 'f'
    if pc == 'InPlay':
        return 'ip'
    if pc == 'HitByPitch':
        return 'hbp'
    return None


def _solve(mix, v_ip, v_bb, v_hbp):
    """mix[(b, s)] = {'b','s','f','ip','hbp'} shares. Returns {(b, s): expected runs above an out for the batter from this count}."""
    V = {}
    for b in range(3, -1, -1):
        for s in range(2, -1, -1):
            p = mix[(b, s)]
            vb = v_bb if b == 3 else V[(b + 1, s)]
            rest = p['ip'] * v_ip + p['hbp'] * v_hbp
            if s == 2:                                   # a foul with two strikes keeps the count; a strike ends it (0)
                V[(b, s)] = (p['b'] * vb + rest) / max(1 - p['f'], 0.05)
            else:
                V[(b, s)] = p['b'] * vb + (p['s'] + p['f']) * V[(b, s + 1)] + rest
    return V


@cache.memo
def count_values():
    """{'v': {(balls, strikes): runs}, 'bb', 'k': 0, 'pitches', 'bip'}: the batter's expected runs (above an out) from each count, from every
    tracked college pitch in the app (all programs, demo left out): how often each count's pitch is a ball, strike, foul or ball in play,
    and what a ball in play is worth."""
    import boxscores
    import runenv
    import war
    W = boxscores.W
    tally = {(b, s): {'b': 0, 's': 0, 'f': 0, 'ip': 0, 'hbp': 0} for b in range(4) for s in range(3)}
    bip_n, bip_v = 0, 0.0
    try:
        rows = runenv._rows()
    except Exception:
        rows = []
    for _d, r in rows:
        k = _pitch_kind(r)
        if not k:
            continue
        try:
            b, s = int(float(r.get('Balls') or 0)), int(float(r.get('Strikes') or 0))
        except (TypeError, ValueError):
            continue
        if not (0 <= b <= 3 and 0 <= s <= 2):
            continue
        tally[(b, s)][k] += 1
        if k == 'ip':
            end = war._pa_end(r)
            if end and end != 'BIP':
                bip_n += 1
                bip_v += W.get(end, 0.0) / WOBA_SCALE
    tot = {k: sum(t[k] for t in tally.values()) for k in ('b', 's', 'f', 'ip', 'hbp')}
    n_all = sum(tot.values())
    base = {k: (tot[k] / n_all if n_all else d) for k, d in (('b', .37), ('s', .30), ('f', .17), ('ip', .15), ('hbp', .01))}
    mix = {}
    for c, t in tally.items():
        n = sum(t.values())
        mix[c] = {k: (t[k] + PRIOR_PITCHES * base[k]) / (n + PRIOR_PITCHES) for k in base}
    v_ip = (bip_v + PRIOR_BIP * PRIOR_BIP_V) / (bip_n + PRIOR_BIP)
    v_bb, v_hbp = W['BB'] / WOBA_SCALE, W['HBP'] / WOBA_SCALE
    return {'v': _solve(mix, v_ip, v_bb, v_hbp), 'bb': v_bb, 'k': 0.0, 'pitches': n_all, 'bip': bip_n}


def call_value(balls, strikes, CV=None):
    """Runs the batter gains when a pitch at this count is called a ball rather than a strike (always > 0)."""
    CV = CV or count_values()
    b, s = min(max(int(balls), 0), 3), min(max(int(strikes), 0), 2)
    after_ball = CV['bb'] if b == 3 else CV['v'][(b + 1, s)]
    after_strike = CV['k'] if s == 2 else CV['v'][(b, s + 1)]
    return max(after_ball - after_strike, 0.0)


# ---------------------------------------------------------------- where the misses are
EDGES = ('high', 'low', 'in_R', 'out_R', 'in_L', 'out_L', 'side')
EDGE_NAMES = {'high': 'Top of the zone', 'low': 'Bottom of the zone', 'in_R': 'Inside to righties', 'out_R': 'Outside to righties',
              'in_L': 'Inside to lefties', 'out_L': 'Outside to lefties', 'side': 'Corners (batter side not recorded)'}
_GIVE = {'high': 'Gives the high strike', 'low': 'Gives the low strike', 'in_R': 'Gives the inside corner to righties',
         'out_R': 'Gives the outside corner to righties', 'in_L': 'Gives the inside corner to lefties', 'out_L': 'Gives the outside corner to lefties',
         'side': 'Wide on the corners'}
_TAKE = {'high': 'Takes away the high strike', 'low': 'Takes away the low strike', 'in_R': 'Squeezes the inside corner to righties',
         'out_R': 'Squeezes the outside corner to righties', 'in_L': 'Squeezes the inside corner to lefties', 'out_L': 'Squeezes the outside corner to lefties',
         'side': 'Tight on the corners'}
EDGE_MIN, EDGE_NET = 3, 3        # a tendency needs this many net misses on one edge, and twice as many one way as the other


def _edge(x, z, strike, side):
    """The edge a missed call sits on. Trackman's PlateLocSide is positive toward the right-handed hitter (see zone_svg)."""
    if strike:          # called a strike outside the zone: the edge it is furthest past
        out = {'side': abs(x) - HALF, 'low': BOT - z, 'high': z - TOP}
    else:               # called a ball inside the zone: the edge it is closest to
        out = {'side': -(HALF - abs(x)), 'low': -(z - BOT), 'high': -(TOP - z)}
    e = max(out, key=out.get)
    if e != 'side':
        return e
    hand = {'Right': 'R', 'Left': 'L'}.get((side or '').strip())
    if not hand:
        return 'side'
    inside = (x > 0) if hand == 'R' else (x < 0)
    return ('in_' if inside else 'out_') + hand


def tendencies(edges):
    """Plain lines from {edge: {'ms', 'mb'}}: where an umpire gives strikes or takes them away."""
    out = []
    for e in EDGES:
        t = edges.get(e) or {}
        ms, mb = t.get('ms', 0), t.get('mb', 0)
        if ms - mb >= EDGE_NET and ms >= 2 * mb and ms >= EDGE_MIN:
            out.append({'txt': _GIVE[e], 'tone': 'pit', 'n': ms, 'other': mb, 'edge': e})
        elif mb - ms >= EDGE_NET and mb >= 2 * ms and mb >= EDGE_MIN:
            out.append({'txt': _TAKE[e], 'tone': 'hit', 'n': mb, 'other': ms, 'edge': e})
    out.sort(key=lambda t: -(t['n'] - t['other']))
    for tone, txt in (('pit', 'Big zone all around: gives strikes off every edge'), ('hit', 'Small zone all around: takes strikes away on every edge')):
        if sum(t['tone'] == tone for t in out) >= 4 and not any(t['tone'] != tone for t in out):
            return [{'txt': txt, 'tone': tone, 'n': sum(t['n'] for t in out), 'other': sum(t['other'] for t in out), 'edge': 'all'}]
    return out[:3]


def _edge_rows(edges):
    return [{'edge': e, 'name': EDGE_NAMES[e], 'ms': (edges.get(e) or {}).get('ms', 0), 'mb': (edges.get(e) or {}).get('mb', 0)}
            for e in EDGES if (edges.get(e) or {}).get('ms') or (edges.get(e) or {}).get('mb')]


def grade(items):
    """items = game rows ([{'r','pit'}]). Returns counts and the plotted calls. Verdicts: ok, border (too close to call, counted correct), ms = strike called that
    was a ball, mb = ball called that was a strike."""
    calls, c = [], {'calls': 0, 'cs': 0, 'ms': 0, 'mb': 0, 'us_for': 0, 'us_against': 0,
                    'rv_pit': 0.0, 'rv_hit': 0.0, 'rv_for': 0.0, 'rv_against': 0.0, 'edges': {}}
    CV = count_values()
    for it in items:
        r = it['r']
        pc = (r.get('PitchCall') or '').strip()
        if pc not in ('StrikeCalled', 'BallCalled'):
            continue
        if (r.get('PitchLocationConfidence') or 'High').strip().lower() == 'low':
            continue
        x, z = _f(r.get('PlateLocSide')), _f(r.get('PlateLocHeight'))
        if x is None or z is None:
            continue
        d = max(abs(x) - HALF, BOT - z, z - TOP)        # > 0 outside the zone, < 0 inside
        strike = pc == 'StrikeCalled'
        v = 'ok'
        if strike and d > MARGIN:
            v = 'ms'
        elif not strike and d < -MARGIN:
            v = 'mb'
        elif abs(d) <= MARGIN:
            v = 'border'
        c['calls'] += 1
        c['cs'] += strike
        runs, edge = 0.0, None
        try:
            balls, strikes = int(float(r.get('Balls') or 0)), int(float(r.get('Strikes') or 0))
        except (TypeError, ValueError):
            balls, strikes = 0, 0
        if v in ('ms', 'mb'):
            c[v] += 1
            pitching = it.get('pit') == 'us'             # a missed ball hurts the pitching team, a missed strike the batting team
            hurts_us = (v == 'mb') == pitching
            c['us_against' if hurts_us else 'us_for'] += 1
            runs = call_value(balls, strikes, CV)
            c['rv_pit' if v == 'ms' else 'rv_hit'] += runs
            c['rv_against' if hurts_us else 'rv_for'] += runs
            edge = _edge(x, z, strike, r.get('BatterSide'))
            c['edges'].setdefault(edge, {'ms': 0, 'mb': 0})[v] += 1
        calls.append({'x': -x, 'z': z, 'strike': strike, 'v': v, 'pitcher': r.get('Pitcher') or '', 'batter': r.get('Batter') or '',
                      'count': f"{balls}-{strikes}", 'inn': r.get('Inning') or '', 'top': (r.get('Top/Bottom') or '').strip().lower().startswith('t'),
                      'runs': runs, 'edge': edge, 'us_pitching': it.get('pit') == 'us',
                      'hurts_us': (v in ('ms', 'mb')) and ((v == 'mb') == (it.get('pit') == 'us'))})
    big = sorted((cl for cl in calls if cl['v'] in ('ms', 'mb') and cl['runs'] > 0), key=lambda cl: -cl['runs'])[:3]
    for i, cl in enumerate(big, 1):
        cl['rank'] = i
    c['big'] = big
    c['rv_net_us'] = c['rv_for'] - c['rv_against']
    c['edge_rows'] = _edge_rows(c['edges'])
    c['tend'] = tendencies(c['edges'])
    c['miss'] = c['ms'] + c['mb']
    c['acc'] = (c['calls'] - c['miss']) / c['calls'] * 100 if c['calls'] else None
    c['net100'] = (c['ms'] - c['mb']) / c['calls'] * 100 if c['calls'] else None      # > 0: more extra strikes than extra balls
    return c, calls


def lean(games, calls, net100):
    if games < MIN_GAMES or calls < MIN_CALLS or net100 is None:
        return 'Not enough games yet', 'early'
    if net100 >= LEAN:
        return 'Leans pitcher friendly', 'pit'
    if net100 <= -LEAN:
        return 'Leans hitter friendly', 'hit'
    return 'Calls it evenly', 'even'


def game_umpire(items):
    for it in items:
        n = clean(it['r'].get('Umpire'))
        if n:
            return n
    return ''


def set_umpire(program, gid, name):
    """Stamps (or clears, with an empty name) the umpire on every stored pitch of one game. Returns the number of pitches changed, or None for an unknown game."""
    gm = gr.collect(program).get(gid)
    if not gm:
        return None
    name = clean(name)
    date = gm['date']
    uids = {(x['slug'], x['r'].get('PitchUID') or '', x['r'].get('PitchNo')) for x in gm['rows']}
    n = 0
    for slug, _side, data in gr._our_files(program):
        hit = 0
        for o in data.get('outings', []):
            if o['date'][:10] != date:
                continue
            for r in o['rows']:
                if (slug, r.get('PitchUID') or '', r.get('PitchNo')) in uids:
                    if name:
                        r['Umpire'] = name
                    else:
                        r.pop('Umpire', None)
                    hit += 1
        if hit:
            outings_mod._save(slug, data)
            n += hit
    return n


@cache.memo
def ledger(program):
    """{'umps': [{'name','games':[...],'calls','miss','acc','ms','mb','net100','lean','tone'}], 'none': [games without a name]}. Newest games first."""
    by, none = {}, []
    for gid, gm in sorted(gr.collect(program).items(), key=lambda kv: kv[1]['date'], reverse=True):
        c, _calls = grade(gm['rows'])
        if not c['calls']:
            continue
        g = {'gid': gid, 'date': gm['date'], 'opp': gm['opp'], **{k: v for k, v in c.items() if k not in ('big', 'edge_rows', 'tend')}}
        nm = game_umpire(gm['rows'])
        if not nm:
            none.append(g)
            continue
        u = by.setdefault(key(nm), {'name': nm, 'games': []})
        u['games'].append(g)
    umps = []
    for u in by.values():
        gs = u['games']
        t = {k: sum(g[k] for g in gs) for k in ('calls', 'ms', 'mb', 'rv_pit', 'rv_hit')}
        edges = {}
        for g in gs:
            for e, v in g['edges'].items():
                d = edges.setdefault(e, {'ms': 0, 'mb': 0})
                d['ms'] += v['ms']
                d['mb'] += v['mb']
        t['edges'], t['edge_rows'] = edges, _edge_rows(edges)
        t['tend'] = tendencies(edges) if len(gs) >= MIN_GAMES else []
        t['runs_pg'] = (t['rv_pit'] + t['rv_hit']) / len(gs)          # runs moved by missed calls per game, either way
        t['net_pg'] = (t['rv_pit'] - t['rv_hit']) / len(gs)           # > 0: toward the pitchers
        t['miss'] = t['ms'] + t['mb']
        t['acc'] = (t['calls'] - t['miss']) / t['calls'] * 100
        t['net100'] = (t['ms'] - t['mb']) / t['calls'] * 100
        t['lean'], t['tone'] = lean(len(gs), t['calls'], t['net100'])
        umps.append({**u, **t})
    umps.sort(key=lambda u: (-len(u['games']), u['name'].lower()))
    return {'umps': umps, 'none': none}


@cache.memo
def names(program):
    return sorted({clean(x['r'].get('Umpire')) for gm in gr.collect(program).values() for x in gm['rows'] if clean(x['r'].get('Umpire'))}, key=str.lower)


def zone_svg(calls, w=360):
    """Catcher's view of the plate: Trackman's PlateLocSide is positive toward the right-handed hitter, so x is flipped (checked against hit-by-pitches) and the RHH side draws on the left. Light dots are correct calls; red = strike called outside the zone, blue = ball called inside it."""
    X0, X1, Z0, Z1 = -1.75, 1.75, 0.0, 4.4
    h = round(w * (Z1 - Z0) / (X1 - X0))
    sx, sz = w / (X1 - X0), h / (Z1 - Z0)
    px = lambda x: (x - X0) * sx
    pz = lambda z: h - (z - Z0) * sz
    s = [f'<svg viewBox="0 0 {w} {h}" width="100%" style="max-width:{w}px;display:block;" role="img" aria-label="Called pitches against the strike zone">',
         f'<rect x="{px(-HALF):.1f}" y="{pz(TOP):.1f}" width="{(2 * HALF) * sx:.1f}" height="{(TOP - BOT) * sz:.1f}" fill="none" stroke="#9aa3aa" stroke-width="1" stroke-dasharray="4 3"/>',
         f'<rect x="{px(-17 / 24):.1f}" y="{pz(3.5):.1f}" width="{(17 / 12) * sx:.1f}" height="{2 * sz:.1f}" fill="#f7f6f2" fill-opacity=".6" stroke="#22303a" stroke-width="1.6"/>',
         f'<path d="M{px(-17 / 24):.1f} {pz(0.8):.1f}L{px(17 / 24):.1f} {pz(0.8):.1f}L{px(17 / 24):.1f} {pz(0.5):.1f}L{px(0):.1f} {pz(0.15):.1f}L{px(-17 / 24):.1f} {pz(0.5):.1f}Z" fill="#fff" stroke="#22303a" stroke-width="1.6" stroke-linejoin="round"/>']
    for order in ('ok', 'border', 'ms', 'mb'):
        for c in calls:
            if c['v'] != order:
                continue
            col, rad, op = {'ok': ('#aab4ba', 3, .55), 'border': ('#aab4ba', 3, .55), 'ms': ('#c0392b', 6, .95), 'mb': ('#2a6fb0', 6, .95)}[order]
            what = ('Strike called' if c['strike'] else 'Ball called') + {'ms': ', outside the zone', 'mb': ', inside the zone'}.get(order, '')
            who = ' &middot; '.join(x for x in (f"{c['pitcher']} to {c['batter']}" if c['pitcher'] or c['batter'] else '', f"{c['count']} count") if x)
            runs = f" Worth {c['runs']:.2f} runs." if c.get('runs') else ''
            s.append(f'<circle cx="{px(c["x"]):.1f}" cy="{pz(c["z"]):.1f}" r="{rad}" fill="{col}" fill-opacity="{op}"><title>{what}. {who}.{runs}</title></circle>')
    for c in calls:                                  # the costliest misses carry their number from the list beside the map
        if c.get('rank'):
            s.append(f'<circle cx="{px(c["x"]):.1f}" cy="{pz(c["z"]):.1f}" r="9" fill="none" stroke="#22303a" stroke-width="1.5"/>'
                     f'<text x="{px(c["x"]) + 11:.1f}" y="{pz(c["z"]) - 7:.1f}" font-size="11" font-weight="700" fill="#22303a" font-family="Barlow,sans-serif">{c["rank"]}</text>')
    lab = 'font-size="11" fill="#6b7680" font-family="Barlow,sans-serif"'
    s.append(f'<text x="{w / 2:.0f}" y="14" text-anchor="middle" {lab} font-weight="700">CATCHER\'S VIEW</text>'
             f'<text x="6" y="14" {lab}>&#9664; 3B (RHH)</text><text x="{w - 6}" y="14" text-anchor="end" {lab}>1B (LHH) &#9654;</text>')
    s.append('</svg>')
    return ''.join(s)


# ---------------------------------------------------------------- the plate umpire for an upcoming game (set on the season scouting report)
SERIES_PATH = os.path.join(store.DATA_DIR, 'series_umpires.json')


def _series_load():
    try:
        with open(SERIES_PATH, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def series_for(program, team):
    """{game date 'YYYY-MM-DD': umpire name} for one opponent's upcoming games."""
    return dict(((_series_load().get(program) or {}).get(team) or {}))


def series_set(program, team, date, name):
    """Sets (or clears, with an empty name) the plate umpire for one upcoming game. Past dates are dropped as it saves."""
    datetime.date.fromisoformat(date)
    d = _series_load()
    games = d.setdefault(program, {}).setdefault(team, {})
    name = clean(name)
    if name:
        games[date] = name
    else:
        games.pop(date, None)
    today = datetime.date.today().isoformat()
    for t in list(d[program]):
        d[program][t] = {k: v for k, v in d[program][t].items() if k >= today}
        if not d[program][t]:
            d[program].pop(t)
    if not d[program]:
        d.pop(program)
    body = json.dumps(d, separators=(',', ':'), ensure_ascii=False, sort_keys=True)
    os.makedirs(os.path.dirname(SERIES_PATH), exist_ok=True)
    github_sync.atomic_write(SERIES_PATH, body)
    github_sync.put_file('data/series_umpires.json', body.encode('utf-8'))


def history(program, name):
    """This program's ledger entry for one umpire, or None when no game with him is on file."""
    k = key(name)
    return next((u for u in ledger(program)['umps'] if key(u['name']) == k), None) if k else None


def series(program, team, upcoming):
    """[{'date', 'pretty', 'name', 'hist'}] for the upcoming games with this opponent."""
    S = series_for(program, team)
    return [{'date': g['date'], 'pretty': g.get('pretty'), 'name': S.get(g['date'], ''), 'hist': history(program, S.get(g['date'], ''))} for g in upcoming]
