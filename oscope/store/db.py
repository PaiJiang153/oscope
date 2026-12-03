"""SQLite WAL 长连接、逐轮批量事务、统计信号持久化与分钟级归档。"""
import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from ..attributor.evidence import Alarm
from ..collector.system import Batch
from ..config import Settings


class Store:
    def __init__(self, path: Path, settings: Settings) -> None:
        self.path = path
        self.settings = settings
        self.session = uuid4().hex
        self.next_maintenance = 0.0
        self._lock = threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = self._open()
        with self.connect() as conn:
            conn.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA cache_size=-4000")
        return conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._conn is None:
                self._conn = self._open()
            with self._conn:
                yield self._conn

    def record(self, batch: Batch, alarms: list[Alarm],
               signals: list[dict[str, Any]] | None = None) -> None:
        sample = batch.system
        with self.connect() as conn:
            conn.execute("INSERT INTO sample VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (self.session, sample.ts, sample.wall, sample.cpu_pct, sample.mem_avail_kib,
                          sample.load1, sample.psi_cpu10, sample.psi_mem10, sample.psi_io10,
                          json.dumps(asdict(sample))))
            conn.executemany("INSERT INTO proc_sample VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             ((self.session, item.ts, sample.wall, item.raw.pid, item.raw.start_ticks,
                               item.raw.comm, item.cpu_pct, item.raw.rss_kib,
                               item.details.anon_kib if item.details else None,
                               item.details.fd.total if item.details and item.details.fd else None,
                               item.run_delay_pct, item.raw.state) for item in batch.processes))
            if alarms:
                conn.executemany("INSERT INTO alarm VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                 ((a.id, a.ts, a.pid, a.comm, a.type, a.severity, a.confidence, a.conclusion,
                                   json.dumps([asdict(e) for e in a.evidence], ensure_ascii=False),
                                   json.dumps(a.suggest, ensure_ascii=False),
                                   json.dumps(asdict(a), ensure_ascii=False)) for a in alarms))
            if signals:
                conn.executemany("INSERT INTO signal (session, ts, wall, algorithm, field, value) VALUES (?, ?, ?, ?, ?, ?)",
                                 ((self.session, sample.ts, s["wall"], s["algorithm"], s["field"], s["value"])
                                  for s in signals))
            if sample.ts >= self.next_maintenance:
                self._prune(conn, sample.ts, sample.wall)
        if sample.ts >= self.next_maintenance:
            self.next_maintenance = sample.ts + 60

    def _prune(self, conn: sqlite3.Connection, ts: float, wall: float) -> None:
        current_cutoff = int((ts - self.settings.process_history_s) // 60)
        ts_cutoff = current_cutoff * 60.0
        wall_cutoff = wall - self.settings.process_history_s
        # 当前会话直接按 (session, ts) 范围归档并删除，避免相关子查询扫描全表。
        conn.execute("""INSERT OR REPLACE INTO proc_minute
            SELECT session, CAST(ts / 60 AS INTEGER), MAX(wall), pid, start_ticks,
                   MAX(comm), COUNT(*), AVG(cpu_pct), MAX(rss_kib), MAX(rss_anon_kib),
                   MAX(fd_count), AVG(run_delay_pct)
            FROM proc_sample
            WHERE session = ? AND ts < ?
            GROUP BY session, CAST(ts / 60 AS INTEGER), pid, start_ticks""",
                     (self.session, ts_cutoff))
        conn.execute("DELETE FROM proc_sample WHERE session = ? AND ts < ?",
                     (self.session, ts_cutoff))
        # 旧会话用整组最后 wall 样本判定是否到期，避免墙钟与单调时钟的分钟边界错位。
        has_old = conn.execute("SELECT 1 FROM proc_sample WHERE session != ? LIMIT 1",
                               (self.session,)).fetchone()
        if has_old:
            conn.execute("""INSERT OR REPLACE INTO proc_minute
                SELECT session, CAST(ts / 60 AS INTEGER), MAX(wall), pid, start_ticks,
                       MAX(comm), COUNT(*), AVG(cpu_pct), MAX(rss_kib), MAX(rss_anon_kib),
                       MAX(fd_count), AVG(run_delay_pct)
                FROM proc_sample
                WHERE session != ?
                GROUP BY session, CAST(ts / 60 AS INTEGER), pid, start_ticks
                HAVING MAX(wall) < ?""",
                         (self.session, wall_cutoff))
            conn.execute("""DELETE FROM proc_sample
                WHERE session != ? AND EXISTS (
                    SELECT 1 FROM proc_minute
                    WHERE proc_minute.session = proc_sample.session
                      AND proc_minute.minute = CAST(proc_sample.ts / 60 AS INTEGER)
                      AND proc_minute.pid = proc_sample.pid
                      AND proc_minute.start_ticks = proc_sample.start_ticks
                )""", (self.session,))
        oldest = wall - self.settings.rollup_history_s
        conn.execute("DELETE FROM proc_minute WHERE wall < ?", (oldest,))
        conn.execute("DELETE FROM sample WHERE wall < ?", (oldest,))
        conn.execute("DELETE FROM signal WHERE wall < ?", (oldest,))
        conn.execute("DELETE FROM alarm WHERE ts < ?", (oldest,))
        conn.execute("DELETE FROM lab_run WHERE ended < ?", (oldest,))

    def overview(self, seconds: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("""SELECT data FROM sample WHERE session = ?
                AND ts >= (SELECT MAX(ts) FROM sample WHERE session = ?) - ? ORDER BY ts""",
                                (self.session, self.session, seconds))
            return [json.loads(data) for (data,) in rows]

    def signals(self, seconds: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("""SELECT ts, wall, algorithm, field, value FROM signal
                WHERE session = ? AND ts >= COALESCE((SELECT MAX(ts) FROM sample WHERE session = ?), 0) - ?
                ORDER BY ts""", (self.session, self.session, seconds))
            return [{"ts": ts, "wall": wall, "algorithm": alg, "field": field, "value": value}
                    for ts, wall, alg, field, value in rows]

    def alarms(self, limit: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT data FROM alarm ORDER BY ts DESC, id DESC LIMIT ?", (limit,))
            return [json.loads(data) for (data,) in rows]

    def alarm(self, alarm_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT data FROM alarm WHERE id = ?", (alarm_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def save_lab(self, lab: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO lab_run VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (lab["id"], lab["name"], lab["started"], lab.get("ended"), lab.get("cgroup"),
                          lab.get("exit_code"), lab.get("note"), json.dumps(lab, ensure_ascii=False)))

    def lab(self, lab_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT data FROM lab_run WHERE id = ?", (lab_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def labs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT data FROM lab_run ORDER BY started DESC LIMIT ?", (limit,))
            return [json.loads(data) for (data,) in rows]

    def recover_labs(self) -> None:
        with self.connect() as conn:
            rows = list(conn.execute("SELECT data FROM lab_run WHERE ended IS NULL"))
        if rows:
            from time import time

            for (data,) in rows:
                lab = json.loads(data)
                lab.update(status="interrupted", ended=time(), note="上次服务在实验完成前停止")
                self.save_lab(lab)
