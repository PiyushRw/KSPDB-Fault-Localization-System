#!/bin/bash
# demo.sh - Run the demo for evaluators
# Usage: ./demo.sh

set -e

echo "=========================================="
echo "KSPDB Fault Localization - Demo Script"
echo "=========================================="

# Build and start
echo "Building Docker image..."
docker compose build

echo "Starting services..."
docker compose up -d

# Wait for health
echo "Waiting for service to be healthy..."
for i in {1..30}; do
    if curl -s http://localhost:5000/health > /dev/null 2>&1; then
        echo "Service is healthy!"
        break
    fi
    sleep 2
    if [ $i -eq 30 ]; then
        echo "Service failed to start"
        docker compose logs
        exit 1
    fi
done

echo ""
echo "=========================================="
echo "DEMO READY - Open http://localhost:5000"
echo "=========================================="
echo ""
echo "Demo steps:"
echo "1. Click 'Simulator' tab"
echo "2. Inject a span fault: Upstream=P-000005, Downstream=P-000006, DT=D-0001, Feeder=F-07-01"
echo "3. Click 'Inject Fault' - watch ticket appear in Tickets tab"
echo "4. Click 'Inject Repair' with same Fault ID"
echo "5. Watch ticket auto-verify and close (telemetry verification)"
echo "6. Try injecting a scheduled outage, then a fault during it"
echo ""
echo "API endpoints for evaluators:"
echo "  GET  /api/tickets          - List all tickets"
echo "  GET  /api/poles            - All pole states for map"
echo "  GET  /api/dts              - DT summaries"
echo "  POST /api/sim/fault/span   - Inject span fault"
echo "  POST /api/sim/repair       - Inject repair"
echo "  POST /api/sim/outage       - Add scheduled outage"
echo ""
echo "Press Ctrl+C to stop demo"
echo "=========================================="

# Follow logs
docker compose logs -f