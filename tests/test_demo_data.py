"""Tests of the simulated data: it is valid, labelled, and never mixed with the real data."""
import json
from pathlib import Path

import pytest

from myapp.analytics.dashboard import build_dashboard
from myapp.analytics.demo_data import load_demo_tables, show_simulated
from tests.test_dashboard import ALGORITHMS, SORTS, data, render  # noqa: F401 (data is a fixture)

DEMO_FILE = Path(__file__).parents[1] / "data" / "demo_analytics.json"
ALL_ALGORITHMS = {"ours": "Custom score", "bm25": "BM25", "tfidf": "TF-IDF", "w2v": "Word2Vec"}


@pytest.fixture(scope="module")
def demo():
    return load_demo_tables(DEMO_FILE)


def test_demo_file_is_marked_as_simulated():
    assert "SIMULATED" in json.loads(DEMO_FILE.read_text(encoding="utf-8"))["note"]


def test_all_the_ids_of_the_demo_file_are_connected(demo):
    assert all(s.visitor_id in demo.visitors for s in demo.sessions.values())
    assert all(m.visitor_id in demo.visitors for m in demo.missions.values())
    for search in demo.searches.values():
        assert search.session_id in demo.sessions and search.mission_id in demo.missions
        assert search.root_search_id in demo.searches
    for click in demo.clicks.values():
        search = demo.searches[click.search_id]
        assert click.session_id in demo.sessions
        assert click.pid in (search.rag_pids if click.rank is None
                             else [search.result_pids[click.rank - 1]])


def test_demo_data_fills_all_the_charts(demo):
    content = build_dashboard(demo, {}, ALL_ALGORITHMS, SORTS, simulated=True)
    assert set(content["charts"]) == {"algorithms", "ranks", "outcomes", "dwell", "words",
                                      "products", "filters", "hours"}
    assert all(value is not None for value in content["charts"]["algorithms"]["values"])
    assert all(item["value"] not in ("0", "–") for item in content["indicators"])
    assert content["missions"]["total"] > 10


def test_simulated_view_labels_every_title_and_has_a_link_to_the_real_data(demo):
    html = render(demo, simulated=True, has_demo=True)
    titles = [part.split("</h", 1)[0] for level in "123" for part in html.split("<h" + level)[1:]]
    assert len(titles) > 12
    assert all("(simulated data)" in " ".join(title.split()) for title in titles)
    assert "data=real" in html


def test_real_view_is_not_labelled_as_simulated_and_has_a_link_to_the_demo(data):  # noqa: F811
    html = render(data, has_demo=True)
    assert "(simulated data)" not in html
    assert "data=simulated" in html
    assert "data=simulated" not in render(data, has_demo=False)


def test_real_map_with_simulated_fallback_keeps_its_own_notice(data):  # noqa: F811
    from myapp.analytics.country_metrics import CountrySearch
    rows = [CountrySearch("ES", "Spain", "demo%d" % i, "jeans") for i in range(3)]
    assert "dash-simulated" in render(data, rows)
    assert "dash-simulated" not in render(data, rows, simulated=True)


@pytest.mark.parametrize("requested, has_demo, expected", [
    (None, True, True), ("simulated", True, True), ("other", True, True), ("real", True, False),
    (None, False, False), ("simulated", False, False)])
def test_view_selection(requested, has_demo, expected):
    assert show_simulated(requested, has_demo) is expected


def test_missing_or_damaged_demo_file_only_disables_the_demo(tmp_path, caplog):
    assert load_demo_tables(tmp_path / "missing.json") is None
    damaged = tmp_path / "damaged.json"
    damaged.write_text("{broken")
    assert load_demo_tables(damaged) is None
    assert "simulated" in caplog.text
    assert damaged.read_text() == "{broken"
