#!/bin/sh
# Download one reviewed model, without giving the inference runtime egress.
set -eu
echo 'Die lokale KI ist experimentell. Verwende in der Demo nur synthetische Belege.'
cd "$(dirname "$0")/.."
MODEL_NAME="${1:-qwen3.5:2b}"
case "$MODEL_NAME" in qwen3.5:2b|qwen3.5:4b|qwen3.5:9b) ;; *) echo 'Supported models: qwen3.5:2b, qwen3.5:4b, qwen3.5:9b' >&2; exit 2;; esac
compose() { docker compose --env-file .local/compose.env -f compose.local.yml "$@"; }
compose stop ollama ai
trap 'compose stop ollama-install >/dev/null' EXIT INT TERM
compose --profile llm-install up -d --build ollama-install
attempt=0
until compose exec -T ollama-install ollama list >/dev/null 2>&1; do
    attempt=$((attempt + 1)); [ "$attempt" -lt 30 ] || exit 1
    sleep 1
done
compose exec -T ollama-install ollama pull "$MODEL_NAME"
compose exec -T ollama-install sh -c 'chmod -R a+rX /models'
compose stop ollama-install
compose --profile llm up -d --build ollama ai
printf '%s\n' 'Modell installiert. Unter Administration → Lokale KI testen und bei Bedarf aktivieren.'
