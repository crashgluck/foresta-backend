import json
from pathlib import Path
from django.core.management.base import BaseCommand
from django.db import transaction
from apps.brifo.models import Sector, Element, PlanningReference


class Command(BaseCommand):
    help='Inicializa BRIFO sin coordenadas inventadas, duplicados ni sobrescrituras.'
    def add_arguments(self,parser): parser.add_argument('--dry-run',action='store_true')

    @transaction.atomic
    def handle(self,*args,**options):
        reference=json.loads((Path(__file__).resolve().parents[2]/'data'/'foresta-2026-2027.json').read_text(encoding='utf-8'))
        PlanningReference.objects.get_or_create(key='BRIFO_FORESTA:2026-2027',defaults={'payload':reference})
        created=0;sectors={}
        for source in reference['sectors']:
            code,name,color=source['id'],source['name'],source['color']
            obj,new=Sector.all_objects.get_or_create(code=code,defaults={'name':f'Sector {code} – {name}','color':color,'description':'División interna de coordinación; pendiente de delimitación y validación.'})
            sectors[code]=obj;created+=new
        for source in reference['watch_points']:
            _,new=Element.all_objects.get_or_create(code=f'V{source["id"]}',defaults={'kind':'WATCH','name':source['name'],'sector':sectors[source['sector']],'description':'Ubicación pendiente de posicionamiento manual.','properties':{'risk_category':'Otros'}});created+=new
        for code,name,kind in [('A1','Camión aljibe 1','Aljibe móvil'),('A2','Camión aljibe 2','Aljibe móvil'),('R1','Vehículo de ronda de jefatura BRIFO','Vehículo de ronda'),('R2','Vehículo de ronda de seguridad','Vehículo de ronda'),('D1','Recurso de vigilancia aérea 1','Vigilancia aérea'),('D2','Recurso de vigilancia aérea 2','Vigilancia aérea')]:
            _,new=Element.all_objects.get_or_create(code=code,defaults={'kind':'RESOURCE','name':name,'validation':'PROPOSED','properties':{'resource_type':kind}});created+=new
        for code,name,liters,sector in [('E1','Reserva estática poniente',20000,'A'),('E2','Reserva estática central',30000,'C'),('E3','Reserva estática sur',20000,'D')]:
            _,new=Element.all_objects.get_or_create(code=code,defaults={'kind':'WATER','name':name,'sector':sectors[sector],'validation':'PROPOSED','properties':{'nominal_liters':liters,'available_liters':0},'description':'Propuesta de infraestructura; no representa una reserva existente confirmada.'});created+=new
        if options['dry_run']:transaction.set_rollback(True)
        self.stdout.write(self.style.SUCCESS(f'BRIFO: {created} registros nuevos. Dry-run: {options["dry_run"]}. Catálogos de estados y caminos versionados en schema.py / models.py.'))
