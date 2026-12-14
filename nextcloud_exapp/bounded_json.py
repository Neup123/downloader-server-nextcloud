"""Bounded JSON for signed credential and manual-verification requests."""
from __future__ import annotations

import json

from fastapi import HTTPException, Request

MAX_BODY = 4096


async def read_bounded_json(request: Request, label: str, *, headers=None) -> dict:
    try:
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > MAX_BODY:
                raise HTTPException(413, f"{label} request too large", headers=headers)
            raw.extend(part)
        body = json.loads(raw)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, f"Invalid {label} request", headers=headers) from None
    if not isinstance(body, dict):
        raise HTTPException(422, f"Invalid {label} request", headers=headers)
    return body
