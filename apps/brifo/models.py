import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import BaseDomainModel


VALIDATION = [('PENDING', 'Pendiente de validación'), ('PROPOSED', 'Propuesto'), ('VERIFIED', 'Verificado')]
RESOURCE_STATES = [(x, x) for x in ['Disponible', 'En ronda', 'Movilizado', 'En intervención', 'En abastecimiento', 'Fuera de servicio', 'En mantenimiento', 'No disponible']]
INCIDENT_STATES = [(x, x) for x in ['Alerta recibida', 'En evaluación', 'Primera intervención', 'Organismos externos movilizados', 'Bomberos en terreno', 'Traspaso operacional', 'Vigilancia periférica', 'Incidente finalizado']]


class PlanningReference(models.Model):
    key = models.CharField(max_length=80, unique=True)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)


class Sector(BaseDomainModel):
    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=180)
    color = models.CharField(max_length=9, default='#3878c8')
    geometry = models.JSONField(null=True, blank=True)
    validation = models.CharField(max_length=12, choices=VALIDATION, default='PENDING')
    description = models.TextField(blank=True)

    class Meta:
        ordering = ['code']


def default_stages():
    return [{'name': name, 'seconds': seconds} for name, seconds in [
        ('Detección ficticia', 30), ('Activación de alerta', 60), ('Movilización de recursos', 120),
        ('Evaluación de accesos', 60), ('Primera respuesta', 300), ('Llegada simulada de Bomberos', 180),
        ('Traspaso operacional', 60), ('Vigilancia periférica', 120)]]


class Incident(BaseDomainModel):
    code = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=180)
    simulation = models.BooleanField(default=False, db_index=True)
    detected_at = models.DateTimeField(default=timezone.now)
    fire_type = models.CharField(max_length=100, blank=True)
    geometry = models.JSONField(null=True, blank=True)
    sector = models.ForeignKey(Sector, null=True, blank=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=60, choices=INCIDENT_STATES, default='Alerta recibida')
    reference_minutes = models.PositiveIntegerField(default=15)
    orientation = models.CharField(max_length=180, blank=True, help_text='Referencia desde la cola hacia la cabeza')
    orientation_confirmed = models.BooleanField(default=False)
    first_response_stopped = models.BooleanField(default=False)
    stop_reason = models.TextField(blank=True)
    stages = models.JSONField(default=default_stages, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-detected_at']


class Element(BaseDomainModel):
    KINDS = [(x, label) for x, label in [('WATCH', 'Vigilancia y riesgo'), ('RESOURCE', 'Recurso móvil'),
        ('WATER', 'Reserva de agua'), ('ROAD', 'Camino'), ('ROUTE', 'Recorrido'), ('TACTICAL', 'Anotación táctica'), ('WORK', 'Trabajo preventivo')]]
    code = models.CharField(max_length=60, unique=True)
    name = models.CharField(max_length=180)
    kind = models.CharField(max_length=12, choices=KINDS, db_index=True)
    subtype = models.CharField(max_length=80, blank=True)
    sector = models.ForeignKey(Sector, null=True, blank=True, on_delete=models.PROTECT, related_name='elements')
    incident = models.ForeignKey(Incident, null=True, blank=True, on_delete=models.PROTECT, related_name='elements')
    # Existing roads remain authoritative: no copy of their geometry or inventory.
    geo_asset = models.OneToOneField('geo_operations.GeoAsset', null=True, blank=True, on_delete=models.PROTECT, related_name='brifo_record')
    road_geometry_hash = models.CharField(max_length=64, blank=True)
    geometry = models.JSONField(null=True, blank=True)
    reported_geometry = models.JSONField(null=True, blank=True)
    reported_at = models.DateTimeField(null=True, blank=True)
    position_source = models.CharField(max_length=20, choices=[('MANUAL', 'Informada manualmente'), ('VERIFIED', 'Verificada en terreno')], default='MANUAL')
    color = models.CharField(max_length=9, default='#3878c8')
    validation = models.CharField(max_length=12, choices=VALIDATION, default='PENDING')
    status = models.CharField(max_length=40, default='No disponible')
    description = models.TextField(blank=True)
    observations = models.TextField(blank=True)
    last_inspection = models.DateField(null=True, blank=True)
    next_review = models.DateField(null=True, blank=True)
    priority = models.CharField(max_length=12, choices=[('LOW', 'Baja'), ('MEDIUM', 'Media'), ('HIGH', 'Alta'), ('CRITICAL', 'Crítica')], default='MEDIUM')
    resource = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='routes')
    # Typed operational attributes, validated by the API; documented in schema/ manual.
    properties = models.JSONField(default=dict, blank=True)
    photos = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['kind', 'code']

    @property
    def effective_geometry(self):
        return self.geo_asset.geometry if self.geo_asset_id else self.geometry


class IncidentEvent(models.Model):
    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name='events')
    occurred_at = models.DateTimeField(default=timezone.now)
    text = models.TextField()
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ['occurred_at', 'id']


class Deployment(BaseDomainModel):
    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name='deployments')
    resource = models.ForeignKey(Element, on_delete=models.PROTECT, related_name='deployments')
    status = models.CharField(max_length=40, choices=RESOURCE_STATES, default='Movilizado')
    deployed_at = models.DateTimeField(default=timezone.now)
    arrived_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering=['deployed_at']
        constraints=[models.UniqueConstraint(fields=['incident','resource'],name='brifo_unique_deployment')]


class Change(models.Model):
    entity = models.CharField(max_length=30)
    object_id = models.PositiveBigIntegerField()
    action = models.CharField(max_length=20)
    snapshot = models.JSONField(default=dict)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class MapPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    layers = models.JSONField(default=list)
    filters = models.JSONField(default=dict)


class ParcelAssessment(BaseDomainModel):
    parcela = models.OneToOneField('parcels.Parcel', on_delete=models.PROTECT, related_name='brifo_assessment')
    habitability = models.CharField(max_length=20, choices=[('Habitada','Habitada'),('No habitada','No habitada'),('Desconocida','Desconocida')], default='Desconocida')
    buildings = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)
