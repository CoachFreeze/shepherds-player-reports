"""Setting up a new program from its official athletics site (the onramp).

When a new program's head coach signs up, or logs in for the first time, the app asks for the program's athletics website and its
level, then this module:

  1. reads the newest roster (number, position, class, height, weight, B/T, the address of each roster headshot) and the upcoming
     season's schedule, plus the opponent logos on it
  2. reads the last four springs' box scores, play-by-play and records (Season Stats tab)
  3. reads last season's stats and rosters of every opponent on the upcoming schedule (Scouting tab's season reports)
  4. notes when the upcoming schedule isn't posted yet, so the app asks the coach to upload it (Excel, CSV or PDF) or type
     it in; once a schedule is uploaded, step 3 runs again for the opponents on it

A program that was reading its athletics site before the onramp existed (Biola, Long Beach State) skips setup, but when its head
coach uploads a season schedule, scout() reads the opponents on it: their logos (from the program's own schedule page, under the
uploaded spellings too) and step 3. Request: data/onramp/scouting/requests/<program>.json; results: data/onramp/scouting/<program>.json.

Where it runs: reading four seasons of box scores takes 10-20 minutes, longer than a web request, and on Render every saved data
file redeploys the site. So the app writes a small request (data/onramp/requests/<program>.json) to GitHub, the "Set up a new
program" workflow (.github/workflows/onramp.yml) runs this module there and commits the results, and Render redeploys with them.
Without GitHub sync (running locally), the app runs it in a background thread instead.

Progress and results: data/onramp/<program>.json. Usage (from the repo root):
    python -m onramp --pending              # every request that hasn't been run yet (what the workflow runs)
    python -m onramp --program westmont     # run one program's stored request again (or its schedule scouting request)
    python -m onramp --recheck              # programs still without an upcoming schedule (the nightly scrape runs this)
    python -m onramp --schedules            # every set-up program's upcoming schedule, read again for postseason games (same)
"""
import argparse
import collections
import datetime
import json
import os
import re
import sys
import threading
import traceback

import store

DIR = os.path.join(store.BUILD_DIR, 'data', 'onramp')
REQ_DIR = os.path.join(DIR, 'requests')
SCOUT_DIR = os.path.join(DIR, 'scouting')       # schedule scouting for programs set up before the onramp (Biola, Long Beach State)
SCOUT_REQ_DIR = os.path.join(SCOUT_DIR, 'requests')
LEVELS = ('D1', 'D2', 'D3', 'NAIA', 'JUCO')
STAT_YEARS = 4                                  # springs of box scores read for the program itself
_RUNNING = {}                                   # program -> thread, for the local (no GitHub) mode
_LOCK = threading.Lock()


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def season_now(today=None):
    """The spring season a program is getting ready for: from August on, next spring; January through July, this one."""
    today = today or datetime.date.today()
    return today.year + 1 if today.month >= 8 else today.year


def _read(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(path, d):
    import github_sync
    github_sync.atomic_write(path, json.dumps(d, indent=1, ensure_ascii=False, sort_keys=True))


def request_of(program):
    return _read(os.path.join(REQ_DIR, f'{store.program_slug(program)}.json'))


def status_of(program):
    return _read(os.path.join(DIR, f'{store.program_slug(program)}.json'))


def _sources():
    import boxscores as bx
    return _read(bx.SOURCES_PATH) or {}


def is_set_up(program):
    """A program that was already reading its athletics site before the onramp existed (Biola, Long Beach State)."""
    import boxscores as bx
    bx.refresh_sources()
    return program in bx.PROGRAMS and not status_of(program) and not request_of(program)


def eligible(program):
    return bool(program) and program not in store.DEMO_PROGRAMS and program not in store.ADMIN_ONLY_PROGRAMS


def state(program):
    """What the setup page shows: {'phase': none|queued|running|done|failed, 'req', 'st', 'need_schedule', 'need_site', 'season',
    'schedule_games'}."""
    req, st = request_of(program), status_of(program)
    if not req:
        phase = 'none'
    elif not st or st.get('request') != req.get('requested'):
        phase = 'running' if program in _RUNNING and _RUNNING[program].is_alive() else 'queued'
    else:
        phase = st.get('state') or 'queued'
    season = (st or {}).get('season') or season_now()
    n = len(_season_games(program, season))
    return {'phase': phase, 'req': req or {}, 'st': st or {}, 'season': season, 'schedule_games': n,
            'need_schedule': phase in ('done', 'failed') and n == 0 and not (st or {}).get('need_site'),
            'need_site': bool((st or {}).get('need_site'))}


_LIVE = {}                                      # program -> (time read, progress file from the setup-progress branch)


def _live_remote(program):
    """This program's progress file from the setup-progress branch (read at most every 12 seconds), or None."""
    import time
    import github_sync
    hit = _LIVE.get(program)
    if hit and time.time() - hit[0] < 12:
        return hit[1]
    d = None
    if github_sync.GITHUB_TOKEN and github_sync.GITHUB_REPO:
        try:
            import requests
            r = requests.get(f'https://api.github.com/repos/{github_sync.GITHUB_REPO}/contents/progress/{store.program_slug(program)}.json',
                             params={'ref': PROGRESS_BRANCH}, timeout=6,
                             headers={'Authorization': f'Bearer {github_sync.GITHUB_TOKEN}', 'Accept': 'application/vnd.github.raw'})
            d = r.json() if r.status_code == 200 else None
        except Exception:
            d = None
    _LIVE[program] = (time.time(), d)
    return d


def _secs(a, b):
    try:
        f = lambda t: datetime.datetime.strptime(t, '%Y-%m-%dT%H:%M:%SZ')
        return max(0.0, (f(b) - f(a)).total_seconds())
    except (TypeError, ValueError):
        return 0.0


def progress_view(program, S=None, now=None):
    """The setup page's progress bar while a setup runs: {'pct', 'left', 'label', 'stage', 'live'}, or None when nothing runs.
    From the job's own progress when it is posted (counts of seasons and opponents read, timed with EST and the run's own pace),
    else from the time since the request, so the bar never sits still. It stops at 97% until the results are really in."""
    S = S or state(program)
    if S['phase'] not in ('queued', 'running'):
        return None
    now = now or _now()
    req = S['req'].get('requested') or now
    st = S['st'] if S['st'].get('request') == req else None
    live = (st or {}).get('progress') and st or None
    if not live:
        r = _live_remote(program)
        live = r if r and r.get('request') == req else None
    p = (live or {}).get('progress') or {}
    stage, done, total = p.get('stage'), p.get('done') or 0, p.get('total') or 0
    opps = p.get('opps') or (total if stage == 'opponents' else GUESS_OPPONENTS)
    seasons = STAT_YEARS
    plan = [('site', EST['site']), ('roster', EST['roster']), ('stats', seasons * EST['season']), ('opponents', opps * EST['opponent'])]
    whole = sum(v for _, v in plan)
    if not live:                                 # the job hasn't reported yet (starting up, or waiting for the nightly update to finish)
        el = _secs(req, now)
        if el < 300:                             # the first five minutes: a slow start, so a report arriving later never moves it back much
            pct, left = 1 + el / 300 * 5, whole + 60 - el / 5
        else:                                    # still nothing reported: go by the clock alone
            pct, left = min(90, 6 + (el - 300) / (whole + 60) * 100), max(whole + 60 - (el - 300), 120)
        return _keep(program, req, {'pct': max(2, round(pct)), 'left': _left(left), 'label': 'Getting started: reading your athletics site',
                                    'stage': 'site', 'live': False})
    if stage == 'done' or live.get('state') in ('done', 'failed'):
        return _keep(program, req, {'pct': 98, 'left': 'Almost done', 'label': 'Saving everything to your team pages', 'stage': 'done', 'live': True})
    order = [k for k, _ in plan]
    i = order.index(stage) if stage in order else 0
    before = sum(v for _, v in plan[:i])
    unit = {'stats': EST['season'], 'opponents': EST['opponent']}.get(stage, dict(plan)[order[i]])
    since = _secs(p.get('at'), now)
    inside = done * unit + min(since / unit, 0.9) * unit if stage in ('stats', 'opponents') else min(since / unit, 0.9) * unit
    inside = min(inside, dict(plan)[order[i]])
    did = before + inside
    run_el = _secs(live.get('started') or req, now)
    pace = min(max(run_el / did, 0.6), 2.0) if did >= 90 and run_el else 1.0
    left = (whole - did) * pace
    pct = min(97, did / whole * 100)
    if stage == 'stats':
        label = f"Reading your {p.get('year') or ''} season ({min(done + 1, seasons)} of {seasons}): box scores and play-by-play".replace('your  season', 'your past seasons')
    elif stage == 'opponents':
        label = f"Scouting your opponents ({min(done + 1, max(total, 1))} of {max(total, 1)})" + (f": {p['team']}" if p.get('team') and done else '')
    else:
        label = 'Reading your roster, schedule and opponent logos' if stage == 'roster' else 'Getting started: reading your athletics site'
    return _keep(program, req, {'pct': max(2, round(pct)), 'left': _left(left), 'label': label, 'stage': stage, 'live': True})


_SHOWN = {}                                     # (program, request) -> the highest percent shown, so the bar never moves back


def _keep(program, req, v):
    k = (program, req)
    v['pct'] = max(v['pct'], _SHOWN.get(k, 0))
    _SHOWN[k] = v['pct']
    return v


def _left(secs):
    m = round(secs / 60)
    return 'About a minute left' if m <= 1 else f'About {m} minutes left'


def attention_key(program):
    """What the setup page is waiting on the head coach for ('start', 'site', 'schedule:2027'), or '' when nothing. The login
    sends a head coach to the setup page once per key, so skipping it isn't asked again until something new is needed."""
    if not eligible(program) or is_set_up(program):
        return ''
    s = state(program)
    if s['phase'] == 'none':
        return 'start'
    if s['need_site']:
        return 'site'
    if s['need_schedule']:
        return f"schedule:{s['season']}"
    return ''


def _season_games(program, season):
    import schedule as sched
    return [g for g in sched.load(program) if g.get('date', '')[:4] == str(season) and int(g['date'][5:7]) <= 7]


def known_site(label):
    """A site we already read for a team with this name (an opponent another program plays), to prefill the setup form."""
    try:
        from scrapers import opponents
        k = opponents.team_for(label)
        return opponents.sites()[k]['site'] if k else ''
    except Exception:
        return ''


def clean_site(raw):
    """'athletics.biola.edu/sports/baseball' -> 'https://athletics.biola.edu'; '' when it isn't a web address."""
    s = (raw or '').strip()
    if not s:
        return ''
    if not re.match(r'^https?://', s, re.I):
        s = 'https://' + s
    m = re.match(r'^(https?)://([a-z0-9.-]+\.[a-z]{2,})(?::\d+)?(?:/|$)', s, re.I)
    return f'https://{m.group(2).lower()}' if m else ''


# ---------------------------------------------------------------------------------------------------------------------------- start
def request(program, label, site, level, by='', parts=('all',)):
    """Records a setup request and starts it: on GitHub when sync is configured, else in a background thread here.
    Returns 'github' or 'local'."""
    import github_sync
    req = {'program': program, 'label': label, 'site': site, 'level': level, 'sport': 'baseball', 'by': by, 'parts': list(parts),
           'requested': _now()}
    path = os.path.join(REQ_DIR, f'{store.program_slug(program)}.json')
    _write(path, req)
    if github_sync.GITHUB_TOKEN and github_sync.GITHUB_REPO:
        text = json.dumps(req, indent=1, ensure_ascii=False, sort_keys=True)
        github_sync.put_file(f'data/onramp/requests/{store.program_slug(program)}.json', text.encode('utf-8'),
                             message=f'Set up {label}: read its athletics site', force=True)
        return 'github'
    start_local(program)
    return 'local'


def start_local(program):
    with _LOCK:
        t = _RUNNING.get(program)
        if t and t.is_alive():
            return
        t = threading.Thread(target=_run_safe, args=(request_of(program),), daemon=True, name=f'onramp-{program}')
        _RUNNING[program] = t
        t.start()


def _run_safe(req):
    try:
        scout(req) if req.get('kind') == 'scout' else run(req)
    except Exception:
        traceback.print_exc()


# ----------------------------------------------------------------------------------------------------------------------- progress
# The setup page's progress bar. On GitHub the results only reach the app when the job commits them at the end, so while it runs
# the job also posts a small progress file to the setup-progress branch (Render deploys only from main, so these never redeploy),
# and the app reads it from there. Locally the progress is in the status file itself.
PROGRESS_BRANCH = 'setup-progress'
# Seconds each piece usually takes (Northwest Nazarene's setup, Dec 2026: 21 minutes for 4 seasons and 12 opponents).
EST = {'site': 25, 'roster': 35, 'season': 130, 'opponent': 58}
GUESS_OPPONENTS = 15                            # before the schedule is read
_POSTED = {}                                    # program -> time of the last post (one post every 20 seconds at most)


def _post_progress(d, force=False):
    """Posts this run's progress to the setup-progress branch (GitHub Actions only; best effort, never stops the setup)."""
    import time
    token, repo = os.environ.get('SETUP_PROGRESS_TOKEN'), os.environ.get('GITHUB_REPOSITORY')
    if not (token and repo):
        return
    now = time.time()
    if not force and now - _POSTED.get(d['program'], 0) < 20:
        return
    _POSTED[d['program']] = now
    try:
        import base64
        import requests
        h = {'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json'}
        base = f'https://api.github.com/repos/{repo}'
        if requests.get(f'{base}/git/ref/heads/{PROGRESS_BRANCH}', headers=h, timeout=10).status_code == 404:
            main = requests.get(f'{base}/git/ref/heads/main', headers=h, timeout=10).json()['object']['sha']
            requests.post(f'{base}/git/refs', headers=h, timeout=10, json={'ref': f'refs/heads/{PROGRESS_BRANCH}', 'sha': main})
        path = f"progress/{store.program_slug(d['program'])}.json"
        body = {k: d.get(k) for k in ('program', 'request', 'started', 'finished', 'state', 'progress')}
        body['steps'] = {k: {'ok': v.get('ok'), 'msg': v.get('msg', '')} for k, v in (d.get('steps') or {}).items()}
        g = requests.get(f'{base}/contents/{path}', headers=h, params={'ref': PROGRESS_BRANCH}, timeout=10)
        payload = {'message': f"Setup progress: {d['program']}", 'branch': PROGRESS_BRANCH,
                   'content': base64.b64encode(json.dumps(body, sort_keys=True).encode()).decode()}
        if g.status_code == 200:
            payload['sha'] = g.json()['sha']
        requests.put(f'{base}/contents/{path}', headers=h, timeout=10, json=payload)
    except Exception as e:
        print(f'  progress post: {e}', flush=True)


# ---------------------------------------------------------------------------------------------------------------------------- run
class _Status:
    def __init__(self, req, path=None):
        self.path = path or os.path.join(DIR, f"{store.program_slug(req['program'])}.json")
        old = _read(self.path) or {}
        self.d = {'program': req['program'], 'request': req['requested'], 'state': 'running', 'started': _now(), 'finished': None,
                  'season': season_now(), 'steps': dict(old.get('steps') or {}), 'log': [], 'need_site': False,
                  'where': 'github' if os.environ.get('GITHUB_ACTIONS') else 'local',
                  'progress': {'stage': 'site', 'done': 0, 'total': 0, 'at': _now()}}
        self.save(force=True)

    def progress(self, stage, done=0, total=0, **extra):
        """Where the run is: stage 'site', 'roster', 'stats' (done of total seasons), 'opponents' (done of total), 'done'."""
        p = self.d.setdefault('progress', {})
        changed = p.get('stage') != stage
        p.update(extra, stage=stage, done=done, total=total, at=_now())
        self.save(force=changed)

    def log(self, msg):
        print(msg, flush=True)
        self.d['log'] = (self.d['log'] + [msg])[-300:]

    def step(self, key, **v):
        self.d['steps'][key] = dict(v, at=_now())
        self.save()

    def save(self, force=False):
        _write(self.path, self.d)
        if 'progress' in self.d and self.d.get('request'):
            _post_progress(self.d, force)

    def finish(self, state='done'):
        self.d.update(state=state, finished=_now())
        self.d.setdefault('progress', {}).update(stage='done', at=_now())
        self.save(force=True)


def _final_site(site):
    """Follows redirects ('http://www.hpusharks.com ' -> 'https://hpusharks.com')."""
    from scrapers import sidearm
    try:
        r = sidearm._s().get(site.strip(), timeout=sidearm.TIMEOUT, allow_redirects=True)
        if r.status_code < 400:
            return clean_site(r.url) or clean_site(site)
    except Exception:
        pass
    return clean_site(site)


def _home_words(games):
    """Home-city words from the home games' locations ('La Mirada, CA / Eagles Diamond' -> 'la mirada')."""
    c = collections.Counter()
    for g in games:
        if g.get('at') == 'Home' and g.get('loc'):
            city = re.split(r'[,/]', g['loc'])[0].strip().lower()
            if 2 < len(city) < 40:
                c[city] += 1
    return [c.most_common(1)[0][0]] if c else []


def _home_from_boxes(program, site, sport, year, log):
    """The home city as the program's own box scores write it ('Site: Santa Barbara, Calif. (Russell Carr Field)'): read up to eight
    of last season's box scores and take the most common site of the games where the program batted last. [] when none could be read."""
    import boxscores as bx
    from scrapers import sidearm
    try:
        links = sidearm.season_links(site, sport, year)['links']
    except Exception:
        return []
    c = collections.Counter()
    for link in links[:8]:
        try:
            raw = sidearm.extract_page(sidearm.fetch(link if link.startswith('http') else site + link))
            g = bx.parse_game(raw, program)
        except Exception:
            continue
        notes = ' '.join(raw.get('notes') or [])
        m = re.search(r'Site\s*(.+?)(?:\s+VIEW|\s+Weather|\s+Notes|$)', notes) or re.search(r'Location:\s*(.+?)(?:Venue:|Umpires:|$)', notes)
        if g and g.get('us_home') and g.get('side') == 'name' and m:      # a guessed side can't say where home is
            city = re.split(r'[,(]', m.group(1))[0].strip().lower()
            city = re.sub(r'\s+(?:[a-z]{2}|calif\.?|ariz\.?|ore\.?|wash\.?|colo\.?|fla\.?|tex\.?)$', '', city).strip()
            if 2 < len(city) < 40:
                c[city] += 1
    if c:
        log(f'  home city from {sum(c.values())} home box scores: {c.most_common(3)}')
    return sorted(k for k, v in c.items() if v >= 2)                    # every spelling seen twice (one-offs may be neutral sites)


_GENERIC = re.compile(r'\b(university|college|of|the|state university|athletics)\b', re.I)


def _names(label, school, opp_names):
    """Words that pick this program out on its box scores (a team label contains one of them), never one an opponent's name also
    contains."""
    cands = set()
    for n in (label, school):
        n = re.sub(r'\s+', ' ', (n or '').lower()).strip()
        if n:
            cands.add(n)
            short = re.sub(r'\s+', ' ', _GENERIC.sub(' ', n)).strip()
            if short:
                cands.add(short)
    opp_low = [o.lower() for o in opp_names]
    return sorted(c for c in cands if len(c) >= 4 and not any(c in o for o in opp_low))


def _register(program, cfg):
    import boxscores as bx
    d = _sources()
    d[program] = {k: cfg[k] for k in ('label', 'site', 'sport', 'level', 'names', 'home')}
    with open(bx.SOURCES_PATH, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
        f.write('\n')
    bx.refresh_sources()


def _save_schedule(program, season, games, site, S):
    """Saves the site's schedule unless the coach already uploaded one for this season (theirs wins)."""
    import schedule as sched
    try:
        old, _ = sched._raw(program)
    except Exception:
        old = None
    if old and isinstance(old, dict) and str(old.get('season')) == str(season) and not str(old.get('source', '')).startswith('athletics site'):
        S.log(f'  schedule: kept the {season} schedule the coach uploaded ({len(old.get("games") or [])} games)')
        return False
    keep = ('date', 'time', 'at', 'opp', 'loc', 'tournament', 'opp_site')
    sched.save_upload(program, [{k: g.get(k, '') for k in keep} for g in games], f'athletics site ({site})')
    return True


def run(req, log=None):
    """The whole setup for one request. Every step is best effort: a step that fails is recorded and the next one still runs."""
    import boxscores as bx
    import schedule as sched
    from scrapers import opponents, sidearm
    from scrapers import run as box
    program, parts = req['program'], set(req.get('parts') or ['all'])
    S = _Status(req)
    season = S.d['season']
    sport = req.get('sport') or 'baseball'
    label = req.get('label') or store.program_label(program)
    S.log(f"Setting up {label} ({req.get('site')}), {season} season")

    # 0. the site: it must have a baseball roster page we can read
    site = _final_site(req.get('site') or '')
    try:
        school = sidearm.site_school(site, sport) if site else ''
        players_probe = sidearm.roster_page(site, sport, None) if site else (None, [])
    except Exception as e:
        school, players_probe = '', (None, [])
        S.log(f'  site: {e}')
    if not site or not (players_probe[1] or school):
        S.d['need_site'] = True
        S.step('site', ok=False, msg=f"Couldn't read a baseball roster at {req.get('site') or 'that address'}. Check the address of "
                                     "your athletics site (the one with /sports/baseball/roster).")
        S.finish('failed')
        return S.d
    S.step('site', ok=True, site=site, school=school)
    S.progress('roster')

    # 1. schedule (upcoming season) and roster, plus logos
    site_games, last_games = [], []
    try:
        site_games = sidearm.schedule_games(site, sport, season)
    except Exception as e:
        S.log(f'  {season} schedule: not available ({e})')
    try:
        last_games = sidearm.schedule_games(site, sport, season - 1)
    except Exception as e:
        S.log(f'  {season - 1} schedule: not available ({e})')
    raw_site, raw_last = [dict(g) for g in site_games], [dict(g) for g in last_games]     # names still carry '#4' ranks
    for g in site_games + last_games:                       # 'Cedarville (Ohio)' -> 'Cedarville', as an uploaded schedule spells it
        if not g.get('tournament'):
            g['opp'] = sched._clean_opp(g['opp'])[:60] or g['opp']
    spring = [g for g in site_games if g['date'][:4] == str(season) and int(g['date'][5:7]) <= 7]
    opp_names = {g['opp'] for g in site_games + last_games if not g.get('tournament')}
    prev = (_sources().get(program) or {})
    cfg = {'label': label, 'site': site, 'sport': sport, 'level': req.get('level') or prev.get('level') or 'D2',
           'names': _names(label, school, opp_names) or [label.lower()],
           'home': _home_words(site_games + last_games) or prev.get('home') or [label.lower()]}
    _register(program, cfg)
    if 'all' in parts:
        box_home = _home_from_boxes(program, site, sport, season - 1, S.log)
        if box_home:
            cfg['home'] = sorted(set(box_home) | set(cfg['home']))
            _register(program, cfg)
    cfg = dict(cfg, names=tuple(cfg['names']), home=tuple(cfg['home']))
    S.log(f"  box-score names {list(cfg['names'])}, home {list(cfg['home'])}, level {cfg['level']}")
    sched_msg = ''
    if 'all' in parts:
        if spring:
            saved = _save_schedule(program, season, site_games, site, S)
            sched_msg = f'{len(spring)} spring games read from your site' if saved else 'kept the schedule you uploaded'
        else:
            sched_msg = f'your site has no {season} schedule posted yet'
        S.step('schedule', ok=bool(_season_games(program, season)), msg=sched_msg, games=len(_season_games(program, season)))
        os.makedirs(os.path.join(bx.BOX_DIR, program), exist_ok=True)
        rseason, players = players_probe
        if players:
            hit, miss = bx.update_roster(program, rseason or season, players)
            photos = sum(1 for p in players if p.get('photo'))
            S.step('roster', ok=True, season=rseason, players=len(players), photos=photos,
                   msg=f'{rseason or season} roster: {len(players)} players, {photos} with a photo on your site')
        else:
            S.step('roster', ok=False, season=rseason, players=0, msg='your roster page has no players listed yet')
        try:                                    # the coming season's opponents; past seasons' come with their box scores below
            box.update_logos(program, cfg, season, log=S.log)
        except Exception as e:
            S.log(f'  {season} logos: {e}')
        try:                                    # opponents' ranks as the schedule prints them ('#4 Point Loma'), this season and last
            import ranks
            ranks.save(program, season, raw_site)
            ranks.save(program, season - 1, raw_last)
        except Exception as e:
            S.log(f'  ranks: {e}')

        # 2. the last four springs: box scores, play-by-play, records, and each season's roster
        years, rows = list(range(season - STAT_YEARS, season)), []
        n_opp = len({g['opp'] for g in spring if not g.get('tournament')}) or GUESS_OPPONENTS
        S.progress('stats', 0, len(years), year=years[0], opps=n_opp)
        for y in years:
            try:
                n = box.update_box(program, cfg, y, log=S.log)
                box.update_roster(program, cfg, y, log=S.log)
                if y < season - 1:
                    box.update_ranks(program, cfg, y, log=S.log)
                try:                            # after the box scores, so the logos learn the box scores' spellings too
                    box.update_logos(program, cfg, y, log=S.log)
                except Exception as e:
                    S.log(f'  {y} logos: {e}')
                st = bx.stored_season_raw(program, y) or {}
                rows.append({'year': y, 'games': len(st.get('games') or []), 'record': st.get('record'), 'new': n})
            except Exception as e:
                S.log(f'  {y}: FAILED ({e})')
                rows.append({'year': y, 'games': 0, 'record': None, 'error': str(e)[:160]})
            S.step('stats', ok=any(r['games'] for r in rows), years=rows,
                   msg=', '.join(f"{r['year']}: {r['games']} games" for r in rows))
            S.progress('stats', len(rows), len(years), year=y + 1, opps=n_opp)

    # 3. opponents on the upcoming schedule: last season's stats and their rosters
    site_of = {}
    for g in last_games + site_games + sched.load(program):
        if g.get('opp_site') and not g.get('tournament'):
            site_of.setdefault(opponents.norm(g['opp']), g['opp_site'])
    scout_opponents(_season_games(program, season), site_of, site, season, sport, S)
    S.finish('done')
    S.log('Done.')
    return S.d


def scout_opponents(games, site_of, own_site, season, sport, S, also=None):
    """Last season's stats and the roster of every opponent on these games (the Scouting tab's season reports). site_of maps
    opponents.norm(name) to the opponent's athletics site (from the program's schedule page); also maps a scheduled name to the
    name the program's site uses for that team, kept as another spelling. Records the 'opponents' step on S."""
    from scrapers import opponents, sidearm
    found, missing, seen = [], [], set()
    also = also or {}
    n_all = len({opponents.norm(g.get('opp') or '') for g in games if not g.get('tournament')})
    S.progress('opponents', 0, n_all)
    for g in games:
        name = g.get('opp') or ''
        if g.get('tournament') and not g.get('opp_site') and sidearm._EVENT.search(name):
            continue
        if opponents.team_for(name) in seen or opponents.norm(name) in seen:
            continue
        seen.add(opponents.norm(name))
        key, why = find_opponent(name, site_of.get(opponents.norm(name)), own_site, sport, S.log)
        if not key:
            if why:
                missing.append(dict(why, name=name))
            continue
        if also.get(name) and opponents.norm(also[name]) != opponents.norm(name):
            _add_name(key, also[name])
        seen.add(key)
        cfg_o = opponents.sites()[key]
        path = os.path.join(opponents.OUT_DIR, key + '.json')
        fresh = (_read(path) or {}).get('updated', '') >= (datetime.date.today() - datetime.timedelta(days=3)).isoformat()
        if not fresh:
            S.log(f"  opponent {cfg_o['label']} ({cfg_o['site']})")
            try:
                opponents.update(key, cfg_o, [season - 2, season - 1], log=S.log)
            except Exception as e:
                S.log(f'    FAILED: {e}')
        d = _read(path) or {}
        if d.get('seasons'):
            found.append({'team': key, 'name': cfg_o['label']})
        else:
            missing.append({'name': name, 'site': cfg_o['site'], 'why': 'no stats posted on their site'})
        S.step('opponents', ok=bool(found), found=found, missing=missing,
               msg=f'{len(found)} of {len(found) + len(missing)} opponents with stats')
        S.progress('opponents', min(len(found) + len(missing), max(n_all, 1)), max(n_all, len(found) + len(missing)), team=cfg_o['label'])
    if not games:
        S.step('opponents', ok=False, found=[], missing=[], msg='waiting for your schedule')
    return found, missing


def find_opponent(name, raw_site, own_site, sport='baseball', log=print):
    """The data/opponent_sites.json key for a scheduled opponent, adding the team when it's new. raw_site is the link to the
    opponent's athletics site from the program's schedule page. -> (key, None), or (None, {'site', 'why'}) when it can't be
    scouted, or (None, None) for the program itself."""
    from scrapers import opponents, sidearm
    key = opponents.team_for(name)
    if key:
        return key, None
    osite = _final_site(raw_site) if raw_site else ''
    if not osite:
        return None, {'why': 'no link to their site on your schedule'}
    if osite == own_site:
        return None, None
    sites = opponents.sites()
    key = next((k for k, v in sites.items() if clean_site(v['site']) == osite), None)
    if key:
        _add_name(key, name)
        return key, None
    try:
        oschool = sidearm.site_school(osite, sport)
    except Exception as e:
        oschool = ''
        log(f'  {name}: {osite} has no baseball roster page we can read ({e})')
    if not oschool:
        return None, {'site': osite, 'why': "their site isn't one we can read yet"}
    key = store.slugify(name)[:40]
    while key in sites and clean_site(sites[key]['site']) != osite:
        key += '_'
    import benchmark
    conf, level = benchmark.conference_of(name, oschool)            # from the conference pages we read, when it is on one
    _add_opponent(key, {'label': name, 'site': osite, 'conf': conf, 'level': level, 'names': sorted({name, oschool})})
    log(f'  new opponent: {name} ({osite})')
    return key, None


def _opp_sites_raw():
    from scrapers import opponents
    return _read(opponents.SITES_PATH) or {}


def _save_opp_sites(d):
    from scrapers import opponents
    with open(opponents.SITES_PATH, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
        f.write('\n')


def _add_opponent(key, cfg):
    d = _opp_sites_raw()
    d[key] = cfg
    _save_opp_sites(d)


def _add_name(key, name):
    d = _opp_sites_raw()
    if key in d and name not in d[key].get('names', []):
        d[key].setdefault('names', []).append(name)
        _save_opp_sites(d)


# ------------------------------------------------------------------- keeping a set-up program's schedule current (postseason games)
_KEEP = ('date', 'time', 'at', 'opp', 'loc', 'tournament', 'opp_site')
_TBD = re.compile(r'^(?:vs\.?\s+|at\s+)?(?:tba|tbd|opponent tba|tbd opponent|to be (?:announced|determined))$', re.I)


def is_placeholder(g):
    """A game whose opponent isn't known yet: 'NCAA Division II Regionals', 'PacWest Tournament', 'TBA'."""
    from scrapers import sidearm
    opp = (g.get('opp') or '').strip()
    return not opp or bool(_TBD.match(opp) or sidearm._EVENT.search(opp))


def merge_postseason(old, site):
    """A schedule the coach uploaded or edited, updated from the site's: the coach's games all stay, real games the site lists after
    the coach's last real game are added (conference tournament and NCAA games, once the opponents are known), and a placeholder
    ('NCAA Regionals') goes once a real game is added whose date is nearer to it than to any other placeholder (within two weeks).
    -> (games, added, dropped)."""
    import schedule as sched
    real = [g for g in old if not is_placeholder(g)]
    last = max((g['date'] for g in real), default='')
    added = [g for g in site if not is_placeholder(g) and g['date'] > last
             and not any(o['date'] == g['date'] and sched._same_opp(o['opp'], g['opp']) for o in old)]
    holders = [g for g in old if is_placeholder(g)]
    day = datetime.date.fromisoformat
    dropped = []
    for g in added:                                     # each new game fills the placeholder nearest its date (within two weeks)
        near = min(holders, key=lambda h: abs((day(h['date']) - day(g['date'])).days), default=None)
        if near is not None and abs((day(near['date']) - day(g['date'])).days) <= 14 and not any(near is d for d in dropped):
            dropped.append(near)
    games = [g for g in old if not any(g is d for d in dropped)] + added
    return sorted(games, key=lambda g: g['date']), added, dropped


def refresh_schedule(program, cfg, log=print):
    """Reads the program's upcoming schedule from its athletics site again and saves what changed. A schedule read from the site
    is replaced by the site's (times and places get filled in as they're announced); one the coach uploaded or edited keeps
    every game and only gains the postseason games the site adds (see merge_postseason). New opponents are added to
    data/opponent_sites.json, so the scouting step reads them. -> names of the opponents added."""
    import schedule as sched
    from scrapers import sidearm
    season, site, sport = season_now(), cfg['site'], cfg.get('sport') or 'baseball'
    try:
        old, _ = sched._raw(program)
    except Exception:
        old = None
    old = old if isinstance(old, dict) else None
    old_games = [g for g in (old or {}).get('games') or [] if isinstance(g, dict) and g.get('date')]
    if not old_games:                                   # no schedule on file (Long Beach State): setup or the coach adds one first
        log('  no schedule on file: skipped')
        return []
    games = sidearm.schedule_games(site, sport, season)
    try:
        import ranks
        ranks.save(program, season, games)                  # before the names are cleaned: '#4 Point Loma' carries the rank
    except Exception as e:
        log(f'  {season} ranks: not saved ({e})')
    for g in games:
        if not g.get('tournament'):
            g['opp'] = sched._clean_opp(g['opp'])[:60] or g['opp']
    if not any(g['date'][:4] == str(season) and int(g['date'][5:7]) <= 7 for g in games):
        log(f'  {season} schedule: not posted yet')
        return []
    rows = [{k: g.get(k, '') for k in _KEEP} for g in games]
    from_site = bool(old) and str(old.get('source', '')).startswith('athletics site') and not old.get('edited')
    if not old or str(old.get('season')) != str(season) or from_site:
        new, added = rows, [g for g in rows if not any(o['date'] == g['date'] and sched._same_opp(o['opp'], g['opp']) for o in old_games)]
        sig = lambda gs: sorted(tuple(str(g.get(k, '')) for k in _KEEP) for g in gs)       # noqa: E731
        if old_games and sig(new) == sig(old_games):
            log(f'  {season} schedule: no changes')
            return []
        sched.save_upload(program, new, f'athletics site ({site})')
        log(f'  {season} schedule: {len(new)} games from the site' + (f', {len(added)} new' if old_games else ''))
    else:
        new, added, dropped = merge_postseason(old_games, rows)
        if not added:
            log(f'  {season} schedule: kept the uploaded one, no new postseason games on the site')
            return []
        old['games'], old['updated'] = new, datetime.date.today().isoformat()
        sched._write(program, old)
        log(f"  {season} schedule: added {len(added)} game(s) from the site"
            + (f", replacing {', '.join(sorted({d['opp'] for d in dropped}))}" if dropped else ''))
    site_of = {g['opp']: g.get('opp_site') for g in rows}
    names = []
    for name in sorted({g['opp'] for g in added if not is_placeholder(g)}):
        key, why = find_opponent(name, site_of.get(name), clean_site(site), sport, log)
        if key:
            names.append(name)
        elif why:
            log(f"  {name}: can't scout ({why['why']})")
    return names


def refresh_all(programs=None, log=print):
    """Every program reading its athletics site (data/sources.json), except ones still waiting on setup's own recheck."""
    import boxscores as bx
    bx.refresh_sources()
    waiting = {r['program'] for r in waiting_for_schedule()}
    ok = True
    for program, cfg in bx.PROGRAMS.items():
        if (programs and program not in programs) or program in waiting or not cfg.get('site'):
            continue
        log(f"{cfg.get('label', program)} ({cfg['site']})")
        try:
            refresh_schedule(program, cfg, log)
        except Exception as e:
            ok = False
            log(f'  schedule: FAILED ({e})')
    return ok


# ------------------------------------------------- a new schedule for a program set up before the onramp (Biola, Long Beach State)
def scout_request_of(program):
    return _read(os.path.join(SCOUT_REQ_DIR, f'{store.program_slug(program)}.json'))


def scout_status_of(program):
    return _read(os.path.join(SCOUT_DIR, f'{store.program_slug(program)}.json'))


def scout_request(program, by=''):
    """After the head coach of an already set-up program uploads a season schedule: read its opponents' logos, stats and rosters.
    Runs where the onramp runs (GitHub when sync is configured, else a background thread). Returns 'github' or 'local'."""
    import github_sync
    req = {'program': program, 'kind': 'scout', 'by': by, 'requested': _now()}
    _write(os.path.join(SCOUT_REQ_DIR, f'{store.program_slug(program)}.json'), req)
    if github_sync.GITHUB_TOKEN and github_sync.GITHUB_REPO:
        text = json.dumps(req, indent=1, ensure_ascii=False, sort_keys=True)
        github_sync.put_file(f'data/onramp/scouting/requests/{store.program_slug(program)}.json', text.encode('utf-8'),
                             message=f'Scout the opponents on {store.program_label(program)}\'s schedule', force=True)
        return 'github'
    with _LOCK:
        t = _RUNNING.get('scout:' + program)
        if not (t and t.is_alive()):
            t = threading.Thread(target=_run_safe, args=(req,), daemon=True, name=f'scout-{program}')
            _RUNNING['scout:' + program] = t
            t.start()
    return 'local'


def _same_game(g, site_games):
    """The game on the program's own schedule page played on the same date as an uploaded one, or None when it isn't clear."""
    from scrapers import opponents
    c = [x for x in site_games if x.get('date') == g.get('date') and not x.get('tournament')]
    if len({opponents.norm(x['opp']) for x in c}) == 1:
        return c[0]
    n = opponents.norm(g.get('opp'))
    c = [x for x in c if n and (n in opponents.norm(x['opp']) or opponents.norm(x['opp']) in n)]
    return c[0] if len(c) == 1 else None


def _alias_logos(also, log):
    """Teaches the logo library the uploaded schedule's spelling of a team ('Stanford') when it knows the site's ('Stanford
    University')."""
    import pipeline
    idx_path = os.path.join(pipeline.APP_DIR, 'assets', 'schools', 'lib', 'index.json')
    idx = _read(idx_path) or {}
    added = 0
    for name, site_name in also.items():
        a, b = pipeline._lib_norm(name), pipeline._lib_norm(site_name)
        if a and b in idx and a not in idx:
            idx[a] = idx[b]
            added += 1
    if added:
        with open(idx_path, 'w') as f:
            json.dump(idx, f, indent=0, sort_keys=True)
        log(f'  logos: {added} more spelling(s) from your schedule')
    pipeline._LIB = None


def scout(req, log=None):
    """The opponents on an already set-up program's season schedule: logos (from the program's own schedule page), then each
    opponent's last-season stats and roster. Leaves the program's own settings (data/sources.json) as they are."""
    import pipeline
    import schedule as sched
    from scrapers import opponents, sidearm
    from scrapers import run as box
    program = req['program']
    S = _Status(req, path=os.path.join(SCOUT_DIR, f'{store.program_slug(program)}.json'))
    cfg = _sources().get(program) or {}
    site, sport, season = cfg.get('site') or '', cfg.get('sport') or 'baseball', S.d['season']
    games = _season_games(program, season)
    S.log(f"Scouting {cfg.get('label') or program}'s {season} schedule: {len(games)} spring games ({site or 'no site on file'})")
    if not site or not games:
        S.step('opponents', ok=False, found=[], missing=[], msg='waiting for your schedule' if site else 'no athletics site on file')
        S.finish('failed' if not site else 'done')
        return S.d
    site_games, last_games = [], []
    for y, out in ((season, site_games), (season - 1, last_games)):
        try:
            out.extend(sidearm.schedule_games(site, sport, y))
        except Exception as e:
            S.log(f'  {y} schedule on your site: not available ({e})')
    raw = {id(g): g['opp'] for g in site_games}
    for g in site_games + last_games:
        if not g.get('tournament'):
            g['opp'] = sched._clean_opp(g['opp'])[:60] or g['opp']
    site_of, also = {}, {}
    for g in last_games + site_games:
        if g.get('opp_site') and not g.get('tournament'):
            site_of.setdefault(opponents.norm(g['opp']), g['opp_site'])
    for g in games:
        x = _same_game(g, site_games)
        if x:
            also.setdefault(g['opp'], raw.get(id(x)) or x['opp'])
            if x.get('opp_site'):
                site_of.setdefault(opponents.norm(g['opp']), x['opp_site'])

    # logos: every opponent on the program's own schedule page, under the uploaded schedule's spellings too
    bcfg = dict(cfg, names=tuple(cfg.get('names') or ()), home=tuple(cfg.get('home') or ()))
    for y in (season, season - 1):
        try:
            box.update_logos(program, bcfg, y, log=S.log)
        except Exception as e:
            S.log(f'  {y} logos: {e}')
    _alias_logos(also, S.log)
    names = sorted({g['opp'] for g in games if not g.get('tournament')})
    no_logo = [n for n in names if not pipeline.school_badge_file(n, None)]
    S.step('logos', ok=not no_logo, teams=len(names), missing=no_logo,
           msg=f'{len(names) - len(no_logo)} of {len(names)} opponents with a logo')

    # stats and rosters
    scout_opponents(games, site_of, site, season, sport, S, also)
    S.finish('done')
    S.log('Done.')
    return S.d


# ---------------------------------------------------------------------------------------------------------------------------- CLI
def pending():
    """Requests (setup and schedule scouting) that have no finished status for them yet."""
    out = []
    for d, status in ((REQ_DIR, status_of), (SCOUT_REQ_DIR, scout_status_of)):
        for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            req = _read(os.path.join(d, fn)) if fn.endswith('.json') else None
            if not req or not req.get('program'):
                continue
            st = status(req['program']) or {}
            if st.get('request') != req.get('requested') or st.get('state') == 'running':
                out.append(req)
    return out


def waiting_for_schedule():
    """Requests of programs set up through the onramp whose upcoming schedule still isn't on file: the nightly scrape checks
    their sites again (box scores already stored aren't read twice, so this is quick)."""
    out = []
    for fn in sorted(os.listdir(REQ_DIR)) if os.path.isdir(REQ_DIR) else []:
        req = _read(os.path.join(REQ_DIR, fn)) if fn.endswith('.json') else None
        if req and req.get('program') and req.get('site') and not (status_of(req['program']) or {}).get('need_site') \
                and not _season_games(req['program'], season_now()):
            out.append(dict(req, parts=['all']))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--pending', action='store_true', help='run every request that has not been run yet')
    ap.add_argument('--program', action='append', help="run this program's stored request again (repeatable)")
    ap.add_argument('--recheck', action='store_true', help='programs still without an upcoming schedule: read their sites again')
    ap.add_argument('--schedules', action='store_true', help="every set-up program: read its upcoming schedule again (postseason games)")
    a = ap.parse_args(argv)
    if a.schedules:
        return 0 if refresh_all(a.program) else 1
    reqs = pending() if a.pending else waiting_for_schedule() if a.recheck else [r for r in (request_of(p) or scout_request_of(p) for p in a.program or []) if r]
    if not reqs:
        print('Nothing to set up.')
        return 0
    ok = True
    for r in reqs:
        try:
            d = scout(r) if r.get('kind') == 'scout' else run(r)
            ok = ok and d.get('state') == 'done'
        except Exception as e:
            ok = False
            print(f"{r['program']}: FAILED: {e}")
            traceback.print_exc(limit=3)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.exit(main())
