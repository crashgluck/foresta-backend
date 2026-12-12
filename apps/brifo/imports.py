import io
import json
import zipfile
from xml.etree import ElementTree as ET
from django.db import transaction
from .transactions import atomic_brifo
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.core.permissions import IsAdminOrSuperAdmin
from .serializers import SectorSerializer, ElementSerializer


def read_features(upload):
    if upload.size>5_000_000: raise serializers.ValidationError('Máximo 5 MB por archivo.')
    raw=upload.read(); name=upload.name.lower()
    if name.endswith('.kmz'):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                candidates=[x for x in archive.infolist() if x.filename.lower().endswith('.kml')]
                if len(candidates)!=1 or candidates[0].file_size>5_000_000: raise ValueError('KMZ requiere un KML de hasta 5 MB.')
                raw=archive.read(candidates[0]);name='import.kml'
        except (zipfile.BadZipFile,ValueError) as exc: raise serializers.ValidationError(str(exc))
    if name.endswith('.kml'):
        if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper(): raise serializers.ValidationError('No se admiten entidades XML.')
        try:
            root=ET.fromstring(raw); features=[]
            ns={'k':'http://www.opengis.net/kml/2.2'}
            for placemark in root.findall('.//k:Placemark',ns):
                title=placemark.findtext('k:name',default='Importado',namespaces=ns)
                geometries=[(tag,geom) for tag in ['Point','LineString','Polygon'] for geom in placemark.findall('.//k:'+tag,ns)]
                if placemark.find('.//k:innerBoundaryIs',ns) is not None:raise serializers.ValidationError('KML con huecos: convierte a polígonos simples antes de importar.')
                if len(geometries)>1:
                    if not all(tag=='LineString' for tag,_ in geometries):raise serializers.ValidationError('MultiGeometry mixto: separa las geometrías en elementos antes de importar.')
                    lines=[[[float(x) for x in token.split(',')[:2]] for token in geom.findtext('.//k:coordinates',default='',namespaces=ns).split()] for _,geom in geometries]
                    features.append({'type':'Feature','geometry':{'type':'MultiLineString','coordinates':lines},'properties':{'name':title}})
                    continue
                for tag in ['Point','LineString','Polygon']:
                    geom=placemark.find('.//k:'+tag,ns)
                    if geom is None: continue
                    coords=geom.findtext('.//k:coordinates',default='',namespaces=ns)
                    points=[[float(x) for x in token.split(',')[:2]] for token in coords.split()]
                    coordinates=points[0] if tag=='Point' else [points] if tag=='Polygon' else points
                    features.append({'type':'Feature','geometry':{'type':tag,'coordinates':coordinates},'properties':{'name':title}})
                    break
            return features
        except (ET.ParseError,ValueError,IndexError) as exc: raise serializers.ValidationError('KML inválido: '+str(exc))
    try: data=json.loads(raw)
    except (ValueError,UnicodeDecodeError): raise serializers.ValidationError('GeoJSON inválido.')
    if data.get('crs'): raise serializers.ValidationError('Exporta primero a WGS84/EPSG:4326 sin CRS personalizado.')
    return data.get('features',[]) if data.get('type')=='FeatureCollection' else [data]


class ImportView(APIView):
    permission_classes=[IsAdminOrSuperAdmin]
    @atomic_brifo
    def post(self,request):
        upload=request.FILES.get('file')
        if not upload: raise serializers.ValidationError('Adjunta GeoJSON, KML o KMZ.')
        features=read_features(upload)
        if not 1<=len(features)<=200: raise serializers.ValidationError('Importa entre 1 y 200 elementos.')
        kind=request.data.get('kind','WATCH')
        if kind not in ['SECTOR','WATCH','ROAD','WATER','WORK']: raise serializers.ValidationError('Tipo de importación no admitido.')
        prefix=str(request.data.get('prefix','IMP')).strip()[:20]
        count=0
        for index,f in enumerate(features):
            p=f.get('properties') or {}
            data={'code':str(p.get('code') or f'{prefix}-{index+1}')[:60], 'name':str(p.get('name') or f'Importado {index+1}')[:180],
                'geometry':f.get('geometry'),'validation':'PENDING'}
            if not data['geometry']: raise serializers.ValidationError(f'Elemento {index+1}: falta geometría.')
            serializer_type=SectorSerializer if kind=='SECTOR' else ElementSerializer
            if kind!='SECTOR':data['kind']=kind
            serializer=serializer_type(data=data)
            serializer.is_valid(raise_exception=True)
            obj=serializer.save(created_by=request.user,updated_by=request.user)
            from .views import record
            record(obj,request.user,'import',serializer_type)
            count+=1
        dry_run=str(request.data.get('dry_run','true')).lower()!='false'
        if dry_run:transaction.set_rollback(True)
        return Response({'count':count,'dry_run':dry_run,'validation':'PENDING'})
