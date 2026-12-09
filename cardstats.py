"""Season Stats on our players' profiles: the back-of-the-baseball-card line for one spring (January 1 to June 30). Fall games never count.

Programs with official box scores (data/sources.json) use them: the scorer's line is the record. Other programs (the demo) add up the
games and scrimmages tracked in the app, which have no earned runs, decisions, saves or steals, so those columns are left out there.
"""
import cache


def spring_year(program, dr=None):
    """The spring the profile is showing: the season button picked in its date bar, else the season picked in the team season picker."""
    import season
    import war
    if dr and dr.get('frm'):
        for lab, f, t in dr.get('presets') or ():
            if f == dr['frm'] and t == dr.get('to') and not lab.startswith('Last'):
                return war.spring_window((f, t))[2]
    return war.spring_window(tuple(season.window(program) or (None, None)))[2]


def _ip(outs):
    return f'{outs // 3}.{outs % 3}'


def _rate(n, d, k=1):
    return n * k / d if d else None


# ------------------------------------------------------------------ official box scores
def _box_line(program, year, side, name):
    import boxscores as bx
    L = bx.season_lines(program, year)
    if not L:
        return None
    rows = L['bat' if side == 'h' else 'pit']
    pid = bx.player_id(name)
    x = next((r for r in rows if r['id'] == pid), None)
    if not x:                                      # 'Jake' on the roster, 'Jacob' in the box: same last name and first initial
        def lf(n):
            last, _, first = bx.player_id(n).partition('-')
            return last, first[:1]
        cand = [r for r in rows if lf(r['raw']) == lf(name)]
        x = cand[0] if len(cand) == 1 else None
    if not x:
        return None
    if side == 'h':
        return {'G': x['G'], 'PA': x['PA'], 'AB': x.get('AB', 0), 'R': x.get('R', 0), 'H': x.get('H', 0), '2B': x.get('2B', 0),
                '3B': x.get('3B', 0), 'HR': x.get('HR', 0), 'RBI': x.get('RBI', 0), 'BB': x.get('BB', 0), 'SO': x.get('SO', 0),
                'HBP': x.get('HBP', 0), 'SB': x.get('SB', 0), 'CS': x.get('CS', 0),
                'AVG': x['AVG'], 'OBP': x['OBP'], 'SLG': x['SLG'], 'OPS': x['OPS'], 'ISO': x['ISO']}
    outs = x.get('IP', 0)
    dec = any(r['W'] or r['L'] for r in rows)       # some sites' box scores carry no decisions: leave W, L and SV out, not 0-0
    return {**({'W': x['W'], 'L': x['L']} if dec else {}), 'ERA': x['ERA'], 'G': x['G'], 'GS': x['GS'],
            **({'SV': x['SV']} if dec else {}), 'IP': x['IPs'], 'H': x.get('H', 0),
            'R': x.get('R', 0), 'ER': x.get('ER', 0), 'HR': x.get('HR', 0), 'BB': x.get('BB', 0), 'SO': x.get('SO', 0),
            'HBP': x.get('HBP', 0), 'WHIP': x['WHIP'], 'K/9': _rate(x.get('SO', 0), outs / 3, 9), 'BB/9': _rate(x.get('BB', 0), outs / 3, 9)}


# ------------------------------------------------------------------ games tracked in the app
@cache.memo
def _tracked(program, year):
    """{'p': {pitcher slug: totals}, 'h': {batter name: totals}} from our tracked spring games and scrimmages."""
    import gamereport as gr
    lo, hi = f'{year}-01-01', f'{year}-07-01'
    P, H = {}, {}
    for gid, gm in gr.collect(program).items():
        if not (lo <= gm['date'] < hi):
            continue
        m = gr.build(gm['rows'])
        for pa in m['pas']:
            res = pa['result']
            if pa['bat'] == 'opp' and pa['slug']:
                p = P.setdefault(pa['slug'], {'g': set(), 'gs': set(), 'outs': 0, 'H': 0, 'R': 0, 'HR': 0, 'BB': 0, 'SO': 0, 'HBP': 0})
                p['g'].add(gid)
                p['outs'] += pa['outs_made']
                p['R'] += pa['runs']
                if res:
                    p['H'] += res in gr.HITS
                    p['HR'] += res == 'HomeRun'
                    p['BB'] += res == 'Walk'
                    p['HBP'] += res == 'HBP'
                    p['SO'] += res.startswith('K ')
            elif pa['bat'] == 'us' and pa['batter'] and res:
                h = H.setdefault(pa['batter'], {'g': set(), 'PA': 0, 'AB': 0, 'R': 0, 'H': 0, '2B': 0, '3B': 0, 'HR': 0, 'RBI': 0, 'BB': 0,
                                                'SO': 0, 'HBP': 0, 'SAC': 0, 'untagged': 0})
                h['g'].add(gid)
                h['PA'] += 1
                h['AB'] += res not in ('Walk', 'HBP', 'Sacrifice')
                h['H'] += res in gr.HITS
                h['2B'] += res == 'Double'
                h['3B'] += res == 'Triple'
                h['HR'] += res == 'HomeRun'
                h['BB'] += res == 'Walk'
                h['HBP'] += res == 'HBP'
                h['SAC'] += res == 'Sacrifice'
                h['SO'] += res.startswith('K ')
                h['RBI'] += pa['runs'] if res != 'Error' else 0
                h['R'] += pa.get('reach') == 4
                h['untagged'] += res == 'In play'
        first = next((pa['slug'] for pa in m['pas'] if pa['bat'] == 'opp' and pa['slug']), None)   # our first pitcher started
        if first in P:
            P[first]['gs'].add(gid)
    return {'p': P, 'h': H}


def _tracked_line(program, year, side, ref):
    T = _tracked(program, year)
    x = (T['p'] if side == 'p' else T['h']).get(ref)
    if not x:
        return None
    if side == 'h':
        tb = x['H'] + x['2B'] + 2 * x['3B'] + 3 * x['HR']
        obp_d = x['AB'] + x['BB'] + x['HBP'] + x['SAC']
        avg, slg = _rate(x['H'], x['AB']), _rate(tb, x['AB'])
        obp = _rate(x['H'] + x['BB'] + x['HBP'], obp_d)
        return {'G': len(x['g']), 'PA': x['PA'], 'AB': x['AB'], 'R': x['R'], 'H': x['H'], '2B': x['2B'], '3B': x['3B'], 'HR': x['HR'],
                'RBI': x['RBI'], 'BB': x['BB'], 'SO': x['SO'], 'HBP': x['HBP'], 'AVG': avg, 'OBP': obp, 'SLG': slg,
                'OPS': (obp or 0) + (slg or 0) if x['AB'] else None, 'ISO': (slg - avg) if x['AB'] else None,
                '_untagged': x['untagged']}
    ip = x['outs'] / 3
    return {'G': len(x['g']), 'GS': len(x['gs']), 'IP': _ip(x['outs']), 'H': x['H'], 'R': x['R'], 'HR': x['HR'], 'BB': x['BB'],
            'SO': x['SO'], 'HBP': x['HBP'], 'RA9': _rate(x['R'], ip, 9), 'WHIP': _rate(x['H'] + x['BB'], ip),
            'K/9': _rate(x['SO'], ip, 9), 'BB/9': _rate(x['BB'], ip, 9)}


# ------------------------------------------------------------------ the card
RATE3 = ('AVG', 'OBP', 'SLG', 'OPS', 'ISO')
RATE2 = ('ERA', 'RA9', 'WHIP', 'K/9', 'BB/9')
TIPS = {'G': 'Games', 'GS': 'Games started', 'PA': 'Plate appearances', 'AB': 'At-bats', 'R': 'Runs', 'H': 'Hits', '2B': 'Doubles',
        '3B': 'Triples', 'HR': 'Home runs', 'RBI': 'Runs batted in', 'BB': 'Walks', 'SO': 'Strikeouts', 'HBP': 'Hit by pitch',
        'SB': 'Stolen bases', 'CS': 'Caught stealing', 'AVG': 'Batting average', 'OBP': 'On-base percentage', 'SLG': 'Slugging percentage',
        'OPS': 'On-base plus slugging', 'ISO': 'Isolated power: slugging minus batting average', 'W': 'Wins', 'L': 'Losses', 'ERA': 'Earned runs per nine innings', 'SV': 'Saves',
        'IP': 'Innings pitched', 'ER': 'Earned runs', 'WHIP': 'Walks plus hits per inning', 'K/9': 'Strikeouts per nine innings',
        'BB/9': 'Walks per nine innings', 'RA9': 'Runs allowed per nine innings (earned and unearned)'}


def _fmt(k, v):
    if v is None:
        return '-'
    if k in RATE3:
        s = f'{v:.3f}'
        return s[1:] if s.startswith('0.') else s
    if k in RATE2:
        return f'{v:.2f}'
    return str(v)


def card(program, side, name, ref=None, dr=None):
    """{'year', 'source', 'cols': [(label, value, tip)], 'note'} for one of our players ('p' pitcher, 'h' hitter), or
    {'year', 'empty': True} when he has no spring games that year. ref: pitcher slug or hitter key, for tracked games."""
    import boxscores as bx
    import store
    if not program or store.is_fullswing(program):
        return None
    year = spring_year(program, dr)
    official = bx.has(program)
    if official:
        line = _box_line(program, year, side, name)
    else:
        if side == 'h':                              # tracked games name batters the way the pitch data spells them
            import hitting
            ref = (hitting._collect(True).get(ref) or {}).get('name') or name
        line = _tracked_line(program, year, side, ref or name)
    if not line:
        return {'year': year, 'empty': True, 'official': official}
    note = None
    if not official:
        note = ('From the games and scrimmages tracked in the app.'
                + (' Earned runs and decisions are not in the pitch data, so runs allowed per nine (RA9) stands in for ERA.' if side == 'p' else ''))
        if line.get('_untagged'):
            n = line['_untagged']
            note += f" {n} ball{'s' if n != 1 else ''} in play had no result tagged and count{'s' if n == 1 else ''} as an at-bat without a hit."
    cols = [(k, _fmt(k, v), TIPS.get(k, k)) for k, v in line.items() if not k.startswith('_')]
    return {'year': year, 'official': official, 'cols': cols, 'note': note}
