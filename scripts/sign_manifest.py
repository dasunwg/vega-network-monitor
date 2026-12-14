from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def compute_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def generate_keypair(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    private_key = Ed25519PrivateKey.generate()
    priv_b64 = base64.b64encode(
        private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    ).decode("ascii")
    pub_b64 = base64.b64encode(
        private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    ).decode("ascii")

    priv_path = out_dir / "vega_release_private.key"
    pub_path = out_dir / "vega_release_public.key"
    priv_path.write_text(priv_b64, encoding="utf-8")
    pub_path.write_text(pub_b64, encoding="utf-8")
    print(f"Private key (KEEP SECRET, outside repo): {priv_path}")
    print(f"Public key (embed in verification_service.py): {pub_b64}")


def sign_release_manifest(installer_path: Path, version: str, private_key_b64: str, out_path: Path) -> Path:
    sha256 = compute_sha256(installer_path)
    payload = {
        "version": version.strip().lstrip("vV"),
        "filename": installer_path.name,
        "sha256": sha256,
        "size": installer_path.stat().st_size,
    }
    payload_bytes = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    private_key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_key_b64.strip()))
    sig_b64 = base64.b64encode(private_key.sign(payload_bytes)).decode("ascii")

    manifest = {"payload": payload, "signature": sig_b64}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Signed manifest written to {out_path} (SHA-256: {sha256})")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="VEGA release manifest signing utility")
    parser.add_argument("--generate-keys", type=Path, help="Generate Ed25519 keypair in directory")
    parser.add_argument("--installer", type=Path, help="Path to Vega-Setup-{version}.exe")
    parser.add_argument("--version", type=str, help="Release semantic version (e.g. 2.0.0-beta.1)")
    parser.add_argument("--private-key-file", type=Path, help="Path to base64 Ed25519 private key")
    parser.add_argument("--out", type=Path, default=Path("dist/release/manifest.json"))
    args = parser.parse_args()

    if args.generate_keys:
        generate_keypair(args.generate_keys)
        return 0

    if not (args.installer and args.version and args.private_key_file):
        parser.error("--installer, --version, and --private-key-file are required when signing.")

    priv_b64 = args.private_key_file.read_text(encoding="utf-8").strip()
    sign_release_manifest(args.installer, args.version, priv_b64, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
