import os
import sys
import json
import pandas as pd
import numpy as np
from datetime import datetime
from typing import List
from fastapi import FastAPI, UploadFile, File, Depends, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

# Add current folder to sys.path to allow relative imports of sibling modules
sys.path.append(os.path.dirname(os.path.abspath(__file__)))


from database import init_db, get_db, BatteryReading

def clean_int(val):
    if isinstance(val, bytes):
        try:
            return int.from_bytes(val, byteorder='little')
        except Exception:
            return 0
    try:
        return int(val)
    except Exception:
        return 0

from models import AssistantQuery, AssistantResponse, FleetSummary, BatterySummary
from ml_utils import extract_features_from_charge_arrays, predict_soh_and_rul, load_models
from protection import calculate_adaptive_cutoff

# Load .env file manually if it exists
env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(env_path):
    with open(env_path, "r") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ[key.strip()] = val.strip()

# Initialize FastAPI App
app = FastAPI(title="AI-Based Battery Health Analytics Platform")

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # In development, allow all
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize Database on Startup
@app.on_event("startup")
def startup_event():
    init_db()

# Re-train or load models at startup
soh_model, rul_model = load_models()

from fastapi.responses import RedirectResponse

@app.get("/", include_in_schema=False)
def read_root():
    return RedirectResponse(url="/docs")

def process_and_save_battery_csv(df: pd.DataFrame, battery_id: str, db: Session):
    """
    Processes a CSV dataframe representing a battery's historical readings.
    Extracts features, runs models, and saves readings.
    """
    # Verify columns
    required_cols = {'cycle_number', 'voltage', 'current', 'temperature'}
    if not required_cols.issubset(df.columns):
        raise ValueError(f"Missing required columns in CSV: {required_cols - set(df.columns)}")

    # Check if capacity is available
    has_capacity = 'capacity' in df.columns

    # Group by cycle_number to extract features per cycle
    cycles = df['cycle_number'].unique()
    cycles = sorted(cycles)

    # To detect anomalies, we need rolling statistics of temp_rise and average cc current
    temp_rises = []
    avg_currents = []
    cycle_data_list = []

    # First pass: calculate features for all cycles
    for cycle_num in cycles:
        cycle_df = df[df['cycle_number'] == cycle_num]
        
        # We only want the charging phase (current > 0.5)
        charge_df = cycle_df[cycle_df['current'] > 0.5]
        if len(charge_df) < 5: # Not enough data for charging phase
            continue
            
        time_arr = (pd.to_datetime(charge_df['timestamp']) - pd.to_datetime(charge_df['timestamp'].iloc[0])).dt.total_seconds().values
        voltage_arr = charge_df['voltage'].values
        current_arr = charge_df['current'].values
        temp_arr = charge_df['temperature'].values
        
        features = extract_features_from_charge_arrays(
            time_arr, voltage_arr, current_arr, temp_arr, cycle_num
        )
        if features is None:
            continue
            
        temp_rises.append(features['temp_rise'])
        avg_currents.append(features['avg_charge_current'])
        
        # Capacity (ground truth SOH if available)
        capacity_val = None
        if has_capacity:
            # Take the mean capacity of the cycle (it is repeated)
            capacity_val = float(cycle_df['capacity'].mean())
            
        cycle_data_list.append({
            'cycle_number': cycle_num,
            'timestamp': str(cycle_df['timestamp'].iloc[0]),
            'features': features,
            'capacity': capacity_val
        })

    if not cycle_data_list:
        return

    # Calculate dynamic rated capacity (max historical capacity for this battery)
    all_capacities = [item['capacity'] for item in cycle_data_list if item['capacity'] is not None and item['capacity'] > 0.2]
    rated_capacity = max(all_capacities) if all_capacities else 2.0

    # Delete existing entries for this battery before uploading/seeding to avoid duplicates
    db.query(BatteryReading).filter(BatteryReading.battery_id == battery_id).delete()
    db.commit()

    total_cycles_with_cap = len([c for c in cycle_data_list if c['capacity'] is not None])

    # Calculate rolling anomaly thresholds (rolling mean + 2.5 std)
    temp_rises_arr = np.array(temp_rises)
    avg_currents_arr = np.array(avg_currents)
    temp_mean = np.mean(temp_rises_arr) if len(temp_rises_arr) > 0 else 5.0
    temp_std = np.std(temp_rises_arr) if len(temp_rises_arr) > 0 else 2.0
    curr_mean = np.mean(avg_currents_arr) if len(avg_currents_arr) > 0 else 1.5
    curr_std = np.std(avg_currents_arr) if len(avg_currents_arr) > 0 else 0.3

    # Process and save each cycle
    for i, item in enumerate(cycle_data_list):
        cycle_num = item['cycle_number']
        features = item['features']
        capacity_val = item['capacity']
        
        # 1. Prediction SOH / RUL
        if capacity_val is not None:
            soh = capacity_val / rated_capacity  # Dynamically normalized
            if soh <= 0.70:
                rul = 0
            else:
                # Use ML prediction for RUL
                _, rul = predict_soh_and_rul(features, soh_model, rul_model)
        else:
            soh, rul = predict_soh_and_rul(features, soh_model, rul_model)

        # 2. Anomaly Detection
        temp_anomaly = bool(features['temp_rise'] > (temp_mean + 2.5 * temp_std))
        curr_anomaly = bool(features['avg_charge_current'] > (curr_mean + 2.5 * curr_std) or features['avg_charge_current'] < (curr_mean - 2.5 * curr_std))
        
        anomaly_flags = {
            "temp_anomaly": temp_anomaly,
            "current_anomaly": curr_anomaly,
            "overcharging": bool(features['charge_duration'] > 12000) # over 3.3 hours
        }

        # 3. Protection Engine Decisions
        # Default usage profile can be "balanced"
        protection_result = calculate_adaptive_cutoff(soh, rul, features['temp_rise'], "balanced")

        # Create Database Row
        db_reading = BatteryReading(
            battery_id=battery_id,
            timestamp=item['timestamp'],
            cycle_number=int(cycle_num),
            raw_features=json.dumps(features),
            soh=soh,
            rul=rul,
            anomaly_flags=json.dumps(anomaly_flags),
            recommended_cutoff_percent=protection_result['cutoff_percent'],
            alert_level=protection_result['alert_level']
        )
        db.add(db_reading)
    
    db.commit()


@app.post("/batteries/upload")
async def upload_battery_files(files: List[UploadFile] = File(...), db: Session = Depends(get_db)):
    """
    Accepts multiple CSV battery logs and processes them.
    """
    processed_files = []
    errors = []

    for file in files:
        battery_name = os.path.splitext(file.filename)[0]
        try:
            df = pd.read_csv(file.file)
            process_and_save_battery_csv(df, battery_name, db)
            processed_files.append(battery_name)
        except Exception as e:
            errors.append(f"Error processing {file.filename}: {str(e)}")

    return {"message": "Files processed successfully", "processed_batteries": processed_files, "errors": errors}


@app.get("/batteries", response_model=List[str])
def list_unique_batteries(db: Session = Depends(get_db)):
    """
    Returns a list of all distinct battery IDs stored in the database.
    """
    batteries = db.query(BatteryReading.battery_id).distinct().all()
    return [b[0] for b in sorted(batteries)]


@app.post("/fleet/seed-sample")
def seed_sample_fleet(db: Session = Depends(get_db)):
    """
    Seeds the database with pre-converted NASA battery datasets.
    """
    base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    test_datasets_dir = os.path.join(base_path, "test_datasets")
    
    seeded_batteries = []
    
    if not os.path.exists(test_datasets_dir):
        raise HTTPException(status_code=404, detail="Test datasets folder not found. Please run generate_test_csv.py first.")

    for f in ["B0005_test.csv", "B0018_test.csv"]:
        path = os.path.join(test_datasets_dir, f)
        if os.path.exists(path):
            battery_name = os.path.splitext(f)[0].replace("_test", "")
            try:
                df = pd.read_csv(path)
                process_and_save_battery_csv(df, battery_name, db)
                seeded_batteries.append(battery_name)
            except Exception as e:
                print(f"Error seeding {f}: {e}")
                
    if not seeded_batteries:
        raise HTTPException(status_code=500, detail="Could not seed any batteries.")
        
    return {"message": "Fleet seeded successfully", "seeded_batteries": seeded_batteries}


@app.get("/fleet/summary", response_model=FleetSummary)
def get_fleet_summary(db: Session = Depends(get_db)):
    """
    Returns fleet aggregated summary metrics.
    """
    # Find unique batteries in DB
    batteries = db.query(BatteryReading.battery_id).distinct().all()
    batteries = [b[0] for b in batteries]

    if not batteries:
        return FleetSummary(
            total_batteries=0,
            good_count=0,
            warning_count=0,
            critical_count=0,
            avg_soh=0,
            avg_rul=0,
            active_alerts=[]
        )

    good_cnt = 0
    warn_cnt = 0
    crit_cnt = 0
    soh_sum = 0
    rul_sum = 0
    active_alerts = []

    for bat_id in batteries:
        # Get the latest reading for this battery
        latest = db.query(BatteryReading).filter(BatteryReading.battery_id == bat_id).order_by(BatteryReading.cycle_number.desc()).first()
        if not latest:
            continue

        soh_sum += latest.soh
        rul_sum += latest.rul

        if latest.alert_level == "good":
            good_cnt += 1
        elif latest.alert_level == "warning":
            warn_cnt += 1
            active_alerts.append({
                "battery_id": bat_id,
                "type": "Health Warning",
                "message": f"Battery {bat_id} SOH has fallen to {latest.soh * 100:.1f}%. RUL predicted: {latest.rul} cycles."
            })
        else: # critical
            crit_cnt += 1
            active_alerts.append({
                "battery_id": bat_id,
                "type": "Critical Failure Risk",
                "message": f"Battery {bat_id} is in critical condition (SOH: {latest.soh * 100:.1f}%, RUL: {latest.rul} cycles). Immediate replacement suggested."
            })

        # Check anomalies in the latest cycle
        flags = json.loads(latest.anomaly_flags)
        if flags.get("temp_anomaly"):
            active_alerts.append({
                "battery_id": bat_id,
                "type": "Thermal Anomaly",
                "message": f"Battery {bat_id} experienced abnormal temperature rise in recent cycle."
            })

    total = len(batteries)
    return FleetSummary(
        total_batteries=total,
        good_count=good_cnt,
        warning_count=warn_cnt,
        critical_count=crit_cnt,
        avg_soh=float(soh_sum / total),
        avg_rul=float(rul_sum / total),
        active_alerts=active_alerts
    )


@app.get("/battery/{battery_id}")
def get_battery_detail(battery_id: str, db: Session = Depends(get_db)):
    """
    Returns full history and features for a single battery.
    """
    readings = db.query(BatteryReading).filter(BatteryReading.battery_id == battery_id).order_by(BatteryReading.cycle_number.asc()).all()
    if not readings:
        raise HTTPException(status_code=404, detail=f"Battery {battery_id} not found.")

    history = []
    anomalous_count = 0
    latest_temp = 25.0

    for r in readings:
        features = json.loads(r.raw_features)
        flags = json.loads(r.anomaly_flags)
        
        if flags.get("temp_anomaly") or flags.get("current_anomaly") or flags.get("overcharging"):
            anomalous_count += 1
            
        latest_temp = features.get("temp_rise", 25.0) + 24.0 # temp rise + ambient (24C)

        history.append({
            "cycle_number": clean_int(r.cycle_number),
            "timestamp": r.timestamp,
            "soh": r.soh,
            "rul": r.rul,
            "cutoff": r.recommended_cutoff_percent,
            "alert_level": r.alert_level,
            "charge_duration": features.get("charge_duration"),
            "temp_rise": features.get("temp_rise"),
            "avg_charge_current": features.get("avg_charge_current"),
            "internal_resistance": features.get("internal_resistance_proxy"),
            "anomaly_flags": flags
        })

    latest = readings[-1]
    
    # Calculate charging efficiency proxy
    # In CC/CV charge: Energy input = V_avg * I_avg * time
    # Let's say nominal energy of full charge is ~8.4 Wh. We estimate charging efficiency.
    # For simplicity, we model charging efficiency based on internal resistance and temp rise:
    # High resistance -> higher heat dissipation -> lower efficiency.
    latest_features = json.loads(latest.raw_features)
    ir = latest_features.get("internal_resistance_proxy", 0.08)
    efficiency = max(0.70, min(0.98, 0.96 - 1.5 * (ir - 0.07)))

    return {
        "battery_id": battery_id,
        "current_soh": latest.soh,
        "current_rul": latest.rul,
        "alert_level": latest.alert_level,
        "recommended_cutoff": latest.recommended_cutoff_percent,
        "latest_temp": latest_temp,
        "anomalous_cycles": anomalous_count,
        "charging_efficiency": float(efficiency),
        "history": history
    }


@app.post("/assistant/query", response_model=AssistantResponse)
def query_assistant(payload: AssistantQuery, db: Session = Depends(get_db)):
    """
    Conversational Voice/Chat assistant with Gemini AI + database context.
    Falls back to regex NLP if Gemini API key is missing or call fails.
    """
    query = payload.query.lower().strip()
    
    # Handle database wipe command
    if "wipe all batteries" in query or "clear database" in query:
        db.query(BatteryReading).delete()
        db.commit()
        res = "Database has been successfully cleared. All battery logs have been wiped."
        return AssistantResponse(
            query=payload.query,
            response=res,
            spoken_response="Database has been cleared. All battery logs have been wiped.",
            data={}
        )

    # Build database context for AI
    batteries = db.query(BatteryReading.battery_id).distinct().all()
    batteries = [b[0] for b in batteries]
    
    if not batteries:
        res = "There are currently no batteries in the database. Please upload CSV battery logs to get started."
        return AssistantResponse(
            query=payload.query,
            response=res,
            spoken_response=res,
            data={}
        )
    
    # Gather comprehensive database context
    latest_readings = {}
    battery_contexts = []
    for bat_id in batteries:
        latest = db.query(BatteryReading).filter(
            BatteryReading.battery_id == bat_id
        ).order_by(BatteryReading.cycle_number.desc()).first()
        
        if latest:
            latest_readings[bat_id] = latest
            features = json.loads(latest.raw_features)
            flags = json.loads(latest.anomaly_flags)
            
            # Count total cycles for this battery
            total_cycles = db.query(BatteryReading).filter(
                BatteryReading.battery_id == bat_id
            ).count()
            
            battery_contexts.append(
                f"- Battery {bat_id}: SOH={latest.soh*100:.1f}%, "
                f"RUL={latest.rul} cycles remaining, "
                f"Alert={latest.alert_level}, "
                f"Total Cycles Logged={total_cycles}, "
                f"Last Cycle #{clean_int(latest.cycle_number)}, "
                f"Recommended Charging Cutoff={latest.recommended_cutoff_percent:.0f}%, "
                f"Charge Duration={features.get('charge_duration', 0):.0f}s, "
                f"Temp Rise={features.get('temp_rise', 0):.2f}°C, "
                f"Internal Resistance Proxy={features.get('internal_resistance_proxy', 0):.4f}Ω, "
                f"Avg Charge Current={features.get('avg_charge_current', 0):.3f}A, "
                f"Anomalies: temp={flags.get('temp_anomaly', False)}, "
                f"current={flags.get('current_anomaly', False)}, "
                f"overcharging={flags.get('overcharging', False)}"
            )
    
    # Calculate fleet summary
    avg_soh = np.mean([r.soh for r in latest_readings.values()]) * 100
    avg_rul = np.mean([r.rul for r in latest_readings.values()])
    critical_bats = [bid for bid, r in latest_readings.items() if r.alert_level == "critical"]
    warning_bats = [bid for bid, r in latest_readings.items() if r.alert_level == "warning"]
    good_bats = [bid for bid, r in latest_readings.items() if r.alert_level == "good"]

    db_context = (
        f"=== CELLGUARD BATTERY FLEET DATABASE ===\n"
        f"Total Batteries: {len(batteries)}\n"
        f"Fleet Average SOH: {avg_soh:.1f}%\n"
        f"Fleet Average RUL: {avg_rul:.1f} cycles\n"
        f"Good: {len(good_bats)}, Warning: {len(warning_bats)}, Critical: {len(critical_bats)}\n"
        f"\n--- Individual Battery Status ---\n"
        + "\n".join(battery_contexts)
    )

    # Try Gemini API first
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        try:
            response_text, spoken_text = _query_gemini(payload.query, db_context, gemini_key)
            return AssistantResponse(
                query=payload.query,
                response=response_text,
                spoken_response=spoken_text,
                data={"source": "gemini"}
            )
        except Exception as e:
            print(f"[WARN] Gemini API call failed: {e}. Falling back to regex NLP.")

    # Fallback: Regex-based NLP router
    return _regex_fallback(payload.query, query, batteries, latest_readings, avg_soh, avg_rul, critical_bats, warning_bats)


def _query_gemini(user_query: str, db_context: str, api_key: str):
    """
    Sends the user query + full database context to Google Gemini API.
    Returns (response_text, spoken_text).
    """
    import urllib.request
    import urllib.error

    system_prompt = (
        "You are CellGuard, an expert battery health analytics voice assistant. "
        "You have access to a real-time battery fleet database (provided below). "
        "Answer the user's question accurately using ONLY the data provided. "
        "Be concise, specific, and data-driven. Include actual numbers. "
        "If asked about optimal cutoff, refer to the Recommended Charging Cutoff value. "
        "If asked about battery health, cite the SOH percentage and alert level. "
        "If asked about remaining life, cite the RUL in cycles. "
        "If asked about anomalies, check the anomaly flags. "
        "If asked which battery is worst, compare all SOH values and identify the lowest one. "
        "If asked about replacement, identify batteries in critical alert level. "
        "Format your response in plain text suitable for text-to-speech. "
        "Keep responses under 150 words. Do NOT use markdown formatting."
    )

    full_prompt = f"{system_prompt}\n\n{db_context}\n\n--- USER QUESTION ---\n{user_query}"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"

    request_body = json.dumps({
        "contents": [{
            "parts": [{"text": full_prompt}]
        }],
        "generationConfig": {
            "temperature": 0.3,
            "maxOutputTokens": 300
        }
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=request_body,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8")
        raise ValueError(f"Gemini HTTP {e.code}: {error_body[:300]}")

    # Extract text from Gemini response
    candidates = result.get("candidates", [])
    if candidates:
        parts = candidates[0].get("content", {}).get("parts", [])
        if parts:
            text = parts[0].get("text", "").strip()
            # Clean up any markdown that Gemini might inject
            spoken = text.replace("**", "").replace("*", "").replace("#", "").replace("`", "")
            return text, spoken

    raise ValueError("Empty Gemini response")


def _regex_fallback(original_query, query, batteries, latest_readings, avg_soh, avg_rul, critical_bats, warning_bats):
    """
    Regex-based NLP fallback when Gemini is unavailable.
    Each branch targets a specific type of question clearly and without overlap.
    """
    response_text = ""
    spoken_text = ""
    data_dict = {}

    # ── Q1: FLEET STATUS (overall summary) ────────────────────────────────────
    if any(kw in query for kw in ["fleet status", "fleet overview", "overall status", "how is the fleet", "status of the fleet", "what is the fleet"]):
        good_count = len([b for b, r in latest_readings.items() if r.alert_level == "good"])
        warn_count = len(warning_bats)
        crit_count = len(critical_bats)
        response_text = (
            f"Fleet status: {len(batteries)} batteries managed. "
            f"Average SOH: {avg_soh:.1f}%, Average RUL: {avg_rul:.0f} cycles. "
            f"Health breakdown — Good: {good_count}, Warning: {warn_count}, Critical: {crit_count}. "
            f"Critical batteries: {', '.join(critical_bats) if critical_bats else 'None'}."
        )
        spoken_text = (
            f"The fleet has {len(batteries)} batteries with an average state of health of {avg_soh:.1f} percent. "
            f"There are {crit_count} critical and {warn_count} warning batteries."
        )
        data_dict = {"total": len(batteries), "avg_soh": avg_soh, "critical": crit_count, "warning": warn_count}

    # ── Q2: WORST CONDITION battery ───────────────────────────────────────────
    elif any(kw in query for kw in ["worst condition", "worst battery", "most degraded", "worst health", "lowest soh", "which battery is in worst", "in worst"]):
        if latest_readings:
            worst_id = min(latest_readings.items(), key=lambda x: x[1].soh)[0]
            worst = latest_readings[worst_id]
            response_text = (
                f"Battery {worst_id} is in the worst condition with a State of Health of {worst.soh * 100:.1f}%. "
                f"It is currently in {worst.alert_level.upper()} status with an estimated {worst.rul} cycles remaining. "
                f"Recommended charging cutoff: {worst.recommended_cutoff_percent:.0f}%."
            )
            spoken_text = (
                f"Battery {worst_id} is in the worst condition at {worst.soh * 100:.1f} percent state of health "
                f"with {worst.rul} cycles remaining."
            )
            data_dict = {"battery_id": worst_id, "soh": worst.soh, "rul": worst.rul}
        else:
            response_text = "No battery data available to compare."
            spoken_text = response_text

    # ── Q3: AVERAGE SOH ───────────────────────────────────────────────────────
    elif any(kw in query for kw in ["average soh", "average state of health", "mean soh", "fleet health", "avg soh", "what is the average soh"]):
        if latest_readings:
            best_id = max(latest_readings.items(), key=lambda x: x[1].soh)[0]
            worst_id = min(latest_readings.items(), key=lambda x: x[1].soh)[0]
            response_text = (
                f"The average State of Health across the fleet is {avg_soh:.1f}%. "
                f"Best performing: Battery {best_id} ({latest_readings[best_id].soh * 100:.1f}%). "
                f"Most degraded: Battery {worst_id} ({latest_readings[worst_id].soh * 100:.1f}%)."
            )
            spoken_text = f"The average state of health across the fleet is {avg_soh:.1f} percent."
        else:
            response_text = f"The fleet average State of Health is {avg_soh:.1f}%."
            spoken_text = response_text
        data_dict = {"avg_soh": avg_soh}

    # ── Q4: AVERAGE RUL ───────────────────────────────────────────────────────
    elif any(kw in query for kw in ["average rul", "average remaining useful life", "mean rul", "cycles remaining"]):
        response_text = f"The average Remaining Useful Life (RUL) across the fleet is {avg_rul:.1f} cycles."
        spoken_text = f"The average remaining useful life is {avg_rul:.1f} cycles."
        data_dict = {"avg_rul": avg_rul}

    # ── Q5: REPLACEMENT / CRITICAL ────────────────────────────────────────────
    elif any(kw in query for kw in ["need replacement", "replacement", "replace", "critical", "bad condition", "fail", "immediate"]):
        if critical_bats:
            details = []
            for bid in critical_bats:
                r = latest_readings[bid]
                details.append(f"{bid} (SOH: {r.soh*100:.1f}%, RUL: {r.rul} cycles)")
            response_text = (
                f"There are {len(critical_bats)} battery/batteries requiring immediate replacement: "
                + ", ".join(details) + ". "
                f"Additionally, {len(warning_bats)} battery/batteries are in warning status: "
                + (", ".join(warning_bats) if warning_bats else "None") + "."
            )
            spoken_text = (
                f"There are {len(critical_bats)} batteries in critical condition needing replacement: "
                + ", ".join(critical_bats) + "."
            )
        else:
            response_text = (
                f"No batteries are currently in critical condition requiring replacement. "
                f"However, {len(warning_bats)} battery/batteries are in warning status and should be monitored: "
                + (", ".join(warning_bats) if warning_bats else "None") + "."
            )
            spoken_text = "No batteries currently require immediate replacement. The fleet is in acceptable condition."
        data_dict = {"critical_count": len(critical_bats), "batteries": critical_bats}

    # ── Q6: FLEET SIZE / COUNT ────────────────────────────────────────────────
    elif any(kw in query for kw in ["how many batteries", "total batteries", "fleet size", "number of batteries", "how many devices"]):
        count = len(batteries)
        good_count = len([b for b, r in latest_readings.items() if r.alert_level == "good"])
        response_text = (
            f"There are currently {count} batteries in the fleet: {', '.join(batteries)}. "
            f"Health breakdown — Good: {good_count}, Warning: {len(warning_bats)}, Critical: {len(critical_bats)}."
        )
        spoken_text = f"There are {count} batteries currently managed in the fleet."
        data_dict = {"total_batteries": count, "list": batteries}

    # ── Q7: OPTIMAL CUTOFF / CHARGING LIMIT ───────────────────────────────────
    elif any(kw in query for kw in ["optimal", "cutoff", "charge cutoff", "charging cutoff", "stop charging", "charge limit", "best cutoff"]):
        cutoff_lines = []
        for bid, r in sorted(latest_readings.items()):
            cutoff_lines.append(
                f"Battery {bid}: {r.recommended_cutoff_percent:.0f}% limit (SOH {r.soh*100:.1f}%, {r.alert_level})"
            )
        avg_cutoff = sum(r.recommended_cutoff_percent for r in latest_readings.values()) / len(latest_readings) if latest_readings else 85
        response_text = (
            "Recommended adaptive charging cutoffs: "
            + " | ".join(cutoff_lines) + ". "
            f"Fleet average cutoff: {avg_cutoff:.0f}%. Lower cutoffs protect more degraded batteries."
        )
        spoken_text = (
            f"The fleet average recommended charging cutoff is {avg_cutoff:.0f} percent. "
            f"Individual cutoffs vary based on each battery's state of health and temperature."
        )
        data_dict = {"avg_cutoff": avg_cutoff}

    # ── Q8: ANOMALIES / WARNINGS ──────────────────────────────────────────────
    elif any(kw in query for kw in ["anomal", "warning", "alert", "abnormal", "overcharg", "temperature", "thermal", "show anomal"]):
        anom_details = []
        for bid, r in latest_readings.items():
            flags = json.loads(r.anomaly_flags)
            detected = []
            if flags.get("temp_anomaly"):
                detected.append("thermal anomaly")
            if flags.get("current_anomaly"):
                detected.append("current anomaly")
            if flags.get("overcharging"):
                detected.append("overcharging")
            if detected:
                anom_details.append(f"Battery {bid}: {', '.join(detected)}")

        if anom_details:
            response_text = (
                f"Anomalies detected in {len(anom_details)} battery/batteries: "
                + " | ".join(anom_details) + ". "
                f"Additionally, {len(warning_bats)} battery/batteries are in warning status."
            )
            spoken_text = f"Anomalies detected on {len(anom_details)} batteries: {', '.join([d.split(':')[0] for d in anom_details])}."
        else:
            response_text = (
                f"No active anomalies detected across {len(batteries)} batteries. "
                f"All charge rates and temperatures are within normal operating parameters. "
                f"Warning-status batteries: {', '.join(warning_bats) if warning_bats else 'None'}."
            )
            spoken_text = "No anomalies detected. All batteries are operating within normal parameters."
        data_dict = {"anomaly_count": len(anom_details)}

    # ── Q9: Single battery lookup or catch-all ────────────────────────────────
    else:
        found_bat = None
        for bid in batteries:
            if bid.lower() in query:
                found_bat = bid
                break

        if found_bat:
            r = latest_readings[found_bat]
            soh_pct = r.soh * 100
            flags = json.loads(r.anomaly_flags)
            anomaly_str = []
            if flags.get("temp_anomaly"):
                anomaly_str.append("thermal anomaly")
            if flags.get("current_anomaly"):
                anomaly_str.append("current anomaly")
            if flags.get("overcharging"):
                anomaly_str.append("overcharging detected")

            response_text = (
                f"Battery {found_bat} is in {r.alert_level.upper()} condition. "
                f"State of Health: {soh_pct:.1f}%, Remaining Useful Life: {r.rul} cycles. "
                f"Recommended charging cutoff: {r.recommended_cutoff_percent:.0f}%. "
                f"Anomalies: {', '.join(anomaly_str) if anomaly_str else 'None detected'}."
            )
            spoken_text = (
                f"Battery {found_bat} is in {r.alert_level} condition. "
                f"State of health is {soh_pct:.1f} percent with {r.rul} cycles remaining. "
                f"Recommended cutoff: {r.recommended_cutoff_percent:.0f} percent."
            )
            data_dict = {
                "battery_id": found_bat,
                "soh": r.soh,
                "rul": r.rul,
                "alert_level": r.alert_level,
                "cutoff": r.recommended_cutoff_percent
            }
        else:
            # Complete fleet overview as catch-all
            good_count = len([b for b, r in latest_readings.items() if r.alert_level == "good"])
            response_text = (
                f"Fleet overview: {len(batteries)} batteries managed. "
                f"Average SOH: {avg_soh:.1f}%, Average RUL: {avg_rul:.0f} cycles. "
                f"Health: {good_count} good, {len(warning_bats)} warning, {len(critical_bats)} critical. "
                f"Ask about specific batteries, fleet health, alerts, anomalies, or charging cutoffs."
            )
            spoken_text = (
                f"The fleet has {len(batteries)} batteries. "
                f"Average health is {avg_soh:.1f} percent with {avg_rul:.0f} cycles remaining on average."
            )

    return AssistantResponse(
        query=original_query,
        response=response_text,
        spoken_response=spoken_text,
        data=data_dict
    )


