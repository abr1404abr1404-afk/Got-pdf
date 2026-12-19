"""Integration tests for the read-only PyMuPDF document adapter."""
import unittest

import pymupdf

from pymupdf_adapter import inspect_pdf_to_snapshot


def make_pdf():
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    page.insert_text((30, 50), "Alfalqi PDF engine model", fontsize=12)
    page.insert_text((30, 90), "Second line for stable object mapping", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def make_rich_pdf():
    import base64

    doc = pymupdf.open()
    page = doc.new_page(width=360, height=480)
    page.draw_rect(pymupdf.Rect(20, 20, 120, 90), color=(1, 0, 0), width=2)
    page.add_text_annot((40, 120), "Review this area")
    page.insert_link({
        "kind": pymupdf.LINK_URI,
        "from": pymupdf.Rect(20, 150, 160, 175),
        "uri": "https://example.com",
    })
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j"
        "2ioAAAAASUVORK5CYII="
    )
    page.insert_image(pymupdf.Rect(200, 20, 240, 60), stream=png)
    widget = pymupdf.Widget()
    widget.field_name = "customer_name"
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.rect = pymupdf.Rect(20, 200, 200, 225)
    widget.field_value = ""
    page.add_widget(widget)
    page.set_rotation(90)
    data = doc.tobytes()
    doc.close()
    return data


class PyMuPDFAdapterTests(unittest.TestCase):
    def test_imports_pages_and_text_without_mutating_source(self):
        source = make_pdf()
        original = bytes(source)
        snapshot = inspect_pdf_to_snapshot(source)
        self.assertEqual(bytes(source), original)
        self.assertEqual(len(snapshot.pages), 1)
        self.assertEqual(snapshot.pages[0].width, 300)
        self.assertEqual(snapshot.pages[0].height, 400)
        self.assertGreaterEqual(len(snapshot.objects), 2)
        extracted = " ".join(item.text or "" for item in snapshot.objects)
        self.assertIn("Alfalqi PDF engine model", extracted)
        self.assertTrue(all(item.kind == "text" for item in snapshot.objects))
        self.assertTrue(all(not item.editable for item in snapshot.objects))
        self.assertEqual(snapshot.metadata["import_mode"], "read_only_native_text")

    def test_identity_is_stable_for_same_source(self):
        source = make_pdf()
        first = inspect_pdf_to_snapshot(source)
        second = inspect_pdf_to_snapshot(source)
        self.assertEqual(first.document_id, second.document_id)
        self.assertEqual(
            [item.object_id for item in first.objects],
            [item.object_id for item in second.objects],
        )

    def test_inspects_images_paths_annotations_forms_and_links(self):
        snapshot = inspect_pdf_to_snapshot(make_rich_pdf())
        kinds = {item.kind for item in snapshot.objects}
        self.assertTrue({"image", "path", "annotation", "form_field", "link"}.issubset(kinds))
        self.assertEqual(snapshot.pages[0].rotation, 90)
        self.assertEqual(snapshot.pages[0].width, 360)
        self.assertEqual(snapshot.pages[0].height, 480)
        self.assertTrue(all(not item.editable for item in snapshot.objects))
        link = next(item for item in snapshot.objects if item.kind == "link")
        self.assertEqual(
            (link.bounds.x0, link.bounds.y0, link.bounds.x1, link.bounds.y1),
            (20.0, 150.0, 160.0, 175.0),
        )

    def test_cropbox_offsets_are_normalized_for_page_objects(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=400)
        import base64

        page.insert_text((130, 150), "CropBox coordinate check", fontsize=12)
        page.draw_rect(pymupdf.Rect(120, 120, 180, 180), color=(1, 0, 0), width=2)
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j"
            "2ioAAAAASUVORK5CYII="
        )
        page.insert_image(pymupdf.Rect(120, 120, 160, 160), stream=png)
        widget = pymupdf.Widget()
        widget.field_name = "crop_customer_name"
        widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        widget.rect = pymupdf.Rect(130, 200, 200, 220)
        widget.field_value = ""
        page.add_widget(widget)
        page.add_text_annot((150, 250), "Crop annotation")
        page.insert_link({
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(120, 260, 180, 280),
            "uri": "https://example.com/crop",
        })
        page.set_cropbox(pymupdf.Rect(100, 100, 250, 350))
        source = doc.tobytes()
        doc.close()

        snapshot = inspect_pdf_to_snapshot(source)
        self.assertEqual((snapshot.pages[0].width, snapshot.pages[0].height), (150, 250))
        text = next(item for item in snapshot.objects if item.kind == "text")
        self.assertAlmostEqual(text.bounds.x0, 30.0, delta=0.5)
        self.assertGreater(text.bounds.y0, 25.0)
        self.assertLess(text.bounds.y0, 50.0)
        path = next(item for item in snapshot.objects if item.kind == "path")
        self.assertEqual(
            (path.bounds.x0, path.bounds.y0, path.bounds.x1, path.bounds.y1),
            (20.0, 20.0, 80.0, 80.0),
        )
        image = next(item for item in snapshot.objects if item.kind == "image")
        self.assertEqual(
            (image.bounds.x0, image.bounds.y0, image.bounds.x1, image.bounds.y1),
            (20.0, 20.0, 60.0, 60.0),
        )
        annotation = next(item for item in snapshot.objects if item.kind == "annotation")
        self.assertGreaterEqual(annotation.bounds.x0, 0.0)
        self.assertLessEqual(annotation.bounds.x1, 150.0)
        widget_object = next(item for item in snapshot.objects if item.kind == "form_field")
        self.assertGreaterEqual(widget_object.bounds.x0, 0.0)
        self.assertLessEqual(widget_object.bounds.x1, 150.0)
        link = next(item for item in snapshot.objects if item.kind == "link")
        self.assertEqual(
            (link.bounds.x0, link.bounds.y0, link.bounds.x1, link.bounds.y1),
            (20.0, 160.0, 80.0, 180.0),
        )

    def test_rotated_cropbox_keeps_objects_in_unrotated_crop_coordinates(self):
        import base64

        doc = pymupdf.open()
        page = doc.new_page(width=300, height=400)
        page.insert_text((130, 150), "Rotated CropBox", fontsize=12)
        page.draw_rect(pymupdf.Rect(120, 120, 180, 180), color=(1, 0, 0), width=2)
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j"
            "2ioAAAAASUVORK5CYII="
        )
        page.insert_image(pymupdf.Rect(120, 120, 160, 160), stream=png)
        widget = pymupdf.Widget()
        widget.field_name = "rotated_crop_customer_name"
        widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        widget.rect = pymupdf.Rect(130, 200, 200, 220)
        widget.field_value = ""
        page.add_widget(widget)
        page.add_text_annot((150, 250), "Rotated crop annotation")
        page.insert_link({
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(120, 260, 180, 280),
            "uri": "https://example.com/rotated-crop",
        })
        page.set_cropbox(pymupdf.Rect(100, 100, 250, 350))
        page.set_rotation(90)
        source = doc.tobytes()
        doc.close()

        snapshot = inspect_pdf_to_snapshot(source)
        self.assertEqual(snapshot.pages[0].rotation, 90)
        # Canonical page geometry is unrotated CropBox space, not page.rect.
        self.assertEqual((snapshot.pages[0].width, snapshot.pages[0].height), (150, 250))
        text = next(item for item in snapshot.objects if item.kind == "text")
        self.assertAlmostEqual(text.bounds.x0, 30.0, delta=0.5)
        path = next(item for item in snapshot.objects if item.kind == "path")
        self.assertEqual(
            (path.bounds.x0, path.bounds.y0, path.bounds.x1, path.bounds.y1),
            (20.0, 20.0, 80.0, 80.0),
        )
        image = next(item for item in snapshot.objects if item.kind == "image")
        self.assertEqual(
            (image.bounds.x0, image.bounds.y0, image.bounds.x1, image.bounds.y1),
            (20.0, 20.0, 60.0, 60.0),
        )
        widget = next(item for item in snapshot.objects if item.kind == "form_field")
        self.assertEqual(
            (widget.bounds.x0, widget.bounds.y0, widget.bounds.x1, widget.bounds.y1),
            (30.0, 100.0, 100.0, 120.0),
        )
        link = next(item for item in snapshot.objects if item.kind == "link")
        self.assertEqual(
            (link.bounds.x0, link.bounds.y0, link.bounds.x1, link.bounds.y1),
            (20.0, 160.0, 80.0, 180.0),
        )
        for item in snapshot.objects:
            self.assertGreaterEqual(item.bounds.x0, 0.0, item.kind)
            self.assertGreaterEqual(item.bounds.y0, 0.0, item.kind)
            self.assertLessEqual(item.bounds.x1, 150.0, item.kind)
            self.assertLessEqual(item.bounds.y1, 250.0, item.kind)


    def test_enforces_total_object_budget(self):
        with self.assertRaisesRegex(ValueError, "object count exceeds"):
            inspect_pdf_to_snapshot(make_pdf(), max_objects=1)

    def test_enforces_total_native_text_character_budget(self):
        with self.assertRaisesRegex(ValueError, "PDF text exceeds"):
            inspect_pdf_to_snapshot(make_pdf(), max_text_chars=5)

    def test_accepts_exact_object_and_text_budgets(self):
        source = make_pdf()
        baseline = inspect_pdf_to_snapshot(source)
        text_chars = sum(len(item.text or "") for item in baseline.objects if item.kind == "text")
        snapshot = inspect_pdf_to_snapshot(
            source, max_objects=len(baseline.objects), max_text_chars=text_chars
        )
        self.assertEqual(len(snapshot.objects), len(baseline.objects))

    def test_rejects_non_pdf_empty_and_invalid_page_limits(self):
        for payload in (b"", b"not a PDF"):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                inspect_pdf_to_snapshot(payload)
        with self.assertRaises(ValueError):
            inspect_pdf_to_snapshot(make_pdf(), max_pages=0)

    def test_rejects_encrypted_pdf_and_page_limit(self):
        doc = pymupdf.open()
        doc.new_page()
        encrypted = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
        doc.close()
        with self.assertRaisesRegex(ValueError, "unlocked"):
            inspect_pdf_to_snapshot(encrypted)
        with self.assertRaisesRegex(ValueError, "inspection limit"):
            self._too_many_pages()

    def _too_many_pages(self):
        doc = pymupdf.open()
        doc.new_page()
        doc.new_page()
        data = doc.tobytes()
        doc.close()
        return inspect_pdf_to_snapshot(data, max_pages=1)


if __name__ == "__main__":
    unittest.main()
