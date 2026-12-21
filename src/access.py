"""One external document at a time, never a decrypted folder."""
import hashlib
import io
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from vault import LIMIT, commit, seal, unseal

vendor = Path(__file__).with_name("vendor")
if vendor.is_dir():
    sys.path.append(str(vendor))


def runtime_dir():
    path = Path(os.environ["XDG_RUNTIME_DIR"])
    info = path.lstat()
    if (not path.is_absolute() or path.resolve() != path or
            not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or
            info.st_mode & 0o077):
        raise OSError("Diretório de sessão inseguro")
    # Only use an explicitly memory-backed runtime directory, never /tmp.
    mounts = Path("/proc/self/mountinfo").read_text().splitlines()
    if not any(row.split()[4] == str(path) and " - tmpfs " in row for row in mounts):
        raise OSError("A sessão requer tmpfs")
    return path


def snapshot(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > LIMIT:
            raise ValueError("Arquivo inválido ou muito grande")
        data = stream.read(before.st_size + 1)
        after = path.lstat()
        if (not os.path.samestat(before, after) or before.st_ctime_ns != after.st_ctime_ns
                or len(data) != before.st_size):
            raise OSError("Gravação em andamento")
        return data


class Document:
    def __init__(self, vault, path, key, member):
        self.path, self.key, self.member = path, key, member
        self.directory = None
        self.mount = None
        self.filename = Path(member).name
        if not self.filename or self.filename in (".", "..") or member.endswith("/"):
            raise ValueError("Nome inválido")
        self.version = path.stat()
        with vault.archive(path, key) as z:
            self.data = z.read(member)
        self.saved = hashlib.sha256(self.data).digest()

    def start(self, edit=False):
        self.directory = Path(tempfile.mkdtemp(prefix=".valtsnap-", dir=runtime_dir()))
        self.file = self.directory / self.filename
        try:
            if edit:
                with self.file.open("xb") as out:
                    out.write(self.data)
                self.file.chmod(0o600)
            else:
                self.mount = mount_readonly(self.directory, self.filename, self.data)
            return self.file
        except Exception:
            self.cleanup()
            raise

    def save(self):
        if self.mount or not self.directory:
            return False
        data = snapshot(self.file)
        digest = hashlib.sha256(data).digest()
        if digest == self.saved:
            return False
        if not data:
            raise ValueError("O editor deixou o arquivo vazio")
        self.check_version()
        label = self.path.name.encode()
        old = unseal(self.key, self.path.read_bytes(), label)
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(old)) as src, zipfile.ZipFile(buf, "w") as dst:
            dst.comment = src.comment
            for item in src.infolist():
                dst.writestr(item.filename, data if item.filename == self.member else src.read(item))
        if buf.tell() > LIMIT:
            raise ValueError("A pasta excedeu o limite")
        blob = seal(self.key, buf.getvalue(), label)
        if unseal(self.key, blob, label) != buf.getvalue():
            raise OSError("Falha na verificação")
        self.check_version()
        commit(self.path, blob, replace=True)
        self.version = self.path.stat()
        self.saved = digest
        return True

    def check_version(self):
        current = self.path.lstat()
        if not os.path.samestat(current, self.version) or current.st_ctime_ns != self.version.st_ctime_ns:
            raise OSError("O cofre mudou durante a edição")

    def cleanup(self):
        if self.mount:
            self.mount()
            self.mount = None
        if self.directory:
            if os.path.ismount(self.directory):
                raise OSError("Volume ainda montado")
            shutil.rmtree(self.directory)
            self.directory = None
        self.data = self.key = None


def readonly_ops(filename, data):
    import pyfuse3 as fuse
    name = os.fsencode(filename)
    now = time.time_ns()

    class FileSystem(fuse.Operations):
        async def getattr(self, inode, ctx):
            if inode not in (1, 2):
                raise fuse.FUSEError(2)
            a = fuse.EntryAttributes()
            a.st_ino = inode
            a.st_uid, a.st_gid = os.getuid(), os.getgid()
            a.st_mode = (stat.S_IFDIR | 0o500) if inode == 1 else (stat.S_IFREG | 0o400)
            a.st_nlink = 2 if inode == 1 else 1
            a.st_size = 0 if inode == 1 else len(data)
            a.st_atime_ns = a.st_mtime_ns = a.st_ctime_ns = now
            return a

        async def lookup(self, parent_inode, child, ctx):
            if parent_inode != 1 or child != name:
                raise fuse.FUSEError(2)
            return await self.getattr(2, ctx)

        async def opendir(self, inode, ctx):
            return 1

        async def readdir(self, fh, start_id, token):
            if not start_id:
                fuse.readdir_reply(token, name, await self.getattr(2, None), 1)

        async def open(self, inode, flags, ctx):
            if inode != 2 or flags & (os.O_ACCMODE | os.O_TRUNC):
                raise fuse.FUSEError(13)
            return fuse.FileInfo(fh=2)

        async def read(self, fh, off, size):
            return data[off:off + size]

        async def release(self, fh):
            pass

    return FileSystem()


def mount_readonly(directory, filename, data):
    import pyfuse3 as fuse
    import trio
    ready = threading.Event()
    token = []

    async def serve():
        token.append(trio.lowlevel.current_trio_token())
        ready.set()
        await fuse.main()

    fuse.init(readonly_ops(filename, data), str(directory),
              {"ro", "nosuid", "nodev", "noexec", "default_permissions", "fsname=ValtSnap"})
    thread = threading.Thread(target=trio.run, args=(serve,), daemon=True)
    thread.start()

    def stop():
        if token and thread.is_alive():
            try:
                trio.from_thread.run_sync(fuse.terminate, trio_token=token[0])
            except trio.RunFinishedError:
                pass
        thread.join(timeout=4)
        if thread.is_alive():
            raise OSError("Não foi possível finalizar a sessão")
        fuse.close(unmount=True)

    if not ready.wait(4) or not thread.is_alive():
        stop()
        raise OSError("Falha ao iniciar FUSE")
    return stop
