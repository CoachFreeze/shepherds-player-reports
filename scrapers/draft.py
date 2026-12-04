"""MLB draft results, so scouting reports know which opponents' players signed pro contracts and won't be back.

Reads the year's draft from MLB's public stats API and keeps only what the reports need about each college pick: name, school,
round, overall pick, the club that took him, and whether a signing bonus is reported (no bonus once the signing deadline has
passed means he didn't sign and went back to school). No stats, bios or scouting text are stored.
    python -m scrapers.draft                # the most recent draft (this year's from July on)
    python -m scrapers.draft --year 2026
Output: data/draft/<year>.json
"""
import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import store                              # noqa: E402
from scrapers import sidearm              # noqa: E402

API = 'https://statsapi.mlb.com/api/v1/draft/{}'
OUT_DIR = os.path.join(store.BUILD_DIR, 'data', 'draft')


def latest_year(today=None):
    today = today or datetime.date.today()
    return today.year if today.month >= 7 else today.year - 1


def read(year):
    d = json.loads(sidearm.fetch(API.format(year)))
    out = []
    for r in (d.get('drafts') or {}).get('rounds') or []:
        for p in r.get('picks') or []:
            sch = p.get('school') or {}
            if not (sch.get('schoolClass') or '').startswith(('4YR', 'JC')):
                continue                                          # high school picks never played college ball
            per = p.get('person') or {}
            name = per.get('fullName') or ''
            if not name:
                continue
            out.append({'name': name, 'alt': f"{per.get('firstName') or ''} {per.get('lastName') or ''}".strip(),
                        'school': sch.get('name') or '', 'cls': sch.get('schoolClass') or '', 'round': str(p.get('pickRound') or ''),
                        'pick': p.get('pickNumber'), 'club': ((p.get('team') or {}).get('name') or ''),
                        'signed': bool(p.get('signingBonus'))})
    return out


def update(year, log=print):
    picks = read(year)
    if not picks:
        log(f'{year} draft: nothing posted yet')
        return False
    path = os.path.join(OUT_DIR, f'{year}.json')
    try:
        with open(path) as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    if old.get('picks') == picks:
        log(f'{year} draft: no change')
        return False
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(path, 'w') as f:
        json.dump({'year': year, 'read': datetime.date.today().isoformat(), 'picks': picks}, f, separators=(',', ':'), ensure_ascii=False)
    log(f'{year} draft: {len(picks)} college picks, {sum(p["signed"] for p in picks)} signed')
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--year', type=int, nargs='+')
    a = ap.parse_args(argv)
    for y in a.year or [latest_year()]:
        try:
            update(y)
        except Exception as e:
            print(f'{y} draft: not available ({e})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
