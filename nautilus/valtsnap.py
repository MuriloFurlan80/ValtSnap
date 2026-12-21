"""Optional Nautilus 4 extension for the local Python build."""
import subprocess
from pathlib import Path
from gi.repository import GObject, Nautilus


class ValtSnapMenu(GObject.GObject, Nautilus.MenuProvider):
    def get_file_items(self, files):
        if len(files) != 1 or not files[0].is_directory():
            return []
        location = files[0].get_location().get_path()
        if not location:
            return []
        app = Path.home() / ".local/share/valtsnap/main.py"
        item = Nautilus.MenuItem(name="ValtSnap::send", label="Enviar para o ValtSnap")
        item.connect("activate", lambda *_: subprocess.Popen(
            ["/usr/bin/python3", "-B", str(app), "--", location]))
        menu = Nautilus.Menu()
        menu.append_item(item)
        launch = Nautilus.MenuItem(name="ValtSnap::open", label="Abrir cofre")
        launch.connect("activate", lambda *_: subprocess.Popen(
            ["/usr/bin/python3", "-B", str(app)]))
        menu.append_item(launch)
        root = Nautilus.MenuItem(name="ValtSnap::menu", label="ValtSnap")
        root.set_submenu(menu)
        return [root]
