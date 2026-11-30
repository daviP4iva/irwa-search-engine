import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from myapp.core.preprocess import build_terms
from myapp.search.algorithms import ALGORITHMS, DEFAULT_ALGORITHM, SearchIndex
from myapp.search.objects import Document


# Allowed values for the `sort_by` parameter of SearchEngine.search()
SORT_OPTIONS = {
    "relevance": "Relevance",
    "price_asc": "Price: low to high",
    "price_desc": "Price: high to low",
    "rating_desc": "Rating: high to low",
}
DEFAULT_SORT = "relevance"


@dataclass
class SearchResponse:
    results: List[Document] = field(default_factory=list)  # the top_k documents, in final order
    total_found: int = 0          # matching documents after the filters (before top_k)
    match_mode: str = "and"       # "and": all query words | "or": relaxed, some words | "none"
    ignored_terms: List[str] = field(default_factory=list)  # query words not in the catalogue
    algorithm: str = DEFAULT_ALGORITHM
    elapsed_ms: float = 0.0


def _passes_filters(doc: Document, min_rating: Optional[float],
                    min_price: Optional[float], max_price: Optional[float]) -> bool:
    """True if the document satisfies every active filter.
    Documents with a missing value are excluded when a filter on that value is active."""
    if min_rating is not None and (doc.average_rating is None or doc.average_rating < min_rating):
        return False
    if min_price is not None and (doc.selling_price is None or doc.selling_price < min_price):
        return False
    if max_price is not None and (doc.selling_price is None or doc.selling_price > max_price):
        return False
    return True


def _sort_results(ranked: List[Tuple[str, float]], corpus: Dict[str, Document],
                  sort_by: str) -> List[Tuple[str, float]]:
    """Re-order the ranked list. Python's sort is stable, so ties keep their relevance order.
    Documents without a price / rating always go last."""
    if sort_by == "price_asc":
        return sorted(ranked, key=lambda r: (corpus[r[0]].selling_price is None,
                                             corpus[r[0]].selling_price or 0))
    if sort_by == "price_desc":
        return sorted(ranked, key=lambda r: (corpus[r[0]].selling_price is None,
                                             -(corpus[r[0]].selling_price or 0)))
    if sort_by == "rating_desc":
        return sorted(ranked, key=lambda r: (corpus[r[0]].average_rating is None,
                                             -(corpus[r[0]].average_rating or 0)))
    return ranked  # "relevance": keep the ranking order


class SearchEngine:
    """Search engine: builds the index once at start-up and answers queries with it."""

    def __init__(self, corpus: Dict[str, Document]):
        start = time.time()
        self.corpus = corpus
        self.index = SearchIndex(corpus)
        print("Search index built in {:.1f}s: {} terms, {} documents".format(
            time.time() - start, len(self.index.tf), self.index.N))

    def available_algorithms(self) -> Dict[str, str]:
        """key -> label of the rankings that can be used (w2v only if its vectors were loaded)."""
        return {key: label for key, (label, _) in ALGORITHMS.items()
                if key != "w2v" or self.index.has_word2vec}

    def search(self, search_query: str, search_id: Optional[int] = None,
               min_rating: Optional[float] = None,
               min_price: Optional[float] = None,
               max_price: Optional[float] = None,
               sort_by: str = DEFAULT_SORT,
               algorithm: str = DEFAULT_ALGORITHM,
               top_k: int = 20) -> SearchResponse:
        """
        General search function of the engine.

        :param search_query: text typed by the user
        :param search_id: id of this search (links results and clicks in the analytics)
        :param min_rating: only keep products with average_rating >= min_rating
        :param min_price: only keep products with selling_price >= min_price
        :param max_price: only keep products with selling_price <= max_price
        :param sort_by: one of SORT_OPTIONS ("relevance", "price_asc", "price_desc", "rating_desc")
        :param algorithm: ranking function, one of ALGORITHMS ("ours", "bm25", "tfidf", "w2v")
        :param top_k: maximum number of results returned
        :return: SearchResponse with the documents in the final order and some info about the search
        """
        start = time.time()
        if sort_by not in SORT_OPTIONS:
            sort_by = DEFAULT_SORT
        if algorithm not in self.available_algorithms():
            algorithm = DEFAULT_ALGORITHM

        response = SearchResponse(algorithm=algorithm)
        terms = build_terms(search_query)
        unique_terms = list(dict.fromkeys(terms))
        # words of the query that do not exist in the catalogue (typos, unknown brands...), as typed
        response.ignored_terms = [w for w in search_query.split()
                                  if build_terms(w) and not self.index.known_terms(build_terms(w))]

        # 1. Retrieval: AND with the words that exist in the catalogue.
        #    If no product has all of them, relax to OR (any word)
        candidates = self.index.retrieve_and(self.index.known_terms(unique_terms))
        if candidates:
            response.match_mode = "and"
        else:
            candidates = self.index.retrieve_or(unique_terms)
            response.match_mode = "or" if candidates else "none"

        # 2. Filters on rating and price (before ranking: less work)
        candidates = [pid for pid in candidates
                      if _passes_filters(self.corpus[pid], min_rating, min_price, max_price)]
        response.total_found = len(candidates)

        # 3. Ranking with the chosen algorithm
        ranked = ALGORITHMS[algorithm][1](self.index, terms, candidates)

        # 4. Optional re-ordering by price or rating
        ranked = _sort_results(ranked, self.corpus, sort_by)

        # 5. Keep the top_k and build the result objects
        for position, (pid, score) in enumerate(ranked[:top_k], start=1):
            response.results.append(self.corpus[pid].model_copy(update={
                "ranking": score,
                "position": position,
                # search_id + rank: the details page (and later the analytics) know where the click came from
                "details_url": "doc_details?pid={}&search_id={}&rank={}".format(pid, search_id, position),
            }))

        response.elapsed_ms = (time.time() - start) * 1000
        print("Search '{}' terms={} mode={} algo={} found={} filters=(rating>={}, price {}-{}) "
              "sort={} in {:.0f} ms".format(search_query, terms, response.match_mode, algorithm,
                                            response.total_found, min_rating, min_price, max_price,
                                            sort_by, response.elapsed_ms))
        return response
