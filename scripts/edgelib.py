"""The Edge channel: one aurora-edge Linux and Mesa pair over a Testing snapshot.

Kept out of fedoralib.SHARED: Edge publication is not RPM build tooling.
"""
import hashlib
from pathlib import Path
import re
import urllib.parse

FEDORA = 44
FEED = 'https://aurorasilicon.org/fedora-aurora/44/edge/aarch64'
REPOSITORY_URL = 'https://aurorasilicon.org/fedora-aurora/$releasever/edge/aarch64'
TAG = re.compile(r'edge-(?:f45-)?[0-9]{8}\.[1-9][0-9]*')
REVISION = re.compile(r'[0-9a-f]{40}')
SHA256 = re.compile(r'[0-9a-f]{64}')
SOURCE_BRANCHES = {'linux': 'main', 'mesa': 'aurora-wip'}
LEGACY_SOURCE_BRANCHES = {'linux': 'aurora-edge', 'mesa': 'aurora-edge'}
# Packages an Edge build replaces, by family; every member of a family has one version.
FAMILIES = {'kernel': ('kernel-aurora', 'aurora-userpages'),
            'mesa': ('mesa-aurora', 'aurora-flatpak-gl')}
TRAIN_RECORD = 'site/installer/edge-train.json'


def binary_rpm(filename):
    return filename.endswith('.rpm') and not filename.endswith(('.src.rpm', '.nosrc.rpm'))


def asset_name(filename):
    return re.sub(r'[^A-Za-z0-9._-]', '.', filename)


def verify_binary_inventory(directory, manifest, checksums):
    """Match every downloaded binary byte-for-byte before any Edge overlay.

    Source RPMs are separate release assets, not members of the binary repo;
    when downloaded, they must still match the authenticated checksums.
    """
    expected = {}
    for row in manifest.get('packages') or ():
        name, sha = row.get('filename'), row.get('sha256')
        if (not isinstance(name, str) or Path(name).name != name or not binary_rpm(name)
                or name in expected or not SHA256.fullmatch(sha or '')):
            raise ValueError('invalid Testing binary manifest inventory')
        expected[name] = sha
    files = list(Path(directory).glob('*.rpm'))
    if not expected or {p.name for p in files if binary_rpm(p.name)} != set(expected):
        raise ValueError('downloaded Testing binary inventory differs from the signed manifest')
    for path in files:
        if path.is_symlink() or not path.is_file():
            raise ValueError('unsafe Testing RPM path')
        with path.open('rb') as stream:
            actual = hashlib.file_digest(stream, 'sha256').hexdigest()
        if actual != checksums.get(path.name) or (binary_rpm(path.name) and actual != expected[path.name]):
            raise ValueError(f'Testing RPM digest differs from authenticated inventory: {path.name}')


def snapshot(tag, fedora=44):
    if (int(fedora) not in (44, 45) or not isinstance(tag, str) or not TAG.fullmatch(tag)
            or tag.startswith('edge-f45-') != (int(fedora) == 45)):
        raise ValueError('Invalid immutable Fedora %s Edge snapshot tag: %r' % (fedora, tag))
    return tag


def family(name):
    for key, prefixes in FAMILIES.items():
        if any(name == prefix or name.startswith(prefix + '-') for prefix in prefixes):
            return key
    return None


def source(name, revision, tree, branch=None):
    if not REVISION.fullmatch(revision or '') or not REVISION.fullmatch(tree or ''):
        raise ValueError('invalid %s revision or tree' % name)
    selected = SOURCE_BRANCHES[name] if branch is None else branch
    if selected not in (SOURCE_BRANCHES[name], LEGACY_SOURCE_BRANCHES[name]):
        raise ValueError('invalid %s branch: %r' % (name, selected))
    return {'repository': 'aurora-silicon/' + name, 'branch': selected,
            'revision': revision, 'tree': tree}


def verify_single_attestation(attestations, expected_subjects, source_ref='refs/heads/main'):
    """Require one hosted attestation statement on `source_ref` covering all `expected_subjects`."""
    if not expected_subjects:
        raise ValueError('no subjects supplied for attestation verification')
    for entry in attestations:
        result = entry.get('verificationResult') or {}
        certificate = (result.get('signature') or {}).get('certificate') or {}
        if source_ref and certificate.get('sourceRepositoryRef') != source_ref:
            continue
        if certificate.get('runnerEnvironment') != 'github-hosted':
            continue
        subjects = {
            (item['name'], item['digest']['sha256'])
            for item in (result.get('statement') or {}).get('subject', ())
        }
        if expected_subjects.items() <= subjects:
            return True
    raise ValueError('no single hosted attestation statement covers all expected snapshot assets')


def verify_asset_base(asset_base, tag, repository=None):
    """Verify `manifest.asset_base` is bound to the exact requested release `tag`."""
    if not isinstance(asset_base, str) or not asset_base:
        raise ValueError('manifest lacks asset_base')
    url = urllib.parse.urlsplit(asset_base)
    if url.scheme != 'https' or not url.hostname or url.query or url.fragment:
        raise ValueError(f'unsafe manifest asset_base: {asset_base!r}')
    if repository is not None:
        expected = f'https://github.com/{repository}/releases/download/{tag}'
        if asset_base.rstrip('/') != expected:
            raise ValueError(f'manifest asset_base {asset_base!r} does not match {expected!r}')
    elif url.path.rstrip('/').rsplit('/', 1)[-1] != tag:
        raise ValueError(f'manifest asset_base {asset_base!r} does not match tag {tag!r}')


def edge_rpm_digests(manifest, sources):
    """Return {asset_name: sha256} for every kernel/Mesa RPM from the signed manifest."""
    if not isinstance(manifest, dict) or not isinstance(sources, dict):
        raise ValueError('Edge manifest and source record are required')
    edge_rpms = sources.get('edge_rpms')
    if not isinstance(edge_rpms, list) or not edge_rpms or len(set(edge_rpms)) != len(edge_rpms):
        raise ValueError('Edge source record has an invalid edge_rpms list')
    by_name = {}
    for row in manifest.get('packages') or ():
        name, digest = row.get('filename'), row.get('sha256')
        if not isinstance(name, str) or not name or not SHA256.fullmatch(digest or '') or name in by_name:
            raise ValueError('Edge manifest has an invalid package digest inventory')
        by_name[name] = digest
    digests = {}
    for filename in edge_rpms:
        if not isinstance(filename, str) or not binary_rpm(filename) or filename.count('-') < 2:
            raise ValueError(f'invalid Edge RPM filename: {filename!r}')
        if family(filename.rsplit('-', 2)[0]) is None:
            raise ValueError(f'non-Edge package listed in edge_rpms: {filename}')
        asset = asset_name(filename)
        if asset not in by_name:
            raise ValueError(f'Edge RPM missing from signed manifest: {filename}')
        digests[asset] = by_name[asset]
    extra = sorted(
        name for name in by_name
        if name not in digests and name.count('-') >= 2 and family(name.rsplit('-', 2)[0]) is not None
    )
    if extra:
        raise ValueError('signed manifest carries unlisted Edge family RPMs: ' + ', '.join(extra))
    return digests
