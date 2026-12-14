# VEGA — Network Monitor (v2.0.0)

Native Windows network-monitoring application built with Python, PySide6, PyQtGraph, and `psutil`.

## Features
- **Overview**: Real-time download/upload speeds (`Kbps`/`Mbps` & `MB/s`), 60-second live PyQtGraph bandwidth chart, session & cumulative transfer totals, active adapter summary, and disconnect-safe counter handling.
- **Network Details**: Full adapter enumeration, clickable adapter inspector, IPv4/IPv6, subnet/prefix length, MAC, gateway, DNS, DHCP status, and rate-limited HTTPS Public IP lookup.
- **Settings**: Windows startup integration, minimize-to-tray, refresh interval, unit preferences, SQLite history retention, local diagnostics/logs, and factory reset.
- **Automatic Windows Theme**: Automatically follows the Windows application Light/Dark personalization setting at startup and during runtime without requiring a restart.
- **GitHub Releases Updater**: Independent background update manager with semantic versioning (`packaging.version`), streaming HTTPS downloads, SHA-256 + file-size + Ed25519 manifest verification, and Inno Setup installer handoff.

## Running Locally
```bash
pip install -r requirements.txt
python -m src.main
```

## Packaging for Windows Production Distribution
1. Install build dependencies and Inno Setup 6 or 7:
   ```bash
   pip install -r requirements-build.txt
   ```
2. Generate an Ed25519 signing keypair once (keep the private key outside the repository) and embed the public key in `src/services/verification_service.py`:
   ```bash
   python scripts/sign_manifest.py --generate-keys ../vega-keys
   ```
3. Build the standalone PyInstaller bundle, `dist/release/Vega-Setup-{version}.exe`, and signed `manifest.json`:
   ```powershell
   $env:VEGA_PRIVATE_KEY_FILE = "..\vega-keys\vega_release_private.key"
   python scripts/build_release.py
   ```
4. Upload `Vega-Setup-{version}.exe` and `manifest.json` to the matching GitHub Release tag (`v{version}`).

User settings (`settings.json`), SQLite history (`vega.db`), and logs are stored in `%LOCALAPPDATA%\VEGA\` outside the installation directory so updates preserve all user data.

## What's New in v2.0.0
- **Performance & Lightweight Tray**: Cached adapter selection, gated UI/chart redraws when hidden or on background tabs, single-transaction SQLite WAL persistence, and gated adapter-detail polling.
- **Startup Loading Screen**: Theme-aware VEGA splash screen showing genuine initialization stages (automatically skipped when starting minimized).
- **Processes Tab & Safe End Task**: Categorized process list (Foreground, Background, Windows, Other), Windows `iphlpapi` TCP EStats per-process attribution (honestly reporting `Unavailable` when restricted), and protected End Task with confirmation and PID-reuse validation.
- **Advanced Network Monitoring**: Multi-range speed history (`1m`, `5m`, `15m`, `1h`), non-blocking ping/latency monitoring, 2-strike internet outage detection, on-demand network diagnostics, multi-adapter live speeds/selection, connection history events, and CSV export.
