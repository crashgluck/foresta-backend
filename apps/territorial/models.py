import uuid

from django.conf import settings
from django.db import models


class TerrainActivation(models.Model):
    """Singleton lock for atomic DEM activation across Passenger/worker processes."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)


class Dataset(models.Model):
    """Derived artifacts only; authoritative community inventory stays in its apps."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=180)
    kind = models.CharField(max_length=20, choices=[(x, x) for x in ['DEM', 'ORTHO', 'DSM', 'VECTOR', 'SATELLITE']])
    source = models.CharField(max_length=180)
    source_url = models.URLField(max_length=1000, blank=True)
    acquired_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    bbox = models.JSONField(default=list)
    resolution_m = models.FloatField(null=True)
    crs = models.CharField(max_length=80, default='EPSG:4326')
    vertical_datum = models.CharField(max_length=100, blank=True)
    license = models.CharField(max_length=250, blank=True)
    metadata = models.JSONField(default=dict)
    # Never serialized. Files reside outside MEDIA_ROOT (authenticated delivery).
    artifact = models.CharField(max_length=500, blank=True)
    checksum = models.CharField(max_length=64, blank=True, db_index=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['-created_at']


class AnalysisJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=30)
    dataset = models.ForeignKey(Dataset, on_delete=models.PROTECT, null=True, blank=True)
    parameters = models.JSONField(default=dict)
    status = models.CharField(max_length=12, default='PENDING', db_index=True)
    progress = models.PositiveSmallIntegerField(default=0)
    result = models.JSONField(default=dict)
    error = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    cancel_requested = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']


class ProviderSnapshot(models.Model):
    key = models.CharField(max_length=64, unique=True)
    provider = models.CharField(max_length=30)
    payload = models.JSONField()
    fetched_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField()


class LayerPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    configuration = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)


class OperationalScenario(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=160)
    configuration = models.JSONField(default=dict)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
