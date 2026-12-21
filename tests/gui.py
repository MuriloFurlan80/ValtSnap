import tempfile
from pathlib import Path
from main import App, GLib, Gio, Vault
import os

with tempfile.TemporaryDirectory() as tmp:
    app = App()
    app.set_application_id("io.github.valtsnap.Test")
    app.vault = Vault(Path(tmp)/"cofre")
    app.registered_test = False
    def check():
        app.recovery(os.urandom(32))
        app.registration(True)
        app.vault.setup("teste longo 123", os.urandom(32))
        app.lock()
        key = app.vault.unlock("teste longo 123")
        folder = Path(tmp)/"docs"
        folder.mkdir()
        (folder/"teste.txt").write_text("exemplo")
        p = app.vault.store(folder, key)
        app.opened(key)
        GLib.timeout_add(400, lambda: app.browse(p))
        GLib.timeout_add(800, lambda: app.preview(p, "docs/teste.txt"))
        def finish():
            assert app.box.get_last_child().get_buffer().get_char_count() == 7
            app.lock()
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
