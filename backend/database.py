import os
import json
from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, Float, String, DateTime, Text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

# Database Setup
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "battery_fleet.db")
DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class BatteryReading(Base):
    __tablename__ = "battery_readings"

    id = Column(Integer, primary_key=True, index=True)
    battery_id = Column(String, index=True) # e.g. "B0005"
    timestamp = Column(String, nullable=True) # start of cycle
    cycle_number = Column(Integer, index=True)
    raw_features = Column(Text) # JSON string of charge cycle features
    soh = Column(Float) # Predicted or actual SOH (0 to 1)
    rul = Column(Integer) # Predicted or actual remaining cycles
    anomaly_flags = Column(Text) # JSON string of statistical anomalies
    recommended_cutoff_percent = Column(Float) # protection engine decision
    alert_level = Column(String) # "good", "warning", "critical"
    created_at = Column(DateTime, default=datetime.utcnow)

def init_db():
    Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
