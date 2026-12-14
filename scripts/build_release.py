from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from sign_manifest import sign_release_manifest


ROOT = Path(__file__).resolve().parents[1]


def to_numeric_windows_version(version: str) -> str:
    """Extracts a 4-part numeric Windows version (major.minor.patch.0) from a semver/prerelease string."""
    core = version.strip().lstrip("vV").split("-", 1)[0].split("+", 1)[0]
    parts = [p for p in core.split(".") if re.fullmatch(r"\d+", p)]
    while len(parts) < 4:
        parts.append("0")
    return ".".join(parts[:4])


def find_iscc() -> str | None:
    candidates = [
        shutil.which("iscc"),
        shutil.which("ISCC"),
        r"C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
        r"C:\Program Files\Inno Setup 7\ISCC.exe",
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return str(c)
    return None


def main() -> int:
    version = (ROOT / "version.txt").read_text(encoding="utf-8").strip()
    numeric_version = to_numeric_windows_version(version)
    print(f"Building VEGA v{version} (Windows numeric version {numeric_version})...")

    # 1. PyInstaller standalone bundle
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "VEGA.spec"],
        cwd=ROOT,
        check=True,
    )

    # 2. Inno Setup installer -> dist/release/Vega-Setup-{version}.exe
    iscc = find_iscc()
    if not iscc:
        raise RuntimeError("Inno Setup (ISCC.exe) not found. Install Inno Setup 6 or 7 and retry.")

    subprocess.run(
        [
            iscc,
            f"/DMyAppVersion={version}",
            f"/DMyNumericVersion={numeric_version}",
            str(ROOT / "installer" / "vega.iss"),
        ],
        cwd=ROOT,
        check=True,
    )

    installer_path = ROOT / "dist" / "release" / f"Vega-Setup-{version}.exe"
    if not installer_path.exists():
        raise FileNotFoundError(f"Expected installer not found at {installer_path}")

    # 3. Optional manifest signing if VEGA_PRIVATE_KEY_FILE is provided
    key_file = os.environ.get("VEGA_PRIVATE_KEY_FILE")
    if key_file and Path(key_file).exists():
        priv_b64 = Path(key_file).read_text(encoding="utf-8").strip()
        sign_release_manifest(
            installer_path,
            version,
            priv_b64,
            ROOT / "dist" / "release" / "manifest.json",
        )
    else:
        print("VEGA_PRIVATE_KEY_FILE not set; skipping manifest signing.")

    print(f"Release build complete: {installer_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
