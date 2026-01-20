"""
GroundControl web dashboard for the Observation API.
Serves a lightweight Flask app that proxies the API and renders
live mission/telemetry data with periodic refresh in the browser.
"""

import argparse
import os
import shlex
import shutil
import subprocess
import textwrap
import threading
import time
import webbrowser
import json
from pathlib import Path
from urllib import request as urllib_request
from urllib.error import URLError
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from typing import Any, Dict, Optional

try:
    import requests  # type: ignore
except Exception:  # pragma: no cover - fallback to urllib if needed
    requests = None  # type: ignore

try:
    from flask import Flask, jsonify, render_template_string  # type: ignore
except Exception:  # pragma: no cover - fallback server without Flask
    Flask = None  # type: ignore
    jsonify = None  # type: ignore
    render_template_string = None  # type: ignore

DEFAULT_API_URL = os.getenv("OBS_API_URL", "http://172.16.1.1:8000")
DEFAULT_HOST = os.getenv("GC_WEB_HOST", "0.0.0.0")
DEFAULT_PORT = int(os.getenv("GC_WEB_PORT", "8050"))
DEFAULT_REFRESH = int(os.getenv("GC_REFRESH_SECS", "5"))
DEFAULT_OPEN = os.getenv("GC_WEB_OPEN", "1")
DEFAULT_URL_OVERRIDE = os.getenv("GC_WEB_URL")
DEFAULT_VCMD_PROXY = os.getenv("GC_WEB_VCMD_PROXY", "0")
VCMD_PROXY_CONFIG: Dict[str, Any] = {
    "enabled": False,
    "session_path": None,
    "vcmd_path": "vcmd",
}
DEFAULT_HOST_FORWARD_PORT = int(os.getenv("GC_HOST_PORT", str(DEFAULT_PORT)))
DEFAULT_NODE_IP = os.getenv("GC_NODE_IP", "172.16.2.2")
DEFAULT_BOOTSTRAP_FLAG = os.getenv("GC_WEB_BOOTSTRAP", "0")
DEFAULT_SESSION_HINT = os.getenv("PYCORE_SESSION")
DEFAULT_REMOTE_URL = os.getenv("GC_REMOTE_URL")
GROUND_CONTROL_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = GROUND_CONTROL_DIR.parent
REQUIREMENTS_CANDIDATES = [
  Path(os.getenv("REQ_FILE_VOL", "/volume/TP2_CC/requirements.txt")),
  PROJECT_ROOT / "requirements.txt",
]


HTML_TEMPLATE = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>GroundControl Dashboard</title>
  <style>
    @import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;600;700&display=swap');
    :root {
      --bg1: #f4f7ff;
      --bg2: #e8f6ef;
      --card: rgba(255, 255, 255, 0.9);
      --border: rgba(15, 23, 42, 0.08);
      --text: #0f172a;
      --muted: #4b5563;
      --accent: #0ea5e9;
      --accent-2: #f97316;
      --success: #22c55e;
      --warning: #f59e0b;
      --danger: #ef4444;
      --shadow: 0 18px 45px rgba(15, 23, 42, 0.08);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: 'Space Grotesk', 'Trebuchet MS', 'Segoe UI', sans-serif;
      color: var(--text);
      background: radial-gradient(120% 120% at 20% 20%, var(--bg1), #eef6ff 45%, var(--bg2));
      min-height: 100vh;
    }
    .wrap {
      max-width: 1200px;
      margin: 0 auto;
      padding: 32px 20px 48px;
    }
    .section {
      margin-bottom: 24px;
    }
    .hero {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      margin-bottom: 28px;
    }
    .eyebrow {
      letter-spacing: 0.12em;
      text-transform: uppercase;
      font-size: 12px;
      color: var(--accent-2);
      margin: 0 0 4px 0;
      font-weight: 700;
    }
    h1 {
      font-size: clamp(26px, 4vw, 34px);
      margin: 0 0 6px 0;
    }
    .subtitle {
      margin: 0;
      color: var(--muted);
      max-width: 560px;
    }
    .hero-actions {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }
    .pill {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 10px 14px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 999px;
      box-shadow: var(--shadow);
      font-weight: 600;
      color: var(--muted);
    }
    .pill .dot {
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: var(--success);
      box-shadow: 0 0 0 6px rgba(34, 197, 94, 0.12);
      display: inline-block;
    }
    button {
      border: none;
      border-radius: 12px;
      padding: 12px 16px;
      font-weight: 700;
      background: linear-gradient(120deg, var(--accent), #36b0ff);
      color: white;
      box-shadow: var(--shadow);
      cursor: pointer;
      transition: transform 0.15s ease, box-shadow 0.2s ease;
    }
    button:hover { transform: translateY(-1px); box-shadow: 0 20px 50px rgba(14,165,233,0.25); }
    button:active { transform: translateY(0); }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 18px;
    }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px;
      box-shadow: var(--shadow);
      backdrop-filter: blur(6px);
      animation: floatIn 0.6s ease;
    }
    .card.full {
      grid-column: 1 / -1;
    }
    .card + .card {
      margin-top: 12px;
    }
    .card-head {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 12px;
    }
    .card h3 {
      margin: 0;
      font-size: 20px;
    }
    .stat-number {
      font-size: 34px;
      font-weight: 700;
      margin: 4px 0 2px 0;
    }
    .stat-label {
      margin: 0;
      color: var(--muted);
    }
    .table {
      width: 100%;
      border-collapse: collapse;
    }
    .table .row {
      display: grid;
      grid-template-columns: repeat(10, minmax(70px, 1fr));
      padding: 12px 0;
      border-bottom: 1px solid var(--border);
      align-items: center;
      gap: 6px;
      font-size: 14px;
    }
    .table .row.head {
      font-weight: 700;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.03em;
      font-size: 12px;
    }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 6px 10px;
      border-radius: 10px;
      font-weight: 700;
      font-size: 12px;
    }
    .badge.ok { background: rgba(34,197,94,0.14); color: #15803d; }
    .badge.warn { background: rgba(245,158,11,0.16); color: #9a5d00; }
    .badge.danger { background: rgba(239,68,68,0.16); color: #b42318; }
    .progress {
      width: 100%;
      height: 8px;
      border-radius: 999px;
      background: rgba(15,23,42,0.06);
      overflow: hidden;
    }
    .progress span {
      display: block;
      height: 100%;
      border-radius: inherit;
      background: linear-gradient(120deg, var(--accent), var(--accent-2));
    }
    .list {
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .mission {
      padding: 12px;
      border: 1px solid var(--border);
      border-radius: 12px;
    }
    .mission h4 {
      margin: 0 0 4px 0;
    }
    .mission .meta {
      color: var(--muted);
      font-size: 13px;
      margin: 0 0 8px 0;
    }
    .mission .commands {
      font-family: 'Space Grotesk', monospace;
      background: rgba(15,23,42,0.04);
      padding: 8px 10px;
      border-radius: 10px;
      font-size: 13px;
      margin: 0;
    }
    .telemetry {
      padding: 12px;
      border: 1px solid var(--border);
      border-radius: 12px;
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 6px 14px;
      font-size: 14px;
    }
    .telemetry .title {
      grid-column: 1 / -1;
      font-weight: 700;
      margin-bottom: 4px;
    }
    /* Ajustes de alinhamento na tabela de missões */
    #missions-table .row div:nth-child(5),
    #missions-table .row div:nth-child(6) {
      text-align: center;
    }
    #missions-table .row div:last-child {
      text-align: right;
    }
    .muted { color: var(--muted); }
    .small { font-size: 12px; }
    .error {
      background: rgba(239, 68, 68, 0.12);
      color: #b42318;
      padding: 10px 12px;
      border-radius: 10px;
      border: 1px solid rgba(239, 68, 68, 0.3);
      font-weight: 600;
    }
    @keyframes floatIn {
      from { opacity: 0; transform: translateY(6px); }
      to { opacity: 1; transform: translateY(0); }
    }
    @media (max-width: 900px) {
      .table .row { grid-template-columns: repeat(2, 1fr); }
      .table .row.head { display: none; }
      .table .row span { font-weight: 600; }
    }
  </style>
</head>
<body>
  <div class="wrap">
    <header class="hero">
      <div>
        <p class="eyebrow">GroundControl</p>
        <h1>Observation API Dashboard</h1>
        <p class="subtitle">Monitor rovers, missions and incoming telemetry.</p>
      </div>
      <div class="hero-actions">
        <div class="pill"><span class="dot"></span><span id="api-url-text">{{ obs_api_url }}</span></div>
        <div class="pill" id="updated-at">Syncing...</div>
        <button id="refresh-btn" type="button">Refresh now</button>
      </div>
    </header>

    <section class="grid section">
      <div class="card stat">
        <p class="eyebrow">Rovers</p>
        <div class="stat-number" id="stat-rovers">0</div>
        <p class="stat-label">tracked in store</p>
      </div>
      <div class="card stat">
        <p class="eyebrow">Missions</p>
        <div class="stat-number" id="stat-missions">0</div>
        <p class="stat-label">latest mission updates</p>
      </div>
      <div class="card stat">
        <p class="eyebrow">Telemetry</p>
        <div class="stat-number" id="stat-telemetry">0</div>
        <p class="stat-label">packets cached</p>
      </div>
    </section>

    <section class="section">
      <div class="card full">
        <div class="card-head">
          <div>
            <p class="eyebrow">Telemetry</p>
            <h3>Rovers (telemetry)</h3>
          </div>
        </div>
        <div class="table" id="telemetry-table"></div>
      </div>
    </section>

    <section class="section">
      <div class="card full">
        <div class="card-head">
          <div>
            <p class="eyebrow">Missions</p>
            <h3>Assignments & progress</h3>
          </div>
        </div>
        <div class="table" id="missions-table"></div>
      </div>
    </section>

    <section class="section">
      <div class="card full">
        <div class="card-head">
          <div>
            <p class="eyebrow">Missions</p>
            <h3>Completed missions</h3>
          </div>
        </div>
        <div class="table" id="missions-completed-table"></div>
      </div>
    </section>

    <div id="error-box"></div>
  </div>

  <script>
    const REFRESH_MS = {{ refresh_seconds }} * 1000;
    const BASE_PATH = (() => {
      const path = window.location.pathname || "/";
      if (path === "/") return "";
      return path.endsWith("/") ? path.slice(0, -1) : path;
    })();
    const API_STATE_URL = `${BASE_PATH}/api/state`;

    const telemetryTable = document.getElementById('telemetry-table');
    const missionsTable = document.getElementById('missions-table');
    const missionsCompletedTable = document.getElementById('missions-completed-table');
    const errorBox = document.getElementById('error-box');
    const updatedAt = document.getElementById('updated-at');
    const statRovers = document.getElementById('stat-rovers');
    const statMissions = document.getElementById('stat-missions');
    const statTelemetry = document.getElementById('stat-telemetry');

    function fmtTime(ts) {
      if (!ts) return '-';
      const d = new Date(ts * 1000);
      return d.toLocaleTimeString();
    }
    function fmtPercent(val) {
      if (val === null || val === undefined || Number.isNaN(val)) return '-';
      return `${Math.round(Number(val))}%`;
    }
    function batteryBadge(val) {
      if (val === null || val === undefined) return '<span class="badge warn">-</span>';
      const num = Number(val);
      let cls = 'ok';
      if (num < 25) cls = 'danger';
      else if (num < 50) cls = 'warn';
      return `<span class="badge ${cls}">${num}%</span>`;
    }
    function missionStatusBadge(status) {
      if (!status) return '';
      const s = String(status).toUpperCase();
      let cls = 'ok';
      if (s.includes('PAUSE') || s.includes('WARN')) cls = 'warn';
      if (s.includes('ERR') || s.includes('FAIL')) cls = 'danger';
      return `<span class="badge ${cls}">${status}</span>`;
    }
    function renderTelemetry(telemetry) {
      const keys = telemetry ? Object.keys(telemetry) : [];
      if (!keys.length) {
        telemetryTable.innerHTML = '<div class="muted">Waiting for telemetry...</div>';
        return;
      }
      const head = `
        <div class="row head" style="grid-template-columns: 0.8fr 1fr 1fr 0.8fr 1fr 1fr 1fr 1.2fr 1.2fr 1.2fr 1.2fr;">
          <div>Rover</div><div>Status</div><div>Speed m/s</div><div>Battery %</div><div>Power kW</div><div>Charge</div><div>Temperature °C</div><div>Data Samp/Img/Vid</div><div>Position r/θ/φ</div><div>Planet time</div><div>Last update</div>
        </div>`;
      const rows = keys.sort().map(k => {
        const entry = telemetry[k] || {};
        const data = entry.data || {};
        const pos = data.position || {};
        const dc = data.data_collected || {};
        return `
          <div class="row" style="grid-template-columns: 0.8fr 1fr 1fr 0.8fr 1fr 1fr 1fr 1.2fr 1.2fr 1.2fr 1.2fr;">
            <div><strong>${k}</strong></div>
            <div>${data.status || '-'}</div>
            <div>${data.speed_mps ?? '-'}</div>
            <div>${batteryBadge(data.battery)}</div>
            <div>${data.power_consumption_kw ?? '-'}</div>
            <div>${data.charging_mode || '-'}</div>
            <div>${data.temperature_rover ?? '-'}</div>
            <div>${dc.samples ?? '-'} / ${dc.images ?? '-'} / ${dc.videos ?? '-'}</div>
            <div>${pos.r ?? '-'} / ${pos.theta ?? '-'} / ${pos.phi ?? '-'}</div>
            <div>${data.timestamp_hhmm || data.timestamp || '-'}</div>
            <div>${fmtTime(entry.received_at)}</div>
          </div>`;
      }).join("");
      telemetryTable.innerHTML = head + rows;
    }
    function renderMissions(missions) {
      if (!Array.isArray(missions) || !missions.length) {
        missionsTable.innerHTML = '<div class="muted">No missions recorded.</div>';
        return;
      }
      const head = `
        <div class="row head" style="grid-template-columns: 1fr 0.9fr 0.8fr 0.8fr 0.8fr 1.2fr 1.4fr 1.4fr 1fr;">
          <div>Mission</div><div>Mission ID</div><div>Rover</div><div>Status</div><div>Progress %</div><div>Duration (min)</div><div>Tasks</div><div>Parameters</div><div>Last update</div>
        </div>`;
      const rows = missions.slice().sort((a,b) => {
        const ai = (a.mission_id || '').toString();
        const bi = (b.mission_id || '').toString();
        return ai.localeCompare(bi, undefined, { numeric: true });
      }).map(m => {
        const commands = m.commands || [];
        const steps = m.steps || [];
        const cmdStr = steps.length
          ? steps.map(s => s.command || s.cmd || '').filter(Boolean).join(', ')
          : commands.filter(Boolean).join(', ');
        const params = m.parameters || (steps[0] && steps[0].parameters) || {};
        return `
          <div class="row" style="grid-template-columns: 1fr 0.9fr 0.8fr 0.8fr 0.8fr 1.2fr 1.4fr 1.4fr 1fr;">
            <div><strong>${m.mission_name || m.mission_id || '-'}</strong></div>
            <div>${m.mission_id || '-'}</div>
            <div>${m.rover_id || '-'}</div>
            <div>${missionStatusBadge(m.status)}</div>
            <div>${fmtPercent(m.progress)}</div>
            <div>${m.duration ?? '-'}</div>
            <div>${cmdStr || '-'}</div>
            <div>${JSON.stringify(params) || '{}'}</div>
            <div>${fmtTime(m.last_update)}</div>
          </div>`;
      }).join("");
      missionsTable.innerHTML = head + rows;
    }
    function renderCompletedMissions(missions) {
      if (!Array.isArray(missions) || !missions.length) {
        missionsCompletedTable.innerHTML = '<div class="muted">No completed missions yet.</div>';
        return;
      }
      const head = `
        <div class="row head" style="grid-template-columns: 1fr 0.9fr 0.8fr 0.8fr 0.8fr 1.4fr 1.2fr 1fr;">
          <div>Mission</div><div>Mission ID</div><div>Rover</div><div>Status</div><div>Progress %</div><div>Duration (min)</div><div>Parameters</div><div>Completed at</div>
        </div>`;
      const rows = missions.map(m => {
        const params = m.parameters || {};
        return `
          <div class="row" style="grid-template-columns: 1fr 0.9fr 0.8fr 0.8fr 0.8fr 1.4fr 1.2fr 1fr;">
            <div><strong>${m.mission_name || m.mission_id || '-'}</strong></div>
            <div>${m.mission_id || '-'}</div>
            <div>${m.rover_id || '-'}</div>
            <div>${missionStatusBadge(m.status)}</div>
            <div>${fmtPercent(m.progress)}</div>
            <div>${m.duration ?? '-'}</div>
            <div>${JSON.stringify(params) || '{}'}</div>
            <div>${fmtTime(m.completed_at)}</div>
          </div>`;
      }).join("");
      missionsCompletedTable.innerHTML = head + rows;
    }
    function renderStats(state) {
      const rovers = state.rovers || [];
      const missions = state.missions || [];
      const telemetry = state.telemetry || {};
      const telemCount = Object.keys(telemetry || {}).length;
      statRovers.textContent = telemCount || rovers.length;
      statMissions.textContent = missions.length;
      statTelemetry.textContent = telemCount;
    }
    function setError(message) {
      if (!message) {
        errorBox.innerHTML = '';
        return;
      }
      errorBox.innerHTML = `<div class="error">${message}</div>`;
    }
    async function fetchState() {
      try {
        const resp = await fetch(API_STATE_URL, { cache: 'no-store' });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || resp.statusText);
        renderTelemetry(data.telemetry || {});
        renderMissions(data.missions || []);
        renderCompletedMissions(data.missions_completed || []);
        renderStats(data);
        setError('');
        const ts = data.generated_at ? fmtTime(data.generated_at) : new Date().toLocaleTimeString();
        updatedAt.textContent = `Updated ${ts}`;
      } catch (err) {
        setError(`Failed to sync with Observation API (${API_STATE_URL}): ${err.message || err}`);
        updatedAt.textContent = 'Sync failed';
        telemetryTable.innerHTML = '';
        missionsTable.innerHTML = '';
      }
    }
    document.getElementById('refresh-btn').addEventListener('click', fetchState);
    fetchState();
    setInterval(fetchState, REFRESH_MS);
  </script>
</body>
</html>
"""


def _open_browser_url(url: str, enabled: bool, delay: float = 0.0) -> None:
  if not enabled:
    print("[GroundControl] GC_WEB_OPEN=0, não abrir browser automaticamente.")
    return

  def _launch():
    try:
      if shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    except Exception:
      pass
    try:
      if shutil.which("open"):
        subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    except Exception:
      pass
    webbrowser.open(url)

  print(f"[GroundControl] A abrir dashboard em {url} ...")
  if delay > 0:
    threading.Timer(delay, _launch).start()
  else:
    threading.Thread(target=_launch, daemon=True).start()


def _wait_for_dashboard_url(url: str, timeout: int = 10) -> bool:
  deadline = time.time() + timeout
  target = url.rstrip("/")
  health = f"{target}/healthz"
  while time.time() < deadline:
    for endpoint in (health, target):
      try:
        with urllib_request.urlopen(endpoint, timeout=2):
          return True
      except URLError:
        continue
      except Exception:
        continue
    time.sleep(1)
  return False


def _detect_session_path(provided: Optional[str] = None) -> Optional[str]:
  if provided:
    hint = Path(provided)
    if hint.exists():
      return str(hint)
  tmp_dir = Path("/tmp")
  candidates = []
  for entry in tmp_dir.glob("pycore.*"):
    try:
      candidates.append((entry.stat().st_mtime, entry))
    except FileNotFoundError:
      continue
  for _, path in sorted(candidates, key=lambda tup: tup[0], reverse=True):
    if path.is_dir():
      return str(path)
  return None


def _requirements_path() -> Optional[Path]:
  for candidate in REQUIREMENTS_CANDIDATES:
    if candidate and candidate.exists():
      return candidate
  return None


def _fetch_state_via_vcmd(api_url: str, session_path: str, vcmd_path: str) -> Optional[Dict[str, Any]]:
    url = api_url.rstrip("/") + "/state"
    try:
        proc = subprocess.run(
            [vcmd_path, "-c", f"{session_path}/GroundControl", "--", "curl", "-s", "--max-time", "3", url],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        return json.loads(proc.stdout)
    except Exception:
        return None


def _ensure_gc_deps(session_path: str, vcmd_cmd: str) -> None:
  req_path = _requirements_path()
  if not req_path:
    return

  print("[INIT] A verificar dependências no nó GroundControl...")
  check = subprocess.run(
    [vcmd_cmd, "-c", f"{session_path}/GroundControl", "--", "python3", "-c", "import importlib.util, sys; missing=[m for m in ('flask','requests') if importlib.util.find_spec(m) is None]; sys.exit(1 if missing else 0)"] ,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
  )
  if check.returncode == 0:
    print("[OK] Dependências já instaladas no nó GroundControl.")
    return

  log_hint = "/tmp/gc_deps_install.log"
  print(f"[INIT] A instalar dependências (log dentro do nó: {log_hint})...")
  install = subprocess.run(
    [
      vcmd_cmd,
      "-c",
      f"{session_path}/GroundControl",
      "--",
      "pip3",
      "install",
      "--user",
      "-r",
      str(req_path),
    ],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
  )
  if install.returncode == 0:
    print("[OK] Dependências instaladas.")
  else:
    print("[WARN] Falha ao instalar dependências; verifique o log dentro do nó GroundControl.")


def _remote_client_running(session_path: str, vcmd_cmd: str) -> bool:
  result = subprocess.run(
    [vcmd_cmd, "-c", f"{session_path}/GroundControl", "--", "pgrep", "-f", "GroundControl/client_web.py"],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
  )
  return result.returncode == 0


def _launch_remote_dashboard(args, session_path: str, log_path: Path, remote_url: str) -> bool:
  cmd = textwrap.dedent(
    f"""
    cd {shlex.quote(str(GROUND_CONTROL_DIR))}
    OBS_API_URL={shlex.quote(args.api_url)} GC_WEB_HOST=0.0.0.0 GC_WEB_PORT={args.port} GC_WEB_URL={shlex.quote(remote_url)} GC_WEB_OPEN=0 GC_WEB_BOOTSTRAP=0 \
python3 client_web.py --api-url {shlex.quote(args.api_url)} --host 0.0.0.0 --port {args.port} --refresh {args.refresh} --no-open-browser --no-bootstrap
    """
  ).strip()
  log_path.parent.mkdir(parents=True, exist_ok=True)
  log_file = log_path.open("ab")
  try:
    subprocess.Popen(
      [args.vcmd_path, "-c", f"{session_path}/GroundControl", "--", "bash", "-lc", cmd],
      stdout=log_file,
      stderr=subprocess.STDOUT,
    )
    print(f"[OK] client_web iniciado no nó GroundControl (log: {log_path}).")
    return True
  except Exception as exc:
    print(f"[ERRO] Falha ao iniciar client_web no nó GroundControl: {exc}")
    return False
  finally:
    log_file.close()


def _start_forwarder(session_path: str, target_port: int, listen_port: int, vcmd_cmd: str) -> bool:
  if listen_port <= 0:
    return False
  log_path = Path(session_path) / "logs" / "gc_web_forward.log"
  log_path.parent.mkdir(parents=True, exist_ok=True)
  log_file = log_path.open("ab")
  if shutil.which("socat"):
    forward_cmd = (
      f'socat TCP-LISTEN:{listen_port},fork,reuseaddr,bind=0.0.0.0 '
      f'EXEC:"{vcmd_cmd} -c {session_path}/GroundControl -- socat STDIO TCP:127.0.0.1:{target_port}"'
    )
    try:
      subprocess.Popen(
        ["bash", "-lc", forward_cmd],
        stdout=log_file,
        stderr=subprocess.STDOUT,
      )
      print(
        f"[OK] Forward ativo host:localhost:{listen_port} -> GroundControl:127.0.0.1:{target_port} (log: {log_path})."
      )
      return True
    except Exception as exc:
      print(f"[WARN] Falha ao iniciar socat para forward: {exc}")
      return False
    finally:
      log_file.close()

  python_bridge = textwrap.dedent(
    f"""
    import socket
    import threading
    import subprocess

    SESSION_PATH = {session_path!r}
    TARGET_PORT = {target_port}
    LISTEN_PORT = {listen_port}
    VCMD = {vcmd_cmd!r}

    NODE_PY = \"\"\"import socket,sys,threading
PORT={target_port}
s=socket.create_connection(('127.0.0.1',PORT))
fin=sys.stdin.buffer
fout=sys.stdout.buffer
def to_sock():
  try:
    while True:
      data=fin.read(4096)
      if not data: break
      s.sendall(data)
  except Exception:
    pass
  try:
    s.shutdown(socket.SHUT_WR)
  except Exception:
    pass
def from_sock():
  try:
    while True:
      data=s.recv(4096)
      if not data: break
      fout.write(data); fout.flush()
  except Exception:
    pass
t1=threading.Thread(target=to_sock,daemon=True); t1.start()
from_sock()
\"\"\"

    def handle_client(conn, addr):
      try:
        proc = subprocess.Popen(
          [VCMD, "-c", SESSION_PATH + "/GroundControl", "--", "python3", "-u", "-c", NODE_PY],
          stdin=subprocess.PIPE,
          stdout=subprocess.PIPE,
        )
      except Exception:
        conn.close()
        return

      def pipe_in():
        try:
          while True:
            data = conn.recv(4096)
            if not data:
              break
            proc.stdin.write(data)
            proc.stdin.flush()
        except Exception:
          pass
        try:
          proc.stdin.close()
        except Exception:
          pass

      def pipe_out():
        try:
          while True:
            data = proc.stdout.read(4096)
            if not data:
              break
            conn.sendall(data)
        except Exception:
          pass

      t1 = threading.Thread(target=pipe_in, daemon=True)
      t2 = threading.Thread(target=pipe_out, daemon=True)
      t1.start()
      t2.start()
      t1.join()
      try:
        proc.terminate()
      except Exception:
        pass
      conn.close()

    def main():
      srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
      srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
      srv.bind(("0.0.0.0", LISTEN_PORT))
      srv.listen(20)
      print("[forward] host:localhost:{0} -> GroundControl:127.0.0.1:{1}".format(LISTEN_PORT, TARGET_PORT))
      while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()

    if __name__ == "__main__":
      main()
    """
  ).strip()
  try:
    subprocess.Popen(["python3", "-c", python_bridge], stdout=log_file, stderr=subprocess.STDOUT)
    print(
      f"[OK] Forward Python ativo host:localhost:{listen_port} -> GroundControl:127.0.0.1:{target_port} (log: {log_path})."
    )
    return True
  except Exception as exc:
    print(f"[WARN] Falha ao iniciar forward Python: {exc}")
    return False
  finally:
    log_file.close()


def _bootstrap_core_dashboard(args) -> bool:
  session_path = _detect_session_path(args.session_path)
  if not session_path:
    print("[WARN] Nenhuma sessão CORE encontrada; a correr dashboard localmente.")
    return False

  gc_socket = Path(session_path) / "GroundControl"
  if not gc_socket.exists():
    print(f"[WARN] Nó GroundControl não encontrado em {session_path}; a correr localmente.")
    return False

  if not shutil.which(args.vcmd_path):
    print("[WARN] vcmd não encontrado no host; a correr dashboard localmente.")
    return False

  _ensure_gc_deps(session_path, args.vcmd_path)

  log_path = Path(session_path) / "logs" / "gc_client_web.log"
  remote_url = args.remote_dashboard_url or f"http://{args.gc_node_ip}:{args.port}"

  if _remote_client_running(session_path, args.vcmd_path):
    print("[INFO] client_web já em execução dentro do nó GroundControl.")
  else:
    if not _launch_remote_dashboard(args, session_path, log_path, remote_url):
      return False

  # Se pediram forward, tentamos primeiro criar e verificar via localhost
  if args.host_forward_port and args.host_forward_port > 0:
    if _start_forwarder(session_path, args.port, args.host_forward_port, args.vcmd_path):
      local_url = f"http://localhost:{args.host_forward_port}"
      if _wait_for_dashboard_url(local_url, 8):
        print(f"[READY] Dashboard disponível via forward: {local_url}")
        _open_browser_url(local_url, args.open_browser)
        return True
      else:
        print("[WARN] Forward criado mas dashboard não respondeu via localhost; a tentar acesso direto ao nó.")
    else:
      print("[WARN] Forward host não foi criado; a tentar acesso direto ao nó GroundControl.")

  # Fallback: tentar acesso direto ao IP do nó
  if _wait_for_dashboard_url(remote_url, 12):
    print(f"[READY] Dashboard disponível em {remote_url}")
    _open_browser_url(remote_url, args.open_browser)
  else:
    print(f"[WARN] Dashboard não respondeu em {remote_url}; verifique o log {log_path}.")

  return True


def fetch_state(api_url: str) -> Dict[str, Any]:
    """Query the Observation API and return its state payload."""
    if VCMD_PROXY_CONFIG.get("enabled") and VCMD_PROXY_CONFIG.get("session_path"):
        data = _fetch_state_via_vcmd(api_url, VCMD_PROXY_CONFIG["session_path"], VCMD_PROXY_CONFIG["vcmd_path"])
        if data is not None:
            return data

    url = api_url.rstrip("/")
    if requests:
        resp = requests.get(f"{url}/state", timeout=5)
        resp.raise_for_status()
        return resp.json()
    # Fallback sem requests
    import json
    from urllib.request import urlopen

    with urlopen(f"{url}/state", timeout=5) as resp:  # type: ignore
        return json.loads(resp.read().decode())


def create_app(api_url: str, refresh_seconds: int):
    app = Flask(__name__)
    app.config["OBS_API_URL"] = api_url.rstrip("/")
    app.config["REFRESH_SECONDS"] = max(1, int(refresh_seconds))

    @app.route("/")
    def index():
        return render_template_string(
            HTML_TEMPLATE,
            obs_api_url=app.config["OBS_API_URL"],
            refresh_seconds=app.config["REFRESH_SECONDS"],
        )

    @app.route("/api/state")
    def proxy_state():
        try:
            data = fetch_state(app.config["OBS_API_URL"])
            return jsonify(data)
        except Exception as exc:  # pragma: no cover - runtime path
            return (
                jsonify({"error": str(exc), "api_url": app.config["OBS_API_URL"]}),
                502,
            )

    @app.route("/healthz")
    def healthcheck():
        return jsonify({"status": "ok", "api_url": app.config["OBS_API_URL"]})

    return app


def _env_flag_to_bool(value: str) -> bool:
    return str(value).lower() not in ("0", "false", "no", "off", "")


def _dashboard_url(host: str, port: int, override: Optional[str]) -> str:
    if override:
        return override
    if host in ("0.0.0.0", "::"):
        return f"http://localhost:{port}"
    return f"http://{host}:{port}"


def open_browser(host: str, port: int, override: Optional[str], enabled: bool) -> None:
  url = _dashboard_url(host, port, override)
  _open_browser_url(url, enabled, delay=1.0)


def render_without_flask(api_url: str, refresh_seconds: int) -> str:
    out = HTML_TEMPLATE
    out = out.replace("{{ obs_api_url }}", api_url)
    out = out.replace("{{ refresh_seconds }}", str(refresh_seconds))
    return out


class SimpleThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True


def start_simple_server(
    host: str, port: int, api_url: str, refresh_seconds: int
) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path.startswith("/api/state"):
                try:
                    data = fetch_state(api_url)
                    payload = json.dumps(data).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except Exception as exc:  # pragma: no cover
                    msg = json.dumps({"error": str(exc), "api_url": api_url}).encode()
                    self.send_response(502)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(msg)))
                    self.end_headers()
                    self.wfile.write(msg)
                return

            if self.path.startswith("/healthz"):
                payload = b'{"status":"ok","api_url":"' + api_url.encode() + b'"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            body = render_without_flask(api_url, refresh_seconds).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    server = SimpleThreadingHTTPServer((host, port), Handler)
    print(f"[GroundControl] Servidor simples em {host}:{port} (sem Flask)")
    server.serve_forever()


def parse_args():
    parser = argparse.ArgumentParser(
        description="GroundControl web dashboard for the Observation API"
    )
    parser.add_argument(
        "--api-url", default=DEFAULT_API_URL, help="Base URL of the Observation API"
    )
    parser.add_argument(
        "--host", default=DEFAULT_HOST, help="Host/IP to bind the web dashboard"
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="Port to bind the web dashboard"
    )
    parser.add_argument(
        "--refresh",
        type=int,
        default=DEFAULT_REFRESH,
        help="Auto refresh interval in seconds (default: %(default)s)",
    )
    parser.add_argument("--debug", action="store_true", help="Enable Flask debug mode")
    parser.add_argument(
        "--open-browser",
        dest="open_browser",
        action="store_true",
        default=_env_flag_to_bool(DEFAULT_OPEN),
        help="Automatically open the dashboard in the default browser (env: GC_WEB_OPEN)",
    )
    parser.add_argument(
        "--no-open-browser",
        dest="open_browser",
        action="store_false",
        help="Do not open the browser automatically",
    )
    parser.add_argument(
        "--browser-url",
        default=DEFAULT_URL_OVERRIDE,
        help="Override URL to open in the browser (env: GC_WEB_URL)",
    )
    parser.add_argument(
        "--vcmd-proxy",
        dest="vcmd_proxy",
        action="store_true",
        default=_env_flag_to_bool(DEFAULT_VCMD_PROXY),
        help="Usa vcmd para consultar a API dentro do nó GroundControl (env: GC_WEB_VCMD_PROXY)",
    )
    parser.add_argument(
        "--no-vcmd-proxy",
        dest="vcmd_proxy",
        action="store_false",
        help="Desativa o proxy via vcmd",
    )
    parser.add_argument(
        "--host-forward-port",
        type=int,
        default=DEFAULT_HOST_FORWARD_PORT,
        help="Host port para forward da dashboard quando executada dentro do CORE (env: GC_HOST_PORT)",
    )
    parser.add_argument(
        "--gc-node-ip",
        default=DEFAULT_NODE_IP,
        help="IP alcançável do nó GroundControl (env: GC_NODE_IP)",
    )
    parser.add_argument(
        "--session-path",
        default=DEFAULT_SESSION_HINT,
        help="Sessão CORE específica a utilizar (env: PYCORE_SESSION)",
    )
    parser.add_argument(
        "--vcmd-path",
        default=os.getenv("VCMD_PATH", "vcmd"),
        help="Caminho para o binário vcmd",
    )
    parser.add_argument(
        "--remote-dashboard-url",
        default=DEFAULT_REMOTE_URL,
        help="URL direto do dashboard dentro do CORE (env: GC_REMOTE_URL)",
    )
    parser.add_argument(
        "--bootstrap",
        dest="bootstrap",
        action="store_true",
        default=_env_flag_to_bool(DEFAULT_BOOTSTRAP_FLAG),
        help="Arranca o dashboard dentro do CORE e configura forward a partir do host",
    )
    parser.add_argument(
        "--no-bootstrap",
        dest="bootstrap",
        action="store_false",
        help="Desativa o modo de bootstrap remoto",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    # Configura proxy via vcmd se solicitado
    session_path = _detect_session_path(args.session_path)
    VCMD_PROXY_CONFIG.update(
        {
            "enabled": args.vcmd_proxy,
            "session_path": session_path,
            "vcmd_path": args.vcmd_path,
        }
    )

    if args.bootstrap:
        if _bootstrap_core_dashboard(args):
            return
        print(
            "[WARN] Bootstrap remoto falhou ou não está disponível; a iniciar dashboard localmente."
        )

    url = _dashboard_url(args.host, args.port, args.browser_url)
    print(f"[GroundControl] Dashboard: {url} (API: {args.api_url})")
    open_browser(args.host, args.port, args.browser_url, args.open_browser)

    if Flask:
        app = create_app(args.api_url, args.refresh)
        app.run(host=args.host, port=args.port, debug=args.debug, use_reloader=False)
    else:
        print(
            "[GroundControl] Flask não encontrado - a usar servidor simples sem dependências."
        )
        start_simple_server(args.host, args.port, args.api_url, args.refresh)


if __name__ == "__main__":
    main()
