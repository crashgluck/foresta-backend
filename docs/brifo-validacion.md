# Informe de validación BRIFO

Verificación realizada el 5 de diciembre de 2026 en el workspace local. No se publicó ni modificó un servidor de producción.

| Comprobación | Resultado | Evidencia |
| --- | --- | --- |
| Regresión completa Django | 110 pruebas correctas: 32 BRIFO y 78 existentes | [Salida de pruebas](../artifacts/brifo-tests.txt) |
| Dominio BRIFO tras último ajuste de PDF | 31 pruebas correctas | [Pruebas de dominio](../artifacts/brifo-domain-tests.txt) |
| Navegador Chrome / Playwright | 16 flujos correctos | [Resultados](../../foresta-frontend/artifacts/brifo/results.json) |
| Concurrencia SQLite | 25 escrituras simultáneas con respuestas 200/201 | [Resultados de concurrencia](../../foresta-frontend/artifacts/brifo/concurrency-results.json) |
| Frontend | ESLint sin errores y compilación Vite correcta | [Compilación](../../foresta-frontend/artifacts/brifo-build.txt) |
| Migraciones / seed local | Cuatro migraciones aplicadas; 22 altas iniciales y cero al repetir | `showmigrations brifo`, `seed_brifo` y pruebas automatizadas |
| Revisión visual | Escritorio, móvil, PNG, informe y plano PDF inspeccionados | Archivos enlazados abajo |

Los flujos de navegador verifican crear sectores, arrastrar vértices, deshacer/rehacer, crear/editar puntos, recargar y recuperar datos, dibujar y habilitar caminos, crear/invertir recorridos con control geográfico, animar vehículos, informar posiciones manuales, persistir capas, registrar incidentes y flancos, bitácora y suspensión inmediata, escenarios y etapas, movilizaciones simuladas sin alterar inventario real, cinco exportaciones, pantalla móvil, páginas existentes y acceso de consulta.

Las pruebas de API cubren además solapamientos y polígonos inválidos, reservas propuestas sin sumar agua disponible, caminos vinculados y cambios externos de trazado, exclusión de parcelas y bloqueos en recorridos, MultiLineString, separación real/simulado, confirmación de orientación por jefatura, control de versiones obsoletas, privacidad de parcelas, preferencias por usuario, GeoJSON/KML/KMZ, dry-run, duplicados y transacciones SQLite.

## Capturas y archivos de prueba

- [Escritorio](../../foresta-frontend/artifacts/brifo/desktop.png)
- [Móvil](../../foresta-frontend/artifacts/brifo/mobile.png)
- [Plano PNG](../../foresta-frontend/artifacts/brifo/brifo-plano.png)
- [Plano PDF](../../foresta-frontend/artifacts/brifo/brifo-plano.pdf) y [su revisión renderizada](../../foresta-frontend/artifacts/brifo/map-pdf-review.png)
- [Informe PDF simulado](../../foresta-frontend/artifacts/brifo/brifo-report.pdf) y [su revisión renderizada](../../foresta-frontend/artifacts/brifo/report-review.png)
- [Vista de impresión](../../foresta-frontend/artifacts/brifo/print-review.png)

Estos archivos contienen exclusivamente escenarios y parcelas sintéticas de QA, identificados como simulación cuando corresponde; no constituyen un plano territorial validado de Foresta.

## Puesta en servicio

El módulo está integrado en `/brifo` y el menú habitual. La base SQLite local recibió las migraciones y el seed, con respaldo previo en `backups/brifo-before-20261205.sqlite3`. El entorno de pruebas usa otra base en `artifacts/brifo/qa.sqlite3` y no copia propietarios ni datos personales reales.

La sectorización y V1–V9 quedan sin geometrías hasta su posicionamiento y validación manual. El JSON complementario se incorporó como referencia de imagen, sin inventar coordenadas GPS. La imagen original y los puntos de control geográfico siguen pendientes. E1/E2/E3 permanecen como propuestas: 70.000 litros nominales propuestos y cero litros confirmados disponibles. El manual incluye los pasos para inspección territorial y despliegue.

La vista del JSON complementario también se verificó mediante Playwright en escritorio y móvil: [captura](../../foresta-frontend/artifacts/brifo/pixel-reference.png) y [resultado](../../foresta-frontend/artifacts/brifo/reference-results.json). El seed se repitió sin crear nuevos sectores ni elementos ni sobrescribir modificaciones.
