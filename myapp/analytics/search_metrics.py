"""Dashboard metrics about the quality of the search. Definitions: see README.md."""
from collections import Counter
from statistics import mean, median
from typing import Any, Dict, List, Mapping

from myapp.analytics.grouping import SearchGroup, Tables, ratio

SHORT_DWELL_SECONDS = 10
DWELL_BUCKETS = [  # (label, upper limit in seconds, not included)
    ("< 10 s", SHORT_DWELL_SECONDS), ("10–30 s", 30), ("30–60 s", 60),
    ("1–3 min", 180), ("3–10 min", 600), ("10–30 min", float("inf")),
]
MAX_FAILED_QUERIES = 10
NO_RESULTS, NO_CLICK, CLICKED = "No results", "No click", "With click"


def _outcome(group: SearchGroup) -> str:
    """No results means that no product was shown, not even with other filters."""
    if not group.shown_pids:
        return NO_RESULTS
    return CLICKED if group.clicks else NO_CLICK


def overview(tables: Tables, searches: List[SearchGroup]) -> Dict[str, Any]:
    """Main indicators (top of the dashboard)."""
    outcomes = Counter(_outcome(group) for group in searches)
    dwell = dwell_times(tables)
    return {
        "visitors": len({s.visitor_id for s in tables.sessions.values()}),
        "sessions": len(tables.sessions),
        "searches": len(searches),
        "query_ctr": ratio(outcomes[CLICKED], outcomes[CLICKED] + outcomes[NO_CLICK]),
        "no_results_rate": ratio(outcomes[NO_RESULTS], len(searches)),
        "median_dwell_seconds": dwell["median_seconds"],
        "measured_returns": dwell["measured"],
    }


def _comparable(rankings: List[SearchGroup]) -> List[SearchGroup]:
    """Lists of products in the order of the algorithm (not by price or rating)."""
    return [group for group in rankings
            if group.first.sort_by == "relevance" and group.first.result_pids]


def algorithm_comparison(rankings: List[SearchGroup], labels: Mapping[str, str]) -> List[Dict[str, Any]]:
    """
    Compare the algorithms with the position of the first click in the list of results.

    MRR = mean of 1 / rank of the first click, and 0 for the searches without clicks.
    The average position ignores the searches without clicks, so it is not enough alone.

    :param rankings: groups made with by_ranking
    :param labels: names of the algorithms, in the order in which they are shown
    """
    comparable = _comparable(rankings)
    unknown = sorted({group.first.algorithm for group in comparable} - set(labels))
    rows = []
    for key in [*labels, *unknown]:
        groups = [group for group in comparable if group.first.algorithm == key]
        ranks = [group.list_clicks[0].rank for group in groups if group.list_clicks]
        rows.append({
            "key": key,
            "label": labels.get(key, key),
            "searches": len(groups),
            "mrr": ratio(sum(1 / rank for rank in ranks), len(groups)),
            "ctr": ratio(len(ranks), len(groups)),
            "position": mean(ranks) if ranks else None,
            "ai_only": sum(1 for group in groups if group.clicks and not group.list_clicks),
        })
    return rows


def ctr_by_rank(rankings: List[SearchGroup]) -> List[Dict[str, Any]]:
    """For each rank: lists that had a product there, and how many got a click on it."""
    shown, clicked = Counter(), Counter()
    for group in _comparable(rankings):
        shown.update(range(1, len(group.first.result_pids) + 1))
        clicked.update({click.rank for click in group.list_clicks})
    return [{"rank": rank, "shown": shown[rank], "clicked": clicked[rank],
             "ctr": ratio(clicked[rank], shown[rank])} for rank in sorted(shown)]


def search_outcomes(searches: List[SearchGroup]) -> Dict[str, Any]:
    """Searches without results, without clicks and with clicks, and the queries that failed most."""
    outcomes = Counter(_outcome(group) for group in searches)
    failed = Counter((" ".join(group.first.query.casefold().split()), _outcome(group))
                     for group in searches if _outcome(group) != CLICKED)
    # most frequent first. If there is a tie: the ones without results, and alphabetical order
    ordered = sorted(failed.items(), key=lambda item: (-item[1], item[0][1] != NO_RESULTS, item[0][0]))
    return {
        "no_results": outcomes[NO_RESULTS],
        "no_click": outcomes[NO_CLICK],
        "clicked": outcomes[CLICKED],
        "queries": [{"query": query, "outcome": outcome, "times": times}
                    for (query, outcome), times in ordered[:MAX_FAILED_QUERIES]],
    }


def dwell_times(tables: Tables) -> Dict[str, Any]:
    """Dwell time of the products opened from a search. Not measured (None) is not the same as 0."""
    clicks = [click for click in tables.clicks if click.search_id]
    seconds = [c.dwell_ms / 1000 for c in clicks if c.dwell_ms is not None]
    counts = Counter(next(label for label, limit in DWELL_BUCKETS if value < limit)
                     for value in seconds)
    return {
        "median_seconds": median(seconds) if seconds else None,
        "measured": len(seconds),
        "total": len(clicks),
        "short": sum(1 for value in seconds if value < SHORT_DWELL_SECONDS),
        "buckets": [{"label": label, "clicks": counts[label]} for label, _ in DWELL_BUCKETS],
    }
