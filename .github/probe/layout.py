"""TEMPORARY: prints the tables and stats links on conference pages the reader found no team totals on."""
import re, sys
from scrapers import sidearm, conferences
D = conferences.directory()
for key in sys.argv[1:]:
    cfg = D[key]
    for url in (f"{cfg['site']}/stats.aspx?path=baseball&year=2026", f"{cfg['site']}/sports/baseball"):
        print('=====', key, url)
        try:
            html = sidearm.fetch(url)
        except Exception as e:
            print('  error', e); continue
        d = sidearm._soup(html)
        print('  title:', sidearm._txt(d.title)[:100], '| bytes', len(html), '| tables', len(d.find_all('table')))
        for tb in d.find_all('table')[:6]:
            rows = tb.find_all('tr')
            print('  table caption=%r rows=%d head=%s' % (sidearm._txt(tb.find('caption'))[:60], len(rows),
                  [sidearm._txt(c) for c in rows[0].find_all(['th', 'td'])][:14] if rows else []))
        links = sorted({a.get('href') for a in d.find_all('a') if a.get('href') and re.search(r'stat|teamstat|\.htm|\.pdf', a.get('href'), re.I)})
        print('  stat links:', [l for l in links if 'baseball' in l.lower() or 'bsb' in l.lower() or 'confstat' in l.lower()][:15])
        m = re.findall(r'.{0,80}(?:Overall Batting|teamstat|confstat|Team Statistics).{0,80}', html)
        print('  hints:', m[:5])
