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


class IngestionConfig(BaseModel):
    eta_snapshot_interval_seconds: int = 30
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


class CommuteTransferSegment(BaseModel):
    enabled: bool = True
    buffer_seconds: float | None = Field(
        default=None, description="Planned transfer slack seconds (used for miss probability)."
    )
    walking_seconds: int | None = None
    platform_buffer_seconds: int | None = None
    headway_seconds: int | None = None


class CommuteLeg(BaseModel):
    id: str | None = None
    name: str | None = None
    bus: CommuteBusSegment
    transfer: CommuteTransferSegment | None = None
    weight: float | None = Field(default=None, ge=0, description="Optional weighting in plan aggregation.")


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
    plans: list[CommutePlan] = Field(default_factory=list)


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
