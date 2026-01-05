from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from commute_reliability.analytics.eta_accuracy import compute_eta_accuracy_report
from commute_reliability.config import Settings
from commute_reliability.storage.sqlite import SQLiteStore

logger = logging.getLogger(__name__)


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _score_lower_is_better(value: float | None, *, good: float, bad: float) -> float | None:
    if value is None:
        return None
    if bad == good:
        return 1.0 if value <= good else 0.0
    if bad < good:
        raise ValueError("Invalid thresholds: bad must be > good")
    return _clamp((bad - float(value)) / (bad - good))


def _normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    s = sum(max(0.0, float(v)) for v in weights.values())
    if s <= 0:
        return {k: 0.0 for k in weights}
    return {k: max(0.0, float(v)) / s for k, v in weights.items()}


def _bus_route_score_from_eta_metrics(
    *,
    settings: Settings,
    mae_seconds: float | None,
    abs_percentile_seconds: float | None,
    bias_mean_seconds: float | None,
    evaluations: int,
) -> dict:
    cfg = settings.ranking.bus
    thr = cfg.thresholds_seconds
    weights = _normalize_weights(
        {
            "mae": cfg.weights.mae,
            "abs_percentile": cfg.weights.abs_percentile,
            "bias_abs": cfg.weights.bias_abs,
        }
    )

    bias_abs = abs(float(bias_mean_seconds)) if bias_mean_seconds is not None else None

    components = []
    s_mae = _score_lower_is_better(mae_seconds, good=thr.mae_good, bad=thr.mae_bad)
    s_abs = _score_lower_is_better(
        abs_percentile_seconds, good=thr.abs_percentile_good, bad=thr.abs_percentile_bad
    )
    s_bias = _score_lower_is_better(bias_abs, good=thr.bias_abs_good, bad=thr.bias_abs_bad)

    for name, score, value, weight in [
        ("mae", s_mae, mae_seconds, weights["mae"]),
        ("abs_percentile", s_abs, abs_percentile_seconds, weights["abs_percentile"]),
        ("bias_abs", s_bias, bias_abs, weights["bias_abs"]),
    ]:
        if score is None:
            components.append(
                {
                    "name": name,
                    "weight": weight,
                    "score_0_1": None,
                    "value_seconds": value,
                    "weighted_score_0_1": None,
                }
            )
        else:
            components.append(
                {
                    "name": name,
                    "weight": weight,
                    "score_0_1": score,
                    "value_seconds": value,
                    "weighted_score_0_1": score * weight,
                }
            )

    base_score_0_1 = sum(c["weighted_score_0_1"] for c in components if c["weighted_score_0_1"] is not None)
    sample_size_factor = _clamp(evaluations / max(1, cfg.sample_size_full_score_at), 0.0, 1.0)
    score = base_score_0_1 * sample_size_factor * float(cfg.score_scale)

    notes: list[str] = []
    if evaluations < cfg.min_evaluations:
        notes.append(f"Low sample size ({evaluations}); configure ranking.bus.min_evaluations.")

    return {
        "score": score,
        "base_score": base_score_0_1 * float(cfg.score_scale),
        "sample_size_factor": sample_size_factor,
        "components": components,
        "notes": notes,
    }


def rank_bus_routes(
    *,
    settings: Settings,
    store: SQLiteStore,
    start_utc: datetime,
    end_utc: datetime,
    city: str | None = None,
    top_n: int | None = None,
    min_observations: int | None = None,
    horizon_seconds: int | None = None,
) -> dict:
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start_utc/end_utc must be timezone-aware")
    if start_utc >= end_utc:
        raise ValueError("start_utc must be < end_utc")

    city = city or settings.tdx.default_city
    cfg = settings.ranking.bus
    top_n = top_n if top_n is not None else cfg.top_n_default
    min_observations = min_observations if min_observations is not None else cfg.candidate_min_observations

    lookback_seconds = max(
        settings.analytics.final_prediction_max_age_seconds,
        settings.analytics.evaluation_horizon_seconds + settings.analytics.evaluation_horizon_tolerance_seconds,
        settings.analytics.arrival_lookback_minutes * 60,
    )
    query_start = start_utc - timedelta(seconds=lookback_seconds)

    candidates = store.list_routes_with_observations(
        city=city,
        start_iso=query_start.astimezone(timezone.utc).isoformat(),
        end_iso=end_utc.astimezone(timezone.utc).isoformat(),
        min_observations=min_observations,
    )
    logger.info("Ranking %s bus routes (city=%s)", len(candidates), city)

    ranked = []
    for c in candidates:
        route_uid = c["route_uid"]
        route_name_zh = c.get("route_name_zh")

        eta_report = compute_eta_accuracy_report(
            settings=settings,
            store=store,
            route_uid=route_uid,
            start_utc=start_utc,
            end_utc=end_utc,
            city=city,
            stop_uid=None,
            horizon_seconds=horizon_seconds,
        )
        overall = eta_report.get("overall") or {}
        evaluations = int(overall.get("count") or 0)

        abs_key = f"p{cfg.abs_error_percentile}"
        abs_percentile_seconds = None
        abs_map = overall.get("abs_percentiles_seconds") or {}
        if abs_key in abs_map:
            abs_percentile_seconds = abs_map.get(abs_key)
        else:
            abs_percentile_seconds = abs_map.get("p90") or abs_map.get("p95")

        score_detail = _bus_route_score_from_eta_metrics(
            settings=settings,
            mae_seconds=overall.get("mae_seconds"),
            abs_percentile_seconds=abs_percentile_seconds,
            bias_mean_seconds=overall.get("bias_mean_seconds"),
            evaluations=evaluations,
        )

        ranked.append(
            {
                "route_id": route_uid,
                "route_name_zh": route_name_zh,
                "observation_count": int(c.get("observation_count") or 0),
                "evaluations": evaluations,
                "metrics": {
                    "mae_seconds": overall.get("mae_seconds"),
                    "bias_mean_seconds": overall.get("bias_mean_seconds"),
                    "abs_error_percentile": cfg.abs_error_percentile,
                    "abs_error_percentile_seconds": abs_percentile_seconds,
                },
                **score_detail,
            }
        )

    ranked.sort(key=lambda r: (r["score"] is not None, r["score"]), reverse=True)
    return {
        "city": city,
        "start": start_utc.astimezone(timezone.utc).isoformat(),
        "end": end_utc.astimezone(timezone.utc).isoformat(),
        "top_n": top_n,
        "candidate_min_observations": min_observations,
        "routes": ranked[: max(0, int(top_n))],
    }

