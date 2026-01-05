from __future__ import annotations

import logging
from datetime import datetime, timezone

from commute_reliability.analytics.eta_accuracy import compute_eta_accuracy_report
from commute_reliability.analytics.ranking import score_bus_eta_metrics
from commute_reliability.analytics.transfer_risk import compute_transfer_risk_report
from commute_reliability.config import CommuteLeg, CommutePlan, Settings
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


def _plan_legs(plan: CommutePlan) -> list[CommuteLeg]:
    if plan.legs:
        return plan.legs
    assert plan.bus is not None
    return [
        CommuteLeg(
            id="leg_1",
            name="Bus leg",
            mode="bus",
            bus=plan.bus,
            transfer=plan.transfer,
        )
    ]


def recommend_commute_plans(
    *,
    settings: Settings,
    store: SQLiteStore,
    start_utc: datetime,
    end_utc: datetime,
    city: str | None = None,
    top_n: int | None = None,
    horizon_seconds: int | None = None,
    plan_id: str | None = None,
    plans_override: list[CommutePlan] | None = None,
) -> dict:
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start_utc/end_utc must be timezone-aware")
    if start_utc >= end_utc:
        raise ValueError("start_utc must be < end_utc")

    city = city or settings.tdx.default_city
    cfg = settings.commute
    top_n = top_n if top_n is not None else cfg.top_n_default

    plans = plans_override if plans_override is not None else cfg.plans
    if plan_id:
        plans = [p for p in plans if p.id == plan_id]

    results = []
    for plan in plans:
        plan_city = plan.city or city
        legs = _plan_legs(plan)
        if not legs:
            continue

        leg_results = []
        transfer_reports = []
        total_evaluations = 0
        bus_scores: list[tuple[float, float]] = []

        for idx, leg in enumerate(legs, start=1):
            mode = (leg.mode or "bus").strip().lower()

            if mode == "bus":
                bus = leg.bus
                assert bus is not None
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
                total_evaluations += evaluations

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
                bus_score = float(bus_score_detail.get("score") or 0.0)
                weight = float(leg.weight) if leg.weight is not None else 1.0
                bus_scores.append((bus_score, weight))

                transfer_detail = None
                if leg.transfer and leg.transfer.enabled:
                    if not bus.stop_id:
                        transfer_detail = {
                            "enabled": True,
                            "error": f"Leg {idx}: transfer enabled but bus.stop_id is missing.",
                        }
                    else:
                        buffer_seconds = (
                            float(leg.transfer.buffer_seconds)
                            if leg.transfer.buffer_seconds is not None
                            else float(cfg.default_transfer_buffer_seconds)
                        )
                        headway = (
                            int(leg.transfer.headway_seconds)
                            if leg.transfer.headway_seconds is not None
                            else settings.transfer_risk.default_headway_seconds
                        )
                        walking = (
                            int(leg.transfer.walking_seconds)
                            if leg.transfer.walking_seconds is not None
                            else settings.transfer_risk.default_walking_seconds
                        )
                        platform = (
                            int(leg.transfer.platform_buffer_seconds)
                            if leg.transfer.platform_buffer_seconds is not None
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
                        transfer_reports.append(tr)

                leg_results.append(
                    {
                        "id": leg.id or f"leg_{idx}",
                        "name": leg.name or f"Leg {idx}",
                        "mode": "bus",
                        "bus": {
                            "route_id": bus.route_id,
                            "direction": bus.direction,
                            "stop_id": bus.stop_id,
                            "evaluations": evaluations,
                            "metrics": {
                                "mae_seconds": overall.get("mae_seconds"),
                                "bias_mean_seconds": overall.get("bias_mean_seconds"),
                                "abs_error_percentile": settings.ranking.bus.abs_error_percentile,
                                "abs_error_percentile_seconds": abs_percentile_seconds,
                            },
                            "score_detail": bus_score_detail,
                        },
                        "metro": None,
                        "transfer": transfer_detail,
                        "weight": weight,
                    }
                )
                continue

            if mode == "metro":
                metro = leg.metro
                assert metro is not None
                weight = float(leg.weight) if leg.weight is not None else 1.0

                transfer_detail = None
                if leg.transfer and leg.transfer.enabled:
                    headway = (
                        int(leg.transfer.headway_seconds)
                        if leg.transfer.headway_seconds is not None
                        else settings.transfer_risk.default_headway_seconds
                    )
                    expected_additional_wait = (float(headway) / 2.0) if headway > 0 else None
                    transfer_detail = {
                        "city": plan_city,
                        "mode": "metro_to_next",
                        "buffer_seconds": leg.transfer.buffer_seconds,
                        "headway_seconds": headway,
                        "samples": 0,
                        "miss_probability": 0.0,
                        "risk_score": 0.0,
                        "expected_additional_wait_seconds": expected_additional_wait,
                        "notes": [
                            "Baseline assumption: metro arrival uncertainty is not modeled; miss_probability=0.",
                        ],
                    }
                    transfer_reports.append(transfer_detail)

                leg_results.append(
                    {
                        "id": leg.id or f"leg_{idx}",
                        "name": leg.name or f"Leg {idx}",
                        "mode": "metro",
                        "bus": None,
                        "metro": metro.model_dump(),
                        "transfer": transfer_detail,
                        "weight": weight,
                    }
                )
                continue

            raise ValueError(f"Unsupported leg mode: {mode}")

        if bus_scores:
            sum_w = sum(w for _, w in bus_scores) or 1.0
            bus_score_agg = sum(score * w for score, w in bus_scores) / sum_w
        else:
            bus_score_agg = 0.0

        transfer_miss_probs = [
            float(tr.get("miss_probability"))
            for tr in transfer_reports
            if tr.get("miss_probability") is not None
        ]
        transfer_count = len(transfer_miss_probs)
        transfer_success_prob = 1.0
        for p in transfer_miss_probs:
            transfer_success_prob *= max(0.0, min(1.0, 1.0 - p))
        transfer_score = transfer_success_prob * 100.0 if transfer_count > 0 else None

        expected_additional_wait_total = 0.0
        for tr in transfer_reports:
            v = tr.get("expected_additional_wait_seconds")
            if v is None:
                continue
            expected_additional_wait_total += float(v)

        bw, tw = _normalize_weights(cfg.weights.bus_reliability, cfg.weights.transfer_reliability)
        if transfer_score is None:
            bw, tw = 1.0, 0.0

        overall_score = bus_score_agg * bw + (float(transfer_score or 0.0) * tw)
        overall_score -= float(cfg.transfer_penalty_points_per_transfer) * float(transfer_count)
        overall_score = max(0.0, overall_score)

        notes = []
        if total_evaluations == 0:
            notes.append("No ETA evaluations for this plan in the selected window.")
        for lr in leg_results:
            tr = lr.get("transfer")
            if isinstance(tr, dict) and tr.get("error"):
                notes.append(str(tr.get("error")))
            if isinstance(tr, dict) and tr.get("notes"):
                notes.extend([str(n) for n in (tr.get("notes") or [])])

        explanations = [
            f"Bus score uses MAE / abs error P{settings.ranking.bus.abs_error_percentile} / abs bias (per leg), with a sample-size factor.",
            f"Transfer success probability uses Π(1 - miss_probability) across transfers (buffer-based).",
            f"Final score weights: bus={bw:.2f}, transfer={tw:.2f}, transfers={transfer_count}.",
        ]
        if any((lr.get("mode") == "metro") for lr in leg_results):
            explanations.append(
                "Metro legs are baseline-modeled and are not scored from delay distributions yet."
            )
        if cfg.transfer_penalty_points_per_transfer:
            explanations.append(
                f"Penalty: {cfg.transfer_penalty_points_per_transfer} points per transfer."
            )

        results.append(
            {
                "plan": _plan_to_public(plan),
                "score": overall_score,
                "weights": {"bus": bw, "transfer": tw},
                "bus_score": bus_score_agg,
                "legs": leg_results,
                "transfer_score": transfer_score,
                "transfer_success_probability": transfer_success_prob if transfer_count > 0 else None,
                "transfer_count": transfer_count,
                "expected_additional_wait_seconds_total": expected_additional_wait_total if transfer_count > 0 else None,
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
        "plan_id_filter": plan_id,
    }
