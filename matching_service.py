import datetime
import json
import math
import os
import subprocess
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from messaging import publish
from peer_overlay import call, endpoint, query

SERVICE = "matching-service"
PORT = int(os.environ.get("MATCHING_PORT", "9000"))
PEER_SEEDS = [endpoint(value.strip()) for value in
              os.environ.get("PEER_SEEDS", "127.0.0.1:9301,127.0.0.1:9302,127.0.0.1:9303,127.0.0.1:9304").split(",")
              if value.strip()]
Log_Dir = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(Log_Dir, exist_ok=True)
# In-memory registries
drivers = {}          # registration metadata for optional location updates
requests_seen = {}    # request_id -> (signature, http_code, response_dict)
spawned_drivers = {}  # driver_id -> subprocess.Popen


def log(service_name, message):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    line = f"[{ts}] [{service_name}] {message}"
    print(line, flush=True)
    with open(os.path.join(Log_Dir, f"{service_name}.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def distance(lat1, lon1, lat2, lon2):
    return math.dist((lat1, lon1), (lat2, lon2))


def push_assignment(driver, rider_id, ride_id):
    url = f"http://{driver['host']}:{driver['port']}/assign"
    payload = json.dumps({"ride_id": ride_id, "rider_id": rider_id}).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        log(SERVICE, f"WARN could not reach driver for assignment: {e}")
        return None


# Web UI Dashboard (Serves http://localhost:9000/)
HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>OC RideShare — Book a Ride or Register</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #0b0f19;
      --surface: #131a2a;
      --surface-2: #1a243a;
      --border: rgba(255, 255, 255, 0.09);
      --text: #f8fafc;
      --muted: #94a3b8;
      --brand: #f97316;
      --brand-2: #ea580c;
      --ok: #22c55e;
      --busy: #f59e0b;
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }

    body {
      font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
      background: radial-gradient(circle at 15% 0%, rgba(249, 115, 22, 0.14), transparent 45%),
                  radial-gradient(circle at 85% 15%, rgba(234, 88, 12, 0.14), transparent 45%),
                  var(--bg);
      color: var(--text);
      min-height: 100vh;
      padding: 28px;
    }

    .wrap {
      max-width: 1120px;
      margin: 0 auto;
    }

    .nav {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      padding: 16px 22px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      margin-bottom: 18px;
    }

    .brand-box {
      display: flex;
      align-items: center;
      gap: 12px;
    }

    .brand-icon {
      width: 38px;
      height: 38px;
      border-radius: 11px;
      background: linear-gradient(135deg, var(--brand), var(--brand-2));
      color: #fff;
      font-weight: 800;
      font-size: 14px;
      display: grid;
      place-items: center;
    }

    .brand-title {
      font-size: 18px;
      font-weight: 800;
      letter-spacing: -0.02em;
    }

    .brand-sub {
      font-size: 12px;
      color: var(--muted);
    }

    .live-pill {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 8px 14px;
      border-radius: 999px;
      background: rgba(34, 197, 94, 0.12);
      border: 1px solid rgba(34, 197, 94, 0.28);
      color: #86efac;
      font-size: 12px;
      font-weight: 700;
    }

    .dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--ok);
    }

    .tabs {
      display: inline-flex;
      gap: 8px;
      background: var(--surface);
      border: 1px solid var(--border);
      padding: 6px;
      border-radius: 14px;
      margin-bottom: 22px;
    }

    .tab-btn {
      padding: 9px 16px;
      border-radius: 10px;
      border: none;
      background: transparent;
      color: var(--muted);
      font-size: 13px;
      font-weight: 700;
      cursor: pointer;
      transition: all 0.15s ease;
    }

    .tab-btn:hover {
      color: #fff;
    }

    .tab-btn.active {
      background: linear-gradient(135deg, var(--brand), var(--brand-2));
      color: #fff;
    }

    .view {
      display: none;
    }

    .view.active {
      display: block;
    }

    .layout {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 24px;
    }

    @media (max-width: 860px) {
      .layout { grid-template-columns: 1fr; }
    }

    .panel {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 24px;
    }

    .panel h2 {
      font-size: 18px;
      font-weight: 700;
      margin-bottom: 6px;
    }

    .panel-desc {
      font-size: 13px;
      color: var(--muted);
      margin-bottom: 18px;
    }

    .spots {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 16px;
    }

    .spot-btn {
      background: var(--surface-2);
      color: #e2e8f0;
      border: 1px solid var(--border);
      padding: 7px 12px;
      border-radius: 9px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }

    .spot-btn:hover, .spot-btn.active {
      border-color: var(--brand);
      background: rgba(249, 115, 22, 0.16);
      color: #fff;
    }

    .field {
      margin-bottom: 14px;
    }

    label {
      display: block;
      font-size: 12px;
      font-weight: 600;
      color: var(--muted);
      margin-bottom: 6px;
    }

    input, select {
      width: 100%;
      padding: 11px 13px;
      border-radius: 10px;
      background: var(--bg);
      border: 1px solid var(--border);
      color: var(--text);
      font-size: 14px;
      outline: none;
    }

    input:focus, select:focus {
      border-color: var(--brand);
    }

    .two-col {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
    }

    .estimate-bar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 12px 14px;
      border-radius: 12px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      margin: 14px 0 18px;
      font-size: 13px;
    }

    .estimate-price {
      font-size: 16px;
      font-weight: 800;
      color: #fff;
    }

    .actions {
      display: flex;
      gap: 10px;
    }

    .btn-book {
      flex: 1.5;
      padding: 13px 16px;
      border-radius: 11px;
      border: none;
      background: linear-gradient(135deg, var(--brand), var(--brand-2));
      color: #fff;
      font-size: 14px;
      font-weight: 700;
      cursor: pointer;
    }

    .btn-again {
      flex: 1;
      padding: 13px 14px;
      border-radius: 11px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
    }

    .trip-box {
      margin-top: 18px;
      padding: 16px;
      border-radius: 14px;
      background: var(--surface-2);
      border: 1px solid var(--border);
    }

    .trip-status {
      font-size: 15px;
      font-weight: 700;
      color: #fff;
      margin-bottom: 4px;
    }

    .trip-meta {
      font-size: 13px;
      color: var(--muted);
    }

    .driver-list {
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    .driver-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 14px 16px;
      border-radius: 12px;
      background: var(--surface-2);
      border: 1px solid var(--border);
    }

    .driver-name {
      font-size: 15px;
      font-weight: 700;
    }

    .driver-sub {
      font-size: 12px;
      color: var(--muted);
      margin-top: 2px;
    }

    .tag-ok {
      padding: 5px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
      background: rgba(34, 197, 94, 0.14);
      color: #4ade80;
    }

    .tag-busy {
      padding: 5px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
      background: rgba(245, 158, 11, 0.14);
      color: #fbbf24;
    }
  </style>
</head>
<body>
  <div class="wrap">
    <header class="nav">
      <div class="brand-box">
        <div class="brand-icon">OC</div>
        <div>
          <div class="brand-title">OC RideShare</div>
          <div class="brand-sub">Fast Orange County ride matching</div>
        </div>
      </div>
      <div class="live-pill"><span class="dot"></span><span>OC Rides Ready</span></div>
    </header>

    <nav class="tabs" aria-label="Navigation">
      <button type="button" class="tab-btn active" id="tab_rider" onclick="switchView('rider')">Request Ride</button>
      <button type="button" class="tab-btn" id="tab_driver" onclick="switchView('driver')">Register as Driver</button>
    </nav>

    <!-- Rider View -->
    <div class="view active" id="view_rider">
      <main class="layout">
        <section class="panel">
          <h2>Where in OC?</h2>
          <p class="panel-desc">Choose an Orange County pickup area and request a nearby driver.</p>

          <div class="spots">
            <button type="button" class="spot-btn active" onclick="pickSpot(this, 'Downtown Santa Ana', 33.7455, -117.8677, '$14.50 • 4 min')">Downtown Santa Ana</button>
            <button type="button" class="spot-btn" onclick="pickSpot(this, 'Irvine Spectrum', 33.6503, -117.7438, '$18.75 • 6 min')">Irvine Spectrum</button>
            <button type="button" class="spot-btn" onclick="pickSpot(this, 'Anaheim Resort', 33.8090, -117.9190, '$16.25 • 5 min')">Anaheim Resort</button>
          </div>

          <div class="two-col">
            <div class="field">
              <label for="rider_name">Rider Name</label>
              <input id="rider_name" type="text" value="Alex" />
            </div>
            <div class="field">
              <label for="dropoff">Drop-off</label>
              <select id="dropoff">
                <option>John Wayne Airport (SNA)</option>
                <option>CSULB Campus</option>
                <option>Huntington Beach Pier</option>
                <option>South Coast Plaza</option>
              </select>
            </div>
          </div>

          <div class="two-col">
            <div class="field">
              <label for="lat">Latitude</label>
              <input id="lat" type="text" value="33.7455" />
            </div>
            <div class="field">
              <label for="lon">Longitude</label>
              <input id="lon" type="text" value="-117.8677" />
            </div>
          </div>

          <div class="estimate-bar">
            <div>
              <div style="font-weight:700;" id="spot_label">Pickup: Downtown Santa Ana</div>
              <div style="font-size:12px; color:var(--muted);" id="eta_label">Estimated arrival: 4 min</div>
            </div>
            <div class="estimate-price" id="fare_label">$14.50</div>
          </div>

          <div class="actions">
            <button type="button" class="btn-book" onclick="bookRide(false)">Request Ride</button>
            <button type="button" class="btn-again" onclick="bookRide(true)">Retry Same Trip</button>
          </div>

          <div class="trip-box">
            <div class="trip-status" id="trip_status">No active ride yet</div>
            <div class="trip-meta" id="trip_meta">Tap "Request Ride" to match with the closest available OC driver.</div>
            <div id="retry_notice" style="display:none; margin-top:10px; padding:10px 12px; border-radius:8px; background:rgba(245,158,11,0.14); border:1px solid #f59e0b; color:#fbbf24; font-size:13px;"></div>
          </div>
        </section>

        <section class="panel">
          <h2>Nearby OC Drivers</h2>
          <p class="panel-desc">Live driver availability across Orange County.</p>
          <div class="driver-list" id="driver_list">
            <div class="driver-item">
              <div>
                <div class="driver-name">Checking for drivers...</div>
                <div class="driver-sub">Connecting to OC ride network</div>
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>

    <!-- Driver Registration View -->
    <div class="view" id="view_driver">
      <main class="layout">
        <section class="panel">
          <h2>Drive with OC RideShare</h2>
          <p class="panel-desc">Register a driver profile and starting Orange County pickup area.</p>

          <div class="two-col">
            <div class="field">
              <label for="reg_driver_id">Driver ID</label>
              <input id="reg_driver_id" type="text" value="D5" />
            </div>
            <div class="field">
              <label for="reg_port">Driver Port</label>
              <input id="reg_port" type="text" value="9105" />
            </div>
          </div>

          <div class="two-col">
            <div class="field">
              <label for="reg_lat">Starting Latitude</label>
              <input id="reg_lat" type="text" value="33.7455" />
            </div>
            <div class="field">
              <label for="reg_lon">Starting Longitude</label>
              <input id="reg_lon" type="text" value="-117.8677" />
            </div>
          </div>

          <div class="actions">
            <button type="button" class="btn-book" onclick="registerDriver()">Register Driver</button>
            <button type="button" class="btn-again" onclick="switchView('rider')">Back to Rider</button>
          </div>

          <div class="trip-box">
            <div class="trip-status" id="reg_status">Ready to register</div>
            <div class="trip-meta" id="reg_meta">Submit driver details to join the OC ride network.</div>
          </div>
        </section>

        <section class="panel">
          <h2>Active OC Driver Roster</h2>
          <p class="panel-desc">Drivers currently active in Orange County.</p>
          <div class="driver-list" id="driver_list_reg">
            <div class="driver-item">
              <div>
                <div class="driver-name">Checking for drivers...</div>
                <div class="driver-sub">Connecting to OC ride network</div>
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>
  </div>

  <script>
    let currentRequestId = "trip_" + Date.now();
    let retryCount = 0;
    let hasBooked = false;

    function switchView(name) {
      document.getElementById("view_rider").classList.toggle("active", name === "rider");
      document.getElementById("view_driver").classList.toggle("active", name === "driver");
      document.getElementById("tab_rider").classList.toggle("active", name === "rider");
      document.getElementById("tab_driver").classList.toggle("active", name === "driver");
      loadDrivers();
    }

    function pickSpot(btn, name, lat, lon, summary) {
      document.querySelectorAll(".spot-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById("lat").value = lat;
      document.getElementById("lon").value = lon;
      const [fare, eta] = summary.split(" • ");
      document.getElementById("spot_label").textContent = "Pickup: " + name;
      document.getElementById("eta_label").textContent = "Estimated arrival: " + eta;
      document.getElementById("fare_label").textContent = fare;
    }

    async function bookRide(isRetry) {
      if (isRetry && !hasBooked) {
        const notice = document.getElementById("retry_notice");
        notice.style.display = "block";
        notice.textContent = "Request a ride first before testing Retry Same Trip.";
        return;
      }
      if (!isRetry) {
        currentRequestId = "trip_" + Date.now();
        retryCount = 0;
        document.getElementById("retry_notice").style.display = "none";
      }
      const rider = document.getElementById("rider_name").value.trim() || "Rider";
      const dropoff = document.getElementById("dropoff").value;
      const payload = {
        rider_id: rider,
        request_id: currentRequestId,
        lat: parseFloat(document.getElementById("lat").value),
        lon: parseFloat(document.getElementById("lon").value)
      };

      try {
        const res = await fetch("/ride/request", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (data.status === "matched") {
          hasBooked = true;
          document.getElementById("trip_status").textContent =
            `Driver ${data.driver_id} is matched for${rider}`;
          document.getElementById("trip_meta").textContent =
            `Heading to ${dropoff} • Trip ID: ${data.ride_id}`;
          if (data.duplicate) {
            retryCount += 1;
            const notice = document.getElementById("retry_notice");
            notice.style.display = "block";
            notice.textContent =
              `Duplicate request ignored (Retry #${retryCount}) — still matched with Driver ${data.driver_id} (Trip ID:${data.ride_id}). No second driver booked.`;
          }
        } else if (data.status === "no_drivers_available") {
          document.getElementById("trip_status").textContent = "No drivers available right now";
          document.getElementById("trip_meta").textContent = "All nearby OC drivers are currently on trips.";
        } else {
          document.getElementById("trip_status").textContent = "Trip update: " + (data.status || res.status);
          document.getElementById("trip_meta").textContent = isRetry
            ? "Duplicate request safely handled without creating a second trip."
            : "Please try again.";
        }
        loadDrivers();
      } catch (err) {
        document.getElementById("trip_status").textContent = "Could not connect to ride service";
        document.getElementById("trip_meta").textContent = "Make sure the ride service is running.";
      }
    }

    async function registerDriver() {
      const driverId = document.getElementById("reg_driver_id").value.trim() || "D5";
      const port = parseInt(document.getElementById("reg_port").value, 10) || 9105;
      const lat = parseFloat(document.getElementById("reg_lat").value);
      const lon = parseFloat(document.getElementById("reg_lon").value);

      try {
        const res = await fetch("/driver/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            driver_id: driverId,
            host: "127.0.0.1",
            port: port,
            lat: lat,
            lon: lon
          })
        });
        const data = await res.json();
        if (res.ok && data.status === "registered") {
          document.getElementById("reg_status").textContent = `Driver ${driverId} joining OC network`;
          document.getElementById("reg_meta").textContent = `Starting driver service on port ${port} at (${lat},${lon}).`;
        } else {
          document.getElementById("reg_status").textContent = "Registration response: " + (data.status || res.status);
          document.getElementById("reg_meta").textContent = "Check driver inputs and try again.";
        }
        setTimeout(loadDrivers, 1500);
      } catch (err) {
        document.getElementById("reg_status").textContent = "Could not register driver";
        document.getElementById("reg_meta").textContent = "Make sure the ride service is running.";
      }
    }

    async function loadDrivers() {
      try {
        const res = await fetch("/drivers");
        const map = await res.json();
        const ids = Object.keys(map);
        const emptyHtml = `<div class="driver-item"><div><div class="driver-name">No drivers online</div><div class="driver-sub">Start driver services to see available OC cars</div></div></div>`;
        let html = emptyHtml;
        if (ids.length) {
          html = ids.map(id => {
            const d = map[id];
            const badge = d.available
              ? `<span class="tag-ok">Available</span>`
              : `<span class="tag-busy">On Trip</span>`;
            return `<div class="driver-item">
              <div>
                <div class="driver-name">Driver ${id}</div>
                <div class="driver-sub">Area: (${Number(d.lat).toFixed(2)},${Number(d.lon).toFixed(2)})</div>
              </div>
              ${badge}
            </div>`;
          }).join("");
        }
        document.getElementById("driver_list").innerHTML = html;
        document.getElementById("driver_list_reg").innerHTML = html;
      } catch (e) {}
    }

    setInterval(loadDrivers, 2000);
    loadDrivers();
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        # Wire log proving unmarshalling
        print(f"\n[UNMARSHAL] <--- RAW WIRE BYTES RECEIVED ({len(raw_body)} bytes):\n{raw_body}", flush=True)
        data = json.loads(raw_body.decode("utf-8") or "{}")
        print(f"[UNMARSHAL] <--- UNMARSHALLED PYTHON DICT:\n{data}\n", flush=True)
        return data

    def _respond(self, code, obj):
        # Wire log proving marshalling
        print(f"\n[MARSHAL] ---> NATIVE PYTHON OBJECT TO SEND:\n{obj}", flush=True)
        body = json.dumps(obj).encode("utf-8")
        print(f"[MARSHAL] ---> MARSHALLED WIRE BYTES ({len(body)} bytes):\n{body}\n", flush=True)

        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_PAGE.encode("utf-8"))
        elif self.path == "/drivers":
            try:
                found = query(PEER_SEEDS, trace=False)
                self._respond(200, {d["driver_id"]: d for d in found["resources"]})
            except OSError:
                self._respond(200, {})
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/driver/register":
            data = self._read_json()
            driver_id = str(data["driver_id"]).strip()
            port = int(data["port"])
            lat = float(data["lat"])
            lon = float(data["lon"])
            drivers[driver_id] = {
                "host": data["host"],
                "port": port,
                "lat": lat,
                "lon": lon,
                "available": True,
                "peer_host": data.get("peer_host"),
                "peer_port": data.get("peer_port"),
            }
            if not data.get("peer_port"):
                peer_port = port + 200
                existing = spawned_drivers.get(driver_id)
                if existing is not None and existing.poll() is None:
                    existing.terminate()
                seed_arg = f"{PEER_SEEDS[0][0]}:{PEER_SEEDS[0][1]}" if PEER_SEEDS else None
                cmd = [
                    sys.executable,
                    os.path.join(os.path.dirname(__file__), "driver_service.py"),
                    driver_id,
                    str(port),
                    str(lat),
                    str(lon),
                    "drivers.local",
                    str(peer_port),
                ]
                if seed_arg:
                    cmd.append(seed_arg)
                spawned_drivers[driver_id] = subprocess.Popen(cmd)
                log(SERVICE, f"spawned driver service for {driver_id} on HTTP:{port} / peer:{peer_port}")
            log(SERVICE, f"driver registered: {driver_id} at ({lat}, {lon})")
            self._respond(200, {"status": "registered"})
        elif self.path == "/driver/location":
            data = self._read_json()
            d = drivers.get(data["driver_id"])
            if d:
                try:
                    call((d["peer_host"], d["peer_port"]),
                         {"op": "UPDATE_LOCATION", "lat": data["lat"], "lon": data["lon"]})
                except (OSError, ValueError, TypeError) as error:
                    log(SERVICE, f"location update could not reach peer {data['driver_id']}: {error}")
                    self._respond(503, {"status": "peer_unavailable"})
                    return
                d["lat"], d["lon"] = data["lat"], data["lon"]
                log(SERVICE, f"location update from {data['driver_id']}: ({data['lat']}, {data['lon']})")
                self._respond(200, {"status": "updated"})
            else:
                self._respond(404, {"status": "unknown driver"})
        elif self.path == "/ride/request":
            data = self._read_json()
            rider_id = data["rider_id"]
            lat = data["lat"]
            lon = data["lon"]
            request_id = data.get("request_id", rider_id)
            signature = (rider_id, lat, lon)
            # Idempotency check
            if request_id in requests_seen:
                saved_signature, code, result = requests_seen[request_id]
                if signature != saved_signature:
                    log(SERVICE, f"CONFLICT: request_id {request_id} reused with different coordinates")
                    self._respond(409, {"status": "request_id_conflict"})
                else:
                    log(SERVICE, f"IDEMPOTENCY: duplicate request {request_id}; returning cached response")
                    self._respond(code, dict(result, duplicate=True))
                return
            log(SERVICE, f"ride request from {rider_id} at ({lat}, {lon}) [req_id={request_id}]")
            try:
                found = query(PEER_SEEDS)
            except OSError as error:
                log(SERVICE, f"peer overlay unavailable: {error}")
                self._respond(503, {"status": "peer_overlay_unavailable"})
                return
            log(SERVICE, f"PEER LOOKUP path={'->'.join(found['path'])} "
                         f"resources={[d['driver_id'] for d in found['resources']]}")
            candidates = [(d["driver_id"], d) for d in found["resources"] if d["available"]]
            if not candidates:
                log(SERVICE, f"no available drivers for {rider_id}")
                self._respond(503, {"status": "no_drivers_available"})
                return
            best_id, best = min(candidates, key=lambda kv: distance(lat, lon, kv[1]["lat"], kv[1]["lon"]))
            ride_id = f"ride-{rider_id}-{best_id}"
            log(SERVICE, f"matched {rider_id} -> {best_id} (ride_id={ride_id}); pushing assignment")
            ack = push_assignment(best, rider_id, ride_id)
            if ack is None:
                log(SERVICE, "assignment outcome uncertain; check driver state")
                result = {"status": "assignment_uncertain", "request_id": request_id}
                requests_seen[request_id] = (signature, 502, result)
                self._respond(502, result)
            else:
                log(SERVICE, f"driver {best_id} acknowledged ride {ride_id}")
                result = {
                    "status": "matched",
                    "ride_id": ride_id,
                    "driver_id": best_id,
                    "request_id": request_id,
                    "lookup_path": found["path"],
                }
                requests_seen[request_id] = (signature, 200, result)
                # Publish event to the standalone TCP broker
                try:
                    publish("publish", "ride.assigned", result)
                    log(SERVICE, f"published ride.assigned event to TCP broker for {ride_id}")
                except Exception as error:
                    log(SERVICE, f"event publication failed: {error}")
                self._respond(200, result)
        else:
            self.send_response(404)
            self.end_headers()


if __name__ == "__main__":
    # Truncate matching-service.log clean on launch
    with open(os.path.join(Log_Dir, f"{SERVICE}.log"), "w", encoding="utf-8") as f:
        pass
    log(SERVICE, f"Starting Matching Service on port {PORT}...")
    log(SERVICE, f"Web UI available at: http://localhost:{PORT}/")
    try:
        HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
    finally:
        for proc in spawned_drivers.values():
            if proc.poll() is None:
                proc.terminate()
