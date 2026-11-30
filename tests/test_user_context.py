"""Unit tests of the visitor context: device, browser, IP hash and location."""
import pytest

from myapp.analytics.user_context import GeoLocator, is_bot, parse_user_agent

IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
IPAD = IPHONE.replace("iPhone; CPU iPhone OS", "iPad; CPU OS")
ANDROID = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/120.0.0.0 Mobile Safari/537.36")
WINDOWS = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/120.0.0.0 Safari/537.36")


@pytest.mark.parametrize("user_agent, device, os_name", [
    (IPHONE, "mobile", "iOS"), (IPAD, "tablet", "iOS"), (ANDROID, "mobile", "Android"),
    (ANDROID.replace("Mobile ", ""), "tablet", "Android"), (WINDOWS, "computer", "Windows"),
    ("curl/8.0", "unknown", None), ("", "unknown", None), (None, "unknown", None),
])
def test_device_and_os(user_agent, device, os_name):
    context = parse_user_agent(user_agent)
    assert (context["device"], context["os"], is_bot(user_agent)) == (device, os_name, False)
    assert set(context) == {"browser", "os", "device"}


def test_bot_is_detected():
    assert is_bot("Mozilla/5.0 (compatible; Googlebot/2.1)") is True


def test_location_is_empty_without_a_database(tmp_path, caplog):
    assert GeoLocator(None).lookup("8.8.8.8") == (None, None, None)
    assert GeoLocator(str(tmp_path / "missing.mmdb")).lookup("8.8.8.8") == (None, None, None)
    assert "GeoIP" in caplog.text


def test_location_is_read_from_the_database():
    class Reader:
        def get(self, ip):
            return {"country": {"iso_code": "ES", "names": {"en": "Spain"}}, "city": {"names": {"en": "Barcelona"}}}

    locator = GeoLocator(None)
    locator.reader = Reader()
    assert locator.lookup("8.8.8.8") == ("ES", "Spain", "Barcelona")
    assert locator.lookup("127.0.0.1") == (None, None, None)
    assert locator.lookup("not an ip") == (None, None, None)
