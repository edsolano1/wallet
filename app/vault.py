"""
The files that hold his money details (bill amounts, account numbers, what he bought), kept
out of the public repo. Each is committed only as an encrypted copy in private/, sealed with
DB_KEY; the plain file stays on this computer and on the build machine.

    python -m app.vault open    write the plain files from private/ (the build does this first)
    python -m app.vault seal    re-encrypt any plain file that changed (run before committing)

Needs only DB_KEY, and imports nothing else from the app, so it runs before wallet.py exists.
"""
import base64
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = ROOT / "private"
FILES = ["app/wallet.py", "app/brands.json", "WALLET-RULES.md"]


def _key() -> bytes:
    raw = os.environ["DB_KEY"].strip()
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def _sealed(name: str) -> Path:
    return PRIVATE / (Path(name).name + ".enc")


def _unseal(blob: bytes) -> bytes:
    return AESGCM(_key()).decrypt(blob[:12], blob[12:], None)


def open_all() -> None:
    for name in FILES:
        (ROOT / name).write_bytes(_unseal(_sealed(name).read_bytes()))
        print("opened", name)


def seal_all() -> None:
    PRIVATE.mkdir(exist_ok=True)
    for name in FILES:
        plain, out = (ROOT / name).read_bytes(), _sealed(name)
        # Same content keeps the same file, so an unchanged file never shows up as a change.
        if out.exists() and _unseal(out.read_bytes()) == plain:
            continue
        nonce = os.urandom(12)
        out.write_bytes(nonce + AESGCM(_key()).encrypt(nonce, plain, None))
        print("sealed", name)


if __name__ == "__main__":
    {"open": open_all, "seal": seal_all}[sys.argv[1]]()
