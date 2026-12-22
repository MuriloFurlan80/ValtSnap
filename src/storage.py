"""V2 container: individually encrypted files followed by an authenticated index."""
import fcntl
import hashlib
import io
import json
import os
import stat
import tempfile
from pathlib import Path
from zipfile import ZipInfo

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"ValtSnap2\0"
BLOCK = 1024 * 1024
MAX_INDEX = 64 * BLOCK
MAX_ITEMS = 10000


def check_version(path, version):
    current = path.lstat()
    if not os.path.samestat(current, version) or current.st_ctime_ns != version.st_ctime_ns:
        raise OSError("O cofre mudou durante a edição")


def open_regular(path, fd=None):
    raw = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    info = os.fstat(raw)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(raw)
        raise ValueError("Arquivo especial ou com múltiplos links")
    return os.fdopen(raw, "rb")


def digest(stream):
    h = hashlib.sha256()
    while data := stream.read(BLOCK):
        h.update(data)
    return h.digest()


class Reader(io.RawIOBase):
    def __init__(self, archive, name):
        self.archive, self.name = archive, name
        self.at = 0
        self.size = archive.getinfo(name).file_size

    def readable(self):
        return True

    def readinto(self, buf):
        if self.at >= self.size:
            return 0
        data = self.archive.chunk(self.name, self.at // BLOCK)
        start = self.at % BLOCK
        length = min(len(buf), len(data) - start)
        buf[:length] = data[start:start+length]
        self.at += length
        return length


class Archive:
    def __init__(self, stream, key, label):
        self.stream = stream
        end = stream.seek(0, 2)
        if end < len(MAGIC) + 36:
            raise InvalidTag()
        stream.seek(-8, 2)
        length = int.from_bytes(stream.read(8), "big")
        if not 28 <= length <= min(MAX_INDEX, end - 8 - len(MAGIC)):
            raise InvalidTag()
        start = end - length - 8
        stream.seek(start)
        nonce = stream.read(12)
        raw = AESGCM(key).decrypt(nonce, stream.read(length - 12), MAGIC + label)
        comment, entries = json.loads(raw)
        self.comment = bytes.fromhex(comment)
        self.label = label
        self.entries = {}
        self.filelist = []
        offset = len(MAGIC)
        for name, size, secret in entries:
            if (name in self.entries or size < 0 or (name.endswith("/") and size)
                    or any(p in ("", ".", "..") for p in name.rstrip("/").split("/"))):
                raise ValueError("Índice inválido")
            info = ZipInfo(name)
            info.file_size = size
            self.filelist.append(info)
            self.entries[name] = (info, offset, bytes.fromhex(secret))
            offset += size + ((size + BLOCK - 1) // BLOCK) * 16
        if offset != start or not self.entries:
            raise InvalidTag()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.stream.close()

    def namelist(self):
        return list(self.entries)

    def infolist(self):
        return self.filelist

    def getinfo(self, name):
        return self.entries[name][0]

    def chunk(self, name, index):
        info, base, key = self.entries[name]
        length = min(BLOCK, info.file_size - index * BLOCK)
        if index < 0 or length <= 0:
            raise ValueError("Bloco inválido")
        data = os.pread(self.stream.fileno(), length + 16, base + index * (BLOCK + 16))
        return AESGCM(key).decrypt(index.to_bytes(12, "big"), data,
                                   MAGIC + self.label + os.fsencode(name))

    def open(self, item):
        name = item if isinstance(item, str) else item.filename
        return io.BufferedReader(Reader(self, name), buffer_size=BLOCK)

    def read(self, item):
        with self.open(item) as src:
            return src.read()


class Writer:
    def __init__(self, stream, key, label):
        self.stream = stream
        self.key, self.label = key, label
        self.entries = []
        self.hashes = {}
        stream.write(MAGIC)

    def add(self, name, src=None):
        if len(self.entries) >= MAX_ITEMS + 1:
            raise ValueError("Muitos itens")
        if src is None:
            self.entries.append((name, 0, ""))
            return
        key = AESGCM.generate_key(bit_length=256)
        cipher = AESGCM(key)
        aad = MAGIC + self.label + os.fsencode(name)
        size = 0
        h = hashlib.sha256()
        while data := src.read(BLOCK):
            if size % BLOCK:
                raise OSError("Leitura parcial")
            nonce = (size // BLOCK).to_bytes(12, "big")
            self.stream.write(cipher.encrypt(nonce, data, aad))
            h.update(data)
            size += len(data)
        self.entries.append((name, size, key.hex()))
        self.hashes[name] = h.digest()

    def finish(self, comment):
        raw = json.dumps([comment.hex(), self.entries], separators=(",", ":")).encode()
        if len(raw) + 28 > MAX_INDEX:
            raise ValueError("Índice muito grande")
        nonce = os.urandom(12)
        index = nonce + AESGCM(self.key).encrypt(nonce, raw, MAGIC + self.label)
        self.stream.write(index)
        self.stream.write(len(index).to_bytes(8, "big"))
        self.stream.flush()
        os.fsync(self.stream.fileno())
        self.stream.seek(0)
        if self.stream.read(len(MAGIC)) != MAGIC:
            raise InvalidTag()
        archive = Archive(self.stream, self.key, self.label)
        for name, expected in self.hashes.items():
            with archive.open(name) as src:
                if digest(src) != expected:
                    raise OSError("Dados não conferem")
        return archive


def write_archive(path, key, comment, fill, version=None, validate=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            writer = Writer(f, key, path.name.encode())
            fill(writer)
            archive = writer.finish(comment)
            if validate:
                validate(archive)
            fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                if version is None:
                    os.link(tmp, path)
                    tmp.unlink()
                else:
                    check_version(path, version)
                    tmp.replace(path)
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)
