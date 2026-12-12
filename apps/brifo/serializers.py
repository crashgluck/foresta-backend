import math
import re
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from .models import Sector, Element, Incident, IncidentEvent, RESOURCE_STATES, Deployment
from .geometry import validate_geometry, overlaps, validate_road_route, geometry_hash, legacy_polygon, distance_to_segment
from .schema import FIELDS


def check_geometry(g, allowed=None):
    try: return validate_geometry(g,allowed)
    except (DjangoValidationError, TypeError, KeyError, ValueError) as exc:
        raise serializers.ValidationError({'geometry': getattr(exc,'messages',[str(exc)])})


class DomainSerializer(serializers.ModelSerializer):
    expected_updated_at = serializers.DateTimeField(write_only=True, required=False)

    def validate(self, attrs):
        expected=attrs.pop('expected_updated_at',None)
        if self.instance and expected and expected != self.instance.updated_at:
            raise serializers.ValidationError('Otro usuario modificó este registro. Recarga antes de guardar.')
        if 'color' in attrs and not re.fullmatch(r'#[0-9a-fA-F]{6}',attrs['color']):
            raise serializers.ValidationError({'color':'Usa un color #RRGGBB.'})
        if 'code' in attrs and hasattr(self.Meta.model,'all_objects') and self.Meta.model.all_objects.filter(code=attrs['code']).exclude(pk=getattr(self.instance,'pk',None)).exists():
            raise serializers.ValidationError({'code':'El código ya existe, incluido el historial de registros eliminados.'})
        return attrs


class SectorSerializer(DomainSerializer):
    metrics = serializers.SerializerMethodField()
    class Meta:
        model=Sector
        exclude=['is_deleted','deleted_at','created_by','updated_by']
        read_only_fields=['created_at','updated_at']

    def get_metrics(self,obj): return validate_geometry(obj.geometry) if obj.geometry else None

    def validate(self,attrs):
        attrs=super().validate(attrs)
        g=attrs.get('geometry',getattr(self.instance,'geometry',None))
        check_geometry(g,['Polygon'])
        if attrs.get('validation',getattr(self.instance,'validation','PENDING'))=='VERIFIED' and not g:
            raise serializers.ValidationError({'geometry':'Posiciona el sector antes de verificar.'})
        if g:
            for other in Sector.objects.exclude(pk=getattr(self.instance,'pk',None)).exclude(geometry=None):
                if overlaps(g,other.geometry): raise serializers.ValidationError({'geometry':f'Superposición con {other.name}.'})
        return attrs


class ElementSerializer(DomainSerializer):
    effective_geometry=serializers.JSONField(read_only=True)
    metrics=serializers.SerializerMethodField()
    available_water_liters=serializers.SerializerMethodField()
    class Meta:
        model=Element
        exclude=['is_deleted','deleted_at','created_by','updated_by']
        read_only_fields=['created_at','updated_at','road_geometry_hash']

    def to_representation(self,obj):
        data=super().to_representation(obj)
        if obj.kind=='ROAD' and obj.validation=='VERIFIED' and (obj.road_geometry_hash!=geometry_hash(obj.effective_geometry) or (obj.geo_asset_id and (obj.geo_asset.is_deleted or not obj.geo_asset.is_active or obj.geo_asset.operational_status!='ACTIVE'))):
            data['validation']='PENDING'
            data['properties']={**data['properties'],'route_enabled':False}
        return data

    def get_metrics(self,obj): return validate_geometry(obj.effective_geometry) if obj.effective_geometry else None
    def get_available_water_liters(self,obj):
        return obj.properties.get('available_liters',0) if obj.kind=='WATER' and obj.validation=='VERIFIED' and obj.status=='Disponible' else 0

    def validate(self,attrs):
        attrs=super().validate(attrs)
        def val(key,default=None): return attrs.get(key,getattr(self.instance,key,default))
        kind=val('kind')
        if self.instance and any(key in attrs and attrs[key] != getattr(self.instance,key) for key in ['kind','incident','geo_asset']):
            raise serializers.ValidationError('El tipo, incidente y vínculo territorial no se pueden cambiar; crea otro registro.')
        asset=val('geo_asset')
        g=asset.geometry if asset else val('geometry')
        if asset and (kind!='ROAD' or asset.geometry_type!='LINE' or asset.category.service_type!='ROADS'):
            raise serializers.ValidationError({'geo_asset':'Selecciona un camino de la infraestructura existente.'})
        if asset and Element.all_objects.filter(geo_asset=asset).exclude(pk=getattr(self.instance,'pk',None)).exists():
            raise serializers.ValidationError({'geo_asset':'Este camino ya tiene un registro BRIFO; revisa también el historial de eliminados.'})
        if asset and val('geometry'): raise serializers.ValidationError({'geometry':'Edita la geometría original en Infraestructura; BRIFO reutiliza el vínculo.'})
        types={'WATCH':['Point'],'RESOURCE':['Point'],'WATER':['Point'],'ROAD':['LineString','MultiLineString'],'ROUTE':['LineString']}
        check_geometry(g,types.get(kind))
        check_geometry(val('reported_geometry'),['Point'])
        if val('reported_geometry') and not val('reported_at'):
            raise serializers.ValidationError({'reported_at':'Indica cuándo se informó o verificó la posición.'})
        if val('validation')=='VERIFIED' and not g:
            raise serializers.ValidationError({'geometry':'Ubicación obligatoria para verificar.'})
        if kind in ['RESOURCE','WATER'] and val('status','No disponible') not in dict(RESOURCE_STATES):
            raise serializers.ValidationError({'status':'Estado de disponibilidad inválido.'})
        p=val('properties',{})
        if not isinstance(p,dict): raise serializers.ValidationError({'properties':'Se requiere un objeto.'})
        fields={f['key']:f for f in FIELDS.get(kind,[])}
        if p.keys()-fields.keys(): raise serializers.ValidationError({'properties':'Atributos desconocidos: '+', '.join(p.keys()-fields.keys())})
        for key,value in p.items():
            f=fields[key]
            if f['type']=='number' and (isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0):
                raise serializers.ValidationError({'properties':f'{f["label"]}: usa un número positivo o cero.'})
            if f['type']=='boolean' and not isinstance(value,bool): raise serializers.ValidationError({'properties':f'{key}: usa verdadero/falso.'})
            if f['type'] in ['text','select'] and (not isinstance(value,str) or len(value)>5000): raise serializers.ValidationError({'properties':f'{key}: texto inválido.'})
            if f.get('choices') and value not in f['choices']: raise serializers.ValidationError({'properties':f'{key}: opción inválida.'})
            if f['type']=='checkpoints':
                if not isinstance(value,list) or len(value)>100:raise serializers.ValidationError({'properties':'Máximo 100 puntos de control.'})
                for cp in value:
                    if not isinstance(cp,dict) or not isinstance(cp.get('name'),str) or not 1<=len(cp['name'])<=180:raise serializers.ValidationError({'properties':'Cada control requiere nombre.'})
                    check_geometry(cp.get('geometry'),['Point'])
                    if not cp.get('geometry') or not g or min(distance_to_segment(cp['geometry']['coordinates'],a,b) for a,b in zip(g['coordinates'],g['coordinates'][1:]))>5:
                        raise serializers.ValidationError({'properties':'Los controles deben estar sobre el recorrido (tolerancia 5 m).'})
        if kind=='WATER' and p.get('available_liters',0)>p.get('nominal_liters',0): raise serializers.ValidationError({'properties':'Volumen disponible superior a la capacidad nominal.'})
        if kind=='ROAD' and p.get('route_enabled') and (val('validation')!='VERIFIED' or not g or p.get('classification') in ['Camino restringido','Camino bloqueado']):
            raise serializers.ValidationError({'properties':'Para habilitar una ruta valida un camino sin bloqueo ni restricción.'})
        if kind=='ROAD' and val('validation')=='VERIFIED' and ('validation' in attrs or not self.instance):
            attrs['road_geometry_hash']=geometry_hash(g)
        photos=val('photos',[])
        request=self.context.get('request')
        media_origin=request.build_absolute_uri('/media/') if request else '/media/'
        if not isinstance(photos,list) or len(photos)>12 or any(not isinstance(x,str) or not x.startswith(('https://','/media/',media_origin)) or len(x)>2000 for x in photos):
            raise serializers.ValidationError({'photos':'Hasta 12 enlaces HTTPS o archivos /media/.'})
        incident=val('incident')
        if kind=='TACTICAL' and not incident: raise serializers.ValidationError({'incident':'Las anotaciones tácticas requieren un incidente o simulación.'})
        if kind=='TACTICAL' and p.get('tactical_type') in ['Flanco izquierdo','Flanco derecho'] and not (incident.orientation and incident.orientation_confirmed):
            raise serializers.ValidationError({'properties':'Jefatura debe confirmar orientación cola → cabeza; usa una referencia cardinal mientras tanto.'})
        resource=val('resource')
        if resource and (resource.kind!='RESOURCE' or resource.incident_id not in [None,incident.pk if incident else None]):
            raise serializers.ValidationError({'resource':'Selecciona un recurso del mismo ámbito.'})
        if kind=='ROUTE' and g:
            if not p.get('speed_kmh') or p['speed_kmh']>200: raise serializers.ValidationError({'properties':'Velocidad referencial entre 0 y 200 km/h.'})
            if p.get('route_type')!='Ronda de dron':
                roads=Element.objects.filter(kind='ROAD',validation='VERIFIED',incident__isnull=True,properties__route_enabled=True).exclude(properties__classification__in=['Camino restringido','Camino bloqueado']).select_related('geo_asset')
                from django.db.models import Q
                if incident and incident.simulation:
                    from types import SimpleNamespace
                    # A training road is illustrative and never becomes an approved real road.
                    training=Element.objects.filter(kind='ROAD',incident=incident).select_related('geo_asset')
                    roads=list(roads)+[SimpleNamespace(effective_geometry=r.effective_geometry,road_geometry_hash=geometry_hash(r.effective_geometry),geo_asset_id=None) for r in training if r.effective_geometry and r.properties.get('classification') not in ['Camino restringido','Camino bloqueado']]
                from apps.maps_app.models import ParcelMapGeometry
                closures=Element.objects.filter(Q(incident__isnull=True)|Q(incident=incident) if incident else Q(incident__isnull=True)).filter(Q(kind='ROAD',properties__classification__in=['Camino bloqueado','Camino restringido'])|Q(kind='TACTICAL',properties__tactical_type='Camino bloqueado')).select_related('geo_asset')
                parcel_rings=[legacy_polygon(x) for x in ParcelMapGeometry.objects.exclude(coordinates=None).values_list('coordinates',flat=True)]
                try: validate_road_route(g,roads,[e.effective_geometry for e in closures],parcel_rings)
                except DjangoValidationError as exc: raise serializers.ValidationError({'geometry':exc.messages})
        if self.instance and kind=='ROAD' and g != self.instance.effective_geometry:
            # Geometry edits invalidate an earlier explicit route approval.
            attrs['validation']='PENDING'
            attrs['properties']={**p,'route_enabled':False}
        return attrs


class IncidentSerializer(DomainSerializer):
    class Meta:
        model=Incident
        exclude=['is_deleted','deleted_at','created_by','updated_by']
        read_only_fields=['code','created_at','updated_at','first_response_stopped','stop_reason']

    def validate(self,attrs):
        attrs=super().validate(attrs)
        if self.instance and 'simulation' in attrs and attrs['simulation']!=self.instance.simulation:
            raise serializers.ValidationError({'simulation':'Un escenario simulado nunca se convierte en emergencia real.'})
        check_geometry(attrs.get('geometry'),['Point'])
        if not 1<=attrs.get('reference_minutes',15)<=240: raise serializers.ValidationError({'reference_minutes':'Usa entre 1 y 240 minutos.'})
        orientation=attrs.get('orientation',getattr(self.instance,'orientation',''))
        confirmed=attrs.get('orientation_confirmed',getattr(self.instance,'orientation_confirmed',False))
        if confirmed and not orientation: raise serializers.ValidationError({'orientation':'Describe la referencia cola → cabeza.'})
        if confirmed and (not self.instance or orientation!=self.instance.orientation or not self.instance.orientation_confirmed):
            user=self.context.get('request').user if self.context.get('request') else None
            if user and user.role not in ['ADMINISTRADOR','SUPERADMIN'] and user.actor_type not in ['JEFE_SEGURIDAD_OPERACIONAL','GERENTE_GENERAL','ADMIN_SISTEMA']:
                raise serializers.ValidationError({'orientation_confirmed':'La orientación debe confirmarla jefatura o administración.'})
        if self.instance and orientation!=self.instance.orientation and 'orientation_confirmed' not in attrs: attrs['orientation_confirmed']=False
        if 'stages' in attrs:
            stages=attrs['stages']
            if not isinstance(stages,list) or not 1<=len(stages)<=50: raise serializers.ValidationError({'stages':'Usa entre 1 y 50 etapas.'})
            for s in stages:
                if not isinstance(s,dict) or not isinstance(s.get('name'),str) or not s['name'] or not isinstance(s.get('seconds'),int) or not 1<=s['seconds']<=86400:
                    raise serializers.ValidationError({'stages':'Cada etapa requiere nombre y duración entera de 1 a 86400 segundos.'})
        return attrs


class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model=IncidentEvent
        fields=['id','incident','occurred_at','text','user']
        read_only_fields=['user']


class DeploymentSerializer(DomainSerializer):
    resource_code=serializers.CharField(source='resource.code',read_only=True)
    resource_name=serializers.CharField(source='resource.name',read_only=True)
    simulation=serializers.BooleanField(source='incident.simulation',read_only=True)
    class Meta:
        model=Deployment
        exclude=['is_deleted','deleted_at','created_by','updated_by']
        read_only_fields=['created_at','updated_at']

    def validate(self,attrs):
        attrs=super().validate(attrs)
        incident=attrs.get('incident',getattr(self.instance,'incident',None))
        resource=attrs.get('resource',getattr(self.instance,'resource',None))
        if self.instance and any(key in attrs and attrs[key]!=getattr(self.instance,key) for key in ['incident','resource']):
            raise serializers.ValidationError('No se puede cambiar el incidente o recurso de una movilización.')
        if resource and (resource.kind not in ['RESOURCE','WATER'] or resource.incident_id not in [None,incident.pk]):
            raise serializers.ValidationError({'resource':'Selecciona un recurso del plan base o de este incidente.'})
        deployed=attrs.get('deployed_at',getattr(self.instance,'deployed_at',None))
        arrived=attrs.get('arrived_at',getattr(self.instance,'arrived_at',None))
        released=attrs.get('released_at',getattr(self.instance,'released_at',None))
        if deployed and ((arrived and arrived<deployed) or (released and released<deployed)):
            raise serializers.ValidationError('Llegada y liberación deben ser posteriores a la movilización.')
        return attrs
