"""Milestone 4 & 5: Lamport clocks, Bully election, mutual exclusion,
Primary-Backup replication, multi-step ACID transactions, and crash recovery.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid


def priority(node_id):
    match = re.fullmatch(r"([A-Za-z]+)(\d+)", node_id)
    if match:
        return (1, int(match.group(2)), node_id)
    return (0, 0, node_id)


class LogicalClock:
    def __init__(self, node_id, folder):
        self.value = 0
        self.node_id = node_id
        self.lock = threading.Lock()
        self.session = uuid.uuid4().hex
        Path(folder).mkdir(parents=True, exist_ok=True)
        self.path = Path(folder) / (node_id + "-events.jsonl")

    def event(self, kind, remote=0, **fields):
        if not isinstance(remote, int) or isinstance(remote, bool) or remote < 0:
            raise ValueError("logical timestamp must be a nonnegative integer")
        with self.lock:
            self.value = max(self.value, remote) + 1
            record = dict(fields, node=self.node_id, session=self.session,
                          clock=self.value, event=kind,
                          event_id=f"{self.node_id}:{self.session}:{self.value}")
            with self.path.open("a", encoding="utf-8") as out:
                out.write(json.dumps(record, sort_keys=True) + "\n")
            return self.value


class Ledger:
    """Per-node SQLite replica with ACID transactions, epoch fencing, and replicated log."""

    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS authority (
                  singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                  owner TEXT, epoch INTEGER NOT NULL, token TEXT,
                  holder TEXT, expires REAL);
                INSERT OR IGNORE INTO authority VALUES (1, NULL, 0, NULL, NULL, 0);
                CREATE TABLE IF NOT EXISTS bookings (
                  resource TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
                  rider TEXT NOT NULL, node TEXT NOT NULL, epoch INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS rides (
                  ride_id TEXT PRIMARY KEY, resource TEXT NOT NULL,
                  rider TEXT NOT NULL, status TEXT NOT NULL, epoch INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS replicated_log (
                  seq INTEGER PRIMARY KEY, epoch INTEGER NOT NULL,
                  resource TEXT NOT NULL, request_id TEXT NOT NULL,
                  rider TEXT NOT NULL, node TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS history (
                  sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                  event TEXT NOT NULL, details TEXT NOT NULL);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def audit(db, event, **details):
        db.execute("INSERT INTO history(event, details) VALUES (?, ?)",
                   (event, json.dumps(details, sort_keys=True)))

    def elect(self, owner):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM authority").fetchone()
            if row["owner"] != owner:
                db.execute("UPDATE authority SET owner=?, epoch=epoch+1, token=NULL, holder=NULL, expires=0", (owner,))
                self.audit(db, "FENCE", owner=owner, epoch=row["epoch"] + 1)
            return db.execute("SELECT epoch FROM authority").fetchone()[0]

    def update_authority_from_primary(self, owner, epoch):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM authority").fetchone()
            if epoch > row["epoch"]:
                db.execute("UPDATE authority SET owner=?, epoch=?, token=NULL, holder=NULL, expires=0",
                           (owner, epoch))

    def last_seq(self):
        with self.connect() as db:
            row = db.execute("SELECT COALESCE(MAX(seq), 0) AS s FROM replicated_log").fetchone()
            return row["s"]

    def entries_since(self, since_seq):
        with self.connect() as db:
            rows = db.execute(
                "SELECT seq, epoch, resource, request_id, rider, node FROM replicated_log WHERE seq > ? ORDER BY seq",
                (since_seq,),
            ).fetchall()
            return [dict(r) for r in rows]

    def apply_replica(self, entry):
        """Apply a committed primary log entry deterministically on a backup replica."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM replicated_log WHERE seq=?", (entry["seq"],)).fetchone():
                return {"status": "ok", "duplicate_seq": True}
            db.execute(
                "INSERT OR IGNORE INTO bookings VALUES (?, ?, ?, ?, ?)",
                (entry["resource"], entry["request_id"], entry["rider"], entry["node"], entry["epoch"]),
            )
            db.execute(
                "INSERT OR IGNORE INTO rides VALUES (?, ?, ?, ?, ?)",
                (entry["request_id"], entry["resource"], entry["rider"], "CONFIRMED", entry["epoch"]),
            )
            db.execute(
                "INSERT INTO replicated_log VALUES (?, ?, ?, ?, ?, ?)",
                (entry["seq"], entry["epoch"], entry["resource"], entry["request_id"], entry["rider"], entry["node"]),
            )
            self.audit(db, "REPLICATE_APPLY", seq=entry["seq"], resource=entry["resource"],
                       request_id=entry["request_id"], epoch=entry["epoch"])
            return {"status": "ok", "seq": entry["seq"]}

    def operate(self, owner, epoch, op, message):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM authority").fetchone()
            if row["owner"] != owner or row["epoch"] != epoch:
                return {"status": "stale_leader"}
            now = time.time()
            if op == "ACQUIRE":
                if row["token"] and row["expires"] > now:
                    return {"status": "busy"}
                token = uuid.uuid4().hex
                db.execute("UPDATE authority SET token=?, holder=?, expires=?", (token, message["holder"], now + 5))
                self.audit(db, "GRANT", holder=message["holder"], token=token, epoch=epoch)
                return {"status": "granted", "token": token, "epoch": epoch, "lease_seconds": 5}
            if (not row["token"] or row["token"] != message.get("token")
                    or row["holder"] != message.get("holder") or row["expires"] <= now):
                return {"status": "invalid_grant"}
            if op == "RELEASE":
                db.execute("UPDATE authority SET token=NULL, holder=NULL, expires=0")
                self.audit(db, "RELEASE", token=row["token"], epoch=epoch)
                return {"status": "released"}
            if op != "COMMIT":
                raise ValueError("unknown ledger operation")

            resource, request_id, rider = (message[k] for k in ("resource", "request_id", "rider"))
            fail_step = message.get("fail_step")
            if not all(isinstance(x, str) and 0 < len(x) <= 200 for x in (resource, request_id, rider)):
                raise ValueError("resource, request_id and rider must be strings of 1..200 characters")

            previous = db.execute("SELECT * FROM bookings WHERE request_id=?", (request_id,)).fetchone()
            if previous:
                same = previous["resource"] == resource and previous["rider"] == rider
                return {"status": "reserved" if same else "request_id_conflict", "duplicate": same}
            if db.execute("SELECT 1 FROM bookings WHERE resource=?", (resource,)).fetchone():
                self.audit(db, "CONFLICT", resource=resource, request_id=request_id, epoch=epoch)
                return {"status": "conflict", "resource": resource}

            # Multi-step ACID ride-assignment transaction
            self.audit(db, "TX_BEGIN", resource=resource, request_id=request_id, rider=rider, epoch=epoch)
            db.execute("SAVEPOINT ride_tx")
            try:
                # Step 1: Reserve driver slot in bookings
                db.execute("INSERT INTO bookings VALUES (?, ?, ?, ?, ?)",
                           (resource, request_id, rider, message["holder"], epoch))
                # Optional fault injection to demonstrate ACID Atomicity / Rollback
                if fail_step == "after_booking":
                    raise RuntimeError("simulated_mid_tx_failure")
                # Step 2: Create confirmed ride record
                db.execute("INSERT INTO rides VALUES (?, ?, ?, ?, ?)",
                           (request_id, resource, rider, "CONFIRMED", epoch))
                # Step 3: Append to primary's total-order replicated log
                seq = db.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM replicated_log").fetchone()[0]
                db.execute("INSERT INTO replicated_log VALUES (?, ?, ?, ?, ?, ?)",
                           (seq, epoch, resource, request_id, rider, message["holder"]))
                db.execute("RELEASE SAVEPOINT ride_tx")
            except RuntimeError as err:
                db.execute("ROLLBACK TO SAVEPOINT ride_tx")
                db.execute("RELEASE SAVEPOINT ride_tx")
                self.audit(db, "TX_ABORT", resource=resource, request_id=request_id, reason=str(err), epoch=epoch)
                return {"status": "aborted", "resource": resource, "request_id": request_id, "reason": str(err)}

            self.audit(db, "TX_COMMIT", seq=seq, resource=resource, request_id=request_id,
                       holder=message["holder"], epoch=epoch, token=row["token"])
            entry = {"seq": seq, "epoch": epoch, "resource": resource,
                     "request_id": request_id, "rider": rider, "node": message["holder"]}
            return {"status": "reserved", "resource": resource, "epoch": epoch, "seq": seq, "entry": entry}

    def snapshot(self):
        with self.connect() as db:
            return {
                "db_path": self.path,
                "last_seq": db.execute("SELECT COALESCE(MAX(seq), 0) FROM replicated_log").fetchone()[0],
                "authority": dict(db.execute("SELECT * FROM authority").fetchone()),
                "bookings": [dict(r) for r in db.execute("SELECT * FROM bookings ORDER BY resource")],
                "rides": [dict(r) for r in db.execute("SELECT * FROM rides ORDER BY ride_id")],
                "history": [dict(r) for r in db.execute("SELECT * FROM history ORDER BY sequence")],
                "history_count": db.execute("SELECT COUNT(*) FROM history").fetchone()[0],
            }


class Coordination:
    def __init__(self, node, store):
        self.node = node
        self.ledger = Ledger(store)
        self.owner = f"{node.driver_id}:{node.identity['incarnation']}"
        self.leader = None
        self.epoch = None
        self.lock = threading.RLock()
        self.electing = threading.Lock()
        self.stopped = threading.Event()
        self.monitor_thread = threading.Thread(target=self.monitor, daemon=True)

    def start(self):
        self.monitor_thread.start()

    def stop(self):
        self.stopped.set()
        if self.monitor_thread.is_alive():
            self.monitor_thread.join(timeout=2)

    def monitor(self):
        while not self.stopped.wait(0.6):
            try:
                self.elect()
            except (OSError, ValueError, sqlite3.Error) as error:
                self.node.clock.event("ELECTION_RETRY", detail=str(error))

    def trigger(self):
        threading.Thread(target=self.elect, daemon=True).start()

    def sync_from_peers(self):
        """Pull any missed committed entries from live peers (crash-recovery catch-up)."""
        since = self.ledger.last_seq()
        for peer in self.node._others():
            try:
                reply = self.node._call((peer["host"], peer["port"]),
                                        {"op": "C_SYNC", "since_seq": since}, timeout=0.6)
                if reply.get("status") == "ok":
                    entries = reply.get("entries", [])
                    for entry in entries:
                        self.ledger.apply_replica(entry)
                    if entries:
                        self.node.clock.event("REPLICA_SYNC", count=len(entries), from_peer=peer["id"])
                        since = self.ledger.last_seq()
            except (OSError, ValueError):
                pass

    def replicate_entry(self, entry):
        """Eager Primary-Backup propagation to all live backups with majority quorum check."""
        peers = self.node._others()
        acks = [self.node.driver_id]
        for peer in peers:
            try:
                reply = self.node._call((peer["host"], peer["port"]),
                                        {"op": "C_REPLICATE", "entry": entry}, timeout=0.6)
                if reply.get("status") == "ok":
                    acks.append(peer["id"])
            except (OSError, ValueError):
                self.node.clock.event("REPLICATE_UNREACHABLE", target_peer=peer["id"], seq=entry["seq"])
        total = len(peers) + 1
        quorum = (total // 2) + 1
        self.node.clock.event("REPLICATED", seq=entry["seq"], acks=acks, quorum_met=len(acks) >= quorum)
        return acks, len(acks) >= quorum

    def elect(self):
        if self.stopped.is_set() or not self.electing.acquire(blocking=False):
            return
        try:
            higher = sorted((p for p in self.node._others()
                             if priority(p["id"]) > priority(self.node.driver_id)),
                            key=lambda p: priority(p["id"]), reverse=True)
            for peer in higher:
                try:
                    reply = self.node._call((peer["host"], peer["port"]),
                                            {"op": "C_ELECTION"}, timeout=0.4)
                    if reply["status"] == "ok":
                        with self.lock:
                            if self.leader == self.node.driver_id:
                                self.leader, self.epoch = None, None
                        return
                except (OSError, ValueError):
                    pass
            # Before taking over as Primary, sync any committed entries from live peers
            self.sync_from_peers()
            with self.lock:
                epoch = self.ledger.elect(self.owner)
                changed = self.leader != self.node.driver_id or self.epoch != epoch
                self.leader, self.epoch = self.node.driver_id, epoch
            if changed:
                self.node.clock.event("ELECTED", leader=self.leader, epoch=epoch)
                self.node.log(f"COORDINATOR leader={self.leader} epoch={epoch}")
            for peer in self.node._others():
                try:
                    self.node._call((peer["host"], peer["port"]),
                                    {"op": "C_COORDINATOR", "leader": self.node.driver_id,
                                     "epoch": epoch, "owner": self.owner}, timeout=0.4)
                except (OSError, ValueError):
                    pass
        finally:
            self.electing.release()

    def handle(self, message):
        op = message["op"]
        if op == "C_ELECTION":
            self.trigger()
            return {"status": "ok"}
        if op == "C_COORDINATOR":
            self.ledger.update_authority_from_primary(message["owner"], message["epoch"])
            with self.lock:
                changed = self.leader != message["leader"] or self.epoch != message["epoch"]
                self.leader, self.epoch = message["leader"], message["epoch"]
            if changed:
                self.node.clock.event("LEADER", leader=self.leader, epoch=self.epoch)
                threading.Thread(target=self.sync_from_peers, daemon=True).start()
            return {"status": "ok"}
        if op == "C_REPLICATE":
            return self.ledger.apply_replica(message["entry"])
        if op == "C_SYNC":
            since = int(message.get("since_seq", 0))
            return {"status": "ok", "entries": self.ledger.entries_since(since)}
        if op == "C_STATUS":
            with self.lock:
                return {"status": "ok", "node": self.node.driver_id,
                        "leader": self.leader, "epoch": self.epoch,
                        "ledger": self.ledger.snapshot()}
        if op == "C_RESERVE":
            return self.reserve(
                message["resource"], message["request_id"], message["rider"],
                message.get("hold", 0), message.get("fail_step"),
            )
        if op in ("C_ACQUIRE", "C_COMMIT", "C_RELEASE"):
            with self.lock:
                if self.leader != self.node.driver_id or message.get("epoch") != self.epoch:
                    return {"status": "not_leader", "leader": self.leader, "epoch": self.epoch}
                result = self.ledger.operate(self.owner, self.epoch, op[2:], message)
            self.node.clock.event(op[2:], outcome=result["status"], holder=message.get("holder"))
            if op == "C_COMMIT" and result.get("status") == "reserved" and "entry" in result:
                acks, quorum_met = self.replicate_entry(result.pop("entry"))
                result["replicated_to"] = acks
                result["quorum_met"] = quorum_met
            return result
        raise ValueError("unknown coordination operation")

    def reserve(self, resource, request_id, rider, hold=0, fail_step=None):
        hold = float(hold)
        if not 0 <= hold <= 2:
            raise ValueError("demo hold must be between 0 and 2 seconds")
        deadline = time.monotonic() + 12
        holder = self.owner + ":" + uuid.uuid4().hex
        while time.monotonic() < deadline and not self.stopped.is_set():
            with self.lock:
                leader, epoch = self.leader, self.epoch
            with self.node.lock:
                peer = self.node.members.get(leader)
                address = (peer["host"], peer["port"]) if peer else None
            if address is None:
                self.elect()
                self.stopped.wait(0.1)
                continue
            common = {"holder": holder, "epoch": epoch}
            try:
                grant = self.node._call(address, dict(common, op="C_ACQUIRE"), timeout=1)
                if grant["status"] == "not_leader":
                    if grant.get("leader") and grant.get("epoch"):
                        with self.lock:
                            self.leader = grant["leader"]
                            self.epoch = grant["epoch"]
                    else:
                        self.elect()
                        self.stopped.wait(0.05)
                        continue
                if grant["status"] != "granted":
                    self.stopped.wait(0.05)
                    continue
                common["token"] = grant["token"]
                self.node.clock.event("CS_ENTER", token=grant["token"], leader=leader, epoch=epoch)
                try:
                    self.stopped.wait(hold)
                    result = self.node._call(
                        address,
                        dict(common, op="C_COMMIT", resource=resource,
                             request_id=request_id, rider=rider, fail_step=fail_step),
                        timeout=3,
                    )
                finally:
                    self.node.clock.event("CS_EXIT", token=grant["token"], leader=leader, epoch=epoch)
                    try:
                        self.node._call(address, dict(common, op="C_RELEASE"), timeout=1)
                    except (OSError, ValueError):
                        pass
                if result["status"] in ("reserved", "conflict", "request_id_conflict", "aborted"):
                    return result
            except (OSError, ValueError):
                self.elect()
                self.stopped.wait(0.1)
        return {"status": "coordination_unavailable"}
