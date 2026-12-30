from __future__ import annotations

import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

from doc_tidy.cloud.base import CloudDriveConnector, RemoteFile


class WebDAVCloudConnector(CloudDriveConnector):
    """Standard WebDAV connector (compatible with AList/OpenList, Nextcloud, NAS, etc.)."""

    def __init__(
        self,
        base_url: str,
        username: str = "",
        password: str = "",
        timeout: int = 30,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth = (username, password) if username or password else None
        self.timeout = timeout

    def _full_url(self, remote_path: str) -> str:
        rel = "/" + remote_path.lstrip("/")
        encoded = urllib.parse.quote(rel, safe="/")
        return f"{self.base_url}{encoded}"

    def list_remote(self, remote_dir: str = "/") -> list[RemoteFile]:
        url = self._full_url(remote_dir)
        resp = requests.request(
            "PROPFIND",
            url,
            headers={"Depth": "1"},
            auth=self.auth,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        ns = {"d": "DAV:"}
        files: list[RemoteFile] = []
        base_norm = urllib.parse.unquote(urllib.parse.urlparse(url).path).rstrip("/")

        for response in root.findall("d:response", ns):
            href_el = response.find("d:href", ns)
            if href_el is None or not href_el.text:
                continue
            href_path = urllib.parse.unquote(urllib.parse.urlparse(href_el.text).path)
            if href_path.rstrip("/") == base_norm or href_path.endswith("/"):
                continue
            prop = response.find(".//d:prop", ns)
            size_el = prop.find("d:getcontentlength", ns) if prop is not None else None
            mod_el = prop.find("d:getlastmodified", ns) if prop is not None else None
            size = int(size_el.text) if size_el is not None and size_el.text else 0
            modified = mod_el.text if mod_el is not None and mod_el.text else ""
            files.append(
                RemoteFile(
                    remote_path=href_path,
                    name=Path(href_path).name,
                    size=size,
                    modified_at=modified,
                )
            )
        return files

    def download_to_local(self, remote_dir: str, local_staging_dir: Path) -> list[Path]:
        local_staging_dir = Path(local_staging_dir)
        local_staging_dir.mkdir(parents=True, exist_ok=True)
        downloaded: list[Path] = []
        for item in self.list_remote(remote_dir):
            url = self._full_url(item.remote_path)
            with requests.get(url, auth=self.auth, stream=True, timeout=self.timeout) as resp:
                resp.raise_for_status()
                dst = local_staging_dir / item.name
                with dst.open("wb") as f:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
                downloaded.append(dst)
        return downloaded

    def upload_file(self, local_path: Path, remote_path: str) -> None:
        url = self._full_url(remote_path)
        with Path(local_path).open("rb") as f:
            resp = requests.put(url, data=f, auth=self.auth, timeout=self.timeout)
            resp.raise_for_status()
