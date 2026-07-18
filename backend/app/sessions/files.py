"""On-disk layout for per-session data.

data/
└── {session_id}/
    ├── original.<ext>     # untouched uploaded bytes (immutable)
    └── v{N}.parquet       # snapshot of dataset version N
"""

from __future__ import annotations

import shutil
from pathlib import Path


class SessionFiles:
    def __init__(self, data_dir: Path, session_id: str):
        self.root = data_dir / session_id
        self.root.mkdir(parents=True, exist_ok=True)

    def original_path(self, extension: str) -> Path:
        return self.root / f"original{extension}"

    def find_original(self) -> Path | None:
        matches = sorted(self.root.glob("original.*"))
        return matches[0] if matches else None

    def snapshot_path(self, version: int) -> Path:
        return self.root / f"v{version}.parquet"

    def existing_snapshots(self) -> list[int]:
        versions = []
        for p in self.root.glob("v*.parquet"):
            try:
                versions.append(int(p.stem[1:]))
            except ValueError:
                continue
        return sorted(versions)

    def delete_snapshot(self, version: int) -> None:
        self.snapshot_path(version).unlink(missing_ok=True)

    def destroy(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
