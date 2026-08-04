# Deployment Guide

## Prerequisites

- **Docker** 20.10+ and **Docker Compose** 2.0+
- **OR** Python 3.11+ with pip (for local development)
- 2 GB RAM minimum
- Port 5000 available

## Quick Start (Docker - Recommended)

```bash
# 1. Clone repository
git clone <repository-url>
cd kspdb

# 2. Build and start
docker compose up -d

# 3. Wait for health check (10-15 seconds)
# Check status:
docker compose ps
docker compose logs -f kspdb

# 4. Open in browser
open http://localhost:5000
```

## Quick Start (Local Python)

```bash
# 1. Clone
git clone <repository-url>
cd kspdb

# 2. Install dependencies
python -m pip install -r requirements.txt

# 3. Generate seed data
mkdir -p ./data
python generate_network.py ./data

# 4. Run server
python api_fastapi.py ./data

# 5. Open browser
open http://localhost:5000
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DATA_DIR` | `./data` (local) or `/app/data` (Docker) | Directory for CSV/JSON seed data |
| `LOG_LEVEL` | `info` | Log level (debug, info, warning, error) |
| `PORT` | `5000` | HTTP port |

See `.env.example` for reference.

## Docker Deployment Details

### Build
```bash
docker compose build
```

### Start
```bash
docker compose up -d
```

### Stop
```bash
docker compose down
```

### View Logs
```bash
docker compose logs -f kspdb
```

### Health Check
The container includes a health check hitting `/health` every 30s.
```bash
docker compose ps
# Should show "healthy" status
```

### Data Persistence
The `./data` directory is mounted as a volume, so generated CSVs persist across container restarts.

```yaml
volumes:
  - ./data:/app/data
```

## Production Deployment Notes

### For Public URL (Required by Brief)

#### Option A: Fly.io (Free Tier)
```bash
fly launch --name kspdb-demo --region ord
fly deploy
# Adds TLS, custom domain, auto-scaling
```

#### Option B: Render (Free Tier)
```bash
# Connect GitHub repo, select "Web Service"
# Build: docker compose build
# Start: docker compose up
```

#### Option C: Railway
```bash
railway login
railway init
railway up
```

#### Option D: VPS + Nginx + TLS
```bash
# On server:
docker compose up -d

# Nginx config:
server {
    listen 80;
    server_name your-domain.com;
    location / {
        proxy_pass http://localhost:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
# certbot --nginx -d your-domain.com
```

### Cold Start Warning
Free tiers may cold-start after inactivity. First request may take 10-30s.
The brief says: *"say so in the README so we wait rather than assume it is broken."*

## Troubleshooting

### Port 5000 Already in Use
```bash
# Find and kill
lsof -i :5000
kill -9 <PID>

# Or change port in docker-compose.yml and .env
ports:
  - "5001:5000"
```

### Container Exits Immediately
```bash
docker compose logs kspdb
# Check for:
# - Missing ground_truth.json (run generate_network.py first)
# - Import errors (pip install -r requirements.txt)
# - Port binding issues
```

### Health Check Failing
```bash
# Test manually:
curl http://localhost:5000/health
# Should return {"status":"ok","time":"..."}

# If 500 error:
docker compose logs kspdb --tail 50
```

### "Address Already in Use" on Port 5000
```bash
# Multiple containers on same port - clean up:
docker compose down
docker ps -a | grep 5000
docker rm -f <container_ids>

# Or check host processes:
netstat -tulpn | grep 5000
```

### Data Directory Issues
```bash
# Permission denied on ./data:
sudo chown -R $USER:$USER ./data
chmod -R 755 ./data

# In Docker, volume mount permissions:
volumes:
  - ./data:/app/data:rw
```

### ModuleNotFoundError (Local Python)
```bash
# Ensure virtual environment:
python -m venv venv
source venv/bin/activate  # Linux/Mac
venv\Scripts\activate     # Windows
pip install -r requirements.txt
```

### WebSocket / Proxy Issues (If Using WebSockets)
Not applicable - this system uses polling (15s interval). No WebSocket upgrades needed.

### ARM vs x86 Image Problems
```bash
# On Apple Silicon (M1/M2/M3):
docker build --platform linux/amd64 -t kspdb .
# Or use docker compose with platform override:
services:
  kspdb:
    platform: linux/amd64
```

### Memory Limits on Free Tiers
Free tiers often limit to 512MB-1GB. This app uses ~200MB.
```yaml
# In docker-compose.yml if needed:
deploy:
  resources:
    limits:
      memory: 512M
```

### CORS Issues
Currently CORS is open (`*`) for demo. For production:
```python
# In create_fastapi_app():
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://your-domain.com"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

### Verify Deployment Works (Self-Check)

```bash
# 1. Health
curl https://your-domain.com/health

# 2. API
curl https://your-domain.com/api/tickets
curl https://your-domain.com/api/poles | jq 'length'

# 3. UI
open https://your-domain.com

# 4. Simulator
curl -X POST https://your-domain.com/api/sim/fault/span \
  -H "Content-Type: application/json" \
  -d '{"upstream_pole":"P-000005","downstream_pole":"P-000006","dt_id":"D-0001","feeder_id":"F-07-01"}'

# 5. Check ticket created
curl https://your-domain.com/api/tickets
```

## Resetting to Clean State

### Docker
```bash
docker compose down -v  # Removes volumes
docker compose up -d    # Fresh start
```

### Local
```bash
rm -rf ./data
mkdir ./data
python generate_network.py ./data
python api_fastapi.py ./data
```

## Monitoring (Optional)

For production, add:
- Prometheus metrics endpoint (`/metrics`)
- Grafana dashboard
- Alerting on: ticket count > threshold, auto-verify failures, ingest rate drop

## Backup Strategy

Data is ephemeral (in-memory state). For persistence:
- Add PostgreSQL + SQLAlchemy
- Periodic snapshot of tickets + pole states
- Backup CSV/JSON seed data (version controlled)