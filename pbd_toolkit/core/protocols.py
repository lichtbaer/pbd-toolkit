"""Structural typing protocols for duck-typed dependencies.

These protocols formalize the interfaces that were previously duck-typed
(``object | None``) in PiiMatchContainer, enabling IDE support and
compile-time type checking.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from pbd_toolkit.core.matches import PiiMatch
    from pbd_toolkit.core.statistics import EngineUsage


class CsvRowWriter(Protocol):
    """Both csv.writer and the toolkit's protected CSV handle accept rows."""

    def writerow(self, row: Iterable[Any], /) -> Any: ...


@runtime_checkable
class OutputWriterProtocol(Protocol):
    """Protocol for output writers injected into PiiMatchContainer."""

    @property
    def supports_streaming(self) -> bool: ...

    def write_match(self, match: PiiMatch) -> None: ...

    def finalize(self, metadata: dict | None = None) -> None: ...


@runtime_checkable
class AnalyticsStoreProtocol(Protocol):
    """Protocol for the analytics store that receives the result of a scan."""

    def complete_session(
        self,
        session_id: str,
        *,
        total_files: int = 0,
        files_processed: int = 0,
        total_errors: int = 0,
        duration_sec: float = 0.0,
        findings: Iterable[PiiMatch] = (),
        files_by_extension: Mapping[str, int] | None = None,
        engine_usage: Mapping[str, EngineUsage] | None = None,
        coverage: Mapping[str, Any] | None = None,
    ) -> None: ...

    def close(self) -> None: ...
