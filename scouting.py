"""Opponent scouting: the hitters our pitchers faced and the pitchers our hitters faced, grouped by the opponent
entered when a Game / Scrimmage CSV was uploaded. Private to the program that uploaded it."""
import cleanup
import hitting
import outings
import store


def _flip(n):
    last, _, first = (n or '').partition(', ')
    return f'{first} {last}'.strip() if first else (n or '')


def _opp_pitcher_files(program):
    import os
    d = os.path.join(store.DEMO_DIR, 'outings') if program in store.DEMO_PROGRAMS else outings.OUTINGS_DIR
    if not os.path.isdir(d):
        return []
    return [f[:-5] for f in sorted(os.listdir(d)) if f.startswith(cleanup.OPP_PREFIX) and f.endswith('.json')]


def _returning_ctx(program):
    """Lookups for the 'returning from last season' rule, or None when this view has no earlier season to carry forward from
    (an older season was picked, or there is only one season)."""
    import season
    ss = season.seasons(program)
    if len(ss) < 2 or season.selected(program)['key'] != ss[-1]['key']:
        return None
    import roster as roster_mod
    import scoutroster
    prev = ss[-2]
    return {'prev': (prev['start'], prev['end']), 'cur_start': ss[-1]['start'], 'rosters': roster_mod.all_rosters(), 'scout': scoutroster.all_for(program)}


def _carry(program, rc, opp_slug, key, name):
    """Does a player seen only last season stay on this season's scouting page? Not once he is past Gr, and not when this season's
    uploaded roster for his team no longer lists him. Returns (keep, class-year label or '')."""
    import scoutbio
    b = scoutbio.resolved(program, key, name, rc, opp_slug)
    if b.get('gone'):
        return False, ''
    rec = rc['scout'].get(opp_slug)
    if rec and (rec.get('updated') or '') >= (rc['cur_start'] or '') and rec.get('players'):
        import roster as roster_mod
        if not roster_mod.match_name(name, [(p['name'], p) for p in rec['players']]):
            return False, ''
    return True, b.get('grad') or b.get('y') or ''


def opponents(program):
    """{opp_slug: {'label', 'hitters': [...], 'pitchers': [...], 'dates': [...]}} for one program.
    Players seen last season and not yet this season stay on the page flagged 'returning', with their class year moved up."""
    import season
    win = season.window(program)
    rc = _returning_ctx(program)
    out = {}

    def slot(label):
        k = store.slugify(label) or 'unlabeled'
        return out.setdefault(k, {'slug': k, 'label': label, 'hitters': [], 'pitchers': [], 'dates': set()})

    for key, h in hitting.collect_scouting(program).items():
        if not any(season.in_window(p.get('date'), win) for p in h['pitches']):
            if rc and any(season.in_window(p.get('date'), rc['prev']) for p in h['pitches']):
                nm = hitting.display_name(h['name'])
                keep, yr = _carry(program, rc, h['opp_slug'], key, nm)
                if keep:
                    slot(h['opponent'])['hitters'].append({'key': key, 'name': nm, 'n': len(h['pitches']), 'returning': True, 'year': yr})
            continue
        s = slot(h['opponent'])
        s['hitters'].append({'key': key, 'name': hitting.display_name(h['name']), 'n': len(h['pitches'])})
        s['dates'] |= {p['date'] for p in h['pitches'] if p.get('date')}
    for slug in _opp_pitcher_files(program):
        data = outings.load(slug, real_only=True)
        if data.get('program') != program:
            continue
        by, prev_by = {}, {}
        for o in data['outings']:
            if season.in_window(o['date'], win):
                for r in o['rows']:
                    by.setdefault(r.get('Opponent') or 'Unlabeled opponent', []).append(r)
            elif rc and season.in_window(o['date'], rc['prev']):
                for r in o['rows']:
                    prev_by.setdefault(r.get('Opponent') or 'Unlabeled opponent', []).append(r)
        for opp, rows in by.items():
            s = slot(opp)
            name = _flip(rows[0].get('Pitcher'))
            velos = [float(r['RelSpeed']) for r in rows if str(r.get('RelSpeed') or '').replace('.', '', 1).isdigit()]
            s['pitchers'].append({'slug': slug, 'opp': s['slug'], 'name': name, 'n': len(rows), 'top': max(velos) if velos else None,
                                  'throws': (rows[0].get('PitcherThrows') or '')[:1].upper()})
            s['dates'] |= {(r.get('Date') or '')[:10] for r in rows if r.get('Date')}
        for opp, rows in prev_by.items():
            if opp in by:
                continue
            name = _flip(rows[0].get('Pitcher'))
            keep, yr = _carry(program, rc, store.slugify(opp) or 'unlabeled', 'p--' + slug, name)
            if not keep:
                continue
            s = slot(opp)
            velos = [float(r['RelSpeed']) for r in rows if str(r.get('RelSpeed') or '').replace('.', '', 1).isdigit()]
            s['pitchers'].append({'slug': slug, 'opp': s['slug'], 'name': name, 'n': len(rows), 'top': max(velos) if velos else None,
                                  'throws': (rows[0].get('PitcherThrows') or '')[:1].upper(), 'returning': True, 'year': yr})
    for s in out.values():
        s['hitters'].sort(key=lambda x: x['name'].split()[-1].lower())
        s['pitchers'].sort(key=lambda x: x['name'].split()[-1].lower())
        s['dates'] = sorted(s['dates'])
    return out


def team_data(program, opp_slug):
    """Team-dashboard numbers for one opponent: {'pitching': ..., 'hitting': ...} in the same shape as team.pitching_data / hitting_data.
    Pitching = the opposing pitchers we tracked; hitting = the opposing hitters our pitchers faced."""
    import team
    import season
    win = season.window(program)
    ps = []
    for slug in _opp_pitcher_files(program):
        data = outings.load(slug, real_only=True)
        if data.get('program') != program:
            continue
        outs = []
        for o in data['outings']:
            if not season.in_window(o['date'], win):
                continue
            rows = [r for r in o['rows'] if (store.slugify(r.get('Opponent') or '') or 'unlabeled') == opp_slug]
            if rows:
                outs.append({'date': o['date'], 'rows': rows})
        if outs:
            outs.sort(key=lambda x: x['date'], reverse=True)
            ps.append((slug, {'name': _flip(outs[0]['rows'][0].get('Pitcher')) or slug}, outs))
    hs = {k: h for k, h in hitting.collect_scouting(program).items() if h['opp_slug'] == opp_slug}
    hs = {k: dict(h, pitches=[p for p in h['pitches'] if season.in_window(p.get('date'), win)]) for k, h in hs.items()}
    hs = {k: h for k, h in hs.items() if h['pitches']}
    return {'pitching': team.pitching_from(ps), 'hitting': team.hitting_from(hs), 'cfg': team.load(program)}


def defense_data(program, opp_slug):
    """Defensive Positioning cards for one opponent's hitters, most plate appearances first: [{'key', 'name', 'pa', 'bip', 'bats', 'aligns': [...]}]."""
    import defense
    out = []
    for key, h in hitting.collect_scouting(program).items():
        if h['opp_slug'] != opp_slug:
            continue
        st = hitting.hitter_stats(h['pitches'])
        sides = {p['side'] for p in h['pitches'] if p.get('side')}
        out.append({'key': key, 'name': hitting.display_name(h['name']), 'pa': st['pa'] or 0, 'pitches': len(h['pitches']),
                    'bip': sum(1 for p in h['pitches'] if p.get('outcome') == 'inplay'),
                    'bats': 'S' if len(sides) > 1 else (next(iter(sides)) if sides else ''), 'aligns': defense.alignment(h['pitches'])})
    out.sort(key=lambda x: (-x['pa'], -x['bip'], x['name'].split()[-1].lower()))
    return out


# ---------------------------------------------------------------- pitch calling: what an opponent throws in each count
def _tagged(r):
    import catcher
    import re
    return catcher._FAM.get(re.sub(r'[^a-z0-9]', '', str(r.get('TaggedPitchType') or '').lower())) is not None


def _opp_rows(program, opp_slugs=None):
    """{opp_slug: {pitcher_slug: [rows]}}: every tagged pitch an opposing pitcher threw against this program (games and
    scrimmages uploaded with that opponent), all seasons. opp_slugs narrows it to those opponents."""
    out = {}
    for slug in _opp_pitcher_files(program):
        data = outings.load(slug, real_only=True)
        if data.get('program') != program:          # each program sees only its own uploads
            continue
        for o in data.get('outings') or []:
            for r in o['rows']:
                k = store.slugify(r.get('Opponent') or '') or 'unlabeled'
                if (opp_slugs is None or k in opp_slugs) and _tagged(r):
                    out.setdefault(k, {}).setdefault(slug, []).append(r)
    return out


def calling(program, opp_slugs, pitcher_slug=None):
    """An opponent's pitch calling by count, in the catcher report's format (catcher.calling / compare_calling): their mix of
    fastballs, breaking balls and offspeed pitches on the first pitch, ahead, even, behind and with two strikes, next to every
    other opponent this program has tracked (or, with pitcher_slug, one pitcher next to every other opposing pitcher).
    Only pitches with a tagged pitch type count. None when there are none."""
    import catcher
    allr = _opp_rows(program)
    mine, rest, arms = [], [], set()
    for k, by in allr.items():
        for ps, rows in by.items():
            if k in opp_slugs and (pitcher_slug is None or ps == pitcher_slug):
                mine += rows
                arms.add(ps)
            else:
                rest += rows
    if not mine:
        return None
    c = catcher.calling(mine)
    return {'call': c, 'call_cmp': catcher.compare_calling(c, catcher.calling(rest)), 'n': len(mine), 'arms': len(arms),
            'dates': sorted({str(r.get('Date') or '')[:10] for r in mine if r.get('Date')}),
            'teams': len({k for k in allr if k not in opp_slugs}) if not pitcher_slug else None}
