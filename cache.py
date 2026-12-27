"""Small in-memory cache for the heavy whole-program calculations (every hitter's stats, team dashboards, profile pages).

Results are kept per worker process and thrown away the moment any stored data file changes (an upload, a retag, a roster or
bio edit...), detected from file modification times, so a page can never show numbers older than the data on disk.
Set DUGOUT_TRACER_CACHE=off to switch it off entirely (every call computes fresh, exactly as before).

Memory (Dec 2026): a cached result is about half a MB to a few MB, and on a quiet week no data file changes, so nothing used to clear
them; up to 300 piled up (keys include the day, date ranges and filters) on a 512 MB server, and Render restarted it on Dec 26.
Now at most MAX_ENTRIES are kept, the least recently used go first, and a result nobody has opened for MAX_IDLE seconds is dropped.
"""
import functools
import os
import threading
import time

import settings
import store

_LOCK = threading.Lock()
_STATE = {'ver': None, 'mem': {}}
MAX_ENTRIES = int(settings.get('CACHE_ENTRIES') or 80)
MAX_IDLE = 6 * 3600                  # seconds; a result unused this long is dropped
_SKIP = {'usage.json', 'upload_log.json', 'pitch_clips_cache.json'}       # these change on every page view / upload and feed none of the cached numbers
_DIRS = ('', 'outings', 'rosters', 'team', 'scouting', 'schedules')


def enabled():
    return not settings.off('CACHE')


def data_version():
    """A fingerprint of every stored JSON data file (name, modified time, size)."""
    sig = []
    for sub in _DIRS:
        d = os.path.join(store.DATA_DIR, sub)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for f in names:
            if f.endswith('.json') and f not in _SKIP:
                try:
                    st = os.stat(os.path.join(d, f))
                except OSError:
                    continue
                sig.append((sub, f, st.st_mtime_ns, st.st_size))
    for sub in ('headshots', 'logos'):               # photos feed the cached profile pages too
        d = os.path.join(store.DATA_DIR, sub)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for f in names:
            try:
                st = os.stat(os.path.join(d, f))
            except OSError:
                continue
            sig.append((sub, f, st.st_mtime_ns, st.st_size))
    return hash(tuple(sig))


def size():
    return len(_STATE['mem'])


def _drop_idle(mem, now):
    """mem is kept least recently used first, so the idle ones are at the front."""
    while mem:
        k = next(iter(mem))
        if now - mem[k][0] < MAX_IDLE:
            break
        del mem[k]


def get_or_compute(key, fn):
    if not enabled():
        return fn()
    ver = data_version()
    now = time.time()
    with _LOCK:
        if _STATE['ver'] != ver:
            _STATE['ver'], _STATE['mem'] = ver, {}
        mem = _STATE['mem']
        hit = mem.pop(key, None)
        if hit is not None:
            mem[key] = (now, hit[1])        # back to the end: most recently used
            return hit[1]
        _drop_idle(mem, now)
    val = fn()
    with _LOCK:
        if _STATE['ver'] == ver:
            mem = _STATE['mem']
            mem.pop(key, None)
            while len(mem) >= MAX_ENTRIES:
                del mem[next(iter(mem))]
            mem[key] = (time.time(), val)
    return val


def _season_sig():
    """The seasons this viewer has picked (they live in his session). Class years and graduation depend on the season being viewed,
    so one coach's pick must never be served from another coach's cached result."""
    try:
        from flask import has_request_context, session
        if has_request_context():
            return tuple(sorted((session.get('season') or {}).items()))
    except Exception:
        pass
    return ()


def memo(fn):
    """Cache fn(*args, **kwargs) until the stored data changes. Arguments must be hashable."""
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        return get_or_compute((fn.__module__, fn.__qualname__, a, tuple(sorted(kw.items())), _season_sig()), lambda: fn(*a, **kw))
    wrapper.uncached = fn
    return wrapper
