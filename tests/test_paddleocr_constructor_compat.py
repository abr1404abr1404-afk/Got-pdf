import sys
import types
import unittest
from unittest.mock import patch

import main


class PaddleOcrConstructorCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.original_instances = dict(main._paddle_instances)
        main._paddle_instances.clear()

    def tearDown(self):
        main._paddle_instances.clear()
        main._paddle_instances.update(self.original_instances)

    def test_paddleocr_3_constructor_does_not_receive_legacy_show_log(self):
        captured = {}

        class PaddleOCR:
            def __init__(
                self, lang, device="cpu",
                use_doc_orientation_classify=True,
                use_doc_unwarping=True,
                use_textline_orientation=False,
            ):
                captured.update(locals())

        with patch.dict(sys.modules, {"paddleocr": types.SimpleNamespace(PaddleOCR=PaddleOCR)}):
            engine = main._get_paddle("ara")

        self.assertIsInstance(engine, PaddleOCR)
        self.assertEqual(captured["lang"], "ar")
        self.assertEqual(captured["device"], "cpu")
        self.assertTrue(captured["use_textline_orientation"])
        self.assertNotIn("show_log", captured)

    def test_paddleocr_2_constructor_receives_only_legacy_options(self):
        captured = {}

        class PaddleOCR:
            def __init__(self, lang, use_angle_cls=False, show_log=True, use_gpu=True):
                captured.update(locals())

        with patch.dict(sys.modules, {"paddleocr": types.SimpleNamespace(PaddleOCR=PaddleOCR)}):
            engine = main._get_paddle("ara")

        self.assertIsInstance(engine, PaddleOCR)
        self.assertEqual(captured["lang"], "ar")
        self.assertTrue(captured["use_angle_cls"])
        self.assertFalse(captured["show_log"])
        self.assertFalse(captured["use_gpu"])


if __name__ == "__main__":
    unittest.main()
