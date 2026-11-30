"""
Rows of the analytics tables. Tables are linked by ids:

    Visitor --< Session --< Search >-- Mission      (A --< B: one A has many B)
       |           `------< Click  >-- Search       (the search of a click is optional)
       `------< Mission

Products are not copied here: `pid` points to the corpus.
All the times are UTC texts in ISO 8601 format. None means "unknown", never 0.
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
    """Physical session: activity of a visitor without a pause of more than 30 minutes."""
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
    """Logical session: related searches of a visitor. It can continue in later sessions."""
    mission_id: str
    visitor_id: str
    started_at: str
    last_search_at: str
    top_word: str  # only a label, it is not used to group searches


@dataclass(frozen=True)
class Search:
    """One execution of the search engine: what was asked and what was shown."""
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
    result_pids: List[str]            # products shown, in order: the first one has rank 1
    total_found: int                  # matching products, including those not shown
    match_mode: str                   # and | or | none
    main_sub_category: Optional[str]  # most common sub-category of the products shown
    ignored_words: List[str]          # words of the query that are not in the catalogue
    action: str                       # new_query | filter_change | repeat
    search_time_ms: float             # search engine only, without the RAG
    rag_status: Optional[str] = None  # match | partial | none | error
    rag_pids: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class Click:
    """A product opened in our details page, or in the original website from the list of results.

    `search_id` and `rank` also say where the click was made:
        both have a value          -> list of results
        search_id without rank     -> AI summary, because it is not a position of the list
        none of them has a value   -> direct link, or a search that is not known
    """
    click_id: str
    session_id: str
    search_id: Optional[str]
    pid: str
    product_name: str
    rank: Optional[int]
    clicked_at: str
    dwell_ms: Optional[int] = None    # from opening the product to coming back to the results
