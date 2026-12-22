import ast
import pathlib
import unittest
import unicodedata

SOURCE = pathlib.Path("main.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
FUNCTIONS = [
    node for node in TREE.body
    if isinstance(node, ast.FunctionDef) and node.name in {"_reading_order", "_bidi_order", "_order_ocr_words"}
]
MODULE = ast.Module(body=FUNCTIONS, type_ignores=[])
ast.fix_missing_locations(MODULE)
NAMESPACE = {"unicodedata": unicodedata}
exec(compile(MODULE, "main.py", "exec"), NAMESPACE)
reading_order = NAMESPACE["_reading_order"]
bidi_order = NAMESPACE["_bidi_order"]
order_ocr_words = NAMESPACE["_order_ocr_words"]


def row(text, x0, y0, x1, y1):
    return {"text": text, "bbox": [x0, y0, x1, y1]}


class ReadingOrderTests(unittest.TestCase):
    def test_arabic_line_is_right_to_left(self):
        rows = [row("الثاني", 10, 10, 80, 30), row("الأول", 100, 10, 170, 30)]
        result = reading_order(rows)
        self.assertEqual([item["text"] for item in result], ["الأول", "الثاني"])

    def test_english_line_is_left_to_right(self):
        rows = [row("world", 100, 10, 160, 30), row("Hello", 10, 10, 70, 30)]
        result = reading_order(rows)
        self.assertEqual([item["text"] for item in result], ["Hello", "world"])

    def test_mixed_arabic_line_preserves_latin_phrase_order(self):
        rows = [
            row("كلمة عربية", 10, 10, 45, 30),
            row("Hello", 50, 10, 90, 30),
            row("world", 95, 10, 135, 30),
            row("كلمة ثانية", 145, 10, 190, 30),
        ]
        result = reading_order(rows)
        self.assertEqual([item["text"] for item in result], [
            "كلمة ثانية", "Hello", "world", "كلمة عربية"
        ])

    def test_arabic_line_keeps_numeric_run_left_to_right(self):
        rows = [
            row("الثاني", 10, 10, 55, 30),
            row("123", 60, 10, 85, 30),
            row("الأول", 90, 10, 135, 30),
        ]
        self.assertEqual(
            [item["text"] for item in reading_order(rows)],
            ["الأول", "123", "الثاني"],
        )

    def test_neutral_punctuation_inherits_arabic_line_direction(self):
        rows = [
            row("الثاني", 10, 10, 55, 30),
            row("،", 60, 10, 65, 30),
            row("الأول", 70, 10, 115, 30),
        ]
        self.assertEqual(
            [item["text"] for item in reading_order(rows)],
            ["الأول", "،", "الثاني"],
        )

    def test_unicode_arabic_extended_letters_are_rtl(self):
        rows = [row(chr(0x08A1), 10, 10, 40, 30), row(chr(0x08A0), 50, 10, 80, 30)]
        self.assertEqual(
            [item["text"] for item in reading_order(rows)],
            [chr(0x08A0), chr(0x08A1)],
        )

    def test_line_edges_determine_arabic_base_direction_when_latin_is_longer(self):
        rows = [
            row("ك", 10, 10, 20, 30),
            row("Hello", 30, 10, 65, 30),
            row("wonderful", 70, 10, 125, 30),
            row("world", 130, 10, 165, 30),
            row("م", 170, 10, 180, 30),
        ]
        self.assertEqual(
            [item["text"] for item in reading_order(rows)],
            ["م", "Hello", "wonderful", "world", "ك"],
        )

    def test_mixed_arabic_word_boxes_preserve_latin_phrase_order(self):
        words = [
            (10, 10, 35, 25, 95, "كلمة عربية"),
            (45, 10, 75, 25, 95, "Hello"),
            (80, 10, 110, 25, 95, "world"),
            (120, 10, 155, 25, 95, "كلمة ثانية"),
        ]
        result = bidi_order(words, lambda item: item[5], lambda item: item[0])
        self.assertEqual([item[5] for item in result], [
            "كلمة ثانية", "Hello", "world", "كلمة عربية"
        ])

    def test_tesseract_word_order_preserves_embedded_latin_phrase(self):
        words = [
            (10, 10, 20, 15, 95, "كلمة"),
            (30, 10, 20, 15, 95, "Hello"),
            (55, 10, 25, 15, 95, "world"),
            (90, 10, 20, 15, 95, "ثانية"),
        ]
        result = order_ocr_words(words)
        self.assertEqual([item[5] for item in result], ["ثانية", "Hello", "world", "كلمة"])

    def test_tesseract_word_order_keeps_numbers_left_to_right(self):
        words = [
            (10, 10, 20, 15, 95, "الأول"),
            (40, 10, 20, 15, 95, "123"),
            (70, 10, 20, 15, 95, "الثاني"),
        ]
        result = order_ocr_words(words)
        self.assertEqual([item[5] for item in result], ["الثاني", "123", "الأول"])

    def test_arabic_two_column_page_reads_right_column_first(self):
        rows = [
            row("يسار أعلى", 10, 10, 100, 30),
            row("يسار أسفل", 10, 60, 100, 80),
            row("يمين أعلى", 250, 10, 340, 30),
            row("يمين أسفل", 250, 60, 340, 80),
        ]
        self.assertEqual(
            [item["text"] for item in reading_order(rows)],
            ["يمين أعلى", "يمين أسفل", "يسار أعلى", "يسار أسفل"],
        )

    def test_english_two_column_page_reads_left_column_first(self):
        rows = [
            row("Left top", 10, 10, 100, 30),
            row("Left bottom", 10, 60, 100, 80),
            row("Right top", 250, 10, 340, 30),
            row("Right bottom", 250, 60, 340, 80),
        ]
        self.assertEqual(
            [item["text"] for item in reading_order(rows)],
            ["Left top", "Left bottom", "Right top", "Right bottom"],
        )

    def test_spanning_title_is_not_dropped_when_columns_are_ambiguous(self):
        rows = [
            row("عنوان الصفحة", 10, 0, 340, 18),
            row("يسار أعلى", 10, 30, 100, 50),
            row("يسار أسفل", 10, 70, 100, 90),
            row("يمين أعلى", 250, 30, 340, 50),
            row("يمين أسفل", 250, 70, 340, 90),
        ]
        result = reading_order(rows)
        self.assertEqual(
            [item["text"] for item in result],
            ["عنوان الصفحة", "يمين أعلى", "يمين أسفل", "يسار أعلى", "يسار أسفل"],
        )

    def test_interstitial_spanning_heading_uses_conservative_line_order(self):
        rows = [
            row("يمين أعلى", 250, 10, 340, 30),
            row("يسار أعلى", 10, 10, 100, 30),
            row("عنوان فاصل", 10, 45, 340, 63),
            row("يسار أسفل", 10, 80, 100, 100),
            row("يمين أسفل", 250, 80, 340, 100),
        ]
        result = reading_order(rows)
        self.assertEqual(len(result), len(rows))
        self.assertCountEqual([item["text"] for item in result], [item["text"] for item in rows])

    def test_lines_are_ordered_top_to_bottom(self):
        rows = [row("السطر الثاني", 10, 60, 100, 80), row("السطر الأول", 10, 10, 100, 30)]
        result = reading_order(rows)
        self.assertEqual([item["text"] for item in result], ["السطر الأول", "السطر الثاني"])

    def test_empty_and_single_line_inputs(self):
        self.assertEqual(reading_order([]), [])
        item = row("اختبار", 0, 0, 40, 20)
        self.assertEqual(reading_order([item]), [item])



TABLE_TREE = ast.parse(SOURCE)
TABLE_FUNCTIONS = [
    node for node in TABLE_TREE.body
    if isinstance(node, ast.FunctionDef) and node.name in {"_group_positions", "_table_from_grid", "_normalize_line_angle", "_adaptive_threshold_block_size", "_detect_borderless_tables"}
]
TABLE_MODULE = ast.Module(body=TABLE_FUNCTIONS, type_ignores=[])
ast.fix_missing_locations(TABLE_MODULE)
TABLE_NAMESPACE = {"unicodedata": unicodedata}
exec(compile(TABLE_MODULE, "main.py", "exec"), TABLE_NAMESPACE)
group_positions = TABLE_NAMESPACE["_group_positions"]
table_from_grid = TABLE_NAMESPACE["_table_from_grid"]
normalize_line_angle = TABLE_NAMESPACE["_normalize_line_angle"]
adaptive_threshold_block_size = TABLE_NAMESPACE["_adaptive_threshold_block_size"]
detect_borderless_tables = TABLE_NAMESPACE["_detect_borderless_tables"]


class TableExtractionTests(unittest.TestCase):
    def test_group_positions_collapses_thick_rules(self):
        self.assertEqual(group_positions([10, 11, 12, 40, 41, 90]), [11, 40, 90])

    def test_arabic_table_cells_are_returned_right_to_left(self):
        lines = [
            {"text": "يمين", "bbox": [120, 10, 180, 30]},
            {"text": "يسار", "bbox": [20, 10, 80, 30]},
            {"text": "قيمة", "bbox": [20, 60, 80, 80]},
        ]
        table = table_from_grid([0, 0, 200, 100], [0, 100, 200], [0, 50, 100], lines)
        self.assertEqual(table["direction"], "rtl")
        self.assertEqual(table["rows"], [["يمين", "يسار"], ["", "قيمة"]])
        self.assertEqual(table["row_count"], 2)
        self.assertEqual(table["column_count"], 2)

    def test_borderless_arabic_table_detected_from_repeated_word_alignment(self):
        lines = []
        for y, left_value, right_value in [
            (20, "اسم الطالب", "الدرجة"),
            (55, "أحمد علي", "٩٥"),
            (90, "سارة محمد", "٩٨"),
        ]:
            lines.append({
                "text": left_value + "     " + right_value,
                "bbox": [20, y, 220, y + 14],
                "words": [
                    {"text": left_value.split()[0], "bbox": [20, y, 58, y + 14]},
                    {"text": left_value.split()[1], "bbox": [63, y, 102, y + 14]},
                    {"text": right_value, "bbox": [160, y, 205, y + 14]},
                ],
            })
        tables = detect_borderless_tables(lines, 300, 150)
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]["detection"], "text-alignment")
        self.assertEqual(tables[0]["row_count"], 3)
        self.assertEqual(tables[0]["column_count"], 2)
        self.assertEqual(tables[0]["direction"], "rtl")

    def test_borderless_table_requires_repeated_aligned_rows(self):
        lines = [
            {"text": "كلام عادي", "words": [
                {"text": "كلام", "bbox": [10, 10, 40, 24]},
                {"text": "عادي", "bbox": [48, 10, 80, 24]},
            ]},
            {"text": "سطر آخر", "words": [
                {"text": "سطر", "bbox": [10, 45, 40, 59]},
                {"text": "آخر", "bbox": [48, 45, 80, 59]},
            ]},
        ]
        self.assertEqual(detect_borderless_tables(lines, 200, 100), [])

    def test_english_table_cells_are_left_to_right(self):
        lines = [
            {"text": "Name", "bbox": [10, 10, 80, 30]},
            {"text": "Score", "bbox": [120, 10, 180, 30]},
        ]
        table = table_from_grid([0, 0, 200, 100], [0, 100, 200], [0, 50, 100], lines)
        self.assertEqual(table["direction"], "ltr")
        self.assertEqual(table["rows"][0], ["Name", "Score"])

    def test_grid_without_enough_rows_or_columns_is_ignored(self):
        self.assertIsNone(table_from_grid([0, 0, 100, 100], [0, 100], [0, 50, 100], []))


class ImagePreprocessingSafetyTests(unittest.TestCase):
    def test_angle_normalization_uses_shortest_orientation(self):
        self.assertEqual(normalize_line_angle(179), -1)
        self.assertEqual(normalize_line_angle(-179), 1)
        self.assertEqual(normalize_line_angle(8), 8)

    def test_tiny_images_skip_adaptive_table_threshold(self):
        self.assertIsNone(adaptive_threshold_block_size(20, 200))
        self.assertIsNone(adaptive_threshold_block_size(200, 30))

    def test_normal_images_use_valid_odd_threshold_block(self):
        self.assertEqual(adaptive_threshold_block_size(31, 31), 31)
        self.assertEqual(adaptive_threshold_block_size(1200, 800), 31)


class DeskewConservativeGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        deskew_node = next(
            node for node in TREE.body
            if isinstance(node, ast.FunctionDef) and node.name == "_deskew"
        )
        module = ast.Module(body=[deskew_node], type_ignores=[])
        ast.fix_missing_locations(module)

        class Cv2Stub:
            COLOR_BGR2GRAY = 1

            @staticmethod
            def cvtColor(image, code):
                return image

            @staticmethod
            def Canny(image, *args, **kwargs):
                return image

            @staticmethod
            def HoughLinesP(*args, **kwargs):
                return None

        namespace = {"np": type("NumpyStub", (), {"ndarray": object, "pi": 3.141592653589793}), "cv2": Cv2Stub()}
        exec(compile(module, "main.py", "exec"), namespace)
        cls.deskew = staticmethod(namespace["_deskew"])

    def test_tiny_image_is_returned_unchanged(self):
        class TinyImage:
            shape = (40, 200, 3)

        image = TinyImage()
        self.assertIs(self.deskew(image), image)

    def test_scan_without_detectable_lines_is_returned_unchanged(self):
        class NormalImage:
            shape = (200, 400, 3)

        image = NormalImage()
        self.assertIs(self.deskew(image), image)


class OcrModeTests(unittest.TestCase):
    def run_mode(self, mode):
        main_tree = ast.parse(SOURCE)
        hybrid = next(node for node in main_tree.body if isinstance(node, ast.FunctionDef) and node.name == "_hybrid")
        paddle_helper = next(node for node in main_tree.body if isinstance(node, ast.FunctionDef) and node.name == "_paddle_runtime_available")
        focus_crop = next(node for node in main_tree.body if isinstance(node, ast.FunctionDef) and node.name == "_document_focus_crop")
        routing_tree = ast.parse(pathlib.Path("ocr_routing.py").read_text(encoding="utf-8"))
        paddle_fallback_helper = next(node for node in routing_tree.body if isinstance(node, ast.FunctionDef) and node.name == "should_try_paddle_fallback")
        nuqta_route_helper = next(node for node in routing_tree.body if isinstance(node, ast.FunctionDef) and node.name == "should_route_nuqta")
        module = ast.Module(body=[paddle_helper, focus_crop, paddle_fallback_helper, nuqta_route_helper, hybrid], type_ignores=[])
        ast.fix_missing_locations(module)
        calls = []
        namespace = {
            "np": type("NumpyStub", (), {"ndarray": object}),
            "cv2": type("CV2FocusStub", (), {})(),
            "OCR_MODE": mode,
            "local_ocr_only_enabled": lambda: False,
            "PADDLE_OCR_OPT_IN": True,
            "importlib": type("ImportlibStub", (), {"util": type("UtilStub", (), {"find_spec": staticmethod(lambda name: True)})()})(),
            "_preprocess": lambda image: image,
            "_ocr_page_routing": lambda image, available: {"engine_plan": {"candidates": ["paddleocr", "tesseract"] if available else ["tesseract"]}, "tesseract_psm": 11, "preserve_strokes": True},
            "cv2": type("CV2Stub", (), {"COLOR_BGR2GRAY": 1, "COLOR_GRAY2BGR": 2, "ADAPTIVE_THRESH_GAUSSIAN_C": 3, "THRESH_BINARY": 4, "THRESH_OTSU": 5, "THRESH_BINARY_INV": 6, "cvtColor": staticmethod(lambda image, code: image), "adaptiveThreshold": staticmethod(lambda image, *args: image), "threshold": staticmethod(lambda image, *args: (0, image))})(),
            "_paddle": lambda image, language: (calls.append("paddle") or [], None),
            "_tesseract": lambda image, language, psm=11, **kwargs: (calls.append(("tesseract", kwargs.get("preserve_strokes"))) or [], None),
            "_dedupe": lambda rows: rows,
            "_reading_order": lambda rows: rows,
            "analyze_layout": lambda rows, width, height: {"lines": rows},
            "assess_ocr_quality": lambda rows, width, height, expected_arabic=True: {"score": 0.0, "review_recommended": True, "warnings": ["no_text_detected"]},
            "should_retry_ocr_quality": lambda assessment, timed_out=False: False,
            "_lang_pair": lambda language: ("ara+eng", "ar"),
            "select_ocr_candidate": lambda candidates, width, height, expected_arabic=True: ([], {"selected": "none", "scores": {}, "agreement": None, "review_recommended": True, "reason": "no_engine_returned_text", "score_type": "heuristic_review_signal_not_accuracy"}),
            "engine_capability_report": lambda statuses: statuses,
            "run_optional_ocr_worker": lambda *args, **kwargs: ([], "not_configured"),
            "OPTIONAL_OCR_ALL_PAGES": False,
            "NUQTA_OCR_URL": "",
            "NUQTA_OCR_API_KEY": "",
            "NUQTA_OCR_ALL_PAGES": False,
            "OPTIONAL_OCR_WORKER_TIMEOUT": 45,
            "SURYA_OCR_URL": "",
            "SURYA_OCR_API_KEY": "",
            "EASYOCR_OCR_URL": "",
            "EASYOCR_OCR_API_KEY": "",
            "PADDLEOCR_VL_URL": "",
            "analyze_text_style": lambda *args, **kwargs: None,
        }
        exec(compile(module, "main.py", "exec"), namespace)
        image = type("ImageStub", (), {"shape": (100, 200, 3)})()
        namespace["_hybrid"](image, "ara+eng")
        return calls

    def test_hybrid_runs_both_engines(self):
        self.assertEqual(self.run_mode("hybrid"), ["paddle", ("tesseract", True)])

    def test_paddle_mode_skips_tesseract(self):
        self.assertEqual(self.run_mode("paddleocr"), ["paddle"])

    def test_tesseract_mode_skips_paddle(self):
        self.assertEqual(self.run_mode("tesseract"), [("tesseract", True)])




class BrowserArabicOcrRegressionTests(unittest.TestCase):
    def test_browser_ocr_collapses_whitespace_with_real_regex(self):
        source = pathlib.Path("index.html").read_text(encoding="utf-8")
        self.assertIn(r'replace(/\s+/g," ")', source)
        self.assertNotIn(r'replace(/\\s+/g," ")', source)

    def test_browser_ocr_detects_arabic_unicode_ranges_for_rtl(self):
        source = pathlib.Path("index.html").read_text(encoding="utf-8")
        expected = r'[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]'
        self.assertGreaterEqual(source.count(expected), 2)
        self.assertNotIn(r'[\\u0600-\\u06ff', source)


class DocumentLayoutPreservationTests(unittest.TestCase):
    def test_text_without_geometry_is_preserved_and_marked_unclassified(self):
        from document_layout import analyze_layout

        lines = [
            {"text": "نص OCR بلا إحداثيات", "confidence": 91},
            {"text": "سطر محدد هندسياً", "bbox": [10, 40, 240, 70]},
        ]
        result = analyze_layout(lines, 300, 400)
        self.assertEqual(len(result["lines"]), 2)
        self.assertEqual(
            [item["text"] for item in result["lines"]],
            ["نص OCR بلا إحداثيات", "سطر محدد هندسياً"],
        )
        self.assertEqual(result["reading_order"], [1, 0])
        self.assertEqual(result["lines"][0]["region"], "unclassified")
        self.assertEqual(result["lines"][0]["reading_order"], 2)
        self.assertEqual(result["lines"][1]["reading_order"], 1)
        self.assertEqual(result["regions"]["unclassified"], 1)

    def test_invalid_geometry_does_not_drop_text_or_break_reading_order(self):
        from document_layout import analyze_layout

        lines = [
            {"text": "الأول", "bbox": [10, 10, 100, 30]},
            {"text": "صندوق معكوس", "bbox": [90, 60, 20, 40]},
            {"text": "الثاني", "bbox": [10, 80, 100, 100]},
        ]
        result = analyze_layout(lines, 300, 400)
        self.assertEqual(len(result["lines"]), 3)
        self.assertEqual(
            [item["text"] for item in result["lines"]],
            ["الأول", "صندوق معكوس", "الثاني"],
        )
        self.assertCountEqual(result["reading_order"], [0, 1, 2])
        self.assertEqual(result["lines"][1]["region"], "unclassified")
        self.assertEqual(result["regions"]["unclassified"], 1)

    def test_page_direction_includes_unlocated_arabic_ocr_text(self):
        from document_layout import analyze_layout

        lines = [
            {"text": "هذا نص عربي محفوظ دون صندوق"},
            {"text": "وهذا سطر عربي إضافي بلا إحداثيات"},
            {"text": "English located line", "bbox": [10, 40, 240, 70]},
        ]
        result = analyze_layout(lines, 300, 400)
        self.assertEqual(result["direction"], "rtl")
        self.assertEqual(result["lines"][0]["region"], "unclassified")
        self.assertEqual(result["lines"][1]["region"], "unclassified")
        self.assertEqual(result["lines"][2]["region"], "body")

if __name__ == "__main__":
    unittest.main()
