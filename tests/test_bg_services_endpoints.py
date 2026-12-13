"""Admin-only, fail-closed gateway for Core-owned background services."""
import asyncio
import json

import pytest
from fastapi import HTTPException, Request
from fastapi.routing import APIRoute
from unittest.mock import AsyncMock

from nextcloud_exapp import main as gateway
from nextcloud_exapp import user as identity


def body_request(payload):
    body = json.dumps(payload).encode("utf-8")

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request({"type": "http", "method": "PUT", "path": "/", "headers": []}, receive)


@pytest.mark.parametrize("engine", ("pyload", "cobalt"))
@pytest.mark.parametrize("mode", ("off", "always", "on-demand"))
def test_get_and_put_scope(monkeypatch, engine, mode):
    reply = {"engine": engine, "settings": {"mode": mode, "private": "fixture"},
             "state": "running", "service_error": None, "activation_available": True, "internal": "fixture"}
    forward = AsyncMock(return_value=reply)
    monkeypatch.setattr(gateway, "core_json", forward)
    expected = {"engine": engine, "settings": {"mode": mode},
                "state": "running", "service_error": None, "activation_available": True}
    assert asyncio.run(gateway.admin_get_service_settings(engine, admin=None)) == expected
    forward.assert_awaited_once_with("GET", f"engines/{engine}/settings")
    forward.reset_mock()
    assert asyncio.run(gateway.admin_put_service_settings(
        engine, body_request({"settings": {"mode": mode}}), admin=None)) == expected
    from unittest.mock import call
    expected_calls = [] if mode == "off" else [call("GET", f"engines/{engine}/settings")]
    expected_calls.append(call("PUT", f"engines/{engine}/settings", payload={"settings": {"mode": mode}}))
    assert forward.await_args_list == expected_calls


@pytest.mark.parametrize("payload", [
    {"settings": {"mode": True}}, {"settings": {"mode": None}},
    {"settings": {"mode": "enabled"}}, {"settings": {"enabled": True}},
    {"settings": {"mode": "off", "extra": "fixture"}},
    {"settings": {"mode": "always"}, "extra": True}, [], None,
])
def test_invalid_body_never_reaches_core(monkeypatch, payload):
    forward = AsyncMock()
    monkeypatch.setattr(gateway, "core_json", forward)
    with pytest.raises(HTTPException) as raised:
        asyncio.run(gateway.admin_put_service_settings(
            "pyload", body_request(payload), admin=None))
    assert raised.value.status_code == 422
    forward.assert_not_awaited()


@pytest.mark.parametrize("reply", [
    None, {"engine": "wrong", "settings": {"mode": "off"}, "state": "stopped"},
    {"engine": "pyload", "settings": {"enabled": True}, "state": "stopped"},
    {"engine": "pyload", "settings": {"mode": True}, "state": "stopped"},
    {"engine": "pyload", "settings": {"mode": "off"}, "state": []},
    {"engine": "pyload", "settings": {"mode": "off"}, "state": "stopped",
     "service_error": {"secret": "fixture"}},
])
def test_malformed_upstream_is_not_a_service_capability(monkeypatch, reply):
    monkeypatch.setattr(gateway, "core_json", AsyncMock(return_value=reply))
    with pytest.raises(HTTPException) as raised:
        asyncio.run(gateway.admin_get_service_settings("pyload", admin=None))
    assert raised.value.status_code == 502


def test_unknown_service_and_error_sanitization(monkeypatch):
    forward = AsyncMock()
    monkeypatch.setattr(gateway, "core_json", forward)
    with pytest.raises(HTTPException) as raised:
        asyncio.run(gateway.admin_get_service_settings("../settings", admin=None))
    assert raised.value.status_code == 404
    forward.assert_not_awaited()
    forward.return_value = {"engine": "pyload", "settings": {"mode": "always"},
                            "state": "stopped", "service_error": "private fixture"}
    reply = asyncio.run(gateway.admin_get_service_settings("pyload", admin=None))
    assert reply["service_error"] == "Background service requires administrator attention"
    forward.side_effect = HTTPException(status_code=409, detail="private fixture")
    with pytest.raises(HTTPException) as raised:
        asyncio.run(gateway.admin_get_service_settings("pyload", admin=None))
    assert raised.value.status_code == 409
    assert raised.value.detail == "Background service request failed"


def test_both_routes_require_admin_and_have_no_user_equivalent():
    routes = [route for route in gateway.APP.routes if isinstance(route, APIRoute)]
    for method in ("GET", "PUT"):
        matching = [route for route in routes
                    if route.path == "/admin/api/engines/{engine}/settings" and method in route.methods]
        assert len(matching) == 1
        assert any(dep.call is identity.require_admin for dep in matching[0].dependant.dependencies)
    assert not any(route.path == "/user/api/engines/{engine}/settings" for route in routes)


def test_non_admin_is_denied_by_signed_identity_dependency(monkeypatch):
    class Users:
        async def get_user(self, user_id):
            return type("User", (), {"groups": ["users"]})()

    class Nextcloud:
        def __init__(self, user):
            self.users = Users()

    monkeypatch.setattr(identity, "AsyncNextcloudApp", Nextcloud)
    request = Request({"type": "http", "username": "ordinary-user",
                       "path": "/", "method": "GET", "headers": []})
    with pytest.raises(HTTPException) as raised:
        asyncio.run(identity.require_admin(request))
    assert raised.value.status_code == 403


@pytest.mark.parametrize("available", [None, False])
def test_unavailable_or_legacy_service_can_turn_off_but_cannot_enable(monkeypatch, available):
    reply = {"engine": "cobalt", "settings": {"mode": "off"}, "state": "stopped", "service_error": None}
    if available is not None:
        reply["activation_available"] = available
    forward = AsyncMock(return_value=reply)
    monkeypatch.setattr(gateway, "core_json", forward)
    assert asyncio.run(gateway.admin_get_service_settings("cobalt", admin=None))["activation_available"] is False
    forward.reset_mock()
    with pytest.raises(HTTPException) as raised:
        asyncio.run(gateway.admin_put_service_settings("cobalt", body_request({"settings": {"mode": "always"}}), admin=None))
    assert raised.value.status_code == 409
    forward.assert_awaited_once_with("GET", "engines/cobalt/settings")
    forward.reset_mock()
    assert asyncio.run(gateway.admin_put_service_settings("cobalt", body_request({"settings": {"mode": "off"}}), admin=None))["activation_available"] is False
    forward.assert_awaited_once_with("PUT", "engines/cobalt/settings", payload={"settings": {"mode": "off"}})
