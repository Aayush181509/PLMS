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
