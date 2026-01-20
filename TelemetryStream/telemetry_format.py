import struct
from enum import Enum

# ============================================================
# ENUMS (map to integers for compact binary encoding)
# ============================================================

class RoverStatus(int, Enum):
    IDLE = 0
    MOVING = 1
    HEATING = 2
    SCANNING = 3
    SAMPLING = 4
    CHARGING = 5
    ERROR = 6


class ChargingMode(int, Enum):
    NOT_CHARGING = 0
    SOLAR = 1
    STATION = 2


def _round1(value: float) -> float:
    return round(value, 1)


# ============================================================
# BINARY MESSAGE FORMAT
#
# HEADER (2 bytes) = b'TS'
#
# PAYLOAD (51 bytes):
#   rover_id              1 byte
#   on_mission            1 byte   (0/1)
#   samples               2 bytes  uint16
#   images                2 bytes
#   videos                2 bytes
#   position r            4 bytes  float32
#   position θ            4 bytes
#   speed_mps             4 bytes  float32
#   status                1 byte
#   ωx                    4 bytes  float32
#   ωy                    4 bytes
#   power_consumption     4 bytes  float32 (kW/h)
#   battery               1 byte   (0–100)
#   charging_mode         1 byte
#   temperature           4 bytes  float32
#   timestamp             4 bytes  uint32 (epoch seconds)
#
# CHECKSUM (1 byte)
#
# TOTAL = 2 + 51 + 1 = **54 bytes**
# ============================================================

PAYLOAD_FORMAT = "<2sBBHHHfffffBffffBBfI"
STRUCT_FORMAT = PAYLOAD_FORMAT + "B"

PAYLOAD_SIZE = struct.calcsize(PAYLOAD_FORMAT)
TOTAL_SIZE = struct.calcsize(STRUCT_FORMAT)



def encode_telemetry(data: dict) -> bytes:

    header = b"TS"

    rover_id = int(data.get("rover_id", 0))
    on_mission = 1 if data.get("on_mission", False) else 0

    samples = int(data.get("data_collected", {}).get("samples", 0))
    images = int(data.get("data_collected", {}).get("images", 0))
    videos = int(data.get("data_collected", {}).get("videos", 0))

    pos = data.get("position", {})
    r = float(pos.get("r", 0.0))
    theta = float(pos.get("theta", 0.0))
    phi = float(pos.get("phi", 0.0))

    direction = float(data.get("direction", 0.0))
    speed_mps = float(data.get("speed_mps", 0.0))

    status = RoverStatus[data.get("status", "ERROR")].value

    ang = data.get("angular_velocity", {})
    wx = float(ang.get("omega_x", 0.0))
    wy = float(ang.get("omega_y", 0.0))
    wz = float(ang.get("omega_z", 0.0))

    power_consumption = float(data.get("power_consumption_kw", 0.0))
    battery = int(data.get("battery", 0))
    charging_mode = ChargingMode[data.get("charging_mode", "NOT_CHARGING")].value

    temperature = float(data.get("temperature_rover", 0.0))
    timestamp = int(data.get("timestamp", 0))  # epoch seconds

    # Pack without checksum
    payload = struct.pack(
        PAYLOAD_FORMAT,
        header,
        rover_id,
        on_mission,
        samples,
        images,
        videos,
        r, theta, phi,
        direction,
        speed_mps,
        status,
        wx, wy, wz,
        power_consumption,
        battery,
        charging_mode,
        temperature,
        timestamp
    )

    checksum = sum(payload) % 256

    msg = payload + struct.pack("<B", checksum)

    return msg


def decode_telemetry(binary_msg: bytes) -> dict:
    if len(binary_msg) != TOTAL_SIZE:
        raise ValueError(f"Mensagem inválida: tamanho {len(binary_msg)} != {TOTAL_SIZE}")

    payload = binary_msg[:-1]
    checksum = binary_msg[-1]
    recalculated = sum(payload) % 256
    unpacked = struct.unpack(PAYLOAD_FORMAT, payload)

    if checksum != recalculated:
        print(f"[Checksum incorreto] recebido={checksum}, esperado={recalculated}")

    return {
        "protocol": unpacked[0].decode(),
        "rover_id": unpacked[1],
        "on_mission": unpacked[2] == 1,
        "data_collected": {
            "samples": unpacked[3],
            "images": unpacked[4],
            "videos": unpacked[5],
        },
        "position": {
            "r": _round1(unpacked[6]),
            "theta": _round1(unpacked[7]),
            "phi": _round1(unpacked[8]),
        },
        "direction": _round1(unpacked[9]),
        "speed_mps": _round1(unpacked[10]),
        "status": RoverStatus(unpacked[11]).name,
        "angular_velocity": {
            "omega_x": _round1(unpacked[12]),
            "omega_y": _round1(unpacked[13]),
            "omega_z": _round1(unpacked[14]),
        },
        "power_consumption_kw": _round1(unpacked[15]),
        "battery": unpacked[16],
        "charging_mode": ChargingMode(unpacked[17]).name,
        "temperature_rover": round(unpacked[18], 1),
        "timestamp": unpacked[19],
        "checksum_valid": (checksum == recalculated)
    }
