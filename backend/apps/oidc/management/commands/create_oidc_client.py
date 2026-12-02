import secrets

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
        # Defaults match the local dev GitLab (docker compose, profile "gitlab").
        redirect_uris = options["redirect_uri"] or [
            "http://localhost:8929/users/auth/openid_connect/callback",
        ]
        post_logout_redirect_uris = options["post_logout_redirect_uri"] or [
            "http://localhost:8929",
        ]

        generated = not options["client_secret"]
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
                "is_trusted": True,
            },
        )
        verb = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{verb} OIDC client: {client.name} ({client.client_id})"))
        self.stdout.write(f"Redirect URIs: {', '.join(redirect_uris)}")
        if generated:
            # Only a freshly generated secret is shown; a provided one is never logged.
            self.stdout.write(f"Generated client secret (store it as OIDC_CLIENT_SECRET): {client_secret}")
