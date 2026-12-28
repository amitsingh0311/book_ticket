"""Flask application factory."""

import json
import os
from uuid import uuid4
import re
import time
from http.client import HTTPException
from threading import BoundedSemaphore
from urllib.error import HTTPError
from urllib.request import Request as URLRequest, urlopen

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from flask import Flask, g, jsonify, request
from flask import Response
from flask_cors import CORS
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeout

from app.config import CONFIG_BY_ENV
from app.extensions import db
from app.health import health_bp
from app.auth.routes import auth_bp
from app.catalogue.routes import catalogue_bp
from app.holds.routes import holds_bp
from app.bookings.routes import bookings_bp
from app.realtime import socketio
from app.common.metrics import REQUEST_LATENCY, REQUESTS


def create_app(config_name: str | None = None) -> Flask:
    """Create an isolated Flask app, which keeps tests and future workers safe."""
    app = Flask(__name__)
    selected_env = config_name or os.getenv("APP_ENV", "development")
    if selected_env not in CONFIG_BY_ENV:
        raise RuntimeError("Unknown APP_ENV")
    app.config.from_object(CONFIG_BY_ENV[selected_env])
    if selected_env == "production":
        from app.config import validate_production
        from werkzeug.middleware.proxy_fix import ProxyFix
        validate_production(app.config)
        # Only the private API behind the single edge proxy uses this setting.
        if os.getenv("TRUST_EDGE") == "1":
            app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
        app.logger.setLevel("INFO")
    app.config["APP_ENV"] = selected_env
    if app.testing:
        app.config["PAYMENT_PROVIDER"] = "SIMULATED"
    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGIN"]}})
    socketio_options = {
        "cors_allowed_origins": [app.config["CORS_ORIGIN"]],
        # Keep the Windows development server compatible with the Redis
        # message queue. Production deployment can use a gevent worker after
        # adding the required monkey patch before importing the app.
        "async_mode": "threading",
    }
    # The test client requires in-process transport; runtime workers use Redis
    # so separate workers can coordinate Socket.IO events.
    if selected_env != "testing":
        socketio_options["message_queue"] = app.config["SOCKETIO_REDIS_URL"]
    socketio.init_app(app, **socketio_options)

    db.init_app(app)
    app.extensions["redis"] = redis.Redis.from_url(
        app.config["REDIS_URL"],
        decode_responses=True,
        retry=Retry(NoBackoff(), 0),
        socket_timeout=app.config["REDIS_SOCKET_TIMEOUT"],
        socket_connect_timeout=app.config["REDIS_SOCKET_CONNECT_TIMEOUT"],
    )
    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    from app.admin import catalogue_admin, management
    from app.engagement import engagement
    app.register_blueprint(engagement)
    app.register_blueprint(management)
    app.register_blueprint(catalogue_admin)
    app.register_blueprint(catalogue_bp)
    app.register_blueprint(holds_bp)
    app.register_blueprint(bookings_bp)

    catalogue_paths = (
        re.compile(r"^/api/v1/(?:cities|events(?:/\d+(?:/shows)?)?|shows/\d+(?:/seats)?)$"),
        re.compile(r"^/api/v1/admin/(?:venues|auditoriums|shows|events)(?:/\d+)?(?:/cancel|/seats)?$"),
    )
    payment_paths = (
        re.compile(r"^/api/v1/payments(?:/[0-9a-fA-F-]+/(?:simulate|verify))?$"),
        re.compile(r"^/api/v1/webhooks/(?:payments|razorpay)$"),
    )
    booking_paths = (
        re.compile(r"^/api/v1/shows/\d+/holds$"),
        re.compile(r"^/api/v1/holds/[0-9a-fA-F-]+$"),
        re.compile(r"^/api/v1/bookings(?:/quote|/[0-9a-fA-F-]+(?:/cancel)?)?$"),
    )

    # Limit in-flight calls per upstream per gateway process. Leave pool
    # capacity for work outside the gateway (e.g. background consumers).
    routes = [
        (patterns, service, timeout, BoundedSemaphore(app.config["UPSTREAM_CONCURRENCY"]))
        for patterns, service, timeout in (
            (catalogue_paths, "CATALOG", 3),
            (payment_paths, "PAYMENT", 9),
            (booking_paths, "BOOKING", 5),
        )
    ]

    @app.before_request
    def start_request_timer():
        g.request_started_at = time.perf_counter()

    @app.before_request
    def proxy_service():
        for patterns, service, timeout, slots in routes:
            target = app.config.get(f"{service}_SERVICE_URL")
            if not target or not any(pattern.match(request.path) for pattern in patterns):
                continue
            headers = {k: v for k, v in request.headers
                       if k.lower() not in {"host", "content-length", "connection"}}
            outbound = URLRequest(
                f"{target}{request.full_path.rstrip('?')}",
                data=request.get_data() if request.method not in {"GET", "HEAD"} else None,
                headers=headers, method=request.method,
            )
            if slots.acquire(timeout=app.config["UPSTREAM_QUEUE_SECONDS"]):
                try:
                    try:
                        upstream = urlopen(outbound, timeout=timeout)
                    except HTTPError as exc:
                        upstream = exc
                    with upstream:
                        return Response(upstream.read(), status=upstream.status,
                                        content_type=upstream.headers.get("Content-Type"))
                except (OSError, HTTPException) as exc:
                    app.logger.warning("%s unavailable: %s", service, type(exc).__name__)
                finally:
                    slots.release()
            return jsonify({"error": {"code": f"{service}_SERVICE_UNAVAILABLE",
                                      "message": "Service temporarily unavailable."}}), 503
        return None

    @app.after_request
    def record_request_metrics(response):
        if request.headers.get("Authorization") or request.path.startswith(("/api/v1/bookings", "/api/v1/admin", "/api/v1/auth", "/api/v1/internal")):
            response.headers["Cache-Control"] = "private, no-store"
        endpoint = request.endpoint or "unknown"
        elapsed = time.perf_counter() - getattr(g, "request_started_at", time.perf_counter())
        if selected_env == "production":
            rid = uuid4().hex
            response.headers["X-Request-ID"] = rid
            # Never include raw paths, token-bearing queries, request bodies or headers.
            app.logger.info(json.dumps(dict(request_id=rid, endpoint=endpoint, method=request.method,
                                            status=response.status_code, latency_ms=round(elapsed * 1000, 2))))
        REQUESTS.labels(request.method, endpoint, str(response.status_code)).inc()
        REQUEST_LATENCY.labels(request.method, endpoint).observe(elapsed)
        return response

    @app.errorhandler(PoolTimeout)
    @app.errorhandler(OperationalError)
    def handle_database_operational_error(error):
        """Fail clearly when PostgreSQL is unavailable or cannot be reached."""
        db.session.rollback()
        app.logger.warning("Database dependency unavailable: %s", error.__class__.__name__)
        return jsonify({
            "error": {
                "code": "DEPENDENCY_UNAVAILABLE",
                "message": "The database is temporarily unavailable.",
            }
        }), 503

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    return app
