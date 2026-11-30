"""
Ranking algorithms from Part 3, restructured for the web app:
everything that does not depend on the query (tf, df, idf, norms, lengths...) is computed
ONCE when the app starts (SearchIndex), so each search only touches the candidate documents.

Algorithms (same formulas as the Part 3 notebook):
  - tfidf : cosine between tf-idf vectors, tf = 1 + log(count), idf = log(N/df) + 1
  - bm25  : k1 = 1.5, b = 0.75, idf = log((N - df + 0.5)/(df + 0.5) + 1)
  - ours  : 0.5 * bm25/max_bm25 + 0.2 * title_match + 0.2 * rating/5 + 0.1 * discount/100,
            x 0.5 if out of stock (rating missing -> 0.6)
  - w2v   : cosine between the average word2vec vector of the query and of the product
            (vectors trained with myapp/search/word2vec.py, loaded from data/word2vec_vectors.npz)
"""
import math
import os

import numpy as np
from collections import Counter, defaultdict
from typing import Dict, List, Set, Tuple

from myapp.core.preprocess import build_terms, preprocess_details
from myapp.search.objects import Document
from myapp.search import word2vec

Ranking = List[Tuple[str, float]]  # [(pid, score)] best first

BM25_K1 = 1.5
BM25_B = 0.75
NO_RATING = 0.6  # 3 stars out of 5 for products without reviews


def document_terms(doc: Document) -> List[str]:
    """Preprocessed terms of a product: title + description + cleaned attributes (as in Part 3)."""
    text_terms = build_terms((doc.title or "") + " " + (doc.description or ""))
    detail_terms = build_terms(" ".join(preprocess_details(doc.product_details)))
    return text_terms + detail_terms


class SearchIndex:
    """Inverted index + all the query-independent statistics of the corpus."""

    def __init__(self, corpus: Dict[str, Document], w2v_path: str = word2vec.DEFAULT_PATH):
        self.corpus = corpus
        self.N = len(corpus)

        # word2vec vectors (optional: if the file is missing the w2v ranking is not available)
        self.w2v_word_id, self.w2v_vectors = None, None
        if w2v_path and os.path.exists(w2v_path):
            self.w2v_word_id, self.w2v_vectors = word2vec.load_vectors(w2v_path)
        else:
            print("word2vec vectors not found ({}): run `python -m myapp.search.word2vec` "
                  "to enable the Word2Vec ranking".format(w2v_path))
        self.w2v_row: Dict[str, int] = {}
        doc_vectors = []

        # tf[term][pid] = count in title + description + cleaned attributes
        self.tf: Dict[str, Dict[str, int]] = defaultdict(dict)
        self.doc_len: Dict[str, int] = {}
        self.title_terms: Dict[str, Set[str]] = {}

        for pid, doc in corpus.items():
            terms = document_terms(doc)
            if self.w2v_vectors is not None:
                self.w2v_row[pid] = len(doc_vectors)
                doc_vectors.append(self.text_vector(terms))
            self.doc_len[pid] = len(terms)
            self.title_terms[pid] = set(build_terms(doc.title or ""))
            for term, count in Counter(terms).items():
                self.tf[term][pid] = count
        self.tf = dict(self.tf)
        if self.w2v_vectors is not None:
            self.w2v_doc_matrix = np.array(doc_vectors)
            self.w2v_doc_norms = np.linalg.norm(self.w2v_doc_matrix, axis=1)

        self.df = {term: len(postings) for term, postings in self.tf.items()}
        self.avg_len = sum(self.doc_len.values()) / self.N

        # TF-IDF
        self.idf = {t: math.log(self.N / df) + 1 for t, df in self.df.items()}
        norms = defaultdict(float)
        for term, postings in self.tf.items():
            for pid, count in postings.items():
                norms[pid] += ((1 + math.log(count)) * self.idf[term]) ** 2
        self.doc_norm = {pid: math.sqrt(v) for pid, v in norms.items()}

        # BM25
        self.bm25_idf = {t: math.log((self.N - df + 0.5) / (df + 0.5) + 1) for t, df in self.df.items()}
        self.bm25_len_norm = {pid: BM25_K1 * (1 - BM25_B + BM25_B * l / self.avg_len)
                              for pid, l in self.doc_len.items()}

        # numeric features for our score
        self.rating = {pid: (d.average_rating / 5 if d.average_rating is not None else NO_RATING)
                       for pid, d in corpus.items()}
        self.discount = {pid: (d.discount / 100 if d.discount is not None else 0.0)
                         for pid, d in corpus.items()}

    @property
    def has_word2vec(self) -> bool:
        return self.w2v_vectors is not None

    def text_vector(self, terms: List[str]) -> np.ndarray:
        """Average of the word2vec vectors of the terms (words not in the vocabulary are skipped)."""
        rows = [self.w2v_word_id[t] for t in terms if t in self.w2v_word_id]
        if not rows:
            return np.zeros(self.w2v_vectors.shape[1])
        return self.w2v_vectors[rows].mean(axis=0)

    # ---------- retrieval ----------

    def known_terms(self, terms: List[str]) -> List[str]:
        return [t for t in terms if t in self.tf]

    def retrieve_and(self, terms: List[str]) -> List[str]:
        """Products that contain ALL the terms (title/description or attributes)."""
        if not terms or any(t not in self.tf for t in terms):
            return []
        # start from the rarest term: smaller intersections, faster
        terms = sorted(terms, key=lambda t: self.df[t])
        pids = set(self.tf[terms[0]])
        for t in terms[1:]:
            pids &= self.tf[t].keys()
            if not pids:
                break
        return sorted(pids)

    def retrieve_or(self, terms: List[str]) -> List[str]:
        """Products that contain AT LEAST ONE of the terms."""
        pids = set()
        for t in self.known_terms(terms):
            pids |= self.tf[t].keys()
        return sorted(pids)

    # ---------- ranking ----------

    def rank_tfidf(self, query_terms: List[str], candidates: List[str]) -> Ranking:
        q_counts = Counter(self.known_terms(query_terms))  # unknown words have no idf: skip them
        q_weights = {t: (1 + math.log(c)) * self.idf[t] for t, c in q_counts.items()}
        q_norm = math.sqrt(sum(w ** 2 for w in q_weights.values()))
        if q_norm == 0:
            return []
        scores = []
        for pid in candidates:
            dot = 0.0
            for t, w in q_weights.items():
                count = self.tf[t].get(pid)
                if count:
                    dot += w * (1 + math.log(count)) * self.idf[t]
            scores.append((pid, dot / (q_norm * self.doc_norm[pid])))
        return sorted(scores, key=lambda x: (-x[1], x[0]))

    def rank_bm25(self, query_terms: List[str], candidates: List[str]) -> Ranking:
        q_terms = list(dict.fromkeys(self.known_terms(query_terms)))
        scores = []
        for pid in candidates:
            norm = self.bm25_len_norm[pid]
            score = 0.0
            for t in q_terms:
                f = self.tf[t].get(pid, 0)
                if f:
                    score += self.bm25_idf[t] * f * (BM25_K1 + 1) / (f + norm)
            scores.append((pid, score))
        return sorted(scores, key=lambda x: (-x[1], x[0]))

    def rank_ours(self, query_terms: List[str], candidates: List[str]) -> Ranking:
        q_terms = list(dict.fromkeys(query_terms))
        bm25 = self.rank_bm25(query_terms, candidates)
        if not bm25 or bm25[0][1] <= 0:
            return bm25
        max_bm25 = bm25[0][1]
        scores = []
        for pid, s in bm25:
            title_match = sum(1 for t in q_terms if t in self.title_terms[pid]) / len(q_terms)
            score = (0.5 * s / max_bm25 + 0.2 * title_match
                     + 0.2 * self.rating[pid] + 0.1 * self.discount[pid])
            if self.corpus[pid].out_of_stock:
                score *= 0.5
            scores.append((pid, score))
        return sorted(scores, key=lambda x: (-x[1], x[0]))


    def rank_w2v(self, query_terms: List[str], candidates: List[str]) -> Ranking:
        if not self.has_word2vec:
            return self.rank_ours(query_terms, candidates)  # fallback if the vectors were not trained
        q_vec = self.text_vector(query_terms)
        q_norm = np.linalg.norm(q_vec)
        if q_norm == 0 or not candidates:
            return [(pid, 0.0) for pid in sorted(candidates)]
        rows = np.array([self.w2v_row[pid] for pid in candidates])
        denom = self.w2v_doc_norms[rows] * q_norm
        # errstate: numpy + macOS Accelerate BLAS raise spurious "divide by zero" warnings in matmul
        # even with finite inputs (the vectors are checked finite); the result is correct
        with np.errstate(all="ignore"):
            dots = self.w2v_doc_matrix[rows] @ q_vec
        cos = np.divide(dots, denom, out=np.zeros_like(dots), where=denom > 0)
        scores = list(zip(candidates, cos.tolist()))
        return sorted(scores, key=lambda x: (-x[1], x[0]))


# key -> (label shown in the UI, ranking function)
ALGORITHMS = {
    "ours": ("Custom score", SearchIndex.rank_ours),
    "bm25": ("BM25", SearchIndex.rank_bm25),
    "tfidf": ("TF-IDF + cosine", SearchIndex.rank_tfidf),
    "w2v": ("Word2Vec + cosine", SearchIndex.rank_w2v),
}
DEFAULT_ALGORITHM = "ours"
