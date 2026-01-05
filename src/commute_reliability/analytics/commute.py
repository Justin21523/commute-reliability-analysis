from __future__ import annotations

import logging
from datetime import datetime, timezone

from commute_reliability.analytics.eta_accuracy import compute_eta_accuracy_report
from commute_reliability.analytics.ranking import score_bus_eta_metrics
from commute_reliability.analytics.transfer_risk import compute_transfer_risk_report
from commute_reliability.config import CommutePlan, Settings
from commute_reliability.storage.sqlite import SQLiteStore

logger = logging.getLogger(__name__)


def _normalize_weights(bus_weight: float, transfer_weight: float) -> tuple[float, float]:
    bw = max(0.0, float(bus_weight))
    tw = max(0.0, float(transfer_weight))
    s = bw + tw
    if s <= 0.0:
        return 1.0, 0.0
    return bw / s, tw / s


def _extract_abs_percentile_seconds(
    *, overall: dict, desired_percentile: int, fallback_percentiles: list[int]
) -> float | None:
    abs_map = overall.get("abs_percentiles_seconds") or {}
    key = f"p{desired_percentile}"
    if key in abs_map:
        return abs_map.get(key)
    for p in fallback_percentiles:
        k = f"p{p}"
        if k in abs_map:
            return abs_map.get(k)
    return None


def _score_transfer_reliability(miss_probability: float | None) -> float | None:
    if miss_probability is None:
        return None
    return max(0.0, min(1.0, 1.0 - float(miss_probability))) * 100.0


def _plan_to_public(plan: CommutePlan) -> dict:
    return plan.model_dump()


def recommend_commute_plans(
    *,
    settings: Settings,
    store: SQLiteStore,
    start_utc: datetime,
    end_utc: datetime,
    city: str | None = None,
    top_n: int | None = None,
    horizon_seconds: int | None = None,
) -> dict:
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start_utc/end_utc must be timezone-aware")
    if start_utc >= end_utc:
        raise ValueError("start_utc must be < end_utc")

    city = city or settings.tdx.default_city
    cfg = settings.commute
    top_n = top_n if top_n is not None else cfg.top_n_default

    results = []
    for plan in cfg.plans:
        plan_city = plan.city or city
        bus = plan.bus
        bus_horizon = bus.horizon_seconds if bus.horizon_seconds is not None else horizon_seconds

        eta_report = compute_eta_accuracy_report(
            settings=settings,
            store=store,
            route_uid=bus.route_id,
            start_utc=start_utc,
            end_utc=end_utc,
            city=plan_city,
            stop_uid=bus.stop_id,
            direction=bus.direction,
            horizon_seconds=bus_horizon,
        )
        overall = eta_report.get("overall") or {}
        evaluations = int(overall.get("count") or 0)

        abs_percentile_seconds = _extract_abs_percentile_seconds(
            overall=overall,
            desired_percentile=settings.ranking.bus.abs_error_percentile,
            fallback_percentiles=[90, 95, 50],
        )

        bus_score_detail = score_bus_eta_metrics(
            settings=settings,
            mae_seconds=overall.get("mae_seconds"),
            abs_percentile_seconds=abs_percentile_seconds,
            bias_mean_seconds=overall.get("bias_mean_seconds"),
            evaluations=evaluations,
        )

        transfer_detail = None
        transfer_score = None
        if plan.transfer and plan.transfer.enabled:
            if not bus.stop_id:
                transfer_detail = {
                    "enabled": True,
                    "error": "Transfer enabled but bus.stop_id is missing.",
                }
            else:
                buffer_seconds = (
                    float(plan.transfer.buffer_seconds)
                    if plan.transfer.buffer_seconds is not None
                    else float(cfg.default_transfer_buffer_seconds)
                )
                headway = (
                    int(plan.transfer.headway_seconds)
                    if plan.transfer.headway_seconds is not None
                    else settings.transfer_risk.default_headway_seconds
                )
                walking = (
                    int(plan.transfer.walking_seconds)
                    if plan.transfer.walking_seconds is not None
                    else settings.transfer_risk.default_walking_seconds
                )
                platform = (
                    int(plan.transfer.platform_buffer_seconds)
                    if plan.transfer.platform_buffer_seconds is not None
                    else settings.transfer_risk.default_platform_buffer_seconds
                )

                tr = compute_transfer_risk_report(
                    settings=settings,
                    store=store,
                    route_uid=bus.route_id,
                    stop_uid=bus.stop_id,
                    direction=bus.direction,
                    start_utc=start_utc,
                    end_utc=end_utc,
                    city=plan_city,
                    buffer_seconds=buffer_seconds,
                    walking_seconds=walking,
                    platform_buffer_seconds=platform,
                    headway_seconds=headway,
                    horizon_seconds=bus_horizon,
                )
                transfer_detail = tr
                transfer_score = _score_transfer_reliability(tr.get("miss_probability"))

        bw, tw = _normalize_weights(cfg.weights.bus_reliability, cfg.weights.transfer_reliability)
        if transfer_score is None:
            bw, tw = 1.0, 0.0

        bus_score = float(bus_score_detail.get("score") or 0.0)
        overall_score = bus_score * bw + (float(transfer_score or 0.0) * tw)

        notes = []
        if evaluations == 0:
            notes.append("No ETA evaluations for this plan in the selected window.")
        if transfer_detail and isinstance(transfer_detail, dict) and transfer_detail.get("error"):
            notes.append(str(transfer_detail.get("error")))
        if transfer_detail and isinstance(transfer_detail, dict) and transfer_detail.get("notes"):
            notes.extend([str(n) for n in (transfer_detail.get("notes") or [])])

        explanations = [
            f"Bus score uses MAE / abs error P{settings.ranking.bus.abs_error_percentile} / abs bias, with a sample-size factor.",
        ]
        explanations.append(
            f"Bus evaluations={evaluations}, MAE={overall.get('mae_seconds')}, absP={abs_percentile_seconds}, bias={overall.get('bias_mean_seconds')}"
        )
        if transfer_score is not None and transfer_detail:
            explanations.append(
                f"Transfer score uses miss_probability={transfer_detail.get('miss_probability')} at buffer_seconds={transfer_detail.get('buffer_seconds')}."
            )
        explanations.append(f"Final score weights: bus={bw:.2f}, transfer={tw:.2f}.")

        results.append(
            {
                "plan": _plan_to_public(plan),
                "score": overall_score,
                "weights": {"bus": bw, "transfer": tw},
                "bus": {
                    "city": plan_city,
                    "route_id": bus.route_id,
                    "stop_id": bus.stop_id,
                    "direction": bus.direction,
                    "evaluations": evaluations,
                    "metrics": {
                        "mae_seconds": overall.get("mae_seconds"),
                        "bias_mean_seconds": overall.get("bias_mean_seconds"),
                        "abs_error_percentile": settings.ranking.bus.abs_error_percentile,
                        "abs_error_percentile_seconds": abs_percentile_seconds,
                    },
                    "score_detail": bus_score_detail,
                },
                "transfer": transfer_detail,
                "transfer_score": transfer_score,
                "notes": notes,
                "explanations": explanations,
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    results.sort(key=lambda r: (r["score"] is not None, r["score"]), reverse=True)
    return {
        "city": city,
        "start": start_utc.astimezone(timezone.utc).isoformat(),
        "end": end_utc.astimezone(timezone.utc).isoformat(),
        "top_n": top_n,
        "plans": results[: max(0, int(top_n))],
        "count": len(results),
    }

