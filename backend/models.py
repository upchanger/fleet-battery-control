from pydantic import BaseModel
from typing import Dict, List, Optional
from datetime import datetime

class AssistantQuery(BaseModel):
    query: str

class AssistantResponse(BaseModel):
    query: str
    response: str
    spoken_response: str
    data: Optional[Dict] = None

class BatterySummary(BaseModel):
    battery_id: str
    last_cycle: int
    current_soh: float
    current_rul: int
    recommended_cutoff: float
    alert_level: str
    latest_temp: float
    anomalous_cycles: int

class FleetSummary(BaseModel):
    total_batteries: int
    good_count: int
    warning_count: int
    critical_count: int
    avg_soh: float
    avg_rul: float
    active_alerts: List[Dict[str, str]]
