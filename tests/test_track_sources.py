import datetime
import importlib.util
import json
import re
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('track_sources', ROOT / 'scripts/track-sources.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
NEW = 'c' * 40
TODAY = datetime.date(2026, 10, 23)


class FedoraSpecTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in module.RECIPES.values():
            shutil.copytree(ROOT / 'packages' / name, self.root / 'packages' / name)
        self.pins = json.loads((ROOT / 'sources.json').read_text())

    def spec(self, name):
        return (self.root / 'packages' / name / f'{name}.spec').read_text()

    def item(self, key, **extra):
        root = self.pins[key]['archive_root'].replace(self.pins[key]['commit'], NEW)
        return {'key': key, 'old': self.pins[key]['commit'], 'new': NEW, 'repository': 'aurora-silicon/x',
                'branch': 'main', 'archive_root': root, 'new_subject': 'Merge pull request #1', **extra}

    def test_guard_snapshot_increments_its_counter_and_records_exact_evr(self):
        for key in ('speakerguardd-v2', 'aurora-speaker-upgrade'):
            with self.subTest(key=key):
                item = self.item(key)
                self.assertEqual(module.tl.load_tracking(ROOT)['sources'][key]['merge'], 'manual')
                before = self.spec(key)
                version = module.tl.spec_field(before, 'Version')
                counter, _ = module.guard_snapshot_release(before, item['old'], key)
                date = datetime.date(2099, 11, 28)
                module.update_recipe(self.root, item, date)
                release = f'0.{counter + 1}.20991128git{NEW[:12]}'
                self.assertEqual(item['package_version'], f'{version}-{release}.fc44')
                self.assertIn('%global snapdate 20991128', self.spec(key))
                self.assertIn(f' - {version}-{release}\n', self.spec(key))
                self.assertTrue(any(re.fullmatch(pattern, f'packages/{key}/{key}.spec')
                                    for pattern in module.PATCH_PATHS))

    def test_aura_bumps_release_and_records_a_changelog_entry(self):
        before = int(module.tl.spec_field(self.spec('aura'), 'Release').split('%')[0])
        version = module.tl.spec_field(self.spec('aura'), 'Version')
        notes = module.update_recipe(self.root, self.item('aura'), TODAY)
        text = self.spec('aura')
        self.assertIn(f'%global commit {NEW}\n', text)
        self.assertIn(f'%autosetup -n aura-{NEW}\n', text)
        self.assertEqual(int(module.tl.spec_field(text, 'Release').split('%')[0]), before + 1)
        self.assertIn(f'%changelog\n* Fri Oct 23 2026 Aurora Silicon <hey@djdev.me> - {version}-{before + 1}\n'
                      f'- Track aurora-silicon/x main at {NEW[:7]}.\n', text)
        self.assertEqual(notes, [])

    def test_additional_recipes_track_their_merged_source_with_manual_review(self):
        tracking = module.tl.load_tracking(ROOT)['sources']
        for name in ('alsa-ucm-conf-aurora', 'aurora-bless',
                     'aurora-diag', 'aurora-firstboot', 'aurora-kbd-light',
                     'aurora-neo-platform-config', 'aurora-xart', 'upower-aurora'):
            with self.subTest(name=name):
                before = module.tl.spec_field(self.spec(name), 'Release').split('%')[0]
                notes = module.update_recipe(self.root, self.item(name), TODAY)
                text = self.spec(name)
                self.assertEqual(tracking[name]['merge'], 'manual')
                self.assertIn(f'%global commit {NEW}\n', text)
                self.assertEqual(int(module.tl.spec_field(text, 'Release').split('%')[0]), int(before) + 1)
                self.assertEqual(notes, [])
                self.assertTrue(any(re.fullmatch(pattern, f'packages/{name}/{name}.spec')
                                    for pattern in module.PATCH_PATHS))

    def test_kernel_release_candidate_uses_an_rpm_safe_version_and_resets_release(self):
        item = self.item('kernel-aurora', version='7.9.0-rc1')
        notes = module.update_recipe(self.root, item, TODAY)
        text = self.spec('kernel-aurora')
        self.assertEqual(module.tl.spec_field(text, 'Version'), '7.9.0~rc1')
        self.assertTrue(module.tl.spec_field(text, 'Release').startswith('1%{?dist}'))
        self.assertTrue(any('Version' in note for note in notes))

    def test_mismatched_unpack_directory_needs_review(self):
        item = self.item('kernel-aurora', version=self.pins['kernel-aurora']['version'])
        item['archive_root'] = 'unexpected-root-' + NEW
        module.update_recipe(self.root, item, TODAY)
        self.assertTrue(item.get('needs_review'))

    def test_mesa_keeps_its_numeric_version(self):
        item = self.item('mesa-aurora', version='26.3.0', upstream_version='26.3.0-devel')
        module.update_recipe(self.root, item, TODAY)
        self.assertEqual(module.tl.spec_field(self.spec('mesa-aurora'), 'Version'), '26.3.0')

    def test_mesa_moves_the_flatpak_gl_package_with_it(self):
        name = module.FLATPAK_GL
        shutil.copytree(ROOT / 'packages' / name, self.root / 'packages' / name)
        module.update_recipe(self.root, self.item('mesa-aurora', version='26.3.0'), TODAY)
        host, gl = self.spec('mesa-aurora'), self.spec(name)
        self.assertIn(f'%{{!?commit:%global commit {NEW}}}\n', gl)
        self.assertIn('%{!?host_version:%global host_version '
                      + module.tl.spec_field(host, 'Version') + '}\n', gl)
        self.assertIn('%{!?host_release:%global host_release '
                      + module.tl.spec_field(host, 'Release') + '}\n', gl)
        self.assertTrue(any(re.fullmatch(pattern, f'packages/{name}/{name}.spec')
                            for pattern in module.PATCH_PATHS))

    def test_mesa_dispatch_builds_the_lockstep_packages(self):
        requested = module.ci_inputs(['aura', 'mesa-aurora'])['rpms.yml']['packages'].split()
        self.assertEqual(requested, ['aura', module.FLATPAK_GL, 'mesa-aurora', module.GUEST])
        self.assertEqual(module.ci_inputs(['aura'])['rpms.yml']['packages'], 'aura')

    def test_mesa_moves_its_fedora45_overlays_with_it(self):
        name = module.GUEST
        shutil.copytree(ROOT / 'packages' / name, self.root / 'packages' / name)
        shutil.copy(ROOT / 'sources.json', self.root / 'sources.json')
        module.update_recipe(self.root, self.item('mesa-aurora', version='26.3.0'), TODAY)
        host = self.spec('mesa-aurora')
        overlay = (self.root / 'packages/mesa-aurora/f45/mesa-aurora.spec').read_text()
        guest = (self.root / 'packages' / name / 'f45' / f'{name}.spec').read_text()
        self.assertIn(f'%global commit {NEW}\n', overlay)
        self.assertEqual(module.tl.spec_field(overlay, 'Release'), module.tl.spec_field(host, 'Release'))
        self.assertRegex(overlay, r'(?m)^Epoch: 1$')
        release = module.tl.spec_field(host, 'Release').split('%')[0]
        self.assertIn(f'%changelog\n* Fri Oct 23 2026 Aurora Silicon <hey@djdev.me> - 1:26.3.0-{release}\n', overlay)
        self.assertIn(f'%{{!?commit:%global commit {NEW}}}\n', guest)
        self.assertIn('%{!?host_release:%global host_release ' + module.tl.spec_field(host, 'Release') + '}\n', guest)
        for path in ('packages/mesa-aurora/f45/mesa-aurora.spec', f'packages/{name}/f45/{name}.spec'):
            self.assertTrue(any(re.fullmatch(pattern, path) for pattern in module.PATCH_PATHS))

    def test_a_release_label_is_dropped_when_the_pin_moves(self):
        spec = self.root / 'packages/aura/aura.spec'
        head, marker, history = spec.read_text().partition('\n%changelog\n')
        head = head.replace('Name: aura\n', '# Tagged release.\n%global release_tag 9.9.9\nName: aura\n', 1)
        spec.write_text(head + marker + history)
        module.update_recipe(self.root, self.item('aura'), TODAY)
        text = self.spec('aura')
        self.assertNotIn('%global release_tag', text)
        self.assertNotIn('# Tagged release.', text)
        self.assertIn('Name: aura\n', text)
        self.assertIn('%{?release_tag:AURA_VERSION_TAG=%{release_tag}}', text)

    def test_changelog_history_is_never_rewritten(self):
        spec = self.root / 'packages/aura/aura.spec'
        old = self.pins['aura']['commit']
        spec.write_text(spec.read_text() + f'- Earlier entry naming {old[:7]}.\n')
        module.update_recipe(self.root, self.item('aura'), TODAY)
        self.assertIn(f'- Earlier entry naming {old[:7]}.\n', spec.read_text())

    def test_a_lower_version_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'would not upgrade'):
            module.update_recipe(self.root, self.item('kernel-aurora', version='1.0.0'), TODAY)

    def test_tracked_sources_have_specs(self):
        tracking = json.loads((ROOT / 'tracking.json').read_text())
        self.assertEqual(set(tracking['sources']), set(module.RECIPES))


if __name__ == '__main__':
    unittest.main()
