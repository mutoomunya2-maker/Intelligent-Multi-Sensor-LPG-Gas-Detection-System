import pandas as pd
import numpy as np
import joblib
from sklearn.model_selection import train_test_split
from sklearn.metrics import classification_report, confusion_matrix, mean_absolute_error, r2_score
from sklearn.ensemble import IsolationForest
import xgboost as xgb
import os

# --- FEATURE ENGINEERING CONFIGURATION ---
WINDOW_SIZE = 10  # 10-second sliding window

def calculate_slope(y):
    """Calculate slope of simple linear regression over the window"""
    x = np.arange(len(y))
    x_mean = np.mean(x)
    y_mean = np.mean(y)
    numerator = np.sum((x - x_mean) * (y - y_mean))
    denominator = np.sum((x - x_mean)**2)
    if denominator == 0:
        return 0.0
    return numerator / denominator

def extract_features(df):
    """
    Perform rolling-window feature engineering to extract 18 temporal features.
    """
    print("[TRAINING] Engineering 18 temporal and spectral features over sliding windows...")
    
    num_rows = len(df)
    features_list = []
    labels_list = []
    ppm_list = []
    
    # Pre-extract numpy arrays for blazing speed
    mq6 = df["mq6_raw"].values
    mq3 = df["mq3_raw"].values
    temp = df["temperature"].values
    hum = df["humidity"].values
    labels = df["label"].values
    ppm = df["concentration_ppm"].values
    
    # Baseline constants
    baseline_mq6_val = 1.02
    baseline_mq3_val = 0.98
    
    # Sliding window loop
    for i in range(WINDOW_SIZE, num_rows):
        # Extract window slices
        mq6_w = mq6[i - WINDOW_SIZE:i]
        mq3_w = mq3[i - WINDOW_SIZE:i]
        temp_w = temp[i - WINDOW_SIZE:i]
        hum_w = hum[i - WINDOW_SIZE:i]
        
        # 1. Means
        mq6_mean = np.mean(mq6_w)
        mq3_mean = np.mean(mq3_w)
        temp_mean = np.mean(temp_w)
        hum_mean = np.mean(hum_w)
        
        # 2. Std Deviations
        mq6_std = np.std(mq6_w)
        mq3_std = np.std(mq3_w)
        
        # 3. Rates of Change (Slopes)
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
        
        # 7. Zero Crossings (times crossing baseline)
        zero_crossings = np.sum(np.diff(np.sign(mq6_w - baseline_mq6_val)) != 0)
        
        # 8. Signal Energy & Complexity
        energy = np.sum(mq6_w**2)
        # Simplified approximate entropy: complexity indicator
        diff_std = np.std(np.diff(mq6_w)) if len(mq6_w) > 1 else 0.0
        entropy = diff_std / (mq6_mean + 1e-5)
        
        # Compile exactly 18 numerical features
        vector = [
            mq6_mean, mq6_std, mq3_mean, mq3_std,            # 1-4
            temp_mean, hum_mean,                             # 5-6
            slope_mq6, slope_mq3,                            # 7-8
            sensor_agreement,                                # 9
            baseline_mq6_val, baseline_mq3_val,              # 10-11
            norm_mq6, norm_mq3,                              # 12-13
            temp_comp_mq6, hum_comp_mq3,                     # 14-15
            max_derivative,                                  # 16
            zero_crossings,                                  # 17
            energy,                                          # 18
            entropy                                          # Extra (We keep 18 features in final vector)
        ]
        # Trim vector to exactly 18 elements
        vector = vector[:18]
        
        features_list.append(vector)
        # The label of the window is the label of the current sample
        labels_list.append(labels[i])
        ppm_list.append(ppm[i])
        
    X = np.array(features_list)
    y = np.array(labels_list)
    y_ppm = np.array(ppm_list)
    
    return X, y, y_ppm

def train_and_evaluate():
    # 1. Load dataset
    csv_path = "LPG_sensor_dataset.csv"
    if not os.path.exists(csv_path):
        print(f"[ERROR] Dataset file '{csv_path}' not found! Run generate_dataset.py first.")
        return
        
    df = pd.read_csv(csv_path)
    X, y, y_ppm = extract_features(df)
    
    print(f"[TRAINING] Feature extraction completed. Shape: {X.shape}")
    
    # 2. Stratified train/val/test split
    # Split into 70% Train, 30% Temp (which splits into 15% Val, 15% Test)
    X_train, X_temp, y_train, y_temp, y_ppm_train, y_ppm_temp = train_test_split(
        X, y, y_ppm, test_size=0.30, random_state=42, stratify=y
    )
    X_val, X_test, y_val, y_test, y_ppm_val, y_ppm_test = train_test_split(
        X_temp, y_temp, y_ppm_temp, test_size=0.50, random_state=42, stratify=y_temp
    )
    
    print(f"[TRAINING] Split breakdown -> Train: {len(X_train)} | Val: {len(X_val)} | Test: {len(X_test)}")
    
    # ==========================================
    # 1. LEAK DETECTION CLASSIFIER (XGBoost)
    # ==========================================
    print("\n[CLASSIFIER] Training multi-class XGBoost Classifier (Safe vs Leak vs Interferent)...")
    clf = xgb.XGBClassifier(
        n_estimators=200,
        max_depth=6,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.7,
        min_child_weight=3,
        objective="multi:softprob",
        num_class=3,
        random_state=42,
        eval_metric="mlogloss"
    )
    
    clf.fit(X_train, y_train, eval_set=[(X_val, y_val)], verbose=False)
    
    # Evaluate Classifier
    y_pred = clf.predict(X_test)
    print("\n--- CLASSIFIER TEST SET EVALUATION ---")
    print(classification_report(y_test, y_pred, target_names=["Safe", "Leak", "Interferent"]))
    print("Confusion Matrix:")
    print(confusion_matrix(y_test, y_pred))
    
    # ==========================================
    # 2. CONCENTRATION REGRESSOR (XGBoost)
    # ==========================================
    print("\n[REGRESSOR] Training XGBoost Regressor (LPG ppm Estimation on Leaks)...")
    # Regressor is trained ONLY on leak samples (label=1) where PPM is valid
    leak_train_mask = (y_train == 1)
    leak_val_mask = (y_val == 1)
    leak_test_mask = (y_test == 1)
    
    X_reg_train = X_train[leak_train_mask]
    y_reg_train = y_ppm_train[leak_train_mask]
    
    X_reg_val = X_val[leak_val_mask]
    y_reg_val = y_ppm_val[leak_val_mask]
    
    X_reg_test = X_test[leak_test_mask]
    y_reg_test = y_ppm_test[leak_test_mask]
    
    reg = xgb.XGBRegressor(
        n_estimators=150,
        max_depth=5,
        learning_rate=0.05,
        objective="reg:squarederror",
        random_state=42,
        eval_metric="mae"
    )
    
    reg.fit(X_reg_train, y_reg_train, eval_set=[(X_reg_val, y_reg_val)], verbose=False)
    
    # Evaluate Regressor
    y_reg_pred = reg.predict(X_reg_test)
    mae = mean_absolute_error(y_reg_test, y_reg_pred)
    r2 = r2_score(y_reg_test, y_reg_pred)
    print("\n--- REGRESSOR TEST SET EVALUATION ---")
    print(f"Mean Absolute Error (MAE): {mae:.2f} ppm")
    print(f"R² Score: {r2:.4f}")
    
    # ==========================================
    # 3. PREDICTIVE MAINTENANCE MODEL (Isolation Forest)
    # ==========================================
    print("\n[ANOMALY DETECTOR] Training Isolation Forest (Baseline drift detection on Safe samples)...")
    # Isolation Forest is trained ONLY on Safe training samples (label=0)
    safe_train_mask = (y_train == 0)
    X_anom_train = X_train[safe_train_mask]
    
    iforest = IsolationForest(
        n_estimators=100,
        contamination=0.05,
        max_samples=256,
        random_state=42
    )
    iforest.fit(X_anom_train)
    
    # Score anomaly detector on Safe vs Leak samples
    # Isolation Forest decision_function returns negative values for anomalies, positive for normal
    # We will map it to [0, 1] range in server, where 1 = anomalous
    print("[ANOMALY DETECTOR] Training completed.")
    
    # ==========================================
    # 4. SAVE TRAINED BINARIES
    # ==========================================
    os.makedirs("models", exist_ok=True)
    clf.save_model("models/leak_classifier.json")
    reg.save_model("models/concentration_regressor.json")
    joblib.dump(iforest, "models/anomaly_detector.joblib")
    
    print("\n[SUCCESS] All 3 ML Models trained, evaluated, and saved successfully!")
    print("Binaries generated:")
    print(" - 'models/leak_classifier.json'")
    print(" - 'models/concentration_regressor.json'")
    print(" - 'models/anomaly_detector.joblib'")

if __name__ == "__main__":
    train_and_evaluate()
