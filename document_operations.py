"""Engine-neutral, transactional operations for Alfalqi-created PDF objects.

This module edits the canonical in-memory document model only. It does not
read or write PDF bytes and deliberately refuses imported/source-backed
objects. A future PDF writer must consume committed transactions separately,
write to a new buffer, and pass independent round-trip validation.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
import math
from typing import Any, Mapping
from uuid import UUID, uuid4

from document_model import DocumentObject, DocumentSnapshot, Rect


USER_OBJECT_ORIGIN = "alfalqi_user"
SUPPORTED_ACTIONS = {"add", "move", "resize", "rotate", "delete"}
MAX_TRANSACTION_OPERATIONS = 100
MAX_TRANSACTION_PAYLOAD_BYTES = 2 * 1024 * 1024
DEFAULT_HISTORY_LIMIT = 100
MAX_HISTORY_ENTRIES = 100
SUPPORTED_USER_OBJECT_KINDS = frozenset({"text", "image", "path", "annotation"})


class RevisionConflictError(ValueError):
    """Raised when a transaction was prepared against a stale document revision."""


class ReadOnlyObjectError(ValueError):
    """Raised when an operation targets an imported or otherwise read-only object."""


def _valid_uuid(value: str, field_name: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"{field_name} must be a valid UUID.") from exc


def _finite(value: float, field_name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be finite.")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field_name} must be finite.") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field_name} must be finite.")
    return number


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


def _object_to_dict(item: DocumentObject) -> dict[str, Any]:
    return {
        "object_id": item.object_id,
        "page_id": item.page_id,
        "kind": item.kind,
        "bounds": item.bounds.to_dict(),
        "source_refs": [
            {"engine": ref.engine, "source_id": ref.source_id, "fingerprint": ref.fingerprint}
            for ref in item.source_refs
        ],
        "text": item.text,
        "z_order": item.z_order,
        "editable": item.editable,
        "confidence": item.confidence,
        "metadata": _thaw(item.metadata),
    }


def _validate_payload_size(payload: Any) -> None:
    try:
        encoded = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("Operation payload must contain finite JSON-compatible values.") from exc
    if len(encoded) > MAX_TRANSACTION_PAYLOAD_BYTES:
        raise ValueError("Operation payload exceeds the 2 MB transaction limit.")


def _require_exact_keys(payload: Any, expected: set[str], name: str) -> dict[str, Any]:
    if not isinstance(payload, dict) or set(payload) != expected:
        raise ValueError(f"{name} must contain exactly: {', '.join(sorted(expected))}.")
    return payload


def _rect_from_dict(value: Any, name: str) -> Rect:
    row = _require_exact_keys(value, {"x0", "y0", "x1", "y1"}, name)
    for coordinate in row.values():
        if isinstance(coordinate, bool) or not isinstance(coordinate, (int, float)):
            raise ValueError(f"{name} coordinates must be finite numbers.")
    return Rect(**row)


def _user_object_from_dict(value: Any) -> DocumentObject:
    keys = {
        "object_id", "page_id", "kind", "bounds", "source_refs", "text",
        "z_order", "editable", "confidence", "metadata",
    }
    row = _require_exact_keys(value, keys, "Added object")
    if row["source_refs"] != []:
        raise ReadOnlyObjectError("Serialized add operations cannot contain imported engine references.")
    if row["editable"] is not True:
        raise ReadOnlyObjectError("Serialized add operations must describe a user-created editable object.")
    if not isinstance(row["metadata"], dict) or any(
        not isinstance(key, str) for key in row["metadata"]
    ):
        raise ValueError("Added object metadata must be a JSON object with string keys.")
    if row["text"] is not None and (
        not isinstance(row["text"], str) or len(row["text"]) > 100_000
    ):
        raise ValueError("Added object text exceeds the 100,000-character limit.")
    if not isinstance(row["z_order"], int) or isinstance(row["z_order"], bool):
        raise ValueError("Added object z_order must be an integer.")
    confidence = row["confidence"]
    if confidence is not None and (
        isinstance(confidence, bool) or not isinstance(confidence, (int, float))
    ):
        raise ValueError("Added object confidence must be a number or null.")
    item = DocumentObject(
        object_id=row["object_id"],
        page_id=row["page_id"],
        kind=row["kind"],
        bounds=_rect_from_dict(row["bounds"], "Added object bounds"),
        source_refs=(),
        text=row["text"],
        z_order=row["z_order"],
        editable=True,
        confidence=confidence,
        metadata=row["metadata"],
    )
    _require_user_object(item)
    return item

@dataclass(frozen=True, slots=True)
class DocumentOperation:
    """One typed mutation against a single logical object.

    Rotation is stored in object metadata under the alfalqi_transform key;
    bounds remain the unrotated canonical object frame so renderers can rotate
    around its center without losing the original layout frame.
    """

    action: str
    object_id: str
    operation_id: str = field(default_factory=lambda: str(uuid4()))
    object: DocumentObject | None = None
    bounds: Rect | None = None
    rotation_degrees: float | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "operation_id", _valid_uuid(self.operation_id, "operation_id"))
        object.__setattr__(self, "object_id", _valid_uuid(self.object_id, "object_id"))
        if not isinstance(self.action, str) or self.action not in SUPPORTED_ACTIONS:
            raise ValueError(f"Unsupported document operation: {self.action}")

        if self.action == "add":
            if not isinstance(self.object, DocumentObject) or self.object.object_id != self.object_id:
                raise ValueError("add requires an object whose object_id matches the operation.")
            if self.bounds is not None or self.rotation_degrees is not None:
                raise ValueError("add cannot include bounds or rotation payloads.")
        elif self.action in {"move", "resize"}:
            if not isinstance(self.bounds, Rect):
                raise ValueError(f"{self.action} requires target bounds.")
            if self.object is not None or self.rotation_degrees is not None:
                raise ValueError(f"{self.action} cannot include object or rotation payloads.")
        elif self.action == "rotate":
            if self.rotation_degrees is None:
                raise ValueError("rotate requires rotation_degrees.")
            angle = _finite(self.rotation_degrees, "rotation_degrees")
            object.__setattr__(self, "rotation_degrees", angle)
            if self.object is not None or self.bounds is not None:
                raise ValueError("rotate cannot include object or bounds payloads.")
        elif self.action == "delete":
            if self.object is not None or self.bounds is not None or self.rotation_degrees is not None:
                raise ValueError("delete cannot include object, bounds or rotation payloads.")

    @classmethod
    def add_object(cls, item: DocumentObject) -> "DocumentOperation":
        return cls(action="add", object_id=item.object_id, object=item)

    @classmethod
    def move_object(cls, object_id: str, bounds: Rect) -> "DocumentOperation":
        return cls(action="move", object_id=object_id, bounds=bounds)

    @classmethod
    def resize_object(cls, object_id: str, bounds: Rect) -> "DocumentOperation":
        return cls(action="resize", object_id=object_id, bounds=bounds)

    @classmethod
    def rotate_object(cls, object_id: str, rotation_degrees: float) -> "DocumentOperation":
        return cls(action="rotate", object_id=object_id, rotation_degrees=rotation_degrees)

    @classmethod
    def delete_object(cls, object_id: str) -> "DocumentOperation":
        return cls(action="delete", object_id=object_id)

    @classmethod
    def from_dict(cls, payload: Any) -> "DocumentOperation":
        _validate_payload_size(payload)
        row = _require_exact_keys(
            payload,
            {"operation_id", "action", "object_id", "object", "bounds", "rotation_degrees"},
            "Document operation",
        )
        action = row["action"]
        item = _user_object_from_dict(row["object"]) if action == "add" else None
        bounds = _rect_from_dict(row["bounds"], "Operation bounds") if row["bounds"] is not None else None
        return cls(
            action=action,
            object_id=row["object_id"],
            operation_id=row["operation_id"],
            object=item,
            bounds=bounds,
            rotation_degrees=row["rotation_degrees"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation_id": self.operation_id,
            "action": self.action,
            "object_id": self.object_id,
            "object": _object_to_dict(self.object) if self.object is not None else None,
            "bounds": self.bounds.to_dict() if self.bounds is not None else None,
            "rotation_degrees": self.rotation_degrees,
        }


@dataclass(frozen=True, slots=True)
class OperationTransaction:
    """Atomic group of operations prepared against one document revision."""

    document_id: str
    expected_revision: int
    operations: tuple[DocumentOperation, ...]
    transaction_id: str = field(default_factory=lambda: str(uuid4()))
    label: str = "Edit document objects"

    def __post_init__(self) -> None:
        object.__setattr__(self, "document_id", _valid_uuid(self.document_id, "document_id"))
        object.__setattr__(self, "transaction_id", _valid_uuid(self.transaction_id, "transaction_id"))
        if (
            not isinstance(self.expected_revision, int)
            or isinstance(self.expected_revision, bool)
            or self.expected_revision < 0
        ):
            raise ValueError("expected_revision must be a non-negative integer.")
        operations = tuple(self.operations)
        if not operations:
            raise ValueError("A transaction must contain at least one operation.")
        if len(operations) > MAX_TRANSACTION_OPERATIONS:
            raise ValueError(f"A transaction may contain at most {MAX_TRANSACTION_OPERATIONS} operations.")
        if any(not isinstance(item, DocumentOperation) for item in operations):
            raise ValueError("transactions may contain only DocumentOperation values.")
        operation_ids = [item.operation_id for item in operations]
        if len(operation_ids) != len(set(operation_ids)):
            raise ValueError("operation identifiers must be unique within a transaction.")
        object.__setattr__(self, "operations", operations)
        if not isinstance(self.label, str) or not self.label.strip() or len(self.label) > 160:
            raise ValueError("label must contain 1..160 characters.")

    @classmethod
    def from_dict(cls, payload: Any) -> "OperationTransaction":
        _validate_payload_size(payload)
        row = _require_exact_keys(
            payload,
            {"transaction_id", "document_id", "expected_revision", "label", "operations"},
            "Operation transaction",
        )
        operations = row["operations"]
        if not isinstance(operations, list) or not 1 <= len(operations) <= MAX_TRANSACTION_OPERATIONS:
            raise ValueError(
                f"Operation transaction must contain 1 to {MAX_TRANSACTION_OPERATIONS} operations."
            )
        return cls(
            document_id=row["document_id"],
            expected_revision=row["expected_revision"],
            transaction_id=row["transaction_id"],
            label=row["label"],
            operations=tuple(DocumentOperation.from_dict(item) for item in operations),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "transaction_id": self.transaction_id,
            "document_id": self.document_id,
            "expected_revision": self.expected_revision,
            "label": self.label,
            "operations": [item.to_dict() for item in self.operations],
        }


@dataclass(frozen=True, slots=True)
class _HistoryEntry:
    transaction: OperationTransaction
    before: DocumentSnapshot
    after: DocumentSnapshot


def _require_user_object(item: DocumentObject) -> None:
    """Keep source PDF objects read-only, even if a caller toggles editable."""
    if (
        item.editable is not True
        or item.source_refs
        or item.kind not in SUPPORTED_USER_OBJECT_KINDS
        or item.metadata.get("origin") != USER_OBJECT_ORIGIN
    ):
        raise ReadOnlyObjectError(
            "Only Alfalqi-created objects without source-engine references can be changed."
        )


def _object_rotation(item: DocumentObject) -> float:
    transform = item.metadata.get("alfalqi_transform", {})
    if not isinstance(transform, Mapping):
        raise ValueError("alfalqi_transform metadata must be an object.")
    return _finite(transform.get("rotation_degrees", 0.0), "rotation_degrees") % 360.0


def _validate_page_bounds(
    snapshot: DocumentSnapshot,
    item: DocumentObject,
    bounds: Rect,
    *,
    rotation_degrees: float | None = None,
) -> None:
    page = snapshot.page(item.page_id)
    page_rect = Rect(0.0, 0.0, page.width, page.height)
    if not isinstance(bounds, Rect):
        raise ValueError("Object bounds must be a Rect.")
    if bounds.width < 0.25 or bounds.height < 0.25:
        raise ValueError("Object bounds must be at least 0.25 PDF points in each dimension.")
    angle = _object_rotation(item) if rotation_degrees is None else _finite(
        rotation_degrees, "rotation_degrees"
    ) % 360.0
    radians = math.radians(angle)
    cosine, sine = abs(math.cos(radians)), abs(math.sin(radians))
    rotated_width = bounds.width * cosine + bounds.height * sine
    rotated_height = bounds.width * sine + bounds.height * cosine
    center_x = (bounds.x0 + bounds.x1) / 2.0
    center_y = (bounds.y0 + bounds.y1) / 2.0
    rotated_bounds = Rect(
        center_x - rotated_width / 2.0,
        center_y - rotated_height / 2.0,
        center_x + rotated_width / 2.0,
        center_y + rotated_height / 2.0,
    )
    if not page_rect.contains(rotated_bounds, tolerance=1e-5):
        raise ValueError("Object bounds, including rotation, must remain inside the page.")


def _apply_one(
    snapshot: DocumentSnapshot,
    objects: list[DocumentObject],
    operation: DocumentOperation,
) -> None:
    positions = [index for index, item in enumerate(objects) if item.object_id == operation.object_id]
    index = positions[0] if positions else None

    if operation.action == "add":
        item = operation.object
        if item is None:  # Defensive: also enforced by DocumentOperation.
            raise ValueError("add operation is missing its object.")
        if index is not None:
            raise ValueError("Cannot add an object whose identifier already exists.")
        _require_user_object(item)
        _validate_page_bounds(snapshot, item, item.bounds)
        # Snapshot validation is repeated at transaction commit; the local list
        # allows a later operation in the same transaction to target this item.
        objects.append(item)
        return

    if index is None:
        raise KeyError(f"Document object not found: {operation.object_id}")

    item = objects[index]
    _require_user_object(item)

    if operation.action == "delete":
        del objects[index]
    elif operation.action in {"move", "resize"}:
        new_bounds = operation.bounds
        if new_bounds is None:  # Defensive: validated by DocumentOperation.
            raise ValueError(f"{operation.action} operation is missing bounds.")
        _validate_page_bounds(snapshot, item, new_bounds)
        if operation.action == "move" and (
            not math.isclose(new_bounds.width, item.bounds.width, rel_tol=0.0, abs_tol=1e-6)
            or not math.isclose(new_bounds.height, item.bounds.height, rel_tol=0.0, abs_tol=1e-6)
        ):
            raise ValueError("move must preserve object width and height; use resize to change its size.")
        objects[index] = replace(item, bounds=new_bounds)
    elif operation.action == "rotate":
        angle = operation.rotation_degrees
        if angle is None:  # Defensive: validated by DocumentOperation.
            raise ValueError("rotate operation is missing rotation_degrees.")
        normalized = ((angle + 180.0) % 360.0) - 180.0
        _validate_page_bounds(snapshot, item, item.bounds, rotation_degrees=normalized)
        metadata = dict(item.metadata)
        existing_transform = metadata.get("alfalqi_transform", {})
        if not isinstance(existing_transform, Mapping):
            raise ValueError("alfalqi_transform metadata must be an object.")
        transform = dict(existing_transform)
        transform["rotation_degrees"] = normalized
        metadata["alfalqi_transform"] = transform
        objects[index] = replace(item, metadata=metadata)


class DocumentOperationHistory:
    """Atomic, bounded undo/redo journal for the canonical in-memory model.

    Each committed transaction increments the snapshot revision exactly once.
    Undo and redo also create new revisions; revisions therefore never move
    backwards. Applying a new transaction after undo clears the redo branch.
    """

    def __init__(
        self,
        snapshot: DocumentSnapshot,
        *,
        max_history: int = DEFAULT_HISTORY_LIMIT,
    ) -> None:
        if not isinstance(snapshot, DocumentSnapshot):
            raise TypeError("snapshot must be a DocumentSnapshot.")
        if (
            not isinstance(max_history, int)
            or isinstance(max_history, bool)
            or not 1 <= max_history <= MAX_HISTORY_ENTRIES
        ):
            raise ValueError("max_history must be between 1 and 100.")
        self._snapshot = snapshot
        self._max_history = max_history
        self._undo: list[_HistoryEntry] = []
        self._redo: list[_HistoryEntry] = []

    @property
    def snapshot(self) -> DocumentSnapshot:
        return self._snapshot

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def apply(self, transaction: OperationTransaction) -> DocumentSnapshot:
        if not isinstance(transaction, OperationTransaction):
            raise TypeError("transaction must be an OperationTransaction.")
        if transaction.document_id != self._snapshot.document_id:
            raise ValueError("Transaction targets a different document.")
        if transaction.expected_revision != self._snapshot.revision:
            raise RevisionConflictError(
                f"Expected revision {transaction.expected_revision}, current revision is {self._snapshot.revision}."
            )

        # Work against a private list and publish only after every operation and
        # final snapshot invariant has passed. A failed transaction is all-or-none.
        before = self._snapshot
        candidate_objects = list(before.objects)
        for operation in transaction.operations:
            _apply_one(before, candidate_objects, operation)

        committed = replace(
            before,
            revision=before.revision + 1,
            objects=tuple(candidate_objects),
        )
        entry = _HistoryEntry(transaction=transaction, before=before, after=committed)
        self._snapshot = committed
        self._undo.append(entry)
        if len(self._undo) > self._max_history:
            del self._undo[0 : len(self._undo) - self._max_history]
        self._redo.clear()
        return committed

    def undo(self, *, expected_revision: int | None = None) -> DocumentSnapshot:
        self._check_history_revision(expected_revision)
        if not self._undo:
            raise IndexError("There is no transaction to undo.")
        entry = self._undo.pop()
        self._redo.append(entry)
        self._snapshot = replace(
            entry.before,
            revision=self._snapshot.revision + 1,
        )
        return self._snapshot

    def redo(self, *, expected_revision: int | None = None) -> DocumentSnapshot:
        self._check_history_revision(expected_revision)
        if not self._redo:
            raise IndexError("There is no transaction to redo.")
        entry = self._redo.pop()
        self._undo.append(entry)
        self._snapshot = replace(
            entry.after,
            revision=self._snapshot.revision + 1,
        )
        return self._snapshot

    def _check_history_revision(self, expected_revision: int | None) -> None:
        if expected_revision is None:
            return
        if (
            not isinstance(expected_revision, int)
            or isinstance(expected_revision, bool)
            or expected_revision < 0
        ):
            raise ValueError("expected_revision must be a non-negative integer.")
        if expected_revision != self._snapshot.revision:
            raise RevisionConflictError(
                f"Expected revision {expected_revision}, current revision is {self._snapshot.revision}."
            )


__all__ = [
    "USER_OBJECT_ORIGIN",
    "SUPPORTED_ACTIONS",
    "MAX_TRANSACTION_OPERATIONS",
    "MAX_TRANSACTION_PAYLOAD_BYTES",
    "DEFAULT_HISTORY_LIMIT",
    "MAX_HISTORY_ENTRIES",
    "SUPPORTED_USER_OBJECT_KINDS",
    "RevisionConflictError",
    "ReadOnlyObjectError",
    "DocumentOperation",
    "OperationTransaction",
    "DocumentOperationHistory",
]
