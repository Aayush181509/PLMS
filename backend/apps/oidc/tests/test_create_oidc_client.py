from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.oidc.models import OIDCClient

CB = "https://git.kingscollege.edu.np/users/auth/openid_connect/callback"


class CreateOidcClientTest(TestCase):
    def _run(self, *args):
        out = StringIO()
        call_command("create_oidc_client", *args, stdout=out)
        return out.getvalue()

    def test_provided_secret_is_not_printed_and_client_is_trusted(self):
        out = self._run("--client-secret", "do-not-log-me", "--redirect-uri", CB,
                        "--post-logout-redirect-uri", "https://git.kingscollege.edu.np")
        self.assertNotIn("do-not-log-me", out)
        client = OIDCClient.objects.get(client_id="gitlab")
        self.assertTrue(client.is_trusted)
        self.assertEqual(client.redirect_uris, [CB])
        self.assertEqual(client.client_secret, "do-not-log-me")

    def test_rerun_updates_instead_of_duplicating(self):
        self._run("--client-secret", "a", "--redirect-uri", CB)
        self._run("--client-secret", "b", "--redirect-uri", CB)
        self.assertEqual(OIDCClient.objects.filter(client_id="gitlab").count(), 1)
        self.assertEqual(OIDCClient.objects.get(client_id="gitlab").client_secret, "b")

    def test_generated_secret_is_printed_once(self):
        out = self._run("--redirect-uri", CB)
        secret = OIDCClient.objects.get(client_id="gitlab").client_secret
        self.assertIn(secret, out)
