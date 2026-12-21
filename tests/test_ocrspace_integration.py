import unittest
from unittest.mock import Mock, patch

import numpy as np

import main


class OCRSpaceFallbackTests(unittest.TestCase):
    def setUp(self):
        self.image = np.full((240, 320, 3), 255, dtype=np.uint8)

    @patch.object(main, "OCRSPACE_API_KEY", "test-api-key")
    @patch.object(main.httpx, "Client")
    def test_parses_arabic_overlay_and_preserves_word_boxes(self, client_factory):
        response = Mock()
        response.json.return_value = {
            "OCRExitCode": 1,
            "IsErroredOnProcessing": False,
            "ParsedResults": [{
                "ParsedText": "مرحبا بالعالم",
                "TextOverlay": {
                    "Lines": [{
                        "LineText": "مرحبا بالعالم",
                        "Words": [
                            {"WordText": "مرحبا", "Left": 12, "Top": 20, "Width": 42, "Height": 18},
                            {"WordText": "بالعالم", "Left": 58, "Top": 20, "Width": 55, "Height": 18},
                        ],
                    }]
                },
            }],
        }
        client = client_factory.return_value.__enter__.return_value
        client.post.return_value = response

        rows, error = main._ocrspace(self.image, "ara")

        self.assertIsNone(error)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["text"], "مرحبا بالعالم")
        self.assertEqual(rows[0]["engine"], "ocrspace")
        self.assertEqual(rows[0]["bbox"], [12, 20, 113, 38])
        self.assertEqual(rows[0]["words"][0]["bbox"], [12, 20, 54, 38])
        kwargs = client.post.call_args.kwargs
        self.assertEqual(kwargs["headers"]["apikey"], "test-api-key")
        self.assertEqual(kwargs["data"]["language"], "auto")
        self.assertEqual(kwargs["data"]["OCREngine"], "2")
        self.assertLessEqual(len(kwargs["files"]["file"][1]), main.OCRSPACE_MAX_FILE_BYTES)

    @patch.object(main, "OCRSPACE_API_KEY", "test-api-key")
    @patch.object(main.httpx, "Client")
    def test_uses_plain_parsed_text_when_overlay_is_missing(self, client_factory):
        response = Mock()
        response.json.return_value = {
            "OCRExitCode": 1,
            "IsErroredOnProcessing": False,
            "ParsedResults": [{
                "ParsedText": "السطر الأول\nالسطر الثاني",
                "TextOverlay": None,
            }],
        }
        client_factory.return_value.__enter__.return_value.post.return_value = response

        rows, error = main._ocrspace(self.image, "ara+eng")

        self.assertIsNone(error)
        self.assertEqual([row["text"] for row in rows], ["السطر الأول", "السطر الثاني"])
        self.assertEqual(rows[0]["engine"], "ocrspace")
        self.assertNotIn("bbox", rows[0])
        self.assertEqual(
            client_factory.return_value.__enter__.return_value.post.call_args.kwargs["data"]["language"],
            "auto",
        )

    @patch.object(main, "OCRSPACE_API_KEY", "")
    def test_refuses_to_call_provider_without_api_key(self):
        rows, error = main._ocrspace(self.image, "ara")

        self.assertEqual(rows, [])
        self.assertIn("not configured", error)

    @patch.object(main, "OCRSPACE_API_KEY", "test-api-key")
    @patch.object(main.httpx, "Client")
    def test_returns_provider_error_when_no_text_was_parsed(self, client_factory):
        response = Mock()
        response.json.return_value = {
            "OCRExitCode": 3,
            "IsErroredOnProcessing": True,
            "ErrorMessage": "No text found",
            "ParsedResults": [],
        }
        client_factory.return_value.__enter__.return_value.post.return_value = response

        rows, error = main._ocrspace(self.image, "ara")

        self.assertEqual(rows, [])
        self.assertIn("No text found", error)


if __name__ == "__main__":
    unittest.main()
