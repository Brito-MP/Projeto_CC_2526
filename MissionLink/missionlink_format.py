from enum import Enum

# ============================================================
# ENUMS
# ============================================================

class Types (str, Enum):
    MISSION = "MISSION"
    UPDATE = "UPDATE"


class Commands (str, Enum):
    REQUEST_MISSION = "REQUEST_MISSION"
    MOVE_TO = "MOVE_TO"
    SCAN_AREA = "SCAN_AREA"
    COLLECT_SAMPLE = "COLLECT_SAMPLE"
    RETURN_BASE = "RETURN_BASE"
    REPORT_STATUS = "REPORT_STATUS"
    SELF_CHECK = "SELF_CHECK"
    CHECK_ROVER = "CHECK_ROVER"
    DEPLOY_SENSOR = "DEPLOY_SENSOR"
    REPORT_DATA = "REPORT_DATA"
    REPORT_WEATHER = "REPORT_WEATHER"
    STOP = "STOP"

 
# ============================================================
# SCHEMA
# (corrigido: "command" em vez de "commands", format corrigido)
# ============================================================

ML_MESSAGE_SCHEMA = {
    "protocol": "ML",
    "fields": [
        {"name": "seq", "type": int, "required": True},
        {"name": "type", "type": str, "required": True, "allowed_values": [s.value for s in Types]},
        {"name": "mission_id", "type": str, "required": False},
        {"name": "rover_id", "type": str, "required": True},
        {"name": "command", "type": (str, list), "required": True, "allowed_values": [c.value for c in Commands]},
        {"name": "parameters", "type": dict, "required": False,
         "format": "{ position?: { r:float, theta:float, phi:float } }",
         "notes": "use 'position' inside parameters for MOVE_TO commands"},
        {"name": "duration", "type": int, "required": True, "unit": "min"},
        {"name": "updates", "type": int, "required": True, "unit": "s"},
        {"name": "requires_ack", "type": bool, "required": False, "default": True},
        {"name": "seq_ack", "type": int, "required": False},
        {"name": "timestamp", "type": str, "required": True, "format": "ISO8601"},
        {"name": "checksum", "type": int, "required": True},
    ],
    "delimiter": "|",
    "checksum_rule": "sum(bytearray(message.encode())) % 256"
}

# ============================================================
# ENCODE / DECODE for MissionLink
# Formato serializado (exemplo):
# ML|<seq>|<type>|<mission_id>|<rover_id>|<command>|<params>|<requires_ack>|<seq_ack>|<timestamp>|CHK:<n>
# - params: se existir position -> "r,theta,phi" (valores em floats com 2 casas)
# ============================================================

# -----------------------------
# Binary (bytes) message format
# The binary layout (fixed-size) is designed for compact/efficient missionlink
# messages and maps the ML schema to fixed fields. Optional fields are represented
# with sentinel values or lengths.
#
# Layout (little-endian) - TOTAL 63 bytes:
# HEADER (2 bytes) = b'ML'
# seq            4 bytes  uint32
# type           1 byte   enum (0=M IS SION, 1=UPDATE)
# mission_id    16 bytes  utf-8, padded/truncated
# rover_id       8 bytes  utf-8, padded/truncated
# cmd_count      1 byte   number of commands (0..4)
# cmd_slots      4 bytes  each uint8 command id (0 = unused)
# has_position   1 byte   0/1
# r,theta,phi   12 bytes  3 x float32
# duration       2 bytes  uint16 (minutes)
# updates        2 bytes  uint16 (seconds)
# requires_ack   1 byte   0/1
# seq_ack        4 bytes  uint32 (0 = none)
# timestamp      4 bytes  uint32 (epoch seconds)
# checksum       1 byte   sum(payload) % 256
# -----------------------------

import struct

# Map Types -> small int codes
TYPE_TO_CODE = {Types.MISSION.value: 0, Types.UPDATE.value: 1}
CODE_TO_TYPE = {v: k for k, v in TYPE_TO_CODE.items()}

# Map Commands -> small int ids (1..N). 0 reserved for empty slot
COMMAND_TO_ID = {c.value: i + 1 for i, c in enumerate(Commands)}
ID_TO_COMMAND = {v: k for k, v in COMMAND_TO_ID.items()}

# struct definitions
PAYLOAD_STRUCT = "<2s I B 16s 8s B 4B B f f f H H B I I"
# final STRUCT with checksum
STRUCT_FORMAT = PAYLOAD_STRUCT + " B"

PAYLOAD_SIZE = struct.calcsize(PAYLOAD_STRUCT)
TOTAL_SIZE = struct.calcsize(STRUCT_FORMAT)


def encode_missionlink_bytes(data: dict) -> bytes:
    """Encode a missionlink dict into a fixed-size binary message (bytes).

    Returns TOTAL_SIZE bytes.
    """
    header = b"ML"

    seq = int(data.get("seq", 0)) & 0xFFFFFFFF

    type_str = data.get("type", Types.MISSION.value)
    type_code = TYPE_TO_CODE.get(type_str, 0)

    # mission_id and rover_id - fixed-width ASCII/utf-8 fields
    mission_id = str(data.get("mission_id", "")).encode("utf-8")[:16]
    mission_id = mission_id.ljust(16, b"\x00")
    rover_id = str(data.get("rover_id", "")).encode("utf-8")[:8]
    rover_id = rover_id.ljust(8, b"\x00")

    # commands - up to 4 command ids
    raw_cmd = data.get("command", Commands.REPORT_STATUS.value)
    if isinstance(raw_cmd, (list, tuple)):
        cmds = [str(c) for c in raw_cmd]
    else:
        cmds = [str(raw_cmd)]

    cmd_ids = []
    for c in cmds[:4]:
        cmd_ids.append(COMMAND_TO_ID.get(c, 0))
    # pad to 4
    while len(cmd_ids) < 4:
        cmd_ids.append(0)
    cmd_count = sum(1 for x in cmd_ids if x != 0)

    # parameters: position
    params = data.get("parameters", {}) or {}
    pos = params.get("position")
    if pos:
        # MOVE_TO usa coordenadas
        has_position = 1
        r = float(pos.get("r", 0.0))
        theta = float(pos.get("theta", 0.0))
        phi = float(pos.get("phi", 0.0))
    elif data.get("type") == Types.UPDATE.value and "progress" in params:
        # Reaproveita campos r/theta/phi para transportar progresso em UPDATE
        has_position = 1
        r = float(params.get("progress", 0.0))
        theta = float(params.get("step", 0.0)) if isinstance(params.get("step"), (int, float)) else 0.0
        phi = 0.0
    else:
        has_position = 0
        r = theta = phi = 0.0

    duration = 0 if data.get("duration") in (None, "") else int(data.get("duration", 0)) & 0xFFFF
    updates = 0 if data.get("updates") in (None, "") else int(data.get("updates", 0)) & 0xFFFF

    requires_ack = 1 if data.get("requires_ack", True) else 0

    seq_ack = 0 if data.get("seq_ack") in (None, "") else int(data.get("seq_ack", 0)) & 0xFFFFFFFF

    # timestamp: accept int epoch seconds or 0
    timestamp = int(data.get("timestamp", 0)) & 0xFFFFFFFF

    # pack payload without checksum
    payload = struct.pack(
        PAYLOAD_STRUCT,
        header,
        seq,
        type_code,
        mission_id,
        rover_id,
        cmd_count,
        cmd_ids[0], cmd_ids[1], cmd_ids[2], cmd_ids[3],
        has_position,
        r, theta, phi,
        duration,
        updates,
        requires_ack,
        seq_ack,
        timestamp,
    )

    checksum = sum(payload) % 256

    msg = payload + struct.pack("B", checksum)
    return msg


def decode_missionlink_bytes(binary_msg: bytes) -> dict:
    """Decode a binary missionlink message (bytes) into a dict.

    Expects exactly TOTAL_SIZE bytes.
    """
    if len(binary_msg) != TOTAL_SIZE:
        raise ValueError(f"Mensagem inválida: tamanho {len(binary_msg)} != {TOTAL_SIZE}")

    unpacked = struct.unpack(STRUCT_FORMAT, binary_msg)
    # unpacked order corresponds to PAYLOAD_STRUCT fields + checksum
    (
        proto_raw,
        seq,
        type_code,
        mission_id_raw,
        rover_id_raw,
        cmd_count,
        cmd1, cmd2, cmd3, cmd4,
        has_position,
        r, theta, phi,
        duration,
        updates,
        requires_ack,
        seq_ack,
        timestamp,
        checksum,
    ) = unpacked

    recalculated = sum(binary_msg[:-1]) % 256

    proto = proto_raw.decode(errors="ignore").rstrip("\x00")
    mission_id = mission_id_raw.decode(errors="ignore").rstrip("\x00")
    rover_id = rover_id_raw.decode(errors="ignore").rstrip("\x00")

    cmd_ids = [cmd1, cmd2, cmd3, cmd4]
    commands = [ID_TO_COMMAND.get(cid) for cid in cmd_ids if cid != 0]

    decoded = {
        "protocol": proto,
        "seq": int(seq),
        "type": CODE_TO_TYPE.get(type_code, Types.MISSION.value),
        "mission_id": mission_id,
        "rover_id": rover_id,
        "commands": commands,
        "parameters": {},
        "duration": int(duration) if duration != 0 else None,
        "updates": int(updates) if updates != 0 else None,
        "requires_ack": bool(requires_ack),
        "seq_ack": int(seq_ack) if seq_ack != 0 else None,
        "timestamp": int(timestamp),
        "checksum": int(checksum),
        "checksum_valid": (checksum == recalculated),
    }

    if has_position:
        if decoded["type"] == Types.UPDATE.value:
            decoded["parameters"]["progress"] = r
            if theta != 0.0:
                decoded["parameters"]["step"] = theta
        else:
            decoded["parameters"]["position"] = {"r": r, "theta": theta, "phi": phi}

    if not decoded["checksum_valid"]:
        print(f"[Aviso] Checksum incorreto: esperado {recalculated}, recebido {checksum}.")

    decoded["type_valid"] = decoded["type"] in [t.value for t in Types]
    decoded["commands_valid"] = all(c in [c2.value for c2 in Commands] for c in decoded["commands"])

    return decoded

# Keep original text-based encode/decode for backward compatibility (no changes)
