from __future__ import annotations

import json
import time
import sys
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, Iterable, List, Optional

try:  # Locks de ficheiro para evitar corrupção em acessos concorrentes
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.append(str(REPO_ROOT))

from RoverData.Rover import MARS_RADIUS_KM

from missionlink_format import Commands, Types

# Diretório base para persistir o estado das missões
STATE_DIR = Path(__file__).resolve().parent / "states"
STATE_DIR.mkdir(parents=True, exist_ok=True)

# Fator multiplicador para acelerar a progressão do passo (1.0 = tempo real)
PROGRESSION_MULTIPLIER = 2.0


class MissionStatus(str, Enum):
    PAUSED = "PAUSED"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass
class MissionStep:
    command: str
    parameters: Dict[str, object] = field(default_factory=dict)
    duration_min: int = 3
    update_interval_s: int = 60
    elapsed_s: float = 0.0
    progress: float = 0.0
    start_distance: Optional[float] = None

    def __post_init__(self) -> None:
        self.parameters = _normalize_position(self.parameters)

    @property
    def total_seconds(self) -> int:
        return max(1, int(self.duration_min * 60))

    @property
    def remaining_seconds(self) -> float:
        return max(0.0, self.total_seconds - self.elapsed_s)

    @property
    def is_complete(self) -> bool:
        # Completion now depende apenas do progresso reportado (externo/telemetria)
        return self.progress >= 99.999

    def consume(self, seconds: float) -> float:
        """Avança o passo alguns segundos e devolve quanto tempo foi consumido."""
        if self.is_complete:
            return 0.0
        use = max(0.0, min(seconds, self.remaining_seconds))
        # Não altera progresso; telemetria externa é responsável por atualizar.
        return use

    def update_progress_from_distance(
        self, current_distance: float, threshold: float = 0.5
    ) -> float:
        """Atualiza progresso com base na distância ao alvo."""
        if self.start_distance is None:
            self.start_distance = max(current_distance, threshold)
        if self.start_distance <= 0:
            self.progress = 100.0
            return self.progress
        ratio = max(0.0, min(1.0, 1 - (current_distance / self.start_distance)))
        if current_distance <= threshold:
            ratio = 1.0
        self.progress = round(ratio * 100.0, 1)
        return self.progress

    def to_dict(self) -> Dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict) -> "MissionStep":
        return cls(
            command=data.get("command", Commands.REPORT_STATUS.value),
            parameters=data.get("parameters", {}) or {},
            duration_min=int(data.get("duration_min", 5)),
            update_interval_s=int(data.get("update_interval_s", 60)),
            elapsed_s=float(data.get("elapsed_s", 0.0)),
            progress=float(data.get("progress", 0.0)),
            start_distance=(
                float(data.get("start_distance"))
                if data.get("start_distance") is not None
                else None
            ),
        )


@dataclass
class MissionState:
    mission_id: str
    rover_id: str
    steps: List[MissionStep]
    mission_name: str = ""
    # Guarda steps originais para restauração fiel após restart
    original_steps: List[Dict] = field(default_factory=list)
    status: MissionStatus = MissionStatus.PAUSED
    current_step: int = 0
    started_at: Optional[int] = None
    completed_at: Optional[int] = None
    last_tick: Optional[int] = None
    last_update_at: Optional[int] = None
    reported_progress: float = 0.0
    elapsed_since_update: float = 0.0

    @property
    def active_step(self) -> Optional[MissionStep]:
        if 0 <= self.current_step < len(self.steps):
            return self.steps[self.current_step]
        return None

    @property
    def is_finished(self) -> bool:
        return self.status in {
            MissionStatus.COMPLETED,
            MissionStatus.FAILED,
            MissionStatus.CANCELLED,
        }

    @property
    def total_duration_min(self) -> int:
        return max(1, int(sum(step.duration_min for step in self.steps)))

    @property
    def total_elapsed_seconds(self) -> float:
        return sum(step.elapsed_s for step in self.steps)

    @property
    def overall_progress(self) -> float:
        weighted = 0.0
        total_weight = 0.0
        for step in self.steps:
            weight = max(1, step.duration_min)
            weighted += weight * step.progress
            total_weight += weight
        if total_weight == 0:
            return 0.0
        return round(weighted / total_weight, 1)

    def _start_if_needed(self, now: int) -> None:
        if self.started_at is None:
            self.started_at = now
            self.status = MissionStatus.ACTIVE
            self.last_tick = now
            self.last_update_at = now
            self.elapsed_since_update = 0.0

    def tick(self, now: int) -> bool:
        """Avança a simulação até `now`. Devolve True se é altura de enviar UPDATE."""
        if self.is_finished:
            return False

        self._start_if_needed(now)
        delta = max(0, now - (self.last_tick or now))
        self.last_tick = now
        remaining = float(delta)

        while remaining > 0 and not self.is_finished:
            step = self.active_step
            if step is None:
                break
            consumed = step.consume(remaining)
            remaining -= consumed
            if step.is_complete:
                self.current_step += 1
                if self.current_step >= len(self.steps):
                    self.status = MissionStatus.COMPLETED
                    self.completed_at = self.completed_at or now
            else:
                break

        self.elapsed_since_update += delta
        update_interval = self.active_step.update_interval_s if self.active_step else 30
        should_update = self.elapsed_since_update >= update_interval or self.status == MissionStatus.COMPLETED
        if should_update:
            self.elapsed_since_update = 0.0
            self.last_update_at = now
        return should_update

    def register_remote_progress(self, progress: float) -> None:
        self.reported_progress = max(self.reported_progress, progress)
        if progress >= 100.0 and not self.is_finished:
            self.status = MissionStatus.COMPLETED
            self.completed_at = self.completed_at or int(time.time())

    def as_assignment(self, seq: int, timestamp: Optional[int] = None) -> Dict:
        ts = timestamp or int(time.time())
        commands = [step.command for step in self.steps]
        first_params = self.active_step.parameters if self.active_step else {}
        update_interval = self.active_step.update_interval_s if self.active_step else 60
        return {
            "seq": seq,
            "type": Types.MISSION.value,
            "mission_id": self.mission_id,
            "rover_id": self.rover_id,
            "command": commands,
            "parameters": first_params,
            # duração será reportada pelo rover ao concluir; mantém 0
            "duration": 0,
            "updates": update_interval,
            "requires_ack": True,
            "seq_ack": "",
            "timestamp": ts,
        }

    def as_update(self, seq: int, timestamp: Optional[int] = None) -> Dict:
        ts = timestamp or int(time.time())
        step_number = min(self.current_step + 1, len(self.steps)) if self.steps else 0
        # Duração relativa desde o início real da missão (epoch seconds) em minutos de planeta
        # 8 min reais = 24h simuladas -> 1 min real = 3 min planeta
        PLANET_MIN_FACTOR = 3.0
        now = time.time()
        if self.started_at is None:
            self.started_at = int(now)
        end_time = self.completed_at if (self.completed_at and self.status == MissionStatus.COMPLETED) else now
        elapsed_minutes = int(max(0, end_time - self.started_at) * PLANET_MIN_FACTOR // 60)
        # Se houver um passo REPORT_DATA concluído, incluir mensagem dedicada
        report_data = next(
            (
                s.parameters.get("quake_ritcher")
                for s in self.steps
                if s.command == Commands.REPORT_DATA.value and s.progress >= 99.9
            ),
            None,
        )
        cmd = Commands.REPORT_STATUS.value
        params = {
            "progress": round(float(self.overall_progress), 1),
            "step": float(step_number),
        }
        if report_data is not None and self.status == MissionStatus.COMPLETED:
            cmd = Commands.REPORT_DATA.value
            params = {
                "message": f"Atividade sismica na escala ritcher: {report_data}"
            }
        return {
            "seq": seq,
            "type": Types.UPDATE.value,
            "mission_id": self.mission_id,
            "rover_id": self.rover_id,
            "command": cmd,
            "parameters": params,
            # duração real acumulada na simulação
            "duration": elapsed_minutes,
            "updates": self.active_step.update_interval_s if self.active_step else 30,
            "requires_ack": True,
            "seq_ack": "",
            "timestamp": ts,
        }

    def to_dict(self) -> Dict:
        original = self.original_steps or [s.to_dict() for s in self.steps]
        return {
            "mission_id": self.mission_id,
            "mission_name": self.mission_name,
            "rover_id": self.rover_id,
            "steps": [s.to_dict() for s in self.steps],
            "original_steps": original,
            "status": self.status.value,
            "current_step": self.current_step,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "last_tick": self.last_tick,
            "last_update_at": self.last_update_at,
            "reported_progress": self.reported_progress,
            "elapsed_since_update": self.elapsed_since_update,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "MissionState":
        raw_steps = data.get("steps", []) or []
        steps = [MissionStep.from_dict(item) for item in raw_steps]
        original_steps_raw = data.get("original_steps") or raw_steps
        original_steps = [MissionStep.from_dict(item).to_dict() for item in original_steps_raw] if original_steps_raw else []

        # Se os passos armazenados estiverem corrompidos/perdidos, restaura a partir do snapshot original
        if (not steps or all(s.command == Commands.REPORT_STATUS.value and not s.parameters for s in steps)) and original_steps:
            steps = [MissionStep.from_dict(item) for item in original_steps]

        status = MissionStatus(data.get("status", MissionStatus.PAUSED.value))
        return cls(
            mission_id=data.get("mission_id", ""),
            mission_name=data.get("mission_name", ""),
            rover_id=data.get("rover_id", ""),
            steps=steps,
            original_steps=original_steps,
            status=status,
            current_step=int(data.get("current_step", 0)),
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
            last_tick=data.get("last_tick"),
            last_update_at=data.get("last_update_at"),
            reported_progress=float(data.get("reported_progress", 0.0)),
            elapsed_since_update=float(data.get("elapsed_since_update", 0.0)),
        )

    @classmethod
    def from_assignment_message(cls, data: Dict) -> "MissionState":
        rover_id = data.get("rover_id", "RX")
        mission_id = data.get("mission_id") or f"MSN-{rover_id}"
        mission_name = data.get("mission_name") or mission_id
        commands = data.get("commands") or data.get("command") or []
        if isinstance(commands, (str, Enum)):
            commands = [str(commands)]
        try:
            raw_dur = data.get("duration")
            total_duration = int(raw_dur) if raw_dur is not None else 0
        except Exception:
            total_duration = 0
        updates = int(data.get("updates", 60)) or 60
        parameters = data.get("parameters", {}) or {}
        duration_per_step = max(1, total_duration // max(1, len(commands) or 1))

        steps = []
        for idx, cmd in enumerate(commands):
            params = parameters if idx == 0 else {}
            steps.append(
                MissionStep(
                    command=str(cmd),
                    parameters=params,
                    duration_min=duration_per_step,
                    update_interval_s=updates,
                )
            )
        if not steps:
            steps = [
                MissionStep(
                    command=Commands.REPORT_STATUS.value,
                    parameters=parameters,
                    duration_min=total_duration,
                    update_interval_s=updates,
                )
            ]

        return cls(
            mission_id=mission_id,
            mission_name=mission_name,
            rover_id=rover_id,
            steps=steps,
            original_steps=[s.to_dict() for s in steps],
            status=MissionStatus.PAUSED,
        )


@contextmanager
def _locked(path: Path):
    """Lock simples (best effort) para evitar ficheiros corrompidos."""
    fh = None
    try:
        if fcntl:
            path.parent.mkdir(parents=True, exist_ok=True)
            fh = path.with_suffix(".lock").open("a+")
            fcntl.flock(fh, fcntl.LOCK_EX)
        yield
    finally:
        if fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_UN)
                fh.close()
            except Exception:
                pass


def _state_path(rover_id: str, state_dir: Path = STATE_DIR) -> Path:
    return Path(state_dir) / f"mission_{rover_id}.json"


def save_state(state: MissionState, state_dir: Path = STATE_DIR) -> Path:
    path = _state_path(state.rover_id, state_dir)
    payload = json.dumps(state.to_dict(), indent=2)
    tmp = path.with_suffix(".tmp")
    if fcntl:
        with _locked(path):
            tmp.write_text(payload)
            tmp.replace(path)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(payload)
        tmp.replace(path)
    return path


def load_state(rover_id: str, state_dir: Path = STATE_DIR) -> Optional[MissionState]:
    path = _state_path(rover_id, state_dir)
    if not path.exists():
        return None
    try:
        if fcntl:
            with _locked(path):
                raw = path.read_text()
        else:
            raw = path.read_text()
        data = json.loads(raw)
        return MissionState.from_dict(data)
    except Exception:
        tmp = path.with_suffix(".tmp")
        if tmp.exists():
            try:
                data = json.loads(tmp.read_text())
                return MissionState.from_dict(data)
            except Exception:
                return None
        return None


def list_states(state_dir: Path = STATE_DIR) -> Iterable[MissionState]:
    for file in state_dir.glob("mission_*.json"):
        try:
            if fcntl:
                with _locked(file):
                    raw = file.read_text()
            else:
                raw = file.read_text()
            data = json.loads(raw)
            yield MissionState.from_dict(data)
        except Exception:
            continue


def _normalize_position(params: Dict) -> Dict:
    """Mantém o raio fixo se existir 'position' nos parâmetros."""
    if not params:
        return {}
    normalized = dict(params)
    pos = normalized.get("position")
    if isinstance(pos, dict):
        normalized["position"] = dict(pos)
        normalized["position"]["r"] = MARS_RADIUS_KM
        # Arredonda ângulos para evitar ruído de ponto flutuante
        if "theta" in normalized["position"]:
            normalized["position"]["theta"] = round(float(normalized["position"]["theta"]), 1)
        if "phi" in normalized["position"]:
            normalized["position"]["phi"] = round(float(normalized["position"]["phi"]), 1)
    return normalized
