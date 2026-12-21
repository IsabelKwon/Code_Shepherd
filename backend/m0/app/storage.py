"""
Storage abstraction layer

Switch backends with the STORAGE_BACKEND environment variable:
  local  — local filesystem (default in development)
  gcs    — Google Cloud Storage (shared team environment)
"""

from __future__ import annotations

import asyncio
import os
from abc import ABC, abstractmethod
from pathlib import Path

import aiofiles
import aiofiles.os


class Storage(ABC):
    @abstractmethod
    async def save(self, path: str, content: bytes) -> str:
        """Save a file and return the saved path (or GCS URI)."""

    @abstractmethod
    async def load(self, path: str) -> bytes:
        """Return the saved file as bytes."""

    @abstractmethod
    async def exists(self, path: str) -> bool:
        """Check whether a file exists at the path."""

    @abstractmethod
    async def delete(self, path: str) -> None:
        """Delete a file. Does not raise an error if it is missing."""

    @abstractmethod
    async def list_prefix(self, prefix: str) -> list[str]:
        """Return every path that starts with prefix."""


class LocalStorage(Storage):
    """Storage based on the local filesystem (development / when GCS is not set up)."""

    def __init__(self, base_dir: str | None = None) -> None:
        self.base_dir = Path(
            base_dir or os.getenv("LOCAL_STORAGE_PATH", "./data/storage")
        ).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_path(self, path: str) -> Path:
        full_path = (self.base_dir / path).resolve()
        if full_path != self.base_dir and self.base_dir not in full_path.parents:
            raise ValueError(f"Path is outside storage base: {path}")
        return full_path

    async def save(self, path: str, content: bytes) -> str:
        full_path = self._resolve_path(path)
        await asyncio.to_thread(full_path.parent.mkdir, parents=True, exist_ok=True)
        async with aiofiles.open(full_path, "wb") as f:
            await f.write(content)
        return str(full_path)

    async def load(self, path: str) -> bytes:
        full_path = self._resolve_path(path)
        if not await aiofiles.os.path.exists(full_path):
            raise FileNotFoundError(f"File not found in storage: {path}")
        async with aiofiles.open(full_path, "rb") as f:
            return await f.read()

    async def exists(self, path: str) -> bool:
        return await aiofiles.os.path.exists(self._resolve_path(path))

    async def delete(self, path: str) -> None:
        full_path = self._resolve_path(path)
        try:
            await aiofiles.os.remove(full_path)
        except FileNotFoundError:
            pass

    async def list_prefix(self, prefix: str) -> list[str]:
        base = self._resolve_path(prefix)
        parent = base.parent if not str(base).endswith("/") else base
        if not parent.exists():
            return []
        return [
            str(p.relative_to(self.base_dir))
            for p in parent.rglob("*")
            if p.is_file() and str(p.relative_to(self.base_dir)).startswith(prefix)
        ]


class GCSStorage(Storage):
    """Storage based on Google Cloud Storage (shared team environment)."""

    def __init__(
        self,
        bucket_name: str | None = None,
        key_path: str | None = None,
    ) -> None:
        from google.cloud import storage as gcs

        self.bucket_name = bucket_name or os.getenv("GCS_BUCKET", "tasklink-kms-storage")
        project = os.getenv("GCS_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT")
        key_file = key_path or os.getenv("GCS_KEY_PATH", "")

        if key_file and os.path.exists(key_file):
            from google.oauth2 import service_account
            credentials = service_account.Credentials.from_service_account_file(key_file)
            self._client = gcs.Client(project=project, credentials=credentials)
        else:
            # ADC: explicitly load the GOOGLE_APPLICATION_CREDENTIALS file (bypasses auto-detection)
            adc_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
            if adc_path and os.path.isfile(adc_path):
                from google.oauth2.credentials import Credentials as UserCredentials
                credentials = UserCredentials.from_authorized_user_file(adc_path)
                self._client = gcs.Client(project=project, credentials=credentials)
            else:
                # Cloud Run: automatic authentication through the metadata server
                self._client = gcs.Client(project=project)

        self._bucket = self._client.bucket(self.bucket_name)

    async def save(self, path: str, content: bytes) -> str:
        blob = self._bucket.blob(path)
        await asyncio.to_thread(blob.upload_from_string, content)
        return f"gs://{self.bucket_name}/{path}"

    async def load(self, path: str) -> bytes:
        blob = self._bucket.blob(path)
        exists = await asyncio.to_thread(blob.exists)
        if not exists:
            raise FileNotFoundError(f"File not found in GCS: gs://{self.bucket_name}/{path}")
        return await asyncio.to_thread(blob.download_as_bytes)

    async def exists(self, path: str) -> bool:
        blob = self._bucket.blob(path)
        return await asyncio.to_thread(blob.exists)

    async def delete(self, path: str) -> None:
        blob = self._bucket.blob(path)
        try:
            await asyncio.to_thread(blob.delete)
        except Exception:
            pass

    async def list_prefix(self, prefix: str) -> list[str]:
        blobs = await asyncio.to_thread(
            lambda: list(self._client.list_blobs(self.bucket_name, prefix=prefix))
        )
        return [b.name for b in blobs]


def get_storage() -> Storage:
    """Return the Storage implementation for the STORAGE_BACKEND environment variable."""
    backend = os.getenv("STORAGE_BACKEND", "local").lower()
    if backend == "local":
        return LocalStorage()
    if backend == "gcs":
        return GCSStorage()
    raise NotImplementedError(f"Unsupported STORAGE_BACKEND: {backend} (local or gcs)")
