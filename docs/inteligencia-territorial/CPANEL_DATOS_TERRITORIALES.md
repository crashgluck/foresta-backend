# Trasladar el terreno de Foresta a cPanel

Preparado el 12 de diciembre de 2026. No se ejecutó ningún despliegue ni se accedió al servidor de producción.

## Archivo que debes importar

`foresta-backend/artifacts/territorial/foresta-dem-cpanel.zip`

Tamaño: **1.692.857 bytes**. SHA-256 del ZIP:

```text
92386900d425a5a7a370ef60fb63ef24fc20e447648c22c871ee13f25897d79c
```

Contiene exclusivamente `manifest.json`, `heightmap.json.gz` y `HILLSHADE.png`. No contiene base de datos, usuarios, credenciales ni código ejecutable. No hace falta subir el GeoTIFF original para visualizar el terreno. Conserva el original en tu computador para reprocesarlo.

## Qué existía y qué se regeneró

El usuario confirmó que los archivos anteriores están en otro computador. En esta copia sí estaban el código y los informes, pero no `.territorial/` ni `artifacts/territorial/private/`. La SQLite operacional tenía **cero Dataset, cero AnalysisJob y cero geometrías de parcelas** al iniciar la revisión. No se modificó esa base ni se consultó la base remota.

La evidencia anterior (`VALIDATION_REPORT.md`, `live-analysis-results.json`) identifica:

- Fuente: Copernicus DEM GLO-30, release 2021; tesela `Copernicus_DSM_COG_10_S33_00_W072_00_DEM.tif`, 23.239.757 bytes. No hay evidencia de que se utilizara OpenTopography para ese DEM; la clave estaba pendiente.
- Dataset histórico: `3dc6cf8e-ce29-45e2-93d9-7764ddb6f482` en la base aislada de QA del otro computador.
- Archivos históricos esperados: `data/sources/Copernicus_DSM_COG_10_S33_00_W072_00_DEM.tif`, `data/datasets/3dc6cf8e-ce29-45e2-93d9-7764ddb6f482/heightmap.json.gz` y `HILLSHADE.png`, bajo `artifacts/territorial/private/`.
- Los informes también registran los trabajos hidrológico `39b20078-d159-4020-a515-f0a2f6c27308` y de visibilidad `bcf4620f-1f2d-44c9-b5cb-c3a9618b514c`. El código generaba `jobs/<uuid>/result.json.gz` y, para hidrología, `analysis.npz`. Esos resultados no se recuperaron ni forman parte del paquete de terreno; se conservan sus informes históricos.

Se volvió a descargar la misma tesela pública y se procesó con el código existente. La grilla regenerada coincide **exactamente con el checksum histórico del dataset**:

```text
07a0a64c21f738e266a73e9e7a1709a5a3fe1979b4b71f8b698412be67323089
```

Este checksum de contenido raster es distinto del checksum del ZIP o del archivo gzip.

| Propiedad | Valor |
| --- | --- |
| Dimensiones | 620 × 719 muestras |
| Resolución de procesamiento | 30 m |
| CRS de salida | EPSG:4326 |
| Datum vertical | EGM2008 orthometric |
| Elevación | 2,65–1.065,39 m |
| Bbox de centros de muestra | `[-71.39094064516128,-32.63066550764951,-71.19365935483872,-32.43753449235049]` |
| Nuevo UUID local | `11214e3a-f465-46c6-9d48-ca32fb5fda43` |

Archivos regenerados, relativos a `foresta-backend/`:

| Archivo | Bytes |
| --- | ---: |
| `artifacts/territorial/private/data/sources/Copernicus_DSM_COG_10_S33_00_W072_00_DEM.tif` | 23.239.757 |
| `artifacts/territorial/private/data/datasets/11214e3a-f465-46c6-9d48-ca32fb5fda43/heightmap.json.gz` | 1.456.038 |
| `artifacts/territorial/private/data/datasets/11214e3a-f465-46c6-9d48-ca32fb5fda43/HILLSHADE.png` | 235.089 |
| `artifacts/territorial/foresta-dem-cpanel.zip` | 1.692.857 |

`artifacts/territorial/transfer-inventory.json` registra hashes, archivos y registros territoriales de la prueba actual. Los UUID de las importaciones de prueba son distintos, intencionalmente. No copies `qa.sqlite3` ni `session.json` a producción.

## Cómo funciona el flujo existente

1. `import_territorial_dem` obtiene la tesela Copernicus por lecturas HTTP Range y conserva el original con `--cache-source`. OpenTopography usa una descarga GeoTIFF autenticada; la clave no se guarda en el trabajo ni en el dataset.
2. `processing.ingest_raster` abre GTiff, exige CRS, recorta con dos píxeles de margen y reproyecta por interpolación bilineal a EPSG:4326. Rechaza NoData, unidades incompatibles y más de dos millones de celdas.
3. Guarda alturas en metros en `heightmap.json.gz`; su bbox referencia centros de muestra. `prepare_hillshade` genera el sombreado PNG. Se mantienen fuente, resolución, datum, licencia y checksum en `Dataset`.
4. Django sirve teselas autenticadas de 33 × 33 alturas mediante `terrain/<uuid>/<z>/<x>/<y>/`. Cesium usa ese proveedor y el sombreado. El navegador no abre el GeoTIFF ni necesita rutas de Windows.
5. Ahora las importaciones DEM quedan **inactivas**. La activación usa una transacción y un registro de bloqueo, desactiva otros DEM/DSM y conserva sus archivos, registros y análisis. Se puede volver a activar cualquier versión anterior disponible.

## Instalación de los cambios, cuando autorices desplegar

El ZIP necesita los nuevos endpoints del backend y la sección administrativa del frontend. La aplicación actualmente publicada no conoce este formato hasta que despliegues estos cambios.

1. Conserva el respaldo habitual de la base productiva y del almacenamiento territorial existente. Actualiza el código de ambos repositorios mediante tu procedimiento de despliegue; no reemplaces `.env`, `db.sqlite3`, `media/` ni carpetas persistentes.
2. En cPanel, identifica el intérprete de la aplicación Python y su directorio raíz. Este repositorio requiere **Python 3.10.x** y Django 5.2 LTS. Comprueba `python --version` dentro del entorno virtual seleccionado. No presupongas que el Python predeterminado de Passenger es el mismo. [Compatibilidad Django](https://docs.djangoproject.com/en/5.2/releases/5.2/), [Application Manager](https://docs.cpanel.net/cpanel/software/application-manager/).
3. Crea una carpeta privada persistente **fuera de `public_html`, `media`, `staticfiles`, el build de React y los directorios de releases**. Por ejemplo, `/home/TU_USUARIO/foresta-territorial-data`. Si ya hay datos, conserva su ruta actual y sus archivos; no inicialices un directorio vacío por encima de ellos.
4. Configura en el entorno de Passenger y en el entorno del comando/cron:

```dotenv
DJANGO_ENV=production
TERRITORIAL_DATA_ROOT=/home/TU_USUARIO/foresta-territorial-data
TERRITORIAL_PROCESSING_ENABLED=false
```

`TU_USUARIO` y los nombres de las rutas siguientes se sustituyen por los reales de tu cuenta. No cambies las credenciales de base de datos existentes. El modo recomendado para este traslado es importar procesados; no requiere Rasterio/NumPy/PROJ/Shapely en cPanel.

5. Desde Terminal cPanel, usando el intérprete del entorno virtual real:

```bash
cd /home/TU_USUARIO/RUTA_BACKEND
umask 077
mkdir -p /home/TU_USUARIO/foresta-territorial-data
chmod 700 /home/TU_USUARIO/foresta-territorial-data
/home/TU_USUARIO/RUTA_VENV/bin/python manage.py showmigrations territorial
/home/TU_USUARIO/RUTA_VENV/bin/python manage.py migrate territorial --plan
/home/TU_USUARIO/RUTA_VENV/bin/python manage.py migrate territorial
/home/TU_USUARIO/RUTA_VENV/bin/python manage.py territorial_doctor
```

La nueva migración `0002_terrainactivation` crea únicamente el registro de coordinación para activaciones. No carga fixtures ni sobrescribe datasets existentes. El proceso Passenger y el cron deben ejecutarse con un usuario que pueda leer/escribir la carpeta; si el hosting usa otro usuario/grupo, ajusta el grupo con su soporte en lugar de dar permisos 777. `territorial_doctor` comprueba creación/escritura, espacio libre, ruta absoluta, perímetro y presencia de dependencias. No acredita por sí solo que cron esté ejecutándose.

6. Compila React con la URL productiva de API y el subdirectorio real. `.env.production` actualmente usa `https://api-foresta.aguasyservicioslaz.cl/api/v1` y `/`. Si publicas bajo `/foresta/`, cambia `VITE_APP_BASE_NAME` a `/foresta/` antes del build. Incluye `dist/cesium/` generado por `prebuild`. Conserva la regla SPA de Apache para rutas como `/admin/datos-territoriales`. Nunca publiques el build de pruebas que apunta a `127.0.0.1`.
7. Reinicia la aplicación desde cPanel para que Passenger lea el código y las variables nuevos. No publiques `config.settings.territorial_production_qa` como configuración activa: es exclusivamente una prueba local.

## Importación del DEM preparado

1. Inicia sesión con rol ADMINISTRADOR o SUPERADMIN y perfil administrativo permitido.
2. Entra en **Administración → Gestión de datos territoriales**, o usa el enlace desde Inteligencia Territorial. Ruta: `/admin/datos-territoriales`, precedida del subdirectorio del sitio si lo tiene.
3. Comprueba que almacenamiento figura disponible. Selecciona `foresta-dem-cpanel.zip` en **Importar terreno procesado** y pulsa el botón.
4. Se validan manifiesto, hashes, dimensiones, bbox y elevaciones. Se crea un UUID nuevo; no se conservan IDs locales que pudieran colisionar. La versión queda **Inactiva**. Repetir una importación crea otra versión; nunca sobrescribe archivos.
5. Verifica fuente Copernicus, resolución 30 m y datum EGM2008. Pulsa **Activar modelo → Confirmar activación**.
6. Abre o recarga Inteligencia Territorial. Deben verse relieve, parcelas y cotas. El endpoint `GET /api/v1/territorial/terrain/<NUEVO_UUID>/0/0/0/` autenticado debe devolver 1.089 alturas variables, no ceros.
7. Para revertir, activa la versión anterior desde la misma lista. Ningún archivo anterior se elimina. Las imágenes satelitales se conservan como datasets independientes.

El límite de aplicación es 100 MB; este paquete ocupa unos 1,69 MB. Apache, ModSecurity, proxy y cuota de disco pueden imponer límites menores. Si el navegador devuelve 413/timeout, usa la importación CLI; no basta con aumentar un límite de PHP porque la aplicación es Django/Passenger.

Alternativa CLI, después de transferir el ZIP a una carpeta privada:

```bash
cd /home/TU_USUARIO/RUTA_BACKEND
sha256sum /home/TU_USUARIO/transferencias/foresta-dem-cpanel.zip
/home/TU_USUARIO/RUTA_VENV/bin/python manage.py territorial_bundle import --file /home/TU_USUARIO/transferencias/foresta-dem-cpanel.zip
# Sustituye NUEVO_UUID por el que acaba de imprimir la importación:
/home/TU_USUARIO/RUTA_VENV/bin/python manage.py territorial_bundle activate --dataset NUEVO_UUID
```

No descomprimas el ZIP manualmente en `dist/` ni lo cargues con `loaddata`. La referencia al original GeoTIFF en los metadatos es información de procedencia; ese original no se necesita en cPanel para servir alturas.

## Nuevos GeoTIFF, OpenTopography e imágenes satelitales

La sección reutiliza la cola `AnalysisJob` y `process_territorial_jobs`. Estados: en cola, procesando, completado, fallido y cancelado; muestra progreso y errores, y consulta cada cinco segundos. Los cálculos no se ejecutan dentro de peticiones HTTP. Un trabajo pendiente necesita un worker real.

Las coordenadas nuevas se calculan desde la envolvente de las geometrías actuales de parcelas (`ParcelMapGeometry`, adaptador existente), con margen de 0,07° para DEM/cuencas y sin margen para Sentinel. No hay una entidad separada de perímetro en el modelo actual. Si faltan geometrías o están fuera del ámbito de Foresta, se informa el error y no se descarga con coordenadas inventadas. El paquete histórico usa el recorte documentado para conservar exactamente el DEM anterior; las descargas futuras usan el perímetro vivo.

Si cPanel permite GIS:

```bash
/home/TU_USUARIO/RUTA_VENV/bin/python -m pip install -r requirements-geospatial.txt
/home/TU_USUARIO/RUTA_VENV/bin/python manage.py territorial_doctor --gis
```

Comprueba memoria, tiempo máximo por proceso, espacio temporal, salida HTTPS y disponibilidad de cron con tu proveedor. Habilita `TERRITORIAL_PROCESSING_ENABLED=true` solo cuando el worker esté preparado. Configura `OPENTOPOGRAPHY_API_KEY` en el servidor y cron, nunca en variables `VITE_*`. Selecciona el producto en la administración y solicita la descarga. No se verificó una descarga real OpenTopography porque esta sesión no tiene clave; se probó el encolado, el perímetro y la ausencia de secretos en la respuesta. [Documentación OpenTopography y condiciones de API](https://www.opentopography.org/developers).

Ejemplo de cron cada cinco minutos, con bloqueo para evitar varios procesos pesados simultáneos (si `flock` está disponible):

```cron
*/5 * * * * cd /home/TU_USUARIO/RUTA_BACKEND && /usr/bin/flock -n /home/TU_USUARIO/foresta-territorial-data/worker.lock /home/TU_USUARIO/RUTA_VENV/bin/python manage.py process_territorial_jobs --max-jobs 1 >> /home/TU_USUARIO/foresta-territorial-data/worker.log 2>&1
```

El cron debe recibir las mismas variables y base de datos que Passenger. cPanel puede deshabilitar esta función según el plan. [Cron Jobs](https://docs.cpanel.net/cpanel/advanced/cron-jobs/). Para trabajos interrumpidos, diagnostica el proceso y usa `process_territorial_jobs --recover-stale --max-jobs 1`; los RUNNING con más de dos horas se marcan fallidos.

Si cPanel **no** permite GIS, deja procesamiento deshabilitado. En el computador con GIS:

```powershell
cd C:\Users\crisv\Programacion\final_adm_foresta\foresta-backend
.\.venv310\Scripts\python.exe -m pip install -r requirements-geospatial.txt
# Usa la base aislada ya preparada con las geometrías reales:
.\.venv310\Scripts\python.exe tools/territorial_qa.py import_territorial_dem --file C:\datos\nuevo-dem.tif --name "Nuevo terreno" --resolution 30 --vertical-datum "DATUM_REAL"
# O configura OPENTOPOGRAPHY_API_KEY en el entorno y ejecuta:
.\.venv310\Scripts\python.exe tools/territorial_qa.py import_territorial_dem --provider opentopography --demtype COP30
# El comando informa el UUID. Usa un nombre de ZIP nuevo:
.\.venv310\Scripts\python.exe tools/territorial_qa.py territorial_bundle export --dataset UUID_LOCAL --file C:\datos\nuevo-terreno.zip
```

También puedes usar la administración local con `TERRITORIAL_PROCESSING_ENABLED=true`, subir el GeoTIFF o pedir Sentinel y ejecutar `process_territorial_jobs` con **esa misma configuración local**. Para la base aislada: `python tools/territorial_qa.py process_territorial_jobs --max-jobs 1`. Exporta el dataset terminado desde la UI o `territorial_bundle export`. Los ZIP satelitales incluyen TRUE_COLOR, FALSE_COLOR, NDVI, NDMI y NBR; pueden importarse en cPanel sin GIS y quedan disponibles sin reemplazar imágenes anteriores. No incluyen los arrays científicos `indices.npz`; consérvalos localmente si necesitas recalcular. La descarga remota Sentinel depende de disponibilidad COG, fechas y nubes; no se afirma que se haya actualizado imagery real en esta sesión.

## Reproducir exactamente el DEM entregado

Desde `foresta-backend`, con las dependencias GIS instaladas:

```powershell
.\.venv310\Scripts\python.exe tools/territorial_qa.py setup
.\.venv310\Scripts\python.exe tools/territorial_qa.py import_territorial_dem --provider copernicus --cache-source --bbox -71.3911 -32.6308 -71.1935 -32.4374 --resolution 30
.\.venv310\Scripts\python.exe tools/territorial_qa.py territorial_bundle export --dataset UUID_INFORMADO --file artifacts/territorial/otro-paquete.zip
```

`setup` solo escribe en QA. Si la SQLite local no tiene geometrías, lee de `data.json` únicamente códigos y coordenadas de parcelas; nunca carga la exportación completa. El comando de exportación rechaza un destino ya existente. Los hashes del gzip/ZIP pueden variar entre regeneraciones por sus timestamps; el checksum raster histórico permite comparar el terreno.

## Verificación realizada y límites

- Pruebas Django territoriales: 45 pasan; importación, checksum, path traversal, NoData, roles, activación/reversión, almacenamiento sin GIS, paquete satelital, cola con perímetro, procesamiento real de un GeoTIFF de prueba y error OpenTopography sin filtración de clave. Evidencia: `artifacts/territorial/production-data-tests.txt`.
- Build Vite de producción y ESLint de la nueva página. Advertencia existente de tamaño del chunk Cesium; el build termina correctamente.
- Playwright: build bajo `/foresta/`, ajustes base de producción con DEBUG=False, carpeta persistente distinta del origen local y bloqueo de imports Rasterio/NumPy/PROJ/Shapely. Importación por UI, exportación, activación, alturas reales, carga y recarga del visor, versiones conservadas y rechazo 403 de activación para CONSULTA. Sin errores JavaScript. Evidencia en `foresta-frontend/artifacts/territorial/production-data-results.json`, `production-real-terrain.png` y `production-data-admin.png`.
- Tesela raíz: 1.089 alturas, variación de 951,13 m. Captura inspeccionada visualmente con relieve y 840 parcelas reales.
- Ubuntu 22.04/WSL: apertura del ZIP, checksums, gzip, JSON y alturas con Python estándar, sin GIS. No se ejecutó Django completo bajo Linux: el Python de ese WSL es 3.10; la versión del proyecto exige 3.12+. La prueba HTTP completa se ejecutó en Windows con configuración equivalente, SQLite aislada y GIS bloqueado, no sobre MySQL/Passenger reales.
- No se conocen las cuotas, permisos efectivos ni versiones del cPanel remoto. Deben validarse allí con `territorial_doctor` y los pasos anteriores. No se realizó despliegue.

Respaldar conjuntamente la base productiva y `TERRITORIAL_DATA_ROOT`: una sin la otra no conserva el catálogo y sus archivos. El frontend puede recompilarse sin tocar esos datos.

Para repetir Playwright, inicia el backend desde `foresta-backend` con `python tools/territorial_production_qa.py runserver 127.0.0.1:8010 --noreload`. Desde `foresta-frontend`, construye con `VITE_API_BASE_URL=http://127.0.0.1:8010/api/v1` y `VITE_APP_BASE_NAME=/foresta/`, inicia `vite preview --host 127.0.0.1 --port 4180` con el mismo basename y ejecuta `node tests/territorial/production-data.playwright.mjs`. Requiere Playwright en `artifacts/phase3/tools` y Chromium instalado bajo `artifacts/phase3/browsers`. El script importa una versión adicional en la base aislada; no toca producción. Al terminar, vuelve a ejecutar `npm run build` con las variables productivas. El `dist/` final entregado se recompiló con `.env.production`, no con localhost.
