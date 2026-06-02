#include <WiFi.h>
#include <WebServer.h>
#include <DHT.h>
#include <ArduinoJson.h>

// Wi-Fi Access Point configuration
const char* ssid = "/..";
const char* password = "1234abcd";

// Static IP configuration (fixed address)
IPAddress localIP(192,168,137,220);
IPAddress gatewayIP(192,168,137,1);
IPAddress subnetMask(255,255,255,0);
IPAddress dnsIP(192,168,137,1);

// Basic Auth credentials
const char* www_username = "admin";
const char* www_password = "admin123";

// Pin configuration
#define VALVE_PIN 27
#define BUZZER_PIN 26
#define GREEN_LED_PIN 25
#define YELLOW_LED_PIN 33
#define RED_LED_PIN 32
#define MQ6_PIN 34          // ADC1 — works with WiFi active
#define MQ3_PIN 35          // ADC1 — works with WiFi active
#define DHT_PIN 4

// DHT Sensor
#define DHTTYPE DHT11
DHT dht(DHT_PIN, DHTTYPE);

WebServer server(80);

bool valveState = false;

void handleStatus() {
  if (!server.authenticate(www_username, www_password)) {
    return server.requestAuthentication();
  }

  float temp = dht.readTemperature();
  float hum = dht.readHumidity();
  int mq6_val = analogRead(MQ6_PIN);
  int mq3_val = analogRead(MQ3_PIN);

  StaticJsonDocument<256> doc;
  doc["valve"] = valveState;
  doc["buzzer"] = digitalRead(BUZZER_PIN);
  
  JsonObject leds = doc.createNestedObject("leds");
  leds["green"] = digitalRead(GREEN_LED_PIN);
  leds["yellow"] = digitalRead(YELLOW_LED_PIN);
  leds["red"] = digitalRead(RED_LED_PIN);

  JsonObject gas = doc.createNestedObject("gas");
  gas["mq6"] = mq6_val;
  gas["mq3"] = mq3_val;

  // Handle NaN values
  if (isnan(temp)) {
    doc["temperature"] = nullptr;
  } else {
    doc["temperature"] = temp;
  }
  if (isnan(hum)) {
    doc["humidity"] = nullptr;
  } else {
    doc["humidity"] = hum;
  }

  String response;
  serializeJson(doc, response);
  server.send(200, "application/json", response);
}

void handleToggleValve() {
  if (!server.authenticate(www_username, www_password)) {
    return server.requestAuthentication();
  }

  valveState = !valveState;
  digitalWrite(VALVE_PIN, valveState ? HIGH : LOW);

  StaticJsonDocument<64> doc;
  doc["valve"] = valveState;
  
  String response;
  serializeJson(doc, response);
  server.send(200, "application/json", response);
}

void handleSetBuzzer() {
  if (!server.authenticate(www_username, www_password)) {
    return server.requestAuthentication();
  }

  if (server.hasArg("plain") == false) {
    server.send(400, "text/plain", "Body not received");
    return;
  }

  StaticJsonDocument<128> doc;
  DeserializationError error = deserializeJson(doc, server.arg("plain"));
  
  if (error) {
    server.send(400, "text/plain", "Invalid JSON");
    return;
  }

  bool on = doc["on"] | false;
  digitalWrite(BUZZER_PIN, on ? HIGH : LOW);

  StaticJsonDocument<64> resDoc;
  resDoc["buzzer"] = on;
  
  String response;
  serializeJson(resDoc, response);
  server.send(200, "application/json", response);
}

void handleSetLeds() {
  if (!server.authenticate(www_username, www_password)) {
    return server.requestAuthentication();
  }

  if (server.hasArg("plain") == false) {
    server.send(400, "text/plain", "Body not received");
    return;
  }

  StaticJsonDocument<128> doc;
  DeserializationError error = deserializeJson(doc, server.arg("plain"));
  
  if (error) {
    server.send(400, "text/plain", "Invalid JSON");
    return;
  }

  bool green = doc["green"] | false;
  bool yellow = doc["yellow"] | false;
  bool red = doc["red"] | false;

  digitalWrite(GREEN_LED_PIN, green ? HIGH : LOW);
  digitalWrite(YELLOW_LED_PIN, yellow ? HIGH : LOW);
  digitalWrite(RED_LED_PIN, red ? HIGH : LOW);

  StaticJsonDocument<128> resDoc;
  JsonObject leds = resDoc.createNestedObject("leds");
  leds["green"] = green;
  leds["yellow"] = yellow;
  leds["red"] = red;
  
  String response;
  serializeJson(resDoc, response);
  server.send(200, "application/json", response);
}

void handleReadSensors() {
  if (!server.authenticate(www_username, www_password)) {
    return server.requestAuthentication();
  }

  float temp = dht.readTemperature();
  float hum = dht.readHumidity();
  int mq6_val = analogRead(MQ6_PIN);
  int mq3_val = analogRead(MQ3_PIN);

  StaticJsonDocument<128> doc;
  if (isnan(temp)) {
    doc["temperature"] = nullptr;
  } else {
    doc["temperature"] = temp;
  }
  if (isnan(hum)) {
    doc["humidity"] = nullptr;
  } else {
    doc["humidity"] = hum;
  }
  doc["mq6"] = mq6_val;
  doc["mq3"] = mq3_val;

  String response;
  serializeJson(doc, response);
  server.send(200, "application/json", response);
}

void setup() {
  Serial.begin(115200);
// Startup indicator: flash all LEDs and buzzer for 1 second
digitalWrite(GREEN_LED_PIN, HIGH);
digitalWrite(YELLOW_LED_PIN, HIGH);
digitalWrite(RED_LED_PIN, HIGH);
digitalWrite(BUZZER_PIN, HIGH);
delay(1000);
// Turn them off to start normal operation
digitalWrite(GREEN_LED_PIN, LOW);
digitalWrite(YELLOW_LED_PIN, LOW);
digitalWrite(RED_LED_PIN, LOW);
digitalWrite(BUZZER_PIN, LOW);

  pinMode(VALVE_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(GREEN_LED_PIN, OUTPUT);
  pinMode(YELLOW_LED_PIN, OUTPUT);
  pinMode(RED_LED_PIN, OUTPUT);

  digitalWrite(VALVE_PIN, LOW);
  digitalWrite(BUZZER_PIN, LOW);
  digitalWrite(GREEN_LED_PIN, LOW);
  digitalWrite(YELLOW_LED_PIN, LOW);
  digitalWrite(RED_LED_PIN, LOW);

  analogSetPinAttenuation(MQ6_PIN, ADC_11db);
  analogSetPinAttenuation(MQ3_PIN, ADC_11db);

  dht.begin();

  // Using DHCP (dynamic IP) — check Serial Monitor for assigned IP
  
  WiFi.begin(ssid, password);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\n[WIFI] Connected to Wi-Fi");
  Serial.print("IP Address: ");
  Serial.println(WiFi.localIP());

  // Startup indicator: turn on all LEDs and buzzer for 1 second
  digitalWrite(GREEN_LED_PIN, HIGH);
  digitalWrite(YELLOW_LED_PIN, HIGH);
  digitalWrite(RED_LED_PIN, HIGH);
  digitalWrite(BUZZER_PIN, HIGH);
  delay(1000);
  // Turn them off to start normal operation
  digitalWrite(GREEN_LED_PIN, LOW);
  digitalWrite(YELLOW_LED_PIN, LOW);
  digitalWrite(RED_LED_PIN, LOW);
  digitalWrite(BUZZER_PIN, LOW);

  server.on("/status", HTTP_GET, handleStatus);
  server.on("/toggle_valve", HTTP_POST, handleToggleValve);
  server.on("/set_buzzer", HTTP_POST, handleSetBuzzer);
  server.on("/set_leds", HTTP_POST, handleSetLeds);
  server.on("/read_sensors", HTTP_GET, handleReadSensors);

  server.begin();
  Serial.println("[SERVER] HTTP server started");
}

void loop() {
  server.handleClient();
}