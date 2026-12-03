"""Chunked AES-256-GCM for audio files at rest.

Files are encrypted in fixed-size chunks so they can be written while the upload streams in
and read back in ranges (the audio player seeks) without holding a whole file in memory.

Layout::

    header = b"MRM1" | len(key_id) (1 byte) | key_id | nonce prefix (8) | chunk size (4, BE)
    chunk  = AES-GCM(key, nonce = prefix | index (4, BE), plaintext,
                     aad = header | final flag (1 byte))

The header in the AAD binds every chunk to its key id and nonce prefix; the final flag makes a
truncated file fail to decrypt instead of silently ending early.
"""

import os
import struct
from collections.abc import Iterator

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"MRM1"
TAG_SIZE = 16
DEFAULT_CHUNK_SIZE = 64 * 1024


class DecryptionError(Exception):
    pass


def _header(key_id: str, prefix: bytes, chunk_size: int) -> bytes:
    kid = key_id.encode()
    return MAGIC + bytes([len(kid)]) + kid + prefix + struct.pack(">I", chunk_size)


def _nonce(prefix: bytes, index: int) -> bytes:
    return prefix + struct.pack(">I", index)


class ChunkEncryptor:
    """Feed plaintext with update(), then call finalize(). Both return ciphertext to write."""

    def __init__(self, key_id: str, key: bytes, chunk_size: int = DEFAULT_CHUNK_SIZE):
        self._aead = AESGCM(key)
        self._prefix = os.urandom(8)
        self._chunk_size = chunk_size
        self._header = _header(key_id, self._prefix, chunk_size)
        self._buffer = bytearray()
        self._index = 0
        self._started = False
        self._done = False

    def update(self, data: bytes) -> bytes:
        out = bytearray()
        if not self._started:
            out += self._header
            self._started = True
        self._buffer += data
        # Keep at least one chunk back: only finalize() knows which chunk is the last.
        while len(self._buffer) > self._chunk_size:
            out += self._seal(bytes(self._buffer[: self._chunk_size]), final=False)
            del self._buffer[: self._chunk_size]
        return bytes(out)

    def finalize(self) -> bytes:
        if self._done:
            raise RuntimeError("already finalized")
        self._done = True
        out = bytearray()
        if not self._started:
            out += self._header
            self._started = True
        out += self._seal(bytes(self._buffer), final=True)
        self._buffer.clear()
        return bytes(out)

    def _seal(self, plaintext: bytes, final: bool) -> bytes:
        aad = self._header + (b"\x01" if final else b"\x00")
        sealed = self._aead.encrypt(_nonce(self._prefix, self._index), plaintext, aad)
        self._index += 1
        return sealed


class EncryptedFile:
    """Random access to the plaintext of an encrypted file."""

    def __init__(self, path: str, keys: dict[str, bytes]):
        self._path = path
        with open(path, "rb") as f:
            head = f.read(4 + 1 + 255 + 8 + 4)
        if head[:4] != MAGIC:
            raise DecryptionError("not a murmur encrypted file")
        kid_len = head[4]
        kid = head[5 : 5 + kid_len].decode()
        pos = 5 + kid_len
        self._prefix = head[pos : pos + 8]
        (self._chunk_size,) = struct.unpack(">I", head[pos + 8 : pos + 12])
        self._header = head[: pos + 12]
        if kid not in keys:
            raise DecryptionError(f"unknown key id {kid!r}")
        self._aead = AESGCM(keys[kid])

        body = os.path.getsize(path) - len(self._header)
        sealed_chunk = self._chunk_size + TAG_SIZE
        self._chunks = max(1, -(-body // sealed_chunk))
        self.size = body - self._chunks * TAG_SIZE
        if self.size < 0:
            raise DecryptionError("file too short")

    def read(self, start: int = 0, end: int | None = None) -> Iterator[bytes]:
        """Yields plaintext bytes [start, end) (end exclusive, default: to the end)."""
        end = self.size if end is None else min(end, self.size)
        if start >= end:
            return
        sealed_chunk = self._chunk_size + TAG_SIZE
        first = start // self._chunk_size
        last = (end - 1) // self._chunk_size
        with open(self._path, "rb") as f:
            for index in range(first, last + 1):
                f.seek(len(self._header) + index * sealed_chunk)
                data = f.read(sealed_chunk)
                final = index == self._chunks - 1
                aad = self._header + (b"\x01" if final else b"\x00")
                try:
                    plain = self._aead.decrypt(_nonce(self._prefix, index), data, aad)
                except Exception as exc:  # InvalidTag
                    raise DecryptionError(f"chunk {index} failed to decrypt") from exc
                chunk_start = index * self._chunk_size
                lo = max(start - chunk_start, 0)
                hi = min(end - chunk_start, len(plain))
                yield plain[lo:hi]
