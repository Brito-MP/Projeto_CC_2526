#!/usr/bin/env bash
# Wrapper para executar o teste UDP sem escrever os comandos completos.
# Use variaveis para personalizar: ROLE=receiver|sender, TARGET=IP (se sender),
# PORT, COUNT, RATE, SIZE, TIMEOUT, PYTHON.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${PYTHON:-python3}"

ROLE="${ROLE:-receiver}"
PORT="${PORT:-5005}"
COUNT="${COUNT:-500}"
RATE="${RATE:-200}"
SIZE="${SIZE:-512}"
TIMEOUT="${TIMEOUT:-10}"
TARGET="${TARGET:-}"

if [[ "${ROLE}" == "sender" && -z "${TARGET}" ]]; then
  echo "TARGET deve ser definido para ROLE=sender" >&2
  exit 1
fi

if [[ "${ROLE}" == "receiver" ]]; then
  exec "${PYTHON_BIN}" "${ROOT_DIR}/Tests/udp_reliability_test.py" \
    --role receiver \
    --bind 0.0.0.0 \
    --port "${PORT}" \
    --timeout "${TIMEOUT}"
else
  exec "${PYTHON_BIN}" "${ROOT_DIR}/Tests/udp_reliability_test.py" \
    --role sender \
    --target "${TARGET}" \
    --port "${PORT}" \
    --count "${COUNT}" \
    --rate "${RATE}" \
    --packet-size "${SIZE}"
fi
