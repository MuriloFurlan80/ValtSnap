"""Atomic streaming snapshots with read compatibility for format 1."""
import fcntl
import io
import os
import shutil
import struct
import stat
import tempfile
import uuid
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

import storage

LEGACY_LIMIT = 64 * 1024**2
MAGIC = b"ValtSnap1"


def seal(key, data, label):
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, MAGIC + label)


def unseal(key, data, label):
    return AESGCM(key).decrypt(data[:12], data[12:], MAGIC + label)


def derive(password, salt):
    return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(password.encode())


def commit(path, data, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            if tmp.read_bytes() != data:
                raise IOError("Falha na verificação")
            if replace:
                tmp.replace(path)
            else:
                os.link(tmp, path)
            fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def archive_root(folder, alias):
    if alias is None:
        return Path(folder.name)
    if not alias or alias.startswith(".") or "/" in alias or "\0" in alias:
        raise ValueError("Nome inválido")
    return Path(alias)


class Vault:
    def __init__(self, root):
        self.root = Path(root)
        self.header = self.root / "chaves.v1"

    def setup(self, password, code, reset=False):
        if len(password) < 12 or len(code) != 32:
            raise ValueError("Credenciais inválidas")
        if reset:
            master = unseal(code, self.read_header()[76:], b"recovery")
        else:
            self.root.mkdir(mode=0o700, exist_ok=True)
            if self.root.is_symlink() or any(self.root.iterdir()):
                raise ValueError("Diretório ocupado")
            master = os.urandom(32)
        salt = os.urandom(16)
        data = salt + seal(derive(password, salt), master, b"password")
        commit(self.header, data + seal(code, master, b"recovery"), reset)

    def read_header(self):
        data = self.header.read_bytes()
        if len(data) != 136:
            raise ValueError("Cabeçalho inválido")
        return data

    def unlock(self, password):
        data = self.read_header()
        return unseal(derive(password, data[:16]), data[16:76], b"password")

    def separate(self, folder):
        a, b = folder.resolve(), self.root.resolve()
        if a.is_relative_to(b) or b.is_relative_to(a):
            raise ValueError("Pastas sobrepostas")

    def write_folder(self, folder, key, path, comment, version=None, validate=None, *, root_name=None):
        root = archive_root(folder, root_name)
        if version is not None and self.move_pending(path):
            raise OSError("Transferência incompleta")
        self.separate(folder)
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("Pasta inválida")

        def fail(error):
            raise error

        def fill(writer):
            for base, dirs, files, fd in os.fwalk(folder, onerror=fail):
                rel = root / Path(base).relative_to(folder)
                if os.path.ismount(base):
                    raise ValueError("Ponto de montagem")
                writer.add(rel.as_posix() + "/")
                for name in dirs + files:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if stat.S_ISLNK(info.st_mode) or os.path.ismount(Path(base) / name):
                        raise ValueError("Link ou montagem")
                for name in files:
                    with storage.open_regular(name, fd) as src:
                        before = os.fstat(src.fileno())
                        writer.add((rel / name).as_posix(), src)
                        after = os.stat(name, dir_fd=fd, follow_symlinks=False)
                        if (not os.path.samestat(before, after) or before.st_ctime_ns != after.st_ctime_ns
                                or src.tell() != before.st_size):
                            raise ValueError("Arquivo alterado")

        storage.write_archive(path, key, comment, fill, version, validate)

    def store(self, folder, key, remember=False, *, root_name=None):
        path = self.root / (uuid.uuid4().hex + ".valt")
        self.write_folder(folder, key, path, os.fsencode(folder.parent) if remember else b"",
                          root_name=root_name)
        return path

    def archive(self, path, key):
        stream = storage.open_regular(path)
        try:
            if stream.read(len(storage.MAGIC)) == storage.MAGIC:
                return storage.Archive(stream, key, path.name.encode())
            stream.seek(0)
            if os.fstat(stream.fileno()).st_size > LEGACY_LIMIT + 28:
                raise ValueError("Formato inválido")
            data = unseal(key, stream.read(), path.name.encode())
        except Exception:
            stream.close()
            raise
        stream.close()
        return zipfile.ZipFile(io.BytesIO(data))

    def export(self, path, key, parent, prefix="Restaurado-"):
        self.separate(parent)
        with self.archive(path, key) as z:
            dest = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
            try:
                for item in z.infolist():
                    if any(p in ("", ".", "..") for p in item.filename.rstrip("/").split("/")):
                        raise ValueError("Caminho inválido")
                    target = dest / item.filename
                    if item.is_dir():
                        target.mkdir(mode=0o700)
                    else:
                        with z.open(item) as src, target.open("xb") as out:
                            shutil.copyfileobj(src, out, storage.BLOCK)
            except Exception:
                shutil.rmtree(dest)
                raise
            return dest

    def check_source(self, folder):
        home = Path(os.getenv("SNAP_REAL_HOME", Path.home()))
        folder = folder.absolute()
        if folder.is_symlink() or folder.resolve() != folder or not folder.is_relative_to(home):
            raise ValueError("Escolha uma pasta local na sua área pessoal.")
        self.separate(folder)
        if any(part.startswith(".") for part in folder.relative_to(home).parts):
            raise ValueError("Pasta oculta")
        if (folder / "chaves.v1").exists() or folder.is_relative_to(home / "snap"):
            raise ValueError("Pasta reservada")
        if folder == home or os.path.ismount(folder):
            raise ValueError("Pasta reservada")
        return folder

    def move_in(self, folder, key):
        folder = self.check_source(folder)
        for marker in self.root.glob("*.moving"):
            previous = marker.with_suffix(".valt")
            if previous.is_file():
                pending = self.move_source(previous, key)
                if pending.is_relative_to(folder) or folder.is_relative_to(pending):
                    raise ValueError("Transferência incompleta")
        info = folder.lstat()
        path = self.store(folder, key, remember=True)
        # Persist an authenticated identity before removing the first original.
        # The original path stays inside the encrypted archive.
        identity = struct.pack(">QQ", info.st_dev, info.st_ino)
        marker = path.with_suffix(".moving")
        commit(marker, seal(key, identity, marker.name.encode()))
        self._finish_move(path, key, retry=False)
        return path

    def move_pending(self, path):
        return os.path.lexists(path.with_suffix(".moving"))

    def move_source(self, path, key):
        with self.archive(path, key) as z:
            name = z.namelist()[0].rstrip("/")
            if not z.comment or not name or name in (".", "..") or "/" in name:
                raise ValueError("Origem inválida")
            parent = Path(os.fsdecode(z.comment))
            if not parent.is_absolute():
                raise ValueError("Origem inválida")
            return parent / name

    def keep_originals(self, path):
        fd = os.open(self.root, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            path.with_suffix(".moving").unlink()
            os.fsync(fd)
        finally:
            os.close(fd)

    def resume_move(self, path, key):
        self._finish_move(path, key, retry=True)

    def _finish_move(self, path, key, retry):
        marker = path.with_suffix(".moving")
        fd = os.open(self.root, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with storage.open_regular(marker) as stream:
                identity = unseal(key, stream.read(1024), marker.name.encode())
            folder = self.check_source(self.move_source(path, key))
            try:
                info = folder.lstat()
            except FileNotFoundError:
                if not retry:
                    raise
                sync_dir(folder.parent)
            else:
                if (not stat.S_ISDIR(info.st_mode) or
                        identity != struct.pack(">QQ", info.st_dev, info.st_ino)):
                    raise OSError("A pasta original foi substituída")
                with self.archive(path, key) as z:
                    verify_tree(z, folder, remove=True, allow_missing=retry)
            marker.unlink()
            os.fsync(fd)
        finally:
            os.close(fd)

    def release(self, path, key, parent=None):
        if self.move_pending(path):
            raise OSError("Transferência incompleta")
        version = path.lstat()
        with self.archive(path, key) as z:
            name = z.namelist()[0].rstrip("/")
            if not name or "/" in name or name in (".", ".."):
                raise ValueError("Nome inválido")
            if parent is None:
                if not z.comment:
                    raise FileNotFoundError()
                parent = Path(os.fsdecode(z.comment))
            target = parent / name
            if not parent.is_absolute() or parent.resolve() != parent or not parent.is_dir():
                raise FileNotFoundError()
            self.separate(target)
            if os.path.lexists(target):
                raise FileExistsError()
            # A private staging area keeps incomplete exports out of the final path.
            with tempfile.TemporaryDirectory(dir=parent, prefix=".valtsnap-") as tmp:
                for item in z.infolist():
                    parts = item.filename.rstrip("/").split("/")
                    if parts[0] != name or any(p in ("", ".", "..") for p in parts):
                        raise ValueError("Caminho inválido")
                    out = Path(tmp) / item.filename
                    if item.is_dir():
                        out.mkdir(mode=0o700)
                    else:
                        with z.open(item) as src, out.open("xb") as stream:
                            shutil.copyfileobj(src, stream, storage.BLOCK)
                            stream.flush()
                            os.fsync(stream.fileno())
                staged = Path(tmp) / name
                verify_tree(z, staged)
                for base, _, _ in os.walk(staged, topdown=False):
                    sync_dir(base)
                rename_new(staged, target)
                sync_dir(parent)
            verify_tree(z, target)
        fd = os.open(self.root, os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            storage.check_version(path, version)
            path.unlink()
            os.fsync(fd)
        finally:
            os.close(fd)
        return target


def sync_dir(folder):
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def rename_new(source, target):
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    # Linux renameat2(AT_FDCWD, ..., RENAME_NOREPLACE)
    if libc.renameat2(-100, os.fsencode(source), -100, os.fsencode(target), 1):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def verify_tree(z, folder, remove=False, allow_missing=False, *, root_name=None):
    root = archive_root(folder, root_name)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Pasta inválida")
    expected = set(z.namelist())

    def fail(exc):
        raise exc

    def check(delete):
        seen = set()
        for base, dirs, files, fd in os.fwalk(folder, topdown=False, onerror=fail):
            rel = root / Path(base).relative_to(folder)
            if os.path.ismount(base) or rel.as_posix() + "/" not in expected:
                raise ValueError("Subpasta alterada")
            seen.add(rel.as_posix() + "/")
            for name in files:
                member = (rel / name).as_posix()
                if member not in expected:
                    raise ValueError("Arquivo inesperado")
                seen.add(member)
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError("Arquivo especial ou com múltiplos links")
                raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                with os.fdopen(raw, "rb") as f:
                    with z.open(member) as original:
                        while True:
                            chunk = original.read(storage.BLOCK)
                            if chunk != f.read(storage.BLOCK):
                                raise ValueError("Conteúdo alterado")
                            if not chunk:
                                break
                    current = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if not os.path.samestat(info, current) or info.st_ctime_ns != current.st_ctime_ns:
                        raise ValueError("Arquivo alterado")
                    if delete:
                        os.unlink(name, dir_fd=fd)
            for name in dirs:
                if (not stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode)
                        or (rel / name).as_posix() + "/" not in expected):
                    raise ValueError("Subpasta alterada")
                if delete:
                    os.rmdir(name, dir_fd=fd)
        if allow_missing and not delete:
            # Members already removed must still be readable from the vault.
            for member in expected - seen:
                if not member.endswith("/"):
                    with z.open(member) as stream:
                        while stream.read(storage.BLOCK):
                            pass
        if not allow_missing and seen != expected:
            raise ValueError("Lista de arquivos alterada")

    check(False)
    if remove:
        check(True)
        folder.rmdir()
        sync_dir(folder.parent)
