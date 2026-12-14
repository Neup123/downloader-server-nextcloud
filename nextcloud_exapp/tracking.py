"""Durable per-owner Nextcloud notifications for verification waits and terminal jobs.

Only server-side AppAPI credentials can post native notifications. Pending jobs
are retained in ExApp persistent storage and checked after container restarts.
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import logging
import math
import time
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import quote, unquote, urlsplit
import re

from nc_py_api.nextcloud import AsyncNextcloudApp

from nextcloud_exapp.user import TERMINAL_STATES, delivery_notification
from nextcloud_exapp.search_index import update_index
from nextcloud_exapp.onboarding import reconcile_first_verified

CoreGet = Callable[[str], Awaitable[dict]]
LOGGER = logging.getLogger(__name__)
TRACKER_LOG_INTERVAL = 60.0
TRACKER_FAILURE_THRESHOLD = 3


def notification_link(job: dict, owner_id: str) -> str:
    """Use only verified files in the current owner's DAV tree for native Files links.

    Source URLs and HTTP hosts are never copied into notifications; when the
    exact Files destination is unavailable, link to the owner-checked job view.
    """
    identifier = str(job.get("id") or "")
    fallback = "/apps/downloader_bridge/library"
    if re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", identifier):
        fallback += "?job=" + quote(identifier, safe="")
    if job.get("status") not in ("completed", "skipped"):
        return fallback
    for item in job.get("output_files") or []:
        if not isinstance(item, dict) or item.get("verified") is not True:
            continue
        raw = item.get("path")
        if not isinstance(raw, str):
            continue
        try:
            path = urlsplit(raw).path
            _, suffix = path.split("/remote.php/dav/files/", 1)
            parts = suffix.split("/")
            if len(parts) < 2 or unquote(parts[0]) != owner_id:
                continue
            segments = [unquote(part) for part in parts[1:]]
            if any(not part or part in (".", "..") or "/" in part or "\\" in part
                   for part in segments):
                continue
            directory = "/" + "/".join(segments[:-1])
            url = "/apps/files/files?dir=" + quote(directory, safe="")
            file_id = item.get("file_id")
            if isinstance(file_id, (int, str)) and str(file_id).isdecimal():
                url += "&openfile=" + quote(str(file_id), safe="")
            return url
        except (ValueError, TypeError):
            continue
    return fallback


def native_notification_link(job: dict, owner_id: str) -> str:
    """Nextcloud 35 requires an absolute notification URL, not a relative path."""
    base = os.environ.get("NEXTCLOUD_URL", "").strip().rstrip("/")
    try:
        parsed = urlsplit(base)
        valid = (parsed.scheme in ("https", "http") and bool(parsed.hostname)
                 and not parsed.username and not parsed.password
                 and not parsed.query and not parsed.fragment
                 and not any(ord(ch) < 33 or ch == "\\" for ch in base))
    except ValueError:
        valid = False
    if not valid:
        raise RuntimeError("Nextcloud base URL unavailable for notification")
    return base + notification_link(job, owner_id)


class JobTracker:
    def __init__(self, path: Path | None = None):
        selected = os.environ.get("DOWNLOADER_TRACKING_DB")
        # Avoid the nc_py_api persistent_storage helper: its default argument
        # eagerly evaluates an unwritable /app/.cache path on non-root ExApps.
        # AppAPI supplies an install-persistent volume via APP_PERSISTENT_STORAGE.
        storage = os.environ.get("APP_PERSISTENT_STORAGE")
        location = Path(storage) if storage else Path(os.environ.get("XDG_STATE_HOME", "/tmp")) / "downloader-exapp"
        self.path = path or (Path(selected) if selected else location / "download-notifications.sqlite")
        self._errors: dict[str, int] = {stage: 0 for stage in ("core", "notification", "index", "monitor", "intent")}
        self._last_warning: dict[str, float] = {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL,
                notified INTEGER NOT NULL DEFAULT 0,
                index_synced INTEGER NOT NULL DEFAULT 0,
                waiting_notified INTEGER NOT NULL DEFAULT 0 CHECK(waiting_notified IN (0, 1)),
                created_at REAL NOT NULL DEFAULT 0
            )""")
            # Additive migration preserves owner and notification state. Old
            # rows get one extra index attempt, not another notification.
            cols = {item[1] for item in db.execute("PRAGMA table_info(jobs)")}
            if "index_synced" not in cols:
                db.execute("ALTER TABLE jobs ADD COLUMN index_synced INTEGER NOT NULL DEFAULT 0")
            if "waiting_notified" not in cols:
                db.execute("ALTER TABLE jobs ADD COLUMN waiting_notified INTEGER NOT NULL DEFAULT 0 CHECK(waiting_notified IN (0, 1))")
            if "created_at" not in cols:
                db.execute("ALTER TABLE jobs ADD COLUMN created_at REAL NOT NULL DEFAULT 0")
            # Existing jobs did not record enqueue age. Begin measuring from
            # migration rather than falsely reporting multi-year pending age.
            db.execute("UPDATE jobs SET created_at = ? WHERE created_at = 0", (time.time(),))
            db.execute("""CREATE TABLE IF NOT EXISTS submission_intents (
                submission_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                created_at REAL NOT NULL
            )""")

    def _connect(self):
        return sqlite3.connect(str(self.path), timeout=20.0)

    def begin_submission(self, request_id: str, owner_id: str) -> None:
        """Durably record the key BEFORE contacting Core, or fail before side effects."""
        with self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO submission_intents (submission_id, owner_id, created_at)"
                " VALUES (?, ?, ?)",
                (request_id, owner_id, time.time()),
            )
            row = db.execute(
                "SELECT owner_id FROM submission_intents WHERE submission_id = ?", (request_id,),
            ).fetchone()
            if row is None or row[0] != owner_id:
                raise ValueError("Request identity already belongs to another owner")

    def pending_intents(self) -> list[tuple[str, str]]:
        with self._connect() as db:
            return list(db.execute(
                "SELECT submission_id, owner_id FROM submission_intents ORDER BY created_at LIMIT 100"
            ))

    def finish_submission(self, request_id: str, owner_id: str) -> None:
        with self._connect() as db:
            db.execute(
                "DELETE FROM submission_intents WHERE submission_id = ? AND owner_id = ?",
                (request_id, owner_id),
            )

    async def reconcile_intents(self, core_find) -> None:
        """Repair a crash between Core acceptance and local tracker insertion."""
        for request_id, owner_id in self.pending_intents():
            try:
                found = await core_find(owner_id, request_id)
                if found is None:
                    continue
                if not isinstance(found, dict) or found.get("owner_id") != owner_id or not isinstance(found.get("id"), str):
                    raise ValueError("Core owner-scoped lookup returned invalid ownership")
                self.add(found["id"], owner_id)
                self.finish_submission(request_id, owner_id)
                self._record_success("intent")
            except Exception as error:
                self._record_failure("intent", error)

    def add(self, job_id: str, owner_id: str) -> None:
        with self._connect() as db:
            db.execute("INSERT OR IGNORE INTO jobs (job_id, owner_id, created_at) VALUES (?, ?, ?)",
                       (job_id, owner_id, time.time()))

    def reset(self, job_id: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE jobs SET notified = 0, index_synced = 0, waiting_notified = 0, created_at = ? WHERE job_id = ?",
                       (time.time(), job_id))

    def pending(self) -> list[tuple[str, str]]:
        with self._connect() as db:
            return list(db.execute("SELECT job_id, owner_id FROM jobs WHERE notified = 0 OR index_synced = 0 ORDER BY rowid LIMIT 300"))

    def mark(self, job_id: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE jobs SET notified = 1 WHERE job_id = ?", (job_id,))

    def mark_indexed(self, job_id: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE jobs SET index_synced = 1 WHERE job_id = ?", (job_id,))

    def flags(self, job_id: str) -> tuple[bool, bool]:
        """A notification and a search-index update are independent states."""
        with self._connect() as db:
            result = db.execute(
                "SELECT notified, index_synced FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        return (bool(result[0]), bool(result[1])) if result else (True, True)

    async def _sync_wait_notification(self, job_id: str, owner_id: str, job: dict) -> None:
        """One alert per observed waiting interval, independent of terminal flags.

        Transition table: unnotified -> notified only after native delivery;
        notified -> unnotified on observed non-wait or explicit retry.
        Polling cannot observe an entire interval between two samples.
        """
        with self._connect() as db:
            row = db.execute(
                "SELECT waiting_notified FROM jobs WHERE job_id = ? AND owner_id = ?",
                (job_id, owner_id),
            ).fetchone()
        if row is None:
            return
        if job.get("status") != "captcha-waiting":
            if row[0]:
                with self._connect() as db:
                    db.execute("UPDATE jobs SET waiting_notified = 0 WHERE job_id = ? AND owner_id = ?",
                               (job_id, owner_id))
            return
        progress = job.get("progress")
        deadline = progress.get("verification_expires_at") if isinstance(progress, dict) else None
        if (row[0] or job.get("id") != job_id or job.get("engine") != "pyload"
                or type(deadline) not in (int, float) or not math.isfinite(deadline)
                or deadline <= time.time()):
            return
        nc = AsyncNextcloudApp(user=owner_id)
        # Verification is actionable and distinct from optional finished/failed alerts.
        # Avoid source URLs, image data and response tokens in native notifications.
        await nc.notifications.create(
            subject="Download needs verification",
            message="A download is waiting for manual verification. Open the download for details.",
            link=native_notification_link(job, owner_id),
        )
        with self._connect() as db:
            result = db.execute(
                "UPDATE jobs SET waiting_notified = 1 WHERE job_id = ? AND owner_id = ?",
                (job_id, owner_id),
            )
            if result.rowcount != 1:
                raise RuntimeError("Could not record verification notification")
        self._record_success("notification")

    def _record_failure(self, stage: str, error: Exception) -> None:
        self._errors[stage] += 1
        now = time.monotonic()
        if now - self._last_warning.get(stage, -TRACKER_LOG_INTERVAL) >= TRACKER_LOG_INTERVAL:
            # Do not log exception messages or owner identifiers: they can
            # contain private file paths, tokens, or WebDAV credentials.
            LOGGER.warning("tracker_failure stage=%s count=%d exception_type=%s",
                           stage, self._errors[stage], type(error).__name__)
            self._last_warning[stage] = now

    def _record_success(self, stage: str) -> None:
        self._errors[stage] = 0

    def health(self) -> dict[str, object]:
        """Admin-only diagnostic; never return job IDs, owners, URLs or exception text."""
        with self._connect() as db:
            notified = db.execute(
                "SELECT COUNT(*), MIN(created_at) FROM jobs WHERE notified = 0"
            ).fetchone()
            indexed = db.execute(
                "SELECT COUNT(*), MIN(created_at) FROM jobs WHERE index_synced = 0"
            ).fetchone()
            intents = db.execute(
                "SELECT COUNT(*), MIN(created_at) FROM submission_intents"
            ).fetchone()
        now = time.time()
        def summary(row):
            count, oldest = row
            return {
                "count": count,
                "oldest_pending_seconds": max(0, round(now - oldest)) if oldest is not None else None,
            }
        errors = dict(self._errors)
        return {
            "status": "degraded" if any(count >= TRACKER_FAILURE_THRESHOLD for count in errors.values()) else "ready",
            "pending_notifications": summary(notified),
            "pending_search_index": summary(indexed),
            "unreconciled_submissions": summary(intents),
            "consecutive_failures": errors,
            "failure_threshold": TRACKER_FAILURE_THRESHOLD,
        }

    async def tick(self, core_get: CoreGet) -> None:
        for job_id, owner_id in self.pending():
            stage = "core"
            try:
                job = await core_get(job_id)
                self._record_success("core")
                if job.get("owner_id") != owner_id:
                    continue
                stage = "notification"
                await self._sync_wait_notification(job_id, owner_id, job)
                if job.get("status") not in TERMINAL_STATES:
                    continue
                notified, indexed = self.flags(job_id)
                if notified and indexed:
                    continue
                nc = AsyncNextcloudApp(user=owner_id)
                if not notified:
                    stage = "notification"
                    subject, message = delivery_notification(job)
                    key = "notify_finished" if job["status"] in ("completed", "skipped") else "notify_failed"
                    # Failed preference reads must not bypass an opt-out.
                    choice = await nc.preferences_ex.get_value(key, "1")
                    # A collision skip must never be silent even when normal
                    # finished-download notifications are disabled.
                    skipped = job["status"] == "skipped" or any(
                        isinstance(item, dict) and item.get("skipped") is True
                        for item in job.get("output_files") or []
                    )
                    if choice != "0" or skipped:
                        await nc.notifications.create(
                            subject=subject,
                            message=message,
                            link=native_notification_link(job, owner_id),
                        )
                    # Notification is durable once published (or opted out).
                    self.mark(job_id)
                    self._record_success("notification")
                if not indexed:
                    stage = "index"
                    # Retry indexing without duplicating native notifications.
                    # A finished download marks onboarding even when the user
                    # has not opened the history page.
                    await update_index(nc, owner_id, [job])
                    await reconcile_first_verified(nc, owner_id, [job])
                    self.mark_indexed(job_id)
                    self._record_success("index")
            except Exception as error:
                # The failing stage stays pending; other jobs and stages continue.
                self._record_failure(stage, error)
                continue

    async def monitor(self, core_get: CoreGet, seconds: float = 8.0, core_find=None) -> None:
        while True:
            try:
                if core_find is not None:
                    await self.reconcile_intents(core_find)
                await self.tick(core_get)
                self._record_success("monitor")
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self._record_failure("monitor", error)
            await asyncio.sleep(seconds)
