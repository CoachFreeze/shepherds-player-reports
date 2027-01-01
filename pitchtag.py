"""
Names a pitch's type from what was measured (Jan 2027), so a program whose tracking system leaves pitch types blank doesn't have to tag
every pitch by hand. Built for Yakkertech programs; it works on any row in our (Trackman) shape.

  fill(rows, known)   names the untagged rows of ONE pitcher in place. A tag a person gave is never touched.

What it reads: velocity next to his own fastball, induced vertical break, horizontal break (mirrored for lefties, so arm side is always
positive) and spin rate, plus how his fastball moves (a stand-in for arm slot). How it decides:
  1. group his pitches by shape, starting from what each pitch type usually looks like for a fastball like his (pitchtag_model.json)
     and letting each group move to where his own pitches sit;
  2. name each whole group, so one odd slider keeps the name of the other sliders;
  3. tags a person has given this pitcher (the file's own, a coach's corrections, confirmed outings) vote on the names of his groups.
4-seam and sinker are told apart by movement only: many pitchers' two fastballs are the same pitch under two tags, so a group is
called a sinker only when its arm-side run clearly beats its ride.

A named row carries AutoTag = how sure it is (0 to 1) until a coach corrects or confirms it (outings.retag / outings.confirm_types).
The model file holds averages and spreads by pitch type only: no pitcher, team or pitch. Rebuild and test it with pitchtag_train.py.
No numpy here: it isn't installed on Render.
"""
import json
import math
import os

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pitchtag_model.json')
TYPES = ('Fastball', 'Sinker', 'Cutter', 'Slider', 'Sweeper', 'Curveball', 'ChangeUp', 'Splitter')     # as stored in TaggedPitchType
SCALE = (3.0, 5.0, 5.0, 200.0)          # mph, in, in, rpm
CHECK_BELOW = 0.7                       # less sure than this: the coach is asked to look
SINKER_EDGE = -6.0                      # ride minus arm-side run (in) below which a fastball is a sinker
PRIOR = 10                              # pitches' worth of weight on the usual mix of types
VOTES = 5                               # pitches' worth of weight on the model's own name for a group, against his known tags
MAX_KNOWN = 250
_D = 4
_model = None


def _num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def untagged(r):
    return str(r.get('TaggedPitchType') or '').strip().lower() in ('', 'undefined', 'untagged', 'unknown', 'none', 'null', 'nan')


def _known_type(r):
    """The index of the type a person gave this row, or None (untagged, our own guess, or a type we don't name)."""
    if r.get('AutoTag') or untagged(r):
        return None
    k = str(r['TaggedPitchType']).lower().replace(' ', '').replace('-', '').replace('_', '')
    k = {'fourseamfastball': 'fastball', 'fourseam': 'fastball', '4seam': 'fastball', 'twoseamfastball': 'sinker', 'twoseam': 'sinker',
         'oneseamfastball': 'sinker', 'curve': 'curveball', 'knucklecurve': 'curveball', 'change': 'changeup', 'splitfinger': 'splitter'}.get(k, k)
    return next((i for i, t in enumerate(TYPES) if t.lower() == k), None)


def _median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def measured(r):
    return all(_num(r.get(k)) is not None for k in ('RelSpeed', 'InducedVertBreak', 'HorzBreak')) and _num(r.get('RelSpeed')) > 40


def nameable(r):
    """Untagged, with the movement needed to name it. Source marks a converted Full Swing row, which has none."""
    return untagged(r) and not r.get('Source') and measured(r)


def throws_left(rows):
    """From the file, else from which side of the rubber he releases the ball."""
    for r in rows:
        h = str(r.get('PitcherThrows') or '').strip().lower()[:1]
        if h in ('l', 'r'):
            return h == 'l'
    sides = [s for s in (_num(r.get('RelSide')) for r in rows) if s is not None]
    return bool(sides) and _median(sides) < 0


def features(rows):
    """(per-pitch [velo vs fastball, ride, arm-side run, spin vs fastball], the fastball's shape), all scaled. Spin may be None."""
    sgn = -1 if throws_left(rows) else 1
    X = [[_num(r['RelSpeed']), _num(r['InducedVertBreak']), _num(r['HorzBreak']) * sgn, _num(r.get('SpinRate'))] for r in rows]
    v = sorted((x[0] for x in X), reverse=True)
    near = v[min(len(v) - 1, int(len(v) * .05))]                     # his top speed, past a lone misread
    fast = [x for x in X if x[0] >= near - 4]
    mid = _median([x[2] for x in fast])
    fast = [x for x in fast if x[2] > mid - 8] or fast
    fv, fi, fh = (_median([x[j] for x in fast]) for j in range(3))
    sp = [x[3] for x in fast if x[3]] or [x[3] for x in X if x[3]]
    fs = _median(sp) if sp else None
    out = [[(x[0] - fv) / SCALE[0], x[1] / SCALE[1], x[2] / SCALE[2], (x[3] - fs) / SCALE[3] if x[3] and fs else None] for x in X]
    return out, [1.0, fi / 5 - 2.5, fh / 5 - 2.2]


# --- small matrix helpers (4x4, symmetric positive definite) -----------------

def _chol(S):
    L = [[0.0] * _D for _ in range(_D)]
    for i in range(_D):
        for j in range(i + 1):
            s = S[i][j] - sum(L[i][k] * L[j][k] for k in range(j))
            L[i][j] = math.sqrt(max(s, 1e-9)) if i == j else s / L[j][j]
    return L


def _solve(L, b):
    """x with L L' x = b."""
    y = [0.0] * _D
    for i in range(_D):
        y[i] = (b[i] - sum(L[i][k] * y[k] for k in range(i))) / L[i][i]
    x = [0.0] * _D
    for i in reversed(range(_D)):
        x[i] = (y[i] - sum(L[k][i] * x[k] for k in range(i + 1, _D))) / L[i][i]
    return x


def _logp(x, m, L):
    """Heavy-tailed fit of a pitch to a group. A missing spin rate (the last measure) is simply left out."""
    d = _D if x[3] is not None else _D - 1
    z, q, det = [0.0] * d, 0.0, 0.0
    for i in range(d):
        z[i] = (x[i] - m[i] - sum(L[i][k] * z[k] for k in range(i))) / L[i][i]
        q += z[i] * z[i]
        det += math.log(L[i][i])
    return -det - (6 + d) / 2 * math.log1p(q / 6)


def _add(A, B):
    return [[a + b for a, b in zip(x, y)] for x, y in zip(A, B)]


def load_model():
    global _model
    if _model is None:
        with open(MODEL_PATH, encoding='utf-8') as f:
            _model = json.load(f)
    return _model


def classify(rows, known=None, model=None, rounds=30):
    """rows: one pitcher's measured rows. known: {row index: type index} given by a person. -> [(type index, how sure)]."""
    mod = model or load_model()
    X, a = features(rows)
    K, N, use = len(TYPES), len(X), mod['use']
    usual = [[sum(a[i] * mod['mean'][k][i][j] for i in range(3)) for j in range(_D)] for k in range(K)]
    m, mix = [list(u) for u in usual], list(use)
    chol = [_chol(_add(mod['within'][k], mod['between'][k])) for k in range(K)]
    first = R = None
    for _ in range(rounds):
        R, prev = [], R
        for x in X:
            l = [math.log(mix[k] + 1e-9) + _logp(x, m[k], chol[k]) for k in range(K)]
            hi = max(l)
            e = [math.exp(v - hi) for v in l]
            t = sum(e)
            R.append([v / t for v in e])
        first = first or R
        if prev and max(abs(p - q) for A, B in zip(R, prev) for p, q in zip(A, B)) < .01:
            break
        for k in range(K):
            n = sum(r[k] for r in R)
            mix[k] = (n + PRIOR * use[k]) / (N + PRIOR)
            W, B = mod['within'][k], mod['between'][k]
            if n < .05:
                m[k], chol[k] = list(usual[k]), _chol(_add(W, B))
                continue
            avg = [sum(r[k] * (x[j] if x[j] is not None else m[k][j]) for r, x in zip(R, X)) / n for j in range(_D)]
            S = _chol([[B[i][j] + W[i][j] / n for j in range(_D)] for i in range(_D)])
            pull = _solve(S, [avg[j] - usual[k][j] for j in range(_D)])
            m[k] = [usual[k][i] + sum(B[i][j] * pull[j] for j in range(_D)) for i in range(_D)]
            cols = [_solve(S, [B[i][j] for i in range(_D)]) for j in range(_D)]           # what is still uncertain about his average
            left = [[B[i][j] - sum(B[i][q] * cols[j][q] for q in range(_D)) for j in range(_D)] for i in range(_D)]
            chol[k] = _chol(_add(W, left))
    # name the groups: every pitch's first read, averaged over the group, then his known tags
    names = []
    for k in range(K):
        n = sum(r[k] for r in R) + 1e-9
        g = [sum(r[k] * f[j] for r, f in zip(R, first)) / n for j in range(K)]
        ride, run = (sum(r[k] * x[j] for r, x in zip(R, X)) / n * SCALE[j] for j in (1, 2))
        fb = g[0] + g[1]
        sink = .9 if ride - run < SINKER_EDGE else .1
        g[0], g[1] = fb * (1 - sink), fb * sink
        if known:
            votes = [0.0] * K
            for i, t in known.items():
                votes[t] += R[i][k]
            nv = sum(votes)
            g = [(VOTES * p + v) / (VOTES + nv) for p, v in zip(g, votes)]
        names.append(g)
    out = []
    for r in R:
        q = [sum(r[k] * names[k][j] for k in range(K)) for j in range(K)]
        t, best = sum(q), max(range(K), key=q.__getitem__)
        out.append((best, q[best] / t if t else 0.0))
    return out


def fill(rows, known=()):
    """Names one pitcher's untagged rows in place; `known` is his earlier rows, whose human tags teach it his pitches. -> how many."""
    todo = [r for r in rows if nameable(r)]
    if not todo:
        return 0
    ours = {id(r) for r in todo}
    past = [r for r in rows if id(r) not in ours and measured(r) and _known_type(r) is not None]
    past += [r for r in known if not r.get('Source') and measured(r) and _known_type(r) is not None]
    allr = todo + past[:MAX_KNOWN]
    res = classify(allr, {i: _known_type(r) for i, r in enumerate(allr) if i >= len(todo)})
    for r, (t, sure) in zip(todo, res):
        r['TaggedPitchType'] = TYPES[t]
        r['AutoTag'] = f'{sure:.2f}'
    return len(todo)


def sure(r):
    """How sure the app was of a row it named itself, or None once a person has named or confirmed it."""
    return _num(r.get('AutoTag'))


def to_check(r):
    s = sure(r)
    return s is not None and s < CHECK_BELOW
