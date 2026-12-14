"""Signed gateway configuration contract. No external service call or billing."""
from __future__ import annotations

from fastapi import HTTPException, Request
from nextcloud_exapp.bounded_json import read_bounded_json

NO_STORE = {"Cache-Control": "no-store"}
ACTIONS = frozenset({"status", "store", "disconnect"})


async def verification_payload(request: Request, action: str) -> dict:
    if action not in ACTIONS:
        raise HTTPException(404, "Verification configuration unavailable", headers=NO_STORE)
    body = await read_bounded_json(request, "verification configuration", headers=NO_STORE)
    if action == "store":
        value = body.get("api_key")
        valid = (set(body) == {"api_key"} and type(value) is str
                 and 8 <= len(value) <= 256 and all(33 <= ord(c) <= 126 for c in value))
    else:
        valid = not body
    if not valid:
        raise HTTPException(422, "Invalid verification configuration request", headers=NO_STORE)
    return body


def verification_response(reply) -> dict:
    if isinstance(reply, dict) and type(reply.get("configured")) is bool:
        # Never pass an upstream diagnostic, owner, shared configuration or key.
        return {"configured": reply["configured"]}
    raise HTTPException(502, "Invalid verification configuration response", headers=NO_STORE)
