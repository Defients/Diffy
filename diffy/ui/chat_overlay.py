"""Compact creature-anchored Tk conversation sharing the existing UIHost."""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk, messagebox

from . import nest_theme as T
from .cosmotech import (button, toplevel, frame_hwnd,
                        bind_drag)  # button re-exported for compat
from .nest_controls import Action
from .portraits import appearance, portrait
from ..platform_win import nest_window as nw

_MIN_W, _MIN_H = 328, 412


def chat_placement(center, radius, width, height, work):
    """Physical coordinates; supports negative monitor origins and work areas."""
    cx, cy = center
    left, top, right, bottom = work
    x = cx + radius + 16
    if x + width > right:
        x = cx - radius - 16 - width
    y = cy - height * 0.38
    return (int(max(left, min(x, right - width))),
            int(max(top, min(y, bottom - height))))


def _reader(parent, font, color=T.C_TEXT, height=1):
    """Selectable text. The scrollbar only takes space when needed."""
    view = tk.Text(parent, bg=parent["bg"], fg=color, wrap="word", bd=0,
                   highlightthickness=0, font=font, width=1, height=height,
                   state="disabled", cursor="arrow", exportselection=False,
                   selectbackground=T.C_ACCENT, selectforeground=T.C_TEXT)
    scroll = ttk.Scrollbar(parent, command=view.yview)

    def _scrolled(first, last):
        # Tk estimates the height of very long wrapped lines before
        # drawing them. Verify the last character is actually visible.
        if float(first) <= 0 and float(last) >= 1 and view.bbox("end-1c"):
            scroll.pack_forget()
        elif not scroll.winfo_manager():
            scroll.pack(side="right", fill="y", before=view)
        scroll.set(first, last)

    view.configure(yscrollcommand=_scrolled)
    view.bind("<Configure>", lambda _e: _scrolled(*view.yview()))
    view.pack(fill="both", expand=True)
    return view


def _replace(view, text):
    view.configure(state="normal")
    view.delete("1.0", "end")
    view.insert("1.0", text)
    view.configure(state="disabled")
    view.yview_moveto(0)


class DiffyChatOverlay:
    def __init__(self, mind, host, anchor, open_settings, *, body_style=None):
        self._body_style = body_style
        self.mind, self.host = mind, host
        self.anchor = anchor
        self.open_settings = open_settings
        self.win = None
        self.pinned = False
        self._seen = -1
        self._last_place = 0
        self._last_text = ""
        self._follow_after_layout = False
        self._closing = None
        self._focus_job = None
        self._scale = 1
        self._alpha = None
        self._geometry = None
        self._toast = None
        self._forget_shown = False

    @property
    def is_open(self):
        return self.win is not None

    def hwnd(self):
        return frame_hwnd(self.win)

    def _tk_died(self):
        self.win = None
        self._focus_job = None
        self._last_text = ""
        self._notice = self._review = None
        self._art = None
        self.mind.behavior.attending = False
        self.mind.behavior.gaze_target = None
        if getattr(self.mind, "friend_turn", None):
            self.mind.clear_friend_reply()

    def _u(self, size):
        return max(1, round(size * self._scale))

    def open_window(self):
        if self.is_open:
            self._closing = None
            self.mind.behavior.attending = True
            self.win.lift()
            self.input.focus_set()
            return
        center, _radius = self.anchor()
        _mon, work = nw.monitor_work_area(*center)
        self._scale = min(nw.dpi_for_point(*center) / 96,
                          (work[2]-work[0]) / _MIN_W, (work[3]-work[1]) / _MIN_H)
        u = self._u
        w, shell = toplevel(
            self.host.acquire_root(), title="Dïffy",
            on_close=self.collapse, on_escape=self.collapse)
        self.win = w
        head = tk.Frame(shell, bg=T.C_PANEL, padx=u(12), pady=u(10))
        head.pack(fill="x")
        identity = tk.Frame(head, bg=T.C_PANEL)
        title = tk.Label(identity, text="Dïffy", bg=T.C_PANEL, fg=T.C_TEXT,
                         font=(T.FONT_SEMI, -u(18)), pady=0)
        self._title = title
        title.configure(width=1, anchor="w")
        title.pack(fill="x")
        self.storage = tk.Label(identity, bg=T.C_PANEL, fg=T.C_MUTED,
                                font=(T.FONT_MAIN, -u(12)), pady=0)
        self.storage.pack(anchor="w")
        bind_drag(w, (head, identity, title, self.storage), on_drag=self._pin_on_drag,
                  clamp_live=True)
        Action(head, "", self.collapse, icon="close", kind="quiet", width=34,
               scale=self._scale).pack(side="right")
        Action(head, "Mind", self.open_settings, icon="system", width=84,
               scale=self._scale).pack(side="right", padx=u(4))
        self.pin_button = Action(head, "Pin", self._pin, icon="pin", width=82,
                                 kind="quiet", scale=self._scale)
        self.pin_button.pack(side="right")
        identity.pack(side="left", padx=u(4), fill="x", expand=True)
        self._show_pin()

        # Pack the composer first so long replies, notices and memory
        # requests never displace the controls below the work area.
        footer = tk.Frame(shell, bg=T.C_BG)
        footer.pack(side="bottom", fill="x", padx=u(16), pady=(u(9), u(12)))
        self.send_button = Action(footer, "Send", self._send_or_stop,
                                  icon="next", width=90, height=34,
                                  kind="primary", scale=self._scale)
        self.send_button.pack(side="right", padx=(0, u(6)))
        tk.Label(footer, text="Shift + Enter for a new line", bg=T.C_BG,
                 fg=T.C_MUTED, font=(T.FONT_MAIN, -u(12))).pack(side="left")
        self.input = tk.Text(shell, height=2, width=1, wrap="word",
                             bg=T.C_CARD, fg=T.C_TEXT, bd=0,
                             insertbackground=T.C_TEXT, padx=u(12), pady=u(10),
                             font=(T.FONT_MAIN, -u(15)), highlightthickness=1,
                             highlightbackground=T.C_BORDER,
                             highlightcolor=T.C_ACCENT_HI, undo=True)
        self.input.pack(side="bottom", fill="x", padx=u(16))
        self.input.bind("<Return>", self._enter)
        self.input.bind("<Shift-Return>", lambda e: None)
        self.hint = tk.Label(self.input, text="Message Dïffy…", bg=T.C_CARD,
                             fg=T.C_MUTED, font=(T.FONT_MAIN, -u(15)),
                             cursor="xterm", bd=0, padx=0, pady=0)
        self.hint.bind("<Button-1>", lambda e: self.input.focus_set())
        self.input.bind("<<Modified>>", self._hint)
        self._hint()
        grip = ttk.Sizegrip(shell)
        grip.place(relx=1, rely=1, anchor="se")
        grip.bind("<ButtonPress-1>", self._resize_start)
        grip.bind("<B1-Motion>", self._resize_move)

        self._status_row = tk.Frame(shell, bg=T.C_BG)
        self.status = _reader(self._status_row, (T.FONT_MAIN, -u(13)), T.C_CYAN, 2)
        self._notice = None
        self._body = tk.Frame(shell, bg=T.C_BG)
        self._body.pack(fill="both", expand=True, padx=u(16), pady=u(12))
        self.history = tk.Frame(self._body, bg=T.C_BG)
        self.history.pack(fill="both", expand=True)
        self.transcript = _reader(self.history, (T.FONT_MAIN, -u(15)))
        for tag, color in (("user", T.C_CYAN), ("assistant", T.C_ACCENT_HI)):
            self.transcript.tag_configure(tag, foreground=color, spacing1=u(10),
                                          spacing3=u(3), font=(T.FONT_SEMI, -u(13)))
        self._welcome = tk.Frame(self._body, bg=T.C_BG)
        self._build_welcome()
        self._build_consent()
        width = min(u(412), work[2]-work[0])
        height = min(u(500), work[3]-work[1])
        x, y = chat_placement(center, _radius, width, height, work)
        self._geometry = f"{width}x{height}+{x}+{y}"
        w.geometry(self._geometry)
        self._alpha = None
        self._opened = time.perf_counter()
        self._last_place = self._opened
        self._closing = None
        self._seen = -1
        self._last_text = ""
        self._refresh()
        w.update_idletasks()
        w.deiconify()
        self.mind.behavior.attending = True
        self._focus_job = w.after(70, self._focus)

    def _build_welcome(self):
        u = self._u
        copy = tk.Frame(self._welcome, bg=T.C_BG)
        copy.pack(side="bottom", pady=(u(8), u(4)))
        tk.Label(copy, text="What’s on your mind?", font=(T.FONT_SEMI, -u(21)),
                 bg=T.C_BG, fg=T.C_TEXT).pack()
        self._intro = tk.Label(copy, font=(T.FONT_MAIN, -u(14)),
                               bg=T.C_BG, fg=T.C_MUTED, wraplength=u(282))
        self._intro.pack(pady=(u(4), u(14)))
        prompts = tk.Frame(copy, bg=T.C_BG)
        prompts.pack()
        Action(prompts, "Our memories",
               lambda: self._prefill("What do you remember about us?"),
               scale=self._scale, width=123).pack(side="left", padx=(0, u(6)))
        Action(prompts, "What did you notice?", self._prefill,
               scale=self._scale, width=171).pack(side="left")
        self._species = getattr(self.mind, "companion_species", None)
        self._art = None
        self._sky = tk.Label(self._welcome, bg=T.C_BG, bd=0, padx=0, pady=0)
        self._sky.pack(fill="both", expand=True)
        self._sky.bind("<Configure>", lambda event: self._fit_sky(event.height))

    def _fit_sky(self, available):
        # Keep the illustration optional on a short screen. Use fixed
        # sizes so dragging a resize grip does not rasterize every pixel.
        u = self._u
        height = next((u(h) for h in (152, 110, 70) if available >= u(h)), 0)
        if height and (self._art is None or self._art.height() != height):
            look = appearance(*self._body_style()) if self._body_style else None
            self._art = portrait(self._sky, self._species, u(280), height, bg=T.C_BG, look=look)
            self._sky.configure(image=self._art)
        elif not height and self._art is not None:
            self._sky.configure(image="")
            self._art = None

    def _build_consent(self):
        u = self._u
        self.consent = tk.Frame(self._body, bg=T.C_PANEL, padx=u(12), pady=u(10))
        tk.Label(self.consent, text="Keep this memory?", bg=T.C_PANEL,
                 fg=T.C_TEXT, font=(T.FONT_SEMI, -u(17))).pack(anchor="w")
        row = tk.Frame(self.consent, bg=T.C_PANEL)
        row.pack(side="bottom", fill="x", pady=(u(8), 0))
        Action(row, "Save memory", lambda: self._safe(self.mind.approve_memory),
               kind="primary", width=130, scale=self._scale).pack(side="left")
        Action(row, "Dismiss", self._dismiss_memory, width=88,
               scale=self._scale).pack(side="left", padx=u(8))
        review = tk.Frame(self.consent, bg=T.C_PANEL)
        review.pack(fill="both", expand=True, pady=(u(8), 0))
        self.consent_text = _reader(review, (T.FONT_MAIN, -u(15)))
        self._review = None

    def _hint(self, _event=None):
        if self.input.compare("end-1c", "==", "1.0"):
            self.hint.place(x=self._u(3), y=0)
        else:
            self.hint.place_forget()
        self.input.edit_modified(False)

    def _prefill(self, question="What did you notice?"):
        # A journal question is useful even with the model off. Neither
        # submit the prompt nor replace an in-progress draft on click.
        if not self.input.get("1.0", "end-1c"):
            self.input.insert("1.0", question)
        self.input.focus_set()

    def _focus(self):
        self._focus_job = None
        if self.win:
            nw.set_foreground(self.hwnd())
            self.input.focus_set()

    def _safe(self, callback):
        try:
            callback()
        except Exception as exc:
            messagebox.showerror("Dïffy", str(exc), parent=self.win)

    def _dismiss_memory(self):
        self.mind.pending_memory = None
        self.mind.notice = "Memory not saved."
        self.mind._touch()

    def _pin(self):
        self.pinned = not self.pinned
        self._show_pin()

    def _show_pin(self):
        self.pin_button.display(text="Unpin" if self.pinned else "Pin",
                                icon="unpin" if self.pinned else "pin",
                                active=self.pinned)

    def _pin_on_drag(self):
        self.pinned = True
        self._show_pin()

    def _resize_start(self, e):
        self._resize = (e.x_root, e.y_root, self.win.winfo_width(), self.win.winfo_height())
        self._pin_on_drag()
        return "break"

    def _resize_move(self, e):
        x, y, width, height = self._resize
        _, work = nw.monitor_work_area(self.win.winfo_x(), self.win.winfo_y())
        width = min(max(self._u(_MIN_W), width + e.x_root-x), work[2]-work[0])
        height = min(max(self._u(_MIN_H), height + e.y_root-y), work[3]-work[1])
        px, py = nw.clamp_inside(work, self.win.winfo_x(), self.win.winfo_y(), width, height)
        self.win.geometry(f"{width}x{height}+{px}+{py}")
        return "break"

    def _enter(self, event):
        if event.state & 0x1:
            return None
        self.send()
        return "break"

    def send(self):
        if self.mind.send(self.input.get("1.0", "end-1c")):
            self.input.delete("1.0", "end")
            self._follow_after_layout = True
        self._refresh()

    def _send_or_stop(self):
        if self.mind.busy:
            self.mind.cancel()
            self._refresh()
        else:
            self.send()

    def _refresh(self):
        self._seen = self.mind.version
        name = getattr(self.mind, "companion_name", "Dïffy")
        self._title.configure(text=name)
        self.hint.configure(text=f"Message {name}…")
        species = getattr(self.mind, "companion_species", None)
        if species != self._species:
            self._species = species
            self._art = None
            self._fit_sky(self._sky.winfo_height())
        self.storage.configure(text="Saved locally" if self.mind.store.persistent else "Session only")
        self.send_button.display(text="Stop" if self.mind.busy else "Send",
                                 icon="" if self.mind.busy else "next")
        rows = self.mind.store.history(60)
        turn = getattr(self.mind, "friend_turn", None)
        if isinstance(turn, tuple):
            rows.extend(dict(role=role, content=text, status="complete")
                        for role, text in zip(("user", "assistant"), turn))
        empty = not rows and not self.mind.partial
        cfg = getattr(self.mind, "cfg", {})
        ready = cfg.get("mind.enabled") and cfg.get("mind.model")
        if empty:
            self._intro.configure(text=(
                "Say hello, or ask me what I remember about us."
                if ready else "Ask about our memories or your journal. For longer chats, set up a model in Mind."))

        # A long setup error must stay readable without pushing the
        # composer offscreen. Keep the setup guidance in one place.
        notice = self.mind.notice
        if not notice and not empty and not ready:
            notice = "Set up a model in Mind for conversation."
        if not notice and getattr(self.mind.status, "connected", False):
            notice = self.mind.status.detail
        if notice != self._notice:
            self._notice = notice
            _replace(self.status, notice)
            if notice:
                self._status_row.pack(side="bottom", fill="x", before=self._body,
                                      padx=self._u(16), pady=(0, self._u(6)))
            else:
                self._status_row.pack_forget()
        pending = self.mind.pending_memory
        if pending != self._review:
            self._review = pending
            _replace(self.consent_text, pending or "")
        page = self.consent if pending else self._welcome if empty else self.history
        if not page.winfo_manager():
            for child in self._body.pack_slaves():
                child.pack_forget()
            page.pack(fill="both", expand=True)

        key = name + repr(rows) + self.mind.partial
        if key != self._last_text:
            # Preserve selection and scrollback across progressive token updates.
            near_end = (self._follow_after_layout or not self._last_text
                        or self.transcript.yview()[1] >= 0.96)
            self._last_text = key
            previous = self.transcript.yview()[0]
            selection = self.transcript.tag_ranges("sel")
            self.transcript.configure(state="normal")
            self.transcript.delete("1.0", "end")
            for row in rows:
                label = "You" if row["role"] == "user" else name
                if row["status"] != "complete":
                    label += "  ·  " + row["status"]
                self.transcript.insert("end", label + "\n", row["role"])
                self.transcript.insert("end", row["content"] + "\n", ())
            if self.mind.partial:
                self.transcript.insert("end", f"{name}  ·  speaking\n", "assistant")
                self.transcript.insert("end", self.mind.partial + "\n", ())
            self.transcript.configure(state="disabled")
            if selection:
                self.transcript.tag_add("sel", *selection)
            if near_end:
                self.transcript.yview_moveto(1.0)
                # The first layout can still be pending after switching
                # away from the welcome or memory review.
                self._follow_after_layout = True
            else:
                self._follow_after_layout = False
                self.transcript.yview_moveto(previous)
        if self.mind.forget_candidates and not self._forget_shown:
            self._forget_shown = True
            self.open_settings("memories")
        if not self.mind.forget_candidates:
            self._forget_shown = False

    def _ui_tick(self, now):
        if self._follow_after_layout and self.history.winfo_ismapped():
            self.transcript.yview_moveto(1.0)
            self._follow_after_layout = False
        if self.mind.version != self._seen:
            self._refresh()
        reduced = self.mind.behavior.reduced_motion
        if self._closing is not None:
            progress = (now - self._closing) / 0.12
            if progress >= 1 or reduced:
                self.close_window()
                return
            self._set_alpha(1-progress*0.5)
        else:
            alpha = 1.0 if reduced else 0.84 + 0.16 * min(1, (now-self._opened)/0.14)
            self._set_alpha(alpha)
        if now-self._last_place > 0.12:
            self._last_place = now
            center, radius = self.anchor()
            # Re-clamp pinned panels on display hotplug too.
            ref = (self.win.winfo_x(), self.win.winfo_y()) if self.pinned else center
            _, work = nw.monitor_work_area(*ref)
            width = min(max(self._u(_MIN_W), self.win.winfo_width()), work[2]-work[0])
            height = min(max(self._u(_MIN_H), self.win.winfo_height()), work[3]-work[1])
            if self.pinned:
                x, y = nw.clamp_inside(work, *ref, width, height)
            else:
                x, y = chat_placement(center, radius, width, height, work)
            geometry = f"{width}x{height}+{x}+{y}"
            if geometry != self._geometry:
                self.win.geometry(geometry)
                self._geometry = geometry
            self.mind.behavior.gaze_target = (x + width/2, y + height/2)

    def _set_alpha(self, value):
        if value != self._alpha:
            self.win.attributes("-alpha", value)
            self._alpha = value

    def collapse(self):
        self._closing = time.perf_counter()
        self.mind.behavior.attending = False

    def close_window(self):
        if self.win:
            if self._focus_job:
                self.win.after_cancel(self._focus_job)
            self.win.destroy()
        self._tk_died()
        self._closing = None

    def show_aside(self, line, on_dismiss=None, on_silence=None, *, on_visit=None):
        self._aside_visit = on_visit
        self._aside_dismiss = on_dismiss
        self._aside_silence = on_silence
        if self._toast is None:
            self._toast = DiffyAside(self)
            self.host.register(self._toast)
        self._toast.open(line)
        return self._toast.is_open


class DiffyAside:
    """Model-initiated message; never opens Chat or takes typing focus."""
    def __init__(self, chat):
        self.chat = chat
        self.win = None

    @property
    def is_open(self):
        return self.win is not None

    def hwnd(self):
        return frame_hwnd(self.win)

    def open(self, line):
        self.close_window()
        center, radius = self.chat.anchor()
        _, work = nw.monitor_work_area(*center)
        scale = min(nw.dpi_for_point(*center) / 96, (work[2]-work[0]) / 338)

        def u(value):
            return max(1, round(value*scale))

        w, shell = toplevel(self.chat.host.acquire_root())
        self.win = w
        shell.configure(padx=u(14), pady=u(12))
        tk.Label(shell, text="✦  Dïffy", bg=T.C_BG, fg=T.C_ACCENT_HI,
                 font=(T.FONT_SEMI, -u(14))).pack(anchor="w")
        row = tk.Frame(shell, bg=T.C_BG)
        row.pack(side="bottom", fill="x")
        if getattr(self.chat, "_aside_visit", None):
            Action(row, "See in Den", self._visit, width=116, height=32,
                   kind="primary", scale=scale).pack(side="left")
        else:
            Action(row, "Silence", self._silence, width=80, height=32,
                   kind="quiet", scale=scale).pack(side="left")
        Action(row, "Dismiss", lambda: self.close_window(dismissed=True),
               width=88, height=32, scale=scale).pack(side="right")
        tk.Label(shell, text=line, bg=T.C_BG, fg=T.C_TEXT, wraplength=u(300),
                 justify="left", font=(T.FONT_MAIN, -u(15))).pack(anchor="w", pady=u(9))
        w.update_idletasks()
        width, height = min(w.winfo_reqwidth(), work[2]-work[0]), min(w.winfo_reqheight(), work[3]-work[1])
        x, y = chat_placement(center, radius, width, height, work)
        w.geometry(f"{width}x{height}+{x}+{y}")
        # ShowWindow NOACTIVATE preserves the user's current typing focus.
        from ..platform_win.mind_attention import make_nonactivating
        make_nonactivating(self.hwnd())
        w.deiconify()
        from ..platform_win.defs import user32, SW_SHOWNOACTIVATE
        user32.ShowWindow(self.hwnd(), SW_SHOWNOACTIVATE)
        self.until = time.perf_counter()+18

    def _visit(self):
        visit = self.chat._aside_visit
        self.close_window()
        if visit:
            visit()

    def _silence(self):
        silence = getattr(self.chat, "_aside_silence", None)
        if silence is not None:
            try:
                silence()
            except Exception:
                self.chat.mind.configure(quiet=True)
        else:
            self.chat.mind.configure(quiet=True)
            self.chat.mind.scheduler.silenced = True
        self.close_window()

    def _ui_tick(self, now):
        if now >= self.until:
            self.close_window()

    def _tk_died(self):
        self.win = None

    def close_window(self, dismissed=False):
        if dismissed:
            dismiss = getattr(self.chat, "_aside_dismiss", None)
            if dismiss is not None:
                try:
                    dismiss()
                except Exception:
                    pass
        if self.win:
            self.win.destroy()
            self.win = None
