import os
import scipy.io
import datetime
import pandas as pd
import numpy as np

base_dir = r"c:\Users\dhanv\Desktop\VS code\Battery-system\5. Battery Data Set\1. BatteryAgingARC-FY08Q4"
output_dir = r"c:\Users\dhanv\Desktop\VS code\Battery-system\test_datasets"
os.makedirs(output_dir, exist_ok=True)

def to_datetime(mat_time):
    t = mat_time[0]
    year, month, day, hour, minute = int(t[0]), int(t[1]), int(t[2]), int(t[3]), int(t[4])
    sec_float = t[5]
    sec = int(sec_float)
    microsec = int(min(999999, max(0, (sec_float - sec) * 1e6)))
    try:
        return datetime.datetime(year, month, day, hour, minute, sec, microsec)
    except Exception:
        return datetime.datetime(2008, 1, 1)

def generate_csv(mat_filename, output_name):
    filepath = os.path.join(base_dir, mat_filename)
    mat = scipy.io.loadmat(filepath)
    key = [k for k in mat.keys() if not k.startswith('__')][0]
    cycle_array = mat[key][0, 0]['cycle']
    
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
                cap = data['Capacity'][0, 0]
                discharges.append({'dt': dt, 'capacity': cap})
                
    rows = []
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
        voltage = data['Voltage_measured'][0]
        current = data['Current_measured'][0]
        temp = data['Temperature_measured'][0]
        time = data['Time'][0]
        
        capacity = closest_dis['capacity']
        
        # Let's sub-sample the time series to keep file size reasonable (e.g. every 5th reading)
        # B0005 has ~789 points per charge cycle. Sub-sampling keeps files fast to upload.
        for idx in range(0, len(time), 5):
            # Calculate timestamp of this reading
            reading_time = chg_dt + datetime.timedelta(seconds=float(time[idx]))
            rows.append({
                'timestamp': reading_time.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3],
                'cycle_number': aligned_count,
                'voltage': float(voltage[idx]),
                'current': float(current[idx]),
                'temperature': float(temp[idx]),
                'capacity': float(capacity)
            })
            
    df = pd.DataFrame(rows)
    csv_path = os.path.join(output_dir, output_name)
    df.to_csv(csv_path, index=False)
    print(f"Generated {csv_path} with {len(df)} rows and {aligned_count} cycles.")

if __name__ == "__main__":
    generate_csv("B0005.mat", "B0005_test.csv")
    generate_csv("B0018.mat", "B0018_test.csv")
