"""Full profile backups: settings plus the browser's own data (logins, history, storage).

Unlike a JSON export, a snapshot captures the whole profile folder. It is an ordinary
zip in <DATA_DIR>/snapshots/<profile id>/ holding `profile.json` and the profile's
files under `data/`. The optional Rust helper (crates/manyfaces-snapshot) compresses
files in parallel; without it the same archives are made with `zipfile`.

Callers must keep the profile stopped for the duration (see api._exclusive).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ValidationError

from . import config, db
from .models import Profile, ProfileUpdate
from .storage import helper_path

_MANIFEST = "profile.json"
_DATA = "data/"
_ID = re.compile(r"\d{8}T\d{12}Z")
# Caches the browsers rebuild themselves: most of a profile's size, none of its state.
_SKIP = ("cache2", "startupCache", "Cache", "Code Cache", "GPUCache", "GrShaderCache",
         "ShaderCache", "GraphiteDawnCache", "DawnGraphiteCache", "DawnWebGPUCache")
_helper = helper_path("manyfaces-snapshot")


class SnapshotError(RuntimeError):
    pass


class Snapshot(BaseModel):
    id: str
    created_at: str
    bytes: int  # size of the archive on disk


def directory(profile_id: str) -> Path:
    return config.DATA_DIR / "snapshots" / config.profile_path(profile_id).name


def _archive(profile_id: str, snapshot_id: str) -> Path:
    path = directory(profile_id) / f"{snapshot_id}.zip"
    if not _ID.fullmatch(snapshot_id) or not path.is_file():
        raise FileNotFoundError("Snapshot not found")
    return path


def _describe(path: Path) -> Snapshot:
    created = datetime.strptime(path.stem, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
    return Snapshot(id=path.stem, created_at=created.isoformat(), bytes=path.stat().st_size)


def list_for(profile_id: str) -> list[Snapshot]:
    """Newest first."""
    found = [p for p in directory(profile_id).glob("*.zip") if _ID.fullmatch(p.stem)]
    return [_describe(p) for p in sorted(found, reverse=True)]


def delete(profile_id: str, snapshot_id: str) -> None:
    _archive(profile_id, snapshot_id).unlink()


def delete_all(profile_id: str) -> None:
    shutil.rmtree(directory(profile_id), ignore_errors=True)


def _run_helper(*args: str, stdin: bytes = b"") -> bool:
    """Run the native helper. False when there is none that starts on this machine."""
    if not _helper.is_file():
        return False
    try:
        done = subprocess.run([str(_helper), *args], input=stdin, capture_output=True, timeout=3600,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        return False
    except subprocess.TimeoutExpired as exc:
        raise SnapshotError("The snapshot took longer than an hour and was cancelled") from exc
    if done.returncode:
        raise SnapshotError(done.stderr.decode(errors="replace").strip() or "The snapshot helper failed")
    return True


def _raise(error: OSError) -> None:
    raise error


def _pack(source: Path, archive: Path, manifest: bytes) -> None:
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=3, strict_timestamps=False) as zf:
        zf.writestr(_MANIFEST, manifest)
        # onerror: an unreadable folder must fail the backup, not be left out of it.
        for root, dirs, files in os.walk(source, onerror=_raise):
            dirs[:] = [d for d in dirs if d not in _SKIP]
            for name in files:
                path = Path(root, name)
                if path.is_file() and not path.is_symlink():  # links are only browser locks
                    zf.write(path, _DATA + path.relative_to(source).as_posix())


def _unpack(archive: Path, target: Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        for item in zf.infolist():
            if item.is_dir() or item.filename == _MANIFEST:
                continue
            parts = PurePosixPath(item.filename).parts
            path = target.joinpath(*parts[1:])
            if parts[0] + "/" != _DATA or ".." in parts or target not in path.parents:
                raise SnapshotError("The snapshot contains an unsafe path")
            path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(item) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)


def create(profile: Profile) -> Snapshot:
    source = config.profile_data_dir(profile.id)
    folder = directory(profile.id)
    folder.mkdir(parents=True, exist_ok=True)
    config.make_private(folder.parent, 0o700)
    archive = folder / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.zip"
    partial = archive.with_suffix(".partial")
    manifest = profile.model_dump_json().encode()
    try:
        if not _run_helper("create", str(source), str(partial), *_SKIP, stdin=manifest):
            _pack(source, partial, manifest)
        config.make_private(partial, 0o600)
        os.replace(partial, archive)  # an interrupted snapshot never looks complete
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        raise SnapshotError(f"Could not create the snapshot: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    return _describe(archive)


def restore(profile_id: str, snapshot_id: str) -> Profile | None:
    """Put a profile's settings and data back to a snapshot. All or nothing: the
    current data is only removed once the snapshot is fully unpacked and saved."""
    archive = _archive(profile_id, snapshot_id)
    current = config.profile_data_dir(profile_id)
    # Beside the profiles, so that both swaps are renames on one filesystem.
    work = Path(tempfile.mkdtemp(prefix=f".restore-{profile_id}-", dir=config.PROFILES_DIR))
    fresh, previous = work / "new", work / "previous"
    try:
        with zipfile.ZipFile(archive) as zf:
            saved = Profile.model_validate_json(zf.read(_MANIFEST))
        settings = ProfileUpdate(**{f: getattr(saved, f) for f in ProfileUpdate.model_fields})
        fresh.mkdir()
        if not _run_helper("restore", str(archive), str(fresh)):
            _unpack(archive, fresh)
        os.replace(current, previous)
        try:
            os.replace(fresh, current)
            return db.update(profile_id, settings)
        except BaseException:
            if current.exists():
                os.replace(current, fresh)
            os.replace(previous, current)
            raise
    except (OSError, KeyError, ValidationError, zipfile.BadZipFile) as exc:
        raise SnapshotError(f"Could not restore the snapshot; the profile is unchanged. {exc}") from exc
    finally:
        # If even the rollback failed, `previous` is the only copy left: keep it.
        if current.exists():
            shutil.rmtree(work, ignore_errors=True)
