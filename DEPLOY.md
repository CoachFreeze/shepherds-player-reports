# Deploying the Shepherds Player Reports app (Render, free tier)

## 1. Push this folder to a GitHub repo

Render deploys from a git repo, so this `app/` folder needs to be its own
repo (or a repo with this folder at the root).

```
cd webapp/app
git init
git add .
git commit -m "Initial deploy"
git branch -M main
git remote add origin <your empty GitHub repo URL>
git push -u origin main
```

## 2. Create the Render service

Easiest path: in the Render dashboard, **New → Blueprint**, point it at your
repo, and it will read `render.yaml` in this folder and set everything up
(build command, start command, a generated `SECRET_KEY`) automatically.

If you'd rather click through it manually instead: **New → Web Service**,
point at the repo, and set:
- **Build command:** `pip install -r requirements.txt`
- **Start command:** `gunicorn app:app --workers 2 --timeout 120`
- **Plan:** Free
- **Environment variable:** `SECRET_KEY` = any long random string (Render
  can generate one for you)

The app's own settings are environment variables named `DUGOUT_TRACER_<NAME>` (settings.py): `DATA_DIR`, `GITHUB_TOKEN`,
`GITHUB_REPO`, `GITHUB_BRANCH`, `GITHUB_BACKUP`, `SITE_PUBLIC`, `CANONICAL_HOST`, `ENFORCE_PLANS`, `CACHE`, `AUTO_BACKUP` and
`BACKUP_BRANCH`. The live service keeps them under the product's old prefix (`LEGACY_PREFIX` in settings.py), which is read just
the same; a new service can use either.

Emails to the owner when a coach uploads a CSV or signs up (`notify.py`) are off until `NOTIFY_TO` (where they go),
`SMTP_USER` (the sending mailbox) and `SMTP_PASSWORD` (its app password) are set. `SMTP_HOST` and `SMTP_PORT` default to Gmail
(smtp.gmail.com, 587); `SITE_URL` sets the address used in the emails' links. Render's free plan blocks outgoing mail ports;
the Starter plan does not.

Either way, the free plan means the app may take 30-60 seconds to "wake up"
the first time it's opened after a period of no traffic — normal for a free
host, not a bug.

## 3. Add coaches

The one coach account already set up (`CoachFreeze`) is in `data/coaches.json`,
which is committed to the repo, so it comes with the deploy automatically.

To add another coach later, run this on your own computer and push the
updated file:

```
python3 manage.py add-coach <username> "<Display Name>" <password>
git add data/coaches.json
git commit -m "Add coach account"
git push
```

## 4. Data persistence — the one real tradeoff of a free host

This app stores players, comps, and uploaded workbooks as plain files under
`data/` rather than in a database (intentional — see the project scope doc
for why). On Render's **free** tier, the filesystem is **not persistent
across redeploys**: every time you push new code, the service rebuilds from
a clean copy of the repo, which wipes `data/players.json`, uploaded `.xlsx`
files, and generated reports (anything listed in `.gitignore`).

What this means in practice:
- **Day-to-day use is unaffected.** The app doesn't redeploy itself — data
  added by coaches (uploads, overrides) stays put through spin-downs,
  restarts, and normal traffic. It's only wiped when *you* push a code
  change.
- **Before you push a code change** (a bug fix, a new feature), go to
  `/intake` and click "Download current roster data (players.json)" (or
  visit `/admin/backup/players.json` directly), then drag-and-drop that
  file into the repo's `data/` folder the same way you'd upload any other
  changed file, *before* making the code change. Once `data/players.json`
  is committed with the current roster in it, a future redeploy restores
  that roster instead of resetting to an old snapshot -- no more re-running
  the intake form for every player after every deploy.
- **If this becomes a real pain point**, Render's cheapest paid tier
  (currently ~$7/mo, "Starter") supports attaching a persistent disk, which
  removes this limitation entirely with no code changes — just mount a disk
  at `data/` in the Render dashboard. Fly.io's free tier (the scope doc's
  backup option) behaves similarly if Render doesn't work out.

## 5. Custom domain / Squarespace link

The app lives at **https://dugouttracer.shepherdsbaseball.org** (Dec 2026), a subdomain of the Shepherds Baseball Squarespace site:

- Render: service > Settings > Custom Domains holds `dugouttracer.shepherdsbaseball.org`.
- Squarespace: Settings > Domains > shepherdsbaseball.org > DNS > Custom Records holds a CNAME, host `dugouttracer`, pointing at the
  service's `....onrender.com` address. Leave the Squarespace default records alone (they run the ministry site and email).
- The ministry site's menu links to the subdomain.
- A visit to the old `....onrender.com` address is redirected to the same page on the subdomain (`canonical_host` in `app.py`;
  `DUGOUT_TRACER_CANONICAL_HOST` changes the address, `off` stops the redirect). Coaches signed in on the old address sign in once more.
- The marketing site (`/welcome`) is public because `DUGOUT_TRACER_SITE_PUBLIC=on` is set in the service's Environment; without it only
  admins can open it and visitors land on the sign-in page.
- Do not change `name:` in `render.yaml`: if the service is managed as a Blueprint, a new name can create a second, empty service.
