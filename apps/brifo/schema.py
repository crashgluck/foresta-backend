"""Shared field definitions exposed to the editor and used by API validation."""
def field(key, label, kind='text', choices=None):
    return {'key': key, 'label': label, 'type': kind, **({'choices': choices} if choices else {})}


ROAD_TYPES = ['Camino principal', 'Camino secundario', 'Camino alternativo', 'Camino crítico', 'Camino restringido', 'Camino bloqueado']
ROUTE_TYPES = ['Ronda de jefatura', 'Ronda de seguridad', 'Ronda de dron', 'Traslado de aljibe', 'Ruta de abastecimiento', 'Acceso de emergencia', 'Ruta de evacuación propuesta']
TACTICAL_TYPES = ['Punto de incendio', 'Perímetro observado', 'Dirección de propagación observada', 'Cabeza', 'Cola', 'Flanco izquierdo', 'Flanco derecho', 'Puesto de mando', 'Posición de recursos', 'Acceso habilitado', 'Ruta de apoyo', 'Camino bloqueado', 'Zona de seguridad propuesta', 'Área de vigilancia periférica', 'Lado cardinal o referencia territorial']
RISK_TYPES = ['Vegetación', 'Estructural', 'Interfaz urbano-forestal', 'Habitabilidad', 'Accesibilidad', 'Abastecimiento de agua', 'Infraestructura eléctrica', 'Otros']
FIELDS = {
    'WATCH': [field('risk_category','Categoría de riesgo','select',RISK_TYPES)],
    'RESOURCE': [field('resource_type','Tipo','select',['Aljibe móvil','Vehículo de ronda','Vigilancia aérea']), field('crew','Dotación informada')],
    'WATER': [field('nominal_liters','Capacidad nominal (L)','number'), field('available_liters','Volumen disponible (L)','number'), field('supply_type','Tipo de abastecimiento'), field('refill_lpm','Caudal de recarga (L/min)','number'), field('connections','Compatibilidad de conexiones'), field('truck_access','Acceso para camiones','boolean'), field('refill_minutes','Tiempo observado de recarga (min)','number')],
    'ROAD': [field('classification','Clasificación','select',ROAD_TYPES), field('width_m','Ancho efectivo (m)','number'), field('slope_percent','Pendiente (%)','number'), field('surface','Superficie'), field('condition','Conservación'), field('side_vegetation','Vegetación lateral'), field('heavy_access','Vehículos pesados','boolean'), field('tanker_access','Camiones aljibe','boolean'), field('alternative_exit','Salida alternativa','boolean'), field('restrictions','Restricciones'), field('turning','Giro y retorno'), field('route_enabled','Habilitación explícita para rutas','boolean')],
    'ROUTE': [field('route_type','Tipo de recorrido','select',ROUTE_TYPES), field('speed_kmh','Velocidad referencial (km/h)','number'), field('measured_seconds','Tiempo medido (s)','number'), field('checkpoints','Referencias de control'),field('control_points','Puntos de control geográficos','checkpoints')],
    'TACTICAL': [field('tactical_type','Tipo de anotación','select',TACTICAL_TYPES), field('reference','Referencia de orientación / punto cardinal')],
    'WORK': [field('work_type','Tipo de trabajo preventivo'), field('result','Resultado / novedad')],
}
