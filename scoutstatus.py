"""A coach's own call on whether an opponent's player is back next spring ("He's gone" / "He's back"), set on the season scouting
report. Coaches often hear about a transfer, an injury or a player leaving the team long before a roster changes, so their call
outranks everything the report works out for itself. Private to the program that made it, and kept per opponent and per season
(a call about the 2026 roster doesn't carry into the 2027 report).

data/scout_status.json: {program: {opponent key: {season: {player name key: {'st': 'gone'|'back', 'note', 'by', 'at'}}}}}
"""
import datetime
import json
import os

import github_sync
import store

PATH = os.path.join(store.DATA_DIR, 'scout_status.json')
NOTE_MAX = 80


def _load():
    try:
        with open(PATH, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def for_team(program, team, season):
    """{player name key: {'st', 'note', 'by', 'at'}} for one opponent's season report."""
    return ((_load().get(program) or {}).get(team) or {}).get(str(season)) or {}


def save(program, team, season, key, st, note='', user=''):
    """Sets (st 'gone' or 'back') or clears (any other st) one call."""
    d = _load()
    seasons = d.setdefault(program, {}).setdefault(team, {})
    calls = seasons.setdefault(str(season), {})
    if st in ('gone', 'back'):
        calls[key] = {'st': st, 'note': ' '.join((note or '').split())[:NOTE_MAX], 'by': user, 'at': datetime.date.today().isoformat()}
    else:
        calls.pop(key, None)
    if not calls:
        seasons.pop(str(season), None)
    if not seasons:
        d[program].pop(team, None)
    if not d[program]:
        d.pop(program, None)
    body = json.dumps(d, separators=(',', ':'), ensure_ascii=False, sort_keys=True)
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    github_sync.atomic_write(PATH, body)
    github_sync.put_file('data/scout_status.json', body.encode('utf-8'))
