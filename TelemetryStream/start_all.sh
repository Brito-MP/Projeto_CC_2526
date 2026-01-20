#!/bin/bash
# ==========================================================
# Script: start_all.sh
# Descrição: Inicia todos os satélites, o servidor MotherShip
#            e os clientes Rover, abrindo terminais dedicados
#            DENTRO dos nós (via vcmd -- xterm).
# ==========================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -d "/volume/TP2_CC/TelemetryStream" ]; then
  BASE_DIR="/volume/TP2_CC/TelemetryStream"
else
  BASE_DIR="$SCRIPT_DIR"
fi
PROJECT_ROOT="$(cd "$BASE_DIR/.." && pwd)"
OBS_API_DIR="$PROJECT_ROOT/ObservationAPI"
GC_DIR="$PROJECT_ROOT/GroundControl"

# Detectar sessão CORE (mais recente, formato /tmp/pycore.<id>)
SESSION_PATH=$(ls -td /tmp/pycore.[0-9]* 2>/dev/null | head -n 1)
if [ -z "$SESSION_PATH" ]; then
  echo "[ERRO] Nenhuma sessão CORE encontrada em /tmp/pycore.<id>"
  exit 1
fi
SESSION_ID=${SESSION_PATH##*.}
echo "[INFO] Sessão CORE ativa: $SESSION_PATH"

# Diretório central para logs acessível a partir do host (/tmp/pycore.X/logs)
LOG_DIR="$SESSION_PATH/logs"
mkdir -p "$LOG_DIR"
OBS_STORE_PATH="${OBS_STORE_PATH:-$LOG_DIR/obs_store.json}"
export OBS_STORE_PATH
OBS_API_URL="${OBS_API_URL:-http://172.16.1.1:8000}"

# Função para aguardar até o socket do nó estar pronto
wait_for_node() {
    local node=$1
    local timeout=20
    local waited=0
    local node_path="$SESSION_PATH/$node"
    while [ ! -S "$node_path" ]; do
        sleep 1
        waited=$((waited + 1))
        if [ $waited -ge $timeout ]; then
            echo "[WARN] Timeout à espera do nó: $node"
            return 1
        fi
    done
    echo "[OK] Nó $node disponível."
    return 0
}

start_obs_api() {
    local port="${OBS_API_PORT:-8000}"
    wait_for_node "MotherShip"
    if [ ! -S "$SESSION_PATH/MotherShip" ]; then
        echo "[WARN] Nó MotherShip não encontrado; não foi possível iniciar Observation API."
        return
    fi
    local log_file="$LOG_DIR/ObservationAPI.log"
    if vcmd -c "$SESSION_PATH/MotherShip" -- pgrep -f "ObservationAPI/api_server.py" >/dev/null 2>&1; then
        echo "[INFO] Observation API já em execução."
        return
    fi
    echo "[INIT] A iniciar Observation API (porta $port)..."
    vcmd -c "$SESSION_PATH/MotherShip" -- bash -c "cd \"$OBS_API_DIR\" && PYTHONPATH=\"$PROJECT_ROOT:$PYTHONPATH\" OBS_STORE_PATH=\"$OBS_STORE_PATH\" OBS_API_HOST=0.0.0.0 OBS_API_PORT=\"$port\" python3 api_server.py" \
        > "$log_file" 2>&1 &
    echo "[OK] Observation API (log: $log_file)"
}

start_ground_control() {
    wait_for_node "GroundControl"
    if [ ! -S "$SESSION_PATH/GroundControl" ]; then
        echo "[WARN] Nó GroundControl não encontrado."
        return
    fi
    if [ ! -d "$GC_DIR" ]; then
        echo "[WARN] Diretório GroundControl não encontrado em $GC_DIR."
        return
    fi
    if vcmd -c "$SESSION_PATH/GroundControl" -- pgrep -f "GroundControl/client_cli.py" >/dev/null 2>&1; then
        echo "[INFO] GroundControl já em execução; não será iniciado outro terminal."
        return
    fi
    echo "[INIT] A abrir terminal GroundControl (cliente da Observation API)..."
    vcmd -c "$SESSION_PATH/GroundControl" -- xterm -T "GroundControl" -hold -e "OBS_API_URL='$OBS_API_URL' python3 '$GC_DIR/client_cli.py' --watch 5" &
    echo "[OK] GroundControl iniciado (consulta periódica à API)."
}

# 1️⃣ Iniciar satélites (sem terminais)
echo "[INIT] A iniciar todos os satélites..."
for SAT in Satellite{1..10} SatelliteGC; do
    wait_for_node "$SAT"
    if [ -S "$SESSION_PATH/$SAT" ]; then
        echo "[INIT] A iniciar $SAT ..."
        vcmd -c "$SESSION_PATH/$SAT" -- bash -c "cd $BASE_DIR && python3 satellite_node.py $SAT" \
            > "$LOG_DIR/$SAT.log" 2>&1 &
        echo "[OK] $SAT iniciado (log: $LOG_DIR/$SAT.log)"
    else
        echo "[WARN] $SAT não encontrado."
    fi
done

# 2️⃣ Pausa para estabilidade
sleep 3

# 3️⃣ Abrir terminal e iniciar servidor MotherShip
if [ -S "$SESSION_PATH/MotherShip" ]; then
    echo "[INIT] A iniciar servidor MotherShip em terminal..."
    vcmd -c "$SESSION_PATH/MotherShip" -- xterm -T "MotherShip Server" -hold -e "OBS_STORE_PATH=$OBS_STORE_PATH python3 $BASE_DIR/server_mothership.py" &
    echo "[OK] Servidor MotherShip iniciado (terminal aberto)."
else
    echo "[WARN] Nó MotherShip não encontrado."
fi

# 4️⃣ Abrir terminais e iniciar clientes Rover
for ROVER in Rover1 Rover2 Rover3; do
    if [ -S "$SESSION_PATH/$ROVER" ]; then
        echo "[INIT] A iniciar cliente em $ROVER (com terminal)..."
        case "$ROVER" in
          Rover1) UPLINK="Satellite7" ;;
          Rover2) UPLINK="Satellite9" ;;
          Rover3) UPLINK="Satellite10" ;;
          *) UPLINK="" ;;
        esac
        EXTRA_ARGS="--rover $ROVER"
        if [ -n "$UPLINK" ]; then
          EXTRA_ARGS="$EXTRA_ARGS --uplink $UPLINK"
        fi
        vcmd -c "$SESSION_PATH/$ROVER" -- xterm -T "$ROVER Client" -hold -e "python3 $BASE_DIR/client_rover.py $EXTRA_ARGS" &
        echo "[OK] Cliente $ROVER iniciado (terminal aberto)."
    else
        echo "[WARN] Nó $ROVER não encontrado."
    fi
done

start_obs_api
start_ground_control
echo "[DONE] Todos os satélites, servidor e rovers foram lançados com sucesso."
