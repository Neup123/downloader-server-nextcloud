"""Personal cookie responses are owner-scoped and contain metadata only."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, Request

from nextcloud_exapp import main as gateway
from nextcloud_exapp.user import UserContext, scoped_cookie_filename


OWNER = UserContext("alice", None)
FILE = "site.txt"
SCOPED = scoped_cookie_filename("alice", FILE)


def request(payload):
    async def receive():
        return {"type": "http.request", "body": json.dumps(payload).encode(), "more_body": False}
    return Request({"type": "http", "method": "PUT", "path": "/", "headers": []}, receive)


def test_personal_cookie_mutation_allowlists_metadata(monkeypatch):
    core = AsyncMock(return_value={"filename": SCOPED, "size_bytes": 4,
                                    "stored": True, "content_base64": "synthetic-private"})
    monkeypatch.setattr(gateway, "core_json", core)
    assert asyncio.run(gateway.user_cookie_upload(
        FILE, request({"content_base64": "ZGF0YQ=="}), OWNER)) == {
        "filename": FILE, "size_bytes": 4, "stored": True}
    core.assert_awaited_once_with("PUT", "cookies/" + SCOPED,
                                  payload={"content_base64": "ZGF0YQ=="})
    core.reset_mock()
    core.return_value = {"filename": SCOPED, "deleted": True, "secret": "synthetic-private"}
    assert asyncio.run(gateway.user_cookie_delete(FILE, OWNER)) == {
        "filename": FILE, "deleted": True}
    core.assert_awaited_once_with("DELETE", "cookies/" + SCOPED)


@pytest.mark.parametrize("reply", [
    None, {"filename": SCOPED, "size_bytes": 4},
    {"filename": SCOPED, "size_bytes": True, "stored": True},
    {"filename": "other-owner.txt", "size_bytes": 4, "stored": True},
    {"filename": SCOPED, "size_bytes": -1, "stored": True},
])
def test_unverified_cookie_write_does_not_claim_success(monkeypatch, reply):
    monkeypatch.setattr(gateway, "core_json", AsyncMock(return_value=reply))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.user_cookie_upload(
            FILE, request({"content_base64": "ZGF0YQ=="}), OWNER))
    assert exc.value.status_code == 502


@pytest.mark.parametrize("payload", [
    None, [], {}, {"content_base64": []},
    {"content_base64": ""}, {"content_base64": "x", "owner_id": "bob"},
])
def test_invalid_personal_upload_never_reaches_core(monkeypatch, payload):
    core = AsyncMock()
    monkeypatch.setattr(gateway, "core_json", core)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.user_cookie_upload(FILE, request(payload), OWNER))
    assert exc.value.status_code == 422
    core.assert_not_awaited()


def test_delete_and_listing_require_verified_response(monkeypatch):
    core = AsyncMock(return_value={"filename": "other-owner.txt", "deleted": True})
    monkeypatch.setattr(gateway, "core_json", core)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.user_cookie_delete(FILE, OWNER))
    assert exc.value.status_code == 502
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.user_cookies(OWNER))
    assert exc.value.status_code == 502


def test_core_json_redacts_cookie_error_input(monkeypatch):
    import httpx
    from types import SimpleNamespace

    monkeypatch.setattr(gateway, "config", lambda: SimpleNamespace(
        origin="https://core.example", token="disposable-test-token"))

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def request(self, *_args, **_kwargs):
            return httpx.Response(422, json={"detail": [
                {"input": "synthetic-private-value"}]})

    monkeypatch.setattr(gateway.httpx, "AsyncClient", lambda **_kwargs: FakeClient())
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.core_json("PUT", "cookies/" + SCOPED,
                                      payload={"content_base64": "synthetic-private-value"}))
    assert exc.value.status_code == 422
    assert exc.value.detail == "Site cookie request failed"


def test_cookie_test_uses_only_signed_owner_and_allowlisted_result(monkeypatch):
    core = AsyncMock(return_value={"result": "valid", "secret": "never return"})
    monkeypatch.setattr(gateway, "core_json", core)
    url = "https://example.com/watch"
    assert asyncio.run(gateway.user_cookie_test("example.com.txt", request({"url": url}), OWNER)) == {"result": "valid"}
    core.assert_awaited_once_with("POST", "cookies/" + scoped_cookie_filename("alice", "example.com.txt") + "/test",
                                  payload={"owner_id": "alice", "url": url})
    core.reset_mock()
    for data in ({"url": url, "owner_id": "bob"}, {"url": "https://evil.com/watch"}, {"url": "http://example.com/watch"}):
        with pytest.raises(HTTPException) as error:
            asyncio.run(gateway.user_cookie_test("example.com.txt", request(data), OWNER))
        assert error.value.status_code == 422
    core.assert_not_awaited()
    core.return_value = {"result": "unexpected", "secret": "never return"}
    with pytest.raises(HTTPException) as error:
        asyncio.run(gateway.user_cookie_test("example.com.txt", request({"url": url}), OWNER))
    assert error.value.status_code == 502
