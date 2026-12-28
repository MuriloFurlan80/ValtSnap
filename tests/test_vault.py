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

    def interrupt_move(self, fail_at=2):
        unlink = os.unlink
        removed = []

        def interrupt(name, *, dir_fd=None):
            if dir_fd is not None:
                if len(removed) + 1 == fail_at:
                    raise OSError("interrupção simulada")
                removed.append(name)
            return unlink(name, dir_fd=dir_fd)

        with patch("vault.os.unlink", side_effect=interrupt):
            self.assertRaises(OSError, self.move)
        path, = self.v.root.glob("*.valt")
        self.assertTrue(self.v.move_pending(path))
        self.assertEqual(len(removed), fail_at - 1)
        return path

    def test_resume_partial_move_after_restart(self):
        p = self.interrupt_move()
        reopened = Vault(self.v.root)
        self.assertEqual(reopened.move_source(p, self.key), self.src)
        self.assertRaises(OSError, reopened.release, p, self.key, self.out)
        for file in reopened.root.iterdir():
            self.assertNotIn(os.fsencode(self.src), file.read_bytes())
        with patch.object(Path, "home", return_value=self.base):
            reopened.resume_move(p, self.key)
            self.assertRaises(FileNotFoundError, reopened.resume_move, p, self.key)
        self.assertFalse(reopened.move_pending(p))
        self.assertFalse(self.src.exists())
        restored = reopened.release(p, self.key)
        self.assertEqual((restored / "ação.txt").read_bytes(), b"segredo de teste")
        self.assertTrue((restored / "zero").exists())

    def test_resume_refuses_extra_changed_and_replaced_folder(self):
        p = self.interrupt_move(fail_at=1)
        with patch.object(Path, "home", return_value=self.base):
            for name in ("novo", "ação.txt"):
                child = self.src / name
                child.write_bytes(b"nao apagar")
                self.assertRaises(ValueError, self.v.resume_move, p, self.key)
                self.assertEqual(child.read_bytes(), b"nao apagar")
                self.assertTrue((self.src / "zero").exists())
                child.unlink()
            self.src.rename(self.out / "outra")
            self.src.mkdir()
            self.assertRaises(OSError, self.v.resume_move, p, self.key)
        self.v.keep_originals(p)
        self.assertFalse(self.v.move_pending(p))
        self.assertTrue(p.exists())
        self.assertTrue(self.src.exists())

    def test_resume_with_missing_root_and_unfinished_marker(self):
        with patch("vault.sync_dir", side_effect=OSError):
            self.assertRaises(OSError, self.move)
        p, = self.v.root.glob("*.valt")
        self.assertFalse(self.src.exists())
        self.assertTrue(self.v.move_pending(p))
        with patch.object(Path, "home", return_value=self.base):
            self.v.resume_move(p, self.key)
        self.assertFalse(self.v.move_pending(p))

    def test_missing_member_is_read_before_partial_cleanup(self):
        from vault import verify_tree
        p = self.v.store(self.src, self.key)
        (self.src / "ação.txt").unlink()
        with self.v.archive(p, self.key) as archive:
            original = archive.open

            def read(item):
                if getattr(item, "filename", item) == "Meus dados/ação.txt":
                    raise OSError("leitura indisponível")
                return original(item)

            with patch.object(archive, "open", side_effect=read):
                self.assertRaises(OSError, verify_tree, archive, self.src,
                                  remove=True, allow_missing=True)
        self.assertTrue((self.src / "zero").exists())

    def test_recovery_alias(self):
        from vault import verify_tree
        for invalid in ("", ".", "..", ".hidden", "../outra", "/tmp", "a\0b"):
            self.assertRaises(ValueError, self.v.store, self.src, self.key, root_name=invalid)
        name = "Recuperado-123"
        p = self.v.store(self.src, self.key, root_name=name)
        with self.v.archive(p, self.key) as archive:
            self.assertEqual(archive.namelist()[0], name + "/")
            self.assertTrue(archive.read(name + "/ação.txt"))
            verify_tree(archive, self.src, root_name=name)

    def test_pending_refuses_second_move_or_edit(self):
        from access import Document, FolderSession
        p = self.interrupt_move()
        with self.assertRaisesRegex(ValueError, "Transferência incompleta"):
            self.move()
        self.assertRaises(OSError, FolderSession, self.v, p, self.key)
        self.assertRaises(OSError, Document, self.v, p, self.key, "Meus dados/zero")
        self.assertEqual(list(self.v.root.glob("*.valt")), [p])

    def test_corrupt_marker_keeps_every_remaining_file(self):
        p = self.interrupt_move(fail_at=1)
        marker = p.with_suffix(".moving")
        marker.write_bytes(marker.read_bytes()[:-1])
        with patch.object(Path, "home", return_value=self.base):
            self.assertRaises(InvalidTag, self.v.resume_move, p, self.key)
        self.assertTrue(self.v.move_pending(p))
        self.assertEqual((self.src / "ação.txt").read_bytes(), b"segredo de teste")
