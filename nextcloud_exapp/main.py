"""Thin Nextcloud AppAPI gateway with separate administrator and user APIs.

The downloader is a separate, independently deployed core service. The
Nextcloud-facing bridge does not run CLI engines, jobs or file transfers.
"""
from __future__ import annotations

import os
import asyncio
import re
import json
import base64
import binascii
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from nc_py_api.ex_app import AppAPIAuthMiddleware, run_app, set_handlers
from nc_py_api.nextcloud import AsyncNextcloudApp

from nextcloud_exapp.user import (
    UserContext, require_user, require_admin, admin_files_connection_status,
    validate_entitlement_patch, entitlement_directory,
    read_user_preferences, write_user_preferences, validate_folder,
    job_submission, own_job, own_job_provenance, scoped_cookie_filename,
    unscoped_cookie_filename, mangadex_chapter_source, mangadex_source_id,
    CHAPTER_CBZ_CAPABILITY, chapter_directory_response, remote_torrent_source, torrent_metadata_digest,
)
from nextcloud_exapp.tracking import JobTracker
from nextcloud_exapp.telegram import telegram_payload, telegram_response
from nextcloud_exapp.pyload_manual import NO_STORE as MANUAL_NO_STORE, manual_payload, manual_response
from nextcloud_exapp.optional_verification import NO_STORE as VERIFICATION_NO_STORE, verification_payload, verification_response
from nextcloud_exapp.search_index import update_index
from nextcloud_exapp.onboarding import reconcile_first_verified
from nextcloud_exapp.proxy import (
    ProxySettings, RESPONSE_HEADERS, is_events_route, safe_upstream_headers,
    upstream_api_url,
)


def config() -> ProxySettings:
    try:
        return ProxySettings.validate(
            os.environ.get("DOWNLOADER_API_URL", ""),
            os.environ.get("DOWNLOADER_API_TOKEN", ""),
            allow_http=os.environ.get("DOWNLOADER_ALLOW_TRUSTED_HTTP") == "true",
        )
    except ValueError as exc:
        # Never log the URL/token contents or echo credentials in API responses.
        raise RuntimeError("Downloader Server ExApp origin configuration is invalid") from exc


async def enabled_handler(enabled: bool, nc: AsyncNextcloudApp) -> str:
    """Retire both raw declarative forms; the native bridge owns access UI."""
    for form_id in ("downloader_user_preferences", "downloader_admin_access"):
        try:
            await nc.ui.settings.unregister_form(form_id)
        except Exception:
            # A form may never have been registered on a fresh install.
            pass
    return ""


@asynccontextmanager
async def lifespan(app: FastAPI):
    config()  # Fail closed before enabling any app-facing routes.
    set_handlers(app, enabled_handler)
    tracker = JobTracker()
    app.state.job_tracker = tracker

    async def fetch_for_notifications(identifier: str) -> dict:
        return await core_json("GET", "jobs/" + identifier)

    async def find_by_submission(owner_id: str, submission_id: str) -> dict | None:
        rows = await core_json("GET", "jobs", params={
            "owner_id": owner_id, "submission_id": submission_id, "limit": 1,
        })
        if not isinstance(rows, list) or len(rows) > 1:
            raise ValueError("Invalid Core idempotency lookup response")
        return rows[0] if rows else None

    task = asyncio.create_task(
        tracker.monitor(fetch_for_notifications, core_find=find_by_submission),
        name="downloader-notifications",
    )
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


APP = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
APP.add_middleware(AppAPIAuthMiddleware)

DIST = Path(__file__).parent / "dist"
if DIST.is_dir():
    APP.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@APP.get("/")
async def dashboard(_admin: UserContext = Depends(require_admin)):
    # Administer service access in Nextcloud, never a standalone Core UI.
    # Core URL and token are installed in AppAPI configuration server-side.
    return RedirectResponse(
        url="/settings/admin/downloader", status_code=303,
        headers={"Cache-Control": "no-store"},
    )


@APP.get("/api-reference")
async def reference(_admin: UserContext = Depends(require_admin)):
    # Legacy HTML API-reference entry must not open a separate raw UI.
    return RedirectResponse(
        url="/settings/admin/downloader", status_code=303,
        headers={"Cache-Control": "no-store"},
    )


@APP.api_route(
    "/api/v1/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"]
)
async def proxy_api(path: str, request: Request,
                    _admin: UserContext = Depends(require_admin)):
    settings = config()
    # Keep the upstream origin fixed, and reject ambiguous decoded paths.
    try:
        url = upstream_api_url(settings.origin, path, request.url.query)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid API path or query") from exc
    headers = safe_upstream_headers(request.headers.get("content-type"), settings.token)
    headers["Accept"] = request.headers.get("accept", "application/json")
    headers["Accept-Encoding"] = "identity"
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(
            connect=10.0, write=60.0, pool=10.0,
            read=None if is_events_route(path) else 60.0,
        ),
        trust_env=False,
        follow_redirects=False,
    )
    # Stream the upload rather than buffering potentially large cookie files.
    outgoing = client.build_request(
        request.method, url, headers=headers, content=request.stream()
    )
    try:
        upstream = await client.send(outgoing, stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(status_code=502, detail="Downloader Server is unavailable") from exc
    if upstream.is_redirect:
        await upstream.aclose()
        await client.aclose()
        raise HTTPException(status_code=502, detail="Unexpected core API redirect")
    reply_headers = {
        name: value for name, value in upstream.headers.items()
        if name.lower() in RESPONSE_HEADERS
    }

    async def body():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(
        body(), status_code=upstream.status_code, headers=reply_headers,
    )




# --- Per-user API. Never forward arbitrary /api/v1 paths to normal users. ---

def scoped_core_path(identifier: str) -> str:
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Fa-f0-9-]{36}", identifier):
        raise HTTPException(status_code=404, detail="Download not found")
    return identifier


PREVIEW_REASON_CODES = frozenset({
    "malformed_link", "unsupported_domain", "item_not_found",
    "not_media", "could_not_check", "cookie_auth_required",
})


async def core_json(method: str, path: str, *, payload: dict | None = None,
                    params: dict[str, str | int] | None = None,
                    preview_reason_code: bool = False):
    settings = config()
    try:
        url = upstream_api_url(settings.origin, path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid core API route") from exc
    try:
        async with httpx.AsyncClient(timeout=45.0, follow_redirects=False, trust_env=False) as client:
            response = await client.request(
                method, url, headers=safe_upstream_headers("application/json", settings.token),
                json=payload, params=params,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Downloader service is unavailable") from exc
    if response.is_redirect:
        raise HTTPException(status_code=502, detail="Unexpected downloader redirect")
    try:
        body = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="Invalid downloader response")
    if response.status_code >= 400:
        if preview_reason_code and isinstance(body, dict):
            reason = body.get("reason_code")
            if isinstance(reason, str) and reason in PREVIEW_REASON_CODES:
                # A typed preview failure has a safe message; never forward the
                # extractor's raw detail in the browser-visible structured error.
                raise HTTPException(
                    status_code=response.status_code,
                    detail={"message": "Media preview check failed", "reason_code": reason},
                )
        # Cookie uploads contain credentials. Never reflect arbitrary upstream
        # validation inputs or diagnostics back to the browser.
        if path == "cookies" or path.startswith("cookies/"):
            raise HTTPException(status_code=response.status_code, detail="Site cookie request failed")
        detail = body.get("detail", "Downloader request failed") if isinstance(body, dict) else "Downloader request failed"
        # Legacy string detail remains unchanged for other endpoints, and for
        # old Core versions with no recognized preview reason code.
        raise HTTPException(status_code=response.status_code, detail=str(detail)[:500])
    return body


@APP.get("/user/")
async def user_page(request: Request):
    # Preserve the AppAPI signed-identity check, while sending permitted and
    # not-entitled users into Nextcloud's own chrome for the correct access UI.
    # An unsigned request still fails authentication (never a public redirect
    # bypass to user API data).
    try:
        await require_user(request)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
    # AppAPI supplies NEXTCLOUD_URL for this installation. An absolute
    # Location is essential: relative redirects get rewritten into the ExApp
    # proxy prefix and never reach Nextcloud's native PHP Library route.
    base_url = os.environ.get("NEXTCLOUD_URL", "").strip().rstrip("/")
    try:
        parsed = urlsplit(base_url)
        valid = (parsed.scheme in ("https", "http") and bool(parsed.hostname)
                 and not parsed.username and not parsed.password
                 and not parsed.query and not parsed.fragment)
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(status_code=503, detail="Nextcloud base URL unavailable")
    return RedirectResponse(
        url=base_url + "/apps/downloader_bridge/library", status_code=303,
        headers={"Cache-Control": "no-store"},
    )


@APP.get("/user/api/me")
async def user_me(context: UserContext = Depends(require_user)):
    return {"user_id": context.user_id, "entitled": True}


@APP.get("/user/api/folders")
async def user_folders(path: str = "", offset: int = 0,
                       context: UserContext = Depends(require_user)):
    """Browse existing folders in the signed Nextcloud user's own Files.

    No arbitrary user ID, local path or Core credential is accepted. This is a
    read-only picker, not a Files-wide listing or folder creation endpoint.
    """
    folder = validate_folder(path)
    if not 0 <= offset <= 10000:
        raise HTTPException(status_code=422, detail="Invalid folder page")
    try:
        nodes = await context.nc.files.listdir("/" + folder if folder else "/")
    except Exception as exc:
        raise HTTPException(
            status_code=409, detail="Cannot browse this folder in your Nextcloud Files"
        ) from exc
    expected_prefix = folder + "/" if folder else ""
    choices: dict[str, dict[str, str]] = {}
    for node in nodes:
        if not getattr(node, "is_dir", False):
            continue
        raw = getattr(node, "user_path", None)
        if not isinstance(raw, str):
            continue
        try:
            child = validate_folder(raw)
        except HTTPException:
            continue
        if not child.startswith(expected_prefix):
            continue
        name = child[len(expected_prefix):]
        if not name or "/" in name:
            continue
        choices[child] = {"name": name, "path": child}
    rows = sorted(choices.values(), key=lambda item: item["name"].casefold())
    page = rows[offset:offset + 100]
    return {
        "path": folder, "folders": page, "offset": offset,
        "has_more": len(rows) > offset + len(page),
    }


@APP.get("/user/api/settings")
async def user_settings(context: UserContext = Depends(require_user)):
    return await read_user_preferences(context)


@APP.put("/user/api/settings")
async def update_user_settings(request: Request, context: UserContext = Depends(require_user)):
    return await write_user_preferences(context, await request.json())


@APP.post("/user/api/media-preview")
async def user_media_preview(request: Request, context: UserContext = Depends(require_user)):
    """Forward a signed, bounded window from Core without changing source order."""
    body = await request.json()
    if (not isinstance(body, dict) or
            not {"url", "max_entries"}.issubset(body) or
            set(body) - {"url", "max_entries", "offset", "engine", "allow_original_fallback", "allow_chapter_listing"}):
        raise HTTPException(status_code=422, detail="Invalid media inspection request")
    url, count = body["url"], body["max_entries"]
    offset = body.get("offset", 0)
    engine = body.get("engine", "yt-dlp")
    allow_original = body.get("allow_original_fallback", False)
    allow_chapters = body.get("allow_chapter_listing", False)
    if type(allow_chapters) is not bool:
        raise HTTPException(status_code=422, detail="Invalid chapter directory capability")
    if type(allow_original) is not bool:
        raise HTTPException(status_code=422, detail="Invalid original preview capability")
    if (not isinstance(engine, str) or engine not in {"yt-dlp", "gallery-dl"}):
        raise HTTPException(status_code=422, detail="Invalid preview extractor")
    if (not isinstance(url, str) or not 8 <= len(url) <= 4096
            or type(count) is not int or not 1 <= count <= 100
            or type(offset) is not int or not 0 <= offset <= 100_000):
        raise HTTPException(status_code=422, detail="Invalid media inspection parameters")
    if allow_chapters and (engine != "gallery-dl" or allow_original or offset > 1000
                           or not mangadex_source_id(url, chapter=False)):
        raise HTTPException(status_code=422, detail="Invalid chapter directory request")
    payload = {"url": url, "max_entries": count}
    if allow_chapters:
        payload["allow_chapter_listing"] = True
    if "offset" in body:
        payload["offset"] = offset
    if "engine" in body:
        payload["engine"] = engine
    if engine == "yt-dlp":
        # The signed identity and existing owner selection are the only
        # credential inputs; neither is accepted from a browser preview body.
        selection = {"url": url, "engine": engine}
        try:
            await attach_owner_cookie(context, selection)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise HTTPException(status_code=exc.status_code, detail="Could not check site cookies") from None
        payload["owner_id"] = context.user_id
        selected = selection.get("overrides", {}).get("cookies_file")
        if selected:
            payload["cookies_file"] = selected
        if allow_original and offset == 0:
            # Core may resolve a selected owner cookie only with its isolated
            # process generation; older Core rejects this additive opt-in.
            # Never downgrade custom formats or an unavailable preference read.
            try:
                prefs = await read_user_preferences(context)
                if (not prefs["engine_settings"].get("yt-dlp")
                        and prefs["default_video_quality"] == "best"):
                    payload["allow_original_fallback"] = True
            except Exception:
                pass
    result = await core_json("POST", "preview", payload=payload, preview_reason_code=True)
    if allow_chapters:
        return chapter_directory_response(result, offset=offset, count=count)
    if isinstance(result, dict) and result.get("kind") == "chapters":
        raise HTTPException(status_code=502, detail="Unexpected chapter directory response")
    if isinstance(result, dict) and result.get("kind") == "original":
        items = result.get("original_item_count")
        if (payload.get("allow_original_fallback") is not True
                or result.get("extractor") != "cobalt" or type(items) is not int
                or not 1 <= items <= 20 or result.get("entries") != []
                or result.get("formats") != [] or result.get("has_more") is not False):
            raise HTTPException(status_code=502, detail="Invalid original attachment preview")
        # Browser needs only the validated count, not the underlying resolver,
        # its metadata or transport details.
        return {"kind": "original", "original_item_count": items}
    # Older Core versions may ignore the additive engine selector and return
    # yt-dlp data. Never pass it off as a gallery listing or enable submission.
    if engine == "gallery-dl" and (
        not isinstance(result, dict) or result.get("extractor") != "gallery-dl"
        or result.get("kind") != "playlist"
    ):
        raise HTTPException(status_code=502, detail="Gallery preview is unavailable on the download server")
    if engine == "gallery-dl":
        # Never trust a provider-supplied marker. The signed gateway only
        # enables the existing chapter toggle on the exact supported route
        # and when the running Core explicitly advertises its job capability.
        result.pop("chapter_cbz", None)
        if mangadex_chapter_source(url):
            try:
                options = await core_json("GET", "engines/gallery-dl/options")
            except HTTPException:
                options = None
            capabilities = options.get("capabilities") if isinstance(options, dict) else None
            if isinstance(capabilities, list) and CHAPTER_CBZ_CAPABILITY in capabilities:
                result["chapter_cbz"] = True
    return result


@APP.post("/user/api/cookie-remedy")
async def user_cookie_remedy(request: Request, context: UserContext = Depends(require_user)):
    """Read-only exact-link remedy; caller cannot select another owner or cookie."""
    try:
        data = await request.json()
        if not isinstance(data, dict) or "url" not in data or set(data) - {"url", "engine"}:
            raise ValueError("Invalid request")
        url = data["url"]
        engine = data.get("engine", "auto")
        if not isinstance(engine, str) or engine not in {"auto", "n-m3u8dl-re", "streamlink", "yt-dlp"}:
            raise ValueError("Invalid engine")
        if not isinstance(url, str) or not 8 <= len(url) <= 4096:
            raise ValueError("Invalid URL")
        parsed = urlsplit(url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or (engine == "n-m3u8dl-re" and not parsed.path.lower().endswith((".m3u8", ".mpd")))):
            raise ValueError("Invalid source")
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid cookie remedy request") from None
    submission = {"engine": engine, "url": url}
    try:
        # Exactly the same automatic selection as the actual submission.
        await attach_owner_cookie(context, submission)
        payload = {"owner_id": context.user_id, "url": url, "engine": engine}
        selected = submission.get("overrides", {}).get("cookies_file")
        if selected:
            payload["cookies_file"] = selected
        result = await core_json("POST", "cookie-remedy", payload=payload)
    except HTTPException as exc:
        # Old Core versions do not have this optional check. Do not infer
        # authentication state from an unavailable or unrecognized response.
        if exc.status_code == 404:
            return {"required": False}
        raise HTTPException(status_code=exc.status_code, detail="Could not check site cookie requirement") from None
    if not isinstance(result, dict) or type(result.get("required")) is not bool:
        raise HTTPException(status_code=502, detail="Could not check site cookie requirement")
    return {"required": result["required"]}


@APP.post("/user/api/direct-metadata")
async def user_direct_metadata(request: Request, context: UserContext = Depends(require_user)):
    """Forward only a signed direct-file URL to Core's bounded HEAD probe."""
    body = await request.json()
    if (not isinstance(body, dict) or set(body) != {"url"} or
            not isinstance(body["url"], str) or not 8 <= len(body["url"]) <= 4096 or
            not body["url"].lower().startswith(("https://", "http://"))):
        raise HTTPException(status_code=422, detail="Invalid direct-file metadata request")
    # Core alone owns URL/DNS policy, the pin and the no-redirect HEAD probe.
    # No user header, cookie or URL query is reflected into error messages.
    return await core_json("POST", "direct-metadata", payload={"url": body["url"]})


@APP.post("/user/api/torrent-manifest")
async def user_torrent_manifest(request: Request, context: UserContext = Depends(require_user)):
    """Forward torrent metadata requests; remote bytes are fetched only by Core."""
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="Invalid torrent manifest request")
    remote = False
    if set(body) == {"url"}:
        value = body["url"]
        remote = remote_torrent_source(value)
        if not isinstance(value, str) or not 8 <= len(value) <= 4096 or not (value.lower().startswith("magnet:?") or remote):
            raise HTTPException(status_code=422, detail="Provide a magnet link or HTTP(S) .torrent URL")
    elif set(body) == {"torrent_base64"}:
        value = body["torrent_base64"]
        if not isinstance(value, str) or not 4 <= len(value) <= 2_800_000:
            raise HTTPException(status_code=422, detail="Invalid .torrent file")
        try:
            decoded = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(status_code=422, detail="Invalid base64 .torrent file") from exc
        if not 20 <= len(decoded) <= 2_000_000:
            raise HTTPException(status_code=422, detail=".torrent file must be between 20 bytes and 2 MB")
    else:
        raise HTTPException(status_code=422, detail="Provide either a magnet link or uploaded .torrent bytes")
    result = await core_json("POST", "torrent/manifest", payload=body)
    if remote and (not isinstance(result, dict) or not torrent_metadata_digest(result.get("torrent_metadata_sha256"))):
        raise HTTPException(status_code=502, detail="Download server did not verify torrent metadata")
    return result


@APP.get("/user/api/engines")
async def user_engines(context: UserContext = Depends(require_user)):
    return await core_json("GET", "engines")


@APP.get("/user/api/provenance")
async def user_file_provenance(file_id: str, context: UserContext = Depends(require_user)):
    if not file_id.isdecimal() or len(file_id) > 32:
        raise HTTPException(status_code=422, detail="Invalid Nextcloud file ID")
    result = await core_json("GET", "provenance",
                             params={"owner_id": context.user_id, "file_id": file_id})
    return own_job_provenance(result, context.user_id)


@APP.post("/user/api/provenance/{file_id}/redownload", status_code=202)
async def user_redownload_source(file_id: str, request: Request,
                                context: UserContext = Depends(require_user)):
    if not file_id.isdecimal() or len(file_id) > 32:
        raise HTTPException(status_code=422, detail="Invalid Nextcloud file ID")
    provenance = own_job_provenance(
        await core_json("GET", "provenance",
                        params={"owner_id": context.user_id, "file_id": file_id}),
        context.user_id,
    )
    try:
        action = await request.json()
    except ValueError:
        action = {}
    if not isinstance(action, dict) or set(action) - {"submission_id"}:
        raise HTTPException(status_code=422, detail="Invalid re-download request")
    request_data = {"url": provenance["source_url"], **action}
    submitted = await job_submission(context, request_data)
    return await _queue_and_track(request, context, submitted)


async def hidden_history_ids(context: UserContext) -> set[str]:
    """A user's hidden history affects display only, never delivery or provenance."""
    try:
        ids = json.loads(await context.nc.preferences_ex.get_value("hidden_history", "[]"))
    except (TypeError, ValueError):
        return set()
    if not isinstance(ids, list):
        return set()
    return {value for value in ids if isinstance(value, str) and len(value) <= 100}


@APP.post("/user/api/jobs/{job_id}/hide")
async def hide_user_job(job_id: str, context: UserContext = Depends(require_user)):
    identifier = scoped_core_path(job_id)
    own_job(await core_json("GET", "jobs/" + identifier), context.user_id)
    hidden = await hidden_history_ids(context)
    hidden.add(identifier)
    if len(hidden) > 2000:
        raise HTTPException(status_code=422, detail="History limit reached")
    await context.nc.preferences_ex.set_value("hidden_history", json.dumps(sorted(hidden)))
    return {"hidden": True}


@APP.get("/user/api/jobs")
async def user_jobs(limit: int = 50, status: str | None = None,
                    offset: int = 0, q: str = "", state: str = "all",
                    context: UserContext = Depends(require_user)):
    if not 1 <= limit <= 200 or not 0 <= offset <= 10000:
        raise HTTPException(status_code=422, detail="Invalid downloads page")
    if state not in {"all", "active", "delivered", "failed"} or len(q) > 128:
        raise HTTPException(status_code=422, detail="Invalid Library filter")
    params = {"owner_id": context.user_id, "limit": limit, "offset": offset,
              "state": state, "q": q}
    if status:
        params["status"] = status
    rows = await core_json("GET", "jobs", params=params)
    if not isinstance(rows, list):
        raise HTTPException(status_code=502, detail="Invalid download list")
    hidden = await hidden_history_ids(context)
    owned = [own_job(row, context.user_id) for row in rows if row.get('id') not in hidden]
    # Reconcile legacy/paginated history; the durable tracker also marks
    # first completion without requiring a history GET or an open browser.
    try:
        await reconcile_first_verified(context.nc, context.user_id, owned)
    except Exception:
        pass  # Onboarding preferences cannot prevent history retrieval.
    try:
        await update_index(context.nc, context.user_id, owned)
    except Exception:
        # Search indexing must never block jobs or their delivery.
        pass
    return owned


async def _visible_owner_jobs(context: UserContext, state: str) -> list[dict]:
    """Retrieve a bounded snapshot of own jobs; no cross-user bulk operations."""
    owned: list[dict] = []
    for offset in range(0, 2000, 200):
        rows = await core_json("GET", "jobs", params={
            "owner_id": context.user_id, "limit": 200, "offset": offset,
            "state": state,
        })
        if not isinstance(rows, list):
            raise HTTPException(status_code=502, detail="Invalid download history")
        owned.extend(own_job(job, context.user_id) for job in rows)
        if len(rows) < 200:
            break
    else:
        raise HTTPException(status_code=422, detail="Too many downloads to update together")
    hidden = await hidden_history_ids(context)
    return [job for job in owned if job["id"] not in hidden]


@APP.get("/user/api/library")
async def user_library(limit: int = 50, offset: int = 0, q: str = "",
                       state: str = "all",
                       context: UserContext = Depends(require_user)):
    """Cursored own-job Library for native Nextcloud page.

    The cursor counts underlying owned jobs rather than visible/hidden jobs,
    ensuring a page full of hidden records never conceals later results.
    """
    if not 1 <= limit <= 200 or not 0 <= offset <= 10000 or len(q) > 128:
        raise HTTPException(status_code=422, detail="Invalid Library page")
    if state not in {"all", "active", "delivered", "failed"}:
        raise HTTPException(status_code=422, detail="Invalid status filter")
    params = {"owner_id": context.user_id, "limit": limit, "offset": offset,
              "q": q, "state": state}
    rows = await core_json("GET", "jobs", params=params)
    if not isinstance(rows, list):
        raise HTTPException(status_code=502, detail="Invalid downloads list")
    hidden = await hidden_history_ids(context)
    owned = [own_job(job, context.user_id) for job in rows if job.get("id") not in hidden]
    return {"jobs": owned, "next_offset": offset + len(rows) if len(rows) == limit else None}


@APP.post("/user/api/jobs/retry-failed")
async def retry_owner_failed(request: Request, context: UserContext = Depends(require_user)):
    failed = await _visible_owner_jobs(context, "failed")
    results = []
    for job in failed:
        if job.get("status") != "failed":
            continue  # Cancellation is intentional, never an automatic retry.
        identifier = scoped_core_path(job["id"])
        # Current owner/status is rechecked to prevent stale bulk retries.
        current = own_job(await core_json("GET", "jobs/" + identifier), context.user_id)
        if current.get("status") != "failed":
            continue
        # A history change made while this request is processing must win.
        if identifier in await hidden_history_ids(context):
            continue
        response = await core_json("POST", "jobs/" + identifier + "/retry")
        own_job(response, context.user_id)
        request.app.state.job_tracker.reset(identifier)
        results.append(identifier)
    return {"retried": len(results)}


@APP.post("/user/api/jobs/clear-history")
async def clear_owner_history(request: Request, context: UserContext = Depends(require_user)):
    data = await request.json()
    if not isinstance(data, dict) or data.get("confirm") is not True:
        raise HTTPException(status_code=422, detail="Confirm clearing history explicitly")
    completed = await _visible_owner_jobs(context, "delivered")
    failures = await _visible_owner_jobs(context, "failed")
    hidden = await hidden_history_ids(context)
    hidden.update(job["id"] for job in completed + failures)
    if len(hidden) > 2000:
        raise HTTPException(status_code=422, detail="Too many history entries to clear")
    await context.nc.preferences_ex.set_value("hidden_history", json.dumps(sorted(hidden)))
    return {"hidden": len(completed) + len(failures), "files_retained": True}


async def attach_owner_cookie(context: UserContext, payload: dict) -> None:
    """Select matching owner cookie ahead of any service-wide credentials.

    This does not expose a cookie value or another owner's filename. Explicit
    per-download cookies take priority over the automatic host match.
    """
    engine = payload.get("engine")
    if engine not in {"yt-dlp", "you-get", "gallery-dl", "auto", "n-m3u8dl-re", "bbdown", "streamlink"}:
        return
    overrides = payload.setdefault("overrides", {})
    if overrides.get("cookies_file") or "gallery_item_ids" in overrides:
        return
    cookie_capabilities = {
        "n-m3u8dl-re": "origin-scoped-cookies-v1",
        "streamlink": "domain-scoped-cookie-file-v1",
    }
    if engine in cookie_capabilities:
        # Older Core versions reject cookie overrides. Only send one when the
        # running server explicitly advertises its scoped transport contract.
        try:
            options = await core_json("GET", f"engines/{engine}/options")
        except HTTPException as exc:
            if exc.status_code == 404:
                return
            raise
        capabilities = options.get("capabilities") if isinstance(options, dict) else None
        if not isinstance(capabilities, list) or cookie_capabilities[engine] not in capabilities:
            return
    source = payload.get("url")
    if not isinstance(source, str):
        return
    try:
        host = (urlsplit(source).hostname or "").lower().rstrip(".")
    except ValueError:
        return
    if not host:
        return
    files = await core_json("GET", "cookies")
    choices = []
    for entry in files if isinstance(files, list) else []:
        if not isinstance(entry, dict):
            continue
        filename = entry.get("filename")
        if not isinstance(filename, str):
            continue
        visible = unscoped_cookie_filename(context.user_id, filename)
        if visible is None or not visible.endswith(".txt"):
            continue
        domain = visible[:-4].lower()
        if host == domain or host.endswith("." + domain):
            choices.append((len(domain), filename))
    if choices:
        overrides["cookies_file"] = max(choices)[1]


async def _queue_and_track(request: Request, context: UserContext, payload: dict) -> dict:
    """Prepare local intent before Core; always return accepted job after Core commit."""
    from uuid import uuid4
    # Older clients may omit an ID; assign one for crash recovery. Modern
    # clients must reuse their own UUID across transport retries.
    request_id = payload.setdefault("submission_id", str(uuid4()))
    tracker = request.app.state.job_tracker
    try:
        tracker.begin_submission(request_id, context.user_id)
    except Exception as error:
        tracker._record_failure("intent", error)
        raise HTTPException(
            status_code=503,
            detail="Downloads are temporarily unavailable. No new download was started; retry.",
        ) from error
    # If this call raises, Core may already have committed; the durable intent
    # remains for background reconciliation and the same key can be retried.
    job = await core_json("POST", "jobs", payload=payload)
    own_job(job, context.user_id)
    try:
        tracker.add(job["id"], context.user_id)
        tracker.finish_submission(request_id, context.user_id)
        tracker._record_success("intent")
    except Exception as error:
        # The Core job has already been accepted. Returning 5xx here would
        # induce a duplicate; the durable intent and monitor will repair it.
        tracker._record_failure("intent", error)
    try:
        await update_index(context.nc, context.user_id, [job])
    except Exception:
        # The tracker remains durable and retries indexing, independent
        # of the download submission acknowledgement.
        pass
    return job


@APP.post("/user/api/jobs", status_code=202)
async def user_submit(request: Request, context: UserContext = Depends(require_user)):
    data = await request.json()
    request_body = await job_submission(context, data)
    await attach_owner_cookie(context, request_body)
    return await _queue_and_track(request, context, request_body)


@APP.get("/user/api/jobs/{job_id}")
async def user_get_job(job_id: str, context: UserContext = Depends(require_user)):
    job = await core_json("GET", "jobs/" + scoped_core_path(job_id))
    return own_job(job, context.user_id)


@APP.post("/user/api/jobs/{job_id}/{action}", status_code=202)
async def user_job_action(job_id: str, action: str, request: Request,
                          context: UserContext = Depends(require_user)):
    if action not in {"cancel", "retry", "redeliver", "pause", "resume", "stop"}:
        raise HTTPException(status_code=404, detail="Unknown action")
    identifier = scoped_core_path(job_id)
    current = own_job(await core_json("GET", "jobs/" + identifier), context.user_id)
    if action == "stop" and (current.get("engine") != "streamlink"
            or not (current.get("can_stop") is True or current.get("stop_requested") is True)):
        raise HTTPException(status_code=409, detail="This recording cannot be stopped")
    response = await core_json("POST", "jobs/" + identifier + "/" + action)
    own_job(response, context.user_id)
    if action in ("retry", "redeliver"):
        request.app.state.job_tracker.reset(identifier)
    return response


@APP.get("/user/api/cookies")
async def user_cookies(context: UserContext = Depends(require_user)):
    files = await core_json("GET", "cookies")
    if not isinstance(files, list):
        raise HTTPException(status_code=502, detail="Invalid site cookie response")
    rows = []
    for cookie in files:
        if not isinstance(cookie, dict):
            continue
        visible = unscoped_cookie_filename(context.user_id, str(cookie.get("filename", "")))
        size = cookie.get("size_bytes")
        if visible is None or type(size) is not int or size < 0:
            continue
        row = {"filename": visible, "size_bytes": size}
        # Older Core versions omit evidence; unknown status is never "valid".
        # Do not proxy arbitrary Core fields into a regular user's vault.
        status = cookie.get("authentication_status")
        if status in ("expired_or_invalid", "valid"):
            row["authentication_status"] = status
        rows.append(row)
    return rows


@APP.post("/user/api/cookies/{filename}/test")
async def user_cookie_test(filename: str, request: Request,
                           context: UserContext = Depends(require_user)):
    """Test only the signed caller's selected site; return no source diagnostics."""
    name = scoped_cookie_filename(context.user_id, filename)
    try:
        data = await request.json()
        if not isinstance(data, dict) or set(data) != {"url"}:
            raise ValueError("Invalid request")
        url = data["url"]
        if not isinstance(url, str) or not 8 <= len(url) <= 4096:
            raise ValueError("Invalid URL")
        parsed = urlsplit(url)
        domain = filename[:-4].lower() if filename.endswith(".txt") else ""
        host = (parsed.hostname or "").rstrip(".").lower()
        if (parsed.scheme != "https" or not domain or not host
                or parsed.username is not None or parsed.password is not None
                or not (host == domain or host.endswith("." + domain))):
            raise ValueError("Invalid source")
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid site cookie test request") from None
    try:
        reply = await core_json("POST", "cookies/" + name + "/test",
                                payload={"owner_id": context.user_id, "url": url})
    except HTTPException as exc:
        raise HTTPException(status_code=exc.status_code, detail="Site cookie test failed") from None
    if not isinstance(reply, dict) or reply.get("result") not in ("valid", "expired_or_invalid", "inconclusive"):
        raise HTTPException(status_code=502, detail="Invalid site cookie test response")
    return {"result": reply["result"]}


@APP.put("/user/api/cookies/{filename}")
async def user_cookie_upload(filename: str, request: Request,
                             context: UserContext = Depends(require_user)):
    name = scoped_cookie_filename(context.user_id, filename)
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid cookie file content") from None
    if (not isinstance(data, dict) or set(data) != {"content_base64"}
            or type(data["content_base64"]) is not str or not data["content_base64"]):
        raise HTTPException(status_code=422, detail="Invalid cookie file content")
    if len(data["content_base64"]) > 1_400_000:
        raise HTTPException(status_code=413, detail="Cookie file is too large")
    response = await core_json("PUT", "cookies/" + name, payload={"content_base64": data["content_base64"]})
    if (not isinstance(response, dict) or response.get("filename") != name
            or response.get("stored") is not True or type(response.get("size_bytes")) is not int
            or not 0 <= response["size_bytes"] <= 1_000_000):
        raise HTTPException(status_code=502, detail="Invalid site cookie response")
    return {"filename": filename, "stored": True, "size_bytes": response["size_bytes"]}


@APP.delete("/user/api/cookies/{filename}")
async def user_cookie_delete(filename: str, context: UserContext = Depends(require_user)):
    name = scoped_cookie_filename(context.user_id, filename)
    response = await core_json("DELETE", "cookies/" + name)
    if (not isinstance(response, dict) or response.get("filename") != name
            or response.get("deleted") is not True):
        raise HTTPException(status_code=502, detail="Invalid site cookie response")
    return {"filename": filename, "deleted": True}


# Administrator provisioning uses the existing Core vault writer. The gateway
# validates route safety and response shape; Core owns full DNS/export policy.
def _provided_cookie_segment(value: str) -> str:
    if type(value) is not str or not value or len(value) > 253 or value != value.strip():
        raise HTTPException(status_code=422, detail="Provide an exact site hostname")
    try:
        host = value.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise HTTPException(status_code=422, detail="Provide an exact site hostname") from None
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", host):
        raise HTTPException(status_code=422, detail="Provide an exact site hostname")
    return host


async def _provided_cookie_request(method: str, host: str | None = None, payload: dict | None = None):
    path = "provided-cookies" + ("/" + host if host is not None else "")
    try:
        return await core_json(method, path, **({"payload": payload} if payload is not None else {}))
    except HTTPException as exc:
        # The supplied export is a credential. Never echo a Core error/body.
        raise HTTPException(status_code=exc.status_code,
                            detail="Provided cookie request failed") from None


def _provided_cookie_view(reply, field: str, expected: str | None = None):
    if not isinstance(reply, dict) or reply.get(field) is not True:
        raise HTTPException(status_code=502, detail="Invalid provided cookie response")
    host = reply.get("hostname")
    try:
        canonical = _provided_cookie_segment(host)
    except HTTPException:
        raise HTTPException(status_code=502, detail="Invalid provided cookie response") from None
    if host != canonical or (expected is not None and host != expected):
        raise HTTPException(status_code=502, detail="Invalid provided cookie response")
    return {"hostname": canonical, field: True}


@APP.get("/admin/api/provided-cookies")
async def admin_provided_cookies(admin: UserContext = Depends(require_admin)):
    reply = await _provided_cookie_request("GET")
    if not isinstance(reply, list):
        raise HTTPException(status_code=502, detail="Invalid provided cookie response")
    rows = [_provided_cookie_view(row, "stored") for row in reply]
    if len({row["hostname"] for row in rows}) != len(rows):
        raise HTTPException(status_code=502, detail="Invalid provided cookie response")
    return rows


@APP.put("/admin/api/provided-cookies/{hostname}")
async def admin_provided_cookie_upload(hostname: str, request: Request,
                                       admin: UserContext = Depends(require_admin)):
    host = _provided_cookie_segment(hostname)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid cookie export") from None
    if (not isinstance(body, dict) or set(body) != {"content_base64"}
            or type(body["content_base64"]) is not str or not body["content_base64"]):
        raise HTTPException(status_code=422, detail="Invalid cookie export")
    if len(body["content_base64"]) > 1_400_000:
        raise HTTPException(status_code=413, detail="Cookie file is too large")
    reply = await _provided_cookie_request("PUT", host, {"content_base64": body["content_base64"]})
    return _provided_cookie_view(reply, "stored", host)


@APP.delete("/admin/api/provided-cookies/{hostname}")
async def admin_provided_cookie_delete(hostname: str, admin: UserContext = Depends(require_admin)):
    host = _provided_cookie_segment(hostname)
    reply = await _provided_cookie_request("DELETE", host)
    return _provided_cookie_view(reply, "deleted", host)


async def _telegram_connection(action: str, request: Request, owner_id: str | None):
    body = await telegram_payload(request, action)
    try:
        reply = await core_json("POST", "telegram/connection/" + action,
                                payload={**body, "owner_id": owner_id})
    except HTTPException as exc:
        # Never reflect upstream credential validation input or diagnostics.
        code = exc.status_code if exc.status_code in {404, 422, 503} else 502
        message = ("Telegram connection is not available" if code == 404 else
                   "Telegram connection request failed; check the current connection step")
        raise HTTPException(code, detail=message) from None
    return telegram_response(action, reply)


@APP.post("/user/api/telegram/connection/{action}")
async def user_telegram_connection(action: str, request: Request,
                                   context: UserContext = Depends(require_user)):
    return await _telegram_connection(action, request, context.user_id)


@APP.post("/admin/api/telegram/connection/{action}")
async def admin_telegram_connection(action: str, request: Request,
                                    admin: UserContext = Depends(require_admin)):
    return await _telegram_connection(action, request, None)


async def _verification_connection(action: str, request: Request, owner_id: str | None):
    body = await verification_payload(request, action)
    try:
        reply = await core_json("POST", "verification/connection/" + action,
                                payload={**body, "owner_id": owner_id})
    except HTTPException as exc:
        status = exc.status_code if exc.status_code in {404, 422, 503} else 502
        raise HTTPException(status, "Verification configuration unavailable", headers=VERIFICATION_NO_STORE) from None
    return JSONResponse(verification_response(reply), headers=VERIFICATION_NO_STORE)


@APP.post("/user/api/verification/connection/{action}")
async def user_verification_connection(action: str, request: Request,
                                       context: UserContext = Depends(require_user)):
    return await _verification_connection(action, request, context.user_id)


@APP.post("/admin/api/verification/connection/{action}")
async def admin_verification_connection(action: str, request: Request,
                                        admin: UserContext = Depends(require_admin)):
    return await _verification_connection(action, request, None)


@APP.post("/user/api/pyload/manual/{action}")
async def user_pyload_manual(action: str, request: Request,
                             context: UserContext = Depends(require_user)):
    # Do not accept owner identity or native package/task identifiers from
    # the browser. The Core candidate rechecks the canonical owner and live lease.
    body = await manual_payload(request, action)
    try:
        reply = await core_json("POST", "pyload/manual/" + action,
                                payload={**body, "owner_id": context.user_id})
    except HTTPException as exc:
        status = exc.status_code if exc.status_code in {404, 422, 503} else 502
        raise HTTPException(status, "Manual challenge unavailable", headers=MANUAL_NO_STORE) from None
    return JSONResponse(manual_response(action, reply), headers=MANUAL_NO_STORE)


# Explicitly scoped administration of Core-owned background service modes.
_BACKGROUND_ENGINES = frozenset({"pyload", "cobalt"})
_BACKGROUND_MODES = frozenset({"off", "always", "on-demand"})
_BACKGROUND_STATES = frozenset({"stopped", "starting", "running", "stopping"})


async def _background_service_request(engine: str, method: str, payload: dict | None = None):
    if engine not in _BACKGROUND_ENGINES:
        raise HTTPException(status_code=404, detail="Unknown background service")
    try:
        reply = await core_json(method, f"engines/{engine}/settings", **(
            {"payload": payload} if payload is not None else {}
        ))
    except HTTPException as exc:
        # Never pass an upstream diagnostic or credentials into the browser.
        raise HTTPException(status_code=exc.status_code,
                            detail="Background service request failed") from exc
    if not isinstance(reply, dict) or reply.get("engine") != engine:
        raise HTTPException(status_code=502, detail="Invalid background service response")
    settings = reply.get("settings")
    mode = settings.get("mode") if isinstance(settings, dict) else None
    state = reply.get("state")
    error = reply.get("service_error")
    available = reply.get("activation_available", False)
    if (type(mode) is not str or mode not in _BACKGROUND_MODES
            or type(state) is not str or state not in _BACKGROUND_STATES
            or type(available) is not bool
            or (error is not None and type(error) is not str)):
        raise HTTPException(status_code=502, detail="Invalid background service response")
    return {"engine": engine, "settings": {"mode": mode}, "state": state,
            "service_error": "Background service requires administrator attention" if error else None,
            "activation_available": available}


@APP.get("/admin/api/engines/{engine}/settings")
async def admin_get_service_settings(engine: str, admin: UserContext = Depends(require_admin)):
    return await _background_service_request(engine, "GET")


@APP.put("/admin/api/engines/{engine}/settings")
async def admin_put_service_settings(engine: str, request: Request,
                                     admin: UserContext = Depends(require_admin)):
    if engine not in _BACKGROUND_ENGINES:
        raise HTTPException(status_code=404, detail="Unknown background service")
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid service settings JSON") from exc
    if (not isinstance(body, dict) or set(body) != {"settings"}
            or not isinstance(body["settings"], dict)
            or set(body["settings"]) != {"mode"}
            or type(body["settings"]["mode"]) is not str
            or body["settings"]["mode"] not in _BACKGROUND_MODES):
        raise HTTPException(status_code=422, detail="Service mode must be off, always or on-demand")
    mode = body["settings"]["mode"]
    if mode != "off":
        current = await _background_service_request(engine, "GET")
        if not current["activation_available"]:
            raise HTTPException(status_code=409, detail="Service activation is unavailable in this installation")
    return await _background_service_request(engine, "PUT", {"settings": {"mode": mode}})


@APP.get("/admin/api/connection")
async def admin_connection_status(admin: UserContext = Depends(require_admin)):
    """Verify the actual core connection without ever sending its key to the browser."""
    settings = config()
    try:
        engines = await core_json("GET", "engines")
        if not isinstance(engines, list):
            raise HTTPException(status_code=502, detail="Invalid core engine response")
        ready = sum(1 for item in engines if isinstance(item, dict) and item.get("installed") is True)
        return {
            "connected": True, "core_origin": settings.origin,
            "token_configured": True, "engines_ready": ready,
            "message": "Connected to Downloader Server",
        }
    except HTTPException:
        # Preserve admin-only visibility of the configured origin, but do not
        # return upstream error bodies, token contents, or internal traces.
        return {
            "connected": False, "core_origin": settings.origin,
            "token_configured": True, "engines_ready": 0,
            "message": "Cannot reach Downloader Server with the configured credentials",
        }


@APP.get("/admin/api/tracker-health")
async def admin_tracker_health(request: Request, admin: UserContext = Depends(require_admin)):
    """Admin-scoped notification and indexing health; no job/owner identifiers."""
    tracker = request.app.state.job_tracker
    return tracker.health()


@APP.get("/admin/api/files-connections")
async def admin_read_files_connections(admin: UserContext = Depends(require_admin)):
    """Read-only administrator visibility, with no app password returned."""
    return await admin_files_connection_status(admin)


@APP.get("/admin/api/entitlement-directory")
async def admin_entitlement_directory(
    kind: str, q: str = "", offset: int = 0, limit: int = 30,
    admin: UserContext = Depends(require_admin),
):
    """Bounded administrator-only directory search; no grants are changed."""
    if len(q) > 256 or not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise HTTPException(status_code=422, detail="Invalid directory search")
    directory = await entitlement_directory(admin, kind)
    needle = q.strip().casefold()
    matches = sorted(
        (identity for identity in directory if needle in identity.casefold()),
        key=lambda identity: (identity.casefold(), identity),
    )
    return {"items": matches[offset:offset + limit],
            "has_more": offset + limit < len(matches)}


@APP.get("/admin/api/entitlements")
async def admin_read_entitlements(admin: UserContext = Depends(require_admin)):
    nc = admin.nc
    return {
        "allowed_users": await nc.appconfig_ex.get_value("allowed_users", ""),
        "allowed_groups": await nc.appconfig_ex.get_value("allowed_groups", ""),
    }


@APP.put("/admin/api/entitlements")
async def admin_write_entitlements(request: Request,
                                   admin: UserContext = Depends(require_admin)):
    body = await request.json()
    if not isinstance(body, dict) or set(body) - {"allowed_users", "allowed_groups"}:
        raise HTTPException(status_code=422, detail="Invalid entitlement list")
    # Validate the entire patch before modifying any administrator settings.
    if any(not isinstance(value, str) or len(value) > 10000 for value in body.values()):
        raise HTTPException(status_code=422, detail="Invalid entitlement list")
    await validate_entitlement_patch(admin, body)
    for key in ("allowed_users", "allowed_groups"):
        if key in body:
            await admin.nc.appconfig_ex.set_value(key, body[key])
    return await admin_read_entitlements(admin)

def serve() -> None:
    """Start the ExApp on Python's stable asyncio event loop.

    The optional uvloop accelerator has crashed inside ``uv__io_poll`` under
    concurrent AppAPI proxy requests on otherwise healthy disposable hosts.
    This gateway is I/O-bound, so prefer the standard loop's portability over
    an optional accelerator that can terminate the whole ExApp process.
    """
    run_app("nextcloud_exapp.main:APP", loop="asyncio")


if __name__ == "__main__":
    # Routes are registered at import time before the ASGI server is started.
    serve()
