"""Persistent Mind setup, honest personality inspection and memory management."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from . import nest_theme as T
from .cosmotech import (button, mk_entry, toggle, toplevel, frame_hwnd,
                        titlebar, size_grip)
from ..platform_win import nest_window as nw
from ..mind.personality import PROFILE


def _wrap_label(event):
    # Reflow the actual label width after the switch and margins have
    # taken their space. Permission text must stay readable on resize.
    wrap = max(1, event.width - 8)
    if int(event.widget["wraplength"]) != wrap:
        event.widget.configure(wraplength=wrap)


def _bind_page(canvas, inner):
    def wheel(event):
        if isinstance(event.widget, (tk.Text, ttk.Treeview)):
            top, bottom = event.widget.yview()
            if (event.delta > 0 and top > 0) or (event.delta < 0 and bottom < 1):
                return  # let the editor or table scroll its own contents
        steps = max(1, round(abs(event.delta) / 120))
        canvas.yview_scroll(-steps if event.delta > 0 else steps, "units")
        return "break"

    def reveal(event):
        widget = event.widget
        top = widget.winfo_rooty() - canvas.winfo_rooty()
        below = top + widget.winfo_height() - canvas.winfo_height()
        if top < 0 or below > 0:
            offset = top - 4 if top < 0 else below + 4
            canvas.yview_moveto((canvas.canvasy(0) + offset) / inner.winfo_height())

    # Windows routes the wheel to the child under the cursor. Bind before
    # class defaults so scrolling past a closed selector never changes it.
    canvas.bind("<MouseWheel>", wheel)
    widgets = [inner]
    while widgets:
        widget = widgets.pop()
        widgets.extend(widget.winfo_children())
        widget.bind("<MouseWheel>", wheel)
        widget.bind("<FocusIn>", reveal, add="+")
        if isinstance(widget, tk.Label):
            widget.bind("<Configure>", _wrap_label)


class MindSettings:
    def __init__(self, mind, host, open_chat, anchor):
        self.mind, self.host = mind, host
        self.open_chat, self.anchor = open_chat, anchor
        self.win = None
        self._seen = -1
        self._last_tick = 0
        self._memory_signature = None

    @property
    def is_open(self):
        return self.win is not None

    def hwnd(self):
        return frame_hwnd(self.win)

    def _tk_died(self):
        self.win = None

    def _label(self, parent, text, muted=False):
        label = tk.Label(parent, text=text, bg=T.C_BG, fg=T.C_MUTED if muted else T.C_TEXT,
                         font=(T.FONT_MAIN, 9), anchor="w", justify="left", wraplength=520)
        label.pack(fill="x", pady=4)
        return label

    def _row(self, parent, label):
        row = tk.Frame(parent, bg=T.C_BG)
        row.pack(fill="x", pady=4)
        tk.Label(row, text=label, bg=T.C_BG, fg=T.C_TEXT, font=(T.FONT_MAIN, 9),
                 width=20, anchor="w", justify="left").pack(side="left")
        return row

    def _check(self, parent, text, key):
        row, sw = toggle(
            parent, text, bool(self.mind.cfg.get("mind."+key)),
            lambda on: self._safe(lambda: self.mind.configure(**{key: on})))
        self.vars[key] = sw
        row.pack(fill="x", pady=3)

    def _combo(self, parent, label, key, values):
        row = self._row(parent, label)
        var = tk.StringVar(value=str(self.mind.cfg.get("mind."+key)))
        self.vars[key] = var
        combo = ttk.Combobox(row, textvariable=var, values=values, state="readonly", width=24)
        combo.pack(side="left", fill="x", expand=True)
        combo.bind("<<ComboboxSelected>>", lambda e: self._safe(lambda: self.mind.configure(**{key: var.get()})))
        return combo

    def _safe(self, callback):
        try:
            result = callback()
            self._seen = -1
            self.refresh()
            return result
        except Exception as exc:
            messagebox.showerror("Dïffy", str(exc), parent=self.win)

    def open_window(self, tab="connection"):
        if self.win:
            self.notebook.select(self.pages.get(tab, self.pages["connection"]))
            self.win.lift()
            return
        self.vars = {}
        self._memory_signature = None
        center, radius = self.anchor()
        scale = nw.dpi_for_point(*center)/96
        w, inner = toplevel(
            self.host.acquire_root(), title="Dïffy · Intelligence",
            borderless=True, on_close=self.close_window,
            on_escape=self.close_window)
        self.win = w
        _mon, work = nw.monitor_work_area(*center)
        width, height = min(int(590*scale), work[2]-work[0]), min(int(680*scale), work[3]-work[1])
        x, y = nw.clamp_inside(work, int(center[0]-width/2), int(center[1]-height/2), width, height)
        w.geometry(f"{width}x{height}+{x}+{y}")
        min_w, min_h = min(width, round(420*scale)), min(height, round(360*scale))
        w.minsize(min_w, min_h)
        titlebar(w, inner, title="INTELLIGENCE",
                 on_close=self.close_window, maximizable=True)
        size_grip(w, inner, min_w=min_w, min_h=min_h)
        self.status = tk.StringVar()
        status = tk.Label(inner, textvariable=self.status, bg=T.C_BG, fg=T.C_CYAN,
                          font=(T.FONT_MAIN, 9), wraplength=540, anchor="w", justify="left")
        status.pack(fill="x", padx=15, pady=8)
        status.bind("<Configure>", _wrap_label)
        self.notebook = ttk.Notebook(inner)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=(0,10))
        self.pages = {}
        for key, name, builder in (("connection", "Setup", self._connection),
                                   ("personality", "Personality", self._personality),
                                   ("memories", "Memories", self._memories)):
            # A scrollable page stays usable on small/high-DPI monitors.
            frame = tk.Frame(self.notebook, bg=T.C_BG)
            self.notebook.add(frame, text=name)
            self.pages[key] = frame
            canvas = tk.Canvas(frame, bg=T.C_BG, highlightthickness=0)
            scroll = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
            canvas.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            canvas.pack(fill="both", expand=True)
            inner = tk.Frame(canvas, bg=T.C_BG, padx=12, pady=8)
            item = canvas.create_window((0,0), window=inner, anchor="nw")
            inner.bind("<Configure>", lambda e, c=canvas: c.configure(scrollregion=c.bbox("all")))
            canvas.bind("<Configure>", lambda e, c=canvas, i=item: c.itemconfigure(i, width=e.width))
            builder(inner)
            _bind_page(canvas, inner)
        self._seen = -1
        self.refresh()
        self.notebook.select(self.pages.get(tab, self.pages["connection"]))
        w.update_idletasks()
        w.deiconify()

    def _connection(self, parent):
        self._label(parent, "Choose the model Dïffy uses for conversation.")
        self._check(parent, "Enable local intelligence (optional)", "enabled")
        self._combo(parent, "Provider", "provider", ("ollama", "openai"))
        self._check(parent, "Allow remote HTTPS chat. Messages can leave this computer. Your local profile and saved memories stay here.", "allow_remote")
        self._label(parent, "1  Install Ollama from ollama.com/download/windows.\n"
                    "2  Start Ollama and refresh the model list.\n"
                    "3  Choose a model and test it. No model loads at launch.", True)
        row = self._row(parent, "Model endpoint")
        self.endpoint = tk.StringVar(value=self.mind.cfg.get("mind.endpoint"))
        button(row, "Apply", lambda: self._safe(lambda: self.mind.configure(endpoint=self.endpoint.get()))).pack(side="right", padx=5)
        mk_entry(row, self.endpoint, 20).pack(side="left", fill="x", expand=True)
        row = tk.Frame(parent, bg=T.C_BG)
        row.pack(fill="x", pady=5)
        button(row, "Refresh models", lambda: self._safe(self.mind.discover), True).pack(side="left")
        button(row, "Test model", lambda: self._safe(self.mind.test_model)).pack(side="left", padx=6)
        button(row, "Stop", self.mind.cancel).pack(side="right")
        self.models = self._combo(parent, "Installed model", "model", self.mind.status.models)
        self._label(parent, "Downloads need an internet connection and disk space. "
                    "Try qwen3.5:2b, qwen3.5:4b, gemma4:e2b or gemma4:e4b. "
                    "You can also choose an installed chat model.", True)
        row = self._row(parent, "Model to download")
        self.download_name = tk.StringVar(value="qwen3.5:2b")
        button(row, "Download…", self._download).pack(side="right", padx=5)
        mk_entry(row, self.download_name, 16).pack(side="left", fill="x", expand=True)
        self._check(parent, "Save conversations, memories and developed personality locally", "persist")
        self._label(parent, "Turning this on opens a saved profile without copying earlier "
                    "private sessions. You still approve each long-term memory. "
                    "Screen awareness has its own permission below.", True)
        self._combo(parent, "Response length", "response_length", ("short", "balanced", "long"))
        self._combo(parent, "Performance", "performance", ("balanced", "eco"))
        self._combo(parent, "Chat shortcut", "shortcut", ("Ctrl+Alt+Z", "Ctrl+Shift+Space", "None"))
        row = self._row(parent, "Creativity (0–1.5)")
        self.creativity = tk.DoubleVar(value=self.mind.cfg.get("mind.creativity"))
        slider = ttk.Scale(row, from_=0, to=1.5, variable=self.creativity)
        slider.pack(side="left", fill="x", expand=True)
        slider.bind("<ButtonRelease-1>", lambda e: self._safe(lambda: self.mind.configure(creativity=round(self.creativity.get(),2))))
        slider.bind("<KeyRelease>", lambda e: self._safe(lambda: self.mind.configure(creativity=round(self.creativity.get(),2))))
        for key, label, lo, hi in (("retention_days", "History retention days", 1, 3650), ("timeout", "Inference timeout sec", 5, 600),
                                   ("quiet_start", "Quiet hours start (0–23)", 0, 23), ("quiet_end", "Quiet hours end (0–23)", 0, 23)):
            row = self._row(parent, label)
            var = tk.StringVar(value=str(self.mind.cfg.get("mind."+key)))
            self.vars[key] = var
            ttk.Spinbox(row, from_=lo, to=hi, textvariable=var, width=8).pack(side="left")
            button(row, "Apply", lambda k=key,v=var: self._safe(lambda: self.mind.configure(**{k: int(v.get())}))).pack(side="left", padx=5)
        self._check(parent, "Structured expression (disable if the model cannot follow JSON)", "structured")
        self._check(parent, "Initiative · let Dïffy decide when to message me", "proactive")
        self._check(parent, "Read foreground text for initiative with a local model only", "screen_awareness")
        self._check(parent, "Auto pace · wait longer while the mouse or the screen is busy, come sooner in a pause", "proactive_auto")
        row = self._row(parent, "Message interval (min)")
        interval = tk.StringVar(value=str(self.mind.cfg.get("mind.proactive_minutes", 5)))
        ttk.Spinbox(row, from_=1, to=1440, textvariable=interval, width=8).pack(side="left")
        button(row, "Apply", lambda: self._safe(lambda: self.mind.configure(proactive_minutes=int(interval.get())))).pack(side="left", padx=5)
        self._label(parent, "That number is whole minutes. Auto treats it as the middle and moves the real gap between 2 and 30 minutes.", True)
        self._check(parent, "Quiet mode · silence all proactive asides", "quiet")
        self._label(parent, "Screen text is a separate permission from application-name awareness. It reads visible accessible text, skips protected input, and is off until you enable it. Raw text is not saved.", True)
        self.initiative_label = self._label(parent, self.mind.initiative_status, True)

    def _download(self):
        if messagebox.askyesno("Download a local model?", "Download " + self.download_name.get() +
                               " through Ollama? This uses the internet and may require several GB. You can stop and resume it.", parent=self.win):
            self._safe(lambda: self.mind.download(self.download_name.get()))

    def _personality(self, parent):
        self._label(parent, "A character profile, not a psychological assessment.")
        self.traits = ttk.Treeview(parent, columns=("baseline", "current"), show="tree headings", height=8)
        self.traits.heading("#0", text="Trait")
        self.traits.heading("baseline", text="Original")
        self.traits.heading("current", text="Current")
        self.traits.column("#0", width=180)
        self.traits.column("baseline", width=90)
        self.traits.column("current", width=90)
        self.traits.pack(fill="x", pady=8)
        self.familiarity = self._label(parent, "", True)
        self.quirks = self._label(parent, "", True)
        self._label(parent, "Recent changes · their evidence and origin")
        self.change_text = tk.Text(parent, height=7, wrap="word", bg=T.C_CARD, fg=T.C_TEXT,
                                   relief="flat", font=(T.FONT_MAIN, 9))
        self.change_text.pack(fill="both", pady=4)
        button(parent, "Reset personality…", self._reset_personality).pack(anchor="w", pady=5)
        self._label(parent, "Optional character note · changes style, never capabilities")
        self.character_note = tk.Text(parent, height=3, wrap="word", bg=T.C_CARD, fg=T.C_TEXT,
                                      insertbackground=T.C_TEXT, relief="flat", font=(T.FONT_MAIN, 9))
        self.character_note.pack(fill="x", pady=4)
        note = self.mind.store.get_state("character_note", {})
        self.character_note.insert("1.0", note.get("text", "") if isinstance(note, dict) else "")
        button(parent, "Save character note", self._save_note).pack(anchor="w", pady=4)
        self._label(parent, "Foundation v2 · curious, playful, independent, slightly mischievous.\n"
                    "Changes use explicit conversation rules: at most 0.2 per event, 2 per session, 3 per day and ±15 from the original profile. Mood expires; models never own identity.", True)

    def _save_note(self):
        def save():
            text = self.character_note.get("1.0", "end-1c").strip()
            if len(text) > 1000:
                raise ValueError("Use at most 1000 characters for the character note.")
            old = self.mind.store.get_state("character_note", {})
            version = old.get("version", 0) if isinstance(old, dict) else 0
            self.mind.store.set_state("character_note", {"version": int(version)+1, "text": text})
            self.mind.notice = "Character note saved."
            self.mind._touch()
        self._safe(save)

    def _reset_personality(self):
        if messagebox.askyesno("Reset personality?", "Restore the original traits and familiarity? Memories remain. Change evidence remains for rate limits.", parent=self.win):
            self._safe(self.mind.personality.reset)

    def _memories(self, parent):
        self._label(parent, "Only statements you explicitly approved belong here.")
        self.pending_box = tk.Frame(parent, bg=T.C_CARD)
        self.pending_label = tk.Label(self.pending_box, text="", bg=T.C_CARD, fg=T.C_TEXT,
                                      justify="left", wraplength=480, anchor="w",
                                      font=(T.FONT_MAIN, 9))
        self.pending_label.pack(fill="x", padx=10, pady=(8, 2))
        prow = tk.Frame(self.pending_box, bg=T.C_CARD)
        prow.pack(fill="x", padx=6, pady=(0, 6))
        button(prow, "Save memory", lambda: self._safe(self.mind.approve_memory), True).pack(side="left")
        button(prow, "Dismiss", self._dismiss_pending).pack(side="left", padx=5)
        self.search = tk.StringVar()
        entry = mk_entry(parent, self.search, 24)
        entry.pack(fill="x", pady=4)
        entry.bind("<KeyRelease>", lambda e: self._refresh_memories())
        self.memory_list = ttk.Treeview(parent, columns=("source",), show="tree headings", height=7)
        self.memory_list.heading("#0", text="Saved statement")
        self.memory_list.heading("source", text="Origin")
        self.memory_list.column("#0", width=350)
        self.memory_list.column("source", width=120)
        self.memory_list.pack(fill="x", pady=6)
        self.memory_list.bind("<<TreeviewSelect>>", self._select_memory)
        self.memory_detail = self._label(parent, "Select a memory to inspect its date and evidence.", True)
        self.memory_editor = tk.Text(parent, height=4, wrap="word", bg=T.C_CARD, fg=T.C_TEXT,
                                     insertbackground=T.C_TEXT, relief="flat", font=(T.FONT_MAIN, 9))
        self.memory_editor.pack(fill="x", pady=5)
        actions = tk.Frame(parent, bg=T.C_BG)
        actions.pack(fill="x")
        button(actions, "Save edit", self._edit_memory).pack(side="left")
        button(actions, "Forget selected…", self._forget_memory).pack(side="left", padx=5)
        self._label(parent, "Forgetting a saved memory also clears chat, its recap and quoted change evidence, so they cannot restore the deleted information. Developed trait values remain.", True)
        button(parent, "Clear conversation history…", self._clear_history).pack(anchor="w", pady=5)
        button(parent, "Reset all long-term memories…", self._reset_memory).pack(anchor="w", pady=5)
        button(parent, "Export readable JSON…", self._export).pack(anchor="w", pady=5)
        self._label(parent, "Try “Remember that our running joke is moon noodles.” in chat, then approve Save.\n"
                    "“Forget moon noodles” opens this selection workflow. User statements are not independently verified facts. Deletion cannot erase earlier manual exports.", True)

    def _refresh_memories(self):
        records = {str(m.id): m for m in self.mind.store.memories(self.search.get())}
        signature = (repr(records), tuple(m.id for m in self.mind.forget_candidates))
        if signature == self._memory_signature:
            return
        self._memory_signature = signature
        selected = self.memory_list.selection()
        self.memory_list.delete(*self.memory_list.get_children())
        self.memory_records = records
        for ident, memory in self.memory_records.items():
            self.memory_list.insert("", "end", iid=ident, text=memory.content[:120], values=(memory.source,))
        if selected and selected[0] in self.memory_records:
            self.memory_list.selection_set(selected[0])
        elif self.mind.forget_candidates:
            ident = str(self.mind.forget_candidates[0].id)
            if ident in self.memory_records:
                self.memory_list.selection_set(ident)
                self._select_memory()

    def _dismiss_pending(self):
        self.mind.pending_memory = None
        self.mind.notice = "Memory not saved."
        self.mind._touch()
        self.refresh()

    def _select_memory(self, event=None):
        selection = self.memory_list.selection()
        if selection and selection[0] in self.memory_records:
            record = self.memory_records[selection[0]]
            self.memory_editor.delete("1.0", "end")
            self.memory_editor.insert("1.0", record.content)
            self.memory_detail.configure(text=f"{record.category} · {record.created}\n{record.source} · {record.evidence}")

    def _edit_memory(self):
        selection = self.memory_list.selection()
        if selection:
            self._safe(lambda: self.mind.edit_memory(int(selection[0]), self.memory_editor.get("1.0", "end-1c")))

    def _forget_memory(self):
        selection = self.memory_list.selection()
        if selection and messagebox.askyesno("Forget this memory?", "Delete the selected memory and clear all chat, recap and quoted change evidence?", parent=self.win):
            self._safe(lambda: self.mind.forget_memory(int(selection[0])))
            self.memory_editor.delete("1.0", "end")

    def _clear_history(self):
        if messagebox.askyesno("Clear chat?", "Delete saved conversation history and its recap? Approved memories remain.", parent=self.win):
            self.mind.forget_context()
            self._safe(self.mind.store.clear_history)
            self.mind._touch()

    def _reset_memory(self):
        if messagebox.askyesno("Reset all memory?", "Delete all approved memories, chat, recap and quoted change evidence?", parent=self.win):
            self.mind.forget_context()
            self._safe(self.mind.store.reset_memories)
            self.mind.pending_memory = None
            self.mind.forget_candidates = []
            self.memory_editor.delete("1.0", "end")
            self.mind._touch()

    def _export(self):
        path = filedialog.asksaveasfilename(parent=self.win, title="Export Mind data", defaultextension=".json", filetypes=[("JSON", "*.json")])
        if path:
            self._safe(lambda: self.mind.store.export(path))

    def refresh(self):
        if not self.win:
            return
        self._seen = self.mind.version
        self.status.set(self.mind.store.warning or self.mind.notice or self.mind.status.detail)
        self.initiative_label.configure(text=self.mind.initiative_status)
        self.models.configure(values=self.mind.status.models)
        for key, var in self.vars.items():
            # Do not overwrite focused text edits during token updates.
            if key in ("enabled", "persist", "structured", "proactive", "screen_awareness", "quiet", "model"):
                var.set(self.mind.cfg.get("mind."+key))
        self.traits.delete(*self.traits.get_children())
        for trait in self.mind.personality.traits():
            self.traits.insert("", "end", text=trait.name.replace("_", " ").capitalize(), values=(f"{trait.baseline:.0f}", f"{trait.value:.1f}"))
        self.familiarity.configure(text=f"{self.mind.personality.turns} completed turns · continuity, not an engagement score")
        self.quirks.configure(text="Developed quirks: " + ("; ".join(self.mind.personality.quirks()) or "Still near the original profile."))
        changes = self.mind.store.changes(20)
        self.change_text.configure(state="normal")
        self.change_text.delete("1.0", "end")
        if not changes:
            self.change_text.insert("end", "No recorded changes yet. A trait only shifts after the same "
                                        "kind of evidence appears in three real chat replies — small, "
                                        "capped, deterministic steps.")
        for change in changes:
            self.change_text.insert("end", f"{change['created']} · {change['trait']} {change['delta']:+.1f}\n{change['reason']} · “{change['evidence']}”\n\n")
        self.change_text.configure(state="disabled")
        if self.mind.pending_memory:
            self.pending_label.configure(text="Pending approval — review before it is saved:\n“" +
                                         self.mind.pending_memory + "”")
            if not self.pending_box.winfo_manager():
                self.pending_box.pack(fill="x", pady=4)
        elif self.pending_box.winfo_manager():
            self.pending_box.pack_forget()
        self._refresh_memories()

    def _ui_tick(self, now):
        if now-self._last_tick > 0.3 and self._seen != self.mind.version:
            self._last_tick = now
            self.refresh()

    def close_window(self):
        if self.win:
            self.win.destroy()
            self.win = None
