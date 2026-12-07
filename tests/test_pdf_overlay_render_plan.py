"""Tests for deterministic Alfalqi overlay render plans."""
import unittest

import pymupdf

from document_model import Rect
from pdf_editor_session import PDFEditorSession
from pdf_overlay_render_plan import (
    COORDINATE_SPACE,
    build_overlay_render_plan,
)


def make_pdf(rotation=0):
    document = pymupdf.open()
    page = document.new_page(width=300, height=400)
    page.insert_text((30, 50), "Imported source text", fontsize=12)
    page.set_rotation(rotation)
    payload = document.tobytes()
    document.close()
    return payload


class OverlayRenderPlanTests(unittest.TestCase):
    def setUp(self):
        self.session = PDFEditorSession.open(make_pdf(rotation=90))
        self.page = self.session.snapshot.pages[0]

    def add_overlay(self, *, z_order=0, metadata=None, text="مرحبا"):
        item = self.session.create_overlay_object(
            page_id=self.page.page_id,
            kind="text",
            bounds=Rect(20, 40, 140, 70),
            text=text,
            metadata=metadata,
            z_order=z_order,
        )
        self.session.add(item)
        return item

    def test_plan_contains_only_user_overlays_and_preserves_page_rotation(self):
        self.add_overlay(metadata={
            "alfalqi_style": {
                "font_family": "Noto Naskh Arabic",
                "font_size": 14,
                "text_align": "start",
                "opacity": 0.9,
            },
            "text_direction": [-1, 0],
        })
        plan = build_overlay_render_plan(self.session.snapshot, self.page.page_id)

        self.assertEqual(plan.coordinate_space, COORDINATE_SPACE)
        self.assertEqual(plan.page_rotation, 90)
        self.assertEqual(len(plan.commands), 1)
        command = plan.commands[0]
        self.assertEqual(command.text, "مرحبا")
        self.assertEqual(command.text_direction, (-1.0, 0.0))
        self.assertEqual(command.rotation_origin, (80.0, 55.0))
        self.assertEqual(command.style["font_size"], 14.0)
        self.assertFalse(plan.to_dict()["writes_pdf_bytes"])
        self.assertFalse(plan.to_dict()["imported_objects_included"])

    def test_commands_are_sorted_by_z_order_then_stable_id(self):
        first = self.add_overlay(z_order=5, text="top")
        second = self.add_overlay(z_order=1, text="bottom")
        plan = build_overlay_render_plan(self.session.snapshot, self.page.page_id)
        self.assertEqual(
            [item.object_id for item in plan.commands],
            [second.object_id, first.object_id],
        )

    def test_imported_text_is_not_rendered_as_overlay(self):
        plan = build_overlay_render_plan(self.session.snapshot, self.page.page_id)
        self.assertEqual(plan.commands, ())

    def test_unknown_style_key_is_rejected(self):
        self.add_overlay(metadata={"alfalqi_style": {"raw_html": "<b>unsafe</b>"}})
        with self.assertRaisesRegex(ValueError, "Unsupported overlay style keys"):
            build_overlay_render_plan(self.session.snapshot, self.page.page_id)

    def test_invalid_opacity_is_rejected(self):
        self.add_overlay(metadata={"alfalqi_style": {"opacity": 2}})
        with self.assertRaisesRegex(ValueError, "opacity"):
            build_overlay_render_plan(self.session.snapshot, self.page.page_id)

    def test_zero_direction_vector_is_rejected(self):
        self.add_overlay(metadata={"text_direction": [0, 0]})
        with self.assertRaisesRegex(ValueError, "zero vector"):
            build_overlay_render_plan(self.session.snapshot, self.page.page_id)

    def test_unknown_page_is_rejected(self):
        with self.assertRaises(KeyError):
            build_overlay_render_plan(
                self.session.snapshot, "00000000-0000-0000-0000-000000000000"
            )


if __name__ == "__main__":
    unittest.main()
