"""Keeps the web-accessible data current: for every program in data/sources.json, read its official athletics site and update

  * box scores and play-by-play   data/boxscores/<program>/<year>.json   (new games, plus a re-read of the last week's games,
                                                                          since scorers post corrections)
  * roster numbers                data/boxscores/<program>/roster.json   (number, position, class, height, weight, B/T; no photos)
  * opponent logos                assets/schools/lib/                    (only opponents the library doesn't have yet)

The same pipeline NW Baseball Stats runs: scrape -> match names -> store per-game rows; the app adds up season lines and advanced
stats from those files when a page is opened.

Usage (from the repo root):
    python -m scrapers.run                       # every program, the current season
    python -m scrapers.run --program biola_university
    python -m scrapers.run --years 2025 2026     # specific seasons
    python -m scrapers.run --full                # re-read every box score of those seasons, not just new ones
    python -m scrapers.run --only box            # box | roster | logos (repeatable)

Exit code 0 when every program was read (even with nothing new), 1 when any site couldn't be read, so a failing site shows up as a
failed run in GitHub Actions.
"""
import argparse
import datetime
import io
import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import boxscores as bx                    # noqa: E402
from scrapers import sidearm              # noqa: E402

REFRESH_DAYS = 7                          # box scores this recent are read again (scorers fix plays and stats after posting)


def current_years(today=None):
    """The spring season(s) worth checking today: during January through July, this year's; otherwise next spring's (whose pages
    usually appear in the winter) and the one that just ended (late corrections)."""
    today = today or datetime.date.today()
    return [today.year] if today.month <= 7 else [today.year, today.year + 1]


def update_box(program, cfg, year, full=False, log=print):
    try:
        L = sidearm.season_links(cfg['site'], cfg.get('sport', 'baseball'), year)
    except Exception as e:
        if '404' in str(e):
            log(f'  {year}: no stats page yet')
            return 0
        raise
    old = bx.stored_season_raw(program, year) or {'games': []}
    by_id = {sidearm.box_id(g.get('url')): g for g in old['games']}
    recent = (datetime.date.today() - datetime.timedelta(days=REFRESH_DAYS)).isoformat()
    games, new, redo, failed = [], 0, 0, 0
    guessed = []                                              # (index in games, raw page) for games whose side no label settled
    for link in L['links']:
        bid = sidearm.box_id(link)
        have = by_id.get(bid)
        if have and not full and have['date'] < recent:
            games.append(have)
            continue
        try:
            raw = sidearm.extract_page(sidearm.fetch(link if link.startswith('http') else cfg['site'] + link))
        except Exception as e:
            log(f'  could not read {link}: {e}')
            failed += 1
            if have:
                games.append(have)
            continue
        raw['url'] = link
        g = bx.parse_game(raw, program)
        if not g:
            log(f'  could not parse {link} (kept the stored copy)' if have else f'  could not parse {link} (not a finished game yet?)')
            if have:
                games.append(have)
            continue
        if have:
            redo += 1
        else:
            new += 1
        if g.get('side') == 'guess':
            guessed.append((len(games), raw))
        games.append(g)
    if guessed:
        games, fixed = _settle_sides(program, year, games, guessed)
        log(f'  {year}: {len(guessed)} box scores did not name the program; sides set from its players in {fixed}'
            + (f', still unsure in {len(guessed) - fixed}' if fixed < len(guessed) else ''))
    _schedule_names(program, cfg, year, games, log)
    changed = new or (redo and json.dumps(games, sort_keys=True) != json.dumps(old['games'], sort_keys=True)) or L['record'] != old.get('record')
    if changed or full:
        bx.save_season(program, year, games, L['record'], cfg['site'])
    log(f'  {year}: {len(L["links"])} box scores on the site, {new} new, {redo} re-read, {failed} unreadable, record {L["record"]}'
        + ('' if changed else ' (no change)'))
    return new


def _known_players(program, year, games):
    """person_key names of the program's own players around `year`: its roster (that spring and the ones next to it) and the 'us'
    side of every game this season whose side a label settled."""
    known = set()
    for g in games:
        if g.get('side') in ('name', 'roster'):
            for p in (g.get('bat') or {}).get('us', []) + (g.get('pit') or {}).get('us', []):
                known.add(bx.person_key(p.get('name')))
    try:
        ro = json.load(open(os.path.join(bx.BOX_DIR, program, 'roster.json')))
        for p in ro.values():
            if {str(int(year) - 1), str(int(year)), str(int(year) + 1)} & set((p.get('years') or {}).keys()):
                known.add(bx.person_key(p.get('name')))
    except Exception:
        pass
    return known - {''}


def _settle_sides(program, year, games, guessed):
    """Reads again the games whose box score named neither team as the program, now knowing the season's own players."""
    known = _known_players(program, year, games)
    fixed = 0
    for i, raw in guessed:
        g = bx.parse_game(raw, program, known=known)
        if g:
            fixed += g.get('side') == 'roster'
            games[i] = g
    return games, fixed


def _schedule_names(program, cfg, year, games, log=print):
    """Each game's opponent as the program's own schedule page names it ('Cal State LA'), in place of the box score's label
    ('CSULA', 'WOU BB'), so one opponent reads the same all season. Best effort: the box-score label stays when the page can't be read."""
    try:
        own = cfg.get('names') or ()
        items = sidearm.schedule_logos(cfg['site'], cfg.get('sport', 'baseball'), year, exclude=own)
    except Exception as e:
        log(f'  {year}: schedule names not read ({e})')
        return
    import collections
    import schedule as sched
    by_box = {b: sched._clean_opp(it['name']) for it in items if (it.get('name') or '').strip() for b in it.get('box') or ()}
    for g in games:
        n = by_box.get(sidearm.box_id(g.get('url')))
        if n and not bx._is_us(n, program) and n.lower() != (g.get('us_label') or '').lower():
            g['opp'] = n
    same_team(games)


def _team_key(name):
    """Names with the same logo in the library are the same team ('Central Wash.', 'CWU'); otherwise the words, less
    'University', 'College' and 'The'."""
    import pipeline
    b = pipeline.school_badge_file(name, None)
    if b:
        return 'logo:' + b[0]
    return ' '.join(w for w in re.sub(r'[^a-z0-9 ]', ' ', (name or '').lower()).split() if w not in ('university', 'the', 'college'))


def same_team(games):
    """One spelling per opponent in a season: 'Central Wash.' and 'Central Washington', or 'Western Oregon' and 'Western Oregon
    University', become the more common one."""
    import collections
    by_key = collections.defaultdict(collections.Counter)
    for g in games:
        by_key[_team_key(g['opp'])][g['opp']] += 1
    for g in games:
        g['opp'] = by_key[_team_key(g['opp'])].most_common(1)[0][0]


def update_ranks(program, cfg, year, log=print):
    """Opponents' national ranks as the season's schedule page prints them ('#4 Point Loma'): data/ranks/ (ranks.py)."""
    import ranks
    try:
        games = sidearm.schedule_games(cfg['site'], cfg.get('sport', 'baseball'), year)
    except Exception as e:
        log(f'  {year} ranks: schedule not available ({e})')
        return
    n = ranks.save(program, year, games)
    log(f'  {year} ranks: {n} game(s) against a ranked opponent')


def update_roster(program, cfg, year, log=print):
    try:
        players = sidearm.roster(cfg['site'], cfg.get('sport', 'baseball'), year)
    except Exception as e:
        log(f'  {year} roster: not available ({e})')
        return
    if not players:
        log(f'  {year} roster: page had no players')
        return
    hit, miss = bx.update_roster(program, year, players)
    log(f'  {year} roster: {len(players)} players ({hit} matched to box scores, {miss} with no games yet)')


def update_logos(program, cfg, year, log=print):
    """Adds opponents the logo library doesn't know yet (by every name the box scores and schedule use for them)."""
    import pipeline
    from PIL import Image
    lib_dir = os.path.join(pipeline.APP_DIR, 'assets', 'schools', 'lib')
    idx_path = os.path.join(lib_dir, 'index.json')
    try:
        with open(idx_path) as f:
            idx = json.load(f)
    except (OSError, ValueError):
        idx = {}
    try:
        sched = sidearm.schedule_logos(cfg['site'], cfg.get('sport', 'baseball'), year, exclude=cfg.get('names') or ())
    except Exception as e:
        log(f'  {year} logos: schedule not available ({e})')
        return
    S = bx.stored_season_raw(program, year) or {'games': []}
    opp_by_id = {sidearm.box_id(g.get('url')): g['opp'] for g in S['games']}
    own = [n.lower() for n in cfg.get('names') or ()]
    added = 0
    by_img = {}
    for x in sched:
        if not x.get('img') or any(n in (x.get('name') or '').lower() for n in own):
            continue
        names = by_img.setdefault(x['img'], set())
        if x.get('name'):
            names.add(x['name'])
        for b in x.get('box') or []:
            n = opp_by_id.get(b)
            if n and not any(o in n.lower() for o in own):        # a box score that named the program itself is no spelling of the opponent
                names.add(n)
    import schedule as sched
    for img, names in by_img.items():
        names = set(names) | {sched._clean_opp(n) for n in names}        # '1-seed Tampa' is also learned as 'Tampa'
        keys = {pipeline._lib_norm(n) for n in names} - {''}
        keys = {k for k in keys if k not in ('ncaa', 'tbd', 'tba')}
        if not keys:
            continue
        known = [k for k in keys if k in idx]
        if known:                                       # already in the library: just teach it any new spellings
            for k in keys - set(known):
                idx[k] = idx[known[0]]
            continue
        try:
            data = sidearm.logo_bytes(cfg['site'], img)
            im = Image.open(io.BytesIO(data)).convert('RGBA')
        except Exception as e:
            log(f'  logo for {sorted(names)[0]}: could not read ({e})')
            continue
        bb = im.getbbox()
        if bb:
            im = im.crop(bb)
        im.thumbnail((180, 180))
        px = [p for p in im.getdata() if p[3] > 40]
        white = sum(1 for p in px if p[0] > 225 and p[1] > 225 and p[2] > 225) / max(1, len(px))
        fn = 'opp_' + re.sub(r'[^a-z0-9]+', '_', max(keys, key=len))[:40] + '.png'
        os.makedirs(lib_dir, exist_ok=True)
        im.save(os.path.join(lib_dir, fn), optimize=True)
        for k in keys:
            idx[k] = [fn, '#FFFFFF' if white < 0.6 else '#22303A']
        added += 1
    with open(idx_path, 'w') as f:
        json.dump(idx, f, indent=0, sort_keys=True)
    log(f'  {year} logos: {added} new opponent logo(s)')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--program', action='append', help='only this program (repeatable)')
    ap.add_argument('--years', type=int, nargs='+', help='seasons to read (default: the current one)')
    ap.add_argument('--full', action='store_true', help='re-read every box score, not just new and recent ones')
    ap.add_argument('--only', action='append', choices=['box', 'roster', 'logos', 'ranks'], help='just these parts (repeatable)')
    a = ap.parse_args(argv)
    parts = set(a.only or ['box', 'roster', 'logos', 'ranks'])
    years = a.years or current_years()
    progs = {k: v for k, v in bx.PROGRAMS.items() if not a.program or k in a.program}
    ok = True
    total_new = 0
    for program, cfg in progs.items():
        print(f"{cfg.get('label', program)} ({cfg['site']})")
        for year in years:
            try:
                if 'box' in parts:
                    total_new += update_box(program, cfg, year, a.full)
                if 'roster' in parts:
                    update_roster(program, cfg, year)
                if 'logos' in parts:
                    update_logos(program, cfg, year)
                if 'ranks' in parts:
                    update_ranks(program, cfg, year)
            except Exception as e:
                ok = False
                print(f'  {year}: FAILED: {e}')
                traceback.print_exc(limit=2)
    print(f'Done: {total_new} new game(s).')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
