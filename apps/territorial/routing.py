"""Metric graph built only from explicitly verified, current real roads."""
import math

from .terrain import elevation, grid_for


def plan_routes(parameters, dataset):
    import networkx as nx
    from pyproj import Transformer
    from shapely.geometry import LineString, Point, mapping
    from shapely.ops import unary_union, transform as transform_geometry, substring
    from shapely.strtree import STRtree
    from apps.brifo.models import Element
    from apps.brifo.geometry import geometry_hash

    project = Transformer.from_crs('EPSG:4326', 'EPSG:32719', always_xy=True).transform
    unproject = Transformer.from_crs('EPSG:32719', 'EPSG:4326', always_xy=True).transform
    grid = grid_for(dataset)
    blocked = set(parameters.get('blocked_road_ids', []))
    road_segments, attributes = [], []
    for row in Element.objects.filter(kind='ROAD', validation='VERIFIED', incident__isnull=True).select_related('geo_asset'):
        geometry = row.effective_geometry
        if row.pk in blocked or not geometry or row.road_geometry_hash != geometry_hash(geometry):
            continue
        if row.geo_asset_id and (row.geo_asset.is_deleted or not row.geo_asset.is_active or row.geo_asset.operational_status != 'ACTIVE'):
            continue
        classification = row.properties.get('classification', '')
        if classification in ['Camino restringido', 'Camino bloqueado'] or not row.properties.get('route_enabled'):
            continue
        lines = geometry['coordinates'] if geometry['type'] == 'MultiLineString' else [geometry['coordinates']]
        for coordinates in lines:
            road_segments.append(transform_geometry(project, LineString(coordinates)))
            attributes.append({'id': row.pk, 'name': row.name,
                'max_speed_kmh': float(row.properties.get('speed_kmh', 15)),
                'vehicle_types': ['RONDA'] + (['ALJIBE'] if row.properties.get('tanker_access') and row.properties.get('heavy_access') else [])})
    if not road_segments:
        raise ValueError('No hay caminos reales verificados y vigentes. Valida su geometría en BRIFO antes de planificar.')
    tree = STRtree(road_segments)
    noded = unary_union(road_segments)
    lines = [noded] if noded.geom_type == 'LineString' else list(noded.geoms)
    requested = [r['position'] for r in parameters['resources']] + [parameters['destination']]
    snapped = []
    for position in requested:
        point = Point(*project(*position))
        nearest = min(lines, key=lambda line: line.distance(point))
        if nearest.distance(point) > 30:
            raise ValueError('Posición a más de 30 m de un camino verificado. No se conectan tramos fuera de la red.')
        snapped.append(nearest.interpolate(nearest.project(point)))
    # Add requested origins/destination to their containing edge, without joining disconnected roads.
    edges = []
    for line in lines:
        cuts = sorted(set([0., line.length] + [line.project(p) for p in snapped if line.distance(p) < .001]))
        for a, b in zip(cuts, cuts[1:]):
            segment = substring(line, a, b)
            if segment.length > .01:
                edges.append(segment)
    key = lambda coordinate: (round(coordinate[0], 3), round(coordinate[1], 3))
    results, routes, coverage = [], [], []
    for resource, origin in zip(parameters['resources'], snapped):
        graph = nx.Graph()
        for edge in edges:
            midpoint = edge.interpolate(.5, normalized=True)
            candidates = [int(i) for i in tree.query(midpoint.buffer(.01)) if road_segments[i].distance(midpoint) < .02]
            if not candidates or any(resource['vehicle_type'] not in attributes[i]['vehicle_types'] for i in candidates):
                continue
            a, b = edge.coords[0], edge.coords[-1]
            # Sample the whole edge. Endpoints alone underestimate mountain-road gradients.
            samples = [edge.interpolate(t / max(1, math.ceil(edge.length / 30)), normalized=True)
                for t in range(max(1, math.ceil(edge.length / 30)) + 1)]
            heights = [elevation(grid, *unproject(p.x, p.y)) for p in samples]
            if any(h is None for h in heights):
                continue
            grade = max((abs(hb - ha) / max(pa.distance(pb), .001) for pa, pb, ha, hb in zip(samples, samples[1:], heights, heights[1:])), default=0)
            if grade > (.20 if resource['vehicle_type'] == 'ALJIBE' else .35):
                continue
            speed = min(resource['speed_kmh'], *(max(1, attributes[i]['max_speed_kmh']) for i in candidates)) / (1 + grade * 5)
            minutes = edge.length / (speed * 1000 / 60)
            na, nb = key(a), key(b)
            if graph.has_edge(na, nb) and graph[na][nb]['minutes'] <= minutes:
                continue
            graph.add_edge(na, nb, minutes=minutes, length_m=edge.length, geometry=edge,
                grade=grade, road_ids=[attributes[i]['id'] for i in candidates])
        start, end = key(origin.coords[0]), key(snapped[-1].coords[0])
        if start not in graph or end not in graph or not nx.has_path(graph, start, end):
            results.append({'resource': resource['name'], 'status': 'NO_ROUTE', 'reason': 'Red desconectada o restricciones de vehículo/pendiente.'})
            continue
        path = nx.shortest_path(graph, start, end, weight='minutes')
        coords, elapsed, distance, travel = [], 0, 0, []
        for a, b in zip(path, path[1:]):
            edge = graph[a][b]
            points = list(edge['geometry'].coords)
            if key(points[0]) != a:
                points.reverse()
            coords.extend(points if not coords else points[1:])
            elapsed += edge['minutes']; distance += edge['length_m']
            travel.append({'minutes': round(elapsed, 4), 'position': list(unproject(*b))})
        if not coords:
            # Origin equals destination: valid zero-distance route, no invalid LineString.
            coords = [start, start]
        routes.append({'type': 'Feature', 'geometry': mapping(transform_geometry(unproject, LineString(coords))),
            'properties': {'name': resource['name'], 'minutes': round(elapsed, 2), 'distance_m': round(distance, 1),
                'hypothetical': True, 'travel': travel}})
        results.append({'resource': resource['name'], 'status': 'OK', 'minutes': round(elapsed, 2), 'distance_m': round(distance, 1)})
        reachable = nx.single_source_dijkstra_path_length(graph, start, cutoff=20, weight='minutes')
        # Network coverage, never misleading convex-hull areal isochrones over inaccessible land.
        for minutes in [5, 10, 15, 20]:
            for a, b, edge in graph.edges(data=True):
                da, db = reachable.get(a, math.inf), reachable.get(b, math.inf)
                if min(da, db) >= minutes:
                    continue
                oriented = edge['geometry']
                if key(oriented.coords[0]) != a:
                    oriented = LineString(list(oriented.coords)[::-1])
                full = min(da, db) + edge['minutes'] <= minutes
                fraction_a = max(0, min(1, (minutes - da) / edge['minutes']))
                fraction_b = max(0, min(1, (minutes - db) / edge['minutes']))
                chunks = [oriented] if full or fraction_a + fraction_b >= 1 else [
                    substring(oriented, 0, fraction_a, normalized=True),
                    substring(oriented, 1 - fraction_b, 1, normalized=True)]
                for chunk in chunks:
                    if chunk.geom_type == 'LineString' and chunk.length > .01:
                        coverage.append({'type': 'Feature', 'geometry': mapping(transform_geometry(unproject, chunk)),
                            'properties': {'name': resource['name'], 'minutes': minutes}})
    return {'method': 'NetworkX Dijkstra · red real verificada · EPSG:32719', 'resources': results,
        'limitations': ['Posiciones hipotéticas, velocidades estimadas; no despacho ni evacuación autorizada.',
            'Cruces viales a nivel asumidos; confirmar puentes y conectividad en terreno.',
            'Cobertura sobre caminos, sin tiempos de activación ni tráfico. Pendientes limitadas por el DEM.'],
        'layers': {'routes': {'type': 'FeatureCollection', 'features': routes},
            'coverage': {'type': 'FeatureCollection', 'features': coverage}}}
