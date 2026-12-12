# Instalación y operación

No se ha desplegado a producción. Mantener frontend y backend de la rama `feature/territorial-intelligence` coordinados. Revisar además los cambios BRIFO preexistentes en ambos repositorios antes de construir un release.

## Backend HTTP

1. Mantener la base MySQL existente y su respaldo. Instalar `requirements.txt`.
2. Revisar `python manage.py migrate --plan`; la migración territorial solo crea cinco tablas.
3. Ejecutar la migración en el entorno autorizado para el release. Esta implementación no la ejecuta en la base operacional.
4. Mantener autenticación JWT, CORS, secretos y permisos existentes.
5. Crear una carpeta privada de artefactos persistente fuera del webroot y de MEDIA_ROOT. El usuario de Passenger y el worker deben poder leerla/escribirla.

```dotenv
TERRITORIAL_DATA_ROOT=/home/USUARIO/territorial-data
# Deshabilitado por defecto. Seleccionar según el uso y la licencia:
OPEN_METEO_MODE=disabled
# noncommercial: solo si corresponde según los términos del proveedor
# customer: requiere cuenta/clave comercial preexistente
OPEN_METEO_API_KEY=
# selfhosted: servidor Open-Meteo administrado por el usuario
OPEN_METEO_SELFHOSTED_URL=
OPENTOPOGRAPHY_API_KEY=
```

No usar prefijos VITE para credenciales. `OPEN_METEO_API_KEY` se envía solo al endpoint customer fijo. El endpoint propio se configura en servidor, no en parámetros del usuario. No se activa una suscripción desde el código.

## Worker / PC de procesamiento

Puede ser la máquina local o un servicio separado con acceso a la misma base y carpeta de artefactos. **Un worker que use otra base no consume automáticamente la cola del hosting**: configurar conexión y almacenamiento compartidos, o transferir los artefactos y metadatos mediante un procedimiento autorizado. No hay sincronización remota implícita.

```powershell
..\venv\Scripts\python.exe -m pip install -r requirements-geospatial.txt
..\venv\Scripts\python.exe manage.py import_territorial_dem --provider copernicus
..\venv\Scripts\python.exe manage.py process_territorial_jobs --max-jobs 1
```

En redes que cortan rangos COG grandes:

```powershell
..\venv\Scripts\python.exe manage.py import_territorial_dem --provider copernicus --cache-source
```

Guarda una sola copia de la tesela pública (~23 MB para la tesela usada en validación) y reutiliza fragmentos completos. El recorte por defecto agrega 0,07° a cada lado del AOI; aumentar buffer o importar mosaico si una cuenca toca el borde. No se afirma que este buffer cierre todas las cuencas.

GeoTIFF local:

```powershell
..\venv\Scripts\python.exe manage.py import_territorial_dem --file C:\datos\dem.tif --name "Levantamiento real" --vertical-datum "Datum del levantamiento" --resolution 1 --bbox -71.30 -32.55 -71.29 -32.54
```

El nombre de la opción de datum no hace una transformación vertical; debe describir el origen. Sin CRS o con NoData/unidades no admisibles se rechaza. Máximo dos millones de celdas de importación y un millón de análisis. La resolución de análisis no se fuerza por debajo de la resolución declarada. Comprobar precisión del levantamiento de origen antes de utilizarlo.

Para OpenTopography: configurar clave válida y `--provider opentopography --demtype COP30` (otras opciones en `--help`). Requiere revisión de términos/cuotas de esa cuenta. Esta vía no se declara validada sin credenciales.

En cPanel con recursos suficientes para el worker:

```sh
cd /home/USUARIO/foresta-backend && /RUTA/PYTHON manage.py process_territorial_jobs --max-jobs 1
```

Programar cron según capacidad. No lanzar workers ilimitados. Los trabajos se reclaman mediante compare-and-set; otro proceso no debería reclamar el mismo PENDING. Si se detuvo un proceso, inspeccionar logs y luego `process_territorial_jobs --recover-stale` para marcar fallidos RUNNING antiguos. El comando no mata procesos activos. Cancelar RUNNING impide publicar su resultado cuando finaliza; no interrumpe inmediatamente una llamada nativa.

## Frontend

```sh
npm ci
npm run build
```

`prebuild` y `prestart` copian Workers/Assets/ThirdParty/Widgets de Cesium a `public/cesium`, ignorado por Git. Vite define CESIUM_BASE_URL respetando `VITE_APP_BASE_NAME`. Publicar también `dist/cesium/`; omitirlo rompe el visor. El motor se carga de forma diferida. Activar gzip/Brotli en Apache para JS/CSS/JSON. Preservar la ruta base configurada y el fallback SPA. No servir HTML como respuesta 200 a recursos estáticos inexistentes; devolver 404.

Variables no secretas existentes:

```dotenv
VITE_API_BASE_URL=https://SU_API/api/v1
VITE_APP_BASE_NAME=/foresta/
```

## Validación aislada reproducible

```powershell
# Desde foresta-backend; nunca modifica db.sqlite3 operacional:
..\venv\Scripts\python.exe tools/territorial_qa.py setup
..\venv\Scripts\python.exe tools/territorial_qa.py import_territorial_dem --cache-source
..\venv\Scripts\python.exe tools/territorial_qa.py runserver 127.0.0.1:8010 --noreload
..\venv\Scripts\python.exe tools/territorial_qa.py test --noinput
..\venv\Scripts\python.exe tools/territorial_live.py providers
..\venv\Scripts\python.exe tools/territorial_live.py analysis
..\venv\Scripts\python.exe tools/territorial_live.py satellite
```

`setup` copia solamente códigos/geometrías de la SQLite local en modo lectura y crea usuarios de QA con contraseña aleatoria guardada en una carpeta ignorada. El modo noncommercial solo se usa para evaluación local. No constituye autorización para producción.

```powershell
# Desde foresta-frontend; construir para los puertos aislados:
$env:VITE_APP_BASE_NAME='/'
$env:VITE_API_BASE_URL='http://127.0.0.1:8010/api/v1'
npm run build
node tests/territorial/preview.mjs
# En otro terminal:
npm run test:territorial
npm run test:territorial:e2e
```

La batería reutiliza el Playwright y navegadores de `artifacts/phase3/tools` y `artifacts/phase3/browsers`, existentes en este workspace. En una máquina limpia instalar ese paquete y sus navegadores, o configurar PLAYWRIGHT_BROWSERS_PATH. Ninguna prueba necesita una cuenta productiva.

## Operación, respaldos y reversión

Respaldar base y TERRITORIAL_DATA_ROOT coordinadamente. Los checksums y fechas deben acompañar los artefactos. No exponer esa carpeta mediante alias público. Programar retención de uploads, fuentes y jobs según capacidad; la primera versión no purga automáticamente. Configurar caché compartida si hay varios procesos para evitar solicitudes simultáneas duplicadas a proveedores.

Para desactivar temporalmente, retirar el acceso de navegación/ruta y dejar las tablas/artefactos para auditoría. No borrar migraciones ni revertir tablas con datos sin un procedimiento de respaldo aprobado. El mapa Leaflet original permanece disponible.


## Importación de lagunas para hidrología v6

Antes de recalcular hidrología, importa polígonos WGS84 válidos desde un archivo Overpass JSON o GeoJSON de fuente identificada:

```powershell
..\venv\Scripts\python.exe manage.py import_territorial_water --file C:\datos\agua-overpass.json
```

Este comando importa archivos locales y no consulta proveedores. Conserva checksum y dataset separado; la muestra QA usa cinco vías de OpenStreetMap. No migra datos de QA a producción. Los análisis anteriores a v6 no se reutilizan para la animación corregida. Mantener worker activo para procesar las solicitudes nuevas.
