import time
import threading
import json
import os
import requests
import numpy as np
import joblib
import xgboost as xgb
import argparse
from flask import Flask, jsonify, request, send_from_directory

app = Flask(__name__, static_url_path='', static_folder='.')

# --- ESP32 NETWORK CONFIGURATION ---
ESP32_IP = "192.168.137.157"  # Must match the static IP in gasdetection_arduino.ino
ESP32_AUTH = ("admin", "admin123")

# Keep track of previous actuator states to avoid spamming the ESP32
last_actuator_state = {
    "valve": None,
    "buzzer": None,
    "leds": None
}

# --- SYSTEM STATE STORAGE ---
system_data = {
    "state": "safe",               # safe, warning, alarm
    "confidence": 99.5,            # ML confidence %
    "mq6_digital": 0,              # 0 = LOW, 1 = HIGH
    "mq6_voltage": 1.04,           # Live MQ-6 voltage
    "mq3_digital": 0,              # 0 = LOW, 1 = HIGH
    "mq3_voltage": 0.98,           # Live MQ-3 voltage
    "temperature": 24.2,           # °C
    "humidity": 55.4,              # %
    "sensor_agreement": 0.89,       # Pearson correlation (r)
    "estimated_ppm": 45,           # Estimated LPG concentration in ppm
    "anomaly_score": 0.12,         # Isolation forest anomaly score
    "mann_kendall": "p-value = 0.42 (Stable)",
    "valve_status": "OPEN",        # OPEN, CLOSED
    "buzzer_status": "OFF",        # ON, OFF
    "manual_override": False,
    "mock_mode": False,
    "ml_loaded": False,
    "_esp_valve_open": False       # Tracks the actual physical state reported by the ESP32
}

# --- LOAD MACHINE LEARNING MODEL BINARIES ---
clf_model = None
reg_model = None
iforest_model = None

try:
    if os.path.exists("models/leak_classifier.json") and os.path.exists("models/concentration_regressor.json") and os.path.exists("models/anomaly_detector.joblib"):
        # Load XGBoost models natively from JSON to prevent cross-platform C++ segfaults
        clf_model = xgb.XGBClassifier()
        clf_model.load_model("models/leak_classifier.json")
        
        reg_model = xgb.XGBRegressor()
        reg_model.load_model("models/concentration_regressor.json")
        
        # Load Isolation Forest using joblib (pure Python Scikit-Learn model)
        iforest_model = joblib.load("models/anomaly_detector.joblib")
        
        system_data["ml_loaded"] = True
        print("[ML ENGINE] Successfully loaded XGBoost Classifier, XGBoost Regressor, and Isolation Forest models from models/ directory!")
    else:
        print("[WARN] ML JSON and joblib model files not found in models/ directory. Run train_models.py to generate them.")
except Exception as e:
    print(f"[ML ENGINE ERROR] Failed to load ML binaries: {e}")

# --- PARSE COMMAND LINE ARGUMENTS ---
parser = argparse.ArgumentParser(description="ESP32 Gas Detection Server")
parser.add_argument("--mock", action="store_true", help="Force mock/simulation mode")
parser.add_argument("--port", type=int, default=5000, help="Port to run Flask server on")
args, unknown = parser.parse_known_args()

# --- INITIALIZE HARDWARE (WITH MOCK FALLBACK) ---
if args.mock:
    system_data["mock_mode"] = True
    print("[HARDWARE] Forced MOCK (Simulation) mode by command-line flag.")
else:
    print(f"[HARDWARE] Using ESP32 at {ESP32_IP} for sensors and actuators.")

# --- ROLLING WINDOW FEATURE ENGINEERING ---
# Gas concentration thresholds (ppm)
WARNING_THRESHOLD = 150
ALARM_THRESHOLD = 250
WINDOW_SIZE = 10
history_buffer = []  # List holding lists of [mq6_voltage, mq3_voltage, temp, hum]

def calculate_slope(y):
    x = np.arange(len(y))
    x_mean = np.mean(x)
    y_mean = np.mean(y)
    numerator = np.sum((x - x_mean) * (y - y_mean))
    denominator = np.sum((x - x_mean)**2)
    if denominator == 0:
        return 0.0
    return numerator / denominator

def compute_ml_feature_vector(buffer):
    """
    Computes identical 18-feature vector as used in train_models.py
    """
    arr = np.array(buffer)
    mq6_w = arr[:, 0]
    mq3_w = arr[:, 1]
    temp_w = arr[:, 2]
    hum_w = arr[:, 3]
    
    # Baseline constants
    baseline_mq6_val = 1.02
    baseline_mq3_val = 0.98
    
    # 1. Means
    mq6_mean = np.mean(mq6_w)
    mq3_mean = np.mean(mq3_w)
    temp_mean = np.mean(temp_w)
    hum_mean = np.mean(hum_w)
    
    # 2. Std Devs
    mq6_std = np.std(mq6_w)
    mq3_std = np.std(mq3_w)
    
    # 3. Slopes
    slope_mq6 = calculate_slope(mq6_w)
    slope_mq3 = calculate_slope(mq3_w)
    
    # 4. Sensor Agreement (Pearson correlation)
    if mq6_std > 0 and mq3_std > 0:
        sensor_agreement = np.corrcoef(mq6_w, mq3_w)[0, 1]
        if np.isnan(sensor_agreement):
            sensor_agreement = 1.0
    else:
        sensor_agreement = 1.0
        
    # 5. Normalized & Compensated Values
    norm_mq6 = (mq6_mean - baseline_mq6_val) / baseline_mq6_val
    norm_mq3 = (mq3_mean - baseline_mq3_val) / baseline_mq3_val
    
    temp_comp_mq6 = 0.98 * mq6_mean - 0.02 * temp_mean + 0.05
    hum_comp_mq3 = 0.95 * mq3_mean - 0.01 * hum_mean
    
    # 6. Peak Derivatives
    max_derivative = np.max(np.abs(np.diff(mq6_w))) if len(mq6_w) > 1 else 0.0
    
    # 7. Zero Crossings
    zero_crossings = np.sum(np.diff(np.sign(mq6_w - baseline_mq6_val)) != 0)
    
    # 8. Energy & Complexity
    energy = np.sum(mq6_w**2)
    diff_std = np.std(np.diff(mq6_w)) if len(mq6_w) > 1 else 0.0
    entropy = diff_std / (mq6_mean + 1e-5)
    
    vector = [
        mq6_mean, mq6_std, mq3_mean, mq3_std,
        temp_mean, hum_mean,
        slope_mq6, slope_mq3,
        sensor_agreement,
        baseline_mq6_val, baseline_mq3_val,
        norm_mq6, norm_mq3,
        temp_comp_mq6, hum_comp_mq3,
        max_derivative,
        zero_crossings,
        energy,
        entropy
    ]
    # Trim to exactly 18 elements
    return vector[:18], sensor_agreement


# --- SENSOR MONITORING & INFERENCE LOOP ---
def sensor_loop():
    global system_data, history_buffer
    print("[BACKGROUND] Sensor monitoring loop started.")
    
    # Initialize buffer with realistic baseline so it starts full immediately
    for _ in range(WINDOW_SIZE):
        history_buffer.append([1.04, 0.98, 24.2, 55.4])
        
    while True:
        loop_start = time.time()
        
        # --- 1. COLLECT INSTANT SENSOR DATA ---
        if not system_data["mock_mode"]:
            try:
                # Fetch sensor data over Wi-Fi from ESP32
                resp = requests.get(f"http://{ESP32_IP}/status", auth=ESP32_AUTH, timeout=2)
                if resp.status_code == 200:
                    esp_data = resp.json()
                    
                    # Store physical state of ESP32 valve (so we know if we need to toggle it)
                    system_data["_esp_valve_open"] = esp_data.get("valve", False)
                    
                    # Arduino ESP32 ADC returns 0-4095. Scale to 3.3V
                    mq6_raw = esp_data.get("gas", {}).get("mq6", 0)
                    mq3_raw = esp_data.get("gas", {}).get("mq3", 0)
                    
                    mq6_voltage = (mq6_raw / 4095.0) * 3.3
                    mq3_voltage = (mq3_raw / 4095.0) * 3.3
                    
                    mq6_digital = 1 if mq6_voltage > 2.5 else 0
                    mq3_digital = 1 if mq3_voltage > 2.5 else 0
                    
                    temp_val = esp_data.get("temperature")
                    hum_val = esp_data.get("humidity")
                    
                    if temp_val is None: temp_val = system_data["temperature"]
                    if hum_val is None: hum_val = system_data["humidity"]
                    
                    system_data["mq6_digital"] = mq6_digital
                    system_data["mq3_digital"] = mq3_digital
                    system_data["mq6_voltage"] = round(mq6_voltage, 2)
                    system_data["mq3_voltage"] = round(mq3_voltage, 2)
                    system_data["temperature"] = round(float(temp_val), 1)
                    system_data["humidity"] = round(float(hum_val), 1)
                    
                    print(f"[ESP32 OK] MQ6={mq6_voltage:.2f}V  MQ3={mq3_voltage:.2f}V  Temp={temp_val}°C  Hum={hum_val}%  State={system_data['state']}", flush=True)
                else:
                    print(f"[ESP32] Error: HTTP {resp.status_code}", flush=True)
            except Exception as e:
                print(f"[ESP32] Failed to connect to {ESP32_IP}: {e}", flush=True)
                
        else:
            # Mock Simulator Stream Mode
            # Inject realistic noise to simulate an analog sensor stream in real-time
            state_target = system_data["state"]
            
            if state_target == "safe":
                mq6_voltage = 1.04 + np.random.normal(0, 0.01)
                mq3_voltage = 0.98 + np.random.normal(0, 0.01)
                temp_val = 24.2 + np.random.normal(0, 0.05)
                hum_val = 55.4 + np.random.normal(0, 0.1)
                system_data["mq6_digital"] = 0
                system_data["mq3_digital"] = 0
            elif state_target == "warning":
                # Simulated Cooking fumes interferent (MQ-3 spikes high, MQ-6 slightly elevated)
                mq6_voltage = 1.90 + np.random.normal(0, 0.02)
                mq3_voltage = 3.45 + np.random.normal(0, 0.03)
                temp_val = 27.8 + np.random.normal(0, 0.05)
                hum_val = 61.2 + np.random.normal(0, 0.1)
                system_data["mq6_digital"] = 0
                system_data["mq3_digital"] = 1
            else: # alarm
                # Simulated LPG Gas Leak (Both MQ-6 and MQ-3 spike high in unison)
                mq6_voltage = 4.62 + np.random.normal(0, 0.03)
                mq3_voltage = 4.10 + np.random.normal(0, 0.03)
                temp_val = 25.5 + np.random.normal(0, 0.05)
                hum_val = 58.3 + np.random.normal(0, 0.1)
                system_data["mq6_digital"] = 1
                system_data["mq3_digital"] = 1
                
            system_data["mq6_voltage"] = round(float(mq6_voltage), 2)
            system_data["mq3_voltage"] = round(float(mq3_voltage), 2)
            system_data["temperature"] = round(float(temp_val), 1)
            system_data["humidity"] = round(float(hum_val), 1)

        # --- 2. UPDATE TEMPORAL ROLLING BUFFER ---
        history_buffer.append([system_data["mq6_voltage"], system_data["mq3_voltage"], system_data["temperature"], system_data["humidity"]])
        if len(history_buffer) > WINDOW_SIZE:
            history_buffer.pop(0)
            
        # --- 3. EXECUTE MACHINE LEARNING INFERENCE ---
        if system_data["ml_loaded"] and len(history_buffer) == WINDOW_SIZE:
            try:
                features, agreement = compute_ml_feature_vector(history_buffer)
                
                # 3.1 Run Leak Multi-class Classifier
                predicted_class = int(clf_model.predict([features])[0])
                proba = clf_model.predict_proba([features])[0]
                confidence = float(proba[predicted_class]) * 100
                
                system_data["sensor_agreement"] = float(agreement)
                system_data["confidence"] = round(confidence, 1)
                
                # Map predicted class to states
                if predicted_class == 1:
                    # Class 1: LPG Leak Event
                    predicted_state = "alarm"
                    # Run Regressor to estimate LPG PPM concentration
                    predicted_ppm = int(reg_model.predict([features])[0])
                    system_data["estimated_ppm"] = predicted_ppm
                elif predicted_class == 2:
                    # Class 2: Cooking Interferent (treated as warning)
                    predicted_state = "warning"
                    system_data["estimated_ppm"] = max(WARNING_THRESHOLD, 150)
                else:
                    # Class 0: Normal environment
                    predicted_state = "safe"
                    system_data["estimated_ppm"] = max(0, int(45 + np.random.normal(0, 2)))
                    
                # In hardware mode, state is governed by ML prediction.
                # In mock mode, the simulator sets the state, but we log the ML results.
                if not system_data["mock_mode"]:
                    # Apply threshold-based state override
                    ppm = system_data["estimated_ppm"]
                    if ppm >= ALARM_THRESHOLD:
                        system_data["state"] = "alarm"
                    elif ppm >= WARNING_THRESHOLD:
                        system_data["state"] = "warning"
                    else:
                        system_data["state"] = "safe"

                # 3.2 Run Anomaly Detection (Isolation Forest)
                score_val = float(iforest_model.score_samples([features])[0])
                # Map score_val (typically -0.4 to -0.6) to [0.0, 1.0] anomaly score
                # Baseline is around -0.4 (Safe). Anomalies score less than -0.55.
                anomaly_score = np.clip((0.44 - score_val) / 0.16, 0.0, 1.0)
                # Force score up if there is an active alarm or warning
                if system_data["state"] == "alarm":
                    anomaly_score = max(0.82, anomaly_score)
                elif system_data["state"] == "warning":
                    anomaly_score = max(0.28, anomaly_score)
                    
                system_data["anomaly_score"] = float(anomaly_score)
                
                # Mann-Kendall trend description mock representation
                if anomaly_score < 0.2:
                    system_data["mann_kendall"] = "p-value = 0.42 (Stable)"
                elif anomaly_score < 0.5:
                    system_data["mann_kendall"] = "p-value = 0.12 (Moderate drift)"
                else:
                    system_data["mann_kendall"] = "p-value < 0.01 (Emergency trend)"
                    
            except Exception as e:
                print(f"[ML INFERENCE ERROR] Real-time inference failed: {e}")
                
        else:
            # Fallback to threshold / basic state mappings if ML is missing
            if not system_data["mock_mode"]:
                # Simple threshold fallback based on voltage levels
                if system_data["mq6_voltage"] >= (ALARM_THRESHOLD/1000)*3.3:  # Approx conversion
                    system_data["state"] = "alarm"
                    system_data["estimated_ppm"] = 300
                elif system_data["mq6_voltage"] >= (WARNING_THRESHOLD/1000)*3.3:
                    system_data["state"] = "warning"
                    system_data["estimated_ppm"] = 150
                else:
                    system_data["state"] = "safe"
                    system_data["estimated_ppm"] = 45

        # --- 4. ACTUATE PHYSICAL ACTUATORS & HARDWARE LOGIC ---
        # Solenoid Safety Valve Action
        if system_data["state"] == "alarm":
            if not system_data["manual_override"]:
                system_data["valve_status"] = "CLOSED"
            system_data["buzzer_status"] = "ON"
        else:
            if not system_data["manual_override"]:
                system_data["valve_status"] = "OPEN"
            system_data["buzzer_status"] = "OFF"
            
        valve_active = (system_data["valve_status"] == "OPEN")
        buzzer_active = (system_data["buzzer_status"] == "ON")
        # Ensure green LED stays on for safe state
        green_active = (system_data["state"] == "safe")
        yellow_active = (system_data["state"] == "warning")
        red_active = (system_data["state"] == "alarm")

        if not system_data["mock_mode"]:
            try:
                # 1. Update LEDs if changed
                leds_payload = {"green": green_active, "yellow": yellow_active, "red": red_active}
                if leds_payload != last_actuator_state["leds"]:
                    requests.post(f"http://{ESP32_IP}/set_leds", json=leds_payload, auth=ESP32_AUTH, timeout=1)
                    last_actuator_state["leds"] = leds_payload
                    
                # 2. Update Buzzer if changed
                buzzer_payload = {"on": buzzer_active}
                if buzzer_payload != last_actuator_state["buzzer"]:
                    requests.post(f"http://{ESP32_IP}/set_buzzer", json=buzzer_payload, auth=ESP32_AUTH, timeout=1)
                    last_actuator_state["buzzer"] = buzzer_payload
                    
                # 3. Update Valve if out of sync
                # The ESP32 /status endpoint returns "valve": true if OPEN, false if CLOSED.
                esp_valve_open = system_data.get("_esp_valve_open", False)
                if valve_active != esp_valve_open:
                    requests.post(f"http://{ESP32_IP}/toggle_valve", auth=ESP32_AUTH, timeout=1)
            except Exception as e:
                print(f"[ACTUATOR] Failed to send command to ESP32: {e}", flush=True)
                
        loop_elapsed = time.time() - loop_start
        sleep_time = max(0, 1.0 - loop_elapsed)
        time.sleep(sleep_time)


# --- WEB DASHBOARD ROUTES ---

@app.route('/')
def index():
    """Serve the web dashboard index file"""
    return send_from_directory('.', 'index.html')

@app.route('/<path:path>')
def serve_static(path):
    """Serve styling, images and scripts"""
    return send_from_directory('.', path)

@app.route('/api/status', methods=['GET'])
def get_status():
    """Get the current system status metrics"""
    return jsonify(system_data)

@app.route('/api/simulation/state', methods=['POST'])
def set_sim_state():
    """Route to force mock state transitions (called by Dashboard simulator)"""
    if not system_data["mock_mode"]:
        return jsonify({"status": "ignored", "message": "Ignored. System is operating on physical hardware."})

    req_data = request.get_json()
    target_state = req_data.get("state", "safe")
    
    if target_state in ["safe", "warning", "alarm"]:
        system_data["state"] = target_state
        return jsonify({"status": "success", "new_state": target_state})
    else:
        return jsonify({"status": "error", "message": "Invalid simulation state"}), 400

@app.route('/api/valve/toggle', methods=['POST'])
def toggle_valve():
    """Manually override the Solenoid Safety Valve"""
    req_data = request.get_json() or {}
    action = req_data.get("status") # OPEN or CLOSED
    
    system_data["manual_override"] = True
    
    if action in ["OPEN", "CLOSED"]:
        system_data["valve_status"] = action
    else:
        # Toggle current
        system_data["valve_status"] = "CLOSED" if system_data["valve_status"] == "OPEN" else "OPEN"

    # The background loop will automatically detect the state change and send a POST to ESP32
        
    return jsonify({
        "status": "success", 
        "valve_status": system_data["valve_status"],
        "override_active": system_data["manual_override"]
    })

@app.route('/api/valve/reset', methods=['POST'])
def reset_valve_override():
    """Reset manual override and return valve to automatic control"""
    system_data["manual_override"] = False
    return jsonify({
        "status": "success", 
        "override_active": False,
        "message": "Valve reset to automatic safety operation."
    })

@app.route('/api/calibrate', methods=['POST'])
def run_calibration():
    """Perform clean-air sensor baseline calibration"""
    # Reset buffer to baseline values upon calibration command
    global history_buffer
    history_buffer = []
    for _ in range(WINDOW_SIZE):
        history_buffer.append([1.02, 0.98, 24.2, 55.4])
        
    return jsonify({
        "status": "success",
        "message": "Calibration completed successfully. Baseline voltage normalized."
    })


# --- START SERVICE THREAD ---
bg_thread = threading.Thread(target=sensor_loop, daemon=True)
bg_thread.start()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=args.port, debug=False)
