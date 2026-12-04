# KSPDB Fault Localization System

Fault localization and operator console for the fictional **Karnataka State Power Distribution Board (KSPDB)** built for the AI Product Engineer Internship take-home assignment.

The system ingests telemetry from pole-mounted IoT devices, detects and localizes distribution faults, groups multiple outage signals into a single incident, suppresses false alarms caused by dead sensors or scheduled outages, and automatically verifies restoration using telemetry rather than manual confirmation.

---

## Features

- Real-time telemetry ingestion
- Exact span-level fault localization
- Automatic grouping of multiple dark poles into a single incident
- Dead sensor detection and suppression
- Scheduled outage suppression
- Firmware 1.2 silent-device handling
- Telemetry-based ticket verification
- Interactive operator dashboard
- Built-in fault simulator
- Dockerized one-command deployment

---

# Tech Stack

| Layer | Technology |
|--------|------------|
| Backend | FastAPI, Python |
| Frontend | HTML, JavaScript, Leaflet, Bootstrap |
| Graph Processing | NetworkX |
| Storage | In-memory state |
| Containerization | Docker, Docker Compose |
| Deployment | Render |

---

# Quick Start

## Prerequisites

- Docker Desktop
- Docker Compose

Clone the repository

```bash
git clone https://github.com/PiyushRw/KSPDB-Fault-Localization-System

cd <repo>
```

Run

```bash
docker compose up --build
```

Open

```
http://localhost:5000
```

That's it.

On startup the application automatically:

- Generates a synthetic electrical network
- Seeds telemetry
- Starts the detector
- Starts the simulator
- Opens with a populated operator dashboard

No database setup or manual migration is required.

---

# Live Demo

### Public Deployment

https://kspdb-fault-console.onrender.com/

### Demo Video

https://drive.google.com/file/d/1WTFUS1P77_VayReRLhHiZz8QgbfHZ4Sk/view?usp=sharing

> **Deployment Note**
>
> The public deployment is hosted on Render's free tier.
> If the service has been idle the first request may take approximately **30–90 seconds** while the instance wakes up.

---

# Using the Simulator

The simulator is available directly from the dashboard.

Typical evaluation flow:

1. Inject a **Span Fault**
2. Observe automatic fault localization
3. View the created ticket
4. Repair the fault
5. Watch the ticket automatically verify and close

The simulator also supports:

- DT faults
- Feeder faults
- Scheduled outages
- Duplicate messages
- Out-of-order telemetry
- Dead sensors
- Firmware 1.2 silent devices

---

# System Overview

```
Pole Devices
      │
      ▼
Telemetry Ingest
      │
      ▼
State Store
      │
      ▼
Fault Detection
      │
      ▼
Localization Engine
      │
      ▼
Noise Filtering
      │
      ▼
Ticket Manager
      │
      ▼
FastAPI REST API
      │
      ▼
Operator Dashboard
```

---

# Fault Localization

The localization engine uses deterministic graph algorithms.

**Recorded topology (≈40%)**

- Uses the supplied parent-child relationships
- Finds the live/dark boundary directly
- Identifies the failed span

**Missing topology (≈60%)**

- Infers pole ordering geometrically
- Applies the same boundary detection algorithm
- Caps confidence to reflect uncertainty

Multiple downstream dark poles are grouped into **one incident**, preventing alert storms.

Further details are available in **ARCHITECTURE.md**.

---

# AI Usage

The localization algorithm intentionally **does not use an LLM**.

Fault localization is deterministic because it is:

- Explainable
- Testable
- Fast
- Free
- Reproducible

---

# Ticket Workflow

```
Detected
      ↓
Acknowledged
      ↓
Crew Assigned
      ↓
Resolved
      ↓
Verified (Telemetry)
      ↓
Closed
```

Verification requires accepted live telemetry from **every affected pole**, received after ticket creation and no more than 30 minutes old. A repair does not replay power-loss messages or restore poles still covered by another fault or simulated outage. Device timestamps are not used for freshness because device clocks can drift.

Scheduled outages suppress detection for the matching scope from 45 minutes before the start until 45 minutes after the end. Cancel an outage from the Simulator panel to end its suppression immediately; overlapping outages still apply. Cancelling a schedule is not itself evidence of power restoration.

## Offline tests and build

```bash
python -m pip install -r requirements-test.txt
python -m unittest discover -v
docker build -t kspdb-fault-console .
```

Tests use in-process API calls and simulated telemetry; they do not start a web server.

---

# Repository Documentation

| File | Description |
|------|-------------|
| README.md | Project overview |
| ARCHITECTURE.md | System architecture, localization algorithm, API design |
| DEPLOYMENT.md | Deployment guide and troubleshooting |
| DECISIONS.md | Design decisions and assumptions |
| AI-WORKFLOW.md | AI usage and development workflow |

---

# API

| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/health` | Health check |
| POST | `/api/telemetry` | Ingest telemetry |
| GET | `/api/tickets` | List tickets |
| GET | `/api/poles` | Pole states |
| GET | `/api/dts` | Transformer summaries |
| POST | `/api/sim/fault/span` | Inject span fault |
| POST | `/api/sim/fault/dt` | Inject DT fault |
| POST | `/api/sim/fault/feeder` | Inject feeder fault |
| POST | `/api/sim/repair` | Repair fault |
| POST | `/api/sim/outage` | Simulate scheduled outage |
| GET | `/api/outages` | List schedules and their suppression status |
| POST | `/api/outages/{outage_id}/cancel` | End suppression for a schedule |

Complete API documentation is available via FastAPI at:

```
/docs
```

---

# Assignment Requirements

✔ Public GitHub repository

✔ One-command Docker startup

✔ Automatic synthetic network seeding

✔ Public deployment

✔ Built-in simulator

✔ Demo video

✔ One incident per physical fault

✔ Dead sensor suppression

✔ Scheduled outage suppression

✔ Telemetry-verified ticket closure

✔ Multiple simultaneous fault handling

✔ Confidence reporting for inferred topology

---

# Out of Scope

As requested in the assignment, the following were intentionally excluded:

- Crew routing
- Vehicle allocation
- Authentication / SSO
- Mobile application
- Historical analytics
- Predictive maintenance
- Multi-division support

---

# Repository Structure

```
.
├── README.md
├── ARCHITECTURE.md
├── DEPLOYMENT.md
├── DECISIONS.md
├── AI-WORKFLOW.md
├── docker-compose.yml
├── Dockerfile
├── api_fastapi.py
├── simulator.py
├── ingest.py
├── localize.py
├── tickets.py
├── generate_network.py
├── frontend/
└── data/
```

---

# License

This repository was created solely for the AI Product Engineer Internship take-home assignment.