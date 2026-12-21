import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from access import Document, readonly_ops, runtime_dir
from vault import Vault


class ExternalAccess(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        src = self.base / "pasta"
        src.mkdir()
        (src / "teste.txt").write_bytes(b"original")
        (src / "outro").write_bytes(b"outro")
        self.vault = Vault(self.base / "vault")
        self.vault.root.mkdir()
        self.key = os.urandom(32)
        self.path = self.vault.store(src, self.key, remember=True)
        self.doc = Document(self.vault, self.path, self.key, "pasta/teste.txt")
        self.addCleanup(self.doc.cleanup)
        with patch("access.runtime_dir", return_value=self.base):
            self.file = self.doc.start(True)

    def test_edit_and_cleanup(self):
        self.assertEqual([self.file], list(self.file.parent.iterdir()))
        self.assertFalse(self.doc.save())
        new = self.file.with_suffix(".tmp")
        new.write_bytes(b"texto editado")
        new.replace(self.file)
        self.assertTrue(self.doc.save())
        self.assertFalse(self.doc.save())
        self.assertNotIn(b"texto editado", self.path.read_bytes())
        with self.vault.archive(self.path, self.key) as z:
            self.assertEqual(z.read("pasta/teste.txt"), b"texto editado")
            self.assertEqual(z.read("pasta/outro"), b"outro")
            self.assertEqual(z.comment, os.fsencode(self.base))
        self.doc.cleanup()
        self.assertFalse(self.file.parent.exists())

    def test_conflict(self):
        self.file.write_bytes(b"modificado")
        self.path.write_bytes(b"nova versao externa")
        self.assertRaises(OSError, self.doc.save)
        self.assertEqual(self.path.read_bytes(), b"nova versao externa")

    def test_empty_and_link(self):
        original = self.path.read_bytes()
        self.file.write_bytes(b"")
        self.assertRaises(ValueError, self.doc.save)
        self.file.unlink()
        self.file.symlink_to(self.path)
        self.assertRaises(OSError, self.doc.save)
        self.assertEqual(original, self.path.read_bytes())

    def test_save_error(self):
        original = self.path.read_bytes()
        self.file.write_bytes(b"modificado")
        with patch("vault.os.fsync", side_effect=OSError):
            self.assertRaises(OSError, self.doc.save)
        self.assertEqual(original, self.path.read_bytes())
        self.assertTrue(self.doc.save())

    def test_runtime(self):
        with patch.dict(os.environ, XDG_RUNTIME_DIR="/tmp"):
            self.assertRaises(OSError, runtime_dir)

    def test_fuse(self):
        try:
            import pyfuse3
            import trio
        except ImportError:
            self.skipTest("pyfuse3 opcional")

        async def read():
            fs = readonly_ops("teste.txt", b"abcdef")
            self.assertEqual((await fs.lookup(1, b"teste.txt", None)).st_size, 6)
            with self.assertRaises(pyfuse3.FUSEError):
                await fs.lookup(1, b"outro", None)
            with self.assertRaises(pyfuse3.FUSEError):
                await fs.open(2, os.O_WRONLY, None)
            self.assertEqual(await fs.read(2, 2, 3), b"cde")
        trio.run(read)
