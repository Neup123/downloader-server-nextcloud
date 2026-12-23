"""Signed owner derivation, bounded human response and secret-free errors."""
import asyncio
import base64
import json
from unittest import TestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import HTTPException
from starlette.requests import Request

from nextcloud_exapp.main import APP, user_pyload_manual
from nextcloud_exapp.user import UserContext, require_user

JOB = str(uuid4())
TOKEN = "a" * 32
IMAGE = base64.b64encode(b"\x89PNG\r\n\x1a\nfixture").decode()
VIEW = {"verification_id": TOKEN, "image_mime": "image/png",
        "image_base64": IMAGE, "seconds_remaining": 60}


def request(body):
    async def receive():
        return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
    return Request({"type": "http", "headers": []}, receive)


class ManualGatewayTests(TestCase):
    def test_interactive_task_and_answer_use_signed_session_owner(self):
        interactive = {"verification_id": TOKEN, "kind": "interactive", "seconds_remaining": 60,
                       "prompt": "Choose the second label.", "choices": ["First", "Second"]}
        for action, body, reply in (
            ("task", {"job_id": JOB}, interactive),
            ("answer", {"job_id": JOB, "verification_id": TOKEN, "answer": "2"}, {"accepted": True}),
        ):
            async def owned_request(method, path, *, payload):
                if payload["owner_id"] != "alice":
                    raise HTTPException(404, "private-fixture-marker")
                return reply

            core = AsyncMock(side_effect=owned_request)
            with patch("nextcloud_exapp.main.core_json", core):
                with self.assertRaises(HTTPException) as exc:
                    asyncio.run(user_pyload_manual(action, request(body), UserContext("bob", None)))
                self.assertEqual(exc.exception.status_code, 404)
                self.assertNotIn("private-fixture-marker", str(exc.exception.detail))
                core.assert_awaited_once_with("POST", "pyload/manual/" + action, payload={**body, "owner_id": "bob"})
                response = asyncio.run(user_pyload_manual(action, request(body), UserContext("alice", None)))
                self.assertEqual(json.loads(response.body), reply)
                self.assertEqual(response.headers["cache-control"], "no-store")
        for invalid in ({**interactive, "url": "https://example.test/"},
                        {**interactive, "choices": ["Same", "Same"]},
                        {**interactive, "prompt": "control\ncharacter"}):
            with patch("nextcloud_exapp.main.core_json", AsyncMock(return_value=invalid)):
                with self.assertRaises(HTTPException) as exc:
                    asyncio.run(user_pyload_manual("task", request({"job_id": JOB}), UserContext("alice", None)))
                self.assertEqual(exc.exception.status_code, 502)

    def test_signed_owner_and_response_allowlist(self):
        route = next(r for r in APP.routes if getattr(r, "path", "") == "/user/api/pyload/manual/{action}")
        self.assertIn(require_user, [d.call for d in route.dependant.dependencies])
        for action, body, reply in (
            ("task", {"job_id": JOB}, VIEW),
            ("answer", {"job_id": JOB, "verification_id": TOKEN, "answer": "human"}, {"accepted": True}),
        ):
            core = AsyncMock(return_value={**reply, "task_id": 7, "private": "marker"})
            with patch("nextcloud_exapp.main.core_json", core):
                response = asyncio.run(user_pyload_manual(action, request(body), UserContext("alice", None)))
            self.assertEqual(json.loads(response.body), reply)
            self.assertEqual(response.headers["cache-control"], "no-store")
            core.assert_awaited_once_with("POST", "pyload/manual/" + action, payload={**body, "owner_id": "alice"})

    def test_waiting_summary_uses_signed_owner_and_filters_private_fields(self):
        row = {"job_id": JOB, "seconds_remaining": 60}
        for upstream, expected in (([], []), ([{**row, "task_id": 41, "verification_id": TOKEN,
                                                "image_base64": IMAGE}], [row])):
            core = AsyncMock(return_value=upstream)
            with patch("nextcloud_exapp.main.core_json", core):
                response = asyncio.run(user_pyload_manual("waiting", request({}), UserContext("alice", None)))
            self.assertEqual(json.loads(response.body), expected)
            self.assertEqual(response.headers["cache-control"], "no-store")
            core.assert_awaited_once_with("POST", "pyload/manual/waiting", payload={"owner_id": "alice"})
        for invalid in ({}, [row, row], [{**row, "seconds_remaining": True}],
                        [{**row, "seconds_remaining": 0}], [{**row, "job_id": "../other"}]):
            with patch("nextcloud_exapp.main.core_json", AsyncMock(return_value=invalid)):
                with self.assertRaises(HTTPException) as exc:
                    asyncio.run(user_pyload_manual("waiting", request({}), UserContext("alice", None)))
            self.assertEqual(exc.exception.status_code, 502)
            self.assertEqual(exc.exception.headers["Cache-Control"], "no-store")

    def test_input_rejection_never_contacts_core(self):
        core = AsyncMock()
        cases = [
            ("waiting", {"owner_id": "bob"}, 422),
            ("waiting", {"job_id": JOB}, 422),
            ("task", {"job_id": JOB, "owner_id": "bob"}, 422),
            ("task", {"job_id": JOB, "task_id": 7}, 422),
            ("task", {"job_id": "../other"}, 422),
            ("answer", {"job_id": JOB, "verification_id": TOKEN, "answer": " "}, 422),
            ("answer", {"job_id": JOB, "verification_id": TOKEN, "answer": "x"*5000}, 413),
            ("unknown", {}, 404),
        ]
        with patch("nextcloud_exapp.main.core_json", core):
            for action, body, status in cases:
                with self.assertRaises(HTTPException) as exc:
                    asyncio.run(user_pyload_manual(action, request(body), UserContext("alice", None)))
                self.assertEqual(exc.exception.status_code, status)
                self.assertEqual(exc.exception.headers["Cache-Control"], "no-store")
        core.assert_not_awaited()

    def test_unavailable_or_invalid_upstream_is_sanitized(self):
        for result, status in [(HTTPException(404, "private-marker"), 404),
                               (HTTPException(401, "private-marker"), 502),
                               ({**VIEW, "image_mime": "text/html"}, 502),
                               ({**VIEW, "image_base64": "AAAA"}, 502),
                               ({**VIEW, "seconds_remaining": True}, 502)]:
            core = AsyncMock(side_effect=result) if isinstance(result, Exception) else AsyncMock(return_value=result)
            with patch("nextcloud_exapp.main.core_json", core), self.assertRaises(HTTPException) as exc:
                asyncio.run(user_pyload_manual("task", request({"job_id": JOB}), UserContext("alice", None)))
            self.assertEqual(exc.exception.status_code, status)
            self.assertNotIn("private-marker", str(exc.exception.detail))
