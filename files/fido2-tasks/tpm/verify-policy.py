#!/usr/bin/python3 -I
"""Check the signed PCR 11 policy before replacing a root unlock slot."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(pin, public_key, signature):
    if pin.read_bytes() != public_key.read_bytes():
        raise ValueError("PCR key differs from the release pin")
    # systemd fingerprints PKCS#1 RSAPublicKey, not SubjectPublicKeyInfo.
    der = subprocess.run(
        ["openssl", "rsa", "-pubin", "-in", pin, "-RSAPublicKey_out", "-outform", "DER"],
        check=True, capture_output=True,
    ).stdout
    policy = json.loads(signature.read_bytes())
    if set(policy) != {"sha256"}:
        raise ValueError("expected only the SHA-256 PCR bank")
    entry, = policy["sha256"]
    if entry["pcrs"] != [11] or entry["pkfp"] != hashlib.sha256(der).hexdigest():
        raise ValueError("expected a signed PCR 11 policy for the release key")
    digest = bytes.fromhex(entry["pol"])
    if len(digest) != 32:
        raise ValueError("invalid policy digest")
    with tempfile.NamedTemporaryFile() as sig:
        sig.write(base64.b64decode(entry["sig"], validate=True))
        sig.flush()
        subprocess.run(["openssl", "dgst", "-sha256", "-verify", pin, "-signature", sig.name],
                       input=digest, stdout=subprocess.DEVNULL, check=True)


if __name__ == "__main__":
    try:
        verify(*(Path(arg) for arg in sys.argv[1:]))
    except (OSError, KeyError, TypeError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Cannot verify PCR policy: {error}")
