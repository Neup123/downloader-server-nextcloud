# Thin Nextcloud ExApp: the core downloader runs in its own container.
FROM node:22-alpine@sha256:fe4f6d74e20370acb04ad889077d14d0f64a9c8ea6a42bc60cddf1e844699914 AS web-build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm test && npm run build -- --mode nextcloud

FROM python:3.13-slim-trixie@sha256:09a17cad02668ae61ece136b4fd36ac3849e14f670ebedb637ea3e15580525bc AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=9080 \
    PYTHONPATH=/app
RUN groupadd --system --gid 10001 exapp \
    && useradd --system --uid 10001 --gid exapp --home-dir /app --no-log-init exapp \
    && mkdir -p /app/nextcloud_exapp /nc_app_downloader-server-nextcloud_data \
    && chown exapp:exapp /nc_app_downloader-server-nextcloud_data
WORKDIR /app
COPY nextcloud_exapp/requirements.lock /app/requirements.lock
COPY nextcloud_exapp/requirements.hashed.lock /app/requirements.hashed.lock
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r /app/requirements.hashed.lock --no-compile
# The Core job-state vocabulary is generated into the standalone ExApp's
# small Python leaf module at source review time and checked for parity in CI.
# Never copy any Core service source into this independently deployed image.
COPY nextcloud_exapp/*.py /app/nextcloud_exapp/
COPY bridge/src/content-routes.contract.json /app/nextcloud_exapp/
RUN python -c "from nextcloud_exapp.job_state_contract import TERMINAL_STATES; assert TERMINAL_STATES"
COPY --from=web-build /web/dist/ /app/nextcloud_exapp/dist/
# HaRP's installer copies TLS credentials and runs CA setup using the
# image's default user. Only that setup is privileged; app and tunnel run as exapp.
ARG FRP_VERSION=0.71.1
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates gosu && rm -rf /var/lib/apt/lists/* \
    && case "$(dpkg --print-architecture)" in \
         amd64) arch=amd64; checksum=1d9875210972a5d1a62b2dc4c48df45ab0af05d3ca1b5e494a014428259df803 ;; \
         arm64) arch=arm64; checksum=8edf590b0c396fa42f9c147121a76af83cfc2002b08f5aef0ea1008c43482019 ;; \
         *) exit 1 ;; \
       esac \
    && archive="frp_${FRP_VERSION}_linux_${arch}" \
    && curl --fail --silent --show-error --location --max-time 120 "https://github.com/fatedier/frp/releases/download/v${FRP_VERSION}/${archive}.tar.gz" -o /tmp/frp.tar.gz \
    && echo "$checksum  /tmp/frp.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/frp.tar.gz -C /tmp "$archive/frpc" \
    && install -m 0755 "/tmp/$archive/frpc" /usr/local/bin/frpc \
    && rm -rf /tmp/frp.tar.gz "/tmp/$archive" \
    && install -d -m 0700 -o exapp -g exapp /certs/frp \
    && install -m 0600 -o exapp -g exapp /dev/null /frpc.toml
COPY nextcloud_exapp/harp-entrypoint.sh /usr/local/bin/harp-entrypoint
RUN chmod 0755 /usr/local/bin/harp-entrypoint
ENTRYPOINT ["/usr/local/bin/harp-entrypoint"]
EXPOSE 9080
# AppAPI performs authenticated /heartbeat probes; an unauthenticated Docker
# curl probe would incorrectly mark the secured ExApp unhealthy.
HEALTHCHECK NONE
CMD ["python", "-m", "nextcloud_exapp.main"]
