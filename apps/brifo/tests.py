import io
import json
import zipfile
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.geo_operations.models import GeoAssetCategory, GeoAsset
from apps.maps_app.models import ParcelMapGeometry
from apps.parcels.models import Parcel
from .models import Sector, Element, Incident, IncidentEvent, Change


POINT={'type':'Point','coordinates':[-71.27,-32.53]}
LINE={'type':'LineString','coordinates':[[-71.27,-32.53],[-71.269,-32.53],[-71.269,-32.529]]}
POLYGON={'type':'Polygon','coordinates':[[[-71.28,-32.54],[-71.27,-32.54],[-71.27,-32.53],[-71.28,-32.53],[-71.28,-32.54]]]}


class BrifoTests(TestCase):
    def setUp(self):
        self.user=User.objects.create_user(email='brifo@example.invalid',password='Test-Only-1234',role='SUPERADMIN')
        self.client=APIClient();self.client.force_authenticate(self.user)

    def post(self,path,data,expected=201):
        response=self.client.post('/api/v1/brifo/'+path,data,format='json')
        self.assertEqual(response.status_code,expected,response.data)
        return response.data

    def patch(self,path,data,expected=200):
        response=self.client.patch('/api/v1/brifo/'+path,data,format='json')
        self.assertEqual(response.status_code,expected,response.data)
        return response.data

    def road(self):
        return self.post('elements/',{'code':'RD1','name':'Camino QA','kind':'ROAD','geometry':LINE,'validation':'VERIFIED','properties':{'classification':'Camino principal','route_enabled':True}})

    def incident(self,simulation=False):return self.post('incidents/',{'name':'Foco QA','simulation':simulation,'geometry':POINT})

    def test_seed_idempotent_preserves_changes_and_deleted(self):
        call_command('seed_brifo',stdout=io.StringIO());self.assertEqual((Sector.objects.count(),Element.objects.count()),(4,18))
        watch=Element.objects.get(code='V1');watch.name='Inspección modificada';watch.save();watch.delete()
        call_command('seed_brifo',stdout=io.StringIO());self.assertEqual(Element.all_objects.count(),18)
        self.assertEqual(Element.all_objects.get(code='V1').name,'Inspección modificada')
        self.assertFalse(Element.objects.filter(code='V1').exists())

    def test_seed_dry_run(self):
        call_command('seed_brifo',dry_run=True,stdout=io.StringIO());self.assertEqual(Sector.objects.count(),0)
        from .models import PlanningReference
        self.assertEqual(PlanningReference.objects.count(),0)

    def test_truck_demo_uses_only_drawn_simulation_road_and_is_repeatable(self):
        sim=self.incident(True)
        road=self.post('elements/',{'code':'SIMROAD','name':'Camino de práctica','kind':'ROAD','incident':sim['id'],'geometry':LINE})
        route=self.post(f'elements/{road["id"]}/truck-demo/',{},200)
        self.assertEqual(route['geometry'],LINE)
        self.assertEqual(route['properties']['route_type'],'Traslado de aljibe')
        self.assertEqual(route['incident'],sim['id'])
        again=self.post(f'elements/{road["id"]}/truck-demo/',{},200)
        self.assertEqual(route['id'],again['id'])
        self.assertEqual(Element.objects.get(pk=route['resource']).incident_id,sim['id'])
        self.patch(f'elements/{route["id"]}/',{'properties':{'route_type':'Traslado de aljibe','speed_kmh':10}})
        realroad=self.road()
        self.post(f'elements/{realroad["id"]}/truck-demo/',{},400)

    def test_demo_is_repeatable_and_never_changes_real_resources(self):
        real=Element.objects.create(code='A1',name='Aljibe real',kind='RESOURCE',status='Disponible')
        call_command('seed_brifo_demo',dry_run=True,stdout=io.StringIO())
        self.assertEqual(Incident.objects.count(),0)
        call_command('seed_brifo_demo',stdout=io.StringIO())
        scenario=Incident.objects.get(simulation=True)
        self.assertEqual(sum(s['seconds'] for s in scenario.stages),120)
        self.assertIsNone(scenario.geometry)
        scenario.notes='Mi nota de práctica';scenario.save()
        call_command('seed_brifo_demo',stdout=io.StringIO())
        scenario.refresh_from_db();real.refresh_from_db()
        self.assertEqual(scenario.notes,'Mi nota de práctica')
        self.assertEqual(real.status,'Disponible')
        self.assertEqual(Incident.objects.count(),1)
        self.assertEqual(Element.objects.filter(incident=scenario).count(),2)

    def test_demo_flight_reuses_cartography_only_in_simulated_scope(self):
        parcel=Parcel.objects.create(codigo_parcela='QA-1')
        ParcelMapGeometry.objects.create(parcela=parcel,coordinates=[[-32.53,-71.27],[-32.53,-71.269],[-32.529,-71.269]])
        call_command('seed_brifo_demo',stdout=io.StringIO())
        route=Element.objects.get(code='DEMO-VUELO')
        self.assertTrue(route.incident.simulation)
        self.assertEqual(route.properties['route_type'],'Ronda de dron')
        self.assertEqual(route.geometry['coordinates'][0],[-71.27,-32.53])
        self.assertEqual(route.validation,'PROPOSED')

    def test_pixel_reference_is_preserved_without_inventing_geographic_geometry(self):
        from .models import PlanningReference
        call_command('seed_brifo',stdout=io.StringIO())
        sector=Sector.objects.get(code='A');sector.name='Sector editado';sector.color='#123456';sector.geometry=POLYGON;sector.save()
        call_command('seed_brifo',stdout=io.StringIO())
        sector.refresh_from_db()
        self.assertEqual((sector.name,sector.color,sector.geometry),('Sector editado','#123456',POLYGON))
        self.assertEqual(PlanningReference.objects.count(),1)
        reference=self.client.get('/api/v1/brifo/config/').data['planning_reference']
        self.assertEqual(reference['coordinate_system'],'IMAGE_PIXEL')
        self.assertEqual(reference['sectors'][0]['polygon_pixels'][0],[160,70])
        self.assertEqual(reference['mobile_resources'][0]['preferred_sectors'],['A','B'])
        self.assertFalse(reference['reference_image']['georeferenced'])
        self.assertTrue(all(s.geometry is None for s in Sector.objects.exclude(code='A')))
        self.assertFalse(Element.objects.exclude(geometry=None).exists())

    def test_sector_create_update_area_and_overlap(self):
        s=self.post('sectors/',{'code':'QA','name':'QA','geometry':POLYGON});self.assertGreater(s['metrics']['area_m2'],0)
        self.patch(f'sectors/{s["id"]}/',{'name':'QA editado'})
        self.post('sectors/',{'code':'QA2','name':'QA2','geometry':POLYGON},400)

    def test_invalid_bowtie_and_holes_rejected(self):
        bad={'type':'Polygon','coordinates':[[[0,0],[1,1],[0,1],[1,0],[0,0]]]}
        self.post('sectors/',{'code':'BAD','name':'Inválido','geometry':bad},400)
        holes={**POLYGON,'coordinates':POLYGON['coordinates']*2}
        self.post('sectors/',{'code':'BAD','name':'Inválido','geometry':holes},400)

    def test_adjacent_sectors_allowed(self):
        self.post('sectors/',{'code':'QA1','name':'QA1','geometry':POLYGON})
        shifted={'type':'Polygon','coordinates':[[[p[0]+.01,p[1]] for p in POLYGON['coordinates'][0]]]}
        self.post('sectors/',{'code':'QA2','name':'QA2','geometry':shifted})

    def test_point_edit_position_history_and_reload(self):
        p=self.post('elements/',{'code':'VQA','kind':'WATCH','name':'Punto QA','geometry':POINT})
        self.patch(f'elements/{p["id"]}/',{'name':'Editado','geometry':{'type':'Point','coordinates':[-71.271,-32.53]}})
        response=self.client.get(f'/api/v1/brifo/elements/{p["id"]}/')
        self.assertEqual(response.data['name'],'Editado');self.assertEqual(Change.objects.count(),2)

    def test_reported_position_requires_timestamp(self):
        self.post('elements/',{'code':'RQA','kind':'RESOURCE','name':'Recurso','reported_geometry':POINT},400)
        self.post('elements/',{'code':'RQA','kind':'RESOURCE','name':'Recurso','geometry':POINT,'reported_geometry':POINT,'reported_at':timezone.now().isoformat()})

    def test_water_proposals_never_count_available(self):
        data={'code':'EQA','kind':'WATER','name':'Propuesta','geometry':POINT,'status':'Disponible','validation':'PROPOSED','properties':{'nominal_liters':20000,'available_liters':18000}}
        w=self.post('elements/',data);self.assertEqual(w['available_water_liters'],0)
        w=self.patch(f'elements/{w["id"]}/',{'validation':'VERIFIED'});self.assertEqual(w['available_water_liters'],18000)
        self.patch(f'elements/{w["id"]}/',{'properties':{'nominal_liters':10,'available_liters':11}},400)

    def test_verified_geometry_required(self):
        self.post('elements/',{'code':'VQA','kind':'WATCH','name':'Punto','validation':'VERIFIED'},400)

    def test_route_validated_network_only(self):
        route={'code':'RT1','name':'Ronda','kind':'ROUTE','geometry':LINE,'properties':{'speed_kmh':10,'route_type':'Ronda de seguridad'}}
        self.post('elements/',route,400);self.road();r=self.post('elements/',route)
        self.assertGreater(r['metrics']['length_m'],100)
        # A diagonal cutting the road's corner must fail even though both endpoints are on roads.
        self.patch(f'elements/{r["id"]}/',{'geometry':{'type':'LineString','coordinates':[LINE['coordinates'][0],LINE['coordinates'][-1]]}},400)

    def test_restricted_road_not_enabled(self):
        self.post('elements/',{'code':'RD','name':'Bloqueado','kind':'ROAD','geometry':LINE,'validation':'VERIFIED','properties':{'route_enabled':True,'classification':'Camino bloqueado'}},400)

    def test_route_cannot_cross_parcel_or_incident_closure(self):
        self.road()
        parcel=Parcel.objects.create(codigo_parcela='QA-1')
        ParcelMapGeometry.objects.create(parcela=parcel,coordinates=[[-32.5301,-71.2696],[-32.5301,-71.2694],[-32.5299,-71.2694],[-32.5299,-71.2696]])
        route={'code':'RT','name':'Ronda','kind':'ROUTE','geometry':LINE,'properties':{'speed_kmh':10}}
        self.post('elements/',route,400)
        ParcelMapGeometry.objects.all().delete()
        i=self.incident()
        self.post('elements/',{'code':'BLOCK','name':'Bloqueo','kind':'TACTICAL','incident':i['id'],'geometry':LINE,'properties':{'tactical_type':'Camino bloqueado'}})
        self.post('elements/',{**route,'incident':i['id']},400)

    def test_road_edit_invalidates_approval(self):
        road=self.road();changed={**LINE,'coordinates':LINE['coordinates'][::-1]}
        r=self.patch(f'elements/{road["id"]}/',{'geometry':changed});self.assertEqual(r['validation'],'PENDING');self.assertFalse(r['properties']['route_enabled'])

    def test_reuse_existing_road_and_external_geometry_change(self):
        c=GeoAssetCategory.objects.create(name='Vialidad',slug='vialidad',service_type='ROADS',geometry_type='LINE')
        asset=GeoAsset.objects.create(title='Original',category=c,geometry=LINE,geometry_type='LINE')
        r=self.post('elements/',{'code':'RD','name':'Vínculo','kind':'ROAD','geo_asset':asset.pk,'validation':'VERIFIED','properties':{'route_enabled':True}})
        self.assertIsNone(r['geometry']);self.assertEqual(r['effective_geometry'],LINE)
        asset.geometry={**LINE,'coordinates':LINE['coordinates'][::-1]};asset.save()
        r=self.client.get(f'/api/v1/brifo/elements/{r["id"]}/').data
        self.assertEqual(r['validation'],'PENDING');self.assertFalse(r['properties']['route_enabled'])

    def test_multiline_road(self):
        self.post('elements/',{'code':'RD','name':'Multi','kind':'ROAD','geometry':{'type':'MultiLineString','coordinates':[LINE['coordinates']]}})

    def test_air_route_separate_from_ground_network(self):
        self.post('elements/',{'code':'DR','name':'Dron','kind':'ROUTE','geometry':LINE,'properties':{'speed_kmh':20,'route_type':'Ronda de dron'}})

    def test_simulation_is_immutable_and_scoped(self):
        simulated=self.incident(True);real=self.incident()
        self.patch(f'incidents/{simulated["id"]}/',{'simulation':False},400)
        self.post('elements/',{'code':'TACT','name':'Foco ficticio','kind':'TACTICAL','incident':simulated['id'],'geometry':POINT,'properties':{'tactical_type':'Punto de incendio'}})
        self.assertEqual(len(self.client.get('/api/v1/brifo/elements/',{'scope':real['id']}).data),0)
        self.assertEqual(len(self.client.get('/api/v1/brifo/elements/',{'scope':simulated['id']}).data),1)

    def test_deployments_log_and_simulation_does_not_change_inventory(self):
        resource=self.post('elements/',{'code':'R','name':'Vehículo','kind':'RESOURCE','status':'Disponible'})
        sim=self.incident(True);real=self.incident()
        self.post('deployments/',{'resource':resource['id'],'incident':sim['id']})
        self.assertEqual(Element.objects.get(pk=resource['id']).status,'Disponible')
        allocation=self.post('deployments/',{'resource':resource['id'],'incident':real['id']})
        self.assertEqual(Element.objects.get(pk=resource['id']).status,'Movilizado')
        self.patch(f'deployments/{allocation["id"]}/',{'arrived_at':timezone.now().isoformat()})
        self.patch(f'deployments/{allocation["id"]}/',{'released_at':timezone.now().isoformat()})
        self.assertEqual(Element.objects.get(pk=resource['id']).status,'Disponible')
        self.assertEqual(IncidentEvent.objects.filter(incident_id=real['id']).count(),4)

    def test_geographic_route_checkpoints(self):
        self.road()
        r=self.post('elements/',{'code':'RT','name':'Ronda','kind':'ROUTE','geometry':LINE,'properties':{'speed_kmh':10,'control_points':[{'name':'Control 1','geometry':POINT}]}})
        self.patch(f'elements/{r["id"]}/',{'properties':{'speed_kmh':10,'control_points':[{'name':'Fuera','geometry':{'type':'Point','coordinates':[-72,-33]}}]}},400)

    def test_flanks_require_confirmed_orientation(self):
        i=self.incident();e={'code':'FL','name':'Flanco','kind':'TACTICAL','incident':i['id'],'geometry':POINT,'properties':{'tactical_type':'Flanco izquierdo'}}
        self.post('elements/',e,400)
        self.patch(f'incidents/{i["id"]}/',{'orientation':'Cola sur hacia cabeza norte','orientation_confirmed':True})
        self.post('elements/',e)
        self.patch(f'incidents/{i["id"]}/',{'orientation':'Cola norte hacia cabeza sur'})
        self.assertFalse(Incident.objects.get(pk=i['id']).orientation_confirmed)

    def test_stop_and_chronological_log(self):
        i=self.incident();self.post(f'incidents/{i["id"]}/events/',{'text':'Aviso a Bomberos'})
        self.post(f'incidents/{i["id"]}/stop-first-response/',{'reason':'Condiciones exceden capacidad'},200)
        self.assertTrue(Incident.objects.get(pk=i['id']).first_response_stopped)
        events=self.client.get(f'/api/v1/brifo/incidents/{i["id"]}/events/').data
        self.assertEqual(len(events),3)
        self.assertEqual(events[0]['text'],'Detección inicial')

    def test_permissions_readonly_and_anonymous(self):
        self.user.role='CONSULTA';self.user.save()
        self.post('sectors/',{'code':'A','name':'A'},403)
        self.assertEqual(self.client.get('/api/v1/brifo/sectors/').status_code,200)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get('/api/v1/brifo/elements/').status_code,401)

    def test_operator_cannot_delete_or_confirm_jefatura(self):
        s=self.post('sectors/',{'code':'A','name':'A'});i=self.incident()
        self.user.role='OPERADOR';self.user.save()
        self.assertEqual(self.client.delete(f'/api/v1/brifo/sectors/{s["id"]}/').status_code,403)
        self.patch(f'incidents/{i["id"]}/',{'orientation':'sur a norte','orientation_confirmed':True},400)

    def test_preferences_isolated_per_user(self):
        self.client.put('/api/v1/brifo/preferences/',{'layers':[{'id':'water','visible':False}],'filters':{'sector':'A'}},format='json')
        self.assertFalse(self.client.get('/api/v1/brifo/preferences/').data['layers'][0]['visible'])
        other=User.objects.create_user(email='other@example.invalid',password='test',role='CONSULTA');self.client.force_authenticate(other)
        self.assertEqual(self.client.get('/api/v1/brifo/preferences/').data['layers'],[])

    def test_optimistic_concurrency(self):
        s=self.post('sectors/',{'code':'A','name':'A'});self.patch(f'sectors/{s["id"]}/',{'name':'Modificado'})
        self.patch(f'sectors/{s["id"]}/',{'name':'Obsoleto','expected_updated_at':s['updated_at']},400)

    def test_territory_has_no_owner_personal_data_and_assessment_persists(self):
        parcel=Parcel.objects.create(codigo_parcela='QA-1');ParcelMapGeometry.objects.create(parcela=parcel,coordinates=[[-32.53,-71.27],[-32.53,-71.26],[-32.52,-71.26]])
        self.patch('territory/',{'parcela':parcel.pk,'habitability':'No habitada','buildings':2,'notes':'Revisión'})
        response=self.client.get('/api/v1/brifo/territory/').data
        self.assertEqual(response['parcels'][0]['habitability'],'No habitada')
        self.assertNotIn('rut',json.dumps(response));self.assertNotIn('owner',json.dumps(response))

    def test_exports_geojson_csv_pdf(self):
        self.road();self.post('elements/',{'code':'RT','name':'Ronda','kind':'ROUTE','geometry':LINE,'properties':{'speed_kmh':10}})
        i=self.incident(True)
        for kind in ['routes','inventory','watch','log','report']:
            r=self.client.get('/api/v1/brifo/export/',{'kind':kind,**({'incident':i['id']} if kind in ['log','report'] else {})})
            self.assertEqual(r.status_code,200,r.content[:100]);self.assertGreater(len(r.content),20)
            if kind=='report':self.assertTrue(r.content.startswith(b'%PDF'))
            if kind=='routes':self.assertEqual(json.loads(r.content)['type'],'FeatureCollection')
        from PIL import Image
        image=io.BytesIO();Image.new('RGB',(800,500),'#203f40').save(image,format='PNG')
        self.user.role='CONSULTA';self.user.save()
        r=self.client.post('/api/v1/brifo/map-pdf/',{'file':SimpleUploadedFile('plano.png',image.getvalue(),content_type='image/png'),'title':'Plano QA'})
        self.assertEqual(r.status_code,200);self.assertTrue(r.content.startswith(b'%PDF'))

    def test_geojson_import_dry_run_transaction_and_duplicate(self):
        content=json.dumps({'type':'FeatureCollection','features':[{'type':'Feature','geometry':POINT,'properties':{'code':'IMP1','name':'Importado'}}]}).encode()
        def upload(dry):return self.client.post('/api/v1/brifo/import/',{'file':SimpleUploadedFile('test.geojson',content),'kind':'WATCH','dry_run':dry})
        self.assertEqual(upload('true').status_code,200);self.assertEqual(Element.objects.count(),0)
        self.assertEqual(upload('false').status_code,200);self.assertEqual(Element.objects.count(),1)
        self.assertEqual(upload('false').status_code,400);self.assertEqual(Element.objects.count(),1)

    def test_kml_kmz_import_and_xml_entities_rejected(self):
        kml=b'<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><name>Prueba</name><Point><coordinates>-71.27,-32.53,0</coordinates></Point></Placemark></Document></kml>'
        z=io.BytesIO()
        with zipfile.ZipFile(z,'w') as archive:archive.writestr('doc.kml',kml)
        for name,content in [('test.kml',kml),('test.kmz',z.getvalue())]:
            r=self.client.post('/api/v1/brifo/import/',{'file':SimpleUploadedFile(name,content),'dry_run':'true'});self.assertEqual(r.status_code,200,r.data)
        r=self.client.post('/api/v1/brifo/import/',{'file':SimpleUploadedFile('bad.kml',b'<!DOCTYPE kml><kml/>')});self.assertEqual(r.status_code,400)

    def test_invalid_properties_and_photo_rejected(self):
        self.post('elements/',{'code':'E','kind':'WATER','name':'Agua','properties':{'available_liters':-1}},400)
        self.post('elements/',{'code':'W','kind':'WATCH','name':'Riesgo','properties':{'risk_category':'Inventada'}},400)
        r=self.client.post('/api/v1/brifo/photos/',{'file':SimpleUploadedFile('fake.png',b'not a photo')});self.assertEqual(r.status_code,400)


class SQLiteTransactionTests(TransactionTestCase):
    def test_brifo_reserves_sqlite_writer_before_read_and_restores_mode(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from .transactions import atomic_brifo
        connection.ensure_connection()
        previous=getattr(connection,'transaction_mode',None)
        @atomic_brifo
        def write():
            Sector.objects.count()
            Sector.objects.create(code='LOCK-QA',name='Reserva de escritura')
        with CaptureQueriesContext(connection) as queries:write()
        if connection.vendor=='sqlite':
            self.assertEqual(queries[0]['sql'],'BEGIN IMMEDIATE')
            self.assertEqual(connection.transaction_mode,previous)
