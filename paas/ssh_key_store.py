"""Prozesslokaler Speicher für den Fernet-Schlüssel der SSH-Credentials."""
import os
import threading
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured


class EncryptionKeyStore:
    def __init__(self):
        self._lock = threading.RLock()
        self._key = None

    def set_key(self, key):
        if isinstance(key, str):
            key = key.strip().encode("ascii")
        try:
            Fernet(key)
        except Exception as exc:
            raise ValueError("Ungültiger Fernet-Key. Erzeuge ihn mit Fernet.generate_key().") from exc
        with self._lock:
            self._key = key

    def get_key(self):
        with self._lock:
            if self._key is None:
                env_key = os.environ.get("SSH_KEY_ENCRYPTION_KEY")
                if env_key:
                    self.set_key(env_key)
                else:
                    raise ImproperlyConfigured(
                        "SSH_KEY_ENCRYPTION_KEY ist nicht geladen. "
                        "Der Schlüssel muss jedem Django-/Celery-Prozess bereitgestellt werden."
                    )
            return self._key

    def is_loaded(self):
        with self._lock:
            return self._key is not None

    def clear(self):
        with self._lock:
            self._key = None


encryption_key_store = EncryptionKeyStore()
