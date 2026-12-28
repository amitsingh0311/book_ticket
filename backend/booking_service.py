"""Standalone Booking/Inventory HTTP service entry point."""

import os

from flask import jsonify, request

from app.factory import create_app


application = create_app()


@application.before_request
def booking_surface_only():
    path = request.path
    allowed = (
        path.startswith("/health/")
        or path.startswith("/api/v1/holds/")
        or path == "/api/v1/bookings"
        or path.startswith("/api/v1/bookings/")
        or (path.startswith("/api/v1/shows/") and path.endswith("/holds"))
    )
    if not allowed:
        return jsonify({"error": {"code": "NOT_FOUND", "message": "Not found."}}), 404


if __name__ == "__main__":
    application.run(host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "5004")))
