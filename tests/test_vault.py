import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.exceptions import InvalidTag
from vault import Vault


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.v = Vault(self.base / "vault")
        self.src = self.base / "Meus dados"
        self.src.mkdir()
        (self.src / "vazia").mkdir()
        (self.src / "ação.txt").write_bytes(b"segredo de teste")
        (self.src / "zero").touch()
        self.out = self.base / "out"
        self.out.mkdir()
        self.code = os.urandom(32)
        self.pw = "senha de teste 123"
        self.v.setup(self.pw, self.code)
        self.key = self.v.unlock(self.pw)

    def test_roundtrip(self):
        p = self.v.store(self.src, self.key)
        self.assertNotIn(b"segredo de teste", p.read_bytes())
        self.assertNotIn(b"Meus dados", p.read_bytes())
        restored = self.v.export(p, self.key, self.out) / self.src.name
        self.assertTrue((restored / "vazia").is_dir())
        self.assertEqual((restored / "zero").stat().st_size, 0)
        self.assertEqual((restored / "ação.txt").read_bytes(), (self.src / "ação.txt").read_bytes())

    def test_snap_real_home(self):
        with patch.dict(os.environ, HOME=str(self.base / "snap/valtsnap/1"),
                        SNAP_REAL_HOME=str(self.base)):
            with self.assertRaises(ValueError):
                self.v.move_in(self.base / "snap/valtsnap", self.key)
            path = self.v.move_in(self.src, self.key)
            self.assertFalse(self.src.exists())
            self.v.release(path, self.key)
            self.assertEqual((self.src / "ação.txt").read_bytes(), b"segredo de teste")

    def test_reset(self):
        self.assertRaises(InvalidTag, self.v.setup, self.pw, os.urandom(32), True)
        self.v.setup(self.pw+"!", self.code, True)
        self.assertRaises(InvalidTag, self.v.unlock, self.pw)
        self.assertEqual(self.v.unlock(self.pw+"!"), self.key)

    def test_tampering(self):
        p = self.v.store(self.src, self.key)
        blob = p.read_bytes()
        for bad in (blob[:-1], blob[:20]+bytes([blob[20]^1])+blob[21:]):
            p.write_bytes(bad)
            self.assertRaises(InvalidTag, self.v.export, p, self.key, self.out)
        self.assertFalse(list(self.out.iterdir()))

    def test_link(self):
        (self.src / "link").symlink_to(self.v.header)
        self.assertRaises(ValueError, self.v.store, self.src, self.key)

    def test_overlap(self):
        self.assertRaises(ValueError, self.v.store, self.base, self.key)

    def test_limits(self):
        with patch("storage.MAX_ITEMS", 1):
            self.assertRaises(ValueError, self.v.store, self.src, self.key)
        self.assertFalse(list(self.v.root.glob("*.valt")))

    def test_write_failure(self):
        with patch("vault.os.fsync", side_effect=OSError):
            self.assertRaises(OSError, self.v.store, self.src, self.key)
        self.assertEqual(list(self.v.root.iterdir()), [self.v.header])
        self.assertTrue((self.src / "ação.txt").exists())

    def move(self):
        with patch.object(Path, "home", return_value=self.base):
            return self.v.move_in(self.src, self.key)

    def test_move_release(self):
        p = self.move()
        self.assertFalse(self.src.exists())
        self.assertEqual(self.src, self.v.release(p, self.key))
        self.assertFalse(p.exists())
        self.assertTrue((self.src / "vazia").is_dir())
        self.assertEqual((self.src / "ação.txt").read_bytes(), b"segredo de teste")

    def test_collision(self):
        p = self.move()
        self.src.mkdir()
        self.assertRaises(FileExistsError, self.v.release, p, self.key)
        self.assertTrue(p.exists())
        self.assertTrue(self.v.release(p, self.key, self.out).is_dir())

    def test_failure_before_removal(self):
        with patch("vault.os.fsync", side_effect=OSError):
            self.assertRaises(OSError, self.move)
        self.assertTrue((self.src / "ação.txt").is_file())

    def test_corrupt_release(self):
        p = self.move()
        p.write_bytes(p.read_bytes()[:-1])
        self.assertRaises(InvalidTag, self.v.release, p, self.key)
        self.assertTrue(p.exists())
        self.assertFalse(self.src.exists())
