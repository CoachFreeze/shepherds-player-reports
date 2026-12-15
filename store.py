"""
All persisted app state, kept as plain JSON files under data/ -- consistent
with how this project has always stored config (bio_config.json,
comps_cache.json) and plenty for a tool used by a handful of coaches and a
few dozen players. Swap for a real database later if the roster/coach count
ever grows enough to need it; nothing calling into this module would need to
change.
"""
import datetime
import json
import os
import re
from werkzeug.security import generate_password_hash, check_password_hash

import github_sync
import settings

BUILD_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DATA_DIR = os.path.join(BUILD_DIR, 'data')
# Persistent disk: set DUGOUT_TRACER_DATA_DIR (e.g. /var/data) on a paid Render instance with a disk attached.
# Unset = original behaviour (data lives in the repo folder and is backed up through GitHub only).
DATA_DIR = settings.get('DATA_DIR') or REPO_DATA_DIR
# Read from the deployed code, never from the disk: the scheduled jobs write these, and they reach the app with each deploy.
BUILD_OWNED = {'boxscores', 'opponents', 'ranks', 'conferences', 'conferences.json', 'prior', 'prior_sites.json', 'draft', 'onramp', 'sources.json', 'opponent_sites.json', 'backups', 'mlb_arsenals_2026.csv',
               'mlb_arsenals_history.csv', 'mlb_id_cache.json', 'mlb_reference.json', 'location_run_values.json', 'pitch_videos.json'}
SYNC_STATE = '.repo_sync.json'


def _sha(path):
    import hashlib
    h = hashlib.sha1()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _repo_files():
    out = {}
    for root, dirs, files in os.walk(REPO_DATA_DIR):
        rel_root = os.path.relpath(root, REPO_DATA_DIR)
        top = rel_root.split(os.sep)[0]
        if top in BUILD_OWNED:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if not d.startswith('.') and (rel_root != '.' or d not in BUILD_OWNED)]
        for fn in files:
            if fn.startswith('.') or (rel_root == '.' and fn in BUILD_OWNED):
                continue
            rel = os.path.normpath(os.path.join(rel_root, fn))
            out[rel] = os.path.join(root, fn)
    return out


def sync_data_dir(log=print):
    """With a persistent disk (DUGOUT_TRACER_DATA_DIR), brings the repo's data onto it at every start, without ever overwriting a save.
    For each file the disk remembers the last version both sides agreed on (data/.repo_sync.json on the disk):
      - missing on the disk -> copied (the first boot copies everything)
      - changed in the repo, unchanged on the disk -> the repo's version (a scheduled job's update, e.g. postseason games, or a data
        fix in a commit)
      - changed on the disk -> the disk's version is kept (the coach's save; with GitHub backup on, the repo usually has it too)
      - removed from the repo, unchanged on the disk -> removed
    Returns {'copied', 'updated', 'kept', 'removed'} counts, or None without a disk."""
    if DATA_DIR == REPO_DATA_DIR:
        return None
    import json as _json
    import shutil
    os.makedirs(DATA_DIR, exist_ok=True)
    state_path = os.path.join(DATA_DIR, SYNC_STATE)
    try:
        with open(state_path, encoding='utf-8') as f:
            base = _json.load(f)
    except (OSError, ValueError):
        base = {}
    n = {'copied': 0, 'updated': 0, 'kept': 0, 'removed': 0}
    repo = _repo_files()
    new_base = {}

    def put(src, dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + '.sync-tmp'
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)

    for rel, src in sorted(repo.items()):
        dst = os.path.join(DATA_DIR, rel)
        rh = _sha(src)
        b = base.get(rel)
        if not os.path.exists(dst):
            if b is not None and b == rh:           # removed on the disk since (the app deleted it): stays removed
                new_base[rel] = rh
                continue
            put(src, dst)
            n['copied'] += 1
            new_base[rel] = rh
            continue
        dh = _sha(dst)
        if dh == rh:
            new_base[rel] = rh
        elif b is not None and dh == b:             # only the repo changed
            put(src, dst)
            n['updated'] += 1
            new_base[rel] = rh
        else:                                       # the disk changed (or first sight of both): the disk wins
            if b is not None and rh != b:
                log(f'data sync: {rel} changed on both the disk and in the repo; kept the disk\'s version')
            n['kept'] += 1
            new_base[rel] = rh
    for rel, b in base.items():                     # gone from the repo
        if rel in repo:
            continue
        dst = os.path.join(DATA_DIR, rel)
        if os.path.exists(dst) and _sha(dst) == b:
            os.remove(dst)
            n['removed'] += 1
    tmp = state_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        _json.dump(new_base, f, sort_keys=True)
    os.replace(tmp, state_path)
    log('data sync: ' + ', '.join(f'{v} {k}' for k, v in n.items()))
    return n


try:
    sync_data_dir()
except Exception as _e:                             # never stop the app from starting; the disk keeps what it has
    print(f'data sync FAILED: {_e}', flush=True)
COACHES_PATH = os.path.join(DATA_DIR, 'coaches.json')
PLAYERS_PATH = os.path.join(DATA_DIR, 'players.json')


def slugify(name):
    return re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')


def _load(path, default):
    if not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    github_sync.atomic_write(path, json.dumps(data, indent=2, sort_keys=True))


# --- Programs ---------------------------------------------------------------
PUBLIC_PROGRAMS = set()                  # nothing is public: every program is private to its own coaches (and admins)
DEMO_PROGRAMS = {'demo_university'}      # bundled sample program (demo/ folder): visible to admins only, never written to data/
SCOUTING_ONLY_PROGRAMS = {'ucla'}        # opponents we only scout: kept off the All Teams board (their scouting reports and rosters are unaffected)
ADMIN_ONLY_PROGRAMS = {'shepherds'}      # Shepherds reports: only admins can see or be assigned to them
TEAMS_PATH = os.path.join(DATA_DIR, 'teams.json')      # teams an admin added by hand, before they have any players or coaches
_KNOWN_LABELS = {'shepherds': 'Shepherds', 'long_beach_state': 'Long Beach State', 'demo_university': 'Demo University (sample)'}


def program_slug(label):
    return re.sub(r'[^a-z0-9]+', '_', (label or '').lower()).strip('_')


def list_teams():
    """{slug: label} for the teams added by hand from the All Teams page."""
    d = _load(TEAMS_PATH, {})
    return d if isinstance(d, dict) else {}


def add_team(label):
    """Registers an empty team. Returns (slug, error); error is a plain-language reason it wasn't added."""
    label = re.sub(r'\s+', ' ', (label or '').strip())[:60]
    slug = program_slug(label)
    if not slug:
        return None, 'Enter a team name.'
    if slug in {s for s, _ in list_programs()} or slug in _KNOWN_LABELS or slug in list_teams():
        return slug, f'{program_label(slug)} already exists.'
    teams = list_teams()
    teams[slug] = label
    _save(TEAMS_PATH, teams)
    try:
        with open(TEAMS_PATH, 'rb') as f:
            github_sync.put_file('data/teams.json', f.read())
    except Exception as exc:
        print(f'WARNING: could not push teams.json: {exc}')
    return slug, None


def program_label(slug):
    for c in _load(COACHES_PATH, {}).values():
        if c.get('program') == slug and c.get('program_label'):
            return c['program_label']
    return list_teams().get(slug) or _KNOWN_LABELS.get(slug) or (slug or '').replace('_', ' ').title()


def list_programs():
    """Private programs known to the app: [(slug, label)]."""
    slugs = {p.get('program') for p in list_players().values() if p.get('program')} | {c.get('program') for c in list_coaches().values() if c.get('program')} | set(list_teams())
    try:
        import boxscores                          # programs with season box scores loaded (data/boxscores/<program>/)
        slugs |= set(boxscores.programs())
    except Exception:
        pass
    return sorted(((x, program_label(x)) for x in slugs if x and x not in ADMIN_ONLY_PROGRAMS and x not in DEMO_PROGRAMS), key=lambda t: t[1])


# --- Coaches ----------------------------------------------------------------

def list_coaches():
    return _load(COACHES_PATH, {})


def _push_coaches(drop=()):
    """Saves coaches.json to GitHub. Every save there redeploys the site, and a fresh deploy starts from what GitHub held when it was built,
    so two logins added a minute apart could have the first one wiped by the second (the new server never saw it). To stop that, any login
    GitHub already has that this copy is missing is put back first (`drop` = logins that were just deliberately removed)."""
    try:
        remote = github_sync.get_json('data/coaches.json')
        if isinstance(remote, dict):
            local = _load(COACHES_PATH, {})
            back = [u for u in remote if u not in local and u not in drop]
            if back:
                for u in back:
                    local[u] = remote[u]
                _save(COACHES_PATH, local)
                print(f'NOTE: restored {len(back)} login(s) that GitHub had but this copy had lost: {", ".join(back)}')
        with open(COACHES_PATH, 'rb') as f:
            github_sync.put_file('data/coaches.json', f.read())
    except Exception as exc:
        print(f'WARNING: could not push coaches.json: {exc}')


def add_coach(username, display_name, password, role='admin', program=None, push=False, program_label=None, demo_view=False):
    """role: 'admin' (everything) or 'program' (only the players of one program, e.g. long_beach_state)."""
    coaches = list_coaches()
    coaches[username] = {
        'display_name': display_name,
        'password_hash': generate_password_hash(password),
        'role': role,
    }
    if demo_view:
        coaches[username]['demo_view'] = True       # view-only login for the sample program (see app.staff_checks)
    if program:
        coaches[username]['program'] = program
        if program_label:
            coaches[username]['program_label'] = program_label
    _save(COACHES_PATH, coaches)
    if push:
        _push_coaches()


def delete_coach(username):
    coaches = list_coaches()
    if username in coaches:
        del coaches[username]
        _save(COACHES_PATH, coaches)
        _push_coaches(drop={username})


def resolve_username(typed):
    """What someone typed at login -> the stored login name. Names are lowercase; an older mixed-case one still matches whatever case is typed."""
    typed = (typed or '').strip()
    coaches = list_coaches()
    if typed in coaches:
        return typed
    low = typed.lower()
    return next((u for u in coaches if u.lower() == low), low)


def lowercase_usernames():
    """Renames any login that still has capital letters to all lowercase (and points assistants' / players' `head` at the new name).
    Skips a rename if the lowercase name is already taken. Returns {old: new}."""
    try:
        coaches = list_coaches()
        ren = {u: u.lower() for u in coaches if u != u.lower() and u.lower() not in coaches}
        if not ren:
            return {}
        out = {}
        for u, c in coaches.items():
            if c.get('head') in ren:
                c['head'] = ren[c['head']]
            out[ren.get(u, u)] = c
        _save(COACHES_PATH, out)
        _push_coaches(drop=set(ren))
        print(f'NOTE: usernames set to lowercase: {ren}')
        return ren
    except Exception as exc:
        print(f'WARNING: could not lowercase usernames: {exc}')
        return {}


def verify_coach(username, password):
    coaches = list_coaches()
    entry = coaches.get(username)
    if not entry:
        return False
    return check_password_hash(entry['password_hash'], password)


def coach_active(username):
    """False for a turned-off login, and for a player login whose season has ended."""
    c = list_coaches().get(username) or {}
    if c.get('active') is False:
        return False
    if c.get('role') == 'player' and c.get('expires'):
        try:
            if datetime.date.fromisoformat(c['expires']) < datetime.date.today():
                return False
        except ValueError:
            pass
    return True


def add_assistant(username, display_name, password, program, program_label, head, can_upload=True):
    """An assistant coach: sees and works in one program like its head coach, except for the things the head coach keeps
    (managing logins, appearance, deleting players or uploads). Must choose their own password at first login."""
    coaches = list_coaches()
    coaches[username] = {'display_name': display_name, 'password_hash': generate_password_hash(password), 'role': 'assistant',
                         'program': program, 'program_label': program_label, 'head': head, 'can_upload': bool(can_upload),
                         'active': True, 'must_change': True, 'created': datetime.date.today().isoformat()}
    _save(COACHES_PATH, coaches)
    _push_coaches()


def update_coach(username, **fields):
    coaches = list_coaches()
    if username not in coaches:
        return False
    coaches[username].update(fields)
    _save(COACHES_PATH, coaches)
    _push_coaches()
    return True


def reset_password(username, new):
    """Sets a temporary password; the person must choose their own at the next login."""
    coaches = list_coaches()
    if username not in coaches:
        return False
    coaches[username]['password_hash'] = generate_password_hash(new)
    coaches[username]['must_change'] = True
    _save(COACHES_PATH, coaches)
    _push_coaches()
    return True


def program_assistants(program):
    return {u: c for u, c in list_coaches().items() if c.get('program') == program and c.get('role') == 'assistant'}


def program_heads(program):
    return {u: c for u, c in list_coaches().items() if c.get('program') == program and c.get('role') != 'assistant'}


def coach_display_name(username):
    return list_coaches().get(username, {}).get('display_name', username)


# --- Players ------------------------------------------------------------
# players.json shape:
# {
#   "jackson_orr": {
#     "name": "Jackson Orr", "school": "La Mirada HS", "grad_year": 2032,
#     "roles": {"pitch": {"position": "LHP"}, "hit": {"position": "OF"}},
#     "comps": {
#       "pitch": [{"name": "...", "position": "...", "source": "auto|locked"}],
#       "hit":   [{"name": "...", "position": "...", "source": "auto|locked"}]
#     }
#   }
# }

OVERRIDES_PATH = os.path.join(DATA_DIR, 'bio_overrides.json')


def list_players():
    """players.json plus data/bio_overrides.json -- a small hand-editable file of extra bio
    fields (height_in, weight_lbs, ...) per player slug. Overrides only fill fields the
    player's own record doesn't already have, so an intake-form value always wins."""
    players = _load(PLAYERS_PATH, {})
    for slug, extra in _load(OVERRIDES_PATH, {}).items():
        if slug in players and isinstance(extra, dict):
            for k, v in extra.items():
                players[slug].setdefault(k, v)
    return players


def sync_to_github():
    """Best-effort: pushes the current data/players.json straight to GitHub
    (see github_sync.py). Called once at the end of each coach-facing
    action (a new upload, a comp override, a 60-time edit) rather than
    after every individual setter, so one action produces one commit
    instead of several. A no-op if GITHUB_TOKEN/GITHUB_REPO aren't set."""
    github_sync.sync_players_json(list_players())


DEMO_DIR = os.path.join(BUILD_DIR, 'demo')
DEMO_STATE_PATH = os.path.join(DATA_DIR, 'demo_state.json')     # per-demo-player choices (e.g. customized stats); not synced


def demo_players():
    """The bundled sample program: read-only, lives in the repo's demo/ folder, never mixed into players.json."""
    p = _load(os.path.join(DEMO_DIR, 'players.json'), {})
    st = _load(DEMO_STATE_PATH, {})
    return {k: {**v, **(st.get(k) or {})} for k, v in p.items()}


def is_demo(slug):
    return slug in _load(os.path.join(DEMO_DIR, 'players.json'), {})


def list_players_view():
    """list_players() plus the sample program, for read-only display to admins. Never save this dict."""
    return {**demo_players(), **list_players()}


def get_real_player(slug):
    """A saved player only (never the bundled sample program). Use this when checking whether a name is already taken."""
    return list_players().get(slug)


def get_player(slug):
    p = list_players().get(slug)
    return p if p is not None else demo_players().get(slug)


def upsert_player_bio(name, school, grad_year, position_pitch=None, position_hit=None, height_in=None, weight_lbs=None):
    players = list_players()
    slug = slugify(name)
    entry = players.get(slug, {'comps': {}})
    entry['name'] = name
    entry['school'] = school
    entry['grad_year'] = grad_year
    if height_in:                       # total inches; only overwritten when a new value is given
        entry['height_in'] = height_in
    if weight_lbs:
        entry['weight_lbs'] = weight_lbs
    roles = entry.setdefault('roles', {})
    if position_pitch:
        roles['pitch'] = {'position': position_pitch}
    if position_hit:
        roles['hit'] = {'position': position_hit}
    players[slug] = entry
    _save(PLAYERS_PATH, players)
    return slug


def set_last_xlsx(slug, xlsx_path):
    players = list_players()
    entry = players.setdefault(slug, {'comps': {}})
    entry['last_xlsx_path'] = xlsx_path
    players[slug] = entry
    _save(PLAYERS_PATH, players)


def set_program(slug, program):
    """Which roster group this player shows under on the dashboard --
    'shepherds' (Full Swing-based, Shepherds Baseball's own training
    program) or 'long_beach_state' (Trackman-only, no Full Swing data).
    A player without this set (every player added before this field existed)
    is treated as 'shepherds' by whatever reads it, since all of them are
    Full Swing-based."""
    players = list_players()
    entry = players.setdefault(slug, {'comps': {}})
    entry['program'] = program
    players[slug] = entry
    _save(PLAYERS_PATH, players)


def set_last_trackman(slug, csv_path):
    """Path to this player's most recently uploaded Trackman CSV (pitching
    only -- optional, alongside the Full Swing workbook). Same pattern as
    set_last_xlsx(): render_pitcher() reads real break/spin data from this
    file when present, and falls back to sample values when it's absent."""
    players = list_players()
    entry = players.setdefault(slug, {'comps': {}})
    entry['last_trackman_path'] = csv_path
    players[slug] = entry
    _save(PLAYERS_PATH, players)


def set_sixty_yd_time(slug, seconds):
    """60-yard dash time in seconds (hitters only). Stored on the player so
    it survives re-uploads/regenerations without needing to be re-entered
    every time -- pipeline.render_hitter() derives Sprint Speed (ft/s) and
    both percentiles from this on every render."""
    players = list_players()
    entry = players.setdefault(slug, {'comps': {}})
    entry['sixty_yd_time'] = seconds
    players[slug] = entry
    _save(PLAYERS_PATH, players)


def set_auto_comps(slug, role, auto_comps, n_slots):
    """Writes the engine's suggestions into every slot that isn't locked by a
    coach. Locked slots are left completely untouched."""
    players = list_players()
    entry = players.setdefault(slug, {'comps': {}})
    comps_for_role = entry.setdefault('comps', {}).setdefault(role, [])

    locked = [c for c in comps_for_role if c.get('source') == 'locked']
    locked_names = {c['name'] for c in locked}

    fresh_auto = [c for c in auto_comps if c['name'] not in locked_names][:max(0, n_slots - len(locked))]
    for c in fresh_auto:
        c['source'] = 'auto'

    # Keep locked slots in their original position where possible; fill the
    # rest with fresh auto picks.
    merged = locked + fresh_auto
    comps_for_role[:] = merged[:n_slots]

    players[slug] = entry
    _save(PLAYERS_PATH, players)
    return comps_for_role


def override_comp(slug, role, index, name, position=None):
    """A coach replaces (or adds) the comp at `index` with their own pick,
    locking that slot so future auto-runs leave it alone."""
    players = list_players()
    entry = players.setdefault(slug, {'comps': {}})
    comps_for_role = entry.setdefault('comps', {}).setdefault(role, [])
    while len(comps_for_role) <= index:
        comps_for_role.append({'name': None, 'position': None, 'source': 'auto'})
    comps_for_role[index] = {'name': name, 'position': position, 'source': 'locked'}
    players[slug] = entry
    _save(PLAYERS_PATH, players)


def unlock_comp(slug, role, index):
    """Coach reverts a slot back to algorithm control. It'll show the old
    pick until the next regeneration recomputes it."""
    players = list_players()
    entry = players.get(slug)
    if not entry:
        return
    comps_for_role = entry.get('comps', {}).get(role, [])
    if index < len(comps_for_role):
        comps_for_role[index]['source'] = 'auto'
    _save(PLAYERS_PATH, players)


# --- Delete / rename (coach-only, from the dashboard) -------------------------

REPORT_SUFFIXES = ('_pitching.html', '_hitting.html', '_trackman_mini.html')


def _report_files(slug):
    d = os.path.join(DATA_DIR, 'reports')
    return [(s, os.path.join(d, slug + s)) for s in REPORT_SUFFIXES if os.path.exists(os.path.join(d, slug + s))]


def legacy_shepherds_reports():
    """[(slug, suffix, path)] for the static report files (made before Shepherds used the live pages) of every Shepherds player."""
    out = []
    for slug, p in list_players().items():
        if p.get('program', 'shepherds') in ADMIN_ONLY_PROGRAMS:
            out += [(slug, suffix, path) for suffix, path in _report_files(slug)]
    return out


def delete_legacy_shepherds_reports():
    """Deletes those files locally and in the repo. Returns how many."""
    n = 0
    for slug, suffix, path in legacy_shepherds_reports():
        try:
            os.remove(path)
            github_sync.delete_file(f'data/reports/{slug}{suffix}')
            n += 1
        except Exception as exc:
            print(f'WARNING: could not delete {path}: {exc}')
    return n


def delete_player(slug):
    """Removes the player's record, bio override and report files (locally and, when
    GitHub sync is configured, in the repo). Returns False if the slug doesn't exist."""
    players = _load(PLAYERS_PATH, {})
    if slug not in players:
        return False
    del players[slug]
    _save(PLAYERS_PATH, players)
    ov = _load(OVERRIDES_PATH, {})
    if slug in ov:
        del ov[slug]
        _save(OVERRIDES_PATH, ov)
    for suffix, path in _report_files(slug):
        os.remove(path)
        github_sync.delete_file(f'data/reports/{slug}{suffix}')
    import outings, headshots
    outings.delete(slug)
    headshots.delete(slug)
    sync_to_github()
    return True


def rename_player(slug, new_name):
    """Fixes a misspelled name: re-keys the record under the new slug, renames the report
    files and swaps the old name for the new one inside them. Returns (new_slug, error)."""
    new_name = ' '.join(new_name.split())
    players = _load(PLAYERS_PATH, {})
    if slug not in players:
        return None, 'Player not found.'
    new_slug = slugify(new_name)
    if not new_slug:
        return None, 'Enter a name.'
    if new_slug != slug and new_slug in players:
        return None, f'A player named "{players[new_slug]["name"]}" already exists.'
    old_name = players[slug]['name']
    entry = players.pop(slug)
    entry['name'] = new_name
    players[new_slug] = entry
    _save(PLAYERS_PATH, players)
    ov = _load(OVERRIDES_PATH, {})
    if slug in ov and new_slug != slug:
        ov[new_slug] = ov.pop(slug)
        _save(OVERRIDES_PATH, ov)
    for suffix, path in _report_files(slug):
        with open(path, encoding='utf-8') as f:
            html = f.read()
        html = html.replace(old_name, new_name).replace(old_name.upper(), new_name.upper())
        new_path = os.path.join(DATA_DIR, 'reports', new_slug + suffix)
        with open(new_path, 'w', encoding='utf-8') as f:
            f.write(html)
        if new_slug != slug:
            os.remove(path)
            github_sync.delete_file(f'data/reports/{slug}{suffix}')
        github_sync.put_file(f'data/reports/{new_slug}{suffix}', html.encode('utf-8'))
    if new_slug != slug:
        import outings, headshots
        outings.move(slug, new_slug)
        headshots.move(slug, new_slug)
    sync_to_github()
    return new_slug, None


def update_profile(slug, name=None, school=None, grad_year=None, position=None, height_in=None, weight_lbs=None):
    """Edit Profile: overwrites the bio fields (blank clears height/weight/year), renames if the name changed.
    Returns (slug, error)."""
    players = _load(PLAYERS_PATH, {})
    if slug not in players:
        return None, 'Player not found.'
    e = players[slug]
    e['school'] = school or None
    e['grad_year'] = grad_year
    for k, v in (('height_in', height_in), ('weight_lbs', weight_lbs)):
        if v:
            e[k] = v
        else:
            e.pop(k, None)
    ov = _load(OVERRIDES_PATH, {})
    if slug in ov:                      # an override would otherwise refill a field the coach just cleared
        for k in ('height_in', 'weight_lbs'):
            ov[slug].pop(k, None)
        _save(OVERRIDES_PATH, ov)
    if position:
        e.setdefault('roles', {}).setdefault('pitch', {})['position'] = position
    _save(PLAYERS_PATH, players)
    new_slug = slug
    if name and ' '.join(name.split()) != e['name']:
        new_slug, err = rename_player(slug, name)
        if err:
            return slug, err
    else:
        sync_to_github()
    return new_slug, None


def apply_roster_bio(slug, rp):
    """Fills a player's bio from a roster row. Only empty fields are filled, so a coach's own edits are never overwritten.
    Caller syncs to GitHub once afterwards."""
    players = _load(PLAYERS_PATH, {})
    e = players.get(slug)
    if not e:
        return False
    for k in ('height_in', 'weight_lbs'):
        if not e.get(k) and rp.get(k):
            e[k] = rp[k]
    roles = e.setdefault('roles', {})
    tpos = next((t for t in rp.get('positions', []) if t in ('RHP', 'LHP')), None)
    hpos = next((t for t in rp.get('positions', []) if t not in ('RHP', 'LHP')), None)
    if tpos and not (roles.get('pitch') or {}).get('position'):
        roles.setdefault('pitch', {})['position'] = tpos
    if hpos and not (roles.get('hit') or {}).get('position'):
        roles.setdefault('hit', {})['position'] = {'UTL': 'INF', 'DH': 'INF'}.get(hpos, hpos)
    e['roster'] = {k: rp.get(k) for k in ('number', 'bats', 'throws', 'class_year', 'hometown', 'major', 'high_school', 'prev_school', 'pos_raw') if rp.get(k)}
    import scoutbio
    e['roster_ys'] = scoutbio.school_year()                      # class years roll forward from this school year
    players[slug] = e
    _save(PLAYERS_PATH, players)
    return True


def set_stat_ids(slug, ids):
    """Saves which stats a player's overview shows (ordered list of stat ids). Empty list resets to the default."""
    if is_demo(slug):
        st = _load(DEMO_STATE_PATH, {})
        if ids:
            st.setdefault(slug, {})['stat_ids'] = list(ids)
        else:
            st.pop(slug, None)
        _save(DEMO_STATE_PATH, st)
        return True
    players = _load(PLAYERS_PATH, {})
    if slug not in players:
        return False
    if ids:
        players[slug]['stat_ids'] = list(ids)
    else:
        players[slug].pop('stat_ids', None)
    _save(PLAYERS_PATH, players)
    sync_to_github()
    return True


def change_password(username, current, new):
    """Returns an error string, or None on success. Saved to coaches.json and committed to GitHub."""
    if not verify_coach(username, current):
        return 'Current password is incorrect.'
    if len(new) < 8:
        return 'New password must be at least 8 characters.'
    coaches = list_coaches()
    coaches[username]['password_hash'] = generate_password_hash(new)
    coaches[username].pop('must_change', None)
    _save(COACHES_PATH, coaches)
    _push_coaches()
    return None


def set_display_name(username, display_name):
    """Account settings: a coach changes the name shown in his profile menu."""
    display_name = ' '.join((display_name or '').split())
    if not display_name:
        return 'Name cannot be blank.'
    coaches = list_coaches()
    if username not in coaches:
        return 'Account not found.'
    coaches[username]['display_name'] = display_name[:60]
    _save(COACHES_PATH, coaches)
    _push_coaches()
    return None


def set_coach_flag(username, key, value=True):
    """Onboarding progress ('uploaded_first', 'toured') stored on the coach so it follows them across devices."""
    coaches = list_coaches()
    if username not in coaches or coaches[username].get(key) == value:
        return
    coaches[username][key] = value
    _save(COACHES_PATH, coaches)
    _push_coaches()


def needs_first_upload(username):
    """A program coach who has not uploaded yet and whose program has no players."""
    c = list_coaches().get(username) or {}
    if c.get('role', 'admin') != 'program' or c.get('uploaded_first') or c.get('demo_view'):
        return False
    return not any(p.get('program') == c.get('program') for p in list_players().values())



# --- Player logins (beta) ------------------------------------------------------
# A player gets a read-only login to see only his own profile. The head coach creates a one-time invite link; the player
# opens it and picks his own username and password. Only a hash of the link's token is stored.
INVITES_PATH = os.path.join(DATA_DIR, 'invites.json')
INVITE_DAYS = 7


def _hash_token(token):
    import hashlib
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def _save_invites(d):
    _save(INVITES_PATH, d)
    try:
        with open(INVITES_PATH, 'rb') as f:
            github_sync.put_file('data/invites.json', f.read())
    except Exception as exc:
        print(f'WARNING: could not push invites.json: {exc}')


def default_season_end():
    """Next June 30 (a player login stops working then unless the head coach extends it)."""
    t = datetime.date.today()
    y = t.year if t <= datetime.date(t.year, 6, 30) else t.year + 1
    return datetime.date(y, 6, 30).isoformat()


def create_invite(program, name, slug, hkey, head, season_end=None):
    import secrets
    token = secrets.token_urlsafe(18)
    d = _load(INVITES_PATH, {})
    now = datetime.date.today()
    for k in [k for k, v in d.items() if v.get('used') or v.get('invite_expires', '') < now.isoformat()]:
        del d[k]                                  # tidy old links
    d[_hash_token(token)] = {'program': program, 'name': name, 'slug': slug, 'hkey': hkey, 'head': head,
                             'season_end': season_end or default_season_end(), 'created': now.isoformat(),
                             'invite_expires': (now + datetime.timedelta(days=INVITE_DAYS)).isoformat()}
    _save_invites(d)
    return token


def get_invite(token):
    v = _load(INVITES_PATH, {}).get(_hash_token(token or ''))
    if not v or v.get('invite_expires', '') < datetime.date.today().isoformat():
        return None
    return v


def use_invite(token):
    d = _load(INVITES_PATH, {})
    d.pop(_hash_token(token or ''), None)
    _save_invites(d)


def add_player_login(username, display_name, password, inv):
    coaches = list_coaches()
    coaches[username] = {'display_name': display_name, 'password_hash': generate_password_hash(password), 'role': 'player',
                         'program': inv['program'], 'program_label': program_label(inv['program']), 'head': inv.get('head'),
                         'player_slug': inv.get('slug'), 'hitter_key': inv.get('hkey'), 'player_name': inv['name'],
                         'expires': inv['season_end'], 'active': True, 'created': datetime.date.today().isoformat()}
    _save(COACHES_PATH, coaches)
    _push_coaches()


def program_players(program):
    return {u: c for u, c in list_coaches().items() if c.get('program') == program and c.get('role') == 'player'}


# Programs whose data comes from Full Swing only (no pitch location, pitch type, counts or handedness) and that are run as a training program
# rather than Team Reporting. Their pages adapt: no Game Reports / Scouting / Catchers, no location-based stats, Live At Bat outcomes labelled as
# predicted. Add a slug here (or {"slug": "fullswing"} in data/program_modes.json) to switch another program to this mode.
FULLSWING_PROGRAMS = {'shepherds'}


def is_fullswing(program):
    if not program:
        return False
    try:
        modes = _load(os.path.join(DATA_DIR, 'program_modes.json'), {})
    except Exception:
        modes = {}
    if program in modes:
        return modes[program] == 'fullswing'
    return program in FULLSWING_PROGRAMS
