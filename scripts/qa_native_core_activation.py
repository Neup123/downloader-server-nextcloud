"""Actual signed AppAPI gateway -> native Core service settings acceptance."""
import base64
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = "http://nc_app_downloader-server-nextcloud:" + os.environ["EXAPP_PORT"]
CORE = "http://qa154-core:8080/api/v1/engines/"
ROUTE = "/admin/api/engines/"

def request(url, headers, payload=None):
    if payload is not None:
        headers = {**headers, "Content-Type": "application/json"}
    req = Request(url, headers=headers,
                  data=json.dumps(payload).encode() if payload is not None else None,
                  method="PUT" if payload is not None else "GET")
    with urlopen(req, timeout=60) as response:
        return json.load(response)

def signed(user, engine, mode=None):
    signature = base64.b64encode(f"{user}:{os.environ['EXAPP_SECRET']}".encode()).decode()
    return request(BASE + ROUTE + engine + "/settings",
                   {"EX-APP-ID": "downloader-server-nextcloud", "EX-APP-VERSION": "0.5.5",
                    "AUTHORIZATION-APP-API": signature},
                   None if mode is None else {"settings": {"mode": mode}})

def core(engine):
    return request(CORE + engine + "/settings", {"X-API-Key": os.environ["CORE_TOKEN"]})

def verify(mode, state):
    gateway = signed("admin", "cobalt")
    actual = core("cobalt")
    for result in (gateway, actual):
        assert result["settings"] == {"mode": mode}, result["settings"]
        assert result["state"] == state, result["state"]
    other = core("pyload")
    assert other["settings"] == {"mode": "off"} and other["state"] == "stopped"

for attempt in range(90):
    try:
        if request(BASE + "/heartbeat", {}).get("status") == "ok":
            break
    except (OSError, ValueError):
        pass
    time.sleep(1)
else:
    raise AssertionError("ExApp heartbeat unavailable")

if os.environ["PHASE"] == "start":
    verify("off", "stopped")
    assert signed("admin", "cobalt")["activation_available"] is True
    for mode in (None, "always"):
        try:
            signed("alice", "cobalt", mode)
        except HTTPError as exc:
            assert exc.code == 403, exc.code
        else:
            raise AssertionError("ordinary user reached administrator service settings")
    verify("off", "stopped")
    signed("admin", "cobalt", "always")
    verify("always", "running")
    print("SIGNED_NEXTCLOUD_NATIVE_COBALT_ACTIVATION_PASS")
else:
    signed("admin", "cobalt", "off")
    verify("off", "stopped")
    print("SIGNED_NEXTCLOUD_NATIVE_COBALT_DEACTIVATION_PASS")
