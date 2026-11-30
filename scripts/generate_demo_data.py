"""
Creates data/demo_analytics.json: SIMULATED visits to show how the dashboard works.

The searches are run with the real search engine, but the visitors, queries, clicks and times are
invented. All the algorithms use the same rules for the clicks, so the differences between them are
random: they do not say which algorithm is better. The result is always the same (fixed seed).

Run it from the root folder of the project:  python -m scripts.generate_demo_data
"""
import json
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

from myapp.analytics.analytics_data import AnalyticsData
from myapp.analytics.storage import JsonStorage
from myapp.search.load_corpus import load_corpus
from myapp.search.search_engine import SearchEngine

ROOT = Path(__file__).resolve().parents[1]
CORPUS_FILE = ROOT / "data" / "fashion_products_dataset.json"
OUTPUT_FILE = ROOT / "data" / "demo_analytics.json"
NOTE = ("SIMULATED DATA. Created by scripts/generate_demo_data.py to show how the dashboard works. "
        "It does not describe real users and it must not be used for conclusions.")

SEED = 7
START = datetime(2026, 11, 16, 8, tzinfo=timezone.utc)
VISITS = 85
VISITORS = 18
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.0 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) Gecko/20100101 Firefox/120.0",
]
TASKS = [  # queries of each shopping task. "zzqx" has no results
    ["women leggings", "cotton leggings", "black cotton leggings"],
    ["men slim jeans", "blue slim jeans"],
    ["men printed t-shirt", "black t-shirt"],
    ["women kurta", "printed kurta"],
    ["zzqx"],
    ["men running shoes"],
    ["women sweatshirt", "women hooded sweatshirt"],
    ["men track pants"],
]
ALGORITHMS = ["ours", "bm25", "tfidf", "w2v"]
OPTIONS = [{"min_rating": 4.0}, {"max_price": 800.0}, {"min_price": 300.0},
           {"sort_by": "price_asc"}, {"sort_by": "rating_desc"}]
DWELL_SECONDS = [4, 7, 14, 20, 28, 38, 47, 75, 110, 220]

# Probabilities. They are the same for all the algorithms
LEAVES_WITHOUT_SEARCHING = 0.1
NO_OPTIONS = 0.65
CLICKS = 0.55
CLICKS_ON_AI = 0.12
COMES_BACK = 0.7
RANK_DECAY = 0.4  # position bias: the first results get more clicks


class Simulation:
    def __init__(self) -> None:
        self.random = random.Random(SEED)
        self.id_random = random.Random(SEED + 1)  # the ids do not change the simulated behaviour
        self.now = START
        self.corpus = load_corpus(str(CORPUS_FILE))
        self.engine = SearchEngine(self.corpus)
        self.storage = JsonStorage(OUTPUT_FILE)
        self.data = AnalyticsData(_NoStorage(), clock=lambda: self.now)
        self.data.new_id = lambda: "demo-{:08x}".format(self.id_random.getrandbits(32))

    def wait(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)

    def run(self) -> None:
        for _ in range(VISITS):
            self._visit()

    def _visit(self) -> None:
        number = self.random.randrange(VISITORS)
        self.wait(self.random.randrange(2000, 13000))
        if self.now.hour < 7:  # there are no visits during the night
            self.now = self.now.replace(hour=8 + self.random.randrange(4))
        visitor = "demo-visitor-{}".format(number)
        user_agent = USER_AGENTS[number % len(USER_AGENTS)]
        self.data.start_or_resume_session(visitor, user_agent, None)
        if self.random.random() < LEAVES_WITHOUT_SEARCHING:
            return
        algorithm = self.random.choice(ALGORITHMS)
        for query in self.random.choice(TASKS):
            no_options = self.random.random() < NO_OPTIONS
            steps = [{}] if no_options else [{}, self.random.choice(OPTIONS)]
            for options in steps:
                self._search(visitor, user_agent, query, algorithm, options)

    def _search(self, visitor: str, user_agent: str, query: str, algorithm: str,
                options: Dict[str, Any]) -> None:
        self.wait(self.random.randrange(12, 40))
        session = self.data.start_or_resume_session(visitor, user_agent, None)
        response = self.engine.search(query, None, algorithm=algorithm, **options)
        pids = [product.pid for product in response.results]
        categories = Counter(p.sub_category for p in response.results if p.sub_category)
        search = self.data.record_search(
            self.data.new_id(), session.session_id, query, result_pids=pids,
            total_found=response.total_found, match_mode=response.match_mode,
            ignored_words=response.ignored_terms,
            search_time_ms=round(self.id_random.uniform(2, 60), 2),  # invented, so the file does not change
            main_sub_category=categories.most_common(1)[0][0] if categories else None,
            algorithm=algorithm, **options)
        if pids and self.random.random() < CLICKS:
            self._click(visitor, session.session_id, search.search_id, pids)

    def _click(self, visitor: str, session_id: str, search_id: str, pids: list) -> None:
        position = min(int(self.random.expovariate(RANK_DECAY)), len(pids) - 1)
        pid = pids[position]
        on_ai = self.random.random() < CLICKS_ON_AI
        if on_ai:
            self.data.record_rag(search_id, "match", [pid])
        click = self.data.record_click(session_id, pid, self.corpus[pid].title, search_id, on_ai)
        seconds = self.random.choice(DWELL_SECONDS)
        self.wait(seconds)
        if self.random.random() < COMES_BACK:
            self.data.record_dwell(visitor, click.click_id, seconds * 1000)

    def save(self) -> None:
        self.storage.save({name: getattr(self.data, name)
                           for name in ("visitors", "sessions", "missions", "searches", "clicks")})
        content = json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))
        OUTPUT_FILE.write_text(json.dumps({"note": NOTE, **content}, ensure_ascii=False, indent=1) + "\n",
                               encoding="utf-8")


class _NoStorage:
    """The simulation is saved only once, at the end."""
    path = OUTPUT_FILE

    def load(self) -> Dict[str, dict]:
        return {name: {} for name in ("visitors", "sessions", "missions", "searches", "clicks")}

    def save(self, tables: Dict[str, dict]) -> None:
        pass


def main() -> None:
    simulation = Simulation()
    simulation.run()
    simulation.save()
    print("Simulated data saved in {}: {} sessions, {} searches and {} clicks".format(
        OUTPUT_FILE.name, len(simulation.data.sessions), len(simulation.data.searches),
        len(simulation.data.clicks)))


if __name__ == "__main__":
    main()
