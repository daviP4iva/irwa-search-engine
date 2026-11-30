"""Integration tests of the Flask tracking: cookie, page views and the /track endpoints."""
from types import SimpleNamespace

import pytest
from flask import Flask, abort, g, redirect

from myapp.analytics.analytics_data import AnalyticsData
from myapp.analytics.storage import JsonStorage
from myapp.analytics.tracking import init_tracking, results_url


@pytest.fixture
def data(tmp_path):
    return AnalyticsData(JsonStorage(tmp_path / "analytics.json"))


@pytest.fixture
def app(data):
    app = Flask(__name__)
    app.secret_key = "test"
    init_tracking(app, data, {"P1": SimpleNamespace(title="Blue jeans")})

    @app.route("/")
    def index():
        return "home"

    @app.route("/search")
    def search():
        return redirect("/")

    @app.route("/doc_details")
    def doc_details():
        click = data.record_click(g.analytics_session.session_id, "P1", "Blue jeans") \
            if g.analytics_session else None
        return click.click_id if click else "not tracked"

    @app.route("/dashboard")
    def dashboard():
        return "dashboard"

    @app.route("/missing")
    def missing():
        abort(404)

    return app


def test_visitor_cookie_is_persistent_and_protected(app, data):
    client = app.test_client()
    cookie = client.get("/").headers["Set-Cookie"]
    assert "Expires=" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie
    client.get("/")
    assert len(data.visitors) == len(data.sessions) == 1


def test_dashboard_and_static_files_are_not_tracked(app, data):
    client = app.test_client()
    client.get("/dashboard")
    client.get("/static/none.css")
    assert not data.visitors


def test_bots_are_not_recorded_and_the_page_still_works(app, data):
    client = app.test_client()
    bot = {"User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1)"}
    assert client.get("/doc_details", headers=bot).get_data(as_text=True) == "not tracked"
    assert not (data.visitors or data.sessions or data.clicks)


def test_head_and_prefetch_requests_are_ignored(app, data):
    client = app.test_client()
    client.head("/")
    client.get("/", headers={"Sec-Purpose": "prefetch;prerender"})
    assert not data.visitors


def test_dwell_time_can_only_be_sent_by_its_visitor(app, data):
    client = app.test_client()
    click_id = client.get("/doc_details").get_data(as_text=True)
    url = "/track/click/" + click_id + "/dwell"
    assert client.post(url, json={"dwell_ms": 500}).status_code == 204
    assert data.clicks[click_id].dwell_ms == 500
    assert app.test_client().post(url, json={"dwell_ms": 500}).status_code == 403
    other = app.test_client()
    other.get("/")
    assert other.post(url, json={"dwell_ms": 500}).status_code == 404


@pytest.mark.parametrize("payload", [
    [], {}, {"dwell_ms": -1}, {"dwell_ms": "5"}, {"dwell_ms": True}, {"dwell_ms": None}])
def test_invalid_dwell_times_are_rejected(app, payload):
    client = app.test_client()
    click_id = client.get("/doc_details").get_data(as_text=True)
    assert client.post("/track/click/" + click_id + "/dwell", json=payload).status_code == 400


def test_reload_removes_the_repeated_click(app, data):
    client = app.test_client()
    first, second = (client.get("/doc_details").get_data(as_text=True) for _ in range(2))
    url = "/track/click/{}/reload"
    assert client.post(url.format(second), data="x").status_code == 400  # only JSON
    assert client.post(url.format(second), json={}).status_code == 204
    assert client.post(url.format(first), json={}).status_code == 204
    assert list(data.clicks) == [first]
    assert client.post(url.format("fake"), json={}).status_code == 404


def test_non_json_and_large_bodies_are_rejected(app):
    client = app.test_client()
    client.get("/")
    assert client.post("/track/original-website", data="{}").status_code == 400
    assert client.post("/track/original-website", json={"pid": "x" * 5000}).status_code == 413


def test_original_website_click_is_stored(app, data):
    client = app.test_client()
    client.get("/")
    body = {"pid": "P1", "search_id": None}
    assert client.post("/track/original-website", json=body).status_code == 204
    assert next(iter(data.clicks.values())).product_name == "Blue jeans"
    for bad in ({**body, "pid": "NOPE"}, {**body, "pid": ["P1"]}, {**body, "search_id": 3}):
        assert client.post("/track/original-website", json=bad).status_code == 400
    assert len(data.clicks) == 1


def test_cookie_only_keeps_the_visitor_id_and_the_chosen_ranking(app):
    client = app.test_client()
    with client.session_transaction() as cookie:
        cookie["last_search_query"] = "private query"  # saved by an older version
        cookie["algorithm"] = "w2v"
    client.get("/")
    with client.session_transaction() as cookie:
        assert set(cookie) - {"_permanent"} == {"visitor_id", "algorithm"}
        assert cookie["algorithm"] == "w2v"


def test_results_url_keeps_the_filters_but_not_the_ranking(app, data):
    current = data.start_or_resume_session("v1", "", None)
    options = dict(result_pids=["P1"], total_found=1, match_mode="and", ignored_words=[],
                   search_time_ms=1.0, main_sub_category=None)
    search = data.record_search("s1", current.session_id, "blue & red", min_rating=4.0,
                                sort_by="price_asc", algorithm="bm25", **options)
    with app.test_request_context():
        url = results_url(search)
        assert results_url(None) is None
    with app.test_request_context(url):
        from flask import request
        assert request.path == "/search"
        assert request.args.to_dict() == {
            "q": "blue & red", "min_rating": "4.0", "sort": "price_asc"}
