from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0005_milestonesummary"),
    ]

    operations = [
        migrations.AddField(
            model_name="organization",
            name="is_revoked",
            field=models.BooleanField(default=False),
        ),
    ]
