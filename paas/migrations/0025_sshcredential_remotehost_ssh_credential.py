# Generated for reusable, encrypted SSH credentials.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("paas", "0024_remotehost_openbao_secret_path_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="SSHCredential",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100, unique=True)),
                ("port", models.PositiveIntegerField(default=22)),
                ("username", models.CharField(max_length=100)),
                ("encrypted_private_key", models.TextField(editable=False)),
                ("public_key", models.TextField(blank=True)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "SSH-Credential",
                "verbose_name_plural": "SSH-Credentials",
                "ordering": ["name"],
            },
        ),
        migrations.AlterField(
            model_name="remotehost",
            name="ssh_auth_method",
            field=models.CharField(
                choices=[
                    ("ssh_config", "SSH-Konfiguration (~/.ssh/config)"),
                    ("openbao", "OpenBAO"),
                    ("ssh_keys_in_db", "SSH-Key in Datenbank"),
                ],
                default="ssh_config",
                help_text="Legt fest, wie die SSH-Anmeldung erfolgt.",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="remotehost",
            name="ssh_credential",
            field=models.ForeignKey(
                blank=True,
                help_text="Gemeinsam nutzbares SSH-Credential für diesen Host.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="remote_hosts",
                to="paas.sshcredential",
            ),
        ),
    ]
