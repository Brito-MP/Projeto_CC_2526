#!/usr/bin/env bash
# Stop dos processos MissionLink (satellite_relay, server_mothership, client_rover)

set -e

SESSION_ID=$(ls /tmp | grep pycore | head -n 1 | cut -d'.' -f2 || true)
SESSION_PATH="/tmp/pycore.$SESSION_ID"

echo "[INFO] Sessão CORE: $SESSION_PATH"

# Mata processos pelo caminho MissionLink (não toca em TelemetryStream)
PIDS=$(ps -eo pid,cmd | grep "MissionLink/" | grep "python3" | awk '{print $1}')
if [[ -z "$PIDS" ]]; then
  echo "[INFO] Nenhum processo MissionLink encontrado."
else
  echo "[INFO] A terminar PIDs: $PIDS"
  kill $PIDS || true
  sleep 1
  # Força se ainda vivos
  PIDS_LEFT=$(ps -eo pid,cmd | grep "MissionLink/" | grep "python3" | awk '{print $1}')
  if [[ -n "$PIDS_LEFT" ]]; then
    echo "[WARN] Forçando kill -9: $PIDS_LEFT"
    kill -9 $PIDS_LEFT || true
  fi
fi

# Fecha xterms de GroundControl (se existirem)
pkill -f "xterm -T GroundControl" || true
# Mata cliente GroundControl e ObservationAPI se foram iniciados por este stack
pkill -f "GroundControl/client_cli.py" || true
pkill -f "ObservationAPI/api_server.py" || true

echo "[OK] MissionLink parado (incl. GroundControl/API)."
