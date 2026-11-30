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
        games.append(g)
    changed = new or (redo and json.dumps(games, sort_keys=True) != json.dumps(old['games'], sort_keys=True)) or L['record'] != old.get('record')
    if changed or full:
        bx.save_season(program, year, games, L['record'], cfg['site'])
    log(f'  {year}: {len(L["links"])} box scores on the site, {new} new, {redo} re-read, {failed} unreadable, record {L["record"]}'
        + ('' if changed else ' (no change)'))
    return new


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
            if opp_by_id.get(b):
                names.add(opp_by_id[b])
    for img, names in by_img.items():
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
    ap.add_argument('--only', action='append', choices=['box', 'roster', 'logos'], help='just these parts (repeatable)')
    a = ap.parse_args(argv)
    parts = set(a.only or ['box', 'roster', 'logos'])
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
            except Exception as e:
                ok = False
                print(f'  {year}: FAILED: {e}')
                traceback.print_exc(limit=2)
    print(f'Done: {total_new} new game(s).')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
