import unittest

from ocr_execution_policy import local_ocr_only_enabled


class LocalOcrExecutionPolicyTests(unittest.TestCase):
    def test_local_only_is_the_default(self):
        self.assertTrue(local_ocr_only_enabled(None))

    def test_explicit_true_values_enable_local_only(self):
        for value in (True, "true", "1", "yes", "on"):
            self.assertTrue(local_ocr_only_enabled(value))

    def test_explicit_false_values_allow_configured_remote_engines(self):
        for value in (False, "false", "0", "no", "off"):
            self.assertFalse(local_ocr_only_enabled(value))

    def test_invalid_values_fail_closed_to_local_only(self):
        self.assertTrue(local_ocr_only_enabled("unexpected"))


if __name__ == "__main__":
    unittest.main()
