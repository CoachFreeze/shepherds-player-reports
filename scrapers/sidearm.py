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
    """GET with one retry. Returns text (or bytes), or raises."""
    last = None
    for attempt in range(2):
        try:
            r = _s().get(url, timeout=TIMEOUT)
            if r.status_code == 200:
                time.sleep(PAUSE)
                return r.content if binary else r.text
            last = RuntimeError(f'{r.status_code} for {url}')
            if r.status_code in (403, 404):
                break
        except requests.RequestException as e:
            last = e
        time.sleep(PAUSE * 3)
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
    html = fetch(f'{site}/sports/{sport_path}/roster/{year}')
    d = _soup(html)
    out = []
    for li in d.select('li.sidearm-roster-player'):                            # older Sidearm
        pos = [_txt(x) for x in li.select('.sidearm-roster-player-position-long-short')]
        out.append({'name': _txt(li.select_one('.sidearm-roster-player-name h3')), 'num': _txt(li.select_one('.sidearm-roster-player-jersey-number')),
                    'pos': (pos[1] if len(pos) > 1 else (pos[0] if pos else '')), 'cls': _txt(li.select_one('.sidearm-roster-player-academic-year')),
                    'ht': _txt(li.select_one('.sidearm-roster-player-height')), 'wt': _txt(li.select_one('.sidearm-roster-player-weight')),
                    'bt': _txt(li.select_one('.sidearm-roster-player-custom1'))})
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
                    'wt': re.sub(r'^Weight\s*', '', _txt(q(c, 's-person-details__bio-stats-person-weight'))), 'bt': ''})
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
