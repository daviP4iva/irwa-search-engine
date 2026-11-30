"""Connects the analytics tables to Flask: visitor cookie, sessions and data sent by track.js."""
from datetime import timedelta
from typing import Any, Mapping, Optional

from flask import Blueprint, Flask, abort, g, request, session, url_for

from myapp.analytics.analytics_data import AnalyticsData
from myapp.analytics.models import Search
from myapp.analytics.user_context import is_bot

TRACKED_PAGES = {"index", "search", "doc_details"}  # names of the view functions in web_app.py
COOKIE_LIFETIME = timedelta(days=365)  # long, to recognise missions that take days or weeks
COOKIE_KEYS = {"visitor_id", "algorithm", "_permanent"}  # algorithm: ranking selector of web_app.py
MAX_BODY_BYTES = 4096


def results_url(search: Optional[Search]) -> Optional[str]:
    """URL that repeats a stored search with its filters and order.

    ?algo= is left out so it does not override the ranking selector.
    """
    if search is None:
        return None
    return url_for("search", q=search.query, min_rating=search.min_rating,
                   min_price=search.min_price, max_price=search.max_price,
                   sort=search.sort_by)


def _read_json() -> dict:
    """JSON body only (other sites cannot send it without permission)."""
    if (request.content_length or 0) > MAX_BODY_BYTES:
        abort(413)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400)
    return body


def init_tracking(app: Flask, data: AnalyticsData, corpus: Mapping[str, Any]) -> None:
    """Add tracking to the app.

    Views read g.analytics_session (None if not tracked). Only real pages are tracked,
    not static files, the dashboard or /track. Bots are not recorded.
    """
    app.permanent_session_lifetime = COOKIE_LIFETIME
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    @app.before_request
    def start_tracking() -> None:
        g.analytics_session = None
        is_prefetch = "prefetch" in request.headers.get("Sec-Purpose", "")
        user_agent = request.headers.get("User-Agent")
        if request.endpoint not in TRACKED_PAGES or request.method == "HEAD" or is_prefetch \
                or is_bot(user_agent):
            return
        # the cookie only holds the visitor id and the ranking: it is readable, so no private data
        for key in set(session) - COOKIE_KEYS:
            session.pop(key)
        if "visitor_id" not in session:
            session["visitor_id"] = data.new_id()
        session.permanent = True
        g.analytics_session = data.start_or_resume_session(
            session["visitor_id"], user_agent, request.remote_addr)

    app.register_blueprint(_create_blueprint(data, corpus))


def _create_blueprint(data: AnalyticsData, corpus: Mapping[str, Any]) -> Blueprint:
    track = Blueprint("track", __name__, url_prefix="/track")

    def known_visitor() -> str:
        visitor_id: Optional[str] = session.get("visitor_id")
        if visitor_id not in data.visitors:
            abort(403)
        return visitor_id

    @track.post("/click/<click_id>/dwell")
    def record_dwell(click_id: str):
        """Dwell time of a product, when the visitor comes back to the results: {dwell_ms}."""
        visitor_id = known_visitor()
        dwell_ms = _read_json().get("dwell_ms")
        # type() and not isinstance(): in Python True is also an int
        if type(dwell_ms) is not int or dwell_ms < 0:
            abort(400)
        if not data.record_dwell(visitor_id, click_id, dwell_ms):
            abort(404)
        return "", 204

    @track.post("/click/<click_id>/reload")
    def remove_reload(click_id: str):
        """Details page reloaded: remove the repeated click."""
        visitor_id = known_visitor()
        _read_json()
        if not data.remove_reload(visitor_id, click_id):
            abort(404)
        return "", 204

    @track.post("/original-website")
    def original_website():
        """Click on "View on original website" in the results: {pid, search_id}.

        Sent by the browser because the link leaves our site; it counts as activity.
        The same link on the details page is not recorded (it already has a click).
        """
        visitor_id = known_visitor()
        body = _read_json()
        pid, search_id = body.get("pid"), body.get("search_id")
        if not isinstance(pid, str) or pid not in corpus \
                or not (search_id is None or isinstance(search_id, str)):
            abort(400)
        current = data.start_or_resume_session(
            visitor_id, request.headers.get("User-Agent"), request.remote_addr)
        data.record_click(current.session_id, pid, corpus[pid].title, search_id)
        return "", 204

    return track
