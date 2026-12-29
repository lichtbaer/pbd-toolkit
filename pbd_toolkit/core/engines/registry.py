"""Registry for detection engines.

Registration lifecycle
-----------------------
Built-in and optional engines register themselves exactly once, at import time,
via ``pbd_toolkit/core/engines/__init__.py`` calling ``EngineRegistry.register(...)`` at
module scope. Application code (CLI, API, scanner workers) never registers
engines itself; it only reads the registry through ``get_engine``/``list_engines``.
Because registration happens before any worker thread exists, ``register()``
itself needs no lock.

Thread safety
-------------
``_engines`` is a plain class-level dict. Reads (``get_engine``, ``list_engines``,
``is_registered``) are safe to call concurrently from multiple scanner threads
because CPython's GIL makes individual dict reads atomic, and the table is not
mutated once import-time registration has finished. ``register()`` itself is
*not* thread-safe and must only be called during import or from a single-threaded
setup/test context — never concurrently with a running scan.

Isolation for tests and API/server use
---------------------------------------
Because ``_engines`` is shared, process-wide state, calling ``register()``
directly in a test leaks a fake engine into every test that runs afterwards in
the same process. Use ``EngineRegistry.isolated()`` to scope registrations to a
``with`` block; the previous table is restored on exit even if the block raises.
Use ``EngineRegistry.snapshot()`` to obtain an independent, read-only view of the
engines registered at a point in time (e.g. for a long-lived API/server process
that wants a stable engine set for a request, decoupled from whatever the global
registry looks like by the time the request is actually served).

Injecting a registry
--------------------
``EngineRegistry`` (the class itself) and ``EngineRegistrySnapshot`` expose the
same lookup surface, described by the ``EngineRegistryLike`` protocol.
``TextProcessor`` (and ``ScanRunner`` via ``ScanRequest``) accepts an optional
registry of that shape and falls back to the global class when none is given, so
CLI behaviour is unchanged while the API can pin a snapshot per service instance.

A snapshot only captures what has been registered *by the time it is taken*.
Registration happens as an import side effect of ``pbd_toolkit.core.engines`` (see
``pbd_toolkit/core/engines/__init__.py``), so a caller that snapshots before that import gets
an empty registry; import the package first.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Protocol

from pbd_toolkit.core.config import EngineConfig
from pbd_toolkit.core.engines.base import (
    DetectionEngine,
    EngineContext,
    engine_settings,
)
from pbd_toolkit.core.scan_options import EngineName


def _registry_key(name: str) -> str:
    """Resolve built-in aliases without changing third-party string keys."""
    return name.registry_name if isinstance(name, EngineName) else name


def _instantiate_engine(
    engines: dict[str, type[DetectionEngine]], name: str, config: EngineConfig
) -> DetectionEngine | None:
    """Look up *name* in *engines* and construct it, handling the failure modes.

    Shared by ``EngineRegistry.get_engine`` and ``EngineRegistrySnapshot.get_engine``
    so both operate on identical lookup/error-handling logic, differing only in
    which engine table they read from.
    """
    name = _registry_key(name)
    logger = getattr(config, "logger", None)
    verbose = bool(getattr(config, "verbose", False))

    if name not in engines:
        if logger:
            logger.warning(config._("Engine '{}' is not installed").format(name))
        return None

    try:
        engine = engines[name](config)
        if engine.is_available():
            return engine
        if logger:
            logger.warning(config._("Engine '{}' is not available").format(name))
        return None
    except Exception as e:
        if logger:
            logger.warning(
                config._("Failed to initialize engine '{}': {}: {}").format(
                    name, type(e).__name__, e
                ),
                exc_info=verbose,
            )
        return None


class EngineRegistryLike(Protocol):
    """Lookup surface shared by ``EngineRegistry`` and its snapshots.

    Both the ``EngineRegistry`` class object (whose classmethods bind to exactly
    these signatures) and an ``EngineRegistrySnapshot`` instance satisfy this
    protocol, so a component that accepts an ``EngineRegistryLike`` can be handed
    either — or a test double — with no special-casing at the call site.
    """

    def get_engine(self, name: str, config: EngineConfig) -> DetectionEngine | None:
        """Instantiate the engine registered as *name*, or return ``None``."""
        ...

    def list_engines(self) -> list[str]:
        """Return every engine name this registry knows about."""
        ...

    def is_registered(self, name: str) -> bool:
        """Return whether *name* is registered."""
        ...


class EngineRegistrySnapshot:
    """Independent, read-only view of the engines registered at snapshot time.

    Unlike ``EngineRegistry``, later calls to ``EngineRegistry.register()`` do not
    affect an already-taken snapshot. Obtain one via ``EngineRegistry.snapshot()``.
    """

    def __init__(self, engines: dict[str, type[DetectionEngine]]):
        self._engines = dict(engines)

    def get_engine(
        self, name: str, config: EngineConfig | EngineContext
    ) -> DetectionEngine | None:
        """Get an engine instance from this snapshot's engine table."""
        return _instantiate_engine(self._engines, name, engine_settings(config))

    def list_engines(self) -> list[str]:
        """List engine names captured in this snapshot."""
        return list(self._engines.keys())

    def is_registered(self, name: str) -> bool:
        """Check whether *name* was registered at snapshot time."""
        return _registry_key(name) in self._engines


class EngineRegistry:
    """Registry for detection engines.

    Similar to FileProcessorRegistry, this allows automatic discovery
    and instantiation of detection engines.
    """

    _engines: dict[str, type[DetectionEngine]] = {}

    @classmethod
    def register(cls, name: str, engine_class: type[DetectionEngine]) -> None:
        """Register an engine class.

        Args:
            name: Unique name identifier for the engine
            engine_class: Engine class implementing DetectionEngine protocol
        """
        cls._engines[_registry_key(name)] = engine_class

    @classmethod
    def get_engine(
        cls, name: str, config: EngineConfig | EngineContext
    ) -> DetectionEngine | None:
        """Get an engine instance.

        Args:
            name: Engine name
            config: Configuration object to pass to engine constructor

        Returns:
            Engine instance if found and available, None otherwise
        """
        return _instantiate_engine(cls._engines, name, engine_settings(config))

    @classmethod
    def list_engines(cls) -> list[str]:
        """List all registered engine names.

        Returns:
            List of registered engine names
        """
        return list(cls._engines.keys())

    @classmethod
    def is_registered(cls, name: str) -> bool:
        """Check if an engine is registered.

        Args:
            name: Engine name to check

        Returns:
            True if engine is registered, False otherwise
        """
        return _registry_key(name) in cls._engines

    @classmethod
    def snapshot(cls) -> EngineRegistrySnapshot:
        """Return an independent, read-only snapshot of the current registry.

        Returns:
            An ``EngineRegistrySnapshot`` unaffected by later ``register()`` calls.
        """
        return EngineRegistrySnapshot(cls._engines)

    @classmethod
    @contextmanager
    def isolated(cls) -> Iterator[type["EngineRegistry"]]:
        """Scope registry mutations to this ``with`` block.

        Saves the current registration table, lets the block register/overwrite
        entries via the normal ``EngineRegistry`` API, and restores the original
        table on exit — including when the block raises. Intended for tests that
        need a fake or modified engine without leaking it into tests that run
        afterwards in the same process.

        Yields:
            The ``EngineRegistry`` class itself, so callers can keep using the
            familiar ``EngineRegistry.register(...)`` / ``.get_engine(...)`` API
            inside the block.
        """
        previous = cls._engines
        cls._engines = dict(previous)
        try:
            yield cls
        finally:
            cls._engines = previous
