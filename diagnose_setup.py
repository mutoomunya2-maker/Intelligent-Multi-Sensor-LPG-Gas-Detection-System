import sys
import os

def run_diagnostics():
    print("==================================================")
    print("       RASPBERRY PI ENVIRONMENT DIAGNOSTICS       ")
    print("==================================================")
    print(f"Python Version: {sys.version}")
    print(f"Current Directory: {os.getcwd()}")
    print("--------------------------------------------------")

    # 1. Test standard library and dependencies
    libs = ['numpy', 'joblib', 'flask', 'xgboost']
    imported_libs = {}
    
    print("[1/4] Checking Core Dependencies:")
    for lib in libs:
        try:
            mod = __import__(lib)
            version = getattr(mod, '__version__', 'unknown')
            print(f"  [PASS] '{lib}' imported successfully (version: {version}).")
            imported_libs[lib] = True
        except ImportError as e:
            print(f"  [FAIL] '{lib}' failed to import: {e}")
            imported_libs[lib] = False

    print("\n[2/4] Checking Hardware Libraries:")
    
    # RPi.GPIO
    try:
        import RPi.GPIO as GPIO
        print("  [PASS] 'RPi.GPIO' library is installed.")
        try:
            GPIO.setmode(GPIO.BCM)
            GPIO.setwarnings(False)
            print("  [PASS] 'RPi.GPIO' setmode(BCM) succeeded (GPIO hardware active).")
        except Exception as e:
            print(f"  [WARN] 'RPi.GPIO' failed to initialize hardware interface: {e}")
            print("         (This is expected if running on a non-Pi device, or on a Raspberry Pi 5 without compatible drivers.)")
    except ImportError:
        print("  [INFO] 'RPi.GPIO' is not installed.")

    # Modern adafruit_dht
    try:
        import adafruit_dht
        import board
        print("  [PASS] 'adafruit_dht' and 'board' (Adafruit CircuitPython) are installed.")
    except ImportError as e:
        print(f"  [INFO] 'adafruit_dht' / 'board' are not installed or failed to load: {e}")

    # Legacy Adafruit_DHT Warning
    try:
        import Adafruit_DHT
        print("  [WARNING] Legacy 'Adafruit_DHT' is installed.")
        print("            CRITICAL WARNING: Using Adafruit_DHT on newer Raspberry Pi models")
        print("            (like Pi 4 or Pi 5) will cause an immediate Segmentation Fault (SIGSEGV)")
        print("            when reading the sensor. The legacy library has been bypassed in the server.")
    except ImportError:
        print("  [PASS] Legacy 'Adafruit_DHT' is NOT installed (this is good!).")

    # 3. Test model compatibility
    print("\n[3/4] Checking Machine Learning Models:")
    models_dir = "models"
    models_exist = {
        "leak_classifier.json": os.path.exists(os.path.join(models_dir, "leak_classifier.json")),
        "concentration_regressor.json": os.path.exists(os.path.join(models_dir, "concentration_regressor.json")),
        "anomaly_detector.joblib": os.path.exists(os.path.join(models_dir, "anomaly_detector.joblib"))
    }
    
    for model_name, exists in models_exist.items():
        status = "[FOUND]" if exists else "[MISSING]"
        print(f"  {status} models/{model_name}")

    if all(models_exist.values()):
        try:
            import joblib
            import xgboost as xgb
            
            clf = xgb.XGBClassifier()
            clf.load_model(os.path.join(models_dir, "leak_classifier.json"))
            
            reg = xgb.XGBRegressor()
            reg.load_model(os.path.join(models_dir, "concentration_regressor.json"))
            
            iforest = joblib.load(os.path.join(models_dir, "anomaly_detector.joblib"))
            
            print("  [PASS] Successfully loaded Classifier, Regressor, and Anomaly Detector models.")
        except Exception as e:
            print(f"  [FAIL] Failed to load one or more models: {e}")
    else:
        print("  [INFO] One or more model files are missing. Run 'python train_models.py' to generate them.")

    # 4. Summary & recommendations
    print("\n[4/4] Diagnostic Summary:")
    if imported_libs.get('xgboost') and imported_libs.get('flask'):
        print("  -> System is ready to run the server in MOCK mode:")
        print("     Run: python pi_server.py --mock")
    else:
        print("  -> Missing essential packages (Flask/XGBoost). Run: pip install flask xgboost joblib numpy scikit-learn")

    print("\n  -> To run in physical hardware mode on Raspberry Pi:")
    print("     Ensure MQ6, MQ3, and relays are wired up and RPi.GPIO is installed.")
    print("     If you encounter errors reading the DHT22 temperature/humidity sensor, run:")
    print("     python pi_server.py --no-dht")
    print("     This will run all other physical elements while keeping the DHT22 simulated.")
    print("==================================================")

if __name__ == '__main__':
    run_diagnostics()
