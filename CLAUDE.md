# Dugout Tracer: notes for Claude Code

Dugout Tracer: Flask + Jinja app (player and team pages for college programs), deployed on Render from `main`, at https://dugouttracer.shepherdsbaseball.org (DEPLOY.md section 5).
Render auto-deploys every push to `main`, so **never push straight to main**: work on a branch, push it, and let the owner merge.

**Before making changes, read `docs/project-history.md` and `docs/data-sources-and-licensing.md`.**

## Run it locally
```
pip install -r requirements.txt
PYTHONPATH=. python3 -c "import app; app.app.run(port=5079, threaded=True)"
```
Then open http://127.0.0.1:5079. Test logins live in `data/coaches.json` (ask the owner for passwords; never print or change them).
Useful views: `coachfreeze` (admin), a head coach of Long Beach State, a coach of another program, and `dane.stanky` (demo viewer).
Before committing, click through every page the change touches as an admin, a head coach and the demo viewer, at desktop and phone
width, and check the server log for tracebacks.

## Layout
- `app.py` routes; `templates/` pages (shared hero `_page_hero.html`, top menu `_topnav.html`).
- Data lives as files under `data/` (players, coaches, uploads) and is backed up to GitHub by `github_sync.py`.
  On Render the app's data lives on a persistent disk (`DUGOUT_TRACER_DATA_DIR=/var/data`, Dec 2026; settings are `DUGOUT_TRACER_*`, settings.py). At every start
  `store.sync_data_dir` takes a file from the repo only if the disk's copy hasn't changed since the last start, so a data fix
  committed here reaches the app unless a coach saved that same file meanwhile. Scraped data (`data/boxscores`, `data/opponents`, `data/prior`,
  `data/onramp`, `sources.json`, `opponent_sites.json`) is read from the deployed code, never the disk. Saves still commit to
  GitHub, but `render.yaml`'s build filter keeps those commits from redeploying.
- `boxscores.py` season box scores and play-by-play (`data/boxscores/<program>/<year>.json`, `roster.json`), Season Stats tab
  (Hitting, Pitching and Defense; `defense_lines` credits play-by-play errors, double plays, steals and passed balls to fielders).
  Only programs listed in `data/sources.json` (keyed by the program's id in the app, e.g. `biola_university`) are used.
- `winprob.py` win expectancy and WPA; `war.py` spring-only WAR; `runenv.py` run environment from tracked games.
- `scrapers/` read each program's official athletics site (`data/sources.json`); run by `.github/workflows/scrape.yml`.
  `scrapers/opponents.py` reads scheduled opponents (`data/opponent_sites.json`) for the Scouting tab's season reports (`oppscout.py`).
  Its box-score pass also keeps each game's balls in play as codes, for the season reports' spray zones (`boxspray.py`).
  Each returning player on a season report has a pop-up profile (`scoutprofile.py`) merging his box-score lines and spray zones
  with the pitches tracked against him in our games and scrimmages; it is built from the sources each time, nothing stored.
  The box-score pass also keeps play-by-play as codes (`pbpscout.py`: counts and pitch sequences, running game, bunts, lineups,
  bullpen roles; no play text) for each season report's Tendencies tab and the pop-ups' Counts section.
  Transfers on an opponent's new roster show their last two springs at their previous school (`priorschool.py`): from an opponent
  file when we read that school, else `data/prior/` read by `scrapers/prior.py` from the sites in `data/prior_sites.json`.
  Opponents' pitch calling by count (`scouting.calling`, catcher-page format) comes from tagged pitches in our `opp-*` outings.
  Team identity (`identity.py`: grades vs the level's opponent team-seasons) tops Season Stats and each season report's Overview tab.
  Our players' profiles show a spring Season Stats line above Coach Insights (`cardstats.py`: box scores, else tracked games).
  Run by hand: `pip install -r scrapers/requirements.txt && python -m scrapers.run --program biola_university`.
- `pitchtag.py` names pitches a file left untagged (velocity, movement, spin, throwing arm) as they are stored; `AutoTag` marks them until a
  coach corrects or confirms them (Retag Pitches, `/team/<program>/pitch-types`). Model: `pitchtag_model.json`, rebuilt and tested by
  `pitchtag_train.py` (needs numpy; run by hand).
- `benchmark.py` "Where you stand" on Season Stats and season reports: record and 20 team stats as percentiles among the level's
  teams and places in the conference. Pool: conference stats pages (`scrapers/conferences.py`, `data/conferences.json`), then opponents'
  stat sheets, then our box scores. A conference whose site blocks automated requests is marked `read: false`, never worked around.
- `ranks.py` opponents' national ranks as each program's own schedule page prints them ("#4 Point Loma"; `data/ranks/`), shown before
  opponent names on schedules and scouting cards. Seeds on postseason games are skipped.
- `onramp.py` sets up a new program from its athletics site (roster, schedule, last four springs, scheduled opponents); requests in
  `data/onramp/requests/`, progress in `data/onramp/<program>.json`, run by `.github/workflows/onramp.yml` (or a local thread without GitHub sync).
  Setup page: `/team/<program>/setup`. Schedule uploads (Excel/CSV/PDF): `schedule.parse_upload`.
  Programs set up before the onramp (Biola, Long Beach State) get `onramp.scout` when they upload a schedule: opponent logos, stats and
  rosters (requests in `data/onramp/scouting/requests/`).
  `python -m onramp --schedules` (in `scrape.yml`) re-reads set-up programs' schedules for postseason opponents (`refresh_schedule`).
- `demo/` the simulated Demo University (read-only; never real players). Anyone can open it without a login from the website's
  View Demo tab (`/demo`, a built-in view-only guest); its pages carry a pilot application button.

## Rules
- Licensing (see the project doc "Data sources and licensing"): never commit raw third-party data (Baseball Savant CSVs, MLB
  per-ball values); derived numbers only. No "Statcast" or "Baseball Savant" branding in the product. No real players in the demo.
- No player photo files are stored for scraped programs: roster data is number, position, class, height, weight, B/T and the
  address of the school's own roster headshot, which pages load straight from the school's site (Dec 2026).
- Fall games (July–December) never count toward a season record, run differential or spring stats.
- The product is called Dugout Tracer, everywhere (owner, Dec 2026): never use its old name in the app, docs or code. The one
  exception: the Render service's environment variables keep the old prefix (settings.py reads both; owner's choice).
- Keep the design consistent with the existing pages (cards, Oswald/Barlow type, team theme colors).
