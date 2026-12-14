"""Real signed route shape; mock Core responses contain only synthetic metadata."""
import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, Request

from nextcloud_exapp import main as gateway
from nextcloud_exapp.user import UserContext, scoped_cookie_filename


URL = "https://example.org/fixture.mpd"
OWNER = UserContext("alice", None)


def request(data):
    value = Request({"type": "http", "headers": []})
    value._json = data
    return value


def test_signed_route_reuses_actual_cookie_selection(monkeypatch):
    own = scoped_cookie_filename("alice", "example.org.txt")
    other = scoped_cookie_filename("bob", "example.org.txt")
    core = AsyncMock(side_effect=[
        {"capabilities": ["origin-scoped-cookies-v1"]},
        [{"filename": other}, {"filename": own}],
        {"required": True, "unexpected_metadata": "synthetic-private"},
    ])
    monkeypatch.setattr(gateway, "core_json", core)
    result = asyncio.run(gateway.user_cookie_remedy(request({"url": URL, "engine": "n-m3u8dl-re"}), OWNER))
    assert result == {"required": True}
    core.assert_awaited_with("POST", "cookie-remedy",
                            payload={"owner_id": "alice", "url": URL, "engine": "n-m3u8dl-re", "cookies_file": own})
    route = next(route for route in gateway.APP.routes if route.path == "/user/api/cookie-remedy")
    assert any(dep.call.__name__ == "require_user" for dep in route.dependant.dependencies)


@pytest.mark.parametrize("data", [
    {}, {"url": URL, "owner_id": "bob"}, {"url": URL, "cookies_file": "foreign.txt"},
    {"url": "https://example.org/page", "engine": "n-m3u8dl-re"}, {"url": "file:///tmp/private.mpd"},
    {"url": URL, "engine": ["auto"]}, {"url": URL, "engine": "gallery-dl"},
    {"url": "https://user:pass@example.org/file.mpd"},
])
def test_untrusted_input_is_rejected_before_core(monkeypatch, data):
    core = AsyncMock()
    monkeypatch.setattr(gateway, "core_json", core)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.user_cookie_remedy(request(data), OWNER))
    assert exc.value.status_code == 422
    core.assert_not_awaited()


def test_old_core_or_invalid_response_is_not_a_positive_hint(monkeypatch):
    core = AsyncMock(side_effect=[
        HTTPException(404, "Old options"),
        HTTPException(404, "Old remedy"),
    ])
    monkeypatch.setattr(gateway, "core_json", core)
    assert asyncio.run(gateway.user_cookie_remedy(request({"url": URL, "engine": "n-m3u8dl-re"}), OWNER)) == {"required": False}
    core.side_effect = [{"capabilities": []}, {"required": "true"}]
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.user_cookie_remedy(request({"url": URL, "engine": "n-m3u8dl-re"}), OWNER))
    assert exc.value.status_code == 502


def test_general_link_uses_existing_auto_cookie_selection(monkeypatch):
    own = scoped_cookie_filename("alice", "example.org.txt")
    core = AsyncMock(side_effect=[[{"filename": own}], {"required": True}])
    monkeypatch.setattr(gateway, "core_json", core)
    url = "https://example.org/watch"
    assert asyncio.run(gateway.user_cookie_remedy(request({"url": url}), OWNER)) == {"required": True}
    core.assert_awaited_with("POST", "cookie-remedy",
                            payload={"owner_id": "alice", "url": url, "engine": "auto", "cookies_file": own})


def test_recording_uses_the_same_capability_and_owner_selection(monkeypatch):
    own = scoped_cookie_filename("alice", "twitch.tv.txt")
    other = scoped_cookie_filename("bob", "twitch.tv.txt")
    core = AsyncMock(side_effect=[
        {"capabilities": ["domain-scoped-cookie-file-v1"]},
        [{"filename": other}, {"filename": own}],
        {"required": True},
    ])
    monkeypatch.setattr(gateway, "core_json", core)
    url = "https://www.twitch.tv/fixture"
    assert asyncio.run(gateway.user_cookie_remedy(request({"url": url, "engine": "streamlink"}), OWNER)) == {"required": True}
    core.assert_awaited_with("POST", "cookie-remedy",
                            payload={"owner_id": "alice", "url": url, "engine": "streamlink", "cookies_file": own})
