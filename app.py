"""
Dewy – Aqara dew-point dashboard.

Routes:
  GET  /          → dashboard (redirect to /setup if not authenticated)
  GET  /setup     → show auth instructions + link
  GET  /callback  → OAuth redirect target; exchanges code for token
  GET  /api/sensors → JSON list of sensor readings (for polling)
"""

import os
import secrets

from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from dotenv import load_dotenv

from aqara_client import AqaraClient, AqaraAPIError

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET", secrets.token_hex(32))


def _client() -> AqaraClient:
    return AqaraClient(
        app_id=os.environ["AQARA_APP_ID"],
        app_key=os.environ["AQARA_APP_KEY"],
        key_id=os.environ["AQARA_KEY_ID"],
        region=os.environ.get("AQARA_REGION", "us"),
    )


# --------------------------------------------------------------------------- routes

@app.get("/")
def index():
    client = _client()
    if not client.is_authenticated:
        return redirect(url_for("setup"))
    return render_template("index.html")


@app.get("/setup")
def setup():
    client = _client()
    state = secrets.token_urlsafe(12)
    session["oauth_state"] = state
    redirect_uri = url_for("oauth_callback", _external=True)
    auth_url = client.get_auth_url(redirect_uri=redirect_uri, state=state)
    already_authed = client.is_authenticated
    return render_template("setup.html", auth_url=auth_url, already_authed=already_authed)


@app.get("/callback")
def oauth_callback():
    error = request.args.get("error")
    if error:
        return render_template("setup.html", error=f"Aqara declined access: {error}",
                               auth_url=None, already_authed=False), 400

    code = request.args.get("code")
    if not code:
        return render_template("setup.html", error="No auth code received.",
                               auth_url=None, already_authed=False), 400

    # state check (best-effort; Aqara may not forward it)
    expected = session.pop("oauth_state", None)
    received = request.args.get("state")
    if expected and received and expected != received:
        return render_template("setup.html", error="State mismatch – possible CSRF.",
                               auth_url=None, already_authed=False), 400

    try:
        client = _client()
        client.exchange_auth_code(code)
    except AqaraAPIError as exc:
        return render_template("setup.html", error=str(exc),
                               auth_url=None, already_authed=False), 400

    return redirect(url_for("index"))


@app.get("/api/sensors")
def api_sensors():
    try:
        client = _client()
        if not client.is_authenticated:
            return jsonify({"error": "Not authenticated. Visit /setup first."}), 401
        readings = client.get_sensor_readings()
        return jsonify({"sensors": readings})
    except AqaraAPIError as exc:
        return jsonify({"error": str(exc), "code": exc.code}), 502
    except Exception as exc:  # noqa: BLE001
        app.logger.exception("Unexpected error in /api/sensors")
        return jsonify({"error": str(exc)}), 500


# --------------------------------------------------------------------------- entry

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host=host, port=port, debug=debug)
