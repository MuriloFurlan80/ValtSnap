import tempfile
from pathlib import Path
from main import App, GLib, Gio, Vault
import os

with tempfile.TemporaryDirectory() as tmp:
    app = App()
    app.set_application_id("io.github.valtsnap.Test")
    app.guide_marker = Path(tmp) / "config" / "guide-v1"
    app.vault = Vault(Path(tmp)/"cofre")
    app.registered_test = False
    def check():
        assert app.guide is not None
        guide = app.guide
        assert not guide.prev.get_sensitive()
        for i in range(1, 4):
            guide.next.emit("clicked")
            assert guide.stack.get_visible_child_name() == str(i)
        guide.prev.emit("clicked")
        assert guide.index == 2
        guide.next.emit("clicked")
        assert guide.next.get_label() == "Concluir"
        guide.next.emit("clicked")
        assert app.guide is None and app.guide_marker.exists()
        from gi.repository import Adw
        def rows(widget):
            if isinstance(widget, Adw.PasswordEntryRow):
                yield widget
            child = widget.get_first_child()
            while child:
                yield from rows(child)
                child = child.get_next_sibling()
        password, confirm = rows(app.box)
        password.set_text("teste provisório")
        assert "F1" in app.get_accels_for_action("app.guide")
        app.activate_action("guide", None)
        assert app.guide.index == 0
        app.guide.close()
        assert password.get_text() == "teste provisório"
        messages = []
        toast = app.toast
        app.toast = messages.append
        submit = app.box.get_last_child()
        password.set_text("curta")
        submit.emit("clicked")
        assert "12 caracteres" in messages[-1]
        password.set_text("teste provisório")
        confirm.set_text("diferente")
        submit.emit("clicked")
        assert "não coincidem" in messages[-1]
        app.toast = toast
        assert not app.vault.header.exists()
        app.recovery(os.urandom(32))
        app.registration(True)
        app.vault.setup("teste longo 123", os.urandom(32))
        app.lock()
        key = app.vault.unlock("teste longo 123")
        folder = Path(tmp)/"docs"
        folder.mkdir()
        (folder/"teste.txt").write_text("exemplo")
        (folder/"teste.sh").write_text("# teste")
        p = app.vault.store(folder, key)
        app.opened(key)
        GLib.timeout_add(400, lambda: app.browse(p))
        GLib.timeout_add(800, lambda: app.open_document(p, "docs/teste.sh"))
        def finish():
            assert app.box.get_last_child().get_buffer().get_char_count() == 7
            from unittest.mock import patch
            from access import Document
            assert app.handler(Document(app.vault, p, key, "docs/teste.txt"))
            fake = Gio.AppInfo.create_from_commandline("/usr/bin/true %f", "Teste", Gio.AppInfoCreateFlags.NONE)
            with patch.object(app, "handler", return_value=fake):
                app.launch_document(p, "docs/teste.txt", True)
            target = app.document.file
            assert target.read_text() == "exemplo"
            target.write_text("edição")
            app.lock()
            assert not target.exists() and app.key is None
            with app.vault.archive(p, key) as z:
                assert z.read("docs/teste.txt").decode() == "edição"
            app.do_open([Gio.File.new_for_path(str(folder))], 1, "")
            assert app.pending == folder
            app.opened(key)
            assert app.pending is None
            app.release(p)
            app.registered_test = True
            app.quit()
        GLib.timeout_add(1300, finish)
    GLib.timeout_add(200, check)
    GLib.timeout_add(5000, app.quit)
    app.run(None)
    assert app.registered_test
