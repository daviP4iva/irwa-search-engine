"""
Content of the dashboard: calculates the metrics and prepares the texts, tables and charts.

A card is a dictionary with: id, title, what (what it shows), how (how it is calculated),
limits, headers and rows (table), and optionally chart (drawn by static/js/dashboard.js).
"""
from typing import Any, Dict, List, Mapping, Optional, Sequence

from myapp.analytics import search_metrics, usage_metrics
from myapp.analytics.country_metrics import CountrySearch, MIN_VISITORS, country_map, real_country_searches
from myapp.analytics.grouping import SearchGroup, Tables, by_ranking, by_search, group_searches, ordered_tables

MIN_SAMPLE = 30  # with fewer searches, the result of an algorithm is marked as a small sample
MAX_LABEL_LENGTH = 28
NO_DATA = "–"

Card = Dict[str, Any]


# ---------- formats ----------

def percent(value: Optional[float]) -> str:
    return NO_DATA if value is None else "{:.1f}%".format(value * 100)


def decimal(value: Optional[float], digits: int = 2) -> str:
    return NO_DATA if value is None else "{:.{}f}".format(value, digits)


def duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return NO_DATA
    minutes, rest = divmod(round(seconds), 60)
    return "{} min {} s".format(minutes, rest) if minutes else "{} s".format(rest)


def _short(text: str) -> str:
    return text if len(text) <= MAX_LABEL_LENGTH else text[:MAX_LABEL_LENGTH - 1].rstrip() + "…"


def _chart(kind: str, labels: Sequence[Any], values: Sequence[Optional[float]], unit: str,
           axis: str, full_labels: Optional[Sequence[str]] = None, category: str = "") -> Optional[Dict[str, Any]]:
    """
    :param kind: "bar" (horizontal, for names) or "column" (vertical, for ordered values)
    :param unit: "percent", "decimal" or "count"
    :param axis: title of the axis of the values
    :param full_labels: complete names for the tooltips, if the labels are shortened
    :param category: title of the axis of the labels
    """
    # In a rate, 0 is a real value and None means no data. In a count, only zeros means no data
    if not any(values) and (unit == "count" or all(value is None for value in values)):
        return None
    return {"kind": kind, "labels": list(labels), "values": list(values), "unit": unit, "axis": axis,
            "fullLabels": list(full_labels or labels), "category": category}


# ---------- search quality ----------

def _algorithm_card(rankings: List[SearchGroup], labels: Mapping[str, str]) -> Card:
    rows = search_metrics.algorithm_comparison(rankings, labels)
    small = [row["label"] for row in rows if 0 < row["searches"] < MIN_SAMPLE]
    return {
        "id": "algorithms", "wide": True, "table_open": True, "title": "Effectiveness of each algorithm (MRR)",
        "what": "How high in the list the first clicked product is. 1 means that the first click was "
                "always on the first result. A higher value is better.",
        "how": "MRR = average of 1 / rank of the first click in the list (0 if there is no click). "
               "List CTR = searches with a click in the list / searches. Only lists sorted by relevance and "
               "with results are used. Coming back to the same list is not a new search. A query made with two "
               "algorithms counts once for each one.",
        "limits": "This is not a controlled experiment: the users choose the algorithm, some click more than "
                  "others, and the first results always get more clicks (position bias). The average position "
                  "ignores the searches without clicks. Clicks in the AI summary are not in the MRR or the CTR, "
                  "so a search with only AI clicks scores 0. They are shown in the last column.",
        "warning": "Small sample (fewer than {} searches), only indicative: {}.".format(
            MIN_SAMPLE, ", ".join(small)) if small else None,
        "chart": _chart("bar", [row["label"] for row in rows], [row["mrr"] for row in rows],
                        "decimal", "MRR (from 0 to 1)"),
        "headers": ["Algorithm", "Searches", "MRR", "List CTR", "Average position of the first click",
                    "Searches with only AI clicks"],
        "rows": [[row["label"], row["searches"], decimal(row["mrr"]), percent(row["ctr"]),
                  decimal(row["position"], 1), row["ai_only"]] for row in rows],
    }


def _rank_card(rankings: List[SearchGroup]) -> Card:
    rows = search_metrics.ctr_by_rank(rankings)
    return {
        "id": "ranks", "title": "CTR by position in the results",
        "what": "How often a product is clicked depending on its position in the list.",
        "how": "Searches with a click in the list on that position / searches that showed a product there. "
               "Only lists sorted by relevance. All the algorithms are together.",
        "limits": "Being in the list does not mean that the user saw the product. The chart mixes two effects that "
                  "it cannot separate: the first products are more relevant, and users look at them more.",
        "chart": _chart("column", [row["rank"] for row in rows], [row["ctr"] for row in rows],
                        "percent", "CTR", category="Position"),
        "headers": ["Position", "Searches that showed it", "Searches with a click", "CTR"],
        "rows": [[row["rank"], row["shown"], row["clicked"], percent(row["ctr"])] for row in rows],
    }


def _outcome_card(searches: List[SearchGroup]) -> Card:
    result = search_metrics.search_outcomes(searches)
    labels = [search_metrics.CLICKED, search_metrics.NO_CLICK, search_metrics.NO_RESULTS]
    values = [result["clicked"], result["no_click"], result["no_results"]]
    return {
        "id": "outcomes", "title": "Result of the searches",
        "what": "How many searches ended with a click, without any click, or without results. "
                "The table has the queries that failed most.",
        "how": "Each search counts once, with all its filter changes and repeats. \"No results\" means that no "
               "product was shown with any filter. Clicks in the list and in the AI summary both count.",
        "limits": "A search without clicks is not always a failure: the user may have found the answer in the "
                  "results page.",
        "chart": _chart("bar", labels, values, "count", "Searches"),
        "headers": ["Query", "Result", "Times"],
        "rows": [[row["query"], row["outcome"], row["times"]] for row in result["queries"]],
        "summary": "{} with a click, {} without clicks and {} without results.".format(*values),
        "empty_table": "No failed searches.",
    }


def _dwell_card(tables: Tables) -> Card:
    result = search_metrics.dwell_times(tables)
    rows = result["buckets"]
    return {
        "id": "dwell", "wide": True, "title": "Dwell time",
        "what": "Time between opening a product and coming back to the results. "
                "A very short time can mean that the product was not interesting.",
        "how": "Only clicks that come from a search, without page reloads. "
               "The time to load the results is not included.",
        "limits": "It can only be measured if the user comes back to the same results in the same tab, in "
                  "30 minutes or less. The other clicks, like the ones that open the original website, "
                  "are not in the chart, so the median does not represent all the visits.",
        "summary": "Measured in {} of {} clicks. Median: {}. Less than {} s: {}.".format(
            result["measured"], result["total"], duration(result["median_seconds"]),
            search_metrics.SHORT_DWELL_SECONDS, result["short"]),
        "chart": _chart("column", [row["label"] for row in rows], [row["clicks"] for row in rows],
                        "count", "Clicks", category="Dwell time"),
        "headers": ["Dwell time", "Clicks"],
        "rows": [[row["label"], row["clicks"]] for row in rows],
    }


# ---------- what people want ----------

def _word_card(searches: List[SearchGroup]) -> Card:
    rows = usage_metrics.top_words(searches)
    return {
        "id": "words", "title": "Most searched words",
        "what": "The words that appear in most searches.",
        "how": "Searches that contain the word. Each search counts once, without filter changes or repeats. "
               "Common words like \"the\" are removed, and variants like \"jean\" and \"jeans\" are joined with "
               "the same preprocessing as the search engine.",
        "limits": "Each word is counted alone, so the chart does not show which words are searched together. "
                  "Synonyms are not joined.",
        "chart": _chart("bar", [_short(row["word"]) for row in rows], [row["searches"] for row in rows],
                        "count", "Searches", [row["word"] for row in rows]),
        "headers": ["Word", "Searches", "% of the searches"],
        "rows": [[row["word"], row["searches"], percent(row["share"])] for row in rows],
    }


def _product_card(tables: Tables, searches: List[SearchGroup], corpus: Mapping[str, Any]) -> Card:
    rows = usage_metrics.top_products(tables, searches, corpus)
    return {
        "id": "products", "title": "Most clicked products",
        "what": "The products that people open most, in our website or from the results in the original one.",
        "how": "Clicks without page reloads. CTR = searches with a click on the product (in the list or in the AI "
               "summary) / searches that showed it. Going from the details page to the original website "
               "is not recorded, because the product already has a click.",
        "limits": "Clicks also include products opened with a direct link, but the CTR only uses searches. A product "
                  "in the first positions gets more clicks, and a CTR based on few searches is not reliable. "
                  "Different products can have the same name.",
        "chart": _chart("bar", [_short(row["name"]) for row in rows], [row["clicks"] for row in rows],
                        "count", "Clicks", [row["name"] for row in rows]),
        "headers": ["Product", "Brand", "Clicks", "Searches that showed it", "Searches with a click", "CTR"],
        "rows": [[row["name"], row["brand"] or NO_DATA, row["clicks"], row["shown"], row["clicked"],
                  percent(row["ctr"])] for row in rows],
    }


# ---------- how people use the website ----------

def _filter_card(searches: List[SearchGroup], sort_labels: Mapping[str, str]) -> Card:
    result = usage_metrics.filter_usage(searches, sort_labels)
    return {
        "id": "filters", "title": "Most used filters",
        "what": "Which filters people use. The table also has the sort options.",
        "how": "Searches that used the option at some moment / all the searches. Each search counts once per "
               "option. The order by relevance is the default, so it is not counted.",
        "limits": "A search can use several filters, so the percentages do not add up to 100%. The filters stay "
                  "active if the user writes another query in the results page, so it is not always a new "
                  "decision.",
        "summary": "Searches with at least one filter: {}.".format(percent(result["any_filter_rate"])),
        "chart": _chart("bar", [row["label"] for row in result["filters"]],
                        [row["share"] for row in result["filters"]], "percent", "% of the searches"),
        "headers": ["Type", "Option", "Searches", "% of the searches"],
        "rows": [[kind, row["label"], row["searches"], percent(row["share"])]
                 for kind, name in (("Filter", "filters"), ("Sort", "sorting")) for row in result[name]],
    }


def _hour_card(usage: Dict[str, Any]) -> Card:
    rows = usage["hours"]
    return {
        "id": "hours", "title": "Sessions by hour of the day",
        "what": "When people start to use the website.",
        "how": "Number of sessions that started in each hour, in Spanish time (Europe/Madrid). A session ends "
               "after more than 30 minutes without activity.",
        "limits": "All the days are together. The local time of visitors from other countries can be different.",
        "chart": _chart("column", [row["hour"] for row in rows], [row["sessions"] for row in rows],
                        "count", "Sessions", ["{:02d}:00–{:02d}:59".format(r["hour"], r["hour"]) for r in rows],
                        category="Hour"),
        "headers": ["Hour", "Sessions"],
        "rows": [["{:02d}:00".format(row["hour"]), row["sessions"]] for row in rows if row["sessions"]],
    }


def _device_card(usage: Dict[str, Any]) -> Card:
    return {
        "id": "devices", "title": "Devices and browsers", "wide": True, "table_open": True, "table_only": True,
        "what": "What people use to visit the website.",
        "how": "Sessions with each device or browser / all the sessions. They are obtained from the text that the "
               "browser sends (User-Agent), which is not stored.",
        "limits": "Some browsers hide or change this text. For example, an iPad can look like a computer.",
        "headers": ["Type", "Name", "Sessions", "% of the sessions"],
        "rows": [[kind, row["label"], row["sessions"], percent(row["share"])]
                 for kind, name in (("Device", "devices"), ("Browser", "browsers")) for row in usage[name]],
    }


# ---------- complete dashboard ----------

def _indicators(values: Dict[str, Any]) -> List[Dict[str, str]]:
    return [
        {"label": "Visitors", "value": str(values["visitors"]), "note": "different browser cookies"},
        {"label": "Sessions", "value": str(values["sessions"]), "note": "end after 30 min without activity"},
        {"label": "Searches", "value": str(values["searches"]), "note": "without filter changes or repeats"},
        {"label": "Query CTR", "value": percent(values["query_ctr"]),
         "note": "searches with a click / searches that showed products"},
        {"label": "Without results", "value": percent(values["no_results_rate"]),
         "note": "searches that never showed a product / all the searches"},
        {"label": "Median dwell time", "value": duration(values["median_dwell_seconds"]),
         "note": "measured in {} returns to the results".format(values["measured_returns"])},
    ]


def build_dashboard(data: Any, corpus: Mapping[str, Any], algorithm_labels: Mapping[str, str],
                    sort_labels: Mapping[str, str],
                    demo_searches: Sequence[CountrySearch] = (),
                    simulated: bool = False) -> Dict[str, Any]:
    """
    :param data: AnalyticsData, or the simulated tables (see demo_data.py)
    :param corpus: products, to get their brand
    :param algorithm_labels: algorithm -> name shown to the user
    :param sort_labels: sort option -> name shown to the user
    :param demo_searches: simulated searches, only used in the map if there is no real data for it
    :param simulated: `data` is simulated, so all the titles must say it
    :return: everything that templates/dashboard.html needs
    """
    tables = ordered_tables(data)
    searches = group_searches(tables, by_search)
    rankings = group_searches(tables, by_ranking)
    usage = usage_metrics.website_usage(tables, searches)
    missions = usage_metrics.mission_summary(data, tables, searches)

    quality = [_algorithm_card(rankings, algorithm_labels), _rank_card(rankings),
               _outcome_card(searches), _dwell_card(tables)]
    interests = [_word_card(searches), _product_card(tables, searches, corpus)]
    behaviour = [_filter_card(searches, sort_labels), _hour_card(usage), _device_card(usage)]
    return {
        "simulated": simulated,
        "indicators": _indicators(search_metrics.overview(tables, searches)),
        "quality": quality,
        "interests": interests,
        "missions": {
            **missions,
            "searches_per_mission": decimal(missions["searches_per_mission"], 1),
            "several_sessions_rate": percent(missions["several_sessions_rate"]),
        },
        "behaviour": behaviour,
        "website": [
            {"label": "Searches per session", "value": decimal(usage["searches_per_session"], 1),
             "note": "searches (without filter changes or repeats) / sessions"},
            {"label": "Bounce rate", "value": percent(usage["bounce_rate"]),
             "note": "sessions with at most 10 s, no search and no product click / all the sessions. "
                     "The time on the last page is not known, so short visits can be longer than they seem"},
        ],
        "map": country_map(real_country_searches(tables, searches), demo_searches),
        "min_visitors": MIN_VISITORS,
        "charts": {card["id"]: card["chart"] for card in quality + interests + behaviour
                   if card.get("chart")},
    }
