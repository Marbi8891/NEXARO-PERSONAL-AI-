# Imagen del sandbox de código (ADR-0041). Solo la usa nexaro-runner: nunca se publica ni tiene red.
# Construcción (una vez, y al cambiar versiones):
#   docker build -t nexaro-sandbox-python:1 infrastructure/sandbox
# Misma base que el backend, fijada por digest. pytest y ruff fijados por versión (Dependabot).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /opt/nexaro/requirements.txt
RUN pip install --no-cache-dir -r /opt/nexaro/requirements.txt
# Sin pip dentro del sandbox: el código evaluado no puede instalar nada (tampoco tiene red).
RUN python -m pip uninstall -y pip

COPY run.py /opt/nexaro/run.py
RUN chmod 0444 /opt/nexaro/run.py

# Sin privilegios: el runner además fuerza 65534:65534 (nobody) al crear cada contenedor.
USER 65534:65534
WORKDIR /tmp
CMD ["python", "-I", "-B", "/opt/nexaro/run.py"]
