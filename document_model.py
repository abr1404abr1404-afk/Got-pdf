"""Canonical, engine-neutral document model for Alfalqi PDF.

Geometry is stored in PDF points in an unrotated CropBox coordinate space:
origin at the top-left, x grows right, y grows down. Page rotation and
engine-specific transforms are metadata and must be converted at adapter edges.
This module contains no PDF parser and performs no PDF I/O.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import math
import re
from typing import Any, Mapping
from types import MappingProxyType
from uuid import UUID, uuid4


SCHEMA_VERSION = "1.0"
OBJECT_KINDS = {
    "text", "image", "path", "annotation", "form_field", "link",
    "widget", "group", "unknown",
}
def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("metadata numbers must be finite.")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError("metadata must contain only JSON-compatible values.")


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


ENGINE_NAMES = {
    "pdfjs", "pdf_lib", "pymupdf", "pdfium", "qpdf", "mupdf",
    "tesseract", "paddleocr", "easyocr", "surya", "paddleocr_vl",
    "alfalqi",
}


def _uuid(value: str, field_name: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"{field_name} must be a valid UUID.") from exc


def _finite_number(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number.")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite.")
    return number


@dataclass(frozen=True, slots=True)
class Rect:
    """Axis-aligned rectangle in canonical PDF-point coordinates."""
    x0: float
    y0: float
    x1: float
    y1: float

    def __post_init__(self) -> None:
        for name in ("x0", "y0", "x1", "y1"):
            object.__setattr__(self, name, _finite_number(getattr(self, name), name))
        if self.x1 < self.x0 or self.y1 < self.y0:
            raise ValueError("Rectangle maximum coordinates must not precede minimum coordinates.")

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def intersects(self, other: "Rect") -> bool:
        return not (
            self.x1 <= other.x0 or other.x1 <= self.x0
            or self.y1 <= other.y0 or other.y1 <= self.y0
        )

    def contains(self, other: "Rect", tolerance: float = 0.0) -> bool:
        tolerance = _finite_number(tolerance, "tolerance")
        if tolerance < 0:
            raise ValueError("tolerance cannot be negative.")
        return (
            self.x0 - tolerance <= other.x0
            and self.y0 - tolerance <= other.y0
            and self.x1 + tolerance >= other.x1
            and self.y1 + tolerance >= other.y1
        )

    def to_dict(self) -> dict[str, float]:
        return {"x0": self.x0, "y0": self.y0, "x1": self.x1, "y1": self.y1}


@dataclass(frozen=True, slots=True)
class EngineObjectRef:
    """Identity of an object in a particular parser/engine representation."""
    engine: str
    source_id: str
    fingerprint: str

    def __post_init__(self) -> None:
        if not isinstance(self.engine, str) or self.engine not in ENGINE_NAMES:
            raise ValueError("engine must be a registered string identifier.")
        if not isinstance(self.source_id, str) or not self.source_id or len(self.source_id) > 512:
            raise ValueError("source_id must be a string containing 1..512 characters.")
        if not isinstance(self.fingerprint, str) or not re.fullmatch(r"[a-f0-9]{16,128}", self.fingerprint):
            raise ValueError("fingerprint must be 16..128 lowercase hexadecimal characters.")


def stable_object_id(
    document_id: str,
    page_id: str,
    engine_ref: EngineObjectRef,
) -> str:
    """Return deterministic cross-session identity for one source object reference."""
    document_id = _uuid(document_id, "document_id")
    page_id = _uuid(page_id, "page_id")
    payload = "\0".join((
        document_id, page_id, engine_ref.engine,
        engine_ref.source_id, engine_ref.fingerprint,
    )).encode("utf-8")
    # UUID namespace-shaped deterministic identifier; collision-resistant SHA-256.
    digest = sha256(payload).hexdigest()[:32]
    return str(UUID(digest))


@dataclass(frozen=True, slots=True)
class DocumentObject:
    object_id: str
    page_id: str
    kind: str
    bounds: Rect
    source_refs: tuple[EngineObjectRef, ...] = ()
    text: str | None = None
    z_order: int = 0
    editable: bool = False
    confidence: float | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "object_id", _uuid(self.object_id, "object_id"))
        object.__setattr__(self, "page_id", _uuid(self.page_id, "page_id"))
        if not isinstance(self.kind, str) or self.kind not in OBJECT_KINDS:
            raise ValueError("kind must be a supported string object type.")
        if self.text is not None and not isinstance(self.text, str):
            raise ValueError("text must be a string or null.")
        if not isinstance(self.editable, bool):
            raise ValueError("editable must be a boolean.")
        if not isinstance(self.bounds, Rect):
            raise ValueError("bounds must be a Rect.")
        if not isinstance(self.z_order, int) or isinstance(self.z_order, bool):
            raise ValueError("z_order must be an integer.")
        if self.confidence is not None:
            confidence = _finite_number(self.confidence, "confidence")
            if not 0 <= confidence <= 1:
                raise ValueError("confidence must be between 0 and 1.")
            object.__setattr__(self, "confidence", confidence)
        try:
            source_refs = tuple(self.source_refs)
        except TypeError as exc:
            raise ValueError("source_refs must be an iterable of EngineObjectRef values.") from exc
        if any(not isinstance(ref, EngineObjectRef) for ref in source_refs):
            raise ValueError("source_refs must contain only EngineObjectRef values.")
        object.__setattr__(self, "source_refs", source_refs)
        if len(source_refs) != len(set(source_refs)):
            raise ValueError("source_refs cannot contain duplicates.")
        # Metadata is copied to prevent accidental mutation through caller aliases.
        object.__setattr__(self, "metadata", _freeze(self.metadata))


@dataclass(frozen=True, slots=True)
class DocumentPage:
    page_id: str
    index: int
    width: float
    height: float
    rotation: int = 0
    crop_box: Rect | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "page_id", _uuid(self.page_id, "page_id"))
        if not isinstance(self.index, int) or isinstance(self.index, bool) or self.index < 0:
            raise ValueError("Page index must be a non-negative integer.")
        width = _finite_number(self.width, "width")
        height = _finite_number(self.height, "height")
        if width <= 0 or height <= 0:
            raise ValueError("Page width and height must be positive.")
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "height", height)
        if not isinstance(self.rotation, int) or isinstance(self.rotation, bool) or self.rotation not in {0, 90, 180, 270}:
            raise ValueError("rotation must be an integer in 0, 90, 180, 270.")
        if self.crop_box is not None and not isinstance(self.crop_box, Rect):
            raise ValueError("crop_box must be a Rect or null.")
        if self.crop_box is not None and (
            self.crop_box.width <= 0 or self.crop_box.height <= 0
        ):
            raise ValueError("crop_box must have positive dimensions.")
        object.__setattr__(self, "metadata", _freeze(self.metadata))


@dataclass(frozen=True, slots=True)
class DocumentSnapshot:
    document_id: str
    revision: int
    pages: tuple[DocumentPage, ...]
    objects: tuple[DocumentObject, ...] = ()
    schema_version: str = SCHEMA_VERSION
    source_sha256: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "document_id", _uuid(self.document_id, "document_id"))
        if not isinstance(self.revision, int) or isinstance(self.revision, bool) or self.revision < 0:
            raise ValueError("revision must be a non-negative integer.")
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"Unsupported document schema version: {self.schema_version}")
        if not self.pages:
            raise ValueError("A document snapshot must contain at least one page.")
        try:
            pages = tuple(self.pages)
            objects = tuple(self.objects)
        except TypeError as exc:
            raise ValueError("pages and objects must be iterable collections.") from exc
        if not all(isinstance(page, DocumentPage) for page in pages):
            raise ValueError("pages must contain only DocumentPage values.")
        if not all(isinstance(item, DocumentObject) for item in objects):
            raise ValueError("objects must contain only DocumentObject values.")
        object.__setattr__(self, "pages", pages)
        object.__setattr__(self, "objects", objects)
        page_ids = [page.page_id for page in self.pages]
        if len(page_ids) != len(set(page_ids)):
            raise ValueError("Page identifiers must be unique.")
        if sorted(page.index for page in self.pages) != list(range(len(self.pages))):
            raise ValueError("Page indexes must be contiguous and zero-based.")
        page_id_set = set(page_ids)
        object_ids: set[str] = set()
        for item in self.objects:
            if item.page_id not in page_id_set:
                raise ValueError("Every object must refer to a page in this snapshot.")
            if item.object_id in object_ids:
                raise ValueError("Object identifiers must be unique within a snapshot.")
            object_ids.add(item.object_id)
        if self.source_sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}", self.source_sha256):
            raise ValueError("source_sha256 must be a 64-character lowercase SHA-256 digest.")
        object.__setattr__(self, "metadata", _freeze(self.metadata))

    def page(self, page_id: str) -> DocumentPage:
        page_id = _uuid(page_id, "page_id")
        for page in self.pages:
            if page.page_id == page_id:
                return page
        raise KeyError(page_id)

    def objects_on_page(self, page_id: str) -> tuple[DocumentObject, ...]:
        page_id = _uuid(page_id, "page_id")
        self.page(page_id)
        return tuple(item for item in self.objects if item.page_id == page_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "document_id": self.document_id,
            "revision": self.revision,
            "source_sha256": self.source_sha256,
            "pages": [
                {
                    "page_id": page.page_id, "index": page.index,
                    "width": page.width, "height": page.height,
                    "rotation": page.rotation,
                    "crop_box": page.crop_box.to_dict() if page.crop_box else None,
                    "metadata": _thaw(page.metadata),
                }
                for page in self.pages
            ],
            "objects": [
                {
                    "object_id": item.object_id, "page_id": item.page_id,
                    "kind": item.kind, "bounds": item.bounds.to_dict(),
                    "source_refs": [
                        {"engine": ref.engine, "source_id": ref.source_id, "fingerprint": ref.fingerprint}
                        for ref in item.source_refs
                    ],
                    "text": item.text, "z_order": item.z_order,
                    "editable": item.editable, "confidence": item.confidence,
                    "metadata": _thaw(item.metadata),
                }
                for item in self.objects
            ],
            "metadata": _thaw(self.metadata),
        }


def new_document_id() -> str:
    return str(uuid4())


def new_page_id() -> str:
    return str(uuid4())


__all__ = [
    "SCHEMA_VERSION", "Rect", "EngineObjectRef", "DocumentObject",
    "DocumentPage", "DocumentSnapshot", "stable_object_id",
    "new_document_id", "new_page_id",
]
