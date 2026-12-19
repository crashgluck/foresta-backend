# BRIFO – Gestión de Emergencias

## Uso operativo

Abra **BRIFO – Emergencias** en el menú existente, ruta `/brifo`. Requiere la sesión habitual de Foresta. El mapa satelital ocupa el área central; los botones de los extremos de la barra permiten plegar capas/inventario y propiedades. La orientación cartográfica es siempre norte arriba. Pantalla completa amplía el área de trabajo.

1. **Preparar el territorio.** En Elementos seleccione A/B/C/D y use Editar área. Agregue vértices con clic, arrástrelos, aplique la geometría y guarde. Posicione V1–V9 de la misma forma. Los sectores no son deslindes prediales. El servidor rechaza polígonos cruzados y superpuestos. No hay georreferenciación inventada: el JSON complementario se conserva como referencia IMAGE_PIXEL; la imagen original no fue adjuntada.
2. **Validar recursos.** Complete inspecciones, capacidades, conexiones y accesos antes de verificar una reserva. E1/E2/E3 comienzan como propuestas de 20.000/30.000/20.000 L, con volumen disponible cero. Solo las reservas verificadas y disponibles suman al indicador hídrico. Posición planificada y posición informada son registros distintos; esta última requiere fecha y fuente manual/verificada.
3. **Preparar caminos.** Cree un camino vinculado al registro existente de Infraestructura o dibuje uno nuevo. Complete clasificación y condiciones, marque Verificado y habilite explícitamente su uso para rutas. Bloqueados y restringidos no se habilitan. Si cambia su trazado, incluso desde Infraestructura, la aprobación queda pendiente.
4. **Planificar recorridos.** Cree Recorrido, use el trazado de un camino validado o dibuje siguiendo sus curvas. Configure tipo, velocidad y vehículo. Puede invertir, duplicar, anotar controles y registrar tiempos medidos. El servidor comprueba los segmentos terrestres contra la red habilitada. La ronda aérea queda identificada por separado. Seleccione uno o varios recorridos en el reproductor y use reproducir, pausar, reiniciar, +30 s, ×1/×2/×5/×10, barra temporal y seguimiento visual.
5. **Gestionar una emergencia.** Cambie a Emergencia, cree el incidente e indique la hora de detección. Use Ubicar foco; edite tipo, sector y datos de detección. En Recursos movilizados asigne recursos existentes, registre llegada, estado y liberación; cada acción entra en la bitácora. En un incidente real actualiza la disponibilidad del recurso, y en una simulación conserva el inventario real. Agregue avisos, restricciones y traspasos en la bitácora. El cronómetro parte de la detección. La referencia de 15 min se configura manualmente y no certifica seguridad ni garantiza llegada externa.
6. **Anotar tácticamente.** Cree una Anotación táctica asociada al incidente seleccionado. Elija tipo y geometría. Para registrar flancos izquierdo/derecho, jefatura debe confirmar la orientación desde cola hacia cabeza. Si se desconoce la propagación, use Lado cardinal o referencia territorial. Cambiar la orientación retira su confirmación si no se confirma de nuevo. No hay flancos permanentes en el mapa general.
7. **Suspender una intervención.** El botón Suspender primera intervención registra inmediatamente el motivo y el paso a vigilancia periférica. La decisión corresponde a las personas responsables. La aplicación no decide combate, evacuación ni seguridad.
8. **Simular.** Cambie a Simulación y cree un escenario. Edite nombres y duraciones de sus etapas. Anotaciones, recursos y rutas del escenario se asocian a ese registro. Duplique un recurso del plan base para modificarlo dentro de la simulación. La reproducción es ilustrativa: no hay modelo físico de fuego ni actualización GPS.
9. **Revisar parcelas.** Busque el código y abra la parcela; puede registrar habitabilidad, construcciones y observaciones. Una residencia activa se usa como indicio registrado de habitabilidad cuando no existe evaluación explícita; la ausencia de residentes significa Desconocida. Área de revisión consulta polígonos contenidos. En un incidente se muestran parcelas a hasta 250 m del foco como proximidad geográfica, nunca como orden de evacuación.
10. **Importar y exportar.** Administración puede validar GeoJSON, KML o KMZ en dry-run antes de importar. Use WGS84, códigos únicos y hasta 200 elementos/5 MB. Los importados quedan pendientes; no se sobrescriben códigos existentes. Exportar entrega PNG visible, inventario/vigilancia/bitácora CSV, recorridos GeoJSON e informe PDF. Plano PDF / imprimir descarga el plano horizontal con el mapa visible, título, fecha, leyenda, escala y norte. La impresión del navegador también dispone de estilos horizontales sin paneles.

Las preferencias de capas (visibilidad, opacidad, orden) y filtros se guardan por usuario en base de datos. Use Guardar registro después de aplicar una geometría: Aplicar prepara la edición, Guardar la persiste. Se pide confirmación al abandonar cambios pendientes y antes de eliminar. Solo administración elimina, conservando auditoría; registros con dependencias operativas se mantienen.

## Arquitectura e integración

Se conserva Django 5.2 LTS/DRF, JWT, roles, auditoría y borrado lógico; React 19/Vite, Material UI, React Router, cliente HTTP con renovación de sesión y Leaflet. No se añaden PostGIS, servicios ni dependencias de infraestructura. El módulo es una app Django `apps.brifo` y una funcionalidad React `src/features/brifo`, cargada de forma diferida. Componentes separados para mapa, inventario/capas, editor, incidentes, parcelas, diálogos y reproductor; el estado y las operaciones viven en un hook de funcionalidad.

| Registro | Persistencia / relación |
| --- | --- |
| Sector | Código único, polígono WGS84, color, validación |
| Element | Vigilancia, recurso, agua, camino, recorrido, táctica o trabajo; geometría y atributos validados según tipo |
| Camino vinculado | Relación uno a uno con `GeoAsset`; su geometría se lee del original, sin copiarla |
| Incident | Incidente real o simulación; ámbito inmutable, detección, estado, orientación, secuencia |
| IncidentEvent | Eventos cronológicos anexados mediante API, sin edición/eliminación pública |
| Deployment | Relación incidente-recurso con movilización, estado, llegada y liberación; sin duplicar inventario |
| Change | Instantánea de cada alta, actualización, importación, suspensión y eliminación |
| ParcelAssessment | Relación uno a uno con parcela existente, habitabilidad y construcciones; sin propietarios duplicados |
| MapPreference | Capas y filtros por usuario |

`ParcelMapGeometry.coordinates` conserva su representación legacy `[latitud,longitud]` y los objetos `{lat,lng}`; el adaptador del mapa la normaliza. Las geometrías nuevas e intercambio usan GeoJSON `[longitud,latitud]`, EPSG:4326. Se reutilizan las mediciones del servicio geográfico existente y se agregan validación topológica, MultiLineString y control de solapamiento. Longitudes/superficies son aproximaciones geográficas de planificación, no levantamientos topográficos.

Las rutas terrestres se muestrean cada 5 m y deben permanecer a no más de 5 m de segmentos de caminos verificados y habilitados. No se generan atajos o rutas automáticas entre puntos arbitrarios. Esta tolerancia no certifica transitabilidad: requiere inspección humana. Una huella de la geometría impide reutilizar aprobación de un camino cuyo trazado cambió. Se permiten hasta 1.500 vértices por geometría y 100 km por recorrido terrestre. Se rechazan huecos y tipos geográficos ajenos a Point/LineString/MultiLineString/Polygon; KML importa la geometría principal de cada Placemark.

El seed usa `get_or_create` sobre códigos estables y el gestor que incluye borrados lógicos para no recrear elementos eliminados. Su transacción admite rollback completo en dry-run. Crea 4 sectores y 18 elementos (9 vigilancia, 6 móviles, 3 agua), todos sin geometrías inventadas. Los catálogos de tipos/estados están versionados en código y se exponen mediante configuración, sin otra tabla redundante.

Las escrituras BRIFO reservan el escritor con `BEGIN IMMEDIATE` cuando el motor es SQLite para evitar colisiones al promover una lectura a escritura; el modo previo se restaura al terminar. En MySQL se mantienen las transacciones normales y el bloqueo de fila al editar. Este comportamiento queda acotado a BRIFO, sin cambiar la configuración global de los otros módulos.

## API v1

Base `/api/v1/brifo/`. Autorización `Bearer <JWT>` habitual. CONSULTA lee; OPERADOR y superiores crean/editan; ADMINISTRADOR y SUPERADMIN eliminan e importan. La confirmación de orientación también admite los perfiles de jefatura de seguridad, gerencia o administración. `created_by`, `updated_by`, borrado lógico y auditoría se mantienen. Los endpoints territoriales no entregan nombres, RUT, contactos ni propietarios.

| Método | Ruta | Uso |
| --- | --- | --- |
| GET/POST | `sectors/`, `elements/`, `incidents/` | Listar / crear |
| GET/POST/PATCH | `deployments/`, `deployments/{id}/` | Movilizaciones por `incident` y `resource`; `arrived_at` y `released_at` registran llegada/liberación |
| GET/PATCH/PUT/DELETE | `{recurso}/{id}/` | Consultar / editar / eliminar según permisos |
| GET | `{recurso}/{id}/history/` | Instantáneas de auditoría, hasta 200 recientes |
| GET/POST | `incidents/{id}/events/` | Bitácora; POST `{text, occurred_at?}` |
| POST | `incidents/{id}/stop-first-response/` | Suspender con `{reason}` obligatorio |
| GET | `config/` | Campos dinámicos, tipos y estados |
| GET/PUT | `preferences/` | `{layers: [...], filters: {...}}` del usuario actual |
| GET | `territory/` | Parcelas sin datos personales y caminos existentes |
| PATCH | `territory/` | `{parcela, habitability, buildings, notes}` |
| POST multipart | `photos/` | `file`: JPEG/PNG/WebP, 8 MB, 25 megapíxeles máximo; devuelve `url` |
| POST multipart | `map-pdf/` | Exportación de consulta: `file` PNG del mapa visible, `title`; PDF A4 horizontal, sin escribir archivos en servidor |
| POST multipart | `import/` | `file`, `kind=SECTOR|WATCH|ROAD|WATER|WORK`, `prefix`, `dry_run=true|false` |
| GET | `export/?kind=inventory|watch|routes|log|report&incident={id}` | CSV, GeoJSON o PDF; log/report requieren incidente |

`elements/` admite filtros `kind`, `sector`, `validation`, `status`, `incident`, `search` y `scope=prevention|{incident_id}`. `incidents/` admite `simulation=true|false` y `status`. Todos los listados BRIFO devuelven arrays. Los PATCH del cliente incluyen `expected_updated_at` para rechazar sobrescrituras de una versión obsoleta. Errores de validación: 400; sesión ausente: 401; permiso insuficiente: 403.

Ejemplo de recurso:

```json
{"code":"R3","name":"Vehículo de apoyo","kind":"RESOURCE","validation":"PENDING","status":"No disponible","geometry":null,"properties":{"resource_type":"Vehículo de ronda"}}
```

Ejemplo de atributos de camino:

```json
{"classification":"Camino principal","width_m":5,"slope_percent":8,"surface":"Estabilizado","condition":"Inspeccionado","side_vegetation":"Despejada","heavy_access":true,"tanker_access":true,"alternative_exit":false,"restrictions":"Revisión manual antes de movilizar","turning":"Retorno inspeccionado","route_enabled":true}
```

Las definiciones completas de campos están en `apps/brifo/schema.py` y `GET config/`. Fotos son enlaces a archivos almacenados o enlaces HTTPS. Los escenarios no pueden convertirse en emergencias reales mediante PATCH y los elementos no pueden cambiar de incidente/tipo/vínculo después de su creación.

Los recorridos admiten `properties.control_points` como array de `{name, geometry: {type: "Point", coordinates: [lng, lat]}}`; los controles deben ubicarse a no más de 5 m del trazado y pueden posicionarse desde el editor. Las rutas terrestres también se rechazan si cruzan el interior de parcelas registradas o tramos bloqueados/restringidos del plan o del incidente.

## Despliegue

1. Respaldar la base habitual y los medios; desplegar juntos backend y frontend.
2. Mantener las variables de entorno del despliegue actual (MySQL/cPanel o SQLite local). No usar la base de QA en producción.
3. En el entorno Python existente:

   ```powershell
   python manage.py migrate brifo
   python manage.py seed_brifo --dry-run
   python manage.py seed_brifo
   python manage.py check
   ```

4. En frontend: `npm run build`. Publicar `dist` con el mismo procedimiento/base URL actual; conservar el fallback de rutas de React y la configuración API/JWT/CORS existente.
5. Reiniciar el proceso WSGI/Passenger según el hosting actual. Asegurar escritura y servicio de `MEDIA_ROOT/brifo/photos`. PNG requiere que el proveedor de teselas satelitales permita CORS; se informa el error si el navegador bloquea el lienzo. El mapa usa Esri World Imagery con su atribución y requiere conectividad.
6. Entrar como administración, delimitar y verificar sectores, posicionar vigilancia y confirmar recursos en terreno. Sin esa validación, el seed no presenta infraestructura ni ubicaciones como comprobadas.

## Verificación reproducible

Pruebas de dominio en `apps/brifo/tests.py`; regresión completa con `python manage.py test --noinput` (`DJANGO_ENV=test`). Incluyen seed repetido/dry-run, geometrías, caminos, rutas, agua, posiciones manuales, ámbitos de simulación, flancos, bitácora, permisos, concurrencia, privacidad territorial, importaciones y exportaciones.

Para navegador usar exclusivamente el entorno sintético:

```powershell
python tools/brifo_qa.py
python tools/brifo_qa.py serve
```

Frontend de QA: `VITE_API_BASE_URL=http://127.0.0.1:8002/api/v1`, `VITE_APP_BASE_NAME=/`, Vite en `127.0.0.1:4178`. El script `foresta-frontend/artifacts/brifo/e2e.cjs` usa Playwright y Chrome instalado; resultados/capturas/exportaciones se guardan en esa carpeta. Sus cuentas `.invalid` son solo fixtures de QA. La base y los medios sintéticos viven en `foresta-backend/artifacts/brifo`, fuera de la base normal. No se despliega automáticamente en ningún servidor público.

Los caminos MultiLineString se editan tramo por tramo, sin unir segmentos desconectados. KML MultiGeometry admite múltiples líneas; mezcla de tipos o polígonos con huecos exige separar/simplificar el archivo antes de importar para evitar pérdida silenciosa de geometría.

Véase [el informe de validación y sus evidencias](brifo-validacion.md).

## Referencia complementaria 2026–2027

El JSON entregado posteriormente se conserva completo en `apps/brifo/data/foresta-2026-2027.json` y en el registro `PlanningReference` de la base. `GET config/` lo expone como `planning_reference`. El botón **Referencia preliminar** muestra los cuatro polígonos en su lienzo original de 1052 × 924 píxeles, vigilancia y asignaciones propuestas. No se convierte IMAGE_PIXEL a WGS84 sin puntos de control fiables; la imagen original sigue siendo necesaria para georreferenciar. El esquema puede contener solapamientos preliminares y no se usa como delimitación operativa validada.

El seed usa los nombres y colores del JSON en instalaciones nuevas. En instalaciones existentes conserva nombres, colores, posiciones, disponibilidad y demás modificaciones de usuarios; agrega únicamente la referencia de planificación. A1 tiene preferencia preliminar A/B y A2 C/D; esto no equivale a una movilización ni altera sus estados operacionales. E1/E2/E3 continúan propuestas, con cero volumen confirmado por el seed.

## Primera práctica guiada

Ejecutar `python manage.py seed_brifo_demo` crea **DEMO · Mi primera práctica BRIFO (2 minutos)**. Es idempotente y admite `--dry-run`; no reinicia los cambios guardados en una práctica previa. Dentro de BRIFO: seleccionar **Simulación**, elegir ese escenario y desplegar **Guía de este escenario**. Pulsar **Reproducir** en la barra inferior para recorrer ocho etapas de 15 segundos; probar Pausar, ×5, +30 s y Reiniciar. Las etapas son ilustrativas y no cambian estados ni realizan llamadas automáticamente.

Los recursos DEMO-D1 y DEMO-A1 son ficticios y pertenecen exclusivamente al escenario. Se pueden registrar sus llegadas y liberaciones y escribir eventos de ejercicio sin modificar el inventario real. El botón Suspender primera intervención permite practicar un cierre con motivo de ejercicio.

Si existen polígonos geográficos utilizables se agrega DEMO-VUELO, una ronda aérea ilustrativa construida con esa cartografía. Si no existen, no se crea el vuelo ni se inventan ubicaciones. Se puede practicar la secuencia temporal aunque todavía no haya elementos sobre el mapa. Los botones Aplicar geometría y Guardar registro son acciones distintas: el primero prepara la edición y el segundo la persiste.

### Demo visual de camión sobre un camino

En modo **Simulación**, abrir el escenario DEMO y crear **Camino**. Dibujar una línea siguiendo un camino visible en la imagen satelital, usando un vértice en cada curva; aplicar geometría y guardar el registro con código y nombre. En sus propiedades pulsar **Ver camión recorriendo este camino**. Se prepara un recorrido a 15 km/h con un aljibe ficticio del escenario y comienza la reproducción automáticamente. Usar ×5 para apreciar mejor el movimiento y Seguir recurso para centrarlo. No es necesario marcar el camino como verificado ni habilitarlo para uso real.

La acción `POST elements/{id}/truck-demo/` solo acepta caminos de una simulación, comprueba el trazado, rechaza bloqueos y conserva el recorrido existente al repetir. No modifica caminos ni vehículos reales.
