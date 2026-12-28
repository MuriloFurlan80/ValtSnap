from main import App, GLib, Gio, Vault
from pathlib import Path
from tempfile import TemporaryDirectory
import os
with TemporaryDirectory(dir=os.environ["XDG_RUNTIME_DIR"]) as tmp:
    app=App()
    app.set_application_id("io.github.valtsnap.FolderTest")
    app.guide_marker = Path(tmp) / "config" / "guide-v1"
    app.guide_marker.parent.mkdir()
    app.guide_marker.touch()
    app.vault=Vault(Path(tmp)/"vault")
    app.vault.root.mkdir()
    app.ok=False
    def begin():
        assert app.guide is None
        folder=Path(tmp)/"ValtSnap-teste"
        folder.mkdir()
        app.key=os.urandom(32)
        app.p=app.vault.store(folder,app.key)
        app.open_folder(app.p)
    def check():
        session=app.document
        assert session and session.folder.is_dir()
        bus=Gio.bus_get_sync(Gio.BusType.SESSION,None)
        reply=bus.call_sync("org.freedesktop.FileManager1","/org/freedesktop/FileManager1",
            "org.freedesktop.DBus.Properties","Get",GLib.Variant("(ss)",("org.freedesktop.FileManager1","OpenLocations")),
            None,Gio.DBusCallFlags.NONE,3000,None)
        assert session.folder.as_uri() in reply.unpack()[0]
        print("Nautilus abriu a pasta de teste")
        (session.folder/"adicionado.txt").write_text("conteúdo de teste")
    def finish():
        s=app.document
        with app.vault.archive(app.p, app.key) as z:
            assert z.read("ValtSnap-teste/adicionado.txt").decode()=="conteúdo de teste"
        Gio.File.new_for_path(str(s.folder/"adicionado.txt")).move(Gio.File.new_for_path(str(Path(tmp)/"retirado.txt")), Gio.FileCopyFlags.NONE, None, None, None)
        assert (Path(tmp)/"retirado.txt").read_text()=="conteúdo de teste"
        k=app.key
        def locked():
            if app.busy:
                return True
            assert app.key is None and not s.directory.exists()
            with app.vault.archive(app.p,k) as z:
                assert len(z.namelist())==1
            app.ok=True
            app.quit()
            return False
        def wait_for_lock():
            if app.busy:
                return True
            app.lock()
            GLib.timeout_add(100, locked)
            return False
        GLib.timeout_add(100, wait_for_lock)
    GLib.timeout_add(400, begin)
    GLib.timeout_add(2600, check)
    GLib.timeout_add(8500, finish)
    GLib.timeout_add(10500, app.quit)
    app.run(None)
    assert app.ok
