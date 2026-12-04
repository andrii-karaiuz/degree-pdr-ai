"""Verify the versioned learning content and optionally stage its runtime images."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys


ROOT = Path(__file__).resolve().parents[2]
CONTENT = ROOT / 'database/content/current'
PREFIX = PurePosixPath('database/generated')
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.svg'}


def verify(path, entry):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry['sha256'] or len(data) != entry.get('bytes', len(data)):
        raise ValueError(f'Content checksum or size mismatch: {path.name}')
    return data


def verify_package(manifest, destination=None):
    if (manifest['format'] != 'pdr-application-content-v1' or manifest['contains_personal_data']
            or manifest['contains_user_statistics']):
        raise ValueError('Expected a content-only manifest')
    for entry in manifest['tables']:
        name = entry['file']
        if not re.fullmatch(r'[a-z][a-z_0-9]*\.json', name):
            raise ValueError('Invalid content table filename')
        verify(CONTENT / name, entry)

    assets = {}
    for entry in manifest['assets']:
        path = PurePosixPath(entry['path'])
        if (not path.is_relative_to(PREFIX) or '..' in path.parts or '\\' in entry['path']
                or ':' in entry['path'] or path.suffix.lower() not in IMAGE_SUFFIXES or path in assets):
            raise ValueError('Unexpected runtime media path in manifest')
        source = (ROOT / path).resolve(strict=True)
        if not source.is_relative_to((ROOT / PREFIX).resolve()):
            raise ValueError('Runtime media escapes its source directory')
        assets[path] = (source, entry)

    if destination is not None:
        destination.mkdir(mode=0o755, parents=True, exist_ok=False)
    for path, (source, entry) in assets.items():
        data = verify(source, entry)
        if destination is not None:
            target = destination / path.relative_to(PREFIX)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as file:
                file.write(data)
    return len(assets), sum(entry['bytes'] for _, entry in assets.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', type=Path, help='New media directory to mount read-only at /app/database/generated')
    args = parser.parse_args()
    manifest = json.loads((CONTENT / 'manifest.json').read_text(encoding='utf-8'))
    try:
        count, size = verify_package(manifest, args.destination.resolve() if args.destination else None)
    except (OSError, ValueError, KeyError) as error:
        sys.exit(str(error))
    print(f'{len(manifest["tables"])} content files and {count} media assets verified ({size} media bytes).')


if __name__ == '__main__':
    main()
