"""Entry point for cPanel's Passenger (WSGI) runner.

cPanel serves Python applications through Passenger, which speaks WSGI.
FastAPI is ASGI, so a2wsgi adapts it for a normal request/response cycle.
This app has no WebSockets, streaming responses, or background tasks, so
the adapter loses nothing.

On cPanel, leave this file in the application root and set the startup
file to ``passenger_wsgi.py`` with entry point ``application``.
"""

from a2wsgi import WSGIMiddleware

from app.main import app as fastapi_app

application = WSGIMiddleware(fastapi_app)
