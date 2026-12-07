"""Extracts per-player data from 2026_Shepherds_Live_AB_Data.xlsx for the report generator."""
import csv
import math
import os
import re
import openpyxl
from collections import defaultdict
import benchmarks as bm

DATA_XLSX = '/mnt/user-data/uploads/2026_Shepherds_Live_AB_Data.xlsx'  # default/fallback for CLI use

PITCH_TYPE_MAP = {
    'FB': 'Fastball', 'FB 1': 'Fastball', 'FB 2': 'Fastball', 'FB S': 'Fastball',
    'SL': 'Slider', 'SL 2': 'Slider', 'Sl': 'Slider',
    'CH': 'Changeup', 'CH 1': 'Changeup',
    'CB': 'Curveball', 'CB 1': 'Curveball', 'CB 2': 'Curveball',
    'CT': 'Cutter', 'SP': 'Splitter',
}
# Same palette as MINI_PITCH_COLORS below (sampled from the client's reference
# pitch-type legend), keyed by Full Swing's coarser labels so every pitcher
# chart in the app -- full report and Trackman-only -- uses one color scheme.
PITCH_COLORS = {
    'Fastball': '#c13d4d', 'Sinker': '#f0a139', 'Slider': '#ede750', 'Sweeper': '#d6b552',
    'Changeup': '#5abb4e', 'Curveball': '#5fcee9', 'Cutter': '#894432', 'Splitter': '#5daaab',
}


def _num(v):
    return v if isinstance(v, (int, float)) else None


def load_totals(xlsx_path=None):
    wb = openpyxl.load_workbook(xlsx_path or DATA_XLSX, data_only=True)
    ws = wb['Totals']

    def read_block(header_row, start_row, end_row):
        hdr = list(ws.iter_rows(min_row=header_row, max_row=header_row, values_only=True))[0]
        rows = []
        for r in range(start_row, end_row + 1):
            name = ws.cell(row=r, column=3).value
            if not name:
                continue
            d = {}
            for i, h in enumerate(hdr, start=1):
                if h is not None:
                    d[h] = ws.cell(row=r, column=i).value
            rows.append(d)
        return rows

    pitching = read_block(3, 4, 10)
    hitting = read_block(16, 17, 25)
    return pitching, hitting


def load_master_rows(xlsx_path=None):
    wb = openpyxl.load_workbook(xlsx_path or DATA_XLSX, data_only=True)
    ws = wb['Master']
    hdr = [c.value for c in ws[1]]
    idx = {h: i for i, h in enumerate(hdr) if h}
    rows = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if row[idx['Pitcher']] is None:
            continue
        rows.append({h: row[i] for h, i in idx.items()})
    return rows


# ---------------------------------------------------------------------------
# Master-tab-only pitcher stats -- no reliance on the Totals sheet's fixed
# Fastball/Curveball/Changeup/Other columns at all. Pitch-type labels come
# straight from each pitch's own "Pitch Type" cell (via PITCH_TYPE_MAP), so
# a pitcher who actually throws Slider/Cutter/Splitter instead of a true
# Curveball is represented correctly -- this is what fixed the Esteban/
# Samples Curveball-vs-Slider mislabeling.
#
# Plate-appearance (BF) boundaries aren't stored explicitly in Master, so
# they're inferred: consecutive rows with the same Pitcher+Batter belong to
# one PA, which ends the moment a pitch's outcome is one of the PA-ending
# values below (or the Pitcher/Batter changes without one, as a fallback
# for any incomplete/edge-case AB).
_PA_END_OUTCOMES = {'BB', 'K', 'bK', 'In Play', 'HBP'}
_SWING_OUTCOMES = {'Foul', 'In Play', 'Yes'}  # 'Yes' = swinging strike/whiff


def _group_plate_appearances(master_rows, pitcher_name):
    pas, cur, cur_key = [], [], None
    for r in master_rows:
        if r.get('Pitcher') != pitcher_name:
            continue
        key = (r.get('Pitcher'), r.get('Batter'))
        if cur_key is not None and key != cur_key and cur:
            pas.append(cur)
            cur = []
        cur_key = key
        cur.append(r)
        if r.get('Sw/Miss/Outcome') in _PA_END_OUTCOMES:
            pas.append(cur)
            cur, cur_key = [], None
    if cur:
        pas.append(cur)
    return pas


def pitcher_master_stats(master_rows, pitcher_name):
    """Everything the report needs about a pitcher, computed straight from
    Master rows: overall rate stats (for the percentile bars) plus a
    per-pitch-type tracking table (usage/K%/whiff%/velo/spin/EV/SO),
    keyed off real per-pitch Pitch Type labels rather than Totals columns.

    NOTE: G / IP / H / WHIP still aren't derivable from Master alone --
    there's no outs-recorded or hit-vs-out-on-balls-in-play data here, so
    those keep coming from the Totals sheet (or the per-player sheets)
    until that data is captured at the point of entry.
    """
    prows = [r for r in master_rows if r.get('Pitcher') == pitcher_name]
    pas = _group_plate_appearances(master_rows, pitcher_name)
    bf = len(pas)

    k = bb = hbp = fps = 0
    strikes = pitches_with_bs = swings = whiffs = 0
    for pa in pas:
        last = pa[-1].get('Sw/Miss/Outcome')
        if last in ('K', 'bK'):
            k += 1
        elif last == 'BB':
            bb += 1
        elif last == 'HBP':
            hbp += 1
        if pa[0].get('Ball/Strike') == 1:
            fps += 1
        for p in pa:
            bs = p.get('Ball/Strike')
            if bs is not None:
                pitches_with_bs += 1
                if bs == 1:
                    strikes += 1
            oc = p.get('Sw/Miss/Outcome')
            if oc in _SWING_OUTCOMES:
                swings += 1
                if oc == 'Yes':
                    whiffs += 1

    overall = {
        'bf': bf, 'k': k, 'bb': bb, 'hbp': hbp,
        'strike_pct': round(100 * strikes / pitches_with_bs, 1) if pitches_with_bs else None,
        'fps_pct': round(100 * fps / bf, 1) if bf else None,
        'k_pct': round(100 * k / bf, 1) if bf else None,
        'bb_pct': round(100 * bb / bf, 1) if bf else None,
        'whiff_pct': round(100 * whiffs / swings, 1) if swings else None,
    }

    by_type = defaultdict(lambda: {'n': 0, 'k': 0, 'swings': 0, 'whiffs': 0,
                                    'velos': [], 'spins': [], 'evs': [], 'so': 0,
                                    'strikes': 0, 'pitches_with_bs': 0})
    total_pitches = len(prows)
    for r in prows:
        label = PITCH_TYPE_MAP.get(r.get('Pitch Type'))
        if not label:
            continue
        d = by_type[label]
        d['n'] += 1
        oc = r.get('Sw/Miss/Outcome')
        if oc in ('K', 'bK'):
            d['k'] += 1
            d['so'] += 1
        if oc in _SWING_OUTCOMES:
            d['swings'] += 1
            if oc == 'Yes':
                d['whiffs'] += 1
        if _num(r.get('Velocity')) is not None:
            d['velos'].append(r['Velocity'])
        if _num(r.get('SpinRate')) is not None:
            d['spins'].append(r['SpinRate'])
        if _num(r.get('ExitSpeed')) is not None:
            d['evs'].append(r['ExitSpeed'])
        # Ball/Strike: 1 = strike, 0 = ball -- per-pitch-type Strike%,
        # same convention as the overall Strike% above.
        bs = r.get('Ball/Strike')
        if bs is not None:
            d['pitches_with_bs'] += 1
            if bs == 1:
                d['strikes'] += 1

    tracking = []
    for label, d in sorted(by_type.items(), key=lambda kv: -kv[1]['n']):
        tracking.append({
            'type': label,
            'n': d['n'],
            'pct': 100 * d['n'] / total_pitches if total_pitches else 0,
            'k_pct': 100 * d['k'] / d['n'] if d['n'] else 0,
            'whiff_pct': 100 * d['whiffs'] / d['swings'] if d['swings'] else 0,
            'strike_pct': round(100 * d['strikes'] / d['pitches_with_bs'], 1) if d['pitches_with_bs'] else None,
            'velo': round(sum(d['velos']) / len(d['velos']), 1) if d['velos'] else None,
            'top_velo': round(max(d['velos']), 1) if d['velos'] else None,
            'spin': round(sum(d['spins']) / len(d['spins'])) if d['spins'] else None,
            'ev': round(sum(d['evs']) / len(d['evs']), 1) if d['evs'] else None,
            'so': d['so'],
        })
    return overall, tracking


def pitcher_spin_ev_so(master_rows, pitcher_name):
    buckets = defaultdict(lambda: {'spins': [], 'evs': [], 'so': 0, 'velos': []})
    for row in master_rows:
        if row.get('Pitcher') != pitcher_name:
            continue
        label = PITCH_TYPE_MAP.get(row.get('Pitch Type'))
        if not label:
            continue
        if _num(row.get('SpinRate')) is not None:
            buckets[label]['spins'].append(row['SpinRate'])
        if _num(row.get('ExitSpeed')) is not None:
            buckets[label]['evs'].append(row['ExitSpeed'])
        if _num(row.get('Velocity')) is not None:
            buckets[label]['velos'].append(row['Velocity'])
        outcome = row.get('Sw/Miss/Outcome') or row.get('Outcome')
        if outcome in ('K', 'bK'):
            buckets[label]['so'] += 1
    result = {}
    for label, d in buckets.items():
        result[label] = {
            'spin': round(sum(d['spins']) / len(d['spins'])) if d['spins'] else None,
            'ev': round(sum(d['evs']) / len(d['evs']), 1) if d['evs'] else None,
            'so': d['so'],
            'velo': round(sum(d['velos']) / len(d['velos']), 1) if d['velos'] else None,
            'top_velo': round(max(d['velos']), 1) if d['velos'] else None,
            'n': len(d['velos']),
        }
    return result


def hitter_spray_points(master_rows, hitter_name):
    pts = []
    for row in master_rows:
        if row.get('Batter') != hitter_name:
            continue
        if _num(row.get('Direction')) is not None and _num(row.get('Distance')) is not None:
            pts.append({
                'direction': row['Direction'], 'distance': row['Distance'],
                'ev': _num(row.get('ExitSpeed')), 'la': _num(row.get('Angle')),
            })
    return pts


def hitter_derived_metrics(master_rows, hitter_name):
    balls = []
    for row in master_rows:
        if row.get('Batter') != hitter_name:
            continue
        ev = _num(row.get('ExitSpeed'))
        if ev is None:
            continue
        balls.append({'ev': ev, 'dist': _num(row.get('Distance')), 'angle': _num(row.get('Angle')), 'squp': _num(row.get('SquaredUp'))})
    if not balls:
        return {}
    top_half = sorted(balls, key=lambda b: b['ev'], reverse=True)[:max(1, len(balls) // 2)]
    dists = [b['dist'] for b in top_half if b['dist'] is not None]
    angles = [b['angle'] for b in balls if b['angle'] is not None]
    squps = [b['squp'] for b in balls if b['squp'] is not None]
    return {
        'top50_dist': round(sum(dists) / len(dists), 1) if dists else None,
        'avg_launch_angle': round(sum(angles) / len(angles), 1) if angles else None,
        'squared_up_pct': round(100 * sum(squps) / len(squps), 1) if squps else None,
    }


def pitcher_velo_ev_metrics(master_rows, pitcher_name):
    """Fastball Velo and Avg Exit Velo Allowed aren't on the Totals sheet at
    all — they only exist as raw per-pitch values on the Master tab — so
    they're computed here the same way pitcher_spin_ev_so derives its
    per-pitch-type numbers, just rolled up across all of this pitcher's
    pitches instead of split by type."""
    fb_velos, all_evs = [], []
    for row in master_rows:
        if row.get('Pitcher') != pitcher_name:
            continue
        label = PITCH_TYPE_MAP.get(row.get('Pitch Type'))
        if label == 'Fastball' and _num(row.get('Velocity')) is not None:
            fb_velos.append(row['Velocity'])
        if _num(row.get('ExitSpeed')) is not None:
            all_evs.append(row['ExitSpeed'])
    return {
        'fb_velo': round(sum(fb_velos) / len(fb_velos), 1) if fb_velos else None,
        'avg_ev_allowed': round(sum(all_evs) / len(all_evs), 1) if all_evs else None,
    }


def build_pitcher_percentiles(totals_row, velo_ev=None):
    def pct(key, val):
        return bm.interpolate(val, bm.PITCHER[key]) if val is not None else None

    velo_ev = velo_ev or {}
    fb_velo = _num(velo_ev.get('fb_velo'))
    avg_ev_allowed = _num(velo_ev.get('avg_ev_allowed'))

    strike_pct = _num(totals_row.get('S%'))
    strike_pct = strike_pct * 100 if strike_pct is not None else None
    fps_pct = _num(totals_row.get('FPS%'))
    fps_pct = fps_pct * 100 if fps_pct is not None else None
    k_pct = _num(totals_row.get('K%'))
    k_pct = k_pct * 100 if k_pct is not None else None
    bb_pct = _num(totals_row.get('BB%'))
    bb_pct = bb_pct * 100 if bb_pct is not None else None
    whiff_pct = _num(totals_row.get('SW/M%'))
    whiff_pct = whiff_pct * 100 if whiff_pct is not None else None

    rows = [
        {'label': 'FB Velo', 'value': fb_velo, 'pctl': pct('fb_velo', fb_velo), 'unit': ''},
        {'label': 'Avg EV Allowed', 'value': avg_ev_allowed, 'pctl': pct('avg_ev_allowed', avg_ev_allowed), 'unit': ''},
        {'label': 'Strike%', 'value': strike_pct, 'pctl': pct('strike_pct', strike_pct), 'unit': '%'},
        {'label': 'FPS%', 'value': fps_pct, 'pctl': pct('fps_pct', fps_pct), 'unit': '%'},
        {'label': 'K%', 'value': k_pct, 'pctl': pct('k_pct', k_pct), 'unit': '%'},
        {'label': 'BB%', 'value': bb_pct, 'pctl': pct('bb_pct', bb_pct), 'unit': '%'},
        {'label': 'Whiff%', 'value': whiff_pct, 'pctl': pct('whiff_pct', whiff_pct), 'unit': '%'},
    ]
    return [r for r in rows if r['value'] is not None]


def build_pitcher_percentiles_master(overall, velo_ev=None):
    """Same output shape as build_pitcher_percentiles(), but Strike%/FPS%/
    K%/BB%/Whiff% come from the Master-tab-derived `overall` dict (see
    pitcher_master_stats) instead of the Totals sheet's S%/FPS%/K%/BB%/
    SW-M% columns. FB Velo and Avg EV Allowed were already Master-derived
    either way."""
    def pct(key, val):
        return bm.interpolate(val, bm.PITCHER[key]) if val is not None else None

    velo_ev = velo_ev or {}
    fb_velo = _num(velo_ev.get('fb_velo'))
    avg_ev_allowed = _num(velo_ev.get('avg_ev_allowed'))
    overall = overall or {}

    rows = [
        {'label': 'FB Velo', 'value': fb_velo, 'pctl': pct('fb_velo', fb_velo), 'unit': ''},
        {'label': 'Avg EV Allowed', 'value': avg_ev_allowed, 'pctl': pct('avg_ev_allowed', avg_ev_allowed), 'unit': ''},
        {'label': 'Strike%', 'value': overall.get('strike_pct'), 'pctl': pct('strike_pct', overall.get('strike_pct')), 'unit': '%'},
        {'label': 'FPS%', 'value': overall.get('fps_pct'), 'pctl': pct('fps_pct', overall.get('fps_pct')), 'unit': '%'},
        {'label': 'K%', 'value': overall.get('k_pct'), 'pctl': pct('k_pct', overall.get('k_pct')), 'unit': '%'},
        {'label': 'BB%', 'value': overall.get('bb_pct'), 'pctl': pct('bb_pct', overall.get('bb_pct')), 'unit': '%'},
        {'label': 'Whiff%', 'value': overall.get('whiff_pct'), 'pctl': pct('whiff_pct', overall.get('whiff_pct')), 'unit': '%'},
    ]
    return [r for r in rows if r['value'] is not None]


def build_hitter_percentiles(totals_row, derived):
    def pct(key, val):
        return bm.interpolate(val, bm.HITTER[key]) if val is not None else None

    ev90 = _num(totals_row.get('EV90'))
    bs90 = _num(totals_row.get('BatSpeed90'))
    k_pct = _num(totals_row.get('K%'))
    k_pct = k_pct * 100 if k_pct is not None else None
    bb_pct = _num(totals_row.get('BB%'))
    bb_pct = bb_pct * 100 if bb_pct is not None else None
    whiff_pct = _num(totals_row.get('Whiff %'))
    whiff_pct = whiff_pct * 100 if whiff_pct is not None else None
    top50 = derived.get('top50_dist')
    angle = derived.get('avg_launch_angle')
    squp = derived.get('squared_up_pct')
    launch_q_pctl = pct('launch_quality', abs(angle - 18)) if angle is not None else None

    rows = [
        {'label': 'EV90', 'value': ev90, 'pctl': pct('ev90', ev90), 'unit': ''},
        {'label': 'Bat Speed 90', 'value': bs90, 'pctl': pct('bat_speed', bs90), 'unit': ''},
        {'label': 'Top 50% Dist', 'value': top50, 'pctl': pct('top50_dist', top50), 'unit': 'ft'},
        {'label': 'Avg Launch °', 'value': angle, 'pctl': launch_q_pctl, 'unit': '°'},
        {'label': 'Squared Up %', 'value': squp, 'pctl': pct('squared_up', squp), 'unit': '%'},
        {'label': 'Whiff %', 'value': whiff_pct, 'pctl': pct('whiff_pct', whiff_pct), 'unit': '%'},
        {'label': 'K%', 'value': k_pct, 'pctl': pct('k_pct', k_pct), 'unit': '%'},
        {'label': 'BB%', 'value': bb_pct, 'pctl': pct('bb_pct', bb_pct), 'unit': '%'},
    ]
    return [r for r in rows if r['value'] is not None]


# --- Trackman (optional, pitching-only) --------------------------------
# Full Swing's own export has no break/spin data at all (see the Pitch
# Movement Profile / Spin Direction "sample values" warning notes), but some
# players also get a Trackman report from their school -- this section reads
# that CSV and fills those two charts with real numbers when one's attached.
#
# VERIFIED against a real export (LiveBpPitching, Oct 2026 -- a single
# live-BP bullpen session, "Last, First" name format):
#   - Column names: 'Pitcher', 'TaggedPitchType', 'HorzBreak',
#     'InducedVertBreak', 'SpinRate', 'SpinAxis' all matched exactly as
#     assumed. TaggedPitchType values like "ChangeUp" fold fine through the
#     existing lowercase/strip normalization.
#   - Pitcher name is "Last, First" in this export; the comma-swap in
#     _normalize_name() already handles it correctly.
#   - Trackman ALSO exports a ready-made clock-face string in a 'Tilt'
#     column (e.g. "1:45") -- no degree math needed when it's present, and
#     it's what's actually used below in preference to deriving one.
#   - Cross-checking this file's 'Tilt' against its own raw 'SpinAxis'
#     degrees disproved the original guess (0 deg = 12:00): the real mapping
#     is 180 deg = 12:00, increasing clockwise -- i.e.
#     clock_minutes = ((SpinAxis_deg - 180) % 360) * 2. Fixed below; this is
#     now only a fallback for a file that has SpinAxis but no Tilt column.
#   - This export also carries a Hawk-Eye-style 3D measurement block
#     (SpinAxis3dTransverseAngle/LongitudinalAngle/ActiveSpinRate/
#     SpinEfficiency/Tilt) -- a genuine second, *observed* axis distinct from
#     the inferred spin-based one, matching what Baseball Savant's own
#     spin-based-vs-observed chart actually compares. It was empty in every
#     row of this particular session (not every Trackman setup measures it),
#     so the code below reads it when populated and falls back to the
#     spin-based value (same as before) when it isn't.
#   - Induced Vertical Break is preferred over raw Vertical Break when both
#     are present, since IVB (gravity removed) is what the movement-profile
#     chart is meant to show -- unchanged, confirmed both columns coexist in
#     this export.

TRACKMAN_TYPE_MAP = {
    'fourseamfastball': 'Fastball', 'fourseam': 'Fastball', 'fastball': 'Fastball',
    'twoseamfastball': 'Fastball', 'twoseam': 'Fastball',
    'sinker': 'Sinker',
    'slider': 'Slider', 'sweeper': 'Slider',
    'changeup': 'Changeup', 'change': 'Changeup',
    'curveball': 'Curveball', 'curve': 'Curveball', 'knucklecurve': 'Curveball',
    'cutter': 'Cutter',
    'splitter': 'Splitter', 'splitfinger': 'Splitter',
}

# Finer labels for the Trackman-only mini report, matching Savant's own
# pitch-type chips (4-Seam / Sinker / Slider / Sweeper / Cutter / Split /
# Curve / Change). The main map above folds these into Full Swing's coarser
# labels so Trackman rows can merge into Full-Swing-derived tracking rows;
# the mini report has no Full Swing rows to line up with, so it keeps them.
TRACKMAN_FINE_TYPE_MAP = {
    'fourseamfastball': '4-Seam', 'fourseam': '4-Seam', 'fastball': '4-Seam', '4seam': '4-Seam',
    'twoseamfastball': 'Sinker', 'twoseam': 'Sinker', 'sinker': 'Sinker',
    'slider': 'Slider', 'sweeper': 'Sweeper',
    'changeup': 'Change', 'change': 'Change',
    'curveball': 'Curve', 'curve': 'Curve', 'knucklecurve': 'Curve',
    'cutter': 'Cutter',
    'splitter': 'Split', 'splitfinger': 'Split',
    'untagged': 'Untagged',      # Full Swing exports carry no pitch type; the converter stamps this so velo/spin still show
}
# Sampled from the client's reference pitch-type legend.
MINI_PITCH_COLORS = {
    'Sinker': '#f0a139', 'Curve': '#5fcee9', '4-Seam': '#c13d4d', 'Slider': '#ede750',
    'Cutter': '#894432', 'Split': '#5daaab', 'Sweeper': '#d6b552', 'Change': '#5abb4e', 'Untagged': '#9aa5ab',
}

_TM_PITCHER_COLS = ['Pitcher', 'PitcherName', 'Pitcher Name']
_TM_TYPE_COLS = ['TaggedPitchType', 'AutoPitchType', 'PitchType', 'Pitch Type']
_TM_HB_COLS = ['HorzBreak', 'Horizontal Break', 'HBreak', 'HB']
_TM_IVB_COLS = ['InducedVertBreak', 'Induced Vertical Break', 'IVB']
_TM_VB_COLS = ['VertBreak', 'Vertical Break', 'VB']
_TM_SPIN_RATE_COLS = ['SpinRate', 'Spin Rate']
_TM_SPIN_AXIS_COLS = ['SpinAxis', 'Spin Axis']
# Ready-made clock-face string Trackman supplies directly (preferred -- no
# degree math, and it's quantized/rounded the same way Trackman's own
# reports show it).
_TM_TILT_COLS = ['Tilt']
# The true measured ("observed") axis, when this export's Trackman/Hawk-Eye
# setup actually captures it -- also a ready clock-face string.
_TM_OBS_TILT_COLS = ['SpinAxis3dTilt', 'Spin Axis 3d Tilt']
_TM_SPIN_EFF_COLS = ['SpinAxis3dSpinEfficiency', 'SpinEfficiency', 'Spin Efficiency', 'Spin Efficiency (release)']
_TM_VELO_COLS = ['RelSpeed', 'Velocity', 'Velo', 'PitchVelocity', 'Pitch Velocity']
_TM_THROWS_COLS = ['PitcherThrows', 'Pitcher Throws']
_TM_TEAM_COLS = ['PitcherTeam', 'Pitcher Team']
_TM_DATE_COLS = ['Date']
_TM_LOC_SIDE_COLS = ['PlateLocSide', 'Plate Loc Side']
_TM_LOC_HEIGHT_COLS = ['PlateLocHeight', 'Plate Loc Height']
_TM_CALL_COLS = ['PitchCall', 'Pitch Call']
_TM_BATSIDE_COLS = ['BatterSide', 'Batter Side']
_TM_EV_COLS = ['ExitSpeed', 'Exit Speed', 'ExitVelocity']
_TM_VAA_COLS = ['VertApprAngle', 'Vert Appr Angle', 'VerticalApproachAngle']
# a pitch counts as a strike for Strike% if it was called/swinging, fouled, or put in play
_TM_STRIKE_CALLS = {'strikecalled', 'strikeswinging', 'foulball', 'foulballnotfieldable', 'foulballfieldable', 'inplay'}
_TM_BALL_CALLS = {'ballcalled', 'ballintheDirt'.lower(), 'ballinDirt'.lower(), 'hitbypitch', 'intentionalball'}
_TM_BALLS_COLS = ['Balls']
_TM_STRIKES_COLS = ['Strikes']


def _tm_get(row, candidates):
    """Case/space/dash-insensitive header lookup against whatever columns
    this particular Trackman export actually has."""
    for c in candidates:
        if c in row:
            return row[c]
    norm_targets = {c.strip().lower().replace(' ', '').replace('-', '') for c in candidates}
    for k, v in row.items():
        nk = (k or '').strip().lower().replace(' ', '').replace('-', '')
        if nk in norm_targets:
            return v
    return None


def _tm_num(v):
    try:
        if v is None or str(v).strip() == '':
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _normalize_name(raw):
    if not raw:
        return ''
    raw = str(raw).strip()
    if ',' in raw:
        last, first = [p.strip() for p in raw.split(',', 1)]
        raw = f'{first} {last}'
    return ' '.join(sorted(re.findall(r"[a-z]+", raw.lower())))


def _normalize_pitch_type(raw, fine=False):
    if not raw:
        return None
    key = str(raw).strip().lower().replace(' ', '').replace('-', '')
    return (TRACKMAN_FINE_TYPE_MAP if fine else TRACKMAN_TYPE_MAP).get(key)


def _circular_mean_minutes(minutes_list):
    """Circular mean over clock-face positions expressed as minutes past
    12:00 on a 12-hour face (0-720), so averaging across the 12:00/0:00
    wrap-around (e.g. 11:45 and 12:15) comes out right instead of landing on
    the wrong side of the clock."""
    if not minutes_list:
        return None
    angles = [m / 720 * 2 * math.pi for m in minutes_list]
    sin_sum = sum(math.sin(a) for a in angles)
    cos_sum = sum(math.cos(a) for a in angles)
    mean_angle = math.atan2(sin_sum, cos_sum) % (2 * math.pi)
    return mean_angle / (2 * math.pi) * 720


def _minutes_to_clock(total_minutes, quantize_to=15):
    """Minutes-past-12:00 -> 'H:MM' string. Rounds to the nearest 15-minute
    mark by default, matching how Trackman's own Tilt column is quantized
    (pitch-to-pitch spin-axis wobble makes finer precision look falsely
    exact)."""
    if total_minutes is None:
        return None
    if quantize_to:
        total_minutes = round(total_minutes / quantize_to) * quantize_to
    total_minutes = total_minutes % 720
    hour = int(total_minutes // 60) % 12
    minute = int(round(total_minutes % 60)) % 60
    return f'{hour or 12}:{minute:02d}'


def _spinaxis_deg_to_minutes(deg):
    """Converts TrackMan's raw SpinAxis degree value to the same clock-face
    'minutes past 12:00' convention as its own Tilt column -- verified
    against a real export (SpinAxis=231.78 -> Tilt=1:45, 239.79 -> 2:00,
    213.36 -> 1:00, etc.): 12:00 sits at SpinAxis=180 degrees, increasing
    clockwise from there. Only used as a fallback when a file has SpinAxis
    but no ready-made Tilt column."""
    if deg is None:
        return None
    return ((deg - 180) % 360) * 2  # 360 degrees <-> 720 clock-minutes


def _clock_str_to_minutes(s):
    """Parses a 'H:MM' clock-face string (as Trackman's Tilt/SpinAxis3dTilt
    columns give it) into minutes past 12:00 on a 12-hour face."""
    if not s:
        return None
    m = re.match(r'^\s*(\d{1,2}):(\d{2})\s*$', str(s))
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    return (hour % 12) * 60 + minute


def _gyro_deg_from_efficiency(eff):
    if eff is None:
        return None
    eff = eff / 100 if eff > 1.5 else eff  # tolerate either 0-1 or 0-100 scale
    eff = max(-1.0, min(1.0, eff))
    return round(math.degrees(math.acos(eff)))


def load_trackman_rows(csv_path):
    """Reads a Trackman per-pitch CSV export into a list of plain dicts.
    No fixed schema assumed beyond "it has headers" -- pitcher_trackman_movement()
    does its own flexible column matching against whatever's actually there.
    Missing/not-yet-uploaded file just means no Trackman data -- same as a
    player who never got one -- rather than an error."""
    if not csv_path or not os.path.exists(csv_path):
        return []
    with open(csv_path, newline='', encoding='utf-8-sig') as f:
        lines = f.read().splitlines()
    # Exports passed through Numbers/Excel sometimes get a title line (the sheet name) above the real header
    # row; skip to the first line that actually looks like the header.
    start = 0
    for i, ln in enumerate(lines[:10]):
        if ln.count(',') >= 5 and 'Pitcher' in ln:
            start = i
            break
    rows = list(csv.DictReader(lines[start:]))
    # Warm-up pitches (Trackman's PitchSession column) aren't part of the outing, so they stay out of every report
    return [r for r in rows if (r.get('PitchSession') or '').strip().lower() != 'warmup']


def pitcher_trackman_movement(trackman_rows, pitcher_name, fine=False):
    """Groups a Trackman export's break/spin numbers by pitch type for one
    pitcher, normalized to this app's own pitch-type labels (Fastball,
    Slider, Changeup, Curveball, Cutter, Splitter, Sinker) so they line up
    with the Full-Swing-derived `tracking` rows they're merged into.
    Returns {type: {'hb', 'ivb', 'spin_rate', 'spin_based_clock',
    'observed_clock', 'spin_deviation'}}."""
    if not trackman_rows:
        return {}
    target = _normalize_name(pitcher_name)
    by_type = defaultdict(lambda: {
        'hb': [], 'ivb': [], 'spin_rate': [],
        'tilt_min': [], 'obs_tilt_min': [], 'spin_eff': [], 'points': [],
    })

    for row in trackman_rows:
        raw_name = _tm_get(row, _TM_PITCHER_COLS)
        if _normalize_name(raw_name) != target:
            continue
        label = _normalize_pitch_type(_tm_get(row, _TM_TYPE_COLS), fine=fine)
        if not label:
            continue
        d = by_type[label]
        hb = _tm_num(_tm_get(row, _TM_HB_COLS))
        ivb = _tm_num(_tm_get(row, _TM_IVB_COLS))
        if ivb is None:
            ivb = _tm_num(_tm_get(row, _TM_VB_COLS))  # raw break as a fallback, not induced
        spin_rate = _tm_num(_tm_get(row, _TM_SPIN_RATE_COLS))
        spin_eff = _tm_num(_tm_get(row, _TM_SPIN_EFF_COLS))

        # Prefer Trackman's own ready-made clock string; fall back to
        # deriving one from the raw SpinAxis degrees only if Tilt is absent.
        tilt_min = _clock_str_to_minutes(_tm_get(row, _TM_TILT_COLS))
        if tilt_min is None:
            tilt_min = _spinaxis_deg_to_minutes(_tm_num(_tm_get(row, _TM_SPIN_AXIS_COLS)))
        obs_tilt_min = _clock_str_to_minutes(_tm_get(row, _TM_OBS_TILT_COLS))

        if hb is not None and ivb is not None:
            d['points'].append((hb, ivb, _tm_num(_tm_get(row, _TM_VELO_COLS))))
        if hb is not None:
            d['hb'].append(hb)
        if ivb is not None:
            d['ivb'].append(ivb)
        if spin_rate is not None:
            d['spin_rate'].append(spin_rate)
        if tilt_min is not None:
            d['tilt_min'].append(tilt_min)
        if obs_tilt_min is not None:
            d['obs_tilt_min'].append(obs_tilt_min)
        if spin_eff is not None:
            d['spin_eff'].append(spin_eff)

    out = {}
    for label, d in by_type.items():
        spin_based_clock = _minutes_to_clock(_circular_mean_minutes(d['tilt_min']))
        # No real "observed" (Hawk-Eye 3D) measurement for this pitch type ->
        # same simplification as before: show the spin-based value in both.
        observed_clock = _minutes_to_clock(_circular_mean_minutes(d['obs_tilt_min'])) if d['obs_tilt_min'] else spin_based_clock
        out[label] = {
            'points': d['points'],
            'hb': round(sum(d['hb']) / len(d['hb']), 1) if d['hb'] else None,
            'ivb': round(sum(d['ivb']) / len(d['ivb']), 1) if d['ivb'] else None,
            'spin_rate': round(sum(d['spin_rate']) / len(d['spin_rate'])) if d['spin_rate'] else None,
            'spin_based_clock': spin_based_clock,
            'observed_clock': observed_clock,
            'spin_deviation': _gyro_deg_from_efficiency(sum(d['spin_eff']) / len(d['spin_eff'])) if d['spin_eff'] else None,
        }
    return out


def pitcher_trackman_summary(trackman_rows, pitcher_name):
    """Builds a Trackman-only pitch-by-pitch summary for a pitcher who has
    no Full Swing workbook yet -- usage%, velo (avg/top) and the
    movement/spin numbers from pitcher_trackman_movement(), all computed
    straight from this one CSV. Deliberately has no season line, percentiles
    or comps -- those need a Full Swing export this player doesn't have.
    Returns (meta, pitches): meta = {'throws','team','date','n_pitches'},
    pitches = per-type dicts sorted by usage desc."""
    if not trackman_rows:
        return {}, []
    target = _normalize_name(pitcher_name)
    movement = pitcher_trackman_movement(trackman_rows, pitcher_name, fine=True)

    by_type = defaultdict(lambda: {'n': 0, 'velo': [], 'points': [], 'pids': [], 'loc': [], 'spin': [], 'vaa': [], 'strikes': 0, 'called': 0})
    meta = {'throws': None, 'team': None, 'date': None, 'n_pitches': 0, 'log': [], 'release': []}
    for row in trackman_rows:
        raw_name = _tm_get(row, _TM_PITCHER_COLS)
        if _normalize_name(raw_name) != target:
            continue
        meta['n_pitches'] += 1
        if meta['throws'] is None:
            meta['throws'] = _tm_get(row, _TM_THROWS_COLS)
        if meta['team'] is None:
            meta['team'] = _tm_get(row, _TM_TEAM_COLS)
        if meta['date'] is None:
            meta['date'] = _tm_get(row, _TM_DATE_COLS)
        _d = _tm_get(row, _TM_DATE_COLS)
        if _d and _d not in meta.setdefault('dates', []):
            meta['dates'].append(_d)
        label = _normalize_pitch_type(_tm_get(row, _TM_TYPE_COLS), fine=True)
        if not label:
            continue
        d = by_type[label]
        d['n'] += 1
        velo = _tm_num(_tm_get(row, _TM_VELO_COLS))
        _rh = _tm_num(_tm_get(row, ['RelHeight', 'Release Height']))
        _rs = _tm_num(_tm_get(row, ['RelSide', 'Release Side']))
        if _rh is not None and _rs is not None:
            meta['release'].append({'type': label, 'h': _rh, 's': _rs,
                                    'ext': _tm_num(_tm_get(row, ['Extension', 'Release Extension']))})
        # --- pitch log row (one per tagged pitch, in outing order)
        _call = (_tm_get(row, _TM_CALL_COLS) or '').strip()
        _batter = (_tm_get(row, ['Batter', 'BatterName', 'Batter Name']) or '').strip()
        if ',' in _batter:
            _last, _first = [x.strip() for x in _batter.split(',', 1)]
            _batter = f'{_first} {_last}'.strip()
        _tilt = _tm_get(row, _TM_TILT_COLS)
        _tmin = _clock_str_to_minutes(_tilt)
        if _tmin is None:
            _ax = _tm_num(_tm_get(row, _TM_SPIN_AXIS_COLS))
            _tmin = _spinaxis_deg_to_minutes(_ax) if _ax is not None else None
        _ivb_l = _tm_num(_tm_get(row, _TM_IVB_COLS))
        if _ivb_l is None:
            _ivb_l = _tm_num(_tm_get(row, _TM_VB_COLS))
        meta['log'].append({
            'n': len(meta['log']) + 1, 'batter': _batter,
            'bats': (_tm_get(row, _TM_BATSIDE_COLS) or '').strip()[:1].upper(),
            'type': label, 'velo': _tm_num(_tm_get(row, _TM_VELO_COLS)),
            'ivb': _ivb_l, 'hb': _tm_num(_tm_get(row, _TM_HB_COLS)),
            'spin': _tm_num(_tm_get(row, _TM_SPIN_RATE_COLS)),
            'spin_dir': _minutes_to_clock(_tmin) if _tmin is not None else None,
            'ext': _tm_num(_tm_get(row, ['Extension', 'Release Extension'])),
            'vaa': _tm_num(_tm_get(row, _TM_VAA_COLS)),
            'ev': _tm_num(_tm_get(row, _TM_EV_COLS)),
            'date': _tm_get(row, _TM_DATE_COLS),
            'balls': _tm_num(_tm_get(row, _TM_BALLS_COLS)), 'strikes': _tm_num(_tm_get(row, _TM_STRIKES_COLS)),
            'call': _call,
            'inning': _tm_num(_tm_get(row, ['Inning'])), 'half': (_tm_get(row, ['Top/Bottom']) or '').strip().lower(),
            'play': (_tm_get(row, ['PlayResult']) or '').strip(), 'hit_type': (_tm_get(row, ['TaggedHitType', 'HitType', 'AutoHitType']) or '').strip(),
            'kb': (_tm_get(row, ['KorBB']) or '').strip(), 'oop': _tm_num(_tm_get(row, ['OutsOnPlay'])),
        })
        if velo is not None:
            d['velo'].append(velo)
        spin = _tm_num(_tm_get(row, _TM_SPIN_RATE_COLS))
        if spin is not None:
            d['spin'].append(spin)
        vaa = _tm_num(_tm_get(row, _TM_VAA_COLS))
        if vaa is not None:
            d['vaa'].append(vaa)
        call_key = (_tm_get(row, _TM_CALL_COLS) or '').strip().lower()
        if call_key in _TM_STRIKE_CALLS:
            d['strikes'] += 1; d['called'] += 1
        elif call_key in _TM_BALL_CALLS:
            d['called'] += 1
        # every individual pitch, for the movement-profile scatter
        hb = _tm_num(_tm_get(row, _TM_HB_COLS))
        ivb = _tm_num(_tm_get(row, _TM_IVB_COLS))
        if ivb is None:
            ivb = _tm_num(_tm_get(row, _TM_VB_COLS))
        if hb is not None and ivb is not None:
            d['points'].append((hb, ivb, velo))
            d['pids'].append((row.get('PitchUID') or f"{row.get('Date')}|{row.get('PitchNo')}|{row.get('Time')}", str(row.get('Date') or '')[:10]))
        # plate location (feet), for the zone heat map. Trackman's PlateLocSide is + toward the right-handed batter's side (the catcher's left,
        # checked against hit-by-pitches and pitch-type tendencies), so it is flipped here: side + = catcher's right / 1B side, the way the charts draw it.
        side = _tm_num(_tm_get(row, _TM_LOC_SIDE_COLS))
        side = -side if side is not None else None
        height = _tm_num(_tm_get(row, _TM_LOC_HEIGHT_COLS))
        if side is not None and height is not None:
            d['loc'].append({
                'side': side, 'height': height, 'velo': velo, 'n': len(meta['log']),
                'call': (_tm_get(row, _TM_CALL_COLS) or '').strip(),
                'bats': (_tm_get(row, _TM_BATSIDE_COLS) or '').strip().lower()[:1].upper(),  # 'L' / 'R' / ''
                'count': f"{(_tm_get(row, _TM_BALLS_COLS) or '').strip()}-{(_tm_get(row, _TM_STRIKES_COLS) or '').strip()}",
            })

    total = sum(d['n'] for d in by_type.values()) or 1
    pitches = []
    for label, d in by_type.items():
        tm = movement.get(label, {})
        pitches.append({
            'type': label,
            'n': d['n'],
            'pct': d['n'] / total * 100,
            'velo': round(sum(d['velo']) / len(d['velo']), 1) if d['velo'] else None,
            'top_velo': round(max(d['velo']), 1) if d['velo'] else None,
            'points': d['points'], 'pids': d['pids'], 'loc': d['loc'],
            'strike_pct': (d['strikes'] / d['called'] * 100) if d['called'] else None,
            'spin_avg': round(sum(d['spin']) / len(d['spin'])) if d['spin'] else None,
            'spin_max': round(max(d['spin'])) if d['spin'] else None,
            'vaa': round(sum(d['vaa']) / len(d['vaa']), 1) if d['vaa'] else None,
            'hb': tm.get('hb'), 'ivb': tm.get('ivb'),
            'spin_rate': tm.get('spin_rate'),
            'spin_based_clock': tm.get('spin_based_clock'),
            'observed_clock': tm.get('observed_clock'),
            'spin_deviation': tm.get('spin_deviation'),
        })
    pitches.sort(key=lambda p: p['pct'], reverse=True)
    return meta, pitches


# Arm-slot model (frontal plane, as seen from behind the plate), calibrated against Baseball Savant's
# measured arm angles (pose-tracked shoulder and ball positions for ~765 MLB pitchers, 2026).
# Savant's angle is exactly atan2(release_z - shoulder_z, |release_x - shoulder_x|). The shoulder is not
# fixed: as the release gets lower the pitcher leans and the shoulder drops and moves out toward the arm
# side. Tyler Rogers (-61 deg): shoulder 0.53 x height, 0.27 x height out. Tim Hill (-22 deg): 0.64 / 0.15.
# Typical over-the-top pitcher: 0.70 / ~0.0. So the shoulder height and offset (as fractions of standing
# height) are interpolated from how low the release is (release height / standing height).
#   arm angle = angle of the line shoulder -> release point above horizontal
#                (0 = sidearm, 90 = straight over the top, negative = below the shoulder)
# Individual pitchers still vary with posture, so treat as +/- 5 (low slots: +/- 8; only a few such pitchers exist).
_SHOULDER_CURVE = [(0.20, 0.535, 0.27), (0.49, 0.62, 0.14), (0.55, 0.622, 0.133), (0.616, 0.622, 0.112),
                   (0.689, 0.65, 0.105), (0.77, 0.669, 0.068), (0.851, 0.684, 0.042), (0.932, 0.70, 0.011),
                   (1.05, 0.734, -0.013)]
SHOULDER_HEIGHT_FRAC = 0.70   # kept for reference / backwards compatibility
SHOULDER_OFFSET_FRAC = 0.0


def _shoulder_fracs(release_frac):
    pts = _SHOULDER_CURVE
    if release_frac <= pts[0][0]:
        return pts[0][1], pts[0][2]
    for (x0, y0, o0), (x1, y1, o1) in zip(pts, pts[1:]):
        if release_frac <= x1:
            t = (release_frac - x0) / (x1 - x0)
            return y0 + t * (y1 - y0), o0 + t * (o1 - o0)
    return pts[-1][1], pts[-1][2]


# ---- Arm angle, v2 (fit to Baseball Savant's measured shoulder positions, 219 MLB pitchers, 2026) ----------------
# In Savant's data the shoulder is predictable from release height (height 0.19 ft, side 0.18 ft left over), and the
# shoulder-to-ball distance is almost constant (2.32 ft +/- 0.11, from submarine to over the top): the arm is a rigid
# rod. TrackMan's release side is measured from the middle of the rubber, so it also carries wherever the pitcher
# happens to stand on the rubber (a foot either way), which Savant's shoulder-relative numbers do not. So the angle is
# solved from all of it together: the shoulder sits near where Savant's pitchers put it for that release height, the
# hand is one arm length from it, and the release side may be off by a stance offset (sd 0.4 ft). Cross-validated on
# the 217 MLB pitchers with a release above 4.7 ft this is within about 6 degrees (RMS), and unlike a pure
# release-side formula it stays within about 7 when release side is off by half a foot (that one goes to 9+).
# Everything is scaled by (reference height / his height) first, because the angle is unchanged by scaling.
# Releases below about 4.4 ft (few MLB examples) keep the older height-fraction model, blended across 4.4-4.9 ft.
_REF_H = 6.25                                   # ft: roughly the average MLB pitcher
_FZ = (0.12229, -1.05693, 6.35941)              # shoulder height = FZ[0]*h^2 + FZ[1]*h + FZ[2]   (h = release height)
_FX = (0.00588, -0.40254, 2.21525)              # shoulder, toward the arm side of the rubber
_SD_Z, _SD_X, _D0, _SD_D, _SD_T = 0.189, 0.1767, 2.3168, 0.1087, 0.4


def _fused_angle(side, h):
    """side: arm-side release distance from the middle of the rubber, h: release height, both already scaled to the
    reference height. Damped Gauss-Newton on (shoulder x, shoulder z, stance offset t)."""
    mz = _FZ[0] * h * h + _FZ[1] * h + _FZ[2]
    mx = _FX[0] * h * h + _FX[1] * h + _FX[2]
    x, z, t, lam = mx, mz, 0.0, 1.0

    def cost(x, z, t):
        d = math.hypot(side - t - x, h - z)
        return ((x - mx) / _SD_X) ** 2 + ((z - mz) / _SD_Z) ** 2 + (t / _SD_T) ** 2 + ((d - _D0) / _SD_D) ** 2

    c = cost(x, z, t)
    for _ in range(40):
        dx_, dz_ = (side - t - x), (h - z)
        d = math.hypot(dx_, dz_) or 1e-9
        r = [(x - mx) / _SD_X, (z - mz) / _SD_Z, t / _SD_T, (d - _D0) / _SD_D]
        J = [[1 / _SD_X, 0, 0], [0, 1 / _SD_Z, 0], [0, 0, 1 / _SD_T], [-dx_ / d / _SD_D, -dz_ / d / _SD_D, -dx_ / d / _SD_D]]
        A = [[sum(J[k][i] * J[k][j] for k in range(4)) for j in range(3)] for i in range(3)]
        g = [sum(J[k][i] * r[k] for k in range(4)) for i in range(3)]
        for i in range(3):
            A[i][i] *= (1 + lam)
        # solve A step = -g (3x3, Cramer's rule)
        def det(m):
            return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                    + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
        D = det(A)
        if abs(D) < 1e-12:
            break
        step = []
        for i in range(3):
            M = [row[:] for row in A]
            for k in range(3):
                M[k][i] = -g[k]
            step.append(det(M) / D)
        nc = cost(x + step[0], z + step[1], t + step[2])
        if nc < c:
            x, z, t, c, lam = x + step[0], z + step[1], t + step[2], nc, max(lam * 0.4, 1e-6)
            if max(abs(v) for v in step) < 1e-5:
                break
        else:
            lam *= 4
            if lam > 1e8:
                break
    reach = side - t - x
    return math.degrees(math.atan2(h - z, reach if reach > 0.05 else 0.05))


def arm_slot_label(angle):
    if angle is None:
        return None
    if angle >= 70:
        return 'Over the Top'
    if angle >= 50:
        return 'High 3/4'
    if angle >= 35:
        return '3/4'
    if angle >= 20:
        return 'Low 3/4'
    if angle >= 5:
        return 'Sidearm'
    return 'Submarine'


def arm_slot_stats(release, height_in):
    """release: [{'type','h','s','ext'}] (feet, from the CSV); height_in: pitcher's standing
    height in inches. Returns None without both. Angles are computed per pitch, then averaged."""
    if not release or not height_in:
        return None
    H = height_in / 12.0
    mean_side = sum(r['s'] for r in release) / len(release)
    sgn = 1 if mean_side >= 0 else -1            # +1: arm-side release is on the positive RelSide
    per = []
    k = _REF_H / H
    for r in release:
        sf, of = _shoulder_fracs(r['h'] / H)
        sh_y, sh_x = sf * H, of * H
        reach = r['s'] * sgn - sh_x                 # horizontal distance shoulder -> hand (older model, used for low releases)
        a_old = math.degrees(math.atan2(r['h'] - sh_y, reach)) if reach > 0.05 else 90.0
        hs = r['h'] * k
        w = max(0.0, min(1.0, (hs - 4.4) / 0.5))    # 0 below 4.4 ft (older model), 1 above 4.9 ft (fitted to Savant)
        a = a_old if w <= 0 else (w * _fused_angle(r['s'] * sgn * k, hs) + (1 - w) * a_old)
        per.append(max(-80.0, min(100.0, a)))
    # A pitcher who throws from two slots: describe the one he uses most (angles within 20 deg of the median)
    med = sorted(per)[len(per) // 2]
    keep = [i for i, a in enumerate(per) if abs(a - med) <= 20.0]
    other_n = len(per) - len(keep)
    release = [release[i] for i in keep]
    angles = [per[i] for i in keep]
    sh_y, sh_x = _shoulder_fracs(sum(r['h'] for r in release) / len(release) / H)[0] * H, 0.0
    avg_h = sum(r['h'] for r in release) / len(release)
    avg_s = sum(abs(r['s']) for r in release) / len(release)
    exts = [r['ext'] for r in release if r.get('ext') is not None]
    ang = sum(angles) / len(angles)
    sd = (sum((a - ang) ** 2 for a in angles) / len(angles)) ** 0.5
    half = max(6.0, sd)                              # honest plus/minus: the model is good to about 6 degrees, more if his slot moves around
    return {'angle': ang, 'range': (max(-80.0, ang - half), min(90.0, ang + half)), 'limited': len(angles) < 15,
            'label': arm_slot_label(ang), 'rel_height': avg_h, 'rel_side': avg_s,
            'extension': (sum(exts) / len(exts)) if exts else None, 'n': len(angles),
            'sd': sd,
            'height_in': height_in, 'shoulder_y': sh_y, 'shoulder_x': sh_x, 'sgn': sgn, 'other_slot_n': other_n,
            'points': [{'type': r['type'], 'h': r['h'], 's': r['s']} for r in release]}


def build_running_metrics(sixty_yd_time):
    """60 Yard Dash time (seconds, hand- or laser-timed) -> both the raw time
    and a derived Sprint Speed in ft/s (60 yards = 180 ft, so ft/s = 180 /
    time), each with its own percentile. Kept separate from
    build_hitter_percentiles() -- this never feeds the main percentile board
    or the MLB-comp matching, only the dedicated Running panel."""
    sixty_yd_time = _num(sixty_yd_time)
    if sixty_yd_time is None or sixty_yd_time <= 0:
        return []
    sprint_speed = round(180 / sixty_yd_time, 1)
    rows = [
        {'label': '60 Yard Dash', 'value': sixty_yd_time,
         'pctl': bm.interpolate(sixty_yd_time, bm.HITTER['sixty_yd']), 'unit': 's'},
        {'label': 'Sprint Speed', 'value': sprint_speed,
         'pctl': bm.interpolate(sprint_speed, bm.HITTER['sprint_speed']), 'unit': ' ft/s'},
    ]
    return rows


# --- data-quality screen ------------------------------------------------------

def _fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def detect_anomalies(rows, pitcher_name):
    """Flags pitches under one pitcher's name that look like they belong to someone else
    (e.g. a mis-tagged batter/pitcher in the export). Returns a list of
    {'uid','pitch_no','type','velo','reasons'}; empty when everything is consistent.
    Checks: (1) release side is on the wrong side of the body for the listed handedness,
    (2) release point (side/height/extension) sits far from the pitcher's own median.
    Needs >= 8 pitches to judge; it only flags, the coach decides."""
    def _tok(n):
        return sorted(t for t in re.split(r'[^a-z]+', (n or '').lower()) if t)
    want = _tok(pitcher_name)
    mine = [r for r in rows if _tok(r.get('Pitcher')) == want]
    if len(mine) < 8:
        return []
    import statistics as st
    def col(k):
        return [x for x in (_fnum(r.get(k)) for r in mine) if x is not None]
    sides, hts, exts = col('RelSide'), col('RelHeight'), col('Extension')
    if len(sides) < 8:
        return []
    med_side, med_ht = st.median(sides), st.median(hts) if hts else None
    med_ext = st.median(exts) if exts else None
    flagged = []
    for r in mine:
        side, ht, ext = _fnum(r.get('RelSide')), _fnum(r.get('RelHeight')), _fnum(r.get('Extension'))
        reasons = []
        if side is not None and abs(side) > 1.0 and abs(med_side) > 1.0 and (side > 0) != (med_side > 0):
            reasons.append(f'released from the opposite side of the body ({side:+.1f} ft vs his usual {med_side:+.1f} ft) - looks like a different-handed pitcher')
        elif side is not None and abs(side - med_side) > 1.2:
            reasons.append(f'release side {side:+.1f} ft is far from his usual {med_side:+.1f} ft')
        if ht is not None and med_ht is not None and abs(ht - med_ht) > 1.0:
            reasons.append(f'release height {ht:.1f} ft vs usual {med_ht:.1f} ft')
        if ext is not None and med_ext is not None and abs(ext - med_ext) > 1.0:
            reasons.append(f'extension {ext:.1f} ft vs usual {med_ext:.1f} ft')
        if reasons:
            flagged.append({'uid': r.get('PitchUID') or r.get('PitchNo'), 'pitch_no': r.get('PitchNo'),
                            'type': r.get('TaggedPitchType') or '?', 'velo': _fnum(r.get('RelSpeed')),
                            'batter': r.get('Batter') or '', 'reasons': reasons})
    # a lone single-metric blip is usually just a rough pitch; require a clear signal
    return [f for f in flagged if len(f['reasons']) >= 2 or 'opposite side' in f['reasons'][0] or 'release side' in f['reasons'][0]]


# --- outing summary (Live AB / game sessions only) -----------------------------

_HIT_TAGS = {'PR_Single', 'PR_Double', 'PR_Triple', 'PR_HomeRun'}


def _tags(r):
    return set((r.get('CustomTags') or '').split('|'))


def _outcome(r):
    """Operator tags (PC_/HC_) are the source of truth; Trackman's automatic PitchCall
    disagrees on ~1 in 4 pitches, so it is only a fallback."""
    t = _tags(r)
    pcall = r.get('PitchCall')
    if pcall == 'HitByPitch':
        return 'hbp'
    pc = str(pcall or '').strip().lower().replace(' ', '').replace('_', '')
    if pc.startswith('foulball') or pc == 'foul' or 'HC_FOUL' in t:
        return 'foul'
    if 'PC_InPlay' in t or pc == 'inplay':
        return 'inplay'
    if 'PC_StSw' in t:
        return 'whiff'
    if 'PC_STRIKE' in t:
        return 'cs'
    if 'PC_BALL' in t:
        return 'ball'
    # exports with no operator tags: fall back on Trackman's own call, every variant it writes
    return {'ballcalled': 'ball', 'ballindirt': 'ball', 'ballintheDirt'.lower(): 'ball', 'intentionalball': 'ball', 'ball': 'ball',
            'strikecalled': 'cs', 'calledstrike': 'cs', 'strikeswinging': 'whiff', 'swingingstrike': 'whiff'}.get(pc, 'unk')


def _res(r):
    v = (r.get('PlayResult') or '').strip()
    return '' if v == 'Undefined' else v


def _kb(r):
    return (r.get('KorBB') or '').strip()


def _counting_one(rows):
    """Counting stats for the pitches of ONE session. A file with real results (Trackman PlayResult / KorBB) uses them; a file without them
    (a Live AB tagged by hand) infers hits from the tags and strikeouts and walks from the count."""
    outs_ = [_outcome(r) for r in rows]
    explicit = any(_res(r) or _kb(r) in ('Strikeout', 'Walk') for r in rows)
    hbp = sum(1 for o in outs_ if o == 'hbp')
    if explicit:
        c = {'hits': sum(1 for r in rows if _res(r) in ('Single', 'Double', 'Triple', 'HomeRun')),
             'walks': sum(1 for r in rows if _kb(r) == 'Walk'), 'ks': sum(1 for r in rows if _kb(r) == 'Strikeout'),
             'hr': sum(1 for r in rows if _res(r) == 'HomeRun'), 'xbh': sum(1 for r in rows if _res(r) in ('Double', 'Triple', 'HomeRun'))}
        # a batter faced is an at-bat that finished (the pitch that ends one carries the result), so a missing 0-0 pitch can't lose one
        c['bf'] = sum(1 for r in rows if _res(r) or _kb(r) in ('Strikeout', 'Walk') or r.get('PitchCall') == 'HitByPitch')
        outs = 0        # the pitch that ends an at-bat or a baserunner's out says how many outs it made (a double play is 2); a strikeout is 1
        for r in rows:
            oop = int(_fnum(r.get('OutsOnPlay')) or 0)
            outs += oop if oop else (1 if _kb(r) == 'Strikeout' else 0)
        c['outs'] = outs
    else:
        ks = sum(1 for r, o in zip(rows, outs_) if r.get('Strikes') == '2' and o in ('whiff', 'cs'))
        c = {'hits': sum(1 for r in rows if _tags(r) & _HIT_TAGS), 'ks': ks,
             'walks': sum(1 for r, o in zip(rows, outs_) if r.get('Balls') == '3' and o == 'ball'),
             'hr': sum(1 for r in rows if 'PR_HomeRun' in _tags(r)), 'xbh': sum(1 for r in rows if _tags(r) & {'PR_Double', 'PR_Triple', 'PR_HomeRun'}),
             'bf': sum(1 for r in rows if (r.get('Balls'), r.get('Strikes')) == ('0', '0')),
             'outs': sum(1 for r in rows if 'PR_Out' in _tags(r)) + ks}
    c['hbp'] = hbp
    c['scored'] = int(explicit or any(t.startswith('PR_') for r in rows for t in _tags(r)))       # nothing says how the at-bats ended, so innings can't be worked out
    return c


def _counting(rows):
    """Counting stats over any mix of sessions: each session is counted its own way (see _counting_one), then added up. Sessions are told apart by
    date, session type, opponent and game id, so a pitcher with a tagged scrimmage and a Trackman game gets both counted properly."""
    groups = {}
    for r in rows:
        groups.setdefault(((r.get('Date') or '')[:10], r.get('SessionType'), r.get('Opponent'), r.get('GameUID')), []).append(r)
    tot = {k: 0 for k in ('bf', 'hits', 'walks', 'ks', 'hr', 'xbh', 'hbp', 'outs', 'scored')}
    for g in groups.values():
        for k, v in _counting_one(g).items():
            tot[k] += v
    return tot


def outing_summary(rows):
    """Box-score style summary for one pitcher's rows. Inferred where the export has no
    explicit result: strikeouts/walks come from the count, outs from PR_Out tags + strikeouts,
    batters faced from 0-0 pitches. Returns None if there is nothing to summarise."""
    if not rows:
        return None
    n = len(rows)
    outs_ = [_outcome(r) for r in rows]
    swings = sum(1 for o in outs_ if o in ('whiff', 'foul', 'inplay'))
    whiffs = sum(1 for o in outs_ if o == 'whiff')
    strikes = sum(1 for o in outs_ if o not in ('ball', 'hbp', 'unk'))
    known = sum(1 for o in outs_ if o != 'unk')
    fp = [o for r, o in zip(rows, outs_) if (r.get('Balls'), r.get('Strikes')) == ('0', '0')]
    fps = sum(1 for o in fp if o not in ('ball', 'hbp', 'unk'))
    inzone = outside = chases = loc_n = 0
    for r, o in zip(rows, outs_):
        x, z = _fnum(r.get('PlateLocSide')), _fnum(r.get('PlateLocHeight'))
        if x is None or z is None:
            continue
        loc_n += 1
        if abs(x) <= 0.83 and 1.4 <= z <= 3.6:
            inzone += 1
        else:
            outside += 1
            if o in ('whiff', 'foul', 'inplay'):
                chases += 1
    cnt = _counting(rows)
    bf, hits, walks, ks, hr, xbh, hbp, outs = (cnt[k] for k in ('bf', 'hits', 'walks', 'ks', 'hr', 'xbh', 'hbp', 'outs'))
    has_runs = any(r.get('RunsScored') not in (None, '') for r in rows)
    runs = sum(int(_fnum(r.get('RunsScored')) or 0) for r in rows) if has_runs else None
    evs = [_fnum(r.get('ExitSpeed')) for r, o in zip(rows, outs_) if o == 'inplay']
    evs = [v for v in evs if v]
    fs = all((r.get('Source') or '') == 'fullswing' for r in rows)       # Full Swing: swings only -- no calls, counts or locations
    if fs:
        strikes = known = 0
    def pct(a, b):
        return f'{100 * a / b:.1f}%' if b else '-'
    return {
        'ip': '-' if fs or not cnt['scored'] else f'{outs // 3}.{outs % 3}', 'bf': '-' if fs else bf, 'pitches': n, 'hits': '-' if fs else hits, 'walks': '-' if fs else walks, 'hbp': '-' if fs else hbp,
        'ks': '-' if fs else ks, 'hr': '-' if fs else hr, 'xbh': '-' if fs else xbh, 'runs': '-' if runs is None or fs else runs,
        'max_ev': f'{max(evs):.1f}' if evs else '-', 'hard': sum(1 for v in evs if v >= 95),
        'strike_pct': pct(strikes, known), 'fps_pct': pct(fps, len(fp)), 'zone_pct': pct(inzone, loc_n),
        'whiff_pct': pct(whiffs, swings), 'chase_pct': pct(chases, outside),
        'avg_ev': f'{sum(evs) / len(evs):.1f}' if evs else '-',
        'detail': {'strikes': f'{strikes}/{known}', 'fps': f'{fps}/{len(fp)}', 'zone': f'{inzone}/{loc_n}',
                   'whiff': f'{whiffs}/{swings} swings', 'chase': f'{chases}/{outside}', 'ev': f'{len(evs)} balls in play'},
    }


def _pitcher_match(r, name):
    tok = lambda n: sorted(t for t in re.split(r'[^a-z]+', (n or '').lower()) if t)
    return tok(r.get('Pitcher')) == tok(name)
