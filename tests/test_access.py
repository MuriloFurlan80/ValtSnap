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
        with patch("access.is_tmpfs", return_value=False), patch.dict(os.environ, XDG_RUNTIME_DIR="/tmp"):
            self.assertRaises(OSError, runtime_dir)

    def test_private_fallback(self):
        with patch("access.compatible_tmp", return_value=False), patch(
                "access.is_tmpfs", return_value=True), patch.dict(
                os.environ, XDG_RUNTIME_DIR=str(self.base)):
            self.assertEqual(runtime_dir(), self.base)

    def test_shared_directory_requirements(self):
        from access import compatible_tmp
        import stat
        from types import SimpleNamespace
        info = SimpleNamespace(st_mode=stat.S_IFDIR | 0o1777, st_uid=0)
        with patch.object(Path, "lstat", return_value=info), patch(
                "access.is_tmpfs", return_value=True):
            self.assertTrue(compatible_tmp(Path("/tmp")))
            info.st_mode = stat.S_IFDIR | 0o777
            self.assertFalse(compatible_tmp(Path("/tmp")))
            info.st_mode = stat.S_IFDIR | 0o1777
            info.st_uid = 1000
            self.assertFalse(compatible_tmp(Path("/tmp")))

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


class FolderTests(unittest.TestCase):
    def setUp(self):
        from access import FolderSession
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.vault = Vault(self.base / "vault")
        self.vault.root.mkdir()
        self.key = os.urandom(32)
        self.src = self.base / "Pessoal"
        self.src.mkdir()
        self.path = self.vault.store(self.src, self.key, remember=True)
        (self.base / "runtime").mkdir()
        def open_session():
            with patch("access.runtime_dir", return_value=self.base / "runtime"):
                return FolderSession(self.vault, self.path, self.key)
        self.reopen = open_session
        self.session = self.reopen()

    def test_empty_add_remove_reopen(self):
        s = self.session
        self.assertEqual(list(s.folder.iterdir()), [])
        (s.folder/"foto.jpg").write_bytes(b"fake")
        (s.folder/"docs").mkdir()
        (s.folder/"docs"/"olá").write_text("teste")
        self.assertFalse(s.save(wait=True))
        self.assertTrue(s.save(wait=True))
        s.cleanup()
        self.assertFalse(s.directory.exists())
        s = self.reopen()
        self.assertEqual((s.folder/"foto.jpg").read_bytes(), b"fake")
        (s.folder/"foto.jpg").rename(self.base/"fora.jpg")
        (s.folder/"docs"/"olá").unlink()
        (s.folder/"docs").rmdir()
        s.save()
        s.cleanup()
        with self.vault.archive(self.path, self.key) as z:
            self.assertEqual(z.namelist(), ["Pessoal/"])
            self.assertEqual(z.comment, os.fsencode(self.base))

    def test_failed_write_keeps_both(self):
        s = self.session
        old = self.path.read_bytes()
        (s.folder/"novo").write_text("novo")
        with patch("vault.os.fsync", side_effect=OSError):
            self.assertRaises(OSError, s.save)
        self.assertRaises(OSError, s.cleanup)
        self.assertTrue((s.folder/"novo").exists())
        self.assertEqual(old, self.path.read_bytes())

    def test_unexpected_sibling(self):
        s = self.session
        (s.directory/"acidental").write_text("não apagar")
        self.assertRaises(ValueError, s.save)
        self.assertRaises(ValueError, s.cleanup)

    def test_no_link(self):
        s = self.session
        (s.folder/"atalho").symlink_to(self.path)
        self.assertRaises(ValueError, s.save)


class SafetyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.runtime = self.base / "work"
        self.runtime.mkdir()
        self.enterContext(patch("access.runtime_dir", return_value=self.runtime))
        self.vault = Vault(self.base / "vault")
        self.vault.root.mkdir()
        self.key = os.urandom(32)
        src = self.base / "docs"
        src.mkdir()
        (src / "a").write_bytes(b"original")
        (src / "b").write_bytes(b"second")
        self.path = self.vault.store(src, self.key)

    def document(self):
        doc = Document(self.vault, self.path, self.key, "docs/a")
        doc.start(True)
        return doc

    def test_save_as(self):
        doc = self.document()
        extra = doc.directory / "v2"
        extra.write_bytes(b"new")
        self.assertRaises(OSError, doc.save)
        with self.assertRaises(OSError):
            doc.cleanup()
        self.assertEqual(extra.read_bytes(), b"new")
        self.assertTrue(doc.file.exists())
        extra.rename(self.base / "v2")
        doc.cleanup()

    def test_last_second_write(self):
        doc = self.document()
        doc.save()
        doc.file.write_bytes(b"late change")
        with self.assertRaises(OSError):
            doc.cleanup()
        self.assertTrue(doc.save())
        doc.cleanup()
        with self.vault.archive(self.path, self.key) as z:
            self.assertEqual(z.read("docs/a"), b"late change")

    def test_discard_missing_and_renamed(self):
        doc = self.document()
        other = doc.directory / "renamed"
        doc.file.rename(other)
        with self.assertRaises(OSError):
            doc.cleanup(discard=True)
        self.assertTrue(other.exists())
        other.rename(self.base / "saved")
        folder = doc.directory
        doc.cleanup(discard=True)
        self.assertFalse(folder.exists())

    def test_retry_cleanup(self):
        from access import FolderSession
        unlink = os.unlink
        for fail_at in (1, 2):
            s = FolderSession(self.vault, self.path, self.key)
            count = 0

            def fail(*args, **kw):
                nonlocal count
                count += 1
                if count == fail_at:
                    raise PermissionError()
                unlink(*args, **kw)
            with patch("os.unlink", side_effect=fail):
                self.assertRaises(PermissionError, s.cleanup)
            self.assertTrue(s.closing)
            self.assertRaises(OSError, s.save)
            s.cleanup()
            self.assertFalse(s.directory.exists())
            with self.vault.archive(self.path, self.key) as z:
                self.assertEqual(z.read("docs/a"), b"original")
                self.assertEqual(z.read("docs/b"), b"second")

    def test_retry_preserves_late_changes(self):
        from access import FolderSession
        s = FolderSession(self.vault, self.path, self.key)
        with patch("os.unlink", side_effect=PermissionError):
            self.assertRaises(PermissionError, s.cleanup)
        (s.folder / "b").write_bytes(b"late")
        with self.assertRaises((ValueError, OSError)):
            s.cleanup()
        self.assertEqual((s.folder / "b").read_bytes(), b"late")
        self.assertTrue((s.folder / "a").exists())

    def test_interrupted_recovery_preserves_original(self):
        from access import interrupted, rescue
        doc = self.document()
        doc.file.write_bytes(b"late")
        (doc.directory / "extra").write_bytes(b"second version")
        original = self.path.read_bytes()
        folder, identity = next(interrupted(self.vault))
        self.assertEqual(folder, doc.directory)
        with patch("vault.os.fsync", side_effect=OSError):
            self.assertRaises(OSError, rescue, self.vault, self.key, folder, identity)
        self.assertTrue(doc.file.exists())
        name = rescue(self.vault, self.key, folder, identity)
        self.assertFalse(folder.exists())
        self.assertEqual(self.path.read_bytes(), original)
        recovered, = set(self.vault.root.glob("*.valt")) - {self.path}
        with self.vault.archive(recovered, self.key) as z:
            self.assertEqual(z.read(name + "/a"), b"late")
            self.assertEqual(z.read(name + "/extra"), b"second version")
        restored = self.vault.release(recovered, self.key, self.base)
        self.assertEqual((restored / "extra").read_bytes(), b"second version")

    def test_interrupted_skips_foreign_and_replaced_directory(self):
        from access import interrupted, rescue
        doc = self.document()
        original = doc.directory
        original.rename(self.runtime / "unrelated")
        original.symlink_to(self.runtime / "unrelated")
        self.assertEqual(list(interrupted(self.vault)), [])
        self.assertRaises(OSError, rescue, self.vault, self.key, original, doc.identity)
        self.assertEqual(doc.file.read_bytes(), b"original")

    def test_cleanup_retry_after_last_file(self):
        from access import FolderSession
        s = FolderSession(self.vault, self.path, self.key)
        actual = Path.rmdir

        def fail(path):
            if path == s.directory:
                raise PermissionError()
            actual(path)

        with patch.object(Path, "rmdir", fail):
            self.assertRaises(PermissionError, s.cleanup)
        self.assertFalse(s.folder.exists())
        s.cleanup()
        self.assertFalse(s.directory.exists())
        with self.vault.archive(self.path, self.key) as z:
            self.assertEqual(z.read("docs/b"), b"second")

    def test_late_extra_during_unlink(self):
        doc = self.document()
        actual = Path.unlink
        extra = doc.directory / "late"

        def add_extra(path):
            extra.write_bytes(b"new")
            actual(path)

        with patch.object(Path, "unlink", add_extra):
            self.assertRaises(OSError, doc.cleanup)
        self.assertTrue(doc.removed)
        self.assertEqual(extra.read_bytes(), b"new")
        extra.rename(self.base / "recovered")
        doc.cleanup()
