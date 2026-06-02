import pandas as pd
import numpy as np
import time

def generate_lpg_sensor_dataset(num_samples=50000):
    print(f"[DATASET] Simulating {num_samples} samples of gas sensor readings...")
    
    # Set seed for reproducibility
    np.random.seed(42)
    
    # 1. Base arrays
    timestamps = int(time.time() * 1000) + np.arange(num_samples) * 1000  # 1 Hz sampling (1000 ms)
    
    # Environmental fluctuations (Diurnal cycles)
    t = np.arange(num_samples) / 3600  # time in hours
    temp_base = 22.0 + 3.0 * np.sin(2 * np.pi * t / 12) + np.random.normal(0, 0.1, num_samples)
    hum_base = 55.0 - 5.0 * np.sin(2 * np.pi * t / 12) + np.random.normal(0, 0.2, num_samples)
    
    # Baseline sensor voltages
    mq6_base = 1.02 + 0.01 * np.sin(2 * np.pi * t / 24) + np.random.normal(0, 0.01, num_samples)
    mq3_base = 0.98 + 0.01 * np.sin(2 * np.pi * t / 24) + np.random.normal(0, 0.01, num_samples)
    
    # Outputs init
    mq6_raw = mq6_base.copy()
    mq3_raw = mq3_base.copy()
    temperature = temp_base.copy()
    humidity = hum_base.copy()
    label = np.zeros(num_samples, dtype=int)
    concentration_ppm = np.full(num_samples, np.nan)
    
    # 2. Simulate Events (Leaks and Interferents)
    # We will inject some distinct periods:
    # Safe periods (label=0) are default.
    # We inject 5 interferent events (label=2) and 5 genuine leak events (label=1)
    
    event_durations = [1200, 1500, 1800, 1500, 1200]  # sample length of events
    
    # Inject Interferent events (cooking fumes, alcohol sprays) -> MQ-3 spikes, MQ-6 stays quiet
    interferent_starts = [5000, 15000, 25000, 35000, 42000]
    for i, start in enumerate(interferent_starts):
        length = event_durations[i]
        end = start + length
        
        # MQ-3 spikes high (up to 3.8V) and decays slowly
        x = np.arange(length)
        spike = 2.8 * (x / (length * 0.1)) * np.exp(-x / (length * 0.3))
        # Keep positive bound
        spike = np.maximum(0, spike)
        
        mq3_raw[start:end] += spike + np.random.normal(0, 0.05, length)
        # MQ-6 shows very minor cross-talk (e.g. up to 0.4V max)
        mq6_raw[start:end] += spike * 0.1 + np.random.normal(0, 0.01, length)
        
        # Cooking increases temperature and humidity
        temperature[start:end] += 4.0 * (x / length) * (1.0 - x / length)
        humidity[start:end] += 8.0 * (x / length) * (1.0 - x / length)
        
        label[start:end] = 2
        
    # Inject Genuine LPG Leaks (label=1) -> Both MQ-6 and MQ-3 spike high in unison
    leak_starts = [10000, 20000, 30000, 39000, 46000]
    for i, start in enumerate(leak_starts):
        length = event_durations[i]
        end = start + length
        
        # Gas spreads and builds up rapidly (step / exponential saturation)
        x = np.arange(length)
        # Saturate near 4.8V for MQ-6
        mq6_leak = 3.6 * (1.0 - np.exp(-x / 150))
        # MQ-3 also rises strongly (rises to ~3.8V in unison)
        mq3_leak = 3.0 * (1.0 - np.exp(-x / 180))
        
        mq6_raw[start:end] += mq6_leak + np.random.normal(0, 0.03, length)
        mq3_raw[start:end] += mq3_leak + np.random.normal(0, 0.03, length)
        
        label[start:end] = 1
        
        # Map concentration in ppm linearly to the leak voltage (e.g. 200 - 900 ppm)
        concentration_ppm[start:end] = 180 + mq6_leak * 150 + np.random.normal(0, 5, length)
        
    # Bound raw voltages to [0.0, 5.0]
    mq6_raw = np.clip(mq6_raw, 0.0, 5.0)
    mq3_raw = np.clip(mq3_raw, 0.0, 5.0)
    
    # 3. Create DataFrame
    df = pd.DataFrame({
        "timestamp": timestamps,
        "mq6_raw": mq6_raw,
        "mq3_raw": mq3_raw,
        "temperature": temperature,
        "humidity": humidity,
        "label": label,
        "concentration_ppm": concentration_ppm
    })
    
    # Save to CSV
    output_path = "LPG_sensor_dataset.csv"
    df.to_csv(output_path, index=False)
    print(f"[DATASET] Success! Simulated dataset saved to '{output_path}'.")
    return output_path

if __name__ == "__main__":
    generate_lpg_sensor_dataset()
