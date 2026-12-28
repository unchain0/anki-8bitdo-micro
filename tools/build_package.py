#!/usr/bin/env python3
"""Build and verify the root-layout Anki add-on package."""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path
from typing import NoReturn

ROOT = Path(__file__).resolve().parents[1]
ADDON_DIR = ROOT / "anki_8bitdo_micro"
PACKAGE_NAME = "anki_8bitdo_micro"
FORBIDDEN_PARTS = {"__pycache__"}
REQUIRED_FILES = {
    "manifest.json",
    "__init__.py",
    "controller.py",
    "backends/__init__.py",
    "backends/base.py",
    "backends/gamepad_state.py",
    "backends/linux.py",
    "backends/windows.py",
    "backends/macos.py",
    "LICENSE",
}


def _fail(message: str) -> NoReturn:
    sys.stderr.write(f"{message}\n")
    raise SystemExit(1)


def _version(manifest: dict[str, object]) -> str:
    version = manifest.get("human_version")
    if not isinstance(version, str) or not version:
        _fail("manifest.json has no human_version")
    return version


def _payload_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted(ADDON_DIR.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(ADDON_DIR)
        if relative.name == "meta.json":
            continue
        if FORBIDDEN_PARTS.intersection(relative.parts):
            continue
        if path.suffix in {".pyc", ".pyo"}:
            continue
        files.append(path)
    return files


def _verify_package(package_path: Path) -> None:
    with zipfile.ZipFile(package_path) as archive:
        names = set(archive.namelist())
        missing = REQUIRED_FILES - names
        if missing:
            _fail(f"package is missing required files: {sorted(missing)}")
        manifest_name = "manifest.json"
        forbidden = [
            name
            for name in names
            if name == "meta.json"
            or name.startswith(f"{PACKAGE_NAME}/")
            or FORBIDDEN_PARTS.intersection(Path(name).parts)
            or name.endswith((".pyc", ".pyo"))
        ]
        if forbidden:
            _fail(f"package contains forbidden files: {sorted(forbidden)}")
        manifest = json.loads(archive.read(manifest_name).decode("utf-8"))
        if manifest.get("package") != PACKAGE_NAME or not manifest.get("name"):
            _fail("manifest.json has invalid package metadata")


def build_package(output: Path | None = None) -> Path:
    """Build the .ankiaddon archive and verify its contents."""
    manifest = json.loads((ADDON_DIR / "manifest.json").read_text(encoding="utf-8"))
    version = _version(manifest)
    destination = output or ROOT / "dist" / f"{PACKAGE_NAME}-{version}.ankiaddon"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in _payload_files():
            archive.write(path, path.relative_to(ADDON_DIR).as_posix())
        archive.write(ROOT / "LICENSE", "LICENSE")
    _verify_package(destination)
    return destination


def main() -> int:
    """Parse arguments and build the add-on package."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    destination = build_package(args.output)
    sys.stdout.write(f"{destination}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
