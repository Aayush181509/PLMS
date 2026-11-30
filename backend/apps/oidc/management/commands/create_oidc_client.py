import secrets
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.oidc.models import OIDCClient


class Command(BaseCommand):
    help = "Create or update an OIDC client for GitLab (or other relying parties)."

    def add_arguments(self, parser):
        parser.add_argument("--name", default="GitLab", help="Client display name")
        parser.add_argument("--client-id", default="gitlab", help="Client ID")
        parser.add_argument("--client-secret", help="Client secret (auto-generated if not provided)")
        parser.add_argument("--redirect-uri", action="append", help="Redirect URI (can be specified multiple times)")
        parser.add_argument("--post-logout-redirect-uri", action="append", help="Post-logout redirect URI")

    def handle(self, *args, **options):
        name = options["name"]
        client_id = options["client_id"]
        client_secret = options["client_secret"] or secrets.token_urlsafe(32)
        redirect_uris = options["redirect_uri"] or [
            "http://gitlab.localtest.me:8929/users/auth/openid_connect/callback",
            "http://gitlab:8929/users/auth/openid_connect/callback",
        ]
        post_logout_redirect_uris = options["post_logout_redirect_uri"] or [
            "http://gitlab.localtest.me:8929",
            "http://gitlab:8929",
        ]

        client, created = OIDCClient.objects.update_or_create(
            client_id=client_id,
            defaults={
                "name": name,
                "client_secret": client_secret,
                "redirect_uris": redirect_uris,
                "post_logout_redirect_uris": post_logout_redirect_uris,
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "scope": "openid profile email",
                "is_active": True,
            },
        )

        if created:
            self.stdout.write(self.style.SUCCESS(f"Created OIDC client: {client.name} ({client.client_id})"))
        else:
            self.stdout.write(self.style.SUCCESS(f"Updated OIDC client: {client.name} ({client.client_id})"))

        self.stdout.write(f"Client Secret: {client_secret}")
        self.stdout.write(f"Redirect URIs: {', '.join(redirect_uris)}")
        self.stdout.write(f"Post-Logout Redirect URIs: {', '.join(post_logout_redirect_uris)}")
        self.stdout.write("")
        self.stdout.write("Add to GitLab's GITLAB_OMNIBUS_CONFIG:")
        self.stdout.write(f"  gitlab_rails['omniauth_providers'] = [")
        self.stdout.write(f"    {{")
        self.stdout.write(f"      'name' => 'openid_connect',")
        self.stdout.write(f"      'label' => 'PLMS',")
        self.stdout.write(f"      'args' => {{")
        self.stdout.write(f"        'client_id' => '{client_id}',")
        self.stdout.write(f"        'client_secret' => '{client_secret}',")
        self.stdout.write(f"        'issuer' => '{settings.OIDC_ISSUER_URL or 'http://localhost:8000'}',")
        self.stdout.write(f"        'discovery' => true,")
        self.stdout.write(f"        'scope' => ['openid', 'profile', 'email'],")
        self.stdout.write(f"        'client_options' => {{")
        self.stdout.write(f"          'identifier' => '{client_id}',")
        self.stdout.write(f"          'secret' => '{client_secret}',")
        self.stdout.write(f"          'redirect_uri' => '{redirect_uris[0]}',")
        self.stdout.write(f"        }},")
        self.stdout.write(f"        'send_scope_to_token_endpoint' => 'client_id',")
        self.stdout.write(f"        'pkce' => true,")
        self.stdout.write(f"      }}")
        self.stdout.write(f"    }}")
        self.stdout.write(f"  ]")