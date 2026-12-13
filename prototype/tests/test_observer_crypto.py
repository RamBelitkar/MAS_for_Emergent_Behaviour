"""The observer's copy of the signing code must match mas.net.signing (the observer imports only
mas.contracts, so it carries its own copy)."""

from __future__ import annotations

from observer import crypto

from mas.net import signing


def test_same_canonical_and_signatures(tmp_path) -> None:
    body = {"kind": "batch", "z": [1, 2], "a": {"é": "ü", "n": None}, "t": 3.5}
    assert crypto.canonical(body) == signing.canonical(body)
    s = signing.Signer.generate()
    s.save(tmp_path / "k.ed25519")
    c = crypto.Signer.from_file(tmp_path / "k.ed25519")
    assert c.public == s.public
    data = crypto.canonical(body)
    assert c.sign(data) == s.sign(data)
    key = crypto.decode_public(s.public)
    assert crypto.verify(key, data, s.sign(data))
    assert signing.verify(signing.decode_public(c.public), data, c.sign(data))
    assert not crypto.verify(key, data + b"x", s.sign(data))
    (tmp_path / "k.pub").write_text(s.public)
    assert bytes(crypto.decode_public("ed25519:file:k.pub", tmp_path)) == bytes(key)
