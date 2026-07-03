# homeSec — Detailed Setup Guide

This is the full, explained build. It assumes you're comfortable in a Linux terminal but
explains the *why* behind each decision so you can adapt it. Work through it in order —
each step builds on the last.

**The six phases:**
1. [Flash the cameras with open firmware](#1-flash-the-cameras-thingino)
2. [Prepare the NVR: Ubuntu Server + Docker](#2-prepare-the-nvr)
3. [Segment the network (isolate the cameras)](#3-segment-the-network)
4. [Run Frigate (detection + event-only recording)](#4-run-frigate)
5. [Push notifications (MQTT → ntfy)](#5-push-notifications)
6. [Secure remote access (Tailscale)](#6-secure-remote-access)

Replace every `UPPERCASE_MARKER` with your value as you go (see the README's
Configuration table).

---

## 1. Flash the cameras (thingino)

**Why:** Off-the-shelf cameras phone home to a vendor cloud. [thingino](https://thingino.com/)
is open-source firmware for Ingenic-SoC IP cameras that **replaces the stock OS entirely** —
native RTSP, a local web UI, no account, no cloud. It's the only option that fully delivers
"nothing leaves my network."

**Steps (per camera):**
1. Confirm your camera is on the [thingino supported list](https://github.com/themactep/thingino-firmware/blob/master/docs/supported_hardware.md).
2. Write the thingino SD-card installer image to a microSD card (128 MB+), using Raspberry Pi Imager / balenaEtcher / Rufus.
3. Power **off** the camera, insert the card, power **on**. Use a solid power supply — a brownout mid-flash can brick it.
4. Wait ~3–4 min. The installer **backs up your factory firmware** to `combined_backup.bin` on the card, then writes thingino.
5. **🔑 Copy `combined_backup.bin` off the card immediately** and label it per-camera. It's unique per device and your only way back to stock. This is the single most important step.
6. Connect to the `THINGINO-XXXX` WiFi it broadcasts, browse to `http://172.16.0.1/`, and provision it onto your **2.4 GHz** WiFi (these cameras are 2.4 GHz only).
7. Log in (default user `root`, the single password you set) and **change the RTSP credentials** (they default to `thingino/thingino`).
8. Update to the latest firmware: web UI **Tools → Flash Operations**, or `sysupgrade -f` over SSH.

**Success check:** the RTSP stream plays. Test with **ffprobe forcing TCP** (more reliable
than VLC's UDP default):
```bash
ffprobe -rtsp_transport tcp "rtsp://RTSP_USER:RTSP_PASS@CAMERA_1_IP:554/ch0"
```
You should see `Stream #0`. Each camera exposes `/ch0` (main) and `/ch1` (sub) — we'll use
the sub stream for cheap AI detection and the main stream for high-quality recording.

> **Do one camera fully before the others.** Prove the whole pipeline on one before repeating.

---

## 2. Prepare the NVR

Install **Ubuntu Server LTS** (headless) on your mini PC.

**BIOS — the appliance-critical setting:** set **"Restore on AC Power Loss → Power On."**
A security NVR must reboot itself after an outage. Also enable virtualization (SVM/VT-x).

**During install:** install onto the internal SSD, **unplug any external drive** so you
can't target it, and **✅ check "Install OpenSSH server"** so you can go headless.

**After first boot (over SSH):**
```bash
sudo apt update && sudo apt upgrade -y
sudo hostnamectl set-hostname homesec-nvr
sudo timedatectl set-timezone YOUR_TIMEZONE       # correct timestamps on events

# Docker Engine (official repo) + AMD VAAPI decode drivers
sudo apt install -y ca-certificates curl mesa-va-drivers vainfo
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

sudo usermod -aG docker,render,video $USER    # docker access + iGPU access
sudo systemctl enable --now docker
# log out and back in for the group changes to apply
```

**Verify** (after re-login):
```bash
docker run hello-world           # Docker works without sudo
vainfo                           # lists VAProfileH264 / VAProfileHEVC → iGPU decode works
```
`vainfo` showing H264/HEVC decode profiles is what makes Frigate offload video decoding to
the iGPU instead of pegging the CPU.

**Mount the external recording drive** (event-only recording is small, but headroom is nice):
```bash
lsblk -f                         # identify the drive (e.g. /dev/sda) — NOT your OS disk!
sudo wipefs -a /dev/sdX
sudo parted /dev/sdX --script mklabel gpt
sudo parted /dev/sdX --script mkpart primary ext4 0% 100%
sudo mkfs.ext4 -L frigate /dev/sdX1
sudo mkdir -p /mnt/frigate
sudo blkid /dev/sdX1             # copy the NEW UUID
echo 'UUID=<uuid>  /mnt/frigate  ext4  defaults,nofail  0  2' | sudo tee -a /etc/fstab
sudo mount -a && df -h /mnt/frigate
```
`nofail` keeps the box booting if the drive is ever unplugged; the UUID keeps the mount
stable across reboots.

**Make Docker wait for the drive** (prevents recordings landing on the SSD after a cold boot):
```bash
sudo systemctl edit docker.service
# add:
#   [Unit]
#   Wants=mnt-frigate.mount
#   After=mnt-frigate.mount
sudo systemctl daemon-reload
```

**Auto-start after reboot** is handled by `restart: unless-stopped` on every service +
the enabled Docker daemon — **no cron needed.** Power returns → BIOS boots → Docker starts →
containers restart → Frigate resumes.

---

## 3. Segment the network

**Why:** cameras are the least-trusted devices on your network. Put them on an **isolated
VLAN** so that even if one were compromised, it can't reach your personal devices.

**The design (works on prosumer routers):**
- Cameras on their own VLAN/SSID (e.g. `192.168.20.0/24`), **isolated from the main LAN**.
- The NVR sits on the camera VLAN (wired), so Frigate can reach the cameras.
- **Set DHCP reservations** for every camera *and* the NVR so IPs never drift (a moving
  camera IP silently breaks Frigate — see TROUBLESHOOTING).
- You reach the NVR's dashboard/alerts via **Tailscale** (step 6), not the LAN — so the
  camera segment can stay fully walled off.

**Key gotcha on consumer routers:** VLAN "isolation" is usually *bidirectional* — you can't
easily allow "NVR → cameras" while blocking "cameras → everything." The clean answer is to
put the **NVR on the camera VLAN** and reach it via Tailscale. See TROUBLESHOOTING for the
dual-homing alternative if you also need the NVR on your main LAN (e.g. to serve media).

> ⚠️ When changing a remote machine's network config, always use **`sudo netplan try`**
> (auto-reverts in 120 s), never `sudo netplan apply`. This one habit prevents lockouts.

---

## 4. Run Frigate

Frigate is the heart of the system: it pulls the streams, runs AI detection on the CPU
(OpenVINO), decodes video on the iGPU (VAAPI), and records event clips.

1. Put `docker-compose.yml`, `frigate/config.yml`, and `mosquitto/config/mosquitto.conf`
   in place (this repo).
2. Fill in the camera markers in `frigate/config.yml` — **keep the explicit `:554`** on
   every RTSP URL (omitting it causes `404 / DESCRIBE failed`).
3. Start it:
```bash
cd /opt/homesec
docker compose up -d          # first run pulls the Frigate image (~1 GB)
docker compose logs -f frigate
```

**Recording is event-only:** `record.continuous.days: 0` keeps nothing when idle; alerts and
detections keep footage for 30 days. Idle cameras use ~zero storage.

**Verify:** browse to `http://NVR_IP:5000`, see live cameras, walk in front of one, and
watch a detection event with a thumbnail appear under **Explore**. Check storage growth with
`du -sh /mnt/frigate/recordings`.

**Tune for your CPU:** the Frigate UI's **System metrics** page shows inference speed and
CPU%. If the CPU is pegged, lower `detect.fps` or the number of cameras.

---

## 5. Push notifications

Now make your phone buzz. This uses the MQTT broker (Mosquitto) + the ntfy server + the
`notifier` bridge in this repo — all defined in `docker-compose.yml`.

1. Set `TAILSCALE_HOST` in `ntfy/server.yml` (base-url) and `docker-compose.yml`
   (`PUBLIC_FRIGATE_URL`) to your NVR's Tailscale address.
2. Deploy:
```bash
mkdir -p ntfy/cache notifier
docker compose up -d --build
docker compose logs -f notifier      # [mqtt] connected; subscribing to frigate/events
```
3. **Phone:** install the ntfy app, ensure Tailscale is on, and subscribe to
   `http://TAILSCALE_HOST:8080`, topic `homesec-alerts` (or your `NTFY_TOPIC`).
4. **Test:** `curl -d "hello" http://localhost:8080/homesec-alerts` should buzz instantly.
   Then walk past a camera → you get **"Person - Camera Name"** with a snapshot.

**Anti-spam:** a per-camera-per-label cooldown (`COOLDOWN_SECONDS`, default 180) holds
repeat alerts. Detections are still logged; only the push is throttled.

> **📱 iOS:** fully self-hosted ntfy can't wake an iPhone in the background on its own (Apple
> requires APNs). Uncomment `upstream-base-url: "https://ntfy.sh"` in `ntfy/server.yml` to
> relay a content-free wake signal. Android works fully self-hosted out of the box.

---

## 6. Secure remote access

**Why Tailscale:** it builds an encrypted WireGuard mesh between *your own devices* using
only outbound connections — **nothing is exposed to the public internet**, and it works
behind CGNAT. It's also the bridge that lets you view everything while the cameras stay on
their isolated VLAN.

```bash
# on the NVR
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --ssh          # --ssh also gives you SSH-from-anywhere
tailscale ip -4                  # this is your TAILSCALE_HOST
```
In the [Tailscale admin console](https://login.tailscale.com/): **disable key expiry** for
the NVR (so it never needs re-auth) and optionally enable **MagicDNS** (reach it by hostname).

Install Tailscale on your phone, sign in with the same account, and — with WiFi off, on
cellular — browse to `http://TAILSCALE_HOST:5000` (Frigate) or `:8080` (ntfy). If it loads
from outside your home over an encrypted tunnel with zero ports forwarded, you're done.

> 🚫 Never enable Tailscale **Funnel** for these services — that deliberately exposes them
> to the public internet, the opposite of what you want.

---

## You're live

Cameras isolated · AI detection on your own hardware · event-only recording · snapshots to
your phone · secure remote access — **no cloud, no subscriptions, no vendor servers.**

Ideas to extend: add a lightweight FastAPI/HTML dashboard for live views + event playback,
add a self-hosted media server on the same box, or add more cameras (copy a camera block in
`frigate/config.yml`).
