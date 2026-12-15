# Guía de uso

Abra **Inteligencia Territorial** en la navegación. El mapa de parcelas y BRIFO siguen disponibles en sus rutas originales.

## Explorar

- Arrastre para navegar; rueda para zoom; Ctrl + arrastrar para inclinar y orbitar.
- Cambie entre 2D/3D, restablezca la cámara y use pantalla completa en la barra superior.
- Busque por código de parcela o nombre de sector. La búsqueda opera sobre las capas cargadas; activar una capa permite buscar sus elementos.
- Seleccione un elemento para ver su información original; una parcela permite abrir su ficha existente. Los estados propuesto/pendiente/verificado se conservan.
- La posición inferior usa latitud/longitud WGS84. `Z visual` se identifica con la resolución/datum del dataset; no es una cota de ingeniería certificada.

Si no existe DEM importado, se muestra el elipsoide de referencia sin terreno inventado y se deshabilitan los análisis que lo necesitan. El catálogo puede contener cero elementos de una categoría: no se crean cámaras, caminos o recursos para llenar la pantalla.

## Mapa o satélite

En la barra superior, pulsa **Mapa** o **Satélite**. El cambio conserva la cámara, el relieve y las capas, y funciona tanto en 2D como en 3D. Satélite reutiliza Esri World Imagery del mapa existente; oculta el sombreado gris y conserva la atribución del proveedor. Esta imagen base no sustituye los productos Sentinel fechados usados para análisis.

## Capas

Use los interruptores y controles de transparencia. Despliegue “Fuente y límites” para revisar fecha, procedencia y resolución. Guarde la configuración con el icono de guardar; es individual por usuario. Pliegue ambos paneles para ampliar el mapa. Atajos: H cámara inicial, L capas, Esc finalizar/limpiar medición.

## Medición

Seleccione distancia o superficie y añada vértices sobre el terreno. Las medidas son horizontales aproximadas. Para perfil, marque dos o más puntos y pulse “Calcular perfil”. El gráfico inferior muestra elevación contra distancia; no inventa datos fuera del DEM. Más muestras no aumentan la precisión del origen.

## Meteorología e historia

Seleccione una parcela/sector/punto o use el centro del territorio. Consulte pronóstico o un intervalo histórico de hasta 31 días, terminado al menos seis días atrás. La aplicación indica la fecha de consulta y si utiliza una copia en caché. Una falla sin datos guardados se muestra como error.

El gráfico permite cambiar variable; el slider selecciona hora. Reproduzca, pause o cambie velocidad. Los valores del panel y el viento corresponden a esa hora. La dirección meteorológica indica **desde dónde viene** el viento; las flechas avanzan hacia su destino. La animación es ilustrativa, uniforme en el AOI y no reproduce turbulencia o canalización en quebradas.

Para lluvia acumulada, el escenario hidrológico puede utilizar 24 horas completas desde la hora seleccionada. Verifique si está usando pronóstico, modelo reciente o reanálisis histórico.

## Hidrología y topografía

Seleccione DEM, lluvia 10/25/50/100 mm o personalizada, coeficiente C y umbral contribuyente. Un OPERADOR o administrador puede solicitar procesamiento. El trabajo queda en cola hasta que se ejecute el worker configurado. Puede cancelar pendientes; un trabajo ya iniciado deja de publicar resultados al terminar.

Revise drenajes potenciales, cuencas del recorte, pendientes, orientaciones, cruces con caminos y sectores topográficos candidatos a erosión. Los volúmenes son C·P·A. No son profundidades, caudales ni mapas de inundación. Los cruces proponen lugares de inspección; requieren confirmar alcantarillas, obstrucciones y estado real del camino. Si una cuenca llega al borde, amplíe el DEM.

## Vegetación y Sentinel-2

Busque fechas y nubosidad en Copernicus Data Space. Cada adquisición conserva su fecha real y nubosidad de escena. “Procesar COG de esta fecha” solicita bandas públicas disponibles de esa fecha; el worker informa la escena efectivamente utilizada. Después de completar el trabajo, seleccione imagen y producto: color natural, falso color, NDVI, NDMI o NBR. Los píxeles descartados por SCL son transparentes.

Compare fechas cambiando el dataset procesado. La nubosidad de escena no garantiza cielo despejado sobre Foresta. Revise el porcentaje de píxeles válidos y las estadísticas. La leyenda de índices va de −1 a 1; no implica una categoría validada de peligro o severidad. La primera versión no calcula dNBR operacional.

## Prevención de incendios

El panel muestra variables meteorológicas y enlaza la gestión BRIFO existente. Los datos de vegetación y de comunidad deben revisarse por separado. No hay predicción de propagación ni FWI operativo. La falta de una variable no se reemplaza por un valor favorable.

## Planificación

Seleccione posiciones sobre caminos habilitados, añada hasta dos aljibes y dos vehículos de ronda, configure velocidades y un destino. Guarde escenarios hipotéticos para volver a cargarlos. El cálculo utiliza exclusivamente red real verificada y vigente; no conecta tramos ausentes ni atraviesa parcelas para completar una ruta.

Si no hay red habilitada o está desconectada, el resultado será explícito. La cobertura 5/10/15/20 min describe tramos alcanzables, no llegada a cualquier punto dentro de un polígono. Confirmar accesos/puentes/pesados en BRIFO y en terreno. No despacha vehículos ni autoriza evacuaciones.

## Visibilidad

Seleccione observador, altura de cámara/torre, objetivo, radio, orientación y campo visual. Consulte verde visible / rojo oculto. La API permite combinar hasta cuatro observadores; la interfaz inicial configura uno por análisis. No representa toda la vegetación ni garantiza detectar humo.

## Drones e importaciones

OPERADOR o superior puede subir GeoJSON WGS84 (máximo 5 MB) y DEM/DSM GeoTIFF con CRS (máximo 100 MB). Declare nombre, metros, resolución y datum. El raster se valida y procesa por worker. El vector queda como dataset separado y se puede mostrar, sin duplicar el inventario de parcelas. GeoJSON solo admite puntos, líneas y polígonos simples en esta versión.

LAS/LAZ, ortomosaicos grandes, KML/KMZ/GPX requieren conversión/preparación en QGIS o Metashape. Los flujos originales que ya admiten importaciones conservan su acceso. No calcule volúmenes de obras pequeñas con DEM satelital de 30 m.

## Errores y permisos

CONSULTA explora y guarda sus preferencias; OPERADOR crea análisis/importaciones/escenarios. Revise el mensaje del trabajo si el worker carece de librerías, falta un archivo o la red no está habilitada. Las integraciones con proveedores pueden fallar o requerir configuración de licencia. La app no simula una respuesta real para ocultar esos errores.


## Cuencas, movimiento y posibles obstrucciones

En Hidrología, procesa un escenario o abre un análisis completado. Activa las capas Cuencas del recorte, Drenajes potenciales, Acumulación de área contribuyente y Depresiones del DEM a revisar. Usa Animar escurrimiento potencial para mostrar flechas aguas abajo y partículas ilustrativas. Al desactivarlo se detiene la animación.

La acumulación representa área aportante en hectáreas; el volumen C·P·A es potencial de escurrimiento. No se representa agua embalsada ni un caudal calculado. Las depresiones muestran dónde priority-flood tuvo que rellenar el DEM; pueden corresponder a relieve real, embalses, vegetación o artefactos. No son obstrucciones confirmadas ni profundidad de inundación.

Para revisar un bloqueo de alcantarilla o cauce se necesita inventario y levantamiento de esa obra, sección hidráulica, terreno de mayor resolución, lluvia/intensidad y contraste en campo. El DEM de 30 m sirve para priorizar sectores y aportes, no para diagnosticar esos bloqueos pequeños. Cruces con caminos solo existen cuando hay caminos reales registrados.

El zoom conserva una separación mínima del terreno y limita la inclinación. El detalle visual adicional interpola el mismo DEM y no mejora su precisión. Restablece la cámara con H si pierdes el encuadre.


## Animación corregida de desniveles (v6)

Abre Hidrología y selecciona el análisis completado más reciente, o vuelve a procesar uno anterior. Activa Drenajes potenciales, Lagunas cartografiadas y Destinos del escurrimiento, y marca Animar escurrimiento potencial. Los análisis anteriores a v6 no habilitan esta animación. Los recorridos completos conservan o bajan cota hasta terminar; la partícula pausa en el destino y luego reinicia desde su origen.

El punto verde indica llegada potencial a un polígono de agua cartografiado; el ámbar indica borde o depresión sin conexión resuelta. Pulsa el destino para consultar su tipo y nombre. No todas las cuencas alimentan una laguna. En la verificación real cinco recorridos seleccionados llegan a agua: uno a La Laguna, dos a El Totoral y dos a un polígono sin nombre OSM. Los polígonos son cartografía comunitaria, sin verificación de obra. La selección animada está limitada por rendimiento; no cuenta todos los aportes.

Los destinos sin conexión no se convierten en salidas artificiales. Hay que comprobar el terreno, la vegetación y los conductos/alcantarillas. El agua no se muestra acumulándose ni rebalsando: eso requiere niveles y un modelo hidráulico.


En Meteorología, pulsa Consultar pronóstico. El punto inicial es −32.5666, −71.2759; puedes elegir otro en el mapa. Las tarjetas incluyen probabilidad y cantidad de lluvia, viento/dirección a 10/80/180 m y temperatura a 2/80/180 m. El selector Variable del gráfico permite recorrer esas series horarias. Las variables no disponibles en consultas históricas se deshabilitan en el selector.


Los productos nuevos Sentinel-2 muestran «color/NDVI 10 m» en Imagen procesada. TRUE_COLOR, FALSE_COLOR y NDVI aprovechan bandas de 10 m; NDMI/NBR mantienen 20 m. La nota de resolución cambia con el producto seleccionado. Para ver la adquisición reprocesada, pulsa Actualizar catálogo y selecciona la entrada nueva del 20/11/2026. Las imágenes anteriores de 20 m se conservan para comparación; la SCL sigue teniendo 20 m de detalle.


## Simulacro de avance geométrico de incendio

En Incendios, pulsa Consultar pronóstico y elige una hora en la línea temporal. En Simulacro de avance, pulsa Elegir foco en el mapa y marca un punto del terreno. Introduce tasas hipotéticas frontal, de retroceso y lateral en m/min y duración (1–120 minutos); Usar ejemplo ficticio 10 / 2 / 4 sirve para aprender los controles, no son tasas recomendadas ni calculadas para Foresta. Pulsa Preparar simulacro y Reproducir simulacro. Puedes pausar, mover Minuto del simulacro, reiniciar o quitar el ejercicio. La reproducción avanza un minuto simulado cada 0,6 segundos. Cambiar tasas/duración borra el escenario preparado; cambiar la hora/foco no cambia su instantánea: vuelve a prepararlo para comparar.

El viento a 10 m de la hora seleccionada orienta la envolvente hacia su destino (dirección de procedencia +180°). Su velocidad, temperatura y humedad se conservan como contexto con fecha y lugar de consulta. No se infiere velocidad del fuego a partir de esos datos. El foco y las tasas se fijan al preparar; la instantánea no cambia con consultas meteorológicas posteriores. El ejercicio se muestra en naranja con marca SIMULACRO; al quitarlo o salir de Incendios se retira la envolvente. No se guarda como incidente BRIFO ni modifica inventario/recursos.

Esta primera versión es una envolvente geométrica para entrenamiento. No calcula combustión, pendiente, cambios horarios del viento, combustible ni su humedad, focos secundarios, extinción o barreras. Un terreno o laguna visible puede ser atravesado por la envolvente porque no es un modelo de propagación. No ofrece horas de llegada ni decisiones de evacuación. La cobertura Sentinel válida parcial no se convierte automáticamente en combustible.


## Simulacro con terreno y cobertura (training-grid-v2)

Esta versión sustituye la elipse como motor activo. En Incendios, consulta Meteo y elige la hora. Selecciona un Sentinel procesado y pulsa Cargar terreno y borrador. Mostrar borrador de cobertura superpone una leyenda: NDVI medio/alto/bajo y desconocido; no identifica especies, casas ni combustibles. Usa clases NDVI como supuestos sin validar solamente si aceptas esa aproximación para el ejercicio.

Para corregirlo: elige Clase de zona manual (pastizal, matorral, arbolado, construcciones/jardines mixtos, suelo, agua o desconocido), pulsa Dibujar zona de cobertura, marca al menos tres vértices y pulsa Guardar zona dibujada. Puedes deshacer, exportar e importar GeoJSON con properties.cover (códigos 0–9). Las zonas se guardan en el navegador por cuenta, no en inventario ni en incidentes BRIFO; exporta para compartir o respaldar. En superposiciones prevalece la última zona manual. Se rechazan polígonos cruzados, degenerados o excesivos.

Por defecto el desconocido detiene el avance; permitirlo requiere marcar una opción explícita. La falta de elevación siempre bloquea. Agua cartografiada/manual bloquea en este modelo de entrenamiento, sin simular pavesas ni saltos. Las zonas construidas son mixtas, sin presuponer barreras seguras. En el entorno habitual se incorporaron los cinco polígonos públicos OSM ya descargados, conservando su carácter de cartografía comunitaria sin verificación de terreno.

Marca un foco, introduce tasas y revisa Factores hipotéticos de cobertura y pendiente. Factor 1 conserva la tasa y 0 bloquea; no se asigna una velocidad real a partir del nombre de cobertura. El botón del ejemplo 10 / 2 / 4 carga además factores ficticios y coeficiente de pendiente 2, visibles y editables. Coeficiente 0 desactiva el efecto del relieve. Después prepara y reproduce. Cambiar terreno, zonas o aceptación del borrador invalida la simulación preparada; cambia hora/foco y vuelve a preparar para comparar otra instantánea.

La visualización usa celdas aproximadas de 60 m, limitadas por DEM/DSM; pueden omitir barreras estrechas y el DSM puede incluir vegetación. El aviso de borde indica resultado truncado. No hay validación física de tasas, combustibles, humedad de combustible ni propagación por copas/extinción. Temperatura, humedad del aire y velocidad del viento siguen siendo contexto; la dirección del viento orienta las tasas introducidas. NDMI permanece como consulta de vegetación, sin conversión a humedad de combustible.


## Control de viento del simulacro

En Incendios > Viento del simulacro elige Meteo de la hora seleccionada o Manual · hipotético. Copiar Meteo al control manual toma sus valores como punto de partida para variarlos. En manual tienes dirección de procedencia 0–360°, brújula de ocho botones y velocidad 0–120 km/h con deslizadores. 270° significa viento desde el oeste y orienta el frente al este. El mapa muestra el origen del viento usado y sus flechas; en calma (0 km/h) se retiran. El viento manual puede usarse aunque no se haya consultado Meteo.

Aplicar respuesta hipotética a la velocidad controla una regla de entrenamiento, no una calibración física: las tasas frontal/retroceso ingresadas corresponden al viento de referencia editable (20 km/h inicialmente). Se interpolan linealmente desde la tasa lateral en calma hasta las tasas ingresadas a la referencia, con límites 0–200 m/min. La tasa lateral queda fija. Por ejemplo, tasas 10/2/4 y referencia 20 producen 16/0/4 a 40 km/h. En calma se usan 4/4/4, sin sesgo de dirección. Con respuesta desactivada, velocidad positiva no modifica las tasas, solo la dirección; en calma se conserva la simetría.

El panel muestra Tasas efectivas antes de preparar. Cambiar dirección, velocidad, fuente o respuesta invalida el avance anterior: pulsa Preparar simulacro y Reproducir para comparar el nuevo escenario. El coeficiente de pendiente y los factores de cobertura se aplican después sobre esas tasas efectivas. Las tarjetas Meteo conservan los valores consultados; no se sustituyen por el viento manual. Todo sigue marcado SIMULACRO.
