# Instalaciones y simulación eléctrica

## Uso

En `/inteligencia-territorial`, abrir **Instalaciones y energía**. La capa, búsqueda,
categorías, servicios, estado, criticidad, tarea, geometría y parcela consultan
`/api/v1/geo/assets/map/`, el mismo servicio utilizado por `/mapa/infraestructura`.
La lista y su contador corresponden a los filtros. El visor consulta el inventario
completo; el mapa original además aplica el área visible. Para comparar recuentos,
usar los mismos filtros y la misma extensión. Los resultados del mapa ya no se
truncan silenciosamente a 1.000 registros.

Seleccionar un icono o una instalación de la lista abre la ficha compartida.
`CONSULTA` puede leer, exportar y simular; `OPERADOR` puede crear y editar;
`ADMINISTRADOR` puede eliminar. Se mantienen los guards de actor y autenticación
de las rutas existentes. No se incluyen datos de propietarios ni contactos nuevos.
Desde el visor se pueden exportar filtros como KML/KMZ y descargar el informe
mensual PDF con el servicio existente. Las ediciones notifican ambas pantallas y
otras pestañas; además se revalida el inventario cada 15 segundos.

Para registrar geometría, elegir punto/línea/polígono, dibujar mediante las
herramientas del mapa y abrir **Agregar instalación**. También se puede introducir
GeoJSON en la ficha. El mapa original conserva su editor de vértices. Los postes
usan un icono de poste; los tramos aéreos son continuos, los subterráneos tienen
guiones y los de tipo desconocido usan puntos. Las categorías conservan sus colores
e iconos. No se crean elementos a partir de la cartografía.

## Almacenamiento y validación

No hay tablas, semillas ni migraciones nuevas. Se amplía el `JSONField` existente
`GeoAsset.properties`, manteniendo una sola geometría y un solo registro por activo:

- `located_sector`: ID de un `BRIFO Sector` existente; es ubicación, no abastecimiento.
- `electrical.kind`: `POLE`, `SEGMENT`, `SOURCE`, `EQUIPMENT`, `BACKUP` o `UNKNOWN`.
- `installation_type`: `OVERHEAD`, `UNDERGROUND` o `UNKNOWN`.
- `start_node`, `end_node`: IDs explícitos de nodos GeoAsset; solo para tramos.
- `circuit`: identificador de circuito o ramal; no establece conexiones.
- `connection_status`: `CLOSED`, `OPEN` o `UNKNOWN`.
- `supplied_assets`, `supplied_sectors`: IDs de registros abastecidos.
- `source`, `information_date`, `validation` (`PENDING`, `PROPOSED`, `VERIFIED`).
- `notes`: información documental de equipos y respaldos; no activa generadores.

El identificador, nombre, geometría y estado de servicio son los campos existentes
`code`, `title`, `geometry` y `operational_status`. No hay un segundo estado
operacional. El serializer comprueba geometría, nodos, referencias existentes,
sector de ubicación y evidencia mínima (fuente y fecha) para marcar `VERIFIED`.
Los nodos requieren Point; los tramos, LineString. Las referencias son IDs dentro
del JSON: no hay cascadas automáticas. Si se elimina un nodo, su extremo se trata
como incompleto en las simulaciones posteriores; debe repararse explícitamente.

## Simulación

Seleccionar **Seleccionar poste, tramo o punto del tendido** y hacer clic sobre
un elemento con ficha eléctrica. La lista también permite **Simular corte**.
Un clic dentro de un tramo se proyecta sobre la línea seleccionada para dibujar
el marcador; se bloquea ese tramo en el grafo del escenario. No se divide ni se
guarda su geometría. No hay conexión por proximidad, cruce, circuito ni sector.

`GET /api/v1/geo/assets/electrical-impact/?cut={id}` evalúa todo el inventario,
independientemente de filtros y bbox. No escribe inventario, auditoría, tareas,
incidentes, fallas ni despachos. `GET /api/v1/geo/assets/sectors/` ofrece los sectores
existentes para registrar y mostrar relaciones.

El motor usa un grafo confirmado y otro de posibilidades documentadas:

1. Solo elementos activos, operativos, con conexión cerrada, fuente/fecha y
   validación VERIFIED forman caminos confirmados. Los respaldos no son fuentes.
2. Se compara la conectividad a fuentes SOURCE antes y después del corte.
3. POTENTIAL requiere un camino confirmado previo que se pierde. ALTERNATIVE
   indica que se conserva conexión validada mientras se pierde otra alimentación.
   CONNECTED conserva conexión confirmada. Un circuito redundante que sigue
   conectado a la misma fuente se muestra como conexión conservada.
4. Estados/conexiones sin validar, extremos incompletos y abastecimientos inciertos
   pueden convertir el resultado en UNKNOWN. Un extremo no resuelto puede ocultar
   otra alimentación y no permite afirmar una desconexión definitiva.
5. Una instalación o sector abastecido directamente desde el interior del tramo
   cortado es UNKNOWN si no se registró a qué lado se conecta. Debe registrarse su
   nodo real de acometida para calcular mejor el impacto.
6. Los respaldos se muestran en las fichas. No se supone que arrancan, transfieren
   carga ni disponen de determinada autonomía.

El mapa y la lista distinguen afectación potencial, alimentación alternativa,
conexión conservada y resultado desconocido. Los desconocidos incluyen motivo;
el panel detalla registros y evidencia faltante. **Quitar corte y restablecer
escenario** elimina solo el escenario local. Plegar el panel conserva el escenario.
Un cambio detectado en el inventario lo restablece y pide volver a seleccionar el
corte, para no conservar resultados obsoletos.

Es impacto topológico potencial sobre relaciones documentadas. No modela
protecciones, capacidad, tensión, flujo de carga ni comportamiento eléctrico real.

## Información real pendiente

La inspección de la SQLite local al iniciar este trabajo encontró 25 categorías,
4 sectores y **0 GeoAsset no eliminados**, incluidos 0 activos eléctricos. No se
importaron ni inventaron postes, tendidos, fuentes ni abastecimientos. Antes de
simular Foresta se necesitan geometrías reales, fuentes y equipos existentes,
extremos de cada tramo, estados de servicio/conexión, relaciones de abastecimiento,
alimentaciones alternativas documentadas y evidencia fechada y validada. Las
capturas y propuestas visuales no equivalen a conexiones confirmadas.

## Verificación

```powershell
python manage.py test apps.geo_operations apps.territorial --settings=config.settings.test --noinput
python manage.py makemigrations --check --dry-run --settings=config.settings.test
```

```powershell
node --test tests/territorial/geometry.test.mjs tests/territorial/infrastructure.test.mjs
node tests/territorial/infrastructure.playwright.mjs
npm run build
```

La prueba de navegador requiere el frontend en `http://127.0.0.1:4180` (o
`FORESTA_QA_FRONT`) y los binarios Playwright ya utilizados por este repositorio.
Intercepta la API con fixtures sintéticos: no usa ni modifica la base local.
Los escenarios de ramal, poste, fuente alternativa, conexión abierta/desconocida,
red incompleta, respaldo, falta de fuentes y ausencia de efectos operacionales se
comprueban en pruebas del motor y de la API real de Django sobre su base de prueba.
