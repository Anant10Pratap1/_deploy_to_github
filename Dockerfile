# Sanatan Drishti
#
# Build and run on your own PC:
#
#   docker compose up --build
#
# Then open http://localhost:8000
#
# The same image runs unchanged on a cloud host. Two things make that
# work, and both are at the bottom of this file:
#
#   * the port comes from $PORT, because hosts pick their own
#   * --proxy-headers, because behind a load balancer every request
#     otherwise looks like it came from the balancer, and the free-plan
#     quota is counted per visitor
#
# Nothing here needs a Docker Hub account. The image is built from the
# official Python base image.

FROM python:3.12-slim

# tzdata: the engine converts birth times between local time and UTC.
# curl: used by the container health check below.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata curl \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first, so a code change does not reinstall astropy.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# The sqlite file lives here. On your PC docker-compose mounts a named
# volume over it, so issued API keys and usage survive a rebuild. On a
# host without a disk attached this is ordinary container storage and
# is wiped when the service restarts - see DEPLOY.md, which says so
# plainly rather than letting you find out with a customer.
ENV DATABASE_PATH=/data/sanatan_drishti.db
RUN mkdir -p /data

# Overridden by the host. Render, Railway, Fly and Cloud Run all set
# $PORT themselves and ignore EXPOSE.
ENV PORT=8000

# Which upstream addresses may set X-Forwarded-For. Left at localhost
# nothing is trusted, which is right on your own machine. A managed
# host puts its own proxy in front of every request, so there it is set
# to "*" - the proxy is the only thing that can reach the container.
ENV FORWARDED_ALLOW_IPS=127.0.0.1

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" || exit 1

# Shell form on purpose: ${PORT} has to be expanded at start, not baked
# in at build.
CMD uvicorn api:app \
    --host 0.0.0.0 \
    --port "${PORT}" \
    --proxy-headers \
    --forwarded-allow-ips "${FORWARDED_ALLOW_IPS}"
