"""Reading Sidearm athletics sites (most college programs: the older ASP.NET pages like athletics.biola.edu and the newer Nuxt
pages like longbeachstate.com). Each reader returns the same shapes the app already stores, so boxscores.parse_game, the roster
file and the logo library take them unchanged.

Only public pages are read, politely: one request at a time, a pause between requests, a clear User-Agent, and only the pages
that changed since the last run (new box scores; the roster and schedule once per run).
"""
import base64
import gzip
import json
import re
import time
from urllib.parse import urljoin, urlparse, parse_qs, unquote, quote

import requests
from bs4 import BeautifulSoup

UA = 'DugoutTracer-stats-bot/1.0 (+for the program\'s own coaching staff; contact via the program)'
PAUSE = 1.5                      # seconds between requests
TIMEOUT = 30

_session = None
DEADLINE = None                  # a caller with a time limit sets this (time.time() value): no request starts or runs past it


class OutOfTime(RuntimeError):
    """Raised instead of starting (or retrying) a request once DEADLINE has passed."""


def _s():
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers.update({'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml'})
    return _session


def fetch(url, binary=False):
    """GET with retries. Returns text (or bytes), or raises. Some sites' bot protection turns away a share of requests with a 403
    and lets the next one through, so a 403 is tried again too (a 404 isn't)."""
    last = None
    for attempt in range(3):
        left = (DEADLINE - time.time()) if DEADLINE else TIMEOUT
        if left <= 1:
            raise OutOfTime(f'out of time before {url}')
        try:
            r = _s().get(url, timeout=min(TIMEOUT, left))
            if r.status_code == 200:
                time.sleep(PAUSE)
                return r.content if binary else r.text
            last = RuntimeError(f'{r.status_code} for {url}')
            if r.status_code == 404:
                break
        except requests.RequestException as e:
            last = e
        if DEADLINE and time.time() + PAUSE * 3 * (attempt + 1) > DEADLINE:
            break
        time.sleep(PAUSE * 3 * (attempt + 1))
    raise last


def _txt(el):
    return re.sub(r'\s+', ' ', el.get_text() if el is not None else '').strip()


def _soup(html):
    # lxml repairs unclosed cells the way a browser does (Python's built-in parser nests them, which merges a row into one cell)
    return BeautifulSoup(html, 'lxml')


# ------------------------------------------------------------------ one box score page
def extract_page(html):
    """{'title', 'h', 'notes', 'tables': [[label, rows]]}: every table on the page with its caption (or the nearest heading),
    the same shape the browser scrape produced, so boxscores.parse_game reads it."""
    d = _soup(html)
    tables, seen = [], set()
    for t in d.find_all('table'):
        cap = t.find('caption')
        lab = _txt(cap) if cap else ''
        if not lab:
            p = t
            for _ in range(6):
                p = p.parent
                if p is None:
                    break
                hh = p.find(['h2', 'h3', 'h4', 'h5'])
                if hh is not None:
                    lab = _txt(hh)
                    break
        rows = [[_txt(c) for c in tr.find_all(['th', 'td'], recursive=False)] for tr in t.find_all('tr')]
        key = lab + '|' + str(len(rows)) + '|' + ''.join(rows[1] if len(rows) > 1 else [])
        if key in seen:
            continue
        seen.add(key)
        tables.append([lab, rows])
    notes = []
    det = next((h for h in d.find_all('h3') if 'Game Details' in h.get_text()), None)
    if det is not None and det.parent is not None:
        notes.append(_txt(det.parent)[:1500])
    for el in d.select('dl, .sidearm-box-score-notes, [class*="notes"], [class*="game-details"], [class*="game-info"]'):
        x = _txt(el)
        if 3 < len(x) < 3000 and x not in notes:
            notes.append(x)
    heads = [_txt(h) for h in d.find_all(['h1', 'h2'])]
    return {'title': _txt(d.find('title')), 'h': [h for h in heads if re.search(r'vs|-vs-|at ', h)][:3], 'notes': notes[:30], 'tables': tables}


def box_id(url):
    """The site's numeric id for a box score link: '/boxscore.aspx?id=18732&path=baseball' and '/.../boxscore/10064' -> '18732' / '10064'."""
    m = re.search(r'[?&]id=(\d+)', url or '') or re.search(r'/boxscore/(\d+)', url or '')
    return m.group(1) if m else None


# ------------------------------------------------------------------ a season's stats page: record and box score links
def season_links(site, sport_path, year):
    html = fetch(f'{site}/sports/{sport_path}/stats/{year}')
    d = _soup(html)
    links = []
    for a in d.select('a[href*="boxscore"]'):
        h = a.get('href')
        if h and h not in links:
            links.append(h)
    m = re.search(r'\((\d+-\d+[^)]*)\)', html)
    return {'record': m.group(1) if m else None, 'links': links}


# ------------------------------------------------------------------ roster page: numbers, positions, class (no photos)
def roster(site, sport_path, year):
    return _roster_from(fetch(f'{site}/sports/{sport_path}/roster/{year}'))


def _roster_from(html):
    d = _soup(html)
    out = []
    for li in d.select('li.sidearm-roster-player'):                            # older Sidearm
        pos = [_txt(x) for x in li.select('.sidearm-roster-player-position-long-short')]
        pos = (pos[1] if len(pos) > 1 else (pos[0] if pos else '')) or _txt(li.select_one('.sidearm-roster-player-position .text-bold'))
        cls = _txt(li.select_one('.sidearm-roster-player-academic-year'))
        c2 = _txt(li.select_one('.sidearm-roster-player-custom2'))
        if not cls and re.fullmatch(r'(R-|RS-?)?(FR|SO|JR|SR|GR)\.?', c2, re.I):       # some sites keep the class in a custom field
            cls = c2.title()
        out.append({'name': _txt(li.select_one('.sidearm-roster-player-name h3')), 'num': _txt(li.select_one('.sidearm-roster-player-jersey-number')),
                    'pos': pos, 'cls': cls,
                    'ht': _txt(li.select_one('.sidearm-roster-player-height')), 'wt': _txt(li.select_one('.sidearm-roster-player-weight')),
                    'bt': _txt(li.select_one('.sidearm-roster-player-custom1')), 'link': _bio_link(li), 'photo': _photo(li),
                    'prev': _prev_school(_txt(li.select_one('.sidearm-roster-player-previous-school')),
                                         _txt(li.select_one('.sidearm-roster-player-highschool')))})
    if out:
        return out

    def q(c, tid):
        return c.select_one(f'[data-test-id="{tid}"]')
    for c in d.select('div.s-person-card.s-person-card--list'):                # newer Sidearm (Nuxt)
        st = q(c, 's-stamp__root')
        out.append({'name': _txt(q(c, 's-person-details__personal-single-line')), 'num': _txt(st).replace('Jersey Number', '').strip() if st else '',
                    'pos': re.sub(r'^Position\s*', '', _txt(q(c, 's-person-details__bio-stats-person-position-short'))),
                    'cls': re.sub(r'^Academic Year\s*', '', _txt(q(c, 's-person-details__bio-stats-person-title'))),
                    'ht': re.sub(r'^Height\s*', '', _txt(q(c, 's-person-details__bio-stats-person-season'))),
                    'wt': re.sub(r'^Weight\s*', '', _txt(q(c, 's-person-details__bio-stats-person-weight'))), 'bt': '', 'link': _bio_link(c),
                    'photo': _nuxt_photo(c), 'prev': _prev_school(_txt(q(c, 's-person-card-list__content-location-person-previous-school')),
                                         _txt(q(c, 's-person-card-list__content-location-person-high-school')))})
    if out:
        return out
    return _wmt_roster(html)


def _wmt_roster(html):
    """Players from the WMT-built sites (UCLA and others), whose roster rides in the page's Nuxt payload."""
    root = nuxt_payload(html) or {}
    data = root.get('data') if isinstance(root, dict) else None
    L = next((v for k, v in (data or {}).items() if k.endswith('-players-list') and isinstance(v, list)), None) or []
    out = []
    for p in L:
        if not isinstance(p, dict):
            continue
        pl = p.get('player') or {}
        name = (pl.get('full_name') or f"{pl.get('first_name') or ''} {pl.get('last_name') or ''}").strip()
        if not name:
            continue
        ft, inch = p.get('height_feet') or pl.get('height_feet'), p.get('height_inches') or pl.get('height_inches')
        fields = {((f.get('profile_field') or {}).get('name') or '').upper(): str(f.get('value') or '')
                  for f in p.get('profile_field_values') or [] if isinstance(f, dict)}
        bt = fields.get('B/T') or fields.get('BATS/THROWS') or ''
        ph = p.get('photo') or {}
        sizes = [x.strip().rsplit(' ', 1) for x in (ph.get('srcset') or '').split(',') if x.strip()]
        sizes = sorted((int(w[:-1]), u) for u, w in sizes if w.endswith('w') and w[:-1].isdigit())
        photo = sizes[0][1] if sizes else (ph.get('url') or '')                # the smallest size the site publishes
        out.append({'name': name, 'num': str(p.get('jersey_number_label') or p.get('jersey_number') or ''),
                    'pos': ((p.get('player_position') or pl.get('player_position') or {}).get('abbreviation') or ''),
                    'cls': ((p.get('class_level') or {}).get('abbreviation') or ''),
                    'ht': f'{ft}-{inch or 0}' if ft else '', 'wt': str(p.get('weight') or pl.get('weight') or ''),
                    'bt': bt, 'link': p.get('relative_url') or '', 'photo': urlparse(photo).path if photo else '',
                    'prev': _prev_school(pl.get('previous_school') or fields.get('PREVIOUS SCHOOL') or '', pl.get('high_school'))})
    return out


def _prev_school(t, hs=''):
    """The roster's 'Previous School' text, without its label: 'Washington / USC' (oldest first, as schools list them), or '' (also
    when it only repeats the high school, as some sites do for freshmen)."""
    t = re.sub(r'^\s*(previous|last|prev\.?)\s+school\s*:?\s*', '', t or '', flags=re.I).strip()
    t = re.sub(r'^\s*(previous|last|prev\.?)\s+school\s*:?\s*', '', t, flags=re.I).strip()    # the screen-reader label and the visible one
    hs = re.sub(r'^\s*(high school|last school|hs)\s*:?\s*', '', hs or '', flags=re.I).strip()
    if t in ('-', '–', 'N/A', 'n/a', 'None') or (hs and t.lower() == hs.lower()):
        return ''
    return t


def _photo(li):
    """Path of the player's roster headshot on the school's site ('/images/2026/1/27/x.jpg'), or ''. Only the address is kept, never
    the image: pages show it straight from the school's site."""
    im = li.select_one('.sidearm-roster-player-image img')
    src = (im.get('data-src') or im.get('src') or '') if im is not None else ''
    if not src or re.search(r'default|placeholder|silhouette|no[-_]?image', src, re.I):
        return ''
    return urlparse(src).path


def _nuxt_photo(card):
    """The headshot address on the newer (Nuxt) Sidearm sites, which serve it through images.sidearmdev.com; '' when the card has none."""
    for im in card.find_all('img'):
        src = im.get('data-src') or im.get('src') or ''
        alt = (im.get('alt') or '').lower()
        if not src or 'logo' in alt or re.search(r'logo|default|placeholder|silhouette', src, re.I):
            continue
        if 'sidearmdev.com' in src or '/images/' in src or 'cloudfront' in src:
            try:
                inner = unquote(parse_qs(urlparse(src).query).get('url', [''])[0])
            except Exception:
                inner = ''
            u = inner or src
            return u if u.startswith('http') else urlparse(u).path
    return ''


def _bio_link(el):
    """The player's bio path ('/sports/baseball/roster/isaac-veal/9924'), which the stats pages link to as well."""
    a = el.select_one('a[href*="/roster/"]') if el is not None else None
    return urlparse(a.get('href')).path if a is not None and a.get('href') else ''


def roster_season(html):
    """The season a roster page is for, from its title ('2027 Baseball Roster - ...'), or None."""
    m = re.search(r'<title>\s*(\d{4})(?:-\d{2})?\s', html or '')
    return int(m.group(1)) if m else None


def roster_page(site, sport_path, year=None):
    """(season, players) for the roster page of one season, or the current one when year is None."""
    html = fetch(f'{site}/sports/{sport_path}/roster' + (f'/{year}' if year else ''))
    return roster_season(html) or year, _roster_from(html)


# ------------------------------------------------------------------ a season's cumulative stats page: every player's season line
def _num(v):
    v = (v or '').strip()
    if v in ('', '-', '--'):
        return None
    try:
        return float(v) if '.' in v else int(v)
    except ValueError:
        return v


def _season_stats_html(site, sport_path, year):
    """The season's stats page: Sidearm's /stats/2026, else the WMT Digital address (/stats/season/2026, or /stats/season/2025-26 on
    sites that label a spring by its academic year), whose page frames the season on WMT Stats."""
    y = int(year)
    urls = [f'{site}/sports/{sport_path}/stats/{y}', f'{site}/sports/{sport_path}/stats/season/{y}',
            f'{site}/sports/{sport_path}/stats/season/{y - 1}-{y % 100:02d}']
    for i, u in enumerate(urls):
        try:
            return fetch(u)
        except Exception as e:
            if i == len(urls) - 1 or '404' not in str(e):
                raise


def stats_page(site, sport_path, year):
    """{'record', 'bat', 'pit', 'fld', 'conf_bat', 'conf_pit', 'games', 'totals'} from the season's cumulative stats page
    (the older Sidearm layout; sites whose stats page frames WMT Stats are read from there). Player rows carry 'name' ('Last, First'), 'num', 'link' and every
    column under its own header; 'a-b' columns (GP-GS, SB-ATT, W-L, APP-GS) are split into two numbers."""
    html = _season_stats_html(site, sport_path, year)
    if 'Individual Overall Batting Statistics' not in html:
        m = re.search(r'wmt\.games/[\w-]+/stats/season/(\d+)', html)
        if m:
            return wmt_stats(m.group(1))
        c = _nuxt_cumulative(html)
        if c:
            return _nuxt_stats(c)
    d = _soup(html)
    out = {'record': None, 'totals': {}, 'games': []}
    m = re.search(r'\((\d+-\d+(?:-\d+)?)[^)]*\)', _txt(d.find('title')) + ' ' + ' '.join(_txt(h) for h in d.find_all(['h1', 'h2'])[:6]))
    out['record'] = m.group(1) if m else None
    want = {'Individual Overall Batting Statistics': 'bat', 'Individual Overall Pitching Statistics': 'pit',
            'Individual Overall Fielding Statistics': 'fld', 'Individual Conference Batting Statistics': 'conf_bat',
            'Individual Conference Pitching Statistics': 'conf_pit', 'Game By Game Results': 'games'}
    for t in d.find_all('table'):
        cap = _txt(t.find('caption'))
        key = want.get(cap)
        if not key or (key in out and key != 'games') or (key == 'games' and out['games']):
            continue
        trs = t.find_all('tr')
        if not trs:
            continue
        head = [_txt(c) for c in trs[0].find_all(['th', 'td'])]
        rows = []
        for tr in trs[1:]:
            cells = tr.find_all(['th', 'td'], recursive=False)
            if len(cells) != len(head):
                continue
            r = {}
            for h, c in zip(head, cells):
                if h in ('Bio Link', 'BIO', ''):
                    continue
                if h == 'Player':
                    a = c.find('a')
                    r['name'] = _txt(a) if a is not None else _txt(c)
                    continue
                v = _txt(c)
                if key == 'games':
                    r[h] = v
                elif h == '#':
                    r['num'] = v
                elif re.fullmatch(r'[A-Z/%]+-[A-Z/%]+', h) and re.fullmatch(r'\d+-\d+', v):
                    a_, b_ = h.split('-')
                    x, y = v.split('-')
                    r[a_], r[b_] = int(x), int(y)
                else:
                    r[h] = _num(v)
            link = tr.find('a', href=re.compile(r'/roster/'))
            if key == 'games':
                if r.get('Date') and r.get('W/L'):
                    rows.append(r)
                continue
            if r.get('name') in ('Totals', 'Opponents'):
                out['totals'].setdefault(key, {})['team' if r['name'] == 'Totals' else 'opp'] = {k: v for k, v in r.items() if k not in ('name', 'num')}
                continue
            if not r.get('name'):
                continue
            r['link'] = urlparse(link.get('href')).path if link is not None else ''
            rows.append(r)
        out[key] = rows
    return out


# ------------------------------------------------------------------ the newer Sidearm stats page (a Nuxt app: the numbers ride in its payload)
def nuxt_payload(html):
    """The page's __NUXT_DATA__ payload with its index references resolved, or None."""
    m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
    except ValueError:
        return None
    memo = {}

    def r(i):
        if not isinstance(i, int) or i < 0 or i >= len(d):
            return i
        if i in memo:
            return memo[i]
        v = d[i]
        if isinstance(v, list):
            if v and isinstance(v[0], str) and v[0] in ('Reactive', 'ShallowReactive', 'Ref', 'ShallowRef', 'EmptyRef', 'Set', 'Map', 'NuxtError'):
                memo[i] = None
                memo[i] = r(v[1]) if len(v) > 1 else None
                return memo[i]
            out = []
            memo[i] = out
            out.extend(r(j) for j in v)
            return out
        if isinstance(v, dict):
            out = {}
            memo[i] = out
            for k, j in v.items():
                out[k] = r(j)
            return out
        memo[i] = v
        return v
    return r(0)


def _nuxt_cumulative(html):
    root = nuxt_payload(html) or {}
    cs = (((root.get('pinia') or {}).get('statsSeason') or {}).get('cumulativeStats')) or {}
    return next((v for v in cs.values() if isinstance(v, dict) and v.get('overallIndividualStats')), None)


_NX_BAT = [('gamesPlayed', 'GP'), ('gamesStarted', 'GS'), ('battingAverage', 'AVG'), ('ops', 'OPS'), ('atBats', 'AB'), ('runs', 'R'),
           ('hits', 'H'), ('doubles', '2B'), ('triples', '3B'), ('homeRuns', 'HR'), ('runsBattedIn', 'RBI'), ('totalBases', 'TB'),
           ('sluggingPercentage', 'SLG%'), ('walks', 'BB'), ('hitByPitch', 'HBP'), ('strikeouts', 'SO'), ('groundedIntoDoublePlay', 'GDP'),
           ('onBasePercentage', 'OB%'), ('sacrificeFlies', 'SF'), ('sacrificeHits', 'SH'), ('stolenBases', 'SB'), ('stolenBasesAttemps', 'ATT')]
_NX_PIT = [('earnedRunAverage', 'ERA'), ('whip', 'WHIP'), ('wins', 'W'), ('losses', 'L'), ('appearances', 'APP'), ('gamesStarted', 'GS'),
           ('gamesCompleted', 'CG'), ('shutouts', 'SHO'), ('saves', 'SV'), ('inningsPitched', 'IP'), ('hitsAllowed', 'H'), ('runsAllowed', 'R'),
           ('earnedRunsAllowed', 'ER'), ('walksAllowed', 'BB'), ('strikeouts', 'SO'), ('doublesAllowed', '2B'), ('triplesAllowed', '3B'),
           ('homeRunsAllowed', 'HR'), ('opponentsAtBats', 'AB'), ('opponentsBattingAverage', 'B/AVG'), ('wildPitches', 'WP'),
           ('hitBatters', 'HBP'), ('balks', 'BK'), ('sacrificeFliesAllowed', 'SFA'), ('sacrificeHitsAllowed', 'SHA')]
_NX_FLD = [('gamesPlayed', 'GP'), ('totalChances', 'C'), ('putouts', 'PO'), ('assists', 'A'), ('errors', 'E'), ('fieldingPercentage', 'FLD%'),
           ('doublePlays', 'DP'), ('stolenBasesAgainst', 'SBA'), ('caughtStealingBy', 'CSB'), ('passedBalls', 'PB'), ('catchersInterference', 'CI')]


def _nx_rows(rows, cols, key, out):
    """Player lines in stats_page's shape; Totals and Opponents go to out['totals'][key]."""
    lines = []
    for p in rows or []:
        if not isinstance(p, dict):
            continue
        r = {lab: _num(v) if isinstance(v, str) else (v if isinstance(v, (int, float)) else None) for k, lab in cols for v in [p.get(k)]}
        nm = (p.get('playerName') or '').strip()
        if p.get('isAFooterStat'):
            if nm in ('Totals', 'Opponents'):
                out['totals'].setdefault(key, {})['team' if nm == 'Totals' else 'opp'] = r
            continue
        if not nm:
            continue
        r.update(name=nm, num=str(p.get('playerUniform') or ''), link=urlparse(p.get('playerUrl') or '').path)
        lines.append(r)
    return lines


def _nuxt_stats(c):
    """stats_page's shape from the newer Sidearm stats page's cumulativeStats payload."""
    out = {'record': None, 'totals': {}, 'games': []}
    m = re.match(r'\s*(\d+-\d+(?:-\d+)?)', str(c.get('record') or ''))
    out['record'] = m.group(1) if m else None
    for part, pre in (('individualStats', ''), ('individualStatsConference', 'conf_')):
        I = (c.get('overallIndividualStats') or {}).get(part) or {}
        for k, cols, key in (('individualHittingStats', _NX_BAT, 'bat'), ('individualPitchingStats', _NX_PIT, 'pit'),
                             ('individualFieldingStats', _NX_FLD, 'fld')):
            if pre and key == 'fld':
                continue
            rows = _nx_rows(I.get(k), cols, pre + key, out)
            if rows:
                out[pre + key] = rows
    for g in (c.get('gameByGameStats') or {}).get('ourGameByGameStats') or []:
        if not isinstance(g, dict) or g.get('isAFooterStat') or not g.get('date') or not g.get('winOrLoss'):
            continue
        out['games'].append({'Date': str(g['date']), 'Loc': (g.get('homeOrAway') or '').strip().lower(), 'Opponent': (g.get('opponent') or '').strip(),
                             'W/L': g['winOrLoss'], 'Score': f"{g.get('ourScore')}-{g.get('opponentScore')}"})
    return out


# ------------------------------------------------------------------ the newer sites' stats (WMT Stats, shown in a frame from wmt.games)
WMT_API = 'https://wmt.games/proxy-api/teams/{}/season'
_WMT_LABEL = {'K': 'SO'}                    # batting strikeouts are 'K' there, 'SO' on the older pages


def _wmt_val(v):
    if isinstance(v, (int, float)) or v is None:
        return v
    return _num(re.sub(r'\s*-\s*', '-', str(v)))


def _wmt_rows(table, key):
    """(rows, totals) from one WMT table, in stats_page's shape."""
    head = [(h.get('key'), _WMT_LABEL.get(h.get('label'), h.get('label'))) for h in table.get('head') or []]
    rows = []
    for cells in table.get('body') or []:
        r, by = {}, {c.get('key'): c for c in cells}
        for k, lab in head:
            c = by.get(k)
            if c is None:
                continue
            v = c.get('value')
            if k == 'name':
                r['name'] = str(v or '').strip()
            elif k == 'jersey':
                r['num'] = str(v or '').strip()
            else:
                v = _wmt_val(v)
                if re.fullmatch(r'[A-Z/%]+-[A-Z/%]+', lab or '') and isinstance(v, str) and re.fullmatch(r'\d+-\d+', v):
                    a_, b_ = lab.split('-')
                    x, y = v.split('-')
                    r[a_], r[b_] = int(x), int(y)
                else:
                    r[lab] = v
        if key == 'pit' and 'AB' not in r and isinstance(r.get('BF'), int):
            r['AB'] = max(0, r['BF'] - sum(r.get(k) or 0 for k in ('BB', 'HBP', 'SFA', 'SHA')))
        if r.get('name'):
            r['link'] = ''
            rows.append(r)
    totals = {}
    for cells in table.get('footer') or []:
        vals = [c.get('value') for c in cells]
        if not vals or vals[0] not in ('Totals', 'Opponents'):
            continue
        r = {}
        for (k, lab), v in zip([h for h in head if h[0] not in ('jersey', 'name')], vals[1:]):
            v = _wmt_val(v)
            if re.fullmatch(r'[A-Z/%]+-[A-Z/%]+', lab or '') and isinstance(v, str) and re.fullmatch(r'\d+-\d+', v):
                a_, b_ = lab.split('-')
                x, y = v.split('-')
                r[a_], r[b_] = int(x), int(y)
            else:
                r[lab] = v
        if key == 'pit' and 'AB' not in r and isinstance(r.get('BF'), int):
            r['AB'] = max(0, r['BF'] - sum(r.get(k) or 0 for k in ('BB', 'HBP', 'SFA', 'SHA')))
        totals['team' if vals[0] == 'Totals' else 'opp'] = r
    return rows, totals


def wmt_stats(team_id):
    """stats_page's shape from a WMT Stats team season (the JSON the wmt.games stats frame reads). Names stay 'First Last'.
    No conference splits there: the conference record comes from the games marked '*'."""
    raw = json.loads(fetch(WMT_API.format(team_id)))
    if isinstance(raw, dict) and '__gz' in raw:
        raw = json.loads(gzip.decompress(base64.b64decode(raw['__gz'])))
    out = {'record': None, 'totals': {}, 'games': []}
    t = raw.get('team') or {}
    if t.get('wins') is not None:
        out['record'] = f"{t['wins']}-{t['losses']}" + (f"-{t['ties']}" if t.get('ties') else '')

    def node(tabs, *path):
        for name in path:
            tabs = next((x for x in tabs or [] if (x.get('title') or '').lower() == name), None)
            if tabs is None:
                return None
            if name != path[-1]:
                tabs = tabs.get('children')
        return ((tabs or {}).get('tables') or [None])[0]
    for key, title in (('bat', 'batting'), ('pit', 'pitching'), ('fld', 'fielding')):
        tb = node(raw.get('tabs'), 'individual', 'overall', title)
        if tb:
            out[key], tot = _wmt_rows(tb, key)
            if tot:
                out['totals'][key] = tot
    tb = node(raw.get('tabs'), 'game by game', 'hitting')
    cw = cl = 0
    for cells in (tb or {}).get('body') or []:
        by = {c.get('key'): c.get('value') for c in cells}
        opp = str(by.get('opponent') or '').strip()
        loc = ''
        m = re.match(r'(at|vs\.?)\s+', opp)
        if m:
            loc, opp = ('at' if m.group(1) == 'at' else 'vs'), opp[m.end():]
        m = re.match(r'([WLT])\s*(\d+)\s*-\s*(\d+)', str(by.get('result') or ''))
        if not m or not by.get('gameDate'):
            continue
        out['games'].append({'Date': str(by['gameDate']), 'Loc': loc, 'Opponent': opp, 'W/L': m.group(1),
                             'Score': f'{m.group(2)}-{m.group(3)}'})
        if opp.endswith('*'):
            cw += m.group(1) == 'W'
            cl += m.group(1) == 'L'
    if cw or cl:
        out['totals']['conf_pit'] = {'team': {'W': cw, 'L': cl}}
    return out


# ------------------------------------------------------------------ schedule page: opponent names and logo files by box score id
def schedule_logos(site, sport_path, year, exclude=()):
    """[{'name', 'img' (absolute URL of the logo), 'box': [ids]}] for every game on the season's schedule page. `exclude`: words in
    the program's own name, so its own logo (shown on every game on the newer sites) is never taken for the opponent's."""
    exclude = [w.lower() for w in exclude]
    html = fetch(f'{site}/sports/{sport_path}/schedule/{year}')
    d = _soup(html)
    out = []
    items = d.select('li.sidearm-schedule-game')
    if items:                                                                   # older Sidearm
        for li in items:
            ims = [i.get('data-src') or i.get('src') or '' for i in li.find_all('img')]
            ims = [s for s in ims if s and not re.search(r'sponsor|tv|radio|network|espn|watch', s, re.I)]
            src = urljoin(site, ims[0].split('?')[0]) if ims else None
            out.append({'name': _txt(li.select_one('.sidearm-schedule-game-opponent-name')), 'img': src,
                        'box': sorted({box_id(a.get('href')) for a in li.select('a[href*="boxscore"]')} - {None})})
        return out
    for card in d.select('.c-schedulepage__games .s-game-card'):               # newer Sidearm
        im = next((i for i in card.find_all('img') if (i.get('alt') or '').endswith('Logo')
                   and not any(w in (i.get('alt') or '').lower() for w in exclude)), None)
        src = None
        if im is not None:
            try:
                src = unquote(parse_qs(urlparse(im.get('src') or '').query).get('url', [''])[0]) or None
            except Exception:
                src = None
        out.append({'name': (im.get('alt') or '')[:-5] if im is not None else '', 'img': src, 'alt': im.get('alt') if im is not None else '',
                    'box': sorted({box_id(a.get('href')) for a in card.select('a[href*="boxscore"]')} - {None})})
    return out


def logo_bytes(site, img_url):
    """The logo image at a usable size: the newer sites go through Sidearm's image service, the older ones take ?width=."""
    if 'cloudfront' in img_url or 'sidearmdev' in img_url:
        return fetch('https://images.sidearmdev.com/resize?url=' + quote(img_url, safe='') + '&width=256&height=256&type=png', binary=True)
    return fetch(img_url + '?width=256&height=256&mode=max', binary=True)


# ------------------------------------------------------------------ schedule page: every game (date, time, home/away, opponent, place)
_EVENT = re.compile(r'championship|regionals?\b|super regional|world series|\bfinals\b|^ncaa\b|^naia\b|tournament', re.I)
_MON = {m: i for i, m in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), 1)}


def _sched_date(text, season, aria=''):
    """'Jan 29 (Fri)' on the season's page -> '2027-01-29'. The aria label's full date ('January 29, 2027') wins when there is one;
    otherwise fall months (August on) belong to the year before the spring season."""
    m = re.search(r'([A-Z][a-z]+)\s+(\d{1,2}),\s*(\d{4})', aria or '')
    if m and m.group(1)[:3].lower() in _MON:
        return f'{int(m.group(3))}-{_MON[m.group(1)[:3].lower()]:02d}-{int(m.group(2)):02d}'
    m = re.search(r'\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})\b', text or '')
    if not m or m.group(1).lower() not in _MON:
        return ''
    mo = _MON[m.group(1).lower()]
    return f'{season - 1 if mo >= 8 else season}-{mo:02d}-{int(m.group(2)):02d}'


def _sched_time(s):
    low = (s or '').lower().strip()
    m = re.search(r'(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s*m\.?', low)
    if m:
        return f"{int(m.group(1))}:{m.group(2) or '00'} {m.group(3).upper()}M"
    if 'after' in low or 'game 2' in low:
        return 'After Game 1'
    return 'TBA'


def _site_root(href):
    """'https://lagoldeneagles.com/' -> 'https://lagoldeneagles.com' (an opponent's athletics site), or ''."""
    if not href or not href.startswith('http'):
        return ''
    href = href.strip()
    u = urlparse(href)
    if u.path.strip('/') not in ('', 'index.aspx', 'landing/index') or not u.netloc:
        return ''
    return f'{u.scheme}://{u.netloc}'


def _rank(el, name_el=None, opp=''):
    """The opponent's national rank as the schedule prints it: '#4' or 'No. 4' in front of the name, or an element of its own whose
    class says rank. None when there is none (seeds and 'RV' are not ranks)."""
    import ranks
    if name_el is not None:                                        # older Sidearm: the line holds one team, the opponent
        for r in el.select('[class*="opponent"] [class*="rank"], [class*="opponent-rank"], [class*="opponent-ranking"]'):
            n = ranks.parse(_txt(r)) or ranks.parse('#' + _txt(r))
            if n:
                return n
        return ranks.parse(_txt(name_el))
    if opp:                                                        # newer cards: '#4' just before the opponent's name in the card text
        m = re.search(r'(?:#|No\.\s*)(\d{1,2})\s+' + re.escape(opp.split()[0]), _txt(el))
        return ranks.parse('#' + m.group(1)) if m else None
    return None


def schedule_games(site, sport_path, year):
    """[{'date','time','at','opp','loc','tournament','result','opp_site'}] for every game on the season's schedule page, in page
    order. opp_site is the opponent's own athletics site when the page links to it (most Sidearm schedules do). Raises when the
    page can't be read; returns [] when it has no games yet."""
    html = fetch(f'{site}/sports/{sport_path}/schedule/{year}')
    d = _soup(html)
    out = []
    for li in d.select('li.sidearm-schedule-game'):                            # older Sidearm
        cls = li.get('class') or []
        dt = li.select_one('.sidearm-schedule-game-opponent-date')
        spans = [_txt(s) for s in dt.find_all('span')] if dt is not None else []
        name_el = li.select_one('.sidearm-schedule-game-opponent-name')
        a = name_el.find('a') if name_el is not None else None
        aria = ' '.join(x.get('aria-label') or '' for x in li.select('a[aria-label]'))
        opp = _txt(a) if a is not None else _txt(name_el)
        opp = re.sub(r'\s*\((?:DH|dh)\)\s*$', '', opp).strip()
        rank = _rank(li, name_el)
        locs = li.select_one('.sidearm-schedule-game-location')
        loc = ' / '.join(_txt(s) for s in locs.find_all('span', recursive=False) if _txt(s)) if locs is not None else ''
        at = ('Neutral' if 'sidearm-schedule-neutral-game' in cls else 'Away' if 'sidearm-schedule-away-game' in cls
              else 'Home' if 'sidearm-schedule-home-game' in cls else '')
        vs = _txt(li.select_one('.sidearm-schedule-game-conference-vs')).lower()
        if not at:
            at = 'Away' if vs.startswith('at') else 'Home'
        res = li.select_one('.sidearm-schedule-game-result')
        tour = _txt(li.select_one('.sidearm-schedule-game-opponent-tournament, .sidearm-schedule-game-tournament'))
        date = _sched_date(spans[0] if spans else '', year, aria)
        if not date or not opp:
            continue
        if _EVENT.search(opp) and not tour:                                      # a postseason placeholder, not an opponent
            tour, at, a = opp, 'Neutral', None
        out.append({'date': date, 'time': _sched_time(spans[1] if len(spans) > 1 else ''), 'at': at, 'opp': opp[:60], 'loc': loc[:120],
                    'tournament': tour[:80], 'result': _txt(res).replace(' ,', ',') if res is not None else '',
                    'opp_site': _site_root(a.get('href') if a is not None else ''),
                    'conf': bool(li.select_one('.sidearm-schedule-game-conference')), 'rank': rank})
    if out:
        return out
    for card in d.select('.c-schedulepage__games .s-game-card, .s-game-card'):   # newer Sidearm (Nuxt): best effort
        txt = _txt(card)
        ims = [i for i in card.find_all('img') if (i.get('alt') or '').endswith('Logo')]
        names = [(i.get('alt') or '')[:-5].strip() for i in ims]
        opp_a = next((x for x in card.select('a[href^="http"]') if _site_root(x.get('href')) and urlparse(x.get('href')).netloc not in site), None)
        stamp = card.select_one('[data-test-id*="date"], time')
        date = _sched_date(_txt(stamp) if stamp is not None else txt, year, stamp.get('datetime', '') if stamp is not None else '')
        if not date:
            m = re.search(r'(\d{4})-(\d{2})-(\d{2})', (stamp.get('datetime') or '') if stamp is not None else '')
            date = m.group(0) if m else ''
        opp = next((n for n in names if n and n.lower() not in _txt(d.title).lower()), names[-1] if names else '')
        if not date or not opp:
            continue
        low = txt.lower()
        out.append({'date': date, 'time': _sched_time(txt), 'at': 'Away' if re.search(r'\bat\b', low) and ' vs' not in low else 'Home',
                    'opp': opp[:60], 'loc': '', 'tournament': '', 'result': '',
                    'opp_site': _site_root(opp_a.get('href')) if opp_a is not None else '', 'conf': False,
                    'rank': _rank(card, None, opp)})
    return out


def site_school(site, sport_path='baseball'):
    """The school's own name as its roster page titles it ('2026 Baseball Roster - Biola University Athletics' -> 'Biola University'),
    or ''. Also proves the site has a baseball roster page we can read."""
    html = fetch(f'{site}/sports/{sport_path}/roster')
    m = re.search(r'<title>[^<]*?Roster\s*[-|–]\s*([^<]+?)\s*(?:Athletics|Sports)?\s*</title>', html or '', re.I)
    return re.sub(r'\s+', ' ', m.group(1)).strip() if m else ''
