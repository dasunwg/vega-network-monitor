# VEGA Network Monitor v2.0.0 Release Notes

## Highlights
- **Performance Optimization & Lightweight System Tray**:
  - Cached active adapter selection in `NetworkEngineWorker` (cutting per-tick `net_if_stats`/`net_if_addrs` calls).
  - Gated UI and PyQtGraph chart redraws when minimized to tray or viewing other tabs, while keeping background telemetry active.
  - Gated adapter-detail PowerShell polling to run only while the Network Details tab is visible.
  - Enabled SQLite WAL mode and single-transaction sample + totals persistence.
- **Theme-Aware Startup Loading Screen**:
  - Added a Light/Dark theme-aware VEGA splash screen displaying genuine initialization stages without fake progress.
  - Automatically skipped when launching minimized (`--minimized` or `start_minimized`).
  - Deferred non-critical update checks after initial window display.
- **Processes Tab & Safe End Task**:
  - Categorized process view (`Foreground`, `Background`, `Windows`, `Other`) with search and category filters.
  - Windows `iphlpapi.dll` TCP EStats per-process attribution when permitted; honestly displays `Unavailable` when Windows privileges or UDP protocol limitations prevent attribution.
  - Safe **End Task** with confirmation dialog, critical Windows process protection, `(pid, create_time)` PID-reuse validation, and graceful `AccessDenied` / `NoSuchProcess` handling.
- **Network Monitoring & Advanced Features**:
  - Multi-range live bandwidth history (`1 min`, `5 min`, `15 min`, `1 hour`).
  - Non-blocking ping/latency monitoring and 2-strike internet outage detection distinguishing local link vs. internet reachability.
  - On-demand read-only network diagnostics (Local Adapter, Default Gateway, DNS Resolution, External Internet).
  - Multi-adapter live speed display and adapter selection without double-counting totals.
  - Persistent connection & outage history events with CSV export for traffic samples and connection events.

## Upgrade & Compatibility Notes
- Backward-compatible with existing `v1.1.1` installations (`%LOCALAPPDATA%\VEGA\settings.json` and `vega.db`), preserving `AppId`, `AppMutex`, Ed25519 signature verification, and `TRUSTED_PUBLIC_KEY_B64`.
- **Windows Build & Signing Required**: Run `python scripts/build_release.py` and `python scripts/sign_manifest.py` on Windows with PyInstaller, Inno Setup, and the developer private key to produce `dist/Vega-Setup-2.0.0.exe` and the signed release manifest.
