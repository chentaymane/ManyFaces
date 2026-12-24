"""On-demand logical file sizes for local profile and Android device folders."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, Field, TypeAdapter

from . import android, config


class Usage(BaseModel):
    bytes: int = Field(ge=0)
    files: int = Field(ge=0)
    partial: bool


_usage_list = TypeAdapter(list[Usage])
_bin_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1] / "build" / "bin"))


def helper_path(name: str) -> Path:
    """Where an optional native helper lives, in a checkout or a packaged app."""
    return _bin_dir / (f"{name}.exe" if os.name == "nt" else name)


_helper = helper_path("manyfaces-storage")


def _measure(directories: list[Path]) -> Usage:
    """Python fallback for installations without the native scanner."""
    size = files = 0
    partial = False
    pending = []
    for root in directories:
        try:
            info = root.lstat()
        except FileNotFoundError:
            continue  # Never launched.
        except OSError:
            partial = True
            continue
        if stat.S_ISDIR(info.st_mode) and not _is_reparse_point(info):
            pending.append(root)
        else:
            partial = True
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        partial = True
                        continue
                    if _is_reparse_point(info):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(entry.path)
                    elif stat.S_ISREG(info.st_mode):
                        size += info.st_size
                        files += 1
        except OSError:
            partial = True
    return Usage(bytes=size, files=files, partial=partial)


def _is_reparse_point(info: os.stat_result) -> bool:
    return os.name == "nt" and bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def scan(ids: list[str]) -> dict[str, Usage]:
    if not ids:
        return {}
    snapshots = config.DATA_DIR / "snapshots"
    groups = [[config.profile_path(pid), snapshots / pid] for pid in ids]
    if android.avd_home().exists():
        for pid, directories in zip(ids, groups):
            directories.append(android.avd_directory(pid))
    if _helper.is_file():
        try:
            result = subprocess.run(
                [str(_helper)], input=json.dumps(groups, default=str).encode(),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=120, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            sizes = _usage_list.validate_json(result.stdout, strict=True)
            return dict(zip(ids, sizes, strict=True))
        except (OSError, subprocess.CalledProcessError, ValueError):
            # A missing, incompatible or broken helper must not prevent a scan.
            pass
    return {pid: _measure(directories) for pid, directories in zip(ids, groups)}
