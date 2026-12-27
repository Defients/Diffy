"""CosmoTech — one ttk theme + shared control kit for every companion UI.

Why this module exists: ttk styles and ``theme_use`` are per-interpreter,
not per-window. Historically each surface installed its own fragment, so
whichever window opened first silently styled the rest (The Nest's own
comment admitted it relied on Trail Studio having run first). Now the
shared UIHost root calls :func:`install` once at creation — every
Toplevel is born inside the same CosmoTech theme.

Also home to the shared flat-widget helpers (``button``, ``mk_entry``,
``section``, ``toggle``, ``hover``) and the drawn control set
(``Switch``, ``Seg``, ``Tile``, ``LiveScale``) so surfaces share one
control vocabulary instead of re-implementing it.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .nest_theme import (C_ACCENT, C_ACCENT_HI, C_BG, C_BORDER, C_CARD,
                         C_CARD_HI, C_CARD_SEL, C_CYAN, C_DANGER, C_MUTED,
                         C_PANEL, C_RAISED, C_TEXT, FONT_MAIN, FONT_MONO,
                         FONT_SEMI)


# ---------------------------------------------------------------------------
# Theme installation
# ---------------------------------------------------------------------------
def install(root) -> bool:
    """Idempotently install the CosmoTech ttk theme on a Tk widget's
    interpreter. Returns True the first time it actually configures."""
    root = root._root()
    if getattr(root, "_cosmotech_installed", False):
        return False
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", background=C_BG, foreground=C_TEXT,
                    font=(FONT_MAIN, 9))
    style.configure("TFrame", background=C_BG)
    style.configure("Panel.TFrame", background=C_PANEL)
    style.configure("Card.TFrame", background=C_CARD)
    style.configure("TLabel", background=C_BG, foreground=C_TEXT,
                    font=(FONT_MAIN, 9))
    style.configure("Panel.TLabel", background=C_PANEL, foreground=C_TEXT,
                    font=(FONT_MAIN, 9))
    style.configure("Muted.TLabel", background=C_PANEL, foreground=C_MUTED,
                    font=(FONT_MAIN, 8))
    style.configure("Value.TLabel", background=C_PANEL, foreground=C_CYAN,
                    font=(FONT_MONO, 9))
    style.configure("Header.TLabel", background=C_BG, foreground=C_TEXT,
                    font=(FONT_SEMI, 13))

    style.configure(
        "TNotebook", background=C_BG, borderwidth=0, tabmargins=[4, 6, 4, 0]
    )
    # Raised-card tab language: the selected page reads as a lifted card —
    # luminous accent text + accent hairline — instead of a flat slab.
    style.configure(
        "TNotebook.Tab",
        background=C_PANEL,
        foreground=C_MUTED,
        padding=[16, 8],
        font=(FONT_SEMI, 9),
        borderwidth=1,
        bordercolor=C_BORDER,
        lightcolor=C_PANEL,
        darkcolor=C_PANEL,
        focusthickness=1,
        focuscolor=C_ACCENT_HI,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", C_CARD_SEL), ("active", C_CARD_HI)],
        foreground=[("selected", C_ACCENT_HI), ("active", C_TEXT)],
        bordercolor=[("selected", C_ACCENT), ("active", C_ACCENT_HI)],
        lightcolor=[("selected", C_CARD_SEL), ("active", C_CARD_HI)],
        darkcolor=[("selected", C_CARD_SEL), ("active", C_CARD_HI)],
    )
    # Compact variant for dense parameter sub-notebooks so all group
    # titles remain readable at small window sizes.
    style.configure(
        "Sub.TNotebook", background=C_PANEL, borderwidth=0,
        tabmargins=[3, 4, 3, 0]
    )
    style.configure(
        "Sub.TNotebook.Tab",
        background=C_PANEL,
        foreground=C_MUTED,
        padding=[10, 4],
        font=(FONT_SEMI, 8),
        borderwidth=1,
        bordercolor=C_BORDER,
        lightcolor=C_PANEL,
        darkcolor=C_PANEL,
        focusthickness=1,
        focuscolor=C_ACCENT_HI,
    )
    style.map(
        "Sub.TNotebook.Tab",
        background=[("selected", C_CARD_SEL), ("active", C_CARD_HI)],
        foreground=[("selected", C_ACCENT_HI), ("active", C_TEXT)],
        bordercolor=[("selected", C_ACCENT), ("active", C_ACCENT_HI)],
        lightcolor=[("selected", C_CARD_SEL), ("active", C_CARD_HI)],
        darkcolor=[("selected", C_CARD_SEL), ("active", C_CARD_HI)],
    )

    style.configure(
        "TButton",
        background=C_CARD,
        foreground=C_TEXT,
        bordercolor=C_BORDER,
        lightcolor=C_CARD,
        darkcolor=C_CARD,
        focusthickness=1,
        focuscolor=C_ACCENT,
        padding=[12, 5],
        font=(FONT_MAIN, 9),
    )
    style.map(
        "TButton",
        background=[("pressed", C_ACCENT), ("active", C_CARD_HI)],
        foreground=[("pressed", "#FFFFFF"), ("active", C_TEXT)],
        bordercolor=[("active", C_ACCENT)],
    )
    style.configure(
        "Accent.TButton",
        background=C_ACCENT,
        foreground="#FFFFFF",
        bordercolor=C_ACCENT_HI,
        lightcolor=C_ACCENT,
        darkcolor=C_ACCENT,
        focusthickness=1,
        focuscolor=C_ACCENT_HI,
        font=(FONT_SEMI, 9),
        padding=[14, 6],
    )
    style.map(
        "Accent.TButton",
        background=[("pressed", C_ACCENT), ("active", C_ACCENT_HI)],
        foreground=[("active", C_BG), ("!active", "#FFFFFF")],
        bordercolor=[("active", "#FFFFFF")],
    )
    # Compact variant for dense toolbars where every pixel counts.
    style.configure(
        "Mini.TButton",
        background=C_CARD,
        foreground=C_TEXT,
        bordercolor=C_BORDER,
        lightcolor=C_CARD,
        darkcolor=C_CARD,
        padding=[8, 4],
        font=(FONT_MAIN, 8),
    )
    style.map(
        "Mini.TButton",
        background=[("pressed", C_ACCENT), ("active", C_CARD_HI)],
        foreground=[("pressed", "#FFFFFF"), ("active", C_TEXT)],
        bordercolor=[("active", C_ACCENT)],
    )

    for _chk, _chk_bg in (
        ("TCheckbutton", C_PANEL),
        ("OnBg.TCheckbutton", C_BG),
        ("OnCard.TCheckbutton", C_CARD),
    ):
        style.configure(
            _chk,
            background=_chk_bg,
            foreground=C_TEXT,
            indicatormargin=[0, 0, 6, 0],
            font=(FONT_MAIN, 9),
        )
        style.map(
            _chk,
            background=[("active", _chk_bg)],
            foreground=[("active", C_ACCENT_HI)],
            indicatorbackground=[
                ("selected", "active", C_ACCENT_HI),
                ("selected", C_ACCENT),
                ("active", C_RAISED),
                ("!selected", C_CARD),
            ],
        )

    style.configure(
        "TCombobox",
        fieldbackground=C_CARD,
        background=C_CARD,
        foreground=C_TEXT,
        arrowcolor=C_ACCENT_HI,
        bordercolor=C_BORDER,
        lightcolor=C_CARD,
        darkcolor=C_CARD,
        padding=[6, 4],
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", C_CARD), ("disabled", C_PANEL)],
        selectbackground=[("readonly", C_CARD)],
        selectforeground=[("readonly", C_TEXT)],
        foreground=[("readonly", C_TEXT)],
        background=[("readonly", C_CARD)],
        bordercolor=[("focus", C_ACCENT)],
        arrowcolor=[("active", "#FFFFFF")],
    )
    # Dark-theme the combobox popdown list (option db — unstyled by default).
    root.option_add("*TCombobox*Listbox*Background", C_CARD)
    root.option_add("*TCombobox*Listbox*Foreground", C_TEXT)
    root.option_add("*TCombobox*Listbox*selectBackground", C_ACCENT)
    root.option_add("*TCombobox*Listbox*selectForeground", "#FFFFFF")

    # A thin rail and round thumb retain ttk's pointer, key and focus
    # bindings in every editor. The Nest also scales by monitor.
    scale_name = _scale_style(root, root.winfo_fpixels("1i") / 96, C_PANEL)
    style.layout("Horizontal.TScale", style.layout(scale_name))

    style.configure("TSeparator", background=C_BORDER)

    for _sb, _trough in (
        ("Vertical.TScrollbar", C_PANEL),
        ("Horizontal.TScrollbar", C_BG),
    ):
        style.configure(
            _sb,
            background=C_CARD_HI,
            troughcolor=_trough,
            arrowcolor=C_MUTED,
            bordercolor=_trough,
            lightcolor=C_CARD_HI,
            darkcolor=C_CARD_HI,
        )
        style.map(
            _sb,
            background=[("pressed", C_ACCENT_HI), ("active", C_ACCENT)],
        )

    style.layout("Nest.Vertical.TScrollbar", [
        ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": True, "sticky": "nswe"})
        ]})
    ])
    style.configure("Nest.Vertical.TScrollbar", arrowsize=7, width=7,
                    troughcolor=C_BG, bordercolor=C_BG,
                    background=C_RAISED, lightcolor=C_RAISED, darkcolor=C_RAISED)

    # Entry-class widgets (clam draws a flat field we can fully color).
    for _entry in ("TEntry", "TSpinbox"):
        style.configure(
            _entry,
            fieldbackground=C_CARD,
            background=C_CARD,
            foreground=C_TEXT,
            arrowcolor=C_MUTED,
            bordercolor=C_BORDER,
            lightcolor=C_CARD,
            darkcolor=C_CARD,
            insertcolor=C_TEXT,
            selectbackground=C_ACCENT,
            selectforeground="#FFFFFF",
            padding=[5, 4],
        )
        style.map(
            _entry,
            fieldbackground=[("focus", C_CARD_HI), ("disabled", C_PANEL)],
            bordercolor=[("focus", C_ACCENT)],
            arrowcolor=[("active", C_ACCENT_HI)],
        )

    # Treeview — the trait/memory tables in Mind settings.
    style.configure(
        "Treeview",
        background=C_CARD,
        fieldbackground=C_CARD,
        foreground=C_TEXT,
        bordercolor=C_BORDER,
        lightcolor=C_CARD,
        darkcolor=C_CARD,
        rowheight=22,
        font=(FONT_MAIN, 9),
    )
    style.map(
        "Treeview",
        background=[("selected", C_ACCENT)],
        foreground=[("selected", "#FFFFFF")],
    )
    style.configure(
        "Treeview.Heading",
        background=C_PANEL,
        foreground=C_MUTED,
        bordercolor=C_BORDER,
        font=(FONT_SEMI, 9),
        padding=[6, 4],
    )
    style.map("Treeview.Heading", background=[("active", C_CARD_HI)])

    style.configure("TSizegrip", background=C_BG)

    root._cosmotech_installed = True
    return True


# ---------------------------------------------------------------------------
# Flat-widget helpers
# ---------------------------------------------------------------------------
def hover(widget, base, hi, on_now=None):
    """Enter/Leave background hover for flat widgets."""
    def _set(on):
        try:
            widget.configure(bg=(on_now() if on_now else base)
                             if not on else hi)
        except tk.TclError:
            pass
    widget.bind("<Enter>", lambda _e: _set(True), add="+")
    widget.bind("<Leave>", lambda _e: _set(False), add="+")


def button(parent, text, command, accent=False):
    """The flat CosmoTech push-button used by every surface."""
    return tk.Button(parent, text=text, command=command,
                     bg=C_ACCENT if accent else C_CARD, fg=C_TEXT,
                     activebackground=C_ACCENT_HI, activeforeground=C_BG,
                     highlightthickness=1, highlightbackground=C_BG,
                     highlightcolor=C_CYAN,
                     relief="flat", bd=0, padx=10, pady=5,
                     font=(FONT_MAIN, 9), cursor="hand2", takefocus=True)


def mk_entry(parent, var, width, **kw):
    """Styled flat entry: subtle border, accent focus ring, dark selection."""
    return tk.Entry(
        parent,
        textvariable=var,
        bg=kw.pop("bg", C_CARD),
        fg=kw.pop("fg", C_TEXT),
        insertbackground=C_TEXT,
        relief="flat",
        width=width,
        highlightthickness=1,
        highlightbackground=C_BORDER,
        highlightcolor=C_ACCENT,
        selectbackground=C_ACCENT,
        selectforeground="#FFFFFF",
        **kw,
    )


def section(parent, text, bg=C_PANEL, fg=C_ACCENT_HI):
    """Section header: small accent tick + label for consistent hierarchy."""
    fr = tk.Frame(parent, bg=bg)
    tk.Frame(fr, bg=C_ACCENT, width=3, height=14).pack(
        side="left", padx=(0, 7))
    tk.Label(fr, text=text, bg=bg, fg=fg,
             font=(FONT_SEMI, 10)).pack(side="left")
    return fr


def toggle(parent, text, on, command, scale=1.0, bg=C_BG, disabled=False,
           wrap=460):
    """A labeled Switch row — the CosmoTech boolean control.

    ``command`` receives the new bool. The switch updates optimistically
    on click and can still be re-synced from outside via ``switch.set``,
    which mirrors the app-owned-settings contract. Returns (row, switch)
    so callers can pack the row and keep the switch for syncing.
    """
    row = tk.Frame(parent, bg=bg)

    def _flip(state):
        sw.set(state)
        command(state)

    sw = Switch(row, on=on, command=_flip, scale=scale, bg=bg,
                disabled=disabled)
    sw.pack(side="left", padx=(0, int(8 * scale)))
    lbl = tk.Label(row, text=text, bg=bg, fg=C_TEXT, anchor="w",
                   justify="left", wraplength=int(wrap * scale),
                   font=(FONT_MAIN, 9), cursor="hand2"
                   if not disabled else "arrow")
    lbl.pack(side="left", fill="x", expand=True)
    if not disabled:
        lbl.bind("<Button-1>", lambda _e: sw._click())
    return row, sw


# ---------------------------------------------------------------------------
# Drawn micro-widgets (established by The Nest)
# ---------------------------------------------------------------------------
class Switch(tk.Canvas):
    """Small pill toggle — real callback, honest state, keyboardable."""

    def __init__(self, master, on=False, command=None, scale=1.0,
                 disabled=False, bg=C_PANEL):
        s = scale
        super().__init__(master, width=int(34 * s), height=int(18 * s),
                         bg=bg, highlightthickness=1,
                         highlightbackground=bg,
                         highlightcolor=C_ACCENT, bd=0,
                         cursor="hand2" if not disabled else "arrow")
        self._on = bool(on)
        self._cmd = command or (lambda on: None)
        self._disabled = disabled
        self.configure(takefocus=0 if disabled else 1)
        self.bind("<Button-1>", self._click)
        self.bind("<space>", self._click)
        self.bind("<Return>", self._click)
        self._draw()

    def destroy(self):
        self._cmd = self._image = None
        super().destroy()

    def set_disabled(self, disabled):
        if self._disabled != disabled:
            self._disabled = disabled
            self.configure(takefocus=not disabled,
                           cursor="arrow" if disabled else "hand2")
            self._draw()

    def _click(self, _e=None):
        if not self._disabled:
            self._cmd(not self._on)
        return "break"

    def set(self, on):
        if self._on != bool(on):
            self._on = bool(on)
            self._draw()

    def get(self):
        return self._on

    def _draw(self):
        from .nest_controls import _plate
        from .portraits import photo
        self.delete("all")
        w, h = int(self.cget("width")), int(self.cget("height"))
        bg = self.cget("bg")
        fill = C_ACCENT_HI if self._on else C_RAISED
        dot = C_BG if self._on else C_TEXT
        if self._disabled:
            fill, dot = C_BORDER, C_MUTED
        # Match the rounded controls at every monitor scale.
        pad = max(2, round(h/7))
        d = h-2*pad
        pixels = _plate(w, h, h/2, bg, fill, fill).copy()
        start = w-h+pad if self._on else pad
        pixels[pad:pad+d, start:start+d] = _plate(d, d, d/2, fill, dot, dot)
        self._image = photo(self, pixels)
        self.create_image(0, 0, anchor="nw", image=self._image)


class Seg(tk.Frame):
    """Segmented choice row — one selected chip at a time."""

    def __init__(self, master, options, current, on_pick, scale=1.0,
                 font=None, bg=C_PANEL):
        from .nest_controls import Action
        super().__init__(master, bg=C_BG)
        self._on_pick = on_pick
        self._value = current
        self._btns = {}
        # Size around each label, distributing the remaining space. Split
        # unusually long lists (e.g. many monitors) across rows.
        size = max(12, round(abs(font[1])/scale)) if font else 13
        limit = 5
        for i, (oid, label) in enumerate(options):
            if i % limit == 0:
                row = tk.Frame(self, bg=C_BG)
                row.pack(fill="x", pady=(0 if not i else 4, 0))
            width = self.tk.call("font", "measure", (FONT_SEMI, -round(size*scale)), label)
            b = Action(row, label, lambda o=oid: self._pick(o),
                       width=width/scale+4, height=33, size=size, scale=scale)
            b.pack(side="left", fill="x", expand=True, padx=round(2*scale))
            self._btns[oid] = b
        self._paint()

    def _pick(self, oid):
        self._on_pick(oid)

    def set(self, value):
        self._value = value
        self._paint()

    def _paint(self):
        for oid, b in self._btns.items():
            b.display(active=oid == self._value)


class Tile(tk.Frame):
    """Radio card: glyph + title + description, click/hover/keyboard."""

    def __init__(self, master, glyph, title, desc, on_pick, scale=1.0,
                 font_title=None, font_desc=None, bg=C_CARD):
        super().__init__(master, bg=bg,
                         highlightthickness=1,
                         highlightbackground=C_BORDER, cursor="hand2",
                         highlightcolor=C_CYAN)
        self._selected = False
        self._on_pick = on_pick
        self._bg = bg
        self._lbl_t = tk.Label(
            self, text=f"{glyph}  {title}" if glyph else title,
            bg=bg, fg=C_TEXT, font=font_title, anchor="w")
        self._lbl_t.pack(fill="x", padx=int(10 * scale),
                         pady=(int(7 * scale), 0))
        self._lbl_d = tk.Label(self, text=desc, bg=bg, fg=C_MUTED,
                               font=font_desc, anchor="w",
                               justify="left", wraplength=int(140 * scale))
        self._lbl_d.bind("<Configure>", lambda e: self._lbl_d.configure(
            wraplength=max(24, e.width - 6)))
        self._lbl_d.pack(fill="x", padx=int(10 * scale),
                         pady=(0, int(7 * scale)))
        self.configure(takefocus=1)
        for w in (self, self._lbl_t, self._lbl_d):
            w.bind("<Button-1>", self._click)
            w.bind("<Enter>", self._enter)
            w.bind("<Leave>", self._leave)
        self.bind("<Return>", self._click)
        self.bind("<space>", self._click)

    def _click(self, _e=None):
        self._on_pick()
        return "break"

    def _enter(self, _e=None):
        if not self._selected:
            self._paint(C_CARD_HI)

    def _leave(self, _e=None):
        self._paint(C_CARD_SEL if self._selected else self._bg)

    def _paint(self, color):
        self.configure(bg=color)
        self._lbl_t.configure(bg=color)
        self._lbl_d.configure(bg=color)

    def set(self, selected: bool):
        self._selected = bool(selected)
        self.configure(highlightbackground=(
            C_ACCENT_HI if selected else C_BORDER))
        self._paint(C_CARD_SEL if selected else self._bg)


def _scale_style(master, scale, bg=C_BG):
    """Use image elements so ttk retains native drag and keyboard behavior."""
    import numpy as np
    from .nest_controls import _plate
    from .portraits import photo
    from .nest_theme import hex_to_rgb255

    root = master._root()
    size = max(14, round(20*scale))
    prefix = f"Diffy{size}{bg[1:]}.Horizontal"
    name = prefix + ".TScale"
    if not hasattr(root, "_nest_sliders"):
        root._nest_sliders = {}
    if name in root._nest_sliders:
        return name
    # ttk tiles image elements. A thin source strip needs hundreds of
    # GDI copies per repaint. Share a wide strip but keep the minimum
    # geometry tiny so short controls still fit in the Studio.
    track = np.empty((size, 512, 3), np.uint8)
    track[:] = hex_to_rgb255(bg)
    half = max(1, round(2*scale))
    track[size//2-half:size//2+half] = hex_to_rgb255(C_RAISED)
    trough = photo(root, track)
    d = size - 2
    thumbs = [photo(root, _plate(d, d, d/2, bg, fill, bg))
              for fill in (C_ACCENT_HI, C_CYAN)]
    root._nest_sliders[name] = (trough, *thumbs)
    style = ttk.Style(root)
    style.element_create(prefix+".trough", "image", trough, width=2, sticky="we")
    style.element_create(prefix+".slider", "image", thumbs[0],
                         ("pressed", thumbs[1]), ("active", thumbs[1]),
                         ("focus", thumbs[1]))
    style.layout(name, [(prefix+".trough", {"sticky": "we", "children": [
        (prefix+".slider", {"side": "left", "sticky": ""})]})])
    return name


class LiveScale(ttk.Scale):
    """ttk.Scale with preview-vs-commit split + drag tracking."""

    def __init__(self, master, lo, hi, value, on_preview, on_commit,
                 on_drag=None, length=200, scale=1.):
        self._var = tk.DoubleVar(master, value=value)
        super().__init__(master, from_=lo, to=hi, variable=self._var,
                         orient="horizontal", length=length,
                         style=_scale_style(master, scale), command=self._moved)
        self._on_preview = on_preview
        self._on_commit = on_commit
        self._on_drag = on_drag or (lambda on: None)
        self._dragging = False
        self._suppress = False
        self._readout = None
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        # ttk's default 1-unit arrow step would jump a normalized scale
        # straight from minimum to maximum.
        for key in ("Left", "Right", "Down", "Up", "Home", "End"):
            self.bind(f"<{key}>", self._key_move)
        self.bind("<KeyRelease>", self._key_release)

    def bind_readout(self, label: tk.Label, fmt: str = "{:.0%}") -> None:
        """Keep the displayed value in sync even during an unsaved drag."""
        self._readout = label
        self._format = fmt
        self._display_value()

    def _display_value(self):
        if self._readout is not None:
            self._readout.configure(text=self._format.format(self.get()))

    def _moved(self, _raw):
        if not self._suppress:
            self._display_value()
            self._on_preview(self._var.get())

    def _press(self, _e):
        self.focus_set()
        self._dragging = True
        self._on_drag(True)

    def _release(self, _e):
        self._dragging = False
        self._on_drag(False)
        self._on_commit(self._var.get())

    def _key_move(self, event):
        lo, hi = float(self.cget("from")), float(self.cget("to"))
        step = (hi-lo)/100
        target = self.get() + (step if event.keysym in ("Right", "Up") else -step)
        value = {"Home": lo, "End": hi}.get(event.keysym, target)
        self._var.set(min(hi, max(lo, value)))
        self._moved(None)
        return "break"

    def _key_release(self, _e):
        if _e.keysym in ("Left", "Right", "Up", "Down", "Home", "End"):
            self._on_commit(self._var.get())

    def set(self, v):
        if self._dragging:
            return
        self._suppress = True
        try:
            self._var.set(v)
            self._display_value()
        finally:
            self._suppress = False

    def get(self):
        return self._var.get()


# ---------------------------------------------------------------------------
# Companion window chrome — one setup path, one HWND contract, one drag
# ---------------------------------------------------------------------------
def frame_hwnd(win) -> int:
    """Real top-level HWND for a Tk Toplevel.

    ``winfo_id()`` is the inner client window, a *child* of the wm frame
    wrapper. ``WindowFromPoint`` / ``GetForegroundWindow`` / ``EnumWindows``
    all report the root frame; comparing against the client id makes an
    inside click look like a click-away and breaks spatial own-window
    exclusion. Tries ``wm_frame()`` first, then ``GetAncestor(GA_ROOT)``
    (covers undecorated Toplevels where Tk reports ``0x0``), then falls
    back to ``winfo_id()``."""
    if win is None:
        return 0
    try:
        fr = win.wm_frame()
        h = int(fr, 0) if isinstance(fr, str) else int(fr)
        if h:
            return h
    except Exception:
        pass
    try:
        cid = int(win.winfo_id())
    except Exception:
        return 0
    try:
        from ..platform_win.defs import user32
        root = int(user32.GetAncestor(cid, 2) or 0)
        if root:
            return root
    except Exception:
        pass
    return cid


def toplevel(root, *, title: str = "", borderless: bool = True,
             topmost: bool = True, toolwindow: bool = True,
             bg: str | None = None, on_close=None, on_escape=None,
             shell: bool | None = None):
    """Create a withdrawn CosmoTech companion ``tk.Toplevel``.

    Withdrawn from birth so geometry + children are built off-screen and
    the window maps exactly once in place on ``deiconify()``. Applies the
    app icon, ``-topmost``, ``-toolwindow`` (out of Alt-Tab), optional
    ``WM_DELETE_WINDOW`` / ``<Escape>`` bindings, and — when ``shell``
    is True (default for borderless popups) — a 1 px ``C_BORDER``
    hairline frame around an inner ``C_BG`` content shell.

    Returns ``(win, shell_frame)`` when ``shell`` is True, else ``win``."""
    if shell is None:
        shell = borderless
    if bg is None:
        bg = C_BORDER if shell else C_BG
    w = tk.Toplevel(root)
    w.withdraw()
    if title:
        w.title(title)
    if borderless:
        w.overrideredirect(True)
    if topmost:
        try:
            w.attributes("-topmost", True)
        except Exception:
            pass
    if toolwindow:
        try:
            w.attributes("-toolwindow", True)
        except Exception:
            pass
    w.configure(bg=bg)
    try:
        from ..icons import icon_path
        ico = icon_path()
        if ico:
            w.iconbitmap(ico)
    except Exception:
        pass
    try:
        w.option_add("*highlightColor", C_ACCENT)
    except tk.TclError:
        pass
    if on_close is not None:
        w.protocol("WM_DELETE_WINDOW", on_close)
    if on_escape is not None:
        w.bind("<Escape>", lambda _e: on_escape())
    if shell:
        inner = tk.Frame(w, bg=C_BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        return w, inner
    return w


def bind_drag(win, widgets, *, on_drag=None, clamp_live: bool = False):
    """Bind header-drag on ``widgets`` to move ``win`` with work-area
    clamping on release (or continuously when ``clamp_live=True``).

    A dropped companion window is always snapped back inside its monitor
    work area so it can never be left clipped under the taskbar."""
    from ..platform_win import nest_window as nw
    state = {"off": None}

    def _start(e):
        try:
            state["off"] = (e.x_root - win.winfo_x(),
                            e.y_root - win.winfo_y())
        except tk.TclError:
            state["off"] = None

    def _move(e):
        off = state["off"]
        if off is None:
            return
        if on_drag is not None:
            on_drag()
        nx, ny = e.x_root - off[0], e.y_root - off[1]
        try:
            if clamp_live:
                _, work = nw.monitor_work_area(e.x_root, e.y_root)
                nx, ny = nw.clamp_inside(
                    work, nx, ny, win.winfo_width(), win.winfo_height())
            win.geometry(f"+{nx}+{ny}")
        except tk.TclError:
            pass

    def _end(_e):
        state["off"] = None
        try:
            _, work = nw.monitor_work_area(win.winfo_x(), win.winfo_y())
            x, y = nw.clamp_inside(
                work, win.winfo_x(), win.winfo_y(),
                win.winfo_width(), win.winfo_height())
            if (x, y) != (win.winfo_x(), win.winfo_y()):
                win.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass

    for wgt in widgets:
        wgt.bind("<ButtonPress-1>", _start)
        wgt.bind("<B1-Motion>", _move)
        wgt.bind("<ButtonRelease-1>", _end)
    return state


def titlebar(win, parent, *, title, on_close=None, on_minimize=None,
             maximizable=False, on_drag=None, clamp_live=True,
             glyph="\u25c8"):
    """The CosmoTech title bar — replaces the Windows caption.

    Glyph + title on the left, flat window buttons on the right
    (``—`` minimize, ``□`` maximize, ``×`` close — each only when its
    callback/flag is given), whole-bar drag via :func:`bind_drag`, and
    double-click maximize when `maximizable` is set. Packs itself at
    the top of `parent` (usually the ``shell`` frame from
    :func:`toplevel`) followed by a 1 px border hairline; the caller
    packs content beneath."""
    scale = win.winfo_fpixels("1i") / 96
    bar = tk.Frame(parent, bg=C_PANEL, height=round(34*scale))
    bar.pack(fill="x", side="top")
    bar.pack_propagate(False)
    glyph_lbl = tk.Label(bar, text=glyph, bg=C_PANEL, fg=C_ACCENT_HI,
                         font=(FONT_SEMI, 10))
    glyph_lbl.pack(side="left", padx=(10, 0))
    title_lbl = tk.Label(bar, text=title, bg=C_PANEL, fg=C_TEXT,
                         font=(FONT_SEMI, 10))
    title_lbl.pack(side="left", padx=(7, 0))

    def _restore_geometry():
        return getattr(win, "_cosmo_restore", "")

    def _toggle_max(_e=None):
        try:
            prev = _restore_geometry()
            if prev:
                win._cosmo_restore = ""
                win.geometry(prev)
                return
            from ..platform_win import nest_window as nw
            cx = win.winfo_x() + win.winfo_width() // 2
            cy = win.winfo_y() + win.winfo_height() // 2
            _mon, work = nw.monitor_work_area(cx, cy)
            win._cosmo_restore = win.geometry()
            win.geometry("%dx%d+%d+%d" % (work[2] - work[0],
                                          work[3] - work[1],
                                          work[0], work[1]))
        except tk.TclError:
            pass

    def _chrome_btn(text, command, danger=False):
        btn = tk.Label(bar, text=text, bg=C_PANEL, fg=C_MUTED,
                       font=(FONT_MAIN, 11), width=3, pady=3,
                       cursor="hand2", takefocus=1, highlightthickness=1,
                       highlightbackground=C_PANEL, highlightcolor=C_CYAN)
        btn.bind("<Enter>", lambda _e, b=btn, d=danger: b.configure(
            bg=C_DANGER if d else C_CARD_HI,
            fg=C_BG if d else C_ACCENT_HI), add="+")
        btn.bind("<Leave>", lambda _e, b=btn: b.configure(
            bg=C_PANEL, fg=C_MUTED), add="+")
        for seq in ("<Return>", "<space>", "<Button-1>"):
            btn.bind(seq, lambda _e, c=command: c())
        btn.pack(side="right")
        return btn

    if on_close is not None:
        _chrome_btn("\u00d7", on_close, danger=True)
    if maximizable:
        _chrome_btn("\u25a1", _toggle_max)
    if on_minimize is not None:
        def _minimize():
            if win.overrideredirect() and on_minimize == win.iconify:
                # Tk refuses iconify on borderless windows. The outer
                # frame is a normal, restorable Windows taskbar window.
                from ..platform_win.defs import user32
                user32.ShowWindow(frame_hwnd(win), 6)  # SW_MINIMIZE
            else:
                on_minimize()
        _chrome_btn("\u2014", _minimize)
    bind_drag(win, (bar, glyph_lbl, title_lbl), on_drag=on_drag,
              clamp_live=clamp_live)
    if maximizable:
        for wgt in (bar, title_lbl):
            wgt.bind("<Double-Button-1>", _toggle_max)
    tk.Frame(parent, bg=C_BORDER, height=1).pack(fill="x", side="top")
    return bar


def size_grip(win, parent, *, min_w=360, min_h=300):
    """Bottom-right resize handle for a borderless window.

    ``overrideredirect`` removes the native sizing border; this small
    ``◢`` corner gives it back. Overlay it on the window's content
    frame with ``place`` — it floats above whatever sits underneath."""
    grip = tk.Label(parent, text="\u25e2", bg=C_PANEL, fg=C_MUTED,
                    font=(FONT_MAIN, 9), cursor="size_nw_se",
                    padx=4, pady=2)
    grip.place(relx=1.0, rely=1.0, anchor="se", x=-2, y=-2)
    grip.lift()

    def _drag(e):
        try:
            w = max(int(min_w), int(e.x_root - win.winfo_x()))
            h = max(int(min_h), int(e.y_root - win.winfo_y()))
            win.geometry(f"{w}x{h}")
        except tk.TclError:
            pass

    grip.bind("<B1-Motion>", _drag)
    return grip


def appwindow(win) -> bool:
    """Give a borderless companion window a taskbar button.

    ``overrideredirect`` clears the window from the taskbar and
    Alt-Tab. For windows that should behave like real apps (editors,
    first-run dialogs) this flips WS_EX_APPWINDOW on and WS_EX_TOOLWINDOW
    off on the outer frame HWND. Call after the window is mapped —
    the frame wrapper does not exist until then. Iconify/restore then
    work through the taskbar button as usual."""
    try:
        from ..platform_win.defs import user32
        hwnd = frame_hwnd(win)
        if not hwnd:
            return False
        style = int(user32.GetWindowLongW(hwnd, -20))   # GWL_EXSTYLE
        style = (style & ~0x00000080) | 0x00040000       # ~TOOLWINDOW | APPWINDOW
        user32.SetWindowLongW(hwnd, -20, style)
        # SWP_FRAMECHANGED | NOMOVE | NOSIZE | NOZORDER — make Windows
        # re-evaluate the extended style immediately.
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0020 | 0x0001 | 0x0002 | 0x0004)
        return True
    except Exception:
        return False

