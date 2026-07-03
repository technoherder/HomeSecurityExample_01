# 🏠 homeSec — A Fully Self-Hosted Home Security System

A complete, **100% self-hosted, open-source** home security stack: AI camera detection,
push notifications with snapshots, secure remote access, and event-only recording —
with **no cloud, no subscriptions, and no vendor servers**. Everything runs in Docker on
a single mini PC that you own and control.

> Built and battle-tested end-to-end. Every piece is open source and every config is
> yours to read, understand, and modify.

---

## ✨ What you get

- 🎥 **AI detection** (people, animals, vehicles) via [Frigate NVR](https://frigate.video/) — runs on a cheap x86 mini PC, no Coral required
- 📱 **Instant push notifications** with a snapshot the moment a person/animal is seen, via self-hosted [ntfy](https://ntfy.sh/)
- 🔒 **Secure remote access** from anywhere via [Tailscale](https://tailscale.com/) — **no ports forwarded to the internet**
- 💾 **Event-only recording** — cameras record *only* when something happens, with rolling 30-day retention. Idle cameras use ~zero storage.
- 🧱 **Network-segmented cameras** — the cameras live on an isolated VLAN, walled off from your personal devices and the internet
- 🐳 **One-command deploy** — the whole stack comes up with `docker compose up -d`
- 🚫 **No cloud dependency** — the camera firmware is replaced with open-source [thingino](https://thingino.com/); nothing phones home

---

## 🧩 Architecture

![Architecture Diagram](arch.png)

---

## 🛠️ Reference hardware

The stack is hardware-agnostic, but this is the reference build it was proven on:

| Part | Reference build | Notes |
|---|---|---|
| **NVR** | Mini PC, AMD Ryzen (Vega iGPU), 16 GB RAM | Any x86 box with an iGPU for decode. Intel/NVIDIA work too. |
| **OS** | Ubuntu Server 24.04 LTS | Headless, Docker host |
| **Cameras** | 3× IP cameras on [thingino](https://thingino.com/) firmware | Any RTSP camera works; thingino gives you a cloud-free camera |
| **Storage** | External USB drive for recordings | Event-only recording is small; sized to taste |
| **Router** | Any router with VLAN + a WireGuard/Tailscale-friendly network | For camera segmentation |

---

## 🚀 Quick start

> Full, explained, step-by-step instructions are in **[docs/SETUP.md](docs/SETUP.md)**.
> This is the short version once your OS + Docker + cameras are ready.

```bash
# 1. Clone onto your NVR
git clone https://github.com/technoherder/HomeSecurityExample_01 /opt/homesec
cd /opt/homesec

# 2. Create the runtime folders
mkdir -p ntfy/cache mosquitto/config notifier storage/frigate

# 3. Fill in the markers (see the Configuration table below), then:
docker compose up -d --build

# 4. Watch it come to life
docker compose ps
docker compose logs -f notifier
```

---

## ⚙️ Configuration

Replace these `UPPERCASE_MARKERS` with your values. That's the entire config surface.

| Marker | File(s) | What it is |
|---|---|---|
| `TAILSCALE_HOST` | `docker-compose.yml`, `ntfy/server.yml` | Your NVR's **Tailscale** address — the `100.x.y.z` IP or MagicDNS name. This is how your phone reaches the dashboard, ntfy, and snapshots. |
| `RTSP_USER` | `frigate/config.yml` | Your cameras' RTSP username |
| `RTSP_PASS` | `frigate/config.yml` | Your cameras' RTSP password (URL-encode any `@ : / #`) |
| `CAMERA_1_NAME` | `frigate/config.yml` | Friendly name for camera 1, `lowercase_with_underscores` (e.g. `front_door`) |
| `CAMERA_1_IP` | `frigate/config.yml` | Camera 1's **reserved** IP (set a DHCP reservation!) |
| `CAMERA_2_NAME` / `CAMERA_2_IP` | `frigate/config.yml` | Camera 2 (repeat the pattern for more cameras) |

Optional knobs (already have sensible defaults in `docker-compose.yml`):

| Env var | Default | Meaning |
|---|---|---|
| `NTFY_TOPIC` | `homesec-alerts` | The ntfy topic your phone subscribes to |
| `NOTIFY_LABELS` | `person,cat,dog` | Which detections trigger a push |
| `COOLDOWN_SECONDS` | `180` | Minimum seconds between alerts per camera+label (anti-spam) |

> 🔐 **Don't commit your filled-in configs.** Fork with the markers, fill them in locally.
> Never push real RTSP credentials or your Tailscale address to a public repo.

---

## 📁 Repo structure

```
homesec/
├── docker-compose.yml          # the whole stack — one command
├── frigate/config.yml          # NVR: cameras, detection, event-only recording
├── mosquitto/config/mosquitto.conf   # MQTT broker
├── ntfy/server.yml             # push notification server
├── notifier/
│   ├── Dockerfile
│   └── notify.py               # the MQTT → ntfy bridge (well commented)
└── docs/
    ├── SETUP.md                # detailed, explained, 6-step build guide
    └── TROUBLESHOOTING.md      # every gotcha we hit, and the fix
```

---

## 🧠 How the notification bridge works

`notifier/notify.py` subscribes to Frigate's `frigate/events` MQTT topic. On a **new**
person/animal detection it:
1. pulls the event's snapshot from Frigate's API,
2. pushes a notification (with the image inline) to your ntfy topic,
3. applies a **per-camera-per-label cooldown** so a lingering subject can't spam you.

People get high priority + 🚨; pets get 🐾. It's ~120 lines of commented Python with two
dependencies (`paho-mqtt`, `requests`) — read it, change it, own it.

---

## 🩹 Troubleshooting

Hit a wall? **[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)** covers the real issues
encountered building this: RTSP `404 / DESCRIBE failed`, VLC vs TCP transport, cameras
changing IPs after reboot, VLAN isolation locking you out, `netplan try` vs `apply`,
USB-drive mount races, and the notification header-encoding crash.

---

## 📜 License

MIT — see [LICENSE](LICENSE). Use it, fork it, improve it, share it.

## 🙏 Credits

Stands on the shoulders of these excellent open-source projects:
[Frigate](https://frigate.video/) · [thingino](https://thingino.com/) ·
[ntfy](https://ntfy.sh/) · [Eclipse Mosquitto](https://mosquitto.org/) ·
[Tailscale](https://tailscale.com/) · [go2rtc](https://github.com/AlexxIT/go2rtc)
