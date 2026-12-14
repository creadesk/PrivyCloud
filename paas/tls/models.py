
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models


tls_storage = FileSystemStorage(
    location=settings.PRIVATE_TLS_ROOT,
    base_url=None,
)


def tls_upload_path(instance, filename):
    return (
        f"provision_{instance.provision_id}/"
        f"{filename}"
    )


class ProvisionTLS(models.Model):

    STATUS_CHOICES = [
        ("disabled", "Disabled"),
        ("pending", "Pending"),
        ("active", "Active"),
        ("error", "Error"),
    ]

    provision = models.OneToOneField(
        "paas.ProvisionedApp",
        on_delete=models.CASCADE,
        related_name="tls",
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="disabled",
    )

    private_key = models.FileField(
        storage=tls_storage,
        upload_to=tls_upload_path,
        blank=True,
    )

    server_certificate = models.FileField(
        storage=tls_storage,
        upload_to=tls_upload_path,
        blank=True,
    )

    fullchain_certificate = models.FileField(
        storage=tls_storage,
        upload_to=tls_upload_path,
        blank=True,
    )

    log = models.TextField(blank=True)

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    requested_services = models.JSONField(
        default=list,
        blank=True,
    )

    def __str__(self):
        return f"TLS: {self.provision}"


class ProvisionTLSService(models.Model):

    SERVICE_CHOICES = [
        ("web", "Web"),
        ("api", "API"),
        ("api2", "API 2"),
    ]

    tls = models.ForeignKey(
        ProvisionTLS,
        on_delete=models.CASCADE,
        related_name="services",
    )

    service = models.CharField(
        max_length=10,
        choices=SERVICE_CHOICES,
    )

    backend_port = models.PositiveIntegerField()

    tls_port = models.PositiveIntegerField()

    enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tls", "service"],
                name="unique_tls_service",
            ),
            models.UniqueConstraint(
                fields=["tls", "tls_port"],
                name="unique_tls_port_per_provision",
            ),
        ]

    def __str__(self):
        return (
            f"{self.service}: "
            f"{self.tls_port} -> {self.backend_port}"
        )
