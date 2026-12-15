# Metodología geoespacial

## Coordenadas y elevación

GeoJSON RFC 7946: `[longitud, latitud]`, WGS84. Las parcelas heredadas pueden contener `[lat,lng]`, listas anidadas o objetos `{lat,lng}` y se normalizan sin alterar el origen. Los análisis métricos se reproyectan a UTM 19S, EPSG:32719, apropiado para Foresta. La región pública inicial se deriva del inventario local: aproximadamente 71.321–71.264° O y 32.561–32.507° S. No representa un deslinde legal.

El heightmap tiene filas norte→sur y su bbox referencia centros de muestras. Se expande medio píxel al recuperar el transform raster. Interpolación bilineal para alturas; nearest para SCL. Se rechaza NoData en DEM de análisis. No se rellenan huecos externos con montañas artificiales. Los artefactos se verifican con checksum.

GLO-30 utiliza alturas ortométricas EGM2008. Cesium usa geometría elipsoidal; esta primera versión conserva los valores del DSM para la representación local y **no aplica una transformación vertical geoidal certificada**. La UI identifica `Z visual` y el datum de origen. El posicionamiento absoluto puede tener un desplazamiento vertical; incorporar una grilla geoidal/controles antes de mezclar levantamientos o usar cotas para ingeniería. La exageración vertical afecta exclusivamente la visualización.

## Medición y perfiles

Distancias horizontales por Haversine, radio 6.371.008,8 m; áreas mediante integral de polígono esférico. Son aproximaciones de superficie horizontal, no distancias sobre ladera ni superficies construidas. Pruebas: grado ecuatorial ~111.195,08 m, cuadrado de 100 m ~10.000 m², simetría y orientación. No se aplican fórmulas métricas directamente a grados.

Perfiles: hasta 256 muestras a distancias uniformes sobre la polilínea, alturas bilineales del DEM. Fuera del DEM: `null`, nunca cero inventado. Muestrear más fino no mejora la resolución real del origen.

## Hidrología

1. DEM real con buffer de 0,07° por lado, configurable, incluyendo cuencas fuera de parcelas.
2. Reproyección a grilla métrica, resolución mínima efectiva igual a la del dataset.
3. Desde v6 se preserva el DEM original para enrutamiento. Priority-flood desde bordes y agua cartografiada se conserva como diagnóstico de relleno y orden para flats; su altura rellenada no se usa para hacer subir las partículas.
4. D8: máximo descenso del DEM original dividido por distancia métrica; vecinos diagonales con distancia √2. Solo se acepta el padre de priority-flood si no aumenta la cota, sin tolerancia ascendente. Una depresión sin salida queda terminal. Los píxeles cuyo centro cae en agua cartografiada son terminales; no se fuerza el drenaje desde otras cuencas ni se modela un vertedero.
5. Acumulación por orden topológico, incluyendo la celda receptora. La suma de acumulaciones en salidas debe igualar el número de celdas. Se verifica esta conservación.
6. Cada celda hereda la salida final: cuencas del recorte, con condición de borde abierta. No se afirma conocer aportes exteriores al DEM.
7. Drenajes según área contribuyente configurable en hectáreas. Pendiente en grados desde gradiente métrico. Aspecto de máxima bajada, horario desde norte; plano sin orientación.
8. Intersecciones exactas de drenajes con caminos en UTM mediante Shapely/STRtree. Son candidatos para inspeccionar alcantarillas o erosión, no una obra dimensionada.
9. Susceptibilidad topográfica experimental: pendiente >15° y área contribuyente >la mitad del umbral de drenaje. No estima pérdida de suelo ni incorpora suelo, cobertura o prácticas de manejo.

Las trayectorias de animación parten de cabeceras que superan el umbral y continúan hasta el terminal, sin reinicios en confluencias. Se publican hasta 80, priorizando llegadas al agua; el visor anima hasta 40 por rendimiento. La selección no es un censo de todos los aportes. Cada destino distingue agua cartografiada, borde del DEM o depresión sin conexión resuelta. El reinicio del ciclo ocurre después de una pausa en el destino. La velocidad y la pausa son ilustrativas.

Convención D8: 1 N, 2 NE, 3 E, 4 SE, 5 S, 6 SO, 7 O, 8 NO; 0 salida. Se conserva el raster numérico en `analysis.npz` privado.

Escenarios de lluvia: 0–1000 mm, coeficiente C entre 0–1. `V = C × P(mm)/1000 × A(m²)` produce m³ potenciales acumulados. No calcula caudal, velocidad, altura de agua, desbordes ni presión. No incluye intensidad, infiltración dinámica, tiempo de concentración, alcantarillas ni ecuaciones de Saint-Venant. Cambiar la lluvia cambia el volumen, no la dirección topográfica. Ninguna animación equivale a una simulación hidráulica validada.

## Sentinel-2

Bandas: RGB B04/B03/B02; falso color B08/B04/B03; NDVI=(B08−B04)/(B08+B04), NDMI=(B08−B11)/(B08+B11), NBR=(B08−B12)/(B08+B12). Se aplican escala/offset STAC a DN. División por cero y datos no finitos producen NoData. Se conservan clases SCL 4,5,6,7; sombras, nubes, cirros, nieve, saturación y NoData quedan transparentes. Unclassified SCL7 puede contener contaminación; no equivale a máscara perfecta.

Análisis a ~20 m para respetar SWIR/SCL. RGB original 10 m se remuestrea. La nubosidad global de escena se distingue del porcentaje válido sobre el AOI. RGB usa estiramiento visual fijo y gamma 2,2; no modifica los índices numéricos. Se conservan matrices de índices, metadatos y fecha real. Espejo COG y catálogo CDSE pueden tener identificadores distintos; al solicitar una fecha se informa la escena efectivamente procesada.

dNBR requiere dos adquisiciones alineadas, radiometría comparable y máscara válida común; no se clasifica automáticamente severidad. Su cálculo/validación operacional queda pendiente. NDVI/NDMI no predicen propagación ni equivalen directamente a combustible disponible.

## Visibilidad

Líneas de visión a través de celdas raster con muestreo de media celda. Altura del observador/objetivo configurables; radio máximo 3 km; orientación y FOV horarios desde norte. Curvatura terrestre y refracción estándar 0,13. Resolución mínima 60 m para contener costo. Hasta cuatro observadores combinados por unión lógica; verde visible, rojo bloqueado por relieve, fuera del análisis sin clasificar.

No modela óptica PTZ, humo detectable, bruma, todos los árboles ni edificaciones. Una cobertura potencial no certifica detección temprana.

## Rutas y cobertura

Solo caminos BRIFO VERIFIED, sin incidente/simulación, hash geométrico vigente y habilitación explícita `route_enabled`. GeoAsset enlazado debe continuar activo/operativo. Clasificaciones bloqueadas/restringidas quedan fuera. Aljibes requieren habilitación de pesados y de camiones aljibe. Bloqueos por ID admitidos en el escenario.

Shapely divide la red en intersecciones; se asumen cruces al mismo nivel. Posiciones a no más de 30 m del trazado, insertadas en su segmento, sin unir redes desconectadas. La pendiente se muestrea en todo el tramo, no solo en los extremos; máximos experimentales 20% aljibes / 35% ronda. Velocidad limitada por escenario/camino y reducida por pendiente. Dijkstra minimiza minutos estimados. Coberturas 5/10/15/20 min son fracciones de segmentos alcanzables, no envolventes convexas que atraviesan cerros. No incluyen activación, tráfico, ancho de giro ni garantías de evacuación.

## Incendios y obras

Se muestran meteorología y capas originales por separado, con fuentes. FWI permanece deshabilitado: exige mediodía local, lluvia de las 24 h anteriores, humedad/temperatura/viento apropiados, inicialización y continuidad histórica. No se presenta un score arbitrario como FWI.

No se calculan cortes/rellenos pequeños con GLO-30. Es necesario un levantamiento de mayor resolución, control vertical común, alineación, máscara y evaluación de incertidumbre. LAS/LAZ/ortomosaicos grandes requieren preparación GIS adicional.


## Ejercicio geométrico de incendio (training-envelope-v1)

Modelo exclusivamente ilustrativo: tasas H (frente), B (retroceso), F (flanco), todas introducidas por el usuario en m/min. Al minuto t la elipse tiene semiejes (H+B)t/2 y Ft, con centro desplazado (H−B)t/2 desde el foco en la dirección de destino del viento. Los desplazamientos locales este/norte se convierten por geodésica esférica (R=6.371.008,8 m). El contorno cerrado usa 72 segmentos. t=0 contiene solo el foco. Parámetros acotados: tasas 0–200 m/min, flanco >0, H+B>0 y duración 1–120 min. La representación se drapea sobre el terreno; ese drapeado no calcula efecto de pendiente.

No aplica Rothermel, FARSITE, FWI ni una correlación arbitraria entre temperatura/viento y propagación. La instantánea meteorológica conserva procedencia, lugar, hora y estado de caché; el viento horario se trata como fijo y uniforme. Las tasas son supuestos visibles; la velocidad del viento no se usa como velocidad del frente. Fuente para delimitar los datos que faltan para un modelo físico: https://www.nwcg.gov/publications/pms437/fuels/surface-fuel-model-selection .


## Motor espacial de entrenamiento v2

GET autenticado fire-context prepara una grilla sobre el bbox de parcelas: nominal 60 m o más si el DEM es más grueso, máximo 25.000 celdas. Alturas del DEM por bilineal; fuera de cobertura null. El NDVI válido se muestrea por celda: 0–0,2 cobertura mixta de baja señal, 0,2–0,5 vegetación media, >=0,5 alta señal. Son umbrales de borrador, no separación validada de pastizal/matorral/bosque. NDVI negativo, NoData o fuera de imagen quedan desconocidos. Agua procede de polígonos cartográficos explícitos. No se interpretan colores de capturas ni se georreferencia Google Maps automáticamente.

Dijkstra calcula tiempos de recorrido en ocho vecinos. La tasa direccional combina frontal/retroceso/flanco introducidos por el usuario mediante una elipse radial orientada al destino del viento. El tiempo por arista es distancia horizontal / (tasa direccional × factor de cobertura × factor de pendiente). La cobertura entre celdas usa media armónica de sus factores. Pendiente firmada = diferencia de cotas / distancia horizontal; factor exp(K×pendiente) acotado a [0,25,4], con K configurable 0–5. Esta fórmula es una regla explícita de ejercicio sin calibración Rothermel/FARSITE. No convertir estos tiempos en predicción o ventanas de evacuación.

El agua y factores cero son inaccesibles. Desconocido bloquea por defecto; el usuario puede aceptar una hipótesis de avance allí. Sin elevación siempre bloquea. Se impide atravesar esquinas de barreras diagonales. Las celdas alcanzadas se dibujan como bandas de filas que conservan huecos de agua/desconocido, no como una envolvente que los rellene. Los datos y supuestos se congelan al preparar. Las zonas manuales revisables prevalecen sobre el borrador, incluyendo cambios expresamente introducidos de cobertura.


## Hipótesis editable de respuesta al viento

La dirección manual usa la misma convención de procedencia meteorológica. La conversión al destino suma 180°. Para velocidad V, referencia Vr>0 y tasas base H/B/F, la respuesta activa usa H'=clip(F+(H-F)V/Vr,0,200), B'=clip(F+(B-F)V/Vr,0,200), F'=F. V=0 produce H'=B'=F'=F. Si la respuesta está desactivada, V>0 conserva H/B/F. La regla está separada en fireWind.js y no pretende representar una función física de propagación. El solver espacial recibe las tasas efectivas y aplica sus factores de cobertura y pendiente ya declarados. Fuente, velocidad, referencia, respuesta y tasas base/efectivas se guardan en la instantánea del ejercicio en memoria.
