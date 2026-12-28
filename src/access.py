"""Temporary access to one document or folder per unlocked session."""
import hashlib
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

import storage

vendor = Path(__file__).with_name("vendor")
if vendor.is_dir():
    sys.path.append(str(vendor))


def is_tmpfs(path):
    # Match the actual mount, including when another filesystem covers /tmp.
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fields = Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines()
        mount_id = next(line.split()[1] for line in fields if line.startswith("mnt_id:"))
        mounts = Path("/proc/self/mountinfo").read_text().splitlines()
        return any(line.split()[0] == mount_id and " - tmpfs " in line for line in mounts)
    finally:
        os.close(fd)


def compatible_tmp(path):
    info = path.lstat()
    return (stat.S_ISDIR(info.st_mode) and info.st_uid == 0
            and stat.S_IMODE(info.st_mode) == 0o1777 and is_tmpfs(path))


def runtime_dir():
    # Loupe's Ubuntu AppArmor profile allows images under /tmp. Both callers
    # create a random 0700 directory before writing any decrypted content.
    shared = Path("/tmp")
    try:
        if compatible_tmp(shared):
            return shared
    except OSError:
        pass
    path = Path(os.environ["XDG_RUNTIME_DIR"])
    info = path.lstat()
    if (not path.is_absolute() or path.resolve() != path or
            not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or
            info.st_mode & 0o077 or not is_tmpfs(path)):
        raise OSError("A sessão requer um diretório privado em tmpfs")
    return path


def require_space(folder, size):
    if shutil.disk_usage(folder).free < size + 16 * 1024**2:
        raise OSError("Espaço temporário insuficiente")


class VirtualFile:
    """Read just the authenticated blocks requested by the FUSE driver."""
    def __init__(self, doc):
        self.doc = doc

    def __len__(self):
        return self.doc.size

    def __getitem__(self, part):
        start, end, _ = part.indices(len(self))
        if start >= end:
            return b""
        d = self.doc
        with d.vault.archive(d.path, d.key) as z:
            if isinstance(z, storage.Archive):
                first = start // storage.BLOCK
                chunks = (z.chunk(d.member, i) for i in range(first, (end-1)//storage.BLOCK + 1))
                return b"".join(chunks)[start % storage.BLOCK: end - first * storage.BLOCK]
            return z.read(d.member)[part]


class PendingChanges(OSError):
    """A temporary item needs the user's attention before closing."""


def session_prefix(vault):
    tag = hashlib.sha256(os.fsencode(vault.root.resolve())).hexdigest()[:16]
    return f".valtsnap-{tag}-"


def private_session(folder, identity):
    info = folder.lstat()
    if (not os.path.samestat(info, identity) or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & 0o077
            or folder.resolve() != folder or os.path.ismount(folder)):
        raise PendingChanges("Diretório temporário alterado")


def interrupted(vault):
    """List private working directories for this vault. Never delete on scan."""
    roots = set()
    try:
        roots.add(runtime_dir())
    except (OSError, KeyError):
        pass
    if os.getenv("XDG_RUNTIME_DIR"):
        runtime = Path(os.environ["XDG_RUNTIME_DIR"])
        try:
            if runtime.is_absolute() and runtime.resolve() == runtime and is_tmpfs(runtime):
                roots.add(runtime)
        except OSError:
            pass
    for root in roots:
        for folder in root.glob(session_prefix(vault) + "*"):
            try:
                identity = folder.lstat()
                private_session(folder, identity)
            except OSError:
                continue
            yield folder, identity


def rescue(vault, key, folder, identity):
    """Take an independent snapshot before cleaning up a stranded session."""
    from vault import verify_tree
    private_session(folder, identity)
    if not folder.name.startswith(session_prefix(vault)):
        raise PendingChanges("Diretório desconhecido")
    if not any(folder.iterdir()):
        folder.rmdir()
        return None
    name = "Recuperado-" + os.urandom(5).hex()
    path = vault.store(folder, key, root_name=name)
    private_session(folder, identity)
    with vault.archive(path, key) as z:
        verify_tree(z, folder, remove=True, root_name=name)
    return name


class Document:
    def __init__(self, vault, path, key, member):
        self.recovering = False
        self.vault = vault
        if vault.move_pending(path):
            raise OSError("Transferência incompleta")
        self.path, self.key, self.member = path, key, member
        self.directory = None
        self.mount = None
        self.edit = False
        self.removed = False
        self.filename = Path(member).name
        if not self.filename or self.filename in (".", "..") or member.endswith("/"):
            raise ValueError("Nome inválido")
        self.version = path.stat()
        with vault.archive(path, key) as z:
            self.size = z.getinfo(member).file_size
            with z.open(member) as src:
                self.data = src.read(4096)

    def start(self, edit=False):
        self.directory = Path(tempfile.mkdtemp(prefix=session_prefix(self.vault), dir=runtime_dir()))
        self.identity = self.directory.lstat()
        self.edit = edit
        self.file = self.directory / self.filename
        try:
            storage.check_version(self.path, self.version)
            if edit:
                require_space(self.directory, self.size)
                h = hashlib.sha256()
                with self.vault.archive(self.path, self.key) as z:
                    with z.open(self.member) as src, self.file.open("xb") as out:
                        while data := src.read(storage.BLOCK):
                            out.write(data)
                            h.update(data)
                self.saved = h.digest()
                self.file.chmod(0o600)
            else:
                self.mount = mount_readonly(self.directory, self.filename, VirtualFile(self))
            return self.file
        except Exception:
            self.cleanup(discard=True)
            raise

    def save(self):
        if not self.edit or not self.directory or self.removed:
            return False
        self.check_directory()
        with storage.open_regular(self.file) as src:
            state = os.fstat(src.fileno())
            digest = storage.digest(src)
        storage.check_version(self.file, state)
        if digest == self.saved:
            return False
        if not state.st_size:
            raise ValueError("O editor deixou o arquivo vazio")
        storage.check_version(self.path, self.version)
        with self.vault.archive(self.path, self.key) as archive:
            archive.getinfo(self.member)

            def fill(writer):
                for item in archive.infolist():
                    if item.is_dir():
                        writer.add(item.filename)
                    elif item.filename == self.member:
                        with storage.open_regular(self.file) as src:
                            writer.add(self.member, src)
                        if writer.hashes[self.member] != digest:
                            raise OSError("Edição em andamento")
                    else:
                        with archive.open(item) as src:
                            writer.add(item.filename, src)

            storage.write_archive(self.path, self.key, archive.comment, fill, self.version,
                                  lambda _: storage.check_version(self.file, state))
        self.version = self.path.stat()
        self.saved = digest
        return True

    def check_directory(self):
        private_session(self.directory, self.identity)
        if any(item != self.file for item in self.directory.iterdir()):
            raise PendingChanges("Há outros arquivos na pasta temporária.")

    def cleanup(self, discard=False):
        if self.mount:
            self.mount()
            self.mount = None
        if self.directory:
            self.check_directory()
            if self.edit and not self.removed:
                try:
                    stream = storage.open_regular(self.file)
                except FileNotFoundError:
                    if not discard:
                        raise
                else:
                    with stream:
                        state = os.fstat(stream.fileno())
                        if not discard:
                            storage.check_version(self.path, self.version)
                            if storage.digest(stream) != self.saved:
                                raise PendingChanges("O arquivo mudou durante o encerramento.")
                        self.check_directory()
                        storage.check_version(self.file, state)
                        self.file.unlink()
                self.removed = True
            # Never recursively delete a directory shared with an editor.
            self.directory.rmdir()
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


class FolderSession:
    """Expose one folder through a private runtime directory until lock."""
    def __init__(self, vault, path, key):
        if vault.move_pending(path):
            raise OSError("Transferência incompleta")
        self.vault, self.path, self.key = vault, path, key
        self.version = path.lstat()
        with vault.archive(path, key) as z:
            self.comment = z.comment
            root = z.namelist()[0]
            if not root.endswith("/") or "/" in root[:-1] or root[:-1] in ("", ".", ".."):
                raise ValueError("Raiz inválida")
            if any(not name.startswith(root) for name in z.namelist()):
                raise ValueError("Conteúdo fora da pasta")
            size = sum(item.file_size for item in z.infolist())
        runtime = runtime_dir()
        require_space(runtime, size)
        self.directory = vault.export(path, key, runtime, prefix=session_prefix(vault))
        self.directory_identity = self.directory.lstat()
        self.folder = self.directory / root[:-1]
        self.identity = self.folder.lstat()
        self.saved = self.signature()
        self.closing = False
        self.recovering = False
        self.pending = None

    def signature(self):
        private_session(self.directory, self.directory_identity)
        if (not os.path.samestat(self.identity, self.folder.lstat())
                or list(self.directory.iterdir()) != [self.folder]):
            raise ValueError("A raiz da sessão foi alterada")

        def fail(exc):
            raise exc

        items = []
        for base, dirs, files, fd in os.fwalk(self.folder, onerror=fail):
            for name in dirs + files:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not (stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
                    raise ValueError("Link ou arquivo especial")
                items.append((base, name, info.st_ino, info.st_ctime_ns, info.st_size))
                if len(items) > storage.MAX_ITEMS:
                    raise ValueError("Limite excedido")
        return sorted(items)

    def save(self, wait=False):
        if self.closing:
            raise OSError("Limpeza interrompida. Cópia criptografada preservada.")
        from vault import verify_tree
        storage.check_version(self.path, self.version)
        current = self.signature()
        if current == self.saved:
            self.pending = None
            return True
        if wait and current != self.pending:
            self.pending = current
            return False

        def validate(archive):
            verify_tree(archive, self.folder)
            if current != self.signature():
                raise OSError("Pasta em alteração")

        self.vault.write_folder(self.folder, self.key, self.path, self.comment, self.version, validate)
        self.version = self.path.lstat()
        self.saved = current
        self.pending = None
        return True

    def cleanup(self):
        from vault import verify_tree
        if not self.closing and self.saved != self.signature():
            raise PendingChanges("Há alterações pendentes.")
        storage.check_version(self.path, self.version)
        private_session(self.directory, self.directory_identity)
        if os.path.lexists(self.folder):
            if (not os.path.samestat(self.identity, self.folder.lstat())
                    or list(self.directory.iterdir()) != [self.folder]):
                raise PendingChanges("A pasta temporária foi alterada.")
            with self.vault.archive(self.path, self.key) as z:
                retry = self.closing
                self.closing = True
                verify_tree(z, self.folder, remove=True, allow_missing=retry)
        elif not self.closing:
            raise FileNotFoundError()
        self.directory.rmdir()
        self.key = None
