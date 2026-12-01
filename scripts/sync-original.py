#!/usr/bin/env python3
"""Mirror the latest stable upstream OSPI OTA and update the Launcher catalog."""
import hashlib
import json
import re
import struct
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = 'esp32-si4732/ats-mini'
BLOB_URL = 'https://api.github.com/repos/wendells01/ats-mini-hub/git/blobs/'


def version_tuple(tag):
    if not re.fullmatch(r'v\d+\.\d+(?:\.\d+)?', tag):
        raise ValueError(f'Unsupported version tag: {tag!r}')
    parts = tuple(int(x) for x in tag[1:].split('.'))
    return parts + (0,) * (3 - len(parts))


def validate_image(data):
    if not 100_000 <= len(data) <= 4 * 1024 * 1024:
        raise ValueError('Unexpected OTA image size')
    if len(data) < 24 or data[0] != 0xe9 or not 1 <= data[1] <= 16:
        raise ValueError('Invalid ESP image header')
    if struct.unpack_from('<H', data, 12)[0] != 9:
        raise ValueError('Expected an ESP32-S3 image')
    if data[23] not in (0, 1):
        raise ValueError('Invalid image hash flag')
    pos, checksum = 24, 0xef
    for _ in range(data[1]):
        if pos + 8 > len(data):
            raise ValueError('Truncated segment header')
        _, length = struct.unpack_from('<II', data, pos)
        pos += 8
        if not length or pos + length > len(data):
            raise ValueError('Invalid segment length')
        for byte in data[pos:pos + length]:
            checksum ^= byte
        pos += length
    end = (pos + 16) & ~15
    if end + 32 * data[23] != len(data) or data[end - 1] != checksum:
        raise ValueError('Invalid image length or checksum')
    if data[23] and hashlib.sha256(data[:end]).digest() != data[end:]:
        raise ValueError('Invalid appended image hash')


def main():
    release = json.loads(subprocess.check_output(['gh', 'api', f'repos/{REPO}/releases/latest']))
    if release['draft'] or release['prerelease']:
        raise ValueError('Release is not stable')
    tag = release['tag_name']
    new_version = version_tuple(tag)
    catalog_path = ROOT / 'ats-mini-ota.json'
    catalog = json.loads(catalog_path.read_text())
    items = [item for item in catalog['items'] if item['fid'] == 'ats-mini-original']
    versions = catalog['details']['ats-mini-original']['versions']
    if len(items) != 1 or not versions:
        raise ValueError('Invalid original catalog entries')
    current = versions[0]['version']
    if items[0]['version'] != current:
        raise ValueError('Catalog versions disagree')
    if new_version <= version_tuple(current):
        print(f'No update: current {current}, upstream {tag}')
        return
    name = f'ats-mini-{tag}-ospi-ota.bin'
    assets = [asset for asset in release['assets'] if asset['name'] == name]
    if len(assets) != 1:
        raise ValueError(f'Expected exactly one asset {name}')
    asset = assets[0]
    expected_url = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
    if asset['browser_download_url'] != expected_url or asset.get('state') != 'uploaded':
        raise ValueError('Unexpected asset URL or state')
    digest = asset.get('digest') or ''
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise ValueError('Missing or invalid upstream SHA-256')
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run(['gh', 'release', 'download', tag, '-R', REPO, '-p', name, '-D', temp], check=True)
        data = (Path(temp) / name).read_bytes()
    if len(data) != asset['size'] or hashlib.sha256(data).hexdigest() != digest[7:]:
        raise ValueError('Asset size or SHA-256 mismatch')
    validate_image(data)
    blob = hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()
    entry = {'version': tag, 'published_at': release['published_at'], 'file': expected_url,
             'image_size': len(data), 'app_offset': 0, 'app_size': len(data),
             'direct_file': BLOB_URL + blob}
    if any(v['version'] == tag for v in versions):
        raise ValueError('Version already exists elsewhere in catalog')
    path = ROOT / 'firmware-api' / name
    if path.exists() and path.read_bytes() != data:
        raise ValueError('Existing firmware file has different contents')
    versions.insert(0, entry)
    items[0].update(version=tag, file=expected_url)
    path.write_bytes(data)
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + '\n')
    print(f'Updated Original to {tag}; SHA-256 {digest[7:]}; blob {blob}')


if __name__ == '__main__':
    main()
