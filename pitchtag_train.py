"""
Rebuilds pitchtag_model.json (see pitchtag.py) from the pitches people have tagged, and tests it on pitchers it has never seen.

  PYTHONPATH=. python3 pitchtag_train.py            test only: each pitcher is named by a model built without him
  PYTHONPATH=. python3 pitchtag_train.py --write    also rewrite the model file

Run by hand (needs numpy, which the site doesn't). Rows the app named itself are left out until a coach confirms them, and so are Full
Swing rows (no movement). The file holds only each type's usual shape and spread.
"""
import collections
import glob
import json
import os
import sys
from multiprocessing import Pool

import numpy as np

import pitchtag as pt

K = len(pt.TYPES)
FAMILY = ('fastball', 'fastball', 'slider', 'slider', 'slider', 'curve', 'change', 'change')
TRACKMAN_AUTO = {'Four-Seam': 0, 'Sinker': 1, 'Cutter': 2, 'Slider': 3, 'Sweeper': 4, 'Curveball': 5, 'Changeup': 6, 'Splitter': 7}


def pitchers():
    seen, out = set(), collections.defaultdict(list)
    for p in sorted(glob.glob('data/outings/*.json')):
        slug = os.path.basename(p)[:-5]
        with open(p, encoding='utf-8') as f:
            data = json.load(f)
        for o in data.get('outings', []):
            for r in o['rows']:
                uid = r.get('PitchUID') or (slug, o['id'], r.get('PitchNo'))
                if uid in seen or r.get('Source') or not pt.measured(r) or pt._known_type(r) is None:
                    continue
                seen.add(uid)
                out[r.get('Pitcher')].append({**r, '_d': o['id']})
    return dict(out)


def fit(groups):
    """Each type's average as a function of the pitcher's fastball shape, its spread between pitchers and within a pitcher."""
    per, W, wn, use = [[] for _ in range(K)], [np.zeros((4, 4)) for _ in range(K)], np.zeros(K), np.ones(K) * .3
    for rows in groups:
        X, a = pt.features(rows)
        y = np.array([pt._known_type(r) for r in rows])
        ok = np.array([x[3] is not None for x in X])
        for k in range(K):
            use[k] += (y == k).mean()
            x = np.array([v for v, i, j in zip(X, y == k, ok) if i and j], dtype=float)
            if not len(x):
                continue
            mid = np.median(x, 0) if len(x) > 2 else x.mean(0)
            per[k].append((mid, a, len(x)))
            if len(x) > 2:
                d = x - mid
                q = (d ** 2).sum(1)
                d = d[q < np.quantile(q, .95) + 1e-9]                # mis-tags shouldn't widen the spread
                W[k] += d.T @ d
                wn[k] += len(d) - 1
    pooled, mean, between, within = sum(W) / wn.sum(), [], [], []
    for k in range(K):
        w = np.array([n / (n + 2) for _, _, n in per[k]])
        Y, A = np.array([p[0] for p in per[k]]), np.array([p[1] for p in per[k]])
        R, mu = np.diag([.01, 3., 3.]), (w[:, None] * Y).sum(0) / w.sum()
        C = np.linalg.solve(A.T @ (w[:, None] * A) + R, A.T @ (w[:, None] * Y) + R @ np.array([mu, mu * 0, mu * 0]))
        E = Y - A @ C
        mean.append(C)
        between.append((E.T @ (w[:, None] * E) + 3 * np.eye(4)) / (w.sum() + 6))
        within.append((W[k] + 40 * pooled) / (wn[k] + 40) * 1.1)
    r = lambda M: [np.round(m, 4).tolist() for m in M]
    return {'types': list(pt.TYPES), 'use': np.round(use / use.sum(), 4).tolist(), 'mean': r(mean), 'between': r(between), 'within': r(within)}


def _test(args):
    """One pitcher, named by a model built without him: cold, and (later outings) after his earlier outings' tags are known."""
    name, P = args
    mod = fit([v for n, v in P.items() if n != name])
    rows = P[name]
    y = [pt._known_type(r) for r in rows]
    cold = [(t, g, s, TRACKMAN_AUTO.get(r.get('AutoPitchType'))) for t, r, (g, s) in zip(y, rows, pt.classify(rows, model=mod))]
    learned = []
    for d in sorted({r['_d'] for r in rows})[1:]:
        sub = [r for r in rows if r['_d'] <= d]
        known = {i: pt._known_type(r) for i, r in enumerate(sub) if r['_d'] < d}
        learned += [(pt._known_type(r), g, s, None) for i, (r, (g, s)) in enumerate(zip(sub, pt.classify(sub, known, mod))) if i not in known]
    return cold, learned


def _score(pairs):
    n = len(pairs) or 1
    return f'{len(pairs)} pitches: same type {sum(a == b for a, b in pairs) / n:.1%}, same family {sum(FAMILY[a] == FAMILY[b] for a, b in pairs) / n:.1%}'


if __name__ == '__main__':
    P = pitchers()
    with Pool() as pool:
        res = pool.map(_test, [(n, P) for n in P], chunksize=1)
    cold, learned = [x for c, _ in res for x in c], [x for _, l in res for x in l]
    print(f'{len(P)} pitchers')
    print('never seen him        ', _score([(t, g) for t, g, _, _ in cold]))
    print('earlier outings tagged', _score([(t, g) for t, g, _, _ in learned]))
    au = [(t, g, a) for t, g, _, a in cold if a is not None]
    print("Trackman's own guess  ", _score([(t, a) for t, _, a in au]))
    print('  ours, same pitches  ', _score([(t, g) for t, g, _ in au]))
    print('sure                  ', _score([(t, g) for t, g, s, _ in cold if s >= pt.CHECK_BELOW]))
    print('asked to check        ', _score([(t, g) for t, g, s, _ in cold if s < pt.CHECK_BELOW]))
    if '--write' in sys.argv:
        with open(pt.MODEL_PATH, 'w', encoding='utf-8') as f:
            json.dump(fit(list(P.values())), f, separators=(',', ':'))
        print('wrote', pt.MODEL_PATH)
