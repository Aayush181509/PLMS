"""
Tests for the refresh-token cookie's Secure flag being controlled by the
dedicated COOKIE_SECURE setting, independent of DEBUG.
"""
from django.test import TestCase, override_settings

REFRESH_COOKIE_KEY = "plms_refresh_token"


class RefreshCookieSecureFlagTest(TestCase):
    def _register(self, email):
        return self.client.post(
            "/api/auth/register",
            data={"email": email, "password": "SuperSecret123!", "role": "student"},
            content_type="application/json",
        )

    @override_settings(COOKIE_SECURE=False)
    def test_refresh_cookie_not_secure_when_disabled(self):
        response = self._register("cookie-test-insecure@example.com")
        self.assertEqual(response.status_code, 200)
        cookie = response.cookies[REFRESH_COOKIE_KEY]
        self.assertFalse(cookie["secure"])

    @override_settings(COOKIE_SECURE=True)
    def test_refresh_cookie_secure_when_enabled(self):
        response = self._register("cookie-test-secure@example.com")
        self.assertEqual(response.status_code, 200)
        cookie = response.cookies[REFRESH_COOKIE_KEY]
        self.assertTrue(cookie["secure"])
