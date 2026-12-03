import hashlib
import os
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.crypto import ChunkEncryptor, EncryptedFile


class UploadTooLarge(Exception):
    pass


@dataclass
class StagedUpload:
    """An encrypted upload in a temp file, not yet moved to its final place."""

    temp_path: str
    size: int
    sha256: str


class AudioStore:
    """Encrypted audio files under ``<data_dir>/audio``. Storage keys are paths relative
    to the data dir, so the database never holds absolute paths."""

    def __init__(self, data_dir: str, key_id: str, keys: dict[str, bytes]):
        self.data_dir = data_dir
        self.key_id = key_id
        self.keys = keys
        os.makedirs(os.path.join(data_dir, "audio", "tmp"), exist_ok=True)

    @staticmethod
    def storage_key(capture_id: str, ext: str) -> str:
        # The last two ULID characters are random, so files spread evenly.
        return f"audio/{capture_id[-2:]}/{capture_id}.{ext}.enc"

    async def stage(self, chunks: AsyncIterator[bytes], max_bytes: int) -> StagedUpload:
        temp_path = os.path.join(self.data_dir, "audio", "tmp", secrets.token_hex(8))
        encryptor = ChunkEncryptor(self.key_id, self.keys[self.key_id])
        digest = hashlib.sha256()
        size = 0
        try:
            with open(temp_path, "wb") as out:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > max_bytes:
                        raise UploadTooLarge()
                    digest.update(chunk)
                    out.write(encryptor.update(chunk))
                out.write(encryptor.finalize())
                out.flush()
                os.fsync(out.fileno())
        except BaseException:
            self.discard(temp_path)
            raise
        return StagedUpload(temp_path, size, digest.hexdigest())

    def commit(self, staged: StagedUpload, storage_key: str) -> None:
        target = os.path.join(self.data_dir, storage_key)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        os.replace(staged.temp_path, target)

    @staticmethod
    def discard(temp_path: str) -> None:
        try:
            os.remove(temp_path)
        except FileNotFoundError:
            pass

    def remove(self, storage_key: str) -> None:
        try:
            os.remove(os.path.join(self.data_dir, storage_key))
        except FileNotFoundError:
            pass

    def open(self, storage_key: str) -> EncryptedFile:
        return EncryptedFile(os.path.join(self.data_dir, storage_key), self.keys)
