# plasma-asus-monitor-support

A simple **PyQt6** desktop app for **KDE Plasma** that controls **ASUS ROG monitor**
settings over **DDC/CI**, using [`ddcutil`](https://www.ddcutil.com/) as the backend.
Adjust image settings, GameVisual modes, GamePlus overlays, and OLED-care options —
per monitor — from your desktop instead of the monitor's joystick.

It talks to the monitor the same way ASUS's own *DisplayWidgetCenter* does on Windows
(over standard DDC/CI), but natively on Linux.

---

> ### ℹ️ First run says "no monitors found"?
> This is almost always because the **`i2c-dev` kernel module isn't loaded yet** — common
> on a fresh PC. Your monitor still displays fine (that's the GPU), but DDC/CI control needs
> `/dev/i2c-*`. Fix it with:
> ```bash
> sudo modprobe i2c-dev
> echo i2c-dev | sudo tee /etc/modules-load.d/i2c-dev.conf   # load it on every boot
> sudo usermod -aG i2c "$USER"                               # then log out / back in
> ```
> Then press **Retry detection** in the app (or restart it). See *Installation* below for the
> full setup. Also make sure **DDC/CI is enabled in the monitor's OSD**.

---

> # ❗ USE AT YOUR OWN RISK
> **This software talks directly to your monitor hardware over DDC/CI. It is
> provided "as is", with NO WARRANTY of any kind. The author is NOT responsible
> for any damage, data loss, misconfiguration, or other problems that may result
> from using it. By using this software you accept full responsibility.**

---

## What it does

Detects connected **ASUS** monitors (DisplayPort / HDMI / USB-C DP-Alt) and gives each
one its own set of sub-tabs:

- **System** — Power Saving, Input Source, DisplayPort Stream, OSD Language, Power Mode,
  Audio Mute, Audio Volume.
- **Color** — Colour Temperature, RGB Gain (R/G/B, when Colour Temperature = User),
  Gamma, Colour Saturation, 6-axis Saturation (R/Y/G/C/B/M).
- **GameVisual** — Brightness, Contrast, VividPixel (Sharpness), GameVisual mode,
  Shadow Boost, Blue Light Filter, TraceFree (Overdrive), Black Level, ELMB (Motion Sync),
  Uniform Brightness.
- **GamePlus** — Crosshair (static + dynamic), GamePlus Timer, FPS Counter.
- **OLED Care** (OLED models) — Screen Move, Pixel Cleaning Reminder, Screen Dimming,
  Logo Detection, Outer Dimming, Neo Proximity Sensor + Screen Off, and a **Start
  Pixel Cleaning** button.
- **HDR** — HDR Mode (Gaming / Cinema / Console / DisplayHDR 400 True Black) and
  Adjustable HDR. Greyed out with a note when HDR isn't currently enabled.
- **Lighting Effects** — Aura Sync, Lighting Effect (Off / Rainbow / Color Cycle /
  Static / Breathing / Strobing) and Colour (for the static-colour effects).

It also does **set-then-verify** (every change is read back to confirm it applied),
per-GameVisual-mode and cross-control **gating** (options a mode/state locks are greyed
out, matching the OSD), optional slider **range calibration**, custom **input labels**,
a **Factory reset** button, and a **system tray**.

Non-ASUS monitors are detected but shown as *unsupported* (left untouched).

## How it detects features (important)

Unlike some monitors, **ASUS panels reject the DDC/CI "capabilities string"**, so the
app cannot auto-learn the feature list from the monitor. Instead it **probes a known
list of ASUS VCP codes** and shows the ones the monitor answers, reading live value
ranges where possible. Feature *presence* and slider *ranges* are detected dynamically;
the enum *labels* (mode names, crosshair styles, etc.) come from reverse-engineering.

## Requirements

| Requirement | Notes |
|---|---|
| **OS** | Linux with **KDE Plasma** (Wayland recommended). |
| **[ddcutil](https://www.ddcutil.com/)** | 2.x, usable **without `sudo`**. |
| **Python** | 3.10+ |
| **PyQt6** | distro package or `pip`. |
| **An ASUS monitor** | on DisplayPort, HDMI, or USB-C (DP-Alt), connected **directly** to the GPU. |

**Not supported:** laptop internal panels (no DDC/CI), MST daisy-chains, docking hubs,
DisplayLink adapters.

## Installation

### 1. Install ddcutil
```bash
# Gentoo:  sudo emerge -av app-misc/ddcutil
# Arch:    sudo pacman -S ddcutil
# Debian/Ubuntu: sudo apt install ddcutil
# Fedora:  sudo dnf install ddcutil
```

### 2. Give your user DDC/CI access (no sudo)
```bash
sudo modprobe i2c-dev
echo i2c-dev | sudo tee /etc/modules-load.d/i2c-dev.conf
sudo usermod -aG i2c "$USER"      # then log out / back in
ddcutil detect                    # should list your monitor, without sudo
```
If your monitor isn't listed, enable **DDC/CI in its OSD menu**.

### 3. Install PyQt6
```bash
# Gentoo:  sudo emerge -av dev-python/PyQt6
# Arch:    sudo pacman -S python-pyqt6
# or:      pip install -r requirements.txt
```

### 4. Run
```bash
python3 main.py
```

Desktop integration (icon + launcher) is described in [`INSTALL.md`](INSTALL.md).

## Tested monitors

| Model | Panel | Connection | Notes |
|---|---|---|---|
| ASUS **ROG Strix XG27AQDMGR** | WOLED, QHD | HDMI + DisplayPort | Full reference model — every feature traced/verified live. |

Other ASUS **ROG XG / PG** monitors should detect and control the common numeric/enum
features, but enum labels are derived from the XG27AQDMGR and may differ on other models
(see Limitations). See [`TESTED-MONITORS.md`](TESTED-MONITORS.md).

## ⚠️ Limitations & known quirks

- **Early software; may contain bugs.**
- **OSD-only features can't be controlled over DDC.** On this monitor, confirmed OSD-only
  (traced live): **GamePlus Sniper**, **Stopwatch**, **Clear Pixel Edge**, **Aspect Control**,
  **DSC**, **Display Color Space** (sRGB/DCI-P3/Wide Gamut), **Dynamic Brightness Boost**,
  **OLED Anti-Flicker**, and **USB Hub during standby**. ASUS's own Windows app
  (DisplayWidgetCenter) controls the monitor over the **same DDC/CI channel** we do (not USB),
  so it can't drive these over DDC either. (Some — e.g. Aspect Control — *are* DDC features on
  other ASUS models, but this panel's firmware doesn't implement them.)
- **Read-only info not exposed over DDC:** OLED Time Track (usage hours) and Pixel Clean
  Times (count) aren't DDC-readable on this panel, so they aren't shown.
- **Changing DisplayPort Stream reboots the monitor** (link re-negotiation) — the app
  warns first, and the control is greyed out on HDMI inputs. **Some HDR Mode changes**
  (to/from DisplayHDR 400 True Black) also re-initialise the panel; the app writes those
  without an immediate read-back and re-verifies once the monitor returns.
- **Cross-model:** feature *presence* is probed dynamically, but enum labels (GameVisual
  modes, crosshair designs, OLED-care options) are from the XG27AQDMGR. On other ROG
  models some labels may be wrong or options may be offered that the panel lacks. Robust
  multi-model support needs per-model profiles (planned).
- Features KDE Plasma handles natively — **HDR enable, VRR/Adaptive-Sync**, resolution,
  refresh rate, rotation — are intentionally **out of scope**. (The ASUS *HDR mode*
  selection, which is distinct from HDR enable, **is** supported on the HDR tab; it's only
  adjustable while HDR is enabled in Plasma.)

## Roadmap

The DDC control surface of the reference monitor is fully covered. Remaining work is
breadth: **per-model profiles** for wider ROG XG/PG coverage, and optional extras
(GamePlus Icon Position). See [`ROADMAP.md`](ROADMAP.md).

## Contributing / reporting

To help add a monitor, two **read-only** helper scripts are included (neither writes to the
monitor — the only changes are the ones *you* make in the OSD):

- **`./asus-probe.sh`** — captures your monitor's identity, capability string, and full VCP
  code range to a timestamped `.txt`. Run it (ideally over **DisplayPort** — ASUS panels
  answer the capability string there but reject it on HDMI) and send the file back.
- **`./asus-diff.sh`** — a toggle-diff tracer for mapping each feature's opcode/values. Run
  **`./asus-diff.sh --guide`** for a step-by-step checklist: you set a value in the OSD, run a
  labelled snapshot, and the printed diff is the opcode + value for that setting.

Because ASUS rejects the capabilities string over HDMI, adding a model reliably still needs
this **hands-on tracing** — a feature can't be safely added without it. Also include your
model and `ddcutil detect` output.

## Development note

Most of this project was written with **heavy assistance from Claude** (Anthropic),
reverse-engineered from ASUS DisplayWidgetCenter and **verified against real hardware**
where possible. As with any hardware-touching software, it may still contain bugs — see
the risk notice above.

## License

No license chosen yet — add a `LICENSE` file before publishing. Provided **as-is, without
warranty**.
