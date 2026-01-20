"""
Cliente simples (CLI) para consultar a Observation API exposta pela MotherShip.
"""
import argparse
import os
import time
from datetime import datetime
from typing import Dict, List

import requests
import json

DEFAULT_API_URL = os.getenv("OBS_API_URL", "http://172.16.1.1:8000")


def _clear():
    # Limpa o terminal antes de imprimir novo estado
    print("\033c", end="")


def _fmt_ts(ts: int) -> str:
    if not ts:
        return "-"
    try:
        return datetime.fromtimestamp(int(ts)).strftime("%H:%M:%S")
    except Exception:
        return "-"


def _fmt_hhmm(value) -> str:
    """Formata timestamps HHMM (inteiro) enviados na telemetria."""
    try:
        iv = int(value)
        hh = iv // 100
        mm = iv % 100
        if 0 <= hh < 24 and 0 <= mm < 60:
            return f"{hh:02d}:{mm:02d}"
    except Exception:
        pass
    return "-"


def _render_table(headers: list[str], rows: list[list[str]]) -> str:
    """Renderiza uma tabela simples em texto."""
    widths = [len(h) for h in headers]
    for row in rows:
        for i, col in enumerate(row):
            widths[i] = max(widths[i], len(str(col)))

    def fmt_row(cols):
        return " | ".join(str(c).ljust(widths[i]) for i, c in enumerate(cols))

    line = "-+-".join("-" * w for w in widths)
    out = [fmt_row(headers), line]
    out.extend(fmt_row(r) for r in rows)
    return "\n".join(out)


def _print_rovers_from_telemetry(telemetry: Dict):
    print("\n== Rovers (telemetria) ==")
    if not telemetry:
        print("Sem registos de telemetria ainda.")
        return

    headers = [
        "Rover",
        "Status",
        "Speed m/s",
        "Bat %",
        "Power kW",
        "Charge",
        "Temp °C",
        "Data Samp/Ima/Vid",
        "Pos r/θ/φ",
        "Hora planeta",
        "Última atualização",
    ]
    rows = []

    for rover_id in sorted(telemetry.keys(), key=str):
        entry = telemetry[rover_id] or {}
        data = entry.get("data", {}) or {}
        pos = data.get("position", {}) or {}
        dc = data.get("data_collected", {}) or {}
        speed = data.get("speed_mps")
        status = data.get("status") or "-"
        battery = data.get("battery")
        charging = data.get("charging_mode")
        temp = data.get("temperature_rover")
        power = data.get("power_consumption_kw")
        ts_recv = _fmt_ts(entry.get("received_at"))
        ts_planet = data.get("timestamp_hhmm") or _fmt_hhmm(data.get("timestamp"))
        rows.append(
            [
                rover_id,
                status,
                str(speed),
                str(battery),
                str(power),
                str(charging),
                str(temp),
                f"{dc.get('samples')}/{dc.get('images')}/{dc.get('videos')}",
                f"{pos.get('r')}/{pos.get('theta')}/{pos.get('phi')}",
                ts_planet,
                ts_recv,
            ]
        )

    print(_render_table(headers, rows))


def _print_missions(missions: List[Dict]):
    print("\n== Missões ==")
    if not missions:
        print("Sem missões registadas.")
        return
    headers = ["Missão", "Rover", "Status", "Prog %", "Passos", "Parâmetros", "Última atualização"]
    rows = []
    for m in missions:
        cmds = m.get("commands") or []
        steps = m.get("steps") or []
        if steps:
            cmds = [str(s.get("command") or s.get("cmd") or "") for s in steps if isinstance(s, dict)]
        cmd_str = ", ".join(str(c) for c in cmds if c)
        params = m.get("parameters") or {}
        if not params and steps:
            # Apanha parâmetros do primeiro passo se existirem
            params = steps[0].get("parameters", {})
        rows.append(
            [
                m.get("mission_id"),
                m.get("rover_id"),
                m.get("status"),
                m.get("progress"),
                cmd_str,
                json.dumps(params),
                _fmt_ts(m.get("last_update")),
            ]
        )
    print(_render_table(headers, rows))


def _print_telemetry(telemetry: Dict):
    print("\n== Última telemetria ==")
    if not telemetry:
        print("Sem telemetria recebida.")
        return
    for rover_id, entry in telemetry.items():
        ts = _fmt_ts(entry.get("received_at"))
        status = entry.get("data", {}).get("status")
        battery = entry.get("data", {}).get("battery")
        pos = entry.get("data", {}).get("position", {})
        print(
            f"- Rover {rover_id}: status={status} bat={battery}% "
            f"pos(r={pos.get('r')},θ={pos.get('theta')},φ={pos.get('phi')}) @ {ts}"
        )


def fetch_state(base_url: str) -> Dict:
    url = base_url.rstrip("/")
    resp = requests.get(f"{url}/state", timeout=5)
    resp.raise_for_status()
    return resp.json()


def main():
    parser = argparse.ArgumentParser(description="GroundControl CLI - Observation API client")
    parser.add_argument("--url", default=DEFAULT_API_URL, help="Base URL da Observation API (default: %(default)s)")
    parser.add_argument("--watch", type=int, default=0, help="Intervalo em segundos para atualização contínua")
    args = parser.parse_args()

    while True:
        try:
            state = fetch_state(args.url)
        except Exception as exc:
            print(f"[ERRO] Falha ao contactar API ({args.url}): {exc}")
            if args.watch <= 0:
                return
            time.sleep(max(1, args.watch))
            continue

        _clear()
        telem = state.get("telemetry", {})
        _print_rovers_from_telemetry(telem)
        _print_missions(state.get("missions", []))
        _print_telemetry(telem)

        if args.watch <= 0:
            break
        time.sleep(max(1, args.watch))


if __name__ == "__main__":
    main()
