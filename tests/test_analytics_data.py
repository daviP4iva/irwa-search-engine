"""Unit tests of the analytics tables: sessions, searches, missions, clicks and JSON storage."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from myapp.analytics.analytics_data import AnalyticsData
from myapp.analytics.storage import AnalyticsStorageError, JsonStorage

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def forward(self, **delta):
        self.now += timedelta(**delta)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "analytics.json"


@pytest.fixture
def data(path, clock):
    return AnalyticsData(JsonStorage(path), clock=clock)


def visit(data, visitor="v1"):
    return data.start_or_resume_session(visitor, UA, "127.0.0.1")


def search(data, session, query, pids=("P1", "P2"), category="Topwear", **filters):
    return data.record_search(
        data.new_id(), session.session_id, query, result_pids=list(pids), total_found=len(pids),
        match_mode="and", ignored_words=[], search_time_ms=5.0, main_sub_category=category, **filters)


# ---------- sessions ----------

def test_session_continues_at_exactly_30_minutes(data, clock):
    first = visit(data)
    clock.forward(minutes=30)
    assert visit(data).session_id == first.session_id


def test_new_session_after_more_than_30_minutes_keeps_the_visitor(data, clock):
    first = visit(data)
    clock.forward(minutes=30, seconds=1)
    second = visit(data)
    assert second.session_id != first.session_id
    assert second.visitor_id == first.visitor_id
    assert len(data.visitors) == 1


def test_session_stores_the_device_but_not_the_ip_or_the_user_agent(data, path):
    session = visit(data)
    assert (session.browser, session.os, session.device) == ("Chrome", "Mac OS", "computer")
    assert session.country is None and session.city is None
    assert "127.0.0.1" not in path.read_text() and "Mozilla" not in path.read_text()


def test_session_stores_the_location_found_by_the_locator(path):
    class Geo:
        def lookup(self, ip):
            return "ES", "Spain", "Barcelona"

    session = visit(AnalyticsData(JsonStorage(path), geo=Geo()))
    assert (session.country_code, session.country, session.city) == ("ES", "Spain", "Barcelona")


# ---------- searches ----------

def test_search_keeps_text_word_order_filters_and_result_order(data):
    saved = search(data, visit(data), "Women  Blue Jeans", pids=["Z", "A"], min_rating=4.0,
                   max_price=900.0, sort_by="price_asc", algorithm="bm25")
    assert saved.query == "Women  Blue Jeans"
    assert saved.words == ["Women", "Blue", "Jeans"]
    assert saved.word_count == 3
    assert saved.result_pids == ["Z", "A"]
    assert (saved.min_rating, saved.max_price, saved.min_price) == (4.0, 900.0, None)
    assert (saved.sort_by, saved.algorithm) == ("price_asc", "bm25")


def test_actions_and_roots(data):
    session = visit(data)
    first = search(data, session, "blue jeans")
    filtered = search(data, session, "Blue  jeans", min_rating=4.0)
    repeated = search(data, session, "blue jeans", min_rating=4.0)
    cleared = search(data, session, "blue jeans")
    other = search(data, session, "red kurta", category="Kurtas")
    back = search(data, session, "blue jeans")
    assert [s.action for s in (first, filtered, repeated, cleared, other, back)] == [
        "new_query", "filter_change", "repeat", "filter_change", "new_query", "repeat"]
    assert {s.root_search_id for s in (first, filtered, repeated, cleared, back)} == {first.search_id}
    assert other.root_search_id == other.search_id
    assert back.position_in_session == 6


def test_rag_result_is_added_to_the_search(data):
    saved = search(data, visit(data), "blue jeans")
    data.record_rag(saved.search_id, "match", ["P2"])
    assert data.searches[saved.search_id].rag_status == "match"
    assert data.searches[saved.search_id].rag_pids == ["P2"]


# ---------- missions ----------

def test_interleaved_missions_are_recovered(data):
    session = visit(data)
    jeans = search(data, session, "blue jeans", category="Bottomwear")
    kurta = search(data, session, "printed kurta", category="Kurtas")
    again = search(data, session, "slim blue jeans", category="Bottomwear")
    assert jeans.mission_id == again.mission_id != kurta.mission_id


def test_mission_continues_in_a_later_session(data, clock):
    first = search(data, visit(data), "blue jeans")
    clock.forward(days=2)
    second = search(data, visit(data), "slim blue jeans")
    assert first.session_id != second.session_id
    assert first.mission_id == second.mission_id


def test_missions_expire_and_are_not_shared_between_visitors(data, clock):
    first = search(data, visit(data), "blue jeans")
    other = search(data, visit(data, "v2"), "blue jeans")
    clock.forward(days=31)
    late = search(data, visit(data), "blue jeans")
    assert len({first.mission_id, other.mission_id, late.mission_id}) == 3


def test_generic_words_or_a_shared_colour_do_not_join_missions(data):
    session = visit(data)
    a = search(data, session, "women jeans", category="Bottomwear")
    b = search(data, session, "women leggings", category="Bottomwear")
    c = search(data, session, "blue shirt", category="Topwear")
    d = search(data, session, "blue socks", category="Innerwear")
    assert len({s.mission_id for s in (a, b, c, d)}) == 4


def test_top_word_is_readable_and_ignores_repeats_and_generic_words(data):
    session = visit(data)
    first = search(data, session, "women leggings black")
    for _ in range(3):
        search(data, session, "women leggings black")
    assert data.missions[first.mission_id].top_word == "black"  # tie: latest word
    search(data, session, "cotton leggings")
    assert data.missions[first.mission_id].top_word == "leggings"


def test_stop_word_only_query_still_gets_a_mission(data):
    saved = search(data, visit(data), "the", pids=[], category=None)
    assert data.missions[saved.mission_id].top_word == "the"


# ---------- clicks ----------

def click(data, session, pid, search_id=None, from_ai=False):
    return data.record_click(session.session_id, pid, "Name of " + pid, search_id, from_ai)


def test_click_rank_comes_from_the_saved_results(data):
    session = visit(data)
    saved = search(data, session, "blue jeans", pids=["P1", "P2", "P3"])
    result = click(data, session, "P3", saved.search_id)
    assert (result.search_id, result.rank, result.dwell_ms) == (saved.search_id, 3, None)
    assert result.product_name == "Name of P3"


def test_untrusted_search_links_are_saved_without_search_or_rank(data):
    owner, stranger = visit(data), visit(data, "v2")
    saved = search(data, owner, "blue jeans")
    for session, pid, search_id in [(owner, "OTHER", saved.search_id), (owner, "P1", "fake"),
                                    (owner, "P1", None), (stranger, "P1", saved.search_id)]:
        result = click(data, session, pid, search_id)
        assert (result.search_id, result.rank) == (None, None)


def test_ai_click_has_a_search_but_no_rank_only_if_the_ai_recommended_it(data):
    session = visit(data)
    saved = search(data, session, "blue jeans")
    data.record_rag(saved.search_id, "match", ["P1"])
    recommended = click(data, session, "P1", saved.search_id, from_ai=True)
    assert (recommended.search_id, recommended.rank) == (saved.search_id, None)
    assert click(data, session, "P2", saved.search_id, from_ai=True).rank == 2


def test_only_the_first_dwell_time_is_kept(data, clock):
    result = click(data, visit(data), "P1")
    clock.forward(minutes=2)
    assert data.record_dwell("v1", result.click_id, 30000)
    assert data.record_dwell("v1", result.click_id, 90000)
    assert data.clicks[result.click_id].dwell_ms == 30000


def test_impossible_dwell_times_and_other_visitors_are_rejected(data, clock):
    result = click(data, visit(data), "P1")
    visit(data, "v2")
    clock.forward(seconds=10)
    assert not data.record_dwell("v2", result.click_id, 1000)
    assert not data.record_dwell("v1", "fake", 1000)
    data.record_dwell("v1", result.click_id, 999999)
    assert data.clicks[result.click_id].dwell_ms is None


def test_dwell_longer_than_a_session_is_not_stored(data, clock):
    result = click(data, visit(data), "P1")
    clock.forward(minutes=45)
    data.record_dwell("v1", result.click_id, 40 * 60 * 1000)
    assert data.clicks[result.click_id].dwell_ms is None


def test_dwell_updates_do_not_extend_the_session(data, clock):
    session = visit(data)
    result = click(data, session, "P1")
    before = data.sessions[session.session_id].last_activity_at
    clock.forward(minutes=5)
    data.record_dwell("v1", result.click_id, 1000)
    assert data.sessions[session.session_id].last_activity_at == before


def test_reload_removes_only_the_repeated_click(data):
    session = visit(data)
    saved = search(data, session, "blue jeans")
    original = click(data, session, "P1", saved.search_id)
    repeated = click(data, session, "P1", saved.search_id)
    assert data.remove_reload("v1", repeated.click_id)
    assert list(data.clicks) == [original.click_id]


def test_reload_never_removes_the_only_click_or_a_click_of_another_visitor(data):
    session, stranger = visit(data), visit(data, "v2")
    saved = search(data, session, "blue jeans")
    first = click(data, session, "P1", saved.search_id)
    click(data, session, "P2", saved.search_id)   # another product
    click(data, session, "P1")                    # another origin
    click(data, stranger, "P1")
    assert data.remove_reload("v1", first.click_id)
    assert not data.remove_reload("v2", first.click_id)
    assert not data.remove_reload("v1", "fake")
    assert len(data.clicks) == 4


def test_reload_does_not_remove_a_click_with_dwell_time(data, clock):
    session = visit(data)
    click(data, session, "P1")
    second = click(data, session, "P1")
    clock.forward(seconds=10)
    data.record_dwell("v1", second.click_id, 5000)
    data.remove_reload("v1", second.click_id)
    assert second.click_id in data.clicks


# ---------- storage ----------

def test_everything_survives_a_restart(data, path, clock):
    session = visit(data)
    saved = search(data, session, "blue jeans")
    click(data, session, "P1", saved.search_id)
    reloaded = AnalyticsData(JsonStorage(path), clock=clock)
    for table in ("visitors", "sessions", "missions", "searches", "clicks"):
        assert getattr(reloaded, table) == getattr(data, table)
        assert len(getattr(reloaded, table)) == 1
    assert visit(reloaded).session_id == session.session_id


def test_only_the_agreed_fields_are_stored(data, path):
    session = visit(data)
    click(data, session, "P1", search(data, session, "blue jeans").search_id)
    content = json.loads(path.read_text())
    stored = {name: set(next(iter(content[name].values()))) for name in content if name != "schema_version"}
    assert stored == {
        "visitors": {"visitor_id", "first_seen", "last_seen"},
        "sessions": {"session_id", "visitor_id", "started_at", "last_activity_at", "browser", "os",
                     "device", "country_code", "country", "city"},
        "missions": {"mission_id", "visitor_id", "started_at", "last_search_at", "top_word"},
        "searches": {"search_id", "session_id", "mission_id", "root_search_id", "searched_at",
                     "position_in_session", "query", "words", "word_count", "min_rating", "min_price",
                     "max_price", "sort_by", "algorithm", "result_pids", "total_found", "match_mode",
                     "main_sub_category", "ignored_words", "action", "search_time_ms", "rag_status",
                     "rag_pids"},
        "clicks": {"click_id", "session_id", "search_id", "pid", "product_name", "rank", "clicked_at",
                   "dwell_ms"},
    }


def test_file_has_flat_tables_and_no_requests(data, path):
    visit(data)
    assert set(json.loads(path.read_text())) == {
        "schema_version", "visitors", "sessions", "missions", "searches", "clicks"}
    assert [p.name for p in path.parent.iterdir()] == [path.name]  # no temporary files left


@pytest.mark.parametrize("content", [
    "{broken", "[]", '{"schema_version": 99}',
    '{"schema_version": 1, "visitors": {}}',
    '{"schema_version": 1, "visitors": {"v": {"bad": 1}}, "sessions": {}, '
    '"missions": {}, "searches": {}, "clicks": {}}',
])
def test_unreadable_file_is_reported_and_not_overwritten(path, content):
    path.write_text(content)
    with pytest.raises(AnalyticsStorageError, match="analytics.json"):
        AnalyticsData(JsonStorage(path))
    assert path.read_text() == content


def test_failed_save_keeps_the_old_file_and_the_data_in_memory(data, path, monkeypatch, caplog):
    visit(data)
    before = path.read_text()

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr("myapp.analytics.storage.os.replace", fail)
    visit(data, "v2")
    assert path.read_text() == before
    assert len(data.visitors) == 2
    assert "Could not save" in caplog.text
    assert [p.name for p in path.parent.iterdir()] == [path.name]
