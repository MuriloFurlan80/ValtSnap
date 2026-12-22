import os
import threading
import sys
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk
from vault import Vault
from access import Document, FolderSession


class App(Adw.Application):
    def __init__(self):
        super().__init__(flags=Gio.ApplicationFlags.HANDLES_OPEN, application_id="io.github.valtsnap.ValtSnap")
        self.vault = Vault(Path(os.getenv("SNAP_REAL_HOME", Path.home())) / "ValtSnap-Cofre")
        self.key = None
        self.session = 0
        self.pending = None
        self.document = None
        self.timer = None
        self.busy = False

    def do_open(self, files, count, hint):
        self.activate()
        if self.document:
            return self.toast("Encerre o acesso ao arquivo aberto primeiro.")
        if count != 1 or not files[0].get_path() or self.busy or self.pending:
            return self.toast("Escolha uma pasta local por vez.")
        self.pending = Path(files[0].get_path())
        if self.key:
            self.confirm_move()
        else:
            self.toast("Desbloqueie o cofre para continuar.")

    def do_activate(self):
        if not self.get_active_window():
            self.win = Adw.ApplicationWindow(application=self, title="ValtSnap",
                                              default_width=500, default_height=570)
            self.win.connect("close-request", self.on_close)
            self.overlay = Adw.ToastOverlay()
            self.win.set_content(self.overlay)
            self.lock()
        self.win.present()

    def page(self, title, description, back=None, logo=False):
        view = Adw.ToolbarView()
        bar = Adw.HeaderBar()
        if back:
            btn = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Voltar")
            btn.connect("clicked", lambda *_: back())
            bar.pack_start(btn)
        if self.key:
            btn = Gtk.Button(icon_name="changes-prevent-symbolic", tooltip_text="Bloquear")
            btn.connect("clicked", lambda *_: self.lock())
            bar.pack_end(btn)
        view.add_top_bar(bar)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                      valign=Gtk.Align.CENTER if logo else Gtk.Align.START,
                      margin_start=20, margin_end=20, margin_top=24, margin_bottom=32)
        scroll.set_child(Adw.Clamp(maximum_size=480, child=box))
        view.set_content(scroll)
        if logo:
            icon = Gtk.Image.new_from_file(str(Path(__file__).with_name("valtsnap.svg")))
            icon.set_pixel_size(96)
            box.append(icon)
        box.append(Gtk.Label(label=title, wrap=True, css_classes=["title-1"]))
        box.append(Gtk.Label(label=description, wrap=True, justify=Gtk.Justification.CENTER,
                             css_classes=["dim-label"]))
        self.box = box
        self.overlay.set_child(view)

    def button(self, title, action, primary=False):
        btn = Gtk.Button(label=title, halign=Gtk.Align.CENTER,
                         css_classes=["pill", "suggested-action"] if primary else ["flat"])
        btn.connect("clicked", lambda *_: action())
        self.box.append(btn)
        return btn

    def toast(self, message):
        self.overlay.add_toast(Adw.Toast(title=message))

    def run_job(self, work, done, error):
        if self.busy:
            return
        self.busy = True
        box = self.box
        spinner = Gtk.Spinner(spinning=True)
        box.append(spinner)
        box.set_sensitive(False)
        session = self.session

        def finish(ok, result):
            self.busy = False
            if session != self.session:
                return
            box.remove(spinner)
            box.set_sensitive(True)
            if ok:
                done(result)
            else:
                if callable(error):
                    error(result)
                else:
                    self.toast(error)

        def worker():
            try:
                value = work()
            except Exception as exc:
                GLib.idle_add(finish, False, exc)
            else:
                GLib.idle_add(finish, True, value)
        threading.Thread(target=worker, daemon=True).start()

    def lock(self):
        if self.busy and self.key:
            return self.toast("Aguarde a conclusão da operação.")
        if not self.end_access(after=self.lock):
            return
        self.session += 1
        self.key = None
        if not self.vault.header.exists():
            self.registration()
            return
        self.page("Cofre bloqueado", "Digite sua senha para ver as pastas.", logo=True)
        group = Adw.PreferencesGroup()
        password = Adw.PasswordEntryRow(title="Senha")
        group.add(password)
        self.box.append(group)

        def submit():
            value = password.get_text()
            password.set_text("")
            self.run_job(lambda: self.vault.unlock(value), self.opened,
                         "Senha incorreta ou cofre ilegível.")
        password.connect("entry-activated", lambda *_: submit())
        self.button("Desbloquear", submit, True)
        self.button("Esqueci a senha", lambda: self.registration(True))

    def registration(self, reset=False):
        self.page("Redefinir senha" if reset else "Crie seu cofre",
                  "Use pelo menos 12 caracteres. Prefira uma frase longa e única.",
                  self.lock if reset else None, True)
        group = Adw.PreferencesGroup()
        code = Adw.PasswordEntryRow(title="Chave de recuperação")
        if reset:
            group.add(code)
        password = Adw.PasswordEntryRow(title="Nova senha" if reset else "Senha")
        confirm = Adw.PasswordEntryRow(title="Confirme a senha")
        group.add(password)
        group.add(confirm)
        self.box.append(group)

        def submit():
            value = password.get_text()
            if len(value) < 12 or value != confirm.get_text():
                return self.toast("Confira o tamanho e a confirmação da senha.")
            try:
                secret = bytes.fromhex(code.get_text().replace("-", "")) if reset else os.urandom(32)
            except ValueError:
                return self.toast("Confira a chave.")
            for row in (password, confirm, code):
                row.set_text("")
            self.run_job(lambda: self.vault.setup(value, secret, reset),
                         lambda _: self.lock() if reset else self.recovery(secret),
                         "Chave inválida ou falha ao salvar o cofre.")
        self.button("Redefinir senha" if reset else "Criar cofre", submit, True)

    def recovery(self, secret):
        self.page("Guarde esta chave", "Anote e guarde em local seguro, fora do computador. "
                  "Quem tiver a chave poderá redefinir sua senha. Ela só aparece agora.")
        self.box.append(Gtk.Label(label=secret.hex("-", 4).replace("-", " "), selectable=True,
                                  wrap=True, css_classes=["monospace"]))
        self.button("Já guardei a chave", self.lock, True)

    def opened(self, key):
        self.key = key
        if self.pending:
            self.confirm_move()
        else:
            self.home()

    def confirm_move(self):
        folder, self.pending = self.pending, None
        self.page("Enviar para o ValtSnap", str(folder), self.home)
        self.box.append(Gtk.Label(
            label="Após verificar a cópia criptografada, o app removerá a pasta original "
                  "sem usar a lixeira. Feche os arquivos antes de continuar. Permissões "
                  "e datas não serão preservadas. Use apenas dados de teste com backup.",
            wrap=True))
        key = self.key

        def move():
            def failed(exc):
                self.home()
                self.toast("Operação incompleta. Confira o cofre e a origem antes de tentar novamente.")
            self.run_job(lambda: self.vault.move_in(folder, key), lambda _: self.home(), failed)
        self.button("Mover para o cofre", move).set_css_classes(["destructive-action", "pill"])
        self.button("Cancelar", self.home, True)

    def release(self, path, parent=None):
        key = self.key
        self.page("Soltar pasta para o sistema padrão",
                  "A pasta voltará a ficar acessível sem senha. A cópia no cofre será "
                  "removida após a verificação. Se o destino estiver ocupado, escolha outro.",
                  self.home)

        def failed(exc):
            if isinstance(exc, (FileExistsError, FileNotFoundError)):
                self.toast("Destino indisponível. Escolha outra pasta.")
                self.choose(path)
            else:
                self.toast("Confira o destino e o cofre. A operação não foi concluída.")

        def done(dest):
            self.home()
            self.toast("Pasta restaurada em " + str(dest.parent))

        self.button("Soltar pasta", lambda: self.run_job(
            lambda: self.vault.release(path, key, parent), done, failed), True)
        self.button("Escolher outro destino…", lambda: self.choose(path))
        self.button("Cancelar", self.home)

    def add_menu(self, row, path):
        menu = Gtk.MenuButton(icon_name="view-more-symbolic", valign=Gtk.Align.CENTER,
                              tooltip_text="Opções da pasta")
        pop = Gtk.Popover()
        btn = Gtk.Button(label="Soltar pasta para o sistema padrão", css_classes=["flat"])

        def release(*_):
            pop.popdown()
            self.release(path)
        btn.connect("clicked", release)
        pop.set_child(btn)
        menu.set_popover(pop)
        row.add_suffix(menu)
        gesture = Gtk.GestureClick(button=3)
        gesture.connect("pressed", lambda *_: menu.popup())
        row.add_controller(gesture)

    def home(self):
        self.page("Minhas pastas", "Até 10.000 itens por pasta. O acesso temporário depende do espaço em memória. "
                  "Versão experimental para dados de teste.")
        self.button("Enviar para o ValtSnap", lambda: self.choose(None), True)
        key = self.key

        def scan():
            rows = []
            for path in sorted(self.vault.root.glob("*.valt")):
                try:
                    with self.vault.archive(path, key) as z:
                        rows.append((path, z.namelist()[0], len(z.filelist)-1))
                except Exception:
                    rows.append((path, None, 0))
            return rows

        def populate(rows):
            group = Adw.PreferencesGroup(title="Pastas protegidas")
            self.box.append(group)
            for path, name, count in rows:
                row = Adw.ActionRow(title=name or "Cópia ilegível", use_markup=False,
                                    subtitle=f"Itens: {count}" if name else path.name,
                                    activatable=bool(name))
                row.add_prefix(Gtk.Image(icon_name="folder-symbolic"))
                if name:
                    self.add_menu(row, path)
                    row.connect("activated", lambda _, p=path: self.browse(p))
                group.add(row)
            if not rows:
                self.box.append(Gtk.Label(label="Nenhuma pasta ainda.", css_classes=["dim-label"]))
        self.run_job(scan, populate, "Não foi possível listar as pastas.")

    def browse(self, path):
        key = self.key
        def read():
            with self.vault.archive(path, key) as z:
                return z.namelist()

        def show(names):
            self.page(names[0].rstrip("/"), "Abra a pasta no Arquivos para adicionar, retirar ou "
                      "organizar itens. Durante o acesso, uma cópia temporária sem criptografia "
                      "fica disponível à sua conta.", self.home)
            self.button("Abrir no Nautilus", lambda: self.open_folder(path), True)
            self.button("Soltar pasta para o sistema padrão", lambda: self.release(path))
            group = Adw.PreferencesGroup(title="Conteúdo")
            self.box.append(group)
            if len(names) == 1:
                self.box.append(Gtk.Label(label="Pasta vazia. Use o Nautilus para adicionar arquivos.",
                                          wrap=True, css_classes=["dim-label"]))
            for name in names[1:]:
                row = Adw.ActionRow(title=name[len(names[0]):], use_markup=False,
                                    activatable=not name.endswith("/"))
                if not name.endswith("/"):
                    row.connect("activated", lambda _, n=name: self.open_document(path, n))
                    if Path(name).suffix.lower() in (".txt", ".md", ".csv", ".log", ".json", ".sh", ".py", ".js", ".bash", ".zsh"):
                        preview = Gtk.Button(icon_name="view-reveal-symbolic", valign=Gtk.Align.CENTER,
                                             tooltip_text="Ler no ValtSnap")
                        preview.connect("clicked", lambda _, n=name: self.preview(path, n))
                        row.add_suffix(preview)
                row.add_prefix(Gtk.Image(icon_name="folder-symbolic" if name.endswith("/")
                                         else "text-x-generic-symbolic"))
                group.add(row)
        self.run_job(read, show, "Cópia danificada ou indisponível.")

    def open_folder(self, path):
        if self.document or self.busy or not self.key:
            return
        key = self.key

        def show(folder):
            self.document = folder
            self.page(folder.folder.name, "Use o Arquivos para copiar, mover ou excluir itens. "
                      "Aguarde as transferências e feche os documentos antes de encerrar. "
                      "Até 10.000 itens. Confira o espaço disponível.", None)
            status = Gtk.Label(label="Sincronizado com o cofre", wrap=True)
            self.box.append(status)

            def launch():
                try:
                    app = Gio.DesktopAppInfo.new("org.gnome.Nautilus.desktop")
                    location = Gio.File.new_for_path(str(folder.folder))
                    if not app or not app.launch([location], None):
                        raise OSError()
                except Exception:
                    self.toast("Não foi possível iniciar o Nautilus.")

            def poll():
                if self.document is not folder:
                    return False
                if self.busy:
                    return True

                def updated(saved):
                    status.set_label("Sincronizado com o cofre" if saved
                                     else "Aguardando o fim das alterações…")

                def failed(_):
                    status.set_label("Pasta sem sincronizar. Confira espaço, links, permissões "
                                     "e arquivos em uso. Preserve uma cópia antes de sair.")

                try:
                    if folder.pending is not None and self.large_session(folder):
                        status.set_label("Salvando e verificando a pasta…")
                        self.run_job(lambda: folder.save(wait=True), updated, failed)
                    else:
                        updated(folder.save(wait=True))
                except Exception as exc:
                    failed(exc)
                return True

            def finish():
                if self.end_access(after=lambda: self.browse(path)):
                    self.browse(path)

            self.button("Mostrar no Nautilus", launch)
            self.button("Salvar e encerrar acesso", finish, True)
            self.timer = GLib.timeout_add_seconds(2, poll)
            launch()

        self.run_job(lambda: FolderSession(self.vault, path, key), show,
                     "Não foi possível abrir a pasta temporária. Confira o espaço da sessão.")

    def on_close(self, *_):
        if self.busy:
            self.toast("Aguarde a operação terminar antes de fechar.")
            return True
        return not self.end_access(after=self.win.close)

    def end_access(self, discard=False, after=None):
        doc = self.document
        if not doc:
            return True
        if self.busy:
            self.toast("Aguarde a sincronização terminar.")
            return False

        def close():
            if not discard:
                doc.save()
            doc.cleanup()

        def clear():
            if self.timer:
                GLib.source_remove(self.timer)
                self.timer = None
            self.document = None

        def done(_):
            clear()
            after()

        error = "Falha ao salvar ou encerrar. O cofre continua aberto."
        try:
            if after and self.large_session(doc):
                self.run_job(close, done, error)
                return False
            close()
            clear()
            return True
        except Exception:
            self.toast(error)
            return False

    def large_session(self, doc):
        threshold = 16 * 1024**2
        if doc.version.st_size >= threshold:
            return True
        if isinstance(doc, FolderSession):
            return sum(row[-1] for row in doc.signature()) >= threshold
        return bool(doc.directory and not doc.mount and doc.file.lstat().st_size >= threshold)

    def handler(self, doc):
        mime, _ = Gio.content_type_guess(doc.filename, doc.data[:4096])
        if (mime in ("application/x-desktop", "application/x-executable",
                     "application/x-sharedlib", "application/x-shellscript")
                or doc.filename.lower().endswith((".desktop", ".appimage", ".exe", ".sh"))):
            raise ValueError()
        if doc.filename.lower().endswith(".rar") or mime in ("application/vnd.rar", "application/x-rar"):
            app = Gio.DesktopAppInfo.new("org.gnome.FileRoller.desktop")
            if app:
                return app
        app = Gio.AppInfo.get_default_for_type(mime, False)
        if not app:
            raise ValueError()
        return app

    def open_document(self, path, name):
        if Path(name).suffix.lower() in (".sh", ".bash", ".zsh", ".py", ".js"):
            return self.preview(path, name)
        key = self.key

        def prepare():
            doc = Document(self.vault, path, key, name)
            return self.handler(doc).get_display_name()

        def offer(app_name):
            self.page(Path(name).name, "Abrir com " + app_name + ". O aplicativo externo pode "
                      "manter cópias e históricos. Feche o arquivo nele antes de bloquear.",
                      lambda: self.browse(path))
            self.button("Abrir para leitura com FUSE", lambda: self.launch_document(path, name, False), True)
            self.box.append(Gtk.Label(label="Ao editar, uma cópia temporária fica acessível à "
                "sua conta na memória da sessão. Salve no mesmo arquivo. As mudanças serão "
                "criptografadas automaticamente. Use apenas dados de teste.", wrap=True))
            self.button("Abrir e editar em memória", lambda: self.launch_document(path, name, True))
            self.button("Cancelar", lambda: self.browse(path))

        self.run_job(prepare, offer, "Formato bloqueado ou sem aplicativo padrão.")

    def launch_document(self, path, name, edit):
        if self.document or not self.key:
            return
        try:
            doc = Document(self.vault, path, self.key, name)
            app = self.handler(doc)
        except Exception:
            return self.toast("Não foi possível ler o arquivo ou localizar o aplicativo.")

        def launch(target):
            try:
                if not app.launch([Gio.File.new_for_path(str(target))], None):
                    raise OSError()
            except Exception:
                doc.cleanup()
                return self.toast("O aplicativo não abriu o arquivo.")
            self.active_document(path, doc, app, edit)

        if edit and doc.size >= 16 * 1024**2:
            self.run_job(lambda: doc.start(True), launch,
                         "Falha ao abrir. Confira o espaço temporário disponível.")
            return
        try:
            target = doc.start(edit)
        except Exception:
            self.toast("Falha ao abrir em memória." if edit else
                       "Leitura FUSE indisponível. Você pode escolher a edição em memória.")
            return
        launch(target)

    def active_document(self, path, doc, app, edit):
        self.document = doc
        self.page(doc.filename, "Acesso temporário • " + app.get_display_name() +
                  "\nFeche o arquivo no outro aplicativo antes de encerrar o acesso.")
        status = Gtk.Label(label="Aguardando alterações" if edit else "Somente leitura", wrap=True)
        self.box.append(status)

        def finish(discard=False):
            if self.end_access(discard, after=lambda: self.browse(path)):
                self.browse(path)

        self.button("Encerrar acesso", finish, True)
        if edit:
            def poll():
                if self.document is not doc:
                    return False
                if self.busy:
                    return True
                try:
                    current = doc.file.lstat()
                    signature = (current.st_ino, current.st_ctime_ns, current.st_size)
                    if signature != poll.previous:
                        poll.previous = signature
                        status.set_label("Verificando alterações…")
                    elif signature != poll.synced:
                        def saved(_):
                            poll.synced = signature
                            status.set_label("Sincronizado com o cofre")
                        if self.large_session(doc):
                            status.set_label("Verificando e salvando o arquivo…")
                            self.run_job(doc.save, saved, lambda _: status.set_label(
                                "Falha ao sincronizar. Preserve uma cópia antes de sair."))
                        else:
                            saved(doc.save())
                except Exception:
                    status.set_label("Falha ao sincronizar. Salve uma cópia antes de descartar.")
                return True
            poll.previous = poll.synced = None
            self.timer = GLib.timeout_add_seconds(2, poll)

            def discard():
                prompt = Adw.MessageDialog(transient_for=self.win, heading="Descartar alterações pendentes?",
                    body="A versão já sincronizada fica no cofre. Alterações pendentes serão perdidas.")
                prompt.add_response("cancel", "Cancelar")
                prompt.add_response("discard", "Descartar")
                prompt.set_close_response("cancel")
                prompt.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
                prompt.connect("response", lambda _, answer: finish(True) if answer == "discard" else None)
                prompt.present()
            self.button("Descartar alterações pendentes…", discard)

    def preview(self, path, name):
        key = self.key
        def read():
            with self.vault.archive(path, key) as z:
                if z.getinfo(name).file_size > 262144:
                    raise ValueError()
                text = z.read(name).decode()
                if "\0" in text:
                    raise ValueError()
                return text

        def show(text):
            self.page(Path(name).name, "Somente leitura", lambda: self.browse(path))
            view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
            view.get_buffer().set_text(text)
            self.box.append(view)
        self.run_job(read, show, "Prévia indisponível para este arquivo.")

    def choose(self, path):
        session = self.session
        dialog = Gtk.FileChooserNative.new("Escolha o destino" if path else "Escolha a pasta",
                                            self.win, Gtk.FileChooserAction.SELECT_FOLDER,
                                            "Selecionar", "Cancelar")
        self.dialog = dialog
        dialog.set_modal(True)
        def response(d, result):
            if result != Gtk.ResponseType.ACCEPT or self.session != session:
                return
            location = d.get_file().get_path()
            if not location:
                return self.toast("Selecione uma pasta local.")
            if path:
                self.release(path, Path(location))
            else:
                self.pending = Path(location)
                self.confirm_move()
        dialog.connect("response", response)
        dialog.show()


if __name__ == "__main__":
    os.umask(0o077)
    App().run(sys.argv)
