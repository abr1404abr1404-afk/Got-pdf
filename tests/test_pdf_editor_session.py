"""Tests for the in-memory PDF editor session facade."""
import unittest

import pymupdf

from document_model import Rect
from document_operations import ReadOnlyObjectError
from pdf_editor_session import PDFEditorSession


def make_pdf():
    document = pymupdf.open()
    page = document.new_page(width=300, height=400)
    page.insert_text((30, 50), "Original imported text", fontsize=12)
    payload = document.tobytes()
    document.close()
    return payload


class PDFEditorSessionTests(unittest.TestCase):
    def setUp(self):
        self.source = make_pdf()
        self.session = PDFEditorSession.open(self.source)
        self.page_id = self.session.snapshot.pages[0].page_id

    def test_add_move_resize_rotate_delete_and_undo_redo(self):
        overlay = self.session.create_overlay_object(
            page_id=self.page_id,
            kind="text",
            bounds=Rect(40, 80, 140, 110),
            text="Arabic: مرحبا",
        )
        self.session.add(overlay)
        self.assertEqual(self.session.snapshot.revision, 1)
        self.assertEqual(self.session.snapshot.objects[-1].text, "Arabic: مرحبا")

        self.session.move(overlay.object_id, Rect(50, 90, 150, 120))
        self.session.resize(overlay.object_id, Rect(50, 90, 170, 130))
        self.session.rotate(overlay.object_id, 10)
        self.assertEqual(self.session.snapshot.revision, 4)

        self.session.undo()
        self.assertTrue(self.session.can_redo)
        self.assertEqual(self.session.snapshot.objects[-1].metadata.get("alfalqi_transform", {}).get("rotation_degrees", 0), 0)
        self.session.redo()
        self.assertEqual(self.session.snapshot.objects[-1].metadata["alfalqi_transform"]["rotation_degrees"], 10)

        self.session.delete(overlay.object_id)
        self.assertEqual(len(self.session.snapshot.objects), 1)
        self.session.undo()
        self.assertEqual(self.session.snapshot.objects[-1].object_id, overlay.object_id)

    def test_imported_text_stays_read_only_and_source_bytes_unchanged(self):
        original = bytes(self.source)
        imported = next(item for item in self.session.snapshot.objects if item.kind == "text")
        with self.assertRaises(ReadOnlyObjectError):
            self.session.move(imported.object_id, Rect(50, 60, 200, 80))
        self.assertEqual(bytes(self.source), original)
        self.assertTrue(all(not paragraph.editable for paragraph in self.session.paragraphs))

    def test_overlay_metadata_cannot_claim_foreign_origin(self):
        with self.assertRaisesRegex(ValueError, "cannot override"):
            self.session.create_overlay_object(
                page_id=self.page_id,
                kind="text",
                bounds=Rect(40, 80, 140, 110),
                metadata={"origin": "imported_pdf"},
            )

    def test_overlay_must_fit_page_and_known_page(self):
        with self.assertRaisesRegex(ValueError, "inside the page"):
            self.session.add(self.session.create_overlay_object(
                page_id=self.page_id,
                kind="text",
                bounds=Rect(290, 390, 320, 420),
            ))
        with self.assertRaises(KeyError):
            self.session.create_overlay_object(
                page_id="00000000-0000-0000-0000-000000000000",
                kind="text",
                bounds=Rect(20, 20, 80, 40),
            )

    def test_new_edit_after_undo_clears_redo(self):
        first = self.session.create_overlay_object(
            page_id=self.page_id, kind="text", bounds=Rect(30, 80, 90, 100), text="one"
        )
        self.session.add(first)
        self.session.undo()
        second = self.session.create_overlay_object(
            page_id=self.page_id, kind="text", bounds=Rect(30, 110, 90, 130), text="two"
        )
        self.session.add(second)
        self.assertFalse(self.session.can_redo)


if __name__ == "__main__":
    unittest.main()
