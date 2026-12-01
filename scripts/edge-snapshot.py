#!/usr/bin/env python3
"""Assemble the RPM set of one Edge snapshot: a Testing snapshot with its kernel and Mesa
packages replaced by the signed Edge build of one aurora-edge pair.

The Edge RPMs are the exact signed bytes from the overlay signer or from the
authenticated signed Testing snapshot that already packages the selected
pair. Writes the complete RPM directory and `edge-sources.json`.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import edgelib  # noqa: E402


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def identity(path):
    return subprocess.check_output(['rpm', '-qp', '--qf', '%{NAME}.%{ARCH}', str(path)], text=True).strip()


def binary_packages(directory):
    return [(identity(path), path.name) for path in sorted(directory.glob('*.rpm')) if edgelib.binary_rpm(path.name)]


def version(key, filename):
    name, arch = key.rsplit('.', 1)
    suffix = '.' + arch + '.rpm'
    if not filename.startswith(name + '-') or not filename.endswith(suffix):
        raise ValueError('RPM file name differs from its identity: ' + filename)
    return filename[len(name) + 1:-len(suffix)]


def plan(base, edge, mesa=None, sources=False):
    """`base` and `edge` are (NAME.ARCH, file name) rows; `mesa`, when given, are the Mesa
    replacement signer's rows, which supply the whole Mesa family instead of `edge`.
    Returns the base files kept and the Edge files added (and, with `sources`, which
    signer artifact each added file comes from)."""
    origin = {}
    if mesa is not None:
        if any(edgelib.family(key.rsplit('.', 1)[0]) != 'mesa' for key, _ in mesa):
            raise ValueError('the Mesa replacement signer carries something that is not a Mesa package')
        edge = [row for row in edge if edgelib.family(row[0].rsplit('.', 1)[0]) != 'mesa']
        origin.update({filename: 'mesa' for _, filename in mesa})
        edge = edge + list(mesa)
    families = {}
    replaced = set()
    for key, filename in edge:
        kind = edgelib.family(key.rsplit('.', 1)[0])
        if kind is None:
            raise ValueError('not a kernel or Mesa package: ' + filename)
        if key in replaced:
            raise ValueError('duplicate Edge package identity: ' + key)
        replaced.add(key)
        families.setdefault(kind, set()).add(version(key, filename))
    if set(families) != set(edgelib.FAMILIES) or any(len(versions) != 1 for versions in families.values()):
        raise ValueError('the Edge build must carry one version of the kernel and one of Mesa')
    keep = sorted(filename for key, filename in base if key not in replaced)
    if len(keep) + len(replaced & {key for key, _ in base}) != len(base):
        raise ValueError('duplicate base package identity')
    # Every kernel and Mesa family package of the base must come from the Edge build;
    # a base-only subpackage would ship at the Testing version beside it.
    stale = sorted(filename for key, filename in base
                   if key not in replaced and edgelib.family(key.rsplit('.', 1)[0]) is not None)
    if stale:
        raise ValueError('Testing kernel or Mesa packages the Edge build has not replaced: ' + ', '.join(stale))
    add = sorted(filename for _, filename in edge)
    if sources:
        return keep, add, {filename: origin.get(filename, 'edge') for filename in add}
    return keep, add


def packaged_sources(sources, trees, mesa_sources=None, legacy_v1_branches=False):
    kernel = sources['kernel-aurora']['commit']
    mesa_pins = mesa_sources or sources
    mesa = {mesa_pins[name]['commit'] for name in ('mesa-aurora', 'mesa-aurora-fex-guest') if name in mesa_pins}
    if len(mesa) != 1:
        raise ValueError('the Edge build must package one Mesa revision')
    branches = edgelib.LEGACY_SOURCE_BRANCHES if legacy_v1_branches else edgelib.SOURCE_BRANCHES
    return {'linux': edgelib.source('linux', kernel, trees['linux'], branch=branches['linux']),
            'mesa': edgelib.source('mesa', mesa.pop(), trees['mesa'], branch=branches['mesa'])}


def verify_adopted_v1_refresh(train_record, adopted_sources, adopted_manifest, signing_run,
                              mesa_signing_run, packaged, add, origin, edge_path, mesa_path=None):
    """Bind a legacy v1 F44 refresh to the adopted overlay and its signed manifest RPM digests."""
    entry = ((train_record or {}).get('distributions') or {}).get('fedora') or {}
    if (train_record.get('schema_version') != 1
            or entry.get('repository') != 'aurora-silicon/fedora-aurora'
            or not entry.get('snapshot')):
        raise ValueError('legacy v1 refresh requires an adopted schema-v1 Fedora 44 Edge train')
    if (adopted_sources.get('schema') != 1 or adopted_sources.get('channel') != 'edge'
            or type(signing_run) is not int or signing_run <= 0
            or adopted_sources.get('signing_run') != signing_run
            or adopted_sources.get('mesa_signing_run') != mesa_signing_run):
        raise ValueError('legacy v1 refresh signing runs do not match the adopted overlay')
    if (packaged != train_record.get('pair')
            or packaged != adopted_sources.get('packaged_sources')
            or packaged['linux'].get('branch') != 'aurora-edge'
            or packaged['mesa'].get('branch') != 'aurora-edge'):
        raise ValueError('legacy v1 refresh packaged sources do not match the adopted v1 train pair')
    if add != adopted_sources.get('edge_rpms'):
        raise ValueError('legacy v1 refresh Edge RPM inventory differs from the adopted overlay')
    expected_digests = edgelib.edge_rpm_digests(adopted_manifest, adopted_sources)
    actual_digests = {
        edgelib.asset_name(name): digest((mesa_path if origin[name] == 'mesa' else edge_path) / name)
        for name in add
    }
    if actual_digests != expected_digests:
        raise ValueError('legacy v1 refresh Edge RPM digests differ from the adopted signed manifest')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True, help='downloaded Testing snapshot RPMs')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--edge', type=Path, help='the Edge signer RPMs')
    mode.add_argument('--signed-base', action='store_true',
                      help='the authenticated signed Testing base already carries the pair')
    parser.add_argument('--sources', type=Path, required=True, help='sources.json the Edge RPMs were packaged from')
    parser.add_argument('--mesa-edge', type=Path, help='the Mesa replacement signer RPMs, when the pair has one')
    parser.add_argument('--mesa-sources', type=Path, help='sources.json the replacement Mesa was packaged from')
    parser.add_argument('--mesa-signing-run', type=int)
    parser.add_argument('--trees', type=Path, required=True, help='{"linux": tree, "mesa": tree} resolved from GitHub')
    parser.add_argument('--record', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--base-release', required=True)
    parser.add_argument('--base-record', type=Path)
    parser.add_argument('--signing-run', type=int)
    parser.add_argument('--adopted-train', type=Path, help='adopted v1 edge-train.json for same-pair F44 refresh')
    parser.add_argument('--adopted-sources', type=Path, help='adopted snapshot edge-sources.json for same-pair F44 refresh')
    parser.add_argument('--adopted-manifest', type=Path, help='adopted snapshot manifest.json for same-pair F44 refresh')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('use a fresh output directory')
    adopted_flags = (args.adopted_train, args.adopted_sources, args.adopted_manifest)
    if any(adopted_flags) and not all(adopted_flags):
        parser.error('a legacy v1 refresh requires --adopted-train, --adopted-sources and --adopted-manifest together')
    legacy_v1_refresh = all(adopted_flags)
    base = binary_packages(args.base)
    if args.signed_base:
        if legacy_v1_refresh:
            parser.error('a signed base cannot use legacy v1 refresh inputs')
        if not args.base_record:
            parser.error('a signed base requires its verified publication record')
        if args.signing_run or args.mesa_edge or args.mesa_sources or args.mesa_signing_run:
            parser.error('a signed base cannot have a separate Edge RPM signer')
        edge = [row for row in base if edgelib.family(row[0].rsplit('.', 1)[0]) is not None]
        edge_path = args.base
    else:
        if not args.signing_run:
            parser.error('an overlay requires an Edge signing run')
        edge = binary_packages(args.edge)
        edge_path = args.edge
    if bool(args.mesa_edge) != bool(args.mesa_sources) or bool(args.mesa_edge) != bool(args.mesa_signing_run):
        parser.error('a Mesa replacement needs its RPMs, sources and signing run together')
    mesa = binary_packages(args.mesa_edge) if args.mesa_edge else None
    keep, add, origin = plan(base, edge, mesa, sources=True)
    trees = json.loads(args.trees.read_text())
    packaged = packaged_sources(
        json.loads(args.sources.read_text()), trees,
        json.loads(args.mesa_sources.read_text()) if args.mesa_sources else None,
        legacy_v1_branches=legacy_v1_refresh,
    )
    if legacy_v1_refresh:
        verify_adopted_v1_refresh(
            json.loads(args.adopted_train.read_text()),
            json.loads(args.adopted_sources.read_text()),
            json.loads(args.adopted_manifest.read_text()),
            args.signing_run, args.mesa_signing_run, packaged, add, origin, edge_path, args.mesa_edge,
        )
    args.output.mkdir(parents=True)
    for name in keep:
        shutil.copyfile(args.base / name, args.output / name)
    for name in add:
        shutil.copyfile((args.mesa_edge if origin[name] == 'mesa' else edge_path) / name, args.output / name)
    record = {'schema': 1, 'channel': 'edge', 'base_release': args.base_release,
              'signing_run': args.signing_run, 'mesa_signing_run': args.mesa_signing_run,
              'packaged_sources': packaged,
              'edge_rpms': add}
    if 'linux_release_sha256' in trees:
        record['kernel_release'] = {'tag': 'aurora-edge', 'source_sha256': trees['linux_release_sha256']}
    if args.base_record:
        record['base_publication'] = json.loads(args.base_record.read_text())
    args.record.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
    print(f'Edge snapshot: {len(keep)} Testing RPMs from {args.base_release}, {len(add)} Edge RPMs')


if __name__ == '__main__':
    main()
