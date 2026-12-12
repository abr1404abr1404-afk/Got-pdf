"""Runtime contract and capability gate for genuine PDF text-editing adapters.

This module does not implement PDF editing and ships no vendor SDK. It lets
future adapters register only when they can prove the requested capabilities.
Overlays, annotations, raster replacement, and OCR layers are intentionally
not accepted as native text-editing capabilities.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class TextEditCapabilities:
    """Capabilities an adapter must explicitly declare and pass at runtime."""

    native_text_edit: bool = False
    paragraph_reflow: bool = False
    arabic_rtl: bool = False
    mixed_direction: bool = False
    preserves_font_metrics: bool = False
    preserves_unicode_text: bool = False
    validates_saved_output: bool = False

    def missing(self, required: set[str]) -> tuple[str, ...]:
        unknown = required.difference(self.__dataclass_fields__)
        if unknown:
            raise ValueError("Unknown text-edit capability: " + ", ".join(sorted(unknown)))
        return tuple(sorted(name for name in required if not getattr(self, name)))


@runtime_checkable
class PdfTextEditAdapter(Protocol):
    """Minimal adapter surface; concrete SDK integrations own their edit API."""

    engine_id: str
    capabilities: TextEditCapabilities

    def is_available(self) -> bool:
        """Return true only after SDK initialization and license/runtime checks."""

    def inspect(self, source: bytes, selection: dict[str, Any]) -> dict[str, Any]:
        """Inspect and fingerprint the selected existing PDF content."""

    def begin_edit(self, snapshot_revision: str) -> None:
        """Begin an edit transaction against an immutable source revision."""

    def update_text(
        self, object_id: str, text: str,
        style: dict[str, Any], layout: dict[str, Any],
    ) -> dict[str, Any]:
        """Replace text in the identified native PDF content object."""

    def commit(self) -> bytes:
        """Return a new PDF byte sequence; never overwrite the input."""

    def discard(self) -> None:
        """Discard an uncommitted edit transaction."""


@dataclass(frozen=True)
class AdapterDecision:
    selected_engine: str | None
    eligible_engines: tuple[str, ...]
    rejected: dict[str, tuple[str, ...]]


class PdfTextEditEngineManager:
    """Select only registered, initialized adapters that meet every gate."""

    def __init__(self) -> None:
        self._adapters: dict[str, PdfTextEditAdapter] = {}

    @property
    def registered_engine_ids(self) -> tuple[str, ...]:
        """Stable, read-only view of registered adapter identifiers."""
        return tuple(sorted(self._adapters))

    def register(self, adapter: PdfTextEditAdapter) -> None:
        engine_id = str(getattr(adapter, "engine_id", "")).strip()
        if not engine_id:
            raise ValueError("A non-empty engine_id is required.")
        if engine_id in self._adapters:
            raise ValueError(f"PDF text-edit adapter already registered: {engine_id}")
        capabilities = getattr(adapter, "capabilities", None)
        if not isinstance(capabilities, TextEditCapabilities):
            raise TypeError("Adapter capabilities must be TextEditCapabilities.")
        required_methods = (
            "is_available", "inspect", "begin_edit",
            "update_text", "commit", "discard",
        )
        missing_methods = [
            name for name in required_methods
            if not callable(getattr(adapter, name, None))
        ]
        if missing_methods:
            raise TypeError(
                "Adapter is missing required editing methods: "
                + ", ".join(missing_methods)
            )
        self._adapters[engine_id] = adapter

    def evaluate(
        self,
        *,
        required: set[str] | None = None,
        require_arabic_rtl: bool = True,
    ) -> AdapterDecision:
        required_capabilities = set(required or ())
        required_capabilities.add("native_text_edit")
        if require_arabic_rtl:
            required_capabilities.add("arabic_rtl")

        eligible: list[str] = []
        rejected: dict[str, tuple[str, ...]] = {}
        for engine_id, adapter in self._adapters.items():
            missing = list(adapter.capabilities.missing(required_capabilities))
            try:
                available = bool(adapter.is_available())
            except Exception:
                available = False
            if not available:
                missing.append("runtime_unavailable_or_license_not_ready")
            if missing:
                rejected[engine_id] = tuple(sorted(set(missing)))
            else:
                eligible.append(engine_id)

        # No implicit preference or fallback: callers must choose explicitly
        # when multiple eligible adapters exist.
        selected = eligible[0] if len(eligible) == 1 else None
        return AdapterDecision(selected, tuple(eligible), rejected)


__all__ = [
    "AdapterDecision",
    "PdfTextEditAdapter",
    "PdfTextEditEngineManager",
    "TextEditCapabilities",
]
