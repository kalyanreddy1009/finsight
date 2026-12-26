# The API image: Python, the locked packages and the app, run as a user without rights.
FROM python:3.12-slim AS packages
# requirements.lock is exported from uv.lock, with a hash for every package (see docs/DOCKER.md).
COPY requirements.lock /tmp/requirements.lock
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --disable-pip-version-check --require-hashes \
        --only-binary :all: -r /tmp/requirements.lock

FROM python:3.12-slim
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
# A new volume takes over the owner of these folders, so the app can write to it.
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin finsight \
    && install -d -o finsight -g finsight -m 0700 /data /data/live /data/live/docs \
    && install -d -o finsight -g finsight /backups
COPY --from=packages /opt/venv /opt/venv
COPY app /srv/finsight/app
WORKDIR /srv/finsight
USER finsight
EXPOSE 8000
# Only the web container can reach this port, and it always sets X-Forwarded-For itself.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
