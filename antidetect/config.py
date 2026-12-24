"""Application paths and configuration."""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Root data directory. Override with ANTIDETECT_DATA_DIR.
DATA_DIR = Path(os.environ.get("ANTIDETECT_DATA_DIR", Path.home() / ".antidetect")).resolve()

# Where each profile's persistent browser data (cookies, localStorage, cache) lives.
PROFILES_DIR = DATA_DIR / "profiles"

# SQLite database file holding profile metadata, fingerprints and proxies.
DB_PATH = DATA_DIR / "antidetect.db"


def _web_dir() -> Path:
    """Locate the web dashboard files, whether running from source or a frozen .exe.

    PyInstaller unpacks bundled data under sys._MEIPASS; in dev it sits next to the
    package. We check the frozen location first so the packaged app finds its UI.
    """
    if getattr(sys, "frozen", False):
        bundled = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "web"
        if bundled.exists():
            return bundled
    return (Path(__file__).parent.parent / "web").resolve()


# Web dashboard static files.
WEB_DIR = _web_dir()


def bundled_browser_dir() -> Path | None:
    """Locate a browser shipped alongside the app, if present.

    A portable build places the Camoufox browser in a `browser/` folder next to the
    executable so the app never has to download it. Returns the folder only if it
    actually contains the browser binary; otherwise None (fall back to downloading).
    """
    if getattr(sys, "frozen", False):
        candidates = [Path(sys.executable).parent / "browser"]
    else:
        candidates = [Path(__file__).parent.parent / "browser"]
    for cand in candidates:
        if (cand / "camoufox.exe").exists() or (cand / "camoufox").exists():
            return cand
    return None


def bundled_browser_exe() -> str | None:
    """Path to the bundled Camoufox executable, or None if not shipped."""
    d = bundled_browser_dir()
    if not d:
        return None
    for name in ("camoufox.exe", "camoufox"):
        exe = d / name
        if exe.exists():
            return str(exe)
    return None

# Server bind.
HOST = os.environ.get("ANTIDETECT_HOST", "127.0.0.1")
PORT = int(os.environ.get("ANTIDETECT_PORT", "8000"))


def ensure_dirs() -> None:
    """Create all data directories if they do not exist."""
    # Profiles hold live sessions and proxy passwords: keep other local users out.
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    make_private(PROFILES_DIR, 0o700)


def make_private(path: Path, mode: int) -> None:
    """Restrict a file or folder to its owner (POSIX; Windows inherits the home ACL)."""
    if os.name != "posix":
        return
    try:
        if path.stat().st_mode & 0o077:
            path.chmod(mode)
    except OSError:
        pass  # e.g. not created yet, or a filesystem without permissions


def profile_path(profile_id: str) -> Path:
    """Return a profile's directory name without creating or opening it."""
    if not profile_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in profile_id):
        raise ValueError("Invalid profile id")
    return PROFILES_DIR / profile_id


def profile_data_dir(profile_id: str) -> Path:
    """Return (and create) the persistent user-data directory for a profile."""
    p = profile_path(profile_id)
    if p.resolve().parent != PROFILES_DIR.resolve():
        raise ValueError("Profile directory must stay inside the profiles folder")
    p.mkdir(parents=True, exist_ok=True)
    return p
