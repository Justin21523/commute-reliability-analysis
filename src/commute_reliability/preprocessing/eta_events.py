from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any


@dataclass(frozen=True)
class EtaObservation:
    captured_at: datetime
    city: str
    route_uid: str
    route_name_zh: str | None
    direction: int
    stop_uid: str
    stop_name_zh: str | None
    plate_numb: str | None
    estimate_time_seconds: int | None
    stop_status: int | None


@dataclass(frozen=True)
class ArrivalEvent:
    arrived_at: datetime
    city: str
    route_uid: str
    direction: int
    stop_uid: str
    plate_numb: str | None
    route_name_zh: str | None
    stop_name_zh: str | None


@dataclass(frozen=True)
class EtaArrivalEvaluation:
    arrived_at: datetime
    prediction_at: datetime
    predicted_arrival_at: datetime
    error_seconds: float
    horizon_seconds: float
    city: str
    route_uid: str
    direction: int
    stop_uid: str
    stop_name_zh: str | None
    plate_numb: str | None
    route_name_zh: str | None


def observations_from_rows(rows: list[dict[str, Any]]) -> list[EtaObservation]:
    obs: list[EtaObservation] = []
    for r in rows:
        captured_at = datetime.fromisoformat(r["captured_at"])
        obs.append(
            EtaObservation(
                captured_at=captured_at,
                city=r["city"],
                route_uid=r["route_uid"],
                route_name_zh=r.get("route_name_zh"),
                direction=int(r.get("direction") or -1),
                stop_uid=r["stop_uid"],
                stop_name_zh=r.get("stop_name_zh"),
                plate_numb=r.get("plate_numb"),
                estimate_time_seconds=r.get("estimate_time_seconds"),
                stop_status=r.get("stop_status"),
            )
        )
    obs.sort(key=lambda o: o.captured_at)
    return obs


def infer_arrival_events(
    observations: list[EtaObservation],
    *,
    arrival_eta_threshold_seconds: int,
    valid_stop_statuses: list[int],
    min_seconds_between_arrivals: int,
) -> list[ArrivalEvent]:
    arrivals: list[ArrivalEvent] = []
    last_arrival_at_by_key: dict[tuple[int, str, str], datetime] = {}

    for o in observations:
        if o.estimate_time_seconds is None:
            continue
        if o.estimate_time_seconds > arrival_eta_threshold_seconds:
            continue
        if o.stop_status is not None and valid_stop_statuses and o.stop_status not in valid_stop_statuses:
            continue

        plate = o.plate_numb or "UNKNOWN"
        key = (o.direction, o.stop_uid, plate)
        last = last_arrival_at_by_key.get(key)
        if last is not None:
            if (o.captured_at - last).total_seconds() < min_seconds_between_arrivals:
                continue

        last_arrival_at_by_key[key] = o.captured_at
        arrivals.append(
            ArrivalEvent(
                arrived_at=o.captured_at,
                city=o.city,
                route_uid=o.route_uid,
                direction=o.direction,
                stop_uid=o.stop_uid,
                plate_numb=o.plate_numb,
                route_name_zh=o.route_name_zh,
                stop_name_zh=o.stop_name_zh,
            )
        )

    return arrivals


def build_evaluations(
    observations: list[EtaObservation],
    arrivals: list[ArrivalEvent],
    *,
    horizon_seconds: int,
    horizon_tolerance_seconds: int,
    max_prediction_age_seconds: int,
    valid_stop_statuses_for_prediction: list[int],
) -> list[EtaArrivalEvaluation]:
    """
    For each arrival event, pick an observation around a configured look-back horizon:
    - target_age = horizon_seconds (how long before arrival we evaluate the prediction)
    - tolerance defines an acceptable band around the target_age
    """
    by_key: dict[tuple[int, str, str], list[EtaObservation]] = {}
    for o in observations:
        plate = o.plate_numb or "UNKNOWN"
        by_key.setdefault((o.direction, o.stop_uid, plate), []).append(o)

    evaluations: list[EtaArrivalEvaluation] = []
    for a in arrivals:
        plate = a.plate_numb or "UNKNOWN"
        key = (a.direction, a.stop_uid, plate)
        seq = by_key.get(key, [])
        if not seq:
            continue

        # Candidate predictions must be before arrival and within max age.
        cutoff = a.arrived_at - timedelta(seconds=max_prediction_age_seconds)
        candidates = [
            o
            for o in seq
            if cutoff <= o.captured_at <= a.arrived_at
            and o.estimate_time_seconds is not None
            and (
                o.stop_status is None
                or not valid_stop_statuses_for_prediction
                or o.stop_status in valid_stop_statuses_for_prediction
            )
        ]
        if not candidates:
            continue

        target_age = horizon_seconds
        best: EtaObservation | None = None
        best_delta = None
        for o in candidates:
            age = (a.arrived_at - o.captured_at).total_seconds()
            delta = abs(age - target_age)
            if delta > horizon_tolerance_seconds:
                continue
            if best is None or (best_delta is not None and delta < best_delta):
                best = o
                best_delta = delta

        if best is None:
            continue

        predicted_arrival_at = best.captured_at + timedelta(seconds=int(best.estimate_time_seconds or 0))
        error_seconds = (predicted_arrival_at - a.arrived_at).total_seconds()
        horizon = (a.arrived_at - best.captured_at).total_seconds()

        evaluations.append(
            EtaArrivalEvaluation(
                arrived_at=a.arrived_at,
                prediction_at=best.captured_at,
                predicted_arrival_at=predicted_arrival_at,
                error_seconds=error_seconds,
                horizon_seconds=horizon,
                city=a.city,
                route_uid=a.route_uid,
                direction=a.direction,
                stop_uid=a.stop_uid,
                stop_name_zh=a.stop_name_zh,
                plate_numb=a.plate_numb,
                route_name_zh=a.route_name_zh,
            )
        )

    evaluations.sort(key=lambda e: e.arrived_at)
    return evaluations

