from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


# Replace with your real Ed25519 base64 public verification key before shipping.
# Private signing key must NEVER be stored in this repository or packaged executable.
TRUSTED_PUBLIC_KEY_B64 = "HX4C36UB3UqdENgQ+xG7yykOGSXZq0qtSZoOQAFDlNI="


@dataclass(slots=True)
class VerificationResult:
    valid: bool
    sha256: str
    signature_valid: bool
    authenticode_valid: bool | None
    message: str


class VerificationService:
    """Verifies installer SHA-256, signed release manifest, and Windows Authenticode."""

    def __init__(self, public_key_b64: str = TRUSTED_PUBLIC_KEY_B64) -> None:
        self.public_key_b64 = public_key_b64

    @staticmethod
    def compute_sha256(file_path: Path) -> str:
        digest = hashlib.sha256()
        with file_path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest().lower()

    def verify_manifest_signature(self, manifest_bytes: bytes, signature_b64: str) -> bool:
        try:
            raw_key = base64.b64decode(self.public_key_b64)
            public_key = Ed25519PublicKey.from_public_bytes(raw_key)
            sig_bytes = base64.b64decode(signature_b64)
            public_key.verify(sig_bytes, manifest_bytes)
            return True
        except (ValueError, InvalidSignature):
            return False

    @staticmethod
    def verify_windows_authenticode(file_path: Path) -> bool | None:
        if sys.platform != "win32":
            return None
        try:
            cmd = [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-AuthenticodeSignature '{str(file_path)}').Status -eq 'Valid'",
            ]
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                creationflags=creation_flags,
            )
            return res.stdout.strip().lower() == "true"
        except (OSError, subprocess.SubprocessError):
            return False

    def verify_installer(
        self,
        installer_path: Path,
        manifest_path: Path,
        expected_version: str,
    ) -> VerificationResult:
        if not installer_path.exists():
            return VerificationResult(False, "", False, None, "Installer file is missing.")
        if not manifest_path.exists():
            return VerificationResult(False, "", False, None, "Release manifest file is missing.")

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return VerificationResult(False, "", False, None, f"Invalid release manifest: {exc}")

        payload_str = json.dumps(manifest.get("payload", {}), sort_keys=True, separators=(",", ":"))
        sig_b64 = str(manifest.get("signature", ""))
        sig_ok = self.verify_manifest_signature(payload_str.encode("utf-8"), sig_b64)
        if not sig_ok:
            return VerificationResult(False, "", False, None, "Manifest digital signature verification failed.")

        payload = manifest.get("payload", {})
        if str(payload.get("version", "")).lstrip("vV") != expected_version.lstrip("vV"):
            return VerificationResult(False, "", True, None, "Manifest version mismatch.")

        expected_sha256 = str(payload.get("sha256", "")).lower().strip()
        actual_sha256 = self.compute_sha256(installer_path)
        if not expected_sha256 or actual_sha256 != expected_sha256:
            return VerificationResult(
                False,
                actual_sha256,
                True,
                None,
                "SHA-256 checksum mismatch. Installer rejected.",
            )

        auth_ok = self.verify_windows_authenticode(installer_path)
        return VerificationResult(
            valid=True,
            sha256=actual_sha256,
            signature_valid=True,
            authenticode_valid=auth_ok,
            message="Installer integrity and manifest signature verified.",
        )
