import os
import glob
import scipy.io
import numpy as np
import pandas as pd
import datetime
import joblib
from xgboost import XGBRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import KFold

base_dir = r"c:\Users\dhanv\Desktop\VS code\Battery-system\5. Battery Data Set"

def to_datetime(mat_time):
    try:
        t = mat_time[0]
        year, month, day, hour, minute = int(t[0]), int(t[1]), int(t[2]), int(t[3]), int(t[4])
        sec_float = t[5]
        sec = int(sec_float)
        microsec = int(min(999999, max(0, (sec_float - sec) * 1e6)))
        return datetime.datetime(year, month, day, hour, minute, sec, microsec)
    except:
        return datetime.datetime(2008, 1, 1)

def extract_charge_features_aligned(filepath):
    try:
        mat = scipy.io.loadmat(filepath)
        key = [k for k in mat.keys() if not k.startswith('__')][0]
        cycle_array = mat[key][0, 0]['cycle']
    except Exception as e:
        print(f"Error loading {filepath}: {e}")
        return pd.DataFrame()
    
    charges = []
    discharges = []
    
    for i in range(cycle_array.shape[1]):
        cycle = cycle_array[0, i]
        c_type = cycle['type'][0]
        dt = to_datetime(cycle['time'])
        
        if c_type == 'charge':
            charges.append({'dt': dt, 'cycle': cycle})
        elif c_type == 'discharge':
            data = cycle['data'][0, 0]
            if 'Capacity' in data.dtype.names and len(data['Capacity']) > 0:
                try:
                    cap = data['Capacity'][0, 0]
                    if cap > 0.2: # filter out near-zero noise
                        discharges.append({'dt': dt, 'capacity': cap})
                except:
                    pass
                
    if not charges or not discharges:
        return pd.DataFrame()
        
    # Rated capacity = maximum capacity in historical trajectory
    caps = [d['capacity'] for d in discharges]
    rated_capacity = max(caps) if caps else 2.0
    if rated_capacity <= 0.2:
        rated_capacity = 2.0
        
    # Find EOL index (first cycle where capacity < 70% of rated capacity)
    eol_threshold = 0.70 * rated_capacity
    eol_idx = -1
    for idx, d in enumerate(discharges):
        if d['capacity'] < eol_threshold:
            eol_idx = idx + 1 # 1-based index
            break
    if eol_idx == -1:
        eol_idx = np.argmin(caps) + 1
        
    features = []
    aligned_count = 0
    
    for chg in charges:
        chg_dt = chg['dt']
        cycle = chg['cycle']
        
        # Align with the first subsequent discharge within 24 hours
        subsequent = [d for d in discharges if d['dt'] > chg_dt]
        if not subsequent:
            continue
        closest_dis = min(subsequent, key=lambda d: (d['dt'] - chg_dt).total_seconds())
        time_diff = (closest_dis['dt'] - chg_dt).total_seconds()
        if time_diff > 86400: # more than 24 hours
            continue
            
        aligned_count += 1
        
        # Extract features from charge cycle
        data = cycle['data'][0, 0]
        if 'Voltage_measured' not in data.dtype.names or 'Current_measured' not in data.dtype.names:
            continue
            
        voltage = data['Voltage_measured'][0]
        current = data['Current_measured'][0]
        temp = data['Temperature_measured'][0] if 'Temperature_measured' in data.dtype.names else [25.0]
        time = data['Time'][0]
        
        if len(voltage) < 2 or len(current) < 2 or len(time) < 2:
            continue
            
        # 1. charge_duration
        charge_duration = time[-1]
        
        # 2. voltage_slope_early (first 5 mins / 300s)
        idx_300 = np.where(time >= 300)[0]
        if len(idx_300) > 0:
            idx_300 = idx_300[0]
            idx_stable = np.where((current > 0.5) & (current < 2.0))[0]
            v_start = voltage[idx_stable[0]] if len(idx_stable) > 0 else voltage[0]
            t_start = time[idx_stable[0]] if len(idx_stable) > 0 else time[0]
            slope = (voltage[idx_300] - v_start) / (time[idx_300] - t_start) if time[idx_300] > t_start else 0.0
        else:
            slope = 0.0
            
        # 3. time_to_voltage_plateau (CC to CV transition, voltage >= 4.18V)
        idx_plateau = np.where(voltage >= 4.18)[0]
        time_to_plateau = time[idx_plateau[0]] if len(idx_plateau) > 0 else charge_duration
        
        # 4. avg_charge_current (mean current in CC phase)
        if len(idx_plateau) > 0:
            cc_currents = current[:idx_plateau[0]]
            avg_cc_current = np.mean(cc_currents[cc_currents > 0.2]) if len(cc_currents[cc_currents > 0.2]) > 0 else 1.0
        else:
            avg_cc_current = np.mean(current[current > 0.2]) if len(current[current > 0.2]) > 0 else 1.0
            
        # 5. temp_rise
        temp_rise = np.max(temp) - temp[0] if len(temp) > 0 else 0.0
        
        # 6. internal_resistance_proxy
        idx_cc = np.where((current > 0.5) & (current < 2.0))[0]
        if len(idx_cc) > 0:
            idx = idx_cc[0]
            dv = voltage[idx] - voltage[0]
            di = current[idx] - current[0]
            ir_proxy = dv / di if di != 0 else 0.1
        else:
            ir_proxy = 0.1
            
        capacity = closest_dis['capacity']
        soh = capacity / rated_capacity
        rul = eol_idx - aligned_count if aligned_count <= eol_idx else 0
        
        features.append({
            'battery': key,
            'cycle': aligned_count,
            'charge_duration': charge_duration,
            'voltage_slope_early': slope,
            'time_to_voltage_plateau': time_to_plateau,
            'avg_charge_current': avg_cc_current,
            'temp_rise': temp_rise,
            'internal_resistance_proxy': ir_proxy,
            'capacity': capacity,
            'rated_capacity': rated_capacity,
            'soh': soh,
            'rul': rul
        })
        
    return pd.DataFrame(features)

def train_and_save():
    mat_files = glob.glob(os.path.join(base_dir, "**", "*.mat"), recursive=True)
    print(f"Loading files and extracting features from {len(mat_files)} batteries...")
    
    dfs = []
    for f in sorted(mat_files):
        filename = os.path.basename(f)
        df = extract_charge_features_aligned(f)
        if not df.empty:
            dfs.append(df)
            print(f"  Processed {filename}: {len(df)} aligned cycles.")

    all_df = pd.concat(dfs, ignore_index=True)
    print("\nTotal aligned dataset size:", all_df.shape)

    features_cols = ['cycle', 'charge_duration', 'voltage_slope_early', 'time_to_voltage_plateau', 'avg_charge_current', 'temp_rise', 'internal_resistance_proxy']

    X = all_df[features_cols]
    y_soh = all_df['soh']
    y_rul = all_df['rul']

    print("Training XGBoost SOH Model on complete dataset...")
    soh_model = XGBRegressor(n_estimators=100, max_depth=5, learning_rate=0.1, random_state=42)
    soh_model.fit(X, y_soh)

    print("Training XGBoost RUL Model on complete dataset...")
    rul_model = XGBRegressor(n_estimators=100, max_depth=5, learning_rate=0.1, random_state=42)
    rul_model.fit(X, y_rul)

    # Save models
    output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
    os.makedirs(output_dir, exist_ok=True)

    soh_path = os.path.join(output_dir, "soh_model.joblib")
    rul_path = os.path.join(output_dir, "rul_model.joblib")

    joblib.dump(soh_model, soh_path)
    joblib.dump(rul_model, rul_path)
    print(f"Models saved successfully to:\n  {soh_path}\n  {rul_path}")

    # 5-Fold Cross-Validation evaluation report
    kf = KFold(n_splits=5, shuffle=True, random_state=42)
    soh_maes = []
    rul_maes = []

    for fold, (train_idx, test_idx) in enumerate(kf.split(X)):
        X_tr, X_te = X.iloc[train_idx], X.iloc[test_idx]
        y_tr_soh, y_te_soh = y_soh.iloc[train_idx], y_soh.iloc[test_idx]
        y_tr_rul, y_te_rul = y_rul.iloc[train_idx], y_rul.iloc[test_idx]
        
        cv_soh = XGBRegressor(n_estimators=100, max_depth=5, learning_rate=0.1, random_state=42)
        cv_soh.fit(X_tr, y_tr_soh)
        soh_maes.append(mean_absolute_error(y_te_soh, cv_soh.predict(X_te)))
        
        cv_rul = XGBRegressor(n_estimators=100, max_depth=5, learning_rate=0.1, random_state=42)
        cv_rul.fit(X_tr, y_tr_rul)
        rul_maes.append(mean_absolute_error(y_te_rul, cv_rul.predict(X_te)))

    print(f"\nFinal Complete-Fleet 5-Fold Cross-Validation Metrics:")
    print(f"  SOH MAE: {np.mean(soh_maes)*100:.2f}% (Mean)")
    print(f"  RUL MAE: {np.mean(rul_maes):.2f} cycles (Mean)")

if __name__ == "__main__":
    train_and_save()
