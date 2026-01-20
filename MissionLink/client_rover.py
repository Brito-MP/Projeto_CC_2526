import random
import socket
import subprocess
import time

from mission_state import MissionState, MissionStatus, load_state, save_state
from missionlink_format import decode_missionlink_bytes, encode_missionlink_bytes
from reliabilityUDP import ReliableUDPSocket

SERVER_IP, SERVER_PORT = "10.0.6.20", 5005  # ajusta ao teu CORE


def timestamp_hhmm() -> int:
    """Converte o tempo real para HHMM simulado (8 min = 24h) para colocar no payload."""
    seconds_per_block = 8 * 60
    seconds_into_block = int(time.time()) % seconds_per_block
    simulated_seconds = int(seconds_into_block * (24 * 3600 / seconds_per_block))
    sim_hour = simulated_seconds // 3600
    sim_min = (simulated_seconds % 3600) // 60
    ts = sim_hour * 100 + sim_min
    return max(0, min(2359, ts))


def now_seconds() -> float:
    """Epoch seconds para controlo de intervalo de envio."""
    return time.time()


def get_local_hostname():
    return socket.gethostname()


ROVER_ID = get_local_hostname()
_rng = random.SystemRandom()


def initial_seq():
    return _rng.randint(1, 2**31 - 1)


def get_gateway_ip():
    try:
        result = subprocess.check_output("ip route show", shell=True).decode()
        for line in result.splitlines():
            if line.startswith("default via"):
                return line.split()[2]
    except Exception:
        pass
    return None


def ml_send(ru, addr, data):
    payload = encode_missionlink_bytes(data)  # bytes
    return ru.send_with_retry(payload, addr, data["seq"])


def request_mission(ru, dest_addr, seq):
    req = {
        "seq": seq,
        "type": "MISSION",
        "mission_id": "",
        "rover_id": ROVER_ID,
        "command": "REQUEST_MISSION",
        "parameters": {},
        "duration": 0,
        "updates": 0,
        "requires_ack": True,
        "seq_ack": "",
        "timestamp": timestamp_hhmm(),
    }
    ok = ml_send(ru, dest_addr, req)
    print(f"[REQUEST_MISSION enviado={ok}]")


def wait_for_assignment(ru, dest_addr, seq, request_interval_s: int = 15):
    """Bloqueia até receber um ASSIGN; reenvia REQUEST_MISSION periodicamente."""
    last_request = time.time()
    current_seq = seq
    while True:
        now = time.time()
        if now - last_request >= request_interval_s:
            current_seq += 1
            request_mission(ru, dest_addr, current_seq)
            last_request = now

        raw, from_addr = ru.recv_any()
        if raw is None:
            continue
        # Ignora ACKs que escapem do ciclo de retry
        if raw.startswith(b"ACK:"):
            continue
        try:
            decoded = decode_missionlink_bytes(raw)
        except Exception:
            # Pacote estranho ou truncado; ignora e continua
            continue
        in_seq = decoded.get("seq", 0)
        ru.send_ack(from_addr, in_seq)
        if ru.is_duplicate(from_addr, in_seq):
            continue

        cmds = decoded.get("commands") or []
        if decoded.get("type") == "MISSION" and cmds:
            mission = MissionState.from_assignment_message(decoded)
            save_state(mission)
            print(f"[ASSIGN recebido de {from_addr}] mission={mission.mission_id} cmds={cmds}")
            return mission, in_seq, current_seq


def run_updates(ru, dest_addr, seq: int) -> int:
    """Envia UPDATEs periódicos usando progresso atualizado pela telemetria.

    Devolve o último seq usado, para permitir pedir nova missão após conclusão.
    """
    last_sent = 0.0
    consecutive_failures = 0
    while True:
        mission = load_state(ROVER_ID)
        if mission is None:
            time.sleep(1)
            continue

        ts_hhmm = timestamp_hhmm()
        ts_sec = now_seconds()
        if mission.is_finished:
            seq += 1
            update = mission.as_update(seq, timestamp=ts_hhmm)
            ml_send(ru, dest_addr, update)
            print(f"[MISSION] concluída {mission.mission_id}")
            save_state(mission)
            return seq

        step = mission.active_step
        interval = step.update_interval_s if step else 30
        if (ts_sec - last_sent) >= interval:
            seq += 1
            update = mission.as_update(seq, timestamp=ts_hhmm)
            ok = ml_send(ru, dest_addr, update)
            if ok:
                save_state(mission)
                last_sent = ts_sec
                consecutive_failures = 0
                print(f"[UPDATE enviado] progress={update['parameters']['progress']} seq={seq}")
            else:
                # Log para perceber falhas de envio
                print(f"[WARN] Falha no envio de UPDATE seq={seq} (sem ACK); irá tentar de novo no próximo ciclo")
                consecutive_failures += 1
                # Se falhar repetidamente, refresca o gateway e volta a tentar
                if consecutive_failures >= 5:
                    refreshed = get_gateway_ip()
                    if refreshed:
                        dest_addr = (refreshed, dest_addr[1])
                        print(f"[INFO] Gateway refrescado após falhas consecutivas, novo destino {dest_addr}")
                    consecutive_failures = 0
        time.sleep(1)


def main():
    ru = ReliableUDPSocket()

    sat_ip = get_gateway_ip()
    if sat_ip is None:
        dest_addr = (SERVER_IP, SERVER_PORT)
        print(f"[WARN] não foi possível obter o gateway; usando SERVER_IP: {SERVER_IP}:{SERVER_PORT}")
    else:
        dest_addr = (sat_ip, SERVER_PORT)
        print(f"[INFO] usando gateway (satélite) {sat_ip}:{SERVER_PORT}")

    seq = initial_seq()

    while True:
        mission = load_state(ROVER_ID)
        if mission and not mission.is_finished:
            print(f"[RESTORE] missão em curso: {mission.mission_id} ({mission.overall_progress}% concluído)")
        else:
            mission = None
            seq += 1
            request_mission(ru, dest_addr, seq)
            mission, received_seq, last_request_seq = wait_for_assignment(ru, dest_addr, seq)
            seq = max(seq, received_seq, last_request_seq)

        seq = run_updates(ru, dest_addr, seq)
        # Após concluir uma missão, permite um compasso de espera antes de pedir outra
        idle_pause = random.randint(20, 90)
        print(f"[IDLE] Rover sem missão durante {idle_pause}s antes de pedir nova.")
        time.sleep(idle_pause)


if __name__ == "__main__":
    main()
