import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from reliabilityUDP import ReliableUDPSocket
from mission_simulator import MissionLinkSimulator
from missionlink_format import decode_missionlink_bytes

try:
    from ObservationAPI import data_store
except Exception:
    data_store = None

HOST, PORT = "0.0.0.0", 5005
simulator = MissionLinkSimulator()

def main():
    ru = ReliableUDPSocket((HOST, PORT))
    print(f"[MotherShip] ML UDP on {HOST}:{PORT}")
    while True:
        raw, addr = ru.recv_any()
        if raw is None:         # <- timeout sem pacote: continua
            continue

        # decode diretamente de bytes -> dict
        try:
            decoded = decode_missionlink_bytes(raw)
        except ValueError as e:
            print(f"[WARN] Pacote inválido de {addr}: {e}; ignorado")
            continue
        except Exception as e:
            print(f"[WARN] Erro ao decodificar pacote de {addr}: {e}; ignorado")
            continue
        seq = decoded.get("seq", 0)
        ts_raw = int(decoded.get("timestamp", 0))
        if ts_raw > 2400:  # fallback se vier epoch por engano
            ts_raw = ts_raw % 2400
        hh = ts_raw // 100
        mm = ts_raw % 100
        decoded["timestamp_hhmm"] = f"{hh:02d}:{mm:02d}"
        decoded["mission_status"] = "ACTIVE"
        # Determina se é noite na hora simulada (pausa missão nesse período)
        sim_hour = ts_raw // 100
        if sim_hour < 6 or sim_hour >= 22:
            decoded["mission_status"] = "PAUSED"

        # ACK imediato
        ru.send_ack(addr, seq)

        # Duplicado? ignora
        if ru.is_duplicate(addr, seq):
            continue

        # Pedido de missão
        if decoded.get("type") == "MISSION" and "REQUEST_MISSION" in (decoded.get("commands") or []):
            rover_id = decoded.get("rover_id", "RX")
            payload, state = simulator.prepare_assignment(rover_id, seq + 1)
            out_seq = seq + 1
            if data_store:
                data_store.record_mission_state(
                    state.to_dict(),
                    source="assignment",
                    progress=state.overall_progress,
                    status="ACTIVE",
                )
            ok = ru.send_with_retry(payload, addr, out_seq)  # payload já é bytes
            summary = simulator.describe(state)
            print(f"[ASSIGN -> {addr}] enviado={ok} | {summary}")

        # Updates
        if decoded.get("type") == "UPDATE":
            simulator.record_update(decoded)
            rover = decoded.get("rover_id", "RX")
            params = decoded.get("parameters") or {}
            progress = params.get("progress")
            if progress is not None:
                if float(progress) >= 100.0:
                    decoded["mission_status"] = "COMPLETED"
                else:
                    decoded["mission_status"] = decoded.get("mission_status") or "ACTIVE"
            if data_store:
                data_store.record_mission_state(
                    decoded,
                    source="update",
                    progress=progress,
                    status=decoded.get("mission_status") or "ACTIVE",
                )
            print(f"\n[UPDATE {rover}] status={decoded['mission_status']} progresso={round(progress, 1)}% dados={decoded}")

if __name__ == "__main__":
    main()
