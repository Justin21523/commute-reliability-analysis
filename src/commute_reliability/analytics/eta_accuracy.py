from __future__ import annotations

import math
import statistics
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from commute_reliability.config import PeakWindow, Settings
from commute_reliability.preprocessing.eta_events import (
    build_evaluations,
    infer_arrival_events,
    observations_from_rows,
)
from commute_reliability.storage.sqlite import SQLiteStore
from commute_reliability.utils.time import parse_hhmm


def _percentile(sorted_values: list[float], p: int) -> float:
    if not sorted_values:
        raise ValueError("percentile() requires non-empty list")
    if p <= 0:
        return sorted_values[0]
    if p >= 100:
        return sorted_values[-1]
    n = len(sorted_values)
    k = (n - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_values[int(k)]
    d = k - f
    return sorted_values[f] * (1.0 - d) + sorted_values[c] * d


def _summary(errors_seconds: list[float], percentiles: list[int]) -> dict:
    if not errors_seconds:
        return {
            "count": 0,
            "bias_mean_seconds": None,
            "median_seconds": None,
            "mae_seconds": None,
            "rmse_seconds": None,
            "min_seconds": None,
            "max_seconds": None,
            "abs_percentiles_seconds": {},
        }

    abs_errors = sorted(abs(x) for x in errors_seconds)
    errs = errors_seconds

    bias = sum(errs) / len(errs)
    mae = sum(abs(x) for x in errs) / len(errs)
    rmse = math.sqrt(sum(x * x for x in errs) / len(errs))
    median = statistics.median(errs)

    abs_pct = {f"p{p}": _percentile(abs_errors, p) for p in percentiles}

    return {
        "count": len(errs),
        "bias_mean_seconds": bias,
        "median_seconds": median,
        "mae_seconds": mae,
        "rmse_seconds": rmse,
        "min_seconds": min(errs),
        "max_seconds": max(errs),
        "abs_percentiles_seconds": abs_pct,
    }


def _in_window(t: time, start: time, end: time) -> bool:
    # Supports windows that may wrap past midnight.
    if start <= end:
        return start <= t < end
    return t >= start or t < end


def _time_bucket(arrived_at_utc: datetime, *, tz: ZoneInfo, peak_windows: list[PeakWindow]) -> str:
    local = arrived_at_utc.astimezone(tz)
    t = local.time()
    for w in peak_windows:
        if _in_window(t, parse_hhmm(w.start), parse_hhmm(w.end)):
            return w.name
    return "OffPeak"


def compute_eta_accuracy_report(
    *,
    settings: Settings,
    store: SQLiteStore,
    route_uid: str,
    start_utc: datetime,
    end_utc: datetime,
    city: str | None = None,
    stop_uid: str | None = None,
    direction: int | None = None,
    horizon_seconds: int | None = None,
) -> dict:
    """
    Compute ETA accuracy metrics by inferring arrival events from ETA snapshots.

    Note: arrival events are a proxy, inferred from `EstimateTime <= arrival_detection_eta_seconds`.
    """
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start_utc/end_utc must be timezone-aware")
    if start_utc >= end_utc:
        raise ValueError("start_utc must be < end_utc")

    city = city or settings.tdx.default_city
    tz = ZoneInfo(settings.app.timezone)
    horizon_seconds = horizon_seconds if horizon_seconds is not None else settings.analytics.evaluation_horizon_seconds

    lookback_seconds = max(
        settings.analytics.final_prediction_max_age_seconds,
        horizon_seconds + settings.analytics.evaluation_horizon_tolerance_seconds,
        settings.analytics.arrival_lookback_minutes * 60,
    )
    query_start = start_utc - timedelta(seconds=lookback_seconds)

    rows = store.fetch_eta_observations(
        city=city,
        route_uid=route_uid,
        start_iso=query_start.astimezone(timezone.utc).isoformat(),
        end_iso=end_utc.astimezone(timezone.utc).isoformat(),
        stop_uid=stop_uid,
        direction=direction,
    )
    observations = observations_from_rows(rows)

    arrivals = infer_arrival_events(
        observations,
        arrival_eta_threshold_seconds=settings.analytics.arrival_detection_eta_seconds,
        valid_stop_statuses=settings.analytics.valid_stop_statuses_for_arrival,
        min_seconds_between_arrivals=settings.analytics.min_seconds_between_arrivals,
    )
    arrivals = [a for a in arrivals if start_utc <= a.arrived_at <= end_utc]

    evaluations = build_evaluations(
        observations,
        arrivals,
        horizon_seconds=horizon_seconds,
        horizon_tolerance_seconds=settings.analytics.evaluation_horizon_tolerance_seconds,
        max_prediction_age_seconds=settings.analytics.final_prediction_max_age_seconds,
        valid_stop_statuses_for_prediction=settings.analytics.valid_stop_statuses_for_prediction,
    )

    errors = [e.error_seconds for e in evaluations]
    overall = _summary(errors, settings.analytics.percentiles)

    by_stop: dict[str, list[float]] = {}
    stop_names: dict[str, str | None] = {}
    for e in evaluations:
        by_stop.setdefault(e.stop_uid, []).append(e.error_seconds)
        stop_names.setdefault(e.stop_uid, e.stop_name_zh)
    by_stop_metrics = [
        {"stop_uid": stop_uid, "stop_name_zh": stop_names.get(stop_uid), "metrics": _summary(errs, settings.analytics.percentiles)}
        for stop_uid, errs in sorted(by_stop.items(), key=lambda kv: (stop_names.get(kv[0]) or "", kv[0]))
    ]

    by_bucket: dict[str, list[float]] = {}
    for e in evaluations:
        b = _time_bucket(e.arrived_at, tz=tz, peak_windows=settings.analytics.peak_windows)
        by_bucket.setdefault(b, []).append(e.error_seconds)
    by_bucket_metrics = [
        {"bucket": bucket, "metrics": _summary(errs, settings.analytics.percentiles)}
        for bucket, errs in sorted(by_bucket.items(), key=lambda kv: kv[0])
    ]

    timeseries = [
        {
            "arrived_at": e.arrived_at.astimezone(timezone.utc).isoformat(),
            "stop_uid": e.stop_uid,
            "stop_name_zh": e.stop_name_zh,
            "error_seconds": e.error_seconds,
            "horizon_seconds": e.horizon_seconds,
        }
        for e in evaluations
    ]

    return {
        "city": city,
        "route_id": route_uid,
        "stop_uid": stop_uid,
        "direction": direction,
        "start": start_utc.astimezone(timezone.utc).isoformat(),
        "end": end_utc.astimezone(timezone.utc).isoformat(),
        "evaluation_horizon_seconds": horizon_seconds,
        "evaluation_horizon_tolerance_seconds": settings.analytics.evaluation_horizon_tolerance_seconds,
        "arrivals_inferred": len(arrivals),
        "evaluations": len(evaluations),
        "overall": overall,
        "by_stop": by_stop_metrics,
        "by_time_bucket": by_bucket_metrics,
        "timeseries": timeseries,
    }
