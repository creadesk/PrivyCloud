from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase

from paas import views


from django.contrib.messages.storage.fallback import FallbackStorage


class TLSViewTestCase(SimpleTestCase):

    def setUp(self):
        self.factory = RequestFactory()
        self.user = SimpleNamespace(
            is_superuser=True,
            is_authenticated=True,
        )

    def make_request(self, method, path, data=None):
        request = getattr(self.factory, method)(
            path,
            data=data or {},
        )
        request.user = self.user

        request.session = {}
        request._messages = FallbackStorage(request)

        return request

    def make_provision(self, provision_id=123):
        return SimpleNamespace(
            id=provision_id,
            host=SimpleNamespace(ip_address="192.168.1.113"),
            app=SimpleNamespace(),
            status="running",
        )


class EnableTLSViewTests(TLSViewTestCase):

    @patch("paas.views.redirect")
    @patch("paas.views.enable_tls_task")
    @patch("paas.views.ProvisionTLS")
    @patch("paas.views.TLSUploadForm")
    @patch("paas.views.get_available_services")
    @patch("paas.views.get_object_or_404")
    def test_successful_activation(
        self,
        mock_get_object,
        mock_available,
        mock_form_class,
        mock_tls_model,
        mock_task,
        mock_redirect,
    ):
        provision = self.make_provision()
        tls = MagicMock(id=42, status="disabled")

        mock_get_object.return_value = provision
        mock_available.return_value = ["web", "api"]

        form = MagicMock()
        form.is_valid.return_value = True
        form.cleaned_data = {
            "web": True,
            "api": False,
            "api2": False,
            "private_key": "private-key-file",
            "server_certificate": "server-cert-file",
            "fullchain_certificate": "fullchain-file",
        }
        mock_form_class.return_value = form
        mock_tls_model.objects.get_or_create.return_value = (tls, True)
        mock_redirect.return_value = HttpResponse(status=302)

        request = self.make_request(
            "post",
            "/paas/provision/123/tls/enable/",
        )

        response = views.enable_tls(request, 123)

        mock_get_object.assert_called_once()
        mock_form_class.assert_called_once_with(
            request.POST,
            request.FILES,
            target_ip="192.168.1.113",
        )
        mock_tls_model.objects.get_or_create.assert_called_once_with(
            provision=provision,
        )

        self.assertEqual(tls.private_key, "private-key-file")
        self.assertEqual(tls.server_certificate, "server-cert-file")
        self.assertEqual(tls.fullchain_certificate, "fullchain-file")
        self.assertEqual(tls.requested_services, ["web"])
        self.assertEqual(tls.status, "pending")
        self.assertEqual(
            tls.log,
            "TLS-Aktivierung wurde angefordert.",
        )

        tls.save.assert_called_once()
        mock_task.delay.assert_called_once_with(42)
        mock_redirect.assert_called_once_with(
            "paas_manage_tls",
            provision_id=123,
        )
        self.assertEqual(response.status_code, 302)

    @patch("paas.views.render")
    @patch("paas.views.enable_tls_task")
    @patch("paas.views.ProvisionTLS")
    @patch("paas.views.TLSUploadForm")
    @patch("paas.views.get_available_services")
    @patch("paas.views.get_object_or_404")
    def test_invalid_form_is_rendered_again(
        self,
        mock_get_object,
        mock_available,
        mock_form_class,
        mock_tls_model,
        mock_task,
        mock_render,
    ):
        provision = self.make_provision()
        mock_get_object.return_value = provision
        mock_available.return_value = ["web"]

        form = MagicMock()
        form.is_valid.return_value = False
        mock_form_class.return_value = form
        mock_render.return_value = HttpResponse()

        request = self.make_request(
            "post",
            "/paas/provision/123/tls/enable/",
        )

        response = views.enable_tls(request, 123)

        mock_render.assert_called_once_with(
            request,
            "paas/tls/manage_tls.html",
            {
                "provision": provision,
                "form": form,
                "available_services": ["web"],
            },
        )
        mock_tls_model.objects.get_or_create.assert_not_called()
        mock_task.enable_tls_task.delay.assert_not_called()
        self.assertEqual(response.status_code, 200)

    @patch("paas.views.render")
    @patch("paas.views.enable_tls_task")
    @patch("paas.views.ProvisionTLS")
    @patch("paas.views.TLSUploadForm")
    @patch("paas.views.get_available_services")
    @patch("paas.views.get_object_or_404")
    def test_pending_tls_operation_is_not_started_again(
        self,
        mock_get_object,
        mock_available,
        mock_form_class,
        mock_tls_model,
        mock_task,
        mock_render,
    ):
        provision = self.make_provision()
        tls = MagicMock(status="pending")

        mock_get_object.return_value = provision
        mock_available.return_value = ["web"]

        form = MagicMock()
        form.is_valid.return_value = True
        form.cleaned_data = {
            "web": True,
            "api": False,
            "api2": False,
        }
        mock_form_class.return_value = form
        mock_tls_model.objects.get_or_create.return_value = (tls, False)
        mock_render.return_value = HttpResponse()

        request = self.make_request(
            "post",
            "/paas/provision/123/tls/enable/",
        )

        response = views.enable_tls(request, 123)

        form.add_error.assert_called_once_with(
            None,
            "Eine TLS-Operation läuft bereits.",
        )
        tls.save.assert_not_called()
        mock_task.enable_tls_task.delay.assert_not_called()
        self.assertEqual(response.status_code, 200)

    @patch("paas.views.enable_tls_task")
    @patch("paas.views.TLSUploadForm")
    @patch("paas.views.get_available_services")
    @patch("paas.views.get_object_or_404")
    def test_service_not_available_is_rejected(
        self,
        mock_get_object,
        mock_available,
        mock_form_class,
        mock_task,
    ):
        mock_get_object.return_value = self.make_provision()
        mock_available.return_value = ["web"]

        form = MagicMock()
        form.is_valid.return_value = True
        form.cleaned_data = {
            "web": True,
            "api": True,
            "api2": False,
        }
        mock_form_class.return_value = form

        request = self.make_request(
            "post",
            "/paas/provision/123/tls/enable/",
        )

        with self.assertRaises(PermissionDenied):
            views.enable_tls(request, 123)

        mock_task.enable_tls_task.delay.assert_not_called()

    @patch("paas.views.redirect")
    @patch("paas.views.enable_tls_task")
    @patch("paas.views.ProvisionTLS")
    @patch("paas.views.TLSUploadForm")
    @patch("paas.views.get_available_services")
    @patch("paas.views.get_object_or_404")
    def test_celery_start_failure_marks_tls_as_error(
        self,
        mock_get_object,
        mock_available,
        mock_form_class,
        mock_tls_model,
        mock_task,
        mock_redirect,
    ):
        provision = self.make_provision()
        tls = MagicMock(id=42, status="disabled")

        mock_get_object.return_value = provision
        mock_available.return_value = ["web"]

        form = MagicMock()
        form.is_valid.return_value = True
        form.cleaned_data = {
            "web": True,
            "api": False,
            "api2": False,
            "private_key": "key",
            "server_certificate": "cert",
            "fullchain_certificate": "chain",
        }
        mock_form_class.return_value = form
        mock_tls_model.objects.get_or_create.return_value = (tls, False)
        mock_task.delay.side_effect = RuntimeError(
            "Broker unavailable"
        )

        request = self.make_request(
            "post",
            "/paas/provision/123/tls/enable/",
        )

        with self.assertRaises(RuntimeError):
            views.enable_tls(request, 123)

        self.assertEqual(tls.status, "error")
        self.assertEqual(
            tls.log,
            "Celery-Task konnte nicht gestartet werden.",
        )
        tls.save.assert_any_call(
            update_fields=["status", "log"],
        )


class ManageTLSViewTests(TLSViewTestCase):

    @patch("paas.views.render")
    @patch("paas.views.TLSUploadForm")
    @patch("paas.views.get_available_services")
    @patch("paas.views.get_object_or_404")
    def test_manage_tls_renders_existing_tls(
        self,
        mock_get_object,
        mock_available,
        mock_form_class,
        mock_render,
    ):
        provision = self.make_provision()
        tls = MagicMock(status="active")
        provision.tls = tls

        mock_get_object.return_value = provision
        mock_available.return_value = ["web", "api"]
        mock_render.return_value = HttpResponse()

        request = self.make_request(
            "get",
            "/paas/provision/123/tls/",
        )

        response = views.manage_tls(request, 123)

        mock_form_class.assert_called_once_with(
            target_ip="192.168.1.113",
        )
        mock_render.assert_called_once()
        context = mock_render.call_args.args[2]

        self.assertEqual(context["provision"], provision)
        self.assertEqual(context["tls"], tls)
        self.assertEqual(context["available_services"], ["web", "api"])
        self.assertIn("form", context)
        self.assertIn("PLATFORM_NAME", context)
        self.assertEqual(response.status_code, 200)

    @patch("paas.views.render")
    @patch("paas.views.TLSUploadForm")
    @patch("paas.views.get_available_services")
    @patch("paas.views.get_object_or_404")
    @patch("paas.views.ProvisionTLS")
    def test_manage_tls_without_existing_tls(
        self,
        mock_tls_model,
        mock_get_object,
        mock_available,
        mock_form_class,
        mock_render,
    ):
        provision = self.make_provision()

        class TLSDoesNotExist(Exception):
            pass

        mock_tls_model.DoesNotExist = TLSDoesNotExist

        # Zugriff auf provision.tls simuliert das Fehlen des OneToOne-Objekts.
        class ProvisionWithoutTLS:
            id = provision.id
            host = provision.host
            app = provision.app
            status = provision.status

            @property
            def tls(self):
                raise TLSDoesNotExist()

        provision_without_tls = ProvisionWithoutTLS()

        mock_get_object.return_value = provision_without_tls
        mock_available.return_value = ["web"]
        mock_render.return_value = HttpResponse()

        request = self.make_request(
            "get",
            "/paas/provision/123/tls/",
        )

        response = views.manage_tls(request, 123)

        context = mock_render.call_args.args[2]
        self.assertIsNone(context["tls"])
        self.assertEqual(context["provision"], provision_without_tls)
        self.assertEqual(response.status_code, 200)


class DisableTLSViewTests(TLSViewTestCase):

    def make_service(self, enabled=True, tls_status="active"):
        provision = self.make_provision()
        tls = MagicMock(
            status=tls_status,
            provision=provision,
        )
        service = MagicMock(
            enabled=enabled,
            tls=tls,
        )
        service.get_service_display.return_value = "Web"
        return service, tls, provision

    @patch("paas.views.messages.info")
    @patch("paas.views.redirect")
    @patch("paas.views.get_object_or_404")
    def test_already_disabled_service_is_not_scheduled(
        self,
        mock_get_object,
        mock_redirect,
        mock_message,
    ):
        service, tls, provision = self.make_service(enabled=False)
        mock_get_object.return_value = service
        mock_redirect.return_value = HttpResponse(status=302)

        request = self.make_request(
            "post",
            "/tls/service/1/disable/",
        )

        response = views.disable_tls(request, 1)

        mock_message.assert_called_once_with(
            request,
            "Dieser TLS-Dienst ist bereits deaktiviert.",
        )
        tls.save.assert_not_called()
        self.assertEqual(response.status_code, 302)

    @patch("paas.views.messages.error")
    @patch("paas.views.redirect")
    @patch("paas.views.get_object_or_404")
    def test_service_is_not_disabled_when_tls_is_not_active(
        self,
        mock_get_object,
        mock_redirect,
        mock_message,
    ):
        service, tls, provision = self.make_service(
            enabled=True,
            tls_status="pending",
        )
        mock_get_object.return_value = service
        mock_redirect.return_value = HttpResponse(status=302)

        request = self.make_request(
            "post",
            "/tls/service/1/disable/",
        )

        response = views.disable_tls(request, 1)

        mock_message.assert_called_once_with(
            request,
            "Eine TLS-Operation läuft bereits oder TLS ist nicht aktiv.",
        )
        tls.save.assert_not_called()
        self.assertEqual(response.status_code, 302)

    @patch("paas.views.messages.success")
    @patch("paas.views.redirect")
    @patch("paas.views.disable_tls_service_task")
    @patch("paas.views.get_object_or_404")
    def test_successful_disable_schedules_task(
        self,
        mock_get_object,
        mock_task,
        mock_redirect,
        mock_message,
    ):
        service, tls, provision = self.make_service()
        service.id = 55
        mock_get_object.return_value = service
        mock_redirect.return_value = HttpResponse(status=302)

        request = self.make_request(
            "post",
            "/tls/service/55/disable/",
        )

        response = views.disable_tls(request, 55)

        self.assertEqual(tls.status, "pending")
        self.assertIn("Web", tls.log)
        tls.save.assert_called_once_with(
            update_fields=["status", "log", "updated_at"],
        )

        mock_task.delay.assert_called_once_with(55)
        mock_message.assert_called_once()
        self.assertEqual(response.status_code, 302)

    @patch("paas.views.messages.error")
    @patch("paas.views.redirect")
    @patch("paas.views.disable_tls_service_task")
    @patch("paas.views.get_object_or_404")
    def test_celery_failure_restores_active_status(
        self,
        mock_get_object,
        mock_task,
        mock_redirect,
        mock_message,
    ):
        service, tls, provision = self.make_service()
        service.id = 55
        mock_get_object.return_value = service
        mock_redirect.return_value = HttpResponse(status=302)
        mock_task.delay.side_effect = RuntimeError(
            "Broker unavailable"
        )

        request = self.make_request(
            "post",
            "/tls/service/55/disable/",
        )

        response = views.disable_tls(request, 55)

        self.assertEqual(tls.status, "active")
        self.assertIn("RuntimeError", tls.log)
        self.assertIn("Broker unavailable", tls.log)

        tls.save.assert_any_call(
            update_fields=["status", "log", "updated_at"],
        )
        mock_message.assert_called_once_with(
            request,
            "Der Deaktivierungsauftrag konnte nicht gestartet werden.",
        )
        self.assertEqual(response.status_code, 302)