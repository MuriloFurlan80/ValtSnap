import os
import threading
import sys
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk, Pango
from guide import Guide, SNAP_BUILD
from vault import Vault
from cryptography.exceptions import InvalidTag
import errno
from access import Document, FolderSession, PendingChanges, interrupted, rescue


class App(Adw.Application):
    def __init__(self):
        flags = Gio.ApplicationFlags.HANDLES_OPEN
        if SNAP_BUILD:
            flags |= Gio.ApplicationFlags.NON_UNIQUE
        super().__init__(flags=flags, application_id="io.github.valtsnap.ValtSnap")
        self.vault = Vault(Path(os.getenv("SNAP_REAL_HOME", Path.home())) /
                           ("ValtSnap-Cofre-Teste" if SNAP_BUILD else "ValtSnap-Cofre"))
        self.key = None
        self.guide_marker = Path(GLib.get_user_config_dir()) / "valtsnap" / "guide-v1"
        self.guide = None
        self.session = 0
        self.pending = None
        self.document = None
        self.timer = None
        self.busy = False
        self.reviewing = False

    def do_startup(self):
        Adw.Application.do_startup(self)
        action = Gio.SimpleAction.new("guide", None)
        action.connect("activate", lambda *_: self.show_guide())
        self.add_action(action)
        self.set_accels_for_action("app.guide", ["F1"])

    def show_guide(self, first=False):
        if self.guide is None:
            self.guide = Guide(self.win, self.guide_marker, first)
            self.guide.connect("close-request", self.guide_closed)
        self.guide.present()

    def guide_closed(self, *_):
        self.guide = None
        return False

    def do_open(self, files, count, hint):
        self.activate()
        if self.document:
            return self.toast("Encerre o acesso atual antes de abrir outra pasta.")
        if count != 1 or not files[0].get_path() or self.busy or self.pending:
            return self.toast("Escolha uma pasta local por vez.")
        self.pending = Path(files[0].get_path())
        if self.key:
            self.confirm_move()
        else:
            self.toast("Desbloqueie o cofre para continuar.")

    def do_activate(self):
        starting = not self.get_active_window()
        if starting:
            self.win = Adw.ApplicationWindow(application=self, title="ValtSnap",
                                              default_width=500, default_height=570)
            self.win.connect("close-request", self.on_close)
            self.overlay = Adw.ToastOverlay()
            self.win.set_content(self.overlay)
            self.lock()
        self.win.present()
        if starting and not self.guide_marker.exists():
            self.show_guide(first=True)
        elif self.guide:
            self.guide.present()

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
        help_button = Gtk.Button(icon_name="help-browser-symbolic", tooltip_text="Guia rápido (F1)",
                                 action_name="app.guide")
        bar.pack_end(help_button)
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
        box.append(Gtk.Label(label=title, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                             justify=Gtk.Justification.CENTER, css_classes=["title-1"]))
        box.append(Gtk.Label(label=description, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                             justify=Gtk.Justification.CENTER,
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
        self.overlay.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=5))

    def notice(self, heading, body):
        dialog = Adw.MessageDialog(transient_for=self.win, heading=heading, body=body)
        dialog.add_response("ok", "Entendi")
        dialog.set_default_response("ok")
        dialog.present()

    def explain(self, exc, fallback):
        if isinstance(exc, PendingChanges):
            return str(exc)
        if isinstance(exc, FileNotFoundError):
            return "Um arquivo foi movido, renomeado ou removido. Confira a pasta antes de continuar."
        if str(exc) == "O cofre mudou durante a edição":
            return "Outra gravação alterou o cofre. Guarde o trabalho atual em uma cópia separada."
        if isinstance(exc, PermissionError):
            return "Verifique se você tem permissão para ler e gravar nessa pasta."
        if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
            return "Libere espaço no destino e tente novamente."
        if isinstance(exc, InvalidTag):
            return "Não foi possível verificar a integridade dos dados. Confira seu backup."
        if isinstance(exc, ValueError):
            return {
                "Transferência incompleta": "Revise a transferência interrompida em Minhas pastas antes de tentar novamente.",
                "Muitos itens": "Escolha uma pasta com até 10.000 itens.",
                "Pastas sobrepostas": "Escolha uma pasta fora do diretório do cofre.",
                "Pasta oculta": "Escolha uma pasta visível na sua pasta pessoal.",
                "Link ou montagem": "A pasta contém um link simbólico ou outro volume. Escolha uma pasta sem esses itens.",
                "Arquivo especial ou com múltiplos links": "A pasta contém um arquivo especial ou com vários links. Escolha apenas arquivos comuns.",
                "Pasta reservada": "Escolha uma subpasta pessoal, como uma pasta de teste em Documentos.",
                "Escolha uma pasta local na sua área pessoal.": "Escolha uma pasta local dentro da sua pasta pessoal.",
            }.get(str(exc), fallback)
        return fallback

    def run_job(self, work, done, error, progress=None, *, quiet=False):
        if self.busy:
            return
        self.busy = True
        box = self.box
        if not quiet:
            activity = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
            activity.append(Gtk.Spinner(spinning=True))
            if progress:
                activity.append(Gtk.Label(label=progress, wrap=True))
            box.append(activity)
            box.set_sensitive(False)
        session = self.session

        def finish(ok, result):
            self.busy = False
            if session != self.session:
                return
            if not quiet:
                box.remove(activity)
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
            return self.toast("Aguarde o fim da operação para bloquear o cofre.")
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
            if not value:
                password.grab_focus()
                return self.toast("Digite a senha do cofre.")
            password.set_text("")
            self.run_job(lambda: self.vault.unlock(value), self.opened,
                         lambda exc: self.toast("Confira a senha e tente novamente.") if isinstance(exc, InvalidTag)
                         else self.notice("Não foi possível abrir o cofre", self.explain(
                             exc, "Verifique se o arquivo de chaves está disponível no diretório do cofre.")))
        password.connect("entry-activated", lambda *_: submit())
        self.button("Desbloquear", submit, True)
        self.button("Esqueci a senha", lambda: self.registration(True))

    def registration(self, reset=False):
        self.page("Redefinir senha" if reset else "Crie seu cofre",
                  "Use uma frase de pelo menos 12 caracteres que você não use em outros serviços.",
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
            if len(value) < 12:
                password.grab_focus()
                return self.toast("Use pelo menos 12 caracteres na senha.")
            if value != confirm.get_text():
                confirm.set_text("")
                confirm.grab_focus()
                return self.toast("As senhas não coincidem. Confirme a senha novamente.")
            try:
                secret = bytes.fromhex(code.get_text().replace("-", "")) if reset else os.urandom(32)
                if len(secret) != 32:
                    raise ValueError()
            except ValueError:
                code.grab_focus()
                return self.toast("A chave deve ter 64 caracteres. Confira se copiou todos os grupos.")
            for row in (password, confirm, code):
                row.set_text("")
            self.run_job(lambda: self.vault.setup(value, secret, reset),
                         lambda _: self.reset_done() if reset else self.recovery(secret),
                         lambda exc: self.registration_failed(exc, reset))
        self.button("Redefinir senha" if reset else "Criar cofre", submit, True)

    def reset_done(self):
        self.lock()
        self.toast("Senha alterada. Use a nova senha para desbloquear o cofre.")

    def registration_failed(self, exc, reset):
        if reset and isinstance(exc, InvalidTag):
            self.toast("Esta chave não desbloqueia o cofre. Confira os caracteres.")
            return
        detail = "Confira o espaço disponível e as permissões da pasta do cofre."
        if not reset and isinstance(exc, ValueError):
            detail = f"Já existem dados em {self.vault.root.name}. Preserve essa pasta e verifique se o arquivo chaves.v1 está no backup."
        self.notice("Não foi possível salvar a senha", self.explain(exc, detail))

    def recovery(self, secret):
        self.page("Guarde a chave de recuperação",
                  "Esta é a única vez que a chave aparece. Guarde-a em um local seguro, "
                  "fora do cofre. Quem tiver a chave poderá redefinir sua senha.")
        key_text = secret.hex(" ", 4)
        card = Gtk.Box(css_classes=["card"], halign=Gtk.Align.CENTER)
        card.append(Gtk.Label(label=key_text, selectable=True, wrap=True, max_width_chars=20,
                              css_classes=["monospace"],
                              margin_top=16, margin_bottom=16, margin_start=24, margin_end=24))
        self.box.append(card)
        self.box.append(Gtk.Label(label="Se perder a senha e a chave, você perderá o acesso aos arquivos.",
                                  wrap=True, justify=Gtk.Justification.CENTER))
        self.button("Já guardei a chave", self.lock, True)

    def opened(self, key):
        self.key = key
        if self.pending:
            self.confirm_move()
        else:
            self.home()

    def confirm_move(self):
        folder, self.pending = self.pending, None
        self.page("Mover a pasta para o cofre?", str(folder), self.home)
        self.box.append(Gtk.Label(
            label="O ValtSnap vai criptografar e verificar os arquivos. Depois, removerá a pasta "
                  "original sem passar pela lixeira. As datas, permissões e atributos estendidos serão perdidos.\n\n"
                  "Feche os arquivos e mantenha um backup. Use apenas dados de teste.",
            wrap=True))
        key = self.key

        def move():
            def failed(exc):
                self.home()
                self.notice("Não foi possível concluir a transferência",
                            self.explain(exc, "Feche os arquivos em uso e verifique o espaço disponível.") +
                            "\n\nConfira o cofre e a pasta de origem antes de tentar novamente.")

            def done(_):
                self.home()
                self.toast("Pasta protegida. Você já pode abri-la pelo cofre.")

            self.run_job(lambda: self.vault.move_in(folder, key), done, failed,
                         "Protegendo e verificando a pasta…")
        self.button("Mover para o cofre", move).set_css_classes(["destructive-action", "pill"])
        self.button("Cancelar", self.home, True)

    def release(self, path, parent=None):
        key = self.key
        self.page("Devolver a pasta ao sistema?",
                  "A pasta ficará acessível sem senha. Depois de verificar os arquivos restaurados, "
                  "o ValtSnap removerá a cópia do cofre.", self.home)
        try:
            with self.vault.archive(path, key) as archive:
                name = archive.namelist()[0].rstrip("/")
                destination = parent or (Path(os.fsdecode(archive.comment)) if archive.comment else None)
        except Exception:
            self.notice("Não foi possível ler a pasta", "Volte ao cofre e verifique se a pasta está disponível.")
            return
        target = str(destination / name) if destination else "Escolha onde salvar a pasta " + name
        self.box.append(Gtk.Label(label="Destino\n" + target, selectable=True, wrap=True,
                                  wrap_mode=Pango.WrapMode.WORD_CHAR,
                                  justify=Gtk.Justification.CENTER))

        def failed(exc):
            if isinstance(exc, (FileExistsError, FileNotFoundError)):
                detail = ("Já existe uma pasta com esse nome. Nenhum arquivo foi substituído."
                          if isinstance(exc, FileExistsError) else "O local de origem não está disponível.")
                self.notice("Escolha outro destino", detail + " Clique em “Escolher outro destino…” para continuar.")
            else:
                self.notice("Não foi possível concluir a restauração",
                            self.explain(exc, "Confira a pasta de destino e o cofre antes de tentar novamente."))

        def done(dest):
            self.home()
            self.toast("Pasta restaurada em " + str(dest))

        if destination:
            self.button("Soltar pasta", lambda: self.run_job(
                lambda: self.vault.release(path, key, parent), done, failed,
                "Restaurando e verificando os arquivos…"), True)
        self.button("Escolher outro destino…" if destination else "Escolher destino…",
                    lambda: self.choose(path), not destination)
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

    def pending_move(self, path):
        try:
            folder = self.vault.move_source(path, self.key)
        except Exception:
            return self.notice("Origem indisponível", "Preserve o cofre e os arquivos restantes. Consulte seu backup.")
        self.page("Transferência interrompida",
                  "A pasta de origem pode estar incompleta. Confira o caminho e feche os arquivos antes de continuar.",
                  self.home)
        self.box.append(Gtk.Label(label=str(folder), selectable=True, wrap=True,
                                  wrap_mode=Pango.WrapMode.WORD_CHAR))
        self.box.append(Gtk.Label(wrap=True, label="Manter os originais deixa os arquivos restantes fora do "
                                  "cofre, sem proteção. Para concluir a transferência, o ValtSnap verifica "
                                  "a cópia e remove os originais correspondentes sem usar a lixeira."))
        key = self.key

        def failed(exc):
            self.notice("Transferência não concluída", self.explain(
                exc, "A origem pode ter mudado. Preserve os arquivos restantes e confira o backup."))

        def run(work):
            self.run_job(work, lambda _: self.home(), failed, "Conferindo transferência…")

        self.button("Manter os originais restantes", lambda: run(lambda: self.vault.keep_originals(path)))
        self.button("Verificar e remover originais", lambda: run(
            lambda: self.vault.resume_move(path, key))).add_css_class("destructive-action")
        self.button("Voltar", self.home, True)

    def recovery_options(self, folder, identity, doc=None, detail=None):
        key = self.key
        prompt = Adw.MessageDialog(transient_for=self.win, heading="Preservar os arquivos temporários?",
            body=(detail or "Uma sessão anterior deixou arquivos sem criptografia.") +
            "\n\nFeche os editores. Você pode guardar o conteúdo temporário em uma pasta separada no cofre. "
            "A limpeza só começa após a verificação. Uma pasta vazia será apenas removida."
            "\n\nLocal temporário\n" + str(folder))
        prompt.add_response("cancel", "Voltar")
        prompt.add_response("show", "Mostrar pasta")
        prompt.add_response("save", "Guardar no cofre")
        prompt.set_close_response("cancel")
        prompt.set_default_response("cancel")

        def done(name):
            if doc:
                self.clear_access()
            self.home()
            self.toast("Cópia salva em " + name if name else "Pasta temporária vazia removida.")

        def failed(exc):
            self.notice("Recuperação incompleta", self.explain(exc,
                "Preserve os itens restantes. Confira se há arquivos em uso, links ou alterações recentes."))

        self.reviewing = True

        def respond(_, answer):
            self.reviewing = False
            if self.key is not key or self.document is not doc or self.busy:
                return
            if answer == "show":
                try:
                    Gio.AppInfo.launch_default_for_uri(folder.as_uri(), None)
                except Exception:
                    self.notice("Abra a pasta no Nautilus", str(folder))
            elif answer == "save":
                if doc:
                    # Never sync a partially cleaned recovery copy back into the original.
                    doc.recovering = True
                self.run_job(lambda: rescue(self.vault, key, folder, identity), done, failed,
                             "Guardando uma cópia separada…")

        prompt.connect("response", respond)
        prompt.present()

    def home(self):
        self.page("Minhas pastas", "Versão 0.6 experimental. Use pastas de teste e mantenha um backup.")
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
            return rows, [] if SNAP_BUILD else list(interrupted(self.vault))

        def populate(result):
            rows, leftovers = result
            if leftovers:
                self.box.append(Gtk.Label(label="Há arquivos temporários sem criptografia. "
                    "Recupere-os antes de sair da sessão do Linux.", wrap=True))
                for number, (folder, identity) in enumerate(leftovers, 1):
                    self.button(f"Revisar sessão interrompida {number}",
                                lambda f=folder, i=identity: self.recovery_options(f, i))
            group = Adw.PreferencesGroup(title="Pastas protegidas")
            self.box.append(group)
            for path, name, count in rows:
                row = Adw.ActionRow(title=name.rstrip("/") if name else "Pasta indisponível", use_markup=False,
                                    subtitle=("1 item" if count == 1 else f"{count} itens") if name else path.name,
                                    activatable=bool(name))
                row.add_prefix(Gtk.Image(icon_name="folder-symbolic"))
                if name and self.vault.move_pending(path):
                    row.set_subtitle("Transferência interrompida • Revisar")
                    row.connect("activated", lambda _, p=path: self.pending_move(p))
                elif name:
                    self.add_menu(row, path)
                    row.connect("activated", lambda _, p=path: self.browse(p))
                group.add(row)
            if not rows:
                self.box.append(Gtk.Image(icon_name="folder-symbolic", pixel_size=48,
                                          css_classes=["dim-label"]))
                self.box.append(Gtk.Label(label="Seu cofre está vazio", css_classes=["title-3"]))
                self.box.append(Gtk.Label(label="Clique em “Enviar para o ValtSnap” para proteger sua primeira pasta.",
                                          wrap=True, justify=Gtk.Justification.CENTER))
                self.button("Ver guia rápido", self.show_guide)
        self.run_job(scan, populate, "Não foi possível listar as pastas.")

    def browse(self, path):
        key = self.key
        def read():
            with self.vault.archive(path, key) as z:
                return z.namelist()

        def show(names):
            if SNAP_BUILD:
                self.page(names[0].rstrip("/"), "Use a prévia para ler textos de até 256 KiB. "
                          "Para editar ou abrir em outro aplicativo, restaure a pasta.", self.home)
            else:
                self.page(names[0].rstrip("/"), "Abra a pasta no Nautilus para organizar os arquivos. "
                          "Enquanto o acesso estiver aberto, outros aplicativos da sua conta poderão "
                          "ler a cópia temporária sem criptografia.", self.home)
                self.button("Abrir no Nautilus", lambda: self.open_folder(path), True)
            self.button("Soltar pasta para o sistema padrão", lambda: self.release(path))
            group = Adw.PreferencesGroup(title="Conteúdo")
            self.box.append(group)
            if len(names) == 1:
                self.box.append(Gtk.Label(label="Pasta vazia." if SNAP_BUILD else "Abra esta pasta no Nautilus para adicionar o primeiro arquivo.",
                                          wrap=True, css_classes=["dim-label"]))
            for name in names[1:]:
                row = Adw.ActionRow(title=name[len(names[0]):], use_markup=False,
                                    activatable=not SNAP_BUILD and not name.endswith("/"))
                if not name.endswith("/"):
                    if not SNAP_BUILD:
                        row.connect("activated", lambda _, n=name: self.open_document(path, n))
                    if Path(name).suffix.lower() in (".txt", ".md", ".csv", ".log", ".json", ".sh", ".py", ".js", ".bash", ".zsh"):
                        preview = Gtk.Button(icon_name="view-reveal-symbolic", valign=Gtk.Align.CENTER,
                                             tooltip_text="Ler no ValtSnap")
                        preview.connect("clicked", lambda _, n=name: self.preview(path, n))
                        row.add_suffix(preview)
                row.add_prefix(Gtk.Image(icon_name="folder-symbolic" if name.endswith("/")
                                         else "text-x-generic-symbolic"))
                group.add(row)
        self.run_job(read, show, "Não foi possível ler a pasta. Verifique se o cofre está disponível.")

    def open_folder(self, path):
        if self.document or self.busy or not self.key:
            return
        key = self.key

        def show(folder):
            self.document = folder
            self.page(folder.folder.name, "As alterações no Nautilus, inclusive exclusões, são salvas no cofre. "
                      "Aguarde o fim das transferências e feche os documentos. Depois, encerre o acesso aqui.")
            status = Gtk.Label(label="Sincronizado com o cofre", wrap=True)
            self.box.append(status)

            def launch():
                try:
                    app = Gio.DesktopAppInfo.new("org.gnome.Nautilus.desktop")
                    location = Gio.File.new_for_path(str(folder.folder))
                    if not app or not app.launch([location], None):
                        raise OSError()
                except Exception:
                    self.toast("Não foi possível abrir o Nautilus. Verifique se o aplicativo Arquivos está instalado.")

            def poll():
                if self.document is not folder:
                    return False
                if self.busy or self.reviewing:
                    return True

                def updated(saved):
                    status.set_label("Sincronizado com o cofre" if saved
                                     else "Aguardando o fim da transferência…")

                def failed(exc):
                    status.set_label(self.explain(exc, "Alterações pendentes. Confira os arquivos em uso e "
                                                   "encerre o acesso para revisar."))

                if folder.closing or folder.recovering:
                    status.set_label("Limpeza interrompida. Confira os arquivos antes de tentar novamente.")
                else:
                    self.run_job(lambda: folder.save(wait=True), updated, failed, quiet=True)
                return True

            def finish():
                if self.end_access(after=lambda: self.browse(path)):
                    self.browse(path)

            self.button("Mostrar no Nautilus", launch)
            self.button("Salvar e encerrar acesso", finish, True)
            self.timer = GLib.timeout_add_seconds(2, poll)
            launch()

        self.run_job(lambda: FolderSession(self.vault, path, key), show,
                     "Não foi possível abrir a pasta temporária. Confira o espaço da sessão.",
                     "Preparando a pasta para o Nautilus…")

    def on_close(self, *_):
        if self.busy:
            self.toast("Aguarde a operação terminar antes de fechar.")
            return True
        return not self.end_access(after=self.win.close)

    def clear_access(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        self.document = None

    def end_access(self, discard=False, after=None):
        doc = self.document
        if not doc:
            return True
        if self.busy:
            self.toast("Aguarde a sincronização terminar.")
            return False

        def close():
            if doc.recovering:
                raise PendingChanges("Conclua a recuperação dos arquivos restantes.")
            if isinstance(doc, FolderSession):
                if not doc.closing:
                    doc.save()
                doc.cleanup()
            else:
                if not discard:
                    doc.save()
                doc.cleanup(discard=discard)

        def done(_):
            self.clear_access()
            after()

        def failed(exc):
            detail = self.explain(exc, "O acesso continua aberto. Confira os arquivos e tente novamente.")
            if isinstance(doc, FolderSession) or doc.edit:
                identity = doc.directory_identity if isinstance(doc, FolderSession) else doc.identity
                self.recovery_options(doc.directory, identity, doc, detail)
            else:
                self.notice("Não foi possível encerrar o acesso", detail)

        try:
            if after and (isinstance(doc, FolderSession) or (not discard and self.large_session(doc))):
                self.run_job(close, done, failed, "Verificando e encerrando acesso…")
                return False
            close()
            self.clear_access()
            return True
        except Exception as exc:
            failed(exc)
            return False

    def large_session(self, doc):
        threshold = 16 * 1024**2
        if doc.version.st_size >= threshold:
            return True
        try:
            return bool(doc.directory and doc.edit and doc.file.lstat().st_size >= threshold)
        except FileNotFoundError:
            return False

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
            self.page(Path(name).name, f"O arquivo será aberto com {app_name}. "
                      "Esse aplicativo pode guardar cópias ou registrar o arquivo no histórico.",
                      lambda: self.browse(path))
            self.button("Abrir somente para leitura", lambda: self.launch_document(path, name, False), True)
            self.box.append(Gtk.Label(label="Para editar, abra uma cópia temporária e salve no mesmo arquivo. "
                "O ValtSnap sincroniza as alterações com o cofre. Outros aplicativos da sua conta "
                "podem ler a cópia enquanto ela estiver aberta.", wrap=True, justify=Gtk.Justification.CENTER))
            self.button("Abrir e editar em memória", lambda: self.launch_document(path, name, True))
            self.button("Cancelar", lambda: self.browse(path))

        self.run_job(prepare, offer, "Não foi possível abrir o arquivo. Confira o formato e o aplicativo padrão.")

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
                self.active_document(path, doc, app, edit)
                if self.end_access(after=lambda: self.browse(path)):
                    self.browse(path)
                return self.toast("O aplicativo não abriu o arquivo.")
            self.active_document(path, doc, app, edit)

        if edit and doc.size >= 16 * 1024**2:
            self.run_job(lambda: doc.start(True), launch,
                         "Falha ao abrir. Confira o espaço temporário disponível.")
            return
        try:
            target = doc.start(edit)
        except Exception:
            self.toast("Não foi possível criar a cópia temporária. Confira o espaço disponível." if edit else
                       "A leitura está indisponível. Tente “Abrir e editar em memória”.")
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
                if self.busy or self.reviewing:
                    return True
                if doc.recovering:
                    status.set_label("Recuperação interrompida. Encerre o acesso para tentar novamente.")
                    return True
                try:
                    doc.check_directory()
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
                                "Alterações pendentes. Salve uma cópia antes de sair."))
                        else:
                            saved(doc.save())
                except Exception as exc:
                    poll.synced = None
                    status.set_label(self.explain(exc, "Alterações pendentes. Encerre o acesso para revisar."))
                return True
            poll.previous = poll.synced = None
            self.timer = GLib.timeout_add_seconds(2, poll)

            def discard():
                prompt = Adw.MessageDialog(transient_for=self.win, heading="Descartar alterações pendentes?",
                    body="Feche o editor. Você perderá as alterações ainda não sincronizadas do arquivo selecionado. Outros arquivos serão preservados.")
                prompt.add_response("cancel", "Cancelar")
                prompt.add_response("discard", "Descartar")
                prompt.set_close_response("cancel")
                prompt.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
                self.reviewing = True

                def respond(_, answer):
                    self.reviewing = False
                    if answer == "discard" and self.document is doc:
                        finish(True)
                prompt.connect("response", respond)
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
        self.run_job(read, show, "A prévia aceita apenas arquivos de texto UTF-8 de até 256 KiB.")

    def choose(self, path):
        session = self.session
        dialog = Gtk.FileChooserNative.new("Escolha o destino" if path else "Escolha a pasta",
                                            self.win, Gtk.FileChooserAction.SELECT_FOLDER,
                                            "Selecionar", "Cancelar")
        if SNAP_BUILD:
            dialog.set_current_folder(Gio.File.new_for_path(os.environ["SNAP_REAL_HOME"]))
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
