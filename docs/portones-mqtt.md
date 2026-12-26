# Portones MQTT directo desde Foresta

La sección **Portones** usa el backend Django para publicar directamente al broker
MyQTTHub. No utiliza login, tokens, API HTTP ni procesos de Nodotech. Se conserva
`nodotech/v1` como prefijo de topics para mantener las ACL existentes del broker;
ese nombre no implica dependencia de la aplicación retirada.

## Puesta en marcha

1. Instalar dependencias y crear las tablas:

   ```sh
   # Rama feature/pythonanywhere-sqlite-light: Python 3.10.
   pip install -r requirements-sqlite.txt
   python manage.py migrate
   python manage.py seed_portones
   ```

   Si cPanel usa MySQL, instalar `requirements.txt` en su lugar: incluye las
   dependencias comunes (también MQTT) y agrega el driver MySQL.

   `seed_portones` es idempotente, no modifica registros existentes ni envía
   comandos. Registra los dos relés identificados en el firmware antiguo:

   | Nombre inicial | Gateway | Nodo | Componente | Pin |
   | --- | --- | --- | --- | --- |
   | Portón relé 1 | GW-DEE775ABD84B | codinterno2 | RELAY-PORTON-001 | D1 / GPIO5 |
   | Portón relé 2 | GW-DEE775ABD84B | codinterno2 | RELAY-PORTON-002 | D2 / GPIO4 |

2. Completar el `.env` privado del **backend** (ver `.env.example`):

   ```dotenv
   MQTT_HOST=node02.myqtthub.com
   MQTT_PORT=8883
   MQTT_TLS=true
   MQTT_TOPIC_PREFIX=nodotech/v1
   MQTT_CLIENT_ID=ID_DE_LA_CUENTA_BACKEND_EN_MYQTTHUB
   MQTT_USERNAME=USUARIO_BACKEND
   MQTT_PASSWORD=CLAVE_BACKEND
   MQTT_CONNECT_TIMEOUT=5
   MQTT_ACK_TIMEOUT=8
   MQTT_PULSE_COOLDOWN=5
   ```

   Las credenciales MQTT del servidor **no estaban presentes** en el `.env` local
   de Teletec revisado durante esta migración. Recuperarlas de la configuración
   productiva antigua o crear una cuenta de backend en el mismo broker. No usar
   el Client ID ni las credenciales del ESP8266 para el backend: compartir ese ID
   desconecta al equipo. Respetar el Client ID asignado por MyQTTHub a la cuenta.
   Detener cualquier backend antiguo que todavía use la misma cuenta.

   La cuenta del backend necesita publicar en
   `nodotech/v1/GW-DEE775ABD84B/command` y suscribirse/leer
   `nodotech/v1/GW-DEE775ABD84B/command/ack`.
   La cuenta del equipo necesita los permisos inversos y publicar en
   `nodotech/v1/GW-DEE775ABD84B/heartbeat`.
   Añadir destinos explícitos a las ACL para equipos adicionales.

3. Reiniciar Django/Passenger/Gunicorn con el entorno actualizado. Permitir salida
   TCP al puerto 8883 desde el hosting. El tiempo límite HTTP del servidor/proxy
   debe ser al menos 45 segundos. No hace falta un worker MQTT permanente: cada
   solicitud se suscribe al ACK, espera SUBACK, publica una sola orden y espera
   su confirmación. La conexión usa TLS verificado y las CA del sistema; para una
   CA privada, configurar `MQTT_CA_CERTS` con la ruta al PEM.

4. Publicar el frontend actualizado (`npm run build`). Entrar con administrador a
   **Portones**, renombrar los dos accesos según su ubicación y comprobar los
   identificadores. También se pueden agregar portones, cambiar la duración del
   pulso y deshabilitarlos desde esa sección. La sección conserva el acceso
   mínimo de operador; administradores pueden configurar. La API permite a
   usuarios de consulta leer catálogo e historial, sin accionar ni configurar.

5. Cargar el firmware descrito abajo. Hacer una prueba física supervisada de cada
   relé y verificar que corresponde al acceso indicado en pantalla. El ACK
   confirma el pulso eléctrico terminado, **no la posición del portón**: no hay
   sensores de apertura/cierre en esta implementación.

## Firmware ESP8266

Nuevo sketch: `firmware/foresta_portones/foresta_portones.ino`.
El repositorio antiguo permanece sin modificaciones.

- ESP8266 core 3.1.2, placa NodeMCU 1.0 (`esp8266:esp8266:nodemcuv2`).
- Bibliotecas ArduinoJson 7.4.3 y MQTT de 256dpi 2.5.3.
- Copiar `config.example.h` a `config.h` y completar WiFi, cuenta MQTT del
  **dispositivo** y certificado raíz PEM real del broker. En esta máquina ya se
  preparó un `config.h` privado reutilizando esos valores del firmware antiguo.
  `config.h` y `build/` están excluidos de Git; el binario también contiene secretos.
- Mantiene D1/D2 y `RELAY_ACTIVE_LOW=false` del archivo original. Verificar esa
  polaridad si se cambia el módulo de relés. Inicializa ambas salidas en OFF
  antes de iniciar WiFi. No utiliza las entradas de caudal D5/D6 del sketch viejo.
- Solo acepta `PULSE_RELAY`, entre 50 y 3000 ms, con pausa mínima de 5 segundos.
  Apaga el relé antes de enviar el ACK o realizar operaciones de red. No llama
  recursivamente a MQTT desde su callback ni durante el pulso.
- Requiere NTP (salida UDP 123) para verificar TLS y vigencia de las órdenes.
  Rechaza órdenes vencidas, de otros destinos o emitidas antes de la conexión
  actual. Tras reconectar, esperar al menos dos segundos antes de pulsar.
- Sesión MQTT limpia, deduplicación de las últimas 16 órdenes por UUID y
  conservación del resultado original: un duplicado no repite el pulso.
  Tras reinicio, la fecha de inicio de conexión bloquea órdenes anteriores.
- Solo se suscribe a su topic exacto `/command`. No tiene HTTP fallback,
  llamadas al servidor antiguo ni suscripciones wildcard/legacy.

Compilar con Arduino IDE o:

```sh
arduino-cli compile --fqbn esp8266:esp8266:nodemcuv2 --output-dir firmware/foresta_portones/build firmware/foresta_portones
```

El firmware antiguo puede recibir el mismo sobre de comando y producir ACK,
pero no valida la nueva caducidad y conserva lógica HTTP. Cargar el nuevo para
completar la retirada de Nodotech. No conectar simultáneamente dos placas con el
mismo Client ID del broker.

## Comportamiento y diagnóstico

- Catálogo y configuración se guardan en Foresta, no en localStorage ni Nodotech.
- Cada orden registra usuario, destino exacto, duración, UUID, fecha y resultado.
  Cambiar el destino de un portón no altera el destino auditado de órdenes previas.
- La app espera un ACK `stage=executed`, `success=true`, del gateway, nodo,
  componente y UUID correctos. Un ACK `received` o el PUBACK del broker no es éxito.
- Nunca publica con `retain=true` ni reintenta automáticamente un pulso incierto.
  La sesión del dispositivo debe ser limpia para no encolar aperturas offline.
- Sin ACK: HTTP 504 y estado `timeout`; el pulso **pudo haberse ejecutado**.
  Verificar físicamente antes de repetir. Una caída de conexión devuelve error,
  no una confirmación de apertura.
- Sin credenciales: HTTP 503 `MQTT_CONFIGURATION_ERROR`. Suscripción denegada:
  revisar ACL. ACK negativo: HTTP 409. Orden simultánea o durante la pausa:
  HTTP 409 `MQTT_BUSY`/`GATE_BUSY`.
- Se usa una reserva en la base de datos para serializar conexiones que comparten
  el Client ID del backend entre procesos WSGI. Expira si el proceso termina.
  Una orden cuyo proceso muere puede permanecer pendiente en el historial; no
  debe reenviarse automáticamente. Consultar el equipo para resolverla.
- La interfaz muestra habilitación y fecha del último pulso confirmado, no
  conectividad en tiempo real. Heartbeat se publica para diagnóstico pero no se
  consume de forma permanente.

API (también disponible bajo `/api/iot/` para compatibilidad de frontend):

```text
GET/POST /api/v1/iot/components/
GET/PATCH /api/v1/iot/components/{id}/
POST /api/v1/iot/components/{id}/pulse/  # {} usa duración del portón
GET /api/v1/iot/components/{id}/commands/  # últimas 20 órdenes
```

Las rutas antiguas `/on/` y `/off/` devuelven 405 y no accionan relés.

## Validación

```sh
python manage.py test apps.iot --settings=config.settings.test
python manage.py makemigrations --check --dry-run
```

Pruebas de permisos, configuración, catálogo sin broker, validación de destino,
duraciones, historial, bloqueo simultáneo, pausa, errores, ACK correlacionados,
rechazos, timeout y publicación única sin retain. La prueba de software no
sustituye la validación física de los dos motores.

Referencias de las bibliotecas: [Paho MQTT Python](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html)
y [MQTT Arduino](https://github.com/256dpi/arduino-mqtt).

La prueba de navegador `foresta-frontend/tests/iot/gates.playwright.mjs` usa
Playwright ya instalado en `artifacts/phase3/tools`, Edge y un preview local en
`http://127.0.0.1:4177` (sobrescribible con `GATES_QA_URL`). Intercepta todas las
peticiones API: valida edición, roles, confirmación, timeout, pausa e historial
sin conectarse a equipos reales.
