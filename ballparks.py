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


RECOVERED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'ballparks_recovered.json')


def _recovered(key, p):
    """Dec 2026 one-off: the first two traces (Long Beach State, Biola) were overwritten seconds later by a typed-in save of the same
    five numbers, which dropped the traced wall. data/ballparks_recovered.json (read from the deployed code) holds those traces; one is
    used only while the saved field still has exactly its five numbers."""
    try:
        with open(RECOVERED, encoding='utf-8') as f:
            r = json.load(f).get(key)
    except Exception:
        return p
    if r and not p.get('trace') and all(abs(int(p[k]) - int(r[k])) <= NUDGE for k in KEYS):
        return {**p, 'trace': nudge(r['trace'], r, p), 'raw': r['raw'], 'method': r.get('method', 'trace')}
    return p


NUDGE = 15          # ft: typed-in numbers this close to a trace correct it (the trace keeps its shape) instead of replacing it


def nudge(trace, was, now):
    """The traced wall moved so its five distances become `now`'s, the change spread smoothly between them (a pole typed as 335
    instead of the traced 337 moves that corner, not the whole wall)."""
    d = [float(now[k]) - float(was[k]) for k in KEYS]
    out = []
    for i, v in enumerate(trace):
        a = i - 45
        j = min(int((a + 45) // 22.5), 3)
        t = (a + 45 - j * 22.5) / 22.5
        out.append(round(v + d[j] + (d[j + 1] - d[j]) * t, 1))
    return out


def get(key):
    """The park on file for one school key, or None."""
    p = _load().get(key or '')
    return _recovered(key, p) if p and all(isinstance(p.get(k), (int, float)) for k in KEYS) else None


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


def save(key, dims, name='', src='', user='', traced=None):
    """Sets (dims) or clears (dims None) one school's park. `traced` (from_trace): the wall measured on an aerial photo, kept with the
    clicks so it can be edited later. Typed-in distances replace a trace; a trace keeps the typed-in ones it replaces as 'pub'."""
    d = _load()
    if dims:
        old = get(key) or {}
        if not traced and old.get('trace') and all(abs(int(dims[k]) - int(old[k])) <= NUDGE for k in KEYS):
            # the same or nearly the same numbers: keep the traced wall, corrected to them
            traced = {'trace': nudge(old['trace'], old, dims), 'raw': old.get('raw'), 'method': old.get('method', 'trace')}
            src = src or old.get('src', '')
        rec = {**{k: int(dims[k]) for k in KEYS}, 'name': ' '.join((name or '').split())[:60], 'src': (src or '')[:200],
               'by': user, 'at': datetime.date.today().isoformat()}
        if traced:
            rec.update(trace=traced['trace'], raw=traced['raw'], method=traced['method'])
            pub = old.get('pub') or ({k: old[k] for k in KEYS} if old and not old.get('trace') else None)
            if pub:
                rec['pub'] = pub
            if not rec['name'] and old.get('name'):
                rec['name'] = old['name']
        d[key] = rec
    else:
        d.pop(key, None)
    body = json.dumps(d, indent=1, ensure_ascii=False, sort_keys=True)
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    github_sync.atomic_write(PATH, body)
    github_sync.put_file('data/ballparks.json', body.encode('utf-8'))


def fence(park):
    """deg -> fence distance (ft) for a park: the traced wall (one distance per degree, pole to pole) when there is one, else a
    smooth curve (Catmull-Rom in angle) through the five published distances; flat beyond the foul poles."""
    tr = park.get('trace')
    if isinstance(tr, list) and len(tr) == 91:
        def rt(deg):
            a = max(-45.0, min(45.0, deg)) + 45
            i = min(int(a), 89)
            return tr[i] + (tr[i + 1] - tr[i]) * (a - i)
        return rt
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


# ---------------------------------------------------------------- tracing the wall on an aerial photo
FT_PER_M = 3.280839895
MIN_WALL, MAX_WALL = 5, 400


def _feet(home, p):
    """(east, north) feet from home plate to p; both (lat, lon). Local flat-earth scale, good to well under a foot across a ballpark."""
    phi = math.radians(home[0])
    m_lat = 111132.954 - 559.822 * math.cos(2 * phi) + 1.175 * math.cos(4 * phi)
    m_lon = 111412.84 * math.cos(phi) - 93.5 * math.cos(3 * phi)
    return (p[1] - home[1]) * m_lon * FT_PER_M, (p[0] - home[0]) * m_lat * FT_PER_M


def _pair(v):
    lat, lon = float(v[0]), float(v[1])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError
    return [round(lat, 7), round(lon, 7)]


def from_trace(home, wall, method='trace'):
    """Home plate and the clicked base of the wall, pole to pole (either direction), as (lat, lon) pairs ->
    ({'lf'..'rf'}, {'trace': 91 distances at -45..45 degrees, 'raw', 'method'}) or (None, error).
    Spray angles are measured from the line halfway between the two foul poles and scaled so the poles sit at 45 degrees, the same
    frame Trackman's direction uses (0 = center, + = right field)."""
    try:
        home = _pair(home)
        wall = [_pair(p) for p in wall]
    except (TypeError, ValueError, IndexError):
        return None, 'The trace could not be read. Start again.'
    if not MIN_WALL <= len(wall) <= MAX_WALL:
        return None, f'Click at least {MIN_WALL} points along the wall, from one foul pole to the other.'
    v = [_feet(home, p) for p in wall]
    L, R = v[0], v[-1]
    nl, nr = math.hypot(*L), math.hypot(*R)
    if nl < 150 or nr < 150:
        return None, 'The first and last wall points should be the foul poles, well away from home plate.'
    ax = (L[0] / nl + R[0] / nr, L[1] / nl + R[1] / nr)
    na = math.hypot(*ax)
    if na < 1e-6:
        return None, 'The two foul poles are on opposite sides of home plate. Check where home plate is.'
    ax = (ax[0] / na, ax[1] / na)

    def raw(p):                                              # + = counterclockwise of center field = the left-field side
        return math.degrees(math.atan2(ax[0] * p[1] - ax[1] * p[0], ax[0] * p[0] + ax[1] * p[1]))
    if raw(L) < 0:                                           # traced from right field to left field
        v, wall = v[::-1], wall[::-1]
        L, R = v[0], v[-1]
    span = raw(L) - raw(R)
    if not 70 <= span <= 110:
        return None, f'The foul lines come out {span:.0f} degrees apart (they should be close to 90). Check home plate and the two poles.'
    pts = sorted(((-raw(p) * 90 / span, math.hypot(*p)) for p in v), key=lambda t: t[0])
    trace = []
    for deg in range(-45, 46):
        for (a0, d0), (a1, d1) in zip(pts, pts[1:]):
            if a0 <= deg <= a1:
                trace.append(round(d0 + (d1 - d0) * ((deg - a0) / (a1 - a0) if a1 > a0 else 0), 1))
                break
        else:
            trace.append(round(pts[0][1] if deg < pts[0][0] else pts[-1][1], 1))
    gaps = max(b[0] - a[0] for a, b in zip(pts, pts[1:]))
    if gaps > 30:
        return None, 'Part of the wall has no points (a gap of more than 30 degrees). Add a few clicks there.'
    f = fence({'trace': trace})
    dims = {k: int(round(f(a))) for k, a in zip(KEYS, ANGLES)}
    bad = [LABELS[k] for k in KEYS if not LO <= dims[k] <= HI]
    if bad or min(trace) < 200 or max(trace) > 520:
        return None, f'Those distances do not look like a ballpark ({", ".join(bad) or "the wall"} is out of range). Check home plate.'
    return dims, {'trace': trace, 'raw': {'home': home, 'wall': wall}, 'method': method if method in ('trace', 'osm') else 'trace'}
