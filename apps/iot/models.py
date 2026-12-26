import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from apps.core.models import TimeStampedModel

uid_validator = RegexValidator(r'^[A-Za-z0-9_-]+$', 'Usa letras, números, guiones o guion bajo.')


class Gate(TimeStampedModel):
    name = models.CharField(max_length=120)
    gateway_uid = models.CharField(max_length=100, validators=[uid_validator])
    node_uid = models.CharField(max_length=100, validators=[uid_validator])
    component_uid = models.CharField(max_length=100, validators=[uid_validator])
    enabled = models.BooleanField(default=True)
    pulse_ms = models.PositiveIntegerField(default=700, validators=[MinValueValidator(50), MaxValueValidator(3000)])
    next_command_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_confirmed_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ['name', 'id']
        constraints = [models.UniqueConstraint(fields=['gateway_uid', 'node_uid', 'component_uid'], name='iot_unique_gate_target')]

    def __str__(self):
        return self.name


class GateCommand(TimeStampedModel):
    command_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    gate = models.ForeignKey(Gate, on_delete=models.PROTECT, related_name='commands')
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    pulse_ms = models.PositiveIntegerField()
    target = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default='pending', choices=[
        ('pending', 'Pendiente'), ('executed', 'Ejecutado'), ('rejected', 'Rechazado'),
        ('timeout', 'Sin confirmación'), ('failed', 'Error de conexión'),
    ])
    detail = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ['-created_at']


class MqttConnectionLease(models.Model):
    """Serialize requests sharing a broker account with fixed client ID, across WSGI workers."""
    key = models.CharField(max_length=100, primary_key=True)
    owner = models.UUIDField(null=True)
    expires_at = models.DateTimeField(null=True)
