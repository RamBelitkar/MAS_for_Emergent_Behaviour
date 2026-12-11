"""Ed25519 identities and envelope signatures (README_NETWORK_SECURITY §3-4).

Private keys are files holding the 32-byte seed in hex (``keys/<id>.ed25519``, mode 600,
git-ignored). Public keys are written ``ed25519:<base64>``; in configs a public key may also be
``ed25519:file:<path>``, read from a local file (development setups made by ``mas.keys``).
Signatures cover the canonical JSON (sorted keys, no whitespace) of everything but the
signature itself.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey

from mas.contracts.net import Hello, NetEnvelope

PREFIX = "ed25519:"


class KeyFileError(ValueError):
    pass


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def encode_public(key: VerifyKey) -> str:
    return PREFIX + base64.b64encode(bytes(key)).decode()


def decode_public(spec: str, base: Path | None = None) -> VerifyKey:
    if not spec.startswith(PREFIX):
        raise KeyFileError(f"not an ed25519 key: {spec[:20]}")
    rest = spec[len(PREFIX) :]
    if rest.startswith("file:"):
        path = Path(rest[5:])
        if not path.is_absolute() and base is not None:
            path = base / path
        if not path.exists():
            raise KeyFileError(f"public key file {path} not found (create it with python -m mas.keys new)")
        return decode_public(path.read_text().strip(), base)
    try:
        raw = base64.b64decode(rest, validate=True)
        return VerifyKey(raw)
    except Exception as exc:
        raise KeyFileError(f"bad ed25519 public key: {exc}") from None


class Signer:
    def __init__(self, key: SigningKey) -> None:
        self.key = key
        self.public = encode_public(key.verify_key)

    @classmethod
    def generate(cls) -> Signer:
        return cls(SigningKey.generate())

    @classmethod
    def from_file(cls, path: Path | str) -> Signer:
        p = Path(path)
        if not p.exists():
            raise KeyFileError(f"identity key {p} not found (create it with python -m mas.keys new)")
        return cls(SigningKey(bytes.fromhex(p.read_text().strip())))

    def save(self, private_path: Path | str) -> Path:
        """Write the private seed (mode 600) and ``<name>.pub`` next to it; returns the .pub path."""
        p = Path(private_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(bytes(self.key).hex() + "\n")
        pub = p.with_suffix(".pub")
        pub.write_text(self.public + "\n")
        return pub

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


def _body(model: NetEnvelope | Hello) -> bytes:
    return canonical(model.model_dump(mode="json", exclude={"signature"}))


def sign_envelope(env: NetEnvelope, signer: Signer) -> NetEnvelope:
    return env.model_copy(update={"signature": signer.sign(_body(env))})


def verify_envelope(env: NetEnvelope, key: VerifyKey) -> bool:
    return verify(key, _body(env), env.signature)


def sign_hello(hello: Hello, signer: Signer) -> Hello:
    return hello.model_copy(update={"signature": signer.sign(_body(hello))})


def verify_hello(hello: Hello, key: VerifyKey) -> bool:
    return verify(key, _body(hello), hello.signature)
