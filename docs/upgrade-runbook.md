# Dugout Tracer: first big upgrade (runbook)

Goal: stop hand-uploading zips, let changes and fresh data reach the live site on their own, and keep every web-accessible stat current, the way NW Baseball Stats runs.

## How it works after the upgrade

```
Claude Code on your Mac --commit/push--> GitHub (main) --auto-deploy--> Render (live site)
GitHub Actions (on a schedule) --reads athletics sites--> commits new data to main --> Render redeploys
```

- **GitHub is the single source of truth.** Code and the stored data (box scores, rosters, logo library) live there.
- **Render deploys itself** every time `main` changes. No zips, and no "did I upload every file?"
- **The scrapers run on GitHub's servers** on a schedule and commit anything new.
- **You approve code changes.** Claude Code works on a branch; you merge when you're happy.

## The scrapers

| What | Where it lands | How often |
|---|---|---|
| Box scores and play-by-play (new games, and the last 7 days re-read for scorer corrections) | `data/boxscores/<program>/<year>.json` | Jan–Jun: twice a day (about 6:15 am and 10:45 pm Pacific) |
| Roster numbers, position, class, height, weight, B/T (no photos, no hometown) | `data/boxscores/<program>/roster.json` | same |
| Opponent logos the library doesn't have yet | `assets/schools/lib/` | same |
| Off-season check for roster and schedule changes | | Jul–Dec: Monday mornings |

- **Code:** `scrapers/sidearm.py` reads Sidearm sites, both the older and newer layouts. `scrapers/run.py` runs the whole update. `.github/workflows/scrape.yml` is the schedule.
- **Programs:** listed in `data/sources.json`, keyed by the program's id in the app (`biola_university`, `long_beach_state`). To add one, add an entry (site, words in its name, home city, level) and it's picked up on the next run. Only programs listed there get a Season Stats tab.
- **Polite reading:** one page at a time, with a pause between pages.
- **Tested** against real pages from both sites: identical to the data loaded by hand (every table, every parsed game, every game id).

## One-time settings
1. **Repo visibility:** private is recommended (the repo holds `data/coaches.json` with password hashes and real players' stats). GitHub → Settings → General → Change visibility.
2. **Render auto-deploy:** Render → the service → Settings → Build & Deploy → Auto-Deploy: On Commit, branch `main`.
3. **Let the scraper commit:** GitHub → Settings → Actions → General → Workflow permissions → "Read and write permissions".
4. **Run the scraper once by hand:** GitHub → Actions → "Update stats from athletics sites" → Run workflow. Green = done. A red X with "403" means that school's site blocks GitHub's servers; run `python -m scrapers.run` from the Mac instead.

## Things to know
- **Deploys:** each scraper commit triggers a Render deploy (at most twice a day in season, only when something changed).
- **The live site commits too:** uploads, renames and edits on the site are saved to GitHub through `github_sync.py`, so `main` moves on its own. Pull before starting work.
- **Cost:** GitHub Actions is free for public repos; private repos get a monthly allowance that easily covers this.

## Change log
- 2026-11-23: Biola's box scores moved from a separate `biola` program to the original `biola_university` program. The old `data/boxscores/biola/` folder can be deleted; the app ignores it.
- 2026-11-30: Trackman team codes learned as real names (`data/opp_codes.json`); scrapers folder and CLAUDE.md added to the repo.

## Next upgrades (from the NWBB comparison)
1. **Compute on arrival:** work out season lines, WAR, WPA and win probability when new data comes in, and save them (pages take 3–5 s cold today).
2. **One teams table:** a canonical id for every opponent, with its spellings, logo and colors, in place of three separate name matchers.
3. **A real database** (Render Postgres or Supabase) once several programs are paying.
4. **Known limitations and methodology** on the Glossary page.
