"""
Rule that groups the searches of a visitor into missions (logical sessions).

A search joins a mission if it is similar to ANY of its searches, not only to the last one,
because people switch between topics. Two searches are similar if:
  - their products have the same main sub-category and the Jaccard overlap of their terms
    is at least 0.25, or
  - one of them has no sub-category (no results) and the overlap is at least 0.5.
Words like "women" do not say what the user wants, so they are ignored if there are others.

The rule makes mistakes (e.g. synonyms are not detected). The queries are stored, so the missions
can be calculated again if the rule changes.
"""
from datetime import timedelta
from typing import Dict, FrozenSet, Iterable, Optional

from myapp.analytics.models import Search
from myapp.core.preprocess import build_terms

MISSION_WINDOW = timedelta(days=30)  # a mission without searches for longer is finished
MIN_OVERLAP = 0.25
MIN_OVERLAP_UNKNOWN_CATEGORY = 0.5
GENERIC_TERMS = frozenset(build_terms(
    "women woman men man boy boys girl girls kid kids unisex"))


def key_terms(query: str) -> FrozenSet[str]:
    """Terms used to compare searches. If there is nothing better, keep the generic ones."""
    terms = frozenset(build_terms(query))
    return (terms - GENERIC_TERMS) or terms or frozenset(query.lower().split())


def similarity(a: FrozenSet[str], b: FrozenSet[str],
               category_a: Optional[str], category_b: Optional[str]) -> float:
    """Jaccard overlap |A and B| / |A or B|, or 0 if the searches are not related."""
    union = a | b
    overlap = len(a & b) / len(union) if union else 0.0
    if category_a is None or category_b is None:
        return overlap if overlap >= MIN_OVERLAP_UNKNOWN_CATEGORY else 0.0
    return overlap if category_a == category_b and overlap >= MIN_OVERLAP else 0.0


def find_mission(query: str, category: Optional[str],
                 recent_searches: Iterable[Search]) -> Optional[str]:
    """Id of the mission with the most similar search (the latest one if there is a tie), or None.

    :param recent_searches: searches of the visitor in open missions, from oldest to newest
    """
    best_id, best_score = None, 0.0
    current = key_terms(query)
    for search in recent_searches:
        score = similarity(current, key_terms(search.query),
                           category, search.main_sub_category)
        if score > 0 and score >= best_score:
            best_id, best_score = search.mission_id, score
    return best_id


def top_word(searches: Iterable[Search]) -> str:
    """Most repeated word of a mission, as the user typed it. Ties: the latest word.

    Filter changes and repeats are not counted, because the user did not type the query again.
    """
    counts: Dict[str, int] = {}
    last_seen: Dict[str, int] = {}
    typed: Dict[str, str] = {}
    position = 0
    for search in searches:
        if search.action != "new_query":
            continue
        typed.update({term: word.lower() for word in search.words for term in build_terms(word)})
        keys = key_terms(search.query)
        for term in build_terms(search.query) or search.query.lower().split():
            if term not in keys:
                continue
            position += 1
            counts[term] = counts.get(term, 0) + 1
            last_seen[term] = position
    if not counts:
        return ""
    best = max(counts, key=lambda term: (counts[term], last_seen[term]))
    return typed.get(best, best)
