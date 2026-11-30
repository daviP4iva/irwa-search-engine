"""Dashboard metrics about what people look for and how they use the website. See README.md."""
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping
from zoneinfo import ZoneInfo

from myapp.analytics.grouping import SearchGroup, Tables, ratio
from myapp.analytics.models import Session
from myapp.core.preprocess import build_terms

TOP_N = 10
MAX_MISSIONS = 10
ENGAGED_SECONDS = 10  # same limit as Google Analytics 4
LOCAL_TIME = ZoneInfo("Europe/Madrid")  # the times are stored in UTC
DEFAULT_SORT = "relevance"
FILTERS = {"min_rating": "Minimum rating", "min_price": "Minimum price", "max_price": "Maximum price"}


# ---------- what people want ----------

def top_products(tables: Tables, searches: List[SearchGroup], corpus: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Most clicked products. CTR = searches with a click on the product / searches that showed it."""
    names = {click.pid: click.product_name for click in tables.clicks}
    clicks = Counter(click.pid for click in tables.clicks)
    shown, clicked = Counter(), Counter()
    for group in searches:
        shown.update(group.shown_pids)
        clicked.update({click.pid for click in group.clicks})
    ordered = sorted(clicks, key=lambda pid: (-clicks[pid], names[pid], pid))
    return [{"name": names[pid], "brand": getattr(corpus.get(pid), "brand", None),
             "clicks": clicks[pid], "shown": shown[pid], "clicked": clicked[pid],
             "ctr": ratio(clicked[pid], shown[pid])} for pid in ordered[:TOP_N]]


def count_words(queries: Iterable[str]) -> List[Dict[str, Any]]:
    """Searches that contain each word, from most to least. Variants ("jean", "jeans") are joined
    with the preprocessing of the engine, and shown with the form that was typed most times."""
    counts: Counter = Counter()
    forms: Dict[str, Counter] = defaultdict(Counter)
    for query in queries:
        counts.update(set(build_terms(query)))
        for word in query.split():
            for term in build_terms(word):
                forms[term][word.lower()] += 1
    ordered = sorted(counts, key=lambda term: (-counts[term], term))
    return [{"word": forms[term].most_common(1)[0][0] if term in forms else term,
             "searches": counts[term]} for term in ordered]


def top_words(searches: List[SearchGroup]) -> List[Dict[str, Any]]:
    """Most searched words, and their % of all the searches."""
    rows = count_words(group.first.query for group in searches)
    return [{**row, "share": ratio(row["searches"], len(searches))} for row in rows[:TOP_N]]


def mission_summary(data: Any, tables: Tables, searches: List[SearchGroup]) -> Dict[str, Any]:
    """Averages of all the missions, and the queries of the latest ones."""
    groups: Dict[str, List[SearchGroup]] = defaultdict(list)
    for group in searches:
        groups[group.first.mission_id].append(group)
    rows = []
    for mission_id, members in groups.items():
        mission = data.missions[mission_id]
        rows.append({
            "word": mission.top_word,
            "queries": [group.first.query for group in members],
            "sessions": len({group.first.session_id for group in members}),
            "clicks": sum(len(group.clicks) for group in members),
            "last_search_at": mission.last_search_at,
        })
    rows.sort(key=lambda row: row["last_search_at"], reverse=True)
    return {
        "total": len(rows),
        "searches_per_mission": ratio(len(searches), len(rows)),
        "several_sessions_rate": ratio(sum(1 for row in rows if row["sessions"] > 1), len(rows)),
        "missions": rows[:MAX_MISSIONS],
    }


# ---------- how people use the website ----------

def filter_usage(searches: List[SearchGroup], sort_labels: Mapping[str, str]) -> Dict[str, Any]:
    """Searches that used each filter or order at some moment. Each search counts once per option."""
    def row(label: str, count: int) -> Dict[str, Any]:
        return {"label": label, "searches": count, "share": ratio(count, len(searches))}

    def uses(group: SearchGroup, name: str) -> bool:
        return any(getattr(search, name) is not None for search in group.searches)

    filters = [row(label, sum(uses(group, name) for group in searches))
               for name, label in FILTERS.items()]
    sorting = [row(label, sum(any(s.sort_by == key for s in group.searches) for group in searches))
               for key, label in sort_labels.items() if key != DEFAULT_SORT]
    with_filter = sum(any(uses(group, name) for name in FILTERS) for group in searches)
    return {
        "filters": sorted(filters, key=lambda r: -r["searches"]),
        "sorting": sorted(sorting, key=lambda r: -r["searches"]),
        "any_filter_rate": ratio(with_filter, len(searches)),
    }


def _is_engaged(session: Session, has_action: bool) -> bool:
    """Based on Google Analytics 4: more than 10 s or an important action (a search or a click).
    It also uses "2 pages or more", but we do not store the pages."""
    duration = datetime.fromisoformat(session.last_activity_at) - datetime.fromisoformat(session.started_at)
    return duration.total_seconds() > ENGAGED_SECONDS or has_action


def website_usage(tables: Tables, searches: List[SearchGroup]) -> Dict[str, Any]:
    """Searches per session, bounce rate, devices, browsers and time of the sessions."""
    sessions = list(tables.sessions.values())
    with_action = {row.session_id for row in [*tables.searches, *tables.clicks]}
    bounced = sum(not _is_engaged(s, s.session_id in with_action) for s in sessions)
    hours = Counter(datetime.fromisoformat(s.started_at).astimezone(LOCAL_TIME).hour for s in sessions)

    def shares(values: List[str]) -> List[Dict[str, Any]]:
        return [{"label": label, "sessions": count, "share": ratio(count, len(sessions))}
                for label, count in Counter(values).most_common()]

    return {
        "searches_per_session": ratio(len(searches), len(sessions)),
        "bounce_rate": ratio(bounced, len(sessions)),
        "devices": shares([s.device.capitalize() for s in sessions]),
        "browsers": shares([s.browser or "Unknown" for s in sessions]),
        "hours": [{"hour": hour, "sessions": hours[hour]} for hour in range(24)],
    }
