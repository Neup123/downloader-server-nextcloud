#!/bin/sh
# HaRP integration contract: https://docs.nextcloud.com/server/latest/developer_manual/exapp_development/development_overview/ExAppHarpIntegration.html
# Keep the application and FRP process unprivileged. Never print tunnel credentials.
set -eu
# HaRP starts the container temporarily BEFORE installing certificates.
# Keep that bootstrap alive, without starting the app or opening a tunnel.
# Its installer stops this instance and starts it again after copying certs.
if [ "$(id -u)" = 0 ] && [ -n "${HP_SHARED_KEY:-}" ]; then
    for cert in client.crt client.key ca.crt; do
        if [ ! -s "/certs/frp/$cert" ]; then
            echo "HARP_CERT_BOOTSTRAP_WAIT"
            exec sleep infinity
        fi
    done
fi
if [ "$(id -u)" = 0 ]; then
    # AppAPI has installed certificates before the final startup.
    chown -R exapp:exapp /certs/frp
    chmod 0700 /certs/frp
    chmod 0600 /certs/frp/* 2>/dev/null || true
    exec gosu exapp "$0" "$@"
fi
if [ -n "${HP_SHARED_KEY:-}" ]; then
    # Use the SDK's default Unix socket. Fail closed if TLS material is absent.
    for cert in client.crt client.key ca.crt; do
        test -s "/certs/frp/$cert" || { echo "HaRP TLS certificate missing: $cert" >&2; exit 1; }
    done
    python - <<'PY'
import json
import os
from pathlib import Path
q = json.dumps
config = (
    "serverAddr = " + q(os.environ["HP_FRP_ADDRESS"]) + "\n"
    "serverPort = " + str(int(os.environ["HP_FRP_PORT"])) + "\n"
    "loginFailExit = false\n"
    "transport.tls.enable = true\n"
    'transport.tls.certFile = "/certs/frp/client.crt"\n'
    'transport.tls.keyFile = "/certs/frp/client.key"\n'
    'transport.tls.trustedCaFile = "/certs/frp/ca.crt"\n'
    'transport.tls.serverName = "harp.nc"\n'
    "metadatas.token = " + q(os.environ["HP_SHARED_KEY"]) + "\n"
    "[[proxies]]\nremotePort = " + str(int(os.environ["APP_PORT"])) + "\n"
    'type = "tcp"\nname = ' + q(os.environ["APP_ID"]) + "\n"
    '[proxies.plugin]\ntype = "unix_domain_socket"\n'
    "unixPath = " + q(os.environ.get("HP_EXAPP_SOCK", "/tmp/exapp.sock")) + "\n"
)
Path("/frpc.toml").write_text(config)
PY
    frpc -c /frpc.toml &
fi
exec "$@"
