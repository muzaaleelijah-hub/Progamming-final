import random
import threading
import time
from datetime import datetime, timezone
from flask import Flask, jsonify, render_template_string, request
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

# --- InfluxDB Configuration ---
INFLUX_URL = "http://localhost:8087"
INFLUX_TOKEN = "marker-secret-token-123"
INFLUX_ORG = "srh_mechatronics"
INFLUX_BUCKET = "marker_line"

client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG)
write_api = client.write_api(write_options=SYNCHRONOUS)

app = Flask(__name__)


class MarkerProductionLine:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = "STOPPED"  # STOPPED, RUNNING, FAULTED
        self.current_stage = "Idle"
        self.active_fault = None
        self.total_produced = 0
        self.good_parts = 0
        self.defective_parts = 0
        self.temperature = 24.0
        self.defect_log = []  # Stores recent defective markers and reasons
        self.cycle_seconds = 1.5

    def start(self):
        with self.lock:
            if self.state == "FAULTED":
                return False, "Cannot start while FAULTED. Press RESET first."
            self.state = "RUNNING"
            return True, "Production line started."

    def stop(self):
        with self.lock:
            if self.state != "FAULTED":
                self.state = "STOPPED"
                self.current_stage = "Idle"
            return True, "Production line stopped."

    def reset(self):
        with self.lock:
            self.state = "STOPPED"
            self.current_stage = "Idle"
            self.active_fault = None
            self.temperature = 24.0
            return True, "System reset to STOPPED."

    def trigger_machine_fault(self, reason="Emergency stop or sensor jam"):
        with self.lock:
            self.state = "FAULTED"
            self.active_fault = reason
            self.current_stage = "HALTED"

    def write_to_influx(self):
        state_code = {"STOPPED": 0, "RUNNING": 1, "FAULTED": 2}[self.state]
        try:
            point = (
                Point("production_telemetry")
                .tag("line", "ink_marker_line_1")
                .field("state_code", state_code)
                .field("total_produced", self.total_produced)
                .field("good_parts", self.good_parts)
                .field("defective_parts", self.defective_parts)
                .field("temperature", round(self.temperature, 2))
                .time(datetime.now(timezone.utc), WritePrecision.NS)
            )
            write_api.write(bucket=INFLUX_BUCKET, org=INFLUX_ORG, record=point)
        except Exception as e:
            print(f"[InfluxDB Warning] Could not write point: {e}")

    def evaluate_marker(self, marker_id):
        """Simulates all 4 stages and returns (is_defective, stage, reason)."""
        # Stage 1: Ink Filling and Reservoir Prep (Target: 4.5 - 5.5 ml)
        ink_volume = round(random.uniform(4.2, 5.7), 2)
        if ink_volume < 4.5:
            return True, "Stage 1: Ink Filling", f"Under-filled reservoir ({ink_volume} ml)"
        if ink_volume > 5.5:
            return True, "Stage 1: Ink Filling", f"Over-filled reservoir ({ink_volume} ml)"
        if random.random() < 0.03:
            return True, "Stage 1: Ink Filling", "Reservoir seal leak detected"

        # Stage 2: Tip and Body Assembly
        tip_roll = random.random()
        if tip_roll < 0.03:
            return True, "Stage 2: Tip and Body Assembly", "Tip misaligned in barrel"
        if tip_roll < 0.05:
            return True, "Stage 2: Tip and Body Assembly", "Damaged felt tip"

        # Stage 3: Cap Assembly and Sealing (Target force: 18 - 28 N)
        cap_force = round(random.uniform(15.0, 30.0), 1)
        if cap_force < 18.0:
            return True, "Stage 3: Cap Sealing", f"Low cap seating force ({cap_force} N)"
        if cap_force > 28.0:
            return True, "Stage 3: Cap Sealing", f"Excess force - cracked cap ({cap_force} N)"

        # Stage 4: Functional and Quality Check
        if random.random() < 0.03:
            return True, "Stage 4: Quality Check", "Failed ink capillary flow test"

        return False, "Stage 4: Quality Check", "OK"

    def run_loop(self):
        stages = [
            "Stage 1: Ink Filling",
            "Stage 2: Tip and Body Assembly",
            "Stage 3: Cap Sealing",
            "Stage 4: Quality Check",
        ]
        while True:
            with self.lock:
                current_state = self.state

            if current_state == "RUNNING":
                for stage in stages:
                    with self.lock:
                        if self.state != "RUNNING":
                            break
                        self.current_stage = stage
                        self.temperature = min(48.0, self.temperature + random.uniform(0.05, 0.25))
                    time.sleep(self.cycle_seconds / 4)

                with self.lock:
                    if self.state == "RUNNING":
                        # Check for overheating machine fault
                        if self.temperature >= 46.0:
                            self.state = "FAULTED"
                            self.active_fault = f"Overtemperature fault ({self.temperature:.1f} °C)"
                            self.current_stage = "HALTED"
                        else:
                            self.total_produced += 1
                            marker_id = f"MK-{self.total_produced:04d}"
                            is_defective, fail_stage, reason = self.evaluate_marker(marker_id)

                            if is_defective:
                                self.defective_parts += 1
                                self.defect_log.insert(0, {
                                    "timestamp": datetime.now().strftime("%H:%M:%S"),
                                    "marker_id": marker_id,
                                    "stage": fail_stage,
                                    "reason": reason,
                                })
                                self.defect_log = self.defect_log[:15]
                            else:
                                self.good_parts += 1
            else:
                with self.lock:
                    self.temperature = max(24.0, self.temperature - 0.15)
                time.sleep(0.5)

            self.write_to_influx()


line = MarkerProductionLine()
threading.Thread(target=line.run_loop, daemon=True).start()

# --- HMI Web Interface ---
HMI_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Ink Marker Production Line HMI</title>
  <style>
    body { font-family: Arial, sans-serif; background: #12161f; color: #e5e9f0; margin: 0; padding: 24px; }
    h1 { margin-top: 0; }
    .controls button {
      padding: 12px 22px; margin-right: 10px; font-size: 15px; font-weight: bold;
      border: none; border-radius: 6px; cursor: pointer;
    }
    .btn-start { background: #2ecc71; color: #0b1a10; }
    .btn-stop { background: #f39c12; color: #1a1205; }
    .btn-reset { background: #3498db; color: #fff; }
    .btn-fault { background: #e74c3c; color: #fff; }
    .grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin: 20px 0; }
    .card { background: #1e2433; padding: 16px; border-radius: 8px; }
    .label { font-size: 13px; color: #9aa5b4; }
    .value { font-size: 26px; font-weight: bold; margin-top: 6px; }
    .state-RUNNING { color: #2ecc71; }
    .state-STOPPED { color: #f39c12; }
    .state-FAULTED { color: #e74c3c; }
    .fault-banner {
      background: #4a151b; border: 1px solid #e74c3c; color: #ffb3ba;
      padding: 14px; border-radius: 6px; margin-bottom: 18px; display: none; font-weight: bold;
    }
    table { width: 100%; border-collapse: collapse; background: #1e2433; border-radius: 8px; overflow: hidden; }
    th, td { padding: 10px 14px; text-align: left; border-bottom: 1px solid #2c3447; }
    th { background: #262e40; }
  </style>
</head>
<body>
  <h1>Ink Marker Assembly Line — HMI</h1>

  <div id="faultBanner" class="fault-banner"></div>

  <div class="controls">
    <button class="btn-start" onclick="sendCmd('start')">START</button>
    <button class="btn-stop" onclick="sendCmd('stop')">STOP</button>
    <button class="btn-reset" onclick="sendCmd('reset')">RESET</button>
    <button class="btn-fault" onclick="sendCmd('fault')">SIMULATE FAULT</button>
  </div>

  <div class="grid">
    <div class="card">
      <div class="label">Machine State</div>
      <div id="state" class="value">STOPPED</div>
    </div>
    <div class="card">
      <div class="label">Active Stage</div>
      <div id="stage" class="value" style="font-size:18px;">Idle</div>
    </div>
    <div class="card">
      <div class="label">Good / Defective / Total</div>
      <div id="counts" class="value">0 / 0 / 0</div>
    </div>
    <div class="card">
      <div class="label">Station Temperature</div>
      <div id="temp" class="value">24.0 °C</div>
    </div>
  </div>

  <h3>Defective Product Log (Rejected Markers)</h3>
  <table>
    <thead>
      <tr>
        <th>Time</th>
        <th>Marker ID</th>
        <th>Failed Stage</th>
        <th>Defect Reason</th>
      </tr>
    </thead>
    <tbody id="defectTable"></tbody>
  </table>

  <script>
    async function sendCmd(cmd) {
      await fetch('/api/control', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({command: cmd})
      });
      refresh();
    }

    async function refresh() {
      const res = await fetch('/api/status');
      const data = await res.json();

      const stateEl = document.getElementById('state');
      stateEl.textContent = data.state;
      stateEl.className = 'value state-' + data.state;

      document.getElementById('stage').textContent = data.current_stage;
      document.getElementById('counts').textContent =
        `${data.good_parts} / ${data.defective_parts} / ${data.total_produced}`;
      document.getElementById('temp').textContent = `${data.temperature.toFixed(1)} °C`;

      const banner = document.getElementById('faultBanner');
      if (data.active_fault) {
        banner.style.display = 'block';
        banner.textContent = 'MACHINE FAULT: ' + data.active_fault;
      } else {
        banner.style.display = 'none';
      }

      const tbody = document.getElementById('defectTable');
      tbody.innerHTML = data.defect_log.map(item => `
        <tr>
          <td>${item.timestamp}</td>
          <td>${item.marker_id}</td>
          <td>${item.stage}</td>
          <td>${item.reason}</td>
        </tr>
      `).join('');
    }

    setInterval(refresh, 500);
    refresh();
  </script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HMI_HTML)


@app.route("/api/status")
def status():
    with line.lock:
        return jsonify({
            "state": line.state,
            "current_stage": line.current_stage,
            "active_fault": line.active_fault,
            "total_produced": line.total_produced,
            "good_parts": line.good_parts,
            "defective_parts": line.defective_parts,
            "temperature": line.temperature,
            "defect_log": line.defect_log,
        })


@app.route("/api/control", methods=["POST"])
def control():
    cmd = request.json.get("command")
    if cmd == "start":
        ok, msg = line.start()
    elif cmd == "stop":
        ok, msg = line.stop()
    elif cmd == "reset":
        ok, msg = line.reset()
    elif cmd == "fault":
        line.trigger_machine_fault("Manual fault / cap feeder jam")
        ok, msg = True, "Fault triggered."
    else:
        ok, msg = False, "Unknown command"
    return jsonify({"ok": ok, "message": msg})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)