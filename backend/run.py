"""Development entry point for the Flask-SocketIO server."""

import os

from app.factory import create_app
from app.realtime import socketio


application = create_app()


if __name__ == "__main__":
    if application.config["APP_ENV"] == "production":
        raise SystemExit("Use the production Gunicorn entry point.")
    socketio.run(
        application,
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "5000")),
        debug=application.debug,
        allow_unsafe_werkzeug=True,
    )
