import unittest
from deployment_config import validate_cors_origins
class DeploymentConfigTests(unittest.TestCase):
    def test_production_requires_explicit_origin(self):
        with self.assertRaises(ValueError): validate_cors_origins("production",["*"])
    def test_production_accepts_https_origin(self):
        self.assertEqual(validate_cors_origins("production",["https://example.com/"]),["https://example.com"])
    def test_production_rejects_remote_http(self):
        with self.assertRaises(ValueError): validate_cors_origins("production",["http://example.com"])
    def test_development_allows_wildcard(self):
        self.assertEqual(validate_cors_origins("development",["*"]),["*"])
if __name__=="__main__": unittest.main()
