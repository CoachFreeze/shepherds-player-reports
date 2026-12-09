"""One opposing player's scouting profile, from every source we hold on him, for the season report's pop-up.

  - the box scores: his season lines from his school's stat sheet (this spring and last), recent form, what he did against us,
    and, for hitters, where his balls in play went (boxspray);
  - the tracked pitches: what our TrackMan caught when he faced us in a game or scrimmage (scoutplan's hitter and pitcher
    reports: exit velocity, swing decisions, arsenal, velocity, counts).

Nothing here is stored: each source is read as it stands, so a new box score, a scrimmage upload or a game against him this
spring shows up the next time the profile opens, and stays for next season while he's on their roster.

Strengths and weaknesses are written from our side: a hitter's strength is what makes him dangerous to our pitchers, a
pitcher's weakness is what our hitters can attack.
"""


def _f3(v):
    return ('%.3f' % v).replace('0.', '.', 1) if v is not None else '–'


def _pc(v, frac=True):
    if v is None:
        return '–'
    return '%.0f%%' % (100 * v if frac else v)


def _hit_line(s, year):
    if not s or not s.get('PA'):
        return None
    sb = f"{s.get('SB') or 0}-{s.get('ATT') or s.get('SB') or 0} SB" if (s.get('ATT') or s.get('SB')) else ''
    return {'year': year, 'slash': f"{_f3(s.get('AVG'))}/{_f3(s.get('OBP'))}/{_f3(s.get('SLG'))}",
            'bits': [b for b in (f"{s['PA']} PA", f"{s.get('HR') or 0} HR", sb, f"{_pc(s.get('K%'))} K", f"{_pc(s.get('BB%'))} BB",
                                 (f"wRC+ {s['wRC+']:.0f}" if s.get('wRC+') is not None else '')) if b]}


def _pit_line(s, year):
    if not s or not s.get('outs'):
        return None
    era = '%.2f' % s['ERA'] if s.get('ERA') is not None else '–'
    gs = f" ({s['GS']} GS)" if s.get('GS') else ''
    return {'year': year, 'slash': f"{s.get('IPs')} IP, {era} ERA",
            'bits': [b for b in (f"{s.get('APP') or 0} G{gs}", f"{_pc(s.get('K%'))} K", f"{_pc(s.get('BB%'))} BB",
                                 (f"{s['HR9']:.1f} HR/9" if s.get('HR9') is not None else ''),
                                 (f"FIP {s['FIP']:.2f}" if s.get('FIP') is not None else '')) if b]}


def _tag_split(tags):
    """oppscout tags are toned from our side: 'bad' = bad for us (his strength), 'good' = good for us (his weakness)."""
    st = [(lab, why, 'box') for lab, tone, why in tags or [] if tone == 'bad']
    wk = [(lab, why, 'box') for lab, tone, why in tags or [] if tone == 'good']
    tn = [(lab, why, 'box') for lab, tone, why in tags or [] if tone not in ('bad', 'good')]
    return st, wk, tn


def _spray_words(sm):
    if not sm or sm['n'] < 8:
        return None
    if sm.get('pull') is not None:
        parts = [f"{_pc(sm['pull'])} pull", f"{_pc(sm['center'])} center", f"{_pc(sm['oppo'])} opposite field"]
    else:
        parts = [f"{_pc(sm['left'])} left", f"{_pc(sm['center'])} center", f"{_pc(sm['right'])} right"]
    s = ', '.join(parts)
    if sm.get('gb') is not None:
        s += f"; {_pc(sm['gb'])} on the ground"
    return s + f" ({sm['n']} balls in play)."


def _spray_reads(sm):
    """A pull or ground-ball lean from the box scores, as tendencies."""
    out = []
    if not sm or sm['n'] < 15:
        return out
    if sm.get('pull') is not None and sm['pull'] >= 0.45:
        out.append(('Pull hitter', f"{_pc(sm['pull'])} of his balls in play go to the pull side ({sm['n']}).", 'box'))
    elif sm.get('oppo') is not None and sm['oppo'] >= 0.33:
        out.append(('Uses the whole field', f"{_pc(sm['oppo'])} go the other way ({sm['n']}).", 'box'))
    elif sm['center'] >= 0.40:
        out.append(('Up the middle', f"{_pc(sm['center'])} of his balls in play go up the middle ({sm['n']}).", 'box'))
    else:
        out.append(('All fields', f"No side he favors: {_pc(sm['left'])} left, {_pc(sm['center'])} center, {_pc(sm['right'])} right ({sm['n']}).", 'box'))
    if sm.get('gb') is not None:
        if sm['gb'] >= 0.55:
            out.append(('On the ground', f"{_pc(sm['gb'])} of his balls in play are grounders.", 'box'))
        elif sm['gb'] <= 0.35:
            out.append(('In the air', f"Only {_pc(sm['gb'])} of his balls in play are grounders.", 'box'))
    return out


def _trk_hitter_tiles(s):
    """(label, value, sample) tiles; hard-hit share waits for 3 balls in play, so one hard single doesn't read as 100%."""
    bip, sw = s.get('bip') or 0, s.get('swings') or 0
    T = []
    for lab, k, fmt, n, unit, need in (('Avg exit velo', 'avg_ev', '{:.0f} mph', bip, 'in play', 1), ('Max exit velo', 'max_ev', '{:.0f} mph', bip, 'in play', 1),
                                       ('Hard hit', 'hard_hit_pct', '{:.0f}%', bip, 'in play', 3), ('Whiff', 'whiff_pct', '{:.0f}%', sw, 'swings', 1),
                                       ('Chase', 'chase_pct', '{:.0f}%', s.get('decisions') or 0, 'decisions', 1),
                                       ('Zone contact', 'zone_contact_pct', '{:.0f}%', sw, 'swings', 1)):
        v = s.get(k)
        if v is not None and n >= need:
            T.append((lab, fmt.format(v), f'{n} {unit}'))
    return T


def _trk_hitter_reads(rep):
    """Tracked reads beyond scoutplan's own bullets: plain strengths and holes from the numbers, when the sample allows."""
    s = rep['stats']
    st, wk = [], []
    if s.get('bip', 0) >= 4 and s.get('avg_ev') is not None:
        if s['avg_ev'] >= 88:
            st.append(('Strikes it hard', f"{s['avg_ev']:.0f} mph average exit velocity, max {s['max_ev']:.0f} ({s['bip']} in play).", 'trk'))
        elif s['avg_ev'] <= 78:
            wk.append(('Soft contact', f"Just {s['avg_ev']:.0f} mph average exit velocity ({s['bip']} in play).", 'trk'))
    if s.get('swings', 0) >= 12 and s.get('whiff_pct') is not None:
        if s['whiff_pct'] >= 30:
            wk.append(('Swing and miss', f"Missed {s['whiff_pct']:.0f}% of his swings ({s['swings']}).", 'trk'))
        elif s['whiff_pct'] <= 12:
            st.append(('Bat to ball', f"Missed only {s['whiff_pct']:.0f}% of his swings ({s['swings']}).", 'trk'))
    return st, wk


def _counts(pb, kind):
    """The Counts section and its reads, from his own play-by-play (pbpscout.tendencies): tiles against the league, and a tendency
    when he is well away from it."""
    if not pb:
        return None, []
    B = pb['base']
    pc = lambda v: _pc(v)
    if kind == 'h':
        keys = (('First-pitch swing', 'fps', 'p'), ('Pitches / PA', 'ppa', 'n'), ('K at 2 strikes', 'putaway', 'p'), ('3-ball counts', 'three', 'p'))
    else:
        keys = (('First-pitch strike', 'fpk', 'p'), ('Pitches / batter', 'ppa', 'n'), ('3-ball counts', 'three', 'p'), ('K at 2 strikes', 'putaway', 'p'))
    fmt = lambda v, f: (pc(v) if f == 'p' else ('%.1f' % v)) if v is not None else '–'
    tiles = [(lab, fmt(pb[k], f), f"league {fmt(B[k], f)}") for lab, k, f in keys]
    reads = []
    if kind == 'h':
        if pb['fps'] is not None and pb['fps'] - B['fps'] >= 0.08:
            reads.append(('Jumps on the first pitch', f"Swings at it {pc(pb['fps'])} of the time (league {pc(B['fps'])}). Start him off the plate.", 'box'))
        elif pb['fps'] is not None and B['fps'] - pb['fps'] >= 0.10:
            reads.append(('Takes the first pitch', f"Swings at it only {pc(pb['fps'])} of the time (league {pc(B['fps'])}). Steal strike one.", 'box'))
        if pb['ppa'] is not None and pb['ppa'] - B['ppa'] >= 0.4:
            reads.append(('Works counts', f"{pb['ppa']:.1f} pitches per plate appearance (league {B['ppa']:.1f}).", 'box'))
    else:
        if pb['fpk'] is not None and pb['fpk'] - B['fpk'] >= 0.06:
            reads.append(('Pounds strike one', f"First-pitch strikes {pc(pb['fpk'])} (league {pc(B['fpk'])}). Be ready to hit it.", 'box'))
        elif pb['fpk'] is not None and B['fpk'] - pb['fpk'] >= 0.06:
            reads.append(('Falls behind', f"First-pitch strikes only {pc(pb['fpk'])} (league {pc(B['fpk'])}). Make him throw one.", 'box'))
        if pb['three'] is not None and pb['three'] - B['three'] >= 0.06:
            reads.append(('Deep counts', f"{pc(pb['three'])} of his batters see three balls (league {pc(B['three'])}).", 'box'))
    return {'n': pb['seq'], 'tiles': tiles}, reads


def hitter(x, year, trk=None, balls=None, zone_html='', vs=None, pbp=None):
    """x: the season report's hitter (status, tags, lines). trk: {'rep': scoutplan.hitter_report, 'dates': [...], 'url': ...} or None."""
    import boxspray
    bats = (x.get('bt') or '')[:1] if x else ''
    st, wk, tn = _tag_split((x or {}).get('tags'))
    sm = boxspray.summary(balls, bats) if balls else None
    tn += _spray_reads(sm)
    T = None
    if trk:
        rep = trk['rep']
        a, b = _trk_hitter_reads(rep)
        st += a + [(l, t, 'trk') for l, t in rep['stop']]
        wk += b + [(l, t, 'trk') for l, t in rep['go']]
        tn += [(l, t, 'trk') for l, t in rep['info'] + rep['defend']]
        s = rep['stats']
        T = {'n': rep['n'], 'pa': s.get('pa') or 0, 'dates': trk['dates'], 'url': trk.get('url'), 'tiles': _trk_hitter_tiles(s),
             'line': (f"{_f3(s.get('b_avg'))}/{_f3(s.get('b_obp'))}/{_f3(s.get('b_slg'))} in {s['b_pa']} PA" if s.get('b_pa') else None),
             'small': rep['small']}
    C, cr = _counts(pbp, 'h')
    tn += cr
    lines = [l for l in (_hit_line(x or {}, year), _hit_line((x or {}).get('prev'), year - 1)) if l]
    return {'kind': 'h', 'counts': C, 'lines': lines, 'rec': (x or {}).get('rec'), 'form': (x or {}).get('form'), 'vs': vs,
            'spray': _spray_words(sm), 'zone': zone_html if sm and sm['n'] >= 8 else '', 'trk': T,
            'strengths': st, 'weaknesses': wk, 'tendencies': tn,
            'summary': _hitter_summary(x, sm, T)}


def _hitter_summary(x, sm, T):
    bits = []
    if x and x.get('PA'):
        bits.append(f"{_f3(x.get('AVG'))}/{_f3(x.get('OBP'))}/{_f3(x.get('SLG'))} over {x['PA']} plate appearances")
    elif x and (x.get('prev') or {}).get('PA'):
        bits.append(f"{_f3(x['prev'].get('AVG'))}/{_f3(x['prev'].get('OBP'))}/{_f3(x['prev'].get('SLG'))} the season before")
    if T and T['n']:
        bits.append(f"{T['n']} pitches tracked against you")
    return ' · '.join(bits)


def _arsenal(tm, rep):
    by = {t['type']: t for t in rep['types']}
    out = []
    for t in tm:
        r = by.get(t['type']) or {}
        out.append({'type': t['type'], 'color': t.get('color') or '#555', 'usage': t.get('pct'), 'velo': t.get('velo'), 'top': t.get('top_velo'),
                    'whiff': r.get('whiff') if (r.get('sw') or 0) >= 3 else None, 'zone': r.get('zone'), 'n': t.get('n')})
    return out


def pitcher(x, year, trk=None, vs=None, pbp=None):
    """trk: {'rep': scoutplan.pitcher_report, 'tm': the TrackMan arsenal summary, 'dates', 'url'} or None."""
    st, wk, tn = _tag_split((x or {}).get('tags'))
    T = None
    if trk:
        rep, tm = trk['rep'], trk['tm']
        st += [(l, t, 'trk') for l, t in rep['stop']]
        wk += [(l, t, 'trk') for l, t in rep['go']]
        tn += [(l, t, 'trk') for l, t in rep['info']]
        fb = next((t for t in tm if any(k in t['type'].lower() for k in ('seam', 'sinker', 'fastball'))), None)
        if fb and fb.get('velo') is not None and (fb.get('n') or 0) >= 5:
            if fb['velo'] >= 91:
                st.append(('Velocity', f"{fb['type']} sits {fb['velo']:.0f}, tops {fb['top_velo']:.0f} mph.", 'trk'))
            elif fb['velo'] <= 84:
                wk.append(('Below-average velocity', f"{fb['type']} sits {fb['velo']:.0f} mph.", 'trk'))
        oc = trk.get('calling')
        T = {'n': rep['n'], 'dates': trk['dates'], 'url': trk.get('url'), 'arsenal': _arsenal(tm, rep), 'small': rep['small'],
             'calling': oc if oc and oc['n'] >= 20 else None,
             'tiles': [(lab, v, sub) for lab, v, sub in (('First-pitch strike', _pc(rep['fps'], False) if rep['fps'] is not None else None, 'first pitches'),
                                                          ('In the zone', _pc(rep['zone_pct'], False) if rep['zone_pct'] is not None else None, f"{rep['n']} pitches"),
                                                          ('Whiff', _pc(rep['whiff'], False) if rep['whiff'] is not None else None, 'of swings'),
                                                          ('Chase', _pc(rep['chase'], False) if rep['chase'] is not None else None, 'out of the zone')) if v]}
    C, cr = _counts(pbp, 'p')
    tn += cr
    lines = [l for l in (_pit_line(x or {}, year), _pit_line((x or {}).get('prev'), year - 1)) if l]
    rec = (x or {}).get('last2')
    return {'kind': 'p', 'counts': C, 'lines': lines, 'rec': rec, 'form': (x or {}).get('form'), 'idle': (x or {}).get('idle'), 'role': (x or {}).get('role'),
            'vs': vs, 'trk': T, 'strengths': st, 'weaknesses': wk, 'tendencies': tn, 'summary': _pitcher_summary(x, T)}


def _pitcher_summary(x, T):
    bits = []
    if x and x.get('outs'):
        bits.append(f"{x.get('IPs')} innings{', ' + x['role'].lower() if x.get('role') else ''}")
    elif x and (x.get('prev') or {}).get('outs'):
        bits.append(f"{x['prev'].get('IPs')} innings the season before")
    if T and T['arsenal']:
        bits.append(' / '.join(a['type'] + (f" {a['velo']:.0f}" if a['velo'] else '') for a in T['arsenal'][:3]))
    if T and T['n']:
        bits.append(f"{T['n']} pitches tracked")
    return ' · '.join(bits)


def _check():
    """python -c 'import scoutprofile; scoutprofile._check()': both kinds build from tags alone and from nothing."""
    x = {'name': 'A B', 'PA': 100, 'AVG': .3, 'OBP': .4, 'SLG': .5, 'HR': 3, 'K%': .2, 'BB%': .1, 'tags': [['Power', 'bad', '9 HR'], ['Chases', 'good', '30% K']]}
    h = hitter(x, 2026)
    assert h['strengths'][0][0] == 'Power' and h['weaknesses'][0][0] == 'Chases' and h['lines'][0]['year'] == 2026, h
    p = pitcher({'name': 'C D', 'outs': 30, 'IPs': '10.0', 'ERA': 3.0, 'tags': [['HR prone', 'good', '2 HR/9']]}, 2026)
    assert p['weaknesses'][0][0] == 'HR prone' and p['lines'], p
    assert hitter(None, 2026)['lines'] == [] and pitcher(None, 2026)['lines'] == []
    print('ok')
