#!/usr/bin/env python3
"""Verify RPM signatures against an isolated single-key RPM trust database."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FINGERPRINT = re.compile(r'[0-9a-f]{40}')
KEY_FINGERPRINT_LINE = re.compile(r'\bkey fingerprint:\s*([0-9a-f]{40})\b', re.I)
SIGNATURE_OK_LINE = re.compile(r'\bsignature\b.*:\s*OK\s*$', re.I)
FAILURE_LINE = re.compile(r'\b(?:NOT OK|NOKEY|MISSING KEYS|BAD)\b', re.I)


def normalize_fingerprint(value):
    normalized = (value or '').strip().lower()
    if not FINGERPRINT.fullmatch(normalized):
        raise ValueError(f'invalid signing key fingerprint: {value!r}')
    return normalized


def init_trust_db(database, public_key, expected_fingerprint, *, run=None, check_output=None):
    """Import only `public_key` into an isolated RPM DB and verify its sole fingerprint."""
    expected = normalize_fingerprint(expected_fingerprint)
    public_key = Path(public_key)
    if public_key.is_symlink() or not public_key.is_file():
        raise ValueError(f'unsafe public key path: {public_key}')
    runner = run or (lambda *args, **kwargs: subprocess.run(args, check=True, **kwargs))
    output_runner = check_output or subprocess.check_output
    runner('rpmkeys', '--dbpath', str(database), '--import', str(public_key))
    listing = output_runner(['rpmkeys', '--dbpath', str(database), '--list'], text=True)
    listed = []
    for line in listing.splitlines():
        line = line.strip()
        if not line:
            continue
        token = line.split(None, 1)[0].lower()
        if not FINGERPRINT.fullmatch(token):
            raise ValueError(f'unexpected rpmkeys --list output: {line}')
        listed.append(token)
    if listed != [expected]:
        raise ValueError(f'isolated RPM trust DB holds {listed}, expected only [{expected}]')


def verify_rpm_signature(path, database, expected_fingerprint, *, check_output=None):
    """Verify an RPM has a valid signature from `expected_fingerprint` in `database`."""
    expected = normalize_fingerprint(expected_fingerprint)
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'unsafe RPM path: {path}')
    output_runner = check_output or subprocess.check_output
    output = output_runner(
        ['rpmkeys', '--dbpath', str(database), '--checksig', '--verbose', str(path)],
        text=True,
    )
    signature_ok = False
    for line in output.splitlines():
        # rpmkeys names the package before its results ("<path>:"); judge only the
        # result text, so a file name such as gstreamer1-plugins-bad-free is not a failure.
        line = line.strip()
        if line.startswith(f'{path}:'):
            line = line[len(f'{path}:'):].strip()
        if not line:
            continue
        if FAILURE_LINE.search(line):
            raise ValueError(f'RPM signature check failed for {path.name}: {line.strip()}')
        if SIGNATURE_OK_LINE.search(line):
            match = KEY_FINGERPRINT_LINE.search(line)
            if not match:
                raise ValueError(f'RPM signature lacks key fingerprint for {path.name}: {line.strip()}')
            actual = match.group(1).lower()
            if actual != expected:
                raise ValueError(f'RPM signed by {actual}, expected {expected}: {path.name}')
            signature_ok = True
    if not signature_ok:
        raise ValueError(f'RPM lacks a valid signature from {expected}: {path.name}')


def verify_rpms(paths, public_key, expected_fingerprint, *, skip_source=False, run=None, check_output=None):
    """Verify all binary RPMs in `paths` using a fresh isolated RPM database."""
    targets = []
    for item in paths:
        path = Path(item)
        if skip_source and path.name.endswith(('.src.rpm', '.nosrc.rpm')):
            continue
        targets.append(path)
    if not targets:
        raise ValueError('no RPMs supplied for signature verification')
    with tempfile.TemporaryDirectory(prefix='aurora-rpm-trust-') as temporary:
        init_trust_db(Path(temporary), public_key, expected_fingerprint, run=run, check_output=check_output)
        for path in targets:
            verify_rpm_signature(path, Path(temporary), expected_fingerprint, check_output=check_output)
    return len(targets)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--key', type=Path, default=ROOT / 'keys/RPM-GPG-KEY-aurora')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--fingerprint')
    group.add_argument('--fingerprint-file', type=Path, default=ROOT / 'keys/fingerprint.txt')
    parser.add_argument('--skip-source', action='store_true',
                        help='skip .src.rpm and .nosrc.rpm inputs')
    parser.add_argument('rpms', nargs='+', type=Path)
    args = parser.parse_args()
    fingerprint = args.fingerprint if args.fingerprint is not None else args.fingerprint_file.read_text().strip()
    count = verify_rpms(args.rpms, args.key, fingerprint, skip_source=args.skip_source)
    print(f'Verified {count} RPM signature(s) against isolated key {normalize_fingerprint(fingerprint)}')


if __name__ == '__main__':
    main()
