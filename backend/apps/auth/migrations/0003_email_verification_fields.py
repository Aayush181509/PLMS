# Generated manually — email verification fields on Identity

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("auth", "0002_identity_invite_token_identity_invite_token_expires_at_identity_is_active"),
    ]

    operations = [
        migrations.AlterField(
            model_name="identity",
            name="email_verified",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="identity",
            name="email_verification_token",
            field=models.CharField(
                blank=True,
                db_index=True,
                max_length=64,
                null=True,
                unique=True,
            ),
        ),
        migrations.AddField(
            model_name="identity",
            name="email_verification_expires_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
