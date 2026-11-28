"""Gunicorn settings, loaded automatically by `gunicorn app:app` from the project root.

Render provides the port in the PORT environment variable; each value below can be
overridden with an environment variable without editing this file.
"""
import os

# Listen on all interfaces at Render's assigned port (10000 is Render's default).
bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"

# One worker keeps memory within small instances (pandas + Bokeh are loaded per worker);
# threads let it serve chart requests concurrently. Raise WEB_CONCURRENCY on larger plans.
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
worker_class = "gthread"

# Load and clean the dataset once in the master process before workers start.
preload_app = True

# Chart payloads are built on first request; allow time for a cold start.
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
keepalive = 5

# Log to stdout/stderr so messages appear in the Render log stream.
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info")
