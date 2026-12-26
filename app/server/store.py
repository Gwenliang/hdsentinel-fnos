"""SQLite persistence for health samples and events."""
from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import time
from typing import Any


class Store:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, timeout=20, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=DELETE")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA temp_store=MEMORY")
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    disk_id TEXT NOT NULL,
                    temp REAL,
                    health REAL,
                    status TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_samples_disk_ts
                    ON samples(disk_id, ts);

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    disk_id TEXT,
                    level TEXT NOT NULL DEFAULT 'info',
                    kind TEXT NOT NULL DEFAULT 'notice',
                    title TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    notify INTEGER NOT NULL DEFAULT 0,
                    notified INTEGER NOT NULL DEFAULT 0,
                    notify_error TEXT NOT NULL DEFAULT '',
                    notify_attempts INTEGER NOT NULL DEFAULT 0,
                    notify_next INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);

                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    auto INTEGER NOT NULL DEFAULT 0,
                    nochange INTEGER NOT NULL DEFAULT 0,
                    disks TEXT NOT NULL DEFAULT '[]',
                    deltas TEXT NOT NULL DEFAULT '{}',
                    summary TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_snapshots_ts ON snapshots(ts);

                CREATE TABLE IF NOT EXISTS alert_state (
                    disk_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL DEFAULT '',
                    sev INTEGER NOT NULL DEFAULT 0,
                    reason TEXT NOT NULL DEFAULT '',
                    updated_ts INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS surface_tests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    disk_id TEXT NOT NULL,
                    device TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL,
                    pattern TEXT NOT NULL DEFAULT '',
                    order_name TEXT NOT NULL DEFAULT 'sequential',
                    start_block INTEGER NOT NULL DEFAULT 0,
                    end_block INTEGER NOT NULL DEFAULT 9999,
                    start_ts INTEGER NOT NULL,
                    end_ts INTEGER,
                    status TEXT NOT NULL DEFAULT 'running',
                    bytes_total INTEGER NOT NULL DEFAULT 0,
                    bytes_done INTEGER NOT NULL DEFAULT 0,
                    errors INTEGER NOT NULL DEFAULT 0,
                    repaired INTEGER NOT NULL DEFAULT 0,
                    bad_blocks INTEGER NOT NULL DEFAULT 0,
                    max_temp REAL,
                    message TEXT NOT NULL DEFAULT '',
                    blocks TEXT NOT NULL DEFAULT '',
                    error_log TEXT NOT NULL DEFAULT '[]',
                    direct_io INTEGER NOT NULL DEFAULT 1
                );
                CREATE INDEX IF NOT EXISTS idx_surface_disk_ts
                    ON surface_tests(disk_id, start_ts);

                CREATE TABLE IF NOT EXISTS badsector_scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    disk_id TEXT NOT NULL,
                    device TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    unit TEXT NOT NULL DEFAULT 'cylinder',
                    start_value INTEGER NOT NULL DEFAULT 0,
                    end_value INTEGER NOT NULL DEFAULT 0,
                    start_cylinder INTEGER NOT NULL DEFAULT 0,
                    end_cylinder INTEGER NOT NULL DEFAULT 0,
                    start_byte INTEGER NOT NULL DEFAULT 0,
                    end_byte INTEGER NOT NULL DEFAULT 0,
                    timeout_ms INTEGER NOT NULL DEFAULT 3000,
                    accurate INTEGER NOT NULL DEFAULT 0,
                    prevent_sleep INTEGER NOT NULL DEFAULT 0,
                    slow_threshold_ms INTEGER NOT NULL DEFAULT 0,
                    b_ms REAL NOT NULL DEFAULT 0,
                    phase TEXT NOT NULL DEFAULT 'detect',
                    status TEXT NOT NULL DEFAULT 'running',
                    start_ts INTEGER NOT NULL,
                    end_ts INTEGER,
                    total_cylinders INTEGER NOT NULL DEFAULT 0,
                    cylinders_done INTEGER NOT NULL DEFAULT 0,
                    total_bytes INTEGER NOT NULL DEFAULT 0,
                    bytes_done INTEGER NOT NULL DEFAULT 0,
                    speed_bps REAL NOT NULL DEFAULT 0,
                    counts TEXT NOT NULL DEFAULT '{}',
                    bad_count INTEGER NOT NULL DEFAULT 0,
                    slow_count INTEGER NOT NULL DEFAULT 0,
                    details TEXT NOT NULL DEFAULT '[]',
                    repaired_count INTEGER NOT NULL DEFAULT 0,
                    repair_failed_count INTEGER NOT NULL DEFAULT 0,
                    repair_target_count INTEGER NOT NULL DEFAULT 0,
                    repair_total_cylinders INTEGER NOT NULL DEFAULT 0,
                    repair_cylinders_done INTEGER NOT NULL DEFAULT 0,
                    repair_total_bytes INTEGER NOT NULL DEFAULT 0,
                    repair_bytes_done INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '',
                    direct_io INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_badsector_disk_ts
                    ON badsector_scans(disk_id, start_ts);

                CREATE TABLE IF NOT EXISTS blockread_scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    disk_id TEXT NOT NULL,
                    device TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    start_lba INTEGER NOT NULL DEFAULT 0,
                    end_lba INTEGER NOT NULL DEFAULT 0,
                    block_size INTEGER NOT NULL DEFAULT 131072,
                    timeout_ms INTEGER NOT NULL DEFAULT 3000,
                    status TEXT NOT NULL DEFAULT 'running',
                    start_ts INTEGER NOT NULL,
                    end_ts INTEGER,
                    total_sectors INTEGER NOT NULL DEFAULT 0,
                    total_blocks INTEGER NOT NULL DEFAULT 0,
                    total_bytes INTEGER NOT NULL DEFAULT 0,
                    blocks_done INTEGER NOT NULL DEFAULT 0,
                    bytes_done INTEGER NOT NULL DEFAULT 0,
                    current_lba INTEGER NOT NULL DEFAULT 0,
                    speed_bps REAL NOT NULL DEFAULT 0,
                    eta_seconds REAL NOT NULL DEFAULT 0,
                    bins TEXT NOT NULL DEFAULT '{}',
                    errors TEXT NOT NULL DEFAULT '{}',
                    details TEXT NOT NULL DEFAULT '[]',
                    message TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_blockread_disk_ts
                    ON blockread_scans(disk_id, start_ts);
                """
            )
            try:
                bad_cols = {row[1] for row in self.conn.execute("PRAGMA table_info(badsector_scans)")}
                if "b_ms" not in bad_cols:
                    self.conn.execute(
                        "ALTER TABLE badsector_scans ADD COLUMN b_ms REAL NOT NULL DEFAULT 0"
                    )
            except Exception:  # noqa: BLE001
                pass
            try:
                event_cols = {row[1] for row in self.conn.execute("PRAGMA table_info(events)")}
                if "notify_attempts" not in event_cols:
                    self.conn.execute(
                        "ALTER TABLE events ADD COLUMN notify_attempts INTEGER NOT NULL DEFAULT 0"
                    )
                if "notify_next" not in event_cols:
                    self.conn.execute(
                        "ALTER TABLE events ADD COLUMN notify_next INTEGER NOT NULL DEFAULT 0"
                    )
            except Exception:  # noqa: BLE001
                pass
            self.conn.commit()

    # ------------------------------------------------------------------
    # samples
    # ------------------------------------------------------------------

    def add_sample(
        self,
        ts: float,
        disk_id: str,
        temp: float | None,
        health: float | None,
        status: str,
    ) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO samples(ts,disk_id,temp,health,status) VALUES(?,?,?,?,?)",
                (int(ts), disk_id, temp, health, status),
            )
            self.conn.commit()

    def last_sample(self, disk_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT ts,disk_id,temp,health,status FROM samples "
                "WHERE disk_id=? ORDER BY ts DESC LIMIT 1",
                (disk_id,),
            ).fetchone()
        return dict(row) if row else None

    def history(
        self,
        disk_id: str,
        hours: float = 24,
        max_points: int = 360,
    ) -> list[dict[str, Any]]:
        since = int(time.time() - max(0.1, float(hours)) * 3600)
        with self.lock:
            rows = self.conn.execute(
                "SELECT ts,temp,health,status FROM samples "
                "WHERE disk_id=? AND ts>=? ORDER BY ts ASC",
                (disk_id, since),
            ).fetchall()
        data = [
            {
                "t": int(r["ts"]),
                "temp": r["temp"],
                "health": r["health"],
                "status": r["status"],
            }
            for r in rows
        ]
        if len(data) <= max_points:
            return data

        bucket = max(2, math.ceil(len(data) / max_points))
        out: list[dict[str, Any]] = []
        for i in range(0, len(data), bucket):
            chunk = data[i:i + bucket]
            temps = [x["temp"] for x in chunk if x["temp"] is not None]
            healths = [x["health"] for x in chunk if x["health"] is not None]
            out.append({
                "t": chunk[-1]["t"],
                "temp": round(sum(temps) / len(temps), 1) if temps else None,
                "health": round(sum(healths) / len(healths), 1) if healths else None,
                "status": chunk[-1]["status"],
            })
        return out

    def export_rows(
        self,
        disk_id: str | None = None,
        hours: float = 720,
    ) -> list[dict[str, Any]]:
        since = int(time.time() - max(0.1, float(hours)) * 3600)
        sql = "SELECT ts,disk_id,temp,health,status FROM samples WHERE ts>=?"
        args: list[Any] = [since]
        if disk_id:
            sql += " AND disk_id=?"
            args.append(disk_id)
        sql += " ORDER BY ts ASC"
        with self.lock:
            rows = self.conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def prune(self, retain_days: float) -> int:
        cutoff = int(time.time() - max(0.1, float(retain_days)) * 86400)
        with self.lock:
            cur = self.conn.execute("DELETE FROM samples WHERE ts<?", (cutoff,))
            self.conn.execute("DELETE FROM events WHERE ts<?", (cutoff,))
            self.conn.execute(
                "DELETE FROM surface_tests WHERE start_ts<? AND status!='running'", (cutoff,)
            )
            self.conn.execute(
                "DELETE FROM badsector_scans WHERE start_ts<? AND status!='running'", (cutoff,)
            )
            self.conn.execute(
                "DELETE FROM blockread_scans WHERE start_ts<? AND status!='running'", (cutoff,)
            )
            self.conn.commit()
        return cur.rowcount

    # ------------------------------------------------------------------
    # surface tests
    # ------------------------------------------------------------------

    SURFACE_FIELDS = {
        "end_ts", "status", "bytes_total", "bytes_done", "errors", "repaired",
        "bad_blocks", "max_temp", "message", "blocks", "error_log", "direct_io",
    }

    def surface_create(
        self,
        disk_id: str,
        device: str,
        model: str,
        mode: str,
        pattern: str,
        order_name: str,
        start_block: int,
        end_block: int,
        bytes_total: int,
    ) -> int:
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO surface_tests("
                "disk_id,device,model,mode,pattern,order_name,start_block,end_block,"
                "start_ts,status,bytes_total,blocks"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    disk_id, device, model, mode, pattern, order_name,
                    int(start_block), int(end_block), int(time.time()),
                    "running", int(bytes_total), "0" * 10000,
                ),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def surface_update(self, test_id: int, **fields: Any) -> None:
        sets: list[str] = []
        args: list[Any] = []
        for key, value in fields.items():
            if key not in self.SURFACE_FIELDS:
                continue
            sets.append(f"{key}=?")
            if key == "direct_io":
                args.append(1 if value else 0)
            else:
                args.append(value)
        if not sets:
            return
        args.append(int(test_id))
        with self.lock:
            self.conn.execute(
                f"UPDATE surface_tests SET {', '.join(sets)} WHERE id=?", args
            )
            self.conn.commit()

    def surface_get(self, test_id: int) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM surface_tests WHERE id=?", (int(test_id),)
            ).fetchone()
        return dict(row) if row else None

    def surface_latest(self, disk_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM surface_tests WHERE disk_id=? "
                "ORDER BY id DESC LIMIT 1",
                (disk_id,),
            ).fetchone()
        return dict(row) if row else None

    def surface_history(self, disk_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT id,disk_id,device,model,mode,pattern,order_name,"
                "start_block,end_block,start_ts,end_ts,status,bytes_total,"
                "bytes_done,errors,repaired,bad_blocks,max_temp,message,"
                "direct_io "
                "FROM surface_tests WHERE disk_id=? ORDER BY id DESC LIMIT ?",
                (disk_id, max(1, min(100, int(limit)))),
            ).fetchall()
        return [dict(r) for r in rows]

    def surface_mark_interrupted(self) -> int:
        with self.lock:
            cur = self.conn.execute(
                "UPDATE surface_tests SET status='failed', end_ts=?, "
                "message=CASE WHEN message='' THEN '服务重启，表面测试中断' ELSE message END "
                "WHERE status='running'",
                (int(time.time()),),
            )
            self.conn.commit()
        return cur.rowcount

    # ------------------------------------------------------------------
    # DiskGenius-style bad sector scans
    # ------------------------------------------------------------------

    BADSECTOR_FIELDS = {
        "phase", "status", "end_ts", "total_cylinders", "cylinders_done",
        "total_bytes", "bytes_done", "speed_bps", "counts", "bad_count",
        "slow_count", "details", "repaired_count", "repair_failed_count",
        "repair_target_count", "repair_total_cylinders", "repair_cylinders_done",
        "repair_total_bytes", "repair_bytes_done", "b_ms",
        "message", "direct_io",
    }

    def badsector_create(
        self,
        disk_id: str,
        device: str,
        model: str,
        unit: str,
        start_value: int,
        end_value: int,
        start_cylinder: int,
        end_cylinder: int,
        start_byte: int,
        end_byte: int,
        timeout_ms: int,
        accurate: bool,
        prevent_sleep: bool,
        slow_threshold_ms: int,
        total_cylinders: int,
        total_bytes: int,
        b_ms: float = 0.0,
    ) -> int:
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO badsector_scans("
                "disk_id,device,model,unit,start_value,end_value,"
                "start_cylinder,end_cylinder,start_byte,end_byte,timeout_ms,"
                "accurate,prevent_sleep,slow_threshold_ms,b_ms,phase,status,start_ts,"
                "total_cylinders,total_bytes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    disk_id, device, model, unit, int(start_value), int(end_value),
                    int(start_cylinder), int(end_cylinder), int(start_byte), int(end_byte),
                    int(timeout_ms), 1 if accurate else 0, 1 if prevent_sleep else 0,
                    int(slow_threshold_ms), float(b_ms), "detect", "running", int(time.time()),
                    int(total_cylinders), int(total_bytes),
                ),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def badsector_update(self, scan_id: int, **fields: Any) -> None:
        sets: list[str] = []
        args: list[Any] = []
        for key, value in fields.items():
            if key not in self.BADSECTOR_FIELDS:
                continue
            sets.append(f"{key}=?")
            args.append(value)
        if not sets:
            return
        args.append(int(scan_id))
        with self.lock:
            self.conn.execute(
                f"UPDATE badsector_scans SET {', '.join(sets)} WHERE id=?", args
            )
            self.conn.commit()

    def badsector_get(self, scan_id: int) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM badsector_scans WHERE id=?", (int(scan_id),)
            ).fetchone()
        return dict(row) if row else None

    def badsector_latest(self, disk_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM badsector_scans WHERE disk_id=? ORDER BY id DESC LIMIT 1",
                (disk_id,),
            ).fetchone()
        return dict(row) if row else None

    def badsector_clear(self, disk_id: str) -> int:
        with self.lock:
            cur = self.conn.execute(
                "DELETE FROM badsector_scans WHERE disk_id=? AND status!='running'",
                (disk_id,),
            )
            self.conn.commit()
        return cur.rowcount

    def badsector_mark_interrupted(self) -> int:
        with self.lock:
            cur = self.conn.execute(
                "UPDATE badsector_scans SET status='failed', end_ts=?, "
                "message=CASE WHEN message='' THEN '服务重启，坏道检测/修复中断' ELSE message END "
                "WHERE status='running'",
                (int(time.time()),),
            )
            self.conn.commit()
        return cur.rowcount

    # ------------------------------------------------------------------
    # LBA block-read scans
    # ------------------------------------------------------------------

    BLOCKREAD_FIELDS = {
        "status", "end_ts", "blocks_done", "bytes_done", "current_lba",
        "speed_bps", "eta_seconds", "bins", "errors", "details", "message",
    }

    def blockread_create(
        self,
        disk_id: str,
        device: str,
        model: str,
        start_lba: int,
        end_lba: int,
        block_size: int,
        timeout_ms: int,
        total_sectors: int,
        total_blocks: int,
        total_bytes: int,
    ) -> int:
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO blockread_scans("
                "disk_id,device,model,start_lba,end_lba,block_size,timeout_ms,"
                "status,start_ts,total_sectors,total_blocks,total_bytes,current_lba"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    disk_id, device, model, int(start_lba), int(end_lba),
                    int(block_size), int(timeout_ms), "running", int(time.time()),
                    int(total_sectors), int(total_blocks), int(total_bytes), int(start_lba),
                ),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def blockread_update(self, scan_id: int, **fields: Any) -> None:
        sets: list[str] = []
        args: list[Any] = []
        for key, value in fields.items():
            if key not in self.BLOCKREAD_FIELDS:
                continue
            sets.append(f"{key}=?")
            args.append(value)
        if not sets:
            return
        args.append(int(scan_id))
        with self.lock:
            self.conn.execute(
                f"UPDATE blockread_scans SET {', '.join(sets)} WHERE id=?", args
            )
            self.conn.commit()

    def blockread_get(self, scan_id: int) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM blockread_scans WHERE id=?", (int(scan_id),)
            ).fetchone()
        return dict(row) if row else None

    def blockread_latest(self, disk_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM blockread_scans WHERE disk_id=? ORDER BY id DESC LIMIT 1",
                (disk_id,),
            ).fetchone()
        return dict(row) if row else None

    def blockread_clear(self, disk_id: str) -> int:
        with self.lock:
            cur = self.conn.execute(
                "DELETE FROM blockread_scans WHERE disk_id=? AND status!='running'",
                (disk_id,),
            )
            self.conn.commit()
        return cur.rowcount

    def blockread_mark_interrupted(self) -> int:
        with self.lock:
            cur = self.conn.execute(
                "UPDATE blockread_scans SET status='failed', end_ts=?, "
                "message=CASE WHEN message='' THEN '服务重启，块级读测中断' ELSE message END "
                "WHERE status='running'",
                (int(time.time()),),
            )
            self.conn.commit()
        return cur.rowcount

    # ------------------------------------------------------------------
    # snapshots
    # ------------------------------------------------------------------

    @staticmethod
    def _snapshot_row(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        for key, fallback in (("disks", []), ("deltas", {}), ("summary", {})):
            raw = out.get(key)
            try:
                out[key] = json.loads(raw) if isinstance(raw, str) and raw else fallback
            except (TypeError, ValueError):
                out[key] = fallback
        return out

    def add_snapshot(
        self,
        ts: float,
        auto: bool,
        nochange: bool,
        disks: list[dict[str, Any]],
        deltas: dict[str, list[str]],
        summary: dict[str, Any],
    ) -> dict[str, Any]:
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO snapshots(ts,auto,nochange,disks,deltas,summary) "
                "VALUES(?,?,?,?,?,?)",
                (
                    int(ts),
                    1 if auto else 0,
                    1 if nochange else 0,
                    json.dumps(disks, ensure_ascii=False),
                    json.dumps(deltas, ensure_ascii=False),
                    json.dumps(summary, ensure_ascii=False),
                ),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT id,ts,auto,nochange,disks,deltas,summary FROM snapshots WHERE id=?",
                (int(cur.lastrowid),),
            ).fetchone()
        return self._snapshot_row(row) if row else {}

    def snapshots(self, limit: int = 10, all_items: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT id,ts,auto,nochange,disks,deltas,summary FROM snapshots ORDER BY ts DESC, id DESC"
        args: list[Any] = []
        if not all_items:
            sql += " LIMIT ?"
            args.append(max(1, min(5000, int(limit))))
        with self.lock:
            rows = self.conn.execute(sql, args).fetchall()
        return [self._snapshot_row(row) for row in rows]

    def snapshot_count(self) -> int:
        with self.lock:
            row = self.conn.execute("SELECT COUNT(*) AS n FROM snapshots").fetchone()
        return int(row["n"]) if row else 0

    def latest_snapshot(self, full_only: bool = False) -> dict[str, Any] | None:
        sql = "SELECT id,ts,auto,nochange,disks,deltas,summary FROM snapshots"
        if full_only:
            sql += " WHERE nochange=0"
        sql += " ORDER BY ts DESC, id DESC LIMIT 1"
        with self.lock:
            row = self.conn.execute(sql).fetchone()
        return self._snapshot_row(row) if row else None

    def prune_snapshots(self, keep_days: float = 180, keep_max: int = 500) -> int:
        cutoff = int(time.time() - max(1.0, float(keep_days)) * 86400)
        keep_max = max(1, int(keep_max))
        removed = 0
        with self.lock:
            latest = self.conn.execute(
                "SELECT id FROM snapshots WHERE nochange=0 ORDER BY ts DESC, id DESC LIMIT 1"
            ).fetchone()
            keep_id = int(latest["id"]) if latest else None
            if keep_id is not None:
                cur = self.conn.execute(
                    "DELETE FROM snapshots WHERE ts<? AND id<>?", (cutoff, keep_id)
                )
            else:
                cur = self.conn.execute("DELETE FROM snapshots WHERE ts<?", (cutoff,))
            removed += cur.rowcount
            full = self.conn.execute(
                "SELECT id FROM snapshots WHERE nochange=0 ORDER BY ts ASC, id ASC"
            ).fetchall()
            if len(full) > keep_max:
                victims = [int(r["id"]) for r in full[: len(full) - keep_max]]
                if keep_id is not None and keep_id in victims:
                    victims.remove(keep_id)
                if victims:
                    marks = ",".join("?" for _ in victims)
                    cur = self.conn.execute(
                        f"DELETE FROM snapshots WHERE id IN ({marks})", victims
                    )
                    removed += cur.rowcount
            self.conn.commit()
        return removed

    # ------------------------------------------------------------------
    # alert state / small metadata
    # ------------------------------------------------------------------

    def load_alert_state(self) -> dict[str, dict[str, Any]]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT disk_id,kind,sev,reason,updated_ts FROM alert_state"
            ).fetchall()
        return {
            str(row["disk_id"]): {
                "kind": str(row["kind"] or ""),
                "sev": int(row["sev"] or 0),
                "reason": str(row["reason"] or ""),
                "updated_ts": int(row["updated_ts"] or 0),
            }
            for row in rows
        }

    def save_alert_state(
        self, disk_id: str, kind: str, sev: int, reason: str, ts: float
    ) -> None:
        with self.lock:
            if kind:
                self.conn.execute(
                    "INSERT INTO alert_state(disk_id,kind,sev,reason,updated_ts) "
                    "VALUES(?,?,?,?,?) ON CONFLICT(disk_id) DO UPDATE SET "
                    "kind=excluded.kind, sev=excluded.sev, reason=excluded.reason, "
                    "updated_ts=excluded.updated_ts",
                    (str(disk_id), str(kind), int(sev), str(reason)[:300], int(ts)),
                )
            else:
                self.conn.execute("DELETE FROM alert_state WHERE disk_id=?", (str(disk_id),))
            self.conn.commit()

    def clear_alert_state(self, keep_ids: set[str]) -> int:
        with self.lock:
            if not keep_ids:
                cur = self.conn.execute("DELETE FROM alert_state")
            else:
                marks = ",".join("?" for _ in keep_ids)
                cur = self.conn.execute(
                    f"DELETE FROM alert_state WHERE disk_id NOT IN ({marks})",
                    [str(x) for x in keep_ids],
                )
            self.conn.commit()
        return cur.rowcount

    def get_meta(self, key: str, default: str = "") -> str:
        with self.lock:
            row = self.conn.execute("SELECT value FROM meta WHERE key=?", (str(key),)).fetchone()
        return str(row["value"]) if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO meta(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(key), str(value)),
            )
            self.conn.commit()

    # ------------------------------------------------------------------
    # events
    # ------------------------------------------------------------------

    def add_event(
        self,
        ts: float,
        level: str,
        kind: str,
        title: str,
        message: str = "",
        disk_id: str | None = None,
        notify: bool = False,
    ) -> int:
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO events(ts,disk_id,level,kind,title,message,notify) "
                "VALUES(?,?,?,?,?,?,?)",
                (int(ts), disk_id, level, kind, title, message, 1 if notify else 0),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def events(
        self,
        limit: int = 100,
        disk_id: str | None = None,
        since: float | None = None,
    ) -> list[dict[str, Any]]:
        sql = (
            "SELECT id,ts,disk_id,level,kind,title,message,notify,notified,notify_error,"
            "notify_attempts,notify_next FROM events WHERE 1=1"
        )
        args: list[Any] = []
        if disk_id:
            sql += " AND disk_id=?"
            args.append(disk_id)
        if since is not None:
            sql += " AND ts>=?"
            args.append(int(since))
        sql += " ORDER BY ts DESC, id DESC LIMIT ?"
        args.append(max(1, min(2000, int(limit))))
        with self.lock:
            rows = self.conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def pending_events(self, limit: int = 50) -> list[dict[str, Any]]:
        now = int(time.time())
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM events WHERE notify=1 AND notified=0 "
                "AND (notify_next=0 OR notify_next<=?) "
                "ORDER BY ts ASC LIMIT ?",
                (now, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_event(self, event_id: int, notified: bool, error: str = "") -> None:
        with self.lock:
            self.conn.execute(
                "UPDATE events SET notified=?, notify_error=?, "
                "notify_attempts=CASE WHEN ? THEN 0 ELSE notify_attempts END, "
                "notify_next=0 WHERE id=?",
                (1 if notified else 0, error[:500], 1 if notified else 0, event_id),
            )
            self.conn.commit()

    def mark_event_retry(
        self, event_id: int, error: str, attempts: int, next_ts: int
    ) -> None:
        with self.lock:
            self.conn.execute(
                "UPDATE events SET notified=0, notify_error=?, notify_attempts=?, "
                "notify_next=? WHERE id=?",
                (error[:500], int(attempts), int(next_ts), event_id),
            )
            self.conn.commit()

    def close(self) -> None:
        with self.lock:
            try:
                self.conn.commit()
                self.conn.close()
            except sqlite3.Error:
                pass
