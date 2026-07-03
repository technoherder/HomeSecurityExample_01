#!/usr/bin/env python3
"""
Frigate -> ntfy notification bridge.

Listens to Frigate's MQTT event stream. When a person or animal is FIRST
detected, it grabs the snapshot from Frigate and pushes a notification (with
the image) to a self-hosted ntfy topic — including the camera name and what
was detected.

All configuration comes from environment variables (set in docker-compose.yml).
Dependencies: paho-mqtt, requests. Everything else is standard library.
"""

import json
import os
import time

import paho.mqtt.client as mqtt
import requests

# --- Configuration (from the environment) ----------------------------------
MQTT_HOST   = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT   = int(os.getenv("MQTT_PORT", "1883"))
FRIGATE_URL = os.getenv("FRIGATE_URL", "http://frigate:5000")   # internal, for snapshots
NTFY_URL    = os.getenv("NTFY_URL", "http://ntfy:80")           # internal, for publishing
NTFY_TOPIC  = os.getenv("NTFY_TOPIC", "homesec-alerts")
PUBLIC_FRIGATE_URL = os.getenv("PUBLIC_FRIGATE_URL", "").strip()  # phone-reachable, optional

# Which object labels should trigger a notification (comma-separated env var).
NOTIFY_LABELS = {s.strip() for s in
                 os.getenv("NOTIFY_LABELS", "person,cat,dog").split(",") if s.strip()}

# Minimum seconds between notifications for the SAME camera+label. Stops a
# lingering person (or a busy scene) from spamming your phone. Tune in compose.
COOLDOWN_SECONDS = int(os.getenv("COOLDOWN_SECONDS", "180"))

# Frigate's MQTT topic carrying tracked-object events.
EVENTS_TOPIC = "frigate/events"

# Remember event IDs we've already notified about so the multiple MQTT updates
# per event don't spam the phone. Bounded so it can't grow forever.
notified_ids = set()

# Last notification time (epoch seconds) per (camera, label), for the cooldown.
last_notified = {}


def get_snapshot(event_id, camera):
    """Return JPEG bytes for this detection, or None.

    Prefers the event's own snapshot (it has the bounding box drawn on it).
    The snapshot can lag a beat behind the 'new' message, so we retry a few
    times, then fall back to the camera's latest frame.
    """
    event_snap = f"{FRIGATE_URL}/api/events/{event_id}/snapshot.jpg"
    for _ in range(5):
        try:
            r = requests.get(event_snap, timeout=5)
            if r.ok and r.content:
                return r.content
        except requests.RequestException:
            pass
        time.sleep(1)

    try:  # fallback: latest frame from the camera
        r = requests.get(f"{FRIGATE_URL}/api/{camera}/latest.jpg", timeout=5)
        if r.ok and r.content:
            return r.content
    except requests.RequestException:
        pass
    return None


def send_notification(camera, label, event_id):
    """Push a notification (with snapshot, if available) to ntfy."""
    nice_camera = camera.replace("_", " ").title()
    nice_label = label.title()

    # People get higher priority and a louder emoji than pets.
    # NOTE: keep titles/messages ASCII — HTTP headers are Latin-1 only, so a
    # fancy em dash (—) or emoji here would crash the send. Use a plain hyphen;
    # the 🚨/🐾 come from the ASCII "Tags" shortcodes below, which ntfy renders.
    if label == "person":
        title, tags, priority = f"Person - {nice_camera}", "rotating_light", "high"
    else:
        title, tags, priority = f"{nice_label} - {nice_camera}", "paw_prints", "default"

    message = f"{nice_label} detected on the {nice_camera} camera."

    headers = {
        "Title": title,
        "Message": message,
        "Priority": priority,
        "Tags": tags,
    }
    # Tapping the notification opens the event in Frigate — only if we were
    # given a phone-reachable Frigate URL.
    if PUBLIC_FRIGATE_URL:
        headers["Click"] = f"{PUBLIC_FRIGATE_URL}/explore?event_id={event_id}"

    snapshot = get_snapshot(event_id, camera)
    try:
        if snapshot:
            # When the body is an image, ntfy shows it inline; the text comes
            # from the headers above. Filename gives the attachment a name.
            headers["Filename"] = "snapshot.jpg"
            requests.put(f"{NTFY_URL}/{NTFY_TOPIC}", data=snapshot,
                         headers=headers, timeout=10)
        else:
            # No image — send a plain text notification instead.
            requests.put(f"{NTFY_URL}/{NTFY_TOPIC}", data=message.encode(),
                         headers=headers, timeout=10)
        print(f"[notify] sent: {title}", flush=True)
    except Exception as e:
        # Catch broadly: a single failed/oddly-encoded notification should be
        # logged, never crash the MQTT listener loop.
        print(f"[notify] FAILED to send notification: {e}", flush=True)


def on_connect(client, userdata, flags, reason_code, properties=None):
    print(f"[mqtt] connected ({reason_code}); subscribing to {EVENTS_TOPIC}", flush=True)
    client.subscribe(EVENTS_TOPIC)


def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload)
    except (ValueError, TypeError):
        return

    # Only act when an object is FIRST detected ("new"); ignore update/end.
    if payload.get("type") != "new":
        return

    obj = payload.get("after") or payload.get("before") or {}
    label, camera, event_id = obj.get("label"), obj.get("camera"), obj.get("id")

    if not (label and camera and event_id):
        return
    if label not in NOTIFY_LABELS:
        return
    if event_id in notified_ids:
        return

    # Bound the memory of seen IDs (old events never re-fire "new", so clearing
    # is safe — it just caps how much we remember).
    if len(notified_ids) > 500:
        notified_ids.clear()
    notified_ids.add(event_id)

    print(f"[event] {label} on {camera} (id={event_id})", flush=True)

    # Cooldown: at most one alert per (camera, label) per COOLDOWN_SECONDS.
    # We still LOG every detection above; we just hold the push notification.
    key = (camera, label)
    now = time.time()
    since = now - last_notified.get(key, 0)
    if since < COOLDOWN_SECONDS:
        print(f"[cooldown] holding {label} on {camera} "
              f"({int(COOLDOWN_SECONDS - since)}s left)", flush=True)
        return
    last_notified[key] = now

    send_notification(camera, label, event_id)


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message

    # The broker may still be starting when we launch — retry until it's up.
    while True:
        try:
            client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
            break
        except OSError as e:
            print(f"[mqtt] broker not ready ({e}); retrying in 5s", flush=True)
            time.sleep(5)

    client.loop_forever()


if __name__ == "__main__":
    main()
