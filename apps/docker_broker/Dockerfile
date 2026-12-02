FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.115,<1" "uvicorn[standard]>=0.30,<1" "httpx>=0.27,<1"
COPY apps/docker_broker/nexaro_docker_broker /app/nexaro_docker_broker
USER 0:0
EXPOSE 8101
CMD ["uvicorn", "nexaro_docker_broker.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8101"]
