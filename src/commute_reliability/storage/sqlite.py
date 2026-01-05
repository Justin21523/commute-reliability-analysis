from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bus_routes (
  city TEXT NOT NULL,
  route_uid TEXT NOT NULL,
  route_id TEXT,
  route_name_zh TEXT,
  route_name_en TEXT,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  PRIMARY KEY (city, route_uid)
);

CREATE TABLE IF NOT EXISTS bus_route_stops (
  city TEXT NOT NULL,
  route_uid TEXT NOT NULL,
  direction INTEGER NOT NULL,
  stop_uid TEXT NOT NULL,
  stop_id TEXT,
  stop_name_zh TEXT,
  stop_name_en TEXT,
  stop_sequence INTEGER,
  latitude REAL,
  longitude REAL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  PRIMARY KEY (city, route_uid, direction, stop_uid)
);

CREATE TABLE IF NOT EXISTS bus_eta_observations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  captured_at TEXT NOT NULL,
  city TEXT NOT NULL,
  route_uid TEXT NOT NULL,
  route_id TEXT,
  route_name_zh TEXT,
  direction INTEGER,
  stop_uid TEXT NOT NULL,
  stop_id TEXT,
  stop_name_zh TEXT,
  plate_numb TEXT,
  estimate_time_seconds INTEGER,
  stop_status INTEGER,
  src_update_time TEXT,
  tdx_update_time TEXT,
  raw_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bus_eta_key_time
  ON bus_eta_observations (city, route_uid, direction, stop_uid, plate_numb, captured_at);

CREATE TABLE IF NOT EXISTS metro_stations (
  operator TEXT NOT NULL,
  station_uid TEXT NOT NULL,
  station_id TEXT,
  station_name_zh TEXT,
  station_name_en TEXT,
  latitude REAL,
  longitude REAL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  PRIMARY KEY (operator, station_uid)
);
"""


@dataclass(frozen=True)
class CacheStatus:
    is_fresh: bool
    updated_at: datetime | None


class SQLiteStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self.path,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _parse_iso(ts: str) -> datetime:
        return datetime.fromisoformat(ts)

    def cache_status(self, table: str, where_sql: str, params: tuple[Any, ...]) -> CacheStatus:
        sql = f"SELECT MAX(updated_at) AS updated_at FROM {table} WHERE {where_sql}"
        with self.connect() as conn:
            row = conn.execute(sql, params).fetchone()
        if not row or not row["updated_at"]:
            return CacheStatus(is_fresh=False, updated_at=None)
        return CacheStatus(is_fresh=True, updated_at=self._parse_iso(row["updated_at"]))

    def upsert_routes(self, city: str, routes: Iterable[dict[str, Any]]) -> None:
        now_iso = self._now_iso()
        rows = []
        for r in routes:
            rows.append(
                (
                    city,
                    r.get("RouteUID"),
                    r.get("RouteID"),
                    (r.get("RouteName") or {}).get("Zh_tw"),
                    (r.get("RouteName") or {}).get("En"),
                    now_iso,
                    json.dumps(r, ensure_ascii=False),
                )
            )
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO bus_routes (
                  city, route_uid, route_id, route_name_zh, route_name_en, updated_at, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(city, route_uid) DO UPDATE SET
                  route_id=excluded.route_id,
                  route_name_zh=excluded.route_name_zh,
                  route_name_en=excluded.route_name_en,
                  updated_at=excluded.updated_at,
                  raw_json=excluded.raw_json
                """,
                rows,
            )
            conn.commit()

    def list_routes(self, city: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT route_uid, route_id, route_name_zh, route_name_en, updated_at
                FROM bus_routes
                WHERE city = ?
                ORDER BY route_name_zh, route_id
                """,
                (city,),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_metro_stations(self, operator: str, stations: Iterable[dict[str, Any]]) -> None:
        now_iso = self._now_iso()
        rows = []
        for s in stations:
            pos = s.get("StationPosition") or {}
            name = s.get("StationName") or {}
            rows.append(
                (
                    operator,
                    s.get("StationUID"),
                    s.get("StationID"),
                    name.get("Zh_tw"),
                    name.get("En"),
                    pos.get("PositionLat"),
                    pos.get("PositionLon"),
                    now_iso,
                    json.dumps(s, ensure_ascii=False),
                )
            )

        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO metro_stations (
                  operator, station_uid, station_id, station_name_zh, station_name_en,
                  latitude, longitude, updated_at, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(operator, station_uid) DO UPDATE SET
                  station_id=excluded.station_id,
                  station_name_zh=excluded.station_name_zh,
                  station_name_en=excluded.station_name_en,
                  latitude=excluded.latitude,
                  longitude=excluded.longitude,
                  updated_at=excluded.updated_at,
                  raw_json=excluded.raw_json
                """,
                rows,
            )
            conn.commit()

    def list_metro_stations(self, operator: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT station_uid, station_id, station_name_zh, station_name_en, latitude, longitude, updated_at
                FROM metro_stations
                WHERE operator = ?
                ORDER BY station_id
                """,
                (operator,),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_all_route_stops(self, *, city: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                  route_uid,
                  direction,
                  stop_uid,
                  stop_name_zh,
                  stop_sequence,
                  latitude,
                  longitude
                FROM bus_route_stops
                WHERE city = ?
                """,
                (city,),
            ).fetchall()
        return [dict(r) for r in rows]

    def replace_route_stops(
        self,
        city: str,
        route_uid: str,
        direction: int,
        stops: Iterable[dict[str, Any]],
    ) -> None:
        now_iso = self._now_iso()
        rows = []
        for s in stops:
            stop = s.get("Stop") if isinstance(s, dict) and "Stop" in s else s
            if not isinstance(stop, dict):
                stop = {}
            stop_name = stop.get("StopName") or {}
            stop_pos = stop.get("StopPosition") or {}
            rows.append(
                (
                    city,
                    route_uid,
                    direction,
                    stop.get("StopUID"),
                    stop.get("StopID"),
                    stop_name.get("Zh_tw"),
                    stop_name.get("En"),
                    s.get("StopSequence") if isinstance(s, dict) else None,
                    stop_pos.get("PositionLat"),
                    stop_pos.get("PositionLon"),
                    now_iso,
                    json.dumps(s, ensure_ascii=False),
                )
            )

        with self.connect() as conn:
            conn.execute(
                "DELETE FROM bus_route_stops WHERE city=? AND route_uid=? AND direction=?",
                (city, route_uid, direction),
            )
            conn.executemany(
                """
                INSERT INTO bus_route_stops (
                  city, route_uid, direction, stop_uid, stop_id, stop_name_zh, stop_name_en,
                  stop_sequence, latitude, longitude, updated_at, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()

    def list_route_stops(self, city: str, route_uid: str, direction: int | None = None) -> list[dict[str, Any]]:
        if direction is None:
            sql = """
                SELECT direction, stop_uid, stop_id, stop_name_zh, stop_name_en, stop_sequence, latitude, longitude
                FROM bus_route_stops
                WHERE city = ? AND route_uid = ?
                ORDER BY direction, stop_sequence
            """
            params: tuple[Any, ...] = (city, route_uid)
        else:
            sql = """
                SELECT direction, stop_uid, stop_id, stop_name_zh, stop_name_en, stop_sequence, latitude, longitude
                FROM bus_route_stops
                WHERE city = ? AND route_uid = ? AND direction = ?
                ORDER BY stop_sequence
            """
            params = (city, route_uid, direction)

        with self.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def insert_eta_observations(self, observations: Iterable[dict[str, Any]]) -> int:
        rows = []
        for o in observations:
            rows.append(
                (
                    o["captured_at"],
                    o["city"],
                    o["route_uid"],
                    o.get("route_id"),
                    o.get("route_name_zh"),
                    o.get("direction"),
                    o["stop_uid"],
                    o.get("stop_id"),
                    o.get("stop_name_zh"),
                    o.get("plate_numb"),
                    o.get("estimate_time_seconds"),
                    o.get("stop_status"),
                    o.get("src_update_time"),
                    o.get("tdx_update_time"),
                    json.dumps(o.get("raw", {}), ensure_ascii=False),
                )
            )
        with self.connect() as conn:
            cur = conn.executemany(
                """
                INSERT INTO bus_eta_observations (
                  captured_at, city, route_uid, route_id, route_name_zh, direction, stop_uid, stop_id,
                  stop_name_zh, plate_numb, estimate_time_seconds, stop_status, src_update_time,
                  tdx_update_time, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
            return cur.rowcount

    def prune_eta_observations(self, older_than_iso: str) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "DELETE FROM bus_eta_observations WHERE captured_at < ?",
                (older_than_iso,),
            )
            conn.commit()
            return cur.rowcount

    def fetch_eta_observations(
        self,
        *,
        city: str,
        route_uid: str,
        start_iso: str,
        end_iso: str,
        stop_uid: str | None = None,
        direction: int | None = None,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT
              captured_at,
              city,
              route_uid,
              route_name_zh,
              direction,
              stop_uid,
              stop_name_zh,
              plate_numb,
              estimate_time_seconds,
              stop_status
            FROM bus_eta_observations
            WHERE city = ?
              AND route_uid = ?
              AND captured_at >= ?
              AND captured_at <= ?
        """
        params: list[Any] = [city, route_uid, start_iso, end_iso]
        if stop_uid:
            sql += " AND stop_uid = ?"
            params.append(stop_uid)
        if direction is not None:
            sql += " AND direction = ?"
            params.append(int(direction))
        sql += " ORDER BY captured_at ASC"

        with self.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    def list_routes_with_observations(
        self,
        *,
        city: str,
        start_iso: str,
        end_iso: str,
        min_observations: int = 0,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT
              o.route_uid AS route_uid,
              COALESCE(MAX(r.route_name_zh), MAX(o.route_name_zh)) AS route_name_zh,
              COUNT(*) AS observation_count
            FROM bus_eta_observations o
            LEFT JOIN bus_routes r
              ON r.city = o.city AND r.route_uid = o.route_uid
            WHERE o.city = ?
              AND o.captured_at >= ?
              AND o.captured_at <= ?
            GROUP BY o.route_uid
            HAVING COUNT(*) >= ?
            ORDER BY observation_count DESC
        """
        params: list[Any] = [city, start_iso, end_iso, int(min_observations)]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))

        with self.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]
