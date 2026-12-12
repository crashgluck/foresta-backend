# Informe de implementación

Rama solicitada creada en frontend y backend. Cambios locales previos conservados. No se hace commit de cambios ajenos, despliegue productivo ni migración de la base operacional.

## Implementación entregada

- Nueva sección/ruta independiente, manteniendo mapas, BRIFO y módulos originales.
- Cesium con recursos locales, 2D/3D, cámara, zoom/orbita, exageración visual, selección, búsqueda, mediciones, perfil y pantalla completa.
- Catálogo de capas del dominio original con activación, opacidad, fuente, fecha, leyenda y preferencias individuales.
- Importación de DEM real, teselas de alturas privadas y LOD acotado por resolución; datum visible y limitación vertical documentada.
- Cliente Open-Meteo con modalidades de licencia explícitas, pronóstico/historia/ET₀, persistencia, caché, reintentos y fallback con fecha.
- Gráficos/selección temporal y animación ilustrativa del viento respetando su dirección meteorológica.
- Worker de hidrología: priority-flood, D8, acumulación, cuencas, pendiente, aspecto, drenajes, cruces con caminos y proxy topográfico de erosión.
- Sentinel-2 STAC y worker COG: color natural/falso color, NDVI/NDMI/NBR, máscara SCL, metadatos y adquisición real.
- Rutas/tiempos/coberturas sobre red verificada, restricciones y escenarios de hasta dos aljibes y dos rondas.
- Viewshed de terreno con alturas, radio, orientación/FOV; combinación de observadores mediante API.
- Importación validada de GeoJSON y GeoTIFF DEM/DSM, trazabilidad y procesamiento fuera de HTTP.
- Pruebas numéricas/API/browser y entorno de validación independiente. Resultados efectivos en VALIDATION_REPORT.md.

## Alcance pendiente o que requiere datos/configuración

La existencia de código no se confunde con una integración validada. Consultar los resultados reales de proveedores en VALIDATION_REPORT.md.

| Área | Pendiente / condición |
|---|---|
| Producción | Autorización de release, migración aditiva, carpeta persistente, worker/cron y licencia meteorológica adecuada |
| OpenTopography | Clave apropiada, cuota y validación real de la cuenta; no se sustituye por una clave inventada |
| Terreno | Conversión geoidal para posicionamiento vertical absoluto y controles de terreno |
| Hidrología avanzada | Obras de drenaje, intensidades, suelos/calibración y modelo hidráulico; no se entrega simulación de inundación |
| Vegetación | dNBR operacional, validación de radiometría multitemporal, tendencias/máscaras comunes |
| Incendios | FWI con entradas correctas y continuidad; índices espaciales independientes calibrados; no predicción de propagación |
| Red vial | Completar y verificar caminos, conectividad, puentes, pesados y velocidades observadas |
| Operación | Comparación visual simultánea de escenarios, reproducción de recorridos con tiempos de cada tramo y cobertura areal validada |
| Viewshed | UI para varias cámaras; detectabilidad de humo/óptica/vegetación de alta resolución |
| Drones | Ortomosaicos grandes teselados, LAS/LAZ/3D Tiles, conversión KML/KMZ/GPX, corte/relleno con levantamientos precisos |
| Topografía | Curvas de nivel como producto específico; la pendiente, orientación y perfil sí están implementados |
| Escala | Paginación/teselas vectoriales para inventarios mucho mayores, retención automática y worker remoto compartido |

## Archivos y dependencias

Backend: `apps/territorial/` (modelos, migración, serializers, API, adaptadores, proveedores, raster, hidrología, rutas, satélite, importaciones, comandos y pruebas); `apps/api/urls.py`; registro en `config/settings/base.py`; corrección acotada en `apps/brifo/geometry.py`; `requirements-geospatial.txt`; settings/herramientas de QA; documentación y `.gitignore`.

Frontend: `src/features/territorial/`; entradas en `domainSections.js`, `MainRoutes.jsx`, `paths.js`; definición CESIUM_BASE_URL en `vite.config.mjs`; Cesium/overrides/scripts en `package.json` y lock npm; preparación de recursos; pruebas/artefactos; `.gitignore`. Se conservan MUI, iconos y cliente HTTP existentes.

Se usa npm y `package-lock.json` para el build validado. El repositorio ya contiene además yarn.lock; no mezclar gestores con locks divergentes al preparar el release. La guía indica npm ci.

## Siguientes mejoras operacionales propuestas

1. Inventario verificable de alcantarillas y pasos de agua, con foto, fecha de limpieza y enlace a OperationTask.
2. Inspección posterior a eventos de lluvia, comparando cruces candidatos con hallazgos, para ajustar umbrales y C sin falsear calibración.
3. Estado de disponibilidad/vigencia de estanques y accesos para aljibes; alertas de datos caducados en el mapa.
4. Mapas de incertidumbre y cobertura de levantamientos: distinguir áreas observadas de interpoladas o sin información.
5. Ficha de decisión por análisis: qué dato lo originó, limitaciones y qué inspección falta antes de actuar.

Estas mejoras no crean alertas programadas ni notificaciones externas sin una solicitud operacional concreta.
