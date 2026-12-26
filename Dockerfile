FROM debian:bookworm-slim

ARG APP_VERSION=1.11.5
LABEL org.opencontainers.image.title="hdsentinel-fnos" \
      org.opencontainers.image.description="Hard Disk Sentinel for Linux / fnOS: SMART, surface test, bad-sector scan, snapshots and alerts" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.source="https://github.com/Gwenliang/hdsentinel-fnos" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HDS_HOST=0.0.0.0 \
    HDS_PORT=18766 \
    HDS_DATA=/data \
    HDS_APP=/opt/hdsentinel/app \
    HDS_HOST_MOUNTINFO=/host/mountinfo

# util-linux supplies lsblk/blockdev; the bundled smartctl/HDSentinel binaries
# only need the base glibc and a few shared libraries.  Use Debian's Python
# 3.11 instead of pulling a separate python image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        libpcre2-8-0 \
        libselinux1 \
        libstdc++6 \
        python3 \
        tzdata \
        util-linux \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/hdsentinel
COPY LICENSE NOTICE.md /opt/hdsentinel/
COPY app/ /opt/hdsentinel/app/

RUN chmod 755 \
        /opt/hdsentinel/app/bin/HDSentinel \
        /opt/hdsentinel/app/bin/smartctl \
        /opt/hdsentinel/app/bin/hds-sentinel \
        /opt/hdsentinel/app/server/app.py \
        /opt/hdsentinel/app/server/cli.py \
    && mkdir -p /data /host

VOLUME ["/data"]
EXPOSE 18766

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:18766/api/health', timeout=4).read()"

ENTRYPOINT ["python3", "/opt/hdsentinel/app/server/app.py"]
CMD ["--host", "0.0.0.0", "--port", "18766", "--data", "/data", "--app", "/opt/hdsentinel/app"]
