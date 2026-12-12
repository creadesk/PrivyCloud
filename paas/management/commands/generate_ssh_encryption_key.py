from django.core.management.base import BaseCommand
from paas.ssh_crypto import generate_encryption_key


class Command(BaseCommand):
    help = "Erzeugt einen Fernet-Key für die Verschlüsselung der SSH-Credentials."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(generate_encryption_key()))
        self.stdout.write(self.style.WARNING("Diesen Key sicher sichern und als SSH_KEY_ENCRYPTION_KEY an Django und Celery übergeben."))
