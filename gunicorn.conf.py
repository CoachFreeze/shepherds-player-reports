# Read by gunicorn on its own from the folder it starts in (Render's start command needs no change). The workers, threads and
# timeout stay on the start command (render.yaml, Procfile). Memory hooks: see memory.py (Dec 2026, after the Dec 26 restart).


def post_worker_init(worker):
    import memory
    memory.limit_pools()
    worker.log.info(f'memory: {memory.rss_mb()} MB at start (fresh process at {memory.RESTART_MB} MB)')


def post_request(worker, req, environ, resp):
    import memory
    if memory.after_request(worker.log.info) and worker.alive:
        worker.alive = False          # gunicorn finishes the pages in progress, then starts a fresh process
