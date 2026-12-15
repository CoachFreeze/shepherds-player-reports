"""Emails the owner when a coach uploads a CSV or signs up (with or without ticking the pilot box).

Off until these settings are set on the Render service (settings.py; the old SHEPSAVANT_ prefix works too):
  DUGOUT_TRACER_NOTIFY_TO       where the emails go (commas for more than one address)
  DUGOUT_TRACER_SMTP_USER       the mailbox that sends them, e.g. a Gmail address
  DUGOUT_TRACER_SMTP_PASSWORD   that mailbox's app password (Gmail: Google Account > Security > App passwords)
Optional: DUGOUT_TRACER_SMTP_HOST (default smtp.gmail.com), DUGOUT_TRACER_SMTP_PORT (default 587, STARTTLS),
DUGOUT_TRACER_SITE_URL (default https://dugouttracer.shepherdsbaseball.org, for the links in the emails).

Admins' own uploads send nothing. Each email goes out on a background thread and never raises, so a mail problem can't slow
down or break an upload or a sign-up; a failure is printed to the server log.
"""
import datetime
import smtplib
import threading
from email.message import EmailMessage

import settings
import store

try:
    from zoneinfo import ZoneInfo
    PACIFIC = ZoneInfo('America/Los_Angeles')
except Exception:                                  # no time zone data: standard time all year
    PACIFIC = datetime.timezone(datetime.timedelta(hours=-8))


def enabled():
    return bool(settings.get('NOTIFY_TO') and settings.get('SMTP_USER') and settings.get('SMTP_PASSWORD'))


def _site():
    return (settings.get('SITE_URL') or 'https://dugouttracer.shepherdsbaseball.org').rstrip('/')


def _one_line(s, n=150):
    return ' '.join(str(s or '').split())[:n]


def _deliver(subject, body):
    try:
        msg = EmailMessage()
        msg['Subject'] = _one_line(subject, 200)
        msg['From'] = f'Dugout Tracer <{settings.get("SMTP_USER")}>'
        msg['To'] = settings.get('NOTIFY_TO')
        msg.set_content(body)
        with smtplib.SMTP(settings.get('SMTP_HOST') or 'smtp.gmail.com', int(settings.get('SMTP_PORT') or 587), timeout=20) as s:
            s.starttls()
            s.login(settings.get('SMTP_USER'), settings.get('SMTP_PASSWORD'))
            s.send_message(msg)
    except Exception as exc:
        print(f'WARNING: notification email not sent ({_one_line(subject, 80)}): {exc}')


def send(subject, body):
    """Sends in the background. Never raises."""
    if not enabled():
        return
    try:
        threading.Thread(target=_deliver, args=(subject, body), daemon=True).start()
    except Exception as exc:
        print(f'WARNING: notification email not started: {exc}')


def _now():
    return datetime.datetime.now(PACIFIC).strftime('%b %-d, %Y %-I:%M %p') + ' Pacific time'


def upload(user, program, filename, source, rows, players, new_players=()):
    """A coach (not an admin) uploaded a CSV."""
    try:
        if not enabled():
            return
        c = store.list_coaches().get(user or '') or {}
        if c.get('role', 'admin') == 'admin':
            return
        name = _one_line(c.get('display_name') or c.get('name') or user)
        team = _one_line(store.program_label(program) if program else c.get('program_label') or '')
        players = sorted(players or [])
        lines = [f'{name} uploaded a CSV to Dugout Tracer.', '',
                 f'Coach: {name} ({user})' + (f', {c["email"]}' if c.get('email') else ''),
                 f'Team: {team}',
                 f'File: {_one_line(filename)}',
                 f'Kind: {_one_line(source)}',
                 f'Rows: {rows}',
                 f'Players: {len(players)}' + (f' ({", ".join(_one_line(p, 60) for p in players[:12])}{", ..." if len(players) > 12 else ""})' if players else '')]
        if new_players:
            lines.append(f'New players: {len(new_players)}')
        lines += [f'When: {_now()}', '', f'Upload log: {_site()}/uploads?program={program or ""}']
        send(f'Dugout Tracer: {name} ({team}) uploaded a CSV', '\n'.join(lines))
    except Exception as exc:
        print(f'WARNING: upload notification skipped: {exc}')


def _terms():
    try:
        import marketing
        return marketing.PILOT_TERMS_VERSION
    except Exception:
        return '?'


def signup(user, name, email, school, program, pilot):
    """A coach created an account on the sign-up page; pilot is True when they ticked the pilot school box."""
    try:
        if not enabled():
            return
        name, school = _one_line(name), _one_line(school)
        what = 'applied to be a pilot school' if pilot else 'signed up for a free trial'
        lines = [f'{name} {what} on Dugout Tracer.', '',
                 f'Coach: {name} ({user}), {_one_line(email)}',
                 f'Team: {school}',
                 f'Pilot school application: {"yes, and accepted the Pilot School Terms and Conditions (version " + _terms() + ")" if pilot else "no"}',
                 f'When: {_now()}', '',
                 f'Activity page: {_site()}/admin/activity']
        send(f'Dugout Tracer: {name} ({school}) {what}', '\n'.join(lines))
    except Exception as exc:
        print(f'WARNING: sign-up notification skipped: {exc}')
