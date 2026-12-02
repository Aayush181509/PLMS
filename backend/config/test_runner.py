"""Test runner that forbids outgoing HTTP so no test can reach a real GitLab."""
from unittest.mock import patch

from django.test.runner import DiscoverRunner


def _refuse(*args, **kwargs):
    raise RuntimeError("Network access is disabled in tests; use FakeGitLabClient or patch requests.")


class NoNetworkTestRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        # Tests that exercise GitLabClient patch Session.request themselves.
        self._network_guard = patch("requests.Session.request", _refuse)
        self._network_guard.start()

    def teardown_test_environment(self, **kwargs):
        self._network_guard.stop()
        super().teardown_test_environment(**kwargs)
