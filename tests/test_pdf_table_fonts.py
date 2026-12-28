"""Tests for the allowlisted local table fonts."""
import unittest
from unittest.mock import patch

import fitz

from pdf_table_fonts import resolve_table_font


class TableFontRegistryTests(unittest.TestCase):
    def test_rejects_arbitrary_font_paths(self):
        with self.assertRaisesRegex(ValueError, "allowlist"):
            resolve_table_font("/tmp/untrusted.ttf", "hello")

    def test_rejects_missing_glyph_coverage(self):
        fake_font = type("Font", (), {"has_glyph": lambda self, codepoint: 0})()
        with patch("pdf_table_fonts.os.path.isfile", return_value=True), patch(
            "pdf_table_fonts.fitz.Font", return_value=fake_font
        ):
            with self.assertRaisesRegex(ValueError, "covers every"):
                resolve_table_font("noto-naskh-arabic", "A")

    def test_uses_only_allowlisted_local_file(self):
        fake_font = type("Font", (), {"has_glyph": lambda self, codepoint: 1})()
        with patch("pdf_table_fonts.os.path.isfile", return_value=True), patch(
            "pdf_table_fonts.fitz.Font", return_value=fake_font
        ):
            path = resolve_table_font("noto-naskh-arabic", "مرحبا")
        self.assertTrue(path.startswith("/usr/share/fonts/"))
