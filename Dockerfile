# J.A.R.V.I.S. server + web dashboard in one container.
#   docker compose up --build        ->  open http://localhost:8000
# The full desktop experience (voice, camera, Windows PC control, local GPU brain) needs the native Windows
# install (SETUP JARVIS.bat). In Docker you get the server, dashboard, Claude brain, memory, notes, tasks,
# routines, and phone (ADB over Wi-Fi) / Sony TV (network) control.
# Same Python as the Windows install (the code uses 3.12+ f-string syntax)
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JARVIS_HOST=0.0.0.0 \
    JARVIS_PORT=8000 \
    JARVIS_NO_BROWSER=1 \
    JARVIS_DOCKER=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends adb ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-docker.txt .
RUN pip install --no-cache-dir -r requirements-docker.txt

# Windows-API stand-ins so Windows-only modules import cleanly on Linux (see docker/sitecustomize.py)
COPY docker/sitecustomize.py /tmp/sitecustomize.py
RUN cp /tmp/sitecustomize.py "$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')/sitecustomize.py"

COPY . .
RUN mkdir -p data brain

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s \
  CMD curl -fsS http://localhost:8000/ >/dev/null || exit 1

CMD ["python", "server.py"]
