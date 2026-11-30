"""Tests of the complete dashboard: formats, empty state and safe HTML."""
import json
import re

import pytest
from flask import Flask, render_template

from myapp.analytics.analytics_data import AnalyticsData
from myapp.analytics.country_metrics import CountrySearch
from myapp.analytics.dashboard import build_dashboard, decimal, duration, percent
from myapp.analytics.storage import JsonStorage

ALGORITHMS = {"ours": "Custom score", "bm25": "BM25"}
SORTS = {"relevance": "Relevance", "price_asc": "Price: low to high"}


@pytest.fixture
def data(tmp_path):
    return AnalyticsData(JsonStorage(tmp_path / "analytics.json"))


def render(data, demo=(), simulated=False, has_demo=False):
    app = Flask(__name__, root_path=str(__import__("pathlib").Path(__file__).parents[1]))
    app.add_url_rule("/dashboard", "dashboard", lambda: "")
    with app.test_request_context():
        return render_template("dashboard.html", page_title="Dashboard", has_demo=has_demo,
                               dashboard=build_dashboard(data, {}, ALGORITHMS, SORTS, demo, simulated))


def test_formats():
    assert (percent(None), percent(0), percent(0.1234)) == ("–", "0.0%", "12.3%")
    assert (decimal(None), decimal(0.5), decimal(2, 1)) == ("–", "0.50", "2.0")
    assert (duration(None), duration(0), duration(59.7), duration(125)) == ("–", "0 s", "1 min 0 s", "2 min 5 s")


def test_empty_dashboard_has_no_charts_and_no_fake_zeros(data):
    content = build_dashboard(data, {}, ALGORITHMS, SORTS)
    assert content["charts"] == {}
    values = {item["label"]: item["value"] for item in content["indicators"]}
    assert (values["Searches"], values["Query CTR"], values["Median dwell time"]) == ("0", "–", "–")
    assert "No data yet" in render(data)


def test_names_are_shown_safely_and_without_product_ids(data):
    session = data.start_or_resume_session("v1", "", None)
    query = "</script><script>alert(1)</script>"
    search = data.record_search(
        data.new_id(), session.session_id, query, result_pids=["SECRETPID"], total_found=1,
        match_mode="and", ignored_words=[], search_time_ms=1.0, main_sub_category="Topwear")
    name = "<b>A very long product name that does not fit in the chart</b>"
    data.record_click(session.session_id, "SECRETPID", name, search.search_id)

    html = render(data)
    assert "SECRETPID" not in html
    assert "<script>alert" not in html and "<b>A very" not in html
    charts = json.loads(re.search(r'id="dashboard-charts">(.*?)</script>', html, re.S).group(1))
    assert charts["products"]["fullLabels"] == [name]
    assert charts["products"]["labels"][0].endswith("…")
    assert charts["algorithms"]["values"] == [1, None]
    assert "Small sample" in html and "Custom score" in html


def test_real_zeros_are_shown_and_are_not_missing_data(data):
    session = data.start_or_resume_session("v1", "", None)
    data.record_search(
        data.new_id(), session.session_id, "jeans", result_pids=["A"], total_found=1,
        match_mode="and", ignored_words=[], search_time_ms=1.0, main_sub_category="Topwear")
    charts = build_dashboard(data, {}, ALGORITHMS, SORTS)["charts"]
    assert charts["algorithms"]["values"] == [0, None]
    assert charts["ranks"]["values"] == [0]
    assert charts["filters"]["values"] == [0, 0, 0]
    assert "dwell" not in charts and "products" not in charts


def test_simulated_map_is_labelled_and_does_not_change_the_other_numbers(data):
    demo = [CountrySearch("ES", "Spain", "demo%d" % i, "blue jeans")
            for i in range(5)]
    without = build_dashboard(data, {}, ALGORITHMS, SORTS)
    content = build_dashboard(data, {}, ALGORITHMS, SORTS, demo)
    assert content["map"]["simulated"] and content["map"]["countries"]["ES"]["searches"] == 5
    for section in ("indicators", "quality", "interests", "missions", "behaviour", "website", "charts"):
        assert content[section] == without[section]
    assert not (data.visitors or data.sessions or data.searches)

    html = render(data, demo)
    assert "Simulated data" in html and "Spain" in html
    assert "Simulated data" not in render(data)
