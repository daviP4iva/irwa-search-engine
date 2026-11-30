"""
Rows of the analytics tables, linked by ids:

    Visitor --< Session --< Search >-- Mission      (A --< B: one A has many B)
       |           `------< Click  >-- Search       (optional)
       `------< Mission

`pid` points to the corpus. Times are UTC ISO 8601 texts; None means unknown.
"""
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass(frozen=True)
class Visitor:
    """One browser cookie (not necessarily one person)."""
    visitor_id: str
    first_seen: str
    last_seen: str


@dataclass(frozen=True)
class Session:
    """Physical session: activity without a pause of more than 30 minutes."""
    session_id: str
    visitor_id: str
    started_at: str
    last_activity_at: str
    browser: Optional[str] = None
    os: Optional[str] = None
    device: str = "unknown"             # computer | mobile | tablet | unknown
    country_code: Optional[str] = None  # ISO code (ES, FR...), to find the country in the map
    country: Optional[str] = None
    city: Optional[str] = None


@dataclass(frozen=True)
class Mission:
    """Logical session: related searches; it can span several sessions."""
    mission_id: str
    visitor_id: str
    started_at: str
    last_search_at: str
    top_word: str  # only a label, it is not used to group searches


@dataclass(frozen=True)
class Search:
    """One run of the search engine: what was asked and what was shown."""
    search_id: str
    session_id: str
    mission_id: str
    root_search_id: str               # first search of a chain of filter changes and repeats
    searched_at: str
    position_in_session: int
    query: str                        # as typed
    words: List[str]                  # words as typed, in order
    word_count: int
    min_rating: Optional[float]
    min_price: Optional[float]
    max_price: Optional[float]
    sort_by: str
    algorithm: str
    result_pids: List[str]            # products shown, rank 1 first
    total_found: int                  # all matching products
    match_mode: str                   # and | or | none
    main_sub_category: Optional[str]  # most common sub-category of the products shown
    ignored_words: List[str]          # words of the query that are not in the catalogue
    action: str                       # new_query | filter_change | repeat
    search_time_ms: float             # search engine only, without the RAG
    rag_status: Optional[str] = None  # match | partial | none | error
    rag_pids: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class Click:
    """A product opened from our site.

    search_id + rank -> results list; search_id only -> AI summary; neither -> direct link.
    """
    click_id: str
    session_id: str
    search_id: Optional[str]
    pid: str
    product_name: str
    rank: Optional[int]
    clicked_at: str
    dwell_ms: Optional[int] = None    # from opening the product to returning to the results
