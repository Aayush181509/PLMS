# Generated manually — invite-flow fields on Identity

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("auth", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="identity",
            name="is_active",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="identity",
            name="invite_token",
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
            name="invite_token_expires_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
