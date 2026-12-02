"""Sanitized diagnostic summary for the disposable AppAPI acceptance workflow.

No raw URLs, messages, traces, headers, users, payloads or credentials leave
this parser. Request identifiers are hashed solely to correlate browser and
Nextcloud records. This is diagnostic evidence, not a root-cause classifier.
"""
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from time import monotonic
from urllib.parse import urlsplit

PROXY_PREFIX = "/apps/app_api/proxy/downloader-server-nextcloud/user/api/"
PROXY_ROUTES = ("cookies", "jobs", "me", "settings")
EXAPP_WARNING = "Error during request to ExApp downloader-server-nextcloud:"
CLASSES = {
    "GuzzleHttp\\Exception\\ConnectException",
    "GuzzleHttp\\Exception\\RequestException",
    "GuzzleHttp\\Exception\\TransferException",
    "RuntimeException",
    "Exception",
    "OCP\\Http\\Client\\LocalServerException",
}


def request_key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", value):
        return None
    return hashlib.sha256(value.encode("ascii")).hexdigest()[:16]


def proxy_route(url):
    """Match only the four exact historical routes; never return URL/query text."""
    if not isinstance(url, str):
        return None
    try:
        path = urlsplit(url).path
    except ValueError:
        return None
    if path.startswith("/index.php/"):
        path = path[len("/index.php"):]
    return next((name for name in PROXY_ROUTES if path == PROXY_PREFIX + name), None)


class BrowserTrace:
    """Observe GET lifecycle; a failed/aborted request need not have server headers.

    Local sequence numbers are not server IDs. Only a matching hashed response
    ID provides exact correlation. Timing and phase alone never prove causation.
    No raw request data, response body, or raw identifier is emitted.
    """

    def __init__(self, emit=None):
        self.emit = emit or (lambda row: print(
            "APPAPI_BROWSER", json.dumps(row, sort_keys=True), flush=True))
        self.phase = "startup"
        self.pending = {}
        self.sequence = 0

    def attach(self, page):
        page.on("request", self.started)
        page.on("response", self.response)
        page.on("requestfinished", self.finished)
        page.on("requestfailed", self.failed)
        # Chromium CDP reports whether each real proxy response came from
        # disk cache, service worker, or prefetch. Never emit URL/query/header
        # values except a small explicit cache metadata allowlist.
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.send("Network.enable")
        self.cdp.on("Network.responseReceived", self.cache_provenance)

    def cache_provenance(self, event):
        response = event.get("response") if isinstance(event, dict) else None
        if not isinstance(response, dict) or proxy_route(response.get("url")) is None:
            return
        headers = response.get("headers")
        headers = headers if isinstance(headers, dict) else {}
        safe_headers = {}
        for name in ("cache-control", "age", "expires", "pragma", "date", "vary", "content-type"):
            value = next((v for k, v in headers.items() if str(k).lower() == name), None)
            if isinstance(value, str) and len(value) <= 256 and "\\r" not in value and "\\n" not in value:
                safe_headers[name] = value
        self.emit({
            "event": "cache-provenance",
            "route": proxy_route(response.get("url")),
            "status": response.get("status") if isinstance(response.get("status"), int) else None,
            "mime_type": response.get("mimeType") if isinstance(response.get("mimeType"), str) and len(response.get("mimeType")) <= 128 else None,
            "request": request_key(headers.get("x-request-id")),
            "from_disk_cache": response.get("fromDiskCache") is True,
            "from_service_worker": response.get("fromServiceWorker") is True,
            "from_prefetch_cache": response.get("fromPrefetchCache") is True,
            "cache_headers": safe_headers,
        })

    def started(self, request):
        route = proxy_route(request.url)
        if request.method != "GET" or route is None:
            return
        self.sequence += 1
        self.pending[request] = ({
            "route": route, "sequence": self.sequence, "phase": self.phase,
            "started": datetime.now(timezone.utc).isoformat(),
            "http_status": None, "request": None,
        }, monotonic())

    def response(self, response):
        if response.request not in self.pending:
            return
        row, _ = self.pending[response.request]
        row["http_status"] = response.status
        row["request"] = request_key(response.headers.get("x-request-id"))

    def _terminal(self, request, outcome, reason=None):
        item = self.pending.pop(request, None)
        if item is None:
            return
        row, start = item
        row.update(outcome=outcome, transport=reason,
                   ended=datetime.now(timezone.utc).isoformat(),
                   elapsed_ms=round((monotonic() - start) * 1000))
        self.emit(row)

    def finished(self, request):
        self._terminal(request, "finished")

    def failed(self, request):
        reason = re.fullmatch(r"net::ERR_[A-Z0-9_]+", request.failure or "")
        category = reason.group(0) if reason else "unclassified"
        self._terminal(request, "aborted" if category == "net::ERR_ABORTED" else "failed", category)


def summarize(record):
    if not isinstance(record, dict):
        return None
    app = record.get("app")
    route = proxy_route(record.get("url"))
    message = record.get("message")
    message = message if isinstance(message, str) else ""
    warning = message.startswith(EXAPP_WARNING)
    if not (app == "downloader_bridge" or route or (app == "app_api" and warning)):
        return None
    exception = record.get("exception")
    exception = exception if isinstance(exception, dict) else {}
    cls = exception.get("Exception")
    cls = cls if isinstance(cls, str) and cls in CLASSES else "other" if cls else None
    code = None
    if warning or route:
        for value in (message, exception.get("Message")):
            match = re.search(r"\bcURL error (\d{1,2})\b", value) if isinstance(value, str) else None
            if match:
                code = int(match.group(1))
                break
    timestamp = None
    try:
        timestamp = datetime.fromisoformat(record.get("time", "")).isoformat()
    except (ValueError, TypeError):
        pass
    method = record.get("method")
    return {
        "source": "bridge" if app == "downloader_bridge" else "appapi",
        "route": route or "other",
        "method": method if method in ("GET", "PUT", "POST", "DELETE") else "other",
        "time": timestamp,
        "request": request_key(record.get("reqId")),
        "exception": cls,
        "curl_code": code,
        "exapp_warning": warning,
    }


def main():
    matched = malformed = 0
    for line in sys.stdin:
        try:
            record = json.loads(line)
        except (ValueError, TypeError):
            malformed += 1
            continue
        result = summarize(record)
        if result is not None:
            matched += 1
            print("APPAPI_DIAGNOSTIC", json.dumps(result, sort_keys=True))
    print(f"APPAPI_DIAGNOSTIC_SUMMARY matched={matched} malformed={malformed}")


if __name__ == "__main__":
    main()
