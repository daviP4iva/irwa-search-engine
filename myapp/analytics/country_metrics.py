"""
Most searched words by country, for the dashboard map.

Real and simulated searches use the same calculation but are never mixed;
the simulated ones come from their own file and are only used in the map.
"""
import json
import logging
import math
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Sequence, Union

from myapp.analytics.grouping import SearchGroup, Tables
from myapp.analytics.usage_metrics import count_words

logger = logging.getLogger(__name__)

MIN_VISITORS = 3     # privacy: fewer visitors could reveal one person's searches
WORDS_PER_COUNTRY = 5
COLOUR_LEVELS = 4


@dataclass(frozen=True)
class CountrySearch:
    country_code: str  # ISO code of two letters, the same as in the map
    country: str
    visitor_id: str
    query: str


def real_country_searches(tables: Tables, searches: Sequence[SearchGroup]) -> List[CountrySearch]:
    """Searches with a known country. Each one counts once, without filter changes or repeats."""
    rows = []
    for group in searches:
        session = tables.sessions[group.first.session_id]
        if session.country_code:
            rows.append(CountrySearch(session.country_code, session.country or session.country_code,
                                      session.visitor_id, group.first.query))
    return rows


def load_demo_searches(path: Union[str, Path]) -> List[CountrySearch]:
    """Read the simulated searches; errors are only logged (the map is optional)."""
    try:
        content = json.loads(Path(path).read_text(encoding="utf-8"))
        rows = []
        for item in content["searches"]:
            rows.extend(CountrySearch(item["country_code"], item["country"], "demo-{}".format(number),
                                      item["query"])
                        for number in range(item["times"]))
        return rows
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        logger.warning("The demo data of the map cannot be used (%s): %r", path, error)
        return []


def words_by_country(rows: Sequence[CountrySearch]) -> List[Dict[str, Any]]:
    """Searches and top words of countries with at least MIN_VISITORS visitors
    (countries with only stop words are skipped).
    """
    by_code: Dict[str, List[CountrySearch]] = defaultdict(list)
    for row in rows:
        by_code[row.country_code].append(row)
    countries = [
        {"code": code, "country": members[0].country, "searches": len(members),
         "words": count_words(row.query for row in members)[:WORDS_PER_COUNTRY]}
        for code, members in by_code.items()
        if len({row.visitor_id for row in members}) >= MIN_VISITORS]
    countries = [country for country in countries if country["words"]]
    return sorted(countries, key=lambda country: (-country["searches"], country["country"]))


def country_map(real: Sequence[CountrySearch], demo: Sequence[CountrySearch]) -> Dict[str, Any]:
    """Map data: real searches if a country has enough visitors, otherwise the demo.

    Colour by number of searches: 1..max split into COLOUR_LEVELS equal parts.
    """
    countries = words_by_country(real)
    simulated = not countries and bool(demo)
    if simulated:
        countries = words_by_country(demo)
    maximum = max((country["searches"] for country in countries), default=0)

    legend = []
    for level in range(1, COLOUR_LEVELS + 1):
        low = (level - 1) * maximum // COLOUR_LEVELS + 1
        high = level * maximum // COLOUR_LEVELS
        if low <= high:
            legend.append({"level": level, "low": low, "high": high})
    return {
        "simulated": simulated,
        "legend": legend,
        "countries": {country["code"]: {
            "country": country["country"], "searches": country["searches"], "words": country["words"],
            "level": math.ceil(COLOUR_LEVELS * country["searches"] / maximum),
        } for country in countries},
    }
