"""Detection-quality evaluation harness.

Measures precision / recall / F1 of the detection engines against an annotated
ground-truth dataset, grouped by canonical entity type (see ``pbd_toolkit.core.entity_types``).

The harness is deliberately import-light at package level so that ``pbd_toolkit.eval.metrics`` and
``pbd_toolkit.eval.dataset`` can be unit-tested without importing optional ML engine dependencies.
"""
