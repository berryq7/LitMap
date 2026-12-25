FROM python:3.11-slim

WORKDIR /app

# Install dependencies first (better layer caching)
COPY server/requirements.txt ./server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt

# Copy the app source (web/ + server/); .env and *.db are excluded by .dockerignore
COPY server ./server
COPY web ./web

# Build the single-file frontend bundle (LitMap.html) that the server serves
RUN python3 web/build.py

# SQLite database lives on a mounted volume (mount a volume at /data)
ENV LITMAP_DB_PATH=/data/litmap.db
RUN mkdir -p /data

EXPOSE 8000

# PORT defaults to 8000 locally; PaaS platforms (Railway/Render/Fly) inject $PORT
CMD ["sh", "-c", "uvicorn server.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
