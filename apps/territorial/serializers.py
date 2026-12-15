import math
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from .conf import MAX_BBOX
from .models import Dataset, AnalysisJob, OperationalScenario


def finite(value):
    if not math.isfinite(value):
        raise serializers.ValidationError('Se requiere un número finito.')
    return value


class FiniteFloat(serializers.FloatField):
    def to_internal_value(self, value):
        return finite(super().to_internal_value(value))


class Position(serializers.ListField):
    child = FiniteFloat()
    min_length = 2
    max_length = 2

    def to_internal_value(self, value):
        value = super().to_internal_value(value)
        if not MAX_BBOX[0] <= value[0] <= MAX_BBOX[2] or not MAX_BBOX[1] <= value[1] <= MAX_BBOX[3]:
            raise serializers.ValidationError('Posición fuera del ámbito territorial de Foresta y alrededores.')
        return value


class DatasetSerializer(serializers.ModelSerializer):
    class Meta:
        model = Dataset
        exclude = ['artifact']
        read_only_fields = ['id']


class WeatherQuery(serializers.Serializer):
    position = Position()
    start = serializers.DateField(required=False)
    end = serializers.DateField(required=False)

    def validate(self, attrs):
        start, end = attrs.get('start'), attrs.get('end')
        if bool(start) != bool(end):
            raise serializers.ValidationError('Indica ambas fechas históricas.')
        if start and (start > end or (end - start).days > 30 or start.year < 1940 or end >= timezone.localdate() - timedelta(days=5)):
            raise serializers.ValidationError('Historia: máximo 31 días, desde 1940 y hasta hace 6 días.')
        return attrs


class SatelliteQuery(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    clouds = FiniteFloat(min_value=0, max_value=100, default=25)
    source = serializers.ChoiceField(choices=['cdse', 'earthsearch'], default='cdse')

    def validate(self, attrs):
        if attrs['start'] > attrs['end'] or (attrs['end'] - attrs['start']).days > 30 or attrs['start'].year < 2015 or attrs['end'] > timezone.localdate():
            raise serializers.ValidationError('Consulta Sentinel-2: intervalo máximo de 31 días, entre 2015 y hoy.')
        return attrs


class HydrologyParameters(serializers.Serializer):
    rainfall_mm = FiniteFloat(min_value=0, max_value=1000, default=50)
    runoff_coefficient = FiniteFloat(min_value=0, max_value=1, default=.35)
    stream_threshold_ha = FiniteFloat(min_value=1, max_value=1000, default=5)
    resolution_m = FiniteFloat(min_value=10, max_value=250, default=30)
    rainfall_source = serializers.CharField(max_length=120, default='Escenario hipotético')


class Observer(serializers.Serializer):
    position = Position()
    height_m = FiniteFloat(min_value=0, max_value=100, default=10)
    heading_deg = FiniteFloat(min_value=0, max_value=360, default=0)
    fov_deg = FiniteFloat(min_value=1, max_value=360, default=360)


class ViewshedParameters(serializers.Serializer):
    observers = Observer(many=True, min_length=1, max_length=4)
    target_height_m = FiniteFloat(min_value=0, max_value=100, default=0)
    radius_m = FiniteFloat(min_value=50, max_value=3000, default=2000)
    resolution_m = FiniteFloat(min_value=60, max_value=250, default=60)


class Resource(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    position = Position()
    vehicle_type = serializers.ChoiceField(choices=['ALJIBE', 'RONDA'])
    speed_kmh = FiniteFloat(min_value=1, max_value=60, default=15)


class RouteParameters(serializers.Serializer):
    resources = Resource(many=True, min_length=1, max_length=4)
    destination = Position()
    blocked_road_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=100, default=list)

    def validate_resources(self, value):
        for kind in ['ALJIBE', 'RONDA']:
            if sum(x['vehicle_type'] == kind for x in value) > 2:
                raise serializers.ValidationError('Máximo dos aljibes y dos vehículos de ronda por escenario.')
        return value


class JobCreate(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['HYDROLOGY', 'VIEWSHED', 'ROUTING', 'SATELLITE'])
    dataset = serializers.PrimaryKeyRelatedField(queryset=Dataset.objects.filter(active=True, kind__in=['DEM', 'DSM']), required=False, allow_null=True, default=None)
    parameters = serializers.JSONField()

    def validate(self, attrs):
        if attrs['kind'] != 'SATELLITE' and attrs['dataset'] is None:
            raise serializers.ValidationError('Se requiere un DEM real para este análisis.')
        cls = {'HYDROLOGY': HydrologyParameters, 'VIEWSHED': ViewshedParameters, 'ROUTING': RouteParameters,
            'SATELLITE': SatelliteQuery}[attrs['kind']]
        serializer = cls(data=attrs['parameters'])
        serializer.is_valid(raise_exception=True)
        attrs['parameters'] = serializer.validated_data
        if attrs['kind'] == 'SATELLITE':
            # DateField validates into date objects; JSONField and job deduplication
            # require the same ISO strings before and after database persistence.
            attrs['parameters'] = {
                **attrs['parameters'],
                'start': attrs['parameters']['start'].isoformat(),
                'end': attrs['parameters']['end'].isoformat(),
            }
        return attrs


class JobSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalysisJob
        fields = ['id', 'kind', 'dataset', 'parameters', 'status', 'progress', 'result', 'error',
            'created_at', 'started_at', 'finished_at', 'cancel_requested']


class LayerSetting(serializers.Serializer):
    visible = serializers.BooleanField(default=True)
    opacity = FiniteFloat(min_value=0, max_value=1, default=1)


class PreferenceSerializer(serializers.Serializer):
    layers = serializers.DictField(child=LayerSetting(), default=dict)
    exaggeration = FiniteFloat(min_value=1, max_value=4, default=1)
    mode = serializers.ChoiceField(choices=['2D', '3D'], default='3D')

    def validate_layers(self, value):
        if len(value) > 50:
            raise serializers.ValidationError('Máximo 50 capas por configuración.')
        return value


class ScenarioSerializer(serializers.ModelSerializer):
    class Meta:
        model = OperationalScenario
        fields = ['id', 'name', 'configuration', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_configuration(self, value):
        serializer = RouteParameters(data=value)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data


class ProfileQuery(serializers.Serializer):
    dataset = serializers.PrimaryKeyRelatedField(queryset=Dataset.objects.filter(active=True, kind__in=['DEM', 'DSM']))
    points = serializers.ListField(child=Position(), min_length=2, max_length=100)
    samples = serializers.IntegerField(min_value=2, max_value=256, default=100)
