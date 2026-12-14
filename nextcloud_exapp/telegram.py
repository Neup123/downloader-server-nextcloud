"""Signed gateway connection contract; Core owns the account state and secrets."""
from __future__ import annotations

import json
import re
from fastapi import HTTPException, Request

ACTIONS = frozenset({"status", "start", "complete", "cancel", "disconnect", "eligibility"})
MAX_BODY = 4096


async def telegram_payload(request: Request, action: str) -> dict:
    if action not in ACTIONS:
        raise HTTPException(404, detail="Unknown Telegram connection action")
    try:
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > MAX_BODY:
                raise HTTPException(413, detail="Telegram connection request too large")
            raw.extend(part)
        body = json.loads(raw)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, detail="Invalid Telegram connection request") from None
    if not isinstance(body, dict):
        raise HTTPException(422, detail="Invalid Telegram connection request")
    valid = False
    if action in {"status", "cancel", "disconnect"}:
        valid = not body
    elif action == "eligibility" and set(body) == {"url"}:
        valid = type(body["url"]) is str and 8 <= len(body["url"]) <= 4096
    elif action == "start" and set(body) == {"api_id", "api_hash", "phone"}:
        valid = (
            type(body["api_id"]) is int and 1 <= body["api_id"] <= 2**31 - 1
            and type(body["api_hash"]) is str and re.fullmatch(r"[a-fA-F0-9]{32}", body["api_hash"])
            and type(body["phone"]) is str and re.fullmatch(r"\+[1-9][0-9]{6,14}", body["phone"])
        )
    elif action == "complete":
        if set(body) == {"code"}:
            valid = type(body["code"]) is str and re.fullmatch(r"[0-9]{4,10}", body["code"])
        elif set(body) == {"password"}:
            valid = type(body["password"]) is str and 1 <= len(body["password"]) <= 256
    if not valid:
        raise HTTPException(422, detail="Invalid Telegram connection request")
    return body


def telegram_response(action: str, reply) -> dict:
    if isinstance(reply, dict):
        if action == "status":
            configured, pending = reply.get("configured"), reply.get("pending")
            if ("pending" in reply and type(configured) is bool
                    and pending in (None, "code_required", "password_required")):
                return {"configured": configured, "pending": pending}
        elif action == "eligibility" and type(reply.get("required")) is bool:
            return {"required": reply["required"]}
        elif action in {"start", "complete"}:
            phase = reply.get("phase")
            if phase in (("code_required",) if action == "start" else ("password_required", "connected")):
                return {"phase": phase}
        elif action == "cancel" and reply.get("cancelled") is True:
            return {"cancelled": True}
        elif action == "disconnect":
            removed, remote = reply.get("removed"), reply.get("remote_revoked")
            if ("remote_revoked" in reply and type(removed) is bool
                    and (type(remote) is bool if removed else remote is None)):
                return {"removed": removed, "remote_revoked": remote}
    raise HTTPException(502, detail="Invalid Telegram connection response")
