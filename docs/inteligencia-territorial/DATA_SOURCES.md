# Fuentes, licencias y restricciones

Revisión documental: 11 de diciembre de 2026. No se contratan servicios ni se crean cuentas de pago.

| Fuente | Integración | Condición / limitación |
|---|---|---|
| Cartografía operacional | Adaptadores a modelos existentes | Precisión/fecha según el registro; no implica verificación catastral |
| Copernicus DEM GLO-30 público | Importador COG de AWS y teselas locales | Modelo de superficie ~30 m, release 2021, no topografía de obra |
| OpenTopography | Importador CLI con API key | Acceso, cuotas y licencia según cuenta/producto; no validado sin clave |
| Copernicus Data Space STAC | Búsqueda Sentinel-2 L2A por fechas/nubosidad | Metadatos; una escena catalogada no es una imagen procesada |
| Earth Search | COG Sentinel-2 L2A públicos para procesamiento local | Espejo de datos Copernicus; validar bandas/escala/máscara |
| Open-Meteo | Pronóstico, histórico, humedad, lluvia, viento, ráfagas, ET₀ | Modalidad de licencia explícita; modelos, no estación local |
| OpenStreetMap | Cartografía base del visor | Atribución y política del servidor público de teselas |
| Drone / QGIS / Metashape | GeoJSON y DEM/DSM GeoTIFF importados | CRS/metros/datum/resolución reales; derechos del titular |

## Documentación oficial consultada

- [Copernicus DEM en AWS](https://registry.opendata.aws/copernicus-dem/): COG públicos, cobertura y licencia. El DSM incluye vegetación e infraestructura. El acceso público no requiere una cuenta AWS. La implementación guarda fuente y checksum, y no atribuye la fecha de descarga a la adquisición.
- [Documentación de la tesela DEM](https://copernicus-dem-30m.s3.amazonaws.com/readme.html).
- [OpenTopography para desarrolladores](https://opentopography.org/developers) y [API](https://portal.opentopography.org/apidocs/): SRTM, NASADEM, Copernicus, AW3D30 y ANADEM son alternativas. Integrar su API en software comercial requiere una clave Enterprise según sus condiciones. No se utiliza una clave académica como autorización comercial.
- [CDSE STAC vigente](https://documentation.dataspace.copernicus.eu/APIs/STAC.html): endpoint `https://stac.dataspace.copernicus.eu/v1/`, colección `sentinel-2-l2a`. El catálogo antiguo está deprecado.
- [Sentinel Hub](https://dataspace.copernicus.eu/analyse/apis/sentinel-hub) y [API Process](https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/ApiReference.html): procesado remoto con OAuth/cuotas. Evaluado, no activado ni contratado.
- [openEO CDSE](https://documentation.dataspace.copernicus.eu/APIs/openEO/openEO.html): alternativa de cálculo remoto con cuenta/créditos; no necesaria para el worker local.
- [Colección Earth Search Sentinel-2](https://github.com/Element84/earth-search/blob/main/docs/collections/sentinel-2-l2a.md): bandas COG y radiometría por `raster:bands`. No se asume que DN ya sea reflectancia. El worker exige escala declarada y aplica el offset publicado; verificar productos/baselines ante anomalías conocidas.
- [Términos Open-Meteo](https://open-meteo.com/en/terms) y [precios](https://open-meteo.com/en/pricing): la API gratuita es para uso no comercial, con menos de 10.000 consultas/día, 5.000/hora y 600/minuto. Los datos usan CC BY 4.0. El uso comercial requiere modalidad adecuada; el software permite customer con clave o selfhosted. Producción queda deshabilitada por defecto hasta configurar la modalidad. No se presupone que una comunidad administrada comercialmente califique como no comercial.
- [Forecast API](https://open-meteo.com/en/docs) y [Historical API](https://open-meteo.com/en/docs/historical-weather-api): resolución de modelos y latencia histórica, variables/unidades.
- [Política de teselas OSM](https://operations.osmfoundation.org/policies/tiles/): sin precarga masiva; para operación intensiva usar servidor propio o proveedor autorizado. © OpenStreetMap contributors.
- [Cesium CustomHeightmapTerrainProvider](https://cesium.com/learn/cesiumjs/ref-doc/CustomHeightmapTerrainProvider.html): terreno desde alturas locales. No se utiliza Cesium ion ni token de pago.

## Selección DEM

GLO-30 ofrece una vía pública sin credenciales para iniciar. ANADEM es interesante para hidrología sudamericana por tratarse de un DTM; debe compararse localmente con controles de terreno antes de sustituir GLO-30. SRTM/NASADEM pueden servir de contraste, con otro datum y época. No se mezclan modelos automáticamente. El comando registra el datum y permite importar levantamientos locales de mayor resolución.

## Cuotas, costos y privacidad

El worker local consume CPU/disco del usuario. El hosting de teselas consume almacenamiento y tráfico propios. Sentinel Hub, openEO, claves Enterprise de OpenTopography o planes comerciales meteorológicos pueden generar costos y requieren configuración/autorización ajena a esta implementación. Un dato abierto no implica que todos los servicios de acceso sean ilimitados.

La caché de pronóstico dura una hora; la histórica 24 horas y STAC seis horas. Si falla un proveedor se permite un snapshot de hasta siete días, marcado `stale` con su fecha original. No se presenta como información actual. Reintentos acotados; respuestas de más de 5 MB se rechazan. El servidor no acepta URLs arbitrarias del usuario para descargar COG. Las posiciones meteorológicas se redondean a cuatro decimales; no se transmiten nombres, contactos o fichas de propietarios.


## Agua cartografiada para destinos hidrológicos

Se descargaron cinco vías cerradas OSM con geometría completa mediante Overpass Kumi, consulta GET de `natural=water` y `landuse=reservoir` en bbox sur/oeste/norte/este `(-32.561,-71.322,-32.507,-71.263)`. IDs: 86412740 (Embalse La Laguna), 86413402 (sin nombre), 91806325 (Embalse El Totoral), 155532842 y 1475149991. Los IDs sin nombre conservan su identificador; no se inventan nombres ni límites. Fuente: © OpenStreetMap contributors, ODbL. No equivale a catastro de obras, nivel actual ni deslinde validado. Se guardó la respuesta original privada y se importó como dataset vectorial independiente.

No se usa la existencia de una laguna para atraer agua desde otra cuenca. Los centros de celdas dentro de polígonos se marcan terminales y se exige descenso por el DEM original. Consultas previas a otros servidores fallaron o devolvieron una restricción del servicio; la evidencia procede de la respuesta JSON válida de Kumi.

La respuesta Overpass declara `timestamp_osm_base=2026-05-31T22:37:44Z`. Es una instantánea cartográfica; no demuestra el estado de las lagunas al día de la prueba.
