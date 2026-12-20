import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

# The live benchmark is an opt-in network script; its production dependency
# (requests) is intentionally not part of the lightweight unit-test install.
# Supply only the module surface needed by these isolated api_post tests.
_requests_stub = types.ModuleType("requests")
_requests_stub.post = None
_requests_stub.get = None
with patch.dict(sys.modules, {"requests": _requests_stub}):
    from scripts import live_ocr_public_benchmark as benchmark


class LiveOcrBenchmarkObservabilityTests(unittest.TestCase):
    def test_structured_503_reason_is_preserved(self):
        class Response:
            status_code = 503
            text = json.dumps({
                "reason": "engine_timeout",
                "timed_out_engines": ["tesseract"],
            })

            def json(self):
                return json.loads(self.text)

        output = {"tests": []}
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "scan.jpg"
            image.write_bytes(b"test")
            with patch.object(benchmark.requests, "post", return_value=Response()), patch.object(benchmark, "BASE", "https://example.invalid"):
                result = benchmark.api_post(output, "nod_scan", "/api/ocr/image", image, "image/jpeg")

        self.assertIsNone(result)
        self.assertEqual(output["tests"][0]["status"], "failed")
        self.assertEqual(output["tests"][0]["failure_reason"], "engine_timeout")
        self.assertEqual(output["tests"][0]["timed_out_engines"], ["tesseract"])

    def test_http_failure_without_json_keeps_response_body(self):
        class Response:
            status_code = 503
            text = "service unavailable"

            def json(self):
                raise ValueError("not json")

        output = {"tests": []}
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "scan.jpg"
            image.write_bytes(b"test")
            with patch.object(benchmark.requests, "post", return_value=Response()), patch.object(benchmark, "BASE", "https://example.invalid"):
                result = benchmark.api_post(output, "nod_scan", "/api/ocr/image", image, "image/jpeg")

        self.assertIsNone(result)
        self.assertEqual(output["tests"][0]["status"], "failed")
        self.assertEqual(output["tests"][0]["response_body"], "service unavailable")


if __name__ == "__main__":
    unittest.main()
