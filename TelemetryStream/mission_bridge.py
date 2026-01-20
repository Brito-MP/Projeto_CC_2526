import math
import os
import sys
from pathlib import Path
from typing import Dict, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

# Importa modelos de missão do MissionLink
from MissionLink.mission_state import (
    MissionState,
    MissionStatus,
    MissionStep,
    load_state,
    save_state,
)
from MissionLink.missionlink_format import Commands
from RoverData.Rover import Rover, _wrap_angle
from TelemetryStream.telemetry_format import RoverStatus


def _target_from_step(step: MissionStep, rover: Rover) -> Dict[str, float]:
    params = step.parameters or {}
    position = params.get("position") or {}
    if step.command == Commands.RETURN_BASE.value:
        return {"r": rover.r, "theta": 0.0, "phi": 0.0}
    return {
        "r": float(position.get("r", rover.r)),
        "theta": float(position.get("theta", rover.theta)),
        "phi": float(position.get("phi", rover.phi)),
    }


def heading_to_target(rover: Rover, target: Dict[str, float]) -> float:
    """Calcula heading (graus) na direção do alvo, usado para guiamento."""
    delta_theta = target["theta"] - rover.theta  # norte-sul
    delta_phi = target["phi"] - rover.phi        # este-oeste
    heading_rad = math.atan2(delta_phi, delta_theta)
    return math.degrees(heading_rad)


def distance_to_target(rover: Rover, target: Dict[str, float]) -> float:
    """Distância simplificada no plano theta/phi."""
    delta_theta = target["theta"] - rover.theta
    delta_phi = target["phi"] - rover.phi
    return math.sqrt(delta_theta ** 2 + delta_phi ** 2)


def _time_progress(step: MissionStep, delta: float, required: float):
    """Atualiza progresso baseado em tempo real (delta) em segundos."""
    if step.is_complete:
        return
    step.elapsed_s += delta
    if required > 0:
        step.progress = min(100.0, round((step.elapsed_s / required) * 100.0, 1))
    else:
        step.progress = 100.0


def apply_mission_to_rover(rover: Rover, mission: MissionState) -> None:
    """Atualiza o rover e a missão com base no comando ativo."""
    step = mission.active_step
    if not step:
        rover.simulate_step()
        return

    # De noite, o rover apenas aquece/carrega e a missão fica em PAUSED
    if not rover.is_daytime():
        rover.simulate_step(forced_status=RoverStatus.HEATING)
        mission.status = MissionStatus.PAUSED
        return
    # Retoma para ACTIVE quando volta o dia
    if mission.status == MissionStatus.PAUSED and not mission.is_finished:
        mission.status = MissionStatus.ACTIVE

    cmd = step.command
    delta_t = 0

    if cmd in (Commands.MOVE_TO.value, Commands.RETURN_BASE.value):
        target = _target_from_step(step, rover)
        heading = heading_to_target(rover, target)
        distance_before = distance_to_target(rover, target)
        # Reduz drasticamente a velocidade perto do alvo para evitar overshoot
        if distance_before <= .0:
            speed_target = max(0.1, min(1.0, distance_before * 0.2))
        else:
            speed_target = min(4.0, distance_before * 1.0)
        delta_t = rover.simulate_step(
            forced_status=RoverStatus.MOVING,
            forced_heading=heading,
            forced_speed_target=speed_target,
        )
        distance = distance_to_target(rover, target)
        step.update_progress_from_distance(distance)
        # Ao chegar perto o suficiente, fixa posição exatamente no alvo
        if distance <= 1.0:
            rover.theta = target["theta"]
            rover.phi = target["phi"]
            rover.speed_mps = 0.0
            step.progress = 100.0
    elif cmd == Commands.SCAN_AREA.value:
        delta_t = rover.simulate_step(forced_status=RoverStatus.SCANNING)
        _time_progress(step, delta_t, 80.0)
    elif cmd == Commands.COLLECT_SAMPLE.value:
        delta_t = rover.simulate_step(forced_status=RoverStatus.SAMPLING)
        _time_progress(step, delta_t, 120.0)
    elif cmd == Commands.SELF_CHECK.value:
        delta_t = rover.simulate_step(forced_status=RoverStatus.IDLE)
        _time_progress(step, delta_t, 40.0)
    elif cmd == Commands.DEPLOY_SENSOR.value:
        delta_t = rover.simulate_step(forced_status=RoverStatus.IDLE)
        _time_progress(step, delta_t, 20.0)
    elif cmd == Commands.REPORT_WEATHER.value:
        delta_t = rover.simulate_step(forced_status=RoverStatus.IDLE)
        _time_progress(step, delta_t, 80.0)
    elif cmd == Commands.REPORT_DATA.value:
        delta_t = rover.simulate_step(forced_status=RoverStatus.IDLE)
        _time_progress(step, delta_t, 20.0)
    elif cmd == Commands.CHECK_ROVER.value:
        delta_t = rover.simulate_step(forced_status=RoverStatus.MOVING)
        _time_progress(step, delta_t, 60.0)
    elif cmd == Commands.REPORT_STATUS.value:
        delta_t = rover.simulate_step(forced_status=RoverStatus.IDLE)
        step.progress = 100.0
    else:
        delta_t = rover.simulate_step()

    # Avança a máquina de estados e controla envio de UPDATE
    mission.tick(rover.timestamp)


def load_active_mission(rover_id: str) -> Optional[MissionState]:
    mission = load_state(rover_id)
    if mission and mission.is_finished:
        return None
    return mission


def persist_mission(mission: MissionState) -> None:
    save_state(mission)
