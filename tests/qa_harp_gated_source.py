"""Bounded local HTTP source for the real-Core HaRP delivery race test."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import time
from urllib.parse import urlsplit


class SourceHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        # Only the actual generic download using curl is held. HEAD and
        # metadata/readiness requests remain available as before.
        if (urlsplit(self.path).path == "/gated.pdf"
                and self.headers.get("User-Agent", "").startswith("curl/")):
            print("QA_GATED_CURL_WAITING", flush=True)
            deadline = time.monotonic() + 90
            while not (Path(self.directory) / "release-gate").exists():
                if time.monotonic() >= deadline:
                    self.send_error(503, "Test gate was not released")
                    return
                time.sleep(0.1)
        super().do_GET()


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000),
                        partial(SourceHandler, directory="/fixture")).serve_forever()
