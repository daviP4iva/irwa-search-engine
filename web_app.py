import math
import os
from collections import Counter
from json import JSONEncoder

from flask import Flask, g, render_template, session, redirect, url_for
from flask import request

from myapp.analytics.analytics_data import AnalyticsData
from myapp.analytics.country_metrics import load_demo_searches
from myapp.analytics.dashboard import build_dashboard
from myapp.analytics.demo_data import load_demo_tables, show_simulated
from myapp.analytics.storage import JsonStorage
from myapp.analytics.tracking import init_tracking, results_url
from myapp.analytics.user_context import GeoLocator
from myapp.search.load_corpus import load_corpus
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

MAX_QUERY_LENGTH = 200  # same limit as the search box


# instantiate the Flask application
app = Flask(__name__)

# random 'secret_key' is used for persisting data in secure cookie
app.secret_key = os.getenv("SECRET_KEY")
if not app.secret_key:
    raise RuntimeError("SECRET_KEY is missing: copy .env.example to .env and fill it in")
# open browser dev tool to see the cookies
app.config["SESSION_COOKIE_NAME"] = os.getenv("SESSION_COOKIE_NAME", "irwa_session")
# instantiate RAG generator
rag_generator = RAGGenerator()

# load documents corpus into memory.
full_path = os.path.realpath(__file__)
path, filename = os.path.split(full_path)
file_path = path + "/" + os.getenv("DATA_FILE_PATH")
corpus = load_corpus(file_path)
# Log first element of corpus to verify it loaded correctly:
print("\nCorpus is loaded... \n First element:\n", list(corpus.values())[0])

# analytics tables: kept in memory and saved to a JSON file
analytics_data = AnalyticsData(
    JsonStorage(os.path.join(path, os.getenv("ANALYTICS_FILE_PATH") or "data/analytics.json")),
    geo=GeoLocator(os.path.join(path, os.environ["GEOIP_DB_PATH"]) if os.getenv("GEOIP_DB_PATH") else None),
)
init_tracking(app, analytics_data, corpus)
# simulated data: only for the dashboard, never mixed with the real data
demo_tables = load_demo_tables(os.path.join(path, "data", "demo_analytics.json"))
demo_map_searches = load_demo_searches(os.path.join(path, "data", "demo_map_searches.json"))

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
    if not math.isfinite(value):  # float() also accepts "nan" and "inf"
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
    search_query = search_query[:MAX_QUERY_LENGTH].strip()

    # server-side guard: never run the engine with an empty query
    if not search_query:
        return redirect(url_for('index'))

    search_id = analytics_data.new_id()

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

    # store the search before calling the RAG, which is slow and could fail
    root_search_id = search_id
    if g.analytics_session:
        categories = Counter(doc.sub_category for doc in results if doc.sub_category)
        saved_search = analytics_data.record_search(
            search_id, g.analytics_session.session_id, search_query,
            result_pids=[doc.pid for doc in results], total_found=response.total_found,
            match_mode=response.match_mode, ignored_words=response.ignored_terms,
            search_time_ms=round(response.elapsed_ms, 2),
            main_sub_category=categories.most_common(1)[0][0] if categories else None,
            sort_by=sort_by, algorithm=algorithm, **filters)
        root_search_id = saved_search.root_search_id

    # generate RAG response based on user query and retrieved results
    # (the search context -- AND/OR match, ignored words, filters and sort -- is passed to the prompt)
    rag_response = rag_generator.generate_response(search_query, response, filters=filters, sort_by=sort_by)
    print("RAG response:", rag_response)
    if g.analytics_session:
        picks = [rag_response[name] for name in ("best", "alternative") if rag_response.get(name)]
        analytics_data.record_rag(search_id, rag_response["status"], [pick["pid"] for pick in picks])

    found_count = response.total_found

    return render_template('results.html', results_list=results, page_title="Results",
                           found_counter=found_count, rag_response=rag_response,
                           search_query=search_query, search_id=search_id, root_search_id=root_search_id,
                           filters=filters, sort_by=sort_by,
                           sort_options=SORT_OPTIONS, response=response)


@app.route('/doc_details', methods=['GET'])
def doc_details():
    """Product details page: all the information of one document of the corpus."""
    clicked_doc_id = (request.args.get("pid") or "").strip()
    doc = corpus.get(clicked_doc_id)
    if doc is None:
        return render_template('not_found.html', page_title="Product not found", pid=clicked_doc_id), 404

    # store the click. The search id comes from the URL, so record_click() checks it
    # and takes the rank from the results saved for that search
    click, clicked_search = None, None
    if g.analytics_session:
        click = analytics_data.record_click(
            g.analytics_session.session_id, doc.pid, doc.title,
            search_id=request.args.get("search_id"), from_ai=request.args.get("source") == "rag")
        # search of this click: "Back to results" is correct even with several tabs open
        clicked_search = analytics_data.searches.get(click.search_id)

    # attributes table: every product_details entry with a real value
    details = []
    for key, value in (doc.product_details or {}).items():
        text = " ".join(str(value).split())
        if text and text.lower() not in MISSING:
            details.append((key, text))

    return render_template('doc_details.html', page_title=doc.title, doc=doc, details=details,
                           click=click, rank=click.rank if click else None,
                           root_search_id=clicked_search.root_search_id if clicked_search else None,
                           back_url=results_url(clicked_search),
                           last_query=clicked_search.query if clicked_search else None)


def image_size(url, size=832):
    """Product images are stored at 128x128; the same CDN serves bigger versions (416, 832...)."""
    return (url or "").replace("/image/128/128/", "/image/{0}/{0}/".format(size))


app.jinja_env.filters['image_size'] = image_size


@app.route('/stats', methods=['GET'])
def stats():
    """Old example page, replaced by the dashboard."""
    return redirect(url_for('dashboard'))


@app.route('/dashboard', methods=['GET'])
def dashboard():
    """Analytics dashboard, calculated again each time the page is opened.
    It shows the simulated data, or the real data with ?data=real. They are never mixed."""
    simulated = show_simulated(request.args.get('data'), demo_tables is not None)
    content = build_dashboard(demo_tables if simulated else analytics_data, corpus,
                              search_engine.available_algorithms(), SORT_OPTIONS,
                              demo_map_searches, simulated)
    return render_template('dashboard.html', page_title="Analytics dashboard", dashboard=content,
                           has_demo=demo_tables is not None)


if __name__ == "__main__":
    app.run(port=int(os.getenv("PORT", 8088)), host="0.0.0.0", threaded=False, debug=os.getenv("DEBUG"))
