# Security

## Report a vulnerability

Use [private vulnerability reporting](https://github.com/chentaymane/ManyFaces/security/advisories/new). If that page is unavailable, [open an issue](https://github.com/chentaymane/ManyFaces/issues/new) asking for a private contact, without describing the problem.

Leave out real cookies, credentials, exports, snapshots and databases. Fixes are made on the latest `main`.

## What ManyFaces protects

- The server listens on `127.0.0.1`, checks the `Host` header, and refuses state-changing requests from other origins.
- It has no login. Anyone who can reach the port has full control, including over saved proxy passwords. Do not set `ANTIDETECT_HOST` to a public address.
- Files are not encrypted. On macOS and Linux they are readable only by your user account.
