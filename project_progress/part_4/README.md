# IRWA Project - Part 4: User Interface, RAG and Web Analytics

In this part the search engine of Parts 1-3 becomes a Flask web application. It has three blocks:

1. **User interface:** a search page, a results page and a product details page.
2. **RAG:** an AI summary of the results, generated with an LLM through the Groq API.
3. **Web analytics:** usage tracking and a dashboard.

All the code is in the repository root (`web_app.py`, `myapp/`, `templates/`, `static/`). This folder only has
this README and the dashboard screenshots (`screenshots/`, made with **simulated** data).

---

## What is implemented

### 1. Search page (`/`)

A central search box with a *Search* button.
- Empty or whitespace-only queries are blocked in the browser and on the server.
- The query is sent with GET (`/search?q=...`), so a results page can be bookmarked and reached with *Back*.

### 2. Search action and search function

The route `/search` (`web_app.py`) reads the query and the filters from the URL and calls
`SearchEngine.search()` (`myapp/search/search_engine.py`):

```python
search(search_query, search_id=None, min_rating=None, min_price=None, max_price=None,
       sort_by="relevance", algorithm="ours", top_k=20) -> SearchResponse
```

| Parameter | Meaning |
|---|---|
| `min_rating`, `min_price`, `max_price` | Filters. They remove products before the ranking, they do not change the score |
| `sort_by` | `relevance`, `price_asc`, `price_desc` or `rating_desc`. It reorders after the ranking |
| `algorithm` | `ours`, `bm25`, `tfidf` or `w2v` |
| `top_k` | Number of results shown (20) |

The filters (sort, minimum rating, minimum and maximum price) appear on the results page, below the search box.

### 3. Search algorithms

Each search has two stages:

- **Retrieval:**
  1. The query is preprocessed as in Part 3: lowercase, split joined words, `t-shirt` → `tshirt`, remove stop words, Porter stemming.
  2. Words that are not in the catalogue are ignored, and the user is told which ones.
  3. An **AND** search is run: a product must contain all the words.
  4. Only if AND finds nothing, the search is relaxed to **OR** (any word), with a warning.
- **Ranking:** one of the four Part 3 algorithms, with the same formulas.

| Selector | Key | Formula |
|---|---|---|
| **Custom score** (default) | `ours` | `0.5·BM25/max_BM25 + 0.2·title_match + 0.2·rating/5 + 0.1·discount/100`, ×0.5 if out of stock |
| BM25 | `bm25` | k1 = 1.5, b = 0.75 |
| TF-IDF + cosine | `tfidf` | tf = 1 + log(count), idf = log(N/df) + 1 |
| Word2Vec + cosine | `w2v` | cosine of the average word vectors (CBOW + negative sampling, numpy) |

- **Selector:** the algorithm is chosen with the *Ranking* selector at the top right of every page. The choice is kept in the session.
- **Precomputation:** everything that does not depend on the query is computed once at start-up (tf, df, idf, norms, word2vec document vectors), so a search takes a few milliseconds.
- **Word2Vec vectors:** they are trained once and saved in `data/word2vec_vectors.npz`.
- **Consistency with Part 3:** the results and the P@10, AP@10 and NDCG@10 metrics are the same as in the Part 3 notebook.

### 4. Results page (`/search`)

The page shows "Found X results for "query" (showing the top 20)", the time and the algorithm used. Each result has:

- **Required:** title, description, selling price, discount, average rating and a link to the original website.
- **Extra:** ranking position, image, brand and sub-category, original price (struck through), *out of stock* label and seller.

### 5. AI summary (RAG)

The code is in `myapp/generation/rag.py`. The model is `openai/gpt-oss-20b` (Groq), with temperature 0.2 and JSON output.
The baseline RAG only sent the PID and the title of each product. Our version improves it in four ways:

- **Product data:** the top 10 results without duplicates, with brand, type, price, original price, discount, rating, stock, main attributes and a short description.
- **Prompt rules:** use only the given data, copy PIDs exactly, analyse the request first (including the filters and the sort order) and treat price limits and filters as hard requirements.
- **Search context:** AND or OR match, ignored words, active filters and sort order.
- **Answer:** best product and alternative with links, status `match` / `partial` / `none`, and validation that discards invented PIDs. The LLM is not called when there are no results.

The baseline is kept as `generate_response_baseline()` for comparison.

### 6. Product details page (`/doc_details?pid=...`)

It shows every field of the corpus:
- image gallery, price and savings, stock, link to the original website;
- full description, all the attributes (`product_details`), category, sub-category, internal id and crawl date;
- the position of the product in the search and a *Back to results* link;
- a 404 page for unknown products.

### 7. Web analytics (`/dashboard`)

- **Data:** visitors, sessions, missions, searches and clicks (with rank and dwell time) are tracked and saved in `data/analytics.json`.
- **Dashboard:** it compares the algorithms (MRR, CTR by position) and shows what people search for and how they use the website.
- **Map:** the map by country uses **simulated** data and is labelled as such.

The data model, the metrics and the tests are explained in [myapp/analytics/README.md](../../myapp/analytics/README.md).

---

## Running it from scratch

### Requirements

- **Python 3.10 or later.** `numpy 2.2` does not install on older versions.
- **Internet connection,** for the AI summary. Everything else works offline.
- **A free Groq API key** for the AI summary: [console.groq.com/keys](https://console.groq.com/keys).

### 1. Clone the repository

```bash
git clone https://github.com/daviP4iva/irwa-search-engine.git
cd irwa-search-engine
```

The corpus (`data/fashion_products_dataset.json`) and the trained word2vec vectors are included in the repository.

### 2. Create the virtual environment and install the dependencies

Use a Python 3.10+ interpreter (check it with `python3 --version`; if it is older, call it explicitly, e.g. `python3.12`):

```bash
python3 -m venv irwa_venv
irwa_venv/bin/pip install -r requirements.txt
```

On Windows use `irwa_venv\Scripts\pip` and `irwa_venv\Scripts\python` instead of `irwa_venv/bin/...`.

### 3. Download the NLTK stop words (only once)

```bash
irwa_venv/bin/python -c "import nltk; nltk.download('stopwords')"
```

### 4. Create the `.env` file

```bash
cp .env.example .env
```

Then edit `.env`:

| Variable | Value |
|---|---|
| `SECRET_KEY` | Any long random string. Generate one with `python3 -c "import secrets; print(secrets.token_hex(32))"`. **Required:** the app does not start without it |
| `GROQ_API_KEY` | Your Groq API key. Without it, the search works but the AI summary shows "Unavailable" |
| `GROQ_MODEL` | Leave `openai/gpt-oss-20b` |
| Others | The defaults are fine. `GEOIP_DB_PATH` is optional (country and city of the visitors) |

`.env` is in `.gitignore`: never commit it.

### 5. Start the web app

```bash
irwa_venv/bin/python web_app.py
```

Starting takes a few seconds: it loads the corpus, builds the index and loads the word2vec vectors.
When it prints `Running on http://127.0.0.1:8088`, open:

- Search engine: [http://localhost:8088](http://localhost:8088)
- Dashboard: [http://localhost:8088/dashboard](http://localhost:8088/dashboard)

Stop it with `Ctrl+C`. To use another port: `PORT=8090 irwa_venv/bin/python web_app.py`.

---

## Optional

**Run the tests** (analytics, 98 tests):

```bash
irwa_venv/bin/pip install -r requirements-dev.txt
irwa_venv/bin/python -m pytest -q
```

**Retrain the word2vec vectors** (about 2.5 minutes, gives the same vectors as Part 3):

```bash
irwa_venv/bin/python -m myapp.search.word2vec
```

**Choose the ranking from the URL:** add `algo=ours|bm25|tfidf|w2v` to any page, e.g. `/search?q=men+slim+jeans+blue&algo=bm25`.

---

## Troubleshooting

| Problem | Cause and solution |
|---|---|
| `ModuleNotFoundError` (e.g. `httpagentparser`, `flask`) | `python` is not the one of the virtual environment. Run `irwa_venv/bin/python web_app.py`, or activate the environment with `source irwa_venv/bin/activate` and check `which python` |
| `RuntimeError: SECRET_KEY is missing` | The `.env` file is missing or has no `SECRET_KEY` (step 4) |
| `LookupError: stopwords` | Step 3 was skipped |
| The AI summary shows "Unavailable" | No `GROQ_API_KEY`, no internet connection, or the model in `GROQ_MODEL` does not exist. Changes in `.env` need a restart of the app |
| `Address already in use` | Port 8088 is busy: stop the other process or use `PORT=8090` |
| The ranking selector does not show Custom score | The session remembers the last choice. Select *Custom score* again or open `/?algo=ours` |
| *Word2Vec + cosine* is not in the selector | `data/word2vec_vectors.npz` is missing: retrain it (see *Optional*) |
