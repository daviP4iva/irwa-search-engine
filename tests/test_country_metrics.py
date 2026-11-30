"""Tests of the map: words by country, privacy limit, and separation of real and simulated data."""
import json
from pathlib import Path

import pytest

from myapp.analytics.analytics_data import AnalyticsData
from myapp.analytics.country_metrics import (CountrySearch, MIN_VISITORS, country_map, load_demo_searches,
                                             real_country_searches, words_by_country)
from myapp.analytics.grouping import by_search, group_searches, ordered_tables
from myapp.analytics.storage import JsonStorage

DEMO_FILE = Path(__file__).parents[1] / "data" / "demo_map_searches.json"


def row(query, code="ES", country="Spain", visitor="v1"):
    return CountrySearch(code, country, visitor, query)


def visitors(query, count, **options):
    return [row(query, visitor="v%d" % i, **options) for i in range(count)]


def real_data(tmp_path, count, location=("FR", "France", "Paris")):
    class Geo:
        def lookup(self, ip):
            return location

    data = AnalyticsData(JsonStorage(tmp_path / "analytics.json"), geo=Geo())
    for i in range(count):
        session = data.start_or_resume_session("real%d" % i, "", "8.8.8.8")
        for _ in range(2):  # the second one is a repeat and must not be counted
            data.record_search(
                data.new_id(), session.session_id, "red kurta", result_pids=["A"], total_found=1,
                match_mode="and", ignored_words=[], search_time_ms=1.0, main_sub_category="Kurtas")
    tables = ordered_tables(data)
    return tables, group_searches(tables, by_search)


def test_top_words_of_each_country():
    rows = visitors("blue jeans", 3) + [row("Jean jacket"), row("red kurta")] \
        + visitors("silk saree", 3, code="IN", country="India")
    spain, india = words_by_country(rows)
    assert (spain["code"], spain["country"], spain["searches"]) == ("ES", "Spain", 5)
    assert spain["words"][0] == {"word": "jeans", "searches": 4}
    assert spain["words"][1] == {"word": "blue", "searches": 3}
    assert len(spain["words"]) == 5
    assert india["searches"] == 3


def test_a_country_needs_several_different_visitors():
    assert words_by_country([row("secret")] * 10) == []
    assert words_by_country(visitors("jeans", MIN_VISITORS - 1)) == []
    assert len(words_by_country(visitors("jeans", MIN_VISITORS))) == 1


def test_colour_levels_and_legend_agree():
    rows = [r for code, count in (("ES", 3), ("FR", 4), ("IN", 10))
            for r in visitors("jeans", count, code=code, country=code)]
    result = country_map([], rows)
    levels = {code: value["level"] for code, value in result["countries"].items()}
    assert levels == {"IN": 4, "FR": 2, "ES": 2}
    legend = {item["level"]: (item["low"], item["high"]) for item in result["legend"]}
    assert legend == {1: (1, 2), 2: (3, 5), 3: (6, 7), 4: (8, 10)}


def test_legend_has_no_empty_ranges_with_few_searches():
    legend = country_map([], visitors("jeans", 3))["legend"]
    assert all(item["low"] <= item["high"] for item in legend)


def test_real_searches_use_the_country_of_the_session_and_ignore_repeats(tmp_path):
    rows = real_country_searches(*real_data(tmp_path, 3))
    assert [(r.country_code, r.country, r.visitor_id) for r in rows] == [
        ("FR", "France", "real%d" % i) for i in range(3)]


def test_searches_without_location_are_ignored(tmp_path):
    assert real_country_searches(*real_data(tmp_path, 3, (None, None, None))) == []


def test_real_and_simulated_data_are_never_mixed(tmp_path):
    demo = visitors("blue jeans", 5)
    real = real_country_searches(*real_data(tmp_path, MIN_VISITORS))
    with_real = country_map(real, demo)
    assert (with_real["simulated"], set(with_real["countries"])) == (False, {"FR"})
    few_real = country_map(real[:1], demo)
    assert (few_real["simulated"], set(few_real["countries"])) == (True, {"ES"})


def test_map_without_any_data():
    result = country_map([], [])
    assert (result["countries"], result["legend"], result["simulated"]) == ({}, [], False)


def test_demo_file_is_marked_as_simulated_and_has_five_words_per_country():
    assert "SIMULATED" in json.loads(DEMO_FILE.read_text(encoding="utf-8"))["note"]
    countries = words_by_country(load_demo_searches(DEMO_FILE))
    assert len(countries) >= 10
    assert all(len(country["words"]) == 5 for country in countries)
    assert len({country["words"][0]["word"] for country in countries}) >= 5


@pytest.mark.parametrize("content", [None, "{broken", "[]", '{"searches": [{"query": "x"}]}',
                                     '{"searches": [{"country_code": "ES", "country": "Spain", '
                                     '"query": "x", "times": "many"}]}'])
def test_demo_file_problems_do_not_stop_the_app(tmp_path, caplog, content):
    path = tmp_path / "demo.json"
    if content is not None:
        path.write_text(content)
    assert load_demo_searches(path) == []
    assert "demo" in caplog.text


def test_country_without_useful_words_is_not_shown():
    assert words_by_country(visitors("the", MIN_VISITORS)) == []
    mixed = words_by_country(visitors("the", MIN_VISITORS) + [row("jeans")])
    assert (mixed[0]["searches"], mixed[0]["words"][0]["word"]) == (MIN_VISITORS + 1, "jeans")
