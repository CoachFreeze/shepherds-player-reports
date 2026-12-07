"""Team identity: one season graded against the Division-level team-seasons we hold (every scheduled opponent's 2025 and 2026
stat sheets, plus the program's own box scores). Letter grades from percentiles, a one-line label, strength and concern chips,
returning production and short written reads. Built from the sources each time; nothing stored.

Preview (Dec 2026): rendered at /team/<program>/identity for a program with box scores in data/sources.json."""
import boxscores
import oppscout

# label, key, higher is better (+1) or worse (-1), format, what it measures
CATS = [('Offense', 'ops', 1, 'f3', 'OPS'), ('Power', 'iso', 1, 'f3', 'ISO'), ('Contact', 'k', -1, 'pct', 'hitter K%'),
        ('Plate discipline', 'bb', 1, 'pct', 'hitter BB%'), ('Run game', 'sb_g', 1, 'f2', 'steals per game'),
        ('Run prevention', 'era', -1, 'f2', 'ERA'), ('Strikeouts', 'pk', 1, 'pct', 'pitcher K%'),
        ('Strike throwing', 'pbb', -1, 'pct', 'pitcher BB%'), ('Staff depth', 'depth', 1, 'i0', 'arms with 20+ IP'),
        ('Defense', 'fld', 1, 'f3', 'fielding %')]
HIT = ('ops', 'iso', 'k', 'bb', 'sb_g')
GRADES = [(95, 'A+'), (88, 'A'), (80, 'A-'), (72, 'B+'), (63, 'B'), (55, 'B-'), (46, 'C+'), (38, 'C'), (30, 'C-'), (15, 'D'), (0, 'F')]
# the label: the best hitting category and the best pitching category, each when it is at least the 60th percentile
NAMES = {'ops': 'Run-scoring lineup', 'iso': 'Slug-first lineup', 'k': 'Contact lineup', 'bb': 'Patient lineup', 'sb_g': 'Pressure on the bases',
         'era': 'run-prevention staff', 'pk': 'swing-and-miss staff', 'pbb': 'strike-throwing staff', 'depth': 'deep staff', 'fld': 'clean defense'}
GONE_CLS = ('sr', 'gr', '5th', '6th')


def grade(p):
    return next(g for cut, g in GRADES if p >= cut)


def _rates(T, E, depth, g):
    b, p, f = T['bat']['team'], T['pit']['team'], T['fld']['team']
    B, P = oppscout.bat_line(b, E), oppscout.pit_line(p, E)
    po, a, e = (oppscout._n(f, k) for k in ('PO', 'A', 'E'))
    fld = f.get('FLD%') or ((po + a) / (po + a + e) if (po + a + e) else None)
    return {'ops': (B['OBP'] or 0) + (B['SLG'] or 0) if B['AB'] else None, 'iso': B['ISO'], 'k': B['K%'], 'bb': B['BB%'],
            'sb_g': B['SB'] / g if g else None, 'era': P['ERA'], 'pk': P['K%'], 'pbb': P['BB%'], 'depth': depth, 'fld': fld,
            'g': g, 'rs': oppscout._n(b, 'R'), 'ra': oppscout._n(T['bat']['opp'], 'R'), 'avg': B['AVG'], 'obp': B['OBP'], 'slg': B['SLG'],
            'hr': B['HR'], 'sb': B['SB'], 'whip': P['WHIP'], 'fip': P['FIP']}


def _spring(program, year):
    """The program's spring games of one season from its box scores (fall games, July on, never count)."""
    return [gm for gm in (boxscores.stored_season_raw(program, year) or {}).get('games') or []
            if (gm.get('date') or '')[:4] == str(year) and int((gm.get('date') or '0000-12')[5:7]) < 7]


def _own_totals(games):
    """Team totals in the opponents' stat-sheet shape, summed from box scores."""
    bk = ('AB', 'R', 'H', 'RBI', '2B', '3B', 'HR', 'BB', 'SB', 'CS', 'HBP', 'SH', 'SF', 'SO', 'GDP', 'PO', 'A')
    us, opp = dict.fromkeys(bk, 0), dict.fromkeys(bk, 0)
    outs = er = wp = e = 0
    for gm in games:
        for side, t in (('us', us), ('opp', opp)):
            for r in gm['bat'][side]:
                for k in bk:
                    t[k] += r.get(k) or 0
        for r in gm['pit']['us']:
            outs, er, wp = outs + (r.get('IP') or 0), er + (r.get('ER') or 0), wp + (r.get('WP') or 0)
        e += ((gm.get('rhe') or {}).get('us') or {}).get('E') or 0
    n = len(games)
    us.update(GP=n, ATT=us['SB'] + us['CS'])
    opp.update(GP=n)
    pit = {k: opp[k] for k in ('AB', 'H', 'BB', 'HBP', 'SO', 'HR', '2B', '3B')}
    pit.update(IP=f'{outs // 3}.{outs % 3}', ER=er, WP=wp, SFA=opp['SF'], SHA=opp['SH'], R=opp['R'])
    return {'bat': {'team': us, 'opp': opp}, 'pit': {'team': pit}, 'fld': {'team': {'PO': us['PO'], 'A': us['A'], 'E': e}}}


def _pool(level, skip=None):
    """[(team, year, rates)] for every opponent season at this level."""
    out = []
    for k, d in oppscout._load_all().items():
        if d.get('level') != level or k == skip:
            continue
        for y, S in (d.get('seasons') or {}).items():
            T = S.get('totals') or {}
            if not ((T.get('bat') or {}).get('team') and (T.get('pit') or {}).get('team')):
                continue
            E = oppscout.env(int(y))
            g = oppscout._n(T['bat']['team'], 'GP') or len(S.get('games') or []) or 1
            depth = sum(1 for r in S.get('pit') or [] if oppscout._outs(r.get('IP')) >= 60 and 'total' not in (r.get('name') or '').lower())
            T = {'bat': T['bat'], 'pit': T['pit'], 'fld': T.get('fld') or {'team': {}}}
            out.append((k, int(y), _rates(T, E, depth, g)))
    return out


def _pct(v, arr, sign):
    """Share of the pool this value beats (ties count half), 0-100, oriented so higher is better."""
    if v is None or not arr:
        return None
    below = sum(1 for a in arr if (a < v if sign > 0 else a > v))
    same = sum(1 for a in arr if a == v)
    return 100 * (below + .5 * same) / len(arr)


def _join(names):
    return ', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else (names[0] if names else '')


def build(program, year):
    src = boxscores.PROGRAMS.get(program) or {}
    level = src.get('level') or 'D1'
    games = _spring(program, year)
    if not games:
        return None
    L = boxscores.season_lines(program, year) or {'bat': [], 'pit': []}
    depth = sum(1 for x in L['pit'] if (x.get('IP') or 0) >= 60)
    me = _rates(_own_totals(games), oppscout.env(year), depth, len(games))
    pool = _pool(level)
    cats = []
    for lab, key, sign, f, what in CATS:
        arr = [r[key] for _, _, r in pool if r[key] is not None]
        p = _pct(me[key], arr, sign)
        cats.append({'label': lab, 'key': key, 'v': me[key], 'txt': oppscout._fmt(me[key], f), 'what': what,
                     'pct': p, 'grade': grade(p) if p is not None else '–', 'hit': key in HIT})
    C = {c['key']: c for c in cats if c['pct'] is not None}
    hit = [C[k] for k in HIT if k in C]
    pit = [C[k] for k in C if k not in HIT]
    side = lambda xs: sum(c['pct'] for c in xs) / len(xs) if xs else None
    oh, op = side(hit), side(pit)
    overall = (oh + op) / 2 if oh is not None and op is not None else None

    bh, bp = max(hit, key=lambda c: c['pct'], default=None), max(pit, key=lambda c: c['pct'], default=None)
    parts = [NAMES[c['key']] for c in (bh, bp) if c and c['pct'] >= 60]
    if len(parts) == 2:
        label = f"{parts[0]}, {parts[1]}"
    elif parts:
        label = parts[0][:1].upper() + parts[0][1:]
    else:
        label = 'Searching for an identity'

    # who is likely back: no 2027 roster yet, so everyone but seniors and grad students (the next roster replaces this guess)
    cls = {}
    for r in oppscout._load_all().get(program, {}).get('current_roster', {}).get('players') or []:
        cls[boxscores.player_id(r['name'])] = r.get('cls') or ''
    roster = boxscores.roster(program)
    for pid, v in (roster or {}).items():
        c = (v.get('years') or {}).get(str(year), {}).get('cls')
        if c:
            cls.setdefault(pid, c)
    gone = lambda pid: (cls.get(pid) or '').lower().lstrip('r-').rstrip('.').startswith(GONE_CLS)
    pa = sum(x['PA'] for x in L['bat']) or 1
    ip = sum(x['IP'] for x in L['pit']) or 1
    back_b = sorted((x for x in L['bat'] if not gone(x['id'])), key=lambda x: -x['PA'])
    back_p = sorted((x for x in L['pit'] if not gone(x['id'])), key=lambda x: -x['IP'])
    gone_b = sorted((x for x in L['bat'] if gone(x['id'])), key=lambda x: -x['PA'])
    gone_p = sorted((x for x in L['pit'] if gone(x['id'])), key=lambda x: -x['IP'])
    ret = {'pa': sum(x['PA'] for x in back_b) / pa, 'ip': sum(x['IP'] for x in back_p) / ip,
           'hr': sum(x.get('HR') or 0 for x in back_b), 'hr_all': sum(x.get('HR') or 0 for x in L['bat']),
           'bats': [x['name'] for x in back_b[:3]], 'arms': [x['name'] for x in back_p[:3]],
           'lost_b': [x['name'] for x in gone_b[:3]], 'lost_p': [x['name'] for x in gone_p[:3]], 'known': bool(cls)}

    chips = [(c['label'], 'up') for c in sorted(C.values(), key=lambda c: -c['pct']) if c['pct'] >= 75][:4]
    chips += [(c['label'], 'dn') for c in sorted(C.values(), key=lambda c: c['pct']) if c['pct'] <= 25][:3]
    if ret['pa'] < .5:
        chips.append(('Lineup spots open', 'dn'))
    if ret['ip'] < .5:
        chips.append(('Innings to replace', 'dn'))

    worked, focus, nxt = [], [], []
    team = src.get('label') or program
    W_ = {'ops': f"The lineup scored: a {C['ops']['txt'] if 'ops' in C else ''} OPS, better than most {level} teams we track.",
          'iso': 'Real extra-base damage up and down the order.', 'k': 'Hitters put the ball in play and made defenses work.',
          'bb': 'At-bats were disciplined: walks kept innings alive.', 'sb_g': 'The run game was a weapon, taking bases on the way to runs.',
          'era': 'The staff kept games close and gave the lineup a chance most nights.', 'pk': 'The staff missed bats and finished hitters.',
          'pbb': 'Pitchers threw strikes and rarely gave away free bases.', 'depth': 'Innings were spread across a deep group of arms.',
          'fld': 'The defense was clean and made the routine plays.'}
    F_ = {'ops': 'Run scoring sat near the bottom of the group: the lineup needs more traffic and more damage.',
          'iso': 'Little extra-base power, so innings needed three or four hits to score.',
          'k': 'Too many strikeouts: at-bats ended without putting pressure on the defense.',
          'bb': 'Few walks: the lineup let pitchers work ahead.', 'sb_g': 'Little pressure on the bases.',
          'era': 'Runs came too easily against the staff.', 'pk': 'The staff pitched to contact without the stuff to miss bats.',
          'pbb': 'Walks gave opponents free baserunners.', 'depth': 'Too few arms carried real innings.',
          'fld': 'Errors gave away extra outs.'}
    N_ = {'ops': 'Build a lineup that creates traffic: on-base first, then damage.', 'iso': 'Add a bat or two who can change a game with one swing.',
          'k': 'Make contact a priority in two-strike at-bats and in the lineup you pick.', 'bb': 'Work counts: make pitchers come into the zone.',
          'sb_g': 'Add speed and use it: steals and first-to-third turn singles into runs.',
          'era': 'Settle the weekend rotation first, then the late innings.', 'pk': 'Find a putaway pitch for the top arms.',
          'pbb': 'Get ahead: first-pitch strikes and fewer three-ball counts.', 'depth': 'Develop two or three more arms who can carry innings.',
          'fld': 'Tighten the infield: routine plays decide close games.'}
    for c in sorted(C.values(), key=lambda c: -c['pct']):
        if c['pct'] >= 60 and len(worked) < 4:
            worked.append(W_[c['key']])
    for c in sorted(C.values(), key=lambda c: c['pct']):
        if c['pct'] <= 35 and len(focus) < 4:
            focus.append(F_[c['key']])
            if len(nxt) < 3:
                nxt.append(N_[c['key']])
    if ret['pa'] < .6:
        focus.append(f"{100 * ret['pa']:.0f}% of last spring's plate appearances are likely back, so lineup spots are open.")
    if ret['ip'] < .6:
        focus.append(f"{100 * ret['ip']:.0f}% of last spring's innings are likely back: the mound has the most to replace.")

    rs, ra, g = me['rs'], me['ra'], me['g']
    p = oppscout._pythag(rs, ra, g)
    w = sum(1 for gm in games if gm['us'] > gm['them'])
    l = sum(1 for gm in games if gm['us'] < gm['them'])
    return {'program': program, 'label': team, 'year': year, 'level': level, 'n_pool': len(pool),
            'n_teams': len({k for k, _, _ in pool}), 'years': sorted({y for _, y, _ in pool}),
            'overall': overall, 'grade': grade(overall) if overall is not None else '–', 'off': oh, 'off_g': grade(oh) if oh is not None else '–',
            'pit': op, 'pit_g': grade(op) if op is not None else '–', 'label_txt': label, 'chips': chips, 'cats': cats,
            'ret': ret, 'worked': worked, 'focus': focus, 'next': nxt,
            'rec': (w, l), 'rd': rs - ra, 'rs': rs, 'ra': ra, 'xw': round(p * (w + l)) if p else None, 'g': g, 'me': me,
            'snap': [('OPS', C['ops']['txt'] if 'ops' in C else '–'), ('AVG/OBP/SLG', '/'.join(oppscout._fmt(me[k], 'f3') for k in ('avg', 'obp', 'slg'))),
                     ('HR', me['hr']), ('SB', me['sb']), ('ERA', C['era']['txt'] if 'era' in C else '–'), ('WHIP', oppscout._fmt(me['whip'], 'f2'))]}
