import os
from json import JSONEncoder

import httpagentparser  # for getting the user agent as json
from flask import Flask, render_template, session, redirect, url_for
from flask import request

from myapp.analytics.analytics_data import AnalyticsData, ClickedDoc
from myapp.search.load_corpus import load_corpus
from myapp.search.objects import Document, StatsDocument
from myapp.search.search_engine import SearchEngine, SORT_OPTIONS, DEFAULT_SORT
from myapp.search.algorithms import ALGORITHMS, DEFAULT_ALGORITHM
from myapp.core.preprocess import MISSING
from myapp.generation.rag import RAGGenerator
from dotenv import load_dotenv
load_dotenv()  # take environment variables from .env


# *** for using method to_json in objects ***
def _default(self, obj):
    return getattr(obj.__class__, "to_json", _default.default)(obj)
_default.default = JSONEncoder().default
JSONEncoder.default = _default
# end lines ***for using method to_json in objects ***


# instantiate the Flask application
app = Flask(__name__)

# random 'secret_key' is used for persisting data in secure cookie
app.secret_key = os.getenv("SECRET_KEY")
# open browser dev tool to see the cookies
app.config["SESSION_COOKIE_NAME"] = os.getenv("SESSION_COOKIE_NAME", "irwa_session")
# instantiate our in memory persistence
analytics_data = AnalyticsData()
# instantiate RAG generator
rag_generator = RAGGenerator()

# load documents corpus into memory.
full_path = os.path.realpath(__file__)
path, filename = os.path.split(full_path)
file_path = path + "/" + os.getenv("DATA_FILE_PATH")
corpus = load_corpus(file_path)
# Log first element of corpus to verify it loaded correctly:
print("\nCorpus is loaded... \n First element:\n", list(corpus.values())[0])

# instantiate our search engine: builds the inverted index and the ranking statistics once
search_engine = SearchEngine(corpus)


# ---------- ranking algorithm selector (header, top right) ----------

def current_algorithm():
    algorithm = session.get('algorithm', DEFAULT_ALGORITHM)
    return algorithm if algorithm in search_engine.available_algorithms() else DEFAULT_ALGORITHM


@app.before_request
def remember_algorithm():
    """Any page accepts ?algo=<key>: the choice is stored in the session and used by every next search."""
    algorithm = request.args.get('algo')
    if algorithm in search_engine.available_algorithms():
        session['algorithm'] = algorithm


@app.context_processor
def inject_algorithms():
    return {'algorithms': search_engine.available_algorithms(),
            'current_algorithm': current_algorithm(),
            'default_algorithm': DEFAULT_ALGORITHM}


# Home URL "/"
@app.route('/')
def index():
    print("starting home url /...")

    # flask server creates a session by persisting a cookie in the user's browser.
    # the 'session' object keeps data between multiple requests. Example:
    session['some_var'] = "Some value that is kept in session"

    user_agent = request.headers.get('User-Agent')
    print("Raw user browser:", user_agent)

    user_ip = request.remote_addr
    agent = httpagentparser.detect(user_agent)

    print("Remote IP: {} - JSON user browser {}".format(user_ip, agent))
    print(session)
    return render_template('index.html', page_title="Welcome")


def _parse_number(name, lo=None, hi=None):
    """Read an optional numeric URL parameter; returns None if missing, invalid or out of range."""
    raw = (request.values.get(name) or '').strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        return None
    return value


@app.route('/search', methods=['GET', 'POST'])
def search():
    """Search action: read the query typed in the UI and pass it to the engine's search function."""
    
    # The query arrives in the URL (?q=...) so results pages can be bookmarked,
    # shared and reached with the browser's Back button without re-submitting a form.
    # (request.values also accepts the legacy POST form field for compatibility.)
    search_query = (request.values.get('q') or request.values.get('search-query') or '').strip()

    # server-side guard: never run the engine with an empty query
    if not search_query:
        return redirect(url_for('index'))

    session['last_search_query'] = search_query
    session['last_search_url'] = request.full_path  # for the "Back to results" link of the details page

    search_id = analytics_data.save_query_terms(search_query)

    # Optional filters (rating, price) and ordering, also taken from the URL
    filters = {
        'min_rating': _parse_number('min_rating', lo=0, hi=5),
        'min_price': _parse_number('min_price', lo=0),
        'max_price': _parse_number('max_price', lo=0),
    }
    if filters['min_price'] is not None and filters['max_price'] is not None \
            and filters['min_price'] > filters['max_price']:
        filters['min_price'], filters['max_price'] = filters['max_price'], filters['min_price']
    sort_by = request.values.get('sort', DEFAULT_SORT)
    if sort_by not in SORT_OPTIONS:
        sort_by = DEFAULT_SORT
    # ranking algorithm chosen in the selector of the header (kept in the session)
    algorithm = current_algorithm()

    response = search_engine.search(search_query, search_id, sort_by=sort_by,
                                    algorithm=algorithm, **filters)
    results = response.results

    # generate RAG response based on user query and retrieved results
    # (the search context -- AND/OR match, ignored words, filters and sort -- is passed to the prompt)
    rag_response = rag_generator.generate_response(search_query, response, filters=filters, sort_by=sort_by)
    print("RAG response:", rag_response)

    found_count = response.total_found
    session['last_found_count'] = found_count

    print(session)

    return render_template('results.html', results_list=results, page_title="Results",
                           found_counter=found_count, rag_response=rag_response,
                           search_query=search_query, filters=filters, sort_by=sort_by,
                           sort_options=SORT_OPTIONS, response=response)


@app.route('/doc_details', methods=['GET'])
def doc_details():
    """Product details page: all the information of one document of the corpus."""
    clicked_doc_id = (request.args.get("pid") or "").strip()
    doc = corpus.get(clicked_doc_id)
    if doc is None:
        return render_template('not_found.html', page_title="Product not found", pid=clicked_doc_id), 404

    # where the click came from (passed by the results page)
    search_id = request.args.get("search_id")
    rank = request.args.get("rank", type=int)
    print("click in id={} (search_id={}, rank={})".format(clicked_doc_id, search_id, rank))

    # store data in statistics table 1
    analytics_data.fact_clicks[clicked_doc_id] = analytics_data.fact_clicks.get(clicked_doc_id, 0) + 1
    print("fact_clicks count for id={} is {}".format(clicked_doc_id, analytics_data.fact_clicks[clicked_doc_id]))

    # attributes table: every product_details entry with a real value
    details = []
    for key, value in (doc.product_details or {}).items():
        text = " ".join(str(value).split())
        if text and text.lower() not in MISSING:
            details.append((key, text))

    return render_template('doc_details.html', page_title=doc.title, doc=doc, details=details,
                           rank=rank, back_url=session.get('last_search_url'),
                           last_query=session.get('last_search_query'))


def image_size(url, size=832):
    """Product images are stored at 128x128; the same CDN serves bigger versions (416, 832...)."""
    return (url or "").replace("/image/128/128/", "/image/{0}/{0}/".format(size))


app.jinja_env.filters['image_size'] = image_size


@app.route('/stats', methods=['GET'])
def stats():
    """
    Show simple statistics example. ### Replace with yourdashboard ###
    :return:
    """

    docs = []
    for doc_id in analytics_data.fact_clicks:
        row: Document = corpus[doc_id]
        count = analytics_data.fact_clicks[doc_id]
        doc = StatsDocument(pid=row.pid, title=row.title, description=row.description, url=row.url, count=count)
        docs.append(doc)
    
    # simulate sort by ranking
    docs.sort(key=lambda doc: doc.count, reverse=True)
    return render_template('stats.html', clicks_data=docs)


@app.route('/dashboard', methods=['GET'])
def dashboard():
    visited_docs = []
    for doc_id in analytics_data.fact_clicks.keys():
        d: Document = corpus[doc_id]
        doc = ClickedDoc(doc_id, d.description, analytics_data.fact_clicks[doc_id])
        visited_docs.append(doc)

    # simulate sort by ranking
    visited_docs.sort(key=lambda doc: doc.counter, reverse=True)

    for doc in visited_docs: print(doc)
    return render_template('dashboard.html', visited_docs=visited_docs)


# New route added for generating an examples of basic Altair plot (used for dashboard)
@app.route('/plot_number_of_views', methods=['GET'])
def plot_number_of_views():
    return analytics_data.plot_number_of_views()


if __name__ == "__main__":
    app.run(port=int(os.getenv("PORT", 8088)), host="0.0.0.0", threaded=False, debug=os.getenv("DEBUG"))
