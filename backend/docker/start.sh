#!/bin/sh
# Starts the API, and the relay to Ollama when the assistant is switched on (docs/DOCKER.md).
set -eu
if [ -n "${FINSIGHT_OLLAMA_RELAY:-}" ]; then
    python /srv/finsight/docker/relay.py "${FINSIGHT_OLLAMA_RELAY%:*}" "${FINSIGHT_OLLAMA_RELAY##*:}" &
fi
# Only the web container can reach this port, and it always sets X-Forwarded-For itself.
exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*'
