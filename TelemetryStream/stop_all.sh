#!/bin/bash
# ==========================================================
# Script: stop_all.sh
# Descrição: Encerra todos os processos Python e terminais
#            relacionados com o sistema TelemetryStream.
# ==========================================================

echo "[STOP] A encerrar todos os processos do sistema..."

# 1️⃣ Encerra os terminais xterm abertos
echo "[STOP] A fechar janelas xterm..."
pkill -f "xterm -T MotherShip"
pkill -f "xterm -T Rover"
pkill -f "xterm -T GroundControl"
sleep 1

# 2️⃣ Encerra processos Python relacionados
echo "[STOP] A terminar processos Python relevantes..."
pkill -f "server_mothership.py"
pkill -f "client_rover.py"
pkill -f "satellite_node.py"
pkill -f "GroundControl/client_cli.py"
pkill -f "ObservationAPI/api_server.py"

# 3️⃣ (Opcional) Limpar logs temporários
# Limpar logs criados na sessão CORE (ex.: /tmp/pycore.1/logs)
SESSION_ID=$(ls /tmp | grep pycore | head -n 1 | cut -d'.' -f2)
if [ -n "$SESSION_ID" ]; then
  LOG_DIR="/tmp/pycore.$SESSION_ID/logs"
  if [ -d "$LOG_DIR" ]; then
    echo "[CLEAN] A remover logs antigos em $LOG_DIR..."
    rm -f "$LOG_DIR"/Satellite*.log 2>/dev/null
  fi
fi

# 4️⃣ Verificação final
echo "[CHECK] Processos Python ativos restantes:"
ps aux | grep -E "server_mothership|client_rover|satellite_node|client_cli|api_server" | grep -v "grep" || echo "Nenhum processo ativo."

echo "[DONE] Todos os processos e terminais foram encerrados."
