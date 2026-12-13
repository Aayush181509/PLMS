"""Tests must never reach a real GitLab, even inside a container that has the live token."""
import requests
from django.conf import settings
from django.test import SimpleTestCase


class NoNetworkInTestsTest(SimpleTestCase):
    def test_gitlab_settings_are_neutralised(self):
        self.assertEqual(settings.GITLAB_SYNC_TOKEN, "")
        self.assertTrue(settings.GITLAB_URL.endswith(".invalid"))

    def test_http_requests_are_refused(self):
        with self.assertRaises(RuntimeError):
            requests.Session().request("GET", "http://example.com")
        with self.assertRaises(RuntimeError):
            requests.get("http://example.com")

    def test_parallel_workers_refuse_http_too(self):
        # A spawned worker does not inherit the runner's patch; Django runs the
        # suite's process_setup in it, which must install the same guard.
        import subprocess
        import sys
        from pathlib import Path
        code = ("import requests\n"
                "from config.test_runner import NoNetworkTestRunner as R\n"
                "R.parallel_test_suite.process_setup()\n"
                "requests.get('http://gitlab.invalid')\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=Path(settings.BASE_DIR),
                             capture_output=True, text=True, timeout=60)
        self.assertIn("Network access is disabled", out.stderr)
