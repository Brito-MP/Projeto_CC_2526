import argparse
import os
import socket
import sys
import time
from pathlib import Path
from typing import Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.append(BASE_DIR)

from RoverData.Rover import Rover, RoverStatus, create_rover_by_id, load_rover_state
from mission_bridge import apply_mission_to_rover, load_active_mission, persist_mission
from telemetry_format import encode_telemetry
from CORE_Topology.network_topology import ROVER_UPLINKS, ROVER_NAME_TO_ID

ACK = b"\xAA"
NACK = b"\x00"
STATE_DIR = Path(BASE_DIR) / "RoverData" / "states"


def parse_args():
    parser = argparse.ArgumentParser(description="Cliente TelemetryStream (Rover)")
    parser.add_argument("--rover", default="Rover1", help="Identificador do rover lógico")
    parser.add_argument(
        "--rover-id",
        type=int,
        help="ID numérico a usar nas mensagens (override da opção --rover)",
    )
    parser.add_argument(
        "--uplink",
        help="Nome do satélite a usar como primeiro salto (default: primeiro disponível)",
    )
    parser.add_argument(
        "--uplink-index",
        type=int,
        default=0,
        help="Índice do satélite na lista de uplinks caso --uplink não seja usado",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=10.0,
        help="Intervalo entre mensagens de telemetria (segundos)",
    )
    return parser.parse_args()


def resolve_uplinks(rover_name: str, uplink_name: Optional[str], uplink_index: int):
    options = ROVER_UPLINKS.get(rover_name)
    if not options:
        raise ValueError(f"Rover '{rover_name}' não tem uplinks configurados.")

    if uplink_name:
        preferred = [opt for opt in options if opt["satellite"] == uplink_name]
        if not preferred:
            raise ValueError(
                f"Uplink '{uplink_name}' não encontrado para o rover {rover_name}."
            )
        remaining = [opt for opt in options if opt["satellite"] != uplink_name]
        return preferred + remaining

    if len(options) == 1:
        return options

    index = min(max(uplink_index, 0), len(options) - 1)
    return options[index:] + options[:index]


def load_initial_rover(rover_id: int) -> Rover:
    """Attempt to restore the rover state from disk before simulating."""
    state_path = STATE_DIR / f"rover_{rover_id}.bin"
    if state_path.exists():
        try:
            telemetry = load_rover_state(state_path)
            rover = Rover.from_telemetry(telemetry)
            print(f"[ROVER] Estado restaurado de {state_path}")
            return rover
        except Exception as exc:
            print(
                f"[ROVER] Falha ao restaurar estado ({exc}). "
                "A iniciar com valores padrão."
            )
    return create_rover_by_id(rover_id)


def connect(uplink_options):
    attempt = 0
    total = len(uplink_options)
    while True:
        option = uplink_options[attempt % total]
        target_ip, target_port = option["ip"], option["port"]
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.connect((target_ip, target_port))
            print(
                f"[ROVER] Ligado ao satélite {option['satellite']} "
                f"em {target_ip}:{target_port}"
            )
            return s, option
        except OSError as exc:
            print(
                f"[ROVER] Falha ligação a {option['satellite']} "
                f"({target_ip}:{target_port}): {exc}. A tentar novamente…"
            )
            time.sleep(1)
            attempt += 1


def main():
    args = parse_args()
    rover_name = args.rover
    rover_id = args.rover_id or ROVER_NAME_TO_ID.get(rover_name, 1)
    rover = load_initial_rover(rover_id)
    uplink_options = resolve_uplinks(args.rover, args.uplink, args.uplink_index)
    # Garantir que o id de missão segue o nome lógico (Rover1/2/3) por defeito
    mission_rover_id = os.environ.get("MISSION_ROVER_ID", rover_name)

    session, active_uplink = connect(uplink_options)
    ack_counter = 0
    PAUSED_packet = None

    while True:
        if PAUSED_packet is None:
            mission = load_active_mission(mission_rover_id)
            if mission:
                apply_mission_to_rover(rover, mission)
                persist_mission(mission)
            else:
                rover.status = RoverStatus.IDLE
                rover.simulate_step()

            PAUSED_packet = encode_telemetry(rover.to_telemetry())

        try:
            session.sendall(PAUSED_packet)
            ack = session.recv(1)
        except OSError as exc:
            print(f"[ROVER] Erro no envio/receção ({exc}). A reconectar…")
            session.close()
            session, active_uplink = connect(uplink_options)
            continue

        if ack == ACK:
            ack_counter += 1
            print(
                f"[ROVER] ACK #{ack_counter} confirmado pela Nave-Mãe "
                f"(via {active_uplink['satellite']})"
            )
            PAUSED_packet = None
            rover.save_state(STATE_DIR)
            time.sleep(args.interval)
        else:
            print(
                "[ROVER] ACK inválido/falha de encaminhamento — "
                "a reenviar o último pacote."
            )
            session.close()
            session, active_uplink = connect(uplink_options)
            continue


if __name__ == "__main__":
    main()
