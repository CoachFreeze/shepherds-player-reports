"""Team identity: one season graded against the Division-level team-seasons we hold (every scheduled opponent's 2025 and 2026
stat sheets, plus the program's own box scores). Letter grades from percentiles, a one-line label, strength and concern chips,
returning production and short written reads. Built from the sources each time; nothing stored.

Shown at the top of Season Stats (the program's own season, from its box scores: `build`) and on an opponent's season report
Overview tab (from the school's stat sheet: `for_opponent`, written as how to beat them)."""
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


def _opp_rates(d, y):
    """Rates for one opponent season from its stat sheet, or None without team totals."""
    S = (d.get('seasons') or {}).get(str(y)) or {}
    T = S.get('totals') or {}
    if not ((T.get('bat') or {}).get('team') and (T.get('pit') or {}).get('team')):
        return None
    g = oppscout._n(T['bat']['team'], 'GP') or len(S.get('games') or []) or 1
    depth = sum(1 for r in S.get('pit') or [] if oppscout._outs(r.get('IP')) >= 60 and 'total' not in (r.get('name') or '').lower())
    return _rates({'bat': T['bat'], 'pit': T['pit'], 'fld': T.get('fld') or {'team': {}}}, oppscout.env(int(y)), depth, g)


def _pool(level, skip=None):
    """[(team, year, rates)] for every opponent season at this level, leaving out `skip` (team, year): the season being graded."""
    out = []
    for k, d in oppscout._load_all().items():
        if d.get('level') != level:
            continue
        for y in d.get('seasons') or {}:
            if (k, int(y)) == skip:
                continue
            r = _opp_rates(d, y)
            if r:
                out.append((k, int(y), r))
    return out


def _pct(v, arr, sign):
    """Share of the pool this value beats (ties count half), 0-100, oriented so higher is better."""
    if v is None or not arr:
        return None
    below = sum(1 for a in arr if (a < v if sign > 0 else a > v))
    same = sum(1 for a in arr if a == v)
    return 100 * (below + .5 * same) / len(arr)


# What each category says, three ways: our own season (worked / focus / next step) and an opponent's (dangerous / attack them)
WORKED = {'ops': 'The lineup scored: a {txt} OPS, better than most {level} teams we hold.', 'iso': 'Real extra-base damage up and down the order.',
          'k': 'Hitters put the ball in play and made defenses work.', 'bb': 'At-bats were disciplined: walks kept innings alive.',
          'sb_g': 'The run game was a weapon, taking bases on the way to runs.', 'era': 'The staff kept games close and gave the lineup a chance most nights.',
          'pk': 'The staff missed bats and finished hitters.', 'pbb': 'Pitchers threw strikes and rarely gave away free bases.',
          'depth': 'Innings were spread across a deep group of arms.', 'fld': 'The defense was clean and made the routine plays.'}
FOCUS = {'ops': 'Run scoring sat near the bottom of the group: the lineup needs more traffic and more damage.',
         'iso': 'Little extra-base power, so innings needed three or four hits to score.',
         'k': 'Too many strikeouts: at-bats ended without putting pressure on the defense.', 'bb': 'Few walks: the lineup let pitchers work ahead.',
         'sb_g': 'Little pressure on the bases.', 'era': 'Runs came too easily against the staff.',
         'pk': 'The staff pitched to contact without the stuff to miss bats.', 'pbb': 'Walks gave opponents free baserunners.',
         'depth': 'Too few arms carried real innings.', 'fld': 'Errors gave away extra outs.'}
NEXT = {'ops': 'Build a lineup that creates traffic: on-base first, then damage.', 'iso': 'Add a bat or two who can change a game with one swing.',
        'k': 'Make contact a priority in two-strike at-bats and in the lineup you pick.', 'bb': 'Work counts: make pitchers come into the zone.',
        'sb_g': 'Add speed and use it: steals and first-to-third turn singles into runs.', 'era': 'Settle the weekend rotation first, then the late innings.',
        'pk': 'Find a putaway pitch for the top arms.', 'pbb': 'Get ahead: first-pitch strikes and fewer three-ball counts.',
        'depth': 'Develop two or three more arms who can carry innings.', 'fld': 'Tighten the infield: routine plays decide close games.'}
DANGER = {'ops': 'A lineup that scores: a {txt} OPS, near the top of the {level} teams we hold.', 'iso': 'Power through the order: mistakes in the zone leave the yard.',
          'k': 'Hard to strike out: they put the ball in play and make your defense work.', 'bb': 'Patient hitters: fall behind and they take the walk.',
          'sb_g': 'They run: expect steal attempts and first-to-third pressure.', 'era': 'A staff that keeps games low: runs will be scarce.',
          'pk': 'Arms that miss bats: expect strikeouts, so value contact.', 'pbb': "Strike throwers: they won't walk you into innings.",
          'depth': 'A deep staff with plenty of arms to cover a weekend.', 'fld': 'A clean defense that makes the routine plays.'}
ATTACK = {'ops': "The lineup doesn't score much: pitch to contact and trust your defense.", 'iso': "Little power: attack the zone; singles alone won't beat you.",
          'k': 'They strike out: expand the zone with two strikes.', 'bb': 'They rarely walk: get ahead and make them chase.',
          'sb_g': "They don't run much: focus on the hitter, not the runner.", 'era': 'Runs come against this staff: be aggressive early in counts.',
          'pk': "The staff doesn't miss bats: put the ball in play.", 'pbb': 'They walk hitters: take pitches and make them throw strikes.',
          'depth': 'A thin staff: work counts early to get into the bullpen.', 'fld': 'An error-prone defense: put the ball in play and run hard.'}


def _grade(me, level, skip=None):
    """Percentiles, grades, the label and the stat chips for one season's rates against the level's pool."""
    pool = _pool(level, skip)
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
    label = f'{parts[0]}, {parts[1]}' if len(parts) == 2 else (parts[0][:1].upper() + parts[0][1:] if parts else 'No clear strength yet')
    chips = [(c['label'], 'up') for c in sorted(C.values(), key=lambda c: -c['pct']) if c['pct'] >= 75][:4]
    chips += [(c['label'], 'dn') for c in sorted(C.values(), key=lambda c: c['pct']) if c['pct'] <= 25][:3]
    g_ = lambda v: grade(v) if v is not None else '–'
    return {'level': level, 'n_pool': len(pool), 'n_teams': len({k for k, _, _ in pool}), 'years': sorted({y for _, y, _ in pool}),
            'cats': cats, 'C': C, 'overall': overall, 'grade': g_(overall), 'off_g': g_(oh), 'pit_g': g_(op), 'label_txt': label, 'chips': chips}


def _reads(I, good, n_good=4, n_bad=4):
    C = I['C']
    fmt = lambda t, c: t.format(txt=c['txt'], level=I['level'])
    hi = [fmt(good[c['key']], c) for c in sorted(C.values(), key=lambda c: -c['pct']) if c['pct'] >= 60][:n_good]
    lo = [c for c in sorted(C.values(), key=lambda c: c['pct']) if c['pct'] <= 35][:n_bad]
    return hi, lo


MIN_GAMES = 10


def build(program, year, today=None):
    """The program's own season from its box scores, or None before it has MIN_GAMES spring games."""
    import datetime
    level = (boxscores.PROGRAMS.get(program) or {}).get('level') or 'D1'
    games = _spring(program, year)
    if len(games) < MIN_GAMES:
        return None
    L = boxscores.season_lines(program, year) or {'bat': [], 'pit': []}
    me = _rates(_own_totals(games), oppscout.env(year), sum(1 for x in L['pit'] if (x.get('IP') or 0) >= 60), len(games))
    I = _grade(me, level)
    I.update(mode='own', year=year, g=len(games))
    hi, lo = _reads(I, WORKED)
    I['worked'], I['focus'], I['next'] = hi, [FOCUS[c['key']] for c in lo], [NEXT[c['key']] for c in lo[:3]]

    # returning production once the spring is over: no next roster yet, so seniors and grad students count as leaving
    I['ret'] = None
    if (today or datetime.date.today()).isoformat() > f'{year}-06-30':
        cls = {pid: ((v.get('years') or {}).get(str(year)) or {}).get('cls') or '' for pid, v in (boxscores.roster(program) or {}).items()}
        gone = lambda pid: cls.get(pid, '').lower().replace('r-', '').startswith(GONE_CLS)
        I['ret'] = _ret([(x['name'], x['PA'], x.get('HR') or 0, gone(x['id'])) for x in L['bat']],
                        [(x['name'], x['IP'], 0, gone(x['id'])) for x in L['pit']])
        I['ret']['note'] = (f"The {year + 1} roster isn't posted yet, so seniors and graduate students count as leaving and everyone else "
                            "as back. Transfers and draft picks change this once the new roster is up.")
        if I['ret']['pa'] < .6:
            I['focus'].append(f"{100 * I['ret']['pa']:.0f}% of last spring's plate appearances are likely back, so lineup spots are open.")
        if I['ret']['ip'] < .6:
            I['focus'].append(f"{100 * I['ret']['ip']:.0f}% of last spring's innings are likely back: the mound has the most to replace.")
    return I


def _ret(bat, pit):
    """bat / pit: [(name, PA or outs, HR, leaving)] -> shares back, top names back and leaving."""
    pa, ip = sum(x[1] for x in bat) or 1, sum(x[1] for x in pit) or 1
    top = lambda xs, gone: [x[0] for x in sorted(xs, key=lambda x: -x[1]) if x[3] == gone][:3]
    return {'pa': sum(x[1] for x in bat if not x[3]) / pa, 'ip': sum(x[1] for x in pit if not x[3]) / ip,
            'hr': sum(x[2] for x in bat if not x[3]), 'hr_all': sum(x[2] for x in bat),
            'bats': top(bat, False), 'arms': top(pit, False), 'lost_b': top(bat, True), 'lost_p': top(pit, True)}


def for_opponent(R):
    """An opponent's season (the season report's year) from its stat sheet, written as how to beat them."""
    d = oppscout._load_all().get(R['team']) or {}
    me = _opp_rates(d, R['year'])
    if not me or me['g'] < MIN_GAMES:
        return None
    I = _grade(me, R.get('level') or d.get('level') or 'D1', skip=(R['team'], R['year']))
    I.update(mode='opp', year=R['year'], g=me['g'])
    hi, lo = _reads(I, DANGER)
    I['worked'], I['focus'], I['next'] = hi, [ATTACK[c['key']] for c in lo], []
    out = lambda x: x.get('status') in ('gone', 'likely gone')
    I['ret'] = _ret([(x['name'], x.get('PA') or 0, x.get('HR') or 0, out(x)) for x in R['hitters']],
                    [(x['name'], x.get('outs') or 0, 0, out(x)) for x in R['pitchers']])
    I['ret']['note'] = 'Back and leaving follow the Roster tab.'
    if I['ret']['pa'] < .5:
        I['chips'].append(('Lineup turned over', 'dn'))
    if I['ret']['ip'] < .5:
        I['chips'].append(('New arms on the mound', 'dn'))
    return I
