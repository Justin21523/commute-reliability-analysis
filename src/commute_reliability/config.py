from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator


class AppConfig(BaseModel):
    name: str = "CommuteReliability"
    timezone: str = "Asia/Taipei"


class LoggingConfig(BaseModel):
    level: str = "INFO"
    format: str = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
    file_path: str = "data/logs/app.log"


class TdxConfig(BaseModel):
    base_url: str = "https://tdx.transportdata.tw"
    auth_url: str = (
        "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
    )
    default_city: str = "Taipei"
    default_metro_operator: str = "TRTC"
    client_id_env: str = "TDX_CLIENT_ID"
    client_secret_env: str = "TDX_CLIENT_SECRET"
    request_timeout_seconds: float = 20.0
    max_retries: int = 3
    retry_backoff_seconds: float = 1.0
    odata_top: int = 5000


class StorageConfig(BaseModel):
    sqlite_path: str = "data/commute_reliability.sqlite3"


class CacheConfig(BaseModel):
    routes_ttl_seconds: int = 60 * 60 * 24
    route_stops_ttl_seconds: int = 60 * 60 * 24
    metro_stations_ttl_seconds: int = 60 * 60 * 24


class IngestionConfig(BaseModel):
    eta_snapshot_interval_seconds: int = 30
    eta_multi_cycle_interval_seconds: int = 60
    eta_multi_between_routes_seconds: int = 1
    retention_days: int = 14


class PeakWindow(BaseModel):
    name: str
    start: str = Field(description="Local time, HH:MM")
    end: str = Field(description="Local time, HH:MM")


class AnalyticsConfig(BaseModel):
    arrival_detection_eta_seconds: int = 30
    arrival_lookback_minutes: int = 30
    min_seconds_between_arrivals: int = 120
    final_prediction_max_age_seconds: int = 600
    evaluation_horizon_seconds: int = 300
    evaluation_horizon_tolerance_seconds: int = 60
    valid_stop_statuses_for_arrival: list[int] = Field(default_factory=lambda: [0])
    valid_stop_statuses_for_prediction: list[int] = Field(default_factory=lambda: [0])
    peak_windows: list[PeakWindow] = Field(default_factory=list)
    percentiles: list[int] = Field(default_factory=lambda: [50, 90, 95])


class TransferRiskConfig(BaseModel):
    default_walking_seconds: int = 300
    default_platform_buffer_seconds: int = 60
    default_headway_seconds: int = 240
    min_samples: int = 30
    risk_score_scale: int = 100
    buffer_targets_miss_probability: list[float] = Field(default_factory=lambda: [0.2, 0.1, 0.05])


class BusRankingWeights(BaseModel):
    mae: float = 0.45
    abs_percentile: float = 0.45
    bias_abs: float = 0.10


class BusRankingThresholdsSeconds(BaseModel):
    mae_good: float = 30.0
    mae_bad: float = 180.0
    abs_percentile_good: float = 60.0
    abs_percentile_bad: float = 300.0
    bias_abs_good: float = 15.0
    bias_abs_bad: float = 120.0


class BusRankingConfig(BaseModel):
    top_n_default: int = 20
    candidate_min_observations: int = 200
    min_evaluations: int = 30
    score_scale: int = 100
    abs_error_percentile: int = 90
    sample_size_full_score_at: int = 200
    weights: BusRankingWeights = Field(default_factory=BusRankingWeights)
    thresholds_seconds: BusRankingThresholdsSeconds = Field(default_factory=BusRankingThresholdsSeconds)


class RankingConfig(BaseModel):
    bus: BusRankingConfig = Field(default_factory=BusRankingConfig)


class CommuteWeights(BaseModel):
    bus_reliability: float = 0.6
    transfer_reliability: float = 0.4


class CommuteBusSegment(BaseModel):
    route_id: str = Field(description="TDX RouteUID")
    direction: int | None = Field(default=None, description="0/1 direction (optional)")
    stop_id: str | None = Field(default=None, description="TDX StopUID (optional)")
    horizon_seconds: int | None = Field(default=None, description="Optional override for ETA evaluation horizon")


class CommuteMetroSegment(BaseModel):
    operator: str = Field(description="Metro operator (e.g., TRTC).")
    from_station_id: str = Field(description="Metro StationID (boarding).")
    to_station_id: str = Field(description="Metro StationID (alighting).")
    from_station_name_zh: str | None = Field(default=None, description="Optional metro station name (Zh_tw).")
    to_station_name_zh: str | None = Field(default=None, description="Optional metro station name (Zh_tw).")
    distance_m: float | None = Field(default=None, ge=0, description="Optional straight-line distance (meters).")
    travel_seconds: int | None = Field(default=None, ge=0, description="Optional estimated in-vehicle travel seconds.")
    headway_seconds: int | None = Field(default=None, ge=0, description="Optional assumed headway seconds.")
    egress_distance_m: float | None = Field(default=None, ge=0, description="Optional walk distance after metro (meters).")
    egress_walking_seconds: int | None = Field(default=None, ge=0, description="Optional walk seconds after metro.")


class CommuteTransferSegment(BaseModel):
    enabled: bool = True
    buffer_seconds: float | None = Field(
        default=None, description="Planned transfer slack seconds (used for miss probability)."
    )
    walking_seconds: int | None = None
    platform_buffer_seconds: int | None = None
    headway_seconds: int | None = None
    to_mode: str | None = Field(default=None, description="Optional: next mode (e.g., metro).")
    to_operator: str | None = Field(default=None, description="Optional: next operator (e.g., TRTC).")
    to_station_id: str | None = Field(default=None, description="Optional: metro StationID.")
    to_station_name_zh: str | None = Field(default=None, description="Optional: metro station name (Zh_tw).")
    to_route_id: str | None = Field(default=None, description="Optional: next bus RouteUID.")
    to_direction: int | None = Field(default=None, description="Optional: next bus direction (0/1).")
    to_stop_id: str | None = Field(default=None, description="Optional: next stop StopUID.")
    walking_distance_m: float | None = Field(default=None, description="Optional: transfer walking distance (meters).")


class CommuteLeg(BaseModel):
    id: str | None = None
    name: str | None = None
    mode: str = Field(default="bus", description="Leg mode: bus|metro (baseline).")
    bus: CommuteBusSegment | None = None
    metro: CommuteMetroSegment | None = None
    transfer: CommuteTransferSegment | None = None
    weight: float | None = Field(default=None, ge=0, description="Optional weighting in plan aggregation.")

    @model_validator(mode="after")
    def _validate_mode(self):
        mode = (self.mode or "").strip().lower()
        if mode not in {"bus", "metro"}:
            raise ValueError("CommuteLeg.mode must be one of: bus, metro")
        if mode == "bus" and self.bus is None:
            raise ValueError("CommuteLeg.bus is required when mode=bus")
        if mode == "metro" and self.metro is None:
            raise ValueError("CommuteLeg.metro is required when mode=metro")
        if mode == "bus" and self.metro is not None:
            raise ValueError("CommuteLeg.metro must be null when mode=bus")
        if mode == "metro" and self.bus is not None:
            raise ValueError("CommuteLeg.bus must be null when mode=metro")
        return self


class CommutePlan(BaseModel):
    id: str
    name: str
    description: str | None = None
    city: str | None = None
    bus: CommuteBusSegment | None = Field(default=None, description="Legacy single-leg plan.")
    transfer: CommuteTransferSegment | None = Field(default=None, description="Legacy single-leg plan.")
    legs: list[CommuteLeg] = Field(default_factory=list, description="Multi-leg plan (preferred).")

    @model_validator(mode="after")
    def _validate_structure(self):
        if not self.legs and self.bus is None:
            raise ValueError("CommutePlan requires either `legs` or legacy `bus`.")
        return self


class CommuteConfig(BaseModel):
    top_n_default: int = 10
    default_transfer_buffer_seconds: float = 300.0
    transfer_penalty_points_per_transfer: float = 0.0
    weights: CommuteWeights = Field(default_factory=CommuteWeights)
    plans_path: str | None = Field(default=None, description="Optional YAML file path containing commute plans.")
    plans: list[CommutePlan] = Field(default_factory=list)


class CandidateBusDirectConfig(BaseModel):
    enabled: bool = True
    origin_radius_meters: float = 600.0
    destination_radius_meters: float = 600.0
    max_candidates: int = 80
    max_candidates_per_route: int = 1


class CandidateBusToMetroConfig(BaseModel):
    enabled: bool = True
    metro_operator: str | None = None
    origin_radius_meters: float = 600.0
    station_radius_meters: float = 400.0
    destination_station_radius_meters: float = 800.0
    max_destination_stations: int = 6
    metro_speed_m_per_s: float = 12.0
    egress_walking_speed_m_per_s: float = 1.2
    max_candidates: int = 120
    max_candidates_per_station: int = 12


class CandidateBusToBusConfig(BaseModel):
    enabled: bool = True
    origin_radius_meters: float = 600.0
    destination_radius_meters: float = 600.0
    transfer_radius_meters: float = 250.0
    max_candidates: int = 200
    max_candidates_per_pair: int = 2
    max_origin_stops_per_route: int = 2
    max_destination_stops_per_route: int = 3
    max_transfer_stops_per_route: int = 80
    assumed_downstream_headway_seconds: int = 600
    walking_speed_m_per_s: float = 1.2


class CandidateScoringConfig(BaseModel):
    sequence_penalty_per_stop: float = 2.0
    station_distance_penalty_per_meter: float = 0.001


class CandidateConfig(BaseModel):
    spatial_index_cell_size_deg: float = 0.01
    scoring: CandidateScoringConfig = Field(default_factory=CandidateScoringConfig)
    bus_direct: CandidateBusDirectConfig = Field(default_factory=CandidateBusDirectConfig)
    bus_to_metro: CandidateBusToMetroConfig = Field(default_factory=CandidateBusToMetroConfig)
    bus_to_bus: CandidateBusToBusConfig = Field(default_factory=CandidateBusToBusConfig)


class Settings(BaseModel):
    app: AppConfig = Field(default_factory=AppConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    tdx: TdxConfig = Field(default_factory=TdxConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    ingestion: IngestionConfig = Field(default_factory=IngestionConfig)
    analytics: AnalyticsConfig = Field(default_factory=AnalyticsConfig)
    transfer_risk: TransferRiskConfig = Field(default_factory=TransferRiskConfig)
    ranking: RankingConfig = Field(default_factory=RankingConfig)
    commute: CommuteConfig = Field(default_factory=CommuteConfig)
    candidates: CandidateConfig = Field(default_factory=CandidateConfig)


def load_settings(config_path: str | Path | None = None) -> Settings:
    path = Path(
        config_path
        or os.getenv("COMMUTE_REL_CONFIG")
        or Path("configs") / "default.yaml"
    )
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {path}")

    raw: dict[str, Any]
    with path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    commute = raw.get("commute") if isinstance(raw, dict) else None
    if isinstance(commute, dict):
        plans_path = commute.get("plans_path")
        if isinstance(plans_path, str) and plans_path.strip():
            p = Path(plans_path)
            if not p.is_absolute():
                if p.parent == Path("."):
                    p = (path.parent / p).resolve()
                else:
                    p = p.resolve()
                commute["plans_path"] = str(p)
            if p.exists():
                with p.open("r", encoding="utf-8") as pf:
                    overlay = yaml.safe_load(pf) or {}
                if isinstance(overlay, dict) and "commute" in overlay:
                    overlay_commute = overlay.get("commute") or {}
                    if isinstance(overlay_commute, dict) and "plans" in overlay_commute:
                        commute["plans"] = overlay_commute.get("plans") or []
                elif isinstance(overlay, dict) and "plans" in overlay:
                    commute["plans"] = overlay.get("plans") or []
                elif isinstance(overlay, list):
                    commute["plans"] = overlay

    return Settings.model_validate(raw)


def get_tdx_credentials(settings: Settings) -> tuple[str, str]:
    client_id = os.getenv(settings.tdx.client_id_env, "").strip()
    client_secret = os.getenv(settings.tdx.client_secret_env, "").strip()
    if not client_id or not client_secret:
        raise RuntimeError(
            "Missing TDX credentials. Set environment variables "
            f"{settings.tdx.client_id_env} and {settings.tdx.client_secret_env}."
        )
    return client_id, client_secret
