import os
import random

import pytest

from app.crypto import ChunkEncryptor, DecryptionError, EncryptedFile

KEY = os.urandom(32)
CHUNK = 64


def encrypt_to(path, data: bytes, pieces: int = 3) -> None:
    enc = ChunkEncryptor("k1", KEY, chunk_size=CHUNK)
    out = bytearray()
    step = max(1, len(data) // pieces)
    for i in range(0, len(data), step):
        out += enc.update(data[i : i + step])
    out += enc.finalize()
    path.write_bytes(bytes(out))


@pytest.mark.parametrize("size", [0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 3 * CHUNK, 3 * CHUNK + 17])
def test_roundtrip_and_ranges(tmp_path, size):
    data = os.urandom(size)
    path = tmp_path / "f.enc"
    encrypt_to(path, data)
    f = EncryptedFile(str(path), {"k1": KEY})
    assert f.size == size
    assert b"".join(f.read()) == data
    rng = random.Random(size)
    for _ in range(50):
        a = rng.randint(0, size)
        b = rng.randint(a, size)
        assert b"".join(f.read(a, b)) == data[a:b]


def test_tampering_is_detected(tmp_path):
    path = tmp_path / "f.enc"
    encrypt_to(path, os.urandom(200))
    raw = bytearray(path.read_bytes())
    raw[-30] ^= 1
    path.write_bytes(bytes(raw))
    with pytest.raises(DecryptionError):
        b"".join(EncryptedFile(str(path), {"k1": KEY}).read())


def test_truncation_at_chunk_boundary_is_detected(tmp_path):
    path = tmp_path / "f.enc"
    encrypt_to(path, os.urandom(3 * CHUNK + 5))
    raw = path.read_bytes()
    # Drop the final (short) chunk: the remaining last chunk was sealed as "not final".
    path.write_bytes(raw[: -(5 + 16)])
    with pytest.raises(DecryptionError):
        b"".join(EncryptedFile(str(path), {"k1": KEY}).read())


def test_wrong_or_unknown_key(tmp_path):
    path = tmp_path / "f.enc"
    encrypt_to(path, b"hello")
    with pytest.raises(DecryptionError):
        EncryptedFile(str(path), {"k2": KEY})
    with pytest.raises(DecryptionError):
        b"".join(EncryptedFile(str(path), {"k1": os.urandom(32)}).read())
