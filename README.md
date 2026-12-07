# CECS 327 — OC RideShare: Distributed Ride-Matching System

## Milestone 5: Replication, ACID Transactions, Fault Tolerance & Recovery

**OC RideShare** is a distributed ride-matching system built with Python's standard library. It integrates HTTP microservices, JSON wire marshalling, TCP pub-sub event messaging, a peer-to-peer (P2P) driver discovery overlay, Lamport logical clocks, numeric Bully leader election, centralized mutual exclusion with epoch fencing, per-node SQLite ledger replicas (`data/D*-ledger.db`), Primary-Backup replication with majority quorum, multi-step ACID transactions with rollback (`TX_ABORT`), and automatic crash recovery (`C_SYNC`).

## 1. Required Software

* **Python 3.10+** (Tested on Python 3.14+)
* **Visual Studio Code** (or any code editor / terminal emulator)
* **PowerShell** (Windows) or **Terminal** (macOS/Linux)
* **Modern Web Browser** (Chrome, Edge, Firefox, or Safari)

## 2. How to Install Dependencies

* **Standard Library Only:** This project runs entirely on Python's built-in modules (`http.server`, `socket`, `socketserver`, `threading`, `json`, `math`, `urllib`, `sqlite3`, `subprocess`, `unittest`, `argparse`, `uuid`, `pathlib`, `contextlib`, `concurrent.futures`).
* **No `pip install` required:** There are no third-party dependencies. Allow local loopback communication (`127.0.0.1` / `localhost`) if prompted by your operating system firewall.

## 3. Automated Test Suite Verification

Before running a manual demo, you can verify all 7 unit and integration tests (Lamport clocks, Bully priority, lease expiry, epoch fencing, multi-process failover, replication, and HTTP `/assign` reservation) in one command:

```powershell
py -m unittest -v test_coordination
```

*(Use `python3` instead of `py` on macOS/Linux.)*

**Expected Result:** `Ran 7 tests ... OK`

## 4. How to Start Each Service (Clean Multi-Terminal Setup)

> **Important Note on State & Re-Testing:** Each driver node maintains its own durable SQLite replica (`data/D1-ledger.db` through `data/D4-ledger.db`). Before starting a fresh demo or recording a new take, stop all running terminals (`Ctrl + C`) and wipe old databases and logs so leftover bookings do not cause unexpected conflicts:
>
> ```powershell
> Remove-Item -Recurse -Force data\*.db, logs\* -ErrorAction SilentlyContinue
> ```
> *(Verify in the VS Code Explorer sidebar that `data\` is empty before starting the services below.)*

Open **7 labeled PowerShell terminals** in VS Code (`event broker`, `matching service`, `d1`, `d2`, `d3`, `d4`, and `client`) and start the services in this exact order:

1. **Terminal 1 — `event broker` (TCP Port 9200):**
   ```powershell
   py event_broker.py
   ```
   *(Leave this running—it handles asynchronous `ride.assigned` events.)*

2. **Terminal 2 — `matching service` (HTTP & OC RideShare Web UI — Port 9000):**
   ```powershell
   py matching_service.py
   ```
   *(Wait ~2 seconds until it prints `Starting Matching Service on port 9000...` before launching any driver nodes.)*

3. **Terminal 3 — `d1` (Seed Node — Downtown Santa Ana):**
   ```powershell
   py driver_service.py D1 9101 33.7455 -117.8677 drivers.local 9301
   ```
   *(Always start `D1` first so peer port `9301` is listening as the bootstrap seed for `D2`–`D4`.)*

4. **Terminal 4 — `d2` (Irvine Spectrum):**
   ```powershell
   py driver_service.py D2 9102 33.6503 -117.7438 drivers.local 9302 127.0.0.1:9301
   ```

5. **Terminal 5 — `d3` (Anaheim Resort):**
   ```powershell
   py driver_service.py D3 9103 33.8090 -117.9190 drivers.local 9303 127.0.0.1:9301
   ```

6. **Terminal 6 — `d4` (Central OC — Highest Priority / Elected Primary):**
   ```powershell
   py driver_service.py D4 9104 33.7739 -117.9414 drivers.local 9304 127.0.0.1:9301
   ```

7. **Terminal 7 — `client`:** Keep this terminal empty and ready for running `coordination_client.py` and `ordered_logs.py` commands.

*(Wait ~2 seconds after `D4` starts so peer discovery and Bully leader election settle, then open **`http://localhost:9000/`** in your browser and confirm `Driver D1` through `Driver D4` all show a green **Available** badge.)*

## 5. 3-Minute UI Presentation Video Guide (User-Facing Walkthrough)

This video focuses strictly on the **OC RideShare** browser UI (`http://localhost:9000/`) with no terminals or logs on screen, demonstrating live rider requests, **Euclidean distance** matching (`math.dist`), and dynamic driver registration with zero hardcoding.

* **0:00 – 0:25 | Intro & Live Driver Pool**
  * **Action:** Show `http://localhost:9000/` full-screen (keep VS Code hidden for this video). Point to the **Nearby OC Drivers** panel on the right showing `Driver D1` through `Driver D4` online and marked **Available** with their Orange County coordinates.
  * **Talking Point:** Introduce **OC RideShare** and explain that each card represents a live, independent driver node reporting its real-time coordinates and availability.

* **0:25 – 1:10 | Dynamic Driver Registration (No Hardcoding)**
  * **Action:** Click the **Register as Driver** tab at the top. Leave `Driver ID` as `D5` and `Driver Port` as `9105`, enter Orange County coordinates (for example, `33.7700` and `-117.9400`), and click **Register Driver**.
  * **Wait & Verify:** Pause ~2 seconds while the status updates to `Driver D5 joining OC network`, then point out `Driver D5` appearing automatically in the **Active OC Driver Roster** with a green **Available** badge.
  * **Talking Point:** Emphasize that this is not hardcoded in JavaScript—submitting the form spawns a real `driver_service.py` process on HTTP port `9105` / peer port `9305` that joins the live P2P overlay.

* **1:10 – 2:25 | Live Rider Requests & Euclidean Distance Matching**
  * **Action (Request 1 — Santa Ana):** Switch back to the **Request Ride** tab. Click the **Downtown Santa Ana** preset (`33.7455, -117.8677`), select a drop-off (such as **South Coast Plaza**), keep Rider Name as `Alex`, and click **Request Ride**.
  * **Verify (Request 1):** Point out the confirmation box (`Driver D1 is matched for Alex`) and watch `Driver D1` immediately flip from **Available** to **On Trip**.
  * **Action (Request 2 — Irvine):** To prove matching is live and not hardcoded, click the **Irvine Spectrum** preset (`33.6503, -117.7438`)—or manually type custom coordinates into the Latitude/Longitude boxes—change Rider Name to `Maya`, and click **Request Ride**.
  * **Verify (Request 2):** Point out that the service dynamically recalculates straight-line **Euclidean distance** (`math.dist`) across all remaining available drivers and matches `Driver D2` (`33.65, -117.74`) instead.

* **2:25 – 3:00 | Idempotent Retry & Wrap-Up**
  * **Action:** Immediately click **Retry Same Trip** once (this resends Maya's exact same `request_id`).
  * **Verify:** Point out that it safely returns the existing match (`Driver D2`) without booking a second driver or changing any other driver's status.
  * **Extra:** You can also show that it displays a "No drivers avaiable right now" message when all drivers are occupied.  

## 6. Final Technical Demo Video Guide (Step-by-Step Checklist Through Different Test Cases)

Start from a clean reset (Section 4) with all 6 services running and `http://localhost:9000/` open, then walk through all **8 required items** in order:

### Step 1: Complete System Running

- **Action:** Start in VS Code, pan across the 6 active terminals on the bottom right (`event broker`, `matching service`, `d1`, `d2`, `d3`, `d4`), expand the `data\` folder in the left Explorer sidebar, and then switch to your browser (`http://localhost:9000/`).
- **What to Highlight:**
  - All 6 services running cleanly with no errors.
  - 4 separate SQLite replica files in `data\` (`D1-ledger.db` through `D4-ledger.db`). *(Do **not** click to open `.db` files in VS Code—SQLite files are binary and will only show an unsupported-encoding banner; just point to them in the sidebar.)*
  - `Driver D1` through `Driver D4` listed as **Available** in the **OC RideShare** browser UI.

### Step 2: Main User Workflow

- **Action:** Stay in `http://localhost:9000/` (**Request Ride** tab).
  1. Click **Downtown Santa Ana**, choose **South Coast Plaza** from the Drop-off dropdown, keep Rider Name as `Alex`, and click **Request Ride**.
  2. Leave the pickup location and rider name unchanged, and immediately click **Retry Same Trip** once.
- **What to Highlight:**
  - The trip status box updates to `Driver D1 is matched for Alex` and `Driver D1` flips from **Available** to **On Trip**.
  - Clicking **Retry Same Trip** displays the amber `Duplicate request ignored (Retry #1)` notice underneath the trip box while `Driver D2`–`D4` remain **Available**, proving idempotency prevented a second booking.

### Step 3: Communication Among Services

- **Action:** Switch back to VS Code and inspect these views in order:
  1. **`matching service` terminal:** Point to the `[MARSHAL]` / `[UNMARSHAL]` wire-byte logs showing raw JSON bytes being serialized and deserialized over HTTP.
  2. **`logs/matching-service.log` (open from the left Explorer sidebar):** Point to the clean, timestamped request flow without terminal polling noise:
     - `ride request from Alex at (33.7455, -117.8677)`
     - `matched Alex -> D1 (ride_id=ride-Alex-D1); pushing assignment` (HTTP `POST /assign` to `127.0.0.1:9101`)
     - `driver D1 acknowledged ride ride-Alex-D1`
     - `published ride.assigned event to TCP broker for ride-Alex-D1`
     - `IDEMPOTENCY: duplicate request ...; returning cached response`
  3. **`d1` terminal:** Show that `D1` received and acknowledged the HTTP `/assign` request from the matching service.
  4. **`event broker` terminal:** Show that the standalone TCP broker (port `9200`) received and dispatched the asynchronous `ride.assigned` event.
- **What to Highlight:** Clicking Request Ride sends a synchronous HTTP JSON request to the matching service (with wire marshalling), which calls the chosen driver directly over HTTP /assign and publishes an asynchronous ride.assigned event over TCP to the event broker.  

### Step 4: P2P Lookup

- **Action:** Stay in **`logs/matching-service.log`** (already open from Step 3).
- **What to Highlight:** Point directly to the `PEER LOOKUP` line generated by Alex's ride request:
  ```text
  PEER LOOKUP path=D1->D2->D3->D4 resources=['D1', 'D2', 'D3', 'D4']  

### Step 5: Coordination Mechanism (Leader Election & Mutual Exclusion)

* **Action:** Click the **`client`** terminal in VS Code and run these two commands one after the other (the first reserves `D2` for `alice`; the second immediately tries to reserve the exact same driver `D2` for `bob` through a different peer):
  ```powershell
  py coordination_client.py 127.0.0.1:9301 reserve --resource D2 --rider alice --request-id alice-1
  py coordination_client.py 127.0.0.1:9302 reserve --resource D2 --rider bob --request-id bob-1
  ```
* **What to Highlight:**
  * Command 1 returns `"status": "reserved"` (coordinated through the Bully-elected Primary `D4` using a 5-second leased grant).
  * Command 2 returns `"status": "conflict"`, proving centralized mutual exclusion prevents two riders from booking the same driver concurrently.

### Step 6: Replication Behavior & ACID Rollback

- **Action:** Stay in the **`client`** terminal and run these 4 commands one by one:
  1. Check `D1`'s ledger (`9301`):
     ```powershell
     py coordination_client.py 127.0.0.1:9301 status
     ```
  2. Check `D4`'s ledger (`9304`):
     ```powershell
     py coordination_client.py 127.0.0.1:9304 status
     ```
  3. Try to reserve `D3` for `bob`, while forcing a fake mid-transaction crash (`--fail-step after_booking`):
     ```powershell
     py coordination_client.py 127.0.0.1:9301 reserve --resource D3 --rider bob --request-id bob-abort --fail-step after_booking
     ```
  4. Check `D4`'s ledger (`9304`) again to see that Bob's failed booking was not saved:
     ```powershell
     py coordination_client.py 127.0.0.1:9304 status
     ```

- **What to Highlight (Ignore `history`—it looks different per node):**
  - **Commands 1 & 2 (Replicas Match):** Point out that `D1` and `D4` use **different `.db` files** (`D1-ledger.db` vs. `D4-ledger.db`), yet both have the **same `last_seq` (`2`)** and the **exact same `bookings` and `rides`** (`ride-Alex-D1` for Alex and `alice-1` for Alice). That proves data is replicated across nodes instead of living in one place.
  - **Command 3 (Simulated Crash / Rollback):** Point out `"status": "aborted"` and `"reason": "simulated_mid_tx_failure"`. A failure happened partway through saving the ride, so the transaction rolled back instead of leaving half-saved data.
  - **Command 4 (Clean State Confirmed):** Scroll through `bookings` and `rides` and point out that **`D3` is not there**—proving the rolled-back transaction never made it into the saved ledger.[cite: 8, 9, 10, 11]  

### Step 7: Failure and Recovery Demonstration

* **Action:** Alternate between the **`d4`** and **`client`** terminals:
  1. **Crash the Primary (`D4`):** Click inside the **`d4`** terminal and press **`Ctrl + C`** to terminate it. *(Wait ~2 seconds for periodic probes to detect the crash and run Bully election.)*
  2. **Verify Automatic Failover:** In **`client`**, run:
     ```powershell
     py coordination_client.py 127.0.0.1:9303 status
     ```
     *(Point out `"leader": "D3"` with an incremented `epoch` and Alice's earlier booking still intact in `D3`'s replica.)*
  3. **Commit a New Booking While `D4` Is Down:** In **`client`**, reserve `D3` for `carol`:
     ```powershell
     py coordination_client.py 127.0.0.1:9301 reserve --resource D3 --rider carol --request-id carol-1
     ```
     *(Point out `"status": "reserved"` and `"quorum_met": true`—the 3 surviving nodes still form a majority quorum, advancing the cluster's sequence (D1-D4) from `2` to `3`.)*
  4. **Restart `D4` (Crash Recovery via `C_SYNC`):** Click the **`d4`** terminal and restart `D4`:
     ```powershell
     py driver_service.py D4 9104 33.7739 -117.9414 drivers.local 9304 127.0.0.1:9301
     ```
     *(Wait ~2 seconds for `D4` to rejoin and sync, then check `D4` in **`client`**:)*
     ```powershell
     py coordination_client.py 127.0.0.1:9304 status
     ```
     *(Point out that `D4` automatically caught up via `C_SYNC`—its `last_seq` moved from `2` up to `3` to match the cluster, and both `alice-1` and the new `carol-1` booking are present in `D4-ledger.db` alongside Alex's ride.)*  
  5. **Verify Causal Event Ordering:** Stop `d1`, `d2`, `d3`, and `d4` (`Ctrl + C` in each terminal), then run in **`client`**:
     ```powershell
     py ordered_logs.py logs/coordination --check
     ```
     *(Point out that the command prints the checked events and causal_message_pairs counts and exits cleanly with no causal-ordering errors.)*

### Step 8: Summary of What Each Group Member Implemented

- **Action:** Conclude the video by displaying the Milestone 5 Team Contributions table below (or a summary slide) and briefly reading through each member's implemented components.

| Team Member | Milestone 5 Contributions |
| :--- | :--- |
| **Son Nguyen** | Matching Service HTTP gateway (`matching_service.py`), OC RideShare Web UI, Euclidean distance matching, dynamic driver registration/spawning, and idempotent request deduplication |
| **Jayson Verana** | Primary-Backup replication with majority quorum, per-node SQLite ledger replicas (`data/D*-ledger.db`), and `C_SYNC` crash-recovery catch-up (`coordination.py`) |
| **Melissa Marie Gandara** | Multi-step ACID ride-assignment transactions, SQLite savepoints, fault-injected `TX_ABORT` rollback (`--fail-step after_booking`), and audit history logging |
| **Austin Menh** | Peer-to-peer (P2P) TCP ring overlay, dynamic peer join/discovery, and `PEER LOOKUP` routing (`peer_overlay.py`, `peer_client.py`) |
| **Terry Lo** | Numeric Bully leader election, centralized mutual exclusion with 5-second leased grants, epoch fencing, and automatic leader failover (`coordination.py`, `coordination_node.py`) |
| **Vincent Trung** | Driver service HTTP `/assign` endpoint & state handling (`driver_service.py`), TCP pub-sub event broker (`event_broker.py`, `messaging.py`, `subscriber.py`), and JSON wire marshalling logs |
| **Nick Breeding** | Lamport logical clocks, deterministic causal event log verification (`ordered_logs.py`), automated 7-test `unittest` suite (`test_coordination.py`, `demo_coordination.py`), and CLI test clients |  

## 7. Architecture, Files & Port Allocations

| File | Role |
| :--- | :--- |
| `matching_service.py` | HTTP gateway & **OC RideShare** Web UI (`http://localhost:9000/`); handles `/ride/request`, `/drivers`, `/driver/register` (dynamic driver spawning), `/driver/location`, Euclidean matching, and wire marshalling logs |
| `driver_service.py` | Driver HTTP server (`/assign`), P2P overlay node, and pub-sub group listener |
| `peer_overlay.py` | P2P TCP ring engine, driver discovery (`PEER LOOKUP`), and Lamport-stamped peer messaging |
| `coordination.py` | `LogicalClock`, per-node SQLite `Ledger` replicas, numeric Bully election, centralized mutex, Primary-Backup replication with majority quorum, multi-step ACID transactions (`TX_ABORT`), and `C_SYNC` recovery |
| `coordination_node.py` / `coordination_client.py` | Standalone coordination node runner and CLI client (`status`, `reserve`, `--fail-step`) |
| `ordered_logs.py` | Merges per-node `*-events.jsonl` logs in deterministic `(clock, node, session)` order and verifies causal `SEND < RECEIVE` inequalities |
| `demo_coordination.py` / `test_coordination.py` | Automated multi-process demo and 7-test `unittest` suite |
| `event_broker.py` / `messaging.py` / `subscriber.py` / `group_client.py` | Standalone TCP pub-sub event broker (`ride.assigned`) and group notification utilities |
| `peer_client.py` / `rider_client.py` / `demo_marshall.py` / `clean_logs.py` | CLI utilities for P2P scanning, rider requests, marshalling demo, and log cleanup |

* **Default Ports:**
  * Matching Service & Web UI (HTTP): `9000`
  * Driver Services (HTTP): `9101–9104` (and `9105` for UI-registered `D5`)
  * Event Broker (TCP): `9200`
  * Driver P2P Overlay & Coordination (TCP): `9301–9304` (and `9305` for UI-registered `D5`)
