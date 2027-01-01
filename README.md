<p align="center">
  <img src="defaults/assets/logo.png" alt="DeckyRGB icon" width="128" height="128" />
</p>

<h1 align="center">DeckyRGB</h1>

<p align="center">
  Your PC's lights, controlled from Steam.<br />
  A Decky Loader plugin for <strong>SteamOS</strong> and <strong>Bazzite</strong>.
</p>

<p align="center">
  <strong>English</strong> · <a href="README.es.md">Español</a>
</p>

<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-1.3.3-59BDE9" />
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green" />
  <img alt="Platforms" src="https://img.shields.io/badge/OS-SteamOS%20%7C%20Bazzite-blue" />
</p>

---

## What is DeckyRGB?

DeckyRGB lets you control your RGB lighting without leaving Steam: on a Steam Machine, an ASUS ROG Ally, your living room PC, or any other device with OpenRGB-compatible lights.

It also gives your RGB something to do besides looking nice: **it can show your Steam download progress**. Glance at the lights and you know how that game you're waiting for is doing.

Everything is set up from the Quick Access Menu, with an animated preview that shows how your lighting looks with your settings.

## Take a look

<table>
  <tr>
    <td align="center" width="25%"><img src="docs/screenshots/temperature.png" alt="Temperature mode" /></td>
    <td align="center" width="25%"><img src="docs/screenshots/trans-pride.png" alt="Trans pride mode" /></td>
    <td align="center" width="25%"><img src="docs/screenshots/random-rainbow.png" alt="Random rainbow mode" /></td>
    <td align="center" width="25%"><img src="docs/screenshots/downloads.png" alt="Download settings" /></td>
  </tr>
  <tr>
    <td align="center"><sub>Temperature</sub></td>
    <td align="center"><sub>Trans pride</sub></td>
    <td align="center"><sub>Random rainbow</sub></td>
    <td align="center"><sub>Download effect</sub></td>
  </tr>
</table>

<p align="center"><sub>Screenshots show the Spanish interface.</sub></p>

## What you can do

### Give each device its own style
Pick your RAM, motherboard, graphics card, LED strip, keyboard or mouse and set it up on its own, or sync them all at once. Choose a static color (presets or your own `#HEX`), rainbow, random rainbow, trans pride, temperature or off. You can also adjust brightness, turn on smooth transitions, and switch every light off with a single toggle.

### Watch your downloads on your lights
Turn on **Link to SteamOS Downloads** for the devices you want. While Steam downloads a game, an update or shaders, those lights switch to:

- **LED progress bar**, which fills up as the download advances.
- **Smooth breathing**, which gently fades in and out.

You choose the color and the maximum and minimum brightness. When the download pauses or finishes, your usual effect comes back. Single-LED devices use smooth breathing.

### See how warm your system is
Lights can follow your CPU, GPU or the average of both, on AMD, Intel and NVIDIA (RTX 2000 to 5000) hardware.

| Temperature | Color |
| --- | --- |
| 20 °C or lower | White |
| 45 °C | Blue |
| 65 °C | Yellow |
| 85 °C | Red |
| 95 °C or higher | Blinking red |

Colors shift gradually. If a sensor fails or reads 0 °C, the lights turn off and you get a notification.

### Forget about the rest
- Lights turn off before suspend and come back when you wake your device.
- Your settings survive reboots, with a backup in case the file gets damaged.
- Works in both Gaming Mode and Desktop Mode.
- Speaks your language: English, Spanish, Portuguese, French, German, Italian, Japanese and Simplified Chinese.
- Includes a **backup feature (BETA)**. It's still being tested and may fail.

## Installation

You'll need **SteamOS 3.x** or **Bazzite**, [Decky Loader](https://decky.xyz), and RGB hardware supported by OpenRGB.

### From a URL (recommended)
1. In Gaming Mode, open the Quick Access Menu → **Decky** → **Settings** and enable **Developer Mode**.
2. Go to **Developer** → **Install Plugin from URL**.
3. Paste this link:
   ```text
   https://github.com/Cyangata/DeckyRGB/releases/latest/download/DeckyRGB.zip
   ```

### From a ZIP
Download `DeckyRGB.zip` from [Releases](https://github.com/Cyangata/DeckyRGB/releases) and install it from **Decky** → **Developer** → **Install Plugin from ZIP**.

The first time you open DeckyRGB, it downloads OpenRGB and sets up permissions for you. No terminal needed.

## OpenRGB, taken care of

DeckyRGB uses [OpenRGB](https://openrgb.org) to talk to your lights. It downloads it (v1.1 by default), verifies it and manages it from inside the plugin. You can update it, uninstall it or go back to the previous version with one button. If a new version crashes on startup, the previous one is restored automatically.

## Security and privacy

This plugin touches your hardware, so you should know what it does:

- **Admin permissions:** the plugin declares `"flags": ["root"]` to install `udev` rules and load `i2c-dev`. `hw_bootstrap.sh` handles this, without modifying `/usr`.
- **Unprivileged OpenRGB:** it runs as your user, not as root.
- **Local only:** the OpenRGB server listens on `127.0.0.1:6742`, so it isn't exposed to your network.
- **Verified downloads:** HTTPS (TLS 1.2+), a fixed domain allowlist, file checks and Zip-Slip protection.
- **No telemetry:** no analytics or hardware identifiers are sent.

More details in [SECURITY.md](SECURITY.md).

## For developers

The backend is written in Python using only the standard library, and the frontend in React with `@decky/api`.

```mermaid
flowchart LR
    Steam["Steam Client"] --> Frontend["Decky Frontend (React)"]
    Frontend <--> Backend["Python Backend"]
    Backend --> Bash["Bash scripts"]
    Bash --> OpenRGB["OpenRGB (local server)"]
    Backend <-->|"TCP SDK"| OpenRGB
    OpenRGB --> HW["RGB Hardware"]
```

| Path | What it handles |
| --- | --- |
| `defaults/scripts/hw_bootstrap.sh` | `udev` rules, I2C/SMBus modules and SELinux on Bazzite |
| `defaults/scripts/engine_ctl.sh` | OpenRGB extraction, startup and rollback |
| `defaults/scripts/fetch_verify.sh` | File download and verification |
| `py_modules/deckyrgb/engine/` | OpenRGB SDK client, platform detection and `sysfs` LEDs |
| `py_modules/deckyrgb/core/` | Effect priorities and animations |
| `py_modules/deckyrgb/telemetry/` | Temperatures, downloads, suspend and hotplug |
| `py_modules/deckyrgb/updater/` | Plugin and OpenRGB updates |

Platform detection recognizes Steam Machine, ASUS ROG Ally (including Ally X and Xbox Ally), Lenovo Legion Go and MSI Claw.

```bash
npm install
npm run typecheck
npm run build
python3 -m unittest discover -s tests -v
```

## License and credits

DeckyRGB is released under the [MIT License](LICENSE).

- **OpenRGB** (GPL-2.0, Adam Honse / CalcProgrammer1 and contributors) isn't bundled: it's downloaded separately and controlled locally.
- **LocalSend** (MIT) is also downloaded in the background, into `engines/localsend/`, as groundwork for exporting and importing your settings. It checks for updates weekly.

Steam, SteamOS and Steam Deck are registered trademarks of Valve Corporation. DeckyRGB is an independent community project with no official affiliation with Valve, Decky Loader or OpenRGB.
