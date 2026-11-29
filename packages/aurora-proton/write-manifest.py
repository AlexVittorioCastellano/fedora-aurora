#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Record the pinned GE archive and the packaged ntdll for prepare-proton.py."""
import hashlib
import json
from pathlib import Path
import sys

destination, archive, sources = map(Path, sys.argv[1:4])


def digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


manifest = {
    'schema': 1,
    'revision': destination.name,
    'ge_commit': '01bfbf67b35418fdd705f2be09e0bfb43eece24b',
    'wine_commit': '981e2f0b9007fd70a6e0ed6119cb18f4164e26f9',
    'staging_commit': '6cc805ea57132eeaf44764e9213823c9b8d0d300',
    'archive_name': 'GE-Proton11-9-aarch64.tar.gz',
    'archive_root': 'GE-Proton11-9-aarch64',
    'archive_url': 'https://github.com/GloriousEggroll/proton-ge-custom/releases/download/GE-Proton11-9/GE-Proton11-9-aarch64.tar.gz',
    'archive_sha256': '948957ea8929b8a1b444c8b9278f87b7cba0006ccfee51cd551ab69555c34265',
    'archive_bytes': archive.stat().st_size,
    'ntdll_sha256': digest(destination / 'ntdll.so'),
    'original_tool': 'GE-Proton11-9-aarch64',
    'tool': 'Aurora-Proton11-9',
}
if digest(archive) != manifest['archive_sha256']:
    sys.exit(f'{archive}: not the pinned GE archive')
inputs = [archive.name, manifest['wine_commit'] + '.tar.gz', 'GE-Proton11-9.tar.gz',
          manifest['staging_commit'] + '.tar.gz', 'e813ca5771658b00875924ab88d525322e50d39f.patch',
          'vk.xml', 'video.xml']
manifest['build_inputs'] = {name: digest(sources / name) for name in inputs}
(destination / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
