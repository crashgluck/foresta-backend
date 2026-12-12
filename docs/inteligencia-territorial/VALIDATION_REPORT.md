# Validación — Inteligencia Territorial

La validación usa una base aislada en `artifacts/territorial/private`, sin propietarios ni contactos y sin escrituras a la SQLite operacional. Se copian 840 geometrías existentes mediante una conexión de solo lectura. Los fixtures matemáticos son sintéticos, identificados como pruebas; no son datos del visor operacional.

## Verificado

- Django system check: sin errores.
- Backend completo: **134 pruebas pasan**, incluidas 21 territoriales. Evidencia: `artifacts/territorial-regression-tests.txt`.
- Frontend: **22 pruebas unitarias existentes pasan** y **4 nuevas de geometría/viento pasan**.
- Build de producción: ejecutado; se mantiene advertencia de tamaño del módulo Cesium con carga diferida. Tamaño final y pruebas visuales se completan tras la última iteración.
- Las pruebas territoriales verifican transformación del formato heredado `{lat,lng}`, privacidad del GeoJSON, ETag, permisos, aislamiento por usuario, validación numérica/fechas, cancelación, deduplicación, teselas y bloqueo de licencia sin llamadas al proveedor.
- Pruebas numéricas: plano de pendiente conocida y aspecto sur, depresión/flat sin ciclos, conservación del número de celdas en salidas, unidades C·P·A, línea de visión plana y sombra de una cresta, FOV, NDVI y NoData, bilineal sin extrapolación ficticia.

## Hallazgos corregidos durante la validación

1. El normalizador heredado intentaba `value[0][0]` sobre objetos `{lat,lng}`. Se conserva el servicio original y se corrige esa condición; afectaba las 840 geometrías reales.
2. Dependencias transitivas de Cesium instalaron motores 22 y 24 simultáneos. Se fijan engine/widgets compatibles y CESIUM_BASE_URL para los recursos locales.
3. Se detectan limitaciones de red durante descargas de dependencias/COG. Se incorporan timeouts y una caché local opcional del origen con descargas parciales reutilizables.

## Pruebas de navegador y proveedores

La batería Playwright está en `foresta-frontend/tests/territorial/workspace.playwright.mjs`; genera `foresta-frontend/artifacts/territorial/browser-results.json` y capturas. Incluye navegación, WebGL, búsqueda/selección, capas/opacidad/persistencia, 2D/3D, mediciones, meteorología/gráficos/timeline/viento, error de proveedor, cola/cancelación, responsive, permisos y regresión al mapa original.

Los errores de proveedor inducidos son pruebas de manejo de fallos y están separados de consultas reales. No se declara una conexión real funcional a partir de un mock. Las consultas efectivas se registran por `tools/territorial_live.py` con fecha, fuente, cantidad, unidades y estado stale. OpenTopography no puede validarse sin una clave apropiada.

Las fallas de las iteraciones anteriores se investigaron y corrigieron. No se eliminaron pruebas para obtener un resultado verde. Los bloqueos de proveedores se conservan separados de la batería de interfaz.


## Validación con DEM real (continuación)

Se descargó y conservó la tesela pública Copernicus `S33/W072`, 23.239.757 bytes. El recorte real produce 620 × 719 muestras (~30 m), bbox [-71.39094064516128, -32.63066550764951, -71.19365935483872, -32.43753449235049], elevaciones 2,65–1.065,39 m y datum EGM2008. SHA-256 del dataset: `07a0a64c21f738e266a73e9e7a1709a5a3fe1979b4b71f8b698412be67323089`.

La importación tenía un error de margen de remuestreo que provocaba NoData artificiales en el borde. Se amplía dos píxeles la ventana original antes de interpolar; una prueba de regresión verifica cobertura finita y creación del sombreado. No se rellenan elevaciones ausentes.

El error geométrico de Cesium también se ajusta a la extensión local: su valor mundial por defecto forzaba miles de solicitudes. Los niveles se acotan por tamaño/resolución del DEM. El sombreado NW/45° se calcula de las alturas reales y se identifica como producto derivado, no imagen satelital.

Resultados numéricos reales: hidrología a 30 m, lluvia 50 mm, C=0,35 y umbral 25 ha: 420.291 celdas y 420.291 celdas acumuladas en salidas, 17.248 segmentos, 38 cuencas, relleno máximo 5,14 m. Cero cruces en la base de QA, que no contiene caminos inventados. El umbral de 5 ha supera el límite de segmentos de este recorte; devuelve un error explícito para aumentar el umbral. Viewshed a 60 m, radio 1.500 m, observador 10 m: 1.435 celdas visibles y 526 ocultas.

Open-Meteo real: 336 horas del 4 al 17 de diciembre de 2026, zona America/Santiago y unidades verificadas, sin fallback stale. CDSE y Earth Search devolvieron cuatro escenas reales cada uno para enero de 2025. Evidencias: `artifacts/territorial/live-providers-results.json` y `live-analysis-results.json`.

Bloqueos conservados: procesamiento Sentinel COG falló por lectura HTTP incompleta de una banda; catálogo sí verificado, composiciones/índices remotos no verificados. OpenTopography requiere clave. FWI, dNBR, transformación geoidal certificada, LAS/LAZ, ortomosaicos grandes y despliegue productivo siguen pendientes. La única carretera verificada examinada carece de habilitación explícita `route_enabled`; no se habilita una ruta automáticamente.


## Resultado final de Playwright

**9/9 casos pasan; 0 fallos; 0 excepciones JavaScript.** Evidencia: `foresta-frontend/artifacts/territorial/browser-results.json`. La batería exige un DEM importado, recepción de teselas reales y variación de alturas superior a 100 m, además de las 840 parcelas.

Casos: catálogo/WebGL/DEM real; búsqueda/ficha original/capas/opacidad/persistencia; 2D/3D/distancia/superficie; error de proveedor y recuperación; Open-Meteo real/gráfico/timeline/viento; cola/cancelación hidrológica; 390 px y 768 px sin desbordamiento; permisos de consulta en UI/API; mapa original y ausencia de regresiones JavaScript.

Se corrigieron nombres accesibles de los botones con iconos, la espera móvil de un indicador oculto por responsive y una carrera real de TerrainPicker de Cesium durante transiciones. El ajuste de Cesium descarta resultados asíncronos obsoletos; no oculta errores globales. La repetición completa confirma su corrección.

Capturas revisadas visualmente: `map-full-width.png` (relieve y parcelas), `desktop-real-territory.png`, `weather-timeline.png`, `mobile-390.png`, `tablet-768.png`, en `foresta-frontend/artifacts/territorial/`. El sombreado es derivado del DSM, no textura Sentinel. La adquisición/visualización de una imagen Sentinel real sigue sin verificarse por el fallo de lectura remota ya registrado.

Build de producción final correcto, ESLint del módulo sin errores, cuatro pruebas unitarias nuevas y 22 existentes de frontend correctas; 134 pruebas de backend correctas. Se mantiene el aviso de tamaño de Cesium (~1,1 MB gzip) cargado de forma diferida. Las mediciones de navegador se realizaron en Chromium headless con renderizado software: no constituyen un benchmark de hardware productivo.

El visor queda disponible en los servidores locales de QA (frontend 4180, backend 8010), con base y artefactos aislados. No se migró ni reemplazó la base operacional y no se desplegó a producción. La activación en el entorno habitual requiere el procedimiento de DEPLOYMENT_GUIDE.md.

## Corrección del servidor de desarrollo

Se reprodujo la incompatibilidad de importación CommonJS causada por excluir Cesium del optimizador de Vite. Se habilita el prebundle de Cesium y se aplica la misma corrección TerrainPicker dentro del optimizador esbuild y del build Rollup. Playwright contra Vite real (no preview) verifica carga inicial y recarga con DEM real, sin errores de módulos ni de ejecución. Prueba reproducible: `tests/territorial/dev-smoke.playwright.mjs`; captura `artifacts/territorial/development-verified.png`.


## Zoom e hidrología animada — 12 de diciembre de 2026

Se corrigió el error geométrico cero de las teselas terminales, que afectaba el LOD de imágenes con zoom fuerte. Se permiten subdivisiones visuales interpoladas y se conserva un error positivo. Se habilita colisión, límite de acercamiento según resolución y una separación de cámara respecto del terreno cargado. Captura revisada: `foresta-frontend/artifacts/territorial/zoom-guard.png`; el acercamiento repetido conserva imagen satelital y parcelas, con separación comprobada de 200,21 m en ese escenario.

El producto hidrológico v4 agrega acumulación por clases de hectáreas contribuyentes y depresiones por clases de relleno algorítmico. 17.248 aristas D8 se agrupan en 782 tramos dirigidos; una comprobación sobre el DEM real verifica las 17.248 conexiones sin inversiones y conserva las 420.291 celdas en salidas. Se obtienen 1.206 polígonos de acumulación y 281 depresiones. Evidencia: `artifacts/territorial/flow-direction-results.json`.

Los tramos incluyen alturas del DEM para animación sin consultas al terreno en cada fotograma. Se precomputan longitudes y posiciones; las partículas son ilustrativas, sin velocidad hidráulica. Playwright (`tests/territorial/hydrology.playwright.mjs`) verifica carga de cuencas/acumulación/depresiones reales, cambio de fase durante fotogramas renderizados, desactivación de la animación y ausencia de excepciones JavaScript. Resultado: `foresta-frontend/artifacts/territorial/hydrology-animation-results.json`. Captura tras detener la animación: `hydrology-layers.png`.

Las primeras capturas durante la animación y una variante que consultaba terreno por fotograma agotaban el tiempo de prueba en renderizado software. Se redujo la carga usando elevaciones del origen y coordenadas precalculadas; el test de animación y detención final pasa. La prueba de zoom intenso se completó antes de esa verificación específica. Los archivos de prueba conservan los casos originales.

Estas capas no calculan agua embalsada, profundidad, caudal ni obstrucciones confirmadas. Para alcantarillas y bloqueos pequeños faltan levantamiento de detalle, secciones/obras, datos hidráulicos y verificación en terreno. Las depresiones pueden ser naturales o artefactos del DSM.


## Corrección de desniveles y llegada a lagunas — v6

Esta sección reemplaza las conclusiones hidrológicas v4 anteriores. La comprobación anterior verificaba correspondencia con D8 sobre terreno rellenado; no probaba descenso respecto del DEM original visible. Esa omisión permitía trayectorias ascendentes desde depresiones. Además, cada partícula reiniciaba en cada tramo en vez de continuar hasta un destino.

Ahora se enruta sobre el DEM original, con agua cartografiada y depresiones preservadas. Se rechaza todo enlace ascendente, incluso diferencias menores que 1e-9 m: una tolerancia de ese tamaño produjo ciclos reales en celdas prácticamente planas durante la primera ejecución y quedó cubierta por una regresión específica. Los cinco polígonos de agua importados son OSM, con instantánea declarada del 31 de mayo de 2026; no son niveles actuales ni obras verificadas.

Comprobación real v6: 420.291 celdas, conservación exacta, 414.483 conexiones raster revisadas y **cero subidas**. Los 541 tramos reúnen 10.385 conexiones, todas coincidentes con D8. Se publican 80 trayectorias completas (selección limitada, no todos los aportes): cinco llegan dentro de polígonos de agua, una al borde del DEM y 74 a depresiones sin conexión resuelta. Las llegadas son una a Embalse La Laguna, dos a Embalse El Totoral y dos a Agua OSM 86413402. Se verifican descenso en XYZ, continuidad exacta por celdas y terminal de cada recorrido. 1.158 polígonos de acumulación y 273 de depresiones. Evidencia reproducible: `tools/territorial_flow_check.py` y `artifacts/territorial/flow-direction-results.json`.

**27 pruebas territoriales pasan**, incluyendo depresiones preservadas, separación de cuencas por cresta, llegada a agua, conservación, flat con diferencias mínimas, importación con procedencia, rasterización de polígonos y recomputación al cambiar cartografía de agua. `artifacts/territorial/hydrology-tests.txt`.

Playwright sobre Vite real pasa con el análisis `d2883347-167a-4ff6-9cb9-5c37fcb17e90`: carga de capas reales, cinco recorridos animados hacia agua, cambio de fase renderizada, llegada al terminal, parada al desmarcar y cero excepciones JavaScript. La primera repetición agotó 30 s al activar otra capa densa; se eliminaron bordes redundantes de clases raster y se repitieron todos esos pasos con un margen de 60 s para WebGL software. No es una medición de rendimiento en GPU productiva. Resultado/captura: `foresta-frontend/artifacts/territorial/hydrology-animation-results.json` y `hydrology-layers.png`; captura revisada visualmente.

Build de producción correcto. Las cuatro pruebas frontend de geometría/viento pasan; ESLint de los dos componentes modificados devuelve cero errores y dos advertencias de refs en cleanup. Se conserva la advertencia de tamaño del módulo Cesium (~1,1 MB gzip). Las nueve pruebas generales de navegador y zoom/satélite constan en las secciones anteriores; esta iteración repite la prueba específica de hidrología, no toda aquella batería.

Bloqueos actuales de esta corrección: los 74 destinos sin conexión no se prolongan artificialmente hacia una laguna. Faltan terreno de detalle y verificación de alcantarillas/canales para resolverlos. No hay simulación de nivel, acumulación temporal, rebalse, velocidad ni obstrucción confirmada. El entorno probado sigue siendo QA local (4180/8010); no se desplegó ni migró la base operacional. Los otros bloqueos de proveedores y funciones avanzadas descritos arriba continúan vigentes.


## Meteorología ampliada — 12 de diciembre de 2026

Se incorporan las 13 variables solicitadas, conservando ráfagas y ET₀ previas. El pronóstico usa best_match, America/Santiago, km/h y caché persistente de una hora con reintentos acotados. Se separan las variables horarias del pronóstico, las de current y las históricas para no pedir combinaciones incompatibles. Se conservan cuatro decimales en la ubicación, con punto inicial −32.5666, −71.2759; elegir un punto o parcela permite otra consulta. Se valida longitud de cada serie y se rechazan series incompletas. La integración usa JSON por nombre y la infraestructura existente; no requiere pandas ni el cliente binario del ejemplo.

Playwright contra los servidores locales obtiene respuesta real sin fallback stale: 336 horas, las 13 variables, ubicación exacta solicitada y zona America/Santiago. Comprueba selección de gráficos de viento a 180 m y temperatura a 80 m, activación/desactivación del viento y cero excepciones JavaScript. Evidencia: `foresta-frontend/artifacts/territorial/meteo-results.json`, captura revisada `meteo-verified.png` y prueba `tests/territorial/meteo.playwright.mjs`. Las 29 pruebas territoriales pasan; incluyen compatibilidad del histórico y rechazo de series incompletas. Evidencia backend: `artifacts/territorial/meteo-tests.txt`.

Verificado en QA local; se conserva la configuración de licencia para producción. No se activan cuentas ni servicios comerciales. Las alturas de viento/temperatura son variables del modelo, no mediciones de estaciones locales.
