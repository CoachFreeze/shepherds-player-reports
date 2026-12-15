# Data sources and licensing checklist

Status: beta is admin-only and not charging anyone. Work through this list BEFORE the first paid subscription.
(Notes only. Not legal advice; have an IP attorney confirm.)

## Where each piece of data comes from
| Piece | Source | Status |
|---|---|---|
| Pitch and batted-ball data | Trackman CSVs uploaded by programs (the only system Dugout Tracer supports); Full Swing only for the separate Shepherds training program | Check each vendor's data terms and what programs are allowed to upload |
| Season box scores and play-by-play (`data/boxscores/<program>/<year>.json`) | Scraped 2026-11-20 from each program's own official athletics site (Sidearm): Biola (athletics.biola.edu, D2) and Long Beach State (longbeachstate.com, D1), Spring 2023–2026, 416 games | Public, school-published facts (box scores, play-by-play, umpires). Stored parsed (per-game lines and play text), not as raw HTML. Only shown to that program's own staff and players (Season Stats tab); never in the demo. Confirm with the attorney that showing a school's own published stats inside a paid product is fine, and ideally get each program's OK. |
| Opponent season stats and rosters (`data/opponents/<team>.json`) | Scraped 2026-12-02 from the official athletics sites (Sidearm) of the 14 opponents on Biola's 2027 schedule (`data/opponent_sites.json`): each school's 2025 and 2026 cumulative stats pages (every player's batting, pitching and fielding line, game-by-game results, team totals) and its 2025, 2026 and newest roster (number, position, class, height, weight, B/T, bio link, the address of the roster headshot on the school's site, and since 2026-12-04 the Previous School the roster lists, used to confirm transfers; no hometowns, high schools or image files); since 2026-12-04 also each 2026+ box score's pitching lines (pitcher, outs, pitches, earned runs, batters faced, decision) for the pitcher-usage section | Public, school-published facts, stored parsed. Shown only to a program whose schedule lists that opponent (Scouting tab, season reports); never in the demo. Same attorney question as the box scores, with one difference: these are another school's stats shown to its opponent, which is ordinary scouting, but confirm it is fine inside a paid product. |
| Roster lines (`data/boxscores/<program>/roster.json`) | Scraped 2026-11-21 from the same two programs' roster pages, 2023–2026: jersey number, position, class, height, weight, B/T. Hometown, high school and major deliberately NOT kept. Since 2026-12-03 also the headshot's address on the school's site. | Decision (2026-11-21): roster headshots were pulled, then dropped; no photo files are stored. Decision (2026-12-03, owner): link, don't store; pages show the school's own image from the school's site. Confirm with the attorney that showing school-hosted headshots of college players is fine in a paid product. |
| New programs set up by the onramp (`onramp.py`, Dec 2026) | When a head coach signs up and gives the program's athletics site, the same scrapers read that site (newest roster with headshot addresses, the upcoming schedule, opponent logos, the last four springs of box scores) and the stats and rosters of every opponent on the schedule. Opponents are found from the links on the program's own schedule page and added to `data/opponent_sites.json`. Runs on GitHub Actions (`.github/workflows/onramp.yml`). | Same questions as the box scores and opponent rows. The coach asks for it by giving the site; their written OK still belongs in the to-do below. |
| Upcoming schedules of set-up programs (`data/schedules/`) | Read twice a day in the spring from each program's own athletics site, so conference tournament and NCAA opponents are added as the site posts them (`onramp.refresh_schedule`). The NCAA's bracket pages (ncaa.com) are not read: they are marked "No commercial use without the NCAA's written permission". | Public, school-published facts. |
| Conference team stats (`data/conferences/<conf>/<year>.json`, Dec 2026) | Each conference's own season stats page on its official site (Sidearm, `data/conferences.json`): 45 of the 53 D2 and D1 baseball conferences, from 2025 on. Only each member's team batting, pitching and fielding totals and its overall and conference record are kept; no player lines. Conferences whose sites turn away automated requests (Big West, WAC, G-MAC, Gulf South) are not read, nor are ones without a readable stats page (CIAA, MEAC, SEC). The Mountain West posts no baseball stats page, so its members' own season stats pages (school-published, the same pages read for opponents) give its team rows. The NCAA's stats site is not read (its terms bar commercial use without written permission, and it turns away automated requests). | Public, conference-published facts, stored parsed. Shown as percentiles and conference places on Season Stats and season reports. Same attorney question as the opponent rows. |
| Opponents' national ranks (`data/ranks/`, Dec 2026) | The "#4" each set-up program's own schedule page prints in front of an opponent (Sidearm), per game | Public, school-published facts. The school doesn't say which poll it follows, and the polls themselves (NCBWA, ABCA, D1Baseball, Baseball America) are not read: they are those organizations' published work. |
| Uploaded schedules (Excel, CSV, PDF) | The head coach uploads or types the upcoming schedule when the site has none. Files are read on our server; photos and scanned PDFs are not accepted (the coach types those games in), and nothing is sent to an outside service. | A schedule is public information. |
| Opponent play-by-play codes (the `x` key of each game in `data/opponents/<team>.json`, Dec 2026) | Read from the same box-score pages as the pitching lines (`pbpscout.from_raw`, in `scrapers/opponents.py`) | Stored as short codes only, never play text: each plate appearance's batter, pitcher, inning, outs, bases, score margin, result code, count and pitch sequence (B/K/S/F letters the school's site prints); each steal, caught stealing, pickoff, wild pitch, passed ball and balk with its runner and battery; each game's lineup and relief entries. Shown on the season reports' Tendencies tab and the players' pop-ups. Same attorney question as the opponent rows. |
| Transfers' previous-school stats (`data/prior/<key>.json`, Dec 2026) | Read from the official athletics sites (Sidearm) of the 4-year schools that opponents' transfers came from (`data/prior_sites.json`): the cumulative stats page for the two springs before the transfer joins, each player's batting and pitching line (name, number, bio link and counting stats only) | Public, school-published facts, stored parsed. Shown only beside that transfer on the Roster tab of a season report the program can see. Same attorney question as the opponent rows. |
| MLB draft results (`data/draft/<year>.json`) | Read from MLB's public stats API (`statsapi.mlb.com/api/v1/draft/<year>`) by `scrapers/draft.py`, first on 2026-12-04, then in each scheduled scrape. Only college picks, and only name, school, round, overall pick, club and whether a signing bonus is reported; no stats, bios or scouting text | Public facts about the draft, used to mark opponents' players who signed as gone. Confirm MLB's terms allow the API for this use (same question as the MLB headshots). |
| Opponent logo library (`assets/schools/lib/`) | Logos from the two programs' schedule pages, 2023–2026 (67 logos, 115 name spellings) | School trademarks used to identify opponents. Same open question as school logos below. |
| Level run environments, win-probability event rates, box-score WAR constants | Derived from the box scores above (both teams, every loaded game at that level) | Derived numbers only. |
| xBA hit-probability table (`xba_table.json`) | Kernel-smoothed fit to about 25,000 MLB batted balls (2026), downloaded from Baseball Savant on 2026-10-14 | TEMPORARY. Derived values only (1,800 smoothed probabilities). Raw CSV not stored in the repo. Now also calibrated to tagged college balls in the app (`runenv.py`). |
| Location+ run values (`data/location_run_values.json`) | Measured 2026-11-17 from 120,509 MLB pitches (six 5-day windows of the 2026 season, Baseball Savant Statcast Search) | Derived values only (390 per-location run values). Raw CSVs used privately in a session, never committed. Shift toward the app's own data as it grows. |
| Stuff+ weights for breaking balls and changeups/splitters (`FITTED_W` in `grades.py`) | Fitted 2026-11-17 to the same 120,866-pitch Savant sample; tested on 22 full-season 2026 pitchers held out of the fit | Derived values only (about 10 weights per pitch family). |
| Stuff+ reference shapes (`data/mlb_arsenals_*.csv`) | MLB pitch-arsenal averages (Baseball Savant) | Confirm commercial use; same question as the other Savant-derived pieces. |
| Percentile benchmarks (`benchmarks.py`) | Baseball America / NCAA / Baseball Savant references (see the footnote on the percentile chart) | Confirm where each curve came from and whether it can be used commercially |
| MLB headshots / logos / school logos | Various | Confirm usage rights for each (MLB branding, school marks) |
| Demo program (`demo/`) | Fully simulated: `gen_demo.py` (fall live at-bats) and `gen_demo_games.py` (56-game Spring 2026 season vs eight invented schools with drawn logos) | Original data; no real players or real game data. |
| Marketing screenshots (`static/site/*.jpg`) | A separate simulated team ("Harbor State") run in a scratch copy on 2026-11-17 | Only the images are in the repo; no real players, customers or MLB names appear. |

## Candidate sources looked at, not used (Dec 2026)
For summer and prior-school lines on opponents' newcomers. None is read by the app.
- **MLB Stats API, summer leagues** (`statsapi.mlb.com`, sportId 22): the MLB Draft League (leagueId 5536) and Appalachian League
  (120) game feeds carry full pitch tracking (pitch type, velocity, spin, movement, extension, location, exit velocity); the Cape Cod
  League (565) has pitch-by-pitch calls and counts but no tracking, plus season stats. Each player's college is on his record
  (`hydrate=education`). The feeds carry MLB Advanced Media's copyright notice pointing to `gdx.mlb.com/components/copyright.txt`.
  On hold (owner, Dec 2026) until commercial use is cleared with MLB or the attorney (same question as the draft results above).
- **West Coast League**: Trackman in every park, but the data goes to players, teams and MLB clubs through a vendor portal; only
  weekly leaderboard posts are public. Season stats on the league site.
- **Northwoods League**: no public tracking found; season stats on the league site.
- **Prep Baseball's Draft League analytics portal**: public, but a third party's product; not to be scraped.
- **Junior colleges**: California (CCCAA) and the Northwest (NWAC) publish stats and play-by-play on PrestoSports pages, but both
  sites turn away automated requests (checked 2026-12-09); the NJCAA's site is an app that loads in the browser. Not read. The
  clean route is the associations' permission or a data feed.

## Private test data (never in the repo or the product)
- MLB hitter seasons (Soto 2025; Alvarez, Crow-Armstrong, Schwarber, Murakami, Freeman, Witt, Arraez, Riley, Pérez, Tovar 2026) used to test the Swing Decision Rating on 2026-11-17.
- 22 MLB pitchers (2026) used to test Stuff+, Location+, arm angle and xwOBA on 2026-11-17.
- Decision: real MLB players are NOT put into the demo until commercial use of Savant data is cleared.
- Decision (2026-11-18): renamed real MLB games (e.g. the Brewers' last 56) are also kept out of the demo; renaming players doesn't change where the data came from. The demo season is simulated instead.
- Decision (2026-11-20): Biola and Long Beach State real seasons are NOT used as demo programs. They are loaded as their own program accounts (2023–2026 box scores and roster numbers), visible only to their own staff. The public demo stays simulated.

## Removed
- `data/mlb_swing_take_2026.csv` (raw Savant swing/take leaderboard) was committed by mistake on 2026-11-17 and deleted from GitHub the same day. Code no longer reads it.
- Real MLB player names in the Swing Decision Rating note (`templates/beta_hitter.html`) replaced with a generic description on 2026-11-17.
- Roster headshots for Biola and Long Beach State (2026-11-21): scraped, then removed before upload; never deployed.
- Roster headshots (2026-12-03): replaced by links to the school's own image for Biola, Long Beach State and the 14 opponents; no image files in the repo.

## Plan for the xBA table
1. Treat the MLB-fitted table as a kick start only ("beta calibration").
2. Collect tracked balls with outcome tags (PR_Single/Double/Triple/HomeRun/Out) from our own Trackman and FullSwing data.
3. Once there are a few thousand tracked balls, blend, then replace the table with one fitted only to our own data.
4. Retire the MLB-fitted version completely and note the date.

## Rules until then
- Never ship MLB's own per-ball xBA values or the raw Savant CSV.
- Do not commit raw third-party data to the GitHub repo. Derived numbers (fitted weights, smoothed tables) only. (School-published box scores and roster lines for a program's own account are stored parsed; see the table above.)
- Use generic wording in the product ("expected batting average"). Avoid "Statcast" or "Baseball Savant" branding and anything implying MLB endorsement.
- Keep the fit reproducible: the same exit-velocity / launch-angle kernel smoothing, so a table from our own data can drop in as a replacement.

## Before charging (to-do)
- [ ] Read MLB's Terms of Use and the Baseball Savant page: any restriction on commercial use of derived models?
- [ ] Read Trackman's data terms: can program data be processed and shown in a paid product?
- [ ] Read Full Swing's data terms (same question).
- [ ] Confirm sources and usage rights for percentile benchmarks, headshots and logos.
- [ ] School athletics box scores and rosters (Sidearm sites): OK to show a program's own published stats in a paid product? Get each program's written OK.
- [ ] Opponent season stats and rosters (scouting reports): OK to show other schools' published stats to their opponents in a paid product?
- [ ] Athlete-data privacy: consent, minors (high school), who can see what.
- [ ] Short consult with an IP attorney with the actual product in hand.
- [ ] Replace the MLB-fitted xBA table with one fitted to our own data (or an openly licensed dataset).
