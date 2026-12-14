"""Bounded signed-owner manual image challenge contract, no provider API."""
from __future__ import annotations

import base64
import binascii
import json
import re

from fastapi import HTTPException, Request

NO_STORE = {"Cache-Control": "no-store"}
JOB = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
TOKEN = re.compile(r"[0-9a-f]{32}")


async def manual_payload(request: Request, action: str) -> dict:
    if action not in {"waiting", "task", "answer"}:
        raise HTTPException(404, "Manual challenge unavailable", headers=NO_STORE)
    try:
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > 4096:
                raise HTTPException(413, "Manual challenge request too large", headers=NO_STORE)
            raw.extend(part)
        body = json.loads(raw)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Invalid manual challenge request", headers=NO_STORE) from None
    expected = set() if action == "waiting" else ({"job_id"} if action == "task" else {"job_id", "verification_id", "answer"})
    valid = isinstance(body, dict) and set(body) == expected
    if valid and action != "waiting":
        valid = type(body["job_id"]) is str and JOB.fullmatch(body["job_id"])
    if valid and action == "answer":
        valid = (type(body["verification_id"]) is str and TOKEN.fullmatch(body["verification_id"])
                 and type(body["answer"]) is str and 1 <= len(body["answer"]) <= 128
                 and bool(body["answer"].strip()) and body["answer"].isprintable())
    if not valid:
        raise HTTPException(422, "Invalid manual challenge request", headers=NO_STORE)
    return body


def manual_response(action: str, reply) -> dict | list[dict]:
    if action == "waiting" and isinstance(reply, list) and len(reply) <= 100:
        rows, seen = [], set()
        for row in reply:
            if not isinstance(row, dict):
                break
            job, seconds = row.get("job_id"), row.get("seconds_remaining")
            if (type(job) is not str or not JOB.fullmatch(job) or job in seen
                    or type(seconds) is not int or not 1 <= seconds <= 3600):
                break
            seen.add(job)
            rows.append({"job_id": job, "seconds_remaining": seconds})
        else:
            return rows
    if isinstance(reply, dict):
        if action == "answer" and reply.get("accepted") is True:
            return {"accepted": True}
        if action == "task":
            token, mime, content, seconds = (reply.get(key) for key in
                                              ("verification_id", "image_mime", "image_base64", "seconds_remaining"))
            if (type(token) is str and TOKEN.fullmatch(token)
                    and mime in ("image/png", "image/jpeg")
                    and type(content) is str and 1 <= len(content) <= 131072
                    and type(seconds) is int and 1 <= seconds <= 3600):
                try:
                    image = base64.b64decode(content, validate=True)
                    magic = b"\x89PNG\r\n\x1a\n" if mime == "image/png" else b"\xff\xd8\xff"
                    if image.startswith(magic) and len(image) <= 96 * 1024:
                        return {"verification_id": token, "image_mime": mime,
                                "image_base64": content, "seconds_remaining": seconds}
                except (ValueError, binascii.Error):
                    pass
    raise HTTPException(502, "Invalid manual challenge response", headers=NO_STORE)
