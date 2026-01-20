from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List

from TelemetryStream.telemetry_format import (
    ChargingMode,
    RoverStatus,
    decode_telemetry,
    encode_telemetry,
)

# Default mission parameters (angles in degrees)
DEFAULT_ROVER_PROFILES = {
    1: dict(theta=12.4, phi=53.1, direction=45.0, battery=92),
    2: dict(theta=-18.2, phi=-129.3, direction=120.0, battery=78),
    3: dict(theta=5.6, phi=-54.6, direction=300.0, battery=64),
}

# Approximate battery capacity (kWh) to translate kW draw into %
BATTERY_CAPACITY_KWH = 9.0  # increase for slower discharge (simula packs maiores)
# Raio do planeta (constante para todos os rovers)
PLANET_RADIUS_KM = 100.0
POSITION_SCALE = 100.0  # convert km traveled into telemetry coordinate units
# Limites para evitar contagens irrealistas (caps baixos no arranque)
MAX_SAMPLES = 15
MAX_IMAGES = 15
MAX_VIDEOS = 15


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def _wrap_angle(angle: float) -> float:
    """Keep angles inside [0, 360)."""
    value = angle % 360.0
    # Avoid -0.0 showing up when angle is exactly 0
    return 0.0 if abs(value) < 1e-6 else value


def _wrap_longitude(angle: float) -> float:
    """Keep longitudes inside [-180, 180)."""
    value = ((angle + 180.0) % 360.0) - 180.0
    if abs(value + 180.0) < 1e-6:
        return -180.0
    if abs(value - 180.0) < 1e-6:
        return -180.0
    return value


@dataclass
class Rover:
    rover_id: int
    on_mission: bool = True
    samples: int = 0
    images: int = 0
    videos: int = 0
    r: float = PLANET_RADIUS_KM  # km from planet center (constante)
    theta: float = 0.0  # inclination
    phi: float = 0.0  # azimuthal angle
    direction: float = 0.0  # heading angle
    speed_mps: float = 0.0  # linear speed along surface (m/s)
    status: RoverStatus = RoverStatus.IDLE
    omega_x: float = 0.0
    omega_y: float = 0.0
    omega_z: float = 0.0  # desativado (planeta plano)
    battery: float = 100.0
    charging_mode: ChargingMode = ChargingMode.NOT_CHARGING
    temperature_rover: float = 10.0  # °C initial baseline
    power_consumption_kw: float = 1.2
    _last_samples: int = field(init=False, default=0, repr=False)
    _last_images: int = field(init=False, default=0, repr=False)
    _last_videos: int = field(init=False, default=0, repr=False)
    timestamp: int = field(default_factory=lambda: int(time.time()))
    
    def __post_init__(self) -> None:
        # Força raio constante independentemente de perfis/telemetria anteriores
        self.r = PLANET_RADIUS_KM
        self._sync_data_history()
        self._cap_data_counts()

    def change_battery(self, delta: float, charging_mode: ChargingMode | None = None,) -> None:
        """Apply a delta to the battery, keeping it between 0-100%."""
        new_level = _clamp(self.battery + delta, 0, 100)
        self.battery = round(new_level, 2)
        if charging_mode is not None:
            self.charging_mode = charging_mode
        # Automatically switch to charging status when low
        if self.battery <= 15 and self.charging_mode == ChargingMode.NOT_CHARGING:
            self.status = RoverStatus.CHARGING
            self.charging_mode = self.determine_charging_mode()

    def change_position(self, dt_seconds: float) -> None:
        """Integrate the rover position from its current speed and heading."""
        if dt_seconds <= 0 or self.speed_mps <= 0:
            return

        distance_km = (self.speed_mps * dt_seconds) / 1000.0
        heading_rad = math.radians(self.direction)

        distance_north = distance_km * math.cos(heading_rad)
        distance_east = distance_km * math.sin(heading_rad)

        delta_theta = distance_north * POSITION_SCALE
        delta_phi = distance_east * POSITION_SCALE

        # Latitude em [-180, 180], longitude em [-180, 180)
        self.theta = _clamp(self.theta + delta_theta, -180.0, 180.0)
        self.phi = _wrap_longitude(self.phi + delta_phi)
        # Raio permanece constante
        self.r = PLANET_RADIUS_KM

    def adjust_speed(self, target_speed: float, max_delta: float = 0.05) -> None:
        """Move the rover speed towards a target (m/s) with limited acceleration."""
        delta = _clamp(target_speed - self.speed_mps, -max_delta, max_delta)
        self.speed_mps = max(0.0, self.speed_mps + delta)

    def update_heading(self, delta_heading: float) -> None:
        """Rotate the heading by a delta (degrees)."""
        self.direction = _wrap_angle(self.direction + delta_heading)

    def set_power_consumption(self, value: float) -> None:
        """Persist the latest instantaneous power draw in kW."""
        self.power_consumption_kw = round(max(0.0, value), 2)

    def estimate_power_consumption(self) -> float:
        ranges = {
            RoverStatus.IDLE: (0.15, 0.3),
            RoverStatus.MOVING: (0.7, 1.1),
            RoverStatus.SCANNING: (1.0, 1.3),
            RoverStatus.SAMPLING: (1.1, 1.4),
            RoverStatus.HEATING: (1.8, 3.0),
            RoverStatus.CHARGING: (0.08, 0.15),
        }
        low, high = ranges.get(self.status, (1.0, 2.0))
        base = random.uniform(low, high)
        if self.status == RoverStatus.MOVING:
            base += self.speed_mps * 1.5
        if self.status == RoverStatus.SAMPLING:
            base += 0.1
        if self.status == RoverStatus.SCANNING:
            base += 0.05
        if self.status == RoverStatus.HEATING and self.temperature_rover < 5.0:
            base += 0.5
        return base

    def is_daytime(self) -> bool:
        """
        Ciclo dia/noite acelerado: cada intervalo de 8 minutos reais representa um dia.

        Dentro de cada bloco de 8 min: 06:00–21:59 (hora simulada) = dia; restante = noite.
        Usa o relógio local (PC) para determinar em que fase está.
        """
        seconds_per_block = 8 * 60  # 8 minutos
        seconds_into_block = int(time.time()) % seconds_per_block
        # Converter para hora simulada (0-24)
        simulated_seconds = seconds_into_block * (24 * 3600 // seconds_per_block)
        sim_hour = simulated_seconds // 3600
        return 6 <= sim_hour < 22

    def determine_charging_mode(self) -> ChargingMode:
        """Select solar during the day; station at night when critically low."""
        if self.is_daytime():
            return ChargingMode.SOLAR
        if self.battery <= 15:
            return ChargingMode.STATION
        return ChargingMode.NOT_CHARGING

    def collect_data(self, samples: int = 0, images: int = 0, videos: int = 0) -> None:
        """Increment collected data counters."""
        self.samples = max(0, self.samples + samples)
        self.images = max(0, self.images + images)
        self.videos = max(0, self.videos + videos)
        self._sync_data_history()
        self._cap_data_counts()

    def change_angular_velocity(
        self, omega_x: float, omega_y: float, omega_z: float | None = None
    ) -> None:
        self.omega_x = omega_x
        self.omega_y = omega_y
        # omega_z não é mais usado; força zero
        self.omega_z = 0.0

    def change_temperature(self, delta: float) -> None:
        updated = _clamp(self.temperature_rover + delta, -120.0, 30.0)
        self.temperature_rover = round(updated, 1)

    def update_temperature_cycle(self, is_daytime: bool, delta_t: float) -> None:
        """Drive the rover temperature toward day/night targets gradually."""
        if is_daytime:
            target = random.uniform(15.0, 25.0)
            if self.status == RoverStatus.HEATING and self.temperature_rover > 5.0:
                self.status = RoverStatus.IDLE
        else:
            # Noite: deixa arrefecer; só aquece quando <= 5 °C e até 5 °C
            cooling_factor = min(delta_t / 60.0, 1.0)
            if self.temperature_rover > 5.0:
                drop = random.uniform(2.0, 6.0) * cooling_factor
                self.change_temperature(-drop)
                self.status = RoverStatus.IDLE if self.status != RoverStatus.CHARGING else self.status
                target = random.uniform(-20.0, 3.0)
            else:
                self.status = RoverStatus.HEATING
                target = 5.0

        # Thermal inertia: larger delta_t means slightly faster convergence
        time_factor = min(delta_t / 120.0, 1.0)  # up to 2 minutes for full effect
        influence = 0.1 + 0.4 * time_factor
        delta = (target - self.temperature_rover) * influence

        # Additional heating offset when actively heating
        if self.status == RoverStatus.HEATING:
            delta += random.uniform(0.1, 0.3)

        self.change_temperature(delta)
        if self.temperature_rover < 5.0 and self.status != RoverStatus.CHARGING:
            self.status = RoverStatus.HEATING

    def advance_time(self, seconds: int) -> None:
        self.timestamp += max(1, seconds)

    def simulate_step(
        self,
        forced_status: RoverStatus | None = None,
        forced_heading: float | None = None,
        forced_speed_target: float | None = None,
        delta_t: int | None = None,
    ) -> int:
        # Update mission timeline
        delta_t = delta_t or random.randint(5, 45)
        self.advance_time(delta_t)

        # Noite: sem missões; só começa HEATING quando <= 5°C
        if not self.is_daytime():
            if self.temperature_rover <= 5.0:
                self.status = RoverStatus.HEATING
                forced_status = RoverStatus.HEATING
            else:
                self.status = RoverStatus.IDLE
                forced_status = RoverStatus.IDLE
            forced_heading = None

        if self.battery <= 15:
            self.status = RoverStatus.CHARGING
        elif forced_status:
            self.status = forced_status
        else:
            if self.status in {RoverStatus.IDLE, RoverStatus.CHARGING}:
                next_status = random.choice(
                    [
                        RoverStatus.MOVING,
                        RoverStatus.SCANNING,
                        RoverStatus.SAMPLING,
                        RoverStatus.HEATING,
                    ]
                )
            else:
                next_status = random.choice(
                    [
                        RoverStatus.MOVING,
                        RoverStatus.SCANNING,
                        RoverStatus.SAMPLING,
                        RoverStatus.IDLE,
                    ]
                )
            self.status = next_status

        # Position and motion updates
        if self.status == RoverStatus.MOVING:
            # Aumentar velocidade-alvo padrão para deslocar mais rápido (até ~7 m/s)
            target_speed = forced_speed_target if forced_speed_target is not None else 4.0
            accel = 0.3
            self.adjust_speed(target_speed, max_delta=accel)
            if forced_heading is not None:
                self.direction = _wrap_angle(forced_heading)
            else:
                self.update_heading(random.uniform(-5.0, 5.0))
            self.change_angular_velocity(
                omega_x=random.uniform(-0.02, 0.02),
                omega_y=random.uniform(-0.02, 0.02),
            )
        else:
            # Fora do estado MOVING o rover não pode deslocar-se
            self.speed_mps = 0.0
            self.change_angular_velocity(0.0, 0.0, 0.0)

        self.change_position(delta_t)

        # Science payload output
        if self.status == RoverStatus.SAMPLING:
            self.collect_data(samples=random.randint(0, 1))
        elif self.status == RoverStatus.SCANNING:
            self.collect_data(images=random.randint(0, 2), videos=random.randint(0, 1))

        # Thermal behaviour day/night cycle
        self.update_temperature_cycle(self.is_daytime(), delta_t)

        # Battery usage and charging (permite solar em paralelo)
        base_consumption_kw = self.estimate_power_consumption()
        charge_kw = 0.0
        discharge_kw = base_consumption_kw

        if self.status == RoverStatus.CHARGING:
            mode = self.determine_charging_mode()
            self.charging_mode = mode
            if mode == ChargingMode.SOLAR:
                # Carregamento solar forçado para ~20 kW
                charge_kw = random.uniform(19.5, 20.5)
            elif mode == ChargingMode.STATION:
                # Carregamento por estação ~20 kW
                charge_kw = random.uniform(19.5, 20.5)
            # Em CHARGING não consideramos consumo próprio
            discharge_kw = 0.0
            if charge_kw == 0.0:
                self.status = RoverStatus.IDLE
                self.charging_mode = ChargingMode.NOT_CHARGING
        else:
            # consumo normal e possível input solar em paralelo
            if self.is_daytime() and self.battery < 100.0:
                # Ganho solar paralelo (~20 kW) quando não está em modo CHARGING
                charge_kw = random.uniform(19.5, 20.5)
                self.charging_mode = ChargingMode.SOLAR
            else:
                self.charging_mode = ChargingMode.NOT_CHARGING

        # Penalizar carga solar quando o rover está ativo, mas ainda permitindo ganho
        if charge_kw > 0 and self.status in {
            RoverStatus.MOVING,
            RoverStatus.SCANNING,
            RoverStatus.SAMPLING,
        }:
            # Penalização reduzida para manter ganho solar mais alto
            penalty = base_consumption_kw * 0.1
            charge_kw = max(charge_kw - penalty, charge_kw * 0.7)

        # Inefficiencies by status (aplicadas sobre consumo)
        inefficiency = 1.0
        if self.status == RoverStatus.MOVING:
            inefficiency += 0.05
            inefficiency += self.speed_mps * 0.1
        if self.status == RoverStatus.SCANNING:
            inefficiency += 0.02
        if self.status == RoverStatus.SAMPLING:
            inefficiency += 0.05
        if self.status == RoverStatus.HEATING:
            inefficiency += 0.1

        discharge_kw *= inefficiency

        # Convert kW balance into % battery change
        hours = delta_t / 3600.0
        net_kw = discharge_kw - charge_kw
        net_energy = net_kw * hours  # kWh
        delta_pct = (net_energy / BATTERY_CAPACITY_KWH) * 100.0

        # Telemetria da potência mostra o consumo bruto antes da carga
        self.set_power_consumption(max(discharge_kw, 0.0))

        # Aplicar variação na bateria (negativo = carga)
        self.change_battery(delta=-delta_pct, charging_mode=self.charging_mode)

        return delta_t

    def to_telemetry(self) -> Dict:
        """Convert the rover state to the telemetry format dictionary."""
        self._enforce_monotonic_data()
        self._enforce_motion_constraints()
        self.r = PLANET_RADIUS_KM  # garantia extra
        seconds_per_block = 8 * 60  # 8 minutos = 1 "dia" simulado
        seconds_into_block = int(time.time()) % seconds_per_block
        simulated_seconds = int(seconds_into_block * (24 * 3600 / seconds_per_block))
        sim_hour = simulated_seconds // 3600
        sim_min = (simulated_seconds % 3600) // 60
        sim_hhmm = sim_hour * 100 + sim_min
        return {
            "rover_id": self.rover_id,
            "on_mission": self.on_mission,
            "speed_mps": _round1(self.speed_mps),
            "power_consumption_kw": _round1(self.power_consumption_kw),
            "data_collected": {
                "samples": self.samples,
                "images": self.images,
                "videos": self.videos,
            },
            "position": {
                "r": _round1(self.r),
                "theta": _round1(self.theta),
                "phi": _round1(self.phi),
            },
            "direction": _round1(self.direction),
            "status": self.status.name,
            "angular_velocity": {
                "omega_x": _round1(self.omega_x),
                "omega_y": _round1(self.omega_y),
                "omega_z": 0.0,
            },
            "battery": int(round(self.battery)),
            "charging_mode": self.charging_mode.name,
            "temperature_rover": _round1(self.temperature_rover),
            # timestamp agora é HHMM (ex: 0600, 1200) do dia simulado
            "timestamp": sim_hhmm,
            # campos auxiliares não codificados: tempo de missão acumulado, HH:MM simulado e segundos do dia simulado
            "mission_time": self.timestamp,
            "local_time_hhmm": f"{int(sim_hour):02d}:{int(sim_min):02d}",
            "simulated_seconds": simulated_seconds,
        }

    def save_state(self, output_dir: Path | str) -> Path:
        """Serialize the rover state into a binary file using the telemetry encoder."""
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        file_path = output_path / f"rover_{self.rover_id}.bin"
        file_path.write_bytes(encode_telemetry(self.to_telemetry()))
        return file_path

    @classmethod
    def from_telemetry(cls, telemetry: Dict) -> "Rover":
        """Create a rover instance from a telemetry dictionary."""
        data_collected = telemetry.get("data_collected", {})
        angular_velocity = telemetry.get("angular_velocity", {})
        position = telemetry.get("position", {})
        rover = cls(
            rover_id=telemetry.get("rover_id", 0),
            on_mission=telemetry.get("on_mission", True),
            samples=int(data_collected.get("samples", 0)),
            images=int(data_collected.get("images", 0)),
            videos=int(data_collected.get("videos", 0)),
            r=PLANET_RADIUS_KM,
            theta=float(position.get("theta", 0.0)),
            phi=float(position.get("phi", 0.0)),
            direction=float(telemetry.get("direction", 0.0)),
            speed_mps=float(telemetry.get("speed_mps", 0.0)),
            power_consumption_kw=float(telemetry.get("power_consumption_kw", 1.0)),
            status=RoverStatus[telemetry.get("status", "IDLE")],
            omega_x=float(angular_velocity.get("omega_x", 0.0)),
            omega_y=float(angular_velocity.get("omega_y", 0.0)),
            omega_z=0.0,
            battery=float(telemetry.get("battery", 100)),
            charging_mode=ChargingMode[telemetry.get("charging_mode", "NOT_CHARGING")],
            temperature_rover=float(telemetry.get("temperature_rover", -30.0)),
            timestamp=int(telemetry.get("timestamp", int(time.time()))),
        )
        rover._sync_data_history()
        rover._enforce_motion_constraints()
        rover._cap_data_counts()
        return rover

    def _sync_data_history(self) -> None:
        self._last_samples = max(self._last_samples, int(self.samples))
        self._last_images = max(self._last_images, int(self.images))
        self._last_videos = max(self._last_videos, int(self.videos))

    def _enforce_monotonic_data(self) -> None:
        if self.samples < self._last_samples:
            self.samples = self._last_samples
        if self.images < self._last_images:
            self.images = self._last_images
        if self.videos < self._last_videos:
            self.videos = self._last_videos

    def _enforce_motion_constraints(self) -> None:
        """Speed must be zero unless actively MOVING."""
        if self.status != RoverStatus.MOVING:
            self.speed_mps = 0.0

    def _cap_data_counts(self) -> None:
        """Evita contagens irreais, alinhando _last_* com o valor capado."""
        self.samples = min(max(0, int(self.samples)), MAX_SAMPLES)
        self.images = min(max(0, int(self.images)), MAX_IMAGES)
        self.videos = min(max(0, int(self.videos)), MAX_VIDEOS)
        self._last_samples = min(self.samples, MAX_SAMPLES)
        self._last_images = min(self.images, MAX_IMAGES)
        self._last_videos = min(self.videos, MAX_VIDEOS)


def create_rover_by_id(rover_id: int) -> Rover:
    """Return a rover initialised with predefined mission parameters."""
    profile = DEFAULT_ROVER_PROFILES.get(rover_id, {})
    return Rover(rover_id=rover_id, **profile)


def create_default_rovers() -> List[Rover]:
    """Initialise 3 rovers with different starting locations."""
    return [create_rover_by_id(rid) for rid in sorted(DEFAULT_ROVER_PROFILES)]


def simulate_rovers(
    rovers: Iterable[Rover] | None = None,
    iterations: int = 10,
    output_dir: Path | str = Path("RoverData") / "states",
) -> List[Path]:
    """Run a simulation for each rover and persist the final state."""
    rover_list = list(rovers) if rovers is not None else create_default_rovers()
    for _ in range(max(1, iterations)):
        for rover in rover_list:
            rover.simulate_step()
    saved_paths = [rover.save_state(output_dir) for rover in rover_list]
    return saved_paths


def load_rover_state(file_path: Path | str) -> Dict:
    """Load a rover state from a binary telemetry file."""
    return decode_telemetry(Path(file_path).read_bytes())


__all__ = [
    "Rover",
    "simulate_rovers",
    "create_default_rovers",
    "create_rover_by_id",
    "load_rover_state",
]
def _round1(value: float) -> float:
    return round(value, 1)
