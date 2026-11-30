"""Information about the visitor: browser, operating system, device and location."""
import ipaddress
import logging
from typing import Any, Dict, Optional, Tuple

import httpagentparser
import maxminddb

logger = logging.getLogger(__name__)

MAX_USER_AGENT_LENGTH = 512


def _detect(user_agent: Optional[str]) -> Dict[str, Any]:
    return httpagentparser.detect((user_agent or "")[:MAX_USER_AGENT_LENGTH])


def is_bot(user_agent: Optional[str]) -> bool:
    """True if the browser says that it is a bot. Bots that hide it cannot be detected."""
    return bool(_detect(user_agent).get("bot", False))


def _device(user_agent: str, os_name: Optional[str]) -> str:
    """The parser gives no device type, so look for the usual marks."""
    text = user_agent.lower()
    if os_name is None:
        return "unknown"
    if "ipad" in text or "tablet" in text or ("android" in text and "mobile" not in text):
        return "tablet"
    if "mobile" in text or "iphone" in text:
        return "mobile"
    return "computer"


def parse_user_agent(user_agent: Optional[str]) -> Dict[str, Optional[str]]:
    """Session fields from the User-Agent (which is not stored)."""
    agent = _detect(user_agent)
    os_name = agent.get("platform", {}).get("name")
    return {
        "browser": agent.get("browser", {}).get("name"),
        "os": os_name,
        "device": _device(user_agent or "", os_name),
    }


class GeoLocator:
    """Country and city from a local .mmdb file (IPs are never sent out)."""

    def __init__(self, database_path: Optional[str]):
        self.reader = None
        if not database_path:
            return
        try:
            self.reader = maxminddb.open_database(database_path)
        except (OSError, ValueError, maxminddb.InvalidDatabaseError) as error:
            logger.warning("GeoIP database not available, country and city will be empty: %s", error)

    def lookup(self, ip: Optional[str]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """(ISO code, country, city); all None for local IPs or without database."""
        if self.reader is None or not ip:
            return None, None, None
        try:
            if not ipaddress.ip_address(ip).is_global:
                return None, None, None
            record = self.reader.get(ip) or {}
        except (ValueError, maxminddb.InvalidDatabaseError) as error:
            logger.warning("Could not find the location of a visitor: %s", type(error).__name__)
            return None, None, None
        return (record.get("country", {}).get("iso_code"),
                record.get("country", {}).get("names", {}).get("en"),
                record.get("city", {}).get("names", {}).get("en"))
