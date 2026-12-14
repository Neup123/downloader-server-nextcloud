"""Owner-scoped Nextcloud gateway: identity, entitlement and personal preferences.

Every authenticated caller is derived from the signed AppAPI identity. The only
download executor is the standalone core. Browser requests never receive the
service API token or another user's WebDAV credentials.
"""
from __future__ import annotations

import hashlib
import asyncio
import os
import json
import re
import uuid
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import HTTPException, Request
from nc_py_api import NextcloudException
from nc_py_api.nextcloud import AsyncNextcloudApp

from nextcloud_exapp.job_state_contract import TERMINAL_STATES
from nextcloud_exapp.content_routes import DEFAULT_FOLDER, ROUTE_SUBFOLDERS


def default_destination_routes(folder: str) -> dict[str, str]:
    """Implicit routes follow changes to the owner's default Files folder."""
    return {
        kind: validate_folder("/".join(part for part in (folder, suffix) if part))
        for kind, suffix in ROUTE_SUBFOLDERS.items()
    }


def _saved_destination_route_overrides(value: Any) -> dict[str, str]:
    try:
        decoded = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(decoded, dict):
        return {}
    valid = {}
    for key, path in decoded.items():
        if key not in ROUTE_SUBFOLDERS or not isinstance(path, str):
            continue
        try:
            valid[key] = validate_folder(path)
        except HTTPException:
            continue
    return valid

CHAPTER_CBZ_CAPABILITY = "selected-chapter-cbz-v1"


def mangadex_source_id(url: str, *, chapter: bool) -> str | None:
    # Gateway admission mirrors the narrow Core route; Core independently
    # revalidates the exact source and saved engine settings.
    if not isinstance(url, str):
        return None
    try:
        source = urlsplit(url)
        if (source.scheme != "https"
                or source.netloc not in {"mangadex.org", "www.mangadex.org"}
                or source.query or source.fragment):
            return None
        uuid_pattern = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
        pattern = (rf"/chapter/({uuid_pattern})/?" if chapter
                   else rf"/(?:title|manga)/({uuid_pattern})(?:/[^/?#]+)?/?")
        match = re.fullmatch(pattern, source.path)
        return match.group(1) if match else None
    except (ValueError, TypeError):
        return None


def mangadex_chapter_source(url: str) -> bool:
    return mangadex_source_id(url, chapter=True) is not None


def chapter_directory_response(result: Any, *, offset: int, count: int) -> dict:
    """Expose only the unresolved public chapter contract from a trusted Core."""
    def invalid():
        return HTTPException(status_code=502, detail="Chapter directory is unavailable on the download server")

    def label(value: Any) -> bool:
        return (isinstance(value, str) and 0 < len(value) <= 500
                and "://" not in value and not any(ord(ch) < 32 for ch in value))

    if (not isinstance(result, dict) or result.get("kind") != "chapters"
            or result.get("extractor") != "gallery-dl" or not label(result.get("title"))
            or type(result.get("offset")) is not int or result["offset"] != offset
            or type(result.get("max_entries")) is not int or result["max_entries"] != count
            or type(result.get("has_more")) is not bool
            or not isinstance(result.get("entries"), list) or len(result["entries"]) > count):
        raise invalid()
    expected_next = offset + count if result["has_more"] else None
    if (result.get("next_offset") != expected_next
            or (expected_next is not None and type(result["next_offset"]) is not int)):
        raise invalid()
    rows = []
    previous = offset
    seen = set()
    for entry in result["entries"]:
        if not isinstance(entry, dict):
            raise invalid()
        index, source, pages = entry.get("index"), entry.get("chapter_source"), entry.get("chapter_page_count")
        child = mangadex_source_id(source, chapter=True)
        if (type(index) is not int or not previous < index <= offset + count
                or not child or child in seen or source != f"https://mangadex.org/chapter/{child}"
                or type(pages) is not int or pages <= 0 or not label(entry.get("title"))
                or entry.get("selection_id") is not None):
            raise invalid()
        seen.add(child)
        previous = index
        row = {"index": index, "title": entry["title"], "chapter_source": source,
               "chapter_page_count": pages}
        timestamp = entry.get("timestamp")
        if timestamp is not None:
            if type(timestamp) is not int or not 0 <= timestamp <= 253402300799:
                raise invalid()
            row["timestamp"] = timestamp
        rows.append(row)
    return {"kind": "chapters", "extractor": "gallery-dl", "title": result["title"],
            "offset": offset, "max_entries": count, "entries": rows,
            "has_more": result["has_more"], "next_offset": expected_next}


ENGINES = frozenset({"yt-dlp", "aria2c", "gallery-dl", "generic", "you-get", "svtplay-dl", "get-sauce"})
# Recording is an explicit preview-advertised capability, not a configurable engine preference.
RECORDING_QUALITIES = frozenset({"best", "1080p", "720p", "480p"})
MANIFEST_CONTAINERS = frozenset({"original", "mp4", "mkv", "ts"})
PRIVILEGED_CORE_ROUTES = frozenset({"settings", "delivery", "cookies", "engine-rules"})
# Compatibility-only list for obsolete saved Nextcloud values. The Core adapter
# remains the authoritative enforcement of these mandatory policy options.
ARIA2_LEGACY_MANAGED_OPTIONS = frozenset({"seed-time", "seed-ratio", "check-integrity"})


@dataclass
class UserContext:
    user_id: str
    nc: AsyncNextcloudApp


def signed_user(request: Request) -> str:
    """Only the AppAPI signature middleware may populate the trusted scope."""
    user = request.scope.get("username")
    if not isinstance(user, str) or not user or len(user) > 255:
        raise HTTPException(status_code=401, detail="Signed Nextcloud identity required")
    return user


def validate_folder(folder: str) -> str:
    if not isinstance(folder, str) or len(folder) > 512:
        raise HTTPException(status_code=422, detail="Destination must be a folder path")
    clean = folder.strip().strip("/")
    if not clean:
        return ""
    if (
        "\\" in clean
        or "\x00" in clean
        or any(ord(char) < 32 for char in clean)
        or any(part in ("", ".", "..") for part in clean.split("/"))
    ):
        raise HTTPException(status_code=422, detail="Destination contains invalid path segments")
    return clean


def parse_entitlements(value: str | None) -> set[str]:
    return {part.strip() for part in re.split(r"[,\n\r]+", value or "") if part.strip()}


async def entitlement_directory(admin: UserContext, kind: str) -> set[str]:
    """One exact-ID directory source for search and grant validation."""
    if kind not in {"user", "group"}:
        raise HTTPException(status_code=422, detail="Invalid directory kind")
    try:
        # nc_py_api 0.30.3 exposes these provisioning list methods in
        # NextcloudApp mode; the default unpaginated request lists IDs.
        directory = (await admin.nc.users.get_list() if kind == "user"
                     else await admin.nc.users_groups.get_list())
        if not isinstance(directory, list) or any(
            not isinstance(identity, str) or not identity for identity in directory
        ):
            raise ValueError("Invalid directory response")
    except Exception:
        raise HTTPException(
            status_code=503,
            detail=f"Could not verify Nextcloud {kind} IDs. No changes saved; retry when the directory is available.",
        ) from None
    return set(directory)


async def validate_entitlement_patch(admin: UserContext, patch: dict[str, str]) -> None:
    """Verify every proposed grant against the signed administrator's directory.

    Blank lists revoke grants and do not require a working directory. Exact
    IDs, not case-insensitive matches or display names, are authoritative.
    Never write either setting if the directory is unavailable or any ID is
    unknown. The existing entitlement enforcement remains unchanged.
    """
    for key, kind in (("allowed_users", "user"), ("allowed_groups", "group")):
        ids = parse_entitlements(patch.get(key))
        if not ids:
            continue
        missing = sorted(ids.difference(await entitlement_directory(admin, kind)))
        if missing:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown Nextcloud {kind} IDs: {', '.join(missing)}. No changes saved.",
            )


async def entitlement(nc: AsyncNextcloudApp, user_id: str) -> bool:
    """The administrator grants individual IDs or group IDs in AppAPI admin settings."""
    allowed_users = parse_entitlements(await nc.appconfig_ex.get_value("allowed_users", ""))
    if user_id in allowed_users:
        return True
    allowed_groups = parse_entitlements(await nc.appconfig_ex.get_value("allowed_groups", ""))
    if not allowed_groups:
        return False
    try:
        info = await nc.users.get_user(user_id)
    except Exception:
        # Group membership cannot be established; never grant by guess.
        return False
    return bool(allowed_groups.intersection(info.groups))


async def require_user(request: Request) -> UserContext:
    user_id = signed_user(request)
    nc = AsyncNextcloudApp(user=user_id)
    if not await entitlement(nc, user_id):
        raise HTTPException(status_code=403, detail="Downloader is not enabled for your Nextcloud account")
    return UserContext(user_id, nc)


async def require_admin(request: Request) -> UserContext:
    """Authorize privileged endpoints independently of AppAPI's ADMIN route ACL.

    AppAPI filters normal proxied requests by the manifest's ADMIN access
    level. This check also denies calls that reach the ExApp directly via its
    container network, without relying on an untrusted HTTP admin header.
    Nextcloud's reserved 'admin' group defines administrator membership.
    """
    user_id = signed_user(request)
    nc = AsyncNextcloudApp(user=user_id)
    try:
        info = await nc.users.get_user(user_id)
        groups = info.groups
    except Exception:
        # Inability to verify admin membership must never become access.
        raise HTTPException(status_code=403, detail="Nextcloud administrator required") from None
    if not isinstance(groups, (list, tuple, set, frozenset)) or "admin" not in groups:
        raise HTTPException(status_code=403, detail="Nextcloud administrator required")
    return UserContext(user_id, nc)


async def admin_files_connection_status(admin: UserContext) -> dict[str, Any]:
    """Admin-only readiness snapshot: explicit grants + entitled group members.

    A Nextcloud administrator may see whether a user connected Files, but
    never receives another user's saved WebDAV credential. Failed preference
    reads are unknown rather than wrongly reported as disconnected. The scan
    of group members is bounded to avoid overwhelming a large Nextcloud.
    """
    allowed_users = parse_entitlements(
        await admin.nc.appconfig_ex.get_value("allowed_users", "")
    )
    allowed_groups = parse_entitlements(
        await admin.nc.appconfig_ex.get_value("allowed_groups", "")
    )
    max_scanned = 250
    discovered: set[str] = set()
    scan_truncated = False
    directory_unavailable = False
    if allowed_groups:
        try:
            directory = await admin.nc.users_list()
            if not isinstance(directory, list) or any(
                not isinstance(uid, str) for uid in directory
            ):
                raise ValueError("Invalid Nextcloud user directory")
            # Even if the list is larger, do not claim all group members
            # were checked; the result carries an explicit partial flag.
            scan_truncated = len(directory) > max_scanned
            discovered = set(directory[:max_scanned])
        except Exception:
            directory_unavailable = True

    candidates = sorted(allowed_users | discovered)
    group_members: dict[str, list[str]] = {gid: [] for gid in allowed_groups}
    ready_users: dict[str, dict[str, Any]] = {}
    gate = asyncio.Semaphore(10)

    async def inspect_user(uid: str) -> None:
        async with gate:
            groups: list[str] = []
            group_known = False
            try:
                info = await admin.nc.users.get_user(uid)
                if isinstance(info.groups, (list, tuple)):
                    groups = [value for value in info.groups if isinstance(value, str)]
                    group_known = True
            except Exception:
                pass
            matching = sorted(allowed_groups.intersection(groups))
            if uid not in allowed_users and not matching:
                return
            # Do not mistake an unavailable membership lookup for a grant.
            if uid not in allowed_users and not group_known:
                return
            status = "unknown"
            try:
                personal = AsyncNextcloudApp(user=uid)
                stored = await personal.preferences_ex.get_value("dav_app_password", "")
                status = "connected" if bool(stored) else "not_connected"
            except Exception:
                pass
            ready_users[uid] = {
                "user_id": uid, "via_groups": matching,
                "explicit": uid in allowed_users, "connection": status,
            }
            for gid in matching:
                group_members[gid].append(uid)

    await asyncio.gather(*(inspect_user(uid) for uid in candidates))
    groups = []
    for name in sorted(allowed_groups):
        members = [ready_users[uid] for uid in group_members[name]]
        groups.append({
            "name": name,
            "members_checked": len(members),
            "connected": sum(item["connection"] == "connected" for item in members),
            "not_connected": sum(item["connection"] == "not_connected" for item in members),
            "unknown": sum(item["connection"] == "unknown" for item in members),
            "partial": scan_truncated or directory_unavailable,
        })
    return {
        "users": [ready_users[uid] for uid in sorted(ready_users)],
        "groups": groups,
        "partial": scan_truncated or directory_unavailable,
        "scan_limit": max_scanned,
    }


async def read_user_preferences(context: UserContext) -> dict[str, Any]:
    preferences = context.nc.preferences_ex
    folder = validate_folder(await preferences.get_value("destination_folder", DEFAULT_FOLDER))
    engines_json = await preferences.get_value("engine_settings", "{}")
    try:
        settings = json.loads(engines_json or "{}")
    except (TypeError, ValueError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    route_overrides = _saved_destination_route_overrides(
        await preferences.get_value("destination_routes", "{}")
    )
    return {
        "destination_folder": folder,
        "destination_routes": {**default_destination_routes(folder), **route_overrides},
        "destination_route_overrides": route_overrides,
        "existing_file_behavior": (
            "skip" if await preferences.get_value("existing_file_behavior", "rename") == "skip"
            else "rename"
        ),
        "engine_settings": {name: options for name, options in settings.items()
                            if name in ENGINES and isinstance(options, dict)},
        "app_password_configured": bool(await preferences.get_value("dav_app_password", "")),
        "first_download_verified": await preferences.get_value("first_download_verified", "0") == "1",
        "notify_finished": await preferences.get_value("notify_finished", "1") != "0",
        "notify_failed": await preferences.get_value("notify_failed", "1") != "0",
        "header_indicator_visibility": await preferences.get_value("header_indicator_visibility", "active"),
        "dropdown_content": await preferences.get_value("dropdown_content", "active"),
        "default_video_quality": await preferences.get_value("default_video_quality", "best"),
        "default_audio_quality": await preferences.get_value("default_audio_quality", "best"),
    }


async def write_user_preferences(context: UserContext, patch: dict[str, Any]) -> dict[str, Any]:
    """Validate every field first; restore attempted writes if Nextcloud fails.

    Preferences are individual Nextcloud API calls, not one DB transaction. A
    rollback is best-effort: callers must re-read the saved settings on errors,
    especially if Nextcloud was unavailable during compensation.
    """
    if not isinstance(patch, dict):
        raise HTTPException(status_code=422, detail="Invalid personal settings")
    allowed = {"destination_folder", "engine_settings", "app_password",
               "notify_finished", "notify_failed", "header_indicator_visibility",
               "dropdown_content", "default_video_quality", "default_audio_quality",
               "destination_routes", "existing_file_behavior"}
    if set(patch) - allowed:
        raise HTTPException(status_code=422, detail="Unknown personal setting")

    # Build all changes before taking a snapshot or changing any preference.
    validated: dict[str, str] = {}
    if "destination_folder" in patch:
        validated["destination_folder"] = validate_folder(patch["destination_folder"])
    if "existing_file_behavior" in patch:
        if patch["existing_file_behavior"] not in ("rename", "skip"):
            raise HTTPException(status_code=422, detail="Choose Rename or Skip; overwrite is never offered")
        validated["existing_file_behavior"] = patch["existing_file_behavior"]
    if "destination_routes" in patch:
        route_patch = patch["destination_routes"]
        if not isinstance(route_patch, dict) or set(route_patch) - set(ROUTE_SUBFOLDERS):
            raise HTTPException(status_code=422, detail="Invalid content-type destination routes")
        for kind, route_path in route_patch.items():
            if route_path is None:
                continue  # Reset an override to the implicit destination.
            path = validate_folder(route_path)
            try:
                node = await context.nc.files.by_path("/" + path if path else "/")
            except (FileNotFoundError, NextcloudException) as exc:
                raise HTTPException(status_code=422, detail="Folder not found in your Files. Choose an existing folder") from exc
            except Exception as exc:
                raise HTTPException(status_code=409, detail="Could not check this folder in your Files. Try again") from exc
            if node is None or not bool(getattr(node, "is_dir", False)):
                raise HTTPException(status_code=422, detail="Folder not found in your Files. Choose an existing folder")
            validated["route:" + kind] = path
    if "engine_settings" in patch:
        settings = patch["engine_settings"]
        if not isinstance(settings, dict) or any(
            name not in ENGINES or not isinstance(values, dict)
            for name, values in settings.items()
        ):
            raise HTTPException(status_code=422, detail="Invalid per-engine preferences")
        try:
            encoded = json.dumps(settings, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=422, detail="Invalid per-engine preferences") from exc
        if len(json.dumps(settings)) > 16000:
            raise HTTPException(status_code=422, detail="Invalid per-engine preferences")
        validated["engine_settings"] = encoded
    for name in ("notify_finished", "notify_failed"):
        if name in patch:
            if not isinstance(patch[name], bool):
                raise HTTPException(status_code=422, detail="Notification preference must be on or off")
            validated[name] = "1" if patch[name] else "0"
    for name, choices in (
        ("header_indicator_visibility", {"active", "always"}),
        ("dropdown_content", {"active", "all"}),
        ("default_video_quality", {"best", "1080", "720", "480"}),
        ("default_audio_quality", {"best", "192", "128", "small"}),
    ):
        if name in patch:
            if not isinstance(patch[name], str) or patch[name] not in choices:
                raise HTTPException(status_code=422, detail="Invalid downloads display preference")
            validated[name] = patch[name]
    if "app_password" in patch:
        password = patch["app_password"]
        if not isinstance(password, str) or len(password) > 1024:
            raise HTTPException(status_code=422, detail="Invalid Nextcloud app password")
        validated["dav_app_password"] = password

    pref = context.nc.preferences_ex
    if "destination_routes" in patch:
        overrides = _saved_destination_route_overrides(
            await pref.get_value("destination_routes", "{}")
        )
        for kind, path in patch["destination_routes"].items():
            if path is None:
                overrides.pop(kind, None)
            else:
                overrides[kind] = validated["route:" + kind]
        validated["destination_routes"] = json.dumps(overrides, separators=(",", ":"))

    # Nextcloud has no multi-key preference transaction: snapshot all target
    # keys before writing. Include a failing key in compensation because a
    # remote write can persist and then raise (e.g. a lost response).
    order = ("destination_folder", "destination_routes", "existing_file_behavior",
             "engine_settings", "notify_finished", "notify_failed",
             "header_indicator_visibility", "dropdown_content",
             "default_video_quality", "default_audio_quality", "dav_app_password")
    names = [name for name in order if name in validated]
    missing = "__downloader_missing_" + uuid.uuid4().hex + "__"
    before = {name: await pref.get_value(name, missing) for name in names}
    attempted: list[str] = []
    try:
        for name in names:
            attempted.append(name)
            if name == "dav_app_password" and not validated[name]:
                await pref.delete(name)
            elif name == "dav_app_password":
                await pref.set_value(name, validated[name], sensitive=True)
            elif name in ("header_indicator_visibility", "dropdown_content",
                          "default_video_quality", "default_audio_quality"):
                await pref.set_value(name, patch[name])
            else:
                await pref.set_value(name, validated[name])
    except Exception as exc:
        restore_failed = []
        for name in reversed(attempted):
            try:
                if before[name] == missing:
                    await pref.delete(name)
                elif name == "dav_app_password":
                    await pref.set_value(name, before[name], sensitive=True)
                else:
                    await pref.set_value(name, before[name])
            except Exception:
                restore_failed.append(name)
        if restore_failed:
            raise HTTPException(
                status_code=503,
                detail="Settings save failed and some previous values could not be restored. Reload to check the saved settings.",
            ) from exc
        raise HTTPException(
            status_code=409,
            detail="Settings save failed; previous values were restored.",
        ) from exc
    return await read_user_preferences(context)


async def read_legacy_personal_presets(context: UserContext) -> list[dict[str, Any]]:
    """Read old profile records without re-enabling preset selection or mutation.

    Existing data is never modified or migrated during settings and job reads.
    This helper supports safe read-only inspection of existing profiles.
    """
    try:
        raw = await context.nc.preferences_ex.get_value("user_presets", "[]")
        records = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(records, list):
        return []
    return [record for record in records if isinstance(record, dict)][:100]



def nextcloud_webdav_base(nc: AsyncNextcloudApp) -> str:
    """Resolve a server-configured public HTTPS Files origin when AppAPI is internal.

    AppAPI may use http://nextcloud/ as its own internal URL. The isolated core
    cannot deliver to a private/insecure origin, so an operator-provided public
    HTTPS origin overrides only the WebDAV destination, never AppAPI requests.
    """
    origin = os.environ.get("DOWNLOADER_WEBDAV_ORIGIN", "").strip()
    if not origin:
        return nc.app_cfg.dav_endpoint.rstrip("/")
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Administrator WebDAV origin is invalid") from exc
    if (
        len(origin) > 2048 or parsed.scheme != "https"
        or not parsed.hostname or port == 0
        or parsed.username is not None or parsed.password is not None
        or parsed.path not in ("", "/") or parsed.query or parsed.fragment
        or parsed.netloc.endswith(":")
        or any(ord(char) < 33 or char == "\\" for char in origin)
    ):
        raise HTTPException(status_code=503, detail="Administrator WebDAV origin must be a plain HTTPS origin")
    return origin.rstrip("/") + "/remote.php/dav"


def remote_torrent_source(value: Any) -> bool:
    if not isinstance(value, str) or not 8 <= len(value) <= 4096:
        return False
    try:
        parts = urlsplit(value)
        return bool(parts.scheme in ("http", "https") and parts.hostname and
                    parts.username is None and parts.password is None and not parts.fragment and
                    parts.path.lower().endswith(".torrent"))
    except ValueError:
        return False


def torrent_metadata_digest(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


async def job_submission(
    context: UserContext, data: dict[str, Any],
) -> dict[str, Any]:
    """Creates a privileged core request; caller-supplied owner/delivery ignored."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Invalid download job")
    allowed = {"url", "engine", "overrides", "folder", "audio_only", "quality", "content_type", "submission_id"}
    if set(data) - allowed:
        raise HTTPException(status_code=422, detail="Unsupported job field")
    # Only owner-authenticated, UUIDv4-shaped keys reach Core.
    # A key belongs to one browser submission and survives retries of that action.
    submission_id = data.get("submission_id")
    if submission_id is not None and (
        not isinstance(submission_id, str) or
        re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", submission_id) is None
    ):
        raise HTTPException(status_code=422, detail="Invalid submission identity")
    source = data.get("url")
    if not isinstance(source, str) or len(source) > 4096 or len(source) < 8:
        raise HTTPException(status_code=422, detail="Paste a valid source URL")
    prefs = await read_user_preferences(context)
    password = await context.nc.preferences_ex.get_value("dav_app_password", "")
    if not password:
        raise HTTPException(status_code=409, detail="Connect your Nextcloud Files app password in personal settings first")
    content_type = data.get("content_type")
    if content_type is not None and (not isinstance(content_type, str) or content_type not in ROUTE_SUBFOLDERS):
        raise HTTPException(status_code=422, detail="Unsupported detected content type")
    explicit_folder = "folder" in data
    # Older untyped submissions continue to use the prior default destination.
    # The #138 dialog always provides content_type from extractor classification.
    target_folder = (data["folder"] if explicit_folder else
                     prefs["destination_routes"][content_type] if content_type
                     else prefs["destination_folder"])
    folder = validate_folder(target_folder)
    engine = data.get("engine", "auto")
    if engine not in ENGINES and engine not in {"auto", "streamlink", "n-m3u8dl-re", "bbdown", "telegram"}:
        raise HTTPException(status_code=422, detail="Unsupported engine")
    options = data.get("overrides", {})
    if not isinstance(options, dict) or len(json.dumps(options)) > 16000:
        raise HTTPException(status_code=422, detail="Invalid engine overrides")
    if "torrent_metadata_sha256" in options:
        if (engine != "aria2c" or not remote_torrent_source(source)
                or not torrent_metadata_digest(options["torrent_metadata_sha256"])):
            raise HTTPException(status_code=422, detail="Invalid torrent metadata identity")
    if engine == "telegram":
        if options or "audio_only" in data or "quality" in data:
            raise HTTPException(status_code=422, detail="Telegram posts do not accept download overrides")
    if engine == "streamlink":
        if (content_type != "video" or set(options) != {"quality"}
                or not isinstance(options.get("quality"), str)
                or options["quality"] not in RECORDING_QUALITIES
                or "audio_only" in data or "quality" in data):
            raise HTTPException(status_code=422, detail="Invalid live recording selection")
    if engine == "n-m3u8dl-re":
        if (content_type != "video" or set(options) != {"quality", "container"}
                or not isinstance(options.get("quality"), str)
                or options["quality"] not in RECORDING_QUALITIES
                or not isinstance(options.get("container"), str)
                or options["container"] not in MANIFEST_CONTAINERS
                or "audio_only" in data or "quality" in data):
            raise HTTPException(status_code=422, detail="Invalid stream manifest selection")
        # Core is authoritative for URL admission and engine enablement.
        # This native request cannot add cookies, keys, or arbitrary CLI flags.
    if engine == "bbdown":
        pages = options.get("pages")
        if (content_type != "video" or set(options) != {"quality", "pages"}
                or options.get("quality") != "best" or not isinstance(pages, str)
                or len(pages) > 512 or re.fullmatch(
                    r"[1-9]\d{0,3}(?:-[1-9]\d{0,3})?(?:,[1-9]\d{0,3}(?:-[1-9]\d{0,3})?)*", pages) is None
                or "audio_only" in data or "quality" in data):
            raise HTTPException(status_code=422, detail="Invalid Bilibili part selection")
    gallery_identity_selection = "gallery_item_ids" in options
    pack_cbz = "gallery_pack_cbz" in options
    chapter = content_type == "manga" and mangadex_chapter_source(source)
    if pack_cbz and (not gallery_identity_selection or not chapter or options["gallery_pack_cbz"] is not True):
        raise HTTPException(status_code=422, detail="Invalid chapter archive selection")
    if gallery_identity_selection:
        identities = options["gallery_item_ids"]
        expected_keys = {"gallery_item_ids", "gallery_pack_cbz"} if pack_cbz else {"gallery_item_ids"}
        if (engine != "gallery-dl" or (content_type != "images" and not chapter)
                or set(options) != expected_keys
                or not isinstance(identities, list) or not 1 <= len(identities) <= 200
                or any(not isinstance(value, str) or re.fullmatch(r"[a-f0-9]{64}", value) is None
                       for value in identities)
                or len(set(identities)) != len(identities)):
            raise HTTPException(status_code=422, detail="Invalid gallery file selection")
        # Identity preview is unauthenticated. Never mix saved settings,
        # site cookies, proxies or other extractor filters with its selection.
        options = {"gallery_item_ids": sorted(identities)}
        if pack_cbz:
            options["gallery_pack_cbz"] = True
    # The dialog's explicit mode/quality must be represented by the actual
    # yt-dlp format sent to Core, not cosmetic client-only controls. The
    # signed ExApp accepts mode metadata and validates it before stripping
    # those UI-only fields from the Core request.
    if "audio_only" in data or "quality" in data:
        audio_only = data.get("audio_only")
        quality = data.get("quality")
        choices = {"best", "192", "128", "small"} if audio_only else {"best", "1080", "720", "480"}
        if not isinstance(audio_only, bool) or not isinstance(quality, str) or quality not in choices:
            raise HTTPException(status_code=422, detail="Invalid audio/video quality selection")
        fmt = options.get("format")
        if engine != "yt-dlp" or not isinstance(fmt, str) or not fmt:
            raise HTTPException(status_code=422, detail="Quality selection requires yt-dlp format overrides")
        if audio_only and not (fmt.startswith("bestaudio") or fmt.startswith("worstaudio")):
            raise HTTPException(status_code=422, detail="Audio-only choice must submit an audio-only format")
        if not audio_only and (fmt.startswith("bestaudio") or fmt.startswith("worstaudio")):
            raise HTTPException(status_code=422, detail="Video quality must submit a video format")
    # The Core service owns no-seeding / integrity policy for aria2.
    # Never append Core-managed options to a signed user override, because
    # newer Core versions reject ineffective settings instead of ignoring them.
    if engine == "auto" and source.lower().startswith("magnet:"):
        engine = "aria2c"
    chosen = {} if gallery_identity_selection or engine in {"streamlink", "n-m3u8dl-re", "bbdown", "telegram"} else prefs["engine_settings"].get(engine, {})
    overrides = {**chosen, **options}
    # Metadata identity is bound to an individual preview, never a saved preference.
    if "torrent_metadata_sha256" not in options:
        overrides.pop("torrent_metadata_sha256", None)
    if engine == "aria2c":
        saved_options = chosen.get("options", {})
        request_options = options.get("options", {})
        if not isinstance(saved_options, dict) or not isinstance(request_options, dict):
            raise HTTPException(status_code=422, detail="Invalid aria2 options")
        invalid = ARIA2_LEGACY_MANAGED_OPTIONS.intersection(request_options)
        if invalid:
            raise HTTPException(
                status_code=422,
                detail="Torrent seeding and integrity settings are controlled by the download server",
            )
        # Legacy per-user saved keys from older versions cannot be forwarded
        # to Core's stricter API; remove only obsolete keys, not valid options.
        overrides["options"] = {
            key: value for key, value in {**saved_options, **request_options}.items()
            if key not in ARIA2_LEGACY_MANAGED_OPTIONS
        }
    if (engine == "aria2c" and remote_torrent_source(source)
            and overrides.get("options", {}).get("select-file")
            and not torrent_metadata_digest(overrides.get("torrent_metadata_sha256"))):
        raise HTTPException(status_code=422, detail="Inspect the torrent file list before selecting files")
    # Replace user-visible cookie filenames with the own user's opaque core key.
    for option in ("cookies_file",):
        if overrides.get(option):
            overrides[option] = scoped_cookie_filename(context.user_id, str(overrides[option]))
    folder_path = "/" + folder if folder else "/"
    try:
        node = await context.nc.files.by_path(folder_path)
    except NextcloudException as exc:
        # nc_py_api's WebDAV PROPFIND raises NextcloudException(404) when
        # the path does not exist (rather than returning None). Only that
        # exact status permits first-use creation; 401/403/5xx never do.
        if exc.status_code != 404:
            raise HTTPException(status_code=409, detail="Cannot open destination folder in Nextcloud Files") from exc
        node = None
    except FileNotFoundError:
        node = None
    except Exception as exc:
        raise HTTPException(status_code=409, detail="Cannot open destination folder in Nextcloud Files") from exc
    default_implicit_route = (not explicit_folder and content_type is not None
                              and content_type not in prefs["destination_route_overrides"])
    if node is None and not explicit_folder and (default_implicit_route or folder == DEFAULT_FOLDER):
        # Only generate the user's own implicit destination. A custom route
        # or an explicit folder must already exist and be writable.
        if default_implicit_route:
            base_folder = prefs["destination_folder"]
            if base_folder:
                try:
                    parent = await context.nc.files.by_path("/" + base_folder)
                except (FileNotFoundError, NextcloudException) as exc:
                    if not isinstance(exc, FileNotFoundError) and exc.status_code != 404:
                        raise HTTPException(status_code=409, detail="Cannot open base Downloads folder") from exc
                    parent = None
                if parent is None:
                    if base_folder != DEFAULT_FOLDER:
                        raise HTTPException(status_code=409, detail="Configured base Downloads folder is missing")
                    try:
                        await context.nc.files.makedirs("/" + base_folder, exist_ok=True)
                        parent = await context.nc.files.by_path("/" + base_folder)
                    except Exception as exc:
                        raise HTTPException(status_code=409, detail="Could not create Downloads folder") from exc
                if not parent or (hasattr(parent, "is_dir") and not parent.is_dir):
                    raise HTTPException(status_code=409, detail="Configured base Downloads folder is not a directory")
        try:
            await context.nc.files.makedirs(folder_path, exist_ok=True)
            node = await context.nc.files.by_path(folder_path)
        except Exception as exc:
            raise HTTPException(status_code=409, detail="Could not create your default download folder; check Files permissions") from exc
    if node is None or (hasattr(node, "is_dir") and not bool(node.is_dir)):
        raise HTTPException(status_code=409, detail="Destination folder is missing; choose an existing folder")
    # Derive the user Files origin from the AppAPI-supplied server URL, never the browser.
    nc_root = nextcloud_webdav_base(context.nc)
    return {
        "url": source,
        "engine": engine,
        "overrides": overrides,
        "owner_id": context.user_id,
        **({"submission_id": submission_id} if submission_id else {}),
        "delivery": {
            "mode": "webdav",
            "webdav_url": nc_root + "/files/" + quote(context.user_id, safe=""),
            "username": context.user_id,
            "app_password": password,
            "folder": folder,
            "existing_file_behavior": prefs["existing_file_behavior"],
        },
    }


def own_job(data: Any, owner_id: str) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get("owner_id") != owner_id:
        raise HTTPException(status_code=404, detail="Download not found")
    return data


def own_job_provenance(record: Any, owner_id: str) -> dict[str, Any]:
    if (not isinstance(record, dict) or record.get("owner_id") != owner_id
            or not isinstance(record.get("source_url"), str)):
        raise HTTPException(status_code=404, detail="File provenance not found")
    return record


def scoped_cookie_filename(user_id: str, visible_filename: str) -> str:
    basename = PurePosixPath(visible_filename).name
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", basename)
        or ".." in basename
        or visible_filename != basename
    ):
        raise HTTPException(status_code=422, detail="Invalid cookie file name")
    digest = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:24]
    return f"nc-{digest}-{basename}"


def unscoped_cookie_filename(user_id: str, stored_filename: str) -> str | None:
    prefix = "nc-" + hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:24] + "-"
    return stored_filename[len(prefix):] if stored_filename.startswith(prefix) else None


def delivery_notification(job: dict[str, Any]) -> tuple[str, str]:
    """The user sees a direct remedy, not an opaque error buried in logs."""
    if job.get("status") in ("completed", "skipped"):
        skipped = job.get("status") == "skipped" or any(
            isinstance(item, dict) and item.get("skipped") is True
            for item in (job.get("output_files") or [])
        )
        if skipped:
            return ("Download skipped", "A file or folder already exists in your Nextcloud Files. "
                    "The existing item was left unchanged.")
        return "Download complete", "Your download is available in Nextcloud Files."
    error = str(job.get("error") or "")
    lowered = error.lower()
    if "quota" in lowered or "507" in lowered:
        return "Download could not be saved", "Nextcloud Files quota exceeded. Free space or request more storage, then retry the download."
    if "not writable" in lowered or "403" in lowered or "permission" in lowered:
        return "Download could not be saved", "Destination folder is not writable. Select a folder you can edit or request permission, then retry."
    if "missing" in lowered or "404" in lowered or "not found" in lowered:
        return "Download could not be saved", "Destination folder is missing. Restore it or choose another folder in Files, then retry."
    if job.get("status") == "cancelled":
        return "Download cancelled", "The download was cancelled."
    return "Download failed", (error[:300] or "Check your Downloader history for the reason and retry.")
