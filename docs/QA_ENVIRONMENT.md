# Entorno QA aislado

El generador tools/qa_environment.py fuerza DJANGO_ENV=local, SQLite y la ruta fija artifacts/qa-isolated/synthetic-qa.sqlite3 antes de inicializar Django. Nunca abre db.sqlite3, MySQL ni una copia de los datos importados. Usa correo en memoria y credenciales IoT vacías. No incluye borrado ni opciones para cambiar el destino a otra base.

Desde foresta-backend, con el Python del venv de la raíz:

```powershell
.\.venv310\Scripts\python.exe tools/qa_environment.py seed --size 30
.\.venv310\Scripts\python.exe tools/qa_environment.py seed --size 300
.\.venv310\Scripts\python.exe tools/qa_environment.py seed --size 1500
.\.venv310\Scripts\python.exe tools/qa_environment.py serve
```

Los tamaños son etapas acumulativas: al crecer conserva los registros QA previos; ejecutar un tamaño menor no reduce una base existente. Los casos y relaciones son deterministas, con fechas relativas para vencimientos. Repetir seed restablece las tareas QA a los estados del escenario, sin duplicarlas. La base generada se excluye de Git.

En otra terminal, desde foresta-frontend:

```powershell
$env:VITE_API_BASE_URL='http://127.0.0.1:8001/api/v1'
npm run start -- --host 127.0.0.1 --port 3001 --open false
```

Esto crea una instancia adicional: la aplicación local habitual en :3000/:8000 conserva su base real importada. API QA :8001, frontend QA :3001.

Usuarios exclusivamente ficticios: qa-superadmin@example.invalid, qa-administrador@example.invalid, qa-operador@example.invalid, qa-consulta@example.invalid. Contraseña de laboratorio: QA-local-only-2026! No usar estas cuentas o contraseña fuera de esta base aislada. Los actores y roles usan los enums existentes; no se inventaron permisos.

Escenario máximo ejecutado: 1500 parcelas, 1500 personas, 1500 vínculos de propiedad, 500 residentes, 1500 vehículos, 1500 accesos, 1500 anotaciones, 1500 históricos de servicio, 120 estados de obras, 120 instalaciones y 120 tareas. Se generan movimientos financieros con el comando existente seed_dashboard_finance, solo en la base QA, y se identifican como QA; ejecución observada: 1342 movimientos. Incluye nombres extensos, textos largos, RUT/campos de contacto ausentes, estados distintos, fechas históricas y vencimientos.

El libro Excel y los JSON con datos reales no se usan en este generador. Las migraciones sí cargan los catálogos existentes necesarios para validar relaciones. Cada tarea e instalación se guarda con validaciones de modelo y campos espaciales calculados; se comprueba integridad referencial al finalizar.

No se generaron archivos de evidencia fotográfica ni documentos adjuntos; la cobertura de cargas binarias queda pendiente. No se ejecutan comandos físicos IoT.
