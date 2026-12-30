# CloudOps Health Telemetry Platform

A wearable health monitoring backend and dashboard built with **Python (FastAPI)**, **MQTT**, **PostgreSQL**, **Docker Compose**, and **GitHub Actions** — ready to deploy on **AWS (EC2/RDS/CloudWatch)**.

## Features
- **REST & MQTT ingestion** for heart rate, SpO₂, body temperature, step count, and SOS events.
- **Automated threshold alerting** (high/low heart rate, low SpO₂, abnormal temperature, manual SOS).
- **Live web dashboard** with vitals summary cards, SVG heart-rate trend chart, alert feed, and telemetry simulator buttons.
- **CI workflow** running `pytest` and validating the Docker image build on every push.

## Quick Start (Local)
```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
# Open http://localhost:8000
```

## Run with Docker Compose (FastAPI + PostgreSQL + Mosquitto MQTT)
```bash
docker compose up --build
```

## Run Tests
```bash
pytest -v
```

## AWS Deployment Notes
1. Provision an **RDS PostgreSQL** instance and set `DATABASE_URL`.
2. Deploy the container on **AWS EC2** (or ECS) with an IAM role allowing `logs:PutLogEvents` for **CloudWatch Logs**.
3. Configure CloudWatch alarms on error logs or CPU utilization.
