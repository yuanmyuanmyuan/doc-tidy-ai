from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from doc_tidy.cloud.base import CloudDriveConnector, RemoteFile


class LocalMockCloudConnector(CloudDriveConnector):
    """Simulates a cloud drive using a local folder for safe offline development & testing."""

    def __init__(self, remote_root: str | Path) -> None:
        self.remote_root = Path(remote_root).resolve()

    def _resolve_dir(self, remote_dir: str) -> Path:
        rel = remote_dir.strip("/\\")
        return self.remote_root / rel if rel else self.remote_root

    def list_remote(self, remote_dir: str = "/") -> list[RemoteFile]:
        base = self._resolve_dir(remote_dir)
        if not base.exists():
            return []
        results: list[RemoteFile] = []
        for path in sorted(base.rglob("*")):
            if path.is_file():
                st = path.stat()
                rel = path.relative_to(self.remote_root).as_posix()
                results.append(
                    RemoteFile(
                        remote_path="/" + rel,
                        name=path.name,
                        size=st.st_size,
                        modified_at=datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                    )
                )
        return results

    def download_to_local(self, remote_dir: str, local_staging_dir: Path) -> list[Path]:
        base = self._resolve_dir(remote_dir)
        local_staging_dir = Path(local_staging_dir)
        local_staging_dir.mkdir(parents=True, exist_ok=True)
        downloaded: list[Path] = []
        if not base.exists():
            return downloaded

        for src in sorted(base.rglob("*")):
            if not src.is_file():
                continue
            rel = src.relative_to(base)
            dst = local_staging_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            downloaded.append(dst)
        return downloaded

    def upload_file(self, local_path: Path, remote_path: str) -> None:
        rel = remote_path.strip("/\\")
        dst = self.remote_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local_path, dst)
