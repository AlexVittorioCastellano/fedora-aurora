import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import rpmtrust  # noqa: E402

KEY = '0123456789abcdef0123456789abcdef01234567'


def checksig_output(path, *lines):
    return '\n'.join([f'{path}:'] + [f'    {line}' for line in lines]) + '\n'


class VerifyRpmSignature(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def rpm(self, name):
        path = Path(self.tmp.name) / name
        path.write_bytes(b'rpm')
        return path

    def verify(self, path, output):
        rpmtrust.verify_rpm_signature(path, Path(self.tmp.name), KEY, check_output=lambda *a, **k: output)

    def test_name_with_bad_is_not_a_failure(self):
        path = self.rpm('gstreamer1-plugins-bad-free-1.28.9-1.fc45.aurora2.aarch64.rpm')
        self.verify(path, checksig_output(
            path,
            f'Header OpenPGP V4 EdDSA/SHA512 signature, key fingerprint: {KEY}: OK',
            'Header SHA256 digest: OK',
            'Payload SHA256 digest: OK'))

    def test_bad_signature_still_fails(self):
        path = self.rpm('gstreamer1-plugins-bad-free-1.28.9-1.fc45.aurora2.aarch64.rpm')
        with self.assertRaisesRegex(ValueError, 'signature check failed'):
            self.verify(path, checksig_output(
                path, f'Header OpenPGP V4 EdDSA/SHA512 signature, key fingerprint: {KEY}: BAD'))

    def test_nokey_fails(self):
        path = self.rpm('kernel-aurora-core-7.3.0-48.fc45.aurora.aarch64.rpm')
        with self.assertRaisesRegex(ValueError, 'signature check failed'):
            self.verify(path, checksig_output(
                path, f'Header OpenPGP V4 EdDSA/SHA512 signature, key fingerprint: {KEY}: NOKEY'))

    def test_unsigned_fails(self):
        path = self.rpm('aura-1.0.0~b18-1.fc45.aarch64.rpm')
        with self.assertRaisesRegex(ValueError, 'lacks a valid signature'):
            self.verify(path, checksig_output(path, 'Header SHA256 digest: OK', 'Payload SHA256 digest: OK'))


if __name__ == '__main__':
    unittest.main()
