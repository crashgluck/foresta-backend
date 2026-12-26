from rest_framework import serializers
from apps.iot.models import Gate, GateCommand


class GateSerializer(serializers.ModelSerializer):
    component_type = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()

    class Meta:
        model = Gate
        fields = ['id', 'name', 'gateway_uid', 'node_uid', 'component_uid', 'enabled', 'pulse_ms',
                  'component_type', 'status', 'last_confirmed_at', 'next_command_at']
        read_only_fields = ['last_confirmed_at', 'next_command_at']

    def get_component_type(self, obj):
        return 'relay'

    def get_status(self, obj):
        # Past ACKs never imply current connectivity or physical gate position.
        return 'UNKNOWN' if obj.enabled else 'INACTIVE'


class RelayPulseSerializer(serializers.Serializer):
    pulse_ms = serializers.IntegerField(required=False, min_value=50, max_value=3000)


class GateCommandSerializer(serializers.ModelSerializer):
    class Meta:
        model = GateCommand
        fields = ['command_id', 'gate', 'requested_by', 'pulse_ms', 'target', 'status', 'detail', 'created_at']
