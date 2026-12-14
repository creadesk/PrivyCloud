import ipaddress
import re
from datetime import timezone as dt_timezone

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtensionOID

from django.core.exceptions import ValidationError
from django.utils import timezone


PEM_CERT_PATTERN = re.compile(
    rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
    re.DOTALL,
)


def validate_tls_files(
    private_key_file,
    certificate_file,
    fullchain_file,
    target_ip,
):
    try:
        for file_obj in (
            private_key_file,
            certificate_file,
            fullchain_file,
        ):
            file_obj.seek(0)

        key_data = private_key_file.read()
        cert_data = certificate_file.read()
        chain_data = fullchain_file.read()

        key = serialization.load_pem_private_key(
            key_data,
            password=None,
        )

        cert = x509.load_pem_x509_certificate(cert_data)

        pem_blocks = PEM_CERT_PATTERN.findall(chain_data)

        if not pem_blocks:
            raise ValidationError(
                "Die Fullchain enthält keine gültigen PEM-Zertifikate."
            )

        chain_certs = [
            x509.load_pem_x509_certificate(block)
            for block in pem_blocks
        ]

        if chain_certs[0].fingerprint(
            cert.signature_hash_algorithm
        ) != cert.fingerprint(cert.signature_hash_algorithm):
            raise ValidationError(
                "Die Fullchain beginnt nicht mit dem Serverzertifikat."
            )

        key_public = key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )

        cert_public = cert.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )

        if key_public != cert_public:
            raise ValidationError(
                "Private Key und Serverzertifikat passen nicht zusammen."
            )

        target = ipaddress.ip_address(target_ip)

        san = cert.extensions.get_extension_for_oid(
            ExtensionOID.SUBJECT_ALTERNATIVE_NAME
        ).value

        valid_ips = san.get_values_for_type(x509.IPAddress)

        if target not in valid_ips:
            raise ValidationError(
                f"Die Ziel-IP {target_ip} fehlt im IP-SAN des Zertifikats."
            )

        now = timezone.now()

        not_before = cert.not_valid_before_utc
        not_after = cert.not_valid_after_utc

        if now < not_before or now >= not_after:
            raise ValidationError(
                "Das Serverzertifikat ist nicht aktuell gültig."
            )

        # Prüft die Reihenfolge der Zertifikate anhand von Issuer/Subject.
        # Das ist noch keine kryptografische Prüfung der Signaturen.
        for current_cert, issuer_cert in zip(
            chain_certs,
            chain_certs[1:],
        ):
            if current_cert.issuer != issuer_cert.subject:
                raise ValidationError(
                    "Die Reihenfolge der Zertifikate in der Fullchain ist ungültig."
                )

        return True

    except ValidationError:
        raise

    except Exception as exc:
        raise ValidationError(
            f"Zertifikatsvalidierung fehlgeschlagen: {exc}"
        ) from exc

    finally:
        for file_obj in (
            private_key_file,
            certificate_file,
            fullchain_file,
        ):
            try:
                file_obj.seek(0)
            except Exception:
                pass