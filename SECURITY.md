# Security Policy — DeckyRGB

DeckyRGB is engineered for **zero-sudo operation**, **strict input validation**, **atomic crash-safe updates**, and **minimal attack surface** on SteamOS and Bazzite.

---

## Core Security Controls

1. **Loopback-Only OpenRGB Engine IPC**
   - The OpenRGB engine server is launched strictly bound to `127.0.0.1:6742` and is never exposed to the local network.
2. **Verified Resumable Downloads (`defaults/scripts/fetch_verify.sh`)**
   - Enforces HTTPS (`TLS 1.2+`), a strict domain allowlist (`codeberg.org/OpenRGB`, `gitlab.com/CalcProgrammer1/OpenRGB`, `openrgb.org`, `github.com/Cyangata/DeckyRGB`), ELF/ZIP magic byte verification, hard file size ceilings, and SHA-256 verification.
3. **Atomic Self-Updates with Rollback**
   - Plugin updates extract to a same-filesystem `.staging` directory, block Zip-Slip path traversal and symlinks, enforce a 100 MiB extracted ceiling, validate `plugin.json`/`package.json` and `ast.parse(main.py)`, and swap atomically via `os.rename()` with transactional rollback.
4. **Zero-Elevation Hardware Access**
   - DeckyRGB never invokes `sudo` or prompts for root passwords. Sysfs LED writes are strictly path-validated inside `/sys/class/leds` and `/sys/devices/`.

---

## LocalSend Config Export & Import — Security Analysis

DeckyRGB implements the open **LocalSend Protocol v2.2** natively in pure Python (`py_modules/deckyrgb/updater/localsend_service.py`) to export and import user RGB configurations over LAN without launching any GUI or keeping background network daemons running.

### Implemented Defenses

1. **Zero-Idle Process & Network Lifecycle**
   - When the user is not actively exporting or importing, **zero sockets are open, zero UDP listeners run, and zero background tasks exist** (0% CPU, minimal RAM).
   - Active sessions automatically terminate after **3 minutes (180 s)** of inactivity or immediately upon completion/cancellation.
2. **Strict Mode Isolation**
   - **Export mode**: All upload endpoints (`/api/localsend/v2/prepare-upload`, `/api/localsend/v2/upload`) unconditionally return `HTTP 403 Forbidden`. No device can push a file while exporting.
   - **Import mode**: All download endpoints (`/api/localsend/v2/prepare-download`, `/api/localsend/v2/download`, `/`) unconditionally return `HTTP 403 Forbidden`.
3. **Zero-Trust Recursive Configuration Validation (Anti-Injection)**
   - **Size & Depth Caps**: Rejects any payload `> 128 KiB`, non-UTF-8 data, invalid JSON, or JSON nesting deeper than 6 levels.
   - **Version Compatibility Enforcement**: Rejects any configuration missing `min_plugin_version`, targeting versions older than `1.2.1`, or requiring a newer version than the installed plugin.
   - **SHA-256 Integrity Verification**: Computes canonical SHA-256 over the `settings` object (`integrity_sha256`) and rejects files that have been corrupted or manually altered.
   - **Strict Key Allowlist at Every Level**: Rejects the entire file if **any** unknown/extra key appears anywhere in the envelope, top-level settings, `features`, `download_effect`, `thermal_colors`, or `devices.*`.
   - **Strict Value Validation**: Every boolean, integer range (`brightness` 0–100, `speed` 1–100), enum (`mode`, `thermal_source`, `update_check_interval`), HEX color (`^[0-9A-Fa-f]{6}$`), and device ID (`^[a-zA-Z0-9:_-]{1,128}$`) is strictly validated. **No file paths, shell commands, URLs, or executable payloads are ever accepted or evaluated.**
4. **LAN-Only Enforcement & Privacy**
   - Accepts connections and sends exports strictly to private/link-local/loopback IPv4 LAN addresses (`RFC 1918`).
   - The UI never displays IP addresses, MAC addresses, or port numbers — only the friendly device alias (at most 3 discovered peers).
5. **Atomic Application with Rollback**
   - Validated imports are staged in memory and **never** written to disk until the user explicitly presses **Apply**. Applying backs up the existing `settings.json` to `settings.json.bak` and writes atomically using `fsync` + `os.replace()`.

### Honest Residual Risks & Limitations

Even with strict validation, the LocalSend Protocol v2 on a local network has inherent protocol-level limitations that users should be aware of:

1. **Unauthenticated LAN Discovery (Public Wi-Fi Spoofing)**
   - LocalSend discovery relies on unauthenticated UDP multicast (`224.0.0.167:53317`) and LAN HTTP/self-signed HTTPS. On an **untrusted public Wi-Fi network** (e.g., airport, hotel, café), another device on the same subnet could spoof a friendly device alias during Export or send a syntactically valid RGB configuration during Import.
   - **Impact**: Because DeckyRGB rejects all non-config keys and never executes code from config files, a malicious actor **cannot achieve code execution or read arbitrary files**. The worst-case impact on a hostile public network is receiving an unwanted RGB color preset (only if the user taps **Apply**) or capturing the user's RGB color preferences if the user exports to a spoofed device name.
2. **Cleartext LAN Transport (HTTP)**
   - DeckyRGB's local server uses `HTTP` on LAN to avoid self-signed TLS certificate mismatches across headless Linux and mobile clients, and accepts self-signed certificates when pushing to HTTPS LocalSend peers. An active MITM on a hostile LAN could observe or alter traffic in transit (though tampering with the config triggers an immediate `integrity_sha256` rejection).

### Recommended Safe Usage
- Use **Export / Import** only on a **trusted home or private network**.
- Only press **Apply** when you have just sent the configuration file from your own device.

---

## Reporting a Vulnerability

If you discover a security issue in DeckyRGB, please open a private security advisory or report it via [https://github.com/Cyangata/DeckyRGB](https://github.com/Cyangata/DeckyRGB).
