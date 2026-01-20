from __future__ import annotations

import random
import time
from pathlib import Path
from typing import Callable, Dict, Tuple
import sys

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from RoverData.Rover import MARS_RADIUS_KM, create_rover_by_id, load_rover_state
from mission_state import (
    MissionState,
    MissionStatus,
    MissionStep,
    STATE_DIR,
    load_state,
    save_state,
)
from missionlink_format import Commands, encode_missionlink_bytes

ROVER_STATE_DIR = Path(__file__).resolve().parents[1] / "RoverData" / "states"


def _random_position(rover_id: str, offset: int = 0) -> Dict[str, float]:
    seed = sum(ord(c) for c in rover_id) + offset
    rng = random.Random(seed)
    return {
        # Raio constante (planeta plano na simulação)
        "r": MARS_RADIUS_KM,
        "theta": round(rng.uniform(-120.0, 120.0), 1),
        "phi": round(rng.uniform(-180.0, 180.0), 1),
    }


def _load_peer_position(current_id: str) -> Tuple[str, Dict[str, float]]:
    # Tenta ler estados persistidos (rover_*.bin)
    if ROVER_STATE_DIR.exists():
        for path in sorted(ROVER_STATE_DIR.glob("rover_*.bin")):
            peer_id = path.stem.split("_")[-1]
            if str(peer_id) == str(current_id):
                continue
            try:
                telemetry = load_rover_state(path)
                pos = telemetry.get("position", {})
                return peer_id, {
                    # Garante raio fixo mesmo que o estado guardado tenha outro valor
                    "r": MARS_RADIUS_KM,
                    "theta": float(pos.get("theta", 0.0)),
                    "phi": float(pos.get("phi", 0.0)),
                }
            except Exception:
                continue

    # Fallback: perfis padrão
    for peer in ("1", "2", "3"):
        if str(peer) == str(current_id):
            continue
        try:
            rover_obj = create_rover_by_id(int(peer))
            return peer, {
                "r": rover_obj.r,
                "theta": rover_obj.theta,
                "phi": rover_obj.phi,
            }
        except Exception:
            continue

    return "peer", _random_position(current_id, 99)


def _mission_exploration(rover_id: str) -> Tuple[str, Tuple[MissionStep, ...]]:
    pos = _random_position(rover_id, 1)
    steps = (
        MissionStep(
            command=Commands.MOVE_TO.value,
            parameters={"position": pos},
            duration_min=4,
            update_interval_s=40,
        ),
        MissionStep(
            command=Commands.SCAN_AREA.value,
            parameters={"area": f"explore-{rover_id.lower()}"},
            duration_min=3,
            update_interval_s=60,
        ),
    )
    return "Exploration", steps


def _mission_sample_collection(rover_id: str) -> Tuple[str, Tuple[MissionStep, ...]]:
    pos = _random_position(rover_id, 2)
    steps = (
        MissionStep(
            command=Commands.MOVE_TO.value,
            parameters={"position": pos},
            duration_min=4,
            update_interval_s=45,
        ),
        MissionStep(
            command=Commands.COLLECT_SAMPLE.value,
            parameters={"sample": "regolith"},
            duration_min=3,
            update_interval_s=60,
        ),
        MissionStep(
            command=Commands.RETURN_BASE.value,
            parameters={"position": {"r": MARS_RADIUS_KM, "theta": 0.0, "phi": 0.0}},
            duration_min=3,
            update_interval_s=60,
        ),
    )
    return "SampleCollection", steps


def _mission_seismic(rover_id: str) -> Tuple[str, Tuple[MissionStep, ...]]:
    pos = _random_position(rover_id, 3)
    # Sorteio ponderado para magnitude
    roll = random.random()
    if roll < 0.80:
        magnitude = round(random.uniform(0.1, 3.9), 1)
    elif roll < 0.93:
        magnitude = round(random.uniform(4.0, 5.9), 1)
    elif roll < 0.98:
        magnitude = round(random.uniform(6.0, 7.9), 1)
    else:
        magnitude = round(random.uniform(8.0, 9.9), 1)

    steps = (
        MissionStep(
            command=Commands.MOVE_TO.value,
            parameters={"position": pos},
            duration_min=3,
            update_interval_s=40,
        ),
        MissionStep(
            command=Commands.DEPLOY_SENSOR.value,
            parameters={"duration_s": 20},
            duration_min=2,
            update_interval_s=30,
        ),
        MissionStep(
            command=Commands.REPORT_DATA.value,
            parameters={"quake_ritcher": magnitude},
            duration_min=1,
            update_interval_s=30,
        ),
    )
    return "SeismicSurvey", steps


def _mission_weather(rover_id: str) -> Tuple[str, Tuple[MissionStep, ...]]:
    pos = _random_position(rover_id, 4)
    steps = (
        MissionStep(
            command=Commands.MOVE_TO.value,
            parameters={"position": pos},
            duration_min=3,
            update_interval_s=40,
        ),
        MissionStep(
            command=Commands.REPORT_WEATHER.value,
            parameters={
                "temperature": round(random.uniform(-20.0, 25.0), 1),
                "pressure": round(random.uniform(600, 750), 1),
                "humidity": round(random.uniform(10, 60), 1),
                "wind": round(random.uniform(0, 20), 1),
                "radiation": round(random.uniform(0.1, 1.5), 2),
            },
            duration_min=2,
            update_interval_s=30,
        ),
    )
    return "WeatherCheck", steps


MISSION_BUILDERS: Tuple[Callable[[str], Tuple[str, Tuple[MissionStep, ...]]], ...] = (
    _mission_exploration,
    _mission_sample_collection,
    _mission_weather,
    _mission_seismic,
)


class MissionLinkSimulator:
    """Pequena camada utilitária para criar e guardar missões simuladas."""

    def __init__(self, state_dir: Path | None = None):
        self.state_dir = Path(state_dir) if state_dir else STATE_DIR
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def _new_state(self, rover_id: str, mission_id: str | None = None) -> MissionState:
        builder = random.choice(MISSION_BUILDERS)
        mission_name, steps = builder(rover_id)
        mission = mission_id or self._generate_mission_id()
        return MissionState(
            mission_id=mission,
            mission_name=mission_name,
            rover_id=rover_id,
            steps=list(steps),
        )

    def _generate_mission_id(self) -> str:
        counter = self._next_counter_global()
        return str(counter)

    def _next_counter_global(self) -> int:
        file_path = self.state_dir / "mission_counter_global.txt"
        try:
            current = int(file_path.read_text())
        except Exception:
            current = self._seed_counter_from_states()
        current += 1
        try:
            file_path.write_text(str(current))
        except Exception:
            pass
        return current

    def _seed_counter_from_states(self) -> int:
        """Quando não há counter persistido, baseia-se no maior mission_id gravado."""
        max_id = 0
        for file in self.state_dir.glob("mission_*.json"):
            rover_id = file.stem.replace("mission_", "")
            try:
                state = load_state(rover_id, self.state_dir)
                mid = str(state.mission_id) if state else ""
                tail = mid.split("-")[-1]
                if tail.isdigit():
                    max_id = max(max_id, int(tail))
            except Exception:
                continue
        return max_id

    def prepare_assignment(
        self, rover_id: str, seq: int, mission_id: str | None = None
    ) -> Tuple[bytes, MissionState]:
        state = load_state(rover_id, self.state_dir)
        if state is None or state.is_finished:
            state = self._new_state(rover_id, mission_id)
        else:
            state.current_step = 0
            state.status = MissionStatus.PAUSED
            state.started_at = None
            state.last_tick = None
            state.last_update_at = None
            state.elapsed_since_update = 0.0
            for step in state.steps:
                step.elapsed_s = 0.0
                step.progress = 0.0
            # Garante snapshot das tasks para futuros restauros
            if not state.original_steps:
                state.original_steps = [s.to_dict() for s in state.steps]
        save_state(state, self.state_dir)
        payload = encode_missionlink_bytes(
            state.as_assignment(seq, timestamp=int(time.time()))
        )
        return payload, state

    def record_update(self, decoded_msg: Dict) -> None:
        rover_id = decoded_msg.get("rover_id")
        if not rover_id:
            return
        params = decoded_msg.get("parameters") or {}
        progress = params.get("progress")
        if progress is None:
            return
        state = load_state(rover_id, self.state_dir)
        if state is None:
            return
        try:
            state.register_remote_progress(float(progress))
            save_state(state, self.state_dir)
        except Exception:
            pass

    def describe(self, state: MissionState) -> str:
        cmds = [step.command for step in state.steps]
        return (
            f"{state.mission_id} (rover={state.rover_id}, "
            f"steps={','.join(cmds)}, duration={state.total_duration_min}min)"
        )
