
import io
import ipaddress

from datetime import datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace
from unittest import TestCase

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from paas.tls.forms import TLSUploadForm
from paas.tls.models import (
    ProvisionTLS,
    ProvisionTLSService,
    tls_upload_path,
)
from paas.tls.nginx import build_nginx_config
from paas.tls.services import get_available_services
from paas.tls.validators import validate_tls_files


# ================================================================
# Test-Hilfsfunktionen
# ================================================================

TEST_IP = "192.168.1.113"


def create_test_certificate(
    common_name="PrivyCloud Test",
    ip_address=TEST_IP,
    expired=False,
):
    """
    Erzeugt ein selbstsigniertes Testzertifikat inklusive Private Key.

    Rückgabe:
        key_pem, certificate_pem
    """

    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    subject = issuer = x509.Name([
        x509.NameAttribute(
            NameOID.COMMON_NAME,
            common_name,
        ),
        x509.NameAttribute(
            NameOID.ORGANIZATION_NAME,
            "PrivyCloud Tests",
        ),
    ])

    now = datetime.now(dt_timezone.utc)

    if expired:
        not_before = now - timedelta(days=10)
        not_after = now - timedelta(days=1)
    else:
        not_before = now - timedelta(days=1)
        not_after = now + timedelta(days=30)

    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(
            not_before.replace(tzinfo=None)
        )
        .not_valid_after(
            not_after.replace(tzinfo=None)
        )
        .add_extension(
            x509.SubjectAlternativeName([
                x509.IPAddress(
                    ipaddress.ip_address(ip_address)
                ),
            ]),
            critical=False,
        )
        .sign(
            private_key,
            hashes.SHA256(),
        )
    )

    key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )

    certificate_pem = certificate.public_bytes(
        serialization.Encoding.PEM,
    )

    return key_pem, certificate_pem


def create_test_files(
    ip_address=TEST_IP,
    expired=False,
):
    """
    Erzeugt einen zusammenpassenden Private Key,
    ein Serverzertifikat und eine Fullchain.
    """

    key_pem, cert_pem = create_test_certificate(
        ip_address=ip_address,
        expired=expired,
    )

    return key_pem, cert_pem, cert_pem


def uploaded_file(name, content):
    return SimpleUploadedFile(
        name,
        content,
        content_type="application/x-pem-file",
    )


# ================================================================
# validators.py
# ================================================================

class ValidateTLSFilesTests(TestCase):

    def setUp(self):
        (
            self.key_pem,
            self.cert_pem,
            self.chain_pem,
        ) = create_test_files()

    def make_files(
        self,
        key=None,
        cert=None,
        chain=None,
    ):
        return (
            io.BytesIO(key if key is not None else self.key_pem),
            io.BytesIO(cert if cert is not None else self.cert_pem),
            io.BytesIO(chain if chain is not None else self.chain_pem),
        )

    def test_valid_certificate_is_accepted(self):
        files = self.make_files()

        result = validate_tls_files(
            *files,
            TEST_IP,
        )

        self.assertTrue(result)

    def test_files_are_rewound_after_validation(self):
        files = self.make_files()

        validate_tls_files(
            *files,
            TEST_IP,
        )

        for file_obj in files:
            self.assertEqual(file_obj.tell(), 0)

    def test_wrong_private_key_is_rejected(self):

        wrong_key, _ = create_test_certificate()

        files = self.make_files(
            key=wrong_key,
        )

        with self.assertRaises(ValidationError) as context:
            validate_tls_files(
                *files,
                TEST_IP,
            )

        self.assertIn(
            "passen nicht zusammen",
            str(context.exception),
        )

    def test_wrong_ip_san_is_rejected(self):
        # Eigenen Private Key und passendes Zertifikat erzeugen.
        key, cert = create_test_certificate(
            ip_address="10.0.0.1",
        )

        files = self.make_files(
            key=key,
            cert=cert,
            chain=cert,
        )

        with self.assertRaises(ValidationError) as context:
            validate_tls_files(
                *files,
                TEST_IP,
            )

        self.assertIn(
            "IP-SAN",
            str(context.exception),
        )

    def test_expired_certificate_is_rejected(self):

        key, cert, chain = create_test_files(
            expired=True,
        )

        files = self.make_files(
            key=key,
            cert=cert,
            chain=chain,
        )

        with self.assertRaises(ValidationError) as context:
            validate_tls_files(
                *files,
                TEST_IP,
            )

        self.assertIn(
            "nicht aktuell gültig",
            str(context.exception),
        )

    def test_fullchain_without_certificate_is_rejected(self):

        files = self.make_files(
            chain=b"kein gueltiges PEM-Zertifikat",
        )

        with self.assertRaises(ValidationError) as context:
            validate_tls_files(
                *files,
                TEST_IP,
            )

        self.assertIn(
            "Fullchain",
            str(context.exception),
        )

    def test_fullchain_must_start_with_server_certificate(self):

        _, other_cert = create_test_certificate(
            common_name="Andere Zertifikatsstelle",
        )

        files = self.make_files(
            chain=other_cert,
        )

        with self.assertRaises(ValidationError) as context:
            validate_tls_files(
                *files,
                TEST_IP,
            )

        self.assertIn(
            "beginnt nicht mit dem Serverzertifikat",
            str(context.exception),
        )

    def test_invalid_fullchain_order_is_rejected(self):

        _, other_cert = create_test_certificate(
            common_name="Andere Zertifikatsstelle",
        )

        chain = self.cert_pem + other_cert

        files = self.make_files(
            chain=chain,
        )

        with self.assertRaises(ValidationError) as context:
            validate_tls_files(
                *files,
                TEST_IP,
            )

        self.assertIn(
            "Reihenfolge",
            str(context.exception),
        )

    def test_invalid_private_key_is_rejected(self):

        files = self.make_files(
            key=b"ungueltiger private key",
        )

        with self.assertRaises(ValidationError):
            validate_tls_files(
                *files,
                TEST_IP,
            )

    def test_invalid_ip_address_is_rejected(self):

        files = self.make_files()

        with self.assertRaises(ValidationError):
            validate_tls_files(
                *files,
                "keine-ip-adresse",
            )


# ================================================================
# forms.py
# ================================================================

class TLSUploadFormTests(TestCase):

    def setUp(self):
        (
            self.key_pem,
            self.cert_pem,
            self.chain_pem,
        ) = create_test_files()

    def valid_form_data(self):

        return {
            "web": True,
            "api": False,
            "api2": False,
        }

    def valid_form_files(self):

        return {
            "private_key": uploaded_file(
                "server.key.pem",
                self.key_pem,
            ),
            "server_certificate": uploaded_file(
                "server.cert.pem",
                self.cert_pem,
            ),
            "fullchain_certificate": uploaded_file(
                "fullchain.cert.pem",
                self.chain_pem,
            ),
        }

    def test_valid_upload_form(self):

        form = TLSUploadForm(
            data=self.valid_form_data(),
            files=self.valid_form_files(),
            target_ip=TEST_IP,
        )

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

    def test_at_least_one_service_must_be_selected(self):

        data = {
            "web": False,
            "api": False,
            "api2": False,
        }

        form = TLSUploadForm(
            data=data,
            files=self.valid_form_files(),
            target_ip=TEST_IP,
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "__all__",
            form.errors,
        )

        self.assertIn(
            "Mindestens einen Dienst auswählen.",
            str(form.errors),
        )

    def test_missing_private_key_is_rejected(self):

        files = self.valid_form_files()
        files.pop("private_key")

        form = TLSUploadForm(
            data=self.valid_form_data(),
            files=files,
            target_ip=TEST_IP,
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "private_key",
            form.errors,
        )

    def test_missing_server_certificate_is_rejected(self):

        files = self.valid_form_files()
        files.pop("server_certificate")

        form = TLSUploadForm(
            data=self.valid_form_data(),
            files=files,
            target_ip=TEST_IP,
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "server_certificate",
            form.errors,
        )

    def test_missing_fullchain_is_rejected(self):

        files = self.valid_form_files()
        files.pop("fullchain_certificate")

        form = TLSUploadForm(
            data=self.valid_form_data(),
            files=files,
            target_ip=TEST_IP,
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "fullchain_certificate",
            form.errors,
        )

    def test_wrong_target_ip_is_rejected(self):

        form = TLSUploadForm(
            data=self.valid_form_data(),
            files=self.valid_form_files(),
            target_ip="10.0.0.1",
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "IP-SAN",
            str(form.errors),
        )

    def test_invalid_certificate_is_rejected(self):

        files = self.valid_form_files()

        files["private_key"] = uploaded_file(
            "server.key.pem",
            b"ungueltiger key",
        )

        form = TLSUploadForm(
            data=self.valid_form_data(),
            files=files,
            target_ip=TEST_IP,
        )

        self.assertFalse(form.is_valid())


# ================================================================
# services.py
# ================================================================

class GetAvailableServicesTests(SimpleTestCase):

    def test_all_services_available(self):

        provision = SimpleNamespace(
            port=56497,
            port2=56498,
            port3=56499,
        )

        result = get_available_services(provision)

        self.assertEqual(
            result,
            {
                "web": 56497,
                "api": 56498,
                "api2": 56499,
            },
        )

    def test_only_web_service_available(self):

        provision = SimpleNamespace(
            port=56497,
            port2=None,
            port3=None,
        )

        result = get_available_services(provision)

        self.assertEqual(
            result,
            {
                "web": 56497,
            },
        )

    def test_only_api_service_available(self):

        provision = SimpleNamespace(
            port=None,
            port2=56498,
            port3=None,
        )

        result = get_available_services(provision)

        self.assertEqual(
            result,
            {
                "api": 56498,
            },
        )

    def test_only_api2_service_available(self):

        provision = SimpleNamespace(
            port=None,
            port2=None,
            port3=56499,
        )

        result = get_available_services(provision)

        self.assertEqual(
            result,
            {
                "api2": 56499,
            },
        )

    def test_no_services_available(self):

        provision = SimpleNamespace(
            port=None,
            port2=None,
            port3=None,
        )

        result = get_available_services(provision)

        self.assertEqual(result, {})

    def test_zero_ports_are_ignored(self):

        provision = SimpleNamespace(
            port=0,
            port2=0,
            port3=0,
        )

        result = get_available_services(provision)

        self.assertEqual(result, {})


# ================================================================
# nginx.py
# ================================================================

class BuildNginxConfigTests(SimpleTestCase):

    def test_valid_configuration_is_generated(self):

        config = build_nginx_config(
            tls_port=8443,
            backend_port=56497,
            certificate_path=(
                "/home/deploy/privycloud-nginx/"
                "certs/server/fullchain.pem"
            ),
            private_key_path=(
                "/home/deploy/privycloud-nginx/"
                "certs/server/private.key"
            ),
        )

        self.assertIn(
            "listen 8443 ssl;",
            config,
        )

        self.assertIn(
            "proxy_pass http://127.0.0.1:56497;",
            config,
        )

        self.assertIn(
            "ssl_certificate ",
            config,
        )

        self.assertIn(
            "ssl_certificate_key ",
            config,
        )

        self.assertIn(
            "ssl_protocols TLSv1.2 TLSv1.3;",
            config,
        )

        self.assertIn(
            "proxy_set_header X-Forwarded-Proto https;",
            config,
        )

    def test_invalid_tls_port_zero_is_rejected(self):

        with self.assertRaises(ValueError):
            build_nginx_config(
                tls_port=0,
                backend_port=56497,
                certificate_path="/tmp/fullchain.pem",
                private_key_path="/tmp/private.key",
            )

    def test_invalid_backend_port_is_rejected(self):

        with self.assertRaises(ValueError):
            build_nginx_config(
                tls_port=8443,
                backend_port=70000,
                certificate_path="/tmp/fullchain.pem",
                private_key_path="/tmp/private.key",
            )

    def test_negative_port_is_rejected(self):

        with self.assertRaises(ValueError):
            build_nginx_config(
                tls_port=-1,
                backend_port=56497,
                certificate_path="/tmp/fullchain.pem",
                private_key_path="/tmp/private.key",
            )

    def test_string_port_is_rejected(self):

        with self.assertRaises(ValueError):
            build_nginx_config(
                tls_port="8443",
                backend_port=56497,
                certificate_path="/tmp/fullchain.pem",
                private_key_path="/tmp/private.key",
            )

    def test_newline_in_certificate_path_is_rejected(self):

        with self.assertRaises(ValueError):
            build_nginx_config(
                tls_port=8443,
                backend_port=56497,
                certificate_path="/tmp/fullchain.pem\nlisten 9000;",
                private_key_path="/tmp/private.key",
            )

    def test_newline_in_private_key_path_is_rejected(self):

        with self.assertRaises(ValueError):
            build_nginx_config(
                tls_port=8443,
                backend_port=56497,
                certificate_path="/tmp/fullchain.pem",
                private_key_path="/tmp/private.key\r\nlisten 9000;",
            )

    def test_upper_port_boundary_is_valid(self):

        config = build_nginx_config(
            tls_port=65535,
            backend_port=1,
            certificate_path="/tmp/fullchain.pem",
            private_key_path="/tmp/private.key",
        )

        self.assertIn(
            "listen 65535 ssl;",
            config,
        )


# ================================================================
# models.py
# ================================================================

class TLSModelTests(SimpleTestCase):

    def test_tls_upload_path(self):

        instance = SimpleNamespace(
            provision_id=123,
        )

        result = tls_upload_path(
            instance,
            "server.key.pem",
        )

        self.assertEqual(
            result,
            "provision_123/server.key.pem",
        )

    def test_tls_status_choices(self):

        field = ProvisionTLS._meta.get_field("status")

        values = {
            value
            for value, label in field.choices
        }

        self.assertEqual(
            values,
            {
                "disabled",
                "pending",
                "active",
                "error",
            },
        )

    def test_tls_default_status_is_disabled(self):

        field = ProvisionTLS._meta.get_field("status")

        self.assertEqual(
            field.default,
            "disabled",
        )

    def test_requested_services_default_is_list(self):

        field = ProvisionTLS._meta.get_field(
            "requested_services"
        )

        self.assertEqual(
            field.default,
            list,
        )

    def test_tls_service_choices(self):

        field = ProvisionTLSService._meta.get_field(
            "service"
        )

        values = {
            value
            for value, label in field.choices
        }

        self.assertEqual(
            values,
            {
                "web",
                "api",
                "api2",
            },
        )

    def test_tls_service_enabled_defaults_to_true(self):

        field = ProvisionTLSService._meta.get_field(
            "enabled"
        )

        self.assertTrue(field.default)

    def test_tls_service_has_unique_service_constraint(self):

        constraints = {
            constraint.name
            for constraint in ProvisionTLSService._meta.constraints
        }

        self.assertIn(
            "unique_tls_service",
            constraints,
        )

    def test_tls_service_has_unique_port_constraint(self):

        constraints = {
            constraint.name
            for constraint in ProvisionTLSService._meta.constraints
        }

        self.assertIn(
            "unique_tls_port_per_provision",
            constraints,
        )

    def test_tls_provision_relation_uses_cascade(self):

        field = ProvisionTLS._meta.get_field("provision")

        self.assertEqual(
            field.remote_field.on_delete.__name__,
            "CASCADE",
        )

    def test_tls_service_relation_uses_cascade(self):

        field = ProvisionTLSService._meta.get_field("tls")

        self.assertEqual(
            field.remote_field.on_delete.__name__,
            "CASCADE",
        )
