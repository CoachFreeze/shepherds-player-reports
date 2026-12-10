"""
Hitting beta: hitter profiles from tracking-system pitch data.

Layout
  1. ADAPTERS   -- one small function per tracking system that turns a raw CSV row into the common
                   pitch dict below. Trackman is built; FullSwing / Yakkertech / Rapsodo are stubs
                   that only need a column map when their sample CSVs are available.
  2. DECISIONS  -- swing-decision classification (region of the zone x swing/take -> good/bad/neutral)
  3. STATS      -- plate discipline + batted-ball quality for one hitter
  4. CHARTS     -- decision chart (zone map) and spray chart wrapper
  5. STORE      -- hitters are discovered in the stored outings (every Batter in every pitcher file)

Common pitch dict:
  batter, side (L/R/None), date, pitcher, pitch_type, x, z (plate location, ft, catcher's view),
  outcome (ball|cs|whiff|foul|inplay|hbp|unk), ev, la, direction, distance, hit_type, balls, strikes, src
"""
import json
import math
import os
import re

import extract as e
import headshots
import github_sync
import field_art
import outings as outings_mod
import roster as roster_mod
import savant_components as sc
import store
import batted
import cache

# ---------------------------------------------------------------- 1. adapters
_HIT_TYPES = {'GroundBall': 'GB', 'LineDrive': 'LD', 'FlyBall': 'FB', 'Popup': 'PU', 'Bunt': 'BUNT'}


_PLAY_RESULT = {'Single': '1B', 'Double': '2B', 'Triple': '3B', 'HomeRun': 'HR', 'Out': 'OUT', 'Error': 'ERR', 'FieldersChoice': 'FC', 'Sacrifice': 'SAC'}


def _play_result(r):
    """How a ball in play ended: 1B 2B 3B HR OUT ERR FC SAC, or None when nobody tagged it. The operator's result tags win; Trackman's own
    PlayResult column (filled by the stadium unit or an operator) is the fallback."""
    t = e._tags(r)
    for tag, v in (('PR_HomeRun', 'HR'), ('PR_Triple', '3B'), ('PR_Double', '2B'), ('PR_Single', '1B')):
        if tag in t:
            return v
    if any(x.startswith('PR_') for x in t):
        return 'OUT'
    return _PLAY_RESULT.get((r.get('PlayResult') or '').strip())


def _norm_trackman(r):
    side = {'Right': 'R', 'Left': 'L'}.get(r.get('BatterSide'))
    return {
        'batter': (r.get('Batter') or '').strip(), 'side': side, 'date': (r.get('Date') or '')[:10],
        'pitcher': r.get('Pitcher'), 'p_throws': {'Right': 'R', 'Left': 'L', 'R': 'R', 'L': 'L'}.get(r.get('PitcherThrows') or r.get('Pitcher Throws')), 'pitch_type': r.get('TaggedPitchType'), 'speed': e._fnum(r.get('RelSpeed')),
        'x': (lambda v: -v if v is not None else None)(e._fnum(r.get('PlateLocSide'))), 'z': e._fnum(r.get('PlateLocHeight')),   # Trackman: + is the right-handed batter's side (catcher's left); stored flipped so + = catcher's right, as drawn
        'outcome': e._outcome(r),
        'ev': e._fnum(r.get('ExitSpeed')), 'la': e._fnum(r.get('Angle')),
        'bat_speed': e._fnum(r.get('BatSpeed')), 'smash': e._fnum(r.get('SmashFactor')), 'squared': e._fnum(r.get('SquaredUp')), 'pot_ev': e._fnum(r.get('PotExitSpeed')),
        'direction': e._fnum(r.get('Direction')), 'distance': e._fnum(r.get('Distance')),
        'hit_type': _HIT_TYPES.get(r.get('HitType')),
        'balls': r.get('Balls'), 'strikes': r.get('Strikes'), 'src': 'trackman',
        'hit': _play_result(r) in ('1B', '2B', '3B', 'HR'), 'has_result': _play_result(r) is not None,     # operator tags or Trackman's own PlayResult column
        'result': _play_result(r),
        'kb': (r.get('KorBB') or '').strip(),      # Trackman's own strikeout / walk flag, set on the pitch that ends the at-bat
        'pa_key': ((r.get('Date') or '')[:10], r.get('GameUID'), r.get('Inning'), r.get('Top/Bottom'), r.get('PAofInning')) if r.get('Inning') and r.get('PAofInning') else None,
    }


def _not_ready(name):
    def f(r):
        raise NotImplementedError(f'{name} adapter needs a sample CSV to map columns')
    return f


ADAPTERS = {
    'trackman': _norm_trackman,
    'fullswing': _not_ready('FullSwing'),
    'yakkertech': _not_ready('Yakkertech'),
    'rapsodo': _not_ready('Rapsodo'),
}


def detect_source(row):
    """Guess the tracking system from a row's columns. Only Trackman is live today."""
    if 'PitchUID' in row or 'RelSpeed' in row:
        return 'trackman'
    return 'trackman'


def normalize(rows, source=None):
    out = []
    for r in rows:
        try:
            out.append(ADAPTERS[source or detect_source(r)](r))
        except NotImplementedError:
            raise
        except Exception:
            continue
    return out


# --------------------------------------------------------------- 2. decisions
ZX, ZB, ZT = 0.83, 1.4, 3.6                      # same zone the pitching side uses
HEART_X, HEART_B, HEART_T = 0.55, 1.8, 3.2       # inner ~2/3 of the zone
SHADOW_OUT, CHASE_OUT = 0.25, 0.75               # ft beyond the zone edge
SWING = ('whiff', 'foul', 'inplay')
TAKE = ('ball', 'cs')


SZ_TOP, SZ_BOT = 0.56, 0.26                      # rulebook zone as a share of height (Statcast averages: ~3.4 ft top / 1.6 ft bottom at 6'1")


def zone_z(p):
    """The pitch height mapped onto the app's zone (ZB..ZT) from this hitter's own zone: Statcast's measured zone when the data has it
    (p['zt'] / p['zb']), else one sized from his height (p['ht_in']), else the plain height (the app's fixed zone)."""
    z = p.get('z')
    if z is None:
        return None
    top, bot = p.get('zt'), p.get('zb')
    if not (top and bot) and p.get('ht_in'):
        top, bot = SZ_TOP * p['ht_in'] / 12, SZ_BOT * p['ht_in'] / 12
    if top and bot and top - bot > 0.8:
        return ZB + (z - bot) / (top - bot) * (ZT - ZB)
    return z


def pitch_region(p):
    """region() for one pitch, using this hitter's own zone (zone_z)."""
    return region(p.get('x'), zone_z(p))


def region(x, z):
    if x is None or z is None:
        return None
    if abs(x) <= ZX and ZB <= z <= ZT:
        return 'heart' if (abs(x) <= HEART_X and HEART_B <= z <= HEART_T) else 'shadow'
    dx = max(abs(x) - ZX, 0.0)
    dz = max(ZB - z, z - ZT, 0.0)
    d = math.hypot(dx, dz)
    return 'shadow' if d <= SHADOW_OUT else ('chase' if d <= CHASE_OUT else 'waste')


_HARD = {'Fastball', 'FourSeamFastBall', 'Four-Seam', 'Four-Seam Fastball', 'Sinker', 'Cutter'}


def pitch_class(p):
    """'hard' (fastball family), 'soft' (breaking ball / off-speed), or None when the pitch type is unknown."""
    t = p.get('pitch_type')
    if not t or t in ('Undefined', 'Unknown', 'Other'):
        return None
    return 'hard' if t in _HARD else 'soft'


def count_ctx(p):
    """(balls, strikes) as ints, or None."""
    try:
        return int(p['balls']), int(p['strikes'])
    except (TypeError, ValueError):
        return None


def judge(p):
    """Returns (region, swung, verdict, weight, why) or None if the pitch can't be judged.
    verdict is good|bad|neutral and weight says how much the decision counts, because the same swing or take means
    different things in different counts and against different pitches:
      * taking a heart pitch costs more the deeper the count: a fastball on 0-0 costs a third, other early counts (no more than two
        pitches in, under two strikes) a bit over half, later counts the full amount and two strikes extra. Good hitters often take
        a middle pitch early while they hunt the one they want (tested on MLB seasons: Soto and Alvarez take more middle pitches than
        Tovar), so an early take is a small miss, not a big one. A fastball on 3-0 is never held against him;
      * taking a breaking ball / off-speed pitch in the heart early in the count is not held against him on 0-0, and costs a third
        in other early counts, unless he has two strikes;
      * swinging at a pitch off the zone is bad, a little worse in a hitter's count. Only the shadow (the neutral
        area on the edge) is "close"; past it, a swing is a chase even with two strikes;
      * taking a pitch off the zone is good, and counts extra with two strikes;
      * swinging at a borderline pitch with two strikes is protecting the plate, a small plus;
      * his approach (hot / cold zones, p['hz']), before two strikes only: taking a hittable pitch in one of his cold zones costs
        half, and attacking an edge pitch in one of his hot zones is a small plus. Chases and two-strike takes are never excused."""
    o = p['outcome']
    reg = pitch_region(p)
    if reg is None or (o not in SWING and o not in TAKE):
        return None
    swung = o in SWING
    cc = count_ctx(p)
    b, st = cc if cc else (None, None)
    hitters = cc is not None and b > st
    two = st == 2
    early = cc is not None and (b + st) <= 2 and st < 2
    cls = pitch_class(p)
    hz = p.get('hz') if (cc is not None and not two) else None
    v, w, why = 'neutral', 0.0, None
    if reg == 'shadow':
        if swung and two:
            v, w, why = 'good', 0.5, 'Protecting the plate with two strikes'
        elif swung and hz == 'hot':
            v, w, why = 'good', 0.5, 'Attacked an edge pitch in his hot zone (sticking to his approach)'
    elif reg == 'heart':
        if swung:
            v, w = 'good', 1.0
        elif cls == 'soft' and early:
            if b + st == 0:
                v, w, why = 'neutral', 0.0, 'Took an off-speed or breaking pitch on 0-0 (not held against him)'
            else:
                v, w, why = 'bad', 0.33, 'Early-count take of an off-speed or breaking pitch (a third of the weight)'
        elif cls == 'hard' and cc == (3, 0):
            v, w, why = 'neutral', 0.0, 'Took a fastball on 3-0 (not held against him)'
        elif two:
            v, w, why = 'bad', 1.5, 'Took a hittable pitch with two strikes (counts extra)'
        elif cc is not None and b + st == 0:
            v, w, why = 'bad', 0.33, 'Took a hittable pitch on 0-0 (a third of the weight: often waiting for his pitch)'
        elif early:
            v, w, why = 'bad', 0.6, 'Took a hittable pitch early in the count (reduced weight)'
        else:
            v, w = 'bad', 1.0
        if v == 'bad' and hz == 'cold':
            w, why = w / 2, 'Took a pitch in his cold zone before two strikes (half penalty, sticking to his approach)'
    else:
        if swung:
            if hitters:
                v, w, why = 'bad', 1.25, "Chased in a hitter's count (counts extra)"
            else:
                v, w = 'bad', 1.0
        else:
            v, w = 'good', (1.25 if two else 1.0)
            if two:
                why = 'Laid off a bad pitch with two strikes (counts extra)'
    return reg, swung, v, w, why


def explain_sdr(s, who='He'):
    """A short, plain-English reason for a hitter's (or the team's) Swing Decision Rating: {'score','grade','summary','lines':[...]}."""
    parts = [('Chase discipline', s.get('disc'), s.get('disc_g')), ('Swinging at hittable pitches', s.get('hit'), s.get('hit_g')), ('Damage on contact', s.get('dmg'), s.get('dmg_g'))]
    live = [(n, v, g) for n, v, g in parts if v is not None]
    lines = []
    if s.get('disc') is not None:
        lines.append(f"Chase discipline {s['disc']} ({s['disc_g']}): chased {s.get('chases', 0)} of {s['disc_n']} pitches off the zone ({s.get('chase_pct', 0):.0f}%).")
    else:
        lines.append('Chase discipline: not enough pitches off the zone yet.')
    if s.get('hit') is not None:
        extra = f" Took {s['fb_hc_takes']} fastball{'s' if s['fb_hc_takes'] != 1 else ''} in the heart in a hitter's count." if s.get('fb_hc_takes') else ''
        lines.append(f"Hittable pitches {s['hit']} ({s['hit_g']}): swung at {s.get('heart_swing_pct', 0):.0f}% of the {s['hit_n']} pitches down the middle.{extra}")
    else:
        lines.append('Hittable pitches: not enough pitches down the middle yet.')
    if s.get('appr_takes') or s.get('appr_swings'):
        bits = []
        if s.get('appr_takes'):
            bits.append(f"{s['appr_takes']} take{'s' if s['appr_takes'] != 1 else ''} in a cold zone counted half")
        if s.get('appr_swings'):
            bits.append(f"{s['appr_swings']} swing{'s' if s['appr_swings'] != 1 else ''} at edge pitches in a hot zone counted as good")
        lines.append('Approach: ' + ' and '.join(bits) + ' (before two strikes).')
    if s.get('dmg') is not None:
        lines.append(f"Damage {s['dmg']} ({s['dmg_g']}): expected average of {s['xbacon']:.3f} on {s['dmg_n']} balls in play off hittable pitches.")
    else:
        lines.append('Damage: fewer than 3 balls in play off hittable pitches so far.')
    if s.get('score') is None or s.get('grade') is None:
        summary = f"Only {s.get('decisions', 0)} judged pitches so far, so there is no rating yet (it needs about 15)."
    elif len(live) >= 2:
        lo, hi = min(live, key=lambda x: x[1]), max(live, key=lambda x: x[1])
        summary = (f"{s['score']} is {s['grade']}. Best part: {hi[0].lower()} ({hi[1]}). Weakest: {lo[0].lower()} ({lo[1]})." if hi[1] != lo[1]
                   else f"{s['score']} is {s['grade']}, with every part about even.")
    else:
        summary = f"{s['score']} is {s['grade']}, from {s['decisions']} judged pitches."
    rated = s.get('score') is not None and s.get('grade') is not None
    return {'score': s.get('score') if rated else None, 'grade': s.get('grade') if rated else 'Small sample', 'summary': summary, 'lines': lines}


W_DISC, W_HIT, W_DMG = 0.40, 0.20, 0.40           # chase discipline / hittable pitches / damage (was 35 / 35 / 30 before the MLB test)
SPREAD_C, SPREAD_K = 80.0, 1.8                     # the blended parts bunch together; stretch around SPREAD_C so hitters spread over the scale
SPREAD_N = 60                                      # judged decisions before a hitter's distance from the middle counts half


def spread(raw, n=None):
    """The blended part scores, stretched so real differences between hitters show (the three parts average toward the middle:
    11 MLB hitters from Alvarez to Tovar spanned only 77-85 before). A small sample is pulled toward the middle first, so the stretch
    can't turn a few lucky or unlucky pitches into an extreme grade."""
    if raw is None:
        return None
    if n is not None:
        raw = SPREAD_C + (raw - SPREAD_C) * n / (n + SPREAD_N)
    return int(max(0, min(100, round(SPREAD_C + (raw - SPREAD_C) * SPREAD_K))))


def grade(score):
    if score is None:
        return None
    return 'Elite' if score >= 90 else 'Above Average' if score >= 82 else 'Average' if score >= 74 else 'Below Average' if score >= 66 else 'Concerning'


_LETTERS = ((96, 'A+'), (93, 'A'), (90, 'A-'), (87, 'B+'), (84, 'B'), (82, 'B-'), (79, 'C+'), (76, 'C'), (74, 'C-'), (71, 'D+'), (68, 'D'), (66, 'D-'))


def letter_grade(score):
    """0-100 -> A+ ... F. The minus grades start exactly where the overall labels do: A- 90 (Elite), B- 82 (Above Average), C- 74 (Average), D- 66 (Below Average)."""
    if score is None:
        return None
    for cut, g in _LETTERS:
        if score >= cut:
            return g
    return 'F'


# --------------------------------------------------------------------- xBA
# Hit probability by exit velocity (columns) and launch angle (rows). xba_table.json (fitted to MLB batted balls)
# is used when present; the small hand-made table below is only a fallback. Refit on your own tracked outcomes
# once there is enough data.
_XBA_EV = [50, 60, 70, 80, 90, 100, 110]
_XBA_LA = [-30, -10, 0, 10, 16, 22, 28, 34, 40, 50, 60]
_XBA_TBL = [
    [.03, .04, .05, .06, .08, .10, .12],
    [.08, .10, .13, .17, .24, .32, .38],
    [.12, .15, .20, .26, .34, .45, .52],
    [.18, .24, .33, .45, .60, .72, .78],
    [.28, .38, .52, .68, .80, .86, .88],
    [.25, .35, .48, .62, .72, .80, .85],
    [.08, .15, .25, .38, .52, .68, .85],
    [.03, .06, .10, .17, .30, .55, .82],
    [.02, .03, .05, .09, .17, .40, .70],
    [.01, .02, .03, .05, .08, .15, .30],
    [.01, .01, .02, .02, .03, .05, .08],
]


def _interp_idx(v, nodes):
    v = max(nodes[0], min(nodes[-1], v))
    for i in range(len(nodes) - 1):
        if v <= nodes[i + 1]:
            return i, (v - nodes[i]) / (nodes[i + 1] - nodes[i])
    return len(nodes) - 2, 1.0


def _load_table():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'xba_table.json')) as f:
            j = json.load(f)
        return j['ev'], j['la'], j['p']
    except Exception:
        return _XBA_EV, _XBA_LA, _XBA_TBL


_EVN, _LAN, _TBL = _load_table()


def hit_prob(ev, la):
    """Probability that a ball hit at this exit velocity and launch angle is a hit (0-1), calibrated to college results from the
    tagged games in the app (runenv). No fielders, parks or sprint speed."""
    p = hit_prob_mlb(ev, la)
    if p is None:
        return None
    import runenv
    return runenv.adjust(p)


def hit_prob_mlb(ev, la):
    """The same chance straight off the MLB-built table."""
    if ev is None or la is None:
        return None
    i, fi = _interp_idx(la, _LAN)
    j, fj = _interp_idx(ev, _EVN)
    t = _TBL
    top = t[i][j] + (t[i][j + 1] - t[i][j]) * fj
    bot = t[i + 1][j] + (t[i + 1][j + 1] - t[i + 1][j]) * fj
    return top + (bot - top) * fi


def xba(pitches):
    """Expected batting average. At-bats = tracked balls in play (bunts excluded) + strikeouts; walks and HBP are not
    at-bats. Expected hits = sum of hit probabilities. Also returns the real BA when the outcome tags are there."""
    bip = [p for p in pitches if p['outcome'] == 'inplay' and p['hit_type'] != 'BUNT']
    scored = [p for p in bip if hit_prob(p['ev'], p['la']) is not None]
    ks = sum(1 for p in pitches if p['strikes'] == '2' and p['outcome'] in ('whiff', 'cs'))
    ab = len(scored) + ks
    if not ab:
        return {'ab': 0, 'xba': None, 'ba': None, 'xh': 0, 'k': ks}
    xh = sum(hit_prob(p['ev'], p['la']) for p in scored)
    tagged = [p for p in scored if p['has_result']]
    ba = None
    if scored and len(tagged) == len(scored):
        ba = sum(1 for p in scored if p['hit']) / ab
    import advanced
    xtb = sum(advanced.expected_bases(p['ev'], p['la']) or 0 for p in scored)
    return {'ab': ab, 'xba': xh / ab, 'ba': ba, 'xh': round(xh, 1), 'k': ks, 'xslg': xtb / ab, 'xiso': (xtb - xh) / ab}


# ------------------------------------------------------------------ 3. stats
def _pct(a, b, d=1):
    if not b:
        return None
    v = round(100 * a / b, d)
    return int(v) if d == 0 else v


def _quantile(vals, q):
    s = sorted(vals)
    if not s:
        return None
    k = (len(s) - 1) * q
    lo, hi = int(math.floor(k)), int(math.ceil(k))
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def spray_zone(p):
    """pull / center / oppo for one batted ball, relative to the hitter's handedness."""
    d, side = p['direction'], p['side']
    if d is None or side is None:
        return None
    toward_pull = -d if side == 'R' else d          # RHH pulls to left field (negative direction)
    return 'pull' if toward_pull > 15 else 'oppo' if toward_pull < -15 else 'center'


def qab_stats(pitches):
    """Quality at-bats. Plate appearances are rebuilt from the pitch sequence (a 0-0 pitch starts a new one) and only finished ones count:
    a ball in play, a walk, a hit-by-pitch or a strikeout. A PA is a quality at-bat when it has any of: a hit, a walk or HBP,
    a ball hit 95+ mph (even if it was caught), or 6 or more pitches. Hits count only when the session has result tags."""
    pas, cur = [], []
    for p in pitches:
        if (p.get('balls'), p.get('strikes')) == ('0', '0') and cur:
            pas.append(cur)
            cur = []
        cur.append(p)
    if cur:
        pas.append(cur)
    done = qual = 0
    for pa in pas:
        last = pa[-1]
        cc = count_ctx(last)
        walk = last['outcome'] == 'ball' and cc is not None and cc[0] == 3
        k = last['outcome'] in ('whiff', 'cs') and cc is not None and cc[1] == 2
        if not (last['outcome'] in ('inplay', 'hbp') or walk or k):
            continue                                     # cut off mid-count (a drill, or pitches missing from the file)
        done += 1
        hit = any(p['outcome'] == 'inplay' and p.get('hit') for p in pa)
        hard = any(p['outcome'] == 'inplay' and p.get('ev') is not None and p['ev'] >= 95 for p in pa)
        if hit or hard or walk or last['outcome'] == 'hbp' or len(pa) >= 6:
            qual += 1
    return {'qab': qual, 'qab_pa': done, 'qab_pct': _pct(qual, done) if done >= 5 else None}


def basic_stats(pitches):
    """The traditional stat line, rebuilt from the pitch sequence (see qab_stats): PA, AB, BB, K and the walk and strikeout rates come from the
    counts alone. Hits, extra-base hits and AVG/OBP/SLG/OPS also need a result for the ball in play (the operator's tags, else Trackman's PlayResult column), so an
    at-bat whose ball in play has no result is left out of the whole line (counted in b_unres), not guessed; sacrifices are not at-bats. HBP counts toward on-base %."""
    pas, cur = [], []
    for p in pitches:
        new_pa = ((p.get('balls'), p.get('strikes')) == ('0', '0')) or (bool(cur) and bool(p.get('pa_key')) and bool(cur[-1].get('pa_key')) and p['pa_key'] != cur[-1]['pa_key'])     # a 0-0 pitch always opens an at-bat; the file's numbering catches one whose first pitch is missing
        if new_pa and cur:
            pas.append(cur)
            cur = []
        cur.append(p)
    if cur:
        pas.append(cur)
    pa = bb = hbp = k = unresolved = sac = h = d2 = d3 = hr = 0
    for seq in pas:
        last = seq[-1]
        cc = count_ctx(last)
        if last['outcome'] == 'hbp':
            hbp += 1
        elif last.get('kb') == 'Walk' or (last['outcome'] == 'ball' and cc is not None and cc[0] == 3):
            bb += 1
        elif last.get('kb') == 'Strikeout' or (last['outcome'] in ('whiff', 'cs') and cc is not None and cc[1] == 2):
            k += 1
        elif last['outcome'] == 'inplay':
            res = last.get('result')
            if res is None:
                unresolved += 1
                continue                                 # a ball in play with no result can't be a hit or an out: leave that at-bat out of the line, and say so in the definitions
            elif res == 'SAC':
                sac += 1
            else:
                h += res in ('1B', '2B', '3B', 'HR')
                d2 += res == '2B'
                d3 += res == '3B'
                hr += res == 'HR'
        else:
            continue                                     # cut off mid-count
        pa += 1
    ab = pa - bb - hbp - sac
    out = {'b_pa': pa, 'b_ab': ab, 'b_bb': bb, 'b_hbp': hbp, 'b_k': k,
           'b_bb_pct': 100.0 * bb / pa if pa else None, 'b_k_pct': 100.0 * k / pa if pa else None,
           'b_h': None, 'b_2b': None, 'b_3b': None, 'b_hr': None, 'b_avg': None, 'b_obp': None, 'b_slg': None, 'b_ops': None}
    out['b_unres'] = unresolved
    if pa:
        tb = (h - d2 - d3 - hr) + 2 * d2 + 3 * d3 + 4 * hr
        out.update({'b_h': h, 'b_2b': d2, 'b_3b': d3, 'b_hr': hr})
        if ab:
            out['b_avg'], out['b_slg'] = h / ab, tb / ab
        if ab + bb + hbp:
            out['b_obp'] = (h + bb + hbp) / (ab + bb + hbp)
        if out['b_obp'] is not None and out['b_slg'] is not None:
            out['b_ops'] = out['b_obp'] + out['b_slg']
    return out


def _iso(b):
    """Isolated power from the basic line: slugging minus batting average (extra bases per at-bat), or None."""
    return b['b_slg'] - b['b_avg'] if b.get('b_slg') is not None and b.get('b_avg') is not None else None


def hitter_stats(pitches):
    n = len(pitches)
    judged = [(p, j) for p in pitches for j in [judge(p)] if j]
    good = sum(1 for _, j in judged if j[2] == 'good')
    bad = sum(1 for _, j in judged if j[2] == 'bad')
    decided = good + bad

    def cnt(reg=None, swung=None, verdict=None):
        return sum(1 for _, j in judged if (reg is None or j[0] in reg) and (swung is None or j[1] == swung)
                   and (verdict is None or j[2] == verdict))

    in_zone = ('heart', 'shadow')
    out_zone = ('chase', 'waste')
    zone_sw, zone_n = cnt(in_zone, True), cnt(in_zone)
    chase_sw, chase_n = cnt(out_zone, True), cnt(out_zone)
    heart_sw, heart_n = cnt(('heart',), True), cnt(('heart',))
    swings = [p for p in pitches if p['outcome'] in SWING]
    whiffs = sum(1 for p in swings if p['outcome'] == 'whiff')
    zone_swings = [p for p, j in judged if j[1] and j[0] in in_zone]
    zone_contact = sum(1 for p in zone_swings if p['outcome'] != 'whiff')
    pa = sum(1 for p in pitches if (p['balls'], p['strikes']) == ('0', '0'))

    bbs = [p for p in pitches if p['outcome'] == 'inplay' and p['ev'] is not None]
    evs = [p['ev'] for p in bbs]
    las = [p['la'] for p in bbs if p['la'] is not None]
    bsv = [p['bat_speed'] for p in pitches if p.get('bat_speed')]          # bat tracking (Full Swing): every swing, contact or not
    sqv = [p['squared'] for p in bbs if p.get('squared') is not None]
    smv = [p['smash'] for p in bbs if p.get('smash')]
    gapv = [p['pot_ev'] - p['ev'] for p in bbs if p.get('pot_ev') and p['ev']]
    hit_types = [p['hit_type'] for p in bbs if p['hit_type']]
    mix = [(p['ev'], p['la']) for p in bbs if p['la'] is not None and p['hit_type'] != 'BUNT']      # Statcast-style: type and barrel from launch angle
    mix_b = [batted.bucket(la) for _, la in mix]
    barrels = sum(1 for ev, la in mix if batted.is_barrel(ev, la))
    zones = [spray_zone(p) for p in bbs if spray_zone(p)]
    xb = xba(pitches)

    def wscore(items):
        """Weighted share of good decisions among items = [(p, j)]; (score or None, number of pitches that counted)."""
        g = sum(j[3] for _, j in items if j[2] == 'good')
        t = sum(j[3] for _, j in items if j[2] in ('good', 'bad'))
        n_ = sum(1 for _, j in items if j[2] in ('good', 'bad'))
        return (round(100 * g / t) if t else None), n_

    disc, disc_n = wscore([(p, j) for p, j in judged if j[0] in ('chase', 'waste')])
    hit, hit_n = wscore([(p, j) for p, j in judged if j[0] == 'heart' or (j[4] and 'hot zone' in j[4])])   # his attacks on edge pitches in a hot zone count as hittable pitches he went after
    dec_w, dec_n = wscore(judged)
    # damage: expected average on balls in play off hittable pitches (heart and shadow)
    hp = [hit_prob(p['ev'], p['la']) for p, j in judged
          if p['outcome'] == 'inplay' and j[0] in ('heart', 'shadow') and p['ev'] is not None and p['la'] is not None and p['hit_type'] != 'BUNT']
    hp = [v for v in hp if v is not None]
    xbacon = sum(hp) / len(hp) if hp else None
    dmg = max(0, min(100, round(68 + (xbacon - 0.33) * 250))) if xbacon is not None and len(hp) >= 3 else None
    parts = [(W_DISC, disc if disc_n >= 5 else None), (W_HIT, hit if hit_n >= 5 else None), (W_DMG, dmg)]
    live = [(w_, v_) for w_, v_ in parts if v_ is not None]
    raw = (sum(w_ * v_ for w_, v_ in live) / sum(w_ for w_, _ in live)) if len(live) >= 2 else dec_w
    score = spread(raw, decided)

    def split(label, pred):
        sc, k = wscore([(p, j) for p, j in judged if pred(p)])
        return {'label': label, 'score': sc if k >= 8 else None, 'n': k}

    def ctx(p):
        cc = count_ctx(p)
        return None if cc is None else ('hit' if cc[0] > cc[1] else 'pit' if (cc[1] > cc[0] or cc[1] == 2) else 'even')
    splits = [split('Vs fastballs', lambda p: pitch_class(p) == 'hard'), split('Vs breaking / off-speed', lambda p: pitch_class(p) == 'soft'),
              split("Hitter's counts", lambda p: ctx(p) == 'hit'), split('Even counts', lambda p: ctx(p) == 'even'),
              split("Pitcher's counts / two strikes", lambda p: ctx(p) == 'pit')]
    fb_hc = sum(1 for p, j in judged if j[0] == 'heart' and not j[1] and pitch_class(p) == 'hard' and count_ctx(p) and count_ctx(p)[0] > count_ctx(p)[1] and count_ctx(p) != (3, 0))
    excused = sum(1 for p, j in judged if j[2] == 'neutral' and j[4] and j[0] == 'heart')
    appr_takes = sum(1 for p, j in judged if j[4] and 'cold zone' in j[4])
    appr_swings = sum(1 for p, j in judged if j[4] and 'hot zone' in j[4])
    _bs = basic_stats(pitches)
    return {
        'disc': disc if disc_n >= 5 else None, 'disc_n': disc_n, 'hit': hit if hit_n >= 5 else None, 'hit_n': hit_n,
        'disc_g': letter_grade(disc if disc_n >= 5 else None), 'hit_g': letter_grade(hit if hit_n >= 5 else None), 'dmg_g': letter_grade(dmg),
        'dmg': dmg, 'dmg_n': len(hp), 'xbacon': xbacon, 'splits': splits, 'fb_hc_takes': fb_hc, 'excused_takes': excused, 'appr_takes': appr_takes, 'appr_swings': appr_swings,
        'xba': xb['xba'], 'ba': xb['ba'], 'ab': xb['ab'], 'xh': xb['xh'], 'ks': xb['k'], 'xslg': xb.get('xslg'), 'xiso': xb.get('xiso'),
        'pitches': n, 'pa': pa, 'decisions': decided, **qab_stats(pitches), **_bs, 'iso': _iso(_bs),
        'score': score, 'grade': grade(score) if decided >= 15 else None,
        'good': good, 'bad': bad, 'neutral': cnt(verdict='neutral'),
        'swing_pct': _pct(len(swings), len(judged)),
        'zone_swing_pct': _pct(zone_sw, zone_n), 'chase_pct': _pct(chase_sw, chase_n),
        'heart_swing_pct': _pct(heart_sw, heart_n),
        'heart_takes': heart_n - heart_sw, 'chases': chase_sw,
        'zone_contact_pct': _pct(zone_contact, len(zone_swings)), 'whiff_pct': _pct(whiffs, len(swings)),
        'bip': len(bbs), 'swings': len(swings),
        'avg_ev': round(sum(evs) / len(evs), 1) if evs else None,
        'max_ev': round(max(evs), 1) if evs else None,
        'ev90': round(_quantile(evs, 0.9), 1) if len(evs) >= 5 else None,
        'hard_hit_pct': _pct(sum(1 for v in evs if v >= 95), len(evs)),
        'avg_la': round(sum(las) / len(las), 1) if las else None,
        'sweet_spot_pct': _pct(sum(1 for v in las if 8 <= v <= 32), len(las)),
        'gb_pct': _pct(mix_b.count('GB'), len(mix_b)), 'ld_pct': _pct(mix_b.count('LD'), len(mix_b)),
        'fb_pct': _pct(mix_b.count('FB'), len(mix_b)), 'pu_pct': _pct(mix_b.count('PU'), len(mix_b)),
        'brl_pct': _pct(barrels, len(mix)), 'brl': barrels, 'mix_n': len(mix),
        'pull_pct': _pct(zones.count('pull'), len(zones)), 'center_pct': _pct(zones.count('center'), len(zones)),
        'oppo_pct': _pct(zones.count('oppo'), len(zones)),
        'bs_n': len(bsv), 'avg_bs': round(sum(bsv) / len(bsv), 1) if bsv else None, 'max_bs': round(max(bsv), 1) if bsv else None,
        'sq_pct': round(100 * sum(sqv) / len(sqv), 1) if sqv else None, 'avg_smash': round(sum(smv) / len(smv), 2) if smv else None,
        'ev_gap': round(sum(gapv) / len(gapv), 1) if gapv else None,
    }


def takeaways(s):
    """Plain-English coaching read of the numbers. Only says what the sample can support."""
    out = []
    if s['decisions'] < 15:
        return [f"Small sample ({s['decisions']} judged pitches). Read these numbers as a first look, not a verdict."]
    if s['chase_pct'] is not None and s['chases'] >= 2:
        out.append(f"Chases {s['chase_pct']}% of pitches outside the zone ({s['chases']} swings)." if s['chase_pct'] >= 30
                   else f"Stays disciplined: only {s['chase_pct']}% chase outside the zone." if s['chase_pct'] <= 20 else None)
        out = [x for x in out if x]
    if s.get('fb_hc_takes', 0) >= 2:
        out.append(f"Took {s['fb_hc_takes']} fastballs in the heart in hitter's counts, the pitch he should be hunting there.")
    if s['heart_swing_pct'] is not None and s['heart_takes'] >= 2 and s['heart_swing_pct'] < 60:
        out.append(f"Lets {s['heart_takes']} hittable pitches go by (swings at {s['heart_swing_pct']}% of the heart).")
    if s['zone_contact_pct'] is not None and s['zone_contact_pct'] < 75:
        out.append(f"Misses too many in the zone: {s['zone_contact_pct']}% contact on in-zone swings.")
    if s['hard_hit_pct'] is not None and s['bip'] >= 5:
        out.append(f"{s['hard_hit_pct']}% of balls in play are hit 95+ mph (max {s['max_ev']}).")
    return out


# ----------------------------------------------------------------- 4. charts
_GOOD, _BAD, _NEUT = '#2f9e6b', '#d0503f', '#9aa5ab'


def decision_chart_svg(pitches, side=None, width=330, height=360):
    """Catcher's-view zone map. Every pitch the hitter saw: filled dot = swing, ring = take;
    green = good decision, red = bad, grey = neutral (shadow). Heart and shadow outlined."""
    xr, zr = (-2.7, 2.7), (0.4, 4.6)
    k = min(width / (xr[1] - xr[0]), height / (zr[1] - zr[0]))
    ox = (width - k * (xr[1] - xr[0])) / 2

    def X(v):
        return ox + (v - xr[0]) * k

    def Y(v):
        return (zr[1] - v) * k

    h = int(Y(zr[0]))
    svg = [f'<svg viewBox="0 0 {width} {h}" xmlns="http://www.w3.org/2000/svg" style="display:block;width:100%;height:auto;" '
           f'font-family="Barlow,Arial,sans-serif"><rect width="{width}" height="{h}" fill="#f4f8fa"/>']
    if side in ('L', 'R'):
        svg.append('<g opacity=".4">' + sc._batter_outline_svg(X(1.68 if side == 'L' else -1.68), Y(0.0), k, side == 'L') + '</g>')
    # chase band, shadow band, zone, heart
    svg.append(f'<rect x="{X(-ZX-CHASE_OUT):.1f}" y="{Y(ZT+CHASE_OUT):.1f}" width="{k*(2*ZX+2*CHASE_OUT):.1f}" height="{k*(ZT-ZB+2*CHASE_OUT):.1f}" rx="14" fill="none" stroke="#c9d3d8" stroke-dasharray="3 4"/>')
    svg.append(f'<rect x="{X(-ZX-SHADOW_OUT):.1f}" y="{Y(ZT+SHADOW_OUT):.1f}" width="{k*(2*ZX+2*SHADOW_OUT):.1f}" height="{k*(ZT-ZB+2*SHADOW_OUT):.1f}" rx="8" fill="#e8eef1" fill-opacity=".6" stroke="none"/>')
    svg.append(f'<rect x="{X(-ZX):.1f}" y="{Y(ZT):.1f}" width="{k*2*ZX:.1f}" height="{k*(ZT-ZB):.1f}" fill="#fff" stroke="#5c6b74" stroke-width="1.6"/>')
    svg.append(f'<rect x="{X(-HEART_X):.1f}" y="{Y(HEART_T):.1f}" width="{k*2*HEART_X:.1f}" height="{k*(HEART_T-HEART_B):.1f}" fill="#f1f7f4" stroke="#b9cfc5" stroke-dasharray="4 3"/>')
    for p in pitches:
        j = judge(p)
        if not j:
            continue
        reg, swung, v = j[0], j[1], j[2]
        col = {'good': _GOOD, 'bad': _BAD, 'neutral': _NEUT}[v]
        cx, cy = X(max(xr[0], min(xr[1], p['x']))), Y(max(zr[0], min(zr[1], p['z'])))
        cc = count_ctx(p)
        tip = f"{(p['pitch_type'] or 'Pitch')} · {'Swing' if swung else 'Take'} · {p['outcome']}" + (f" · count {cc[0]}-{cc[1]}" if cc else '') + (f" · {j[4]}" if j[4] else '')
        if swung:
            svg.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5.2" fill="{col}" fill-opacity=".88" stroke="#fff" stroke-width="1"><title>{tip}</title></circle>')
        else:
            svg.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.6" fill="#fff" fill-opacity=".7" stroke="{col}" stroke-width="2"><title>{tip}</title></circle>')
    svg.append(f'<polygon points="{X(-.35):.1f},{h-17} {X(.35):.1f},{h-17} {X(.35):.1f},{h-12} {X(0):.1f},{h-8} {X(-.35):.1f},{h-12}" fill="#fff" stroke="#9aa5ab"/>')
    svg.append('</svg>')
    return ''.join(svg)


def team_decision_chart_svg(items, width=760, height=840, side=None, dot=1.0):
    """Big catcher's-view plate for a whole team. items = [(player name, pitch)]. Same colours and zone as the single-hitter
    chart (filled = swing, ring = take; green good, red bad, grey neutral). Each dot carries data-* for the hover card."""
    xr, zr = (-2.7, 2.7), (0.4, 4.6)
    k = min(width / (xr[1] - xr[0]), height / (zr[1] - zr[0]))
    ox = (width - k * (xr[1] - xr[0])) / 2

    def X(v):
        return ox + (v - xr[0]) * k

    def Y(v):
        return (zr[1] - v) * k

    h = int(Y(zr[0]))
    svg = [f'<svg id="tdc" viewBox="0 0 {width} {h}" xmlns="http://www.w3.org/2000/svg" style="display:block;width:100%;height:auto;" '
           f'font-family="Barlow,Arial,sans-serif"><rect width="{width}" height="{h}" fill="#f4f8fa"/>']
    if side in ('L', 'R'):
        svg.append('<g opacity=".4">' + sc._batter_outline_svg(X(1.68 if side == 'L' else -1.68), Y(0.0), k, side == 'L') + '</g>')
    svg.append(f'<rect x="{X(-ZX-CHASE_OUT):.1f}" y="{Y(ZT+CHASE_OUT):.1f}" width="{k*(2*ZX+2*CHASE_OUT):.1f}" height="{k*(ZT-ZB+2*CHASE_OUT):.1f}" rx="18" fill="none" stroke="#c9d3d8" stroke-dasharray="4 5"/>')
    svg.append(f'<rect x="{X(-ZX-SHADOW_OUT):.1f}" y="{Y(ZT+SHADOW_OUT):.1f}" width="{k*(2*ZX+2*SHADOW_OUT):.1f}" height="{k*(ZT-ZB+2*SHADOW_OUT):.1f}" rx="10" fill="#e8eef1" fill-opacity=".6"/>')
    svg.append(f'<rect x="{X(-ZX):.1f}" y="{Y(ZT):.1f}" width="{k*2*ZX:.1f}" height="{k*(ZT-ZB):.1f}" fill="#fff" stroke="#5c6b74" stroke-width="2"/>')
    svg.append(f'<rect x="{X(-HEART_X):.1f}" y="{Y(HEART_T):.1f}" width="{k*2*HEART_X:.1f}" height="{k*(HEART_T-HEART_B):.1f}" fill="#f1f7f4" stroke="#b9cfc5" stroke-dasharray="5 4"/>')
    from html import escape
    n = 0
    for name, p in items:
        j = judge(p)
        if not j:
            continue
        n += 1
        reg, swung, v = j[0], j[1], j[2]
        col = {'good': _GOOD, 'bad': _BAD, 'neutral': _NEUT}[v]
        cx, cy = X(max(xr[0], min(xr[1], p['x']))), Y(max(zr[0], min(zr[1], p['z'])))
        cc = count_ctx(p)
        pt = (p['pitch_type'] or 'Pitch') + (f" {p['speed']:.0f} mph" if p.get('speed') else '')
        d = (f'class="dot" data-n="{escape(name)}" data-c="{f"{cc[0]}-{cc[1]}" if cc else "-"}" data-p="{escape(pt)}" '
             f'data-a="{"Swing" if swung else "Take"}" data-o="{escape(str(p["outcome"]))}" data-v="{v}" data-w="{why_attr(j)}"')
        if swung:
            svg.append(f'<circle {d} cx="{cx:.1f}" cy="{cy:.1f}" r="{8*dot:.1f}" fill="{col}" fill-opacity=".85" stroke="#fff" stroke-width="{1.5*max(dot, .7):.1f}"/>')
        else:
            svg.append(f'<circle {d} cx="{cx:.1f}" cy="{cy:.1f}" r="{7*dot:.1f}" fill="#fff" fill-opacity=".75" stroke="{col}" stroke-width="{2.5*max(dot, .7):.1f}"/>')
    svg.append(f'<polygon points="{X(-.7):.1f},{h-32} {X(.7):.1f},{h-32} {X(.7):.1f},{h-22} {X(0):.1f},{h-14} {X(-.7):.1f},{h-22}" fill="#fff" stroke="#9aa5ab" stroke-width="1.5"/>')
    svg.append('</svg>')
    return ''.join(svg), n


def why_attr(j):
    from html import escape
    return escape(j[4] or '')


def zone_ev_data(pitches):
    """Balls in play with a plate location, drawn as a smooth Savant-style exit-velocity map: the average exit velocity of nearby balls in play,
    blue (soft) to red (hard), one drawing per pitch type so the filter buttons switch instantly. Balls hit off pitches up to a foot outside the zone count."""
    bb = [p for p in pitches if p['outcome'] == 'inplay' and p['ev'] is not None and p['x'] is not None and p['z'] is not None]
    pts = [{'x': round(p['x'], 3), 'z': round(p['z'], 3), 'ev': round(p['ev'], 1), 't': p['pitch_type'] or 'Unknown'} for p in bb]
    RING = 1.0     # feet around the zone that still count
    near = [q for q in pts if abs(q['x']) <= ZX + RING and ZB - RING <= q['z'] <= ZT + RING]
    types = sorted({q['t'] for q in near}, key=lambda t: -sum(1 for q in near if q['t'] == t))
    X0, X1, Z0, Z1, W = -2.9, 2.9, -0.5, 4.9, 400
    k = W / (X1 - X0)
    H = round((Z1 - Z0) * k)
    X = lambda v: (v - X0) * k
    Y = lambda v: (Z1 - v) * k
    FLOOR, EV_LO, EV_HI = 60.0, 70.0, 100.0
    levels = [EV_LO - 2 + n * 3 for n in range(14)]                      # 63 .. 102
    colors = [sc._lerp_stops(sc.EV_STOPS, (L - EV_LO) / (EV_HI - EV_LO)) for L in levels]

    def view(rows):
        if not rows:
            return ''
        xs, zs, dens, num = sc.smooth_field([(q['x'], q['z'], q['ev']) for q in rows], X0, X1, Z0, Z1, 0.08, 0.38)
        F = []
        for j in range(len(zs)):
            row = []
            for i in range(len(xs)):
                d = dens[j][i]
                sup = min(1.0, d / 0.9)                                    # fades out where there are no balls nearby
                row.append(FLOOR + ((num[j][i] / d if d > 1e-9 else FLOOR) - FLOOR) * sup)
            F.append(row)
        for j in range(len(F)):
            F[j][0] = F[j][-1] = FLOOR
        F[0] = [FLOOR] * len(F[0])
        F[-1] = [FLOOR] * len(F[0])
        return sc.contour_layers(F, xs, zs, levels, colors, X, Y)
    zl, zr, zt, zb = X(-ZX), X(ZX), Y(ZT), Y(ZB)
    parts = [f'<rect width="{W}" height="{H}" fill="#fff"/>']
    for name in ['All'] + types:
        rows = near if name == 'All' else [q for q in near if q['t'] == name]
        parts.append(f'<g class="zv" data-view="{name}" opacity=".7" style="display:{"block" if name == "All" else "none"}">{view(rows)}</g>')
    for m in (1, 2):                                   # subtle 3 x 3 inside the zone
        parts.append(f'<line x1="{zl + (zr - zl) * m / 3:.1f}" y1="{zt:.1f}" x2="{zl + (zr - zl) * m / 3:.1f}" y2="{zb:.1f}" stroke="#22303a" stroke-opacity=".3" stroke-width="1"/>'
                     f'<line x1="{zl:.1f}" y1="{zt + (zb - zt) * m / 3:.1f}" x2="{zr:.1f}" y2="{zt + (zb - zt) * m / 3:.1f}" stroke="#22303a" stroke-opacity=".3" stroke-width="1"/>')
    parts.append(f'<rect x="{zl:.1f}" y="{zt:.1f}" width="{zr - zl:.1f}" height="{zb - zt:.1f}" fill="none" stroke="#22303a" stroke-width="1.8"/>')
    py0, py1, cx = Y(0.0), Y(-0.38), X(0)
    pw = zr - cx
    parts.append(f'<polygon points="{cx - pw:.1f},{py0:.1f} {cx + pw:.1f},{py0:.1f} {cx + pw:.1f},{(py0 + py1) / 2:.1f} {cx:.1f},{py1:.1f} {cx - pw:.1f},{(py0 + py1) / 2:.1f}" fill="#fff" stroke="#22303a" stroke-width="1.5"/>')
    svg = f'<svg id="zhm" viewBox="0 0 {W} {H}" style="display:block;width:100%;height:auto;" xmlns="http://www.w3.org/2000/svg">' + ''.join(parts) + '</svg>'
    counts = {'All': len(near)}
    counts.update({t: sum(1 for q in near if q['t'] == t) for t in types})
    return {'pts': near, 'types': types, 'outside': len(pts) - len(near), 'svg': svg, 'counts': counts,
            'geo': {'x0': X0, 'z1': Z1, 'k': k}}


def _home_park(h, key):
    """The hitter's home field for the spray chart: his own program's, or for a scouted opponent, that school's."""
    import ballparks
    if key.startswith(SCOUT) or h.get('scouting'):
        return ballparks.for_opponent(h.get('opponent'))
    return ballparks.for_program(h.get('program'))


def spray_html(pitches, width=400, height=352, style='classic', park=None):
    pts = []
    for p in pitches:
        if p['outcome'] == 'inplay' and p['direction'] is not None and p['distance'] is not None:
            hp = hit_prob(p['ev'], p['la'])
            pts.append({'direction': p['direction'], 'distance': p['distance'], 'ev': p['ev'], 'la': p['la'], 'type': p['hit_type'], 'xba': None if hp is None else f'{hp:.3f}'.lstrip('0'),
                        'res': p.get('result')})
    if not pts:
        return '<div class="empty">No tracked batted balls yet.</div>'
    tagged = sum(1 for q in pts if q['res'])
    by_res = tagged >= max(1, len(pts) // 2)        # color by result when most balls carry one, else by exit velocity
    import ballparks
    cap = (f'<div class="park-cap" style="text-align:center;font:500 12px Barlow,sans-serif;color:#6b7680;margin-top:4px;">Drawn on {ballparks.caption(park)}</div>'
           if park else '')
    import random
    uid = f'sr{random.randint(100000, 999999)}'
    counts = {}
    for q in pts:
        k = {'FC': 'OUT', 'SAC': 'OUT'}.get(q['res'], q['res']) or ''
        counts[k] = counts.get(k, 0) + 1
    tally = ' &middot; '.join(f'{n} {lab}' for lab, n in ((lab, counts.get(k, 0)) for k, lab in (('1B', '1B'), ('2B', '2B'), ('3B', '3B'), ('HR', 'HR'), ('OUT', 'Out'), ('ERR', 'Error'))) if n)
    res_legend = ''.join(f'<div style="display:flex;align-items:center;margin-right:14px;white-space:nowrap;"><span style="display:inline-block;width:11px;height:11px;border-radius:50%;background:{c};margin-right:5px;flex:none;{"border:1.3px solid #22303a;" if lab in field_art.HITS else ""}"></span>{lab}</div>'
                         for lab, c in field_art.RESULT_LEGEND)
    if tagged < len(pts):
        res_legend += '<div style="display:flex;align-items:center;white-space:nowrap;"><span style="display:inline-block;width:11px;height:11px;border-radius:50%;background:#fff;border:1px solid #b7bec2;margin-right:5px;flex:none;"></span>No result</div>'
    res_legend = f'<div style="display:flex;flex-wrap:wrap;justify-content:center;font:500 10px Arial,sans-serif;color:#555;margin-top:10px;">{res_legend}</div>'
    btn = 'border:1px solid #d5dadd;background:#fff;color:#22303a;font:700 12px Barlow,sans-serif;padding:4px 12px;cursor:pointer;'
    toggle = (f'<div style="display:flex;justify-content:center;gap:0;margin:0 0 8px;" role="group" aria-label="Color the dots by">'
              f'<button type="button" data-m="res" style="{btn}border-radius:999px 0 0 999px;">Result</button>'
              f'<button type="button" data-m="ev" style="{btn}border-radius:0 999px 999px 0;border-left:0;">Exit velo</button></div>')
    script = f'''<script>(function(){{var w=document.getElementById("{uid}");if(!w)return;
      function set(m){{w.querySelectorAll(".bb-dot").forEach(function(d){{d.setAttribute("fill",d.getAttribute(m==="res"?"data-rc":"data-evc"));}});
        w.querySelector(".lg-res").style.display=m==="res"?"":"none";w.querySelector(".lg-ev").style.display=m==="res"?"none":"";
        w.querySelectorAll("button[data-m]").forEach(function(b){{var on=b.getAttribute("data-m")===m;b.style.background=on?"#22303a":"#fff";b.style.color=on?"#fff":"#22303a";}});}}
      w.querySelectorAll("button[data-m]").forEach(function(b){{b.addEventListener("click",function(){{set(b.getAttribute("data-m"));}});}});set("{'res' if by_res else 'ev'}");}})();</script>'''
    chart = sc.spray_chart_interactive_html(pts, svg_fn=lambda p: field_art.make_svg(p, width=width + 20, style=style, park=park, result_mode=by_res))
    tally_html = f'<div style="text-align:center;font:600 12px Barlow,sans-serif;color:#44525a;margin-top:6px;">{tally}</div>' if tally else ''
    return (f'<div id="{uid}">{toggle}{chart}{cap}{tally_html}<div class="lg-res">{res_legend}</div><div class="lg-ev">{sc.spray_chart_legend_html()}</div>{script}</div>')


# ------------------------------------------------------------------ 5. store
def _slug(name):
    return store.slugify(re.sub(r'\s+', ' ', name))


SCOUT = 'scout--'


@cache.memo
def collect_scouting(program=None):
    """Opponent hitters: batters our pitchers faced in Game / Scrimmage uploads, grouped by the opponent entered at upload.
    {key: {'name','program','demo','pitches','opponent','school_override',...}}; key = scout--<program>--<opponent>--<batter>."""
    real, demo_files = _all_pitch_files()
    demo = program in store.DEMO_PROGRAMS
    if demo:
        real = demo_files                         # the sample program's games live in demo/outings
    out = {}

    def add(prog, opp, p):
        key = f"{SCOUT}{prog}--{store.slugify(opp) or 'unlabeled'}--{_slug(p['batter'])}"
        h = out.get(key)
        if h is None:
            h = out[key] = {'name': p['batter'], 'program': prog, 'demo': False, 'pitches': [], 'roster': None, 'on_roster': False,
                            'opponent': opp, 'opp_slug': store.slugify(opp) or 'unlabeled', 'school_override': opp, 'scouting': True}
        h['pitches'].append(p)

    for slug, _d in real:
        if slug.startswith('opp-'):               # scouting-only uploads: both teams are opponents, so these pitchers' batters are scouted too
            od = outings_mod.load(slug, real_only=True)
            if not od.get('program') or (program and od.get('program') != program):
                continue
            for o in od['outings']:
                for r_ in o['rows']:
                    if r_.get('SessionType') != 'Scouting' or not r_.get('BatterTeamLabel'):
                        continue
                    ps = normalize([r_])
                    if ps and ps[0]['batter']:
                        add(od['program'], r_['BatterTeamLabel'], ps[0])
            continue
        pl = store.get_player(slug) if demo else store.get_real_player(slug)
        if not pl or (program and pl.get('program') != program):
            continue
        prog = pl.get('program')
        _pp = ((pl.get('roles') or {}).get('pitch') or {}).get('position')
        _hand = 'R' if _pp == 'RHP' else ('L' if _pp == 'LHP' else None)
        for o in outings_mod.load(slug, real_only=not demo)['outings']:
            for r_ in o['rows']:
                if r_.get('SessionType') not in ('Game', 'Scrimmage'):
                    continue
                ps = normalize([r_])
                if not ps or not ps[0]['batter']:
                    continue
                p = ps[0]
                if not p.get('p_throws'):
                    p['p_throws'] = _hand
                add(prog, r_.get('Opponent') or 'Unlabeled opponent', p)
    _apply_zones(out)
    return out


def _apply_zones(out):
    """Hot / cold zones for every hitter in out (tags each pitch p['hz'] for judge(); h['zones'] for the chart). Coach overrides
    come from data/hitters.json ('zones')."""
    import hotzones
    bios = _load_json(HITTER_BIOS_PATH)
    for k, h in out.items():                  # each hitter's zone is sized from his height when we know it (zone_z)
        ht = (bios.get(k) or {}).get('height_in') or (h.get('roster') or {}).get('height_in')
        if not ht and h.get('opp_slug'):
            try:
                import scoutbio
                ht = scoutbio.resolved(h['program'], k, h['name']).get('h')
            except Exception:
                ht = None
        if ht and 58 <= ht <= 86:
            for p in h['pitches']:
                p['ht_in'] = ht
    hotzones.apply(out, {k: (bios.get(k) or {}).get('zones') for k in out if (bios.get(k) or {}).get('zones')})


def _all_pitch_files():
    """(slug, is_demo) for every pitcher with stored outings, real ones first."""
    real = []
    d = outings_mod.OUTINGS_DIR
    if os.path.isdir(d):
        real = sorted(f[:-5] for f in os.listdir(d) if f.endswith('.json'))
    demo = []
    dd = os.path.join(store.DEMO_DIR, 'outings')
    if os.path.isdir(dd):
        demo = sorted(f[:-5] for f in os.listdir(dd) if f.endswith('.json'))
    return [(s, False) for s in real], [(s, True) for s in demo]


def _key_by_name(out):
    """(name slug, program) -> the hitter's key. A name in one program keeps its plain slug (the hitter's address); when the same name
    is in more than one program, a college program's record keeps it (the first A-Z) and the others, the Shepherds' last, get
    slug--program, so two programs' data for the same name is never merged (owner, Dec 2026: Shepherds' Full Swing data stays apart)."""
    by = {}
    for k in out:
        if isinstance(k, tuple):
            by.setdefault(k[0], []).append(k[1])
    res = {}
    for k, h in out.items():
        if not isinstance(k, tuple):
            res[k] = h
            continue
        progs = sorted(by[k[0]], key=lambda x: (x == 'shepherds', x))
        res[k[0] if k[1] == progs[0] else f'{k[0]}--{k[1]}'] = h
    return res


@cache.memo
def _collect(include_demo, include_hidden=False):
    """{batter slug: {'name', 'program', 'demo', 'pitches': [...]}}"""
    real, demo = _all_pitch_files()
    out = {}
    rosters = roster_mod.all_rosters()
    for slug, is_demo in real + (demo if include_demo else []):
        if is_demo and any(s == slug for s, _ in real):
            continue
        pl = store.get_player(slug) or {}
        is_opp = slug.startswith('opp-')
        prog = outings_mod.load(slug, real_only=True).get('program') if is_opp else None
        prog = prog or pl.get('program') or ('demo_university' if is_demo else 'shepherds')
        _pp = ((pl.get('roles') or {}).get('pitch') or {}).get('position')          # fallback for the pitcher's hand
        _hand = 'R' if _pp == 'RHP' else ('L' if _pp == 'LHP' else None)
        for o in outings_mod.load(slug)['outings']:
            for r_, p in ((r_, ps[0]) for r_ in o['rows'] for ps in [normalize([r_])] if ps):
                if not p['batter']:
                    continue
                st = r_.get('SessionType')
                if st in ('Bullpen', 'Scouting') or (st in ('Scrimmage', 'Game') and not is_opp):
                    continue          # bullpens have no hitters; our pitchers' hitters in a game are the opponent's
                if not p.get('p_throws'):
                    p['p_throws'] = _hand
                key = _slug(p['batter']) + '--demo' if is_demo else (_slug(p['batter']), prog)   # one record per name per program
                h = out.get(key)
                if h is None:
                    # A hitter stays with the program whose data he is in: his name is matched only on that program's own roster.
                    # (Matching every roster moved Shepherds' summer Full Swing hitters onto their college teams; owner, Dec 2026:
                    # no data crosses over from the Shepherds' exports, or between programs.)
                    hit = None if is_demo else roster_mod.find_anywhere(p['batter'], {prog: rosters[prog]} if prog in rosters else {})
                    h = out[key] = {'name': p['batter'], 'program': hit[0] if hit else prog, 'demo': is_demo, 'pitches': [],
                                    'roster': hit[1] if hit else None, 'on_roster': bool(hit)}
                h['pitches'].append(p)
    out = _key_by_name(out)
    for h in out.values():                           # a batted ball with no recorded batter side still belongs to a known hitter: fill it in so pull / oppo is judged for his handedness
        seen = {p['side'] for p in h['pitches'] if p['side']}
        fill = next(iter(seen)) if len(seen) == 1 else (None if seen else ((h.get('roster') or {}).get('bats') if (h.get('roster') or {}).get('bats') in ('L', 'R') else None))
        if fill:                                     # a switch hitter (both sides seen) is left alone; hitter_profile sorts that out from the pitcher's hand
            for p in h['pitches']:
                if not p['side']:
                    p['side'] = fill
    import cleanup                                   # hitters the coach moved to another team, or hid (opposing hitters)
    for key, ov in cleanup.hitter_overrides().items():
        h = out.get(key)
        if not h:
            continue
        h['auto_program'] = h['program']
        if ov == cleanup.HIDDEN:
            h['hidden'] = True
            if not include_hidden:
                del out[key]
        else:
            h['program'] = ov
    _apply_zones(out)
    return out


def batter_names(include_demo=False):
    """Every batter name found in stored outings (used to match an uploaded roster)."""
    return [(h['name'], key) for key, h in _collect(include_demo).items()]


def display_name(n):
    if ',' in n:
        last, first = [x.strip() for x in n.split(',', 1)]
        return f'{first} {last}'.strip()
    return n


@cache.memo
def list_hitters(include_demo=True):
    rows = []
    pidx = _players_index()
    for key, h in _collect(include_demo).items():
        s = hitter_stats(h['pitches'])
        sides = {p['side'] for p in h['pitches'] if p['side']}
        _bs = 'S' if len(sides) > 1 else (next(iter(sides)) if sides else None)
        rows.append({'bio': _bio(key, h, pidx, _bs), 'key': key, 'name': display_name(h['name']), 'raw': h['name'], 'program': h['program'], 'demo': h['demo'], 'roster': h.get('roster'), 'on_roster': h.get('on_roster'),
                     'bats': 'S' if len(sides) > 1 else (next(iter(sides)) if sides else '?'), 's': s})
    rows.sort(key=lambda r: (r['demo'], -r['s']['pitches']))
    return rows


_PT_LABELS = {'Fastball': 'Fastball', 'FourSeamFastBall': 'Fastball', 'FourSeam': 'Fastball', 'Sinker': 'Sinker', 'TwoSeamFastBall': 'Sinker', 'Cutter': 'Cutter',
              'Slider': 'Slider', 'Sweeper': 'Sweeper', 'Curveball': 'Curveball', 'ChangeUp': 'Changeup', 'Changeup': 'Changeup', 'Splitter': 'Splitter',
              'Knuckleball': 'Knuckleball'}
_PT_ORDER = ['Fastball', 'Sinker', 'Cutter', 'Slider', 'Sweeper', 'Curveball', 'Changeup', 'Splitter', 'Knuckleball']


def pitch_type_table(ps):
    """Batted-ball quality against each pitch type he has seen (plus an all-pitches row). One row per type, same numbers as the tiles above it."""
    def row(label, sub):
        s = hitter_stats(sub)
        return {'label': label, 'seen': len(sub), 'swing_pct': s['swing_pct'], 'whiff_pct': s['whiff_pct'], 'bip': s['bip'], 'avg_ev': s['avg_ev'], 'max_ev': s['max_ev'],
                'hard_hit_pct': s['hard_hit_pct'], 'brl_pct': s['brl_pct'], 'avg_la': s['avg_la'], 'gb_pct': s['gb_pct'], 'ld_pct': s['ld_pct'],
                'fb_pct': s['fb_pct'], 'xba': s['xba'], 'ab': s['ab'], 'swings': s['swings']}
    groups = {}
    for p in ps:
        lab = _PT_LABELS.get(p.get('pitch_type') or '', None)
        if lab:
            groups.setdefault(lab, []).append(p)
    rows = [row(lab, groups[lab]) for lab in sorted(groups, key=lambda k: (-len(groups[k]), _PT_ORDER.index(k) if k in _PT_ORDER else 99))]
    return {'all': row('All pitches', ps), 'rows': rows}


# ------------------------------------------------------------------ team rank badges
# stat -> +1 when higher is better, -1 when lower is better. Stats with no clear "better" (launch angle, fly-ball share, volume counts) get no badge.
RANK_STATS = {'xba': 1, 'avg_ev': 1, 'max_ev': 1, 'hard_hit_pct': 1, 'brl_pct': 1,
              'whiff_pct': -1}
RANK_MIN_BIP, RANK_MIN_SWINGS, RANK_MIN_TEAM = 5, 10, 3


def _rank_val(stat, sub):
    """The stat's value if the slice has enough data to be ranked, else None. `sub` is a hitter_stats / pitch-row dict."""
    v = sub.get(stat)
    if v is None:
        return None
    if stat == 'whiff_pct':
        return v if (sub.get('swings') or 0) >= RANK_MIN_SWINGS else None
    return v if (sub.get('bip') or 0) >= RANK_MIN_BIP else None


@cache.memo
def team_ranks(program):
    """{(vs, section): {stat: [value of each qualifying hitter]}} for one program's hitters; section is 'all' or a pitch type label."""
    out = {}
    for key, h in _collect(True).items():
        if h['program'] != program:
            continue
        for vs in ('all', 'R', 'L'):
            ps = [p for p in h['pitches'] if p.get('p_throws') == vs] if vs != 'all' else h['pitches']
            if not ps:
                continue
            pt = pitch_type_table(ps)
            s_all = hitter_stats(ps)
            for section, sub in [('all', s_all)] + [(r['label'], r) for r in pt['rows']]:
                for stat in RANK_STATS:
                    v = _rank_val(stat, sub)
                    if v is not None:
                        out.setdefault((vs, section), {}).setdefault(stat, []).append(v)
    return out


def _badge(stat, v, vals):
    n = len(vals)
    if v is None or n < RANK_MIN_TEAM:
        return None
    d = RANK_STATS[stat]
    rank = 1 + sum(1 for x in vals if (x - v) * d > 1e-9)
    if rank <= 3:
        return {'tier': f'r{rank}', 'txt': f'#{rank}', 'title': (f'Best on the team ({n} hitters ranked)' if rank == 1 else f'#{rank} on the team ({n} hitters ranked)')}
    return None


def rank_badges(program, vs, s, pt):
    """{'bbq': {stat: badge}, 'rows': {pitch label: {stat: badge}}} for one hitter's current view (his stats `s`, pitch table `pt`)."""
    tr = team_ranks(program)
    out = {'bbq': {}, 'rows': {}}
    for stat in RANK_STATS:
        b = _badge(stat, _rank_val(stat, s), (tr.get((vs, 'all')) or {}).get(stat, []))
        if b:
            out['bbq'][stat] = b
    for r in [pt['all']] + pt['rows']:
        sec = 'all' if r is pt['all'] else r['label']
        got = {}
        for stat in RANK_STATS:
            if stat == 'pu_pct' or stat == 'ev90' or stat == 'sweet_spot_pct':
                continue                      # not shown in the pitch-type table
            b = _badge(stat, _rank_val(stat, r), (tr.get((vs, sec)) or {}).get(stat, []))
            if b:
                got[stat] = b
        out['rows'][r['label']] = got
    return out


@cache.memo
def hitter_profile(key, include_demo=True, side='all', vs='all', frm=None, to=None):
    """vs = the pitcher's hand to show ('R', 'L' or 'all'). `side` is the older switch-hitter control (batting left = vs RHP) and still works."""
    _sp = key[len(SCOUT):].split('--')[0] if key.startswith(SCOUT) else None
    h = (collect_scouting(_sp if _sp in store.DEMO_PROGRAMS else None).get(key) if _sp is not None else _collect(include_demo).get(key))
    if not h:
        return None
    ps_all = [dict(p) for p in h['pitches']]       # a private copy: the switch-hitter handling below edits each pitch's side
    sides = {p['side'] for p in ps_all if p['side']}
    bats_seen = 'S' if len(sides) > 1 else (next(iter(sides)) if sides else None)
    bio = _bio(key, h, _players_index(), bats_seen)
    all_dates = sorted({p['date'] for p in ps_all if p['date']})
    range_empty = False
    if frm or to:                                  # date range: bio / handedness above still come from everything he has ever seen
        sub = [p for p in ps_all if p['date'] and (not frm or p['date'] >= frm) and (not to or p['date'] <= to)]
        if sub:
            ps_all = sub
        else:
            range_empty = True
    vs = vs if vs in ('R', 'L') else 'all'
    if vs == 'all' and side in ('L', 'R') and bio['bats'] == 'S':
        vs = 'R' if side == 'L' else 'L'
    switch = None
    if bio['bats'] == 'S':
        # The data rarely says which side a switch hitter hit from, so it comes from the pitcher's hand: left-handed against righties,
        # right-handed against lefties. Pitches with no known pitcher hand stay in the all-pitchers view only.
        for p in ps_all:
            if p.get('p_throws') in ('R', 'L'):
                p['side'] = 'L' if p['p_throws'] == 'R' else 'R'
        side = {'R': 'L', 'L': 'R'}.get(vs, 'all')
        switch = {'cur': side, 'n_all': len(ps_all), 'n_l': sum(1 for p in ps_all if p.get('p_throws') == 'R'),
                  'n_r': sum(1 for p in ps_all if p.get('p_throws') == 'L')}
        switch['unknown'] = len(ps_all) - switch['n_l'] - switch['n_r']
    else:
        side = 'all'
    ps = [p for p in ps_all if p.get('p_throws') == vs] if vs in ('R', 'L') else ps_all

    def _bip(rows):
        return sum(1 for p in rows if p['outcome'] == 'inplay' and p['ev'] is not None)
    vs_counts = {'all': {'pitches': len(ps_all), 'bip': _bip(ps_all)}}
    for hand in ('R', 'L'):
        sub = [p for p in ps_all if p.get('p_throws') == hand]
        vs_counts[hand] = {'pitches': len(sub), 'bip': _bip(sub)}
    bats = side if side in ('L', 'R') else bats_seen if not switch else 'S'
    s = hitter_stats(ps)
    pt = pitch_type_table(ps)
    badges = None if (key.startswith(SCOUT) or h.get('scouting')) else rank_badges(h['program'], vs, s, pt)
    import benchmarks as bm
    prow = []
    if s['ev90'] is not None:
        prow.append({'label': 'EV90', 'pctl': bm.interpolate(s['ev90'], bm.HITTER['ev90']), 'value_display': f"{s['ev90']:.1f}"})
    if s['whiff_pct'] is not None and len([p for p in ps if p['outcome'] in SWING]) >= 10:
        prow.append({'label': 'Whiff%', 'pctl': bm.interpolate(s['whiff_pct'], bm.HITTER['whiff_pct']), 'value_display': f"{s['whiff_pct']:.1f}%"})
    return {'bio': bio, 'switch': switch, 'vs': vs, 'vs_counts': vs_counts, 'pt_table': pt, 'badges': badges, 'ps_n': len(ps), 'roster': h.get('roster'), 'pctl_html': sc.percentile_bars_html(prow) if prow else '', 'key': key, 'name': display_name(h['name']), 'program': h['program'], 'demo': h['demo'], 'bats': bats, 'opponent': h.get('opponent'), 'opp_slug': h.get('opp_slug'),
            's': s, 'notes': takeaways(s), 'dates': all_dates, 'range_empty': range_empty,
            'zone_ev': zone_ev_data(ps),
            'decision_svg': decision_chart_svg(ps, side=bats if bats in ('L', 'R') else None),
            'zones': h.get('zones'), 'zones_tagged': sum(1 for b in (h.get('zones') or []) if b.get('tag')),
            'decision_svg_i': team_decision_chart_svg([(display_name(h['name']), p) for p in ps], width=420, height=470, side=bats if bats in ('L', 'R') else None, dot=.66)[0],
            'spray': spray_html(ps, park=_home_park(h, key))}


# ------------------------------------------------------------------ hitter bios (card + profile header)
HITTER_BIOS_PATH = os.path.join(store.DATA_DIR, 'hitters.json')
_DEMO_BIOS_PATH = os.path.join(store.DEMO_DIR, 'hitters.json')


def _load_json(p):
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_bio(key, fields):
    """Coach edits for a hitter (position, bats/throws, height, weight, class). Kept in data/hitters.json and committed like the rosters."""
    d = _load_json(HITTER_BIOS_PATH)
    e = d.setdefault(key, {})
    e.update({k: v for k, v in fields.items()})
    os.makedirs(os.path.dirname(HITTER_BIOS_PATH), exist_ok=True)
    text = json.dumps(d, separators=(',', ':'), ensure_ascii=False)
    github_sync.atomic_write(HITTER_BIOS_PATH, text)
    github_sync.put_file('data/hitters.json', text.encode('utf-8'))


def _bio(key, h, players_idx, bats_seen):
    """Everything the card and profile header show. Priority: coach edits > the same person's pitcher profile (two-way players share one
    headshot and bio) > the uploaded roster > what the data itself shows (batting side)."""
    ov = _load_json(HITTER_BIOS_PATH).get(key) or (_load_json(_DEMO_BIOS_PATH).get(key) if h['demo'] else None) or {}
    rost = h.get('roster') or {}
    pm = None if h.get('scouting') else (roster_mod.match_name(h['name'], [(n, s) for n, s, pg in players_idx if pg == h['program']]) if players_idx else None)
    pslug = pm[0] if pm else None
    pl = (store.get_player(pslug) or {}) if pslug else {}
    hpos = next((t for t in rost.get('positions', []) if t not in ('RHP', 'LHP')), None)
    pos = ov.get('position') or ((pl.get('roles') or {}).get('hit') or {}).get('position') or ({'UTL': 'INF', 'DH': 'INF'}.get(hpos, hpos))
    if not pos and rost.get('positions'):
        pos = rost['positions'][0]
    if not pos and pl:
        pos = ((pl.get('roles') or {}).get('pitch') or {}).get('position')      # a pitcher who also bats
    prog = h['program']
    label = store.program_label(prog)
    pr = pl.get('roster') or {}
    cy = ov.get('class_year') or pr.get('class_year') or rost.get('class_year')
    gy = ov.get('grad_year') or pl.get('grad_year')
    import classyear
    _cs = classyear.player_state(h['program'], h['name'], cy, pl.get('roster_ys'), gy)
    cy = _cs['label'] or (None if (_cs['graduated'] or _cs['note']) else cy)
    two_way = bool(pslug and (pl.get('roles') or {}).get('pitch'))       # a real pitcher profile exists too (not just a name match)
    return {'name': display_name(h['name']), 'school': h.get('school_override') or pl.get('school') or label, 'program': prog, 'position': pos, 'two_way': two_way,
            'bats': ov.get('bats') or rost.get('bats') or pr.get('bats') or bats_seen,
            'throws': ov.get('throws') or rost.get('throws') or pr.get('throws'),
            'height_in': ov.get('height_in') or pl.get('height_in') or rost.get('height_in'),
            'weight_lbs': ov.get('weight_lbs') or pl.get('weight_lbs') or rost.get('weight_lbs'),
            'grad_year': gy, 'class_year': cy, 'class_label': _cs['grad'] or ('Graduated' if _cs['graduated'] else None), 'graduated': _cs['graduated'], 'class_note': _cs['note'],
            'number': ov.get('number') or rost.get('number') or pr.get('number'),
            'hometown': rost.get('hometown') or pr.get('hometown'),
            'pitcher_slug': pslug, 'photo_slug': pslug if (pslug and headshots.exists(pslug)) else (f'h_{key}' if headshots.exists(f'h_{key}') else None),
            'photo_kind': 'player' if (pslug and headshots.exists(pslug)) else 'hitter'}


def hitter_key_for(name, program, include_demo=True):
    """The hitter profile key for a pitcher (same person, same program), or None. Used for the Hitter/Pitcher switch on two-way players."""
    cands = [(display_name(h['name']), k) for k, h in _collect(include_demo).items() if h['program'] == program]
    m = roster_mod.match_name(name, cands) if cands else None
    return m[0] if m else None


def _players_index(program_agnostic=True):
    return [(b.get('name', ''), s, b.get('program') or 'shepherds') for s, b in store.list_players_view().items() if b.get('name')]

