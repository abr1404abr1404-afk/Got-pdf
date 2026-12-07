"""Deterministic render instructions for Alfalqi-owned PDF overlay objects.

This is a renderer-neutral preview contract. It does not rasterize, serialize,
or write PDF bytes. Imported PDF objects are deliberately excluded.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from types import MappingProxyType
from typing import Any, Mapping

from document_model import DocumentSnapshot, Rect
from document_operations import USER_OBJECT_ORIGIN


COORDINATE_SPACE = "unrotated-cropbox-top-left-points"
_ALLOWED_STYLE_KEYS = frozenset({
    "fill", "stroke", "stroke_width", "opacity", "font_family",
    "font_size", "font_weight", "text_align", "line_height",
    "image_fit",
})
_ALLOWED_ALIGNMENTS = frozenset({"start", "center", "end", "left", "right"})
_ALLOWED_IMAGE_FITS = frozenset({"contain", "cover", "fill", "none"})


def _finite_number(value: Any, name: str, *, minimum: float | None = None,
                   maximum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number.")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number.")
    if minimum is not None and number < minimum:
        raise ValueError(f"{name} must be at least {minimum}.")
    if maximum is not None and number > maximum:
        raise ValueError(f"{name} must be at most {maximum}.")
    return number


def _normalize_style(metadata: Mapping[str, Any]) -> Mapping[str, Any]:
    raw = metadata.get("alfalqi_style", {})
    if not isinstance(raw, Mapping):
        raise ValueError("alfalqi_style must be a mapping.")
    unknown = set(raw) - _ALLOWED_STYLE_KEYS
    if unknown:
        raise ValueError("Unsupported overlay style keys: " + ", ".join(sorted(unknown)))
    style: dict[str, Any] = {}
    for key, value in raw.items():
        if key in {"fill", "stroke"}:
            if value is not None and (
                not isinstance(value, str)
                or re.fullmatch(r"#[0-9a-fA-F]{3,4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}", value) is None
            ):
                raise ValueError(f"{key} must be a hexadecimal color string or null.")
            style[key] = value
        elif key in {"stroke_width", "font_size", "line_height"}:
            style[key] = _finite_number(value, key, minimum=0)
        elif key == "opacity":
            style[key] = _finite_number(value, key, minimum=0, maximum=1)
        elif key == "font_weight":
            valid_weight = (
                (isinstance(value, str) and value in {"normal", "bold"})
                or (
                    isinstance(value, int) and not isinstance(value, bool)
                    and value in {100, 200, 300, 400, 500, 600, 700, 800, 900}
                )
            )
            if not valid_weight:
                raise ValueError("font_weight must be normal, bold, or a 100..900 weight.")
            style[key] = value
        elif key == "text_align":
            if value not in _ALLOWED_ALIGNMENTS:
                raise ValueError("Unsupported text_align value.")
            style[key] = value
        elif key == "image_fit":
            if value not in _ALLOWED_IMAGE_FITS:
                raise ValueError("Unsupported image_fit value.")
            style[key] = value
        elif key == "font_family":
            if (
                not isinstance(value, str) or not value.strip() or len(value) > 128
                or re.fullmatch(r"[A-Za-z0-9 _,-]+", value) is None
            ):
                raise ValueError("font_family must use 1..128 safe font-name characters.")
            style[key] = value
    return MappingProxyType(style)


@dataclass(frozen=True, slots=True)
class OverlayRenderCommand:
    """One overlay draw operation in canonical page-local point coordinates."""

    object_id: str
    page_id: str
    kind: str
    bounds: Rect
    clip_bounds: Rect
    z_order: int
    rotation_degrees: float
    rotation_origin: tuple[float, float]
    text: str | None
    text_direction: tuple[float, float] | None
    style: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "object_id": self.object_id,
            "page_id": self.page_id,
            "kind": self.kind,
            "bounds": self.bounds.to_dict(),
            "clip_bounds": self.clip_bounds.to_dict(),
            "z_order": self.z_order,
            "rotation_degrees": self.rotation_degrees,
            "rotation_origin": list(self.rotation_origin),
            "text": self.text,
            "text_direction": (
                list(self.text_direction) if self.text_direction is not None else None
            ),
            "style": dict(self.style),
        }


@dataclass(frozen=True, slots=True)
class OverlayRenderPlan:
    """Immutable preview plan; page rotation is kept separate from object rotation."""

    document_id: str
    source_sha256: str | None
    revision: int
    coordinate_space: str
    page_id: str
    page_rotation: int
    page_width: float
    page_height: float
    commands: tuple[OverlayRenderCommand, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "source_sha256": self.source_sha256,
            "revision": self.revision,
            "coordinate_space": self.coordinate_space,
            "page": {
                "page_id": self.page_id,
                "rotation": self.page_rotation,
                "width": self.page_width,
                "height": self.page_height,
            },
            "commands": [command.to_dict() for command in self.commands],
            "writes_pdf_bytes": False,
            "imported_objects_included": False,
        }


def build_overlay_render_plan(
    snapshot: DocumentSnapshot,
    page_id: str,
) -> OverlayRenderPlan:
    """Build a deterministic draw plan for user-created overlays on one page.

    Only editable objects explicitly tagged with origin='alfalqi_user' and
    carrying no source-engine references are eligible. Page rotation remains
    metadata for the outer PDF.js/viewer transform; overlay rotation is around
    each object's center. No imported PDF content is emitted by this function.
    """
    page = snapshot.page(page_id)
    clip = page.crop_box or Rect(0, 0, page.width, page.height)
    commands: list[OverlayRenderCommand] = []

    for item in snapshot.objects_on_page(page_id):
        if (
            item.editable is not True
            or item.source_refs
            or item.metadata.get("origin") != USER_OBJECT_ORIGIN
        ):
            continue
        if item.kind not in {"text", "image", "path", "annotation"}:
            continue
        if item.bounds.width <= 0 or item.bounds.height <= 0:
            raise ValueError(f"Overlay {item.object_id} must have positive dimensions.")
        if not clip.contains(item.bounds, tolerance=1e-6):
            raise ValueError(f"Overlay {item.object_id} extends outside its page bounds.")

        transform = item.metadata.get("alfalqi_transform", {})
        if not isinstance(transform, Mapping):
            raise ValueError("alfalqi_transform must be a mapping.")
        rotation = _finite_number(
            transform.get("rotation_degrees", 0), "rotation_degrees"
        )
        direction_value = item.metadata.get("text_direction")
        direction = None
        if direction_value is not None:
            if (
                not isinstance(direction_value, (tuple, list))
                or len(direction_value) != 2
            ):
                raise ValueError("text_direction must contain exactly two numbers.")
            dx = _finite_number(direction_value[0], "text_direction.x")
            dy = _finite_number(direction_value[1], "text_direction.y")
            length = math.hypot(dx, dy)
            if length <= 1e-9:
                raise ValueError("text_direction cannot be a zero vector.")
            direction = (dx / length, dy / length)

        commands.append(OverlayRenderCommand(
            object_id=item.object_id,
            page_id=item.page_id,
            kind=item.kind,
            bounds=item.bounds,
            clip_bounds=clip,
            z_order=item.z_order,
            rotation_degrees=rotation,
            rotation_origin=(
                (item.bounds.x0 + item.bounds.x1) / 2,
                (item.bounds.y0 + item.bounds.y1) / 2,
            ),
            text=item.text,
            text_direction=direction,
            style=_normalize_style(item.metadata),
        ))

    commands.sort(key=lambda command: (command.z_order, command.object_id))
    return OverlayRenderPlan(
        document_id=snapshot.document_id,
        source_sha256=snapshot.source_sha256,
        revision=snapshot.revision,
        coordinate_space=COORDINATE_SPACE,
        page_id=page.page_id,
        page_rotation=page.rotation,
        page_width=page.width,
        page_height=page.height,
        commands=tuple(commands),
    )


__all__ = [
    "COORDINATE_SPACE",
    "OverlayRenderCommand",
    "OverlayRenderPlan",
    "build_overlay_render_plan",
]
