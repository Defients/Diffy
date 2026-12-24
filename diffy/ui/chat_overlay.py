"""Compact creature-anchored Tk conversation sharing the existing UIHost."""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk, messagebox

from . import nest_theme as T
from .cosmotech import (button, toplevel, frame_hwnd,
                        bind_drag)  # button re-exported for compat
from ..platform_win import nest_window as nw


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


class DiffyChatOverlay:
    def __init__(self, mind, host, anchor, open_settings):
        self.mind, self.host = mind, host
        self.anchor = anchor
        self.open_settings = open_settings
        self.win = None
        self.pinned = False
        self._seen = -1
        self._last_place = 0
        self._last_text = ""
        self._closing = None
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
        self.mind.behavior.attending = False
        self.mind.behavior.gaze_target = None

    def open_window(self):
        if self.is_open:
            self._closing = None
            self.win.lift()
            self.input.focus_set()
            return
        center, _radius = self.anchor()
        self._scale = nw.dpi_for_point(*center) / 96
        w, shell = toplevel(
            self.host.acquire_root(), title="Dïffy",
            on_close=self.collapse, on_escape=self.collapse)
        self.win = w
        head = tk.Frame(shell, bg=T.C_PANEL)
        head.pack(fill="x")
        title = tk.Label(head, text="◉  Dïffy", bg=T.C_PANEL, fg=T.C_TEXT,
                         font=(T.FONT_SEMI, 11), padx=12, pady=10)
        title.pack(side="left")
        bind_drag(w, (head, title), on_drag=self._pin_on_drag,
                  clamp_live=True)
        button(head, "×", self.collapse).pack(side="right", padx=(2, 7))
        button(head, "Mind", self.open_settings).pack(side="right", padx=2)
        self.pin_button = button(head, "Pin", self._pin)
        self.pin_button.pack(side="right", padx=2)
        self.status = tk.StringVar()
        tk.Label(shell, textvariable=self.status, bg=T.C_BG, fg=T.C_CYAN,
                 font=(T.FONT_MAIN, 8), anchor="w", wraplength=int(335*self._scale),
                 justify="left").pack(fill="x", padx=12, pady=(8, 4))
        history = tk.Frame(shell, bg=T.C_BG)
        history.pack(fill="both", expand=True, padx=10, pady=5)
        self.transcript = tk.Text(history, bg=T.C_BG, fg=T.C_TEXT, wrap="word", bd=0,
                                  highlightthickness=0, font=(T.FONT_MAIN, 10),
                                  state="disabled", padx=6, pady=6, height=9,
                                  exportselection=False, cursor="arrow")
        scroll = ttk.Scrollbar(history, command=self.transcript.yview)
        self.transcript.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.transcript.pack(fill="both", expand=True)
        self.transcript.tag_configure("user", foreground=T.C_ACCENT_HI, lmargin1=30, lmargin2=30,
                                       spacing1=8, spacing3=9, background=T.C_PANEL)
        self.transcript.tag_configure("assistant", foreground=T.C_TEXT, lmargin1=5, lmargin2=5,
                                       spacing1=7, spacing3=10)
        self.transcript.tag_configure("meta", foreground=T.C_MUTED, font=(T.FONT_MAIN, 8))
        self.consent = tk.Frame(shell, bg=T.C_CARD)
        self.consent_text = tk.StringVar()
        tk.Label(self.consent, textvariable=self.consent_text, bg=T.C_CARD, fg=T.C_TEXT,
                 wraplength=int(320*self._scale), justify="left").pack(fill="x", padx=10, pady=6)
        consent_actions = tk.Frame(self.consent, bg=T.C_CARD)
        consent_actions.pack(fill="x", padx=6, pady=4)
        button(consent_actions, "Save memory", lambda: self._safe(self.mind.approve_memory), True).pack(side="left")
        button(consent_actions, "Dismiss", self._dismiss_memory).pack(side="left", padx=5)
        self.input = tk.Text(shell, height=3, wrap="word", bg=T.C_CARD, fg=T.C_TEXT,
                             insertbackground=T.C_TEXT, relief="flat", padx=10, pady=8,
                             font=(T.FONT_MAIN, 10), highlightthickness=1,
                             highlightbackground=T.C_BORDER, highlightcolor=T.C_ACCENT,
                             undo=True)
        self.input.pack(fill="x", padx=10, pady=(3, 6))
        self.input.bind("<Return>", self._enter)
        self.input.bind("<Shift-Return>", lambda e: None)
        footer = tk.Frame(shell, bg=T.C_BG)
        footer.pack(fill="x", padx=10, pady=(0, 9))
        self.storage = tk.Label(footer, text="", bg=T.C_BG, fg=T.C_MUTED, font=(T.FONT_MAIN, 8))
        self.storage.pack(side="left")
        self.send_button = button(footer, "Send ↵", self.send, True)
        self.send_button.pack(side="right")
        button(footer, "Stop", self.mind.cancel).pack(side="right", padx=5)
        # Header dragging pins; grip resizing keeps keyboard/native text behavior.
        grip = ttk.Sizegrip(footer)
        grip.pack(side="right", padx=2)
        grip.bind("<ButtonPress-1>", self._resize_start)
        grip.bind("<B1-Motion>", self._resize_move)
        _mon, work = nw.monitor_work_area(*center)
        width = min(int(374*self._scale), work[2]-work[0])
        height = min(int(440*self._scale), work[3]-work[1])
        x, y = chat_placement(center, _radius, width, height, work)
        w.geometry(f"{width}x{height}{x:+d}{y:+d}")
        self._geometry = f"{width}x{height}{x:+d}{y:+d}"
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
        w.after(70, self._focus)

    def _focus(self):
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
        self.pin_button.configure(text="Unpin" if self.pinned else "Pin")

    def _pin_on_drag(self):
        self.pinned = True
        self.pin_button.configure(text="Unpin")

    def _resize_start(self, e):
        self._resize = (e.x_root, e.y_root, self.win.winfo_width(), self.win.winfo_height())
        self.pinned = True
        self.pin_button.configure(text="Unpin")
        return "break"

    def _resize_move(self, e):
        x, y, width, height = self._resize
        _, work = nw.monitor_work_area(self.win.winfo_x(), self.win.winfo_y())
        width = min(max(int(300*self._scale), width + e.x_root-x), work[2]-work[0])
        height = min(max(int(330*self._scale), height + e.y_root-y), work[3]-work[1])
        px, py = nw.clamp_inside(work, self.win.winfo_x(), self.win.winfo_y(), width, height)
        self.win.geometry(f"{width}x{height}{px:+d}{py:+d}")
        return "break"

    def _enter(self, event):
        if event.state & 0x1:
            return None
        self.send()
        return "break"

    def send(self):
        if self.mind.send(self.input.get("1.0", "end-1c")):
            self.input.delete("1.0", "end")
        self._refresh()

    def _refresh(self):
        self._seen = self.mind.version
        self.status.set(self.mind.notice or self.mind.status.detail)
        self.storage.configure(text="Saved locally" if self.mind.store.persistent else "Session only")
        self.send_button.configure(state="disabled" if self.mind.busy else "normal")
        rows = self.mind.store.history(60)
        key = repr(rows) + self.mind.partial
        if key != self._last_text:
            self._last_text = key
            # Preserve selection and scrollback across progressive token updates.
            near_end = self.transcript.yview()[1] >= 0.96
            previous = self.transcript.yview()[0]
            selection = self.transcript.tag_ranges("sel")
            self.transcript.configure(state="normal")
            self.transcript.delete("1.0", "end")
            if not rows and not self.mind.partial:
                self.transcript.insert("end", "A little room for a little conversation.\n\n", "assistant")
                self.transcript.insert("end", "Enable local intelligence in Mind. Your creature keeps moving even when Ollama is away.\n", "meta")
            for row in rows:
                label = "You" if row["role"] == "user" else "Dïffy"
                self.transcript.insert("end", label + "\n" + row["content"] + "\n", row["role"])
                if row["status"] != "complete":
                    self.transcript.insert("end", "[" + row["status"] + "]\n", "meta")
            if self.mind.partial:
                self.transcript.insert("end", "Dïffy · speaking\n" + self.mind.partial + "\n", "assistant")
            self.transcript.configure(state="disabled")
            if selection:
                self.transcript.tag_add("sel", *selection)
            if near_end:
                self.transcript.see("end")
            else:
                self.transcript.yview_moveto(previous)
        if self.mind.pending_memory:
            self.consent_text.set("Save this statement as a memory?\n" + self.mind.pending_memory)
            self.consent.pack(before=self.input, fill="x", padx=10, pady=4)
        else:
            self.consent.pack_forget()
        if self.mind.forget_candidates and not self._forget_shown:
            self._forget_shown = True
            self.open_settings("memories")
        if not self.mind.forget_candidates:
            self._forget_shown = False

    def _ui_tick(self, now):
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
            width, height = min(max(300, self.win.winfo_width()), work[2]-work[0]), min(max(330, self.win.winfo_height()), work[3]-work[1])
            if self.pinned:
                x, y = nw.clamp_inside(work, *ref, width, height)
            else:
                x, y = chat_placement(center, radius, width, height, work)
            geometry = f"{width}x{height}{x:+d}{y:+d}"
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
        self.mind.behavior.attending = False
        self.mind.behavior.gaze_target = None
        if self.win:
            self.win.destroy()
            self.win = None
        self._closing = None

    def show_aside(self, line, on_dismiss=None, on_silence=None):
        self._aside_dismiss = on_dismiss
        self._aside_silence = on_silence
        if self._toast is None:
            self._toast = DiffyAside(self)
            self.host.register(self._toast)
        self._toast.open(line)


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
        w = self.win = toplevel(
            self.chat.host.acquire_root(), bg=T.C_PANEL, shell=False)
        w.configure(padx=12, pady=9)
        tk.Label(w, text="◉  Dïffy", bg=T.C_PANEL, fg=T.C_ACCENT_HI,
                 font=(T.FONT_SEMI, 9)).pack(anchor="w")
        tk.Label(w, text=line, bg=T.C_PANEL, fg=T.C_TEXT, wraplength=290,
                 justify="left", font=(T.FONT_MAIN, 9)).pack(pady=7)
        row = tk.Frame(w, bg=T.C_PANEL)
        row.pack(fill="x")
        button(row, "Silence", self._silence).pack(side="left", padx=3)
        button(row, "Dismiss", lambda: self.close_window(dismissed=True)).pack(side="right")
        center, radius = self.chat.anchor()
        _, work = nw.monitor_work_area(*center)
        w.update_idletasks()
        width, height = min(w.winfo_reqwidth(), work[2]-work[0]), min(w.winfo_reqheight(), work[3]-work[1])
        x, y = chat_placement(center, radius, width, height, work)
        w.geometry(f"{width}x{height}{x:+d}{y:+d}")
        # ShowWindow NOACTIVATE preserves the user's current typing focus.
        from ..platform_win.mind_attention import make_nonactivating
        make_nonactivating(self.hwnd())
        w.deiconify()
        from ..platform_win.defs import user32, SW_SHOWNOACTIVATE
        user32.ShowWindow(self.hwnd(), SW_SHOWNOACTIVATE)
        self.until = time.perf_counter()+18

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
