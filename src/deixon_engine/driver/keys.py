"""ed25519 driver keys: keygen, sign, verify.

Keys are hex strings (64 chars public, 64 private seed). The private key
never enters the workspace; ``keygen`` writes it 0600 wherever the driver
runs, and ``sign`` runs host-side over a payload file.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (Encoding, NoEncryption, PrivateFormat,
                                                           PublicFormat)


def keygen() -> tuple[str, str]:
    """A fresh (private_hex, public_hex) pair."""
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    return (priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()).hex(),
            pub.public_bytes(Encoding.Raw, PublicFormat.Raw).hex())


def write_keypair(directory: str | Path, key_id: str | None = None) -> dict:
    """Write driver.key (0600) + driver.pub ({"key_id", "public_key"})."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    priv_hex, pub_hex = keygen()
    kid = key_id or f"driver-{secrets.token_hex(4)}"
    key_file, pub_file = directory / "driver.key", directory / "driver.pub"
    fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f'{{"key_id": "{kid}", "private_key": "{priv_hex}"}}\n')
    pub_file.write_text(f'{{"key_id": "{kid}", "public_key": "{pub_hex}"}}\n')
    return {"key_id": kid, "private": str(key_file), "public": str(pub_file)}


def sign_bytes(private_hex: str, data: bytes) -> str:
    try:
        priv = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_hex))
    except ValueError:
        raise ValueError("private key is not 64 hex chars")
    return priv.sign(data).hex()


def verify_bytes(public_hex: str, data: bytes, signature_hex: str) -> bool:
    try:
        pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex))
        sig = bytes.fromhex(signature_hex)
    except ValueError:
        return False
    try:
        pub.verify(sig, data)
        return True
    except InvalidSignature:
        return False
