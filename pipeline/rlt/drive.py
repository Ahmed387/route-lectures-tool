"""Google Drive v3 over REST, with a token from the bridge.

Videos are streamed to the runner's local disk, never copied into his Drive.
Only small results (JSON, PDF) are uploaded, into the results folder that the
bot created.
"""
from __future__ import annotations

import json
import os
from typing import Any, Callable

import requests

from .util import log, retry

FOLDER = "application/vnd.google-apps.folder"
GOOGLE_SLIDES = "application/vnd.google-apps.presentation"
GOOGLE_DOC = "application/vnd.google-apps.document"
FIELDS = "id,name,mimeType,size,md5Checksum,modifiedTime,createdTime,parents"


class Drive:
    def __init__(self, base: str, token: Callable[[], str]):
        self.base = base.rstrip("/")
        self.token = token

    def _h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token()}"}

    def meta(self, file_id: str) -> dict[str, Any]:
        def call():
            r = requests.get(f"{self.base}/drive/v3/files/{file_id}",
                             params={"fields": FIELDS, "supportsAllDrives": "true"},
                             headers=self._h(), timeout=30)
            r.raise_for_status()
            return r.json()
        return retry(call, what="drive meta")

    def children(self, folder_id: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        token = None
        while True:
            params = {"q": f"'{folder_id}' in parents and trashed=false",
                      "fields": f"nextPageToken,files({FIELDS})", "pageSize": "1000",
                      "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
            if token:
                params["pageToken"] = token

            def call():
                r = requests.get(f"{self.base}/drive/v3/files", params=params, headers=self._h(), timeout=30)
                r.raise_for_status()
                return r.json()
            data = retry(call, what="drive list")
            out.extend(data.get("files", []))
            token = data.get("nextPageToken")
            if not token:
                return out

    def download(self, file_id: str, dest: str, expected_size: int | None = None) -> str:
        """Stream to disk, resuming with Range if the connection drops."""
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        done = os.path.getsize(dest) if os.path.exists(dest) else 0
        attempts = 0
        while True:
            headers = self._h()
            if done:
                headers["Range"] = f"bytes={done}-"
            try:
                with requests.get(f"{self.base}/drive/v3/files/{file_id}",
                                  params={"alt": "media", "supportsAllDrives": "true"},
                                  headers=headers, stream=True, timeout=(30, 300)) as r:
                    if r.status_code == 416:
                        break
                    r.raise_for_status()
                    mode = "ab" if (done and r.status_code == 206) else "wb"
                    if mode == "wb":
                        done = 0
                    with open(dest, mode) as fh:
                        for block in r.iter_content(chunk_size=4 * 1024 * 1024):
                            if block:
                                fh.write(block)
                                done += len(block)
                if expected_size is None or done >= expected_size:
                    break
                raise IOError("short download")
            except (requests.RequestException, IOError) as e:
                attempts += 1
                if attempts > 6:
                    raise
                log(f"download interrupted ({type(e).__name__}), resuming")
        return dest

    def export(self, file_id: str, mime: str, dest: str) -> str:
        def call():
            r = requests.get(f"{self.base}/drive/v3/files/{file_id}/export",
                             params={"mimeType": mime}, headers=self._h(), timeout=120)
            r.raise_for_status()
            with open(dest, "wb") as fh:
                fh.write(r.content)
            return dest
        return retry(call, what="drive export")

    def find(self, folder_id: str, name: str) -> dict[str, Any] | None:
        safe = name.replace("\\", "\\\\").replace("'", "\\'")

        def call():
            r = requests.get(f"{self.base}/drive/v3/files",
                             params={"q": f"'{folder_id}' in parents and name='{safe}' and trashed=false",
                                     "fields": f"files({FIELDS})", "supportsAllDrives": "true",
                                     "includeItemsFromAllDrives": "true"},
                             headers=self._h(), timeout=30)
            r.raise_for_status()
            return r.json().get("files", [])
        files = retry(call, what="drive find")
        return files[0] if files else None

    def find_folder(self, name: str) -> dict[str, Any] | None:
        """A folder of his own with this name, anywhere in his Drive (newest first)."""
        safe = name.replace("\\", "\\\\").replace("'", "\\'")

        def call():
            r = requests.get(f"{self.base}/drive/v3/files",
                             params={"q": f"name='{safe}' and mimeType='application/vnd.google-apps.folder' "
                                          "and trashed=false and 'me' in owners",
                                     "fields": "files(id,name,createdTime)", "orderBy": "createdTime desc"},
                             headers=self._h(), timeout=30)
            r.raise_for_status()
            return r.json().get("files", [])
        files = retry(call, what="drive find folder")
        return files[0] if files else None

    def read_json(self, folder_id: str, name: str) -> Any | None:
        f = self.find(folder_id, name)
        if not f:
            return None

        def call():
            r = requests.get(f"{self.base}/drive/v3/files/{f['id']}",
                             params={"alt": "media"}, headers=self._h(), timeout=60)
            r.raise_for_status()
            return r.json()
        return retry(call, what="drive read")

    def upload(self, folder_id: str, name: str, data: bytes, mime: str) -> str:
        """Create or replace a small file (results only) in the results folder."""
        existing = self.find(folder_id, name)
        meta: dict[str, Any] = {"name": name, "mimeType": mime}
        if not existing:
            meta["parents"] = [folder_id]
        boundary = "rlt-boundary-7f3a"
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{json.dumps(meta)}\r\n--{boundary}\r\nContent-Type: {mime}\r\n\r\n").encode() + data + \
            f"\r\n--{boundary}--".encode()
        headers = self._h()
        headers["Content-Type"] = f"multipart/related; boundary={boundary}"
        if existing:
            url = f"{self.base}/upload/drive/v3/files/{existing['id']}"
            method = "PATCH"
        else:
            url = f"{self.base}/upload/drive/v3/files"
            method = "POST"

        def call():
            r = requests.request(method, url, params={"uploadType": "multipart", "supportsAllDrives": "true",
                                                      "fields": "id"},
                                 data=body, headers=headers, timeout=300)
            r.raise_for_status()
            return r.json()["id"]
        return retry(call, what="drive upload")

    def upload_json(self, folder_id: str, name: str, obj: Any) -> str:
        return self.upload(folder_id, name, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json")
