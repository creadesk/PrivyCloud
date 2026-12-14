
from django import forms

from .validators import validate_tls_files


class TLSUploadForm(forms.Form):

    web = forms.BooleanField(
        required=False,
        label="Web-Port absichern",
    )

    api = forms.BooleanField(
        required=False,
        label="API-Port absichern",
    )

    api2 = forms.BooleanField(
        required=False,
        label="API-Port 2 absichern",
    )

    private_key = forms.FileField(
        label="server.key.pem",
    )

    server_certificate = forms.FileField(
        label="server.cert.pem",
    )

    fullchain_certificate = forms.FileField(
        label="fullchain.cert.pem",
    )

    def __init__(self, *args, target_ip=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.target_ip = target_ip

    def clean(self):

        cleaned = super().clean()

        if not any([
            cleaned.get("web"),
            cleaned.get("api"),
            cleaned.get("api2"),
        ]):
            raise forms.ValidationError(
                "Mindestens einen Dienst auswählen."
            )

        key = cleaned.get("private_key")
        cert = cleaned.get("server_certificate")
        chain = cleaned.get("fullchain_certificate")

        if key and cert and chain and self.target_ip:
            validate_tls_files(
                key,
                cert,
                chain,
                self.target_ip,
            )

        return cleaned
