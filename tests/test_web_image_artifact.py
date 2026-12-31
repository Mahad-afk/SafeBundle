"""Check release helper failure paths without a Docker daemon."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
IMAGE = 'safebundle-web:' + 'a' * 40
IDENTITY = 'sha256:' + 'b' * 64
DOCKER_STUB = '''#!/bin/sh
case "$1 $2" in
  'image inspect')
    test -f present || exit 1
    cat present ;;
  'save '*) printf 'synthetic archive' ;;
  'load '*) cat >/dev/null; echo load >>calls; printf '%s' "$RESTORED_ID" >present ;;
  *) exit 2 ;;
esac
'''


@unittest.skipUnless(sys.platform.startswith('linux'), 'native Linux image artifact')
class WebImageArtifactTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'image-export'
        self.present = self.root / 'present'
        self.present.write_text(IDENTITY)
        stub = self.root / 'docker'
        stub.write_text(DOCKER_STUB)
        stub.chmod(0o755)

    def run_helper(self, mode, image=IMAGE, restored=IDENTITY):
        return subprocess.run(
            ['bash', str(ROOT / 'scripts/web_image_artifact.sh'), mode, image, str(self.folder)],
            cwd=self.root, env={**os.environ, 'PATH': str(self.root) + os.pathsep + os.environ['PATH'],
                                'RESTORED_ID': restored}, capture_output=True, text=True, timeout=10,
        )

    def export(self):
        result = self.run_helper('export')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_round_trip(self):
        self.export()
        self.present.unlink()
        result = self.run_helper('restore')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.present.read_text(), IDENTITY)

    def test_corrupt_archive_never_loaded(self):
        self.export()
        self.present.unlink()
        (self.folder / 'image.tar.gz').write_bytes(b'changed')
        self.assertNotEqual(self.run_helper('restore').returncode, 0)
        self.assertFalse((self.root / 'calls').exists())

    def test_existing_tag_never_replaced(self):
        self.export()
        self.assertNotEqual(self.run_helper('restore').returncode, 0)
        self.assertFalse((self.root / 'calls').exists())

    def test_wrong_loaded_identity_fails(self):
        self.export()
        self.present.unlink()
        self.assertNotEqual(self.run_helper('restore', restored='sha256:' + 'c' * 64).returncode, 0)

    def test_existing_output_and_unversioned_tag_refused(self):
        self.export()
        self.assertNotEqual(self.run_helper('export').returncode, 0)
        self.assertNotEqual(self.run_helper('export', image='safebundle-web:latest').returncode, 0)
