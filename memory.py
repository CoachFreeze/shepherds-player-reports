"""Keeps the one web process under Render's 512 MB (Dec 2026).

Python hands freed memory back to the C allocator, which on Linux keeps most of it for later instead of returning it to the system,
so the process's size only ever climbs to its busiest moment. With 8 threads the allocator also keeps a separate pool per thread.
This module: fewer pools (`limit_pools`), giving freed memory back (`trim`), and, as a last resort, `after_request` asks gunicorn
for a fresh process before Render's limit kills this one (a planned restart waits for the pages in progress; Render's does not).
Called from gunicorn.conf.py; outside Linux everything here does nothing.
"""
import ctypes
import os
import threading
import time

import settings

TRIM_MB = int(settings.get('TRIM_MB') or 360)         # above this size, give freed memory back to the system
RESTART_MB = int(settings.get('RESTART_MB') or 430)   # still above this after a trim: start a fresh process (Render's limit is 512 MB)
_TRIM_EVERY = 20                                       # seconds between trims at most
_LOG_EVERY = 500                                       # requests between memory lines in the log

_lock = threading.Lock()
STATE = {'requests': 0, 'last_trim': 0.0, 'trims': 0, 'peak': 0, 'started': time.time()}

try:
    _libc = ctypes.CDLL('libc.so.6')
except OSError:
    _libc = None


def rss_mb():
    """This process's resident size in MB (what Render counts), or 0 where it can't be read."""
    try:
        with open('/proc/self/statm') as fh:
            return int(fh.read().split()[1]) * os.sysconf('SC_PAGE_SIZE') // 2**20
    except (OSError, ValueError, IndexError):
        return 0


def limit_pools(n=2):
    """At most n allocator pools for all the threads (glibc M_ARENA_MAX), set before the request threads start."""
    if _libc is not None:
        try:
            _libc.mallopt(-8, n)                   # M_ARENA_MAX
        except Exception:
            pass


def trim():
    """Gives the allocator's freed memory back to the system. Returns the size afterwards."""
    if _libc is not None:
        try:
            _libc.malloc_trim(0)
        except Exception:
            pass
    STATE['trims'] += 1
    STATE['last_trim'] = time.time()
    return rss_mb()


def after_request(log=None):
    """Run after every page. Returns True when the process should be replaced by a fresh one."""
    with _lock:
        STATE['requests'] += 1
        n = STATE['requests']
    mb = rss_mb()
    STATE['peak'] = max(STATE['peak'], mb)
    if log and n % _LOG_EVERY == 0:
        log(f'memory: {mb} MB after {n} requests (peak {STATE["peak"]} MB, {STATE["trims"]} trims)')
    if mb < TRIM_MB or time.time() - STATE['last_trim'] < _TRIM_EVERY:
        return False
    with _lock:
        if time.time() - STATE['last_trim'] < _TRIM_EVERY:
            return False
        STATE['last_trim'] = time.time()
    after = trim()
    if log:
        log(f'memory: {mb} MB, {after} MB after giving freed memory back')
    if after >= RESTART_MB:
        if log:
            log(f'memory: still {after} MB (limit {RESTART_MB} MB), starting a fresh process after the pages in progress')
        return True
    return False


def summary():
    """One line for the admin status page."""
    import cache
    up = int(time.time() - STATE['started'])
    return {'mb': rss_mb(), 'peak': STATE['peak'], 'trims': STATE['trims'], 'requests': STATE['requests'],
            'cached': cache.size(), 'up': f'{up // 86400}d {up % 86400 // 3600}h {up % 3600 // 60}m'}
