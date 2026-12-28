"""Run under a disposable GNOME session. No real vault or external editor."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from main import Adw, App, Gio, GLib, Gtk, Vault
from access import Document, FolderSession


def walk(widget):
    yield widget
    child = widget.get_first_child()
    while child:
        yield from walk(child)
        child = child.get_next_sibling()


def button(label):
    return next(w for w in walk(app.box) if isinstance(w, Gtk.Button) and w.get_label() == label)


def choice(answer):
    prompt = next(w for w in Gtk.Window.list_toplevels()
                  if isinstance(w, Adw.MessageDialog) and w.get_visible())
    prompt.response(answer)


def exercise():
    app.key = key
    fake = Gio.AppInfo.create_from_commandline("/usr/bin/true", "Editor", Gio.AppInfoCreateFlags.NONE)
    for size in (0, 16 * 1024**2):
        target = archive
        if size:
            with (folder / "padding").open("wb") as stream:
                stream.truncate(size)
            target = app.vault.store(folder, key)
        doc = Document(app.vault, target, key, "docs/a")
        doc.start(True)
        app.active_document(target, doc, fake, True)
        moved = doc.directory / "renamed"
        doc.file.rename(moved)
        with patch.object(type(app), "large_session", side_effect=AssertionError):
            # Discard must never read the size of the missing original.
            assert not app.end_access(True, after=app.home)
        assert moved.read_bytes() == b"one"
        choice("cancel")
        yield
        moved.rename(root / f"saved-{size}")
        assert app.end_access(True, after=app.home)
        assert app.document is None

    doc = Document(app.vault, archive, key, "docs/a")
    doc.start(True)
    app.active_document(archive, doc, fake, True)
    extra = doc.directory / "copy"
    extra.write_bytes(b"two")
    app.lock()
    assert app.key and extra.exists()
    choice("save")
    yield
    assert not extra.exists() and app.document is None
    recovered, = set(app.vault.root.glob("*.valt")) - {archive, target}
    with app.vault.archive(recovered, key) as z:
        assert z.read(z.namelist()[0] + "copy") == b"two"

    session = FolderSession(app.vault, archive, key)
    app.document = session
    with patch("os.unlink", side_effect=PermissionError):
        app.lock()
        yield
    assert app.key and session.closing
    choice("cancel")
    yield
    app.lock()
    yield
    assert app.key is None and not session.directory.exists()
    with app.vault.archive(archive, key) as z:
        assert z.read("docs/a") == b"one"

    doc = Document(app.vault, archive, key, "docs/a")
    doc.start(True)
    doc.file.write_bytes(b"after crash")
    app.opened(key)
    yield
    button("Revisar sessão interrompida 1").emit("clicked")
    choice("save")
    yield
    assert not doc.directory.exists()
    source = root / "transfer"
    source.mkdir()
    (source / "one").write_text("one")
    with patch("vault.verify_tree", side_effect=PermissionError):
        try:
            app.vault.move_in(source, key)
        except PermissionError:
            pass
    marker, = app.vault.root.glob("*.moving")
    app.home()
    yield
    row = next(w for w in walk(app.box) if isinstance(w, Adw.ActionRow)
               and w.get_title() == "transfer")
    row.emit("activated")
    button("Verificar e remover originais").emit("clicked")
    yield
    assert not source.exists() and not marker.exists()
    print("Recovery UI passed")


def tick():
    if app.busy:
        return True
    try:
        next(steps)
    except StopIteration:
        app.passed = True
        app.quit()
        return False
    except Exception:
        app.quit()
        raise
    return True


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    runtime = root / "runtime"
    runtime.mkdir()
    app = App()
    app.set_application_id("io.github.valtsnap.RecoveryTest")
    app.guide_marker = root / "seen"
    app.guide_marker.touch()
    app.vault = Vault(root / "vault")
    app.vault.root.mkdir()
    key = os.urandom(32)
    folder = root / "docs"
    folder.mkdir()
    (folder / "a").write_bytes(b"one")
    archive = app.vault.store(folder, key)
    steps = exercise()
    app.passed = False
    with patch.dict(os.environ, HOME=tmp), patch("access.runtime_dir", return_value=runtime):
        GLib.timeout_add(250, tick)
        GLib.timeout_add(12000, app.quit)
        app.run(None)
    assert app.passed
