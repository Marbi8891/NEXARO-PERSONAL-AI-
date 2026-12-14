# Imagen fijada por digest (misma que se construyó y probó). Política de actualización: cada mes, o
# ante un aviso de seguridad, tomar la nueva con `docker pull python:3.12-slim`, copiar su digest
# aquí, pasar los tests y reconstruir con scripts/rebuild_backend.sh.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app:/app/packages:/app/apps/api

# Parches de seguridad de Debian publicados después de la imagen base (p. ej. zlib1g,
# CVE-2026-85091, mientras el digest de arriba no los incluya).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && if dpkg-query -W -f='${Status}' python3-setuptools 2>/dev/null | grep -q 'install ok installed'; then \
        dpkg-query -W python3-setuptools \
        && apt-get purge -y python3-setuptools; \
    fi \
    && rm -rf /var/lib/apt/lists/*

# 10002: servicio ejecutor de agentes (compose, perfil `agents`). Comparte el grupo 10001 con el
# backend para los workspaces, pero no es el mismo usuario (docs/security/AGENT_EXECUTOR.md).
RUN groupadd --gid 10001 nexaro \
    && useradd --uid 10001 --gid nexaro --create-home nexaro \
    && useradd --uid 10002 --gid nexaro --no-create-home --shell /usr/sbin/nologin nexaro-exec

# boto3 (~70 MB) solo si se van a usar Bedrock/SageMaker: docker build --build-arg INSTALL_AWS=1
ARG INSTALL_AWS=0
# Analizadores del modo AUDIT de la Fábrica (~25 MB), que usa el servicio ejecutor. Sin ellos:
# docker build --build-arg INSTALL_AUDIT=0 (las auditorías fallarán en el análisis).
ARG INSTALL_AUDIT=1
COPY requirements/ requirements/
# pip 26.3.1 incorpora msgpack 1.2.4; evita CVE-2026-114613 en la copia
# vendorizada de pip que incluye la imagen base (pip 26.2.2 llevaba msgpack 1.1.2).
RUN python -m pip install --no-cache-dir --upgrade "pip==26.3.1" "setuptools==84.2.1" \
    && python -m pip install --no-cache-dir -r requirements/base.txt \
    && if [ "$INSTALL_AWS" = "1" ]; then python -m pip install --no-cache-dir -r requirements/aws.txt; fi \
    && if [ "$INSTALL_AUDIT" = "1" ]; then python -m pip install --no-cache-dir -r requirements/audit.txt; fi

COPY packages ./packages
COPY products ./products
COPY apps/api ./apps/api
# La imagen es autosuficiente: en desarrollo, compose.yaml la sustituye por un bind mount de solo lectura.
COPY frontend ./frontend

# El contenedor corre como uid 10001: el código debe ser legible aunque en el host tenga permisos 600.
# /data pertenece a nexaro: Docker copia ese propietario al crear un volumen nuevo (sin esto, en
# una instalación desde cero el volumen sería de root y la base no se podría crear). Un volumen
# con datos no cambia.
# /workspaces (0710: el grupo atraviesa, no lista) y los directorios de los sockets del ejecutor y
# del controller siguen la misma regla: Docker copia propietario y permisos al crear el volumen.
# /state es el estado privado del controller (diario y token): solo root.
RUN chmod -R a+rX /app \
    && mkdir -p /data && chown 10001:10001 /data \
    && mkdir -p /workspaces && chown 10001:10001 /workspaces && chmod 0710 /workspaces \
    && mkdir -p /run/nexaro-executor && chown 10002:10001 /run/nexaro-executor \
    && chmod 0750 /run/nexaro-executor \
    && mkdir -p /run/nexaro-controller /state && chown 0:10001 /run/nexaro-controller /state \
    && chmod 0750 /run/nexaro-controller && chmod 0700 /state

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health/live', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "nexaro_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
