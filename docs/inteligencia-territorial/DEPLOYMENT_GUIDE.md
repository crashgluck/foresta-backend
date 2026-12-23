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
.\.venv310\Scripts\python.exe -m pip install -r requirements-geospatial.txt
.\.venv310\Scripts\python.exe manage.py import_territorial_dem --provider copernicus
.\.venv310\Scripts\python.exe manage.py process_territorial_jobs --max-jobs 1
```

En redes que cortan rangos COG grandes:

```powershell
.\.venv310\Scripts\python.exe manage.py import_territorial_dem --provider copernicus --cache-source
```

Guarda una sola copia de la tesela pública (~23 MB para la tesela usada en validación) y reutiliza fragmentos completos. El recorte por defecto agrega 0,07° a cada lado del AOI; aumentar buffer o importar mosaico si una cuenca toca el borde. No se afirma que este buffer cierre todas las cuencas.

GeoTIFF local:

```powershell
.\.venv310\Scripts\python.exe manage.py import_territorial_dem --file C:\datos\dem.tif --name "Levantamiento real" --vertical-datum "Datum del levantamiento" --resolution 1 --bbox -71.30 -32.55 -71.29 -32.54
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
.\.venv310\Scripts\python.exe tools/territorial_qa.py setup
.\.venv310\Scripts\python.exe tools/territorial_qa.py import_territorial_dem --cache-source
.\.venv310\Scripts\python.exe tools/territorial_qa.py runserver 127.0.0.1:8010 --noreload
.\.venv310\Scripts\python.exe tools/territorial_qa.py test --noinput
.\.venv310\Scripts\python.exe tools/territorial_live.py providers
.\.venv310\Scripts\python.exe tools/territorial_live.py analysis
.\.venv310\Scripts\python.exe tools/territorial_live.py satellite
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
.\.venv310\Scripts\python.exe manage.py import_territorial_water --file C:\datos\agua-overpass.json
```

Este comando importa archivos locales y no consulta proveedores. Conserva checksum y dataset separado; la muestra QA usa cinco vías de OpenStreetMap. No migra datos de QA a producción. Los análisis anteriores a v6 no se reutilizan para la animación corregida. Mantener worker activo para procesar las solicitudes nuevas.


## Error OPEN_METEO_MODE en producción

El modo noncommercial por defecto de config.settings.local no se aplica a production. El mensaje HTTP 503 indica que el proceso HTTP no recibió un modo reconocido. Se configura en el backend, no en Vite ni en el navegador.

En la configuración de la aplicación Python de cPanel/Passenger, agrega OPEN_METEO_MODE=noncommercial si el uso del servicio corresponde a la modalidad no comercial. Para una cuenta comercial existente usa OPEN_METEO_MODE=customer y OPEN_METEO_API_KEY con su clave. La aplicación también permite selfhosted con OPEN_METEO_SELFHOSTED_URL para un servidor propio. No se contrata ni elige modalidad comercial automáticamente. Condiciones actuales: https://open-meteo.com/en/terms .

Guarda y reinicia la aplicación Python desde el hosting. No basta con recargar el frontend ni abrir otra terminal: el proceso Passenger debe cargar las variables. Alternativamente usa el archivo .env del backend con el modo correspondiente y reinicia. Si existe .env, .env.real no se carga; además las variables ya definidas por el hosting tienen prioridad (load_dotenv override=False). Evita definir valores contradictorios en varios lugares.

Diagnóstico en el entorno Python del hosting, sin imprimir claves:

```sh
python manage.py shell -c "from django.conf import settings; from apps.territorial.conf import option; print('DEBUG=',settings.DEBUG,'OPEN_METEO_MODE=',option('OPEN_METEO_MODE','disabled'))"
```

El comando comprueba el entorno de esa terminal; verifica que Passenger reciba la misma configuración. Después de reiniciar, consulta Meteorología desde la aplicación y verifica la respuesta del endpoint weather. No se requiere migración ni compilación frontend para cambiar estas variables. El ejemplo .env.example incluye los nombres con modo deshabilitado hasta configurar la modalidad elegida.


## Worker MySQL: desconexión 4031/2013 por inactividad

Los procesos CLI largos no tienen los límites de petición HTTP que renuevan conexiones. El worker ahora usa un ámbito propio de conexiones: las cierra antes/después de etapas largas y antes de persistir estado; Django abre otra al necesitarla. No se repite automáticamente el procesamiento ni una escritura fallida. El ámbito solo se activa al ejecutar process_territorial_jobs; no cierra conexiones de HTTP ni transacciones activas (atomic o autocommit=False).

Actualizar juntos worker_db.py, management/commands/process_territorial_jobs.py, extent.py, catalog.py, water.py, providers.py, satellite.py, processing.py y administration.py. Paquete local artifacts/territorial/worker-mysql-fix.zip, rutas desde la raíz del backend. Respalda esos archivos del hosting, detén los workers que vayas a sustituir y extrae el paquete conservando las rutas apps/territorial. No contiene secretos, migraciones ni base de datos. Iniciar un comando nuevo carga la corrección.

Para el trabajo de la traza, consulta su estado y fecha:

```sh
python manage.py shell -c "from apps.territorial.models import AnalysisJob; print(list(AnalysisJob.objects.filter(pk='75d4f41e-f8a6-49ad-91ac-7ca98a15a9a8').values('status','started_at','finished_at','error')))"
```

Si quedó RUNNING, el comando que lo procesaba terminó y no existe otro worker activo sobre ese trabajo, puedes usar recuperación de antiguos (más de dos horas), ahora respetando --job:

```sh
python manage.py process_territorial_jobs --recover-stale --job 75d4f41e-f8a6-49ad-91ac-7ca98a15a9a8
```

Si recupera 0 y el fallo es reciente, no lo devuelve a cola. Solo tras confirmar que el worker terminó, una recuperación manual dirigida puede marcar ese registro FAILED para permitir una solicitud nueva desde la interfaz:

```sh
python manage.py shell -c "from django.utils import timezone; from apps.territorial.models import AnalysisJob; print(AnalysisJob.objects.filter(pk='75d4f41e-f8a6-49ad-91ac-7ca98a15a9a8',status='RUNNING').update(status='FAILED',finished_at=timezone.now(),error='Worker interrumpido por timeout MySQL; volver a solicitar.'))"
```

Esto conserva parámetros e historial; no reejecuta ni borra artefactos. Solicita Procesar COG otra vez y ejecuta process_territorial_jobs --max-jobs 1 (o --job con el ID nuevo). El aviso de clave JWT corta es independiente del timeout y no se cambia automáticamente. Una caída persistente de MySQL sigue necesitando recuperación del servicio: estas fronteras de conexión evitan reutilizar sesiones inactivas, no garantizan disponibilidad de la base.


## OpenBLAS pthread_create / límite de hilos del hosting

La traza del 15/12 muestra OpenBLAS intentando 32 hilos al importar NumPy, incluso desde openpyxl durante los checks iniciales de Django. Configurar hilos antes de iniciar Python, en la terminal y en las variables de entorno de la aplicación Python/Passenger:

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 GDAL_NUM_THREADS=1 OPJ_NUM_THREADS=1 TERRITORIAL_DOWNLOAD_THREADS=1
python manage.py import_territorial_dem --provider copernicus --cache-source
```

Después de aplicar el código corregido, manage.py y passenger_wsgi.py configuran por defecto un hilo antes de importar Django; base.py cubre otras entradas. Valores ya definidos en el entorno se respetan: si el hosting fuerza 32, cambiarlos explícitamente a 1. Una variable en .env puede llegar tarde si NumPy se inicializó antes; preferir variables del proceso/hosting. El downloader usa una petición cada vez por defecto, sin crear pool cuando el valor es 1; soporta hasta cuatro por configuración explícita.

El importador directo ahora usa el mismo ámbito de renovación de conexiones que el worker y renueva antes de guardar metadatos tras el sombreado. OperationalError informa fallo de base de datos, sin atribuirlo a CRS ni revelar detalles privados. No se reintentan escrituras automáticamente. Reutiliza la tesela local de --cache-source si ya está completa.

Paquete actualizado artifacts/territorial/hosting-resource-fix.zip: incluye el parche previo de MySQL y los nuevos archivos de arranque/importación. Respalda y revisa diferencias antes de reemplazar módulos completos en la raíz del backend. El ZIP no incluye .env, credenciales ni bases; el ejemplo .env.example solo documenta las variables. Reiniciar Passenger tras configurar las variables. No lanzar importador y workers simultáneamente mientras la cuenta esté al límite. Si ni siquiera puede crear un proceso con estos límites, revisar NPROC/memoria de la cuenta desde cPanel o soporte del hosting; limitar hilos no libera procesos ya existentes.
