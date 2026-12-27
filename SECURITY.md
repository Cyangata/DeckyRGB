# Security Policy

## Architecture & Privilege Model

DeckyRGB is engineered around strict **least privilege** and **zero-injection** principles:

1. **Minimal Root Bootstrap (`defaults/scripts/hw_bootstrap.sh`)**
   - DeckyRGB declares `"flags": ["root"]` in `plugin.json` solely so Decky Loader's system service can install udev hardware rules (`/etc/udev/rules.d/60-deckyrgb-openrgb.rules`) and load `i2c-dev` (`i2c-piix4` / `i2c-i801`) on clean SteamOS and Bazzite installations **without ever prompting the user for `sudo` or a password**.
   - Root privileges are **never** used to run the OpenRGB engine.

2. **Unprivileged Engine Execution (`defaults/scripts/engine_ctl.sh`)**
   - The extracted OpenRGB AppImage is always executed under the unprivileged `DECKY_USER` account (`deck` on SteamOS, or the primary UID 1000 user on Bazzite).
   - The OpenRGB SDK server binds strictly to loopback (`127.0.0.1:6742`). It never binds to `0.0.0.0` or external network interfaces.

3. **Zero Shell Injection**
   - The Python backend invokes Bash helpers strictly via `asyncio.create_subprocess_exec` (argument arrays, never `shell=True`).
   - All user inputs (HEX colors, version tags, device IDs) are validated with strict regex patterns before use.

4. **Strict Download Allowlist & Binary Validation (`defaults/scripts/fetch_verify.sh`)**
   - All network downloads require HTTPS (TLS 1.2+) and are restricted to an explicit domain allowlist:
     - `https://openrgb.org/`
     - `https://gitlab.com/CalcProgrammer1/OpenRGB/`
     - `https://github.com/Cyangata/DeckyRGB/`
     - `https://api.github.com/repos/Cyangata/DeckyRGB/`
   - Every downloaded AppImage is checked for a valid ELF header (`0x7F 'E' 'L' 'F'`), maximum file size limits, and SHA-256 verification before extraction or execution.

5. **Zero Telemetry**
   - DeckyRGB sends no analytics, usage metrics, or hardware identifiers to any external server. Network access occurs only when downloading or checking updates for DeckyRGB or the official OpenRGB AppImage.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories at:
`https://github.com/Cyangata/DeckyRGB/security/advisories/new`
