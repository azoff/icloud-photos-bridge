FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd --uid 1000 --create-home app \
 && install -d -o 1000 -g 1000 -m 700 /state
COPY icloud_uploader ./icloud_uploader
USER 1000
ENV PYTHONUNBUFFERED=1 STATE_DIR=/state
VOLUME /state
# Healthy while the service loop keeps writing its heartbeat.
HEALTHCHECK --interval=5m --start-period=10m CMD python -c "import os,sys,time; sys.exit(time.time()-os.path.getmtime('/state/heartbeat') > 3*int(os.environ.get('POLL_SECONDS','300'))+600)"
ENTRYPOINT ["python", "-m", "icloud_uploader"]
CMD ["run"]
