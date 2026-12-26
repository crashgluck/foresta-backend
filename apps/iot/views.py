from django.shortcuts import get_object_or_404
from rest_framework import generics
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsAdminOrSuperAdmin, IsOperatorOrAbove, IsRoleAtLeast
from apps.iot.models import Gate
from apps.iot.serializers import GateSerializer, GateCommandSerializer, RelayPulseSerializer
from apps.iot.services.mqtt import MqttError, pulse_gate


class GateListView(generics.ListCreateAPIView):
    queryset = Gate.objects.all()
    serializer_class = GateSerializer
    pagination_class = None

    def get_permissions(self):
        return [IsAdminOrSuperAdmin() if self.request.method == 'POST' else IsRoleAtLeast()]

    def list(self, request, *args, **kwargs):
        return Response({'ok': True, 'components': self.get_serializer(self.get_queryset(), many=True).data})


class GateDetailView(generics.RetrieveUpdateAPIView):
    queryset = Gate.objects.all()
    serializer_class = GateSerializer
    permission_classes = [IsAdminOrSuperAdmin]
    lookup_url_kwarg = 'component_id'


class GatePulseView(APIView):
    permission_classes = [IsOperatorOrAbove]

    def post(self, request, component_id):
        gate = get_object_or_404(Gate, pk=component_id, enabled=True)
        serializer = RelayPulseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            command = pulse_gate(gate, request.user, serializer.validated_data.get('pulse_ms', gate.pulse_ms))
        except MqttError as exc:
            return Response({'ok': False, 'code': exc.code, 'detail': exc.detail}, status=exc.status)
        return Response({'ok': True, 'action': 'pulse', 'component_id': gate.pk,
                         'detail': command.detail, 'command': GateCommandSerializer(command).data}, status=201)


class GateHistoryView(APIView):
    permission_classes = [IsRoleAtLeast]

    def get(self, request, component_id):
        gate = get_object_or_404(Gate, pk=component_id)
        return Response(GateCommandSerializer(gate.commands.all()[:20], many=True).data)


class UnsupportedRelayView(APIView):
    permission_classes = [IsOperatorOrAbove]

    def post(self, request, component_id):
        return Response({'ok': False, 'detail': 'Los portones solo admiten pulso. Usa la acción pulse.'}, status=405)
