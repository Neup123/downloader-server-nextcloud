"""Signed admin-only gateway for Core-owned provisioned cookies."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, Request
from fastapi.routing import APIRoute

from nextcloud_exapp import main as gateway
from nextcloud_exapp.user import require_admin


def body_request(payload):
    async def receive():
        return {"type": "http.request", "body": json.dumps(payload).encode(), "more_body": False}
    return Request({"type": "http", "method": "PUT", "path": "/", "headers": []}, receive)


def test_provided_cookie_admin_scope_and_redacted_views(monkeypatch):
    core = AsyncMock(return_value=[{"hostname": "media.example", "stored": True,
                                    "content": "synthetic-must-not-leak"}])
    monkeypatch.setattr(gateway, "core_json", core)
    assert asyncio.run(gateway.admin_provided_cookies(admin=None)) == [
        {"hostname": "media.example", "stored": True}]
    core.assert_awaited_once_with("GET", "provided-cookies")
    core.reset_mock()
    core.return_value = {"hostname": "media.example", "stored": True, "content": "synthetic"}
    payload = {"content_base64": "Zml4dHVyZQ=="}
    assert asyncio.run(gateway.admin_provided_cookie_upload(
        "MEDIA.EXAMPLE.", body_request(payload), admin=None)) == {
        "hostname": "media.example", "stored": True}
    core.assert_awaited_once_with("PUT", "provided-cookies/media.example", payload=payload)
    core.reset_mock()
    core.return_value = {"hostname": "media.example", "deleted": True, "secret": "synthetic"}
    assert asyncio.run(gateway.admin_provided_cookie_delete("media.example", admin=None)) == {
        "hostname": "media.example", "deleted": True}
    core.assert_awaited_once_with("DELETE", "provided-cookies/media.example")


@pytest.mark.parametrize("hostname", ["../cookies", "media.example/secret", "a%2fb.example",
                                     "https://media.example", " media.example", "..", "a?b"])
def test_unsafe_route_never_reaches_core(monkeypatch, hostname):
    core = AsyncMock()
    monkeypatch.setattr(gateway, "core_json", core)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.admin_provided_cookie_delete(hostname, admin=None))
    assert exc.value.status_code == 422
    core.assert_not_awaited()


@pytest.mark.parametrize("payload", [None, [], {}, {"content_base64": []},
                                   {"content_base64": ""}, {"content_base64": "x", "owner_id": "bob"}])
def test_invalid_upload_never_reaches_core(monkeypatch, payload):
    core = AsyncMock()
    monkeypatch.setattr(gateway, "core_json", core)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.admin_provided_cookie_upload(
            "media.example", body_request(payload), admin=None))
    assert exc.value.status_code == 422
    core.assert_not_awaited()


def test_large_upload_and_untrusted_core_error_do_not_leak(monkeypatch):
    core = AsyncMock(side_effect=HTTPException(status_code=422, detail="synthetic credential"))
    monkeypatch.setattr(gateway, "core_json", core)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.admin_provided_cookie_upload(
            "media.example", body_request({"content_base64": "x" * 1_400_001}), admin=None))
    assert exc.value.status_code == 413
    core.assert_not_awaited()
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.admin_provided_cookie_upload(
            "media.example", body_request({"content_base64": "x"}), admin=None))
    assert exc.value.status_code == 422
    assert exc.value.detail == "Provided cookie request failed"


@pytest.mark.parametrize("reply", [None, {}, [{"hostname": "a.example", "stored": 1}],
                                   [{"hostname": "https://example.org", "stored": True}],
                                   [{"hostname": "a.example", "stored": True}] * 2])
def test_malformed_provision_list_is_not_reported_as_success(monkeypatch, reply):
    monkeypatch.setattr(gateway, "core_json", AsyncMock(return_value=reply))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.admin_provided_cookies(admin=None))
    assert exc.value.status_code == 502


def test_wrong_site_mutation_readback_fails_closed(monkeypatch):
    monkeypatch.setattr(gateway, "core_json", AsyncMock(return_value={
        "hostname": "other.example", "stored": True}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(gateway.admin_provided_cookie_upload(
            "media.example", body_request({"content_base64": "x"}), admin=None))
    assert exc.value.status_code == 502


def test_routes_require_admin_and_have_no_regular_user_equivalent():
    routes = [route for route in gateway.APP.routes if isinstance(route, APIRoute)]
    for method, suffix in (("GET", ""), ("PUT", "/{hostname}"), ("DELETE", "/{hostname}")):
        selected = [route for route in routes
                    if route.path == "/admin/api/provided-cookies" + suffix and method in route.methods]
        assert len(selected) == 1
        assert any(dep.call is require_admin for dep in selected[0].dependant.dependencies)
    assert not any(route.path.startswith("/user/api/provided-cookies") for route in routes)
