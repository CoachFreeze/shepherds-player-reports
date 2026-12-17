"""Content and structure for the public website (/welcome). Everything a visitor reads lives here or in templates/site_*.html, so wording,
prices and the name can be changed without touching the app. Branding: BRAND and TAGLINE here, logo files in static/site/brand/, colors at the top of templates/site_base.html.

Visibility: only admins can open the site until it is switched on for everyone with the environment variable DUGOUT_TRACER_SITE_PUBLIC=on.
Nothing else in the app changes when it is on or off, except that a signed-out visitor to the home address lands on the site instead of the login."""

import settings

import plans

BRAND = 'Dugout Tracer'
TAGLINE = 'Every pitch. Every game. Everywhere.'
TRIAL_DAYS = plans.TRIAL_DAYS

# The plan tiers' sign-up buttons say Coming Soon until plans are sold (owner, Dec 2026); True restores "Start free trial".
PLAN_SIGNUPS_OPEN = False

# Pilot schools for the 2027 season (owner, Dec 2026; no cap on the number since Dec 15). Set PILOT_OPEN to False to close it: the home page section,
# the plans page note and the sign-up checkbox all go away.
PILOT_OPEN = True
PILOT = {
    'eyebrow': 'Pilot schools · 2027 season',
    'title': 'We are welcoming college programs to pilot Dugout Tracer in 2027. Limited spots available.',
    'body': 'Pilot schools use Dugout Tracer on Front Office, our highest plan, through the 2027 season at no cost, a $2,495 value, and help shape what we build next. '
            'Pilot schools that come on board for fall 2027 get a Founder School discount: 30% off.',
    'points': ['Every feature, set up from your athletics site and your Trackman files',
               'A direct line to us: tell us what your staff needs and see it built',
               'A Founder School discount, 30% off, if you stay on for fall 2027'],
    'cta': 'Apply to be a pilot school',
    'how': 'Create your account and tick the pilot box. We review every application and choose the pilot schools ourselves.',
}

# Programs already in the 2027 pilot (owner, Dec 2026), shown with their logos (assets/schools/, served by the school_logo route).
# These two joined before the Make pilot school button; every program made a pilot school on the admin Activity page is added to
# the site on its own (pilot_schools()), unless its "Hide from website" box is set there.
PILOT_SCHOOLS = [{'program': 'biola_university', 'name': 'Biola University', 'logo': 'biola.png'},
                 {'program': 'long_beach_state', 'name': 'Long Beach State', 'logo': 'long_beach_state.png'}]


def pilot_schools():
    """The pilot schools shown on the site: PILOT_SCHOOLS, then each program made a pilot school (in the order they were made one)."""
    out = [dict(x) for x in PILOT_SCHOOLS]
    seen = {x['program'] for x in out}
    try:
        import pipeline
        import store
        made = [(e.get('pilot_since') or '', p) for p, e in plans.all_plans().items()
                if e.get('flag_pilot_school') and not e.get('site_hide') and p not in seen]
        for _, p in sorted(made):
            label = store.program_label(p)
            badge = pipeline.school_badge_file(label, p)
            out.append({'program': p, 'name': label, 'logo': badge[0] if badge else None})
    except Exception:
        pass
    return out

# The pilot's own page (/welcome/pilot), in step with docs/pilot-school-agreement.md.
PILOT_PAGE = {
    'lead': 'We are welcoming college baseball programs to use Dugout Tracer through the 2027 season at no cost. '
            'For this first year, pilot schools are on Front Office, our highest plan, with every feature: a $2,495 value. '
            'You bring your Trackman data; we do everything else, and your staff tells us what to build next. Spots are limited.',
    'you': [('A Trackman for your games', 'Your own unit, or one you can use regularly at your home field. Game data comes only from Trackman.'),
            ('Upload your CSV files', 'Export your Trackman files after each game, and any bullpens, scrimmages or practices you want included, '
                                      'and upload them. Within 48 hours keeps every report current.'),
            ('Your athletics site', 'Send us its address so we can read your roster, schedule and box scores.'),
            ('Your feedback', 'A short check-in about every two weeks by phone, video or email, and a note when something looks wrong.')],
    'we': [('Setup', 'Your roster, schedule and recent seasons, read from your athletics site.'),
           ('Scouting data', 'Opponents\' stats, rosters, box scores and play-by-play, gathered from their own sites, and a season report '
                             'on every opponent on your schedule.'),
           ('Data management', 'Every Trackman file processed, stored, organized and backed up.'),
           ('Reporting', 'Pitcher and hitter profiles, development trends, game recaps, bullpen availability, season stats, scouting '
                         'reports and a printable one-page sheet for the dugout.'),
           ('Support', 'Questions answered within one business day during the season, and the product improved as you use it.')],
    'steps': [('Apply', 'Create your account and tick the pilot box. Your staff can start the free trial right away.'),
              ('We choose', 'We read every application and pick the pilot schools ourselves.'),
              ('Sign the agreement', 'A short pilot agreement sets out what each side does, and how your data is kept private.'),
              ('Coach with it', 'Front Office, our highest plan, through June 30, 2027. Stay on for fall 2027 and you are a Founder School, 30% off.')],
    'faq': [('Who can apply?', 'College baseball programs with a Trackman available for their games.'),
            ('Which plan do pilot schools get?', 'Front Office, our highest plan, with every feature, for this first year as a pilot school (through June 30, 2027).'),
            ('What does it cost?', 'Nothing. Pilot schools use Front Office through June 30, 2027 at no cost, and are not committed to buy a plan afterward.'),
            ('What is the Founder School discount?', 'Pilot schools that sign up for a paid plan starting in fall 2027 get 30% off that plan\'s list price.'),
            ('Who sees our data?', 'Only the logins your head coach approves. Your Trackman data stays yours, is never shown to other programs '
                                  'and is never sold. If you do not continue, we delete it on request.'),
            ('How are pilot schools chosen?', 'From the applications, by us. Spots are limited, so signing up or applying does not by itself make a program a pilot school.'),
            ('What do we agree to when we apply?', 'The Pilot School Terms and Conditions, linked from the sign-up form and the foot of every page. A program that is chosen then signs a short Pilot School Agreement with the same commitments.')],
}


# Pilot School Terms and Conditions (/welcome/pilot/terms), which an applicant must accept when ticking the pilot box on sign-up.
# Drawn from docs/pilot-school-agreement.md: keep the two in step. The signed Pilot School Agreement governs once a school is chosen.
# Bump PILOT_TERMS_VERSION whenever the wording changes; each applicant's account records the version and time it accepted.
PILOT_TERMS_VERSION = '2026-12-15'
PILOT_TERMS = [
    ('About these terms', [
        'These terms apply to every program that applies to the Dugout Tracer 2027 pilot. By ticking the pilot box and the terms box when '
        'you create your account, you confirm that you have read them and agree to them on behalf of your baseball program.',
        'Applying does not by itself make your program a pilot school. We read every application and choose the pilot schools ourselves. '
        'A program that is chosen signs a short Pilot School Agreement with the same commitments; where the two differ, the signed agreement governs.',
    ]),
    ('Pilot term and cost', [
        'The pilot runs through June 30, 2027. Pilot schools use Front Office, our highest plan, with every feature, unlimited players and '
        'staff logins, at no cost (a $2,495 value).',
        'Nothing in the pilot commits you to buy a plan. When the pilot ends, access continues only if you sign up for a paid plan.',
        'Pilot schools that sign up for a paid plan starting in fall 2027 get a Founder School discount of 30% off that plan\'s list price.',
    ]),
    ('What your program does', [
        'Trackman for game data: your program has a Trackman unit available for its games in the 2027 season, its own or one it can use '
        'regularly at its home field. Game data comes only from Trackman.',
        'Upload your CSV files: your staff exports its Trackman files and uploads them, for games and any bullpens, scrimmages or practices '
        'you want included. Uploading within 48 hours of each game keeps reports current.',
        'Your athletics website: you give us its address so we can read your roster, schedule and box scores.',
        'Staff logins: your head coach decides who gets a login. Each login is for one person and is kept private; the head coach removes '
        'logins for staff who leave.',
        'Feedback: a short check-in about every two weeks by phone, video or email, and a note when something looks wrong.',
        'Permission to share: you confirm your program may upload its Trackman data to a third-party service under its Trackman agreement '
        'and its school\'s policies.',
    ]),
    ('What Dugout Tracer does', [
        'We set up your team from your athletics website, gather opponents\' published stats, rosters, box scores and play-by-play from '
        'their official athletics websites, and build a season report on every opponent on your schedule.',
        'We process, store, organize and back up your Trackman data, and provide player profiles, development trends, game recaps, bullpen '
        'availability, season stats, scouting reports and a printable one-page scouting sheet.',
        'We answer questions within one business day during the season, and keep improving the product, including changes you ask for '
        'where we judge them practical.',
        'We use only public, published information about opponents.',
    ]),
    ('Your data and privacy', [
        'Your program owns its data. The Trackman files and other information you upload stay yours, and we use them only to provide the '
        'service to your program.',
        'Your data and reports are shown only to the logins your program approves and to Dugout Tracer staff who need them to run and support '
        'the service. They are never shown to other programs, including opponents, and are never sold.',
        'We may use your data in combined form, with no player or school named, to calibrate league-wide measures such as run environments.',
        'Your program handles any player consent its school requires. We tell you within 72 hours of learning of any unauthorized access to '
        'your data.',
        'If you do not continue after the pilot, you can download your reports and ask us to delete your data, and we delete it within 30 days '
        'of that request.',
    ]),
    ('General', [
        'We may use your suggestions to improve the product, with no payment owed for them. We name your program as a pilot or Founder School, '
        'or quote your coaches, only with your written permission.',
        'Either side may end the pilot with 14 days\' notice by email. We may end it sooner if logins are shared or misused, or if your program '
        'stops uploading Trackman data for 30 days during the season.',
        'Dugout Tracer is provided as it is during the pilot. Its reports support coaching decisions and do not guarantee results, and opponents\' '
        'data comes from their own published stats and may contain their errors.',
        'Questions about these terms: reply to any email from us, or ask during your check-in.',
    ]),
]


def founder_prices():
    """Each plan's list price and its Founder School price (FOUNDER_DISCOUNT off), for the pilot page's table."""
    out = []
    for c in plan_cards():
        p = PRICES.get(c['key'], {}).get('price', '')
        n = float(p.replace('$', '').replace(',', '') or 0)
        f = n * (100 - plans.FOUNDER_DISCOUNT) / 100
        out.append((c['name'], p, f'${f:,.2f}'.replace('.00', '')))
    return out

# Search and link previews: each public page's address, its own summary for search results, and the image a shared link shows.
SITE_HOST = (settings.get('CANONICAL_HOST', 'dugouttracer.shepherdsbaseball.org') or '').replace('off', '') or 'dugouttracer.shepherdsbaseball.org'
SITE_URL = 'https://' + SITE_HOST
PAGES = {   # page: (path, description)
    'home': ('/welcome', 'Opponent scouting and player development for college baseball staffs: a scouting report on every opponent '
                         'on your schedule, live pitcher and hitter profiles from your Trackman data, and a season home, all built '
                         'from your athletics site.'),
    'features': ('/welcome/features', 'Scouting reports built from opponents\' own stats and box scores, pitcher and hitter profiles '
                                      'from your Trackman sessions, catching reports and a printable one-page sheet for the dugout.'),
    'catching': ('/welcome/catching', 'See how each catcher calls a game, pitch by pitch and count by count, before the next series: '
                                      'in-season catching reports for baseball coaching staffs.'),
    'pilot': ('/welcome/pilot', 'Pilot Dugout Tracer in 2027 at no cost: we are welcoming college baseball programs. Bring your '
                                'Trackman data and we do the rest. Founder School discount of 30% off for fall 2027.'),
    'pilot_terms': ('/welcome/pilot/terms', 'The terms every program accepts when it applies to the Dugout Tracer 2027 pilot: what each side '
                                          'does, the pilot term and cost, and how your data is kept private.'),
    'plans': ('/welcome/plans', f'Plans for every baseball staff: Clubhouse, Gameday and Front Office. Start with a free {TRIAL_DAYS}-day trial.'),
    'signup': ('/welcome/signup', f'Start a free {TRIAL_DAYS}-day trial of {BRAND}. Give us your athletics site and we set up your '
                                  'roster, schedule and opponents for you.'),
}
SHARE_IMAGE = '/static/site/share.jpg'          # 1200 x 630

# Three tiers (Dec 2026), lowest first. Features per tier come from plans.PLANS, so the site can't drift from what the app allows.
TIERS = plans.TIERS
LABELS = {k: plans.PLANS[k]['label'] for k in TIERS}
PRICES = {'clubhouse': {'price': '$1,295', 'per': 'per year'}, 'gameday': {'price': '$1,995', 'per': 'per year'},
          'front_office': {'price': '$2,495', 'per': 'per year'}}
TAGLINES = {
    'clubhouse':    'Your own program: player development and your data, organized.',
    'gameday':      'Adds the season: bullpen management, game recaps and scouting from the Trackman files you upload.',
    'front_office': 'Adds a scouting department: a report on every opponent, advanced stats and trend alerts.',
}
FEATURED = 'gameday'


def is_public():
    return settings.on('SITE_PUBLIC')


# The four things the product does for a staff (in the owner's order), shown near the top of the home page. Keep in step with the coach email.
PILLARS = [
    ('Opponent Scouting', 'A scouting report on every opponent on your schedule.', [
        'Built from their own published stats, rosters and box scores, with nothing for you to enter',
        'Their likely weekend rotation, and which relievers they have been leaning on lately',
        'Which hitters to attack and how, and who is gone or new since last season',
        'Prints on one page for the dugout',
    ]),
    ('Player Development and Reporting', 'Live profiles that update with each Trackman session.', [
        'Biggest gains, week-by-week trends and personal bests, so progress is easy to show a player',
        'Pitch grades, swing decisions and hot zones that point to the next thing to work on',
        'A clean one-page report you can send to any player',
    ]),
    ('In-House Data Analyst', 'Plain-language answers, not just tables.', [
        'Coach Insights on every player: the few patterns worth a conversation, shown only once the sample is big enough to trust',
        'Game recaps that pick out the plays that swung the game, and team grades against the rest of your level',
        'Who is hot and cold, and which arms are rested and available, on Team Home',
    ]),
    ('Ready on Day One', 'Setup reads your athletics site.', [
        'Your roster, your schedule, your last four springs of box scores and reports on the teams you play',
        'No data entry, and season numbers that match what your school publishes',
        'Upload the Trackman CSV you already have; players are matched for you',
    ]),
]

BENEFITS = [
    ('Hours back every week', 'Upload a session once. Every pitcher and hitter in the file gets an up-to-date profile, with no spreadsheets and no copy-paste.'),
    ('Progress you can show a player', 'Trends, biggest gains and personal bests turn a pile of numbers into a conversation about what is improving.'),
    ('A season that runs itself', 'Team Home follows the calendar: development in the fall, results and bullpen availability once the games start.'),
    ('Your whole staff on the same page', 'Every assistant gets a login and sees the same numbers. You decide who can upload or change things.'),
]

STEPS = [
    ('Give us your athletics site', 'In about 15 minutes your roster, schedule, last four springs and every opponent on your schedule are read in.'),
    ('Upload your session', 'Drop in the CSV from your Trackman session. Pitchers and hitters are matched to your roster, and opponents are kept apart.'),
    ('Review in a minute', 'Anything new or unusual is flagged, from a first-time player to a pitch that looks mislabeled. Fix it once and it stays fixed.'),
    ('Coach with it', 'Open profiles, Team Home, game recaps and scouting pages, and send a clean report to any player.'),
]

# The two halves of the year, shown as a pair on the home page.
SEASONS = [
    ('Fall', 'Development', 'From July through early January, Team Home asks one question: are players getting better? Biggest gains, process stats week by week, arsenal changes and a ready-for-spring checklist.', 'team_fall.jpg'),
    ('Spring', 'Game mode', 'From January 10, it switches to winning: record and season line, the latest game, who is hot and cold, and which arms are rested and available. Look back at the fall any time.', 'team_home.jpg'),
]

# slug, title, one-line pitch, bullets, screenshot file (None = placeholder frame), plan note
FEATURES = [
    {'slug': 'home', 'title': 'Team Home', 'pitch': 'The first screen your staff opens, and it changes with the season.',
     'bullets': ['Fall: biggest gains, process trends, a development board and a ready-for-spring checklist',
                 'Spring: record, season line, latest game, hot and cold hitters and pitchers, bullpen availability',
                 'Team goals with a pace line, so you know if you are on track before the deadline',
                 'Needs Attention lists what is holding your numbers back, like untagged games or missing heights'], 'img': 'team_home.jpg'},
    {'slug': 'scouting', 'title': 'Opponent scouting', 'pitch': 'Walk into every series prepared.',
     'bullets': ['A season report on every opponent on your schedule, built from their own published stats, rosters and box scores',
                 'Their likely weekend rotation, who opens games, and which relievers they have leaned on lately',
                 'Which hitters to attack and how, plus who is returning and who is new',
                 'Conference and nonconference opponents kept apart, and a one-page printable sheet for the dugout',
                 'Teams you track with Trackman also get pitch-level dashboards, a scouting book and private notes'], 'img': 'scouting.jpg'},
    {'slug': 'pitching', 'title': 'Pitcher profiles', 'pitch': 'A live profile for every arm, built from every outing.',
     'bullets': ['Pitch movement, location heat maps against lefties and righties, and velocity trends by pitch',
                 'Pitch grades for stuff and location, so you can see which pitch to lean on and which to fix',
                 'Arm angle, release and extension, plus personal bests flagged the day they happen',
                 'Every outing in order, with a one-page report you can send'], 'img': 'pitcher.jpg'},
    {'slug': 'hitting', 'title': 'Hitter profiles and swing decisions', 'pitch': 'See how a hitter decides, not just how he hits.',
     'bullets': ['A swing-decision rating built from chase discipline, hittable pitches and damage on contact',
                 'Hot and cold zones from his own results, which the swing-decision rating takes into account',
                 'Exit velocity, hard-hit and barrel rates, launch angle, and expected average and slugging',
                 'Spray chart and pitch map, plus a team-wide swing-decision chart from the catcher\'s view'], 'img': 'hitter.jpg'},
    {'slug': 'group', 'title': 'Pitchers and Hitters pages', 'pitch': 'The whole staff or lineup at a glance, three ways.',
     'bullets': ['Overview: key metrics with trends, standout outings, leaderboards and a chart of the group',
                 'Stat Sheet: every player and every stat, sortable, with the columns you choose',
                 'Player Cards: a card for each player, ready to tap into a full profile'], 'img': 'group.jpg'},
    {'slug': 'games', 'title': 'Schedule and game recaps', 'pitch': 'Every game on the calendar, and a full recap once it is played.',
     'bullets': ['Your schedule is read from your athletics site, or upload it as Excel, CSV or PDF',
                 'Game Recap with line score, top performers on both sides and the key plays',
                 'A scorecard built from the pitch data, with pitch counts, substitutions and runners',
                 'An umpire recap for your staff that grades every called ball and strike',
                 'Season Stats from your official box scores, matching what your school publishes'], 'img': 'recap.jpg'},
    {'slug': 'catching', 'title': 'Catching reports', 'pitch': 'What your catchers are worth behind the plate, game by game.',
     'bullets': ['Receiving: extra strikes per 100 takes on borderline pitches, judged against your own umpires',
                 'A catcher\'s-view zone chart of every borderline take, filterable by pitch type',
                 'Pitch calling by count next to your other catchers, with each count marked above, average or below',
                 'Every pitcher\'s strike %, whiff % and CSW % with each catcher, to set your batteries'],
     'img': None, 'plan': 'Gameday and Front Office', 'link': ('welcome_catching', 'See catching in season')},
    {'slug': 'data', 'title': 'Your data, organized', 'pitch': 'The data management a staff never has time for, done for you.',
     'bullets': ['Set up from your athletics site: roster, headshots, schedule and four springs of box scores, with no data entry',
                 'Trackman CSV files, matched to the right player automatically',
                 'Roster import from a PDF, Excel or CSV, with height, weight, class year and handedness',
                 'Seasons archive themselves; last fall and every season before it stay one click away',
                 'An upload log of who added what, and pitch retagging when a pitch type is wrong'], 'img': 'schedule.jpg'},
    {'slug': 'reports', 'title': 'Outing reports', 'pitch': 'A one-page report for every session, ready to send.',
     'bullets': ['Outing summary with pitches, strike %, whiff % and exit velocity', 'Pitch tracking table and a full pitch log',
                 'Download a single file to text or email, or print to PDF', 'Each copy is marked with who it was prepared for'], 'img': 'report.jpg'},
]

# Which tiers include each feature (the tag under it on the Features page).
_TIER_TAG = {'home': 'All plans', 'scouting': 'Trackman scouting: Gameday and up · Season reports: Front Office', 'pitching': 'All plans',
             'hitting': 'All plans', 'group': 'All plans', 'games': 'Gameday and Front Office', 'catching': 'Gameday and Front Office',
             'data': 'All plans', 'reports': 'All plans'}
for _f in FEATURES:
    _f['plan'] = _TIER_TAG.get(_f['slug'], _f.get('plan', ''))

# ---------------------------------------------------------------- Catching reports in season (/welcome/catching)
# The questions a staff asks about its catchers once games start, and the part of the report that answers each one.
CATCHING_QUESTIONS = [
    ('Are we too predictable with two strikes?', 'Pitch calling', 'His fastball, breaking and offspeed mix in every count, next to your other catchers, with each count marked above, average or below.'),
    ('Who catches Friday\'s starter?', 'By pitcher', 'Strike %, whiff % and CSW % for every pitcher with each catcher, so you can pair your weekend arms with the catcher they pitch best to.'),
    ('Are we stealing strikes or giving them away?', 'Receiving', 'Extra strikes per 100 takes on pitches near the edge, compared with how your own umpires call that same spot for everyone else on your staff.'),
    ('Where in the zone is he losing them?', 'Zone chart', 'Every taken pitch near the zone from the catcher\'s view, filterable by pitch type, so bullpen receiving work goes to the spots that cost you.'),
]

# One week in season, Sunday to Friday.
CATCHING_WEEK = [
    ('Sunday', 'Upload the weekend', 'Drop in the game files from the series. Trackman already records the catcher on every pitch, so there is nothing extra to enter.'),
    ('Monday', 'Check the tendencies', 'Pitch calling flags the counts where a catcher\'s mix stands out from the rest of your staff, before an opponent\'s scouting report does.'),
    ('Tuesday', 'Work the edges', 'Receiving shows where in the zone he wins and loses borderline strikes. Those spots are the bullpen work.'),
    ('Midweek', 'Set the batteries', 'Check each pitcher\'s numbers with each catcher before you name the midweek starter and plan the weekend.'),
]

CATCHING_NOTES = [
    'Built from the Catcher name Trackman records on each pitch. Fill it in during games, scrimmages and intrasquads.',
    'Only game, scrimmage and intrasquad pitches count. Bullpens rarely name a catcher and are not his game work.',
    'Receiving is judged against your own umpires and your own staff\'s pitches, not a league average.',
    'Ratings appear once a catcher has 25 borderline takes. Until then the numbers are shown as a rough picture.',
    'Pitch calling compares each catcher with the rest of your catchers. A count is only marked above or below when the gap is unlikely to be chance and both sides have 30 or more pitches there.',
    'Pitch calling reflects the whole battery, since a pitcher can shake off or call his own game.',
]


def catching_sample():
    """A live sample report from the simulated Demo University (never real players): every catcher's receiving line, and the full
    report for the catcher whose pitch calling stands out most. None if the demo has no rated catcher."""
    try:
        import catcher
        B = catcher.build('demo_university')
    except Exception:
        return None
    cs = sorted(B['catchers'].values(), key=lambda c: -c['n'])
    rated = [c for c in cs if c['recv']['rated']]
    if not rated:
        return None
    # Feature the catcher whose pitch calling stands out most from the rest of the staff (most counts marked above or below);
    # ties go to the smaller sample, the catcher being compared with the regular, then to receiving.
    def flags(c):
        cmp = c.get('call_cmp') or {}
        return sum(t in ('above', 'below') for b in cmp.get('bands', []) for t in b['tags'].values())
    top = max(rated, key=lambda c: (flags(c), -c['n'], c['recv']['per100'] if c['recv']['per100'] is not None else -99))
    splits = [p for p in top['splits'] if p['name'] != top['name']]   # a catcher never "pitches to himself"; hide that quirk of the demo data
    return {'catchers': cs, 'c': top, 'splits': splits, 'team_call': B['team_call'],
            'zone_svg': catcher.zone_svg(top['recv']['points'], width=340), 'res_ids': catcher.RESULT_IDS[:6]}


FAQ = [
    ('What data do I need?', 'Your athletics website and the CSV export from your Trackman sessions. Setup reads your roster, schedule and box scores from the site; a roster or schedule can also be uploaded as a PDF, Excel or CSV file.'),
    ('Is this for development or for games?', 'Both. Fall and winter are built around player development; from January 10 the home screen switches to game mode. Your data from every session feeds both.'),
    ('Who can see my players?', 'Only the coaches you add, and the site administrator. Players can be given a login that shows only their own page (in beta).'),
    ('What happens to last season?', 'Nothing is deleted. Each new season starts fresh on the team pages, and every earlier season stays one pick away. Player profiles keep every season together.'),
    (f'What happens after the {TRIAL_DAYS}-day trial?', f'The trial gives you everything for {TRIAL_DAYS} days. When it ends, your account pauses and your data stays put. Pick Clubhouse, Gameday or Front Office to keep going.'),
    ('Do I need to install anything?', 'No. It works in any browser, on a phone or a computer.'),
]


# The comparison table: (row label, plans.PLANS feature key, or None for a line every tier has).
COMPARE = [
    ('Player profiles: pitch grades, swing decisions, hot zones', None),
    ('Biggest gains, week-by-week trends, personal bests, team goals', None),
    ('Team Home, Pitchers and Hitters pages', None),
    ('Trackman uploads matched for you, roster upload, every season kept', None),
    ('Set up from your athletics site', None),
    ('Outing reports to download, print or send', None),
    ('Unlimited players, coaches and assistant coaches', None),
    ('Bullpen availability and rest', 'gameday'),
    ('Schedule, game recaps, scorecards and umpire recaps', 'games'),
    ('Season Stats from your official box scores', 'games'),
    ('Scouting from the Trackman files you upload: dashboards, scouting book, notes', 'scouting'),
    ('Catching reports', 'catching'),
    ('A season report on every opponent on your schedule, from their published stats', 'season_reports'),
    ('Their rotation and bullpen use, how to attack each hitter, a printable sheet', 'season_reports'),
    ('Advanced stats (WAR, win probability added) and trend alerts on every player', 'advanced'),
]


def plan_cards():
    return [{'key': k, 'name': LABELS[k], 'tagline': TAGLINES[k], 'price': (PRICES.get(k) or {}).get('price'), 'per': (PRICES.get(k) or {}).get('per', ''),
             'featured': k == FEATURED} for k in TIERS]


def plan_bullets():
    """A short list per tier: what it adds to the tier below."""
    return {
        'clubhouse': ['Live pitcher and hitter profiles', 'Trends, biggest gains and personal bests', 'Team Home built around development',
                      'Set up from your athletics site', 'Unlimited players and coaches'],
        'gameday': ['Everything in Clubhouse', 'Bullpen availability and rest', 'Schedule, game recaps and Season Stats',
                    'Scouting from the Trackman files you upload', 'Catching reports'],
        'front_office': ['Everything in Gameday', 'A season report on every opponent', 'Their rotation, bullpen use and how to attack each hitter',
                         'Printable one-page scouting sheet', 'Advanced stats and trend alerts'],
    }


def comparison():
    P = plans.PLANS
    return {'head': [LABELS[k] for k in TIERS],
            'rows': [(lab, ['Included' if (key is None or P[k][key]) else 'Not included' for k in TIERS]) for lab, key in COMPARE]}


def context(page=''):
    import datetime
    extra = {}
    if page in ('catching', 'features'):
        extra = dict(sample=catching_sample(), c_questions=CATCHING_QUESTIONS, c_week=CATCHING_WEEK, c_notes=CATCHING_NOTES)
    if page == 'pilot':
        extra = dict(pp=PILOT_PAGE, founder=founder_prices(), discount=plans.FOUNDER_DISCOUNT)
    return dict(**extra,brand=BRAND, trial_days=TRIAL_DAYS, pillars=PILLARS, seasons=SEASONS, benefits=BENEFITS, steps=STEPS, features=FEATURES, faq=FAQ, cards=plan_cards(), bullets=plan_bullets(),
                cmp=comparison(), year=datetime.date.today().year, page=page, pilot=PILOT if PILOT_OPEN else None, pilot_terms=PILOT_TERMS, pilot_terms_version=PILOT_TERMS_VERSION, pilot_schools=pilot_schools() if PILOT_OPEN else [], plans_open=PLAN_SIGNUPS_OPEN, public=is_public(), tagline=TAGLINE,
                site_url=SITE_URL, canonical=SITE_URL + PAGES[page][0] if page in PAGES else '',
                meta_desc=PAGES.get(page, PAGES['home'])[1], share_image=SITE_URL + SHARE_IMAGE)


def robots_txt():
    """Search engines may read the public site; everything else is behind the login (and shared player links carry a noindex header)."""
    if not is_public():
        return 'User-agent: *\nDisallow: /\n'
    return f'User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n'


def sitemap_xml():
    import datetime
    urls = ''.join(f'<url><loc>{SITE_URL}{path}</loc></url>' for k, (path, _) in PAGES.items() if PILOT_OPEN or k not in ('pilot', 'pilot_terms')) if is_public() else ''
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + urls + '</urlset>\n')
