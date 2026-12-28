from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from unittest.mock import Mock

from app.factory import create_app


class ProxyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.respond(200)

    def do_POST(self):
        # Consume the forwarded body before replying. Windows can reset a
        # local HTTP connection when the test server leaves request bytes unread.
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self.respond(202)

    def respond(self, status):
        body = json.dumps({"path": self.path, "authorization": self.headers.get("Authorization")}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def test_gateway_preserves_catalog_and_payment_routes():
    server = ThreadingHTTPServer(("127.0.0.1", 0), ProxyHandler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        app = create_app("testing")
        app.extensions["redis"] = Mock()
        app.config["CATALOG_SERVICE_URL"] = f"http://127.0.0.1:{server.server_port}"
        app.config["PAYMENT_SERVICE_URL"] = f"http://127.0.0.1:{server.server_port}"
        app.config["BOOKING_SERVICE_URL"] = f"http://127.0.0.1:{server.server_port}"
        client = app.test_client()

        catalogue = client.get("/api/v1/events?search=music")
        assert catalogue.status_code == 200
        assert catalogue.get_json()["path"] == "/api/v1/events?search=music"

        payment = client.post(
            "/api/v1/payments",
            json={"booking_id": "booking"},
            headers={"Authorization": "Bearer forwarded-token"},
        )
        assert payment.status_code == 202
        assert payment.get_json()["path"] == "/api/v1/payments"
        assert payment.get_json()["authorization"] == "Bearer forwarded-token"

        booking = client.get("/api/v1/bookings")
        assert booking.status_code == 200
        assert booking.get_json()["path"] == "/api/v1/bookings"
    finally:
        server.shutdown()
        server.server_close()


def test_reset_returns_unavailable_without_retry(monkeypatch):
    app = create_app("testing")
    app.config["BOOKING_SERVICE_URL"] = "http://booking.invalid"
    upstream = Mock(side_effect=ConnectionResetError())
    monkeypatch.setattr("app.factory.urlopen", upstream)
    response = app.test_client().post("/api/v1/bookings", json={})
    assert response.status_code == 503
    assert response.json["error"]["code"] == "BOOKING_SERVICE_UNAVAILABLE"
    upstream.assert_called_once()
