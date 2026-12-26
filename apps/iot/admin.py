from django.contrib import admin
from apps.iot.models import Gate, GateCommand


@admin.register(Gate)
class GateAdmin(admin.ModelAdmin):
    list_display = ['name', 'gateway_uid', 'component_uid', 'enabled', 'last_confirmed_at']
    search_fields = ['name', 'gateway_uid', 'component_uid']
    readonly_fields = ['last_confirmed_at', 'next_command_at']


@admin.register(GateCommand)
class GateCommandAdmin(admin.ModelAdmin):
    list_display = ['command_id', 'gate', 'requested_by', 'status', 'created_at']
    list_filter = ['status', 'gate']
    readonly_fields = [field.name for field in GateCommand._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
