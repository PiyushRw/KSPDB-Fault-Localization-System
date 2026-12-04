# KSPDB Fault Localization System
FROM python:3.11-slim

WORKDIR /app

# Install curl for healthcheck (no gcc/libpq-dev needed — no native extensions)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and test extras
COPY requirements.txt requirements-test.txt .
RUN pip install --no-cache-dir -r requirements.txt -r requirements-test.txt

# Copy application code
COPY . .

# Create data directory and generate seed data (explicit output path)
RUN mkdir -p /app/data && python generate_network.py /app/data

# Expose port
EXPOSE 5000

# Default command runs the test suite; override to run the API.
# uvicorn imports api_fastapi and finds the module-level `app`
CMD ["python", "-m", "unittest", "discover", "-v"]