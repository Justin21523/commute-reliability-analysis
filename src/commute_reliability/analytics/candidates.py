from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, TypeVar

from commute_reliability.config import CommuteLeg, CommutePlan, Settings
from commute_reliability.storage.sqlite import SQLiteStore
from commute_reliability.utils.geo import haversine_meters


def _slug(text: str) -> str:
    t = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip())
    return t.strip("_").lower()[:60] or "plan"


def _as_float(x: Any) -> float | None:
    try:
        if x is None:
            return None
        return float(x)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class _StopRef:
    stop_uid: str
    stop_name_zh: str | None
    stop_sequence: int | None
    lat: float
    lon: float
    dist_m: float


@dataclass(frozen=True)
class _RouteStopRow:
    route_uid: str
    direction: int
    stop_uid: str
    stop_name_zh: str | None
    stop_sequence: int | None
    lat: float
    lon: float


@dataclass(frozen=True)
class _StopSpatialIndex:
    cell_size_deg: float
    cells: dict[tuple[int, int], list[_RouteStopRow]]


def _to_route_stop_row(r: dict[str, Any]) -> _RouteStopRow | None:
    lat = _as_float(r.get("latitude"))
    lon = _as_float(r.get("longitude"))
    if lat is None or lon is None:
        return None
    route_uid = str(r.get("route_uid") or "")
    stop_uid = str(r.get("stop_uid") or "")
    if not route_uid or not stop_uid:
        return None
    return _RouteStopRow(
        route_uid=route_uid,
        direction=int(r.get("direction") or 0),
        stop_uid=stop_uid,
        stop_name_zh=r.get("stop_name_zh"),
        stop_sequence=(int(r["stop_sequence"]) if r.get("stop_sequence") is not None else None),
        lat=lat,
        lon=lon,
    )


def _build_stop_index(rows: list[dict[str, Any]], *, cell_size_deg: float) -> _StopSpatialIndex:
    cells: dict[tuple[int, int], list[_RouteStopRow]] = {}
    for r in rows:
        row = _to_route_stop_row(r)
        if row is None:
            continue
        key = (int(row.lat / cell_size_deg), int(row.lon / cell_size_deg))
        cells.setdefault(key, []).append(row)
    return _StopSpatialIndex(cell_size_deg=cell_size_deg, cells=cells)


def _build_route_dir_map(rows: list[dict[str, Any]]) -> dict[tuple[str, int], list[_RouteStopRow]]:
    out: dict[tuple[str, int], list[_RouteStopRow]] = {}
    for r in rows:
        row = _to_route_stop_row(r)
        if row is None:
            continue
        out.setdefault((row.route_uid, row.direction), []).append(row)
    for k, lst in out.items():
        lst.sort(key=lambda s: (s.stop_sequence is None, s.stop_sequence or 0))
        out[k] = lst
    return out


T = TypeVar("T")


def _sample_evenly(items: list[T], max_items: int) -> list[T]:
    if max_items <= 0 or len(items) <= max_items:
        return items
    if max_items == 1:
        return [items[0]]
    step = (len(items) - 1) / float(max_items - 1)
    idxs = []
    for i in range(max_items):
        idxs.append(int(round(i * step)))
    # Preserve order while deduplicating due to rounding.
    seen = set()
    out: list[T] = []
    for idx in idxs:
        if idx in seen:
            continue
        seen.add(idx)
        out.append(items[min(len(items) - 1, max(0, idx))])
    return out


def _query_index(index: _StopSpatialIndex, *, target_lat: float, target_lon: float, radius_m: float) -> list[_RouteStopRow]:
    # Approx degree conversions.
    lat_deg = radius_m / 111_000.0
    lon_deg = radius_m / (111_000.0 * max(0.1, abs(math.cos(math.radians(target_lat)))))

    min_lat = target_lat - lat_deg
    max_lat = target_lat + lat_deg
    min_lon = target_lon - lon_deg
    max_lon = target_lon + lon_deg

    cs = index.cell_size_deg
    min_i = int(min_lat / cs)
    max_i = int(max_lat / cs)
    min_j = int(min_lon / cs)
    max_j = int(max_lon / cs)

    out: list[_RouteStopRow] = []
    for i in range(min_i, max_i + 1):
        for j in range(min_j, max_j + 1):
            out.extend(index.cells.get((i, j), []))
    return out


def _pick_nearby_stops(
    index: _StopSpatialIndex,
    *,
    target_lat: float,
    target_lon: float,
    radius_m: float,
) -> dict[tuple[str, int], list[_StopRef]]:
    by_route_dir: dict[tuple[str, int], list[_StopRef]] = {}
    for row in _query_index(index, target_lat=target_lat, target_lon=target_lon, radius_m=radius_m):
        d = haversine_meters(target_lat, target_lon, row.lat, row.lon)
        if d > radius_m:
            continue
        by_route_dir.setdefault((row.route_uid, row.direction), []).append(
            _StopRef(
                stop_uid=row.stop_uid,
                stop_name_zh=row.stop_name_zh,
                stop_sequence=row.stop_sequence,
                lat=row.lat,
                lon=row.lon,
                dist_m=d,
            )
        )

    for k, lst in by_route_dir.items():
        lst.sort(key=lambda s: (s.stop_sequence is None, s.stop_sequence or 0, s.dist_m))
        by_route_dir[k] = lst
    return by_route_dir


def generate_bus_direct_candidates(
    *,
    settings: Settings,
    store: SQLiteStore,
    city: str,
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    origin_radius_m: float,
    dest_radius_m: float,
    max_candidates: int,
    max_candidates_per_route: int,
    route_stop_rows: list[dict[str, Any]] | None = None,
    index: _StopSpatialIndex | None = None,
) -> list[dict[str, Any]]:
    rows = route_stop_rows if route_stop_rows is not None else store.list_all_route_stops(city=city)
    index = index or _build_stop_index(rows, cell_size_deg=settings.candidates.spatial_index_cell_size_deg)
    origin_by = _pick_nearby_stops(index, target_lat=origin_lat, target_lon=origin_lon, radius_m=origin_radius_m)
    dest_by = _pick_nearby_stops(index, target_lat=dest_lat, target_lon=dest_lon, radius_m=dest_radius_m)

    seq_penalty = float(settings.candidates.scoring.sequence_penalty_per_stop)
    scored: list[tuple[float, dict[str, Any]]] = []
    per_route_dir: dict[tuple[str, int], int] = {}
    used_ids: dict[str, int] = {}

    for key, origin_stops in origin_by.items():
        if key not in dest_by:
            continue
        dest_stops = dest_by[key]
        route_uid, direction = key

        best = None
        best_score: float | None = None
        for o in origin_stops:
            for d in dest_stops:
                if o.stop_sequence is None or d.stop_sequence is None:
                    continue
                if d.stop_sequence <= o.stop_sequence:
                    continue
                score = o.dist_m + d.dist_m + seq_penalty * (d.stop_sequence - o.stop_sequence)
                if best is None or (best_score is not None and score < best_score):
                    best = (o, d)
                    best_score = score

        if best is None or best_score is None:
            continue

        if per_route_dir.get(key, 0) >= max_candidates_per_route:
            continue
        per_route_dir[key] = per_route_dir.get(key, 0) + 1

        o, d = best
        base_id = _slug(f"auto_bus_direct_{route_uid}_d{direction}_{o.stop_uid}_{d.stop_uid}")
        used_ids[base_id] = used_ids.get(base_id, 0) + 1
        plan_id = base_id if used_ids[base_id] == 1 else f"{base_id}_{used_ids[base_id]}"
        name = f"Bus direct: {route_uid} (D{direction})"
        desc = (
            f"Origin stop {o.stop_name_zh or o.stop_uid} ({o.dist_m:.0f}m) → "
            f"Destination stop {d.stop_name_zh or d.stop_uid} ({d.dist_m:.0f}m)."
        )

        plan = CommutePlan(
            id=plan_id,
            name=name,
            description=desc,
            city=city,
            legs=[
                CommuteLeg(
                    id="leg_1",
                    name="Bus",
                    bus={
                        "route_id": route_uid,
                        "direction": direction,
                        "stop_id": d.stop_uid,
                    },
                    transfer=None,
                )
            ],
        ).model_dump()

        scored.append((best_score, plan))

    scored.sort(key=lambda x: x[0])
    return [p for _, p in scored[: max(0, int(max_candidates))]]


def generate_bus_to_metro_candidates(
    *,
    settings: Settings,
    store: SQLiteStore,
    city: str,
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    metro_operator: str,
    origin_radius_m: float,
    station_radius_m: float,
    destination_station_radius_m: float,
    max_destination_stations: int,
    metro_speed_m_per_s: float,
    egress_walking_speed_m_per_s: float,
    max_candidates: int,
    max_candidates_per_station: int,
    route_stop_rows: list[dict[str, Any]] | None = None,
    metro_station_rows: list[dict[str, Any]] | None = None,
    index: _StopSpatialIndex | None = None,
) -> list[dict[str, Any]]:
    rows = route_stop_rows if route_stop_rows is not None else store.list_all_route_stops(city=city)
    index = index or _build_stop_index(rows, cell_size_deg=settings.candidates.spatial_index_cell_size_deg)
    origin_by = _pick_nearby_stops(index, target_lat=origin_lat, target_lon=origin_lon, radius_m=origin_radius_m)

    stations = metro_station_rows if metro_station_rows is not None else store.list_metro_stations(metro_operator)
    candidates: list[tuple[float, dict[str, Any]]] = []
    per_station = {}
    used_ids: dict[str, int] = {}
    seq_penalty = float(settings.candidates.scoring.sequence_penalty_per_stop)
    station_penalty = float(settings.candidates.scoring.station_distance_penalty_per_meter)
    metro_speed = max(0.1, float(metro_speed_m_per_s))
    walking_speed = max(0.1, float(egress_walking_speed_m_per_s))

    dest_station_candidates: list[tuple[float, dict[str, Any]]] = []
    for st in stations:
        st_lat = _as_float(st.get("latitude"))
        st_lon = _as_float(st.get("longitude"))
        if st_lat is None or st_lon is None:
            continue
        d = haversine_meters(dest_lat, dest_lon, st_lat, st_lon)
        if destination_station_radius_m and d > destination_station_radius_m:
            continue
        dest_station_candidates.append((d, st))

    dest_station_candidates.sort(key=lambda x: x[0])
    if not dest_station_candidates:
        # Fallback: pick closest stations if none are within the configured radius.
        closest: list[tuple[float, dict[str, Any]]] = []
        for st in stations:
            st_lat = _as_float(st.get("latitude"))
            st_lon = _as_float(st.get("longitude"))
            if st_lat is None or st_lon is None:
                continue
            closest.append((haversine_meters(dest_lat, dest_lon, st_lat, st_lon), st))
        closest.sort(key=lambda x: x[0])
        dest_station_candidates = closest

    dest_stations = [
        st for _, st in dest_station_candidates[: max(1, int(max_destination_stations or 1))]
    ]

    for st in stations:
        st_lat = _as_float(st.get("latitude"))
        st_lon = _as_float(st.get("longitude"))
        if st_lat is None or st_lon is None:
            continue
        d_station = haversine_meters(origin_lat, origin_lon, st_lat, st_lon)
        # We do not require station to be near origin; bus can bring you to the station.
        # Candidate quality is driven by whether there exists a bus route from origin proximity to station proximity.

        station_uid = str(st.get("station_uid") or "")
        station_id = str(st.get("station_id") or station_uid)
        station_name_zh = st.get("station_name_zh")

        if per_station.get(station_uid, 0) >= max_candidates_per_station:
            continue

        # For each route-direction with an origin-near stop, find a stop near this station.
        station_near_by = _pick_nearby_stops(index, target_lat=st_lat, target_lon=st_lon, radius_m=station_radius_m)

        for key, origin_stops in origin_by.items():
            if key not in station_near_by:
                continue
            route_uid, direction = key
            station_stops = station_near_by[key]

            best = None
            best_score: float | None = None
            for o in origin_stops:
                for sref in station_stops:
                    if o.stop_sequence is None or sref.stop_sequence is None:
                        continue
                    if sref.stop_sequence <= o.stop_sequence:
                        continue
                    score = o.dist_m + sref.dist_m + seq_penalty * (sref.stop_sequence - o.stop_sequence)
                    if best is None or (best_score is not None and score < best_score):
                        best = (o, sref)
                        best_score = score

            if best is None or best_score is None:
                continue

            o, sref = best
            walk_entry_m = haversine_meters(sref.lat, sref.lon, st_lat, st_lon)
            walk_entry_s = int(math.ceil(walk_entry_m / walking_speed))

            for st2 in dest_stations:
                st2_lat = _as_float(st2.get("latitude"))
                st2_lon = _as_float(st2.get("longitude"))
                if st2_lat is None or st2_lon is None:
                    continue

                station2_uid = str(st2.get("station_uid") or "")
                station2_id = str(st2.get("station_id") or station2_uid)
                station2_name_zh = st2.get("station_name_zh")

                d_metro = haversine_meters(st_lat, st_lon, st2_lat, st2_lon)
                travel_seconds = int(math.ceil(d_metro / metro_speed))
                d_egress = haversine_meters(dest_lat, dest_lon, st2_lat, st2_lon)
                egress_seconds = int(math.ceil(d_egress / walking_speed))

                per_station[station_uid] = per_station.get(station_uid, 0) + 1
                if per_station[station_uid] > max_candidates_per_station:
                    break

                base_id = _slug(
                    f"auto_bus_to_metro_{route_uid}_d{direction}_{station_id}_to_{station2_id}_{sref.stop_uid}"
                )
                used_ids[base_id] = used_ids.get(base_id, 0) + 1
                plan_id = base_id if used_ids[base_id] == 1 else f"{base_id}_{used_ids[base_id]}"
                name = f"Bus → Metro: {route_uid} (D{direction}) to {station2_name_zh or station2_id}"
                desc = (
                    f"Bus to metro {station_name_zh or station_id}, ride metro to {station2_name_zh or station2_id}. "
                    f"Origin stop {o.stop_name_zh or o.stop_uid} ({o.dist_m:.0f}m) → "
                    f"Transfer stop {sref.stop_name_zh or sref.stop_uid} ({sref.dist_m:.0f}m from station). "
                    f"Egress walk {d_egress:.0f}m."
                )

                plan = CommutePlan(
                    id=plan_id,
                    name=name,
                    description=desc,
                    city=city,
                    legs=[
                        CommuteLeg(
                            id="leg_1",
                            name="Bus to metro",
                            bus={
                                "route_id": route_uid,
                                "direction": direction,
                                "stop_id": sref.stop_uid,
                            },
                            transfer={
                                "enabled": True,
                                "buffer_seconds": settings.commute.default_transfer_buffer_seconds,
                                "headway_seconds": settings.transfer_risk.default_headway_seconds,
                                "walking_seconds": walk_entry_s,
                                "platform_buffer_seconds": settings.transfer_risk.default_platform_buffer_seconds,
                                "to_mode": "metro",
                                "to_operator": metro_operator,
                                "to_station_id": station_id,
                                "to_station_name_zh": station_name_zh,
                                "walking_distance_m": walk_entry_m,
                            },
                        ),
                        CommuteLeg(
                            id="leg_2",
                            name="Metro",
                            mode="metro",
                            metro={
                                "operator": metro_operator,
                                "from_station_id": station_id,
                                "to_station_id": station2_id,
                                "from_station_name_zh": station_name_zh,
                                "to_station_name_zh": station2_name_zh,
                                "distance_m": d_metro,
                                "travel_seconds": travel_seconds,
                                "headway_seconds": settings.transfer_risk.default_headway_seconds,
                                "egress_distance_m": d_egress,
                                "egress_walking_seconds": egress_seconds,
                            },
                        ),
                    ],
                ).model_dump()

                total_penalty = station_penalty * (d_station + d_metro + d_egress)
                candidates.append((best_score + total_penalty, plan))

            if per_station.get(station_uid, 0) >= max_candidates_per_station:
                break

    candidates.sort(key=lambda x: x[0])
    return [p for _, p in candidates[: max(0, int(max_candidates))]]


def generate_bus_to_bus_candidates(
    *,
    settings: Settings,
    store: SQLiteStore,
    city: str,
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    origin_radius_m: float,
    dest_radius_m: float,
    transfer_radius_m: float,
    max_candidates: int,
    max_candidates_per_pair: int,
    max_origin_stops_per_route: int,
    max_destination_stops_per_route: int,
    max_transfer_stops_per_route: int,
    assumed_downstream_headway_seconds: int,
    walking_speed_m_per_s: float,
    route_stop_rows: list[dict[str, Any]] | None = None,
    index: _StopSpatialIndex | None = None,
) -> list[dict[str, Any]]:
    rows = route_stop_rows if route_stop_rows is not None else store.list_all_route_stops(city=city)
    index = index or _build_stop_index(rows, cell_size_deg=settings.candidates.spatial_index_cell_size_deg)
    route_dir_map = _build_route_dir_map(rows)

    origin_by = _pick_nearby_stops(index, target_lat=origin_lat, target_lon=origin_lon, radius_m=origin_radius_m)
    dest_by = _pick_nearby_stops(index, target_lat=dest_lat, target_lon=dest_lon, radius_m=dest_radius_m)

    origin_by = {
        k: sorted(v, key=lambda s: s.dist_m)[: max(0, int(max_origin_stops_per_route))]
        for k, v in origin_by.items()
    }
    dest_by = {
        k: sorted(v, key=lambda s: s.dist_m)[: max(0, int(max_destination_stops_per_route))]
        for k, v in dest_by.items()
    }

    seq_penalty = float(settings.candidates.scoring.sequence_penalty_per_stop)
    walking_speed = max(0.1, float(walking_speed_m_per_s))

    per_pair: dict[tuple[str, int, str, int], list[tuple[float, dict[str, Any]]]] = {}
    used_ids: dict[str, int] = {}

    for key1, origin_stops in origin_by.items():
        route1, dir1 = key1
        if key1 not in route_dir_map:
            continue
        route1_stops = [s for s in route_dir_map[key1] if s.stop_sequence is not None]
        if not route1_stops:
            continue

        for o in origin_stops:
            if o.stop_sequence is None:
                continue
            transfer_stops = [s for s in route1_stops if (s.stop_sequence or 0) > o.stop_sequence]
            transfer_stops = _sample_evenly(transfer_stops, int(max_transfer_stops_per_route))

            for s1 in transfer_stops:
                if s1.stop_sequence is None:
                    continue
                seq1_gap = s1.stop_sequence - o.stop_sequence

                nearby = _query_index(index, target_lat=s1.lat, target_lon=s1.lon, radius_m=transfer_radius_m)
                for s2 in nearby:
                    key2 = (s2.route_uid, s2.direction)
                    if key2 not in dest_by:
                        continue
                    if key2 == key1:
                        continue
                    if s2.stop_sequence is None:
                        continue

                    walk_m = haversine_meters(s1.lat, s1.lon, s2.lat, s2.lon)
                    if walk_m > transfer_radius_m:
                        continue

                    best_d = None
                    best_d_score: float | None = None
                    for d in dest_by[key2]:
                        if d.stop_sequence is None:
                            continue
                        if d.stop_sequence <= s2.stop_sequence:
                            continue
                        seq2_gap = d.stop_sequence - s2.stop_sequence
                        score_d = d.dist_m + seq_penalty * seq2_gap
                        if best_d is None or (best_d_score is not None and score_d < best_d_score):
                            best_d = d
                            best_d_score = score_d

                    if best_d is None:
                        continue

                    seq2_gap_final = (best_d.stop_sequence or 0) - (s2.stop_sequence or 0)
                    score = o.dist_m + best_d.dist_m + walk_m + seq_penalty * (seq1_gap + seq2_gap_final)

                    pair_key = (route1, dir1, s2.route_uid, s2.direction)
                    lst = per_pair.setdefault(pair_key, [])
                    if max_candidates_per_pair > 0 and len(lst) >= max_candidates_per_pair:
                        worst = max(lst, key=lambda x: x[0])
                        if score >= worst[0]:
                            continue

                    walking_seconds = int(math.ceil(walk_m / walking_speed))
                    base_id = _slug(
                        f"auto_bus_to_bus_{route1}_d{dir1}_{o.stop_uid}_{s1.stop_uid}_to_{s2.route_uid}_d{s2.direction}_{s2.stop_uid}_{best_d.stop_uid}"
                    )
                    used_ids[base_id] = used_ids.get(base_id, 0) + 1
                    plan_id = base_id if used_ids[base_id] == 1 else f"{base_id}_{used_ids[base_id]}"

                    name = f"Bus → Bus: {route1} (D{dir1}) → {s2.route_uid} (D{s2.direction})"
                    desc = (
                        f"Origin stop {o.stop_name_zh or o.stop_uid} ({o.dist_m:.0f}m) → "
                        f"Transfer at {s1.stop_name_zh or s1.stop_uid} → "
                        f"Board {s2.route_uid} near {s2.stop_name_zh or s2.stop_uid} "
                        f"({walk_m:.0f}m walk) → "
                        f"Destination stop {best_d.stop_name_zh or best_d.stop_uid} ({best_d.dist_m:.0f}m)."
                    )

                    plan = CommutePlan(
                        id=plan_id,
                        name=name,
                        description=desc,
                        city=city,
                        legs=[
                            CommuteLeg(
                                id="leg_1",
                                name="Bus 1",
                                bus={
                                    "route_id": route1,
                                    "direction": dir1,
                                    "stop_id": s1.stop_uid,
                                },
                                transfer={
                                    "enabled": True,
                                    "buffer_seconds": settings.commute.default_transfer_buffer_seconds,
                                    "headway_seconds": int(assumed_downstream_headway_seconds),
                                    "walking_seconds": walking_seconds,
                                    "platform_buffer_seconds": settings.transfer_risk.default_platform_buffer_seconds,
                                    "to_mode": "bus",
                                    "to_route_id": s2.route_uid,
                                    "to_direction": int(s2.direction),
                                    "to_stop_id": s2.stop_uid,
                                    "walking_distance_m": walk_m,
                                },
                            ),
                            CommuteLeg(
                                id="leg_2",
                                name="Bus 2",
                                bus={
                                    "route_id": s2.route_uid,
                                    "direction": int(s2.direction),
                                    "stop_id": best_d.stop_uid,
                                },
                                transfer=None,
                            ),
                        ],
                    ).model_dump()

                    lst.append((score, plan))
                    lst.sort(key=lambda x: x[0])
                    if max_candidates_per_pair > 0:
                        del lst[int(max_candidates_per_pair) :]

    flattened: list[tuple[float, dict[str, Any]]] = []
    for lst in per_pair.values():
        flattened.extend(lst)
    flattened.sort(key=lambda x: x[0])
    return [p for _, p in flattened[: max(0, int(max_candidates))]]


def generate_commute_candidates(
    *,
    settings: Settings,
    store: SQLiteStore,
    city: str,
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    metro_operator: str | None = None,
) -> dict[str, Any]:
    metro_operator = (
        metro_operator
        or settings.candidates.bus_to_metro.metro_operator
        or settings.tdx.default_metro_operator
    )

    route_stop_rows = store.list_all_route_stops(city=city)
    metro_station_rows = store.list_metro_stations(metro_operator)
    index = _build_stop_index(
        route_stop_rows, cell_size_deg=settings.candidates.spatial_index_cell_size_deg
    )

    bus_direct = []
    bus_to_metro = []
    bus_to_bus = []

    if settings.candidates.bus_direct.enabled:
        bus_direct = generate_bus_direct_candidates(
            settings=settings,
            store=store,
            city=city,
            origin_lat=origin_lat,
            origin_lon=origin_lon,
            dest_lat=dest_lat,
            dest_lon=dest_lon,
            origin_radius_m=settings.candidates.bus_direct.origin_radius_meters,
            dest_radius_m=settings.candidates.bus_direct.destination_radius_meters,
            max_candidates=settings.candidates.bus_direct.max_candidates,
            max_candidates_per_route=settings.candidates.bus_direct.max_candidates_per_route,
            route_stop_rows=route_stop_rows,
            index=index,
        )

    if settings.candidates.bus_to_metro.enabled:
        if not metro_station_rows:
            bus_to_metro = []
        else:
            bus_to_metro = generate_bus_to_metro_candidates(
                settings=settings,
                store=store,
                city=city,
                origin_lat=origin_lat,
                origin_lon=origin_lon,
                dest_lat=dest_lat,
                dest_lon=dest_lon,
                metro_operator=metro_operator,
                origin_radius_m=settings.candidates.bus_to_metro.origin_radius_meters,
                station_radius_m=settings.candidates.bus_to_metro.station_radius_meters,
                destination_station_radius_m=settings.candidates.bus_to_metro.destination_station_radius_meters,
                max_destination_stations=settings.candidates.bus_to_metro.max_destination_stations,
                metro_speed_m_per_s=settings.candidates.bus_to_metro.metro_speed_m_per_s,
                egress_walking_speed_m_per_s=settings.candidates.bus_to_metro.egress_walking_speed_m_per_s,
                max_candidates=settings.candidates.bus_to_metro.max_candidates,
                max_candidates_per_station=settings.candidates.bus_to_metro.max_candidates_per_station,
                route_stop_rows=route_stop_rows,
                metro_station_rows=metro_station_rows,
                index=index,
            )

    if settings.candidates.bus_to_bus.enabled:
        bus_to_bus = generate_bus_to_bus_candidates(
            settings=settings,
            store=store,
            city=city,
            origin_lat=origin_lat,
            origin_lon=origin_lon,
            dest_lat=dest_lat,
            dest_lon=dest_lon,
            origin_radius_m=settings.candidates.bus_to_bus.origin_radius_meters,
            dest_radius_m=settings.candidates.bus_to_bus.destination_radius_meters,
            transfer_radius_m=settings.candidates.bus_to_bus.transfer_radius_meters,
            max_candidates=settings.candidates.bus_to_bus.max_candidates,
            max_candidates_per_pair=settings.candidates.bus_to_bus.max_candidates_per_pair,
            max_origin_stops_per_route=settings.candidates.bus_to_bus.max_origin_stops_per_route,
            max_destination_stops_per_route=settings.candidates.bus_to_bus.max_destination_stops_per_route,
            max_transfer_stops_per_route=settings.candidates.bus_to_bus.max_transfer_stops_per_route,
            assumed_downstream_headway_seconds=settings.candidates.bus_to_bus.assumed_downstream_headway_seconds,
            walking_speed_m_per_s=settings.candidates.bus_to_bus.walking_speed_m_per_s,
            route_stop_rows=route_stop_rows,
            index=index,
        )

    return {
        "city": city,
        "origin": {"lat": origin_lat, "lon": origin_lon},
        "destination": {"lat": dest_lat, "lon": dest_lon},
        "metro_operator": metro_operator,
        "bus_direct": bus_direct,
        "bus_to_metro": bus_to_metro,
        "bus_to_bus": bus_to_bus,
        "data_status": {
            "bus_route_stops_rows": len(route_stop_rows),
            "metro_stations_rows": len(metro_station_rows),
        },
        "count": {
            "bus_direct": len(bus_direct),
            "bus_to_metro": len(bus_to_metro),
            "bus_to_bus": len(bus_to_bus),
        },
    }
