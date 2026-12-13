# Bus Index web app — serves the static UI + /api/live proxy.
# The recorder and the raw GPS dataset are NOT part of this image; only the
# precomputed index (metric/out/route_index.json) and the web UI ship.
FROM python:3.12-slim

WORKDIR /app

# Install deps first for layer caching.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App code + the only data the server needs.
COPY busawful/ ./busawful/
COPY web/ ./web/
COPY metric/out/route_index.json ./metric/out/route_index.json

# Hosts inject $PORT; __main__ binds 0.0.0.0 when PORT is present.
ENV PORT=8800
EXPOSE 8800

# MTA_BUS_API_KEY must be provided as an environment variable at runtime
# (never baked into the image). Without it, /api/live returns 502 but the
# static Map/Routes/Methods pages still work.
CMD ["python", "-m", "busawful.webapp"]
