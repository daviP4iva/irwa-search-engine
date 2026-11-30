"""Unit tests of the dashboard metrics, with small cases that can be calculated by hand."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from myapp.analytics import search_metrics, usage_metrics
from myapp.analytics.analytics_data import AnalyticsData
from myapp.analytics.grouping import by_ranking, by_search, group_searches, ordered_tables
from myapp.analytics.storage import JsonStorage

CHROME = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
LABELS = {"ours": "Custom score", "bm25": "BM25"}


class World:
    """Small helper to create visits, searches and clicks."""

    def __init__(self, path):
        self.now = datetime(2026, 11, 30, 23, 30, tzinfo=timezone.utc)
        self.data = AnalyticsData(JsonStorage(path), clock=lambda: self.now)

    def wait(self, seconds):
        self.now += timedelta(seconds=seconds)

    def visit(self, visitor="v1", user_agent=CHROME):
        return self.data.start_or_resume_session(visitor, user_agent, None)

    def search(self, session, query, pids=("A", "B", "C"), category="Topwear", **options):
        self.wait(1)
        return self.data.record_search(
            self.data.new_id(), session.session_id, query, result_pids=list(pids),
            total_found=len(pids), match_mode="and" if pids else "none", ignored_words=[],
            search_time_ms=1.0, main_sub_category=category if pids else None, **options)

    def click(self, search, pid, from_ai=False):
        self.wait(1)
        return self.data.record_click(search.session_id, pid, "Product " + pid,
                                      search.search_id, from_ai)

    @property
    def tables(self):
        return ordered_tables(self.data)

    def searches(self):
        return group_searches(self.tables, by_search)

    def rankings(self):
        return group_searches(self.tables, by_ranking)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path / "analytics.json")


# ---------- algorithm comparison ----------

def compare(world):
    rows = search_metrics.algorithm_comparison(world.rankings(), LABELS)
    return {row["key"]: row for row in rows}


def test_searches_without_clicks_count_as_zero_in_mrr(world):
    session = world.visit()
    world.click(world.search(session, "q0", algorithm="ours"), "A")
    world.search(session, "q1", algorithm="ours")
    for i in range(2):
        world.click(world.search(session, "b%d" % i, algorithm="bm25"), "B")
    rows = compare(world)
    assert (rows["ours"]["mrr"], rows["ours"]["ctr"], rows["ours"]["position"]) == (0.5, 0.5, 1)
    assert (rows["bm25"]["mrr"], rows["bm25"]["ctr"], rows["bm25"]["position"]) == (0.5, 1, 2)
    assert rows["ours"]["searches"] == 2


def test_the_first_click_is_used_even_if_it_is_not_the_best_rank(world):
    search = world.search(world.visit(), "jeans")
    world.click(search, "C")
    world.click(search, "A")
    assert compare(world)["ours"]["mrr"] == pytest.approx(1 / 3)


def test_coming_back_to_the_results_is_not_a_new_search(world):
    session = world.visit()
    world.click(world.search(session, "jeans"), "B")
    world.click(world.search(session, "jeans"), "A")
    assert (compare(world)["ours"]["searches"], compare(world)["ours"]["mrr"]) == (1, 0.5)


def test_each_algorithm_gets_only_its_own_clicks(world):
    session = world.visit()
    world.search(session, "jeans", algorithm="ours")
    world.click(world.search(session, "jeans", algorithm="bm25"), "A")
    world.search(session, "jeans", algorithm="ours")  # back to the first one
    rows = compare(world)
    assert (rows["ours"]["searches"], rows["ours"]["mrr"]) == (1, 0)
    assert (rows["bm25"]["searches"], rows["bm25"]["mrr"]) == (1, 1)


def test_only_relevance_order_and_clicks_in_the_list_are_compared(world):
    session = world.visit()
    world.click(world.search(session, "price", sort_by="price_asc"), "A")
    world.search(session, "nothing", pids=[])
    ai = world.search(session, "ai")
    world.data.record_rag(ai.search_id, "match", ["A"])
    world.click(ai, "A", from_ai=True)
    world.click(world.search(session, "list"), "B")
    row = compare(world)["ours"]
    assert (row["searches"], row["ai_only"], row["mrr"]) == (2, 1, 0.25)


def test_ai_click_before_a_list_click_is_not_the_first_click(world):
    search = world.search(world.visit(), "jeans")
    world.data.record_rag(search.search_id, "match", ["A"])
    world.click(search, "A", from_ai=True)
    world.click(search, "B")
    row = compare(world)["ours"]
    assert (row["mrr"], row["ai_only"]) == (0.5, 0)
    assert search_metrics.ctr_by_rank(world.rankings())[0]["clicked"] == 0


def test_algorithm_without_data_is_empty_and_not_zero(world):
    row = compare(world)["bm25"]
    assert (row["searches"], row["mrr"], row["ctr"], row["position"]) == (0, None, None, None)


def test_algorithm_unknown_to_the_app_is_still_shown(world):
    world.search(world.visit(), "jeans", algorithm="old")
    assert compare(world)["old"]["label"] == "old"


# ---------- search quality ----------

def test_ctr_by_rank_uses_the_searches_that_reached_each_rank(world):
    session = world.visit()
    first = world.search(session, "one", pids=["A", "B"])
    world.click(first, "A")
    world.click(first, "A")  # same product again: the search is counted once
    world.search(session, "two", pids=["A"])
    rows = search_metrics.ctr_by_rank(world.rankings())
    assert [(r["rank"], r["shown"], r["clicked"], r["ctr"]) for r in rows] == [
        (1, 2, 1, 0.5), (2, 1, 0, 0)]


def test_outcomes_separate_no_results_from_no_clicks(world):
    session = world.visit()
    world.search(session, "empty", pids=[])
    world.search(session, "ignored")
    world.search(session, "ignored", pids=[], min_rating=4.0)  # it had products before the filter
    world.click(world.search(session, "good"), "A")
    result = search_metrics.search_outcomes(world.searches())
    assert (result["no_results"], result["no_click"], result["clicked"]) == (1, 1, 1)
    assert [(r["query"], r["outcome"]) for r in result["queries"]] == [
        ("empty", "No results"), ("ignored", "No click")]


def test_failed_queries_are_joined_ignoring_case_and_spaces(world):
    world.search(world.visit("v1"), "Blue  Jeans")
    world.search(world.visit("v2"), "blue jeans")
    assert [r["times"] for r in search_metrics.search_outcomes(world.searches())["queries"]] == [2]


def test_dwell_time_ignores_missing_values_and_direct_visits(world):
    search = world.search(world.visit(), "jeans")
    clicks = [world.click(search, "A") for _ in range(4)]
    direct = world.data.record_click(search.session_id, "A", "Product A")
    world.wait(300)
    for click, dwell in zip(clicks, (5000, 20000, 60000)):
        world.data.record_dwell("v1", click.click_id, dwell)
    world.data.record_dwell("v1", direct.click_id, 1000)
    result = search_metrics.dwell_times(world.tables)
    assert (result["median_seconds"], result["measured"], result["total"]) == (20, 3, 4)
    assert result["short"] == 1
    assert sum(row["clicks"] for row in result["buckets"]) == 3
    assert {row["label"]: row["clicks"] for row in result["buckets"]}["1–3 min"] == 1


def test_overview(world):
    session = world.visit()
    ai = world.search(session, "jeans")
    world.search(session, "jeans", min_rating=4.0)
    world.data.record_rag(ai.search_id, "match", ["A"])
    world.click(ai, "A", from_ai=True)
    world.search(session, "other")
    world.search(session, "nothing", pids=[])
    result = search_metrics.overview(world.tables, world.searches())
    assert (result["visitors"], result["sessions"], result["searches"]) == (1, 1, 3)
    assert result["query_ctr"] == 0.5  # 1 of the 2 searches with products
    assert result["no_results_rate"] == pytest.approx(1 / 3)
    assert result["median_dwell_seconds"] is None


# ---------- what people want ----------

def test_top_products_use_names_and_ctr_per_search(world):
    session = world.visit()
    search = world.search(session, "jeans", pids=["A", "B"])
    world.click(search, "A")
    world.click(search, "A")
    world.search(session, "jeans", pids=["A", "B"])
    world.search(session, "other", pids=["A"])
    world.data.record_click(session.session_id, "B", "Product B")  # direct
    corpus = {"A": SimpleNamespace(brand="Puma")}
    rows = usage_metrics.top_products(world.tables, world.searches(), corpus)
    assert rows == [
        {"name": "Product A", "brand": "Puma", "clicks": 2, "shown": 2, "clicked": 1, "ctr": 0.5},
        {"name": "Product B", "brand": None, "clicks": 1, "shown": 1, "clicked": 0, "ctr": 0}]


def test_top_words_join_variants_and_ignore_repeats(world):
    session = world.visit()
    world.search(session, "the jeans jeans")
    world.search(session, "the jeans jeans", min_rating=4.0)
    world.search(session, "blue Jean")
    world.search(session, "jeans men")
    rows = usage_metrics.top_words(world.searches())
    assert (rows[0]["word"], rows[0]["searches"], rows[0]["share"]) == ("jeans", 3, 1)
    assert {row["word"] for row in rows} == {"jeans", "blue", "men"}


def test_missions_show_their_queries_and_sessions(world):
    world.click(world.search(world.visit(), "blue jeans"), "A")
    world.wait(3600)
    session = world.visit()
    world.search(session, "slim blue jeans")
    world.search(session, "slim blue jeans")
    world.search(session, "red kurta", category="Kurtas")
    result = usage_metrics.mission_summary(world.data, world.tables, world.searches())
    assert (result["total"], result["searches_per_mission"], result["several_sessions_rate"]) == (2, 1.5, 0.5)
    assert [m["queries"] for m in result["missions"]] == [["red kurta"], ["blue jeans", "slim blue jeans"]]
    assert (result["missions"][1]["sessions"], result["missions"][1]["clicks"]) == (2, 1)


# ---------- how people use the site ----------

def test_filters_are_counted_once_per_search_and_algorithms_are_not_filters(world):
    session = world.visit()
    world.search(session, "jeans")
    world.search(session, "jeans", min_rating=4.0)
    world.search(session, "jeans", min_rating=3.0, sort_by="price_asc")
    world.search(session, "shirt")
    world.search(session, "shirt", algorithm="bm25")
    world.search(session, "free", min_price=0.0)
    result = usage_metrics.filter_usage(
        world.searches(), {"relevance": "Relevance", "price_asc": "Price: low to high"})
    assert [(r["label"], r["searches"]) for r in result["filters"]] == [
        ("Minimum rating", 1), ("Minimum price", 1), ("Maximum price", 0)]
    assert result["any_filter_rate"] == pytest.approx(2 / 3)
    assert [(r["label"], r["searches"]) for r in result["sorting"]] == [("Price: low to high", 1)]


def test_website_usage_bounce_and_local_hour(world):
    world.visit("bounced")
    world.data.record_click(world.visit("clicked").session_id, "A", "Product A")
    world.visit("long")
    searched = world.visit("searched")
    world.wait(10)
    world.visit("bounced")  # exactly 10 seconds is still a bounce
    world.wait(1)
    world.visit("long")
    world.search(searched, "jeans")
    world.search(searched, "jeans", min_rating=4.0)
    result = usage_metrics.website_usage(world.tables, world.searches())
    assert result["bounce_rate"] == 0.25
    assert result["searches_per_session"] == 0.25
    assert result["hours"][0]["sessions"] == 4  # 23:30 UTC is 00:30 in Spain
    assert len(result["hours"]) == 24
    assert result["devices"] == [{"label": "Computer", "sessions": 4, "share": 1}]
    assert result["browsers"] == [{"label": "Chrome", "sessions": 4, "share": 1}]


def test_empty_data_does_not_fail(world):
    tables, searches = world.tables, world.searches()
    assert search_metrics.ctr_by_rank(world.rankings()) == []
    assert search_metrics.dwell_times(tables)["median_seconds"] is None
    assert search_metrics.search_outcomes(searches)["queries"] == []
    assert usage_metrics.top_products(tables, searches, {}) == []
    assert usage_metrics.top_words(searches) == []
    assert usage_metrics.mission_summary(world.data, tables, searches)["searches_per_mission"] is None
    assert usage_metrics.filter_usage(searches, {})["any_filter_rate"] is None
    assert usage_metrics.website_usage(tables, searches)["bounce_rate"] is None
