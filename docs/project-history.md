# ShepSavant: how we got here (decisions and features)

Built over Sept–Nov 2026 in a Claude chat, then moved to Claude Code. Read this with `CLAUDE.md` before changing anything.

## What the product is
Baseball Savant-style player, team and game pages for college programs, built from the program's own TrackMan / Full Swing
uploads, plus official box scores from the program's athletics site. Programs today: Long Beach State (D1), Biola University
(`biola_university`, D2), Shepherds, and the simulated Demo University (public demo, `dane.stanky` login).

## Main features (where to look)
- Player profiles (pitchers `player_overview.html`, hitters `beta_hitter.html`): percentiles, Stuff+/Location+, arm angle,
  xwOBA, Swing Decision Rating, spring-only WAR and WPA badge.
- Team Home with a Fall/Spring view (auto-switches to Spring on Jan 10; `?view=fall|spring`), banner gradient by season.
- Schedule tab (replaces Game Reports): schedule PDF upload, home/away/neutral logo tiles, run differential chart and running
  total, fall games labeled "not counted", box-score-only games, ⋮ menu (Upload Game CSV, Edit, Reschedule, Delete).
- Game Recap tabs: Scorecard, Top Performers, Key Plays, Umpire Recap, Full Analysis, plus a team-colored win probability chart.
- Season Stats tab (programs in `data/sources.json`): box-score season lines with wOBA, wRC+, FIP, WAR, WPA by level; player
  career pages; box score pages with win probability from the official play-by-play.
- Scrapers (`scrapers/`, `.github/workflows/scrape.yml`): box scores, roster numbers and opponent logos from Sidearm sites.
- Opponent season reports (Scouting tab, `oppscout.py`, `scrapers/opponents.py`, `templates/scout_season.html`; Dec 2026): for each
  scheduled opponent in `data/opponent_sites.json`, last season's stats and the newest roster from its own site. Who is back is
  confirmed from the next season's roster when posted, else estimated from class year (seniors and grads likely gone). Advanced
  stats are measured against every game those opponents played; team tendencies are ranked among the program's opponents.
- Opponent logo library `assets/schools/lib/` (index.json maps every name spelling to a logo).
- Trackman team codes (e.g. LOY_LIO) are learned as real names in `data/opp_codes.json` when a coach types or renames them.

- New program onramp (Dec 2026, `onramp.py`, `templates/team_setup.html`): sign-up and a head coach's login go to Team > Setup, which asks for the
  athletics website and level, then reads the roster and headshots, the upcoming schedule and logos, the last four springs, and every scheduled
  opponent's last-season stats. Runs on GitHub Actions (`onramp.yml`, triggered by the request file the app commits); locally, in a thread.
  When the site has no upcoming schedule, the coach uploads one (Excel, CSV, PDF, or a photo read by Claude when ANTHROPIC_API_KEY is set) or
  types it in; saving a schedule re-reads the opponents on it.

## Stats methods
- WAR: rebuilt from NW Baseball Stats' leaderboards. pWAR = IP/9 × [(repl FIP − FIP)/9.5 + 0.010 × GS/G]; oWAR =
  [(wOBA − lg wOBA)/1.25 × PA + position runs + 20 runs/600 PA]/9.5. Spring games only (Jan 1–Jun 30).
- Win probability: Markov half-inning model from the league's own PA outcome rates (per level for box scores), walk-offs,
  extra innings, 7-inning games. WPA credited to batter (+) and pitcher (−). Swings are shown as a gain for whichever team
  benefited, in that team's color.
- Run environment: `runenv.py` from tracked games; box-score levels measured from every loaded game at that level.

## Decisions to respect
- Licensing rules: see `docs/data-sources-and-licensing.md`. No raw Savant data in the repo, no MLB branding, no real players in
  the demo, no player photo files stored for scraped programs.
- Roster headshots (Dec 2026, owner's choice "link, don't store"): for Biola, Long Beach State and the opponents, only the
  photo's address on the school's own site is kept; pages load the image from there (`boxscores.photo_for`, `oppscout`).
  An uploaded profile photo always wins. Players without a school photo keep the initials/number/logo fallback.
- Fall games (Jul–Dec) never count toward a record, run differential or spring stats.
- Class years are shown everywhere as the graduation year ("2027 Grad"), via `classyear.grad_label` (Dec 2026). Rosters and
  the profile edit form still take Fr/So/Jr/Sr/Gr; a typed graduation year wins. A Sr or Gr in the 2026-27 school year is 2027.
- "Dugout Tracer" branding lives only in marketing.py for now; don't spread it until the owner says so.
- Design: every page uses the shared `_page_hero.html` and team theme colors; text and markers on charts are HTML, not
  stretched SVG text.

## Open next steps
See "Next upgrades" in `docs/upgrade-runbook.md`: compute-on-arrival, one teams table, a database later, a methodology page.
Also pending: a coach login for Biola staff who asked (connor.tallakson@biola.edu tried to log in), case-insensitive usernames.
