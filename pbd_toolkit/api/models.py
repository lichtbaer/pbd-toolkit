"""Pydantic request / response models for the REST API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from pbd_toolkit.core.profiles import PROFILES

# ------------------------------------------------------------------
# Scan request / response
# ------------------------------------------------------------------


_VALID_ENGINES = frozenset(
    {"regex", "gliner", "spacy", "pydantic-ai", "vector", "ollama", "openai"}
)
# Single source of truth: whatever core.profiles ships is what the API accepts.
_VALID_PROFILES = frozenset(PROFILES)


class ScanRequest(BaseModel):
    """Request body for ``POST /api/v1/scans``."""

    path: str = Field(..., min_length=1, description="Root directory to scan")
    engines: list[str] = Field(
        default=["regex"],
        description="Detection engines to use (regex, gliner, spacy, pydantic-ai, vector)",
    )
    profile: str | None = Field(
        None,
        description=(
            "Built-in scan profile applied before the explicit request values "
            f"({', '.join(sorted(_VALID_PROFILES))})"
        ),
    )
    deduplicate: bool = Field(False, description="Remove duplicate findings")
    incremental: bool = Field(
        False,
        description="Skip files without findings in the last scan that have not changed",
    )
    text_chunk_size: int = Field(
        0, ge=0, description="Text chunk size for NER (0 = disabled)"
    )
    min_confidence: float = Field(
        0.0, ge=0.0, le=1.0, description="Minimum confidence threshold (0.0–1.0)"
    )
    context_chars: int = Field(0, ge=0, description="Context chars around findings")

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
    version: str = "1.0.0"


class EngineInfo(BaseModel):
    """Information about an available engine."""

    name: str
    available: bool
    description: str = ""
