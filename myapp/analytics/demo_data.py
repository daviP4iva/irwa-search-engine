"""
Simulated data to show how the dashboard works, created by scripts/generate_demo_data.py.

It is only read from its own file. It is never added to the real data or saved with it: the
dashboard shows one or the other.
"""
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Optional, Union

from myapp.analytics.storage import AnalyticsStorageError, JsonStorage

logger = logging.getLogger(__name__)

REAL_VIEW = "real"


def load_demo_tables(path: Union[str, Path]) -> Optional[SimpleNamespace]:
    """Tables with the same format as AnalyticsData, but without methods to change or save them.
    The demo is optional: None if the file does not exist or cannot be read."""
    if not Path(path).exists():
        return None
    try:
        return SimpleNamespace(**JsonStorage(path).load())
    except AnalyticsStorageError as error:
        logger.warning("The simulated data of the dashboard cannot be used: %s", error)
        return None


def show_simulated(requested: Optional[str], has_demo: bool) -> bool:
    """The simulated data is shown first, and the real data with /dashboard?data=real."""
    return has_demo and requested != REAL_VIEW
