# KSPDB Fault Localization System
FROM python:3.11-slim

WORKDIR /app

# Install curl for healthcheck (no gcc/libpq-dev needed — no native extensions)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Create data directory and generate seed data (explicit output path)
RUN mkdir -p /app/data && python generate_network.py /app/data

# Expose port
EXPOSE 5000

# Run the FastAPI app — uvicorn imports api_fastapi and finds the module-level `app`
CMD ["uvicorn", "api_fastapi:app", "--host", "0.0.0.0", "--port", "5000"]