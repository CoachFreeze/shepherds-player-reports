"""Settings from the environment: each is DUGOUT_TRACER_<NAME> (e.g. DUGOUT_TRACER_DATA_DIR).

LEGACY_PREFIX is the prefix these variables had before the product was named Dugout Tracer. It is still read as a fallback, so the
Render service keeps working until its variables are renamed. Once they are (DEPLOY.md section 2), delete LEGACY_PREFIX and its line.
"""
import os

PREFIX = 'DUGOUT_TRACER_'
LEGACY_PREFIX = 'SHEPSAVANT_'


def get(name, default=None):
    """The setting `name` (without prefix), or `default` when it is unset or empty."""
    return os.environ.get(PREFIX + name) or os.environ.get(LEGACY_PREFIX + name) or default


def off(name):
    """True when the setting is switched off (off / 0 / false / no)."""
    return (get(name) or '').lower() in ('off', '0', 'false', 'no')


def on(name):
    """True when the setting is switched on (on / 1 / true / yes)."""
    return (get(name) or '').lower() in ('on', '1', 'true', 'yes')
