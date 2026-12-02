FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.115,<1" "uvicorn[standard]>=0.30,<1" "httpx>=0.27,<1"
COPY main.py /app/main.py
USER 65532:65532
EXPOSE 8101
CMD ["uvicorn", "main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8101"]
