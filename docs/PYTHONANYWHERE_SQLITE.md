# Backend ligero en PythonAnywhere

Para una instalación HTTP con `DB_ENGINE=sqlite`, instala `requirements-sqlite.txt`
en el entorno Python 3.10 de la aplicación. SQLite viene con Python. Ese archivo
conserva las dependencias de autenticación, importación de Excel, imágenes y PDF.
Los despliegues con MySQL instalan `requirements.txt`, que agrega su driver.
Usa `requirements-geospatial.txt` en el equipo que procesa los archivos de terreno.

## Medir el espacio en el servidor

En Bash, desde el checkout de Foresta, con el entorno web activo:

```bash
du -sh .git .venv db.sqlite3 .territorial media ~/.cache/pip 2>/dev/null
du -sh .venv/lib/python3.10/site-packages/* 2>/dev/null | sort -h | tail -20
python -m pip cache info
```

El disco de la cuenta también incluye los demás archivos del usuario y los
directorios de otros entornos. Consulta la [cuota de PythonAnywhere](https://help.pythonanywhere.com/pages/DiskQuota/)
para localizar el resto del consumo.

## Actualizar el entorno SQLite

Activa el entorno configurado en **Web → Virtualenv** y valida su versión antes
de instalar. Ejecuta estos comandos desde el directorio que contiene `manage.py`:

```bash
source .venv/bin/activate
python -c 'from config.runtime import require_python_310; require_python_310()' && \
  python -m pip install --no-cache-dir -r requirements-sqlite.txt
python -m pip check
python manage.py check
```

Si ya estaban instalados paquetes de más, `pip install` los deja en el entorno.
En un entorno dedicado solo al backend HTTP con SQLite y sin un worker geoespacial
local, puedes retirar estos paquetes y comprobar la instalación:

```bash
python -m pip uninstall phonenumbers psycopg psycopg-binary mysqlclient numpy rasterio pyproj shapely networkx
python -m pip check
python manage.py check
```

Si la aplicación procesa análisis territoriales en otro equipo, configura
`TERRITORIAL_PROCESSING_ENABLED=false` en el `.env` del servidor HTTP. El visor
puede seguir consultando meteorología y mostrando artefactos ya preparados.

La descarga de paquetes también puede quedar en la caché de pip. Si necesitas
recuperar ese espacio, `python -m pip cache purge` limpia las descargas de pip del
usuario. Después de las comprobaciones, usa **Web → Reload**.

## Desplegar solo el código

Desde el checkout en tu equipo, genera el ZIP con Python 3.10:

```powershell
.\.venv310\Scripts\python.exe tools/package_pythonanywhere.py artifacts/pythonanywhere/foresta-backend.zip
```

El ZIP incluye código, migraciones, plantillas y los datos de referencia que
forman parte de `apps`. Puedes extraerlo con `python -m zipfile -e` en un directorio
privado. El `.env`, `db.sqlite3`, medios y artefactos territoriales del servidor
se administran por separado. Al instalar en otra carpeta, usa la base y los
datos persistentes correspondientes antes de apuntar el WSGI a esa carpeta.

El ZIP sirve para instalaciones que no necesitan un checkout de Git en el
servidor. En un checkout existente, extraerlo encima solo actualiza el código.
Los dumps, recursos estáticos antiguos y backups que ya están allí se siguen
contabilizando. Conserva una copia fuera de la cuenta antes de retirar cualquier
exportación antigua que hayas verificado como redundante.
