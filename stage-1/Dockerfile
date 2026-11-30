# Every dependency is installed at build time: at run time the only outbound
# network is to the provider endpoints.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY dossier_service ./dossier_service
RUN python -m compileall -q dossier_service

RUN useradd --system --uid 10001 --no-create-home app
USER app

EXPOSE 8080
CMD ["python", "-m", "dossier_service"]
