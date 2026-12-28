"""Standalone Catalog service entry point for the incremental extraction."""

import os

import redis
from flask import Flask, jsonify
from flask_cors import CORS

from app.catalogue.routes import catalogue_bp
from app.config import CONFIG_BY_ENV
from app.extensions import db
from app.health import health_bp


def create_catalog_app() -> Flask:
    app = Flask(__name__)
    selected_env = os.getenv("APP_ENV", "development")
    app.config.from_object(CONFIG_BY_ENV.get(selected_env, CONFIG_BY_ENV["development"]))
    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGIN"]}})
    db.init_app(app)
    app.extensions["redis"] = redis.Redis.from_url(
        app.config["REDIS_URL"],
        decode_responses=True,
        socket_timeout=app.config["REDIS_SOCKET_TIMEOUT"],
        socket_connect_timeout=app.config["REDIS_SOCKET_CONNECT_TIMEOUT"],
    )
    # Admin authorization uses the shared JWT/user store during extraction;
    # identity endpoints remain on the public API.
    from app.admin import catalogue_admin
    app.register_blueprint(catalogue_admin)
    app.register_blueprint(catalogue_bp)
    app.register_blueprint(health_bp)

    @app.get("/health/live")
    def live():
        return jsonify({"status": "ok", "service": "catalog"})

    return app


application = create_catalog_app()

if __name__ == "__main__":
    application.run(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "5002")))
