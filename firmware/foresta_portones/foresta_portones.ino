#include <ArduinoJson.h>
#include <ESP8266WiFi.h>
#include <MQTTClient.h>
#include <WiFiClientSecureBearSSL.h>
#include <time.h>
#include "config.h"

// Foresta MQTT-only gateway. Same target IDs and pin polarity as the old gateway.
BearSSL::WiFiClientSecure network;
BearSSL::X509List* rootCa = nullptr;
MQTTClient mqtt(2048);
String commandTopic, ackTopic, heartbeatTopic;
String pendingPayload;
unsigned long lastConnectAttempt = 0, lastHeartbeat = 0, lastWifiAttempt = 0;
time_t sessionStartedAt = 0;
bool useSecondWifi = false;
const uint8_t relayPins[] = {RELAY_1_PIN, RELAY_2_PIN};
const char* relayUids[] = {RELAY_1_COMPONENT_UID, RELAY_2_COMPONENT_UID};
unsigned long lastPulse[2] = {0, 0};
bool pulsed[2] = {false, false};
String recentIds[16];
bool recentResults[16] = {false};
uint8_t recentIndex = 0;

void relayOff(uint8_t index) {
  digitalWrite(relayPins[index], RELAY_ACTIVE_LOW ? HIGH : LOW);
}

void publishHeartbeat(const char* state) {
  JsonDocument doc;
  doc["v"] = 1;
  doc["type"] = "gateway_status";
  doc["gateway_uid"] = GATEWAY_ID;
  doc["status"] = state;
  doc["firmware_version"] = "foresta-portones-2.0.0";
  doc["wifi_rssi"] = WiFi.RSSI();
  doc["uptime_ms"] = millis();
  String body;
  serializeJson(doc, body);
  mqtt.publish(heartbeatTopic, body, true, 1);
}

void sendAck(JsonDocument& command, bool success, const char* message) {
  JsonDocument ack;
  ack["v"] = 1;
  ack["type"] = "gateway_ack";
  ack["stage"] = "executed";
  ack["success"] = success;
  ack["gateway_uid"] = GATEWAY_ID;
  ack["node_uid"] = command["node_uid"];
  ack["component_uid"] = command["component_uid"];
  ack["command_pk"] = command["command_pk"];
  ack["command_id"] = command["command_id"];
  ack["correlation_id"] = command["correlation_id"];
  ack["reported_state"] = "OFF";
  ack["message"] = message;
  String body;
  serializeJson(ack, body);
  mqtt.publish(ackTopic, body, false, 1);
}

void rememberResult(const String& id, bool success) {
  recentIds[recentIndex] = id;
  recentResults[recentIndex] = success;
  recentIndex = (recentIndex + 1) % 16;
}

void processCommand(const String& body) {
  JsonDocument command;
  if (deserializeJson(command, body)) return;
  if ((command["v"] | 0) != 1 || strcmp(command["type"] | "", "gateway_command") != 0) return;
  if (strcmp(command["gateway_uid"] | "", GATEWAY_ID) != 0) return;
  String id = command["command_id"] | "";
  if (id.length() != 36 || String(command["command_pk"] | "").length() == 0) return;
  if (strcmp(command["node_uid"] | "", LOCAL_NODE_UID) != 0) {
    sendAck(command, false, "Nodo incorrecto");
    return;
  }
  int relay = -1;
  for (int i = 0; i < 2; i++) {
    if (strlen(relayUids[i]) && strcmp(command["component_uid"] | "", relayUids[i]) == 0) relay = i;
  }
  if (relay < 0 || strcmp(command["command"] | "", "PULSE_RELAY") != 0) {
    sendAck(command, false, "Solo PULSE_RELAY para un rele registrado");
    return;
  }
  for (int i = 0; i < 16; i++) {
    if (recentIds[i] == id) {
      sendAck(command, recentResults[i], "Duplicado: resultado anterior, sin repetir pulso");
      return;
    }
  }
  time_t now = time(nullptr);
  long issued = command["issued_at_epoch"] | 0L;
  long expires = command["expires_at_epoch"] | 0L;
  // Reject commands from before this connection, including retained/queued old commands
  // after reconnect or reboot. Backend and gateway must have synchronized clocks.
  if (now < 1700000000 || issued <= sessionStartedAt || issued > now + 2 ||
      expires <= now || expires <= issued || expires - issued > 20) {
    rememberResult(id, false);
    sendAck(command, false, "Comando vencido o anterior a la conexion");
    return;
  }
  int duration = command["pulse_ms"] | 0;
  if (duration < 50 || duration > 3000 ||
      (pulsed[relay] && (unsigned long)(millis() - lastPulse[relay]) < 5000)) {
    rememberResult(id, false);
    sendAck(command, false, "Duracion invalida o pausa entre pulsos");
    return;
  }
  // Remember BEFORE actuation. No MQTT calls, reconnects or other network operations
  // while the relay is ON. delay yields to the ESP8266 watchdog/WiFi scheduler.
  rememberResult(id, true);
  digitalWrite(relayPins[relay], RELAY_ACTIVE_LOW ? LOW : HIGH);
  delay(duration);
  relayOff(relay);
  lastPulse[relay] = millis();
  pulsed[relay] = true;
  sendAck(command, true, "Pulso completado; rele desactivado");
}

void onMessage(String& topic, String& payload) {
  // Never publish or execute from the MQTT callback (the library is not reentrant).
  if (topic == commandTopic && payload.length() <= 1800 && pendingPayload.length() == 0) {
    pendingPayload = payload;
  }
}

void setup() {
  for (int i = 0; i < 2; i++) {
    relayOff(i);  // Latch OFF before switching pin to OUTPUT.
    pinMode(relayPins[i], OUTPUT);
  }
  Serial.begin(115200);
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID_1, WIFI_PASSWORD_1);
  lastWifiAttempt = millis();
  configTime(0, 0, "pool.ntp.org", "time.google.com");
  commandTopic = String(MQTT_TOPIC_PREFIX) + "/" + GATEWAY_ID + "/command";
  ackTopic = String(MQTT_TOPIC_PREFIX) + "/" + GATEWAY_ID + "/command/ack";
  heartbeatTopic = String(MQTT_TOPIC_PREFIX) + "/" + GATEWAY_ID + "/heartbeat";
  rootCa = new BearSSL::X509List(MQTT_ROOT_CA);
  network.setTrustAnchors(rootCa);
  mqtt.begin(MQTT_HOST, MQTT_PORT, network);
  mqtt.setOptions(30, true, 1500);  // Clean session: no queue of past opening commands.
  mqtt.onMessage(onMessage);
  JsonDocument will;
  will["v"] = 1;
  will["type"] = "gateway_status";
  will["gateway_uid"] = GATEWAY_ID;
  will["status"] = "offline";
  String body;
  serializeJson(will, body);
  mqtt.setWill(heartbeatTopic.c_str(), body.c_str(), true, 1);
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    if ((unsigned long)(millis() - lastWifiAttempt) >= 20000) {
      lastWifiAttempt = millis();
      useSecondWifi = !useSecondWifi && strlen(WIFI_SSID_2) > 0;
      WiFi.begin(useSecondWifi ? WIFI_SSID_2 : WIFI_SSID_1, useSecondWifi ? WIFI_PASSWORD_2 : WIFI_PASSWORD_1);
    }
    delay(10);
    return;
  }
  if (!mqtt.connected()) {
    pendingPayload = "";
    if (time(nullptr) >= 1700000000 && (unsigned long)(millis() - lastConnectAttempt) >= 5000) {
      lastConnectAttempt = millis();
      if (mqtt.connect(MQTT_CLIENT_ID, MQTT_USERNAME, MQTT_PASSWORD)) {
        sessionStartedAt = time(nullptr);
        if (!mqtt.subscribe(commandTopic, 1)) {
          mqtt.disconnect();
          return;
        }
        publishHeartbeat("online");
        lastHeartbeat = millis();
        Serial.println("Foresta MQTT conectado");
      } else {
        Serial.println("MQTT: revisar conexion, certificado y credenciales");
      }
    }
    delay(10);
    return;
  }
  mqtt.loop();
  if (pendingPayload.length()) {
    String body = pendingPayload;
    pendingPayload = "";
    processCommand(body);
  }
  if ((unsigned long)(millis() - lastHeartbeat) >= 30000) {
    lastHeartbeat = millis();
    publishHeartbeat("online");
  }
  delay(1);
}
