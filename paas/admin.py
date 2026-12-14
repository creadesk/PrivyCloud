from django.contrib import admin
from .models import (
  AppImageTag,
  AppDefinition,
  RemoteHost,
  ProvisionedApp,
  AppEnvVarPerApp,
  AppVolumePerApp,
  ConfigPatch,
  UserDeploymentLimit,
)
from django.contrib import admin
from django_celery_beat.models import (
    PeriodicTask, IntervalSchedule, CrontabSchedule,
    SolarSchedule, ClockedSchedule
)
from paas.tls.models import (
    ProvisionTLS,
    ProvisionTLSService,
)

@admin.register(AppImageTag)
class AppImageTagAdmin(admin.ModelAdmin):
  list_display = ('id', 'tag', 'app_definition')
  search_fields = ('id', 'tag', 'app_definition__display_name')

@admin.register(AppDefinition)
class AppDefinitionAdmin(admin.ModelAdmin):
  list_display = ('id', 'name', 'display_name', 'docker_image', 'command', 'default_duration', 'app_port_intern_web', 'app_port_intern_api', 'app_port_intern_api_2', 'hiddenservice_port_web', 'hiddenservice_port_api', 'hiddenservice_port_api_2', 'use_deploy_user', 'no_hidden_service', 'use_hostpid_namespace', 'super_user_only', 'tor_auth_type')
  search_fields = ('name', 'display_name')


# RemoteHost wird über das PrivyCloud-Frontend verwaltet und ist bewusst
# nicht mehr im Django-Admin registriert.

# SSHCredential und RemoteHost werden ausschließlich über das PrivyCloud-Frontend verwaltet.


@admin.register(ProvisionedApp)
class ProvisionedAppAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'app', 'host', 'status', 'expires_at')
    list_filter = ('status', 'expires_at')
    search_fields = ('user__username', 'app__name', 'host__hostname')

@admin.register(UserDeploymentLimit)
class UserDeploymentLimitAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'max_concurrent_apps', 'max_total_hours_per_day', 'max_duration')
    search_fields = ('user__username',)

@admin.register(AppEnvVarPerApp)
class AppEnvVarPerAppAdmin(admin.ModelAdmin):
  list_display = ('id', 'app', 'key', 'value', 'editable', 'optional')
  list_filter = ('editable',)
  search_fields = ('app__name', 'key')

@admin.register(AppVolumePerApp)
class AppVolumePerAppAdmin(admin.ModelAdmin):
  list_display = ('id', 'app', 'host_path', 'container_path')
  search_fields = ('app__name', 'host_path', 'container_path')

@admin.register(ConfigPatch)
class ConfigPatchAdmin(admin.ModelAdmin):
  list_display = ('id', 'app', 'volume', 'target_file', 'action')
  list_filter = ('action',)
  search_fields = ('app__name', 'volume__app__name', 'target_file')

'''
# Clearnet TLS
@admin.register(ProvisionTLS)
class ProvisionTLSAdmin(admin.ModelAdmin):
  list_display = ('id', 'provision', 'status', 'private_key', 'server_certificate', 'fullchain_certificate', 'log', 'created_at', 'updated_at', 'requested_services')
  search_fields = ('id', 'provision', 'status', 'private_key', 'server_certificate', 'fullchain_certificate', 'log', 'created_at', 'updated_at', 'requested_services')

@admin.register(ProvisionTLSService)
class ProvisionTLSServiceAdmin(admin.ModelAdmin):
  list_display = ('id', 'tls', 'service', 'backend_port', 'tls_port', 'enabled')
  search_fields = ('id', 'tls', 'service', 'backend_port', 'tls_port', 'enabled')
'''

for model in [PeriodicTask, IntervalSchedule, CrontabSchedule, SolarSchedule, ClockedSchedule]:
    try:
        admin.site.unregister(model)
    except admin.sites.NotRegistered:
        pass