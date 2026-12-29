"""Offline licence verification (Ed25519 signed keys) for Nettoyeur de Disque Pro.

Key format: NDD1.<base64url(payload JSON)>.<base64url(signature)>
payload: {"email": "...", "plan": "pro", "issued": "YYYY-MM-DD", "exp": "YYYY-MM-DD" | "never", "name": "..."}

The public key below pairs with license_private.pem (kept out of the build).
Generate keys with: python make_license.py <email> [--name X] [--exp 2027-12-31]
"""
from __future__ import annotations

import base64
import json
from datetime import date

PUBLIC_KEY_B64 = "5DjL9kXIJCdcOVSc8kMqvgRdflOKFzrMS11yfRklZFc="
PREFIX = "NDD1"

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
except Exception:  # pragma: no cover - verification simply fails closed
    Ed25519PublicKey = None


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def verify_key(key: str) -> dict | None:
    """Return the decoded payload when the signature and expiry are valid."""
    if Ed25519PublicKey is None or not isinstance(key, str):
        return None
    parts = key.strip().split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        return None
    try:
        payload_bytes = _b64d(parts[1])
        signature = _b64d(parts[2])
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception:
        return None
    try:
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY_B64))
        pub.verify(signature, parts[1].encode("ascii"))
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("plan") != "pro":
        return None
    exp = payload.get("exp")
    if isinstance(exp, str) and exp != "never":
        try:
            year, month, day = (int(part) for part in exp.split("-"))
            if date(year, month, day) < date.today():
                return None
        except (ValueError, TypeError):
            return None
    return payload


def status(key: str) -> tuple[bool, str]:
    """Return (is_pro, human readable status)."""
    if not key or not key.strip():
        return False, "Version gratuite — aucune licence activée."
    payload = verify_key(key)
    if payload is None:
        return False, "Clé invalide ou expirée."
    email = payload.get("email") or "client"
    exp = payload.get("exp") or "never"
    expiry_txt = "à vie" if exp == "never" else f"valide jusqu'au {exp}"
    return True, f"Licence Pro active — {email} ({expiry_txt})."


def build_key(private_pem_path: str, payload: dict) -> str:
    """Sign a payload with the private key file (used by make_license.py only)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    with open(private_pem_path, "rb") as handle:
        private_key = serialization.load_pem_private_key(handle.read(), password=None)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise ValueError("Clé privée Ed25519 attendue")
    payload_text = _b64e(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signature = private_key.sign(payload_text.encode("ascii"))
    return f"{PREFIX}.{payload_text}.{_b64e(signature)}"
