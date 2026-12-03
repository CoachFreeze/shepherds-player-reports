"""Reading Sidearm athletics sites (most college programs: the older ASP.NET pages like athletics.biola.edu and the newer Nuxt
pages like longbeachstate.com). Each reader returns the same shapes the app already stores, so boxscores.parse_game, the roster
file and the logo library take them unchanged.

Only public pages are read, politely: one request at a time, a pause between requests, a clear User-Agent, and only the pages
that changed since the last run (new box scores; the roster and schedule once per run).
"""
import re
import time
from urllib.parse import urljoin, urlparse, parse_qs, unquote, quote

import requests
from bs4 import BeautifulSoup

UA = 'ShepSavant-stats-bot/1.0 (+for the program\'s own coaching staff; contact via the program)'
PAUSE = 1.5                      # seconds between requests
TIMEOUT = 30

_session = None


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
        try:
            r = _s().get(url, timeout=TIMEOUT)
            if r.status_code == 200:
                time.sleep(PAUSE)
                return r.content if binary else r.text
            last = RuntimeError(f'{r.status_code} for {url}')
            if r.status_code == 404:
                break
        except requests.RequestException as e:
            last = e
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
                    'bt': _txt(li.select_one('.sidearm-roster-player-custom1')), 'link': _bio_link(li), 'photo': _photo(li)})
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
                    'photo': _nuxt_photo(c)})
    return out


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


def stats_page(site, sport_path, year):
    """{'record', 'bat', 'pit', 'fld', 'conf_bat', 'conf_pit', 'games', 'totals'} from the season's cumulative stats page
    (the older Sidearm layout every one of these schools uses). Player rows carry 'name' ('Last, First'), 'num', 'link' and every
    column under its own header; 'a-b' columns (GP-GS, SB-ATT, W-L, APP-GS) are split into two numbers."""
    html = fetch(f'{site}/sports/{sport_path}/stats/{year}')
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
                    'conf': bool(li.select_one('.sidearm-schedule-game-conference'))})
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
                    'opp_site': _site_root(opp_a.get('href')) if opp_a is not None else '', 'conf': False})
    return out


def site_school(site, sport_path='baseball'):
    """The school's own name as its roster page titles it ('2026 Baseball Roster - Biola University Athletics' -> 'Biola University'),
    or ''. Also proves the site has a baseball roster page we can read."""
    html = fetch(f'{site}/sports/{sport_path}/roster')
    m = re.search(r'<title>[^<]*?Roster\s*[-|–]\s*([^<]+?)\s*(?:Athletics|Sports)?\s*</title>', html or '', re.I)
    return re.sub(r'\s+', ' ', m.group(1)).strip() if m else ''
