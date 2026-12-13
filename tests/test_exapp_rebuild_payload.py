from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from scripts.exapp_rebuild_payload import tree_fingerprint


class RebuildPayloadTests(unittest.TestCase):
    def test_digest_tracks_bytes_names_and_mode_not_timestamps(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            file = root / "payload.js"
            file.write_bytes(b"abc")
            original = tree_fingerprint(root)
            os.utime(file, (10, 10))
            self.assertEqual(tree_fingerprint(root), original)
            file.write_bytes(b"def")
            self.assertNotEqual(tree_fingerprint(root), original)
            file.write_bytes(b"abc")
            self.assertEqual(tree_fingerprint(root), original)
            file.rename(root / "renamed.js")
            self.assertNotEqual(tree_fingerprint(root), original)
            file = root / "renamed.js"
            before = tree_fingerprint(root)
            file.chmod(0o700)
            self.assertNotEqual(tree_fingerprint(root), before)

    def test_generated_bytecode_is_excluded_but_source_is_not(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "app.py").write_text("value = 1")
            original = tree_fingerprint(root)
            cache = root / "__pycache__"
            cache.mkdir()
            (cache / "app.cpython-313.pyc").write_bytes(b"build timestamp")
            self.assertEqual(tree_fingerprint(root), original)
            (root / "app.py").write_text("value = 2")
            self.assertNotEqual(tree_fingerprint(root), original)

    def test_symlink_identity_not_external_content(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "file").write_bytes(b"content")
            link = root / "link"
            link.symlink_to("outside-a")
            before = tree_fingerprint(root)
            link.unlink()
            link.symlink_to("outside-b")
            self.assertNotEqual(tree_fingerprint(root), before)

    def test_empty_tree_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                tree_fingerprint(Path(folder))


if __name__ == "__main__":
    unittest.main()
