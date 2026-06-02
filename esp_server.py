# esp_server.py – MicroPython server for ESP32 gas‑detection

# ---------------------------------------------------------------
# Wi‑Fi Access‑Point configuration (ESP‑AP mode)
# ---------------------------------------------------------------
import network, time, ubinascii, machine

HOME_SSID = "/.."
HOME_PASSWORD = "1234abcd"

sta = network.WLAN(network.STA_IF)
sta.active(True)
sta.connect(HOME_SSID, HOME_PASSWORD)
# Wait for connection
while not sta.isconnected():
    time.sleep(0.5)
print("[WIFI] Connected to Wi‑Fi – IP:", sta.ifconfig()[0])

# ---------------------------------------------------------------
# Basic‑auth helper (username/password)
# ---------------------------------------------------------------
import base64
AUTH_USER = "admin"
AUTH_PASS = "admin123"

def check_auth(headers):
    auth = headers.get('Authorization')
    if not auth or not auth.startswith('Basic '):
        return False
    try:
        encoded = auth.split(' ')[1]
        decoded = base64.b64decode(encoded).decode('utf-8')
        user, pwd = decoded.split(':', 1)
        return user == AUTH_USER and pwd == AUTH_PASS
    except Exception:
        return False

# ---------------------------------------------------------------
# Pin configuration (same as earlier project)
# ---------------------------------------------------------------
VALVE_PIN = 27
BUZZER_PIN = 26
GREEN_LED_PIN = 25
YELLOW_LED_PIN = 33
RED_LED_PIN = 32
MQ6_PIN = 14   # ADC1_CH6
MQ3_PIN = 12   # ADC1_CH12
DHT_PIN = 4    # DHT11 data pin

# Initialise pins
valve = machine.Pin(VALVE_PIN, machine.Pin.OUT)
valve.value(0)

buzzer = machine.Pin(BUZZER_PIN, machine.Pin.OUT)
buzzer.value(0)

green_led = machine.Pin(GREEN_LED_PIN, machine.Pin.OUT)
yellow_led = machine.Pin(YELLOW_LED_PIN, machine.Pin.OUT)
red_led = machine.Pin(RED_LED_PIN, machine.Pin.OUT)
for led in (green_led, yellow_led, red_led):
    led.value(0)

adc6 = machine.ADC(machine.Pin(MQ6_PIN))
adc6.atten(machine.ADC.ATTN_11DB)
adc12 = machine.ADC(machine.Pin(MQ3_PIN))
adc12.atten(machine.ADC.ATTN_11DB)

# DHT11 sensor
import dht
sensor = dht.DHT11(machine.Pin(DHT_PIN))

def read_dht():
    try:
        sensor.measure()
        return sensor.temperature(), sensor.humidity()
    except Exception:
        return None, None

# ---------------------------------------------------------------
# MicroWebSrv2 – lightweight HTTP server for MicroPython
# ---------------------------------------------------------------
from microWebSrv2 import MicroWebSrv2, Request, Response

srv = MicroWebSrv2()

@srv.route("/status")
def _httpGetStatusGet(request: Request):
    if not check_auth(request.headers):
        return Response.HTTP_UNAUTHORIZED
    temp, hum = read_dht()
    payload = {
        "valve": bool(valve.value()),
        "buzzer": bool(buzzer.value()),
        "leds": {
            "green": bool(green_led.value()),
            "yellow": bool(yellow_led.value()),
            "red": bool(red_led.value())
        },
        "gas": {
            "mq6": adc6.read(),
            "mq3": adc12.read()
        },
        "temperature": temp,
        "humidity": hum
    }
    return payload

@srv.route("/toggle_valve", "POST")
def _httpPostToggleValve(request: Request):
    if not check_auth(request.headers):
        return Response.HTTP_UNAUTHORIZED
    valve.value(not valve.value())
    return {"valve": bool(valve.value())}

@srv.route("/set_buzzer", "POST")
def _httpPostSetBuzzer(request: Request):
    if not check_auth(request.headers):
        return Response.HTTP_UNAUTHORIZED
    data = request.dataJson
    on = data.get("on", False)
    buzzer.value(1 if on else 0)
    return {"buzzer": bool(buzzer.value())}

@srv.route("/set_leds", "POST")
def _httpPostSetLeds(request: Request):
    if not check_auth(request.headers):
        return Response.HTTP_UNAUTHORIZED
    data = request.dataJson
    green_led.value(1 if data.get("green", False) else 0)
    yellow_led.value(1 if data.get("yellow", False) else 0)
    red_led.value(1 if data.get("red", False) else 0)
    return {
        "leds": {
            "green": bool(green_led.value()),
            "yellow": bool(yellow_led.value()),
            "red": bool(red_led.value())
        }
    }

@srv.route("/read_sensors", "GET")
def _httpGetReadSensors(request: Request):
    if not check_auth(request.headers):
        return Response.HTTP_UNAUTHORIZED
    temp, hum = read_dht()
    return {
        "temperature": temp,
        "humidity": hum,
        "mq6": adc6.read(),
        "mq3": adc12.read()
    }

print("[SERVER] Starting MicroWebSrv2 on port 80 …")
srv.Start(threaded=False)

# End of esp_server.py
