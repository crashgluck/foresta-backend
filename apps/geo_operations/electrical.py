"""Potential topology only. Inventory geometry and operational state are never changed."""
from collections import defaultdict, deque

from rest_framework import serializers

from apps.brifo.models import Sector
from apps.geo_operations.models import GeoAsset


class ElectricalSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['POLE', 'SEGMENT', 'SOURCE', 'EQUIPMENT', 'BACKUP', 'UNKNOWN'], default='UNKNOWN')
    installation_type = serializers.ChoiceField(choices=['OVERHEAD', 'UNDERGROUND', 'UNKNOWN'], default='UNKNOWN')
    start_node = serializers.IntegerField(min_value=1, allow_null=True, default=None)
    end_node = serializers.IntegerField(min_value=1, allow_null=True, default=None)
    circuit = serializers.CharField(max_length=120, allow_blank=True, default='')
    connection_status = serializers.ChoiceField(choices=['CLOSED', 'OPEN', 'UNKNOWN'], default='UNKNOWN')
    validation = serializers.ChoiceField(choices=['PENDING', 'PROPOSED', 'VERIFIED'], default='PENDING')
    source = serializers.CharField(max_length=500, allow_blank=True, default='')
    information_date = serializers.DateField(allow_null=True, default=None)
    supplied_assets = serializers.ListField(child=serializers.IntegerField(min_value=1), default=list)
    supplied_sectors = serializers.ListField(child=serializers.IntegerField(min_value=1), default=list)
    # Backup units are recorded but never become automatic sources.
    notes = serializers.CharField(max_length=2000, allow_blank=True, default='')


def validate_inventory_properties(properties, geometry, asset_id=None):
    if not isinstance(properties, dict):
        raise serializers.ValidationError({'properties': 'Debe ser un objeto JSON.'})
    properties = dict(properties)
    located = properties.get('located_sector')
    if located is not None and (type(located) is not int or not Sector.objects.filter(pk=located).exists()):
        raise serializers.ValidationError({'properties': 'Sector de ubicación inexistente.'})
    if 'electrical' not in properties:
        return properties
    field = ElectricalSerializer(data=properties['electrical'])
    field.is_valid(raise_exception=True)
    profile = dict(field.validated_data)
    if profile['information_date']:
        profile['information_date'] = profile['information_date'].isoformat()
    kind = profile['kind']
    if kind != 'UNKNOWN' and geometry['type'] != ('LineString' if kind == 'SEGMENT' else 'Point'):
        raise serializers.ValidationError({'properties': 'Los tramos requieren línea; los nodos y equipos, punto.'})
    if kind != 'SEGMENT' and (profile['start_node'] or profile['end_node']):
        raise serializers.ValidationError({'properties': 'Solo un tramo tiene nodos de inicio y término.'})
    endpoints = [profile[k] for k in ['start_node', 'end_node'] if profile[k]]
    if len(endpoints) == 2 and endpoints[0] == endpoints[1]:
        raise serializers.ValidationError({'properties': 'El inicio y término deben ser nodos diferentes.'})
    for node in GeoAsset.objects.filter(pk__in=endpoints):
        if node.pk == asset_id or node.geometry_type != 'POINT' or node.properties.get('electrical', {}).get('kind') not in ['POLE', 'SOURCE', 'EQUIPMENT', 'BACKUP']:
            raise serializers.ValidationError({'properties': 'Los extremos deben referir nodos eléctricos registrados.'})
    if GeoAsset.objects.filter(pk__in=endpoints).count() != len(set(endpoints)):
        raise serializers.ValidationError({'properties': 'Nodo eléctrico inexistente o eliminado.'})
    for key, model in [('supplied_assets', GeoAsset), ('supplied_sectors', Sector)]:
        ids = profile[key]
        if model.objects.filter(pk__in=ids).count() != len(set(ids)):
            raise serializers.ValidationError({'properties': f'{key}: hay registros inexistentes o eliminados.'})
        profile[key] = list(dict.fromkeys(ids))
    if profile['validation'] == 'VERIFIED' and (not profile['source'] or not profile['information_date']):
        raise serializers.ValidationError({'properties': 'Para validar se requiere fuente y fecha de información.'})
    properties['electrical'] = profile
    return properties


def _reach(graph, sources, blocked=None):
    seen = set(sources) - {blocked}
    queue = deque(seen)
    while queue:
        for other in graph[queue.popleft()]:
            if other != blocked and other not in seen:
                seen.add(other)
                queue.append(other)
    return seen


def simulate_impact(assets, sectors, cut_id):
    """Two graphs bound uncertainty. Only explicit IDs form edges, never coordinates.

    A segment is a graph vertex joined to its endpoints; removing it models an
    interior cut without splitting or saving the stored LineString. Loads supplied
    directly by that segment are conservatively classified unknown after its cut.
    """
    rows = {a.pk: a for a in assets}
    profiles = {pk: a.properties.get('electrical', {}) for pk, a in rows.items()}
    network = {pk: p for pk, p in profiles.items() if p}
    if cut_id not in network:
        raise serializers.ValidationError({'cut': 'Selecciona un elemento con ficha eléctrica registrada.'})
    confirmed, possible = defaultdict(set), defaultdict(set)
    sources, possible_sources = set(), set()
    issues = []

    def usable(pk):
        a, p = rows[pk], profiles[pk]
        return (a.is_active and a.operational_status == 'ACTIVE' and p.get('validation') == 'VERIFIED'
                and p.get('connection_status') == 'CLOSED' and p.get('source') and p.get('information_date'))

    def maybe(pk):
        a, p = rows[pk], profiles[pk]
        return a.is_active and a.operational_status != 'OUT_OF_SERVICE' and not (
            p.get('validation') == 'VERIFIED' and p.get('connection_status') == 'OPEN')

    for pk, p in network.items():
        if not usable(pk):
            reasons = []
            if not rows[pk].is_active:
                reasons.append('registro inactivo')
            if rows[pk].operational_status != 'ACTIVE':
                reasons.append(f'estado de servicio {rows[pk].operational_status}')
            if p.get('validation') != 'VERIFIED':
                reasons.append('conexiones y abastecimientos sin validar')
            if p.get('connection_status') != 'CLOSED':
                reasons.append('conexión abierta' if p.get('connection_status') == 'OPEN' else 'estado de conexión desconocido')
            if not p.get('source'):
                reasons.append('falta fuente de información')
            if not p.get('information_date'):
                reasons.append('falta fecha de información')
            issues.append({'asset': pk, 'reason': '; '.join(reasons) + '. No se usa como conexión confirmada.'})
        if p.get('kind') == 'SOURCE':
            if usable(pk):
                sources.add(pk)
            if maybe(pk):
                possible_sources.add(pk)
        if p.get('kind') != 'SEGMENT':
            continue
        for key in ['start_node', 'end_node']:
            node = p.get(key)
            if node not in network or profiles[node].get('kind') not in ['POLE', 'SOURCE', 'EQUIPMENT', 'BACKUP']:
                issues.append({'asset': pk, 'reason': f'Falta {key} válido. No se infiere por proximidad.'})
                # An unresolved terminal could lead to a source; prevents false certainty.
                if maybe(pk):
                    possible_sources.add(pk)
                continue
            if usable(pk) and usable(node):
                confirmed[pk].add(node)
                confirmed[node].add(pk)
            if maybe(pk) and maybe(node):
                possible[pk].add(node)
                possible[node].add(pk)

    before = _reach(confirmed, sources)
    after = _reach(confirmed, sources, cut_id)
    maybe_after = _reach(possible, possible_sources, cut_id)
    source_paths = [(s, _reach(confirmed, [s]), _reach(confirmed, [s], cut_id)) for s in sources]
    if not sources:
        issues.append({'asset': None, 'reason': 'No hay fuentes de alimentación activas, conectadas y validadas.'})

    def classify(terminals, uncertain=(), direct_segment=False):
        if set(terminals) & after:
            lost_source = any(set(terminals) & original and not set(terminals) & remaining for _, original, remaining in source_paths)
            return 'ALTERNATIVE' if lost_source or set(terminals) & (before - after) else 'CONNECTED'
        if not set(terminals) & before:
            return 'UNKNOWN'
        if direct_segment or set(terminals) & maybe_after or set(uncertain) & maybe_after:
            return 'UNKNOWN'
        return 'POTENTIAL'

    claims = {'asset': defaultdict(list), 'sector': defaultdict(list)}
    uncertain_claims = {'asset': defaultdict(list), 'sector': defaultdict(list)}
    for pk, p in network.items():
        target = claims if usable(pk) else uncertain_claims
        for key, field in [('asset', 'supplied_assets'), ('sector', 'supplied_sectors')]:
            for record in p.get(field, []):
                target[key][record].append(pk)

    results = []
    def unknown_reason(terminals, uncertain, direct_segment=False):
        if direct_segment:
            return 'El abastecimiento está asociado al tramo interrumpido sin indicar el lado del corte.'
        if not terminals and not uncertain:
            return 'No hay relación de abastecimiento registrada.'
        if not set(terminals) & before:
            return 'No existe camino confirmado hasta una fuente antes del corte; revisar conexiones, servicio y validación.'
        return 'Una conexión, fuente o relación de abastecimiento no validada podría cambiar el resultado; revisar los registros indicados.'

    for pk, a in rows.items():
        terminals = claims['asset'][pk] + ([pk] if pk in network else [])
        unknown = uncertain_claims['asset'][pk]
        direct_segment = profiles.get(cut_id, {}).get('kind') == 'SEGMENT' and cut_id in claims['asset'][pk]
        status = classify(terminals, unknown, direct_segment)
        results.append({'record_type': 'asset', 'id': pk, 'name': a.title, 'status': status,
                        'reason': unknown_reason(terminals, unknown, direct_segment) if status == 'UNKNOWN' else '',
                        'geometry': a.geometry, 'terminals': claims['asset'][pk],
                        'backup_recorded': [t for t in unknown + terminals if profiles.get(t, {}).get('kind') == 'BACKUP']})
    for sector in sectors:
        terminals = claims['sector'][sector.pk]
        unknown = uncertain_claims['sector'][sector.pk]
        direct_segment = profiles.get(cut_id, {}).get('kind') == 'SEGMENT' and cut_id in terminals
        status = classify(terminals, unknown, direct_segment)
        results.append({'record_type': 'sector', 'id': sector.pk, 'name': sector.name,
                        'status': status, 'geometry': sector.geometry, 'terminals': terminals,
                        'reason': unknown_reason(terminals, unknown, direct_segment) if status == 'UNKNOWN' else ''})
    return {'simulation': True, 'cut': cut_id, 'results': results, 'issues': issues,
            'counts': {s: sum(r['status'] == s for r in results) for s in ['POTENTIAL', 'ALTERNATIVE', 'UNKNOWN', 'CONNECTED']},
            'scope': 'Impacto topológico potencial. No calcula protecciones, capacidad, tensión ni comportamiento eléctrico. Los respaldos no se activan automáticamente.'}
