"""Fernet-Verschlüsselung für SSH-Private-Keys."""
from cryptography.fernet import Fernet, InvalidToken
from .ssh_key_store import encryption_key_store


def generate_encryption_key() -> str:
    return Fernet.generate_key().decode("ascii")


def encrypt_private_key(private_key: str) -> str:
    if not private_key or not private_key.strip():
        raise ValueError("Private Key darf nicht leer sein.")
    return Fernet(encryption_key_store.get_key()).encrypt(private_key.encode("utf-8")).decode("ascii")


def decrypt_private_key(ciphertext: str) -> str:
    try:
        return Fernet(encryption_key_store.get_key()).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Private Key kann nicht entschlüsselt werden (falscher Schlüssel oder beschädigte Daten).") from exc
