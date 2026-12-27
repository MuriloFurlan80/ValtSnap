"""First-run and on-demand guide. The example never accesses the vault."""

import os

from gi.repository import Adw, Gdk, Gtk, Pango


# Each page pairs one user task with a small example, independent of vault state.
STEPS = (
    ("Crie seu cofre",
     "Escolha uma senha com pelo menos 12 caracteres. Se já tiver um cofre, use a senha que cadastrou.",
     "dialog-password-symbolic", "Senha", "document-save-symbolic", "Chave de recuperação",
     "Guarde a chave fora do computador. Ela aparece uma única vez e permite redefinir a senha."),
    ("Proteja uma pasta",
     "Em “Minhas pastas”, clique em “Enviar para o ValtSnap”. Escolha uma pasta de teste e confirme em “Mover para o cofre”.",
     "folder-symbolic", "Viagem", "changes-prevent-symbolic", "No cofre",
     "Depois de verificar a cópia criptografada, o ValtSnap remove a pasta original sem passar pela lixeira. Mantenha um backup."),
    ("Use seus arquivos",
     "Desbloqueie o cofre, selecione a pasta e clique em “Abrir no Nautilus”. Você pode adicionar, editar e retirar arquivos.",
     "changes-allow-symbolic", "Viagem", "folder-open-symbolic", "Acesso temporário",
     "Feche os documentos e clique em “Salvar e encerrar acesso” no ValtSnap. Fechar apenas o Nautilus mantém a cópia temporária aberta."),
    ("Quando retirar a pasta",
     "Para usar a pasta sem senha, abra o menu da pasta no cofre e escolha “Soltar pasta para o sistema padrão”. Confira o destino antes de confirmar.",
     "changes-allow-symbolic", "No cofre", "folder-symbolic", "Viagem",
     "Ao concluir, a pasta sai do cofre. Para mantê-la protegida, use apenas “Abrir no Nautilus”."),
)


SNAP_BUILD = os.getenv("SNAP_NAME") == "valtsnap"
if SNAP_BUILD:
    STEPS = STEPS[:2] + (
        ("Confira o conteúdo",
         "Selecione a pasta no cofre para ver os arquivos. Use o ícone de prévia para ler textos de até 256 KiB.",
         "folder-symbolic", "Viagem", "view-reveal-symbolic", "Prévia",
         "Nesta versão de teste do Snap, restaure a pasta para abrir os arquivos em outros aplicativos."),
        (*STEPS[3][:-1], "A restauração remove a pasta do cofre. Para protegê-la novamente, envie a pasta de volta."),
    )


def label(text, *styles):
    return Gtk.Label(label=text, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                     justify=Gtk.Justification.CENTER, css_classes=list(styles))


class Guide(Adw.Window):
    def __init__(self, parent, marker, first=False):
        super().__init__(title="Guia rápido do ValtSnap", transient_for=parent,
                         modal=True, destroy_with_parent=True,
                         default_width=438, default_height=510)
        self.marker = marker
        self.index = 0
        view = Adw.ToolbarView()
        self.set_content(view)
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Guia rápido", subtitle="ValtSnap"))
        if first:
            skip = Gtk.Button(label="Pular", tooltip_text="Pular tutorial")
            skip.connect("clicked", lambda *_: self.close())
            header.pack_start(skip)
        view.add_top_bar(header)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
                               transition_duration=180, vhomogeneous=False)
        for index, step in enumerate(STEPS):
            self.stack.add_named(self.make_page(index, *step), str(index))
        view.set_content(Gtk.ScrolledWindow(child=self.stack,
                         hscrollbar_policy=Gtk.PolicyType.NEVER))
        footer = Gtk.Box(spacing=10, margin_top=8, margin_bottom=18,
                         margin_start=20, margin_end=20)
        self.prev = Gtk.Button(label="Voltar", css_classes=["flat", "pill"])
        self.prev.connect("clicked", lambda *_: self.go(self.index-1))
        footer.append(self.prev)
        self.count = Gtk.Label(hexpand=True, css_classes=["dim-label", "caption"])
        footer.append(self.count)
        self.next = Gtk.Button(css_classes=["suggested-action", "pill"])
        self.next.connect("clicked", lambda *_: self.go(self.index+1))
        footer.append(self.next)
        view.add_bottom_bar(footer)
        self.set_default_widget(self.next)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key_pressed)
        self.add_controller(keys)
        self.connect("close-request", self.remember)
        self.go(0)

    def make_page(self, index, title, body, left, source, right, target, tip):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                       margin_top=20, margin_bottom=18, margin_start=24, margin_end=24,
                       valign=Gtk.Align.CENTER)
        row = Gtk.Box(spacing=14, halign=Gtk.Align.CENTER)
        for icon, caption in ((left, source), (right, target)):
            if icon == right:
                row.append(Gtk.Image(icon_name="list-add-symbolic" if not index
                                     else "go-next-symbolic", css_classes=["dim-label"]))
            item = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, hexpand=True)
            item.append(Gtk.Image(icon_name=icon, pixel_size=38, css_classes=["accent"]))
            item.append(label(caption, "caption", "heading"))
            row.append(item)
        page.append(row)
        page.append(label(title, "title-1"))
        page.append(label(body, "body"))
        note = Gtk.Box(spacing=12, css_classes=["card"])
        detail = label(tip, "body")
        detail.set_justify(Gtk.Justification.LEFT)
        detail.set_xalign(0)
        detail.set_margin_top(14)
        detail.set_margin_bottom(14)
        detail.set_margin_end(14)
        note.append(Gtk.Image(icon_name="dialog-information-symbolic", margin_start=14,
                              css_classes=["accent"]))
        note.append(detail)
        page.append(note)
        return page

    def go(self, index):
        if index == len(STEPS):
            self.close()
            return
        self.index = max(0, index)
        self.stack.set_visible_child_name(str(self.index))
        self.prev.set_sensitive(self.index > 0)
        self.count.set_label(f"{self.index+1} de {len(STEPS)}")
        self.next.set_label("Concluir" if self.index == len(STEPS)-1 else "Avançar")
        self.next.grab_focus()

    def key_pressed(self, _, key, code, modifiers):
        if key == Gdk.KEY_Escape:
            self.close()
        elif key in (Gdk.KEY_Left, Gdk.KEY_Right):
            self.go(self.index + (1 if key == Gdk.KEY_Right else -1))
        else:
            return False
        return True

    def remember(self, *_):
        try:
            self.marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.marker.touch(mode=0o600, exist_ok=True)
        except OSError:
            # A read-only configuration must never prevent vault access.
            pass
        return False
