import csv
import io
import json
from .transactions import atomic_brifo
from django.http import HttpResponse
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone
from rest_framework import viewsets, permissions, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.core.permissions import ReadOnlyOrOperator, has_role_at_least
from apps.maps_app.models import ParcelMapGeometry
from apps.people.models import ParcelResident
from apps.works.models import ParcelWorkStatus
from apps.geo_operations.models import GeoAsset
from .models import Sector, Element, Incident, IncidentEvent, Change, MapPreference, ParcelAssessment, RESOURCE_STATES, INCIDENT_STATES, Deployment
from .serializers import SectorSerializer, ElementSerializer, IncidentSerializer, EventSerializer, DeploymentSerializer
from .schema import FIELDS, ROAD_TYPES, ROUTE_TYPES, TACTICAL_TYPES
from .models import PlanningReference


def record(obj, user, action_name, serializer):
    Change.objects.create(entity=obj._meta.model_name,object_id=obj.pk,action=action_name,user=user,
        snapshot=json.loads(json.dumps(serializer(obj).data,cls=DjangoJSONEncoder)))


class DomainViewSet(viewsets.ModelViewSet):
    permission_classes=[ReadOnlyOrOperator]
    pagination_class=None

    def get_object(self):
        if self.request.method in ['PATCH','PUT','DELETE']:
            self.queryset=self.get_queryset().select_for_update()
        return super().get_object()

    @atomic_brifo
    def create(self,request,*args,**kwargs): return super().create(request,*args,**kwargs)
    @atomic_brifo
    def update(self,request,*args,**kwargs): return super().update(request,*args,**kwargs)
    @atomic_brifo
    def destroy(self,request,*args,**kwargs):
        if not has_role_at_least(request.user,'ADMINISTRADOR'): return Response({'detail':'Se requiere administrador para eliminar.'},status=403)
        obj=self.get_object()
        if (isinstance(obj,Incident) and (obj.events.exists() or obj.elements.exists())) or (isinstance(obj,Sector) and (obj.elements.exists() or Incident.objects.filter(sector=obj).exists())) or (isinstance(obj,Element) and obj.routes.exists()):
            return Response({'detail':'Tiene registros asociados; consérvalo para mantener la trazabilidad.'},status=400)
        record(obj,request.user,'delete',self.serializer_class)
        return super().destroy(request,*args,**kwargs)

    def perform_create(self,serializer):
        obj=serializer.save(created_by=self.request.user,updated_by=self.request.user)
        record(obj,self.request.user,'create',self.serializer_class)
        if isinstance(obj,Incident): IncidentEvent.objects.create(incident=obj,text='Detección ficticia' if obj.simulation else 'Detección inicial',user=self.request.user,occurred_at=obj.detected_at)

    def perform_update(self,serializer):
        previous=serializer.instance.status if isinstance(serializer.instance,Incident) else None
        obj=serializer.save(updated_by=self.request.user)
        record(obj,self.request.user,'update',self.serializer_class)
        if isinstance(obj,Incident):
            text=f'Estado: {obj.status}' if previous!=obj.status else 'Actualización del incidente / orientación'
            IncidentEvent.objects.create(incident=obj,text=text,user=self.request.user)

    @action(detail=True,methods=['get'])
    def history(self,request,pk=None):
        obj=self.get_object()
        return Response(list(Change.objects.filter(entity=obj._meta.model_name,object_id=obj.pk).values('action','snapshot','created_at','user_id')[:200]))


class SectorViewSet(DomainViewSet):
    queryset=Sector.objects.all()
    serializer_class=SectorSerializer


class ElementViewSet(DomainViewSet):
    queryset=Element.objects.select_related('geo_asset','sector','incident','resource')
    serializer_class=ElementSerializer
    filterset_fields=['kind','sector','validation','status','incident']
    search_fields=['code','name','description']

    @action(detail=True,methods=['post'],url_path='truck-demo')
    @atomic_brifo
    def truck_demo(self,request,pk=None):
        road=self.get_object()
        if road.kind!='ROAD' or not road.incident_id or not road.incident.simulation:
            raise serializers.ValidationError('Selecciona un camino creado dentro de una simulación.')
        from .serializers import check_geometry
        geometry=road.effective_geometry
        if not geometry:raise serializers.ValidationError('Primero dibuja y guarda el camino.')
        check_geometry(geometry,['LineString'])
        if road.properties.get('classification') in ['Camino restringido','Camino bloqueado']:
            raise serializers.ValidationError('Usa un camino de práctica sin bloqueo ni restricción.')
        truck=Element.objects.filter(incident=road.incident,kind='RESOURCE',properties__resource_type='Aljibe móvil').first()
        if not truck:
            truck=Element.objects.create(code=f'DEMO-ALJIBE-{road.incident_id}',name='Camión ficticio de práctica',kind='RESOURCE',incident=road.incident,validation='PROPOSED',properties={'resource_type':'Aljibe móvil'},created_by=request.user,updated_by=request.user)
            record(truck,request.user,'create',ElementSerializer)
        if not Element.all_objects.filter(code=f'DEMO-CAMION-{road.pk}').exists():
            ElementSerializer(context={'request':request}).validate({'code':f'DEMO-CAMION-{road.pk}','kind':'ROUTE','incident':road.incident,'resource':truck,'geometry':geometry,'properties':{'route_type':'Traslado de aljibe','speed_kmh':15}})
        route,new=Element.all_objects.get_or_create(code=f'DEMO-CAMION-{road.pk}',defaults={
            'name':f'DEMO camión · {road.name}','kind':'ROUTE','incident':road.incident,'resource':truck,
            'geometry':geometry,'validation':'PROPOSED','properties':{'route_type':'Traslado de aljibe','speed_kmh':15},
            'description':'SIMULACIÓN: recorrido ilustrativo sobre el camino dibujado. No habilita una ruta real.',
            'created_by':request.user,'updated_by':request.user})
        if route.is_deleted or route.incident_id!=road.incident_id:raise serializers.ValidationError('La demo anterior fue retirada; crea otro camino para practicar.')
        if new:
            record(route,request.user,'create',ElementSerializer)
            IncidentEvent.objects.create(incident=road.incident,text='EJERCICIO: recorrido de camión preparado sobre camino de práctica.',user=request.user)
        return Response(ElementSerializer(route).data)

    def get_queryset(self):
        qs=super().get_queryset()
        incident=self.request.query_params.get('scope')
        if incident=='prevention': return qs.filter(incident__isnull=True)
        if incident and incident.isdigit(): return qs.filter(incident_id=incident)
        return qs


class IncidentViewSet(DomainViewSet):
    queryset=Incident.objects.all()
    serializer_class=IncidentSerializer
    filterset_fields=['simulation','status']

    @action(detail=True,methods=['get','post'])
    def events(self,request,pk=None):
        obj=self.get_object()
        if request.method=='GET': return Response(EventSerializer(obj.events.all(),many=True).data)
        serializer=EventSerializer(data={**request.data,'incident':obj.pk})
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data,status=201)

    @action(detail=True,methods=['post'],url_path='stop-first-response')
    @atomic_brifo
    def stop_first_response(self,request,pk=None):
        obj=self.get_object()
        reason=str(request.data.get('reason','')).strip()
        if not reason: raise serializers.ValidationError({'reason':'Registra el motivo de suspensión.'})
        obj.first_response_stopped=True
        obj.stop_reason=reason
        obj.status='Vigilancia periférica'
        obj.updated_by=request.user
        obj.save()
        IncidentEvent.objects.create(incident=obj,text='Suspensión de primera intervención: '+reason,user=request.user)
        record(obj,request.user,'stop',self.serializer_class)
        return Response(self.serializer_class(obj).data)


class DeploymentViewSet(DomainViewSet):
    queryset=Deployment.objects.select_related('incident','resource')
    serializer_class=DeploymentSerializer
    filterset_fields=['incident','resource']

    def apply_deployment(self,obj):
        label='SIMULACIÓN: ' if obj.incident.simulation else ''
        IncidentEvent.objects.create(incident=obj.incident,user=self.request.user,text=f'{label}{obj.resource.code}: {obj.status}'+(' · llegada informada' if obj.arrived_at else '')+(' · recurso liberado' if obj.released_at else '')+(f' · {obj.notes}' if obj.notes else ''))
        # Scenario allocations never change the real inventory or its availability.
        if not obj.incident.simulation and obj.resource.kind=='RESOURCE':
            obj.resource.status='Disponible' if obj.released_at else obj.status
            obj.resource.updated_by=self.request.user
            obj.resource.save()
            record(obj.resource,self.request.user,'deployment',ElementSerializer)

    def perform_create(self,serializer):
        super().perform_create(serializer)
        self.apply_deployment(serializer.instance)

    def perform_update(self,serializer):
        super().perform_update(serializer)
        self.apply_deployment(serializer.instance)

    def destroy(self,request,*args,**kwargs):
        return Response({'detail':'Conserva la movilización para trazabilidad; registra su liberación.'},status=405)


class ConfigView(APIView):
    permission_classes=[permissions.IsAuthenticated]
    def get(self,request):
        return Response({'fields':FIELDS,'resource_states':RESOURCE_STATES,'incident_states':INCIDENT_STATES,
            'road_types':ROAD_TYPES,'route_types':ROUTE_TYPES,'tactical_types':TACTICAL_TYPES,
            'planning_reference':PlanningReference.objects.filter(key='BRIFO_FORESTA:2026-2027').values_list('payload',flat=True).first()})


class PreferenceView(APIView):
    permission_classes=[permissions.IsAuthenticated]
    @atomic_brifo
    def get(self,request):
        obj,_=MapPreference.objects.get_or_create(user=request.user)
        return Response({'layers':obj.layers,'filters':obj.filters})
    @atomic_brifo
    def put(self,request):
        layers=request.data.get('layers',[])
        filters=request.data.get('filters',{})
        if not isinstance(layers,list) or len(layers)>40 or not isinstance(filters,dict) or len(json.dumps(request.data))>15000:
            raise serializers.ValidationError('Preferencias inválidas.')
        for layer in layers:
            if not isinstance(layer,dict) or not isinstance(layer.get('id'),str) or ('visible' in layer and not isinstance(layer['visible'],bool)) or ('opacity' in layer and (not isinstance(layer['opacity'],(int,float)) or not 0<=layer['opacity']<=1)):
                raise serializers.ValidationError('Cada capa requiere identificador, visibilidad booleana y opacidad entre 0 y 1.')
        if len({x['id'] for x in layers})!=len(layers) or any(not isinstance(v,(str,int)) or isinstance(v,bool) for v in filters.values()):
            raise serializers.ValidationError('Capas duplicadas o filtros inválidos.')
        obj,_=MapPreference.objects.update_or_create(user=request.user,defaults={'layers':layers,'filters':filters})
        return Response({'layers':obj.layers,'filters':obj.filters})


class TerritoryView(APIView):
    """No personal information; polygon coordinates retain the existing lat/lng format."""
    permission_classes=[ReadOnlyOrOperator]
    def get(self,request):
        residents=set(ParcelResident.objects.filter(is_active=True).values_list('parcela_id',flat=True))
        assessments={a.parcela_id:a for a in ParcelAssessment.objects.all()}
        construction=set(ParcelWorkStatus.objects.values_list('parcela_id',flat=True))
        parcels=[{'id':x.parcela_id,'code':x.parcela.codigo_parcela,'coordinates':x.coordinates,
            'habitability':assessments[x.parcela_id].habitability if x.parcela_id in assessments else 'Habitada' if x.parcela_id in residents else 'Desconocida',
            'buildings':assessments[x.parcela_id].buildings if x.parcela_id in assessments else 0,
            'assessment_notes':assessments[x.parcela_id].notes if x.parcela_id in assessments else '',
            'construction_recorded':x.parcela_id in construction} for x in ParcelMapGeometry.objects.select_related('parcela').exclude(coordinates=None)]
        roads=list(GeoAsset.objects.filter(category__service_type='ROADS',geometry_type='LINE').values('id','code','title','geometry'))
        return Response({'parcels':parcels,'roads':roads,'crs':'EPSG:4326','parcel_coordinate_order':'latitude,longitude (legacy)'})

    @atomic_brifo
    def patch(self,request):
        class AssessmentSerializer(serializers.ModelSerializer):
            class Meta:
                model=ParcelAssessment
                fields=['parcela','habitability','buildings','notes']
        parcel=request.data.get('parcela')
        obj=ParcelAssessment.objects.filter(parcela_id=parcel).first()
        serializer=AssessmentSerializer(obj,data=request.data)
        serializer.is_valid(raise_exception=True)
        obj=serializer.save(updated_by=request.user,**({} if obj else {'created_by':request.user}))
        record(obj,request.user,'update',AssessmentSerializer)
        return Response(serializer.data)


class PhotoView(APIView):
    permission_classes=[ReadOnlyOrOperator]
    def post(self,request):
        from PIL import Image
        from django.core.files.storage import default_storage
        from uuid import uuid4
        upload=request.FILES.get('file')
        if not upload or upload.size>8_000_000: raise serializers.ValidationError('Fotografía requerida, máximo 8 MB.')
        try:
            image=Image.open(upload)
            ext={'JPEG':'jpg','PNG':'png','WEBP':'webp'}.get(image.format)
            if not ext or image.width*image.height>25_000_000: raise ValueError()
            image.verify();upload.seek(0)
        except Exception: raise serializers.ValidationError('Usa una imagen JPEG, PNG o WebP válida de hasta 25 megapíxeles.')
        path=default_storage.save(f'brifo/photos/{uuid4().hex}.{ext}',upload)
        return Response({'url':request.build_absolute_uri(default_storage.url(path))},status=201)


class MapPDFView(APIView):
    """Export the rendered visible map without reloading map tiles during browser print."""
    permission_classes=[permissions.IsAuthenticated]
    def post(self,request):
        if not has_role_at_least(request.user,'CONSULTA'):return Response(status=403)
        from PIL import Image
        from reportlab.pdfgen import canvas
        from reportlab.lib.pagesizes import landscape,A4
        from reportlab.lib.utils import ImageReader
        upload=request.FILES.get('file')
        if not upload or upload.size>12_000_000:raise serializers.ValidationError('Adjunta un plano PNG de hasta 12 MB.')
        try:
            image=Image.open(upload)
            if image.format!='PNG' or image.width*image.height>16_000_000:raise ValueError()
            image.load()
        except Exception:raise serializers.ValidationError('Plano PNG inválido o demasiado grande.')
        output=io.BytesIO();page=landscape(A4);pdf=canvas.Canvas(output,pagesize=page)
        pdf.setTitle(str(request.data.get('title','BRIFO — Plano operacional'))[:200])
        scale=min((page[0]-40)/image.width,(page[1]-40)/image.height)
        w,h=image.width*scale,image.height*scale
        pdf.drawImage(ImageReader(image),(page[0]-w)/2,(page[1]-h)/2,width=w,height=h)
        pdf.showPage();pdf.save()
        response=HttpResponse(output.getvalue(),content_type='application/pdf');response['Content-Disposition']='attachment; filename="brifo-plano.pdf"'
        return response


class ExportView(APIView):
    permission_classes=[ReadOnlyOrOperator]
    def get(self,request):
        kind=request.query_params.get('kind','inventory')
        incident=request.query_params.get('incident')
        scope_incident=Incident.objects.filter(pk=incident).first() if incident else None
        elements=Element.objects.select_related('geo_asset').filter(incident_id=incident) if incident else Element.objects.select_related('geo_asset').filter(incident__isnull=True)
        if kind=='routes':
            features=[{'type':'Feature','geometry':x.effective_geometry,'properties':{'code':x.code,'name':x.name,'validation':x.validation,'simulation':bool(x.incident_id and x.incident.simulation),**x.properties}} for x in elements.filter(kind='ROUTE') if x.effective_geometry]
            response=HttpResponse(json.dumps({'type':'FeatureCollection','simulation':bool(scope_incident and scope_incident.simulation),'scenario':scope_incident.name if scope_incident else None,'features':features},ensure_ascii=False),content_type='application/geo+json')
            response['Content-Disposition']='attachment; filename="brifo-recorridos.geojson"'
            return response
        if kind in ['report','log']:
            obj=Incident.objects.filter(pk=incident).first()
            if not obj: raise serializers.ValidationError('Selecciona un incidente.')
            title=('SIMULACIÓN — ' if obj.simulation else 'EMERGENCIA — ')+obj.name
            rows=[['Fecha','Evento']]+[[timezone.localtime(e.occurred_at).strftime('%d/%m/%Y\n%H:%M:%S'),e.text] for e in obj.events.all()]
        else:
            title='BRIFO — '+('Puntos de vigilancia' if kind=='watch' else 'Inventario de recursos')
            from django.db.models import Q
            elements=Element.objects.select_related('geo_asset','incident').filter(Q(incident__isnull=True)|Q(incident=scope_incident))
            rows=[['Código','Nombre','Estado','Validación','Agua disponible (L)','Ámbito']]
            for x in elements.filter(kind='WATCH') if kind=='watch' else elements.filter(kind__in=['RESOURCE','WATER']):
                rows.append([x.code,x.name,x.status,x.validation,str(ElementSerializer(x).data['available_water_liters']),'SIMULACIÓN' if x.incident_id and x.incident.simulation else 'Emergencia' if x.incident_id else 'Plan preventivo'])
        if kind=='report' or request.query_params.get('format_type')=='pdf':
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.lib.pagesizes import landscape, A4
            from xml.sax.saxutils import escape
            output=io.BytesIO(); styles=getSampleStyleSheet()
            story=[Paragraph(escape(title),styles['Title']),Paragraph(timezone.localtime().strftime('%d/%m/%Y %H:%M'),styles['Normal']),Spacer(1,12)]
            if kind=='report':
                story.extend([Paragraph(escape(f'Estado: {obj.status}. Orientación: {obj.orientation or "sin confirmar"}. Referencia externa: {obj.reference_minutes} min, no garantizada.'),styles['Normal']),Spacer(1,12)])
                story.extend([Paragraph(escape(f'Tipo: {obj.fire_type or "sin registrar"}. Detección: {timezone.localtime(obj.detected_at):%d/%m/%Y %H:%M}. Sector: {obj.sector.name if obj.sector else "sin asignar"}.'),styles['Normal']),Spacer(1,10)])
                allocations=obj.deployments.select_related('resource').all()
                story.extend([Paragraph(escape('Recursos: '+('; '.join(f'{d.resource.code} — {d.status}'+(' (liberado)' if d.released_at else '') for d in allocations) or 'sin movilizaciones registradas')),styles['Normal']),Spacer(1,10)])
            data=[[Paragraph(escape(str(c)).replace('\n','<br/>'),styles['Normal']) for c in row] for row in rows]
            table=Table(data,repeatRows=1,colWidths=[130,600] if len(rows[0])==2 else [55,200,110,100,105,160])
            table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,0),1,'#64748b'),('BOTTOMPADDING',(0,0),(-1,-1),8)]))
            story.append(table)
            SimpleDocTemplate(output,pagesize=landscape(A4),leftMargin=30,rightMargin=30).build(story)
            response=HttpResponse(output.getvalue(),content_type='application/pdf'); ext='pdf'
        else:
            output=io.StringIO();writer=csv.writer(output);writer.writerows([["'"+str(c) if str(c).startswith(('=','+','-','@')) else c for c in row] for row in rows])
            response=HttpResponse('\ufeff'+output.getvalue(),content_type='text/csv; charset=utf-8');ext='csv'
        response['Content-Disposition']=f'attachment; filename="brifo-{kind}.{ext}"'
        return response
