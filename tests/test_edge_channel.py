"""The Edge package feed, Edge snapshots and Edge images (aurora-distributions docs/edge-train.md)."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import edgelib  # noqa: E402
import fedoralib  # noqa: E402


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


signing = module('edge_repository_signing', 'scripts/sign-repository.py')
site = module('edge_channel_site', 'scripts/channel-site.py')
snapshot = module('edge_snapshot', 'scripts/edge-snapshot.py')
base_verifier = module('edge_base_verifier', 'scripts/verify-edge-base.py')
proof = module('edge_image_proof', 'scripts/edge-image-proof.py')
configure = module('edge_configure', 'images/configure.py')

LINUX = {'repository': 'aurora-silicon/linux', 'branch': 'aurora-edge', 'revision': '1' * 40, 'tree': '2' * 40}
MESA = {'repository': 'aurora-silicon/mesa', 'branch': 'aurora-edge', 'revision': '3' * 40, 'tree': '4' * 40}


class SnapshotTagTests(unittest.TestCase):
    def test_edge_tags_are_their_own_namespace(self):
        self.assertEqual(edgelib.snapshot('edge-20261121.1', 44), 'edge-20261121.1')
        self.assertNotIn('scripts/edgelib.py', fedoralib.SHARED)
        for tag, fedora in (('testing-20261121.1', 44), ('edge-20261121.1', 45), ('edge-latest', 44),
                            ('edge-20261121.1/../x', 44)):
            with self.subTest(tag=tag, fedora=fedora):
                with self.assertRaises(ValueError):
                    edgelib.snapshot(tag, fedora)
        with self.assertRaises(ValueError):
            fedoralib.snapshot('edge-20261121.1', 44)

    def test_edge_metadata_archive_lives_at_the_edge_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / '44/edge/aarch64'
            data = repo / 'repodata'
            data.mkdir(parents=True)
            (root / 'RPM-GPG-KEY-aurora').write_bytes(b'key')
            (repo / 'manifest.json').write_bytes(b'{"channel": "edge"}\n')
            content = b'primary'
            (data / 'primary.xml.gz').write_bytes(content)
            (data / 'repomd.xml').write_text(
                '<repomd xmlns="http://linux.duke.edu/metadata/repo"><data type="primary">'
                f'<checksum type="sha256">{hashlib.sha256(content).hexdigest()}</checksum>'
                f'<location href="repodata/primary.xml.gz"/><size>{len(content)}</size></data></repomd>')
            (data / 'repomd.xml.asc').write_bytes(b'signature')
            archive = signing.archive_metadata(root, 'edge-20261121.1', 44, channel='edge')
            import tarfile
            with tarfile.open(archive) as bundle:
                names = bundle.getnames()
            self.assertIn('44/edge/aarch64/repodata/repomd.xml', names)
            self.assertFalse(any(name.startswith('44/testing/') for name in names))


class ChannelSiteTests(unittest.TestCase):
    def record(self, tag='edge-20261121.1', pair=None):
        return {'schema_version': 1, 'release': 'alpha.4', 'pair': pair or {'linux': LINUX, 'mesa': MESA},
                'distributions': {'fedora': {'repository': 'aurora-silicon/fedora-aurora', 'snapshot': tag}}}

    def test_edge_has_separate_release_slots(self):
        self.assertIn('edge', site.CHANNELS)
        self.assertEqual(site.SLOTS['edge'], (44, 'edge'))
        self.assertEqual(site.channel_key('edge', 44), 'edge')
        self.assertEqual(site.SLOTS['45/edge'], (45, 'edge'))
        self.assertEqual(site.channel_key('edge', 45), '45/edge')
        self.assertEqual(edgelib.snapshot('edge-f45-20261121.1', 45), 'edge-f45-20261121.1')
        with self.assertRaises(ValueError):
            edgelib.snapshot('edge-20261121.1', 45)
        with self.assertRaises(ValueError):
            edgelib.snapshot('edge-f45-20261121.1', 44)

    def test_fedora_45_requires_the_exact_v2_adopted_snapshot(self):
        record = self.record()
        record['schema_version'] = 2
        adopted = 'edge-f45-20261121.1'
        record['distributions']['fedora'].update(release=45, snapshot=adopted)
        sources = self.sources()
        self.assertEqual(site.edge_gate(record, adopted, sources, fedora=45), 'train')
        with self.assertRaisesRegex(ValueError, 'adopted Fedora 45'):
            site.edge_gate(record, 'edge-f45-20261121.2', sources, sources, fedora=45)
        with self.assertRaisesRegex(ValueError, 'no adopted Edge train'):
            site.edge_gate(record, adopted, sources, fedora=44)

    def test_fedora_44_v2_signed_base_accepts_adopted_snapshot_and_refuses_unsigned_run_refresh(self):
        pair = {'linux': dict(LINUX, branch='main'), 'mesa': dict(MESA, branch='aurora-wip')}
        adopted = 'edge-20261201.1'
        record = {'schema_version': 2, 'release': 'alpha.5', 'pair': pair,
                  'distributions': {'fedora': {'repository': 'aurora-silicon/fedora-aurora',
                                               'release': 44, 'snapshot': adopted}}}
        sources = {'schema': 1, 'channel': 'edge', 'signing_run': None, 'mesa_signing_run': None,
                   'edge_rpms': ['kernel-aurora-core-7.3.0-49.fc44.aurora.aarch64.rpm'],
                   'packaged_sources': pair,
                   'base_publication': {'packaging_commit': '5' * 40,
                                        'manifest_sha256': '6' * 64, 'builds_sha256': '7' * 64}}
        self.assertEqual(site.edge_gate(record, adopted, sources, fedora=44), 'train')
        with self.assertRaisesRegex(ValueError, 'no adopted Edge train'):
            site.edge_gate(record, adopted, sources, fedora=45)
        with self.assertRaisesRegex(ValueError, 'adopted Edge train'):
            site.edge_gate(record, 'edge-20261202.1', sources, sources, fedora=44)

    def sources(self, mesa=None, signing_run=44700000001, rpms=('kernel-aurora-core-7.3.0-43.rpm',)):
        return {'schema': 1, 'channel': 'edge', 'signing_run': signing_run, 'edge_rpms': list(rpms),
                'packaged_sources': {'linux': LINUX, 'mesa': mesa or MESA}}

    def test_the_adopted_train_snapshot_moves_the_edge_feed(self):
        self.assertEqual(site.edge_gate(self.record(), 'edge-20261121.1', self.sources()), 'train')
        with self.assertRaisesRegex(ValueError, 'pair'):
            site.edge_gate(self.record(), 'edge-20261121.1', self.sources(mesa=dict(MESA, revision='5' * 40)))
        with self.assertRaisesRegex(ValueError, 'no adopted Edge train'):
            site.edge_gate(None, 'edge-20261121.1', self.sources())

    def test_a_refresh_keeps_the_exact_qualified_kernel_and_mesa_rpms(self):
        adopted = self.sources()
        self.assertEqual(site.edge_gate(self.record(), 'edge-20261128.1', self.sources(), adopted), 'refresh')
        for changed in (self.sources(signing_run=44800000000), self.sources(rpms=('kernel-aurora-core-7.3.0-44.rpm',)),
                        dict(self.sources(), mesa_signing_run=44832807927),
                        self.sources(mesa=dict(MESA, revision='5' * 40))):
            with self.subTest(changed=changed):
                with self.assertRaisesRegex(ValueError, 'adopted Edge train'):
                    site.edge_gate(self.record(), 'edge-20261128.1', changed, adopted)
        with self.assertRaisesRegex(ValueError, 'adopted Edge train'):
            site.edge_gate(self.record(), 'edge-20261128.1', self.sources(), None)

    def test_snapshot_metadata_path_follows_the_publication_lane(self):
        self.assertEqual(site.lane('edge'), 'edge')
        self.assertEqual(site.lane('stable'), 'testing')
        self.assertEqual(site.lane('testing'), 'testing')
        self.assertTrue(site.publisher('edge').endswith('/publish-edge.yml'))
        self.assertTrue(site.publisher('stable').endswith('/publish.yml'))

    def test_edge_provenance_checks_the_downloaded_source_record(self):
        files = {'repository-metadata-edge-20261121.1.tar.gz': b'archive',
                 'edge-sources.json': json.dumps(self.sources()).encode()}
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for name, data in files.items():
                (directory / name).write_bytes(data)
            hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
            (directory / 'SHA256SUMS').write_text(''.join(f'{digest}  {name}\n' for name, digest in hashes.items()))
            subjects = [{'name': name, 'digest': {'sha256': digest}} for name, digest in hashes.items()]
            verification = {'verificationResult': {'statement': {'subject': subjects}}}
            with patch.object(site.subprocess, 'run') as command:
                command.return_value.stdout = json.dumps([verification])
                self.assertEqual(site.verify_attestation(directory, 'aurora-silicon/fedora-aurora', 'edge'),
                                 'verified')
                (directory / 'edge-sources.json').write_text('{}')
                with self.assertRaisesRegex(ValueError, 'downloaded snapshot assets'):
                    site.verify_attestation(directory, 'aurora-silicon/fedora-aurora', 'edge')

    def test_refresh_gates_both_authenticated_snapshots(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            train = root / 'train.json'
            train.write_text(json.dumps(self.record()))
            args = SimpleNamespace(repository='aurora-silicon/fedora-aurora', channel='edge', fedora_release=44,
                                   tag='edge-20261128.1', edge_train=train, work=root / 'work',
                                   site=root / 'site', site_url='unused')

            def fetch(repository, tag, channel, destination, work, home, fingerprint, fedora):
                download = work / f'{fedora}-{channel}-download'
                download.mkdir(parents=True)
                (download / 'edge-sources.json').write_text(json.dumps(self.sources()))
                return 'verified'

            with (patch.object(site.lib, 'load_channels', return_value={'channels': {}}),
                  patch.object(site.lib, 'gh', side_effect=AssertionError('separate source download')),
                  patch.object(site, 'keyring', return_value=(root / 'keys', 'key')),
                  patch.object(site, 'fetch_snapshot', side_effect=fetch) as snapshot_fetch,
                  patch.object(site, 'live_repository', side_effect=RuntimeError('gate passed'))):
                with self.assertRaisesRegex(RuntimeError, 'gate passed'):
                    site.assemble(args)
            self.assertEqual([call.args[1] for call in snapshot_fetch.call_args_list],
                             ['edge-20261128.1', 'edge-20261121.1'])


class EdgeSnapshotTests(unittest.TestCase):
    base = [('kernel-aurora-core.aarch64', 'kernel-aurora-core-7.3.0-41.fc44.aurora.aarch64.rpm'),
            ('mesa-aurora-vulkan-drivers.aarch64', 'mesa-aurora-vulkan-drivers-26.3.0-30.fc44.aurora.aarch64.rpm'),
            ('aura.aarch64', 'aura-1.0.0.b13.1-2.fc44.aarch64.rpm'),
            ('aurora-platform-core.noarch', 'aurora-platform-core-44-46.fc44.noarch.rpm')]
    edge = [('kernel-aurora-core.aarch64', 'kernel-aurora-core-7.3.0-43.fc44.aurora.aarch64.rpm'),
            ('kernel-aurora-modules-extra.aarch64', 'kernel-aurora-modules-extra-7.3.0-43.fc44.aurora.aarch64.rpm'),
            ('mesa-aurora-vulkan-drivers.aarch64', 'mesa-aurora-vulkan-drivers-26.3.0-35.fc44.aurora.aarch64.rpm'),
            ('aurora-flatpak-gl.aarch64', 'aurora-flatpak-gl-26.3.0-35.fc44.aurora.aarch64.rpm')]

    def test_edge_packages_replace_their_base_identities(self):
        keep, add = snapshot.plan(self.base, self.edge)
        self.assertEqual(keep, ['aura-1.0.0.b13.1-2.fc44.aarch64.rpm', 'aurora-platform-core-44-46.fc44.noarch.rpm'])
        self.assertEqual(add, sorted(name for _, name in self.edge))

    def test_a_mesa_replacement_signer_supplies_the_mesa_family(self):
        stale = self.edge + [('mesa-aurora-dri-drivers.aarch64', 'mesa-aurora-dri-drivers-26.3.0-34.fc44.aurora.aarch64.rpm')]
        stale = [row if not row[0].startswith('mesa-aurora-vulkan') else
                 (row[0], 'mesa-aurora-vulkan-drivers-26.3.0-34.fc44.aurora.aarch64.rpm') for row in stale]
        mesa = [('mesa-aurora-vulkan-drivers.aarch64', 'mesa-aurora-vulkan-drivers-26.3.0-35.fc44.aurora.aarch64.rpm'),
                ('mesa-aurora-dri-drivers.aarch64', 'mesa-aurora-dri-drivers-26.3.0-35.fc44.aurora.aarch64.rpm'),
                ('aurora-flatpak-gl.aarch64', 'aurora-flatpak-gl-26.3.0-35.fc44.aurora.aarch64.rpm')]
        keep, add, sources = snapshot.plan(self.base, stale, mesa, sources=True)
        self.assertNotIn('mesa-aurora-vulkan-drivers-26.3.0-34.fc44.aurora.aarch64.rpm', add)
        self.assertIn('mesa-aurora-vulkan-drivers-26.3.0-35.fc44.aurora.aarch64.rpm', add)
        self.assertIn('kernel-aurora-core-7.3.0-43.fc44.aurora.aarch64.rpm', add)
        self.assertEqual(sources['mesa-aurora-dri-drivers-26.3.0-35.fc44.aurora.aarch64.rpm'], 'mesa')
        self.assertEqual(sources['kernel-aurora-core-7.3.0-43.fc44.aurora.aarch64.rpm'], 'edge')
        with self.assertRaisesRegex(ValueError, 'not a Mesa package'):
            snapshot.plan(self.base, stale, mesa + [self.edge[0]])

    def test_a_base_only_family_package_is_refused(self):
        # A Testing subpackage the Edge build lacks would ship at the Testing version
        # beside the Edge Mesa or kernel.
        base = self.base + [('mesa-aurora-extra.aarch64', 'mesa-aurora-extra-26.3.0-30.fc44.aurora.aarch64.rpm')]
        with self.assertRaisesRegex(ValueError, 'mesa-aurora-extra'):
            snapshot.plan(base, self.edge)
        base = self.base + [('kernel-aurora-devel.aarch64', 'kernel-aurora-devel-7.3.0-41.fc44.aurora.aarch64.rpm')]
        with self.assertRaisesRegex(ValueError, 'not replaced'):
            snapshot.plan(base, self.edge)

    def test_only_kernel_and_mesa_packages_may_come_from_the_edge_build(self):
        with self.assertRaisesRegex(ValueError, 'not a kernel or Mesa'):
            snapshot.plan(self.base, self.edge + [('aura.aarch64', 'aura-1.0.0.b14-1.fc44.aarch64.rpm')])

    def test_each_package_family_has_one_version(self):
        mixed = self.edge + [('mesa-aurora-dri-drivers.aarch64',
                              'mesa-aurora-dri-drivers-26.3.0-34.fc44.aurora.aarch64.rpm')]
        with self.assertRaisesRegex(ValueError, 'one version'):
            snapshot.plan(self.base, mixed)

    def test_packaged_sources_are_the_aurora_edge_pair(self):
        sources = {'kernel-aurora': {'commit': LINUX['revision']}, 'mesa-aurora': {'commit': MESA['revision']},
                   'mesa-aurora-fex-guest': {'commit': MESA['revision']}}
        trees = {'linux': LINUX['tree'], 'mesa': MESA['tree']}
        self.assertEqual(snapshot.packaged_sources(sources, trees),
                         {'linux': dict(LINUX, branch='main'), 'mesa': dict(MESA, branch='aurora-wip')})
        sources['mesa-aurora-fex-guest']['commit'] = '6' * 40
        with self.assertRaisesRegex(ValueError, 'one Mesa'):
            snapshot.packaged_sources(sources, trees)

    def test_signed_base_copies_every_binary_rpm_and_records_the_published_pair(self):
        rows = [('kernel-aurora-core', b'kernel'), ('mesa-aurora-vulkan-drivers', b'mesa'), ('aura', b'aura')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = root / 'base'
            base.mkdir()
            files = {}
            for package, contents in rows:
                name = f'{package}-1-1.fc45.aurora.aarch64.rpm'
                (base / name).write_bytes(contents)
                files[name] = package + '.aarch64'
            (base / 'kernel-aurora-1-1.fc45.src.rpm').write_bytes(b'source')
            (base / 'mesa-aurora-1-1.fc45.nosrc.rpm').write_bytes(b'limited source')
            sources = {'kernel-aurora': {'commit': LINUX['revision']},
                       'mesa-aurora': {'commit': MESA['revision']}}
            (root / 'sources.json').write_text(json.dumps(sources))
            (root / 'trees.json').write_text(json.dumps({'linux': LINUX['tree'], 'mesa': MESA['tree']}))
            publication = {'packaging_commit': '5' * 40}
            (root / 'base.json').write_text(json.dumps(publication))
            args = ['edge-snapshot', '--base', str(base), '--signed-base', '--sources', str(root / 'sources.json'),
                    '--trees', str(root / 'trees.json'), '--output', str(root / 'out'),
                    '--record', str(root / 'record.json'), '--base-record', str(root / 'base.json'),
                    '--base-release', 'testing-f45-20261121.1']
            with patch.object(sys, 'argv', args), patch.object(snapshot, 'identity', lambda path: files[path.name]):
                snapshot.main()
            self.assertEqual({name: (base / name).read_bytes() for name in files},
                             {path.name: path.read_bytes() for path in (root / 'out').iterdir()})
            record = json.loads((root / 'record.json').read_text())
            self.assertEqual(record['base_publication'], publication)
            self.assertEqual(len(record['edge_rpms']), 2)

    def test_signed_base_binds_source_assets_without_counting_them_as_binaries(self):
        recipes = ('kernel-aurora', 'mesa-aurora', 'mesa-aurora-fex-guest', 'aurora-flatpak-gl')
        binaries = {f'{recipe}-1-1.fc45.aarch64.rpm': recipe for recipe in recipes}
        sources = {'kernel-aurora-1-1.fc45.src.rpm', 'mesa-aurora-1-1.fc45.nosrc.rpm'}
        checksums = dict.fromkeys(binaries.keys() | sources, '1' * 64)
        manifest = {'channel': 'testing', 'fedora': 45, 'architecture': 'aarch64', 'dry_run': False,
                    'packages': [{'filename': filename, 'sha256': checksums[filename]} for filename in binaries]}
        builds = {'receipts': [{'fedora': 45, 'succeeded': True, 'package': recipe,
                                'artifacts': [{'filename': filename}]} for filename, recipe in binaries.items()]}
        downloaded = binaries.keys() | sources
        base_verifier.verify_index(manifest, builds, checksums, downloaded)
        with self.assertRaisesRegex(ValueError, 'differ from the authenticated manifest'):
            base_verifier.verify_index(manifest, builds, checksums, downloaded | {'extra.src.rpm'})
        with self.assertRaisesRegex(ValueError, 'differ from the authenticated manifest'):
            base_verifier.verify_index(manifest, builds, checksums, downloaded - {next(iter(binaries))})

    def test_signed_base_resolves_only_identical_carried_rpms_with_matching_inputs(self):
        recipes = ('kernel-aurora', 'mesa-aurora', 'mesa-aurora-fex-guest', 'aurora-flatpak-gl', 'firefox')
        files = {f'{recipe}-1-1.fc45.aarch64.rpm': recipe for recipe in recipes}
        digest = '7' * 64
        checksums = dict.fromkeys(files, digest)
        manifest = {'channel': 'testing', 'fedora': 45, 'architecture': 'aarch64', 'dry_run': False,
                    'packages': [{'filename': filename, 'sha256': digest} for filename in files]}
        tag = 'testing-f45-20261125.1'
        current, previous = '2' * 40, '1' * 40
        firefox = 'firefox-1-1.fc45.aarch64.rpm'
        def receipt(name, filename):
            return {'fedora': 45, 'succeeded': True, 'package': name, 'artifacts': [{'filename': filename}]}
        builds = {'publishing_commit': current, 'base_release': tag,
                  'receipts': [receipt(name, filename) for filename, name in files.items() if name != 'firefox']}
        old_builds = {'publishing_commit': previous, 'receipts': [receipt('firefox', firefox)]}
        def prior(ref):
            self.assertEqual(ref, tag)
            return {firefox: digest}, old_builds
        def same_recipe(new, old, origin):
            self.assertEqual((new, old, origin['package']), (current, previous, 'firefox'))
            return True
        base_verifier.verify_index(manifest, builds, checksums, files.keys(), prior, same_recipe)
        with self.assertRaisesRegex(ValueError, 'differs from its authenticated predecessor'):
            base_verifier.verify_index(manifest, builds, checksums, files.keys(),
                                       lambda _: ({firefox: '8' * 64}, old_builds), same_recipe)
        with self.assertRaisesRegex(ValueError, 'lacks matching authenticated recipe inputs'):
            base_verifier.verify_index(manifest, builds, checksums, files.keys(), prior, lambda *_: False)

    def test_fedora_44_signed_base_verifies_native_and_carried_rpms_and_rejects_mismatches(self):
        recipes = ('kernel-aurora', 'mesa-aurora', 'mesa-aurora-fex-guest', 'aurora-flatpak-gl', 'firefox')
        files = {f'{recipe}-1-1.fc44.aarch64.rpm': recipe for recipe in recipes}
        digest = '9' * 64
        checksums = dict.fromkeys(files, digest)
        manifest = {'channel': 'testing', 'fedora': 44, 'architecture': 'aarch64', 'dry_run': False,
                    'packages': [{'filename': filename, 'sha256': digest} for filename in files]}
        tag = 'testing-20261130.2'
        current, previous = 'a' * 40, 'b' * 40
        firefox = 'firefox-1-1.fc44.aarch64.rpm'

        def receipt(name, filename, fedora_field='omit'):
            row = {'succeeded': True, 'package': name, 'artifacts': [{'filename': filename}]}
            if fedora_field != 'omit':
                row['fedora'] = fedora_field
            return row

        # Fedora 44 receipts may omit 'fedora', set None, or set 44.
        builds = {'publishing_commit': current, 'base_release': tag,
                  'receipts': [receipt('kernel-aurora', 'kernel-aurora-1-1.fc44.aarch64.rpm', 'omit'),
                               receipt('mesa-aurora', 'mesa-aurora-1-1.fc44.aarch64.rpm', None),
                               receipt('mesa-aurora-fex-guest', 'mesa-aurora-fex-guest-1-1.fc44.aarch64.rpm', 44),
                               receipt('aurora-flatpak-gl', 'aurora-flatpak-gl-1-1.fc44.aarch64.rpm', 'omit')]}
        old_builds = {'publishing_commit': previous, 'receipts': [receipt('firefox', firefox, 'omit')]}

        def prior(ref):
            self.assertEqual(ref, tag)
            return {firefox: digest}, old_builds

        def same_recipe(new, old, origin):
            self.assertEqual((new, old, origin['package']), (current, previous, 'firefox'))
            return True

        base_verifier.verify_index(manifest, builds, checksums, files.keys(), prior, same_recipe, fedora=44)
        # Wrong Fedora release manifest must be refused.
        with self.assertRaisesRegex(ValueError, 'real Fedora 45 Testing base'):
            base_verifier.verify_index(manifest, builds, checksums, files.keys(), prior, same_recipe, fedora=45)
        # Cross-release predecessor tag must be refused.
        cross_builds = dict(builds, base_release='testing-f45-20261130.2')
        with self.assertRaisesRegex(ValueError, 'cannot supply Fedora 44'):
            base_verifier.verify_index(manifest, cross_builds, checksums, files.keys(), prior, same_recipe, fedora=44)
        # A Fedora 45 receipt cannot satisfy a Fedora 44 RPM.
        wrong_receipt = dict(builds, receipts=[receipt(name, fn, 45 if name == 'kernel-aurora' else 44)
                                               for fn, name in files.items()])
        with self.assertRaisesRegex(ValueError, 'unambiguous native build receipt'):
            base_verifier.verify_index(manifest, wrong_receipt, checksums, files.keys(), fedora=44)
        # Duplicate native build receipts for one asset must be refused.
        dup_builds = dict(builds, receipts=builds['receipts'] + [
            receipt('kernel-aurora', 'kernel-aurora-1-1.fc44.aarch64.rpm', 44),
            receipt('firefox', firefox, 44)])
        with self.assertRaisesRegex(ValueError, 'unambiguous native build receipt'):
            base_verifier.verify_index(manifest, dup_builds, checksums, files.keys(), fedora=44)
        # Missing required family (e.g. aurora-flatpak-gl) must be refused.
        no_flatpak_files = {k: v for k, v in files.items() if v != 'aurora-flatpak-gl'}
        no_flatpak_manifest = dict(manifest, packages=[{'filename': fn, 'sha256': digest} for fn in no_flatpak_files])
        no_flatpak_builds = {'publishing_commit': current,
                             'receipts': [receipt(name, fn, 44) for fn, name in no_flatpak_files.items()]}
        with self.assertRaisesRegex(ValueError, 'lacks the full kernel or Mesa family'):
            base_verifier.verify_index(no_flatpak_manifest, no_flatpak_builds,
                                       dict.fromkeys(no_flatpak_files, digest), no_flatpak_files.keys(), fedora=44)

    def test_fedora_44_verify_records_immutable_publication_digests_and_rejects_tampering(self):
        recipes = ('kernel-aurora', 'mesa-aurora', 'mesa-aurora-fex-guest', 'aurora-flatpak-gl')
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp) / 'base'
            base.mkdir()
            rpms = {}
            for recipe in recipes:
                name = f'{recipe}-1-1.fc44.aurora.aarch64.rpm'
                data = f'rpm:{recipe}'.encode()
                (base / name).write_bytes(data)
                rpms[name] = hashlib.sha256(data).hexdigest()
            manifest_data = json.dumps({
                'channel': 'testing', 'fedora': 44, 'architecture': 'aarch64', 'dry_run': False,
                'packages': [{'filename': name, 'sha256': h} for name, h in rpms.items()],
            }).encode()
            commit = 'c' * 40
            builds_data = json.dumps({
                'publishing_commit': commit,
                'receipts': [{'succeeded': True, 'package': recipe,
                              'artifacts': [{'filename': f'{recipe}-1-1.fc44.aurora.aarch64.rpm'}]}
                             for recipe in recipes],
            }).encode()
            (base / 'manifest.json').write_bytes(manifest_data)
            (base / 'builds.json').write_bytes(builds_data)
            sums = dict(rpms)
            sums['manifest.json'] = hashlib.sha256(manifest_data).hexdigest()
            sums['builds.json'] = hashlib.sha256(builds_data).hexdigest()
            (base / 'SHA256SUMS').write_text(''.join(f'{h}  {n}\n' for n, h in sorted(sums.items())))
            record = base_verifier.verify(base, fedora=44)
            self.assertEqual(record, {'packaging_commit': commit,
                                      'manifest_sha256': sums['manifest.json'],
                                      'builds_sha256': sums['builds.json']})
            # Tampering builds.json against SHA256SUMS must fail.
            (base / 'builds.json').write_bytes(builds_data + b' ')
            with self.assertRaisesRegex(ValueError, 'builds.json is outside the authenticated asset list'):
                base_verifier.verify(base, fedora=44)
            # Symlink RPMs must be refused.
            (base / 'builds.json').write_bytes(builds_data)
            (base / 'evil-1-1.fc44.aarch64.rpm').symlink_to(base / 'manifest.json')
            with self.assertRaisesRegex(ValueError, 'unsafe RPM path'):
                base_verifier.verify(base, fedora=44)

    def test_fedora_44_signed_base_snapshot_records_default_branches_and_linux_release_digest(self):
        rows = [('kernel-aurora-core', b'kernel44'), ('mesa-aurora-vulkan-drivers', b'mesa44'),
                ('aurora-flatpak-gl', b'flatpak44'), ('aura', b'aura44')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = root / 'base'
            base.mkdir()
            files = {}
            for package, contents in rows:
                ver = '7.3.0-49' if package.startswith('kernel') else '26.3.0-38' if 'mesa' in package or 'flatpak' in package else '1.0.0.b18-1'
                name = f'{package}-{ver}.fc44.aurora.aarch64.rpm'
                (base / name).write_bytes(contents)
                files[name] = package + '.aarch64'
            (base / 'kernel-aurora-7.3.0-49.fc44.src.rpm').write_bytes(b'srpm')
            sources = {'kernel-aurora': {'commit': LINUX['revision']},
                       'mesa-aurora': {'commit': MESA['revision']},
                       'mesa-aurora-fex-guest': {'commit': MESA['revision']}}
            (root / 'sources.json').write_text(json.dumps(sources))
            linux_digest = 'd' * 64
            (root / 'trees.json').write_text(json.dumps({'linux': LINUX['tree'], 'mesa': MESA['tree'],
                                                         'linux_release_sha256': linux_digest}))
            publication = {'packaging_commit': 'e' * 40, 'manifest_sha256': 'f' * 64, 'builds_sha256': '0' * 64}
            (root / 'base.json').write_text(json.dumps(publication))
            args = ['edge-snapshot', '--base', str(base), '--signed-base', '--sources', str(root / 'sources.json'),
                    '--trees', str(root / 'trees.json'), '--output', str(root / 'out'),
                    '--record', str(root / 'record.json'), '--base-record', str(root / 'base.json'),
                    '--base-release', 'testing-20261201.1']
            with patch.object(sys, 'argv', args), patch.object(snapshot, 'identity', lambda path: files[path.name]):
                snapshot.main()
            record = json.loads((root / 'record.json').read_text())
            self.assertIsNone(record['signing_run'])
            self.assertIsNone(record['mesa_signing_run'])
            self.assertEqual(record['base_release'], 'testing-20261201.1')
            self.assertEqual(record['base_publication'], publication)
            self.assertEqual(record['kernel_release'], {'tag': 'aurora-edge', 'source_sha256': linux_digest})
            self.assertEqual(record['packaged_sources'],
                             {'linux': dict(LINUX, branch='main'), 'mesa': dict(MESA, branch='aurora-wip')})
            self.assertEqual(len(record['edge_rpms']), 3)
            # Refusing --signed-base combined with --signing-run.
            bad_args = ['edge-snapshot', '--base', str(base), '--signed-base', '--signing-run', '12345',
                        '--sources', str(root / 'sources.json'), '--trees', str(root / 'trees.json'),
                        '--output', str(root / 'out2'), '--record', str(root / 'record2.json'),
                        '--base-record', str(root / 'base.json'), '--base-release', 'testing-20261201.1']
            with patch.object(sys, 'argv', bad_args), patch.object(snapshot, 'identity', lambda path: files[path.name]):
                with self.assertRaises(SystemExit):
                    snapshot.main()


class ImageProofTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'root'
        krel = '7.3.0-43.fc44.aurora.aarch64'
        (self.root / f'usr/lib/modules/{krel}').mkdir(parents=True)
        (self.root / f'usr/lib/modules/{krel}/vmlinuz').write_bytes(b'kernel image')
        (self.root / 'usr/lib64').mkdir(parents=True)
        (self.root / 'usr/lib64/libvulkan_asahi.so').write_bytes(b'mesa dso')
        (self.root / 'etc/yum.repos.d').mkdir(parents=True)
        (self.root / 'etc/yum.repos.d/aurora.repo').write_text(
            '[aurora]\nbaseurl=https://aurorasilicon.org/fedora-aurora/$releasever/edge/aarch64\nenabled=1\n')
        self.sources = {'linux': LINUX, 'mesa': MESA}

    def test_fedora_45_images_record_the_matching_snapshot_feed(self):
        tag = 'edge-f45-20261121.1'
        result = proof.proof(self.root, 'fedora-gnome', tag, self.sources, fedora=45)
        self.assertEqual(result['snapshot'], tag)
        self.assertEqual(result['feed'], 'https://aurorasilicon.org/fedora-aurora/45/edge/aarch64')

    def test_proof_records_the_edge_build_the_image_carries(self):
        result = proof.proof(self.root, 'fedora-gnome', 'edge-20261121.1', self.sources)
        self.assertEqual(result['schema'], 2)
        self.assertEqual(result['channel'], 'edge')
        self.assertEqual(result['feed'], 'https://aurorasilicon.org/fedora-aurora/44/edge/aarch64')
        self.assertEqual(result['packaged_sources'], self.sources)
        self.assertEqual(result['files']['kernelImageSHA256'], 'sha256:' + hashlib.sha256(b'kernel image').hexdigest())
        self.assertEqual(result['files']['mesaDsoSHA256'], 'sha256:' + hashlib.sha256(b'mesa dso').hexdigest())

    def test_an_image_that_follows_another_feed_has_no_proof(self):
        for text in ('[aurora]\nbaseurl=https://aurorasilicon.org/fedora-aurora/$releasever/testing/aarch64\nenabled=1\n',
                     '[aurora]\nbaseurl=https://aurorasilicon.org/fedora-aurora/$releasever/edge/aarch64\nenabled=0\n'):
            with self.subTest(text=text):
                (self.root / 'etc/yum.repos.d/aurora.repo').write_text(text)
                with self.assertRaisesRegex(ValueError, 'Edge feed'):
                    proof.proof(self.root, 'fedora-gnome', 'edge-20261121.1', self.sources)

    def test_lab_only_kernel_arguments_are_refused(self):
        kiwi = self.root.parent / 'config.xml'
        clean = '<image><preferences><type image="oem" kernelcmdline="quiet loglevel=3 user4k=on"/></preferences></image>'
        kiwi.write_text(clean)
        (self.root / 'etc/kernel').mkdir(parents=True)
        (self.root / 'etc/kernel/cmdline').write_text('root=UUID=x ro quiet user4k=on\n')
        proof.proof(self.root, 'fedora-kde', 'edge-20261121.1', self.sources, kiwi)
        for argument in ('systemd.debug_shell', 'systemd.debug_shell=1', 'panic=30', 'systemd.watchdog_sec=60',
                         'rd.break', 'rd.break=pre-mount'):
            with self.subTest(argument=argument, source='cmdline'):
                (self.root / 'etc/kernel/cmdline').write_text('root=UUID=x ro ' + argument + '\n')
                with self.assertRaisesRegex(ValueError, 'lab-only'):
                    proof.proof(self.root, 'fedora-kde', 'edge-20261121.1', self.sources, kiwi)
            with self.subTest(argument=argument, source='kiwi'):
                (self.root / 'etc/kernel/cmdline').write_text('root=UUID=x ro quiet\n')
                kiwi.write_text(clean.replace('user4k=on', 'user4k=on ' + argument))
                with self.assertRaisesRegex(ValueError, 'lab-only'):
                    proof.proof(self.root, 'fedora-kde', 'edge-20261121.1', self.sources, kiwi)
                kiwi.write_text(clean)

    def test_two_kernels_are_refused(self):
        (self.root / 'usr/lib/modules/7.3.0-41.fc44.aurora.aarch64').mkdir()
        (self.root / 'usr/lib/modules/7.3.0-41.fc44.aurora.aarch64/vmlinuz').write_bytes(b'old')
        with self.assertRaisesRegex(ValueError, 'one kernel'):
            proof.proof(self.root, 'fedora-kde', 'edge-20261121.1', self.sources)


class BuildRepositoryTests(unittest.TestCase):
    def test_edge_images_build_from_the_snapshot_and_follow_the_feed(self):
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / '44/edge/aarch64'
            (repository / 'repodata').mkdir(parents=True)
            (repository / 'repodata/repomd.xml').write_text('<repomd/>')
            (repository / 'repodata/repomd.xml.asc').write_text('signature')
            feed = 'https://aurorasilicon.org/fedora-aurora/$releasever/edge/aarch64'
            self.assertEqual(configure.build_source(feed, repository), repository.resolve().as_uri())
            self.assertEqual(configure.build_source(feed, None), feed)
            with self.assertRaisesRegex(ValueError, 'Edge feed'):
                configure.build_source('https://aurorasilicon.org/fedora-aurora/$releasever/testing/aarch64', repository)
            (repository / 'repodata/repomd.xml.asc').unlink()
            with self.assertRaisesRegex(ValueError, 'signed'):
                configure.build_source(feed, repository)


class WorkflowTests(unittest.TestCase):
    def test_automatic_images_keep_the_selected_fedora_release(self):
        text = (ROOT / '.github/workflows/deploy-snapshot.yml').read_text()
        job = text.split('\n  images:\n', 1)[1]
        self.assertIn("FEDORA_RELEASE: ${{ inputs.fedora-release || '44' }}", job)
        script = textwrap.dedent(job.split('        run: |\n', 1)[1])
        # Execute the actual dispatcher with a local recorder in place of gh.
        stub = 'gh() { printf "%s\\n" "$*"; }; export -f gh\n'
        for release in ('44', '45'):
            env = dict(os.environ, FEDORA_RELEASE=release, TAG='fixture',
                       GITHUB_REPOSITORY='fixture/repo', GITHUB_STEP_SUMMARY=os.devnull)
            result = subprocess.run(['bash', '-eu', '-c', stub + script],
                                    env=env, text=True, capture_output=True, check=True)
            calls = result.stdout.splitlines()
            self.assertEqual(len(calls), 3)
            for profile, call in zip(('fedora-minimal', 'fedora-kde', 'fedora-gnome'), calls):
                self.assertIn(f'-f profile={profile}', call)
                self.assertIn(f'-f fedora-release={release}', call)

    def test_edge_snapshots_are_signed_only_on_main_in_the_signing_environment(self):
        text = (ROOT / '.github/workflows/publish-edge.yml').read_text()
        sign = text.split('\n  sign:\n', 1)[1].split('\n  release:\n', 1)[0]
        self.assertIn('environment: testing-signing', sign)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn('--network none', sign)
        self.assertIn('--channel edge', sign)
        collect = text.split('\n  sign:\n', 1)[0]
        self.assertNotIn('secrets.', collect)
        # The packaged sources come from the API's record of each package run, never from
        # the signer artifact's own build-run.json.
        self.assertEqual(collect.count('jq -r .id signed/build-run.json'), 1)
        self.assertEqual(collect.count('jq -r .id signed-mesa/build-run.json'), 1)
        self.assertEqual(collect.count('(.head_branch | startswith("edge-staging/"))'), 2)
        # Both Fedora 44 and 45 can publish from an authenticated signed Testing base
        # while verifying the exact published Linux attempt and Mesa aurora-wip ancestry.
        self.assertIn('signed-base: ${{ steps.tag.outputs.signed-base }}', collect)
        self.assertIn('verify-edge-base.py base --fedora-release "$FEDORA_RELEASE"', collect)
        self.assertIn('aurora-silicon/linux/.github/actions/verify-edge-source@', collect)
        self.assertIn('fedoralib.sources(sys.argv[1], int(sys.argv[2]))', collect)
        release = text.split('\n  release:\n', 1)[1]
        self.assertIn('SIGNED_BASE: ${{ needs.collect.outputs.signed-base }}', release)
        self.assertIn('.packaged_sources.linux.branch == "main"', release)
        self.assertIn('.packaged_sources.mesa.branch == "aurora-wip"', release)
        self.assertIn('.base_publication.packaging_commit', release)

    def test_edge_deploys_read_the_adopted_train(self):
        text = (ROOT / '.github/workflows/deploy-snapshot.yml').read_text()
        self.assertIn('options: [testing, stable, edge]', text)
        self.assertIn('site/installer/edge-train.json', text)
        self.assertIn('--edge-train', text)

    def test_edge_images_attest_their_proof(self):
        text = (ROOT / '.github/workflows/images.yml').read_text()
        self.assertIn('options: [testing, stable, edge]', text)
        self.assertIn('out/*-installer/edge-image-proof.json', text)
        self.assertIn('edge-snapshot', text)
        self.assertIn('name: ${{ inputs.profile }}-candidate', text)
        self.assertNotIn("inputs.fedora-release || '44'", text)


if __name__ == '__main__':
    unittest.main()
