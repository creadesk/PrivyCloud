
from unittest import TestCase
from unittest.mock import Mock, patch, MagicMock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase as DjangoTestCase, Client
from django.urls import reverse

from cryptography.fernet import Fernet

from paas.models import SSHCredential, RemoteHost


User = get_user_model()


class HostCredentialViewsBaseTest(DjangoTestCase):

    def setUp(self):
        self.client = Client()

        self.admin = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="test-password",
        )

        self.user = User.objects.create_user(
            username="normaluser",
            email="user@example.com",
            password="test-password",
        )

        self.client.force_login(self.admin)

    def create_credential(
        self,
        name="Test Credential",
        is_active=True,
    ):
        return SSHCredential.objects.create(
            name=name,
            port=22,
            username="deploy",
            public_key="ssh-ed25519 AAAATEST test@example.com",
            encrypted_private_key="encrypted-test-key",
            encrypted_passphrase="",
            is_active=is_active,
        )

    def create_host(
        self,
        hostname="test-server",
        credential=None,
    ):
        return RemoteHost.objects.create(
            hostname=hostname,
            ip_address="192.168.1.100",
            ssh_user="deploy",
            ssh_auth_method="ssh_config",
            openbao_secret_path="",
            ssh_credential=credential,
            nur_superuser=False,
        )

    def get_messages_list(self, response):
        return [
            str(message)
            for message in get_messages(response.wsgi_request)
        ]


# ============================================================
# HOST LIST
# ============================================================

class HostListViewTests(HostCredentialViewsBaseTest):

    def test_host_list_success(self):
        credential = self.create_credential()
        host = self.create_host(credential=credential)

        response = self.client.get(
            reverse("paas_host_list")
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "paas/host_list.html",
        )

        self.assertIn(host, response.context["hosts"])
        self.assertIn(
            credential,
            response.context["credentials"],
        )

        self.assertIn(
            "PLATFORM_NAME",
            response.context,
        )

    def test_host_list_orders_hosts_by_hostname(self):
        self.create_host(hostname="z-server")
        self.create_host(hostname="a-server")

        response = self.client.get(
            reverse("paas_host_list")
        )

        hostnames = [
            host.hostname
            for host in response.context["hosts"]
        ]

        self.assertEqual(
            hostnames,
            ["a-server", "z-server"],
        )

    def test_host_list_requires_superuser(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("paas_host_list")
        )

        self.assertNotEqual(response.status_code, 200)


# ============================================================
# HOST CREATE
# ============================================================

class HostCreateViewTests(HostCredentialViewsBaseTest):

    def get_valid_data(self, **overrides):
        data = {
            "hostname": "new-server",
            "ip_address": "192.168.1.101",
            "ssh_user": "deploy",
            "ssh_auth_method": "ssh_config",
            "openbao_secret_path": "",
            "ssh_credential": "",
            "nur_superuser": False,
        }
        data.update(overrides)
        return data

    def test_host_create_get(self):
        response = self.client.get(
            reverse("paas_host_create")
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "paas/host_form.html",
        )

        self.assertEqual(
            response.context["title"],
            "Host anlegen",
        )

        self.assertIn("form", response.context)

    def test_host_create_post_success(self):
        response = self.client.post(
            reverse("paas_host_create"),
            self.get_valid_data(),
        )

        self.assertRedirects(
            response,
            reverse("paas_host_list"),
        )

        self.assertTrue(
            RemoteHost.objects.filter(
                hostname="new-server"
            ).exists()
        )

        self.assertIn(
            "Host wurde angelegt.",
            self.get_messages_list(response),
        )

    def test_host_create_invalid_data(self):
        response = self.client.post(
            reverse("paas_host_create"),
            self.get_valid_data(
                hostname="",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "paas/host_form.html",
        )

        self.assertFalse(
            RemoteHost.objects.filter(
                hostname="new-server"
            ).exists()
        )

        self.assertIn(
            "hostname",
            response.context["form"].errors,
        )

    def test_host_create_openbao_without_secret_path(self):
        response = self.client.post(
            reverse("paas_host_create"),
            self.get_valid_data(
                ssh_auth_method="openbao",
                openbao_secret_path="",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "openbao_secret_path",
            response.context["form"].errors,
        )

    def test_host_create_ssh_keys_without_credential(self):
        response = self.client.post(
            reverse("paas_host_create"),
            self.get_valid_data(
                ssh_auth_method="ssh_keys_in_db",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "ssh_credential",
            response.context["form"].errors,
        )


# ============================================================
# HOST EDIT
# ============================================================

class HostEditViewTests(HostCredentialViewsBaseTest):

    def setUp(self):
        super().setUp()
        self.host = self.create_host()

    def get_url(self):
        return reverse(
            "paas_host_edit",
            args=[self.host.pk],
        )

    def test_host_edit_get(self):
        response = self.client.get(self.get_url())

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "paas/host_form.html",
        )

        self.assertEqual(
            response.context["title"],
            f"Host bearbeiten: {self.host.hostname}",
        )

    def test_host_edit_post_success(self):
        response = self.client.post(
            self.get_url(),
            {
                "hostname": "updated-server",
                "ip_address": "192.168.1.110",
                "ssh_user": "admin",
                "ssh_auth_method": "ssh_config",
                "openbao_secret_path": "",
                "ssh_credential": "",
                "nur_superuser": True,
            },
        )

        self.assertRedirects(
            response,
            reverse("paas_host_list"),
        )

        self.host.refresh_from_db()

        self.assertEqual(
            self.host.hostname,
            "updated-server",
        )

        self.assertTrue(self.host.nur_superuser)

        self.assertIn(
            "Host wurde aktualisiert.",
            self.get_messages_list(response),
        )

    def test_host_edit_invalid_data(self):
        response = self.client.post(
            self.get_url(),
            {
                "hostname": "",
                "ip_address": "192.168.1.110",
                "ssh_user": "admin",
                "ssh_auth_method": "ssh_config",
                "openbao_secret_path": "",
                "ssh_credential": "",
                "nur_superuser": False,
            },
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "hostname",
            response.context["form"].errors,
        )

    def test_host_edit_not_found(self):
        response = self.client.get(
            reverse(
                "paas_host_edit",
                args=[999999],
            )
        )

        self.assertEqual(response.status_code, 404)


# ============================================================
# HOST DELETE
# ============================================================

class HostDeleteViewTests(HostCredentialViewsBaseTest):

    def setUp(self):
        super().setUp()
        self.host = self.create_host()

    def get_url(self):
        return reverse(
            "paas_host_delete",
            args=[self.host.pk],
        )

    def test_host_delete_success(self):
        response = self.client.post(self.get_url())

        self.assertRedirects(
            response,
            reverse("paas_host_list"),
        )

        self.assertFalse(
            RemoteHost.objects.filter(
                pk=self.host.pk
            ).exists()
        )

        self.assertIn(
            "Host wurde gelöscht.",
            self.get_messages_list(response),
        )

    @patch("paas.views.get_object_or_404")
    def test_host_delete_blocked_by_provisioned_app(self, mock_get_object):
        host = self.host

        mock_host = MagicMock()
        mock_host.provisionedapp_set.exists.return_value = True
        mock_get_object.return_value = mock_host

        response = self.client.post(
            reverse("paas_host_delete", args=[host.pk])
        )

        self.assertEqual(response.status_code, 302)

        # Der echte Datenbank-Host darf nicht gelöscht worden sein.
        self.assertTrue(
            RemoteHost.objects.filter(pk=host.pk).exists()
        )

    def test_host_delete_requires_post(self):
        response = self.client.get(self.get_url())

        self.assertEqual(response.status_code, 405)

        self.assertTrue(
            RemoteHost.objects.filter(
                pk=self.host.pk
            ).exists()
        )

    def test_host_delete_not_found(self):
        response = self.client.post(
            reverse(
                "paas_host_delete",
                args=[999999],
            )
        )

        self.assertEqual(response.status_code, 404)


# ============================================================
# CREDENTIAL LIST
# ============================================================

class CredentialListViewTests(HostCredentialViewsBaseTest):

    def test_credential_list_success(self):
        credential = self.create_credential()

        response = self.client.get(
            reverse("paas_credential_list")
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "paas/ssh_credential_list.html",
        )

        self.assertIn(
            credential,
            response.context["credentials"],
        )

        self.assertIn(
            "PLATFORM_NAME",
            response.context,
        )

    def test_credential_list_orders_by_name(self):
        self.create_credential(name="Z-Credential")
        self.create_credential(name="A-Credential")

        response = self.client.get(
            reverse("paas_credential_list")
        )

        names = [
            credential.name
            for credential in response.context["credentials"]
        ]

        self.assertEqual(
            names,
            ["A-Credential", "Z-Credential"],
        )

    def test_credential_list_requires_superuser(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("paas_credential_list")
        )

        self.assertNotEqual(response.status_code, 200)


# ============================================================
# CREDENTIAL CREATE
# ============================================================

class CredentialCreateViewTests(HostCredentialViewsBaseTest):

    def get_valid_data(self, **overrides):
        data = {
            "name": "New Credential",
            "port": "22",
            "username": "deploy",
            "public_key": "ssh-ed25519 AAAATEST test@example.com",
            "private_key": "PRIVATE KEY CONTENT",
            "passphrase": "",
            "is_active": True,
        }
        data.update(overrides)
        return data

    @patch.object(
        SSHCredential,
        "set_private_key",
        autospec=True,
        side_effect=lambda obj, value: setattr(
            obj, "encrypted_private_key", "encrypted-private-key"
        ),
    )
    def test_credential_create_post_success(
        self,
        mock_set_key,
    ):
        response = self.client.post(
            reverse("paas_credential_create"),
            self.get_valid_data(),
        )

        self.assertRedirects(
            response,
            reverse("paas_credential_list"),
        )

        credential = SSHCredential.objects.get(
            name="New Credential"
        )

        self.assertEqual(
            credential.encrypted_private_key,
            "encrypted-private-key",
        )

        mock_set_key.assert_called_once()

        self.assertIn(
            "SSH-Credential wurde verschlüsselt gespeichert.",
            self.get_messages_list(response),
        )

    def test_credential_create_get(self):
        response = self.client.get(
            reverse("paas_credential_create")
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "paas/ssh_credential_form.html",
        )

        self.assertEqual(
            response.context["title"],
            "SSH-Credential anlegen",
        )

    def test_credential_create_invalid_data(self):
        response = self.client.post(
            reverse("paas_credential_create"),
            self.get_valid_data(name=""),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "name",
            response.context["form"].errors,
        )

        self.assertFalse(
            SSHCredential.objects.filter(
                name="New Credential"
            ).exists()
        )

    def test_credential_create_without_private_key(self):
        response = self.client.post(
            reverse("paas_credential_create"),
            self.get_valid_data(private_key=""),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "private_key",
            response.context["form"].errors,
        )


# ============================================================
# CREDENTIAL EDIT
# ============================================================

class CredentialEditViewTests(HostCredentialViewsBaseTest):

    def setUp(self):
        super().setUp()
        self.credential = self.create_credential()

    def get_url(self):
        return reverse(
            "paas_credential_edit",
            args=[self.credential.pk],
        )

    def test_credential_edit_get(self):
        response = self.client.get(self.get_url())

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "paas/ssh_credential_form.html",
        )

        self.assertEqual(
            response.context["title"],
            f"Credential bearbeiten: {self.credential.name}",
        )

    @patch.object(
        SSHCredential,
        "set_private_key",
        autospec=True,
        side_effect=lambda obj, value: setattr(
            obj, "encrypted_private_key", "new-encrypted-key"
        ),
    )
    def test_credential_edit_post_success(
        self,
        mock_set_key,
    ):
        response = self.client.post(
            self.get_url(),
            {
                "name": "Updated Credential",
                "port": "2222",
                "username": "admin",
                "public_key": "ssh-ed25519 AAAANEW test@example.com",
                "private_key": "NEW PRIVATE KEY",
                "passphrase": "",
                "is_active": True,
            },
        )

        self.assertRedirects(
            response,
            reverse("paas_credential_list"),
        )

        self.credential.refresh_from_db()

        self.assertEqual(
            self.credential.name,
            "Updated Credential",
        )

        self.assertEqual(
            self.credential.encrypted_private_key,
            "new-encrypted-key",
        )

        mock_set_key.assert_called_once()

        self.assertIn(
            "SSH-Credential wurde aktualisiert.",
            self.get_messages_list(response),
        )

    def test_credential_edit_without_new_private_key(self):
        original_key = self.credential.encrypted_private_key

        response = self.client.post(
            self.get_url(),
            {
                "name": self.credential.name,
                "port": "22",
                "username": "deploy",
                "public_key": "",
                "private_key": "",
                "passphrase": "",
                "is_active": True,
            },
        )

        self.assertRedirects(
            response,
            reverse("paas_credential_list"),
        )

        self.credential.refresh_from_db()

        self.assertEqual(
            self.credential.encrypted_private_key,
            original_key,
        )

    def test_credential_edit_invalid_data(self):
        response = self.client.post(
            self.get_url(),
            {
                "name": "",
                "port": "22",
                "username": "deploy",
                "public_key": "",
                "private_key": "",
                "passphrase": "",
                "is_active": True,
            },
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "name",
            response.context["form"].errors,
        )

    def test_credential_edit_not_found(self):
        response = self.client.get(
            reverse(
                "paas_credential_edit",
                args=[999999],
            )
        )

        self.assertEqual(response.status_code, 404)


# ============================================================
# CREDENTIAL DELETE
# ============================================================

class CredentialDeleteViewTests(HostCredentialViewsBaseTest):

    def setUp(self):
        super().setUp()
        self.credential = self.create_credential()

    def get_url(self):
        return reverse(
            "paas_credential_delete",
            args=[self.credential.pk],
        )

    def test_credential_delete_success(self):
        response = self.client.post(self.get_url())

        self.assertRedirects(
            response,
            reverse("paas_credential_list"),
        )

        self.assertFalse(
            SSHCredential.objects.filter(
                pk=self.credential.pk
            ).exists()
        )

        self.assertIn(
            "Credential wurde gelöscht.",
            self.get_messages_list(response),
        )

    def test_credential_delete_blocked_by_remote_hosts(self):
        host = self.create_host(
            credential=self.credential
        )

        response = self.client.post(self.get_url())

        self.assertRedirects(
            response,
            reverse("paas_credential_list"),
        )

        self.assertTrue(
            SSHCredential.objects.filter(
                pk=self.credential.pk
            ).exists()
        )

        self.assertIn(
            "Credential wird noch von Hosts verwendet",
            self.get_messages_list(response)[0],
        )

    def test_credential_delete_requires_post(self):
        response = self.client.get(self.get_url())

        self.assertEqual(response.status_code, 405)

        self.assertTrue(
            SSHCredential.objects.filter(
                pk=self.credential.pk
            ).exists()
        )

    def test_credential_delete_not_found(self):
        response = self.client.post(
            reverse(
                "paas_credential_delete",
                args=[999999],
            )
        )

        self.assertEqual(response.status_code, 404)



class HostConnectionTestViewTests(HostCredentialViewsBaseTest):

    def setUp(self):
        super().setUp()
        self.host = self.create_host()

    def get_url(self):
        return reverse(
            "paas_host_test",
            args=[self.host.pk],
        )

    @patch("paas.views._ssh_client")
    def test_connection_success(self, mock_ssh_client):
        ssh = MagicMock()

        stdout = MagicMock()
        stderr = MagicMock()

        stdout.channel.recv_exit_status.return_value = 0
        stdout.read.return_value = b"test-server\n"
        stderr.read.return_value = b""

        ssh.exec_command.return_value = (
            None,
            stdout,
            stderr,
        )

        mock_ssh_client.return_value.__enter__.return_value = ssh

        response = self.client.post(self.get_url())

        self.assertRedirects(
            response,
            reverse("paas_host_list"),
        )

        ssh.exec_command.assert_called_once_with(
            "hostname",
            timeout=10,
        )

        messages_list = self.get_messages_list(response)

        self.assertIn(
            "SSH-Verbindung erfolgreich: test-server",
            messages_list,
        )

    @patch("paas.views._ssh_client")
    def test_connection_success_with_empty_output(
        self,
        mock_ssh_client,
    ):
        ssh = MagicMock()

        stdout = MagicMock()
        stderr = MagicMock()

        stdout.channel.recv_exit_status.return_value = 0
        stdout.read.return_value = b""
        stderr.read.return_value = b""

        ssh.exec_command.return_value = (
            None,
            stdout,
            stderr,
        )

        mock_ssh_client.return_value.__enter__.return_value = ssh

        response = self.client.post(self.get_url())

        self.assertIn(
            f"SSH-Verbindung erfolgreich: {self.host.hostname}",
            self.get_messages_list(response),
        )

    @patch("paas.views._ssh_client")
    def test_connection_failed_exit_code(
        self,
        mock_ssh_client,
    ):
        ssh = MagicMock()

        stdout = MagicMock()
        stderr = MagicMock()

        stdout.channel.recv_exit_status.return_value = 1
        stdout.read.return_value = b""
        stderr.read.return_value = b"Permission denied"

        ssh.exec_command.return_value = (
            None,
            stdout,
            stderr,
        )

        mock_ssh_client.return_value.__enter__.return_value = ssh

        response = self.client.post(self.get_url())

        self.assertIn(
            "SSH-Test fehlgeschlagen (Exit 1): Permission denied",
            self.get_messages_list(response),
        )

    @patch("paas.views._ssh_client")
    def test_connection_exception(self, mock_ssh_client):
        mock_ssh_client.side_effect = Exception(
            "Connection refused"
        )

        response = self.client.post(self.get_url())

        self.assertRedirects(
            response,
            reverse("paas_host_list"),
        )

        self.assertIn(
            "SSH-Verbindung fehlgeschlagen: Connection refused",
            self.get_messages_list(response),
        )

    def test_connection_test_requires_post(self):
        response = self.client.get(self.get_url())

        self.assertEqual(response.status_code, 405)

    def test_connection_test_host_not_found(self):
        response = self.client.post(
            reverse(
                "paas_host_test",
                args=[999999],
            )
        )

        self.assertEqual(response.status_code, 404)



class SSHEncryptionKeyRotationViewTests(
    HostCredentialViewsBaseTest
):

    def setUp(self):
        super().setUp()

        self.old_key = Fernet.generate_key()
        self.new_key = Fernet.generate_key()

        self.old_fernet = Fernet(self.old_key)
        self.new_fernet = Fernet(self.new_key)

    def get_url(self):
        return reverse(
            "paas_ssh_encryption_key_rotation"
        )

    def get_valid_data(self, **overrides):
        data = {
            "old_key": self.old_key.decode("ascii"),
            "new_key": self.new_key.decode("ascii"),
            "confirm_new_key": self.new_key.decode("ascii"),
        }
        data.update(overrides)
        return data

    def create_encrypted_credential(
        self,
        name="Encrypted Credential",
        private_key="PRIVATE SSH KEY",
        passphrase="secret-passphrase",
    ):
        encrypted_private_key = self.old_fernet.encrypt(
            private_key.encode("utf-8")
        ).decode("ascii")

        encrypted_passphrase = (
            self.old_fernet.encrypt(
                passphrase.encode("utf-8")
            ).decode("ascii")
            if passphrase
            else ""
        )

        return SSHCredential.objects.create(
            name=name,
            port=22,
            username="deploy",
            public_key="ssh-ed25519 AAAATEST test@example.com",
            encrypted_private_key=encrypted_private_key,
            encrypted_passphrase=encrypted_passphrase,
            is_active=True,
        )

    # ---------------------------------------------------------
    # GET
    # ---------------------------------------------------------

    def test_rotation_get(self):
        response = self.client.get(self.get_url())

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "paas/ssh_encryption_key_rotation.html",
        )

        self.assertIn("form", response.context)

        self.assertIsNone(
            response.context["rotated_count"]
        )

        self.assertTrue(
            response.headers.get("Cache-Control", "").lower()
            .find("no-store") >= 0
        )

    # ---------------------------------------------------------
    # Erfolgreiche Rotation
    # ---------------------------------------------------------

    def test_rotation_success(self):
        credential = self.create_encrypted_credential()

        old_private_key = credential.encrypted_private_key
        old_passphrase = credential.encrypted_passphrase

        response = self.client.post(
            self.get_url(),
            self.get_valid_data(),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "paas/ssh_encryption_key_rotation.html",
        )

        self.assertEqual(
            response.context["rotated_count"],
            1,
        )

        credential.refresh_from_db()

        self.assertNotEqual(
            credential.encrypted_private_key,
            old_private_key,
        )

        self.assertNotEqual(
            credential.encrypted_passphrase,
            old_passphrase,
        )

        self.assertEqual(
            self.new_fernet.decrypt(
                credential.encrypted_private_key.encode("ascii")
            ),
            b"PRIVATE SSH KEY",
        )

        self.assertEqual(
            self.new_fernet.decrypt(
                credential.encrypted_passphrase.encode("ascii")
            ),
            b"secret-passphrase",
        )

        self.assertIn(
            "Fernet-Key-Rotation erfolgreich: 1 SSH-Credential(s) wurden umgeschlüsselt.",
            self.get_messages_list(response),
        )

    # ---------------------------------------------------------
    # Rotation ohne Passphrase
    # ---------------------------------------------------------

    def test_rotation_without_passphrase(self):
        credential = self.create_encrypted_credential(
            passphrase=""
        )

        response = self.client.post(
            self.get_url(),
            self.get_valid_data(),
        )

        self.assertEqual(
            response.context["rotated_count"],
            1,
        )

        credential.refresh_from_db()

        self.assertEqual(
            credential.encrypted_passphrase,
            "",
        )

        self.assertEqual(
            self.new_fernet.decrypt(
                credential.encrypted_private_key.encode("ascii")
            ),
            b"PRIVATE SSH KEY",
        )

    # ---------------------------------------------------------
    # Mehrere Credentials
    # ---------------------------------------------------------

    def test_rotation_multiple_credentials(self):
        first = self.create_encrypted_credential(
            name="A-Credential",
            private_key="PRIVATE KEY A",
            passphrase="PASS A",
        )

        second = self.create_encrypted_credential(
            name="B-Credential",
            private_key="PRIVATE KEY B",
            passphrase="",
        )

        response = self.client.post(
            self.get_url(),
            self.get_valid_data(),
        )

        self.assertEqual(
            response.context["rotated_count"],
            2,
        )

        first.refresh_from_db()
        second.refresh_from_db()

        self.assertEqual(
            self.new_fernet.decrypt(
                first.encrypted_private_key.encode("ascii")
            ),
            b"PRIVATE KEY A",
        )

        self.assertEqual(
            self.new_fernet.decrypt(
                second.encrypted_private_key.encode("ascii")
            ),
            b"PRIVATE KEY B",
        )

        self.assertEqual(
            second.encrypted_passphrase,
            "",
        )

    # ---------------------------------------------------------
    # Keine Credentials vorhanden
    # ---------------------------------------------------------

    def test_rotation_without_credentials(self):
        response = self.client.post(
            self.get_url(),
            self.get_valid_data(),
        )

        self.assertEqual(
            response.context["rotated_count"],
            0,
        )

        self.assertIn(
            "Fernet-Key-Rotation erfolgreich: 0 SSH-Credential(s) wurden umgeschlüsselt.",
            self.get_messages_list(response),
        )

    # ---------------------------------------------------------
    # Ungültige Formulardaten
    # ---------------------------------------------------------

    def test_rotation_invalid_form(self):
        response = self.client.post(
            self.get_url(),
            self.get_valid_data(
                confirm_new_key="different-key",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "confirm_new_key",
            response.context["form"].errors,
        )

        self.assertIsNone(
            response.context["rotated_count"]
        )

    def test_rotation_same_old_and_new_key(self):
        response = self.client.post(
            self.get_url(),
            self.get_valid_data(
                new_key=self.old_key.decode("ascii"),
                confirm_new_key=self.old_key.decode("ascii"),
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "new_key",
            response.context["form"].errors,
        )

    # ---------------------------------------------------------
    # Falscher alter Schlüssel
    # ---------------------------------------------------------

    def test_rotation_with_wrong_old_key(self):
        credential = self.create_encrypted_credential()

        original_private_key = credential.encrypted_private_key
        original_passphrase = credential.encrypted_passphrase

        wrong_old_key = Fernet.generate_key()

        response = self.client.post(
            self.get_url(),
            self.get_valid_data(
                old_key=wrong_old_key.decode("ascii"),
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIsNone(
            response.context["rotated_count"]
        )

        self.assertTrue(
            response.context["form"].non_field_errors()
        )

        credential.refresh_from_db()

        self.assertEqual(
            credential.encrypted_private_key,
            original_private_key,
        )

        self.assertEqual(
            credential.encrypted_passphrase,
            original_passphrase,
        )

    # ---------------------------------------------------------
    # Ungültige verschlüsselte Daten
    # ---------------------------------------------------------

    def test_rotation_invalid_encrypted_private_key(self):
        credential = self.create_encrypted_credential()

        credential.encrypted_private_key = "INVALID-FERNET-DATA"
        credential.save(update_fields=["encrypted_private_key"])

        original_value = credential.encrypted_private_key

        response = self.client.post(
            self.get_url(),
            self.get_valid_data(),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIsNone(
            response.context["rotated_count"]
        )

        self.assertIn(
            "konnte mit dem bisherigen Key nicht vollständig entschlüsselt werden",
            str(response.context["form"].non_field_errors()),
        )

        credential.refresh_from_db()

        self.assertEqual(
            credential.encrypted_private_key,
            original_value,
        )

    def test_rotation_invalid_encrypted_passphrase(self):
        credential = self.create_encrypted_credential()

        credential.encrypted_passphrase = "INVALID-PASSPHRASE-DATA"
        credential.save(update_fields=["encrypted_passphrase"])

        original_private_key = credential.encrypted_private_key
        original_passphrase = credential.encrypted_passphrase

        response = self.client.post(
            self.get_url(),
            self.get_valid_data(),
        )

        self.assertEqual(response.status_code, 200)

        self.assertIsNone(
            response.context["rotated_count"]
        )

        credential.refresh_from_db()

        self.assertEqual(
            credential.encrypted_private_key,
            original_private_key,
        )

        self.assertEqual(
            credential.encrypted_passphrase,
            original_passphrase,
        )

    # ---------------------------------------------------------
    # Datenbanktransaktion / Rollback
    # ---------------------------------------------------------

    def test_rotation_database_error_rolls_back(self):
        credential = self.create_encrypted_credential()

        original_private_key = credential.encrypted_private_key
        original_passphrase = credential.encrypted_passphrase

        with patch.object(
            SSHCredential,
            "save",
            side_effect=RuntimeError("Database error"),
        ):
            response = self.client.post(
                self.get_url(),
                self.get_valid_data(),
            )

        self.assertEqual(response.status_code, 200)

        self.assertIsNone(
            response.context["rotated_count"]
        )

        self.assertIn(
            "Die Rotation ist fehlgeschlagen",
            str(response.context["form"].non_field_errors()),
        )

        credential.refresh_from_db()

        self.assertEqual(
            credential.encrypted_private_key,
            original_private_key,
        )

        self.assertEqual(
            credential.encrypted_passphrase,
            original_passphrase,
        )

    # ---------------------------------------------------------
    # POST erforderlich
    # ---------------------------------------------------------

    def test_rotation_allows_only_get_and_post(self):
        response = self.client.put(self.get_url())

        self.assertEqual(response.status_code, 405)



class SSHViewsPermissionTests(HostCredentialViewsBaseTest):

    def test_normal_user_cannot_access_ssh_management(self):
        self.client.force_login(self.user)

        urls = [
            reverse("paas_host_list"),
            reverse("paas_host_create"),
            reverse("paas_credential_list"),
            reverse("paas_credential_create"),
            reverse("paas_ssh_encryption_key_rotation"),
        ]

        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)

                self.assertNotEqual(
                    response.status_code,
                    200,
                    f"Normaler Benutzer erhielt Zugriff auf {url}",
                )

    def test_normal_user_cannot_delete_host(self):
        host = self.create_host()

        self.client.force_login(self.user)

        response = self.client.post(
            reverse("paas_host_delete", args=[host.pk])
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(RemoteHost.objects.filter(pk=host.pk).exists())

    def test_normal_user_cannot_delete_credential(self):
        credential = self.create_credential()

        self.client.force_login(self.user)

        response = self.client.post(
            reverse("paas_credential_delete", args=[credential.pk])
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(SSHCredential.objects.filter(pk=credential.pk).exists())

    def test_normal_user_cannot_test_ssh_connection(self):
        host = self.create_host()
        self.client.force_login(self.user)

        response = self.client.post(
            reverse(
                "paas_host_test",
                args=[host.pk],
            )
        )

        self.assertEqual(response.status_code, 302)
