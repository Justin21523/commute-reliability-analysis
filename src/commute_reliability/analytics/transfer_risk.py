from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from commute_reliability.analytics.eta_accuracy import compute_eta_accuracy_report
from commute_reliability.config import Settings
from commute_reliability.storage.sqlite import SQLiteStore
from commute_reliability.utils.time import parse_iso_datetime


def _quantile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        raise ValueError("quantile() requires non-empty list")
    q = max(0.0, min(1.0, q))
    if q == 0.0:
        return sorted_values[0]
    if q == 1.0:
        return sorted_values[-1]
    n = len(sorted_values)
    k = (n - 1) * q
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_values[int(k)]
    d = k - f
    return sorted_values[f] * (1.0 - d) + sorted_values[c] * d


def _error_summary(errors_seconds: list[float]) -> dict:
    if not errors_seconds:
        return {"count": 0}
    sorted_err = sorted(errors_seconds)
    mean = sum(sorted_err) / len(sorted_err)
    std = statistics.pstdev(sorted_err) if len(sorted_err) >= 2 else 0.0
    return {
        "count": len(sorted_err),
        "mean_seconds": mean,
        "std_seconds": std,
        "p05_seconds": _quantile(sorted_err, 0.05),
        "p10_seconds": _quantile(sorted_err, 0.10),
        "p50_seconds": _quantile(sorted_err, 0.50),
        "p90_seconds": _quantile(sorted_err, 0.90),
        "p95_seconds": _quantile(sorted_err, 0.95),
    }


def compute_transfer_risk_report(
    *,
    settings: Settings,
    store: SQLiteStore,
    route_uid: str,
    stop_uid: str,
    direction: int | None = None,
    start_utc: datetime,
    end_utc: datetime,
    city: str | None = None,
    buffer_seconds: float | None = None,
    eta_seconds: int | None = None,
    departure: str | None = None,
    as_of: str | None = None,
    walking_seconds: int | None = None,
    platform_buffer_seconds: int | None = None,
    headway_seconds: int | None = None,
    horizon_seconds: int | None = None,
) -> dict:
    """
    Baseline bus->metro transfer risk (no ML).

    Definitions:
    - error_seconds = predicted_arrival_time - inferred_arrival_time
      (positive means ETA was late/over-estimated; negative means ETA was early/under-estimated)
    - buffer_seconds = (departure_time - (predicted_bus_arrival + walking + platform_buffer))
    - miss event: inferred_arrival_time + walking + platform_buffer > departure_time
      which is equivalent to error_seconds < -buffer_seconds
    """
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start_utc/end_utc must be timezone-aware")
    if start_utc >= end_utc:
        raise ValueError("start_utc must be < end_utc")

    city = city or settings.tdx.default_city
    tz = ZoneInfo(settings.app.timezone)

    computed_buffer_seconds = buffer_seconds
    computed_departure_utc: datetime | None = None
    computed_as_of_utc: datetime | None = None

    if computed_buffer_seconds is None:
        if eta_seconds is None or departure is None:
            raise ValueError("Provide either buffer_seconds, or (eta_seconds and departure).")

        computed_departure_utc = parse_iso_datetime(departure, default_tz=tz)
        computed_as_of_utc = (
            parse_iso_datetime(as_of, default_tz=tz) if as_of else datetime.now(timezone.utc)
        )
        walking = walking_seconds if walking_seconds is not None else settings.transfer_risk.default_walking_seconds
        platform = (
            platform_buffer_seconds
            if platform_buffer_seconds is not None
            else settings.transfer_risk.default_platform_buffer_seconds
        )
        predicted_bus_arrival = computed_as_of_utc + timedelta(seconds=int(eta_seconds))
        computed_buffer_seconds = (
            computed_departure_utc
            - (predicted_bus_arrival + timedelta(seconds=int(walking) + int(platform)))
        ).total_seconds()

    headway = headway_seconds if headway_seconds is not None else settings.transfer_risk.default_headway_seconds

    eta_report = compute_eta_accuracy_report(
        settings=settings,
        store=store,
        route_uid=route_uid,
        start_utc=start_utc,
        end_utc=end_utc,
        city=city,
        stop_uid=stop_uid,
        direction=direction,
        horizon_seconds=horizon_seconds,
    )
    errors = [float(p["error_seconds"]) for p in eta_report.get("timeseries", [])]
    n = len(errors)

    result: dict = {
        "city": city,
        "route_id": route_uid,
        "stop_id": stop_uid,
        "direction": direction,
        "start": eta_report.get("start"),
        "end": eta_report.get("end"),
        "evaluation_horizon_seconds": eta_report.get("evaluation_horizon_seconds"),
        "buffer_seconds": computed_buffer_seconds,
        "headway_seconds": headway,
        "samples": n,
        "error_seconds_summary": _error_summary(errors),
        "miss_probability": None,
        "risk_score": None,
        "expected_additional_wait_seconds": None,
        "recommended_buffer_seconds": [],
        "notes": [],
    }

    if computed_departure_utc is not None:
        result["departure"] = computed_departure_utc.astimezone(timezone.utc).isoformat()
    if computed_as_of_utc is not None:
        result["as_of"] = computed_as_of_utc.astimezone(timezone.utc).isoformat()
    if eta_seconds is not None:
        result["eta_seconds"] = eta_seconds

    if n == 0:
        result["notes"].append("No evaluations available in the selected time window.")
        return result

    if n < settings.transfer_risk.min_samples:
        result["notes"].append(
            f"Low sample size ({n}); results may be unstable. Configure transfer_risk.min_samples."
        )

    threshold = -float(computed_buffer_seconds)
    miss = sum(1 for e in errors if e < threshold)
    miss_prob = miss / n

    expected_additional_wait = miss_prob * (float(headway) / 2.0) if headway > 0 else None
    risk_score = miss_prob * float(settings.transfer_risk.risk_score_scale)

    result["miss_probability"] = miss_prob
    result["risk_score"] = risk_score
    result["expected_additional_wait_seconds"] = expected_additional_wait

    sorted_err = sorted(errors)
    recs = []
    for p in settings.transfer_risk.buffer_targets_miss_probability:
        try:
            q = _quantile(sorted_err, float(p))
        except ValueError:
            continue
        recs.append(
            {
                "target_miss_probability": float(p),
                "recommended_min_buffer_seconds": -q,
            }
        )
    result["recommended_buffer_seconds"] = recs

    result["notes"].append(
        "Miss probability is computed as P(error_seconds < -buffer_seconds) from historical evaluations."
    )
    return result
