"""Home ballparks, so a team's spray charts are drawn on the shape of its own field (Dec 2026).

A park is the five distances a school publishes for its field (left-field line, left-center, center, right-center, right-field line),
plus its name. The fence is a smooth curve through those five points (field_art draws it). A team with no park on file gets the
standard field (330 / 375 / 400 / 375 / 330).

Keyed by school: a program's id for the programs in the app (e.g. long_beach_state) and the opponent_sites key for opponents
(oppscout.team_for). data/ballparks.json: {school key: {'name', 'lf', 'lcf', 'cf', 'rcf', 'rf', 'src', 'by', 'at'}}.
Distances are facts about a field (published by the school), entered by staff or seeded here with the page they came from.
"""
import datetime
import json
import math
import os

import github_sync
import store

PATH = os.path.join(store.DATA_DIR, 'ballparks.json')
KEYS = ('lf', 'lcf', 'cf', 'rcf', 'rf')
ANGLES = (-45.0, -22.5, 0.0, 22.5, 45.0)          # spray direction: 0 = straight away center, + = right-field side
LABELS = {'lf': 'Left-field line', 'lcf': 'Left-center', 'cf': 'Center', 'rcf': 'Right-center', 'rf': 'Right-field line'}
STANDARD = {'lf': 330, 'lcf': 375, 'cf': 400, 'rcf': 375, 'rf': 330}
LO, HI = 250, 460                                  # feet; anything outside is a typo


def _load():
    try:
        with open(PATH, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def get(key):
    """The park on file for one school key, or None."""
    p = _load().get(key or '')
    return p if p and all(isinstance(p.get(k), (int, float)) for k in KEYS) else None


def for_program(program):
    return get(program)


def opp_key(label):
    """The school key for an opponent name: the season-report school it matches, else 'opp:<slug>' (still shared by every program)."""
    try:
        import oppscout
        k = oppscout.team_for(label or '')
    except Exception:
        k = None
    if k:
        return k
    low = (label or '').lower()
    try:                                             # an opponent that is itself a program in the app shares that program's field
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'sources.json'), encoding='utf-8') as f:
            src = json.load(f)
        for pk, v in src.items():
            if isinstance(v, dict) and low and (low == (v.get('label') or '').lower() or any(n in low for n in v.get('names') or [])):
                return pk
    except Exception:
        pass
    slug = store.slugify(label or '')
    return f'opp:{slug}' if slug else None


def for_opponent(label):
    """The home park of an opponent, from the name a program entered for it."""
    k = opp_key(label)
    return get(k) if k else None


def parse(form):
    """{'lf'..'rf': int} from a form, or (None, error)."""
    out = {}
    for k in KEYS:
        try:
            v = int(round(float((form.get(k) or '').strip())))
        except ValueError:
            return None, f'Enter all five distances in feet ({LABELS[k].lower()} is missing).'
        if not LO <= v <= HI:
            return None, f'{LABELS[k]} must be between {LO} and {HI} feet.'
        out[k] = v
    return out, None


def save(key, dims, name='', src='', user=''):
    """Sets (dims) or clears (dims None) one school's park."""
    d = _load()
    if dims:
        d[key] = {**{k: int(dims[k]) for k in KEYS}, 'name': ' '.join((name or '').split())[:60], 'src': (src or '')[:200],
                  'by': user, 'at': datetime.date.today().isoformat()}
    else:
        d.pop(key, None)
    body = json.dumps(d, indent=1, ensure_ascii=False, sort_keys=True)
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    github_sync.atomic_write(PATH, body)
    github_sync.put_file('data/ballparks.json', body.encode('utf-8'))


def fence(park):
    """deg -> fence distance (ft) for a park: a smooth curve (Catmull-Rom in angle) through the five published distances,
    flat beyond the foul poles."""
    ys = [float(park[k]) for k in KEYS]
    xs = ANGLES

    def r(deg):
        a = max(xs[0], min(xs[-1], deg))
        i = min(int((a - xs[0]) // 22.5), 3)
        t = (a - xs[i]) / 22.5
        p0 = ys[i - 1] if i > 0 else 2 * ys[0] - ys[1]
        p1, p2 = ys[i], ys[i + 1]
        p3 = ys[i + 2] if i + 2 < len(ys) else 2 * ys[-1] - ys[-2]
        t2, t3 = t * t, t * t * t
        return 0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
    return r


def line(park):
    """'335 · 380 · 395 · 380 · 330' (left to right)."""
    return ' · '.join(str(int(park[k])) for k in KEYS)


def caption(park):
    if not park:
        return ''
    return (park.get('name') + ': ' if park.get('name') else '') + line(park) + ' ft'


def _check():
    p = {'lf': 330, 'lcf': 375, 'cf': 400, 'rcf': 375, 'rf': 330}
    f = fence(p)
    assert all(abs(f(a) - p[k]) < 1e-6 for a, k in zip(ANGLES, KEYS))
    assert 375 < f(-10) < 400 and math.isfinite(f(60))
