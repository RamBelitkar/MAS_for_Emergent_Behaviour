"""Ed25519 helpers for the ingestion protocol.

The observer imports only ``mas.contracts`` from the town code base (AGENTS.md §3.4), so it
carries this small copy of the signing format: canonical JSON, ``ed25519:<base64>`` keys and
signatures, hex seed files. ``tests/test_observer_crypto.py`` checks that it stays byte-identical
to ``mas.net.signing``.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey

PREFIX = "ed25519:"


class KeyError_(ValueError):
    pass


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def decode_public(spec: str, base: Path | None = None) -> VerifyKey:
    if not spec.startswith(PREFIX):
        raise KeyError_(f"not an ed25519 key: {spec[:20]}")
    rest = spec[len(PREFIX) :]
    if rest.startswith("file:"):
        path = Path(rest[5:])
        if not path.is_absolute() and base is not None:
            path = base / path
        if not path.exists():
            raise KeyError_(f"public key file {path} not found (create it with python -m mas.keys new)")
        return decode_public(path.read_text().strip(), base)
    try:
        return VerifyKey(base64.b64decode(rest, validate=True))
    except Exception as exc:
        raise KeyError_(f"bad ed25519 public key: {exc}") from None


class Signer:
    def __init__(self, key: SigningKey) -> None:
        self.key = key
        self.public = PREFIX + base64.b64encode(bytes(key.verify_key)).decode()

    @classmethod
    def from_file(cls, path: Path | str) -> Signer:
        p = Path(path)
        if not p.exists():
            raise KeyError_(f"identity key {p} not found (python -m mas.keys new --id observer)")
        return cls(SigningKey(bytes.fromhex(p.read_text().strip())))

    def sign(self, data: bytes) -> str:
        return PREFIX + base64.b64encode(self.key.sign(data).signature).decode()


def verify(key: VerifyKey, data: bytes, signature: str) -> bool:
    if not signature.startswith(PREFIX):
        return False
    try:
        key.verify(data, base64.b64decode(signature[len(PREFIX) :], validate=True))
    except (BadSignatureError, ValueError):
        return False
    return True
