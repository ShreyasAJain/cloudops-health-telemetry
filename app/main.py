from __future__ import annotations

import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.database import SessionLocal, TelemetryReading, get_db, init_db

logger = logging.getLogger("cloudops_health")
logging.basicConfig(level=logging.INFO)

STATIC_DIR = Path(__file__).resolve().parent / "static"


class TelemetryIn(BaseModel):
    device_id: str = Field(..., min_length=1, max_length=64, examples=["wearable-01"])
    heart_rate_bpm: int = Field(..., ge=20, le=260)
    spo2_pct: float = Field(..., ge=50.0, le=100.0)
    temperature_c: float = Field(..., ge=30.0, le=45.0)
    step_count: int = Field(0, ge=0)
    sos_button: bool = False


class TelemetryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    device_id: str
    heart_rate_bpm: int
    spo2_pct: float
    temperature_c: float
    step_count: int
    sos_triggered: bool
    alert_reason: str
    recorded_at: datetime


def evaluate_alert(payload: TelemetryIn) -> tuple[bool, str]:
    reasons: list[str] = []
    if payload.sos_button:
        reasons.append("Manual SOS button pressed")
    if payload.heart_rate_bpm > 130 or payload.heart_rate_bpm < 45:
        reasons.append(f"Abnormal heart rate ({payload.heart_rate_bpm} bpm)")
    if payload.spo2_pct < 92.0:
        reasons.append(f"Low SpO2 ({payload.spo2_pct:.1f}%)")
    if payload.temperature_c >= 38.5 or payload.temperature_c < 35.0:
        reasons.append(f"Abnormal temperature ({payload.temperature_c:.1f} C)")
    return (len(reasons) > 0, "; ".join(reasons))


def persist_reading(db: Session, payload: TelemetryIn) -> TelemetryReading:
    sos_triggered, alert_reason = evaluate_alert(payload)
    row = TelemetryReading(
        device_id=payload.device_id,
        heart_rate_bpm=payload.heart_rate_bpm,
        spo2_pct=payload.spo2_pct,
        temperature_c=payload.temperature_c,
        step_count=payload.step_count,
        sos_triggered=sos_triggered,
        alert_reason=alert_reason,
        recorded_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    if sos_triggered:
        logger.warning("SOS ALERT [%s]: %s", payload.device_id, alert_reason)
    return row


def _start_mqtt_listener() -> None:
    broker = os.getenv("MQTT_BROKER_HOST", "").strip()
    if not broker:
        return
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        logger.warning("paho-mqtt not installed; skipping MQTT listener")
        return

    port = int(os.getenv("MQTT_BROKER_PORT", "1883"))
    topic = os.getenv("MQTT_TOPIC", "health/telemetry/#")

    def on_connect(client, userdata, flags, reason_code, properties=None):
        logger.info("Connected to MQTT broker %s:%s, subscribing to %s", broker, port, topic)
        client.subscribe(topic)

    def on_message(client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8"))
            payload = TelemetryIn(**data)
            with SessionLocal() as db:
                persist_reading(db, payload)
        except Exception as exc:  # pragma: no cover - runtime broker handling
            logger.error("Failed to process MQTT payload on %s: %s", msg.topic, exc)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect(broker, port, keepalive=60)
        client.loop_forever()
    except Exception as exc:  # pragma: no cover
        logger.error("MQTT connection error: %s", exc)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    if os.getenv("MQTT_BROKER_HOST", "").strip():
        thread = threading.Thread(target=_start_mqtt_listener, daemon=True)
        thread.start()
    yield


app = FastAPI(
    title="CloudOps Health Telemetry Platform",
    version="1.0.0",
    description="FastAPI + MQTT wearable health telemetry backend with live monitoring dashboard and SOS alerts.",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "cloudops-health-telemetry"}


@app.post("/api/v1/telemetry", response_model=TelemetryOut, status_code=201)
def ingest_telemetry(payload: TelemetryIn, db: Session = Depends(get_db)):
    return persist_reading(db, payload)


@app.get("/api/v1/telemetry", response_model=list[TelemetryOut])
def list_telemetry(
    device_id: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db),
):
    stmt = select(TelemetryReading).order_by(desc(TelemetryReading.recorded_at)).limit(limit)
    if device_id:
        stmt = (
            select(TelemetryReading)
            .where(TelemetryReading.device_id == device_id)
            .order_by(desc(TelemetryReading.recorded_at))
            .limit(limit)
        )
    return list(db.scalars(stmt))


@app.get("/api/v1/alerts", response_model=list[TelemetryOut])
def list_alerts(limit: int = Query(default=25, ge=1, le=200), db: Session = Depends(get_db)):
    stmt = (
        select(TelemetryReading)
        .where(TelemetryReading.sos_triggered.is_(True))
        .order_by(desc(TelemetryReading.recorded_at))
        .limit(limit)
    )
    return list(db.scalars(stmt))


@app.get("/api/v1/summary")
def summary(db: Session = Depends(get_db)):
    rows = list(db.scalars(select(TelemetryReading).order_by(desc(TelemetryReading.recorded_at)).limit(100)))
    if not rows:
        return {
            "total_readings": 0,
            "active_alerts": 0,
            "latest": None,
            "avg_heart_rate": None,
            "avg_spo2": None,
        }
    return {
        "total_readings": len(rows),
        "active_alerts": sum(1 for r in rows if r.sos_triggered),
        "latest": TelemetryOut.model_validate(rows[0]).model_dump(),
        "avg_heart_rate": round(sum(r.heart_rate_bpm for r in rows) / len(rows), 1),
        "avg_spo2": round(sum(r.spo2_pct for r in rows) / len(rows), 1),
    }
