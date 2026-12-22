import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from cryptography.exceptions import InvalidTag
from access import Document, VirtualFile
from storage import BLOCK, MAGIC, digest
from vault import Vault, seal


class StreamingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.v = Vault(self.base / "vault")
        self.v.root.mkdir()
        self.key = os.urandom(32)
        self.src = self.base / "pasta"
        self.src.mkdir()
        self.file = self.src / "vídeo.bin"
        self.member = "pasta/vídeo.bin"
        self.out = self.base / "out"
        self.out.mkdir()

    def test_large(self):
        with self.file.open("wb") as f:
            f.seek(65 * BLOCK)
            f.write(b"fim")
        p = self.v.store(self.src, self.key)
        restored = self.v.release(p, self.key, self.out)
        with self.file.open("rb") as a, (restored / self.file.name).open("rb") as b:
            self.assertEqual(digest(a), digest(b))

    def test_range(self):
        data = os.urandom(BLOCK * 2 + 17)
        self.file.write_bytes(data)
        p = self.v.store(self.src, self.key)
        d = Document(self.v, p, self.key, self.member)
        self.assertEqual(len(d.data), 4096)
        self.assertEqual(VirtualFile(d)[BLOCK-70:BLOCK+150], data[BLOCK-70:BLOCK+150])
        with self.v.archive(p, self.key) as z, z.open(self.member) as stream:
            self.assertEqual(stream.read(BLOCK+234), data[:BLOCK+234])
            self.assertEqual(stream.read(), data[BLOCK+234:])

    def test_swapped_blocks(self):
        self.file.write_bytes(os.urandom(2 * BLOCK))
        p = self.v.store(self.src, self.key)
        a = len(MAGIC)
        b = a + BLOCK + 16
        c = b + BLOCK + 16
        original = p.read_bytes()
        p.write_bytes(original[:a] + original[b:c] + original[a:b] + original[c:])
        self.assertRaises(InvalidTag, self.v.release, p, self.key, self.out)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertTrue(p.exists())

    def test_legacy_read_then_edit(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.comment = os.fsencode(self.base)
            z.writestr("pasta/", b"")
            z.writestr(self.member, b"antes")
            z.writestr("pasta/vazio", b"")
        path = self.v.root / "legado.valt"
        original = seal(self.key, buf.getvalue(), path.name.encode())
        path.write_bytes(original)
        doc = Document(self.v, path, self.key, self.member)
        self.addCleanup(doc.cleanup)
        with patch("access.runtime_dir", return_value=self.out):
            file = doc.start(True)
        self.assertEqual(file.read_bytes(), b"antes")
        file.write_bytes(b"depois")
        with patch("storage.os.fsync", side_effect=OSError):
            self.assertRaises(OSError, doc.save)
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(doc.save())
        with self.v.archive(path, self.key) as z:
            self.assertEqual(z.read(self.member), b"depois")
            self.assertEqual(z.read("pasta/vazio"), b"")
            self.assertEqual(z.comment, os.fsencode(self.base))

    def test_conflicting_writers(self):
        self.file.write_bytes(b"primeiro")
        p = self.v.store(self.src, self.key)
        version = p.stat()
        self.file.write_bytes(b"segundo")
        self.v.write_folder(self.src, self.key, p, b"", version)
        self.file.write_bytes(b"terceiro")
        self.assertRaises(OSError, self.v.write_folder, self.src, self.key, p, b"", version)
        with self.v.archive(p, self.key) as z:
            self.assertEqual(z.read(self.member), b"segundo")
