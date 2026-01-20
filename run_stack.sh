#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

STACK="telemetry"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --stack|-s) STACK="$2"; shift 2 ;;
    *) echo "Uso: $0 --stack telemetry|missionlink"; exit 1 ;;
  esac
done

case "$STACK" in
  telemetry)   bash "$SCRIPT_DIR/TelemetryStream/start_all.sh" ;;
  missionlink) bash "$SCRIPT_DIR/MissionLink/start_all.sh" ;;
  both|all)    bash "$SCRIPT_DIR/TelemetryStream/start_all.sh" && bash "$SCRIPT_DIR/MissionLink/start_all.sh" ;;
  *) echo "Stack desconhecida"; exit 2 ;;
esac

OBS_API_URL="${OBS_API_URL:-http://172.16.1.1:8000}"
GC_WEB_HOST="${GC_WEB_HOST:-0.0.0.0}"
GC_WEB_PORT="${GC_WEB_PORT:-8050}"
GC_REFRESH_SECS="${GC_REFRESH_SECS:-5}"
GC_WEB_OPEN="${GC_WEB_OPEN:-1}"
GC_WEB_LOG="${GC_WEB_LOG:-/tmp/gc_client_web.log}"

# Determina melhor URL para aceder a partir do host (dentro do container)
if [[ -n "${GC_WEB_URL:-}" ]]; then
  BROWSER_URL="$GC_WEB_URL"
else
  HOST_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
  if [[ -n "$HOST_IP" ]]; then
    BROWSER_URL="http://${HOST_IP}:${GC_WEB_PORT}"
  else
    BROWSER_URL="http://localhost:${GC_WEB_PORT}"
  fi
fi

CLI_ARGS=(
  --no-bootstrap
  --vcmd-proxy
  --api-url "$OBS_API_URL"
  --host "$GC_WEB_HOST"
  --port "$GC_WEB_PORT"
  --refresh "$GC_REFRESH_SECS"
  --browser-url "$BROWSER_URL"
)

echo "[GroundControl] Dashboard local em $BROWSER_URL (API via vcmd dentro do nó GroundControl)."
python3 "$SCRIPT_DIR/GroundControl/client_web.py" "${CLI_ARGS[@]}" > "$GC_WEB_LOG" 2>&1
