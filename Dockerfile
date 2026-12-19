FROM scratch AS wheelhouse
COPY docker/wheels/ /wheels/

FROM python:3.13-slim-bookworm AS runtime

ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    DB_BACKEND=sqlite AZURE_CONFIG_DIR=/home/demo/.azure \
    AZURE_CORE_COLLECT_TELEMETRY=no
WORKDIR /app

# Azure CLI remains available for local demos; hosted demos can use managed identity.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
    && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc \
       | gpg --dearmor -o /usr/share/keyrings/microsoft.gpg \
    && echo "deb [arch=amd64,arm64 signed-by=/usr/share/keyrings/microsoft.gpg] https://packages.microsoft.com/repos/azure-cli/ bookworm main" \
       > /etc/apt/sources.list.d/azure-cli.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends azure-cli \
    && rm -rf /var/lib/apt/lists/*

COPY docker/requirements.txt /app/docker/requirements.txt
ARG OFFLINE_WHEELS=0
RUN --mount=type=bind,from=wheelhouse,source=/wheels,target=/wheels \
    if [ "$OFFLINE_WHEELS" = "1" ]; then \
      pip install --no-cache-dir --no-index --find-links=/wheels -r /app/docker/requirements.txt; \
    else \
      pip install --no-cache-dir -r /app/docker/requirements.txt; \
    fi \
    && pip check
COPY src /app/src
COPY scripts/container_demo.py /app/scripts/container_demo.py
# MCP stdio children filter PYTHONPATH; register imports for every interpreter.
RUN python -c "import site; from pathlib import Path; (Path(site.getsitepackages()[0]) / 'midtown.pth').write_text('/app/src\n', encoding='utf-8')" \
    && useradd --create-home --uid 10001 demo \
    && mkdir -p /state /evidence /home/demo/.azure \
    && chown -R demo:demo /state /evidence /home/demo/.azure \
    && ln -s /state/bank.db /app/src/bank/midtownbank.db \
    && ln -s /state /app/logs
USER demo
EXPOSE 8501
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=6 \
    CMD ["python", "/app/scripts/container_demo.py", "health"]
ENTRYPOINT ["python", "/app/scripts/container_demo.py"]

FROM runtime AS baseline
ENV DEMO_VARIANT=baseline
CMD ["serve"]

FROM runtime AS hardened
ENV DEMO_VARIANT=hardened
CMD ["serve"]
