"""
Generate comprehensive KSPDB project documentation PDF + video script.
Run: python generate_project_pdf.py
Output: KSPDB-Complete-Guide.pdf in project root
"""
from fpdf import FPDF
from datetime import date
import os

OUTPUT = os.path.join(os.path.dirname(__file__), "KSPDB-Complete-Guide.pdf")


class GuidePDF(FPDF):
    def header(self):
        if self.page_no() > 1:
            self.set_font("Helvetica", "I", 8)
            self.set_text_color(100, 100, 100)
            self.cell(0, 8, "KSPDB Fault Localization System - Complete Guide", align="C")
            self.ln(10)

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(100, 100, 100)
        self.cell(0, 10, f"Page {self.page_no()}", align="C")

    def chapter_title(self, title):
        self.add_page()
        self.set_font("Helvetica", "B", 16)
        self.set_text_color(20, 40, 80)
        self.multi_cell(0, 10, title)
        self.ln(4)
        self.set_draw_color(37, 99, 235)
        self.set_line_width(0.8)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(6)

    def section(self, title):
        self.ln(3)
        self.set_font("Helvetica", "B", 12)
        self.set_text_color(30, 58, 95)
        self.multi_cell(0, 7, title)
        self.ln(2)

    def subsection(self, title):
        self.ln(2)
        self.set_font("Helvetica", "B", 10)
        self.set_text_color(50, 70, 100)
        self.multi_cell(0, 6, title)
        self.ln(1)

    def body(self, text):
        self.set_font("Helvetica", "", 10)
        self.set_text_color(30, 30, 30)
        self.multi_cell(0, 5.5, text)
        self.ln(2)

    def bullet(self, text):
        self.set_font("Helvetica", "", 10)
        self.set_text_color(30, 30, 30)
        x = self.get_x()
        self.cell(6, 5.5, "-")
        self.multi_cell(0, 5.5, text)
        self.set_x(x)
        self.ln(1)

    def code_block(self, text):
        self.set_font("Courier", "", 8)
        self.set_fill_color(245, 245, 245)
        self.set_text_color(20, 20, 20)
        for line in text.split("\n"):
            self.cell(0, 4.5, "  " + line, ln=True, fill=True)
        self.ln(3)


def build_pdf():
    pdf = GuidePDF()
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.set_margins(15, 15, 15)

    # ---- COVER ----
    pdf.add_page()
    pdf.ln(40)
    pdf.set_font("Helvetica", "B", 28)
    pdf.set_text_color(20, 40, 80)
    pdf.multi_cell(0, 14, "KSPDB Fault Localization System", align="C")
    pdf.ln(8)
    pdf.set_font("Helvetica", "", 14)
    pdf.set_text_color(60, 60, 60)
    pdf.multi_cell(0, 8, "Complete Project Guide", align="C")
    pdf.ln(6)
    pdf.set_font("Helvetica", "I", 11)
    pdf.multi_cell(0, 7, "AI Product Engineer Intern - Take-Home Assignment", align="C")
    pdf.ln(20)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 6, f"Generated: {date.today().strftime('%B %d, %Y')}", align="C")
    pdf.ln(30)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 6,
        "This document covers: the business problem, how we solved it, every file in "
        "the repository, Docker deployment, architecture, and a full 5-minute demo video script.")

    # ---- 1. ASSIGNMENT OVERVIEW ----
    pdf.chapter_title("1. Assignment Overview")
    pdf.body(
        "You were hired as the first product engineer for the Karnataka State Power "
        "Distribution Board (KSPDB) - a fictional utility modeled on real ESCOMs in Karnataka, India."
    )
    pdf.body(
        "The assignment required building a working system that: ingests IoT telemetry from "
        "pole devices, detects and localizes wire faults, groups symptoms into single tickets, "
        "suppresses false alarms, manages ticket lifecycle with telemetry-verified closure, "
        "provides an operator console, and includes a fault simulator for evaluation."
    )
    pdf.section("Time & Scope")
    pdf.bullet("Time budget: 7 calendar days, 15-20 hours expected")
    pdf.bullet("Stack: your choice - we chose Python + FastAPI + Docker")
    pdf.bullet("Must run with: git clone && docker compose up")
    pdf.bullet("Must be deployed on a public URL with a 5-minute demo video")

    # ---- 2. THE PROBLEM ----
    pdf.chapter_title("2. The Problem (In Detail)")
    pdf.section("2.1 What Happens Today")
    pdf.body(
        "When a domestic supply line develops a fault - a snapped low-tension wire, a blown fuse "
        "at a distribution transformer, or a cut jumper - electricity goes out for a cluster of houses."
    )
    pdf.body(
        "The control room finds out only when people start calling the complaint number. From that "
        "first call, it takes AT LEAST TWO HOURS to work out which specific span of wire has failed."
    )
    pdf.body(
        "A lineman drives to the area and works backwards from dark houses, pole by pole, until "
        "he finds the break. Only then does the control room know what vehicle, material, and crew to send."
    )
    pdf.section("2.2 What They Need From Software")
    pdf.bullet("The moment a fault happens: know WHERE it is (exact span, GPS coordinates, PIN code)")
    pdf.bullet("How many poles are affected downstream")
    pdf.bullet("Confidence level and reasoning")
    pdf.bullet("After crew fixes it: confirm from field data that power is flowing again")
    pdf.bullet("Target: under 2 minutes from fault to localized alert (vs 2 hours today)")

    pdf.section("2.3 What Data You Have")
    pdf.bullet("IoT devices on ~91% of poles - each reports ONE thing: energized or not")
    pdf.bullet("Pole registry with GPS coordinates for every pole")
    pdf.bullet("NO sensor on the wire itself - no current, voltage, or impedance data")
    pdf.bullet("Scale: 38,400 poles, 412 DTs, 31 feeders in one subdivision")

    pdf.section("2.4 Why This Problem Is Hard")
    pdf.subsection("The network is a TREE, not a mesh")
    pdf.body(
        "Power flows radially: Substation -> 11kV Feeder -> Distribution Transformer (DT) -> "
        "LT poles in a chain. No loops. When a span fails, everything downstream goes dark; "
        "everything upstream stays live. The fault signature is a BOUNDARY: last live pole, first dark pole."
    )
    pdf.subsection("One fault = many dark poles")
    pdf.body(
        "One snapped wire can darken 40+ poles. Alerting on each dark pole would flood the control room. "
        "Grouping is mandatory - one ticket per fault boundary, never one per dark pole."
    )
    pdf.subsection("Missing topology (THE central challenge)")
    pdf.body(
        "For ~60% of distribution transformers, seq_on_line and parent_pole_id are EMPTY. "
        "You know which DT each pole belongs to and exactly where each pole IS, but NOT which pole feeds which. "
        "You cannot walk a tree you do not have."
    )
    pdf.subsection("Dirty data realities")
    pdf.bullet("Devices lose power and can only transmit one dying message (70% success rate)")
    pdf.bullet("8% of fleet on firmware 1.2.x - does NOT send power_lost, just stops heartbeating")
    pdf.bullet("4% of devices offline at any moment (dead modem, vandalism)")
    pdf.bullet("Clock skew up to +/- 90 seconds; messages arrive out of order")
    pdf.bullet("At-least-once delivery with duplicates and stale retries up to 6 hours")
    pdf.bullet("Scheduled load shedding must NOT generate fault tickets")
    pdf.bullet("A dark pole with LIVE children is physically impossible - it's a broken sensor, not a fault")

    # ---- 3. OUR SOLUTION ----
    pdf.chapter_title("3. How We Solved It (In Detail)")
    pdf.section("3.1 Architecture Overview")
    pdf.code_block(
        "Pole Devices -> Ingest API (dedup, seq ordering)\n"
        "    -> State Store (per-pole latest state)\n"
        "    -> Detector Loop (every 10-30s)\n"
        "    -> Localizer (Solution-1: hybrid topology)\n"
        "    -> Noise Firewall (scheduled outages, sensor anomalies)\n"
        "    -> Ticket Manager (lifecycle + telemetry-verified closure)\n"
        "    -> FastAPI + Leaflet UI (map + tickets + simulator)"
    )

    pdf.section("3.2 The Localization Algorithm (Solution-1)")
    pdf.body(
        "The core insight: in a radial tree, a fault creates exactly ONE live/dark boundary. "
        "We find that boundary and output one Fault object per boundary."
    )
    pdf.subsection("Known topology (40% of DTs)")
    pdf.body(
        "Walk the recorded tree using parent_pole_id from the pole registry. "
        "For each dark pole whose parent is LIVE (or is the first pole under the DT), "
        "that is a fault boundary. Confidence is HIGH (up to 0.98)."
    )
    pdf.subsection("Unknown topology (60% of DTs)")
    pdf.body(
        "Infer pole order using Prim-style nearest-neighbor from the DT location: "
        "start at pole closest to DT, iteratively attach nearest unconnected pole to "
        "nearest connected pole. Run the SAME boundary logic. Mark topology_source=inferred, "
        "cap confidence at 0.70, show yellow badge in UI."
    )
    pdf.subsection("Confidence formula")
    pdf.code_block(
        "conf = 1.0\n"
        "if inferred topology: conf *= 0.7\n"
        "conf *= (0.5 + 0.5 * report_coverage)\n"
        "if DT-level fault: conf *= 0.85\n"
        "conf = min(conf, 0.98)"
    )

    pdf.section("3.3 Noise Firewall (Don't Cry Wolf)")
    pdf.bullet("Scheduled outage suppression: +/- 45 min buffer around planned shutdowns")
    pdf.bullet("Sensor anomaly: dark pole + live children -> anomaly tab, NO ticket")
    pdf.bullet("Firmware 1.2 silent group: live upstream + group silent -> real fault")
    pdf.bullet("Single silent pole: wait for corroboration before alarming")
    pdf.bullet("Report coverage affects confidence score")

    pdf.section("3.4 Ticket Lifecycle")
    pdf.body(
        "detected -> acknowledged -> crew_assigned -> resolved -> verified -> closed"
    )
    pdf.body(
        "CRITICAL: Restoration is verified from TELEMETRY, not button clicks. "
        "When a lineman marks resolved but poles are still dark, verify() blocks with an error. "
        "Auto-verify loop runs every 10-30 seconds checking RESOLVED tickets."
    )

    pdf.section("3.5 Key Design Decisions")
    pdf.bullet("No LLM for localization - graph traversal is deterministic, instant, free, explainable")
    pdf.bullet("In-memory state (no database) - simplifies docker compose up for demo scope")
    pdf.bullet("Single HTML file UI - no npm build step, works through any proxy")
    pdf.bullet("Deduplication by (device_id, seq) - the one reliable ordering tool per spec")
    pdf.bullet("Polling every 15s instead of WebSockets - simpler deployment on free tiers")

    # ---- 4. EVERY FILE EXPLAINED ----
    pdf.chapter_title("4. Every File in the Repository")

    files = [
        ("localize.py", "THE HEART OF THE ASSIGNMENT",
         "Core fault localization engine (Solution-1). Contains PoleRec and Fault dataclasses, "
         "haversine_m() for GPS distance, infer_topology() for the 60% missing-topology case "
         "(Prim-style nearest-neighbor from DT), localize_dt_faults() for boundary detection, "
         "score_fault() for confidence/coordinates/PIN, and localize() as the top-level entry point. "
         "Key rule: one fault per live/dark boundary; dark pole with live children = sensor anomaly."),
        ("ingest.py", "INGEST PIPELINE + DETECTOR LOOP",
         "Accepts telemetry via ingest(), deduplicates by (device_id, seq), maintains PoleSnapshot "
         "state store per pole. Noise Firewall in _get_dark_poles(): scheduled outage check, "
         "sensor anomaly filter. run_detection() calls localize(). DetectorLoop runs every N seconds "
         "in a background thread and fires callback on new faults."),
        ("tickets.py", "TICKET WORKFLOW",
         "TicketStatus enum and Ticket dataclass with lifecycle transitions. can_transition() "
         "blocks VERIFIED if any affected pole is still DARK. TicketManager creates tickets from "
         "Fault objects (with deduplication), handles acknowledge/assign/resolve/verify/close, "
         "and runs auto-verification loop every 30s on RESOLVED tickets."),
        ("simulator.py", "FAULT SIMULATOR",
         "Generates realistic telemetry matching the assignment spec: heartbeats every 15 min, "
         "power_lost (70% success, fw 1.2 silent), boot+power_restored on repair, duplicates, "
         "out-of-order, stale retries, clock skew. FaultScenario for span/DT/feeder faults. "
         "TelemetrySimulator.run_scenario() produces full message streams for testing."),
        ("generate_network.py", "SYNTHETIC NETWORK GENERATOR",
         "Creates realistic pole/DT/feeder network: radial tree with branches, ~60% DTs missing "
         "topology, ~91% device coverage, ~3% missing PIN. grow_dt() random-walks poles like streets. "
         "Writes poles.csv, dts.csv, and ground_truth.json (true topology the algorithm never sees)."),
        ("api_fastapi.py", "REST API + OPERATOR UI",
         "FastAPI app with all endpoints: /health, /api/tickets, /api/poles, /api/dts, "
         "/api/telemetry, /api/sim/fault/*, /api/sim/repair, /api/sim/outage. Embeds full HTML/JS "
         "UI with Leaflet map, ticket list, simulator tab, anomalies tab. Module-level initialization "
         "seeds heartbeats on startup, starts detector loop and auto-verify loop."),
        ("docker-compose.yml", "DOCKER ORCHESTRATION",
         "Defines single 'kspdb' service: builds from Dockerfile, maps port 5000:5000, mounts ./data "
         "volume, sets DATA_DIR=/app/data, healthcheck on /health every 30s."),
        ("Dockerfile", "CONTAINER IMAGE",
         "python:3.11-slim base, installs curl for healthcheck, pip install requirements, copies code, "
         "runs generate_network.py to seed data at BUILD time, CMD uvicorn api_fastapi:app on port 5000."),
        ("requirements.txt", "PYTHON DEPENDENCIES",
         "fastapi, uvicorn, pydantic, requests, fpdf2, pypdf."),
        ("data/poles.csv", "POLE REGISTRY (seed data)",
         "CSV export: pole_id, lat, lon, feeder_id, dt_id, seq_on_line, parent_pole_id, pincode, device_id. "
         "60% of DTs have empty seq_on_line and parent_pole_id."),
        ("data/dts.csv", "TRANSFORMER REGISTRY",
         "CSV: dt_id, feeder_id, lat, lon, capacity_kva, households_served."),
        ("data/ground_truth.json", "HIDDEN TRUE TOPOLOGY",
         "True parent/seq for every pole. Used by simulator for fault injection and grading. "
         "The localization algorithm NEVER reads this file."),
        ("README.md", "FRONT DOOR",
         "Quick start, features checklist, API table, links to other docs."),
        ("ARCHITECTURE.md", "TECHNICAL HEART",
         "System diagram, data flow, localization algorithm pseudocode, API design, performance targets."),
        ("DEPLOYMENT.md", "DEPLOYMENT GUIDE",
         "Docker and local setup, env vars, troubleshooting (port conflicts, ARM, CORS, cold start)."),
        ("DECISIONS.md", "DECISION LOG",
         "What was chosen vs rejected and why: FastAPI, Solution-1 topology, no LLM, in-memory state."),
        ("AI-WORKFLOW.md", "AI DEVELOPMENT PROCESS",
         "How AI tools were used, layer responsibilities, walk-through of localize_dt_faults()."),
        (".gitignore", "GIT IGNORE",
         "Excludes venv/, __pycache__, .env, etc."),
    ]

    for fname, role, desc in files:
        pdf.subsection(f"{fname} - {role}")
        pdf.body(desc)

    # ---- 5. DOCKER ----
    pdf.chapter_title("5. How Docker Works")
    pdf.section("5.1 What Docker Does For This Project")
    pdf.body(
        "Docker packages the entire application (Python code, dependencies, seed data generation) "
        "into a single container image. Evaluators run ONE command - docker compose up - and get "
        "a fully working system without installing Python, pip packages, or running manual setup steps."
    )

    pdf.section("5.2 Step-by-Step: What Happens When You Run docker compose up")
    pdf.bullet("Step 1: Docker reads docker-compose.yml and finds the 'kspdb' service")
    pdf.bullet("Step 2: If image not built, runs Dockerfile: python:3.11-slim -> install curl -> pip install -r requirements.txt -> copy code -> python generate_network.py /app/data (creates seed CSVs)")
    pdf.bullet("Step 3: Container starts with CMD: uvicorn api_fastapi:app --host 0.0.0.0 --port 5000")
    pdf.bullet("Step 4: api_fastapi.py module loads: reads ground_truth.json, builds IngestPipeline + TicketManager + TelemetrySimulator")
    pdf.bullet("Step 5: Seeds 15 min of heartbeats so all poles start as LIVE (not grey/unknown)")
    pdf.bullet("Step 6: Starts DetectorLoop (every 10s) and auto-verify loop in background threads")
    pdf.bullet("Step 7: Healthcheck hits http://localhost:5000/health every 30s until 'healthy'")
    pdf.bullet("Step 8: Open http://localhost:5000 - operator console with map and simulator ready")

    pdf.section("5.3 docker-compose.yml Explained")
    pdf.code_block(
        "version: '3.8'\n"
        "services:\n"
        "  kspdb:\n"
        "    build: .              # Build from Dockerfile in current dir\n"
        "    ports:\n"
        "      - \"5000:5000\"       # Host port 5000 -> container port 5000\n"
        "    volumes:\n"
        "      - ./data:/app/data  # Persist seed CSVs on host\n"
        "    environment:\n"
        "      - DATA_DIR=/app/data\n"
        "    healthcheck:\n"
        "      test: curl -f http://localhost:5000/health"
    )

    pdf.section("5.4 Dockerfile Explained")
    pdf.code_block(
        "FROM python:3.11-slim          # Lightweight Python base\n"
        "WORKDIR /app\n"
        "RUN apt-get install curl     # For healthcheck\n"
        "COPY requirements.txt .\n"
        "RUN pip install -r requirements.txt\n"
        "COPY . .                     # Copy all application code\n"
        "RUN python generate_network.py /app/data  # Seed at BUILD time\n"
        "EXPOSE 5000\n"
        "CMD uvicorn api_fastapi:app --host 0.0.0.0 --port 5000"
    )

    pdf.section("5.5 Common Docker Commands")
    pdf.bullet("docker compose up -d          Start in background")
    pdf.bullet("docker compose down           Stop and remove containers")
    pdf.bullet("docker compose logs -f kspdb  View live logs")
    pdf.bullet("docker compose ps             Check health status")
    pdf.bullet("docker compose build          Rebuild image after code changes")
    pdf.bullet("docker compose down -v        Reset volumes for clean state")

    pdf.section("5.6 Why Module-Level App Initialization Matters")
    pdf.body(
        "Uvicorn runs: uvicorn api_fastapi:app - it IMPORTS the module and looks for the 'app' object. "
        "If initialization were inside if __name__ == '__main__', Docker would start an empty app. "
        "All setup (network load, heartbeat seeding, detector start) runs at import time so Docker works."
    )

    # ---- 6. DATA FLOW ----
    pdf.chapter_title("6. End-to-End Data Flow")
    pdf.section("6.1 Fault Injection to Ticket (Happy Path)")
    pdf.bullet("1. Operator clicks 'Inject Fault' in Simulator tab (or POST /api/sim/fault/span)")
    pdf.bullet("2. TelemetrySimulator generates power_lost messages for all downstream poles")
    pdf.bullet("3. Messages ingested via pipeline.ingest() - dedup by seq, state updated to DARK")
    pdf.bullet("4. DetectorLoop (10s interval) calls run_detection()")
    pdf.bullet("5. Noise Firewall filters scheduled outages and sensor anomalies")
    pdf.bullet("6. localize() finds live/dark boundary, creates Fault with coords, PIN, confidence")
    pdf.bullet("7. Callback creates Ticket in DETECTED status")
    pdf.bullet("8. UI polls /api/tickets every 15s - ticket appears on map with red/yellow pin")
    pdf.bullet("9. Operator acknowledges, assigns crew, lineman marks resolved")
    pdf.bullet("10. Operator injects repair - power_restored messages ingested")
    pdf.bullet("11. Auto-verify loop sees all affected poles LIVE -> VERIFIED -> CLOSED")

    pdf.section("6.2 Telemetry Payload Format")
    pdf.code_block(
        '{\n'
        '  "device_id": "KSPDB-SD07-D0112-4431",\n'
        '  "pole_id": "P-024431",\n'
        '  "event": "power_lost",\n'
        '  "energized": false,\n'
        '  "ts": "2026-07-29T02:14:07.412Z",\n'
        '  "seq": 88213,\n'
        '  "battery_mv": 3480,\n'
        '  "rssi": -91,\n'
        '  "fw": "1.4.2"\n'
        '}'
    )

    # ---- 7. API REFERENCE ----
    pdf.chapter_title("7. API Reference")
    apis = [
        ("GET /health", "Health check - returns status ok"),
        ("GET /api/tickets", "List all tickets (?status=detected to filter)"),
        ("GET /api/tickets/{id}", "Single ticket detail"),
        ("POST /api/tickets/{id}/acknowledge", "Operator acknowledges fault"),
        ("POST /api/tickets/{id}/assign", "Assign crew - body: {crew_id}"),
        ("POST /api/tickets/{id}/resolve", "Lineman marks fixed (awaiting telemetry verify)"),
        ("POST /api/tickets/{id}/verify", "Manual verify - blocks if poles still dark"),
        ("GET /api/poles", "All pole states for map rendering"),
        ("GET /api/dts", "DT summaries: live/dark/unknown counts"),
        ("POST /api/telemetry", "Ingest raw device telemetry"),
        ("POST /api/sim/fault/span", "Inject span fault between two poles"),
        ("POST /api/sim/fault/dt", "Inject DT/transformer fault"),
        ("POST /api/sim/fault/feeder", "Inject feeder-level fault"),
        ("POST /api/sim/repair", "Repair fault - generates restoration telemetry"),
        ("POST /api/sim/outage", "Add scheduled outage (should NOT create ticket)"),
    ]
    for path, desc in apis:
        pdf.bullet(f"{path}: {desc}")

    # ---- 8. EVALUATION ----
    pdf.chapter_title("8. Evaluation Criteria & Self-Check")
    pdf.section("8.1 Scoring Weights")
    pdf.bullet("25% - Fault localization (boundary detection, grouping, 60% topology case)")
    pdf.bullet("20% - Product judgment (false positives, AI feature placement)")
    pdf.bullet("20% - Architecture and data design")
    pdf.bullet("15% - Operator experience (2 a.m. usability)")
    pdf.bullet("15% - Documentation and reproducibility")
    pdf.bullet("5% - Engineering craft and AI leverage")

    pdf.section("8.2 Acceptance Gates (Pass/Fail)")
    pdf.bullet("G1: Public GitHub repo")
    pdf.bullet("G2: docker compose up works from clean clone")
    pdf.bullet("G3: Seeded on startup with synthetic network")
    pdf.bullet("G4: Public URL accessible without login")
    pdf.bullet("G5: Simulator produces localized ticket on fault injection")
    pdf.bullet("G6: 5-minute demo video")

    pdf.section("8.3 Self-Check Checklist")
    pdf.bullet("Span fault -> exactly ONE ticket with PIN code")
    pdf.bullet("Three simultaneous faults -> three tickets, not one or thirty")
    pdf.bullet("Dead sensor (power on, device silent) -> NO ticket")
    pdf.bullet("Scheduled outage -> NO ticket")
    pdf.bullet("Repair -> ticket auto-verified from telemetry")
    pdf.bullet("Mark resolved while poles dark -> system pushes back")

    # ---- 9. VIDEO SCRIPT ----
    pdf.chapter_title("9. Complete 5-Minute Demo Video Script")
    pdf.body(
        "Total target: 5 minutes (300 seconds). Speak clearly, show the screen. "
        "Record with Loom, OBS, or Windows Game Bar. Practice once before final recording."
    )

    script = [
        ("0:00 - 0:30", "INTRO",
         "Hi, I'm [Your Name]. This is my submission for the KSPDB AI Product Engineer take-home. "
         "I built a fault localization system for a power distribution board. When a wire breaks, "
         "the control room currently takes two hours to find it. My system finds the exact span "
         "in under two minutes using IoT pole sensors. Let me show you."),
        ("0:30 - 0:50", "SYSTEM ONLINE",
         "First, I'll open the live URL - or localhost:5000 if running locally. "
         "[SHOW: Browser opens KSPDB Fault Console. Header shows 'System Online', '0 Active Faults'.] "
         "This is the operator console. The map shows all poles - green means live, grey means unknown. "
         "We have about 1,300 poles across 20 distribution transformers, seeded automatically on startup."),
        ("0:50 - 1:30", "INJECT SPAN FAULT",
         "I'll go to the Simulator tab and inject a span fault - a snapped wire between two poles. "
         "[SHOW: Click Simulator tab. Fill in: Type=Span, Upstream=P-000005, Downstream=P-000006, "
         "DT=D-0001, Feeder=F-07-01. Click 'Inject Fault'. Log shows success message.] "
         "The simulator generated realistic telemetry - power_lost messages for all downstream poles, "
         "including the 30% that fail to send, firmware 1.2 devices going silent, and duplicate messages. "
         "Now I'll wait about 10-15 seconds for the detector loop to run... "
         "[SHOW: Click Refresh or wait for auto-refresh. Ticket appears in Tickets tab.] "
         "There it is - ONE ticket, not forty. It shows the exact span P-000005 to P-000006, "
         "GPS coordinates, PIN code, downstream pole count, and a confidence bar with explanation."),
        ("1:30 - 2:00", "MAP & TICKET DETAIL",
         "On the map, the fault appears as a red pin at the midpoint of the span. "
         "[SHOW: Click ticket card, zoom map to fault pin. Popup shows ticket ID, span, confidence, PIN.] "
         "If topology was inferred rather than recorded, you'd see a yellow pin and an 'Inferred Topology' badge. "
         "The reason text explains exactly why the system thinks the fault is here."),
        ("2:00 - 2:30", "TICKET WORKFLOW",
         "The ticket lifecycle is: detected, acknowledged, crew assigned, resolved, verified, closed. "
         "[SHOW: Optionally call acknowledge/assign via API or explain the flow.] "
         "Important: restoration is verified from TELEMETRY, not from someone clicking a button. "
         "If a lineman marks it fixed but poles are still dark, the system refuses to verify."),
        ("2:30 - 3:00", "REPAIR & AUTO-VERIFY",
         "Now I'll inject a repair - simulating the crew fixing the wire. "
         "[SHOW: Simulator tab, enter Fault ID F-001, click 'Inject Repair'. Wait 10-15 seconds.] "
         "The simulator sent boot and power_restored messages. The auto-verify loop detected all "
         "affected poles are live again. The ticket moved to verified and closed automatically - "
         "no manual button click needed."),
        ("3:00 - 3:30", "SCHEDULED OUTAGE (NO FALSE ALARM)",
         "Let me prove the system doesn't cry wolf. I'll add a scheduled load shedding outage. "
         "[SHOW: Simulator, Scope=Feeder, Target=F-07-01, Start=0 min, Duration=60. Click Add Outage.] "
         "Poles went dark due to planned maintenance, but NO fault ticket was created. "
         "The noise firewall suppressed it with a 45-minute buffer."),
        ("3:30 - 4:00", "ARCHITECTURE SUMMARY",
         "Under the hood: Python FastAPI backend, in-memory state store, Solution-1 localization "
         "with geometric topology inference for the 60% case, Prim-style nearest-neighbor from the DT. "
         "No LLM for localization - pure graph traversal. Docker compose up runs everything. "
         "All docs are in the repo: ARCHITECTURE.md, DEPLOYMENT.md, DECISIONS.md."),
        ("4:00 - 4:30", "KEY DESIGN DECISIONS",
         "Three things I'm most proud of: First, one ticket per fault boundary, never per dark pole. "
         "Second, honest handling of missing topology - inferred answers are labeled and confidence-capped. "
         "Third, telemetry-verified closure - the system doesn't trust a lineman's word over the sensors."),
        ("4:30 - 5:00", "CLOSING",
         "The repo is public at [YOUR GITHUB URL]. Live demo at [YOUR PUBLIC URL]. "
         "Run it yourself with: git clone, cd kspdb, docker compose up. "
         "Thank you for watching. I'm happy to walk through the localization algorithm "
         "or any file in the codebase on a follow-up call."),
    ]

    for timing, title, text in script:
        pdf.subsection(f"[{timing}] {title}")
        pdf.body(text)

    pdf.section("9.1 Demo Tips")
    pdf.bullet("Use pole IDs from YOUR seeded network - check data/poles.csv for valid pairs")
    pdf.bullet("Pre-fill simulator fields before recording to save time")
    pdf.bullet("If using free-tier hosting, mention cold start in intro (first load may take 30s)")
    pdf.bullet("Have docker compose up running BEFORE you start recording")
    pdf.bullet("Show the simulator log entries - they prove messages were generated")

    pdf.section("9.2 Sample Fault Injection (curl)")
    pdf.code_block(
        'curl -X POST http://localhost:5000/api/sim/fault/span \\\n'
        '  -H "Content-Type: application/json" \\\n'
        '  -d \'{"upstream_pole":"P-000005","downstream_pole":"P-000006",'
        '"dt_id":"D-0001","feeder_id":"F-07-01"}\''
    )

    # ---- 10. INTERVIEW PREP ----
    pdf.chapter_title("10. Interview Preparation (30-Min Call)")
    pdf.section("10.1 Questions They Will Ask")
    pdf.bullet("Walk through your localization algorithm step by step")
    pdf.bullet("Explain localize_dt_faults() line by line")
    pdf.bullet("What do you do for the 60% of DTs with no topology?")
    pdf.bullet("How do you tell a dead sensor from a real outage?")
    pdf.bullet("Why no LLM for localization?")
    pdf.bullet("What would you do with two more weeks?")

    pdf.section("10.2 Key Answers to Memorize")
    pdf.subsection("Dead sensor vs real outage")
    pdf.body(
        "A dark pole whose CHILDREN are still live is physically impossible in a radial network - "
        "if the wire upstream is broken, nothing downstream can be live. So that's a sensor anomaly, "
        "not a fault. We surface it in the Anomalies tab for maintenance, not as a fault ticket."
    )
    pdf.subsection("60% missing topology")
    pdf.body(
        "We infer pole order using Prim-style nearest-neighbor from the DT. Power lines follow streets, "
        "so each pole's parent is usually its nearest connected neighbor closer to the transformer. "
        "We run the same boundary logic, but cap confidence at 0.70 and show 'Inferred Topology' badge. "
        "Honest about uncertainty rather than silently pretending we knew the wiring."
    )
    pdf.subsection("One fault vs many dark poles")
    pdf.body(
        "We walk the tree and find live/dark BOUNDARIES. Each boundary = one Fault = one ticket. "
        "All downstream dark poles in that subtree are claimed by that single fault. "
        "Two separate boundaries on different parts of the network = two separate tickets."
    )

    pdf.output(OUTPUT)
    return OUTPUT


if __name__ == "__main__":
    path = build_pdf()
    print(f"PDF generated: {path}")
    print(f"Size: {os.path.getsize(path) / 1024:.1f} KB")
