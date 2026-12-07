import unittest

import pymupdf

from pdf_image_tools import _base14_font_alias,  list_pdf_images, edit_pdf_images, inspect_pdf_objects, edit_pdf_vector_objects, delete_isolated_pdf_text, replace_isolated_latin_pdf_text, replace_isolated_arabic_pdf_text, recolor_isolated_pdf_vector, scale_isolated_pdf_vector, restyle_isolated_pdf_vector, move_isolated_pdf_vector, edit_pdf_images


class PdfImageToolsTests(unittest.TestCase):
    def source_pdf(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        from PIL import Image
        import io
        image = Image.new("RGB", (30, 20), (220, 34, 34))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        page.insert_image(pymupdf.Rect(60, 50, 180, 130), stream=buffer.getvalue())
        page.insert_text((30, 180), "Keep this text")
        data = doc.tobytes()
        doc.close()
        return data

    def test_list_images_returns_empty_for_vector_only_pdf(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((30, 50), "Arabic PDF without raster images")
        page.draw_rect(pymupdf.Rect(40, 70, 120, 110), color=(1, 0, 0))
        source = doc.tobytes()
        doc.close()
        self.assertEqual(list_pdf_images(source), [])

    def test_list_images_returns_occurrence_and_preview(self):
        items = list_pdf_images(self.source_pdf())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["page"], 1)
        self.assertEqual(items[0]["width"], 30)
        self.assertTrue(items[0]["data"])
        self.assertEqual(len(items[0]["rect"]), 4)

    def test_delete_image_keeps_text(self):
        source = self.source_pdf()
        item = list_pdf_images(source)[0]
        output = edit_pdf_images(source, [{
            "page": item["page"], "xref": item["xref"],
            "occurrence": item["occurrence"], "rect": item["rect"],
            "action": "delete",
        }])
        with pymupdf.open(stream=output, filetype="pdf") as doc:
            self.assertIn("Keep this text", doc[0].get_text())
            pix = doc[0].get_pixmap(alpha=False)
            self.assertGreater(pix.pixel(100, 80)[0], 180)

    def test_resize_image_changes_its_placement_size(self):
        source = self.source_pdf()
        item = list_pdf_images(source)[0]
        output = edit_pdf_images(source, [{
            "page": item["page"], "xref": item["xref"],
            "occurrence": item["occurrence"], "rect": item["rect"],
            "action": "resize", "scale": 0.5,
        }])
        with pymupdf.open(stream=output, filetype="pdf") as doc:
            rects = doc[0].get_image_rects(doc[0].get_images(full=True)[0][0])
            self.assertTrue(rects)
            self.assertAlmostEqual(rects[0].width, 60, delta=2)
            self.assertAlmostEqual(rects[0].height, 40, delta=2)

    def test_move_image_changes_position_and_preserves_dimensions(self):
        source = self.source_pdf()
        item = list_pdf_images(source)[0]
        output = edit_pdf_images(source, [{
            "page": item["page"], "xref": item["xref"],
            "occurrence": item["occurrence"], "rect": item["rect"],
            "action": "move", "dx": 25, "dy": 10,
        }])
        with pymupdf.open(stream=output, filetype="pdf") as doc:
            xref = doc[0].get_images(full=True)[0][0]
            rect = doc[0].get_image_rects(xref)[0]
            self.assertAlmostEqual(rect.x0, 85, delta=2)
            self.assertAlmostEqual(rect.y0, 60, delta=2)
            self.assertAlmostEqual(rect.width, 120, delta=2)
            self.assertAlmostEqual(rect.height, 80, delta=2)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            original_rect = original[0].get_image_rects(item["xref"])[0]
            self.assertAlmostEqual(original_rect.x0, 60, delta=2)

    def test_image_edit_rejects_overlap_with_text(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        from PIL import Image
        import io
        image = Image.new("RGB", (30, 20), (220, 34, 34))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        page.insert_image(pymupdf.Rect(60, 50, 180, 130), stream=buffer.getvalue())
        page.insert_text((80, 90), "Overlapping text")
        source = doc.tobytes()
        doc.close()
        item = list_pdf_images(source)[0]
        with self.assertRaisesRegex(ValueError, "تتداخل مع نص"):
            edit_pdf_images(source, [{
                "page": 1, "xref": item["xref"], "occurrence": 0,
                "rect": item["rect"], "action": "delete",
            }])

    def test_batch_delete_multiple_isolated_images(self):
        doc = pymupdf.open()
        page = doc.new_page(width=320, height=220)
        from PIL import Image
        import io
        for color, rect in [((220, 20, 20), pymupdf.Rect(20, 30, 100, 90)),
                            ((20, 20, 220), pymupdf.Rect(180, 120, 260, 180))]:
            image = Image.new("RGB", (24, 18), color)
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            page.insert_image(rect, stream=buffer.getvalue())
        source = doc.tobytes()
        doc.close()
        items = list_pdf_images(source)
        self.assertEqual(len(items), 2)
        output = edit_pdf_images(source, [{
            "page": item["page"], "xref": item["xref"],
            "occurrence": item["occurrence"], "rect": item["rect"],
            "action": "delete",
        } for item in items])
        with pymupdf.open(stream=output, filetype="pdf") as result:
            self.assertEqual(len(result[0].get_images(full=True)), 0)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertEqual(len(original[0].get_images(full=True)), 2)

    def test_batch_image_edit_rejects_invalid_later_operation_without_changing_source(self):
        source = self.source_pdf()
        item = list_pdf_images(source)[0]
        with self.assertRaises(ValueError):
            edit_pdf_images(source, [
                {"page": 1, "xref": item["xref"], "occurrence": 0,
                 "rect": item["rect"], "action": "delete"},
                {"page": 1, "xref": 99999, "occurrence": 0,
                 "rect": item["rect"], "action": "delete"},
            ])
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertEqual(len(original[0].get_images(full=True)), 1)

    def test_enhance_image_grayscale_preserves_placement_and_source(self):
        source = self.source_pdf()
        item = list_pdf_images(source)[0]
        output = edit_pdf_images(source, [{
            "page": item["page"], "xref": item["xref"],
            "occurrence": item["occurrence"], "rect": item["rect"],
            "action": "enhance", "filter": "grayscale",
        }])
        with pymupdf.open(stream=output, filetype="pdf") as result:
            xref = result[0].get_images(full=True)[0][0]
            extracted = result.extract_image(xref)["image"]
            from PIL import Image
            import io
            with Image.open(io.BytesIO(extracted)) as enhanced:
                pixel = enhanced.convert("RGB").getpixel((10, 10))
                self.assertEqual(pixel[0], pixel[1])
                self.assertEqual(pixel[1], pixel[2])
            rect = result[0].get_image_rects(xref)[0]
            self.assertAlmostEqual(rect.width, 120, delta=2)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertEqual(len(original[0].get_images(full=True)), 1)

    def test_enhance_image_rejects_invalid_factor(self):
        source = self.source_pdf()
        item = list_pdf_images(source)[0]
        with self.assertRaisesRegex(ValueError, "قيمة التحسين"):
            edit_pdf_images(source, [{
                "page": 1, "xref": item["xref"], "occurrence": 0,
                "rect": item["rect"], "action": "enhance",
                "filter": "brightness", "factor": 4,
            }])

    def test_invalid_scale_is_rejected(self):
        source = self.source_pdf()
        item = list_pdf_images(source)[0]
        with self.assertRaises(ValueError):
            edit_pdf_images(source, [{
                "page": 1, "xref": item["xref"], "occurrence": 0,
                "rect": item["rect"], "action": "resize", "scale": 8,
            }])

    def test_inspection_reports_native_candidate_and_arabic_writer_requirement(self):
        doc = pymupdf.open()
        page = doc.new_page(width=420, height=220)
        page.insert_text((30, 60), "EditableLabel", fontsize=12)
        from pathlib import Path
        arabic_font = next((Path(path) for path in (
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        ) if Path(path).is_file()), None)
        if arabic_font is not None:
            page.insert_font(fontname="NotoArabic", fontfile=str(arabic_font))
            page.insert_text((30, 120), "مرحبا", fontsize=12, fontname="NotoArabic")
        source = doc.tobytes()
        doc.close()

        objects = [
            item for item in inspect_pdf_objects(source)["objects"]
            if item["type"] == "text"
        ]
        latin = next(item for item in objects if item["text"] == "EditableLabel")
        self.assertTrue(latin["editability"]["candidate"])
        self.assertEqual(latin["editability"]["strategy"], "native_pdf_text_object")
        self.assertEqual(latin["editability"]["background"], "preserve_existing_page_content")
        if arabic_font is not None:
            arabic = next(item for item in objects if "مرحبا" in item["text"])
            self.assertFalse(arabic["editability"]["candidate"])
            self.assertEqual(arabic["editability"]["strategy"], "arabic_shaped_writer_required")

    def test_base14_font_alias_never_substitutes_arial(self):
        self.assertEqual(_base14_font_alias("Helvetica"), "helv")
        self.assertEqual(_base14_font_alias("Times-Roman"), "tiro")
        self.assertEqual(_base14_font_alias("ABCDEF+Courier-Bold"), "cobo")
        self.assertIsNone(_base14_font_alias("Arial"))
        self.assertIsNone(_base14_font_alias("ArialMT"))
        self.assertIsNone(_base14_font_alias(""))

    def test_inspection_rejects_native_candidate_over_vector_background(self):
        doc = pymupdf.open()
        page = doc.new_page(width=420, height=180)
        page.draw_rect(pymupdf.Rect(20, 35, 180, 75), color=None, fill=(0.9, 0.9, 0.9))
        page.insert_text((30, 60), "OverArtwork", fontsize=12)
        source = doc.tobytes()
        doc.close()

        target = next(
            item for item in inspect_pdf_objects(source)["objects"]
            if item["type"] == "text" and item["text"] == "OverArtwork"
        )
        self.assertFalse(target["editability"]["candidate"])
        self.assertIn("يتداخل مع صورة أو رسم", target["editability"]["note"])

    def test_replace_refuses_arial_substitution_when_original_font_missing(self):
        doc = pymupdf.open()
        page = doc.new_page(width=420, height=180)
        page.insert_text((30, 60), "OldLabel", fontsize=12)
        source = doc.tobytes()
        doc.close()
        target = next(
            item for item in inspect_pdf_objects(source)["objects"]
            if item["type"] == "text" and item["text"] == "OldLabel"
        )
        # A stale or forged inventory cannot make a Helvetica span an Arial run.
        with self.assertRaisesRegex(ValueError, "الخط الأصلي"):
            replace_isolated_latin_pdf_text(source, {
                "action": "replace", "page": 1, "object_id": target["id"],
                "text_hash": target["text_hash"], "rect": target["rect"],
                "replacement": "NewLabel", "font": "Arial",
            })

    def test_replace_isolated_latin_text_preserves_other_text_and_source(self):
        doc = pymupdf.open()
        page = doc.new_page(width=400, height=200)
        page.insert_text((30, 60), "OldLabel", fontsize=12, color=(0.2, 0.3, 0.4))
        page.insert_text((250, 60), "KeepMe", fontsize=12)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"]
                      if item["type"] == "text" and item["text"] == "OldLabel")
        output = replace_isolated_latin_pdf_text(source, {
            "action": "replace", "page": 1, "object_id": target["id"],
            "text_hash": target["text_hash"], "rect": target["rect"],
            "replacement": "NewTag",
        })
        with pymupdf.open(stream=output, filetype="pdf") as result:
            text = result[0].get_text()
            self.assertIn("NewTag", text)
            self.assertNotIn("OldLabel", text)
            self.assertIn("KeepMe", text)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertIn("OldLabel", original[0].get_text())

    def test_latin_replacement_preserves_duplicate_neighbor_span(self):
        doc = pymupdf.open()
        page = doc.new_page(width=420, height=220)
        page.insert_text((30, 55), "OldLabel", fontsize=12)
        page.insert_text((30, 120), "OldLabel", fontsize=12)
        page.insert_text((250, 185), "KeepMe", fontsize=12)
        source = doc.tobytes()
        doc.close()

        source_objects = [
            item for item in inspect_pdf_objects(source)["objects"]
            if item["type"] == "text"
        ]
        targets = [item for item in source_objects if item["text"] == "OldLabel"]
        self.assertEqual(len(targets), 2)
        target = targets[0]
        output = replace_isolated_latin_pdf_text(source, {
            "action": "replace", "page": target["page"],
            "object_id": target["id"], "text_hash": target["text_hash"],
            "rect": target["rect"], "replacement": "NewTag",
        })

        output_text = [
            item["text"] for item in inspect_pdf_objects(output)["objects"]
            if item["type"] == "text"
        ]
        self.assertEqual(output_text.count("OldLabel"), 1)
        self.assertEqual(output_text.count("NewTag"), 1)
        self.assertEqual(output_text.count("KeepMe"), 1)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertEqual(original[0].get_text("text").count("OldLabel"), 2)

    def test_text_edits_reject_form_widget_and_link_regions(self):
        doc = pymupdf.open()
        page = doc.new_page(width=600, height=240)
        page.insert_text((30, 60), "Label", fontsize=12)
        page.insert_text((170, 60), "RemoveMe", fontsize=12)
        page.insert_text((30, 145), "LinkLabel", fontsize=12)

        for field_name, rect in (
            ("label-field", pymupdf.Rect(20, 40, 110, 70)),
            ("delete-field", pymupdf.Rect(160, 40, 260, 70)),
        ):
            widget = pymupdf.Widget()
            widget.field_name = field_name
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.rect = rect
            page.add_widget(widget)

        page.insert_link({
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(20, 120, 115, 150),
            "uri": "https://example.com",
        })
        arabic_widget = pymupdf.Widget()
        arabic_widget.field_name = "arabic-field"
        arabic_widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        arabic_widget.rect = pymupdf.Rect(315, 30, 535, 85)
        page.add_widget(arabic_widget)

        source = doc.tobytes()
        doc.close()

        from pathlib import Path
        from searchable_pdf import add_searchable_text_layer
        arabic_font_exists = any(Path(path).is_file() for path in (
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        ))
        if arabic_font_exists:
            source = add_searchable_text_layer(source, {
                "pages": [{
                    "page": 1,
                    "lines": [{"text": "المجلس", "bbox": [330, 40, 520, 75]}],
                }],
            })

        objects = [
            item for item in inspect_pdf_objects(source)["objects"]
            if item["type"] == "text"
        ]
        label = next(item for item in objects if item["text"] == "Label")
        removable = next(item for item in objects if item["text"] == "RemoveMe")
        linked = next(item for item in objects if item["text"] == "LinkLabel")

        with self.assertRaisesRegex(ValueError, "حقل نموذج PDF"):
            replace_isolated_latin_pdf_text(source, {
                "action": "replace", "page": label["page"],
                "object_id": label["id"], "text_hash": label["text_hash"],
                "rect": label["rect"], "replacement": "NewLabel",
            })
        with self.assertRaisesRegex(ValueError, "حقل نموذج PDF"):
            delete_isolated_pdf_text(source, {
                "action": "delete", "page": removable["page"],
                "object_id": removable["id"], "text_hash": removable["text_hash"],
                "rect": removable["rect"],
            })
        with self.assertRaisesRegex(ValueError, "رابط PDF"):
            replace_isolated_latin_pdf_text(source, {
                "action": "replace", "page": linked["page"],
                "object_id": linked["id"], "text_hash": linked["text_hash"],
                "rect": linked["rect"], "replacement": "NewLink",
            })

        if arabic_font_exists:
            arabic = next(item for item in objects
                          if item["type"] == "text" and "المجلس" in item["text"])
            with self.assertRaisesRegex(ValueError, "حقل نموذج PDF"):
                replace_isolated_arabic_pdf_text(source, {
                    "action": "replace_ar", "page": arabic["page"],
                    "object_id": arabic["id"], "text_hash": arabic["text_hash"],
                    "rect": arabic["rect"], "replacement": "مجلس",
                })

        with pymupdf.open(stream=source, filetype="pdf") as original:
            extracted = original[0].get_text("text")
            for preserved in ("Label", "RemoveMe", "LinkLabel"):
                self.assertIn(preserved, extracted)
            self.assertEqual(len(list(original[0].widgets() or [])), 3)
            self.assertEqual(len(original[0].get_links()), 1)

    def test_replace_latin_text_rejects_arabic(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((30, 60), "Label")
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "text")
        with self.assertRaisesRegex(ValueError, "الحروف اللاتينية"):
            replace_isolated_latin_pdf_text(source, {
                "action": "replace", "page": 1, "object_id": target["id"],
                "text_hash": target["text_hash"], "rect": target["rect"],
                "replacement": "مرحبا",
            })

    def test_replace_latin_text_rejects_wider_replacement(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((30, 60), "A")
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "text")
        with self.assertRaisesRegex(ValueError, "أعرض"):
            replace_isolated_latin_pdf_text(source, {
                "action": "replace", "page": 1, "object_id": target["id"],
                "text_hash": target["text_hash"], "rect": target["rect"],
                "replacement": "A much longer replacement",
            })

    def test_delete_isolated_text_span_preserves_other_text_and_source(self):
        doc = pymupdf.open()
        page = doc.new_page(width=400, height=200)
        page.insert_text((30, 60), "RemoveMe", fontsize=12)
        page.insert_text((250, 60), "KeepMe", fontsize=12)
        source = doc.tobytes()
        doc.close()
        report = inspect_pdf_objects(source)
        target = next(item for item in report["objects"] if item["type"] == "text" and item["text"] == "RemoveMe")
        output = delete_isolated_pdf_text(source, {
            "action": "delete", "page": target["page"], "object_id": target["id"],
            "text_hash": target["text_hash"], "rect": target["rect"],
        })
        with pymupdf.open(stream=output, filetype="pdf") as result:
            text = result[0].get_text()
            self.assertNotIn("RemoveMe", text)
            self.assertIn("KeepMe", text)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertIn("RemoveMe", original[0].get_text())

    def test_text_delete_rejects_overlapping_text(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((50, 80), "Overlap", fontsize=18)
        page.insert_text((50, 80), "Overlap", fontsize=18)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "text")
        with self.assertRaisesRegex(ValueError, "يتداخل النص مع مقطع"):
            delete_isolated_pdf_text(source, {
                "action": "delete", "page": 1, "object_id": target["id"],
                "text_hash": target["text_hash"], "rect": target["rect"],
            })

    def test_text_delete_rejects_stale_hash(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((30, 50), "Stale")
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "text")
        with self.assertRaisesRegex(ValueError, "تغيّر النص"):
            delete_isolated_pdf_text(source, {
                "action": "delete", "page": 1, "object_id": target["id"],
                "text_hash": "0" * 64, "rect": target["rect"],
            })

    def test_inspect_includes_text_font_and_style_metadata(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((30, 50), "Metadata sample", fontname="helv", fontsize=14, color=(0.2, 0.3, 0.4))
        source = doc.tobytes()
        doc.close()
        report = inspect_pdf_objects(source)
        item = next(item for item in report["objects"] if item["type"] == "text")
        self.assertTrue(item["font"])
        self.assertAlmostEqual(item["font_size"], 14, delta=0.2)
        self.assertEqual(item["color"], "#334D66")
        self.assertEqual(len(item["writing_direction"]), 2)
        self.assertEqual(len(item["origin"]), 2)

    def test_inspect_flags_vector_text_overlap(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((90, 90), "Overlap")
        page.draw_rect(pymupdf.Rect(85, 65, 175, 100), color=(1, 0, 0), width=2)
        source = doc.tobytes()
        doc.close()
        report = inspect_pdf_objects(source)
        self.assertTrue(any(w["type"] == "vector_text_overlap" for w in report["warnings"]))

    def test_inspect_reports_text_images_and_vector_objects(self):
        source = self.source_pdf()
        with pymupdf.open(stream=source, filetype="pdf") as doc:
            doc[0].draw_rect(pymupdf.Rect(200, 40, 260, 90), color=(0, 0, 1), fill=(0, 1, 0))
            source = doc.tobytes()
        report = inspect_pdf_objects(source)
        self.assertEqual(report["pages"], 1)
        self.assertGreaterEqual(report["counts"]["text"], 1)
        self.assertGreaterEqual(report["counts"]["image"], 1)
        self.assertGreaterEqual(report["counts"]["vector"], 1)
        self.assertTrue(all(len(item["rect"]) == 4 for item in report["objects"]))

    def test_inspect_flags_image_text_overlap(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        from PIL import Image
        import io
        image = Image.new("RGB", (30, 20), (220, 34, 34))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        page.insert_image(pymupdf.Rect(30, 40, 180, 120), stream=buffer.getvalue())
        page.insert_text((60, 80), "Overlapping text")
        source = doc.tobytes()
        doc.close()
        report = inspect_pdf_objects(source)
        self.assertTrue(any(w["type"] == "image_text_overlap" for w in report["warnings"]))


    def vector_source(self, overlap_text=False):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((30, 30), "Keep this text")
        if overlap_text:
            page.insert_text((90, 90), "Do not cover")
            page.draw_rect(pymupdf.Rect(85, 65, 175, 100), color=(1, 0, 0), width=2)
        else:
            page.draw_rect(pymupdf.Rect(30, 60, 80, 100), color=(1, 0, 0), width=2)
            page.draw_rect(pymupdf.Rect(190, 60, 240, 100), color=(0, 0, 1), width=2)
        data = doc.tobytes()
        doc.close()
        return data

    def test_move_isolated_vector_rectangle_preserves_dimensions_and_source(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.draw_rect(pymupdf.Rect(50, 50, 90, 90), color=(0, 0, 1), width=2)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        output = move_isolated_pdf_vector(source, {
            "action": "move", "page": 1, "object_id": target["id"],
            "rect": target["rect"], "dx": 20, "dy": 10,
        })
        with pymupdf.open(stream=output, filetype="pdf") as result:
            rect = result[0].get_drawings()[0]["rect"]
            self.assertAlmostEqual(rect.x0, 70, delta=0.5)
            self.assertAlmostEqual(rect.y0, 60, delta=0.5)
            self.assertAlmostEqual(rect.width, 40, delta=0.5)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertAlmostEqual(original[0].get_drawings()[0]["rect"].x0, 50, delta=0.5)

    def test_move_vector_rejects_new_overlap(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((130, 90), "Target")
        page.draw_rect(pymupdf.Rect(50, 50, 90, 90), color=(0, 0, 1), width=2)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        with self.assertRaisesRegex(ValueError, "الموضع الجديد سيتداخل مع نص"):
            move_isolated_pdf_vector(source, {
                "action": "move", "page": 1, "object_id": target["id"],
                "rect": target["rect"], "dx": 75, "dy": 10,
            })

    def test_restyle_isolated_vector_changes_stroke_width_and_opacity(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.draw_rect(pymupdf.Rect(80, 70, 120, 110), color=(1, 0, 0), width=1)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        output = restyle_isolated_pdf_vector(source, {
            "action": "restyle", "page": 1, "object_id": target["id"],
            "rect": target["rect"], "line_width": 4, "opacity": 0.5,
        })
        with pymupdf.open(stream=output, filetype="pdf") as result:
            drawing = result[0].get_drawings()[0]
            self.assertAlmostEqual(drawing["width"], 4, delta=0.1)
            self.assertAlmostEqual(drawing["stroke_opacity"], 0.5, delta=0.01)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertAlmostEqual(original[0].get_drawings()[0]["width"], 1, delta=0.1)

    def test_restyle_vector_rejects_invalid_width(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.draw_line((30, 30), (80, 80), color=(1, 0, 0))
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        with self.assertRaisesRegex(ValueError, "سماكة الخط"):
            restyle_isolated_pdf_vector(source, {
                "action": "restyle", "page": 1, "object_id": target["id"],
                "rect": target["rect"], "line_width": 30, "opacity": 0.5,
            })

    def test_scale_isolated_vector_rectangle_preserves_center_and_style(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((20, 20), "Keep this text")
        page.draw_rect(pymupdf.Rect(80, 70, 120, 110), color=(1, 0, 0), fill=(0, 1, 0), width=2)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        output = scale_isolated_pdf_vector(source, {
            "action": "scale", "page": 1, "object_id": target["id"],
            "rect": target["rect"], "scale": 1.5,
        })
        with pymupdf.open(stream=output, filetype="pdf") as result:
            self.assertIn("Keep this text", result[0].get_text())
            drawing = result[0].get_drawings()[0]
            self.assertAlmostEqual(drawing["rect"].width, 60, delta=0.5)
            self.assertAlmostEqual(drawing["rect"].height, 60, delta=0.5)
            self.assertEqual(drawing["color"], (1.0, 0.0, 0.0))
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertAlmostEqual(original[0].get_drawings()[0]["rect"].width, 40, delta=0.5)

    def test_scale_vector_rejects_overlap_in_original_bounds(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((90, 90), "Overlap")
        page.draw_rect(pymupdf.Rect(85, 65, 175, 100), color=(1, 0, 0), width=2)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        with self.assertRaisesRegex(ValueError, "الرسم الأصلي يتداخل مع نص"):
            scale_isolated_pdf_vector(source, {
                "action": "scale", "page": 1, "object_id": target["id"],
                "rect": target["rect"], "scale": 0.5,
            })

    def test_scale_vector_rejects_out_of_page_geometry(self):
        doc = pymupdf.open()
        page = doc.new_page(width=100, height=100)
        page.draw_rect(pymupdf.Rect(10, 10, 90, 90), color=(1, 0, 0))
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        with self.assertRaisesRegex(ValueError, "يتجاوز حدود الصفحة"):
            scale_isolated_pdf_vector(source, {
                "action": "scale", "page": 1, "object_id": target["id"],
                "rect": target["rect"], "scale": 2,
            })

    def test_recolor_isolated_vector_rectangle_preserves_geometry_and_text(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((30, 30), "Keep this text")
        page.draw_rect(pymupdf.Rect(80, 70, 150, 120), color=(1, 0, 0), fill=(0, 1, 0), width=2)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        output = recolor_isolated_pdf_vector(source, {
            "action": "recolor", "page": 1, "object_id": target["id"],
            "rect": target["rect"], "stroke_color": "#0000FF", "fill_color": "#FFFF00",
        })
        with pymupdf.open(stream=output, filetype="pdf") as result:
            self.assertIn("Keep this text", result[0].get_text())
            drawings = result[0].get_drawings()
            self.assertEqual(len(drawings), 1)
            self.assertEqual(drawings[0]["color"], (0.0, 0.0, 1.0))
            self.assertEqual(drawings[0]["fill"], (1.0, 1.0, 0.0))
            self.assertAlmostEqual(drawings[0]["rect"].width, 70, delta=0.2)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertEqual(original[0].get_drawings()[0]["color"], (1.0, 0.0, 0.0))

    def test_recolor_vector_rejects_overlap(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=200)
        page.insert_text((90, 90), "Overlapping")
        page.draw_rect(pymupdf.Rect(85, 65, 175, 100), color=(1, 0, 0), width=2)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        with self.assertRaisesRegex(ValueError, "يتداخل مع نص"):
            recolor_isolated_pdf_vector(source, {
                "action": "recolor", "page": 1, "object_id": target["id"],
                "rect": target["rect"], "stroke_color": "#0000FF",
            })

    def test_recolor_vector_rejects_complex_path(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.draw_bezier((30, 30), (50, 10), (80, 80), (100, 50), color=(1, 0, 0), width=2)
        source = doc.tobytes()
        doc.close()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "vector")
        self.assertIn("c", target["path_types"])
        with self.assertRaisesRegex(ValueError, "المستطيل والخط المستقيم"):
            recolor_isolated_pdf_vector(source, {
                "action": "recolor", "page": 1, "object_id": target["id"],
                "rect": target["rect"], "stroke_color": "#0000FF",
            })

    def test_delete_isolated_vector_preserves_other_drawing_and_text(self):
        source = self.vector_source()
        report = inspect_pdf_objects(source)
        vectors = [item for item in report["objects"] if item["type"] == "vector"]
        self.assertEqual(len(vectors), 2)
        output = edit_pdf_vector_objects(source, [{
            "page": vectors[0]["page"], "object_id": vectors[0]["id"],
            "rect": vectors[0]["rect"], "action": "delete",
        }])
        with pymupdf.open(stream=output, filetype="pdf") as doc:
            self.assertIn("Keep this text", doc[0].get_text())
            self.assertEqual(len(doc[0].get_drawings()), 1)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertEqual(len(original[0].get_drawings()), 2)

    def test_vector_delete_rejects_overlap_with_text(self):
        source = self.vector_source(overlap_text=True)
        report = inspect_pdf_objects(source)
        vector = next(item for item in report["objects"] if item["type"] == "vector")
        with self.assertRaisesRegex(ValueError, "يتداخل مع نص"):
            edit_pdf_vector_objects(source, [{
                "page": vector["page"], "object_id": vector["id"],
                "rect": vector["rect"], "action": "delete",
            }])

    def test_vector_delete_rejects_stale_object_id(self):
        source = self.vector_source()
        with self.assertRaises(ValueError):
            edit_pdf_vector_objects(source, [{
                "page": 1, "object_id": "p1-vector-99",
                "rect": [0.1, 0.1, 0.2, 0.2], "action": "delete",
            }])




    def arabic_text_pdf(self):
        doc = pymupdf.open()
        page = doc.new_page(width=360, height=220)
        page.insert_text(
            (70, 105), "مرحبا بالعالم",
            fontname="NotoNaskh",
            fontfile="/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
            fontsize=18,
        )
        data = doc.tobytes()
        doc.close()
        return data

    def test_arabic_text_replacement_uses_rtl_shaping_and_preserves_other_content(self):
        source = self.arabic_text_pdf()
        report = inspect_pdf_objects(source)
        target = next(item for item in report["objects"] if item["type"] == "text")
        with pymupdf.open(stream=source, filetype="pdf") as original:
            original_text = original[0].get_text()
            original_pix = original[0].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
        output = replace_isolated_arabic_pdf_text(source, {
            "action": "replace_ar", "page": target["page"], "object_id": target["id"],
            "text_hash": target["text_hash"], "rect": target["rect"],
            "replacement": "أهلًا",
        })
        with pymupdf.open(stream=output, filetype="pdf") as result:
            output_text = result[0].get_text()
            output_pix = result[0].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
            self.assertIn("أهلا", output_text)
            self.assertTrue(result[0].search_for("أهلا"))
            self.assertNotIn("مرحبا بالعالم", output_text)
            self.assertNotEqual(original_pix.samples, output_pix.samples)
            replacement_images = result[0].get_image_info(xrefs=True)
            self.assertTrue(replacement_images, "Visible replacement artwork must be embedded")
            art = replacement_images[-1]
            art_rect = pymupdf.Rect(art["bbox"])
            source_rect = pymupdf.Rect(
                target["rect"][0] * result[0].rect.width,
                target["rect"][1] * result[0].rect.height,
                target["rect"][2] * result[0].rect.width,
                target["rect"][3] * result[0].rect.height,
            )
            for actual, expected in zip(art_rect, source_rect):
                self.assertAlmostEqual(actual, expected, delta=0.06)
            self.assertAlmostEqual(art["width"] / art_rect.width, 4, delta=0.08)
            self.assertAlmostEqual(art["height"] / art_rect.height, 4, delta=0.08)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertEqual(original_text, original[0].get_text())

    def test_arabic_text_replacement_rejects_non_arabic_replacement(self):
        source = self.arabic_text_pdf()
        target = next(item for item in inspect_pdf_objects(source)["objects"] if item["type"] == "text")
        with self.assertRaisesRegex(ValueError, "حروف عربية"):
            replace_isolated_arabic_pdf_text(source, {
                "action": "replace_ar", "page": 1, "object_id": target["id"],
                "text_hash": target["text_hash"], "rect": target["rect"],
                "replacement": "hello",
            })

    def test_arabic_text_replacement_rejects_actual_line_breaks(self):
        source = self.arabic_text_pdf()
        target = next(item for item in inspect_pdf_objects(source)["objects"]
                      if item["type"] == "text")
        for replacement in ("نص\nجديد", "نص\rجديد"):
            with self.subTest(replacement=repr(replacement)):
                with self.assertRaisesRegex(ValueError, "سطرًا عربيًا واحدًا"):
                    replace_isolated_arabic_pdf_text(source, {
                        "action": "replace_ar", "page": target["page"],
                        "object_id": target["id"], "text_hash": target["text_hash"],
                        "rect": target["rect"], "replacement": replacement,
                    })

    def test_rotate_image_90_swaps_placement_dimensions_and_preserves_source(self):
        source = self.source_pdf()
        item = list_pdf_images(source)[0]
        output = edit_pdf_images(source, [{
            "page": item["page"], "xref": item["xref"],
            "occurrence": item["occurrence"], "rect": item["rect"],
            "action": "rotate", "rotation": 90,
        }])
        with pymupdf.open(stream=output, filetype="pdf") as result:
            xref = result[0].get_images(full=True)[0][0]
            rect = result[0].get_image_rects(xref)[0]
            self.assertAlmostEqual(rect.width, 80, delta=2)
            self.assertAlmostEqual(rect.height, 120, delta=2)
            self.assertIn("Keep this text", result[0].get_text())
        with pymupdf.open(stream=source, filetype="pdf") as original:
            original_rect = original[0].get_image_rects(item["xref"])[0]
            self.assertAlmostEqual(original_rect.width, 120, delta=2)
            self.assertAlmostEqual(original_rect.height, 80, delta=2)

    def test_rotate_image_rejects_unsupported_angle(self):
        source = self.source_pdf()
        item = list_pdf_images(source)[0]
        with self.assertRaisesRegex(ValueError, "زاوية تدوير الصورة"):
            edit_pdf_images(source, [{
                "page": 1, "xref": item["xref"], "occurrence": 0,
                "rect": item["rect"], "action": "rotate", "rotation": 45,
            }])

    def test_replace_isolated_arabic_text_keeps_exact_logical_word_and_neighbors(self):
        from pathlib import Path
        from searchable_pdf import add_searchable_text_layer

        font_path = next((path for path in (
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        ) if Path(path).is_file()), None)
        if font_path is None:
            self.skipTest("Noto Arabic font is not installed in this test environment")

        doc = pymupdf.open()
        page = doc.new_page(width=600, height=240)
        page.insert_text((40, 170), "KeepMe", fontsize=12)
        source = doc.tobytes()
        doc.close()
        source = add_searchable_text_layer(source, {
            "pages": [{
                "page": 1,
                "lines": [{"text": "المجلس", "bbox": [350, 55, 520, 90]}],
            }],
        })

        report = inspect_pdf_objects(source)
        target = next((item for item in report["objects"]
                       if item["type"] == "text" and "المجلس" in item["text"]), None)
        self.assertIsNotNone(target, "Arabic source text should be discoverable in the PDF")

        output = replace_isolated_arabic_pdf_text(source, {
            "action": "replace_ar", "page": 1, "object_id": target["id"],
            "text_hash": target["text_hash"], "rect": target["rect"],
            "replacement": "مجلس",
        })
        with pymupdf.open(stream=output, filetype="pdf") as result:
            extracted = result[0].get_text("text")
            compact = "".join(extracted.split())
            self.assertIn("مجلس", compact)
            self.assertNotIn("المجلس", compact)
            self.assertIn("KeepMe", extracted)
            self.assertNotIn("املجلس", compact)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertIn("المجلس", original[0].get_text("text"))

    def test_arabic_replacement_preserves_identical_neighbor_occurrence(self):
        from pathlib import Path
        from searchable_pdf import add_searchable_text_layer

        if not any(Path(path).is_file() for path in (
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        )):
            self.skipTest("Noto Arabic font is not installed in this test environment")

        doc = pymupdf.open()
        doc.new_page(width=600, height=240)
        source = doc.tobytes()
        doc.close()
        source = add_searchable_text_layer(source, {
            "pages": [{
                "page": 1,
                "lines": [
                    {"text": "المجلس", "bbox": [350, 45, 520, 80]},
                    {"text": "المجلس", "bbox": [350, 125, 520, 160]},
                ],
            }],
        })

        source_text = [
            item for item in inspect_pdf_objects(source)["objects"]
            if item["type"] == "text" and item["text"] == "المجلس"
        ]
        self.assertEqual(len(source_text), 2, "The fixture must contain two distinct identical text spans")
        target = source_text[0]
        output = replace_isolated_arabic_pdf_text(source, {
            "action": "replace_ar", "page": target["page"],
            "object_id": target["id"], "text_hash": target["text_hash"],
            "rect": target["rect"], "replacement": "مجلس",
        })

        output_text = [
            item["text"] for item in inspect_pdf_objects(output)["objects"]
            if item["type"] == "text"
        ]
        self.assertEqual(output_text.count("المجلس"), 1)
        self.assertEqual(output_text.count("مجلس"), 1)
        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertEqual(original[0].get_text("text").count("المجلس"), 2)

    def test_text_delete_and_replacement_reject_rotated_pages(self):
        from pathlib import Path
        from searchable_pdf import add_searchable_text_layer

        if not any(Path(path).is_file() for path in (
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        )):
            self.skipTest("Noto Arabic font is not installed in this test environment")

        doc = pymupdf.open()
        page = doc.new_page(width=600, height=240)
        page.insert_text((40, 190), "KeepMe", fontsize=12)
        source = doc.tobytes()
        doc.close()
        source = add_searchable_text_layer(source, {
            "pages": [{
                "page": 1,
                "lines": [{"text": "المجلس", "bbox": [60, 55, 220, 90]}],
            }],
        })
        with pymupdf.open(stream=source, filetype="pdf") as rotated:
            rotated[0].set_rotation(90)
            source = rotated.tobytes(garbage=4, deflate=True)

        objects = inspect_pdf_objects(source)["objects"]
        latin = next(item for item in objects
                     if item["type"] == "text" and item["text"] == "KeepMe")
        arabic = next(item for item in objects
                      if item["type"] == "text" and "المجلس" in item["text"])

        delete_operation = {
            "action": "delete", "page": latin["page"],
            "object_id": latin["id"], "text_hash": latin["text_hash"],
            "rect": latin["rect"],
        }
        latin_replace_operation = {
            **delete_operation, "action": "replace", "replacement": "NewTag",
        }
        arabic_replace_operation = {
            "action": "replace_ar", "page": arabic["page"],
            "object_id": arabic["id"], "text_hash": arabic["text_hash"],
            "rect": arabic["rect"], "replacement": "مجلس",
        }

        with self.assertRaisesRegex(ValueError, "الصفحات المدارة"):
            delete_isolated_pdf_text(source, delete_operation)
        with self.assertRaisesRegex(ValueError, "الصفحات المدارة"):
            replace_isolated_latin_pdf_text(source, latin_replace_operation)
        with self.assertRaisesRegex(ValueError, "الصفحات المدارة"):
            replace_isolated_arabic_pdf_text(source, arabic_replace_operation)

        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertEqual(original[0].rotation, 90)
            self.assertIn("KeepMe", original[0].get_text("text"))
            self.assertIn("المجلس", original[0].get_text("text"))

    def test_arabic_replacement_rejects_overflow_without_shrinking_font(self):
        from pathlib import Path
        from searchable_pdf import add_searchable_text_layer

        if not any(Path(path).is_file() for path in (
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        )):
            self.skipTest("Noto Arabic font is not installed in this test environment")

        doc = pymupdf.open()
        page = doc.new_page(width=600, height=240)
        source = doc.tobytes()
        doc.close()
        source = add_searchable_text_layer(source, {
            "pages": [{"page": 1, "lines": [
                {"text": "المجلس", "bbox": [350, 55, 520, 90]}
            ]}],
        })
        target = next(item for item in inspect_pdf_objects(source)["objects"]
                      if item["type"] == "text" and "المجلس" in item["text"])

        with self.assertRaisesRegex(ValueError, "أطول أو أعلى"):
            replace_isolated_arabic_pdf_text(source, {
                "action": "replace_ar", "page": 1, "object_id": target["id"],
                "text_hash": target["text_hash"], "rect": target["rect"],
                "replacement": " ".join(["اختبار"] * 30),
            })

        with pymupdf.open(stream=source, filetype="pdf") as original:
            self.assertIn("المجلس", original[0].get_text("text"))


if __name__ == "__main__":
    unittest.main()

