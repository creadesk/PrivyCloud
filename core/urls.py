from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path, include

import dashboard.views
from django.conf import settings

import authent.views
import paas.views
from core.settings import STRING_TO_ADMIN_PATH

urlpatterns = [
    path(STRING_TO_ADMIN_PATH, admin.site.urls, name="admin"),
    path('',dashboard.views.dashboard, name="dashboard"),
    path('verify-2fa/', authent.views.verify_2fa, name='verify_2fa'),
    path('register/', authent.views.register_view,name='register'),
    path('user-login/', authent.views.login_view,name='login'),
    path('logout/', authent.views.logout_view,name='logout'),
    path('captcha/', include('captcha.urls')),
    path('paas/hosts/', paas.views.host_list, name='paas_host_list'),
    path('paas/hosts/new/', paas.views.host_create, name='paas_host_create'),
    path('paas/hosts/<int:pk>/edit/', paas.views.host_edit, name='paas_host_edit'),
    path('paas/hosts/<int:pk>/delete/', paas.views.host_delete, name='paas_host_delete'),
    path('paas/hosts/<int:pk>/test/', paas.views.host_connection_test, name='paas_host_test'),
    path('paas/ssh-credentials/', paas.views.credential_list, name='paas_credential_list'),
    path('paas/ssh-credentials/new/', paas.views.credential_create, name='paas_credential_create'),
    path('paas/ssh-credentials/<int:pk>/edit/', paas.views.credential_edit, name='paas_credential_edit'),
    path('paas/ssh-credentials/<int:pk>/delete/', paas.views.credential_delete, name='paas_credential_delete'),
    path('paas/ssh-credentials/rotate-encryption-key/', paas.views.ssh_encryption_key_rotation, name='paas_ssh_encryption_key_rotation'),
    path('paas/',paas.views.my_apps, name="paas_my_apps"),
    path('paas/select_app',paas.views.select_app, name="paas_select_app"),
    path('paas/deploy_app',paas.views.deploy_app, name="paas_deploy_app"),
    path('paas/delete_app/<int:pk>/', paas.views.delete_app, name="paas_delete_app"),
    path('paas/stop_app/<int:pk>/', paas.views.stop_app, name="paas_stop_app"),
    path('paas/start_app/<int:pk>/', paas.views.start_app, name="paas_start_app"),
    path('paas/update_app', paas.views.update_provisioned_app, name='update_provisioned_app'),
    path('paas/images',paas.views.images, name="paas_images"),
    path('paas/delete-image/<int:host_id>/<str:image_id>/',paas.views.delete_image,name='paas_delete_image'),
    path('paas/provision/<int:provision_id>/docker-logs/',paas.views.docker_logs,name='docker_logs'),
    path('paas/app-logs/<int:pk>/', paas.views.application_logs, name='app_logs'),
    path('paas/data-corpses/',paas.views.data_corpses, name="paas_data_corpses"),
    path('paas/data-corpses/mark-delete/', paas.views.mark_delete, name="paas_mark_delete"),
    path('log_cleanup/<int:host_id>/', paas.views.paas_log_cleanup, name='paas_log_cleanup'),
    path('paas/data-export-select/',paas.views.data_export_select, name="paas_data_export_select"),
    path('paas/data-export-app-def/',paas.views.data_export_app_def, name="paas_data_export_app_def"),
    path("paas/export-download/", paas.views.download_app_export, name="paas_download_app_export"),
    path('paas/data-import-app-def/',paas.views.data_import_app_def, name="paas_data_import_app_def"),
    path('paas/data-import-success/', paas.views.data_import_success, name='paas_data_import_app_def_success'),
    path("paas/provision/<int:provision_id>/tls/", paas.views.manage_tls, name="paas_manage_tls",),
    path("paas/provision/<int:provision_id>/tls/enable/", paas.views.enable_tls, name="paas_enable_tls",),
    path("paas/tls/service/<int:service_id>/disable/", paas.views.disable_tls, name="paas_disable_tls",),

]

#this is only for development purpose
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
