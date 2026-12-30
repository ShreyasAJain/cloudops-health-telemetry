from __future__ import annotations

import os
import tempfile

import pytest
from fastapi.testclient import TestClient

_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db.name}"

from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_ingest_normal_and_alert(client):
    normal = client.post(
        "/api/v1/telemetry",
        json={
            "device_id": "esp32-01",
            "heart_rate_bpm": 76,
            "spo2_pct": 98.2,
            "temperature_c": 36.7,
            "step_count": 1200,
        },
    )
    assert normal.status_code == 201
    assert normal.json()["sos_triggered"] is False

    alert = client.post(
        "/api/v1/telemetry",
        json={
            "device_id": "esp32-01",
            "heart_rate_bpm": 152,
            "spo2_pct": 88.4,
            "temperature_c": 39.2,
            "step_count": 1220,
            "sos_button": True,
        },
    )
    assert alert.status_code == 201
    assert alert.json()["sos_triggered"] is True
    assert "Manual SOS" in alert.json()["alert_reason"]

    alerts = client.get("/api/v1/alerts")
    assert alerts.status_code == 200
    assert len(alerts.json()) >= 1

    summary = client.get("/api/v1/summary")
    assert summary.status_code == 200
    assert summary.json()["total_readings"] >= 2
