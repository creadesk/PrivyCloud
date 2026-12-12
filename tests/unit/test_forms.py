
from django.test import TestCase
from django import forms
from unittest.mock import patch, MagicMock

from cryptography.fernet import Fernet

from paas.forms import (
    SSHCredentialForm,
    RemoteHostForm,
    SSHEncryptionKeyRotationForm,
)

from paas.models import SSHCredential, RemoteHost


class SSHCredentialFormTests(TestCase):

    def get_valid_data(self, **overrides):
        data = {
            "name": "Test Credential",
            "port": "22",
            "username": "testuser",
            "public_key": "ssh-ed25519 AAAATEST test@example.com",
            "private_key": "PRIVATE KEY CONTENT",
            "passphrase": "",
            "is_active": True,
        }
        data.update(overrides)
        return data

    def test_initialization_new_instance(self):
        form = SSHCredentialForm()

        self.assertFalse(form.instance_existing)
        self.assertTrue(form.fields["private_key"].required)
        self.assertFalse(form.fields["passphrase"].required)

    def test_initialization_existing_instance(self):
        credential = SSHCredential()

        form = SSHCredentialForm(instance=credential)

        self.assertTrue(form.instance_existing)
        self.assertFalse(form.fields["private_key"].required)

        self.assertIn(
            "Leer lassen",
            form.fields["private_key"].help_text
        )

        self.assertIn(
            "bisherige Passphrase",
            form.fields["passphrase"].help_text
        )

    def test_private_key_widget_attributes(self):
        form = SSHCredentialForm()

        widget = form.fields["private_key"].widget

        self.assertIsInstance(widget, forms.Textarea)
        self.assertEqual(widget.attrs["rows"], 10)
        self.assertEqual(widget.attrs["autocomplete"], "off")
        self.assertEqual(widget.attrs["spellcheck"], "false")
        self.assertEqual(widget.attrs["class"], "form-control")

    def test_passphrase_widget_attributes(self):
        form = SSHCredentialForm()

        widget = form.fields["passphrase"].widget

        self.assertIsInstance(widget, forms.PasswordInput)
        self.assertEqual(
            widget.attrs["autocomplete"],
            "new-password"
        )

    def test_private_key_is_required_for_new_credential(self):
        data = self.get_valid_data(private_key="")

        form = SSHCredentialForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("private_key", form.errors)

    @patch.object(SSHCredential, "set_private_key")
    @patch.object(SSHCredential, "set_passphrase")
    def test_save_new_credential_with_private_key(
        self,
        mock_passphrase,
        mock_private_key
    ):
        form = SSHCredentialForm(data=self.get_valid_data())

        self.assertTrue(form.is_valid(), form.errors)

        obj = form.save()

        mock_private_key.assert_called_once_with(
            "PRIVATE KEY CONTENT"
        )

        mock_passphrase.assert_not_called()

        self.assertIsInstance(obj, SSHCredential)

    @patch.object(SSHCredential, "set_private_key")
    @patch.object(SSHCredential, "set_passphrase")
    def test_save_with_passphrase(
        self,
        mock_passphrase,
        mock_private_key
    ):
        data = self.get_valid_data(
            passphrase="my-secret-passphrase"
        )

        form = SSHCredentialForm(data=data)

        self.assertTrue(form.is_valid(), form.errors)

        form.save()

        mock_private_key.assert_called_once_with(
            "PRIVATE KEY CONTENT"
        )

        mock_passphrase.assert_called_once_with(
            "my-secret-passphrase"
        )

    @patch.object(SSHCredential, "set_private_key")
    @patch.object(SSHCredential, "set_passphrase")
    def test_save_without_private_key_on_existing_instance(
        self,
        mock_passphrase,
        mock_private_key
    ):
        credential = MagicMock(spec=SSHCredential)

        form = SSHCredentialForm(
            data=self.get_valid_data(private_key=""),
            instance=credential
        )

        self.assertTrue(form.is_valid(), form.errors)

        form.save()

        mock_private_key.assert_not_called()
        mock_passphrase.assert_not_called()

    @patch.object(SSHCredential, "set_private_key")
    @patch.object(SSHCredential, "set_passphrase")
    def test_save_preserves_existing_passphrase(
        self,
        mock_passphrase,
        mock_private_key
    ):
        credential = MagicMock(spec=SSHCredential)

        form = SSHCredentialForm(
            data=self.get_valid_data(
                private_key="",
                passphrase=""
            ),
            instance=credential
        )

        self.assertTrue(form.is_valid(), form.errors)

        form.save()

        mock_passphrase.assert_not_called()

    @patch.object(SSHCredential, "set_private_key")
    def test_save_commit_false(self, mock_private_key):
        form = SSHCredentialForm(data=self.get_valid_data())

        self.assertTrue(form.is_valid(), form.errors)

        with patch.object(SSHCredential, "save") as mock_save:
            obj = form.save(commit=False)

            mock_save.assert_not_called()

        self.assertIsInstance(obj, SSHCredential)


class RemoteHostFormTests(TestCase):

    def setUp(self):
        self.credential = SSHCredential.objects.create(
            name="Active credential",
            port=22,
            username="testuser",
            public_key="ssh-ed25519 AAAATEST test@example.com",
            is_active=True,
        )

        self.inactive_credential = SSHCredential.objects.create(
            name="Inactive credential",
            port=22,
            username="testuser",
            public_key="ssh-ed25519 AAAAINACTIVE test@example.com",
            is_active=False,
        )

    def get_valid_data(self, **overrides):
        data = {
            "hostname": "test-server",
            "ip_address": "192.168.1.10",
            "ssh_user": "testuser",
            "ssh_auth_method": "openbao",
            "openbao_secret_path": "secret/data/test",
            "ssh_credential": "",
            "nur_superuser": False,
        }
        data.update(overrides)
        return data

    def test_only_active_credentials_are_available(self):
        form = RemoteHostForm()

        queryset = form.fields["ssh_credential"].queryset

        self.assertIn(self.credential, queryset)
        self.assertNotIn(self.inactive_credential, queryset)

    def test_ssh_credential_is_not_required(self):
        form = RemoteHostForm()

        self.assertFalse(
            form.fields["ssh_credential"].required
        )

    def test_openbao_without_secret_path_is_invalid(self):
        form = RemoteHostForm(
            data=self.get_valid_data(openbao_secret_path="")
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "openbao_secret_path",
            form.errors
        )

    def test_openbao_with_secret_path_is_valid(self):
        form = RemoteHostForm(
            data=self.get_valid_data()
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_ssh_keys_without_credential_is_invalid(self):
        form = RemoteHostForm(
            data=self.get_valid_data(
                ssh_auth_method="ssh_keys_in_db",
                openbao_secret_path="",
                ssh_credential=""
            )
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "ssh_credential",
            form.errors
        )

    def test_ssh_keys_with_credential_is_valid(self):
        form = RemoteHostForm(
            data=self.get_valid_data(
                ssh_auth_method="ssh_keys_in_db",
                openbao_secret_path="",
                ssh_credential=str(self.credential.pk)
            )
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_ssh_config_does_not_require_secret_path(self):
        form = RemoteHostForm(
            data=self.get_valid_data(
                ssh_auth_method="ssh_config",
                openbao_secret_path="",
                ssh_credential=""
            )
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_remote_host_widgets(self):
        form = RemoteHostForm()

        for field_name in (
            "hostname",
            "ip_address",
            "ssh_user",
            "openbao_secret_path",
        ):
            self.assertEqual(
                form.fields[field_name].widget.attrs["class"],
                "form-control"
            )

        self.assertIsInstance(
            form.fields["ssh_auth_method"].widget,
            forms.Select
        )

        self.assertIsInstance(
            form.fields["ssh_credential"].widget,
            forms.Select
        )


class SSHEncryptionKeyRotationFormTests(TestCase):

    def setUp(self):
        self.old_key = Fernet.generate_key().decode("ascii")
        self.new_key = Fernet.generate_key().decode("ascii")

    def get_valid_data(self, **overrides):
        data = {
            "old_key": self.old_key,
            "new_key": self.new_key,
            "confirm_new_key": self.new_key,
        }
        data.update(overrides)
        return data

    def test_valid_keys(self):
        form = SSHEncryptionKeyRotationForm(
            data=self.get_valid_data()
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_new_key_confirmation_mismatch(self):
        form = SSHEncryptionKeyRotationForm(
            data=self.get_valid_data(
                confirm_new_key=self.old_key
            )
        )

        self.assertFalse(form.is_valid())

        self.assertIn("confirm_new_key", form.errors)

    def test_new_key_must_differ_from_old_key(self):
        form = SSHEncryptionKeyRotationForm(
            data=self.get_valid_data(
                new_key=self.old_key,
                confirm_new_key=self.old_key
            )
        )

        self.assertFalse(form.is_valid())

        self.assertIn("new_key", form.errors)

    def test_invalid_old_fernet_key(self):
        form = SSHEncryptionKeyRotationForm(
            data=self.get_valid_data(
                old_key="invalid-key"
            )
        )

        self.assertFalse(form.is_valid())

        self.assertIn("old_key", form.errors)

    def test_invalid_new_fernet_key(self):
        form = SSHEncryptionKeyRotationForm(
            data=self.get_valid_data(
                new_key="invalid-key",
                confirm_new_key="invalid-key"
            )
        )

        self.assertFalse(form.is_valid())

        self.assertIn("new_key", form.errors)

    def test_non_ascii_old_key(self):
        form = SSHEncryptionKeyRotationForm(
            data=self.get_valid_data(
                old_key="äöü"
            )
        )

        self.assertFalse(form.is_valid())

        self.assertIn("old_key", form.errors)

    def test_non_ascii_new_key(self):
        form = SSHEncryptionKeyRotationForm(
            data=self.get_valid_data(
                new_key="äöü",
                confirm_new_key="äöü"
            )
        )

        self.assertFalse(form.is_valid())

        self.assertIn("new_key", form.errors)

    def test_whitespace_is_stripped(self):
        form = SSHEncryptionKeyRotationForm(
            data=self.get_valid_data(
                old_key=f"  {self.old_key}  ",
                new_key=f"  {self.new_key}  ",
                confirm_new_key=f"  {self.new_key}  ",
            )
        )

        self.assertTrue(form.is_valid(), form.errors)

        self.assertEqual(
            form.cleaned_data["old_key"],
            self.old_key
        )

    def test_missing_fields(self):
        form = SSHEncryptionKeyRotationForm(data={})

        self.assertFalse(form.is_valid())

        self.assertIn("old_key", form.errors)
        self.assertIn("new_key", form.errors)
        self.assertIn("confirm_new_key", form.errors)
