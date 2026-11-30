"""
Prepares the stored tables for the metrics: puts them in order and joins the repeated searches.

The engine runs again with every filter change, reload or return to the results, so one row of
`searches` is not always one search of the user. There are two ways of joining them:
  - by_search:  the query with all its filter changes and repeats. Used for the user's behaviour.
  - by_ranking: the same, but only with equal filters, order and algorithm, so all the rows
                show the same list of products. Used to compare the algorithms.
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Hashable, List, Optional, Set

from myapp.analytics.models import Click, Search, Session


@dataclass(frozen=True)
class Tables:
    sessions: Dict[str, Session]
    searches: List[Search]  # in order of time
    clicks: List[Click]     # in order of time


@dataclass(frozen=True)
class SearchGroup:
    """Rows that are the same search, and the clicks made in their results pages."""
    searches: List[Search] = field(default_factory=list)
    clicks: List[Click] = field(default_factory=list)

    @property
    def first(self) -> Search:
        return self.searches[0]

    @property
    def shown_pids(self) -> Set[str]:
        return {pid for search in self.searches for pid in search.result_pids}

    @property
    def list_clicks(self) -> List[Click]:
        """Clicks in the list of results, without the ones in the AI summary."""
        return [click for click in self.clicks if click.rank is not None]


def ordered_tables(data: Any) -> Tables:
    """Tables of AnalyticsData, in order of time."""
    return Tables(
        sessions=dict(data.sessions),
        searches=sorted(data.searches.values(), key=lambda search: search.searched_at),
        clicks=sorted(data.clicks.values(), key=lambda click: click.clicked_at))


def by_search(search: Search) -> Hashable:
    return search.root_search_id


def by_ranking(search: Search) -> Hashable:
    return (search.root_search_id, search.algorithm, search.sort_by,
            search.min_rating, search.min_price, search.max_price)


def group_searches(tables: Tables, key: Callable[[Search], Hashable]) -> List[SearchGroup]:
    """Join the searches with the same key (by_search or by_ranking) and add their clicks."""
    groups: Dict[Hashable, SearchGroup] = {}
    group_of: Dict[str, SearchGroup] = {}
    for search in tables.searches:
        group = groups.setdefault(key(search), SearchGroup())
        group.searches.append(search)
        group_of[search.search_id] = group
    for click in tables.clicks:
        if click.search_id in group_of:
            group_of[click.search_id].clicks.append(click)
    return list(groups.values())


def ratio(part: float, total: float) -> Optional[float]:
    """part / total, or None (unknown, not 0) if there is no data."""
    return part / total if total else None
