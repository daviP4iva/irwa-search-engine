"""
Analytics tables, kept in memory and saved to a JSON file after each change.

Made for a single-process server without threads (see app.run in web_app.py).
"""
import logging
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional

from myapp.analytics import missions as mission_rules
from myapp.analytics.models import Click, Mission, Search, Session, Visitor
from myapp.analytics.storage import JsonStorage
from myapp.analytics.user_context import GeoLocator, parse_user_agent

logger = logging.getLogger(__name__)

SESSION_TIMEOUT = timedelta(minutes=30)
CLOCK_TOLERANCE_MS = 2000  # the clocks of the browser and the server are not identical
SETTINGS = ("min_rating", "min_price", "max_price", "sort_by", "algorithm")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_text(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds")


def _same_text(query: str) -> str:
    """Key to compare queries ignoring upper case and extra spaces."""
    return " ".join(query.casefold().split())


class AnalyticsData:
    """Methods to record what the visitors do. The tables are dictionaries: id -> row."""

    def __init__(self, storage: JsonStorage, geo: Optional[GeoLocator] = None,
                 clock: Callable[[], datetime] = _utc_now):
        """
        :param storage: where the tables are loaded from and saved to
        :param geo: finds the country and city of an IP (optional)
        :param clock: returns the current UTC time (replaced in the tests)
        """
        self.storage = storage
        self.geo = geo or GeoLocator(None)
        self.clock = clock

        tables = storage.load()
        self.visitors: Dict[str, Visitor] = tables["visitors"]
        self.sessions: Dict[str, Session] = tables["sessions"]
        self.missions: Dict[str, Mission] = tables["missions"]
        self.searches: Dict[str, Search] = tables["searches"]
        self.clicks: Dict[str, Click] = tables["clicks"]

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def _save(self) -> None:
        """A problem with the file must not break the website: the data stays in memory
        and the next save will try to write everything again."""
        try:
            self.storage.save({"visitors": self.visitors, "sessions": self.sessions,
                               "missions": self.missions, "searches": self.searches,
                               "clicks": self.clicks})
        except (OSError, ValueError):
            logger.exception("Could not save the analytics file %s", self.storage.path)

    # ---------- visitors and sessions ----------

    def current_session(self, visitor_id: str) -> Optional[Session]:
        """Latest session of the visitor, or None if it has finished (or never existed)."""
        own = [s for s in self.sessions.values() if s.visitor_id == visitor_id]
        if not own:
            return None
        latest = max(own, key=lambda s: s.last_activity_at)
        pause = self.clock() - datetime.fromisoformat(latest.last_activity_at)
        return latest if pause <= SESSION_TIMEOUT else None

    def start_or_resume_session(self, visitor_id: str, user_agent: Optional[str],
                                ip: Optional[str]) -> Session:
        """Record activity of a visitor. Starts a new session after a pause of more than 30 minutes."""
        now = _to_text(self.clock())
        visitor = self.visitors.get(visitor_id) or Visitor(visitor_id, first_seen=now, last_seen=now)
        self.visitors[visitor_id] = replace(visitor, last_seen=now)

        session = self.current_session(visitor_id)
        if session:
            session = replace(session, last_activity_at=now)
        else:
            # the location must be found now, because the IP is not stored
            country_code, country, city = self.geo.lookup(ip)
            session = Session(session_id=self.new_id(), visitor_id=visitor_id,
                              started_at=now, last_activity_at=now,
                              country_code=country_code, country=country, city=city,
                              **parse_user_agent(user_agent))
        self.sessions[session.session_id] = session
        self._save()
        return session

    # ---------- searches and missions ----------

    def _visitor_searches(self, visitor_id: str) -> List[Search]:
        """Searches of a visitor, from oldest to newest."""
        return [s for s in self.searches.values()
                if self.sessions[s.session_id].visitor_id == visitor_id]

    def _open_mission_searches(self, visitor_id: str, now: datetime) -> List[Search]:
        return [s for s in self._visitor_searches(visitor_id)
                if now - datetime.fromisoformat(self.missions[s.mission_id].last_search_at)
                <= mission_rules.MISSION_WINDOW]

    def record_search(self, search_id: str, session_id: str, query: str, *,
                      result_pids: List[str], total_found: int, match_mode: str,
                      ignored_words: List[str], search_time_ms: float,
                      main_sub_category: Optional[str],
                      min_rating: Optional[float] = None, min_price: Optional[float] = None,
                      max_price: Optional[float] = None, sort_by: str = "relevance",
                      algorithm: str = "ours") -> Search:
        """
        Store a search with the filters and results of that moment, and assign its mission.

        The action is decided with the latest search with the same text in the session:
        none -> new_query | different filters, order or algorithm -> filter_change | equal -> repeat.
        "Back to results" and reloading the page run the search again, so both are repeats.
        """
        now = self.clock()
        visitor_id = self.sessions[session_id].visitor_id
        settings = dict(zip(SETTINGS, (min_rating, min_price, max_price, sort_by, algorithm)))
        words = query.split()

        in_session = [s for s in self.searches.values() if s.session_id == session_id]
        same = next((s for s in reversed(in_session)
                     if _same_text(s.query) == _same_text(query)), None)
        if same is None:
            action, root_id = "new_query", search_id
            mission_id = mission_rules.find_mission(
                query, main_sub_category,
                self._open_mission_searches(visitor_id, now)) or self.new_id()
        else:
            changed = any(getattr(same, name) != value for name, value in settings.items())
            action = "filter_change" if changed else "repeat"
            root_id, mission_id = same.root_search_id, same.mission_id

        search = Search(
            search_id=search_id, session_id=session_id, mission_id=mission_id,
            searched_at=_to_text(now), position_in_session=len(in_session) + 1,
            query=query, words=words, word_count=len(words), **settings,
            result_pids=list(result_pids), total_found=total_found, match_mode=match_mode,
            ignored_words=list(ignored_words), search_time_ms=search_time_ms,
            main_sub_category=main_sub_category, action=action,
            root_search_id=root_id)
        self.searches[search_id] = search
        self._update_mission(search, visitor_id)
        self._save()
        return search

    def _update_mission(self, search: Search, visitor_id: str) -> None:
        """Create the mission of a search that was just stored, or update it."""
        label = mission_rules.top_word(
            s for s in self.searches.values() if s.mission_id == search.mission_id)
        mission = self.missions.get(search.mission_id) or Mission(
            mission_id=search.mission_id, visitor_id=visitor_id, started_at=search.searched_at,
            last_search_at=search.searched_at, top_word=label)
        self.missions[search.mission_id] = replace(
            mission, last_search_at=search.searched_at, top_word=label)

    def record_rag(self, search_id: str, status: str, pids: List[str]) -> None:
        """Add the RAG answer. It is slow, so the search is always stored before calling the RAG."""
        self.searches[search_id] = replace(
            self.searches[search_id], rag_status=status, rag_pids=list(pids))
        self._save()

    # ---------- clicks ----------

    def record_click(self, session_id: str, pid: str, product_name: str,
                     search_id: Optional[str] = None, from_ai: bool = False) -> Click:
        """
        Store a click on a product.

        The search id comes from the browser, so it is only accepted if the search belongs to the
        same visitor and showed this product. The rank is taken from the saved results. Clicks in
        the AI summary have no rank, because the user did not click on a position of the list.

        :param from_ai: the click says that it comes from the AI summary. It is only accepted if
                        the AI recommended the product
        """
        visitor_id = self.sessions[session_id].visitor_id
        search = self.searches.get(search_id) if search_id else None
        if search and (self.sessions[search.session_id].visitor_id != visitor_id
                       or pid not in search.result_pids):
            search = None

        rank = None
        if search and not (from_ai and pid in search.rag_pids):
            rank = search.result_pids.index(pid) + 1

        click = Click(
            click_id=self.new_id(), session_id=session_id,
            search_id=search.search_id if search else None,
            pid=pid, product_name=product_name, rank=rank,
            clicked_at=_to_text(self.clock()))
        self.clicks[click.click_id] = click
        self._save()
        return click

    def _own_click(self, visitor_id: str, click_id: str) -> Optional[Click]:
        click = self.clicks.get(click_id)
        if click is None or self.sessions[click.session_id].visitor_id != visitor_id:
            return None
        return click

    def record_dwell(self, visitor_id: str, click_id: str, dwell_ms: int) -> bool:
        """
        Add the dwell time measured by the browser. It does not count as visitor activity.

        Only the first one is stored. Impossible times are ignored, and also the ones that are
        longer than the session timeout, because that session has already finished.

        :return: False if the click does not exist or belongs to another visitor
        """
        click = self._own_click(visitor_id, click_id)
        if click is None:
            return False
        one_ms = timedelta(milliseconds=1)
        elapsed_ms = (self.clock() - datetime.fromisoformat(click.clicked_at)) / one_ms
        limit_ms = min(elapsed_ms + CLOCK_TOLERANCE_MS, SESSION_TIMEOUT / one_ms)
        if click.dwell_ms is None and dwell_ms <= limit_ms:
            self.clicks[click_id] = replace(click, dwell_ms=dwell_ms)
            self._save()
        return True

    def remove_reload(self, visitor_id: str, click_id: str) -> bool:
        """
        Remove the click created when a details page is loaded again, because it is not a new click.

        The browser asks for it, so it is only removed if there is an earlier click of the same
        visitor on the same product and from the same search. The only click is never removed.

        :return: False if the click does not exist or belongs to another visitor
        """
        click = self._own_click(visitor_id, click_id)
        if click is None:
            return False
        for other in self.clicks.values():  # in order of time
            if other.click_id == click_id:
                break  # there is no earlier click
            if (other.pid, other.search_id) == (click.pid, click.search_id) \
                    and self._own_click(visitor_id, other.click_id) and click.dwell_ms is None:
                del self.clicks[click_id]
                self._save()
                break
        return True
