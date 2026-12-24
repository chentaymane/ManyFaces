# Changelog

## Unreleased

### Added

- **Snapshots.** Save a stopped Chromium or Camoufox profile with its logins, history and site data, and restore it later. An optional Rust helper compresses files in parallel.

### Fixed

- Other websites can no longer trigger actions in the local dashboard, such as creating or stopping profiles.
- Profile data and the database, which can hold proxy passwords, are readable only by your user on macOS and Linux.
- A profile counts as running until its browser has fully closed, so a quick relaunch cannot open the same data twice.
- Stopping an Android profile while its device is being created no longer leaves an invisible emulator running.
- Android start URLs containing `&` are no longer cut short.
- Exports of more than 200 profiles can be imported again.
- Bulk creation saves every profile or none.
- `ANTIDETECT_HOST` accepts IPv6 addresses, and the dashboard opens a reachable address when bound to all interfaces.
- Restarting quickly on macOS or Linux keeps the usual port.
- `start.sh` and `START.bat` use the `.venv` from the quick start.

### Faster

- Creating profiles no longer loads graphics data it then discards. Generating a Windows, macOS or Linux fingerprint takes under 1 ms once loaded, down from about 50–150 ms.
- Testing a proxy pool loads the TLS certificates once instead of twice per proxy.
- The Go scanner reads a single large profile in parallel.
- Shutdown closes all open browsers at the same time.
