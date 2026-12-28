# DeckyRGB — LocalSend Backup (BETA) Internal Architecture

This document describes the internal design, lifecycle, discovery strategy, and failure-recovery model of DeckyRGB's **Backup (BETA)** feature (`py_modules/deckyrgb/updater/localsend_service.py`).

## 1. Design Goals
- **Zero idle CPU / RAM**: When the user is not exporting or importing, no TCP server, UDP multicast listener, or background task is alive.
- **Survives QAM close/reopen**: Because `LocalSendTransferService` runs inside the backend `DeckyRGBCoordinator`, closing Steam's Quick Access Menu does not abort an active transfer.
- **60-second automatic shutdown**: An inactivity watchdog automatically terminates all sockets, listeners, and buffers after **60 seconds** without activity, releasing port `53317` cleanly.
- **Dual-path LAN discovery**: Combines interface-pinned UDP multicast (`224.0.0.167:53317` with explicit `IP_MULTICAST_IF` + `IP_ADD_MEMBERSHIP` on the active LAN IPv4) AND HTTP/HTTPS `/api/localsend/v2/register` callbacks so iOS, Android, Windows, macOS, and Linux LocalSend clients discover DeckyRGB reliably even on multi-NIC Linux systems (Docker/Podman/Tailscale).
- **Strict mode isolation**:
  - `export` mode rejects all incoming uploads (`HTTP 403`) and pushes `DeckyRGB-config.json` to the user-selected peer (up to 3 visible peers, no IPs/MACs exposed in UI).
  - `import` mode rejects all downloads (`HTTP 403`), enforces the zero-trust recursive schema validator (`min_plugin_version >= 1.2.1`, `integrity_sha256`, strict key allowlist, `<= 128 KiB`), stages valid configs in memory, and switches the UI button to **Apply** for atomic disk write (`fsync` + `.bak` + `os.replace`).

## 2. State & Visual Indicator Machine
The rotating monochrome LocalSend icon next to the Backup description reflects live backend state:
- **Off / Idle (`idle`)**: Muted gray.
- **Active / Ready (`listening` in import)**: Solid yellow (`#FFD000`).
- **Searching for devices (`export` + `listening` + 0 peers)**: Yellow sinusoidal breathing animation.
- **Linked / Receiving / Sending / Ready to apply (`export` with peers, `sending`, `receiving`, `ready_to_apply`, `exported`)**: Green sinusoidal breathing animation (`#4CAF50`).
- **Error (`error` non-empty)**: Red (`#FF5252`) with a concise red reason message below the Export/Import buttons.

## 3. Recursive Failure Recovery
- Any failed transfer or rejected file immediately clears partial tokens/buffers, keeps the session clean (or allows immediate retry), and reports the exact concise reason without leaving stuck buttons or orphaned sockets.
- `stop()` transitions state to `idle` first and tears down all tasks and sockets non-blockingly so Cancel/Stop always responds immediately, even during active Steam downloads.
