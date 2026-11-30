"""
Tests for apps.auth.api._client_ip preferring nginx's trustworthy
X-Real-IP header over REMOTE_ADDR (which, behind the nginx proxy, would
otherwise just be the proxy's own container IP).
"""
from django.test import RequestFactory, TestCase, override_settings

from apps.auth.api import _client_ip


class ClientIpTest(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    @override_settings(TRUSTED_PROXIES=["172.18.0.3"])
    def test_uses_x_real_ip_when_trusted_proxy(self):
        request = self.factory.get("/api/auth/login")
        request.META["HTTP_X_REAL_IP"] = "203.0.113.5"
        request.META["REMOTE_ADDR"] = "172.18.0.3"
        self.assertEqual(_client_ip(request), "203.0.113.5")

    def test_ignores_x_real_ip_when_untrusted(self):
        request = self.factory.get("/api/auth/login")
        request.META["HTTP_X_REAL_IP"] = "203.0.113.5"
        request.META["REMOTE_ADDR"] = "172.18.0.3"
        self.assertEqual(_client_ip(request), "172.18.0.3")

    def test_falls_back_to_remote_addr_when_absent(self):
        request = self.factory.get("/api/auth/login")
        request.META.pop("HTTP_X_REAL_IP", None)
        request.META["REMOTE_ADDR"] = "172.18.0.3"
        self.assertEqual(_client_ip(request), "172.18.0.3")
