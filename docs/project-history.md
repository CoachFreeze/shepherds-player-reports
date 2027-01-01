# Dugout Tracer: how we got here (decisions and features)

Built over Sept–Nov 2026 in a Claude chat, then moved to Claude Code. Read this with `CLAUDE.md` before changing anything.

## What the product is
Baseball Savant-style player, team and game pages for college programs, built from the program's own Trackman
uploads (Full Swing is used only by the separate Shepherds training program, never in Dugout Tracer's product or marketing), plus official box scores from the program's athletics site. Programs today: Long Beach State (D1), Biola University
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
  When the site has no upcoming schedule, the coach uploads one (Excel, CSV or PDF; photos are not accepted) or
  types it in; saving a schedule re-reads the opponents on it.
- Schedule scouting for programs set up before the onramp (Dec 2026, `onramp.scout`, Biola and Long Beach State): when their head coach
  uploads a season schedule, the app commits `data/onramp/scouting/requests/<program>.json` and the same workflow reads the opponents
  on it: logos from the program's own schedule page (also filed under the uploaded spellings, matched to the site's games by date, e.g.
  "Stanford" = "Stanford University"), each opponent's site from the schedule page's links, then last season's stats and roster.
  `data/sources.json` is left alone. Results in `data/onramp/scouting/<program>.json`. Some athletics sites' bot protection turns away a
  share of requests with a 403, so `sidearm.fetch` retries a 403 (not a 404).
- Postseason opponents (Dec 2026, `onramp.refresh_schedule`, run by the twice-daily `scrape.yml` as `python -m onramp --schedules`): each
  program with a schedule on file has its site's upcoming schedule read again. A schedule read from the site is replaced by the site's;
  one the coach uploaded or edited (`edited` in the file) keeps every game and only gains real games the site lists after the coach's last
  real game, each replacing the nearest placeholder ("NCAA Division II Baseball Regionals", "PacWest Championship", "TBA") within two
  weeks. New opponents are found from the schedule's links, added to `data/opponent_sites.json` and scouted in the same run.
  Programs with no schedule on file (Long Beach State) are skipped. Tested by replaying Point Loma's 2026 run (conference tournament to the
  D2 finals): 12 games added, all four placeholders replaced.
  The NCAA bracket on ncaa.com was looked at (2026-12-03) and not used: the page draws the bracket from an internal data feed, its public
  print version is a PDF of the eight-team finals only, and it says "No commercial use without the NCAA's written permission". Team sites
  post their playoff opponents within a day of selection anyway.

- Home fields (Dec 2026, `ballparks.py`, `data/ballparks.json`): hitter spray charts are drawn on the hitter's home field: his own
  program's, or for a scouted opponent hitter, that school's. A field is the five distances a school publishes (LF line, LCF, CF, RCF,
  RF line) and the wall is a smooth curve through them; with none on file the standard 330/375/400/375/330 field is used. Head coaches
  set their own on Appearance Settings; staff set an opponent's on its Scouting dashboard ("home field"), shared by every program that
  scouts that school. Long Beach State is seeded (335/380/395/380/330, from the 2016 Blair Field renovation).
  Trace tool (`templates/field_trace.html`, `ballparks.from_trace`): staff click home plate and the base of the wall pole to pole on
  USDA NAIP aerial photos (public domain, from USGS's image service; Leaflet is vendored in static/vendor). The wall is stored as one
  distance per degree (-45..45, angles measured from the line between the poles, scaled so the poles sit at 45) plus the clicks, so
  notches and odd corners show on the spray charts; typed-in distances it replaces are kept as 'pub' for comparison. "Try
  OpenStreetMap" loads a mapped leisure=pitch outline (Overpass; ODbL, credited) as a starting trace to check and adjust.
  Not Google Maps: its terms forbid copying or tracing its imagery.
  Typed-in numbers within 15 ft of a traced field (`ballparks.NUDGE`) correct the trace instead of replacing it: the difference at
  each of the five points is spread linearly between them. The first two live traces (Long Beach State, Biola) were overwritten by a
  typed save of the same numbers seconds later; `data/ballparks_recovered.json` (read from the deployed code) restores them while the
  saved field's numbers stay within 15 ft of them.
- Season report tabs (Dec 2026): the opponent season report was one long page. It is now five tabs at their own addresses
  (`/team/<program>/scouting/season/<team>[/pitching|/hitting|/roster|/defense]`, `app.SEASON_TABS`), with a sticky tab bar:
  Overview (record and team numbers, an at-a-glance card of likely starters, best returning bats and turnover, games, umpires,
  what stands out, tracked pitches), Pitching (staff by role, usage, who's been pitching lately, times through the order,
  returning pitchers), Hitting (offensive approach: `oppscout.approach` reads from where their running, bunting, power, walk,
  strikeout and HBP rates rank, only in the top or bottom third, plus which returners run and bunt; hot and cold bats; returning
  hitters), Roster (returners at a glance, handedness, newcomers, who's gone) and Defense & positioning (`oppscout.defense`:
  fielding ranks, each catcher's steals allowed, caught stealing and passed balls, who made the errors; then the spray zones,
  all returning hitters together and one card per hitter, departed hitters folded away). The old `/spray` address redirects to the
  Defense tab, and a staff "Your call" returns to the tab the player is on.
- Player profiles on the season report (Dec 2026, `scoutprofile.py`, `templates/_scout_profile.html`, route
  `/team/<program>/scouting/season/<team>/player/<h|p>/<key>`): tapping any returning player's name (Pitching, Hitting, Roster,
  Defense tabs, the overview's starters and best bats) opens a pop-up that merges everything we hold on him: his school's stat
  lines (this spring and last), recent form, his line against us over every spring of our box scores (`oppscout.vs_career`), his
  box-score spray zones, and the pitches our TrackMan caught when he faced us in a game or scrimmage (`scoutplan` hitter and
  pitcher reports: exit velocity, swing decisions, arsenal and velocity, count tendencies). Reads are sorted into Strengths (what
  makes him dangerous to us), How to attack him / How to hit him, and Tendencies, each marked Box or Tracked; tracked tiles show
  their sample size. The owner asked for the tracked data and the box scores to read as one picture of the same players, and for
  no profiles of players who are gone: gone and likely-gone players get none (404). Tracked players not on their stat sheet
  (fall newcomers) get a tracked-only profile, matched to the new roster when it's posted. Nothing is stored for a profile: each
  source is read as it stands, so a new upload, a game against them or a scraped box score shows up the next time it opens and
  carries into later seasons. School names typed in uploads now also match with filler words dropped ("San Diego Univ." ->
  San Diego, `oppscout.team_for`), so tracked games reach the right team without an exact name. The tracked dashboard links back
  to the season report.
- Box-score spray zones for opponents (Dec 2026, `boxspray.py`, the season report's Defense & positioning tab): each of an
  opponent's hitters gets a field split into five infield sections, five outfield sections and the area in front of the plate,
  each shaded and labeled with its share of his balls in play (tap a section for its count and results), plus left/center/right
  and pull splits. Not dots: the owner asked for sections, since a box score names a zone or fielder, not a spot. The infield is
  drawn larger than scale so its sections can be read. Balls come from the opponent's own box scores (`scrapers/opponents.py`
  keeps each game's balls in play as codes on its 'usage' entry, 'b': [[batter, 'RES BB ZONE FLD DEPTH']]; never the play text)
  and, for games its site didn't give, from the box scores of programs in the app that played it. Games stored before this are
  re-read for their balls at most OPP_BALLS_REREAD (default 250) a run across all teams, and box scores stop being read OPP_BOX_MINUTES (default 18; 22 left too little time for the remaining teams' stats and rosters, Dec 7) into the run, teams with the least data first (a box score a site lists twice is read and stored once, Dec 7), so the scrape always reaches its commit inside the job's 40 minutes; the first seasons fill in over a few
  runs. About 96% of balls in play in our own box scores get a section; the rest (a bunt single, "homered" with no field named)
  are counted as unplaced.
- Spray chart results (Dec 2026): hitter spray charts color each ball by its result (out, 1B, 2B, 3B, HR, error) when at least half
  the balls in play carry one, with a toggle back to exit velocity, a tally line and the result in the tap/hover tooltip.

## Stats methods
- WAR: rebuilt from NW Baseball Stats' leaderboards. pWAR = IP/9 × [(repl FIP − FIP)/9.5 + 0.010 × GS/G]; oWAR =
  [(wOBA − lg wOBA)/1.25 × PA + position runs + 20 runs/600 PA]/9.5. Spring games only (Jan 1–Jun 30).
- Win probability: Markov half-inning model from the league's own PA outcome rates (per level for box scores), walk-offs,
  extra innings, 7-inning games. WPA credited to batter (+) and pitcher (−). Swings are shown as a gain for whichever team
  benefited, in that team's color.
- Run environment: `runenv.py` from tracked games; box-score levels measured from every loaded game at that level.
- Umpire run impact (Dec 2026, `umpire.py`): each missed call is worth the change in the batter's expected runs between the count
  the right call would have made and the count the umpire made (ball four or strike three counts the most). Count values come from a
  count-by-count Markov model fitted to every tracked college pitch in the app (ball / strike / foul / in play shares per count, pulled
  toward the all-count mix; ball-in-play value from tagged results with linear weights). No MLB per-count tables. Count only, not bases
  and outs. Each miss is also put on its nearest edge (high, low, inside or outside for that batter's side), and an umpire's edges become
  plain tendencies ("gives the low strike") after 2+ games. Staff can enter the plate umpire for upcoming games on the season scouting
  report (`data/series_umpires.json`); his record then shows there and on the printed sheet.

## Decisions to respect
- Persistent disk (Dec 2026, Starter plan): the app's data is on a 1 GB Render disk at /var/data. `store.sync_data_dir` runs at every
  start with a three-way check per file (the last agreed version is kept in /var/data/.repo_sync.json): missing on the disk -> copied;
  changed in the repo only -> the repo's (scheduled jobs' schedule updates, data fixes in commits); changed on the disk -> kept (a
  save is never overwritten; a change on both sides is logged). GitHub backup stays on; `render.yaml`'s `buildFilter.ignoredPaths`
  lists the app's own data so its backup commits don't redeploy. Don't go back to a one-time seed list: it missed schedules, seasons,
  plans, shares and logos. New app-written data under a new folder should be added to `ignoredPaths`.
- Schedule seasons (Dec 2026, owner's request; `app._sched_seasons`): the Schedule page shows one season, a spring year, with the fall ball
  before it (July-December) folded into a "Fall ball" section below the spring games. It opens on the newest season with spring games or
  a spring schedule on file (never past `onramp.season_now()`), so the 2026 season stays up, marked final, until the 2027 schedule is
  uploaded; then 2027 is the default and 2026 moves to "Archived Seasons" (`?view=archive`, one card per season, `?season=YYYY` to open).
  This is separate from the app-wide season picker (`season.py`, Jan 1 start dates), which the other team pages still use.
- Demo size (Dec 2026, owner's choice): Demo University's spring is 25 games (seven weekend series every other weekend, February to
  May, plus four Tuesdays) against six invented schools, with six umpires; `gen_demo_games.py` makes it. Every demo page reads all of
  its pitches on a small server, so don't grow it back: 56 games cost about 65 MB of memory and doubled the first load of Team Home
  and the pitcher pages. The fall live at-bats (`gen_demo.py`) are unchanged.
- Licensing rules: see `docs/data-sources-and-licensing.md`. No raw Savant data in the repo, no MLB branding, no real players in
  the demo, no player photo files stored for scraped programs.
- Roster headshots (Dec 2026, owner's choice "link, don't store"): for Biola, Long Beach State and the opponents, only the
  photo's address on the school's own site is kept; pages load the image from there (`boxscores.photo_for`, `oppscout`).
  An uploaded profile photo always wins. Players without a school photo keep the initials/number/logo fallback.
- Fall games (Jul–Dec) never count toward a record, run differential or spring stats.
- Class years are shown everywhere as the graduation year ("2027 Grad"), via `classyear.grad_label` (Dec 2026). Rosters and
  the profile edit form still take Fr/So/Jr/Sr/Gr; a typed graduation year wins. A Sr or Gr in the 2026-27 school year is 2027.
- "Dugout Tracer" branding: the marketing pages (marketing.py) carry the full brand. Inside the app it is slow-played on purpose
  (owner's choice, Dec 2026): only a small one-color gray mark (`static/site/brand/logo_mono_nav.svg`) at the bottom of every page,
  added by `brand_footer` in app.py. Keep it one color and quiet. Since Dec 2026 the product is called Dugout Tracer everywhere (see the rename entry below).
- Design: every page uses the shared `_page_hero.html` and team theme colors; text and markers on charts are HTML, not
  stretched SVG text.
- Speed (Dec 2026): Render runs one gunicorn process with 8 threads (Starter since Dec 2026, earlier Free: 512 MB either way, so a second process
  only doubled memory and caches). Heavy results go through `cache.memo` (dropped when any data file changes); keep cached values
  small and never change them in place (Schedule uses `gamereport.summaries`, not the pitch rows). `outings.load` keeps each parsed
  file (pickled, about 23 MB for Biola) until it changes on disk and hands every caller its own copy. Opponent logos from the school
  library link straight to `/school-logo` or `/school-mark`, so the browser fetches each school once for every page.

- Scouting season reports, who's back (Dec 2026): a player is marked gone when he signed after the MLB draft (`data/draft`), when
  another school's later roster lists this opponent as his Previous School, or when his name turns up on exactly one other roster we
  read with nothing on the roster lines disagreeing (`oppscout.transferred`). Every departure carries a reason line. A coach's own call
  ("He's gone" / "He's back", `scoutstatus.py`, `data/scout_status.json`, per program, opponent and season) outranks all of it.
  Ideas borrowed (not data) from nwbaseballstats.com, which keeps a portal list and manual overrides. Pitchers' hot/cold now comes from
  their last two outings (combined ERA 2.00 or better / 7.00 or worse) and an idle flag after 14 days, read from the daily stat
  snapshots; times through the order come from the program's own play-by-play against that opponent.
- Product priorities (owner, 2026-12-04): Dugout Tracer aims to be excellent at four things, in this order: (1) opponent prep, a
  coach ready for the weekend series, ending in a printable sheet; (2) player development, reports that show each player's positive
  and negative trends; (3) own-roster decisions, mainly own staff workload (goes hand in hand with 1; a lineup helper was tried and dropped); (4) reliable data from
  the athletics site with no data entry. New analytics fold into these as a line of context rather than standing alone (expected
  record and schedule strength are one card; playoff odds were dropped).
- Pitcher usage on season reports (Dec 2026): `scrapers/opponents.py` reads each opponent's box scores (pitching lines only: outs,
  pitches, ER, batters faced, decision; the first pitcher listed started) into `usage` in `data/opponents/<team>.json`, both the
  older "Team - Pitching Stats" layout and the newer one labelled with the team name (no decisions there, so saves come from
  season stats). `oppscout.pitcher_usage` groups games into weekend series (2+ games vs one team starting Fri-Sun, numbered as
  played, G4+ for a fourth) and shows their last weekend's starters, each starter's games, innings, pitches and rest, openers
  (under three innings a start) and the bullpen's workload; in season, relievers with 30+ pitches on the latest day or 50+ over
  three days are marked doubtful. Scouting tags pull small samples toward the average before ranking (`oppscout._shrunk`).
- Printable scouting sheet (Dec 2026): `/team/<program>/scouting/season/<team>/sheet` (`team_scouting_sheet`, linked from the season
  report). One letter page: their last weekend's starters, returning starters and bullpen (from box scores, else season roles),
  the returning lineup by plate appearances, team strengths and soft spots, and note lines. Each player carries a one-line plan
  from his scouting tags (`oppscout.ATTACK_H` / `ATTACK_P`). The Dugout Tracer mark sits inside the page so it prints on one sheet.
- Conference vs nonconference on the Scouting tab (Dec 2026): `data/sources.json` carries each program's `conf`; an opponent whose
  `conf` (data/opponent_sites.json, copied into data/opponents/<team>.json by the scraper) matches is a conference opponent
  (`oppscout.upcoming` 'in_conf'). The page splits the two groups, soonest first, with a conference pill on each card and a team-color
  bar on conference cards. Every member of a program's own conference must have `conf` filled in; an opponent with no conf counts as
  nonconference. Programs set up by the onramp have no conf yet, so their page keeps one "Upcoming opponents" list.
  Realignment (checked 2026-12-04): California Baptist, Sacramento State and Utah Valley joined the Big West on 2026-07-01 (baseball
  from 2027; their 2026 conference records were WAC, kept in opponent_sites.json `conf_was`). UC Davis and Hawai'i left for the
  Mountain West the same day. UC San Diego and UC Santa Barbara play spring 2027 in the Big West, then move to the WCC on 2027-07-01:
  update their `conf` before the 2028 season.
- **Address and brand home (Dec 2026).** The app is served at `dugouttracer.shepherdsbaseball.org`, a subdomain of the Shepherds
  Baseball ministry site (Squarespace), and the marketing site is public. The old onrender.com address redirects there. Dugout Tracer
  is presented as "a product of Shepherds Baseball"; see `DEPLOY.md` section 5.
- **Plans (Dec 2026).** Three tiers, Clubhouse $795, Gameday $1,495 and Front Office $1,995 per year (after one day as a single
  "Pro" plan). What each unlocks is defined once in `plans.PLANS` and read by both the app's gates and the site's comparison table.
  Gates only bite when `DUGOUT_TRACER_ENFORCE_PLANS=on`; until then every program has everything. Gated: games pages (`games`), tracked
  scouting (`scouting`), season reports, the sheet and roster calls (`season_reports`), catchers (`catching`), Team Home's bullpen board
  (`gameday`, applied after the Team Home cache), WAR/WPA columns and coach insights (`advanced`). Self-signup trials last 14 days.
  Payment (card and invoice) is planned through Stripe once the company is formed; see `docs/pricing-research.md`.
- **Pitch counts and opponents' pitch calling (Dec 2026).** Each outing report's Pitch Log shows the count (balls-strikes before
  the pitch; two-strike counts in bold), from the CSV's Balls and Strikes columns. From tagged opposing pitches (the `opp-*` outing
  files of the viewing program only), `scouting.calling` builds the opponent's pitch calling by count in the catcher page's format
  (`_catcher_calling.html`, worded through `_opp_calling.html`): fastball/breaking/offspeed share by count band against every other
  opponent the program has tracked, leans tagged at 90% with at least 30 pitches. Shown on the tracked scouting dashboard, the season
  report's Pitching tab and, from 20 tagged pitches, each pitcher's pop-up profile. Built on each request, nothing stored.
- **Team identity (Dec 2026).** `identity.py` grades a season in ten categories (offense, power, contact, discipline, run game,
  run prevention, strikeouts, strike throwing, staff depth, defense) by percentile against the same-level team-seasons in
  `data/opponents/` (leaving out the season being graded), with a label from the best hitting and pitching categories, strength and
  concern chips, returning production and short written reads. Own wording and layout, inspired by NWBB Stats' team identity tab.
  Top of Season Stats for the program's own season (`build`, from its box scores, 10+ spring games; what worked, focus areas, next
  step; returning production once the spring is over, seniors and grad students counted as leaving until the next roster is up) and
  the season report's Overview tab for an opponent (`for_opponent`, from its stat sheet; what makes them dangerous, where to attack
  them; returning production from the Roster tab's statuses). `boxscores.save_season` now keeps only the season's own spring
  games (January through June; fall never counts) and skips a season with none: Long Beach State's 2027 page had served five May 2026 games.
- **Profiles default to the season (Dec 2026).** Once a program has a second season (`season.py`; default start every January 1), a
  pitcher or hitter profile with no date range asked for opens on the season picked in the team season picker (default: the current
  one), or the player's latest season if he has no data there. The date bar offers one button per season he has data in, then the
  last 7 / 30 days; "All" is gone, because programs care about spring and fall stays one click away. Opponents' tracked profiles
  keep every season together.
- **One name: Dugout Tracer (Dec 2026).** The owner retired the product's old working name. Every page, message, report logo, bot
  name (the scraper's user agent, the data commits' author) and doc now says Dugout Tracer; the old wordmark PNG is gone and reports
  use `static/site/brand/logo_light_full.svg` (reports saved before then get it swapped in when served). Environment settings are
  `DUGOUT_TRACER_<NAME>` through `settings.py`, which also reads the old prefix: the Render service keeps its variables under it
  on purpose (owner's choice: users never see them), so that fallback stays. Daily backups are named `dugout-tracer-<date>.zip` and kept by date.
- **Season Stats on profiles (Dec 2026).** Our pitchers' and hitters' profiles open with a back-of-the-baseball-card line for the
  spring being shown (`cardstats.py`, above Coach Insights): the season button picked in the profile's date bar, else the team season
  picker. Spring only (January 1 to June 30). Programs with box scores use the official lines; others (the demo) add up tracked games
  and scrimmages, which have no earned runs, decisions, saves or steals, so those columns are left out and RA9 stands in for ERA.
  Long Beach State's box scores carry no pitcher decisions, so W, L and SV are left out there rather than shown as 0-0.
- **ISO on the Hitters page (Dec 2026).** Isolated power (SLG minus AVG, from tagged results) is a Key Metric option
  (`team.HIT_CATALOG['iso']`, computed in `hitting.hitter_stats`), on by default and added to Biola's, Long Beach State's and
  UCLA's saved choices after xBA. The stat sheet keeps its one ISO column from the advanced stats. The Season Stats card shows ISO too.
- **Tendencies from play-by-play (Dec 2026).** The opponent box-score pass now keeps each game's play-by-play as codes
  (`pbpscout.from_raw`, stored as the game's `x`; no play text): every plate appearance's count and pitch sequence where the site
  logs it, base-out state and score margin, plus steals, pickoffs, wild pitches, lineups and relief entries. A sixth season-report
  tab, Tendencies, reads it against the level's league rates (`pbpscout.baseline`): what stands out, hitters' approach (first-pitch
  swings, pitches per plate appearance, two-strike and three-ball counts), pitchers' counts (first-pitch strikes, putaway), the
  running game (who runs, and running on their batteries), bunting, batting order and pinch hitters, and bullpen roles (closer,
  late and close, long relief, mop-up, middle). Each returning player's pop-up adds a Counts row (25+ plate appearances or 40+
  batters faced). Who controls the running game: each pitcher's and catcher's steal chances (a runner on first with second open,
  or on second with third open), tries per 100 chances, steals, caught stealing, pickoffs (pitchers) and passed balls (catchers),
  and runs saved on the bases against a league battery with the same chances (+0.2 a steal, -0.45 a runner thrown out or picked
  off); catchers are credited with the games they started. Stored games are re-read up to 800 per run, so the backfill takes several scheduled runs.
  Fixed on the way: steals "on a failed pickoff attempt" were skipped, so Long Beach State's 2026 steals and the win-probability
  base states were short.
- **Transfers' stats at their previous school (Dec 2026).** On a season report's Roster tab, each transfer on the opponent's new
  roster shows his last two springs at the school its Previous School column names (`priorschool.lines`): batting line, K and BB
  rates, or innings, ERA, games and starts. Schools we already read as opponents are used as they are; other 4-year schools are
  listed in `data/prior_sites.json` (89 at first, from the transfers on posted 2027 rosters) and read by `scrapers/prior.py` into
  `data/prior/<key>.json`, only after the site's roster page names that school, and only the springs a transfer needs (a finished
  spring once). Entries like "Saddleback / UC Riverside" or "Edmonds + Gonzaga" are split and each school looked up. Junior colleges
  are not read: the California (CCCAA) and Northwest (NWAC) stat sites turn away automated requests, and the NJCAA's is an app that
  loads in the browser. MLB's summer-league data is on hold until its commercial use is cleared (owner, Dec 2026).
- **Search and link previews (Dec 2026).** The public pages each carry their own search description and canonical address
  (`marketing.PAGES`, on `CANONICAL_HOST`), link-preview tags with a 1200x630 card (`static/site/share.jpg`: the logo, the headline and
  a screenshot of the simulated team) and a phone home-screen icon. `/robots.txt` and `/sitemap.xml` list the public pages, and shut
  everything out while `SITE_PUBLIC` is off. The home page describes the organization and product for search engines (JSON-LD); the
  trial-ended page is kept out of search. Pages behind the login were never visible to search engines; shared player links keep
  their noindex header.
- **Pilot schools and Coming Soon plans (Dec 2026).** The home and plans pages carry a section seeking 2–3 more college programs
  to pilot Dugout Tracer through the 2027 season at no cost (a $2,400+ value), with a Founder School discount for those who come on
  for fall 2027 (`marketing.PILOT`; `PILOT_OPEN = False` takes it down). Its button opens sign-up with an "Apply to be a 2027 pilot
  school" box ticked; applicants are saved with `pilot_request` and tagged "Pilot applicant" on the admin Activity page. The three
  plan tiers' buttons say Coming Soon (`marketing.PLAN_SIGNUPS_OPEN`); the free trial stays open. Pilot schools are hand-picked by the
  owner: the admin Activity page's **Make pilot school** button gives a signed-up program full access through June 30, 2027
  (`plans.make_pilot_school`, flag `pilot_school`; Undo puts its trial back). The Founder School discount is 30% off from fall 2027.
- **Prices raised $500 (Dec 2026).** Clubhouse $1,295, Gameday $1,995, Front Office $2,495 per year (`marketing.PRICES`).
- **Pilot program front and center (Dec 2026).** The home page's hero opens with a "Now selecting" badge and the pilot's
  apply button (the free trial becomes a link below it), and the pilot has its own page, `/welcome/pilot` (Pilot in the top menu after
  Features and Plans, and in the footer): who does what, the steps, the Founder School price table (`marketing.founder_prices`) and
  questions, all from `marketing.PILOT_PAGE`, in step with `docs/pilot-school-agreement.md`. With `PILOT_OPEN = False` the hero goes back
  to the trial, the menu link goes, and the page redirects to Plans.
- **Shepherds' data stays with the Shepherds (Dec 2026).** A hitter's name was matched against every program's roster, so a
  Shepherds summer hitter (Full Swing exports) who is on a college roster showed up under that college: Carter Walsh's summer
  sessions were on Northwest Nazarene's team page (Personal Bests), and Ryan Han's and Reagan Samples' Shepherds sessions were
  merged into their Biola hitter pages. Now a hitter is matched only on his own program's roster, and hitters are kept one per name
  per program (`hitting._key_by_name`): the college keeps the plain address, the Shepherds' copy is `slug--shepherds` (admin only).
  Owner's rule: no data crosses over from the Shepherds' Full Swing exports, or between programs.
- **Pilot schools added to the site automatically (Dec 2026).** Make pilot school on the admin Activity page also puts the school,
  with its logo, on the website's Pilot page and the Home and Plans pilot sections (`marketing.pilot_schools()`: `PILOT_SCHOOLS`
  plus every program flagged `flag_pilot_school`). A **Hide from website** button there (`site_hide`) keeps one off until it gives
  permission, as the Pilot School Agreement requires.
- **Live setup progress bar (Dec 2026).** A new coach's setup page (`/team/<program>/setup`) shows a bar with what is being read
  (site, roster, each of the last four springs, each scheduled opponent), a percentage and "About N minutes left", updated every
  15 seconds. The onramp run (GitHub Actions) posts its progress to `progress/<program>.json` on the `setup-progress` branch
  (`onramp._post_progress`, at most every 20 s, with the workflow's own token), so nothing redeploys; the app reads it back
  (`onramp.progress_view`, cached 12 s). Before the first report, or in a local run, the bar follows the clock. Estimates
  (`onramp.EST`) are per step and adjusted to the run's own pace; the bar never moves backwards.
- **Tab icon on every page (Dec 2026).** Only the marketing pages and All Teams set an icon, and `/favicon.ico` didn't exist, so the
  tab icon came and went between pages. Now `app.favicon_tags` adds the icon tags to every HTML page that has none, `/favicon.ico`
  serves `static/site/brand/favicon.ico`, and the icon is the mark on a green rounded square (`favicon.svg`), so its cream ring
  doesn't vanish on a light tab bar.
- **Box scores that don't name the program (Dec 2026).** A box score's side was ours only when a team label held one of the
  program's names; otherwise the parser assumed we were home. Northwest Nazarene's own box scores sometimes label it "NNU", "NNU-BB"
  or "Nighthawks", so in 12 games (Mar 15-16 and May 11, 2024; Feb 5-7 and Apr 24-25, 2026) the opponent's lines were stored as NNU's
  and the opponent showed as NNU itself. Now: when no label matches, `boxscores.parse_game(known=...)` picks the side whose players
  are the program's (its roster and its other games that season; `scrapers.run._settle_sides`), and a game still unsure is marked
  `side: 'guess'`. Each game's opponent is named as the program's schedule page names it (`_schedule_names`). Onramp learns home
  cities only from games a label settled ("los angeles" had become an NNU home city). The 12 games were swapped back by hand; all
  four NNU springs now add up to the records on its site.
- **Logos for past seasons' opponents (Dec 2026).** Setup read logos only from the two newest schedule pages, and before any box
  score was stored, so opponents met only in earlier springs (Northwest Nazarene: Stanislaus State, Chico State, Tampa, ...) had none,
  nor did the box scores' own spellings ("Central Wash.", "WOU BB"). Setup now reads each past season's logos right after its box
  scores. NNU's known spellings were added to the library by hand; the rest come with a full scrape of its 2023-2026 seasons.
  The scrape that ran before the side fix had taught the library "nnu" (Cal State LA's logo) and "nighthawks" (MSU Billings');
  both were removed, and `update_logos` never takes a box-score label holding the program's own name as an opponent's spelling.
- **Opponent pass time budget (Dec 2026).** With Northwest Nazarene's opponents added (~120 teams), `scrapers.opponents` outran its
  28-minute workflow step and was cut off mid-team. It now stops cleanly at `OPP_MINUTES` (24) and reads teams in order of when it
  last read them (`data/opponents/.read_order`, never read first), so a run that runs out of time leaves different teams each time
  and the next run starts with them.
- **Where you stand: division and conference benchmarks (Dec 2026).** A "Where you stand" panel tops Season Stats and each
  season report's Overview tab (`benchmark.py`, `templates/_standing.html`): the record, its place by win % among the level's
  teams, the conference standing, and 20 team stats (results, hitting, pitching and defense), each with a percentile among the
  level's teams (1st to 99th, higher always better) and a place in the conference ("2nd of 12"). The pool is every team-season we
  hold at that level: each conference's own season stats page (`scrapers/conferences.py`, `data/conferences.json`, read in the
  scheduled scrape), then scheduled opponents' stat sheets, then a set-up program's own box scores (spring only), which replace its
  conference row and use the school's own record line. Every D2 and D1 baseball conference is in `data/conferences.json`; 45 read
  (19 D2, 26 D1: about 230 D2 and 275 D1 teams for 2026). Not read, each with its reason in the file: the Big West and WAC (turn
  away automated requests), G-MAC and Gulf South (drop or time out automated requests), CIAA and MEAC (no baseball stats page)
  and SEC (not a Sidearm site); their teams on a schedule come from their own sites. The Mountain West posts no baseball stats on
  its own site either, so its entry lists its 9 members' sites (`members`, with the springs each played in it) and each member's
  own stats page gives its team row (`scrapers.conferences._members`; at least 3 must read). Tested here on UNLV; the scheduled
  scrape reads the rest from GitHub's runners. New Mexico, San Diego State and San José State run WMT Digital sites, where a
  spring's stats page is `/stats/season/2026` (or `/stats/season/2025-26`), framing WMT Stats; `sidearm.stats_page` tries
  those after Sidearm's `/stats/2026`, so all 9 members read (Dec 2026). A finished spring is read once; the spring under way twice a day. Teams are matched across sources by name less
  "University"/"College" and within the same conference (`benchmark._k`); the pool is kept 10 minutes. The conference sites were
  first tested from GitHub's runners (a temporary workflow, removed), since this environment allows at most 20 new hosts per change. NNU's conference set to GNAC, and 11 opponents NNU's setup added with no level or conference got
  theirs; setup now takes an opponent's conference and level from the conference pages when it is on one (`benchmark.conference_of`).
 The "#4" a program's own schedule page prints in front of an opponent is
  kept instead of dropped (`ranks.py`, `data/ranks/<program>/<year>.json`; `sidearm.schedule_games` reads it as `rank`). Read for
  every season the scrape reads (`scrapers.run.update_ranks`), at setup, and twice a day in the spring with the schedule refresh, so
  a played game keeps the rank the opponent held that day and an upcoming game shows the newest one. A "#3" on a conference
  tournament or NCAA game is the bracket seed, so those are skipped (`ranks.SEEDED`). Shown as a badge before the opponent's name
  on the Schedule, Team Home's upcoming games, the Scouting tab cards and a season report's upcoming games. NNU's 2023-2025
  regular-season ranks were filled from the names stored before the Dec 14 cleaning; the next full read fills the rest.
- **Clean opponent names from schedule pages (Dec 2026).** Schedule pages decorate names with ranks, seeds and doubleheader marks
  ("#4 Point Loma (DH)", "1-seed Tampa"), so one opponent showed under several names. `_schedule_names` now cleans each name
  (`schedule._clean_opp`, which also drops seeds) and `scrapers.run.same_team` gives each opponent one spelling per season, treating
  names with the same library logo as one team. `update_logos` learns the clean name too. NNU's 2023-2026 files were cleaned in place.
  A team started just before 24 minutes could still run past 28 on a slow site (UCLA's stats pages took over 5 minutes on Dec 10),
  so no request starts after a hard stop 2 minutes later (`sidearm.DEADLINE`, `OPP_HARD_MINUTES`); a team cut off there keeps its
  stored copy, goes first next run and doesn't fail the step. Queued runs check out the newest `main`, and the commit step keeps
  the run's own copy when main changed the same file (two runs started a minute apart clashed on Dec 9).
- **Opponent files in memory (Dec 2026).** Every opponent file, read, is about 100 MB of the server's 512 MB. `oppscout._load_all`
  lets one thread read them while the others wait, and drops the old copy first: four page requests reloading at once used to
  hold four copies (about 480 MB, the likely cause of the Dec 10 memory restart on Render).
  By Dec 18 the files had grown to about 150 MB read (23 MB on disk, nearly all play-by-play codes), and Render restarted the
  service again. `oppscout._share_strings` keeps one copy of each repeated string (names, results, counts) as the files are read,
  which halves that to about 78 MB with the same results; reading takes about a second longer, once per deploy.
  PR #66 deployed on Dec 19, yet Render restarted the service again on Dec 26, five days after the Dec 21 deploy, with no saves in
  between. Cause: `cache.memo` kept up to 300 page results (half a MB to a few MB each; keys include the day, date ranges and filters)
  and nothing cleared them on a quiet week, and the C allocator never gave freed memory back. Now (`cache.py`) at most 80 results, least
  recently used first out, and one unused for 6 hours is dropped; `memory.py` with `gunicorn.conf.py` (read by gunicorn on its own)
  limits the allocator to 2 pools, gives freed memory back above 360 MB, and above 430 MB after that starts a fresh process once the
  pages in progress finish, before Render's 512 MB limit would kill it. Admin > Save Status shows the memory. Settings:
  `DUGOUT_TRACER_CACHE_ENTRIES`, `DUGOUT_TRACER_TRIM_MB`, `DUGOUT_TRACER_RESTART_MB`.
- **New sign-ups on All Teams right away (Dec 2026).** The admin All Teams page shows a program as soon as a coach signs up for it,
  with no players yet (`_build_groups`), instead of waiting for its first Trackman upload.
- **Current pilot schools on the site (Dec 2026).** Biola University and Long Beach State are shown with their logos as signed up for
  the 2027 pilot: a band near the top of the Pilot page and an "Already in the 2027 pilot" row in the Home and Plans pilot sections
  (`marketing.PILOT_SCHOOLS`; logos from `assets/schools/` through the public `school_logo` route).
- **Brand guide (Dec 2026).** `docs/brand-guide.md`: the mark and logo files in `static/site/brand/`, the site's colors and type,
  components and usage rules.
- **Pilot School Agreement (Dec 2026).** `docs/pilot-school-agreement.md`, a draft for attorney review: the pilot school must have
  a Trackman available for its games and exports and uploads its own CSVs; Dugout Tracer does the rest (setup, scouting data, data
  management, reporting, support). Free through June 30, 2027; Founder School discount 30% off from fall 2027.
  Pilot schools are on Front Office, the highest plan, for the first pilot year (owner, Dec 2026); the Pilot page's lead, step 4
  and FAQ say so (`marketing.PILOT_PAGE`).
- **Public demo, no pilot cap, pilot flyer (Dec 15 2026).** The website's View Demo tab (`/demo`, also in the footer and the login
  page's menu) opens Demo University without a login: the visitor gets a built-in view-only identity (`app.DEMO_GUEST`, not in
  coaches.json, no password), so the demo viewer rules hold (sample program only, nothing saves). Every page a demo viewer opens
  carries a "Sign Up for our Pilot Program" button to the pilot application (`demo_pilot_button`, `_demo_pilot.html`); opening the
  sign-up form leaves the demo. The owner removed the 5-school cap: the site now says it is welcoming pilot programs (no count, no
  "spots left"). `docs/flyer/`: a 5 x 7 in two-sided pilot flyer (front: welcome and what pilot schools get; back: the four pillars
  and a QR code to the home page), built with `node docs/flyer/build.js`.
- **Pilot School Terms and Conditions (Dec 15 2026).** `/welcome/pilot/terms` (`marketing.PILOT_TERMS`, drawn from
  `docs/pilot-school-agreement.md`; keep them in step). Ticking the pilot box on sign-up shows a required "I have read and agree"
  box; the account records `pilot_terms` (the `PILOT_TERMS_VERSION` accepted) and `pilot_terms_at` (UTC time), shown on the admin
  Activity page and in the sign-up email. Bump the version whenever the wording changes. Linked from the pilot page, its FAQ and
  the site footer. Bracketed values in the draft were filled with its suggested defaults (48 hours, two weeks, one business day,
  72 hours, 30 days, 14 days); the liability cap and governing state were left out pending the attorney's review.
- **Limited spots, catching out of beta, print flyer (Dec 17 2026).** The owner asked for "limited spots available" on the pilot
  pages (home page badge, pilot page badge, lead, band and FAQ, sign-up form); still no count. Catching reports are no longer beta:
  no BETA tag on the Catchers tab, pages, tour step, catching page or plans. The flyer is `docs/flyer/draft_c.html` (owner's pick);
  `draft_c_print.pdf` is the printer's copy (5.25 x 7.25 in, 1/8 in bleed, flattened to 600 dpi).
- **"Where you stand" missing on the live site (fixed Dec 17 2026).** `benchmark.py` imports `scrapers/opponents.py` (for team
  names), which imports BeautifulSoup. That package was only in `scrapers/requirements.txt`, so on Render the import failed, the
  page caught it and hid the section. `beautifulsoup4` is now in `requirements.txt`. Test new imports with only `requirements.txt`
  installed (a fresh venv).
- **Season Stats condensed (Dec 17 2026, owner).** A program's own Season Stats now shows Where You Stand, a slimmer Team Identity
  card, then What Worked and Focus Areas as two halves of one card. Removed there (the owner found them redundant with Where You
  Stand): the Report Card, Returning Production, Next Step and the record / run differential / OPS / ERA tiles. Season reports
  keep the Report Card and Returning Production. Section titles are in Title Case (not all caps) in `_standing.html` and
  `_identity.html`, so season reports get the same look.
- **Season Stats: Defense tab replaces Games (Dec 17 2026, owner).** The Schedule already lists every game with its box score
  and the run differential chart, so the Games tab is gone (`?view=games` redirects to the Schedule; a box score's back link
  goes to the Schedule). The Defense tab (`boxscores.defense_lines`) shows each fielder's games by position, chances, putouts
  and assists (box scores), errors and double plays (play-by-play), fielding %, team totals, and a Catchers table (games
  caught, stolen bases allowed, caught stealing, CS%, passed balls). The play-by-play usually names an error by position
  ("error by ss"), so it goes to whoever was playing there then: the starter, then each sub from the first play that names
  him. A few errors per season can't be matched; they count only in the team total. Pitchers are left off the player rows
  (owner: coaches don't look at pitchers' fielding); their plays count only in the Team row.
- **Demo strip, demo colors, demo season (Jan 1 2027).** The demo's Sign Up and Exit demo buttons covered the phone menu, so they moved
  from a floating pill to a slim strip fixed at the top of every demo page (`_demo_pilot.html`, put in right after `<body>`). Demo
  University wears Dugout Tracer's own green and copper (`theme.PROGRAM_DEFAULTS`). Its games are all from 2026, so on January 1 the new
  season left the demo blank; the sample program now always reads as October 2026 (`season.DEMO_TODAY`, `season.today_for`) with one
  2026 season. If its games are ever regenerated for another year, change that date and the season in `season.seasons`.
- **Varsity-slant menu and phone bottom bar (Jan 1 2027, owner picked from mockups).** The team menu (`_topnav.html`) is slanted Oswald
  buttons, the current page in white with the team's accent edge. On phones (700px and under) the header used to fill about 40% of the
  screen; it now holds only the team, title and season, and a bar fixed to the bottom has Home, Scouting, Hitters, Pitchers and More
  (Schedule, Season Stats, Catchers, Upload). Player profiles carry the bar too. Header descriptions (class `d`) are hidden on phones;
  facts such as the opponent and date stay. Icons are drawn in `_topnav.html`: the bat has a knob and Catchers is a catcher's mask (owner).
  The upload pages had no phone sizing at all; they do now.
- **Morning stats run moved to about 3 am Pacific (Jan 1 2027, owner).** The owner couldn't open the site one morning. The stats run had
  just committed (7:47 am, over an hour after its 6:17 start time), and Render takes the site down for about a minute on each deploy.
- **Pitch types named automatically (Jan 1 2027, owner's idea).** A coach on Yakkertech told the owner his staff has to tag every pitch's
  type by hand before the CSV is useful. `pitchtag.py` now names untagged pitches on upload from velocity, movement, spin and throwing
  arm (`outings.add_rows`, so our pitchers, opponents and scouting files alike). It groups a pitcher's pitches by shape, then names each
  group; tags a person gave are never touched and teach it his pitches. Tested on pitchers it had never seen (about 5,000 hand-tagged
  pitches, 72 pitchers): 79% the same type as the hand tag, 92% the same family (fastball / slider-cutter-sweeper / curve / change-split),
  against 43% and 66% for Trackman's own auto tags on the pitches that had one (ours: 74% and 90% there). Most misses are 4-seam against
  sinker, which coaches themselves tag differently for the same movement. Named rows carry `AutoTag` (how sure it is) until a coach
  fixes or confirms them on Retag Pitches or the team's Pitch Types page, where an upload with named pitches lands. The model file holds
  averages by pitch type only. Rebuild and test: `PYTHONPATH=. python3 pitchtag_train.py --write`.
  Before this, a pitcher whose pitches were all untagged was skipped on upload. Still to do for Yakkertech: a sample CSV, to check its
  column names, units and the sign of horizontal break. Until then the Yakkertech upload stays off and public copy stays Trackman-only.
- **Mark paid (Dec 30 2026, owner).** Payment is taken outside the app for now: the owner looked at selling the plans through
  Squarespace (Core or higher avoids its 2% fee; switching programs on automatically from its orders needs the Advanced plan, so that
  was skipped), and schools that pay by invoice or check never go through a checkout. Admin > Plans & Usage has a Payments card:
  Mark paid records the plan, amount, method (card, invoice, check) and date (`plans.mark_paid`, kept under `payments` in
  `data/plans.json`), puts the program on that plan for a year and clears its trial; the amount starts at the list price, or the
  Founder School price for pilot schools. Undo takes back the latest payment and restores the plan it replaced. The coach's
  Account page then reads "Front Office, paid through …". Saving a plan by hand now keeps every other key on the program's entry
  (it used to drop the payments and the pilot-school bookkeeping).
- **Emails for uploads and sign-ups (Dec 2026).** The owner gets an email when a coach (not an admin) uploads a CSV
  (`uploadlog.record` calls `notify.upload`, so every upload path is covered) and when someone signs up, with the subject saying
  whether they ticked the pilot school box (`notify.signup`). Sent with Python's own `smtplib` on a background thread, so a mail
  problem never slows or breaks an upload or a sign-up (it is printed to the log). Off until the `NOTIFY_TO`, `SMTP_USER` and
  `SMTP_PASSWORD` settings are set (DEPLOY.md section 2).

## Open next steps
See "Next upgrades" in `docs/upgrade-runbook.md`: compute-on-arrival, one teams table, a database later, a methodology page.
Also pending: a coach login for Biola staff who asked (connor.tallakson@biola.edu tried to log in), case-insensitive usernames.
