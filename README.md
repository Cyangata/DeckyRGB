<p align="center">
  <img src="defaults/assets/logo.png" alt="DeckyRGB icon" width="128" height="128" />
</p>

<h1 align="center">DeckyRGB</h1>

<p align="center">
  A Decky Loader plugin for <strong>SteamOS</strong> and <strong>Bazzite</strong> that brings zero-setup <strong>OpenRGB</strong> hardware lighting control, reactive Steam download progress effects, smooth CPU/GPU thermal lighting, and built-in engine rollback directly into Steam Gaming Mode and Desktop Mode — without ever prompting for <code>sudo</code>.
</p>

<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-1.2.17--beta-59BDE9" />
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green" />
  <img alt="Platforms" src="https://img.shields.io/badge/OS-SteamOS%20%7C%20Bazzite-blue" />
  <img alt="Backend" src="https://img.shields.io/badge/backend-Python%20stdlib-yellow" />
</p>

---

## Overview

Managing RGB hardware (RAM sticks, motherboards, GPUs, LED strips, keyboards, and mice) on Steam Machines, HTPCs, and docked handhelds running **SteamOS** or **Bazzite** normally requires switching to Desktop Mode, installing OpenRGB manually, configuring `udev` and `i2c-dev` rules via terminal, and losing lighting state across suspend or SteamOS updates. **DeckyRGB** automates the entire lifecycle inside Decky Loader:

- Downloads and extracts the official **OpenRGB AppImage** on first launch with live progress reporting — **no `libfuse2` required** and **no `sudo` prompts**.
- Controls every detected RGB device individually (or all at once via **All Devices Sync**) directly from the Quick Access Menu (QAM).
- Links selected devices to **SteamOS downloads and updates**: linked LEDs temporarily override their configured effect (e.g., Rainbow) to display a sky-blue (`#59BDE9`) LED progress bar or smooth continuous sinusoidal breathing, then automatically restore your previous effect once the download pauses or finishes.
- Monitors **CPU**, **GPU**, or **CPU + GPU Average** temperatures natively across AMD, Intel (including Arc Alchemist & Battlemage), and NVIDIA (RTX 2000–5000 via in-process NVML `ctypes`) with silky 25 FPS color transitions and `0 °C` sensor-fault safety blackout.
- Survives everyday Steam Machine / Steam Deck usage: turns LEDs off cleanly before suspend via a `systemd-inhibit` delay lock, restarts OpenRGB and restores lights on wake, recovers devices across cold boots/reboots with `0%` steady-state CPU polling, and works in both **Gaming Mode** and **Desktop Mode**.

---

## How It Works

```mermaid
flowchart LR
    Steam["Steam Client\n(QAM + SteamClient.Downloads)"] --> Frontend["Decky Frontend\n(React / @decky/api)"]
    Frontend <--> Backend["Python Backend\n(main.py + deckyrgb/*)"]

    Backend --> Bash["Auditable Bash Layer\n(hw_bootstrap.sh / engine_ctl.sh / fetch_verify.sh)"]
    Bash -->|"Unprivileged setpriv\n127.0.0.1:6742"| OpenRGB["OpenRGB AppImage\n(Headless --server)"]

    Backend <-->|"Pure-Python TCP SDK\n(<1ms latency)"| OpenRGB
    OpenRGB --> HW["RGB Hardware\n(RAM / Motherboard / GPU / USB Peripherals)"]

    Sensors["Linux /sys/class/hwmon\n+ NVML ctypes + content_log.txt\n+ D-Bus systemd-inhibit"] --> Backend
```

### Core Components

| Module | Responsibility |
| --- | --- |
| `defaults/scripts/hw_bootstrap.sh` | Idempotently generates OpenRGB `udev` rules (`--print-udev-rules` / `--generate-udev-rules`), configures `/etc/udev/rules.d/60-deckyrgb-*.rules` and `/etc/modules-load.d/deckyrgb-i2c.conf`, loads `i2c-dev` + CPU SMBus drivers (`i2c-piix4` / `i2c-i801`), applies SELinux `restorecon` on Bazzite, and waits for `udevadm settle`. |
| `defaults/scripts/engine_ctl.sh` | Extracts official OpenRGB AppImages via `--appimage-extract` (FUSE-free), manages atomic `current`/`previous` symlinks for 1-click rollback, and launches `OpenRGB --server --server-host 127.0.0.1 --server-port 6742` under the unprivileged `DECKY_USER` via `setpriv` with real `HOME` / `XDG_CONFIG_HOME`. |
| `defaults/scripts/fetch_verify.sh` | Hardened HTTPS downloader using system `curl` (TLS 1.2+, strict domain allowlist, size ceiling, ELF/ZIP magic header checks, and SHA-256 verification). |
| `py_modules/deckyrgb/engine/openrgb_sdk.py` | Clean-room, MIT-licensed pure-Python `asyncio` client for the OpenRGB binary TCP SDK protocol (`v1`–`v4` negotiation), supporting both per-LED addressable modes (`MODE_FLAG_HAS_PER_LED_COLOR`) and mode-specific Static/Off controllers. |
| `py_modules/deckyrgb/engine/platform_detector.py` & `sysfs_leds.py` | Detects **Valve Steam Machine**, **ASUS ROG Ally / Ally X / Xbox Ally / Xbox Ally X**, **Lenovo Legion Go / Go S / Go 2**, and **MSI Claw / Claw 7 AI+ / Claw 8 AI+** via read-only DMI, controls native `/sys/class/leds` (`leds-multicolor` & `leds-valve`), deduplicates OpenRGB entries, and mitigates conflicts with Valve native LED triggers or Handheld Daemon (`hhd`). |
| `py_modules/deckyrgb/core/state_machine.py` & `animator.py` | Deterministic priority arbiter (`Suspend/Blackout > SteamOS Download Override > User Profile`), mandatory sinusoidal fallback for single-LED devices, 25 FPS smooth thermal color gliding, and `0.0%` CPU idle sleep when static. |
| `py_modules/deckyrgb/telemetry/hwmon_sensors.py` | Zero-dependency `/sys/class/hwmon` reader for AMD (`k10temp`, `amdgpu`), Intel (`coretemp`, `xe`, `i915`), and in-process `ctypes` NVML (`libnvidia-ml.so.1`) for NVIDIA RTX 2000–5000 (with Optimus RTD3 lazy polling). |
| `py_modules/deckyrgb/telemetry/steam_downloads.py` | Hybrid Steam download tracker combining live `SteamClient.Downloads` CEF events with real-time `Steam/logs/content_log.txt` and multi-library `libraryfolders.vdf` parsing (game downloads, updates, and shader pre-caching in Gaming & Desktop Mode). |
| `py_modules/deckyrgb/telemetry/power_and_hotplug.py` | Holds a `systemd-inhibit --what=sleep --mode=delay` lock so all RGB LEDs physically turn dark before kernel suspend, monitors `PrepareForSleep` + USB/HID hotplug via `udevadm`, and pairs with a kernel `CLOCK_BOOTTIME` wake backup. |
| `py_modules/deckyrgb/updater/` | Dual updater for **DeckyRGB** (GitHub Releases with Zip-Slip protection) and the **OpenRGB AppImage engine** (live download progress bar, uninstall button, 1-click rollback, and automatic crash-loop rollback via `watchdog.py`). |

---

## Features

### 1. Zero-Setup OpenRGB Engine & 1-Click Rollback
- Automatically downloads, verifies, and extracts the official OpenRGB AppImage (`v1.1` by default) with a live progress bar on first launch.
- Displays the exact engine installation directory, supports clean one-click engine removal, updates from official OpenRGB releases, and **1-click rollback** to previously cached versions (plus automatic rollback if a new engine crashes on startup).

### 2. Per-Device Control & Global Sync
- Top **Device Selector** keeps the QAM panel compact and gamepad-friendly, including an **All Devices (Sync)** option alongside every detected RAM stick, motherboard, GPU, LED strip, keyboard, and mouse.
- Supports **Static Color** (pure LED diode presets: White `FFFFFF`, Sky Blue `59BDE9`, Blue `0000FF`, Green `00FF00`, Yellow `FFD000`, Orange `FF7A00`, Red `FF0000`, Violet `7F00FF` + custom `#HEX` input), **Rainbow**, **Temperature (CPU / GPU)**, and **Off**.

### 3. SteamOS Reactive Download Lighting
- Tag any device with **Link to SteamOS Downloads**. While a Steam game, update, or shader cache downloads, linked devices temporarily override their active pattern and automatically restore it upon pause or completion.
- Choose between **LED Progress Bar** (proportional per-LED fill with gamma-smoothed frontier) or **Smooth Breathing** (organic continuous sinusoidal fade), with customizable color (`#59BDE9` default). Single-LED devices automatically use smooth sinusoidal breathing.

### 4. Smooth CPU / GPU Thermal Lighting
- Choose **CPU + GPU Average**, **CPU Only**, or **GPU Only** per device with live temperature readout:
  - `≤ 20 °C`: White → `45 °C`: Blue (`#0000FF`) → `65 °C`: Yellow (`#FFD000`) → `85 °C`: Red (`#FF0000`) → `≥ 95 °C`: Critical Blinking Red.
- Uses a 100%-saturated HSV thermal arc with smooth 25 FPS color gliding (no abrupt steps, no pastel-white washout).
- **Sensor Fault Safety (`0 °C`):** If a temperature sensor fails or reports `0 °C`, LEDs turn off immediately and a localized SteamOS toast alerts you.

### 5. Resilience Across Boot, Sleep & Desktop Mode
- Turns LEDs off cleanly before suspend (`systemd-inhibit --mode=delay`), restarts OpenRGB and restores active profiles automatically on wake, and uses bounded event-driven rescanning on cold boot/reboot (`0%` steady-state CPU).
- Power-loss safe atomic `settings.json` with automatic `.bak` recovery.
- Automatic system-language localization (`en`, `es`, `pt`, `fr`, `de`, `it`, `ja`, `zh-CN`).

---

## Requirements & Installation

### Requirements
1. **SteamOS 3.x** or **Bazzite** (Gaming Mode and/or Desktop Mode) with **Decky Loader** installed.
2. Compatible RGB hardware (RAM, motherboard, GPU, ARGB strip, keyboard, mouse, or USB controller supported by OpenRGB).

### Option A: One-Step Install from URL (Recommended)
1. In Steam Gaming Mode, open **QAM** → **Decky** → **Settings** (gear icon) → enable **Developer Mode**.
2. Open the **Developer** tab → **Install Plugin from URL**.
3. Paste the latest release URL:
   ```text
   https://github.com/Cyangata/DeckyRGB/releases/latest/download/DeckyRGB.zip
   ```

### Option B: Install from ZIP
1. Download `DeckyRGB.zip` (or `DeckyRGB-v1.0.0.zip`) from the [**Releases**](https://github.com/Cyangata/DeckyRGB/releases) page.
2. Open **Decky** → **Developer** → **Install Plugin from ZIP** and select the downloaded archive.
3. Open **DeckyRGB** in the Quick Access Menu — the plugin downloads OpenRGB and configures permissions automatically without asking for `sudo`.

---

## Security & Safety Notes

- **Why `"flags": ["root"]` is used:** Installing `/etc/udev/rules.d/60-deckyrgb-*.rules` and loading `i2c-dev` on clean SteamOS/Bazzite installs requires root once so the user never has to run `sudo` or touch the terminal.
- **Strict privilege separation:** Only the minimal `hw_bootstrap.sh` helper touches `/etc/udev/rules.d/` and `modprobe` (never touching read-only `/usr`). The downloaded OpenRGB AppImage itself always runs **unprivileged** as `DECKY_USER` via `setpriv`.
- **Loopback-only IPC:** OpenRGB's SDK server binds exclusively to `127.0.0.1:6742` and is never exposed to LAN or Wi-Fi.
- **Zero shell injection & hardened downloads:** Subprocesses use `create_subprocess_exec` argument arrays (never `shell=True`), inputs are strictly regex-validated, and all HTTPS downloads enforce TLS 1.2+, a hardcoded domain allowlist (`codeberg.org/OpenRGB`, `openrgb.org`, `gitlab.com/CalcProgrammer1/OpenRGB`, `github.com/Cyangata/DeckyRGB`), binary magic checks, and Zip-Slip traversal protection.
- **Zero telemetry:** No analytics or hardware identifiers are ever transmitted. See [SECURITY.md](SECURITY.md) for full details.

---

## Development & Testing

The Python backend uses **only the Python standard library** (zero compiled `.so` wheels), ensuring forward compatibility across SteamOS and Bazzite Python upgrades.

```bash
# Install frontend build dependencies
npm install

# Type-check and build the Decky frontend bundle
npm run typecheck
npm run build

# Run all backend, SDK, thermal, download, lifecycle, and i18n tests
python3 -m unittest discover -s tests -v
```

---

## License

Licensed under the **MIT License** — see [LICENSE](LICENSE).

*Third-party engine notice:* DeckyRGB does not bundle or link OpenRGB source code or binaries. The official OpenRGB AppImage (licensed under **GPL-2.0** by Adam Honse / CalcProgrammer1 and contributors) is downloaded separately at runtime and controlled over local loopback IPC.

*LocalSend companion engine (v1.2.0 foundation for v1.2.1 config export/import):* DeckyRGB silently downloads and maintains the official **LocalSend** Linux `x86_64` AppImage (licensed under **MIT**) inside `engines/localsend/` using the same resumable HTTP Range downloader (`fetch_verify.sh`, weekly background update check). It is invisible in the UI in v1.2.0 and prepares direct CLI-backed configuration export/import for v1.2.1.

*Trademark notice:* Steam, SteamOS, and Steam Deck are registered trademarks of Valve Corporation. This is an independent, community-maintained open-source project with no official affiliation with Valve, Decky Loader, or OpenRGB.
