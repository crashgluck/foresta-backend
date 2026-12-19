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


## Diagnóstico de búsqueda Sentinel-2 sin resultados

Consulta real del 12 de noviembre al 12 de diciembre de 2026: CDSE y Earth Search devuelven 14 candidatos y ninguno cumple 25% de nubosidad. CDSE informa un mínimo de 50,26%; no se trata de ausencia de adquisiciones. La respuesta ahora incluye cantidad de candidatos, mínimo de nubosidad, fechas consultadas y motivo de lista vacía (filtro, sin adquisiciones o metadatos de nubes ausentes). Se invalida la caché del esquema anterior.

La UI muestra la diferencia y permite consultar explícitamente con cualquier nubosidad; no relaja el filtro silenciosamente ni cambia las fechas. Los porcentajes siguen visibles y no garantizan píxeles útiles sobre Foresta. Procesamiento COG y máscara SCL siguen siendo un paso separado.

46 pruebas territoriales correctas, incluida la distinción de causas y el manejo de nubosidad desconocida. ESLint de la página sin errores/advertencias. Build de producción correcto, con el aviso habitual del tamaño de Cesium. En esta iteración no se repitió Playwright ni se validó el procesamiento de bandas. Evidencia de pruebas: `artifacts/territorial/satellite-search-tests.txt`.


## Corrección de fechas al crear un trabajo Sentinel-2

El POST de Procesar COG fallaba porque SatelliteQuery validaba start/end como objetos date y JobCreate los entregaba sin conversión al JSONField parameters. Se normalizan ambas fechas a cadenas ISO después de validarlas y antes de comparar trabajos o persistirlos. No se cambia el codificador general del modelo ni se omite la validación de fechas.

Las regresiones comprueban POST 202 sin DEM, persistencia/recarga de fechas ISO, reutilización del trabajo idéntico pendiente y completado, despacho al worker con cadenas y rechazo 400 de fechas imposibles/invertidas. El procesador remoto se sustituye en esa prueba: demuestra cola y serialización, no descarga ni procesamiento real de bandas. Evidencia: `artifacts/territorial/satellite-job-tests.txt`.


## Procesamiento real SCL y selección de teselas — 12 diciembre 2026

Se diagnosticaron los trabajos operacionales fallidos: el 13/11/2026 ambas teselas revisadas presentan cero píxeles SCL válidos; el 20/11/2026 la tesela 19HBD, con menor nubosidad global, tiene cero píxeles válidos sobre Foresta, pero 19HBE tiene 32,62%. El procesador ahora lee primero la SCL de las candidatas y selecciona por número de píxeles válidos del recorte, no por nubosidad global. Mantiene fecha/filtro solicitados y no mezcla fechas ni rellena nubes. Distingue fallo de lectura de ausencia de píxeles despejados.

Se detectó además un doble desplazamiento BOA: estas escenas publican earthsearch:boa_offset_applied=true aunque raster:bands retiene offset=-0.1. Se respeta el indicador del item para no restar otra vez el offset. Se conservan escala/metadatos y se excluyen reflectancias negativas residuales antes de índices, sin recortar artificialmente los cocientes. Dos resultados intermedios de comprobación se retiraron del catálogo (active=false y trabajos marcados fallidos con motivo), conservando el historial.

Trabajo final real completado: 49a276d6-bda6-43ee-ae88-c3b3017af54e. Dataset activo c705946d-994a-4b95-a6ce-b993e64aba37, adquisición 2026-11-20T14:51:58.489Z, grilla 270×296 a 20 m, 32,6% utilizable. TRUE_COLOR, FALSE_COLOR, NDVI, NDMI y NBR generados; PNG color natural inspeccionado. Se verificaron matrices finitas de índices y límites [-1,1]. NDVI 0,1006–0,6932; NDMI -0,1928–0,4499; NBR -0,0674–0,6313. Evidencia: artifacts/territorial/scl-live-results.json. Esto reemplaza el bloqueo de lectura COG de pruebas anteriores para esta adquisición concreta, no certifica todas las fechas ni todos los proveedores.

53 pruebas territoriales correctas, incluyendo selección por SCL local, rechazo de nubes/cirros, error de lectura diferenciado, metadatos serializables y prevención de doble offset. Evidencia: artifacts/territorial/scl-tests.txt. No se repitió Playwright en esta iteración. El resultado cubre solo el 32,6% del recorte; no basta para describir combustible ni simular propagación de todo Foresta. No hay calibración de campo de índices.

Referencias de contraste: https://github.com/Element84/earth-search/issues/71 y https://sentiwiki.copernicus.eu/web/s2-processing .


## Resolución nativa por producto Sentinel-2 — v4

Se leen RGB y NIR originales en una grilla de 10 m para TRUE_COLOR, FALSE_COLOR y NDVI. No se agranda el PNG anterior de 20 m. SWIR se conserva a 20 m para NDMI y NBR; NIR se remuestrea a esa grilla para formar esos cocientes. La SCL nativa de 20 m se pasa a la grilla fina por nearest y conserva su límite de detalle. Los metadatos declaran tamaño, resolución nominal y fracción válida por producto. La interfaz distingue la nueva versión en el selector y muestra la resolución/fracción del producto activo, con compatibilidad para datasets antiguos.

Reprocesamiento operacional real: trabajo 3696f424-ad6f-433d-aba8-14bdf9f15689, dataset 21f0cac4-860a-46c6-9a3e-b65c49c5fd7e, adquisición 20/11/2026. Color/falso color/NDVI: 540×592; NDMI/NBR: 270×296. Cuatro veces más píxeles en los productos de 10 m, mismo recorte y fecha. Cobertura utilizable 32,6%; no se rellenan nubes. Se comprobaron los cinco PNG y dimensiones, matrices e índices dentro de [-1,1]. Captura PNG color natural revisada visualmente. Evidencia: artifacts/territorial/native-resolution-live.json.

54 pruebas territoriales correctas. La regresión específica del pipeline usa bandas sintéticas con detalle alternante a 10 m y comprueba que no se pierde en NDVI, que la SCL enmascara sus cuatro celdas hijas, que SWIR se solicita a 20 m y que PNG/metadatos corresponden a sus grillas. Evidencia: artifacts/territorial/native-resolution-tests.txt. ESLint de la página correcto. No se repitió Playwright en esta iteración; la validación de interfaz de esta mejora se limita a compilación y lint.

El archivo privado indices.npz contiene NDVI en la grilla fina y NDMI/NBR en la gruesa; usar valid_10m y transform_10m para NDVI, valid_20m y transform_20m para SWIR. El alias valid conserva la máscara de 20 m. La resolución declarada es nominal; las grillas de visualización se mantienen geográficas WGS84 y ajustadas al mismo bbox. Esto no añade precisión al DEM ni detalle submétrico al satélite.


## Simulacro geométrico de incendio — primera versión

Tres pruebas nuevas de geometría pasan: procedencia oeste produce frente este a la distancia supuesta, retroceso y cierre del contorno; extensión proporcional al tiempo sin inventar efecto de temperatura; rechazo de parámetros inválidos. Evidencia reproducible: foresta-frontend/tests/territorial/fireExercise.test.mjs.

Playwright con Meteo real en QA pasa elección de foco mediante clic sobre terreno, tasas explícitamente ficticias, preparación, reproducción, pausa, avance al final por slider, reinicio y eliminación. Cero excepciones JavaScript. Artefactos frontend: artifacts/territorial/fire-exercise-results.json y fire-exercise.png, captura revisada visualmente. Prueba: tests/territorial/fireExercise.playwright.mjs. ESLint de los archivos nuevos y página correcto. No se crearon incidentes ni se alteró backend para esta función.

Límite deliberado: no se valida una predicción de avance físico. La temperatura, humedad y velocidad del viento se muestran como contexto; únicamente la dirección del viento orienta la envolvente. Faltan modelo/cartografía de combustible, humedad y calibración para inferir tasas físicas. La simulación no debe usarse para decisiones de emergencia. El motor conserva la instantánea y usa tasas introducidas por el usuario. No se ha desplegado a producción.


## Simulacro espacial v2: pendiente, cobertura y edición manual

Se reemplaza la elipse activa por avance de celdas con tiempos Dijkstra sobre DEM y cobertura. Endpoint de contexto protegido y de lectura. La preclasificación automática se limita a umbrales NDVI revisables; no detecta automáticamente árboles, matorrales, viviendas ni humedad del combustible. Agua de los cinco polígonos OSM conocidos, sin verificación de campo. No se añaden incidentes operativos ni se cambia el inventario original de parcelas.

56 pruebas backend correctas, incluidas lectura de NDVI, conservación de NoData/desconocido, separación de agua y permisos del endpoint. Ocho pruebas frontend de simulación correctas (tres de la versión geométrica y cinco de la espacial): tiempos conocidos en terreno plano, efecto firmado de pendiente, agua/NoData y diagonales, desconocido/NDVI no aceptados como combustible por defecto, factores y prioridad de zonas manuales, rechazo de polígonos cruzados.

Datos operacionales reales: grilla 90×99 (~59,8×59,7 m), DEM 928f7e87-0b16-406c-a6aa-aaa1fd32f873, Sentinel 21f0cac4-860a-46c6-9a3e-b65c49c5fd7e. Conteos: 5.770 desconocidas, 318 agua, 2.434 NDVI medio, 362 alto, 26 baja señal. En un ejercicio numérico acotado se alcanzan 61 celdas; 57 tiempos cambian al activar el coeficiente hipotético de pendiente, comparado con el mismo ejercicio K=0. Ninguna celda de agua o desconocida se alcanza, sin borde truncado en ese caso. Esto verifica el algoritmo y sus supuestos, no su correspondencia con un incendio. Evidencia: backend artifacts/territorial/fire-context-real.json y frontend artifacts/territorial/fire-grid-native-results.json.

Playwright sobre QA con DEM, Meteo y NDVI reales pasa carga del contexto, cobertura raster, aceptación de borrador/desconocido desmarcadas inicialmente, dibujo y guardado local de un polígono manual, preparación, reproducción, pausa, slider hasta el final, reinicio y eliminación. Cero excepciones JavaScript. La zona manual dibujada en la prueba es un supuesto de prueba, no una clasificación observada ni guardada en producción. El fixture QA copia solo el índice satelital público y sus metadatos. Evidencia frontend: artifacts/territorial/fire-grid-results.json y fire-grid.png, captura revisada visualmente. Prueba reproducible tests/territorial/fireExercise.playwright.mjs. Backend: artifacts/territorial/fire-grid-backend-tests.txt.

Los factores de cobertura y pendiente permanecen hipotéticos, editables y visibles, con marca SIMULACRO en DOM y en el foco del canvas. Las casas/jardines son una clase mixta manual; NDMI no se convierte en humedad de combustible. Temperatura/humedad/velocidad del viento no se traducen en tasas físicas. Persisten bloqueos para uso predictivo: combustible y humedad medidos, viento local, calibración/validación, saltos, copas y extinción. No desplegado a producción.


## Controles de viento para el simulacro

Se agrega selección entre viento Meteo y manual, dirección 0–360° con brújula/deslizador y velocidad 0–120 km/h. La fuente manual se identifica en el mapa y la instantánea. Se aceptan escenarios manuales sin requerir Meteo; las tarjetas meteorológicas originales se conservan. La calma elimina las flechas y usa tasas base simétricas. Cambiar viento, fuente, referencia o respuesta invalida la solución preparada.

La respuesta a velocidad es una hipótesis lineal explícita y editable (referencia inicial 20 km/h), no un modelo físico. El panel muestra tasas efectivas; se puede desactivar la respuesta para usar solo la dirección. Diez pruebas de simulación pasan, incluidas referencia/calma/límites, rotación del frente y cambio de tiempos al aumentar velocidad. ESLint de los archivos nuevos/página/panel sin errores ni advertencias. No se cambió backend.

Playwright con datos reales de Meteo/DEM/NDVI y una zona manual de prueba verifica fuente manual, rumbo oeste/este, velocidad 20/40 km/h y tasa efectiva frontal 10/16 m/min bajo el ejemplo, invalidación de escenario al editar, calma 4/4/4, preparación/reproducción y controles anteriores. Cero excepciones JavaScript. Artefactos frontend: artifacts/territorial/fire-wind-results.json y fire-wind.png (captura revisada), tests/territorial/fireWind.playwright.mjs. No equivale a validación de tasas contra incendios observados.


## Corrección de conexiones MySQL en worker — 15 diciembre 2026

La traza productiva muestra 4031 al consultar territorio tras carga GIS y 2013 al guardar el estado de error con la misma conexión. Se añade worker_connection_scope y checkpoints antes de acceso a territorio/catálogo, caché persistente tras red, publicación de productos, importaciones y persistencia de estado. Solo cierran conexiones fuera de transacciones dentro del worker CLI. Se conserva el claim atómico y no hay reintento automático de etapas con efectos.

60 pruebas territoriales pasan, cuatro nuevas: ámbito CLI aislado y respeto de atomic/autocommit=False; restauración de contexto ante excepción; error OperationalError(4031) simulado con guardado FAILED y siguiente trabajo COMPLETED sin reejecutar el primero; recuperación antigua por --job sin cambiar otros trabajos. Evidencia artifacts/territorial/worker-connection-tests.txt. Las pruebas usan SQLite y simulación de desconexión, no reproducen un wait_timeout real en MySQL/cPanel. No se ejecutaron cambios ni trabajos en el hosting desde esta sesión.


## Arranque de hilos e importación directa — 15 diciembre 2026

Se limita por defecto a un hilo OpenBLAS/OMP/MKL/NumExpr/GDAL/OpenJPEG antes de inicializar Django en CLI/Passenger, respetando valores explícitos del proceso. Downloader serial por defecto para evitar cuatro hilos extra. El importador DEM directo entra al ámbito de conexiones MySQL y renueva tras el sombreado antes de metadatos. Se distingue OperationalError de fallos de raster y se mantienen privados detalles del error.

Se prueba inicialización de variables, preservación de configuración explícita, ámbito del importador y mensaje de fallo de base de datos. Importación NumPy y producto escalar real correctos con las seis variables en 1. La validación sigue siendo local; no se reprodujo la cuota CloudLinux/NPROC ni un timeout real de MySQL en el hosting. Evidencia: artifacts/territorial/hosting-resource-tests.txt.
