# homeSec — Troubleshooting

Every issue in here was hit while building this system for real. Each entry has the symptom,
the cause, and the fix.

---

## RTSP: `method DESCRIBE failed: 404 Not Found`

**Symptom:** Frigate logs repeat `Error opening input file rtsp://127.0.0.1:8554/CAMERA_sub`
and cameras never come online.

**Most common cause — missing port.** The RTSP URL omitted `:554`. Add it explicitly to
**every** go2rtc source URL:
```yaml
- rtsp://RTSP_USER:RTSP_PASS@CAMERA_1_IP:554/ch0
```
This single fix resolves most `404 / DESCRIBE` errors.

**Other causes to check, in order:**
1. **Stream name mismatch** — the names under `go2rtc: streams:` must match *exactly* what
   the `cameras:` inputs request (including the `_sub` suffix). Renaming a camera without
   renaming its go2rtc streams breaks this.
2. **Camera IP changed** — see "Cameras stop working after a reboot" below.
3. **Wrong RTSP credentials** — verify against the camera (below).
4. **Sub stream not enabled** — some cameras ship with the second stream (`/ch1`) disabled;
   enable it in the camera's web UI.

**Direct-to-camera fallback** (bypasses go2rtc entirely — useful to isolate whether go2rtc
is the problem):
```yaml
cameras:
  CAMERA_1_NAME:
    ffmpeg:
      inputs:
        - path: rtsp://RTSP_USER:RTSP_PASS@CAMERA_1_IP:554/ch0
          input_args: preset-rtsp-generic     # direct-camera preset, forces TCP
          roles: [record]
        - path: rtsp://RTSP_USER:RTSP_PASS@CAMERA_1_IP:554/ch1
          input_args: preset-rtsp-generic
          roles: [detect]
```
(Comment out the `go2rtc:` block if you go direct — but note you lose go2rtc's low-latency
live view for a future dashboard.)

---

## VLC won't play the stream (but the camera works)

**Cause:** VLC defaults to RTSP-over-**UDP**, which many cameras/networks drop. It is **not**
a reliable test.

**Fix / better test:** force TCP. In VLC: *Preferences → Input/Codecs → Live555 transport →
RTP over RTSP (TCP)*. Or just use ffprobe, which is what actually matches Frigate:
```bash
ffprobe -rtsp_transport tcp "rtsp://RTSP_USER:RTSP_PASS@CAMERA_1_IP:554/ch1"
```
If the camera's web UI shows video, the camera is fine — trust ffprobe/TCP, not VLC.

---

## Checking a thingino camera's RTSP credentials

The camera has **two separate logins**: the `root` login (SSH/web UI) and the **RTSP**
credentials. To read the RTSP creds, SSH into the camera (from the NVR if your laptop is
isolated from the camera VLAN):
```bash
ssh root@CAMERA_1_IP
grep -iE "username|password" /etc/prudynt.cfg     # prudynt is thingino's RTSP server
```
Make your Frigate config match exactly. **URL-encode** any special characters (`@ : / # ?`)
in the password, or set a plain alphanumeric RTSP password on the camera to avoid the hassle.

---

## Cameras stop working after a reboot / power outage

**Cause:** the cameras got **new DHCP IPs**, so the IPs in `frigate/config.yml` are now stale.

**Fix:** set **DHCP reservations** for every camera (bind MAC → fixed IP) in your router, and
update the config to the correct IPs. Do this once and it never recurs. The NVR should also
have a reservation.

---

## Locked out after a network change (netplan)

**Symptom:** you edited netplan, ran `sudo netplan apply`, and lost SSH — and even Tailscale
is unreachable.

**Cause:** `netplan apply` commits immediately with no undo, and you cut off the interface
you were connected through (or turned off the WiFi radio you were using).

**Recovery:** the machine is fine — get a shell back via **physical console** (monitor +
keyboard). Then:
```bash
sudo rfkill unblock wifi
ip -br l                                  # find your ethernet interface name
sudo mkdir -p /root/netplan-backup
sudo mv /etc/netplan/*.yaml /root/netplan-backup/
# write ONE clean file (replace enp1s0 with your interface):
ETH=enp1s0
sudo tee /etc/netplan/50-cloud-init.yaml >/dev/null <<EOF
network:
  version: 2
  ethernets:
    $ETH:
      dhcp4: true
EOF
sudo chmod 600 /etc/netplan/50-cloud-init.yaml
sudo netplan apply
ip -br a                                   # confirm you got an IP
```

**Prevent it:** for remote network changes, **always** `sudo netplan try` (auto-reverts in
120 s) instead of `apply`.

---

## Dual-homing the NVR (isolate cameras *and* serve the main LAN)

Consumer-router VLAN isolation is bidirectional, so if the NVR is on your main LAN it can't
reach an isolated camera VLAN. Two options:

- **Simplest:** put the NVR **on the camera VLAN** (wired) and reach everything via Tailscale.
- **Dual-home:** give the NVR a foot on each network — Ethernet on the camera VLAN, WiFi on
  the main LAN. Configure the camera-side interface with `use-routes: false` (so it doesn't
  grab a default route) and add `DOCKER-USER` iptables DROP rules between the two interfaces
  so the NVR can't be used to bridge cameras onto your LAN.

---

## Notifier crashes: `UnicodeEncodeError: 'latin-1' codec can't encode…`

**Cause:** HTTP headers are Latin-1 only. A non-ASCII character (em dash `—`, emoji, accented
letter) in the notification **Title/Message** crashes `requests` as it sends.

**Fix:** keep notification titles/messages **ASCII**. Use a plain hyphen `-`, not `—`. Emojis
come from ntfy **Tags** shortcodes (e.g. `rotating_light`), which are ASCII. The bundled
`notify.py` already catches all send errors so one bad message can't crash the listener.

---

## Getting notification spam

**Cause:** with continuous detection, every event fires a push.

**Fix:** the bundled bridge has a per-camera-per-label cooldown. Raise `COOLDOWN_SECONDS` in
`docker-compose.yml` (e.g. `300` for 5 minutes) and `docker compose up -d notifier`.

---

## iPhone gets no notifications in the background

**Cause:** Apple requires APNs; a fully self-hosted ntfy can't wake iOS on its own.

**Fix:** uncomment `upstream-base-url: "https://ntfy.sh"` in `ntfy/server.yml`. It relays only
a content-free wake signal (no image/text through the cloud). Android needs nothing.

---

## Editing the notifier without rebuilding

`notify.py` is live-mounted into the container. Edit it and just:
```bash
docker compose restart notifier
```
No `--build` needed for script changes.

---

## Recordings filling the wrong disk

**Cause:** Frigate started before the external drive mounted (cold boot race), so it wrote to
the empty `/mnt/frigate` on the OS disk.

**Fix:** the `systemctl edit docker.service` drop-in in SETUP step 2 (`After=mnt-frigate.mount`)
makes Docker wait for the drive. Also confirm the drive is in `/etc/fstab` with `nofail`.
