"""Tendencies from opponents' own play-by-play: the count and pitch sequence of every plate appearance, the running game, bunts,
batting orders and bullpen roles. No pitch tracking is involved: official scorers log each pitch as a letter, e.g.
"Smith,John struck out looking (1-2 KKBK)".

    B ball, K called strike, S swinging strike, F foul, H hit by pitch (the pitch put in play is not listed).

The scraper (scrapers/opponents.py) runs each box score through the same parser and play-by-play walker as our own box scores
(boxscores.parse_game / _plays) and keeps compact codes per game ('x' on each 'usage' game), never the play text:

    'a': plate appearances  [o, batter, pitcher, inning, outs, bases (bitmask), lead, result, batted-ball type, count, sequence]
    'r': runner events      [o, kind, runner, base, pitcher, catcher]   kind: SB, CS, PO (picked off), WP, PB, BK
    'l': the team's lineup  [[name, position], ...] in batting order, substitutes after the man they replaced
    'p': the team's pitchers in order, with the inning each entered and the lead when he did: [[name, inning, lead]]

o = 1 when the team was batting (its hitters, the other side's pitchers), 0 when it was in the field. Names are as the box score
writes them. Coverage depends on the home team's scoring software: some scorers log only the final count, a few log neither.
"""
import re

SEQ = re.compile(r'\((\d)-(\d)(?:\s+([A-Z]+))?\)')
SWING = set('SF')          # in the logged letters; a ball put in play is a swing too (it ends the sequence unlisted)
STRIKE = set('KSF')
_RUNEV = [('SB', re.compile(r'\bstole (second|third|home)', re.I)), ('CS', re.compile(r'\bcaught stealing\b', re.I)),
          ('PO', re.compile(r'\bpicked off\b', re.I)), ('WP', re.compile(r'\bwild pitch\b', re.I)),
          ('PB', re.compile(r'\bpassed ball\b', re.I)), ('BK', re.compile(r'\bbalk\b', re.I))]
_BASEN = {'first': 1, 'second': 2, 'third': 3, 'home': 4}


def count_seq(text):
    """('b-s', letters) from a play's text: ('1-2', 'KKBK'), ('2-1', '') when only the count is logged, ('', '') when neither."""
    m = SEQ.search(text or '')
    if not m:
        return '', ''
    return f'{m.group(1)}-{m.group(2)}', (m.group(3) or '')


def _catcher(bat):
    return next((b['name'] for b in bat if (b.get('pos') or '').upper().split('/')[0] == 'C'), None)


def extract(g, events):
    """Compact codes for the team called 'us' in g (boxscores.parse_game) from its events (boxscores._plays)."""
    A, R = [], []
    catcher = {'us': _catcher(g['bat']['us']), 'opp': _catcher(g['bat']['opp'])}
    import boxscores
    rost = {s: boxscores._Roster([b['name'] for b in g['bat'][s]]) for s in ('us', 'opp')}
    seen_p, P = set(), []
    for ev in events:
        o = 1 if ev['bat'] == 'us' else 0
        fld = 'opp' if o else 'us'
        if ev['kind'] == 'pa':
            cnt, seq = count_seq(ev['text'])
            on = ev['bases']
            A.append([o, ev['batter'], ev.get('pitcher') or '', ev['inn'], ev['outs'], (1 if on[0] else 0) | (2 if on[1] else 0) | (4 if on[2] else 0),
                      ev.get('lead', 0), ev['res'], ev.get('bb') or '', cnt, seq])
        if not o and ev.get('pitcher') and ev['pitcher'] not in seen_p:      # our pitchers in order of appearance
            seen_p.add(ev['pitcher'])
            P.append([ev['pitcher'], ev['inn'], -ev.get('lead', 0)])
        for c in re.split(r';', re.sub(r'\([^)]*\)', '', ev['text'])):
            for kind, rx in _RUNEV:
                m = rx.search(c)
                if not m:
                    continue
                runner = ''
                if kind in ('SB', 'CS', 'PO'):
                    nm = re.match(r'\s*(.+?)\s+(?:out\b|stole\b|caught\b|picked\b|advanced\b|was\b)', c)
                    nm = nm.group(1).strip(' ,.') if nm else ''
                    runner = (rost['us' if o else 'opp'].find(nm) if nm else None) or nm
                bm = re.search(r'\b(?:stole|at|to) (first|second|third|home)', c, re.I)
                R.append([o, kind, runner, _BASEN.get(bm.group(1).lower(), 0) if bm else 0, ev.get('pitcher') or '', catcher[fld] or ''])
                break
    return {'a': A, 'r': R, 'l': [[b['name'], b.get('pos') or ''] for b in g['bat']['us']], 'p': P}


def from_raw(raw, names, level=None, year=None):
    """extract() straight from a scraped box-score page, for the team whose box-score labels contain one of `names`; or None."""
    import boxscores
    g = boxscores.parse_game(raw, None, names=names, home=())
    if not g or not g['pbp']:
        return None
    p = None
    if level and year:
        try:
            p = boxscores.rates_for(level, year)
        except Exception:
            p = None
    return extract(g, boxscores._plays(g, p))


# ------------------------------------------------------------------ adding it up
MIN_PA = 25            # plate appearances (with a logged sequence) before a hitter's approach line is shown
MIN_BF = 40            # batters faced before a pitcher's line is shown
NOT_IN_PLAY = {'K', 'BB', 'IBB', 'HBP', 'CI'}
# Running game control. A steal chance is a plate appearance that starts with a runner on first and second open, or on second
# and third open. Run values are rough college ones: a stolen base is worth about +0.2 runs to the offense, a runner thrown out
# or picked off about -0.45.
RV_SB, RV_OUT = 0.2, 0.45
MIN_CH_P = 20          # steal chances before a pitcher's control line is shown
MIN_CH_C = 40          # ... a catcher's
CTL_LABEL = 1.0        # runs saved (either way) before he is called tough or easy to run on


def _chance(bits):
    return (bits & 3) == 1 or (bits & 6) == 2


def _team_catcher(x):
    """The team's starting catcher in one game, from its stored lineup."""
    return next((n for n, pos in x.get('l') or [] if (pos or '').upper().split('/')[0] == 'C'), None)


def _control(name, ch, sb, cs, po, lg, with_po=True):
    """One pitcher's or catcher's line: chances, tries per 100 chances, steals, caught, pickoffs and runs saved against the
    league's rates per chance (positive: fewer runs than a league battery would give up on the bases)."""
    val = RV_SB * sb - RV_OUT * (cs + (po if with_po else 0))
    lg_val = RV_SB * lg['sb'] - RV_OUT * (lg['cs'] + (lg['po'] if with_po else 0))
    saved = lg_val * ch - val
    label = ('Tough to run on' if saved >= CTL_LABEL else 'Easy to run on' if saved <= -CTL_LABEL else '')
    return {'name': name, 'ch': ch, 'SB': sb, 'CS': cs, 'PO': po, 'tries': (sb + cs) / ch if ch else None,
            'cs_pct': cs / (sb + cs) if sb + cs else None, 'saved': saved, 'label': label}


def _pid(name):
    import boxscores
    return boxscores.player_id(name)


def _games(d, year):
    """The stored games of one opponent file that carry play-by-play codes, for one season."""
    return [g for g in ((d.get('usage') or {}).get(str(year)) or []) if g.get('x')]


def _pa_facts(a):
    """What one plate appearance says about the approach, or None when the scorer logged no sequence: first pitch swung at,
    first pitch a strike, pitches seen, reached two strikes, reached three balls, fouls with two strikes, ended in a strikeout
    (looking / swinging)."""
    cnt, seq, res = a[9], a[10], a[7]
    in_play = res not in NOT_IN_PLAY
    if not seq:
        if cnt == '0-0' and in_play:                    # first pitch put in play: one pitch, a swing, a strike
            seq = ''
        else:
            return None
    letters = seq + ('X' if in_play else '')            # X: the pitch put in play
    if not letters:
        return None
    b = s = fouls2 = 0
    two = three = False
    for ch in letters:
        if s == 2:
            two = True
            fouls2 += ch == 'F'
        if ch == 'B':
            b += 1
        elif ch in 'KS' or (ch == 'F' and s < 2):
            s += 1
        three = three or b >= 3
    return {'fs': letters[0] in 'SFX', 'fk': letters[0] in 'KSFX', 'n': len(letters), 'two': two, 'three': three, 'f2': fouls2,
            'k': res == 'K', 'kl': res == 'K' and letters[-1] == 'K', 'fip': letters[0] == 'X', 'bb': res in ('BB', 'IBB'),
            'ahead1': letters[0] == 'B'}


def _tally(pas):
    t = {'pa': 0, 'seq': 0, 'fs': 0, 'fk': 0, 'n': 0, 'two': 0, 'two_k': 0, 'three': 0, 'f2': 0, 'k': 0, 'kl': 0, 'fip': 0, 'bb': 0, 'ahead1': 0}
    for a in pas:
        t['pa'] += 1
        f = _pa_facts(a)
        if not f:
            continue
        t['seq'] += 1
        for k in ('fs', 'fk', 'n', 'three', 'f2', 'k', 'kl', 'fip', 'bb', 'ahead1'):
            t[k] += f[k]
        if f['two']:
            t['two'] += 1
            t['two_k'] += f['k']
    return t


def _rates(t):
    n = t['seq']
    r = lambda a, b: (a / b) if b else None
    return {'pa': t['pa'], 'seq': n, 'fps': r(t['fs'], n), 'fpk': r(t['fk'], n), 'ppa': r(t['n'], n), 'fip': r(t['fip'], n),
            'ahead1': r(t['ahead1'], n), 'two': r(t['two'], n), 'putaway': r(t['two_k'], t['two']), 'three': r(t['three'], n),
            'f2': r(t['f2'], t['two']), 'klook': r(t['kl'], t['k'])}


def baseline(year):
    """League rates from every plate appearance in every opponent file that season (both sides of each game), plus steal tries and
    bunts per team-game."""
    import oppscout
    G = [g for d in oppscout._load_all().values() for g in _games(d, year)]
    pas = [a for g in G for a in g['x']['a']]
    out = _rates(_tally(pas))
    n = 2 * len(G) or 1                               # both teams in every game
    out['att_pg'] = sum(1 for g in G for r in g['x']['r'] if r[1] in ('SB', 'CS')) / n
    out['bunt_pg'] = sum(1 for a in pas if a[8] == 'BU' or a[7] == 'SH') / n
    out['sb_pct'] = (lambda sb, cs: sb / (sb + cs) if sb + cs else None)(
        sum(1 for g in G for r in g['x']['r'] if r[1] == 'SB'), sum(1 for g in G for r in g['x']['r'] if r[1] == 'CS'))
    ch = sum(1 for a in pas if _chance(a[5])) or 1
    ev = lambda k: sum(1 for g in G for r in g['x']['r'] if r[1] == k)
    out['ctl'] = {'sb': ev('SB') / ch, 'cs': ev('CS') / ch, 'po': ev('PO') / ch, 'tries': (ev('SB') + ev('CS')) / ch}
    return out


def reads(T):
    """[(headline, detail)] for what stands out against the league: only clear gaps, with enough plate appearances behind them."""
    B, H, P = T['base'], T['bat'], T['pit']
    out = []
    pc = lambda v: f'{100 * v:.0f}%'
    def gap(v, b, d):
        return v is not None and b is not None and abs(v - b) >= d
    if H['seq'] >= 150:
        if gap(H['fps'], B['fps'], 0.04):
            out.append(('Aggressive early' if H['fps'] > B['fps'] else 'Takes the first pitch',
                        f"They swing at the first pitch {pc(H['fps'])} of the time (league {pc(B['fps'])})."
                        + (' Start them with something off the plate.' if H['fps'] > B['fps'] else ' Steal strike one in the zone.')))
        if gap(H['ppa'], B['ppa'], 0.2):
            out.append(('Long at-bats' if H['ppa'] > B['ppa'] else 'Quick at-bats',
                        f"{H['ppa']:.1f} pitches per plate appearance (league {B['ppa']:.1f})."
                        + (' Expect pitch counts to climb.' if H['ppa'] > B['ppa'] else ' Starters can work deep.')))
        if gap(H['putaway'], B['putaway'], 0.05):
            out.append(('Strike out once at two strikes' if H['putaway'] > B['putaway'] else 'Tough with two strikes',
                        f"{pc(H['putaway'])} of their two-strike at-bats end in a strikeout (league {pc(B['putaway'])})."
                        + (f" They foul off {H['f2']:.1f} pitches per two-strike at-bat." if H['f2'] is not None else '')))
    if P['seq'] >= 150:
        if gap(P['fpk'], B['fpk'], 0.04):
            out.append(('Their staff gets ahead' if P['fpk'] > B['fpk'] else 'Their staff falls behind',
                        f"First-pitch strikes {pc(P['fpk'])} (league {pc(B['fpk'])})."
                        + (' Be ready to hit strike one.' if P['fpk'] > B['fpk'] else ' Make them throw a strike.')))
        if gap(P['three'], B['three'], 0.04):
            out.append(('Lots of three-ball counts' if P['three'] > B['three'] else 'Rarely gets to three balls',
                        f"{pc(P['three'])} of batters they face see a three-ball count (league {pc(B['three'])})."))
        if gap(P['klook'], B['klook'], 0.06):
            out.append(('Freeze strikeouts' if P['klook'] > B['klook'] else 'Swing-and-miss strikeouts',
                        f"{pc(P['klook'])} of their strikeouts are looking (league {pc(B['klook'])})."))
    Rn, Bu = T['run'], T['bunt']
    if T['games'] >= 10 and B.get('att_pg'):
        if Rn['att_pg'] >= 1.4 * B['att_pg'] and Rn['sb'] + Rn['cs'] >= 15:
            out.append(('They run', f"{Rn['att_pg']:.1f} steal tries a game (league {B['att_pg']:.1f}), safe {pc(Rn['sb'] / (Rn['sb'] + Rn['cs']))}."
                        + (f" {Rn['sb3']} steals of third." if Rn['sb3'] >= 4 else '')))
        elif Rn['att_pg'] <= 0.6 * B['att_pg']:
            out.append(('Station to station', f"Only {Rn['att_pg']:.1f} steal tries a game (league {B['att_pg']:.1f})."))
        if B.get('bunt_pg') and Bu['pg'] >= 1.4 * B['bunt_pg'] and Bu['n'] >= 12:
            out.append(('They bunt', f"{Bu['pg']:.1f} bunts a game (league {B['bunt_pg']:.1f})" + (f", {Bu['squeeze']} squeeze tr{'y' if Bu['squeeze'] == 1 else 'ies'}." if Bu['squeeze'] else '.')))
        if Rn['sb_a'] + Rn['cs_a'] >= 15:
            rate = Rn['cs_a'] / (Rn['sb_a'] + Rn['cs_a'])
            lg = 1 - (B.get('sb_pct') or 0.75)
            if abs(rate - lg) >= 0.08:
                out.append(('Their catchers throw runners out' if rate > lg else 'You can run on them',
                            f"Runners were caught {pc(rate)} of the time against them (league {pc(lg)}), {Rn['po']} pickoffs."))
    nm = lambda r: r.get('disp') or r['name']
    for rows, who in ((Rn.get('ctl_p') or [], 'pitcher'), (Rn.get('ctl_c') or [], 'catcher')):
        tough = [r for r in rows if r['label'] == 'Tough to run on']
        easy = [r for r in rows if r['label'] == 'Easy to run on']
        if tough:
            r = tough[0]
            lg_cs = B['ctl']['cs'] / B['ctl']['tries'] if B.get('ctl', {}).get('tries') else None
            out.append((f"Hard to run on {nm(r)}", f"Runners are {r['SB']}-for-{r['SB'] + r['CS']} stealing against the {who}"
                        + (f" ({pc(r['cs_pct'])} thrown out, league {pc(lg_cs)})" if r['cs_pct'] is not None and lg_cs else '')
                        + (f", {r['PO']} picked off" if who == 'pitcher' and r['PO'] else '')
                        + f": about {r['saved']:.1f} runs saved on the bases."))
        if easy:
            r = easy[-1]
            out.append((f"Run on {nm(r)}", f"Runners are {r['SB']}-for-{r['SB'] + r['CS']} stealing against the {who}"
                        f" ({100 * r['tries']:.0f} tries per 100 chances): about {-r['saved']:.1f} runs more than a league {who}."))
    return out


def link(T, R):
    """Ties each name in tendencies() to its player on the season report (x['p']: status, key) where one matches."""
    import oppscout
    hi, pi = oppscout._Index(R['hitters']), oppscout._Index(R['pitchers'])
    pretty = oppscout.pretty
    for rows, ix in ((T['hitters'], hi), (T['run']['runners'], hi), (T['bunt']['who'], hi), (T['ph'], hi),
                     (T['pitchers'], pi), (T['run']['pitchers'], pi), (T['run']['catchers'], hi), (T['pen'], pi),
                     (T['run'].get('ctl_p', []), pi), (T['run'].get('ctl_c', []), hi)):
        for r in rows:
            r['p'] = ix.get(r['name'])
            r['disp'] = (r['p'] or {}).get('name') or pretty(r['name'])
    gone = lambda r: (r.get('p') or {}).get('status') in ('gone', 'likely gone')
    T['hitters'].sort(key=lambda r: (gone(r), -r['seq']))           # next season's report: returners first
    T['pitchers'].sort(key=lambda r: (gone(r), -r['seq']))
    for s in T['lineup']:
        for r in s['top']:
            r['p'] = hi.get(r['name'])
            r['disp'] = (r['p'] or {}).get('name') or pretty(r['name'])
    T['reads'] = reads(T)
    return T


def tendencies(team, year):
    """Everything the Tendencies tab shows for one opponent's season, or None when no game has codes yet."""
    import oppscout
    d = oppscout._load_all().get(team) or {}
    G = _games(d, year)
    if not G:
        return None
    total = len((d.get('usage') or {}).get(str(year)) or [])
    A_bat = [a for g in G for a in g['x']['a'] if a[0] == 1]
    A_pit = [a for g in G for a in g['x']['a'] if a[0] == 0]
    out = {'games': len(G), 'games_all': total, 'year': year, 'base': baseline(year),
           'bat': _rates(_tally(A_bat)), 'pit': _rates(_tally(A_pit))}
    # hitters and pitchers, one line each
    names, hb, pb = {}, {}, {}
    for a in A_bat:
        k = _pid(a[1])
        names.setdefault(k, a[1])
        hb.setdefault(k, []).append(a)
    for a in A_pit:
        if a[2]:
            k = _pid(a[2])
            names.setdefault(k, a[2])
            pb.setdefault(k, []).append(a)
    out['hitters'] = sorted(({'pid': k, 'name': names[k], **_rates(_tally(v))} for k, v in hb.items()), key=lambda x: -x['pa'])
    out['pitchers'] = sorted(({'pid': k, 'name': names[k], **_rates(_tally(v))} for k, v in pb.items()), key=lambda x: -x['pa'])
    # running game
    R = [r for g in G for r in g['x']['r']]
    run, cat, pitr = {}, {}, {}
    for o, kind, runner, base, pitcher, catcher in R:
        if o == 1 and kind in ('SB', 'CS', 'PO') and runner:
            x = run.setdefault(_pid(runner), {'name': runner, 'SB': 0, 'CS': 0, 'PO': 0, '3B': 0})
            x[kind] += 1
            x['3B'] += kind == 'SB' and base == 3
        if o == 0 and kind in ('SB', 'CS'):
            if catcher:
                y = cat.setdefault(_pid(catcher), {'name': catcher, 'SB': 0, 'CS': 0})
                y[kind] += 1
            if pitcher:
                y = pitr.setdefault(_pid(pitcher), {'name': pitcher, 'SB': 0, 'CS': 0, 'PO': 0})
                y[kind] += 1
        if o == 0 and kind == 'PO' and pitcher:
            y = pitr.setdefault(_pid(pitcher), {'name': pitcher, 'SB': 0, 'CS': 0, 'PO': 0})
            y['PO'] += 1
    cnt = lambda o, k: sum(1 for r in R if r[0] == o and r[1] == k)
    g_n = len(G)
    out['run'] = {'sb': cnt(1, 'SB'), 'cs': cnt(1, 'CS'), 'att_pg': (cnt(1, 'SB') + cnt(1, 'CS')) / g_n,
                  'sb3': sum(1 for r in R if r[0] == 1 and r[1] == 'SB' and r[3] == 3),
                  'sb_a': cnt(0, 'SB'), 'cs_a': cnt(0, 'CS'), 'po': cnt(0, 'PO'), 'wp': cnt(0, 'WP'), 'pb': cnt(0, 'PB'), 'bk': cnt(0, 'BK'),
                  'runners': sorted((v for v in run.values() if v['SB'] + v['CS'] >= 2), key=lambda v: -(v['SB'] + v['CS'])),
                  'catchers': sorted((v for v in cat.values() if v['SB'] + v['CS'] >= 3), key=lambda v: -(v['SB'] + v['CS'])),
                  'pitchers': sorted((v for v in pitr.values() if v['SB'] + v['CS'] + v['PO'] >= 3), key=lambda v: -(v['SB'] + v['CS']))}
    # who controls it: chances and results by pitcher and by catcher
    lg = out['base']['ctl']
    pch, cch, cev = {}, {}, {}
    for g in G:
        c = _team_catcher(g['x'])
        for a in g['x']['a']:
            if a[0] == 0 and _chance(a[5]):
                if a[2]:
                    pch[_pid(a[2])] = pch.get(_pid(a[2]), 0) + 1
                if c:
                    cch[_pid(c)] = cch.get(_pid(c), 0) + 1
                    names.setdefault(_pid(c), c)
        for r in g['x']['r']:
            if r[0] == 0 and r[1] in ('SB', 'CS', 'PB') and c:
                y = cev.setdefault(_pid(c), {'SB': 0, 'CS': 0, 'PB': 0})
                y[r[1]] += 1
    ctl_p = []
    for k, n in pch.items():
        v = pitr.get(k) or {'SB': 0, 'CS': 0, 'PO': 0}
        if n >= MIN_CH_P:
            ctl_p.append(_control(names.get(k) or v.get('name'), n, v['SB'], v['CS'], v['PO'], lg))
    ctl_c = []
    for k, n in cch.items():
        v = cev.get(k) or {'SB': 0, 'CS': 0, 'PB': 0}
        if n >= MIN_CH_C:
            ctl_c.append({**_control(names[k], n, v['SB'], v['CS'], 0, lg, with_po=False), 'PB': v['PB']})
    out['run']['ctl_p'] = sorted(ctl_p, key=lambda r: -r['saved'])
    out['run']['ctl_c'] = sorted(ctl_c, key=lambda r: -r['saved'])
    # bunts and squeezes
    bunts = [a for a in A_bat if a[8] == 'BU' or a[7] == 'SH']
    by = {}
    for a in bunts:
        x = by.setdefault(_pid(a[1]), {'name': a[1], 'n': 0, 'sac': 0, 'hit': 0})
        x['n'] += 1
        x['sac'] += a[7] == 'SH'
        x['hit'] += a[7] == '1B'
    sit = lambda a: ('Runner on 1st' if a[5] == 1 else 'Runners on 1st and 2nd' if a[5] == 3 else 'Runner on 2nd' if a[5] == 2
                     else 'Runner on 3rd' if a[5] & 4 else 'Bases empty')
    sits = {}
    for a in bunts:
        sits[sit(a)] = sits.get(sit(a), 0) + 1
    out['bunt'] = {'n': len(bunts), 'pg': len(bunts) / g_n, 'sac': sum(1 for a in bunts if a[7] == 'SH'),
                   'squeeze': sum(1 for a in bunts if a[5] & 4 and a[4] < 2), 'early': sum(1 for a in bunts if a[3] <= 3),
                   'who': sorted((v for v in by.values() if v['n'] >= 2), key=lambda v: -v['n']), 'sits': sorted(sits.items(), key=lambda kv: -kv[1])}
    # batting order: the first nine of the team's batters to come up are the starting lineup
    slots = [dict() for _ in range(9)]
    starts = {}
    ph = {}
    for g in G:
        seen = []
        for a in g['x']['a']:
            if a[0] == 1 and a[1] not in seen:
                seen.append(a[1])
                if len(seen) == 9:
                    break
        for i, nm in enumerate(seen):
            k = _pid(nm)
            names.setdefault(k, nm)
            slots[i][k] = slots[i].get(k, 0) + 1
            starts[k] = starts.get(k, 0) + 1
        for nm, pos in g['x']['l']:
            if pos.upper().startswith('PH'):
                k = _pid(nm)
                names.setdefault(k, nm)
                ph[k] = ph.get(k, 0) + 1
    out['lineup'] = [{'slot': i + 1, 'top': [{'name': names[k], 'n': n} for k, n in sorted(s.items(), key=lambda kv: -kv[1])[:3]]}
                     for i, s in enumerate(slots) if s]
    out['ph'] = [{'name': names[k], 'n': n} for k, n in sorted(ph.items(), key=lambda kv: -kv[1]) if n >= 2][:8]
    out['starts'] = starts
    # bullpen roles: who comes in, when, and with what on the line
    rel = {}
    for g in G:
        P = g['x']['p']
        for i, (nm, inn, lead) in enumerate(P):
            if i == 0:
                continue
            k = _pid(nm)
            x = rel.setdefault(k, {'name': nm, 'n': 0, 'inn': 0, 'late_close': 0, 'finish': 0, 'fin_close': 0, 'behind': 0})
            x['n'] += 1
            x['inn'] += inn
            x['late_close'] += inn >= 7 and abs(lead) <= 3
            x['behind'] += lead < 0
            if i == len(P) - 1:
                x['finish'] += 1
                x['fin_close'] += 0 < lead <= 3
    for x in rel.values():
        x['inn'] = x['inn'] / x['n']
        x['role'] = ('Closer' if x['fin_close'] >= 3 and x['fin_close'] >= 0.4 * x['n'] else
                     'Late, close games' if x['late_close'] >= 0.5 * x['n'] and x['n'] >= 4 else
                     'Long / early relief' if x['inn'] <= 4.5 else
                     'Mop-up' if x['behind'] >= 0.6 * x['n'] and x['late_close'] < 0.35 * x['n'] else 'Middle relief')
    out['pen'] = sorted((x for x in rel.values() if x['n'] >= 3), key=lambda x: (-x['fin_close'], -x['late_close'], -x['n']))
    return out

