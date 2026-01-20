#!/usr/bin/env bash
# Wrapper para executar o teste TCP sem escrever os comandos completos.
# Use variaveis para personalizar: ROLE=server|client, HOST (se client),
# PORT, COUNT, PAYLOAD, TIMEOUT, PYTHON.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${PYTHON:-python3}"

ROLE="${ROLE:-server}"
PORT="${PORT:-5006}"
COUNT="${COUNT:-500}"
PAYLOAD="${PAYLOAD:-1024}"
TIMEOUT="${TIMEOUT:-5}"
HOST="${HOST:-}"

if [[ "${ROLE}" == "client" && -z "${HOST}" ]]; then
  echo "HOST deve ser definido para ROLE=client" >&2
  exit 1
fi

if [[ "${ROLE}" == "server" ]]; then
  exec "${PYTHON_BIN}" "${ROOT_DIR}/Tests/tcp_stream_test.py" \
    --role server \
    --bind 0.0.0.0 \
    --port "${PORT}" \
    --recv-timeout "${TIMEOUT}" \
    --serve-one
else
  exec "${PYTHON_BIN}" "${ROOT_DIR}/Tests/tcp_stream_test.py" \
    --role client \
    --host "${HOST}" \
    --port "${PORT}" \
    --count "${COUNT}" \
    --payload-size "${PAYLOAD}" \
    --recv-timeout "${TIMEOUT}"
fi
