"""Gives the sample program's catchers (demo/) different pitch-calling habits, so the Pitch Calling section on the catcher pages has
something to show. Simulated data only; no real players.

Tyler Brandt calls more breaking balls with two strikes, more fastballs on the first pitch, and more fastballs (fewer changeups) when
the hitter is ahead. It works by swapping the pitch (type, velocity, spin and movement) between two pitches by the same pitcher that
Brandt caught: location, call and result stay where they were, and every pitcher throws exactly the same pitches overall, so his
arsenal and usage are unchanged. It also fixes the fall rows where Brandt was recorded catching his own pitches (Marcus Delgado caught them).

    python gen_demo_catchers.py      # run once after gen_demo.py / gen_demo_games.py; deterministic, and a no-op if already applied
"""
import glob
import json
import os
import random
import re

DEMO = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'demo', 'outings')
CATCHER, OTHER = 'Tyler Brandt', 'Marcus Delgado'
PITCH_FIELDS = ('TaggedPitchType', 'RelSpeed', 'SpinRate', 'SpinAxis', 'Tilt', 'InducedVertBreak', 'HorzBreak', 'VertBreak', 'pfxx', 'pfxz',
                'ZoneSpeed', 'VertApprAngle', 'HorzApprAngle', 'Extension')
FAM = {'fastball': 'FB', 'fourseamfastball': 'FB', 'sinker': 'FB', 'cutter': 'FB', 'twoseamfastball': 'FB',
       'slider': 'BRK', 'curveball': 'BRK', 'sweeper': 'BRK', 'knucklecurve': 'BRK', 'changeup': 'OFF', 'splitter': 'OFF'}
# (from count, family there, to count, family there, share of the possible pairs to swap)
SWAPS = [('two', 'FB', 'first', 'BRK', .55),     # two strikes: fastball -> breaking; first pitch: breaking -> fastball
         ('behind', 'OFF', 'ahead', 'FB', .60)]   # hitter ahead: changeup -> fastball; pitcher ahead: fastball -> changeup


def fam(r):
    return FAM.get(re.sub(r'[^a-z]', '', str(r.get('TaggedPitchType') or '').lower()))


def band(r):
    b, s = int(r['Balls']), int(r['Strikes'])
    if s == 2:
        return 'two'
    if b == 0 and s == 0:
        return 'first'
    if s > b:
        return 'ahead'
    if b > s:
        return 'behind'
    return 'even'


def main():
    rng = random.Random(20261202)
    files = sorted(f for f in glob.glob(os.path.join(DEMO, '*.json')) if not os.path.basename(f).startswith('opp-'))
    data = {f: json.load(open(f)) for f in files}
    rows = [r for d in data.values() for o in d['outings'] for r in o['rows'] if r.get('SessionType') == 'Intrasquad' and r.get('Catcher')]
    fixed = 0
    for r in rows:
        if r['Catcher'] == CATCHER and r.get('Pitcher') == 'Brandt, Tyler':
            r['Catcher'] = OTHER
            fixed += 1
    mine = [r for r in rows if r['Catcher'] == CATCHER and r.get('Balls') not in (None, '') and r.get('Strikes') not in (None, '')]
    # already applied? (two-strike breaking share well above the other catcher's)
    def share(rs, b, f):
        xs = [r for r in rs if band(r) == b]
        return sum(fam(r) == f for r in xs) / max(1, len(xs))
    theirs = [r for r in rows if r['Catcher'] == OTHER and r.get('Balls') not in (None, '')]
    if share(mine, 'two', 'BRK') - share(theirs, 'two', 'BRK') > .10:
        print('already applied; nothing to do')
        return
    swapped = 0
    for b1, f1, b2, f2, frac in SWAPS:
        by_p = {}
        for r in mine:
            by_p.setdefault(r['Pitcher'], {'a': [], 'b': []})
            if band(r) == b1 and fam(r) == f1:
                by_p[r['Pitcher']]['a'].append(r)
            elif band(r) == b2 and fam(r) == f2:
                by_p[r['Pitcher']]['b'].append(r)
        for p in sorted(by_p):
            a, b = by_p[p]['a'], by_p[p]['b']
            rng.shuffle(a)
            rng.shuffle(b)
            for x, y in list(zip(a, b))[:int(min(len(a), len(b)) * frac)]:
                for k in PITCH_FIELDS:
                    if k in x or k in y:
                        x[k], y[k] = y.get(k), x.get(k)
                swapped += 1
    for f, d in data.items():
        with open(f, 'w') as fh:
            json.dump(d, fh, separators=(',', ':'))
    print(f'{fixed} rows moved to {OTHER}; {swapped} pitch pairs swapped for {CATCHER}')


if __name__ == '__main__':
    main()
