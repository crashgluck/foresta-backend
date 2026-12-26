#pragma once
#define WIFI_SSID_1 "WIFI_PRINCIPAL"
#define WIFI_PASSWORD_1 "CAMBIAR"
#define WIFI_SSID_2 ""
#define WIFI_PASSWORD_2 ""
#define MQTT_HOST "node02.myqtthub.com"
#define MQTT_PORT 8883
#define MQTT_TOPIC_PREFIX "nodotech/v1"
#define GATEWAY_ID "GW-DEE775ABD84B"
#define MQTT_CLIENT_ID "GW-DEE775ABD84B"
#define MQTT_USERNAME "USUARIO_DEL_EQUIPO"
#define MQTT_PASSWORD "CLAVE_DEL_EQUIPO"
#define LOCAL_NODE_UID "codinterno2"
#define RELAY_1_COMPONENT_UID "RELAY-PORTON-001"
#define RELAY_2_COMPONENT_UID "RELAY-PORTON-002"
#define RELAY_1_PIN D1
#define RELAY_2_PIN D2
// El firmware original de este equipo usa activo HIGH. Mantener según hardware.
#define RELAY_ACTIVE_LOW false
static const char MQTT_ROOT_CA[] PROGMEM = R"EOF(
PEGAR_CERTIFICADO_CA_PEM_DEL_BROKER
)EOF";
