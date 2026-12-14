"""Signed own/admin scope, bounded secret configuration, response allowlist."""
import asyncio
import json
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from starlette.requests import Request

from nextcloud_exapp.main import APP, user_verification_connection, admin_verification_connection
from nextcloud_exapp.user import UserContext, require_user, require_admin

KEY = "fixture-only-verification"


def request(body):
    async def receive():
        return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
    return Request({"type": "http", "headers": []}, receive)


class OptionalVerificationGatewayTests(TestCase):
    def test_signed_scope_and_allowlisted_response(self):
        for scope, dependency, handler, owner in (
                ("user", require_user, user_verification_connection, "alice"),
                ("admin", require_admin, admin_verification_connection, None)):
            route = next(r for r in APP.routes if getattr(r, "path", "") ==
                         f"/{scope}/api/verification/connection/{{action}}")
            self.assertIn(dependency, [d.call for d in route.dependant.dependencies])
            for action, body, configured in (
                    ("status", {}, False), ("store", {"api_key": KEY}, True), ("disconnect", {}, False)):
                core = AsyncMock(return_value={"configured": configured, "api_key": KEY, "owner_id": "private"})
                with patch("nextcloud_exapp.main.core_json", core):
                    response = asyncio.run(handler(action, request(body), UserContext("alice", None)))
                self.assertEqual(json.loads(response.body), {"configured": configured})
                self.assertEqual(response.headers["cache-control"], "no-store")
                core.assert_awaited_once_with("POST", "verification/connection/" + action,
                                              payload={**body, "owner_id": owner})

    def test_invalid_input_never_reaches_core(self):
        core = AsyncMock()
        cases = [("status", {"owner_id": None}, 422),
                 ("store", {"api_key": KEY, "owner_id": "bob"}, 422),
                 ("store", {"api_key": KEY, "url": "https://example.test"}, 422),
                 ("store", {"api_key": "fixture secret"}, 422),
                 ("store", {"api_key": "x"*5000}, 413),
                 ("store", {"api_key": True}, 422), ("disconnect", [], 422),
                 ("unknown", {}, 404)]
        with patch("nextcloud_exapp.main.core_json", core):
            for handler in (user_verification_connection, admin_verification_connection):
                for action, body, status in cases:
                    with self.assertRaises(HTTPException) as exc:
                        asyncio.run(handler(action, request(body), UserContext("alice", None)))
                    self.assertEqual(exc.exception.status_code, status)
                    self.assertEqual(exc.exception.headers["Cache-Control"], "no-store")
                    self.assertNotIn(KEY, str(exc.exception.detail))
        core.assert_not_awaited()

    def test_bad_upstream_fails_closed_and_sanitized(self):
        for result, status in ((HTTPException(404, KEY), 404), (HTTPException(401, KEY), 502),
                               (HTTPException(422, KEY), 422), ({"configured": 1, "api_key": KEY}, 502),
                               ({"api_key": KEY}, 502), ([], 502)):
            core = AsyncMock(side_effect=result) if isinstance(result, Exception) else AsyncMock(return_value=result)
            with patch("nextcloud_exapp.main.core_json", core), self.assertRaises(HTTPException) as exc:
                asyncio.run(user_verification_connection("store", request({"api_key": KEY}), UserContext("alice", None)))
            self.assertEqual(exc.exception.status_code, status)
            self.assertEqual(exc.exception.headers["Cache-Control"], "no-store")
            self.assertNotIn(KEY, str(exc.exception.detail))
