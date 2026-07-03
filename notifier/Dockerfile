# Tiny image for the Frigate -> ntfy notification bridge.
# Just Python + two small libraries. Nothing else.
FROM python:3.12-slim

# paho-mqtt (MQTT client) and requests (HTTP). Pinned to major versions so a
# future breaking release can't silently change the API out from under us.
RUN pip install --no-cache-dir "paho-mqtt>=2.0,<3" "requests>=2.31,<3"

COPY notify.py /notify.py

# -u = unbuffered output so logs show up immediately in `docker compose logs`.
CMD ["python", "-u", "/notify.py"]
