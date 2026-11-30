import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from myapp.core.preprocess import build_terms
from myapp.search.algorithms import ALGORITHMS, DEFAULT_ALGORITHM, SearchIndex
from myapp.search.objects import Document


# values of sort_by
SORT_OPTIONS = {
    "relevance": "Relevance",
    "price_asc": "Price: low to high",
    "price_desc": "Price: high to low",
    "rating_desc": "Rating: high to low",
}
DEFAULT_SORT = "relevance"


@dataclass
class SearchResponse:
    results: List[Document] = field(default_factory=list)  # top_k, final order
    total_found: int = 0          # matches after filters
    match_mode: str = "and"       # "and", "or" or "none"
    ignored_terms: List[str] = field(default_factory=list)  # words not in the catalogue
    algorithm: str = DEFAULT_ALGORITHM
    elapsed_ms: float = 0.0


def _passes_filters(doc: Document, min_rating: Optional[float],
                    min_price: Optional[float], max_price: Optional[float]) -> bool:
    """True if the document passes the filters (missing values fail)."""
    if min_rating is not None and (doc.average_rating is None or doc.average_rating < min_rating):
        return False
    if min_price is not None and (doc.selling_price is None or doc.selling_price < min_price):
        return False
    if max_price is not None and (doc.selling_price is None or doc.selling_price > max_price):
        return False
    return True


def _sort_results(ranked: List[Tuple[str, float]], corpus: Dict[str, Document],
                  sort_by: str) -> List[Tuple[str, float]]:
    """Reorder by price or rating; ties keep relevance order, missing values go last."""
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
    """Builds the index at start-up and answers queries."""

    def __init__(self, corpus: Dict[str, Document]):
        start = time.time()
        self.corpus = corpus
        self.index = SearchIndex(corpus)
        print("Search index built in {:.1f}s: {} terms, {} documents".format(
            time.time() - start, len(self.index.tf), self.index.N))

    def available_algorithms(self) -> Dict[str, str]:
        """key -> label of the usable rankings."""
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
        Main search function.

        :param search_query: text typed by the user
        :param search_id: id that links results and clicks in the analytics
        :param min_rating / min_price / max_price: optional filters
        :param sort_by: one of SORT_OPTIONS
        :param algorithm: one of ALGORITHMS
        :param top_k: number of results returned
        """
        start = time.time()
        if sort_by not in SORT_OPTIONS:
            sort_by = DEFAULT_SORT
        if algorithm not in self.available_algorithms():
            algorithm = DEFAULT_ALGORITHM

        response = SearchResponse(algorithm=algorithm)
        terms = build_terms(search_query)
        unique_terms = list(dict.fromkeys(terms))
        # unknown words, as typed
        response.ignored_terms = [w for w in search_query.split()
                                  if build_terms(w) and not self.index.known_terms(build_terms(w))]

        # 1. AND with the known words; OR if nothing matches
        candidates = self.index.retrieve_and(self.index.known_terms(unique_terms))
        if candidates:
            response.match_mode = "and"
        else:
            candidates = self.index.retrieve_or(unique_terms)
            response.match_mode = "or" if candidates else "none"

        # 2. filters
        candidates = [pid for pid in candidates
                      if _passes_filters(self.corpus[pid], min_rating, min_price, max_price)]
        response.total_found = len(candidates)

        # 3. ranking
        ranked = ALGORITHMS[algorithm][1](self.index, terms, candidates)

        # 4. optional sort
        ranked = _sort_results(ranked, self.corpus, sort_by)

        # 5. top_k
        for position, (pid, score) in enumerate(ranked[:top_k], start=1):
            response.results.append(self.corpus[pid].model_copy(update={
                "ranking": score,
                "position": position,
                # tells the details page and analytics where the click came from
                "details_url": "doc_details?pid={}&search_id={}&rank={}".format(pid, search_id, position),
            }))

        response.elapsed_ms = (time.time() - start) * 1000
        print("Search '{}' terms={} mode={} algo={} found={} filters=(rating>={}, price {}-{}) "
              "sort={} in {:.0f} ms".format(search_query, terms, response.match_mode, algorithm,
                                            response.total_found, min_rating, min_price, max_price,
                                            sort_by, response.elapsed_ms))
        return response
