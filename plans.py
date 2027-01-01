"""
Subscription plans, built so that nothing changes for current coaches.

Every program has a plan (default 'pilot' = full access). The checks below are wired into the app already,
but they only bite when enforcement is switched on (env DUGOUT_TRACER_ENFORCE_PLANS=on). Until then every
program gets every feature, whatever plan it is on, so pilots are never affected. Plans are set by the admin at
/admin/plans, stored in data/plans.json and committed to GitHub like the other settings.

Usage tracking (logins, uploads, views, downloads, stat customizing) is kept in data/usage.json to show which features
coaches actually use. It is pushed to GitHub at most once a day so it survives redeploys without causing commit spam.
"""
import datetime
import json
import os
import time

import github_sync
import settings
import store

PLANS_PATH = os.path.join(store.DATA_DIR, 'plans.json')
USAGE_PATH = os.path.join(store.DATA_DIR, 'usage.json')

# None = unlimited. history = how many recent outings feed the player profile.
# Features (Dec 2026 tiers): Clubhouse = your own program (profiles, development, data); Gameday adds the season (games = schedule, game
# recaps, umpire recap and Season Stats; scouting = dashboards of opponents from the Trackman files you upload; catching; gameday = the
# bullpen availability board); Front Office adds season_reports (every scheduled opponent from its published stats, the printable sheet)
# and advanced (WAR, WPA and the coach insights that flag a player's trends).
_ALL = {'download': True, 'custom_stats': True, 'roster_upload': True, 'hitting': True, 'games': True, 'scouting': True, 'catching': True,
        'gameday': True, 'season_reports': True, 'advanced': True}
_NONE = {k: False for k in _ALL}
_OPEN = {'max_players': None, 'max_coaches': None, 'max_assistants': None, 'history': 10}
PLANS = {
    'pilot':        {'label': 'Pilot (free trial)', **_OPEN, **_ALL},
    'clubhouse':    {'label': 'Clubhouse', **_OPEN, **_ALL, 'games': False, 'scouting': False, 'catching': False, 'gameday': False,
                     'season_reports': False, 'advanced': False},
    'gameday':      {'label': 'Gameday', **_OPEN, **_ALL, 'season_reports': False, 'advanced': False},
    'front_office': {'label': 'Front Office', **_OPEN, **_ALL},
    # Plans sold before the Dec 2026 tiers, kept so programs already on them keep working.
    'free':    {'label': 'Free (old)', 'max_players': 5, 'max_coaches': 1, 'max_assistants': 0, 'history': 3, **_NONE},
    'team':    {'label': 'Team (old)', 'max_players': None, 'max_coaches': 3, 'max_assistants': 1, 'history': 10, **_NONE,
                'download': True, 'custom_stats': True, 'hitting': True},
    'program': {'label': 'Program (old)', 'max_players': None, 'max_coaches': 10, 'max_assistants': 5, 'history': 10, **_ALL},
    'pro':     {'label': 'Dugout Tracer Pro (old)', **_OPEN, **_ALL},
}
TIERS = ('clubhouse', 'gameday', 'front_office')       # what the site sells, lowest first
DEFAULT_PLAN = 'pilot'
FEATURE_NAMES = {'download': 'Download-to-send outing reports', 'custom_stats': 'Customizable player stats',
                 'roster_upload': 'Team roster upload', 'hitting': 'Hitting profiles and team hitting dashboard',
                 'games': 'Schedule, game recaps, Season Stats and umpire tracking', 'scouting': 'Opponent scouting from your Trackman files',
                 'catching': 'Catching reports', 'gameday': 'Bullpen availability', 'season_reports': 'Season reports on every opponent',
                 'advanced': 'Advanced stats and trend insights', 'max_players': 'More players', 'max_coaches': 'More coach logins'}


def enforcing():
    return settings.on('ENFORCE_PLANS')


def _load(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _save(path, data, repo_path=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = json.dumps(data, indent=1, sort_keys=True)
    github_sync.atomic_write(path, text)
    if repo_path:
        github_sync.put_file(repo_path, text.encode('utf-8'))


def all_plans():
    return _load(PLANS_PATH)


def plan_info(program):
    """{'plan': key, 'trial_ends': 'YYYY-MM-DD' or '', 'note': str} (defaults to the pilot plan)."""
    e = all_plans().get(program or '') or {}
    key = e.get('plan') if e.get('plan') in PLANS else DEFAULT_PLAN
    return {'plan': key, 'trial_ends': e.get('trial_ends') or '', 'note': e.get('note') or ''}


def set_plan(program, plan, trial_ends='', note=''):
    if plan not in PLANS:
        return 'Unknown plan.'
    d = all_plans()
    # Everything else on the entry (flags, payments, the pilot-school bookkeeping) stays as it was.
    d[program] = {**{k: v for k, v in (d.get(program) or {}).items() if k not in ('plan', 'trial_ends', 'note')},
                  'plan': plan, 'trial_ends': (trial_ends or '').strip(), 'note': (note or '').strip()[:200]}
    _save(PLANS_PATH, d, 'data/plans.json')
    return None


# --- payments (Dec 2026) ------------------------------------------------------
# Programs pay outside the app (Squarespace checkout, an invoice or a check), and the admin records each payment here with Mark paid.
# A payment moves the program onto the plan it paid for, for a year from the payment date.

PRICES = {'clubhouse': 1295, 'gameday': 1995, 'front_office': 2495}        # per year; keep in step with marketing.PRICES
METHODS = {'card': 'Card (Squarespace)', 'invoice': 'Invoice / bank transfer', 'check': 'Check', 'other': 'Other'}


def price_for(program, plan):
    """The year's price for a program, with the Founder School discount for pilot schools."""
    base = PRICES.get(plan, 0)
    return int(base * (100 - FOUNDER_DISCOUNT) / 100 + 0.5) if flag(program, 'pilot_school') else base


def payments(program):
    return list((all_plans().get(program) or {}).get('payments') or [])


def last_payment(program):
    """The latest payment, with 'days_left' until its year runs out (negative once it has), or None."""
    p = payments(program)
    if not p:
        return None
    p = dict(p[-1])
    try:
        p['days_left'] = (datetime.date.fromisoformat(p['through']) - datetime.date.today()).days
        p['date_s'] = datetime.date.fromisoformat(p['date']).strftime('%b %-d, %Y')
        p['through_s'] = datetime.date.fromisoformat(p['through']).strftime('%b %-d, %Y')
    except (KeyError, ValueError):
        p['days_left'] = None
        p['date_s'], p['through_s'] = p.get('date', ''), p.get('through', '')
    return p


def mark_paid(program, plan, amount, method, paid_on, by=''):
    """Records a payment and puts the program on that plan for a year. -> error message or None."""
    if plan not in TIERS:
        return 'Pick the plan they paid for.'
    try:
        amount = round(float(str(amount).replace('$', '').replace(',', '').strip()), 2)
    except ValueError:
        return 'Enter the amount paid.'
    if amount <= 0:
        return 'Enter the amount paid.'
    try:
        day = datetime.date.fromisoformat(paid_on) if paid_on else datetime.date.today()
    except ValueError:
        return 'The payment date is not a date.'
    try:
        through = day.replace(year=day.year + 1) - datetime.timedelta(days=1)
    except ValueError:                                            # Feb 29
        through = day + datetime.timedelta(days=364)
    d = all_plans()
    e = dict(d.get(program) or {})
    prev = {'plan': e.get('plan') or DEFAULT_PLAN, 'trial_ends': e.get('trial_ends') or '', 'note': e.get('note') or '',
            'flag_trial': bool(e.get('flag_trial'))}
    e.setdefault('payments', []).append({'date': day.isoformat(), 'through': through.isoformat(), 'plan': plan, 'amount': amount,
                                         'method': method if method in METHODS else 'other', 'by': by, 'prev': prev})
    e.update(plan=plan, trial_ends='', note=f"Paid through {through.strftime('%b %-d, %Y')}")
    e['flag_trial'] = False                                     # a paid program is never paused as a used-up trial
    d[program] = e
    _save(PLANS_PATH, d, 'data/plans.json')
    return None


def undo_payment(program):
    """Takes back the latest payment (for a mistake) and returns the program to the plan it was on before. -> error or None."""
    d = all_plans()
    e = dict(d.get(program) or {})
    if not e.get('payments'):
        return 'No payment to undo.'
    p = e['payments'].pop()
    e.update(p.get('prev') or {'plan': DEFAULT_PLAN, 'trial_ends': '', 'note': ''})
    if not e['payments']:
        e.pop('payments')
    d[program] = e
    _save(PLANS_PATH, d, 'data/plans.json')
    return None


def effective_plan(program):
    """The plan whose limits apply right now. An expired pilot falls back to 'free' (only when enforcing)."""
    info = plan_info(program)
    if info['plan'] == 'pilot' and info['trial_ends']:
        try:
            if datetime.date.fromisoformat(info['trial_ends']) < datetime.date.today():
                return 'free'
        except ValueError:
            pass
    return info['plan']


def limit(program, feature):
    """Value of a plan limit/feature for a program; everything is unrestricted unless enforcement is on."""
    if not enforcing() or not program:
        return PLANS['pilot'][feature]
    return PLANS[effective_plan(program)][feature]


def allowed(program, feature):
    return bool(limit(program, feature))


def can_add_players(program, new_count):
    """-> (ok, message). Counts the program's current players."""
    cap = limit(program, 'max_players')
    if cap is None:
        return True, ''
    have = sum(1 for p in store.list_players().values() if p.get('program') == program)
    if have + new_count > cap:
        return False, f'Your plan includes up to {cap} players ({have} on the roster, {new_count} new in this file).'
    return True, ''


def can_add_coach(program):
    """Head-coach logins for a program (assistants are counted separately, see can_add_assistant)."""
    cap = limit(program, 'max_coaches')
    if cap is None:
        return True, ''
    have = sum(1 for c in store.list_coaches().values() if c.get('program') == program and c.get('role') != 'assistant')
    return (have < cap), f'Your plan includes up to {cap} coach login{"s" if cap != 1 else ""}.'


def assistant_cap(program):
    """How many assistant coaches the plan allows; None means no limit."""
    cap = limit(program, 'max_assistants')
    return None if cap is None else cap


def assistant_count(program):
    return sum(1 for c in store.list_coaches().values() if c.get('program') == program and c.get('role') == 'assistant')


def can_add_assistant(program):
    """-> (ok, message). Assistant coaches are the head coach's helpers: none on the lowest plan, one on the middle, five on the top."""
    cap = assistant_cap(program)
    if cap is None:
        return True, ''
    if cap <= 0:
        return False, 'Your plan includes the head coach login only. Contact the Dugout Tracer admin to add assistant coaches.'
    if assistant_count(program) >= cap:
        return False, f'Your plan includes up to {cap} assistant coach{"es" if cap != 1 else ""}, and all are in use. Remove one to add another.'
    return True, ''


def trial_note(program):
    """Short line for the coach's Account page, e.g. 'Pilot (free trial), full access until Mar 31, 2027'."""
    info = plan_info(program)
    label = PLANS[info['plan']]['label']
    paid = last_payment(program)
    if paid and paid.get('plan') == info['plan'] and paid.get('days_left') is not None:
        through = datetime.date.fromisoformat(paid['through']).strftime('%b %-d, %Y')
        return f"{label}, paid through {through}" if paid['days_left'] >= 0 else f"{label}, renewal due (paid through {through})"
    if info['plan'] == 'pilot' and info['trial_ends']:
        try:
            d = datetime.date.fromisoformat(info['trial_ends'])
            if flag(program, 'pilot_school'):
                return f"Pilot school, full access through {d.strftime('%b %-d, %Y')}"
            return f"{label}, full access until {d.strftime('%b %-d, %Y')}"
        except ValueError:
            pass
    return label


# --- usage tracking ---------------------------------------------------------

_last_push = [0.0]
MAX_EVENTS = 6000


def track(event, user, program=None, **meta):
    """Records one usage event. Never raises: tracking must not be able to break a page."""
    try:
        d = _load(USAGE_PATH) or {}
        ev = d.setdefault('events', [])
        now = int(time.time())
        ev.append({'t': now, 'u': user, 'p': program or '', 'e': event, **meta})
        del ev[:-MAX_EVENTS]
        # The time of the last GitHub push lives in the file itself, so a restart or redeploy can't make it push again right away
        # (each push is a commit, each commit redeploys the site, and each redeploy used to trigger the next push).
        push = github_sync.enabled() and now - int(d.get('pushed') or 0) > 86400
        if push:
            d['pushed'] = now
        os.makedirs(os.path.dirname(USAGE_PATH), exist_ok=True)
        text = json.dumps(d, separators=(',', ':'))
        github_sync.atomic_write(USAGE_PATH, text)
        if push:                                                  # at most one commit a day; the tag asks Render not to redeploy for it
            github_sync.put_file('data/usage.json', text.encode('utf-8'), message='Update data/usage.json [skip render]')
    except Exception as exc:
        print(f'WARNING: usage not tracked: {exc}')


def summary(days=30):
    """Per program: coaches, players, last login, and event counts over the last N days."""
    ev = (_load(USAGE_PATH) or {}).get('events', [])
    cutoff = time.time() - days * 86400
    players = store.list_players()
    coaches = store.list_coaches()
    progs = {}
    def row(p):
        return progs.setdefault(p, {'program': p, 'label': store.program_label(p), 'coaches': 0, 'assistants': 0, 'players': 0, 'last_login': 0,
                                    'logins': 0, 'uploads': 0, 'views': 0, 'downloads': 0, 'customized': 0, 'active_users': set()})
    for p, _l in store.list_programs():
        row(p)
    for k in all_plans():
        if k not in store.DEMO_PROGRAMS:
            row(k)
    for c in coaches.values():
        if c.get('program'):
            r_ = row(c['program'])
            r_['assistants' if c.get('role') == 'assistant' else 'coaches'] += 1
    for pl in players.values():
        if pl.get('program') and pl['program'] not in store.DEMO_PROGRAMS:
            row(pl['program'])['players'] += 1
    for x in ev:
        if not x.get('p') or x['p'] not in progs:
            continue
        r = progs[x['p']]
        if x['e'] == 'login':
            r['last_login'] = max(r['last_login'], x['t'])
        if x['t'] < cutoff:
            continue
        r['active_users'].add(x['u'])
        key = {'login': 'logins', 'upload': 'uploads', 'view': 'views', 'download': 'downloads', 'customize': 'customized'}.get(x['e'])
        if key:
            r[key] += 1
    out = []
    for r in progs.values():
        r['active'] = len(r.pop('active_users'))
        r['last_login_s'] = time.strftime('%b %-d', time.localtime(r['last_login'])) if r['last_login'] else 'never'
        r['plan'] = plan_info(r['program'])
        r['paid'] = last_payment(r['program'])
        r['prices'] = {k: price_for(r['program'], k) for k in TIERS}
        r['pilot_school'] = flag(r['program'], 'pilot_school')
        r['demo'] = r['program'] in store.DEMO_PROGRAMS
        out.append(r)
    return sorted(out, key=lambda r: r['label'].lower())


def events(program=None, days=30, users=None, limit=200):
    """Recent usage events, newest first, optionally limited to one program or a set of usernames."""
    ev = (_load(USAGE_PATH) or {}).get('events', [])
    cutoff = time.time() - days * 86400
    out = [x for x in ev if x.get('t', 0) >= cutoff and (not program or x.get('p') == program) and (users is None or x.get('u') in users)]
    out.sort(key=lambda x: -x.get('t', 0))
    return out[:limit]


def flags():
    """Things worth a look: failed-login bursts, heavy downloading, and logins nobody has used in 60 days."""
    now = time.time()
    ev = (_load(USAGE_PATH) or {}).get('events', [])
    fails, dls, last = {}, {}, {}
    for x in ev:
        u = x.get('u')
        if x['e'] == 'login':
            last[u] = max(last.get(u, 0), x['t'])
        if now - x['t'] <= 86400:
            if x['e'] == 'login_fail':
                fails[u] = fails.get(u, 0) + 1
            elif x['e'] == 'download':
                dls[u] = dls.get(u, 0) + 1
    out = []
    for u, n in fails.items():
        if n >= 5:
            out.append({'kind': 'Failed logins', 'user': u, 'detail': f'{n} wrong passwords in the last 24 hours'})
    for u, n in dls.items():
        if n >= 15:
            out.append({'kind': 'Heavy downloading', 'user': u, 'detail': f'{n} downloads in the last 24 hours'})
    for u, c in store.list_coaches().items():
        if c.get('active') is False:
            continue
        seen = last.get(u, 0)
        if (now - seen > 60 * 86400) if seen else (now - _created_ts(c) > 60 * 86400):
            out.append({'kind': 'Inactive login', 'user': u, 'detail': 'no login in 60+ days' if seen else 'has never logged in'})
    return out


def _created_ts(c):
    try:
        return datetime.datetime.fromisoformat(c.get('created', '')).timestamp()
    except ValueError:
        return time.time()


def flag(program, name):
    return bool((all_plans().get(program) or {}).get('flag_' + name))


def set_flag(program, name, on):
    d = all_plans()
    e = dict(d.get(program) or {'plan': plan_info(program)['plan'], 'trial_ends': '', 'note': ''})
    e['flag_' + name] = bool(on)
    d[program] = e
    _save(PLANS_PATH, d, 'data/plans.json')


TRIAL_DAYS = 14


def start_trial(program, label=None):
    """A self-signup program gets everything for TRIAL_DAYS days, then it pauses (this holds even while plan enforcement is off)."""
    end = (datetime.date.today() + datetime.timedelta(days=TRIAL_DAYS)).isoformat()
    set_plan(program, 'pilot', end, 'Self-signup trial')
    set_flag(program, 'trial', True)
    return end


# Pilot schools (owner, Dec 2026): hand-picked from the sign-ups that applied. Full access through the 2027 spring season, then the
# Founder School discount if they come on for fall 2027.
PILOT_SEASON_ENDS = '2027-06-30'
FOUNDER_DISCOUNT = 30          # percent off, from fall 2027


def is_pilot_school(program):
    return flag(program, 'pilot_school')


def make_pilot_school(program, on=True):
    """Makes a signed-up program a pilot school (full access through PILOT_SEASON_ENDS), or undoes it (back to its trial end)."""
    d = all_plans()
    e = dict(d.get(program) or {'plan': plan_info(program)['plan'], 'trial_ends': '', 'note': ''})
    if on:
        if not e.get('flag_pilot_school'):
            e['pilot_prev'] = {'plan': e.get('plan') or DEFAULT_PLAN, 'trial_ends': e.get('trial_ends') or '', 'note': e.get('note') or ''}
        e.setdefault('pilot_since', datetime.date.today().isoformat())
        e.update(plan='pilot', trial_ends=PILOT_SEASON_ENDS, flag_pilot_school=True,
                 note=f'Pilot school, 2027 season. Founder School discount: {FOUNDER_DISCOUNT}% off from fall 2027.')
    else:
        e.update(e.pop('pilot_prev', None) or {'plan': 'pilot', 'trial_ends': e.get('trial_ends') or '', 'note': 'Self-signup trial'})
        e['flag_pilot_school'] = False
    d[program] = e
    _save(PLANS_PATH, d, 'data/plans.json')


def set_site_hide(program, hide):
    """Keeps a pilot school off the public site's list of pilot schools (e.g. until it gives permission), or shows it again."""
    d = all_plans()
    e = dict(d.get(program) or {})
    e['site_hide'] = bool(hide)
    d[program] = e
    _save(PLANS_PATH, d, 'data/plans.json')


def trial_expired(program):
    """True for a self-signup trial whose days are used up and that the admin has not moved to a real plan."""
    if not program or not flag(program, 'trial'):
        return False
    info = plan_info(program)
    if info['plan'] != 'pilot' or not info['trial_ends']:
        return False
    try:
        return datetime.date.fromisoformat(info['trial_ends']) < datetime.date.today()
    except ValueError:
        return False


def trial_days_left(program):
    if not program or not flag(program, 'trial') or plan_info(program)['plan'] != 'pilot':
        return None
    try:
        return max(0, (datetime.date.fromisoformat(plan_info(program)['trial_ends']) - datetime.date.today()).days)
    except ValueError:
        return None
