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

```
py -m unittest -v test_coordination


```

*(Use `python3` instead of `py` on macOS/Linux.)*

**Expected Result:** `Ran 7 tests ... OK`

## 4. How to Start Each Service (Clean Multi-Terminal Setup)

> **Important Note on State & Re-Testing:** Each driver node maintains its own durable SQLite replica (`data/D1-ledger.db` through `data/D4-ledger.db`). Before starting a fresh demo or recording a new take, stop all running terminals (`Ctrl + C`) and wipe old databases and logs:
>
> ```
> Remove-Item -Recurse -Force data\*.db, logs\* -ErrorAction SilentlyContinue
> 
> 
> ```

Open **7 labeled PowerShell terminals** in VS Code (`event broker`, `matching service`, `d1`, `d2`, `d3`, `d4`, and `client`) and start the services in this exact order:

1. **Terminal 1 — `event broker` (TCP Port 9200):**

   ```
   py event_broker.py
   
   
   ```

2. **Terminal 2 — `matching service` (HTTP & OC RideShare Web UI — Port 9000):**

   ```
   py matching_service.py
   
   
   ```

   *Wait \~2 seconds until it prints `Starting Matching Service on port 9000...` before launching drivers.*

3. **Terminal 3 — `d1` (Seed Node — Downtown Santa Ana):**

   ```
   py driver_service.py D1 9101 33.7455 -117.8677 drivers.local 9301
   
   
   ```

   *Start `D1` first so peer port `9301` is listening as the bootstrap seed.*

4. **Terminal 4 — `d2` (Irvine Spectrum):**

   ```
   py driver_service.py D2 9102 33.6503 -117.7438 drivers.local 9302 127.0.0.1:9301
   
   
   ```

5. **Terminal 5 — `d3` (Anaheim Resort):**

   ```
   py driver_service.py D3 9103 33.8090 -117.9190 drivers.local 9303 127.0.0.1:9301
   
   
   ```

6. **Terminal 6 — `d4` (Central OC — Highest Priority / Elected Primary):**

   ```
   py driver_service.py D4 9104 33.7739 -117.9414 drivers.local 9304 127.0.0.1:9301
   
   
   ```

7. **Terminal 7 — `client`:** Keep open for running `coordination_client.py` and `ordered_logs.py` commands.

Wait \~2 seconds after `D4` starts for peer discovery and Bully leader election to settle, then open **`http://localhost:9000/`** in your browser.

## 5. 3-Minute UI Presentation Video Guide (User-Facing Walkthrough)

This video focuses strictly on the **OC RideShare** browser UI (`http://localhost:9000/`) with no terminals or logs on screen, demonstrating live rider requests, **Euclidean distance** matching (`math.dist`), and dynamic driver registration with zero hardcoding.

* **0:00 – 0:25 | Intro & Live Driver Pool**

  * Show `http://localhost:9000/` full-screen with `Driver D1` through `Driver D4` online and marked **Available** at their Orange County coordinates.

* **0:25 – 1:10 | Dynamic Driver Registration (No Hardcoding)**

  * Click the **Register as Driver** tab.

  * Enter `D5`, port `9105`, and coordinates (e.g., `33.7700, -117.9400`), then click **Register Driver**.

  * Explain that the backend spawns a real `driver_service.py` process that joins the P2P overlay and appears automatically in the **Active OC Driver Roster** as **Available**.

* **1:10 – 2:25 | Live Rider Requests & Euclidean Distance Matching**

  * Switch back to **Request Ride**.

  * Select **Downtown Santa Ana** (`33.7455, -117.8677`), pick a drop-off (e.g., **South Coast Plaza**), enter a rider name (`Alex`), and click **Request Ride**. Point out that `D1` is matched because it has the shortest straight-line Euclidean distance, and `D1` immediately flips to **On Trip**.

  * Next, select **Irvine Spectrum** (`33.6503, -117.7438`)—or type custom coordinates—enter a second rider name (`Maya`), and click **Request Ride**. Point out that the service dynamically recalculates Euclidean distance and matches `D2` instead.

* **2:25 – 3:00 | Idempotent Retry & Wrap-Up**

  * Click **Retry Same Trip** once to show that retrying the same `request_id` safely returns the cached match without booking a second driver.

## 6. Final Technical Demo Video Guide (Step-by-Step Checklist)

Start from a clean reset (Section 4) with all 6 services running and `http://localhost:9000/` open, then walk through all **8 required items** in order:

### Step 1: Complete System Running

* **Action:** Show the 6 running VS Code terminals (`event broker`, `matching service`, `d1`–`d4`), expand the `data\` folder in the VS Code sidebar to show the 4 independent SQLite replica files (`D1-ledger.db` through `D4-ledger.db`), and show `http://localhost:9000/` with `D1–D4` **Available**.

* **Note:** Do not click to open `.db` files in VS Code (they are binary SQLite files).

### Step 2: Main User Workflow

* **Action:** In `http://localhost:9000/`, choose **Downtown Santa Ana** and **South Coast Plaza**, enter `Alex`, and click **Request Ride**.

* **Verify:** `Driver D1` is matched and flips from **Available** to **On Trip**. Click **Retry Same Trip** to show idempotency prevents double-booking.

### Step 3: Communication Among Services

* **Action:** Switch to VS Code and inspect:

  1. **`matching service` terminal:** Point out `[UNMARSHAL]` / `[MARSHAL]` JSON wire-byte logs, `matched Alex -> D1 ... pushing assignment` (HTTP `POST /assign` to `127.0.0.1:9101`), and `published ride.assigned event to TCP broker`.

  2. **`d1` terminal:** Show it received and acknowledged `/assign`.

  3. **`event broker` terminal:** Show it received and dispatched the `ride.assigned` event on TCP port `9200`.

### Step 4: P2P Lookup

* **Action:** Open `logs/matching-service.log` in VS Code.

* **Verify:** Highlight the `PEER LOOKUP` entry:

  ```
  PEER LOOKUP path=D1->D2->D3->D4 resources=['D1', 'D2', 'D3', 'D4']
  
  
  ```

  Explain that `matching_service.py` queries `PEER_SEEDS` (`127.0.0.1:9301–9304`) across the live P2P ring rather than using a hardcoded driver list.

### Step 5: Coordination Mechanism (Leader Election & Mutual Exclusion)

* **Action:** In the **`client`** terminal, reserve `D2` for `alice`, then submit a competing reservation for `D2` by `bob` through another peer:

  ```
  py coordination_client.py 127.0.0.1:9301 reserve --resource D2 --rider alice --request-id alice-1
  py coordination_client.py 127.0.0.1:9302 reserve --resource D2 --rider bob --request-id bob-1
  
  
  ```

* **Verify:**

  * Command 1 returns `"status": "reserved"` under the Bully-elected Primary (`D4`).

  * Command 2 returns `"status": "conflict"`, proving mutual exclusion prevents double-booking.

### Step 6: Replication Behavior & ACID Rollback

* **Action:** In the **`client`** terminal, compare replica status across two nodes (`D1` and `D4`), then inject a mid-transaction failure (`--fail-step after_booking`) on `D3`:

  ```
  py coordination_client.py 127.0.0.1:9301 status
  py coordination_client.py 127.0.0.1:9304 status
  py coordination_client.py 127.0.0.1:9301 reserve --resource D3 --rider bob --request-id bob-abort --fail-step after_booking
  py coordination_client.py 127.0.0.1:9304 status
  
  
  ```

* **Verify:**

  * Both `status` outputs show `"quorum_met": true`, `"replicated_to"`, matching `last_seq`, and identical `bookings` and `rides` rows across separate `.db` replicas.

  * The fault-injected request returns `"status": "aborted"` (`"reason": "simulated_mid_tx_failure"`), and the follow-up `status` confirms `D3` has **zero** partial rows persisted.

### Step 7: Failure and Recovery Demonstration

* **Action:**

  1. **Crash Primary (`D4`):** Click the **`d4`** terminal and press **`Ctrl + C`**. Wait \~2 seconds.

  2. **Verify Failover:** In **`client`**, run:

     ```
     py coordination_client.py 127.0.0.1:9303 status
     
     
     ```

     Confirm `"leader": "D3"` with an incremented epoch and Alice's booking intact.

  3. **Commit while `D4` is down:** In **`client`**, reserve `D3` for `carol`:

     ```
     py coordination_client.py 127.0.0.1:9301 reserve --resource D3 --rider carol --request-id carol-1
     
     
     ```

     Confirm `"status": "reserved"` and `"quorum_met": true` across the 3 surviving replicas.

  4. **Recover `D4` (`C_SYNC`):** Restart `D4` in the **`d4`** terminal:

     ```
     py driver_service.py D4 9104 33.7739 -117.9414 drivers.local 9304 127.0.0.1:9301
     
     
     ```

     Wait \~2 seconds, then check `D4` in **`client`**:

     ```
     py coordination_client.py 127.0.0.1:9304 status
     
     
     ```

     Confirm `D4` caught up via `C_SYNC` to the latest `last_seq` with both Alice's and Carol's bookings present.

  5. **Verify Causal Event Ordering:** Stop `d1`–`d4` (`Ctrl + C`), then run in **`client`**:

     ```
     py ordered_logs.py logs/coordination --check
     
     
     ```

     Confirm all Lamport logical clock causal pairs pass with zero errors.

### Step 8: Summary of What Each Group Member Implemented

* **Action:** Conclude the video by displaying the Team Contributions table below (or a summary slide) and briefly stating what each group member built.

| Team Member | Contributions | 
| ----- | ----- | 
| **Son Nguyen** | Matching Service HTTP gateway (`matching_service.py`), OC RideShare Web UI, Euclidean distance matching, dynamic driver registration, and idempotent request handling | 
| **Jayson Verana** | Primary-Backup replication with majority quorum, per-node SQLite ledger replicas (`data/D*-ledger.db`), and `C_SYNC` crash-recovery catch-up (`coordination.py`) | 
| **Melissa Marie Gandara** | Multi-step ACID ride-assignment transactions, SQLite savepoints, fault-injected `TX_ABORT` rollback (`--fail-step after_booking`), and audit history logging | 
| **Austin Menh** | Peer-to-peer (P2P) TCP ring overlay, dynamic peer join/discovery, and `PEER LOOKUP` routing (`peer_overlay.py`, `peer_client.py`) | 
| **Terry Lo** | Numeric Bully leader election, centralized mutual exclusion with 5-second leased grants, epoch fencing, and leader failover (`coordination.py`, `coordination_node.py`) | 
| **Vincent Trung** | Driver service HTTP `/assign` endpoint (`driver_service.py`), TCP pub-sub event broker (`event_broker.py`, `messaging.py`, `subscriber.py`), and JSON wire marshalling logs | 
| **Nick Breeding** | Lamport logical clocks, deterministic causal event log verification (`ordered_logs.py`), automated 7-test `unittest` suite (`test_coordination.py`, `demo_coordination.py`), and CLI test clients | 

## 7. Architecture, Files & Port Allocations

| File | Role | 
| ----- | ----- | 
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
