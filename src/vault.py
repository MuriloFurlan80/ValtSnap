"""Local encrypted snapshots, format 1. No plaintext staging on import."""
import io
import os
import shutil
import stat
import tempfile
import uuid
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

LIMIT = 64 * 1024**2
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

    def pack(self, folder, comment=b"", check_mounts=False):
        self.separate(folder)
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("Pasta inválida")
        buf = io.BytesIO()
        count = 0

        def fail(error):
            raise error

        with zipfile.ZipFile(buf, "w") as z:
            z.comment = comment
            for base, dirs, files, fd in os.fwalk(folder, onerror=fail):
                rel = Path(base).relative_to(folder.parent)
                if check_mounts and (os.path.ismount(base) or any(os.path.ismount(Path(base) / n) for n in dirs + files)):
                    raise ValueError("Ponto de montagem")
                z.writestr(rel.as_posix() + "/", b"")
                count += len(dirs) + len(files)
                if count > 2000:
                    raise ValueError("Muitos itens")
                for name in dirs + files:
                    mode = os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
                    if name in dirs and stat.S_ISDIR(mode):
                        continue
                    if name in dirs or not stat.S_ISREG(mode):
                        raise ValueError("Link ou arquivo especial")
                    raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                    with os.fdopen(raw, "rb") as src:
                        before = os.fstat(raw)
                        if not stat.S_ISREG(before.st_mode) or before.st_size + buf.tell() > LIMIT:
                            raise ValueError("Arquivo inválido ou muito grande")
                        data = src.read(before.st_size + 1)
                        if len(data) != before.st_size or before.st_mtime_ns != os.fstat(raw).st_mtime_ns:
                            raise ValueError("Arquivo alterado")
                        z.writestr((rel / name).as_posix(), data)
        if not buf.tell() or buf.tell() > LIMIT:
            raise ValueError("Tamanho inválido")
        return buf.getvalue()

    def store(self, folder, key, remember=False):
        data = self.pack(folder, os.fsencode(folder.parent) if remember else b"", remember)
        path = self.root / (uuid.uuid4().hex + ".valt")
        blob = seal(key, data, path.name.encode())
        if unseal(key, blob, path.name.encode()) != data:
            raise IOError("Falha na verificação")
        commit(path, blob)
        return path

    def archive(self, path, key):
        if path.stat().st_size > LIMIT + 28:
            raise ValueError("Arquivo inválido")
        data = unseal(key, path.read_bytes(), path.name.encode())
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
                        with target.open("xb") as out:
                            out.write(z.read(item))
            except Exception:
                shutil.rmtree(dest)
                raise
            return dest

    def move_in(self, folder, key):
        folder = folder.absolute()
        if folder.is_symlink() or folder.resolve() != folder or not folder.is_relative_to(Path.home()):
            raise ValueError("Escolha uma pasta local na sua área pessoal.")
        self.separate(folder)
        if any(part.startswith(".") for part in folder.relative_to(Path.home()).parts):
            raise ValueError("Pasta oculta")
        if (folder / "chaves.v1").exists() or folder == Path.home() / "snap":
            raise ValueError("Pasta reservada")
        if folder == Path.home() or os.path.ismount(folder):
            raise ValueError("Pasta reservada")
        # Keep the source intact until the persisted ciphertext has been read back.
        path = self.store(folder, key, remember=True)
        with self.archive(path, key) as z:
            verify_tree(z, folder, remove=True)
        return path

    def release(self, path, key, parent=None):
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
                        with out.open("xb") as stream:
                            stream.write(z.read(item))
                            stream.flush()
                            os.fsync(stream.fileno())
                staged = Path(tmp) / name
                verify_tree(z, staged)
                for base, _, _ in os.walk(staged, topdown=False):
                    sync_dir(base)
                rename_new(staged, target)
                sync_dir(parent)
            verify_tree(z, target)
        path.unlink()
        sync_dir(self.root)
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


def verify_tree(z, folder, remove=False):
    expected = set(z.namelist())
    if z.testzip() is not None:
        raise ValueError("Arquivo danificado")

    def fail(exc):
        raise exc

    def check(delete):
        seen = set()
        for base, dirs, files, fd in os.fwalk(folder, topdown=False, onerror=fail):
            rel = Path(base).relative_to(folder.parent)
            seen.add(rel.as_posix() + "/")
            for name in files:
                member = (rel / name).as_posix()
                seen.add(member)
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
                    raise ValueError("Arquivo especial ou com múltiplos links")
                raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                with os.fdopen(raw, "rb") as f:
                    if f.read(info.st_size + 1) != z.read(member):
                        raise ValueError("Conteúdo alterado")
                    current = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if not os.path.samestat(info, current) or info.st_ctime_ns != current.st_ctime_ns:
                        raise ValueError("Arquivo alterado")
                    if delete:
                        os.unlink(name, dir_fd=fd)
            for name in dirs:
                if (rel / name).as_posix() + "/" not in expected:
                    raise ValueError("Subpasta alterada")
                if delete:
                    os.rmdir(name, dir_fd=fd)
        if seen != expected:
            raise ValueError("Lista de arquivos alterada")

    check(False)
    if remove:
        check(True)
        folder.rmdir()
        sync_dir(folder.parent)
