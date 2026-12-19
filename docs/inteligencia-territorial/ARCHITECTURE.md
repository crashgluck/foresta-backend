# Inteligencia Territorial — arquitectura

Fecha de trabajo: 11 de diciembre de 2026. Rama `feature/territorial-intelligence` en los dos repositorios.

## Auditoría y decisiones

El workspace contiene dos repositorios independientes. Frontend: React 19, JavaScript, Vite 7, MUI 7, Ant Design Icons, React Router, SWR, Axios/JWT, Leaflet y MUI X Charts. Backend: Django 5.2 LTS, DRF, SimpleJWT, modelos JSON de geometrías, MySQL en alojamiento y SQLite local. Hay configuración documentada de cPanel/Passenger y procesamiento de importaciones por cron.

Se inspeccionaron estructura, instrucciones AGENTS, navegación, guards, cliente HTTP, modelos, servicios de geometría, endpoints, migraciones, infraestructura de QA y despliegue. Existían cambios locales de BRIFO antes del trabajo; se conservaron. La auditoría de la SQLite se realizó en modo solo lectura: 840 geometrías de parcelas, cero GeoAsset y cero tareas operacionales. Los elementos BRIFO incluyen estados PENDING, PROPOSED y VERIFIED; no se convierten propuestas en hechos.

Se conserva JavaScript para no introducir una migración transversal a TypeScript. Se reutilizan MUI y sus gráficos; no se añade ECharts. Cesium se carga únicamente en la nueva ruta. Se fijan motor y widgets a las versiones compatibles de Cesium 1.136; rangos transitivos sin fijar instalaron dos motores incompatibles durante la validación.

No se cambia la base de datos ni se requiere PostGIS, Redis, Celery, GeoPandas, GDAL del sistema o WhiteboxTools. Rasterio incluye el runtime GDAL en los wheels utilizados localmente. Estas herramientas pueden añadirse si se justifica por volumen/concurrencia.

## Flujo

```text
React /inteligencia-territorial
  ├─ Cesium + recursos/Workers locales → WebGL
  ├─ MUI X Charts → hora seleccionada / perfiles
  └─ Axios existente + JWT/refresh
       └─ /api/v1/territorial/
            ├─ adaptadores de modelos originales → GeoJSON privado
            ├─ proveedores → caché persistente y procedencia
            ├─ teselas de alturas / imágenes AOI procesadas
            └─ AnalysisJob PENDING
                 └─ comando local/cron → raster/GIS → resultados persistidos
```

## Reutilización del dominio

| Información | Fuente original |
|---|---|
| Parcelas, código, sector por letra | Parcel / ParcelMapGeometry |
| Habitabilidad informada | BRIFO ParcelAssessment |
| Caminos e infraestructura | GeoAsset / GeoAssetCategory; BRIFO Element para caminos independientes |
| Sectores, recursos, agua, vigilancia | BRIFO Sector / Element |
| Incidentes | BRIFO Incident, excluyendo simulaciones |
| Obras y mantenimiento con geometría | OperationTask |
| Ficha completa | Ruta existente `/parcelas/:id` |
| Vuelos, misiones, gestión de emergencia | Pantallas originales, enlazadas |

El normalizador BRIFO se corrige para admitir listas `{lat,lng}` sin intentar indexarlas como listas anidadas. No se copian propietarios, residentes, teléfonos, deudas ni inventarios al nuevo módulo.

## Modelos nuevos

`Dataset`: procedencia y artefactos derivados, CRS, resolución, datum, fecha, checksum. `AnalysisJob`: parámetros, creador, estados, tiempos, errores y resultados. `ProviderSnapshot`: respuestas con vencimiento y fecha original. `LayerPreference`: ajustes por usuario. `OperationalScenario`: posiciones y recorridos hipotéticos por autor.

Migración inicial aditiva. No modifica tablas existentes. Las pruebas migran una base aislada; no se ejecutan migraciones en la base operacional.

## Procesamiento y almacenamiento

El hosting HTTP no importa NumPy/Rasterio/Shapely/NetworkX. El worker usa `requirements-geospatial.txt`. Reclama trabajos con una actualización condicional PENDING→RUNNING, compatible con SQLite y MySQL. No procesa raster dentro de HTTP. Cancelación inmediata de pendientes y cooperativa al finalizar un análisis ya iniciado. Recuperación explícita de RUNNING de más de dos horas.

Los archivos se guardan fuera de MEDIA_ROOT en `.territorial/` o `TERRITORIAL_DATA_ROOT`. El navegador recibe teselas 33×33 de elevaciones, GeoJSON o imágenes Sentinel del AOI acotado, nunca el raster satelital completo. Caché de dos grids por proceso, límite de celdas, LOD y limpieza del Viewer al abandonar la pantalla. Para ortomosaicos grandes se requiere un pipeline de teselas, todavía pendiente.

## Seguridad y permisos

JWT y niveles existentes: CONSULTA lee; OPERADOR o superior crea/cancela análisis, importa y guarda escenarios. Cada usuario puede guardar sus preferencias. Jobs y escenarios se limitan a su creador; administradores pueden revisarlos. Endpoints privados con ETag/Vary y límites de consulta. Validación finita de números, posiciones, fechas, tamaños, TIFF magic bytes, geometrías, vértices y CRS. Las credenciales solo se leen del entorno del backend. Los proveedores reciben posiciones redondeadas o el AOI público; no reciben datos personales.

## Límites de la arquitectura inicial

No hay worker remoto desplegado, cola distribuida ni garantía de ejecución continua. El cron o proceso local debe configurarse. El bloqueo de proveedores usa la caché Django: para varios procesos se recomienda caché compartida. Los snapshots conservan versiones durante siete días para fallback; agregar retención/purgado según operación. Las capas del inventario se refrescan tras un TTL de 30 s. El motor 3D es un módulo grande, con carga diferida; consultar el informe de validación para tamaños y medidas reales.

## Corrección acotada de Cesium

Cesium 1.136 puede recibir un resultado de picking asíncrono después de que una transición 2D/3D haya reiniciado sus nodos hijos. El plugin Vite `scripts/cesium-picking-fix.mjs` descarta ese resultado si ya no pertenece a los mismos nodos, evitando la excepción `intersectingTriangles`. No modifica node_modules ni silencia excepciones globales. Está limitado a TerrainPicker y obliga a revisar el ajuste si cambia el punto esperado al actualizar Cesium.
