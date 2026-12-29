"""Pydantic request / response models for the REST API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from pbd_toolkit.api.scan_options import API_ENGINES, DEFAULT_API_ENGINE
from pbd_toolkit.core.profiles import PROFILES
from pbd_toolkit.core.scan_options import OPTION_NAMES, ScanOptions, raw_dimensions

# ------------------------------------------------------------------
# Scan request / response
# ------------------------------------------------------------------


_VALID_ENGINES = frozenset(engine.value for engine in API_ENGINES)
# Single source of truth: whatever core.profiles ships is what the API accepts.
_VALID_PROFILES = frozenset(PROFILES)


class ScanRequest(BaseModel):
    """Request body for ``POST /api/v1/scans``."""

    path: str = Field(..., min_length=1, description="Root directory to scan")
    engines: list[str] = Field(
        default=[DEFAULT_API_ENGINE.value],
        description=f"Detection engines to use ({', '.join(sorted(_VALID_ENGINES))})",
    )
    profile: str | None = Field(
        ScanOptions.profile,
        description=(
            "Built-in scan profile applied before the explicit request values "
            f"({', '.join(sorted(_VALID_PROFILES))})"
        ),
    )
    image_privacy: bool = Field(
        ScanOptions.image_privacy,
        description="Scan image metadata, paths, codes and DICOM patient fields locally",
    )
    image_ocr: bool = Field(
        ScanOptions.image_ocr,
        description="Read visible image text locally with Tesseract (includes --image-privacy)",
    )
    image_faces: bool = Field(
        ScanOptions.image_faces,
        description="Locate frontal and profile faces locally with OpenCV (includes --image-privacy)",
    )
    image_raw_size: str | None = Field(
        ScanOptions.image_raw_size,
        description="WIDTHxHEIGHT of headerless 16-bit little-endian RGGB images. Enables local image scanning.",
    )
    deduplicate: bool = Field(
        ScanOptions.deduplicate, description="Remove duplicate findings"
    )
    incremental: bool = Field(
        ScanOptions.incremental,
        description="Skip files without findings in the last scan that have not changed",
    )
    text_chunk_size: int = Field(
        ScanOptions.text_chunk_size,
        ge=0,
        description="Text chunk size for NER (0 = disabled)",
    )
    min_confidence: float = Field(
        ScanOptions.min_confidence,
        ge=0.0,
        le=1.0,
        description="Minimum confidence threshold (0.0–1.0)",
    )
    context_chars: int = Field(
        ScanOptions.context_chars, ge=0, description="Context chars around findings"
    )

    @field_validator("image_raw_size")
    @classmethod
    def validate_raw_size(cls, size: str | None) -> str | None:
        if size is not None:
            raw_dimensions(size)
        return size

    @model_validator(mode="before")
    @classmethod
    def reject_cli_settings(cls, data: Any) -> Any:
        """Reject unsupported scan settings while ignoring unrelated client metadata."""
        if isinstance(data, dict):
            unsupported = (
                OPTION_NAMES | {"config", "path_opt"}
            ) - cls.model_fields.keys()
            if unsupported.intersection(data):
                raise ValueError("CLI-only scan options are not accepted by the API")
        return data

    def service_arguments(self) -> dict[str, Any]:
        """Pass only supplied fields so explicit False and zero beat profile values."""
        supplied = self.model_dump(exclude_unset=True)
        if "engines" in supplied:
            supplied["engines"] = self.validated_engines
        if "profile" in supplied:
            supplied["profile"] = self.validated_profile
        return supplied

    @property
    def validated_engines(self) -> list[str]:
        """Return engines after validating against known engine names."""
        unknown = [e for e in self.engines if e not in _VALID_ENGINES]
        if unknown:
            raise ValueError(
                f"Unknown engine(s): {unknown}. Valid: {sorted(_VALID_ENGINES)}"
            )
        return self.engines

    @property
    def validated_profile(self) -> str | None:
        """Return the profile name after validating it against known profiles."""
        if self.profile is None:
            return None
        name = self.profile.lower()
        if name not in _VALID_PROFILES:
            raise ValueError(
                f"Unknown profile: {self.profile!r}. Valid: {sorted(_VALID_PROFILES)}"
            )
        return name


class ScanResponse(BaseModel):
    """Response for scan creation."""

    session_id: str
    status: str = "running"
    message: str = "Scan started"


class ScanStatusResponse(BaseModel):
    """Response for scan status queries."""

    session_id: str
    status: str
    total_files: int = 0
    files_processed: int = 0
    total_matches: int = 0
    total_errors: int = 0
    duration_sec: float | None = None
    started_at: str | None = None
    finished_at: str | None = None
    # What was and was not read; null for scans stored by an older version.
    coverage: dict[str, Any] | None = None
    # Why the scan failed.
    error: str | None = None


# ------------------------------------------------------------------
# Pagination
# ------------------------------------------------------------------


class PaginatedResponse(BaseModel):
    """Base model for paginated responses."""

    total: int = 0
    limit: int = 50
    offset: int = 0


class SessionListResponse(PaginatedResponse):
    """Paginated list of scan sessions."""

    sessions: list[dict[str, Any]] = Field(default_factory=list)


class FindingsResponse(PaginatedResponse):
    """Paginated list of findings."""

    findings: list[dict[str, Any]] = Field(default_factory=list)


# ------------------------------------------------------------------
# Analytics
# ------------------------------------------------------------------


class TrendEntry(BaseModel):
    """Single entry in a trend response."""

    period: str
    total_findings: int
    sessions: int = 0


class TypeDistribution(BaseModel):
    """PII type distribution entry."""

    pii_type: str
    count: int
    avg_confidence: float | None = None


class SeverityEntry(BaseModel):
    """Severity breakdown entry."""

    severity: str | None
    count: int


class EnginePerformance(BaseModel):
    """Engine performance entry."""

    engine: str
    total_matches: int = 0
    processing_time: float | None = None
    total_errors: int = 0


class DashboardSummary(BaseModel):
    """Aggregated dashboard summary."""

    total_sessions: int = 0
    completed_sessions: int = 0
    targets: int = 0
    total_findings: int = 0
    unique_files_with_findings: int = 0
    recent_sessions: list[dict[str, Any]] = Field(default_factory=list)
    top_pii_types: list[dict[str, Any]] = Field(default_factory=list)
    severity_overview: dict[str, int] = Field(default_factory=dict)


# ------------------------------------------------------------------
# System
# ------------------------------------------------------------------


class HealthResponse(BaseModel):
    """Health check response."""

    status: str = "ok"
    version: str


class EngineInfo(BaseModel):
    """Information about an available engine."""

    name: str
    available: bool
    description: str = ""
