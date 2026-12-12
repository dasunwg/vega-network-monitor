from __future__ import annotations

import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.core.update_manager import is_newer_version
from src.services.verification_service import VerificationService


def _pub_b64(private_key: Ed25519PrivateKey) -> str:
    return base64.b64encode(
        private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    ).decode("ascii")


def _sign_manifest(private_key: Ed25519PrivateKey, payload: dict) -> str:
    payload_bytes = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    sig_b64 = base64.b64encode(private_key.sign(payload_bytes)).decode("ascii")
    return json.dumps({"payload": payload, "signature": sig_b64})


def test_semver_comparison_prevents_downgrades() -> None:
    assert is_newer_version("1.0.5", "1.1.0") is True
    assert is_newer_version("1.1.0", "1.0.5") is False
    assert is_newer_version("1.9.0", "1.10.0") is True
    assert is_newer_version("1.1.0", "1.1.0") is False
    assert is_newer_version("1.1.0", "1.0.9") is False
    assert is_newer_version("1.0.0", "v1.2.0") is True


def test_verification_accepts_valid_signed_manifest(tmp_path: Path) -> None:
    private_key = Ed25519PrivateKey.generate()
    public_b64 = _pub_b64(private_key)

    installer = tmp_path / "Vega-Setup-1.1.0.exe"
    installer.write_bytes(b"fake-installer-binary-content")
    sha256 = VerificationService.compute_sha256(installer)

    payload = {"version": "1.1.0", "sha256": sha256, "size": installer.stat().st_size}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(_sign_manifest(private_key, payload), encoding="utf-8")

    verifier = VerificationService(public_key_b64=public_b64)
    result = verifier.verify_installer(installer, manifest, expected_version="1.1.0")
    assert result.valid is True
    assert result.signature_valid is True


def test_verification_rejects_tampered_installer(tmp_path: Path) -> None:
    private_key = Ed25519PrivateKey.generate()
    public_b64 = _pub_b64(private_key)

    installer = tmp_path / "Vega-Setup-1.1.0.exe"
    installer.write_bytes(b"original-content")
    sha256 = VerificationService.compute_sha256(installer)

    payload = {"version": "1.1.0", "sha256": sha256, "size": installer.stat().st_size}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(_sign_manifest(private_key, payload), encoding="utf-8")

    installer.write_bytes(b"tampered-content")  # same length (16 bytes), different SHA-256

    verifier = VerificationService(public_key_b64=public_b64)
    result = verifier.verify_installer(installer, manifest, expected_version="1.1.0")
    assert result.valid is False
    assert "mismatch" in result.message.lower()


def test_verification_rejects_missing_or_invalid_size(tmp_path: Path) -> None:
    private_key = Ed25519PrivateKey.generate()
    public_b64 = _pub_b64(private_key)

    installer = tmp_path / "Vega-Setup-1.1.0.exe"
    installer.write_bytes(b"valid-installer-bytes")
    sha256 = VerificationService.compute_sha256(installer)

    for bad_payload in (
        {"version": "1.1.0", "sha256": sha256},
        {"version": "1.1.0", "sha256": sha256, "size": None},
        {"version": "1.1.0", "sha256": sha256, "size": 0},
        {"version": "1.1.0", "sha256": sha256, "size": -5},
        {"version": "1.1.0", "sha256": sha256, "size": True},
        {"version": "1.1.0", "sha256": sha256, "size": False},
        {"version": "1.1.0", "sha256": sha256, "size": "21"},
    ):
        manifest = tmp_path / "manifest.json"
        manifest.write_text(_sign_manifest(private_key, bad_payload), encoding="utf-8")
        verifier = VerificationService(public_key_b64=public_b64)
        result = verifier.verify_installer(installer, manifest, expected_version="1.1.0")
        assert result.valid is False
        assert result.signature_valid is True
        assert "size" in result.message.lower()


def test_verification_rejects_incorrect_size(tmp_path: Path) -> None:
    private_key = Ed25519PrivateKey.generate()
    public_b64 = _pub_b64(private_key)

    installer = tmp_path / "Vega-Setup-1.1.0.exe"
    installer.write_bytes(b"actual-content")
    sha256 = VerificationService.compute_sha256(installer)

    payload = {"version": "1.1.0", "sha256": sha256, "size": installer.stat().st_size + 10}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(_sign_manifest(private_key, payload), encoding="utf-8")

    verifier = VerificationService(public_key_b64=public_b64)
    result = verifier.verify_installer(installer, manifest, expected_version="1.1.0")
    assert result.valid is False
    assert result.signature_valid is True
    assert "size mismatch" in result.message.lower()


def test_verification_rejects_malformed_manifests(tmp_path: Path) -> None:
    private_key = Ed25519PrivateKey.generate()
    public_b64 = _pub_b64(private_key)

    installer = tmp_path / "Vega-Setup-1.1.0.exe"
    installer.write_bytes(b"actual-content")
    manifest = tmp_path / "manifest.json"
    verifier = VerificationService(public_key_b64=public_b64)

    for raw in ("[]", '{"payload": [], "signature": "abc"}', '{"payload": "bad", "signature": "abc"}', "{not-json"):
        manifest.write_text(raw, encoding="utf-8")
        result = verifier.verify_installer(installer, manifest, expected_version="1.1.0")
        assert result.valid is False
        assert result.signature_valid is False


def test_verification_rejects_invalid_signature(tmp_path: Path) -> None:
    signing_key = Ed25519PrivateKey.generate()
    other_key = Ed25519PrivateKey.generate()
    wrong_public_b64 = _pub_b64(other_key)

    installer = tmp_path / "Vega-Setup-1.1.0.exe"
    installer.write_bytes(b"valid-installer-content")
    sha256 = VerificationService.compute_sha256(installer)

    payload = {"version": "1.1.0", "sha256": sha256, "size": installer.stat().st_size}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(_sign_manifest(signing_key, payload), encoding="utf-8")

    verifier = VerificationService(public_key_b64=wrong_public_b64)
    result = verifier.verify_installer(installer, manifest, expected_version="1.1.0")
    assert result.valid is False
    assert result.signature_valid is False
    assert "signature" in result.message.lower()
