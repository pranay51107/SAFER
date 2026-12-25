"""Provisional SAFER configuration.

All thresholds in this module are initial experimental defaults.  They are not
validated against an established dataset and may be tuned in configuration
without changing algorithms.
"""

from pydantic import BaseModel, ConfigDict, Field, model_validator


class MADConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minimum_reference_count: int = Field(
        default=3,
        ge=1,
        description="Provisional MAD reference-count minimum.",
    )
    epsilon: float = Field(
        default=1e-9,
        gt=0.0,
        description="Provisional numerical floor for MAD scaling.",
    )
    anomaly_threshold: float = Field(
        default=3.5,
        gt=0.0,
        description="Provisional modified-z anomaly threshold.",
    )
    default_sensor_sigma: float = Field(
        default=0.0,
        ge=0.0,
        description="Provisional fallback sensor standard deviation.",
    )


class TrustConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minimum_validation_count: int = Field(
        default=10,
        ge=0,
        description="Provisional history size required for eligibility.",
    )
    eligible_trust_threshold: float = Field(
        default=0.70,
        ge=0.0,
        le=1.0,
        description="Provisional trust threshold for ELIGIBLE.",
    )
    ineligible_trust_threshold: float = Field(
        default=0.50,
        ge=0.0,
        le=1.0,
        description="Provisional trust threshold for INELIGIBLE.",
    )
    minimum_reference_clusters: int = Field(
        default=2,
        ge=2,
        description="Provisional cluster count required for CLUSTER_AGREEMENT.",
    )
    minimum_independent_validators: int = Field(
        default=2,
        ge=1,
        description="Distinct validator agents required before peer agreement changes trust.",
    )
    minimum_validator_modalities: int = Field(
        default=2,
        ge=1,
        description="Distinct sensor modalities required before peer agreement changes trust.",
    )
    ground_truth_enabled: bool = Field(
        default=False,
        description="Disabled by default; permit only in an explicitly labelled evaluation.",
    )
    ground_truth_evaluation_mode: str = Field(
        default="EVALUATION",
        min_length=1,
        description="Explicit label required when ground-truth processing is enabled.",
    )

    @model_validator(mode="after")
    def thresholds_are_ordered(self) -> "TrustConfig":
        if self.ineligible_trust_threshold > self.eligible_trust_threshold:
            raise ValueError(
                "ineligible_trust_threshold must not exceed eligible_trust_threshold"
            )
        return self


class ConflictConfig(BaseModel):
    """Provisional material-disagreement criteria for M1 conflict detection."""

    model_config = ConfigDict(extra="forbid")

    absolute_tolerance: float = Field(
        default=1e-9,
        ge=0.0,
        description="Provisional absolute difference below which observations are similar.",
    )
    relative_tolerance: float = Field(
        default=0.10,
        ge=0.0,
        description="Provisional relative difference used at larger observation magnitudes.",
    )


class LibraConfig(BaseModel):
    """Provisional LIBRA estimator and budget defaults."""

    model_config = ConfigDict(extra="forbid")

    minimum_independent_clusters: int = Field(
        default=2,
        ge=1,
        description="Provisional number of independent clusters required for CONFIDENT.",
    )
    maximum_cluster_share: float = Field(
        default=0.50,
        gt=0.0,
        le=1.0,
        description="Provisional maximum share of raw contribution per correlated cluster.",
    )


class SAFERConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mad: MADConfig = Field(default_factory=MADConfig)
    trust: TrustConfig = Field(default_factory=TrustConfig)
    conflict: ConflictConfig = Field(default_factory=ConflictConfig)
    libra: LibraConfig = Field(default_factory=LibraConfig)
