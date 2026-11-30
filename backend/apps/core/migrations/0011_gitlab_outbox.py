# Generated migration for GitLabOutbox model
from django.db import migrations, models
import uuid


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0010_projectmember_updated_at"),
    ]

    operations = [
        migrations.CreateModel(
            name="GitLabOutbox",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, primary_key=True, serialize=False)),
                ("event_type", models.CharField(choices=[("create_user", "create_user"), ("update_user", "update_user"), ("block_user", "block_user"), ("unblock_user", "unblock_user"), ("update_membership", "update_membership"), ("create_repo", "create_repo"), ("update_repo", "update_repo"), ("archive_repo", "archive_repo")], max_length=50)),
                ("payload", models.JSONField()),
                ("status", models.CharField(choices=[("pending", "pending"), ("processing", "processing"), ("completed", "completed"), ("failed", "failed"), ("dead_letter", "dead_letter")], default="pending", max_length=20)),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("max_attempts", models.PositiveIntegerField(default=5)),
                ("last_error", models.TextField(blank=True, default="")),
                ("next_retry_at", models.DateTimeField(blank=True, null=True)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "gitlab_outbox",
                "ordering": ["created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="gitlaboutbox",
            index=models.Index(fields=["status", "next_retry_at"], name="core_gitlab_status_next__a1b2c3_idx"),
        ),
        migrations.AddIndex(
            model_name="gitlaboutbox",
            index=models.Index(fields=["event_type", "status"], name="core_gitlab_event_type__d4e5f6_idx"),
        ),
    ]