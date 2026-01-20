import json
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, List, Optional
from RoverData.Rover import MARS_RADIUS_KM

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # Windows fallback (unlikely in CORE)


def _default_store() -> Dict:
    return {"telemetry": {}, "missions": {}, "missions_completed": [], "rovers": {}}


def _store_path() -> Path:
    env_path = os.getenv("OBS_STORE_PATH")
    if env_path:
        return Path(env_path)
    return Path("/tmp/obs_store.json")


@contextmanager
def _locked(path: Path):
    """Cria um lock de ficheiro simples (best-effort) para evitar corrupção."""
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


def _read_store(path: Path) -> Dict:
    if not path.exists():
        return _default_store()
    try:
        return json.loads(path.read_text())
    except Exception:
        return _default_store()


def _write_store(path: Path, data: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def _normalize_position(params: Dict) -> Dict:
    """Força raio constante se existir posição dentro dos parâmetros."""
    if not params:
        return {}
    normalized = dict(params)
    pos = normalized.get("position")
    if isinstance(pos, dict):
        normalized["position"] = dict(pos)
        normalized["position"]["r"] = MARS_RADIUS_KM
        if "theta" in normalized["position"]:
            normalized["position"]["theta"] = round(float(normalized["position"]["theta"]), 1)
        if "phi" in normalized["position"]:
            normalized["position"]["phi"] = round(float(normalized["position"]["phi"]), 1)
    return normalized


def record_telemetry(telemetry: Dict) -> None:
    """Guarda a última telemetria por rover."""
    rover_id = str(telemetry.get("rover_id", ""))
    if not rover_id:
        return

    now = int(time.time())
    path = _store_path()
    with _locked(path):
        data = _read_store(path)
        data["telemetry"][rover_id] = {
            "received_at": now,
            "data": telemetry,
        }
        # Atualiza cache de rover para facilitar listagens
        rover_entry = data["rovers"].get(rover_id, {})
        rover_entry.update(
            {
                "rover_id": rover_id,
                "last_status": telemetry.get("status"),
                "battery": telemetry.get("battery"),
                "on_mission": telemetry.get("on_mission", False),
                "last_telemetry": now,
            }
        )
        data["rovers"][rover_id] = rover_entry
        _write_store(path, data)


def record_mission_state(
    mission: Dict,
    *,
    source: str = "assignment",
    progress: Optional[float] = None,
    status: Optional[str] = None,
) -> None:
    """Guarda ou atualiza estado de missão (assignment ou update)."""
    rover_id_raw = mission.get("rover_id", "")
    # Normalizar ids como "Rover 1" -> "Rover1"
    rover_id = str(rover_id_raw).replace(" ", "")
    mission_id = mission.get("mission_id") or f"MSN-{rover_id}"
    mission_name = mission.get("mission_name") or mission.get("mission") or None
    if not rover_id:
        return

    now = int(time.time())
    commands = mission.get("commands") or mission.get("command") or []
    if not commands and mission.get("steps"):
        commands = [s.get("command") for s in mission.get("steps") if isinstance(s, dict)]
    if isinstance(commands, (str, int)):
        commands = [commands]
    # Duração: vem em minutos; mantém último valor conhecido se não vier no update
    duration_val = mission.get("duration")
    try:
        duration_val = int(duration_val) if duration_val is not None else None
    except Exception:
        duration_val = None
    progress_val = (
        float(progress)
        if progress is not None
        else float(mission.get("reported_progress", 0.0) or mission.get("progress", 0.0))
    )
    status_val = status or mission.get("status") or "ACTIVE"

    path = _store_path()
    with _locked(path):
        data = _read_store(path)
        existing_entry = data.get("missions", {}).get(rover_id, {}) if data else {}
        if "missions_completed" not in data:
            data["missions_completed"] = []
        existing_cmds = data.get("missions", {}).get(rover_id, {}).get("commands") or []
        existing_params = data.get("missions", {}).get(rover_id, {}).get("parameters") or {}
        existing_name = existing_entry.get("mission_name")
        if not mission_name:
            mission_name = existing_name or mission_id
        if (not commands) or (len(commands) == 1 and str(commands[0]).upper() == "REPORT_STATUS"):
            if existing_cmds:
                commands = existing_cmds
        if duration_val is None:
            duration_val = data.get("missions", {}).get(rover_id, {}).get("duration")
        # Parâmetros: manter de assignments prévios se update não trouxer
        params = mission.get("parameters") or {}
        if not params and mission.get("steps"):
            step0 = mission.get("steps", [{}])[0] or {}
            params = step0.get("parameters", {}) or {}
        # Se os params forem apenas progresso/step (próprios de UPDATE), ignora e mantém os existentes
        if params and set(params.keys()).issubset({"progress", "step", "message"}):
            params = existing_params
        if not params:
            params = existing_params
        # Se não há params/commands (ex: apenas UPDATE progress após restart), tenta recuperar do estado da missão
        if (not commands or commands == ["REPORT_STATUS"]) and (not params or set(params.keys()).issubset({"progress", "step", "message"})):
            snap_cmds, snap_params = _load_mission_snapshot(rover_id)
            if snap_cmds:
                commands = snap_cmds
            if snap_params:
                params = snap_params
        params = _normalize_position(params)
        data["missions"][rover_id] = {
            "rover_id": rover_id,
            "mission_id": mission_id,
            "mission_name": mission_name,
            "status": status_val,
            "progress": round(progress_val, 1),
            "commands": commands,
            "parameters": params,
            "duration": duration_val,
            "last_update": now,
            "source": source,
        }
        if status_val == "COMPLETED":
            completed_entry = {
                "rover_id": rover_id,
                "mission_id": mission_id,
                "mission_name": mission_name,
                "status": status_val,
                "progress": round(progress_val, 1),
                "commands": commands,
                "parameters": params,
                "duration": duration_val,
                "completed_at": now,
                "source": source,
            }
            data["missions_completed"].append(completed_entry)
            # manter histórico razoável
            if len(data["missions_completed"]) > 100:
                data["missions_completed"] = data["missions_completed"][-100:]
        rover_entry = data["rovers"].get(rover_id, {})
        rover_entry.update(
            {
                "rover_id": rover_id,
                "mission_id": mission_id,
                "mission_name": mission_name,
                "mission_status": status_val,
                "mission_progress": round(progress_val, 1),
                "mission_duration": duration_val,
                "last_mission_update": now,
            }
        )
        data["rovers"][rover_id] = rover_entry
        _write_store(path, data)


def list_telemetry() -> Dict:
    path = _store_path()
    return _read_store(path).get("telemetry", {})


def list_missions() -> List[Dict]:
    path = _store_path()
    missions = _read_store(path).get("missions", {})
    return sorted(missions.values(), key=lambda m: m.get("last_update", 0), reverse=True)


def list_completed_missions() -> List[Dict]:
    path = _store_path()
    missions = _read_store(path).get("missions_completed", []) or []
    return sorted(missions, key=lambda m: m.get("completed_at", 0), reverse=True)


def rover_summaries() -> List[Dict]:
    """Resumo leve combinando rover/telemetria/missão."""
    path = _store_path()
    data = _read_store(path)
    result = []
    for rover_id, rover in sorted(data.get("rovers", {}).items()):
        tel = data.get("telemetry", {}).get(rover_id, {})
        entry = {
            "rover_id": rover_id,
            "last_status": rover.get("last_status"),
            "battery": rover.get("battery"),
            "on_mission": rover.get("on_mission", False),
            "mission_id": rover.get("mission_id"),
            "mission_status": rover.get("mission_status"),
            "mission_progress": rover.get("mission_progress"),
            "last_telemetry": tel.get("received_at"),
            "last_mission_update": rover.get("last_mission_update"),
        }
        result.append(entry)
    return result


def snapshot() -> Dict:
    """Estado completo para a API."""
    return {
        "rovers": rover_summaries(),
        "missions": list_missions(),
        "missions_completed": list_completed_missions(),
        "telemetry": list_telemetry(),
        "store_path": str(_store_path()),
        "generated_at": int(time.time()),
    }


def _load_mission_snapshot(rover_id: str):
    """Lê estado persistido do MissionLink para recuperar comandos/parâmetros originais após restart."""
    try:
        from MissionLink.mission_state import load_state
        state = load_state(rover_id)
        if not state:
            return None, None
        cmds = [step.command for step in state.steps] if state.steps else []
        params = state.steps[0].parameters if state.steps else {}
        return cmds, params
    except Exception:
        return None, None
