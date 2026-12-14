"""Signed owner scope and credential response boundaries, no real provider."""
import asyncio
import json
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from starlette.requests import Request

from nextcloud_exapp.main import APP, user_telegram_connection, admin_telegram_connection
from nextcloud_exapp.user import UserContext, require_admin, require_user


def request(body):
    async def receive():
        return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
    return Request({"type": "http", "headers": []}, receive)


class TelegramGatewayTests(TestCase):
    def test_signed_dependencies_and_exact_scope(self):
        for prefix, dependency in (("user", require_user), ("admin", require_admin)):
            route = next(r for r in APP.routes if getattr(r, "path", "") ==
                         f"/{prefix}/api/telegram/connection/{{action}}")
            self.assertIn(dependency, [d.call for d in route.dependant.dependencies])
        core = AsyncMock(return_value={"configured": False, "pending": None,
                                      "session_string": "synthetic-private-marker"})
        with patch("nextcloud_exapp.main.core_json", core):
            user = asyncio.run(user_telegram_connection("status", request({}), UserContext("alice", None)))
            admin = asyncio.run(admin_telegram_connection("status", request({}), UserContext("admin", None)))
        self.assertEqual(user, {"configured": False, "pending": None})
        self.assertEqual(admin, user)
        self.assertEqual([call.kwargs["payload"] for call in core.await_args_list],
                         [{"owner_id": "alice"}, {"owner_id": None}])

    def test_reject_owner_injection_and_invalid_input_before_upstream(self):
        core = AsyncMock()
        cases = [
            ("status", {"owner_id": None}, 422),
            ("eligibility", {"url": "https://t.me/fixture_channel/123", "owner_id": "bob"}, 422),
            ("eligibility", {"url": 42}, 422),
            ("start", {"api_id": 1, "api_hash": "0"*32, "phone": "+10000000000",
                       "owner_id": "bob"}, 422),
            ("start", {"api_id": True, "api_hash": "0"*32, "phone": "+10000000000"}, 422),
            ("complete", {"code": "00000", "password": "dummy"}, 422),
            ("complete", {"password": "x"*5000}, 413),
            ("unknown", {}, 404),
        ]
        with patch("nextcloud_exapp.main.core_json", core):
            for action, body, status in cases:
                with self.subTest(action=action, status=status), self.assertRaises(HTTPException) as exc:
                    asyncio.run(user_telegram_connection(action, request(body), UserContext("alice", None)))
                self.assertEqual(exc.exception.status_code, status)
        core.assert_not_awaited()

    def test_upstream_errors_are_redacted_and_shapes_enforced(self):
        ctx = UserContext("alice", None)
        with patch("nextcloud_exapp.main.core_json", AsyncMock(side_effect=HTTPException(422, "synthetic-private-marker"))):
            with self.assertRaises(HTTPException) as exc:
                asyncio.run(user_telegram_connection("complete", request({"code": "00000"}), ctx))
            self.assertEqual(exc.exception.status_code, 422)
            self.assertNotIn("synthetic-private-marker", str(exc.exception.detail))
        for action, reply in (
            ("status", {"configured": 1, "pending": None}),
            ("start", {"phase": "connected"}),
            ("complete", {"phase": "code_required"}),
            ("disconnect", {"removed": False, "remote_revoked": True}),
        ):
            body = {"api_id": 1, "api_hash": "0"*32, "phone": "+10000000000"} if action == "start" else {"code": "00000"} if action == "complete" else {}
            with patch("nextcloud_exapp.main.core_json", AsyncMock(return_value=reply)):
                with self.assertRaises(HTTPException) as exc:
                    asyncio.run(user_telegram_connection(action, request(body), ctx))
                self.assertEqual(exc.exception.status_code, 502)

    def test_valid_challenge_and_disconnect_contract(self):
        ctx = UserContext("alice", None)
        for action, payload, reply in (
            ("eligibility", {"url": "https://t.me/fixture_channel/123"}, {"required": False}),
            ("eligibility", {"url": "https://t.me/c/123456789/123"}, {"required": True}),
            ("start", {"api_id": 1, "api_hash": "0"*32, "phone": "+10000000000"}, {"phase": "code_required"}),
            ("complete", {"code": "00000"}, {"phase": "password_required"}),
            ("complete", {"password": "dummy"}, {"phase": "connected"}),
            ("cancel", {}, {"cancelled": True}),
            ("disconnect", {}, {"removed": True, "remote_revoked": False}),
        ):
            core = AsyncMock(return_value={**reply, "private": "synthetic-marker"})
            with patch("nextcloud_exapp.main.core_json", core):
                result = asyncio.run(user_telegram_connection(action, request(payload), ctx))
            self.assertEqual(result, reply)
            core.assert_awaited_once_with("POST", "telegram/connection/"+action,
                                          payload={**payload, "owner_id": "alice"})

    def test_eligibility_fails_closed_for_old_core_or_malformed_reply(self):
        ctx = UserContext("alice", None)
        payload = {"url": "https://t.me/fixture_channel/123"}
        for error, expected in ((404, 404), (422, 422), (503, 503), (401, 502)):
            with self.subTest(upstream=error):
                core = AsyncMock(side_effect=HTTPException(error, "synthetic-private-marker"))
                with patch("nextcloud_exapp.main.core_json", core):
                    with self.assertRaises(HTTPException) as exc:
                        asyncio.run(user_telegram_connection("eligibility", request(payload), ctx))
                self.assertEqual(exc.exception.status_code, expected)
                self.assertNotIn("synthetic-private-marker", str(exc.exception.detail))
                core.assert_awaited_once_with("POST", "telegram/connection/eligibility",
                                              payload={**payload, "owner_id": "alice"})
        for reply in ({}, {"required": 0}, {"required": "false"}, {"required": None}, []):
            with self.subTest(reply=reply):
                with patch("nextcloud_exapp.main.core_json", AsyncMock(return_value=reply)):
                    with self.assertRaises(HTTPException) as exc:
                        asyncio.run(user_telegram_connection("eligibility", request(payload), ctx))
                self.assertEqual(exc.exception.status_code, 502)
