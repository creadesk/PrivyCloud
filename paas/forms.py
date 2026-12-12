from django import forms
from django.utils.translation import gettext_lazy as _
from .models import AppDefinition, RemoteHost
from .fields import DurationField

# Hilfsklasse für die Optionen
DURATION_CHOICES = [
    ('no_limit', _('Ohne Limit')),
    ('1h', _('1 h')), ('2h', _('2 h')), ('3h', _('3 h')),
    # … bis 24 h …
    ('1d', _('1 Tag')), ('2d', _('2 Tage')), ('3d', _('3 Tage')),
    ('1w', _('1 Woche')), ('2w', _('2 Wochen')),
    ('1m', _('1 Monat')), ('3m', _('3 Monate')),
]

class DeployForm(forms.Form):
  app = forms.ModelChoiceField(
      queryset=AppDefinition.objects.filter(super_user_only=False),
      widget=forms.Select(attrs={'class': 'form-control'})
  )
  '''
  > **Hinweis**  
  > Wir benutzen `DurationField` statt eines einfachen `ChoiceField`.  
  > Durch die eigene Validierung können wir die Zeichenkette (z.B. `2w`) in ein `datetime.timedelta` umwandeln – das ist für die Logik später nützlich.
  '''
  duration = DurationField(
      choices=DURATION_CHOICES,
      initial='1h',
      widget=forms.Select(attrs={'class': 'form-control'}),
      label=_('Laufzeit'),
  )

class DeployFormAdmin(DeployForm):
    app = forms.ModelChoiceField(
        queryset=AppDefinition.objects.all(),
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    target_host = forms.ModelChoiceField(
        queryset=RemoteHost.objects.all(),
        widget=forms.Select(attrs={'class': 'form-control'}),
    )


class SSHCredentialForm(forms.ModelForm):

    private_key = forms.CharField(
        label="SSH Private Key",
        widget=forms.Textarea(attrs={
            "rows": 10,
            "autocomplete": "off",
            "spellcheck": "false",
            "class": "form-control"
        }),
        required=True,
        help_text="Der Schlüssel wird verschlüsselt gespeichert und später nicht wieder angezeigt.",
    )

    passphrase = forms.CharField(
        label="SSH-Key Passphrase",
        widget=forms.PasswordInput(attrs={
            "autocomplete": "new-password",
            "class": "form-control"
        }),
        required=False,
        strip=False,
        help_text="Optional. Wird ebenfalls verschlüsselt gespeichert und später nicht wieder angezeigt.",
    )

    class Meta:
        from .models import SSHCredential

        model = SSHCredential

        fields = [
            "name",
            "port",
            "username",
            "public_key",
            "is_active"
        ]

        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "port": forms.TextInput(attrs={"class": "form-control"}),
            "username": forms.TextInput(attrs={"class": "form-control"}),
            "public_key": forms.Textarea(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):

        self.instance_existing = kwargs.get("instance") is not None

        super().__init__(*args, **kwargs)

        if self.instance_existing:

            self.fields["private_key"].required = False

            self.fields["private_key"].help_text = (
                "Leer lassen, um den bereits gespeicherten Schlüssel beizubehalten."
            )

            self.fields["passphrase"].help_text = (
                "Leer lassen, um die bisherige Passphrase beizubehalten. "
                "Eine neue Eingabe ersetzt die bisherige Passphrase."
            )

    def save(self, commit=True):

        obj = super().save(commit=False)

        private_key = self.cleaned_data.get("private_key")
        passphrase = self.cleaned_data.get("passphrase")

        if private_key:
            obj.set_private_key(private_key)

        # Bei einer Neuanlage wird eine leere Passphrase gespeichert.
        # Bei einer Bearbeitung bleibt eine bestehende Passphrase erhalten,
        # wenn das Feld leer gelassen wird.

        if passphrase:
            obj.set_passphrase(passphrase)

        if commit:
            obj.save()

        return obj


class RemoteHostForm(forms.ModelForm):
    class Meta:
        model = RemoteHost
        fields = ["hostname", "ip_address", "ssh_user", "ssh_auth_method", "openbao_secret_path", "ssh_credential", "nur_superuser"]
        widgets = {
            "hostname": forms.TextInput(attrs={"class": "form-control"}),
            "ip_address": forms.TextInput(attrs={"class": "form-control"}),
            "ssh_user": forms.TextInput(attrs={"class": "form-control"}),
            "ssh_auth_method": forms.Select(attrs={"class": "form-control"}),
            "openbao_secret_path": forms.TextInput(attrs={"class": "form-control"}),
            "ssh_credential": forms.Select(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import SSHCredential
        self.fields["ssh_credential"].queryset = SSHCredential.objects.filter(is_active=True)
        self.fields["ssh_credential"].required = False

    def clean(self):
        cleaned = super().clean()
        method = cleaned.get("ssh_auth_method")
        if method == "openbao" and not cleaned.get("openbao_secret_path"):
            self.add_error("openbao_secret_path", "Für OpenBAO ist ein Secret-Pfad erforderlich.")
        if method == "ssh_keys_in_db" and not cleaned.get("ssh_credential"):
            self.add_error("ssh_credential", "Bitte ein SSH-Credential auswählen.")
        return cleaned


class SSHEncryptionKeyRotationForm(forms.Form):
    """Formular zur kontrollierten Umschlüsselung aller SSH-Credentials."""
    old_key = forms.CharField(
        label="Bisheriger Fernet-Key",
        strip=True,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "class": "form-control"}),
        help_text="Der aktuell in SSH_KEY_ENCRYPTION_KEY konfigurierte Schlüssel.",
    )
    new_key = forms.CharField(
        label="Neuer Fernet-Key",
        strip=True,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "class": "form-control"}),
        help_text="Mit `python manage.py generate_ssh_encryption_key` erzeugen.",
    )
    confirm_new_key = forms.CharField(
        label="Neuen Fernet-Key bestätigen",
        strip=True,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "class": "form-control"}),
    )

    def clean(self):
        cleaned = super().clean()
        old_key = cleaned.get("old_key")
        new_key = cleaned.get("new_key")
        confirm = cleaned.get("confirm_new_key")
        if new_key and confirm and new_key != confirm:
            self.add_error("confirm_new_key", "Die beiden Eingaben des neuen Fernet-Keys stimmen nicht überein.")
        if old_key and new_key and old_key == new_key:
            self.add_error("new_key", "Der neue Fernet-Key muss sich vom bisherigen unterscheiden.")
        for field_name in ("old_key", "new_key"):
            value = cleaned.get(field_name)
            if value:
                try:
                    from cryptography.fernet import Fernet
                    Fernet(value.encode("ascii"))
                except (UnicodeEncodeError, ValueError, TypeError):
                    self.add_error(field_name, "Ungültiger Fernet-Key. Bitte einen mit Fernet.generate_key() erzeugten Key verwenden.")
        return cleaned
