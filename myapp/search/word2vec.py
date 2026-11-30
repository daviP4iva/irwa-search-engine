"""
Word2vec (CBOW + negative sampling) implemented with numpy, same as the Part 3 notebook
(same hyper-parameters and seed, so it produces the same vectors).

Training takes a few minutes, so it is NOT done when the web app starts: the vectors are trained
once and saved to data/word2vec_vectors.npz, which the app loads at start-up.

Train / re-train the vectors (from the project root):
    python -m myapp.search.word2vec
"""
import os
import time
from collections import Counter
from typing import Dict, List, Tuple

import numpy as np

DIM = 100        # vector size
WINDOW = 5       # words each side
MIN_COUNT = 5    # words that appear less than this are ignored
NEG = 5          # negative samples
EPOCHS = 10
BATCH = 256
LR = 0.05        # decreases linearly every step
SEED = 42

DEFAULT_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "data", "word2vec_vectors.npz")


def _sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -10, 10)))  # clip or exp overflows


def _get_contexts(word_ids, docs):
    """ids of the 2*WINDOW words around each word (only inside the same product), -1 if none."""
    n = len(word_ids)
    ctx = np.full((n, 2 * WINDOW), -1)
    col = 0
    for off in range(-WINDOW, WINDOW + 1):
        if off == 0:
            continue
        shifted = np.roll(word_ids, -off)
        shifted_doc = np.roll(docs, -off)
        if off > 0:
            shifted_doc[-off:] = -1  # roll wraps around the end, we don't want that
        else:
            shifted_doc[:-off] = -1
        ctx[:, col] = np.where(shifted_doc == docs, shifted, -1)
        col += 1
    return ctx


def train_word2vec(doc_terms: List[List[str]], log=print) -> Tuple[List[str], np.ndarray]:
    """
    :param doc_terms: preprocessed terms of every product (title + description + attributes), in corpus order
    :return: (vocabulary, W_in) -- W_in[i] is the embedding of vocab[i]
    """
    rng = np.random.default_rng(SEED)

    word_counts = Counter(t for terms in doc_terms for t in terms)
    vocab = [w for w, c in word_counts.items() if c >= MIN_COUNT]
    word_id = {w: i for i, w in enumerate(vocab)}
    V = len(vocab)
    freq = np.array([word_counts[w] for w in vocab], dtype=float)

    # whole corpus as a list of ids + the product each word belongs to
    ids, doc_of_word = [], []
    for d, terms in enumerate(doc_terms):
        for t in terms:
            if t in word_id:
                ids.append(word_id[t])
                doc_of_word.append(d)
    ids = np.array(ids)
    doc_of_word = np.array(doc_of_word)
    log("word2vec: vocabulary {} | words in the corpus {}".format(V, len(ids)))

    # negatives ~ freq^0.75, subsampling of very frequent words
    neg_probs = freq ** 0.75
    neg_probs = neg_probs / neg_probs.sum()
    threshold = 0.001 * freq.sum()
    keep_prob = np.minimum(1, (np.sqrt(freq / threshold) + 1) * threshold / freq)

    W_in = (rng.random((V, DIM)) - 0.5) / DIM
    W_out = np.zeros((V, DIM))

    total_steps = EPOCHS * (len(ids) // BATCH + 1)
    step = 0
    for epoch in range(EPOCHS):
        start = time.time()
        keep = rng.random(len(ids)) < keep_prob[ids]
        centers = ids[keep]
        contexts = _get_contexts(ids[keep], doc_of_word[keep])
        has_context = (contexts >= 0).any(axis=1)
        centers, contexts = centers[has_context], contexts[has_context]

        order = rng.permutation(len(centers))
        total_loss = 0
        for begin in range(0, len(order), BATCH):
            lr = LR * max(1 - step / total_steps, 0.0001)
            step += 1
            batch = order[begin:begin + BATCH]
            center = centers[batch]
            ctx = contexts[batch]
            mask = ctx >= 0
            ctx = np.where(mask, ctx, 0)
            n_ctx = mask.sum(axis=1, keepdims=True)

            h = (W_in[ctx] * mask[:, :, None]).sum(axis=1) / n_ctx  # average of the context vectors

            negatives = rng.choice(V, size=(len(batch), NEG), p=neg_probs)
            targets = np.concatenate([center[:, None], negatives], axis=1)  # col 0 = real word
            labels = np.zeros(targets.shape)
            labels[:, 0] = 1

            u = W_out[targets]
            pred = _sigmoid(np.einsum("bd,bkd->bk", h, u))
            total_loss += -np.log(pred[:, 0] + 1e-9).sum() - np.log(1 - pred[:, 1:] + 1e-9).sum()

            g = pred - labels
            grad_h = np.einsum("bk,bkd->bd", g, u)
            np.add.at(W_out, targets, -lr * g[:, :, None] * h[:, None, :])
            np.add.at(W_in, ctx, (-lr * grad_h / n_ctx)[:, None, :] * mask[:, :, None])

        log("word2vec epoch {}/{}: loss = {:.3f} ({:.0f}s)".format(
            epoch + 1, EPOCHS, total_loss / len(order), time.time() - start))
    return vocab, W_in


def save_vectors(path: str, vocab: List[str], vectors: np.ndarray):
    np.savez_compressed(path, vocab=np.array(vocab), vectors=vectors)


def load_vectors(path: str = DEFAULT_PATH) -> Tuple[Dict[str, int], np.ndarray]:
    data = np.load(path, allow_pickle=False)
    vocab = [str(w) for w in data["vocab"]]
    return {w: i for i, w in enumerate(vocab)}, data["vectors"]


if __name__ == "__main__":
    import sys
    from dotenv import load_dotenv

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
    from myapp.search.algorithms import document_terms
    from myapp.search.load_corpus import load_corpus

    load_dotenv()
    root = os.path.join(os.path.dirname(__file__), "..", "..")
    corpus = load_corpus(os.path.join(root, os.getenv("DATA_FILE_PATH", "data/fashion_products_dataset.json")))
    t0 = time.time()
    vocab, vectors = train_word2vec([document_terms(doc) for doc in corpus.values()])
    save_vectors(DEFAULT_PATH, vocab, vectors)
    print("saved {} vectors to {} in {:.0f}s".format(len(vocab), os.path.normpath(DEFAULT_PATH), time.time() - t0))
