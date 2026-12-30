from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass
class RemoteFile:
    remote_path: str
    name: str
    size: int = 0
    modified_at: str = ""


class CloudDriveConnector(ABC):
    """Abstract interface for cloud drive providers.

    Current MVP workflow: download cloud files to a local staging directory,
    run the local dedup/classification/suggestion pipeline, and optionally
    upload organized results later.
    """

    @abstractmethod
    def list_remote(self, remote_dir: str = "/") -> list[RemoteFile]:
        """List files under remote_dir."""

    @abstractmethod
    def download_to_local(self, remote_dir: str, local_staging_dir: Path) -> list[Path]:
        """Download files from remote_dir into local_staging_dir and return local paths."""

    @abstractmethod
    def upload_file(self, local_path: Path, remote_path: str) -> None:
        """Upload a single local file to remote_path (for future sync/agent execution)."""
