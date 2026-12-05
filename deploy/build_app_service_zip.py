"""Produce an App Service ZIP from an allowlist and verified learning media."""

import argparse
import json
from pathlib import Path
import sys
from zipfile import ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "database" / "scripts"))
from stage_deployment_media import CONTENT, verify, verify_package


def build(destination):
    destination = destination.resolve()
    dist = ROOT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise ValueError("Build the production frontend before creating the ZIP")
    manifest = json.loads((CONTENT / "manifest.json").read_text(encoding="utf-8"))
    verify_package(manifest)

    include = [
        ROOT / name for name in (
            "backend/requirements.txt", "deploy/constraints.txt",
            "deploy/app_service.py", "deploy/app_service_start.py",
        )
    ]
    for directory, suffixes in (
        ("backend/app", {".py", ".json"}),
        ("shared", {".json"}),
        ("frontend/dist", {".html", ".js", ".css", ".json", ".webp", ".png", ".svg",
                           ".jpg", ".jpeg", ".ico", ".webmanifest", ".woff", ".woff2"}),
    ):
        base = ROOT / directory
        include.extend(path for path in base.rglob("*") if path.is_file() and path.suffix in suffixes)

    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as file, ZipFile(file, "w", compression=ZIP_STORED) as archive:
        for path in sorted(include):
            relative = path.relative_to(ROOT)
            verified_android_links = relative.as_posix() == "frontend/dist/.well-known/assetlinks.json"
            hidden = any(part.startswith(".") for part in relative.parts)
            if not path.resolve(strict=True).is_relative_to(ROOT) or (hidden and not verified_android_links):
                raise ValueError(f"Unexpected deployment path: {relative}")
            archive.write(path, relative.as_posix())
        archive.writestr("requirements.txt", "-r backend/requirements.txt\n-c deploy/constraints.txt\n")
        for entry in manifest["assets"]:
            archive.writestr(entry["path"], verify(ROOT / entry["path"], entry))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    build(parser.parse_args().output)
