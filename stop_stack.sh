#!/usr/bin/env bash
set -e

GC_WEB_PORT="${GC_WEB_PORT:-8050}"
GC_HOST_PORT="${GC_HOST_PORT:-$GC_WEB_PORT}"
GC_NODE_IP="${GC_NODE_IP:-172.16.2.2}"

STACK=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --stack|-s) STACK="$2"; shift 2 ;;
    --all) STACK="all"; shift ;;
    *) echo "Uso: $0 [--stack telemetry|missionlink|--all]"; exit 1 ;;
  esac
done

stop_telemetry() {
  if [[ -f "TelemetryStream/stop_all.sh" ]]; then
    echo "[STOP] TelemetryStream..."
    bash TelemetryStream/stop_all.sh
  else
    echo "[WARN] TelemetryStream/stop_all.sh não encontrado."
  fi
}

stop_missionlink() {
  if [[ -f "MissionLink/stop_all.sh" ]]; then
    echo "[STOP] MissionLink..."
    bash MissionLink/stop_all.sh
  else
    echo "[WARN] MissionLink/stop_all.sh não encontrado."
  fi
}

stop_client_web() {
  echo "[STOP] GroundControl web dashboard (porta $GC_WEB_PORT, host $GC_HOST_PORT)..."

  # Mata forward no host (socat/python) se estiver a ouvir na porta host
  if command -v fuser >/dev/null 2>&1; then
    fuser -k "${GC_HOST_PORT}/tcp" >/dev/null 2>&1 || true
  fi
  pkill -f "socat TCP-LISTEN:${GC_HOST_PORT}" >/dev/null 2>&1 || true
  pkill -f "gc_client_web_forward" >/dev/null 2>&1 || true

  # Mata client_web local (caso tenha sido arrancado fora do CORE)
  pkill -f "GroundControl/client_web.py" >/dev/null 2>&1 || true

  # Se existir sessão CORE, mata client_web dentro do nó GroundControl
  SESSION_PATH=$(ls -td /tmp/pycore.[0-9]* 2>/dev/null | head -n 1)
  if [[ -n "$SESSION_PATH" && -S "$SESSION_PATH/GroundControl" ]] && command -v vcmd >/dev/null 2>&1; then
    vcmd -c "$SESSION_PATH/GroundControl" -- pkill -f "client_web.py" >/dev/null 2>&1 || true
    vcmd -c "$SESSION_PATH/GroundControl" -- fuser -k "${GC_WEB_PORT}/tcp" >/dev/null 2>&1 || true
  fi
}

clean_logs() {
  echo "[CLEAN] A remover logs do dashboard..."
  rm -f /tmp/gc_web_forward.log /tmp/gc_deps_install.log 2>/dev/null || true
  [[ -n "$GC_WEB_LOG" ]] && rm -f "$GC_WEB_LOG" 2>/dev/null || true

  SESSION_PATH=$(ls -td /tmp/pycore.[0-9]* 2>/dev/null | head -n 1)
  if [[ -n "$SESSION_PATH" ]]; then
    rm -f "$SESSION_PATH/logs/gc_client_web.log" "$SESSION_PATH/logs/gc_web_forward.log" 2>/dev/null || true
  fi
}

case "$STACK" in
  telemetry) stop_telemetry; stop_client_web; clean_logs ;;
  missionlink) stop_missionlink; stop_client_web; clean_logs ;;
  all|"") stop_telemetry; stop_missionlink; stop_client_web; clean_logs ;;
  *) echo "Stack desconhecida"; exit 2 ;;
esac
