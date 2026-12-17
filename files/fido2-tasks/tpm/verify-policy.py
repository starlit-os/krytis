#!/usr/bin/python3 -I
"""Check the signed PCR 11 policy before replacing a root unlock slot."""
import base64
import hashlib
import json
from pathlib import Path
import sys

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa


def verify(pin, public_key, signature):
    pem = pin.read_bytes()
    if pem != public_key.read_bytes():
        raise ValueError("PCR key differs from the release pin")
    # systemd fingerprints PKCS#1 RSAPublicKey, not SubjectPublicKeyInfo.
    key = serialization.load_pem_public_key(pem)
    if not isinstance(key, rsa.RSAPublicKey):
        raise ValueError("expected an RSA public key")
    der = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.PKCS1)
    policy = json.loads(signature.read_bytes())
    if set(policy) != {"sha256"}:
        raise ValueError("expected only the SHA-256 PCR bank")
    entry, = policy["sha256"]
    if entry["pcrs"] != [11] or entry["pkfp"] != hashlib.sha256(der).hexdigest():
        raise ValueError("expected a signed PCR 11 policy for the release key")
    digest = bytes.fromhex(entry["pol"])
    if len(digest) != 32:
        raise ValueError("invalid policy digest")
    key.verify(base64.b64decode(entry["sig"], validate=True), digest,
               padding.PKCS1v15(), hashes.SHA256())


if __name__ == "__main__":
    try:
        verify(*(Path(arg) for arg in sys.argv[1:]))
    except (OSError, KeyError, TypeError, ValueError, InvalidSignature, UnsupportedAlgorithm) as error:
        sys.exit(f"Cannot verify PCR policy: {error}")
